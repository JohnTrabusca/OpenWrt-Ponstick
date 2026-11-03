#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
r"""omcid_fix_ledger.py — every OMCID-FIX(<name>) marker in our omcid has exactly one ledger row, and vice versa (#375).

Our omcid's reference behaviour is stock2's shipped omcid. Where a handler group knowingly differs — a stock2 defect not
copied, or a deliberate design difference — it marks the site `OMCID-FIX(<name>)`. Each such difference becomes a
DEVIATIONS.md §G row when our omcid ships; until then port_scoping/omcid_build/OMCID_FIXES.md holds them. A rule
("remember to add the row") was the old mechanism; this check replaces it (CLAUDE.md PROCESS 9).

usage: omcid_fix_ledger.py [--src DIR] [--ledger FILE] [--selftest]
  --src     the omcid sources (default: omci-utils-ng/src/omcid, *.c *.h and pol/*.c *.h — the policy stage, TASKS #632 N2.5;
            test/ excluded)
  --ledger  the ledger (default: port_scoping/omcid_build/OMCID_FIXES.md; rows `| \`name\` | ...`)
exit 0 consistent · 1 a marker without a row, a row without a marker, or a marker split across lines · 2 broken probe
(no source file, no marker at all, or no ledger row at all — a check that read nothing must not pass) · 3 usage.

Limitations: a marker is the literal `OMCID-FIX(<name>)` on ONE line (lower-case name: letters, digits, space, `.`, `-`);
the placeholder `OMCID-FIX(...)` (documentation of the convention) is ignored. It checks presence, not that the row's
text is right — the site's comment is the evidence, the row a summary.
"""
import argparse, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, '..', '..'))
DEF_SRC = os.path.join(TOP, 'omci-utils-ng', 'src', 'omcid')
DEF_LEDGER = os.path.join(TOP, 'port_scoping', 'omcid_build', 'OMCID_FIXES.md')

MARK = re.compile(r'OMCID-FIX\(([^)\n]*)\)')
NAME_OK = re.compile(r'^[a-z0-9][a-z0-9 .\-]*$')
SPLIT = re.compile(r'OMCID-FIX\([^)\n]*$', re.M)
ROW = re.compile(r'^\|\s*`([^`]+)`\s*\|', re.M)


def scan_src(src):
    """{name: [file, ...]}, [problems], number of files read — src's own *.c / *.h and its pol/ subdirectory's (the policy
    stage, TASKS #632 N2: part of our omcid; its test/ excluded)"""
    marks, probs, nfiles = {}, [], 0
    files = [fn for fn in sorted(os.listdir(src)) if fn.endswith(('.c', '.h'))]
    if os.path.isdir(os.path.join(src, 'pol')):
        files += [os.path.join('pol', fn) for fn in sorted(os.listdir(os.path.join(src, 'pol'))) if fn.endswith(('.c', '.h'))]
    for fn in files:
        p = os.path.join(src, fn)
        text = open(p, encoding='utf-8', errors='replace').read()
        nfiles += 1
        for m in SPLIT.finditer(text):
            line = text.count('\n', 0, m.start()) + 1
            probs.append('%s:%d: OMCID-FIX marker split across lines — keep `OMCID-FIX(<name>)` on one line' % (fn, line))
        for m in MARK.finditer(text):
            name = m.group(1).strip()
            if name == '...':
                continue
            if not NAME_OK.match(name):
                line = text.count('\n', 0, m.start()) + 1
                probs.append('%s:%d: bad marker name %r (lower-case letters, digits, space, . and - only)' % (fn, line, name))
                continue
            marks.setdefault(name, [])
            if fn not in marks[name]:
                marks[name].append(fn)
    return marks, probs, nfiles


def scan_ledger(path):
    rows = {}
    for m in ROW.finditer(open(path, encoding='utf-8').read()):
        name = m.group(1).strip()
        if name == 'name':
            continue
        rows[name] = rows.get(name, 0) + 1
    return rows


