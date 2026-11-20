# SPDX-License-Identifier: GPL-2.0-only
"""cases/omci_simulate.py - the vendor `omci_simulate` log-replay tool (TASKS #589, W790), a self-registering module.

omci_simulate has NO GPON ioctls: it drives the RUNNING omcid's command line — the vendor's over the lib_cli FIFO pair
/var/pipe/omci_0_{cmd,ack} (= /tmp/pipe/..., stock2's /var -> tmp); OURS, since W914 (TASKS #658 D3: omcid has ONE transport),
through omcid's ubus method `cli` (`/bin/ubus -t S call omcid cli {"line": …}`). So - inverting the usock pattern (server in
chroot, client on host) - here the CLIENT (the vendor ELF / our applet) runs in the chroot and a HOST-side FAKE OMCID (a model of
lib_cli's tPipe_0 thread, SPEC_PIPES.md §1.2) serves those FIFOs; OUR chroot's /bin/ubus is a bridge onto the same FIFOs
(src/pipes/test/ubus_fifo_bridge.c: the line written verbatim, the reply printed as the image's ubus CLI prints it), so both
clients' requests land on the one recorded axis. The PRIMARY axis is the exact byte stream the server received across all sessions:
it is what proves full-frame replay (the whole frame, not the 40-token cut omci_simulate_sh makes), the errorcode=-15
retry (the frame request repeated), the msg_num_get drain (the poll repeated to zero) and the ats restore-on-every-exit
(the trailing `action_timeout_set <saved>` that the vendor emits only on the clean path).

Controls:
  - determinism (vendor vs vendor): the normal scenario twice, all six axes identical.
  - argv (vendor vs vendor): -h / --version / no-arg stdout+rc, no server needed.
  - mutant (--our-omci_simulate-mut_noretry drops the -15 retry): MUST diverge on the -15 scenario -> the suite bites.
  - OURS vs vendor, standard traffic: full-frame (extended >40-token frame), the -15 retry, the drain-to-zero - every
    axis identical.
  - THE FIX, each an EXPECT with a DEVIATIONS §G row: on a drain that errors (the queue GROWS) and on a SIGTERM mid-drain,
    OURS restores the action timeout (a trailing `action_timeout_set <saved>` request) where the vendor leaves it at 10000.
"""
import os, shutil, signal, subprocess, threading, time


# ----------------------------------------------------------------------------- the host-side fake omcid (lib_cli model)
class Policy:
    """Replies keyed on the request's command word, with per-scenario state. atg carries the saved timeout; rmr can
    answer errorcode=-15 the first `rmr_fail15` times (the retry); mng walks `mng_seq`, then returns `mng_default`."""
    def __init__(self, atg_timeout=5000, rmr_fail15=0, mng_seq=(), mng_default=0):
        self.atg_timeout = atg_timeout
        self.rmr_fail15 = rmr_fail15
        self.mng_seq = list(mng_seq)
        self.mng_default = mng_default
        self.rmr_seen = 0
        self.mng_i = 0

    def reply(self, req):
        s = req.strip()
        word = s.split(None, 1)[0] if s else b""
        if word == b"action_timeout_get":
            return b"errorcode=0 action_timeout=%d\n" % self.atg_timeout
        if word == b"action_timeout_set":
            return b"errorcode=0\n"
        if word == b"msg_num_get":
            n = self.mng_seq[self.mng_i] if self.mng_i < len(self.mng_seq) else self.mng_default
            self.mng_i += 1
            return b"errorcode=0 num=%d\n" % n
        if word == b"raw_message_recv":
            self.rmr_seen += 1
            if self.rmr_seen <= self.rmr_fail15:
                return b"errorcode=-15\n"
            return b"errorcode=0\n"
        return b"errorcode=0\n"      # an unknown verb still gets a benign reply (the applet only parses errorcode)


