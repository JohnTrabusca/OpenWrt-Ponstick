/* SPDX-License-Identifier: GPL-2.0-only */
/* keys_test.c — THE option validator (src/common/gpon_keys.c gk_check) and the registry's format table (W1023).
 *
 *   keys_test [SHIPPED_CONFIG_DIR]
 *
 * R  the registry: every GPON_KEYS row has exactly one GPON_KEY_FORM row and the reverse; every meaning is set; an enum names
 *    its values; every row has a form spec for programs (gk_form_spec, W1025: one word); every bring-up default (def) passes
 *    its own validator
 * V  per kind: the values a reader takes are accepted, the ones it would refuse are refused, with a plain reason naming the
 *    option — the W1020 / W1022 cases among them (rogue repeat 4, uvlan banana / 99999, a 17th tvlan pair)
 * L  (W1189) the stack option against the installed library's stacks, and `omcid --library-names`' answer read into both lists
 *    (devices and stacks) — or, for any answer it cannot read whole, into none
 * P  (W1189) the five row lists: every item through THE row grammar (src/common/omng_prof_rows.h), one space between items (a C
 *    reader's view of a list), the item count, the form for programs (prow:KIND:MAX[:WORDS]) and the format in words; the
 *    retired gpon.onu.mod_omcid unknown to the registry
 * S  a credential's refusal never carries its value (the PLOAM password)
 * D  (with SHIPPED_CONFIG_DIR = gpon-stack-config's files/etc/config) every option of the shipped configuration that has a row
 *    passes the validator, and every row with a bring-up default has that value in the shipped file
 * rc 0 pass · 1 a check failed · 2 usage / a file missing. */
#include "../../common/gpon_keys.h"
#include "../../common/omng_prof_rows.h"
#include "base/base.h"
#include "str/str.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned g_n, g_fail;

static void check(bool c, const char *what)
{
	g_n++;
	if (!c) {
		g_fail++;
		printf("FAIL %s\n", what);
	}
}

static const char *g_fmt;
static const char *get_fmt(void *u, const char *key)
{
	(void)u;
	return !strcmp(key, "gpon.onu.ploam_password_fmt") ? g_fmt : NULL;
}

static int ck(const char *key, const char *value, char *why, size_t cap)
{
	return gk_check(key, value, get_fmt, NULL, why, cap);
}

static void accept(const char *key, const char *value)
{
	char why[320], t[512];
	int r = ck(key, value, why, sizeof why);
	snprintf(t, sizeof t, "V %s = \"%s\" accepted (%s)", key, value, why);
	check(r == GK_OK, t);
}

static void refuse(const char *key, const char *value, const char *want)
{
	char why[320], t[700];
	int r = ck(key, value, why, sizeof why);
	snprintf(t, sizeof t, "V %s = \"%s\" refused, the reason names the option and \"%s\" (got %d: %s)", key, value,
		 want ? want : "", r, why);
	check(r == GK_REFUSED && !strncmp(why, key, strlen(key)) && (!want || strstr(why, want)), t);
}

