/* SPDX-License-Identifier: GPL-2.0-only */
/* ioctl_dump_shim.c — a TEST-ONLY LD_PRELOAD for the vendor (uClibc) optic CLI under qemu (goi_normalise_test.py): its
 * ioctl() writes "IOCTL <cmd> <payload hex>\n" to fd 2 (the Lantiq fio envelope {s32 error; u32 length; void *data},
 * packed) and returns -1 without calling the kernel. Freestanding: no libc, raw o32 syscalls only. Never shipped. */
struct fio { int error; unsigned length; const unsigned char *data; } __attribute__((packed));

static long sys3(long n, long a, long b, long c)
{
	register long v0 __asm__("$2") = n;
	register long a0 __asm__("$4") = a;
	register long a1 __asm__("$5") = b;
	register long a2 __asm__("$6") = c;
	register long a3 __asm__("$7");
	__asm__ volatile("syscall" : "+r"(v0), "=r"(a3) : "r"(a0), "r"(a1), "r"(a2)
			 : "$1", "$3", "$8", "$9", "$10", "$11", "$12", "$13", "$14", "$15", "$24", "$25", "hi", "lo", "memory");
	return a3 ? -v0 : v0;
}

static void hex(char *o, unsigned v, int n) { for (int i = n - 1; i >= 0; i--) { o[i] = "0123456789abcdef"[v & 15]; v >>= 4; } }

int ioctl(int fd, unsigned long req, void *arg)
{
	static char b[4200];
	int k = 0;
	const char *p = "IOCTL ";
	while (*p) b[k++] = *p++;
	hex(b + k, (unsigned)req, 8);
	k += 8;
	b[k++] = ' ';
	const struct fio *f = (const struct fio *)arg;
	if (f && f->data && f->length <= 2048)
		for (unsigned i = 0; i < f->length; i++) { hex(b + k, f->data[i], 2); k += 2; }
	b[k++] = '\n';
	sys3(4004, 2, (long)b, k);
	(void)fd;
	return -1;
}
