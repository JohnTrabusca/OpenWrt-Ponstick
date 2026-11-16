/* SPDX-License-Identifier: GPL-2.0-only */
/* mibdump.c — the host half of `make test-mib_build_equiv` (TASKS #619; mib_build_equiv.py drives it).
 *
 *   omcid_mibdump --root DIR [--doc FILE] [--export FILE] [-- <omcid options>]
 *
 * Builds omcid's MIB exactly as the daemon's start does — the SAME option parse (omcid_opts_parse), the SAME configuration
 * resolution (omcid_cfg_resolve: no -p = the UCI start, -p = the argv start), the SAME template loader and transform
 * stage (omcid_mibfile_load_x), the SAME init sequence (omci_api_init_seq + mib_init_ex) — on a fake device, and prints
 * everything an OLT or the driver could tell apart, one fact per line:
 *   opts <the effective options, -p's path excluded>     path <the template path>
 *   log <a decision line omcid prints (omcid_cfg_log)>
 *   create <class> <instance> <flags> <image hex>        every mib_me_create_ex the LOADER made, in order (the image handed
 *                                                         to the class's init: the transform stage's output; --wrap)
 *   me <class> <instance> <flags> <data hex>             the MIB after the build, class / instance order
 *   ioctl <fd> <cmd> <size> <request hex>                the device stream of the init sequence + the build
 *   upload <n> <content hex>                             the MIB upload's answer (n = -1) and every upload-next's (baseline)
 * --doc FILE: also write the status document /var/run/omci-ng/omcid.json would hold after this start (STATUS_SCHEMA.md §24:
 * the daemon's own renderer, omcid_cfg_render + omcid_api_doc_append; pid 1, the times 0) — `make test-omcid-json` validates it against the schema.
 * --export FILE: also write the export of the profile this start resolved (W1189: omcid_profile_export, what `ubus call omcid
 * profile_export` answers) — the gate profile_fields_check.py reads it (clause E); rc 2 when there is none.
 * DIR stands for the unit's root: etc/config/<pkg> + tmp/.uci/<pkg> (the uci CLI's view: the file + its saved delta),
 * w532/env (fw_printenv's lines, the first "name=" wins — vendor_init_equiv.py's stub), etc/mibs/<name>.ini, and any -p path.
 * The device answers like the unit test's recorder (capability 256 256 1 0 88 2594 4; port map {8, 0 .. 7}; every other
 * read zeros); no EEPROM hook (the ONU-G / ONU2-G inits keep the template's identity bytes, so the transform shows).
 * rc 0 printed · 1 the build failed (printed as `error …`) · 2 usage / unreadable input.
 * LIMITS: UCI is read with ucf (the libuci model of ucf.h), the daemon reads it with libuci; the env with the 64-byte
 * cap of the daemon's fw_printenv read. The extended (0x0B) upload is not printed (the same snapshot, packed otherwise).
 */
#include "omcid.h"
#include "omcid_config.h"
#include "omcid_profile.h"   /* W1189: --export */
#include "omcid_equip.h"
#include "omcid_ubusapi.h"   /* TASKS #632 N1.1: the facts the document carries (session, mib_state, olt) */
#include "pol/pol_det.h"     /* TASKS #632 N2.7: ... and the engine's detectors (detect) */
#include "omcid_facts.h"     /* W906: one renderer */
#include "omcid_rbjson.h"    /* W906: the document's text from the builder the daemon's `status` uses */
#include "ucf/ucf.h"
#include "../../common/omng_status.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "str/str.h"
#include "arena/arena.h"
#include "ucf/ucf.h"

static const char *g_root = "";
static FILE *g_out;

static long slurp(const char *rel, char *buf, u32 cap)
{
	char p[512];
	FILE *f;
	size_t n;
	snprintf(p, sizeof p, "%s%s%s", g_root, rel[0] == '/' ? "" : "/", rel);
	f = fopen(p, "rb");
	if (!f)
		return -1;
	n = fread(buf, 1, cap - 1, f);
	fclose(f);
	buf[n] = 0;
	return (long)n;
}

