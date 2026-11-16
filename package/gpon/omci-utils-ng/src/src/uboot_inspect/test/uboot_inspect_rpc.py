#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""uboot_inspect_rpc.py — luci.gpon's UBOOT-INSPECT block (rpcd `uboot_inspect`) in the TARGET's ucode under qemu (TASKS #531
item 16).

    uboot_inspect_rpc.py --plugin <luci.gpon> --acl <luci-app-gpon.json> --root <rootfs with usr/bin/ucode> [--qemu Q]
                         --work <dir> [--mutants]

The WHOLE plugin is loaded (loadfile(...)()['luci.gpon'].uboot_inspect.call), its UBOOT-INSPECT-PATHS lines and UBOOT-PATHS'
UBOOT_PRINTENV line pointed at a sandbox: a fake /sys/class/mtd (name/offset/size files), fake /dev/mtdN files, a STUB applet
(a shell script run through the target's busybox) that logs its argv and prints a canned document, garbage, a document of
another tool, or sleeps past the timeout, and a STUB fw_printenv that prints a canned env (or fails, or warns "Bad CRC").
Checks (named rpc.*):
  dev_choice         the mtd at offset 0 named "uboot" (not the bigger whole-flash device at offset 0, not mtdNro); without
                     a "uboot" name the SMALLEST at offset 0
  argv               the applet ran as `<bin> uboot_inspect <devdir>/mtdN`
  doc_passed         the reply carries the applet's document unchanged, and `defaults` = its default_env.count
  diff               against the canned defaults: changed / added / removed with the right default and value per class,
                     same = the unchanged count, a variable equal to its default absent from diff
  secrets_shown      (D38, W815: until then secrets_withheld) a UBOOT_SECRETS name (changed or added) carries its running
                     VALUE + its length — nothing on the unit is hidden from its owner; an unknown name carries value null +
                     its length (its value on click, uboot_value); a known name carries its value (uboot_state's own rule)
  env_unreadable     fw_printenv failing -> env.readable false + error, diff [], same null; the document still returned
  bad_crc            fw_printenv's "Bad CRC" warning -> env.bad_crc true
  no_partition       nothing at offset 0 -> {error:'no_partition'}, the applet not run
  timeout / garbage / wrong_tool   -> {error:'timeout'|'failed'}
  acl_read_only      the ACL grants uboot_inspect under read, not write
  static_read_only   the block starts no process but the applet and fw_printenv, opens nothing for writing, names no env writer
--mutants: each mutation of the block must make its NAMED check fail (the unmutated block passes first).
rc 0 pass · 1 a check failed / a mutant survived · 2 BROKEN PROBE (no ucode/qemu/root, a block marker missing)
LIMITS: the method is called directly (M.uboot_inspect.call), not through rpcd/ubus (the ACL is checked as text); the stubs
are not the real programs (uboot_inspect_test.py covers the applet; fw_printenv's real output format is uboot_state's, which
this block parses the same way); `time()` has 1 s resolution, so the timeout case uses UBI_TIMEOUT = 2 with a 6 s sleep.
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

MARK = ("// UBOOT-INSPECT-BEGIN", "// UBOOT-INSPECT-END")
PATHS = ("// UBOOT-INSPECT-PATHS BEGIN", "// UBOOT-INSPECT-PATHS END")
PRINTENV_LINE = re.compile(r"^const UBOOT_PRINTENV = .*;$", re.M)
FAILS = []
QUIET = [False]
SECRET_VALUES = ["SECRETPW0000", "de:ad:be:ef:00:01", "HWTCCANARY99"]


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


DEFAULTS = [("bootcmd", "run flash_flash"), ("bootdelay", "5"), ("loads_echo", ""), ("ethaddr", "ac:9a:96:00:00:00"),
            ("max_kernel_size", "180000"), ("asc0", "0"), ("bootdelay", "3")]      # a repeated name: the last one counts
ENV_TEXT = ("bootcmd=run flash_flash\nbootdelay=3\nethaddr=de:ad:be:ef:00:01\nmax_kernel_size=300000\nasc0=0\n"
            "nPassword=SECRETPW0000\nnSerial=HWTCCANARY99\nreboottry=0\nfoo_unknown=bar\n")


def doc(tool="uboot_inspect"):
    return {"schema": "omci-ng/1", "tool": tool, "version": "stub", "pid": 1,
            "uboot_inspect": {"dev": "x", "default_env": {"offset": 1, "bytes": 2, "count": len(DEFAULTS), "trimmed": False,
                                               "entries": [{"name": k, "value": v} for k, v in DEFAULTS]},
                   "errors": []}, "uptime_s": 0, "updated_s": 0}


STUB = r'''#!/bin/sh
echo "$*" >> %(d)s/calls.log
m=$(cat %(d)s/mode 2>/dev/null)
case "$m" in
sleep) sleep 6; echo '{}' ;;
garbage) echo 'not json at all' ;;
wrongtool) cat %(d)s/wrong.json ;;
*) cat %(d)s/answer.json ;;
esac
'''
PRINTENV = r'''#!/bin/sh
echo "$*" >> %(d)s/printenv.log
m=$(cat %(d)s/envmode 2>/dev/null)
case "$m" in
fail) echo "bootcmd=x"; echo "fw_printenv: cannot open" >&2; exit 1 ;;
badcrc) echo "Warning: Bad CRC, using default environment" >&2; cat %(d)s/env.txt ;;
*) cat %(d)s/env.txt ;;
esac
'''

UC = r'''
import { readfile } from 'fs';
const RES = {};
for (let c in CASES) {
	let r;
	try {
		const M = loadfile(c[1])()['luci.gpon'];
		const out = M.uboot_inspect.call({ args: {} });
		const log = readfile(c[2] + '/calls.log') ?? '';
		r = { out: out, calls: log };
	} catch (e) { r = { exception: '' + e }; }
	RES[c[0]] = r;
}
print(sprintf("%J\n", RES));
'''

STD_PARTS = [("mtd0", 0, 0x40000, "uboot"), ("mtd1", 0x40000, 0x80000, "uboot_env"), ("mtd6", 0, 0x1000000, "sflash"),
             ("mtd7", 0, 0x10000, "spl"), ("mtd0ro", None, None, None)]


def cases():
    """(name, mode, envmode, parts, timeout)"""
    return [
        ("std", "ok", "ok", STD_PARTS, 10),
        ("noname", "ok", "ok", [("mtd3", 0, 0x1000000, "sflash"), ("mtd2", 0, 0x40000, "spi0.0-boot"),
                                ("mtd4", 0, 0x40000, "boot-copy"), ("mtd1", 0x40000, 0x80000, "env")], 10),
        ("envfail", "ok", "fail", STD_PARTS, 10),
        ("badcrc", "ok", "badcrc", STD_PARTS, 10),
        ("nopart", "ok", "ok", [("mtd1", 0x40000, 0x80000, "uboot_env")], 10),
        ("timeout", "sleep", "ok", STD_PARTS, 2),
        ("garbage", "garbage", "ok", STD_PARTS, 10),
        ("wrongtool", "wrongtool", "ok", STD_PARTS, 10),
    ]


def block_of(src):
    i, j = src.find(MARK[0]), src.find(MARK[1])
    if i < 0 or j < 0 or j < i:
        return None
    return src[i:j + len(MARK[1])]


def run(a, full, work, block=None):
    orig = block_of(full)
    if orig is None:
        raise Broken("uboot_inspect_rpc: BROKEN PROBE: the UBOOT-INSPECT block markers are missing")
    src = full if block is None else full.replace(orig, block)
    if len(PRINTENV_LINE.findall(src)) != 1:
        raise Broken("uboot_inspect_rpc: BROKEN PROBE: UBOOT-PATHS' UBOOT_PRINTENV line not found exactly once")
    i, j = src.find(PATHS[0]), src.find(PATHS[1])
    if i < 0 or j < 0:
        raise Broken("uboot_inspect_rpc: BROKEN PROBE: UBOOT-INSPECT-PATHS markers missing")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    specs = []
    for name, mode, envmode, parts, tmo in cases():
        d = os.path.join(work, name)
        os.makedirs(os.path.join(d, "dev"))
        for n, off, size, label in parts:
            sd = os.path.join(d, "sys", n)
            os.makedirs(sd)
            if off is not None:
                open(os.path.join(sd, "offset"), "w").write("%d\n" % off)
                open(os.path.join(sd, "size"), "w").write("%d\n" % size)
                open(os.path.join(sd, "name"), "w").write("%s\n" % label)
            open(os.path.join(d, "dev", n), "wb").write(b"\xff" * 16)
        open(os.path.join(d, "mode"), "w").write(mode + "\n")
        open(os.path.join(d, "envmode"), "w").write(envmode + "\n")
        open(os.path.join(d, "answer.json"), "w").write(json.dumps(doc()) + "\n")
        open(os.path.join(d, "wrong.json"), "w").write(json.dumps(doc("slot_inspect")) + "\n")
        open(os.path.join(d, "env.txt"), "w").write(ENV_TEXT)
        stub = os.path.join(d, "stub")
        open(stub, "w").write(STUB % {"d": d})
        pe = os.path.join(d, "fw_printenv")
        open(pe, "w").write(PRINTENV % {"d": d})
        os.chmod(stub, 0o755)
        os.chmod(pe, 0o755)
        paths = ("%s\nconst UBI_BIN = %s;\nconst UBI_SYSMTD = %s;\nconst UBI_DEVDIR = %s;\nconst UBI_TIMEOUT = %d;\n" % (
            PATHS[0], json.dumps(stub), json.dumps(os.path.join(d, "sys")), json.dumps(os.path.join(d, "dev")), tmo))
        csrc = src[:i] + paths + src[j:]
        csrc = PRINTENV_LINE.sub(lambda m: "const UBOOT_PRINTENV = %s;" % json.dumps(pe), csrc)
        pp = os.path.join(d, "luci.gpon")
        write_plugin(csrc, pp)
        specs.append([name, pp, d])
    script = os.path.join(work, "t.uc")
    open(script, "w").write("'use strict';\nconst CASES = %s;\n%s" % (json.dumps(specs), UC))
    ucode = os.path.join(a.root, "usr/bin/ucode")
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    p = subprocess.run([shutil.which(a.qemu), "-cpu", "34Kf", "-L", a.root] + qemu_target.args(a.root) + [ucode, "-L", os.path.join(a.root, "usr/lib/ucode"),
                        script], capture_output=True, text=True, timeout=600, env=env)
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise Broken("uboot_inspect_rpc: BROKEN PROBE: the ucode run printed no result: rc %d %s" % (p.returncode, p.stderr[-400:]))


def evaluate(res, work):
    def out(n):
        return (res.get(n) or {}).get("out") or {}

    def calls(n):
        return (res.get(n) or {}).get("calls") or ""
    exc = {n: r["exception"] for n, r in res.items() if isinstance(r, dict) and "exception" in r}
    check("rpc.no_exception", not exc, exc)
    o = out("std")
    check("rpc.dev_choice", o.get("dev") == "mtd0" and out("noname").get("dev") == "mtd2", (o.get("dev"), out("noname").get("dev")))
    check("rpc.argv", calls("std").strip() == "uboot_inspect %s/std/dev/mtd0" % work, calls("std"))
    check("rpc.doc_passed", o.get("doc") == doc() and o.get("defaults") == len(DEFAULTS), o.get("defaults"))
    diff = {e.get("name"): e for e in (o.get("diff") or [])}
    want = {
        "loads_echo": {"name": "loads_echo", "status": "removed", "class": "unknown", "default": "", "value": None, "length": None},
        "ethaddr": {"name": "ethaddr", "status": "changed", "class": "secret", "default": "ac:9a:96:00:00:00",
                    "value": "de:ad:be:ef:00:01", "length": 17},
        "max_kernel_size": {"name": "max_kernel_size", "status": "changed", "class": "known", "default": "180000",
                            "value": "300000", "length": 6},
        "foo_unknown": {"name": "foo_unknown", "status": "added", "class": "unknown", "default": None, "value": None, "length": 3},
        "nPassword": {"name": "nPassword", "status": "added", "class": "secret", "default": None, "value": "SECRETPW0000", "length": 12},
        "nSerial": {"name": "nSerial", "status": "added", "class": "secret", "default": None, "value": "HWTCCANARY99", "length": 12},
        "reboottry": {"name": "reboottry", "status": "added", "class": "known", "default": None, "value": "0", "length": 1},
    }
    order = [e.get("name") for e in (o.get("diff") or [])]
    check("rpc.diff", diff == want and o.get("same") == 3 and order == ["loads_echo", "ethaddr", "max_kernel_size", "foo_unknown",
                                                                      "nPassword", "nSerial", "reboottry"] and
          o.get("env") == {"readable": True, "bad_crc": False, "count": 9}, {"diff": order, "same": o.get("same"),
                                                                            "env": o.get("env"), "bad": {k: v for k, v in diff.items()
                                                                                                         if want.get(k) != v}})
    check("rpc.secrets_shown", [diff.get(k, {}).get("value") for k in ("ethaddr", "nPassword", "nSerial")] == \
          ["de:ad:be:ef:00:01", "SECRETPW0000", "HWTCCANARY99"] and diff.get("foo_unknown", {}).get("value") is None
          and diff.get("max_kernel_size", {}).get("value") == "300000",
          [diff.get(k, {}).get("value") for k in ("ethaddr", "nPassword", "nSerial", "foo_unknown")])
    o = out("envfail")
    check("rpc.env_unreadable", o.get("env", {}).get("readable") is False and o.get("env", {}).get("error") == "fw_printenv rc 1" and
          o.get("diff") == [] and o.get("same") is None and o.get("doc") == doc(), o.get("env"))
    check("rpc.bad_crc", out("badcrc").get("env", {}).get("bad_crc") is True and out("std").get("env", {}).get("bad_crc") is False,
          out("badcrc").get("env"))
    check("rpc.no_partition", out("nopart") == {"error": "no_partition"} and calls("nopart") == "", (out("nopart"), calls("nopart")))
    check("rpc.timeout", out("timeout").get("error") == "timeout", out("timeout"))
    check("rpc.garbage", out("garbage").get("error") == "failed", out("garbage"))
    check("rpc.wrong_tool", out("wrongtool").get("error") == "failed", out("wrongtool"))


def static_checks(a, full):
    acl = json.load(open(a.acl))["luci-app-gpon"]
    check("rpc.acl_read_only", "uboot_inspect" in acl["read"]["ubus"]["luci.gpon"] and
          "uboot_inspect" not in acl["write"]["ubus"]["luci.gpon"])
    blk = block_of(full) or ""
    code = "\n".join(l for l in blk.splitlines() if not l.lstrip().startswith("//"))
    # W909 (TASKS #658, W903 F12): the block starts the applet and fw_printenv only through the plugin's EXEC block (fixed
    # argv, every word shell-quoted by exec_argv) — no popen / system of its own
    procs = re.findall(r"\b(popen|system)\s*\(", code)
    calls = re.findall(r"\b(omng_doc|exec_argv)\((\w+), \[([^\]]*)\]", code)
    bad = [x for x in ("fw_setenv", "uboot_set", "config_onu", "mtd ", "'w'", '"w"', "writefile", "unlink(", "rename(", "mkdir(")
           if x in code]
    check("rpc.static_read_only", not procs and calls == [("omng_doc", "UBI_BIN", " 'uboot_inspect', UBI_DEVDIR + '/' + dev "),
                                                          ("exec_argv", "UBOOT_PRINTENV", "")] and not bad and
          not re.search(r"(?<![\w.])open\(", code), {"procs": procs, "calls": calls, "bad": bad})


# each mutation (needle in the block -> replacement) must make its NAMED check fail
MUTANTS = [
    # D38 (W815): the pre-W815 rule — a secret's value withheld (a mask inside the unit) — must fail; and an unknown value sent
    ("value: (c != 'unknown') ? rv : null", "value: (c == 'known') ? rv : null", "rpc.secrets_shown"),
    ("value: (c != 'unknown') ? rv : null", "value: rv", "rpc.secrets_shown"),
    ("== 'uboot') ? 0 : 1", "== 'uboot') ? 1 : 1", "rpc.dev_choice"),
    ("(rank[1] == brank[1] && rank[2] < brank[2])", "(rank[1] == brank[1] && rank[2] > brank[2])", "rpc.dev_choice"),
    ("else if (run[k] !== def[k])", "else if (false)", "rpc.diff"),
    ("push(diff, item(k, 'removed'));", "same++;", "rpc.diff"),
    ("/Bad CRC/", "/Bad XRC/", "rpc.bad_crc"),
    ("readable: rc == 0 && count > 0", "readable: count > 0", "rpc.env_unreadable"),
    ("@full:d.tool == tool && type(d[tool]) == 'object') ? d : null;", "type(d) == 'object') ? d : null;", "rpc.wrong_tool"),
    ("exec_argv(UBOOT_PRINTENV, [], { err: true });", "exec_argv(UBOOT_PRINTENV, []);", "rpc.bad_crc"),   # W909: 2>&1 kept
    ("if (!exists(def, k))\n\t\t\tpush(diff, item(k, 'added'));", "", "rpc.diff"),
    ("if (off !== 0 || !(size > 0))", "if (!(size > 0))", "rpc.no_partition"),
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
    if not shutil.which(a.qemu) or not os.path.isfile(os.path.join(a.root, "usr/bin/ucode")):
        print("uboot_inspect_rpc: BROKEN PROBE: no %s or no %s/usr/bin/ucode" % (a.qemu, a.root))
        return 2
    full = plugin_text(a.plugin)
    try:
        evaluate(run(a, full, a.work), a.work)
        static_checks(a, full)
        if FAILS:
            print("uboot_inspect_rpc: %d failed: %s" % (len(FAILS), " ".join(FAILS)))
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
                        print("uboot_inspect_rpc: BROKEN PROBE: mutant needle %r occurs %d times" % (n, (mfull if whole else mblk).count(n)))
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
                evaluate(run(a, mfull, w), w)
                QUIET[0] = False
                ok = want in FAILS
                print("%s mutant %-45s -> %s" % ("ok  " if ok else "FAIL", needle[:45].replace("\n", " "), want if ok else
                                                 "survived (%s)" % FAILS))
                if not ok:
                    survived.append(needle)
            del FAILS[:]
            if survived:
                print("uboot_inspect_rpc: %d mutant(s) survived" % len(survived))
                return 1
    except Broken as e:
        print(str(e))
        return 2
    print("uboot_inspect_rpc: all checks passed%s" % (" (+ %d mutants caught)" % len(MUTANTS) if a.mutants else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
