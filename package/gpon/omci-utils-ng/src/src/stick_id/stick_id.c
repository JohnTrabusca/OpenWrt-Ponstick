/* SPDX-License-Identifier: GPL-2.0-only */
/* stick_id.c — `omng stick_id [--json]`: which FALC ON SFP stick is this (TASKS #640, W847; the verdicts: sid.h; the document:
 * STATUS_SCHEMA.md §33). Without --json a short summary that carries DIAGNOSTIC values only (the logger stores it as printed).
 *
 * READ-ONLY by construction: every input is opened O_RDONLY — the U-Boot partition (the mtd /proc/mtd names "uboot", else
 * /dev/mtd0; read whole, as `omng uboot_inspect` does), /proc/cmdline, /proc/mtd, /proc/device-tree/model,
 * /proc/sys/kernel/random/boot_id, /var/run/omci-ng/sfp_i2c.hw_eeprom (the record `sfp_i2c -d yes` writes after its boot-time
 * EEPROM check) and /var/run/omci-ng/sfp_i2c.json — and the U-Boot environment through omci-utils-ng's env layer (both copies
 * read, U-Boot's selection; the only file opened for writing is fw_printenv's own lock file, /var/lock/fw_printenv.lock, taken
 * for the read as fw_printenv takes it). No ioctl but the env layer's MEMGETINFO on the env mtd; nothing probes the I2C bus.
 * Test options (never used on the unit): --root DIR prefixes every path above; --uboot FILE; --env-text FILE (fw_printenv's
 * name=value lines instead of the env — what a read-only capture of another unit gives); --env-config / --env-lock (the env
 * layer on a file image).
 * rc: 0 a document / summary was printed (it may carry errors) · 1 it could not be rendered · 2 usage. */
#include "sid.h"
#include "sid_read.h"
#include "omng_status.h"
#include "omng_env.h"
#include "mtd/mtd.h"
#include "ui.h"
#include "str/str.h"
#include "parse/parse.h"
#include "io/io.h"
#include "mono/mono.h"
#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>

#define SID_TEXT_CAP  (64u << 10)

static const char *g_root = "";
static char g_cmdline[4096], g_model[256], g_boot_id[64], g_rec[256], g_sfp[32768];
static struct sid_kv g_kv[SID_MAX_ENV];
static char g_dev[160], g_release[64];

static void usage_fd(int fd);
static void usage(void) { usage_fd(2); }
static void usage_fd(int fd)
{
	io_write_str(fd, "usage: stick_id [--json]\n"
	                "  which FALC ON SFP stick this is: the board (U-Boot and its flash map), the EEPROM (a physical chip or\n"
	                "  emulated, from this boot's EEPROM check) and the maker's factory marks; everything is only read\n");
}

/* a whole small file under --root (NUL-terminated); -1 absent / unreadable */
static long rd(const char *p, char *buf, u32 cap) { return sid_read_small(g_root, p, buf, cap); }

int main(int argc, char **argv, char **envp)
{
	u64 t0 = mono_ms();
	bool json = false;
	const char *uboot = NULL, *env_text = NULL, *envcfg = NULL, *envlock = NULL;
	for (int i = 1; i < argc; i++) {
		const char *a = argv[i];
		if (str_eq(a, "--json")) json = true;
		else if (str_eq(a, "--root") && i + 1 < argc) g_root = argv[++i];
		else if (str_eq(a, "--uboot") && i + 1 < argc) uboot = argv[++i];
		else if (str_eq(a, "--env-text") && i + 1 < argc) env_text = argv[++i];
		else if (str_eq(a, "--env-config") && i + 1 < argc) envcfg = argv[++i];
		else if (str_eq(a, "--env-lock") && i + 1 < argc) envlock = argv[++i];
		else if (str_eq(a, "--help") || str_eq(a, "-h")) { usage_fd(1); return 0; }   /* W855 */
		else {                                                                        /* W855: named */
			dprintf(2, "stick_id: %s '%s'\n", a[0] == '-' ? "unknown option (or it needs a value)" : "unexpected argument",
				a);
			usage();
			return 2;
		}
	}
	u8 *m = mmap(NULL, SID_UBOOT_CAP + SID_JSON_CAP + SID_TEXT_CAP, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (m == MAP_FAILED) {
		io_write_str(2, "stick_id: out of memory\n");
		return 1;
	}
	static struct sid_in in;
	static struct sid_out o;
	/* S1 */
	if (uboot) strlcpy(g_dev, uboot, sizeof g_dev);
	else sid_uboot_dev(g_root, g_dev, sizeof g_dev);
	sid_read_uboot(&in, m, g_dev, g_release, sizeof g_release);
	/* S2 */
	sid_read_cmdline(&in, g_root, g_cmdline, sizeof g_cmdline);
	/* the firmware's own model */
	long n = rd("/proc/device-tree/model", g_model, sizeof g_model);
	if (n > 0) { in.dt_model = g_model; in.dt_model_len = (u32)n; }
	/* S3: this boot's EEPROM-check record and the daemon's status (never the bus) */
	n = rd("/proc/sys/kernel/random/boot_id", g_boot_id, sizeof g_boot_id);
	if (n > 0) {
		for (long i = 0; i < n; i++) if (g_boot_id[i] == '\n' || g_boot_id[i] == ' ') { g_boot_id[i] = 0; break; }
		in.boot_id = g_boot_id;
	}
	n = rd(OMNG_STATUS_DIR "/sfp_i2c.hw_eeprom", g_rec, sizeof g_rec);
	if (n >= 0) { in.hw_rec = g_rec; in.hw_rec_len = (u32)n; }
	n = rd(OMNG_STATUS_DIR "/sfp_i2c.json", g_sfp, sizeof g_sfp);
	if (n > 0) { in.sfp_json = g_sfp; in.sfp_json_len = (u32)n; }
	/* S4: the env (names and the factory values; the reduction to codes happens in the core) */
	char *text = (char *)m + SID_UBOOT_CAP + SID_JSON_CAP;
	struct omng_uenv x = { .mem = NULL };
	if (env_text) {
		long t = io_read_file(env_text, text, SID_TEXT_CAP - 1);
		in.env_source = "text";
		if (t >= 0) {
			text[t] = 0;
			in.nenv = sid_env_parse_text(text, (u32)t, g_kv, SID_MAX_ENV, &in.env_cut);
			in.env = g_kv;
			in.env_readable = true;
		} else
			in.errs[in.nerrs++] = "env_unreadable";
	} else
		sid_read_env(&in, &x, envcfg, envlock, g_kv);
	sid_eval(&in, &o);

	u64 t1 = mono_ms();
	struct sid_cost c = { (u32)(t1 - t0), getpid(), (u32)((t1 - t0) / 1000u), (u32)(t1 / 1000u) };
	strbuf sb;
	sb_init(&sb, (char *)m + SID_UBOOT_CAP, SID_JSON_CAP);
	if (json) sid_render_json(&in, &o, &c, &sb);
	else sid_render_text(&in, &o, &sb);
	omng_uenv_release(&x);
	if (!sb_ok(&sb)) {
		io_write_str(2, "stick_id: the document does not fit\n");
		return 1;
	}
	return io_write_all(1, sb.buf, sb.len) < 0 ? 1 : 0;
}
