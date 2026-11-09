#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""test_omci_encode.py - the encoder's proof (TASKS #375 harness phase 3). rc 0 all pass, 1 a failure, 2 BROKEN PROBE.

    test_omci_encode.py [--corpus port_scoping/tester_logs] [--helper <trace_bytes>] [--n 400]

  1. omci_encode.selftest(): framing (baseline / extended / MIC / trailer), omcid's model, the snapshot value parser.
  2. SYNTHETIC ROUND TRIP, encoder(decoder(frame)) == frame BYTE FOR BYTE: random Set requests over every class the trace
     decoder lays out (src/trace/trace_dec.c trc_attr_table, all printed attributes; random masks whose values fit 30 bytes,
     random value bytes, CFI bits 0 and zero padding = the two G.988 assumptions the text cannot hold), Get / Get current
     data / Delete / MIB reset requests over every class omcid's model holds, and Creates of every model class whose
     set-by-create values sit in a synthetic meg snapshot: each rendered by the REAL decoder (trace_bytes render = trc_text)
     into a recording, read back by the encoder (rp_parse + the snapshot), and compared with the original 48 bytes.
     The recording is written as a decoder before W996 printed it (no Create body lines: the snapshot path).
  2b. W996: the same Creates written as the decoder prints them now (their set-by-create body): fed as TEXT whatever the
     snapshot holds (shifted / none), byte for byte, + ME 268's appended attribute 10; its control: the pre-W996 form feeds it 0.
  3. MUTATION CONTROLS (each must FAIL the check it targets): one text-fixed bit flipped in an encoded frame -> prove()'s
     bit check; a printed attribute value changed -> prove()'s text check; the snapshot's lines shifted by one attribute ->
     the Create round trip.
  4. --corpus: every tester recording's encoding passes prove() (decoder(encoder(line)) == line, every text-fixed bit).
"""
import argparse
import re, glob, os, random, re, struct, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import omci_encode as oe                                    # noqa: E402

FAILS, PASSES = [], []


def ck(name, cond, detail=""):
    (PASSES if cond else FAILS).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name, (" -- %s" % detail) if detail and not cond else ""))
    return cond


def trace_tables():
    """{cls: [(size, type)]} from trace_dec.c, as omcid_exec_diff.TraceTable reads it"""
    src = open(os.path.join(oe.SRC, "trace", "trace_dec.c")).read()
    arrays = {m.group(1): [(int(a), t) for a, t in re.findall(r'\{\s*(\d+)\s*,\s*(TRC_\w+)\s*,\s*"[^"]*"\s*\}', m.group(2))]
              for m in re.finditer(r"static const struct trc_attr (a\d+)\[\]\s*=\s*\{(.*?)\};", src, re.S)}
    fn = src[src.index("const struct trc_attr *trc_attr_table("):]
    return {int(c): arrays[a] for c, a in re.findall(r"T\((\d+),\s*(a\d+)\)", fn[:fn.index("\n}\n")])}


def synth(model, tt, n, rnd):
    """[(seq, frame, snapshot rows)]: the synthetic requests"""
    out, seq = [], 1
    for cls, tab in sorted(tt.items()):
        if cls not in model.cls:
            continue
        for _ in range(max(1, n // len(tt))):
            idx = [i for i in range(len(tab)) if model.attr(cls, i + 1)]
            rnd.shuffle(idx)
            mask, size, vals = 0, 0, {}
            for i in idx:
                sz = tab[i][0]
                if size + sz > 30:
                    continue
                mask |= 0x8000 >> i
                size += sz
                v = bytearray(rnd.getrandbits(8) for _ in range(sz))
                if tab[i][1] == "TRC_VF":
                    for k in range(0, sz, 2):
                        v[k] &= 0xef                 # the CFI bit is not printed: G.988 assumption 0
                vals[i + 1] = bytes(v)
            if not mask:
                continue
            content = struct.pack(">H", mask) + b"".join(vals[k] for k in sorted(vals))
            out.append((seq, oe.frame_baseline(rnd.getrandbits(15), 8, cls, rnd.getrandbits(16), content), None))
            seq += 1
            # the same request as an EXTENDED message (it fits the ring's 48 bytes: 10 + content + MIC)
            if 10 + len(content) + 4 <= 48:
                out.append((seq, oe.frame_extended(rnd.getrandbits(15), 8, cls, rnd.getrandbits(16), content), None))
                seq += 1
    for cls in sorted(model.cls):
        out.append((seq, oe.frame_baseline(rnd.getrandbits(15), 9, cls, rnd.getrandbits(16), struct.pack(">H", rnd.getrandbits(16))), None))
        seq += 1
        out.append((seq, oe.frame_baseline(rnd.getrandbits(15), 28, cls, rnd.getrandbits(16), struct.pack(">H", rnd.getrandbits(16))), None))
        seq += 1
        out.append((seq, oe.frame_baseline(rnd.getrandbits(15), 6, cls, rnd.getrandbits(16)), None))
        seq += 1
        sbc = model.sbc(cls)
        if sbc and sum(a["size"] for a in sbc) <= 32:
            inst = rnd.getrandbits(16)
            vals = {a["n"]: bytes(rnd.getrandbits(8) for _ in range(a["size"])) for a in sbc}
            out.append((seq, oe.frame_baseline(rnd.getrandbits(15), 4, cls, inst, b"".join(vals[a["n"]] for a in sbc)),
                        (cls, inst, vals)))
            seq += 1
    out.append((seq, oe.frame_baseline(0x0001, 15, 2, 0), None))
    return out


def meg_text(rows, model, shift=False):
    """a pon_watch meg dump (run-mib.scrubbed.txt shape) holding the Creates' set-by-create values"""
    lines = ["# pon_watch tick=99 uptime=99999.00", "===== omci-mib: dump 1 at tick 99 (synthetic) ====="]
    for cls, inst, vals in rows:
        lines.append("me %d 0x%04x synthetic upload=yes alarms=-" % (cls, inst))
        ns = sorted(vals)
        for j, n in enumerate(ns):
            v = vals[ns[(j + 1) % len(ns)]] if shift and len(ns) > 1 else vals[n]
            a = model.attr(cls, n)
            if len(v) != a["size"]:
                v = (v * a["size"])[:a["size"]]
            lines.append("  attr %d %s %db %s %s = %s" % (n, a["name"], a["size"], a["fmt"], a["prop"], v.hex()))
    lines.append("# omci-mib: synthetic, 0 ms")
    return "\n".join(lines) + "\n"


