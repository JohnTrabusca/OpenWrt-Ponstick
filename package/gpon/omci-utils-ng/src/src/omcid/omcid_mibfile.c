/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_mibfile.c — the MIB TEMPLATE loader (PURE tier): stock2's cfg->mib_on_reset (0x4037b4) and its line parser
 * (0x403cf4), with the tokenizer (0x403c70) and the escape decoder (inline @0x403ea0). TASKS #375 framework layer.
 *
 * WHAT STOCK2 DOES (DATA, md5-5a40144b omcid, decoded 2026-10-13):
 *  file      fopen(-p path, default "/etc/mib.ini"); fgets(buf, 1024) per line (a line > 1023 bytes is read as several
 *            "lines"; the line counter counts reads); the FIRST line whose parse returns non-zero ends the load and is
 *            mib_on_reset's result (0x403808). No section headers ("[...]" is a token like any other — 4.5.0-8311's
 *            [section] support is NOT in stock2).
 *  comment   the first '#' anywhere (even inside quotes) ends the line (0x403cfc).
 *  short     strlen < 2 -> skipped; a trailing "\n" then a "\r" before it are cut.
 *  tokens    space-separated; a token starting with ' or " runs to the SAME quote (spaces kept, no escapes of the
 *            quote); tokens are cut in place. A missing class or instance token -> the line is skipped (0).
 *  prefix    the FIRST CHARACTER of the first token: '*' -> create flags 0 (inactive: "Managed Entity isn't active"),
 *            '?' -> 0x4001 (active + never uploaded), anything else -> 0x4000; '*'/'?' consume the whole first token
 *            (so "*11 0x101" reads class 0x101).
 *  ids       class = (u16)strtol(tok, 0, 0); instance = (u16)strtoul(tok, 0, 0); class|instance == 0 -> skipped.
 *  class     not in the MIB -> "Pass non-supported Managed Entity with id=%u (line %d)", skipped (0).
 *  attrs     attribute k = the k-th following token, k <= 16, the image is a zeroed 376-byte buffer:
 *              the attribute's OMCC mask lacks the current version bit -> "Attribute #%u: version mask (0x%x) not
 *              supported" and STOP reading attributes (the ME is still created); an attribute the class does not have
 *              (mask 0 / size lookup -7) -> stop the same way;
 *              decode escapes in place: \0 NUL, \s space, \xHH byte, a trailing lone '\' ends the token; any other
 *              \c, or a decoded token reaching 255 bytes -> "Can't parse token '%s' on line %u", the load FAILS (-1);
 *              PTR/BF/SINT/UINT/ENUM: size 1/2/4 = strtoul(tok,0,0) stored big-endian, size 8 = strtoull; any other
 *              size -> "Invalid Managed Entity ... size", FAIL (-1); STR: memcpy(size) from the decoded token;
 *              TBL -> "Managed Entities with tableattribute could not be created!", FAIL (-1).
 *  create    mib_me_create(ctx, flags, class, instance, image, suppress 0xffff) (0x40737c -> 0x40be20); an error
 *            (e.g. the instance already exists, an init/update failure) -> "Managed Entity %u@%u creation error %d",
 *            the load FAILS with it.
 * OMCID-FIX(short string token): for a STR attribute stock2 copies `size` bytes from the decoded token's position in the
 *  1024-byte line buffer — a token shorter than size - 1 brings in the rest of the line (the next tokens' raw text) or
 *  stale bytes of an earlier, longer line. We copy the decoded token and zero-fill. No shipped template differs: a scan
 *  of stock2's 37 etc/mibs files with the same tokenizer finds no STR token shorter than its attribute (DATA, scratch
 *  strcheck.py: 0 issues). The ASCII copy of a non-string-looking STR value is faithful (OLT-G attr 4 "0x0000…" is
 *  uploaded as the bytes "0x000000000000" by stock2 — harness final_pptp.json upload row 18).
 *
 * THE TRANSFORM STAGE (TASKS #619, DECISIONS D34, 2026-10-15; omcid_config.h): omcid_mibfile_load_x runs a parsed line
 *  (class, instance, the image, how many attributes the line stored) through the configured transforms BEFORE
 *  mib_me_create_ex — omcid.sh's Phase 7b (identity, VEIP prx126, pon_slot, ME 6 version), which until r653 rewrote the
 *  template TEXT with sed / awk into /tmp/omcid_mib.ini. Every shipped template x every option gives the same MEs, bytes
 *  and MIB-upload stream as the r653 working copy (`make test-mib_build_equiv`). The stage acts on the PARSED values: a
 *  line written in another form than the shipped templates' (a decimal instance id, several blanks, a quoted id) is
 *  transformed as the loader reads it, where omcid.sh's patterns matched only the literal form (DEVIATIONS §G "OUR omcid
 *  configures itself"). The command pipe's `mec` (omcid_mibfile_line) is never transformed.
 * THE ADDED INSTANCES (W866, TASKS #633 MT1; omcid_config.h "ip_hosts"): after the template's last line, gpon.onu.ip_hosts
 *  N >= 2 creates IP host config data (ME 134) instances 1 .. N-1 the file does not hold, beside its instance 0: an image
 *  of zeros, the create flags of a plain line (active, uploaded) + OMCID_MECREATE_NO_IF (no interface, omcid_me_uni.c).
 *  Each is logged as an ADD edit (status `mib.edits.added`). A creation error fails the load like a line's would.
 *  OMCID-FIX(ip hosts option): stock2 has no such option; its MIB holds the template's ME 134 lines only.
 */
#include "omcid.h"
#include "omcid_qos.h"     /* omcid_omcc_mask(ctx) */
#include "omcid_config.h"  /* the transform stage's configuration and its edit log */
#include "omcid_persona.h" /* TASKS #687: the persona's circuit-pack vendor */
#include "base/base.h"
#include <string.h>
#include <stdio.h>

#define LINE_CAP 1024u     /* stock2 fgets size (0x403810: li a1,1024) */
#define TOKEN_MAX 255u     /* the decoder's tmp[255]: a decoded length reaching 255 is an error (0x403ec8) */

struct tok_state {
	char *end;        /* the end of the last token (stock2 static @0x4a32f0) */
	char *real_end;   /* the last character of the line (@0x4a32f4) */
};

/* token_next (0x403c70): s != NULL starts a line. Returns the token (cut in place) or NULL. */
static char *token_next(struct tok_state *st, char *s)
{
	char *begin, *p;
	char closing = ' ';
	if (s) {
		begin = s;
		st->real_end = s + strlen(s) - 1;
	} else {
		begin = st->end + 1;
	}
	if (begin > st->real_end)
		return NULL;
	while (*begin == ' ')
		begin++;
	if (*begin == '\'' || *begin == '"') {
		closing = *begin;
		begin++;
	}
	for (p = begin; *p; p++) {
		if (*p == closing || p[1] == 0) {
			if (*p == closing)
				*p = 0;
			if (p[1] == 0) {
				p++;
				*p = 0;
			}
			st->end = p;
			break;
		}
	}
	return begin;
}


/* the escape decoder (0x403ea0-0x403f6e). Writes the decoded bytes back over tok (+ NUL); *out_len = decoded length.
 * Returns 0, or -1 = "Can't parse token". \xHH: strtoul("0xHH", 0, 16) — a non-hex digit stops the conversion. */
static int token_decode(char *tok, u32 *out_len)
{
	char tmp[TOKEN_MAX];
	u32 pos = 0;
	char *p = tok;
	while (*p) {
		if (pos == TOKEN_MAX)
			return -1;
		if (*p == '\\') {
			if (!p[1])
				break;
			if (p[1] == '0') {
				tmp[pos] = 0;
				p += 2;
			} else if (p[1] == 's') {
				tmp[pos] = ' ';
				p += 2;
			} else if (p[1] == 'x') {
				int h, l;
				if (!p[2] || !p[3])
					break;
				h = hex_digit(p[2]);
				l = hex_digit(p[3]);
				tmp[pos] = (char)(h < 0 ? 0 : l < 0 ? h : h * 16 + l);
				p += 4;
			} else {
				return -1;
			}
		} else {
			tmp[pos] = *p;
			p++;
		}
		pos++;
	}
	if (pos == TOKEN_MAX)
		return -1;
	memcpy(tok, tmp, pos);
	tok[pos] = 0;
	*out_len = pos;
	return 0;
}

/* C strtoul/strtoull/strtol with base 0 (uClibc semantics): leading white space, one sign, 0x / 0 prefixes, the
 * first invalid character ends it, no digits = 0, overflow clamps (unsigned: all ones; signed: LONG_MAX / LONG_MIN). */
static u64 c_strto(const char *s, u32 bits, bool is_signed)
{
	u64 v = 0, lim = bits >= 64 ? ~0ull : ((1ull << bits) - 1);
	u32 base = 10;
	bool neg = false, ovf = false;
	while (*s == ' ' || (*s >= '\t' && *s <= '\r'))
		s++;
	if (*s == '+' || *s == '-')
		neg = *s++ == '-';
	if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X') && hex_digit(s[2]) >= 0) {
		base = 16;
		s += 2;
	} else if (s[0] == '0') {
		base = 8;
	}
	for (;;) {
		int d = hex_digit(*s);
		if (d < 0 || (u32)d >= base)
			break;
		if (v > (lim - (u64)d) / base)
			ovf = true;
		else
			v = v * base + (u64)d;
		s++;
	}
	if (is_signed) {
		u64 smax = lim >> 1;
		if (ovf || v > smax + (neg ? 1 : 0))
			return neg ? (smax + 1) & lim : smax;   /* LONG_MIN / LONG_MAX */
		return neg ? (0 - v) & lim : v;
	}
	if (ovf)
		return lim;
	return neg ? (0 - v) & lim : v;
}

static void say(struct omcid_mibfile_res *res, const char *fmt, ...) ATTR_PRINTF(2, 3);
static void say(struct omcid_mibfile_res *res, const char *fmt, ...)
{
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(res->msg, sizeof res->msg, fmt, ap);
	va_end(ap);
}

static const struct me_attr *class_attr(const struct me_class *cls, u8 n)
{
	if (!cls)
		return NULL;
	for (u8 i = 0; i < cls->nattr; i++)
		if (cls->attrs[i].number == n)
			return &cls->attrs[i];
	return NULL;
}

static void put_be(u8 *p, u64 v, u32 size)
{
	for (u32 i = 0; i < size; i++)
		p[i] = (u8)(v >> (8 * (size - 1 - i)));
}

/* st persists across the lines of one load, as stock2's tokenizer statics do (a line whose first token is empty then
 * continues from the previous line's `end` — faithful, harmless: such a line resolves to class/instance 0, skipped).
 * The parse half: 1 = a line to create (*cls_out, *inst_out, *flags_out, data = the image), 0 = skipped, <0 = the load
 * fails. The command pipe's `mec` runs the same half on its argument (omcid_mibfile_line). */
static int line_image(struct omci_ctx *ctx, struct mib *m, struct tok_state *st, char *buf, u32 line,
		      struct omcid_mibfile_res *res, u16 *cls_out, u16 *inst_out, u32 *flags_out, u8 *data, u32 *nstored)
{
	u32 flags, len, attr;
	u16 cls_id, inst;
	u32 inst_full;
	const struct me_class *cls;
	const struct omcid_model_class *mc;
	char *p, *tok;
	(void)ctx;

	for (p = buf; *p; p++)
		if (*p == '#') {
			*p = 0;
			break;
		}
	len = (u32)strlen(buf);
	if (len < 2)
		return 0;
	if (buf[len - 1] == '\n')
		buf[len - 1] = 0;
	if (buf[len - 2] == '\r')
		buf[len - 2] = 0;

	tok = token_next(st, buf);
	if (!tok)
		return 0;
	if (*tok == '*' || *tok == '?') {
		flags = *tok == '*' ? 0u : OMCID_MECREATE_ACTIVE | OMCID_MECREATE_HIDDEN;
		tok = token_next(st, NULL);
		if (!tok)
			return 0;
	} else {
		flags = OMCID_MECREATE_ACTIVE;
	}
	cls_id = (u16)c_strto(tok, 32, true);
	tok = token_next(st, NULL);
	if (!tok)
		return 0;
	inst_full = (u32)c_strto(tok, 32, false);
	inst = (u16)inst_full;
	if ((u16)((u32)cls_id | inst_full) == 0)   /* `or s1,v0; zeh s1; beqz` @0x403d8c */
		return 0;
	if (!(flags & OMCID_MECREATE_ACTIVE)) {
		res->inactive++;
		say(res, "[omcid] Managed Entity isn't active: class_id=%u instance_id=%u (line %d)", cls_id, inst, (int)line);
	}
	/* stock2 0x40803c omci_me_is_supported (@0x403db4): the class lookup 0x40be04 alone, 0 or -8 */
	cls = mib_class_lookup(m, cls_id);
	if (!cls) {
		res->unsupported++;
		say(res, "[omcid] Pass non-supported Managed Entity with id=%u (line %d)", cls_id, (int)line);
		return 0;
	}
	mc = omcid_model_find(cls_id);
	memset(data, 0, OMCID_ME_DATA_MAX);
	attr = 1;
	tok = token_next(st, NULL);
	while (tok) {
		/* per attribute, stock2 asks the record (each getter: omcid_cli.c attr_info's table): the version mask
		 * (stock2 0x407714 omci_me_attr_version_get @0x403df4), the size, the image offset (stock2 0x407c0c
		 * omci_me_attr_offset_get @0x403e62: the entry's word +8, -7 when the attribute is absent) and the format
		 * (stock2 0x407b6c omci_me_attr_type_get @0x403e7a) — here the model row's omcc_mask / size / fmt and the
		 * class's me_attr offset */
		const struct me_attr *at = class_attr(cls, (u8)attr);
		const struct omcid_model_attr *ma = omcid_model_attr(mc, (u8)attr);
		/* TASKS #748 (W1189, the GR241): an attribute the stock ONT in force has at an OMCC version where stock2's record
		 * leaves it out (its class fact `present`) is loaded from the template, as the MIB upload sends it (omcid_mib.c
		 * me_copy honours the same fact) */
		const struct omcid_lib_class *oem = omcid_persona_class_fact((u16)cls_id);
		u32 omask = ma ? ma->omcc_mask : (at ? 0xffffu : 0u);
		u32 fmt, dlen = 0;
		if (!(omask & omcid_omcc_mask(m->ctx)) && !(oem && attr <= 16 && (oem->present & omci_attr_bit((u8)attr)))) {
			say(res, "[omcid] Attribute #%u:  version mask (0x%x) not supported %u@%u (line %d)",
			    attr, omask, cls_id, inst, (int)line);
			break;
		}
		if (!at) {
			say(res, "[omcid] Can't get attribute #%u size of %u@%u (line %d)", attr, cls_id, inst, (int)line);
			break;
		}
		fmt = ma ? ma->fmt : (at->size == 1 || at->size == 2 || at->size == 4 || at->size == 8 ? OMCID_FMT_UINT
												   : OMCID_FMT_STR);
		if (token_decode(tok, &dlen)) {
			say(res, "[omcid] Can't parse token '%s' on line %u", tok, line);
			return -1;
		}
		if (at->offset + at->size > OMCID_ME_DATA_MAX)
			return -1;   /* cannot happen: gen_model.py bounds every class to 376 B */
		switch (fmt) {
		case OMCID_FMT_PTR:
		case OMCID_FMT_BF:
		case OMCID_FMT_SINT:
		case OMCID_FMT_UINT:
		case OMCID_FMT_ENUM:
			if (at->size == 1 || at->size == 2 || at->size == 4) {
				put_be(data + at->offset, c_strto(tok, 32, false), at->size);
			} else if (at->size == 8) {
				put_be(data + at->offset, c_strto(tok, 64, false), 8);
			} else {
				say(res, "[omcid] Invalid Managed Entity %u@%uattribute #%u size = %u", cls_id, inst, attr,
				    (u32)at->size);
				return -1;
			}
			break;
		case OMCID_FMT_STR:
			/* OMCID-FIX(short string token): the decoded token, zero-filled to size (see the file head) */
			memcpy(data + at->offset, tok, dlen < at->size ? dlen : at->size);
			break;
		case OMCID_FMT_TBL:
			say(res, "[omcid] Managed Entities with tableattribute could not be created!");
			return -1;
		default:
			say(res, "[omcid] Unknow ME attribute!");
			return -1;
		}
		attr++;
		tok = token_next(st, NULL);
		if (attr == 17)
			break;
	}
	*cls_out = cls_id;
	*inst_out = inst;
	*flags_out = flags;
	*nstored = attr - 1;   /* the attributes the line stored (the loop stops at the first it cannot) */
	return 1;
}

/* ---- the transform stage (TASKS #619; omcid_config.h) ---- */
static void xf_log(struct omcid_mib_xform *xf, u8 kind, u16 cls, u16 from, u16 to, u8 attr, const u8 *b, u32 len);

/* W866 (the file head, "THE ADDED INSTANCES"): 0, or the failed creation's error (the load fails with it) */
static int xf_ip_hosts(struct omci_ctx *ctx, struct mib *m, struct omcid_mibfile_res *res, struct omcid_mib_xform *xf)
{
	static u8 zero[OMCID_ME_DATA_MAX];
	xf->ip_hosts_no_base = false;
	if (!xf->ip_hosts)
		return 0;
	if (!mib_me_find(m, 134, 0)) {
		xf->ip_hosts_no_base = true;   /* nothing to count from: none added (logged by omcid_cfg_log, in the status) */
		return 0;
	}
	for (u16 k = 1; k < xf->ip_hosts && k < OMCID_IP_HOSTS_MAX; k++) {
		int err = 0;
		if (mib_me_find(m, 134, k))
			continue;              /* the template's own line for it stands */
		if (!mib_me_create_ex(ctx, m, 134, k, OMCID_MECREATE_ACTIVE | OMCID_MECREATE_NO_IF, zero, &err)) {
			say(res, "[omcid] Managed Entity %u@%u creation error %d (gpon.onu.ip_hosts)", 134u, (unsigned)k, err);
			return err ? err : -1;
		}
		res->created++;
		xf_log(xf, OMCID_XF_EDIT_ADD, 134, k, k, 0, NULL, 0);
	}
	return 0;
}

static void xf_log(struct omcid_mib_xform *xf, u8 kind, u16 cls, u16 from, u16 to, u8 attr, const u8 *b, u32 len)
{
	struct omcid_xf_edit *e;
	if (xf->nedit >= OMCID_XF_EDIT_MAX) {
		xf->edit_trunc = true;
		return;
	}
	e = &xf->edit[xf->nedit++];
	memset(e, 0, sizeof *e);
	e->kind = kind;
	e->cls = cls;
	e->from = from;
	e->to = to;
	e->attr = attr;
	e->len = (u8)(len > sizeof e->bytes ? sizeof e->bytes : len);
	if (b)
		memcpy(e->bytes, b, e->len);
}

/* attribute `attr` := v[0..n) when the line stored it (attr <= nstored) and its bytes differ; logged as `kind` */
static void xf_set(struct omcid_mib_xform *xf, const struct me_class *cls, u16 cls_id, u16 inst, u8 *data, u32 nstored,
		   u8 attr, const u8 *v, u32 n, u8 kind)
{
	const struct me_attr *at = class_attr(cls, attr);
	if (!at || attr > nstored || at->size != n || at->offset + n > OMCID_ME_DATA_MAX)
		return;
	if (memcmp(data + at->offset, v, n) == 0)
		return;
	memcpy(data + at->offset, v, n);
	xf_log(xf, kind, cls_id, inst, inst, attr, v, n);
}

/* the UNI-side MEs whose id is slot then port (omcid.sh mib_slot_patch: ME 11, 264, 329 + the ALU per-UNI MEs) */
static bool xf_slot_port(u16 c)
{
	return c == 11 || c == 264 || c == 329 || c == 65297 || c == 65301 || c == 65305 || c == 65306;
}

static void xform_line(struct omcid_mib_xform *xf, const struct me_class *cls, u16 cls_id, u16 *inst, u8 *data, u32 nstored)
{
	u16 in = *inst, out = in;
	if (xf->slot >= 0) {
		u16 ss = (u16)xf->slot;
		/* G.988 §9.1.5 / §9.1.6: the UNI's cardholder / circuit pack 0xXX01 -> 0x01SS (ANI 0x0180, POTS 0x0106 kept) */
		if ((cls_id == 5 || cls_id == 6) && (in & 0xffu) == 0x01u)
			out = (u16)(0x0100u | ss);
		/* §9.5.1 / §9.5.5 / §9.12.1: every port of slot 1 0x01PP -> 0xSSPP (POTS UNI-G 0x06PP kept) */
		else if (xf_slot_port(cls_id) && (in >> 8) == 0x01u)
			out = (u16)(ss << 8 | (in & 0xffu));
		if (out != in)
			xf_log(xf, OMCID_XF_EDIT_MOVE, cls_id, in, out, 0, NULL, 0);
		/* §9.2.10: a priority queue's related port (attribute 6) 0x01PPqqqq -> 0xSSPPqqqq (upstream 0x80.. kept) */
		if (cls_id == 277) {
			const struct me_attr *at = class_attr(cls, 6);
			if (at && at->size == 4 && nstored >= 6 && data[at->offset] == 0x01u) {
				u8 v[4];
				memcpy(v, data + at->offset, 4);
				v[0] = (u8)ss;
				xf_set(xf, cls, cls_id, out, data, nstored, 6, v, 4, OMCID_XF_EDIT_VALUE);
			}
		}
	}
	*inst = out;
	if (xf->prx126 && cls_id == 329) {
		/* the 8311 / PRX126 VEIP: its TCP/UDP pointer (attribute 4) is the null pointer 0xffff */
		static const u8 nullp[2] = { 0xff, 0xff };
		xf_set(xf, cls, cls_id, out, data, nstored, 4, nullp, 2, OMCID_XF_EDIT_VALUE);
	}
	/* the identity (TASKS #621, omcid_config.h): ONU-G 256/0 vendor id + version, ONU2-G 257/0 equipment id, every circuit
	 * pack's version / vendor id / equipment id — the bytes the OLT reads (the inits write the same where stock2 reads the
	 * EEPROM, omcid_me_equip.c). OMCID-FIX(identity from uci): stock2 takes them from the EEPROM and the template */
	if (xf->ident && xf->id) {
		const struct omcid_ident *id = xf->id;
		if (cls_id == 256 && in == 0) {
			if (id->vendor_src == OMCID_ID_CONFIG)
				xf_set(xf, cls, cls_id, out, data, nstored, 1, id->vendor, sizeof id->vendor, OMCID_XF_EDIT_IDENT);
			if (id->version_set)
				xf_set(xf, cls, cls_id, out, data, nstored, 2, id->version, sizeof id->version, OMCID_XF_EDIT_IDENT);
		}
		if (cls_id == 257 && in == 0 && (id->equip_src == OMCID_ID_CONFIG || id->equip_pad))
			xf_set(xf, cls, cls_id, out, data, nstored, 1, id->equip, sizeof id->equip, OMCID_XF_EDIT_IDENT);
		if (cls_id == 6) {
			/* 7b.3 (the version), the vendor id stock2's init reads with ONU-G's, then (all) me6-identity over both */
			const u8 *ver = id->me6_all ? id->me6_a_version : id->me6_version_set ? id->me6_version : NULL;
			const u8 *ven = id->me6_all ? id->me6_a_vendor : id->vendor_src == OMCID_ID_CONFIG ? id->vendor : NULL;
			/* TASKS #687: the persona's OEM keeps the template's vendor id on its circuit packs (the FGW6: BRCM) */
			if (!id->me6_all && omcid_persona_quirk(OMCID_PQ_CP_VENDOR_FROM_MIB))
				ven = NULL;
			if (ver)
				xf_set(xf, cls, cls_id, out, data, nstored, 4, ver, 14, OMCID_XF_EDIT_IDENT);
			if (ven)
				xf_set(xf, cls, cls_id, out, data, nstored, 5, ven, 4, OMCID_XF_EDIT_IDENT);
			if (id->me6_all)
				xf_set(xf, cls, cls_id, out, data, nstored, 9, id->me6_a_equip, 20, OMCID_XF_EDIT_IDENT);
		}
	}
}

static int parse_line(struct omci_ctx *ctx, struct mib *m, struct tok_state *st, char *buf, u32 line,
		      struct omcid_mibfile_res *res, struct omcid_mib_xform *xf)
{
	u8 data[OMCID_ME_DATA_MAX];
	u16 cls_id = 0, inst = 0;
	u32 flags = 0, nstored = 0;
	int err = 0, rc = line_image(ctx, m, st, buf, line, res, &cls_id, &inst, &flags, data, &nstored);
	if (rc <= 0)
		return rc;
	/* OMCID-FIX(mib transform stage): stock2 creates the file's lines as written; ours transforms them (UCI start) */
	if (xf && xf->active)
		xform_line(xf, mib_class_lookup(m, cls_id), cls_id, &inst, data, nstored);
	if (!mib_me_create_ex(ctx, m, cls_id, inst, flags, data, &err)) {
		say(res, "[omcid] Managed Entity %u@%u creation error %d", cls_id, inst, err);
		return err ? err : -1;
	}
	res->created++;
	return 0;
}

int omcid_mibfile_line(struct omci_ctx *ctx, struct mib *m, char *line, struct omcid_mibfile_res *res, u16 *cls,
		       u16 *inst, u32 *flags, u8 *data)
{
	struct omcid_mibfile_res dummy;
	struct tok_state st;
	u32 nstored = 0;
	if (!res)
		res = &dummy;
	memset(res, 0, sizeof *res);
	st.end = line;
	st.real_end = line;
	return line_image(ctx, m, &st, line, 0, res, cls, inst, flags, data, &nstored);
}

int omcid_mibfile_load(struct omci_ctx *ctx, struct mib *m, const char *text, u32 len, struct omcid_mibfile_res *res)
{
	return omcid_mibfile_load_x(ctx, m, text, len, res, NULL);
}

int omcid_mibfile_load_x(struct omci_ctx *ctx, struct mib *m, const char *text, u32 len, struct omcid_mibfile_res *res,
			 struct omcid_mib_xform *xf)
{
	struct omcid_mibfile_res dummy;
	static char buf[LINE_CAP];   /* stock2's fgets buffer: one per daemon (single-threaded loader) */
	struct tok_state st;
	u32 pos = 0;
	if (!res)
		res = &dummy;
	memset(res, 0, sizeof *res);
	if (xf) {                    /* the edit log is the LAST build's */
		xf->builds++;
		xf->nedit = 0;
		xf->edit_trunc = false;
	}
	st.end = buf;                /* stock2's statics start NULL; any pointer at the buffer start is equivalent here */
	st.real_end = buf;
	while (pos < len) {
		u32 n = 0;
		int rc;
		while (pos < len && n < LINE_CAP - 1) {
			char c = text[pos++];
			buf[n++] = c;
			if (c == '\n')
				break;
		}
		buf[n] = 0;
		res->lines++;
		rc = parse_line(ctx, m, &st, buf, res->lines, res, xf);
		if (rc) {
			res->err = rc;
			res->err_line = res->lines;
			return rc;
		}
	}
	if (xf && xf->active) {
		int rc = xf_ip_hosts(ctx, m, res, xf);   /* W866: after the last line (err_line 0: no line stopped it) */
		if (rc) {
			res->err = rc;
			return rc;
		}
	}
	return 0;
}
