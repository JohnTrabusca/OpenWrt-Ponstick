/* SPDX-License-Identifier: GPL-2.0-only */
/* co_pure.c — see co_pure.h. */
#include "co_pure.h"
#include "../common/omng_mac.h"
#include "str/str.h"
#include <string.h>
#include <stdio.h>
#include <errno.h>

static bool is_ws4(char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; }
static bool is_cspace(char c) { return c == ' ' || (c >= '\t' && c <= '\r'); }       /* isspace(), C locale */

void co_trim(char *s)
{
	if (!s) return;
	size_t n = strlen(s), a = 0;
	while (a < n && is_ws4(s[a])) a++;
	while (n > a && is_ws4(s[n - 1])) n--;
	if (a) memmove(s, s + a, n - a);
	s[n - a] = 0;
}

void co_upper(char *s)
{
	for (; s && *s; s++)
		if (*s >= 'a' && *s <= 'z') *s = (char)(*s - 32);
}

bool co_digits(const char *s)
{
	if (!s || !*s) return false;
	for (; *s; s++)
		if (*s < '0' || *s > '9') return false;
	return true;
}

int co_atoi(const char *s)
{
	while (is_cspace(*s)) s++;
	bool neg = false;
	if (*s == '+' || *s == '-') neg = *s++ == '-';
	s64 v = 0;
	bool sat = false;
	for (; *s >= '0' && *s <= '9'; s++) {
		if (!sat) {
			v = v * 10 + (*s - '0');
			if (v > 0x80000000LL) sat = true;
		}
	}
	if (neg) v = -v;
	if (sat) v = neg ? -0x80000000LL : 0x7fffffffLL;          /* strtol saturates; long is 32-bit here */
	if (v > 0x7fffffffLL) v = 0x7fffffffLL;                     /* "2147483648" without sign */
	return (int)v;
}

/* strtol(pair, NULL, 16) for the 1-2 character string stock builds (tmp[3] = {h[i], h[i+1], 0}). */
static int strtol_pair16(const char *p, size_t n)
{
	size_t i = 0;
	while (i < n && is_cspace(p[i])) i++;
	bool neg = false;
	if (i < n && (p[i] == '+' || p[i] == '-')) neg = p[i++] == '-';
	if (i + 1 < n && p[i] == '0' && (p[i + 1] | 0x20) == 'x') i += 2;   /* "0x" prefix: nothing left to parse */
	int v = 0;
	for (; i < n && hex_digit(p[i]) >= 0; i++) v = v * 16 + hex_digit(p[i]);
	return neg ? -v : v;
}

void co_hex_to_ascii(const char *hex, char *out, size_t cap)
{
	if (!cap) return;
	out[0] = 0;
	if (!hex) return;
	size_t len = strlen(hex), i = 0, j = 0;
	while (i < len && j < cap - 1) {
		size_t n = (i + 1 < len) ? 2 : 1;             /* hex[i+1] is the NUL when len is odd */
		char c = (char)strtol_pair16(hex + i, n);
		if (!c) break;                                 /* stock writes on, but the C string ends here */
		out[j++] = c;
		i += 2;
	}
	out[j] = 0;
}

