/* SPDX-License-Identifier: GPL-2.0-only */
/* omsh.c - TEST ONLY: the /bin/sh stub of the omcid fidelity harness (omcid_exec_diff.py). A copy of
 * tools/vendor_exec_diff/shstub.c (logs the argv after argv0 to /out/stublog, one [arg] per word) that also ANSWERS:
 * omcid reads the U-Boot env through popen("fw_printenv <name> 2>&-") (DATA: the stub log of the first run), so a
 * command string found in /fix/sh.map prints its fixture output on stdout and exits with its fixture code.
 * /fix/sh.map: one line per command, "<command>\t<rc>\t<stdout>", the stdout with \n escapes. A command that is not
 * in the map prints nothing and exits 0 (shstub's behaviour).
 * Run under another name (the harness installs copies as /usr/sbin/fw_printenv and /usr/sbin/fw_setenv: OUR omcid execs
 * those with an argv, no shell — src/omcid/omcid_main.c hook_env_get/hook_env_set), the stub logs "[argv0:<name>]" then
 * the words, and answers "<name> <args...> 2>&-" from the map (stock2's popen string for the same read), else
 * "<name> <args...>".
 */
#include <stdio.h>
#include <stdlib.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>

static void unescape_put(const char *s)
{
	char out[4096];
	size_t n = 0;
	for (; *s && n < sizeof out - 1; s++) {
		if (s[0] == '\\' && s[1] == 'n') { out[n++] = '\n'; s++; }
		else if (s[0] == '\\' && s[1] == 't') { out[n++] = '\t'; s++; }
		else if (s[0] == '\\' && s[1] == '\\') { out[n++] = '\\'; s++; }
		else out[n++] = *s;
	}
	if (n) write(1, out, n);
}

static int map_answer(const char *cmd)
{
	FILE *m = fopen("/fix/sh.map", "r");
	char line[8192];
	while (m && fgets(line, sizeof line, m)) {
		char *t1 = strchr(line, '\t'), *t2, *nl;
		if (!t1) continue;
		*t1 = 0;
		t2 = strchr(t1 + 1, '\t');
		if (!t2) continue;
		*t2 = 0;
		if ((nl = strchr(t2 + 1, '\n'))) *nl = 0;
		if (!strcmp(line, cmd)) {
			unescape_put(t2 + 1);
			fclose(m);
			return atoi(t1 + 1);
		}
	}
	if (m) fclose(m);
	return -1;
}

int main(int c, char **v)
{
	const char *base = strrchr(v[0], '/') ? strrchr(v[0], '/') + 1 : v[0];
	int fd = open("/out/stublog", O_WRONLY | O_CREAT | O_APPEND, 0644);
	if (strcmp(base, "sh") != 0) {          /* a multi-call name: fw_printenv / fw_setenv */
		char cmd[4096];
		size_t n;
		int rc;
		if (fd >= 0) {
			write(fd, "[argv0:", 7);
			write(fd, base, strlen(base));
			write(fd, "]", 1);
			for (int i = 1; i < c; i++) {
				write(fd, "[", 1);
				write(fd, v[i], strlen(v[i]));
				write(fd, "]", 1);
			}
			write(fd, "\n", 1);
			close(fd);
		}
		n = (size_t)snprintf(cmd, sizeof cmd, "%s", base);
		for (int i = 1; i < c && n < sizeof cmd; i++)
			n += (size_t)snprintf(cmd + n, sizeof cmd - n, " %s", v[i]);
		if (n + 6 < sizeof cmd) {
			strcpy(cmd + n, " 2>&-");
			if ((rc = map_answer(cmd)) >= 0)
				return rc;
			cmd[n] = 0;
		}
		rc = map_answer(cmd);
		return rc >= 0 ? rc : 0;
	}
	if (fd >= 0) {
		for (int i = 1; i < c; i++) {
			write(fd, "[", 1);
			write(fd, v[i], strlen(v[i]));
			write(fd, "]", 1);
		}
		write(fd, "\n", 1);
		close(fd);
	}
	if (c >= 3 && !strcmp(v[1], "-c")) {
		FILE *m = fopen("/fix/sh.map", "r");
		char line[8192];
		while (m && fgets(line, sizeof line, m)) {
			char *t1 = strchr(line, '\t'), *t2, *nl;
			if (!t1) continue;
			*t1 = 0;
			t2 = strchr(t1 + 1, '\t');
			if (!t2) continue;
			*t2 = 0;
			if ((nl = strchr(t2 + 1, '\n'))) *nl = 0;
			if (!strcmp(line, v[2])) {
				unescape_put(t2 + 1);
				fclose(m);
				return atoi(t1 + 1);
			}
		}
		if (m) fclose(m);
	}
	return 0;
}
