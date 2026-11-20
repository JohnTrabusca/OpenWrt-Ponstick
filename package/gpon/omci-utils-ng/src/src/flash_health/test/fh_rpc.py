#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""fh_rpc.py — luci.gpon's FLASH-HEALTH block (rpcd `flash_health`) in the TARGET's ucode under qemu (TASKS #607 item 2).

    fh_rpc.py --plugin <luci.gpon> --acl <luci-app-gpon.json> --root <rootfs with usr/bin/ucode> [--qemu Q] --work <dir>
              [--mutants]

The WHOLE plugin is loaded (loadfile(...)()['luci.gpon'].flash_health.call), its FLASH-HEALTH-PATHS lines pointed at a STUB
applet (a shell script run through the target's busybox) that logs its argv and prints a canned document, garbage, a
document of another tool, or sleeps past the timeout. Checks (named rpc.*):
  argv          the applet ran as `<bin> flash_health --json --scan <mode>`: none when the argument is absent, each of
                none / linux / all passed through
  doc_passed    the reply IS the applet's document, unchanged (the W25Q128 / no-door documents too: their `available` /
                `supported` false are answers, not errors)
  bad_args      a scan outside none/linux/all (a shell metacharacter, a number) -> {error:'bad_args'}, the applet not run
  no_injection  the shell-metacharacter case's payload (`all; touch <case>/INJECTED` — harmless, never a power-state command)
                left no marker: nothing handed the argument to a shell
  timeout / garbage / wrong_tool   -> {error:'timeout'|'failed'}
  acl_read_only the ACL grants flash_health under read, not write
  static_read_only  the block starts no process but the applet (one popen of a fixed format), opens nothing for writing
--mutants: each mutation of the block must make its NAMED check fail (the unmutated block passes first).
rc 0 pass · 1 a check failed / a mutant survived · 2 BROKEN PROBE (no ucode/qemu/root, a block marker missing)
LIMITS: the method is called directly (M.flash_health.call), not through rpcd/ubus (the ACL is checked as text, and rpcd's own
argument typing is not exercised); the stub is not the real applet (fh_sbx.py covers it); `time()` has 1 s resolution, so the
timeout case uses FH_TIMEOUT = 2 with a 6 s sleep.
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

MARK = ("// FLASH-HEALTH-BEGIN", "// FLASH-HEALTH-END")
PATHS = ("// FLASH-HEALTH-PATHS BEGIN", "// FLASH-HEALTH-PATHS END")
FAILS = []
QUIET = [False]
INJECTED = set()   # the cases whose injected command ran (run() fills it: <case>/INJECTED exists)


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


def doc(tool="flash_health", available=True):
    return {"schema": "omci-ng/1", "tool": tool, "version": "stub", "pid": 1,
            "flash_health": {"version": 1, "available": available, "reason": None if available else "no_door",
                             "supported": available, "part": "s25fl128s1" if available else None, "scan": None,
                             "errors": [] if available else ["no_door"]},
            "uptime_s": 0, "updated_s": 0}


