#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""qh_rpc.py — luci.gpon's QOS-HW block (TASKS #498 phase 5): the WHOLE plugin loaded by the TARGET's ucode under qemu
(-cpu 34Kf), its QOS_HW_CMD pointed at a wrapper that logs each run and execs the REAL qos_hw (sandbox build) against the fake
driver of qh_sbx.py (QosDev), end to end: plugin -> popen -> MIPS qos_hw -> ./dev/onu0.live.

    qh_rpc.py --plugin <luci.gpon> --root <rootfs with usr/bin/ucode> --bin <qos_hw.sbx> --work <dir> [--qemu Q] [--mutants]

Checks ("rpc.qos_*"): the shipped constants (the command is exactly `/usr/sbin/omng qos_hw`, the cache 10 s); the ACL entry is
read-only; the answer is the program's qos_hw section + age_s; a second call inside the cache window runs nothing and says its
age; after the window the program runs again; an unreadable answer is { error: 'bad_output' } and is NOT cached; a walk with
no device is { error: 'no_device' }; the block starts no process other than QOS_HW_CMD (static). --mutants: each mutation of
the block must make its NAMED check fail. rc 0 pass · 1 fail / a mutant survived · 2 BROKEN PROBE.
LIMITS: the methods are called directly (M.qos_hw_get.call), not through rpcd/ubus. The cache window is shortened to 2 s in
the sandbox copy (the shipped 10 is checked as text).
#512: the control's judge and every mutant's judge run at once, each in its OWN process (`--one NAME`: the fake driver
chdir()s, so they cannot share one) through tools/test_slots.py (the machine-wide pool); the parent replays their output and
verdicts in the original order — a mutant is only looked at once the control has passed, as before.
"""
import argparse, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools"))
import qh_sbx as QS  # noqa: E402
import test_slots  # noqa: E402  (#512: the machine-wide case pool)


def _qemu_target_dir():
    """omci-utils-ng/tools (qemu_target.py), walking up from this file: a COPY of it under build/scratch finds it too (W1257)"""
    d = os.path.dirname(os.path.realpath(__file__))
    while True:
        for t in ("tools", "omci-utils-ng/tools"):
            if os.path.isfile(os.path.join(d, t, "qemu_target.py")):
                return os.path.join(d, t)
        if d == os.path.dirname(d):
            sys.exit("BROKEN PROBE: no tools/qemu_target.py above " + os.path.realpath(__file__))
        d = os.path.dirname(d)


sys.path.insert(0, _qemu_target_dir())
import qemu_target  # noqa: E402  (the image's library path under a qemu prefix — Arch's /lib is x86, 2026-11-11)

ONE_MARK = "QH_RPC_ONE "

MARK = ("// QOS-HW-BEGIN", "// QOS-HW-END")
FAILS, PASSES = [], []
QUIET = [False]

UC = r'''
const M = loadfile(PLUGIN)()['luci.gpon'];
const R = [];
for (let step in STEPS) {
	if (step == 'sleep')
		system('sleep 2.3');
	else {
		let r;
		try { r = M.qos_hw_get.call({ args: {} }); } catch (e) { r = { exception: '' + e }; }
		push(R, r);
	}
}
print(sprintf("%J\n", R));
'''


def check(name, cond, detail=""):
    (PASSES if cond else FAILS).append(name)
    if not QUIET[0]:
        print("%s %s%s" % ("ok  " if cond else "FAIL", name, (" -- " + str(detail)[:700]) if (detail and not cond) else ""))
    return cond


def block_of(full):
    i, j = full.find(MARK[0]), full.find(MARK[1])
    return full[i:j + len(MARK[1])]


ARGS = []                                     # the argument lines the wrapper received in the last ucode_run


def ucode_run(a, plugin_src, work, name, steps, wrapper_body, svcmap=None):
    d = os.path.join(work, name)
    os.makedirs(d)
    if svcmap is not None:
        json.dump(svcmap, open(os.path.join(d, "service_map.json"), "w"))
    wrap = os.path.join(d, "qos_hw.sh")
    log = os.path.join(d, "runs.log")
    open(wrap, "w").write("#!/bin/sh\necho run >> %s\necho \"$*\" >> %s.args\n%s\n" % (log, log, wrapper_body))
    os.chmod(wrap, 0o755)
    src = plugin_src
    for pat, rep in ((r"^const QOS_HW_CMD = [^\n]*;$", "const QOS_HW_CMD = %s;" % json.dumps("sh " + wrap)),
                     (r"^const QOS_HW_CACHE_S = [^\n]*;$", "const QOS_HW_CACHE_S = 2;"),
                     (r"^const QOS_HW_SVCMAP = [^\n]*;$", "const QOS_HW_SVCMAP = %s;" % json.dumps(os.path.join(d, "service_map.json")))):
        if len(re.findall(pat, src, re.M)) != 1:
            print("qh_rpc: BROKEN PROBE: %s is not exactly once in the plugin" % pat)
            sys.exit(2)
        src = re.sub(pat, rep, src, flags=re.M)
    pp = os.path.join(d, "luci.gpon")
    open(pp, "w").write(src)
    script = os.path.join(d, "t.uc")
    open(script, "w").write("'use strict';\nconst PLUGIN = %s;\nconst STEPS = %s;\n%s" % (json.dumps(pp), json.dumps(steps), UC))
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    p = subprocess.run([shutil.which(a.qemu), "-cpu", "34Kf", "-L", a.root] + qemu_target.args(a.root) + [os.path.join(a.root, "usr/bin/ucode"), "-L",
                        os.path.join(a.root, "usr/lib/ucode"), script], capture_output=True, text=True, timeout=300, env=env)
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        print("qh_rpc: BROKEN PROBE: ucode printed no result: %s %s" % (p.stdout[-400:], p.stderr[-800:]))
        sys.exit(2)
    runs = len(open(log).read().split()) if os.path.exists(log) else 0
    ARGS.clear()
    ARGS.extend(open(log + ".args").read().splitlines() if os.path.exists(log + ".args") else [])
    return res, runs


def judge(a, plugin_src, work):
    fails = []

    def c(name, cond, detail=""):
        if not check(name, cond, detail):
            fails.append(name)
    # the device the real program talks to
    dd = os.path.join(work, "dev_ok")
    os.makedirs(dd)
    os.makedirs(os.path.join(dd, "dev"))
    dev = QS.QosDev(type("T", (), {"d": dd})(), "onu0")
    want = QS.model()[0]
    res, runs = ucode_run(a, plugin_src, work, "cache", ["call", "call", "sleep", "call"],
                          "cd %s && exec %s" % (dd, a.bin))
    r1 = res[0] if len(res) > 0 else {}
    c("rpc.qos_answer", all(r1.get(k) == v for k, v in want.items()) and r1.get("age_s") == 0 and r1.get("errors") == [] and
      set(r1) == set(want) | {"calls", "errors", "cost_ms", "age_s", "gem_source"} and r1.get("gem_source") == "none",
      {k: r1.get(k) for k in ("age_s", "errors", "calls", "gem_source")})
    c("rpc.qos_no_svcmap_no_gem_walk", ARGS[:1] == ["--gem-max 0"], ARGS)
    r2 = res[1] if len(res) > 1 else {}
    c("rpc.qos_cached", runs == 2 and r2.get("queues") == r1.get("queues") and isinstance(r2.get("age_s"), int) and
      r2.get("age_s", 99) <= 1, (runs, r2.get("age_s")))
    r3 = res[2] if len(res) > 2 else {}
    c("rpc.qos_cache_expires", runs == 2 and r3.get("age_s") == 0 and r3.get("queues") == want["queues"], (runs, r3.get("age_s")))
    dev.stop_flag = True
    res, runs = ucode_run(a, plugin_src, work, "bad", ["call", "call"], "echo '{not json'")
    c("rpc.qos_bad_output_not_cached", res == [{"error": "bad_output"}] * 2 and runs == 2, (res, runs))
    nd = os.path.join(work, "dev_none")
    os.makedirs(os.path.join(nd, "dev"))
    res, runs = ucode_run(a, plugin_src, work, "nodev", ["call", "call"], "cd %s && exec %s" % (nd, a.bin))
    c("rpc.qos_no_device", res == [{"error": "no_device"}] * 2 and runs == 2, (res, runs))
    blk = block_of(plugin_src)
    procs = re.findall(r"\b(popen|system|run|exec)\s*\(", blk)
    c("rpc.qos_one_process", procs == ["run"] and "run(QOS_HW_CMD + ga.args, 20)" in blk, procs)
    # the GEM ports omcid's Service Map names are looked up, not a walk of all 4096 IDs (#498, 2026-09-30; TASKS #672: the
    # deleted service model's cache until then) — every service's gems, each once, never one outside 0-4095
    md = os.path.join(work, "svcmap")
    os.makedirs(md)
    res, runs = ucode_run(a, plugin_src, work, "withmodel", ["call"], "cd %s && exec %s" % (dd, a.bin),
                          svcmap={"tool": "service_map", "v": 1, "services": [{"id": "bp:1", "gems": [1102, 1202]}, {"id": "bp:2", "gems": [1102, 9999]}]})
    c("rpc.qos_gem_ids_from_svcmap", ARGS[:1] == ["--gem-ids 1102,1202"] and (res[0] if res else {}).get("gem_source") == "service_map",
      (ARGS, (res[0] if res else {}).get("gem_source")))
    return fails


MUTANTS = [
    # (TASKS #636, W824: the cache is the walk's TEXT — inner patch W824_inner_2; land them together)
    ("no_cache", "\tif (qos_hw_text != null && now - qos_hw_ts < QOS_HW_CACHE_S)\n", "\tif (false)\n", "rpc.qos_cached"),
    ("cache_forever", "now - qos_hw_ts < QOS_HW_CACHE_S)", "true)", "rpc.qos_cache_expires"),
    ("error_cached", "\t\treturn { error: 'bad_output' };\n",
     "\t\treturn (qos_hw_text = '{\"qos_hw\":{\"error\":\"bad_output\"}}', qos_hw_ts = now, { error: 'bad_output' });\n",
     "rpc.qos_bad_output_not_cached"),
    ("no_device_passed", "\tif (index(d.qos_hw.errors, 'no_device') >= 0)\n\t\treturn { error: 'no_device' };\n", "",
     "rpc.qos_no_device"),
    ("age_missing", "\treturn { ...d.qos_hw, gem_source: ga.source, age_s: 0 };", "\treturn { ...d.qos_hw, gem_source: ga.source };",
     "rpc.qos_answer"),
]


def one(a, full):
    """--one NAME: judge the control ("control") or one mutant in THIS process; its lines on stdout, then ONE_MARK + json"""
    if a.one == "control":
        src, quiet = full, False
    else:
        m = [x for x in MUTANTS if x[0] == a.one]
        blk = block_of(full)
        src, quiet = full.replace(blk, blk.replace(m[0][1], m[0][2])), True
    QUIET[0] = quiet
    f = judge(a, src, os.path.join(a.work, "control" if a.one == "control" else "m_" + a.one))
    QUIET[0] = False
    print(ONE_MARK + json.dumps({"f": f, "passes": PASSES, "fails": FAILS}))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--bin", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--mutants", action="store_true")
    ap.add_argument("--one", help=argparse.SUPPRESS)          # (internal, #512) judge one item in this process
    a = ap.parse_args()
    a.work = os.path.realpath(a.work)
    if a.work.count("/") < 3:
        print("qh_rpc: BROKEN PROBE: --work too shallow")
        return 2
    if a.one:
        return one(a, open(a.plugin).read())
    if os.path.isdir(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    if not os.access(os.path.join(a.root, "usr/bin/ucode"), os.X_OK) or not shutil.which(a.qemu) or not os.access(a.bin, os.X_OK):
        print("qh_rpc: BROKEN PROBE: no target ucode under %s, no %s, or no %s" % (a.root, a.qemu, a.bin))
        return 2
    full = open(a.plugin).read()
    if full.count(MARK[0]) != 1 or full.count(MARK[1]) != 1:
        print("qh_rpc: BROKEN PROBE: the QOS-HW-BEGIN / QOS-HW-END markers")
        return 2
    check("rpc.qos_shipped_constants", "const QOS_HW_CMD = '/usr/sbin/omng qos_hw';" in full and
          "const QOS_HW_CACHE_S = 60;" in full and "const QOS_HW_SVCMAP = '/var/run/omci-ng/service_map.json';" in full)
    acl = json.loads(open(os.path.join(os.path.dirname(a.plugin), "..", "acl.d", "luci-app-gpon.json")).read())["luci-app-gpon"]
    check("rpc.qos_acl_read_only", "qos_hw_get" in acl["read"]["ubus"]["luci.gpon"] and
          "qos_hw_get" not in acl["write"]["ubus"]["luci.gpon"])
    # the items: the control, then (with --mutants) every mutant up to the first whose needle is not unique
    items, bad_needle = ["control"], None
    if a.mutants:
        blk = block_of(full)
        for name, needle, repl, want in MUTANTS:
            if blk.count(needle) != 1:
                bad_needle = "qh_rpc: BROKEN PROBE: mutant %s: needle found %d times" % (name, blk.count(needle))
                break
            items.append(name)

    def run_one(name):
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--plugin", a.plugin, "--root", a.root, "--bin", a.bin,
                            "--work", a.work, "--qemu", a.qemu, "--one", name], capture_output=True, text=True)
        lines = p.stdout.splitlines()
        res = json.loads(lines[-1][len(ONE_MARK):]) if p.returncode == 0 and lines and lines[-1].startswith(ONE_MARK) else None
        return p.returncode, [l for l in lines if not l.startswith(ONE_MARK)], res, p.stderr

    got = test_slots.pmap(run_one, items, rss_mb=300, label="qh_rpc")

    def replay(r):
        rc, lines, res, err = r
        for l in lines:
            print(l)
        if res is None:                                     # the child exited (a BROKEN PROBE) or crashed
            sys.stdout.write(err)
            sys.stdout.flush()
            sys.exit(rc if rc else 2)
        return res

    res = replay(got[0])
    PASSES.extend(res["passes"])
    FAILS.extend(res["fails"])
    base = res["f"]
    if a.mutants:
        if base:
            print("qh_rpc: BROKEN PROBE: the unmutated block fails, a mutant cannot be judged")
            return 2
        survived = 0
        for name, r in zip(items[1:], got[1:]):
            want = [m for m in MUTANTS if m[0] == name][0][3]
            f = replay(r)["f"]
            caught = want in f
            survived += not caught
            print("%s mutant %s -> %s" % ("ok  " if caught else "SURVIVED", name, "caught" if caught else "NOT caught (%s)" % f))
            if not caught:
                FAILS.append("mutant:" + name)
        if bad_needle:
            print(bad_needle)
            return 2
        print("qh_rpc: %d mutants, %d survived" % (len(MUTANTS), survived))
    print("qh_rpc: %d passed, %d failed%s" % (len(PASSES), len(FAILS), (": " + ", ".join(FAILS)) if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
