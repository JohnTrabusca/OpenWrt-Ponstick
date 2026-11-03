#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""envguard_mutate.py — W523: every credential guard must be LOAD-BEARING: re-introducing the defect it prevents must make a
named test FAIL. Not in `make test` (it rebuilds each mutant: ~1 min each); `make test-common-envguard-mutate`.

Each mutant is a COPY of omci-utils-ng (build/ excluded) under <work>/<mutant>/omci-utils-ng with the repository's other
top-level inputs symlinked beside it (the toolchain, the sandboxes, stock2's rootfs), one textual change, the binaries the
three tests need rebuilt there, and the three tests run on them:
  sbx   src/sfp_i2c/test/sbx_diff.py --only the -g / W523 rows   (stock2's ELF vs ours, W472 sandbox; W922: ours' -g writes no env)
  cred  src/config_onu/test/cred_test.py                         (config_onu + sfp_i2c.sbx end to end)
  guard src/common/envguard_test.py                              (the three env writers, one batch each)
A mutant is CAUGHT when every test named in its `want` fails (rc 1). A mutant whose change did not apply is BROKEN (rc 2).
The unmutated copy must pass all three first (the control); the runner is tools/mutlib.py (mutants in parallel, each copy
removed once caught).

  envguard_mutate.py --top <repo root> --work <abs dir ending in /build/scratch/envguard_mut> [--only NAME,...]
rc 0 every mutant caught as declared · 1 a mutant survived · 2 BROKEN
"""
import argparse, os, shutil, subprocess, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import mutlib  # noqa: E402
LINKS = ("openwrt-build", "port_scoping", "unpacked", "device_backup", "wake_omci-utils")

# name, file, old text, new text, the tests that must FAIL
# W922 (TASKS #657 D2 step 2): `sfp_i2c -g` writes NO env since W922 (the anchors are config_onu's), so stock's mode-1 / mode-0
# deletes (the S19 mutants until W922) have no code left to come back into; the two hazards that remain are -g writing the env
# again (an anchor moved under the configuration: sbx chk_w922, cred w922_g_writes_nothing) and, with the guard off, a -g that
# deletes nPassword again (PRE below)
W922_DEL = ("src/sfp_i2c/sfp_i2c.c",
            "\t\tif (img[232] == 1) {\n\t\t\t(void)ascii_run(img, 191, 215);",
            "\t\tif (img[232] == 1) {\n\t\t\t{ const char *n1[1] = { \"nPassword\" }, *v1[1] = { \"\" }; "
            "env_set(n1, v1, 1, \"get-gpon-sn\", 0); }\n\t\t\t(void)ascii_run(img, 191, 215);")
MUTANTS = [
    ("w922_g_writes_nserial", "src/sfp_i2c/sfp_i2c.c",
     "\t\tif (r > 0) { OUT(\"nSerial=%s\\n\", sn); return; }",
     "\t\tif (r > 0) { const char *n1[1] = { \"nSerial\" }, *v1[1] = { sn }; env_set(n1, v1, 1, \"get-gpon-sn\", 0); "
     "OUT(\"nSerial=%s\\n\", sn); return; }",
     ("sbx", "cred")),
    ("sfp_env_guard_off", "src/sfp_i2c/sfp_env.c",
     "if (omng_env_refuse_delete(names[i], values[i], pv && pv[0])) {",
     "if (0 && omng_env_refuse_delete(names[i], values[i], pv && pv[0])) {", ("guard",)),
    ("co_env_guard_off", "src/config_onu/co_sys.c",
     "if (omng_env_refuse_delete_reset(names[i], values[i], pv && pv[0], pw_clear)) {",
     "if (0 && omng_env_refuse_delete_reset(names[i], values[i], pv && pv[0], pw_clear)) {", ("guard",)),
    # W1036 (R2 #5): the PLOAM password's removal exception armed for EVERY config_onu write (it must be co_env_set_pw_clear's
    # only): an ordinary batch could delete an ISP's nPassword again
    ("co_pw_clear_everywhere", "src/config_onu/co_sys.c",
     "\treturn env_set(names, values, n, false, false);", "\treturn env_set(names, values, n, false, true);", ("guard",)),
    ("mon_env_guard_off", "src/monitor/monitor.c",
     "if (omng_env_refuse_delete(names[i], vals[i], pres[i] && cur[i][0])) {",
     "if (0 && omng_env_refuse_delete(names[i], vals[i], pres[i] && cur[i][0])) {", ("guard",)),
    ("protected_list_no_nPassword", "src/common/omng_envguard.h",
     '{ "nPassword", "nSerial", "goi_config", "ethaddr" }', '{ "nSerial", "goi_config", "ethaddr" }', ("guard",)),
    # W844 (TASKS #637): the reset's ONE exception dropped — the reset can no longer remove an ISP's PLOAM password (the
    # unit_env reset writer's positive control). Its two other mutants (unarmed: the exception without the marker; widened:
    # every protected name) are caught by ue_test (src/unit_env/test/ue_mutate.py exception_unarmed / exception_widened), not
    # here: in every writer the exception is reached only through ue_reset_write_ok, whose own RUN gate (a committed marker)
    # and class rules (nSerial set-only, factory never) refuse those rows first — two belts, the second invisible to this test
    ("reset_exception_dropped", "src/common/omng_envguard.h",
     "if (reset_armed && omng_env_name_eq(name, OMNG_ENV_RESET_MAY_DELETE)) return false;", "", ("guard",)),
]
# the pre-W523 hazard on today's code: -g deleting nPassword in mode 1 again AND the sfp_i2c writer's guard off
PRE = ("pre_w523", [W922_DEL, MUTANTS[1][1:4]], ("sbx", "cred", "guard"))


# W844 (2026-10-21, found running this tool): the binaries are -mdsp since r550, so qemu needs the 34Kf CPU the Makefile exports
# (QEMU_CPU ?= 34Kf) — without it every writer died on an illegal instruction and every mutant read BROKEN
ENV = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))


def run(cmd, cwd, log):
    with open(log, "ab") as h:
        h.write(("\n$ " + " ".join(cmd) + "\n").encode())
        h.flush()
        return subprocess.run(cmd, cwd=cwd, stdout=h, stderr=subprocess.STDOUT, env=ENV).returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    top, work = os.path.realpath(a.top), os.path.realpath(a.work)
    if not work.endswith("/build/scratch/envguard_mut"):
        print("envguard_mutate: refusing work dir %r" % work)
        return 2

    def tests(base, m):
        """the copy of the tree in base with m's edits (None = unmutated), built; {test: rc}"""
        src = os.path.join(base, "omci-utils-ng")
        shutil.copytree(os.path.join(top, "omci-utils-ng"), src, symlinks=True,
                        ignore=lambda d, names: ["build", "__pycache__"] if d == os.path.join(top, "omci-utils-ng") else
                        ["__pycache__"])
        for l in LINKS:
            os.symlink(os.path.join(top, l), os.path.join(base, l))
        if m:
            mutlib.apply_once(src, m)
        log = os.path.join(base, "log.txt")
        B = os.path.join(src, "build", "mips")
        if run(["make", "-s", "build/mips/sfp_i2c.sbx", "build/mips/config_onu", "build/mips/config_onu.sbx",
                "build/mips/co_omcidstub", "build/mips/co_argrec", "build/mips/envguard_sfp", "build/mips/envguard_co",
                "build/mips/envguard_mon", "build/mips/envguard_ue"], src, log):
            raise mutlib.Broken("the copy does not build; %s" % log)
        rc = {
            "sbx": run(["python3", "src/sfp_i2c/test/sbx_diff.py", "--ours", os.path.join(B, "sfp_i2c.sbx"),
                        "--work", os.path.join(src, "build/scratch/sfp_i2c_sandbox"),
                        "--sandbox", os.path.join(top, "port_scoping/omci_utils/sandbox_w472"),
                        "--only", "^(g_|w523_)"], src, log),
            # (the arguments of the Makefile's test-config_onu-cred: cred_test grew --sbx / --argrec after this tool was written)
            "cred": run(["python3", "src/config_onu/test/cred_test.py", "--co", os.path.join(B, "config_onu"),
                         "--sbx", os.path.join(B, "config_onu.sbx"), "--argrec", os.path.join(B, "co_argrec"),
                         "--sfp", os.path.join(B, "sfp_i2c.sbx"), "--omcidstub", os.path.join(B, "co_omcidstub"),
                         "--src", os.path.join(src, "src/config_onu"),
                         "--work", os.path.join(src, "build/scratch/config_onu_cred")], src, log),
            "guard": run(["python3", "src/common/envguard_test.py", "--sfp", os.path.join(B, "envguard_sfp"),
                          "--co", os.path.join(B, "envguard_co"), "--mon", os.path.join(B, "envguard_mon"),
                          "--ue", os.path.join(B, "envguard_ue"),
                          "--mkenv", "src/config_onu/sandbox/mkenv_ng.py",
                          "--work", os.path.join(src, "build/scratch/envguard")], src, log),
        }
        if any(v == 2 for v in rc.values()):
            raise mutlib.Broken("a test could not run: %s; %s" % (rc, log))
        return rc

    def control(d):
        rc = tests(d, None)
        if any(rc.values()):
            return "rc %s; %s" % (rc, os.path.join(d, "log.txt"))

    def one(m, d):
        want = m.row
        rc = tests(d, m)
        return mutlib.verdict(all(rc[t] == 1 for t in want), "want FAIL in %s; rc sbx %d cred %d guard %d" % (
            ",".join(want), rc["sbx"], rc["cred"], rc["guard"]))

    todo = [(m[0], [m[1:4]], m[4]) for m in MUTANTS] + [PRE]
    muts = mutlib.select([mutlib.Mutant(name, edits, want) for name, edits, want in todo], a.only)
    return mutlib.run("envguard_mutate", muts, one, control=control, work=work, rss_mb=600)


if __name__ == "__main__":
    sys.exit(mutlib.main("envguard_mutate", main))