int co_npassword_bytes(const char *env, u8 out[CO_PLOAM_LEN], u32 *n)
{
	u32 j = 0;
	int form;
	memset(out, 0, CO_PLOAM_LEN);
	if (n) *n = 0;
	const char *s = env ? env : "";
	while (*s == ' ' || *s == '\t') s++;
	if (!*s) return CO_NPW_EMPTY;
	if (s[0] == '0' && (s[1] | 0x20) == 'x') {
		form = CO_NPW_TOKENS;
		while (*s) {
			if (s[0] != '0' || (s[1] | 0x20) != 'x' || hex_digit(s[2]) < 0) goto bad;
			int v = hex_digit(s[2]);
			s += 3;
			if (hex_digit(*s) >= 0) v = v * 16 + hex_digit(*s++);
			if (*s && *s != ' ' && *s != '\t') goto bad;
			while (*s == ' ' || *s == '\t') s++;
			if (j == CO_PLOAM_LEN) goto bad;       /* the wire carries 10: a longer value is no password of this unit */
			out[j++] = (u8)v;                      /* a 0x00 is a byte like any other (stock's C string ended here) */
		}
	} else {
		form = CO_NPW_PAIRS;
		size_t len = strlen(s);
		while (len && (s[len - 1] == ' ' || s[len - 1] == '\t')) len--;
		if (len % 2) goto bad;
		for (size_t i = 0; i < len; i += 2) {
			if (hex_digit(s[i]) < 0 || hex_digit(s[i + 1]) < 0 || j == CO_PLOAM_LEN) goto bad;
			out[j++] = (u8)(hex_digit(s[i]) * 16 + hex_digit(s[i + 1]));
		}
	}
	if (n) *n = j;
	return form;
bad:
	memset(out, 0, CO_PLOAM_LEN);
	if (n) *n = 0;
	return CO_NPW_BAD;
}

static bool is_hexsep(char c) { return c == ' ' || c == '\t' || c == ':' || c == '-'; }

int co_ploam_bytes(const char *fmt, const char *val, u8 out[CO_PLOAM_LEN])
{
	memset(out, 0, CO_PLOAM_LEN);
	if (!val) val = "";
	if (!fmt || !*fmt || str_eq(fmt, "text")) {
		size_t n = strlen(val);
		for (size_t i = 0; i < n; i++)
			if ((u8)val[i] < 0x20 || (u8)val[i] > 0x7e) return CO_PW_E_TEXT_CHAR;
		if (n > CO_PLOAM_LEN) return CO_PW_E_TEXT_LONG;
		if (!n) return CO_PW_EMPTY;
		memcpy(out, val, n);                        /* the rest stays 0x00: the padding */
		return CO_PW_SET;
	}
	if (!str_eq(fmt, "hex")) return CO_PW_E_FMT;
	/* W863 (TASKS #642 (3)): Nokia's short SLID — the whole value ONE group "0x" + 1-19 hex digits (separators only around
	 * it) is read as CIG's GponSLID @0x4019d0 and WebMgr @0x476f84 read it: each digit pair a byte from the left, an odd
	 * last digit the HIGH nibble, the rest of the 10 bytes 0x00. 20 digits and every other spelling take the path below. */
	{
		const char *a = val;
		while (is_hexsep(*a)) a++;
		if (a[0] == '0' && (a[1] | 0x20) == 'x') {
			size_t g = 0;
			while (hex_digit(a[2 + g]) >= 0) g++;
			const char *e = a + 2 + g;
			while (is_hexsep(*e)) e++;
			if (g >= 1 && g < 2 * CO_PLOAM_LEN && !*e) {
				for (size_t i = 0; i < g; i++)
					out[i / 2] |= (u8)(hex_digit(a[2 + i]) << ((i % 2) ? 0 : 4));
				return CO_PW_SET;
			}
		}
	}
	u32 j = 0;
	const char *s = val;
	while (*s) {
		if (is_hexsep(*s)) { s++; continue; }
		bool pfx = s[0] == '0' && (s[1] | 0x20) == 'x';
		if (pfx) s += 2;
		size_t g = 0;                                  /* the group: hex digits up to a separator or the end */
		while (s[g] && !is_hexsep(s[g])) {
			if (hex_digit(s[g]) < 0) { memset(out, 0, CO_PLOAM_LEN); return CO_PW_E_HEX_CHAR; }
			g++;
		}
		if (pfx && !g) { memset(out, 0, CO_PLOAM_LEN); return CO_PW_E_HEX_CHAR; }
		if (pfx && g == 1) {                           /* "0x0": the env's own one-digit token */
			if (j == CO_PLOAM_LEN) { memset(out, 0, CO_PLOAM_LEN); return CO_PW_E_HEX_LEN; }
			out[j++] = (u8)hex_digit(s[0]);
		} else {
			if (g % 2) { memset(out, 0, CO_PLOAM_LEN); return CO_PW_E_HEX_LEN; }
			for (size_t i = 0; i < g; i += 2) {
				if (j == CO_PLOAM_LEN) { memset(out, 0, CO_PLOAM_LEN); return CO_PW_E_HEX_LEN; }
				out[j++] = (u8)(hex_digit(s[i]) * 16 + hex_digit(s[i + 1]));
			}
		}
		s += g;
	}
	if (!j) return CO_PW_EMPTY;
	if (j != CO_PLOAM_LEN) { memset(out, 0, CO_PLOAM_LEN); return CO_PW_E_HEX_LEN; }
	return CO_PW_SET;
}

