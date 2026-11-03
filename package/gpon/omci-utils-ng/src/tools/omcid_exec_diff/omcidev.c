/* SPDX-License-Identifier: GPL-2.0-only */
/* omcidev.c - TEST ONLY: the fake GPON device for STOCK2's omcid in the fidelity harness (TASKS #375, omcid_exec_diff.py).
 *
 * The FRONT for the vendor daemon (uClibc, dynamically linked): built freestanding (raw o32 syscalls) as libvxdf0.so.1
 * and injected by renaming the vendor ELF's DT_NEEDED libgcc_s.so.1 -> the same-length libvxdf0.so.1 (W761 sec 11.2, as
 * tools/vendor_exec_diff/fakedev.c). It precedes libc in the lookup scope and overrides:
 *
 *   open/close   an fd open()ed for /dev/onu0, /dev/optic0 or /dev/sfp_eeprom* is a GPON fd (core_fd_opened).
 *   ioctl        GPON fd -> core_ioctl (THE DRIVER MODEL, omcidev_core.h - shared with omcidev_wrap.c, the front for
 *                OUR omcid, so both daemons meet one model and write one record grammar); other fds -> the kernel.
 *   select       the vendor's event thread waits in select() on its notify fds (onu + optic); a regular file is always
 *                "ready", so here an onu fd is readable ONLY while its FIFO holds a released frame (core_fd_readable:
 *                events enabled on that fd and the feed has a released, unread frame); an optic fd never. Every other
 *                fd of the call goes to the real select in <= 20 ms slices until the caller's own timeout.
 *
 * Memory: stock2 always hands the driver valid pointers, so UCOPY_IN/OUT are plain copies (a NULL source/destination is
 * the one case refused, as -EFAULT).
 *
 * THE FEED, the fixtures and the record grammar: omcidev_core.h and README.md ("Records").
 */
#define UCOPY_IN(kdst, usrc, n) ucopy((kdst), (usrc), (n))
#define UCOPY_OUT(udst, ksrc, n) ucopy((udst), (ksrc), (n))
static int ucopy(void *dst, const void *src, unsigned int n)
{
	if (!dst || !src) return -14;
	for (unsigned int i = 0; i < n; i++) ((unsigned char *)dst)[i] = ((const unsigned char *)src)[i];
	return 0;
}
#include "omcidev_core.h"

extern int *__errno_location(void);

/* ------------------------------------------------------------------ open / close -------------------------------- */
__attribute__((visibility("default"))) int open(const char *path, int flags, int mode);
int open(const char *path, int flags, int mode)
{
	int fd = (int)sc3(NR_open, (sl)path, flags, mode);
	if (fd < 0) { *__errno_location() = -fd; return -1; }
	core_fd_opened(fd, path, (flags & 0x80) != 0);   /* uClibc MIPS O_NONBLOCK 0x80 */
	return fd;
}

__attribute__((visibility("default"))) int close(int fd);
int close(int fd)
{
	core_fd_closed(fd);
	int r = (int)sc3(NR_close, fd, 0, 0);
	if (r < 0) { *__errno_location() = -r; return -1; }
	return r;
}

/* ------------------------------------------------------------------ select ------------------------------------- */
struct tv { long sec, usec; };
#define FDW(n) (((n) + 31) / 32)

static int fd_in(const u32 *s, int fd) { return s && ((s[fd >> 5] >> (fd & 31)) & 1u); }