/* ----------------------------------------------------------------------------- the inputs (struct omcid_cfg_io) */
static long io_uci_get(void *user, const char *path, char *out, u32 cap)
{
	static char file[65536], delta[16384], arena_mem[1 << 18];
	char pk[64], frel[96];
	const char *dot1, *dot2;
	struct arena a;
	ucf_pkg p;
	strbuf sb;
	long n;
	int rc;
	(void)user;
	dot1 = strchr(path, '.');
	dot2 = dot1 ? strchr(dot1 + 1, '.') : NULL;
	if (!dot1 || !dot2 || (size_t)(dot1 - path) >= sizeof pk)
		return -1;
	memcpy(pk, path, (size_t)(dot1 - path));
	pk[dot1 - path] = 0;
	arena_init(&a, arena_mem, sizeof arena_mem);
	if (ucf_init(&p, &a, pk))
		return -1;
	snprintf(frel, sizeof frel, "etc/config/%s", pk);
	n = slurp(frel, file, sizeof file);
	if (n >= 0 && ucf_parse(&p, file, (u32)n))
		return -1;            /* a file libuci refuses: every get fails */
	snprintf(frel, sizeof frel, "tmp/.uci/%s", pk);
	n = slurp(frel, delta, sizeof delta);
	if (n > 0) {
		u32 ap = 0, sk = 0;
		(void)ucf_apply_delta(&p, delta, (u32)n, &ap, &sk);
	}
	{
		char sec[64], opt[64];
		size_t sl = (size_t)(dot2 - dot1 - 1);
		if (sl >= sizeof sec || strlen(dot2 + 1) >= sizeof opt)
			return -1;
		memcpy(sec, dot1 + 1, sl);
		sec[sl] = 0;
		strcpy(opt, dot2 + 1);
		sb_init(&sb, out, cap);
		rc = ucf_get_joined(&p, sec, opt, &sb);
	}
	if (rc < 0) {
		out[0] = 0;
		return -1;
	}
	return (long)sb.len;
}

/* the daemon's hook_env_get over vendor_init_equiv's fw_printenv stub: the first "name=" line; nothing / no '=' value ->
 * absent; at most 64 characters */
static int io_env_get(void *user, const char *name, char *out, u32 cap)
{
	static char env[8192];
	long n = slurp("w532/env", env, sizeof env);
	size_t nl = strlen(name);
	(void)user;
	if (n < 0)
		return OMCID_ENV_ABSENT;
	for (char *l = env; *l;) {
		char *e = strchr(l, '\n');
		size_t ll = e ? (size_t)(e - l) : strlen(l);
		if (ll > nl && !strncmp(l, name, nl) && l[nl] == '=') {
			const char *v = l + nl + 1;
			u32 k = 0;
			if (ll == nl + 1)
				return OMCID_ENV_ABSENT;
			for (u32 i = 0; i < cap; i++)
				out[i] = 0;
			while (k < 64u && k < cap && (size_t)(v - l) + k < ll) {
				out[k] = v[k];
				k++;
			}
			return 0;
		}
		if (!e)
			break;
		l = e + 1;
	}
	return OMCID_ENV_ABSENT;
}

static bool io_is_file(void *user, const char *path)
{
	char p[512];
	struct stat st;
	(void)user;
	snprintf(p, sizeof p, "%s%s", g_root, path);
	return stat(p, &st) == 0 && S_ISREG(st.st_mode);
}