const char *co_ploam_error(int code)
{
	switch (code) {
	case CO_PW_E_FMT: return "ploam_password_fmt is neither text nor hex";
	case CO_PW_E_TEXT_CHAR: return "text may hold only printable ASCII characters";
	case CO_PW_E_TEXT_LONG: return "text is longer than 10 characters";
	case CO_PW_E_HEX_CHAR: return "hex holds a character that is not a hex digit";
	case CO_PW_E_HEX_LEN: return "hex is neither 20 hex digits (10 bytes) nor 0x followed by 1 to 19 hex digits";
	default: return "invalid";
	}
}

void co_ploam_hex(const u8 b[CO_PLOAM_LEN], char *out, size_t cap)
{
	static const char X[] = "0123456789abcdef";
	size_t j = 0;
	for (u32 i = 0; i < CO_PLOAM_LEN && j + 2 < cap; i++) {
		out[j++] = X[b[i] >> 4];
		out[j++] = X[b[i] & 15];
	}
	if (cap) out[j < cap ? j : cap - 1] = 0;
}

int co_ploam_notation(const u8 b[CO_PLOAM_LEN], char *out, size_t cap)
{
	u32 n = 0;
	while (n < CO_PLOAM_LEN && b[n] >= 0x20 && b[n] <= 0x7e) n++;
	u32 z = n;
	while (z < CO_PLOAM_LEN && !b[z]) z++;
	if (z == CO_PLOAM_LEN && n < cap) {               /* printable, then only 0x00 padding: text */
		memcpy(out, b, n);
		out[n] = 0;
		return 0;
	}
	co_ploam_hex(b, out, cap);
	return 1;
}

/* TASKS #465 Phase 2 (W762) — co_pure.h */
int co_sn_boot_wire(const char *v, u8 out[8])
{
	memset(out, 0, 8);
	if (!v || strlen(v) != 12) return -1;
	for (int i = 0; i < 4; i++) {
		u8 c = (u8)v[i];
		if (c < 0x21 || c > 0x7e || c == '=' || c == '*' || c == '?' || c == '[') return -1;
	}
	if (strstr(v, "-h") || strstr(v, "/h") || strstr(v, "-?")) return -1;
	u8 b[8];
	memcpy(b, v, 4);
	for (int i = 0; i < 4; i++) {
		int a = hex_digit(v[4 + 2 * i]), c = hex_digit(v[5 + 2 * i]);
		if (a < 0 || c < 0) return -1;
		b[4 + i] = (u8)(a << 4 | c);
	}
	memcpy(out, b, 8);
	return 0;
}

int co_pw_boot_bytes(const char *v, u8 out[CO_PLOAM_LEN])
{
	u32 n = 0;
	if (co_npassword_bytes(v, out, &n) == CO_NPW_TOKENS && n == CO_PLOAM_LEN) return 0;
	memset(out, 0, CO_PLOAM_LEN);
	return -1;
}

