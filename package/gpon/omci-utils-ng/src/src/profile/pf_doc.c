/* SPDX-License-Identifier: GPL-2.0-only */
/* pf_doc.c — the export writer, the import reader and the trial's plan (pf.h; W1189 §1.7, §1.8). PURE.
 *
 * THE ALLOW-LIST IS BY CONSTRUCTION: a device member reaches an export only when PROFILE_FIELDS (src/common/profile_fields.h)
 * names it in the `lib_device` column of an EXPORTED row (pf_device_key_ok reads the table itself — no second list to drift),
 * or it is one of the four members every entry needs (name, label, evidence, mib_text). Whatever else omcid's answer carries is
 * not written; a provenance text (about, note, src, <field>_src) is left out at every depth. The line and the verdict are
 * machine-derived from the status documents (omcid.json, omci_stats.json, service_map.json) but for the owner's two texts.
 *
 * THE PLAN of a trial (W1189 §1.7): the base becomes the local profile (gpon.onu.persona = x_<name>); every option of a model,
 * family or change row of PROFILE_FIELDS the owner set is unset (the profile is the one source of the model now); the stack rows
 * the export carries become gpon.onu.persona_fact; a label option takes the profile's value where it is empty, or always with
 * --labels. Credentials and delivery are never touched (no row of those classes is read here). Each change is written in the
 * agent API's syntax (uci:KEY=VALUE, uci:KEY= to unset, uci:KEY+=ITEM for a list item) and each value is judged by THE option
 * validator (gk_check) before it is planned. The `diff` predicts what the OLT will be shown, by W1189 §1.4 R3 (the owner's
 * option, else the base's value, else the module's): a prediction, labelled so — the resolver in omcid decides. */
#include "pf.h"
#include "omng_prof_rows.h"
#include "profile_fields.h"
#include "omng_status.h"
#include "omng_ident.h"
#include "gpon_keys.h"
#include <stdio.h>
#include <string.h>

/* ------------------------------------------------------------------------------------------------------------ keys */
bool pf_is_text_key(const char *k, u32 n)
{
	return (n == 5 && !memcmp(k, "about", 5)) || (n == 4 && !memcmp(k, "note", 4)) || (n == 3 && !memcmp(k, "src", 3)) ||
	       (n > 4 && !memcmp(k + n - 4, "_src", 4));
}

/* the device members every entry carries besides the fields: its name, its display label, its evidence grade (forced
 * provisional) and its template's text (export documents only: the importer writes the file and names it by `mib`) */
static const char *const STRUCT_KEYS[] = { "name", "label", "evidence", "mib_text", NULL };

bool pf_device_key_ok(const char *key, u32 n)
{
	for (u32 i = 0; STRUCT_KEYS[i]; i++)
		if (strlen(STRUCT_KEYS[i]) == n && !memcmp(STRUCT_KEYS[i], key, n)) return true;
	if (n == 3 && !memcmp(key, "mib", 3)) return false;           /* the template is carried as mib_text, never by its name */
	for (size_t r = 0; r < PROFILE_FIELDS_N; r++) {
		const struct profile_field *f = &PROFILE_FIELDS[r];
		if (!f->exported || !f->lib_device) continue;
		/* each blank-separated path; its first component ends at '.' or '[' */
		for (const char *p = f->lib_device; *p; ) {
			while (*p == ' ') p++;
			const char *e = p;
			while (*e && *e != ' ' && *e != '.' && *e != '[') e++;
			if ((u32)(e - p) == n && !memcmp(p, key, n)) return true;
			while (*e && *e != ' ') e++;
			p = e;
		}
	}
	return false;
}

bool pf_name_ok(const char *s)
{
	size_t n = strlen(s);
	if (n < 3 || n > PF_NAME_MAX || s[0] != 'x' || s[1] != '_') return false;
	for (size_t i = 2; i < n; i++)
		if (!((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= '0' && s[i] <= '9') || s[i] == '_')) return false;
	return true;
}

bool pf_operator_ok(const char *s)
{
	size_t n = strlen(s);
	if (!n || n > PF_TEXT_MAX || s[0] == ' ' || s[n - 1] == ' ') return false;
	for (size_t i = 0; i < n; i++) {
		char c = s[i];
		if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || strchr(" .,-&()'/+", c)))
			return false;
	}
	return true;
}

bool pf_country_ok(const char *s)
{
	return strlen(s) == 2 && s[0] >= 'A' && s[0] <= 'Z' && s[1] >= 'A' && s[1] <= 'Z';
}

/* ------------------------------------------------------------------------------------------------------------ helpers */
static bool fail(char *why, u32 cap, const char *text)
{
	snprintf(why, cap, "%s", text);
	return false;
}

static bool key_eq(struct jv k, const char *s)
{
	char b[64];
	return jv_str(k, b, sizeof b) && str_eq(b, s);
}

/* a JSON value's text as a plain string (a string unescaped, a number / literal as written); false for null, an object or an
 * array, or when it does not fit */
static bool val_text(struct jv v, char *out, u32 cap)
{
	if (!v.n || jv_is_null(v) || jv_is(v, '{') || jv_is(v, '[')) return false;
	if (jv_is(v, '"')) return jv_str(v, out, cap);
	if (v.n >= cap) return false;
	memcpy(out, v.p, v.n);
	out[v.n] = 0;
	return true;
}

static bool get_text(struct jv doc, const char *path, char *out, u32 cap)
{
	struct jv v;
	return jv_get(doc, path, &v) && val_text(v, out, cap);
}

static void put_str_or_null(strbuf *sb, const char *s)
{
	if (s) omng_json_str(sb, s);
	else sb_puts(sb, "null");
}

/* a value copied with every provenance text left out, at every depth (*dropped counts them) */
static void copy_value(strbuf *sb, struct jv v, u32 depth, u32 *dropped)
{
	struct jit it;
	struct jv k, x;
	if (depth > 32 || !(jv_is(v, '{') || jv_is(v, '['))) {
		jv_put(sb, v);
		return;
	}
	bool obj = jv_is(v, '{'), first = true;
	sb_putc(sb, obj ? '{' : '[');
	if (jit_start(v, &it))
		while (jit_next(&it, obj ? &k : NULL, &x)) {
			if (obj) {
				char key[96];
				if (jv_str(k, key, sizeof key) && pf_is_text_key(key, (u32)strlen(key))) {
					if (dropped) (*dropped)++;
					continue;
				}
			}
			if (!first) sb_putc(sb, ',');
			first = false;
			if (obj) {
				jv_put(sb, k);
				sb_putc(sb, ':');
			}
			copy_value(sb, x, depth + 1, dropped);
		}
	sb_putc(sb, obj ? '}' : ']');
}

