#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""mutlib.py — the ONE mutation runner of omci-utils-ng's tests of tests (TASKS #658, W928; W905 F-MUTLIB + F-DISK).

A mutation harness keeps its MUTANT TABLE and says how ONE mutant is built and judged; this module does the rest, the same way
for every harness:

    import sys, os; sys.path.insert(0, os.path.join(<omci-utils-ng>, "tools")); import mutlib
    muts = [mutlib.Mutant(name, [(file, needle, replacement), ...], row) for ... in MUTANTS]
    def control(d):  ...build + run the UNMUTATED copy in d; return None (passes) or a failure text (raise mutlib.Broken too)
    def one(m, d):   ...mutlib.apply_once(<copy in d>, m); build; check; return mutlib.caught(detail) / mutlib.survived(detail)
    return mutlib.run("fh_mutate", muts, one, control=control, work=WORK, rss_mb=300)

What run() guarantees (each one a rule every harness used to re-implement, unevenly):
  * the CONTROL runs FIRST and must pass — a failing control is BROKEN (rc 2) and no mutant runs (a mutant "caught" by a test
    that fails anyway measures nothing). `control` is one callable or a list of (name, callable) run in parallel.
  * every mutant runs in its own directory <work>/<name>, in parallel through tools/test_slots.py's machine-wide pool; the
    lines are printed afterwards in TABLE order, one per mutant: `<label>: CAUGHT|SURVIVED|BROKEN|TIMEOUT|STARVED <name> <detail>`.
  * a needle that does not occur EXACTLY ONCE is BROKEN PROBE (apply_once / once), never a pass and never a skip.
  * a mutant that SURVIVES fails the run loudly (rc 1); an exception in the harness's code, or a check that exceeds its
    timeout (subprocess.TimeoutExpired), is reported on that mutant's line (BROKEN / TIMEOUT, rc 2), never a traceback that
    hides the other mutants; a check killed by a signal shows as `killed by signal N` (sh()).
  * F-DISK: a CAUGHT mutant's directory is removed as soon as it is judged, the control's once it passed, and <work> itself
    when every mutant was caught (clean_work); a surviving / broken mutant's tree is KEPT and its path printed.
  * rc 0 every mutant caught · 1 one survived · 2 BROKEN (control, needle, build, harness error, timeout) · 75 none survived or
    broke but a timed check was left unmeasured by a starved host (a mutant's or a control's starved(); tools/host_starve.py)
    — worst first: 2 > 1 > 75. A control returns None (passes), a failure text, or starved(detail) (passes, rc 75 at best).

Helpers for the build shapes the harnesses share:
  copy_dir(src, dst, m)          a copy of one source directory with m's edits applied in it
  copy_tree(top, dst)            the tree copy of the omio method (src lib tools tests [+rt smoke] Makefile, build/mips + build/host
                                 with their mtimes, so make in the copy rebuilds only what the mutant touched)
  compile_cmd(mk, target, src)   the compiler line `make -n` prints for target with src as the changed input;
  rebuild(mk, base, target, {src: mutated_src}, out)   that line with the sources swapped and the output renamed
  sh(cmd, ...)                   subprocess with combined output; Run(rc, out) — rc < 0 = killed by that signal
  applet_main(label, tool, pfx, prog, table)   the whole harness of the omng applets fh / mp / ug (three builds per mutant)

    mutlib.py --selftest      the runner's own clauses on a synthetic harness (rc 0 = every clause holds)

Environment (every harness on mutlib, no option of its own needed):
  MUTLIB_ONLY=a,b             run only those mutants (an unknown name is BROKEN)
  MUTLIB_PLANT_SURVIVOR=1     add `_planted_survivor`: the first mutant's first needle replaced by ITSELF (the unmutated code
                              under that mutant's check) — it must SURVIVE and the run must end rc 1; the per-harness proof that
                              this harness still reports a survivor (W928): `MUTLIB_ONLY=<one> MUTLIB_PLANT_SURVIVOR=1 make <target>`

