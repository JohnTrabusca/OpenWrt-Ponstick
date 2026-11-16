#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""pipes_test.py — differential test: stock2's omci_pipe / ocal_pipe vs our lib_cli FIFO engine (W474, 2026-09-25).

    pipes_test.py --bin <dir with our ocal_pipe> --omci-fifo <build/mips/test/fifo_omci_pipe> --scratch <abs>/scratch/pipes
                  [--stock2 <unpacked/stock2/rootfs>] [--only S01,S05,...] [--keep]

W914 (TASKS #658 D3: omcid has ONE transport): omcid's FIFO pipe went, and the SHIPPED omci_pipe is the front end of omcid's
ubus method `cli` (src/pipes/omci_pipe.c; its test is omci_pipe_fe.py). The FIFO engine (pipe_client.c + pipe_cli.c) ships on
as ocal_pipe's transport, and every fix it carries (R1-R12, F-06 .. F-10, #516, W821) is still proven HERE, on the stock2
omci_pipe scenarios that found them: OUR side of an `omci_pipe` scenario is that engine under the name omci_pipe —
build/mips/test/fifo_omci_pipe (src/pipes/test/fifo_omci_pipe.c: the engine as omci_pipe ran it until W914, TEST ONLY) — and
ocal_pipe is the shipped program. The batch mode (B01-B08, N03) went with omci_pipe's --batch (RETIRED below).

Every scenario runs the SAME client argv against the SAME fake lib_cli server (fake_srv.py, a model of the decoded
tPipe_N thread) twice: once with stock2's shipped ELF (uClibc, under qemu-mips-static with QEMU_LD_PREFIX = a COPY
of the stock2 rootfs) and once with ours (static, qemu-mips-static via binfmt). It then asserts, per scenario:
  SAME   ours == stock on stdout bytes and exit code (and the request the server received), stock is correct;
  FIXED  stock shows the documented defect (SPEC_PIPES §4.2 R1-R12) and ours shows the fixed behaviour.
Assertions on OUR result are hard (rc 1). Assertions that stock reproduces a documented defect are reported; the
timing-dependent ones (concurrency) are soft (WARN) because the defect depends on scheduling. Without --stock2 (or
if the rootfs is missing) only our half runs, against the expected values, and the report says so.

