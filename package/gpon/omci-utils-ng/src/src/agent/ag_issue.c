/* SPDX-License-Identifier: GPL-2.0-only */
/* ag_issue.c — `omng agent issue`: a GitHub bug report / feature request drafted from what the module knows (TASKS #669, W1007;
 * the user's decision 2026-10-30).
 *
 *   omng agent issue --symptom TEXT [--kind bug|feature] [--last N] [--wait S] [--json]
 *
 * THE BODY (markdown): the owner's words (--symptom), the firmware (/etc/peterpon_release), the module (`omng stick_id --json`:
 * the board family, the models it fits, the EEPROM and the factory marks — W1135) and what the firmware was built for (/tmp/sysinfo:
 * the device tree's model, which one DTB shares between the MA5671A, the G-010S-P and the FS stick), the line
 * (the monitor's PLOAM state, omcid's MIB resets and re-registrations), the OLT as omcid read it (vendor / equipment / version —
 * the three the user's decision names; no other identity value), the Connection assistant's verdict (`omci_assist --json`:
 * each stage's state and code, each finding's code / severity / stage — never its text), omcid's Service Map in counts and
 * the services not delivered with their reason, every agent experiment of this boot plus the last N before it, and what is
 * still wrong. A bug report attaches the logger's report — ONLY a no-consent pack (pon_watch.json `personal` 0): a pack made
 * with the owner's consent to personal data is never offered for a public page. The draft names the file's size AND its SHA-256
 * (W1067, TASKS #683: a maintainer matches the attachment to the draft — the logger re-packs every few minutes, so the file the
 * owner drags in may be a later one); size and digest come from ONE open of the file, so they describe the same pack.
 *
 * WHAT NEVER GOES IN (fail closed): the GPON serial, the PLOAM password, the LOID pair, MAC / IP addresses, goi_config, a
 * note or a `run` command's words (both free text, classed personal in agent.json), a U-Boot env value, and the old / new
 * value of any option whose name or value looks like an identity (value_ok below). A credential's value is "(hidden)" in the
 * history already (agent.uc CRED).
 *
 * WHERE IT GOES: omci_agent.main.issue_url (empty by default: no public repository yet) — empty: the output says to send the
 * text and the file to whoever gave the owner this firmware; set: the new-issue URL of that page (the report file is attached
 * through GitHub's web form: its API cannot upload files). The module never posts and holds no GitHub credential; the owner
 * submits (an agent only through the owner's own `gh`, with the owner's OK — the reference says so). */
#define _GNU_SOURCE
#include "ag.h"
#include "io/io.h"
#include "proc/proc.h"
#include "sha256/sha256.h"
#include "../common/omng_status.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>

/* ------------------------------------------------------------------------------------------- small helpers */
/* the file's size and SHA-256 (64 lowercase hex digits + NUL into hex), from one descriptor: false when it cannot be read whole */
static bool file_sha256(const char *path, long *bytes, char hex[65])
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0) return false;
	struct sha256 h;
	static u8 buf[16 * 1024];
	u8 d[SHA256_LEN];
	long total = 0;
	ssize_t r;
	sha256_init(&h);
	while ((r = read(fd, buf, sizeof buf)) != 0) {
		if (r < 0) {
			if (errno == EINTR) continue;
			close(fd);
			return false;
		}
		sha256_update(&h, buf, (size_t)r);
		total += (long)r;
	}
	close(fd);
	sha256_final(&h, d);
	for (u32 i = 0; i < SHA256_LEN; i++) snprintf(hex + 2 * i, 3, "%02x", d[i]);
	*bytes = total;
	return true;
}

static void md_text(strbuf *sb, const char *s, u32 max)
{
	/* one line of plain text: control bytes become spaces; past max bytes cut on a UTF-8 boundary, with "..." */
	size_t n = strlen(s), cut = n;
	if (n > max) {
		cut = max;
		while (cut > 0 && ((u8)s[cut] & 0xC0u) == 0x80u) cut--;
	}
	for (size_t i = 0; i < cut; i++) sb_putc(sb, (u8)s[i] < 0x20 ? ' ' : s[i]);
	if (cut < n) sb_puts(sb, "...");
}

static bool doc_writer_alive(struct jv d)
{
	return d.n && ag_pid_alive(jv_get_s64(d, "pid", 0));
}

static const char *ostate(s64 s)
{
	static const char *const n[] = { "O0", "O1", "O2", "O3", "O4", "O5", "O6", "O7" };
	return s >= 0 && s <= 7 ? n[s] : "unknown";
}

