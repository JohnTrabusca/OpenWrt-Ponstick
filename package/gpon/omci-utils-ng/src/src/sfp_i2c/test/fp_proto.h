/* SPDX-License-Identifier: GPL-2.0-only */
/* fp_proto.h — line protocol shared by the oracle (uclibc_oracle.c, stock2's libraries) and ours (fp_cli.c,
 * sfp_sf/sfp_fp). One request per line, one reply line:  "<op> <hexA> [<hexB>]" | "fmt <idx> <hex64>" |
 * "strtod <text>". Replies: hex bit patterns, "<text>|" for fmt, "<hex64> <consumed>" for strtod. Freestanding. */
#ifndef FP_PROTO_H
#define FP_PROTO_H
enum { OP_SADD, OP_SSUB, OP_SMUL, OP_SDIV, OP_DADD, OP_DSUB, OP_DMUL, OP_DDIV, OP_I2F, OP_U2F, OP_I2D, OP_U2D,
       OP_F2U, OP_F2I, OP_D2U, OP_D2I, OP_F2D, OP_D2F, OP_LOG, OP_FMT, OP_STRTOD, OP_N };
static const char *const fp_opnames[OP_N] = { "sadd", "ssub", "smul", "sdiv", "dadd", "dsub", "dmul", "ddiv",
	"i2f", "u2f", "i2d", "u2d", "f2u", "f2i", "d2u", "d2i", "f2d", "d2f", "log", "fmt", "strtod" };
/* the formats stock sfp_i2c uses (0..3) plus flag coverage (4..) */
static const char *const fp_formats[] = { "% 3.2f", "% 3.4f", "%.2f", "%f", "%3.2f", "%-9.3f", "%08.2f", "%+.1f",
	"%.0f", "%#.0f", "% 12.6f", "%.10f", "%5f" };
#define FP_NFMT ((int)(sizeof fp_formats / sizeof fp_formats[0]))
struct fp_req { int op; unsigned long long a, b; const char *str; };
static inline int fp_parse(const char *s, struct fp_req *r)
{
	int op;
	for (op = 0; op < OP_N; op++) {
		const char *n = fp_opnames[op]; int i = 0;
		while (n[i] && s[i] == n[i]) i++;
		if (!n[i] && s[i] == ' ') { s += i + 1; break; }
	}
	if (op == OP_N) return -1;
	r->op = op; r->a = r->b = 0; r->str = s;
	if (op == OP_STRTOD) return 0;
	for (int k = 0; k < 2; k++) {
		unsigned long long v = 0; int nd = 0;
		while (*s == ' ') s++;
		for (;; s++, nd++) { char c = *s; int d;
			if (c >= '0' && c <= '9') d = c - '0'; else if (c >= 'a' && c <= 'f') d = c - 'a' + 10; else break;
			v = v * 16 + (unsigned)d; }
		if (!nd) break;
		if (k == 0 && op == OP_FMT) { r->b = v; continue; }
		if (k == 1 && op == OP_FMT) { r->a = v; break; }
		if (k == 0) r->a = v; else r->b = v;
	}
	if (op == OP_FMT && r->b >= (unsigned long long)FP_NFMT) return -1;
	return 0;
}
static inline int fp_hex(char *o, unsigned long long v, int nd)
{
	for (int i = 0; i < nd; i++) o[i] = "0123456789abcdef"[(v >> (4 * (nd - 1 - i))) & 15];
	o[nd] = '\n'; o[nd + 1] = 0; return nd + 1;
}
static inline int fp_hex32(char *o, unsigned v) { return fp_hex(o, v, 8); }
static inline int fp_hex64(char *o, unsigned long long v) { return fp_hex(o, v, 16); }
#endif