/* W922 (TASKS #657 D2) — co_pure.h */
void co_sn_normalise(const char *ns, char *sn, size_t sncap, char *vendor, size_t vcap)
{
	if (!ns) ns = "";
	if (vendor && vcap) vendor[0] = 0;
	if (strlen(ns) == 16) {                    /* 8 hex digits of vendor id + 8 serial characters */
		char ahex[9], a[9];
		memcpy(ahex, ns, 8);
		ahex[8] = 0;
		co_hex_to_ascii(ahex, a, sizeof a);
		snprintf(sn, sncap, "%s%s", a, ns + 8);
		if (vendor) strlcpy(vendor, a, vcap);
	} else {
		strlcpy(sn, ns, sncap);
		if (vendor && ns[0]) strlcpy(vendor, ns, MIN(vcap, (size_t)5));
	}
}

int co_sn_config(const char *cfg, char out[CO_SN_TEXT_LEN])
{
	char sn[32];
	u8 w[8];
	out[0] = 0;
	if (!cfg || !cfg[0]) return CO_ID_BLANK;
	if (strlen(cfg) >= sizeof sn) return CO_ID_UNUSABLE;   /* never 12 characters after the 16-digit conversion */
	co_sn_normalise(cfg, sn, sizeof sn, NULL, 0);
	if (co_sn_boot_wire(sn, w)) return CO_ID_UNUSABLE;
	snprintf(out, CO_SN_TEXT_LEN, "%c%c%c%c%02X%02X%02X%02X", w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7]);
	return CO_ID_SET;
}

int co_pw_config(const char *fmt, const char *raw, char *words, size_t cap, u8 b[CO_PLOAM_LEN])
{
	if (cap) words[0] = 0;
	int r = co_ploam_bytes(fmt, raw, b);
	if (r == CO_PW_EMPTY) return CO_ID_BLANK;
	if (r < 0) return CO_ID_UNUSABLE;
	strbuf sb;
	sb_init(&sb, words, (u32)cap);
	for (u32 i = 0; i < CO_PLOAM_LEN; i++) sb_printf(&sb, "%s0x%02x", i ? " " : "", b[i]);
	if (!sb_ok(&sb)) {
		explicit_bzero(words, cap);
		explicit_bzero(b, CO_PLOAM_LEN);
		return CO_ID_UNUSABLE;
	}
	return CO_ID_SET;
}

int co_cut_atoi(const char *text, char delim, int field)
{
	const char *nl = strchr(text, '\n');
	size_t len = nl ? (size_t)(nl - text) : strlen(text);
	char line[256];
	if (len >= sizeof line) len = sizeof line - 1;
	memcpy(line, text, len);
	line[len] = 0;
	if (!strchr(line, delim)) return co_atoi(line);      /* cut prints a delimiter-less line whole */
	char *p = line;
	for (int f = 1; f < field; f++) {
		p = strchr(p, delim);
		if (!p) return co_atoi("");                     /* fewer fields: cut prints an empty line */
		p++;
	}
	char *e = strchr(p, delim);
	if (e) *e = 0;
	return co_atoi(p);
}

const char *co_next_line(const char *text, size_t len, const char *cur, size_t *llen)
{
	const char *end = text + len;
	const char *p;
	if (!cur) p = text;
	else {
		p = cur;
		while (p < end && *p != '\n') p++;
		if (p < end) p++;
	}
	if (p >= end) return NULL;
	const char *q = p;
	while (q < end && *q != '\n') q++;
	*llen = (size_t)(q - p);
	return p;
}

static bool mem_has(const char *h, size_t hn, const char *n)
{
	size_t nn = strlen(n);
	if (nn > hn) return false;
	for (size_t i = 0; i + nn <= hn; i++)
		if (!memcmp(h + i, n, nn)) return true;
	return false;
}

char co_mtd_slot_char(const char *text, size_t len)
{
	size_t l;
	for (const char *p = co_next_line(text, len, NULL, &l); p; p = co_next_line(text, len, p, &l)) {
		if (!mem_has(p, l, "image")) continue;
		if (l >= 31 && !is_ws4(p[30])) return p[30];
	}
	return 0;
}

/* a sysfs attribute's text is exactly `want`, optionally followed by ONE newline (what the kernel's show functions print) */
static bool attr_is(const char *t, const char *want)
{
	size_t n = strlen(want);
	if (!t || strncmp(t, want, n) != 0) return false;
	return t[n] == 0 || (t[n] == '\n' && t[n + 1] == 0);
}