class FakeOmcid:
    """A thread serving /tmp/pipe/omci_0_{cmd,ack} as lib_cli's tPipe_0 does: open(cmd,RDONLY) blocking -> read to EOF
    -> close -> [empty: loop] -> open(ack,WRONLY) blocking -> write the policy reply -> close. Every received request is
    appended VERBATIM to `recfile` (the PRIMARY axis). stop() unblocks whichever open the thread is parked in."""
    def __init__(self, cmd, ack, policy, recfile):
        self.cmd, self.ack, self.policy, self.recfile = cmd, ack, policy, recfile
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._t.start()

    def _run(self):
        rec = open(self.recfile, "ab", buffering=0)
        while not self._stop.is_set():
            try:
                fd = os.open(self.cmd, os.O_RDONLY)          # blocks until a writer appears
            except OSError:
                break
            if self._stop.is_set():
                os.close(fd)
                break
            buf = b""
            while len(buf) < 64000:
                b = os.read(fd, 64000 - len(buf))
                if not b:
                    break
                buf += b
            os.close(fd)
            if not buf:                                      # writer closed without data (or the stop unblocker)
                continue
            rec.write(buf)
            reply = self.policy.reply(buf)
            try:
                afd = os.open(self.ack, os.O_WRONLY)         # blocks until the client opens ack for reading
            except OSError:
                continue
            try:
                off = 0
                while off < len(reply):
                    off += os.write(afd, reply[off:])
            except BrokenPipeError:
                pass
            os.close(afd)
        rec.close()

    def stop(self):
        self._stop.set()
        # unblock a thread parked in open(cmd,RDONLY): briefly become a writer. And one parked in open(ack,WRONLY)
        # (a client that died mid-session): briefly become a reader. The client has exited by now, so neither is a race.
        for path, flag in ((self.cmd, os.O_WRONLY), (self.ack, os.O_RDONLY)):
            try:
                fd = os.open(path, flag | os.O_NONBLOCK)
                os.close(fd)
            except OSError:
                pass
        self._t.join(timeout=5)


# ----------------------------------------------------------------------------- one run (vendor or ours) ----------------
def _prep(tree, log_text):
    """create /tmp/pipe + the FIFOs, the stock2 /var -> tmp symlink (the vendor opens /var/pipe/...), the log file."""
    tree.reset_out()
    pipedir = tree.p("tmp/pipe")
    os.makedirs(pipedir, exist_ok=True)
    var = tree.p("var")
    if not os.path.lexists(var):
        os.symlink("tmp", var)                               # stock2: /var -> /tmp, so /var/pipe == /tmp/pipe
    cmd, ack = os.path.join(pipedir, "omci_0_cmd"), os.path.join(pipedir, "omci_0_ack")
    for p in (cmd, ack):
        if not os.path.exists(p):
            os.mkfifo(p, 0o666)
    open(tree.p("log"), "wb").write(log_text)
    rec = tree.p("out/acklog")
    open(rec, "wb").close()
    return cmd, ack, rec


