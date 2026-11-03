/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_sys_swdl.c — the daemon's side of the OLT-requests record and of the software-image group's FILE seams (TASKS #622,
 * D35 / D36; SYS tier, MIPS only). The pure halves: omcid_oltreq.c (the record, the document) and omcid_me_swimage.c (ME 7).
 *
 * WHAT IT WRITES — and nothing else (every open / rename / unlink path is asked of omcid_swdl_path_ok() first, the ONE
 * allowlist, omcid_oltreq.h; a path it refuses is never touched and the call fails):
 *   /tmp/olt_fw/olt_image.part -> .bin   the RAM capture of an OLT-pushed image (tmpfs: RAM, gone at the next boot; never a
 *                                        flash slot, never /overlay — OpenWrt's /tmp is tmpfs, checked at the capture's
 *                                        start: statfs magic, below)
 *   /etc/omci-ng/olt_fw.state            the pretence (D36): a few hundred bytes, written ONLY at an OLT Activate / Commit /
 *                                        a dropped pretence — rare writes, so the flash overlay sees a handful per OLT
 *                                        upgrade campaign; /etc/omci-ng is already the home of the unit's small state
 *                                        (cred_change.state, rules.d) and survives a sysupgrade with kept settings
 *   /var/run/omci-ng/olt_requests.json   the status document (STATUS_SCHEMA §25)
 *   /var/run/omci-ng/olt_fw.instances    the ME 7 instances that report an OLT-pushed version, for omci_ngd's rules
 * WHAT IT READS: /proc/meminfo (MemAvailable), /proc/driver/onu/gpe_omci_dl_data (the driver's download window), the
 * state file, and the kept capture /tmp/olt_fw/olt_image.bin (opened O_RDONLY: the fallback of the End's version reader, which
 * reads the stream first — omcid_fwver.h). ⛔ No exec, no spawn, no ioctl, no U-Boot env, no mtd: poisoned below.
 */
#include "omcid.h"
#include "omcid_oltreq.h"
#include "omcid_swimage.h"
#include "omng_yield.h"         /* TASKS #643 (W857): ask the logger for memory before a capture */
#include "str/str.h"
#include "io/io.h"
#include "mono/mono.h"
#include "proc/proc.h"
#include "slog/slog.h"
#include <string.h>
#include <stdio.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <time.h>
#include <syslog.h>
#include <sys/stat.h>
#include <sys/ioctl.h>

#if defined(__mips__)
#include <sys/vfs.h>          /* statfs: the capture directory must be tmpfs */

#pragma GCC poison system popen execl execlp execle execv execvp execve fork vfork posix_spawn posix_spawnp ioctl
#pragma GCC poison proc_spawn omci_api_issue omci_api_issue_optic omci_api_issue_fd dev_ctl
#pragma GCC poison env_set reboot

#define DL_WINDOW_PROC "/proc/driver/onu/gpe_omci_dl_data"
#define TMPFS_MAGIC_ 0x01021994u

/* ================================================================================ the one write gate */
static int gate(const char *path)
{
	if (omcid_swdl_path_ok(path))
		return 0;
	slog(LOG_DAEMON | LOG_ERR, "[omcid] REFUSED a write to %s (not an OLT-request path)", path ? path : "?");
	return -EPERM;
}

/* replace a small file (the document, the mask, the state): temp + rename in the same directory */
static int replace(const char *path, const char *tmp, const void *data, u32 n, int mode)
{
	int fd, r;
	long w;
	if (gate(path) || gate(tmp))
		return -EPERM;
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, mode);
	if (fd < 0)
		return -errno;
	w = io_write_all(fd, data, n);
	r = close(fd);
	if (w != (long)n || r) {
		(void)unlink(tmp);
		return w < 0 ? (int)w : -EIO;
	}
	r = rename(tmp, path);
	if (r < 0) r = -errno;
	if (r)
		(void)unlink(tmp);
	return r;
}

/* ================================================================================ the document + the log */
static void hk_log(void *user, int prio, const char *line)
{
	(void)user;
	slog(LOG_DAEMON | prio, "%s", line);
}

static void hk_publish(void *user, const char *doc, u32 len)
{
	(void)user;
	(void)mkdir("/var/run/omci-ng", 0755);
	(void)replace(OMCID_OLTREQ_PATH, OMCID_OLTREQ_PATH ".tmp", doc, len, 0644);
}

/* the wall clock counts once it is past 2020-09-13 (OpenWrt starts a unit without NTP at its build time — also past it;
 * the field is information, the monotonic `up_s` is the order) */
