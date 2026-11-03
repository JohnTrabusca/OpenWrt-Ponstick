/* SPDX-License-Identifier: GPL-2.0-only */
/* shstub.c - TEST ONLY: the /bin/sh stub of every vendor_exec_diff chroot (W761 sec 11.2/11.3 axis 6); written for the usock
 * tool (RETIRED 2026-10-15, vendor_exec_diff.py RETIRED) and kept: any tool's system()/popen lands here.
 * uClibc's system() (and our applet's proc_spawn of /bin/sh -c) execs "/bin/sh" "-c" "<payload>"; this logs the argv
 * (skipping argv0) to /out/stublog, one [arg] per word, then exits.
 * EXIT CODE: 0, UNLESS an argument contains the sentinel "VEXDRC=<n>" -> _exit(n) (it let the harness exercise the retired
 * usock tool's exit-status FIX, W761 sec 12.3 FIX 2; any case may still use it).
 * A sentinel never appears in a real payload, so every other case still exits 0 and the stub log stays deterministic.
 * OUTPUT: none, UNLESS /fix/sh.stdout.<n> or /fix/sh.stdout exists -> its bytes on stdout, n = this invocation's number
 * counted in /fix/sh.n (0 first) — W845: what a popen()ed command answers (ocal's version reads); OUR side's twin is
 * src/ocal/ocal_sim.c __wrap_proc_capture.
 */
#include <stdio.h>
#include <stdlib.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
int main(int c, char **v)
{
	int rc = 0;
	int fd = open("/out/stublog", O_WRONLY | O_CREAT | O_APPEND, 0644);
	if (fd >= 0) {
		for (int i = 1; i < c; i++) {
			write(fd, "[", 1);
			write(fd, v[i], strlen(v[i]));
			write(fd, "]", 1);
		}
		write(fd, "\n", 1);
		close(fd);
	}
	char nb[16] = "0", path[48];
	int nf = open("/fix/sh.n", O_RDONLY);
	if (nf >= 0) { ssize_t k = read(nf, nb, sizeof nb - 1); nb[k > 0 ? k : 0] = 0; close(nf); }
	int n = atoi(nb);
	nf = open("/fix/sh.n", O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (nf >= 0) { int k = snprintf(nb, sizeof nb, "%d", n + 1); write(nf, nb, (size_t)k); close(nf); }
	snprintf(path, sizeof path, "/fix/sh.stdout.%d", n);
	int in = open(path, O_RDONLY);
	if (in < 0) in = open("/fix/sh.stdout", O_RDONLY);
	if (in >= 0) {
		char b[512];
		ssize_t n;
		while ((n = read(in, b, sizeof b)) > 0)
			write(1, b, (size_t)n);
		close(in);
	}
	for (int i = 1; i < c; i++) {
		char *p = strstr(v[i], "VEXDRC=");
		if (p) { rc = atoi(p + 7); break; }
	}
	return rc;
}
