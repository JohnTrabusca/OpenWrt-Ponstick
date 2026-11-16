#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""test_slots.py — run a test driver's independent cases in parallel, bounded by ONE machine-wide pool (#512, 2026-10-01).

    import sys, os; sys.path.insert(0, os.path.join(<omci-utils-ng>, "tools")); import test_slots
    results = test_slots.pmap(fn, items, label="sbx_diff")      # results in ITEM order, whatever order they finish in

Why a pool and not a per-driver -j: `make -j test` runs several drivers at once and each driver fans out its own cases, so
per-driver worker counts MULTIPLY. Every worker here first takes a SLOT — an flock on one of N files in a shared directory —
so the number of cases running at once over ALL drivers, all `make` jobs and all concurrent `make test` runs in this tree
(several agents do that) is at most N. A slot is released when its case ends or its process dies (flock), so a killed run
leaks nothing. Waiters queue on a TURNSTILE lock (one more file in the slot dir) and only its holder scans the slots, so a
worker that just released a slot cannot take it straight back ahead of waiters already queued (#524: without it one driver kept
its slots until it ran out of cases and the others starved).

N = $OMNG_TEST_SLOTS, else min(cores - 2, available RAM / rss_mb) — the caller passes rss_mb, its per-case peak (DATA from
port_scoping/scripts/suite_profile.py). Slot dir = $OMNG_TEST_SLOTDIR, else ONE directory for the whole machine (/tmp/omng_test_slots-<uid>, a fixed path so every shell and agent names the same one):
every git worktree's runs share the same N slots (2026-10-21; a per-tree pool multiplied by the number of agent worktrees).
NESTING: a pmap inside a case that already holds a slot (a mutant run that runs a whole driver) would wait for slots its
siblings hold — a deadlock once every slot is taken. The rule: a case's descendants run INSIDE its slot (the slot is LENT, never
a second one taken) — a nested pmap runs its items one by one, without slots. A pmap knows it is nested by any of three marks:
  1. this THREAD holds a slot (an in-process pmap called from a case's fn);
  2. OMNG_TEST_NESTED=1 in its environment (pmap exports it to every program a case starts);
  3. a strict ANCESTOR process holds an flock on a slot file of this pool's dir (/proc/locks, the ppid chain walked to init).
Mark 3 is the one that cannot be lost: the marker of mark 2 lives in os.environ only while pmap runs, so a driver that built its
child environment BEFORE (envguard_mutate.py's `ENV = dict(os.environ, …)` at import time — TASKS #680, 2026-11-02: six sbx_diff.py
children futex-waited 1 h 52 min for slots their parent held, OMNG_TEST_SLOTS=6) or passes a clean env= lost it, and its children
queued on the pool they were inside of. A holder that is NOT an ancestor (another driver, another `make test`) still makes us
wait: the bound stays machine-wide. Counting nested acquisitions instead was rejected — a child would then need a slot of its own,
which either oversubscribes the pool (counted beside its parent) or waits for one (the deadlock).
OMNG_TEST_SLOTS=1 (or jobs=1) = the old serial behaviour, items in order, for an equivalence reference.
ONE POOL ON PURPOSE (measured 2026-10-01): a second, larger pool for cases that mostly SLEEP (qemu sandboxes sitting out daemon
windows at 1-3 % CPU) cut the full `make test` from 591 s to 482 s — and failed two targets that passed in every one-pool run:
the monitor sandbox ran its timeline at 100 ms per monitor second (a virtual clock since W817) and config_onu's
factoryreset scenario is timing-bound, and with 14 CPU-bound mutant workers PLUS the sleepers the machine sat at ~10 cores busy and they missed their windows. A sleeping
case holding a CPU slot is the price of never oversubscribing the cores that the time-scaled sandboxes need.
Limits: a slot bounds CASES, not processes — a case that itself starts several programs counts once; the order cases
FINISH in is not deterministic, so a driver must not print from inside fn if its output order matters (return the text and
print it from the results). The pool bounds CPU, not DIRECTORIES: a case's work dir must be its own, and a recipe's fixed
build/scratch dir shared by two concurrent `make test` runs is tools/scratch_lock.py's job (#514). Mark 3 sees only what this
process's /proc sees: a child in its own PID namespace (its own /proc) or one re-parented to init (a double fork) loses the
ancestor walk and keeps only mark 2 — such a child that a slot holder WAITS for, with a scrubbed environment, can still deadlock.
"""
import concurrent.futures, fcntl, os, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
# ONE pool for the MACHINE, not per tree (2026-10-21): with one git worktree per agent, a per-tree slot dir gave every tree its own
# cores-2 slots — six agents ran 6 x 14 cases at once and the laptop sat at load 109 on 16 cores (suites 5-7x slower, timing rows
# failing and re-run). Shared by every tree of this user; the flock semantics are unchanged.
DEFAULT_DIR = "/tmp/omng_test_slots-%d" % os.getuid()   # a FIXED path: every shell, agent and sandbox must name the same one
_env_lock = threading.Lock()
_held = threading.local()              # mark 1: .slot is set while this thread's case runs inside a slot


def mem_available_mb():
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 4096


def pool_size(rss_mb=300):
    v = os.environ.get("OMNG_TEST_SLOTS")
    if v:
        return max(1, int(v))
    # the CPUs this process may run on (a bless pinned with taskset gets 9 of 16 — os.cpu_count() would size the pool for all 16,
    # W1168), minus two for everything else, as before
    try:
        ncpu = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        ncpu = os.cpu_count() or 2
    cpu = max(1, ncpu - 2)
    ram = max(1, (mem_available_mb() - 2048) // max(rss_mb, 1))    # keep 2 GiB for everything else
    return max(1, min(cpu, ram))


def _slot_files(d):
    """{(dev, ino)} of the pool's slot files in d (every numeric name: another process may have sized the pool larger)"""
    out = set()
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if n.isdigit():
            try:
                st = os.stat(os.path.join(d, n))
            except OSError:
                continue
            out.add(("%02x:%02x" % (os.major(st.st_dev), os.minor(st.st_dev)), st.st_ino))
    return out


def _ancestors(pid=None):
    """the strict ancestors of pid (default: this process), parent first, up to (excluding) 0"""
    out, p = [], os.getppid() if pid is None else pid
    seen = set()
    while p > 1 and p not in seen:
        seen.add(p)
        out.append(p)
        try:
            with open("/proc/%d/stat" % p) as f:
                st = f.read()
            p = int(st[st.rindex(")") + 2:].split()[1])     # comm may hold spaces and ')': the fields after the LAST ')'
        except (OSError, ValueError, IndexError):
            break
    return out


def ancestor_holds_slot(d):
    """mark 3: does a strict ancestor process hold an flock on one of d's slot files? (granted locks only, never a waiter)"""
    files = _slot_files(d)
    if not files:
        return False
    anc = set(_ancestors())
    if not anc:
        return False
    try:
        lines = open("/proc/locks").read().splitlines()
    except OSError:
        return False
    for line in lines:
        f = line.split()
        if len(f) < 6 or f[1] == "->" or f[1] != "FLOCK":   # "N: -> FLOCK …" is a BLOCKED waiter, not a holder
            continue
        try:
            pid = int(f[4])
            mm, ino = f[5].rsplit(":", 1)
            ino = int(ino)
        except ValueError:
            continue
        if pid in anc and (mm, ino) in files:
            return True
    return False


def nested(d=None):
    """is this caller inside a slot already (any of the three marks of NESTING above)?"""
    if getattr(_held, "slot", False) or os.environ.get("OMNG_TEST_NESTED") == "1":
        return True
    return ancestor_holds_slot(d or os.environ.get("OMNG_TEST_SLOTDIR", DEFAULT_DIR))


class Slot:
    """one held slot (context manager)"""

    def __init__(self, n, d):
        self.n, self.d, self.f, self.i = n, d, None, None

    def __enter__(self):
        os.makedirs(self.d, exist_ok=True)
        # THE TURNSTILE (#524, W745, 2026-10-09): a waiter first queues on one more lock file (blocking flock), and only the
        # turnstile's holder scans the slots. Before it every waiter scanned on its own, and a worker that had just ended a case
        # re-took the slot it had just released at once (its first scan precedes any sleep), while the other waiters slept up to
        # 0.5 s between scans — so a pool's slots stayed with whichever driver held them first until it ran out of cases (DATA:
        # the LuCI suite's luci_live_check / render_use / uboot_check sat at ~20 % CPU for 450-577 s behind the render gate's
        # 800 renders). Now a worker wanting its next slot queues behind the waiters already blocked; the holder polls every
        # 20 ms (it is the only one polling). Deadlock-free: a slot holder never waits for the turnstile (a nested pmap takes no slot).
        t = open(os.path.join(self.d, "turnstile"), "a")
        try:
            fcntl.flock(t, fcntl.LOCK_EX)
            while True:
                for i in range(self.n):
                    f = open(os.path.join(self.d, "%d" % i), "a")
                    try:
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        self.f, self.i = f, i
                        return self
                    except BlockingIOError:
                        f.close()
                time.sleep(0.02)
        finally:
            t.close()                  # closing the description releases the turnstile

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def width(rss_mb=300):
    """how many ways a driver should SPLIT one big job (chunks of one long process): the pool size, or 1 inside a case
    that already holds a slot (nested(): the marks of NESTING) — there the split would only add process start-ups"""
    return 1 if nested() else pool_size(rss_mb)


def chunks(items, n):
    """items split into at most n contiguous runs of near-equal length, order kept (concatenating them gives items)"""
    items = list(items)
    n = max(1, min(n, len(items)))
    q, r = divmod(len(items), n)
    out, i = [], 0
    for k in range(n):
        j = i + q + (1 if k < r else 0)
        out.append(items[i:j])
        i = j
    return [c for c in out if c]


def pmap(fn, items, jobs=None, rss_mb=300, label=""):
    """fn(item) for every item, at most min(jobs, pool) at once machine-wide; returns the results in item order.
    An exception in fn is re-raised (after every started case has ended) for the first failing item."""
    items = list(items)
    pool_n = pool_size(rss_mb)
    n = pool_n
    if jobs is not None:
        n = min(n, max(1, jobs))
    if n <= 1 or len(items) <= 1:
        return [fn(x) for x in items]
    d = os.environ.get("OMNG_TEST_SLOTDIR", DEFAULT_DIR)
    if nested(d):                      # inside a slot already: run in it, one by one (NESTING above)
        return [fn(x) for x in items]

    def one(x):
        with Slot(pool_n, d):
            _held.slot = True
            try:
                return fn(x)
            finally:
                _held.slot = False

    with _env_lock:                    # every program a case starts inherits it (see NESTING above); restored afterwards,
        old = os.environ.get("OMNG_TEST_NESTED")        # so a driver's NEXT pmap (a second phase) is parallel again
        os.environ["OMNG_TEST_NESTED"] = "1"
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(n, len(items)), thread_name_prefix=label or "slot") as ex:
            futs = [ex.submit(one, x) for x in items]
            concurrent.futures.wait(futs)
    finally:
        with _env_lock:
            if old is None:
                os.environ.pop("OMNG_TEST_NESTED", None)
            else:
                os.environ["OMNG_TEST_NESTED"] = old
    return [f.result() for f in futs]


