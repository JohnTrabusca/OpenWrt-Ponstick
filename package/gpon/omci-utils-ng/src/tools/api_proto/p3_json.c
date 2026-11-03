/* SPDX-License-Identifier: GPL-2.0-only */
/* p3_json.c — see p3_json.h */
#include "p3_json.h"
#include "str/str.h"
#include <string.h>
#include <unistd.h>

void js_str(strbuf *sb, const char *s)
{
	static const char hex[] = "0123456789abcdef";
	sb_putc(sb, '"');
	for (const char *run = s;; s++) {
		unsigned char c = (unsigned char)*s;
		if (c && c != '"' && c != '\\' && c >= 0x20) continue;
		if (s > run) sb_putn(sb, run, (u32)(s - run));
		if (!c) break;
		char e[6] = { '\\', 'u', '0', '0', hex[c >> 4], hex[c & 15] };
		if (c == '"' || c == '\\') { e[1] = (char)c; sb_putn(sb, e, 2); }
		else sb_putn(sb, e, 6);
		run = s + 1;
	}
	sb_putc(sb, '"');
}

static const char *ws(const char *p, const char *end)
{
	while (p < end && (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')) p++;
	return p;
}

static bool skip_str(const char **pp, const char *end)
{
	const char *p = *pp + 1;                       /* past the opening quote */
	while (p < end) {
		unsigned char c = (unsigned char)*p++;
		if (c == '"') { *pp = p; return true; }
		if (c < 0x20) return false;
		if (c == '\\') {
			if (p >= end) return false;
			char e = *p++;
			if (e == 'u') {
				for (int i = 0; i < 4; i++, p++)
					if (p >= end || !((*p >= '0' && *p <= '9') || ((*p | 32) >= 'a' && (*p | 32) <= 'f'))) return false;
			} else if (!strchr("\"\\/bfnrt", e) || !e)
				return false;
		}
	}
	return false;
}

bool jv_skip(const char **pp, const char *end, u32 depth)
{
	const char *p = ws(*pp, end);
	if (p >= end || depth > JSON_DEPTH) return false;
	char c = *p;
	if (c == '"') { if (!skip_str(&p, end)) return false; }
	else if (c == '{' || c == '[') {
		char close = c == '{' ? '}' : ']';
		p = ws(p + 1, end);
		if (p < end && *p == close) p++;
		else
			for (;;) {
				if (c == '{') {
					p = ws(p, end);
					if (p >= end || *p != '"' || !skip_str(&p, end)) return false;
					p = ws(p, end);
					if (p >= end || *p++ != ':') return false;
				}
				if (!jv_skip(&p, end, depth + 1)) return false;
				p = ws(p, end);
				if (p >= end) return false;
				if (*p == ',') { p++; continue; }
				if (*p++ != close) return false;
				break;
			}
	} else if (c == '-' || (c >= '0' && c <= '9')) {
		p++;
		while (p < end && ((*p >= '0' && *p <= '9') || *p == '.' || *p == 'e' || *p == 'E' || *p == '+' || *p == '-')) p++;
	} else {
		static const char *const lit[] = { "true", "false", "null" };
		u32 i;
		for (i = 0; i < 3; i++) {
			u32 n = (u32)strlen(lit[i]);
			if ((u32)(end - p) >= n && !memcmp(p, lit[i], n)) { p += n; break; }
		}
		if (i == 3) return false;
	}
	*pp = p;
	return true;
}

bool jv_string(const char *v, u32 vlen, char *out, u32 cap)
{
	const char *p = v, *end = v + vlen;
	if (!cap || p >= end || *p != '"' || !skip_str(&p, end)) return false;
	u32 o = 0;
	for (p = v + 1; *p != '"'; p++) {
		char c = *p;
		if (c == '\\') {
			c = *++p;
			if (c == 'u') {
				u32 x = 0;
				for (int i = 0; i < 4; i++) { char h = *++p; x = x << 4 | (u32)(h <= '9' ? h - '0' : (h | 32) - 'a' + 10); }
				if (!x || x >= 0x80) return false;
				c = (char)x;
			} else
				c = c == 'b' ? '\b' : c == 'f' ? '\f' : c == 'n' ? '\n' : c == 'r' ? '\r' : c == 't' ? '\t' : c;
		}
		if (o + 1 >= cap) return false;
		out[o++] = c;
	}
	out[o] = 0;
	return true;
}

bool jv_member(const char *obj, u32 len, const char *key, const char **v, u32 *vlen)
{
	const char *p = ws(obj, obj + len), *end = obj + len;
	if (p >= end || *p != '{') return false;
	p = ws(p + 1, end);
	if (p < end && *p == '}') return false;
	for (;;) {
		char k[64];
		const char *ks = p;
		if (p >= end || *p != '"' || !skip_str(&p, end)) return false;
		bool hit = jv_string(ks, (u32)(p - ks), k, sizeof k) && str_eq(k, key);
		p = ws(p, end);
		if (p >= end || *p++ != ':') return false;
		const char *vs = ws(p, end);
		if (!jv_skip(&p, end, 1)) return false;
		if (hit) { *v = vs; *vlen = (u32)(p - vs); return true; }
		p = ws(p, end);
		if (p >= end || *p != ',') return false;
		p = ws(p + 1, end);
	}
}

bool jv_u32(const char *v, u32 vlen, u32 *out)
{
	u64 x = 0;
	if (!vlen) return false;
	for (u32 i = 0; i < vlen; i++) {
		if (v[i] < '0' || v[i] > '9') return false;
		x = x * 10 + (u32)(v[i] - '0');
		if (x > 0xffffffffu) return false;
	}
	*out = (u32)x;
	return true;
}
