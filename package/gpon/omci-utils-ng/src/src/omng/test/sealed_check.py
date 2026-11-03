#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sealed_check.py — no source file is linked into omng twice (W867, 2026-10-22).

    sealed_check.py --shared 'FILES' --applet 'NAME=FILES' [--applet …]
    sealed_check.py --selftest

An applet's own sources are compiled into a SEALED relocatable (src/omng/tool.mk: ld -r + objcopy --keep-global-symbol), so a
file named in two applets' lists, or in an applet's list and in OMNG_SHARED, is linked twice: the same bytes twice, which
gc-sections cannot see as one. W867 measured omng's sealed copies at 73,152 B raw / 12,288 B of EROFS (gd_core.c 3 times,
co_goi.c 4 times, co_uboot.c, qh.c, trace_dec.c, otop_common.c … twice), every copy's object byte-identical to the others.
The rule: a module two applets use is in OMNG_SHARED. A file that MUST be compiled differently per applet (it reads a
per-applet -D switch) is the only exception — a row in ALLOWED below, with its reason.

EXIT 0 no file twice · 1 a file twice (each named, with its lists) · 2 usage · selftest: 0 pass / 1 fail
"""
import collections, sys

ALLOWED = {
    # "src/x/y.c": "reads CONFIG_ONU_MTD_WRITE: config_onu's copy writes the MTD, the other's never does",
}


def check(shared, applets):
    where = collections.defaultdict(list)
    for f in shared:
        where[f].append("OMNG_SHARED")
    for a, files in applets.items():
        for f in files:
            where[f].append("OMNG_SRC_" + a)
    bad = {f: w for f, w in where.items() if len(w) > 1 and f not in ALLOWED}
    stale = sorted(f for f in ALLOWED if len(where.get(f, ())) < 2)
    return bad, stale


def main(argv):
    if argv[1:] == ["--selftest"]:
        fails = []
        bad, _ = check(["a.c", "b.c"], {"x": ["x.c"], "y": ["y.c"]})
        if bad:
            fails.append("a clean set reported %r" % bad)
        bad, _ = check(["a.c"], {"x": ["x.c", "s.c"], "y": ["y.c", "s.c"]})
        if "s.c" not in bad:
            fails.append("a file in two applets was not reported")
        bad, _ = check(["a.c"], {"x": ["x.c", "a.c"]})
        if "a.c" not in bad:
            fails.append("a file in an applet and in OMNG_SHARED was not reported")
        for f in fails:
            print("SELFTEST FAIL:", f)
        print("sealed_check selftest: %s (3 clauses)" % ("FAIL" if fails else "PASS"))
        return 1 if fails else 0
    shared, applets, i = None, {}, 1
    while i < len(argv):
        if argv[i] == "--shared" and i + 1 < len(argv):
            shared = argv[i + 1].split()
        elif argv[i] == "--applet" and i + 1 < len(argv) and "=" in argv[i + 1]:
            n, _, fl = argv[i + 1].partition("=")
            applets[n] = fl.split()
        else:
            sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
            return 2
        i += 2
    if shared is None or not applets:
        sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
        return 2
    bad, stale = check(shared, applets)
    for f in sorted(bad):
        print("sealed_check: %s is linked %d times (%s): put it in OMNG_SHARED once, or give it an ALLOWED row with the "
              "-D switch that makes the copies differ" % (f, len(bad[f]), ", ".join(bad[f])))
    for f in stale:
        print("sealed_check: ALLOWED row %s is stale (the file is not linked twice): delete the row" % f)
    if bad or stale:
        return 1
    print("sealed_check: PASS — %d applets, %d shared modules, no file linked twice" % (len(applets), len(shared)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
