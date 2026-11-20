/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_env.h — THE U-Boot environment access of every omci-utils-ng program, and THE MTD write guard (r626 D4, W715 P3).
 *
 * WHY ONE MODULE. Before r626 four programs opened the env four ways (config_onu co_sys.c, sfp_i2c sfp_env.c, monitor,
 * goi_decode: three kept 2-3 x 128 KiB of static images, sfp_i2c for its whole life), and the rule that keeps mtd1 — this
 * unit's ONLY goi_config — from being written by a stray copy existed twice (co_sys.c, sfp_env.c), with two `/proc/self/exe`
 * checks and two /proc/mtd parsers. A safety rule in two copies drifts. Here it is once (and its /proc/mtd read is lib/mtd's
 * mtd_name_of, the one parser of every program since W908).
 *
 * 1. THE MTD WRITE GUARD — omng_mtd_guard_dev(): a CHARACTER-DEVICE env is written only when ALL hold:
 *      (a) the program's single compile-time switch is on (CONFIG_ONU_MTD_WRITE / SFP_I2C_MTD_WRITE; 0 in every sandbox
 *          and test build);
 *      (b) this process RUNS AS the installed program: /proc/self/exe IS OMNG_PROGRAM_PATH exactly (W487 F2: a suffix
 *          match let an install-tree copy under /tmp through). A caller may accept "<path> (deleted)" — the running
 *          daemon after an in-place replace of that file (sfp_i2c) — or not (config_onu: refused);
 *      (c) the path is /dev/mtdN and /proc/mtd names that mtdN "uboot_env" (both images: DATA, stock dmesg + our DTS).
 *    A regular file (tests, sandboxes) is always allowed. An accident guard, not a security boundary. The CALLER logs the
 *    refusal in its own words (the texts are part of its tests and of the stock-vs-ours differential).
 *
 * 2. OPEN / LOCK / BUFFERS — omng_uenv_open(): both copies read into MAPPED buffers (mmap on open, munmap on
 *    omng_uenv_release: nothing stays resident between uses), /var/lock created as the boot scripts do, and the lock
 *    either taken by uenv itself (its fixed 10-s bound: config_onu, monitor, goi_decode) or HERE with the caller's bound
 *    and a notice when it has to wait (sfp_i2c: 60 s for the verbs, 10 s inside the daemon loop — W488 F1). The writers'
 *    rules (credential guard, tripwire, compare-first) stay in each writer; each one calls the guard above before writing.
 *
 * PURE part (the text rules of the guard) is static inline: host tests include this header as is. */
#ifndef OMNG_ENV_H
#define OMNG_ENV_H

#include "base/base.h"
#include "omng_paths.h"
#include "uenv/uenv.h"
#include <string.h>
#include <stdio.h>
#include "omng_paths.h"
#include "omng_envsafe.h"
#include "mtd/mtd.h"

/* exe == want exactly; with accept_deleted also "want (deleted)" (*deleted then true). PURE. */
static inline bool omng_exe_is(const char *exe, const char *want, bool accept_deleted, bool *deleted)
{
	static const char del[] = " (deleted)";
	u32 i = 0;
	*deleted = false;
	while (want[i] && exe[i] == want[i]) i++;
	if (want[i]) return false;
	if (!exe[i]) return true;
	if (!accept_deleted) return false;
	for (u32 k = 0; del[k]; k++) if (exe[i + k] != del[k]) return false;
	if (exe[i + sizeof del - 1]) return false;
	*deleted = true;
	return true;
}

#if defined(__mips__)
#include "uenv/uenv.h"

/* the guard's verdict for ONE env device (the caller words the refusal) */
enum omng_mtd_verdict { OMNG_MTD_OK, OMNG_MTD_SWITCH, OMNG_MTD_EXE, OMNG_MTD_NOTMTD, OMNG_MTD_NAME };
/* path / is_chr: the device as uenv examined it (or as a child's open would see it); write_switch: the program's
 * compile-time MTD switch; accept_deleted: see (b); *deleted (may be NULL): the exe matched as "(deleted)". */
int omng_mtd_guard_dev(const char *path, bool is_chr, bool write_switch, bool accept_deleted, bool *deleted);
/* the same three conditions for an mtd /proc/mtd must name `want` (W844, TASKS #637: `omng unit_env reset` erases "rootfs_data" in
 * preinit and, asked, the free slot "image0" / "image1"; omng_mtd_guard_dev is this with "uboot_env") */
int omng_mtd_guard_named(const char *path, bool is_chr, bool write_switch, bool accept_deleted, bool *deleted, const char *want);

struct omng_uenv {
	struct uenv e;     /* the env, valid after a successful omng_uenv_open until omng_uenv_release */
	u8 *mem;              /* the mapped images: copy 0, copy 1 [, the work image of a writer] */
	u32 len;
	int lockfd;           /* the lock taken HERE (lock_ms != OMNG_UENV_RT_LOCK) while own_lock */
	bool own_lock;
	bool locked;          /* opened and not yet unlocked (the lock is held) */
};
#define OMNG_UENV_RT_LOCK 0xffffffffu   /* lock_ms: uenv takes the lock itself (its fixed 10-s bound) */
/* TASKS #732 (W1147): a lock taken HERE (a bounded lock_ms) that another process holds is waited for SILENTLY this long first:
 * a reader holds the lock only while it reads both copies — DATA: a whole fw_printenv process lived 71 ms on the busy live unit
 * (port_scoping/ISSUE_LIVE_PON_DROPS_R660.md step 8, fork .588 -> exit .659), the logger's fw_printenv + uci show learn takes
 * ~40 ms on the spare (W819) — so a wait shorter than this is the lock protocol working, as fw_printenv itself waits without a
 * word. Past it a NOTICE names the holder (pid and name, from /proc/locks) and the wait goes on to lock_ms; when lock_ms runs
 * out a WARNING names it again. (Until W1147 the notice fired on ANY contention, a millisecond one included.) */
