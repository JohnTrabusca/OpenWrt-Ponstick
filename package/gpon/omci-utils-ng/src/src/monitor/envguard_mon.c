/* SPDX-License-Identifier: GPL-2.0-only */
/* envguard_mon.c — W523: monitor's env writer (monitor.c env_set: reads the env, then spawns /usr/sbin/fw_setenv for
 * what changes) run on ONE batch from the command line, inside src/common/envguard_test.py's chroot, which has NO
 * fw_setenv: a batch the guard lets through fails the spawn (-ENOENT = -2), a refused one returns -EPERM (-1)
 * without spawning, an unchanged one returns 0.
 *   envguard_mon NAME=VALUE [NAME=VALUE ...]      (an empty VALUE deletes)
 * Prints "rc=<env_set's return>". */
#define main monitor_main_unused
#include "monitor.c"
#include "base/base.h"
#include <string.h>
#include <stdio.h>
#undef main
int main(int argc, char **argv, char **envp);
int main(int argc, char **argv, char **envp)
{
	(void)envp;
	static char buf[8][128];
	const char *n[8], *v[8];
	u32 k = 0;
	for (int i = 1; i < argc && k < 8; i++) {
		const char *eq = strchr(argv[i], '=');
		if (!eq) continue;
		strlcpy(buf[k], argv[i], MIN(sizeof buf[k], (size_t)(eq - argv[i] + 1)));
		n[k] = buf[k];
		v[k] = eq + 1;
		k++;
	}
	int r = env_set(n, v, k);
	dprintf(1, "rc=%d\n", r);
	return 0;
}
