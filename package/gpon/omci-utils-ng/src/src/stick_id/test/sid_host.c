/* SPDX-License-Identifier: GPL-2.0-only */
/* sid_host.c — TEST ONLY: `omng stick_id`'s PURE core (sid_core.c + uboot_inspect's ui_core.c) on the host with ASan/UBSan.
 *
 *   sid_host --root DIR [--uboot FILE] [--env-text FILE] [--json]     the applet's inputs as stick_id.c reads them under
 *            --root (the env only as text): the same document / summary, cost fields aside
 *   sid_host ... --uboot-sha HEX                                        W1183: the partition's sha256 AS GIVEN (64 hex) instead
 *            of the file's — a board whose U-Boot bytes are not in the tree (the G-010S-A's: a tester's private dump), its
 *            release banner still read from --uboot's bytes. The verdict logic is what is tested; the applet never takes it
 *   sid_host ... --chipless                                             W1244: sid_chipless_model's answer on the inputs (the
 *            model, or "-") instead of the document — what sfp_i2c refuses sfp_eeprom.default.a0_source 'chip' on; and on a
 *            second line sid_chip_model's (what it refuses 'emulated' on)
 *   sid_host --fuzz N --root DIR [--uboot FILE] --env-text FILE         N rounds of byte mutations of every text input
 *            (env, cmdline, record, sfp_i2c.json, model); each round renders both outputs (the sanitizers abort on a memory
 *            error); prints "fuzz ok N"
 */
#include "sid.h"
#include "ui.h"
#include "omng_status.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *slurp(const char *root, const char *p, u32 *len)
{
	char full[512];
	snprintf(full, sizeof full, "%s%s", root ? root : "", p);
	FILE *f = fopen(full, "rb");
	if (!f) return NULL;
	char *b = malloc(1 << 20);
	size_t n = fread(b, 1, (1 << 20) - 1, f);
	fclose(f);
	b[n] = 0;
	*len = (u32)n;
	return b;
}

static struct ui g_u;
static struct sid_kv g_kv[SID_MAX_ENV];
static char g_rel[64];

static int hexval(char c)
{
	return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
}

static void load(struct sid_in *in, const char *root, const char *uboot, const char *envf, char **bufs, const char *sha)
{
	memset(in, 0, sizeof *in);
	u32 n = 0;
	char *ub = slurp("", uboot, &n);
	in->uboot_dev = uboot;
	if (ub && n) {
		ui_init(&g_u, (const u8 *)ub, n, n);
		ui_inspect(&g_u);
		in->uboot_read = true;
		in->uboot_bytes = n;
		memcpy(in->uboot_sha256, g_u.d_whole.sha256, 32);
		for (u32 i = 0; sha && i < 32; i++)
			in->uboot_sha256[i] = (u8)(hexval(sha[2 * i]) << 4 | hexval(sha[2 * i + 1]));
		if (g_u.nbanners && g_u.banners[0].release.len && g_u.banners[0].release.len < sizeof g_rel) {
			memcpy(g_rel, ub + g_u.banners[0].release.off, g_u.banners[0].release.len);
			g_rel[g_u.banners[0].release.len] = 0;
			in->uboot_release = g_rel;
		}
	} else
		in->errs[in->nerrs++] = ub ? "uboot_empty" : "uboot_open_failed";
	bufs[0] = ub;
	if ((bufs[1] = slurp(root, "/proc/cmdline", &n))) { in->cmdline = bufs[1]; in->cmdline_len = n; }
	else in->errs[in->nerrs++] = "cmdline_unreadable";
	if ((bufs[2] = slurp(root, "/proc/device-tree/model", &n)) && n) { in->dt_model = bufs[2]; in->dt_model_len = n; }
	if ((bufs[3] = slurp(root, "/proc/sys/kernel/random/boot_id", &n)) && n) {
		for (u32 i = 0; i < n; i++) if (bufs[3][i] == '\n' || bufs[3][i] == ' ') { bufs[3][i] = 0; break; }
		in->boot_id = bufs[3];
	}
	if ((bufs[4] = slurp(root, OMNG_STATUS_DIR "/sfp_i2c.hw_eeprom", &n))) { in->hw_rec = bufs[4]; in->hw_rec_len = n; }
	if ((bufs[5] = slurp(root, OMNG_STATUS_DIR "/sfp_i2c.json", &n)) && n) { in->sfp_json = bufs[5]; in->sfp_json_len = n; }
	in->env_source = "text";
	if (envf && (bufs[6] = slurp("", envf, &n))) {
		in->nenv = sid_env_parse_text(bufs[6], n, g_kv, SID_MAX_ENV, &in->env_cut);
		in->env = g_kv;
		in->env_readable = true;
	} else {
		bufs[6] = NULL;
		in->errs[in->nerrs++] = "env_unreadable";
	}
}

