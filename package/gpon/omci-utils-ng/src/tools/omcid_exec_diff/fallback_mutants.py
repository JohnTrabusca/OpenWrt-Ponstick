#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""fallback_mutants.py — omcid_main.c behaviours that only the REAL daemon shows are load-bearing, one SET of mutants per
omcid_exec_diff.py mode. TEST ONLY.
  fallback  OUR omcid's MIB build fallback (TASKS #666, OMCID-FIX(mib build fallback), start_fallback / rr_build / rq_run) —
            the harness's --fallback (`make test-omcid-fallback-mutants`)
  record    gpon.onu.omci_record obeyed at the start and at a reload (W1011, record_apply) — the harness's --record-setting
            (`make test-omcid-record-mutants`)
  envopen   one U-Boot env open per phase (TASKS #732, W1147, env_phase_begin / _end, hook_env_get_raw) — the harness's
            --env-opens on its config-change step (`make test-omcid-envopen-mutants`)

    fallback_mutants.py --top <omci-utils-ng> --work <abs dir ending in /build/scratch/omcid_<set>_mut> --stock2 <rootfs>
                        [--set fallback|record|envopen] [--make-vars "<VAR=val ...>"] [--only name,name] [--list]

Each mutant breaks ONE property in a COPY of the tree (src, lib, tools, tests, Makefile, build/mips with its mtimes), the
instrumented daemon is rebuilt there (`make omcid-xdiff-bin`) and omcid_exec_diff.py runs the set's mode on it (the hand feed,
--mib data_1g_8q.ini: for the fallback the previous configuration's template differs from the defaults'); the mutant is CAUGHT
only if the run fails AND the named check is among its failures. A CONTROL (the unmutated copy) must pass first. Every needle
must occur exactly once (else BROKEN). rc 0 every mutant caught · 1 a mutant survived · 2 broken probe · 3 usage.
The only delete: <work>/<name>, after a realpath check. The cases run in tools/test_slots.py's machine-wide pool.
Limitation: the main.c half only (the daemon is MIPS-only); the fallback's configuration resolve, document and MIB rebuild are
omcid_test's (t_cfg_fallback, t_fallback_rebuild) and cli_mutants.py's; the recording writer's own switch (omcid_sys_log.c
omcid_log_enable) is hook_test's and mutate_trace.py's.
"""
import argparse, os, shutil, subprocess, sys

MAIN = "src/omcid/omcid_main.c"
# the harness mode of each set (its omcid_exec_diff.py flag)
SETS = {"fallback": ["--fallback"], "record": ["--record-setting"],
        "envopen": ["--reload", "gpon.onu.omcc_version=162", "--reload-only", "--env-opens"]}
FALLBACK = [
    # the start ends as stock2's did (no fallback): the daemon never reaches its loop, the host link stays off
    ("no_start_fallback", MAIN, "\t\tif (rc && g_cfg.from_uci)\n\t\t\trc = start_fallback(rc);",
     "\t\tif (rc && g_cfg.from_uci && 0)\n\t\t\trc = start_fallback(rc);", "fallback start: the daemon reached its receive loop"),
    # a failed reload build is not rebuilt at all: the daemon runs on with no MIB (the reload answers failed)
    ("no_reload_fallback", MAIN, "\tif (!g_cfg.from_uci && !g_rr_adopt)\n\t\treturn rc;",
     "\tif (1)\n\t\treturn rc;", "fallback reload: refused, re-registered"),
    # the reload falls back to the defaults, not to the configuration before it
    ("reload_defaults_not_previous", MAIN, "\tif (g_rr_adopt) {\n\t\tomcid_rereg_teardown(&g_ctx, &g_mib);\n\t\tomcid_cfg_copy("
     "&g_cfg, &g_pcfg);", "\tif (0) {\n\t\tomcid_rereg_teardown(&g_ctx, &g_mib);\n\t\tomcid_cfg_copy(&g_cfg, &g_pcfg);",
     "fallback reload: omcid.json mib_fallback = reload, previous"),
    # the same refused settings are built again at every reload (a PON re-registration each time)
    ("retry_same_refused", MAIN, "\t\tif (q.n == 0) {", "\t\tif (0) {", "fallback start, the same settings reloaded"),
    # a configuration that builds again does not clear the record
    ("record_never_cleared", MAIN, "\t\t\tg_doc.fb_have = false;   /* OMCID-FIX(mib build fallback): the configuration builds — "
     "no fallback in force */\n", "", "fallback start, the good template reloaded"),
    # the start's plain line is not said
    ("start_silent", MAIN, "\tsay(\"[omcid] The MIB cannot be built from the settings (%s). ",
     "\tif (0) say(\"[omcid] The MIB cannot be built from the settings (%s). ", "fallback start: ONE plain syslog line"),
]
RECORD = [
    # the option's off spellings never switch the recording off
    ("record_off_ignored", MAIN, "\t\t\t\ton = false;", "\t\t\t\ton = true;",
     "record off at the start: the recording says off"),
    # the start does not read the option (the log records until the first reload)
    ("record_not_read_at_start", MAIN, "\trecord_apply();                       /* gpon.onu.omci_record: the OMCI log from the "
     "first message */", "", "record off at the start: the recording says off"),
    # a reload does not re-read it (a Save & Apply that switches the recording off is not obeyed)
    ("record_not_read_at_reload", MAIN, "\t\trecord_apply();\n\t\t/* TASKS #672 (W970", "\t\t/* TASKS #672 (W970",
     "record switched off by the reload: the recording says off"),
]
ENVOPEN = [
    # the start's reads open the env one by one again (the configuration, the software images: 10 opens at the hand start)
    ("no_start_phase", MAIN, "\tenv_phase_begin();   /* TASKS #732: the start's env reads", "\t/* TASKS #732: the start's env reads",
     "env opens: rl_old opened the U-Boot env"),
    # a re-registration's build (the images' state + the MIB) opens it per variable
    ("no_rereg_phase", MAIN, "\tenv_phase_begin();\n\trc = rr_build_env(user);", "\trc = rr_build_env(user);",
     "env opens: rl opened the U-Boot env"),
    # a reload's plan (the resolve, the LOID pair, the credentials) opens it per variable
    ("no_plan_phase", MAIN, "\t * env reads (the resolve, the LOID pair, the credentials) from one open */\n\tenv_phase_begin();",
     "\t * env reads (the resolve, the LOID pair, the credentials) from one open */", "env opens: rl opened the U-Boot env"),
    # the phases kept but their snapshot never read: every read opens the env itself (W906 F16's per-variable opens)
    ("snapshot_unused", MAIN, "\tif (g_envsnap_depth) {\n", "\tif (0) {\n", "env opens: rl_old opened the U-Boot env"),
]
MUTANTS = {"fallback": FALLBACK, "record": RECORD, "envopen": ENVOPEN}


class Broken(Exception):
    pass


def sh(argv, cwd, env, timeout=2400):
    p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).decode(errors="replace")


def slots():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    if not os.path.isfile(os.path.join(d, "test_slots.py")):
        return None
    sys.path.insert(0, os.path.realpath(d))
    import test_slots
    return test_slots


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--top", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--stock2", required=True)
    ap.add_argument("--make-vars", default="")
    ap.add_argument("--set", choices=sorted(SETS), default="fallback")
    ap.add_argument("--only", default="")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    MUTS = MUTANTS[a.set]
    if a.list:
        for m in MUTS:
            print("%-30s %s" % (m[0], m[4]))
        return 0
    names = [x for x in a.only.split(",") if x]
    unknown = [x for x in names if x not in {m[0] for m in MUTS}]
    if unknown:
        print("fallback_mutants: unknown --only %s" % ", ".join(unknown))
        return 3
    top, work = os.path.realpath(a.top), os.path.realpath(a.work)
    if not work.endswith("/build/scratch/omcid_%s_mut" % a.set) or ".." in a.work:
        print("fallback_mutants: BROKEN: --work must end in /build/scratch/omcid_%s_mut" % a.set)
        return 2
    muts = [m for m in MUTS if not names or m[0] in names]
    os.makedirs(work, exist_ok=True)
    mk = a.make_vars.split()
    harness = os.path.join(top, "tools", "omcid_exec_diff", "omcid_exec_diff.py")

    def copy(name, mut):
        d = os.path.join(work, name)
        if os.path.lexists(d):
            if os.path.islink(d) or not os.path.realpath(d).startswith(work + "/"):
                raise Broken("fallback_mutants: BROKEN: refusing to remove %s" % d)
            shutil.rmtree(d)
        c = os.path.join(d, "omci-utils-ng")
        os.makedirs(c)
        for sub in ("src", "lib", "tools", "tests"):
            shutil.copytree(os.path.join(top, sub), os.path.join(c, sub), symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(os.path.join(top, "Makefile"), c)
        if os.path.isdir(os.path.join(top, "build", "mips")):
            shutil.copytree(os.path.join(top, "build", "mips"), os.path.join(c, "build", "mips"), symlinks=True,
                            ignore=shutil.ignore_patterns("omcid.sysroot", "*.stripped"))
        if mut:
            p = os.path.join(c, mut[1])
            t = open(p).read()
            if t.count(mut[2]) != 1:
                raise Broken("fallback_mutants: BROKEN: the needle of %s is found %d times in %s" % (mut[0], t.count(mut[2]),
                                                                                                    mut[1]))
            open(p, "w").write(t.replace(mut[2], mut[3]))
            os.utime(p)
        return c

    def run(name, c):
        env = dict(os.environ, MAKEFLAGS="")
        rc, out = sh(["make", "-C", c, "omcid-xdiff-bin"] + mk, c, env)
        if rc:
            return "broken", "fallback_mutants: BROKEN: %s does not build\n%s" % (name, out[-2000:])
        cc = next((v.split("=", 1)[1] for v in mk if v.startswith("CC=")), "")
        if not cc:
            tc = next((v.split("=", 1)[1] for v in mk if v.startswith("TOOLCHAIN=")), "")
            cc = os.path.join(tc, "bin", "mips-openwrt-linux-gcc") if tc else ""
        if not cc or not os.path.isfile(cc):
            return "broken", "fallback_mutants: BROKEN: no cross gcc (pass TOOLCHAIN=… in --make-vars)"
        rc, out = sh([sys.executable, harness, "--stock2", a.stock2, "--cc", cc, "--hand", "--mib", "data_1g_8q.ini",
                      "--ours", os.path.join(c, "build", "mips", "omcid_xdiff")] + SETS[a.set] + [
                      "--work", os.path.join(os.path.dirname(c), "xdiff")], c, env)
        return rc, out

    def control(_):
        try:
            c = copy("control", None)
        except Broken as e:
            return "broken", str(e), False
        rc, out = run("control", c)
        if rc == "broken":
            return "broken", out, False
        if rc != 0:
            return "broken", "fallback_mutants: BROKEN: the CONTROL fails (rc %d)\n%s" % (rc, out[-3000:]), False
        shutil.rmtree(os.path.dirname(c))
        return "ok", "fallback_mutants: control passes", True

    def mutant(m):
        try:
            c = copy(m[0], m)
        except Broken as e:
            return "broken", str(e), False
        rc, out = run(m[0], c)
        if rc == "broken":
            return "broken", out, False
        fails = [l for l in out.splitlines() if l.startswith("FAIL ")]
        caught = rc != 0 and any(m[4] in l for l in fails)
        if rc == 2:
            return "broken", "fallback_mutants: BROKEN: %s's run is a broken probe\n%s" % (m[0], out[-2000:]), False
        if caught:
            shutil.rmtree(os.path.dirname(c))
        return "ok", "fallback_mutants: %-30s %-8s %s%s" % (m[0], "caught" if caught else "SURVIVED", m[4],
                                                           "" if caught else "  (failures: %s)" % fails[:6]), caught

    ts = slots()
    items = [None] + muts
    fn = lambda it: control(it) if it is None else mutant(it)
    res = ts.pmap(fn, items, rss_mb=900, label="omcid_%s_mut" % a.set) if ts else [fn(x) for x in items]
    st, msg, _ok = res[0]
    print(msg)
    if st != "ok":
        return 2
    survived = 0
    for st, line, caught in res[1:]:
        print(line)
        if st != "ok":
            return 2
        survived += not caught
    print("fallback_mutants: %d mutants, %d caught, %d survived" % (len(muts), len(muts) - survived, survived))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
