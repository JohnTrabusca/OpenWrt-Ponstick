/* SPDX-License-Identifier: GPL-2.0-only */
/* uclibc_oracle.c — the ORACLE side of the floating-point differential (test/fp_diff.py).
 * Built as a DYNAMIC MIPS executable against stub sonames (libc.so.0, libm.so.0, libgcc_s.so.1) and run with
 * `qemu-mips-static -L <stock2 rootfs>`, so every operation below is executed by stock2's OWN uClibc 0.9.33.2 printf/
 * strtod, libm log10 and libgcc_s soft-float — the libraries stock sfp_i2c calls. Protocol: fp_proto.h. */
#include "fp_proto.h"
typedef unsigned int u32; typedef unsigned long long u64;
int snprintf(char *, unsigned, const char *, ...);
long read(int, void *, unsigned long); long write(int, const void *, unsigned long);
double strtod(const char *, char **); double log10(double);
union F { float f; u32 u; }; union D { double d; u64 u; };
static char ob[512];
static int handle(const char *line)
{
	struct fp_req r;
	if (fp_parse(line, &r)) return snprintf(ob, sizeof ob, "?\n");
	union F a, b, x; union D c, d, y;
	a.u = (u32)r.a; b.u = (u32)r.b; c.u = r.a; d.u = r.b;
	switch (r.op) {
	case OP_SADD: x.f = a.f + b.f; return fp_hex32(ob, x.u);
	case OP_SSUB: x.f = a.f - b.f; return fp_hex32(ob, x.u);
	case OP_SMUL: x.f = a.f * b.f; return fp_hex32(ob, x.u);
	case OP_SDIV: x.f = a.f / b.f; return fp_hex32(ob, x.u);
	case OP_DADD: y.d = c.d + d.d; return fp_hex64(ob, y.u);
	case OP_DSUB: y.d = c.d - d.d; return fp_hex64(ob, y.u);
	case OP_DMUL: y.d = c.d * d.d; return fp_hex64(ob, y.u);
	case OP_DDIV: y.d = c.d / d.d; return fp_hex64(ob, y.u);
	case OP_I2F: x.f = (float)(int)(u32)r.a; return fp_hex32(ob, x.u);
	case OP_U2F: x.f = (float)(u32)r.a; return fp_hex32(ob, x.u);
	case OP_I2D: y.d = (double)(int)(u32)r.a; return fp_hex64(ob, y.u);
	case OP_U2D: y.d = (double)(u32)r.a; return fp_hex64(ob, y.u);
	case OP_F2U: return fp_hex32(ob, (u32)a.f);
	case OP_F2I: return fp_hex32(ob, (u32)(int)a.f);
	case OP_D2U: return fp_hex32(ob, (u32)c.d);
	case OP_D2I: return fp_hex32(ob, (u32)(int)c.d);
	case OP_F2D: y.d = (double)a.f; return fp_hex64(ob, y.u);
	case OP_D2F: x.f = (float)c.d; return fp_hex32(ob, x.u);
	case OP_LOG: y.d = log10(c.d); return fp_hex64(ob, y.u);
	case OP_FMT: { int n = snprintf(ob, sizeof ob - 1, fp_formats[r.b], c.d); if (n > (int)sizeof ob - 2) n = sizeof ob - 2;
		ob[n] = '|'; ob[n + 1] = '\n'; ob[n + 2] = 0; return n + 2; }
	case OP_STRTOD: { char *e; y.d = strtod(r.str, &e); int n = fp_hex64(ob, y.u); ob[n - 1] = ' ';
		return n + snprintf(ob + n, sizeof ob - n, "%d\n", (int)(e - r.str)); }
	}
	return snprintf(ob, sizeof ob, "?\n");
}
int main(void)
{
	static char buf[65536], line[512]; int bl = 0, bp = 0;
	for (;;) {
		int ll = 0;
		for (;;) { if (bp == bl) { long r = read(0, buf, sizeof buf); if (r <= 0) return 0; bl = (int)r; bp = 0; }
			char ch = buf[bp++]; if (ch == '\n') break; if (ll < 511) line[ll++] = ch; }
		line[ll] = 0;
		int n = handle(line);
		write(1, ob, (unsigned long)n);
	}
}