/* a stack row of an export: a fact row of the stack scope (THE grammar, omng_prof_rows.h) */
static bool stack_row_ok(const char *item, char *why, u32 cap)
{
	struct omng_prow r;
	char w[160] = "";
	if (!omng_prow_parse(OMNG_PROW_FACT, item, &r, w, sizeof w)) {
		snprintf(why, cap, "the stack row \"%s\" is refused: %s", item, w);
		return false;
	}
	if (r.scope != OMNG_PS_STACK) {
		snprintf(why, cap, "the stack row \"%s\" is refused: a device row is folded into the device, never carried as a stack row",
			 item);
		return false;
	}
	return true;
}

/* ------------------------------------------------------------------------------------------------------------ the writer */
/* the device of omcid's answer through the allow-list: name first (forced x_…), label, the exported fields in the answer's order,
 * evidence last (forced provisional). 0, or -1 */
static int write_device(strbuf *sb, struct jv dev, struct jv based_on, char *why, u32 cap)
{
	char name[PF_NAME_MAX + 8] = "", bname[PF_NAME_MAX] = "";
	struct jit it;
	struct jv k, x, v;
	bool has_text = false, has_mib = false;
	if (!jv_is(dev, '{')) return fail(why, cap, "omcid's answer holds no device") ? 0 : -1;
	if (jv_get(dev, "name", &v) && jv_str(v, name + 2, sizeof name - 2) && name[2]) {
		if (name[2] == 'x' && name[3] == '_') memmove(name, name + 2, strlen(name + 2) + 1);
		else memcpy(name, "x_", 2);
	} else if (get_text(based_on, "name", bname, sizeof bname) && bname[0]) {
		snprintf(name, sizeof name, "x_%s", bname);
	} else {
		snprintf(name, sizeof name, "x_profile");
	}
	if (!pf_name_ok(name)) {
		snprintf(why, cap, "omcid's answer names the profile \"%s\", which is not a local profile's name (x_ and up to 38 of a-z, 0-9 "
			 "and _)", name);
		return -1;
	}
	has_text = jv_get(dev, "mib_text", &v) && jv_is(v, '"');
	has_mib = jv_get(dev, "mib", &v) && !jv_is_null(v);
	if (has_mib && !has_text) {
		snprintf(why, cap, "omcid's answer names the template the profile runs on but does not carry its text");
		return -1;
	}
	sb_puts(sb, "{\"name\":");
	omng_json_str(sb, name);
	if (jv_get(dev, "label", &v) && jv_is(v, '"')) {
		sb_puts(sb, ",\"label\":");
		jv_put(sb, v);
	}
	jit_start(dev, &it);
	while (jit_next(&it, &k, &x)) {
		char key[64];
		if (!jv_str(k, key, sizeof key)) continue;
		u32 kn = (u32)strlen(key);
		if (str_eq(key, "name") || str_eq(key, "label") || str_eq(key, "evidence") || !pf_device_key_ok(key, kn)) continue;
		sb_putc(sb, ',');
		omng_json_key(sb, key);
		copy_value(sb, x, 0, NULL);
	}
	sb_puts(sb, ",\"evidence\":\"provisional\"}");
	return 0;
}

/* the OLT's identity from omcid.json `omcid.olt` (vendor_id: 4 bytes as hex, version: 14): {vendor, version} | null */
static void olt_hex_text(const char *hex, char *out, u32 cap)
{
	u8 b[32];
	u32 n = 0;
	size_t l = strlen(hex);
	for (size_t i = 0; i + 1 < l && n < sizeof b; i += 2) {
		unsigned x;
		if (sscanf(hex + i, "%2x", &x) != 1) break;
		b[n++] = (u8)x;
	}
	while (n && (b[n - 1] == 0 || b[n - 1] == ' ')) n--;
	bool pr = n > 0;
	for (u32 i = 0; i < n; i++)
		if (b[i] < 0x20 || b[i] > 0x7e) pr = false;
	if (pr) {
		snprintf(out, cap, "%.*s", (int)n, (const char *)b);
	} else {
		snprintf(out, cap, "%s", hex);
	}
}

static void write_line(strbuf *sb, const struct pf_export_in *in)
{
	char vend[64] = "", ver[64] = "", hx[80];
	bool known = false;
	struct jv v;
	sb_puts(sb, "{\"operator\":");
	put_str_or_null(sb, in->op);
	sb_puts(sb, ",\"country\":");
	put_str_or_null(sb, in->country);
	if (jv_get(in->omcid, "omcid.olt.known", &v) && jv_bool(v, &known) && known) {
		if (get_text(in->omcid, "omcid.olt.vendor_id", hx, sizeof hx)) olt_hex_text(hx, vend, sizeof vend);
		if (get_text(in->omcid, "omcid.olt.version", hx, sizeof hx)) olt_hex_text(hx, ver, sizeof ver);
	}
	sb_puts(sb, ",\"olt\":");
	if (vend[0] || ver[0]) {
		sb_puts(sb, "{\"vendor\":");
		put_str_or_null(sb, vend[0] ? vend : NULL);
		sb_puts(sb, ",\"version\":");
		put_str_or_null(sb, ver[0] ? ver : NULL);
		sb_putc(sb, '}');
	} else {
		sb_puts(sb, "null");
	}
	sb_putc(sb, '}');
}

static void put_s64_or_null(strbuf *sb, bool have, s64 x)
{
	if (have) sb_printf(sb, "%lld", (long long)x);
	else sb_puts(sb, "null");
}

