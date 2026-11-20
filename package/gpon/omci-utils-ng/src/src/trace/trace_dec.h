/* SPDX-License-Identifier: GPL-2.0-only */
/* trace_dec.h — the reader and the decoder of the OMCI recording (TASKS #486 P1, port_scoping/isp_compat/DESIGN_COMPAT_ASSISTANT.md
 * §2.3). PURE tier: no syscall, so the host tests link it as is.
 *
 * TWO FORMATS, ONE OUTPUT (TASKS #632 N2.6, DESIGN_N2 §2.11 "the converter is the reader"):
 *   · format 3 — OUR omcid's own log (src/common/omci_log.h, /var/run/omci-ng/omci.log): whole messages, the time in ms, who
 *     made the message, the before-image of a message a rule changed. What the image writes since N2.6.
 *   · format 2 — lib_hook's ring (omio.h OMIO_TRACE_PATH): 1023 slots of 48 bytes, the stats page's 2-s clock. What every
 *     image before N2.6 wrote; a copy of one (a tester's stall capture, an old report's ring) stays readable, for ever.
 * Every record either format holds renders to the SAME text / JSON / raw / pcap / --assist bytes, except (the declared
 * differences, IMPL_P1_RECORDER.md §3): a format-3 record's t= / clock_s is its own CLOCK_MONOTONIC second (format 2: the stats
 * page's clock, up to 2 s late), an extended message longer than 48 bytes is whole (no "[N bytes, first 48 kept]"), a record a
 * rule changed has one more text line "      [before: <hex>]" (and JSON "before" / "before_secret_mask"), and its JSON
 * record has "mono_ms" and "origin"; the pcap frame's microseconds are its milliseconds.
 *
 * Reader: trc_load checks a mapped recording of either format and takes a consistent snapshot (format 2: the slot seq protocol
 * of omio.h, each slot kept only when its seq reads n + 1 in the copy AND in the live ring after it; format 3: omci_log.h's
 * snapshot), trc_select picks --since / --last, trc_get fills one record. trc_collect is format 2's array reader (tests).
 * Decoder: message type, result, class names (G.988) and, for the classes of DESIGN §3.3 that are listed in
 * trc_attr_table, the attribute values in mask order; a Create request's set-by-create values in attribute order for every
 * class OUR omcid lets the OLT create (trc_sbc_table, W996). Renderers write ONE record into an strbuf (text, JSON, raw, pcap),
 * so the CLI streams any number of records through a small buffer.
 * Notes and the name sources: port_scoping/isp_compat/IMPL_P1_RECORDER.md. */
#ifndef TRACE_DEC_H
#define TRACE_DEC_H

#include "trace_ring2.h"
#include "omci_cred.h"
#include "omci_log.h"
#include "omng_status.h"
#include "str/str.h"

#define TRC_VERSION "omci-utils-ng omci_trace 2.0"   /* (the JSON document's tool string: unchanged by N2.6 — format 3 only adds keys) */

/* one record as read out of either format */
struct trc_rec {
	u32 seq;              /* n + 1 */
	u32 clock_s;          /* format 3: CLOCK_MONOTONIC s at the record; format 2: the stats page's clock_s at the write */
	u32 ms;               /* format 3: the milliseconds (0..999); format 2: 0 */
	u16 len;              /* the message's real length */
	u8 dir, flags;
	u8 fmt;               /* 2 or 3 (0: a record a test built by hand = 2) */
	u8 origin;            /* format 3: omci_log.h OLOG_O_* (who made the message); format 2: 0 */
	u32 n;                /* the bytes of msg the renderers show: format 2 48 (zero past len), format 3 max(len, 48)
	                       * (zero past len: a baseline message renders exactly as format 2 rendered it) */
	u8 msg[OLOG_MSG_MAX];
	u32 bn;               /* format 3, a CHANGED record: the before-image's bytes (the message as omcid made it); else 0 */
	u8 before[OLOG_MSG_MAX];
	/* trc_prepare: the credential marks (omio.h omio_trace_secret_map_n; TASKS #521) */
	u8 secret;            /* 1 = the record carries a credential (in the message or its before-image), or the writer flagged
	                       * OMIO_TRF_SECRET (format 2 before W815) */
	u8 masked;            /* 1 = trc_mask blanked smap's / bsmap's bytes (what leaves the unit) */
	u8 bsecret;           /* 1 = the before-image carries one */
	u8 smap[OLOG_MSG_MAX];    /* 1 per byte of msg to mask (all zero when the message carries none) */
	u8 bsmap[OLOG_MSG_MAX];   /* the same for before */
};