def pre_w996(text):
    """a record's text as a decoder before W996 printed it: a Create request without its set-by-create body lines"""
    lines = text.split("\n")
    if " Create request class " in lines[0]:
        lines = [lines[0]] + [l for l in lines[1:] if not l.startswith("      attr ")]
    return "\n".join(lines)


def write_recording(helper, items, path, body=False):
    """the items rendered by the REAL decoder into a recording; body=False: as a recording made BEFORE W996 (no Create body
    lines — the snapshot path), True: as one made since (the Create's set-by-create values printed — the TEXT path)"""
    rendered = helper.render([(s, 10, 0, len(fr), 0x04 if fr[3] == 0x0B else 0, fr) for s, fr, _ in items])
    if not body:
        rendered = [pre_w996(t) for t in rendered]
    with open(path, "w") as f:
        f.write("# pon_watch tick=0 uptime=11.00\n===== omci-trace: synthetic (the full text) =====\n")
        f.write("# omci_trace: %d record(s) shown, %d written since the ring was created\n" % (len(items), len(items)))
        for t in rendered:
            f.write(t)
    return rendered


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="")
    ap.add_argument("--helper", default="")
    ap.add_argument("--n", type=int, default=400)
    a = ap.parse_args()
    ck("selftest (omci_encode.selftest)", oe.selftest() == 0)
    tmp = tempfile.mkdtemp(prefix="omenc_t.")
    try:
        helper = oe.Helper(a.helper or None, tmp)
    except RuntimeError as e:
        print("test_omci_encode: BROKEN PROBE: %s" % e)
        return 2
    model, tt = oe.Model(), trace_tables()
    if not tt:
        print("test_omci_encode: BROKEN PROBE: no trace table parsed")
        return 2
    rnd = random.Random(375)
    items = synth(model, tt, a.n, rnd)
    rec = os.path.join(tmp, "synth.txt")
    write_recording(helper, items, rec)
    snaps = [x[2] for x in items if x[2]]
    mib = os.path.join(tmp, "mib.txt")
    open(mib, "w").write(meg_text(snaps, model))
    enc = oe.Encoder(model, helper, rec, mib)
    got = {f["rec_seq"]: f for f in enc.encode_all()}
    bad = [(s, fr.hex(), (got.get(s) or {}).get("frame", b"") and got[s]["frame"].hex(), (got.get(s) or {}).get("refusal"))
           for s, fr, _ in items if not got.get(s) or got[s]["frame"] != fr]
    kinds = {}
    for s, fr, _ in items:
        k = oe.ACT_NAME[fr[2] & 0x1f] + (" extended" if fr[3] == 0x0B else "")
        kinds[k] = kinds.get(k, 0) + 1
    ck("synthetic round trip: encoder(decoder(frame)) == frame byte for byte, %d requests (by type %s)"
       % (len(items), dict(sorted(kinds.items()))), not bad, bad[:3])
    nset = sum(1 for s, fr, _ in items if fr[2] & 0x1f == 8)
    ck("synthetic: the Set requests cover every class trace_dec.c lays out that omcid defines (%d Sets)" % nset,
       {struct.unpack(">H", fr[4:6])[0] for s, fr, _ in items if fr[2] & 0x1f == 8} == {c for c in tt if c in model.cls})
    pr = enc.prove(list(got.values()))
    ck("synthetic: prove() passes (text and bits)", pr["text_equal"] == pr["frames"] == pr["bits_equal"], pr["bad_text"][:2])
    # ---- W1138: a recording made by a decoder that had NO NAME for a class prints "class N inst" where today's prints
    # "class N (name) inst" (ME 441 before W1135: sudo's r677 trace); the header proves without the name, and only the name
    recu = os.path.join(tmp, "synth_unnamed.txt")
    txt = open(rec).read()
    txtu = re.sub(r"( class \d+) \([^)]*\)( inst )", r"\1\2", txt)
    open(recu, "w").write(txtu)
    eu = oe.Encoder(model, helper, recu, mib)
    gu = eu.encode_all()
    pu = eu.prove(gu)
    ck("W1138: a recording whose decoder named no class proves on the header without the name (%d of %d headers unnamed)"
       % (pu.get("unnamed_class", 0), pu["frames"]), txtu != txt and pu["text_equal"] == pu["frames"] == pu["bits_equal"]
       and pu.get("unnamed_class", 0) > 0, pu["bad_text"][:2])
    mu = dict(next(f for f in gu if f["frame"] is not None and f["frame"][4:6] != b"\x00\x00"))
    fbu = bytearray(mu["frame"])
    fbu[7] ^= 0x01                                   # an instance bit: the header's printed instance changes
    mu["frame"] = bytes(fbu)
    px = eu.prove([mu])
    ck("W1138 control: on that recording a frame whose INSTANCE differs from the text still FAILS prove()'s text check",
       px["text_equal"] == 0 and px.get("unnamed_class", 0) == 0, str((px["text_equal"], px.get("unnamed_class"))))
    # ---- mutation controls
    fl = [f for f in got.values() if f["frame"] is not None and f["act"] == 8]
    m1 = dict(fl[0])
    fb = bytearray(m1["frame"])
    fb[10] ^= 0x01                                   # a text-fixed value bit
    m1["frame"] = bytes(fb)
    p1 = enc.prove([m1])
    ck("mutation control: a flipped text-fixed bit FAILS prove()'s bit check", p1["bits_equal"] == 0)
    ck("mutation control: a changed printed value FAILS prove()'s text check", p1["text_equal"] == 0)
    open(mib, "w").write(meg_text(snaps, model, shift=True))
    enc2 = oe.Encoder(model, helper, rec, mib)
    got2 = {f["rec_seq"]: f for f in enc2.encode_all()}
    nbad2 = sum(1 for s, fr, sn in items if sn and len(sn[2]) > 1 and got2[s]["frame"] != fr)
    nmulti = sum(1 for s, fr, sn in items if sn and len(sn[2]) > 1)
    ck("mutation control: a snapshot shifted by one attribute FAILS the Create round trip (%d of %d multi-attribute Creates)"
       % (nbad2, nmulti), nmulti > 0 and nbad2 == nmulti)
    # ---- W996 (W991 G13): a recording made since W996 prints the Create's set-by-create body — the encoder feeds THOSE
    # values (TEXT), not the snapshot's: the same Creates, rendered whole, encoded with the SHIFTED snapshot (every value
    # wrong) and with none, must round-trip byte for byte, every body part TEXT; plus an attribute OUR omcid appends
    # (ME 268 attribute 10, omcid819_later.json), fed only from the text
    creates = []
    for s_, fr, sn in items:
        if not sn:
            continue
        cls_ = struct.unpack(">H", fr[4:6])[0]
        if cls_ == 84:                                   # the VLAN filter list's CFI bits are not printed (G.988: 0)
            fb_ = bytearray(fr)
            for k in range(8, 32, 2):
                fb_[k] &= 0xef
            fr = oe.frame_baseline(struct.unpack(">H", fr[:2])[0], 4, 84, struct.unpack(">H", fr[6:8])[0], bytes(fb_[8:40]))
        creates.append((s_, fr, sn))
    later = [a for a in model.sbc_later(268)]
    sb268 = model.sbc(268)
    if later and sb268:
        v268 = b"".join(bytes([0x11 + k]) * a["size"] for k, a in enumerate(sb268)) + b"\x5a" * later[0]["size"]
        creates.append((max(x[0] for x in items) + 1, oe.frame_baseline(0x0268, 4, 268, 0x044d, v268), None))
    recb = os.path.join(tmp, "synth_body.txt")
    write_recording(helper, creates, recb, body=True)
    for label, mibb in (("no snapshot", None), ("the shifted snapshot", mib)):
        eb = oe.Encoder(model, helper, recb, mibb)
        gb = {f["rec_seq"]: f for f in eb.encode_all()}
        # every body part from the text (ME 84's list: the text + the CFI bits the text does not print — from the shifted
        # snapshot those bits may differ, so there the frame is compared on the bits the text fixes)
        badb = []
        for s_, fr, _ in creates:
            g = gb.get(s_)
            kn = eb.bytes[s_]["known"] if s_ in eb.bytes else b""
            same = g and g["frame"] and (g["frame"] == fr if mibb is None else
                                         all(not ((g["frame"][i] ^ fr[i]) & kn[i]) for i in range(40)))
            texty = g and all(pt["src"] == "TEXT" or (struct.unpack(">H", fr[4:6])[0] == 84 and
                                                      "the recorded Create body +" in pt["what"])
                              for pt in g["parts"] if pt["what"].startswith("attr "))
            if not (same and texty):
                badb.append((s_, fr.hex(), g and g["frame"] and g["frame"].hex()))
        pb = eb.prove(list(gb.values()))
        ck("W996: a recorded Create body is fed from the TEXT with %s: %d of %d Creates %s (ME 268 with its appended "
           "attribute 10 = 0x5a among them); prove() passes" % (label, len(creates) - len(badb), len(creates),
                                                                "byte for byte" if mibb is None else "on every text-fixed bit"),
           not badb and len(later) == 1 and pb["text_equal"] == pb["frames"] == pb["bits_equal"] == len(creates), badb[:3])
    # its control: the pre-W996 form of the same 268 Create feeds attribute 10 as padding (0), as before W996
    if later and sb268:
        recp = os.path.join(tmp, "synth_pre.txt")
        write_recording(helper, creates[-1:], recp)
        ep = oe.Encoder(model, helper, recp, None)
        fp = ep.encode_all()[0]
        ck("W996 control: the same ME 268 Create recorded WITHOUT its body is fed from the snapshot (none here: zero, "
           "attribute 10 padding) and proves on its header", fp["frame"] is not None and fp["frame"][8:22] == bytes(14) and
           ep.prove([fp])["text_equal"] == 1)
    # ---- a RAW recording (omci_trace --raw) is fed VERBATIM
    rawp = os.path.join(tmp, "synth.raw.txt")
    with open(rawp, "w") as f:
        for s_, fr, _ in items:
            f.write("%d 10 down %d 0x%02x %s\n" % (s_, len(fr), 0x04 if fr[3] == 0x0B else 0, fr.ljust(48, b"\0").hex()))
    er = oe.Encoder(model, helper, rawp, None, rendered_dir=tmp)
    gr = {f["rec_seq"]: f for f in er.encode_all()}
    badr = [s_ for s_, fr, _ in items if not gr.get(s_) or gr[s_]["frame"] != fr or gr[s_]["verdict"] != "RAW"]
    prr = er.prove(list(gr.values()))
    ck("raw recording: every downstream frame fed verbatim (verdict RAW), %d of %d; its rendering proves" % (
       len(items) - len(badr), len(items)), er.raw and not badr and prr["text_equal"] == prr["frames"] == len(items), badr[:3])
    # ---- the expected-difference ledger (omcid_exec_diff.EXPECTED) is NARROW
    sys.argv = sys.argv[:1]
    import omcid_exec_diff as xd
    abi = {("onu", 0xc0540501): ("FIO_GPE_TABLE_ENTRY_GET", 48), ("onu", 0x80540500): ("FIO_GPE_TABLE_ENTRY_SET", 48),
           ("onu", 0x8020010b): ("FIO_ONU_TEST_MODE_SET", 32)}
    pe67 = "00000043000000010000000000000000" + "11" * 16 + "22" * 16
    def key(inb, req=0xc0540501, led=True):
        return xd.norm_line("1 onu req=0x%08x size=84 len=48 in=%s" % (req, inb), abi, xd.ledger_new() if led else None)[0]
    ck("ledger: a 48-byte read of an INDEXED table differing only in its data area (16..47) is EQUAL with the ledger, "
       "DIFFERENT without", key(pe67) == key(pe67[:32] + "33" * 32) and
       key(pe67, led=False) != key(pe67[:32] + "33" * 32, led=False))
    ck("ledger: a 48-byte table read differing in bytes 0..11 (id, instance, index) still DIFFERS; word 3 (nil) is masked",
       key(pe67) != key(pe67[:16] + "ff" + pe67[18:]) and key(pe67) != key(pe67[:22] + "ff" + pe67[24:]) and
       key(pe67) == key(pe67[:24] + "deadbeef" + pe67[32:]))
    cop25 = "00000019" + pe67[8:]
    srch = "0000000a" + pe67[8:]                     # COP 10, cop_tbl_cfg type 3: a GET SEARCHES by the data
    ck("ledger: the data-area mask is the driver's (COP 25, type 1, masked too) and nothing else's: a SEARCHED table's "
       "read (COP 10, type 3) and a TABLE_ENTRY_SET are not", key(cop25) == key(cop25[:32] + "33" * 32) and
       key(srch) != key(srch[:32] + "33" * 32) and key(pe67, req=0x80540500) != key(pe67[:32] + "33" * 32, req=0x80540500))
    abi[("onu", 0xc0540504)] = ("FIO_GPE_TABLE_ENTRY_READ", 48)
    rd10 = "0000000a0000000100000007" + "2b6d3680" + "11" * 16             # COP 10 READ: index 7, stock2's stack word 3
    def krd(inb, ln=32):
        return xd.norm_line("1 onu req=0xc0540504 size=84 len=%d in=%s" % (ln, inb), abi, xd.ledger_new())[0]
    ck("ledger (W878): a READ of the SEARCHED COP 10 (command 3 = cop_read by index) is masked in 12..47 — its id, "
       "instance and index are not; a PE table's READ is not covered",
       krd(rd10) == krd(rd10[:24] + "00" * 20) and krd(rd10) != krd(rd10[:16] + "00000008" + rd10[24:]) and
       krd(rd10) != krd(rd10[:8] + "00000000" + rd10[16:]) and
       krd("00000043" + rd10[8:]) != krd("00000043" + rd10[8:24] + "00" * 20) and
       key(srch) != key(srch[:32] + "33" * 32))
    pe65 = "00000041000000010000000200000000" + "44" * 16
    def k32(inb):
        return xd.norm_line("1 onu req=0xc0540501 size=84 len=32 in=%s" % inb, abi, xd.ledger_new())[0]
    ck("ledger: a 32-byte PE 65 read is masked in bytes 12..31; its index is not",
       k32(pe65) == k32(pe65[:24] + "55" * 20) and k32(pe65) != k32(pe65[:16] + "ff" + pe65[18:]))
    def kset(inb, ln=32):
        return xd.norm_line("1 onu req=0x80540500 size=84 len=%d in=%s" % (ln, inb), abi, xd.ledger_new())[0]
    bp_set = "000000410000003f00000002" + "00002081" + "80000000" + "00" * 12
    ck("ledger: a PE / indexed-COP table SET's nil word (12..15) is masked; its data, index and a SEARCHED COP table's "
       "nil word are not",
       kset(bp_set) == kset(bp_set[:24] + "00000000" + bp_set[32:]) and
       kset(bp_set) != kset(bp_set[:32] + "00000000" + bp_set[40:]) and
       kset(bp_set) != kset(bp_set[:16] + "00000003" + bp_set[24:]) and
       kset("0000000b" + bp_set[8:], 20) == kset("0000000b" + bp_set[8:24] + "00000000" + bp_set[32:], 20) and
       kset("0000000a" + bp_set[8:]) != kset("0000000a" + bp_set[8:24] + "00000000" + bp_set[32:]))
    # the reply-level entry: ANI-G attr 14, stock2 0x0000 vs ours 0x8000 exactly, nothing else
    def anig(a14, a13="0011", cls=263):               # Get response, mask 0x004c: attr 10, 13, 14 (2 bytes each)
        return ("3178290a%04x800100004c" % cls) + "8000" + a13 + a14 + "00" * 23 + "00000028"
    led = xd.ledger_new()
    ck("ledger: an ANI-G Get differing ONLY in attr 14 as 0x0000 (stock2) vs 0x8000 (ours) counts as equal",
       xd.ledger_reply(anig("0000"), anig("8000"), led) and led["hits"]["ani-g-tx-level-no-power"] == 1)
    ck("ledger: the ANI-G entry is narrow - another attr 14 value, a differing attr 13, the sides swapped, another class",
       not xd.ledger_reply(anig("0000"), anig("8001"), xd.ledger_new()) and
       not xd.ledger_reply(anig("0000"), anig("8000", a13="0012"), xd.ledger_new()) and
       not xd.ledger_reply(anig("8000"), anig("0000"), xd.ledger_new()) and
       not xd.ledger_reply(anig("0000", cls=264), anig("8000", cls=264), xd.ledger_new()))
    # the test-result entry: ours's extra Test result for a Test stock2 restarted away, only its five reads dropped
    def tres(tci, inst=0x8001, cls=263):
        return (tci.to_bytes(2, "big") + bytes([0x1b, 0x0a]) + cls.to_bytes(2, "big") + inst.to_bytes(2, "big") +
                bytes(36)).hex()
    tfr = [{"frame": xd.baseline(0xb183, 18, 263, 0x8001, b"\x07")}, {"frame": xd.baseline(0x3180, 9, 263, 0x8001, b"\x00\x4c")},
           {"frame": xd.baseline(0xb185, 18, 263, 0x8001, b"\x07")}, {"frame": xd.baseline(0x7f01, 9, 45, 1, b"\x80\x00")}]
    reads = list(next(e for e in xd.EXPECTED if e["id"] == "test-result-kept")["reads"][263])
    fa_ = {3: {"other_tx": [tres(0xb185)]}}
    fb_ = {2: {"other_tx": [tres(0xb183)]}, 3: {"other_tx": [tres(0xb185)]}}
    led = xd.ledger_new()
    td = xd.ledger_test_results(tfr, fa_, fb_, led)
    keys = ["onu x", "optic y"] + reads + ["onu z"]
    ck("ledger: ours's Test result for a Test stock2 restarted away -> its five reads dropped from that frame only",
       td == {2: [reads]} and xd.drop_block(keys, reads) == ["onu x", "optic y", "onu z"] and
       led["hits"]["test-result-kept"] == 1)
    ck("ledger: the test-result entry is narrow - stock2 answered it too / no later Test / stock2 did not answer the later one",
       xd.ledger_test_results(tfr, {1: {"other_tx": [tres(0xb183)]}, 3: {"other_tx": [tres(0xb185)]}}, fb_, xd.ledger_new()) == {} and
       xd.ledger_test_results(tfr[:2], {}, {2: {"other_tx": [tres(0xb183)]}}, xd.ledger_new()) == {} and
       xd.ledger_test_results(tfr, {}, fb_, xd.ledger_new()) == {} and
       xd.drop_block(keys[:3] + reads[:4] + ["onu z"], reads) == keys[:3] + reads[:4] + ["onu z"])
    # the "extra" entry: a PM Create of a listed class, ours's counter-threshold calls only
    thr = ["onu FIO_LAN_COUNTER_THRESHOLD_GET len=4 in=00000000", "onu FIO_LAN_COUNTER_THRESHOLD_SET len=372 in=00"]
    cr24 = xd.baseline(0x9b09, 4, 24, 0x0101, b"\x00\x01")
    led = xd.ledger_new()
    ck("ledger: ours's TCA-threshold calls on a Create of ME 24 (OMCID-FIX pm thr at create) are dropped; nothing else is",
       xd.ledger_extra(cr24, ["onu x"], ["onu x"] + thr, led) == ["onu x"] and led["hits"]["pm-thr-at-create"] == 1 and
       xd.ledger_extra(cr24, ["onu x"], ["onu y"] + thr, xd.ledger_new()) == ["onu y"] + thr and
       xd.ledger_extra(cr24, thr[:1], thr, xd.ledger_new()) == thr and
       xd.ledger_extra(xd.baseline(0x9b09, 4, 51, 0x0101, b"\x00\x01"), [], thr, xd.ledger_new()) == thr and
       xd.ledger_extra(xd.baseline(0x9b09, 8, 24, 0x0101, b"\x40\x00\x00\x01"), [], thr, xd.ledger_new()) == thr)
    # the "zero-words" entry: stock2's uninitialised threshold words vs ours's 0, nothing else
    bset = "onu FIO_GPE_BRIDGE_COUNTER_THRESHOLD_SET len=12 in=0000000300000000%s"
    cr51 = xd.baseline(0x86f0, 4, 51, 1, b"\x00\x00")
    ka51 = ["onu FIO_GPE_BRIDGE_COUNTER_THRESHOLD_GET len=4 in=00000000", bset % "004a50a0"]
    led = xd.ledger_new()
    ck("ledger: a threshold SET word stock2 left uninitialised and ours sent as 0 (OMCID-FIX pm update thr uninit) counts "
       "as equal; a non-zero ours, another call or a missing call does not",
       xd.ledger_extra(cr51, ka51, ka51[:1] + [bset % "00000000"], led) == ka51 and
       led["hits"]["pm-update-thr-uninit"] == 1 and
       xd.ledger_extra(cr51, ka51, ka51[:1] + [bset % "00000001"], xd.ledger_new()) != ka51 and
       xd.ledger_extra(cr51, ka51, ka51[:1], xd.ledger_new()) == ka51[:1] and
       xd.ledger_extra(cr51, ["onu FIO_X len=4 in=12345678"], ["onu FIO_X len=4 in=00000000"], xd.ledger_new()) ==
       ["onu FIO_X len=4 in=00000000"])
    # the "failed-create-stock2" entry (TASKS #651, OMCID-FIX msc lan uninit): sudo's B k16 shape — a refused Create of ME 310,
    # stock2's GET / SET pairs of table 0x43 at a garbage index, ours nothing
    cr310 = xd.baseline(0x5840, 4, 310, 0x0101, b"\x00" * 12)
    rep3 = "5840240a01360101" + "03" + "00" * 31 + "00000028"
    rep0 = "5840240a01360101" + "00" * 32 + "00000028"
    msc = ["onu FIO_GPE_TABLE_ENTRY_GET len=48 in=00000043000000010000a050" + "~" * 72,
           "onu FIO_GPE_TABLE_ENTRY_SET len=48 in=000000430000003f0000a050~~~~~~~~" + "00" * 32]
    led = xd.ledger_new()
    ck("ledger: stock2's LAN-port clears after a refused Create of ME 310 (OMCID-FIX msc lan uninit) are dropped",
       xd.ledger_failed_create(cr310, rep3, rep3, msc + msc, [], led) == [] and led["hits"]["msc-lan-uninit"] == 4)
    ck("ledger: the msc-lan-uninit entry is narrow - ours issued a call, the replies differ, the Create succeeded, a real "
       "LAN port index, another table, another class, a Set",
       xd.ledger_failed_create(cr310, rep3, rep3, msc, ["onu x"], xd.ledger_new()) == msc and
       xd.ledger_failed_create(cr310, rep3, rep0, msc, [], xd.ledger_new()) == msc and
       xd.ledger_failed_create(cr310, rep0, rep0, msc, [], xd.ledger_new()) == msc and
       xd.ledger_failed_create(cr310, rep3, rep3, [m.replace("0000a050", "00000003") for m in msc], [], xd.ledger_new()) ==
       [m.replace("0000a050", "00000003") for m in msc] and
       xd.ledger_failed_create(cr310, rep3, rep3, [m.replace("00000043", "00000041") for m in msc], [], xd.ledger_new()) ==
       [m.replace("00000043", "00000041") for m in msc] and
       xd.ledger_failed_create(xd.baseline(0x5840, 4, 309, 0x0101, b"\x00" * 12), rep3, rep3, msc, [], xd.ledger_new()) == msc
       and xd.ledger_failed_create(xd.baseline(0x5840, 8, 310, 0x0101, b"\x00" * 12), rep3, rep3, msc, [], xd.ledger_new())
       == msc and xd.ledger_failed_create(cr310, rep3, rep3, msc + ["onu FIO_X len=4 in=00000000"], [], xd.ledger_new()) ==
       msc + ["onu FIO_X len=4 in=00000000"])
    led = xd.ledger_new()
    xd.ledger_failed_create(cr310, rep3, rep3, msc, [], led)
    st_a = ["tcont 0 alloc=259 valid=1", "tbl 0x43 0 80000000 0 0 0 0 0 0 0", "tbl 0x43 41040 0 0 0 0 0 0 0 0"]
    st_b = st_a[:2]
    ck("ledger: the model row those dropped SETs left on stock2's side (tbl 0x43 41040, all zero) is dropped from its state",
       xd.ledger_state(st_a, st_b, led) == st_b)
    ck("ledger: the msc-lan-uninit state rule is narrow - no dropped SET, another index, a non-zero row, ours has the row",
       xd.ledger_state(st_a, st_b, xd.ledger_new()) == st_a and
       xd.ledger_state(st_a[:2] + ["tbl 0x43 41041 0 0 0 0 0 0 0 0"], st_b, led) == st_a[:2] + ["tbl 0x43 41041 0 0 0 0 0 0 0 0"] and
       xd.ledger_state(st_a[:2] + ["tbl 0x43 41040 1 0 0 0 0 0 0 0"], st_b, led) == st_a[:2] + ["tbl 0x43 41040 1 0 0 0 0 0 0 0"] and
       xd.ledger_state(st_a, st_a[:2] + ["tbl 0x43 41040 5 0 0 0 0 0 0 0"], led) == st_a)
    pend = [[2, reads, False]]
    k1, k2 = xd.drop_pending(1, keys, pend), xd.drop_pending(2, keys, pend)
    ck("ledger: a test-result block is dropped from the frame BEFORE its send (ioctls go by pop) and then only once",
       k1 == ["onu x", "optic y", "onu z"] and k2 == keys and pend[0][2] and
       xd.drop_pending(1, keys, [[3, reads, False]]) == keys and xd.drop_pending(3, keys, [[2, reads, False]]) == keys)
    la = ["1 onu req=0x8020010b size=32 len=32 in=" + b"omci_download_enable=1\0".hex() + "00" * 9, "2 onu req=0x401c0461 size=28 len=28"]
    # TASKS #622: ours issues stock2's test-mode row (ME 7 PRETEND), so the ledger has no "fix" entry for it any more —
    # with the shipped ledger the row is just another equal call; the "fix" KIND is proved on a synthetic entry
    led = xd.ledger_new()
    ra, rb = xd.ledger_fix(la, la, led)
    ck("ledger: no fix entry covers the test-mode row (TASKS #622: ours issues it)", ra == la and rb == la and not led["fix"])
    syn = {"id": "synthetic-fix", "kind": "fix", "side": "stock2", "scope": "startup", "dev": "onu", "req": 0x8020010b,
           "in_prefix": b"omci_download_enable=1\0".hex(), "count": 1, "cause": "the unit test's synthetic fix entry"}
    xd.EXPECTED.append(syn)
    try:
        led = xd.ledger_new()
        ra, rb = xd.ledger_fix(la, la[1:], led)
        ck("ledger: a fix entry removes stock2's ONE call and holds", ra == la[1:] and led["fix"]["synthetic-fix"]["occurred"])
        led = xd.ledger_new()
        xd.ledger_fix(la, la, led)
        ck("ledger: a fix entry FAILS when ours makes the call too", not led["fix"]["synthetic-fix"]["occurred"])
        led = xd.ledger_new()
        xd.ledger_fix(la[1:], la[1:], led)
        ck("ledger: a fix entry FAILS when stock2 does not make it", not led["fix"]["synthetic-fix"]["occurred"])
    finally:
        xd.EXPECTED.remove(syn)
    # TASKS #622: the "action-reply" entries — a reply of the entry's class and action, every differing byte inside its
    # span, the span reading exactly the entry's a / b when given
    def rep(mt, cls, content):
        return bytes([0x60, 0x30, mt, 0x0a]) + cls.to_bytes(2, "big") + b"\x00\x01" + bytes(content).ljust(40, b"\x00")
    end_a, end_b = rep(0x35, 7, [1]), rep(0x35, 7, [0])
    led = xd.ledger_new()
    ck("ledger: action-reply — the re-sent End (stock2 1, ours 0) is ledgered",
       xd.ledger_action_reply(end_a, end_b, led) and led["hits"]["swdl-store-resent-end"] == 1)
    ck("ledger: action-reply — the End with the sides swapped is not", not xd.ledger_action_reply(end_b, end_a, xd.ledger_new()))
    ck("ledger: action-reply — an End differing in a byte past its span is not",
       not xd.ledger_action_reply(rep(0x35, 7, [1, 0, 0, 9]), end_b, xd.ledger_new()))
    ck("ledger: action-reply — an Activate answering 3 vs 0 is ledgered, 1 vs 0 is not",
       xd.ledger_action_reply(rep(0x36, 7, [3]), rep(0x36, 7, [0]), xd.ledger_new()) and
       not xd.ledger_action_reply(rep(0x36, 7, [1]), rep(0x36, 7, [0]), xd.ledger_new()))
    ck("ledger: action-reply — another class's End is not", not xd.ledger_action_reply(rep(0x35, 6, [1]), rep(0x35, 6, [0]), xd.ledger_new()))
    led = xd.ledger_new()
    ck("ledger: action-reply — a Get of ME 7 differing inside content 0..19 is ledgered, past it not",
       xd.ledger_action_reply(rep(0x29, 7, [0, 0xf0, 0, 1, 2]), rep(0x29, 7, [0, 0xf0, 0, 7, 8]), led) and
       led["hits"]["swdl-pretend-me7-get"] == 1 and
       not xd.ledger_action_reply(rep(0x29, 7, [0] * 21 + [1]), rep(0x29, 7, [0] * 21 + [2]), xd.ledger_new()))
    ck("ledger: action-reply — ME 158's reply-table size (content 3..6) is ledgered, its result byte not",
       xd.ledger_action_reply(rep(0x29, 158, [0, 0x20, 0, 0, 0, 0, 0x18]), rep(0x29, 158, [0, 0x20, 0]), xd.ledger_new()) and
       not xd.ledger_action_reply(rep(0x29, 158, [1]), rep(0x29, 158, [0]), xd.ledger_new()))
    led = xd.ledger_new()
    lc = ["5 onu req=0x40140428 size=20 len=20 CHILD", "5 onu req=0x40140428 size=20 len=20",
          "6 onu req=0x401c0461 size=28 len=28 CHILD"]
    ck("ledger: the child entry drops only stock2's CHILD copies of the TOD-sync requests",
       xd.ledger_child(lc, led) == lc[1:] and led["hits"]["stock2-child-tod-sync"] == 1)
    # ---- the corpus
    if a.corpus:
        recs = sorted(glob.glob(os.path.join(a.corpus, "*", "run-omci_trace.scrubbed.txt")))
        if not recs:
            print("test_omci_encode: BROKEN PROBE: no recording under %s" % a.corpus)
            return 2
        tot = okn = 0
        # W1127: a report whose scrub masked a common-word credential inside an attribute NAME (kytech: "<credential> P-bit
        # assumption") is read as corpus_run feeds it — the name restored by corpus_run.restore_masked_name (one decoder name
        # fits; a masked VALUE stays masked) — in a copy of the session directory (its other files linked)
        import importlib.util
        spec = importlib.util.spec_from_file_location("corpus_run", os.path.join(HERE, "..", "corpus", "corpus_run.py"))
        cr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cr)
        for r in recs:
            txt = open(r, encoding="utf-8", errors="replace").read()
            if "<credential>" in txt:
                sd = os.path.join(tmp, "restored", os.path.basename(os.path.dirname(r)))
                os.makedirs(sd, exist_ok=True)
                for n in os.listdir(os.path.dirname(r)):
                    if n != os.path.basename(r) and not os.path.exists(os.path.join(sd, n)):
                        os.symlink(os.path.join(os.path.dirname(os.path.abspath(r)), n), os.path.join(sd, n))
                with open(os.path.join(sd, os.path.basename(r)), "w", encoding="utf-8") as f:
                    f.write("\n".join(cr.restore_masked_name(l)[0] if "<credential>" in l else l for l in txt.split("\n")))
                r = os.path.join(sd, os.path.basename(r))
            e = oe.Encoder(model, helper, r, oe.find_mib(r))
            fr = e.encode_all()
            p = e.prove(fr)
            tot += p["frames"]
            good = p["text_equal"] == p["frames"] == p["bits_equal"]
            okn += good
            if not good:
                print("   %s: %s %s" % (os.path.basename(os.path.dirname(r)), p["bad_text"][:1], p["bad_bits"][:1]))
        ck("corpus: decoder(encoder(line)) == line and every text-fixed bit equal, %d recordings, %d encoded requests"
           % (len(recs), tot), okn == len(recs))
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print("test_omci_encode: %d passed, %d failed" % (len(PASSES), len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