/* an option whose old / new value may be shown: not a credential, not an identity, not an address (fail closed) */
static bool name_ok(const char *target)
{
	if (strncmp(target, "service:", 8) == 0) return true;
	if (strncmp(target, "uci:", 4)) return false;                      /* env: values are never shown */
	static const char *const pkg_deny[] = { "uci:rpcd.", "uci:dropbear.", "uci:system.", "uci:uhttpd.", "uci:sfp_eeprom.",
						"uci:wireless.", "uci:luci." };
	for (u32 i = 0; i < ARRAY_LEN(pkg_deny); i++)
		if (!strncmp(target, pkg_deny[i], strlen(pkg_deny[i]))) return false;
	const char *opt = strrchr(target, '.');
	if (!opt) return false;
	opt++;
	char lo[64];
	u32 i = 0;
	for (; opt[i] && i + 1 < sizeof lo; i++) lo[i] = (char)((opt[i] >= 'A' && opt[i] <= 'Z') ? opt[i] + 32 : opt[i]);
	lo[i] = 0;
	static const char *const deny[] = { "serial", "passw", "pwd", "loid", "key", "mac", "addr", "ip", "gateway", "dns", "host",
					    "vendor", "equip", "ont_version", "omcid_version", "sw_ver", "hw_ver", "image", "ident",
					    "goi", "user", "name", "model", "uid", "eui", "secret", "token", "ssid" };
	for (u32 k = 0; k < ARRAY_LEN(deny); k++)
		if (strstr(lo, deny[k])) return false;
	size_t l = strlen(lo);
	if (l >= 2 && !strcmp(lo + l - 2, "sn")) return false;
	return true;
}

static bool value_ok(const char *v)
{
	u32 n = 0, hexrun = 0, dots = 0, colons = 0;
	bool digits_dots = true;
	for (const char *p = v; *p; p++, n++) {
		char c = *p;
		bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || strchr(" _.:,@/+-", c);
		if (!ok || n >= 64) return false;
		bool hx = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
		hexrun = hx ? hexrun + 1 : 0;
		if (hexrun >= 8) return false;
		if (c == '.') dots++;
		if (c == ':') colons++;
		if (!(c == '.' || (c >= '0' && c <= '9'))) digits_dots = false;
	}
	if (digits_dots && dots == 3) return false;                        /* an IPv4 address */
	if (colons >= 2) return false;                                      /* a MAC or an IPv6 address */
	return true;
}

