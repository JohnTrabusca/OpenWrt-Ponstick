/* SPDX-License-Identifier: GPL-2.0-only */
/* pf_scan.c — THE CREDENTIAL SCAN of an export (pf.h; W1189 §1.7). PURE.
 *
 * WHY IT REFUSES AND NEVER MASKS: an export is a file the owner hands to someone else; a value masked in it is a value the owner
 * did not see leave — and one tester's equipment ID WAS his serial (TASKS_CLOSED_LEDGER #708). So a hit stops the export and
 * names the FIELD that holds it (never the value): the owner changes that value and exports again.
 *
 * NEEDLES — this unit's own values (profile.c gathers them: the GPON serial, the PLOAM password, the LOID pair, every MAC, every
 * address, the A0h serial): each searched
 *   as text      any case, in every string of the document (keys too) and in the raw bytes
 *   as hex       its bytes as hex digits, any case, in a SQUEEZED copy of the haystack (blanks, ':' '-' '.' ',' and every "0x" /
 *                "\x" left out): every MAC notation, the env's "0x5a 0x51 …", a template's "\x48\x57" meet there
 *   as base64    its bytes at the three alignments a base64 text can hold them in (only the characters the needle's bits alone
 *                decide: the first and last character of a group it shares with other bytes are left out)
 * A value shorter than PF_NEEDLE_MIN, or one byte repeated (the vendor default PLOAM password, ten '0'), is a SKIP — reported by
 * the caller, never searched (a short needle refuses at random; a repeated byte is no secret).
 * SHAPES — another unit's values, which no needle of this unit can know (an imported template, a hand-edited file), over every
 * string: a GPON serial (4 letters + 8 hex digits, or 16 hex digits whose first 4 bytes are letters), a MAC (six pairs joined by
 * ':' or '-', three quads joined by '.', or 12 hex digits with a letter and a digit), and a long base64 run (24+ characters of
 * the base64 alphabet holding an upper-case letter, a lower-case one and a digit — a word, a path, a hex number never do).
 * LIMITS: a value split by the document's own structure (half in one string, half in another) is not found; base64 wrapped across
 * lines, URL-safe base64, a MAC with its leading zeros dropped and an IPv6 address written with dropped zeros are not searched as
 * such (the unit's own addresses are needles as text); the shapes flag a legitimate value of that shape too (refusing is the
 * safe side: the owner changes it). */
#include "pf.h"
#include <string.h>
#include <stdio.h>

