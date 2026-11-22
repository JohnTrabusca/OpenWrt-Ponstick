/* SPDX-License-Identifier: GPL-2.0-only */
/* sid_core.c — `omng stick_id`'s PURE core: the three verdicts, the safety line and the two renderings (sid.h). */
#include "sid.h"
#include "omng_status.h"
#include "sfp_img.h"
#include <stdio.h>
#include <string.h>

#include "sticks_gen.h"

void sid_error(struct sid_out *o, const char *code)
{
	for (u32 i = 0; i < o->nerrs; i++)
		if (str_eq(o->errs[i], code)) return;
	if (o->nerrs < SID_MAX_ERRS) o->errs[o->nerrs++] = code;
	else o->errs[SID_MAX_ERRS - 1] = "errors_truncated";
}

static bool is_alnum(char c) { return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'); }
static bool is_digit(char c) { return c >= '0' && c <= '9'; }
static bool is_hex(char c) { return is_digit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'); }
static char upper(char c) { return (c >= 'a' && c <= 'z') ? (char)(c - 32) : c; }

static bool eqn(const char *a, u32 al, const char *b)
{
	u32 bl = (u32)strlen(b);
	return al == bl && !memcmp(a, b, al);
}

/* ------------------------------------------------------------------------------------------------ inputs */
u32 sid_env_parse_text(const char *text, u32 len, struct sid_kv *kv, u32 cap, bool *cut)
{
	u32 n = 0, i = 0;
	*cut = false;
	while (i < len) {
		u32 s = i;
		while (i < len && text[i] != '\n') i++;
		u32 e = i;
		if (i < len) i++;
		if (e > s && text[e - 1] == '\r') e--;
		u32 q = s;
		while (q < e && text[q] != '=') q++;
		if (q == e || q == s) continue;                        /* no '=' or an empty name */
		if (n == cap) { *cut = true; break; }
		kv[n].k = text + s;
		kv[n].kl = q - s;
		kv[n].v = text + q + 1;
		kv[n].vl = e - q - 1;
		n++;
	}
	return n;
}

const char *sid_env_get(const struct sid_in *in, const char *k, u32 *vl)
{
	for (u32 i = 0; i < in->nenv; i++)
		if (eqn(in->env[i].k, in->env[i].kl, k)) {
			if (vl) *vl = in->env[i].vl;
			return in->env[i].v;
		}
	return NULL;
}

u32 sid_mtdparts(const char *cmdline, u32 len, struct sid_mtdpart *parts, u32 cap, const char **val, u32 *vlen)
{
	/* the LAST mtdparts= word (the kernel's own parse keeps the last one too) and its sflash device — lib/mtd's parser (W908) */
	struct mtdparts_part p[SID_MAX_PARTS];
	size_t vl;
	*val = NULL;
	*vlen = 0;
	if (!cmdline) return 0;
	const char *v = mtdparts_value(cmdline, len, &vl);
	if (!v) return 0;
	*val = v;
	*vlen = (u32)vl;
	int n = mtdparts_parse(v, vl, p, cap < SID_MAX_PARTS ? cap : SID_MAX_PARTS);
	if (n <= 0) return 0;
	for (int i = 0; i < n; i++) {
		if (p[i].size % 1024) return 0;                         /* a partition is whole KiB on these boards */
		parts[i].size_k = (u32)(p[i].size / 1024);
		parts[i].rest = p[i].rest;
	}
	return (u32)n;
}

/* ------------------------------------------------------------------------------------------------ board */
static void hexs(const u8 *b, u32 n, char *out)
{
	static const char h[] = "0123456789abcdef";
	for (u32 i = 0; i < n; i++) {
		out[2 * i] = h[b[i] >> 4];
		out[2 * i + 1] = h[b[i] & 15];
	}
	out[2 * n] = 0;
}

static void eval_board(const struct sid_in *in, struct sid_out *o)
{
	o->uboot_row = o->map_row = o->board_row = -1;
	o->uboot_known = in->uboot_read;
	if (in->uboot_read) {
		char hx[65];
		hexs(in->uboot_sha256, 32, hx);
		for (u32 r = 0; r < SID_NBOARDS && o->uboot_row < 0; r++)
			for (u32 j = 0; j < SID_BOARDS[r].nsha; j++)
				if (str_eq(SID_BOARDS[r].sha[j], hx)) { o->uboot_row = (int)r; break; }
	}
	o->nparts = sid_mtdparts(in->cmdline, in->cmdline_len, o->parts, SID_MAX_PARTS, &o->mtdparts, &o->mtdparts_len);
	o->map_source = o->nparts ? "uboot" : "none";
	if (in->cmdline && o->mtdparts && !o->nparts) sid_error(o, "mtdparts_unparsable");
	for (u32 r = 0; r < SID_NBOARDS && o->map_row < 0 && o->nparts; r++)
		for (u32 m = 0; m < SID_BOARDS[r].nmaps; m++) {
			if (SID_BOARDS[r].nparts[m] != o->nparts) continue;
			bool same = true;
			for (u32 i = 0; i < o->nparts && same; i++)
				same = !o->parts[i].rest && o->parts[i].size_k == SID_BOARDS[r].maps[m][i];
			if (same) { o->map_row = (int)r; break; }
		}
	/* W1183: S1's row converted (sticks.json boards[].converted): its converted flash map AND every env value of that
	 * conversion, exact — then the map is that row's layout, never another board's (the G-010S-A's converted map is the
	 * Source Photonics row's map; without the env values it stays a conflict) */
	o->converted = false;
	if (o->uboot_row >= 0 && SID_BOARDS[o->uboot_row].nconv_parts && o->nparts == SID_BOARDS[o->uboot_row].nconv_parts) {
		const struct sid_board_row *b = &SID_BOARDS[o->uboot_row];
		bool same = true;
		for (u32 i = 0; i < o->nparts && same; i++)
			same = !o->parts[i].rest && o->parts[i].size_k == b->conv_map[i];
		for (u32 k = 0; k < b->nconv_env && same; k++) {
			u32 vl = 0;
			const char *v = sid_env_get(in, b->conv_key[k], &vl);
			same = v && vl == strlen(b->conv_val[k]) && !memcmp(v, b->conv_val[k], vl);
		}
		if (same) {
			o->converted = true;
			o->map_row = o->uboot_row;
		}
	}
	if (o->uboot_row >= 0 && o->map_row >= 0) {
		if (o->uboot_row == o->map_row) {
			o->board_verdict = "certain";
			o->board_row = o->uboot_row;
		} else
			o->board_verdict = "conflicting";
	} else if (o->uboot_row >= 0 || o->map_row >= 0) {
		o->board_verdict = "likely";
		o->board_row = o->uboot_row >= 0 ? o->uboot_row : o->map_row;
	} else
		o->board_verdict = "unknown";
}

/* ------------------------------------------------------------------------------------------------ eeprom + safety */
/* "<boot_id> chip|none|nobus|other a0=<0..255>|a0=? [acks=<2 hex>]" — what `sfp_i2c -d yes` wrote (sfp_i2c.c hw_record; the
 * acks token and `other` since W1169, a record without them is r678's form) */
static s32 hex2(const char *t, u32 n)
{
	if (n != 2 || !is_hex(t[0]) || !is_hex(t[1])) return -1;
	u32 v = 0;
	for (u32 i = 0; i < 2; i++) {
		char c = t[i];
		v = v * 16 + (u32)(is_digit(c) ? c - '0' : (upper(c) - 'A' + 10));
	}
	return (s32)v;
}

static void eval_record(const struct sid_in *in, struct sid_out *o)
{
	o->record = "absent";
	o->probe = NULL;
	o->rec_a0 = -1;
	o->rec_acks = -1;
	if (!in->hw_rec) return;
	const char *p = in->hw_rec, *end = p + in->hw_rec_len;
	const char *t[4];
	u32 tl[4], nt = 0;
	while (p < end && nt < 5) {
		while (p < end && (*p == ' ' || *p == '\n')) p++;
		if (p == end) break;
		const char *s = p;
		while (p < end && *p != ' ' && *p != '\n') p++;
		if (nt == 4) { nt = 5; break; }
		t[nt] = s;
		tl[nt] = (u32)(p - s);
		nt++;
	}
	const char *res = NULL;
	s32 acks = -1;
	if (nt == 4 && tl[3] == 7 && !memcmp(t[3], "acks=", 5)) acks = hex2(t[3] + 5, 2);
	if (nt == 3 || (nt == 4 && acks >= 0)) {
		if (eqn(t[1], tl[1], "chip")) res = "chip";
		else if (eqn(t[1], tl[1], "none")) res = "none";
		else if (eqn(t[1], tl[1], "nobus")) res = "nobus";
		else if (nt == 4 && eqn(t[1], tl[1], "other")) res = "other";
	}
	s32 a0 = -2;
	if (res && tl[2] >= 4 && !memcmp(t[2], "a0=", 3)) {
		if (tl[2] == 4 && t[2][3] == '?') a0 = -1;
		else if (tl[2] <= 6) {
			u32 v = 0;
			bool ok = true;
			for (u32 i = 3; i < tl[2]; i++) {
				if (!is_digit(t[2][i])) ok = false;
				else v = v * 10 + (u32)(t[2][i] - '0');
			}
			if (ok && v <= 255) a0 = (s32)v;
		}
	}
	if (!res || a0 == -2) {
		o->record = "malformed";
		sid_error(o, "hw_record_malformed");
		return;
	}
	if (!in->boot_id || !*in->boot_id || !eqn(t[0], tl[0], in->boot_id)) {
		o->record = "other_boot";
		return;
	}
	o->record = "this_boot";
	o->probe = res;
	o->rec_a0 = a0;
	o->rec_acks = acks;
}

/* sfp_i2c.json's "eeprom_addr": [A0, A2] (the daemon's start-time read) — a targeted scan, not a JSON parser */
static s32 json_a0(const char *j, u32 n)
{
	static const char key[] = "\"eeprom_addr\":";
	const u32 kl = sizeof key - 1;
	if (!j) return -1;
	for (u32 i = 0; i + kl < n; i++) {
		if (memcmp(j + i, key, kl)) continue;
		u32 p = i + kl;
		while (p < n && j[p] == ' ') p++;
		if (p >= n || j[p] != '[') return -1;
		p++;
		while (p < n && j[p] == ' ') p++;
		u32 v = 0, d = 0;
		while (p < n && is_digit(j[p]) && d < 4) { v = v * 10 + (u32)(j[p] - '0'); p++; d++; }
		if (!d || d == 4 || v > 255 || p >= n || (j[p] != ',' && j[p] != ' ')) return -1;
		return (s32)v;
	}
	return -1;
}

/* one printable string directly inside a named sfp_i2c.json object; escapes and nested content are not identity text */
static bool json_obj_text(const char *j, u32 n, const char *object, const char *name, char *out, u32 cap)
{
	char key[40];
	size_t olen = strlen(object);
	if (!j || !olen || snprintf(key, sizeof key, "\"%s\":", name) >= (int)sizeof key) return false;
	for (u32 i = 0; i + olen < n; i++) {
		if (memcmp(j + i, object, olen)) continue;
		u32 end = i + (u32)olen;
		while (end < n && j[end] != '}') end++;
		if (end == n) return false;
		u32 kl = (u32)strlen(key);
		for (u32 p = i + (u32)olen; p + kl < end; p++) {
			if (memcmp(j + p, key, kl)) continue;
			p += kl;
			while (p < end && j[p] == ' ') p++;
			if (p == end || j[p++] != '"') return false;
			u32 k = 0;
			while (p < end && j[p] != '"') {
				unsigned char c = (unsigned char)j[p++];
				if (c < 0x20 || c >= 0x7f || c == '\\' || k + 1 >= cap) return false;
				out[k++] = (char)c;
			}
			if (p == end || !k) return false;
			out[k] = 0;
			return true;
		}
		return false;
	}
	return false;
}

static bool json_identity_text(const char *j, u32 n, const char *name, char *out, u32 cap)
{
	return json_obj_text(j, n, "\"identity\":", name, out, cap);
}

static void eval_eeprom(const struct sid_in *in, struct sid_out *o)
{
	eval_record(in, o);
	o->json_a0 = json_a0(in->sfp_json, in->sfp_json_len);
	if (in->sfp_json && o->json_a0 < 0) sid_error(o, "sfp_json_no_eeprom_addr");
	if (str_eq(o->record, "this_boot")) {
		o->eeprom_basis = "boot_probe";
		/* W1169: `other` = a device answered on i2c-0 that holds no SFF A0h — the check cannot say which EEPROM the host reads */
		o->eeprom_verdict = str_eq(o->probe, "chip") ? "chip" : str_eq(o->probe, "none") ? "emulated" :
				    str_eq(o->probe, "other") ? "undetermined" : "not_measured";
	} else if (o->json_a0 >= 0x80) {
		o->eeprom_basis = "a0_address";                     /* the daemon found A0h switched off: a chip serves it */
		o->eeprom_verdict = "chip";
	} else if (o->json_a0 == 0x50) {
		o->eeprom_basis = "a0_address";
		o->eeprom_verdict = "emulated";
	} else {
		o->eeprom_basis = "none";
		o->eeprom_verdict = "not_measured";
	}
	/* W1060: "no chip answered" proves only that none answers on the SoC's own bus (GPIO 37/38); it is "emulated" when the env also
	 * holds the stored A0h image the emulation serves (sfp_a0_low_128: every Huawei and FS unit of ours and of the testers). Two
	 * units whose env carries a G-010S-P's history — no stored A0h image, Source Photonics MAC, one with Nokia's G-010S-P firmware
	 * version 3FE56853BOPD09 (Daniil's friend, 2026-10-24) — read "none" too (sudo r674: "5 of 5 reads failed"), so without that
	 * image the EEPROM is not decided (DATA: STICK_IDENTIFICATION.md §1.4) */
	if (str_eq(o->eeprom_verdict, "emulated") && in->env_readable && !sid_env_get(in, "sfp_a0_low_128", NULL))
		o->eeprom_verdict = "undetermined";
	/* the safety line: a chip present and OUR A0h at 0x50 (either source) = two slaves at one address; undetermined = a chip may
	 * be there beside our A0h: unknown */
	if (str_eq(o->eeprom_verdict, "undetermined")) o->safety = "unknown";
	else if (!str_eq(o->eeprom_verdict, "chip")) o->safety = "not_applicable";
	else if (o->rec_a0 == 0x50 || o->json_a0 == 0x50) o->safety = "collision";
	else if (o->rec_a0 >= 0x80 || o->json_a0 >= 0x80) o->safety = "ok";
	else o->safety = "unknown";
	if (str_eq(o->eeprom_verdict, "chip")) {
		(void)json_identity_text(in->sfp_json, in->sfp_json_len, "vendor", o->physical_vendor, sizeof o->physical_vendor);
		o->physical_identity = json_identity_text(in->sfp_json, in->sfp_json_len, "part_number",
							 o->physical_pn, sizeof o->physical_pn);
	}
}

/* ------------------------------------------------------------------------------------------------ maker */
static const struct sid_vendor_row *vendor_row(const char *id, u32 n)
{
	for (u32 i = 0; i < SID_NVENDORS; i++)
		if (strlen(SID_VENDORS[i].id) == n && !memcmp(SID_VENDORS[i].id, id, n)) return &SID_VENDORS[i];
	return NULL;
}

/* the first 4 characters when they are 4 printable alnum (a GPON serial's vendor code), else "" */
static void vcode(const char *v, u32 vl, char out[5])
{
	out[0] = 0;
	if (!v || vl < 4) return;
	for (u32 i = 0; i < 4; i++)
		if (!is_alnum(v[i])) return;
	memcpy(out, v, 4);
	out[4] = 0;
}

/* V<digits>R<digits> then [A-Za-z0-9] up to cap-1: the source version of a swlog line */
static bool vrp_version(const char *v, u32 vl, char *out, u32 cap)
{
	if (vl < 4 || v[0] != 'V' || !is_digit(v[1])) return false;
	u32 i = 1;
	while (i < vl && is_digit(v[i])) i++;
	if (i >= vl || v[i] != 'R' || i + 1 >= vl || !is_digit(v[i + 1])) return false;
	u32 n = 0;
	while (n < vl && n + 1 < cap && is_alnum(v[n])) { out[n] = v[n]; n++; }
	out[n] = 0;
	return true;
}

static u32 mark_matches(const struct sid_in *in, struct sid_out *o, u32 m)
{
	const struct sid_mark_row *r = &SID_MARKS[m];
	u32 hits = 0;
	if (r->without && sid_env_get(in, r->without, NULL)) return 0;   /* the mark's own exclusion (sticks.json `without`) */
	if (r->kind == SID_MK_KEY_VENDOR) {
		u32 vl = 0;
		const char *v = sid_env_get(in, r->key, &vl);
		if (!v) return 0;
		char code[5];
		vcode(v, vl, code);
		if (code[0] && !str_eq(code, r->vendor)) {          /* a readable code of another vendor: listed, not counted */
			o->gserial_odd = true;
			memcpy(o->gserial_code_buf, code, 5);
			o->gserial_code = o->gserial_code_buf;
			return 0;
		}
		if (code[0]) {
			memcpy(o->gserial_code_buf, code, 5);
			o->gserial_code = o->gserial_code_buf;
		}
		return 1;
	}
	if (r->kind == SID_MK_KEY_PREFIX_VERSION) {
		u32 pl = (u32)strlen(r->key), ml = (u32)strlen(r->marker);
		for (u32 i = 0; i < in->nenv; i++) {
			const struct sid_kv *e = &in->env[i];
			if (e->kl <= pl || memcmp(e->k, r->key, pl)) continue;
			bool digits = true;
			for (u32 j = pl; j < e->kl; j++) digits = digits && is_digit(e->k[j]);
			if (!digits) continue;
			o->nswlog++;
			for (u32 j = 0; j + ml < e->vl; j++)
				if (!memcmp(e->v + j, r->marker, ml)) {
					char ver[24];
					if (vrp_version(e->v + j + ml, e->vl - j - ml, ver, sizeof ver)) {
						if (!hits) memcpy(o->swlog_version, ver, sizeof ver);
						hits++;
					}
					break;
				}
		}
		return hits;
	}
	if (r->kind == SID_MK_KEY_VALUE_PREFIX) {              /* W1169: the key's value starts with the marker */
		u32 vl = 0, ml = (u32)strlen(r->marker);
		const char *v = sid_env_get(in, r->key, &vl);
		return v && vl >= ml && !memcmp(v, r->marker, ml) ? 1 : 0;
	}
	for (u32 k = 0; k < r->nkeys; k++)
		if (sid_env_get(in, r->keys[k], NULL)) hits++;
	return hits;
}

static void eval_maker(const struct sid_in *in, struct sid_out *o)
{
	o->maker_vendor = NULL;
	if (!in->env_readable) { o->maker_verdict = "unknown"; return; }
	const char *vend[SID_NMARKS];
	u32 cnt[SID_NMARKS], nv = 0;
	for (u32 m = 0; m < SID_NMARKS && m < ARRAY_LEN(o->mark_hit); m++) {
		u32 h = mark_matches(in, o, m);
		o->mark_hit[m] = h;
		if (!h) continue;
		/* ONE mark however many entries carry it (swlog_0, swlog_1… are one writer's log): weight 1 */
		u32 w = h ? 1 : 0;
		u32 i = 0;
		while (i < nv && !str_eq(vend[i], SID_MARKS[m].vendor)) i++;
		if (i == nv) { vend[nv] = SID_MARKS[m].vendor; cnt[nv] = 0; nv++; }
		cnt[i] += w;
	}
	if (nv == 0) o->maker_verdict = "unknown";
	else if (nv > 1) o->maker_verdict = "conflicting";
	else {
		o->maker_verdict = cnt[0] >= 2 ? "factory" : "probably";
		o->maker_vendor = vend[0];
	}
}

/* ------------------------------------------------------------------------------------------------ user_set */
static void eval_user(const struct sid_in *in, struct sid_out *o)
{
	u32 vl = 0;
	const char *v = sid_env_get(in, "nSerial", &vl);
	vcode(v, vl, o->nserial_code);
	o->oui[0] = 0;
	v = sid_env_get(in, "ethaddr", &vl);
	if (v && vl >= 8 && is_hex(v[0]) && is_hex(v[1]) && v[2] == ':' && is_hex(v[3]) && is_hex(v[4]) && v[5] == ':' &&
	    is_hex(v[6]) && is_hex(v[7])) {
		for (u32 i = 0; i < 8; i++) o->oui[i] = upper(v[i]);
		o->oui[8] = 0;
	}
	v = sid_env_get(in, "preboot", &vl);
	o->preboot_class = v ? "other" : "absent";
	for (u32 i = 0; v && i < SID_NPREBOOT; i++)
		if (eqn(v, vl, SID_PREBOOT[i].value)) { o->preboot_class = SID_PREBOOT[i].id; break; }
	/* the USER-class text of the env's stored emulated A0h image; the physical chip's identity is parsed separately above */
	o->eeprom_text = false;
	v = sid_env_get(in, "sfp_a0_low_128", &vl);
	if (v && vl < 2048) {
		char s[2048];
		u8 img[SFP_IMG];
		u32 dec = 0;
		memcpy(s, v, vl);
		s[vl] = 0;
		memset(img, 0, sizeof img);
		if (sfp_decode(s, img, &dec) == 0 && dec >= 56) {
			sfp_a0v_render(SFP_A0V_NAME, img, o->eeprom_vendor, sizeof o->eeprom_vendor);
			sfp_a0v_render(SFP_A0V_PN, img, o->eeprom_pn, sizeof o->eeprom_pn);
			o->eeprom_text = true;
		} else
			sid_error(o, "eeprom_image_undecodable");
	}
}

/* W1060: a verdict that names one kind of EEPROM (chip / emulated); not_measured and undetermined fit every model */
static bool eeprom_decided(const struct sid_out *o)
{
	return str_eq(o->eeprom_verdict, "chip") || str_eq(o->eeprom_verdict, "emulated");
}

static bool bytes_have(const char *buf, u32 len, const char *s)
{
	u32 ml = (u32)strlen(s);
	if (!buf || len < ml) return false;
	for (u32 j = 0; j + ml <= len; j++)
		if (!memcmp(buf + j, s, ml)) return true;
	return false;
}

/* the DT model holds `s` */
static bool dt_model_has(const struct sid_in *in, const char *s)
{
	return bytes_have(in->dt_model, in->dt_model_len, s);
}

static int a0_pn_char(char c)
{
	if (c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
	return (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ? c : -1;
}

static bool a0_pn_equal(const char *a, const char *b)
{
	for (;;) {
		int ca, cb;
		do { ca = a0_pn_char(*a++); } while (ca < 0 && a[-1]);
		do { cb = a0_pn_char(*b++); } while (cb < 0 && b[-1]);
		if (ca != cb) return false;
		if (ca < 0) return true;
	}
}

/* the physical EEPROM's exact part number outranks the maker heuristic, but never resolves a conflicting board silently */
static void eval_physical_model(struct sid_out *o)
{
	if (!o->physical_identity) return;
	int hb = -1, hm = -1;
	u32 hits = 0;
	for (u32 b = 0; b < SID_NBOARDS; b++)
		for (u32 m = 0; m < SID_BOARDS[b].nmodels; m++)
			if (SID_BOARDS[b].model_a0_pn[m] && a0_pn_equal(o->physical_pn, SID_BOARDS[b].model_a0_pn[m])) {
				hb = (int)b;
				hm = (int)m;
				hits++;
			}
	if (hits != 1) return;
	if (o->board_row >= 0 && o->board_row != hb) {
		sid_error(o, "eeprom_identity_board_conflict");
		return;
	}
	o->model = SID_BOARDS[hb].models[hm];
	o->model_basis = "eeprom_identity";
}

void sid_eval(const struct sid_in *in, struct sid_out *o)
{
	memset(o, 0, sizeof *o);
	for (u32 i = 0; i < in->nerrs; i++) sid_error(o, in->errs[i]);
	if (in->env_cut) sid_error(o, "env_truncated");
	if (dt_model_has(in, "PRX126") || dt_model_has(in, "PRX300") ||
	    bytes_have(in->cmdline, in->cmdline_len, "machtype=PRX126")) {
		o->is_prx300 = true;
		o->uboot_row = o->map_row = o->board_row = -1;
		o->uboot_known = in->uboot_read;
		o->nparts = sid_mtdparts(in->cmdline, in->cmdline_len, o->parts, SID_MAX_PARTS,
					 &o->mtdparts, &o->mtdparts_len);
		o->map_source = o->nparts ? "uboot" : "none";
		o->board_verdict = "certain";
		o->model = "MaxLinear PRX126 SFP PON";
		o->model_basis = "board";
		o->eeprom_verdict = "chip";
		o->eeprom_basis = "sysfs_i2c";
		o->record = "absent";
		o->rec_a0 = -1;
		o->rec_acks = -1;
		o->json_a0 = json_a0(in->sfp_json, in->sfp_json_len);
		o->safety = "ok";
		o->maker_verdict = "factory";
		o->maker_vendor = "MXL";
		eval_user(in, o);
		if (!json_obj_text(in->sfp_json, in->sfp_json_len, "\"identity_original\":", "vendor",
				   o->physical_vendor, sizeof o->physical_vendor))
			(void)json_identity_text(in->sfp_json, in->sfp_json_len, "vendor",
						 o->physical_vendor, sizeof o->physical_vendor);
		o->physical_identity =
			json_obj_text(in->sfp_json, in->sfp_json_len, "\"identity_original\":", "part_number",
				      o->physical_pn, sizeof o->physical_pn) ||
			json_identity_text(in->sfp_json, in->sfp_json_len, "part_number",
					   o->physical_pn, sizeof o->physical_pn);
		if (json_identity_text(in->sfp_json, in->sfp_json_len, "vendor",
				       o->eeprom_vendor, sizeof o->eeprom_vendor) ||
		    json_identity_text(in->sfp_json, in->sfp_json_len, "part_number",
				       o->eeprom_pn, sizeof o->eeprom_pn))
			o->eeprom_text = true;
		return;
	}
	eval_board(in, o);
	eval_eeprom(in, o);
	eval_maker(in, o);
	eval_user(in, o);
	/* built for: the DT model names none of the models that fit (board + EEPROM). Upstream's generic model, which the one
	 * image for every stick carries since 2026-11-10 (user: the DTS back to the original, "SFP - Lantiq Falcon SFP Stick"),
	 * names no stick: it is built for all of them. */
	o->built_for_differs = false;
	if (in->dt_model && in->dt_model_len && o->board_row >= 0 && !dt_model_has(in, "Lantiq Falcon SFP Stick")) {
		const struct sid_board_row *b = &SID_BOARDS[o->board_row];
		bool any = false;
		for (u32 i = 0; i < b->nmodels; i++) {
			bool fits = !eeprom_decided(o) || str_eq(b->model_eeprom[i], "unknown") ||
				    str_eq(b->model_eeprom[i], o->eeprom_verdict);
			if (fits && dt_model_has(in, b->models[i])) { any = true; break; }
		}
		o->built_for_differs = !any;
	}
	/* W1169 (TASKS #749): the one model name — fits the EEPROM verdict and carries the maker's vendor; else the only fit */
	o->model = o->model_basis = NULL;
	if (o->board_row >= 0) {
		const struct sid_board_row *b = &SID_BOARDS[o->board_row];
		int by_maker = -1, only = -1;
		u32 nfit = 0, nmaker = 0;
		for (u32 i = 0; i < b->nmodels; i++) {
			bool fits = !eeprom_decided(o) || str_eq(b->model_eeprom[i], "unknown") ||
				    str_eq(b->model_eeprom[i], o->eeprom_verdict);
			if (!fits) continue;
			nfit++;
			only = (int)i;
			if (o->maker_vendor && b->model_vendor[i] && str_eq(b->model_vendor[i], o->maker_vendor)) {
				nmaker++;
				by_maker = (int)i;
			}
		}
		if (nmaker == 1) {
			o->model = b->models[by_maker];
			o->model_basis = "maker";
		} else if (nfit == 1) {
			o->model = b->models[only];
			o->model_basis = "eeprom";
		}
	}
	eval_physical_model(o);
}

const char *sid_chipless_model(const struct sid_out *o)
{
	if (!str_eq(o->board_verdict, "certain") || o->board_row < 0 || !str_eq(o->maker_verdict, "factory") || !o->maker_vendor)
		return NULL;
	const struct sid_board_row *b = &SID_BOARDS[o->board_row];
	int hit = -1;
	u32 n = 0;
	for (u32 i = 0; i < b->nmodels; i++)
		if (b->model_vendor[i] && str_eq(b->model_vendor[i], o->maker_vendor)) {
			n++;
			hit = (int)i;
		}
	return (n == 1 && str_eq(b->model_eeprom[hit], "emulated")) ? b->models[hit] : NULL;
}

const char *sid_chip_model(const struct sid_out *o)
{
	if (!str_eq(o->board_verdict, "certain") || o->board_row < 0)
		return NULL;
	const struct sid_board_row *b = &SID_BOARDS[o->board_row];
	if (!b->nmodels)
		return NULL;
	for (u32 i = 0; i < b->nmodels; i++)
		if (!str_eq(b->model_eeprom[i], "chip"))
			return NULL;
	return b->models[0];
}

/* ------------------------------------------------------------------------------------------------ rendering */
static void jstr(strbuf *sb, const char *s) { if (s) omng_json_str(sb, s); else sb_puts(sb, "null"); }
static void jstrn(strbuf *sb, const char *s, u32 n) { if (s) omng_json_strn(sb, s, n); else sb_puts(sb, "null"); }
static void jint(strbuf *sb, s32 v) { if (v < 0) sb_puts(sb, "null"); else sb_putu(sb, (u32)v); }

static bool model_fits(const struct sid_out *o, const struct sid_board_row *b, u32 i)
{
	return !eeprom_decided(o) || str_eq(b->model_eeprom[i], "unknown") || str_eq(b->model_eeprom[i], o->eeprom_verdict);
}

/* a user value: printable ASCII only, at most 64 bytes (a firmware name), else null */
static void juser(strbuf *sb, const struct sid_in *in, const char *key)
{
	u32 vl = 0;
	const char *v = sid_env_get(in, key, &vl);
	if (!v) { sb_puts(sb, "null"); return; }
	if (vl > 64) vl = 64;
	for (u32 i = 0; i < vl; i++)
		if ((u8)v[i] < 0x20 || (u8)v[i] > 0x7e) { vl = i; break; }
	omng_json_strn(sb, v, vl);
}

static void jvendor(strbuf *sb, const char *code)
{
	const struct sid_vendor_row *r = (code && *code) ? vendor_row(code, (u32)strlen(code)) : NULL;
	jstr(sb, r ? r->name : NULL);
}

static const char *oui_name(const char *oui)
{
	for (u32 i = 0; i < SID_NOUIS; i++)
		if (str_eq(SID_OUIS[i].oui, oui)) {
			if (SID_OUIS[i].name) return SID_OUIS[i].name;
			const struct sid_vendor_row *r = vendor_row(SID_OUIS[i].vendor, (u32)strlen(SID_OUIS[i].vendor));
			return r ? r->name : NULL;
		}
	return NULL;
}

void sid_render_json(const struct sid_in *in, const struct sid_out *o, const struct sid_cost *c, strbuf *sb)
{
	omng_env_open(sb, SID_TOOL, SID_VERSION, c->pid);
	sb_puts(sb, ",\"" SID_TOOL "\":{\"version\":1");
	/* board */
	const struct sid_board_row *b = o->board_row >= 0 ? &SID_BOARDS[o->board_row] : NULL;
	sb_puts(sb, ",\"board\":{\"verdict\":");
	jstr(sb, o->board_verdict);
	sb_puts(sb, ",\"id\":");
	jstr(sb, b ? b->id : (o->is_prx300 ? "prx126" : NULL));
	sb_puts(sb, ",\"name\":");
	jstr(sb, b ? b->name : (o->is_prx300 ? "MaxLinear PRX126 SFP PON" : NULL));
	sb_puts(sb, ",\"models\":[");
	if (o->is_prx300)
		omng_json_str(sb, "MaxLinear PRX126 SFP PON");
	else
		for (u32 i = 0; b && i < b->nmodels; i++) {
			if (i) sb_putc(sb, ',');
			omng_json_str(sb, b->models[i]);
		}
	sb_puts(sb, "],\"fits\":[");
	if (o->is_prx300)
		omng_json_str(sb, "MaxLinear PRX126 SFP PON");
	else
		for (u32 i = 0, n = 0; b && i < b->nmodels; i++)
			if (model_fits(o, b, i)) {
				if (n++) sb_putc(sb, ',');
				omng_json_str(sb, b->models[i]);
			}
	sb_puts(sb, "],\"uboot\":{\"read\":");
	omng_json_bool(sb, in->uboot_read);
	sb_puts(sb, ",\"dev\":");
	jstr(sb, in->uboot_dev);
	sb_puts(sb, ",\"bytes\":");
	if (in->uboot_read) sb_putu(sb, in->uboot_bytes); else sb_puts(sb, "null");
	sb_puts(sb, ",\"sha256\":");
	if (in->uboot_read) {
		char hx[65];
		hexs(in->uboot_sha256, 32, hx);
		omng_json_str(sb, hx);
	} else
		sb_puts(sb, "null");
	sb_puts(sb, ",\"release\":");
	jstr(sb, in->uboot_release);
	sb_puts(sb, ",\"match\":");
	jstr(sb, o->uboot_row >= 0 ? SID_BOARDS[o->uboot_row].id : NULL);
	sb_puts(sb, "},\"flash_map\":{\"source\":");
	jstr(sb, o->map_source);
	sb_puts(sb, ",\"mtdparts\":");
	jstrn(sb, o->mtdparts, o->mtdparts_len);
	sb_puts(sb, ",\"sizes_k\":[");
	for (u32 i = 0; i < o->nparts; i++) {
		if (i) sb_putc(sb, ',');
		if (o->parts[i].rest) sb_puts(sb, "null"); else sb_putu(sb, o->parts[i].size_k);
	}
	sb_puts(sb, "],\"match\":");
	jstr(sb, o->map_row >= 0 ? SID_BOARDS[o->map_row].id : NULL);
	sb_puts(sb, "},\"converted\":");                 /* W1183 */
	omng_json_bool(sb, o->converted);
	sb_puts(sb, ",\"built_for\":");
	if (in->dt_model && in->dt_model_len) {
		u32 n = in->dt_model_len;
		while (n && (in->dt_model[n - 1] == 0 || in->dt_model[n - 1] == '\n')) n--;
		omng_json_strn(sb, in->dt_model, n > 80 ? 80 : n);
	} else
		sb_puts(sb, "null");
	sb_puts(sb, ",\"built_for_differs\":");
	omng_json_bool(sb, o->built_for_differs);
	sb_puts(sb, ",\"model\":");                       /* W1169 */
	jstr(sb, o->model);
	sb_puts(sb, ",\"model_basis\":");
	jstr(sb, o->model_basis);
	/* eeprom */
	sb_puts(sb, "},\"eeprom\":{\"verdict\":");
	jstr(sb, o->eeprom_verdict);
	sb_puts(sb, ",\"basis\":");
	jstr(sb, o->eeprom_basis);
	sb_puts(sb, ",\"record\":");
	jstr(sb, o->record);
	sb_puts(sb, ",\"probe\":");
	jstr(sb, o->probe);
	sb_puts(sb, ",\"record_a0\":");
	jint(sb, o->rec_a0);
	sb_puts(sb, ",\"status_a0\":");
	jint(sb, o->json_a0);
	sb_puts(sb, ",\"bus_acks\":");                    /* W1169: the addresses that answered on i2c-0, null = not recorded */
	if (o->rec_acks < 0)
		sb_puts(sb, "null");
	else {
		sb_putc(sb, '[');
		for (u32 k = 0, n = 0; k < 8; k++)
			if ((u32)o->rec_acks >> k & 1) sb_printf(sb, "%s\"0x%02X\"", n++ ? "," : "", 0x50u + k);
		sb_putc(sb, ']');
	}
	sb_puts(sb, ",\"identity\":");
	if (!o->physical_identity)
		sb_puts(sb, "null");
	else {
		sb_puts(sb, "{\"vendor\":");
		jstr(sb, o->physical_vendor[0] ? o->physical_vendor : NULL);
		sb_puts(sb, ",\"part_number\":");
		jstr(sb, o->physical_pn);
		sb_putc(sb, '}');
	}
	sb_puts(sb, "},\"safety\":");
	jstr(sb, o->safety);
	/* maker */
	sb_puts(sb, ",\"maker\":{\"verdict\":");
	jstr(sb, o->maker_verdict);
	sb_puts(sb, ",\"vendor\":");
	jstr(sb, o->maker_vendor);
	const struct sid_vendor_row *mv = o->maker_vendor ? vendor_row(o->maker_vendor, (u32)strlen(o->maker_vendor)) : NULL;
	sb_puts(sb, ",\"name\":");
	jstr(sb, mv ? mv->name : (o->is_prx300 ? "MaxLinear" : NULL));
	sb_puts(sb, ",\"aka\":");
	jstr(sb, mv ? mv->aka : NULL);
	sb_puts(sb, ",\"marks\":[");
	for (u32 m = 0, n = 0; m < SID_NMARKS; m++) {
		if (!o->mark_hit[m]) continue;
		const struct sid_vendor_row *r = vendor_row(SID_MARKS[m].vendor, (u32)strlen(SID_MARKS[m].vendor));
		if (n++) sb_putc(sb, ',');
		sb_puts(sb, "{\"id\":");
		omng_json_str(sb, SID_MARKS[m].id);
		sb_puts(sb, ",\"vendor\":");
		omng_json_str(sb, SID_MARKS[m].vendor);
		sb_puts(sb, ",\"name\":");
		jstr(sb, r ? r->name : NULL);
		sb_puts(sb, ",\"text\":");
		omng_json_str(sb, SID_MARKS[m].text);
		sb_puts(sb, "}");
	}
	sb_puts(sb, "],\"gserial_vendor\":");
	jstr(sb, o->gserial_code);
	sb_puts(sb, ",\"gserial_unexpected\":");
	omng_json_bool(sb, o->gserial_odd);
	sb_puts(sb, ",\"swlog_entries\":");
	sb_putu(sb, (u32)o->nswlog);
	sb_puts(sb, ",\"swlog_version\":");
	jstr(sb, o->swlog_version[0] ? o->swlog_version : NULL);
	/* user_set */
	sb_puts(sb, "},\"user_set\":{\"nserial_vendor\":");
	jstr(sb, o->nserial_code[0] ? o->nserial_code : NULL);
	sb_puts(sb, ",\"nserial_vendor_name\":");
	jvendor(sb, o->nserial_code);
	sb_puts(sb, ",\"mac_oui\":");
	jstr(sb, o->oui[0] ? o->oui : NULL);
	sb_puts(sb, ",\"mac_oui_name\":");
	jstr(sb, o->oui[0] ? oui_name(o->oui) : NULL);
	sb_puts(sb, ",\"eeprom_vendor\":");
	jstr(sb, o->eeprom_text ? o->eeprom_vendor : NULL);
	sb_puts(sb, ",\"eeprom_part_number\":");
	jstr(sb, o->eeprom_text ? o->eeprom_pn : NULL);
	sb_puts(sb, ",\"image_name\":");
	juser(sb, in, "image_name");
	sb_puts(sb, ",\"image0_version\":");
	juser(sb, in, "image0_version");
	sb_puts(sb, ",\"image1_version\":");
	juser(sb, in, "image1_version");
	sb_puts(sb, ",\"preboot\":");
	jstr(sb, in->env_readable ? o->preboot_class : NULL);
	sb_puts(sb, "},\"env\":{\"readable\":");
	omng_json_bool(sb, in->env_readable);
	sb_puts(sb, ",\"source\":");
	jstr(sb, in->env_source);
	sb_puts(sb, ",\"entries\":");
	sb_putu(sb, in->nenv);
	sb_puts(sb, "},\"errors\":[");
	for (u32 i = 0; i < o->nerrs; i++) {
		if (i) sb_putc(sb, ',');
		omng_json_str(sb, o->errs[i]);
	}
	sb_puts(sb, "],\"cost_ms\":");
	sb_putu(sb, c->cost_ms);
	sb_puts(sb, "}");
	omng_env_close(sb, c->uptime_s, c->updated_s);
}

void sid_render_text(const struct sid_in *in, const struct sid_out *o, strbuf *sb)
{
	const struct sid_board_row *b = o->board_row >= 0 ? &SID_BOARDS[o->board_row] : NULL;
	sb_puts(sb, "Board:   ");
	if (o->is_prx300) {
		sb_puts(sb, "MaxLinear PRX126 SFP PON (MaxLinear PRX126 SFP PON) - certain (PRX300 devicetree/cmdline)\n");
	} else if (b) {
		sb_printf(sb, "%s (", b->name);
		for (u32 i = 0; i < b->nmodels; i++) sb_printf(sb, "%s%s", i ? " / " : "", b->models[i]);
		sb_printf(sb, ") - %s", o->board_verdict);
		if (o->converted)                               /* W1183 */
			sb_printf(sb, " (U-Boot matches; the flash map and the boot settings are those of %s)\n",
				  b->conv_text ? b->conv_text : "a layout conversion");
		else if (str_eq(o->board_verdict, "certain")) sb_puts(sb, " (U-Boot and flash map both match)\n");
		else sb_printf(sb, " (%s matches; %s)\n", o->uboot_row >= 0 ? "U-Boot" : "the flash map",
			       o->uboot_row >= 0 ? (o->nparts ? "the flash map does not" : "U-Boot passed no flash map")
						 : (in->uboot_read ? "U-Boot is not one we know" : "U-Boot could not be read"));
	} else if (str_eq(o->board_verdict, "conflicting"))
		sb_printf(sb, "conflicting: U-Boot is %s's, the flash map %s's\n", SID_BOARDS[o->uboot_row].name,
			  SID_BOARDS[o->map_row].name);
	else
		sb_puts(sb, "an unknown FALC ON stick (neither U-Boot nor the flash map is one we know)\n");
	if (o->model) {
		const char *why = str_eq(o->model_basis, "eeprom_identity") ? "the physical EEPROM's part number" :
				  str_eq(o->model_basis, "maker") ? "the board's model whose maker the factory marks name" :
				  str_eq(o->model_basis, "board") ? "MaxLinear PRX126 board" :
				  "the only model of this board its EEPROM fits";
		sb_printf(sb, "Model:   %s - %s\n", o->model, why);
	}
	sb_puts(sb, "EEPROM:  ");
	if (str_eq(o->eeprom_verdict, "chip")) sb_puts(sb, "a physical EEPROM chip on the module");
	else if (str_eq(o->probe, "other")) {
		sb_puts(sb, "not decided: a device answers on the module's own I2C bus at");
		for (u32 k = 0; k < 8 && o->rec_acks >= 0; k++)
			if ((u32)o->rec_acks >> k & 1) sb_printf(sb, " 0x%02X", 0x50u + k);
		sb_puts(sb, ", but it holds no SFP EEPROM data; the emulated EEPROM is switched on");
	}
	else if (str_eq(o->eeprom_verdict, "emulated")) sb_puts(sb, "emulated by the SoC (no chip)");
	else if (str_eq(o->eeprom_verdict, "undetermined"))
		sb_puts(sb, "not decided: no chip answered the EEPROM check, but the module's settings hold no stored EEPROM image, as on an "
			    "Alcatel-Lucent G-010S-P, whose chip that check does not always see; the emulated EEPROM is switched on");
	else sb_puts(sb, "not measured");
	if (str_eq(o->eeprom_basis, "boot_probe")) sb_puts(sb, " - from this boot's EEPROM check\n");
	else if (str_eq(o->eeprom_basis, "a0_address")) sb_puts(sb, " - from the A0h address the EEPROM service started with\n");
	else if (str_eq(o->probe, "nobus")) sb_puts(sb, " - this boot's EEPROM check could not open the I2C bus\n");
	else sb_puts(sb, " - no EEPROM check has run this boot\n");
	if (o->is_prx300) {
		sb_puts(sb, "Fits:    MaxLinear PRX126 SFP PON\n");
	} else if (b) {
		sb_puts(sb, "Fits:    ");
		for (u32 i = 0, n = 0; i < b->nmodels; i++)
			if (model_fits(o, b, i)) sb_printf(sb, "%s%s", n++ ? ", " : "", b->models[i]);
		sb_puts(sb, "\n");
	}
	sb_puts(sb, "Maker:   ");
	const struct sid_vendor_row *mv = o->maker_vendor ? vendor_row(o->maker_vendor, (u32)strlen(o->maker_vendor)) : NULL;
	if (str_eq(o->maker_verdict, "factory") || str_eq(o->maker_verdict, "probably")) {
		sb_printf(sb, "%s %s%s%s%s", str_eq(o->maker_verdict, "factory") ? "factory:" : "probably",
			  mv ? mv->name : (o->is_prx300 ? "MaxLinear" : o->maker_vendor),
			  mv && mv->aka ? " (" : "", mv && mv->aka ? mv->aka : "", mv && mv->aka ? ")" : "");
	} else if (str_eq(o->maker_verdict, "conflicting"))
		sb_puts(sb, "conflicting factory marks");
	else if (!in->env_readable)
		sb_puts(sb, "unknown - the U-Boot environment could not be read");
	else
		sb_puts(sb, "unknown - no factory mark of any maker (an FS module and a module that never ran its maker's firmware look the same)");
	for (u32 m = 0, n = 0; m < SID_NMARKS; m++)
		if (o->mark_hit[m]) {
			const struct sid_vendor_row *r = vendor_row(SID_MARKS[m].vendor, (u32)strlen(SID_MARKS[m].vendor));
			sb_printf(sb, "%s%s (%s)", n++ ? "; " : " - marks: ", SID_MARKS[m].text, r ? r->name : SID_MARKS[m].vendor);
		}
	sb_puts(sb, "\n");
	if (o->gserial_odd) sb_printf(sb, "         the factory serial key gSerial carries vendor %s, not the factory's\n", o->gserial_code);
	if (o->built_for_differs && in->dt_model) {
		u32 n = in->dt_model_len;
		while (n && (in->dt_model[n - 1] == 0 || in->dt_model[n - 1] == '\n')) n--;
		char t[81];
		if (n > 80) n = 80;
		for (u32 i = 0; i < n; i++) t[i] = ((u8)in->dt_model[i] >= 0x20 && (u8)in->dt_model[i] < 0x7f) ? in->dt_model[i] : '?';
		t[n] = 0;
		sb_printf(sb, "Firmware built for: %s\n", t);
	}
	if (str_eq(o->safety, "collision"))
		sb_puts(sb, "WARNING: this module has its own EEPROM chip, and this firmware also answers at the same address (0x50): "
			    "the router may read a corrupted EEPROM\n");
	else if (str_eq(o->safety, "unknown") && str_eq(o->eeprom_verdict, "chip"))
		sb_puts(sb, "Note:    a chip is present, and the address the emulated A0h uses is unknown\n");
	else if (str_eq(o->safety, "unknown"))                /* W1169: the old text claimed a chip that nothing had seen */
		sb_puts(sb, "Note:    if this module has its own EEPROM chip that the check cannot see, the emulated A0h answers the "
			    "router at the same address\n");
	sb_puts(sb, "Can be set by anyone, never decides:");
	if (o->oui[0]) {
		const char *nm = oui_name(o->oui);
		sb_printf(sb, " MAC prefix %s%s%s%s;", o->oui, nm ? " (" : "", nm ? nm : "", nm ? ")" : "");
	}
	sb_printf(sb, " boot-loader preboot %s\n", in->env_readable ? o->preboot_class : "unread");
	for (u32 i = 0; i < o->nerrs; i++) sb_printf(sb, "error: %s\n", o->errs[i]);
}
