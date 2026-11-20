#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sid_rpc.py — luci.gpon's STICK-ID block (rpcd `stick_id`) in the TARGET's ucode under qemu (TASKS #640, W847).

    sid_rpc.py --plugin <luci.gpon> --acl <luci-app-gpon.json> --root <rootfs with usr/bin/ucode> [--qemu Q] --work <dir>
               [--mutants]

The WHOLE plugin is loaded (loadfile(...)()['luci.gpon'].stick_id.call), its STICK-ID-PATHS lines pointed at a STUB applet
(a shell script run through the target's busybox) that logs its argv and prints a canned document, garbage, a document of
another tool, one without its `errors` list, or sleeps past the timeout. Checks (named rpc.*):
  argv          the applet ran as `<bin> stick_id --json`, once per call; the call's arguments (none are declared) never
                reach it
  doc_passed    the reply IS the applet's document, unchanged (one with errors — env_unreadable — too: an answer, not a failure)
  timeout / garbage / wrong_tool / no_errors   -> {error:'timeout'|'failed'}
  acl_read_only the ACL grants stick_id under read, not write
  static_read_only  the block starts no process but the applet (one popen of a fixed format), opens nothing for writing
--mutants: each mutation of the block must make its NAMED check fail (the unmutated block passes first).
rc 0 pass · 1 a check failed / a mutant survived · 2 BROKEN PROBE (no ucode/qemu/root, a block marker missing — e.g. the inner
tree without port_scoping/a4_specs/W847_inner_luci_stick_id.patch: point STICK_ID_LUCI_PLUGIN / _ACL at a patched copy)
LIMITS: the method is called directly (M.stick_id.call), not through rpcd/ubus (the ACL is checked as text); the stub is not
the real applet (sid_test.py covers it); `time()` has 1 s resolution, so the timeout case uses SID_TIMEOUT = 2 with a 6 s sleep.
"""
import argparse, json, os, re, shutil, subprocess, sys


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

MARK = ("// STICK-ID-BEGIN", "// STICK-ID-END")
PATHS = ("// STICK-ID-PATHS BEGIN", "// STICK-ID-PATHS END")
FAILS = []
QUIET = [False]


class Broken(Exception):
    """a BROKEN PROBE line: printed in its place by main(), then rc 2"""


def check(name, cond, detail=""):
    if not cond:
        FAILS.append(name)
        if not QUIET[0]:
            print("FAIL %s %s" % (name, str(detail)[:500]))
    elif not QUIET[0]:
        print("ok   %s" % name)
    return cond


def doc(tool="stick_id", errors=True, with_errors=()):
    sec = {"version": 1, "board": {"verdict": "certain", "id": "sps"}, "eeprom": {"verdict": "emulated"},
           "maker": {"verdict": "factory", "vendor": "HWTC"}, "safety": "not_applicable", "cost_ms": 3}
    if errors:
        sec["errors"] = list(with_errors)
    return {"schema": "omci-ng/1", "tool": tool, "version": "stub", "pid": 1, "stick_id": sec, "uptime_s": 0, "updated_s": 0}


STUB = r'''#!/bin/sh
echo "$*" >> %(d)s/calls.log
m=$(cat %(d)s/mode 2>/dev/null)
case "$m" in
sleep) sleep 6; echo '{}' ;;
garbage) echo 'not json at all' ;;
wrongtool) cat %(d)s/wrong.json ;;
noerrors) cat %(d)s/noerrors.json ;;
envbad) cat %(d)s/envbad.json ;;
*) cat %(d)s/answer.json ;;
esac
'''

UC = r'''
import { readfile } from 'fs';
const RES = {};
for (let c in CASES) {
	let r;
	try {
		const M = loadfile(c[1])()['luci.gpon'];
		const out = M.stick_id.call({ args: c[3] });
		const log = readfile(c[2] + '/calls.log') ?? '';
		r = { out: out, calls: log };
	} catch (e) { r = { exception: '' + e }; }
	RES[c[0]] = r;
}
print(sprintf("%J\n", RES));
'''


def cases():
    """(name, mode, args, timeout)"""
    return [
        ("default", "ok", {}, 10),
        ("args_ignored", "ok", {"x": "1; touch INJECTED"}, 10),
        ("envbad", "envbad", {}, 10),
        ("timeout", "sleep", {}, 2),
        ("garbage", "garbage", {}, 10),
        ("wrongtool", "wrongtool", {}, 10),
        ("noerrors", "noerrors", {}, 10),
    ]


def block_of(src):
    i, j = src.find(MARK[0]), src.find(MARK[1])
    if i < 0 or j < 0 or j < i:
        return None
    return src[i:j + len(MARK[1])]


def run(a, full, work, block=None):
    orig = block_of(full)
    if orig is None:
        raise Broken("sid_rpc: BROKEN PROBE: the STICK-ID block markers are missing in this luci.gpon (the inner patch "
                     "W847_inner_luci_stick_id.patch not applied?)")
    src = full if block is None else full.replace(orig, block)
    i, j = src.find(PATHS[0]), src.find(PATHS[1])
    if i < 0 or j < 0:
        raise Broken("sid_rpc: BROKEN PROBE: STICK-ID-PATHS markers missing")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    specs = []
    for name, mode, args, tmo in cases():
        d = os.path.join(work, name)
        os.makedirs(d)
        open(os.path.join(d, "mode"), "w").write(mode + "\n")
        open(os.path.join(d, "answer.json"), "w").write(json.dumps(doc()) + "\n")
        open(os.path.join(d, "envbad.json"), "w").write(json.dumps(doc(with_errors=["env_unreadable"])) + "\n")
        open(os.path.join(d, "noerrors.json"), "w").write(json.dumps(doc(errors=False)) + "\n")
        open(os.path.join(d, "wrong.json"), "w").write(json.dumps(doc("uboot_inspect")) + "\n")
        stub = os.path.join(d, "stub")
        open(stub, "w").write(STUB % {"d": d})
        os.chmod(stub, 0o755)
        paths = "%s\nconst SID_BIN = %s;\nconst SID_TIMEOUT = %d;\n" % (PATHS[0], json.dumps(stub), tmo)
        pp = os.path.join(d, "luci.gpon")
        write_plugin(src[:i] + paths + src[j:], pp)
        specs.append([name, pp, d, args])
    script = os.path.join(work, "t.uc")
    open(script, "w").write("'use strict';\nconst CASES = %s;\n%s" % (json.dumps(specs), UC))
    ucode = os.path.join(a.root, "usr/bin/ucode")
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    p = subprocess.run([shutil.which(a.qemu), "-cpu", "34Kf", "-L", a.root] + qemu_target.args(a.root) + [ucode, "-L", os.path.join(a.root, "usr/lib/ucode"),
                        script], capture_output=True, text=True, timeout=600, env=env)
    try:
        res = json.loads(p.stdout)
    except ValueError:
        raise Broken("sid_rpc: BROKEN PROBE: the ucode run printed no result: rc %d %s" % (p.returncode, p.stderr[-400:]))
    return res


def evaluate(res):
    def out(n):
        return (res.get(n) or {}).get("out") or {}

    def calls(n):
        return ((res.get(n) or {}).get("calls") or "").strip()
    exc = {n: r["exception"] for n, r in res.items() if isinstance(r, dict) and "exception" in r}
    check("rpc.no_exception", not exc, exc)
    check("rpc.argv", calls("default") == "stick_id --json" and calls("args_ignored") == "stick_id --json",
          {n: calls(n) for n in ("default", "args_ignored")})
    check("rpc.doc_passed", out("default") == doc() and out("args_ignored") == doc() and
          out("envbad") == doc(with_errors=["env_unreadable"]), (out("default"), out("envbad")))
    check("rpc.timeout", out("timeout").get("error") == "timeout", out("timeout"))
    check("rpc.garbage", out("garbage").get("error") == "failed", out("garbage"))
    check("rpc.wrong_tool", out("wrongtool").get("error") == "failed", out("wrongtool"))
    check("rpc.no_errors", out("noerrors").get("error") == "failed", out("noerrors"))


def static_checks(a, full):
    acl = json.load(open(a.acl))["luci-app-gpon"]
    check("rpc.acl_read_only", "stick_id" in acl["read"]["ubus"]["luci.gpon"] and
          "stick_id" not in acl["write"]["ubus"]["luci.gpon"])
    blk = block_of(full) or ""
    code = "\n".join(l for l in blk.splitlines() if not l.lstrip().startswith("//"))
    # W909 (TASKS #658, W903 F12): the block starts the applet only through the plugin's EXEC block (omng_doc: a fixed argv,
    # every word shell-quoted by exec_argv) — no popen / system of its own
    procs = re.findall(r"\b(popen|system)\s*\(", code)
    calls = re.findall(r"\b(omng_doc|exec_argv)\((\w+), \[([^\]]*)\]", code)
    bad = [x for x in ("fw_setenv", "mtd ", "'w'", '"w"', "writefile", "unlink(", "rename(", "mkdir(", "system(") if x in code]
    check("rpc.static_read_only", not procs and calls == [("omng_doc", "SID_BIN", " 'stick_id', '--json' ")] and not bad and
          not re.search(r"(?<![\w.])open\(", code), {"procs": procs, "calls": calls, "bad": bad})


# each mutation (needle in the block -> replacement) must make its NAMED check fail
# "@full:" = a needle in the WHOLE plugin (W909: the EXEC block's omng_doc / exec_argv, which the block calls)
MUTANTS = [
    ("@full:d.tool == tool && type(d[tool]) == 'object') ? d : null;", "type(d) == 'object') ? d : null;", "rpc.wrong_tool"),
    ("d == null || type(d.stick_id.errors) != 'array'", "d == null", "rpc.no_errors"),
    ("@full:timed_out: mono() - t0 >= secs - 1", "timed_out: false", "rpc.timeout"),
    ("\treturn d;\n}", "\treturn { rc: r.rc, stick_id: d.stick_id };\n}", "rpc.doc_passed"),
    ("[ 'stick_id', '--json' ]", "[ 'stick_id' ]", "rpc.argv"),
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
        print("sid_rpc: BROKEN PROBE: no %s or no %s/usr/bin/ucode" % (a.qemu, a.root))
        return 2
    full = plugin_text(a.plugin)
    try:
        evaluate(run(a, full, a.work))
        static_checks(a, full)
        if FAILS:
            print("sid_rpc: %d failed: %s" % (len(FAILS), " ".join(FAILS)))
            return 1
        if a.mutants:
            orig = block_of(full)
            survived = []
            for needle, repl, want in MUTANTS:
                whole = needle.startswith("@full:")
                n = needle[6:] if whole else needle
                if (full if whole else orig).count(n) != 1:
                    print("sid_rpc: BROKEN PROBE: mutant needle %r occurs %d times" % (needle, (full if whole else orig).count(n)))
                    return 2
                del FAILS[:]
                QUIET[0] = True
                w = os.path.join(a.work, "mut")
                evaluate(run(a, full.replace(n, repl), w) if whole else run(a, full, w, orig.replace(n, repl)))
                QUIET[0] = False
                ok = want in FAILS
                print("%s mutant %-45s -> %s" % ("ok  " if ok else "FAIL", needle[:45].replace("\n", " "), want if ok else
                                                 "survived (%s)" % FAILS))
                if not ok:
                    survived.append(needle)
            del FAILS[:]
            if survived:
                print("sid_rpc: %d mutant(s) survived" % len(survived))
                return 1
    except Broken as e:
        print(str(e))
        return 2
    print("sid_rpc: all checks passed%s" % (" (+ %d mutants caught)" % len(MUTANTS) if a.mutants else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
