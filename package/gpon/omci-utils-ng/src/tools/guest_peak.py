#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""guest_peak.py — the PEAK memory of ONE target program run under qemu-user (TASKS #636, W822): what a ucode tool or a static
MIPS program would hold on the unit, measured off the unit.

    from guest_peak import run_peak
    res = run_peak(argv, elf_suffix='/usr/bin/ucode', env=None, link=0x400000, period=0.003, timeout=600)
        -> {rc, out (bytes), err (bytes), peak_rss_kb, peak_anon_kb, samples, torn, secs}
    python3 guest_peak.py --selftest        the torn-read rule on synthetic smaps texts (rc 0 pass, 1 fail)

argv is the host command that ends in the target program — an image box's (tools/image_box.py ImageBox(pidns=False).host_cmd,
as mib_test.py's; preexec_fn=image_box.pdeathsig keeps the box's teardown): every exec in that chain keeps the PID, so the PID of
argv is the PID of the program.
Every `period` s the host process's /proc/PID/smaps is read and only the mappings inside qemu's 4-GiB GUEST window are summed
(the window is found from the guest ELF named by elf_suffix, mapped at guest address `link`; xsession.guest_rss's method) —
qemu's own memory (its translation cache, its heap) is not the program's. peak_anon_kb = the largest sum of `Anonymous:`
(heap, stack, mmap'd anonymous memory: what the unit's OOM report calls anon-rss), peak_rss_kb = the largest sum of `Rss:`.
ONE SAMPLE = TWO READS WITH THE SAME LAYOUT (W910, 2026-10-25). The kernel hands smaps out a page at a time (seq_file), dropping
the process's mmap lock between the reads, so ONE read is not a snapshot: when the program moves a mapping meanwhile (musl's
realloc of a large block is an mremap, and qemu-user moves it to a new guest address) a read can see it at its old address in an
early page and at its new one in a later page — its pages counted TWICE. Measured: the sample at a run's maximum read
+272 / +372 kB of guest anon while the process's own RssAnon counter (/proc/PID/status, one number) moved −80 / +16 kB, and
under host load the double count reached ~1.9 MB (test-mib-peak's 4,660 kB on 2026-10-25 against a real ~2.7 MB). So a
sample is kept only when two consecutive reads list the same mappings (start-end of every one); a read that differs is read
again (up to `tries` times), and a sample that never settles is dropped and counted in `torn`.
LIMITS: a sampled peak (3 ms: a spike shorter than that is missed — compare runs, never trust one figure to the kB); the host's
4 KiB pages (the unit has 16 KiB pages: its RSS rounds every mapping up, measured +10-15 % on omci_mib); only ONE process
(a popen'd child — omci_pipe, omci_trace — is not counted); a guest ELF not mapped at `link` (PIE) is not found (samples 0:
the caller must treat 0 samples as BROKEN PROBE); a mapping moved and moved BACK between two reads would pass the layout test
(not seen: qemu-user places a moved block at a new address).
"""
import os, subprocess, sys, threading, time


def window_of(text, elf_suffix, link=0x400000):
    """one smaps text -> (layout: every mapping's (start, end), guest RSS kB, guest anonymous kB), or None (no guest ELF)"""
    maps, cur, base = [], None, None
    for l in text.splitlines():
        f = l.split()
        if f and '-' in f[0] and len(f) >= 5 and all(c in '0123456789abcdef-' for c in f[0]):
            lo, hi = (int(x, 16) for x in f[0].split('-'))
            cur = [lo, hi, 0, 0]
            maps.append(cur)
            if len(f) >= 6 and f[5].endswith(elf_suffix) and (base is None or lo - link < base):
                base = lo - link
        elif f and cur is not None and f[0] == 'Rss:':
            cur[2] = int(f[1])
        elif f and cur is not None and f[0] == 'Anonymous:':
            cur[3] = int(f[1])
    if base is None:
        return None
    g = [m for m in maps if base <= m[0] < base + (1 << 32)]
    return tuple((m[0], m[1]) for m in maps), sum(m[2] for m in g), sum(m[3] for m in g)


def guest_sample(pid, elf_suffix, link=0x400000, read=None, tries=6):
    """(guest RSS kB, guest anonymous kB) of a qemu-user process, or None (gone, the guest ELF not mapped yet, or the layout moved
    under every read: a torn sample). read: the smaps reader (tests); two consecutive reads must list the same mappings"""
    read = read or (lambda: open('/proc/%d/smaps' % pid).read())
    prev = None
    for _ in range(tries):
        try:
            cur = window_of(read(), elf_suffix, link)
        except OSError:
            return None
        if cur is None:
            return None
        if prev is not None and cur[0] == prev[0]:
            return cur[1], cur[2]
        prev = cur
    return 'torn'


def run_peak(argv, elf_suffix='/usr/bin/ucode', env=None, link=0x400000, period=0.003, timeout=600, stdin=None,
             preexec_fn=None):
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.PIPE if stdin else None,
                         env=env, preexec_fn=preexec_fn)
    out = {}
    th = threading.Thread(target=lambda: out.update(zip(('o', 'e'), p.communicate(stdin))))
    th.start()
    peak, peak_anon, n, torn, t0 = 0, 0, 0, 0, time.time()
    while p.poll() is None:
        s = guest_sample(p.pid, elf_suffix, link)
        if s == 'torn':
            torn += 1
        elif s:
            n += 1
            peak, peak_anon = max(peak, s[0]), max(peak_anon, s[1])
        time.sleep(period)
        if time.time() - t0 > timeout:
            p.kill()
    th.join()
    return {'rc': p.returncode, 'out': out.get('o', b''), 'err': out.get('e', b''), 'peak_rss_kb': peak,
            'peak_anon_kb': peak_anon, 'samples': n, 'torn': torn, 'secs': round(time.time() - t0, 1)}


def _smaps(regions):
    """a synthetic smaps text: [(start, end, path, rss_kb, anon_kb)]"""
    out = []
    for lo, hi, path, rss, anon in regions:
        out.append('%08x-%08x rw-p 00000000 00:00 0 %s' % (lo, hi, path))
        out.append('Rss:            %8d kB' % rss)
        out.append('Anonymous:      %8d kB' % anon)
    return '\n'.join(out) + '\n'


def selftest():
    """the torn read of a moved 1 MiB block (counted at its old AND its new address) is never a sample; a settled one is"""
    G = 0x7f0000000000
    elf = (G + 0x400000, G + 0x480000, '/r/usr/bin/ucode', 400, 0)
    heap = (G + 0x500000, G + 0x700000, '', 2000, 2000)
    old, new = (G + 0x800000, G + 0x900000, '', 1024, 1024), (G + 0xa00000, G + 0xb00000, '', 1024, 1024)
    before, after, torn = _smaps([elf, heap, old]), _smaps([elf, heap, new]), _smaps([elf, heap, old, new])
    seq = lambda texts: (lambda it: (lambda: next(it)))(iter(texts))
    fails = []
    # control: ONE read of the torn text is the double count (what run_peak measured before W910)
    one = window_of(torn, '/usr/bin/ucode')
    if not one or one[2] != 4048:
        fails.append('control: a single read of the torn text sums %r kB anon (want 4048: the block twice)' % (one and one[2]))
    cases = [('settled', [before, before], (3424, 3024)), ('torn then settled', [torn, after, after], (3424, 3024)),
             ('moved between reads', [before, after, after], (3424, 3024)), ('never settles', [before, torn, after] * 2, 'torn')]
    for name, texts, want in cases:
        got = guest_sample(0, '/usr/bin/ucode', read=seq(texts))
        if got != want:
            fails.append('%s: %r (want %r)' % (name, got, want))
    for f in fails:
        print('guest_peak selftest FAIL ' + f)
    print('guest_peak selftest: %d case(s), %d failed' % (len(cases) + 1, len(fails)))
    return 1 if fails else 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    print(__doc__.strip())
    sys.exit(0 if sys.argv[1:] in ([], ['-h'], ['--help']) else 2)