bool co_gpio_driven_low(const char *direction, const char *value, const char *active_low)
{
	if (!attr_is(direction, "out")) return false;
	int v = attr_is(value, "0") ? 0 : attr_is(value, "1") ? 1 : -1;
	if (v < 0) return false;
	int al = (!active_low || !active_low[0] || attr_is(active_low, "0")) ? 0 : attr_is(active_low, "1") ? 1 : -1;
	if (al < 0) return false;
	return (v ^ al) == 0;
}

/* uci show quoting (libuci cli.c uci_print_value): each value is 'x' with every ' written as '\'' (close,
 * escaped quote, reopen); list items are separated by one space. */
static bool unquote_show(const char *v, size_t n, char *out, size_t cap)
{
	size_t i = 0, j = 0;
	for (;;) {
		if (i >= n || v[i] != '\'') return false;     /* every piece starts with a quote */
		i++;
		while (i < n && v[i] != '\'') {
			if (j + 1 >= cap) return false;
			out[j++] = v[i++];
		}
		if (i >= n) return false;                       /* unterminated piece */
		i++;
		if (i == n) break;
		if (v[i] == '\\' && i + 1 < n && v[i + 1] == '\'') {
			if (j + 1 >= cap) return false;
			out[j++] = '\'';
			i += 2;
			if (i == n) break;
			continue;                               /* the reopening quote follows */
		}
		if (v[i] != ' ') return false;
		if (j + 1 >= cap) return false;
		out[j++] = ' ';                                 /* next list item */
		i++;
	}
	out[j] = 0;
	return true;
}

bool co_uci_show_lookup(const char *text, size_t len, const char *key, char *out, size_t cap)
{
	size_t kl = strlen(key), l;
	if (!cap) return false;
	out[0] = 0;
	for (const char *p = co_next_line(text, len, NULL, &l); p; p = co_next_line(text, len, p, &l)) {
		size_t a = 0;                                   /* shell_trim() of the line */
		while (a < l && is_ws4(p[a])) a++;
		while (l > a && is_ws4(p[l - 1])) l--;
		const char *s = p + a;
		size_t sl = l - a;
		if (sl < kl + 1 || memcmp(s, key, kl) || s[kl] != '=') continue;
		const char *v = s + kl + 1;
		size_t vn = sl - kl - 1;
		if (vn && v[0] == '\'') {
			if (unquote_show(v, vn, out, cap)) return true;
			/* stock's rule: drop the first quote, cut at the LAST quote */
			v++, vn--;
			size_t e = vn;
			while (e && v[e - 1] != '\'') e--;
			if (e) vn = e - 1;
		}
		if (vn >= cap) vn = cap - 1;
		memcpy(out, v, vn);
		out[vn] = 0;
		return true;
	}
	return false;
}

bool co_lct_ip4(const char *s, size_t len, u32 lim, char *out, size_t cap)
{
	u32 f[4], nf = 0, v = 0, nd = 0;
	if (cap) out[0] = 0;
	for (size_t i = 0; i <= len; i++) {
		char c = i < len ? s[i] : '.';
		if (c >= '0' && c <= '9') {
			if (++nd > 3) return false;
			v = v * 10 + (u32)(c - '0');
		} else if (c == '.') {
			if (!nd || nf == 4 || v >= lim) return false;
			f[nf++] = v;
			v = nd = 0;
		} else
			return false;
	}
	if (nf != 4) return false;
	return snprintf(out, cap, "%u.%u.%u.%u", f[0], f[1], f[2], f[3]) < (int)cap;
}

