# SPDX-License-Identifier: GPL-2.0-only
"""cases/_top_common.py - the shared "top" machinery otop.py and gtop.py reuse (W761 §5/§6/§12.5).

NOT a tool module (no register()): the auto-discovery loader imports it and injects CORE_API into its globals (so the
bare-name calls below resolve to the core helpers), but it registers no tool. otop.py / gtop.py do `from _top_common
import place_top, run_top_case, run_toptool_controls` and each passes its OWN spec (OTOP_SPEC / GTOP_SPEC).

The two "top" tools over OUR shared batch engine (src/top). This covers the PROC-file groups (every gtop script caller:
falcon.sh `gtop -b -g 'GPE VLAN'`/`'GPE FID assignment'`, vlan_injector `gtop -b -g 'GPE DS GEM port'`), the argv parser,
-h and -v. Each proc case is argv + the /proc/driver/<dev>/<proc> fixture(s) its group reads.

A proc group's output is "Page: <name>\n" + the proc file truncated to its last '\n'. gtop opens /dev/onu0 and issues
FIO_GPE_CAPABILITY_GET at open (ALWAYS, even -h/-v) + FIO_GPE_SCE_STATUS_GET per group; otop opens /dev/optic0 and
issues NO GPON ioctl on any ported path. So gtop cases MUST record an ioctl (strong broken-probe guard); otop cases
record none and are compared on stdout/stderr/rc/files only (its primary/ioctl axis is empty on both sides).
"""
import os, shutil, pty, select, time, fcntl, termios, struct, re

# shared proc-file fixtures (two line shapes: with and without a trailing newline on the last line)
_PROC_A = b"HDR col0;col1;col2;col3;col4\nr0;10;20;30;40\nr1;11;21;31;41\nr2;12;22;32;42\n"
_PROC_B = b"line without trailing newline is dropped by the vendor line reader\nkept;1;2\ntail-no-nl"


# W917: the vendor's proc reader keeps at most 25,000 lines and replaces the 25,000th by "... more data available"; a NUL
# ends the parse. 37-byte lines put 25,001 of them (925 KB) past the 512 KiB buffer ours had until W917.
def _proc_lines(n):
    return b"".join(b"L%05d;" % i + b"p" * 30 + b"\n" for i in range(n))


_PROC_CAP_LO, _PROC_CAP_EQ, _PROC_CAP_HI = _proc_lines(24999), _proc_lines(25000), _proc_lines(25001)
_PROC_NUL = b"before;1\nnul\x00inside;2\nafter;3\n"                 # -> "before;1\n" only
_PROC_LONG = b"head;1\n" + b"w" * 70000 + b"\ntail;2\n"             # one line longer than ours' 64 KiB window
CAP_CASES = [("cap_24999", _PROC_CAP_LO), ("cap_25000", _PROC_CAP_EQ), ("cap_25001", _PROC_CAP_HI),
             ("nul_stops", _PROC_NUL), ("long_line", _PROC_LONG)]


def place_top(a, build, workroot, tag, prog, our_elf=None):
    """a tree with the (shimmed vendor OR our static) top tool at the fixed path "/<prog>" (so basename(argv[0]) ==
    "<prog>" matches byte-for-byte on both sides). Vendor side gets the fakedev shim injected (harmless for otop)."""
    t = Tree(a, build, os.path.join(workroot, tag))
    if our_elf:
        shutil.copyfile(our_elf, t.p(prog))
        os.chmod(t.p(prog), 0o755)
    else:
        t.put_vendor(prog, prog, inject=True)
    return t


def run_top_case(tree, prog, dev, argv, files):
    d = tree.p("proc/driver/" + dev)
    for n in os.listdir(d):                      # a fresh proc dir per case
        fp = os.path.join(d, n)
        if os.path.isfile(fp):
            os.remove(fp)
    for name, data in files.items():
        open(os.path.join(d, name), "wb").write(data)
    tree.reset_out()
    tree.set_mode("fixed")
    rc, out, err = run_chroot(tree, ["/" + prog] + argv)
    return tree.axes(out, err, rc, "out/ioctl.log")


