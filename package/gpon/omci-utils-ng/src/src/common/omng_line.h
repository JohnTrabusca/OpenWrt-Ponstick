/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_line.h — the ONE way an omci-utils-ng program LEAVES the PON line on purpose (TASKS #672 (3), W970 §1.3).
 *
 * Every deliberate leave goes through omng_line_leave(): a re-registration (omcid's reload, which then switches the line back
 * on itself), a reboot (omng_reboot.c, every reboot of ours) and a sysupgrade. What it does is decided HERE, once:
 *
 *  · DEFAULT (dying_gasp false) = what 7.5.1 does (W967 Q2, DATA from mod_onu.ko): no software path of the driver sends a
 *    PLOAM before upstream stops. A re-registration switches the line off (FIO_ONU_LINE_ENABLE_SET 0, read back with
 *    FIO_ONU_LINE_ENABLE_GET); a reboot / sysupgrade does NOTHING to the line — the SoC reset stops the light, as on stock.
 *  · dying_gasp true (OFF until ISSUE_MEO_NOKIA_REJOIN.md §4's A/B test shows the OLT re-admits a leave announced with a
 *    Dying_Gasp faster — decision D6, W970 §4): in O5 only (a PLOAMu reaches the OLT only while ranged, W967 §1.3), one
 *    FIO_GTC_PLOAM_SEND {ONU-ID, 0x03 Dying_Gasp, ten 0 bytes, repeat 3} — G.984.3's message, the ONU-ID from
 *    FIO_GTC_STATUS_GET — then OMNG_LINE_DG_GRACE_MS for the OLT's next PLOAMu grants (gtc_tx_control's 1 ms gap and the O0
 *    flush would otherwise drop it, W967 "What I would make ours copy" 2), then the line off, whatever the reason.
 *
 * The core is PURE (host + MIPS): the driver calls go through omng_line_ops, so omcid issues them on its own handle and
 * the tests on a fake. omng_line_leave_dev() is the MIPS glue that opens /dev/onu0 for a program without a handle.
 * Test: make test-line (src/common/line_test.c, the decision table + mutants). */
#ifndef OMNG_LINE_H
#define OMNG_LINE_H

#include "base/base.h"

/* 7.5.1 literal ioctl ids and sizes (W967 §1.3 / Q2; our port's drv_onu_gtc_interface.h struct gtc_status, onu_id @28) */
#define OMNG_LINE_FIO_LINE_ENABLE_SET 0x80040107u      /* u32 in */
#define OMNG_LINE_FIO_LINE_ENABLE_GET 0x40040108u      /* u32 out */
#define OMNG_LINE_FIO_PLOAM_STATE_GET 0x400c0604u      /* {curr, previous, elapsed_ms} */
#define OMNG_LINE_FIO_GTC_STATUS_GET  0x402c0304u      /* 44 B; onu_id = word 7 */
#define OMNG_LINE_FIO_GTC_PLOAM_SEND  0x800d030du      /* 13 B: msg[12] (byte 0 = ONU-ID, byte 1 = message id), repeat */
#define OMNG_LINE_GTC_STATUS_SIZE 44u
#define OMNG_LINE_ONU_ID_OFF 28u
#define OMNG_LINE_PLOAM_DYING_GASP 0x03u               /* G.984.3 upstream message id */
#define OMNG_LINE_DG_REPEAT 3u                         /* ISSUE_MEO_NOKIA_REJOIN.md §4: Dying_Gasp x3 */
#define OMNG_LINE_DG_GRACE_MS 1000u                    /* ~1 s before the line goes off (the same test) */
#define OMNG_LINE_DYING_GASP_DEFAULT false             /* D6 OPEN: off = 7.5.1 */

enum omng_line_why { OMNG_LINE_REREGISTER = 0, OMNG_LINE_REBOOT = 1, OMNG_LINE_UPGRADE = 2 };

struct omng_line_ops {
	/* one typed driver call: the driver's errorcode (0 = OK) or a negative errno. in/out through buf (len bytes). */
	int (*ioctl)(void *user, u32 req, void *buf, u32 len);
	void (*sleep_ms)(void *user, u32 ms);
	void *user;
};

struct omng_line_res {
	s8 o_state;            /* the PLOAM state read first (0-7), -1 unknown (read only when a Dying_Gasp is wanted) */
	s16 onu_id;            /* the ONU-ID the Dying_Gasp carried, -1 none sent */
	bool gasp_sent;        /* FIO_GTC_PLOAM_SEND answered 0 */
	bool line_asked;       /* the line was switched off by this call */
	bool line_off;         /* ... and reads back off */
	int rc;                /* 0 = what was asked was done; < 0 = a driver call failed (the last such) */
};

const char *omng_line_why_name(enum omng_line_why why);

/* The leave. Returns res->rc. Never sleeps unless a Dying_Gasp was sent. */
int omng_line_leave(const struct omng_line_ops *ops, enum omng_line_why why, bool dying_gasp, struct omng_line_res *res);

#if defined(__mips__)
/* The same on a /dev/onu0 of its own (a reboot / sysupgrade: the caller holds no handle). With dying_gasp false and a reboot
 * or upgrade it opens nothing (nothing to do). who names the caller in the one syslog line written when it acted. */
int omng_line_leave_dev(const char *who, enum omng_line_why why, bool dying_gasp);
#endif

#endif