/* the verdict: is the line up and since when, how often the OLT started over, which services reach the router */
static void write_verdict(strbuf *sb, const struct pf_export_in *in)
{
	struct jv v, svcs, x;
	s64 st = -1, since = -1, up = -1, resets = -1, last = -1, created = -1;
	bool o5_known = false, o5 = false;
	if (jv_get(in->omcid, "omcid.session.ploam_state", &v) && jv_s64(v, &st)) {
		o5_known = true;
		o5 = st == 5;
	}
	if (jv_get(in->omcid, "omcid.session.since_mono_ms", &v)) (void)jv_s64(v, &since);
	if (jv_get(in->stats, "omci_stats.mib.uploads", &v)) (void)jv_s64(v, &up);
	if (jv_get(in->stats, "omci_stats.mib.resets", &v)) (void)jv_s64(v, &resets);
	if (jv_get(in->stats, "omci_stats.mib.last_reset_s", &v)) (void)jv_s64(v, &last);
	if (jv_get(in->stats, "omci_stats.page.created_s", &v)) (void)jv_s64(v, &created);
	sb_puts(sb, "{\"o5\":");
	sb_puts(sb, !o5_known ? "null" : o5 ? "true" : "false");
	sb_puts(sb, ",\"held_s\":");
	put_s64_or_null(sb, o5_known && (!o5 || (since >= 0 && in->now_ms >= (u64)since)),
			o5 ? (s64)((in->now_ms - (u64)since) / 1000u) : 0);
	sb_puts(sb, ",\"mib_uploads\":");
	put_s64_or_null(sb, up >= 0, up);
	/* the MIB resets of the last 24 h: the count is since the first omcid of this boot (the stats page's created_s); exact when
	 * that is within 24 h, 0 when the newest reset is older, else unknown (null) — never a guess */
	s64 now_s = (s64)(in->now_ms / 1000u), r24 = -1;
	if (resets == 0) r24 = 0;
	else if (resets > 0 && created >= 0 && now_s - created <= 86400) r24 = resets;
	else if (resets > 0 && (last == 0 || (last > 0 && now_s - last > 86400))) r24 = 0;
	sb_puts(sb, ",\"mib_resets_24h\":");
	put_s64_or_null(sb, r24 >= 0, r24);
	sb_puts(sb, ",\"services\":[");
	struct jit it;
	bool first = true;
	if (jv_get(in->svc, "services", &svcs) && jit_start(svcs, &it))
		while (jit_next(&it, NULL, &x)) {
			char kind[24] = "unknown", del[16] = "";
			(void)get_text(x, "purpose", kind, sizeof kind);
			(void)get_text(x, "delivered", del, sizeof del);
			sb_puts(sb, first ? "{\"kind\":" : ",{\"kind\":");
			first = false;
			omng_json_str(sb, kind);
			sb_puts(sb, ",\"delivered\":");
			sb_puts(sb, str_eq(del, "yes") ? "true" : str_eq(del, "no") ? "false" : "null");
			sb_putc(sb, '}');
		}
	sb_puts(sb, "]}");
}

int pf_export_write(const struct pf_export_in *in, strbuf *out, char *why, u32 cap)
{
	struct jv dev, bo, ch, sr, x, k, v;
	struct jit it;
	if (!jv_is(in->answer, '{') || !jv_get(in->answer, "device", &dev))
		return fail(why, cap, "omcid's answer holds no profile") ? 0 : -1;
	if (!jv_get(in->answer, "based_on", &bo)) bo.n = 0;
	sb_puts(out, "{\"format\":3,\"kind\":\"export\",\"made_with\":");
	put_str_or_null(out, in->made_with);
	sb_puts(out, ",\"device\":");
	if (write_device(out, dev, bo, why, cap)) return -1;
	/* based_on: the base's name, key and label */
	sb_puts(out, ",\"based_on\":{");
	static const char *const BO[] = { "name", "key", "label" };
	for (u32 i = 0; i < 3; i++) {
		char t[96];
		if (i) sb_putc(out, ',');
		omng_json_key(out, BO[i]);
		put_str_or_null(out, bo.n && get_text(bo, BO[i], t, sizeof t) ? t : NULL);
	}
	sb_puts(out, "},\"changes\":[");
	bool first = true;
	if (jv_get(in->answer, "changes", &ch) && jit_start(ch, &it))
		while (jit_next(&it, NULL, &x)) {
			struct jit i2;
			bool f2 = true;
			if (!jv_is(x, '{')) continue;
			sb_puts(out, first ? "{" : ",{");
			first = false;
			jit_start(x, &i2);
			while (jit_next(&i2, &k, &v)) {
				if (!(key_eq(k, "field") || key_eq(k, "from") || key_eq(k, "to") || key_eq(k, "row"))) continue;
				if (!(jv_is(v, '"') || jv_is_null(v) || jv_is(v, '0'))) continue;
				if (!f2) sb_putc(out, ',');
				f2 = false;
				jv_put(out, k);
				sb_putc(out, ':');
				jv_put(out, v);
			}
			sb_putc(out, '}');
		}
	sb_puts(out, "],\"stack_rows\":[");
	first = true;
	if (jv_get(in->answer, "stack_rows", &sr) && jit_start(sr, &it))
		while (jit_next(&it, NULL, &x)) {
			char row[64];
			if (!jv_str(x, row, sizeof row)) return fail(why, cap, "omcid's answer holds a stack row that is not a text") ? 0 : -1;
			if (!stack_row_ok(row, why, cap)) return -1;
			if (!first) sb_putc(out, ',');
			first = false;
			omng_json_str(out, row);
		}
	sb_puts(out, "],\"line\":");
	write_line(out, in);
	sb_puts(out, ",\"verdict\":");
	write_verdict(out, in);
	sb_puts(out, "}\n");
	if (!sb_ok(out)) return fail(why, cap, "the export does not fit the largest file a profile may be") ? 0 : -1;
	return 0;
}

/* ------------------------------------------------------------------------------------------------------------ the import */
/* a JSON string as RFC 8259 means it: every \\uXXXX the code point's UTF-8 (a surrogate pair one code point). The template is a
 * text file, and lib/json's jv_str reads \\u0080-\\u00ff as single bytes (its readers' Latin-1 rule): a template's "§" would come
 * back as one byte. false = not a string, a broken escape, a zero byte, or more than cap - 1 bytes */