/* ------------------------------------------------------------------------------------------------------------ helpers */
static bool is_alpha(u8 c) { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'); }
static bool is_digit(u8 c) { return c >= '0' && c <= '9'; }
static bool is_alnum(u8 c) { return is_alpha(c) || is_digit(c); }
static bool is_hex(u8 c) { return is_digit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'); }
static u8 lower(u8 c) { return (c >= 'A' && c <= 'Z') ? (u8)(c + 32) : c; }
static u32 hexval(u8 c) { return is_digit(c) ? (u32)(c - '0') : (u32)(lower(c) - 'a' + 10); }
static bool is_b64(u8 c) { return is_alnum(c) || c == '+' || c == '/'; }

/* the needle's searchable forms, kept beside the needles (pf_needles_init clears them) */
#define PF_HEX_MAX (2u * PF_NEEDLE_BYTES + 1u)
#define PF_B64_MAX ((PF_NEEDLE_BYTES * 4u) / 3u + 4u)
struct forms { char hex[PF_HEX_MAX]; char b64[3][PF_B64_MAX]; };
static struct forms g_forms[PF_NEEDLE_N];

/* case-insensitive (fold) or exact search of needle k[0..kn) in h[0..hn) -> the offset, or -1 */
static long find(const u8 *h, u32 hn, const u8 *k, u32 kn, bool fold)
{
	if (!kn || kn > hn) return -1;
	for (u32 i = 0; i + kn <= hn; i++) {
		u32 j = 0;
		if (fold) {
			while (j < kn && lower(h[i + j]) == lower(k[j])) j++;
		} else {
			while (j < kn && h[i + j] == k[j]) j++;
		}
		if (j == kn) return (long)i;
	}
	return -1;
}

/* the squeezed, lower-case copy of h (the hex search's haystack) into out (cap >= hn); map[i] = the offset in h of out[i] */
static u32 squeeze(const u8 *h, u32 hn, u8 *out, u32 *map)
{
	u32 o = 0;
	for (u32 i = 0; i < hn; i++) {
		u8 c = h[i];
		if (c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == ':' || c == '-' || c == '.' || c == ',') continue;
		if ((c == '0' || c == '\\') && i + 1 < hn && lower(h[i + 1]) == 'x' && i + 2 < hn && is_hex(h[i + 2])) {
			i++;
			continue;
		}
		map[o] = i;
		out[o++] = lower(c);
	}
	return o;
}

static const char B64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

/* the base64 characters of b[0..n) placed after k bytes of a group: only those whose six bits all come from b */
static void b64_core(const u8 *b, u32 n, u32 k, char *out, u32 cap)
{
	u32 o = 0, lo = 8u * k, hi = 8u * (k + n);
	for (u32 c = 0; 6u * c + 6u <= hi && o + 1 < cap; c++) {
		u32 s = 6u * c;
		if (s < lo) continue;
		u32 v = 0;
		for (u32 bit = s; bit < s + 6u; bit++) {
			u32 byte = bit / 8u - k, sh = 7u - bit % 8u;
			v = (v << 1) | ((b[byte] >> sh) & 1u);
		}
		out[o++] = B64[v];
	}
	out[o] = 0;
}

static bool printable(const u8 *b, u32 n)
{
	for (u32 i = 0; i < n; i++)
		if (b[i] < 0x20 || b[i] > 0x7e) return false;
	return n > 0;
}

static bool one_byte(const u8 *b, u32 n)
{
	for (u32 i = 1; i < n; i++)
		if (b[i] != b[0]) return false;
	return true;
}

/* ------------------------------------------------------------------------------------------------------------ needles */
void pf_needles_init(struct pf_needles *s)
{
	memset(s, 0, sizeof *s);
	memset(g_forms, 0, sizeof g_forms);
}

static void skip(struct pf_needles *s, const char *name, const char *why)
{
	for (u32 i = 0; i < s->nsk; i++)
		if (s->sk[i].name == name && s->sk[i].why == why) return;
	if (s->nsk < PF_NEEDLE_N) {
		s->sk[s->nsk].name = name;
		s->sk[s->nsk++].why = why;
	}
}

/* one needle of bytes b[0..n) (a short or repeated value is a skip) */
static void add(struct pf_needles *s, const char *name, const u8 *b, u32 n)
{
	if (n < PF_NEEDLE_MIN) {
		skip(s, name, "shorter than 6 characters: too short to search for");
		return;
	}
	if (one_byte(b, n)) {
		skip(s, name, "one character repeated (the vendor default): nothing secret to search for");
		return;
	}
	if (n > PF_NEEDLE_BYTES) n = PF_NEEDLE_BYTES;
	for (u32 i = 0; i < s->n; i++)
		if (s->nd[i].n == n && !memcmp(s->nd[i].b, b, n)) return;
	if (s->n == PF_NEEDLE_N) {
		skip(s, name, "too many values to search for");
		return;
	}
	struct pf_needle *d = &s->nd[s->n];
	struct forms *f = &g_forms[s->n];
	s->n++;
	d->name = name;
	memcpy(d->b, b, n);
	d->n = n;
	d->text = printable(b, n);
	static const char hx[] = "0123456789abcdef";
	for (u32 i = 0; i < n; i++) {
		f->hex[2 * i] = hx[b[i] >> 4];
		f->hex[2 * i + 1] = hx[b[i] & 15];
	}
	f->hex[2 * n] = 0;
	for (u32 k = 0; k < 3; k++)
		b64_core(b, n, k, f->b64[k], sizeof f->b64[k]);
}

/* hex groups (an optional 0x, two digits, separated by blanks ':' '-') -> bytes; 0 when the text is no such notation */
static u32 hex_groups(const char *v, u8 *out, u32 cap)
{
	u32 nb = 0;
	const char *p = v;
	while (*p) {
		while (*p == ' ' || *p == ':' || *p == '-') p++;
		if (!*p) break;
		if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) p += 2;
		if (!is_hex((u8)p[0]) || !is_hex((u8)p[1]) || nb == cap) return 0;
		out[nb++] = (u8)(hexval((u8)p[0]) << 4 | hexval((u8)p[1]));
		p += 2;
	}
	return nb;
}

/* a value as typed: blanks and quotes around it left out */
static u32 trimmed(const char *v, char *out, u32 cap)
{
	while (*v == ' ' || *v == '\'' || *v == '"' || *v == '\t') v++;
	u32 n = (u32)strnlen(v, cap - 1);
	memcpy(out, v, n);
	while (n && (out[n - 1] == ' ' || out[n - 1] == '\'' || out[n - 1] == '"' || out[n - 1] == '\n' || out[n - 1] == '\r' ||
		     out[n - 1] == '\t'))
		n--;
	out[n] = 0;
	return n;
}

void pf_needle_add(struct pf_needles *s, const char *name, enum pf_vkind kind, const char *value)
{
	char v[2 * PF_NEEDLE_BYTES + 1];
	u8 b[PF_NEEDLE_BYTES];
	if (!value) return;
	u32 n = trimmed(value, v, sizeof v);
	if (!n) return;
	switch (kind) {
	case PF_V_SERIAL: {
		/* 16 hex digits = the vendor code as hex + the 8 digits; else 4 letters + 8 hex digits; else a text */
		char t[13];
		bool ok = false;
		if (n == 16 && hex_groups(v, b, 8) == 8 && is_alpha(b[0]) && is_alpha(b[1]) && is_alpha(b[2]) && is_alpha(b[3])) {
			memcpy(t, b, 4);
			memcpy(t + 4, v + 8, 8);
			ok = true;
		} else if (n == 12) {
			memcpy(t, v, 12);
			ok = true;
		}
		t[12] = 0;
		for (u32 i = 0; ok && i < 12; i++)
			if (i < 4 ? !is_alpha((u8)t[i]) : !is_hex((u8)t[i])) ok = false;
		if (!ok) {
			add(s, name, (const u8 *)v, n);
			return;
		}
		add(s, name, (const u8 *)t, 12);                      /* the text */
		add(s, name, (const u8 *)t + 4, 8);                   /* its 8-hex tail */
		memcpy(b, t, 4);                                      /* its 8 bytes on the wire */
		for (u32 i = 0; i < 4; i++)
			b[4 + i] = (u8)(hexval((u8)t[4 + 2 * i]) << 4 | hexval((u8)t[5 + 2 * i]));
		add(s, name, b, 8);
		return;
	}
	case PF_V_SECRET: {
		u32 nb = hex_groups(v, b, sizeof b);
		if (nb >= 2 && one_byte(b, nb)) {
			skip(s, name, "one character repeated (the vendor default): nothing secret to search for");
			return;
		}
		/* the text as typed, always (a text password of hex digits — "1234567890" — is text, not five bytes) */
		add(s, name, (const u8 *)v, n);
		if (nb < 2) return;
		/* and what a hex notation decodes to, when it is long enough to search for */
		u32 m = nb;
		while (m && !b[m - 1]) m--;                           /* a short password is stored padded with 0x00 */
		if (m >= PF_NEEDLE_MIN) add(s, name, b, m);           /* its bytes: as text when printable, as hex, as base64 */
		if (m < nb && nb >= PF_NEEDLE_MIN) add(s, name, b, nb);
		return;
	}
	case PF_V_MAC: {
		u8 m[6];
		u32 k = 0;
		for (const char *p = v; *p && k <= 12; p++) {
			if (*p == ':' || *p == '-' || *p == '.' || *p == ' ') continue;
			if (!is_hex((u8)*p)) return;
			if (k < 12) {
				if (k % 2 == 0) m[k / 2] = (u8)(hexval((u8)*p) << 4);
				else m[k / 2] |= (u8)hexval((u8)*p);
			}
			k++;
		}
		if (k != 12 || one_byte(m, 6)) return;                /* not a MAC, or 00:00… / ff:ff… (no unit's) */
		add(s, name, m, 6);
		u8 e[8] = { (u8)(m[0] ^ 2u), m[1], m[2], 0xff, 0xfe, m[3], m[4], m[5] };   /* its EUI-64 interface id */
		add(s, name, e, 8);
		return;
	}
	case PF_V_ADDR:
	case PF_V_TEXT:
	default:
		add(s, name, (const u8 *)v, n);
		return;
	}
}

/* ------------------------------------------------------------------------------------------------------------ shapes */
static bool bounded(const u8 *b, u32 n, u32 i, u32 len)
{
	return (i == 0 || !is_alnum(b[i - 1])) && (i + len == n || !is_alnum(b[i + len]));
}

static bool serial_at(const u8 *b, u32 n, u32 i)
{
	if (i + 12 <= n && bounded(b, n, i, 12)) {
		u32 k = 0;
		while (k < 4 && is_alpha(b[i + k])) k++;
		while (k >= 4 && k < 12 && is_hex(b[i + k])) k++;
		if (k == 12) return true;
	}
	if (i + 16 <= n && bounded(b, n, i, 16)) {
		u32 k = 0;
		while (k < 16 && is_hex(b[i + k])) k++;
		if (k == 16) {
			for (u32 j = 0; j < 4; j++) {
				u8 c = (u8)(hexval(b[i + 2 * j]) << 4 | hexval(b[i + 2 * j + 1]));
				if (!is_alpha(c)) return false;
			}
			return true;
		}
	}
	return false;
}

/* a unit's MAC is a unicast one: the first octet's low bit clear (a multicast group address — 01:00:5e:… in a template's
 * multicast rows, or a Nokia part number such as 3FE49165BDAA, whose first octet 0x3f is odd — is no unit's) */
static bool unicast(const u8 *b, u32 i)
{
	return !(hexval(b[i + 1]) & 1u);
}

static bool mac_at(const u8 *b, u32 n, u32 i)
{
	if (!is_hex(b[i]) || i + 1 >= n || !is_hex(b[i + 1]) || !unicast(b, i)) return false;
	/* aa:bb:cc:dd:ee:ff · aa-bb-… (one separator), not part of a longer run of groups */
	if (i + 17 <= n && (b[i + 2] == ':' || b[i + 2] == '-')) {
		u8 sep = b[i + 2];
		bool ok = (i == 0 || (!is_alnum(b[i - 1]) && b[i - 1] != sep)) && (i + 17 == n || (!is_alnum(b[i + 17]) && b[i + 17] != sep));
		for (u32 g = 0; ok && g < 6; g++) {
			if (!is_hex(b[i + 3 * g]) || !is_hex(b[i + 3 * g + 1])) ok = false;
			if (g < 5 && b[i + 3 * g + 2] != sep) ok = false;
		}
		if (ok) return true;
	}
	/* aabb.ccdd.eeff */
	if (i + 14 <= n && b[i + 4] == '.' && b[i + 9] == '.' && (i == 0 || (!is_alnum(b[i - 1]) && b[i - 1] != '.')) &&
	    (i + 14 == n || (!is_alnum(b[i + 14]) && b[i + 14] != '.'))) {
		bool ok = true;
		for (u32 k = 0; k < 14; k++)
			if (k != 4 && k != 9 && !is_hex(b[i + k])) ok = false;
		if (ok) return true;
	}
	/* 12 hex digits holding a letter and a digit, not one character repeated */
	if (i + 12 <= n && bounded(b, n, i, 12)) {
		bool letter = false, digit = false, ok = true;
		for (u32 k = 0; k < 12; k++) {
			if (!is_hex(b[i + k])) ok = false;
			else if (is_digit(b[i + k])) digit = true;
			else letter = true;
		}
		if (ok && letter && digit && !one_byte(b + i, 12)) return true;
	}
	return false;
}

/* the run of the base64 alphabet starting at i (maximal: i is its start), with its '=' padding: encoded data when it is 24+
 * characters holding an upper-case letter, a lower-case one and a digit — and something only data has: a '+' or '/' inside, the
 * padding, 3 digits or more, or 40 characters. A CamelCase name (the G-010G-R's ME names: ALUDot3ahEFMOamLclCfgDat), a path in
 * lower case and a hex number (0x…) are no data. Measured on random bytes (W1199): 16 bytes and more are caught 88-100 %; the
 * base64 of 16 characters of text 85 % */
static u32 b64_run(const u8 *b, u32 n, u32 i, bool *hit)
{
	u32 j = i, nd = 0, pad = 0;
	bool up = false, lo = false, sym = false, hexnum = n > i + 2 && b[i] == '0' && lower(b[i + 1]) == 'x';
	while (j < n && is_b64(b[j])) {
		u8 c = b[j];
		if (c >= 'A' && c <= 'Z') up = true;
		else if (c >= 'a' && c <= 'z') lo = true;
		else if (is_digit(c)) nd++;
		else if (j > i) sym = true;
		if (j > i + 1 && !is_hex(c)) hexnum = false;
		j++;
	}
	while (j + pad < n && pad < 2 && b[j + pad] == '=') pad++;
	u32 len = j - i;
	*hit = len + pad >= 24u && up && lo && nd && !hexnum && (sym || pad || nd >= 3u || len >= 40u);
	return j;
}

const char *pf_shape(const u8 *b, u32 n)
{
	for (u32 i = 0; i < n; i++) {
		if (is_alnum(b[i]) && (i == 0 || !is_alnum(b[i - 1]))) {
			if (serial_at(b, n, i)) return "what looks like a GPON serial number (4 letters and 8 hex digits)";
		}
		if ((i == 0 || !is_alnum(b[i - 1])) && mac_at(b, n, i))
			return "what looks like a MAC address";
		if (is_b64(b[i]) && (i == 0 || !is_b64(b[i - 1]))) {
			bool hit;
			u32 j = b64_run(b, n, i, &hit);
			if (hit) return "a long run of encoded data (base64)";
			(void)j;
		}
	}
	return NULL;
}

/* ------------------------------------------------------------------------------------------------------------ the scan */
static u8 g_sq[PF_FILE_MAX];
static u32 g_map[PF_FILE_MAX];

/* the needles over one haystack h[0..n): the first hit's needle and offset in h, else NULL */
static const struct pf_needle *needles_in(const struct pf_needles *s, const u8 *h, u32 n, u32 *at)
{
	u32 sn = n <= PF_FILE_MAX ? squeeze(h, n, g_sq, g_map) : 0;
	for (u32 i = 0; i < s->n; i++) {
		const struct pf_needle *d = &s->nd[i];
		const struct forms *f = &g_forms[i];
		long o;
		if (d->text && (o = find(h, n, d->b, d->n, true)) >= 0) goto hit;
		if ((o = find(g_sq, sn, (const u8 *)f->hex, (u32)strlen(f->hex), true)) >= 0) {
			o = (long)g_map[o];
			goto hit;
		}
		for (u32 k = 0; k < 3; k++)
			if (strlen(f->b64[k]) >= PF_NEEDLE_MIN && (o = find(h, n, (const u8 *)f->b64[k], (u32)strlen(f->b64[k]), false)) >= 0)
				goto hit;
		continue;
hit:
		*at = (u32)o;
		return d;
	}
	return NULL;
}

/* where offset at falls, as " line N" when the haystack has several lines */
static void line_of(char *field, u32 cap, const u8 *h, u32 n, u32 at)
{
	u32 line = 1;
	bool multi = false;
	for (u32 i = 0; i < n; i++)
		if (h[i] == '\n') {
			multi = true;
			if (i < at) line++;
		}
	if (multi) {
		u32 l = (u32)strlen(field);
		snprintf(field + l, cap - l, " line %u", line);
	}
}

static char g_what[160];
static u8 g_dec[256];

/* one string (its path in path) */
static bool scan_string(const struct pf_needles *s, const char *path, const u8 *b, u32 n, bool shapes, struct pf_hit *hit)
{
	u32 at = 0;
	const struct pf_needle *d = needles_in(s, b, n, &at);
	if (d) {
		snprintf(hit->field, sizeof hit->field, "%s", path);
		line_of(hit->field, sizeof hit->field, b, n, at);
		snprintf(g_what, sizeof g_what, "this unit's own value: %s", d->name);
		hit->what = g_what;
		return false;
	}
	if (shapes && n >= 16 && n % 2 == 0 && n <= sizeof g_dec * 2) {
		/* a byte field written as hex (a software version, a reading): what its bytes say */
		u32 k = 0;
		while (k < n && is_hex(b[k])) k++;
		if (k == n) {
			for (u32 i = 0; i < n / 2; i++)
				g_dec[i] = (u8)(hexval(b[2 * i]) << 4 | hexval(b[2 * i + 1]));
			const char *w = pf_shape(g_dec, n / 2);
			if (w) {
				snprintf(hit->field, sizeof hit->field, "%s", path);
				hit->what = w;
				return false;
			}
		}
	}
	if (shapes) {
		/* the shape and its line: each line on its own (a template's lines are separate values) */
		u32 start = 0;
		for (u32 i = 0; i <= n; i++) {
			if (i < n && b[i] != '\n') continue;
			const char *w = pf_shape(b + start, i - start);
			if (w) {
				snprintf(hit->field, sizeof hit->field, "%s", path);
				line_of(hit->field, sizeof hit->field, b, n, start);
				hit->what = w;
				return false;
			}
			start = i + 1;
		}
	}
	return true;
}

static u8 g_str[PF_FILE_MAX];

/* every key and string value under v, by path */
static bool walk(const struct pf_needles *s, struct jv v, char *path, u32 plen, u32 cap, u32 depth, struct pf_hit *hit)
{
	if (depth > 32) return true;
	if (jv_is(v, '"')) {
		if (!jv_str(v, (char *)g_str, sizeof g_str)) {
			snprintf(hit->field, sizeof hit->field, "%s", plen ? path : "the file");
			hit->what = "a text that cannot be read";
			return false;
		}
		/* (based_on.key is the 16-hex digest omcid writes: searched for this unit's values, never for a shape — a digest's
		 *  first eight digits read as four letters about once in 600 keys) */
		return scan_string(s, plen ? path : "the file", g_str, (u32)strlen((const char *)g_str), !str_eq(path, "based_on.key"),
				   hit);
	}
	if (!jv_is(v, '{') && !jv_is(v, '[')) {
		/* a number or a literal: its text */
		return scan_string(s, plen ? path : "the file", (const u8 *)v.p, v.n, false, hit);
	}
	struct jit it;
	struct jv k, x;
	u32 idx = 0;
	bool obj = jv_is(v, '{');
	if (!jit_start(v, &it)) return true;
	while (jit_next(&it, obj ? &k : NULL, &x)) {
		u32 l = plen;
		if (obj) {
			char key[96];
			if (!jv_str(k, key, sizeof key)) snprintf(key, sizeof key, "?");
			snprintf(path + l, cap - l, "%s%s", l ? "." : "", key);
			if (!scan_string(s, path, (const u8 *)key, (u32)strlen(key), false, hit)) return false;
		} else {
			snprintf(path + l, cap - l, "[%u]", idx);
		}
		idx++;
		if (!walk(s, x, path, (u32)strlen(path), cap, depth + 1, hit)) return false;
		path[plen] = 0;
	}
	return true;
}

bool pf_scan_json(const struct pf_needles *s, const char *text, u32 n, struct pf_hit *hit)
{
	char path[192] = "";
	struct jv doc = jv_at(text, text + n);
	memset(hit, 0, sizeof *hit);
	if (doc.n && !walk(s, doc, path, 0, sizeof path, 0, hit)) return false;
	/* the raw bytes: a value no string holds whole (a number, an escape the walk did not decode) */
	u32 at;
	const struct pf_needle *d = needles_in(s, (const u8 *)text, n, &at);
	if (d) {
		snprintf(hit->field, sizeof hit->field, "the file");
		snprintf(g_what, sizeof g_what, "this unit's own value: %s", d->name);
		hit->what = g_what;
		return false;
	}
	return true;
}

bool pf_scan_text(const struct pf_needles *s, const char *field, const char *text, u32 n, struct pf_hit *hit)
{
	memset(hit, 0, sizeof *hit);
	return scan_string(s, field, (const u8 *)text, n, true, hit);
}
