#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""w943_extract.py — writes fixtures/w943_loops.json: the MIB-reset LOOPS assist_test.py's W943 scenarios diagnose (omci.reset_loop),
from SCRUBBED recordings and reports (tester_report.py's output; W942's scrubbed omci_trace texts — the serial replaced). Only
STRUCTURE is kept: per record seq, clock (s), direction, TCI, message type, class, instance, result, attribute mask — no attribute
value, so no identity value can survive (the check below refuses a fixture holding a string other than the case names / sources).

cases (each: `records` = [seq, clock_s, dir (0 down / 1 up), tci, type, class, inst, result|null, mask|null] — the newest LAST
records of the recording, a record repeated by the logger's overlapping dumps dropped by seq; `source`; and for a report
`counters` = the tick's omcid omci_stats.json {mib, last_errors, refused} (or ngd.json omci beside an older omci_ngd), `events`
= events.json {ploam_state, timeline}, `uptime_s` = the tick's clock):
  micallan_r4       W942 rec0: Micallan's Huawei OLT, Get 350 attribute 7 answered "unknown ME" (4) before every restart
  micallan_mock     W942 rec2: the same with 350 in "Mock ME classes" — answered 0 with no attribute, the same TCI sent 3x
  fs_r647           port_scoping/tester_logs/2026-10-12_fs_r647: the same OLT model, 4 -> restarts in bursts of resets
  micallan_counters Micallan's report 2026-10-27 (pon_report_20261027T034121Z): its tick's counters + timeline (no recording)
  micallan_1026     TASKS #697 (W1096): the corpus session tester_logs/2026-10-26_r660_micallan — its recording from just after
  micallan_1027     its first MIB reset to its last (3 restarts each); and tester_logs/2026-10-27_r660_micallan likewise

usage: w943_extract.py --rec DIR (W942's rec/, rec0 + rec2 .scrubbed.txt) --report DIR (Micallan's scrubbed report dir)
                       [--logs DIR] [--last N]     (re-run only when a source changes; the fixture is committed)
       w943_extract.py --corpus-only [--logs DIR]  (W1096: rewrite only the corpus cases micallan_1026 / micallan_1027 in the
                       committed fixture — W942's scrubbed rec/ is not kept, so the other cases stay as committed)
"""
import argparse
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "../../../../.."))
LOGS = os.path.join(TOP, "port_scoping/tester_logs")
ACT = {"Create": 4, "Delete": 6, "Set": 8, "Get": 9, "Get all alarms": 11, "Get all alarms next": 12, "MIB upload": 13,
       "MIB upload next": 14, "MIB reset": 15, "Alarm": 16, "Attribute value change": 17, "AVC": 17, "Test": 18,
       "Synchronize time": 24, "Reboot": 25, "Get next": 26, "Test result": 27, "Get current data": 28, "Set table": 29}
LINE = re.compile(r'^#(\d+) t=(\d+)s (up|down) \S+ tci=0x([0-9a-f]+) (.+?)(?: (?:request|response))? class (\d+)\b.*? inst 0x([0-9a-f]+)(.*)$')


def records(path, last):
    seen, out = set(), []
    for ln in open(path, encoding="utf-8", errors="replace"):
        m = LINE.match(ln.rstrip("\n"))
        if not m or m[5] not in ACT or int(m[1]) in seen:
            continue
        seen.add(int(m[1]))
        res = re.search(r' result (\d+) ', m[8] + " ")
        mask = re.search(r' mask 0x([0-9a-f]{4})', m[8])
        down = m[3] == "down"
        out.append([int(m[1]), int(m[2]), 0 if down else 1, int(m[4], 16), ACT[m[5]], int(m[6]), int(m[7], 16),
                    int(res[1]) if res else None, int(mask[1], 16) if (mask and down and ACT[m[5]] == 9) else None])
    out.sort(key=lambda r: r[0])
    return out[-last:]


def loop_cycles(path):
    """the records of a recording from just after its FIRST downstream MIB reset to its LAST one (a burst of back-to-back
    resets ends at the burst's last): the loop's whole restart cycles, each with its run-up"""
    recs = records(path, 10 ** 9)
    idx = [i for i, r in enumerate(recs) if r[2] == 0 and r[4] == 15]
    if len(idx) < 2:
        raise SystemExit("w943_extract: %s holds fewer than two MIB resets" % path)
    first = idx[0]
    while first + 1 < len(recs) and recs[first + 1][2] == 1:      # (its answer)
        first += 1
    return recs[first + 1:idx[-1] + 1]


CORPUS = {"micallan_1026": "2026-10-26_r660_micallan", "micallan_1027": "2026-10-27_r660_micallan"}


def corpus_cases(logs):
    return {k: {"source": "tester_logs/%s/run-omci_trace.scrubbed.txt" % d,
                "records": loop_cycles(os.path.join(logs, d, "run-omci_trace.scrubbed.txt"))} for k, d in CORPUS.items()}


def section(text, name):
    m = re.search(r"^===== omci-ng %s \(tool [^\n]*=====\n(\{.*)$" % re.escape(name), text, re.M)
    return json.loads(m.group(1)) if m else None


def counters_case(rdir):
    tick = sorted(f for f in os.listdir(rdir) if re.match(r"^\d{4}\.scrubbed\.txt$", f))
    for f in tick:
        t = open(os.path.join(rdir, f), encoding="utf-8", errors="replace").read()
        st, ev = section(t, "omci_stats.json"), section(t, "events.json")
        if st and ev:
            s = st["omci_stats"]
            e = ev["ngd_events"]
            return {"source": os.path.basename(os.path.normpath(rdir)) + "/" + f, "uptime_s": st["updated_s"],
                    "counters": {"mib": s["mib"], "last_errors": s["last_errors"], "refused": s.get("refused")},
                    "events": {"ploam_state": e["ploam_state"],
                               "timeline": [{k: x[k] for k in ("mono_ms", "state", "previous", "source")} for x in e["timeline"]]}}
    raise SystemExit("w943_extract: no tick with omci_stats.json + events.json in %s" % rdir)


def strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from strings(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rec")
    ap.add_argument("--report")
    ap.add_argument("--logs", default=LOGS)
    ap.add_argument("--last", type=int, default=1500)
    ap.add_argument("--corpus-only", action="store_true")
    a = ap.parse_args()
    out = os.path.join(HERE, "w943_loops.json")
    if a.corpus_only:
        fx = json.load(open(out))
        fx.update(corpus_cases(a.logs))
    else:
        if not a.rec or not a.report:
            ap.error("--rec and --report are required (or --corpus-only)")
        fx = {
            "micallan_r4": {"source": "W942 rec0.scrubbed.txt", "records": records(os.path.join(a.rec, "rec0.scrubbed.txt"), a.last)},
            "micallan_mock": {"source": "W942 rec2.scrubbed.txt", "records": records(os.path.join(a.rec, "rec2.scrubbed.txt"), a.last)},
            "fs_r647": {"source": "tester_logs/2026-10-12_fs_r647/run-omci_trace.scrubbed.txt",
                        "records": records(os.path.join(a.logs, "2026-10-12_fs_r647/run-omci_trace.scrubbed.txt"), a.last)},
            "micallan_counters": counters_case(a.report)}
        fx.update(corpus_cases(a.logs))
    # no identity value: the only strings are keys, the case sources, the PLOAM timeline's sources and the refusal directions
    allowed = re.compile(r"^[a-z_0-9]+$|^W942 rec\d\.scrubbed\.txt$|^tester_logs/[\w./-]+$|^pon_report_\w+-\w+/\d{4}\.scrubbed\.txt$")
    bad = sorted(set(s for s in strings(fx) if not allowed.match(s)))
    if bad:
        raise SystemExit("w943_extract: refusing a fixture with free strings %r" % bad[:10])
    with open(out, "w") as f:
        f.write("{\n" + ",\n".join(json.dumps(k) + ": " + json.dumps(v, separators=(",", ":")) for k, v in fx.items()) + "\n}\n")
    print("w943_extract: wrote %s (%s)" % (out, ", ".join("%s %d records" % (k, len(v.get("records", []))) for k, v in fx.items())))


if __name__ == "__main__":
    main()
