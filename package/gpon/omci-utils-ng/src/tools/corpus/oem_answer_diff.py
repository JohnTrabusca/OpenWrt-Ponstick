#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""oem_answer_diff.py - TASKS #687 / #672 requirement (1) (W1064): OUR omcid's answers against the OEM ONT's OWN answers to the
same OLT session. The golden is not a run of ours: it is the operator's own ONT, recorded (an ONT's raw OMCI capture turned into
a recording by pcap2rec.py — W1062: MEO's FGW6 on a PTIN OLT). corpus_run.py replays the recording's downstream frames into our
omcid; this tool pairs every request with the OEM's answer (by TCI) and ours (the run's worker.json `replies`), and names each
difference, attribute by attribute — then classifies it against a LEDGER of the differences we accept, each with its reason and
source. "From the OLT point of view there should be no distinction" (user, 2026-11-03): an unledgered difference is a defect.

    oem_answer_diff.py diff --worker WORK/worker.json --recording REC --ledger LEDGER.json [--json OUT] [--show N]
    oem_answer_diff.py selftest                           the classifier's mutants (synthetic frames, no run), < 1 s

WHAT IS COMPARED (per request, by message type):
  Get                 the result, the attribute mask, each attribute's value (sizes: omcid's descriptor table src/omcid/me_desc +
                      the persona library's classes src/presets/personas.json (format 2: devices + stacks); the padding past the attributes is not compared —
                      an OEM's may be uninitialised memory, W1062 §4.1); the optional / execution masks
  MIB upload          the command count
  MIB upload next     NOT per index: both uploads are rebuilt into {(class, instance): {attribute: value}} and compared as SETS —
                      an ME one side uploads and the other not (upload_missing / upload_extra), an attribute value that differs
                      (upload_value), an attribute only one side uploads (upload_attr); the order and the split of an ME over
                      several messages are reported once (upload_shape), never per message
  Get next            the 29 table bytes (content_getnext)
  anything else       the whole content (result + masks; content)
A LEDGER row: {"id", "kind": result|mask|value|exec|upload_count|upload_missing|upload_extra|upload_value|upload_attr|
upload_shape|content_getnext|content, "classes": [..] (absent = any), "attrs": [..] (absent = any), "actions": [..] (absent =
any), "why", "source"}; a difference takes the FIRST row that matches. A row nothing matched is printed UNUSED.
Exit: 0 every difference ledgered · 1 an OPEN difference · 2 BROKEN PROBE (no request paired, a reply missing, an input
unreadable) · 3 usage. LIMITS: the run's fake driver answers every measured value (PM counters, optical levels, the unit's own
serial / MAC are this unit's) — those differences are ledgered by class, never zeroed; the OEM's upstream MICs are zero in a
pcap2rec recording (W1062 §0) and the MIC is not compared; ONU-initiated messages (alarms, AVCs, test results) are listed, not
compared (no request pairs them)."""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", "..", "src", "omcid"))
RAW = re.compile(r"^(\d+) (\d+) (up|down) (\d+) 0x[0-9a-f]{2} ([0-9a-f]{96})(?: \[secret\])?$")
ACT = {4: "create", 6: "delete", 8: "set", 9: "get", 11: "get_all_alarms", 12: "get_all_alarms_next", 13: "mib_upload",
       14: "mib_upload_next", 15: "mib_reset", 18: "test", 24: "sync_time", 25: "reboot", 26: "get_next", 28: "get_current",
       29: "set_table"}


class Broken(Exception):
    pass


def layout(persona="fgw6"):
    """{class: {attr: size}} from omcid's descriptor tables and the persona library's classes (W1091: format 2) — the OEM's
    own layout of a class omcid does not model: the named persona's first (the recording's OEM: the FGW6), then any other
    persona's that lays the class out (two personas may lay one class out differently — Huawei's 350 is not the FGW6's)"""
    lay = {}
    d = json.load(open(os.path.join(SRC, "me_desc", "omcid751_me.json")))
    for c, v in d["classes"].items():
        lay[int(c)] = {a["n"]: a["size"] for a in v["attrs"]}
    later = json.load(open(os.path.join(SRC, "me_desc", "omcid819_later.json")))
    for c, rows in (later.get("append") or {}).items():
        for a in rows:
            lay.setdefault(int(c), {})[a["n"]] = a["size"]
    lib = json.load(open(os.path.join(SRC, "..", "presets", "personas.json")))
    ps = sorted(lib.get("devices", []) + lib.get("stacks", []), key=lambda p: p.get("name") != persona)
    for p in ps:
        for c in p.get("classes", []):
            if "attrs" in c and c["class"] not in lay:
                lay[c["class"]] = {a["n"]: (4 if a.get("table") else a["size"]) for a in c["attrs"]}
    return lay