bool co_lct_addr(const char *ipaddr, const char *netmask, char *addr, size_t acap, char *mask, size_t mcap)
{
	const char *p = ipaddr;
	if (mcap) mask[0] = 0;
	if (acap) addr[0] = 0;
	while (*p == ' ' || *p == '\t') p++;
	size_t n = 0;
	while (p[n] && p[n] != ' ' && p[n] != '\t') n++;                     /* the first entry */
	const char *sl = memchr(p, '/', n);
	if (!co_lct_ip4(p, sl ? (size_t)(sl - p) : n, 255, addr, acap)) return false;
	if (!sl) {
		if (netmask && !co_lct_ip4(netmask, strlen(netmask), 256, mask, mcap) && mcap) mask[0] = 0;
		return true;
	}
	const char *m = sl + 1;
	size_t ml = n - (size_t)(m - p);
	if (ml && ml <= 2 && m[0] >= '0' && m[0] <= '9' && (ml == 1 || (m[1] >= '0' && m[1] <= '9'))) {
		u32 pfx = (u32)(m[0] - '0');
		if (ml == 2) pfx = pfx * 10 + (u32)(m[1] - '0');
		if (pfx > 32) return addr[0] = 0, false;
		u32 b = pfx ? 0xffffffffu << (32 - pfx) : 0;
		snprintf(mask, mcap, "%u.%u.%u.%u", b >> 24, (b >> 16) & 255, (b >> 8) & 255, b & 255);
		return true;
	}
	if (co_lct_ip4(m, ml, 256, mask, mcap)) return true;
	return addr[0] = 0, false;
}

static u32 ip4_u32(const char *canon)                 /* a co_lct_ip4 output ("a.b.c.d", canonical) */
{
	u32 v = 0, f = 0;
	for (const char *p = canon;; p++) {
		if (*p >= '0' && *p <= '9') f = f * 10 + (u32)(*p - '0');
		else {
			v = v << 8 | f;
			f = 0;
			if (!*p) return v;
		}
	}
}

int co_lct_gw(const char *ipaddr, const char *netmask, const char *gw, char *out, size_t cap)
{
	char g[16], a[16], m[16];
	if (cap) out[0] = 0;
	if (!gw || !gw[0]) return CO_GW_ABSENT;
	if (!co_lct_ip4(gw, strlen(gw), 256, g, sizeof g)) return CO_GW_NOT_IPV4;
	u32 gv = ip4_u32(g);
	if (!gv) return CO_GW_ZERO;
	int seen = 0, ok = 0, self = 0, why = CO_GW_OUTSIDE;
	for (const char *p = ipaddr ? ipaddr : ""; *p;) {
		while (*p == ' ' || *p == '\t') p++;
		if (!*p) break;
		if (co_lct_addr(p, netmask, a, sizeof a, m, sizeof m)) {
			u32 av = ip4_u32(a), mv = m[0] ? ip4_u32(m) : 0xffffffffu, pfx = 0;
			while (pfx < 32 && (mv & (0x80000000u >> pfx))) pfx++;    /* netifd: 32 - fls(~mask) */
			u32 net = pfx ? 0xffffffffu << (32 - pfx) : 0;
			seen = 1;
			if (gv == av) self = 1;                                     /* the kernel refuses a local next hop */
			else if (!((gv ^ av) & net)) {
				u32 host = gv & ~net;
				if (pfx >= 31 || (host && host != ~net)) ok = 1;
				else if (why == CO_GW_OUTSIDE) why = host ? CO_GW_BROADCAST : CO_GW_NETWORK;
			}
		}
		while (*p && *p != ' ' && *p != '\t') p++;                   /* the next entry */
	}
	if (!seen) return CO_GW_NO_ADDRESS;
	if (self) return CO_GW_SELF;
	if (!ok) return why;
	if (snprintf(out, cap, "%s", g) >= (int)cap) return out[0] = 0, CO_GW_NOT_IPV4;
	return CO_GW_OK;
}

