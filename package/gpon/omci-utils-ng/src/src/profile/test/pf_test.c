/* SPDX-License-Identifier: GPL-2.0-only */
/* pf_test.c — unit tests of `omng profile`'s PURE part (pf_scan.c, pf_doc.c; pf.h). Host x86_64 + ASan/UBSan and MIPS under qemu.
 * Every check name starts with "pf:"; the mutation runner (test/pf_mutate.py) keys on them.
 *
 * The values are SYNTHETIC canaries (ZQ…, 192.0.2.x, 02:… MACs are stated where a real unit's form matters: the e8:68:19 OUI is
 * the module maker's, the serial digits invented). --library FILE (build/personas.json) and --persona-dir DIR (the templates):
 * the SHIPPED library and templates must pass the shapes with no needle — the control that keeps the shapes from refusing what
 * every unit ships. */
#include "pf.h"
#include "profile_fields.h"
#include "omng_prof_rows.h"
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(__mips__)
#define SAY(fmt, ...) dprintf(2, fmt, ##__VA_ARGS__)
#else
#define SAY(fmt, ...) fprintf(stderr, fmt, ##__VA_ARGS__)
#endif

static int fails, checks;
static void expect(int cond, const char *name)
{
	checks++;
	if (!cond) {
		fails++;
		SAY("FAIL %s\n", name);
	}
}

/* ------------------------------------------------------------------------------------------------------------ the scan */
static struct pf_needles g_s;

/* this synthetic unit's values: the GPON serial, the PLOAM password (env notation), the LOID pair, a MAC, an address */
#define SERIAL "ZQTC6A97629B"
#define PW_ENV "0x5a 0x51 0x50 0x57 0x44 0x43 0x41 0x4e 0x41 0x52"   /* ZQPWDCANAR */
#define LOID "ZQLOIDCANARY77"
#define MAC "e8:68:19:67:5f:0b"
static void unit_needles(void)
{
	pf_needles_init(&g_s);
	pf_needle_add(&g_s, "the GPON serial", PF_V_SERIAL, SERIAL);
	pf_needle_add(&g_s, "the PLOAM password", PF_V_SECRET, PW_ENV);
	pf_needle_add(&g_s, "the PLOAM password", PF_V_SECRET, "Secret99Pw");
	pf_needle_add(&g_s, "the LOID", PF_V_TEXT, LOID);
	pf_needle_add(&g_s, "the LOID password", PF_V_TEXT, "ab12");
	pf_needle_add(&g_s, "the PLOAM password", PF_V_SECRET, "0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x30");
	pf_needle_add(&g_s, "the MAC address", PF_V_MAC, MAC);
	pf_needle_add(&g_s, "an address of this unit", PF_V_ADDR, "192.0.2.77");
}

/* a JSON document with one string in one field: does the scan refuse, naming that field? needle_hit: by a value of this unit
 * (not by a shape — a serial-shaped canary is caught by both, and a check of one notation must not pass on the other) */
static int hit_by(const char *json, const char *field, bool needle_hit)
{
	struct pf_hit h;
	bool clean = pf_scan_json(&g_s, json, (u32)strlen(json), &h);
	if (clean) return 0;
	if (field && strncmp(h.field, field, strlen(field))) {
		SAY("  (field %s, want %s: %s)\n", h.field, field, h.what);
		return 0;
	}
	if (needle_hit && !strstr(h.what, "this unit's own value")) {
		SAY("  (field %s: %s, want a value of this unit)\n", h.field, h.what);
		return 0;
	}
	return 1;
}

static int hit_in(const char *json, const char *field)
{
	return hit_by(json, field, false);
}

static int needle_in(const char *json, const char *field)
{
	return hit_by(json, field, true);
}

static void doc1(char *out, size_t cap, const char *path_obj_open, const char *value, const char *close)
{
	snprintf(out, cap, "{\"format\":3,\"device\":{\"name\":\"x_t\",%s\"%s\"%s}}", path_obj_open, value, close);
}