def nested_check(slots, mod_dir=HERE, timeout=20.0, slotdir=None):
    """TASKS #680's nested user, the shape that hung: an outer pmap whose cases each start a child with an environment built
    BEFORE the pmap (no OMNG_TEST_NESTED, as envguard_mutate.py's ENV), the child running a pmap of its own. Runs the test_slots
    found in mod_dir with OMNG_TEST_SLOTS=slots in its own process group; killed after timeout (a deadlock reads as a failure,
    never a hang). Returns (finished, detail)."""
    import signal, subprocess, sys, tempfile
    child = ("import sys,time\nsys.path.insert(0,%r)\nimport test_slots\n"
             "print(test_slots.pmap(lambda x: (time.sleep(0.05), x * x)[1], range(4)))" % mod_dir)
    outer = ("import os,subprocess,sys\nsys.path.insert(0,%r)\nimport test_slots\nENV = dict(os.environ)\n"
             "r = test_slots.pmap(lambda i: subprocess.run([sys.executable, '-c', %r], env=ENV, capture_output=True,"
             " text=True).stdout.strip(), range(%d))\nprint(repr(r))" % (mod_dir, child, max(2, slots)))
    with tempfile.TemporaryDirectory(prefix="slots_nest.") as td:
        env = dict(os.environ, OMNG_TEST_SLOTS=str(slots), OMNG_TEST_SLOTDIR=slotdir or td)
        env.pop("OMNG_TEST_NESTED", None)
        pr = subprocess.Popen([sys.executable, "-c", outer], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, start_new_session=True)
        try:
            out, _ = pr.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(pr.pid, signal.SIGKILL)          # the whole tree: blocked grandchildren must not outlive the check
            pr.communicate()
            return False, "deadlocked: no answer in %.0f s" % timeout
    want = repr(["[0, 1, 4, 9]"] * max(2, slots))
    return out.strip() == want, "rc %d output %r" % (pr.returncode, out.strip()[-120:])


