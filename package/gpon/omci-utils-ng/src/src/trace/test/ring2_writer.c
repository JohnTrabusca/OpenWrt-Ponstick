/* SPDX-License-Identifier: GPL-2.0-only */
/* ring2_writer.c — TEST ONLY: the version-2 ring's WRITER (lib_hook's, moved VERBATIM out of src/omci_io/omio.c by TASKS #632
 * step 3, W830). Nothing on the unit writes a version-2 ring since N2.6; its READER (omci_trace) keeps the format for ever, and
 * its tests (trace_test, trace_mkring) make rings with exactly the writer an older image ran. */
#include "ring2_writer.h"
#include "base/base.h"

static u32 rd32(const u8 *p)
{
	return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | (u32)p[3];
}

/* The same loop returning the old value (the error ring's index). Only on a non-zero result: not the hot path. */
static inline __attribute__((always_inline)) u32 fetch_inc(u32 *p)
{
#if defined(__mips__)
	u32 old, t;
	__asm__ __volatile__(".set push\n\t.set noreorder\n"
			     "1:\tll\t%0, %2\n\t"
			     "addiu\t%1, %0, 1\n\t"
			     "sc\t%1, %2\n\t"
			     "beqz\t%1, 1b\n\t"
			     "nop\n\t"
			     ".set pop"
			     : "=&r"(old), "=&r"(t), "+m"(*p));
	return old;
#else
	return __atomic_fetch_add(p, 1u, __ATOMIC_RELAXED);
#endif
}

/* ---- the slot write. dst is 4-aligned (slot offset 12; the stack buffer). The source has any alignment: a 4-aligned
 * source of >= 40 bytes (every baseline message both ways) takes unrolled word copies; anything else a word loop through
 * a packed type (lwl/lwr on MIPS). Bytes past n are zero. No library call. */
struct tr_u32 { u32 v; } __attribute__((packed, may_alias));
typedef u32 tr_word __attribute__((may_alias));

/* 1..3 bytes (k = how many) as the first bytes of a word, the rest zero */
static inline __attribute__((always_inline)) u32 tr_part(const u8 *s, u32 k)
{
	u32 t = 0, i;
	for (i = 0; i < k; i++) t |= (u32)s[i] << (8u * (3u - i));   /* big-endian byte order in the word */
#if !defined(__BYTE_ORDER__) || __BYTE_ORDER__ != __ORDER_BIG_ENDIAN__
	t = __builtin_bswap32(t);
#endif
	return t;
}

static inline __attribute__((always_inline)) void tr_copy(u8 *dst, const u8 *s, u32 n)
{
	tr_word *d = (tr_word *)(void *)dst;
	u32 k, w;
	if (n >= 40u && !((uintptr_t)s & 3u)) {
		const tr_word *q = (const tr_word *)(const void *)s;
		d[0] = q[0]; d[1] = q[1]; d[2] = q[2]; d[3] = q[3]; d[4] = q[4];
		d[5] = q[5]; d[6] = q[6]; d[7] = q[7]; d[8] = q[8]; d[9] = q[9];
		if (n >= OMIO_TRACE_MSG) {                      /* downstream: 48 (40 + the 8-byte trailer) */
			d[10] = q[10];
			d[11] = q[11];
		} else if (n >= 44u) {                          /* upstream: 44 (40 + the 4-byte length trailer) */
			d[10] = q[10];
			d[11] = tr_part(s + 44, n - 44u);
		} else {
			d[10] = tr_part(s + 40, n - 40u);
			d[11] = 0;
		}
		return;
	}
	w = n >> 2;
	for (k = 0; k < w; k++) d[k] = ((const struct tr_u32 *)(const void *)(s + 4u * k))->v;
	if (k < OMIO_TRACE_MSG / 4u) {
		d[k] = tr_part(s + 4u * k, n & 3u);
		for (k++; k < OMIO_TRACE_MSG / 4u; k++) d[k] = 0;
	}
}

/* claim a slot and write one record (src = the bytes to store, n = min(len, 48)); the seq protocol of omio.h */
static inline __attribute__((always_inline)) void tr_store(struct omio_trace *t, u32 dir, const u8 *src, u32 n, u32 len,
							   u32 flags, const struct omio_stats *st)
{
	u32 k = fetch_inc(&t->hdr.head);
	struct omio_trace_rec *r = &t->rec[k % OMIO_TRACE_SLOTS];
	__atomic_store_n(&r->seq, 0u, __ATOMIC_RELAXED);
	__atomic_thread_fence(__ATOMIC_RELEASE);
	tr_copy(r->msg, src, n);
	r->clock_s = st ? __atomic_load_n(&st->clock_s, __ATOMIC_RELAXED) : 0u;
	r->len = (u16)(len > 0xffffu ? 0xffffu : len);
	r->dir = (u8)(dir & 1u);
	r->flags = (u8)flags;
	__atomic_store_n(&r->seq, k + 1u, __ATOMIC_RELEASE);
}

static inline __attribute__((always_inline)) void tr_put(struct omio_trace *t, u32 dir, const u8 *m, u32 len, u32 flags,
							 const struct omio_stats *st)
{
	u32 n;
	if (!__atomic_load_n(&t->hdr.enabled, __ATOMIC_RELAXED)) return;
	n = len < OMIO_TRACE_MSG ? len : OMIO_TRACE_MSG;
	if (len > OMIO_TRACE_MSG) flags |= OMIO_TRF_TRUNC;
	if (n >= 4u && m[3] == OMIO_DEV_EXT) flags |= OMIO_TRF_EXT;
	tr_store(t, dir, m, n, len, flags, st);
}

void omio_trace_put(struct omio_trace *t, u32 dir, const u8 *m, u32 len, u32 flags, const struct omio_stats *st)
{
	if (t) tr_put(t, dir, m, len, flags, st);
}

void omio_trace_send(struct omio_trace *t, const u8 *p_data, u32 exchange_len, u32 flags, const struct omio_stats *st)
{
	u32 mlen, avail;
	if (!t || !p_data || exchange_len < 4u) return;
	mlen = rd32(p_data);
	avail = exchange_len - 4u;
	if (mlen < avail) avail = mlen;
	tr_put(t, OMIO_DIR_UP, p_data + 4, avail, flags, st);
}