static void mutate(char *b, u32 n, unsigned *seed)
{
	if (!b || !n) return;
	u32 k = 1 + (u32)(rand_r(seed) % 8);
	for (u32 i = 0; i < k; i++) {
		u32 at = (u32)rand_r(seed) % n;
		switch (rand_r(seed) % 4) {
		case 0: b[at] = (char)(rand_r(seed) & 0xff); break;
		case 1: b[at] = '='; break;
		case 2: b[at] = '\n'; break;
		default: b[at] = 0; break;
		}
	}
}

int main(int argc, char **argv)
{
	const char *root = "", *uboot = "/nonexistent", *envf = NULL, *sha = NULL;
	bool json = false, chipless = false;
	long fuzz = -1;
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--root") && i + 1 < argc) root = argv[++i];
		else if (!strcmp(argv[i], "--uboot") && i + 1 < argc) uboot = argv[++i];
		else if (!strcmp(argv[i], "--env-text") && i + 1 < argc) envf = argv[++i];
		else if (!strcmp(argv[i], "--uboot-sha") && i + 1 < argc) {
			sha = argv[++i];
			bool ok = strlen(sha) == 64;
			for (u32 k = 0; ok && k < 64; k++) ok = hexval(sha[k]) >= 0;
			if (!ok) { fprintf(stderr, "sid_host: --uboot-sha needs 64 lowercase hex\n"); return 2; }
		} else if (!strcmp(argv[i], "--json")) json = true;
		else if (!strcmp(argv[i], "--chipless")) chipless = true;
		else if (!strcmp(argv[i], "--fuzz") && i + 1 < argc) fuzz = atol(argv[++i]);
		else { fprintf(stderr, "sid_host: bad argument %s\n", argv[i]); return 2; }
	}
	static struct sid_in in;
	static struct sid_out o;
	static char out[SID_JSON_CAP];
	char *bufs[7] = { 0 };
	load(&in, root, uboot, envf, bufs, sha);
	struct sid_cost c = { 0, 1, 0, 0 };
	if (fuzz < 0) {
		sid_eval(&in, &o);
		if (chipless) {
			const char *m = sid_chipless_model(&o), *c = sid_chip_model(&o);
			printf("%s\n%s\n", m ? m : "-", c ? c : "-");
			return 0;
		}
		strbuf sb;
		sb_init(&sb, out, sizeof out);
		if (json) sid_render_json(&in, &o, &c, &sb);
		else sid_render_text(&in, &o, &sb);
		if (!sb_ok(&sb)) { fprintf(stderr, "sid_host: overflow\n"); return 1; }
		fwrite(sb.buf, 1, sb.len, stdout);
		return 0;
	}
	unsigned seed = 1;
	static struct sid_in mi;
	for (long r = 0; r < fuzz; r++) {
		char *mb[7] = { 0 };
		u32 n;
		/* fresh copies of every text input, mutated */
		mi = in;
		const char *srcs[5] = { in.cmdline, in.dt_model, in.hw_rec, in.sfp_json, bufs[6] };
		u32 lens[5] = { in.cmdline_len, in.dt_model_len, in.hw_rec_len, in.sfp_json_len, bufs[6] ? (u32)strlen(bufs[6]) : 0 };
		for (int k = 0; k < 5; k++) {
			if (!srcs[k]) continue;
			n = lens[k];
			mb[k] = malloc(n + 1);
			memcpy(mb[k], srcs[k], n);
			mb[k][n] = 0;
			mutate(mb[k], n, &seed);
		}
		if (mb[0]) mi.cmdline = mb[0];
		if (mb[1]) mi.dt_model = mb[1];
		if (mb[2]) mi.hw_rec = mb[2];
		if (mb[3]) mi.sfp_json = mb[3];
		static struct sid_kv kv[SID_MAX_ENV];
		if (mb[4]) { mi.nenv = sid_env_parse_text(mb[4], lens[4], kv, SID_MAX_ENV, &mi.env_cut); mi.env = kv; }
		sid_eval(&mi, &o);
		strbuf sb;
		sb_init(&sb, out, sizeof out);
		sid_render_json(&mi, &o, &c, &sb);
		sb_init(&sb, out, sizeof out);
		sid_render_text(&mi, &o, &sb);
		for (int k = 0; k < 5; k++) free(mb[k]);
	}
	printf("fuzz ok %ld\n", fuzz);
	for (int k = 0; k < 7; k++) free(bufs[k]);
	return 0;
}
