#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""measure.py — D32 §3b: measure the three API transport prototypes (tools/api_proto, `make` first).

WHAT IT MEASURES (each section prints its own METHOD line):
  smoke     every option answers get / set / events; the image's `ubus` CLI (list -v, call, an error status) against 1 and 2
  interop   option 2 against the REAL ubus world: `ubus subscribe` CLI, a libubus client calling and subscribing; and our
            static client against a libubus server
  size      text/data/bss, stripped and xz bytes of each option's standalone server and client; option 1 dynamic
            (p1_server) also lists the .so it needs and their sizes in the built rootfs (are they in the image?). (W836,
            2026-10-21: the omcid_* variants — a hand copy of omcid's link line + each option's half — are RETIRED with
            their subject: omcid is option 1 now, a dynamic program on libubus; the Makefile says why)
  lines     the lines of C each option makes us own (non-blank, non-comment-only), and what it leans on that upstream owns
  icount    guest instructions + syscalls PER CALL for every process on the path (client, ubusd, server), under qemu-mips in a
            chroot of the built rootfs: each process logs its own `in_asm,exec,nochain,strace` (icount.py's method, one log
            per process); per call = (count at C2 calls − count at C1 calls) / (C2 − C1), which removes start-up and shutdown.
            The reply's PARSE is measured apart: p2 `getwalk` visits every blobmsg member, p3 `get` scans the JSON once
            (validating), p3 `getraw` only frames the line — so p1/p2 `get` compares with p3 `getraw`
  oneshot   the whole cost of ONE tinkerer command (`ubus call …` / `p3_cli … call …`): one process, start to exit
  robust    4 KB / 64 KB / ~1 MiB / ~2 MiB replies through each option; a ubusd restart under a running server; a stalled
            subscriber while the server emits (does the daemon block? are events lost?)
USAGE
  python3 measure.py [--top REPO] [--root ROOTFS] [--work DIR] [--only smoke,interop,size,lines,icount,oneshot,robust]
                     [--opts p1,p2,p3] [--json OUT]
  (default --only: size,lines,icount,oneshot,robust; ~10 min for icount+oneshot, ~6 min for robust — run them in parallel)
EXIT 0 ok · 1 a functional check failed (the output says which) · 2 BROKEN PROBE (no build, no qemu binfmt, a count of 0)
LIMITATIONS
  - user-mode instructions only (icount.py's limits): kernel time per syscall / context switch is NOT in the counts — the
    syscall column is the proxy, and the report converts with the unit's own platform_bench figures (INFERENCE)
  - ubusd here is the image's binary run as uid 0 in a user namespace: its ACL code takes the root fast path (uid 0 is
    never checked), so the cost of a non-root ACL lookup is not measured
  - qemu-user timing is NOT unit timing; no wall-clock figure from here is a latency
  - the server counts are deterministic run to run; the client and ubusd counts move ±10-25 % (how many reads a reply
    takes, EAGAIN wake-ups) — compare runs, never one number
  - every process runs in a PID namespace (unshare -p): whatever a body leaves running dies with it
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
NG = os.path.abspath(os.path.join(HERE, '..', '..'))
RX_INS = re.compile(rb'^0x([0-9a-f]+):\s')
RX_EX = re.compile(rb'^Trace \d+: 0x[0-9a-f]+ \[[0-9a-f]+/([0-9a-f]+)/')
RX_SYS = re.compile(rb'^\d+ [a-z_0-9]+\(')
SOCK = '/var/run/ubus/ubus.sock'
OPTS = ['p1', 'p2', 'p3']
P3SOCK = '/var/run/omcid.sock'
BINS = ['p1_server', 'p1_client', 'p1s_server', 'p2_server', 'p2_client', 'p3_server', 'p3_cli']


def broken(msg):
    print('measure: BROKEN PROBE: ' + msg)
    sys.exit(2)


def count_log(path):
    """(instructions, syscalls) of one qemu log: Σ executions × block size (icount.py's method) + strace lines"""
    tb, cnt, sysc, cur, n = {}, {}, 0, None, 0
    with open(path, 'rb') as f:
        for l in f:
            if l.startswith(b'Trace'):
                m = RX_EX.match(l)
                if m:
                    pc = int(m.group(1), 16)
                    cnt[pc] = cnt.get(pc, 0) + 1
                continue
            m = RX_INS.match(l)
            if m:
                if cur is None:
                    cur, n = int(m.group(1), 16), 0
                n += 1
                continue
            if cur is not None and (not l.strip() or l.startswith(b'IN:') or l.startswith(b'----')):
                tb[cur], cur = n, None
            if RX_SYS.match(l):
                sysc += 1
    if cur is not None:
        tb[cur] = n
    return sum(tb.get(pc, 0) * c for pc, c in cnt.items()), sysc


