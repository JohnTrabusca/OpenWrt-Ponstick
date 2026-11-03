/* SPDX-License-Identifier: GPL-2.0-only */
/* p2_blob.h — libubox's blob / blobmsg wire encoding, written from the format (libubox blob.h / blob.c / blobmsg.c,
 * build_dir libubox-2026.07.21), on caller storage, no heap. PURE (host-testable).
 *
 * A blob attribute: be32 id_len = [31] EXTENDED (blobmsg) · [30:24] id · [23:0] raw length (header + payload, UNPADDED),
 * payload, zero padding to 4. A container's raw length covers its children PADDED. A blobmsg attribute (EXTENDED) carries
 * be16 namelen, the name, NUL, zero padding to 4, then the value; its id is the blobmsg type.
 */
#ifndef P2_BLOB_H
#define P2_BLOB_H

#include "base/base.h"

/* blob ids (libubox blob.h) and blobmsg types (blobmsg.h) */
enum { BA_UNSPEC, BA_NESTED, BA_BINARY, BA_STRING, BA_INT8, BA_INT16, BA_INT32, BA_INT64 };
enum { BM_UNSPEC, BM_ARRAY, BM_TABLE, BM_STRING, BM_INT64, BM_INT32, BM_INT16, BM_INT8, BM_DOUBLE };

#define BW_DEPTH 16
struct bw {
	u8 *buf;
	u32 cap, len;
	u32 stk[BW_DEPTH], depth;
	bool over;                  /* latched: out of room or too deep; check once at the end */
};
/* starts the top-level attribute (id 0, not extended) at buf[0] */
void bw_init(struct bw *w, void *buf, u32 cap);
/* closes the top-level attribute; returns its raw length (0 if anything overflowed) */
u32 bw_finish(struct bw *w);
/* plain blob attributes (ubus message attributes) */
void bw_u32(struct bw *w, u32 id, u32 v);
void bw_u8(struct bw *w, u32 id, u8 v);
void bw_str(struct bw *w, u32 id, const char *s);
void bw_nest(struct bw *w, u32 id);
void bw_end(struct bw *w);                     /* closes the innermost bw_nest / bm_table / bm_array */
/* blobmsg (named, typed) attributes */
void bm_u32(struct bw *w, const char *name, u32 v);
void bm_u8(struct bw *w, const char *name, u8 v);
void bm_str(struct bw *w, const char *name, const char *s);
void bm_table(struct bw *w, const char *name);
void bm_array(struct bw *w, const char *name);

/* ---- reading (every length is checked against its container; a malformed attribute ends the iteration) ---- */
struct ba {
	const u8 *p;                /* the attribute header */
	u32 id, len;                /* id (blob id or blobmsg type); payload length (raw - 4) */
	bool ext;
};
static inline const u8 *ba_data(const struct ba *a) { return a->p + 4; }
/* iterate the attributes in data[0..len): *off starts at 0; false at the end or on a malformed attribute */
bool ba_next(const u8 *data, u32 len, u32 *off, struct ba *out);
/* a blobmsg attribute's name and value (false if the blobmsg header is malformed) */
bool bm_parse(const struct ba *a, const char **name, const u8 **val, u32 *vlen);
/* find a blobmsg member by name in a table's payload */
bool bm_find(const u8 *data, u32 len, const char *name, struct ba *out, const u8 **val, u32 *vlen);
/* integer of any blobmsg width (INT8/16/32/64; 64 is truncated); false on another type */
bool bm_int(const struct ba *a, const u8 *val, u32 vlen, u32 *out);
/* a NUL-terminated string value (false if not a STRING or not terminated inside the attribute) */
bool bm_string(const struct ba *a, const u8 *val, u32 vlen, const char **out);

#endif