struct trc_info {
	u32 fmt;              /* 2 or 3 */
	u32 head;             /* records written since the recording was created */
	u32 slots;            /* format 2: the ring's slots (1023); format 3: the records the log holds now */
	u32 held;             /* the records it holds now (format 2: min(head, slots)) */
	u32 created_s, enabled;
	u32 bytes;            /* the file's size */
	/* format 3, TASKS #737 (W1157): a KEPT log's header words (omci_log.h OLOG_KIND_* / OLOG_END_*; 0 for omci.log itself) */
	u32 kind, state, opened_s, not_kept;
};

/* the reader's state over one snapshot (trc_load) */
struct trc_src {
	u32 fmt;
	const struct omio_trace *t;    /* format 2: the snapshot of the ring */
	struct olog_view v;            /* format 3: the snapshot of the log */
	u32 *ix;                       /* per valid record: [2i] = n (seq - 1), [2i + 1] = format 3's offset in v.buf */
	u32 count;                     /* valid records */
	u32 w0, w1;                    /* the record numbers the recording held at the snapshot: [w0, w1) */
	u32 lo, hi;                    /* trc_select's records: ix indexes [lo, hi) */
	u32 skipped;                   /* in the selection's range: records being written, overwritten or not readable */
};

/* the work memory trc_load needs for map (size bytes) — 0 when it is not a recording of either format */
u32 trc_work_bytes(const void *map, u64 size);
/* 0 = map (size bytes) is a format-2 ring or a format-3 log this reader knows: s filled (a snapshot in work, which must hold
 * trc_work_bytes), inf too; -1 = too small, -2 = not a recording (magic), -3 = another version, -4 = a layout this reader does
 * not know, -5 = work too small */
int trc_load(const void *map, u64 size, void *work, u32 work_bytes, struct trc_src *s, struct trc_info *inf);
/* --since SEQ (records whose seq > since) and --last N (at most the newest N record numbers) over s */
void trc_select(struct trc_src *s, bool since_set, u32 since, u32 last);
/* record i of the selection (lo <= i < hi) into r, prepared (trc_prepare) */
void trc_get(const struct trc_src *s, u32 i, struct trc_rec *r);

/* format 2 only (the tests): 0 = map (size bytes) is a version-OMIO_TRACE_VERSION ring of this layout (inf filled); -1 = too
 * small, -2 = bad magic, -3 = other version, -4 = a layout this reader does not know (bytes / slot size / slot count) */
int trc_check(const void *map, u64 size, struct trc_info *inf);
/* format 2 only (the tests): copy the records the LIVE ring holds, oldest first, into out[0..cap). since_set: only records
 * whose seq > since. last != 0: at most the newest `last` of them. *skipped (may be NULL) = records in range that were being
 * written, already overwritten by a later lap, or never completed (their slot's seq did not read n + 1 twice). Returns the
 * count. */
u32 trc_collect(const struct omio_trace *t, bool since_set, u32 since, u32 last, struct trc_rec *out, u32 cap, u32 *skipped);
/* secret / smap (and bsecret / bsmap) from the rule and the writer's flag. Fail closed: a record the writer flagged
 * OMIO_TRF_SECRET whose bytes the rule does not mark (a writer with another rule) gets every byte after the 8-byte header
 * marked. masked = 0. r->n 0 is taken as 48 (a record a test built by hand). */
void trc_prepare(struct trc_rec *r);
/* blank every smap / bsmap byte, masked = 1 (the renderers then print no credential: "[masked]" / null) */
void trc_mask(struct trc_rec *r);

/* names; NULL when unknown (the renderers then print the number alone) */
const char *trc_type_name(u32 action);          /* "Set", "Get", "MIB upload next", ... */
const char *trc_result_name(u32 result);        /* "success", "unknown ME", ... */
const char *trc_class_name(u32 cls);            /* "ONU-G", "Extended VLAN tagging operation configuration data", ... */

