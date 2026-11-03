/* SPDX-License-Identifier: GPL-2.0-only */
/* oracle_stubs.c — LINK-TIME stand-ins only: built three times as libc.so.0 / libm.so.0 / libgcc_s.so.1 so the
 * musl linker can produce a dynamic executable NEEDing stock2's sonames. At run time (qemu -L <stock2 rootfs>)
 * stock2's real uClibc/libm/libgcc_s are loaded instead; nothing here ever runs. */
#define F(n) void n(void); void n(void) {}
F(__uClibc_main) F(snprintf) F(strtod) F(read) F(write) F(log10)
F(__addsf3) F(__subsf3) F(__mulsf3) F(__divsf3) F(__adddf3) F(__subdf3) F(__muldf3) F(__divdf3)
F(__floatsisf) F(__floatunsisf) F(__floatsidf) F(__floatunsidf) F(__fixsfsi) F(__fixunssfsi) F(__fixdfsi)
F(__fixunsdfsi) F(__extendsfdf2) F(__truncdfsf2)
