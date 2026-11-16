/* SPDX-License-Identifier: GPL-2.0-only */
/* profile_rt.c — the host half of the ROUND-TRIP FIXPOINT gate (W1203; W1189 §5 T1: tools/corpus/profile_roundtrip.py drives it).
 * TEST ONLY: never on a unit. It links THE code each step runs on the unit — omcid's loader and resolver (omcid_library.c,
 * omcid_config.c, omcid_profile.c: the omcid pure tier) and the applet's pure writer, installer and plan (src/profile/pf_doc.c,
 * pf_scan.c) — and reads a UNIT ROOT the way the daemon reads the unit:
 *
 *   R/usr/share/omci-ng/personas.json + R/usr/share/omci-ng/persona/<template>   the shipped library (omcid_library_refresh)
 *   R/etc/omci-ng/profiles/x_<name>.json (+ .ini)                                the owner's local profiles
 *   R/etc/config/gpon (+ R/tmp/.uci/gpon)                                        UCI (ucf, the libuci model mibdump reads too)
 *   R/w532/env                                                                   the boot loader's variables (`name=value` lines)
 *   R/etc/mibs/<name>.ini                                                        the module's templates (is_file only)
 *
 *   profile_rt resolve --root R            one JSON line {"persona": <omcid.json's member, version 2>, "export": <omcid's
 *                                          profile_export answer> | null, "export_why": null | "<why not>"} — the resolve of a
 *                                          start (omcid_cfg_resolve + the options' parse), nothing started
 *   profile_rt write --answer FILE         the applet's export writer (pf_export_write: the allow-list, no line / verdict: this host
 *                                          has no status documents) over omcid's answer -> the export document on stdout
 *   profile_rt install --file EXPORT --dir D   the applet's installer (pf_import_read): D/<name>.json (+ D/<name>.ini) — the pair
 *                                          `omng profile import --install-only` writes; one JSON line {name, has_ini}
 *   profile_rt check --root R --file F     THE loader (omcid_library_check_profile against R's library): {ok, error, name}
 *   profile_rt plan --root R --file EXPORT [--labels]   the applet's plan (pf_plan over R's options and R's resolved persona):
 *                                          the trial's uci changes, one per line, in the agent's syntax (uci:KEY=VALUE,
 *                                          uci:KEY= (unset), uci:KEY+=ITEM)
 *   profile_rt olt-keys                    every option of GPON_KEYS with GK_OLT ("part of what the OLT sees"), one per line
 *   profile_rt fact-words                  the fact names a persona_fact row may name (omng_prow_fact_words), one per line
 *
 * rc 0 done · 1 the step refused (why on stderr, or in the line) · 2 usage / an unreadable input.
 * LIMITS: UCI through ucf (the daemon reads libuci); no netifd (the LCT device by the configuration's rule); the env with the
 * daemon's 64-byte value cap; nothing of omcid's run time (the asked / refused ledgers are empty: the same on both sides). */
#include "omcid.h"
#include "omcid_config.h"
#include "omcid_profile.h"
#include "omcid_library.h"
#include "omcid_equip.h"       /* OMCID_ENV_ABSENT */
#include "omcid_rbjson.h"
#include "../../src/profile/pf.h"
#include "../../src/common/gpon_keys.h"
#include "../../src/common/omng_prof_rows.h"
#include "../../src/common/omng_status.h"
#include "ucf/ucf.h"
#include "arena/arena.h"
#include "json/json.h"
#include "str/str.h"
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static const char *g_root = "";

static long slurp(const char *rel, char *buf, u32 cap)
{
	char p[1024];
	FILE *f;
	size_t n;
	snprintf(p, sizeof p, "%s%s%s", g_root, rel[0] == '/' ? "" : "/", rel);
	f = fopen(p, "rb");
	if (!f)
		return errno == ENOENT ? -ENOENT : -EIO;
	n = fread(buf, 1, cap - 1, f);
	if (n == cap - 1 && fgetc(f) != EOF) {
		fclose(f);
		return -EFBIG;
	}
	fclose(f);
	buf[n] = 0;
	return (long)n;
}

static long file_read(const char *path, char *buf, u32 cap)
{
	const char *r = g_root;
	long n;
	g_root = "";
	n = slurp(path, buf, cap);
	g_root = r;
	return n;
}

