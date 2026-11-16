#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""uer_rpc.py — luci.gpon's UNIT-ENV-RESET block (rpcd unit_env_reset_plan / unit_env_reset / unit_env_reset_cancel; W844, TASKS
#637) in the TARGET's ucode under qemu, the style of src/flash_health/test/fh_rpc.py.

    uer_rpc.py --plugin <luci.gpon> --acl <luci-app-gpon.json> --root <rootfs with usr/bin/ucode> [--qemu Q] --work <dir> [--mutants]

The WHOLE plugin is loaded (loadfile(...)()['luci.gpon'].<method>.call), its UNIT-ENV-RESET-PATHS lines pointed at a STUB applet
and a stub logger (shell scripts run by the target's busybox) that log their argv; the applet prints a canned document, garbage,
a document of another tool, or exits 2 with a usage text (an omng without the verb). Checks (named rpc.*):
  argv          plan: `unit_env reset --plan --json` (+ --other-slot when asked); go: `--go --reboot --json` (+ --other-slot);
                cancel: `--cancel --json`
  doc_passed    the reply IS the applet's document (plan: { plan: doc, last }), unchanged
  last          plan's `last` = the report file's document when it is one, null when absent / garbage / another tool's
  bad_args      a missing / wrong confirm, a non-boolean other_slot -> {error:'bad_args'}, the applet NOT run
  logged        go logs one line through the logger before it runs the applet; plan and cancel log nothing
  unsupported / garbage / wrong_tool   -> {error:'unsupported'|'failed'}
  acl           plan is granted under read, reset and cancel under write only
--mutants: each mutation of the block must make its NAMED check fail (the unmutated block passes first).
rc 0 pass · 1 a check failed / a mutant survived · 2 BROKEN PROBE
LIMITS: the methods are called directly, not through rpcd/ubus (gate 2kk's runtime half covers rpcd's argument typing); the
stub is not the real applet (reset_sbx.py covers it)."""
import re, argparse, json, os, shutil, subprocess, sys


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

# W909 (TASKS #658, W903 F3): luci.gpon's on-demand blocks (this test's among them) live in ONE module beside the plugin
# (root/usr/share/ucode/luci/gpon_tools.uc, the plugin's TOOLS_LIB). The test works on both as one text (TOOLS_SEP between: its
# block and PATHS lines are found wherever they live) and writes them back as a pair, the plugin's TOOLS_LIB pointed at the copy.
TOOLS_SEP = "\n// @@ luci.gpon TOOLS module @@\n"


def plugin_text(plugin):
    t = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(plugin)), "../../ucode/luci/gpon_tools.uc"))
    p = open(plugin, encoding="utf-8").read()
    return p + TOOLS_SEP + open(t, encoding="utf-8").read() if os.path.isfile(t) else p


def write_plugin(text, path):
    if TOOLS_SEP in text:
        p, t = text.split(TOOLS_SEP, 1)
        open(path + ".tools.uc", "w", encoding="utf-8").write(t)
        p, n = re.subn(r"^const TOOLS_LIB = [^\n]*;$", lambda m: "const TOOLS_LIB = %s;" % json.dumps(path + ".tools.uc"), p, flags=re.M)
        if n != 1:
            raise RuntimeError("the plugin's TOOLS_LIB line is not exactly once")
        text = p
    open(path, "w", encoding="utf-8").write(text)
    return path

MARK = ("// UNIT-ENV-RESET-BEGIN", "// UNIT-ENV-RESET-END")
PATHS = ("// UNIT-ENV-RESET-PATHS BEGIN", "// UNIT-ENV-RESET-PATHS END")
FAILS = []
QUIET = [False]


class Broken(Exception):
    pass


def check(name, cond, detail=""):
    if not cond:
        FAILS.append(name)
        if not QUIET[0]:
            print("FAIL %s %s" % (name, str(detail)[:500]))
    elif not QUIET[0]:
        print("ok   %s" % name)
    return cond


def doc(tool="unit_env_reset", result="planned"):
    return {"schema": "omci-ng/1", "tool": tool, "version": "stub", "pid": 1,
            "unit_env_reset": {"version": 1, "verb": "plan", "result": result, "refused": None}, "uptime_s": 0, "updated_s": 0}


STUB = r'''#!/bin/sh
echo "$*" >> %(d)s/calls.log
m=$(cat %(d)s/mode 2>/dev/null)
case "$m" in
garbage) echo 'not json at all' ;;
wrongtool) cat %(d)s/wrong.json ;;
usage) echo "usage: omng unit_env ..." >&2; exit 2 ;;
*) cat %(d)s/answer.json ;;
esac
'''
LOGGER = r'''#!/bin/sh
echo "$*" >> %(d)s/logger.log
'''

UC = r'''
import { readfile } from 'fs';
const RES = {};
for (let c in CASES) {
	let r;
	try {
		const M = loadfile(c[1])()['luci.gpon'];
		const out = M[c[3]].call({ args: c[4] });
		r = { out: out, calls: readfile(c[2] + '/calls.log') ?? '', logged: readfile(c[2] + '/logger.log') ?? '' };
	} catch (e) { r = { exception: '' + e }; }
	RES[c[0]] = r;
}
print(sprintf("%J\n", RES));
'''


def cases():
    """(name, applet mode, method, args, report file content or None)"""
    return [
        ("plan", "ok", "unit_env_reset_plan", {}, None),
        ("plan_other", "ok", "unit_env_reset_plan", {"other_slot": True}, None),
        ("plan_last", "ok", "unit_env_reset_plan", {}, json.dumps(doc(result="done"))),
        ("plan_last_garbage", "ok", "unit_env_reset_plan", {}, "nope"),
        ("plan_last_wrongtool", "ok", "unit_env_reset_plan", {}, json.dumps(doc("flash_health"))),
        ("plan_bad", "ok", "unit_env_reset_plan", {"other_slot": "yes"}, None),
        ("go", "ok", "unit_env_reset", {"confirm": "reset"}, None),
        ("go_other", "ok", "unit_env_reset", {"confirm": "reset", "other_slot": True}, None),
        ("go_noconfirm", "ok", "unit_env_reset", {}, None),
        ("go_wrongconfirm", "ok", "unit_env_reset", {"confirm": "yes"}, None),
        ("go_badother", "ok", "unit_env_reset", {"confirm": "reset", "other_slot": 1}, None),
        ("cancel", "ok", "unit_env_reset_cancel", {"confirm": "cancel"}, None),
        ("cancel_bad", "ok", "unit_env_reset_cancel", {"confirm": "reset"}, None),
        ("unsupported", "usage", "unit_env_reset_plan", {}, None),
        ("garbage", "garbage", "unit_env_reset", {"confirm": "reset"}, None),
        ("wrongtool", "wrongtool", "unit_env_reset_cancel", {"confirm": "cancel"}, None),
    ]


def block_of(src):
    i, j = src.find(MARK[0]), src.find(MARK[1])
    return None if i < 0 or j < 0 or j < i else src[i:j + len(MARK[1])]


def run(a, full, work, block=None):
    orig = block_of(full)
    if orig is None:
        raise Broken("uer_rpc: BROKEN PROBE: the UNIT-ENV-RESET block markers are missing")
    src = full if block is None else full.replace(orig, block)
    i, j = src.find(PATHS[0]), src.find(PATHS[1])
    if i < 0 or j < 0:
        raise Broken("uer_rpc: BROKEN PROBE: UNIT-ENV-RESET-PATHS markers missing")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    specs = []
    for name, mode, method, args, report in cases():
        d = os.path.join(work, name)
        os.makedirs(d)
        open(os.path.join(d, "mode"), "w").write(mode + "\n")
        open(os.path.join(d, "answer.json"), "w").write(json.dumps(doc()) + "\n")
        open(os.path.join(d, "wrong.json"), "w").write(json.dumps(doc("slot_inspect")) + "\n")
        for fn, body in (("stub", STUB), ("logger", LOGGER)):
            open(os.path.join(d, fn), "w").write(body % {"d": d})
            os.chmod(os.path.join(d, fn), 0o755)
        if report is not None:
            open(os.path.join(d, "report.json"), "w").write(report)
        paths = "%s\nconst UER_BIN = %s;\nconst UER_REPORT = %s;\nconst UER_LOGGER = %s;\nconst UER_TIMEOUT = 10;\n" % (
            PATHS[0], json.dumps(os.path.join(d, "stub")), json.dumps(os.path.join(d, "report.json")),
            json.dumps(os.path.join(d, "logger")))
        pp = os.path.join(d, "luci.gpon")
        write_plugin(src[:i] + paths + src[j:], pp)
        specs.append([name, pp, d, method, args])
    script = os.path.join(work, "t.uc")
    open(script, "w").write("'use strict';\nconst CASES = %s;\n%s" % (json.dumps(specs), UC))
    ucode = os.path.join(a.root, "usr/bin/ucode")
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    p = subprocess.run([shutil.which(a.qemu), "-cpu", "34Kf", "-L", a.root] + qemu_target.args(a.root) + [ucode, "-L", os.path.join(a.root, "usr/lib/ucode"),
                        script], capture_output=True, text=True, timeout=600, env=env)
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise Broken("uer_rpc: BROKEN PROBE: the ucode run printed no result: rc %d %s" % (p.returncode, p.stderr[-400:]))


def evaluate(res):
    def out(n):
        return (res.get(n) or {}).get("out") or {}

    def calls(n):
        return ((res.get(n) or {}).get("calls") or "").strip()

    def logged(n):
        return ((res.get(n) or {}).get("logged") or "").strip()
    exc = {n: r["exception"] for n, r in res.items() if isinstance(r, dict) and "exception" in r}
    check("rpc.no_exception", not exc, exc)
    want = {"plan": "unit_env reset --plan --json", "plan_other": "unit_env reset --plan --other-slot --json",
            "go": "unit_env reset --go --reboot --json", "go_other": "unit_env reset --go --reboot --other-slot --json",
            "cancel": "unit_env reset --cancel --json"}
    check("rpc.argv", all(calls(n) == v for n, v in want.items()), {n: calls(n) for n in want})
    check("rpc.doc_passed", out("plan") == {"plan": doc(), "last": None} and out("go") == doc() and out("cancel") == doc(),
          (out("plan"), out("go")))
    check("rpc.last", out("plan_last").get("last") == doc(result="done") and out("plan_last_garbage").get("last") is None and
          out("plan_last_wrongtool").get("last") is None and "last" in out("plan_last_garbage"),
          (out("plan_last"), out("plan_last_garbage")))
    bad = ("plan_bad", "go_noconfirm", "go_wrongconfirm", "go_badother", "cancel_bad")
    check("rpc.bad_args", all(out(n) == {"error": "bad_args"} and calls(n) == "" for n in bad),
          {n: (out(n), calls(n)) for n in bad})
    check("rpc.logged", "reset to defaults" in logged("go") and
          logged("go_other") != "" and logged("plan") == "" and logged("cancel") == "" and logged("go_noconfirm") == "",
          {n: logged(n) for n in ("go", "plan", "cancel", "go_noconfirm")})
    check("rpc.unsupported", out("unsupported").get("error") == "unsupported", out("unsupported"))
    check("rpc.garbage", out("garbage").get("error") == "failed", out("garbage"))
    check("rpc.wrong_tool", out("wrongtool").get("error") == "failed", out("wrongtool"))


def static_checks(a):
    acl = json.load(open(a.acl))["luci-app-gpon"]
    r, w = acl["read"]["ubus"]["luci.gpon"], acl["write"]["ubus"]["luci.gpon"]
    check("rpc.acl", "unit_env_reset_plan" in r and "unit_env_reset_plan" not in w and
          all(m in w and m not in r for m in ("unit_env_reset", "unit_env_reset_cancel")))

    # W909 (TASKS #658, W903 F12): the block starts the applet only through the plugin's EXEC block (omng_doc / exec_argv: a
    # fixed argv, every word shell-quoted) — no popen / system of its own
    full = plugin_text(a.plugin)
    code = "\n".join(l for l in (block_of(full) or "").splitlines() if not l.lstrip().startswith("//"))
    procs = re.findall(r"\b(popen|system)\s*\(", code)
    calls = re.findall(r"\b(omng_doc|exec_argv)\((\w+), \[([^\]]*)\]", code)
    check("rpc.static_exec", not procs and calls == [("omng_doc", "UER_BIN", " 'unit_env', 'reset', ...words, '--json' ")], {"procs": procs, "calls": calls})


MUTANTS = [
    ("if (confirm !== 'reset' || (other != null && type(other) != 'bool'))", "if (other != null && type(other) != 'bool')",
     "rpc.bad_args"),
    ("return uer_run(other ? [ '--go', '--reboot', '--other-slot' ] : [ '--go', '--reboot' ]);",
     "return uer_run(other ? [ '--go', '--other-slot' ] : [ '--go' ]);",
     "rpc.argv"),
    ("if (confirm !== 'cancel')", "if (confirm == null)", "rpc.bad_args"),
    ("@full:d.tool == tool && type(d[tool]) == 'object') ? d : null;", "type(d) == 'object') ? d : null;", "rpc.wrong_tool"),
    ("return { error: (rc == 2) ? 'unsupported' : 'failed', rc: rc };", "return { error: 'failed', rc: rc };", "rpc.unsupported"),
    ("if (type(last) != 'object' || last.tool != 'unit_env_reset')", "if (type(last) != 'object')", "rpc.last"),
    ("\trun(sprintf('%s %s', UER_LOGGER, shellquote('reset to defaults requested from the web interface')), 3);\n", "", "rpc.logged"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin", required=True)
    ap.add_argument("--acl", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--work", required=True)
    ap.add_argument("--mutants", action="store_true")
    a = ap.parse_args()
    a.work = os.path.abspath(a.work)
    if not shutil.which(a.qemu) or not os.path.isfile(os.path.join(a.root, "usr/bin/ucode")):
        print("uer_rpc: BROKEN PROBE: no %s or no %s/usr/bin/ucode" % (a.qemu, a.root))
        return 2
    full = plugin_text(a.plugin)
    try:
        evaluate(run(a, full, a.work))
        static_checks(a)
        if FAILS:
            print("uer_rpc: %d failed: %s" % (len(FAILS), " ".join(FAILS)))
            return 1
        if a.mutants:
            orig = block_of(full)
            survived = []
            for needle, repl, want in MUTANTS:
                # W909: "@full:" = a needle in the WHOLE plugin (the EXEC block's omng_doc / exec_argv, which the block
                # calls); a tuple of (needle, replacement) pairs = one mutant made of several changes
                mfull, mblk = full, orig
                for n, r in (needle if isinstance(needle, tuple) else ((needle, repl),)):
                    whole = n.startswith("@full:")
                    n = n[6:] if whole else n
                    if (mfull if whole else mblk).count(n) != 1 or (whole and orig.count(n)):
                        print("uer_rpc: BROKEN PROBE: mutant needle %r occurs %d times" % (n, (mfull if whole else mblk).count(n)))
                        return 2
                    if whole:
                        mfull = mfull.replace(n, r)
                    else:
                        mblk = mblk.replace(n, r)
                mfull = mfull.replace(orig, mblk)
                needle = " + ".join(x[0] for x in needle) if isinstance(needle, tuple) else needle
                del FAILS[:]
                QUIET[0] = True
                evaluate(run(a, mfull, os.path.join(a.work, "mut")))
                QUIET[0] = False
                ok = want in FAILS
                print("%s mutant %-50s -> %s" % ("ok  " if ok else "FAIL", needle[:50].replace("\n", " "),
                                                 want if ok else "survived (%s)" % FAILS))
                if not ok:
                    survived.append(needle)
            del FAILS[:]
            if survived:
                print("uer_rpc: %d mutant(s) survived" % len(survived))
                return 1
    except Broken as e:
        print(str(e))
        return 2
    print("uer_rpc: all checks passed%s" % (" (+ %d mutants caught)" % len(MUTANTS) if a.mutants else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