static void base64(const unsigned char *b, size_t n, char *out)
{
	static const char T[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	size_t o = 0;
	for (size_t i = 0; i < n; i += 3) {
		unsigned v = (unsigned)b[i] << 16 | (i + 1 < n ? (unsigned)b[i + 1] << 8 : 0) | (i + 2 < n ? b[i + 2] : 0);
		out[o++] = T[v >> 18 & 63];
		out[o++] = T[v >> 12 & 63];
		out[o++] = i + 1 < n ? T[v >> 6 & 63] : '=';
		out[o++] = i + 2 < n ? T[v & 63] : '=';
	}
	out[o] = 0;
}

static void t_scan(void)
{
	char d[2048], v[512];
	unit_needles();
	/* the skips: said, never searched */
	bool short_said = false, def_said = false;
	for (u32 i = 0; i < g_s.nsk; i++) {
		if (str_eq(g_s.sk[i].name, "the LOID password") && strstr(g_s.sk[i].why, "shorter")) short_said = true;
		if (str_eq(g_s.sk[i].name, "the PLOAM password") && strstr(g_s.sk[i].why, "default")) def_said = true;
	}
	expect(short_said, "pf:skip-short: a value under 6 characters is reported, not searched");
	expect(def_said, "pf:skip-default: the vendor default PLOAM password is reported, not searched");
	doc1(d, sizeof d, "\"label\":\"zz ", "ab12 here", "");
	expect(!hit_in(d, NULL), "pf:skip-short-not-searched: the short value does not refuse");
	doc1(d, sizeof d, "\"label\":", "x 0000000000 x", "");
	expect(!hit_in(d, NULL), "pf:skip-default-not-searched: ten '0' do not refuse");

	/* T5's privacy cases: each refuses and names the field */
	doc1(d, sizeof d, "\"label_values\":{\"equipment_id\":", SERIAL, "}");
	expect(needle_in(d, "device.label_values.equipment_id"), "pf:serial-in-equipment-id (TASKS_CLOSED #708)");
	doc1(d, sizeof d, "\"label_values\":{\"equipment_id\":", "zqtc6a97629b", "}");
	expect(needle_in(d, "device.label_values.equipment_id"), "pf:serial-any-case");
	doc1(d, sizeof d, "\"label\":", "box 6A97629B", "");
	expect(needle_in(d, "device.label"), "pf:serial-tail: the 8-hex tail alone");
	doc1(d, sizeof d, "\"mib_text\":", "256 0 ZQTC 1\\n257 0 x\\n6 0x0101 47 1 \\\"\\\\x5a\\\\x51\\\\x54\\\\x43\\\\x6a\\\\x97\\\\x62\\\\x9b\\\"\\n", "");
	expect(needle_in(d, "device.mib_text line 3"), "pf:serial-bytes-in-template-row: the 8 wire bytes as \\x escapes, line named");
	doc1(d, sizeof d, "\"classes\":[{\"class\":256,\"default\":", "0x5a 0x51 0x54 0x43 0x6a 0x97 0x62 0x9b", "}]");
	expect(needle_in(d, "device.classes[0].default"), "pf:serial-bytes-hex");
	for (int k = 0; k < 3; k++) {
		unsigned char raw[32];
		size_t n = 0;
		for (int j = 0; j < k; j++) raw[n++] = (unsigned char)('A' + j);
		memcpy(raw + n, SERIAL, 12);
		n += 12;
		raw[n++] = 'z';
		base64(raw, n, v);
		doc1(d, sizeof d, "\"test_readings\":[{\"type\":1,\"hex\":", v, "}]");
		char nm[96];
		snprintf(nm, sizeof nm, "pf:serial-base64-align-%d", k);
		expect(needle_in(d, "device.test_readings[0].hex"), nm);
	}
	/* the PLOAM password: as the text it decodes to, as hex of its ASCII, in a template line */
	doc1(d, sizeof d, "\"label\":", "x ZQPWDCANAR", "");
	expect(needle_in(d, "device.label"), "pf:ploam-text-of-env-notation");
	doc1(d, sizeof d, "\"mib_text\":", "a\\nb\\n65530 0 5a5150574443414e4152\\n", "");
	expect(needle_in(d, "device.mib_text line 3"), "pf:ploam-hex-of-ascii-in-template-line");
	doc1(d, sizeof d, "\"label\":", "secret99pw", "");
	expect(needle_in(d, "device.label"), "pf:ploam-typed-text-any-case");
	/* the LOID in the label, the LOID as base64 in a get value */
	doc1(d, sizeof d, "\"label\":", "My " LOID " box", "");
	expect(needle_in(d, "device.label"), "pf:loid-in-label");
	base64((const unsigned char *)LOID, strlen(LOID), v);
	doc1(d, sizeof d, "\"classes\":[{\"class\":65530,\"get\":", v, "}]");
	expect(needle_in(d, "device.classes[0].get"), "pf:loid-base64-in-get-value");
	/* the MAC in every notation, and its EUI-64 */
	static const char *const MACS[] = { "E8-68-19-67-5F-0B", "e868.1967.5f0b", "e8:68:19:67:5f:0b", "\\\\xe8\\\\x68\\\\x19\\\\x67\\\\x5f\\\\x0b",
					    "fe80::ea68:19ff:fe67:5f0b", "0xE8 0x68 0x19 0x67 0x5F 0x0B" };
	for (u32 i = 0; i < ARRAY_LEN(MACS); i++) {
		char nm[96];
		doc1(d, sizeof d, "\"classes\":[{\"class\":134,\"default\":", MACS[i], "}]");
		snprintf(nm, sizeof nm, "pf:mac-notation-%u", i);
		expect(needle_in(d, "device.classes[0].default"), nm);
	}
	{
		unsigned char m[6] = { 0xe8, 0x68, 0x19, 0x67, 0x5f, 0x0b };
		base64(m, 6, v);
		doc1(d, sizeof d, "\"label\":", v, "");
		expect(needle_in(d, "device.label"), "pf:mac-base64");
	}
	doc1(d, sizeof d, "\"label\":", "at 192.0.2.77", "");
	expect(needle_in(d, "device.label"), "pf:address-text");
	/* a key holding a value; a number holding a value (the raw pass) */
	snprintf(d, sizeof d, "{\"device\":{\"" LOID "\":1}}");
	expect(hit_in(d, "device." LOID), "pf:value-in-a-key");
	/* the refusal never carries the value */
	{
		struct pf_hit h;
		doc1(d, sizeof d, "\"label_values\":{\"equipment_id\":", SERIAL, "}");
		(void)pf_scan_json(&g_s, d, (u32)strlen(d), &h);
		expect(!strstr(h.field, "ZQTC") && !strstr(h.what, "ZQTC") && !strstr(h.what, "6A97629B") &&
		       strstr(h.what, "the GPON serial"), "pf:refusal-names-never-the-value");
	}

	/* the SHAPES: another unit's values */
	pf_needles_init(&g_s);
	doc1(d, sizeof d, "\"mib_text\":", "256 0 ALCL 1\\n6 0x0101 ALCLF8E5D6C2\\n", "");
	expect(hit_in(d, "device.mib_text line 2"), "pf:shape-serial-in-template");
	doc1(d, sizeof d, "\"label\":", "4142434c11223344", "");
	expect(hit_in(d, "device.label"), "pf:shape-serial-16hex");
	doc1(d, sizeof d, "\"classes\":[{\"class\":134,\"default\":", "02:1a:2b:3c:4d:5e", "}]");
	expect(hit_in(d, "device.classes[0].default"), "pf:shape-mac-colons");
	doc1(d, sizeof d, "\"label\":", "x 021a.2b3c.4d5e y", "");
	expect(hit_in(d, "device.label"), "pf:shape-mac-dots");
	doc1(d, sizeof d, "\"label\":", "a825eb123456", "");
	expect(hit_in(d, "device.label"), "pf:shape-mac-12hex");
	doc1(d, sizeof d, "\"classes\":[{\"class\":1,\"get\":", "QUJDREVGR0hJSktMTU5PUFFSU1RVVlc0NTY3", "}]");
	expect(hit_in(d, "device.classes[0].get"), "pf:shape-base64-run");
	doc1(d, sizeof d, "\"sw_images\":[{\"image\":0,\"version\":", "414c434c4638453544364332000000", "}]");
	expect(hit_in(d, "device.sw_images[0].version"), "pf:shape-serial-in-hex-bytes");
	/* controls: what the shapes must take */
	static const char *const OK[] = { "3FE49165BDAA", "0x0000000000000000", "Huawei MA5671A (its own firmware)",
					  "src/presets/persona/fgw6", "01:00:5e:00:00:01", "3346453439313635424441410000",
					  "3NTRGW1330r020", "V8R017C00S201", "GR141IG", "the answers of the Huawei stack 0x86",
					  "deadbeefdeadbeefdeadbeef" };
	for (u32 i = 0; i < ARRAY_LEN(OK); i++) {
		char nm[96];
		doc1(d, sizeof d, "\"label\":", OK[i], "");
		snprintf(nm, sizeof nm, "pf:shape-control-%u", i);
		expect(!hit_in(d, NULL), nm);
	}
	snprintf(d, sizeof d, "{\"based_on\":{\"key\":\"4142434c11223344\"}}");
	expect(!hit_in(d, NULL), "pf:shape-digest-exempt: based_on.key (omcid's digest) is no serial");
}

/* the shipped library and templates: no shape anywhere (the control the shapes are tuned against) */
static char *slurp(const char *p, size_t *n)
{
	FILE *f = fopen(p, "rb");
	if (!f) return NULL;
	fseek(f, 0, SEEK_END);
	long l = ftell(f);
	fseek(f, 0, SEEK_SET);
	char *b = malloc((size_t)l + 1);
	if (b && fread(b, 1, (size_t)l, f) != (size_t)l) {
		free(b);
		b = NULL;
	}
	fclose(f);
	if (b) b[l] = 0;
	*n = (size_t)l;
	return b;
}

static void t_shipped(const char *lib, const char *pdir)
{
	size_t n = 0;
	struct pf_hit h;
	pf_needles_init(&g_s);
	char *t = lib ? slurp(lib, &n) : NULL;
	if (lib) {
		expect(t != NULL, "pf:shipped-library-read");
		if (t) {
			bool clean = pf_scan_json(&g_s, t, (u32)n, &h);
			if (!clean) SAY("  (shipped library: %s holds %s)\n", h.field, h.what);
			expect(clean, "pf:shipped-library-clean: no shape in build/personas.json");
		}
		free(t);
	}
	DIR *d = pdir ? opendir(pdir) : NULL;
	u32 k = 0;
	if (d) {
		struct dirent *e;
		while ((e = readdir(d))) {
			char p[600];
			if (!strstr(e->d_name, ".ini")) continue;
			snprintf(p, sizeof p, "%s/%s", pdir, e->d_name);
			t = slurp(p, &n);
			if (!t) continue;
			k++;
			bool clean = pf_scan_text(&g_s, e->d_name, t, (u32)n, &h);
			if (!clean) SAY("  (shipped template: %s holds %s)\n", h.field, h.what);
			expect(clean, "pf:shipped-template-clean");
			free(t);
		}
		closedir(d);
	}
	if (pdir) expect(k >= 2, "pf:shipped-templates-read");
}

/* ------------------------------------------------------------------------------------------------------------ the writer */
static void t_allow(void)
{
	static const char *const WANT[] = { "name", "label", "evidence", "mib_text", "label_values", "sw_images", "omcc", "tm_option",
					    "ident_pad", "cp_hw_ver_sync", "iop_mask", "module_mib", "uni_type", "veip_layout", "pon_slot",
					    "ip_hosts", "sink_classes", "router_point", "me_types", "test_readings", "ext_lengths",
					    "refusals", "accept", "quirks", "known_classes", "success_classes", "absent_classes", "classes",
					    "fixed_answers", "dying_gasp", "stack", "router_advice" };
	static const char *const NOT[] = { "mib", "oem", "match", "lines", "operators", "src", "select", "ont_version", "x" };
	for (u32 i = 0; i < ARRAY_LEN(WANT); i++) {
		char nm[96];
		snprintf(nm, sizeof nm, "pf:allow-%s", WANT[i]);
		expect(pf_device_key_ok(WANT[i], (u32)strlen(WANT[i])), nm);
	}
	for (u32 i = 0; i < ARRAY_LEN(NOT); i++) {
		char nm[96];
		snprintf(nm, sizeof nm, "pf:deny-%s", NOT[i]);
		expect(!pf_device_key_ok(NOT[i], (u32)strlen(NOT[i])), nm);
	}
	/* the allow-list IS the table's: every first component of an exported row's lib_device is allowed (clause E's direction 1) */
	u32 bad = 0;
	for (size_t r = 0; r < PROFILE_FIELDS_N; r++) {
		const struct profile_field *f = &PROFILE_FIELDS[r];
		if (!f->lib_device) continue;
		char c[64];
		const char *p = f->lib_device;
		size_t l = strcspn(p, " .[");
		snprintf(c, sizeof c, "%.*s", (int)l, p);
		if (f->exported && !str_eq(c, "mib") && !pf_device_key_ok(c, (u32)strlen(c))) bad++;
	}
	expect(!bad, "pf:allow-is-the-table");
}

static const char ANSWER[] =
	"{\"device\":{\"name\":\"fgw6\",\"label\":\"MEO FGW6\",\"oem\":\"Altice\",\"match\":[{\"vendor_id\":\"PTIN\"}],\"lines\":[{}],"
	"\"label_values\":{\"vendor_id\":\"PTIN\",\"equipment_id\":\"GR141IG\",\"ont_version\":\"3NTRGW1330r020\",\"src\":\"DATA x\"},"
	"\"stack\":\"broadcom\",\"omcc\":134,\"tm_option\":1,\"accept\":\"promiscuous\",\"mib\":\"fgw6.ini\","
	"\"mib_text\":\"256 0 PTIN 3NTRGW1330r020\\n\",\"quirks\":[\"dyn_pwr_later\"],\"classes\":[{\"class\":336,\"src\":\"x\","
	"\"absent\":[13]}],\"evidence\":\"model\",\"bogus\":1},"
	"\"based_on\":{\"name\":\"fgw6\",\"key\":\"0123456789abcdef\",\"label\":\"MEO FGW6\",\"other\":1},"
	"\"changes\":[{\"field\":\"ont_version\",\"from\":\"a\",\"to\":\"b\",\"x\":1},{\"field\":\"quirks\",\"row\":\"+unknown_class_4\"}],"
	"\"stack_rows\":[\"-stack.refusals\"]}";

static void t_writer(void)
{
	static char out[65536];
	char why[300];
	strbuf sb;
	struct jv v;
	const char *om = "{\"omcid\":{\"session\":{\"ploam_state\":5,\"since_mono_ms\":1000},\"olt\":{\"known\":true,"
			 "\"vendor_id\":\"48575443\",\"version\":\"4d413536303000000000000000000\"}}}";
	const char *st = "{\"omci_stats\":{\"page\":{\"created_s\":27},\"mib\":{\"resets\":2,\"last_reset_s\":500,\"uploads\":3}}}";
	const char *sv = "{\"services\":[{\"purpose\":\"internet\",\"delivered\":\"yes\"},{\"purpose\":\"tv\",\"delivered\":\"no\"}]}";
	struct pf_export_in in = { jv_at(ANSWER, ANSWER + strlen(ANSWER)), "MEO", "PT", jv_at(om, om + strlen(om)),
				   jv_at(st, st + strlen(st)), jv_at(sv, sv + strlen(sv)), 87000, "r681" };
	sb_init(&sb, out, sizeof out);
	int r = pf_export_write(&in, &sb, why, sizeof why);
	expect(r == 0, "pf:writer-ok");
	if (r) SAY("  (%s)\n", why);
	struct jv d = jv_at(out, out + sb.len);
	expect(jv_strict(out, sb.len, 32, true, &v), "pf:writer-one-json-text");
	char t[256];
	expect(jv_get_str(d, "device.name", t, sizeof t) && str_eq(t, "x_fgw6"), "pf:writer-name-x");
	expect(jv_get_str(d, "device.evidence", t, sizeof t) && str_eq(t, "provisional"), "pf:writer-evidence-provisional");
	expect(!jv_get(d, "device.oem", &v) && !jv_get(d, "device.match", &v) && !jv_get(d, "device.lines", &v) &&
	       !jv_get(d, "device.mib", &v) && !jv_get(d, "device.bogus", &v), "pf:writer-allow-list");
	expect(!strstr(out, "\"src\"") && !strstr(out, "DATA x"), "pf:writer-no-provenance");
	expect(jv_get(d, "device.mib_text", &v) && jv_get(d, "device.omcc", &v) && jv_get(d, "device.classes", &v),
	       "pf:writer-fields-kept");
	expect(!jv_get(d, "based_on.other", &v) && jv_get_str(d, "based_on.key", t, sizeof t) && str_eq(t, "0123456789abcdef"),
	       "pf:writer-based-on");
	expect(!jv_get(d, "changes.0.x", &v) && jv_get_str(d, "changes.1.row", t, sizeof t), "pf:writer-changes");
	expect(jv_get_str(d, "stack_rows.0", t, sizeof t) && str_eq(t, "-stack.refusals"), "pf:writer-stack-rows");
	expect(jv_get_str(d, "line.operator", t, sizeof t) && str_eq(t, "MEO") && jv_get_str(d, "line.country", t, sizeof t) &&
	       jv_get_str(d, "line.olt.vendor", t, sizeof t) && str_eq(t, "HWTC"), "pf:writer-line");
	expect(jv_get_s64(d, "verdict.held_s", -1) == 86 && jv_get_s64(d, "verdict.mib_uploads", -1) == 3 &&
	       jv_get_s64(d, "verdict.mib_resets_24h", -1) == 2, "pf:writer-verdict");
	bool b = false;
	expect(jv_get(d, "verdict.services.0.delivered", &v) && jv_bool(v, &b) && b && jv_get(d, "verdict.services.1.delivered", &v) &&
	       jv_bool(v, &b) && !b, "pf:writer-services");
	expect(jv_get(d, "verdict.o5", &v) && jv_bool(v, &b) && b, "pf:writer-o5");
	/* resets older than 24 h of a boot older than 24 h: 0; recent in an old boot: unknown (null) */
	in.now_ms = 200000ull * 1000ull;
	sb_init(&sb, out, sizeof out);
	(void)pf_export_write(&in, &sb, why, sizeof why);
	d = jv_at(out, out + sb.len);
	expect(jv_get_s64(d, "verdict.mib_resets_24h", -1) == 0, "pf:writer-resets24-old");
	st = "{\"omci_stats\":{\"page\":{\"created_s\":27},\"mib\":{\"resets\":2,\"last_reset_s\":199000,\"uploads\":3}}}";
	in.stats = jv_at(st, st + strlen(st));
	sb_init(&sb, out, sizeof out);
	(void)pf_export_write(&in, &sb, why, sizeof why);
	d = jv_at(out, out + sb.len);
	expect(jv_get(d, "verdict.mib_resets_24h", &v) && jv_is_null(v), "pf:writer-resets24-unknown");
	/* refusals: a template named and not carried; a device row as a stack row */
	const char *a2 = "{\"device\":{\"name\":\"x_a\",\"mib\":\"fgw6.ini\"},\"stack_rows\":[]}";
	in.answer = jv_at(a2, a2 + strlen(a2));
	sb_init(&sb, out, sizeof out);
	expect(pf_export_write(&in, &sb, why, sizeof why) != 0 && strstr(why, "template"), "pf:writer-refuses-mib-without-text");
	const char *a3 = "{\"device\":{\"name\":\"x_a\"},\"stack_rows\":[\"-device.refusals\"]}";
	in.answer = jv_at(a3, a3 + strlen(a3));
	sb_init(&sb, out, sizeof out);
	expect(pf_export_write(&in, &sb, why, sizeof why) != 0 && strstr(why, "device row"), "pf:writer-refuses-device-stack-row");
	expect(pf_operator_ok("MEO") && pf_operator_ok("Vodafone D&E (Fibre)") && !pf_operator_ok(" x") && !pf_operator_ok("a\"b") &&
	       !pf_operator_ok("01234567890123456789012345678901234567890") && pf_country_ok("PT") && !pf_country_ok("pt"),
	       "pf:owner-texts");
}

/* ------------------------------------------------------------------------------------------------------------ import + plan */
static int import_of(const char *text, struct pf_imp *imp, char *dev, char *ini, char *why)
{
	strbuf d, i;
	sb_init(&d, dev, 70000);
	sb_init(&i, ini, 40000);
	return pf_import_read(text, (u32)strlen(text), imp, &d, &i, why, 300);
}

struct opts { const char *k[16], *v[16]; u32 n; };
static const char *ofn(void *u, const char *key)
{
	struct opts *o = u;
	for (u32 i = 0; i < o->n; i++)
		if (str_eq(o->k[i], key)) return o->v[i];
	return NULL;
}

static bool has_change(const char *chg, const char *line)
{
	char w[300];
	snprintf(w, sizeof w, "%s\n", line);
	return strstr(chg, w) != NULL;
}

static void t_import(void)
{
	static char dev[70000], ini[40000], exp[65536], plan[65536], chg[8192];
	char why[300];
	struct pf_imp imp;
	strbuf sb, cb;
	struct jv v;
	/* the export of t_writer, imported */
	struct pf_export_in in = { jv_at(ANSWER, ANSWER + strlen(ANSWER)), NULL, NULL, { NULL, 0 }, { NULL, 0 }, { NULL, 0 }, 0, NULL };
	sb_init(&sb, exp, sizeof exp);
	expect(pf_export_write(&in, &sb, why, sizeof why) == 0, "pf:import-fixture");
	expect(import_of(exp, &imp, dev, ini, why) == 0, "pf:import-ok");
	struct jv d = jv_at(dev, dev + strlen(dev));
	char t[200];
	expect(str_eq(imp.name, "x_fgw6") && imp.has_ini && str_eq(ini, "256 0 PTIN 3NTRGW1330r020\n"), "pf:import-pair");
	expect(jv_get_s64(d, "format", 0) == 3 && jv_get_str(d, "device.mib", t, sizeof t) && str_eq(t, "x_fgw6.ini") &&
	       !jv_get(d, "device.mib_text", &v) && jv_get_str(d, "device.evidence", t, sizeof t) && str_eq(t, "provisional"),
	       "pf:import-installed-form");
	/* the plan: on a unit with owner values set */
	struct opts o = { { "gpon.onu.omcc_version", "gpon.onu.persona_quirk", "gpon.onu.vendor_id", "gpon.onu.persona_fact",
			    "gpon.onu.uvlan", "gpon.onu.nSerial" },
			  { "160", "+unknown_class_4", "HWTC", "+device.fixed_answers", "100", SERIAL }, 6 };
	struct pf_plan_in pin = { &imp, ofn, &o, { NULL, 0 }, false, false };
	sb_init(&sb, plan, sizeof plan);
	sb_init(&cb, chg, sizeof chg);
	expect(pf_plan(&pin, &sb, &cb, why, sizeof why) == 0, "pf:plan-ok");
	expect(has_change(chg, "uci:gpon.onu.persona=x_fgw6"), "pf:plan-base");
	expect(has_change(chg, "uci:gpon.onu.omcc_version=") && has_change(chg, "uci:gpon.onu.persona_quirk="),
	       "pf:plan-unsets-model-and-rows");
	expect(has_change(chg, "uci:gpon.onu.persona_fact=") && has_change(chg, "uci:gpon.onu.persona_fact+=-stack.refusals"),
	       "pf:plan-stack-rows");
	expect(!strstr(chg, "uvlan") && !strstr(chg, "nSerial"), "pf:plan-never-delivery-or-credentials");
	expect(!strstr(chg, "vendor_id=") && has_change(chg, "uci:gpon.onu.equipment_id=GR141IG") &&
	       has_change(chg, "uci:gpon.onu.ont_version=3NTRGW1330r020") && strstr(plan, "vendor_id stays as the owner set it"),
	       "pf:plan-labels-only-where-empty");
	pin.labels = true;
	sb_init(&sb, plan, sizeof plan);
	sb_init(&cb, chg, sizeof chg);
	expect(pf_plan(&pin, &sb, &cb, why, sizeof why) == 0 && has_change(chg, "uci:gpon.onu.vendor_id=PTIN"), "pf:plan-labels-all");
	/* W1242 (`keep`'s plan, choosing a kept profile): no label option changes, even with labels — the rest of the plan as it is */
	pin.keep_labels = true;
	sb_init(&sb, plan, sizeof plan);
	sb_init(&cb, chg, sizeof chg);
	expect(pf_plan(&pin, &sb, &cb, why, sizeof why) == 0 && !strstr(chg, "vendor_id") && !strstr(chg, "equipment_id") &&
	       !strstr(chg, "ont_version") && !strstr(chg, "omcid_version") && has_change(chg, "uci:gpon.onu.persona=x_fgw6") &&
	       has_change(chg, "uci:gpon.onu.persona_quirk=") && has_change(chg, "uci:gpon.onu.persona_fact+=-stack.refusals"),
	       "pf:plan-keep-labels");
	pin.keep_labels = false;
	sb_init(&sb, plan, sizeof plan);
	sb_init(&cb, chg, sizeof chg);
	(void)pf_plan(&pin, &sb, &cb, why, sizeof why);
	d = jv_at(plan, plan + sb.len);
	expect(jv_strict(plan, sb.len, 32, true, &v) && jv_get_str(d, "grade", t, sizeof t) && str_eq(t, "provisional") &&
	       jv_get(d, "router_advice", &v) && jv_get(d, "warnings", &v), "pf:plan-shape");
	/* the diff predicts from what is presented now */
	const char *per = "{\"name\":\"fgw6\",\"stack\":{\"name\":\"broadcom\"},\"presented\":[{\"id\":\"vendor_id\",\"value\":\"PTIN\"},"
			  "{\"id\":\"omcc\",\"value\":\"160\"},{\"id\":\"tm_option\",\"value\":\"1\"}],\"accept\":\"promiscuous\","
			  "\"dying_gasp\":true,\"shape\":{\"template\":\"fgw6.ini\"}}";
	pin.persona = jv_at(per, per + strlen(per));
	sb_init(&sb, plan, sizeof plan);
	(void)pf_plan(&pin, &sb, NULL, why, sizeof why);
	expect(strstr(plan, "{\"field\":\"omcc\",\"now\":\"160\",\"then\":\"134\"}") && !strstr(plan, "\"field\":\"vendor_id\"") &&
	       !strstr(plan, "\"field\":\"tm_option\"") && !strstr(plan, "\"field\":\"stack\"") &&
	       strstr(plan, "{\"field\":\"base\",\"now\":\"fgw6\",\"then\":\"x_fgw6\"}"), "pf:plan-diff");
	/* a label value the option refuses (THE validator): the plan refuses */
	const char *badlv = "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_b\",\"label_values\":{\"vendor_id\":\"TOOLONG\"}}}";
	expect(import_of(badlv, &imp, dev, ini, why) == 0, "pf:import-badlabel-reads");
	pin.imp = &imp;
	pin.persona.n = 0;
	sb_init(&sb, plan, sizeof plan);
	expect(pf_plan(&pin, &sb, NULL, why, sizeof why) != 0 && strstr(why, "vendor_id"), "pf:plan-validator-refuses");
	/* W1203 T1: the owner's OMCC version (a change of field omcc) is RUN by the module, which a device's omcc never is —
	 * the plan sets the owner option again instead of unsetting it; a version the option refuses is refused at the read */
	{
		static const char *const omx = "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_o\",\"omcc\":134},"
					       "\"changes\":[{\"field\":\"omcc\",\"from\":\"160\",\"to\":\"134\"}]}";
		expect(import_of(omx, &imp, dev, ini, why) == 0 && str_eq(imp.omcc_runs, "134"), "pf:import-omcc-change-kept");
		pin.imp = &imp;
		sb_init(&sb, plan, sizeof plan);
		sb_init(&cb, chg, sizeof chg);
		expect(pf_plan(&pin, &sb, &cb, why, sizeof why) == 0 && has_change(chg, "uci:gpon.onu.omcc_version=134") &&
		       !has_change(chg, "uci:gpon.onu.omcc_version="), "pf:plan-omcc-runs-as-owner-option");
		static const char *const omb = "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_o\"},"
					       "\"changes\":[{\"field\":\"omcc\",\"from\":\"160\",\"to\":\"77\"}]}";
		expect(import_of(omb, &imp, dev, ini, why) != 0 && strstr(why, "omcc_version"), "pf:import-omcc-change-refused");
	}
	/* W1235: a ME 7 picture whose image 1 no option text holds (the GR141DG's: 14 zero bytes) and whose image 0 is text —
	 * typing image 0 would lay it over image 1 too (R3), so --labels types neither; a text image 1 types both */
	{
		static const char *const pz = "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_p\",\"sw_images\":["
					      "{\"image\":0,\"version\":\"3348444d53573030303030303030\",\"committed\":1,\"active\":1,\"valid\":1},"
					      "{\"image\":1,\"version\":\"0000000000000000000000000000\",\"committed\":0,\"active\":0,\"valid\":1}]}}";
		static const char *const pt = "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_p\",\"sw_images\":["
					      "{\"image\":0,\"version\":\"3348444d53573030303030303030\",\"committed\":1,\"active\":1,\"valid\":1},"
					      "{\"image\":1,\"version\":\"3348444d53573030303030303031\",\"committed\":0,\"active\":0,\"valid\":1}]}}";
		pin.labels = true;
		expect(import_of(pz, &imp, dev, ini, why) == 0, "pf:import-picture-reads");
		pin.imp = &imp;
		sb_init(&sb, plan, sizeof plan);
		sb_init(&cb, chg, sizeof chg);
		expect(pf_plan(&pin, &sb, &cb, why, sizeof why) == 0 && !strstr(chg, "omcid_version=3") &&
		       !strstr(chg, "omcid_version2=") && strstr(plan, "would replace both"), "pf:plan-picture-r3-untyped");
		expect(import_of(pt, &imp, dev, ini, why) == 0, "pf:import-picture-reads");
		pin.imp = &imp;
		sb_init(&sb, plan, sizeof plan);
		sb_init(&cb, chg, sizeof chg);
		expect(pf_plan(&pin, &sb, &cb, why, sizeof why) == 0 && has_change(chg, "uci:gpon.onu.omcid_version=3HDMSW00000000") &&
		       has_change(chg, "uci:gpon.onu.omcid_version2=3HDMSW00000001"), "pf:plan-picture-both-typed");
	}
	/* the refusals of the reader */
	static const struct { const char *text, *want, *name; } R[] = {
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\"},\"extra\":1}", "member", "pf:refuse-unknown-top" },
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\",\"secret_field\":1}}", "does not know", "pf:refuse-unknown-field" },
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\"},\"stack_rows\":[\"+stack.bogus\"]}", "refused", "pf:refuse-bad-row" },
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\"},\"stack_rows\":[\"-device.refusals\"]}", "device row", "pf:refuse-device-row" },
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\",\"mib\":\"fgw6.ini\"}}", "template", "pf:refuse-mib-by-name" },
		{ "{\"format\":2,\"kind\":\"export\",\"device\":{\"name\":\"x_a\"}}", "format", "pf:refuse-format" },
		{ "{\"format\":3,\"device\":{\"name\":\"x_a\"}}", "format", "pf:refuse-not-export" },
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"X_Bad!\"}}", "name", "pf:refuse-bad-name" },
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{}}", "no name", "pf:refuse-no-name" },
		{ "[1]", "not a profile export", "pf:refuse-not-object" },
		{ "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\"},\"stack_rows\":[\"-stack.refusals\",\"-stack.refusals\","
		  "\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\","
		  "\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\","
		  "\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\"]}", "more than 16", "pf:refuse-17-rows" },
	};
	for (u32 i = 0; i < ARRAY_LEN(R); i++) {
		int r = import_of(R[i].text, &imp, dev, ini, why);
		if (!r || !strstr(why, R[i].want)) SAY("  (%s: rc %d, %s)\n", R[i].name, r, why);
		expect(r != 0 && strstr(why, R[i].want), R[i].name);
	}
	/* a shipped name lands in the x_ space (never shadows the shipped device) */
	expect(import_of("{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"fgw6\",\"evidence\":\"model\"}}", &imp, dev, ini, why) == 0 &&
	       str_eq(imp.name, "x_fgw6") && strstr(dev, "\"evidence\":\"provisional\"") && !strstr(dev, "\"model\""),
	       "pf:import-shipped-name-and-evidence-forced");
	/* a provenance text is left out of the installed file, at any depth, and said */
	expect(import_of("{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\",\"src\":\"n\",\"classes\":[{\"class\":1,"
			 "\"absent\":[2],\"absent_src\":\"z\"}]}}", &imp, dev, ini, why) == 0 && !strstr(dev, "src") &&
	       imp.dropped_texts == 2, "pf:import-provenance-dropped");
	/* the caps */
	{
		static char big[PF_FILE_MAX + 64];
		memset(big, ' ', sizeof big - 1);
		big[sizeof big - 1] = 0;
		expect(import_of(big, &imp, dev, ini, why) != 0 && strstr(why, "larger"), "pf:refuse-file-cap");
		static char tm[PF_INI_MAX + 4096];
		int off = snprintf(tm, sizeof tm, "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_a\",\"mib_text\":\"");
		memset(tm + off, 'a', PF_INI_MAX + 10);
		snprintf(tm + off + PF_INI_MAX + 10, 16, "\"}}");
		expect(import_of(tm, &imp, dev, ini, why) != 0 && strstr(why, "template"), "pf:refuse-template-cap");
	}
}

