# SPDX-License-Identifier: GPL-2.0-only
"""sbx_mut.py — what the sfp_i2c mutation harnesses share on top of tools/mutlib.py (W928): a mutant built from the exact compile
line `make -n` prints for its target (build/mips/sfp_i2c.sbx, build/host/sfp_img_test) with the mutated sources swapped in, and
the checks run in the mutant's OWN directory (sbx_diff / thr_restore_test need a work dir ending in
/build/scratch/sfp_i2c_sandbox — each mutant gets <d>/build/scratch/sfp_i2c_sandbox, so mutants run in parallel instead of
queueing on one shared sandbox's lock).

    import sbx_mut as sm      (from src/sfp_i2c/test/; it puts tools/ on sys.path and re-exports mutlib as sm.mutlib)
    sm.build(mk, sm.SBX, m, d)  -> the mutant's binary in d (m.edits' files are tree-relative: src/sfp_i2c/…)
    sm.sbx_diff(mk, binary, sandbox, only, d)  -> mutlib.Run      sm.rows(out) -> {row: IDENTICAL|DOCUMENTED|UNEXPECTED|BROKEN PROBE}
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools"))
import mutlib  # noqa: E402

SBX, IMG = "build/mips/sfp_i2c.sbx", "build/host/sfp_img_test"
SFP = "src/sfp_i2c/"
_bases = {}


def base(mk, target, src_rel):
    """the target's compile line (cached per target: every source of it is on the one line)"""
    if target not in _bases:
        _bases[target] = mutlib.compile_cmd(mk, target, src_rel)
    return _bases[target]


def build(mk, target, m, d, out=None):
    """target rebuilt into d with m's edits applied (needles exactly once); m=None = the unmutated sources"""
    swaps = {}
    if m is not None:
        for f, t in mutlib.mutate_texts(m, lambda f: open(os.path.join(mk, f)).read()).items():
            p = os.path.join(d, os.path.basename(f))
            with open(p, "w") as fh:
                fh.write(t)
            swaps[f] = p
    b = base(mk, target, m.edits[0][0] if m is not None else SFP + ("sfp_i2c.c" if target == SBX else "sfp_img.c"))
    return mutlib.rebuild(mk, b, target, swaps, out or os.path.join(d, os.path.basename(target)))


def sbx_work(d):
    w = os.path.join(d, "build", "scratch", "sfp_i2c_sandbox")
    os.makedirs(os.path.dirname(w), exist_ok=True)
    return w


def sbx_diff(mk, binary, sandbox, only, d):
    return mutlib.sh([sys.executable, os.path.join(HERE, "sbx_diff.py"), "--ours", binary, "--work", sbx_work(d),
                      "--sandbox", sandbox, "--only", only], cwd=mk)


def thr_restore(mk, binary, sandbox, only, d):
    return mutlib.sh([sys.executable, os.path.join(HERE, "thr_restore_test.py"), "--bin", binary, "--work", sbx_work(d),
                      "--sandbox", sandbox, "--only", only], cwd=mk)


def rows(out):
    import re
    r = {}
    for ln in out.splitlines():
        m = re.match(r"^(\S+)\s+(IDENTICAL|DOCUMENTED|UNEXPECTED|BROKEN PROBE)\s", ln)
        if m:
            r[m.group(1)] = m.group(2)
    return r


def unexpected_rows_main(label, table, only, control_ok):
    """the whole harness for a table of (name, file under src/sfp_i2c, old, new, sbx_diff rows that must go UNEXPECTED):
    --make-dir --mut-dir --sandbox; the control's rows (sbx_diff --only `only` on build/mips/sfp_i2c.sbx) must satisfy
    control_ok(rows) — a BROKEN PROBE row anywhere is BROKEN, never a catch"""
    import argparse
    ap = argparse.ArgumentParser()
    for k in ("make-dir", "mut-dir", "sandbox"):
        ap.add_argument("--" + k, required=True)
    a = ap.parse_args()
    mk = os.path.realpath(a.make_dir)

    def check(binary, d):
        r = rows(sbx_diff(mk, binary, a.sandbox, only, d).out)
        if any(v == "BROKEN PROBE" for v in r.values()):
            raise mutlib.Broken("sbx_diff reports BROKEN PROBE rows: %s" % r)
        return r

    def control(d):
        r0 = check(os.path.join(mk, SBX), d)
        if not control_ok(r0):
            return "the rows (%s)" % r0

    def one(m, d):
        must = m.row[4]
        r = check(build(mk, SBX, m, d), d)
        bad = sorted(n for n, v in r.items() if v == "UNEXPECTED")
        return mutlib.verdict(all(r.get(n) == "UNEXPECTED" for n in must), "— UNEXPECTED %s, required %s" % (bad, must))

    muts = [mutlib.Mutant(r[0], [(SFP + r[1], r[2], r[3])], r) for r in table]
    return mutlib.run(label, muts, one, control=control, work=a.mut_dir)