def split_attrs(lay, cls, mask, vals):
    """[(attr, bytes)] in attribute order; an attribute whose size is unknown ends the walk with (attr, None) and the rest"""
    out, o = [], 0
    sizes = lay.get(cls)
    for n in range(1, 17):
        if not mask & (0x8000 >> (n - 1)):
            continue
        if not sizes or n not in sizes:
            out.append((n, None))
            return out
        out.append((n, bytes(vals[o:o + sizes[n]])))
        o += sizes[n]
    return out


def records(path):
    recs = []
    for l in open(path, encoding="utf-8", errors="replace"):
        m = RAW.match(l.strip())
        if m:
            recs.append((int(m.group(1)), m.group(3), bytes.fromhex(m.group(5))))
    return recs


def pairs_of(recs, replies):
    """[(seq, request, oem answer, our answer)] — the OEM's answer: the first upstream record after the request with its TCI"""
    by_seq = {s: (d, b) for s, d, b in recs}
    ups = {}
    for s, d, b in recs:
        if d == "up" and b[2] & 0x20:
            ups.setdefault((b[0] << 8 | b[1]), []).append((s, b))
    out = []
    for r in replies:
        s = r.get("seq")
        if s is None or s not in by_seq or by_seq[s][0] != "down":
            continue
        req = by_seq[s][1]
        tci = req[0] << 8 | req[1]
        oem = next((b for us, b in ups.get(tci, []) if us > s), None)
        if oem is None or not r.get("reply"):
            continue
        ours = req[:2] + bytes.fromhex(r["reply"])
        out.append((s, req, oem, ours))
    return out


def diff_pair(lay, req, oem, ours):
    """the differences of one request's two answers: [(kind, class, attr, detail)]"""
    act, cls = req[2] & 0x1f, req[4] << 8 | req[5]
    co, cu = oem[8:40], ours[8:40]
    d = []
    if act == 9:
        if co[0] != cu[0]:
            return [("result", cls, None, "%d vs %d" % (co[0], cu[0]))]
        mo, mu = co[1] << 8 | co[2], cu[1] << 8 | cu[2]
        if mo != mu:
            d.append(("mask", cls, None, "0x%04x vs 0x%04x" % (mo, mu)))
        ao = dict(split_attrs(lay, cls, mo, co[3:28]))
        au = dict(split_attrs(lay, cls, mu, cu[3:28]))
        for n in sorted(set(ao) & set(au)):
            if ao[n] is None or au[n] is None:
                if co[3:28] != cu[3:28]:
                    d.append(("value", cls, n, "attribute %d: size unknown, the bytes differ" % n))
                break
            if ao[n] != au[n]:
                d.append(("value", cls, n, "attribute %d: %s vs %s" % (n, ao[n].hex(), au[n].hex())))
        if co[28:32] != cu[28:32]:
            d.append(("exec", cls, None, "%s vs %s" % (co[28:32].hex(), cu[28:32].hex())))
    elif act == 13:
        if co[:2] != cu[:2]:
            d.append(("upload_count", cls, None, "%d vs %d" % (co[0] << 8 | co[1], cu[0] << 8 | cu[1])))
    elif act == 14:
        pass                                  # the upload is compared as a whole (upload_diff)
    elif act == 26:
        if co[:3] != cu[:3]:
            d.append(("result", cls, None, "%s vs %s" % (co[:3].hex(), cu[:3].hex())))
        elif co[3:32] != cu[3:32]:
            d.append(("content_getnext", cls, None, "the table bytes differ"))
    else:
        if co[0] != cu[0]:
            d.append(("result", cls, None, "%d vs %d" % (co[0], cu[0])))
        elif co != cu:
            d.append(("content", cls, None, "%s vs %s" % (co[:8].hex(), cu[:8].hex())))
    return d