/* ----------------------------------------------------------------------------- the device */
static int dev_issue(struct omci_ctx *ctx, int fd, u32 cmd, void *data, u32 size)
{
	(void)ctx;
	fprintf(g_out, "ioctl %d 0x%08x %u ", fd, cmd, size);
	for (u32 i = 0; data && i < size; i++)
		fprintf(g_out, "%02x", ((const u8 *)data)[i]);
	fputc('\n', g_out);
	if (data && size && ((cmd >> 29) & 2u)) {
		u32 *w = (u32 *)data;
		u8 *b = (u8 *)data;
		memset(data, 0, size);
		if (cmd == OMCID_IOC_GPE_CAPABILITY_GET && size >= 28) {
			w[0] = 256; w[1] = 256; w[2] = 1; w[3] = 0; w[4] = 88; w[5] = 2594; w[6] = 4;
		} else if (cmd == OMCID_IOC_ONU_PORTMAP_GET && size >= 9) {
			b[0] = 8;   /* data_8g_4q.ini describes 8 LAN ports (the unit test's corpus run uses 8 too) */
			for (u8 i = 0; i < 8; i++)
				b[1 + i] = i;
		}
	}
	return 0;
}
static int dev_onu(struct omci_ctx *ctx, u32 cmd, void *data, u32 size) { return dev_issue(ctx, OMCID_FD_ONU, cmd, data, size); }
static int dev_optic(struct omci_ctx *ctx, u32 cmd, void *data, u32 size) { return dev_issue(ctx, OMCID_FD_OPTIC, cmd, data, size); }

/* every mib_me_create_ex the loader makes (omcid_mibfile.c -> omcid_mib.c is a cross-object call: --wrap sees it) */
struct me *__real_mib_me_create_ex(struct omci_ctx *ctx, struct mib *m, u16 class_id, u16 instance, u32 flags,
				   const u8 *init_data, int *err);
struct me *__wrap_mib_me_create_ex(struct omci_ctx *ctx, struct mib *m, u16 class_id, u16 instance, u32 flags,
				   const u8 *init_data, int *err);
struct me *__wrap_mib_me_create_ex(struct omci_ctx *ctx, struct mib *m, u16 class_id, u16 instance, u32 flags,
				   const u8 *init_data, int *err)
{
	fprintf(g_out, "create %u %u 0x%x ", class_id, instance, flags);
	for (u32 i = 0; init_data && i < OMCID_ME_DATA_MAX; i++)
		fprintf(g_out, "%02x", init_data[i]);
	fputc('\n', g_out);
	return __real_mib_me_create_ex(ctx, m, class_id, instance, flags, init_data, err);
}

/* ----------------------------------------------------------------------------- the build */
static struct omcid_opts g_opts;
static struct omcid_cfg g_cfg;
static char g_tmpl[65536];
static struct omcid_mibfile_res g_res;

static int tmpl_load(struct omci_ctx *ctx, struct mib *mib)
{
	long n = slurp(g_opts.mib_path ? g_opts.mib_path : "/etc/mib.ini", g_tmpl, sizeof g_tmpl);
	if (n < 0) {
		fprintf(g_out, "error Can't open config file %s\n", g_opts.mib_path ? g_opts.mib_path : "/etc/mib.ini");
		return -1;
	}
	return omcid_mibfile_load_x(ctx, mib, g_tmpl, (u32)n, &g_res, g_cfg.from_uci ? &g_cfg.xf : NULL);
}

static void say_line(void *user, const char *line)
{
	(void)user;
	fprintf(g_out, "log %s\n", line);
}