Limits: the pool bounds CASES, not processes (test_slots.py). run() trusts `one` to judge its own check — the NAMED check
that must fail is the harness's business (each harness's table keeps it); run() only enforces control-first, once-only
needles, the verdict accounting and the cleanup. A harness that mutates a SHARED tree in place cannot use the parallel path
(none does: every mutant gets a directory of its own).
"""
import os
import shlex
import shutil
import subprocess
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_slots  # noqa: E402

CAUGHT, SURVIVED, BROKEN, TIMEOUT, STARVED = "CAUGHT", "SURVIVED", "BROKEN", "TIMEOUT", "STARVED"


class Broken(Exception):
    """the probe cannot measure (a needle not exactly once, a build failing, a check producing no verdict)"""


class Mutant:
    """name · edits = [(file, needle, replacement)] applied in order (a later edit sees the earlier ones) · row = the
    harness's own table row (its kind / side / named check), untouched"""
    __slots__ = ("name", "edits", "row")

    def __init__(self, name, edits, row=None):
        self.name, self.edits, self.row = name, list(edits), row

    def __repr__(self):
        return "Mutant(%r)" % self.name


class Outcome:
    __slots__ = ("verdict", "detail")

    def __init__(self, verdict, detail=""):
        self.verdict, self.detail = verdict, detail


def caught(detail=""):
    return Outcome(CAUGHT, detail)


def survived(detail=""):
    return Outcome(SURVIVED, detail)


def starved(detail=""):
    return Outcome(STARVED, detail)


def verdict(ok, detail=""):
    return Outcome(CAUGHT if ok else SURVIVED, detail)


def once(text, needle, repl, where=""):
    """text with needle replaced; the needle must occur exactly once (else Broken)"""
    n = text.count(needle)
    if n != 1:
        raise Broken("needle occurs %d times%s: %r" % (n, " in " + where if where else "", needle[:70]))
    return text.replace(needle, repl)


def mutate_texts(m, read):
    """{file: mutated text} for m.edits; read(file) gives a file's original text (edits to one file chain)"""
    texts = {}
    for f, needle, repl in m.edits:
        texts[f] = once(texts[f] if f in texts else read(f), needle, repl, f)
    return texts


def apply_once(root, m):
    """apply m.edits to the files under root in place (each needle exactly once); the files' mtimes move (make sees them)"""
    for f, t in mutate_texts(m, lambda f: open(os.path.join(root, f)).read()).items():
        p = os.path.join(root, f)
        with open(p, "w") as fh:
            fh.write(t)
        os.utime(p)


class Run:
    __slots__ = ("rc", "out")

    def __init__(self, rc, out):
        self.rc, self.out = rc, out

    def signal_note(self):
        return " (killed by signal %d)" % -self.rc if self.rc < 0 else ""


def sh(cmd, cwd=None, env=None, timeout=1800, stderr=True):
    """run cmd (a list, or a string for the shell); Run(rc, stdout [+ stderr]); TimeoutExpired propagates (run() reports it)"""
    p = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd, env=env, timeout=timeout, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT if stderr else subprocess.PIPE)
    return Run(p.returncode, p.stdout.decode(errors="replace"))


def rmtree_inside(path, inside):
    """remove path only if it is a real directory strictly inside `inside` (never a symlink, never `inside` itself)"""
    if not os.path.lexists(path):
        return
    rp, ri = os.path.realpath(path), os.path.realpath(inside)
    if os.path.islink(path) or not rp.startswith(ri + os.sep):
        raise Broken("refusing to remove %s (not a directory inside %s)" % (path, inside))
    shutil.rmtree(path)


def fresh_dir(path):
    """an empty directory at path (an existing one removed — refused for /, $HOME and the tree's top)"""
    rp = os.path.realpath(path)
    if rp in ("/", os.path.realpath(os.path.expanduser("~")), os.path.realpath(os.path.join(HERE, ".."))) or rp.count("/") < 3:
        raise Broken("refusing to use %s as a work directory" % path)
    if os.path.lexists(path):
        if os.path.islink(path):
            raise Broken("refusing a symlinked work directory %s" % path)
        shutil.rmtree(path)
    os.makedirs(path)
    return rp


def copy_dir(src, dst, m=None, ignore=("__pycache__",)):
    """dst = a copy of the directory src (ignore = shutil patterns), m's edits applied in it (m's files relative to dst)"""
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*ignore))
    if m is not None:
        apply_once(dst, m)
    return dst


TREE_SUBS = ("src", "lib", "tools", "tests")