static bool utf8_text(struct jv v, char *out, u32 cap)
{
	u32 o = 0;
	if (!jv_is(v, '"') || v.n < 2) return false;
	for (u32 i = 1; i + 1 < v.n; i++) {
		u32 c = (u8)v.p[i], cp;
		if (c != '\\') {
			if (o + 2 > cap) return false;
			out[o++] = (char)c;
			continue;
		}
		if (i + 2 >= v.n) return false;
		char e = v.p[++i];
		switch (e) {
		case 'n': cp = '\n'; break;
		case 't': cp = '\t'; break;
		case 'r': cp = '\r'; break;
		case 'b': cp = '\b'; break;
		case 'f': cp = '\f'; break;
		case 'u': {
			unsigned x, y;
			if (i + 4 >= v.n || sscanf(v.p + i + 1, "%4x", &x) != 1) return false;
			i += 4;
			cp = x;
			if (x >= 0xd800 && x < 0xdc00) {           /* a surrogate pair */
				if (i + 6 >= v.n || v.p[i + 1] != '\\' || v.p[i + 2] != 'u' || sscanf(v.p + i + 3, "%4x", &y) != 1 ||
				    y < 0xdc00 || y > 0xdfff)
					return false;
				i += 6;
				cp = 0x10000u + ((x - 0xd800u) << 10) + (y - 0xdc00u);
			}
			break;
		}
		default: cp = (u8)e; break;
		}
		if (!cp) return false;
		u8 b[4];
		u32 nb = cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
		if (nb == 1) b[0] = (u8)cp;
		else if (nb == 2) { b[0] = (u8)(0xc0 | cp >> 6); b[1] = (u8)(0x80 | (cp & 63)); }
		else if (nb == 3) { b[0] = (u8)(0xe0 | cp >> 12); b[1] = (u8)(0x80 | (cp >> 6 & 63)); b[2] = (u8)(0x80 | (cp & 63)); }
		else { b[0] = (u8)(0xf0 | cp >> 18); b[1] = (u8)(0x80 | (cp >> 12 & 63)); b[2] = (u8)(0x80 | (cp >> 6 & 63));
		       b[3] = (u8)(0x80 | (cp & 63)); }
		if (o + nb + 1 > cap) return false;
		memcpy(out + o, b, nb);
		o += nb;
	}
	out[o] = 0;
	return true;
}

static const char *const TOP_KEYS[] = { "format", "kind", "made_with", "device", "based_on", "changes", "stack_rows", "line",
					"verdict", NULL };

static bool planned_ok(const char *uci, const char *val, char *why, u32 cap);

/* doc's stack_rows (absent or null = none) into imp->stack_rows: a list of at most 16 stack fact rows (gpon.onu.persona_fact's
 * bound), each a text the row grammar takes. false and why (whose: "the export", "the installed profile's record") */
static bool stack_rows_read(struct jv doc, const char *whose, struct pf_imp *imp, char *why, u32 cap)
{
	struct jit it;
	struct jv x;
	if (!jv_get(doc, "stack_rows", &imp->stack_rows) || jv_is_null(imp->stack_rows)) {
		imp->stack_rows.n = 0;
		return true;
	}
	if (!jv_is(imp->stack_rows, '[')) {
		snprintf(why, cap, "%s's stack rows are not a list", whose);
		return false;
	}
	if (jv_count(imp->stack_rows) > 16u) {
		snprintf(why, cap, "%s carries more than 16 stack rows", whose);
		return false;
	}
	jit_start(imp->stack_rows, &it);
	while (jit_next(&it, NULL, &x)) {
		char row[64];
		if (!jv_str(x, row, sizeof row)) {
			snprintf(why, cap, "%s carries a stack row that is not a text", whose);
			return false;
		}
		if (!stack_row_ok(row, why, cap)) return false;
	}
	return true;
}

int pf_import_read(const char *text, u32 n, struct pf_imp *imp, strbuf *dev, strbuf *ini, char *why, u32 cap)
{
	struct jv doc, v, k, x;
	struct jit it;
	s64 fmt = 0;
	char kind[16] = "";
	memset(imp, 0, sizeof *imp);
	if (n > PF_FILE_MAX) {
		snprintf(why, cap, "the file is larger than a profile may be (%u KiB)", PF_FILE_MAX / 1024u);
		return -1;
	}
	if (!jv_strict(text, n, 32, true, &doc) || !jv_is(doc, '{'))
		return fail(why, cap, "the file is not a profile export (it is not one JSON object)") ? 0 : -1;
	jit_start(doc, &it);
	while (jit_next(&it, &k, &x)) {
		bool known = false;
		for (u32 i = 0; TOP_KEYS[i] && !known; i++) known = key_eq(k, TOP_KEYS[i]);
		if (!known) {
			char key[64] = "?";
			(void)jv_str(k, key, sizeof key);
			snprintf(why, cap, "the export has a member this firmware does not know: %s", key);
			return -1;
		}
	}
	if (!jv_get(doc, "format", &v) || !jv_s64(v, &fmt) || fmt != 3 || !get_text(doc, "kind", kind, sizeof kind) ||
	    !str_eq(kind, "export"))
		return fail(why, cap, "the file is not a profile export of this format (format 3, kind export)") ? 0 : -1;
	if (!jv_get(doc, "device", &imp->device) || !jv_is(imp->device, '{'))
		return fail(why, cap, "the export holds no device") ? 0 : -1;
	(void)jv_get(doc, "based_on", &imp->based_on);
	/* the owner's change of the OMCC version: the one change the device entry folds only as PRESENTED (omcid runs an owner's
	 * gpon.onu.omcc_version, never a device's omcc) — kept to set the owner option again (W1203 T1: else the module runs 160) */
	imp->omcc_runs[0] = 0;
	{
		struct jv chs, ch;
		if (jv_get(doc, "changes", &chs) && jv_is(chs, '[') && jit_start(chs, &it))
			while (jit_next(&it, NULL, &ch)) {
				char fld[32], to[16];
				if (!jv_is(ch, '{') || !get_text(ch, "field", fld, sizeof fld) || !str_eq(fld, "omcc"))
					continue;
				if (!get_text(ch, "to", to, sizeof to))
					return fail(why, cap, "the export's OMCC version change names no version") ? 0 : -1;
				if (!planned_ok("gpon.onu.omcc_version", to, why, cap))
					return -1;
				snprintf(imp->omcc_runs, sizeof imp->omcc_runs, "%s", to);
			}
	}
	/* the stack rows: each a stack fact row, at most 16 (gpon.onu.persona_fact's bound) */
	if (!stack_rows_read(doc, "the export", imp, why, cap))
		return -1;
	/* the device: its members are the allow-list's (an unknown one is refused, a provenance text left out); the name forced into
	 * the local profiles' x_ space, the evidence forced provisional, the template taken out of mib_text */
	char name[PF_NAME_MAX + 8] = "";
	if (!get_text(imp->device, "name", name + 2, sizeof name - 2) || !name[2])
		return fail(why, cap, "the export's device has no name") ? 0 : -1;
	if (name[2] == 'x' && name[3] == '_') memmove(name, name + 2, strlen(name + 2) + 1);
	else memcpy(name, "x_", 2);
	if (!pf_name_ok(name)) {
		snprintf(why, cap, "the profile's name \"%s\" is not one a local profile may have (x_ and up to 38 of a-z, 0-9 and _)", name);
		return -1;
	}
	snprintf(imp->name, sizeof imp->name, "%s", name);
	jit_start(imp->device, &it);
	while (jit_next(&it, &k, &x)) {
		char key[64] = "?";
		(void)jv_str(k, key, sizeof key);
		u32 kn = (u32)strlen(key);
		if (pf_is_text_key(key, kn)) {
			imp->dropped_texts++;
			continue;
		}
		if (str_eq(key, "mib")) {
			snprintf(why, cap, "the profile names a template by its file name: an export carries the template itself (mib_text)");
			return -1;
		}
		if (!pf_device_key_ok(key, kn)) {
			snprintf(why, cap, "the profile has a field this firmware does not know: %s", key);
			return -1;
		}
	}
	sb_puts(ini, "");
	if (jv_get(imp->device, "mib_text", &v) && !jv_is_null(v)) {
		if (!jv_is(v, '"') || !utf8_text(v, ini->buf, ini->cap) || !ini->buf[0]) {
			snprintf(why, cap, "the profile's template is not a text, or is larger than a template may be (%u KiB)", PF_INI_MAX / 1024u);
			return -1;
		}
		ini->len = (u32)strlen(ini->buf);
		if (ini->len > PF_INI_MAX) {
			snprintf(why, cap, "the profile's template is larger than a template may be (%u KiB)", PF_INI_MAX / 1024u);
			return -1;
		}
		imp->has_ini = true;
	}
	sb_puts(dev, "{\"format\":3,\"device\":{\"name\":");
	omng_json_str(dev, imp->name);
	jit_start(imp->device, &it);
	while (jit_next(&it, &k, &x)) {
		char key[64] = "";
		(void)jv_str(k, key, sizeof key);
		if (pf_is_text_key(key, (u32)strlen(key)) || str_eq(key, "name") || str_eq(key, "evidence") || str_eq(key, "mib_text"))
			continue;
		sb_putc(dev, ',');
		omng_json_key(dev, key);
		copy_value(dev, x, 0, &imp->dropped_texts);
	}
	if (imp->has_ini) {
		char f[PF_NAME_MAX + 8];
		snprintf(f, sizeof f, "%s.ini", imp->name);
		sb_puts(dev, ",\"mib\":");
		omng_json_str(dev, f);
	}
	sb_puts(dev, ",\"evidence\":\"provisional\"}}\n");
	if (!sb_ok(dev) || dev->len > PF_DEVICE_MAX) {
		snprintf(why, cap, "the profile's device is larger than a local profile may be (%u KiB)", PF_DEVICE_MAX / 1024u);
		return -1;
	}
	return 0;
}

