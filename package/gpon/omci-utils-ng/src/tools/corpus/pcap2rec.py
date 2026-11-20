#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""pcap2rec.py - W1062: an OMCI packet capture (pcap or pcapng, Ethernet, ethertype 0x88B5 - Wireshark's OMCI framing, as a tap,
an OEM ONT's own dump turned into a capture by text2pcap, or our omci_trace --pcap writes it) -> an omci_trace RAW recording,
the form the corpus runner and the harness's encoder read (src/trace/rec_parse.c raw_line: "seq clock_s up|down len 0xFLAGS
<hex96>"), so a session recorded on ANOTHER ONT can be replayed into our omcid like a tester's.

    pcap2rec.py CAPTURE OUT [--dir auto|mac|mt] [--clock pcap|zero] [--json SUMMARY]
    pcap2rec.py --selftest

THE RECORD (each Ethernet frame of ethertype 0x88B5, an 802.1Q tag skipped):
  bytes   the OMCI message after the Ethernet header, decided by its device id (byte 3): baseline (0x0A) - the header and its
          32 content bytes at least (40), the trailer and the MIC when the frame has them: its length (44 without the MIC,
          48 with it); extended (0x0B) - the 10-byte header and its whole content (bytes 8-9 = the content length; the MIC may
          be absent): its length is 10 + the content length + 4 (the MIC), flagged EXT (0x04), and TRUNC (0x01) when longer
          than the 48 bytes a raw line holds (the encoder then refuses it: never fed half). A raw line pads a shorter message
          with zero bytes (rec_parse marks them past the length). A frame shorter than its format's minimum, or of another
          device id, is not an OMCI message: skipped and counted.
  dir     auto (default): our omci_trace's pseudo-MACs when the frame carries them (src 02:00:00:"OLT" = down, "ONU" = up),
          else the message type: AR set = a request (down), AK set = an answer (up), neither = an ONU notification (Alarm 16,
          AVC 17, Test result 27: up) or a windowed Download section (20, AR clear by G.988 A.2.36: down); any other AR/AK-clear
          message is UNDECIDED: skipped and counted. `mac` / `mt` force one rule (mac: a frame without the pseudo-MACs is undecided).
  clock   pcap (default): whole seconds since the first frame's timestamp; zero: 0 for every record. ⚠ A capture built from a
          hex dump (text2pcap: Wireshark's "Import from Hex Dump") carries SYNTHETIC timestamps - its seconds mean nothing.
  seq     1..N in file order. The header says N records written since the ring was created, so corpus_run.py reads the file as
          WHOLE (every record from #1: a session the runner may feed from its first frame when it holds no MIB reset).
Credentials are copied as captured: the output is personal data (a serial, a PLOAM password, a LOID, a MAC) - keep it beside the
capture, never in the repository (D12). The repository's copy of a session is a TEXT rendering scrubbed by tester_report.py.

Exit: 0 written · 1 the input holds no OMCI frame / is not a capture / frames were undecided (still written, each listed) ·
2 usage. The selftest: 0 pass, 1 fail.
LIMITS: Ethernet link type only (DLT 1; no Linux cooked capture, no radiotap); one interface's frames only (pcapng: every EPB is
taken, whatever its interface); a pcapng Simple Packet Block has no timestamp (clock 0); the 48-byte raw line cannot hold an
extended message's tail."""
import argparse, json, os, struct, sys, tempfile

sys.dont_write_bytecode = True
ETH_OMCI = 0x88B5
MAC_OLT, MAC_ONU = bytes([2, 0, 0]) + b"OLT", bytes([2, 0, 0]) + b"ONU"
F_TRUNC, F_EXT = 0x01, 0x04
UP_NOTIFY, DOWN_NOAR = {16, 17, 27}, {20}
BASE_MIN = 40                                                   # a baseline message: the 8-byte header + 32 content bytes


class NotCapture(Exception):
    pass


def frames(data):
    """[(ts_ns or None, link type, frame bytes)] of a classic pcap (either byte order, µs or ns) or a pcapng file"""
    if len(data) < 24:
        raise NotCapture("shorter than a capture header")
    m = data[:4]
    if m in (b"\xa1\xb2\xc3\xd4", b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\x3c\x4d", b"\x4d\x3c\xb2\xa1"):
        le = "<" if m in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
        ns = m in (b"\xa1\xb2\x3c\x4d", b"\x4d\x3c\xb2\xa1")
        lt = struct.unpack_from(le + "I", data, 20)[0] & 0xffff
        out, off = [], 24
        while off + 16 <= len(data):
            s, u, cl, _ol = struct.unpack_from(le + "IIII", data, off)
            out.append((s * 10 ** 9 + u * (1 if ns else 1000), lt, data[off + 16:off + 16 + cl]))
            off += 16 + cl
        return out
    if m != b"\x0a\x0d\x0d\x0a":
        raise NotCapture("neither a pcap nor a pcapng file (magic %s)" % m.hex())
    out, off, le, ifs = [], 0, "<", []
    while off + 12 <= len(data):
        if data[off:off + 4] == b"\x0a\x0d\x0d\x0a":
            le = "<" if data[off + 8:off + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            ifs = []
        bt, bl = struct.unpack_from(le + "II", data, off)
        if bl < 12 or off + bl > len(data):
            raise NotCapture("a pcapng block at %d runs past the file (length %d)" % (off, bl))
        if bt == 1:                                            # IDB: link type, if_tsresol (option 9)
            lt, res, o = struct.unpack_from(le + "H", data, off + 8)[0], 6, off + 16
            while o + 4 <= off + bl - 4:
                c, ln = struct.unpack_from(le + "HH", data, o)
                if c == 0:
                    break
                if c == 9 and ln >= 1:
                    v = data[o + 4]
                    res = -(v & 0x7f) if v & 0x80 else v       # bit 7: a power of 2 (stored negative)
                o += 4 + ((ln + 3) & ~3)
            ifs.append((lt, res))
        elif bt == 6:                                          # EPB
            ifid, th, tl, cl, _ol = struct.unpack_from(le + "IIIII", data, off + 8)
            lt, res = ifs[ifid] if ifid < len(ifs) else (1, 6)
            t = (th << 32) | tl
            ns = t * 10 ** 9 // (2 ** -res) if res < 0 else t * 10 ** 9 // 10 ** res
            out.append((ns, lt, data[off + 28:off + 28 + cl]))
        elif bt == 3:                                          # SPB: no timestamp
            ol = struct.unpack_from(le + "I", data, off + 8)[0]
            lt = ifs[0][0] if ifs else 1
            out.append((None, lt, data[off + 12:off + 12 + min(ol, bl - 16)]))
        off += bl
    return out


def omci_of(lt, fr):
    """(src MAC, OMCI bytes) of an Ethernet frame of ethertype 0x88B5, else None"""
    if lt != 1 or len(fr) < 14:
        return None
    et, p = struct.unpack_from(">H", fr, 12)[0], 14
    if et == 0x8100 and len(fr) >= 18:
        et, p = struct.unpack_from(">H", fr, 16)[0], 18
    return (fr[6:12], fr[p:]) if et == ETH_OMCI else None


def direction(src, msg, rule):
    """'down' / 'up' / None (undecided)"""
    if rule in ("auto", "mac"):
        if src == MAC_OLT:
            return "down"
        if src == MAC_ONU:
            return "up"
        if rule == "mac":
            return None
    mt = msg[2]
    act, ar, ak = mt & 0x1f, mt & 0x40, mt & 0x20
    if ar and not ak:
        return "down"
    if ak and not ar:
        return "up"
    if not ar and not ak:
        return "up" if act in UP_NOTIFY else "down" if act in DOWN_NOAR else None
    return None


def convert(data, rule="auto", clock="pcap", source="capture"):
    """(lines, summary): the raw recording of a capture's OMCI frames"""
    fr = frames(data)
    recs, skipped, undecided, t0 = [], {"not 0x88B5 Ethernet": 0, "short or not a baseline/extended OMCI message": 0}, [], None
    for k, (ts, lt, f) in enumerate(fr, 1):
        x = omci_of(lt, f)
        if x is None:
            skipped["not 0x88B5 Ethernet"] += 1
            continue
        src, msg = x
        # W1159: the device id first, then each format's own length (until W1159 every frame under 48 bytes was dropped here:
        # every extended message shorter than that - most of them - and the 44-byte MIC-less baseline form)
        if len(msg) < 4 or msg[3] not in (0x0A, 0x0B):
            skipped["short or not a baseline/extended OMCI message"] += 1
            continue
        if msg[3] == 0x0A:
            if len(msg) < BASE_MIN:
                skipped["short or not a baseline/extended OMCI message"] += 1
                continue
            flags, n = 0, min(len(msg), 48)
        else:
            clen = struct.unpack_from(">H", msg, 8)[0] if len(msg) >= 10 else None
            if clen is None or len(msg) < 10 + clen:
                skipped["short or not a baseline/extended OMCI message"] += 1
                continue
            n = 10 + clen + 4
            flags = F_EXT | (F_TRUNC if n > 48 else 0)
        d = direction(src, msg, rule)
        if d is None:
            undecided.append({"frame": k, "head": msg[:8].hex()})
            continue
        if ts is not None and t0 is None:
            t0 = ts
        clk = 0 if clock == "zero" or ts is None else (ts - t0) // 10 ** 9
        recs.append((clk, d, n, flags, bytes(msg[:48]).ljust(48, b"\0")))
    n = len(recs)
    lines = ["# pcap2rec: %s, %d frame(s): %d OMCI record(s) (%d down, %d up), %d undecided, skipped %s; direction %s, clock %s"
             % (source, len(fr), n, sum(1 for r in recs if r[1] == "down"), sum(1 for r in recs if r[1] == "up"),
                len(undecided), json.dumps(skipped, sort_keys=True), rule, clock),
             "# omci_trace: %d record(s) shown, %d written since the ring was created (it holds the last %d), 0 skipped "
             "(being written or overwritten); recording OFF" % (n, n, n)]
    for i, (clk, d, ln, fl, b) in enumerate(recs, 1):
        lines.append("%d %d %s %d 0x%02x %s" % (i, clk, d, ln, fl, b.hex()))
    summ = {"frames": len(fr), "records": n, "down": sum(1 for r in recs if r[1] == "down"),
            "up": sum(1 for r in recs if r[1] == "up"), "extended": sum(1 for r in recs if r[3] & F_EXT),
            "truncated": sum(1 for r in recs if r[3] & F_TRUNC), "undecided": undecided, "skipped": skipped,
            "direction": rule, "clock": clock}
    return lines, summ


# ---------------------------------------------------------------------------------------------------------------- selftest
def _baseline(tci, mt, cls, inst, content=b""):
    return struct.pack(">HBBHH", tci, mt, 0x0A, cls, inst) + content.ljust(32, b"\0")[:32] + b"\0\0\0\x28" + b"\0" * 4


def _pcapng(msgs, src=b" SEND\0", be=False):
    le = ">" if be else "<"
    shb = struct.pack(le + "IIIHHq", 0x0A0D0D0A, 28, 0x1A2B3C4D, 1, 0, -1) + struct.pack(le + "I", 28)
    opt = struct.pack(le + "HH", 9, 1) + b"\x09\0\0\0" + struct.pack(le + "HH", 0, 0)
    idb = struct.pack(le + "IIHHI", 1, 20 + len(opt), 1, 0, 262144) + opt + struct.pack(le + "I", 20 + len(opt))
    out = shb + idb
    for k, m in enumerate(msgs):
        f = b" RECV\0" + src + b"\x88\xb5" + m
        pad = (-len(f)) % 4
        ts = 1770552454 * 10 ** 9 + k * 600 * 10 ** 6          # ns resolution; 0.6 s apart
        bl = 32 + len(f) + pad
        out += struct.pack(le + "IIIIIII", 6, bl, 0, ts >> 32, ts & 0xffffffff, len(f), len(f)) + f + b"\0" * pad + \
            struct.pack(le + "I", bl)
    return out


def _pcap(msgs, srcs):
    out = struct.pack(">IHHiIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
    for k, (m, s) in enumerate(zip(msgs, srcs)):
        f = bytes([2, 0, 0]) + b"ONU" + s + b"\x88\xb5" + m
        out += struct.pack(">IIII", 100 + k, 0, len(f), len(f)) + f
    return out


def selftest():
    fails = []

    def ck(name, ok):
        print("%s %s" % ("PASS" if ok else "FAIL", name))
        if not ok:
            fails.append(name)
    get = _baseline(0x1234, 0x49, 256, 0, b"\x80\x00")
    rsp = _baseline(0x1234, 0x29, 256, 0, b"\x00\x80\x00HWTC")
    avc = _baseline(0x0000, 0x11, 256, 0, b"\x00\x10")
    sec = _baseline(0x2001, 0x14, 7, 1, b"\x05abc")              # Download section, AR clear: down
    odd = _baseline(0x2002, 0x08, 256, 0)                        # a Set with AR clear: undecided
    ext = struct.pack(">HBBHHH", 0x3000, 0x49, 0x0B, 256, 0, 60) + b"\x11" * 60 + b"\0" * 4
    for be in (False, True):
        lines, s = convert(_pcapng([get, rsp, avc, sec, odd, ext], be=be), source="t")
        recs = [l.split() for l in lines if not l.startswith("#")]
        ck("pcapng %s: 5 records, 1 undecided (the AR-clear Set)" % ("BE" if be else "LE"),
           len(recs) == 5 and [u["frame"] for u in s["undecided"]] == [5])
        ck("pcapng %s: directions down up up down down by the message type" % ("BE" if be else "LE"),
           [r[2] for r in recs] == ["down", "up", "up", "down", "down"])
        ck("pcapng %s: the bytes verbatim, 48 per line" % ("BE" if be else "LE"),
           recs[0][5] == get.hex() and recs[1][5] == rsp.hex() and all(len(r[5]) == 96 for r in recs))
        ck("pcapng %s: the extended message flagged EXT|TRUNC with its real length 74" % ("BE" if be else "LE"),
           recs[4][4] == "0x05" and recs[4][3] == "74" and s["extended"] == 1 and s["truncated"] == 1)
        ck("pcapng %s: if_tsresol 9 (ns) read: clocks 0 0 1 1 3" % ("BE" if be else "LE"), [r[1] for r in recs] == list("00113"))
    ck("the header says every record since the ring was created (corpus_run recording_whole)",
       "5 record(s) shown, 5 written since the ring was created" in lines[1])
    # our omci_trace --pcap: the pseudo-MACs decide (a request sent with AK set on purpose: the MAC wins under auto)
    lines, s = convert(_pcap([get, rsp, odd], [MAC_OLT, MAC_ONU, MAC_OLT]), source="t")
    recs = [l.split() for l in lines if not l.startswith("#")]
    ck("classic pcap (BE, µs): the pseudo-MACs decide the direction, the AR-clear Set included",
       [r[2] for r in recs] == ["down", "up", "down"] and [r[1] for r in recs] == ["0", "1", "2"])
    lines, s = convert(_pcapng([get, rsp]), rule="mac", source="t")
    ck("--dir mac on a capture without the pseudo-MACs: every frame undecided", len(s["undecided"]) == 2 and s["records"] == 0)
    lines, s = convert(_pcapng([get, rsp]), clock="zero", source="t")
    ck("--clock zero", all(l.split()[1] == "0" for l in lines if not l.startswith("#")))
    try:
        convert(b"not a capture at all, just text", source="t")
        ck("a non-capture is refused", False)
    except NotCapture:
        ck("a non-capture is refused", True)
    lines, s = convert(_pcapng([b"\x00" * 20]), source="t")
    ck("a short frame is skipped and counted", s["records"] == 0 and s["skipped"]["short or not a baseline/extended OMCI message"] == 1)
    # W1159: the device id decides before any length - a short extended message, a MIC-less baseline one
    ext0 = struct.pack(">HBBHHH", 0x3001, 0x4d, 0x0B, 2, 0, 0) + b"\x12\x34\x56\x78"     # MIB reset, content 0: 14 bytes
    ext1 = struct.pack(">HBBHHH", 0x3002, 0x52, 0x0B, 263, 0x8001, 1) + b"\x07"           # Test select 7, no MIC: 11 bytes
    b44 = _baseline(0x3003, 0x49, 256, 0, b"\x80\x00")[:44]                                # baseline without the MIC
    b39 = _baseline(0x3004, 0x49, 256, 0, b"\x80\x00")[:39]
    bad = struct.pack(">HBBHHH", 0x3005, 0x52, 0x0B, 263, 0x8001, 8) + b"\x07"           # content length past the frame
    lines, s = convert(_pcapng([ext0, ext1, b44, b39, bad]), source="t")
    recs = [l.split() for l in lines if not l.startswith("#")]
    ck("extended messages under 48 bytes are kept, EXT, their own length (14; 11 + the MIC = 15)",
       len(recs) == 3 and recs[0][3:5] == ["14", "0x04"] and recs[1][3:5] == ["15", "0x04"] and recs[1][5][:22] == ext1.hex())
    ck("a 44-byte baseline message (no MIC) is kept, its length 44, padded to the raw line's 48",
       recs[2][3:5] == ["44", "0x00"] and recs[2][5] == (b44 + b"\0" * 4).hex())
    ck("a baseline message under 40 bytes and an extended one shorter than its content length are skipped",
       s["skipped"]["short or not a baseline/extended OMCI message"] == 2 and s["extended"] == 2)
    # the line form is what rec_parse's raw_line reads: "seq clock dir len 0xFF hex96"
    import re
    ck("every line in raw_line's form",
       all(re.fullmatch(r"\d+ \d+ (up|down) \d+ 0x[0-9a-f]{2} [0-9a-f]{96}", l) for l in lines if not l.startswith("#")))
    print("selftest: %d failure(s)" % len(fails))
    return 1 if fails else 0


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv == ["--selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture")
    ap.add_argument("out")
    ap.add_argument("--dir", choices=("auto", "mac", "mt"), default="auto")
    ap.add_argument("--clock", choices=("pcap", "zero"), default="pcap")
    ap.add_argument("--json", help="write the conversion summary (counts, undecided frames) here")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    try:
        data = open(a.capture, "rb").read()
        lines, summ = convert(data, a.dir, a.clock, os.path.basename(a.capture))
    except OSError as e:
        print("pcap2rec: cannot read %s: %s" % (a.capture, e.strerror), file=sys.stderr)
        return 1
    except NotCapture as e:
        print("pcap2rec: %s: %s" % (a.capture, e), file=sys.stderr)
        return 1
    d = os.path.dirname(os.path.abspath(a.out))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".pcap2rec.")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, a.out)
    if a.json:
        json.dump(summ, open(a.json, "w"), indent=1)
    print("pcap2rec: %d frame(s) -> %d record(s) (%d down, %d up, %d extended, %d truncated), %d undecided -> %s"
          % (summ["frames"], summ["records"], summ["down"], summ["up"], summ["extended"], summ["truncated"],
             len(summ["undecided"]), a.out))
    if not summ["records"]:
        print("pcap2rec: no OMCI frame in %s" % a.capture, file=sys.stderr)
        return 1
    if summ["undecided"]:
        print("pcap2rec: %d frame(s) of undecided direction, not written: %s" % (
            len(summ["undecided"]), ", ".join("#%d %s" % (u["frame"], u["head"]) for u in summ["undecided"][:8])),
            file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
