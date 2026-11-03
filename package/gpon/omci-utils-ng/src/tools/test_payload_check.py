#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""test_payload_check.py — no test input may be a command that would hurt the HOST if a mutant (or a regression) ran it.

WHY (2026-10-14, the laptop rebooted itself mid `make test`): fh_rpc.py's `bad_shell` case passed the scan argument
"all; reboot" to luci.gpon's flash_health method. The unmutated method refuses it; `make test-flash_health-mutants` runs the
SAME cases against mutants that drop the check, so a mutant handed it to `sh -c`, and qemu-user — which falls back to the
HOST path when an exec'd file is missing from its -L root — ran the laptop's /usr/sbin/reboot (DATA: host_guard.sh's log,
`BLOCKED /usr/sbin/reboot | ppid …: sh -c timeout 10 …/flash_health.mut.*/rpc/mut/bad_shell/stub flash_health --json --scan
all; reboot`). An injection test only needs a shell METACHARACTER to prove the input is refused; the command after it must be
harmless (`true`, `echo …`). This check keeps it that way: a shell separator (; | & or $( ) followed by a power-state or
destructive command, or `rm -rf /`, anywhere in a test source is a finding.

    test_payload_check.py [--top DIR]     scan DIR (default: omci-utils-ng) — src/**/test*, tests/, tools/
    test_payload_check.py --selftest       known positives / negatives
    test_payload_check.py --also ../port_scoping/scripts   INFORMATIONAL: every file there counts (measured 2026-10-15: 6
                                           lines, all deliberate — ssh commands for the bench unit's sysrq reset, host_guard's own
                                           selftest, a JS `&& reboot ==` expression; not gated)
rc 0 clean · 1 a finding (file:line printed) · 2 nothing scanned (BROKEN PROBE)
LIMITS: text patterns over test sources only (a payload BUILT at run time from pieces is not seen); a product source that
legitimately runs `reboot` is out of scope (it is not a test input — host_guard.sh guards the run itself). Exempt a line with
`payload-ok` only when the command can never reach a shell (and say why on that line).
"""
import argparse, os, re, sys

POWER = (r"(?:reboot|poweroff|halt|shutdown|init\s+[06]|telinit\s+[06]|systemctl\s+(?:reboot|poweroff|halt|kexec)|mkfs\S*|"
         r"dd\s+if=|kill\s+(?:-\S+\s+)*-?1(?![\d.])|echo\s+[bcoes]\s*>\s*/proc/sysrq-trigger)")
PAT = re.compile(r"(?:[;&|]|\$\()\s*" + POWER + r"(?![\w-])|rm\s+-r?f?r?\s+/(?:\s|['\";]|$)")
EXT = (".py", ".c", ".h", ".sh", ".txt", ".uc", ".json", ".lua")


def scan_text(text):
    """[(line number, line)] of findings"""
    out = []
    for n, l in enumerate(text.splitlines(), 1):
        if "payload-ok" in l:
            continue
        if PAT.search(l):
            out.append((n, l.strip()))
    return out


def files(top):
    for base in ("src", "tests", "tools"):
        root = os.path.join(top, base)
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in ("build", "__pycache__")]
            in_test = base != "src" or "/test" in dp.replace(root, "") or os.path.basename(dp).startswith("test")
            for f in fns:
                if f.endswith(EXT) and (in_test or f.startswith("test")) and f != os.path.basename(__file__):
                    yield os.path.join(dp, f)


def selftest():
    pos = ['"all; reboot"', "'1.2.3.4\\';reboot;\\''", '"gpegpg;reboot"', '"rm -rf / ; echo"', '"x && poweroff"',
           '"$(halt)"', '"a | systemctl reboot"', '"x; init 6"', '"x; kill 1"', '"x; kill -9 -1"',
           '"x; echo b > /proc/sysrq-trigger"', '"x;reboot -f"']
    neg = ['"all; true"', '"gpegpg;true"', "# the `reboot` stub kills its parent", '"reboot.rc": "1"',
           '"rm -rf ./work"', "expect(reboot_seq(r) == [UBUS_STOP, \"reboot\"])", '"x; echo reboot"',
           'subprocess.run(["reboot"])  # payload-ok: an argv, no shell', '"x; kill 1234"', '"x; touch /tmp/a/INJECTED"',
           '"x; kill -0 12"', '(no argument; reboot_cause_detail', '|reboottry)=', '"x; reboot-only"']
    bad = [p for p in pos if not scan_text(p)] + [n for n in neg if scan_text(n)]
    for b in bad:
        print("test_payload_check selftest: WRONG on %r" % b)
    print("test_payload_check selftest: %d of %d cases right" % (len(pos) + len(neg) - len(bad), len(pos) + len(neg)))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--top", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    ap.add_argument("--also", action="append", default=[],
                    help="another directory whose every source is a test / gate (e.g. ../port_scoping/scripts)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    n, found = 0, []
    extra = []
    for d in a.also:
        for dp, dns, fns in os.walk(os.path.abspath(d)):
            dns[:] = [x for x in dns if x not in ("build", "__pycache__")]
            extra += [os.path.join(dp, f) for f in fns if f.endswith(EXT) and f != os.path.basename(__file__)]
    for f in list(files(os.path.abspath(a.top))) + extra:
        n += 1
        try:
            text = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        found += [(os.path.relpath(f, a.top), ln, l) for ln, l in scan_text(text)]
    if not n:
        print("test_payload_check: BROKEN PROBE: no test source scanned under %s" % a.top)
        return 2
    for f, ln, l in found:
        print("test_payload_check: %s:%d: a harmful command after a shell separator: %s" % (f, ln, l[:160]))
    print("test_payload_check: %d test file(s) scanned, %d finding(s)" % (n, len(found)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
