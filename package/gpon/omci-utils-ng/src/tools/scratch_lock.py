#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""scratch_lock.py — run one test recipe while holding flocks on the FIXED build/scratch paths it uses (#514, 2026-10-01).

    scratch_lock.py [--wait SEC] [--ex PATH]... [--sh PATH]... [--fresh DIR]... -- CMD [ARG...]
    scratch_lock.py --selftest

Why: several agents run `make test` in ONE omci-utils-ng tree at once. Within one run every test target has its own work dir
(the parallel make is safe, #512), but two RUNS run the same target on the same fixed dir: one wipes it at start while the
other is mid-scenario. A recipe wrapped in this tool takes, before CMD starts and for as long as it runs:
  --ex PATH     an EXCLUSIVE flock: the recipe owns PATH (a work dir it deletes and refills, or a file it regenerates)
  --sh PATH     a SHARED flock: the recipe only READS PATH, which another target produces (vlan_ref, the config_onu vectors,
                the rules codes); any number of readers at once, never while a producer holds --ex
  --fresh DIR   --ex, then DIR is emptied (rm -rf + mkdir -p) before CMD — the recipes' old `rm -rf` line, now inside the lock
A second run reaching the same recipe WAITS (one line on stderr), then runs; after --wait seconds (default 3600, env
OMNG_SCRATCH_LOCK_WAIT) it gives up with BROKEN PROBE, rc 2 — never a pass, never a run on a dir someone else is using.
The lock file is the SIBLING <PATH>.wlock (outside anything a recipe deletes). `.wlock`, not `.lock`: several drivers already
take their own `<work>.lock` (monitor suite.sh, pipes_test, diffrun.sh, guard_test.sh, vlan_sbx.py, sbx_diff's .<ns>.lock); a
recipe whose driver locks for itself is NOT wrapped (it is already safe), and a distinct name means wrapping one by mistake
costs a second lock, never a self-deadlock.
Locks are taken in path order (no cycle between two wrappers), and are REENTRANT across processes: the held lock files are
exported in OMNG_SCRATCH_LOCKS, so a recipe run by a make that a locked recipe started (a mutant's copy uses its OWN tree,
so this is only a guard) skips a lock its ancestor holds instead of waiting for itself.
CMD does NOT inherit the lock descriptors: a daemon a test leaves behind cannot keep the dir locked after the recipe ends.
SIGINT/SIGTERM/SIGHUP are passed to CMD; the rc is CMD's (128+N for a signal).
SAFETY: every PATH must resolve STRICTLY BELOW a `build/scratch` directory and contain no `..`; --fresh deletes only DIR.
Limits: a lock covers the recipe, not the whole run — a producer and its consumer are two recipes, so another run's producer
may refill a shared path between them (its output must then be equivalent, which is why only DETERMINISTIC products are
shared this way; status_json, whose documents are per-run evidence, gets a per-run directory instead — common/tool.mk);
an flock is per open file description, so the selftest's 'nested' case is what proves the reentrancy, not reasoning.
Exit: CMD's rc · 2 usage / refused path / lock wait timed out · --selftest: 0 pass, 1 fail.
"""
import fcntl, os, signal, subprocess, sys, time

ENV_HELD = "OMNG_SCRATCH_LOCKS"


def scratch_ok(p):
    """p (as given) has no '..' and resolves strictly below some build/scratch directory"""
    if ".." in p.split(os.sep):
        return False
    parts = os.path.realpath(p).split(os.sep)
    for i in range(len(parts) - 2):
        if parts[i] == "build" and parts[i + 1] == "scratch" and i + 2 < len(parts) and parts[i + 2]:
            return True
    return False


def take(lockfile, mode, wait, label):
    os.makedirs(os.path.dirname(lockfile), exist_ok=True)
    f = open(lockfile, "a")
    op = fcntl.LOCK_EX if mode == "ex" else fcntl.LOCK_SH
    try:
        fcntl.flock(f, op | fcntl.LOCK_NB)
        return f
    except BlockingIOError:
        pass
    print("scratch_lock: %s is in use by another run (%s lock wanted); waiting up to %d s" % (label, mode, wait),
          file=sys.stderr, flush=True)
    t0, delay = time.monotonic(), 0.05
    while time.monotonic() - t0 < wait:
        time.sleep(delay)
        delay = min(delay * 1.5, 1.0)
        try:
            fcntl.flock(f, op | fcntl.LOCK_NB)
            print("scratch_lock: %s free after %.0f s" % (label, time.monotonic() - t0), file=sys.stderr, flush=True)
            return f
        except BlockingIOError:
            pass
    f.close()
    return None


def fresh(d):
    if os.path.islink(d):
        os.unlink(d)
    elif os.path.isdir(d):
        subprocess.run(["chmod", "-R", "u+w", d], stderr=subprocess.DEVNULL)   # a chroot may leave read-only dirs
        import shutil
        shutil.rmtree(d)
    elif os.path.lexists(d):
        os.unlink(d)
    os.makedirs(d)


def main(argv):
    if argv == ["--selftest"]:
        return selftest()
    if "--" not in argv:
        print("usage: scratch_lock.py [--wait SEC] [--ex PATH]... [--sh PATH]... [--fresh DIR]... -- CMD [ARG...]",
              file=sys.stderr)
        return 2
    k = argv.index("--")
    opts, cmd = argv[:k], argv[k + 1:]
    wait = int(os.environ.get("OMNG_SCRATCH_LOCK_WAIT", "3600"))
    want, clear = {}, []
    i = 0
    while i < len(opts):
        o = opts[i]
        if o in ("--wait", "--ex", "--sh", "--fresh") and i + 1 < len(opts):
            v = opts[i + 1]
            i += 2
            if o == "--wait":
                wait = int(v)
                continue
            if not scratch_ok(v):
                print("scratch_lock: refusing %r (must resolve strictly below a build/scratch directory, no '..')" % v,
                      file=sys.stderr)
                return 2
            lf = os.path.realpath(v) + ".wlock"
            mode = "sh" if o == "--sh" else "ex"
            if want.get(lf, (None, None))[0] != "ex":
                want[lf] = (mode, v)
            if o == "--fresh":
                clear.append(v)
        else:
            print("scratch_lock: bad option %r" % o, file=sys.stderr)
            return 2
    if not cmd:
        print("scratch_lock: no command after --", file=sys.stderr)
        return 2
    held_env = [p for p in os.environ.get(ENV_HELD, "").split(os.pathsep) if p]
    held = []
    for lf in sorted(want):
        if lf in held_env:
            continue                                   # an ancestor recipe holds it: waiting would be waiting for ourselves
        mode, label = want[lf]
        f = take(lf, mode, wait, label)
        if f is None:
            print("scratch_lock: BROKEN PROBE: %s is still in use after %d s (another `make test` in this tree?)"
                  % (label, wait), file=sys.stderr, flush=True)
            return 2
        held.append(f)
    for d in clear:
        fresh(d)
    env = dict(os.environ)
    env[ENV_HELD] = os.pathsep.join(held_env + [lf for lf in sorted(want) if lf not in held_env])
    sys.stdout.flush()
    try:
        p = subprocess.Popen(cmd, env=env)            # the lock descriptors are non-inheritable (PEP 446)
    except OSError as e:
        print("scratch_lock: cannot run %s: %s" % (cmd[0], e), file=sys.stderr)
        return 127

    def fwd(sig, _frame):
        try:
            p.send_signal(sig)
        except OSError:
            pass
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, fwd)
    rc = p.wait()
    return 128 - rc if rc < 0 else rc


def selftest():
    import tempfile, textwrap
    me = os.path.abspath(__file__)
    ok = True
    checks = []
    with tempfile.TemporaryDirectory() as t:
        sc = os.path.join(t, "build", "scratch")
        os.makedirs(sc)
        w = os.path.join(sc, "work")
        env = dict(os.environ)
        env.pop(ENV_HELD, None)
        env.pop("OMNG_SCRATCH_LOCK_WAIT", None)

        def start(*a, wait=None):
            e = dict(env)
            if wait is not None:
                e["OMNG_SCRATCH_LOCK_WAIT"] = str(wait)
            return subprocess.Popen([sys.executable, me] + list(a), env=e, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)

        def hold(mode, path, secs, marker):
            """a wrapper holding <mode> on path for secs; returns once CMD has started (marker file exists)"""
            p = start("--" + mode, path, "--", "sh", "-c", "touch %s; sleep %s" % (marker, secs))
            t0 = time.time()
            while not os.path.exists(marker) and time.time() - t0 < 10:
                time.sleep(0.02)
            return p

        # 1. EX excludes EX: the second waits for the first, then runs
        a = hold("ex", w, 0.8, os.path.join(t, "m1"))
        t0 = time.time()
        b = start("--ex", w, "--", "true")
        _, err = b.communicate()
        dt = time.time() - t0
        a.wait()
        checks.append(("ex blocks ex (waited >= 0.5 s, then rc 0, said so)", dt >= 0.5 and b.returncode == 0
                       and "in use by another run" in err))
        # 2. SH + SH run together
        a = hold("sh", w, 0.8, os.path.join(t, "m2"))
        t0 = time.time()
        b = start("--sh", w, "--", "true")
        b.communicate()
        checks.append(("sh + sh do not wait", time.time() - t0 < 0.5 and b.returncode == 0))
        # 3. SH blocks EX
        t0 = time.time()
        b = start("--ex", w, "--", "true")
        b.communicate()
        a.wait()
        checks.append(("sh blocks ex", time.time() - t0 >= 0.3 and b.returncode == 0))
        # 4. bounded wait: BROKEN PROBE rc 2, CMD never runs
        a = hold("ex", w, 3, os.path.join(t, "m4"))
        ran = os.path.join(t, "ran4")
        b = start("--ex", w, "--", "touch", ran, wait=1)
        _, err = b.communicate()
        a.kill(); a.wait()
        checks.append(("timeout -> rc 2, BROKEN PROBE, command not run", b.returncode == 2 and "BROKEN PROBE" in err
                       and not os.path.exists(ran)))
        # 5. refused paths
        bad = [os.path.join(t, "elsewhere"), sc, os.path.join(sc, "..", "x"), os.path.join(t, "build", "scratchx", "y")]
        rcs = []
        for p in bad:
            q = start("--ex", p, "--", "true"); q.communicate(); rcs.append(q.returncode)
        checks.append(("paths outside / AT build/scratch or with '..' refused (rc 2)", rcs == [2] * len(bad)))
        # 6. --fresh empties the dir (inside the lock) and the rc is CMD's
        os.makedirs(os.path.join(w, "sub"), exist_ok=True)
        open(os.path.join(w, "sub", "old"), "w").close()
        q = start("--fresh", w, "--", "sh", "-c", "test -d %s && ! test -e %s/sub && exit 3; exit 1" % (w, w))
        q.communicate(timeout=20)
        checks.append(("--fresh empties the dir, rc propagated (3)", q.returncode == 3))
        # 7. reentrant: a nested wrapper on the same path (a recipe's own sub-make) does not wait for its ancestor
        t0 = time.time()
        q = start("--ex", w, "--", sys.executable, me, "--ex", w, "--", "true", wait=2)
        q.communicate()
        checks.append(("nested wrapper on the same path runs at once", q.returncode == 0 and time.time() - t0 < 1.5))
        # 8. CMD does not inherit the lock: a daemon it leaves behind does not keep the path locked
        q = start("--ex", w, "--", "sh", "-c", "(sleep 3 >/dev/null 2>&1 &) ; exit 0")
        q.communicate()
        t0 = time.time()
        q2 = start("--ex", w, "--", "true", wait=2)
        q2.communicate()
        checks.append(("a left-behind child holds no lock", q2.returncode == 0 and time.time() - t0 < 1.0))
        # 9. a signal to the wrapper reaches CMD
        q = start("--ex", w, "--", "sh", "-c", textwrap.dedent("trap 'exit 7' TERM; touch %s/m9; while :; do sleep 0.05; done"
                                                                % t))
        t0 = time.time()
        while not os.path.exists(os.path.join(t, "m9")) and time.time() - t0 < 10:
            time.sleep(0.02)
        q.send_signal(signal.SIGTERM)
        try:
            q.communicate(timeout=5)
        except subprocess.TimeoutExpired:            # the signal never reached CMD: kill the whole tree, then FAIL
            subprocess.run(["pkill", "-KILL", "-P", str(q.pid)]); q.kill(); q.communicate()
        checks.append(("SIGTERM is passed to CMD (its rc 7 returned)", q.returncode == 7))
    for name, good in checks:
        print("  %s  %s" % ("PASS" if good else "FAIL", name))
        ok &= good
    print("scratch_lock: selftest %s (%d clauses)" % ("PASSED" if ok else "FAILED", len(checks)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
