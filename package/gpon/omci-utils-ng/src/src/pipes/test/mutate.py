#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""mutate.py — proves pipes_test.py can FAIL. Each mutant breaks ONE fix in a COPY of src/pipes, is built into the
scratch dir, and only the scenarios guarding that fix are run: every one of them must report FAIL ("caught"). The runner is
tools/mutlib.py: the unmutated copy must pass every scenario the mutants name first; mutants run in parallel.
W914: the FIFO engine is ocal_pipe's transport and, under the name omci_pipe, the TEST build test/fifo_omci_pipe.c (the shipped
omci_pipe calls omcid's ubus method `cli`; its mutants are omci_pipe_fe.py --mutants).

    make -C omci-utils-ng test-pipes-mutate        (not part of `make test`: ~1-2 min)

The Makefile passes the cross compiler and flags through the environment (CC, STRIP, STATICFL, LDSTATIC).
SAFETY: everything lives under <omci-utils-ng>/build/scratch/pipes_mut; the path is checked before any delete.
rc 0 = all caught; 1 = a mutant survived; 2 = broken probe (anchor not found exactly once / build failed / the control fails).
"""
import os, shlex, shutil, sys

TOP = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
SCR = os.path.join(TOP, 'build', 'scratch', 'pipes_mut')
sys.path.insert(0, os.path.join(TOP, 'tools'))
import mutlib  # noqa: E402

# TASKS #632 step 3 (W830, 2026-10-20): the W760 MIB-quiet gate left pipe_client.c / pipe_cli.c; its 14 mutants had no subject
# left (every anchor deleted with the code they broke) — RETIRED with that verdict (PROCESS 13), never run
RETIRED = {m: 'TASKS #632 step 3 (W830): the MIB-quiet gate it broke was removed (OUR omcid serves the pipe in one thread: '
              'api_xdiff A3 race, gate off)' for m in ['gate-off', 'gate-no-relock-check', 'gate-batch-check-once', 'gate-batch-no-stop', 'gate-no-reset-record', 'gate-record-after-only', 'gate-reset-not-seen', 'gate-rmr-gated', 'gate-case-sensitive', 'gate-no-zero-lag', 'gate-trusts-stale-page', 'gate-window-14s', 'gate-ocal', 'gate-future-kept']}
# W914 (TASKS #658 D3): omci_pipe's --batch mode went (its consumer left the unit with #658 W910; over omcid's `cli` method a
# batch saves no process) — its mutants with it, never run
RETIRED.update({m: 'W914: omci_pipe --batch was removed (pipes_test B01-B08 / N03 RETIRED with it)'
                for m in ['batch-stderr', 'batch-index', 'batch-last-line', 'batch-limit+1', 'batch-no-usage', 'batch-ocal']})
MUT = [  # id, file, old, new, scenarios that must now FAIL, *extra (old, new) pairs in the same file
    ('newline', 'pipe_cli.c', "if (strchr(argv[k], '\\n')) {", 'if (0) {', ['S14']),
    ('no-drain', 'pipe_client.c', '\t\t\t\tif (drain_orphan(ack)) {', '\t\t\t\tif (((void)ack, 0)) {', ['S07', 'S21']),
    ('no-post-drain-wait', 'pipe_client.c', '\t\t\t\t\tif (g > cdl) cdl = g;', '\t\t\t\t\t(void)g;', ['S25', 'S26']),
    ('post-drain-100ms', 'pipe_client.c', '#define PC_POST_DRAIN_MS 1000u', '#define PC_POST_DRAIN_MS 100u', ['S26']),
    ('idle-100ms', 'pipe_client.c', 'int ev = poll_until(pf, np, want_in && !got ? fdl : tdl);',
     'int ev = poll_until(pf, np, want_in && !got ? fdl : mono_ms() + 100);', ['S05', 'O02']),
    # R6 has TWO defences since TASKS #632 N2.3 (W821): the lock, and the unread-request check (a caller that finds bytes
    # queued in cmd waits). S13's second caller comes 50 ms after the first has written, so the check alone also keeps the
    # two requests apart (measured: the lock-only mutant PASSES S13); the lock is still what closes the window in which both
    # callers connect before either writes, which no timed scenario hits reliably. So this mutant removes both.
    ('no-lock', 'pipe_client.c', '\tif (lk >= 0) {\n\t\tint r = io_flock_timeout', '\tif (lk >= 0 && 0) {\n\t\tint r = io_flock_timeout', ['S13'],
     ('\t\t\tif (ioctl(w, PC_FIONREAD, &queued) != 0 || queued <= 0) break;', '\t\t\tif (((void)queued, 1)) break;')),
    # both layers (lstat before the open, fstat after it): removing only one is caught by the other, measured
    ('no-fifo-check', 'pipe_client.c', '\tif (!S_ISFIFO(st.st_mode)) return -PC_ENOTFIFO;\n\tint fd',
     '\tint fd', ['S11', 'S12'],
     ('\tif (r || !S_ISFIFO(st.st_mode)) {', '\tif (r) {')),
    ('creates-file', 'pipe_client.c', '\tint r = lstat(path, &st);\n\tif (r < 0) r = -errno;\n\tif (r) return r;',
     '\tint r = lstat(path, &st);\n\tif (r < 0) r = -errno;\n\tif (r == -ENOENT && acc == O_WRONLY) { int f = open(path, O_WRONLY | O_CREAT | O_CLOEXEC, 0644); if (f >= 0) close(f); }\n\tif (r) return r;',
     ['S10', 'S20']),
    ('sigpipe-dfl', 'pipe_client.c', '\tsignal(SIGPIPE, SIG_IGN);\n\tfor', '\tfor', ['S19']),
    # W495 (W489 F-06/F-07/F-08/F-10)
    ('lock-to-exit', 'pipe_client.c', '\t\t\tif (*lk >= 0) {             /* the server session is over',
     '\t\t\tif (*lk >= 0 && 0) {        /* the server session is over', ['S22']),
    ('blocking-stdout', 'pipe_client.c', '\tdo r = write(fd, p, MIN(n, PC_OUT_CHUNK)); while (r < 0 && errno == EINTR);',
     '\tr = io_write_all(fd, p, n);', ['S24']),
    ('grace-100ms', 'pipe_client.c', '#define PC_ENXIO_GRACE_MS 1000u', '#define PC_ENXIO_GRACE_MS 100u', ['S23']),
    # TASKS #632 N2.3 (W821): an unread request in cmd is waited out, never merged into
    ('merge-unread', 'pipe_client.c', '\t\t\tif (ioctl(w, PC_FIONREAD, &queued) != 0 || queued <= 0) break;',
     '\t\t\tif (((void)queued, 1)) break;', ['S27']),
    ('no-drain-child', 'pipe_client.c', '\t\tif (c->drain_ms) drain_in_child(c, a, got > 0);', '\t\t(void)got;', ['O05']),
    # W855: the client's own options — --help never sent as a request, an unknown option refused
    ('help-sent', 'pipe_cli.c', "\tif (i < argc && argv[i][0] == '-' && argv[i][1]) {", '\tif (0) {', ['S28', 'S30']),
]


def main():
    env = os.environ
    cc, strip = env.get('CC'), env.get('STRIP')
    fl, ld = shlex.split(env.get('STATICFL', '')), shlex.split(env.get('LDSTATIC', ''))
    if not (cc and strip and fl and ld):
        print('mutate.py: BROKEN PROBE: CC/STRIP/STATICFL/LDSTATIC not in the environment (run via make)'); return 2
    if not SCR.endswith('/omci-utils-ng/build/scratch/pipes_mut'):
        print('mutate.py: refusing scratch', SCR); return 2

    def build(d, m):
        os.makedirs(os.path.join(d, 'src')); os.makedirs(os.path.join(d, 'bin'))
        for n in os.listdir(os.path.join(TOP, 'src/pipes')):
            if n.endswith(('.c', '.h')): shutil.copy(os.path.join(TOP, 'src/pipes', n), os.path.join(d, 'src', n))
        shutil.copy(os.path.join(TOP, 'src/pipes/test/fifo_omci_pipe.c'), os.path.join(d, 'src', 'fifo_omci_pipe.c'))
        if m:
            mutlib.apply_once(os.path.join(d, 'src'), m)
        for t in ('omci_pipe', 'ocal_pipe'):
            srcs = ['fifo_omci_pipe.c' if t == 'omci_pipe' else f'{t}.c', 'pipe_client.c', 'pipe_cli.c']
            out = os.path.join(d, 'bin', t)
            r = mutlib.sh([cc] + fl + ['-Wno-error', '-I' + os.path.join(TOP, 'lib')] + ld + ['-o', out + '.full']
                          + [os.path.join(d, 'src', x) for x in srcs] + [os.path.join(TOP, 'build/mips/libng.a')], cwd=TOP)
            if r.rc or mutlib.sh([strip, '-o', out, out + '.full']).rc:
                raise mutlib.Broken('build\n' + r.out[-800:])

    def scenarios(d, scen):
        r = mutlib.sh([sys.executable, os.path.join(TOP, 'src/pipes/test/pipes_test.py'), '--bin', os.path.join(d, 'bin'),
                       '--omci-fifo', os.path.join(d, 'bin', 'omci_pipe'), '--scratch', os.path.join(d, 'scratch', 'pipes'),
                       '--only', ','.join(scen)] + (['--stock2', env['STOCK2']] if env.get('STOCK2') else []), stderr=False)
        return r, {l.split()[0]: l.split()[1] for l in r.out.splitlines()
                   if l[:1] in 'SOMBN' and len(l.split()) > 1 and l.split()[1] in ('PASS', 'FAIL', 'WARN')}

    every = sorted({x for row in MUT for x in row[4]})

    def control(d):
        build(d, None)
        r, verdict = scenarios(d, every)
        if r.rc or any(verdict.get(x) not in ('PASS', 'WARN') for x in every):
            return 'pipes_test rc %d%s %s' % (r.rc, r.signal_note(), verdict)

    def one(m, d):
        scen = m.row[4]
        build(d, m)
        _, verdict = scenarios(d, scen)
        caught = all(verdict.get(x) == 'FAIL' for x in scen)
        return mutlib.verdict(caught, "guards %-8s: %s" % (','.join(scen), '' if caught else str(verdict)))

    muts = [mutlib.Mutant(row[0], [(row[1], o, n) for o, n in [(row[2], row[3])] + list(row[5:])], row) for row in MUT]
    return mutlib.run('pipes_mutate', muts, one, control=control, work=SCR, retired=RETIRED)


if __name__ == '__main__':
    sys.exit(main())
