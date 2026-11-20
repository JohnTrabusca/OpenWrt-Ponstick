/* SPDX-License-Identifier: GPL-2.0-only */
/* sfp_env.c — see sfp_env.h. SYS (MIPS). */
#include "sfp_env.h"
#include "../common/omng_env.h"   /* THE env open/lock/buffers and THE MTD guard (r626 D4); the installed path (W487 F2) */
#include "uenv/uenv.h"
#include "sfp_img.h"
#include "../common/omng_envguard.h"
#include "str/str.h"
#include "parse/parse.h"
#include "io/io.h"
#include "mono/mono.h"
#include "slog/slog.h"
#include "uenv/uenv.h"
#include <string.h>
#include <stdio.h>
#include <errno.h>
#include <syslog.h>
#include <sys/stat.h>

/* r626 D4 (W715 P3/F4): the env images are MAPPED while a snapshot or a write needs them and unmapped by env_invalidate()
 * (before r626: 3 x 128 KiB of static images, the 2 x 64 KiB of this unit's env dirtied at daemon start and kept for the
 * daemon's life). Every daemon-loop access begins with env_invalidate (a fresh read, as before), so this costs no env
 * load: the sandbox's load counts (sbx_diff F7/F9: strace opens of /etc/fw_env.config) are unchanged. */
static struct omng_uenv g_x;
#define g_env (g_x.e)
static int g_state;                         /* 0 = no snapshot, 1 = snapshot valid, < 0 = unreadable (the error) */
static int g_read_err;                      /* error of the last failed open, 0 after a good one */
static bool g_err_logged;                   /* one "unreadable" line per episode (reset by a good read) */
static u32 g_lock_ms = ENV_LOCK_WAIT_CLI_MS;

#define STAT_DIR "/var/run/omci-ng"
#define STAT_FILE STAT_DIR "/sfp_i2c.env"

static u32 uenv_flags(void) { return SFP_I2C_MTD_WRITE ? UENV_ALLOW_MTD_WRITE : 0; }
void env_invalidate(void) { g_state = 0; omng_uenv_release(&g_x); }
void env_lock_wait_ms(u32 ms) { g_lock_ms = ms; }
int env_read_error(void) { return g_read_err; }

/* The lock is taken by omng_uenv_open with OUR wait bound (uenv's own is a fixed 10 s, and a timeout there was
 * indistinguishable, to every caller, from "the key is absent" — W488 F1). Same file, same open flags and the same
 * flock(LOCK_EX) as fw_env_main.c and uenv, so every fw_* tool still serialises with us. */
static int open_locked(void)
{
	int r = omng_uenv_open(&g_x, NULL, NULL, uenv_flags(), true, g_lock_ms, NULL);
	g_read_err = r;
	if (!r) g_err_logged = false;
	else if (!g_err_logged) {
		g_err_logged = true;
		slog(LOG_ERR, "U-Boot environment unreadable (error %d%s): nothing is read from it or written to it",
			  r, r == -ETIMEDOUT ? ": lock wait exhausted" : r == -EBADMSG ? ": no copy has a valid CRC" : "");
	}
	return r;
}
static void close_locked(void)
{
	omng_uenv_unlock(&g_x);                  /* the images stay mapped: the snapshot (until env_invalidate) */
}

static int load(void)
{
	if (g_state) return g_state > 0 ? 0 : g_state;
	int r = open_locked();
	if (r) { g_state = r; return r; }
	close_locked();                         /* snapshot taken; lock released, like fw_printenv */
	g_state = 1;
	return 0;
}

int env_get(const char *name, char *out, u32 cap)
{
	out[0] = 0;
	if (load()) return ENV_UNREADABLE;
	const char *v = uenv_getvar(&g_env, name);
	if (!v || !*v) return ENV_ABSENT;       /* missing, or empty (stock's sscanf %[^\n] fails on "") */
	u32 lim = 1023u - (u32)strlen(name); /* stock read ONE 1024-byte fread of "name=value\n" */
	u32 i = 0;
	while (v[i] && v[i] != '\n' && i < lim && i + 1 < cap) { out[i] = v[i]; i++; }
	out[i] = 0;
	return 0;
}

