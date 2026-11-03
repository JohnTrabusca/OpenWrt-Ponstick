#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""fw_corpus — run the frame walk over every vlan_hw read-back in the tester corpus and cross-check each walk against the same
tick file's counters (fw_counters). Writes OUT/<report>__<tick>.txt (the walk's text) and .json, and OUT/SUMMARY.md.

usage: fw_corpus.py --list FILE_OF_PATHS --root REPO --out DIR [--expect-dir DIR]
  --expect-dir: DIR/<report>__<tick>.json, when present, is the walk's --expect (the working-line labels)
exit 0 every walk ran and no expectation failed · 1 an expectation failed · 2 a walk was a BROKEN PROBE
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_input  # noqa: E402
import frame_walk  # noqa: E402
import fw_counters  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect-dir")
    ap.add_argument("--hyp-scan", action="store_true",
                    help="also walk the corpus with each hypothesis at its ALTERNATIVE and count counter disagreements")
    a = ap.parse_args()
    scan = {h: [0, 0] for h, v in frame_walk.HYP.items() if v[3]} if a.hyp_scan else {}
    os.makedirs(a.out, exist_ok=True)
    rows, rc = [], 0
    disagree = []
    for rel in open(a.list).read().split():
        path = os.path.join(a.root, rel)
        rep = rel.split("/")[-2]
        tick = os.path.basename(rel).split(".")[0]
        name = "%s__%s" % (rep, tick)
        try:
            st = fw_input.normalise(fw_input.load(path))
            res = frame_walk.run(st)
        except fw_input.InputError as e:
            rows.append((name, "BROKEN", str(e), "", "", ""))
            rc = max(rc, 2)
            continue
        fails = []
        ef = os.path.join(a.expect_dir, name + ".json") if a.expect_dir else None
        if ef and os.path.exists(ef):
            fails = frame_walk.check_expect(res, json.load(open(ef)))
            res["expect"] = {"file": os.path.basename(ef), "failed": fails}
            if fails:
                rc = max(rc, 1)
        ctr = fw_counters.check(res, fw_input.counters(path), st)
        res["counter_checks"] = ctr
        open(os.path.join(a.out, name + ".json"), "w").write(json.dumps(res, sort_keys=True))
        txt = frame_walk.text(res)
        txt += "\nCOUNTER CHECKS (independent: the tick file's counters, never a model input)\n"
        for r in ctr:
            txt += "  %-9s %-16s %-8s observed %s | model: %s\n" % (r["check"], r["at"], r["verdict"], r["observed"],
                                                                     r["predicted"])
        if ef and os.path.exists(ef):
            txt += "EXPECT %s: %s\n" % (os.path.basename(ef), "PASS" if not fails else "FAIL " + "; ".join(fails))
        open(os.path.join(a.out, name + ".txt"), "w").write(txt)
        for h in scan:
            r2 = frame_walk.run(st, base=frame_walk.sem_alt(h), sensitivity=False)
            c2 = fw_counters.check(r2, fw_input.counters(path), st)
            scan[h][0] += sum(1 for r in c2 if r["verdict"] == "DISAGREE")
            scan[h][1] += sum(1 for r in c2 if r["verdict"] == "ok")
        n_ok = sum(1 for r in ctr if r["verdict"] == "ok")
        n_dis = [r for r in ctr if r["verdict"] == "DISAGREE"]
        disagree += [(name, r) for r in n_dis]
        fids = sorted({f["id"] for f in res["findings"]})
        if res["broken"]:
            rc = max(rc, 2)
        rows.append((name, "BROKEN" if res["broken"] else "ok", ",".join(fids) or "-", "%d ok / %d disagree" % (n_ok, len(n_dis)),
                     ("PASS" if not fails else "FAIL") if ef and os.path.exists(ef) else "",
                     "%d GEM, %d LAN, bridges %s" % (len(res["services"]), len(st["vlan_hw"]["lan_ports"]),
                                                     sorted({b["bridge"] for b in st["vlan_hw"]["bridge_ports"]}))))
    with open(os.path.join(a.out, "SUMMARY.md"), "w") as f:
        f.write("# frame_walk over the corpus (%d read-backs)\n\n| walk | probe | findings | counter checks | expect | shape |\n"
                "|---|---|---|---|---|---|\n" % len(rows))
        for r in sorted(rows):
            f.write("| %s |\n" % " | ".join(r))
        f.write("\n## Counter disagreements\n\n")
        for n, r in disagree:
            f.write("- %s: %s %s — observed %s, model %s%s\n" % (n, r["check"], r["at"], r["observed"], r["predicted"],
                                                               (" — " + r["note"]) if r.get("note") else ""))
        if not disagree:
            f.write("(none)\n")
        if scan:
            f.write("\n## Hypothesis scan: counter checks with ONE hypothesis at its alternative (base: %d disagree)\n\n"
                    "| hypothesis | alternative | disagree | ok |\n|---|---|---|---|\n" % len(disagree))
            for h, (d, o) in sorted(scan.items()):
                f.write("| %s | %s | %d | %d |\n" % (h, frame_walk.HYP[h][2], d, o))
    print("%d walks, %d counter disagreements, rc %d -> %s" % (len(rows), len(disagree), rc, a.out))
    return rc


if __name__ == "__main__":
    sys.exit(main())