const char *co_lct_gw_why(int v)
{
	switch (v) {
	case CO_GW_OK: return "";
	case CO_GW_ABSENT: return "none is set";
	case CO_GW_NOT_IPV4: return "it is not an IPv4 address";
	case CO_GW_NO_ADDRESS: return "the LCT has no IPv4 address";
	case CO_GW_ZERO: return "0.0.0.0 is not a gateway";
	case CO_GW_SELF: return "it is the LCT's own address";
	case CO_GW_NETWORK: return "it is the network address of the LCT subnet";
	case CO_GW_BROADCAST: return "it is the broadcast address of the LCT subnet";
	default: return "it is outside the LCT subnet";
	}
}

/* ---------------------------------------------------------------------------------------------- lct0's MAC */
void co_lct_mac_resolve(const char *dev_mac, const char *if_mac, const char *ethaddr, u32 offset, struct co_lct_mac *r)
{
	const char *cand[2] = { dev_mac, if_mac };
	u8 base[6];
	memset(r, 0, sizeof *r);
	for (int i = 0; i < 2; i++) {
		r->rc[i] = omng_mac_check(cand[i], r->mac);
		if (r->rc[i] == OMNG_MAC_OK) {
			r->src = i;
			r->rc[2] = OMNG_MAC_EMPTY;
			if (i == 0)
				r->rc[1] = OMNG_MAC_EMPTY;
			return;
		}
	}
	r->rc[2] = omng_mac_check(ethaddr, base);
	r->src = omng_mac_unit(ethaddr, offset, r->mac) ? CO_MAC_SRC_ETHADDR : CO_MAC_SRC_VENDOR;
	if (omng_mac_bytes_rc(r->mac) == OMNG_MAC_OK)
		return;
	/* not reachable today (the derivation changes octet 5 only, never wraps it through zero, and keeps octet 1's multicast
	 * bit), kept so that a future offset rule can never hand out an unusable MAC */
	r->src = CO_MAC_SRC_VENDOR;
	omng_mac_derive(OMNG_MAC_VENDOR_BASE, offset, r->mac);
}

static const char *const co_mac_src_name[4] = {
	"the netdev's own setting (network: config device)", "network.lct.macaddr",
	"the MAC derived from the U-Boot ethaddr", "the vendor's default MAC (falcon.sh's fallback)",
};

bool co_lct_mac_note(const struct co_lct_mac *r, const char *dev, char *out, size_t cap)
{
	strbuf sb;
	bool any = false;
	sb_init(&sb, out, (u32)cap);
	if (!dev || !*dev)
		dev = "lct0";
	sb_printf(&sb, "%s MAC: ", dev);
	for (int i = 0; i < 3 && i < r->src; i++) {
		if (r->rc[i] >= 0)
			continue;
		sb_printf(&sb, "%s%s is %s", any ? "; " : "", co_mac_src_name[i], omng_mac_why(r->rc[i]));
		any = true;
	}
	if (!any) {
		if (cap)
			out[0] = 0;
		return false;
	}
	sb_printf(&sb, "; not usable for %s, so it uses %s.", dev, co_mac_src_name[r->src]);
	return true;
}

bool co_unexport_done(long written, long len)
{
	return (len > 0 && written == len) || written == -EINVAL;
}

bool co_omcc_known(u32 v)
{
	return v <= 0xffu && (v == 0x96u || (v >= 0x80u && v <= 0x86u) || (v >= 0xA0u && v <= 0xA4u) ||
			      (v >= 0xB0u && v <= 0xB4u));
}

int co_omcc_check(const char *omcc, char *why, size_t cap)
{
	char t[16];
	u32 v = 0, i = 0;
	if (why && cap)
		why[0] = 0;
	if (!omcc)
		return 0;
	snprintf(t, sizeof t, "%s", omcc);
	co_trim(t);
	if (!t[0])
		return 0;
	for (; t[i] >= '0' && t[i] <= '9' && i < 4u; i++)
		v = v * 10u + (u32)(t[i] - '0');
	if (!i || t[i] || !co_omcc_known(v)) {
		if (why && cap)
			snprintf(why, cap, "OMCC version '%s' is not one omcid presents as configured (128-134, 150, 160-164, 176-180; "
				 CO_OMCC_STOCK_ELSE ")", t);
		return -1;
	}
	return 0;
}