/* ------------------------------------------------------------------------------------------------------------ use (W1245) */
void pf_use_write(const struct pf_imp *imp, strbuf *out)
{
	struct jit it;
	struct jv x;
	bool first = true;
	sb_puts(out, "{\"format\":1,\"omcc_runs\":");
	put_str_or_null(out, imp->omcc_runs[0] ? imp->omcc_runs : NULL);
	sb_puts(out, ",\"stack_rows\":[");
	if (imp->stack_rows.n && jit_start(imp->stack_rows, &it))
		while (jit_next(&it, NULL, &x)) {
			char row[64];
			if (!jv_str(x, row, sizeof row)) continue;   /* (pf_import_read took only texts) */
			if (!first) sb_putc(out, ',');
			first = false;
			omng_json_str(out, row);
		}
	sb_puts(out, "]}\n");
}

int pf_local_read(const char *dev, u32 dn, const char *use, u32 un, struct pf_imp *imp, bool *recorded, char *why, u32 cap)
{
	static const char *const USE_KEYS[] = { "format", "omcc_runs", "stack_rows", NULL };
	struct jv doc, v, k, x;
	struct jit it;
	s64 fmt = 0;
	memset(imp, 0, sizeof *imp);
	*recorded = false;
	if (dn > PF_DEVICE_MAX || !jv_strict(dev, dn, 32, true, &doc) || !jv_is(doc, '{') || !jv_get(doc, "format", &v) ||
	    !jv_s64(v, &fmt) || fmt != 3 || !jv_get(doc, "device", &imp->device) || !jv_is(imp->device, '{'))
		return fail(why, cap, "the installed profile is not a device file of this format (format 3, one device)") ? 0 : -1;
	if (!get_text(imp->device, "name", imp->name, sizeof imp->name) || !pf_name_ok(imp->name))
		return fail(why, cap, "the installed profile's device has no local profile's name (x_NAME)") ? 0 : -1;
	imp->has_ini = jv_get(imp->device, "mib", &v) && !jv_is_null(v);
	if (!use)
		return 0;
	if (un > PF_USE_MAX || !jv_strict(use, un, 4, true, &doc) || !jv_is(doc, '{') || !jv_get(doc, "format", &v) ||
	    !jv_s64(v, &fmt) || fmt != 1)
		return fail(why, cap, "the installed profile's record (its .use file) is not one of this format (format 1)") ? 0 : -1;
	jit_start(doc, &it);
	while (jit_next(&it, &k, &x)) {
		bool known = false;
		for (u32 i = 0; USE_KEYS[i] && !known; i++) known = key_eq(k, USE_KEYS[i]);
		if (!known)
			return fail(why, cap, "the installed profile's record (its .use file) has a member this firmware does not know") ?
				0 : -1;
	}
	if (jv_get(doc, "omcc_runs", &v) && !jv_is_null(v)) {
		if (!jv_is(v, '"') || !jv_str(v, imp->omcc_runs, sizeof imp->omcc_runs) || !imp->omcc_runs[0])
			return fail(why, cap, "the installed profile's record names an OMCC version that is no text") ? 0 : -1;
		if (!planned_ok("gpon.onu.omcc_version", imp->omcc_runs, why, cap))
			return -1;
	}
	if (!stack_rows_read(doc, "the installed profile's record", imp, why, cap))
		return -1;
	*recorded = true;
	return 0;
}

/* ------------------------------------------------------------------------------------------------------------ keep */
bool pf_label_ok(const char *s)
{
	size_t n = s ? strlen(s) : 0;
	if (!n || n > PF_LABEL_MAX || s[0] == ' ' || s[n - 1] == ' ')
		return false;
	for (size_t i = 0; i < n; ) {
		unsigned char c = (unsigned char)s[i];
		u32 k = c < 0x80u ? 0u : (c & 0xe0u) == 0xc0u ? 1u : (c & 0xf0u) == 0xe0u ? 2u : (c & 0xf8u) == 0xf0u ? 3u : 4u;
		if (c < 0x20u || c == 0x7fu || k > 3u || (k == 1u && c < 0xc2u) || (k && i + k >= n))
			return false;   /* a control character, a byte no UTF-8 sequence starts with, a sequence cut at the end */
		for (u32 j = 1; j <= k; j++)
			if (((unsigned char)s[i + j] & 0xc0u) != 0x80u)
				return false;
		i += k + 1u;
	}
	return true;
}

