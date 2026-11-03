/* SPDX-License-Identifier: GPL-2.0-only */
/* mtd_guard_test.c — W487 F2 / W488 F18 regression: sfp_env.c's MTD guard compiled exactly as the SHIPPED
 * build (SFP_I2C_MTD_WRITE=1), exercised from wherever mtd_guard_test.sh starts this binary (a user-namespace chroot with a
 * FAKE /proc/mtd). A fabricated config says dev[0] = /dev/mtd1 (a character device); nothing is opened for writing —
 * only the guard runs. Prints one line: "<argv0> guard=<rc>". */
#include "sfp_env.c"
#include <string.h>
#include <stdio.h>
int main(int argc, char **argv, char **envp)
{
	(void)argc; (void)envp;
	strlcpy(g_env.cfg.dev[0].path, "/dev/mtd1", sizeof g_env.cfg.dev[0].path);
	g_env.cfg.dev[0].is_chr = true;
	g_env.cfg.ndev = 1;
	int r = mtd_guard();
	dprintf(1, "%s guard=%d\n", argv[0], r);
	return 0;
}