/* attribute layouts (the classes of DESIGN §3.3 this decoder knows) */
enum { TRC_U = 1, TRC_P, TRC_S, TRC_H, TRC_VF, TRC_XV };   /* number, ME pointer, text, hex, VLAN filter list, 171 row */
struct trc_attr { u8 size, type; const char *name; };
/* the attribute table of cls (index 0 = attribute 1) and its length; NULL when the class is not decoded */
const struct trc_attr *trc_attr_table(u32 cls, u32 *n);
/* W996: the set-by-create layout of cls — what a Create request's content holds, in attribute order (G.988: no mask): the
 * table (index 0 = attribute 1; a non-set-by-create attribute has size 0), its length and the set-by-create mask (bit 15 =
 * attribute 1); NULL (n, mask 0) when OUR omcid does not let the OLT create the class. Generated: trace_sbc.h, gen_sbc.py. */
const struct trc_attr *trc_sbc_table(u32 cls, u32 *n, u32 *mask);

/* one record rendered (appended to sb). text: a header line, one line per decoded attribute and (format 3, a record a rule
 * changed) one "      [before: <hex>]" line; json: one object (no trailing comma); raw: "seq clock dir len flags hex"
 * (48 bytes of hex, a longer format-3 message whole); pcap: the 16-byte record header + a 14-byte Ethernet header (ethertype
 * 0x88B5) + the recorded bytes (trc_pcap_rec returns how many).
 * THE MARKERS (TASKS #521; the contract a consumer that blanks by marker keys on, IMPL_P1_RECORDER.md §3):
 *   text and raw: every line that holds a credential byte ENDS with TRC_SECRET_TAG — an attribute line (its value), a raw
 *     line (its hex), a "[before: …]" line (its hex) — and so does the header line of a record that carries one (it holds
 *     none itself: only text and raw lines of a record whose header ends with the tag can carry any). Masked: the value reads
 *     "[masked]", the hex has zeros at every marked byte; the tag stays.
 *   json: the record object has "secret": true and "secret_mask" (a hex string as long as "hex": "ff" at every byte of
 *     "hex" to mask, else "00"; null when not secret) — and for a before-image "before_secret_mask" the same way over
 *     "before"; each attribute object whose bytes are marked has "secret": true, and only those carry a credential in "raw" /
 *     "value" (both null when masked); "masked": true when trc_mask ran.
 *   pcap: no room for a marker — the CLI masks it with --mask. */
#define TRC_SECRET_TAG " [secret]"
void trc_text(strbuf *sb, const struct trc_rec *r);
void trc_json(strbuf *sb, const struct trc_rec *r);
void trc_raw(strbuf *sb, const struct trc_rec *r);
/* TASKS #737 (omci_trace --hex): "      [hex: <the message's len bytes>]" (+ TRC_SECRET_TAG when it carries a credential: the
 * marker contract above — masked, its marked bytes read 00) */
void trc_hex(strbuf *sb, const struct trc_rec *r);
/* --assist (W714 P1, r626): diagnose.uc trace_norm's rule in C (the rule: trace_dec.c "--assist"). trc_assist_keep: the record
 * is one of trace_norm's `records`; trc_assist_rec appends it as trace_norm's object ({seq,t,dir,type,cls,inst,result,attrs})
 * when kept, trc_assist_ident its `identity` object ({seq,t,cls,inst,raw}) when it is an identity read; each returns whether
 * it wrote (comma: put a ',' first). Not re-entrant (trc_assist_ident's walk state is static: one CLI, one thread). */
bool trc_assist_keep(const struct trc_rec *r);
bool trc_assist_rec(strbuf *sb, const struct trc_rec *r, bool comma);
bool trc_assist_ident(strbuf *sb, const struct trc_rec *r, bool comma);
#define TRC_PCAP_HDR 24u
#define TRC_PCAP_REC_MAX (16u + 14u + OLOG_MSG_MAX)   /* a frame's bytes at most (format 2: always 16 + 14 + 48) */
#define TRC_ETHERTYPE 0x88B5u
void trc_pcap_header(u8 out[TRC_PCAP_HDR]);
/* one frame into out (TRC_PCAP_REC_MAX bytes); returns its bytes */
u32 trc_pcap_rec(u8 *out, const struct trc_rec *r);

#endif