bool pf_name_of_label(const char *label, char *out, u32 cap)
{
	u32 n = 0;
	bool gap = false;
	if (cap < 4u)
		return false;
	out[n++] = 'x';
	out[n++] = '_';
	for (const char *p = label; p && *p; p++) {
		char c = *p;
		if (c >= 'A' && c <= 'Z')
			c = (char)(c - 'A' + 'a');
		if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) {
			if (gap && n > 2u && n + 1u < cap && n < PF_NAME_MAX)
				out[n++] = '_';
			gap = false;
			if (n + 1u < cap && n < PF_NAME_MAX)
				out[n++] = c;
		} else {
			gap = true;   /* a run of anything else is one _ between two words (none at either end) */
		}
	}
	while (n > 2u && out[n - 1u] == '_')
		n--;
	out[n] = 0;
	return n > 2u && pf_name_ok(out);
}

int pf_export_relabel(const char *text, u32 n, const char *name, const char *label, strbuf *out, char *why, u32 cap)
{
	struct jv doc, dev, k, x;
	struct jit it, di;
	bool first = true;
	if (!pf_name_ok(name) || !pf_label_ok(label))
		return fail(why, cap, "the name or the label is not one a local profile may have") ? 0 : -1;
	if (!jv_strict(text, n, 32, true, &doc) || !jv_is(doc, '{') || !jv_get(doc, "device", &dev) || !jv_is(dev, '{'))
		return fail(why, cap, "the export holds no device") ? 0 : -1;
	sb_putc(out, '{');
	jit_start(doc, &it);
	while (jit_next(&it, &k, &x)) {
		if (!first)
			sb_putc(out, ',');
		first = false;
		jv_put(out, k);
		sb_putc(out, ':');
		if (!key_eq(k, "device")) {
			jv_put(out, x);
			continue;
		}
		/* the device: the owner's name and label first, every other member as it is */
		sb_puts(out, "{\"name\":");
		omng_json_str(out, name);
		sb_puts(out, ",\"label\":");
		omng_json_str(out, label);
		struct jv dk, dx;
		jit_start(x, &di);
		while (jit_next(&di, &dk, &dx)) {
			if (key_eq(dk, "name") || key_eq(dk, "label"))
				continue;
			sb_putc(out, ',');
			jv_put(out, dk);
			sb_putc(out, ':');
			jv_put(out, dx);
		}
		sb_putc(out, '}');
	}
	sb_puts(out, "}\n");
	if (!sb_ok(out) || out->len > PF_FILE_MAX) {
		snprintf(why, cap, "the export is larger than a profile may be (%u KiB)", PF_FILE_MAX / 1024u);
		return -1;
	}
	return 0;
}

/* ------------------------------------------------------------------------------------------------------------ the plan */
/* the bytes of a 14-byte version written as hex, as text in the identity grammar — omng_ident_render, the renderer omcid's
 * presented[].value uses too, so the plan's prediction and the document compare as text (a version the option validator then
 * refuses — a zero byte first, a quote, a blank at an end — is one the profile presents itself: pf_plan leaves the option) */
static bool hex_version(const char *hex, char *out, u32 cap)
{
	u8 b[32];
	u32 n = 0;
	size_t l = strlen(hex);
	if (l % 2 || l / 2 > sizeof b || cap < 4u * (l / 2) + 1u) return false;
	for (size_t i = 0; i < l; i += 2) {
		unsigned x;
		if (sscanf(hex + i, "%2x", &x) != 1) return false;
		b[n++] = (u8)x;
	}
	return omng_ident_render(b, n, out) > 0;
}

bool pf_label_value(const struct pf_imp *imp, const char *id, char *out, u32 cap)
{
	char hx[64];
	if (str_eq(id, "vendor_id")) return get_text(imp->device, "label_values.vendor_id", out, cap) && out[0];
	if (str_eq(id, "equipment_id")) return get_text(imp->device, "label_values.equipment_id", out, cap) && out[0];
	if (str_eq(id, "ont_version")) return get_text(imp->device, "label_values.ont_version", out, cap) && out[0];
	if (str_eq(id, "sw_version_0") || str_eq(id, "sw_version_1")) {
		bool one = id[11] == '1';
		/* sw_images[i].version (14 bytes as hex: the image the device presents), else label_values.sw_version[2] */
		struct jv imgs, x;
		struct jit it;
		if (jv_get(imp->device, "sw_images", &imgs) && jit_start(imgs, &it))
			while (jit_next(&it, NULL, &x)) {
				s64 i = -1;
				struct jv v;
				if (jv_get(x, "image", &v) && jv_s64(v, &i) && i == (one ? 1 : 0) && get_text(x, "version", hx, sizeof hx))
					return hex_version(hx, out, cap);
			}
		return get_text(imp->device, one ? "label_values.sw_version2" : "label_values.sw_version", out, cap) && out[0];
	}
	return false;
}

/* the profile's own value of a model field, as presented[].value writes it */
static bool model_value(const struct pf_imp *imp, const char *id, char *out, u32 cap)
{
	if (str_eq(id, "omcc")) return get_text(imp->device, "omcc", out, cap);
	if (str_eq(id, "tm_option")) return get_text(imp->device, "tm_option", out, cap);
	if (str_eq(id, "ident_pad")) return get_text(imp->device, "ident_pad", out, cap) || (snprintf(out, cap, "nul"), true);
	if (str_eq(id, "card_identity")) return get_text(imp->device, "cp_hw_ver_sync", out, cap) || (snprintf(out, cap, "0"), true);
	if (str_eq(id, "iop_mask")) return get_text(imp->device, "iop_mask", out, cap) || (snprintf(out, cap, "0"), true);
	return false;
}

/* the presented value now (omcid.json persona.presented[id].value); false = null or unknown */
static bool now_value(struct jv persona, const char *id, char *out, u32 cap)
{
	struct jv rows, x;
	struct jit it;
	char rid[32];
	if (!jv_get(persona, "presented", &rows) || !jit_start(rows, &it)) return false;
	while (jit_next(&it, NULL, &x))
		if (get_text(x, "id", rid, sizeof rid) && str_eq(rid, id)) return get_text(x, "value", out, cap);
	return false;
}

struct plan {
	strbuf *chg, *json;
	bool first;
	u32 n;
};