def selftest():
    import subprocess, sys, tempfile
    ok = True
    with tempfile.TemporaryDirectory() as d:
        os.environ["OMNG_TEST_SLOTDIR"] = d
        os.environ.pop("OMNG_TEST_NESTED", None)
        os.environ["OMNG_TEST_SLOTS"] = "3"
        live, peak, lk = [0], [0], threading.Lock()

        def work(x):
            with lk:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.15)
            with lk:
                live[0] -= 1
            return x * x

        t0 = time.time()
        r = pmap(work, range(9))
        dt = time.time() - t0
        checks = [("results in item order", r == [x * x for x in range(9)]),
                  ("never more than 3 at once", peak[0] <= 3),
                  ("actually parallel (3 at once seen)", peak[0] == 3),
                  ("9 x 0.15 s in ~3 rounds (< 0.9 s)", dt < 0.9)]
        checks.append(("OMNG_TEST_NESTED restored after pmap", "OMNG_TEST_NESTED" not in os.environ))
        # nested: a pmap inside a case (in-process, or a child that inherits OMNG_TEST_NESTED=1) runs serially, no slots
        inner_peak = []

        def outer(x):
            peak[0] = 0
            r_ = pmap(work, range(3))
            inner_peak.append(peak[0])
            return r_

        os.environ["OMNG_TEST_SLOTS"] = "1"       # one outer case at a time, so the inner peak is the inner pmap's own
        pmap(outer, range(1))
        os.environ["OMNG_TEST_SLOTS"] = "3"
        r2 = pmap(outer, range(2))
        checks.append(("nested pmap runs one at a time (no deadlock with all slots held)",
                       r2 == [[0, 1, 4]] * 2 and inner_peak and max(inner_peak) <= 2))
        seen = pmap(lambda x: subprocess.run([sys.executable, "-c", "import os; print(os.environ.get('OMNG_TEST_NESTED'))"],
                                             capture_output=True, text=True).stdout.strip(), range(2))
        checks.append(("a child of a case inherits OMNG_TEST_NESTED=1", seen == ["1", "1"]))
        # the slots are machine-wide: a second process holding all 3 slots blocks this one
        os.environ.pop("OMNG_TEST_NESTED", None)
        holder = subprocess.Popen([sys.executable, "-c",
                                   "import fcntl,sys,time\nfs=[open('%s/%%d'%%i,'a') for i in range(3)]\n"
                                   "[fcntl.flock(f,fcntl.LOCK_EX) for f in fs]\nprint('held',flush=True)\ntime.sleep(0.6)" % d],
                                  stdout=subprocess.PIPE, text=True)
        holder.stdout.readline()
        t0 = time.time()
        pmap(lambda x: x, range(2))
        checks.append(("waits for slots another process holds (>= 0.4 s)", time.time() - t0 >= 0.4))
        holder.wait()
        # fairness (#524): another process keeps both slots busy with a long list of short cases; a pmap started after it
        # must get a slot within a few cases, not after the whole list (before the turnstile: after it, ~3 s here)
        os.environ.pop("OMNG_TEST_NESTED", None)
        os.environ["OMNG_TEST_SLOTS"] = "2"
        hog = subprocess.Popen([sys.executable, "-c",
                                "import sys,time\nsys.path.insert(0,%r)\nimport test_slots\nprint('go',flush=True)\n"
                                "test_slots.pmap(lambda x: time.sleep(0.1), range(60))\nprint('done',flush=True)" % HERE],
                               stdout=subprocess.PIPE, text=True, env=dict(os.environ))
        hog.stdout.readline()
        time.sleep(0.3)
        t0 = time.time()
        pmap(lambda x: x, range(2))
        waited = time.time() - t0
        hog_done = hog.stdout.readline().strip() == "done"
        hog.wait()
        checks.append(("a pool another process keeps busy hands over a slot within a few cases (%.2f s < 1 s)" % waited,
                       waited < 1.0 and hog_done))
        os.environ["OMNG_TEST_SLOTS"] = "1"
        os.environ.pop("OMNG_TEST_NESTED", None)
        peak[0] = 0
        pmap(work, range(3))
        checks.append(("OMNG_TEST_SLOTS=1 is serial", peak[0] == 1))
        err = None
        os.environ["OMNG_TEST_SLOTS"] = "3"
        os.environ.pop("OMNG_TEST_NESTED", None)
        try:
            pmap(lambda x: 1 // (x - 2), range(4))
        except ZeroDivisionError as e:
            err = e
        checks.append(("an exception in a case is re-raised", err is not None))
        checks.append(("chunks keep order and cover everything",
                       sum(chunks(range(10), 3), []) == list(range(10)) and [len(c) for c in chunks(range(10), 3)] == [4, 3, 3]
                       and chunks(range(2), 5) == [[0], [1]] and chunks([], 3) == []))
        # TASKS #680: a nested user whose children lost OMNG_TEST_NESTED (an env built before pmap) must finish at any pool
        # size — it deadlocked on the pre-#680 pool at 2 slots and above (the parent's cases held every slot)
        for k in (1, 2):
            done, detail = nested_check(k)
            checks.append(("a nested user with a pre-built child env finishes at OMNG_TEST_SLOTS=%d (%s)" % (k, detail), done))
        # mark 3 alone: a child of a slot holder with a SCRUBBED environment is nested; one of a non-holder is not
        os.environ["OMNG_TEST_SLOTS"] = "2"
        probe = "import sys\nsys.path.insert(0,%r)\nimport test_slots\nprint(test_slots.nested(%r))" % (HERE, d)
        scrub = {k: v for k, v in os.environ.items() if k != "OMNG_TEST_NESTED"}
        seen = pmap(lambda x: subprocess.run([sys.executable, "-c", probe], env=scrub, capture_output=True,
                                             text=True).stdout.strip(), range(2))
        alone = subprocess.run([sys.executable, "-c", probe], env=scrub, capture_output=True, text=True).stdout.strip()
        checks.append(("a slot holder's child is nested with no env marker (%s), a non-holder's child is not (%s)" % (seen, alone),
                       seen == ["True", "True"] and alone == "False"))
        # the default size (no OMNG_TEST_SLOTS): as many cases at once as the pool has slots — the nesting test cost no parallelism
        os.environ.pop("OMNG_TEST_SLOTS", None)
        os.environ.pop("OMNG_TEST_NESTED", None)
        dn = pool_size()
        live[0] = peak[0] = 0

        def slow(x):
            with lk:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.3)
            with lk:
                live[0] -= 1
        pmap(slow, range(dn))
        checks.append(("the default-size pool (%d slots) runs %d at once (seen %d)" % (dn, dn, peak[0]), peak[0] == dn))
        os.environ["OMNG_TEST_SLOTS"] = "3"
        os.environ["OMNG_TEST_NESTED"] = "1"
        checks.append(("width() is 1 when nested", width() == 1))
        os.environ.pop("OMNG_TEST_NESTED", None)
        checks.append(("width() is the pool size otherwise", width() == 3))
    for name, good in checks:
        print("  %s  %s" % ("PASS" if good else "FAIL", name))
        ok &= good
    print("test_slots: selftest %s (%d clauses)" % ("PASSED" if ok else "FAILED", len(checks)))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["--nested-check"]:     # --nested-check SLOTS [MODULE_DIR]: TASKS #680's user on any copy of this file
        ok_, why = nested_check(int(sys.argv[2]), *(sys.argv[3:4] or [HERE]))
        print("nested-check slots=%s: %s (%s)" % (sys.argv[2], "FINISHED" if ok_ else "FAILED", why))
        sys.exit(0 if ok_ else 1)
    sys.exit(selftest() if sys.argv[1:] == ["--selftest"] else (print(pool_size()) or 0))
