/* SPDX-License-Identifier: GPL-2.0-only */
/* profile.c — the applet `omng profile`: export, scan, import, list, remove (pf.h; W1189 §1.7, §1.8). MIPS.
 *
 * WHERE EACH INPUT COMES FROM (on the unit; OMNG_PROFILE_ROOT prefixes every path and program below — a test's tree):
 *   the profile in force    ubus `omcid profile_export {}` (omcid's resolve of the configuration it APPLIED: what the OLT saw)
 *   the line and verdict    /var/run/omci-ng/omcid.json, omci_stats.json, service_map.json; the image's /etc/openwrt_release
 *   this unit's values      /etc/config/gpon (gpon.onu.nSerial, ploam_password, omci_loid, omci_lpwd; the retired
 *                           gpon.ploam.nPassword), the boot loader's settings through /usr/sbin/fw_printenv (nSerial, nPassword,
 *                           omci_loid, omci_lpwd, gSerial, ethaddr, ipaddr), /var/run/omci-ng/sfp_i2c.json (the EEPROM's GPON
 *                           and A0h serials), every interface's MAC (/sys/class/net/<if>/address) and address (getifaddrs).
 *                           A source that cannot be read REFUSES the scan (rc 1): its values would go unsearched
 *   the loader              /usr/sbin/omcid --check-profile FILE (W1189 §1.8: one JSON line {ok, error, …}; rc 0 / 1 / 2)
 *   the trial               /usr/bin/ucode /usr/share/omci-ng/agent/agent.uc try … (the journal; OMNG_PROFILE_AGENT: a test's
 *                           stand-in, run as it is). The agent API's switch is not asked: it guards an AI agent's access, and
 *                           an owner's import is no agent call (the Connection assistant runs the journal the same way)
 *   the local profiles      /etc/omci-ng/profiles/x_<name>.json + .ini + .use (W1245: what choosing it sets beside its model,
 *                           pf.h "use") — written and removed only here, under /var/run/omci-ng/profile.lock; /etc/omci-ng is
 *                           kept across a sysupgrade (keep.d omci-ng)
 *   W1230 (the profile builder, W1225 §3.7):
 *   keep                    the export above, its device named and labelled by the owner (pf_export_relabel), then the
 *                           import's own install; then ubus `omcid reload {dry_run: true}` so omcid reads the new file (its
 *                           library and library.json: the chooser lists it, profile_resolve knows it). NO UCI WRITE: the
 *                           profile is chosen like any other (gpon.onu.persona); a dry run applies nothing
 *   use (W1245)             what choosing a profile as the model changes: THE plan of that choice (pf_plan, keep_labels) over
 *                           the installed pair and its .use record — keep's `changes` (the page's "Use it now") and the agent
 *                           API's `try profile:NAME` both take it. Nothing written
 *   try                     a DRAFT of the identity options (src/common/omng_draft.h: the one grammar omcid's profile_resolve
 *                           reads) tried through the journal: its change words (`uci:KEY=…`) + --keep-if-held. The journal
 *                           commits through a private delta directory (src/assist/fixes.uc uci_cursor), so a change LuCI holds
 *                           unsaved in its session is never committed with the trial's
 */
#include "pf.h"
#include "omng_paths.h"
#include "omng_status.h"
#include "omng_ubus.h"
#include "omng_draft.h"   /* W1230: the draft `try` reads (omcid's profile_resolve reads the same) */
#include "proc/proc.h"
#include "io/io.h"
#include "mono/mono.h"
#include "ucf/ucf.h"
#include "arena/arena.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <arpa/inet.h>
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include <netinet/in.h>

extern char **environ;

enum { RC_OK = 0, RC_FAIL = 1, RC_USAGE = 2, RC_LOADER = 3, RC_SCAN = 4, RC_TRIAL = 5, RC_OMCID = 6 };

static bool g_json;

/* ------------------------------------------------------------------------------------------------------------ paths */
static const char *root(void)
{
	static const char *r;
	if (!r) {
		r = getenv("OMNG_PROFILE_ROOT");
		if (!r) r = "";
	}
	return r;
}

static const char *rp(const char *rel)
{
	static char ring[8][PATH_MAX];
	static u32 k;
	char *o = ring[k++ & 7u];
	snprintf(o, PATH_MAX, "%s%s", root(), rel);
	return o;
}

/* ------------------------------------------------------------------------------------------------------------ output */
static int usage_fd(int fd)
{
	dprintf(fd,
		"usage: omng profile COMMAND …   the ONT profile (what the OLT sees of the module): export it, check it, import one\n"
		"  export [--out FILE] [--operator TEXT] [--country CC] [--json]\n"
		"         the profile in force, from omcid, with the line it ran on; refused (exit 4) when it holds a value of this\n"
		"         unit's credentials or identity, or one shaped like a serial, a MAC or encoded data — the field is named\n"
		"  scan FILE [--json]       the same check over any file\n"
		"  import FILE [--plan | --install-only] [--labels] [--json]\n"
		"         an exported profile: --plan shows what a trial would change (nothing written); --install-only installs it\n"
		"         under %s (the line does not change); neither = install it and try it: the trial reverts by\n"
		"         itself, and removes the file, unless the line then holds. --labels: take the profile's vendor ID, equipment ID,\n"
		"         ONT version and software versions too (else only where the module has none set)\n"
		"  list [--json]            the installed profiles (at most %u)\n"
		"  remove NAME              remove an installed profile (refused while it is the base in force)\n"
		"  keep --label TEXT [--replace] [--json]\n"
		"         keep the profile in force as an installed profile named after TEXT (1 to %u characters): the export, then\n"
		"         the install; --replace takes the place of an installed profile of that name. No setting changes: choose\n"
		"         it as the model to use it (--json: changes = the settings choosing it changes)\n"
		"  use NAME [--json]        what choosing NAME (an installed profile, a device of the library, auto, generic) as the\n"
		"         model changes: the base, the other settings the choice clears, and what an installed profile ran beside its\n"
		"         model (the OMCC version, the family's rows); label settings are kept. Nothing is changed\n"
		"  try FILE [--dry-run] [--i-understand] [--json]\n"
		"         try the changes FILE holds (one JSON object: an identity option of gpon.onu and its value, \"\" to unset\n"
		"         it, a list for a list option): the trial reverts by itself unless the line then holds; --dry-run says what\n"
		"         it would cost and changes nothing\n"
		"exit: 0 done · 1 failed · 2 usage · 3 refused (the file, its size, the number of profiles; remove: the base in force;\n"
		"      use: not installed)\n"
		"      · 4 refused by the check for this unit's values · 5 the trial could not start · 6 omcid is not running\n",
		OMNG_PROFILES_DIR, PF_LOCAL_MAX, PF_LABEL_MAX);
	return fd == 1 ? RC_OK : RC_USAGE;
}

static int bad(const char *what, const char *arg)
{
	dprintf(2, "profile: %s: %s\n", what, arg);
	usage_fd(2);
	return RC_USAGE;
}

/* a refusal or a failure: --json one line {ok:false, code, error, …extra}, else the sentence on stderr */
static int done_err(int rc, const char *code, const char *extra, const char *fmt, ...) ATTR_PRINTF(4, 5);
static int done_err(int rc, const char *code, const char *extra, const char *fmt, ...)
{
	char msg[512];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(msg, sizeof msg, fmt, ap);
	va_end(ap);
	if (g_json) {
		static char b[2048];
		strbuf sb;
		sb_init(&sb, b, sizeof b);
		sb_puts(&sb, "{\"ok\":false,\"code\":");
		omng_json_str(&sb, code);
		sb_puts(&sb, ",\"error\":");
		omng_json_str(&sb, msg);
		if (extra) sb_puts(&sb, extra);
		sb_puts(&sb, "}\n");
		io_write_str(1, sb_str(&sb));
	}
	dprintf(2, "profile: %s\n", msg);
	return rc;
}

/* ------------------------------------------------------------------------------------------------------------ files */
/* a whole file into a malloc()ed buffer (NUL-terminated); NULL when absent / unreadable / larger than max (*big set) */
static char *slurp(const char *path, u32 max, u32 *n, bool *big)
{
	struct stat st;
	if (big) *big = false;
	if (stat(path, &st) || !S_ISREG(st.st_mode)) return NULL;
	if ((u64)st.st_size > max) {
		if (big) *big = true;
		return NULL;
	}
	char *b = malloc((size_t)st.st_size + 1);
	if (!b) return NULL;
	long r = io_read_file(path, b, (size_t)st.st_size + 1);
	if (r < 0) {
		free(b);
		return NULL;
	}
	b[r] = 0;
	if (n) *n = (u32)r;
	return b;
}

