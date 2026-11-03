/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_swimage.h — ME 7 Software image + the OMCI software-download actions of OUR omcid (TASKS #375; TASKS #622, D36).
 *
 * Decode: port_scoping/omcid_build/SPEC_swdownload.md (stock2 omcid md5 5a40144b; every stock2 VA in omcid_me_swimage.c
 * is DATA from its disassembly, port_scoping/scripts/mips16_dis.py). Decision: DECISIONS D36 (user, 2026-10-15) — "We
 * should keep it and even allow the download to run, to analize the firmware sent and for instance fake the firmware
 * version on the next boot. We should again log this and save the firmware."
 *
 * TWO MODES (gpon.onu.olt_fw_download, read by the daemon at start):
 *   PRETEND (the default): the download runs to completion as on the vendor's unit — Start / Section / End answer as stock2
 *     does where its store SUCCEEDS (End 6, the re-sent End 0) when the I.363.5 CRC and the size are right AND a version can
 *     be read: a MIPS uImage's trailer (stock2's rule) or, OMCID-FIX(swdl cramfs version), a cramfs's /etc/sys.cfg SWVER
 *     (omcid_fwver.h) — read ON THE STREAM, OMCID-FIX(swdl stream version), so the answers never depend on whether a copy is
 *     kept; an image with neither is refused as stock2 refuses it (End 6, then 1; kept all the same). The bytes are
 *     kept in RAM for the user (a tmpfs file, when free memory allows: omcid_me_swimage.c "the memory rule") and their
 *     uImage header / version / SHA-256 are logged; after the OLT's Activate, ME 7 reports that image as running (and,
 *     as the vendor's activate commits, as committed), with the OLT's version — a PRETENCE, persisted so a power cycle keeps
 *     it, and the "reboot" the OLT then expects is a re-registration (ONE seam: the reregister hook, TASKS #620 repoints it).
 *   REFUSE: exactly the answers of TASKS #375's read-only ME 7 — stock2's on our kernel, where its store fails (no
 *     /proc/flashinfo): End 6 then 1, Activate / Commit 3; nothing kept, nothing pretended.
 * ⛔ IN BOTH MODES an OLT-pushed image is NEVER written to a flash slot, the U-Boot env or /overlay, nothing is activated
 * or committed for real, and nothing is executed: omcid_me_swimage.c poisons every write / exec / ioctl primitive
 * (#pragma GCC poison), and its only effects are the hooks below, whose daemon implementations (omcid_sys_swdl.c) write
 * ONLY the paths omcid_swdl_path_ok() allows (RAM files + the small pretence file). test/omcid_test_swimage.c replays
 * whole downloads + Activate + Commit and asserts that no other seam of the daemon is reached.
 */
#ifndef OMCID_SWIMAGE_H
#define OMCID_SWIMAGE_H

#include "omcid.h"
#include "omcid_oltreq.h"
#include "omng_mem.h"     /* the unit's memory floor and reserve (TASKS #636, W832) */
#include "base/base.h"

/* ================================================================================ ME 7 data layout (DATA)
 * stock2 record @0x46f3a0, data size 17 (me_init 0x422f68 copies 17 bytes, memcpy len 17 @0x423058); the model
 * (src/omcid/me_desc/omcid751_me.json "7"): 1 Version 14 B · 2 Is committed 1 B · 3 Is active 1 B · 4 Is valid 1 B, all
 * read-only. Offsets: the handlers read data[14] / [15] / [16] (Start 0x423816 / 0x42381c, Activate 0x4232ee). */
#define OMCID_SWIMAGE_CLASS        7u
#define OMCID_SWIMAGE_VERSION_LEN  14u
#define OMCID_SWIMAGE_OFF_VERSION  0u
#define OMCID_SWIMAGE_OFF_COMMITTED 14u
#define OMCID_SWIMAGE_OFF_ACTIVE   15u
#define OMCID_SWIMAGE_OFF_VALID    16u
#define OMCID_SWIMAGE_DATA_SIZE    17u
/* the version stock2 reports for an invalid slot or a failed env read (DATA: string @0x44b308, loaded @0x441a9e) */
#define OMCID_SWIMAGE_DEFAULT_VERSION "6BA1896SPE2C05"
/* the download timeout (DATA: Start passes 0x0dbba0 = 900000 ms to the timer @0x423922; its callback 0x4235f8 aborts) */
#define OMCID_SWIMAGE_TIMEOUT_MS   900000u

/* ================================================================================ the modes (D36) */
#define OMCID_SWDL_PRETEND 0u            /* the default (a zeroed configuration) */
#define OMCID_SWDL_REFUSE  1u
void omcid_swimage_mode_set(u32 mode);   /* the daemon, before omci_api_init_seq (the startup's test-mode row reads it) */
u32  omcid_swimage_mode(void);

/* ================================================================================ the bounds (every length is the OLT's)
 * declared size: a Start announcing more than OMCID_SWDL_SIZE_MAX (the unit's whole 16 MiB flash: no image for this unit
 * can be larger) answers 1 in PRETEND mode (stock2's answer when its malloc of the image fails, 0x440eb4); REFUSE keeps
 * #375's no-limit count. The driver's download window holds at most 0x2010 bytes (mod_onu OMCI_DL_BUF_SIZE, oracle
 * onu_gpe_omci_handle @0x2a244); a read of more is refused. */
#define OMCID_SWDL_SIZE_MAX     (16u * 1024u * 1024u)
#define OMCID_SWDL_WINDOW_MAX   0x2010u
#define OMCID_SWDL_SECTION      31u      /* the image bytes of one baseline Download Section (content[1..31]) */
/* THE MEMORY RULE (the capture lives in tmpfs = RAM; this unit has 58 MB and no swap). TASKS #622 (D36: the image is SAVED for
 * analysis, never installed), re-based on the unit's measured memory cliff by TASKS #636 / W832 (2026-10-21) — the capture is the
 * second elastic /tmp writer beside the logger, and it obeys the same two levels (src/common/omng_mem.h: the numbers, measured by
 * W831 on the bench spare, and why):
 *  · ADMISSION, at the Start: the image is captured only when /proc/meminfo MemAvailable >= the DECLARED size +
 *    OMCID_SWDL_MEM_ADMIT_KB (= OMNG_MEM_RESERVE_KB, 21,344 kB), compared in bytes — after the capture the unit still RESTS at
 *    the reserve, the level from which the worst burst measured (a 12,240 kB draw) ends at the floor, not under it. Until W832:
 *    size + 8 MiB, which left a ~7 MB capture resting where failing burst rounds started (14.7-17.8 MB, W831 §3).
 *    ⭐ THE LOGGER GIVES BACK FIRST (TASKS #643, W857): since W857 the logger keeps its history at rest (it gives it back only
 *    when a reading falls under OMNG_MEM_YIELD_KB), so MemAvailable alone undercounts what a capture can have. When the reading
 *    is short, omcid ASKS the logger for the shortfall (mem_yield: omng_yield.h — a file in /var/run/pon_watch.yield, answered
 *    in milliseconds; at most OMNG_YIELD_WAIT_MS, at once when no logger runs), then READS MemAvailable AGAIN and admits on
 *    that reading — the rule's level is unchanged, only what counts towards it: what the logger really gave back. Not enough
 *    even then = not kept, as before; the reason text says what the logger gave. And while the capture FILE exists (being
 *    written or kept), the logger yields at the reserve instead of its own level (pon_watch.c CAPTURE_PART / CAPTURE_FILE), so
 *    the history it would grow back cannot take the margin this admission promised.
 *  · PRESSURE RELEASE, while a capture file exists (being written or complete): omcid's loop calls omcid_swimage_tick on
 *    every pass (omcid_main.c — no thread); it reads MemAvailable at most every OMCID_SWDL_MEM_POLL_MS (1 s; 5 s until W832 —
 *    a burst falls ~0.2-0.6 MB a second, so 5 s could pass the floor's 704 kB margin unseen) and, UNDER OMCID_SWDL_MEM_DROP_KB
 *    (= OMNG_MEM_FLOOR_KB, 9,104 kB: the highest minimum of any failing burst round + 704 kB; 6 MiB until W832, under every
 *    failing round's minimum), deletes the capture FILE — its record stays (sizes, CRC, SHA-256 once complete), the download
 *    goes on, the pretence does not need the bytes. A dropped capture never comes back in that download: nothing re-admits
 *    (only a new Start is admitted, and it replaces the capture). An unreadable MemAvailable keeps the capture.
 *  The live unit at r658 rested at 17,184 kB (W831 §2): under the reserve before any capture, so there an OLT-pushed image is
 *  NOT kept — its record is (INFERENCE: the W822 / W824 levers raise that to ~21.6 MB, still short of an image + the reserve).
 *  That is the decision: the household's link over a copy of the provider's firmware.
 * Not kept / dropped = still counted, CRC-checked, hashed, its version READ (on the stream: omcid_fwver.h, W850) and logged, with
 * the reason and the MemAvailable reading (olt_requests.json sw_download.capture / capture_reason / capture_mem_kb, STATUS_SCHEMA
 * §25) — the memory rule decides whether a COPY is kept, never what the OLT is answered. */
#define OMCID_SWDL_MEM_ADMIT_KB OMNG_MEM_RESERVE_KB
#define OMCID_SWDL_MEM_DROP_KB  OMNG_MEM_FLOOR_KB
#define OMCID_SWDL_MEM_POLL_MS  1000u
#define OMCID_SWDL_REREG_DELAY_MS 10000u /* stock2's activate passes 10000 (0x423334) — INFERENCE: the vendor's reboot delay */

/* ================================================================================ "no reply" (shared-file request)
 * A Download-Section with AR = 0 gets NO response (DATA: stock2 0x42374e returns before writing the response when MT & 0x40
 * is clear; SPEC §2, executed). omcid_dispatch.c honours OMCI_RESULT_NO_REPLY (omcid.h). */
#ifndef OMCI_RESULT_NO_REPLY
#define OMCI_RESULT_NO_REPLY ((enum omci_result)0x100)
#endif

/* ================================================================================ the seams
 * READS: the env (the equipment group's env_get hook, omcid_equip.h — reused, never duplicated), the monotonic clock (its
 * clock_us), /proc/mtd (proc_mtd), the driver's download window (dl_window), MemAvailable (mem_kb), the pretence file
 * (pretend_load), the kept capture (cap_read: the fallback of the End's cramfs version reader, omcid_fwver.h — it reads the
 * stream first). WRITES — the only effects this group has: the driver's download TEST MODE (test_mode: an onu ioctl
 * FIO_ONU_TEST_MODE_SET "omci_download_enable=0|1", the one stock2 issues at start, 0x4343ac), the RAM capture
 * (cap_begin / cap_write / cap_end), the pretence file (pretend_save), the instance mask omci_ngd's rules read
 * (olt_mask), and the re-registration that stands in for the vendor's reboot (reregister). None of them can reach a flash
 * slot or the env: their daemon side (omcid_sys_swdl.c) writes only omcid_swdl_path_ok()'s paths. A NULL member = that
 * effect is not available (a download still runs: counted, CRC-checked, nothing kept). */
struct omcid_swimage_hooks {
	void *user;
	long (*proc_mtd)(void *user, char *buf, u32 cap);
	int  (*test_mode)(void *user, bool on);
	long (*dl_window)(void *user, u8 *buf, u32 cap);       /* the bytes of /proc/driver/onu/gpe_omci_dl_data, < 0 = error */
	long (*mem_kb)(void *user);                            /* MemAvailable in kB, < 0 unknown */
	long (*mem_yield)(void *user, u32 kb);                 /* TASKS #643 (W857): ask the logger to give back kb kB of its history
	                                                          first (omng_yield.h; bounded: OMNG_YIELD_WAIT_MS): the kB it gave
	                                                          back, < 0 no logger / no answer. NULL = never asked */
	int  (*cap_begin)(void *user, u32 size);               /* a new capture (replaces any kept image): 0 ok */
	int  (*cap_write)(void *user, const u8 *p, u32 n);     /* append: 0 ok */
	int  (*cap_end)(void *user, bool keep, char *path, u32 cap);   /* keep: the file stays (its path), else removed */
	int  (*cap_drop)(void *user);                          /* remove the COMPLETE capture file: 0, -ENOENT it was gone */
	long (*cap_read)(void *user, u32 off, u8 *buf, u32 n); /* READ the complete kept capture (n bytes at off; the count, < 0
	                                                          error): reader 2's fallback when the stream could not decide,
	                                                          omcid_fwver.h — never a write */
	int  (*pretend_load)(void *user, struct omcid_swdl_pretend *p);         /* 0 = one was read */
	int  (*pretend_save)(void *user, const struct omcid_swdl_pretend *p);   /* NULL p = remove it */
	void (*olt_mask)(void *user, u32 mask);                /* bit i: instance i reports an OLT-pushed version */
	int  (*reregister)(void *user, u32 delay_ms, const char *why);
};
void omcid_swimage_hooks_set(const struct omcid_swimage_hooks *h);   /* copied; NULL clears */

/* ================================================================================ the boot-time snapshot
 * stock2 reads every ME 7 value ONCE, at omci_api init (0x441ad8, called from 0x432676), and keeps a static copy of what its
 * first two ME 7 inits produced (0x4a3724 for image 0, 0x4a3710 for image 1): a later init — MIB-Reset re-creating the
 * template's `7 0` / `7 1` — re-serves THOSE boot values (SPEC §1, executed). Ours: the snapshot is taken by the first ME 7
 * init (or by the daemon calling omcid_swimage_boot_read() after wiring the hooks) and is never refreshed; neither MIB
 * build nor MIB-Reset clears it. PRETEND mode: the snapshot is the real one with the persisted pretence laid over it
 * (pretend_load), unless the real state differs from the pretence's basis (then the pretence is dropped and logged).
 * Returns 0, or < 0 if /proc/mtd could not be read — stock2's omci_api init FAILS then (0x43267c -> its error exit, no
 * daemon); ours records it here for the daemon to act on and reports image 0 active (the value stock2 derives when
 * /proc/mtd names neither slot). */
int  omcid_swimage_boot_read(void);
/* TASKS #620: the snapshot taken again (and the pretence re-read) — the in-process re-registration standing in for a restart */
int  omcid_swimage_reboot_read(void);
/* the snapshot of one image (0/1): version (14 B), committed, active, valid — false if img > 1 */
bool omcid_swimage_boot_values(u32 img, u8 version[OMCID_SWIMAGE_VERSION_LEN], u8 *committed, u8 *active, u8 *valid);
/* the REAL boot values (no pretence laid over), for the tests and the document */
bool omcid_swimage_real_values(u32 img, u8 version[OMCID_SWIMAGE_VERSION_LEN], u8 *committed, u8 *active, u8 *valid);
/* the parse of /proc/mtd stock2 does (0x4418b8): 0 / 1 = the running image, from the first partition named "image0"
 * (-> image 1 runs) or "image1" (-> image 0 runs); neither -> 0. Exported for the test. */
u32  omcid_swimage_running_from_mtd(const char *text);
/* the download progress of one image (0/1), for the test and a status reader: state 0 idle / 1 downloading / 3 stored, the
 * section bytes counted, and the image size the Start announced. false if img > 1. */
bool omcid_swimage_dl_state(u32 img, u32 *state, u32 *bytes, u32 *size);
/* the newest download's record (the document's sw_download) */
void omcid_swimage_dl_status(struct omcid_swdl_status *st);
/* (forgetting the pretence is rpcd's luci.gpon olt_fw_forget: it removes OMCID_SWDL_STATE_PATH and, when asked, restarts
 * omcid — the next start reports the real images; omcid itself writes the file only at an Activate / Commit) */
/* omcid_startup.c's report of the test-mode row it issued at start (stock2 0x4343ac): on = "=1"; rc = the ioctl's result */
void omcid_swimage_test_mode_note(bool on, int rc);
/* incremental ITU-T I.363.5 CRC-32 (MSB-first 0x04C11DB7, no inversion per step — stock2 0x4336b4, table @0x48205c);
 * exported so the test checks it against crc32_aal5. */
u32  omcid_swimage_crc_update(u32 crc, const u8 *p, u32 n);
/* the memory rule's PRESSURE RELEASE (above): omcid's loop calls it on every pass with CLOCK_MONOTONIC ms; it reads
 * MemAvailable at most every OMCID_SWDL_MEM_POLL_MS, and only while a capture file exists */
void omcid_swimage_tick(u64 now_ms);
/* tests: drop the snapshot, the hooks, the download state and the pretence; the mode back to PRETEND */
void omcid_swimage_config_reset(void);

/* the daemon's file seams + the OLT-requests record's hooks (omcid_sys_swdl.c, MIPS only): fills h's dl_window, mem_kb,
 * cap_*, pretend_*, olt_mask and sets the record's log / publish / wall-clock hooks */
void omcid_sys_swdl_hooks(struct omcid_swimage_hooks *h, s32 pid);

#endif /* OMCID_SWIMAGE_H */
