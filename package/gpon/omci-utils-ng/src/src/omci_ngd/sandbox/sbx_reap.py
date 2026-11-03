#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sbx_reap.py — a sandbox daemon dies with its test harness (TASKS #528). TEST ONLY.

    import sbx_reap
    proc = sbx_reap.popen([binary], env=..., cwd=..., ...)     # subprocess.Popen's arguments, preexec_fn excepted
    sbx_reap.stop(proc)                                        # orderly teardown: reap the daemon AND its children
    python3 sbx_reap.py --selftest                             # all three layers proven (rc 0 / 1)
    SBX_REAP_OFF=1 <harness>                                   # the control: no layer (the pre-#528 harness)

WHY: a scenario that stops before its Tree.stop() — a mutant's failed check ending in sys.exit, an exception, the harness
killed by make or a timeout — left its qemu-run daemon re-parented to systemd for hours (found 2026-10-05: the
`live_want_ignored` mutant's omci_ngd.sbx, 53 min after the `make -k test` that started it). And a daemon that spawns its
own children (omci_ngd → vlan_injector) leaves THOSE behind when it is killed by pid, unless its own pdeathsig reaps them —
exactly what the `guard_no_pdeathsig` mutant removes (found the same day by the leftovers() check below). Three layers:
  1. Each daemon is its OWN process group (os.setsid in the child), so an orderly teardown kills the whole GROUP (daemon +
     children) with one killpg — independent of the daemon's own child-reaping.
  2. PR_SET_PDEATHSIG = SIGKILL on the daemon before exec. qemu-user IS the host process, so the signal reaches it however the
     harness ends (SIGKILL included) — the layer for the harness-death case, where no teardown runs. ⚠ The signal follows the
     THREAD that forked: every harness here starts its daemons from the main thread of its own process (sbx_par runs one
     process per scenario), never from a helper thread. (This reaps the daemon; its orphaned grandchildren then die at #1's
     killpg in the next normal exit, or are caught by mutate.py's leftovers() scan.)
  3. atexit: at a normal interpreter exit (sys.exit, an uncaught exception) every group a daemon still leads is killpg'd —
     the layer that runs when the harness forgot its stop() or died through Python.
"""
import atexit, ctypes, os, signal, subprocess, sys, time

_LIVE = []
try:
    _PRCTL = ctypes.CDLL(None, use_errno=True).prctl          # resolved here, never between fork and exec
except (OSError, AttributeError):
    _PRCTL = None
PR_SET_PDEATHSIG = 1


def _child():
    os.setsid()                                               # new session + process group led by this pid (#1)
    if _PRCTL is not None:
        _PRCTL(PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0)


def popen(argv, **kw):
    if os.environ.get("SBX_REAP_OFF") == "1":                  # the CONTROL: no layer (the pre-#528 behaviour)
        return subprocess.Popen(argv, **kw)
    p = subprocess.Popen(argv, preexec_fn=_child, **kw)
    _LIVE.append(p)
    return p


def _killpg(pgid, sig):
    try:
        os.killpg(pgid, sig)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def stop(proc, timeout=5):
    """orderly teardown of a popen()'d daemon: SIGTERM then SIGKILL its whole process group (daemon + children).
    Returns the daemon's own returncode. A plain subprocess.Popen (SBX_REAP_OFF) has no own group — fall back to the pid."""
    pgid = proc.pid if proc in _LIVE else None                 # setsid ⇒ pgid == the daemon's pid
    if pgid is None:
        if proc.poll() is None:
            proc.kill()
    else:
        _killpg(pgid, signal.SIGTERM)
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if pgid is not None:
            _killpg(pgid, signal.SIGKILL)
        else:
            proc.kill()
        proc.wait()
    if pgid is not None:
        _killpg(pgid, signal.SIGKILL)                          # the children, after the daemon is reaped
    return proc.returncode


@atexit.register
def _reap():
    for p in _LIVE:
        _killpg(p.pid, signal.SIGKILL)                        # the group may outlive the daemon (orphaned children)
        if p.poll() is None:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def _alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):     # gone between the open and the read (ESRCH): r626 saw it end a run
        return False


def _selftest():
    """each layer alone must kill the watched process; with no layer it must SURVIVE (the control the probe measures)"""
    SLEEP = "'sleep', '300'"
    GC = ("import tempfile, time as _t; _f = tempfile.mktemp(); "
          "p = sbx_reap.popen(['sh', '-c', 'sleep 300 & echo $! > ' + _f + '; wait'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
          "_t.sleep(0.4); print(open(_f).read().strip(), flush=True); sbx_reap.stop(p)")  # watch the GRANDCHILD pid
    fails = []
    for name, code, want_dead in (
            ("pdeathsig: harness SIGKILLed itself", "p = sbx_reap.popen([%s], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(p.pid, flush=True); "
             "import os, signal; os.kill(os.getpid(), signal.SIGKILL)" % SLEEP, True),
            ("atexit: sys.exit without stop()", "sbx_reap._PRCTL = None; p = sbx_reap.popen([%s], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
             "print(p.pid, flush=True); import sys; sys.exit(1)" % SLEEP, True),
            ("stop(): reaps the daemon's GRANDCHILD too (the guard_no_pdeathsig class)", GC, True),
            ("control: no layer", "sbx_reap._PRCTL = None; import atexit; atexit.unregister(sbx_reap._reap); "
             "p = sbx_reap.popen([%s], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(p.pid, flush=True); import os, signal; os.kill(os.getpid(), signal.SIGKILL)" % SLEEP,
             False)):
        r = subprocess.run([sys.executable, "-c", "import sys, subprocess; sys.path.insert(0, %r); import sbx_reap; %s" %
                            (os.path.dirname(os.path.abspath(__file__)), code)], capture_output=True, text=True, timeout=30)
        try:
            pid = int(r.stdout.split()[0])
        except (IndexError, ValueError):
            print("BROKEN PROBE: %s printed no pid (%r %r)" % (name, r.stdout, r.stderr[-300:]))
            return 2
        t0 = time.time()
        while _alive(pid) and time.time() - t0 < 5:
            time.sleep(0.05)
        dead = not _alive(pid)
        if not dead:
            os.kill(pid, signal.SIGKILL)
        ok = dead == want_dead
        print("%s %s (daemon %s)" % ("PASS" if ok else "FAIL", name, "gone" if dead else "still running"))
        if not ok:
            fails.append(name)
    print("sbx_reap: %d failed" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(_selftest())
    print(__doc__)
    sys.exit(3)