static int mkdir_p(const char *path, mode_t mode)
{
	char p[PATH_MAX];
	snprintf(p, sizeof p, "%s", path);
	for (char *s = p + 1; *s; s++) {
		if (*s != '/') continue;
		*s = 0;
		if (mkdir(p, mode) && errno != EEXIST) return -errno;
		*s = '/';
	}
	if (mkdir(p, mode) && errno != EEXIST) return -errno;
	return 0;
}

/* ------------------------------------------------------------------------------------------------------------ UCI */
static ucf_pkg g_gpon;
static struct ucf_big g_big;
static int g_gpon_rc = 1;

static void gpon_load(void)
{
	static struct arena a;
	char cd[PATH_MAX], sd[PATH_MAX];
	if (g_gpon_rc != 1) return;
	snprintf(cd, sizeof cd, "%s/etc/config", root());
	snprintf(sd, sizeof sd, "%s/tmp/.uci", root());
	struct ucf_dirs d = { cd, sd };
	g_gpon_rc = ucf_load_grow(&g_gpon, &a, "gpon", &d, &g_big);
}

/* "gpon.SEC.OPT" -> its value (a list joined by one space), NULL when not set */
static const char *opt_get(void *u, const char *uci)
{
	static char ring[4][1024];
	static u32 k;
	char sec[64], opt[64];
	(void)u;
	gpon_load();
	if (g_gpon_rc || strncmp(uci, "gpon.", 5)) return NULL;
	const char *dot = strchr(uci + 5, '.');
	if (!dot || (size_t)(dot - uci - 5) >= sizeof sec) return NULL;
	snprintf(sec, sizeof sec, "%.*s", (int)(dot - uci - 5), uci + 5);
	snprintf(opt, sizeof opt, "%s", dot + 1);
	char *o = ring[k++ & 3u];
	strbuf sb;
	sb_init(&sb, o, sizeof ring[0]);
	if (ucf_get_joined(&g_gpon, sec, opt, &sb) || !sb_ok(&sb) || !o[0]) return NULL;
	return o;
}

/* ------------------------------------------------------------------------------------------------------------ needles */
/* NAME=VALUE lines of the boot loader's settings (fw_printenv), kept for the lookups below */
static char g_env[64 * 1024];
static bool g_env_ok;

static const char *env_get(const char *name)
{
	size_t l = strlen(name);
	for (const char *p = g_env; *p; ) {
		const char *nl = strchr(p, '\n');
		size_t n = nl ? (size_t)(nl - p) : strlen(p);
		if (n > l && !strncmp(p, name, l) && p[l] == '=') {
			static char v[1024];
			snprintf(v, sizeof v, "%.*s", (int)(n - l - 1), p + l + 1);
			return v;
		}
		if (!nl) break;
		p = nl + 1;
	}
	return NULL;
}

static void env_read(void)
{
	const char *argv[] = { rp(OMNG_BIN_FW_PRINTENV), NULL };
	int st = 0;
	long r = proc_capture(argv, g_env, sizeof g_env, 20000, &st);
	g_env_ok = r > 0 && WIFEXITED(st) && WEXITSTATUS(st) == 0 && strchr(g_env, '=');
}

/* the local IPv4 addresses: in /proc/net/fib_trie an address line "|-- A.B.C.D" is followed by its "/32 host LOCAL" line */
static void addrs_v4(struct pf_needles *s)
{
	u32 n = 0;
	char *t = slurp(rp("/proc/net/fib_trie"), 1024 * 1024, &n, NULL), last[48] = "";
	if (!t) return;
	for (char *l = t; l && *l; ) {
		char *nl = strchr(l, '\n');
		if (nl) *nl = 0;
		const char *a = strstr(l, "|-- ");
		if (a) snprintf(last, sizeof last, "%s", a + 4);
		else if (last[0] && strstr(l, "/32 host LOCAL") && strncmp(last, "127.", 4)) pf_needle_add(s, "an address of this unit", PF_V_ADDR, last);
		l = nl ? nl + 1 : NULL;
	}
	free(t);
}

/* the IPv6 addresses: /proc/net/if_inet6, one per line (32 hex digits, then the interface's numbers and name) */
static void addrs_v6(struct pf_needles *s)
{
	u32 n = 0;
	char *t = slurp(rp("/proc/net/if_inet6"), 256 * 1024, &n, NULL);
	if (!t) return;
	for (char *l = t; l && *l; ) {
		char *nl = strchr(l, '\n');
		if (nl) *nl = 0;
		struct in6_addr a;
		u32 k = 0;
		for (; k < 16 && isxdigit((unsigned char)l[2 * k]) && isxdigit((unsigned char)l[2 * k + 1]); k++) {
			unsigned x;
			sscanf(l + 2 * k, "%2x", &x);
			a.s6_addr[k] = (u8)x;
		}
		char h[INET6_ADDRSTRLEN];
		if (k == 16 && !IN6_IS_ADDR_LOOPBACK(&a) && inet_ntop(AF_INET6, &a, h, sizeof h)) {
			pf_needle_add(s, "an address of this unit", PF_V_ADDR, h);
			char hx[33];
			snprintf(hx, sizeof hx, "%.32s", l);
			pf_needle_add(s, "an address of this unit", PF_V_ADDR, hx);
		}
		l = nl ? nl + 1 : NULL;
	}
	free(t);
}

/* every source of this unit's values -> the needles; false (why) when a source cannot be read */
static bool gather(struct pf_needles *s, char *why, u32 cap)
{
	pf_needles_init(s);
	gpon_load();
	if (g_gpon_rc) {
		snprintf(why, cap, "the module's settings (/etc/config/gpon) cannot be read: this unit's credentials cannot be searched for");
		return false;
	}
	env_read();
	if (!g_env_ok) {
		snprintf(why, cap, "the boot loader's settings cannot be read (fw_printenv): this unit's credentials cannot be searched for");
		return false;
	}
	pf_needle_add(s, "the GPON serial", PF_V_SERIAL, opt_get(NULL, "gpon.onu.nSerial"));
	pf_needle_add(s, "the PLOAM password", PF_V_SECRET, opt_get(NULL, "gpon.onu.ploam_password"));
	pf_needle_add(s, "the PLOAM password", PF_V_SECRET, opt_get(NULL, "gpon.ploam.nPassword"));
	pf_needle_add(s, "the LOID", PF_V_TEXT, opt_get(NULL, "gpon.onu.omci_loid"));
	pf_needle_add(s, "the LOID password", PF_V_TEXT, opt_get(NULL, "gpon.onu.omci_lpwd"));
	pf_needle_add(s, "the GPON serial", PF_V_SERIAL, env_get("nSerial"));
	pf_needle_add(s, "the PLOAM password", PF_V_SECRET, env_get("nPassword"));
	pf_needle_add(s, "the LOID", PF_V_TEXT, env_get("omci_loid"));
	pf_needle_add(s, "the LOID password", PF_V_TEXT, env_get("omci_lpwd"));
	pf_needle_add(s, "the factory serial", PF_V_SERIAL, env_get("gSerial"));
	pf_needle_add(s, "the MAC address", PF_V_MAC, env_get("ethaddr"));
	pf_needle_add(s, "an address of this unit", PF_V_ADDR, env_get("ipaddr"));
	/* the EEPROM's identity (sfp_i2c.json, absent on a unit whose EEPROM daemon has not written it yet: no value to read) */
	u32 n = 0;
	char *d = slurp(rp(OMNG_STATUS_DIR "/sfp_i2c.json"), 256 * 1024, &n, NULL);
	if (d) {
		struct jv doc = jv_at(d, d + n);
		static const char *const P[][3] = {
			{ "sfp_i2c.identity.gpon_sn", "the GPON serial", "s" },
			{ "sfp_i2c.identity.vendor_sn", "the EEPROM's serial number (A0h)", "t" },
			{ "sfp_i2c.identity_original.vendor_sn", "the EEPROM's serial number (A0h)", "t" },
		};
		for (u32 i = 0; i < ARRAY_LEN(P); i++) {
			char v[96];
			if (jv_get_str(doc, P[i][0], v, sizeof v))
				pf_needle_add(s, P[i][1], P[i][2][0] == 's' ? PF_V_SERIAL : PF_V_TEXT, v);
		}
		free(d);
	}
	/* every interface's MAC */
	DIR *dir = opendir(rp("/sys/class/net"));
	if (dir) {
		struct dirent *e;
		while ((e = readdir(dir))) {
			char p[PATH_MAX], v[64];
			if (e->d_name[0] == '.') continue;
			snprintf(p, sizeof p, "%s/sys/class/net/%s/address", root(), e->d_name);
			if (io_read_file(p, v, sizeof v) > 0) pf_needle_add(s, "a MAC address of this unit", PF_V_MAC, v);
		}
		closedir(dir);
	}
	/* every address: the kernel's own lists (the local IPv4 addresses of /proc/net/fib_trie, /proc/net/if_inet6) — read as
	 * files, not through a netlink dump (getifaddrs loops for ever under qemu-user's netlink translation, and a file is what a
	 * test can plant); loopback is no unit's */
	addrs_v4(s);
	addrs_v6(s);
	return true;
}