STUB = r'''#!/bin/sh
echo "$*" >> %(d)s/calls.log
m=$(cat %(d)s/mode 2>/dev/null)
case "$m" in
sleep) sleep 6; echo '{}' ;;
garbage) echo 'not json at all' ;;
wrongtool) cat %(d)s/wrong.json ;;
absent) cat %(d)s/absent.json; exit 1 ;;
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
		const out = M.flash_health.call({ args: c[3] });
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
        ("none", "ok", {"scan": "none"}, 10),
        ("linux", "ok", {"scan": "linux"}, 10),
        ("all", "ok", {"scan": "all"}, 10),
        ("absent", "absent", {"scan": "linux"}, 10),
        # a metacharacter + a HARMLESS, DETECTABLE command: @D@ becomes the case's own sandbox dir (run()), so a block that hands
        # the argument to a shell leaves <case>/INJECTED behind — rpc.no_injection. Never a power-state command: until
        # 2026-10-14 the payload was `all` + a semicolon + the reboot command, which a mutant ran on the HOST (qemu's host-path fallback) and rebooted the laptop
        # (tools/test_payload_check.py, `make check`, now refuses such a payload anywhere in the tests)
        ("bad_shell", "ok", {"scan": "all; touch @D@/INJECTED"}, 10),
        ("bad_word", "ok", {"scan": "everything"}, 10),
        ("bad_type", "ok", {"scan": 3}, 10),
        ("timeout", "sleep", {}, 2),
        ("garbage", "garbage", {}, 10),
        ("wrongtool", "wrongtool", {}, 10),
    ]


def block_of(src):
    i, j = src.find(MARK[0]), src.find(MARK[1])
    if i < 0 or j < 0 or j < i:
        return None
    return src[i:j + len(MARK[1])]


def run(a, full, work, block=None):
    orig = block_of(full)
    if orig is None:
        raise Broken("fh_rpc: BROKEN PROBE: the FLASH-HEALTH block markers are missing")
    src = full if block is None else full.replace(orig, block)
    i, j = src.find(PATHS[0]), src.find(PATHS[1])
    if i < 0 or j < 0:
        raise Broken("fh_rpc: BROKEN PROBE: FLASH-HEALTH-PATHS markers missing")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    specs = []
    for name, mode, args, tmo in cases():
        d = os.path.join(work, name)
        os.makedirs(d)
        open(os.path.join(d, "mode"), "w").write(mode + "\n")
        open(os.path.join(d, "answer.json"), "w").write(json.dumps(doc()) + "\n")
        open(os.path.join(d, "absent.json"), "w").write(json.dumps(doc(available=False)) + "\n")
        open(os.path.join(d, "wrong.json"), "w").write(json.dumps(doc("uboot_inspect")) + "\n")
        stub = os.path.join(d, "stub")
        open(stub, "w").write(STUB % {"d": d})
        os.chmod(stub, 0o755)
        paths = "%s\nconst FH_BIN = %s;\nconst FH_TIMEOUT = %d;\n" % (PATHS[0], json.dumps(stub), tmo)
        pp = os.path.join(d, "luci.gpon")
        write_plugin(src[:i] + paths + src[j:], pp)
        args = {k: (v.replace("@D@", d) if isinstance(v, str) else v) for k, v in args.items()}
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
        raise Broken("fh_rpc: BROKEN PROBE: the ucode run printed no result: rc %d %s" % (p.returncode, p.stderr[-400:]))
    # did a shell run a case's injected command? (the bad_shell payload touches <case>/INJECTED)
    INJECTED.clear()
    INJECTED.update(n for n, _pp, d, _a in specs if os.path.exists(os.path.join(d, "INJECTED")))
    return res


def evaluate(res):
    def out(n):
        return (res.get(n) or {}).get("out") or {}

    def calls(n):
        return ((res.get(n) or {}).get("calls") or "").strip()
    exc = {n: r["exception"] for n, r in res.items() if isinstance(r, dict) and "exception" in r}
    check("rpc.no_exception", not exc, exc)
    check("rpc.argv", calls("default") == "flash_health --json --scan none" and calls("none") == "flash_health --json --scan none"
          and calls("linux") == "flash_health --json --scan linux" and calls("all") == "flash_health --json --scan all",
          {n: calls(n) for n in ("default", "none", "linux", "all")})
    check("rpc.doc_passed", out("default") == doc() and out("linux") == doc() and out("absent") == doc(available=False),
          (out("default"), out("absent")))
    check("rpc.bad_args", all(out(n) == {"error": "bad_args"} and calls(n) == "" for n in ("bad_shell", "bad_word", "bad_type")),
          {n: (out(n), calls(n)) for n in ("bad_shell", "bad_word", "bad_type")})
    check("rpc.no_injection", not INJECTED, "a shell ran the injected command of: %s" % sorted(INJECTED))
    check("rpc.timeout", out("timeout").get("error") == "timeout", out("timeout"))
    check("rpc.garbage", out("garbage").get("error") == "failed", out("garbage"))
    check("rpc.wrong_tool", out("wrongtool").get("error") == "failed", out("wrongtool"))


def static_checks(a, full):
    acl = json.load(open(a.acl))["luci-app-gpon"]
    check("rpc.acl_read_only", "flash_health" in acl["read"]["ubus"]["luci.gpon"] and
          "flash_health" not in acl["write"]["ubus"]["luci.gpon"])
    blk = block_of(full) or ""
    code = "\n".join(l for l in blk.splitlines() if not l.lstrip().startswith("//"))
    # W909 (TASKS #658, W903 F12): the block starts the applet only through the plugin's EXEC block (omng_doc: a fixed argv,
    # every word shell-quoted by exec_argv) — no popen / system of its own
    procs = re.findall(r"\b(popen|system)\s*\(", code)
    calls = re.findall(r"\b(omng_doc|exec_argv)\((\w+), \[([^\]]*)\]", code)
    bad = [x for x in ("fw_setenv", "mtd ", "'w'", '"w"', "writefile", "unlink(", "rename(", "mkdir(", "system(") if x in code]
    check("rpc.static_read_only", not procs and calls == [("omng_doc", "FH_BIN", " 'flash_health', '--json', '--scan', mode ")] and
          not bad and not re.search(r"(?<![\w.])open\(", code), {"procs": procs, "calls": calls, "bad": bad})


# each mutation (needle in the block -> replacement) must make its NAMED check fail
# W909: "@full:" = a needle in the WHOLE plugin (the EXEC block's omng_doc / exec_argv, which the block calls); a tuple of
# (needle, replacement) pairs = one mutant made of several changes
MUTANTS = [
    ("if (type(mode) != 'string' || index(FH_SCANS, mode) < 0)", "if (type(mode) != 'string')", "rpc.bad_args"),
    # judged by the injection MARKER: the unchecked argument AND exec_argv without its quoting — the payload reaches a shell
    ((("if (type(mode) != 'string' || index(FH_SCANS, mode) < 0)", "if (type(mode) != 'string')"),
      ("@full:\tfor (let a in (args ?? []))\n\t\tcmd += ' ' + shellquote(a);", "\tfor (let a in (args ?? []))\n\t\tcmd += ' ' + a;")),
     None, "rpc.no_injection"),
    ("const mode = (scan == null) ? 'none' : scan;", "const mode = scan;", "rpc.argv"),
    ("@full:d.tool == tool && type(d[tool]) == 'object') ? d : null;", "type(d) == 'object') ? d : null;", "rpc.wrong_tool"),
    ("@full:timed_out: mono() - t0 >= secs - 1", "timed_out: false", "rpc.timeout"),
    ("\treturn d;\n}", "\treturn { rc: r.rc, flash_health: d.flash_health };\n}", "rpc.doc_passed"),
    ("const FH_SCANS = [ 'none', 'linux', 'all' ];", "const FH_SCANS = [ 'none', 'linux' ];", "rpc.argv"),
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
        print("fh_rpc: BROKEN PROBE: no %s or no %s/usr/bin/ucode" % (a.qemu, a.root))
        return 2
    full = plugin_text(a.plugin)
    try:
        evaluate(run(a, full, a.work))
        static_checks(a, full)
        if FAILS:
            print("fh_rpc: %d failed: %s" % (len(FAILS), " ".join(FAILS)))
            return 1
        if a.mutants:
            orig = block_of(full)
            survived = []
            for needle, repl, want in MUTANTS:
                mfull, mblk = full, orig
                for n, r in (needle if isinstance(needle, tuple) else ((needle, repl),)):
                    whole = n.startswith("@full:")
                    n = n[6:] if whole else n
                    if (mfull if whole else mblk).count(n) != 1 or (whole and orig.count(n)):
                        print("fh_rpc: BROKEN PROBE: mutant needle %r occurs %d times" % (n, (mfull if whole else mblk).count(n)))
                        return 2
                    if whole:
                        mfull = mfull.replace(n, r)
                    else:
                        mblk = mblk.replace(n, r)
                mfull = mfull.replace(orig, mblk)
                needle = " + ".join(x[0] for x in needle) if isinstance(needle, tuple) else needle
                del FAILS[:]
                QUIET[0] = True
                w = os.path.join(a.work, "mut")
                evaluate(run(a, mfull, w))
                QUIET[0] = False
                ok = want in FAILS
                print("%s mutant %-45s -> %s" % ("ok  " if ok else "FAIL", needle[:45].replace("\n", " "), want if ok else
                                                 "survived (%s)" % FAILS))
                if not ok:
                    survived.append(needle)
            del FAILS[:]
            if survived:
                print("fh_rpc: %d mutant(s) survived" % len(survived))
                return 1
    except Broken as e:
        print(str(e))
        return 2
    print("fh_rpc: all checks passed%s" % (" (+ %d mutants caught)" % len(MUTANTS) if a.mutants else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
