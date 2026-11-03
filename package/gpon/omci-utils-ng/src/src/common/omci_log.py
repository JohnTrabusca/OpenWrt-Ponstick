#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""omci_log.py — TEST ONLY: the OMCI recording read from Python, both formats (TASKS #632 N2.6).

    import omci_log
    hdr, recs = omci_log.read_recording(path)        # path = a format-3 log (omci.log) or a format-2 ring (trace); or None

Format 3 is OUR omcid's own log (src/common/omci_log.h — the layout and the protocol; this file follows the header's walk:
[tpos, wpos), pads, the implicit skip at the ring's end, every header checked, the seqs consecutive). Format 2 is lib_hook's
ring (struct omio_trace: src/trace/trace_ring2.h since TASKS #632 step 3 — lib_hook's omio.h until then). Both come back in ONE shape — the version-2 VIEW every Python harness already
reads (hub.py read_ring's): each record {seq, want_seq, clock_s, len, dir, flags, msg} where msg is the first 48 bytes, zero
past len, and a format-3 message longer than 48 bytes also carries OMIO_TRF_TRUNC (0x01) as format 2 would have; a format-3
record adds {fmt: 3, full, before, ms, origin}; `off` is the file offset of the record's message bytes (both formats; a
format-3 before-image follows at off + len). hdr = {magic, version, head, enabled, created_s, slots, fmt[, ...]}.
The file is read once (a byte copy): read it when the writer is quiet (the harnesses read after a run), or accept that a
record the writer was releasing may fail the walk (it then stops there, as omci_trace's does).
`python3 omci_log.py PATH` prints the records (a debugging aid)."""
import os, struct, sys

MAGIC_V2, MAGIC_V3 = 0x4F4D5452, 0x4F4D4C47
TRUNC = 0x01
REC_HDR = 20
ORIGINS = [None, "onu", "template", "olt", "pipe", "api", "simulate", "policy"]


def read_v3(b):
    """(hdr, recs) of a format-3 log's bytes, or None when they are not one"""
    if len(b) < 64:
        return None
    (magic, version, nbytes, data_off, D, head, wpos, tpos, tseq, created_s, enabled, starts) = struct.unpack(">12I", b[:48])
    if magic != MAGIC_V3 or version != 3 or data_off != 64 or nbytes > len(b) or D & 3 or D > nbytes - 64 or D < 4 * 4100:
        return None
    if (wpos - tpos) & 0xffffffff > D:
        return None
    data = b[64:64 + D]
    recs, p, prev = [], tpos, 0
    while (wpos - p) & 0xffffffff:
        o = p % D
        rest = (wpos - p) & 0xffffffff
        if D - o < REC_HDR:
            p = (p + D - o) & 0xffffffff
            continue
        if rest < REC_HDR:
            break
        seq, sec, ms, size, ln, blen, d, fl, org, _ = struct.unpack(">IIHHHHBBBB", data[o:o + REC_HDR])
        if size < REC_HDR or size & 3 or size > rest or size > D - o:
            break
        if seq == 0:
            p = (p + size) & 0xffffffff
            continue
        if ((REC_HDR + ln + blen + 3) & ~3) != size or ln > 2040 or blen > 2040 or (prev and seq != prev + 1):
            break
        full = data[o + REC_HDR:o + REC_HDR + ln]
        before = data[o + REC_HDR + ln:o + REC_HDR + ln + blen] if blen else None
        msg = (full + bytes(48))[:48]
        recs.append({"seq": seq, "want_seq": seq, "clock_s": sec, "ms": ms, "len": ln, "dir": d,
                     "flags": fl | (TRUNC if ln > 48 else 0), "msg": msg, "full": full, "before": before,
                     "origin": ORIGINS[org] if org < len(ORIGINS) else None, "fmt": 3,
                     "off": 64 + o + REC_HDR})
        prev = seq
        p = (p + size) & 0xffffffff
    hdr = {"magic": magic, "version": version, "bytes": nbytes, "head": head, "enabled": enabled, "created_s": created_s,
           "slots": (head - (tseq - 1)) & 0xffffffff, "tseq": tseq, "starts": starts, "fmt": 3}
    return hdr, recs


def read_v2(b):
    """(hdr, recs) of a format-2 ring's bytes (every slot of [head - 1023, head), as hub.py always read it), or None"""
    if len(b) != 65536:
        return None
    h = struct.unpack(">8I", b[:32])
    hdr = dict(zip(("magic", "version", "bytes", "slot_bytes", "slots", "head", "created_s", "enabled"), h))
    if hdr["magic"] != MAGIC_V2:
        return None
    hdr["fmt"] = 2
    recs = []
    for n in range(max(0, hdr["head"] - 1023), hdr["head"]):
        o = 64 + (n % 1023) * 64
        seq, clock, ln, d, fl = struct.unpack(">IIHBB", b[o:o + 12])
        recs.append({"seq": seq, "want_seq": n + 1, "clock_s": clock, "len": ln, "dir": d, "flags": fl, "msg": b[o + 12:o + 60],
                     "fmt": 2, "off": o + 12})
    return hdr, recs


def read_recording(path):
    """(hdr, recs) of either format at path, or None (no file, not a recording)"""
    if not path or not os.path.isfile(path):
        return None
    b = open(path, "rb").read()
    if len(b) >= 4 and struct.unpack(">I", b[:4])[0] == MAGIC_V3:
        return read_v3(b)
    return read_v2(b)


def recording_of(tree_dir):
    """the recording a tree's omcid left: <tree>/var/run/omci-ng/omci.log (OUR omcid since N2.6), else the version-2 ring
    <tree>/var/run/omci-ng/trace (lib_hook.so, an omcid before N2.6); the path, or None"""
    for n in ("omci.log", "trace"):
        p = os.path.join(tree_dir, "var/run/omci-ng", n)
        if os.path.isfile(p):
            return p
    return None


if __name__ == "__main__":
    r = read_recording(sys.argv[1])
    if r is None:
        print("not a recording")
        sys.exit(2)
    hdr, recs = r
    print(hdr)
    for x in recs:
        print(x["seq"], x["clock_s"], x["dir"], x["len"], "0x%02x" % x["flags"], x.get("full", x["msg"]).hex(),
              ("before=" + x["before"].hex()) if x.get("before") else "")