/* the reply members of a scan: ,"not_scannable":[{"value","why"}] */
static void put_skips(strbuf *sb, const struct pf_needles *s)
{
	sb_puts(sb, ",\"not_scannable\":[");
	for (u32 i = 0; i < s->nsk; i++) {
		sb_puts(sb, i ? ",{\"value\":" : "{\"value\":");
		omng_json_str(sb, s->sk[i].name);
		sb_puts(sb, ",\"why\":");
		omng_json_str(sb, s->sk[i].why);
		sb_putc(sb, '}');
	}
	sb_putc(sb, ']');
}

static void say_skips(const struct pf_needles *s)
{
	for (u32 i = 0; i < s->nsk; i++) dprintf(2, "profile: not searched — %s: %s\n", s->sk[i].name, s->sk[i].why);
}

/* the refusal of the scan (rc 4): the field and what it holds, never the value */
static int refuse_scan(const struct pf_hit *h, const struct pf_needles *s, bool text_member)
{
	static char x[2048];
	strbuf sb;
	sb_init(&sb, x, sizeof x);
	if (text_member) sb_puts(&sb, ",\"text\":null");
	sb_puts(&sb, ",\"refused\":{\"field\":");
	omng_json_str(&sb, h->field);
	sb_puts(&sb, ",\"why\":");
	omng_json_str(&sb, h->what);
	sb_putc(&sb, '}');
	put_skips(&sb, s);
	return done_err(RC_SCAN, "refused", sb_str(&sb), "%s holds %s: change that value and try again", h->field, h->what);
}

/* ------------------------------------------------------------------------------------------------------------ export */
static u64 now_ms(void)
{
	char b[64];
	if (root()[0] && io_read_file(rp("/proc/uptime"), b, sizeof b) > 0) {
		u64 s = 0, f = 0;
		u32 k = 0;
		const char *p = b;
		while (*p >= '0' && *p <= '9') s = s * 10u + (u64)(*p++ - '0');
		if (*p == '.')
			for (p++; *p >= '0' && *p <= '9' && k < 3; p++, k++) f = f * 10u + (u64)(*p - '0');
		while (k++ < 3) f *= 10u;
		return s * 1000u + f;
	}
	return mono_ms();
}

/* the image's revision (DISTRIB_REVISION of /etc/openwrt_release), NULL when unknown */
static const char *made_with(void)
{
	static char v[64];
	char b[2048];
	if (io_read_file(rp("/etc/openwrt_release"), b, sizeof b) <= 0) return NULL;
	const char *p = strstr(b, "DISTRIB_REVISION=");
	if (!p) return NULL;
	p += 17;
	if (*p == '\'' || *p == '"') p++;
	u32 n = 0;
	while (p[n] && p[n] != '\'' && p[n] != '"' && p[n] != '\n' && n + 1 < sizeof v) n++;
	snprintf(v, sizeof v, "%.*s", (int)n, p);
	return v[0] ? v : NULL;
}

static struct jv doc_of(char **keep, const char *name)
{
	u32 n = 0;
	*keep = slurp(rp(name), 512 * 1024, &n, NULL);
	return *keep ? jv_at(*keep, *keep + n) : (struct jv){ NULL, 0 };
}

/* the export document of the profile in force (omcid's answer -> the allow-list writer -> the credential scan) into a malloc()ed
 * *text (*len bytes); 0, or the rc of the refusal or failure already said (done_err). *s = the needles it was scanned with */
static int export_make(const char *op, const char *cc, struct pf_needles *s, char **text_out, u32 *len_out)
{
	char why[512];
	*text_out = NULL;
	*len_out = 0;
	if (!gather(s, why, sizeof why)) return done_err(RC_FAIL, "failed", ",\"text\":null,\"refused\":null", "%s", why);
	char *ans = malloc(PF_FILE_MAX + 1);
	if (!ans) return done_err(RC_FAIL, "failed", NULL, "out of memory");
	u32 len = 0;
	bool cut = false;
	int spawn = 0;
	int r = omng_ubus_call_ex("omcid", "profile_export", "{}", 20, ans, PF_FILE_MAX + 1, true, &len, &cut, &spawn);
	if (r < 0 || r == 4 || r == 255 || r == 249) {
		free(ans);
		return done_err(RC_OMCID, "omcid-down", ",\"text\":null,\"refused\":null",
				"omcid is not running: the profile in force is exported from a running omcid");
	}
	if (r == 253) {
		free(ans);
		return done_err(RC_OMCID, "omcid-old", ",\"text\":null,\"refused\":null",
				"this omcid cannot export a profile (it has no profile_export)");
	}
	if (r != 0 || cut) {
		free(ans);
		return done_err(RC_FAIL, "failed", ",\"text\":null,\"refused\":null", "omcid's answer could not be read whole");
	}
	char *k1 = NULL, *k2 = NULL, *k3 = NULL;
	struct pf_export_in in = { jv_at(ans, ans + len), op, cc, doc_of(&k1, OMNG_STATUS_DIR "/omcid.json"),
				   doc_of(&k2, OMNG_STATUS_DIR "/omci_stats.json"), doc_of(&k3, OMNG_STATUS_DIR "/service_map.json"),
				   now_ms(), made_with() };
	char *text = malloc(PF_FILE_MAX + 1);
	strbuf sb;
	int rc = RC_OK;
	if (!text) {
		rc = done_err(RC_FAIL, "failed", NULL, "out of memory");
		goto end;
	}
	sb_init(&sb, text, PF_FILE_MAX + 1);
	if (pf_export_write(&in, &sb, why, sizeof why)) {
		rc = done_err(RC_FAIL, "failed", ",\"text\":null,\"refused\":null", "%s", why);
		goto end;
	}
	struct pf_hit h;
	if (!pf_scan_json(s, sb_str(&sb), sb.len, &h)) {
		rc = refuse_scan(&h, s, true);
		goto end;
	}
	*text_out = text;
	*len_out = sb.len;
	text = NULL;
end:
	free(ans);
	free(text);
	free(k1);
	free(k2);
	free(k3);
	return rc;
}

static int cmd_export(const char *out, const char *op, const char *cc)
{
	if (op && !pf_operator_ok(op))
		return bad("--operator takes 1 to 40 letters, digits, blanks and . , - & ( ) ' / +, not", op);
	if (cc && !pf_country_ok(cc)) return bad("--country takes two capital letters (PT, DE …), not", cc);
	static struct pf_needles s;
	char *text = NULL;
	u32 len = 0;
	int rc = export_make(op, cc, &s, &text, &len);
	if (rc) return rc;
	strbuf sb;
	sb.buf = text;
	sb.len = len;
	sb.cap = len + 1u;
	sb.overflow = false;
	say_skips(&s);
	if (out) {
		int e = io_replace_file(out, sb_str(&sb), sb.len, 0644);
		if (e < 0) {
			rc = done_err(RC_FAIL, "failed", ",\"text\":null,\"refused\":null", "%s cannot be written: %s", out, strerror(-e));
			goto end;
		}
	}
	if (g_json) {
		strbuf o;
		char *ob = malloc(2u * PF_FILE_MAX + 4096u);
		if (!ob) {
			rc = done_err(RC_FAIL, "failed", NULL, "out of memory");
			goto end;
		}
		sb_init(&o, ob, 2u * PF_FILE_MAX + 4096u);
		sb_puts(&o, "{\"ok\":true,\"code\":\"exported\",\"text\":");
		omng_json_strn(&o, sb_str(&sb), sb.len);
		sb_puts(&o, ",\"refused\":null,\"file\":");
		if (out) omng_json_str(&o, out);
		else sb_puts(&o, "null");
		put_skips(&o, &s);
		sb_puts(&o, "}\n");
		io_write_all(1, sb_str(&o), o.len);
		free(ob);
	} else if (out) {
		dprintf(1, "the profile is written to %s\n", out);
	} else {
		io_write_all(1, sb_str(&sb), sb.len);
	}
end:
	free(text);
	return rc;
}

