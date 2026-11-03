/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_status.h — the common status envelope of omci-utils-ng (task #452 step 1, W481, 2026-09-25).
 *
 * Every producer (monitor, the EEPROM monitor — sfp_i2c, a module of omci_ngd since W933 —, omci_ngd) publishes ONE JSON
 * document under OMNG_STATUS_DIR:
 *
 *   {"schema":"omci-ng/1","tool":"<tool>","version":"<version>","pid":<int>,
 *    "<tool>":{ ...the producer's section... },
 *    "uptime_s":<int>,"updated_s":<int>}
 *
 * uptime_s = the producer's own uptime and updated_s = CLOCK_MONOTONIC seconds (the system's /proc/uptime clock on
 * these units), both taken when the file is WRITTEN. They are the last two keys so a producer can compare everything
 * before them with the previous document and skip the write when nothing else changed (the "bytes identical" rule).
 * Contract: port_scoping/omci_utils/STATUS_SCHEMA.md. ⛔ No raw OMCI bytes and no goi value, ever. A credential (a PLOAM
 * password, a key fragment, a credential-named /proc/cmdline value) appears ONLY under a field the schema classes
 * `secret`, inside an object marked "secret": true (TASKS #521: LuCI shows everything; every stripper removes it in every
 * mode and every exporter masks it); never in any other field.
 *
 * PURE tier (JSON text) + a MIPS-only writer (temp file in the same directory + rename; the directory is created on
 * demand, so a producer never depends on omci_ngd having run).
 */
#ifndef OMNG_STATUS_H
#define OMNG_STATUS_H

#include "base/base.h"
#include "str/str.h"

#define OMNG_SCHEMA     "omci-ng/1"
#define OMNG_STATUS_DIR "/var/run/omci-ng"

/* A JSON string of the n bytes at s (stops early at a NUL): '"' and '\\' escaped, bytes < 0x20 and >= 0x7f as
 * \u00XX (a byte is one code point, never UTF-8 decoded, so the output is always valid JSON). */
void omng_json_strn(strbuf *sb, const char *s, u32 n);
void omng_json_str(strbuf *sb, const char *s);
static inline void omng_json_bool(strbuf *sb, bool v) { sb_puts(sb, v ? "true" : "false"); }
/* `"key":` */
void omng_json_key(strbuf *sb, const char *key);

/* The envelope head: {"schema":…,"tool":…,"version":…,"pid":N — the caller appends ,"<tool>":{…} */
void omng_env_open(strbuf *sb, const char *tool, const char *version, s32 pid);
/* The envelope tail: ,"uptime_s":N,"updated_s":N}\n */
void omng_env_close(strbuf *sb, u32 uptime_s, u32 updated_s);

/* W1038 (R4 #4): a document holding a field STATUS_SCHEMA classes `secret` (a credential: the PLOAM password, an Encryption_Key
 * fragment, the GPON serial, a /proc/cmdline token) is ROOT-ONLY — mode 0600 — while every other document stays 0644. The image
 * has unprivileged users (dnsmasq, ntp, logd, ubus): a compromise of one must not read the ISP's credentials. Every reader of
 * the documents runs as root (rpcd and the LuCI pages through it, the logger, the agent's HTTP door through rpcd, omci_assist,
 * the CLI), and inside the unit nothing is masked (D12/D38): only who may read the file changes. The schema's §1 table says
 * which documents are secret-mode. */
#define OMNG_STATUS_MODE 0644u
#define OMNG_STATUS_MODE_SECRET 0600u

#if defined(__mips__)
/* Replace `path` with buf[0..len): write path.tmp (O_TRUNC, OMNG_STATUS_MODE — fchmod()ed, so a temp left by an older
 * writer cannot keep a wider mode), rename over path. No fsync (tmpfs; the file dies with the boot). If the directory is
 * missing it is created (mkdir -p of the path's parent) and the write retried once. Returns 0 or -errno; a failed write
 * leaves the old file and removes the temp. omng_status_write_mode: the same with the file's mode (OMNG_STATUS_MODE_SECRET). */
int omng_status_write(const char *path, const char *buf, u32 len);
int omng_status_write_mode(const char *path, const char *buf, u32 len, u32 mode);

/* One producer's published document: the bytes BEFORE the envelope tail are remembered, and omng_publish writes
 * only when they differ (or force). last must hold the largest body the producer renders. */
struct omng_pub {
	const char *path;
	u64 t0_ms;            /* producer start, mono_ms() */
	u32 uptime_div_ms;    /* uptime_s = (now - t0_ms) / this; 0 = 1000. Only monitor_sim (a fast test clock) sets it */
	char *last;
	u32 cap, len;
	bool valid;           /* last[] holds the body of the document on disk */
	u32 writes, skipped, failures;
	/* TASKS #657 C1/C3 (W895): the envelope tail of the newest document closed for a write (written, or its write failed),
	 * byte for byte — the caller's body + these bytes = the text the file holds (a method can hand it out with no read) */
	char tail[48];
	u32 tail_len;
	u32 mode;             /* the file's mode: 0 = OMNG_STATUS_MODE; OMNG_STATUS_MODE_SECRET for a document with a secret field */
};
/* doc holds the body (omng_env_open + sections, NO tail) and must have room for the tail (40 bytes). Returns 1
 * written, 0 identical (not written), < 0 -errno (the doc overflowed, or the write failed). On return doc holds
 * the body only again. Reads the clock only when it writes. Once the tail is closed (1, or a failed write) p->tail holds it. */
int omng_publish(struct omng_pub *p, strbuf *doc, bool force);
#endif

#endif
