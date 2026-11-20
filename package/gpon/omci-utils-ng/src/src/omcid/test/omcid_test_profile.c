/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test_profile.c — TASKS #734 (W1189, the identity redesign): PROFILE_FIELDS and the version-2 `persona` document
 * (omcid_profile.h; ../common/profile_fields.h). Every test is named t_persona_profile_*: OMCID_TEST_ONLY=t_persona runs them
 * with the persona tests (make test-omcid-persona), and every check says "persona profile" (the mutants' group, cli_mutants.py).
 *
 *   t_persona_profile_fields     the table itself: unique ids, the closed class / kind words, one home one field, the value rows
 *                                and their order, what is never exported — and the two interface headers compile beside it
 *   t_persona_profile_devices    ONE DOCUMENT PER SHIPPED DEVICE: every presented row's `from` against a hand table, the values
 *                                the configuration holds, the shape, accept, the Dying Gasp rule, the facts and their reasons
 *   t_persona_profile_stacks     ONE DOCUMENT PER STACK-ONLY IDENTITY (a serial of each maker, an identity no device names),
 *                                and one with neither: the same hand table
 *   t_persona_profile_notjones   the tester's configuration (PTIN / GR241AG / an ONT version, gpon.onu.persona fgw6): base fgw6,
 *                                two changes
 *   t_persona_profile_changes    a change's four states, the shape's sources and what each leaves unused
 *   t_persona_profile_keys       the keys: stable, equal for equal profiles whoever chose them, moved by a model value (both),
 *                                by a label value (key alone); one pinned value (the host and the unit give the same key)
 *   t_persona_profile_facts_tie  facts[].applied is the accessors' own rule: each pure rule of omcid_persona_fact_why against
 *                                the accessor the answer paths call, on every shipped device x stack
 *   t_persona_profile_size       the member's size against the file's 16 KiB, and the version-1 member alone (what the file's
 *                                writer falls back to when both versions do not fit)
 */
#include "omcid_test.h"
#include "omcid_config.h"
#include "omcid_profile.h"
#include "omcid_persona.h"
#include "omcid_library.h"
#include "omcid_rbjson.h"
#include "../common/profile_fields.h"
#include "../common/omng_prof_rows.h"
#include "json/json.h"
#include "str/str.h"
#include <string.h>
#include <stdio.h>
#include <stdlib.h>   /* getenv: OMCID_TEST_PROFILE_DUMP */

static bool word_in(const char *w, const char *const *set)
{
	for (; w && *set; set++)
		if (str_eq(w, *set))
			return true;
	return false;
}

static void t_persona_profile_fields(void)
{
	static const char *const CLASSES[] = { "label", "model", "family", "change", "router-advice", "delivery", "credential",
					       "hardware", NULL };
	static const char *const KINDS[] = { "value", "shape", "fact", "meta", NULL };
	static const char *const NEVER[] = { "delivery", "credential", "hardware", NULL };
	/* W1189 §1.5: one `presented[]` row per row of kind value, in table order */
	static const char *const VALUES[] = { "vendor_id", "equipment_id", "ont_version", "sw_version_0", "sw_version_1", "omcc",
					      "tm_option", "ident_pad", "card_identity", "iop_mask" };
	bool words = true, uniq = true, home = true, exported = true, text = true;
	u32 nv = 0, nlabel = 0, ndel = 0, ncred = 0;
	bool order = true;
	for (u32 i = 0; i < PROFILE_FIELDS_N; i++) {
		const struct profile_field *f = &PROFILE_FIELDS[i];
		words = words && word_in(f->pclass, CLASSES) && word_in(f->kind, KINDS);
		text = text && f->id && f->id[0] && f->module && f->module[0];
		for (u32 k = 0; k < i; k++) {
			uniq = uniq && !str_eq(PROFILE_FIELDS[k].id, f->id);
			home = home && !(f->uci && PROFILE_FIELDS[k].uci && str_eq(PROFILE_FIELDS[k].uci, f->uci));
		}
		/* never in a profile <=> never exported, never a device / stack field, never a document value */
		if (word_in(f->pclass, NEVER))
			exported = exported && !f->exported && !f->lib_device && !f->lib_stack && str_eq(f->kind, "meta");
		else
			exported = exported && f->exported;
		if (str_eq(f->kind, "value")) {
			order = order && nv < ARRAY_LEN(VALUES) && str_eq(f->id, VALUES[nv]) && f->uci &&
				(str_eq(f->pclass, "label") || str_eq(f->pclass, "model"));
			nv++;
		}
		nlabel += str_eq(f->pclass, "label");
		ndel += str_eq(f->pclass, "delivery");
		ncred += str_eq(f->pclass, "credential");
	}
	expect(words && text, "persona profile fields: every row has an id, a class and a kind of the closed lists, and the "
	       "module's own value");
	expect(uniq, "persona profile fields: no id twice");
	expect(home, "persona profile fields: one home, one field (no option is the home of two rows)");
	expect(exported, "persona profile fields: delivery / credential / hardware rows are never exported and never a library "
	       "field; every other row is exported");
	expect(order && nv == ARRAY_LEN(VALUES), "persona profile fields: the value rows are the ten the document presents, in "
	       "its order");
	expect(nlabel == 5 && ndel == 4 && ncred == 5, "persona profile fields: 5 label rows, 4 delivery rows, 5 credential rows");
	expect(profile_field_find("omcc") && str_eq(profile_field_find("omcc")->uci, "gpon.onu.omcc_version") &&
	       !profile_field_find("nope") && !profile_field_find(NULL), "persona profile fields: a row is found by its id");
	/* the row grammar's interface (../common/omng_prof_rows.h; its code is package C1's): the shapes the packages share */
	expect(OMNG_PROW_MAX == 32u && OMNG_PACT__N == 8 && OMNG_PROW_FACT == 4 && OMNG_PA_PRESENT == 3 &&
	       sizeof(struct omng_prow) <= 16u, "persona profile fields: the row grammar's kinds, actions and row size");
}
OMCID_UTEST(t_persona_profile_fields);

/* ------------------------------------------------------------------------------------------- a document of a configuration */
struct tkv { const char *k, *v; };
static const struct tkv *g_uci, *g_env;
static long t_uci(void *user, const char *path, char *out, u32 cap)
{
	(void)user;
	for (const struct tkv *p = g_uci; p && p->k; p++)
		if (str_eq(p->k, path))
			return (long)strlcpy(out, p->v, cap);
	return -1;
}
static int t_env(void *user, const char *name, char *out, u32 cap)
{
	(void)user;
	for (const struct tkv *p = g_env; p && p->k; p++)
		if (str_eq(p->k, name)) {
			strlcpy(out, p->v, cap);
			return 0;
		}
	return -16;
}
static bool t_file(void *user, const char *path)
{
	(void)user;
	return str_eq(path, "/etc/mibs/data_1g_8q_us1280_ds512.ini") || str_eq(path, "/etc/mibs/data_1v_8q.ini") ||
	       str_eq(path, "/etc/mibs/custom.ini");
}

static struct omcid_cfg g_c;
static struct omcid_opts g_o;
static char g_doc[32768];
static u32 g_doc_len;
static struct jv g_p;   /* the `persona` member of the last document */

/* resolve the configuration, parse its words as the daemon does, render the `persona` member (the daemon's own renderer) */
static bool prof_doc(const struct tkv *uci, const struct tkv *env)
{
	struct omcid_cfg_io io = { NULL, t_uci, t_env, t_file, NULL };
	char *argv[OMCID_CFG_ARGV_MAX + 1];
	struct omcid_rbjson j;
	strbuf sb;
	g_uci = uci;
	g_env = env;
	g_p = (struct jv){ NULL, 0 };
	omcid_cfg_resolve(&g_c, 0, &io);
	argv[0] = (char *)"omcid";
	for (int i = 0; i < g_c.argc; i++)
		argv[i + 1] = (char *)g_c.argv[i];
	if (omcid_opts_parse(&g_o, g_c.argc + 1, argv, NULL))
		return false;
	sb_init(&sb, g_doc, sizeof g_doc);
	sb_putc(&sb, '{');
	omcid_profile_render(omcid_rbjson_init(&j, &sb, false), &g_c, &g_o, false);
	sb_putc(&sb, '}');
	g_doc_len = (u32)sb.len;
	return !sb.overflow && jv_get(jv_at(g_doc, g_doc + sb.len), "persona", &g_p);
}

/* a member of the last document as text ("" = absent; "null" = null; a string unquoted; a number / bool as written) */
static const char *js(const char *path)
{
	static char buf[8][200];
	static u32 at;
	char *o = buf[at++ % 8u];
	struct jv v;
	o[0] = 0;
	if (!jv_get(g_p, path, &v))
		return o;
	if (jv_is(v, '"')) {
		if (!jv_str(v, o, 200))
			o[0] = 0;
	} else {
		u32 n = v.n < 199u ? v.n : 199u;
		memcpy(o, v.p, n);
		o[n] = 0;
	}
	return o;
}
static bool jeq(const char *path, const char *want) { return str_eq(js(path), want); }
static u32 jcount(const char *path)
{
	struct jv v;
	return jv_get(g_p, path, &v) && jv_is(v, '[') ? jv_count(v) : 0xffffffffu;
}

/* the ten presented rows' `from`, one letter each in the document's order: o owner, d device, s stack, m module; "" when the
 * rows are not the ten of PROFILE_FIELDS in its order */
static const char *froms(void)
{
	static char out[16];
	u32 n = 0;
	char path[40];
	if (jcount("presented") != 10u)
		return "";
	for (u32 i = 0; i < PROFILE_FIELDS_N; i++) {
		if (!str_eq(PROFILE_FIELDS[i].kind, "value"))
			continue;
		snprintf(path, sizeof path, "presented.%u.id", (unsigned)n);
		if (!jeq(path, PROFILE_FIELDS[i].id))
			return "";
		snprintf(path, sizeof path, "presented.%u.from", (unsigned)n);
		out[n++] = js(path)[0];
	}
	out[n] = 0;
	return out;
}

/* a presented row's member, the row named by its id */
static const char *row(const char *id, const char *member)
{
	char path[64];
	for (u32 i = 0; i < 10u; i++) {
		snprintf(path, sizeof path, "presented.%u.id", (unsigned)i);
		if (jeq(path, id)) {
			snprintf(path, sizeof path, "presented.%u.%s", (unsigned)i, member);
			return js(path);
		}
	}
	return "?";
}

/* the facts[] entry of that scope and kind (the first): "applied" / its why, and *n = its count; "" = no such entry */
static const char *fact(const char *scope, const char *kind, u32 *n)
{
	char path[64];
	u32 cnt = jcount("facts");
	for (u32 i = 0; cnt != 0xffffffffu && i < cnt; i++) {
		snprintf(path, sizeof path, "facts.%u.scope", (unsigned)i);
		if (!jeq(path, scope))
			continue;
		snprintf(path, sizeof path, "facts.%u.kind", (unsigned)i);
		if (!jeq(path, kind))
			continue;
		if (n) {
			struct jv v;
			s64 x = -1;
			snprintf(path, sizeof path, "facts.%u.n", (unsigned)i);
			*n = jv_get(g_p, path, &v) && jv_s64(v, &x) ? (u32)x : 0xffffffffu;
		}
		snprintf(path, sizeof path, "facts.%u.applied", (unsigned)i);
		if (jeq(path, "true"))
			return "applied";
		snprintf(path, sizeof path, "facts.%u.why", (unsigned)i);
		return js(path);
	}
	return "";
}

/* the changes[] entry of that option: its state ("" = not listed), *why its reason */
static const char *change(const char *uci, const char **why)
{
	char path[64];
	u32 cnt = jcount("changes");
	for (u32 i = 0; cnt != 0xffffffffu && i < cnt; i++) {
		snprintf(path, sizeof path, "changes.%u.uci", (unsigned)i);
		if (!jeq(path, uci))
			continue;
		if (why) {
			snprintf(path, sizeof path, "changes.%u.why", (unsigned)i);
			*why = js(path);
		}
		snprintf(path, sizeof path, "changes.%u.state", (unsigned)i);
		return js(path);
	}
	return "";
}

/* the document of a failed check — and, with OMCID_TEST_PROFILE_DUMP set, every document these tests render */
static void dump_on(bool bad)
{
	if (bad || getenv("OMCID_TEST_PROFILE_DUMP"))
		SAY("  %.*s\n", (int)g_doc_len, g_doc);
}

#define ID(v, e) { "gpon.onu.vendor_id", v }, { "gpon.onu.equipment_id", e }
#define END { NULL, NULL }

/* ------------------------------------------------------------------------- ONE DOCUMENT PER SHIPPED DEVICE (the hand table) */
static void t_persona_profile_devices(void)
{
	static const struct tkv fgw6[] = { ID("PTIN", "GR141IG"), END }, sn_ptin[] = { { "nSerial", "PTIN0000A001" }, END };
	static const struct tkv own[] = { { "gpon.onu.persona", "ma5671a_own" }, END }, sn_hwtc[] = { { "nSerial", "HWTC0000B002" }, END };
	static const struct tkv g010[] = { ID("ALCL", "G-010G-R"), END }, sn_alcl[] = { { "nSerial", "ALCL0000C003" }, END };
	static const struct tkv f601[] = { ID("ZTEG", "F601"), END }, sn_zteg[] = { { "nSerial", "ZTEG0000D004" }, END };
	static const struct tkv gr241[] = { ID("PTIN", "GR241AG"), { "gpon.onu.persona", "gr241" }, END };
	static const struct tkv gr241_auto[] = { ID("PTIN", "GR241AG"), END };
	static const struct tkv gr141dg[] = { ID("PTIN", "GR141DG"), { "gpon.onu.persona", "gr141dg" }, END };
	static const struct tkv gr141dg_auto[] = { ID("PTIN", "GR141DG"), END };
	const struct omcid_library *lib = omcid_library_current();
	u32 n = 0, seen = 0;
	bool ok;

	/* the FGW6: a template device, promiscuous, chosen by the identity */
	ok = prof_doc(fgw6, sn_ptin);
	expect(ok && jeq("v", "2") && jeq("name", "fgw6") && jeq("base.by", "identity") && jeq("base.local", "false") &&
	       jeq("base.matched.device", "fgw6") && jeq("base.identity_match", "true") && jeq("evidence.match", "model") &&
	       jeq("evidence.lines", "1") && jcount("evidence.from") == 2 && jeq("evidence.from.0", "firmware") &&
	       jeq("evidence.from.1", "recording"), "persona profile fgw6: version 2, the base fgw6 chosen by the identity, its "
	       "evidence (model; proven on one line; confirmed from its firmware and a recording, W1208)");
	expect(ok && jcount("router_advice") == 5 && jeq("router_advice.0.kind", "wan_vlan") && jeq("router_advice.0.vid", "12") &&
	       jeq("router_advice.0.tagged", "true") && jeq("router_advice.0.required", "true") &&
	       jeq("router_advice.0.evidence", "model") && jeq("router_advice.0.lines", "1") && jeq("router_advice.0.proto", "") &&
	       jeq("router_advice.1.kind", "wan_proto") && jeq("router_advice.1.proto", "dhcp") &&
	       jeq("router_advice.2.kind", "dhcp_vendor_class") && jeq("router_advice.2.text", "meods00") &&
	       jeq("router_advice.2.required", "false") && jeq("router_advice.3.kind", "igmp_version") &&
	       jeq("router_advice.3.v", "2") && jeq("router_advice.4.kind", "wan_mac_gateway") &&
	       jeq("router_advice.4.evidence", "provisional") && jeq("router_advice.4.vid", "") && jcount("library.local") == 0,
	       "persona profile fgw6: what the router must do outside OMCI — VLAN 12 tagged, DHCP, the vendor class (not required), "
	       "IGMP 2, the gateway's MAC (provisional) — each row with its kind's own members; no local profile");
	expect(ok && str_eq(froms(), "oodddddmmm"), "persona profile fgw6: every row's from — the identity the owner's, the "
	       "ONT version, both software versions, the OMCC version and the TM option the device's, the rest the module's");
	expect(ok && str_eq(row("vendor_id", "value"), "PTIN") && str_eq(row("vendor_id", "hex"), "5054494e") &&
	       str_eq(row("vendor_id", "class"), "personal") && str_eq(row("vendor_id", "pclass"), "label") &&
	       str_eq(row("vendor_id", "me"), "256.1, 6.5") && str_eq(row("vendor_id", "uci"), "gpon.onu.vendor_id") &&
	       str_eq(row("ont_version", "value"), "3NTRGW1330r020") && str_eq(row("ont_version", "base"), "3NTRGW1330r020") &&
	       str_eq(row("equipment_id", "base"), "GR141IG"),
	       "persona profile fgw6: the label rows — value, bytes, class personal, where the OLT reads them, their home, the base");
	expect(ok && str_eq(row("omcc", "value"), "134") && str_eq(row("omcc", "hex"), "86") && str_eq(row("omcc", "runs"), "160") &&
	       str_eq(row("omcc", "base"), "134") && str_eq(row("omcc", "class"), "diagnostic") &&
	       str_eq(row("omcc", "pclass"), "model") && str_eq(row("tm_option", "value"), "1") &&
	       str_eq(row("tm_option", "runs"), "template") && str_eq(row("ident_pad", "value"), "nul") &&
	       str_eq(row("card_identity", "value"), "0") && str_eq(row("iop_mask", "value"), "0") &&
	       str_eq(row("iop_mask", "hex"), "null") && str_eq(row("iop_mask", "me"), "null"),
	       "persona profile fgw6: the model rows — OMCC 134 presented while the module runs 160, the TM option beside the "
	       "template's, class diagnostic");
	expect(ok && jeq("shape.from", "device") && jeq("shape.template", "fgw6.ini") && jeq("shape.uni_type", "null") &&
	       jeq("shape.pon_slot", "null") && jeq("shape.ip_hosts", "null") && jcount("shape.unused") == 0 &&
	       jeq("accept", "promiscuous") && jeq("accept_from", "device") && jeq("dying_gasp", "true") &&
	       jeq("dying_gasp_from", "device"), "persona profile fgw6: the shape is the device's own template; accept and the "
	       "Dying Gasp rule are the device's");
	expect(ok && jeq("stack.name", "broadcom") && jeq("stack.by", "device") && jeq("stack.serial_maker_code", "PTIN") &&
	       jeq("stack.answers", "promiscuous") && jeq("stack.label", "Broadcom BCA") && jcount("changes") == 2 &&
	       jeq("changes_n", "0") &&
	       str_eq(change("gpon.onu.vendor_id", NULL), "same") && str_eq(change("gpon.onu.equipment_id", NULL), "same"),
	       "persona profile fgw6: the stack is the device's own (R2); the identity equal to the base's is no change");
	expect(ok && str_eq(fact("device", "quirks", &n), "applied") && n == 5 && jeq("facts.0.items.0", "ext_vlan_tpid_8100") &&
	       str_eq(fact("device", "classes", &n), "applied") && n == 9 && str_eq(fact("device", "sink_classes", &n), "applied") &&
	       n == 1 && str_eq(fact("device", "router_point", &n), "applied") && n == 1 &&
	       str_eq(fact("device", "sw_images", &n), "applied") && n == 2 && str_eq(fact("device", "test_readings", &n), "applied") &&
	       n == 1 && str_eq(fact("device", "me_types", &n), "applied") && n == 93 && str_eq(fact("stack", "quirks", NULL), ""),
	       "persona profile fgw6: its facts in force — quirks (by name), classes, the sink, the router point, ME 7, the test "
	       "reading, the ME types");
	dump_on(!ok || !str_eq(froms(), "oodddddmmm"));

	/* the MA5671A's own firmware: strict, chosen by name. R2: its own stack (lantiq), whatever the serial's maker (HWTC);
	 * R3: with nothing typed the base's samples are presented (until r680: the EEPROM's) */
	ok = prof_doc(own, sn_hwtc);
	expect(ok && jeq("name", "ma5671a_own") && jeq("base.by", "owner") && jeq("base.option.value", "ma5671a_own") &&
	       jeq("base.option.rejected", "false") && jeq("base.matched", "null") && jeq("base.identity_match", "null") &&
	       str_eq(froms(), "dddddmmmmm"), "persona profile ma5671a_own: chosen by the owner; nothing typed, so the label rows "
	       "are the base's samples and every model row the module's");
	expect(ok && str_eq(row("omcc", "value"), "160") && str_eq(row("omcc", "runs"), "null") &&
	       str_eq(row("vendor_id", "value"), "HWTC") && str_eq(row("vendor_id", "hex"), "48575443") &&
	       str_eq(row("vendor_id", "base"), "HWTC") && str_eq(row("equipment_id", "value"), "MA5671A-G1") &&
	       str_eq(row("ont_version", "value"), "CC4.A") && str_eq(row("sw_version_0", "value"), "V8R017C00S201") &&
	       str_eq(row("sw_version_1", "value"), "V8R017C00S201") && jeq("accept", "strict") && jeq("accept_from", "device") &&
	       jeq("dying_gasp", "false") && jeq("dying_gasp_from", "device") && jeq("shape.from", "module") &&
	       jeq("shape.template", "data_1g_8q_us1280_ds512.ini") && jeq("shape.uni_type", "pptp") &&
	       jeq("shape.veip_layout", "null") && jeq("shape.ip_hosts", "1") && jeq("changes_n", "0") && jcount("changes") == 0,
	       "persona profile ma5671a_own: a pinned base with empty identity options presents the base's samples (image 1 takes "
	       "image 0's); strict, no Dying Gasp; the module's own template; OMCC 160 (no layer states another)");
	expect(ok && jeq("stack.name", "lantiq") && jeq("stack.by", "device") && jeq("stack.serial_maker_code", "HWTC") &&
	       str_eq(fact("device", "classes", &n), "applied") && n == 1 && str_eq(fact("device", "ext_lengths", &n), "applied") &&
	       n == 8 && str_eq(fact("stack", "quirks", NULL), "") && str_eq(fact("stack", "known_classes", NULL), ""),
	       "persona profile ma5671a_own: the stack is the device's own (lantiq), not the serial maker's; its own class fact "
	       "and answer lengths apply; the stack states no fact");
	dump_on(!ok || !str_eq(froms(), "dddddmmmmm"));
	{
		/* ... and with the Huawei stack chosen by the owner: every fact of it is listed as not in force (the device answers
		 * by its own rule), its OMCC version is presented (the device states none) */
		static const struct tkv own_hw[] = { { "gpon.onu.persona", "ma5671a_own" }, { "gpon.onu.persona_stack", "huawei" }, END };
		ok = prof_doc(own_hw, sn_hwtc);
		expect(ok && jeq("stack.name", "huawei") && jeq("stack.by", "owner") && str_eq(froms(), "dddddsmmmm") &&
		       str_eq(row("omcc", "value"), "133") && str_eq(row("omcc", "runs"), "160") &&
		       str_eq(change("gpon.onu.persona_stack", NULL), "applied") && jeq("changes_n", "1") &&
		       str_eq(fact("stack", "quirks", NULL), "the device answers by its own rule") &&
		       str_eq(fact("stack", "known_classes", &n), "the device answers by its own rule") && n == 209 &&
		       str_eq(fact("stack", "refusals", NULL), "the device answers by its own rule") &&
		       str_eq(fact("stack", "classes", NULL), "the device answers by its own rule") &&
		       str_eq(fact("stack", "ext_lengths", NULL), "the device answers by its own rule"),
		       "persona profile ma5671a_own: with the Huawei stack named by the owner its OMCC version is presented, and every "
		       "fact of the stack is listed as not in force (the device answers by its own rule)");
		dump_on(!ok || !str_eq(froms(), "dddddsmmmm"));
	}

	/* the G-010G-R: a template device that refines the default policy; its quirk reads as card identity 1 */
	ok = prof_doc(g010, sn_alcl);
	expect(ok && jeq("name", "g010g_r") && jeq("base.by", "identity") && str_eq(froms(), "oodddddmdm") &&
	       str_eq(row("sw_version_0", "value"), "3FE49717AOCK38") && str_eq(row("sw_version_1", "value"), "3FE49717AOCK38"),
	       "persona profile g010g_r: the identity the owner's; the ONT version, the software version (its sample, on both "
	       "images), the OMCC version, the TM option and the card identity the device's");
	expect(ok && str_eq(row("card_identity", "value"), "1") && str_eq(row("card_identity", "base"), "1") &&
	       str_eq(row("omcc", "value"), "160") && str_eq(row("omcc", "runs"), "null") && str_eq(row("tm_option", "value"), "2") &&
	       jeq("accept", "default") && jeq("accept_from", "module") && jeq("dying_gasp", "true") &&
	       jeq("dying_gasp_from", "module") && jeq("shape.from", "device") && jeq("shape.template", "g010g_r.ini"),
	       "persona profile g010g_r: every circuit pack carries the presented version (card identity 1, the device's); it "
	       "states no accept rule and no Dying Gasp rule: the module's");
	expect(ok && str_eq(fact("device", "quirks", &n), "applied") && n == 2 && str_eq(fact("device", "known_classes", &n), "applied") &&
	       n == 169 && str_eq(fact("device", "classes", &n), "applied") && n == 44 &&
	       str_eq(fact("stack", "ext_lengths", &n), "provisional") && n == 4 && jeq("stack.name", "cig") &&
	       jeq("stack.by", "device") && jeq("evidence.lines", "2") && jcount("router_advice") == 0 &&
	       jcount("evidence.from") == 1 && jeq("evidence.from.0", "firmware"),
	       "persona profile g010g_r: its class set and class facts apply; the stack's provisional answer lengths are listed "
	       "as held (provisional), not in force; its evidence confirmed from its firmware alone (W1208)");
	dump_on(!ok || !str_eq(froms(), "oodddddmdm"));

	/* the ZTE F601: an answer device (the module's own MIB) */
	ok = prof_doc(f601, sn_zteg);
	expect(ok && jeq("name", "zte_f601") && str_eq(froms(), "oommmmmmmm") && str_eq(row("omcc", "value"), "160") &&
	       str_eq(row("ont_version", "base"), "null") && jeq("shape.from", "module") && jeq("accept", "default") &&
	       str_eq(fact("device", "refusals", &n), "applied") && n == 1 && str_eq(fact("stack", "classes", NULL), "provisional") &&
	       jeq("stack.name", "zte"), "persona profile zte_f601: only the identity is not the module's; its refusal row "
	       "applies; the stack's provisional class is named");
	dump_on(!ok || !str_eq(froms(), "oommmmmmmm"));

	/* the GR241 (W1189 package G): a template device of PROVISIONAL evidence — offered by name, never chosen by its identity */
	ok = prof_doc(gr241, sn_ptin);
	expect(ok && jeq("name", "gr241") && jeq("base.by", "owner") && jeq("base.option.value", "gr241") &&
	       jeq("base.matched", "null") && jeq("base.identity_match", "true") && jeq("evidence.match", "provisional") &&
	       jeq("evidence.lines", "0") && str_eq(froms(), "oodddddmmm") && str_eq(row("omcc", "value"), "134") &&
	       str_eq(row("ont_version", "base"), "3NTRGW74E0r020") && str_eq(row("equipment_id", "base"), "GR241AG") &&
	       jeq("shape.from", "device") && jeq("shape.template", "gr241.ini") && jeq("accept", "promiscuous") &&
	       jeq("stack.name", "broadcom") && jcount("router_advice") == 5 && jeq("router_advice.0.kind", "wan_vlan") &&
	       jeq("router_advice.0.vid", "12") && jeq("router_advice.4.kind", "wan_mac_gateway"),
	       "persona profile gr241: chosen by the owner (its own identity names no device: provisional evidence), its template, "
	       "its samples, promiscuous, MEO's router advice (W1201 §5)");
	expect(ok && str_eq(fact("device", "quirks", &n), "applied") && n == 1 && str_eq(fact("device", "classes", &n), "applied") &&
	       n == 12 && str_eq(fact("device", "sink_classes", &n), "applied") && n == 1 &&
	       str_eq(fact("device", "sw_images", &n), "applied") && n == 2,
	       "persona profile gr241: a device chosen by name applies every fact, whatever its evidence (the pick is the consent)");
	dump_on(!ok || !str_eq(froms(), "oodddddmmm"));
	ok = prof_doc(gr241_auto, sn_ptin);
	expect(ok && jeq("name", "null") && jeq("base.by", "none") && jeq("base.matched", "null") && jeq("stack.name", "broadcom"),
	       "persona profile gr241: its identity alone chooses no device — the stack of the serial's maker answers");

	/* the GR141DG (W1235): a template device of PROVISIONAL evidence from a recording of the OEM itself — offered by name */
	ok = prof_doc(gr141dg, sn_ptin);
	expect(ok && jeq("name", "gr141dg") && jeq("base.by", "owner") && jeq("base.option.value", "gr141dg") &&
	       jeq("base.matched", "null") && jeq("base.identity_match", "true") && jeq("evidence.match", "provisional") &&
	       jeq("evidence.lines", "0") && jcount("evidence.from") == 1 && jeq("evidence.from.0", "recording") &&
	       str_eq(row("omcc", "value"), "134") && str_eq(row("ont_version", "base"), "3NTRGW3290r020") &&
	       str_eq(row("equipment_id", "base"), "GR141DG") && jeq("shape.from", "device") &&
	       jeq("shape.template", "gr141dg.ini") && jeq("accept", "promiscuous") && jeq("stack.name", "broadcom") &&
	       jcount("router_advice") == 0,
	       "persona profile gr141dg: chosen by the owner (provisional: its identity names no device), confirmed from a recording, "
	       "its template, its samples, promiscuous, no router advice");
	expect(ok && str_eq(fact("device", "quirks", &n), "applied") && n == 3 && str_eq(fact("device", "classes", &n), "applied") &&
	       n == 10 && str_eq(fact("device", "sink_classes", &n), "applied") && n == 1 &&
	       str_eq(fact("device", "sw_images", &n), "applied") && n == 2,
	       "persona profile gr141dg: a device chosen by name applies every fact (quirks 3, classes 10, the VEIP sink, both images)");
	dump_on(!ok);
	ok = prof_doc(gr141dg_auto, sn_ptin);
	expect(ok && jeq("name", "null") && jeq("base.by", "none") && jeq("base.matched", "null") && jeq("stack.name", "broadcom"),
	       "persona profile gr141dg: its identity alone chooses no device — the stack of the serial's maker answers");

	/* W1226: TM's three OEM gateways — firmware-only template devices of PROVISIONAL evidence, offered by name: each its own
	 * template (with the phone port), its stack's class set and the strict-answer quirks, the VEIP as the router point, TM's
	 * router advice (VLAN 500 tagged, PPPoE, MTU 1492). The GN630V's identity is matched (CWTC / GN630V) yet chooses no device */
	{
		static const struct {
			const char *name, *stack, *tmpl, *omcc, *tm, *froms;
			u32 known, classes, sink;
		} TM[] = {
			{ "dlink_dpn_fx3060v", "realtek", "dlink_dpn_fx3060v.ini", "128", "0", "dmmmmddmmm", 106, 6, 0 },
			{ "cwtc_gn630v", "econet", "cwtc_gn630v.ini", "160", "2", "dddddddmmm", 111, 5, 0 },
			{ "cwtc_sk_g7220", "econet", "cwtc_sk_g7220.ini", "160", "2", "dmdddddmmm", 111, 5, 0 },
		};
		static const struct tkv gn_auto[] = { ID("CWTC", "GN630V"), END };
		char t[240];
		for (u32 i = 0; i < ARRAY_LEN(TM); i++) {
			const struct tkv u[] = { { "gpon.onu.persona", TM[i].name }, END };
			u32 nq = 0, nk = 0, nc = 0, nr = 0, ns = 0;
			ok = prof_doc(u, NULL);
			snprintf(t, sizeof t, "persona profile %s: chosen by name (provisional, firmware), its template %s, stack %s, OMCC %s "
				 "and TM option %s presented, every row's from, TM's router advice", TM[i].name, TM[i].tmpl, TM[i].stack,
				 TM[i].omcc, TM[i].tm);
			expect(ok && jeq("name", TM[i].name) && jeq("base.by", "owner") && jeq("evidence.match", "provisional") &&
			       jeq("evidence.lines", "0") && jcount("evidence.from") == 1 && jeq("evidence.from.0", "firmware") &&
			       jeq("shape.from", "device") && jeq("shape.template", TM[i].tmpl) && jeq("stack.name", TM[i].stack) &&
			       jeq("stack.by", "device") && jeq("stack.answers", "strict") && str_eq(row("omcc", "value"), TM[i].omcc) &&
			       str_eq(row("tm_option", "value"), TM[i].tm) && str_eq(froms(), TM[i].froms) && jeq("accept", "default") &&
			       jcount("router_advice") == 3 && jeq("router_advice.0.kind", "wan_vlan") && jeq("router_advice.0.vid", "500") &&
			       jeq("router_advice.0.tagged", "true") && jeq("router_advice.1.proto", "pppoe") &&
			       jeq("router_advice.2.kind", "mtu") && jeq("router_advice.2.bytes", "1492") &&
			       jeq("router_advice.2.required", "false"), t);
			expect(ok && str_eq(fact("device", "quirks", &nq), "applied") && nq == 2 &&
			       str_eq(fact("device", "known_classes", &nk), "applied") && nk == TM[i].known &&
			       str_eq(fact("device", "classes", &nc), "applied") && nc == TM[i].classes &&
			       str_eq(fact("device", "router_point", &nr), "applied") && nr == 1 &&
			       (TM[i].sink ? str_eq(fact("device", "sink_classes", &ns), "applied") && ns == TM[i].sink :
					     str_eq(fact("device", "sink_classes", NULL), "")) &&
			       str_eq(fact("stack", "known_classes", NULL), "provisional") &&
			       str_eq(fact("stack", "quirks", NULL), "provisional"),
			       "persona profile TM device: its own facts applied (quirks, class set, classes, router point, sink); the "
			       "stack's provisional facts held");
			dump_on(!ok || !str_eq(froms(), TM[i].froms) || nk != TM[i].known || nc != TM[i].classes);
		}
		ok = prof_doc(gn_auto, NULL);
		expect(ok && jeq("name", "null") && jeq("base.by", "none") && jeq("base.matched", "null"),
		       "persona profile cwtc_gn630v: its identity alone chooses no device (provisional evidence: a line must run on it)");
	}

	/* the LABEL devices (the identity texts of operators' boxes): chosen by name, provisional, the module's own shape; the
	 * device's sample is each label row's base, its OMCC version (where its source gives one) is presented */
	{
		u32 nlabel = 0, bad = 0;
		for (u32 i = 0; i < lib->ndev; i++) {
			const struct omcid_persona *d = &lib->p[i];
			const struct tkv u[] = { { "gpon.onu.persona", d->name }, END };
			/* (R2: the device's own stack; R3: its OMCC version, else the stack's, else the module's 160) */
			const struct omcid_persona *st = d->stack_name ? omcid_persona_stack_named(d->stack_name) : NULL;
			const char *of = d->omcc >= 0 ? "device" : st && st->omcc >= 0 ? "stack" : "module";
			char omcc[8];
			if (d->evidence != OMCID_PEV_PROVISIONAL || d->nids || d->mib)
				continue;
			nlabel++;
			snprintf(omcc, sizeof omcc, "%d", d->omcc >= 0 ? d->omcc : st && st->omcc >= 0 ? st->omcc : 160);
			ok = prof_doc(u, NULL);
			if (!(ok && jeq("name", d->name) && jeq("base.by", "owner") && jeq("evidence.match", "provisional") &&
			      jeq("shape.from", "module") && jeq("accept", "default") && jeq("accept_from", "module") &&
			      str_eq(row("vendor_id", "base"), d->sample[OMCID_PL_VENDOR]) && str_eq(row("vendor_id", "from"), "device") &&
			      str_eq(row("vendor_id", "value"), d->sample[OMCID_PL_VENDOR]) &&
			      str_eq(row("omcc", "value"), omcc) && str_eq(row("omcc", "from"), of) &&
			      jeq("base.identity_match", "null") && jcount("router_advice") == 0)) {
				bad++;
				SAY("  persona profile label device %s\n", d->name);
				dump_on(true);
			}
		}
		expect(!bad && nlabel >= 82, "persona profile label devices: each one's document — the owner's pick, provisional, the "
		       "module's shape, its vendor id sample presented (R3) and as the row's base, its OMCC version presented where it "
		       "states one");
		seen = nlabel;
	}
	/* every device of the shipped library has its document above (a device added to devices.d gets its hand table here) */
	for (u32 i = 0; i < lib->ndev; i++)
		seen += word_in(lib->p[i].name, (const char *const[]){ "fgw6", "ma5671a_own", "g010g_r", "zte_f601", "gr241",
								       "gr141dg", "dlink_dpn_fx3060v", "cwtc_gn630v", "cwtc_sk_g7220", NULL });
	expect(seen == lib->ndev && lib->ndev >= 90, "persona profile devices: every shipped device has its document");
}
OMCID_UTEST(t_persona_profile_devices);

/* ------------------------------------------------------------- ONE DOCUMENT PER STACK-ONLY IDENTITY (and one with neither) */
static void t_persona_profile_stacks(void)
{
	static const struct tkv id[] = { ID("HWTC", "HG8010H"), END };
	static const struct { const char *stack, *serial, *froms, *omcc, *answers; } T[] = {
		{ "huawei", "HWTC0000B002", "oommmsmmmm", "133", "strict" },
		{ "zte", "ZTEG0000D004", "oommmmmmmm", "160", "promiscuous" },
		{ "cig", "ALCL0000C003", "oommmmmmmm", "160", "strict" },
		{ "fiberhome", "FHTT0000E005", "oommmmmmmm", "160", "strict" },
		{ "broadcom", "PTIN0000A001", "oommmmmmmm", "160", "promiscuous" },
	};
	const struct omcid_library *lib = omcid_library_current();
	char t[200];
	u32 n = 0;
	bool ok;
	for (u32 i = 0; i < ARRAY_LEN(T); i++) {
		const struct tkv env[] = { { "nSerial", T[i].serial }, END };
		ok = prof_doc(id, env);
		snprintf(t, sizeof t, "persona profile stack %s: no device (base none), the stack by the serial's maker code, every "
			 "row's from, OMCC %s, the module's own template", T[i].stack, T[i].omcc);
		expect(ok && jeq("name", "null") && jeq("base.by", "none") && jeq("base.key", "null") && jeq("base.matched", "null") &&
		       jeq("evidence.match", "null") && jeq("evidence.from", "null") && jeq("stack.name", T[i].stack) &&
		       jeq("stack.by", "serial") &&
		       jeq("stack.answers", T[i].answers) && str_eq(froms(), T[i].froms) && str_eq(row("omcc", "value"), T[i].omcc) &&
		       str_eq(row("vendor_id", "value"), "HWTC") && jeq("shape.from", "module") && jeq("accept", "default") &&
		       jeq("accept_from", "module") && jeq("dying_gasp", "true") && jeq("dying_gasp_from", "module") &&
		       jeq("changes_n", "2"), t);
		dump_on(!ok || !str_eq(froms(), T[i].froms));
		if (i == 0)
			expect(ok && str_eq(fact("stack", "quirks", &n), "applied") && n == 1 &&
			       str_eq(fact("stack", "known_classes", &n), "applied") && n == 209 &&
			       str_eq(fact("stack", "refusals", &n), "applied") && n == 6 && str_eq(fact("stack", "classes", &n), "applied") &&
			       n == 12 && str_eq(fact("stack", "ext_lengths", &n), "applied") && n == 7 && str_eq(row("omcc", "runs"), "160"),
			       "persona profile stack huawei: its maker facts are in force (quirks, the class set, refusals, classes, "
			       "answer lengths); OMCC 133 presented while the module runs 160");
		if (i == 3)
			expect(ok && str_eq(fact("stack", "known_classes", &n), "provisional") && n == 173 &&
			       str_eq(fact("stack", "success_classes", &n), "provisional") && n == 5,
			       "persona profile stack fiberhome: its one image's class sets are listed as held (provisional), not in force");
	}
	{
		/* (a stack with no maker code — lantiq, realtek, econet — is no serial's guess: only a device or the owner names it,
		 * R2) */
		static const char *const NOPRE[] = { "lantiq", "realtek", "econet" };
		u32 by_serial = 0, named = 0;
		for (u32 i = lib->ndev; i < lib->n; i++)
			by_serial += lib->p[i].nprefixes != 0;
		for (u32 i = 0; i < ARRAY_LEN(NOPRE); i++)
			named += omcid_persona_find(NOPRE[i]) && !omcid_persona_find(NOPRE[i])->nprefixes;
		expect(by_serial == ARRAY_LEN(T) && lib->n - lib->ndev == ARRAY_LEN(T) + ARRAY_LEN(NOPRE) && named == ARRAY_LEN(NOPRE),
		       "persona profile stacks: every shipped stack a serial's maker code names has its document; the others name none");
	}
	{
		/* W1226: realtek and econet, named by the owner (gpon.onu.persona_stack) over an HWTC serial — one image family each,
		 * so every fact is provisional: listed as held, none in force; the OMCC version stays the module's */
		static const struct { const char *stack; u32 known; } NP[] = { { "realtek", 106 }, { "econet", 111 } };
		static const struct tkv env[] = { { "nSerial", "HWTC0000B002" }, END };
		for (u32 i = 0; i < ARRAY_LEN(NP); i++) {
			const struct tkv u[] = { ID("HWTC", "HG8010H"), { "gpon.onu.persona_stack", NP[i].stack }, END };
			u32 nk = 0, nq = 0;
			ok = prof_doc(u, env);
			snprintf(t, sizeof t, "persona profile stack %s: named by the owner, strict, its class set and quirks held "
				 "(provisional), OMCC the module's", NP[i].stack);
			expect(ok && jeq("name", "null") && jeq("stack.name", NP[i].stack) && jeq("stack.by", "owner") &&
			       jeq("stack.answers", "strict") && str_eq(fact("stack", "known_classes", &nk), "provisional") &&
			       nk == NP[i].known && str_eq(fact("stack", "quirks", &nq), "provisional") && nq == 2 &&
			       str_eq(row("omcc", "value"), "160") && jeq("shape.from", "module"), t);
			dump_on(!ok || nk != NP[i].known);
		}
	}
	/* neither a device nor a stack: the default policy and the module's own values */
	ok = prof_doc(NULL, NULL);
	expect(ok && jeq("name", "null") && jeq("base.by", "none") && jeq("stack.name", "null") && jeq("stack.by", "none") &&
	       jeq("stack.serial_maker_code", "null") && str_eq(froms(), "mmmmmmmmmm") && jcount("facts") == 0 &&
	       jcount("changes") == 0 && jeq("accept", "default") && jeq("library.loaded", "true"),
	       "persona profile none: no identity and no serial — every row the module's, no fact, no change");
	dump_on(!ok || !str_eq(froms(), "mmmmmmmmmm"));
}
OMCID_UTEST(t_persona_profile_stacks);

/* --------------------------------------------------------------------------------------- the tester's configuration (#759) */
static void t_persona_profile_notjones(void)
{
	static const struct tkv u[] = { ID("PTIN", "GR241AG"), { "gpon.onu.ont_version", "3FE56557AAAA" },
					{ "gpon.onu.persona", "fgw6" }, END };
	static const struct tkv env[] = { { "nSerial", "PTIN0000A001" }, END };
	const char *why = NULL;
	bool ok = prof_doc(u, env);
	expect(ok && jeq("name", "fgw6") && jeq("label", "MEO FGW6 (Altice Labs GR141IG)") && jeq("base.by", "owner") &&
	       jeq("base.option.value", "fgw6") && jeq("base.identity_match", "false") && jeq("base.matched", "null"),
	       "persona profile notjones: PTIN / GR241AG with gpon.onu.persona fgw6 reads base fgw6, chosen by the owner, the "
	       "identity not the device's own");
	expect(ok && jeq("changes_n", "2") && jcount("changes") == 3 && str_eq(change("gpon.onu.vendor_id", NULL), "same") &&
	       str_eq(change("gpon.onu.equipment_id", &why), "applied") && str_eq(why, "null") &&
	       str_eq(change("gpon.onu.ont_version", NULL), "applied") && str_eq(change("gpon.onu.persona", NULL), ""),
	       "persona profile notjones: two changes — the equipment ID and the ONT version; the vendor ID is the base's own "
	       "(same), the base choice itself is no change");
	expect(ok && str_eq(froms(), "oooddddmmm") && str_eq(row("equipment_id", "value"), "GR241AG") &&
	       str_eq(row("equipment_id", "base"), "GR141IG") && str_eq(row("ont_version", "value"), "3FE56557AAAA") &&
	       str_eq(row("ont_version", "base"), "3NTRGW1330r020") && jeq("changes.1.field", "equipment_id") &&
	       jeq("changes.1.class", "personal") && jeq("changes.1.value", "GR241AG"),
	       "persona profile notjones: the changed rows present the owner's values, the base's beside them");
	dump_on(!ok || !jeq("changes_n", "2"));
}
OMCID_UTEST(t_persona_profile_notjones);

/* ----------------------------------------------------------------------- a change's four states, the shape and its sources */
static void t_persona_profile_changes(void)
{
	static const struct tkv sn[] = { { "nSerial", "PTIN0000A001" }, END };
	/* the FGW6 with every kind of option set */
	static const struct tkv a[] = { ID("PTINX", "GR141IG"), { "gpon.onu.tm_option", "1" }, { "gpon.onu.omcc_version", "128" },
					{ "gpon.onu.uni_type", "veip" }, { "gpon.onu.pon_slot", "3" },
					{ "gpon.onu.omcid_version", "V1.0" }, { "gpon.onu.ident_pad", "space" },
					{ "gpon.onu.cp_hw_ver_sync", "nope" }, { "gpon.onu.persona", "fgw6" }, END };
	/* the module's own VEIP template, prx126, a slot, IP hosts, a software version, an IOP mask */
	static const struct tkv b[] = { { "gpon.onu.uni_type", "veip" }, { "gpon.onu.veip_layout", "prx126" },
					{ "gpon.onu.ip_hosts", "3" }, { "gpon.onu.omcid_version", "V1.0" },
					{ "gpon.onu.omci_iop_mask", "0x10" }, { "gpon.onu.cp_hw_ver_sync", "1" },
					{ "gpon.onu.omcc_version", "999" }, END };
	/* a named template over the FGW6 identity (R4: the shape alone is replaced), a U-Boot IOP mask beside the option's (W1189:
	 * the variable is not read) */
	static const struct tkv c[] = { ID("PTIN", "GR141IG"), { "gpon.onu.mib_file", "custom.ini" }, { "gpon.onu.uni_type", "veip" },
					{ "gpon.onu.pon_slot", "300" }, { "gpon.onu.omci_iop_mask", "4" }, END };
	static const struct tkv c_env[] = { { "nSerial", "PTIN0000A001" }, { "omci_iop_mask", "8" }, END };
	/* the module's PPTP template with the options that say what the module does anyway */
	static const struct tkv d[] = { { "gpon.onu.uni_type", "pptp" }, { "gpon.onu.veip_layout", "prx126" },
					{ "gpon.onu.ip_hosts", "1" }, { "gpon.onu.ident_pad", "nul" }, { "gpon.onu.mib_file", "auto.ini" },
					{ "gpon.onu.tm_option", "7" }, END };
	const char *why = NULL;
	bool ok = prof_doc(a, sn);
	expect(ok && str_eq(change("gpon.onu.vendor_id", &why), "refused") && strstr(why, "4 bytes") &&
	       str_eq(row("vendor_id", "from"), "device") && str_eq(row("vendor_id", "value"), "PTIN") &&
	       str_eq(change("gpon.onu.tm_option", NULL), "same") &&
	       str_eq(change("gpon.onu.omcc_version", NULL), "applied") && str_eq(row("omcc", "value"), "128") &&
	       str_eq(row("omcc", "from"), "owner") && str_eq(row("omcc", "runs"), "null") && str_eq(row("omcc", "base"), "134"),
	       "persona profile changes: a vendor ID that does not fit is refused and named (the next layer applies: the base's "
	       "sample); a TM option equal to the base's is the same; an OMCC version is applied, the base's beside it");
	expect(ok && str_eq(change("gpon.onu.uni_type", &why), "unused") && strstr(why, "device's own") &&
	       str_eq(change("gpon.onu.pon_slot", NULL), "unused") && jcount("shape.unused") == 2 &&
	       jeq("shape.unused.0.uci", "gpon.onu.uni_type") && str_eq(change("gpon.onu.omcid_version", NULL), "applied") &&
	       str_eq(row("sw_version_0", "from"), "owner") && str_eq(row("sw_version_0", "value"), "V1.0          ") &&
	       str_eq(change("gpon.onu.ident_pad", NULL), "applied") &&
	       str_eq(row("ident_pad", "value"), "space") && str_eq(row("ident_pad", "hex"), "20") &&
	       str_eq(change("gpon.onu.cp_hw_ver_sync", &why), "refused") && strstr(why, "0, 1 or all") && jeq("changes_n", "3"),
	       "persona profile changes: the layout options under the device's own template are unused and say why; a typed "
	       "software version applies (over the device's ME 7 picture); a card identity word the option does not take is refused");
	dump_on(!ok || !jeq("changes_n", "3"));

	ok = prof_doc(b, NULL);
	expect(ok && jeq("shape.from", "module") && jeq("shape.template", "data_1v_8q.ini") && jeq("shape.uni_type", "veip") &&
	       jeq("shape.veip_layout", "prx126") && jeq("shape.pon_slot", "14") && jeq("shape.ip_hosts", "3") &&
	       str_eq(change("gpon.onu.uni_type", NULL), "applied") && str_eq(change("gpon.onu.veip_layout", NULL), "applied") &&
	       str_eq(change("gpon.onu.ip_hosts", NULL), "applied") && str_eq(change("gpon.onu.omcid_version", NULL), "applied") &&
	       str_eq(row("sw_version_0", "from"), "owner") && str_eq(row("sw_version_1", "from"), "owner") &&
	       str_eq(row("sw_version_0", "value"), "V1.0") && str_eq(change("gpon.onu.omci_iop_mask", NULL), "applied") &&
	       str_eq(row("iop_mask", "value"), "16") && str_eq(row("iop_mask", "from"), "owner") &&
	       str_eq(change("gpon.onu.cp_hw_ver_sync", NULL), "applied") && str_eq(row("card_identity", "value"), "1") &&
	       str_eq(change("gpon.onu.omcc_version", &why), "refused") && strstr(why, "OMCC") &&
	       str_eq(row("omcc", "from"), "module") && str_eq(row("omcc", "value"), "160") && jeq("changes_n", "6"),
	       "persona profile changes: the module's VEIP template with prx126 (slot 14), three IP hosts, the software versions, "
	       "an IOP mask and card identity 1 applied; an OMCC version the module does not know refused");
	dump_on(!ok || !jeq("changes_n", "6"));

	ok = prof_doc(c, c_env);
	expect(ok && jeq("name", "fgw6") && jeq("base.by", "identity") && jeq("base.matched.device", "fgw6") &&
	       jeq("shape.from", "owner") && jeq("shape.template", "custom.ini") && jeq("shape.uni_type", "null") &&
	       jeq("shape.ip_hosts", "1") && str_eq(change("gpon.onu.mib_file", NULL), "applied") &&
	       str_eq(change("gpon.onu.uni_type", &why), "unused") && strstr(why, "named") &&
	       str_eq(change("gpon.onu.pon_slot", &why), "refused") && strstr(why, "0 to 255") &&
	       str_eq(change("gpon.onu.omci_iop_mask", NULL), "applied") &&
	       str_eq(row("iop_mask", "value"), "4") && str_eq(row("iop_mask", "from"), "owner") && jeq("accept", "promiscuous") &&
	       str_eq(row("omcc", "value"), "134") && str_eq(fact("device", "sink_classes", NULL), "shape not in force") &&
	       str_eq(fact("device", "router_point", NULL), "shape not in force") &&
	       str_eq(fact("device", "quirks", NULL), "applied") && str_eq(fact("device", "sw_images", NULL), "applied"),
	       "persona profile changes: a named template replaces the SHAPE only (R4) — the base stays in force (its answers, its "
	       "values, its facts), its sinks and router point do not apply; the port type is then unused, a slot out of range "
	       "refused; the boot loader's IOP mask is not read (the option's applies)");
	dump_on(!ok || !jeq("shape.from", "owner"));

	ok = prof_doc(d, NULL);
	expect(ok && str_eq(change("gpon.onu.uni_type", NULL), "same") && str_eq(change("gpon.onu.veip_layout", &why), "unused") &&
	       strstr(why, "veip port type") && str_eq(change("gpon.onu.ip_hosts", NULL), "same") &&
	       str_eq(change("gpon.onu.ident_pad", NULL), "same") && str_eq(row("ident_pad", "from"), "owner") &&
	       str_eq(change("gpon.onu.mib_file", NULL), "same") && str_eq(change("gpon.onu.tm_option", &why), "refused") &&
	       strstr(why, "0, 1 or 2") && jeq("changes_n", "0") && jeq("shape.from", "module") && jeq("shape.uni_type", "pptp"),
	       "persona profile changes: options that say what the module does anyway are the same (no change counted); a VEIP "
	       "layout under the PPTP template is unused; a TM option that is no option value is refused");
	dump_on(!ok || !jeq("changes_n", "0"));
}
OMCID_UTEST(t_persona_profile_changes);

/* ------------------------------------------------------------------------------------------------------------- the keys */
static void t_persona_profile_keys(void)
{
	static const struct tkv sn[] = { { "nSerial", "PTIN0000A001" }, END };
	static const struct tkv by_id[] = { ID("PTIN", "GR141IG"), END };
	static const struct tkv by_name[] = { ID("PTIN", "GR141IG"), { "gpon.onu.persona", "fgw6" }, END };
	static const struct tkv tm0[] = { ID("PTIN", "GR141IG"), { "gpon.onu.tm_option", "0" }, END };
	static const struct tkv ver[] = { ID("PTIN", "GR141IG"), { "gpon.onu.ont_version", "OTHERVERSION" }, END };
	static const struct tkv veip[] = { { "gpon.onu.uni_type", "veip" }, END };
	static const struct tkv slot[] = { { "gpon.onu.pon_slot", "5" }, END };
	static const struct tkv other[] = { ID("ZTEG", "F601"), END };
	static const struct tkv generic[] = { ID("ZTEG", "F601"), { "gpon.onu.persona", "generic" }, END };
	static const struct tkv nodev[] = { ID("HWTC", "HG8010H"), END };
	static const struct tkv sn_zte[] = { { "nSerial", "ZTEG0000D004" }, END };
	char key[20], mkey[20], bkey[20];
	bool ok = prof_doc(by_id, sn);
	strlcpy(key, js("key"), sizeof key);
	strlcpy(mkey, js("model_key"), sizeof mkey);
	strlcpy(bkey, js("base.key"), sizeof bkey);
	expect(ok && strlen(key) == 16 && strlen(mkey) == 16 && strlen(bkey) == 16 && !str_eq(key, mkey) && !str_eq(key, bkey) &&
	       strspn(key, "0123456789abcdef") == 16, "persona profile keys: three keys of 16 hex digits, each its own");
	ok = prof_doc(by_id, sn);
	expect(ok && jeq("key", key) && jeq("model_key", mkey) && jeq("base.key", bkey),
	       "persona profile keys: the same configuration gives the same keys");
	ok = prof_doc(by_name, sn);
	expect(ok && jeq("base.by", "owner") && jeq("key", key) && jeq("model_key", mkey) && jeq("base.key", bkey),
	       "persona profile keys: the same profile chosen by name gives the same keys (who chose is not part of them)");
	ok = prof_doc(tm0, sn);
	expect(ok && !jeq("key", key) && !jeq("model_key", mkey) && jeq("base.key", bkey),
	       "persona profile keys: a model value (the TM option) moves key and model_key; the base's own key stays");
	ok = prof_doc(ver, sn);
	expect(ok && !jeq("key", key) && jeq("model_key", mkey) && jeq("base.key", bkey),
	       "persona profile keys: a label value (the ONT version) moves key alone — model_key is the profile without the "
	       "label values");
	ok = prof_doc(other, sn);
	expect(ok && !jeq("key", key) && !jeq("model_key", mkey) && !jeq("base.key", bkey) && !jeq("base.key", "null"),
	       "persona profile keys: another device, other keys");
	/* a fact in force is part of the keys: the F601's one refusal row — the same presented values and shape with the device
	 * and without it (generic) */
	strlcpy(key, js("key"), sizeof key);
	strlcpy(mkey, js("model_key"), sizeof mkey);
	ok = prof_doc(generic, sn);
	expect(ok && jeq("name", "null") && str_eq(froms(), "oommmmmmmm") && !jeq("key", key) && !jeq("model_key", mkey),
	       "persona profile keys: a fact in force moves them (the F601's refusal row: the same rows with and without the device)");
	/* ... and a name is not: two stacks with no fact in force give one key */
	ok = prof_doc(nodev, sn);
	strlcpy(key, js("key"), sizeof key);
	strlcpy(mkey, js("model_key"), sizeof mkey);
	ok = ok && jeq("stack.name", "broadcom") && prof_doc(nodev, sn_zte);
	expect(ok && jeq("stack.name", "zte") && jeq("key", key) && jeq("model_key", mkey),
	       "persona profile keys: two stacks with no fact in force give one key (a stack's name is no part of it)");
	/* a fact's CONTENT is part of the keys: the same device, the same rows and shape — one more refusal row (two small
	 * libraries that differ in that row alone) */
	{
		static const char *const LIBK = "{\"format\":3,\"devices\":[{\"name\":\"zte_f601\",\"label\":\"ZTE F601\",\"match\":"
			"[{\"vendor_id\":\"ZTEG\",\"equipment_id_prefix\":\"F601\"}],\"refusals\":[{\"class\":247,\"actions\":[\"test\"]}%s]}],"
			"\"stacks\":[]}";
		static char text[2][512];
		const struct omcid_library *l[2];
		u32 nref[2] = { 0, 0 };
		bool same = true;
		snprintf(text[0], sizeof text[0], LIBK, "");
		snprintf(text[1], sizeof text[1], LIBK, ",{\"class\":999,\"actions\":[\"get\"],\"result\":4}");
		for (u32 i = 0; i < 2; i++) {
			l[i] = omcid_test_lib_load(text[i], NULL, NULL, NULL);   /* (THE loader: current until the tests' library is again) */
			ok = l[i] && l[i]->loaded;
			if (ok)
				ok = prof_doc(other, sn_zte) && str_eq(fact("device", "refusals", &nref[i]), "applied") &&
				     jeq("name", "zte_f601") && str_eq(froms(), "oommmmmmmm");
			omcid_test_lib_base();
			if (!l[i] || !l[i]->loaded)
				break;
			if (i == 0) {
				strlcpy(key, js("key"), sizeof key);
				strlcpy(mkey, js("model_key"), sizeof mkey);
				strlcpy(bkey, js("base.key"), sizeof bkey);
			} else {
				same = jeq("key", key) || jeq("model_key", mkey) || jeq("base.key", bkey);
			}
			if (!ok)
				break;
		}
		expect(ok && nref[0] == 1 && nref[1] == 2 && !same,
		       "persona profile keys: a fact's content moves all three (the F601 with one more refusal row, the same rows "
		       "and shape)");
		if (l[0] && !l[0]->loaded)
			SAY("  %s\n", l[0]->error);
		omcid_test_lib_sweep();
	}
	/* no device, no stack, nothing typed: the keys depend on omcid's own defaults alone — pinned, so that the host build and
	 * the unit's (big-endian) give one value. A change of the canonical form moves it: re-pin it WITH that change */
	ok = prof_doc(NULL, NULL);
	strlcpy(key, js("key"), sizeof key);
	strlcpy(mkey, js("model_key"), sizeof mkey);
	expect(ok && jeq("base.key", "null") && str_eq(key, "d21a510dedfb0c5e") && str_eq(mkey, "a82f463328110d02"),
	       "persona profile keys: the module's own profile has the pinned keys (the same on the host and on the unit)");
	if (!str_eq(key, "d21a510dedfb0c5e"))
		SAY("  key %s model_key %s\n", key, mkey);
	ok = prof_doc(veip, NULL);
	expect(ok && !jeq("key", key) && !jeq("model_key", mkey), "persona profile keys: the shape is part of them (another template)");
	ok = prof_doc(slot, NULL);
	expect(ok && !jeq("key", key) && !jeq("model_key", mkey), "persona profile keys: ... and its transforms (a slot)");
}
OMCID_UTEST(t_persona_profile_keys);

/* ------------------------------------------------- facts[].applied IS the accessors' rule (omcid_persona_fact_why's promise) */
static u8 ext_len_of(const struct omcid_ext_len *t, u32 n, u8 action, u8 result, u8 dflt)
{
	for (u32 i = 0; i < n; i++)
		if ((t[i].actions & (1u << action)) && (!t[i].results || (t[i].results & (1u << result))))
			return t[i].len;
	return dflt;
}

static bool id_in(const u16 *a, u32 n, u32 c)
{
	for (u32 i = 0; i < n; i++)
		if (a[i] == c)
			return true;
	return false;
}

static void t_persona_profile_facts_tie(void)
{
	const struct omcid_library *lib = omcid_library_current();
	const struct omcid_profile *was = omcid_profile_get();
	struct omcid_profile keep, p;
	bool had = was != NULL, quirks = true, known = true, policy = true, classes = true, ext = true, held = true;
	u32 pairs = 0;
	if (had)
		keep = *was;
	for (u32 di = 0; di <= lib->ndev; di++)
		for (u32 si = lib->ndev; si <= lib->n; si++) {
			const struct omcid_persona *d = di < lib->ndev ? &lib->p[di] : NULL, *s = si < lib->n ? &lib->p[si] : NULL;
			/* the rules, written here over (d, s) alone — the device as the identity chooses it, no owner's row */
			bool own = d && d->accept != OMCID_PA_DEFAULT;
			const struct omcid_persona *q = d && (d->quirks_set || own) ? d : s && s->quirks_set ? s : NULL;
			const struct omcid_persona *k = d && (d->nknown || d->nabsent) ? d : s && (s->nknown || s->nabsent) ? s : NULL;
			bool read, s_cls;
			u32 bit;
			pairs++;
			omcid_profile_of(&p, d, s, false, NULL);
			omcid_profile_set(&p);
			quirks = quirks && omcid_persona_replaces_policy() == own;
			/* quirks: the persona the rule names is the one whose bits omcid_persona_quirk answers */
			for (u32 i = 0; omcid_library_quirk_word(i, &bit); i++)
				quirks = quirks && omcid_persona_quirk(bit) == (q && (q->quirks & bit) == bit);
			if (s && s->quirks_set)
				quirks = quirks && omcid_prof_on(&p, OMCID_PF_QUIRKS, OMCID_PSRC_STK) == (q == s) &&
					 (q == s || p.why[OMCID_PSRC_STK][OMCID_PF_QUIRKS] == (own ? OMCID_PW_OWN_RULE : OMCID_PW_OWN_FACT));
			if (d && d->quirks_set)
				quirks = quirks && omcid_prof_on(&p, OMCID_PF_QUIRKS, OMCID_PSRC_DEV) && q == d;
			/* the class set: read by the default policy, and under an own rule only through the quirk unknown_class_4 */
			read = !own || (q && (q->quirks & OMCID_PQ_UNKNOWN_CLASS_4));
			for (u32 c = 1; c < 700; c++) {
				bool want = true;
				if (read && k && k->nknown)
					want = id_in(k->known, k->nknown, c) || id_in(k->success, k->nsuccess, c);
				else if (read && k)
					want = !id_in(k->absent, k->nabsent, c);
				known = known && omcid_persona_known((u16)c) == want;
			}
			if (k && k->nknown)
				known = known && omcid_prof_on(&p, OMCID_PF_KNOWN, k == d ? OMCID_PSRC_DEV : OMCID_PSRC_STK) == read;
			if (d && d->nknown && s && s->nknown)
				known = known && !omcid_prof_on(&p, OMCID_PF_KNOWN, OMCID_PSRC_STK) &&
					p.why[OMCID_PSRC_STK][OMCID_PF_KNOWN] == OMCID_PW_OWN_FACT;
			/* refusals: read by the default policy alone */
			if (d && d->nrefusals)
				policy = policy && omcid_prof_on(&p, OMCID_PF_REFUSALS, OMCID_PSRC_DEV) == !own;
			if (s && s->nrefusals)
				policy = policy && omcid_prof_on(&p, OMCID_PF_REFUSALS, OMCID_PSRC_STK) == !own;
			for (u32 i = 0; s && i < s->nrefusals; i++)
				for (u8 a = 0; a < 32; a++)
					if ((s->refusals[i].actions & (1u << a)) && own)
						policy = policy && !omcid_persona_refusal(s->refusals[i].cls, a);
			/* the stack's class facts: the device's entry first; shut out by an own rule */
			s_cls = s && s->nclasses && !own;
			if (s && s->nclasses)
				classes = classes && omcid_prof_on(&p, OMCID_PF_CLASSES, OMCID_PSRC_STK) == s_cls;
			for (u32 i = 0; s && i < s->nclasses; i++) {
				const struct omcid_lib_class *got = omcid_persona_class_fact(s->classes[i].cls.class_id);
				bool dev_has = false;
				for (u32 j = 0; d && j < d->nclasses; j++)
					dev_has = dev_has || d->classes[j].cls.class_id == s->classes[i].cls.class_id;
				if (!dev_has)
					classes = classes && (got == &s->classes[i]) == s_cls;
			}
			if (d && d->nclasses)
				classes = classes && omcid_prof_on(&p, OMCID_PF_CLASSES, OMCID_PSRC_DEV) &&
					  omcid_persona_class_fact(d->classes[0].cls.class_id) == &d->classes[0];
			/* the extended answer lengths: a Set answered 0 takes the length of the table the rule says is in force */
			{
				static const u8 g988_set = 5;   /* G.988's (omcid_persona.c g988_len): the table when no persona states one */
				struct omci_msg m;
				struct omci_rsp r;
				const struct omcid_persona *t = d && (d->next_len || own) ? d : s;
				u8 want = t && t->next_len ? ext_len_of(t->ext_len, t->next_len, OMCI_ACT_SET, 0, 1) : g988_set;
				memset(&m, 0, sizeof m);
				memset(&r, 0, sizeof r);
				m.extended = true;
				m.action = OMCI_ACT_SET;
				r.clen = 1;
				omcid_persona_ext_shape(&m, &r);
				ext = ext && r.clen == want;
			}
			/* R6: what the library holds back for the two (provisional evidence) is stated and not in force */
			for (u32 src = OMCID_PSRC_DEV_HELD; src <= OMCID_PSRC_STK_HELD; src += 2)
				for (u8 kind = 0; kind < OMCID_PF__N; kind++)
					held = held && !omcid_prof_on(&p, kind, src);
			if (s && s->held && s->held->nknown)
				held = held && p.why[OMCID_PSRC_STK_HELD][OMCID_PF_KNOWN] == OMCID_PW_PROVISIONAL;
		}
	omcid_profile_set(had ? &keep : NULL);
	expect(pairs == (lib->ndev + 1) * (lib->n - lib->ndev + 1) && pairs >= 30,
	       "persona profile tie: every shipped device (and none) with every stack (and none)");
	expect(quirks, "persona profile tie: quirks — the persona the rule names is the one omcid_persona_quirk answers from");
	expect(known, "persona profile tie: the class set — the set the rule says is read is omcid_persona_known's");
	expect(policy, "persona profile tie: refusals are in force exactly when the default policy answers");
	expect(classes, "persona profile tie: the stack's class facts are in force exactly when omcid_persona_class_fact gives "
	       "them");
	expect(ext, "persona profile tie: the extended answer lengths in force are omcid_persona_ext_shape's table");
	expect(held, "persona profile tie: a fact the library holds back (provisional) is never in force without the owner's word");
}
OMCID_UTEST(t_persona_profile_facts_tie);

/* --------------------------------------------------------------------------------------------------------- the size */
/* The file /var/run/omci-ng/omcid.json is at most 16 KiB: omcid_main.c doc_write's buffer IS the size its readers take (the
 * monitor's STK_DOC_MAX, omng_line.h OMNG_LINE_DOC_MAX, omci_ngd's NGD_OMCID_DOC_MAX). The library's devices are not in it
 * (library.json holds them), so the member does not grow with the library; what grows it is the owner's rows (changes[]) and
 * the record of a busy session (32 accepted + 16 refused entries). THE WHOLE DOCUMENT is rendered here — the daemon's own
 * renderer (omcid_cfg_render), a full envelope's room left — for every device of the library (the 82 label devices
 * included), and for the largest one with every option of the profile set, every row option full and the record full */
#define DOC_CAP      16384u
#define DOC_ENVELOPE 256u       /* the omci-ng/1 envelope around the omcid section (omng_env_open / _close) + the facts */
#define DOC_FACTS    1024u      /* the low-change facts the section ends with (omcid_api_facts_render: session, mib_state, olt) */
#define DOC_RECORD   5120u      /* a full record: 32 requests answered without being carried out + 16 resource refusals */

static u32 whole_doc(const struct tkv *uci, const struct tkv *env, bool brief)
{
	struct omcid_doc_state st = { .brief = brief, .loaded = 1, .mes = 200 };
	struct omcid_rbjson j;
	strbuf sb;
	if (!prof_doc(uci, env))
		return 0xffffffffu;
	sb_init(&sb, g_doc, sizeof g_doc);
	sb_putc(&sb, '{');
	omcid_cfg_render(omcid_rbjson_init(&j, &sb, false), &g_c, &g_o, &st);
	sb_putc(&sb, '}');
	if (getenv("OMCID_TEST_PROFILE_DUMP"))
		SAY("  DOC %.*s\n", (int)sb.len, g_doc);
	if (sb.overflow || !jv_get(jv_at(g_doc, g_doc + sb.len), "persona", &g_p))
		return 0xffffffffu;
	return (u32)sb.len;
}

static void t_persona_profile_size(void)
{
	static const struct tkv sn[] = { { "nSerial", "ALCL0000C003" }, END };
	static char rows[5][OMCID_CFG_ROWS_TEXT];
	static struct tkv big[] = { ID("ALCL", "G-010G-R"), { "gpon.onu.ont_version", "3FE49165BDAA" },
				    { "gpon.onu.omcid_version", "3FE49717AOCK38" },
				    { "gpon.onu.omcid_version2", "3FE49717AOCK37" }, { "gpon.onu.omcc_version", "160" },
				    { "gpon.onu.tm_option", "2" }, { "gpon.onu.ident_pad", "nul" },
				    { "gpon.onu.cp_hw_ver_sync", "1" }, { "gpon.onu.omci_iop_mask", "0" },
				    { "gpon.onu.uni_type", "pptp" }, { "gpon.onu.veip_layout", "stock" },
				    { "gpon.onu.pon_slot", "1" }, { "gpon.onu.ip_hosts", "1" },
				    { "gpon.onu.persona_stack", "cig" }, { "gpon.onu.persona_accept", "default" },
				    { "gpon.onu.persona_dying_gasp", "1" },
				    { "gpon.onu.persona_quirk", rows[OMNG_PROW_QUIRK] }, { "gpon.onu.persona_answer", rows[OMNG_PROW_ANSWER] },
				    { "gpon.onu.persona_attr", rows[OMNG_PROW_ATTR] }, { "gpon.onu.persona_class", rows[OMNG_PROW_CLASS] },
				    { "gpon.onu.persona_fact", rows[OMNG_PROW_FACT] }, END };
	const struct omcid_library *lib = omcid_library_current();
	const char *const *w;
	strbuf sb;
	u32 worst = 0, n, nlabel = 0, full;
	bool ok = true;
	for (u32 i = 0; i < lib->ndev; i++) {
		const struct tkv u[] = { { "gpon.onu.persona", lib->p[i].name }, END };
		n = whole_doc(u, sn, false);
		ok = ok && n != 0xffffffffu;
		worst = n != 0xffffffffu && n > worst ? n : worst;
		nlabel += !lib->p[i].nids && !lib->p[i].mib;
	}
	expect(ok && nlabel >= 82 && worst + DOC_RECORD + DOC_ENVELOPE + DOC_FACTS <= DOC_CAP,
	       "persona profile size: the document of every device of the library, the label devices loaded, fits the file's "
	       "16 KiB with a full record beside it (the library's devices are not in it)");
	SAY("  persona profile size: the largest document of a device chosen with nothing else set: %u bytes\n", (unsigned)worst);
	/* every option set, every row option FULL (the longest rows the grammar takes), the record full */
	sb_init(&sb, rows[OMNG_PROW_ANSWER], sizeof rows[0]);
	for (u32 i = 0; i < 32; i++)
		sb_printf(&sb, "%s%u.get_current_data.%u=9", i ? " " : "", 65000u + i, 65000u + i);
	sb_init(&sb, rows[OMNG_PROW_ATTR], sizeof rows[0]);
	for (u32 i = 0; i < 32; i++)
		sb_printf(&sb, "%s%u.%u=present", i ? " " : "", 65000u + i, 16u);
	sb_init(&sb, rows[OMNG_PROW_CLASS], sizeof rows[0]);
	for (u32 i = 0; i < 32; i++)
		sb_printf(&sb, "%s%u=present", i ? " " : "", 65000u + i);
	sb_init(&sb, rows[OMNG_PROW_QUIRK], sizeof rows[0]);
	n = 0;
	for (w = omng_prow_quirk_words(); *w; w++, n++)
		sb_printf(&sb, "%s+%s", n ? " " : "", *w);
	for (w = omng_prow_quirk_words(); *w && n < 16; w++, n++)
		sb_printf(&sb, " -%s", *w);
	sb_init(&sb, rows[OMNG_PROW_FACT], sizeof rows[0]);
	n = 0;
	for (w = omng_prow_fact_words(); *w && n < 16; w++, n++)
		sb_printf(&sb, "%s+device.%s", n ? " " : "", *w);
	for (w = omng_prow_fact_words(); *w && n < 16; w++, n++)
		sb_printf(&sb, " -stack.%s", *w);
	{
		/* the record at its bounds: 32 requests answered without being carried out, 16 resource refusals */
		struct omci_msg m;
		omcid_test_persona_set(NULL);
		memset(&m, 0, sizeof m);
		for (u32 i = 0; i < OMCID_PERSONA_NOTES; i++) {
			m.class_id = (u16)(65000u + i);
			m.instance = (u16)(65000u + i);
			m.action = OMCI_ACT_GET_CURRENT;
			omcid_persona_note(&m, 9);
		}
	}
	full = whole_doc(big, sn, false);
	expect(full != 0xffffffffu && full > DOC_CAP && jcount("changes") >= 128 && jeq("changes_more", "0"),
	       "persona profile size: every option of the profile set, every row option full and the record full: the FULL "
	       "document (what `status` answers) lists every row — and is larger than the file");
	n = full;
	full = whole_doc(big, sn, true);
	expect(full != 0xffffffffu && full + DOC_ENVELOPE + DOC_FACTS + 1920u <= DOC_CAP && jcount("changes") <= 17 &&
	       jeq("changes_more", "128") && js("changes_n")[0] && !jeq("changes_n", "0"),
	       "persona profile size: ... its BRIEF form — the scalar options listed, the 128 row items counted (changes_more), "
	       "changes_n still counting every applied one — fits the file's 16 KiB (16 resource refusals' room left too)");
	SAY("  persona profile size: the fullest document: %u bytes full, %u bytes brief (cap %u)\n", (unsigned)n, (unsigned)full,
	    DOC_CAP);
	expect(jeq("v", "2") && jcount("presented") == 10 && jeq("rule", "") && jeq("devices", "") && jeq("chosen_by", "") &&
	       jeq("not_applied", "") && jeq("serial", "") && jeq("ignored", "") && jeq("layouts", "") && jeq("provisional", "") &&
	       jeq("template", "") && jeq("evidence_v2", "") && jeq("why", ""),
	       "persona profile size: the member is version 2 alone — no version-1 member is left");
	omcid_persona_record_reset();
}
OMCID_UTEST(t_persona_profile_size);

/* ------------------------------------------------------------------------- W1230: THE DRAFT (the profile builder's preview) */
#include "../common/omng_draft.h"
#include "omcid_asked.h"

static struct omng_draft g_dr;
static struct omcid_cfg g_dc;
static struct omcid_opts g_do;
static char g_ddoc[32768];
static u32 g_ddoc_len;

/* the draft's document: the draft over the base table, with the serial's maker code the base resolves to (as the daemon
 * passes the running configuration's). false = the draft refused or the resolve refused it (why) */
static bool draft_doc(const struct tkv *uci, const struct tkv *env, const char *json, char *why, u32 cap)
{
	struct omcid_cfg_io io = { NULL, t_uci, t_env, t_file, NULL };
	char prefix[5];
	char *argv[OMCID_CFG_ARGV_MAX + 1];
	struct omcid_rbjson j;
	strbuf sb;
	if (!prof_doc(uci, env))
		return false;
	strlcpy(prefix, g_c.serial_prefix, sizeof prefix);
	if (omng_draft_parse(json, (u32)strlen(json), &g_dr, why, cap) != 0)
		return false;
	g_uci = uci;
	g_env = NULL;   /* the draft resolve reads no credential: the serial's maker code is the caller's */
	if (omcid_cfg_resolve_draft(&g_dc, 0, &io, &g_dr, prefix, why, cap) != 0)
		return false;
	argv[0] = (char *)"omcid";
	for (int i = 0; i < g_dc.argc; i++)
		argv[i + 1] = (char *)g_dc.argv[i];
	if (omcid_opts_parse(&g_do, g_dc.argc + 1, argv, NULL))
		return false;
	sb_init(&sb, g_ddoc, sizeof g_ddoc);
	sb_putc(&sb, '{');
	omcid_profile_render(omcid_rbjson_init(&j, &sb, false), &g_dc, &g_do, false);
	sb_putc(&sb, '}');
	g_ddoc_len = (u32)sb.len;
	return !sb.overflow;
}

/* the base table with the draft's options applied as a Save would (set, or removed when unset) */
static struct tkv g_merged[96];
static const struct tkv *merged(const struct tkv *base, const struct omng_draft *d)
{
	u32 n = 0;
	for (const struct tkv *p = base; p->k && n + 1 < ARRAY_LEN(g_merged); p++)
		if (!omng_draft_find(d, p->k))
			g_merged[n++] = *p;
	for (u32 i = 0; i < d->n && n + 1 < ARRAY_LEN(g_merged); i++)
		if (d->kv[i].val[0])
			g_merged[n++] = (struct tkv){ d->kv[i].key, d->kv[i].val };
	g_merged[n] = (struct tkv)END;
	return g_merged;
}

/* resolve(draft over base) == resolve(base with the draft saved): the two `persona` documents byte for byte */
static bool draft_same(const char *what, const struct tkv *base, const struct tkv *env, const char *json)
{
	static struct omng_draft d2;
	char why[200] = "", t[240];
	bool ok = draft_doc(base, env, json, why, sizeof why);
	if (ok) {
		(void)omng_draft_parse(json, (u32)strlen(json), &d2, NULL, 0);
		ok = prof_doc(merged(base, &d2), env) && g_doc_len == g_ddoc_len && !memcmp(g_doc, g_ddoc, g_doc_len);
		if (!ok)
			SAY("  saved:  %.*s\n  draft:  %.*s\n", (int)g_doc_len, g_doc, (int)g_ddoc_len, g_ddoc);
	} else {
		SAY("  persona profile draft (%s): refused: %s\n", what, why);
	}
	snprintf(t, sizeof t, "persona profile draft: %s — the draft resolves to the document the same options SAVED resolve to", what);
	expect(ok, t);
	return ok;
}

static void t_persona_profile_draft(void)
{
	static const struct tkv sn[] = { { "nSerial", "PTIN0000A001" }, END };
	static const struct tkv fgw6[] = { ID("PTIN", "GR141IG"), { "gpon.onu.persona_quirk", "+unknown_class_4" },
					   { "gpon.onu.omcc_version", "160" }, { "gpon.onu.ont_version", "MYVERSION" }, END };
	static const struct tkv plain[] = { ID("ABCD", "MY-EQUIP"), END };
	static const char words_json[] = "{\"gpon.onu.tm_option\":\"2\",\"gpon.onu.persona_stack\":\"\",\"gpon.onu.persona_answer\":"
					 "[\"84.set=0\",\"257.get.0=6\"]}";
	char why[200], vend[160], buf[512];
	const char *w[16];
	int nw;
	u32 ok = 0;
	ok += draft_same("an empty draft", fgw6, sn, "{}");
	ok += draft_same("a base by name, two answer rows, a traffic management option", fgw6, sn,
			 "{\"gpon.onu.persona\":\"fgw6\",\"gpon.onu.persona_answer\":[\"84.set.65535=0\",\"65530.get=0\"],"
			 "\"gpon.onu.tm_option\":\"2\"}");
	ok += draft_same("two options unset (a list and a scalar)", fgw6, sn,
			 "{\"gpon.onu.persona_quirk\":[],\"gpon.onu.omcc_version\":\"\"}");
	ok += draft_same("a value the profile refuses (it is named, as when saved)", fgw6, sn,
			 "{\"gpon.onu.persona_accept\":\"banana\",\"gpon.onu.persona_class\":\"99999=absent 336=absent\"}");
	ok += draft_same("a list as one text, blanks around and between", fgw6, sn,
			 "{\"gpon.onu.persona_quirk\":\"  +unknown_class_4   -cp_type_any \"}");
	ok += draft_same("a stack chosen and a fact set aside over a plain identity", plain, sn,
			 "{\"gpon.onu.persona_stack\":\"huawei\",\"gpon.onu.persona_fact\":[\"-stack.refusals\"],"
			 "\"gpon.onu.uni_type\":\"veip\",\"gpon.onu.ip_hosts\":\"3\"}");
	ok += draft_same("the label values typed", plain, sn,
			 "{\"gpon.onu.vendor_id\":\"PTIN\",\"gpon.onu.equipment_id\":\"GR141IG\",\"gpon.onu.ident_pad\":\"space\"}");
	expect(ok == 7, "persona profile draft: every draft above resolves as saved");
	/* THE ANSWER (omcid_profile_draft_render): same / checks / the reload's plan / persona / suggest, against the base in force */
	{
		static struct omcid_cfg now;
		static struct omcid_opts now_o;
		static char ans[65536];
		struct omcid_rbjson j;
		struct jv doc, v;
		strbuf sb;
		bool good = prof_doc(fgw6, sn);
		omcid_cfg_copy(&now, &g_c);
		now_o = g_o;
		good = good && draft_doc(fgw6, sn, "{\"gpon.onu.tm_option\":\"2\",\"gpon.onu.persona_answer\":[\"65530.get=0\"],"
					 "\"gpon.onu.persona_accept\":\"banana\"}", why, sizeof why);
		sb_init(&sb, ans, sizeof ans);
		sb_putc(&sb, '{');
		if (good)
			omcid_profile_draft_render(omcid_rbjson_init(&j, &sb, false), &now, &now_o, &g_dc, &g_do, &g_dr);
		sb_putc(&sb, '}');
		good = good && !sb.overflow && jv_strict(ans, (u32)sb.len, 16, true, &doc);
		expect(good && jv_get(doc, "ok", &v) && jv_is(v, 't') && jv_get(doc, "same", &v) && jv_is(v, 'f') &&
		       jv_get(doc, "persona.v", &v) && jv_get(doc, "suggest", &v) && jv_get(doc, "suggest_more", &v),
		       "persona profile draft: the answer — ok, not the same as in force, the version-2 document, the suggestions");
		expect(good && jv_get(doc, "checks", &v) && jv_count(v) == 3 && jv_get(doc, "checks.0.uci", &v) &&
		       strstr(ans, "\"uci\":\"gpon.onu.persona_accept\",\"ok\":false") &&
		       strstr(ans, "\"uci\":\"gpon.onu.tm_option\",\"ok\":true,\"why\":null"),
		       "persona profile draft: checks — THE validator's verdict per option of the draft (the refused answer rule named)");
		expect(good && strstr(ans, "\"plan\":{\"reregister\":[\"tm_option\"],\"live\":[\"persona_answer\"],\"refused\":["),
		       "persona profile draft: plan — the reload's own plan: the traffic management option re-registers, the answer row "
		       "applies at once");
		if (!good)
			SAY("  %.*s\n", (int)sb.len, ans);
		good = prof_doc(fgw6, sn) && draft_doc(fgw6, sn, "{}", why, sizeof why);
		sb_init(&sb, ans, sizeof ans);
		sb_putc(&sb, '{');
		if (good)
			omcid_profile_draft_render(omcid_rbjson_init(&j, &sb, false), &now, &now_o, &g_dc, &g_do, &g_dr);
		sb_putc(&sb, '}');
		expect(good && strstr(ans, "\"same\":true") && strstr(ans, "\"plan\":{\"reregister\":[],\"live\":[],\"refused\":[]}"),
		       "persona profile draft: an empty draft is the profile in force — same, and a plan with nothing to do");
	}
	/* a value longer than the field omcid reads it into would be CUT: refused, naming the option — never resolved */
	memset(vend, 'A', 120);
	vend[120] = 0;
	snprintf(buf, sizeof buf, "{\"gpon.onu.vendor_id\":\"%s\"}", vend);
	why[0] = 0;
	expect(!draft_doc(plain, sn, buf, why, sizeof why) && strstr(why, "gpon.onu.vendor_id") && strstr(why, "at most"),
	       "persona profile draft: a value longer than omcid's field is refused naming the option, never cut");
	/* THE draft reader's refusals: an option outside the identity, twice, a list for a scalar, too many items, a blank in an
	 * item, a control character, a number, no object */
	{
		static const char *const bad[][2] = {
			{ "{\"gpon.onu.nSerial\":\"PTIN0000A001\"}", "gpon.onu.nSerial is not an option of the identity" },
			{ "{\"gpon.onu.uvlan\":\"10\"}", "gpon.onu.uvlan is not an option of the identity" },
			{ "{\"gpon.onu.persona\":\"a\",\"gpon.onu.persona\":\"b\"}", "given twice" },
			{ "{\"gpon.onu.tm_option\":[\"1\"]}", "takes one value, not a list" },
			{ "{\"gpon.onu.persona_quirk\":[\"+a\",\"+b\",\"+c\",\"+d\",\"+e\",\"+f\",\"+g\",\"+h\",\"+i\",\"+j\",\"+k\",\"+l\","
			  "\"+m\",\"+n\",\"+o\",\"+p\",\"+q\"]}", "at most 16 items" },
			{ "{\"gpon.onu.persona_answer\":[\"84.set =0\"]}", "empty or holds a blank" },
			{ "{\"gpon.onu.ont_version\":\"V1\\u0001\"}", "control character" },
			{ "{\"gpon.onu.tm_option\":2}", "the value is a text" },
			{ "[1]", "not one JSON object" },
		};
		u32 good = 0;
		for (u32 i = 0; i < ARRAY_LEN(bad); i++) {
			why[0] = 0;
			if (omng_draft_parse(bad[i][0], (u32)strlen(bad[i][0]), &g_dr, why, sizeof why) == -1 && strstr(why, bad[i][1]) &&
			    g_dr.n == 0)
				good++;
			else
				SAY("  persona profile draft: %s -> %s\n", bad[i][0], why);
		}
		expect(good == ARRAY_LEN(bad), "persona profile draft: the reader refuses an option outside the identity, one given twice, "
		       "a list for a scalar, a list over its maximum, a blank inside an item, a control character, a value that is no text");
	}
	expect(omng_draft_olt_keys() <= OMNG_DRAFT_KEYS && omng_draft_olt_keys() >= 20u,
	       "persona profile draft: every identity option of the registry fits one draft");
	/* the journal's words: a scalar, an unset option, a list item by item */
	nw = omng_draft_parse(words_json, (u32)strlen(words_json), &g_dr, why, sizeof why) == 0 ?
	     omng_draft_words(&g_dr, buf, sizeof buf, w, ARRAY_LEN(w)) : -1;
	expect(nw == 5 && str_eq(w[0], "uci:gpon.onu.tm_option=2") && str_eq(w[1], "uci:gpon.onu.persona_stack=") &&
	       str_eq(w[2], "uci:gpon.onu.persona_answer=") && str_eq(w[3], "uci:gpon.onu.persona_answer+=84.set=0") &&
	       str_eq(w[4], "uci:gpon.onu.persona_answer+=257.get.0=6"),
	       "persona profile draft: the journal's words — a scalar set, an option unset, a list emptied then item by item");
}
OMCID_UTEST(t_persona_profile_draft);

/* ------------------------------------------------------------------- W1230: THE SUGGESTED ANSWERS (the builder's "From this line") */
static void ask(u16 cls, u8 action, u16 inst, u8 result, u8 own, bool served)
{
	struct omcid_asked_obs o;
	memset(&o, 0, sizeof o);
	o.cls = cls;
	o.action = action;
	o.inst = inst;
	o.result = result;
	o.own = own;
	o.served = served;
	o.cause = OMCID_RES_NONE;
	omcid_asked_note(&o);
}

static char g_sdoc[16384];
static struct jv g_sug;
/* the suggestions of the profile the table resolves to (g_c, prof_doc's) */
static u32 suggest_of(const struct tkv *uci, const struct tkv *env)
{
	struct omcid_rbjson j;
	strbuf sb;
	struct jv doc;
	g_sug = (struct jv){ NULL, 0 };
	if (!prof_doc(uci, env))
		return 0xffffffffu;
	sb_init(&sb, g_sdoc, sizeof g_sdoc);
	sb_putc(&sb, '{');
	omcid_profile_suggest_render(omcid_rbjson_init(&j, &sb, false), &g_c.prof);
	sb_putc(&sb, '}');
	if (sb.overflow || !jv_strict(g_sdoc, (u32)sb.len, 8, true, &doc) || !jv_get(doc, "suggest", &g_sug) || !jv_is(g_sug, '['))
		return 0xffffffffu;
	return jv_count(g_sug);
}
/* member m of the suggestion whose row is `row` ("" = no such suggestion; "null" = null) */
static const char *sug(const char *row, const char *m)
{
	static char out[4][96];
	static u32 at;
	char *o = out[at++ % 4u];
	struct jit it;
	struct jv x, v;
	o[0] = 0;
	if (!g_sug.n || !jit_start(g_sug, &it))
		return o;
	while (jit_next(&it, NULL, &x)) {
		char r[40];
		if (!jv_get_str(x, "row", r, sizeof r) || !str_eq(r, row))
			continue;
		if (!jv_get(x, m, &v))
			return o;
		if (jv_is(v, '"'))
			(void)jv_str(v, o, 96);
		else
			snprintf(o, 96, "%.*s", (int)(v.n < 95u ? v.n : 95u), v.p);
		return o;
	}
	return o;
}

static void t_persona_profile_suggest(void)
{
	static const struct tkv sn[] = { { "nSerial", "PTIN0000A001" }, END };
	/* the GR241 by name, its fixed answers SET ASIDE: the library states 84.set.65535=0 for it, not in force */
	static const struct tkv aside[] = { ID("PTIN", "GR241AG"), { "gpon.onu.persona", "gr241" },
					    { "gpon.onu.persona_fact", "-device.fixed_answers" }, END };
	/* ... in force (chosen by name: the pick is the consent) and an owner's row answering ME 65530's Get */
	static const struct tkv inforce[] = { ID("PTIN", "GR241AG"), { "gpon.onu.persona", "gr241" },
					      { "gpon.onu.persona_answer", "65530.get=0" }, END };
	u32 n;
	char first[40] = "";
	omcid_asked_reset();
	ask(84, OMCI_ACT_SET, 65535, OMCI_MR_PARAM_ERR, OMCI_MR_PARAM_ERR, false);      /* refused; the library has an answer */
	ask(65530, OMCI_ACT_GET, 0, OMCI_MR_UNKNOWN_ME, OMCI_MR_UNKNOWN_ME, false);     /* refused; nothing in the library */
	ask(2, OMCI_ACT_MIB_RESET, 0, OMCI_MR_OK, OMCI_MR_OK, false);                   /* ... and the OLT reset the MIB after it */
	ask(65400, OMCI_ACT_SET, 1, OMCI_MR_OK, OMCI_MR_UNKNOWN_ME, true);              /* kept: the module's own path said 4 */
	ask(65401, OMCI_ACT_GET, 2, OMCI_MR_OK, OMCI_MR_OK, true);                      /* kept, and nothing to offer */
	ask(256, OMCI_ACT_GET, 0, OMCI_MR_OK, OMCI_MR_OK, false);                       /* carried out */
	ask(84, OMCI_ACT_SET, 65535, OMCI_MR_PARAM_ERR, OMCI_MR_PARAM_ERR, false);      /* again: one row, n 2 (asked more often
											 * than 65530, which the OLT reset after) */
	n = suggest_of(aside, sn);
	if (g_sug.n) {
		struct jit it;
		struct jv x;
		if (jit_start(g_sug, &it) && jit_next(&it, NULL, &x))
			(void)jv_get_str(x, "row", first, sizeof first);
	}
	expect(n == 3 && str_eq(first, "65530.get.0=0"),
	       "persona profile suggest: three requests to answer — the one the OLT reset the MIB after first; nothing for a request "
	       "carried out, or kept with no refusal behind it");
	expect(str_eq(sug("65530.get.0=0", "answer"), "refused") && str_eq(sug("65530.get.0=0", "evidence"), "null") &&
	       str_eq(sug("65530.get.0=0", "source"), "null") && str_eq(sug("65530.get.0=0", "n"), "1") &&
	       str_eq(sug("84.set.65535=0", "n"), "2") &&
	       str_eq(sug("65530.get.0=0", "reset"), "1") && str_eq(sug("65530.get.0=0", "inst"), "0"),
	       "persona profile suggest: a refusal with no evidence is offered as done (0), its evidence null, how often and the OLT's "
	       "reaction counted");
	expect(str_eq(sug("84.set.65535=0", "evidence"), "provisional") && str_eq(sug("84.set.65535=0", "source"), "device") &&
	       sug("84.set.65535=0", "not_in_force")[0] && !str_eq(sug("84.set.65535=0", "not_in_force"), "null"),
	       "persona profile suggest: the library's own answer, set aside, is offered with its evidence and why it is not in force");
	expect(str_eq(sug("65400.set.1=4", "answer"), "kept") && str_eq(sug("65400.set.1=4", "evidence"), "null"),
	       "persona profile suggest: a request kept without effect is offered as the refusal the module's own path gave");
	n = suggest_of(inforce, sn);
	expect(n == 1 && sug("84.set.65535=0", "row")[0] == 0 && sug("65530.get.0=0", "row")[0] == 0 &&
	       str_eq(sug("65400.set.1=4", "row"), "65400.set.1=4"),
	       "persona profile suggest: nothing for a request the stock ONT's fact in force answers, or an owner's row answers");
	/* a refusal the stock ONT documents, in force (the Huawei stack's refusal of ME 350's Create, an HWTC serial): the module
	 * refuses as the stock ONT does — nothing offered; that refusal set aside: offered with the stack's evidence */
	{
		static const struct tkv hw[] = { { "nSerial", "HWTC0000B002" }, END };
		static const struct tkv hw_on[] = { ID("HWTC", "HG8010H"), END };
		static const struct tkv hw_aside[] = { ID("HWTC", "HG8010H"), { "gpon.onu.persona_fact", "-stack.refusals" }, END };
		omcid_asked_reset();
		ask(350, OMCI_ACT_CREATE, 1, OMCI_MR_NOT_SUPPORTED, OMCI_MR_NOT_SUPPORTED, false);
		n = suggest_of(hw_on, hw);
		expect(n == 0, "persona profile suggest: nothing for a refusal the stock ONT documents and the module applies (it "
		       "refuses too)");
		n = suggest_of(hw_aside, hw);
		expect(n == 1 && str_eq(sug("350.create.1=2", "evidence"), "maker") && str_eq(sug("350.create.1=2", "source"), "stack"),
		       "persona profile suggest: that refusal set aside is offered as the stock ONT's own answer, with the stack's evidence");
	}
	omcid_asked_reset();
	n = suggest_of(aside, sn);
	expect(n == 0, "persona profile suggest: an empty ledger offers nothing");
}
OMCID_UTEST(t_persona_profile_suggest);
