/* SPDX-License-Identifier: GPL-2.0-only */
/* crash_fake_inproc.c — TEST ONLY (crash_inproc.py, TASKS #608 / W756): a STATIC musl program that carries OUR lib_hook
 * in-process exactly as OUR omcid does (the daemon's objects: omcid_hook.c + omcid_sys_hook.c + omcid_sys_crash.c) and
 * calls omio_init() first thing in main and omio_start_cycle() next (omcid_main.c: after its options, before a device
 * opens — TASKS #620), then crashes on demand.
 *
 *   /crash segv    a store to address 0x14 in fault_here(), called from crash_caller()
 *   /crash fpe     a signed `add` that overflows in overflow_here() (SIGFPE / FPE_INTOVF; qemu turns GCC's divide traps
 *                  into SIGTRAP — crash_inproc.py's LIMITS)
 *   /crash abrt    musl's abort() (SIGABRT raised by the process itself)
 *   /crash idle    nothing: prints "fake: idle start <OMIO_START_*> crashed <0|1>" and exits 0 (the omcid procd starts after a
 *                  crash or a restart — omio_start_cycle is the test)
 * --wrap=ioctl is the driver's CLI (as crash_drv.c was for the .so, deleted with src/omci_io at TASKS #632 step 3): GPON_FIO_ONU_CLI logs "CLI <command>"
 * on fd 1 and answers "onuleg " with "errorcode=0 enable=1" ("enable=0" while /fake_line_off exists), anything else with
 * "errorcode=0", then "CLIT <CLOCK_MONOTONIC ms>"; any other request returns -ENOTTY. */
#include "base/base.h"
#include "str/str.h"
#include "io/io.h"
#include "mono/mono.h"
#include "gpon/gpon.h"
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include "omcid_hook.h"
#include "../../../tests/wrap_musl.h"            /* the fakes below wrap musl's functions (TASKS #608 (2), W833) */

void abort(void);

static int fake_ioctl(int fd, u32 req, void *arg)
{
	struct gpon_exchange *x = arg;
	const char *r = "errorcode=0";
	char *d;
	u32 n;
	(void)fd;
	if (req != GPON_FIO_ONU_CLI || !x || !x->p_data)
		return -ENOTTY;
	d = x->p_data;
	write(1, "CLI ", 4);
	write(1, d, strlen(d));
	write(1, "\n", 1);
	dprintf(1, "CLIT %llu\n", (unsigned long long)mono_ms());   /* when (the respawn's 200 ms gap is asserted) */
	if (str_startswith(d, "onuleg")) {
		int f = open("/fake_line_off", O_RDONLY, 0);
		if (f >= 0) close(f);
		r = f >= 0 ? "errorcode=0 enable=0" : "errorcode=0 enable=1";
	}
	n = (u32)strlen(r);
	memcpy(d, r, n + 1);
	x->length = n + 1;
	x->error = 0;
	return 0;
}

void fault_here(void);
void crash_caller(void);
int overflow_here(int a);

__attribute__((noinline)) void fault_here(void)
{
	volatile int *p = (volatile int *)0x14;
	__asm__("" : "+r"(p));                         /* laundered: GCC's bounds warning on a literal address */
	*p = 1;
}

/* the caller whose return address the line must map (ra) */
__attribute__((noinline)) void crash_caller(void)
{
	fault_here();
	io_write_str(1, "fake: survived the fault\n");
}

__attribute__((noinline)) int overflow_here(int a)
{
	int r;
	__asm__ volatile("add %0, %1, %2" : "=r"(r) : "r"(a), "r"(1));
	return r;
}

int main(int argc, char **argv)
{
	const char *s = argc > 1 ? argv[1] : "";
	bool crashed = false;
	int sc;
	omio_init();                                   /* omcid_main.c's first statement */
	sc = omio_start_cycle(&crashed);               /* omcid_main.c: after the options, before any device opens */
	if (s[0] == 'i') {
		dprintf(1, "fake: idle start %d crashed %d\n", sc, crashed ? 1 : 0);
		return 0;
	}
	if (s[0] == 's')
		crash_caller();
	else if (s[0] == 'f')
		dprintf(1, "fake: sum %d\n", overflow_here(0x7fffffff));
	else if (s[0] == 'a')
		abort();
	io_write_str(1, "fake: end of main\n");
	return 0;
}

WM_WRAP_IOCTL(fake_ioctl)