SANDBOX (brief rule): everything runs in an unprivileged user+mount namespace (`unshare -rm`) where
  /run      <- <scratch>/run    (nothing of the image's reaches a client there since TASKS #632 W832 retired N04 with the
                                 stats page; still mounted FIRST: on the host /var/run and /var/lock are symlinks into /run)
  /tmp      <- <scratch>/tmp    (the FIFOs /tmp/pipe/*, server log, fake-onu log; /tmp/last_mib_reset for N01-N03)
  /var/lock <- <scratch>/lock   (our per-pipe flock files)
  /opt      <- <scratch>/opt    (/opt/lantiq/bin/{stock ELFs, fake onu})
Each bind mount is VERIFIED by a marker file before any client runs (BROKEN SANDBOX = rc 2). The scratch path must
end in /scratch/pipes and must not be under /tmp; nothing outside it is ever written or deleted.
LIMITS: FIFO semantics are the HOST kernel's (not 3.10.108 / 6.12); the server is a model, not omcid; qemu proves
code + o32 conventions, not that a syscall exists on 3.10 (the bench does).
"""
import argparse, fcntl, json, os, shlex, shutil, signal, subprocess, sys, threading, time


def _qemu_target_dir():
    """omci-utils-ng/tools (qemu_target.py), walking up from this file: a COPY of it under build/scratch finds it too (W1257)"""
    d = os.path.dirname(os.path.realpath(__file__))
    while True:
        for t in ("tools", "omci-utils-ng/tools"):
            if os.path.isfile(os.path.join(d, t, "qemu_target.py")):
                return os.path.join(d, t)
        if d == os.path.dirname(d):
            sys.exit("BROKEN PROBE: no tools/qemu_target.py above " + os.path.realpath(__file__))
        d = os.path.dirname(d)


sys.path.insert(0, _qemu_target_dir())
import qemu_target  # noqa: E402  (the image's library path under a qemu prefix — Arch's /lib is x86, 2026-11-11)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'tools'))
import test_slots                # noqa: E402  (#512: the machine-wide case pool)
MARK = '.w474_sandbox_marker'
TOOLS = ('omci_pipe', 'ocal_pipe')    # ours: omci_pipe = --omci-fifo (the engine, TEST ONLY), ocal_pipe = --bin/ocal_pipe


# ======================================================================================== outer: build the sandboxes
def outer(a):
    sb = os.path.abspath(a.scratch)
    if not sb.endswith('/scratch/pipes') or sb.startswith('/tmp/') or len(sb) < 24:
        print(f'pipes_test: refusing scratch path {sb!r} (must end in /scratch/pipes, not under /tmp)'); return 2
    # ONE run per scratch dir: a second run would rmtree the first one's namespaces mid-test. Wait (max 30 min).
    os.makedirs(os.path.dirname(sb), exist_ok=True)
    lk = open(sb + '.lock', 'w')
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f'pipes_test: another run holds {sb}.lock; waiting (max 30 min)', flush=True)
        t0 = time.monotonic()
        while True:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except BlockingIOError:
                if time.monotonic() - t0 > 1800:
                    print(f'pipes_test: BROKEN PROBE: {sb} is still in use by another run'); return 2
                time.sleep(1)
    a._lock = lk                                            # held until the process exits
    if os.path.lexists(sb):
        shutil.rmtree(sb)
    os.makedirs(os.path.join(sb, 'ours'))
    for t in TOOLS:
        src = a.omci_fifo if t == 'omci_pipe' else os.path.join(a.bin, t)
        if not src or not os.path.isfile(src):
            print(f'pipes_test: BROKEN PROBE: {src} missing'); return 2
        shutil.copy2(src, os.path.join(sb, 'ours', t))
    st = a.stock2
    have_stock = bool(st) and all(os.path.isfile(os.path.join(st, 'opt/lantiq/bin', t)) for t in TOOLS) \
        and os.path.isfile(os.path.join(st, 'lib/libc.so.0'))
    if have_stock:
        # the stock ELFs need only the uClibc loader + libs; the copy has no tmp/var/opt, so /tmp, /var/lock and
        # /opt fall through qemu's prefix lookup to the namespace mounts
        for d in ('lib', 'bin', 'usr/lib'):
            shutil.copytree(os.path.join(st, d), os.path.join(sb, 'rfs', d), symlinks=True)
    kinds = (['stock'] if have_stock else []) + ['ours']
    # #512: one namespace per (half, scenario), run through tools/test_slots.py (the machine-wide pool): every scenario
    # starts from a fresh private /tmp, /var/lock and /opt anyway (Sandbox.reset), so a namespace per scenario changes
    # nothing a scenario sees; the halves' results are merged per scenario and reported in the table's order
    only = set(a.only.split(',')) if a.only else None
    for r_ in sorted((only or set()) & set(RETIRED)):
        print(f'{r_} RETIRED: {RETIRED[r_]}')
    if only and not (only - set(RETIRED)):
        return 3                                            # every name retired: nothing ran (never a pass)
    units = [(k, sc['id']) for k in kinds for sc in SC if (not only or sc['id'] in only) and not (k == 'stock' and sc['rel'] == 'NEW')]

    def setup(k, name):
        root = os.path.join(sb, name)
        os.makedirs(os.path.join(root, 'opt/lantiq/bin'))
        for d in ('tmp', 'lock', 'run/lock', 'run/omci-ng'): os.makedirs(os.path.join(root, d))
        for d in ('tmp', 'lock', 'opt', 'run'): open(os.path.join(root, d, MARK), 'w').write(d)
        onu = os.path.join(root, 'opt/lantiq/bin/onu')
        open(onu, 'w').write('#!/bin/sh\necho "FAKE-ONU $*" >> /tmp/onu_calls\necho "onu-out $*"\n')
        os.chmod(onu, 0o755)
        if have_stock:    # both halves: a scenario may run stock's client as a FOREIGN client next to the one tested
            for t in TOOLS: shutil.copy2(os.path.join(st, 'opt/lantiq/bin', t), os.path.join(root, 'opt/lantiq/bin', t))

    def unit(u):
        k, sid = u
        name = f'{k}.{sid}'
        setup(k, name)
        cmd = ['unshare', '-rm', sys.executable, os.path.abspath(__file__), '--inner', '--kind', k, '--root-name', name,
               '--scratch', sb, '--only', sid]
        log = os.path.join(sb, f'log_{name}.txt')
        rc = subprocess.run(cmd, stdout=open(log, 'w'), stderr=subprocess.STDOUT).returncode
        if rc != 0:
            return rc, log, None
        return 0, log, json.load(open(os.path.join(sb, f'results_{name}.json')))

    res = {k: {} for k in kinds}
    for (k, sid), (rc, log, r) in zip(units, test_slots.pmap(unit, units, rss_mb=200, label='pipes')):
        if rc != 0:
            print(f'pipes_test: BROKEN: the {k} half exited {rc} (scenario {sid}); see {log}')
            print(open(log).read()[-3000:]); return 2
        res[k].update(r)
    rc = report(res, have_stock, sb)
    if rc == 0 and not a.keep:                              # keep only the machine-readable results + logs
        for d in ['ours', 'rfs'] + [f'{k}.{sid}' for k, sid in units]:
            if os.path.lexists(os.path.join(sb, d)): shutil.rmtree(os.path.join(sb, d))
    return rc


# ======================================================================================== inner: in the namespace
class Sandbox:
    def __init__(self, sb, kind, root_name=None):
        self.sb, self.kind = sb, kind
        self.root = os.path.join(sb, root_name or kind)
        self.rfs = os.path.join(sb, 'rfs')
        self.ours = os.path.join(sb, 'ours')

    def mount(self):
        for src, dst in (('run', '/run'), ('lock', '/var/lock'), ('opt', '/opt'), ('tmp', '/tmp')):   # /run first, /tmp last
            r = subprocess.run(['mount', '--bind', os.path.join(self.root, src), dst])
            if r.returncode: print(f'BROKEN SANDBOX: mount {src} -> {dst} rc {r.returncode}'); return False
        return self.verify()

    def verify(self):
        for d, want in (('/tmp', 'tmp'), ('/var/lock', 'lock'), ('/opt', 'opt'), ('/var/run', 'run')):
            try: ok = open(os.path.join(d, MARK)).read() == want
            except OSError: ok = False
            if not ok: print(f'BROKEN SANDBOX: {d} is not the scratch mount'); return False
        return True

    def reset(self):
        if not self.verify(): raise SystemExit(2)          # never clean a path that is not ours
        shutil.rmtree('/tmp/pipe', ignore_errors=True)
        for f in os.listdir('/var/lock'):
            if f != MARK: os.unlink(os.path.join('/var/lock', f))
        for f in ('/tmp/srv.log', '/tmp/onu_calls', '/tmp/injected', '/tmp/last_mib_reset', '/tmp/omci_mib_gate'):
            if os.path.lexists(f): os.unlink(f)

    def env(self, kind, extra=None, path_opt=False):
        e = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin' + (':/opt/lantiq/bin' if path_opt else ''), 'LANG': 'C',
             'QEMU_CPU': os.environ.get('QEMU_CPU', '34Kf')}    # ours carry DSP ASE instructions (-mdsp): a 34K model
        if kind == 'stock':
            e['QEMU_LD_PREFIX'] = self.rfs
            e.update(qemu_target.env(self.rfs))
        e.update(extra or {})
        return e

    def exe(self, kind, tool):
        return f'/opt/lantiq/bin/{tool}' if kind == 'stock' else os.path.join(self.ours, tool)


def pipe_listing():
    try: names = sorted(os.listdir('/tmp/pipe'))
    except OSError: return None
    out = []
    for n in names:
        m = os.lstat('/tmp/pipe/' + n).st_mode
        out.append(n + ('|fifo' if (m & 0o170000) == 0o010000 else '|REG' if (m & 0o170000) == 0o100000 else '|other'))
    return out


def srv_events():
    try: return [json.loads(l) for l in open('/tmp/srv.log')]
    except OSError: return []


def start_server(args):
    p = subprocess.Popen([sys.executable, os.path.join(HERE, 'fake_srv.py')] + args + ['--log', '/tmp/srv.log'])
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5:
        if any(e['ev'] == 'ready' for e in srv_events()): break
        time.sleep(0.02)
    time.sleep(0.15)                                        # let it block in open(cmd)
    return p


def stop_server(p, grace=1.0):
    if p is None: return
    try: p.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        p.terminate()
        try: p.wait(timeout=1)
        except subprocess.TimeoutExpired: p.kill(); p.wait()


def run_client(box, kind, tool, argv, env_extra=None, tmo=8.0, path_opt=False, close_stdout=False, stall_stdout=False,
               slow_stdout=False):
    t0 = time.monotonic()
    rfd = wfd = None
    slow = []
    if close_stdout or stall_stdout or slow_stdout:         # stdout = a pipe whose reader is gone / never reads / slow
        rfd, wfd = os.pipe()
        if close_stdout:
            os.close(rfd); rfd = None
    p = subprocess.Popen([f'/opt/lantiq/bin/{tool}'] + argv, executable=box.exe(kind, tool),
                         env=box.env(kind, env_extra, path_opt), stdin=subprocess.DEVNULL,
                         stdout=wfd if wfd is not None else subprocess.PIPE, stderr=subprocess.PIPE,
                         start_new_session=True)
    if wfd is not None:
        os.close(wfd)
    if slow_stdout:                                         # a consumer that takes 1 KiB every 100 ms (10 KiB/s)
        def slow_reader():
            while True:
                b = os.read(rfd, 1024)
                if not b: break
                slow.append(b)
                time.sleep(0.1)
        slow_th = threading.Thread(target=slow_reader, daemon=True); slow_th.start()
    try:
        out, err = p.communicate(timeout=tmo)
        rc = p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        rc = 124                                            # as timeout(1)
    dt = round(time.monotonic() - t0, 3)
    if slow_stdout:
        slow_th.join(timeout=15)
        out = b''.join(slow)
    if rfd is not None:
        os.close(rfd)
    err = b''.join(l for l in err.splitlines(True) if b'ld.so.cache' not in l)
    return {'rc': rc, 'out': out or b'', 'err': err, 'dt': dt}


def scenario(box, kind, sc):
    box.reset()
    if sc.get('pre'): sc['pre']()
    srv = start_server(sc['srv']) if sc.get('srv') is not None else None
    if sc.get('pre_client'): sc['pre_client']()             # W760: a step timed to the client's start (after the server's)
    clients = sc.get('clients') or [(0.0, sc['argv'], sc.get('env'))]
    res = [None] * len(clients)
    def go(i, delay, argv, env, opt=None):     # opt: per-client {'kind': 'stock' (a foreign client), 'stall_stdout'}
        opt = opt or {}
        time.sleep(delay)
        env2 = dict(env or {})
        k = opt.get('kind', kind)
        if k == 'ours': env2.update(sc.get('env_ours') or {})
        res[i] = run_client(box, k, opt.get('tool', sc.get('tool', 'omci_pipe')), argv, env2, sc.get('tmo', 8.0),
                            sc.get('path_opt', False), sc.get('close_stdout', False), opt.get('stall_stdout', False),
                            opt.get('slow_stdout', False))
    th = [threading.Thread(target=go, args=(i,) + tuple(c)) for i, c in enumerate(clients)]  # (delay, argv, env[, opt])
    for t in th: t.start()
    for t in th: t.join()
    time.sleep(0.2)
    stop_server(srv, sc.get('srv_grace', 0.5))
    try: onu = open('/tmp/onu_calls').read().splitlines()
    except OSError: onu = []
    ev = srv_events()
    return {'clients': res, 'srv': ev, 'reqs': [e['data'] for e in ev if e['ev'] == 'cmd_eof'],
            'epipe': sum(1 for e in ev if e['ev'] == 'EPIPE'), 'pipe': pipe_listing(), 'onu': onu,
            'injected': os.path.exists('/tmp/injected')}


# ---------------------------------------------------------------------------------------------- scenario table
def big_reply(nchunks, gap_ms):
    steps = []
    for i in range(nchunks):
        steps.append('w:' + (f'row {i:04d} ' + 'x' * 4086)[:4095] + '\\n')
        if gap_ms: steps.append(f's:{gap_ms}')
    return ';'.join(steps)


def big_expect(nchunks):
    return b''.join(((f'row {i:04d} ' + 'x' * 4086)[:4095] + '\n').encode() for i in range(nchunks))


def write_file(path, data):
    def f():
        with open(path, 'w') as fh: fh.write(data)
    return f


def mk_stale_cmd():
    os.makedirs('/tmp/pipe', exist_ok=True)
    open('/tmp/pipe/omci_0_cmd', 'w').write('mr\n')
    os.mkfifo('/tmp/pipe/omci_0_ack', 0o755)


def mk_fifos():
    os.makedirs('/tmp/pipe', exist_ok=True)
    for n in ('cmd', 'ack'): os.mkfifo(f'/tmp/pipe/omci_0_{n}', 0o755)


def mk_stale_ack():
    os.makedirs('/tmp/pipe', exist_ok=True)
    open('/tmp/pipe/omci_0_ack', 'w').write('stale\n')


def c0(sc):   # first client result
    return sc['clients'][0]


SC = []
def S(id, title, rel, **k):
    k.update(id=id, title=title, rel=rel); SC.append(k)

E0 = b'errorcode=0\n'
S('S01', 'normal reply', 'SAME', argv=['md'], srv=[],
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == E0 and r['reqs'] == ['md\n'])
S('S02', 'pipe number + multi-arg join (echo server)', 'SAME', argv=['0', 'meadg', '131', '0', '1'], srv=['--echo'],
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == b'reply-to:meadg 131 0 1\nmore-for:meadg 131 0 1\n')
S('S03', 'reply > 4 KiB: 18 x 4 KiB chunks (72 KiB > the 64 KiB FIFO), 20 ms gaps', 'SAME', argv=['mda'],
  srv=['--reply', big_reply(18, 20)], ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == big_expect(18))
S('S04', 'reply > 4 KiB in one 5 KiB write', 'SAME', argv=['md'], srv=['--reply', 'w:' + 'A' * 5000 + '\\n'],
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == b'A' * 5000 + b'\n')
S('S05', 'slow reply: 150 ms gap inside the reply (R4)', 'FIXED', argv=['md'],
  srv=['--reply', 'w:part1\\n;s:150;w:part2\\n'],
  stock=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == b'part1\n' and r['epipe'] >= 1,
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == b'part1\npart2\n' and r['epipe'] == 0)
S('S06', 'server opens ack only after 3.5 s (first-byte timeout)', 'SAME', argv=['md'], srv=['--ack-delay', '3500'],
  srv_grace=1.5,
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['out'] == b''
  and c0(r)['err'] == b'Error: Timeout waiting for response (pipe 0)\n' and 2.8 < c0(r)['dt'] < 4.5,
  same_err=True)
S('S07', 'orphaned server (R3): A times out, server then blocks in open(ack); B arrives at 3.3 s', 'FIXED',
  clients=[(0.0, ['cmdA'], None), (3.3, ['cmdB'], None)], srv=['--echo', '--sessions', '2', '--ack-delays', '3500,0'],
  tmo=6.0, srv_grace=0.5,
  stock=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 124 and r['reqs'] == ['cmdA\n'],
  ours=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 0
  and r['clients'][1]['out'] == b'reply-to:cmdB\nmore-for:cmdB\n' and r['reqs'] == ['cmdA\n', 'cmdB\n'])
S('S08', 'no server, FIFOs exist (R1)', 'FIXED', argv=['md'], pre=mk_fifos, tmo=4.5,
  stock=lambda r: c0(r)['rc'] == 124,
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['err'] == b'Error opening CMD pipe: No such device or address\n'
  and 2.8 < c0(r)['dt'] < 4.4)
S('S09', 'no /tmp/pipe at all: fails at once, as stock', 'SAME', argv=['md'],
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['err'] == b'Error opening CMD pipe: No such file or directory\n'
  and r['pipe'] is None and c0(r)['dt'] < 1.0, same_err=True)
S('S10', '/tmp/pipe exists, no FIFO: stock CREATES a regular file (R2)', 'FIXED', argv=['md'],
  pre=lambda: os.makedirs('/tmp/pipe'), env_ours={'OMCI_PIPE_TIMEOUT_MS': '1000'},
  stock=lambda r: c0(r)['rc'] == 1 and c0(r)['err'] == b'Error opening ACK pipe: No such file or directory\n'
  and r['pipe'] == ['omci_0_cmd|REG'],
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['err'] == b'Error opening CMD pipe: No such file or directory\n'
  and r['pipe'] == [] and 0.9 < c0(r)['dt'] < 2.5)
S('S11', 'stale REGULAR cmd file + server: stock gets the reply to the stale command (R2)', 'FIXED', argv=['md'],
  pre=mk_stale_cmd, srv=['--echo'],
  stock=lambda r: c0(r)['rc'] == 0 and b'reply-to:mr' in c0(r)['out'],
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['out'] == b'' and b'is not a FIFO' in c0(r)['err']
  and open('/tmp/pipe/omci_0_cmd').read() == 'mr\n')
S('S12', 'stale REGULAR ack file + server', 'FIXED', argv=['md'], pre=mk_stale_ack, srv=[],
  stock=lambda r: c0(r)['rc'] == 0,
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['out'] == b'' and c0(r)['err'].startswith(b'Error opening ACK pipe: ')
  and b'is not a FIFO' in c0(r)['err'] and r['reqs'] == [])
S('S13', 'two concurrent callers, overlapping the server read (R6)', 'FIXED',
  clients=[(0.0, ['cmd1'], None), (0.05, ['cmd2'], None)], srv=['--echo', '--sessions', '2', '--read-delay', '200'],
  soft_stock=True,
  stock=lambda r: r['reqs'][:1] == ['cmd1\ncmd2\n'] and b'' in (r['clients'][0]['out'], r['clients'][1]['out']),
  ours=lambda r: all(c['rc'] == 0 for c in r['clients'])
  and r['clients'][0]['out'] == b'reply-to:cmd1\nmore-for:cmd1\n'
  and r['clients'][1]['out'] == b'reply-to:cmd2\nmore-for:cmd2\n' and r['reqs'] == ['cmd1\n', 'cmd2\n'])
# TASKS #632 N2.3 (W821): caller 1 gives up (a 300-ms first-byte budget, ours only) while the server sleeps with cmd open,
# its request still queued in cmd and the lock released; caller 2 must not write into the same FIFO before the server has
# read caller 1's request (stock: the T9b merge — caller 1 here keeps stock's 3 s, so it is the R6 case with caller 1 alive)
S('S27', 'a caller that gave up leaves its request unread in cmd: the next caller waits instead of merging (SPEC §1.6)',
  'FIXED', clients=[(0.0, ['cmd1'], {'OMCI_PIPE_TIMEOUT_MS': '300'}), (0.6, ['cmd2'], None)],
  srv=['--echo', '--sessions', '2', '--read-delay', '1200'], soft_stock=True,
  stock=lambda r: r['reqs'][:1] == ['cmd1\ncmd2\n'],
  ours=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 0
  and r['clients'][1]['out'] == b'reply-to:cmd2\nmore-for:cmd2\n' and r['reqs'] == ['cmd1\n', 'cmd2\n'])
S('S14', 'newline injection: omci_pipe md $\'x\\nmr\' (R7)', 'FIXED', argv=['md', 'x\nmr'], srv=['--echo'],
  stock=lambda r: r['reqs'] == ['md x\nmr\n'],
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['out'] == b'' and b'newline' in c0(r)['err'] and r['reqs'] == [])
S('S15', 'long command: rmr + 5000 B (R8)', 'FIXED', argv=['rmr', 'a' * 5000], srv=[],
  stock=lambda r: len(r['reqs']) == 1 and len(r['reqs'][0]) == 4095 and not r['reqs'][0].endswith('\n'),
  ours=lambda r: c0(r)['rc'] == 0 and r['reqs'] == ['rmr ' + 'a' * 5000 + '\n'])
S('S16', 'command over the server buffer: 70000 B', 'FIXED', argv=['rmr', 'b' * 70000], srv=[],
  stock=lambda r: len(r['reqs']) == 1 and len(r['reqs'][0]) == 4095,
  ours=lambda r: c0(r)['rc'] == 1 and b'too long' in c0(r)['err'] and r['reqs'] == [])
S('S17', 'no arguments (T11): empty reply', 'SAME', argv=[], srv=[],
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == b'' and c0(r)['err'] == b'', same_err=True)
S('S18', 'OMCI_PIPE_TIMEOUT_MS=5000 with the 3.5 s ack (ours only: the env knob)', 'FIXED', argv=['md'],
  env={'OMCI_PIPE_TIMEOUT_MS': '5000'}, srv=['--ack-delay', '3500'], srv_grace=1.5,
  stock=lambda r: c0(r)['rc'] == 1,
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == E0)
S('S19', 'stdout closed by the reader (| head): server must not see EPIPE (R10)', 'FIXED', argv=['md'],
  srv=['--reply', 'w:part1\\n;s:50;w:part2\\n'], close_stdout=True, soft_stock=True,
  stock=lambda r: True,
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['err'] == b'' and r['epipe'] == 0 and r['reqs'] == ['md\n'])
S('S20', 'pipe 1 (omcid serves only pipe 0): nothing may be created', 'FIXED', argv=['1', 'md'],
  pre=lambda: os.makedirs('/tmp/pipe'), env_ours={'OMCI_PIPE_TIMEOUT_MS': '500'},
  stock=lambda r: c0(r)['rc'] == 1 and r['pipe'] == ['omci_1_cmd|REG'],
  ours=lambda r: c0(r)['rc'] == 1 and r['pipe'] == [])
S('S21', 'orphan whose stale reply takes 3.2 s: the drain outlasts the connect budget (R3)', 'FIXED',
  clients=[(0.0, ['cmdA'], None), (3.3, ['cmdB'], None)],
  srv=['--sessions', '2', '--ack-delays', '3500,0', '--reply', 'w:r1\\n;s:3200;w:r2\\n'], tmo=9.0, srv_grace=0.5,
  stock=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 124 and r['reqs'] == ['cmdA\n'],
  ours=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 0 and r['clients'][1]['out'] == b'r1\nr2\n'
  and r['reqs'] == ['cmdA\n', 'cmdB\n'])
S('S25', 'S21 with a 20 ms gap before the freed server re-opens cmd: B waits for it (TASKS #516)', 'FIXED',
  clients=[(0.0, ['cmdA'], None), (3.3, ['cmdB'], None)],
  srv=['--sessions', '2', '--ack-delays', '3500,0', '--reply', 'w:r1\\n;s:3200;w:r2\\n', '--reopen-delay', '20'], tmo=9.0,
  srv_grace=0.5,
  stock=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 124 and r['reqs'] == ['cmdA\n'],
  ours=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 0 and r['clients'][1]['out'] == b'r1\nr2\n'
  and r['reqs'] == ['cmdA\n', 'cmdB\n'])
S('S26', 'S21 with a 600 ms re-open gap (a loaded unit): still inside the 1 s post-drain wait (TASKS #516)', 'FIXED',
  clients=[(0.0, ['cmdA'], None), (3.3, ['cmdB'], None)],
  srv=['--sessions', '2', '--ack-delays', '3500,0', '--reply', 'w:r1\\n;s:3200;w:r2\\n', '--reopen-delay', '600'], tmo=9.0,
  srv_grace=0.5,
  stock=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 124 and r['reqs'] == ['cmdA\n'],
  ours=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][1]['rc'] == 0 and r['clients'][1]['out'] == b'r1\nr2\n'
  and r['reqs'] == ['cmdA\n', 'cmdB\n'])
S('S22', 'stdout stalled (a pipe nobody reads) on a 100 KiB reply; B at 0.5 s; TOTAL 2 s (W489 F-06)', 'FIXED',
  clients=[(0.0, ['mda'], {'OMCI_PIPE_TOTAL_MS': '2000'}, {'stall_stdout': True}),
           (0.5, ['md'], {'OMCI_PIPE_TOTAL_MS': '2000'})],
  srv=['--sessions', '2', '--reply', ';'.join(['w:' + 'x' * 99 + '\\n'] * 1024)], tmo=8.0, srv_grace=1.0, soft_stock=True,
  stock=lambda r: r['clients'][0]['rc'] == 124,
  ours=lambda r: r['clients'][0]['rc'] == 1 and r['clients'][0]['dt'] < 4.0
  and r['clients'][0]['err'] == b'Error writing reply: Connection timed out\n'
  and r['clients'][1]['rc'] == 0 and r['clients'][1]['out'] == (b'x' * 99 + b'\n') * 1024 and r['clients'][1]['dt'] < 1.5
  and r['reqs'] == ['mda\n', 'md\n'])
S('S24', 'slow stdout (1 KiB / 100 ms) on a 100 KiB reply, TOTAL 2 s: no write() may block past the deadline (F-06)',
  'FIXED', clients=[(0.0, ['mda'], {'OMCI_PIPE_TOTAL_MS': '2000'}, {'slow_stdout': True})],
  srv=['--reply', ';'.join(['w:' + 'x' * 99 + '\\n'] * 1024)], tmo=20.0, srv_grace=1.0, soft_stock=True,
  stock=lambda r: True,
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['dt'] < 3.8 and c0(r)['err'] == b'Error writing reply: Connection timed out\n'
  and r['epipe'] == 0 and r['reqs'] == ['mda\n'])
S('S23', 'foreign stock client F whose server waits 400 ms before open(ack); ours C at 150 ms (W489 F-08)', 'FIXED',
  clients=[(0.0, ['cmdF'], None, {'kind': 'stock'}), (0.15, ['cmdC'], None)],
  srv=['--echo', '--sessions', '2', '--ack-delays', '400,0'], tmo=8.0, needs_stock=True,
  stock=lambda r: r['clients'][0]['out'] == b'reply-to:cmdF\nmore-for:cmdF\n',
  ours=lambda r: r['clients'][0]['rc'] == 0 and r['clients'][0]['out'] == b'reply-to:cmdF\nmore-for:cmdF\n'
  and r['clients'][1]['rc'] == 0 and r['clients'][1]['out'] == b'reply-to:cmdC\nmore-for:cmdC\n'
  and r['reqs'] == ['cmdF\n', 'cmdC\n'])
# (W914: B01-B08, omci_pipe --batch against the per-call form, RETIRED with the batch mode — see RETIRED)
S('B09', 'ocal_pipe has no batch mode: `ocal_pipe --batch M` is an unknown option (W855: it was sent as a request)', 'NEW',
  tool='ocal_pipe', argv=['--batch', 'M'], srv=['--name', 'ocal', '--echo'],
  ours=lambda r: c0(r)['rc'] == 2 and b"unknown option '--batch'" in c0(r)['err'] and r['reqs'] == [])
# W855: --help / -h is the client's usage on stdout (rc 0), never a request (r659: `omci_pipe --help` sent "--help" to
# omcid); any other first word starting with '-' is a usage error naming it (rc 2); nothing is sent in either case
for _n, (_t, _srv) in enumerate((('omci_pipe', ['--echo']), ('ocal_pipe', ['--name', 'ocal', '--echo']))):
    for _k, _h in enumerate(('--help', '-h')):
        S('S%02d' % (28 + 3 * _n + _k), '%s %s: the usage on stdout, rc 0, nothing sent' % (_t, _h), 'NEW', tool=_t, argv=[_h],
          srv=_srv, ours=lambda r, _t=_t: c0(r)['rc'] == 0 and c0(r)['out'].startswith(b'usage: ' + _t.encode())
          and c0(r)['err'] == b'' and r['reqs'] == [])
    S('S%02d' % (30 + 3 * _n), '%s --bogus: rc 2 naming it, nothing sent' % _t, 'NEW', tool=_t, argv=['--bogus', 'x'], srv=_srv,
      ours=lambda r: c0(r)['rc'] == 2 and b"unknown option '--bogus'" in c0(r)['err'] and c0(r)['out'] == b''
      and r['reqs'] == [])
# ---- TASKS #632 step 3 (W830): the W760 MIB-quiet gate is GONE. Every request is sent as it comes, whatever MIB reset a file,
# the stats page or this client saw — as stock2's client always did (SAME where stock has the form).
# The gate's scenarios G01-G16 / G10b are RETIRED below with their verdict; these guard that no refusal comes back.
RESET_FRAME = ['31', '02', '4f', '0a', '00', '02', '00', '00'] + ['00'] * 32     # the OLT's MIB reset as W758's bench sends it
def mono_s(): return int(time.monotonic())
def mk_reset(age):
    def f():
        with open('/tmp/last_mib_reset', 'w') as fh: fh.write('%d\n' % (mono_s() - age))
    return f
def both(*fs):
    def f():
        for x in fs: x()
    return f
RETIRED = {
    # PROCESS 13: a retired scenario keeps its verdict here; `--only` naming one prints it and runs nothing (rc 3)
    **{g: "TASKS #632 step 3 (W830, 2026-10-20): the W760 MIB-quiet gate this scenario proved was REMOVED from pipe_client.c. "
          "It existed because the VENDOR omcid corrupted its heap when a MIB request ran during its MIB-reset handler (W758/W759); "
          "OUR omcid serves this pipe and its OMCI messages in ONE thread, one request at a time (api_xdiff A3 race, gate off, "
          "pipe md / meadg in flight across 100 MIB resets per session: no torn reply, no stall, the daemon up). N01-N03 (and N04 until W832) guard "
          "that no refusal returns."
       for g in ('G01', 'G02', 'G03', 'G04', 'G05', 'G06', 'G07', 'G08', 'G09', 'G10', 'G10b', 'G11', 'G12', 'G13', 'G14',
                 'G15', 'G16')},
    **{b: "W914 (TASKS #658 D3, 2026-10-25): omci_pipe's --batch mode (W714 P5) is GONE. Its one consumer, model.uc's "
          "run_batch, left the unit with #658 W910 (the model reads omcid's API), and since omcid's FIFO pipe went (omcid has ONE "
          "transport, its ubus method `cli`) a batch saves no process: each request is one ubus call either way. `--batch` is "
          "an unknown option now (omci_pipe_fe.py: rc 2, nothing sent)."
       for b in ('B01', 'B02', 'B03', 'B04', 'B05', 'B06', 'B07', 'B08', 'N03')},
    'N04': "TASKS #632 W832 (2026-10-21): lib_hook's stats page is GONE from the image — OUR omcid counts its OMCI messages in "
           "its own memory and publishes omci_stats.json; nothing writes /var/run/omci-ng/stats any more, so a client gating on "
           "it could not come back without its producer. N04 wrote that page (a new MIB reset counted on it) and showed the "
           "client sends anyway; N01-N02 keep guarding the input a gate could still read (/tmp/last_mib_reset). "
           "fake_srv.py's `c:` step (it counted on that page) went with it.",
}
S('N01', 'no gate: a MIB reset 0 s ago (/tmp/last_mib_reset) -> md is sent and answered, as stock', 'SAME',
  argv=['md'], pre=mk_reset(0), srv=[],
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == E0 and r['reqs'] == ['md\n'] and c0(r)['err'] == b'')
S('N02', 'no gate: an `rmr` MIB reset through this client, then md and meadg at once -> all three sent in order; no '
  '/tmp/omci_mib_gate written', 'NEW', srv=['--echo', '--sessions', '3'],
  clients=[(0.0, ['rmr'] + RESET_FRAME, None), (0.3, ['md'], None), (0.6, ['meadg', '2', '0', '1'], None)],
  ours=lambda r: all(c['rc'] == 0 for c in r['clients'])
  and r['reqs'] == ['rmr ' + ' '.join(RESET_FRAME) + '\n', 'md\n', 'meadg 2 0 1\n'] and not os.path.exists('/tmp/omci_mib_gate'))
# (W914: N03, the gate's absence in a batch, RETIRED with the batch mode)
# ---- ocal_pipe
S('O01', 'ocal_pipe 1 normal', 'SAME', tool='ocal_pipe', argv=['1', 'help'], srv=['--name', 'ocal', '--num', '1'],
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == E0 and r['reqs'] == ['help\n'])
S('O02', 'ocal: 3.5 s gap inside the reply', 'FIXED', tool='ocal_pipe', argv=['x'],
  srv=['--name', 'ocal', '--reply', 'w:part1\\n;s:3500;w:part2\\n'], tmo=8.0,
  stock=lambda r: c0(r)['rc'] == 1 and c0(r)['out'] == b'part1\n'
  and c0(r)['err'] == b'Error: Timeout waiting for OCAL response (pipe 0)\n',
  ours=lambda r: c0(r)['rc'] == 0 and c0(r)['out'] == b'part1\npart2\n' and r['epipe'] == 0)
S('O03', 'ocal: first-byte timeout', 'SAME', tool='ocal_pipe', argv=['x'], srv=['--name', 'ocal', '--ack-delay', '3500'],
  srv_grace=1.5, ours=lambda r: c0(r)['rc'] == 1 and c0(r)['err'] == b'Error: Timeout waiting for OCAL response (pipe 0)\n',
  same_err=True)
S('O04', 'ocal: no server (OCAL_PIPE_TIMEOUT_MS=500 for ours)', 'FIXED', tool='ocal_pipe', argv=['x'],
  pre=lambda: [os.makedirs('/tmp/pipe')] + [os.mkfifo(f'/tmp/pipe/ocal_0_{n}') for n in ('cmd', 'ack')],
  env_ours={'OCAL_PIPE_TIMEOUT_MS': '500'}, tmo=3.5,
  stock=lambda r: c0(r)['rc'] == 124,
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['dt'] < 2.0
  and c0(r)['err'] == b'Error opening CMD pipe: No such device or address\n')
S('O05', 'ocal: ack opened at once, first byte after 3.5 s: ocal must not meet EPIPE (W489 F-07, R10)', 'FIXED',
  tool='ocal_pipe', argv=['slowcmd'], srv=['--name', 'ocal', '--reply', 's:3500;w:late-output\\n'], tmo=8.0,
  srv_grace=2.0,
  stock=lambda r: c0(r)['rc'] == 1 and r['epipe'] >= 1,
  ours=lambda r: c0(r)['rc'] == 1 and c0(r)['err'] == b'Error: Timeout waiting for OCAL response (pipe 0)\n'
  and 2.8 < c0(r)['dt'] < 4.0 and r['epipe'] == 0 and any(e['ev'] == 'wrote' for e in r['srv']))



def sort_lines(b):
    return sorted(b.splitlines(True))


def main_inner(a):
    box = Sandbox(a.scratch, a.kind, a.root_name)
    if not box.mount(): return 2
    only = set(a.only.split(',')) if a.only else None
    out = {}
    have_stock_elf = os.path.isfile('/opt/lantiq/bin/omci_pipe')
    for sc in SC:
        if only and sc['id'] not in only: continue
        if sc['rel'] == 'NEW' and a.kind == 'stock':    # ours only
            continue
        if sc.get('needs_stock') and not have_stock_elf:
            print(sc['id'], a.kind, 'SKIPPED (needs the stock2 ELF as a foreign client)', flush=True); continue
        r = scenario(box, a.kind, sc)
        pred = sc.get(a.kind) if a.kind == 'ours' or not sc['rel'].startswith('SAME') else None
        r['pred'] = None if pred is None else bool(pred(r))     # evaluated HERE: some read the namespace's /tmp
        out[sc['id']] = rawify(r)
        print(sc['id'], a.kind, 'pred', r['pred'], flush=True)
    json.dump(out, open(os.path.join(a.scratch, f'results_{a.root_name or a.kind}.json'), 'w'), indent=1)
    return 0


def report(res, have_stock, sb):
    fails, warns, rows = 0, 0, []
    for sc in SC:
        if sc['id'] not in res['ours']: continue
        r_ou, r_st = res['ours'][sc['id']], (res['stock'].get(sc['id']) if have_stock else None)
        notes = []
        ok_ours = r_ou['pred']
        if not ok_ours: notes.append('OURS FAILS its expectation')
        ok_rel = None
        if r_st is not None:
            if sc['rel'].startswith('SAME'):
                cs, co = r_st['clients'], r_ou['clients']
                same_rc = [c['rc'] for c in cs] == [c['rc'] for c in co]
                if sc['rel'] == 'SAME*':        # stock's own echo lines are stdio-buffered: compare as a multiset
                    same_out = [sort_lines(c['out']) for c in cs] == [sort_lines(c['out']) for c in co]
                    if [c['out'] for c in cs] != [c['out'] for c in co]:
                        notes.append('stdout ORDER differs: stock prints its own "ploam ds:" echo at exit (stdio buffer)')
                else:
                    same_out = [c['out'] for c in cs] == [c['out'] for c in co]
                same_err = (not sc.get('same_err')) or [c['err'] for c in cs] == [c['err'] for c in co]
                same_req = r_st['reqs'] == r_ou['reqs'] or sc['id'] == 'S17'
                same_onu = r_st['onu'] == r_ou['onu']
                ok_rel = same_rc and same_out and same_err and same_req and same_onu
                if not ok_rel:
                    notes.append(f'NOT SAME rc={same_rc} out={same_out} err={same_err} req={same_req} onu={same_onu}')
            else:
                ok_rel = r_st['pred']
                if not ok_rel:
                    notes.append('stock did NOT reproduce the documented defect' + (' (soft)' if sc.get('soft_stock') else ''))
        hard_fail = (not ok_ours) or (ok_rel is False and not sc.get('soft_stock'))
        fails += hard_fail
        warns += (ok_rel is False and bool(sc.get('soft_stock')))
        v = 'FAIL' if hard_fail else ('WARN' if ok_rel is False else 'PASS')
        rows.append({'id': sc['id'], 'title': sc['title'], 'rel': sc['rel'], 'verdict': v, 'notes': notes,
                     'stock': summarize(r_st), 'ours': summarize(r_ou)})
        print(f"{sc['id']:4s} {v:4s} {sc['rel']:5s} {sc['title']}")
        print(f"      stock: {rows[-1]['stock']}")
        print(f"      ours : {rows[-1]['ours']}")
        for n in notes: print(f'      note : {n}')
    json.dump(rows, open(os.path.join(sb, 'results.json'), 'w'), indent=1)
    print(f"pipes_test: {len(rows)} scenarios, {fails} FAIL, {warns} WARN, stock half "
          f"{'RUN' if have_stock else 'SKIPPED (no stock2 rootfs: ours checked against expected values only)'}")
    return 1 if fails else 0


def summarize(r):
    if r is None: return 'n/a'
    parts = []
    for c in r['clients']:
        o = c['out']
        os_ = repr(o[:40])[1:-1] + (f'...(+{len(o) - 40}B)' if len(o) > 40 else '')
        e = c['err'].strip().replace('\n', ' / ')
        parts.append(f"rc={c['rc']} t={c['dt']}s out='{os_}'" + (f" err='{e[:90]}'" if e else ''))
    s = ' | '.join(parts)
    s += f" ; srv_reqs={[q if len(q) < 50 else q[:30] + f'...({len(q)}B)' for q in r['reqs']]}"
    if r['epipe']: s += f" EPIPE={r['epipe']}"
    if r['pipe'] is not None and any('REG' in p for p in r['pipe']): s += f" pipe_dir={r['pipe']}"
    if r['onu']: s += f" onu={r['onu']}"
    if r['injected']: s += ' INJECTED-FILE-CREATED'
    return s


def rawify(r):
    if r is None: return None
    d = dict(r)
    d['clients'] = [{'rc': c['rc'], 'dt': c['dt'], 'out': c['out'].decode('latin1'), 'err': c['err'].decode('latin1')} for c in r['clients']]
    return d


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin'); ap.add_argument('--omci-fifo'); ap.add_argument('--scratch', required=True); ap.add_argument('--stock2')
    ap.add_argument('--only'); ap.add_argument('--keep', action='store_true')
    ap.add_argument('--inner', action='store_true'); ap.add_argument('--kind', choices=('stock', 'ours'))
    ap.add_argument('--root-name')
    a = ap.parse_args()
    sys.exit(main_inner(a) if a.inner else outer(a))