/* the row grammar the plan and the reader use is THE one (omng_prof_rows.h) */
static void t_rows(void)
{
	struct omng_prow r;
	char w[160];
	expect(omng_prow_parse(OMNG_PROW_FACT, "-stack.refusals", &r, w, sizeof w) && r.scope == OMNG_PS_STACK && !r.on,
	       "pf:rows-grammar");
}

/* W1230: keep — the owner's label, the name it gives, the export relabelled and the import of it */
static void t_keep(void)
{
	static char exp[65536], rel[65536], dev[70000], ini[40000];
	char why[300], name[PF_NAME_MAX + 1], t[200];
	struct pf_imp imp;
	strbuf sb;
	expect(pf_label_ok("My FGW6") && pf_label_ok("Configuração da casa") && pf_label_ok("x") &&
	       !pf_label_ok("") && !pf_label_ok(" lead") && !pf_label_ok("trail ") && !pf_label_ok("tab\there") &&
	       !pf_label_ok("bad \xc3") && !pf_label_ok("bad \x80 byte") &&
	       !pf_label_ok("0123456789012345678901234567890123456789012345678901234567890123456789"),
	       "pf:keep-label-rule");
	expect(pf_name_of_label("My FGW6 (home)", name, sizeof name) && str_eq(name, "x_my_fgw6_home") &&
	       pf_name_of_label("  --ZTE--F601--  ", name, sizeof name) && str_eq(name, "x_zte_f601") &&
	       pf_name_of_label("Configuração 2", name, sizeof name) && str_eq(name, "x_configura_o_2") &&
	       !pf_name_of_label("***", name, sizeof name) &&
	       pf_name_of_label("a234567890123456789012345678901234567890123456789", name, sizeof name) && strlen(name) == PF_NAME_MAX,
	       "pf:keep-name-of-label");
	struct pf_export_in in = { jv_at(ANSWER, ANSWER + strlen(ANSWER)), NULL, NULL, { NULL, 0 }, { NULL, 0 }, { NULL, 0 }, 0, NULL };
	sb_init(&sb, exp, sizeof exp);
	expect(pf_export_write(&in, &sb, why, sizeof why) == 0, "pf:keep-fixture");
	sb_init(&sb, rel, sizeof rel);
	expect(pf_export_relabel(exp, (u32)strlen(exp), "x_my_fgw6", "My FGW6", &sb, why, sizeof why) == 0 &&
	       import_of(rel, &imp, dev, ini, why) == 0 && str_eq(imp.name, "x_my_fgw6") && imp.has_ini,
	       "pf:keep-relabel-imports-under-the-owner-name");
	struct jv d = jv_at(dev, dev + strlen(dev));
	expect(jv_get_str(d, "device.label", t, sizeof t) && str_eq(t, "My FGW6") && jv_get_str(d, "device.mib", t, sizeof t) &&
	       str_eq(t, "x_my_fgw6.ini") && str_eq(ini, "256 0 PTIN 3NTRGW1330r020\n"),
	       "pf:keep-relabel-keeps-every-other-member");
	sb_init(&sb, rel, sizeof rel);
	expect(pf_export_relabel(exp, (u32)strlen(exp), "fgw6", "My FGW6", &sb, why, sizeof why) == -1 &&
	       pf_export_relabel("{\"format\":3}", 12, "x_a", "A", &sb, why, sizeof why) == -1,
	       "pf:keep-relabel-refuses-a-bad-name-or-no-device");
}