static bool hk_wall(void *user, u64 *s)
{
	s64 t = (s64)time(NULL);
	(void)user;
	if (t < 1600000000)
		return false;
	*s = (u64)t;
	return true;
}

static bool hk_mono(void *user, u64 *s)
{
	(void)user;
	if (mono_error() != 0)
		return false;
	*s = mono_ms() / 1000u;
	return mono_error() == 0;
}

/* ================================================================================ the software-image seams */
static long hk_mem_kb(void *user)
{
	char buf[2048];
	const char *p;
	long n = io_read_file("/proc/meminfo", buf, sizeof buf), kb = 0;
	(void)user;
	if (n <= 0)
		return -1;
	p = strstr(buf, "MemAvailable:");
	if (!p)
		return -1;
	p += 13;
	while (*p == ' ')
		p++;
	if (*p < '0' || *p > '9')
		return -1;
	while (*p >= '0' && *p <= '9')
		kb = kb * 10 + (*p++ - '0');
	return kb;
}

/* W857: the logger gives back its history before the capture's admission reading (omcid_swimage.h "THE LOGGER GIVES BACK
 * FIRST"); bounded by OMNG_YIELD_WAIT_MS, at once when no logger runs. The paths are the allowlist's (the request, its
 * temporary, the answer the client removes) — asked of the gate first like every other write here */
static long hk_mem_yield(void *user, u32 kb)
{
	struct omng_yield_ans a;
	int r;
	(void)user;
	if (gate(OMCID_YIELD_REQ) || gate(OMCID_YIELD_TMP) || gate(OMCID_YIELD_ACK))
		return -EPERM;
	r = omng_yield_ask(OMNG_YIELD_DIR, OMNG_YIELD_LOCK, "/proc", "omcid", kb, OMNG_YIELD_WAIT_MS, &a);
	if (r == 0)
		slog(LOG_DAEMON | LOG_INFO, "[omcid] asked the logger for %u kB before an OLT image capture: it gave back %ld kB in %u ms",
		     kb, a.freed_kb, a.waited_ms);
	else if (r != -ESRCH)
		slog(LOG_DAEMON | LOG_NOTICE, "[omcid] asked the logger for %u kB before an OLT image capture: no answer in %u ms (%d)",
		     kb, a.waited_ms, r);
	return r == 0 ? a.freed_kb : r;
}

static long hk_dl_window(void *user, u8 *buf, u32 cap)
{
	int fd;
	long n;
	(void)user;
	fd = open(DL_WINDOW_PROC, O_RDONLY | O_CLOEXEC, 0);
	if (fd < 0)
		return -errno;
	n = io_read_full(fd, buf, cap);           /* a seq file: records of <= 0x200 bytes until EOF */
	(void)close(fd);
	return n;
}

static int g_cap_fd = -1;