def run_sim(tree, elf_rel, log_text, policy, argv_extra=("/log",), signal_after=None, timeout=60):
    """run the client (elf_rel) under qemu in the chroot while the host fake omcid serves the FIFOs; return the axes.
    signal_after != None: SIGTERM the client that many seconds in (the mid-run interruption test)."""
    cmd, ack, rec = _prep(tree, log_text)
    srv = FakeOmcid(cmd, ack, policy, rec)
    srv.start()
    argv = ["/" + elf_rel] + list(argv_extra)
    pr = box_popen(tree, argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        if signal_after is not None:
            time.sleep(signal_after)
            try:
                os.killpg(pr.pid, signal.SIGTERM)            # the whole group: unshare -> chroot -> qemu -> the applet
            except ProcessLookupError:
                pass
        out, err = pr.communicate(timeout=timeout)
        rc = pr.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pr.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = pr.communicate()
        rc = None
    finally:
        srv.stop()
    return tree.axes(out, err, rc, "out/acklog")


def run_vendor(a, build, workroot, tag, log_text, policy, **kw):
    t = Tree(a, build, os.path.join(workroot, tag))
    t.put_vendor("omci_simulate", "omci_simulate", inject=False)   # same path name both sides -> argv[0] matches
    return run_sim(t, "omci_simulate", log_text, policy, **kw)


def put_bridge(a, t):
    """W914: OUR applet calls omcid's `cli` through /bin/ubus — the bridge onto the fake server's FIFOs"""
    br = getattr(a, "our_omci_simulate_ubus_bridge", "") or ""
    if not br or not os.path.isfile(br):
        broken("--our-omci_simulate-ubus_bridge (build/mips/omci_simulate_ubus_bridge) is required with --our-omci_simulate")
    shutil.copyfile(br, t.p("bin/ubus"))
    os.chmod(t.p("bin/ubus"), 0o755)
    # the capture of a child opens /dev/null for its stdin (lib/proc): no device node can be made in the user namespace, so a
    # REGULAR empty file (reads are EOF), as omcid_exec_diff's chroot has; the files axis reads tmp/ and out/ only
    open(t.p("dev/null"), "w").close()


def run_our(a, build, workroot, tag, our_elf, log_text, policy, **kw):
    t = Tree(a, build, os.path.join(workroot, tag))
    shutil.copyfile(our_elf, t.p("omci_simulate"))                 # our static applet needs no chroot libs
    os.chmod(t.p("omci_simulate"), 0o755)
    put_bridge(a, t)
    return run_sim(t, "omci_simulate", log_text, policy, **kw)


# ----------------------------------------------------------------------------- scenarios -------------------------------
# A baseline 48-byte frame (8 hdr + 32 content, as a log line's field 8 onward) and an EXTENDED frame of > 40 space
# tokens (dev id 0x0b): omci_simulate_sh would cut the extended one at 40, the vendor and ours send it WHOLE. Message
# type byte (field 3 of the frame) is 0x48 (Set) on class 0x0101 (257) - NOT a class-2 action-15 MIB reset, so the
# pipe client's MIB-quiet gate classes it PASS and writes no gate file (the files axis stays empty on both sides).
_LOG_BASE = (b"ploam ds: ranging done\n"
             b"rx|b3dd|48|0a|0101|0001|01|01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f 10\n")
_EXT = b" ".join(b"%02x" % (i & 0xff) for i in range(44))          # 44 tokens > the 40-token cut
_LOG_EXT = b"rx|b3dd|48|0b|0101|0001|01|" + _EXT + b"\n"
_LOG_NONE = b"this is not an rx line\nploam ds: nothing here\n"     # straight to the drain


def _assert_sane(prefix, ax):
    """both sides must actually have talked to the server (atg + ats), or the probe did not run (VACUOUS != pass)."""
    ok = (b"action_timeout_get" in ax["primary"] and b"action_timeout_set 10000" in ax["primary"])
    return check(prefix + ".server_saw_bracket", ok, "primary=%r" % ax["primary"][:160])


# ----------------------------------------------------------------------------- controls (vendor-only) ------------------
def control_determinism(a, build, workroot):
    print("== omci_simulate determinism (vendor vs vendor, all six axes identical)")
    axv1 = run_vendor(a, build, workroot, "det1", _LOG_BASE, Policy(mng_seq=[2, 1, 0]))
    axv2 = run_vendor(a, build, workroot, "det2", _LOG_BASE, Policy(mng_seq=[2, 1, 0]))
    if not _assert_sane("omci_simulate.determinism", axv1):
        return
    cmp = compare_axes(axv1, axv2)
    report_cmp("det", cmp)
    check("omci_simulate.determinism.all_axes_identical", all_equal(cmp))


def control_argv(a, build, workroot):
    print("== omci_simulate argv (vendor vs vendor: -h, --version, no-arg) need no server")
    for tag, argv in (("h", ["-h"]), ("v", ["--version"]), ("none", [])):
        t1 = Tree(a, build, os.path.join(workroot, "argv_%s_1" % tag))
        t1.put_vendor("omci_simulate", "omci_simulate", inject=False)
        t2 = Tree(a, build, os.path.join(workroot, "argv_%s_2" % tag))
        t2.put_vendor("omci_simulate", "omci_simulate", inject=False)
        rc1, o1, e1 = run_chroot(t1, ["/omci_simulate"] + argv)
        rc2, o2, e2 = run_chroot(t2, ["/omci_simulate"] + argv)
        check("omci_simulate.argv.%s.deterministic" % tag, (rc1, o1, e1) == (rc2, o2, e2),
              "rc=%s/%s out=%r/%r" % (rc1, rc2, o1[:80], o2[:80]))
        check("omci_simulate.argv.%s.rc255" % tag, rc1 == 255, "rc=%s (vendor returns -1 for usage/version)" % rc1)
        if tag == "none":
            check("omci_simulate.argv.none.usage_text",
                  b"Usage: /omci_simulate [FILE]" in o1 and b"Forward RX OMCI messages" in o1,
                  "no-arg usage text: %r" % o1[:120])


def control_argv_ours(a, build, workroot, our):
    # W855 (DEVIATIONS §G "omci_simulate command line"): the help and the version exit 0 (the vendor: 255, as an error);
    # no FILE is a usage error on stderr, rc 2 (the vendor: the usage on stdout, 255); an unknown option is named, rc 2 (the
    # vendor tried to open it as the input file). The texts themselves are the vendor's.
    print("== omci_simulate OURS argv (W855): -h / --version rc 0 on stdout; no FILE and --bogus rc 2 on stderr")
    for tag, argv, rc_want, on_out, named in (("h", ["-h"], 0, True, None), ("help", ["--help"], 0, True, None),
                                              ("v", ["--version"], 0, True, None), ("none", [], 2, False, None),
                                              ("bogus", ["--bogus"], 2, False, b"'--bogus'")):
        t = Tree(a, build, os.path.join(workroot, "argv_ours_%s" % tag))
        shutil.copyfile(our, t.p("omci_simulate"))
        os.chmod(t.p("omci_simulate"), 0o755)
        rc, o, e = run_chroot(t, ["/omci_simulate"] + argv)
        ok = rc == rc_want and (bool(o) and not e if on_out else (not o and b"Usage:" in e)) and (named is None or named in e)
        check("omci_simulate.ours.argv.%s.w855" % tag, ok, "rc=%s out=%r err=%r" % (rc, o[:80], e[:120]))


# ----------------------------------------------------------------------------- OURS vs vendor --------------------------
def control_ours_fullframe(a, build, workroot, our):
    print("== omci_simulate OURS vs vendor: EXTENDED (>40-token) frame replayed WHOLE + drain to zero, every axis")
    pol = lambda: Policy(mng_seq=[3, 2, 1, 0])
    axv = run_vendor(a, build, workroot, "ff_v", _LOG_EXT, pol())
    axo = run_our(a, build, workroot, "ff_o", our, _LOG_EXT, pol())
    if not _assert_sane("omci_simulate.fullframe", axo):
        return
    # the whole extended frame reached the server (the 44th token, which a 40-token cut would drop)
    check("omci_simulate.fullframe.whole_frame_sent", _EXT in axo["primary"],
          "the extended frame was not sent whole: %r" % axo["primary"][:200])
    check("omci_simulate.fullframe.drained", axo["primary"].count(b"msg_num_get") == 4 and b"." in axo["stdout"],
          "primary=%r stdout=%r" % (axo["primary"][:200], axo["stdout"][:80]))
    check("omci_simulate.fullframe.restored", axo["primary"].rstrip().endswith(b"action_timeout_set 5000"),
          "ours did not restore the saved timeout: %r" % axo["primary"][-80:])
    cmp = compare_axes(axv, axo)
    report_cmp("ff", cmp)
    check("omci_simulate.fullframe.all_axes_identical", all_equal(cmp),
          "OURS diverges from the vendor on a clean full-frame replay (no fix is exercised here)")


def control_ours_retry15(a, build, workroot, our):
    print("== omci_simulate OURS vs vendor: the errorcode=-15 retry (3 rejects then accept) + drain, every axis")
    pol = lambda: Policy(rmr_fail15=3, mng_seq=[1, 0])
    axv = run_vendor(a, build, workroot, "r15_v", _LOG_BASE, pol())
    axo = run_our(a, build, workroot, "r15_o", our, _LOG_BASE, pol())
    if not _assert_sane("omci_simulate.retry15", axo):
        return
    check("omci_simulate.retry15.resent_4x", axo["primary"].count(b"raw_message_recv") == 4,
          "the frame was not retried 4x on -15: count=%d" % axo["primary"].count(b"raw_message_recv"))
    cmp = compare_axes(axv, axo)
    report_cmp("r15", cmp)
    check("omci_simulate.retry15.all_axes_identical", all_equal(cmp),
          "OURS diverges from the vendor on the -15 retry (no fix is exercised here)")


# ----------------------------------------------------------------------------- THE ADDITION (W908) -------------------
# omci_simulate_sh's one addition (Wake's, SPEC_PIPES §2.3) moved here when that applet left omng (TASKS #658 D3): a `ploam ds|`
# line runs `/usr/sbin/onu ploamdi 0x<word> …` (the vendor path before TASKS #657 D1) then `onu ploamsg`. The box's onu is the logging /bin/sh stub (shstub.c:
# argv after argv0 into /out/stublog, the `stub` axis). The vendor ignores the line: every other axis must match.
_LOG_PLOAM = (b"ploam ds|01 02 03\n"
              b"rx|b3dd|48|0a|0101|0001|01|01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f 10\n"
              b"ploam ds|0a\t0b 0c 0d 0e 0f 10 11 12 13 14 15 16 17\n")
_PLOAM_STUB = (b"[ploamdi][0x01][0x02][0x03]\n[ploamsg]\n"
               b"[ploamdi][0x0a][0x0b][0x0c][0x0d][0x0e][0x0f][0x10][0x11][0x12][0x13][0x14][0x15][0x16]\n[ploamsg]\n")


def _onu_stub(t):
    # TASKS #657 D1: ours runs onu at its OpenWrt-layout path (omng_paths.h OMNG_BIN_ONU, /usr/sbin/onu); the vendor's own
    # calls (none on this line: it ignores it) would use the vendor path — the stub is at both, the stub log is argv-only
    for d in ("usr/sbin", "opt/lantiq/bin"):
        os.makedirs(t.p(d), exist_ok=True)
        shutil.copyfile(t.p("bin/sh"), t.p(d + "/onu"))
        os.chmod(t.p(d + "/onu"), 0o755)


def control_ours_ploam(a, build, workroot, our):
    print("== omci_simulate OURS: `ploam ds|` lines -> onu ploamdi 0x.. + onu ploamsg (omci_simulate_sh's addition, W908)")
    tv = Tree(a, build, os.path.join(workroot, "ploam_v"))
    tv.put_vendor("omci_simulate", "omci_simulate", inject=False)
    _onu_stub(tv)
    axv = run_sim(tv, "omci_simulate", _LOG_PLOAM, Policy(mng_seq=[1, 0]))
    to = Tree(a, build, os.path.join(workroot, "ploam_o"))
    shutil.copyfile(our, to.p("omci_simulate"))
    os.chmod(to.p("omci_simulate"), 0o755)
    put_bridge(a, to)
    _onu_stub(to)
    axo = run_sim(to, "omci_simulate", _LOG_PLOAM, Policy(mng_seq=[1, 0]))
    if not _assert_sane("omci_simulate.ploam", axo):
        return
    check("omci_simulate.ploam.vendor_ignores", axv["stub"] == b"", "the vendor ran something: %r" % axv["stub"][:120])
    check("omci_simulate.ploam.EXPECT_ours_injects", axo["stub"] == _PLOAM_STUB,
          "the onu runs: %r (want %r) — field 2, cut at its 12th space, a tab a separator" % (axo["stub"], _PLOAM_STUB))
    cmp = compare_axes(axv, axo)
    report_cmp("ploam", cmp)
    check("omci_simulate.ploam.other_axes_match", all(cmp[k][0] for k in cmp if k != "stub"),
          "only the stub axis (the onu runs) may differ on a log with `ploam ds|` lines")


# ----------------------------------------------------------------------------- THE FIX (EXPECT divergences) -----------
def control_fix_drain_grows(a, build, workroot, our):
    # FIX, exit path "the queue GROWS": the vendor prints "...; don't set action timeout to the original value" and
    # leaves ats at 10000; OURS restores it. ONLY the primary (ours has the trailing restore) and stderr (the truthful
    # wording) may differ; stdout/rc/files match. DEVIATIONS §G row omci_simulate ats-restore.
    print("== omci_simulate FIX (drain error: queue grows 2 -> 5): OURS restores ats, the vendor does not")
    pol = lambda: Policy(mng_seq=[2, 5])
    axv = run_vendor(a, build, workroot, "grow_v", _LOG_NONE, pol())
    axo = run_our(a, build, workroot, "grow_o", our, _LOG_NONE, pol())
    if not _assert_sane("omci_simulate.fix_grows", axo):
        return
    check("omci_simulate.fix_grows.vendor_left_it", not axv["primary"].rstrip().endswith(b"action_timeout_set 5000"),
          "the vendor unexpectedly restored: %r" % axv["primary"][-80:])
    check("omci_simulate.fix_grows.EXPECT_ours_restored", axo["primary"].rstrip().endswith(b"action_timeout_set 5000"),
          "OURS must restore the saved timeout on a drain error: %r" % axo["primary"][-80:])
    cmp = compare_axes(axv, axo)
    report_cmp("grow", cmp)
    check("omci_simulate.fix_grows.EXPECT_primary_differs", not cmp["primary"][0],
          "the restore request must make the primary differ")
    check("omci_simulate.fix_grows.other_axes_match",
          cmp["stdout"][0] and cmp["rc"][0] and cmp["files"][0],
          "only primary and stderr may differ on the drain-error fix")


def control_fix_signal(a, build, workroot, our):
    # FIX, exit path "a signal mid-drain": the vendor installs no handler and dies on SIGTERM (no restore); OURS catches
    # it, restores ats and exits. The queue never drains (mng pinned at 9), so both dot until the signal ~2 s in.
    print("== omci_simulate FIX (SIGTERM mid-drain): OURS restores ats before exiting, the vendor is killed")
    axv = run_vendor(a, build, workroot, "sig_v", _LOG_NONE, Policy(mng_default=9), signal_after=2.0)
    axo = run_our(a, build, workroot, "sig_o", our, _LOG_NONE, Policy(mng_default=9), signal_after=2.0)
    if not _assert_sane("omci_simulate.fix_signal", axo):
        return
    check("omci_simulate.fix_signal.vendor_left_it", not axv["primary"].rstrip().endswith(b"action_timeout_set 5000"),
          "the vendor unexpectedly restored after a signal: %r" % axv["primary"][-80:])
    check("omci_simulate.fix_signal.EXPECT_ours_restored", axo["primary"].rstrip().endswith(b"action_timeout_set 5000"),
          "OURS must restore the saved timeout on a signal: %r" % axo["primary"][-80:])


# ----------------------------------------------------------------------------- the mutant (MUST be caught) ------------
def control_mutant(a, build, workroot, mut):
    print("== omci_simulate MUTANT (drops the -15 retry): MUST diverge from the vendor on the -15 scenario")
    pol = lambda: Policy(rmr_fail15=3, mng_seq=[1, 0])
    axv = run_vendor(a, build, workroot, "mut_v", _LOG_BASE, pol())
    axm = run_our(a, build, workroot, "mut_m", mut, _LOG_BASE, pol())
    cmp = compare_axes(axv, axm)
    report_cmp("mut", cmp)
    check("omci_simulate.mutant.caught", not all_equal(cmp),
          "the no-retry mutant did NOT diverge from the vendor -> the suite would not bite")
    check("omci_simulate.mutant.on_primary", not cmp["primary"][0],
          "expected the frame-request count to differ (mutant sends it once, the vendor four times)")


OUR_BINS = [
    ("--our-omci_simulate", "OUR omci_simulate applet (static build/mips/omci_simulate_test): the our-vs-vendor controls"),
    ("--our-omci_simulate-mut_noretry",
     "the mutant that drops the -15 retry (build/mips/omci_simulate_test_mut_noretry)"),
    ("--our-omci_simulate-ubus_bridge",
     "W914: OUR chroot's /bin/ubus, omcid's `cli` method onto the fake FIFO server (build/mips/omci_simulate_ubus_bridge)"),
]


def run(a, build, workroot):
    control_determinism(a, build, workroot)
    control_argv(a, build, workroot)
    if a.our_omci_simulate:
        if not os.path.isfile(a.our_omci_simulate):
            broken("--our-omci_simulate is not a file: %s" % a.our_omci_simulate)
        our = os.path.realpath(a.our_omci_simulate)
        control_argv_ours(a, build, workroot, our)
        control_ours_fullframe(a, build, workroot, our)
        control_ours_retry15(a, build, workroot, our)
        control_ours_ploam(a, build, workroot, our)
        control_fix_drain_grows(a, build, workroot, our)
        control_fix_signal(a, build, workroot, our)
    if a.our_omci_simulate_mut_noretry:
        if not os.path.isfile(a.our_omci_simulate_mut_noretry):
            broken("--our-omci_simulate-mut_noretry is not a file: %s" % a.our_omci_simulate_mut_noretry)
        control_mutant(a, build, workroot, os.path.realpath(a.our_omci_simulate_mut_noretry))


def register(h):
    h.add_tool("omci_simulate", 40, "omci_simulate", OUR_BINS, run)