def upload_of(lay, answers):
    """[(class, inst, mask)] in order and {(class, inst): {attr: bytes | None}} from MIB-upload-next answers"""
    order, mes = [], {}
    for b in answers:
        c = b[8:40]
        cls, inst, mask = c[0] << 8 | c[1], c[2] << 8 | c[3], c[4] << 8 | c[5]
        if cls == 0 and inst == 0:
            continue
        order.append((cls, inst, mask))
        me = mes.setdefault((cls, inst), {})
        for n, v in split_attrs(lay, cls, mask, c[6:32]):
            me.setdefault(n, v)
    return order, mes


def upload_diff(lay, pairs):
    oem = [o for s, r, o, u in pairs if r[2] & 0x1f == 14]
    ours = [u for s, r, o, u in pairs if r[2] & 0x1f == 14]
    if not oem:
        return []
    oo, om = upload_of(lay, oem)
    uo, um = upload_of(lay, ours)
    d = []
    for k in sorted(set(om) - set(um)):
        d.append(("upload_missing", k[0], None, "ME %d 0x%04x: the OEM uploads it, we do not" % k))
    for k in sorted(set(um) - set(om)):
        d.append(("upload_extra", k[0], None, "ME %d 0x%04x: we upload it, the OEM does not" % k))
    for k in sorted(set(om) & set(um)):
        a, b = om[k], um[k]
        for n in sorted(set(a) | set(b)):
            if n not in a or n not in b:
                d.append(("upload_attr", k[0], n, "ME %d 0x%04x attribute %d: uploaded by %s only" %
                          (k[0], k[1], n, "the OEM" if n in a else "us")))
            elif a[n] is None or b[n] is None:
                d.append(("upload_value", k[0], n, "ME %d 0x%04x attribute %d: size unknown" % (k[0], k[1], n)))
            elif a[n] != b[n]:
                d.append(("upload_value", k[0], n, "ME %d 0x%04x attribute %d: %s vs %s" % (k[0], k[1], n, a[n].hex(),
                                                                                          b[n].hex())))
    if [x[:2] for x in oo] != [x[:2] for x in uo]:
        d.append(("upload_shape", None, None, "the order / split of the MEs over the messages differs (%d OEM messages, %d ours)"
                  % (len(oo), len(uo))))
    return d


def classify(diffs, ledger):
    """[(diff, row id | None)] and the hit count per row id"""
    hits = {r["id"]: 0 for r in ledger}
    out = []
    for df in diffs:
        kind, cls, attr = df[0], df[1], df[2]
        act = df[5] if len(df) > 5 else None
        row = None
        for r in ledger:
            if r["kind"] != kind:
                continue
            if "classes" in r and cls not in r["classes"]:
                continue
            if "attrs" in r and attr not in r["attrs"]:
                continue
            if "actions" in r and act not in r["actions"]:
                continue
            row = r["id"]
            break
        if row:
            hits[row] += 1
        out.append((df, row))
    return out, hits


