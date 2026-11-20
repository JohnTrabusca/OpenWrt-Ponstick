#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""uee_rpc.py — luci.gpon's UNIT-ENV-ENVTEST block (rpcd unit_env_calgate_download / unit_env_calgate_verify /
unit_env_envtest_plan / unit_env_envtest; W846, TASKS #638 step 7) in the TARGET's ucode under qemu, the style of uer_rpc.py.

    uee_rpc.py --plugin <luci.gpon> --acl <luci-app-gpon.json> --root <rootfs with usr/bin/ucode> [--qemu Q] --work <dir> [--mutants]

The WHOLE plugin is loaded (loadfile(...)()['luci.gpon'].<method>.call), its UNIT-ENV-ENVTEST-PATHS lines pointed at a STUB applet,
a stub logger and a private temp directory; the applet logs its argv (and, for `calgate verify FILE`, the file's bytes and mode)
and prints the calibration value (download), a canned document of the right tool, garbage, a document of another tool, or exits 2
with a usage text (an omng without the verb). Checks (named rpc.*):
  argv          download `unit_env calgate download`; verify `unit_env calgate verify <file> --json`; plan `unit_env envtest|rebuild
                --plan [--full] --json`; go `unit_env envtest|rebuild --go --detach [--full] --json`
  download      the reply is { data: the applet's output without its final newline, length }
  upload        verify hands the applet a file holding EXACTLY the uploaded text, mode 0600, removed afterwards (its directory too)
  doc_passed    the reply IS the applet's document (plan: { plan: doc, last })
  last          plan's `last` = the report file's document when it is one, null otherwise
  bad_args      wrong / missing confirm, a non-boolean full / rebuild, full with rebuild, a non-string upload, an upload over 64 KiB
                (too_big) -> the applet NOT run
  logged        go logs one line before it runs the applet; the other methods log nothing
  unsupported / garbage / wrong_tool (another tool's document, even one carrying members named like ours) / download_failed
                (no output, or output and a failing exit)
  acl           plan under read; download, verify and go under write only
--mutants: each mutation of the block must make its NAMED check fail (the unmutated block passes first).
rc 0 pass · 1 a check failed / a mutant survived · 2 BROKEN PROBE
LIMITS: the methods are called directly, not through rpcd/ubus (gate 2kk's runtime half covers rpcd's argument typing); the stub is
not the real applet (envtest_sbx.py covers it)."""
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

MARK = ("// UNIT-ENV-ENVTEST-BEGIN", "// UNIT-ENV-ENVTEST-END")
PATHS = ("// UNIT-ENV-ENVTEST-PATHS BEGIN", "// UNIT-ENV-ENVTEST-PATHS END")
FAILS = []
QUIET = [False]
VALUE = "begin-base64 644 goi_config@FAKEFAKEFAKE@====@"      # a stand-in: never a unit's calibration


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


def doc(tool="unit_env_envtest", result="planned"):
    return {"schema": "omci-ng/1", "tool": tool, "version": "stub", "pid": 1,
            tool: {"version": 1, "verb": "plan", "result": result, "refused": None}, "uptime_s": 0, "updated_s": 0}


STUB = r'''#!/bin/sh
echo "$*" >> %(d)s/calls.log
m=$(cat %(d)s/mode 2>/dev/null)
case "$m" in
garbage) echo 'not json at all'; exit 0 ;;
wrongtool) cat %(d)s/wrong.json; exit 0 ;;
usage) echo "usage: omng unit_env ..." >&2; exit 2 ;;
fail) exit 1 ;;
printfail) echo 'half a value'; exit 1 ;;
esac
if [ "$2" = calgate ] && [ "$3" = download ]; then
	cat %(d)s/value.txt
elif [ "$2" = calgate ] && [ "$3" = verify ]; then
	cat "$4" > %(d)s/upload.seen
	stat -c %%a "$4" > %(d)s/upload.mode
	echo "$(dirname "$4")" > %(d)s/upload.dir
	cat %(d)s/calgate.json
else
	cat %(d)s/answer.json
fi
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
		r = { out: out, calls: readfile(c[2] + '/calls.log') ?? '', logged: readfile(c[2] + '/logger.log') ?? '',
		      seen: readfile(c[2] + '/upload.seen'), mode: readfile(c[2] + '/upload.mode'), dir: readfile(c[2] + '/upload.dir') };
	} catch (e) { r = { exception: '' + e }; }
	RES[c[0]] = r;
}
print(sprintf("%J\n", RES));
'''
BIG = "x" * 65537


def cases():
    """(name, applet mode, method, args, report file content or None)"""
    return [
        ("dl", "ok", "unit_env_calgate_download", {}, None),
        ("dl_fail", "fail", "unit_env_calgate_download", {}, None),
        ("dl_unsupported", "usage", "unit_env_calgate_download", {}, None),
        ("dl_printfail", "printfail", "unit_env_calgate_download", {}, None),
        ("verify", "ok", "unit_env_calgate_verify", {"data": VALUE + "\n"}, None),
        ("verify_quote", "ok", "unit_env_calgate_verify", {"data": "a'b\"c $(x) `y`\n"}, None),
        ("verify_num", "ok", "unit_env_calgate_verify", {"data": 5}, None),
        ("verify_none", "ok", "unit_env_calgate_verify", {}, None),
        ("verify_big", "ok", "unit_env_calgate_verify", {"data": BIG}, None),
        ("plan", "ok", "unit_env_envtest_plan", {}, None),
        ("plan_full", "ok", "unit_env_envtest_plan", {"full": True}, None),
        ("plan_rebuild", "ok", "unit_env_envtest_plan", {"rebuild": True}, None),
        ("plan_both", "ok", "unit_env_envtest_plan", {"full": True, "rebuild": True}, None),
        ("plan_badfull", "ok", "unit_env_envtest_plan", {"full": "yes"}, None),
        ("plan_last", "ok", "unit_env_envtest_plan", {}, json.dumps(doc(result="done"))),
        ("plan_last_garbage", "ok", "unit_env_envtest_plan", {}, "nope"),
        ("plan_last_wrongtool", "ok", "unit_env_envtest_plan", {}, json.dumps(doc("unit_env_reset"))),
        ("go", "ok", "unit_env_envtest", {"confirm": "envtest"}, None),
        ("go_full", "ok", "unit_env_envtest", {"confirm": "envtest", "full": True}, None),
        ("go_rebuild", "ok", "unit_env_envtest", {"confirm": "rebuild"}, None),
        ("go_rebuild_full", "ok", "unit_env_envtest", {"confirm": "rebuild", "full": True}, None),
        ("go_noconfirm", "ok", "unit_env_envtest", {}, None),
        ("go_wrongconfirm", "ok", "unit_env_envtest", {"confirm": "yes"}, None),
        ("go_badfull", "ok", "unit_env_envtest", {"confirm": "envtest", "full": 1}, None),
        ("unsupported", "usage", "unit_env_envtest_plan", {}, None),
        ("garbage", "garbage", "unit_env_envtest", {"confirm": "envtest"}, None),
        ("wrongtool", "wrongtool", "unit_env_calgate_verify", {"data": "x"}, None),
    ]


def block_of(src):
    i, j = src.find(MARK[0]), src.find(MARK[1])
    return None if i < 0 or j < 0 or j < i else src[i:j + len(MARK[1])]


def run(a, full, work, block=None):
    orig = block_of(full)
    if orig is None:
        raise Broken("uee_rpc: BROKEN PROBE: the UNIT-ENV-ENVTEST block markers are missing")
    src = full if block is None else full.replace(orig, block)
    i, j = src.find(PATHS[0]), src.find(PATHS[1])
    if i < 0 or j < 0:
        raise Broken("uee_rpc: BROKEN PROBE: UNIT-ENV-ENVTEST-PATHS markers missing")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    specs = []
    for name, mode, method, args, report in cases():
        d = os.path.join(work, name)
        os.makedirs(os.path.join(d, "tmp"))
        open(os.path.join(d, "mode"), "w").write(mode + "\n")
        open(os.path.join(d, "value.txt"), "w").write(VALUE + "\n")
        open(os.path.join(d, "answer.json"), "w").write(json.dumps(doc()) + "\n")
        open(os.path.join(d, "calgate.json"), "w").write(json.dumps(doc("unit_env_calgate", "verified")) + "\n")
        # another tool's document that even carries members named like ours: only the `tool` check tells it apart
        wrong = doc("slot_inspect")
        wrong["unit_env_calgate"] = wrong["unit_env_envtest"] = {"version": 1, "result": "verified"}
        open(os.path.join(d, "wrong.json"), "w").write(json.dumps(wrong) + "\n")
        for fn, body in (("stub", STUB), ("logger", LOGGER)):
            open(os.path.join(d, fn), "w").write(body % {"d": d})
            os.chmod(os.path.join(d, fn), 0o755)
        if report is not None:
            open(os.path.join(d, "report.json"), "w").write(report)
        paths = "%s\nconst UEE_BIN = %s;\nconst UEE_REPORT = %s;\nconst UEE_TMP = %s;\nconst UEE_LOGGER = %s;\nconst UEE_TIMEOUT = 10;\n" % (
            PATHS[0], json.dumps(os.path.join(d, "stub")), json.dumps(os.path.join(d, "report.json")),
            json.dumps(os.path.join(d, "tmp")), json.dumps(os.path.join(d, "logger")))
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
        res = json.loads(p.stdout)
    except ValueError:
        raise Broken("uee_rpc: BROKEN PROBE: the ucode run printed no result: rc %d %s" % (p.returncode, p.stderr[-400:]))
    for name, *_ in cases():                          # the private upload directories left behind
        res.setdefault(name, {})["tmp_left"] = os.listdir(os.path.join(work, name, "tmp"))
    return res


def evaluate(res):
    def out(n):
        return (res.get(n) or {}).get("out") or {}

    def calls(n):
        return ((res.get(n) or {}).get("calls") or "").strip()

    def logged(n):
        return ((res.get(n) or {}).get("logged") or "").strip()
    exc = {n: r["exception"] for n, r in res.items() if isinstance(r, dict) and "exception" in r}
    check("rpc.no_exception", not exc, exc)
    want = {"dl": "unit_env calgate download", "plan": "unit_env envtest --plan --json",
            "plan_full": "unit_env envtest --plan --full --json", "plan_rebuild": "unit_env rebuild --plan --json",
            "go": "unit_env envtest --go --detach --json", "go_full": "unit_env envtest --go --detach --full --json",
            "go_rebuild": "unit_env rebuild --go --detach --json"}
    vc = calls("verify").split(" ")
    check("rpc.argv", all(calls(n) == v for n, v in want.items()) and vc[:3] == ["unit_env", "calgate", "verify"] and
          vc[-1] == "--json" and len(vc) == 5, {n: calls(n) for n in list(want) + ["verify"]})
    check("rpc.download", out("dl") == {"data": VALUE, "length": len(VALUE)}, out("dl"))
    r = res.get("verify") or {}
    rq = res.get("verify_quote") or {}
    check("rpc.upload", r.get("seen") == VALUE + "\n" and (r.get("mode") or "").strip() == "600" and rq.get("seen") ==
          "a'b\"c $(x) `y`\n" and not r.get("tmp_left") and not rq.get("tmp_left") and "/luci-gpon-calgate." in (r.get("dir") or ""),
          {k: r.get(k) for k in ("seen", "mode", "tmp_left", "dir")})
    check("rpc.doc_passed", out("plan") == {"plan": doc(), "last": None} and out("go") == doc() and
          out("verify") == doc("unit_env_calgate", "verified"), (out("plan"), out("go"), out("verify")))
    check("rpc.last", out("plan_last").get("last") == doc(result="done") and out("plan_last_garbage").get("last") is None and
          out("plan_last_wrongtool").get("last") is None and "last" in out("plan_last_garbage"),
          (out("plan_last"), out("plan_last_garbage")))
    bad = ("verify_num", "verify_none", "plan_both", "plan_badfull", "go_rebuild_full", "go_noconfirm", "go_wrongconfirm", "go_badfull")
    check("rpc.bad_args", all(out(n) == {"error": "bad_args"} and calls(n) == "" for n in bad) and
          out("verify_big") == {"error": "too_big"} and calls("verify_big") == "", {n: (out(n), calls(n)) for n in bad + ("verify_big",)})
    check("rpc.logged", "test requested" in logged("go") and "rebuild requested" in logged("go_rebuild") and
          all(logged(n) == "" for n in ("dl", "verify", "plan", "go_noconfirm")),
          {n: logged(n) for n in ("go", "go_rebuild", "dl", "verify", "plan", "go_noconfirm")})
    check("rpc.unsupported", out("unsupported").get("error") == "unsupported" and
          out("dl_unsupported").get("error") == "unsupported", (out("unsupported"), out("dl_unsupported")))
    check("rpc.download_failed", out("dl_fail").get("error") == "failed" and "data" not in out("dl_fail") and
          out("dl_printfail").get("error") == "failed" and "data" not in out("dl_printfail"), (out("dl_fail"), out("dl_printfail")))
    check("rpc.garbage", out("garbage").get("error") == "failed", out("garbage"))
    check("rpc.wrong_tool", out("wrongtool").get("error") == "failed", out("wrongtool"))


def static_checks(a):
    acl = json.load(open(a.acl))["luci-app-gpon"]
    r, w = acl["read"]["ubus"]["luci.gpon"], acl["write"]["ubus"]["luci.gpon"]
    check("rpc.acl", "unit_env_envtest_plan" in r and "unit_env_envtest_plan" not in w and
          all(m in w and m not in r for m in ("unit_env_calgate_download", "unit_env_calgate_verify", "unit_env_envtest")))

    # W909 (TASKS #658, W903 F12): the block starts the applet only through the plugin's EXEC block (omng_doc / exec_argv: a
    # fixed argv, every word shell-quoted) — no popen / system of its own
    full = plugin_text(a.plugin)
    code = "\n".join(l for l in (block_of(full) or "").splitlines() if not l.lstrip().startswith("//"))
    procs = re.findall(r"\b(popen|system)\s*\(", code)
    calls = re.findall(r"\b(omng_doc|exec_argv)\((\w+), \[([^\]]*)\]", code)
    check("rpc.static_exec", not procs and calls == [("omng_doc", "UEE_BIN", " 'unit_env', ...words, '--json' "), ("exec_argv", "UEE_BIN", " 'unit_env', 'calgate', 'download' ")], {"procs": procs, "calls": calls})


MUTANTS = [
    ("if ((confirm !== 'envtest' && confirm !== 'rebuild') || (full != null && type(full) != 'bool') || (full && confirm !== 'envtest'))",
     "if (full != null && type(full) != 'bool')", "rpc.bad_args"),
    ("return uee_run([ confirm, '--go', '--detach', ...(full ? [ '--full' ] : []) ], 'unit_env_envtest');",
     "return uee_run([ confirm, '--go', ...(full ? [ '--full' ] : []) ], 'unit_env_envtest');", "rpc.argv"),
    ("\tif (length(data) > UEE_UPLOAD_MAX)\n\t\treturn { error: 'too_big' };\n", "", "rpc.bad_args"),
    ("const h = open(f, 'w', 0600);", "const h = open(f, 'w', 0644);", "rpc.upload"),
    ("\ttmp_free(tmp);\n", "", "rpc.upload"),
    ("\tif (substr(out, -1) == '\\n')\n\t\tout = substr(out, 0, length(out) - 1);\n", "", "rpc.download"),
    ("\tif (rc != 0 || !length(out))\n", "\tif (!length(out))\n", "rpc.download_failed"),
    ("@full:d.tool == tool && type(d[tool]) == 'object') ? d : null;", "type(d) == 'object') ? d : null;", "rpc.wrong_tool"),
    ("return { error: (rc == 2) ? 'unsupported' : 'failed', rc: rc };\n\treturn r.d;", "return { error: 'failed', rc: rc };\n\treturn r.d;",
     "rpc.unsupported"),
    ("if (type(last) != 'object' || last.tool != 'unit_env_envtest')", "if (type(last) != 'object')", "rpc.last"),
    ("(rebuild != null && type(rebuild) != 'bool') || (full && rebuild))", "(rebuild != null && type(rebuild) != 'bool'))", "rpc.bad_args"),
    ("\trun(sprintf('%s %s', UEE_LOGGER,", "\tif (0) run(sprintf('%s %s', UEE_LOGGER,", "rpc.logged"),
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
        print("uee_rpc: BROKEN PROBE: no %s or no %s/usr/bin/ucode" % (a.qemu, a.root))
        return 2
    full = plugin_text(a.plugin)
    try:
        evaluate(run(a, full, a.work))
        static_checks(a)
        if FAILS:
            print("uee_rpc: %d failed: %s" % (len(FAILS), " ".join(FAILS)))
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
                        print("uee_rpc: BROKEN PROBE: mutant needle %r occurs %d times" % (n, (mfull if whole else mblk).count(n)))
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
                print("uee_rpc: %d mutant(s) survived" % len(survived))
                return 1
    except Broken as e:
        print(str(e))
        return 2
    print("uee_rpc: all checks passed%s" % (" (+ %d mutants caught)" % len(MUTANTS) if a.mutants else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