__attribute__((visibility("default"))) int select(int n, u32 *r, u32 *w, u32 *e, struct tv *tmo);
int select(int n, u32 *r, u32 *w, u32 *e, struct tv *tmo)
{
	int gp = 0, lim = n < 64 ? n : 64;
	for (int fd = 0; fd < lim; fd++)
		if (gfd[fd] && (fd_in(r, fd) || fd_in(w, fd) || fd_in(e, fd))) gp = 1;
	if (!gp) {
		sl rr = sc5(NR_newselect, n, (sl)r, (sl)w, (sl)e, (sl)tmo);
		if (rr < 0) { *__errno_location() = (int)-rr; return -1; }
		return (int)rr;
	}
	/* the requested sets minus every GPON fd; remember which onu fds asked for read */
	u32 r0[32], w0[32], e0[32], onu_req[2] = { 0, 0 };
	int nw = FDW(n) > 32 ? 32 : FDW(n);
	for (int i = 0; i < nw; i++) { r0[i] = r ? r[i] : 0; w0[i] = w ? w[i] : 0; e0[i] = e ? e[i] : 0; }
	for (int fd = 0; fd < lim; fd++) {
		if (!gfd[fd]) continue;
		u32 m = ~(1u << (fd & 31));
		if (gfd[fd] == DEV_ONU && fd_in(r, fd)) onu_req[fd >> 5] |= 1u << (fd & 31);
		r0[fd >> 5] &= m; w0[fd >> 5] &= m; e0[fd >> 5] &= m;
	}
	if (!__atomic_load_n(&g_waited, __ATOMIC_RELAXED)) {
		char desc[160], tb[32]; int dn = 0, tn = 0, first = 1;
		desc[0] = 0;
		for (int fd = 0; fd < lim; fd++)
			if (gfd[fd] && (fd_in(r, fd) || fd_in(w, fd) || fd_in(e, fd))) {
				if (!first) app(desc, &dn, sizeof desc, ",");
				first = 0;
				appu(desc, &dn, sizeof desc, (u32)fd); app(desc, &dn, sizeof desc, ":");
				app(desc, &dn, sizeof desc, dev_names[gfd[fd]]);
				if (!fd_in(r, fd)) app(desc, &dn, sizeof desc, "(not-read)");
			}
		tb[0] = 0;
		if (tmo) { appu(tb, &tn, sizeof tb, (u32)tmo->sec); app(tb, &tn, sizeof tb, "."); appu(tb, &tn, sizeof tb, (u32)tmo->usec); }
		else app(tb, &tn, sizeof tb, "inf");
		core_log_wait(desc, tb);
	}
	unsigned long long t0, t, dl = 0;
	now_us(&t0);
	if (tmo) dl = t0 + (unsigned long long)tmo->sec * 1000000ull + (unsigned long long)tmo->usec;
	for (;;) {
		u32 ready[2] = { 0, 0 };
		int avail = 0;
		for (int fd = 0; fd < lim; fd++)
			if (((onu_req[fd >> 5] >> (fd & 31)) & 1u) && core_fd_readable(fd)) { ready[fd >> 5] |= 1u << (fd & 31); avail = 1; }
		u32 r1[32], w1[32], e1[32];
		struct tv sl_tv = { 0, 0 };
		for (int i = 0; i < nw; i++) { r1[i] = r0[i]; w1[i] = w0[i]; e1[i] = e0[i]; }
		now_us(&t);
		if (!avail) {
			unsigned long long rem = tmo ? (dl > t ? dl - t : 0) : 20000ull;
			if (rem > 20000ull) rem = 20000ull;
			sl_tv.sec = 0; sl_tv.usec = (long)rem;
		}
		sl rr = sc5(NR_newselect, n, (sl)(r ? r1 : 0), (sl)(w ? w1 : 0), (sl)(e ? e1 : 0), (sl)&sl_tv);
		if (rr < 0) { *__errno_location() = (int)-rr; return -1; }
		now_us(&t);
		if (rr > 0 || avail || (tmo && t >= dl)) {
			int cnt = (int)rr;
			for (int i = 0; i < nw; i++) {
				if (r) r[i] = r1[i];
				if (w) w[i] = w1[i];
				if (e) e[i] = e1[i];
			}
			if (avail)
				for (int fd = 0; fd < lim; fd++)
					if ((ready[fd >> 5] >> (fd & 31)) & 1u) { r[fd >> 5] |= 1u << (fd & 31); cnt++; }
			if (tmo) {
				unsigned long long rem = dl > t ? dl - t : 0;
				tmo->sec = (long)(rem / 1000000ull); tmo->usec = (long)(rem % 1000000ull);
			}
			return cnt;
		}
	}
}

/* ------------------------------------------------------------------ ioctl -------------------------------------- */
__attribute__((visibility("default"))) int ioctl(int fd, unsigned long req, void *arg);
int ioctl(int fd, unsigned long req, void *arg)
{
	if (!core_dev(fd)) {
		int r = (int)sc3(NR_ioctl, fd, (sl)req, (sl)arg);     /* not a GPON fd: terminal/socket ioctls */
		if (r < 0) { *__errno_location() = -r; return -1; }
		return r;
	}
	int r = core_ioctl(fd, (u32)req, arg);
	if (r < 0) { *__errno_location() = -r; return -1; }
	return r;
}