static void registry(void)
{
	char t[256];
	for (u32 i = 0; i < GPON_KEYS_N; i++) {
		u32 n = 0;
		for (u32 k = 0; k < GPON_KEY_FORM_N; k++)
			n += !strcmp(GPON_KEY_FORM[k].key, GPON_KEYS[i].key);
		snprintf(t, sizeof t, "R %s: one GPON_KEY_FORM row (%u)", GPON_KEYS[i].key, n);
		check(n == 1, t);
	}
	for (u32 k = 0; k < GPON_KEY_FORM_N; k++) {
		const struct gpon_key_form *f = &GPON_KEY_FORM[k];
		bool row = false;
		for (u32 i = 0; i < GPON_KEYS_N; i++)
			row = row || !strcmp(GPON_KEYS[i].key, f->key);
		snprintf(t, sizeof t, "R %s: a GPON_KEYS row", f->key);
		check(row, t);
		snprintf(t, sizeof t, "R %s: a meaning", f->key);
		check(f->meaning && strlen(f->meaning) > 10, t);
		{
			char sp[1024];  /* W1025: the form a program reads (`config_onu keys`, LuCI's validators) — one per row, no tab */
			gk_form_spec(f, sp, sizeof sp);
			snprintf(t, sizeof t, "R %s: a form spec for programs (\"%s\")", f->key, sp);
			check(sp[0] && !strchr(sp, '\t') && !strchr(sp, ' '), t);
		}
		if (f->kind == GKF_ENUM) {
			snprintf(t, sizeof t, "R %s: an enum names its values", f->key);
			check(f->arg && *f->arg, t);
		}
		if (f->def) {
			char why[320];
			snprintf(t, sizeof t, "R %s: its default \"%s\" passes its own validator", f->key, f->def);
			check(gk_check(f->key, f->def, NULL, NULL, why, sizeof why) == GK_OK, t);
		}
	}
	char why[320];
	check(gk_check("gpon.onu.no_such_option", "1", NULL, NULL, why, sizeof why) == GK_UNKNOWN && strstr(why, "registry"),
	      "R an unknown option is UNKNOWN, said");
	check(gk_check("gpon.ploam.ploam_timeout_1", "", NULL, NULL, why, sizeof why) == GK_OK, "R empty = the default: accepted");
}

/* W1189 §1.3 / §2 G9: the stack option (GKF_PSTACK) and `omcid --library-names` (gk_library_names_set: both lists at once) */
static void library(void)
{
	char sp[512], fm[512];
	check(gk_library_names_set(NULL) == false && !gk_persona_devices() && !gk_persona_stacks(), "L no answer: none known");
	accept("gpon.onu.persona_stack", "");
	refuse("gpon.onu.persona_stack", "huawei", "no persona library could be read");
	gk_form_spec(gk_form("gpon.onu.persona_stack"), sp, sizeof sp);
	check(!strcmp(sp, "pstack:"), "L no library -> the form pstack: (only empty)");
	check(gk_library_names_set("d fgw6\ns huawei\nd x_myont\ns broadcom\nd zte_f601\ns cig"),
	      "L the loader's answer: devices and stacks, interleaved");
	check(gk_persona_devices() && !strcmp(gk_persona_devices(), "fgw6|x_myont|zte_f601") && gk_persona_stacks() &&
	      !strcmp(gk_persona_stacks(), "huawei|broadcom|cig"), "L the two lists, each in the loader's order");
	accept("gpon.onu.persona", "x_myont");
	accept("gpon.onu.persona_stack", "broadcom");
	accept("gpon.onu.persona_stack", "");
	refuse("gpon.onu.persona_stack", "ptin", "a stack of the persona library: huawei, broadcom, cig");
	refuse("gpon.onu.persona_stack", "fgw6", NULL);
	refuse("gpon.onu.persona_stack", "auto", NULL);
	refuse("gpon.onu.persona_stack", "Huawei", NULL);
	refuse("gpon.onu.persona_stack", "huawei ", NULL);
	refuse("gpon.onu.persona", "huawei", NULL);
	gk_form_spec(gk_form("gpon.onu.persona_stack"), sp, sizeof sp);
	check(!strcmp(sp, "pstack:huawei|broadcom|cig"), "L the form names the library's stacks");
	gk_form_spec(gk_form("gpon.onu.persona"), sp, sizeof sp);
	check(!strcmp(sp, "enum:auto|generic|fgw6|x_myont|zte_f601"), "L the device form names the local profile too");
	gk_format_text(gk_form("gpon.onu.persona_stack"), fm, sizeof fm);
	check(strstr(fm, "huawei, broadcom, cig") != NULL, "L the stack format in words names them");
	check(gk_library_names_set("d fgw6\n") && gk_persona_stacks() && !gk_persona_stacks()[0],
	      "L a trailing newline is no line; a library with no stack is an empty list");
	refuse("gpon.onu.persona_stack", "huawei", "has no stack");
	/* a line of another shape, a name the rule refuses, a list that does not fit: NOTHING kept (never half a library) */
	static const char *const bad[] = { "d fgw6\nx huawei", "d fgw6\ns", "d  fgw6", "dfgw6", "d Fgw6", "s auto", "d fgw6\n\ns cig",
					   "d a_name_of_twenty_five_chr", "d fgw6\r\ns cig", "d fgw6 extra" };
	for (u32 i = 0; i < ARRAY_LEN(bad); i++) {
		char t[160];
		(void)gk_library_names_set("d keep\ns keep");
		snprintf(t, sizeof t, "L a bad answer (case %u) is refused and both lists cleared", i);
		check(!gk_library_names_set(bad[i]) && !gk_persona_devices() && !gk_persona_stacks(), t);
	}
	{
		static char big[GK_LIBRARY_NAMES_MAX * 2];
		strbuf sb;
		sb_init(&sb, big, sizeof big);
		for (u32 i = 0; i < 210; i++)
			sb_printf(&sb, "d dev_%020u\n", i);
		check(sb_ok(&sb) && !gk_library_names_set(big) && !gk_persona_devices(), "L more devices than the list holds: refused");
		sb_init(&sb, big, sizeof big);
		for (u32 i = 0; i < 196; i++)
			sb_printf(&sb, "d dev_%020u\n", i);
		for (u32 i = 0; i < 64; i++)
			sb_printf(&sb, "s stk_%020u\n", i);
		check(sb_ok(&sb) && sb.len <= GK_LIBRARY_NAMES_MAX && gk_library_names_set(big),
		      "L the library's caps (196 devices, 64 stacks of 24 characters) fit the lists and the answer buffer");
	}
	(void)gk_library_names_set(NULL);
}