/* ---------------------------------------------------------------------------------------------- stats */
static void stats_parse(const char *t, struct env_stats *st)
{
	memset(st, 0, sizeof *st);
	while (*t) {
		const char *k = t, *sp = t;
		while (*sp && *sp != ' ' && *sp != '\n') sp++;
		const char *v = *sp == ' ' ? sp + 1 : sp, *e = v;
		while (*e && *e != '\n') e++;
		u32 kl = (u32)(sp - k);
		char val[40];
		u32 vl = (u32)(e - v) < sizeof val - 1 ? (u32)(e - v) : sizeof val - 1;
		memcpy(val, v, vl);
		val[vl] = 0;
		u32 n = 0;
		parse_u32_full(val, 10, &n);
		if (kl == 6 && !strncmp(k, "writes", 6)) st->writes = n;
		else if (kl == 7 && !strncmp(k, "refused", 7)) st->refused = n;
		else if (kl == 8 && !strncmp(k, "failures", 8)) st->failures = n;
		else if (kl == 7 && !strncmp(k, "last_at", 7)) st->last_at = n;
		else if (kl == 8 && !strncmp(k, "last_key", 8)) strlcpy(st->last_key, val, sizeof st->last_key);
		t = *e ? e + 1 : e;
	}
}
void env_stats_read(struct env_stats *st)
{
	char buf[512];
	long n = io_read_file(STAT_FILE, buf, sizeof buf);
	if (n < 0) buf[0] = 0;
	stats_parse(buf, st);
}
/* called with the env lock held (or for a refusal, where a lost increment is harmless) */
static void stats_bump(int what, const char *key)
{
	struct env_stats st;
	env_stats_read(&st);
	if (what == 0) st.writes++;
	else if (what == 1) st.refused++;
	else st.failures++;
	if (key) strlcpy(st.last_key, key, sizeof st.last_key);
	st.last_at = (u32)(mono_ms() / 1000);
	char buf[256];
	int n = snprintf(buf, sizeof buf, "writes %u\nrefused %u\nfailures %u\nlast_key %s\nlast_at %u\n",
			    st.writes, st.refused, st.failures, st.last_key[0] ? st.last_key : "-", st.last_at);
	mkdir("/var/run", 0755);
	mkdir(STAT_DIR, 0755);
	io_replace_file(STAT_FILE, buf, (size_t)n, 0644);
}
void env_count_refused(const char *key) { stats_bump(1, key); }

/* ------------------------------------------------------------------------------------------ MTD guard */
/* omng_env.h's ONE guard (r626 D4): a char-device env is written only by the drop-in build (SFP_I2C_MTD_WRITE=1), running
 * as EXACTLY /usr/sbin/omng — "<path> (deleted)", the running daemon after an in-place upgrade of that file, is accepted
 * and logged once (config_onu refuses it) — and only to the mtdN /proc/mtd calls "uboot_env". The texts below are this
 * program's (its tests read them). */
static int mtd_guard(void)
{
	static bool deleted_logged;
	for (u32 i = 0; i < g_env.cfg.ndev; i++) {
		const struct uenv_dev *d = &g_env.cfg.dev[i];
		bool deleted = false;
		int g = omng_mtd_guard_dev(d->path, d->is_chr, SFP_I2C_MTD_WRITE, true, &deleted);
		if (deleted && !deleted_logged) {
			deleted_logged = true;
			slog(LOG_NOTICE, OMNG_PROGRAM_PATH " was replaced while this process runs; env writes stay allowed.");
		}
		switch (g) {
		case OMNG_MTD_OK: continue;
		case OMNG_MTD_SWITCH:
			/* constant-folded: the shipped build (switch = 1) carries no copy of this text — check-sfp_i2c asserts it */
			slog(LOG_WARNING, "U-Boot environment on %s not written: %s.", d->path,
				  SFP_I2C_MTD_WRITE ? "" : "this build has MTD writes disabled");
			break;
		case OMNG_MTD_EXE:
			slog(LOG_WARNING, "U-Boot environment on %s not written: not running as " OMNG_PROGRAM_PATH ".",
				  d->path);
			break;
		case OMNG_MTD_NOTMTD:
			slog(LOG_WARNING, "U-Boot environment not written: %s is not an /dev/mtdN device.", d->path);
			break;
		default:
			slog(LOG_WARNING, "U-Boot environment not written: %s is not the uboot_env partition.", d->path);
			break;
		}
		return -EPERM;
	}
	return 0;
}

static bool in_batch(const char *entry, const char *const *names, u32 n)
{
	for (u32 i = 0; i < n; i++) {
		size_t l = strlen(names[i]);
		if (!strncmp(entry, names[i], l) && entry[l] == '=') return true;
	}
	return false;
}

