#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""cb_estop_mutate.py --cc CC --flags "STATICFL…" --ldflags "LDSTATIC" --srcs "CO_PURE… omng_env.c libng.a" --co-dir src/config_onu
                   --work DIR
— the mutants of TASKS #632 (b)'s O7 latch (src/common/omng_estop.h, co_sys.c co_estop_boot): each defect below, put into a COPY
of co_sys.c or omng_estop.h, is compiled into boot/test/cb_envsync_co (the copy's directory first on the include path: its own
"co_sys.c" / "../common/omng_estop.h" win, every other header is the tree's) and must make `cb_envsync_test.py --only estop`
FAIL. The unmutated copy must PASS first (control). Run under port_scoping/scripts/host_guard.sh (qemu in a chroot).
rc 0 every mutant killed · 1 one survived · 2 BROKEN (a needle not found exactly once, the control failing, a build failing)."""
import argparse, os, shlex, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CO, ES = "config_onu/co_sys.c", "common/omng_estop.h"
# (name, file, needle, replacement) — each needle exactly once in its file
MUTANTS = [
    ("the file ignored: the env decides even when the latch file exists", CO,
     "\tif (n >= 0 || n == -EFBIG) {\n\t\tr = omng_estop_of", "\tif (0) {\n\t\tr = omng_estop_of"),
    ("the file's value ignored (always on)", CO, "\t\tr = omng_estop_of(n >= 0 ? t : NULL);", "\t\tr = \"1\";"),
    ("the steady state writes the file (a write at every boot)", CO,
     "\t\treturn \"0\";                                       /* the steady state",
     "\t\t(void)omng_estop_store(false);\n\t\treturn \"0\";                                       /* the steady state"),
    ("the env variable never deleted (the move not finished)", CO, "\t\t(void)co_env_set(nm, val, 1);",
     "\t\t(void)nm;\n\t\t(void)val;"),
    ("the env variable deleted although the file could not be written (the stop lost)", CO, "\t\tif (e) {\n\t\t\tco_log(",
     "\t\tif (0 && e) {\n\t\t\tco_log("),
    ("the old reader's cut lost (\"1=x\" read whole)", CO, "\t\tcb_cut_f2(line, w, sizeof w);", "\t\tstrlcpy(w, v, sizeof w);"),
    ("a CRLF file not read as 1", ES, "(t[1] == '\\r' && (t[2] == 0 || t[2] == '\\n'))", "0"),
    ("the store writes 1 whatever the state", ES, "on ? \"1\\n\" : \"0\\n\"", "\"1\\n\""),
]


def build(a, root, out):
    cmd = ([a.cc] + shlex.split(a.flags) + ["-I" + os.path.join(root, "config_onu"), "-I" + a.co_dir,
                                            "-DCONFIG_ONU_MTD_WRITE=0", "-DCONFIG_ONU_SANDBOX"] + shlex.split(a.ldflags) +
           ["-o", out, os.path.join(a.co_dir, "boot/test/cb_envsync_co.c")] + shlex.split(a.srcs))
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode == 0, p.stderr[-1500:]


def guard(a, prog, work):
    p = subprocess.run([sys.executable, os.path.join(HERE, "cb_envsync_test.py"), "--only", "estop", "--prog", prog,
                        "--work", work], capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr)[-1200:]


def main():
    ap = argparse.ArgumentParser()
    for o in ("cc", "flags", "ldflags", "srcs", "co_dir", "work"):
        ap.add_argument("--" + o.replace("_", "-"), dest=o, required=True)
    a = ap.parse_args()
    a.co_dir = os.path.abspath(a.co_dir)
    src = os.path.dirname(a.co_dir)
    shutil.rmtree(a.work, ignore_errors=True)
    os.makedirs(a.work)
    survived = 0
    for i, m in enumerate([("CONTROL (no mutation)", None, None, None)] + MUTANTS):
        name, f, needle, repl = m
        root = os.path.join(a.work, "m%02d" % i)
        for d in ("config_onu", "common"):
            os.makedirs(os.path.join(root, d))
        for rel in (CO, ES):
            shutil.copy(os.path.join(src, rel), os.path.join(root, rel))
        if f:
            p = os.path.join(root, f)
            t = open(p).read()
            if t.count(needle) != 1:
                print("cb_estop_mutate: BROKEN: %r: the needle occurs %d times in %s" % (name, t.count(needle), f))
                return 2
            open(p, "w").write(t.replace(needle, repl))
        prog = os.path.join(root, "cb_envsync_co")
        ok, err = build(a, root, prog)
        if not ok:
            print("cb_estop_mutate: BROKEN: %r does not build:\n%s" % (name, err))
            return 2
        rc, out = guard(a, prog, os.path.join(root, "w"))
        if f is None:
            if rc != 0:
                print("cb_estop_mutate: BROKEN: the control fails (rc %d):\n%s" % (rc, out))
                return 2
            print("control    PASS (the unmutated copy)")
            continue
        if rc == 2:
            print("cb_estop_mutate: BROKEN: %r: the guard could not run:\n%s" % (name, out))
            return 2
        killed = rc == 1
        survived += not killed
        print("%-10s %s" % ("KILLED" if killed else "SURVIVED", name))
    print("cb_estop_mutate: %d mutants, %d survived" % (len(MUTANTS), survived))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