def control_determinism_top(a, build, workroot, prog, spec):
    print("== %s determinism (vendor vs vendor, every proc-group / -h / -v / invalid-option case, all six axes)" % prog)
    t1 = place_top(a, build, workroot, prog + "_det1", prog)
    t2 = place_top(a, build, workroot, prog + "_det2", prog)
    for name, argv, files in spec["cases"]:
        ax1 = run_top_case(t1, prog, spec["dev"], argv, files)
        ax2 = run_top_case(t2, prog, spec["dev"], argv, files)
        if spec["must_record"] and not ioctl_evidence(ax1):
            broken("%s+shim recorded no ioctls for %r (fakedev injection failed? stderr %r)"
                   % (prog, name, ax1["stderr"][:160]))
        cmp = compare_axes(ax1, ax2)
        if not all_equal(cmp):
            report_cmp("det." + name, cmp)
        check("%s.determinism.%s" % (prog, name), all_equal(cmp))


# W855 (DEVIATIONS §G "top tools command line"): ours reads its options BEFORE it opens the device (the vendor opened it first —
# gtop's CAPABILITY ioctl even for -h / -v — so `otop --help` needed a driver), and a usage error names its argument and exits
# 2 with the usage on stderr (the vendor: "Invalid value for option 'g'", rc 0). Per case: the axes that may differ, and the
# property ours must show instead (help / version: no ioctl; usage errors: rc 2, the value named on stderr, no ioctl).
# 2026-10-23: -v and -h's first line name omci-utils-ng's build (src/common/omng_build.h) — the vendor's "%s V7.5.1.0 (compiled
# on Mar 21 2022 …)" is true of its binary only; the rest of -h's stdout stays the vendor's byte for byte (version_line_ok)
W855_TOP = {"help_h": ("primary", "stdout"), "version_v": ("primary", "stdout"),
            "bad_g": ("primary", "stderr", "rc"), "bad_d": ("primary", "stderr", "rc"),
            # -r (a remote device): the vendor's main switch had no case for it — it exited 0 doing nothing (gtop after its
            # CAPABILITY ioctl); ours says it is not supported, rc 2
            "r_noop": ("primary", "stdout", "stderr", "rc")}
W855_TOP_NAMED = {"bad_g": None, "bad_d": b"'0'", "r_noop": b"'-r'"}   # bad_g: the group the case passes, from its argv


def version_line_ok(prog, vendor_out, our_out):
    """ours' first line names omci-utils-ng's build and no vendor version; every later line is the vendor's, byte for byte"""
    v, o = vendor_out.split(b"\n", 1), our_out.split(b"\n", 1)
    return (o[0].startswith(prog.encode() + b", part of omci-utils-ng") and b"7.5.1" not in o[0]
            and b"compiled on" not in o[0] and v[1:] == o[1:])


def control_our_top(a, build, workroot, prog, spec, our):
    print("== %s OURS vs vendor (the musl batch applet behaves like the shipped ELF, every axis, every case but the W855 "
          "command-line ones)" % prog)
    tv = place_top(a, build, workroot, prog + "_v", prog)
    to = place_top(a, build, workroot, prog + "_o", prog, our_elf=our)
    for name, argv, files in spec["cases"]:
        axv = run_top_case(tv, prog, spec["dev"], argv, files)
        axo = run_top_case(to, prog, spec["dev"], argv, files)
        may = W855_TOP.get(name, ())
        if spec["must_record"] and name not in W855_TOP:
            if not check("%s.ours.%s.records_ioctl" % (prog, name), ioctl_evidence(axo),
                         "ours recorded no ioctl (stderr %r)" % axo["stderr"][:160]):
                continue
        cmp = compare_axes(axv, axo)
        same = all(eq for k, (eq, _) in cmp.items() if k not in may)
        if not same:
            report_cmp("ours." + name, cmp)
        check("%s.ours.%s" % (prog, name), same,
              "OUR %s applet diverges from the vendor on case %r" % (prog, name))
        if name in ("help_h", "version_v"):
            check("%s.ours.%s.w855_no_ioctl" % (prog, name), not ioctl_evidence(axo),
                  "ours touched the driver for %r: %r" % (name, axo["primary"][:160]))
            check("%s.ours.%s.version_line" % (prog, name), version_line_ok(prog, axv["stdout"], axo["stdout"]),
                  "vendor %r / ours %r" % (axv["stdout"][:120], axo["stdout"][:120]))
        elif may:
            want = W855_TOP_NAMED.get(name) or ("'%s'" % argv[argv.index("-g") + 1]).encode()
            check("%s.ours.%s.w855_usage_error" % (prog, name),
                  axo["rc"] == 2 and want in axo["stderr"] and b"Usage:" in axo["stderr"] and not ioctl_evidence(axo),
                  "ours rc %r stderr %r stream %r" % (axo["rc"], axo["stderr"][:200], axo["primary"][:120]))