class Box:
    """a chroot of the built rootfs (read-only binds) with a private /tmp (our binaries in /tmp/bin) and /var/run"""

    def __init__(self, root, build, work):
        self.root, self.build = root, build
        self.dir = tempfile.mkdtemp(prefix='apibox.', dir=work)
        for d in ('tmp/bin', 'var/run/ubus', 'proc', 'dev'):
            os.makedirs(os.path.join(self.dir, d), exist_ok=True)
        for b in BINS:
            shutil.copy(os.path.join(build, b), os.path.join(self.dir, 'tmp/bin', b))

    def run(self, body, timeout=900):
        """run a host-sh `body` inside `unshare -rm` with the chroot mounted; helpers: ch (run a target binary), lg NAME …
        (the same, logging that process to /tmp/log.NAME), waitfor FILE PATTERN, waitsock PATH"""
        mounts = ''.join('mkdir -p "$R/%s"; mount --rbind -o ro,nosuid,nodev "$ROOT/%s" "$R/%s" || exit 97; ' % (d, d, d)
                         for d in ('lib', 'bin', 'sbin', 'usr', 'etc', 'opt', 'www'))
        pre = ('R=$1; ROOT=$2; %s touch "$R/dev/null"; mount --bind /dev/null "$R/dev/null" || exit 97; '
               'export QEMU_CPU=34Kf; '
               'ch() { chroot "$R" "$@"; }; '
               'lg() { n=$1; shift; QEMU_LOG=in_asm,exec,nochain,strace QEMU_LOG_FILENAME=/tmp/log.$n chroot "$R" "$@"; }; '
               # the BACKGROUND forms exec: `bch … &` must leave $! = the qemu process itself (a function run with & is a
               # subshell; without exec, kill -TERM $! hit that shell and orphaned qemu)
               'bch() { exec chroot "$R" "$@"; }; '
               'blg() { export QEMU_LOG=in_asm,exec,nochain,strace QEMU_LOG_FILENAME=/tmp/log.$1; shift; exec chroot "$R" "$@"; }; '
               # stop PID: SIGTERM, 30 s grace (a logging qemu is slow), then SIGKILL (reported: its log is then incomplete)
               'stop() { kill -TERM $1; ( sleep 30; kill -KILL $1 2>/dev/null && echo "KILLED $1" ) & W=$!; '
               '  wait $1; rc=$?; kill $W 2>/dev/null; wait $W 2>/dev/null; return $rc; }; '
               'waitfor() { i=0; while ! grep -q "$2" "$R/$1" 2>/dev/null; do sleep 0.05; i=$((i+1)); '
               '  [ $i -gt 2400 ] && { echo "TIMEOUT waiting for $2 in $1"; return 1; }; done; return 0; }; '
               'waitsock() { i=0; while [ ! -S "$R$1" ]; do sleep 0.05; i=$((i+1)); [ $i -gt 2400 ] && { echo "TIMEOUT $1"; return 1; }; done; return 0; }; '
               # waitsubs SOCK (W836, 2026-10-21): until the ubus SERVER knows it has a subscriber. A subscriber's "ready" (and
               # `ubus subscribe`) means ubusd registered it; ubusd then tells the object's owner in a separate notify, and both
               # servers DROP an event while they have not read it (p1_server.c publish: !obj.has_subscribers; p2_ubus.c
               # p2_event_send: !s->has_subs) — under load an emit overtook it and the subscriber waited forever (DATA: interop's
               # libubus-subscriber case hung 14 min on 2026-10-21 beside two qemu suites; alone it passes). event.emit {"n":0}
               # sends nothing and answers the server's own flag
               'waitsubs() { i=0; until chroot "$R" /bin/ubus -s "$1" -t 5 call omcid event.emit \'{"n":0}\' 2>/dev/null | '
               '  grep -q \'"subscribers": true\'; do sleep 0.1; i=$((i+1)); [ $i -gt 600 ] && { echo "TIMEOUT subscribers"; return 1; }; '
               '  done; return 0; }; '
               % mounts)
        # a PID namespace (-p -f): sh is its init, so whatever the body leaves running dies with it — an orphaned qemu
        # would otherwise hold the output pipe open and hang this call
        p = subprocess.run(['unshare', '-rmpf', 'sh', '-c', pre + body, 'sh', self.dir, self.root],
                           capture_output=True, text=True, timeout=timeout)
        if p.returncode == 97:
            broken('a bind mount was refused: ' + p.stderr[-300:])
        return p

    def logs(self):
        out = {}
        d = os.path.join(self.dir, 'tmp')
        for f in sorted(os.listdir(d)):
            if f.startswith('log.'):
                out[f[4:]] = count_log(os.path.join(d, f))
                os.unlink(os.path.join(d, f))
        return out

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ scenarios (shell bodies)
def server_up(opt, log_server):
    """start (ubusd and) the server of option `opt` in the background; $U / $S = their pids"""
    s = ''
    if opt in ('p1', 'p2'):
        s += '%s /sbin/ubusd -s %s & U=$!; waitsock %s || exit 1; ' % ('blg ubusd' if log_server else 'bch', SOCK, SOCK)
        s += '%s /tmp/bin/%s_server %s & S=$!; ' % ('blg server' if log_server else 'bch', opt, SOCK)
    else:
        s += '%s /tmp/bin/p3_server %s & S=$!; waitsock %s || exit 1; ' % ('blg server' if log_server else 'bch', P3SOCK, P3SOCK)
    return s