/* ------------------------------------------------------------------------------------------- the unit's inputs */
static long io_uci_get(void *user, const char *path, char *out, u32 cap)
{
	static char file[65536], delta[16384], arena_mem[1 << 18];
	char pk[64], frel[96], sec[64], opt[64];
	const char *dot1, *dot2;
	struct arena a;
	ucf_pkg p;
	strbuf sb;
	long n;
	size_t sl;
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
		return -1;
	snprintf(frel, sizeof frel, "tmp/.uci/%s", pk);
	n = slurp(frel, delta, sizeof delta);
	if (n > 0) {
		u32 ap = 0, sk = 0;
		(void)ucf_apply_delta(&p, delta, (u32)n, &ap, &sk);
	}
	sl = (size_t)(dot2 - dot1 - 1);
	if (sl >= sizeof sec || strlen(dot2 + 1) >= sizeof opt)
		return -1;
	memcpy(sec, dot1 + 1, sl);
	sec[sl] = 0;
	strcpy(opt, dot2 + 1);
	sb_init(&sb, out, cap);
	if (ucf_get_joined(&p, sec, opt, &sb) < 0) {
		out[0] = 0;
		return -1;
	}
	return (long)sb.len;
}

static int io_env_get(void *user, const char *name, char *out, u32 cap)
{
	static char env[16384];
	long n = slurp("w532/env", env, sizeof env);
	size_t nl = strlen(name);
	(void)user;
	for (const char *l = env; n > 0 && *l;) {
		const char *e = strchr(l, '\n');
		size_t len = e ? (size_t)(e - l) : strlen(l);
		if (len > nl && !strncmp(l, name, nl) && l[nl] == '=') {
			size_t vl = len - nl - 1;
			if (!vl)
				return OMCID_ENV_ABSENT;
			if (vl > 64)
				vl = 64;
			if (vl >= cap)
				vl = cap - 1;
			memcpy(out, l + nl + 1, vl);
			out[vl] = 0;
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
	char p[1024];
	struct stat st;
	(void)user;
	snprintf(p, sizeof p, "%s%s", g_root, path);
	return stat(p, &st) == 0 && S_ISREG(st.st_mode);
}

static long lib_read(void *user, const char *path, char *buf, u32 cap)
{
	(void)user;
	return slurp(path, buf, cap);
}

static long lib_list(void *user, const char *dir, char *names, u32 cap)
{
	char p[1024];
	DIR *d;
	struct dirent *e;
	u32 o = 0;
	(void)user;
	snprintf(p, sizeof p, "%s%s", g_root, dir);
	d = opendir(p);
	if (!d)
		return errno == ENOENT ? -ENOENT : -EIO;
	while ((e = readdir(d)) != NULL) {
		size_t l = strlen(e->d_name) + 1u;
		if (e->d_name[0] == '.')
			continue;
		if (o + l > cap) {
			closedir(d);
			return -EFBIG;
		}
		memcpy(names + o, e->d_name, l);
		o += (u32)l;
	}
	closedir(d);
	return (long)o;
}

static const struct omcid_cfg_io g_io = { NULL, io_uci_get, io_env_get, io_is_file, NULL };
static struct omcid_cfg g_cfg;
static struct omcid_opts g_opts;

/* the start's resolve: the library a start would load now, the configuration, the options' parse (what -o / -i / -p run) */
static const struct omcid_library *resolve(void)
{
	char *argv[OMCID_CFG_ARGV_MAX + 1];
	const struct omcid_library *lib = omcid_library_refresh(OMCID_LIB_SHIPPED, OMCID_LIB_TEMPLATES, OMCID_LIB_LOCAL_DIR,
								 lib_read, lib_list, NULL);
	omcid_cfg_resolve(&g_cfg, 0, &g_io);
	argv[0] = (char *)"omcid";
	for (int i = 0; i < g_cfg.argc; i++)
		argv[i + 1] = (char *)g_cfg.argv[i];
	if (omcid_opts_parse(&g_opts, g_cfg.argc + 1, argv, NULL))
		memset(&g_opts, 0, sizeof g_opts);
	return lib;
}

static char g_big[512 * 1024], g_exp[256 * 1024];

static int cmd_resolve(void)
{
	struct omcid_rbjson j;
	strbuf sb, eb;
	char why[200] = "";
	int erc;
	(void)resolve();
	sb_init(&eb, g_exp, sizeof g_exp);
	erc = omcid_profile_export(&g_cfg, &eb, why, sizeof why);
	sb_init(&sb, g_big, sizeof g_big);
	sb_putc(&sb, '{');
	omcid_profile_render(omcid_rbjson_init(&j, &sb, false), &g_cfg, &g_opts, false);
	sb_puts(&sb, ",\"export\":");
	if (erc == 0 && sb_ok(&eb))
		sb_putn(&sb, g_exp, (u32)eb.len);
	else
		sb_puts(&sb, "null");
	sb_puts(&sb, ",\"export_why\":");
	if (erc == 0 && sb_ok(&eb)) sb_puts(&sb, "null"); else omng_json_str(&sb, why[0] ? why : "the export does not fit");
	sb_puts(&sb, "}\n");
	if (!sb_ok(&sb)) {
		fprintf(stderr, "profile_rt: the document does not fit\n");
		return 1;
	}
	fwrite(g_big, 1, sb.len, stdout);
	return 0;
}

static char g_in[PF_FILE_MAX + 1];

static int cmd_write(const char *answer)
{
	struct pf_export_in in;
	strbuf sb;
	char why[200] = "";
	long n = file_read(answer, g_in, sizeof g_in);
	if (n <= 0) {
		fprintf(stderr, "profile_rt: %s cannot be read\n", answer);
		return 2;
	}
	memset(&in, 0, sizeof in);
	if (!jv_strict(g_in, (u32)n, 32, true, &in.answer)) {
		fprintf(stderr, "profile_rt: %s is not one JSON object\n", answer);
		return 2;
	}
	in.made_with = "profile_rt";
	sb_init(&sb, g_big, sizeof g_big);
	if (pf_export_write(&in, &sb, why, sizeof why) != 0) {
		fprintf(stderr, "profile_rt: the writer refuses: %s\n", why);
		return 1;
	}
	fwrite(g_big, 1, sb.len, stdout);
	return 0;
}

static char g_dev[PF_DEVICE_MAX + 1024], g_ini[PF_INI_MAX + 1024];

static int read_import(const char *file, struct pf_imp *imp, strbuf *dev, strbuf *ini)
{
	char why[200] = "";
	long n = file_read(file, g_in, sizeof g_in);
	if (n <= 0) {
		fprintf(stderr, "profile_rt: %s cannot be read\n", file);
		return 2;
	}
	sb_init(dev, g_dev, sizeof g_dev);
	sb_init(ini, g_ini, sizeof g_ini);
	if (pf_import_read(g_in, (u32)n, imp, dev, ini, why, sizeof why) != 0) {
		fprintf(stderr, "profile_rt: the installer refuses: %s\n", why);
		return 1;
	}
	return 0;
}

static int write_file(const char *dir, const char *name, const char *ext, const char *p, size_t n)
{
	char path[1024];
	FILE *f;
	snprintf(path, sizeof path, "%s/%s%s", dir, name, ext);
	f = fopen(path, "wb");
	if (!f || fwrite(p, 1, n, f) != n || fclose(f)) {
		fprintf(stderr, "profile_rt: %s cannot be written\n", path);
		return 2;
	}
	return 0;
}

static int cmd_install(const char *file, const char *dir)
{
	struct pf_imp imp;
	strbuf dev, ini;
	int rc = read_import(file, &imp, &dev, &ini);
	if (rc)
		return rc;
	if (write_file(dir, imp.name, ".json", g_dev, dev.len) || (imp.has_ini && write_file(dir, imp.name, ".ini", g_ini, ini.len)))
		return 2;
	printf("{\"name\":\"%s\",\"has_ini\":%s}\n", imp.name, imp.has_ini ? "true" : "false");
	return 0;
}

static int cmd_check(const char *file)
{
	static char tbuf[OMCID_LIB_TMPL_MAX];
	const struct omcid_library *lib = omcid_library_refresh(OMCID_LIB_SHIPPED, OMCID_LIB_TEMPLATES, OMCID_LIB_LOCAL_DIR,
								 lib_read, lib_list, NULL);
	struct omcid_lib_local res;
	struct jv doc, dev;
	char mib[64] = "", tpath[1024];
	long n = file_read(file, g_in, sizeof g_in), tn = 0;
	strbuf sb;
	bool ok;
	if (n <= 0) {
		fprintf(stderr, "profile_rt: %s cannot be read\n", file);
		return 2;
	}
	if (jv_strict(g_in, (u32)n, 16, true, &doc) && jv_get(doc, "device", &dev) && jv_get_str(dev, "mib", mib, sizeof mib) &&
	    mib[0] && !strchr(mib, '/')) {
		const char *slash = strrchr(file, '/');
		snprintf(tpath, sizeof tpath, "%.*s%s", (int)(slash ? slash + 1 - file : 0), file, mib);
		tn = file_read(tpath, tbuf, sizeof tbuf);
	}
	memset(&res, 0, sizeof res);
	ok = omcid_library_check_profile(lib, NULL, g_in, (u32)n, tn > 0 ? tbuf : NULL, tn > 0 ? (u32)tn : 0u, &res) && lib->loaded;
	sb_init(&sb, g_big, sizeof g_big);
	sb_printf(&sb, "{\"ok\":%s,\"error\":", ok ? "true" : "false");
	if (res.error[0]) omng_json_str(&sb, res.error); else if (!lib->loaded) omng_json_str(&sb, lib->error); else sb_puts(&sb, "null");
	sb_puts(&sb, ",\"name\":");
	if (res.name[0]) omng_json_str(&sb, res.name); else sb_puts(&sb, "null");
	sb_puts(&sb, "}\n");
	fwrite(g_big, 1, sb.len, stdout);
	return ok ? 0 : 1;
}

static const char *plan_opt(void *u, const char *uci)
{
	static char v[16][1024];
	static u32 at;
	char *o = v[at++ % 16u];
	(void)u;
	return io_uci_get(NULL, uci, o, sizeof v[0]) >= 0 ? o : NULL;
}

static int cmd_plan(const char *file, bool labels)
{
	static char out[65536], chg[16384];
	struct pf_imp imp;
	struct pf_plan_in in;
	struct omcid_rbjson j;
	strbuf dev, ini, ob, cb, sb;
	char why[200] = "";
	struct jv d;
	int rc = read_import(file, &imp, &dev, &ini);
	if (rc)
		return rc;
	(void)resolve();
	sb_init(&sb, g_big, sizeof g_big);
	sb_putc(&sb, '{');
	omcid_profile_render(omcid_rbjson_init(&j, &sb, false), &g_cfg, &g_opts, false);
	sb_putc(&sb, '}');
	memset(&in, 0, sizeof in);
	in.imp = &imp;
	in.opt = plan_opt;
	in.labels = labels;
	if (sb_ok(&sb) && jv_strict(g_big, (u32)sb.len, 32, true, &d) && jv_get(d, "persona", &in.persona)) {
	} else {
		in.persona = (struct jv){ NULL, 0 };
	}
	sb_init(&ob, out, sizeof out);
	sb_init(&cb, chg, sizeof chg);
	if (pf_plan(&in, &ob, &cb, why, sizeof why) != 0) {
		fprintf(stderr, "profile_rt: the plan refuses: %s\n", why);
		return 1;
	}
	fwrite(chg, 1, cb.len, stdout);
	if (cb.len && chg[cb.len - 1] != '\n')
		putchar('\n');
	return 0;
}

static int cmd_olt_keys(void)
{
	for (size_t i = 0; i < GPON_KEYS_N; i++)
		if (GPON_KEYS[i].flags & GK_OLT)
			printf("%s\n", GPON_KEYS[i].key);
	return 0;
}

static int cmd_fact_words(void)
{
	for (const char *const *w = omng_prow_fact_words(); *w; w++)
		printf("%s\n", *w);
	return 0;
}

static int usage(void)
{
	fprintf(stderr, "usage: profile_rt resolve --root R | write --answer FILE | install --file EXPORT --dir D | "
			"check --root R --file F | plan --root R --file EXPORT [--labels] | olt-keys | fact-words\n");
	return 2;
}

int main(int argc, char **argv)
{
	const char *file = NULL, *dir = NULL, *answer = NULL;
	bool labels = false;
	if (argc < 2)
		return usage();
	for (int i = 2; i < argc; i++) {
		if (!strcmp(argv[i], "--root") && i + 1 < argc)
			g_root = argv[++i];
		else if (!strcmp(argv[i], "--file") && i + 1 < argc)
			file = argv[++i];
		else if (!strcmp(argv[i], "--dir") && i + 1 < argc)
			dir = argv[++i];
		else if (!strcmp(argv[i], "--answer") && i + 1 < argc)
			answer = argv[++i];
		else if (!strcmp(argv[i], "--labels"))
			labels = true;
		else
			return usage();
	}
	if (!strcmp(argv[1], "resolve") && g_root[0])
		return cmd_resolve();
	if (!strcmp(argv[1], "write") && answer)
		return cmd_write(answer);
	if (!strcmp(argv[1], "install") && file && dir)
		return cmd_install(file, dir);
	if (!strcmp(argv[1], "check") && g_root[0] && file)
		return cmd_check(file);
	if (!strcmp(argv[1], "plan") && g_root[0] && file)
		return cmd_plan(file, labels);
	if (!strcmp(argv[1], "olt-keys"))
		return cmd_olt_keys();
	if (!strcmp(argv[1], "fact-words"))
		return cmd_fact_words();
	return usage();
}