/* ------------------------------------------------------------------------------------------------------------ scan */
static int cmd_scan(const char *file)
{
	struct pf_needles s;
	char why[512];
	u32 n = 0;
	bool big = false;
	char *t = slurp(file, PF_FILE_MAX, &n, &big);
	if (!t)
		return done_err(big ? RC_LOADER : RC_FAIL, big ? "too-big" : "failed", NULL, big ? "%s is larger than a profile may be"
				: "%s cannot be read", file);
	if (!gather(&s, why, sizeof why)) {
		free(t);
		return done_err(RC_FAIL, "failed", NULL, "%s", why);
	}
	struct pf_hit h;
	struct jv d;
	bool clean = jv_strict(t, n, 32, true, &d) ? pf_scan_json(&s, t, n, &h) : pf_scan_text(&s, "the file", t, n, &h);
	free(t);
	if (!clean) return refuse_scan(&h, &s, false);
	say_skips(&s);
	if (g_json) {
		static char b[4096];
		strbuf sb;
		sb_init(&sb, b, sizeof b);
		sb_puts(&sb, "{\"ok\":true,\"code\":\"clean\",\"refused\":null");
		put_skips(&sb, &s);
		sb_puts(&sb, "}\n");
		io_write_str(1, sb_str(&sb));
	} else {
		dprintf(1, "%s holds no value of this unit's and nothing shaped like a serial, a MAC or encoded data\n", file);
	}
	return RC_OK;
}