def server_down(opt):
    s = 'stop $S; echo "server_rc=$?"; '
    if opt in ('p1', 'p2'):
        s += 'stop $U; echo "ubusd_rc=$?"; '
    return s


def client(opt):
    return {'p1': 'p1_client', 'p2': 'p2_client', 'p3': 'p3_cli'}[opt]


def sock(opt):
    return P3SOCK if opt == 'p3' else SOCK


def calls_body(opt, op, calls, n, log=True):
    c = '%s /tmp/bin/%s %s %s %d %d; echo "client_rc=$?"; ' % ('lg client' if log else 'ch', client(opt), sock(opt), op, calls, n)
    return server_up(opt, log) + c + server_down(opt)


def subs_wait(opt):
    """the shell that waits until option opt's server knows its subscriber (waitsubs; option 3 subscribes in-band on the
    connection its events use, so its "ready" is the server's own)"""
    return 'waitsubs %s || exit 1; ' % SOCK if opt in ('p1', 'p2') else ''


def events_body(opt, events, log=True):
    b = server_up(opt, log)
    b += '%s /tmp/bin/%s %s sub %d > "$R/tmp/sub.out" & C=$!; waitfor tmp/sub.out ready || exit 1; %s' % (
        'blg client' if log else 'bch', client(opt), sock(opt), events, subs_wait(opt))
    b += 'ch /tmp/bin/%s %s emit %d; echo "emit_rc=$?"; wait $C; echo "sub_rc=$?"; cat "$R/tmp/sub.out"; ' % (
        client(opt), sock(opt), events)
    return b + server_down(opt)


def check_rcs(out, what):
    bad = [l for l in out.splitlines() if re.match(r'^\w+_rc=', l) and not l.endswith('=0')]
    if bad or 'TIMEOUT' in out or 'KILLED' in out:
        print('  FAIL %s: %s\n%s' % (what, ' '.join(bad), out[-800:]))
        return False
    return True


def smoke(box):
    """every option answers get / set / emit+sub, and the ubus CLI talks to options 1 and 2"""
    ok = True
    for opt in ('p1', 'p2', 'p3'):
        p = box.run(calls_body(opt, 'get', 2, 16, log=False))
        print('[%s get] %s' % (opt, ' '.join(p.stdout.split())))
        ok &= check_rcs(p.stdout + p.stderr, opt + ' get')
        p = box.run(calls_body(opt, 'set', 2, 0, log=False))
        print('[%s set] %s' % (opt, ' '.join(p.stdout.split())))
        ok &= check_rcs(p.stdout + p.stderr, opt + ' set')
        p = box.run(events_body(opt, 3, log=False))
        print('[%s ev ] %s' % (opt, ' '.join(p.stdout.split())))
        ok &= check_rcs(p.stdout + p.stderr, opt + ' events')
    for opt in ('p1', 'p2'):
        body = server_up(opt, False) + (
            'ch /bin/ubus -s %s -t 20 wait_for omcid; ch /bin/ubus -s %s -v list omcid; '
            'ch /bin/ubus -s %s call omcid me.get \'{"n":1}\'; '
            'ch /bin/ubus -s %s call omcid me.set \'{"class":171,"instance":256,"attribute":"input_tpid","value":5}\'; '
            'ch /bin/ubus -s %s call omcid me.set \'{"class":1,"instance":256,"attribute":"input_tpid","value":5}\'; echo "notfound=$?"; '
            'ch /bin/ubus -s %s call omcid me.get \'{"n":16}\' | wc -c; ' % ((SOCK,) * 6)) + server_down(opt)
        p = box.run(body)
        print('[%s ubus CLI]\n%s%s' % (opt, p.stdout, p.stderr[-500:]))
    body = server_up('p3', False) + ('ch /tmp/bin/p3_cli %s list; ch /tmp/bin/p3_cli %s call me.get \'{"n":1}\'; '
                                     'ch /tmp/bin/p3_cli %s call me.set \'{"class":1,"instance":256,"attribute":"x","value":5}\'; echo "rc=$?"; '
                                     'ch /tmp/bin/p3_cli %s call me.get \'{"n":16}\' | wc -c; ' % ((P3SOCK,) * 4)) + server_down('p3')
    p = box.run(body)
    print('[p3 cli]\n%s%s' % (p.stdout, p.stderr[-500:]))
    return ok