def control_top_mutant(a, build, workroot, prog, spec, mut):
    # W761 §11.5: gtop's mutant drops the per-group header ioctl (the IOCTL-STREAM axis must diverge); otop's drops
    # the space in "Page: " (the STDOUT axis must diverge). Either way the suite MUST catch it, on a proc-group case.
    print("== %s MUTANT: the suite MUST catch it" % prog)
    name, argv, files = spec["cases"][0]          # a proc-group dump case
    tv = place_top(a, build, workroot, prog + "_mut_v", prog)
    tm = place_top(a, build, workroot, prog + "_mut_m", prog, our_elf=mut)
    axv = run_top_case(tv, prog, spec["dev"], argv, files)
    axm = run_top_case(tm, prog, spec["dev"], argv, files)
    cmp = compare_axes(axv, axm)
    report_cmp("mut", cmp)
    check("%s.mutant.caught" % prog, not all_equal(cmp),
          "the %s mutant did NOT diverge from the vendor -> the suite would not bite" % prog)
    axis = "primary" if prog == "gtop" else "stdout"
    check("%s.mutant.on_%s" % (prog, axis), not cmp[axis][0],
          "the %s mutant must change the %s axis" % (prog, axis))


def run_toptool_controls(a, build, workroot, prog, spec, our, mut):
    control_determinism_top(a, build, workroot, prog, spec)
    if our:
        control_our_top(a, build, workroot, prog, spec, our)
    if mut:
        control_top_mutant(a, build, workroot, prog, spec, mut)


# ==================================================================================================================
# The INTERACTIVE tty UI harness (TASKS #589, W761 §12.5). A live refresh loop cannot be byte-diffed as a stream
# (CLAUDE.md: byte-equality of a timing loop is the wrong probe), so we factor ONE FRAME = the group's data rows (the
# -b-verified formatter) + the screen chrome, and prove, per tool:
#   (b) CHROME — the vendor ELF and OUR applet, each run under a real pty in the chroot, emit a byte-identical first
#       frame once the volatile Delay/progress status field is masked (and the raw status line is additionally shown
#       to equal). The Help page (no -g) is compared the same way.
#   (a) DATA REUSE — the frame's body rows equal the `-b -g <group>` body for that group (inherited byte-fidelity).
#   (c) TRANSITIONS — a scripted key sequence drives the right group switch (single-key and multi-char prefix) and a
#       clean quit (Ctrl-X). We drive BOTH binaries and assert they transition identically and both exit.
# This is a tool-specific pty driver (the gexdump_shim precedent); it does NOT touch the harness core / fakedev.c.
# The vendor reads its window size via libc (fakedev passes TIOCGWINSZ to the real syscall — not a device fd); OUR
# top_sim.c passes the same ioctl through, so both sides see the real pty's size.

