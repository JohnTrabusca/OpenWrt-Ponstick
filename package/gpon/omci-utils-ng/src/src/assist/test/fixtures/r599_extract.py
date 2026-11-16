#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""r599_extract.py — writes fixtures/r599_<who>_<mode>.json from the SCRUBBED r599 tester documents (port_scoping/tester_logs/,
tester_report.py's output; no identity value survives the scrub): the documents assist_test.py's r599 scenarios diagnose.

Per case: `model` (the omci-ng model.json section the tick carries, when it carries one), `ngd_omci` (ngd.json's omci.me /
omci.mib / omci.last_errors, as that image wrote them; the test hands them to omci_stats.json), `trace` (the omci_trace TEXT lines of run-omci_trace turned into the JSON records
omci_trace --json prints: seq, clock_s, dir, type (G.988 number), class, inst, result), `source` (the files read).

usage: r599_extract.py [--logs DIR]     (re-run only when the tester documents change; the fixtures are committed)
"""
import argparse
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "../../../../.."))
LOGS = os.path.join(TOP, "port_scoping/tester_logs")
# (fixture name, tester_logs directory, the tick file carrying the documents)
CASES = [("r599_daniil_pptp", "2026-10-01_r599_tester2_pptp", "0240.scrubbed.txt"),
         ("r599_daniil_veip", "2026-10-01_r599_tester2_veip", "0240.scrubbed.txt"),
         ("r599_wacke_veip", "2026-10-01_r599_wacke_veip", "0264.scrubbed.txt")]
ACTIONS = {"Create": 4, "Delete": 6, "Set": 8, "Get": 9, "Get all alarms": 11, "Get all alarms next": 12, "MIB upload": 13,
           "MIB upload next": 14, "MIB reset": 15, "Alarm": 16, "Attribute value change": 17, "Test": 18,
           "Synchronize time": 24, "Reboot": 25, "Get next": 26, "Test result": 27}
LINE = re.compile(r"^#(\d+) t=(\d+)s (up|down) \S+ tci=0x[0-9a-f]+ (.+?) (request|response|notification)?\s*class (\d+)"
                  r"(?: \([^)]*\))? inst 0x([0-9a-f]+)(?: result (\d+))?")
LINE_TR = re.compile(r"^#(\d+) t=(\d+)s (up|down) \S+ tci=0x[0-9a-f]+ (Test result) class (\d+)(?: \([^)]*\))? inst 0x([0-9a-f]+)")


def section(text, name):
    m = re.search(r"^===== omci-ng %s \(tool [^\n]*=====\n(\{.*)$" % re.escape(name), text, re.M)
    return json.loads(m.group(1)) if m else None


def trace_records(path):
    out = []
    for l in open(path, encoding="utf-8"):
        m = LINE.match(l)
        if m:
            seq, t, d, act, _kind, cls, inst, res = m.groups()
            act = act.strip()
            if act not in ACTIONS:
                continue
            r = {"seq": int(seq), "clock_s": int(t), "dir": d, "type": ACTIONS[act], "class": int(cls), "inst": int(inst, 16)}
            if res is not None:
                r["result"] = int(res)
            out.append(r)
            continue
        m = LINE_TR.match(l)
        if m:
            seq, t, d, _act, cls, inst = m.groups()
            out.append({"seq": int(seq), "clock_s": int(t), "dir": d, "type": 27, "class": int(cls), "inst": int(inst, 16)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", default=LOGS)
    a = ap.parse_args()
    for name, d, tick in CASES:
        text = open(os.path.join(a.logs, d, tick), encoding="utf-8").read()
        ngd = section(text, "ngd.json")["omci_ngd"]
        model = section(text, "model.json")
        recs = trace_records(os.path.join(a.logs, d, "run-omci_trace.scrubbed.txt"))
        doc = {"source": ["port_scoping/tester_logs/%s/%s" % (d, tick), "port_scoping/tester_logs/%s/run-omci_trace.scrubbed.txt" % d],
               "model": model,
               "ngd_omci": {k: ngd["omci"][k] for k in ("me", "mib", "last_errors")}, "trace": recs}
        p = os.path.join(HERE, name + ".json")
        with open(p, "w") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
            f.write("\n")
        print("%s: model %s, %d last_errors, %d trace records" % (p, "yes" if model else "no", len(ngd["omci"]["last_errors"]), len(recs)))


if __name__ == "__main__":
    main()
