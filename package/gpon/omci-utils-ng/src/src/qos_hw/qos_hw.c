/* SPDX-License-Identifier: GPL-2.0-only */
/* qos_hw.c — `omng qos_hw`: the GPE's QoS configuration as the hardware holds it, one JSON document on stdout (TASKS #498
 * phase 5; contract DESIGN_LIVE_PAGES_498.md §17.2, the walk and its verbs: qh.h, notes: IMPL_QOS_HW.md).
 *
 *   qos_hw                      every T-CONT, enabled scheduler / shaper / queue (with its scheduler path), meter, GEM port
 *                               (with its US / DS GEM port table row: upstream queue, egress port, T-CONT) and used egress port
 *   qos_hw --gem-ids 1,2,…      look up only these GEM port IDs (<= 64) instead of walking all 4096
 *   qos_hw --gem-max N          walk GEM port IDs 0..N-1 only (0 = none)
 *
 * The driver CLI runs IN PROCESS on its own /dev/onu0 handle (no event mask: the driver keeps no FIFO for it). Read-only:
 * every command is a getter of qh_verbs[] (qh_cmd refuses anything else). ON DEMAND only — the rpcd plugin runs it when the
 * QoS panel opens and caches the answer 60 s; nothing runs it periodically.
 * Exit: 0 printed (a getter that failed is named in "errors") · 2 a usage error (W855: it was 1) or no ONU device (the document says so) ·
 * 3 the document did not fit / was not written.
 * NGD_SANDBOX build (tests only): the device is ./dev/onu0.live, the live sampler sandbox's fake driver (src/omci_ngd/ngd_drv.c).
 */
#include "qh.h"
#include "ngd_drv.h"
#include "omng_status.h"
#include "base/base.h"
#include "str/str.h"
#include "parse/parse.h"
#include "io/io.h"
#include "mono/mono.h"
#include "gpon/gpon.h"
#include <string.h>
#include <stdio.h>
#include <unistd.h>

_Static_assert(QH_REPLY_CAP == GPON_CLI_BUF, "the reply buffer is what gpon_cli requires");
static char reply[QH_REPLY_CAP];
static char out[512 * 1024];                       /* the largest walk (every GEM port ID valid) fits; real ones are ~50 KB */

/* W855: --help on stdout (rc 0); a usage error names what was wrong, the usage on stderr, rc 2 (it was 1, unnamed) */
static void usage_to(int fd)
{
	dprintf(fd, "usage: qos_hw [--gem-ids ID[,ID…] | --gem-max N]\n"
		      "  the GPE QoS configuration read back (getters only), one omci-ng/1 JSON document (tool qos_hw) on stdout\n"
		      "  --gem-ids: only these GEM port IDs (0-%u); --gem-max N: the IDs below N\n"
		      "  exit 0 ok, 2 a usage error or no ONU device, 3 output not written\n", QH_GEM_IDS - 1u);
}

static int usage_bad(const char *what, const char *arg)
{
	dprintf(2, "qos_hw: %s '%s'\n", what, arg);
	usage_to(2);
	return 2;
}

static long call(void *ctx, const char *cmd, char *rep, u32 cap)
{
	return ngd_drv_cli(NGD_DEV_ONU, *(int *)ctx, cmd, rep, cap);
}

static bool parse_ids(const char *s, u16 *ids, u32 *n, u32 max)
{
	*n = 0;
	while (*s) {
		const char *e;
		u32 v;
		if (*n >= max || parse_u32(s, &e, 10, &v) || v >= QH_GEM_IDS || e == s) return false;
		ids[(*n)++] = (u16)v;
		if (*e == ',') e++;
		else if (*e) return false;
		s = e;
	}
	return *n > 0;
}

int main(int argc, char **argv, char **envp)
{
	static u16 ids[64];
	struct qh_opts o = { QH_GEM_IDS, NULL, 0 };
	struct qh_io io;
	strbuf sb;
	int fd, rc = 0;
	(void)envp;
	for (int i = 1; i < argc; i++) {
		if (str_eq(argv[i], "--gem-ids") && i + 1 < argc) {
			if (!parse_ids(argv[++i], ids, &o.n_gem_ids, ARRAY_LEN(ids)))
				return usage_bad("--gem-ids takes up to 64 GEM port IDs, comma-separated, each below the limit, not", argv[i]);
			o.gem_ids = ids;
		} else if (str_eq(argv[i], "--gem-max") && i + 1 < argc) {
			if (parse_u32_full(argv[++i], 10, &o.gem_id_end) || o.gem_id_end > QH_GEM_IDS)
				return usage_bad("--gem-max takes a number up to the GEM port ID count, not", argv[i]);
		} else if (str_eq(argv[i], "--help") || str_eq(argv[i], "-h")) {
			usage_to(1);
			return 0;
		} else if (str_eq(argv[i], "--gem-ids") || str_eq(argv[i], "--gem-max")) {
			return usage_bad("this option needs a value:", argv[i]);
		} else {
			return usage_bad("unknown argument", argv[i]);
		}
	}
	memset(&io, 0, sizeof io);
	io.call = call;
	io.reply = reply;
	io.cap = sizeof reply;
	io.now_ms = mono_ms;
	sb_init(&sb, out, sizeof out);
	omng_env_open(&sb, "qos_hw", "omci-utils-ng qos_hw " QH_VERSION, getpid());
	sb_puts(&sb, ",\"qos_hw\":");
	fd = ngd_drv_open_live(NGD_DEV_ONU);
	if (fd < 0) {
		sb_puts(&sb, "{\"tconts\":[],\"gem_ports\":[],\"queues\":[],\"schedulers\":[],\"shapers\":[],\"meters\":[],"
				"\"egress_ports\":[],\"calls\":0,\"errors\":[\"no_device\"],\"cost_ms\":0}");
		rc = 2;
		/* W855: a failure is said on stderr too (the document carries no_device) */
		dprintf(2, "qos_hw: cannot open the GPON driver (/dev/onu0); the document says no_device\n");
	} else {
		io.ctx = &fd;
		qh_collect(&io, &sb, &o);
		ngd_drv_close(fd);
	}
	{
		u64 now = mono_ms();
		omng_env_close(&sb, 0, (u32)(now / 1000u));
	}
	if (!sb_ok(&sb)) {
		dprintf(2, "qos_hw: the document does not fit in %u bytes\n", (u32)sizeof out);
		return 3;
	}
	if (io_write_all(1, sb.buf, sb.len) != (long)sb.len) return 3;
	return rc;
}
