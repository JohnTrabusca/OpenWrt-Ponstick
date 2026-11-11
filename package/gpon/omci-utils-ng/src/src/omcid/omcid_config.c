/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_config.c — OUR omcid configures itself from UCI + the U-Boot env (TASKS #619, DECISIONS D34; omcid_config.h).
 * PURE tier (host + mips): every input through struct omcid_cfg_io.
 *
 * WHAT IT REPRODUCES (DATA: the r653 omcid.sh, pinned at src/omcid/mibequiv/omcid.sh.r653 — the line numbers below are
 * that file's):
 *   Phase 1 (:244-271)  the template: env mib_file when /etc/mibs/<it> is a regular file; else uci mib_file unless empty or
 *                       "auto.ini" (no existence test: a missing file fails omcid's load, as it did); else uni_type
 *                       (lower-cased) "veip" -> data_1v_8q.ini, with veip_layout matching [Pp][Rr][Xx]126 -> prx126;
 *                       anything else -> data_1g_8q_us1280_ds512.ini. `fw_printenv X | cut -f2 -d=`: the value up to a
 *                       second '='.
 *   Phase 3 (:287-292)  -o: uci omcc_version when set, else 160.
 *   Phase 4 (:300-316)  -g: `uci -q get network.lct.device || uci -q get network.lct.ifname` — lct0..lct3 -> -g1..-g4,
 *                       lct8 -> -g9, anything else none. Here the device netifd uses (W1035): its own answer
 *                       (`network.interface.lct status`, io->lct_netifd) when it has the interface, else netifd's rule
 *                       over the configuration — .device, else the first word of the legacy .ifname (a restored stock2 /
 *                       vendor archive names lct by ifname only) — THE rule config_onu's LAN_PORT filter reads too
 *                       (gpon_keys.c gk_lct_device; W906 to W1035 read .device only, so such a unit built no LCT ME).
 *   Phase 5 (:320-328)  -i: env omci_iop_mask when set, else uci, else 0.
 *   Phase 7 (:342-354)  -d: uci omci_log_level when it is one digit 0-4 (blanks around it ignored, as `echo $v` did), else
 *                       3 (W855: omcid.sh took 0-7, and omcid ignored 5-7 — a bug not copied, OMCID_LOG_LEVEL_MAX); -l: /dev/console when omci_log_to_console is set (ANY value, '0' too — stock2's test), else
 *                       /tmp/log/omcid_debug.
 *   Phase 7b (:380-452) the transform stage's configuration (omcid_config.h): 7b.2 prx126 first, then the slot (pon_slot,
 *                       else 14 with prx126). 7b.1 / 7b.3 (the identity) are part of the identity below since TASKS #621.
 *   the identity        (TASKS #621, ident_resolve; omcid_config.h "the identity") — not omcid.sh's alone: the bytes r657 put
 *                       on the wire through config_onu's EEPROM write (config_onu.c id_desired / id_effective),
 *                       7b.1 / 7b.3 and the shipped answer rules (00-answers.rules at r657, kept as
 *                       src/rules/test/fixtures/00-answers.r657.rules); proved by `make test-ident-matrix`. A file in
 *                       the pre-D17 "old format" (mib_customized present, or stock's default triple) is applied as it
 *                       is, as config_onu applies it since W908 (#658 D2: upgrades keep settings from r604 on, whose
 *                       files are past it) — r657 kept the EEPROM identity for such a file.
 * NOT reproduced, on purpose (each a DEVIATIONS §G "OUR omcid configures itself" item):
 *   7b.5 (ME 158 removed unless olt_remote_debug is '1') — DECISIONS D35: ME 158 is always in the MIB;
 *   Phase 2 (/tmp/omci_status + its one-time `uci commit gpon`), Phase 6 (`omcid -h | grep -c OMCI`, logged only),
 *   Phase 7d (/tmp/dual_vlan.conf) — read by nothing (DESIGN_NATIVE_CONFIG F11, §1.4, D21(3));
 *   the shell's word splitting / globbing of the unquoted values: a value is ONE word here (a mib_file with a blank was
 *   the first word only; an omcc_version of blanks only made omcid exit — it still does: "Invalid value");
 *   a pon_slot that is not a number 0..255 (LuCI accepts 0..255 only): omcid.sh's `printf %02x` wrote 00 for text and
 *   three hex digits for 256+ (an instance token the loader read as another id); here it is IGNORED with a log line,
 *   as if unset.
 * Phase 0's failsafe sleep and the `config_onu omcid_record` line stay in the init script (TASKS #619: until #620). */
#include "omcid.h"
#include "omcid_config.h"
#include "omcid_persona.h"          /* TASKS #687: the persona the configured identity names */
#include "omcid_library.h"          /* W1091: the persona library in force (the overlay's `use`) */
#include "../common/omng_ident.h"
#include "../common/omng_status.h"
#include "../config_onu/co_pure.h"   /* co_trim: config_onu reads the identity texts trimmed (TASKS #621) */
#include "../common/omng_loid.h"     /* the LOID pair's rule, shared with config_onu's credential check (W876) */
#include "../common/gpon_keys.h"     /* W1036: THE option validator (gk_check) and number grammar (gk_num) for -o / -i / pon_slot */
#include "str/str.h"
#include "parse/parse.h"
#include <string.h>
#include <stdio.h>

const char *omcid_src_name(u8 src)
{
	switch (src) {
	case OMCID_SRC_AUTO: return "auto";
	case OMCID_SRC_UCI:  return "uci";
	case OMCID_SRC_ENV:  return "env";
	case OMCID_SRC_ARGV: return "argv";
	case OMCID_SRC_PERSONA: return "persona";
	default:             return "default";
	}
}

/* `config_get` / `uci -q get`: true when the option exists (out = its value, "" when empty); false + out "" otherwise */
static bool uget(const struct omcid_cfg_io *io, const char *path, char *out, u32 cap)
{
	out[0] = 0;
	if (!io || !io->uci_get)
		return false;
	if (io->uci_get(io->user, path, out, cap) < 0) {
		out[0] = 0;
		return false;
	}
	co_trim(out);   /* W1036 (gpon_keys.h BLANKS): a blank at either end is never part of a value (omcid.sh's unquoted $v) */
	return true;
}

/* `fw_printenv NAME 2>&- | cut -f2 -d=`: the value up to a second '=' ("" = unset or empty) */
static void eget(const struct omcid_cfg_io *io, const char *name, char *out, u32 cap)
{
	char *eq;
	out[0] = 0;
	if (!io || !io->env_get || io->env_get(io->user, name, out, cap) != 0) {
		out[0] = 0;
		return;
	}
	out[cap - 1] = 0;
	eq = strchr(out, '=');
	if (eq)
		*eq = 0;
}

static char lower(char ch) { return ch >= 'A' && ch <= 'Z' ? (char)(ch - 'A' + 'a') : ch; }

static bool eq_nocase(const char *a, const char *b)
{
	for (; *a && *b; a++, b++)
		if (lower(*a) != lower(*b))
			return false;
	return !*a && !*b;
}

static bool blank(char ch) { return ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r' || ch == '\v' || ch == '\f'; }

/* one option word into c->wbuf / c->argv */
static void word(struct omcid_cfg *c, u32 *at, const char *w)
{
	u32 n = (u32)strlen(w);
	if (c->argc >= OMCID_CFG_ARGV_MAX || *at + n + 1 > sizeof c->wbuf)
		return;   /* cannot happen: at most 11 words, the longest a 255-byte path */
	memcpy(c->wbuf + *at, w, n + 1);
	c->argv[c->argc++] = c->wbuf + *at;
	*at += n + 1;
}

static void opt(struct omcid_cfg *c, u32 *at, const char *o, const char *v)
{
	word(c, at, o);
	word(c, at, v);
}

/* ------------------------------------------------------------------------------------- the identity (TASKS #621)
 * omcid_config.h "the identity" has the rules; each helper names the r657 code whose bytes it reproduces. */
static const struct omcid_ident *g_ident;

void omcid_ident_set(const struct omcid_ident *id) { g_ident = id && id->on ? id : NULL; }
const struct omcid_ident *omcid_ident_get(void) { return g_ident; }

/* D37 (W804): the LOID pair from the configuration — omcid_config.h "the identity", omci_loid / omci_lpwd */
static const char *const g_cred_env[2] = { "omci_loid", "omci_lpwd" };
static omcid_ident_cred_seen_fn g_cred_seen;

bool omcid_ident_cred(const struct omcid_ident *id, const char *name, char *out, u32 cap)
{
	for (u32 i = 0; id && id->on && name && i < 2; i++)
		if (str_eq(name, g_cred_env[i])) {
			if (id->cred_src[i] != OMCID_CRED_CONFIG || !cap)
				return false;
			strlcpy(out, id->cred[i], cap);
			return true;
		}
	return false;
}

bool omcid_ident_cred_read(const char *name, char *out, u32 cap)
{
	if (!omcid_ident_cred(g_ident, name, out, cap))
		return false;
	if (g_cred_seen)
		g_cred_seen(name, out);
	return true;
}

void omcid_ident_cred_observe(omcid_ident_cred_seen_fn fn) { g_cred_seen = fn; }

/* the text the env holds after config_onu + `sfp_i2c -g` in LOID mode, for an option config_onu read as `raw` (r657):
 * co_uci_get trims (co_trim); blank -> config_onu writes nothing (update_sfp_i2c: `if (nv[0])`) -> the env; sfp_i2c -s fills
 * the field with the text's first `len` bytes (sfp_field_fill, 0x00 padding); a byte >= 0x80 among them -> the write counts
 * as a clear (set_field: sfp_loid_has_value) and `-g` mirrors nothing (ascii_run) -> REFUSED, the env; else `-g` mirrors the
 * field up to its first 0x00 (cstr_from) and omcid's env read stops at a newline (stock2 0x40383c sscanf "%64[^\n]").
 * W876: the rule is src/common/omng_loid.h's omng_loid_config — the ONE copy, which config_onu's credential-change check reads
 * the pair through too (it read the env only, and said "LOID not set" on a unit whose -g empties the env pair) */
_Static_assert((int)OMCID_CRED_ENV == (int)OMNG_LOID_ENV && (int)OMCID_CRED_CONFIG == (int)OMNG_LOID_CONFIG &&
	       (int)OMCID_CRED_REFUSED == (int)OMNG_LOID_REFUSED, "omcid's cred_src codes are omng_loid.h's");
_Static_assert(sizeof(((struct omcid_ident *)0)->cred[0]) == OMNG_LOID_MAX + 1, "cred[] holds omng_loid_config's text");
static u8 cred_field(char *raw, u32 len, char *out)
{
	return omng_loid_config(raw, len, out);
}

/* the decoded RAW text's first byte (a rule's `ident(uci <option>) is-set`, rules_compile.c uci_value) */
static bool ident_first(const char *raw)
{
	u8 b[1];
	(void)omng_ident_decode(raw, b, 1);
	return b[0] != 0;
}

/* a rule's `pad(ident(uci <option>), " ")` (rules_compile.c bytes_eval RL_V_PAD): the value's decoded bytes with its
 * trailing 0x00 dropped, cut to the attribute, then ' ' up to its size.
 * A KNOWN DIFFERENCE FROM r657, not from stock2 (DEVIATIONS §G "ONE identity mechanism"): r657's rule engine read the
 * option's text through a 64-byte buffer (omci_ngd ngd_uci_raw), so a text over 63 characters (an equipment id of twenty
 * \xHH escapes is 80) was cut before it was decoded; here the whole text is decoded */
static void ident_pad_space(const char *raw, u8 *out, u32 size)
{
	u8 b[256];
	u32 n = omng_ident_decode(raw, b, sizeof b);
	if (n > sizeof b)
		n = sizeof b;
	while (n && !b[n - 1])
		n--;
	if (n > size)
		n = size;
	memcpy(out, b, n);
	memset(out + n, ' ', size - n);
}

/* config_onu's id_desired + id_effective for a TRIMMED text: OMCID_ID_CONFIG with the bytes omcid presented after
 * config_onu wrote the field (a first byte 0 -> dflt), or OMCID_ID_REFUSED (config_onu wrote nothing: "not applied") */
static u8 ident_field(const char *trimmed, u8 *out, u32 len, const char *dflt)
{
	u8 b[20];
	(void)omng_ident_decode(trimmed, b, len);
	if (!omng_ident_fits(trimmed, len) || !omng_ident_tail_zero(b, len))
		return OMCID_ID_REFUSED;
	if (b[0]) {
		memcpy(out, b, len);
	} else {
		u32 dl = (u32)strlen(dflt);
		memset(out, 0, len);
		memcpy(out, dflt, dl < len ? dl : len);
	}
	return OMCID_ID_CONFIG;
}

static void ident_resolve(struct omcid_cfg *c, const struct omcid_cfg_io *io)
{
	struct omcid_ident *id = &c->id;
	char v[96], e[96];
	bool vset, eset, space;
	memset(id, 0, sizeof *id);
	id->on = true;
	id->tm = -1;
	id->omcc = -1;
	/* the inputs config_onu reads TRIMMED (co_uci_get): the EEPROM fields (no old-format test: #658 D2, the head comment) */
	vset = uget(io, "gpon.onu.vendor_id", v, sizeof v);
	eset = uget(io, "gpon.onu.equipment_id", e, sizeof e);
	co_trim(v);
	co_trim(e);
	space = str_eq(c->ident_pad, "space");
	/* vendor id / equipment id: config_onu id_apply_field -> the EEPROM -> the inits (vendor also ME 6 attr 5) */
	id->vendor_src = !vset ? OMCID_ID_EEPROM : ident_field(v, id->vendor, 4, OMCID_ID_VENDOR_DEFAULT);
	id->equip_src = !eset ? OMCID_ID_EEPROM : ident_field(e, id->equip, 20, OMCID_ID_EQUIP_DEFAULT);
	if (space && ident_first(c->equipment_id)) {            /* equipment-id-space: the RAW text, over the EEPROM's */
		ident_pad_space(c->equipment_id, id->equip, 20);
		id->equip_pad = true;
	}
	/* ONU-G version: 7b.1 (the RAW text set) and onu-g-version-image(-space) */
	if (c->ont_version[0]) {
		id->version_set = true;
		if (space && ident_first(c->ont_version))
			ident_pad_space(c->ont_version, id->version, 14);
		else
			(void)omng_ident_decode(c->ont_version, id->version, 14);
	}
	/* the traffic management option: onu-g-tm-option-0/1/2 (`uci tm_option = N`: the exact text) */
	if (str_eq(c->tm_option, "0") || str_eq(c->tm_option, "1") || str_eq(c->tm_option, "2"))
		id->tm = c->tm_option[0] - '0';
	/* ME 6: 7b.3, then (all) me6-identity / me6-identity-space */
	id->me6 = str_eq(c->cp_hw_ver_sync, "1") ? OMCID_ME6_VERSION :
		  str_eq(c->cp_hw_ver_sync, "all") ? OMCID_ME6_ALL : OMCID_ME6_OFF;
	if (id->me6 != OMCID_ME6_OFF && c->ont_version[0] && !str_eq(c->ont_version, OMCID_CFG_STOCK_VER)) {
		(void)omng_ident_decode(c->ont_version, id->me6_version, 14);
		id->me6_version_set = true;
	}
	if (id->me6 == OMCID_ME6_ALL && ident_first(c->vendor_id) && ident_first(c->ont_version) &&
	    ident_first(c->equipment_id)) {
		id->me6_all = true;
		if (space) {
			ident_pad_space(c->ont_version, id->me6_a_version, 14);
			ident_pad_space(c->vendor_id, id->me6_a_vendor, 4);
			ident_pad_space(c->equipment_id, id->me6_a_equip, 20);
		} else {
			(void)omng_ident_decode(c->ont_version, id->me6_a_version, 14);
			(void)omng_ident_decode(c->vendor_id, id->me6_a_vendor, 4);
			(void)omng_ident_decode(c->equipment_id, id->me6_a_equip, 20);
		}
	}
	/* ME 7: software-version-image(-space) on both instances, then software-version-image-1(-space) on instance 1 */
	if (str_eq(c->mod_omcid, "1")) {
		const char *src[2] = { NULL, NULL };
		if (ident_first(c->omcid_version))
			src[0] = src[1] = c->omcid_version;
		if (ident_first(c->omcid_version2))
			src[1] = c->omcid_version2;
		for (u32 i = 0; i < 2; i++) {
			if (!src[i])
				continue;
			id->sw_set[i] = true;
			if (space)
				ident_pad_space(src[i], id->sw[i], 14);
			else
				(void)omng_ident_decode(src[i], id->sw[i], 14);
		}
	}
	/* the LOID pair (D37): UCI first, an absent / blank / refused option leaves the env (stock2's source) */
	{
		/* the A2 fields: LOID 191..214, LOID password 215..226 (sfp_img.c) — omng_loid.h's keys and lengths */
		char raw[1024];                           /* config_onu's CO_V */
		for (u32 i = 0; i < 2; i++) {
			if (uget(io, OMNG_LOID_KEY(i), raw, sizeof raw))
				id->cred_src[i] = cred_field(raw, OMNG_LOID_LEN(i), id->cred[i]);
			explicit_bzero(raw, sizeof raw);
		}
	}
	explicit_bzero(v, sizeof v);
	explicit_bzero(e, sizeof e);
}

int omcid_log_level_parse(const char *s)
{
	const char *e;
	if (!s)
		return -1;
	while (blank(*s))
		s++;
	e = s + strlen(s);
	while (e > s && blank(e[-1]))
		e--;
	if (e - s == 1 && *s >= '0' && *s <= '0' + OMCID_LOG_LEVEL_MAX)
		return *s - '0';
	return -1;
}

void omcid_cfg_resolve(struct omcid_cfg *c, u32 given, const struct omcid_cfg_io *io)
{
	u32 at = 0;
	char lvl[24], con[8], omcc[72];
	bool prx = false;
	memset(c, 0, sizeof *c);
	c->xf.slot = -1;
	c->persona_idmatch = -1;   /* W1153: no device in force */
	c->tmpl_src = (given & OMCID_OPT_P) ? OMCID_SRC_ARGV : OMCID_SRC_DEFAULT;
	c->omcc_src = (given & OMCID_OPT_O) ? OMCID_SRC_ARGV : OMCID_SRC_DEFAULT;
	c->iop_src = (given & OMCID_OPT_I) ? OMCID_SRC_ARGV : OMCID_SRC_DEFAULT;
	c->lct_src = (given & OMCID_OPT_G) ? OMCID_SRC_ARGV : OMCID_SRC_DEFAULT;
	c->dbg_src = (given & OMCID_OPT_D) ? OMCID_SRC_ARGV : OMCID_SRC_DEFAULT;
	c->log_src = (given & OMCID_OPT_L) ? OMCID_SRC_ARGV : OMCID_SRC_DEFAULT;
	if (given & OMCID_OPT_P)
		return;   /* stock2's argv start: nothing read */
	c->from_uci = true;

	/* every input omcid.sh read, in its order */
	eget(io, "mib_file", c->mib_env, sizeof c->mib_env);
	(void)uget(io, "gpon.onu.mib_file", c->mib_uci, sizeof c->mib_uci);
	(void)uget(io, "gpon.onu.uni_type", c->uni_type, sizeof c->uni_type);
	(void)uget(io, "gpon.onu.veip_layout", c->veip_layout, sizeof c->veip_layout);
	(void)uget(io, "gpon.onu.vendor_id", c->vendor_id, sizeof c->vendor_id);
	(void)uget(io, "gpon.onu.equipment_id", c->equipment_id, sizeof c->equipment_id);
	(void)uget(io, "gpon.onu.ont_version", c->ont_version, sizeof c->ont_version);
	(void)uget(io, "gpon.onu.omcc_version", omcc, sizeof omcc);
	{
		/* Phase 4's input: THE LCT device rule (gk_lct_device, W1035) — netifd's answer, asked only when the configuration has
		 * the interface; else network.lct.device when the option exists (an empty one too: netifd's precedence), else the
		 * first word of network.lct.ifname */
		char sec[24], nd[24] = "", dv[24], ifn[64];
		bool has_d, has_i;
		if (uget(io, "network.lct", sec, sizeof sec) && io && io->lct_netifd &&
		    io->lct_netifd(io->user, nd, sizeof nd) != 0)
			nd[0] = 0;
		has_d = uget(io, "network.lct.device", dv, sizeof dv);
		has_i = uget(io, "network.lct.ifname", ifn, sizeof ifn);
		gk_lct_device(c->lct_dev, sizeof c->lct_dev, nd, has_d ? dv : NULL, has_i ? ifn : NULL);
		c->lct_dev_set = c->lct_dev[0] != 0;
	}
	eget(io, "omci_iop_mask", c->iop_env, sizeof c->iop_env);
	(void)uget(io, "gpon.onu.omci_iop_mask", c->iop_uci, sizeof c->iop_uci);
	(void)uget(io, "gpon.onu.omci_log_level", lvl, sizeof lvl);
	(void)uget(io, "gpon.onu.omci_log_to_console", con, sizeof con);
	(void)uget(io, "gpon.onu.pon_slot", c->pon_slot, sizeof c->pon_slot);
	(void)uget(io, "gpon.onu.cp_hw_ver_sync", c->cp_hw_ver_sync, sizeof c->cp_hw_ver_sync);
	/* the identity's other inputs (TASKS #621, omcid_config.h) */
	(void)uget(io, "gpon.onu.tm_option", c->tm_option, sizeof c->tm_option);
	(void)uget(io, "gpon.onu.ident_pad", c->ident_pad, sizeof c->ident_pad);
	(void)uget(io, "gpon.onu.mod_omcid", c->mod_omcid, sizeof c->mod_omcid);
	(void)uget(io, "gpon.onu.omcid_version", c->omcid_version, sizeof c->omcid_version);
	(void)uget(io, "gpon.onu.omcid_version2", c->omcid_version2, sizeof c->omcid_version2);
	(void)uget(io, "gpon.onu.olt_fw_download", c->olt_fw_download, sizeof c->olt_fw_download);
	(void)uget(io, "gpon.onu.ip_hosts", c->ip_hosts, sizeof c->ip_hosts);   /* W866: OURS, no omcid.sh phase */
	/* TASKS #672 (W970 §2.1): the local intent, parsed at every load (the start's and each reload's resolve) */
	(void)uget(io, "gpon.onu.uvlan", c->uvlan, sizeof c->uvlan);
	(void)uget(io, "gpon.onu.tvlan", c->tvlan, sizeof c->tvlan);
	(void)uget(io, "gpon.onu.mgmt_vlan", c->mgmt_vlan, sizeof c->mgmt_vlan);
	(void)uget(io, "gpon.onu.mcast_vlan", c->mcast_vlan, sizeof c->mcast_vlan);   /* user 2026-11-11: 19.07's mvlan */
	c->intent_rc = omcid_svc_intent_parse(c->uvlan, c->tvlan, c->mgmt_vlan, &c->intent);
	if (omcid_intent_mcast_parse(c->mcast_vlan, &c->intent) < 0)
		c->intent_rc = -1;
	/* TASKS #687 (W1064, omcid_persona.h): the persona the CONFIGURED identity names — an explicit template wins over a SHAPE
	 * persona */
	{
		char vr[96], er[96];
		bool vs = uget(io, "gpon.onu.vendor_id", vr, sizeof vr), es = uget(io, "gpon.onu.equipment_id", er, sizeof er);
		c->persona_seen = omcid_persona_match_id(vs ? vr : NULL, es ? er : NULL, &c->persona_auto_id);
		c->persona_auto = c->persona_seen;
		explicit_bzero(vr, sizeof vr);
		explicit_bzero(er, sizeof er);
	}
	/* W1153: the owner's choice (gpon.onu.persona) — read here, applied after the library is current (below) */
	(void)uget(io, "gpon.onu.persona", c->persona_opt, sizeof c->persona_opt);
	/* W1079: the serial the module registers with (co_pure.h W922's order: gpon.onu.nSerial when the driver can take it, else
	 * the env's nSerial; else the factory serial gSerial) — a CREDENTIAL: only its 4-letter vendor code is kept (serial_prefix,
	 * the owner's "maker from the serial"), in RAM, never logged. W1091: it chooses the maker's STACK (the user's rule: the
	 * stock ONT is the one the serial names). TASKS #707 (the user, 2026-11-05): the stick's own serial chooses no device of
	 * its own — an HWTC serial is a Huawei ONT, whether cloned or the factory one */
	{
		static const char *const src[] = { "gpon.onu.nSerial", "nSerial", "gSerial" };
		char raw[64], a[CO_SN_TEXT_LEN];
		memset(c->serial_prefix, 0, sizeof c->serial_prefix);
		for (u32 i = 0; i < ARRAY_LEN(src); i++) {
			if (i)
				eget(io, src[i], raw, sizeof raw);
			else
				(void)uget(io, src[i], raw, sizeof raw);
			co_trim(raw);
			if (co_sn_config(raw[0] ? raw : NULL, a) == CO_ID_SET) {
				memcpy(c->serial_prefix, a, 4);
				break;
			}
		}
		explicit_bzero(raw, sizeof raw);
		explicit_bzero(a, sizeof a);
		c->stack = omcid_persona_stack_of(c->serial_prefix);
	}
	/* W1153 (the user, 2026-11-07: the persona "must always be visible and overridable in Expert mode"): the owner's device.
	 * Empty / auto = the identity's (above); generic = no device (the serial maker's stack stays); a device name of THIS
	 * library = that device, whatever the identity says. THE validator decides (gpon_keys.c gk_check over the library's own
	 * device names): a name it refuses is NAMED (persona_bad: a log line, omcid.json persona.option.rejected, the reload's
	 * refusal) and the automatic choice runs — it never costs another value (W1023) */
	c->lib = omcid_library_current();
	c->persona_by = OMCID_PBY_AUTO;
	if (c->persona_opt[0] && !str_eq(c->persona_opt, "auto")) {
		char names[GK_PERSONA_LIST_MAX];
		strbuf nb;
		sb_init(&nb, names, sizeof names);
		for (u32 i = 0; i < c->lib->ndev; i++)
			sb_printf(&nb, i ? "|%s" : "%s", c->lib->p[i].name);
		(void)gk_persona_devices_set(sb_ok(&nb) ? names : NULL);
		if (gk_check("gpon.onu.persona", c->persona_opt, NULL, NULL, NULL, 0) != GK_OK) {
			c->persona_bad = true;
		} else if (str_eq(c->persona_opt, "generic")) {
			c->persona_seen = NULL;
			c->persona_generic = true;
			c->persona_by = OMCID_PBY_OWNER;
		} else {
			/* (the validator took only this library's device names: the device is there) */
			c->persona_seen = omcid_persona_device(c->persona_opt);
			c->persona_by = OMCID_PBY_OWNER;
		}
	}
	/* W1091 (TASKS #695): the owner's / an agent's overlay may force the device and the stack (`use`, omcid_library.h) — over
	 * the setting too (W1153: an agent's trial is in force while it runs, and says so: chosen_by overlay) */
	if (c->lib->use_device) {
		c->persona_seen = c->lib->use_device[0] ? omcid_persona_find(c->lib->use_device) : NULL;
		c->persona_by = OMCID_PBY_OVERLAY;
		c->persona_generic = false;
	}
	if (c->lib->use_stack)
		c->stack = c->lib->use_stack[0] ? omcid_persona_find(c->lib->use_stack) : NULL;

	/* Phase 7: -d (first, as omcid.sh's argv) */
	if (!(given & OMCID_OPT_D)) {
		char d[2] = { (char)('0' + OMCID_LOG_LEVEL_DEFAULT), 0 };
		int lv = omcid_log_level_parse(lvl);
		const char *s = lvl;
		while (blank(*s))
			s++;
		if (lv >= 0) {
			d[0] = (char)('0' + lv);
			c->dbg_src = OMCID_SRC_UCI;
		} else if (*s) {             /* set, but not a level (W855): the default, and said so */
			c->dbg_bad = true;
			strlcpy(c->dbg_raw, lvl, sizeof c->dbg_raw);
		}
		opt(c, &at, "-d", d);
	}
	/* Phase 1: -p */
	{
		bool uci_named;
		snprintf(c->tmpl, sizeof c->tmpl, "%s%s", OMCID_CFG_MIBS, c->mib_env);
		c->mib_env_file = io && io->is_file && io->is_file(io->user, c->tmpl);
		uci_named = c->mib_uci[0] && !str_eq(c->mib_uci, "auto.ini");
		/* W1079: an ANSWER persona (no template of its own) applies with any template; a SHAPE persona gives way to a named
		 * one */
		if (omcid_persona_shape(c->persona_seen) && (c->mib_env_file || uci_named))
			snprintf(c->persona_why, sizeof c->persona_why, "the MIB template is named (%s): its layout is used, not the "
				 "persona's", c->mib_env_file ? "U-Boot mib_file" : "gpon.onu.mib_file");
		else
			c->persona = c->persona_seen;
		if (c->mib_env_file) {
			c->tmpl_src = OMCID_SRC_ENV;
		} else if (uci_named) {
			snprintf(c->tmpl, sizeof c->tmpl, "%s%s", OMCID_CFG_MIBS, c->mib_uci);
			c->tmpl_src = OMCID_SRC_UCI;
		} else if (omcid_persona_shape(c->persona)) {
			/* the persona's own template (embedded, omcid_main.c tmpl_load); the layout options are not applied */
			static const char *const lay[] = { "gpon.onu.uni_type", "gpon.onu.veip_layout", "gpon.onu.pon_slot",
							   "gpon.onu.ip_hosts" };
			const char *const val[] = { c->uni_type, c->veip_layout, c->pon_slot, c->ip_hosts };
			strlcpy(c->tmpl, omcid_persona_mib_word(c->persona), sizeof c->tmpl);
			c->tmpl_src = OMCID_SRC_PERSONA;
			for (u32 i = 0; i < ARRAY_LEN(lay); i++)
				if (val[i][0] && c->persona_nignored < ARRAY_LEN(c->persona_ignored))
					c->persona_ignored[c->persona_nignored++] = lay[i] + 9;   /* the option's name */
		} else if (eq_nocase(c->uni_type, "veip")) {
			snprintf(c->tmpl, sizeof c->tmpl, "%s%s", OMCID_CFG_MIBS, OMCID_CFG_AUTO_VEIP);
			c->tmpl_src = OMCID_SRC_AUTO;
			prx = eq_nocase(c->veip_layout, "prx126");   /* case [Pp][Rr][Xx]126: the digits are digits either way */
		} else {
			snprintf(c->tmpl, sizeof c->tmpl, "%s%s", OMCID_CFG_MIBS, OMCID_CFG_AUTO_PPTP);
			c->tmpl_src = OMCID_SRC_AUTO;
		}
		opt(c, &at, "-p", c->tmpl);
	}
	/* W1153: is the device in force the one the configured identity names? (false: the OLT may refuse the module — the page
	 * warns; -1: no device in force, or one that names no identity of its own) */
	c->persona_idmatch = (s8)omcid_persona_ids_match(c->persona, c->vendor_id, c->equipment_id);
	/* Phase 3: -o. OMCID-FIX(option readers refuse what the registry refuses) — W1036 (R5 #3): omcid.sh handed the option to
	 * -o as it was, and a text that is no number made the daemon exit at every start (stock2's "Invalid value", exit 0: no
	 * omcid, no PON service, while LuCI had accepted the value). The option goes through THE validator (gpon_keys.c gk_check:
	 * a version omcid knows); a refused one is NAMED (omcc_bad: one log line, omcid.json omcc_version.rejected, the reload's
	 * refusal) and the default 160 is used, as for an absent one */
	if (!(given & OMCID_OPT_O)) {
		if (omcc[0] && gk_check("gpon.onu.omcc_version", omcc, NULL, NULL, NULL, 0) == GK_OK) {
			c->omcc_src = OMCID_SRC_UCI;
			opt(c, &at, "-o", omcc);
		} else {
			if (omcc[0]) {
				c->omcc_bad = true;
				strlcpy(c->omcc_raw, omcc, sizeof c->omcc_raw);
			}
			opt(c, &at, "-o", OMCID_OMCC_DEFAULT_TEXT);
		}
	}
	/* Phase 5: -i. OMCID-FIX(option readers refuse what the registry refuses) — W1036 (R2 #2): omcid.sh handed the env's or the
	 * option's text to -i, whose sscanf %i read a leading 0 as OCTAL ("010" = 8, "08" = 0) while the registry validated decimal
	 * only and refused the 0x form its own help shows. ONE grammar now, gk_num (decimal, or hex after 0x; a leading 0 is
	 * decimal), for the option and the U-Boot variable alike; the word handed to -i is the number in decimal, which %i reads as
	 * that number. A text that is no such number is NAMED (iop_bad_env / iop_bad_uci: a log line, omcid.json iop_mask.rejected)
	 * and passed over: the env's -> the option's -> 0 (none) */
	if (!(given & OMCID_OPT_I)) {
		unsigned m = 0;
		co_trim(c->iop_env);
		if (c->iop_env[0] && gk_num(c->iop_env, &m)) {
			c->iop_src = OMCID_SRC_ENV;
		} else {
			c->iop_bad_env = c->iop_env[0] != 0;
			if (c->iop_uci[0] && gk_check("gpon.onu.omci_iop_mask", c->iop_uci, NULL, NULL, NULL, 0) == GK_OK &&
			    gk_num(c->iop_uci, &m))
				c->iop_src = OMCID_SRC_UCI;
			else {
				c->iop_bad_uci = c->iop_uci[0] != 0;
				m = 0;
			}
		}
		snprintf(c->iop_word, sizeof c->iop_word, "%u", m);
		opt(c, &at, "-i", c->iop_word);
	}
	/* Phase 4: -g */
	if (!(given & OMCID_OPT_G)) {
		static const char *const map[][2] = { { "lct0", "-g1" }, { "lct1", "-g2" }, { "lct2", "-g3" }, { "lct3", "-g4" },
						      { "lct8", "-g9" } };
		for (u32 i = 0; i < ARRAY_LEN(map); i++)
			if (c->lct_dev_set && str_eq(c->lct_dev, map[i][0])) {
				word(c, &at, map[i][1]);
				c->lct_src = OMCID_SRC_UCI;
			}
	}
	/* Phase 7: -l */
	if (!(given & OMCID_OPT_L)) {
		if (con[0])
			c->log_src = OMCID_SRC_UCI;
		opt(c, &at, "-l", con[0] ? OMCID_CFG_LOG_CONSOLE : OMCID_CFG_LOG_FILE);
	}

	/* the identity (TASKS #621) — before the transform stage, which carries it into the template */
	ident_resolve(c, io);
	/* TASKS #687: the persona's PRESENTED traffic management option when gpon.onu.tm_option sets none */
	if (c->persona && c->id.tm < 0 && c->persona->tm >= 0)
		c->id.tm = c->persona->tm;
	/* ... its OEM's OMCC version, PRESENTED (ONU2-G attr 2) when gpon.onu.omcc_version is absent or refused (a refused value
	 * falls back to the default, W1023 — the OEM's, here): omcid itself runs -o's (160) — the version selects internal tables
	 * (the ME 84 operations) the OEM's stack does not share (omcid_me_equip.c). The device's first, then the stack's (TASKS
	 * #707: the huawei stack's 0x85, W1086 — every Huawei ONT build read stores it). An owner's valid omcc_version (or -o
	 * on the command line) always wins */
	c->omcc_by = OMCID_OMCC_BY_RUN;
	if (c->omcc_src == OMCID_SRC_DEFAULT) {
		if (c->persona && c->persona->omcc >= 0) {
			c->id.omcc = c->persona->omcc;
			c->omcc_by = OMCID_OMCC_BY_DEVICE;
		} else if (c->stack && c->stack->omcc >= 0) {
			c->id.omcc = c->stack->omcc;
			c->omcc_by = OMCID_OMCC_BY_STACK;
		}
	}
	/* ... and its OEM's ONU-G version when gpon.onu.ont_version sets none (the inits would read the EEPROM's) */
	if (c->persona && !c->id.version_set && c->persona->ont_version) {
		memset(c->id.version, 0, sizeof c->id.version);
		memcpy(c->id.version, c->persona->ont_version, strnlen(c->persona->ont_version, sizeof c->id.version));
		c->id.version_set = true;
	}
	/* Phase 7b: the transform stage */
	c->xf.prx126 = prx;
	if (c->pon_slot[0]) {
		/* OMCID-FIX(pon slot decimal): omcid.sh read the option with shell arithmetic, so "010" was OCTAL (slot 8) and "08" / "09"
		 * failed silently; the page offers a decimal slot number. Ours: "0x…" is hex, anything else decimal ("010" = slot 10) */
		/* W1036 (R2 #2): that rule IS the registry's number grammar (gpon_keys.h gk_num) — one parser for the validator and
		 * this reader (GKF_NUM 0..255) */
		unsigned v = 0;
		if (gk_check("gpon.onu.pon_slot", c->pon_slot, NULL, NULL, NULL, 0) == GK_OK && gk_num(c->pon_slot, &v))
			c->xf.slot = (int)v;
		else
			c->slot_bad = true;
	}
	if (prx && c->xf.slot < 0)
		c->xf.slot = 14;
	/* W866 (TASKS #633 MT1): the IP hosts in all (omcid_config.h "ip_hosts"); decimal 1..10, 1 = the template's one */
	if (c->ip_hosts[0]) {
		u32 v = 0;
		if (parse_u32_full(c->ip_hosts, 10, &v) == 0 && v >= 1u && v <= OMCID_IP_HOSTS_MAX)
			c->xf.ip_hosts = v >= 2u ? (u8)v : 0u;
		else
			c->ip_hosts_bad = true;
	}
	/* TASKS #687: a shape persona's layout is the OEM's — no structural transform over it (named in persona_ignored) */
	if (omcid_persona_shape(c->persona)) {
		c->xf.prx126 = false;
		c->xf.slot = -1;
		c->xf.ip_hosts = 0;
	}
	c->xf.id = &c->id;
	c->xf.ident = c->id.vendor_src == OMCID_ID_CONFIG || c->id.equip_src == OMCID_ID_CONFIG || c->id.equip_pad ||
		      c->id.version_set || c->id.me6_version_set || c->id.me6_all;
	c->xf.active = c->xf.ident || c->xf.prx126 || c->xf.slot >= 0 || c->xf.ip_hosts;
}

const struct omcid_persona *omcid_cfg_stack(const struct omcid_cfg *c)
{
	return c && c->from_uci ? c->stack : NULL;
}

const struct omcid_persona *omcid_cfg_persona(const struct omcid_cfg *c)
{
	return c && c->from_uci ? c->persona : NULL;
}

void omcid_cfg_copy(struct omcid_cfg *dst, const struct omcid_cfg *src)
{
	if (dst == src)
		return;
	memcpy(dst, src, sizeof *dst);
	for (int i = 0; i < dst->argc && i < OMCID_CFG_ARGV_MAX; i++)
		dst->argv[i] = dst->wbuf + (src->argv[i] - src->wbuf);
	dst->xf.id = src->xf.id ? &dst->id : NULL;     /* the identity lives in the struct itself */
}

/* TASKS #666: the fallback's inputs — a filter over the real io (omcid_config.h omcid_cfg_resolve_fallback) */
struct fb_io { const struct omcid_cfg_io *io; };
static long fb_uci_get(void *user, const char *path, char *out, u32 cap)
{
	static const char *const keep[] = OMCID_CFG_FALLBACK_KEEP;
	const struct fb_io *f = (const struct fb_io *)user;
	for (u32 i = 0; i < ARRAY_LEN(keep); i++)
		if (str_eq(path, keep[i]))
			return f->io && f->io->uci_get ? f->io->uci_get(f->io->user, path, out, cap) : -1;
	if (cap)
		out[0] = 0;
	return -1;
}
static int fb_env_get(void *user, const char *name, char *out, u32 cap)
{
	(void)user; (void)name;
	if (cap)
		out[0] = 0;
	return -1;
}
static bool fb_is_file(void *user, const char *path)
{
	const struct fb_io *f = (const struct fb_io *)user;
	return f->io && f->io->is_file && f->io->is_file(f->io->user, path);
}
static int fb_lct_netifd(void *user, char *out, u32 cap)
{
	const struct fb_io *f = (const struct fb_io *)user;
	return f->io && f->io->lct_netifd ? f->io->lct_netifd(f->io->user, out, cap) : -1;   /* the LCT device is kept */
}

void omcid_cfg_resolve_fallback(struct omcid_cfg *c, u32 given, const struct omcid_cfg_io *io)
{
	struct fb_io f = { io };
	const struct omcid_cfg_io fio = { &f, fb_uci_get, fb_env_get, fb_is_file, fb_lct_netifd };
	omcid_cfg_resolve(c, given, &fio);
}

static bool edited(const struct omcid_mib_xform *xf, u8 kind, u16 cls)
{
	for (u32 i = 0; i < xf->nedit; i++)
		if (xf->edit[i].kind == kind && (!cls || xf->edit[i].cls == cls))
			return true;
	return false;
}

void omcid_cfg_log(const struct omcid_cfg *c, omcid_cfg_say_fn say, void *user)
{
	char l[256];
	if (!c->from_uci)
		return;
	snprintf(l, sizeof l, "[omcid] Use OMCI mib file: %s", c->tmpl);
	say(user, l);
	/* W1153: the owner's choice, as plain words (a refused name first: the automatic choice below is what runs) */
	if (c->persona_bad) {
		snprintf(l, sizeof l, "[omcid] gpon.onu.persona '%s' is not a device of the persona library: the device is chosen "
			 "from the identity instead", c->persona_opt);
		say(user, l);
	}
	if (c->persona_by == OMCID_PBY_OWNER && c->persona_generic) {
		snprintf(l, sizeof l, "[omcid] No device persona (gpon.onu.persona generic): the OLT gets %s",
			 c->stack ? "the answers of the serial maker's stack" : "the default answers");
		say(user, l);
	} else if (c->persona_by == OMCID_PBY_OWNER && c->persona_seen) {
		snprintf(l, sizeof l, "[omcid] The device persona is %s, chosen in the settings (gpon.onu.persona %s)",
			 c->persona_seen->label, c->persona_seen->name);
		say(user, l);
	}
	if (c->persona_idmatch == 0) {
		snprintf(l, sizeof l, "[omcid] The vendor id and equipment id are not those of a %s: the OLT may refuse the module",
			 c->persona->label);
		say(user, l);
	}
	/* TASKS #687: the persona (omcid_persona.h) — in force, or matched and not applied */
	if (omcid_persona_shape(c->persona)) {
		/* (W1153: chosen in the settings or by an overlay, the identity is not what named it) */
		if (c->persona_by != OMCID_PBY_AUTO)
			snprintf(l, sizeof l, "[omcid] Answering the OLT as a %s does (its MIB layout)", c->persona->label);
		else
			snprintf(l, sizeof l, "[omcid] The identity is a %s: answering the OLT as that unit does", c->persona->label);
		say(user, l);
	} else if (c->persona) {
		/* W1079: an answer persona — the module's own MIB, its OEM's answer rule (chosen by the identity, or by an overlay's
		 * `use`: TASKS #707, never by the stick's own serial) */
		snprintf(l, sizeof l, "[omcid] The OLT gets the answers %s's firmware gives%s", c->persona->label,
			 c->persona->accept == OMCID_PA_STRICT ? " (a request this module cannot carry out is refused)" : "");
		say(user, l);
	} else if (c->persona_seen) {
		snprintf(l, sizeof l, "[omcid] %s %s, but %s", c->persona_by == OMCID_PBY_AUTO ? "The identity is a" :
			 "The device persona chosen is", c->persona_seen->label, c->persona_why);
		say(user, l);
	}
	/* 7b.1 logged only when a field's bytes differed from the template's (the awk's exit status) */
	if (edited(&c->xf, OMCID_XF_EDIT_IDENT, 256) || edited(&c->xf, OMCID_XF_EDIT_IDENT, 257)) {
		snprintf(l, sizeof l, "[omcid] Patching MIB identity: vendor=%s hw_ver=%s equip=%s", c->vendor_id,
			    c->ont_version, c->equipment_id);
		say(user, l);
	}
	if (c->xf.prx126) {
		snprintf(l, sizeof l, "[omcid] Patching MIB: veip_layout=prx126 (VEIP TCP/UDP pointer 0xffff, slot %d)", c->xf.slot);
		say(user, l);
	}
	if (c->slot_bad) {
		snprintf(l, sizeof l, "[omcid] gpon.onu.pon_slot '%s' is not a number 0..255: not applied", c->pon_slot);
		say(user, l);
	}
	if (c->ip_hosts_bad) {
		snprintf(l, sizeof l, "[omcid] gpon.onu.ip_hosts '%s' is not a number 1..%u: not applied", c->ip_hosts,
			    OMCID_IP_HOSTS_MAX);
		say(user, l);
	}
	if (c->xf.ip_hosts) {
		if (c->xf.ip_hosts_no_base)
			snprintf(l, sizeof l, "[omcid] ip_hosts=%u: the MIB file has no IP host config data instance 0, none added",
				    (unsigned)c->xf.ip_hosts);
		else
			snprintf(l, sizeof l, "[omcid] Patching MIB: ip_hosts=%u (IP host config data instances 0-%u)",
				    (unsigned)c->xf.ip_hosts, (unsigned)c->xf.ip_hosts - 1u);
		say(user, l);
	}
	if (c->dbg_bad) {
		snprintf(l, sizeof l, "[omcid] gpon.onu.omci_log_level '%s' is not a level 0-%d: omcid uses level %d", c->dbg_raw,
			    OMCID_LOG_LEVEL_MAX, OMCID_LOG_LEVEL_DEFAULT);
		say(user, l);
	}
	if (c->omcc_bad) {   /* W1036 */
		snprintf(l, sizeof l, "[omcid] gpon.onu.omcc_version '%s' is not an OMCC version omcid knows (128-134, 150, "
			    "160-164, 176-180): ignored, as if empty (" CO_OMCC_STOCK_ELSE ")", c->omcc_raw);
		say(user, l);
	}
	if (c->iop_bad_env || c->iop_bad_uci) {   /* W1036 */
		strbuf sb;
		sb_init(&sb, l, sizeof l);
		sb_puts(&sb, "[omcid] ");
		if (c->iop_bad_env)
			sb_printf(&sb, "the U-Boot variable omci_iop_mask '%s'%s", c->iop_env, c->iop_bad_uci ? " and " : " ");
		if (c->iop_bad_uci)
			sb_printf(&sb, "gpon.onu.omci_iop_mask '%s' ", c->iop_uci);
		sb_printf(&sb, "%s not a number (decimal, or hex after 0x): omcid uses the IOP option mask %s",
			  c->iop_bad_env && c->iop_bad_uci ? "are" : "is", c->iop_word);
		say(user, l);
	}
	if (c->xf.slot >= 0) {
		/* omcid.sh: "pon_slot=$mib_slot (0x$slot_hex)" — the option's own text (0x0e, 010 …), else the prx126 default */
		if (c->pon_slot[0] && !c->slot_bad)
			snprintf(l, sizeof l, "[omcid] Patching MIB: pon_slot=%s (0x%02x)", c->pon_slot, (unsigned)c->xf.slot);
		else
			snprintf(l, sizeof l, "[omcid] Patching MIB: pon_slot=%d (0x%02x)", c->xf.slot, (unsigned)c->xf.slot);
		say(user, l);
	}
	if (c->id.me6_version_set) {
		snprintf(l, sizeof l, "[omcid] Patching MIB: syncing Circuit Pack version to ont_version=%s", c->ont_version);
		say(user, l);
	}
	if (c->id.me6_all) {   /* TASKS #621: cp_hw_ver_sync 'all' (r657's shipped-off rule me6-identity) */
		snprintf(l, sizeof l, "[omcid] Patching MIB: circuit packs carry the identity (cp_hw_ver_sync=all)");
		say(user, l);
	}
}

/* ------------------------------------------------------------------------------------------------ the document */
/* W906 (W901 F10): rendered through the reply builder (omcid_rb.h) — JSON text for the file (omcid_rbjson.c), a blob_buf for
 * the ubus `status` reply: ONE renderer; the numbers typed by value and "" as null (omcid_rb_num / omcid_rb_kstr) */
static const char *base_of(const char *p)
{
	const char *s = p ? strrchr(p, '/') : NULL;
	return s ? s + 1 : (p ? p : "");
}

static void edits(const struct omcid_rb_ops *rb, const char *name, const struct omcid_mib_xform *xf, u8 kind)
{
	rb->array_open(rb->u, name);
	for (u32 i = 0; i < xf->nedit; i++) {
		const struct omcid_xf_edit *e = &xf->edit[i];
		if (e->kind != kind)
			continue;
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", e->cls);
		if (kind == OMCID_XF_EDIT_MOVE) {
			rb->u32(rb->u, "from", e->from);
			rb->u32(rb->u, "to", e->to);
		} else {
			rb->u32(rb->u, "instance", e->to);
			if (kind != OMCID_XF_EDIT_ADD) {
				rb->u32(rb->u, "attr", e->attr);
				rb->hex(rb->u, "hex", e->bytes, e->len);
			}
		}
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
}

/* TASKS #621: what omcid sets of the identity, where each value comes from, and the configured values it presents (hex,
 * D12 personal; null = not from the configuration: the EEPROM / the template / the env is the source — `omci_pipe meadg`
 * reads what the MIB holds). */
static void hexn(const struct omcid_rb_ops *rb, const char *k, bool set, const u8 *b, u32 n)
{
	if (set)
		rb->hex(rb->u, k, b, n);
	else
		rb->null(rb->u, k);
}

static void ident_render(const struct omcid_rb_ops *rb, const struct omcid_cfg *c)
{
	static const char *const me6n[] = { "off", "version", "all" };
	static const char *const vsrc[] = { "eeprom", "uci", "refused" };
	static const char *const csrc[] = { "env", "uci", "refused" };   /* OMCID_CRED_* */
	const struct omcid_ident *id = &c->id;
	bool on = c->from_uci && id->on;
	rb->boolean(rb->u, "applied", on);
	rb->str(rb->u, "me6", on ? me6n[id->me6 % 3u] : "off");
	rb->boolean(rb->u, "old_format", false);   /* #658 D2: no old format any more — a v1 field is never removed */
	if (!on) {
		rb->null(rb->u, "sources");
		rb->null(rb->u, "presented");
		return;
	}
	/* "logical": the LOID pair's SOURCE (D37); its VALUE is presented.logical (D38, W815: in clear inside the unit; schema
	 * class secret — every stripper removes it from a report, consent or not) */
	rb->table_open(rb->u, "sources");
	rb->str(rb->u, "vendor_id", vsrc[id->vendor_src % 3u]);
	rb->str(rb->u, "equipment_id", id->equip_pad ? "uci_pad" : vsrc[id->equip_src % 3u]);
	rb->str(rb->u, "ont_version", id->version_set ? "uci" : "template");
	rb->str(rb->u, "tm_option", id->tm >= 0 ? "uci" : "template");
	rb->array_open(rb->u, "sw_version");
	rb->str(rb->u, NULL, id->sw_set[0] ? "uci" : "env");
	rb->str(rb->u, NULL, id->sw_set[1] ? "uci" : "env");
	rb->array_close(rb->u);
	rb->array_open(rb->u, "logical");
	rb->str(rb->u, NULL, csrc[id->cred_src[0] % 3u]);
	rb->str(rb->u, NULL, csrc[id->cred_src[1] % 3u]);
	rb->array_close(rb->u);
	rb->table_close(rb->u);
	rb->table_open(rb->u, "presented");
	hexn(rb, "vendor_id", id->vendor_src == OMCID_ID_CONFIG, id->vendor, 4);
	hexn(rb, "equipment_id", id->equip_src == OMCID_ID_CONFIG || id->equip_pad, id->equip, 20);
	hexn(rb, "ont_version", id->version_set, id->version, 14);
	if (id->tm >= 0)
		omcid_rb_num(rb, "tm_option", id->tm);
	else
		rb->null(rb->u, "tm_option");
	rb->array_open(rb->u, "sw_version");
	for (u32 i = 0; i < 2; i++)
		hexn(rb, NULL, id->sw_set[i], id->sw[i], 14);
	rb->array_close(rb->u);
	/* D38 (W815): the LOID pair omcid presents from the configuration (ONU-G attrs 10 / 11: 24 / 12 bytes); null = not from
	 * the configuration (the env, read as stock2 does) */
	rb->array_open(rb->u, "logical");
	for (u32 i = 0; i < 2; i++)
		hexn(rb, NULL, id->cred_src[i] == OMCID_CRED_CONFIG, (const u8 *)id->cred[i], i ? 12u : 24u);
	rb->array_close(rb->u);
	rb->table_close(rb->u);
}

void omcid_cfg_render(const struct omcid_rb_ops *rb, const struct omcid_cfg *c, const struct omcid_opts *o,
		      const struct omcid_doc_state *st)
{
	const struct omcid_mib_xform *xf = &c->xf;
	const char *path = o->mib_path ? o->mib_path : "/etc/mib.ini";
	rb->u32(rb->u, "version", 1);
	rb->str(rb->u, "config", c->from_uci ? "uci" : "argv");
	/* the MIB */
	rb->table_open(rb->u, "mib");
	omcid_rb_kstr(rb, "template", base_of(path));
	omcid_rb_kstr(rb, "path", path);
	rb->str(rb->u, "source", omcid_src_name(c->from_uci ? c->tmpl_src : (o->mib_path ? OMCID_SRC_ARGV : OMCID_SRC_DEFAULT)));
	omcid_rb_kstr(rb, "env", c->mib_env);
	omcid_rb_kstr(rb, "uci", c->mib_uci);
	omcid_rb_kstr(rb, "uni_type", c->uni_type);
	omcid_rb_kstr(rb, "veip_layout", c->veip_layout);
	rb->array_open(rb->u, "transforms");
	if (c->from_uci) {
		static const char *const names[] = { "identity", "veip_prx126", "pon_slot", "me6_version", "ip_hosts" };
		bool on[5] = { c->id.vendor_src == OMCID_ID_CONFIG || c->id.equip_src == OMCID_ID_CONFIG || c->id.equip_pad ||
			       c->id.version_set || c->id.me6_all, xf->prx126, xf->slot >= 0, c->id.me6_version_set,
			       xf->ip_hosts != 0 };
		for (u32 i = 0; i < 5; i++)
			if (on[i])
				rb->str(rb->u, NULL, names[i]);
	}
	rb->array_close(rb->u);
	if (c->from_uci && xf->slot >= 0)
		omcid_rb_num(rb, "slot", xf->slot);
	else
		rb->null(rb->u, "slot");
	rb->boolean(rb->u, "slot_ignored", c->slot_bad);
	/* W866: the IP hosts asked for (null = none: unset, 1, or ignored) and whether the setting was ignored */
	if (c->from_uci && xf->ip_hosts)
		rb->u32(rb->u, "ip_hosts", xf->ip_hosts);
	else
		rb->null(rb->u, "ip_hosts");
	rb->boolean(rb->u, "ip_hosts_ignored", c->ip_hosts_bad);
	if (st->loaded < 0)
		rb->null(rb->u, "loaded");
	else
		rb->boolean(rb->u, "loaded", st->loaded != 0);
	if (st->loaded > 0)
		rb->u32(rb->u, "mes", st->mes);
	else
		rb->null(rb->u, "mes");
	omcid_rb_kstr(rb, "error", st->error);
	rb->u32(rb->u, "builds", xf->builds);
	rb->table_open(rb->u, "edits");
	edits(rb, "moved", xf, OMCID_XF_EDIT_MOVE);
	edits(rb, "values", xf, OMCID_XF_EDIT_VALUE);
	edits(rb, "identity", xf, OMCID_XF_EDIT_IDENT);
	edits(rb, "added", xf, OMCID_XF_EDIT_ADD);
	rb->boolean(rb->u, "truncated", xf->edit_trunc);
	rb->table_close(rb->u);
	rb->table_close(rb->u);
	/* the other keys: the effective value (after the parse) + where it came from */
	rb->table_open(rb->u, "omcc_version");
	rb->u32(rb->u, "value", o->omcc);
	rb->str(rb->u, "source", omcid_src_name(c->omcc_src));
	omcid_rb_kstr(rb, "rejected", c->omcc_bad ? c->omcc_raw : NULL);   /* W1036: the stored text the registry refuses */
	/* TASKS #707: what ONU2-G attribute 2 tells the OLT — the device's or the stack's version where one applies (presented_by
	 * device / stack), else the one omcid runs (null; an -o omcid does not know is told as 0x82, omcid_omcc_version_set) */
	{
		bool by = c->from_uci && c->id.omcc >= 0;
		rb->u32(rb->u, "presented", by ? (u32)c->id.omcc : co_omcc_known(o->omcc) ? o->omcc : 0x82u);
		omcid_rb_kstr(rb, "presented_by", !by ? NULL : c->omcc_by == OMCID_OMCC_BY_STACK ? "stack" : "device");
	}
	rb->table_close(rb->u);
	rb->table_open(rb->u, "iop_mask");
	rb->u32(rb->u, "value", o->iop_mask);
	rb->str(rb->u, "source", omcid_src_name(c->iop_src));
	omcid_rb_kstr(rb, "env", c->iop_env);
	omcid_rb_kstr(rb, "uci", c->iop_uci);
	/* W1036: which of the two the number grammar refused (null = none) */
	omcid_rb_kstr(rb, "rejected", c->iop_bad_env && c->iop_bad_uci ? "env,uci" : c->iop_bad_env ? "env" :
		      c->iop_bad_uci ? "uci" : NULL);
	rb->table_close(rb->u);
	rb->table_open(rb->u, "lct");
	if (o->lct_port != 0xFFu)
		rb->u32(rb->u, "port", o->lct_port);
	else
		rb->null(rb->u, "port");
	omcid_rb_kstr(rb, "device", c->lct_dev_set ? c->lct_dev : "");
	rb->str(rb->u, "source", omcid_src_name(c->lct_src));
	rb->table_close(rb->u);
	rb->table_open(rb->u, "log");
	if (o->dbg_level >= 0)
		omcid_rb_num(rb, "level", o->dbg_level);
	else
		rb->null(rb->u, "level");
	rb->str(rb->u, "level_source", omcid_src_name(c->dbg_src));
	omcid_rb_kstr(rb, "level_rejected", c->dbg_bad ? c->dbg_raw : NULL);   /* W855: the stored text that is not a level */
	omcid_rb_kstr(rb, "target", o->log_path ? o->log_path : "");
	rb->str(rb->u, "target_source", omcid_src_name(c->log_src));
	rb->table_close(rb->u);
	rb->table_open(rb->u, "identity");
	omcid_rb_kstr(rb, "vendor_id", c->vendor_id);
	omcid_rb_kstr(rb, "ont_version", c->ont_version);
	omcid_rb_kstr(rb, "equipment_id", c->equipment_id);
	rb->boolean(rb->u, "cp_hw_ver_sync", c->id.me6 != OMCID_ME6_OFF);
	ident_render(rb, c);
	rb->table_close(rb->u);
	/* TASKS #687 (W1064): the persona in force, and what the OLT got from it that the module does not do (omcid_persona.h) */
	{
		/* W1153: the owner's choice beside it (a start from the command line reads no option: automatic, nothing matched) */
		const struct omcid_persona_choice ch = { c->persona_by, c->persona_generic, c->persona_bad, c->persona_opt,
							 c->persona_auto, c->persona_auto_id, c->persona_idmatch };
		static const struct omcid_persona_choice none = { OMCID_PBY_AUTO, false, false, "", NULL, NULL, -1 };
		omcid_persona_render(rb, omcid_cfg_persona(c), c->from_uci && c->persona_seen && !c->persona ?
				     c->persona_why : NULL, c->persona_ignored, c->persona_nignored, c->from_uci ? c->serial_prefix : "",
				     omcid_cfg_stack(c), c->from_uci ? c->lib : omcid_library_current(), c->from_uci ? &ch : &none);
	}
	/* TASKS #620: the reload interface (config_onu and rpcd test `interface.reload` before they call it — an older omcid's
	 * document has none), this start, the re-registrations, the last reload */
	rb->table_open(rb->u, "interface");
	rb->u32(rb->u, "reload", 1);
	rb->boolean(rb->u, "ubus", st->ubus);
	rb->table_close(rb->u);
	rb->table_open(rb->u, "start");
	rb->str(rb->u, "kind", st->start_kind ? st->start_kind : "boot");
	rb->boolean(rb->u, "line_cycled", st->start_cycled);
	omcid_rb_kstr(rb, "dying_gasp_result", st->start_dg);   /* TASKS #688: the cycle's Dying_Gasp (null: no cycle) */
	rb->u64(rb->u, "mono_ms", st->start_mono_ms);           /* TASKS #702 item 7: when this omcid started (stored once) */
	rb->table_close(rb->u);
	rb->table_open(rb->u, "reregistrations");
	rb->u32(rb->u, "count", st->rr_count);
	rb->boolean(rb->u, "active", st->rr_active);
	if (!st->rr_have) {
		rb->null(rb->u, "last");
	} else {
		rb->table_open(rb->u, "last");
		rb->u32(rb->u, "mono_s", st->rr_mono_s);
		omcid_rb_kstr(rb, "by", st->rr_by);
		rb->array_open(rb->u, "reasons");
		for (u32 i = 0; i < st->rr_n && i < OMCID_DOC_RR_MAX; i++)
			rb->str(rb->u, NULL, st->rr_reasons[i]);
		rb->array_close(rb->u);
		if (st->rr_active)
			rb->null(rb->u, "ms");
		else
			rb->u32(rb->u, "ms", st->rr_ms);
		omcid_rb_kstr(rb, "result", st->rr_active ? "" : st->rr_result);
		omcid_rb_kstr(rb, "line", st->rr_active ? "" : st->rr_line);
		omcid_rb_kstr(rb, "credentials", st->rr_cred);
		omcid_rb_kstr(rb, "dying_gasp_result", st->rr_active ? "" : st->rr_dg);   /* TASKS #688 (null: not switched off) */
		rb->table_close(rb->u);
	}
	rb->table_close(rb->u);
	if (!st->rl_have) {
		rb->null(rb->u, "last_reload");
	} else {
		rb->table_open(rb->u, "last_reload");
		rb->u32(rb->u, "mono_s", st->rl_mono_s);
		omcid_rb_kstr(rb, "by", st->rl_by);
		rb->array_open(rb->u, "live");
		for (u32 i = 0; i < st->rl_nlive && i < 4; i++)
			rb->str(rb->u, NULL, st->rl_live[i]);
		rb->array_close(rb->u);
		rb->array_open(rb->u, "refused");
		for (u32 i = 0; i < st->rl_nref && i < 4; i++) {
			rb->table_open(rb->u, NULL);
			omcid_rb_kstr(rb, "key", st->rl_ref_key[i]);
			omcid_rb_kstr(rb, "why", st->rl_ref_why[i]);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
		rb->boolean(rb->u, "reregistered", st->rl_rereg);
		rb->table_close(rb->u);
	}
	/* TASKS #666 (OMCID-FIX(mib build fallback)): the MIB could not be built from the configuration — what runs instead */
	if (!st->fb_have) {
		rb->null(rb->u, "mib_fallback");
	} else {
		rb->table_open(rb->u, "mib_fallback");
		rb->str(rb->u, "when", st->fb_when ? st->fb_when : "start");
		rb->str(rb->u, "running", st->fb_running ? st->fb_running : "none");
		rb->u32(rb->u, "mono_s", st->fb_mono_s);
		omcid_rb_num(rb, "rc", st->fb_rc);
		if (st->fb_line)
			rb->u32(rb->u, "line", st->fb_line);
		else
			rb->null(rb->u, "line");
		omcid_rb_kstr(rb, "error", st->fb_error);
		omcid_rb_kstr(rb, "template", st->fb_template);
		rb->u32(rb->u, "omcc", st->fb_omcc);
		rb->table_close(rb->u);
	}
}
