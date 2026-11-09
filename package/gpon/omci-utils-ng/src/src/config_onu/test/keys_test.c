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
 * S  a credential's refusal never carries its value (the PLOAM password)
 * D  (with SHIPPED_CONFIG_DIR = gpon-stack-config's files/etc/config) every option of the shipped configuration that has a row
 *    passes the validator, and every row with a bring-up default has that value in the shipped file
 * rc 0 pass · 1 a check failed · 2 usage / a file missing. */
#include "../../common/gpon_keys.h"
#include "base/base.h"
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
			char sp[160];   /* W1025: the form a program reads (`config_onu keys`, LuCI's validators) — one per row, no tab */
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
	 * library: omcid's loaded one, config_onu's from `omcid --persona-devices`); no list = no device name */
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