static bool prow_eq(const struct omng_prow *a, const struct omng_prow *b)
{
	return a->kind == b->kind && a->on == b->on && a->any_inst == b->any_inst && a->action == b->action &&
	       a->result == b->result && a->attr == b->attr && a->access == b->access && a->word == b->word &&
	       a->scope == b->scope && a->cls == b->cls && a->inst == b->inst;
}

/* W1189 §1.3: the five row lists (GKF_PROW) — every item through THE row grammar (omng_prof_rows.h), the item count, the
 * one-space form of a C reader, the form for programs and the format in words */
static void rows(void)
{
	static const struct { const char *key, *kind; unsigned max; } L[] = {
		{ "gpon.onu.persona_quirk", "quirk", 16 }, { "gpon.onu.persona_answer", "answer", 32 },
		{ "gpon.onu.persona_attr", "attr", 32 }, { "gpon.onu.persona_class", "class", 32 }, { "gpon.onu.persona_fact", "fact", 16 } };
	const char *q0 = omng_prow_quirk_words()[0], *f0 = omng_prow_fact_words()[0];
	char v[4096], t[256], sp[1024], fm[1024];
	for (u32 i = 0; i < ARRAY_LEN(L); i++) {
		const struct gpon_key_form *f = gk_form(L[i].key);
		snprintf(t, sizeof t, "P %s: a row list of kind %s, at most %u", L[i].key, L[i].kind, L[i].max);
		check(f && f->kind == GKF_PROW && f->arg && !strcmp(f->arg, L[i].kind) && gk_list_max(f) == L[i].max, t);
		gk_form_spec(f, sp, sizeof sp);
		snprintf(t, sizeof t, "prow:%s:%u", L[i].kind, L[i].max);
		check(!strncmp(sp, t, strlen(t)) && (sp[strlen(t)] == 0 || sp[strlen(t)] == ':'), "P the form is prow:KIND:MAX[:WORDS]");
		gk_format_text(f, fm, sizeof fm);
		snprintf(t, sizeof t, "up to %u items", L[i].max);
		check(strstr(fm, t) != NULL, "P the format in words names the most items");
	}
	/* the words a row may name: the form carries the grammar's own tables, '|' separated */
	{
		char want[1024];
		strbuf sb;
		sb_init(&sb, want, sizeof want);
		sb_puts(&sb, "prow:quirk:16:");
		for (const char *const *w = omng_prow_quirk_words(); *w; w++)
			sb_printf(&sb, "%s%s", w == omng_prow_quirk_words() ? "" : "|", *w);
		gk_form_spec(gk_form("gpon.onu.persona_quirk"), sp, sizeof sp);
		check(sb_ok(&sb) && !strcmp(sp, want), "P the quirk form lists the grammar's quirk words");
		gk_form_spec(gk_form("gpon.onu.persona_answer"), sp, sizeof sp);
		check(!strcmp(sp, "prow:answer:32:create|delete|set|get|get_next|get_current_data|set_table|test"),
		      "P the answer form lists the eight actions, the ledger's spelling (get_current_data)");
		gk_form_spec(gk_form("gpon.onu.persona_attr"), sp, sizeof sp);
		check(!strcmp(sp, "prow:attr:32"), "P the attr form: no words");
		gk_form_spec(gk_form("gpon.onu.persona_class"), sp, sizeof sp);
		check(!strcmp(sp, "prow:class:32"), "P the class form: no words");
	}
	/* one item per kind */
	snprintf(v, sizeof v, "+%s", q0);
	accept("gpon.onu.persona_quirk", v);
	snprintf(v, sizeof v, "-%s", q0);
	accept("gpon.onu.persona_quirk", v);
	refuse("gpon.onu.persona_quirk", q0, "the row");
	refuse("gpon.onu.persona_quirk", "+no_such_quirk", "+no_such_quirk");
	refuse("gpon.onu.persona_quirk", "+cp_version_onu_g", "the row");   /* W1189 §2 G8: retired with the loader's word */
	accept("gpon.onu.persona_answer", "257.get=0");
	accept("gpon.onu.persona_answer", "65535.get_current_data.65535=9");
	accept("gpon.onu.persona_answer", "171.create.1=6");
	refuse("gpon.onu.persona_answer", "257.get=8", "the row");
	refuse("gpon.onu.persona_answer", "65536.get=0", "the row");
	refuse("gpon.onu.persona_answer", "257.get_current=0", "the row");   /* the loader's old spelling: one vocabulary now */
	refuse("gpon.onu.persona_answer", "257.mib_upload=0", "the row");
	refuse("gpon.onu.persona_answer", "257.get.65536=0", "the row");
	refuse("gpon.onu.persona_answer", "257.get=", "the row");
	/* W1208: /MASK — the request's attribute mask, 0x0001-0xffff, only where the request carries one */
	accept("gpon.onu.persona_answer", "281.set/0x0080=0");
	accept("gpon.onu.persona_answer", "256.set.0/0x0400=2");
	refuse("gpon.onu.persona_answer", "281.set/0x0000=0", "MASK");
	refuse("gpon.onu.persona_answer", "281.set/0x10000=0", "MASK");
	refuse("gpon.onu.persona_answer", "281.set/128=0", "MASK");
	refuse("gpon.onu.persona_answer", "281.create/0x0080=0", "only for a request that carries one");
	accept("gpon.onu.persona_attr", "84.1=rw");
	accept("gpon.onu.persona_attr", "84.16=absent");
	refuse("gpon.onu.persona_attr", "84.17=r", "the row");
	refuse("gpon.onu.persona_attr", "84.0=r", "the row");
	refuse("gpon.onu.persona_attr", "84.1=w", "the row");
	accept("gpon.onu.persona_class", "350=absent");
	accept("gpon.onu.persona_class", "65535=present");
	refuse("gpon.onu.persona_class", "350=rw", "the row");
	snprintf(v, sizeof v, "+device.%s", f0);
	accept("gpon.onu.persona_fact", v);
	snprintf(v, sizeof v, "-stack.%s", f0);
	accept("gpon.onu.persona_fact", v);
	snprintf(v, sizeof v, "+model.%s", f0);
	refuse("gpon.onu.persona_fact", v, "the row");
	refuse("gpon.onu.persona_fact", "+device.no_such_fact", "the row");
	/* a C reader's view of a list: items joined by ONE space */
	snprintf(v, sizeof v, "+%s -%s", q0, q0);
	accept("gpon.onu.persona_quirk", v);
	accept("gpon.onu.persona_answer", "257.get=0 256.set.0=0 7.get=0");
	refuse("gpon.onu.persona_answer", "257.get=0  7.get=0", "one space (an empty item)");
	refuse("gpon.onu.persona_answer", " 257.get=0", "one space");
	refuse("gpon.onu.persona_answer", "257.get=0 ", "one space");
	refuse("gpon.onu.persona_answer", "257.get=0\t7.get=0", "one space");
	refuse("gpon.onu.persona_answer", "257.get=0 7.get=X", "\"7.get=X\"");
	/* the item count: at most hi, the count named */
	{
		strbuf sb;
		sb_init(&sb, v, sizeof v);
		for (u32 i = 0; i < 32; i++)
			sb_printf(&sb, "%s%u.get=0", i ? " " : "", 1000 + i);
		accept("gpon.onu.persona_answer", v);
		check(gk_list_items(v) == 32, "P 32 items counted");
		sb_printf(&sb, " 2000.get=0");
		refuse("gpon.onu.persona_answer", v, "33 rows, at most 32");
		sb_init(&sb, v, sizeof v);
		for (u32 i = 0; i < 17; i++)
			sb_printf(&sb, "%s%c%s", i ? " " : "", i % 2 ? '-' : '+', q0);
		refuse("gpon.onu.persona_quirk", v, "17 rows, at most 16");
	}
	check(gk_list_items("") == 0 && gk_list_items("a") == 1 && gk_list_items("a b c") == 3, "P items counted per word");
	check(gk_list_max(gk_form("gpon.onu.uni_type")) == 0 && gk_list_max(NULL) == 0, "P an option that is no list: 0");
	/* parse(format(r)) == r over the accepted items above (the grammar's own promise, read through the validator's kinds) */
	{
		static const struct { enum omng_prow_kind k; const char *s; } R[] = {
			{ OMNG_PROW_ANSWER, "00257.get=0" }, { OMNG_PROW_ANSWER, "171.create.1=6" }, { OMNG_PROW_ATTR, "84.16=absent" },
			{ OMNG_PROW_CLASS, "350=absent" } };
		for (u32 i = 0; i < ARRAY_LEN(R); i++) {
			struct omng_prow a, b;
			char out[96];
			memset(&a, 0, sizeof a);
			memset(&b, 0, sizeof b);
			bool ok = omng_prow_parse(R[i].k, R[i].s, &a, NULL, 0);
			omng_prow_format(&a, out, sizeof out);
			ok = ok && omng_prow_parse(R[i].k, out, &b, NULL, 0) && prow_eq(&a, &b);
			snprintf(t, sizeof t, "P parse(format(\"%s\")) == parse(\"%s\") (format \"%s\")", R[i].s, R[i].s, out);
			check(ok, t);
		}
	}
}

