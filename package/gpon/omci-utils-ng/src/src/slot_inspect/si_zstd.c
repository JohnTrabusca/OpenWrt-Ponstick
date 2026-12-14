/* SPDX-License-Identifier: GPL-2.0-only */
/* si_zstd.c — vendored Zstd single-file decoder (src/slot_inspect/zstd-embedded/zstddeclib.c, BSD-3-Clause / GPL-2.0),
 * compiled as ONE translation unit of slot_inspect so upstream stays byte-identical and strict warnings are relaxed
 * for it only. Workspace is allocated once from si->mem.xz via si_xz_alloc (ZSTD_initStaticDStream): zero heap. */
#include "si.h"

#define ZSTD_STATIC_LINKING_ONLY
#define ZSTD_DISABLE_ASM 1

#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmissing-prototypes"
#pragma GCC diagnostic ignored "-Wstrict-prototypes"
#pragma GCC diagnostic ignored "-Wshadow"
#pragma GCC diagnostic ignored "-Wsign-compare"
#pragma GCC diagnostic ignored "-Wimplicit-fallthrough"
#pragma GCC diagnostic ignored "-Wunused-parameter"
#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wmaybe-uninitialized"
#include "zstd-embedded/zstddeclib.c"
#pragma GCC diagnostic pop

void *si_xz_alloc(size_t n);

void *si_zstd_alloc(u32 window_size)
{
	size_t ws = ZSTD_estimateDStreamSize(window_size ? window_size : (1u << 20));
	void *buf = si_xz_alloc(ws);
	if (!buf)
		return NULL;
	return ZSTD_initStaticDStream(buf, ws);
}

int si_zstd_reset(void *ctx)
{
	if (!ctx)
		return -1;
	size_t r = ZSTD_DCtx_reset((ZSTD_DCtx *)ctx, ZSTD_reset_session_only);
	return ZSTD_isError(r) ? -1 : 0;
}

int si_zstd_run(void *ctx, const u8 *in, size_t in_size, size_t *in_pos,
		u8 *out, size_t out_size, size_t *out_pos)
{
	ZSTD_inBuffer ib = { in, in_size, *in_pos };
	ZSTD_outBuffer ob = { out, out_size, *out_pos };
	size_t r = ZSTD_decompressStream((ZSTD_DStream *)ctx, &ob, &ib);
	*in_pos = ib.pos;
	*out_pos = ob.pos;
	if (ZSTD_isError(r))
		return -1;
	return r == 0 ? 1 : 0;
}