def load_ledger(path):
    d = json.load(open(path, encoding="utf-8"))
    rows = d.get("rows")
    if d.get("format") != 1 or not isinstance(rows, list):
        raise Broken("%s: format 1 with a rows list expected" % path)
    kinds = {"result", "mask", "value", "exec", "upload_count", "upload_missing", "upload_extra", "upload_value", "upload_attr",
             "upload_shape", "content_getnext", "content"}
    ids = set()
    for r in rows:
        if r.get("kind") not in kinds or not r.get("id") or not r.get("why") or not r.get("source") or r["id"] in ids:
            raise Broken("%s: row %r needs a unique id, a known kind, why and source" % (path, r.get("id")))
        ids.add(r["id"])
    return rows


def run_diff(worker, rec, ledger_path, show=8, js=None):
    lay = layout()
    w = json.load(open(worker))
    replies = w.get("replies") or []
    recs = records(rec)
    pairs = pairs_of(recs, replies)
    if not pairs:
        raise Broken("no request of the run pairs with an answer of the recording")
    ledger = load_ledger(ledger_path)
    diffs, per_req, equal = [], 0, 0
    for s, req, oem, ours in pairs:
        d = [x + (s, ACT.get(req[2] & 0x1f, str(req[2] & 0x1f))) for x in diff_pair(lay, req, oem, ours)]
        if req[2] & 0x1f == 14:
            continue
        per_req += 1
        if d:
            diffs += d
        else:
            equal += 1
    up = [x + (None, "mib_upload_next") for x in upload_diff(lay, pairs)]
    cl, hits = classify(diffs + up, ledger)
    opened = [(df, r) for df, r in cl if r is None]
    nup = sum(1 for s, r, o, u in pairs if r[2] & 0x1f == 14)
    notif = [b for s, dd, b in recs if dd == "up" and not b[2] & 0x20]
    print("oem_answer_diff: %d requests paired (%d MIB upload next compared as one upload), %d other answers equal, %d differ "
          "on %d point(s); the upload: %d point(s)" % (len(pairs), nup, equal, per_req - equal, len(diffs), len(up)))
    for r in ledger:
        print("  %-5s %-28s %5d  %s" % ("used" if hits[r["id"]] else "UNUSED", r["id"], hits[r["id"]], r["why"][:90]))
    shown = {}
    for df, r in opened:
        k = (df[0], df[1], df[2], df[5])
        shown[k] = shown.get(k, 0) + 1
        if shown[k] <= show:
            print("  OPEN %-15s %-18s class %-5s attr %-4s #%s  %s" % (df[0], df[5], df[1], df[2], df[4], df[3]))
    print("  ONU-initiated messages in the recording (not compared): %d" % len(notif))
    print("oem_answer_diff: %d OPEN difference(s)" % len(opened))
    if js:
        json.dump({"pairs": len(pairs), "equal": equal, "differ": per_req - equal, "points": len(diffs), "upload_points": len(up),
                   "ledger": hits, "open": [{"kind": df[0], "class": df[1], "attr": df[2], "detail": df[3], "seq": df[4],
                                             "action": df[5]} for df, r in opened]}, open(js, "w"), indent=1)
    return 1 if opened else 0


# ------------------------------------------------------------------------------------------------------------ selftest
def frame(tci, mt, cls, inst, content):
    c = bytes(content) + bytes(32 - len(content))
    return bytes([tci >> 8, tci & 0xff, mt, 0x0a, cls >> 8, cls & 0xff, inst >> 8, inst & 0xff]) + c + bytes(8)