static void change(struct plan *p, const char *fmt, const char *uci, const char *val)
{
	char line[256];
	snprintf(line, sizeof line, fmt, uci, val ? val : "");
	if (p->chg) {
		sb_puts(p->chg, line);
		sb_putc(p->chg, '\n');
	}
	if (!p->first) sb_putc(p->json, ',');
	p->first = false;
	omng_json_str(p->json, line);
	p->n++;
}

/* a planned value through THE option validator: true = it takes it */
static bool planned_ok(const char *uci, const char *val, char *why, u32 cap)
{
	char w[200] = "";
	if (gk_check(uci, val, NULL, NULL, w, sizeof w) == 0) return true;
	snprintf(why, cap, "the profile's value for %s is not one the option takes: %s", uci, w);
	return false;
}

/* the items of a list option as stored (joined by one space) */
static u32 items_of(const char *s, char it[][64], u32 max)
{
	u32 n = 0;
	while (s && *s && n < max) {
		while (*s == ' ') s++;
		if (!*s) break;
		u32 l = 0;
		while (s[l] && s[l] != ' ') l++;
		snprintf(it[n++], 64, "%.*s", (int)(l < 63 ? l : 63), s);
		s += l;
	}
	return n;
}

static void diff_row(strbuf *sb, bool *first, const char *field, const char *now, const char *then)
{
	if (str_eq(now, then)) return;
	sb_puts(sb, *first ? "{\"field\":" : ",{\"field\":");
	*first = false;
	omng_json_str(sb, field);
	sb_puts(sb, ",\"now\":");
	put_str_or_null(sb, now);
	sb_puts(sb, ",\"then\":");
	put_str_or_null(sb, then);
	sb_putc(sb, '}');
}

static void warn(strbuf *w, bool *first, const char *text)
{
	if (!*first) sb_putc(w, ',');
	*first = false;
	omng_json_str(w, text);
}