def interop(box):
    """option 2 is only worth having if the REAL ubus world cannot tell it from libubus: the image's ubus CLI subscribes to
    it, libubus clients call and subscribe to it, and our static client talks to a libubus server"""
    print('== INTEROP  METHOD: the image\'s own ubusd + ubus CLI + a libubus client against option 2 (and p2_client against '
          'option 1); every rc must be 0 and the counts must match')
    ok = True
    cases = [
        ('ubus CLI subscribe -> p2 server', 'p2',
         'ch /bin/ubus -s {s} -t 60 wait_for omcid; bch /bin/ubus -s {s} -t 15 subscribe omcid > "$R/tmp/cli.sub" & C=$!; '
         'waitsubs {s}; ch /tmp/bin/p2_client {s} emit 3; echo "emit_rc=$?"; wait $C; '
         'echo "cli_events=$(grep -c mib_change "$R/tmp/cli.sub")"; '),
        ('libubus client call+subscribe -> p2 server', 'p2',
         'ch /tmp/bin/p1_client {s} get 2 16; echo "call_rc=$?"; '
         'bch /tmp/bin/p1_client {s} sub 3 > "$R/tmp/sub.out" & C=$!; waitfor tmp/sub.out ready; waitsubs {s}; '
         'ch /tmp/bin/p2_client {s} emit 3; wait $C; echo "sub_rc=$?"; cat "$R/tmp/sub.out"; '),
        ('p2 static client call+subscribe -> libubus server', 'p1',
         'ch /tmp/bin/p2_client {s} get 2 16; echo "call_rc=$?"; '
         'bch /tmp/bin/p2_client {s} sub 3 > "$R/tmp/sub.out" & C=$!; waitfor tmp/sub.out ready; waitsubs {s}; '
         'ch /tmp/bin/p1_client {s} emit 3; wait $C; echo "sub_rc=$?"; cat "$R/tmp/sub.out"; '),
    ]
    for name, opt, body in cases:
        p = box.run(server_up(opt, False) + body.format(s=SOCK) + server_down(opt))
        good = check_rcs(p.stdout + p.stderr, name) and ('cli_events=3' in p.stdout or 'events 3' in p.stdout)
        ok &= good
        print('  %-48s %s  [%s]' % (name, 'OK' if good else 'FAILED', ' '.join(p.stdout.split())[:300]))
    return ok


