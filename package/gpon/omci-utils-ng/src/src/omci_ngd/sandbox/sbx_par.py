#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sbx_par.py — run a sandbox driver's scenarios in parallel, one CHILD PROCESS per scenario (TASKS #512). TEST ONLY.

    import sbx_par
    par = sbx_par.run(__file__, sbx_par.units(names, PARTS), lambda n, k: ["--root", top, "--bin", binary, "--scen", n],
                      est=EST)                      # a list, or None: the old in-process loop
    rc = sbx_par.replay(par, PASSES, FAILS)          # the children's output in scenario order; rc = the serial loop's end

Why processes and not threads: integ.py, events_sbx.py and live_sbx.py chdir() into a scenario's tree (AF_UNIX paths are
<= 107 bytes) and keep their PASSES / FAILS in module globals — both are per-PROCESS state. Each child runs exactly one
scenario (or one independent PART of a scenario, `--part k`: integ.py's fallback = six daemons one after another) with
`--worker` (no EMPTY-root check: its siblings share <root>, and every scenario's trees are named after it, so two
scenarios never share a directory — a duplicate name already failed os.makedirs in the serial run), prints its lines as
the serial loop did, and ends with ONE line `RESULT_MARK + json {"p": [...], "f": [...], "b": [...]}` (b: rows a starved host left
unmeasured, W837). The parent prints
each child's output in SCENARIO order after it ended (never while children run), so the output is the serial output.
The bound is tools/test_slots.py's machine-wide pool (found next to this tree, or under the cwd — test/mutate.py runs a
copy of src/omci_ngd from the omci-utils-ng top); without it, or with one scenario, run() returns None and the driver
keeps its old serial loop. Scheduling: the units with the largest est (seconds, measured) start first, so the longest
one does not start last; results are still returned and printed in scenario order.
"""
import json, os, subprocess, sys

RESULT_MARK = "@@SBX-RESULT "
HERE = os.path.dirname(os.path.abspath(__file__))


def _slots():
    for d in (os.path.join(HERE, "..", "..", "..", "tools"), os.path.join(os.getcwd(), "tools")):
        if os.path.isfile(os.path.join(d, "test_slots.py")):
            sys.path.insert(0, os.path.realpath(d))
            import test_slots
            return test_slots
    return None


def worker_result(passes, fails, broken=None):
    """the child's last line (broken: W837's host-starved rows, tools/host_starve.py)"""
    print(RESULT_MARK + json.dumps({"p": passes, "f": fails, "b": broken or []}))
    sys.stdout.flush()


def units(names, parts):
    """the work items: (name, None) per scenario, or (name, k) per independent part k of a scenario listed in parts"""
    return [(n, k) for n in names for k in (range(len(parts[n])) if n in parts else [None])]


def run(script, items, argv_of, est=None, rss_mb=150, label="sbx"):
    """[(stdout text without the result line, stderr text, rc, {"p","f"} or None)] in items order, or None (serial).
    items: units(); argv_of(name, part) -> the child's argv. est {"name" or "name/k": seconds}: the long ones start first
    (longest-processing-time order; a unit not in est counts 1 s) — the results come back in items order regardless."""
    ts = _slots()
    if ts is None or len(items) < 2:
        return None
    est = est or {}

    def cost(u):
        return est.get("%s/%s" % u, est.get(u[0], 1)) if u[1] is not None else est.get(u[0], 1)

    def one(u):
        argv = argv_of(*u) + (["--part", str(u[1])] if u[1] is not None else [])
        p = subprocess.run([sys.executable, os.path.abspath(script)] + argv + ["--worker"], capture_output=True)
        out, err = p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
        res, keep = None, []
        for line in out.splitlines(True):
            if line.startswith(RESULT_MARK):
                res = json.loads(line[len(RESULT_MARK):])
            else:
                keep.append(line)
        return "".join(keep), err, p.returncode, res

    perm = sorted(range(len(items)), key=lambda i: (-cost(items[i]), i))
    got = ts.pmap(one, [items[i] for i in perm], rss_mb=rss_mb, label=label)
    out = [None] * len(items)
    for i, r in zip(perm, got):
        out[i] = r
    return out


def replay(results, passes, fails, broken=None):
    """print the children's output in order, accumulating their PASSES / FAILS (and BROKEN rows into `broken` when given);
    returns None when every child gave its result, else the rc of the first one that did not (the serial loop ended there: a
    BROKEN PROBE exit, a traceback)"""
    for text, err, rc, res in results:
        sys.stdout.write(text)
        sys.stdout.flush()
        if err:
            sys.stderr.write(err)
            sys.stderr.flush()
        if res is None:
            return rc if rc else 1
        passes.extend(res["p"])
        fails.extend(res["f"])
        if broken is not None:
            broken.extend(res.get("b", []))
    return None