/* ------------------------------------------------------------------------------------------------------------ import */
static int lock_take(void)
{
	char d[PATH_MAX];
	snprintf(d, sizeof d, "%s", rp(OMNG_STATUS_DIR));
	(void)mkdir_p(d, 0755);
	int fd = open(rp(OMNG_STATUS_DIR "/profile.lock"), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
	if (fd < 0) return -errno;
	int e = io_flock_timeout(fd, LOCK_EX, 10000);
	if (e < 0) {
		close(fd);
		return e;
	}
	return fd;
}

/* the installed local profiles' names (x_*.json) -> count; *same = NAME's file is there */
static u32 installed(const char *name, bool *same)
{
	u32 n = 0;
	DIR *d = opendir(rp(OMNG_PROFILES_DIR));
	if (same) *same = false;
	if (!d) return 0;
	struct dirent *e;
	while ((e = readdir(d))) {
		size_t l = strlen(e->d_name);
		if (l < 8 || strncmp(e->d_name, "x_", 2) || strcmp(e->d_name + l - 5, ".json")) continue;
		if (name && strlen(name) == l - 5 && !strncmp(e->d_name, name, l - 5)) {
			if (same) *same = true;
			continue;
		}
		n++;
	}
	closedir(d);
	return n;
}

/* THE ONE LOADER on the staged device file: 0 taken · RC_LOADER refused (why) · RC_FAIL it could not judge (why) */
static int loader(const char *file, char *why, u32 cap)
{
	static char out[8192];
	const char *argv[] = { rp(OMNG_BIN_OMCID), "--check-profile", file, NULL };
	int st = 0;
	long r = proc_capture_ex(argv, (const char *const *)environ, PROC_NULL, out, sizeof out, 30000, &st, NULL);
	if (r < 0) {
		snprintf(why, cap, "omcid could not be run to check the profile");
		return RC_FAIL;
	}
	struct jv doc = jv_at(out, out + strlen(out)), v;
	bool ok = false;
	char err[400] = "";
	bool have = jv_is(doc, '{') && jv_get(doc, "ok", &v) && jv_bool(v, &ok);
	(void)jv_get_str(doc, "error", err, sizeof err);
	int rc = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
	if (have && ok && rc == 0) return 0;
	if (have && !ok && rc == 1) {
		snprintf(why, cap, "the profile is refused: %s", err[0] ? err : "omcid's loader does not take it");
		return RC_LOADER;
	}
	snprintf(why, cap, "omcid could not check the profile (exit %d)%s%s", rc, err[0] ? ": " : "", err);
	return RC_FAIL;
}

struct staged {
	char dir[PATH_MAX], dev[PATH_MAX], ini[PATH_MAX];
	bool has_ini;
};

static void unstage(struct staged *g)
{
	if (g->dev[0]) unlink(g->dev);
	if (g->ini[0]) unlink(g->ini);
	if (g->dir[0]) rmdir(g->dir);
	memset(g, 0, sizeof *g);
}

/* the export read, staged as the files that would be installed, judged by the loader, scanned; the plan made. 0, or an rc */
struct imported {
	char *text;
	u32 n;
	struct pf_imp imp;
	strbuf dev, ini;
	char *devb, *inib;
	struct staged g;
	struct pf_needles s;
};

/* x->text (malloc()ed, x->n bytes: x owns it from here) staged, judged by the loader and scanned */
static int prepare_text(struct imported *x)
{
	char why[600];
	x->devb = malloc(PF_DEVICE_MAX + 1);
	x->inib = malloc(PF_INI_MAX + 2);
	if (!x->devb || !x->inib) return done_err(RC_FAIL, "failed", NULL, "out of memory");
	sb_init(&x->dev, x->devb, PF_DEVICE_MAX + 1);
	sb_init(&x->ini, x->inib, PF_INI_MAX + 2);
	if (pf_import_read(x->text, x->n, &x->imp, &x->dev, &x->ini, why, sizeof why))
		return done_err(RC_LOADER, "refused", NULL, "%s", why);
	/* the staged pair: exactly the bytes that get installed */
	snprintf(x->g.dir, sizeof x->g.dir, "%s/tmp/omng_profile.XXXXXX", root());
	if (!mkdtemp(x->g.dir)) {
		x->g.dir[0] = 0;
		return done_err(RC_FAIL, "failed", NULL, "no temporary directory for the profile");
	}
	snprintf(x->g.dev, sizeof x->g.dev, "%s/%s.json", x->g.dir, x->imp.name);
	if (io_replace_file(x->g.dev, sb_str(&x->dev), x->dev.len, 0600) < 0)
		return done_err(RC_FAIL, "failed", NULL, "the profile cannot be staged in %s", x->g.dir);
	if (x->imp.has_ini) {
		snprintf(x->g.ini, sizeof x->g.ini, "%s/%s.ini", x->g.dir, x->imp.name);
		if (io_replace_file(x->g.ini, sb_str(&x->ini), x->ini.len, 0600) < 0)
			return done_err(RC_FAIL, "failed", NULL, "the template cannot be staged in %s", x->g.dir);
	}
	int r = loader(x->g.dev, why, sizeof why);
	if (r) return done_err(r, r == RC_LOADER ? "refused" : "failed", NULL, "%s", why);
	/* the scan again: this unit's values and every shape, over the export as it came (its paths name the fields) */
	if (!gather(&x->s, why, sizeof why)) return done_err(RC_FAIL, "failed", NULL, "%s", why);
	struct pf_hit h;
	if (!pf_scan_json(&x->s, x->text, x->n, &h)) return refuse_scan(&h, &x->s, false);
	return 0;
}

static int prepare(const char *file, struct imported *x)
{
	bool big = false;
	memset(x, 0, sizeof *x);
	x->text = slurp(file, PF_FILE_MAX, &x->n, &big);
	if (!x->text)
		return done_err(big ? RC_LOADER : RC_FAIL, big ? "refused" : "failed", NULL, big ?
				"%s is larger than a profile may be (%u KiB)" : "%s cannot be read", file, PF_FILE_MAX / 1024u);
	return prepare_text(x);
}

static void release(struct imported *x)
{
	unstage(&x->g);
	free(x->text);
	free(x->devb);
	free(x->inib);
}

/* the pair installed; *was = that very pair was installed already. replace (keep --replace): a different profile of the same name
 * is replaced (the template written first, then the device file; an old template the new pair lacks removed last) */
static int install(struct imported *x, bool *was, bool replace, bool *replaced)
{
	char why[400];
	int fd = lock_take();
	if (fd < 0) return done_err(RC_FAIL, "busy", NULL, "another profile installation is running");
	bool same = false;
	u32 n = installed(x->imp.name, &same);
	int rc = RC_OK;
	char dst[PATH_MAX], dsti[PATH_MAX], dstu[PATH_MAX];
	static char ub[PF_USE_MAX + 1];
	strbuf use;
	snprintf(dst, sizeof dst, "%s/%s.json", rp(OMNG_PROFILES_DIR), x->imp.name);
	snprintf(dsti, sizeof dsti, "%s/%s.ini", rp(OMNG_PROFILES_DIR), x->imp.name);
	snprintf(dstu, sizeof dstu, "%s/%s.use", rp(OMNG_PROFILES_DIR), x->imp.name);
	/* W1245: what choosing it sets beside its model (pf.h "use"): the device file cannot hold it */
	sb_init(&use, ub, sizeof ub);
	pf_use_write(&x->imp, &use);
	if (!sb_ok(&use) || use.len > PF_USE_MAX) {
		close(fd);
		return done_err(RC_FAIL, "failed", NULL, "the profile's record does not fit (%u bytes)", PF_USE_MAX);
	}
	*was = false;
	if (replaced) *replaced = false;
	if (same) {
		u32 l = 0, li = 0, lu = 0;
		char *cur = slurp(dst, PF_DEVICE_MAX, &l, NULL), *curi = slurp(dsti, PF_INI_MAX + 1, &li, NULL),
		     *curu = slurp(dstu, PF_USE_MAX, &lu, NULL);
		bool eq = cur && l == x->dev.len && !memcmp(cur, sb_str(&x->dev), l) &&
			  (x->imp.has_ini ? (curi && li == x->ini.len && !memcmp(curi, sb_str(&x->ini), li)) : !curi);
		/* the record is the profile's too (two profiles may differ in it alone: the family's rows); a pair installed by an
		 * older firmware has none — it gets this one, which is what the pair was made from */
		bool use_eq = curu && lu == use.len && !memcmp(curu, sb_str(&use), lu);
		bool no_use = !curu && access(dstu, F_OK);
		free(cur);
		free(curi);
		free(curu);
		if (eq && (use_eq || no_use)) {
			*was = true;
			if (no_use && io_replace_file(dstu, sb_str(&use), use.len, 0644) < 0)
				rc = done_err(RC_FAIL, "failed", NULL, "the profile's record cannot be written to %s (flash full?)",
					      rp(OMNG_PROFILES_DIR));
			goto end;
		}
		if (!replace) {
			rc = done_err(RC_LOADER, "refused", NULL, "a different profile named %s is installed already: remove it first "
				      "(omng profile remove %s)", x->imp.name, x->imp.name);
			goto end;
		}
		if (replaced) *replaced = true;
	}
	if (!same && n >= PF_LOCAL_MAX) {
		rc = done_err(RC_LOADER, "refused", NULL, "%u profiles are installed already, the most there may be: remove one first "
			      "(omng profile list)", n);
		goto end;
	}
	snprintf(why, sizeof why, "%s", rp(OMNG_PROFILES_DIR));
	if (mkdir_p(why, 0755) < 0) {
		rc = done_err(RC_FAIL, "failed", NULL, "%s cannot be made", why);
		goto end;
	}
	/* the template first: the device file names it, and a device file without its template would not load; the record
	 * before the device file too (the device file makes the profile installed) */
	if ((x->imp.has_ini && io_replace_file(dsti, sb_str(&x->ini), x->ini.len, 0644) < 0) ||
	    io_replace_file(dstu, sb_str(&use), use.len, 0644) < 0 ||
	    io_replace_file(dst, sb_str(&x->dev), x->dev.len, 0644) < 0) {
		unlink(dst);
		unlink(dsti);
		unlink(dstu);
		rc = done_err(RC_FAIL, "failed", NULL, "the profile cannot be written to %s (flash full?)", rp(OMNG_PROFILES_DIR));
	} else if (same && !x->imp.has_ini) {
		unlink(dsti);   /* (a replaced profile's template the new one does not name) */
	}
end:
	close(fd);
	return rc;
}

/* the trial's extra words for --labels: the label changes the plan without --labels lacks (the journal plans that one itself) */
static void label_extra(const struct imported *x, const char **av, u32 *ac, u32 max)
{
	static char a[8192], b[8192];
	static char wbuf[4][8192];
	strbuf o1, o2, c1, c2;
	char why[200];
	struct pf_plan_in in = { &x->imp, opt_get, NULL, { NULL, 0 }, true, false };
	sb_init(&o1, wbuf[0], sizeof wbuf[0]);
	sb_init(&c1, a, sizeof a);
	sb_init(&o2, wbuf[1], sizeof wbuf[1]);
	sb_init(&c2, b, sizeof b);
	if (pf_plan(&in, &o1, &c1, why, sizeof why)) return;
	in.labels = false;
	if (pf_plan(&in, &o2, &c2, why, sizeof why)) return;
	for (char *l = a; *l && *ac < max; ) {
		char *nl = strchr(l, '\n');
		if (nl) *nl = 0;
		char needle[300];
		snprintf(needle, sizeof needle, "%s\n", l);
		if (!strstr(b, needle) && l[0]) av[(*ac)++] = l;
		if (!nl) break;
		l = nl + 1;
	}
}

static int trial(struct imported *x, const char *file, bool labels)
{
	static char out[16384];
	char abs[PATH_MAX], note[96], prog[PATH_MAX];
	const char *av[48];
	u32 ac = 0;
	const char *alt = getenv("OMNG_PROFILE_AGENT");
	if (!realpath(file, abs)) return done_err(RC_TRIAL, "trial-failed", NULL, "%s cannot be named by its full path", file);
	snprintf(prog, sizeof prog, "%s", rp(OMNG_AGENT_PROG));
	if (!alt && access(prog, R_OK))
		return done_err(RC_TRIAL, "no-trials", NULL, "the trial mechanism (the agent API's journal, package omci-utils-ng-assist) is "
				"not installed: install the profile with --install-only and choose it on the page");
	if (alt) {
		av[ac++] = alt;
	} else {
		av[ac++] = OMNG_BIN_UCODE;
		av[ac++] = prog;
	}
	av[ac++] = "try";
	static char pw[PATH_MAX + 16];
	snprintf(pw, sizeof pw, "profile:%s", abs);
	av[ac++] = pw;
	if (labels) label_extra(x, av, &ac, 40);
	snprintf(note, sizeof note, "import %s", x->imp.name);
	av[ac++] = "--keep-if-held";
	av[ac++] = "--note";
	av[ac++] = note;
	av[ac++] = "--json";
	av[ac] = NULL;
	int st = 0;
	long r = proc_capture_ex(av, (const char *const *)environ, PROC_NULL, out, sizeof out, 120000, &st, NULL);
	if (r < 0) return done_err(RC_TRIAL, "trial-failed", NULL, "the trial mechanism could not be run");
	struct jv d = jv_at(out, out + strlen(out)), v, t;
	bool ok = false;
	char err[400] = "", id[32] = "";
	s64 rin = -1;
	if (!jv_is(d, '{') || !jv_get(d, "ok", &v) || !jv_bool(v, &ok))
		return done_err(RC_TRIAL, "trial-failed", NULL, "the trial mechanism gave no answer (exit %d)",
				WIFEXITED(st) ? WEXITSTATUS(st) : -1);
	(void)jv_get_str(d, "error", err, sizeof err);
	(void)jv_get_str(d, "id", id, sizeof id);
	if (jv_get(d, "trial", &t)) rin = jv_get_s64(t, "revert_in_s", -1);
	if (!ok) {
		static char ex[600];
		strbuf sb;
		sb_init(&sb, ex, sizeof ex);
		sb_puts(&sb, ",\"experiment\":null,\"revert_in_s\":null,\"name\":");
		omng_json_str(&sb, x->imp.name);
		return done_err(RC_TRIAL, "trial-failed", sb_str(&sb), "the trial did not start: %s", err[0] ? err : "refused");
	}
	if (g_json) {
		static char b[1024];
		strbuf sb;
		sb_init(&sb, b, sizeof b);
		sb_puts(&sb, "{\"ok\":true,\"code\":\"trial\",\"name\":");
		omng_json_str(&sb, x->imp.name);
		sb_puts(&sb, ",\"experiment\":");
		if (id[0]) omng_json_str(&sb, id);
		else sb_puts(&sb, "null");
		sb_puts(&sb, ",\"revert_in_s\":");
		if (rin >= 0) sb_printf(&sb, "%lld", (long long)rin);
		else sb_puts(&sb, "null");
		sb_puts(&sb, ",\"error\":null}\n");
		io_write_str(1, sb_str(&sb));
	} else {
		dprintf(1, "the profile %s is installed and on trial (%s): it reverts by itself in %lld s, and is removed, unless the "
			"line then holds — omng agent status shows the trial\n", x->imp.name, id[0] ? id : "trial", (long long)rin);
	}
	return RC_OK;
}

static int cmd_import(const char *file, bool plan, bool only, bool labels)
{
	struct imported x;
	int rc = prepare(file, &x);
	if (rc) {
		release(&x);
		return rc;
	}
	if (plan) {
		char *pb = malloc(64 * 1024), *omd = NULL;
		strbuf sb;
		char why[400];
		if (!pb) {
			release(&x);
			return done_err(RC_FAIL, "failed", NULL, "out of memory");
		}
		sb_init(&sb, pb, 64 * 1024);
		struct jv om = doc_of(&omd, OMNG_STATUS_DIR "/omcid.json"), persona = { NULL, 0 };
		if (om.n) (void)jv_get(om, "omcid.persona", &persona);
		struct pf_plan_in in = { &x.imp, opt_get, NULL, persona, labels, false };
		if (pf_plan(&in, &sb, NULL, why, sizeof why)) {
			rc = done_err(RC_LOADER, "refused", NULL, "%s", why);
		} else if (g_json) {
			io_write_all(1, sb_str(&sb), sb.len);
		} else {
			/* the plain form: the same document, the changes one per line */
			struct jv d = jv_at(pb, pb + sb.len), ch, it_v;
			struct jit it;
			dprintf(1, "a trial of %s would make these changes (the trial reverts by itself unless the line then holds):\n",
				x.imp.name);
			if (jv_get(d, "changes", &ch) && jit_start(ch, &it))
				while (jit_next(&it, NULL, &it_v)) {
					char c[300];
					if (jv_str(it_v, c, sizeof c)) dprintf(1, "  %s\n", c);
				}
			dprintf(1, "the plan in full: omng profile import %s --plan --json\n", file);
		}
		free(pb);
		free(omd);
		release(&x);
		return rc;
	}
	if (only) {
		bool was = false;
		rc = install(&x, &was, false, NULL);
		if (!rc) {
			if (g_json) {
				dprintf(1, "{\"ok\":true,\"code\":\"%s\",\"name\":\"%s\",\"file\":\"%s/%s.json\"}\n", was ? "unchanged" : "installed",
					x.imp.name, OMNG_PROFILES_DIR, x.imp.name);
			} else {
				dprintf(1, "the profile %s is %s %s (the line does not change until it is chosen)\n", x.imp.name,
					was ? "already installed in" : "installed in", OMNG_PROFILES_DIR);
			}
		}
		release(&x);
		return rc;
	}
	rc = trial(&x, file, labels);
	release(&x);
	return rc;
}

/* ------------------------------------------------------------------------------------------------------------ use (W1245) */
/* THE PLAN OF CHOOSING A PROFILE AS THE MODEL (W1242, W1245): the import plan's changes (pf_plan: the base, every model / family /
 * change option unset but the owner's OMCC version the profile ran, the family's fact rows) with every label option left as it
 * is (keep_labels: an installed profile presents its own label values while an option is empty) -> a JSON array into o; -1 and
 * why when the plan refuses (o untouched). keep's `changes` (the page's "Use it now") and `use NAME` (the agent API's
 * `try profile:NAME`) are this function, so the page and an agent choosing one profile stage one plan */
static int use_changes(const struct pf_imp *imp, strbuf *o, char *why, u32 cap)
{
	static char pb[64 * 1024], cb[8192];
	strbuf plan, chg;
	struct pf_plan_in in = { imp, opt_get, NULL, { NULL, 0 }, false, true };
	sb_init(&plan, pb, sizeof pb);
	sb_init(&chg, cb, sizeof cb);
	if (pf_plan(&in, &plan, &chg, why, cap)) return -1;
	if (!sb_ok(&chg)) {
		snprintf(why, cap, "the plan does not fit");
		return -1;
	}
	sb_putc(o, '[');
	bool first = true;
	for (char *l = cb; *l; ) {
		char *nl = strchr(l, '\n');
		if (nl) *nl = 0;
		if (l[0]) {
			if (!first) sb_putc(o, ',');
			first = false;
			omng_json_str(o, l);
		}
		if (!nl) break;
		l = nl + 1;
	}
	sb_putc(o, ']');
	return 0;
}

/* a name `use` takes: an installed profile's (x_…, pf_name_ok) or any other device name of the persona option's grammar (a-z,
 * 0-9, _; 1..40) — whether the library holds it is THE option validator's to say where the choice is applied */
static bool use_name_ok(const char *s)
{
	size_t n = s ? strlen(s) : 0;
	if (n >= 2 && s[0] == 'x' && s[1] == '_') return pf_name_ok(s);
	if (!n || n > PF_NAME_MAX) return false;
	for (size_t i = 0; i < n; i++)
		if (!((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= '0' && s[i] <= '9') || s[i] == '_')) return false;
	return true;
}

/* what choosing NAME as the model changes (use_changes): an installed profile from its pair and its .use record, any other name
 * (a shipped device, auto, generic) with no fact recorded. Nothing written */
static int cmd_use(const char *name)
{
	static struct pf_imp imp;
	static char ob[12 * 1024];
	char why[400], p[PATH_MAX];
	char *dev = NULL, *use = NULL;
	u32 dn = 0, un = 0;
	bool local = name[0] == 'x' && name[1] == '_', recorded = true, big = false;
	int rc = RC_OK;
	strbuf o;
	if (!use_name_ok(name))
		return bad("a profile's name is a-z, 0-9 and _ (1 to 40; an installed one x_NAME), not", name);
	memset(&imp, 0, sizeof imp);
	if (local) {
		snprintf(p, sizeof p, "%s/%s.json", rp(OMNG_PROFILES_DIR), name);
		dev = slurp(p, PF_DEVICE_MAX, &dn, &big);
		if (!dev) {
			if (big || !access(p, F_OK))
				return done_err(RC_FAIL, "failed", NULL, "%s's file cannot be read%s", name, big ? " (larger than a profile may be)" : "");
			return done_err(RC_LOADER, "not-installed", NULL, "%s is not installed (omng profile list)", name);
		}
		snprintf(p, sizeof p, "%s/%s.use", rp(OMNG_PROFILES_DIR), name);
		use = slurp(p, PF_USE_MAX, &un, &big);
		if (!use && (big || !access(p, F_OK))) {
			free(dev);
			return done_err(RC_FAIL, "failed", NULL, "%s's record (its .use file) cannot be read%s", name,
					big ? " (larger than a record may be)" : "");
		}
		if (pf_local_read(dev, dn, use, un, &imp, &recorded, why, sizeof why)) {
			rc = done_err(RC_LOADER, "refused", NULL, "%s: %s", name, why);
			goto out;
		}
		if (!str_eq(imp.name, name)) {
			rc = done_err(RC_LOADER, "refused", NULL, "%s: its file names another profile (%s)", name, imp.name);
			goto out;
		}
	} else {
		snprintf(imp.name, sizeof imp.name, "%s", name);
	}
	sb_init(&o, ob, sizeof ob);
	if (use_changes(&imp, &o, why, sizeof why)) {
		rc = done_err(RC_LOADER, "refused", NULL, "%s: %s", name, why);
		goto out;
	}
	if (g_json) {
		static char b[16 * 1024];
		strbuf sb;
		sb_init(&sb, b, sizeof b);
		sb_puts(&sb, "{\"ok\":true,\"code\":\"plan\",\"name\":");
		omng_json_str(&sb, name);
		sb_printf(&sb, ",\"local\":%s,\"recorded\":%s,\"changes\":%s,\"error\":null}\n", local ? "true" : "false",
			  recorded ? "true" : "false", sb_str(&o));
		io_write_str(1, sb_str(&sb));
	} else {
		struct jv d = jv_at(ob, ob + o.len), it_v;
		struct jit it;
		dprintf(1, "choosing %s as the model changes:\n", name);
		if (jit_start(d, &it))
			while (jit_next(&it, NULL, &it_v)) {
				char c[300];
				if (jv_str(it_v, c, sizeof c)) dprintf(1, "  %s\n", c);
			}
	}
	if (!recorded)
		dprintf(2, "profile: %s was installed by an older firmware: the OMCC version and the family's rows it ran with are not "
			"known, so choosing it clears them (keep or import it again to record them)\n", name);
out:
	free(dev);
	free(use);
	return rc;
}

/* ------------------------------------------------------------------------------------------------------------ keep (W1230) */
/* the profile IN FORCE kept as an installed profile under the owner's label (pf.h "keep"); no UCI write. Afterwards omcid is
 * asked to read it — `ubus call omcid reload {dry_run: true}`: a dry run resolves and plans, applies nothing, and reads the
 * library again (library.json lists the new profile). --json carries `changes`: what choosing it means (keep_use) */
static int cmd_keep(const char *label, bool replace)
{
	static struct imported x;
	static struct pf_needles s;
	char name[PF_NAME_MAX + 1], why[400];
	char *text = NULL;
	u32 len = 0;
	if (!label) return bad("keep needs", "--label TEXT");
	if (!pf_label_ok(label))
		return bad("--label takes 1 to 64 characters, no control character and no blank first or last, not", label);
	if (!pf_name_of_label(label, name, sizeof name))
		return bad("--label needs a letter or a digit (a-z, 0-9) for the profile's name, not", label);
	int rc = export_make(NULL, NULL, &s, &text, &len);
	if (rc) return rc;
	memset(&x, 0, sizeof x);
	x.text = malloc(PF_FILE_MAX + 1);
	if (!x.text) {
		free(text);
		return done_err(RC_FAIL, "failed", NULL, "out of memory");
	}
	strbuf sb;
	sb_init(&sb, x.text, PF_FILE_MAX + 1);
	if (pf_export_relabel(text, len, name, label, &sb, why, sizeof why)) {
		free(text);
		release(&x);
		return done_err(RC_LOADER, "refused", NULL, "%s", why);
	}
	free(text);
	x.n = sb.len;
	rc = prepare_text(&x);
	bool was = false, replaced = false;
	if (!rc) rc = install(&x, &was, replace, &replaced);
	if (rc) {
		release(&x);
		return rc;
	}
	/* omcid reads it: a dry-run reload (nothing applied); an omcid that does not answer reads it at its next start or reload */
	char ans[2048];
	u32 al = 0;
	bool cut = false;
	int spawn = 0;
	int r = omng_ubus_call_ex("omcid", "reload", "{\"by\":\"profile\",\"dry_run\":true}", 30, ans, sizeof ans, true, &al, &cut,
				  &spawn);
	bool read = r == 0 && !cut;
	const char *code = was ? "unchanged" : replaced ? "replaced" : "kept";
	if (g_json) {
		static char b[16384];
		strbuf o;
		sb_init(&o, b, sizeof b);
		sb_puts(&o, "{\"ok\":true,\"code\":");
		omng_json_str(&o, code);
		sb_puts(&o, ",\"name\":");
		omng_json_str(&o, x.imp.name);
		sb_puts(&o, ",\"label\":");
		omng_json_str(&o, label);
		sb_printf(&o, ",\"file\":\"%s/%s.json\",\"read\":%s,\"changes\":", OMNG_PROFILES_DIR, x.imp.name, read ? "true" : "false");
		/* what choosing it means (use_changes: `use NAME`'s plan; null when the plan refuses — the profile stays kept, nothing
		 * is offered to stage) */
		if (use_changes(&x.imp, &o, why, sizeof why)) sb_puts(&o, "null");
		sb_puts(&o, ",\"error\":null}\n");
		io_write_str(1, sb_str(&o));
	} else {
		dprintf(1, "the profile in force is %s as %s (%s/%s.json): choose it as the model to use it%s\n",
			was ? "already kept" : replaced ? "kept again" : "kept", x.imp.name, OMNG_PROFILES_DIR, x.imp.name,
			read ? "" : " — omcid did not answer: it lists the profile once it starts or reloads");
	}
	release(&x);
	return RC_OK;
}

/* ------------------------------------------------------------------------------------------------------------ try (W1230) */
/* a draft of the identity options (omng_draft.h) tried through the journal; the journal's own --json reply is the answer */
static int cmd_try(const char *file, bool dry, bool iu)
{
	static struct omng_draft d;
	static char wbuf[64 * 1024], out[16384];
	static const char *av[256];
	char why[400], prog[PATH_MAX];
	const char *alt = getenv("OMNG_PROFILE_AGENT");
	u32 n = 0, ac = 0;
	bool big = false;
	char *text = slurp(file, OMNG_DRAFT_TEXT_MAX, &n, &big);
	if (!text)
		return done_err(big ? RC_LOADER : RC_FAIL, big ? "refused" : "failed", NULL, big ?
				"%s is larger than a draft may be (%u bytes)" : "%s cannot be read", file, OMNG_DRAFT_TEXT_MAX);
	int pr = omng_draft_parse(text, n, &d, why, sizeof why);
	free(text);
	if (pr) return done_err(RC_LOADER, "refused", NULL, "%s", why);
	if (!d.n) return done_err(RC_LOADER, "refused", NULL, "the draft names no option: there is nothing to try");
	snprintf(prog, sizeof prog, "%s", rp(OMNG_AGENT_PROG));
	if (!alt && access(prog, R_OK))
		return done_err(RC_TRIAL, "no-trials", NULL, "the trial mechanism (the agent API's journal, package omci-utils-ng-assist) is "
				"not installed: save the changes instead");
	if (alt) {
		av[ac++] = alt;
	} else {
		av[ac++] = OMNG_BIN_UCODE;
		av[ac++] = prog;
	}
	av[ac++] = "try";
	int nw = omng_draft_words(&d, wbuf, sizeof wbuf, av + ac, (u32)ARRAY_LEN(av) - ac - 8u);
	if (nw < 0) return done_err(RC_FAIL, "failed", NULL, "the draft's changes do not fit the trial's command line");
	ac += (u32)nw;
	av[ac++] = "--keep-if-held";
	av[ac++] = "--note";
	av[ac++] = "the ONT profile page";
	if (dry) av[ac++] = "--dry-run";
	if (iu) av[ac++] = "--i-understand";
	av[ac++] = "--json";
	av[ac] = NULL;
	int st = 0;
	long r = proc_capture_ex(av, (const char *const *)environ, PROC_NULL, out, sizeof out, 120000, &st, NULL);
	if (r < 0) return done_err(RC_TRIAL, "trial-failed", NULL, "the trial mechanism could not be run");
	struct jv rep_doc = jv_at(out, out + strlen(out)), v;
	bool ok = false;
	char err[400] = "";
	if (!jv_is(rep_doc, '{') || !jv_get(rep_doc, "ok", &v) || !jv_bool(v, &ok))
		return done_err(RC_TRIAL, "trial-failed", NULL, "the trial mechanism gave no answer (exit %d)",
				WIFEXITED(st) ? WEXITSTATUS(st) : -1);
	(void)jv_get_str(rep_doc, "error", err, sizeof err);
	if (g_json) {
		/* the journal's reply as it is: one line */
		size_t l = strcspn(out, "\n");
		(void)io_write_all(1, out, (u32)l);
		io_write_str(1, "\n");
	} else if (ok) {
		char id[32] = "";
		(void)jv_get_str(rep_doc, "id", id, sizeof id);
		if (dry)
			dprintf(1, "the trial would make these changes; nothing was changed (omng profile try %s --json shows the costs)\n", file);
		else
			dprintf(1, "the changes are on trial (%s): they revert by themselves unless the line then holds — omng agent status "
				"shows the trial\n", id[0] ? id : "trial");
	}
	if (!ok) {
		if (!g_json) dprintf(2, "profile: the trial did not start: %s\n", err[0] ? err : "refused");
		return RC_TRIAL;
	}
	return RC_OK;
}

/* ------------------------------------------------------------------------------------------------------------ list / remove */
static int cmd_list(void)
{
	char *omd = NULL;
	struct jv om = doc_of(&omd, OMNG_STATUS_DIR "/omcid.json"), local = { NULL, 0 };
	if (om.n) (void)jv_get(om, "omcid.persona.library.local", &local);
	const char *base = opt_get(NULL, "gpon.onu.persona");
	static char b[16384];
	strbuf sb;
	sb_init(&sb, b, sizeof b);
	sb_printf(&sb, "{\"ok\":true,\"code\":\"listed\",\"max\":%u,\"profiles\":[", PF_LOCAL_MAX);
	DIR *d = opendir(rp(OMNG_PROFILES_DIR));
	u32 k = 0;
	if (!g_json) dprintf(1, "the installed profiles (%s, at most %u):\n", OMNG_PROFILES_DIR, PF_LOCAL_MAX);
	if (d) {
		struct dirent *e;
		while ((e = readdir(d))) {
			size_t l = strlen(e->d_name);
			if (l < 8 || strncmp(e->d_name, "x_", 2) || strcmp(e->d_name + l - 5, ".json")) continue;
			char name[PF_NAME_MAX + 8], p[PATH_MAX], label[96] = "", lerr[200] = "";
			snprintf(name, sizeof name, "%.*s", (int)(l - 5), e->d_name);
			snprintf(p, sizeof p, "%s/%s", rp(OMNG_PROFILES_DIR), e->d_name);
			u32 n = 0;
			char *t = slurp(p, PF_DEVICE_MAX, &n, NULL);
			if (t) (void)jv_get_str(jv_at(t, t + n), "device.label", label, sizeof label);
			free(t);
			snprintf(p, sizeof p, "%s/%s.ini", rp(OMNG_PROFILES_DIR), name);
			bool ini = !access(p, F_OK), inforce = base && str_eq(base, name);
			int loaded = -1;            /* omcid.json persona.library.local[]: -1 = not said */
			struct jit it;
			struct jv x, v;
			if (local.n && jit_start(local, &it))
				while (jit_next(&it, NULL, &x)) {
					char nm[64];
					bool lb = false;
					if (jv_get_str(x, "name", nm, sizeof nm) && str_eq(nm, name) && jv_get(x, "loaded", &v) && jv_bool(v, &lb)) {
						loaded = lb;
						(void)jv_get_str(x, "error", lerr, sizeof lerr);
					}
				}
			sb_puts(&sb, k++ ? ",{\"name\":" : "{\"name\":");
			omng_json_str(&sb, name);
			sb_puts(&sb, ",\"label\":");
			if (label[0]) omng_json_str(&sb, label);
			else sb_puts(&sb, "null");
			sb_printf(&sb, ",\"bytes\":%u,\"template\":%s,\"in_force\":%s,\"loaded\":%s,\"error\":", n, ini ? "true" : "false",
				  inforce ? "true" : "false", loaded < 0 ? "null" : loaded ? "true" : "false");
			if (lerr[0]) omng_json_str(&sb, lerr);
			else sb_puts(&sb, "null");
			sb_putc(&sb, '}');
			if (!g_json)
				dprintf(1, "  %-24s %s%s%s%s\n", name, label[0] ? label : "(no label)", inforce ? " — the base in force" : "",
					loaded == 0 ? " — omcid does not load it: " : "", loaded == 0 ? lerr : "");
		}
		closedir(d);
	}
	sb_puts(&sb, "]}\n");
	free(omd);
	if (g_json) io_write_str(1, sb_str(&sb));
	else if (!k) dprintf(1, "  none\n");
	return RC_OK;
}

static int cmd_remove(const char *name)
{
	if (!pf_name_ok(name)) return bad("an installed profile's name is x_ and up to 38 of a-z, 0-9 and _, not", name);
	const char *base = opt_get(NULL, "gpon.onu.persona");
	if (base && str_eq(base, name))
		return done_err(RC_LOADER, "in-force", NULL, "%s is the base in force (gpon.onu.persona): choose another base first", name);
	int fd = lock_take();
	if (fd < 0) return done_err(RC_FAIL, "busy", NULL, "another profile installation is running");
	char p[PATH_MAX], pi[PATH_MAX], pu[PATH_MAX];
	snprintf(p, sizeof p, "%s/%s.json", rp(OMNG_PROFILES_DIR), name);
	snprintf(pi, sizeof pi, "%s/%s.ini", rp(OMNG_PROFILES_DIR), name);
	snprintf(pu, sizeof pu, "%s/%s.use", rp(OMNG_PROFILES_DIR), name);
	bool had = !access(p, F_OK) || !access(pi, F_OK) || !access(pu, F_OK);
	int e1 = unlink(p) && errno != ENOENT ? -errno : 0;   /* (the device file first: it makes the profile installed) */
	int e2 = unlink(pi) && errno != ENOENT ? -errno : 0;
	int e3 = unlink(pu) && errno != ENOENT ? -errno : 0;
	close(fd);
	if (e1 || e2 || e3)
		return done_err(RC_FAIL, "failed", NULL, "%s cannot be removed: %s", name, strerror(-(e1 ? e1 : e2 ? e2 : e3)));
	if (g_json) dprintf(1, "{\"ok\":true,\"code\":\"%s\",\"name\":\"%s\"}\n", had ? "removed" : "absent", name);
	else dprintf(1, "%s %s\n", name, had ? "is removed" : "is not installed: nothing to remove");
	return RC_OK;
}

/* ------------------------------------------------------------------------------------------------------------ main */
int main(int argc, char **argv, char **envp)
{
	(void)envp;
	const char *verb = argc > 1 ? argv[1] : NULL;
	if (verb && (str_eq(verb, "--help") || str_eq(verb, "-h") || str_eq(verb, "help"))) return usage_fd(1);
	if (!verb) {
		io_write_str(2, "profile: a command is needed: export, scan, import, list, remove, keep, use or try\n");
		return usage_fd(2);
	}
	bool is_export = str_eq(verb, "export"), is_scan = str_eq(verb, "scan"), is_import = str_eq(verb, "import"),
	     is_list = str_eq(verb, "list"), is_remove = str_eq(verb, "remove"), is_keep = str_eq(verb, "keep"),
	     is_try = str_eq(verb, "try"), is_use = str_eq(verb, "use");
	if (!is_export && !is_scan && !is_import && !is_list && !is_remove && !is_keep && !is_try && !is_use)
		return bad(verb[0] == '-' ? "a command first, not" : "unknown command", verb);
	const char *out = NULL, *op = NULL, *cc = NULL, *arg = NULL, *label = NULL;
	bool plan = false, only = false, labels = false, replace = false, dry = false, iu = false;
	for (int i = 2; i < argc; i++) {
		const char *a = argv[i];
		if (str_eq(a, "--json")) g_json = true;
		else if (str_eq(a, "--help") || str_eq(a, "-h")) return usage_fd(1);
		else if (is_export && str_eq(a, "--out") && i + 1 < argc) out = argv[++i];
		else if (is_export && str_eq(a, "--operator") && i + 1 < argc) op = argv[++i];
		else if (is_export && str_eq(a, "--country") && i + 1 < argc) cc = argv[++i];
		else if (is_import && str_eq(a, "--plan")) plan = true;
		else if (is_import && str_eq(a, "--install-only")) only = true;
		else if (is_import && str_eq(a, "--labels")) labels = true;
		else if (is_keep && str_eq(a, "--label") && i + 1 < argc) label = argv[++i];
		else if (is_keep && str_eq(a, "--replace")) replace = true;
		else if (is_try && str_eq(a, "--dry-run")) dry = true;
		else if (is_try && str_eq(a, "--i-understand")) iu = true;
		else if (a[0] == '-') return bad("unknown option here (or it needs a value)", a);
		else if (!arg && (is_scan || is_import || is_remove || is_try || is_use)) arg = a;
		else return bad("unexpected argument", a);
	}
	if (plan && only) return bad("--plan and --install-only exclude each other", "--install-only");
	if ((is_scan || is_import || is_try) && !arg) return bad("a FILE is needed after", verb);
	if ((is_remove || is_use) && !arg) return bad("a NAME is needed after", verb);
	if (is_export) return cmd_export(out, op, cc);
	if (is_scan) return cmd_scan(arg);
	if (is_import) return cmd_import(arg, plan, only, labels);
	if (is_list) return cmd_list();
	if (is_keep) return cmd_keep(label, replace);
	if (is_try) return cmd_try(arg, dry, iu);
	if (is_use) return cmd_use(arg);
	return cmd_remove(arg);
}