/* W1245: use — the .use record an install writes beside the pair, read back with the installed device file, plans choosing the
 * profile exactly as the export's own import did (keep's `changes`): the one plan of that choice */
static void t_use(void)
{
	static char dev[70000], ini[40000], ub[PF_USE_MAX + 1], c1[8192], c2[8192], p1[65536], p2[65536];
	char why[300];
	struct pf_imp imp, back;
	strbuf sb, cb, ob;
	bool rec = true;
	const char *exp = "{\"format\":3,\"kind\":\"export\",\"device\":{\"name\":\"x_u\",\"label\":\"U\",\"omcc\":128,\"stack\":\"huawei\"},"
			  "\"changes\":[{\"field\":\"omcc\",\"from\":\"160\",\"to\":\"128\"}],"
			  "\"stack_rows\":[\"-stack.refusals\",\"-stack.known_classes\"]}";
	expect(import_of(exp, &imp, dev, ini, why) == 0 && str_eq(imp.omcc_runs, "128") && jv_count(imp.stack_rows) == 2,
	       "pf:use-fixture");
	sb_init(&sb, ub, sizeof ub);
	pf_use_write(&imp, &sb);
	expect(sb_ok(&sb) && str_eq(ub, "{\"format\":1,\"omcc_runs\":\"128\",\"stack_rows\":[\"-stack.refusals\",\"-stack.known_classes\"]}\n"),
	       "pf:use-record-form");
	expect(pf_local_read(dev, (u32)strlen(dev), ub, sb.len, &back, &rec, why, sizeof why) == 0 && rec &&
	       str_eq(back.name, "x_u") && str_eq(back.omcc_runs, "128") && jv_count(back.stack_rows) == 2 && !back.has_ini,
	       "pf:use-reads-the-pair-and-record");
	/* the property: the same plan (keep_labels) from the export as imported and from the installed pair + record, on a unit
	 * whose owner options differ from the profile's (the OMCC version, the family's rows, a model option, a label) */
	struct opts o = { { "gpon.onu.omcc_version", "gpon.onu.persona_quirk", "gpon.onu.vendor_id", "gpon.onu.persona_fact" },
			  { "160", "+unknown_class_4", "HWTC", "-stack.refusals" }, 4 };
	struct pf_plan_in a = { &imp, ofn, &o, { NULL, 0 }, false, true }, b = { &back, ofn, &o, { NULL, 0 }, false, true };
	sb_init(&ob, p1, sizeof p1);
	sb_init(&cb, c1, sizeof c1);
	expect(pf_plan(&a, &ob, &cb, why, sizeof why) == 0, "pf:use-plan-export");
	sb_init(&ob, p2, sizeof p2);
	sb_init(&cb, c2, sizeof c2);
	expect(pf_plan(&b, &ob, &cb, why, sizeof why) == 0 && str_eq(c1, c2), "pf:use-plan-same-as-keep");
	expect(has_change(c2, "uci:gpon.onu.persona=x_u") && has_change(c2, "uci:gpon.onu.omcc_version=128") &&
	       has_change(c2, "uci:gpon.onu.persona_quirk=") && has_change(c2, "uci:gpon.onu.persona_fact=") &&
	       has_change(c2, "uci:gpon.onu.persona_fact+=-stack.refusals") &&
	       has_change(c2, "uci:gpon.onu.persona_fact+=-stack.known_classes") && !strstr(c2, "vendor_id"),
	       "pf:use-plan-sets-what-it-ran");
	/* the owner's values already the profile's: only the base and the model option change */
	struct opts o2 = { { "gpon.onu.omcc_version", "gpon.onu.persona_quirk", "gpon.onu.persona_fact" },
			   { "128", "+unknown_class_4", "-stack.refusals -stack.known_classes" }, 3 };
	b.u = &o2;
	sb_init(&ob, p2, sizeof p2);
	sb_init(&cb, c2, sizeof c2);
	expect(pf_plan(&b, &ob, &cb, why, sizeof why) == 0 &&
	       str_eq(c2, "uci:gpon.onu.persona=x_u\nuci:gpon.onu.persona_quirk=\n"), "pf:use-plan-keeps-what-it-ran");
	/* no record (installed by an older firmware): readable, nothing recorded — the plan clears both */
	expect(pf_local_read(dev, (u32)strlen(dev), NULL, 0, &back, &rec, why, sizeof why) == 0 && !rec && !back.omcc_runs[0] &&
	       !back.stack_rows.n, "pf:use-no-record");
	sb_init(&ob, p2, sizeof p2);
	sb_init(&cb, c2, sizeof c2);
	expect(pf_plan(&b, &ob, &cb, why, sizeof why) == 0 && has_change(c2, "uci:gpon.onu.omcc_version=") &&
	       has_change(c2, "uci:gpon.onu.persona_fact="), "pf:use-no-record-plan");
	/* refusals: a record of another format, an unknown member, a device row, 17 rows, a version the option refuses; a device
	 * file of another form */
	static const char *const BAD[] = {
		"{\"format\":2,\"omcc_runs\":null,\"stack_rows\":[]}",
		"{\"format\":1,\"omcc_runs\":null,\"stack_rows\":[],\"more\":1}",
		"{\"format\":1,\"omcc_runs\":null,\"stack_rows\":[\"-device.refusals\"]}",
		"{\"format\":1,\"stack_rows\":[\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\","
		"\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\","
		"\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\",\"-stack.refusals\","
		"\"-stack.refusals\"]}",
		"{\"format\":1,\"omcc_runs\":\"abc\"}",
		"{\"format\":1,\"omcc_runs\":128}",
		"[1]",
	};
	int bad = 0;
	for (u32 i = 0; i < ARRAY_LEN(BAD); i++)
		bad += pf_local_read(dev, (u32)strlen(dev), BAD[i], (u32)strlen(BAD[i]), &back, &rec, why, sizeof why) == -1 && !rec;
	expect(bad == (int)ARRAY_LEN(BAD), "pf:use-record-refusals");
	expect(pf_local_read("{\"format\":3,\"device\":{\"name\":\"fgw6\"}}", 35, NULL, 0, &back, &rec, why, sizeof why) == -1 &&
	       pf_local_read("{\"format\":2,\"device\":{\"name\":\"x_a\"}}", 35, NULL, 0, &back, &rec, why, sizeof why) == -1,
	       "pf:use-device-refusals");
}

int main(int argc, char **argv)
{
	const char *lib = NULL, *pdir = NULL;
	for (int i = 1; i + 1 < argc; i++) {
		if (str_eq(argv[i], "--library")) lib = argv[++i];
		else if (str_eq(argv[i], "--persona-dir")) pdir = argv[++i];
	}
	t_scan();
	t_shipped(lib, pdir);
	t_allow();
	t_writer();
	t_import();
	t_rows();
	t_keep();
	t_use();
	SAY("pf_test: %d checks, %d failed\n", checks, fails);
	return fails ? 1 : 0;
}