static int hk_cap_begin(void *user, u32 size)
{
	struct statfs sf;
	(void)user;
	(void)size;
	if (g_cap_fd >= 0) {
		(void)close(g_cap_fd);
		g_cap_fd = -1;
	}
	(void)mkdir(OMCID_SWDL_CAPTURE_DIR, 0700);
	/* RAM only: the directory must be on tmpfs (on this image /tmp is) — anything else and nothing is captured */
	if (statfs(OMCID_SWDL_CAPTURE_DIR, &sf) != 0 || (u32)sf.f_type != TMPFS_MAGIC_)
		return -EXDEV;
	/* one image at a time: the previous one goes */
	if (!gate(OMCID_SWDL_CAPTURE_FILE))
		(void)unlink(OMCID_SWDL_CAPTURE_FILE);
	if (gate(OMCID_SWDL_CAPTURE_PART))
		return -EPERM;
	g_cap_fd = open(OMCID_SWDL_CAPTURE_PART, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	if (g_cap_fd < 0) g_cap_fd = -errno;
	return g_cap_fd < 0 ? g_cap_fd : 0;
}

static int hk_cap_write(void *user, const u8 *p, u32 n)
{
	(void)user;
	if (g_cap_fd < 0)
		return -EBADF;
	return io_write_all(g_cap_fd, p, n) == (long)n ? 0 : -EIO;
}

static int hk_cap_end(void *user, bool keep, char *path, u32 cap)
{
	int r = 0;
	(void)user;
	if (g_cap_fd >= 0) {
		r = close(g_cap_fd);
		g_cap_fd = -1;
	}
	if (keep && !r && !gate(OMCID_SWDL_CAPTURE_PART) && !gate(OMCID_SWDL_CAPTURE_FILE) &&
	    rename(OMCID_SWDL_CAPTURE_PART, OMCID_SWDL_CAPTURE_FILE) == 0) {
		if (path && cap)
			strlcpy(path, OMCID_SWDL_CAPTURE_FILE, cap);
		return 0;
	}
	if (!gate(OMCID_SWDL_CAPTURE_PART))
		(void)unlink(OMCID_SWDL_CAPTURE_PART);
	if (path && cap)
		path[0] = 0;
	return keep ? -EIO : 0;
}

/* the memory rule's pressure release on a COMPLETE capture (omcid_swimage.h): remove it. 0, or -errno (-ENOENT: it was gone) */
static int hk_cap_drop(void *user)
{
	(void)user;
	if (gate(OMCID_SWDL_CAPTURE_FILE))
		return -EPERM;
	return unlink(OMCID_SWDL_CAPTURE_FILE) ? -errno : 0;
}

/* the End's version reader's FALLBACK (omcid_fwver.c; it reads the stream first, W850) reads the COMPLETE capture: n bytes at
 * off, opened read-only per call (a few dozen calls per End, a tmpfs file); the count, or -errno */
static long hk_cap_read(void *user, u32 off, u8 *buf, u32 n)
{
	int fd;
	long r;
	(void)user;
	fd = open(OMCID_SWDL_CAPTURE_FILE, O_RDONLY | O_CLOEXEC, 0);
	if (fd < 0)
		return -errno;
	r = pread(fd, buf, n, (s64)off);
	if (r < 0) r = -errno;
	(void)close(fd);
	return r;
}

static int hk_pretend_load(void *user, struct omcid_swdl_pretend *p)
{
	char buf[1024];
	long n = io_read_file(OMCID_SWDL_STATE_PATH, buf, sizeof buf);
	(void)user;
	if (n <= 0)
		return -1;
	if (omcid_swdl_pretend_parse(buf, (u32)n, p) != 0) {
		slog(LOG_DAEMON | LOG_WARNING, "[omcid] %s is not a valid pretence record: ignored", OMCID_SWDL_STATE_PATH);
		return -1;
	}
	return 0;
}

static int hk_pretend_save(void *user, const struct omcid_swdl_pretend *p)
{
	char buf[1024];
	strbuf sb;
	(void)user;
	if (!p) {
		if (gate(OMCID_SWDL_STATE_PATH))
			return -EPERM;
		return unlink(OMCID_SWDL_STATE_PATH) == 0 ? 0 : -ENOENT;
	}
	sb_init(&sb, buf, sizeof buf);
	omcid_swdl_pretend_render(p, &sb);
	if (!sb_ok(&sb))
		return -ENOSPC;
	(void)mkdir("/etc/omci-ng", 0755);
	return replace(OMCID_SWDL_STATE_PATH, OMCID_SWDL_STATE_PATH ".tmp", sb.buf, sb.len, 0600);
}

static void hk_olt_mask(void *user, u32 mask)
{
	char t[8];
	(void)user;
	snprintf(t, sizeof t, "%u\n", mask & 3u);
	(void)mkdir("/var/run/omci-ng", 0755);
	(void)replace(OMCID_SWDL_MASK_PATH, OMCID_SWDL_MASK_PATH ".tmp", t, (u32)strlen(t), 0644);
}

/* the daemon's wiring (omcid_main.c): the record's hooks and the swimage group's file seams; the caller adds the ones
 * that need the daemon (proc_mtd, test_mode, reregister) */
void omcid_sys_swdl_hooks(struct omcid_swimage_hooks *h, s32 pid)
{
	static struct omcid_oltreq_hooks oh;
	oh.user = NULL;
	oh.log = hk_log;
	oh.publish = hk_publish;
	oh.wall_s = hk_wall;
	oh.mono_s = hk_mono;
	oh.pid = pid;
	omcid_oltreq_hooks_set(&oh);
	h->dl_window = hk_dl_window;
	h->mem_kb = hk_mem_kb;
	h->mem_yield = hk_mem_yield;
	h->cap_begin = hk_cap_begin;
	h->cap_write = hk_cap_write;
	h->cap_end = hk_cap_end;
	h->cap_drop = hk_cap_drop;
	h->cap_read = hk_cap_read;
	h->pretend_load = hk_pretend_load;
	h->pretend_save = hk_pretend_save;
	h->olt_mask = hk_olt_mask;
}
#endif