int env_update(const char *const *names0, const char *const *values0, u32 n0, const char *why, bool *written,
	       env_same_fn same, void *ctx)
{
	bool wr = false;
	if (written) *written = false;
	env_invalidate();
	int r = open_locked();
	if (r) {
		slog(LOG_ERR, "U-Boot environment not written (%s): cannot read it (error %d).", why, r);
		stats_bump(2, names0[0]);
		return ENV_EUNREADABLE;
	}
	/* the keys whose stored value is NOT equivalent (same() under this lock, on this read) */
	const char *names[8], *values[8];
	u32 n = 0;
	for (u32 i = 0; i < n0 && n < 8; i++) {
		const char *cur = same ? uenv_getvar(&g_env, names0[i]) : 0, *val = values0[i];
		if (cur && same(i, cur, ctx, &val)) continue;
		names[n] = names0[i];
		values[n] = val;                       /* W862: the callback's value, when it built one from the stored */
		n++;
	}
	/* W523 credential guard (omng_envguard.h): never DELETE nPassword / nSerial / goi_config / ethaddr. The tripwire
	 * below guards the variables OUTSIDE the batch; this one guards the ones IN it — the -g mode-1 delete of nPassword
	 * passed the tripwire because it was in the batch. The whole write is refused, like a tripwire hit. */
	for (u32 i = 0; i < n; i++) {
		const char *pv = uenv_getvar(&g_env, names[i]);
		if (omng_env_refuse_delete(names[i], values[i], pv && pv[0])) {
			slog(LOG_ERR, "U-Boot environment not written (%s): it would delete %s (credential guard).", why,
				  names[i]);
			stats_bump(1, names[i]);
			r = -EPERM;
			goto out;
		}
	}
	u32 hdr = g_env.redundant ? 5 : 4, dlen = g_env.envsize - hdr;
	const u8 *cur = g_env.img[g_env.current] + hdr;
	u8 *sim = g_env.work + hdr;
	bool any = false;
	if (!n) goto out;
	memcpy(g_env.work, g_env.img[g_env.current], g_env.envsize);
	for (u32 i = 0; i < n && !r; i++) {
		bool ch = false;
		r = uenv_set(sim, dlen, names[i], values[i], &ch);
		any |= ch;
	}
	if (r) {
		slog(LOG_ERR, "U-Boot environment not written (%s): the new values do not fit (error %d).", why, r);
		stats_bump(2, names[0]);
		goto out;
	}
	if (!any) goto out;                     /* S1/S4: nothing changes -> no erase, no write */
	/* tripwire: every variable outside the batch (goi_config above all) must survive byte-identical */
	for (const char *e = uenv_next(cur, dlen, NULL); e; e = uenv_next(cur, dlen, e)) {
		if (in_batch(e, names, n)) continue;
		const char *eq = strchr(e, '=');
		if (!eq) continue;
		char nm[128];
		strlcpy(nm, e, MIN(sizeof nm, (size_t)(eq - e + 1)));
		const char *nv = uenv_get(sim, dlen, nm);
		if (!nv || !str_eq(nv, eq + 1)) {
			slog(LOG_ERR, "U-Boot environment not written (%s): %s would change (tripwire).", why, nm);
			stats_bump(2, names[0]);
			r = -EIO;
			goto out;
		}
	}
	r = mtd_guard();
	if (r) { stats_bump(1, names[0]); goto out; }
	{
		char unsafe[160];
		unsafe[0] = 0;
		/* 2026-10-17 (omng_envsafe.h): refused whole when the env is not the copy U-Boot boots, or not where the config says */
		r = omng_uenv_setvars(&g_x, names, values, n, &wr, unsafe, sizeof unsafe);
		if (r == -EPROTO)
			slog(LOG_ERR, "U-Boot environment not written (%s): %s.", why, unsafe);
	}
	if (r) {
		if (r != -EPROTO)
			slog(LOG_ERR, "U-Boot environment write failed (%s): error %d.", why, r);
		stats_bump(2, names[0]);
	} else if (wr) {
		char keys[160];
		strbuf sb;
		sb_init(&sb, keys, sizeof keys);
		for (u32 i = 0; i < n; i++) sb_printf(&sb, "%s%s", i ? "," : "", names[i]);
		slog(LOG_NOTICE, "U-Boot environment written (%s): %s", why, keys);
		stats_bump(0, names[n - 1]);
	}
out:
	close_locked();
	env_invalidate();
	if (written) *written = wr;
	return r;
}

int env_set(const char *const *names, const char *const *values, u32 n, const char *why, bool *written)
{
	return env_update(names, values, n, why, written, 0, 0);
}
