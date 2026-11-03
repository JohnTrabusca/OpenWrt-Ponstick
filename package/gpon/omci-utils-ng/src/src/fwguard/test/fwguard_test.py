#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""fwguard_test.py — the OLT firmware guard's wrappers (src/fwguard/files, TASKS #485) in a sandbox.

Runs every scenario under the host /bin/sh and, with --target-busybox, the TARGET's static busybox (the
image's own /bin/sh, under qemu-mips-static via binfmt) when --target-busybox is given. The real commands (mtd,
fw_setenv, fw_printenv) are fakes that record their argv; `uci` and `logger` are fakes too (PATH). Asserts, per scenario:
the real command ran or did not, with the exact argv; the exit code; the shadow file; the log lines — and that no VALUE
of a protected variable ever reaches a log (goi_config is the unit's calibration).

MUTATION PROOF (--mutate, part of `make test-fwguard`): each named mutant of the wrappers, applied to a copy, must make
at least one scenario FAIL; a mutant that survives fails the run (a scenario list nothing can fail measures nothing).

LIMITS: proves the wrappers' decisions, not that omcid reaches them — that rests on omcid's PATH (omcid.sh) and on
omcid calling these commands by bare name (DATA: its strings; ISP_COMPAT_REPORT §5); a bench run with an injected
software download confirms it end to end.
"""
import argparse, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(HERE, '..', 'files')
BLOB = 'begin-base64 644 goi_config@SECRETCALIBRATIONBYTES@====@'

FAKE_REAL = '#!/bin/sh\necho "$(basename "$0") $*" >> "$SBX/real.log"\n'
FAKE_PRINTENV = '#!/bin/sh\necho "$(basename "$0") $*" >> "$SBX/real.log"\nfor a; do [ "$a" = -n ] || echo "$a=REAL"; done\n'
FAKE_UCI = '#!/bin/sh\n[ -n "$FAKE_GUARD" ] || exit 1\necho "$FAKE_GUARD"\n'
FAKE_LOGGER = '#!/bin/sh\necho "$*" >> "$SBX/syslog"\n'


def mksbx(root, files_dir):
    g = os.path.join(root, 'guard'); os.makedirs(g)
    for f in ('common.sh', 'mtd', 'fw_setenv', 'fw_printenv'):
        shutil.copy(os.path.join(files_dir, f), g)
    for d, name, body in (('sbin', 'mtd', FAKE_REAL), ('usr/sbin', 'fw_setenv', FAKE_REAL),
                          ('usr/sbin', 'fw_printenv', FAKE_PRINTENV), ('bin', 'uci', FAKE_UCI), ('bin', 'logger', FAKE_LOGGER)):
        os.makedirs(os.path.join(root, d), exist_ok=True)
        p = os.path.join(root, d, name)
        open(p, 'w').write(body); os.chmod(p, 0o755)
    os.makedirs(os.path.join(root, 'run'))


def run(shell, root, cmd, args, guard=None):
    env = dict(os.environ)
    env.setdefault('QEMU_CPU', '34Kf')     # the image's userland is -mdsp; qemu's default CPU has no DSP ASE (SIGILL)
    env.update(SBX=root, OMCI_NG_RUN=os.path.join(root, 'run'), OMCI_NG_GUARD_SBIN=os.path.join(root, 'sbin'),
               OMCI_NG_GUARD_USBIN=os.path.join(root, 'usr/sbin'),
               PATH=os.path.join(root, 'bin') + ':/usr/bin:/bin')
    env.pop('FAKE_GUARD', None)
    if guard is not None: env['FAKE_GUARD'] = guard
    r = subprocess.run(shell + [os.path.join(root, 'guard', cmd)] + args, env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


def rd(root, name):
    p = os.path.join(root, name)
    return open(p).read() if os.path.exists(p) else ''


def scenarios():
    # (name, [(cmd, args, guard)], checks(root, results) -> error or None)
    def S(name, calls, check): return (name, calls, check)
    out = []
    out.append(S('mtd blocked by default', [('mtd', ['write', '/tmp/image1.img', '/dev/mtd5'], None)],
                 lambda r, res: None if res[0][0] == 0 and rd(r, 'real.log') == '' and 'mtd write /tmp/image1.img' in rd(r, 'run/fw_guard.log')
                 and 'blocked mtd write' in rd(r, 'syslog') else 'mtd not blocked or not logged'))
    out.append(S('mtd blocked with guard=1', [('mtd', ['write', 'x', 'y'], '1')],
                 lambda r, res: None if rd(r, 'real.log') == '' else 'guard=1 did not block'))
    out.append(S('mtd passes with guard=0', [('mtd', ['write', '/tmp/image0.img', '/dev/mtd2'], '0')],
                 lambda r, res: None if rd(r, 'real.log') == 'mtd write /tmp/image0.img /dev/mtd2\n' and rd(r, 'run/fw_guard.log') == ''
                 else 'guard=0 did not pass mtd through exactly'))
    out.append(S('commit shadowed and read back', [('fw_setenv', ['committed_image', '1'], None),
                                                   ('fw_printenv', ['committed_image'], None),
                                                   ('fw_printenv', ['-n', 'committed_image'], None)],
                 lambda r, res: None if rd(r, 'real.log') == '' and 'committed_image=1\n' in rd(r, 'run/fw_guard.shadow')
                 and res[1][1] == 'committed_image=1\n' and res[2][1] == '1\n' and res[0][0] == 0
                 else 'commit not shadowed / read-back wrong: %r' % [x[1] for x in res]))
    for n in ('image0_is_valid', 'image1_is_valid', 'image0_version', 'image1_version'):
        out.append(S('protected ' + n, [('fw_setenv', [n, 'V1'], None)],
                     lambda r, res, n=n: None if rd(r, 'real.log') == '' and n + '=V1\n' in rd(r, 'run/fw_guard.shadow') else n + ' not blocked'))
    out.append(S('value with spaces kept whole', [('fw_setenv', ['image1_version', 'V1', 'X'], None),
                                                  ('fw_printenv', ['-n', 'image1_version'], None)],
                 lambda r, res: None if res[1][1] == 'V1 X\n' else 'spaces lost: %r' % res[1][1]))
    out.append(S('later write wins in shadow', [('fw_setenv', ['committed_image', '0'], None), ('fw_setenv', ['committed_image', '1'], None),
                                                ('fw_printenv', ['committed_image'], None)],
                 lambda r, res: None if res[2][1] == 'committed_image=1\n' and rd(r, 'run/fw_guard.shadow').count('committed_image=') == 1
                 else 'shadow not replaced'))
    out.append(S('goi_config blocked, value never stored or logged', [('fw_setenv', ['goi_config', BLOB], None)],
                 lambda r, res: None if rd(r, 'real.log') == '' and 'SECRET' not in rd(r, 'run/fw_guard.shadow') + rd(r, 'run/fw_guard.log') + rd(r, 'syslog')
                 and 'fw_setenv goi_config' in rd(r, 'run/fw_guard.log') else 'goi_config leaked or not blocked'))
    out.append(S('unprotected name passes', [('fw_setenv', ['olt_type', '2'], None)],
                 lambda r, res: None if rd(r, 'real.log') == 'fw_setenv olt_type 2\n' and rd(r, 'run/fw_guard.log') == '' else 'olt_type not passed'))
    out.append(S('options pass', [('fw_setenv', ['-s', '/tmp/script'], None)],
                 lambda r, res: None if rd(r, 'real.log') == 'fw_setenv -s /tmp/script\n' else '-s not passed'))
    out.append(S('printenv without shadow is real', [('fw_printenv', ['committed_image'], None)],
                 lambda r, res: None if rd(r, 'real.log') == 'fw_printenv committed_image\n' and res[0][1] == 'committed_image=REAL\n' else 'no-shadow read not real'))
    out.append(S('printenv of an unshadowed name is real', [('fw_setenv', ['committed_image', '1'], None), ('fw_printenv', ['-n', 'nSerial'], None)],
                 lambda r, res: None if rd(r, 'real.log') == 'fw_printenv -n nSerial\n' else 'unshadowed name not real: ' + rd(r, 'real.log')))
    out.append(S('guard=0 ignores a stale shadow', [('fw_setenv', ['committed_image', '1'], None), ('fw_printenv', ['committed_image'], '0'),
                                                   ('fw_setenv', ['committed_image', '1'], '0')],
                 lambda r, res: None if rd(r, 'real.log') == 'fw_printenv committed_image\nfw_setenv committed_image 1\n' else 'guard=0 used the shadow'))
    out.append(S('log keeps the last 20', [('mtd', ['write', str(i), 'd'], None) for i in range(25)],
                 lambda r, res: None if rd(r, 'run/fw_guard.log').count('\n') == 20 and 'mtd write 24 d' in rd(r, 'run/fw_guard.log')
                 and 'mtd write 4 d' not in rd(r, 'run/fw_guard.log') else 'log not capped at 20'))
    return out


def run_all(shells, files_dir, quiet=False):
    fails = 0
    for label, shell in shells:
        for name, calls, check in scenarios():
            root = tempfile.mkdtemp(prefix='fwg-')
            try:
                mksbx(root, files_dir)
                res = [run(shell, root, c, a, g) for c, a, g in calls]
                err = check(root, res)
            finally:
                shutil.rmtree(root, ignore_errors=True)
            if err: fails += 1
            if not quiet:
                print('%s  %-10s %s%s' % ('FAIL' if err else 'ok  ', label, name, (' — ' + err) if err else ''))
    return fails


MUTANTS = [
    ('protected list loses committed_image', 'common.sh', 'committed_image|image0_is_valid', 'image0_is_valid'),
    ('guard_on always false', 'common.sh', '[ "$(uci -q get gpon.onu.olt_fw_guard)" != "0" ]', 'false'),
    ('mtd exits without the guard check', 'mtd', 'if guard_on; then', 'if false; then'),
    ('goi_config value stored', 'fw_setenv', 'if [ "$name" != goi_config ]; then', 'if true; then'),
    ('printenv ignores the shadow', 'fw_printenv', 'if [ -n "$line" ]; then', 'if false; then'),
    ('log not capped', 'common.sh', 'tail -n 19', 'cat'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target-busybox', help="the image's static busybox (run through qemu-mips-static binfmt)")
    ap.add_argument('--mutate', action='store_true')
    a = ap.parse_args()
    shells = [('host-sh', ['/bin/sh'])]
    # (not the host's busybox: its sh runs its OWN applets — logger — before PATH, so the fakes are bypassed)
    if a.target_busybox:
        if not os.path.exists(a.target_busybox):
            print('BROKEN PROBE: --target-busybox %s does not exist' % a.target_busybox); return 2
        shells.append(('target-bb', [a.target_busybox, 'sh']))
    n = len(scenarios())
    fails = run_all(shells, FILES)
    print('[fwguard] %d scenarios x %d shells, %d failed' % (n, len(shells), fails))
    if fails: return 1
    if a.mutate:
        survived = 0
        for label, f, old, new in MUTANTS:
            d = tempfile.mkdtemp(prefix='fwg-mut-')
            try:
                for x in os.listdir(FILES): shutil.copy(os.path.join(FILES, x), d)
                src = open(os.path.join(d, f)).read()
                if old not in src:
                    print('BROKEN MUTANT: %r not found in %s' % (old, f)); return 2
                open(os.path.join(d, f), 'w').write(src.replace(old, new, 1))
                caught = run_all(shells[:1], d, quiet=True)
            finally:
                shutil.rmtree(d, ignore_errors=True)
            print('%s mutant: %s (%d scenario(s) failed)' % ('caught  ' if caught else 'SURVIVED', label, caught))
            survived += not caught
        if survived: return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
