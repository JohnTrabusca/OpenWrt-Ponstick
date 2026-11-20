#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""fake_srv.py — a MODEL of lib_cli's pipe thread (tPipe_N, libcli.so.1.0.0 @0x4338-0x45b2, decoded in
port_scoping/omci_utils/SPEC_PIPES.md §1.2). Derived from W468's pipe_harness/fake_srv.py (same options), plus:
  * the `n < 1 -> MSecSleep(50); continue` arm: an EMPTY request (writer closed without writing) is NOT a session —
    the real thread never opens ack for it (W468's copy opened ack and blocked, which lib_cli does not do);
  * --srv-log events carry the session index; SIGTERM ends the model cleanly.

loop: open(cmd, O_RDONLY) blocking -> read to EOF (<= 64000 B) -> close -> [empty: sleep 50 ms, loop] ->
      open(ack, O_WRONLY) blocking -> reply steps -> close.
Options: --name/--num (FIFO names), --sessions N (non-empty requests served, then exit), --reply 'w:<text>;s:<ms>;...'
(unicode escapes allowed), --echo (reply 'reply-to:<line>' + 30 ms + 'more-for:<line>' + 30 ms per request line),
--ack-delay ms / --ack-delays a,b,.. (between request EOF and opening ack), reply steps for the OLT's MIB reset arriving
while omcid serves a CLI request (the W760 gate they fed is gone since TASKS #632 step 3; N03 shows nothing stops): 'r:<age s>' writes /tmp/last_mib_reset = int(CLOCK_MONOTONIC s) - age (omci_ngd's file),
(TASKS #632 W832: the `c:<n>` step, which counted a MIB reset on lib_hook's stats page, is gone with the page and pipes_test
N04), 'g:0' logs {ev: 'gate_file', exists} for /tmp/omci_mib_gate, --read-delay ms (after cmd open, before
reading: makes overlapping writers merge, SPEC §1.6), --reopen-delay ms (after closing ack, before re-opening cmd: the
thread descheduled on a busy CPU, TASKS #516), --no-ack (read, never open ack), --log path (JSON lines).
LIMITS: a model of the decoded thread with the HOST kernel's FIFO semantics; it is not omcid and runs no command.
"""
import argparse, json, os, signal, sys, time

signal.signal(signal.SIGPIPE, signal.SIG_IGN)    # omcid: signal(SIGPIPE, SIG_IGN) in main @0x4034a8
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
ap = argparse.ArgumentParser()
ap.add_argument('--name', default='omci'); ap.add_argument('--num', type=int, default=0)
ap.add_argument('--sessions', type=int, default=1)
ap.add_argument('--no-ack', action='store_true')
ap.add_argument('--ack-delay', type=int, default=0)
ap.add_argument('--ack-delays', default='')
ap.add_argument('--reply', default='w:errorcode=0\\n')
ap.add_argument('--echo', action='store_true')
ap.add_argument('--read-delay', type=int, default=0)
ap.add_argument('--reopen-delay', type=int, default=0)
ap.add_argument('--log', default='/tmp/srv.log')
ap.add_argument('--dir', default='/tmp/pipe')
a = ap.parse_args()
os.makedirs(a.dir, exist_ok=True)
cmd = f'{a.dir}/{a.name}_{a.num}_cmd'; ack = f'{a.dir}/{a.name}_{a.num}_ack'
for p in (cmd, ack):
    try: os.mkfifo(p, 0o777)
    except FileExistsError: pass                 # IFXOS_PipeCreate tolerates EEXIST and does not unlink (R2)
T0 = time.monotonic()
log = open(a.log, 'a')
def L(**k):
    k['t'] = round(time.monotonic() - T0, 4); log.write(json.dumps(k) + '\n'); log.flush()
steps = []
for s in a.reply.split(';'):
    k, v = s.split(':', 1)
    steps.append((k, v.encode().decode('unicode_escape').encode('latin1') if k == 'w' else int(v)))
dl = [int(x) for x in a.ack_delays.split(',')] if a.ack_delays else []
n = 0
L(ev='ready')
while n < a.sessions:
    fd = os.open(cmd, os.O_RDONLY); L(ev='cmd_open', s=n)
    if a.read_delay: time.sleep(a.read_delay / 1000)
    buf = b''
    while len(buf) < 64000:
        b = os.read(fd, 64000 - len(buf))
        if not b: break
        buf += b
    os.close(fd)
    if not buf:                                  # lib_cli: n < 1 -> MSecSleep(50); continue (no ack session)
        L(ev='cmd_empty', s=n); time.sleep(0.05); continue
    L(ev='cmd_eof', s=n, data=buf.decode('latin1'))
    if a.no_ack:
        L(ev='no_ack_hang'); time.sleep(3600)
    ad = dl[n] if n < len(dl) else a.ack_delay
    if ad: time.sleep(ad / 1000)
    fd = os.open(ack, os.O_WRONLY); L(ev='ack_open', s=n)
    ss = []
    if a.echo:
        for line in buf.decode('latin1').split('\n'):
            if line: ss += [('w', ('reply-to:' + line + '\n').encode('latin1')), ('s', 30),
                            ('w', ('more-for:' + line + '\n').encode('latin1')), ('s', 30)]
    elif any(buf.decode('latin1').split('\n')):
        ss = steps
    else:                                        # "\n" only: strtok_r finds no line, nothing runs, ack just closes
        ss = []
    for k, v in ss:
        if k == 's': time.sleep(v / 1000)
        elif k == 'r':
            with open('/tmp/last_mib_reset.tmp', 'w') as fh: fh.write('%d\n' % (int(time.monotonic()) - v))
            os.rename('/tmp/last_mib_reset.tmp', '/tmp/last_mib_reset'); L(ev='mib_reset_file', s=n)
        elif k == 'g':
            L(ev='gate_file', s=n, exists=os.path.exists('/tmp/omci_mib_gate'))
        else:
            try:
                off = 0
                while off < len(v): off += os.write(fd, v[off:])
                L(ev='wrote', s=n, n=len(v))
            except BrokenPipeError:
                L(ev='EPIPE', s=n, n=len(v))
    os.close(fd); L(ev='ack_closed', s=n)
    n += 1
    if a.reopen_delay and n < a.sessions: time.sleep(a.reopen_delay / 1000)
L(ev='done')