# ------------------------------------------------------------------------------------------------ size
def sizes(build, root, cross):
    print('== SIZE  METHOD: %ssize (text data bss) + strip --strip-all of a copy + xz -9e; each option\'s standalone server '
          'and client on api_model.c (the omcid_* variants are retired, W836: the Makefile)' % os.path.basename(cross))
    res = {}
    tmp = tempfile.mkdtemp(prefix='apisize.')
    try:
        for v in ('p1_server', 'p1s_server', 'p2_server', 'p3_server', 'p1_client', 'p2_client', 'p3_cli'):
            f = os.path.join(build, v)
            t, d, b = [int(x) for x in subprocess.run([cross + 'size', f], capture_output=True, text=True).stdout
                       .splitlines()[-1].split()[:3]]
            c = os.path.join(tmp, v)
            shutil.copy(f, c)
            subprocess.run([cross + 'strip', '--strip-all', c], check=True)
            xz = len(subprocess.run(['xz', '-9e', '-c', c], capture_output=True).stdout)
            res[v] = {'text': t, 'data': d, 'bss': b, 'stripped': os.path.getsize(c), 'xz': xz}
        # ⚠ the stripped FILE size moves with segment alignment (a few hundred bytes either way); xz -9e of the stripped file
        # approximates the flash cost (the rootfs is compressed)
        print('  %-12s %8s %6s %9s %9s %7s' % ('binary', 'text', 'data', 'bss', 'stripped', 'xz'))
        for v, r in list(res.items()):
            print('  %-12s %8d %6d %9d %9d %7d' % (v, r['text'], r['data'], r['bss'], r['stripped'], r['xz']))
        # option 1 dynamic: what a program on it needs at run time, and whether the image already carries it
        out = subprocess.run(['readelf', '-dW', os.path.join(build, 'p1_server')], capture_output=True, text=True).stdout
        need = re.findall(r'\(NEEDED\)\s+Shared library: \[([^\]]+)\]', out)
        res['p1_needed'] = {}
        for lib in need:
            hit = None
            for d in ('lib', 'usr/lib'):
                p = os.path.join(root, d, lib)
                if os.path.exists(p):
                    hit = (os.path.join('/', d, lib), os.path.getsize(os.path.realpath(p)))
            rw = 0
            if hit:     # the library's WRITABLE load segments: private to each process that maps it (16 KiB pages, #553)
                ph = subprocess.run(['readelf', '-lW', os.path.join(root, hit[0].lstrip('/'))], capture_output=True, text=True).stdout
                for m in re.finditer(r'^\s*LOAD\s+\S+\s+(0x[0-9a-f]+)\s+\S+\s+\S+\s+(0x[0-9a-f]+)\s+RW', ph, re.M):
                    va, ms = int(m.group(1), 16), int(m.group(2), 16)
                    rw += ((va + ms + 0x3fff) & ~0x3fff) - (va & ~0x3fff)
            res['p1_needed'][lib] = (hit, rw)
            print('  p1_server NEEDS %-24s %s; writable segment spans %d KiB of 16 KiB pages' % (
                lib, 'in the built rootfs: %s, %d B' % hit if hit else 'NOT in the rootfs', rw // 1024))
        interp = re.search(r'Requesting program interpreter: ([^\]]+)\]',
                           subprocess.run(['readelf', '-lW', os.path.join(build, 'p1_server')], capture_output=True,
                                          text=True).stdout)
        print('  p1_server interpreter: %s' % (interp.group(1) if interp else 'none (static)'))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return res


# ------------------------------------------------------------------------------------------------ lines
def sloc(path):
    """non-blank lines that are not comment-only (a line inside a /* … */ block or starting with // counts as comment)"""
    n, inc = 0, False
    for l in open(path, errors='replace'):
        s = l.strip()
        if inc:
            if '*/' in s:
                inc = False
                s = s.split('*/', 1)[1].strip()
            else:
                continue
        if s.startswith('/*'):
            if '*/' not in s:
                inc = True
                continue
            s = s.split('*/', 1)[1].strip()
        if not s or s.startswith('//'):
            continue
        n += 1
    return n


def lines(top):
    print('== CODE  METHOD: non-blank, non-comment-only lines (sloc() in this file); api_model.[ch] is the shared stand-in MIB '
          'and counted in no option')
    owr = os.path.join(top, 'openwrt-build/openwrt/build_dir/target-mips_24kc_musl')
    ubus = sorted(d for d in os.listdir(owr) if d.startswith('ubus-2026.09.25'))
    box = sorted(d for d in os.listdir(owr) if d.startswith('libubox-2026.07.21'))
    groups = {
        'p1 ours (glue)': ['p1_server.c', 'p1_api.h'],
        'p1 client (bench)': ['p1_client.c'],
        'p2 ours: protocol (blob + ubus)': ['p2_blob.h', 'p2_blob.c', 'p2_ubus.h', 'p2_ubus.c'],
        'p2 ours: server glue': ['p2_server.c'],
        'p2 ours: client (bench/consumer)': ['p2_client.c'],
        'p3 ours: protocol (json + socket)': ['p3_json.h', 'p3_json.c', 'p3_jsock.h', 'p3_jsock.c'],
        'p3 ours: server glue': ['p3_server.c'],
        'p3 ours: CLI applet + bench': ['p3_cli.c'],
    }
    res = {}
    for g, fs in groups.items():
        res[g] = sum(sloc(os.path.join(HERE, f)) for f in fs)
        print('  %-36s %5d   %s' % (g, res[g], ' '.join(fs)))
    if ubus and box:
        u = os.path.join(owr, ubus[-1])
        b = os.path.join(owr, box[-1])
        lu = sum(sloc(os.path.join(u, f)) for f in os.listdir(u) if f.startswith('libubus') and f.endswith(('.c', '.h')))
        lb = sum(sloc(os.path.join(b, f)) for f in ('blob.c', 'blob.h', 'blobmsg.c', 'blobmsg.h', 'uloop.c', 'uloop.h',
                                                    'uloop-epoll.c', 'usock.c', 'usock.h', 'avl.c', 'avl.h', 'avl-cmp.c',
                                                    'list.h', 'utils.h', 'utils.c') if os.path.exists(os.path.join(b, f)))
        ud = sum(sloc(os.path.join(u, f)) for f in os.listdir(u) if f.startswith('ubusd') and f.endswith(('.c', '.h')))
        res['upstream libubus'], res['upstream libubox (used parts)'], res['upstream ubusd'] = lu, lb, ud
        print('  %-36s %5d   (upstream, maintained by OpenWrt: %s libubus*.[ch])' % ('upstream libubus', lu, ubus[-1]))
        print('  %-36s %5d   (blob, blobmsg, uloop, usock, avl, utils)' % ('upstream libubox (used parts)', lb))
        print('  %-36s %5d   (the broker every ubus call goes through, options 1 and 2)' % ('upstream ubusd', ud))
    return res


# ------------------------------------------------------------------------------------------------ instructions per call
PLAN = [('get', 16, 4, 16), ('get', 256, 1, 4), ('set', 0, 4, 16)]
# the consumer's PARSE of the reply, both ways: p2 getwalk = get + visit every blobmsg member; p3 get = one validating JSON
# scan (its plain `get`), p3 getraw = framing only (the transport alone, comparable with p1/p2 `get`)
EXTRA = {'p2': [('getwalk', 16, 4, 16), ('getwalk', 256, 1, 4)], 'p3': [('getraw', 16, 4, 16), ('getraw', 256, 1, 4)]}
EVENTS = (4, 16)


def logged(box, body, what):
    p = box.run(body)
    if not check_rcs(p.stdout + p.stderr, what):
        return None, p.stdout
    lg = box.logs()
    for k, (n, _) in lg.items():
        if n < 1000:
            broken('%s: process %s counted %d instructions (did qemu log?)' % (what, k, n))
    return lg, p.stdout


def per_call(a, b, d):
    return {k: ((b[k][0] - a[k][0]) / d, (b[k][1] - a[k][1]) / d) for k in b if k in a}


def icount(box, res):
    print('== INSTRUCTIONS + SYSCALLS PER CALL  METHOD: every process on the path logs its own qemu in_asm,exec,nochain,strace; '
          'per call = (run with C2 calls − run with C1 calls) / (C2 − C1), one persistent connection, same process lifetimes')
    ok = True
    out = res.setdefault('icount', {})
    for opt in OPTS:
        for op, n, c1, c2 in PLAN + EXTRA.get(opt, []):
            key = '%s %s%s' % (opt, op, ' n=%d' % n if op.startswith('get') else '')
            A, so = logged(box, calls_body(opt, op, c1, n), key + ' C1')
            B, sb = logged(box, calls_body(opt, op, c2, n), key + ' C2')
            if A is None or B is None:
                ok = False
                continue
            rb = re.search(r'reply_bytes (\d+)', sb)
            pc = per_call(A, B, c2 - c1)
            out[key] = {'per_call': pc, 'reply_bytes': int(rb.group(1)) if rb else None, 'c1': c1, 'c2': c2}
            print('  %-16s reply %6s B  %s  | total %9.0f instr %5.1f syscalls' % (
                key, out[key]['reply_bytes'], '  '.join('%s %9.0f instr %5.1f sys' % (k, v[0], v[1]) for k, v in sorted(pc.items())),
                sum(v[0] for v in pc.values()), sum(v[1] for v in pc.values())), flush=True)
        e1, e2 = EVENTS
        key = '%s event' % opt
        A, _ = logged(box, events_body(opt, e1), key + ' E1')
        B, _ = logged(box, events_body(opt, e2), key + ' E2')
        if A is None or B is None:
            ok = False
            continue
        pc = per_call(A, B, e2 - e1)
        pc['subscriber'] = pc.pop('client')
        out[key] = {'per_call': pc, 'e1': e1, 'e2': e2}
        print('  %-16s %s  | total %9.0f instr %5.1f syscalls' % (
            key, '  '.join('%s %9.0f instr %5.1f sys' % (k, v[0], v[1]) for k, v in sorted(pc.items())),
            sum(v[0] for v in pc.values()), sum(v[1] for v in pc.values())), flush=True)
    return ok


def oneshot(box, res):
    print('== ONE-SHOT COMMAND  METHOD: the tinkerer\'s command run K times (1 and 3) while every process logs; per command '
          '= (K=3 − K=1) / 2 for each process (client = the command itself, start to exit)')
    out = res.setdefault('oneshot', {})
    cmds = {
        'p1 `ubus call` (CLI)': ('p1', 'lg cli /bin/ubus -s %s call omcid me.get \'{"n":16}\' >/dev/null; ' % SOCK),
        'p2 `ubus call` (CLI)': ('p2', 'lg cli /bin/ubus -s %s call omcid me.get \'{"n":16}\' >/dev/null; ' % SOCK),
        'p2 p2_client (static)': ('p2', 'lg cli /tmp/bin/p2_client %s get 1 16 >/dev/null; ' % SOCK),
        'p3 p3_cli call (static)': ('p3', 'lg cli /tmp/bin/p3_cli %s call me.get \'{"n":16}\' >/dev/null; ' % P3SOCK),
    }
    ok = True
    for name, (opt, cmd) in cmds.items():
        if opt not in OPTS:
            continue
        r = {}
        for k in (1, 3):
            # qemu opens QEMU_LOG_FILENAME truncating it: each run of the command gets its OWN log name, the counts are summed
            body = server_up(opt, True)
            if opt != 'p3':        # the object must be registered before the first command (unlogged; same in K=1 and K=3)
                body += 'ch /bin/ubus -s %s -t 60 wait_for omcid || echo "wait_rc=1"; ' % SOCK
            for i in range(k):
                body += cmd.replace('lg cli', 'lg cli%d' % i) + 'echo "cmd_rc=$?"; '
            body += server_down(opt)
            lg, so = logged(box, body, name + ' K=%d' % k)
            if lg is None:
                ok = False
                break
            agg = {}
            for proc, v in lg.items():
                p = 'cli' if proc.startswith('cli') else proc
                a = agg.setdefault(p, [0, 0])
                a[0] += v[0]
                a[1] += v[1]
            r[k] = agg
        if len(r) < 2:
            continue
        pc = {p: ((r[3][p][0] - r[1][p][0]) / 2, (r[3][p][1] - r[1][p][1]) / 2) for p in r[3]}
        out[name] = pc
        print('  %-24s %s' % (name, '  '.join('%s %9.0f instr %5.1f sys' % (k, v[0], v[1]) for k, v in sorted(pc.items()))),
              flush=True)
    return ok


# ------------------------------------------------------------------------------------------------ robustness
def robust(box, res):
    out = res.setdefault('robust', {})
    ok = True
    print('== REPLY SIZE  METHOD: one me.get {"n":N} per option from its own client; ubus CLI for options 1+2 (JSON bytes)')
    for opt in OPTS:
        for n in (16, 256, 3000, 3900, 4100, 8192):
            p = box.run(calls_body(opt, 'get', 1, n, log=False))
            m = re.search(r'reply_bytes (\d+)', p.stdout)
            st = re.search(r'status (-?\d+)(.*)', p.stdout)
            r = ('ok %d B' % int(m.group(1))) if m else ('FAILED: %s' % (st.group(0)[:120] if st else p.stdout[-200:]))
            out['%s n=%d' % (opt, n)] = r
            alive = 'server_rc=0' in p.stdout
            print('  %s me.get n=%-5d %s   (server %s afterwards)' % (opt, n, r, 'alive, clean exit' if alive else 'NOT clean: ' + p.stdout[-200:]),
                  flush=True)
    for opt in ('p1', 'p2'):
        for n in (16, 256):
            body = server_up(opt, False) + ('ch /bin/ubus -s %s -t 30 wait_for omcid; ch /bin/ubus -s %s -t 30 call omcid me.get '
                                            '\'{"n":%d}\' | wc -c; ' % (SOCK, SOCK, n)) + server_down(opt)
            p = box.run(body)
            print('  %s `ubus call omcid me.get {"n":%d}` -> %s JSON bytes on stdout' % (opt, n, p.stdout.split()[0] if p.stdout.split() else '?'))
    p = box.run(server_up('p3', False) + 'ch /tmp/bin/p3_cli %s call me.get \'{"n":256}\' | wc -c; ' % P3SOCK + server_down('p3'))
    print('  p3 `p3_cli call me.get {"n":256}` -> %s JSON bytes on stdout' % (p.stdout.split()[0] if p.stdout.split() else '?'))

    print('== BROKER RESTART  METHOD: server up, one call, ubusd stopped and started again, wait, one call (the client '
          'retries its lookup for ~4 s); option 3 has no broker: the SERVER is restarted instead')
    for opt in ('p1', 'p2'):
        body = server_up(opt, False) + (
            'ch /tmp/bin/{c} {s} get 1 1; echo "before_rc=$?"; stop $U; echo "ubusd_stop_rc=$?"; '
            'bch /sbin/ubusd -s {s} & U=$!; waitsock {s}; sleep 3; '
            'ch /tmp/bin/{c} {s} get 1 1; echo "after_rc=$?"; ').format(c=client(opt), s=SOCK) + server_down(opt)
        p = box.run(body)
        good = 'before_rc=0' in p.stdout and 'after_rc=0' in p.stdout
        out['%s ubusd restart' % opt] = good
        print('  %s: %s  [%s]' % (opt, 'the object came back by itself' if good else 'FAILED', ' '.join(p.stdout.split())))
        ok &= good
    body = server_up('p3', False) + (
        'ch /tmp/bin/p3_cli {s} listen 0 > "$R/tmp/l.out" & L=$!; sleep 1; ch /tmp/bin/p3_cli {s} call me.get \'{{"n":1}}\' >/dev/null; '
        'echo "before_rc=$?"; stop $S; echo "server_stop_rc=$?"; wait $L; echo "listener_exit_rc=$?"; '
        'bch /tmp/bin/p3_server {s} & S=$!; waitsock {s}; ch /tmp/bin/p3_cli {s} call me.get \'{{"n":1}}\' >/dev/null; '
        'echo "after_rc=$?"; ').format(s=P3SOCK) + server_down('p3')
    p = box.run(body)
    good = 'before_rc=0' in p.stdout and 'after_rc=0' in p.stdout
    out['p3 server restart'] = good
    print('  p3: %s  [%s]' % ('a new server answers at once; a listener sees EOF and must reconnect' if good else 'FAILED',
                              ' '.join(p.stdout.split())))

    print('== STALLED SUBSCRIBER  METHOD: a subscriber is SIGSTOPped after subscribing; the server emits E events '
          '(~110-150 B each); then a me.get must still answer; the subscriber is resumed and counts what it got '
          '(idle timeout 5 s)')
    for opt in OPTS:
        for e in (2000, 20000):
            body = server_up(opt, False) + (
                'bch /tmp/bin/{c} {s} sub {e} 5000 > "$R/tmp/sub.out" & C=$!; waitfor tmp/sub.out ready; {w}kill -STOP $C; '
                't0=$(date +%s%N); ch /tmp/bin/{c} {s} emit {e} > "$R/tmp/emit.out"; echo "emit_rc=$?"; '
                't1=$(date +%s%N); echo "emit_ms=$(( (t1 - t0) / 1000000 ))"; cat "$R/tmp/emit.out"; '
                'ch /tmp/bin/{c} {s} get 1 16; echo "get_during_stall_rc=$?"; '
                'kill -CONT $C; wait $C; echo "sub_rc=$?"; cat "$R/tmp/sub.out"; ').format(c=client(opt), s=sock(opt), e=e,
                                                                                         w=subs_wait(opt)) + \
                server_down(opt)
            if opt == 'p3':      # p3's emit reply carries the server's own counters: show them
                body = body.replace('ch /tmp/bin/p3_cli %s emit %d > "$R/tmp/emit.out"' % (P3SOCK, e),
                                    'ch /tmp/bin/p3_cli %s call event.emit \'{"n":%d}\' > "$R/tmp/emit.out"' % (P3SOCK, e))
            p = box.run(body, timeout=1800)
            got = re.search(r'events (\d+)', p.stdout)
            ems = re.search(r'emit_ms=(\d+)', p.stdout)
            gd = 'get_during_stall_rc=0' in p.stdout
            r = {'events_emitted': e, 'events_received': int(got.group(1)) if got else None,
                 'emit_wall_ms_under_qemu': int(ems.group(1)) if ems else None, 'get_during_stall_ok': gd}
            dm = re.search(r'"dropped":(\d+)', p.stdout)
            if dm:
                r['server_dropped'] = int(dm.group(1))
            out['%s stalled subscriber %d' % (opt, e)] = r
            print('  %s E=%-6d received %s, me.get during the stall %s, server %s  %s' % (
                opt, e, r['events_received'], 'OK' if gd else 'FAILED', 'clean exit' if 'server_rc=0' in p.stdout else 'NOT clean',
                ('(server counted %d dropped)' % r['server_dropped']) if 'server_dropped' in r else ''), flush=True)
            ok &= gd

    print('== ACCESS CONTROL  METHOD: the socket modes the servers leave (stat in the box)')
    p = box.run(server_up('p1', False) + 'ls -l "$R%s" "$R/var/run/ubus"; ' % SOCK + server_down('p1'))
    print('  ubusd: ' + ' | '.join(l for l in p.stdout.splitlines() if 'ubus.sock' in l))
    p = box.run(server_up('p3', False) + 'ls -l "$R%s"; ' % P3SOCK + server_down('p3'))
    print('  p3_server: ' + ' | '.join(l for l in p.stdout.splitlines() if 'omcid.sock' in l))
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--top', default=os.path.abspath(os.path.join(NG, '..')))
    ap.add_argument('--root')
    ap.add_argument('--work', default=None)
    ap.add_argument('--only', default='size,lines,icount,oneshot,robust')
    ap.add_argument('--json')
    ap.add_argument('--opts', default='p1,p2,p3', help='the options icount/oneshot/robust run (default all three)')
    a = ap.parse_args()
    global OPTS
    OPTS = a.opts.split(',')
    root = a.root or os.path.join(a.top, 'openwrt-build/openwrt/build_dir/target-mips_24kc_musl/root-lantiq')
    build = os.path.join(NG, 'build/api_proto')
    for b in BINS:
        if not os.path.isfile(os.path.join(build, b)):
            broken('%s not built (make -C tools/api_proto TOP=…)' % b)
    if not os.path.isdir(os.path.join(root, 'lib')):
        broken('no rootfs at ' + root)
    work = a.work or tempfile.gettempdir()
    os.makedirs(work, exist_ok=True)
    box = Box(root, build, work)
    res, ok = {}, True
    cross = os.path.join(a.top, 'openwrt-build/openwrt/staging_dir/toolchain-mips_24kc_gcc-15.3.0_musl/bin/mips-openwrt-linux-')
    try:
        only = a.only.split(',')
        if 'smoke' in only:
            ok &= smoke(box)
        if 'interop' in only:
            ok &= interop(box)
        if 'size' in only:
            res['size'] = sizes(build, root, cross)
        if 'lines' in only:
            res['lines'] = lines(a.top)
        if 'icount' in only:
            ok &= icount(box, res)
        if 'oneshot' in only:
            ok &= oneshot(box, res)
        if 'robust' in only:
            ok &= robust(box, res)
    finally:
        box.close()
    if a.json:
        json.dump(res, open(a.json, 'w'), indent=1)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
