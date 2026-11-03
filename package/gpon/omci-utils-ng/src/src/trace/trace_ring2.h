/* SPDX-License-Identifier: GPL-2.0-only */
/* trace_ring2.h — the version-2 OMCI recording ring's FORMAT (TASKS #632 step 3, W830: moved VERBATIM out of lib_hook's
 * src/omci_io/omio.h). Since TASKS #632 N2.6 nothing on the unit WRITES this ring (OUR omcid's recording is its own log,
 * src/common/omci_log.h): the READER keeps format 2 for ever (omci_trace --file renders a copied ring, an older report's), and
 * its tests make rings with the test-only writer src/trace/test/ring2_writer.c (lib_hook's writer, moved there verbatim).
 */
#ifndef TRACE_RING2_H
#define TRACE_RING2_H

#include "omci_wire.h"
#include "base/base.h"

/* ---- the OMCI recording (TASKS #486 P1, port_scoping/isp_compat/DESIGN_COMPAT_ASSISTANT.md §2) ----
 * OMIO_TRACE_PATH (struct omio_trace, 64 KiB, native big-endian) is created by `omci_ngd --prepare` (temp + rename) and
 * mapped READ-WRITE shared by the library with the stats page's retry machinery (omio_entry.c try_map). Every OMCI
 * message both ways is written into one 64-byte slot: downstream = each event-fifo element with id 4 (after the kernel
 * filled the buffer), upstream = each send the driver accepted (rc >= 0), as it was sent (after the answer rules; flag
 * OMIO_TRF_CHANGED when the library rewrote it). Only the first OMIO_TRACE_MSG bytes are kept, AS THEY WERE, credentials
 * included, and the writer marks nothing (DECISIONS D38, user 2026-10-18: inside the unit nothing is hidden from its owner;
 * the ONE place that strips is the logger's export — so the credential rule below runs only where a recording is EXPORTED,
 * `omci_trace --mask`; until W815 the writer also flagged OMIO_TRF_SECRET on every message the rule marks, a second
 * evaluation on the hot path nothing on the unit needed). ⛔ The file therefore holds credentials: never copy it off the
 * unit raw — export it through `omci_trace --mask`.
 * Writer (omio_trace_put): n = atomic fetch-and-increment of head; slot rec[n % OMIO_TRACE_SLOTS]; seq = 0, fence, the
 * body, fence, seq = n + 1 (release). No lock, no syscall, no allocation, O(1). enabled == 0: nothing is written (head
 * does not move). A reader keeps record n only if seq reads n + 1 before AND after it copies the slot (a slot being
 * written, overwritten by a later lap or abandoned by a dead writer fails the test). Residuals: two writers in the SAME
 * slot at once (record n still being written after 1023 later records were claimed) can leave a slot whose seq names
 * one record and whose bytes mix two; head wraps at 2^32 records, where n % 1023 jumps (4 slots are reused early once).
 * ⚠ The omio.h rule holds: never truncate or rewrite the file in place (`rm` is safe). */
#define OMIO_TRACE_PATH    "/var/run/omci-ng/trace"
#define OMIO_MAGIC_TRACE   0x4F4D5452u   /* 'OMTR' */
#define OMIO_TRACE_VERSION 2u   /* 2 (TASKS #521, 2026-10-01): credentials KEPT; 1 blanked them. A version-1 reader or writer
                                 * refuses a version-2 ring and the reverse (an old lib_hook.so records nothing). The layout
                                 * did not change with W815 (D38): the writer stopped setting OMIO_TRF_SECRET, which no reader
                                 * needs — omci_trace applies the rule itself (trc_prepare) */
#define OMIO_TRACE_BYTES   65536u
#define OMIO_TRACE_SLOT    64u
#define OMIO_TRACE_SLOTS   ((OMIO_TRACE_BYTES - 64u) / OMIO_TRACE_SLOT)   /* 1023 */
struct omio_trace_hdr {
	u32 magic;        /* OMIO_MAGIC_TRACE */
	u32 version;      /* OMIO_TRACE_VERSION */
	u32 bytes;        /* file size, OMIO_TRACE_BYTES */
	u32 slot_bytes;   /* OMIO_TRACE_SLOT */
	u32 slots;        /* OMIO_TRACE_SLOTS */
	u32 head;         /* records ever claimed (atomic fetch-add by the library); record n lives in rec[n % slots] */
	u32 created_s;    /* CLOCK_MONOTONIC s when omci_ngd created the file */
	u32 enabled;      /* 1 = record (gpon.onu.omci_record, default 1); 0 = the library writes nothing; omci_ngd writes it */
	u32 reserved[8];
};
struct omio_trace_rec {
	u32 seq;          /* n + 1 of the record held; 0 = being written or never written */
	u32 clock_s;      /* the stats page's clock_s at write (0 without a stats page) */
	u16 len;          /* the message's real length in bytes (saturated at 65535) */
	u8 dir;           /* OMIO_DIR_DOWN (OLT -> ONU) or OMIO_DIR_UP (ONU -> OLT) */
	u8 flags;         /* OMIO_TRF_* */
	u8 msg[OMIO_TRACE_MSG];   /* the first 48 bytes as sent / received (credentials included: flags); zero past len */
	u8 pad[4];
};
struct omio_trace {
	struct omio_trace_hdr hdr;
	struct omio_trace_rec rec[OMIO_TRACE_SLOTS];
};
_Static_assert(sizeof(struct omio_trace_hdr) == 64, "omio_trace_hdr size");
_Static_assert(sizeof(struct omio_trace_rec) == OMIO_TRACE_SLOT, "omio_trace_rec size");
_Static_assert(offsetof(struct omio_trace_rec, msg) == 12, "omio_trace_rec.msg");
_Static_assert(offsetof(struct omio_trace_hdr, head) == 20 && offsetof(struct omio_trace_hdr, enabled) == 28,
		 "omio_trace_hdr.head/enabled");
_Static_assert(sizeof(struct omio_trace) == OMIO_TRACE_BYTES, "omio_trace size");

#endif