def _top_pty_spawn(tree, prog, dev, argv, procfiles, rows, cols):
    """seed /proc/driver/<dev>/ with procfiles and start the (already placed) top tool on a fresh pty: (Popen, master fd)"""
    pdir = tree.p("proc/driver/" + dev)
    for n in os.listdir(pdir):
        fp = os.path.join(pdir, n)
        if os.path.isfile(fp):
            os.remove(fp)
    for n, d in (procfiles or {}).items():
        open(os.path.join(pdir, n), "wb").write(d)
    tree.reset_out()
    tree.set_mode("fixed")
    mfd, sfd = pty.openpty()
    fcntl.ioctl(sfd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    import subprocess
    p = box_popen(tree, ["/" + prog] + argv, stdin=sfd, stdout=sfd, stderr=subprocess.PIPE, close_fds=True,
                  start_new_session=False)
    os.close(sfd)
    return p, mfd


def _top_pty_run(tree, prog, dev, argv, keys, procfiles, rows=40, cols=120, total=5.0):
    """run the (already placed) top tool under a pty with a timed key script; return (output_bytes, rc, exited).
    keys = [(t_seconds, bytes), ...] sent at wall-clock offsets from start. procfiles seed /proc/driver/<dev>/.
    `exited` is NOT a timed verdict (the quit row is _top_quit_run's); the rows that use this read the output only."""
    p, mfd = _top_pty_spawn(tree, prog, dev, argv, procfiles, rows, cols)
    chunks = []
    t0 = time.time()
    ki = 0
    # Keys are scheduled relative to when the UI is LIVE (the first frame's footer appears), not process start:
    # the vendor sets cbreak only after a slow qemu startup + the CAPABILITY ioctl, and a key sent while the tty is
    # still in canonical mode sits unread in the line buffer (no newline) -> a flaky "did not quit". `live` is the
    # frame-seen timestamp; offsets in `keys` are measured from it.
    live = None
    seen = b""
    while time.time() - t0 < total + (0 if live else 6):
        r, _, _ = select.select([mfd], [], [], 0.1)
        if mfd in r:
            try:
                d = os.read(mfd, 65536)
            except OSError:
                break
            if not d:
                break
            chunks.append(d)
            if live is None:
                seen += d
                if b"Press ? or Ctrl-h for help" in seen:
                    live = time.time()
        if live is not None:
            while ki < len(keys) and time.time() - live >= keys[ki][0]:
                try:
                    os.write(mfd, keys[ki][1])
                except OSError:
                    pass
                ki += 1
            if time.time() - live >= total:
                break
        if p.poll() is not None:
            break
    # all scripted keys sent (or timed out): give the process a grace period to finish quitting, draining output.
    # qemu-mips startup/fetch latency varies with machine load, so an exit can lag the quit key by seconds.
    # W858: the master's EIO (the tool closed the slave) comes BEFORE the process can be reaped — it ends the READING,
    # never the wait (breaking out on it is what made `exited` race the exit).
    grace = time.time() + 4.0
    eof = False
    while p.poll() is None and time.time() < grace:
        if eof:
            time.sleep(0.02)
            continue
        r, _, _ = select.select([mfd], [], [], 0.2)
        if mfd in r:
            try:
                d = os.read(mfd, 65536)
            except OSError:
                eof = True
                continue
            if not d:
                eof = True
                continue
            chunks.append(d)
    exited = p.poll() is not None
    try:
        p.wait(timeout=2)
    except Exception:
        p.kill()
    try:
        os.close(mfd)
    except OSError:
        pass
    return b"".join(chunks), p.returncode, exited


_FOOTER = b"Press ? or Ctrl-h for help"
# W858: the quit row's two bounds — the values the old fixed-window driver applied, NOT widened: the first frame within
# 12 s of the start (_top_pty_run's `total + 6` before the UI is live, total=6.0) and the exit within 8 s of the Ctrl-X
# (the key at live+2.0, the loop to live+6.0, then the 4-s grace). QUIT_CAP only ends a wait the host keeps starving.
QUIT_FRAME_BOUND, QUIT_KEY_AT, QUIT_EXIT_BOUND, QUIT_CAP = 12.0, 2.0, 8.0, 90.0
_RANK = {"PASS": 0, "BROKEN": 1, "FAIL": 2}


def _worst(*vs):
    return max(vs, key=lambda v: _RANK[v])


def _top_quit_run(tree, prog, dev, argv, procfiles, key=b"\x18", rows=40, cols=120):
    """W858: the Ctrl-X quit as a TIMED row judged by tools/host_starve.py's rule. Two waits, each ended by the EVENT,
    not by a window: the first frame (the footer), then — key sent QUIT_KEY_AT s after it — the tool's EXIT.
    WHAT "EXIT" IS: the tool's main thread (qemu-user runs the guest's one thread as the process leader) is gone or a
    zombie. NOT the pty's EIO (it raced the reap: the old row's flake in both directions) and NOT the reap itself —
    qemu's RCU helper thread must still be scheduled to die before wait4 returns, a second wait IN SEQUENCE that a
    starved host stretches (measured: 11.4 s on the leader + 11.4 s on the helper under SCHED_IDLE). The reap is then
    awaited without a verdict (rc is read from it; a reap that never comes is a BROKEN PROBE, not the tool's).
    Each wait is measured on the wall clock and again with the run-queue wait of the main thread taken off (it is
    the whole chain from the key to its exit); a wait goes on past its bound while the corrected time is within it or
    the thread is being starved RIGHT NOW (run_delay is credited only when a waiting thread next gets a CPU, so a
    thread still waiting reads no wait yet: seen instead as 'R' with no CPU time since the previous pass), to QUIT_CAP.
      within the bound on the wall clock                  -> PASS
      within it only with the run-queue wait taken off    -> BROKEN (host starved: the tool was not RUNNING)
      over it either way (a tool blocked in poll, ignoring the key, sleeps — 'S', no run-queue wait) -> FAIL
    The harness thread's own wait is not subtracted: it runs in parallel with the tool and only notices the event,
    50 ms per pass; it is in the detail for the numbers. Returns a dict: verdict, detail, out, rc, exited."""
    p, mfd = _top_pty_spawn(tree, prog, dev, argv, procfiles, rows, cols)
    lead = p.pid
    m = HS.Meter().add_tasks_fn("tool", lambda: [(lead, lead)]).add_thread("harness")
    chunks, st = [], {"eof": False, "seen": b""}

    def pump(dt):
        if st["eof"]:
            time.sleep(dt)
            return
        r, _, _ = select.select([mfd], [], [], dt)
        if mfd in r:
            try:
                d = os.read(mfd, 65536)
            except OSError:
                d = b""
            if not d:
                st["eof"] = True
                return
            chunks.append(d)
            if len(st["seen"]) < 1 << 20:
                st["seen"] += d

    def lead_state():
        """(state, cpu_ns) of the main thread; ("gone", None) once it is reaped"""
        try:
            with open("/proc/%d/task/%d/stat" % (lead, lead)) as f:
                state = f.read().rsplit(")", 1)[1].split()[0]
            with open("/proc/%d/task/%d/schedstat" % (lead, lead)) as f:
                return state, int(f.read().split()[0])
        except (OSError, IndexError, ValueError):
            return "gone", None

    def lead_exited():
        return p.poll() is not None or lead_state()[0] in ("Z", "X", "gone")

    def wait_for(done, s0, t0, bound):
        """pump until done(); returns (happened, elapsed_s, tool_wait_s, harness_wait_s, starving_at_the_end). The
        waits are re-read on EVERY pass and kept as a running max (an exited thread drops out of the next snap)."""
        w, wh, prev, stv = 0.0, 0.0, None, False
        while True:
            happened = done()
            el = time.time() - t0
            ws = m.waits(s0, m.snap())
            w, wh = max(w, ws.get("tool", 0.0) / 1000.0), max(wh, ws.get("harness", 0.0) / 1000.0)
            if happened:
                return True, el, w, wh, False
            state, cpu = lead_state()
            stv = state == "R" and prev is not None and cpu == prev
            prev = cpu
            if el > bound and ((el - w > bound and not stv) or el > QUIT_CAP):
                return False, el, w, wh, stv
            pump(0.05)

    def judge_wait(what, ok, el, w, wh, stv, bound):
        raw = ok and el <= bound
        # not seen: unmeasured (BROKEN) only when QUIT_CAP cut a wait the host was still starving
        corr = (el - w <= bound) if ok else (el > QUIT_CAP and (el - w <= bound or stv))
        return HS.verdict(raw, corr), "%s %s after %.2f s (run-queue wait %.2f s, harness %.2f s%s, bound %.1f s)" % (
            what, "seen" if ok else "NOT seen", el, w, wh, ", starved at the end" if stv else "", bound)

    try:
        t0, s0 = time.time(), m.snap()
        live, el, w, wh, stv = wait_for(lambda: _FOOTER in st["seen"] or lead_exited(), s0, t0, QUIT_FRAME_BOUND)
        live = live and _FOOTER in st["seen"]
        v1, d1 = judge_wait("first frame", live, el, w, wh, stv, QUIT_FRAME_BOUND)
        if not live:
            return {"verdict": v1, "detail": d1, "out": b"".join(chunks), "rc": p.poll(), "exited": lead_exited()}
        tl = time.time()
        while time.time() - tl < QUIT_KEY_AT and not lead_exited():
            pump(0.05)
        try:
            os.write(mfd, key)
        except OSError:
            pass
        tk, sk = time.time(), m.snap()
        ex, el, w, wh, stv = wait_for(lead_exited, sk, tk, QUIT_EXIT_BOUND)
        v2, d2 = judge_wait("exit after the key", ex, el, w, wh, stv, QUIT_EXIT_BOUND)
        verdict, detail = _worst(v1, v2), d1 + "; " + d2
        if ex:                                        # the reap: no verdict on its time; rc comes from it
            tr = time.time()
            while p.poll() is None and time.time() - tr < QUIT_CAP:
                pump(0.05)
            if p.poll() is None:
                verdict, detail = _worst(verdict, "BROKEN"), detail + "; NOT REAPED in %.0f s" % QUIT_CAP
            while not st["eof"]:                      # drain what the tool wrote before it exited
                r, _, _ = select.select([mfd], [], [], 0.2)
                if mfd not in r:
                    break
                pump(0)
        return {"verdict": verdict, "detail": detail, "out": b"".join(chunks), "rc": p.poll(), "exited": ex}
    finally:
        if p.poll() is None:
            p.kill()
        try:
            p.wait(timeout=10)
        except Exception:
            pass
        try:
            os.close(mfd)
        except OSError:
            pass


_CSI_OPEN = re.compile(rb"\x1b(\[[0-9;?]*)?$")


def _after_status(out):
    """what a tool wrote after its last status line (the bytes it leaves the terminal with on quit)"""
    ms = list(_STATUS_RE.finditer(out))
    return out[ms[-1].end():] if ms else out


def _quit_rows(prog, tv, to, tm, dev, pg_key, pg_files):
    """W858: the quit rows. Vendor and ours must both quit on Ctrl-X (ours with rc 0) — a timed row (_top_quit_run);
    ours must leave the terminal restored: the cursor shown and no escape sequence cut short at the end of its output;
    and the no-quit mutant (when built) must FAIL the same row — at any load."""
    rv = _top_quit_run(tv, prog, dev, ["-g", pg_key], pg_files)
    ro = _top_quit_run(to, prog, dev, ["-g", pg_key], pg_files)
    rc_ok = (not ro["exited"]) or ro["rc"] in (0, None)     # None: not reaped — already a BROKEN PROBE above
    v = _worst(rv["verdict"], ro["verdict"], "PASS" if rc_ok else "FAIL")
    print("      quit timing: vendor %s %s | ours %s %s" % (rv["verdict"], rv["detail"], ro["verdict"], ro["detail"]))
    judge("%s.itop.quit_ctrlx_vendor_and_ours" % prog, v,
          "vendor: %s | ours: %s, rc=%s" % (rv["detail"], ro["detail"], ro["rc"]))
    if ro["exited"] and rv["exited"]:
        # what each leaves the terminal with: ours == the vendor's (the cursor shown, two new lines), and no escape
        # sequence cut short at its very end (W858: ours wrote an "ESC[0" cut to 9 bytes and no newline)
        tv_, to_ = _after_status(rv["out"]), _after_status(ro["out"])
        check("%s.itop.quit_restores_terminal" % prog, to_ == tv_ and not _CSI_OPEN.search(ro["out"]),
              "after the last status line: vendor %r ours %r" % (tv_[-40:], to_[-40:]))
    if tm is not None:
        rm = _top_quit_run(tm, prog, dev, ["-g", pg_key], pg_files)
        print("      quit timing: mutant %s %s" % (rm["verdict"], rm["detail"]))
        if rm["verdict"] == "BROKEN":
            judge("%s.itop.quit_mutant_caught" % prog, "BROKEN", rm["detail"])
        else:
            check("%s.itop.quit_mutant_caught" % prog, rm["verdict"] == "FAIL",
                  "the Ctrl-X-ignoring mutant must FAIL the quit row: %s %s" % (rm["verdict"], rm["detail"]))


_STATUS_RE = re.compile(rb"\x1b\[\d+;\d+H[^\x1b]*Delay:[^\x1b]*")


def _top_first_frame(buf):
    """the first full frame: from the initial ESC[?25l to just before the SECOND title (ESC[1;1H)."""
    i = buf.find(b"\x1b[?25l")
    i = i if i >= 0 else 0
    j = buf.find(b"\x1b[1;1H", i)
    k = buf.find(b"\x1b[1;1H", j + 1) if j >= 0 else -1
    return buf[i:k] if k >= 0 else buf[i:]


def _top_mask_status(fr):
    """mask the bottom status line (name...Delay...%): it carries the volatile elapsed-% and the wall-independent
    delay — everything else in the frame is deterministic chrome + data."""
    return _STATUS_RE.sub(b"<STATUS>", fr)


def _top_status_line(buf):
    m = _STATUS_RE.search(buf)
    return m.group(0) if m else b""


def _top_frame_body_lines(fr):
    """the body rows (2..H-1) of a frame as text lines: each is ESC[<r>;1H<content>ESC[K; strip the position and the
    ESC[K, drop empties. Row 1 (title, underlined) and the bottom footer/status are excluded."""
    out = []
    for m in re.finditer(rb"\x1b\[(\d+);1H(.*?)\x1b\[K", fr, re.S):
        row = int(m.group(1))
        if row == 1:
            continue
        content = m.group(2)
        if b"Press ? or Ctrl-h for help" in content:
            continue
        # a body row never contains an ESC; a non-body capture would (defensive)
        if b"\x1b" in content:
            continue
        if content:
            out.append(content)
    return out


def _top_last_title(buf):
    """the group name shown on the most recent status line (…<name>  Delay:…)."""
    ms = re.findall(rb"\x1b\[\d+;\d+H([A-Za-z0-9 ()]*?) +Delay:", buf)
    return ms[-1] if ms else b""


def _batch_body(tree, prog, dev, group_argv, procfiles):
    """OUR/vendor `-b -g <group>` stdout with the leading 'Page: <name>\\n' removed -> the body lines list."""
    ax = run_top_case(tree, prog, dev, ["-b"] + group_argv, procfiles)
    out = ax["stdout"]
    nl = out.find(b"\n")
    body = out[nl + 1:] if nl >= 0 else b""
    return [l for l in body.split(b"\n") if l]


def run_toptool_interactive(a, build, workroot, prog, spec, our, mut=None):
    """the interactive tty UI controls for one tool (W761 §12.5): chrome (b), data reuse (a), transitions (c)."""
    it = spec["itop"]
    dev = spec["dev"]
    pg_key, pg_name, pg_files = it["pgroup"]
    print("== %s interactive tty UI: chrome frame (vendor vs ours), data==batch, switch+quit" % prog)
    tv = place_top(a, build, workroot, prog + "_itv", prog)
    to = place_top(a, build, workroot, prog + "_ito", prog, our_elf=our)

    # (b) CHROME: first frame on a proc group, Ctrl-X to quit. Mask only the volatile status line.
    qv, _, exv = _top_pty_run(tv, prog, dev, ["-g", pg_key], [(1.5, b"\x18")], pg_files)
    qo, _, exo = _top_pty_run(to, prog, dev, ["-g", pg_key], [(1.5, b"\x18")], pg_files)
    if not (b"Press ? or Ctrl-h for help" in qv):
        broken("%s vendor interactive produced no frame under the pty (qemu/pty issue): %r" % (prog, qv[:120]))
    fv, fo = _top_mask_status(_top_first_frame(qv)), _top_mask_status(_top_first_frame(qo))
    if fv != fo:
        for i in range(min(len(fv), len(fo))):
            if fv[i] != fo[i]:
                print("      frame diff @%d  V:%r  O:%r" % (i, fv[max(0, i - 12):i + 28], fo[max(0, i - 12):i + 28]))
                break
        if len(fv) != len(fo):
            print("      frame length differs: vendor %d ours %d" % (len(fv), len(fo)))
    check("%s.itop.chrome_frame_proc" % prog, fv == fo,
          "OUR interactive frame diverges from the vendor on group %r" % pg_name)
    check("%s.itop.status_line_exact" % prog, _top_status_line(qv) == _top_status_line(qo),
          "V=%r O=%r" % (_top_status_line(qv), _top_status_line(qo)))

    # Help page (no -g): the fixed key legend + the 2-column group table, vendor vs ours.
    hv, _, _ = _top_pty_run(tv, prog, dev, [], [(1.6, b"\x18")], pg_files)
    ho, _, _ = _top_pty_run(to, prog, dev, [], [(1.6, b"\x18")], pg_files)
    hfv, hfo = _top_mask_status(_top_first_frame(hv)), _top_mask_status(_top_first_frame(ho))
    if hfv != hfo:
        for i in range(min(len(hfv), len(hfo))):
            if hfv[i] != hfo[i]:
                print("      help diff @%d\n        V:%r\n        O:%r"
                      % (i, hfv[max(0, i - 8):i + 50], hfo[max(0, i - 8):i + 50]))
                break
    check("%s.itop.help_frame" % prog, hfv == hfo, "OUR Help page diverges from the vendor")

    # (a) DATA REUSE: the frame body rows equal the -b body for that group (proc group -> exact).
    batch_body = _batch_body(to, prog, dev, ["-g", pg_key], pg_files)
    frame_body = _top_frame_body_lines(_top_first_frame(qo))
    check("%s.itop.body_equals_batch" % prog, frame_body[:len(batch_body)] == batch_body and len(frame_body) >= len(batch_body),
          "frame body %r != batch body %r" % (frame_body[:6], batch_body[:6]))

    # (c) TRANSITIONS: switch to another group by its key. Vendor and ours must land on the same new title.
    sw_key, sw_name = it["switch_to"]
    sv, _, _ = _top_pty_run(tv, prog, dev, ["-g", pg_key],
                            [(1.5, sw_key.encode()), (3.0, b"\x18")], pg_files, total=5.0)
    so, _, _ = _top_pty_run(to, prog, dev, ["-g", pg_key],
                            [(1.5, sw_key.encode()), (3.0, b"\x18")], pg_files, total=5.0)
    check("%s.itop.switch_group_matches_vendor" % prog,
          _top_last_title(sv) == _top_last_title(so) == sw_name.encode(),
          "vendor=%r ours=%r want=%r" % (_top_last_title(sv), _top_last_title(so), sw_name))

    # (c) QUIT: a dedicated Ctrl-X test — a TIMED row since W858 (_top_quit_run: event waits, host_starve's verdict),
    # plus the terminal-restore check and the no-quit mutant (`mut`: a build with -DTOP_MUTANT_NO_QUIT) that must FAIL it.
    tm = place_top(a, build, workroot, prog + "_itm", prog, our_elf=mut) if mut else None
    _quit_rows(prog, tv, to, tm, dev, pg_key, pg_files)

    # optional: a multi-char prefix switch (gtop c/l/p/t rows) -> both reach the named group.
    if it.get("prefix_switch"):
        pk, pname, pfiles = it["prefix_switch"]
        allf = dict(pg_files); allf.update(pfiles)
        keys = [(1.3 + 0.6 * i, bytes([ord(ch)])) for i, ch in enumerate(pk)] + [(1.3 + 0.6 * len(pk) + 0.6, b"\x18")]
        pv, _, _ = _top_pty_run(tv, prog, dev, [], keys, allf, total=6.0)
        po, _, _ = _top_pty_run(to, prog, dev, [], keys, allf, total=6.0)
        check("%s.itop.prefix_switch_matches_vendor" % prog,
              _top_last_title(pv) == _top_last_title(po) == pname.encode(),
              "vendor=%r ours=%r want=%r" % (_top_last_title(pv), _top_last_title(po), pname))
