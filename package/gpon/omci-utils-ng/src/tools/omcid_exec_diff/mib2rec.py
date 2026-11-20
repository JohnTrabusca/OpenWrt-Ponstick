#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""mib2rec.py - TASKS #375 harness phase 3: a provisioned MIB (omci-ng mib.json) -> the OLT session that built it, as an
omci_trace TEXT recording, so omcid_exec_diff.py can aim both daemons at a real OLT's END STATE (`--from-mib`).

    mib2rec.py <mib.json | run-mib.scrubbed.txt> <OUT.txt> [--trace-dec src/trace/trace_dec.c] [--all-sessions]

SOURCE (DATA): omci-ng `mib.json` (`omci_mib --json`, src/mib/mib.uc) keeps, per ME, the HISTORY of the OLT's requests on
it that the recording ring held when the document was built (seq, t, type, result, mask, the decoder's attribute texts),
and `refused` = the requests on MEs that do not exist (a failed Create). Sorted by seq, those requests ARE the session; the
values the text does not hold (every Create's set-by-create attributes, the Set values of the classes the trace decoder
does not lay out) come from the same document's attribute bytes when omci_encode.py encodes the recording with it as the
snapshot - the encoder's validity rule decides, per value, whether the end state is the value that request wrote (SNAP) or
a later one (STALE).

THE SESSION: from the ring's last MIB reset (`recording.reset_seq`; the document's state is that session's) to its last
record; a synthetic `MIB reset` request opens it (seq = reset_seq, as the ring recorded it). Each request becomes a header
line + its attribute lines (history's texts, verbatim) and a response line with the recorded result (and, for a Get, its
mask) at seq + 1. TCIs are synthetic (0x0100 + n). Kept: Create, Set, Delete, Get, Get current data, Get all alarms,
Synchronize time, Test (types the encoder lays out); a Get's answer keeps history's `reply` values and its
`changed` flag (a lib_hook rule rewrote it: "[changed by a rule: as sent]"); the MIB upload rows of history are left out (the upload is not part of
the provisioning; the document holds only the uploaded MEs' rows, not the session's upload requests).

LIMITS: the ring holds 1023 records - a document built long after provisioning has no history (then nothing is
synthesized: rc 2). History is per ME and capped (`history_total` > len(history) on a busy ME): a capped ME's older requests
are missing (counted in the output header). A request's order relative to others is the ring's seq order (DATA).
Get-next / MIB upload sequences are not reconstructed. The output holds the unit's identity values: write it into a work
directory, never the repository.
rc 0 written, 2 nothing to synthesize / unreadable input."""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
KEEP = {"Create", "Set", "Delete", "Get", "Get current data", "Get all alarms", "Synchronize time", "Test"}
RESULT = ["success", "processing error", "not supported", "parameter error", "unknown ME", "unknown ME instance",
          "device busy", "instance exists", None, "attribute(s) failed or unknown"]


def class_names(trace_dec):
    src = open(trace_dec, encoding="utf-8").read()
    blk = src[src.index("class_names[] = {"):]
    blk = blk[:blk.index("};")]
    return {int(c): n for c, n in re.findall(r'\{\s*(\d+),\s*"([^"]*)"\s*\}', blk)}


def load_mib(path):
    """the mib section of an omci_mib --json document, or of the LAST mib.json line of a pon_watch run-mib file"""
    txt = open(path, encoding="utf-8", errors="replace").read()
    try:
        d = json.loads(txt)
        return d.get("mib", d)
    except ValueError:
        pass
    last = None
    for l in txt.splitlines():
        if l.startswith("{") and re.search(r'"tool": *"mib"', l[:80]):
            last = json.loads(l)["mib"]
    return last


def synth(mib, names, all_sessions=False):
    rec = mib.get("recording") or {}
    reset = rec.get("reset_seq")
    reqs, capped = [], 0
    for me in mib.get("mes", []):
        if me.get("history_total", 0) > len(me.get("history") or []):
            capped += 1
        for h in me.get("history") or []:
            if h.get("from") == "olt" and h.get("type") in KEEP:
                reqs.append((h["seq"], h.get("t", 0), h["type"], me["class"], me["inst"], h.get("mask"), h.get("result"),
                             h.get("attrs") or [], h.get("reply") or [], bool(h.get("changed"))))
    for r in mib.get("refused") or []:
        if r.get("type") in KEEP:
            for s in sorted({r["first_seq"], r["last_seq"]}):
                reqs.append((s, r.get("last_t", 0), r["type"], r["class"], r["inst"], r.get("mask"), r.get("result"), [], [],
                             False))
    if reset and not all_sessions:
        reqs = [x for x in reqs if x[0] > reset]
    reqs.sort(key=lambda x: x[0])
    seen, uniq = set(), []
    for x in reqs:                       # a request kept twice (history + refused) stays once
        if x[0] not in seen:
            seen.add(x[0])
            uniq.append(x)
    return reset, uniq, capped


def attr_text(a):
    """an attribute line's value: the decoder's text, or — for a value the personal-data stripper removed (a no-consent report:
    history keeps only {n, class}, e.g. ME 7's version in a Get answer) — the recording's own scrub marker, which omci_encode.py
    substitutes (SUBST) like any other scrubbed value (W961: sudo_a 10-25, 51 such attributes, a KeyError until then); a value
    tester_report.py replaced by a placeholder is a scrubbed value too"""
    if "text" not in a:
        return "= [masked: stripped, class %s]" % a.get("class", "?")   # ATTR_TXT: "attr N[ name] = value"
    if re.fullmatch(r"<[^<>]{1,40}>", a["text"].strip()):    # tester_report.py's scrub placeholder (<blanked>, <ip-2>, ...)
        return "= [masked: scrubbed %s]" % a["text"].strip()  # (sudo_b 10-26: a PROOF FAIL in the encoder until then)
    return a["text"]


def cname(names, c):
    return " (%s)" % names[c] if c in names else ""


def write(mib, reqs, reset, capped, names, out, source):
    lines = ["# mib2rec: the OLT session rebuilt from %s's history (%d requests after MIB reset #%s; %d ME(s) with a "
             "capped history)" % (os.path.basename(source), len(reqs), reset, capped),
             "# omci_trace: %d record(s) shown (synthetic, mib2rec.py)" % (2 * len(reqs) + 2)]
    tci = 0x0100
    t0 = reqs[0][1] if reqs else 0
    if reset:
        lines.append("#%d t=%ds down OLT>ONU tci=0x%04x MIB reset request class 2%s inst 0x0000" % (reset, t0, tci, cname(names, 2)))
        lines.append("#%d t=%ds up ONU>OLT tci=0x%04x MIB reset response class 2%s inst 0x0000 result 0 (success)"
                     % (reset + 1, t0, tci, cname(names, 2)))
        tci += 1
    for seq, t, typ, c, i, mask, res, attrs, reply, changed in reqs:
        mk = " mask 0x%04x" % mask if mask is not None and typ in ("Set", "Get", "Get current data") else ""
        lines.append("#%d t=%ds down OLT>ONU tci=0x%04x %s request class %d%s inst 0x%04x%s" % (seq, t, tci, typ, c,
                     cname(names, c), i, mk))
        if typ == "Set":
            for a in attrs:
                lines.append("      attr %d %s" % (a["n"], attr_text(a)))
        if res is not None:
            rn = RESULT[res] if res < len(RESULT) and RESULT[res] else None
            gm = mk if typ == "Get" else ""
            lines.append("#%d t=%ds up ONU>OLT tci=0x%04x %s response class %d%s inst 0x%04x result %d%s%s%s" % (
                seq + 1, t, tci, typ, c, cname(names, c), i, res, " (%s)" % rn if rn else "", gm,
                " [changed by a rule: as sent]" if changed else ""))
            for a in reply:                 # a Get's answer values, as history recorded them (the decoder's texts)
                lines.append("      attr %d %s" % (a["n"], attr_text(a)))
        tci = 0x0100 + ((tci - 0x0100 + 1) % 0xfe00)
    open(out, "w").write("\n".join(lines) + "\n")
    return len(reqs)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mib")
    ap.add_argument("out")
    ap.add_argument("--trace-dec", default=os.path.join(HERE, "..", "..", "src", "trace", "trace_dec.c"))
    ap.add_argument("--all-sessions", action="store_true", help="also the requests before the ring's last MIB reset")
    a = ap.parse_args(argv)
    try:
        mib = load_mib(a.mib)
    except (OSError, ValueError) as e:
        print("mib2rec: BROKEN PROBE: cannot read %s (%s)" % (a.mib, e))
        return 2
    if not mib:
        print("mib2rec: BROKEN PROBE: no mib.json document in %s" % a.mib)
        return 2
    reset, reqs, capped = synth(mib, None, a.all_sessions)
    if not reqs:
        print("mib2rec: BROKEN PROBE: %s holds no OLT request history (the ring had lost the provisioning)" % a.mib)
        return 2
    n = write(mib, reqs, reset, capped, class_names(a.trace_dec), a.out, a.mib)
    print("mib2rec: %d requests after MIB reset #%s written to %s (%d ME(s) with a capped history)" % (n, reset, a.out, capped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