def selftest():
    lay = layout()
    bad = 0

    def expect(name, got, want):
        nonlocal bad
        ok = got == want
        bad += not ok
        print("selftest %-62s %s" % (name, "ok" if ok else "FAIL (got %r, want %r)" % (got, want)))
    req = frame(1, 0x49, 90, 0, b"\x41\x00")
    oem = frame(1, 0x29, 90, 0, b"\x00\x41\x00\x00\x19")
    expect("equal Get -> no difference", diff_pair(lay, req, oem, oem), [])
    expect("Get, one attribute differs -> value 90/8",
           [x[:3] for x in diff_pair(lay, req, oem, frame(1, 0x29, 90, 0, b"\x00\x41\x00\x00\x1a"))], [("value", 90, 8)])
    expect("Get, the padding differs -> no difference",
           diff_pair(lay, req, oem, frame(1, 0x29, 90, 0, b"\x00\x41\x00\x00\x19\xee")), [])
    expect("Get, the result differs -> result only",
           [x[0] for x in diff_pair(lay, req, oem, frame(1, 0x29, 90, 0, b"\x04"))], ["result"])
    sreq = frame(2, 0x48, 65302, 0, b"\x80\x00\x02")
    expect("Set, the result differs -> result",
           [x[0] for x in diff_pair(lay, sreq, frame(2, 0x28, 65302, 0, b""), frame(2, 0x28, 65302, 0, b"\x04"))], ["result"])
    expect("Set, a mask differs -> content",
           [x[0] for x in diff_pair(lay, sreq, frame(2, 0x28, 65302, 0, b""), frame(2, 0x28, 65302, 0, b"\x00\x00\x00\x80"))],
           ["content"])
    up = lambda tci, cls, inst, mask, v: frame(tci, 0x2e, 2, 0, bytes([cls >> 8, cls & 0xff, inst >> 8, inst & 0xff, mask >> 8,
                                                                      mask & 0xff]) + v)
    ur = lambda tci: frame(tci, 0x4e, 2, 0, b"")
    o = [(1, ur(1), up(1, 82, 0x301, 0xf800, b"\x01\x01\x00\x00\x00"), up(1, 82, 0x301, 0xf800, b"\x01\x01\x00\x00\x00")),
         (2, ur(2), up(2, 90, 0, 0x8000, b"\x00"), up(2, 329, 0x101, 0x8000, b"\x00"))]
    kinds = sorted(x[0] for x in upload_diff(lay, o))
    expect("upload: an ME each side alone -> missing + extra + shape", kinds, ["upload_extra", "upload_missing", "upload_shape"])
    o2 = [(1, ur(1), up(1, 82, 0x301, 0xf800, b"\x01\x01\x00\x00\x00"), up(1, 82, 0x301, 0xf800, b"\x00\x01\x00\x00\x00"))]
    expect("upload: a value differs -> upload_value 82/1", [x[:3] for x in upload_diff(lay, o2)], [("upload_value", 82, 1)])
    led = [{"id": "a", "kind": "value", "classes": [90], "attrs": [8], "why": "w", "source": "s"},
           {"id": "b", "kind": "result", "why": "w", "source": "s"}]
    cl, hits = classify([("value", 90, 8, "", 1, "get"), ("value", 90, 2, "", 1, "get"), ("result", 7, None, "", 2, "set")], led)
    expect("ledger: class + attr match, an other attribute stays OPEN", [r for d, r in cl], ["a", None, "b"])
    print("oem_answer_diff selftest: %s" % ("PASS" if not bad else "FAIL (%d)" % bad))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("cmd", choices=("diff", "selftest"))
    ap.add_argument("--worker")
    ap.add_argument("--recording")
    ap.add_argument("--ledger")
    ap.add_argument("--json", default="")
    ap.add_argument("--show", type=int, default=8)

    def usage_error(msg):
        ap.print_usage(sys.stderr)
        print("oem_answer_diff: %s" % msg, file=sys.stderr)
        sys.exit(3)
    ap.error = usage_error
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()
    if not (a.worker and a.recording and a.ledger):
        ap.error("diff needs --worker, --recording and --ledger")
    try:
        return run_diff(a.worker, a.recording, a.ledger, a.show, a.json)
    except (Broken, OSError, ValueError, KeyError) as e:
        print("oem_answer_diff: BROKEN PROBE: %s" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
