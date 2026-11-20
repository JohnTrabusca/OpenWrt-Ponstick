#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""par.py — the `fast` leg of suite.sh, one scenario per SANDBOX COPY, in parallel (TASKS #512). TEST ONLY.

usage: par.py <workdir> <out dir>       (called by suite.sh fast, under its flock on <workdir>.lock)

The serial loop ran every scenario in ONE sandbox (<workdir>/sbx), one after another: ~235 s of wall clock at ~12 s of
CPU (each scenario sat out its timeline at 100 ms per monitor second). Since W817 OUR runs are on player.py's VIRTUAL clock:
a run costs its CPU work (~5 ms per monitor second idle, DATA W817), so the shipped binary's nodriver run (15 s, real clock)
is the longest and starts first.
Here each run gets its own copy of the sandbox, <workdir>/lanes/<scenario>.<which>/ = `cp -a <workdir>/sbx` plus the four
files player.py's Sbx reads from its workdir (env_initial.bin, gpon.default, network.default, syslogd.py), so nothing is
shared between two running scenarios: the rootfs (env FILE /dev/mtd1, /cfg stub log, /tmp, the /dev/log socket) is per
copy, `unshare -n` gives every run its own network namespace, the result JSON goes to <out dir>/<scenario>.<which>.json
exactly as before. Every copy starts from the sandbox as setup.sh (and earlier serial runs) left it; player.py's reset()
is what makes a run independent of its predecessor, in the serial loop as here.
The bound is tools/test_slots.py's machine-wide pool; the longest runs are started first (the makespan), and every
run's own output (player.py prints only on a failure) is printed afterwards in the SERIAL order, so the suite's output
is the serial output. OMNG_TEST_SLOTS=1 = the old order, one at a time.
rc 0 = every player run exited 0; 1 = at least one did not (check.py then reports what is missing / wrong).
"""
import os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools"))
import test_slots  # noqa: E402
import player  # noqa: E402  (SCEN: the scenario list and durations)

WFILES = ("env_initial.bin", "gpon.default", "network.default", "syslogd.py")


def items():
    """(scenario, which, extra argv, expected wall seconds) in the serial loop's order"""
    out = [(s, "ours", ["--scale", "100"], player.SCEN[s]["dur"] / 200.0) for s in player.SCEN]   # virtual clock: CPU-bound
    out.append(("nodriver", "shipped", [], float(player.SCEN["nodriver"]["dur"])))
    return out


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    W, outd = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2])
    if not W or W == "/" or not os.path.isdir(os.path.join(W, "sbx", "root")):
        print("par.py: BROKEN: no sandbox at %s" % W)
        return 2
    lanes = os.path.join(W, "lanes")
    if os.path.lexists(lanes):
        shutil.rmtree(lanes)
    os.makedirs(lanes)
    os.makedirs(outd, exist_ok=True)

    def one(it):
        s, who, extra, _ = it
        L = os.path.join(lanes, "%s.%s" % (s, who))
        os.makedirs(L)
        p = subprocess.run(["cp", "-a", os.path.join(W, "sbx"), os.path.join(L, "sbx")], capture_output=True, text=True)
        if p.returncode != 0:
            return "par.py: cannot copy the sandbox for %s.%s: %s\n" % (s, who, p.stderr.strip()), "", 1
        for f in WFILES:
            shutil.copy2(os.path.join(W, f), os.path.join(L, f))
        p = subprocess.run([sys.executable, os.path.join(HERE, "player.py"), L, s, who,
                            os.path.join(outd, "%s.%s.json" % (s, who))] + extra,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        shutil.rmtree(L, ignore_errors=True)
        return p.stdout, p.stderr, p.returncode

    its = items()
    order = sorted(range(len(its)), key=lambda i: -its[i][3])        # longest first; results mapped back below
    res = test_slots.pmap(lambda i: one(its[i]), order, rss_mb=150, label="monitor_sbx")
    byi = dict(zip(order, res))
    fail = 0
    for i in range(len(its)):
        so, se, rc = byi[i]
        sys.stdout.write(so)
        sys.stdout.flush()
        sys.stderr.write(se)
        sys.stderr.flush()
        fail |= rc != 0
    shutil.rmtree(lanes, ignore_errors=True)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