def check(src, ledger, quiet=False):
    say = (lambda *a: None) if quiet else print
    if not os.path.isdir(src):
        say('omcid_fix_ledger: BROKEN PROBE — no source dir %s' % src)
        return 2
    if not os.path.isfile(ledger):
        say('omcid_fix_ledger: BROKEN PROBE — no ledger %s' % ledger)
        return 2
    marks, probs, nfiles = scan_src(src)
    rows = scan_ledger(ledger)
    if not nfiles or not marks or not rows:
        say('omcid_fix_ledger: BROKEN PROBE — read %d source file(s), %d marker(s), %d ledger row(s); a check that '
            'found nothing on one side cannot vouch for anything' % (nfiles, len(marks), len(rows)))
        return 2
    for name in sorted(set(marks) - set(rows)):
        probs.append('OMCID-FIX(%s) in %s has NO ledger row in %s' % (name, ', '.join(marks[name]), os.path.relpath(ledger, TOP)))
    for name in sorted(set(rows) - set(marks)):
        probs.append('ledger row `%s` has NO OMCID-FIX(%s) marker left in %s (stale: the fix moved or was renamed?)'
                     % (name, name, os.path.relpath(src, TOP)))
    for name, n in sorted(rows.items()):
        if n > 1:
            probs.append('ledger row `%s` appears %d times' % (name, n))
    for p in probs:
        say('omcid_fix_ledger: ' + p)
    if probs:
        say('omcid_fix_ledger: FAIL — %d problem(s)' % len(probs))
        return 1
    say('omcid_fix_ledger: OK — %d OMCID-FIX markers in %d files, each with one ledger row' % (len(marks), nfiles))
    return 0


def selftest():
    """three mutants on a copy (a missing row, a stale row, a split marker) must each fail; the copy itself must pass"""
    import shutil
    fails = 0
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'omcid')
        os.mkdir(src)
        open(os.path.join(src, 'a.c'), 'w').write('/* OMCID-FIX(alpha one): x */\n/* OMCID-FIX(...) convention */\n')
        open(os.path.join(src, 'b.h'), 'w').write('/* see OMCID-FIX(beta-2) */\n')
        led = os.path.join(d, 'L.md')
        good = '| name | site |\n|---|---|\n| `alpha one` | a.c |\n| `beta-2` | b.h |\n'
        open(led, 'w').write(good)
        cases = [('clean', None, 0)]
        def run(tag, mutate, want):
            nonlocal fails
            open(led, 'w').write(good)
            open(os.path.join(src, 'a.c'), 'w').write('/* OMCID-FIX(alpha one): x */\n/* OMCID-FIX(...) convention */\n')
            if mutate:
                mutate()
            rc = check(src, led, quiet=True)
            ok = rc == want
            print('selftest %-22s rc %d (want %d) %s' % (tag, rc, want, 'ok' if ok else 'FAIL'))
            fails += not ok
        run('clean', None, 0)
        run('row missing', lambda: open(led, 'w').write(good.replace('| `beta-2` | b.h |\n', '')), 1)
        run('stale row', lambda: open(led, 'a').write('| `gamma` | x.c |\n'), 1)
        run('split marker', lambda: open(os.path.join(src, 'a.c'), 'a').write('/* OMCID-FIX(delta\n * epsilon) */\n'), 1)
        run('duplicate row', lambda: open(led, 'a').write('| `alpha one` | a.c |\n'), 1)
        run('no ledger rows', lambda: open(led, 'w').write('| name | site |\n'), 2)
    print('selftest: %s' % ('PASS' if not fails else '%d FAILED' % fails))
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--src', default=DEF_SRC)
    ap.add_argument('--ledger', default=DEF_LEDGER)
    ap.add_argument('--selftest', action='store_true')
    try:
        a = ap.parse_args()
    except SystemExit as e:
        return 3 if e.code else 0
    if a.selftest:
        return selftest()
    return check(a.src, a.ledger)


if __name__ == '__main__':
    sys.exit(main())
