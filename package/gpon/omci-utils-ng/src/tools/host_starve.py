#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""host_starve.py — was a timing row SLOW, or was it STARVED by the host? (W837, 2026-10-21). TEST ONLY.

    import sys, os; sys.path.insert(0, <omci-utils-ng>/tools); import host_starve as HS
    m = HS.Meter()
    m.add_proc("daemon", pid)                 # every thread of a process under test (qemu-user: one host thread per guest thread)
    m.add_thread("fake", agg="sum")           # a harness thread on the measured path (default: the calling thread)
    a = m.snap(); ...the timed window...; b = m.snap()
    w = m.waits(a, b)                         # {label: run-queue wait in the window, ms} — per label its MAX or SUM (below)
    v = HS.verdict(raw_ok, corrected_ok)      # "PASS" | "BROKEN" | "FAIL"
    m.start(); ...; m.stop(); m.wait_between(t0_ms, t1_ms, clock="mono")   # the same from a 20 ms background history

WHY. Timing rows (omci_ngd's drain latency under the guardian's 200 ms grace, FAST samples 1 s apart, the sfp_i2c DDM pass
count, the LuCI page's poll cadence) failed under host load ~20 — other agents building — and passed alone: the program under
test was not SLOW, it was not RUNNING. A wall-clock threshold cannot tell the two apart (METHOD 17: a probe that cannot tell
"no signal" from "not measuring" must report BROKEN PROBE). This module measures the one quantity that separates them: how long
the measured threads sat RUNNABLE on a run queue without a CPU — /proc/<pid>/task/<tid>/schedstat field 2 (run_delay, ns;
the kernel's sched_info, present whenever CONFIG_SCHED_INFO is, independent of kernel.sched_schedstats).

THE RULE (the callers apply it per sample, never to a run's average):
    raw within the bound                               -> PASS
    raw over the bound, (raw - run-queue wait) within  -> BROKEN PROBE (host starved: the numbers), exit RC_STARVED unless a
                                                          row FAILED
    (raw - run-queue wait) still over the bound        -> FAIL
A real defect is time the program spends RUNNING (a CPU-bound tick) or BLOCKED (a sleep, a blocking read, a lock): neither is
run-queue wait, so a defect stays over the bound after the subtraction and FAILS at any load. The bound is never widened.
CONSERVATIVE BY CONSTRUCTION: a label's threads are combined by MAX by default (two threads of one process waiting at the
same moment are one delay, and a helper thread's wait must not add to the worker's); agg="sum" only for threads that are
RUNNABLE ONLY WHILE SERVING the program under test (a fake device blocked in recv otherwise, the program blocked on its reply):
their every wait is on the path and in sequence, so the sum is the path's wait, not an over-count — the caller asserts that
when it chooses "sum". Labels on one causal chain (the daemon, its fakes) are summed by total();
wait_between() uses the history samples INSIDE [t0, t1] only (the outer ones would count wait from outside the window), so
it under-counts, and an under-count can only turn a BROKEN into a FAIL, never a FAIL into a PASS.

EXIT CONVENTION (shared by every row that uses this, read by tools/suite_stamp.py): RC_STARVED = 75 (sysexits EX_TEMPFAIL)
when the only non-passing rows were BROKEN (host starved); 1 when any row FAILED. Each starved row is also appended to
$SUITE_STARVED_LOG (one line "<row>\\t<numbers>") when set — suite_stamp sets it for a run.

LIMITS
  · Run-queue wait is the CFS/EEVDF run_delay of a RUNNABLE thread. Time a thread is not runnable for host reasons is NOT
    counted: a cgroup CPU-quota throttle (cpu.max; the throttled task is dequeued), a page fault served from swap, an I/O wait.
    Under those the rows still FAIL (the safe direction). DATA 2026-10-21: this host's agent scopes have cpu.max "max".
  · qemu-user maps each guest thread to one host thread; qemu's own helper threads (its RCU thread) are counted with the
    guest's — they sleep almost always, and the max-per-label rule keeps a helper's wait from adding to the guest's.
  · Only processes of this uid can be read (schedstat is world-readable on this kernel, the task list needs ptrace access
    to nothing). A process that exits between two snaps loses its threads from the delta (no wait counted: conservative).
  · run_delay is credited when a waiting thread next GETS a CPU (sched_info_arrive), so a thread starved RIGHT NOW reads no
    wait yet (W858: a qemu thread under SCHED_IDLE beside pinned spinners read 0 ms for 11 s, then 11.46 s at once). A caller
    that ends a wait on the corrected time must see in-progress starvation itself (W858's quit row: the thread in state 'R'
    with no CPU-time progress since its previous pass extends the wait).
  · Threads of one process can wait IN SEQUENCE (qemu's leader exits, then its RCU helper must run before wait4 returns):
    the per-label MAX under-counts that — measure the one thread on the path (add_tasks_fn) rather than the process.
  · The background history is sampled by a Python thread: when the HARNESS is starved its samples are late and sparse, so
    wait_between under-counts (conservative); its own lateness is reported as `meter_late_ms` for the numbers.

    host_starve.py --selftest     known answers: a blocked thread waits 0 ns; a process pinned to one CPU beside three
                                  pinned spinners waits >= 100 ms of a 400 ms run; the verdict table; the conservative history
"""
import os, sys, threading, time

RC_STARVED = 75


def _read_ss(pid, tid):
    try:
        with open("/proc/%d/task/%d/schedstat" % (pid, tid)) as f:
            v = f.read().split()
        return int(v[0]), int(v[1])
    except (OSError, ValueError, IndexError):
        return None


def _comm(pid, tid):
    try:
        with open("/proc/%d/task/%d/comm" % (pid, tid)) as f:
            return f.read().strip()
    except OSError:
        return None


def descendants(pid):
    """pid and every process below it (/proc/<pid>/task/*/children)"""
    out, todo = [], [int(pid)]
    while todo:
        p = todo.pop()
        if p in out:
            continue
        out.append(p)
        todo += _children(p)
    return out


def cmdline(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode("utf-8", "replace")
    except OSError:
        return ""


def _tids(pid):
    try:
        return [int(x) for x in os.listdir("/proc/%d/task" % pid)]
    except OSError:
        return []


def _children(pid):
    out = []
    for tid in _tids(pid):
        try:
            with open("/proc/%d/task/%d/children" % (pid, tid)) as f:
                out += [int(x) for x in f.read().split()]
        except OSError:
            pass
    return out


def mono_ms():
    return time.clock_gettime(time.CLOCK_MONOTONIC) * 1000.0


class Snap:
    __slots__ = ("wall", "mono", "v")

    def __init__(self, wall, mono, v):
        self.wall, self.mono, self.v = wall, mono, v


class Meter:
    def __init__(self, period=0.02):
        self.procs, self.threads, self.thread_fns = {}, {}, {}   # label -> [(pid, children)] / [(pid, tid)] / [fn -> [tid]]
        self.aggs, self.task_fns = {}, {}                        # label -> "max" (default) | "sum" / [fn -> [(pid, tid)]]
        self.period, self.hist, self.meter_late_ms = period, [], 0.0
        self._stop, self._th, self._lock = False, None, threading.Lock()

    def _agg(self, label, agg):
        if agg not in ("max", "sum") or self.aggs.get(label, agg) != agg:
            raise ValueError("host_starve: label %s: aggregation %s (already %s)" % (label, agg, self.aggs.get(label)))
        self.aggs[label] = agg

    def add_proc(self, label, pid, children=False, agg="max", comm=None):
        """every thread of pid (and of its descendants when children) — or, with comm, only the threads whose name
        (/proc/<pid>/task/<tid>/comm) is in comm: Chromium's renderer main thread is "CrRendererMain" in a child process"""
        self._agg(label, agg)
        self.procs.setdefault(label, []).append((int(pid), children, tuple(comm) if comm else None))
        return self

    def add_thread(self, label, tid=None, agg="max"):
        self._agg(label, agg)
        self.threads.setdefault(label, []).append((os.getpid(), threading.get_native_id() if tid is None else int(tid)))
        return self

    def add_tasks_fn(self, label, fn, agg="max"):
        """threads of ANY process found while the meter runs: fn() -> [(pid, tid)] (Chromium's renderers: their main thread
        is named after the program, so they are picked by their command line — luci_live_check.py's renderer_meter)"""
        self._agg(label, agg)
        self.task_fns.setdefault(label, []).append(fn)
        return self

    def add_threads_fn(self, label, fn, agg="max"):
        """threads of THIS process that appear while the meter runs (a fake device's per-connection server): fn() -> [tid]"""
        self._agg(label, agg)
        self.thread_fns.setdefault(label, []).append(fn)
        return self

    def snap(self):
        v = {}
        for label, ps in self.procs.items():
            for pid, ch, comm in ps:
                todo, seen = [pid], set()
                while todo:
                    p = todo.pop()
                    if p in seen:
                        continue
                    seen.add(p)
                    for tid in _tids(p):
                        if comm and _comm(p, tid) not in comm:
                            continue
                        s = _read_ss(p, tid)
                        if s:
                            v[(label, p, tid)] = s
                    if ch:
                        todo += _children(p)
        me = os.getpid()
        for label, ts in list(self.threads.items()) + [(lb, [(me, x) for fn in fns for x in fn() if x])
                                                        for lb, fns in self.thread_fns.items()] + \
                [(lb, [x for fn in fns for x in fn()]) for lb, fns in self.task_fns.items()]:
            for pid, tid in ts:
                s = _read_ss(pid, tid)
                if s:
                    v[(label, pid, tid)] = s
        return Snap(time.time(), mono_ms(), v)

    @staticmethod
    def wait_ms(a, b, aggs=None):
        """{label: the run-queue wait between snaps a and b, ms} — per label the MAX over its threads, or their SUM where
        aggs[label] == "sum" (threads present in both snaps only)"""
        out = {}
        for k, (c1, w1) in b.v.items():
            if k in a.v:
                d = (w1 - a.v[k][1]) / 1e6
                out[k[0]] = out.get(k[0], 0.0) + d if (aggs or {}).get(k[0]) == "sum" else max(out.get(k[0], 0.0), d)
        return out

    def waits(self, a, b):
        return self.wait_ms(a, b, self.aggs)

    @staticmethod
    def cpu_ms(a, b):
        out = {}
        for k, (c1, w1) in b.v.items():
            if k in a.v:
                d = (c1 - a.v[k][0]) / 1e6
                out[k[0]] = max(out.get(k[0], 0.0), d)
        return out

    # ---- background history
    def _run(self):
        nxt = time.monotonic()
        while not self._stop:
            s = self.snap()
            with self._lock:
                self.hist.append(s)
            nxt += self.period
            now = time.monotonic()
            if now > nxt:
                self.meter_late_ms = max(self.meter_late_ms, (now - nxt) * 1000.0)
                nxt = now
            else:
                time.sleep(nxt - now)

    def start(self):
        self._stop = False
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()
        return self

    def stop(self):
        self._stop = True
        if self._th:
            self._th.join(2.0)

    def wait_between(self, t0, t1, clock="mono"):
        """{label: wait ms} between the first history snap at/after t0 and the last at/before t1 (INSIDE the window: an
        under-count, never an over-count); {} when fewer than two snaps fall inside"""
        with self._lock:
            h = list(self.hist)
        get = (lambda s: s.mono) if clock == "mono" else (lambda s: s.wall)
        inside = [s for s in h if t0 <= get(s) <= t1]
        if len(inside) < 2:
            return {}
        return self.waits(inside[0], inside[-1])


def total(waits, labels=None):
    """the chain's wait: the per-label maxima summed over the labels given (all when None)"""
    return sum(v for k, v in waits.items() if labels is None or k in labels)


def verdict(raw_ok, corrected_ok):
    return "PASS" if raw_ok else ("BROKEN" if corrected_ok else "FAIL")


def note_starved(row, text):
    p = os.environ.get("SUITE_STARVED_LOG")
    if p:
        try:
            with open(p, "a") as f:
                f.write("%s\t%s\n" % (row, text.replace("\n", " ")))
        except OSError:
            pass


def end_rc(n_fail, n_broken):
    return 1 if n_fail else (RC_STARVED if n_broken else 0)


# ------------------------------------------------------------------------------------------------ selftest
def selftest():
    import subprocess
    checks = []
    # 1. a thread blocked on an Event is never runnable: its run-queue wait over 0.3 s is exactly 0
    ev = threading.Event()
    tid = []
    th = threading.Thread(target=lambda: (tid.append(threading.get_native_id()), ev.wait()), daemon=True)
    th.start()
    while not tid:
        time.sleep(0.001)
    time.sleep(0.05)
    m = Meter().add_thread("blocked", tid[0])
    a = m.snap()
    time.sleep(0.3)
    b = m.snap()
    ev.set()
    th.join()
    w = Meter.wait_ms(a, b)
    checks.append(("a blocked thread: wait 0 over 0.3 s (got %s)" % w, w.get("blocked") == 0.0))
    # 2. the positive control: a spinning child pinned to ONE cpu beside three pinned spinners must wait >= 100 ms of 0.4 s
    cpu = sorted(os.sched_getaffinity(0))[-1]
    spin = "import os,time; os.sched_setaffinity(0,{%d}); t=time.time()+%s\nwhile time.time()<t: pass"
    hogs = [subprocess.Popen([sys.executable, "-c", spin % (cpu, "3.0")]) for _ in range(3)]
    try:
        time.sleep(0.2)
        kid = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read(1); " + (spin % (cpu, "0.4")).replace("\n", "\n")],
                               stdin=subprocess.PIPE)
        m = Meter().add_proc("kid", kid.pid)
        time.sleep(0.1)                                   # the interpreter start-up is outside the window
        a = m.snap()
        kid.stdin.write(b"x")
        kid.stdin.flush()
        t0 = time.time()
        while kid.poll() is None and time.time() - t0 < 0.38:
            time.sleep(0.01)
        b = m.snap()
        kid.wait(10)
        w, c = Meter.wait_ms(a, b), Meter.cpu_ms(a, b)
        checks.append(("a starved child (4 spinners on cpu %d): wait >= 100 ms (wait %.0f ms, cpu %.0f ms)"
                       % (cpu, w.get("kid", 0), c.get("kid", 0)), w.get("kid", 0) >= 100.0))
    finally:
        for h in hogs:
            h.kill()
            h.wait()
    # 3. the verdict table
    checks.append(("verdict: raw ok -> PASS; raw bad + corrected ok -> BROKEN; both bad -> FAIL",
                   (verdict(True, False), verdict(False, True), verdict(False, False)) == ("PASS", "BROKEN", "FAIL")))
    checks.append(("end_rc: a FAIL wins over BROKEN; BROKEN alone 75; nothing 0",
                   (end_rc(1, 3), end_rc(0, 2), end_rc(0, 0)) == (1, 75, 0)))
    # 4. the history is read INSIDE the window only (an under-count)
    m = Meter()
    m.hist = [Snap(0, t, {("d", 1, 1): (0, int(w * 1e6))}) for t, w in ((0, 0), (100, 50), (200, 150), (300, 400))]
    checks.append(("wait_between(50, 250) = 150 - 50 (inner snaps 100 and 200), not 400",
                   m.wait_between(50, 250) == {"d": 100.0}))
    checks.append(("wait_between with < 2 snaps inside = {} (no evidence, no forgiveness)", m.wait_between(110, 190) == {}))
    # 5. max per label, sum over labels
    a = Snap(0, 0, {("d", 1, 1): (0, 0), ("d", 1, 2): (0, 0), ("f", 2, 3): (0, 0)})
    b = Snap(0, 0, {("d", 1, 1): (0, 30 * 10 ** 6), ("d", 1, 2): (0, 20 * 10 ** 6), ("f", 2, 3): (0, 5 * 10 ** 6)})
    w = Meter.wait_ms(a, b)
    checks.append(("two threads of one label: max (30), not sum (50); labels summed: 35", w == {"d": 30.0, "f": 5.0} and total(w) == 35.0))
    checks.append(("a \"sum\" label adds its threads (30 + 20)", Meter.wait_ms(a, b, {"d": "sum"})["d"] == 50.0))
    # 6. the comm filter: this process's threads by name (a named helper thread is found, the main thread is not)
    evn, got = threading.Event(), []
    th = threading.Thread(target=lambda: (got.append(threading.get_native_id()), evn.wait()), name="hs-probe", daemon=True)
    th.start()
    while not got:
        time.sleep(0.001)
    try:
        with open("/proc/self/task/%d/comm" % got[0], "w") as f:
            f.write("hs-probe")
    except OSError:
        pass
    keys = Meter().add_proc("p", os.getpid(), comm=("hs-probe",)).snap().v
    evn.set()
    th.join()
    checks.append(("add_proc(comm=...) keeps only the named thread (%s)" % sorted(k[2] for k in keys),
                   [k[2] for k in keys] == [got[0]]))
    m = Meter().add_proc("x", 1)
    try:
        m.add_thread("x", 1, agg="sum")
        checks.append(("one label, two aggregations -> refused", False))
    except ValueError:
        checks.append(("one label, two aggregations -> refused", True))
    ok = True
    for n, g in checks:
        print("  %s  %s" % ("PASS" if g else "FAIL", n))
        ok &= g
    print("host_starve: selftest %s (%d clauses)" % ("PASSED" if ok else "FAILED", len(checks)))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    print(__doc__)
    sys.exit(2)
