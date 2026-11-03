#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""ue_status_json.py — the status-json fixtures of `omng unit_env`'s five documents (W852, the r660 integration): common/tool.mk's
`test-status-json` validates EVERY tool status_check.py knows against the golden schema with the documents of THIS run, and the
strip tests (test-common-strip-c / -uc) strip them — W841, W844 and W846 added their tools to status_check's TOOLS but no
producer, so the merged tree's `make test-status-json` read BROKEN PROBE on all five (DATA, W852 §7.1).

    ue_status_json.py --omng OMNG --cut UNIT_ENV_CUT --root ROOTFS --status-check status_check.py --work W --status-json DIR

Each document is made by the RELEASE omng in ue_sbx's chroot boxes, on the synthetic units A / B (their per-unit values and
credentials are the canaries — a unit_env document names variables, never their values):
  unit_env          `unit_env restore --archive <B's backup> --json` on unit A (another module: the foreign-identity path)
  unit_env_vars     `unit_env plan --json` (the inventory)
  unit_env_reset    `unit_env reset --plan --json` (reset_sbx's box: an ISP-style env)
  unit_env_envtest  `unit_env envtest --plan --full --json` (envtest_sbx's box)
  unit_env_calgate  `unit_env calgate download --out /tmp/cal.txt --json` (envtest_sbx's box)
Written: DIR/<tool>/<tool>.json + <tool>.canaries; each validated here first with the same canaries.
rc 0 all five written and valid · 1 a document failed its schema / canaries · 2 BROKEN PROBE (a producer printed no document).
"""
import argparse, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ue_sbx  # noqa: E402
import reset_sbx  # noqa: E402
import envtest_sbx  # noqa: E402

sys.path.insert(0, os.path.join(HERE, "..", "..", "common"))
import status_check as SC  # noqa: E402


def canaries():
    can = []
    for u in ue_sbx.UNITS.values():
        can += [u["serial"], u["uid"], u["gserial"]]
    return can + [ue_sbx.UNITS["B"]["loid"], "BBBBBBBBBB"]


def main():
    ap = argparse.ArgumentParser()
    for o in ("--omng", "--cut", "--root", "--status-check", "--work", "--status-json"):
        ap.add_argument(o, required=True)
    a = ap.parse_args()
    a.status_check = os.path.abspath(a.status_check)
    if os.path.lexists(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    docs = {}
    src, arch = ue_sbx.make_archive_of(a, "B")
    b = ue_sbx.Box(a, "sj_restore").build("A")
    docs["unit_env"] = ue_sbx.restore(b, arch, "--json")
    b = ue_sbx.Box(a, "sj_vars").build("A")
    docs["unit_env_vars"] = b.run("unit_env", "plan", "--json")
    # (reset_sbx's start env carries a variable NAMED zz_unknown — a legit row of the plan — but status_check's strip selftest
    #  plants its unknown KEY as "zz_unknown" and greps the output for that text: the fixture leaves the name out)
    b = reset_sbx.RBox(a, "sj_reset").rbuild(env=reset_sbx.start_env(zz_unknown=None))
    docs["unit_env_reset"] = b.run("unit_env", "reset", "--plan", "--json")
    b = envtest_sbx.EBox(a, "sj_envtest").ebuild()
    docs["unit_env_envtest"] = b.go("envtest", "--plan", "--full", "--json")
    docs["unit_env_calgate"] = b.go("calgate", "download", "--out", "/tmp/cal.txt", "--json")
    can = canaries()
    bad = 0
    for tool, (rc, out, err) in docs.items():
        try:
            d = json.loads(out)
        except ValueError:
            d = None
        if not isinstance(d, dict) or tool not in d:
            print("BROKEN PROBE: %s printed no document (rc %d): %s %s" % (tool, rc, out[-200:], err[-200:]))
            return 2
        errs = SC.validate_doc(d, tool, can)
        print("%s %s %s" % ("PASS" if not errs else "FAIL", tool, errs[:3]))
        bad += bool(errs)
        o = os.path.join(a.status_json, tool)
        os.makedirs(o, exist_ok=True)
        open(os.path.join(o, tool + ".json"), "w").write(out)
        open(os.path.join(o, tool + ".canaries"), "w").write("".join(c + "\n" for c in can))
    print("ue_status_json: %d documents, %d failed" % (len(docs), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