#define OMNG_UENV_LOCK_NOTICE_MS 1000u
/* Open the env: cfg / lock NULL = /etc/fw_env.config, /var/lock/fw_printenv.lock; uenv_flags = UENV_*; writer = also
 * map the work image (uenv_setvars needs it). A mapping x already holds is reused (same address); otherwise one is
 * made. Returns 0 (the lock is held) or -errno with nothing locked (the mapping is kept until omng_uenv_release).
 * `tag` (may be NULL) names the program in the "waiting for the lock" notice of a lock taken here (OMNG_UENV_LOCK_NOTICE_MS). */
int omng_uenv_open(struct omng_uenv *x, const char *cfg, const char *lock, u32 uenv_flags, bool writer, u32 lock_ms,
		  const char *tag);
/* uenv_close + the lock released; the images stay readable (a snapshot) until omng_uenv_release */
void omng_uenv_unlock(struct omng_uenv *x);
/* unlock if needed, unmap; x is then closed (omng_uenv_open may reuse it). Safe on a closed or zeroed x. */
void omng_uenv_release(struct omng_uenv *x);
static inline bool omng_uenv_mapped(const struct omng_uenv *x) { return x->mem != NULL; }

/* 3. IS IT SAFE TO WRITE (2026-10-17, omng_envsafe.h): the env x holds open is the one U-Boot boots from, at the place
 *    /etc/fw_env.config says. OMNG_ENVSAFE_OK or the reason (why: one sentence for the log). x must be open (locked). The
 *    absolute offset of a /dev/mtdN copy is /sys/class/mtd/mtdN/offset (decimal; Linux mtdpart.c offset_show) + its config
 *    offset; a regular file has none (test builds with -DOMNG_ENVSAFE_TEST_HOOKS: $OMNG_ENVSAFE_FILE_BASE, hex). */
int omng_uenv_safety(const struct omng_uenv *x, char *why, u32 cap);
/* uenv_setvars behind the verdict: a batch that changes nothing returns 0 unwritten as before (no refusal, no log, so an
 *    every-boot no-op stays silent); one that would write is refused with -EPROTO, nothing written, why filled, when the
 *    verdict is not OK. Every omci-utils-ng writer calls this instead of uenv_setvars (co_sys.c co_env_set, sfp_env.c
 *    env_update); monitor.c env_check tests omng_uenv_safety itself (its write is a fw_setenv spawn). */
int omng_uenv_setvars(struct omng_uenv *x, const char *const *names, const char *const *values, u32 n, bool *written,
		      char *why, u32 cap);
/* uenv_setimage behind the same verdict (W846, TASKS #638: the env rebuild writes a whole new area, one copy at a time): refused
 *    with -EPROTO, nothing written, why filled, whenever it would write and the verdict is not OK; the hook below runs after a
 *    write like omng_uenv_setvars'. */
int omng_uenv_setimage(struct omng_uenv *x, const u8 *data, u32 dlen, bool force, bool *written, char *why, u32 cap);
/* 4. AFTER A WRITE (W841, TASKS #639): when omng_uenv_setvars has written a new image (*written true), it calls this hook with x
 *    still open and locked and x->e's current copy = the image just written. NULL (the default) = nothing. /usr/sbin/omng
 *    installs omng_unitsnap_after_write (src/common/omng_unitsnap.h: the unit snapshot's write-through) for every applet, so
 *    every env writer of the program keeps /etc/omci-ng/unit_env.snapshot current; a standalone test build has no hook unless
 *    it installs one. The hook must not reopen the env (the lock is held) and cannot fail the write. */
extern void (*omng_env_written_hook)(struct omng_uenv *x);
/* The boot-time check: `config_onu init` runs it once per boot, before the first env writer of the boot (config_onu.c). It
 *    reads the env READ-ONLY and, unless the verdict is OK, writes `flag` (NULL = OMNG_ENV_UNSAFE_FLAG) with "<verdict>: <why>"
 *    and logs ONE err line naming `tag`; on OK removes `flag`. The flag is a published verdict for a person: no program reads it
 *    (every writer of ours asks omng_uenv_safety itself; uboot-tools' fw_setenv refuses on its own — its patch 110). Returns
 *    OMNG_ENVSAFE_*. */
/* 5. PREINIT (W950): the env config to open before the overlay holds /etc/fw_env.config — NULL (it exists) or tmpcfg, written
 *    with this board's geometry on the mtd /proc/mtd names "uboot_env" (omng_env.c; unit_env's reset and flash_map's preinit). */
const char *omng_uenv_preinit_cfg(const char *tmpcfg);
#define OMNG_ENV_UNSAFE_FLAG "/var/run/omci-ng/uboot_env_unsafe"
int omng_env_boot_check(const char *flag, const char *tag);
#endif

#endif