def copy_tree(top, dst, subs=TREE_SUBS, files=("Makefile",), build=("mips", "host"), ignore=("__pycache__",)):
    """dst/omci-utils-ng: a copy of the tree (subs + files + build/<build> with their mtimes); returns its path"""
    c = os.path.join(dst, "omci-utils-ng")
    os.makedirs(c)
    for sub in subs:
        if os.path.isdir(os.path.join(top, sub)):
            shutil.copytree(os.path.join(top, sub), os.path.join(c, sub), symlinks=True,
                            ignore=shutil.ignore_patterns(*ignore))
    for f in files:
        shutil.copy2(os.path.join(top, f), c)
    for sub in build:
        s = os.path.join(top, "build", sub)
        if os.path.exists(s):
            if os.path.isdir(s):
                shutil.copytree(s, os.path.join(c, "build", sub), symlinks=True)
            else:
                os.makedirs(os.path.join(c, "build"), exist_ok=True)
                shutil.copy2(s, os.path.join(c, "build", sub))
    return c


def compile_cmd(mk, target, src_rel):
    """the compiler line `make -n -W src_rel target` prints in mk (the ONE line that names src_rel and writes target) or
    raises Broken"""
    import re
    p = subprocess.run(["make", "-s", "-n", "--no-print-directory", "-W", src_rel, target], cwd=mk, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    cmd = " ".join(l.rstrip("\\").strip() for l in p.stdout.splitlines() if l.strip())
    m = re.search(r"(\S*gcc .*?-o %s(?:\.full)? .*?)(?:;|$| \S*strip )" % re.escape(target), cmd)
    if p.returncode or not m or (" %s " % src_rel) not in m.group(1) + " ":
        raise Broken("cannot read the compile command of %s for %s:\n%s" % (target, src_rel, p.stdout[-1500:]))
    return m.group(1).strip()


def rebuild(mk, base, target, swaps, out):
    """base (compile_cmd's line) with every src_rel in swaps replaced by its file and `-o target[.full]` by `-o out`;
    raises Broken if it does not compile"""
    import re
    c = base + " "
    for src_rel, msrc in swaps.items():
        if (" %s " % src_rel) not in c:
            raise Broken("the compile command of %s does not name %s" % (target, src_rel))
        c = c.replace(" %s " % src_rel, " %s " % msrc)
    c = re.sub(r"-o %s(\.full)? " % re.escape(target), "-o %s " % out, c)
    b = subprocess.run(shlex.split(c), cwd=mk, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if b.returncode:
        raise Broken("does not compile\n%s" % b.stdout.decode(errors="replace")[-800:])
    return out


def select(mutants, only):
    """the mutants named in `only` (a comma list; empty = all) — an unknown name is Broken, never silently nothing"""
    if not only:
        return list(mutants)
    want = [w for w in only.split(",") if w]
    names = {m.name for m in mutants}
    bad = [w for w in want if w not in names]
    if bad:
        raise Broken("unknown mutant(s) %s" % ", ".join(bad))
    return [m for m in mutants if m.name in want]


def main(label, fn):
    """sys.exit(mutlib.main(label, main)): a Broken raised while a harness sets up (a compile line, a work dir, a missing
    input) is `<label>: BROKEN PROBE: …` rc 2, never a traceback whose rc 1 reads as a survivor"""
    try:
        return fn()
    except Broken as e:
        print("%s: BROKEN PROBE: %s" % (label, e))
        return 2


def _dirname(name):
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in name)[:80] or "_"


def run(label, mutants, one, control=None, work=None, rss_mb=300, jobs=None, clean_work=True, retired=None, cost=None,
        out=None):
    """run the control(s) first, then every mutant; print one line per mutant in table order and a summary; return the rc.
    one(m, d) -> Outcome (d = an empty directory of its own, or None without work); control(d) -> None | failure text.
    cost(m) -> a number: the pool starts the dearest first (the printed order stays the table's)."""
    w = out or sys.stdout

    def p(s):
        w.write(s + "\n")
        w.flush()

    try:
        mutants = select(mutants, os.environ.get("MUTLIB_ONLY", ""))
    except Broken as e:
        p("%s: BROKEN PROBE: MUTLIB_ONLY: %s" % (label, e))
        return 2
    if os.environ.get("MUTLIB_PLANT_SURVIVOR") == "1":      # the per-harness proof that a survivor still fails the run
        first = next((m for m in mutants if m.edits), None)
        if first:
            f, needle, _ = first.edits[0]
            mutants = list(mutants) + [Mutant("_planted_survivor", [(f, needle, needle)], first.row)]
    names = [m.name for m in mutants]
    if not mutants:
        p("%s: BROKEN PROBE: no mutant to run" % label)
        return 2
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        p("%s: BROKEN PROBE: mutant names not unique: %s" % (label, ", ".join(dup)))
        return 2
    if work:
        try:
            work = fresh_dir(work)
        except Broken as e:
            p("%s: BROKEN PROBE: %s" % (label, e))
            return 2
    ctl = [] if control is None else ([("control", control)] if callable(control) else list(control))

    def guarded(fn, d):
        try:
            if d:
                os.makedirs(d)
            return fn(d)
        except subprocess.TimeoutExpired as e:
            return Outcome(TIMEOUT, "a check exceeded its %s s timeout: %s" % (e.timeout, _short(e.cmd)))
        except Broken as e:
            return Outcome(BROKEN, str(e))
        except Exception:                                   # a harness bug is a BROKEN line, never a lost run
            return Outcome(BROKEN, "harness error:\n" + traceback.format_exc()[-1500:])

    def ctl_one(item):
        name, fn = item
        d = os.path.join(work, "_" + _dirname(name)) if work else None
        r = guarded(fn, d)
        if r is None or (isinstance(r, Outcome) and r.verdict == STARVED):
            if d:
                rmtree_inside(d, work)
            return name, r
        if isinstance(r, Outcome):
            return name, "%s: %s" % (r.verdict, r.detail)
        return name, str(r)

    ctl_starved = []
    if ctl:
        res_ctl = test_slots.pmap(ctl_one, ctl, jobs=jobs, rss_mb=rss_mb, label=label + "_ctl")
        bad = [(n, r) for n, r in res_ctl if r is not None and not isinstance(r, Outcome)]
        if bad:
            for n, r in bad:
                p("%s: BROKEN PROBE: the unmutated %s fails: %s" % (label, n, r))
            return 2
        ctl_starved = [(n, r.detail) for n, r in res_ctl if r is not None]
        p("%s: control passes (%s)" % (label, ", ".join(n for n, _ in ctl)))
        for n, why in ctl_starved:                   # a control's timed row unmeasured: the mutants still run, the rc is 75
            p("%s: the unmutated %s left a timed row unmeasured (a starved host): %s" % (label, n, why))

    def mut_one(m):
        d = os.path.join(work, _dirname(m.name)) if work else None
        r = guarded(lambda dd: one(m, dd), d)
        if not isinstance(r, Outcome):
            r = Outcome(BROKEN, "harness error: one() returned %r, not an Outcome" % (r,))
        if r.verdict == CAUGHT and d:
            rmtree_inside(d, work)
        return r

    order = list(range(len(mutants)))
    if cost:
        order.sort(key=lambda i: -cost(mutants[i]))
    res_sorted = test_slots.pmap(lambda i: mut_one(mutants[i]), order, jobs=jobs, rss_mb=rss_mb, label=label)
    res = [None] * len(mutants)
    for i, r in zip(order, res_sorted):
        res[i] = r
    wid = max(len(n) for n in names)
    count = {k: 0 for k in (CAUGHT, SURVIVED, BROKEN, TIMEOUT, STARVED)}
    for m, r in zip(mutants, res):
        count[r.verdict] += 1
        lines = (r.detail or "").rstrip("\n").split("\n")
        p("%s: %-8s %-*s %s" % (label, r.verdict, wid, m.name, lines[0]))
        for extra in lines[1:]:
            p("%s:   | %s" % (label, extra))
    by_why = {}
    for name, why in sorted((retired or {}).items()):         # retired = {name: verdict} (PROCESS 13): never run, said once
        by_why.setdefault(why, []).append(name)
    for why, ns in by_why.items():
        p("%s: RETIRED  %d (no subject left): %s — %s" % (label, len(ns), ", ".join(ns), why))
    rc = 2 if count[BROKEN] or count[TIMEOUT] else 1 if count[SURVIVED] else 75 if count[STARVED] or ctl_starved else 0
    p("%s: %d of %d mutants caught (%d survived, %d broken, %d timeout, %d starved) — rc %d" % (
        label, count[CAUGHT], len(mutants), count[SURVIVED], count[BROKEN], count[TIMEOUT], count[STARVED], rc))
    if work:
        if rc == 0 and clean_work:
            shutil.rmtree(work, ignore_errors=True)
        elif rc:
            p("%s: kept for inspection: %s" % (label, work))
    return rc


def _short(cmd):
    s = cmd if isinstance(cmd, str) else " ".join(str(x) for x in cmd)
    return s if len(s) < 160 else s[:157] + "..."


def applet_main(label, tool, pfx, prog, table):
    """the whole harness of an omng applet laid out as src/<tool>/{<pfx>.h, <pfx>_core.c, <prog>.c, test/<pfx>_test.c,
    test/<pfx>_sbx.py} (flash_health, mgmt_probe, us_grant): table rows (name, file, needle, replacement, side unit|sbx|mips,
    the check that must FAIL). Each mutant = a copy of src/<tool> with its needle replaced; from it the host <pfx>_test, the
    MIPS sandbox program (-D<PFX>_SANDBOX) and the real MIPS program are built; the named check must fail on its side:
      unit  the host test's "FAIL <check>" lines (stderr)      sbx / mips  <pfx>_sbx.py --only <side> (stdout "FAIL <check>")
    A side's "BRKN <check>" (a timed row a starved host left unmeasured, tools/host_starve.py, W858) is STARVED, not a verdict.
    The unmutated copy passes every side the mutants use first. Options: --top --work --host-cc --pure --mips-cc --mips-lib
    --qemu [--omng (accepted, unused)] [--only NAME,…]"""
    import argparse
    import re
    ap = argparse.ArgumentParser()
    for k in ("top", "work", "host-cc", "pure", "mips-cc", "mips-lib", "qemu"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--omng", default="")
    ap.add_argument("--only", default="", help="comma list of mutant names (a targeted run; default: every mutant)")
    a = ap.parse_args()
    if not shutil.which(a.qemu):
        raise Broken("qemu %s not found" % a.qemu)
    tdir = os.path.join(a.top, "src", tool)

    def build(src, out):
        os.makedirs(out, exist_ok=True)
        host, sbx, real = (os.path.join(out, n) for n in ("%s_test" % pfx, "%s.sbx" % prog, prog))

        def cc_for(cc):                  # the mutant copy in place of src/<tool> (a quoted include from test/ finds ITS .h)
            return cc.replace("-Isrc/%s" % tool, "-I" + src)
        core = "%s/%s_core.c src/common/omng_status.c" % (src, pfx)
        for c in ("%s -I%s -o %s %s/test/%s_test.c %s %s" % (cc_for(a.host_cc), src, host, src, pfx, core, a.pure),
                  "%s -I%s -D%s_SANDBOX -o %s %s/%s.c %s %s" % (cc_for(a.mips_cc), src, pfx.upper(), sbx, src, prog, core,
                                                                 a.mips_lib),
                  "%s -I%s -o %s %s/%s.c %s %s" % (cc_for(a.mips_cc), src, real, src, prog, core, a.mips_lib)):
            r = subprocess.run(c, shell=True, cwd=a.top, capture_output=True, text=True)
            if r.returncode:
                raise Broken("does not build: " + r.stderr[-600:])
        return host, sbx, real

    def run_side(side, bins, work):
        """(rc, [failed checks], [starved checks])"""
        host, sbx, real = bins
        if side == "unit":
            r = subprocess.run([host], capture_output=True, text=True, timeout=300)
            return r.returncode, re.findall(r"^FAIL (\S+)", r.stderr, re.M), []
        r = sh([sys.executable, os.path.join(tdir, "test", "%s_sbx.py" % pfx), "--sbx", sbx, "--mips", real, "--qemu", a.qemu,
                "--work", work, "--only", side], timeout=1200, stderr=False)
        return r.rc, re.findall(r"^FAIL (\S+)", r.out, re.M), re.findall(r"^BRKN (\S+)", r.out, re.M)

    muts = select([Mutant(r[0], [(r[1], r[2], r[3])], r) for r in table], a.only)

    def control(d):
        bins = build(copy_dir(tdir, os.path.join(d, "src")), os.path.join(d, "bin"))
        starved_rows = []
        for side in sorted({m.row[4] for m in muts}):
            rc, fails, brkn = run_side(side, bins, os.path.join(d, "t." + side))
            if rc == 75 and not fails:
                starved_rows += brkn
            elif rc != 0 or fails:
                return "side %s: rc %d %s" % (side, rc, fails)
        return starved(str(starved_rows)) if starved_rows else None

    def one(m, d):
        side, want = m.row[4], m.row[5]
        rc, fails, brkn = run_side(side, build(copy_dir(tdir, os.path.join(d, "src"), m), os.path.join(d, "bin")),
                                   os.path.join(d, "t"))
        detail = "rc %d fails %s%s" % (rc, fails[:6], " starved %s" % brkn if brkn else "")
        return caught(detail) if want in fails else starved(detail) if want in brkn else survived(detail)

    return run(label, muts, one, control=control, work=a.work)


# ---------------------------------------------------------------------------------------------------------------- selftest
def selftest():
    import io
    import tempfile
    ok = True
    with tempfile.TemporaryDirectory(prefix="mutlib_st.") as t:
        os.environ["OMNG_TEST_SLOTDIR"] = os.path.join(t, "slots")
        os.environ["OMNG_TEST_SLOTS"] = "2"
        os.environ.pop("OMNG_TEST_NESTED", None)
        src = os.path.join(t, "src")
        os.makedirs(src)
        with open(os.path.join(src, "prog.txt"), "w") as f:
            f.write("check_a\ncheck_b\ncheck_b2\ndup\ndup\n")
        ran = []

        def checks_of(text):
            """the 'test': each line names a check; a check fails when its line is missing"""
            return [c for c in ("check_a", "check_b", "check_b2") if c not in text.split("\n")]

        def one(m, d):
            ran.append(m.name)
            shutil.copytree(src, os.path.join(d, "src"))
            apply_once(os.path.join(d, "src"), m)
            kind = m.row
            if kind == "timeout":
                sh([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.5)
            if kind == "kill":
                r = sh([sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"])
                return verdict(r.rc == 1, "rc %d%s" % (r.rc, r.signal_note()))
            if kind == "starve":
                return starved("timed row unmeasured")
            if kind == "raise":
                raise ValueError("planted harness bug")
            fails = checks_of(open(os.path.join(d, "src", "prog.txt")).read())
            return verdict(kind in fails, "fails %s" % fails)

        def ctl_ok(d):
            return None

        def go(muts, control=ctl_ok, work_name="w", only=""):
            buf = io.StringIO()
            ran.clear()
            w = os.path.join(t, work_name)
            try:
                muts = select(muts, only)
            except Broken as e:
                return -1, str(e), w
            rc = run("st", muts, one, control=control, work=w, out=buf)
            return rc, buf.getvalue(), w

        M = Mutant
        good = [M("drop_a", [("prog.txt", "check_a\n", "")], "check_a"),
                M("drop_b", [("prog.txt", "check_b\n", "")], "check_b"),
                M("two_edits", [("prog.txt", "check_b\n", "x\n"), ("prog.txt", "x\ncheck_b2\n", "y\n")], "check_b2")]
        cases = []
        rc, o, w = go(good)
        cases.append(("all caught: rc 0, a CAUGHT line each, '3 of 3 mutants caught'",
                      rc == 0 and o.count(": CAUGHT ") == 3 and "3 of 3 mutants caught" in o))
        cases.append(("all caught: the work dir is removed (F-DISK)", not os.path.exists(w)))
        cases.append(("the control runs first and its line precedes the mutants'",
                      o.find("control passes") != -1 and o.find("control passes") < o.find(": CAUGHT ")))
        rc, o, w = go(good + [M("planted_survivor", [("prog.txt", "check_a\n", "check_a\n\n")], "check_a")])
        cases.append(("a planted surviving mutant fails the run: rc 1, a SURVIVED line",
                      rc == 1 and "SURVIVED planted_survivor" in o.replace("  ", " ").replace("  ", " ")))
        cases.append(("... its tree is kept, the caught ones' are removed",
                      os.path.isdir(os.path.join(w, "planted_survivor")) and not os.path.exists(os.path.join(w, "drop_a"))))
        rc, o, w = go(good + [M("needle_missing", [("prog.txt", "no such line\n", "")], "check_a")])
        cases.append(("a needle that does not occur: BROKEN PROBE, rc 2", rc == 2 and "BROKEN" in o and "occurs 0 times" in o))
        rc, o, w = go(good + [M("needle_twice", [("prog.txt", "dup\n", "")], "check_a")])
        cases.append(("a needle that occurs twice: BROKEN PROBE, rc 2", rc == 2 and "occurs 2 times" in o))
        rc, o, w = go(good, control=lambda d: "planted control failure")
        cases.append(("a failing control: BROKEN, rc 2, no mutant run",
                      rc == 2 and "BROKEN PROBE: the unmutated control fails" in o and not ran))
        rc, o, w = go(good, control=[("unit", ctl_ok), ("sbx", lambda d: (_ for _ in ()).throw(Broken("sbx does not build")))])
        cases.append(("one of several controls broken (an exception): rc 2, named", rc == 2 and "unmutated sbx fails" in o
                      and not ran))
        rc, o, w = go(good + [M("hangs", [("prog.txt", "check_a\n", "")], "timeout")])
        cases.append(("a check that exceeds its timeout is reported TIMEOUT, rc 2", rc == 2 and ": TIMEOUT " in o))
        rc, o, w = go(good + [M("killed", [("prog.txt", "check_a\n", "")], "kill")])
        cases.append(("a check killed by a signal is reported (signal 9) and does not count as caught",
                      rc == 1 and "killed by signal 9" in o and ": SURVIVED " in o))
        rc, o, w = go(good + [M("starves", [("prog.txt", "check_a\n", "")], "starve")])
        cases.append(("a starved timed check: rc 75 when nothing survived or broke", rc == 75 and ": STARVED " in o))
        rc, o, w = go(good, control=lambda d: starved("ctl.real_rate"))
        cases.append(("a control returning starved(): the mutants still run, rc 75", rc == 75 and o.count(": CAUGHT ") == 3
                      and "unmeasured" in o))
        rc, o, w = go(good + [M("bug", [("prog.txt", "check_a\n", "")], "raise"),
                              M("planted_survivor", [("prog.txt", "check_a\n", "check_a\n\n")], "check_a")])
        cases.append(("a harness exception is a BROKEN line, the other mutants still reported, BROKEN outranks SURVIVED",
                      rc == 2 and "planted harness bug" in o and "SURVIVED" in o and o.count(": CAUGHT ") == 3))
        rc, o, w = go(good, only="drop_b")
        cases.append(("--only runs the named mutants alone", rc == 0 and ran == ["drop_b"]))
        os.environ["MUTLIB_ONLY"], os.environ["MUTLIB_PLANT_SURVIVOR"] = "drop_a", "1"
        try:
            rc, o, w = go(good)
        finally:
            del os.environ["MUTLIB_ONLY"], os.environ["MUTLIB_PLANT_SURVIVOR"]
        cases.append(("MUTLIB_ONLY + MUTLIB_PLANT_SURVIVOR: the named mutant caught, the planted identity mutant SURVIVES, rc 1",
                      rc == 1 and ran and sorted(ran) == ["_planted_survivor", "drop_a"] and "SURVIVED _planted_survivor" in o))
        rc, o, w = go(good, only="no_such")
        cases.append(("--only with an unknown name is BROKEN, not an empty pass", rc == -1 and "unknown mutant" in o))
        rc, o, w = go([M("a", [("prog.txt", "check_a\n", "")], "check_a"), M("a", [("prog.txt", "check_b\n", "")], "check_b")])
        cases.append(("duplicate mutant names: BROKEN", rc == 2 and "not unique" in o))
        try:
            fresh_dir("/tmp")
            cases.append(("fresh_dir refuses a shallow path", False))
        except Broken:
            cases.append(("fresh_dir refuses a shallow path", True))
    for name, good_ in cases:
        print("%s %s" % ("PASS" if good_ else "FAIL", name))
        ok = ok and good_
    print("mutlib selftest: %s (%d clauses)" % ("OK" if ok else "FAILED", len(cases)))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] in (["--help"], ["-h"]):
        print(__doc__)
        sys.exit(0)
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    sys.stderr.write("mutlib.py: a library (import it); the only options are --selftest and --help\n")
    sys.exit(2)