static int upload(struct omci_ctx *ctx, struct mib *m)
{
	u8 req[OMCI_BASELINE_LEN], rsp[OMCI_FRAME_MAX], c[2];
	struct omci_msg r;
	int n;
	u32 cnt;
	(void)omci_frame_baseline(req, 0x10, OMCI_ACT_MIB_UPLOAD | OMCI_MT_AR, 2, 0, NULL, 0);
	n = msg_handle(ctx, m, req, OMCI_BASELINE_LEN, rsp, sizeof rsp);
	if (n <= 0 || omci_parse(rsp, (u32)n, &r) != 0) {
		fprintf(g_out, "upload -1 none\n");
		return -1;
	}
	cnt = (u32)r.content[0] << 8 | r.content[1];
	fprintf(g_out, "upload -1 %u\n", cnt);
	for (u32 i = 0; i < cnt; i++) {
		c[0] = (u8)(i >> 8);
		c[1] = (u8)i;
		(void)omci_frame_baseline(req, (u16)(0x100 + i), OMCI_ACT_MIB_UPLOAD_NEXT | OMCI_MT_AR, 2, 0, c, 2);
		n = msg_handle(ctx, m, req, OMCI_BASELINE_LEN, rsp, sizeof rsp);
		if (n <= 0 || omci_parse(rsp, (u32)n, &r) != 0) {
			fprintf(g_out, "upload %u none\n", i);
			continue;
		}
		fprintf(g_out, "upload %u ", i);
		for (u32 k = 0; k < 32; k++)
			fprintf(g_out, "%02x", r.content[k]);
		fputc('\n', g_out);
	}
	return 0;
}

/* TASKS #632 N2.7: omcid.json's detect at the start (nothing seen yet): the daemon's renderer (omcid_facts.c, called by
 * omcid_det_facts) on the pure machine's start state */
static void doc_detect(const struct omcid_rb_ops *rb)
{
	static struct pol_det d;
	pol_det_init(&d);
	omcid_detect_render(rb, &d);
}

