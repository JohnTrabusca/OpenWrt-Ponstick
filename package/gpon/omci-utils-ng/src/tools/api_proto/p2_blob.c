/* SPDX-License-Identifier: GPL-2.0-only */
/* p2_blob.c — see p2_blob.h */
#include "p2_blob.h"
#include "base/base.h"
#include "str/str.h"
#include <string.h>
#include <errno.h>

#define PAD4(x) (((x) + 3u) & ~3u)
#define EXT 0x80000000u

static void be32w(u8 *p, u32 v) { p[0] = (u8)(v >> 24); p[1] = (u8)(v >> 16); p[2] = (u8)(v >> 8); p[3] = (u8)v; }
static u32 be32r(const u8 *p) { return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3]; }

static bool room(struct bw *w, u32 n)
{
	if (w->over || n > w->cap - w->len) { w->over = true; return false; }
	return true;
}

/* header (+ the blobmsg name header) at w->len; returns the attribute's start offset */
static u32 head(struct bw *w, bool ext, u32 id, const char *name)
{
	u32 st = w->len, nl = ext ? (u32)strlen(name ? name : "") : 0;
	u32 h = ext ? PAD4(2 + nl + 1) : 0;
	if (!room(w, 4 + h)) return st;
	be32w(w->buf + st, (ext ? EXT : 0) | (id & 0x7f) << 24 | 4u);
	if (ext) {
		u8 *p = w->buf + st + 4;
		memset(p, 0, h);
		p[0] = (u8)(nl >> 8); p[1] = (u8)nl;
		if (nl) memcpy(p + 2, name, nl);
	}
	w->len += 4 + h;
	return st;
}

static void setlen(struct bw *w, u32 st, u32 raw)
{
	if (raw > 0xffffffu) { w->over = true; return; }
	be32w(w->buf + st, (be32r(w->buf + st) & 0xff000000u) | raw);
}

static void leaf(struct bw *w, bool ext, u32 id, const char *name, const void *v, u32 n)
{
	u32 st = head(w, ext, id, name);
	if (w->over || !room(w, PAD4(n))) return;
	memcpy(w->buf + w->len, v, n);
	memset(w->buf + w->len + n, 0, PAD4(n) - n);
	setlen(w, st, w->len + n - st);          /* raw length is UNPADDED */
	w->len += PAD4(n);
}

static void open_(struct bw *w, bool ext, u32 id, const char *name)
{
	if (w->depth >= BW_DEPTH) { w->over = true; return; }
	w->stk[w->depth++] = head(w, ext, id, name);
}

void bw_init(struct bw *w, void *buf, u32 cap)
{
	w->buf = buf; w->cap = cap; w->len = 0; w->depth = 0; w->over = false;
	open_(w, false, 0, NULL);
}
void bw_end(struct bw *w)
{
	if (w->over || w->depth <= 1) { w->over = true; return; }
	u32 st = w->stk[--w->depth];
	setlen(w, st, w->len - st);              /* children are padded, so this is a multiple of 4 */
}
u32 bw_finish(struct bw *w)
{
	if (w->over || w->depth != 1) return 0;
	setlen(w, 0, w->len);
	return w->over ? 0 : w->len;
}

void bw_u32(struct bw *w, u32 id, u32 v) { u8 b[4]; be32w(b, v); leaf(w, false, id, NULL, b, 4); }
void bw_u8(struct bw *w, u32 id, u8 v) { leaf(w, false, id, NULL, &v, 1); }
void bw_str(struct bw *w, u32 id, const char *s) { leaf(w, false, id, NULL, s, (u32)strlen(s) + 1); }
void bw_nest(struct bw *w, u32 id) { open_(w, false, id, NULL); }
void bm_u32(struct bw *w, const char *name, u32 v) { u8 b[4]; be32w(b, v); leaf(w, true, BM_INT32, name, b, 4); }
void bm_u8(struct bw *w, const char *name, u8 v) { leaf(w, true, BM_INT8, name, &v, 1); }
void bm_str(struct bw *w, const char *name, const char *s) { leaf(w, true, BM_STRING, name, s, (u32)strlen(s) + 1); }
void bm_table(struct bw *w, const char *name) { open_(w, true, BM_TABLE, name); }
void bm_array(struct bw *w, const char *name) { open_(w, true, BM_ARRAY, name); }

bool ba_next(const u8 *data, u32 len, u32 *off, struct ba *out)
{
	if (*off >= len || len - *off < 4) return false;
	u32 v = be32r(data + *off), raw = v & 0xffffffu;
	if (raw < 4 || raw > len - *off) return false;
	out->p = data + *off;
	out->id = (v >> 24) & 0x7f;
	out->ext = (v & EXT) != 0;
	out->len = raw - 4;
	*off += PAD4(raw) < len - *off ? PAD4(raw) : len - *off;
	return true;
}

bool bm_parse(const struct ba *a, const char **name, const u8 **val, u32 *vlen)
{
	const u8 *d = ba_data(a);
	if (!a->ext || a->len < 3) return false;
	u32 nl = (u32)d[0] << 8 | d[1], h = PAD4(2 + nl + 1);
	if (h > a->len || d[2 + nl] != 0) return false;
	*name = (const char *)d + 2;
	*val = d + h;
	*vlen = a->len - h;
	return true;
}

bool bm_find(const u8 *data, u32 len, const char *name, struct ba *out, const u8 **val, u32 *vlen)
{
	u32 off = 0;
	const char *n;
	while (ba_next(data, len, &off, out))
		if (bm_parse(out, &n, val, vlen) && str_eq(n, name)) return true;
	return false;
}

bool bm_int(const struct ba *a, const u8 *v, u32 n, u32 *out)
{
	switch (a->id) {
	case BM_INT8:  if (n < 1) return false; *out = v[0]; return true;
	case BM_INT16: if (n < 2) return false; *out = (u32)v[0] << 8 | v[1]; return true;
	case BM_INT32: if (n < 4) return false; *out = be32r(v); return true;
	case BM_INT64: if (n < 8) return false; *out = be32r(v + 4); return true;
	default: return false;
	}
}

bool bm_string(const struct ba *a, const u8 *v, u32 n, const char **out)
{
	if (a->id != BM_STRING || !n || v[n - 1] != 0) return false;
	*out = (const char *)v;
	return true;
}
