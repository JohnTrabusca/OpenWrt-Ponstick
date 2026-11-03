#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""single_instance_test.py — the daemon applet that procd starts bare (monitor; ocal until TASKS #657 C6, whose server runs inside
omci_ngd since W933 — the `ocal` applet only says so) answers a help request without starting, refuses an unknown argument, and
refuses a SECOND copy while one runs (W855; src/common/omng_single.h).

    single_instance_test.py --bin <build/mips> [--qemu qemu-mips-static]

Per applet, inside ONE bubblewrap sandbox (root read-only, /tmp and /run empty tmpfs, no network, /dev/optic0 and /dev/onu0
empty regular files so ocal's open succeeds and its server runs):
  help      `<a> --help` and `-h`: rc 0 within 10 s, the usage on stdout, nothing on stderr, and no lock file left behind
            (a help request must not have started the daemon — the r659 defect)
  bad arg   `<a> --bogus`: rc 2, stderr names --bogus
  second    the first copy started bare in the background; once its lock file holds its pid, a second bare copy must exit
            within 10 s with rc 1 and "already running (pid N)" naming the first; the first must still be running after it
  restart   the first copy killed with SIGKILL (the kernel drops its flock); a new bare copy must take the lock (its pid in the
            file within 10 s) — no stale-pidfile refusal
rc 0 PASS · 1 a check failed · 2 BROKEN PROBE (no bwrap / qemu / applet; the sandbox printed no verdict lines).
Fails on the code before W855: --help started the daemon (timeout), --bogus ran it, the second copy ran beside the first."""
import argparse, os, shutil, subprocess, sys

SCRIPT = r'''
Q="$1"; B="$2"; A="$3"; L=/var/run/omci-ng/$A.lock
say() { echo "CHECK $1 $2"; }
for h in --help -h; do
  timeout 10 $Q $B/$A $h >/tmp/o 2>/tmp/e; rc=$?
  [ $rc = 0 ] && grep -qi usage /tmp/o && [ ! -s /tmp/e ] && say ok "$h: rc 0, usage on stdout" || say FAIL "$h: rc $rc out=$(head -c 80 /tmp/o) err=$(head -c 80 /tmp/e)"
  [ ! -e $L ] && say ok "$h started nothing (no lock file)" || say FAIL "$h left $L (it started the daemon)"
done
timeout 10 $Q $B/$A --bogus >/tmp/o 2>/tmp/e; rc=$?
[ $rc = 2 ] && grep -q -- --bogus /tmp/e && [ ! -s /tmp/o ] && say ok "--bogus: rc 2, named on stderr" || say FAIL "--bogus: rc $rc err=$(head -c 80 /tmp/e)"
$Q $B/$A >/tmp/first.o 2>/tmp/first.e & P1=$!
i=0; while [ $i -lt 100 ] && ! grep -q '[0-9]' $L 2>/dev/null; do sleep 0.1; i=$((i+1)); done
grep -q '[0-9]' $L 2>/dev/null && say ok "the first copy took $L" || say FAIL "the first copy never wrote $L ($(head -c 120 /tmp/first.e))"
LP=$(cat $L 2>/dev/null)
timeout 10 $Q $B/$A >/tmp/o 2>/tmp/e; rc=$?
[ $rc = 1 ] && grep -q "already running (pid $LP)" /tmp/e && say ok "a second copy refused: $(head -1 /tmp/e)" || say FAIL "second copy: rc $rc err=$(head -c 120 /tmp/e)"
kill -0 $P1 2>/dev/null && say ok "the first copy still runs" || say FAIL "the first copy died"
kill -9 $P1; wait $P1 2>/dev/null
$Q $B/$A >/dev/null 2>/tmp/third.e & P3=$!
i=0; while [ $i -lt 100 ]; do N=$(cat $L 2>/dev/null); [ -n "$N" ] && [ "$N" != "$LP" ] && break; sleep 0.1; i=$((i+1)); done
N=$(cat $L 2>/dev/null)
[ -n "$N" ] && [ "$N" != "$LP" ] && say ok "after SIGKILL a new copy took the lock" || say FAIL "after SIGKILL no new copy took the lock ($(head -c 120 /tmp/third.e))"
kill -9 $P3 2>/dev/null; wait $P3 2>/dev/null
echo DONE
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True)
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--applets", default="monitor")
    a = ap.parse_args()
    binp = os.path.abspath(a.bin)
    qemu = shutil.which(a.qemu)
    if not shutil.which("bwrap") or not qemu:
        print("single_instance_test: BROKEN PROBE: bwrap or %s missing" % a.qemu); return 2
    fails, n = 0, 0
    for app in a.applets.split():
        if not os.path.exists(os.path.join(binp, app)):
            print("single_instance_test: BROKEN PROBE: no %s/%s" % (binp, app)); return 2
        empty = os.path.join(os.environ.get("TMPDIR", "/tmp"), "single_instance_test.dev.%d" % os.getpid())
        open(empty, "w").close()
        try:
            argv = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run",
                    "--bind", empty, "/dev/optic0", "--bind", empty, "/dev/onu0",
                    "--unshare-net", "--unshare-pid", "--die-with-parent", "--chdir", "/tmp",
                    "--setenv", "QEMU_CPU", os.environ.get("QEMU_CPU", "34Kf"),
                    "--", "/bin/sh", "-c", SCRIPT, "sh", qemu, binp, app]
            p = subprocess.run(argv, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
        finally:
            os.unlink(empty)
        lines = [l for l in p.stdout.splitlines() if l.startswith("CHECK ")]
        if "DONE" not in p.stdout or len(lines) < 9:
            print("single_instance_test: BROKEN PROBE: %s: the sandbox printed %d verdicts (rc %s): %s" %
                  (app, len(lines), p.returncode, (p.stdout + p.stderr)[-400:])); return 2
        for l in lines:
            _, v, what = l.split(" ", 2)
            n += 1
            print("%s  %s: %s" % ("ok  " if v == "ok" else "FAIL", app, what))
            fails += v != "ok"
    print("single_instance_test: %s (%d checks, %d failed)" % ("PASS" if not fails else "FAIL", n, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