int pf_plan(const struct pf_plan_in *in, strbuf *out, strbuf *chg, char *why, u32 cap)
{
	const struct pf_imp *imp = in->imp;
	static char wbuf[4096], cbuf[8192];
	strbuf w, cj;
	bool wfirst = true;
	struct plan p = { chg, &cj, true, 0 };
	char pv[96], label[96] = "";
	/* the label options' values after the trial (for the diff's prediction) */
	static const char *const LABEL_IDS[] = { "vendor_id", "equipment_id", "ont_version", "sw_version_0", "sw_version_1" };
	char after[5][96];
	bool after_set[5] = { false };
	sb_init(&w, wbuf, sizeof wbuf);
	sb_init(&cj, cbuf, sizeof cbuf);
	/* 1. the base */
	change(&p, "uci:%s=%s", "gpon.onu.persona", imp->name);
	/* 2. every option of a model, family or change row the owner set: unset (the persona list options too) */
	for (size_t r = 0; r < PROFILE_FIELDS_N; r++) {
		const struct profile_field *f = &PROFILE_FIELDS[r];
		if (!f->uci || str_eq(f->uci, "gpon.onu.persona") || str_eq(f->uci, "gpon.onu.persona_fact")) continue;
		if (!(str_eq(f->pclass, "model") || str_eq(f->pclass, "family") || str_eq(f->pclass, "change"))) continue;
		const char *v = in->opt(in->u, f->uci);
		if (imp->omcc_runs[0] && str_eq(f->uci, "gpon.onu.omcc_version")) {
			/* 2b. the owner's OMCC version the export carries as a change: set again (the module runs it) */
			if (!v || !str_eq(v, imp->omcc_runs)) change(&p, "uci:%s=%s", f->uci, imp->omcc_runs);
			continue;
		}
		if (v && v[0]) change(&p, "uci:%s=%s", f->uci, NULL);
	}
	/* 3. the stack rows -> gpon.onu.persona_fact (the list as stored: unset, then each row, when it differs) */
	{
		char have[16][64], want[16][64];
		u32 nh = items_of(in->opt(in->u, "gpon.onu.persona_fact"), have, 16), nw = 0;
		struct jit it;
		struct jv x;
		if (imp->stack_rows.n && jit_start(imp->stack_rows, &it))
			while (nw < 16 && jit_next(&it, NULL, &x)) (void)jv_str(x, want[nw++], 64);
		bool same = nh == nw;
		for (u32 i = 0; same && i < nw; i++) same = str_eq(have[i], want[i]);
		if (!same) {
			if (nh) change(&p, "uci:%s=%s", "gpon.onu.persona_fact", NULL);
			for (u32 i = 0; i < nw; i++) {
				if (!planned_ok("gpon.onu.persona_fact", want[i], why, cap)) return -1;
				change(&p, "uci:%s+=%s", "gpon.onu.persona_fact", want[i]);
			}
		}
	}
	/* 4. the label options: the profile's where the option is empty, or always with --labels; none with keep_labels.
	 * W1235: a ME 7 picture whose image 1 no option text can hold (the GR141DG's: 14 zero bytes, DATA of its upload) while
	 * image 0 can — typing image 0 would lay it over image 1 too (R3: image 1 presents omcid_version unless omcid_version2 is
	 * set), so image 0 is left to the picture as well */
	bool sw_r3_clash = false;
	{
		struct jv imgs;
		char v1[96], w1[200];
		const struct profile_field *f1 = profile_field_find("sw_version_1");
		if (f1 && jv_get(imp->device, "sw_images", &imgs) && pf_label_value(imp, "sw_version_0", pv, sizeof pv))
			sw_r3_clash = !pf_label_value(imp, "sw_version_1", v1, sizeof v1) || !planned_ok(f1->uci, v1, w1, sizeof w1);
	}
	for (u32 i = 0; i < 5; i++) {
		const struct profile_field *f = profile_field_find(LABEL_IDS[i]);
		const char *v = f ? in->opt(in->u, f->uci) : NULL;
		bool have = pf_label_value(imp, LABEL_IDS[i], pv, sizeof pv);
		bool set = v && v[0];
		if (set) {
			snprintf(after[i], sizeof after[i], "%s", v);
			after_set[i] = true;
		}
		if (!f || in->keep_labels) continue;
		/* a software version the device presents as BYTES no option text can hold (the FGW6's image 0 begins with a zero
		 * byte, DATA of its upload): the device presents it itself while the option is empty — so the option is left empty
		 * (with --labels: emptied), never refused, and the plan says so */
		bool clash = i == 3 && sw_r3_clash;
		if (have && i >= 3 && (clash || !planned_ok(f->uci, pv, why, cap))) {
			char t[300];
			why[0] = 0;
			if (clash)
				snprintf(t, sizeof t, "the profile's %s is not typed: its other image is bytes no option text can hold, "
					 "and a typed version would replace both; %s is %s, and the profile presents its own",
					 f->id, f->uci, set && in->labels ? "emptied" : set ? "kept as the owner set it" : "left empty");
			else
				snprintf(t, sizeof t, "the profile's %s is bytes no option text can hold: %s is %s, and the profile "
					 "presents its own", f->id, f->uci,
					 set && in->labels ? "emptied" : set ? "kept as the owner set it" : "left empty");
			warn(&w, &wfirst, t);
			if (set && in->labels) {
				change(&p, "uci:%s=%s", f->uci, NULL);
				after_set[i] = false;
			}
			continue;
		}
		if (have && (in->labels || !set)) {
			if (!set || !str_eq(v, pv)) {
				if (!planned_ok(f->uci, pv, why, cap)) return -1;
				change(&p, "uci:%s=%s", f->uci, pv);
			}
			snprintf(after[i], sizeof after[i], "%s", pv);
			after_set[i] = true;
		} else if (!have && in->labels && set) {
			change(&p, "uci:%s=%s", f->uci, NULL);
			after_set[i] = false;
		} else if (have && set && !str_eq(v, pv)) {
			char t[200];
			snprintf(t, sizeof t, "%s stays as the owner set it, not the profile's: add --labels to take the profile's", f->uci);
			warn(&w, &wfirst, t);
		}
	}
	if (!sb_ok(&cj)) return fail(why, cap, "the plan does not fit") ? 0 : -1;
	/* the diff: what the OLT will be shown (W1189 §1.4 R3: the owner's option, else the base's, else the module's) */
	static char dbuf[8192];
	strbuf d;
	bool dfirst = true;
	char nowv[128];
	sb_init(&d, dbuf, sizeof dbuf);
	{
		char nb[64] = "";
		bool have_now = get_text(in->persona, "name", nb, sizeof nb);
		diff_row(&d, &dfirst, "base", have_now ? nb : NULL, imp->name);
		char st[64] = "", tst[64] = "";
		bool hs = get_text(in->persona, "stack.name", st, sizeof st), ht = get_text(imp->device, "stack", tst, sizeof tst);
		diff_row(&d, &dfirst, "stack", hs ? st : NULL, ht ? tst : NULL);
	}
	for (size_t r = 0; r < PROFILE_FIELDS_N; r++) {
		const struct profile_field *f = &PROFILE_FIELDS[r];
		char then[128];
		bool have_then;
		if (!str_eq(f->kind, "value")) continue;
		int li = -1;
		for (u32 i = 0; i < 5; i++)
			if (str_eq(f->id, LABEL_IDS[i])) li = (int)i;
		if (li >= 0) {
			if (after_set[li]) {
				snprintf(then, sizeof then, "%s", after[li]);
				have_then = true;
			} else if (li == 4 && after_set[3]) {
				/* R3: image 1 presents gpon.onu.omcid_version unless omcid_version2 is set */
				snprintf(then, sizeof then, "%s", after[3]);
				have_then = true;
			} else {
				have_then = pf_label_value(imp, f->id, then, sizeof then);
			}
		} else {
			have_then = model_value(imp, f->id, then, sizeof then);
		}
		bool have_now = in->persona.n && now_value(in->persona, f->id, nowv, sizeof nowv);
		diff_row(&d, &dfirst, f->id, have_now ? nowv : NULL, have_then ? then : NULL);
	}
	{
		char a[32] = "", b[32] = "", t[PF_NAME_MAX + 8];
		bool ha = get_text(in->persona, "shape.template", a, sizeof a);
		if (imp->has_ini) snprintf(t, sizeof t, "%s.ini", imp->name);
		else if (!get_text(imp->device, "module_mib", t, sizeof t)) snprintf(t, sizeof t, "automatic");
		diff_row(&d, &dfirst, "shape.template", ha ? a : NULL, t);
		ha = get_text(in->persona, "accept", a, sizeof a);
		if (!get_text(imp->device, "accept", b, sizeof b)) snprintf(b, sizeof b, "default");
		diff_row(&d, &dfirst, "accept", ha ? a : NULL, b);
		ha = get_text(in->persona, "dying_gasp", a, sizeof a);
		if (!get_text(imp->device, "dying_gasp", b, sizeof b)) snprintf(b, sizeof b, "true");
		diff_row(&d, &dfirst, "dying_gasp", ha ? a : NULL, b);
	}
	if (!in->persona.n)
		warn(&w, &wfirst, "what the module presents now could not be read (omcid's status document): every value of the profile is listed");
	if (imp->dropped_texts)
		warn(&w, &wfirst, "the profile's notes (about, note, src) are not installed: nothing on the unit reads them");
	warn(&w, &wfirst, "then is the profile's rule for each value (the owner's option, else the profile's, else the module's): omcid "
	     "applies it at the trial");
	{
		struct jv ra;
		if (jv_get(imp->device, "router_advice", &ra) && jv_count(ra))
			warn(&w, &wfirst, "the profile names what the router must do (router_advice): the module does not change the router");
	}
	(void)get_text(imp->device, "label", label, sizeof label);
	/* the reply */
	sb_puts(out, "{\"ok\":true,\"name\":");
	omng_json_str(out, imp->name);
	sb_puts(out, ",\"label\":");
	put_str_or_null(out, label[0] ? label : NULL);
	sb_puts(out, ",\"based_on\":");
	if (imp->based_on.n && jv_is(imp->based_on, '{')) copy_value(out, imp->based_on, 0, NULL);
	else sb_puts(out, "null");
	sb_puts(out, ",\"grade\":\"provisional\",\"diff\":[");
	sb_puts(out, sb_str(&d));
	sb_puts(out, "],\"changes\":[");
	sb_puts(out, sb_str(&cj));
	sb_puts(out, "],\"router_advice\":");
	{
		struct jv ra;
		if (jv_get(imp->device, "router_advice", &ra) && jv_is(ra, '[')) copy_value(out, ra, 0, NULL);
		else sb_puts(out, "[]");
	}
	sb_puts(out, ",\"warnings\":[");
	sb_puts(out, sb_str(&w));
	sb_puts(out, "]}\n");
	if (!sb_ok(out) || !sb_ok(&d) || !sb_ok(&w)) return fail(why, cap, "the plan does not fit") ? 0 : -1;
	return 0;
}