/* a URL-encoded query value */
static void url_enc(strbuf *sb, const char *s)
{
	for (const u8 *p = (const u8 *)s; *p; p++) {
		if ((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') || (*p >= '0' && *p <= '9') || strchr("-_.~", *p))
			sb_putc(sb, (char)*p);
		else sb_printf(sb, "%%%02X", *p);
	}
}

/* the issue page from omci_agent.main.issue_url: true and the new-issue base (".../issues"), or false (empty / not a URL) */
static bool issue_page(char *out, u32 cap, bool *set)
{
	char u[256];
	*set = ag_conf_str("issue_url", u, sizeof u) && u[0];
	if (!*set) return false;
	if (strncmp(u, "https://", 8) || strlen(u) > 200) return false;
	for (const char *p = u + 8; *p; p++)
		if (!((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') || (*p >= '0' && *p <= '9') || strchr("-._~/", *p)))
			return false;
	size_t l = strlen(u);
	while (l > 8 && u[l - 1] == '/') u[--l] = 0;
	if (l > 4 && !strcmp(u + l - 4, "/new")) u[l -= 4] = 0;
	if (!strchr(u + 8, '/')) return false;                              /* a host alone is no repository */
	snprintf(out, cap, "%s%s", u, (l >= 7 && !strcmp(u + l - 7, "/issues")) ? "" : "/issues");
	return true;
}

/* ------------------------------------------------------------------------------------------- the parts */
static char g_asst[256 * 1024];
static char g_hist[64 * 1024];
static char g_big2[64 * 1024];

struct wrong { char line[160]; };
static struct wrong g_wrong[24];
static u32 g_nwrong;
static void wrong(const char *fmt, ...) ATTR_PRINTF(1, 2);
static void wrong(const char *fmt, ...)
{
	if (g_nwrong >= ARRAY_LEN(g_wrong)) return;
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(g_wrong[g_nwrong++].line, sizeof g_wrong[0].line, fmt, ap);
	va_end(ap);
}

/* W1135 (TASKS #726 C): the module as `omng stick_id` identifies it — the board family it found (U-Boot + the flash map), the
 * models of that board its EEPROM verdict fits, the EEPROM verdict and the factory marks' maker. Until W1135 this line was the
 * device tree's model ("Huawei MA5671A" on every unit: the MA5671A, Nokia G-010S-P and FS images share ONE DTB —
 * port_scoping/STICK_IDENTIFICATION.md §1.2), which said what is not true on a G-010S-P; that model now says only what the
 * firmware was built for. Only the tool's DIAGNOSTIC values (never its user_set codes: no serial vendor, no EEPROM text). */
static char g_sid[16 * 1024];
static void part_module(strbuf *sb, const char *model, const char *board)
{
	const char *av[] = { ag_p(OMNG_PROGRAM_PATH), "stick_id", "--json", NULL };
	int st = 0;
	bool trunc = false;
	struct stat fs;
	long n = stat(av[0], &fs) ? -1 : proc_capture_ex(av, NULL, PROC_NULL, g_sid, sizeof g_sid, 15000, &st, &trunc);
	struct jv d = n > 0 && !trunc && st == 0 ? jv_at(g_sid, g_sid + n) : (struct jv){ NULL, 0 }, arr, el;
	struct jit it;
	char name[96] = "", verdict[24] = "", eeprom[24] = "", mv[24] = "", mname[64] = "", m[64];
	sb_puts(sb, "- module: ");
	if (!d.n || !jv_get_str(d, "stick_id.board.verdict", verdict, sizeof verdict)) {
		sb_puts(sb, "not identified (omng stick_id gave no answer)\n");
	} else {
		jv_get_str(d, "stick_id.board.name", name, sizeof name);
		char smodel[64] = "", basis[16] = "";
		jv_get_str(d, "stick_id.board.model", smodel, sizeof smodel);
		jv_get_str(d, "stick_id.board.model_basis", basis, sizeof basis);
		if (name[0] && smodel[0]) {
			/* W1169 (TASKS #749): the ONE model stick_id names — the fit whose maker the factory marks name, or the only
			 * fit — leads the line; the board and how sure stay beside it */
			md_text(sb, smodel, 60);
			sb_printf(sb, " (%s; board ", !strcmp(basis, "maker") ? "the maker's marks" : "the only model its EEPROM fits");
			md_text(sb, name, 80);
			sb_printf(sb, ", %s)", verdict);
		} else if (name[0]) {
			/* the models the board's EEPROM verdict fits, else every model of the board */
			bool any = false;
			for (int pass = 0; pass < 2 && !any; pass++)
				if (jv_get(d, pass ? "stick_id.board.models" : "stick_id.board.fits", &arr) && jit_start(arr, &it))
					while (jit_next(&it, NULL, &el))
						if (jv_str(el, m, sizeof m) && m[0]) {
							sb_puts(sb, any ? " / " : "");
							md_text(sb, m, 60);
							any = true;
						}
			sb_puts(sb, any ? " (board " : "(board ");
			md_text(sb, name, 80);
			sb_printf(sb, ", %s)", verdict);
		} else
			sb_printf(sb, "an unknown FALC ON stick (board %s)", verdict);
		if (jv_get_str(d, "stick_id.eeprom.verdict", eeprom, sizeof eeprom) && eeprom[0])
			sb_printf(sb, "; EEPROM %s", eeprom);
		jv_get_str(d, "stick_id.maker.verdict", mv, sizeof mv);
		jv_get_str(d, "stick_id.maker.name", mname, sizeof mname);
		if (mname[0] && (!strcmp(mv, "factory") || !strcmp(mv, "probably"))) {
			sb_printf(sb, "; maker %s ", mv);
			md_text(sb, mname, 60);
		} else if (mv[0])
			sb_printf(sb, "; maker %s", mv);
		sb_putc(sb, '\n');
	}
	sb_puts(sb, "- firmware built for: ");
	md_text(sb, model[0] ? model : "(model unknown)", 80);
	if (board[0]) {
		sb_puts(sb, " (board ");
		md_text(sb, board, 60);
		sb_putc(sb, ')');
	}
	sb_putc(sb, '\n');
}

/* the Connection assistant's verdict: stages + findings codes (never a text: those may quote an identity) */
static void part_assistant(strbuf *sb)
{
	const char *av[] = { ag_p("/usr/bin/omci_assist"), "--json", NULL };
	int st = 0;
	bool trunc = false;
	struct stat s;
	sb_puts(sb, "\n### Connection assistant\n");
	if (stat(av[0], &s)) { sb_puts(sb, "- not installed on this module\n"); return; }
	long n = proc_capture_ex(av, NULL, PROC_NULL, g_asst, sizeof g_asst, 15000, &st, &trunc);
	struct jv d = n > 0 && !trunc ? jv_at(g_asst, g_asst + n) : (struct jv){ NULL, 0 }, arr, el;
	struct jit it;
	char a[64], b[64], c[64];
	if (!d.n || !jv_get(d, "stages", &arr)) {
		char err[160] = "";
		if (d.n) jv_get_str(d, "error", err, sizeof err);
		sb_printf(sb, "- no answer (%s)\n", err[0] ? "it reported an error" : n < 0 ? "it did not finish in 15 s" : "unreadable");
		return;
	}
	sb_puts(sb, "- stages:");
	bool first = true;
	if (jit_start(arr, &it))
		while (jit_next(&it, NULL, &el)) {
			a[0] = b[0] = c[0] = 0;
			jv_get_str(el, "id", a, sizeof a);
			jv_get_str(el, "state", b, sizeof b);
			jv_get_str(el, "code", c, sizeof c);
			sb_printf(sb, "%s %s %s%s%s%s", first ? "" : " ·", a, b, c[0] ? " (" : "", c, c[0] ? ")" : "");
			first = false;
			if (b[0] && strcmp(b, "ok") && strcmp(b, "pass") && strcmp(b, "skip") && strcmp(b, "n/a"))
				wrong("stage %s: %s%s%s%s", a, b, c[0] ? " (" : "", c, c[0] ? ")" : "");
		}
	sb_puts(sb, first ? " none\n" : "\n");
	sb_puts(sb, "- findings:");
	first = true;
	if (jv_get(d, "findings", &arr) && jit_start(arr, &it))
		while (jit_next(&it, NULL, &el)) {
			a[0] = b[0] = c[0] = 0;
			jv_get_str(el, "code", a, sizeof a);
			jv_get_str(el, "severity", b, sizeof b);
			jv_get_str(el, "stage", c, sizeof c);
			bool applied = false;
			struct jv v;
			if (jv_get(el, "applied", &v)) jv_bool(v, &applied);
			sb_printf(sb, "%s %s (%s, %s%s)", first ? "" : " ·", a, b, c, applied ? ", fix applied" : "");
			first = false;
			if (!strcasecmp(b, "error") || !strcasecmp(b, "warn") || !strcasecmp(b, "warning") || !strcasecmp(b, "critical"))
				wrong("finding %s (%s, stage %s)", a, b, c);
		}
	sb_puts(sb, first ? " none\n" : "\n");
}

/* omcid's Service Map: counts, the services not delivered and why, the local settings it could not place */
static void part_services(strbuf *sb)
{
	static struct ag_fbuf sm;
	struct jv d = jv_file_grow(ag_p(AG_D_SVCMAP), &sm), arr, el, v;
	struct jit it;
	sb_puts(sb, "\n### Services (omcid's Service Map)\n");
	if (!d.n || !jv_get(d, "services", &arr)) { sb_puts(sb, "- no Service Map (omcid has not compiled one this boot)\n"); return; }
	u32 yes = 0, no = 0, unk = 0, absent = 0, listed = 0;
	char id[48], role[24], del[16], why[400];
	if (jit_start(arr, &it))
		while (jit_next(&it, NULL, &el)) {
			bool ab = false;
			if (jv_get(el, "absent_uni", &v)) jv_bool(v, &ab);
			if (ab) { absent++; continue; }
			del[0] = 0;
			jv_get_str(el, "delivered", del, sizeof del);
			if (!strcmp(del, "yes")) {
				char ts[16] = "";
				yes++;
				/* TASKS #727 (W1136): "delivered" is the set-up's; a TV service whose frames were not seen reaching the router says so */
				if (jv_get_str(el, "traffic.state", ts, sizeof ts) && !strcmp(ts, "not_seen") && listed++ < 12) {
					id[0] = 0;
					jv_get_str(el, "id", id, sizeof id);
					sb_printf(sb, "- %s multicast: set up, no TV traffic seen reaching the router (%lld passed, %lld arrived)\n", id,
						  (long long)jv_get_s64(el, "traffic.forwarded", 0), (long long)jv_get_s64(el, "traffic.arrived", 0));
				}
				continue;
			}
			if (!strcmp(del, "no")) no++; else unk++;
			if (listed++ >= 12) continue;
			id[0] = role[0] = why[0] = 0;
			jv_get_str(el, "id", id, sizeof id);
			jv_get_str(el, "role", role, sizeof role);
			jv_get_str(el, "why", why, sizeof why);
			sb_printf(sb, "- %s %s: delivered %s", id, role, del[0] ? del : "unknown");
			if (why[0]) { sb_puts(sb, " — "); md_text(sb, why, 240); }
			sb_putc(sb, '\n');
			if (!strcmp(del, "no")) wrong("service %s (%s) is not delivered", id, role);
		}
	sb_printf(sb, "- %u service(s): %u delivered, %u not delivered, %u unknown", yes + no + unk, yes, no, unk);
	if (absent) sb_printf(sb, " (+%u for a UNI this module lacks, not counted)", absent);
	sb_putc(sb, '\n');
	if (jv_get(d, "conflicts", &arr) && jit_start(arr, &it)) {
		char text[300];
		while (jit_next(&it, NULL, &el)) {
			text[0] = 0;
			jv_get_str(el, "text", text, sizeof text);
			sb_puts(sb, "- a local setting not placed: ");
			md_text(sb, text, 240);
			sb_putc(sb, '\n');
			wrong("a local VLAN setting could not be placed");
		}
	}
}

static char g_ids[1024][24];
static bool hist_has(u32 n, const char *id)
{
	for (u32 i = 0; i < n; i++) if (!strcmp(g_ids[i], id)) return true;
	return false;
}

/* one history entry: id, kind, outcome, who closed it, verdict, why; each change's target and (when allowed) old -> new */
static void entry_line(strbuf *sb, struct jv d)
{
	char id[24] = "", kind[24] = "", outc[32] = "", by[32] = "", byc[32] = "", verdict[32] = "", why[200] = "", act[64] = "";
	jv_get_str(d, "id", id, sizeof id);
	jv_get_str(d, "kind", kind, sizeof kind);
	jv_get_str(d, "outcome", outc, sizeof outc);
	jv_get_str(d, "by", by, sizeof by);
	jv_get_str(d, "by_close", byc, sizeof byc);
	jv_get_str(d, "verdict", verdict, sizeof verdict);
	jv_get_str(d, "why", why, sizeof why);
	s64 rc = jv_get_s64(d, "rc", -1000);
	sb_printf(sb, "- %s %s %s", id, kind, outc[0] ? outc : "open");
	if (byc[0] || by[0]) sb_printf(sb, " by %s", byc[0] ? byc : by);
	if (!strcmp(kind, "experiment") && verdict[0]) sb_printf(sb, " (verdict %s)", verdict);
	if (jv_get_str(d, "action", act, sizeof act)) sb_printf(sb, ": %s, exit %lld", act, (long long)rc);
	else if (!strcmp(kind, "run")) sb_printf(sb, ": a command (its words are left out), exit %lld", (long long)rc);
	if (why[0] && strcmp(kind, "run") && !jv_get_str(d, "action", act, sizeof act)) { sb_puts(sb, " — "); md_text(sb, why, 160); }
	sb_putc(sb, '\n');
	struct jv ch, c;
	struct jit it;
	if (jv_get(d, "changes", &ch) && jit_start(ch, &it))
		while (jit_next(&it, NULL, &c)) {
			char t[200] = "", o[200], n[200], co[32] = "", door[24] = "";
			jv_get_str(c, "target", t, sizeof t);
			jv_get_str(c, "outcome", co, sizeof co);
			if (jv_get_str(c, "kind", door, sizeof door) && !strcmp(door, "door")) {
				jv_get_str(c, "door", door, sizeof door);
				sb_printf(sb, "  - one-way door: %s\n", door);
				continue;
			}
			bool cred = false;
			struct jv v;
			if (jv_get(c, "credential", &v)) jv_bool(v, &cred);
			bool ho = jv_get_str(c, "old", o, sizeof o), hn = jv_get_str(c, "new", n, sizeof n);
			sb_puts(sb, "  - ");
			md_text(sb, t, 120);
			if (!cred && name_ok(t) && (!ho || value_ok(o)) && (!hn || value_ok(n)))
				sb_printf(sb, ": %s -> %s", ho ? o : "(absent)", hn ? n : "(absent)");
			else sb_puts(sb, ": (values left out)");
			if (co[0]) sb_printf(sb, " (%s)", co);
			sb_putc(sb, '\n');
		}
}

static void part_experiments(strbuf *sb, u32 last)
{
	char boot[48];
	ag_boot_id(boot, sizeof boot);
	boot[8] = 0;
	strbuf lines;
	sb_init(&lines, g_hist, sizeof g_hist);
	long n = io_read_file(ag_p(AG_HISTORY1), g_big2, sizeof g_big2);
	if (n > 0) sb_putn(&lines, g_big2, (u32)n);
	n = io_read_file(ag_p(AG_HISTORY), g_big2, sizeof g_big2);
	if (n > 0) sb_putn(&lines, g_big2, (u32)n);
	static char *starts[1024];
	u32 k = 0;
	for (char *p = g_hist; p < g_hist + lines.len && k < ARRAY_LEN(starts);) {
		char *nl = memchr(p, '\n', (size_t)(g_hist + lines.len - p));
		if (!nl) break;
		*nl = 0;
		starts[k++] = p;
		p = nl + 1;
	}
	/* this boot's entries (all), then up to `last` earlier ones — oldest first, each once */
	u32 nid = 0, shown = 0, earlier = 0;
	static bool pick[1024];
	memset(pick, 0, sizeof pick);
	for (u32 i = k; i-- > 0;) {
		struct jv d = jv_at(starts[i], starts[i] + strlen(starts[i]));
		char b[24] = "", id[24] = "";
		if (!d.n) continue;
		jv_get_str(d, "boot", b, sizeof b);
		jv_get_str(d, "id", id, sizeof id);
		bool this_boot = boot[0] && !strcmp(b, boot);
		if (!this_boot && earlier >= last) continue;
		if (id[0] && hist_has(nid, id)) continue;
		if (!this_boot) earlier++;
		if (id[0] && nid < ARRAY_LEN(g_ids)) strlcpy(g_ids[nid++], id, sizeof g_ids[0]);
		pick[i] = true;
	}
	sb_printf(sb, "\n### Agent experiments (this boot, and the last %u before it)\n", last);
	for (u32 i = 0; i < k; i++) {
		if (!pick[i]) continue;
		entry_line(sb, jv_at(starts[i], starts[i] + strlen(starts[i])));
		shown++;
	}
	static struct ag_fbuf ob;
	struct jv o = jv_file_grow(ag_p(AG_OPEN), &ob);
	char oid[24] = "", state[24] = "";
	if (o.n && jv_get_str(o, "id", oid, sizeof oid)) {
		jv_get_str(o, "state", state, sizeof state);
		sb_printf(sb, "- %s experiment OPEN (%s)\n", oid, state);
		struct jv ch, c;
		struct jit it;
		if (jv_get(o, "changes", &ch) && jit_start(ch, &it))
			while (jit_next(&it, NULL, &c)) {
				char t[200] = "";
				jv_get_str(c, "target", t, sizeof t);
				sb_puts(sb, "  - ");
				md_text(sb, t, 120);
				sb_putc(sb, '\n');
			}
		wrong("experiment %s is still open (%s)", oid, state);
		shown++;
	}
	if (!shown) sb_puts(sb, "- none recorded\n");
}

/* ------------------------------------------------------------------------------------------- the verb */
int ag_issue(int argc, char **argv)
{
	struct ag_args a;
	int pr = ag_parse(argc, argv, &a);
	if (pr) return pr;
	bool json = a.json;
	if (a.npos) return ag_fail(AG_USAGE, json, "usage", "issue: unknown argument %s", a.pos[0]);
	const char *sym = ag_str(&a, "--symptom"), *kind = ag_str(&a, "--kind");
	if (!kind) kind = "bug";
	if (strcmp(kind, "bug") && strcmp(kind, "feature"))
		return ag_fail(AG_USAGE, json, "usage", "issue: --kind takes bug or feature, not %s", kind);
	bool bug = !strcmp(kind, "bug");
	if (!sym || !sym[0])
		return ag_fail(AG_USAGE, json, "usage", "issue: --symptom TEXT is needed (the owner's own words: what goes wrong, or the "
			       "feature wanted)");
	u32 last = ag_u32(&a, "--last", 10), wait = ag_u32(&a, "--wait", 12);
	g_nwrong = 0;

	static char body[48 * 1024];
	strbuf sb;
	sb_init(&sb, body, sizeof body);
	char rev[64], built[64], model[96] = "", board[96] = "";
	ag_release_value("PETERPON_REVISION", rev, sizeof rev);
	ag_release_value("PETERPON_BUILD_DATE", built, sizeof built);
	if (io_read_file(ag_p("/tmp/sysinfo/model"), model, sizeof model) > 0) model[strcspn(model, "\n")] = 0;
	if (io_read_file(ag_p("/tmp/sysinfo/board_name"), board, sizeof board) > 0) board[strcspn(board, "\n")] = 0;

	sb_puts(&sb, bug ? "### What goes wrong\n" : "### What is wanted\n");
	for (const char *p = sym; *p; p++) sb_putc(&sb, (*p == '\r') ? '\n' : *p);   /* the owner's words, as written */
	sb_puts(&sb, "\n\n### Module\n");
	sb_printf(&sb, "- firmware: Peter-Pon %s%s%s%s\n", rev[0] ? rev : "(revision unknown)", built[0] ? " (built " : "", built,
		  built[0] ? ")" : "");
	part_module(&sb, model, board);

	static struct ag_fbuf mb, ob2;
	struct jv mon = jv_file_grow(ag_p(AG_D_MONITOR), &mb);
	s64 ploam = doc_writer_alive(mon) ? jv_get_s64(mon, "monitor.ploam.state", -1) : -1;
	struct jv om = jv_file_grow(ag_p(AG_D_OMCID), &ob2);
	s64 opid = ag_pid_of("omcid");
	bool om_cur = om.n && opid > 0 && jv_get_s64(om, "pid", 0) == opid;
	sb_printf(&sb, "- line: PLOAM state %s", ostate(ploam));
	if (om_cur) {
		s64 rs = jv_get_s64(om, "omcid.mib_state.resets.olt", -1), rr = jv_get_s64(om, "omcid.reregistrations.count", -1);
		if (rs >= 0) sb_printf(&sb, "; OLT MIB resets since omcid started: %lld", (long long)rs);
		if (rr >= 0) sb_printf(&sb, "; re-registrations: %lld", (long long)rr);
	} else sb_puts(&sb, opid > 0 ? "; omcid runs (no current document)" : "; omcid is NOT running");
	sb_putc(&sb, '\n');
	if (ploam >= 0 && ploam != 5) wrong("the line is in %s, not O5 (registered)", ostate(ploam));
	if (opid <= 0) wrong("omcid is not running");
	if (bug && om_cur && jv_get_s64(om, "omcid.mib_state.resets.olt", 0) >= 3)
		wrong("the OLT reset the MIB %lld times since omcid started", (long long)jv_get_s64(om, "omcid.mib_state.resets.olt", 0));
	/* the OLT as omcid read it (personal in the documents' classes; named by the user's decision for an issue) */
	char ov[64] = "", oe[96] = "", over[96] = "";
	if (om.n) {
		jv_get_str(om, "omcid.olt.vendor_id", ov, sizeof ov);
		jv_get_str(om, "omcid.olt.equipment_id", oe, sizeof oe);
		jv_get_str(om, "omcid.olt.version", over, sizeof over);
	}
	sb_puts(&sb, "- OLT: ");
	if (ov[0] || oe[0] || over[0]) {
		sb_puts(&sb, "vendor ");
		md_text(&sb, ov[0] ? ov : "?", 40);
		sb_puts(&sb, ", equipment ");
		md_text(&sb, oe[0] ? oe : "?", 60);
		sb_puts(&sb, ", version ");
		md_text(&sb, over[0] ? over : "?", 60);
		sb_putc(&sb, '\n');
	} else sb_puts(&sb, "not read yet (omcid learns it from the OLT)\n");

	if (bug) {
		part_assistant(&sb);
		part_services(&sb);
	}
	part_experiments(&sb, last);
	if (bug) {
		sb_puts(&sb, "\n### Still wrong (as the module sees it)\n");
		if (!g_nwrong) sb_puts(&sb, "- nothing the module can see: the problem is in the owner's words above\n");
		for (u32 i = 0; i < g_nwrong; i++) sb_printf(&sb, "- %s\n", g_wrong[i].line);
	}

	/* the attachment: the logger's NO-CONSENT report only */
	bool fresh = false, attach = false;
	long bytes = -1, age = -1;
	char sha[65] = "";
	const char *note = NULL;
	if (bug) {
		static struct ag_fbuf pw;
		struct jv pwd = jv_file_grow(ag_p(AG_D_PONWATCH), &pw);
		bool running = doc_writer_alive(pwd);
		s64 personal = jv_get_s64(pwd, "personal", -1);
		if (!running)
			note = "the PON logger is not running, so there is no report to attach: start it (LuCI: PON Logger, or "
			       "/etc/init.d/pon_watch start) and run omng agent issue again";
		else if (personal != 0)
			note = "the logger is set to include personal data (PON Logger: Include personal data), and such a report must not go "
			       "on a public page: switch that off, Save, and run omng agent issue again";
		else {
			struct jv after;
			int r = ag_pack_now(wait, false, &fresh, &after);
			if (r == 0 && jv_get_s64(after, "personal", -1) == 0 && file_sha256(ag_p(AG_REPORT), &bytes, sha)) {
				attach = true;
				s64 pu = jv_get_s64(after, "pack_up", -1);
				u64 up = ag_uptime_ms() / 1000u;
				age = pu >= 0 && up >= (u64)pu ? (long)(up - (u64)pu) : -1;
			} else note = "the logger made no report to attach";
		}
		sb_puts(&sb, "\n### Attachment\n");
		if (attach)
			sb_printf(&sb, "- %s (%ld bytes, SHA-256 %s, %s): the logger's report WITHOUT personal data (serials, passwords, "
				  "addresses and the OLT's identity are stripped)\n", AG_REPORT, bytes, sha,
				  fresh ? "packed just now" : "the previous pack");
		else sb_printf(&sb, "- none: %s\n", note);
	}

	/* the title, the labels, where it goes */
	static char title[200];
	strbuf tb;
	sb_init(&tb, title, sizeof title);
	char first[120];
	u32 fl = 0;
	for (const char *p = sym; *p && *p != '\n' && *p != '\r' && fl + 1 < sizeof first; p++) first[fl++] = *p;
	first[fl] = 0;
	md_text(&tb, first, 90);
	if (rev[0]) sb_printf(&tb, " (%s)", rev);
	char page[256];
	bool url_set = false, have_page = issue_page(page, sizeof page, &url_set);
	static char url[1024];
	strbuf ub;
	sb_init(&ub, url, sizeof url);
	if (have_page) {
		sb_printf(&ub, "%s/new?template=%s&title=", page, bug ? "bug_report.yml" : "feature_request.yml");
		url_enc(&ub, title);
		if (ub.overflow) { sb_init(&ub, url, sizeof url); sb_printf(&ub, "%s/new", page); }
	}
	const char *how = have_page
		? (bug ? "the user opens the URL (search the existing issues there first), pastes this text and drags the report file "
			 "into the form (GitHub takes files only through its web form); the module never posts"
		       : "the user opens the URL (search the existing issues there first) and pastes this text; the module never posts")
		: url_set ? "omci_agent.main.issue_url is not an https:// address of an issue page: send this text (and the report file) "
			    "to whoever gave you this firmware, the same way you got it"
			  : "there is no public issue page for this firmware yet: send this text (and the report file) to whoever gave "
			    "you this firmware, the same way you got it";
	if (sb.overflow || tb.overflow) return ag_fail(AG_REFUSED, json, "internal", "the draft did not fit in its buffer");

	static char ob[64 * 1024];
	strbuf o;
	sb_init(&o, ob, sizeof ob);
	if (json) {
		ag_json_head(&o, true, "issue");
		sb_puts(&o, ",\"kind\":");
		omng_json_str(&o, bug ? "bug" : "feature");
		sb_puts(&o, ",\"title\":");
		omng_json_str(&o, title);
		sb_puts(&o, ",\"labels\":[");
		omng_json_str(&o, bug ? "bug" : "enhancement");
		sb_puts(&o, "],\"body\":");
		omng_json_strn(&o, sb.buf, sb.len);
		sb_puts(&o, ",\"attach\":");
		if (attach) {
			sb_puts(&o, "{\"path\":");
			omng_json_str(&o, AG_REPORT);
			sb_printf(&o, ",\"bytes\":%ld,\"sha256\":\"%s\",\"fresh\":%s,\"age_s\":", bytes, sha, fresh ? "true" : "false");
			if (age >= 0) sb_printf(&o, "%ld", age); else sb_puts(&o, "null");
			sb_puts(&o, ",\"consent\":false}");
		} else sb_puts(&o, "null");
		sb_puts(&o, ",\"attach_note\":");
		if (note) omng_json_str(&o, note); else sb_puts(&o, "null");
		sb_puts(&o, ",\"submit\":{\"url\":");
		if (have_page) omng_json_str(&o, url); else sb_puts(&o, "null");
		sb_puts(&o, ",\"how\":");
		omng_json_str(&o, how);
		sb_puts(&o, "}}\n");
	} else {
		sb_printf(&o, "Title: %s\nLabels: %s\n\n", title, bug ? "bug" : "enhancement");
		sb_putn(&o, sb.buf, sb.len);
		sb_puts(&o, "\n---\n");
		if (have_page) sb_printf(&o, "New issue: %s\n", url);
		sb_printf(&o, "How to send it: %s.\n", how);
		if (attach) sb_printf(&o, "Attach: " AG_REPORT " (no personal data; SHA-256 %s)\n", sha);
	}
	return ag_out(&o);
}
