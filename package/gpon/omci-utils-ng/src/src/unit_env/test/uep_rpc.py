#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""uep_rpc.py — luci.gpon's UNIT-ENV-RESTORE block (rpcd unit_env_restore_plan / unit_env_restore_report; TASKS #639, W853) in
the TARGET's ucode under qemu, the style of uer_rpc.py / uee_rpc.py.

    uep_rpc.py --plugin <luci.gpon> --acl <luci-app-gpon.json> --root <rootfs with usr/bin/ucode> [--qemu Q] --work <dir> [--mutants]

The WHOLE plugin is loaded (loadfile(...)()['luci.gpon'].<method>.call), its UNIT-ENV-RESTORE-PATHS lines pointed at a STUB applet,
a per-case archive path (present or absent; one case's path holds a space and a quote) and a per-case report file; the applet logs
each argument bracketed and prints a canned omci-ng/1 `unit_env` plan, garbage, a document of another tool, a `unit_env` document
whose member is not an object, the plan with exit 1 (what `omng unit_env plan` does when the identity is refused), or exits 2 with
a usage text (an omng without the verb). Checks (named rpc.*):
  argv          plan: exactly `unit_env plan --archive <the archive path> --json`, the path ONE argument even with a space / quote
  no_archive    plan without the uploaded archive -> {error:'no_archive'}, the applet NOT run
  doc_passed    plan's reply IS the applet's document, unchanged (also on exit 1 with a valid document)
  unsupported   exit 2 with no document -> {error:'unsupported', rc:2}
  garbage / wrong_tool (another tool's document, even one carrying a `unit_env` member) / not_object   -> {error:'failed'}
  report        report = { report: the file's document, mtime: the file's mtime } when it is a unit_env document;
                { report: null, mtime: null } when absent, garbage, another tool's, or its unit_env member is not an object;
                the report method never runs the applet
  acl           both methods are granted under read only (they write nothing)
--mutants: each mutation of the block must make its NAMED check fail (the unmutated block passes first).
rc 0 pass · 1 a check failed / a mutant survived · 2 BROKEN PROBE
LIMITS: the methods are called directly, not through rpcd/ubus (gate 2kk's runtime half covers rpcd's argument typing and the
pages' calls); the stub is not the real applet (ue_sbx.py covers `omng unit_env plan --archive`); the 30 s timeout is not
exercised."""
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

MARK = ("// UNIT-ENV-RESTORE-BEGIN", "// UNIT-ENV-RESTORE-END")
PATHS = ("// UNIT-ENV-RESTORE-PATHS BEGIN", "// UNIT-ENV-RESTORE-PATHS END")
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


def doc(tool="unit_env", member=None, verb="plan", result="planned"):
    body = member if member is not None else {
        "version": 1, "verb": verb, "archive": {"snapshot": "present", "image": "r660"},
        "unit": {"same": False, "basis": "calibration", "calibration": "differ", "chip": "unknown", "factory_serial": "unknown",
                 "chip_read": True, "conflict": False},
        "identity": {"restored": True, "refused": None}, "files": {"kept_own": [], "edited": [], "installed": 0, "skipped": 0,
                                                                   "failed": 0},
        "env": [], "conflicts": [], "uboot_refused": None,
        "env_write": {"changes": 0, "attempted": False, "written": False, "error": None, "why": None},
        "ui_menu": "not_run", "result": result}
    return {"schema": "omci-ng/1", "tool": tool, "version": "stub", "pid": 1, tool: body, "uptime_s": 0, "updated_s": 0}


STUB = r'''#!/bin/sh
for a in "$@"; do printf '[%%s]' "$a"; done >> %(d)s/calls.log
echo >> %(d)s/calls.log
m=$(cat %(d)s/mode 2>/dev/null)
case "$m" in
garbage) echo 'not json at all' ;;
wrongtool) cat %(d)s/wrong.json ;;
notobject) cat %(d)s/notobj.json ;;
rc1) cat %(d)s/answer.json; exit 1 ;;
usage) echo "usage: omng unit_env ..." >&2; exit 2 ;;
*) cat %(d)s/answer.json ;;
esac
'''

UC = r'''
import { readfile, stat } from 'fs';
const RES = {};
for (let c in CASES) {
	let r;
	try {
		const M = loadfile(c[1])()['luci.gpon'];
		const out = M[c[3]].call({ args: {} });
		const st = stat(c[4]);
		r = { out: out, calls: readfile(c[2] + '/calls.log') ?? '', report_mtime: st ? st.mtime : null };
	} catch (e) { r = { exception: '' + e }; }
	RES[c[0]] = r;
}
print(sprintf("%J\n", RES));
'''


def cases():
    """(name, applet mode, method, archive present, archive file name, report content or None)"""
    rep = json.dumps(doc(verb="restore", result="ok"))
    return [
        ("plan", "ok", "unit_env_restore_plan", True, "backup.tar.gz", None),
        ("plan_quoted", "ok", "unit_env_restore_plan", True, "my back'up.tar.gz", None),
        ("plan_rc1", "rc1", "unit_env_restore_plan", True, "backup.tar.gz", None),
        ("plan_absent", "ok", "unit_env_restore_plan", False, "backup.tar.gz", None),
        ("unsupported", "usage", "unit_env_restore_plan", True, "backup.tar.gz", None),
        ("garbage", "garbage", "unit_env_restore_plan", True, "backup.tar.gz", None),
        ("wrongtool", "wrongtool", "unit_env_restore_plan", True, "backup.tar.gz", None),
        ("notobject", "notobject", "unit_env_restore_plan", True, "backup.tar.gz", None),
        ("report", "ok", "unit_env_restore_report", True, "backup.tar.gz", rep),
        ("report_absent", "ok", "unit_env_restore_report", True, "backup.tar.gz", None),
        ("report_garbage", "ok", "unit_env_restore_report", True, "backup.tar.gz", "{not json"),
        ("report_wrongtool", "ok", "unit_env_restore_report", True, "backup.tar.gz",
         json.dumps(dict(doc("unit_env_reset"), unit_env=doc()["unit_env"]))),
        ("report_notobject", "ok", "unit_env_restore_report", True, "backup.tar.gz", json.dumps(doc(member="ok"))),
    ]


def block_of(src):
    i, j = src.find(MARK[0]), src.find(MARK[1])
    return None if i < 0 or j < 0 or j < i else src[i:j + len(MARK[1])]


def run(a, full, work, block=None):
    orig = block_of(full)
    if orig is None:
        raise Broken("uep_rpc: BROKEN PROBE: the UNIT-ENV-RESTORE block markers are missing")
    src = full if block is None else full.replace(orig, block)
    i, j = src.find(PATHS[0]), src.find(PATHS[1])
    if i < 0 or j < 0 or j < i:
        raise Broken("uep_rpc: BROKEN PROBE: UNIT-ENV-RESTORE-PATHS markers missing")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    specs, expect = [], {}
    for name, mode, method, present, aname, report in cases():
        d = os.path.join(work, name)
        os.makedirs(d)
        open(os.path.join(d, "mode"), "w").write(mode + "\n")
        open(os.path.join(d, "answer.json"), "w").write(json.dumps(doc()) + "\n")
        wrong = doc("unit_env_reset")
        wrong["unit_env"] = doc()["unit_env"]                 # another tool's document carrying a member named like ours
        open(os.path.join(d, "wrong.json"), "w").write(json.dumps(wrong) + "\n")
        open(os.path.join(d, "notobj.json"), "w").write(json.dumps(doc(member=[1, 2])) + "\n")
        open(os.path.join(d, "stub"), "w").write(STUB % {"d": d})
        os.chmod(os.path.join(d, "stub"), 0o755)
        arch = os.path.join(d, aname)
        if present:
            open(arch, "wb").write(b"\x1f\x8b fake archive")
        rp = os.path.join(d, "restore_report.json")
        if report is not None:
            open(rp, "w").write(report)
        expect[name] = arch
        line_i = src[:i].rfind("\n") + 1          # keep the BEGIN line itself (its comment) as the plugin has it
        paths = "%s\nconst UEP_BIN = %s;\nconst UEP_ARCHIVE = %s;\nconst UEP_REPORT = %s;\nconst UEP_TIMEOUT = 10;\n" % (
            src[line_i:src.index("\n", i)], json.dumps(os.path.join(d, "stub")), json.dumps(arch), json.dumps(rp))
        pp = os.path.join(d, "luci.gpon")
        write_plugin(src[:line_i] + paths + src[j:], pp)
        specs.append([name, pp, d, method, rp])
    script = os.path.join(work, "t.uc")
    open(script, "w").write("'use strict';\nconst CASES = %s;\n%s" % (json.dumps(specs), UC))
    ucode = os.path.join(a.root, "usr/bin/ucode")
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    p = subprocess.run([shutil.which(a.qemu), "-cpu", "34Kf", "-L", a.root] + qemu_target.args(a.root) + [ucode, "-L", os.path.join(a.root, "usr/lib/ucode"),
                        script], capture_output=True, text=True, timeout=600, env=env)
    try:
        res = json.loads(p.stdout)
    except ValueError:
        raise Broken("uep_rpc: BROKEN PROBE: the ucode run printed no result: rc %d %s" % (p.returncode, p.stderr[-400:]))
    return res, expect


def evaluate(rx):
    res, arch = rx

    def out(n):
        return (res.get(n) or {}).get("out")

    def calls(n):
        return ((res.get(n) or {}).get("calls") or "").strip()
    exc = {n: r["exception"] for n, r in res.items() if isinstance(r, dict) and "exception" in r}
    check("rpc.no_exception", not exc, exc)
    argv = {n: "[unit_env][plan][--archive][%s][--json]" % arch[n] for n in ("plan", "plan_quoted", "plan_rc1", "garbage")}
    check("rpc.argv", all(calls(n) == v for n, v in argv.items()), {n: (calls(n), argv[n]) for n in argv})
    check("rpc.no_archive", out("plan_absent") == {"error": "no_archive"} and calls("plan_absent") == "",
          (out("plan_absent"), calls("plan_absent")))
    check("rpc.doc_passed", out("plan") == doc() and out("plan_quoted") == doc() and out("plan_rc1") == doc(),
          (out("plan"), out("plan_rc1")))
    check("rpc.unsupported", out("unsupported") == {"error": "unsupported", "rc": 2}, out("unsupported"))
    check("rpc.garbage", (out("garbage") or {}).get("error") == "failed", out("garbage"))
    check("rpc.wrong_tool", (out("wrongtool") or {}).get("error") == "failed", out("wrongtool"))
    check("rpc.not_object", (out("notobject") or {}).get("error") == "failed", out("notobject"))
    r = out("report") or {}
    nul = {"report": None, "mtime": None}
    check("rpc.report", r.get("report") == doc(verb="restore", result="ok") and isinstance(r.get("mtime"), int) and
          r.get("mtime") == res["report"].get("report_mtime") and
          all(out(n) == nul for n in ("report_absent", "report_garbage", "report_wrongtool", "report_notobject")) and
          all(calls(n) == "" for n in ("report", "report_absent")),
          {n: out(n) for n in ("report", "report_absent", "report_garbage", "report_wrongtool", "report_notobject")})


def static_checks(a):
    acl = json.load(open(a.acl))["luci-app-gpon"]
    r, w = acl["read"]["ubus"]["luci.gpon"], acl["write"]["ubus"]["luci.gpon"]
    check("rpc.acl", all(m in r and m not in w for m in ("unit_env_restore_plan", "unit_env_restore_report")), (r, w))

    # W909 (TASKS #658, W903 F12): the block starts the applet only through the plugin's EXEC block (omng_doc / exec_argv: a
    # fixed argv, every word shell-quoted) — no popen / system of its own
    full = plugin_text(a.plugin)
    code = "\n".join(l for l in (block_of(full) or "").splitlines() if not l.lstrip().startswith("//"))
    procs = re.findall(r"\b(popen|system)\s*\(", code)
    calls = re.findall(r"\b(omng_doc|exec_argv)\((\w+), \[([^\]]*)\]", code)
    check("rpc.static_exec", not procs and calls == [("omng_doc", "UEP_BIN", " 'unit_env', 'plan', '--archive', UEP_ARCHIVE, '--json' ")], {"procs": procs, "calls": calls})


MUTANTS = [
    ("\tif (!stat(UEP_ARCHIVE))\n\t\treturn { error: 'no_archive' };\n", "", "rpc.no_archive"),
    ("[ 'unit_env', 'plan', '--archive', UEP_ARCHIVE, '--json' ]", "[ 'unit_env', 'plan', '--json', '--archive', UEP_ARCHIVE ]", "rpc.argv"),
    ("@full:d.tool == tool && type(d[tool]) == 'object') ? d : null;", "type(d) == 'object') ? d : null;", "rpc.wrong_tool"),
    ("@full:d.tool == tool && type(d[tool]) == 'object') ? d : null;", "d.tool == tool) ? d : null;", "rpc.not_object"),
    ("return { error: (rc == 2) ? 'unsupported' : 'failed', rc: rc };", "return { error: 'failed', rc: rc };", "rpc.unsupported"),
    ("if (type(d) != 'object' || d.tool != 'unit_env' || type(d.unit_env) != 'object')\n\t\treturn { report: null",
     "if (type(d) != 'object')\n\t\treturn { report: null", "rpc.report"),
    ("return { report: d, mtime: st ? st.mtime : null };", "return { report: d, mtime: null };", "rpc.report"),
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
        print("uep_rpc: BROKEN PROBE: no %s or no %s/usr/bin/ucode" % (a.qemu, a.root))
        return 2
    full = plugin_text(a.plugin)
    try:
        evaluate(run(a, full, a.work))
        static_checks(a)
        if FAILS:
            print("uep_rpc: %d failed: %s" % (len(FAILS), " ".join(FAILS)))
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
                        print("uep_rpc: BROKEN PROBE: mutant needle %r occurs %d times" % (n, (mfull if whole else mblk).count(n)))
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
                print("uep_rpc: %d mutant(s) survived" % len(survived))
                return 1
    except Broken as e:
        print(str(e))
        return 2
    print("uep_rpc: all checks passed%s" % (" (+ %d mutants caught)" % len(MUTANTS) if a.mutants else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