static void vectors(void)
{
	/* W1020 O3: 7.5.1's gtc_cfg_set takes a repeat count 1..3 only */
	refuse("gpon.ploam.rogue_msg_repeat_upstream_reset", "4", "from 1 to 3");
	refuse("gpon.ploam.rogue_msg_repeat_device_reset", "0", "from 1 to 3");
	accept("gpon.ploam.rogue_msg_repeat_upstream_reset", "3");
	accept("gpon.ploam.rogue_msg_repeat_device_reset", "1");
	refuse("gpon.ploam.rogue_msg_id_upstream_reset", "256", "from 0 to 255");
	accept("gpon.ploam.rogue_msg_id_device_reset", "255");
	refuse("gpon.ploam.ploam_timeout_1", "x1", "number");
	refuse("gpon.ploam.ploam_timeout_1", "-5", "number");
	refuse("gpon.ploam.ploam_timeout_1", "4294967296", "number");
	refuse("gpon.ploam.ploam_timeout_1", "10 0", "number");
	accept("gpon.ploam.ploam_timeout_1", "4294967295");
	refuse("gpon.ploam.rogue_msg_enable", "2", "one of: 0, 1");
	accept("gpon.gpe.num_pe", "6");
	refuse("gpon.gpe.num_pe", "7", "from 1 to 6");
	/* W1022 50 / 51: the local intent — omcid's own parser */
	refuse("gpon.onu.uvlan", "banana", "VLAN");
	refuse("gpon.onu.uvlan", "99999", "VLAN");
	accept("gpon.onu.uvlan", "100");
	accept("gpon.onu.uvlan", "u");
	accept("gpon.onu.uvlan", "0");
	accept("gpon.onu.tvlan", "2:41,3:43,4:u,5:44@5");
	refuse("gpon.onu.tvlan", "2-41", "pair");
	refuse("gpon.onu.tvlan", "1:2,1:3,1:4,1:5,1:6,1:7,1:8,1:9,1:10,1:11,1:12,1:13,1:14,1:15,1:16,1:17,1:18", "16 pairs");
	refuse("gpon.onu.mgmt_vlan", "0", "1-4094");
	accept("gpon.onu.mgmt_vlan", "4094");
	accept("gpon.onu.uni_type", "veip");
	refuse("gpon.onu.uni_type", "VEIP", "pptp, veip");
	accept("gpon.onu.omcc_version", "160");
	refuse("gpon.onu.omcc_version", "135", "OMCC");
	/* TASKS #707 (W1109): the refusal of an unknown code says what the stock firmware sent for it */
	refuse("gpon.onu.omcc_version", "138", "the stock firmware sent 130 (0x82) for any other code");
	accept("gpon.onu.nSerial", "HWTC1234ABCD");
	accept("gpon.onu.nSerial", "485754431234ABCD");
	refuse("gpon.onu.nSerial", "HWTC1234", NULL);
	accept("gpon.onu.vendor_id", "HWTC");
	accept("gpon.onu.equipment_id", "MA5671A-G1\\0\\0");
	refuse("gpon.onu.vendor_id", "HWTCX", "field");
	refuse("gpon.onu.ont_version", " lead", NULL);
	refuse("gpon.onu.ont_version", "a\\q", "backslash");
	accept("gpon.onu.omci_loid", "user@isp.example");
	refuse("gpon.onu.omci_loid", "has space", NULL);
	accept("network.lct.ipaddr", "192.168.1.10/24");
	refuse("network.lct.netmask", "255.255.255.0/8", "IPv4");
	refuse("network.lct.gateway", "192.168.01.1", "IPv4");
	accept("network.lct.macaddr", "e8:68:19:67:5f:0d");
	refuse("network.lct.macaddr", "e8:68:19:67:5f", "MAC");
	accept("sfp_eeprom.default.a0_vendor_oui", "00:E0:4C");
	refuse("sfp_eeprom.default.a0_vendor_oui", "00E04C", NULL);
	refuse("sfp_eeprom.default.a0_vendor_rev", "ABCDE", NULL);
	accept("sfp_eeprom.default.a0_br_nominal", "factory");
	refuse("sfp_eeprom.default.a0_br_nominal", "256", NULL);
	accept("gpon.onu.mib_file", "data_1g_8q_us1280_ds512.ini");
	refuse("gpon.onu.mib_file", "../etc/passwd", "file name");
	accept("gpon.onu.omci_record", "disabled");
	refuse("gpon.onu.disable_rx_los_status", "0", NULL);
	refuse("nmea.message.time_offset", "1 2", "one word");
	refuse("gpon.onu.fifo_overflow_action", "panic", "restart, reboot, log");
	/* W1036 (R2 #2): GKF_NUM — ONE grammar with omcid's reader (gk_num): decimal (a leading 0 is decimal) or hex after 0x */
	accept("gpon.onu.omci_iop_mask", "0x10");
	accept("gpon.onu.omci_iop_mask", "010");
	accept("gpon.onu.omci_iop_mask", "08");
	accept("gpon.onu.omci_iop_mask", "0xFFFFFFFF");
	refuse("gpon.onu.omci_iop_mask", "0x100000000", "hex after 0x");
	refuse("gpon.onu.omci_iop_mask", "0x", "hex after 0x");
	refuse("gpon.onu.omci_iop_mask", "-1", "hex after 0x");
	accept("gpon.onu.pon_slot", "0x0e");
	refuse("gpon.onu.pon_slot", "0x100", "from 0 to 255");
	/* W1153: gpon.onu.persona — auto and generic always; a device name only from the list the program set (the INSTALLED
	 * library: omcid's loaded one, config_onu's from `omcid --library-names`); no list = no device name */
	{
		char sp[256], fm[320];
		check(gk_persona_devices_set(NULL) && gk_persona_devices() == NULL, "V persona: no library known");
		accept("gpon.onu.persona", "auto");
		accept("gpon.onu.persona", "generic");
		refuse("gpon.onu.persona", "fgw6", "auto or generic");
		gk_form_spec(gk_form("gpon.onu.persona"), sp, sizeof sp);
		check(!strcmp(sp, "enum:auto|generic"), "V persona: no library -> the form enum:auto|generic");
		check(gk_persona_devices_set("fgw6|ma5671a_own|g010g_r|zte_f601"), "V persona: the library's names kept");
		accept("gpon.onu.persona", "fgw6");
		accept("gpon.onu.persona", "ma5671a_own");
		accept("gpon.onu.persona", "zte_f601");
		accept("gpon.onu.persona", "generic");
		refuse("gpon.onu.persona", "huawei", "a device of the persona library: fgw6, ma5671a_own, g010g_r, zte_f601");
		refuse("gpon.onu.persona", "FGW6", NULL);
		refuse("gpon.onu.persona", "fgw", NULL);
		refuse("gpon.onu.persona", "fgw6x", NULL);
		refuse("gpon.onu.persona", "Auto", NULL);
		refuse("gpon.onu.persona", "auto ", NULL);
		refuse("gpon.onu.persona", "fgw6|zte_f601", NULL);
		gk_form_spec(gk_form("gpon.onu.persona"), sp, sizeof sp);
		check(!strcmp(sp, "enum:auto|generic|fgw6|ma5671a_own|g010g_r|zte_f601"),
		      "V persona: the form names the library's devices (LuCI's enum validator)");
		gk_format_text(gk_form("gpon.onu.persona"), fm, sizeof fm);
		check(strstr(fm, "fgw6, ma5671a_own, g010g_r, zte_f601") != NULL, "V persona: the format in words names them");
		check(!gk_persona_devices_set("fgw6|") && !gk_persona_devices_set("Fgw6") && !gk_persona_devices_set("fgw6|auto") &&
		      !gk_persona_devices_set("generic") && !gk_persona_devices_set("a b") && !gk_persona_devices_set("|fgw6") &&
		      gk_persona_devices() == NULL, "V persona: a list with a name that is no device name is refused, nothing kept");
		accept("gpon.onu.persona", "auto");
		refuse("gpon.onu.persona", "fgw6", NULL);
		check(gk_persona_devices_set(""), "V persona: an empty library (no device) is a list");
		refuse("gpon.onu.persona", "fgw6", NULL);
		(void)gk_persona_devices_set(NULL);
	}
	library();
	rows();
	{
		/* W1189 §2 G4: gpon.onu.mod_omcid is retired — no row, no form (a writer is told the registry does not know it) */
		char why[320];
		check(gk_form("gpon.onu.mod_omcid") == NULL &&
		      gk_check("gpon.onu.mod_omcid", "1", NULL, NULL, why, sizeof why) == GK_UNKNOWN,
		      "V mod_omcid: retired, unknown to the registry");
		accept("gpon.onu.persona_accept", "strict");
		accept("gpon.onu.persona_accept", "promiscuous");
		accept("gpon.onu.persona_accept", "default");
		refuse("gpon.onu.persona_accept", "lenient", "default, strict, promiscuous");
		accept("gpon.onu.persona_dying_gasp", "0");
		refuse("gpon.onu.persona_dying_gasp", "true", "one of: 0, 1");
	}
	{
		unsigned v = 99;
		check(gk_num("010", &v) && v == 10, "V gk_num: 010 = 10 (never octal)");
		check(gk_num("0x1F", &v) && v == 31 && gk_num("0X1f", &v) && v == 31, "V gk_num: 0x1F = 31");
		check(gk_num("4294967295", &v) && v == 4294967295u && !gk_num("4294967296", NULL), "V gk_num: 2^32 - 1, not 2^32");
		check(!gk_num("", NULL) && !gk_num("0x", NULL) && !gk_num("+1", NULL) && !gk_num(" 1", NULL) && !gk_num("1 ", NULL) &&
		      !gk_num("0x1g", NULL) && !gk_num("1a", NULL) && !gk_num(NULL, NULL), "V gk_num: no sign, no blank, digits only");
	}
}

