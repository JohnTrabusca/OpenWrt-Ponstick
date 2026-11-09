/* SPDX-License-Identifier: GPL-2.0-only */
/* ring2_writer.h — TEST ONLY: the version-2 ring's writer (see ring2_writer.c). st = the counters whose clock_s a record takes
 * (NULL: 0) — lib_hook's stats page's clock until TASKS #632 W832; only clock_s is read (src/common/omci_counters.h). */
#ifndef RING2_WRITER_H
#define RING2_WRITER_H

#include "trace_ring2.h"
#include "omci_counters.h"
#include "base/base.h"

/* Record one message (m, len = its real length) into t (NULL = no ring: nothing happens). flags: DROPPED / INTERNAL from the
 * caller; TRUNC / EXT are computed here. */
void omio_trace_put(struct omio_trace *t, u32 dir, const u8 *m, u32 len, u32 flags, const struct omio_stats *st);
/* One upstream exchange {u32 length; u8 message[]} as passed to the send ioctl. */
void omio_trace_send(struct omio_trace *t, const u8 *p_data, u32 exchange_len, u32 flags, const struct omio_stats *st);

#endif
