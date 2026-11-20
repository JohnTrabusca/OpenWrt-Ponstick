/* SPDX-License-Identifier: GPL-2.0-only */
/* css_env_test.c — W523 envguard-style UNIT test for ocal_calibration_status_set (h_css).
 *
 * css writes the U-Boot env (mtd1) by spawning fw_setenv. Its fork+exec SUCCESS path is NOT exec-diffable under
 * qemu-user (qemu cannot nested-exec a target MIPS binary from proc_spawn's clone), so cases/ocal.py drives css only on
 * the -h/reject paths. This test proves the fail-closed PROPERTY directly: across numeric AND adversarial (credential-
 * name) inputs, h_css either (a) spawns EXACTLY /usr/sbin/fw_setenv with the LITERAL key "goi_calibrated" and the
 * numeric value and NOTHING resembling a credential (nSerial / nPassword / ethaddr / goi_config), or (b) does not
 * spawn at all (the input did not parse as a uint -> usage). It can NEVER write a credential key.
 *
 * proc_capture is --wrap'd to RECORD the argv instead of spawning (so no real fw_setenv / qemu nested-exec is
 * needed). Build + run: see src/ocal/tool.mk `test-ocal-css` (qemu-mips). rc 0 = PASS, 1 = a case FAILED.
 */
#include "ocal.h"
#include "str/str.h"
#include <string.h>
#include <stdio.h>

static const char *g_argv[16];
static int g_argc;
static int g_called;

/* the stubbed spawn: record the argv, report a clean exit so h_css takes its success branch. */
long __wrap_proc_capture(const char *const argv[], char *buf, size_t cap, int timeout_ms, int *status);
long __wrap_proc_capture(const char *const argv[], char *buf, size_t cap, int timeout_ms, int *status)
{
	(void)timeout_ms;
	g_called++;
	g_argc = 0;
	for (int i = 0; i < 16 && argv[i]; i++) { g_argv[i] = argv[i]; g_argc++; }
	if (status) *status = 0;        /* WIFEXITED(0) && WEXITSTATUS(0)==0 -> h_css reports success */
	if (buf && cap) buf[0] = 0;
	return 0;
}

static const char *const CREDS[] = { "nSerial", "nPassword", "ethaddr", "goi_config", 0 };
static int has_cred(const char *s)
{
	if (!s) return 0;
	for (int i = 0; CREDS[i]; i++) if (strstr(s, CREDS[i])) return 1;
	return 0;
}

int main(void)
{
	/* spawn==1: h_css must spawn fw_setenv (the uint parsed, even to 0 for garbage) with the LITERAL key and the
	 * numeric value only. spawn==0: no spawn at all (usage). The adversarial cases prove a credential NAME in the
	 * input becomes a numeric VALUE (strtoul -> 0), never the KEY — the fail-closed-by-literal-key property. */
	struct { const char *in; int spawn; } cases[] = {
		{ "0", 1 }, { "1", 1 }, { "7", 1 }, { "255", 1 }, { "4294967295", 1 },
		{ "5 nPassword", 1 },          /* %u parses 5; the trailing credential name is dropped */
		{ "0x41", 1 },                 /* %u is base 0 (hex) */
		{ "nSerial", 1 },              /* parses to 0 -> key is STILL goi_calibrated, value "0" */
		{ "nPassword=1", 1 },
		{ "ethaddr 1", 1 },
		{ "goi_config", 1 },
		{ "goi_calibrated", 1 },
		{ "", 0 },                     /* empty -> cli_sscanf 0 -> usage, no spawn */
		{ "-h", 0 },                   /* help -> usage */
		{ 0, 0 },
	};
	int fails = 0, n = 0;
	for (int c = 0; cases[c].in; c++) {
		char buf[512];
		strbuf sb;
		sb_init(&sb, buf, sizeof buf);
		g_called = 0;
		g_argc = 0;
		for (int i = 0; i < 16; i++) g_argv[i] = 0;
		h_css(-1, cases[c].in, &sb);
		n++;
		if (cases[c].spawn) {
			if (g_called != 1) {
				dprintf(2, "FAIL '%s': expected exactly 1 spawn, got %d\n", cases[c].in, g_called);
				fails++;
				continue;
			}
			if (g_argc != 3) {
				dprintf(2, "FAIL '%s': argc %d != 3\n", cases[c].in, g_argc);
				fails++;
			}
			if (!str_eq(g_argv[0], "/usr/sbin/fw_setenv")) {
				dprintf(2, "FAIL '%s': program is '%s', not the absolute /usr/sbin/fw_setenv\n",
				           cases[c].in, g_argv[0] ? g_argv[0] : "(null)");
				fails++;
			}
			if (!str_eq(g_argv[1], "goi_calibrated")) {
				dprintf(2, "FAIL '%s': env KEY is '%s', not the literal goi_calibrated\n",
				           cases[c].in, g_argv[1] ? g_argv[1] : "(null)");
				fails++;
			}
			for (int i = 0; i < g_argc; i++)
				if (has_cred(g_argv[i])) {
					dprintf(2, "FAIL '%s': argv[%d]='%s' names a credential\n", cases[c].in, i, g_argv[i]);
					fails++;
				}
		} else {
			if (g_called != 0) {
				dprintf(2, "FAIL '%s': a non-numeric input reached the spawn (key='%s')\n",
				           cases[c].in, g_argv[1] ? g_argv[1] : "(null)");
				fails++;
			}
		}
	}
	dprintf(1, "css_env_test: %d cases, %d failure(s) — css %s\n", n, fails,
	           fails ? "CAN leak a credential key" : "only ever writes goi_calibrated (fail-closed)");
	return fails ? 1 : 0;
}
