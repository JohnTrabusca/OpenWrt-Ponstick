#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""oem_answer_diff.py - TASKS #687 / #672 requirement (1) (W1064): OUR omcid's answers against the OEM ONT's OWN answers to the
same OLT session. The golden is not a run of ours: it is the operator's own ONT, recorded (an ONT's raw OMCI capture turned into
a recording by pcap2rec.py — W1062: MEO's FGW6 on a PTIN OLT). corpus_run.py replays the recording's downstream frames into our
omcid; this tool pairs every request with the OEM's answer (by TCI) and ours (the run's worker.json `replies`), and names each
difference, attribute by attribute — then classifies it against a LEDGER of the differences we accept, each with its reason and
source. "From the OLT point of view there should be no distinction" (user, 2026-11-03): an unledgered difference is a defect.

    oem_answer_diff.py diff --worker WORK/worker.json --recording REC --ledger LEDGER.json [--tx TXLOG] [--json OUT] [--show N]
    oem_answer_diff.py selftest                           the classifier's mutants (synthetic frames, no run), < 1 s

WHAT IS COMPARED (per request, by message type):
  Get                 the result, the attribute mask, each attribute's value (sizes: omcid's descriptor table src/omcid/me_desc +
                      the persona library's classes — src/presets/ merged by lib_dist.merge() (W1189 §1.2), the run's own persona first
                      (worker.json `persona`; none recorded: the FGW6's); the padding past the attributes is not compared —
                      an OEM's may be uninitialised memory, W1062 §4.1); the optional / execution masks
  MIB upload          the command count
  MIB upload next     NOT per index: both uploads are rebuilt into {(class, instance): {attribute: value}} and compared as SETS —
                      an ME one side uploads and the other not (upload_missing / upload_extra), an attribute value that differs
                      (upload_value), an attribute only one side uploads (upload_attr); the order and the split of an ME over
                      several messages are reported once (upload_shape), never per message
  Get next            the 29 table bytes (content_getnext)
  anything else       the whole content (result + masks; content)
  ONU-INITIATED (W1159, TASKS #736): every message the OEM sent unasked (the recording's upstream frames with AR and AK clear:
                      Alarm 16, AVC 17, Test result 27) against OURS (the run's omci_tx.log beside worker.json - every frame our
                      omcid sent - or --tx): a Test result pairs by its TCI (the Test's), any other by (type, class, instance) in
                      order of occurrence. A Test result's readings (type + 2-byte value, ANI-G / ONU-G) are compared as a LIST
                      of types (test_layout) and value by value (test_value, attr = the reading's type); an Alarm's bitmap
                      (bytes 8-35; its sequence number is not compared) and an AVC's mask + values: notify_content; one the OEM
                      sent and we did not: notify_missing; one we sent and the OEM did not: notify_extra
A LEDGER row: {"id", "kind": result|mask|value|exec|upload_count|upload_missing|upload_extra|upload_value|upload_attr|
upload_shape|content_getnext|content|test_layout|test_value|notify_content|notify_missing|notify_extra, "classes": [..] (absent =
any), "attrs": [..] (absent = any), "actions": [..] (absent = any; an ONU-initiated difference's action is test_result, alarm or
avc), "seqs": [..] (absent = any; W1204: the recording's sequence numbers of the requests the row covers — two causes of one
kind on one class, e.g. a MIB data sync read before a worker ran and one read after a log lost writes, each pinned to its own
requests; never on an upload_* kind, whose points belong to no one request), "why", "source"}; a difference takes the FIRST row
that matches. A row nothing matched is printed UNUSED.
Exit: 0 every difference ledgered · 1 an OPEN difference · 2 BROKEN PROBE (no request paired, a reply missing, an input
unreadable) · 3 usage. LIMITS: the run's fake driver answers every measured value (PM counters, optical levels, the unit's own
serial / MAC are this unit's) — those differences are ledgered by class, never zeroed; the OEM's upstream MICs are zero in a
pcap2rec recording (W1062 §0) and the MIC is not compared; an ONU-initiated message our replay could not have sent (an alarm of a
state the fake driver does not model: a LAN link, an RF receiver) is a difference like any other - ledgered by its reason; a run
whose OEM recording holds ONU-initiated messages and that has no tx log is a BROKEN PROBE (nothing to compare them with)."""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", "..", "src", "omcid"))
RAW = re.compile(r"^(\d+) (\d+) (up|down) (\d+) 0x[0-9a-f]{2} ([0-9a-f]{96})(?: \[secret\])?$")
NOTIFY = {16: "alarm", 17: "avc", 27: "test_result"}
ACT = {4: "create", 6: "delete", 8: "set", 9: "get", 11: "get_all_alarms", 12: "get_all_alarms_next", 13: "mib_upload",
       14: "mib_upload_next", 15: "mib_reset", 18: "test", 24: "sync_time", 25: "reboot", 26: "get_next", 28: "get_current",
       29: "set_table"}


class Broken(Exception):
    pass


def layout(persona="fgw6"):
    """{class: {attr: size}} from omcid's descriptor tables and the persona library's classes (W1189: lib_dist.merge()) — the OEM's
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
    sys.path.insert(0, os.path.join(SRC, "..", "presets"))
    import lib_dist                                  # W1189 §1.2: the fragments, merged with their provenance
    lib = lib_dist.merge()
    # W1159: a persona with quirk dyn_pwr_later presents ME 336 in its later layout (omcid_me_equip.c omcid_dyn_pwr_later)
    me = [p for p in lib.get("devices", []) if p.get("name") == persona]
    if me and "dyn_pwr_later" in (me[0].get("quirks") or []):
        for c, v in (later.get("a4") or {}).items():
            lay[int(c)] = {a["n"]: a["size"] for a in v["attrs"]}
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
    if req[3] == 0x0B:
        # W1159: an EXTENDED exchange - each answer's content by its own length (bytes 8-9; a raw line holds the first 38 of
        # it): the length is part of the answer, the bytes past it (the MIC, a line's padding) are not
        lo, lu = oem[8] << 8 | oem[9], ours[8] << 8 | ours[9]
        co, cu = oem[10:10 + lo], ours[10:10 + lu]
        if not co or not cu or co[0] != cu[0]:
            return [("result", cls, None, "%s vs %s" % (co[:1].hex(), cu[:1].hex()))]
        if act == 9:
            if co[1:7] != cu[1:7]:
                d.append(("mask", cls, None, "%s vs %s" % (co[1:7].hex(), cu[1:7].hex())))
            mo = co[1] << 8 | co[2] if len(co) >= 3 else 0
            if co[1:3] == cu[1:3]:
                ao, au = dict(split_attrs(lay, cls, mo, co[7:])), dict(split_attrs(lay, cls, mo, cu[7:]))
                for n in sorted(set(ao) & set(au)):
                    if ao[n] is None or au[n] is None:
                        if co[7:] != cu[7:]:
                            d.append(("value", cls, n, "attribute %d: size unknown, the bytes differ" % n))
                        break
                    if ao[n] != au[n]:
                        d.append(("value", cls, n, "attribute %d: %s vs %s" % (n, ao[n].hex(), au[n].hex())))
        elif act != 14 and (lo != lu or co != cu):
            d.append(("content", cls, None, "length %d %s vs length %d %s" % (lo, co[:8].hex(), lu, cu[:8].hex())))
        return d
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


def readings(c):
    """[(type, value)] of a Test result's content (type 0 ends the list)"""
    out = []
    for o in range(0, len(c) - 2, 3):
        if not c[o]:
            break
        out.append((c[o], c[o + 1] << 8 | c[o + 2]))
    return out


def tx_frames(path):
    """our omcid's sent frames in order (omci_tx.log: "k hex" per line)"""
    out = []
    for l in open(path, encoding="utf-8", errors="replace"):
        p = l.split()
        if len(p) == 2 and re.fullmatch(r"[0-9a-f]+", p[1]) and len(p[1]) >= 16:
            out.append(bytes.fromhex(p[1]))
    return out


def notify_diff(oem, ours):
    """the ONU-initiated messages, OEM (the recording's) vs ours: [(kind, class, attr, detail, seq, action)]"""
    def key(b):
        return b[2] & 0x1f, b[4] << 8 | b[5], b[6] << 8 | b[7]

    def content(b):
        return b[10:10 + (b[8] << 8 | b[9])] if b[3] == 0x0B else b[8:40]
    d, used = [], set()
    ours_by_tci = {}
    for i, b in enumerate(ours):
        if key(b)[0] == 27:
            ours_by_tci.setdefault(b[0] << 8 | b[1], []).append(i)
    nth = {}
    for s, b in oem:
        mt, cls, inst = key(b)
        act = NOTIFY.get(mt, str(mt))
        if mt == 27:
            cand = [i for i in ours_by_tci.get(b[0] << 8 | b[1], []) if i not in used and key(ours[i]) == key(b)]
        else:
            k = nth.get((mt, cls, inst), 0)
            nth[(mt, cls, inst)] = k + 1
            same = [i for i, u in enumerate(ours) if key(u) == (mt, cls, inst)]
            cand = [same[k]] if k < len(same) else []
        if not cand:
            d.append(("notify_missing", cls, None, "%s class %d 0x%04x: the OEM sent it, we did not" % (act, cls, inst), s, act))
            continue
        u = ours[cand[0]]
        used.add(cand[0])
        co, cu = content(b), content(u)
        if mt == 27 and cls in (256, 263):
            ro, ru = readings(co), readings(cu)
            if [t for t, v in ro] != [t for t, v in ru]:
                d.append(("test_layout", cls, None, "readings %s vs %s" % ([t for t, v in ro], [t for t, v in ru]), s, act))
            else:
                for (t, vo), (_t, vu) in zip(ro, ru):
                    if vo != vu:
                        d.append(("test_value", cls, t, "type %d: 0x%04x vs 0x%04x" % (t, vo, vu), s, act))
        elif mt == 16:
            if co[:28] != cu[:28]:
                d.append(("notify_content", cls, None, "alarm bitmap %s vs %s" % (co[:28].hex(), cu[:28].hex()), s, act))
        elif co != cu:
            d.append(("notify_content", cls, None, "%s vs %s" % (co[:8].hex(), cu[:8].hex()), s, act))
    for i, u in enumerate(ours):
        mt, cls, inst = key(u)
        if i not in used:
            d.append(("notify_extra", cls, None, "%s class %d 0x%04x: we sent it, the OEM did not" %
                      (NOTIFY.get(mt, str(mt)), cls, inst), None, NOTIFY.get(mt, str(mt))))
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
            if "seqs" in r and (len(df) < 5 or df[4] not in r["seqs"]):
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
             "upload_shape", "content_getnext", "content", "test_layout", "test_value", "notify_content", "notify_missing",
             "notify_extra"}
    ids = set()
    for r in rows:
        if r.get("kind") not in kinds or not r.get("id") or not r.get("why") or not r.get("source") or r["id"] in ids:
            raise Broken("%s: row %r needs a unique id, a known kind, why and source" % (path, r.get("id")))
        if "seqs" in r and (not isinstance(r["seqs"], list) or not r["seqs"] or
                            not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in r["seqs"]) or
                            r["kind"].startswith("upload_")):
            raise Broken("%s: row %r: seqs is a non-empty list of the recording's sequence numbers, on a kind of one request "
                         "(never upload_*)" % (path, r["id"]))
        ids.add(r["id"])
    return rows


def run_diff(worker, rec, ledger_path, show=8, js=None, tx=None):
    w = json.load(open(worker))
    # the classes laid out by the persona the run answered as (worker.json `persona`, corpus_run's record of omcid.json) — W1171:
    # the G-010G-R's 65296 is not the FGW6's (attribute 10: 12 bytes, not 24); no persona recorded = the FGW6's first, as before
    lay = layout(((w.get("persona") or {}).get("name")) or "fgw6")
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
    notif = [(s, b) for s, dd, b in recs if dd == "up" and not b[2] & 0x60]
    tx = tx or os.path.join(os.path.dirname(os.path.abspath(worker)), "ours", "out", "omci_tx.log")
    if os.path.isfile(tx):
        ours_n = [b for b in tx_frames(tx) if not b[2] & 0x60]
    elif notif:
        raise Broken("the recording holds %d ONU-initiated message(s) and there is no tx log to compare them with (%s)" %
                     (len(notif), tx))
    else:
        ours_n = []
    nd = notify_diff(notif, ours_n)
    cl, hits = classify(diffs + up + nd, ledger)
    opened = [(df, r) for df, r in cl if r is None]
    nup = sum(1 for s, r, o, u in pairs if r[2] & 0x1f == 14)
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
    print("  ONU-initiated messages: the OEM's %d, ours %d, %d difference(s)" % (len(notif), len(ours_n), len(nd)))
    print("oem_answer_diff: %d OPEN difference(s)" % len(opened))
    if js:
        json.dump({"pairs": len(pairs), "equal": equal, "differ": per_req - equal, "points": len(diffs), "upload_points": len(up),
                   "notify": {"oem": len(notif), "ours": len(ours_n), "points": len(nd)},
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
    # W1204: a row pinned to requests (`seqs`) covers those requests only; the next row (or OPEN) takes the others
    led2 = [{"id": "lag", "kind": "value", "classes": [2], "attrs": [1], "seqs": [617], "why": "w", "source": "s"},
            {"id": "loss", "kind": "value", "classes": [2], "attrs": [1], "seqs": [900, 901], "why": "w", "source": "s"}]
    cl2, _h2 = classify([("value", 2, 1, "", 617, "get"), ("value", 2, 1, "", 901, "get"), ("value", 2, 1, "", 700, "get")],
                        led2)
    expect("ledger: seqs pin a row to its requests, another request of the kind stays OPEN", [r for d, r in cl2],
           ["lag", "loss", None])
    import shutil, tempfile
    tmpd = tempfile.mkdtemp(prefix="oad_")
    bad_led = os.path.join(tmpd, "l.json")
    refused = []
    for row in ({"seqs": []}, {"seqs": ["617"]}, {"seqs": [1], "kind": "upload_value"}):
        with open(bad_led, "w") as f:
            json.dump({"format": 1, "rows": [dict({"id": "x", "kind": "value", "why": "w", "source": "s"}, **row)]}, f)
        try:
            load_ledger(bad_led)
            refused.append(False)
        except Broken:
            refused.append(True)
    shutil.rmtree(tmpd, ignore_errors=True)
    expect("ledger: seqs empty, not numbers, or on an upload kind -> refused", refused, [True, True, True])
    # W1159: an extended exchange compares each answer by its own content length (not the MIC / padding past it)
    xreq = bytes([0, 9, 0x44, 0x0b, 0x01, 0x24, 0x01, 0x01, 0, 2, 0, 0x13]) + bytes(36)
    xo = bytes([0, 9, 0x24, 0x0b, 0x01, 0x24, 0x01, 0x01, 0, 3, 4, 0, 0]) + b"\x12\x34\x56\x78" + bytes(31)
    expect("extended: the same answer, a MIC past it -> nothing",
           diff_pair(lay, xreq, xo, bytes([0, 9, 0x24, 0x0b, 0x01, 0x24, 0x01, 0x01, 0, 3, 4, 0, 0])), [])
    expect("extended: the OEM's result + execution mask vs ours result only -> content",
           [x[0] for x in diff_pair(lay, xreq, xo, bytes([0, 9, 0x24, 0x0b, 0x01, 0x24, 0x01, 0x01, 0, 1, 4]))], ["content"])
    # W1159: the ONU-initiated messages - a Test result by its TCI, an alarm by (type, class, instance) in order
    tr = lambda tci, rd: frame(tci, 0x1b, 263, 0x8001, b"".join(bytes([t, v >> 8, v & 0xff]) for t, v in rd))
    five = [(1, 0xa3), (3, 0x1318), (5, 0x424b), (9, 0x4394), (12, 0x22ae)]
    al = lambda seq, bm: frame(0, 0x10, 82, 0x301, bm + bytes(31 - len(bm)) + bytes([seq]))
    expect("notify: the same Test result -> nothing", notify_diff([(1, tr(7, five))], [tr(7, five)]), [])
    expect("notify: a sixth reading the OEM sends -> test_layout",
           [x[0] for x in notify_diff([(1, tr(7, five + [(7, 0x32c3)]))], [tr(7, five)])], ["test_layout"])
    expect("notify: a reading's value -> test_value on its type",
           [x[:3] for x in notify_diff([(1, tr(7, five))], [tr(7, [(1, 0xa4)] + five[1:])])], [("test_value", 263, 1)])
    expect("notify: a Test result of another TCI does not pair -> missing + extra",
           sorted(x[0] for x in notify_diff([(1, tr(7, five))], [tr(8, five)])), ["notify_extra", "notify_missing"])
    expect("notify: an alarm's sequence number is not compared, its bitmap is",
           [x[0] for x in notify_diff([(1, al(2, b"\x80")), (2, al(3, b"\x80"))], [al(9, b"\x80"), al(1, b"\x40")])],
           ["notify_content"])
    expect("notify: an alarm we never sent -> notify_missing, action alarm",
           [(x[0], x[5]) for x in notify_diff([(1, al(2, b"\x80"))], [])], [("notify_missing", "alarm")])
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
    ap.add_argument("--tx", default=None, help="our omcid's sent frames (default: ours/out/omci_tx.log beside --worker)")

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
        return run_diff(a.worker, a.recording, a.ledger, a.show, a.json, a.tx)
    except (Broken, OSError, ValueError, KeyError) as e:
        print("oem_answer_diff: BROKEN PROBE: %s" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
