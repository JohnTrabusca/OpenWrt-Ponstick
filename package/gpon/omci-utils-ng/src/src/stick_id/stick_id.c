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

#define SID_UBOOT_CAP (1u << 20)
#define SID_TEXT_CAP  (64u << 10)
#define SID_CHUNK     (64u << 10)

static const char *g_root = "";
static char g_cmdline[4096], g_mtd[4096], g_model[256], g_boot_id[64], g_rec[256], g_sfp[32768];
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

static bool path(char *out, u32 cap, const char *p)
{
	strbuf sb;
	sb_init(&sb, out, cap);
	sb_puts(&sb, g_root);
	sb_puts(&sb, p);
	return sb_ok(&sb);
}

/* a whole small file (NUL-terminated); -1 absent / unreadable */
static long rd(const char *p, char *buf, u32 cap)
{
	char full[256];
	if (!path(full, sizeof full, p)) return -1;
	long n = io_read_file(full, buf, cap - 1);
	if (n < 0) return -1;
	buf[n] = 0;
	return n;
}

/* the U-Boot partition: /proc/mtd's "uboot" (U-Boot's own name, from its mtdparts) or mtd0 */
static void uboot_dev(void)
{
	long n = rd("/proc/mtd", g_mtd, sizeof g_mtd);
	u32 idx = 0;
	if (n > 0) {
		struct mtd_row r[32];
		u32 k = mtd_rows(g_mtd, (size_t)n, r, ARRAY_LEN(r));
		int i = k <= ARRAY_LEN(r) ? mtd_row_find(r, k, "uboot") : -1;   /* one row named so (lib/mtd), else mtd0 */
		if (i >= 0) idx = r[i].idx;
	}
	char p[32];
	strbuf sb;
	sb_init(&sb, p, sizeof p);
	sb_printf(&sb, "/dev/mtd%u", idx);
	path(g_dev, sizeof g_dev, p);
}

static void read_uboot(struct sid_in *in, u8 *m, const char *dev)
{
	static struct ui u;
	int fd = open(dev, O_RDONLY | O_CLOEXEC | O_LARGEFILE, 0);
	in->uboot_dev = dev;
	if (fd < 0) { in->errs[in->nerrs++] = "uboot_open_failed"; return; }
	s64 sz = lseek(fd, 0, SEEK_END);          /* an mtd char device answers its size (mtdchar_lseek) */
	u32 got = 0;
	const char *fail = NULL;
	if (sz <= 0) fail = "uboot_empty";
	else if ((u64)sz > SID_UBOOT_CAP) fail = "uboot_too_big";
	else
		while (got < (u64)sz) {
			u32 n = (u32)MIN((u64)SID_CHUNK, (u64)sz - got);
			if (io_pread_full(fd, m + got, n, (s64)got) != (long)n) { fail = "uboot_read_failed"; break; }
			got += n;
		}
	close(fd);
	if (fail) { in->errs[in->nerrs++] = fail; return; }
	ui_init(&u, m, got, (u64)sz);
	ui_inspect(&u);
	in->uboot_read = true;
	in->uboot_bytes = got;
	memcpy(in->uboot_sha256, u.d_whole.sha256, 32);
	if (u.nbanners && u.banners[0].release.len && u.banners[0].release.len < sizeof g_release) {
		memcpy(g_release, u.buf + u.banners[0].release.off, u.banners[0].release.len);
		g_release[u.banners[0].release.len] = 0;
		in->uboot_release = g_release;
	}
}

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
	else uboot_dev();
	read_uboot(&in, m, g_dev);
	/* S2 */
	long n = rd("/proc/cmdline", g_cmdline, sizeof g_cmdline);
	if (n >= 0) { in.cmdline = g_cmdline; in.cmdline_len = (u32)n; }
	else in.errs[in.nerrs++] = "cmdline_unreadable";
	/* the firmware's own model */
	n = rd("/proc/device-tree/model", g_model, sizeof g_model);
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
	} else {
		in.env_source = "uenv";
		int r = omng_uenv_open(&x, envcfg, envlock, 0, false, OMNG_UENV_RT_LOCK, NULL);
		if (r == 0) {
			const u8 *data = x.e.img[x.e.current] + (x.e.redundant ? 5 : 4);
			u32 dlen = x.e.envsize - (x.e.redundant ? 5 : 4);
			for (const char *e = uenv_next(data, dlen, NULL); e; e = uenv_next(data, dlen, e)) {
				if (in.nenv == SID_MAX_ENV) { in.env_cut = true; break; }
				const char *q = strchr(e, '=');
				if (!q || q == e) continue;
				g_kv[in.nenv].k = e;
				g_kv[in.nenv].kl = (u32)(q - e);
				g_kv[in.nenv].v = q + 1;
				g_kv[in.nenv].vl = (u32)strlen(q + 1);
				in.nenv++;
			}
			in.env = g_kv;
			in.env_readable = true;
			omng_uenv_unlock(&x);                     /* the images stay mapped (a snapshot) until the release below */
		} else
			in.errs[in.nerrs++] = "env_unreadable";
	}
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