def img_sbx_main(label, img_src, img_table, sbx_table, daemon_fmt=False):
    """the two-path harness (rd / wp / thr_json): img_table rows (name, old, new) mutate img_src and the HOST img_test must
    exit non-zero with a FAIL line; sbx_table rows (name, src, old, new, sbx_diff --only RE[, thr_restore_test --only RE|None])
    rebuild the sandbox binary and sbx_diff must exit 1 (UNEXPECTED; 2 = BROKEN, never a catch) — and thr_restore_test too
    when the row names one (daemon_fmt: thr_json's rows and line). Both unmutated builds pass every named check first."""
    import argparse
    import re
    ap = argparse.ArgumentParser()
    for k in ("make-dir", "mut-dir", "sandbox"):
        ap.add_argument("--" + k, required=True)
    a = ap.parse_args()
    mk = os.path.realpath(a.make_dir)

    def img(binary):
        r = mutlib.sh([binary], cwd=mk)
        return r, re.findall(r"^FAIL .*$", r.out, re.M)

    sbx_only = "|".join(sorted({x for r in sbx_table for x in (r[4].split("|") if daemon_fmt else [r[4]])}))
    tr_only = sorted({r[5] for r in sbx_table if len(r) > 5 and r[5]})

    def ctl_img(d):
        r, fails = img(build(mk, IMG, None, d))
        if r.rc:
            return "img_test rc %d%s %s" % (r.rc, r.signal_note(), fails[:3])

    def ctl_sbx(d):
        b = build(mk, SBX, None, d)
        r = sbx_diff(mk, b, a.sandbox, sbx_only, d)
        if r.rc:
            return "sbx_diff (%s) rc %d\n%s" % (sbx_only, r.rc, r.out[-1200:])
        for t in tr_only:
            r = thr_restore(mk, b, a.sandbox, t, d)
            if r.rc:
                return "thr_restore_test (%s) rc %d\n%s" % (t, r.rc, r.out[-600:])

    def one(m, d):
        kind, row = m.row
        if kind == "img":
            r, fails = img(build(mk, IMG, m, d))
            return mutlib.verdict(r.rc != 0 and bool(fails), "— img_test rc %d, %d failing checks%s" % (
                r.rc, len(fails), (": " + fails[0][:110]) if fails else ""))
        b = build(mk, SBX, m, d)
        rs = sbx_diff(mk, b, a.sandbox, row[4], d).rc
        caught = rs == 1                    # 1 = a scenario UNEXPECTED (its property failed); 2 = BROKEN, not a catch
        if not daemon_fmt:
            return mutlib.verdict(caught, "— sbx_diff rc %d (required: %s)" % (rs, row[4]))
        got = ["sbx_diff rc %d" % rs]
        if row[5]:
            rt = thr_restore(mk, b, a.sandbox, row[5], d).rc
            got.append("thr_restore_test rc %d" % rt)
            caught = caught and rt == 1
        return mutlib.verdict(caught, "— %s (required: sbx_diff %s%s)" % (
            ", ".join(got), row[4], ", thr_restore_test " + row[5] if row[5] else ""))

    muts = [mutlib.Mutant(r[0], [(img_src, r[1], r[2])], ("img", r)) for r in img_table]
    muts += [mutlib.Mutant(r[0], [(r[1], r[2], r[3])], ("sbx", r)) for r in sbx_table]
    return mutlib.run(label, muts, one, control=[("img_test", ctl_img), ("sbx", ctl_sbx)], work=a.mut_dir)