static void secret(void)
{
	char why[320];
	g_fmt = "hex";
	check(ck("gpon.onu.ploam_password", "c1c2c3c4c5c6c7c8c9ca", why, sizeof why) == GK_OK, "S hex password (fmt hex) accepted");
	check(ck("gpon.onu.ploam_password", "QXCANARYQXCANARY", why, sizeof why) == GK_REFUSED && !strstr(why, "QXCANARY"),
	      "S a refused password's reason carries no part of it");
	g_fmt = NULL;
	check(ck("gpon.onu.ploam_password", "0123456789", why, sizeof why) == GK_OK, "S text password (no fmt) accepted");
	check(ck("gpon.onu.ploam_password", "QXCANARY7701", why, sizeof why) == GK_REFUSED && !strstr(why, "QXCANARY"),
	      "S an 11-character text password refused, the value not in the reason");
}

/* the shipped configuration: "config <type> ['<name>']" / "option <k> '<v>'" (a #-comment after the value allowed) */
static void shipped(const char *dir)
{
	static const char *const files[] = { "gpon", "nmea", "synce", "sfp_eeprom", "sfp_pins", "synce_pins" };
	char path[512], line[1024], sec[128], name[128], t[700], seen[4096] = "";
	for (u32 fi = 0; fi < ARRAY_LEN(files); fi++) {
		snprintf(path, sizeof path, "%s/%s", dir, files[fi]);
		FILE *fp = fopen(path, "r");
		if (!fp) {
			printf("keys_test: no %s\n", path);
			exit(2);
		}
		sec[0] = name[0] = 0;
		while (fgets(line, sizeof line, fp)) {
			char a[128], b[512];
			if (sscanf(line, " config '%127[^']' '%127[^']'", a, sec) == 2 || sscanf(line, " config %127s '%127[^']'", a, sec) == 2) {
				name[0] = 0;
				continue;
			}
			if (sscanf(line, " config %127s", a) == 1 && !strncmp(line + strspn(line, " \t"), "config", 6)) {
				sec[0] = name[0] = 0;
				continue;
			}
			if (sscanf(line, " option '%127[^']' '%511[^']'", a, b) != 2 && sscanf(line, " option %127s '%511[^']'", a, b) != 2)
				continue;
			if (!strcmp(a, "name")) {
				snprintf(name, sizeof name, "%s", b);
				continue;
			}
			char key[384];
			if (!strcmp(files[fi], "sfp_pins") || !strcmp(files[fi], "synce_pins"))
				snprintf(key, sizeof key, "%s.%s.%s", files[fi], name, a);
			else
				snprintf(key, sizeof key, "%s.%s.%s", files[fi], sec, a);
			const struct gpon_key_form *f = gk_form(key);
			if (!f)
				continue;
			char why[320];
			int r = gk_check(key, b, NULL, NULL, why, sizeof why);
			snprintf(t, sizeof t, "D shipped %s = \"%s\" passes (%s)", key, b, why);
			check(r == GK_OK, t);
			if (f->def) {
				snprintf(t, sizeof t, "D %s: the bring-up default \"%s\" is the shipped value \"%s\"", key, f->def, b);
				check(!strcmp(f->def, b), t);
				strncat(seen, key, sizeof seen - strlen(seen) - 2);
				strcat(seen, " ");
			}
		}
		fclose(fp);
	}
	for (u32 k = 0; k < GPON_KEY_FORM_N; k++) {
		char want[400];
		if (!GPON_KEY_FORM[k].def)
			continue;
		snprintf(want, sizeof want, "%s ", GPON_KEY_FORM[k].key);
		snprintf(t, sizeof t, "D %s: a bring-up default with no value in the shipped configuration", GPON_KEY_FORM[k].key);
		check(strstr(seen, want) != NULL, t);
	}
}

int main(int argc, char **argv)
{
	registry();
	vectors();
	secret();
	if (argc > 1)
		shipped(argv[1]);
	printf("keys_test: %u checks, %u failed\n", g_n, g_fail);
	return g_fail ? 1 : 0;
}
