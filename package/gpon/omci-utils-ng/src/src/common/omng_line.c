/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_line.c — the ONE deliberate leave of the PON line (TASKS #672 (3)); the rules and their evidence: omng_line.h. */
#include "base/base.h"
#include <string.h>
#include "omng_line.h"

const char *omng_line_why_name(enum omng_line_why why)
{
	switch (why) {
	case OMNG_LINE_REREGISTER: return "re-registration";
	case OMNG_LINE_REBOOT: return "reboot";
	case OMNG_LINE_UPGRADE: return "upgrade";
	}
	return "leave";
}

static u32 be32_at(const u8 *b, u32 off)
{
	return (u32)b[off] << 24 | (u32)b[off + 1] << 16 | (u32)b[off + 2] << 8 | b[off + 3];
}

/* the Dying_Gasp: only in O5 (a PLOAMu reaches the OLT only while ranged; W967 §1.3), with the ONU-ID the GTC holds */
static void dying_gasp(const struct omng_line_ops *ops, struct omng_line_res *r)
{
	u32 st[3] = { 0, 0, 0 };
	int e = ops->ioctl(ops->user, OMNG_LINE_FIO_PLOAM_STATE_GET, st, sizeof st);
	if (e != 0) { r->rc = e < 0 ? e : -5; return; }
	r->o_state = st[0] <= 7 ? (s8)st[0] : -1;
	if (r->o_state != 5) return;                       /* line-mutant:o5 */
	u8 gs[OMNG_LINE_GTC_STATUS_SIZE];
	memset(gs, 0, sizeof gs);
	e = ops->ioctl(ops->user, OMNG_LINE_FIO_GTC_STATUS_GET, gs, sizeof gs);
	if (e != 0) { r->rc = e < 0 ? e : -5; return; }
	u32 id = be32_at(gs, OMNG_LINE_ONU_ID_OFF);
	if (id > 253) return;                              /* 254 / 255: no ONU-ID assigned (G.984.3 broadcast / unassigned) */
	u8 m[13];
	memset(m, 0, sizeof m);
	m[0] = (u8)id;
	m[1] = OMNG_LINE_PLOAM_DYING_GASP;                 /* m[2..11]: the ten unspecified bytes, 0 */
	m[12] = OMNG_LINE_DG_REPEAT;
	e = ops->ioctl(ops->user, OMNG_LINE_FIO_GTC_PLOAM_SEND, m, sizeof m);
	if (e != 0) { r->rc = e < 0 ? e : -5; return; }
	r->onu_id = (s16)id;
	r->gasp_sent = true;
	if (ops->sleep_ms) ops->sleep_ms(ops->user, OMNG_LINE_DG_GRACE_MS);   /* line-mutant:grace */
}

int omng_line_leave(const struct omng_line_ops *ops, enum omng_line_why why, bool dying_gasp_on, struct omng_line_res *r)
{
	memset(r, 0, sizeof *r);
	r->o_state = -1;
	r->onu_id = -1;
	if (!ops || !ops->ioctl) { r->rc = -22; return r->rc; }
	if (dying_gasp_on)
		dying_gasp(ops, r);
	/* 7.5.1 (W967 Q2): a reboot / upgrade leaves the line to the SoC reset; only a Dying_Gasp makes us switch it off first */
	if (why != OMNG_LINE_REREGISTER && !r->gasp_sent) return r->rc;   /* line-mutant:stock-reset */
	u32 off = 0, le = 1;
	int e = ops->ioctl(ops->user, OMNG_LINE_FIO_LINE_ENABLE_SET, &off, sizeof off);
	if (e != 0) { r->rc = e < 0 ? e : -5; return r->rc; }
	r->line_asked = true;
	e = ops->ioctl(ops->user, OMNG_LINE_FIO_LINE_ENABLE_GET, &le, sizeof le);
	if (e != 0) { r->rc = e < 0 ? e : -5; return r->rc; }
	r->line_off = le != 1;                             /* omci_api_start's own test: on == 1 */
	if (!r->line_off) r->rc = -5;                      /* line-mutant:readback */
	return r->rc;
}

#if defined(__mips__)
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <syslog.h>
#include <sys/ioctl.h>
#include "gpon/gpon.h"
#include "mono/mono.h"
#include "slog/slog.h"

static int dev_ioctl(void *user, u32 req, void *buf, u32 len)
{
	struct gpon_exchange x = { 0, len, buf };
	if (ioctl(*(int *)user, req, &x) < 0) return -errno;
	return x.error;
}

static void dev_sleep(void *user, u32 ms) { (void)user; mono_sleep_ms(ms); }

int omng_line_leave_dev(const char *who, enum omng_line_why why, bool dying_gasp_on)
{
	if (why != OMNG_LINE_REREGISTER && !dying_gasp_on)
		return 0;                                  /* 7.5.1: nothing before the reset (omng_line.h) */
	int fd = gpon_open(GPON_ONU);
	if (fd < 0) {
		slog(LOG_DAEMON | LOG_ERR, "%s: line leave (%s): /dev/onu0 cannot be opened (%d)", who, omng_line_why_name(why), fd);
		return fd;
	}
	struct omng_line_ops ops = { dev_ioctl, dev_sleep, &fd };
	struct omng_line_res r;
	omng_line_leave(&ops, why, dying_gasp_on, &r);
	close(fd);
	slog(LOG_DAEMON | (r.rc ? LOG_ERR : LOG_NOTICE), "%s: line leave (%s): %s%s (%d)", who, omng_line_why_name(why),
	     r.gasp_sent ? "Dying_Gasp sent, " : dying_gasp_on ? "no Dying_Gasp (not in O5), " : "",
	     r.line_off ? "line off" : r.line_asked ? "line off asked, still on" : "line untouched", r.rc);
	return r.rc;
}
#endif