int main(int argc, char **argv)
{
	static struct mib m;
	static struct omci_ctx ctx;
	static char *cargv[64];
	static const struct omcid_cfg_io io = { NULL, io_uci_get, io_env_get, io_is_file, NULL };   /* no netifd: the rule over the configuration (W1035) */
	const char *doc = NULL, *exp = NULL;
	int i, n = 0, rc;
	g_out = stdout;
	for (i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--root") && i + 1 < argc)
			g_root = argv[++i];
		else if (!strcmp(argv[i], "--doc") && i + 1 < argc)
			doc = argv[++i];
		else if (!strcmp(argv[i], "--export") && i + 1 < argc)
			exp = argv[++i];
		else if (!strcmp(argv[i], "--"))
			break;
		else {
			fprintf(stderr, "usage: omcid_mibdump --root DIR [--doc FILE] [--export FILE] [-- <omcid options>]\n");
			return 2;
		}
	}
	/* the daemon's parse (omcid_main.c): silently first, then the UCI start's words in front of the real ones */
	cargv[n++] = (char *)"omcid";
	for (int k = i + 1; k < argc && n < 63; k++)
		cargv[n++] = argv[k];
	if (omcid_opts_parse(&g_opts, n, cargv, NULL)) {
		fprintf(stderr, "omcid_mibdump: the options end the daemon (help / version / a bad value)\n");
		return 2;
	}
	omcid_cfg_resolve(&g_cfg, g_opts.given, &io);
	if (g_cfg.from_uci) {
		static char *uargv[OMCID_CFG_ARGV_MAX + 64];
		int un = 0;
		uargv[un++] = (char *)"omcid";
		for (int k = 0; k < g_cfg.argc; k++)
			uargv[un++] = (char *)g_cfg.argv[k];
		for (int k = 1; k < n && un < (int)(sizeof uargv / sizeof uargv[0]); k++)
			uargv[un++] = cargv[k];
		if (omcid_opts_parse(&g_opts, un, uargv, NULL)) {
			printf("error the resolved options end the daemon (an invalid value)\n");
			return 1;
		}
	}
	fprintf(g_out, "opts dbg=%d omcc=%u iop=0x%x lct=%u log=%s\n", g_opts.dbg_level, g_opts.omcc, g_opts.iop_mask,
		g_opts.lct_port, g_opts.log_path ? g_opts.log_path : "-");
	fprintf(g_out, "path %s\n", g_opts.mib_path ? g_opts.mib_path : "-");

	memset(&ctx, 0, sizeof ctx);
	ctx.onu_fd = ctx.onu_fd_nfc = ctx.optic_fd = ctx.optic_fd_nfc = -1;
	ctx.mib = &m;
	ctx.dev_issue = dev_onu;
	ctx.dev_issue_optic = dev_optic;
	ctx.dev_issue_fd = dev_issue;
	omcid_run_defaults(&ctx);
	omcid_omcc_set(&ctx, g_opts.omcc);
	ctx.iop_mask = g_opts.iop_mask;
	ctx.run.lct_port = g_opts.lct_port;
	ctx.run.tmpl_load = tmpl_load;
	omcid_equip_hooks_set(NULL);
	omcid_ident_set(g_cfg.from_uci ? &g_cfg.id : NULL);   /* TASKS #621: the identity omcid sets, as the daemon */
	rc = omci_api_init_seq(&ctx);
	if (rc == 0)
		rc = mib_init_ex(&ctx, &m);
	omcid_cfg_log(&g_cfg, say_line, NULL);
	if (rc || g_res.err) {
		fprintf(g_out, "error build rc %d line %u: %s\n", rc, g_res.err_line, g_res.msg);
		return 1;
	}
	for (u32 k = 0; k < m.nclass; k++)
		for (struct me *me = mib_me_next(&m, m.classes[k].class_id, NULL); me;
		     me = mib_me_next(&m, m.classes[k].class_id, me)) {
			fprintf(g_out, "me %u %u 0x%x ", me->class_id, me->instance, me->flags);
			for (u32 b = 0; b < OMCID_ME_DATA_MAX; b++)
				fprintf(g_out, "%02x", me->data[b]);
			fputc('\n', g_out);
		}
	(void)upload(&ctx, &m);
	if (doc) {
		static char buf[16384];
		static struct omcid_api_env env = { .facts_detect = doc_detect };   /* the daemon's (omcid_main.c) */
		struct omcid_doc_state st = { .loaded = 1, .mes = g_res.created };
		struct omcid_rbjson j;
		const struct omcid_rb_ops *rb;
		strbuf sb;
		FILE *f;
		sb_init(&sb, buf, sizeof buf);
		omng_env_open(&sb, "omcid", "omci-utils-ng omcid 1", 1);
		omcid_api_set_env(&env);
		rb = omcid_rbjson_init(&j, &sb, true);   /* the daemon's doc_write does the same (omcid_main.c) */
		rb->table_open(rb->u, "omcid");
		omcid_cfg_render(rb, &g_cfg, &g_opts, &st);
		omcid_api_facts_render(rb, &m);
		rb->table_close(rb->u);
		omng_env_close(&sb, 0, 0);
		f = fopen(doc, "wb");
		if (sb.overflow || !f || fwrite(buf, 1, sb.len, f) != sb.len) {
			fprintf(stderr, "omcid_mibdump: cannot write %s\n", doc);
			if (f)
				fclose(f);
			return 2;
		}
		fclose(f);
	}
	if (exp) {
		/* W1189: the export of the profile this start resolved (omcid_profile_export: `ubus call omcid profile_export`) —
		 * port_scoping/scripts/profile_fields_check.py clause E reads it */
		static char xbuf[262144];
		char why[200] = "";
		strbuf sb;
		FILE *f;
		sb_init(&sb, xbuf, sizeof xbuf);
		if (omcid_profile_export(&g_cfg, &sb, why, sizeof why) != 0) {
			fprintf(stderr, "omcid_mibdump: no export: %s\n", why);
			return 2;
		}
		f = fopen(exp, "wb");
		if (!f || fwrite(xbuf, 1, sb.len, f) != sb.len) {
			fprintf(stderr, "omcid_mibdump: cannot write %s\n", exp);
			if (f)
				fclose(f);
			return 2;
		}
		fclose(f);
	}
	return 0;
}
