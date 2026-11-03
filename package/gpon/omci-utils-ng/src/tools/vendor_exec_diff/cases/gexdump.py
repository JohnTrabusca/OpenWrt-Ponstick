# SPDX-License-Identifier: GPL-2.0-only
"""cases/gexdump.py - the vendor `gexdump` GPE exception-dump tool (TASKS #589, W761 §4, W790 §2).

Self-registering tool module. gexdump is the ONE vendor CLI that WRITES driver state (it re-routes the GPE
exception profile/queues while capturing and restores them on exit) and whose capture path runs only AFTER it
opens an AF_PACKET socket on the `dbg` interface. Under qemu/unshare there is no `dbg` iface and AF_PACKET is
refused, so the shared fakedev.c shim (GPON ioctls only) can never reach the write/capture/restore. This module
therefore injects a gexdump-SPECIFIC freestanding shim (src/gexdump/gexdump_shim.c) OVER the per-case
lib/libvxdf0.so.1 -- it is fakedev's GPON typed arm PLUS fakes of socket/bind/select/recvfrom/sendto/the SIOC
ioctls/system/clock -- so the WHOLE vendor path runs under qemu and is compared, axis by axis, against OUR applet
(build/mips/gexdump_cli_test = gexdump.o + gexdump_sim.o, the --wrap side, which reads the SAME /fix files and
pins the SAME clock). Both sides record the GPON ioctl stream to /out/ioctl.log identically (axis 1 "primary").

Axes: (1) the GPON ioctl STREAM (the write+restore the brief cares about); (2) stdout; (3) stderr; (4) rc; (5)
files; (6) the stub (system) log. Two DELIBERATE divergences are EXPECT'd (gexdump.c D1): ours prints one extra
stderr warning line right before the write (the SIGKILL-residual notice), and on a SIGINT/SIGTERM mid-wait ours
restores from the handler and _exit(0) (so it omits the trailing "pkt_count=" stdout line the vendor prints after
its post-loop restore). The ioctl stream is identical in both. The mutant (-DGX_MUTANT_SKIP_RESTORE) drops the
restore -> the stream loses the restore SETs -> the suite MUST catch it.
"""
import os, shutil, signal, subprocess, time
import struct as _struct

# ---- GPE exception ioctl request numbers (abi751 7.5.1; W761 §4) ----
REQ_CAP = 0x401c0461
REQ_ANI = 0xc00c0546
REQ_LAN = 0xc0100548
REQ_PGET = 0xc00c054a
REQ_PSET = 0x800c0549
REQ_QGET = 0xc0140544
REQ_QSET = 0x80140543


def _le(words):
    """pack a list of u32 as little-endian (MIPS o32 userspace is big-endian -> use big)."""
    return b"".join(_struct.pack(">I", w) for w in words)


def gx_fixtures(t, select_ready="1", pkt=None):
    """Write the GPON typed-ioctl replies, the canned exception packet and the select state into the chroot.
    All replies are read by BOTH the vendor shim and our __wrap_ioctl from /fix/ior/<reqhex>.bin."""
    ior = t.p("fix/ior")
    os.makedirs(ior, exist_ok=True)
    # capability (28 B): word[1] (offset 4) = LAN-port count = 4 -> -l 0..3 OK, -l 4 -> "max is 4"
    open(os.path.join(ior, "%x.bin" % REQ_CAP), "wb").write(_le([0, 4, 0, 0, 0, 0, 0]))
    # ANI get (12 B): {gem(echo), ds_profile=2, us_profile=3}
    open(os.path.join(ior, "%x.bin" % REQ_ANI), "wb").write(_le([0, 2, 3]))
    # LAN get (16 B): {lan(echo), exception_profile=1, ...}
    open(os.path.join(ior, "%x.bin" % REQ_LAN), "wb").write(_le([0, 1, 0, 0]))
    # PROFILE get (12 B): {profile(echo), ingress=0x0000000a, egress=0x00000005} -> the SAVED masks
    open(os.path.join(ior, "%x.bin" % REQ_PGET), "wb").write(_le([0, 0x0000000a, 0x00000005]))
    # QUEUE get (20 B): {index(echo), exception_queue=7, snooping=0, no_pol=0, remove_md=0}
    open(os.path.join(ior, "%x.bin" % REQ_QGET), "wb").write(_le([0, 7, 0, 0, 0]))
    # the canned exception packet: 8-byte metadata header + payload.
    #   hdr[0]=QID=0x11; hdr[1]=0x85 (LAN=2, FID=5); hdr[2]=GPIX=0x00; hdr[3]=0x05 (code 5, egress, HOST, no EXT)
    if pkt is None:
        pkt = bytes([0x11, 0x85, 0x00, 0x05]) + bytes(range(0x10, 0x10 + 16))
    os.makedirs(t.p("fix"), exist_ok=True)
    open(t.p("fix/pkt.bin"), "wb").write(pkt)
    open(t.p("fix/select"), "w").write(select_ready)
    # /dev/null for the fake AF_PACKET socket fd (both sides open it)
    open(t.p("dev/null"), "w").close()


# -------- build the gexdump-specific vendor shim once, cache it in the work dir ----------------------
_SHIM = {}


def gx_shim(a, build, workroot):
    if "p" in _SHIM:
        return _SHIM["p"]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # tools/vendor_exec_diff
    src = os.path.join(os.path.dirname(here), "..", "src", "gexdump", "gexdump_shim.c")
    src = os.path.realpath(src)
    if not os.path.isfile(src):
        broken("gexdump_shim.c not found at %s" % src)
    gccinc = subprocess.run([a.cc, "-print-file-name=include"], capture_output=True, text=True).stdout.strip()
    staging = os.environ.get("STAGING_DIR") or \
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(a.cc))))
    env = dict(os.environ, STAGING_DIR=staging)
    out = os.path.join(workroot, "build", "libvxdf0_gexdump.so.1")
    r = subprocess.run([a.cc, "-O2", "-fPIC", "-shared", "-nostdlib", "-fno-stack-protector", "-ffreestanding",
                        "-mno-mips16", "-nostdinc", "-isystem", gccinc, "-G0", "-mips32r2", "-EB",
                        "-Wl,-soname,libvxdf0.so.1", "-o", out, src, "-Wl,--no-as-needed", build.libgcc_stub],
                       capture_output=True, text=True, env=env)
    if r.returncode or not os.path.isfile(out):
        broken("gexdump shim build failed: %s" % (r.stderr or r.stdout).strip()[:400])
    _SHIM["p"] = out
    return out


def place_vendor(a, build, workroot, tag, **fix):
    t = Tree(a, build, os.path.join(workroot, tag))
    t.put_vendor("gexdump", "gexdump", inject=True)        # renames NEEDED libgcc_s.so.1 -> libvxdf0.so.1
    shutil.copyfile(gx_shim(a, build, workroot), t.p("lib/libvxdf0.so.1"))   # our gexdump-specific shim
    gx_fixtures(t, **fix)
    return t


def place_ours(a, build, workroot, tag, our_elf, **fix):
    t = Tree(a, build, os.path.join(workroot, tag))
    shutil.copyfile(our_elf, t.p("gexdump"))
    os.chmod(t.p("gexdump"), 0o755)
    gx_fixtures(t, **fix)
    return t


def run_case(tree, argv, timeout=60):
    tree.reset_out()
    tree.set_mode("fixed")
    rc, out, err = run_chroot(tree, ["/gexdump"] + argv, timeout=timeout)
    return tree.axes(out, err, rc, "out/ioctl.log")


def run_signal(tree, argv, after=0.6, timeout=20):
    """start gexdump, let it apply + enter the capture wait (select returns 0 forever), then SIGTERM it."""
    tree.reset_out()
    tree.set_mode("fixed")
    pr = box_popen(tree, ["/gexdump"] + argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   start_new_session=False)
    time.sleep(after)
    pr.send_signal(signal.SIGTERM)
    try:
        out, err = pr.communicate(timeout=timeout)
        rc = pr.returncode
    except subprocess.TimeoutExpired:
        pr.kill(); out, err = pr.communicate(); rc = None
    return tree.axes(out, err, rc, "out/ioctl.log")


# cases that stay BEFORE the socket (no fake-network needed): byte-identical vendor-vs-ours on every axis.
PRE = [
    ("help_h",   ["-h"]),
    ("help_long", ["--help"]),
    ("version",  ["-v"]),
    ("version_long", ["--version"]),
    ("bad_short", ["-Z"]),
    ("bad_long", ["--nope"]),
    ("lan_oob",  ["-l", "9", "-m", "0xffffffff"]),   # -l bound: 9 >= cap(4) -> "wrong LAN port index 9, max is 4"
    ("noarg_m",  []),                                 # mandatory -m missing
]
# capture cases: run the full write/capture/restore path (fake AF_PACKET). ours adds ONE stderr warning line.
# A canned packet must PASS the case's filter, or -C never reaches its count (the vendor counts only PRINTED
# packets) and the run hangs. cap_lan needs a LAN-side packet (hdr[3] bit7); the rest use the default HOST packet.
_PKT_HOST = bytes([0x11, 0x85, 0x00, 0x05]) + bytes(range(0x10, 0x10 + 16))
_PKT_LAN = bytes([0x11, 0x85, 0x00, 0x85]) + bytes(range(0x10, 0x10 + 16))
CAP = [
    ("cap_host", ["-m", "0xffffffff", "-C", "1"], {}),
    ("cap_hex",  ["-m", "0xffffffff", "-C", "1", "-o", "2"], {}),
    ("cap_ts",   ["-m", "0xffffffff", "-C", "1", "-t"], {}),
    ("cap_lan",  ["-m", "0xffffffff", "-C", "1", "-s", "1"], {"pkt": _PKT_LAN}),
    ("cap_dir2", ["-m", "0x000000ff", "-C", "1", "-d", "2"], {}),
]
PRE3 = [(n, a, {}) for n, a in PRE]

WARN = b"gexdump: writing GPE exception config"


def _stderr_minus_warning(err):
    return b"".join(l + b"\n" for l in err.split(b"\n") if l and not l.startswith(WARN)) + \
        (b"" if err.endswith(b"\n") or not err else b"")


def control_determinism(a, build, workroot):
    print("== gexdump determinism (vendor vs vendor, every case, all six axes)")
    for name, argv, fix in PRE3 + CAP:
        t1 = place_vendor(a, build, workroot, "det1_" + name, **fix)
        t2 = place_vendor(a, build, workroot, "det2_" + name, **fix)
        ax1 = run_case(t1, argv)
        ax2 = run_case(t2, argv)
        cmp = compare_axes(ax1, ax2)
        if not all_equal(cmp):
            report_cmp("det." + name, cmp)
        check("gexdump.determinism.%s" % name, all_equal(cmp))
    # the capture cases MUST issue GPON ioctls (capability + the apply stream); a zero stream = BROKEN PROBE
    t = place_vendor(a, build, workroot, "det_eviden")
    ax = run_case(t, ["-m", "0xffffffff", "-C", "1"])
    if not ioctl_evidence(ax):
        broken("gexdump+shim recorded no GPON ioctls for a capture run (shim injection failed? stderr %r)"
               % ax["stderr"][:200])
    # and the restore must be present: the stream must contain BOTH a profile SET before and after the capture
    n_pset = ax["primary"].count(b"req=0x%x" % REQ_PSET)
    check("gexdump.determinism.restore_present", n_pset >= 2,
          "expected >=2 PROFILE_SET (apply + restore), saw %d in %r" % (n_pset, ax["primary"][:400]))


# W855 (DEVIATIONS §G "gexdump command line"): ours reads its arguments BEFORE it opens /dev/onu0 (the vendor reads the
# capability first, so its --help needed a driver), and a usage error is the usage on STDERR with rc 2 (the vendor: stdout,
# rc 1). Per pre-socket case, the axes that may differ, and the property ours must show instead:
#   help / version  ours issues NO GPON ioctl (the vendor its capability get); stdout / stderr / rc identical
#   usage errors    rc 2, stdout empty, the usage on stderr after the vendor's own message (the named option);
#                   lan_oob and noarg_m: ours' stream as the vendor's for lan_oob (it needs the capability), none for noarg_m
# 2026-10-23: -v and -h's first line name omci-utils-ng's build (src/common/omng_build.h): the vendor's "@(#)GPON Exception Dump
# Tool, version 7.5.1.0 … Intel Corporation - Testpatch …" / "%s V7.5.1.0 (compiled on …)" are true of its binary only; the rest
# of -h's stdout stays the vendor's byte for byte (version_line_ok)
W855_PRE = {
    "help_h": ("primary", "stdout"), "help_long": ("primary", "stdout"), "version": ("primary", "stdout"),
    "version_long": ("primary", "stdout"),
    "bad_short": ("primary", "stdout", "stderr", "rc"), "bad_long": ("primary", "stdout", "stderr", "rc"),
    "noarg_m": ("primary", "stdout", "stderr", "rc"), "lan_oob": ("stdout", "stderr", "rc"),
}


def version_line_ok(vendor_out, our_out, name):
    """ours' first line names omci-utils-ng's build and no vendor version; for -h every later line is the vendor's"""
    v, o = vendor_out.split(b"\n", 1), our_out.split(b"\n", 1)
    first = (o[0].startswith(b"gexdump, part of omci-utils-ng") and b"7.5.1" not in o[0] and b"Intel" not in o[0]
             and b"compiled on" not in o[0])
    return first and (v[1:] == o[1:] if name.startswith("help") else o[1:] in ([], [b""]))


def control_ours(a, build, workroot, our):
    print("== gexdump OURS vs vendor (pre-socket: every axis identical but the W855 command-line ones)")
    for name, argv, fix in PRE3:
        tv = place_vendor(a, build, workroot, "ov_" + name, **fix)
        to = place_ours(a, build, workroot, "oo_" + name, our, **fix)
        axv = run_case(tv, argv)
        axo = run_case(to, argv)
        cmp = compare_axes(axv, axo)
        may = W855_PRE.get(name, ())
        same = all(eq for k, (eq, _) in cmp.items() if k not in may)
        if not same:
            report_cmp("ours." + name, cmp)
        check("gexdump.ours.%s" % name, same, "OUR gexdump diverges from the vendor on pre-socket case %r" % name)
        if name.startswith(("help", "version")):
            check("gexdump.ours.%s.w855_no_ioctl" % name, not ioctl_evidence(axo),
                  "ours touched the driver for a help request: %r" % axo["primary"][:200])
            check("gexdump.ours.%s.version_line" % name, version_line_ok(axv["stdout"], axo["stdout"], name),
                  "vendor %r / ours %r" % (axv["stdout"][:120], axo["stdout"][:120]))
        elif may:
            check("gexdump.ours.%s.w855_usage_error" % name,
                  axo["rc"] == 2 and not axo["stdout"] and b"Usage:" in axo["stderr"] and b"Usage:" in axv["stdout"],
                  "ours rc %r stdout %r stderr %r" % (axo["rc"], axo["stdout"][:80], axo["stderr"][:120]))

    # W855: a value that is not a number is refused before anything is touched (r659: `-m zz` ran with mask 0 and
    # rewrote the exception config); and dbg is left as it was found (r659: left UP)
    print("== gexdump OURS (W855): a bad -m value is refused; dbg is put back as found")
    to = place_ours(a, build, workroot, "oo_badmask", our)
    axo = run_case(to, ["-m", "zz", "-C", "1"])
    check("gexdump.ours.w855_bad_mask_refused",
          axo["rc"] == 2 and b"-m 'zz' is not a number" in axo["stderr"] and not ioctl_evidence(axo),
          "rc %r stderr %r stream %r" % (axo["rc"], axo["stderr"][:200], axo["primary"][:200]))
    for tag, down in (("oo_dbg_down", True), ("oo_dbg_up", False)):
        to = place_ours(a, build, workroot, tag, our)
        if down:
            open(to.p("fix/dbg_down"), "w").close()
        axo = run_case(to, ["-m", "0xffffffff", "-C", "1"])
        try:
            last = int(open(to.p("dbg_flags")).read().strip())
        except (OSError, ValueError):
            last = None
        want_up = not down
        check("gexdump.ours.w855_dbg_%s_left_%s" % ("down" if down else "up", "down" if down else "up"),
              last is not None and bool(last & 1) == want_up and not (last & 0x100),
              "dbg found %s: its last flags %r (IFF_UP 0x1, IFF_PROMISC 0x100)" % ("down" if down else "up", last))

    print("== gexdump OURS vs vendor (capture: ioctl stream + stdout + files identical; stderr modulo the D1 warning)")
    for name, argv, fix in CAP:
        tv = place_vendor(a, build, workroot, "cv_" + name, **fix)
        to = place_ours(a, build, workroot, "co_" + name, our, **fix)
        axv = run_case(tv, argv)
        axo = run_case(to, argv)
        if not check("gexdump.ours.%s.records_ioctl" % name, ioctl_evidence(axo),
                     "ours recorded no ioctl (stderr %r)" % axo["stderr"][:200]):
            continue
        check("gexdump.ours.%s.ioctl_stream" % name, axv["primary"] == axo["primary"],
              "A=%r\nB=%r" % (axv["primary"][:500], axo["primary"][:500]))
        check("gexdump.ours.%s.stdout" % name, axv["stdout"] == axo["stdout"],
              "A=%r B=%r" % (axv["stdout"][:300], axo["stdout"][:300]))
        check("gexdump.ours.%s.rc" % name, axv["rc"] == axo["rc"], "A=%r B=%r" % (axv["rc"], axo["rc"]))
        check("gexdump.ours.%s.files" % name, axv["files"] == axo["files"])
        check("gexdump.ours.%s.stderr_modulo_warning" % name,
              _stderr_minus_warning(axo["stderr"]) == axv["stderr"] and WARN in axo["stderr"],
              "ours stderr (minus warning)=%r vendor=%r" % (axo["stderr"][:200], axv["stderr"][:200]))


def control_signal(a, build, workroot, our):
    # EXPECT: both sides RESTORE on SIGTERM (the ioctl stream carries the restore SETs on both). The vendor
    # restores via its post-loop path and prints "pkt_count="; ours (D1) restores IN the handler and _exit(0),
    # so it omits that trailing stdout line -- an EXPECT'd divergence. The ioctl-stream axis must still match.
    print("== gexdump SIGTERM mid-wait: both restore (ioctl stream identical); ours omits pkt_count (D1 EXPECT)")
    argv = ["-m", "0xffffffff"]
    tv = place_vendor(a, build, workroot, "sv", select_ready="0")
    to = place_ours(a, build, workroot, "so", our, select_ready="0")
    axv = run_signal(tv, argv)
    axo = run_signal(to, argv)
    if not check("gexdump.signal.vendor_restored", axv["primary"].count(b"req=0x%x" % REQ_PSET) >= 2,
                 "vendor did not restore on SIGTERM: %r" % axv["primary"][:400]):
        return
    check("gexdump.signal.ours_restored", axo["primary"].count(b"req=0x%x" % REQ_PSET) >= 2,
          "OURS did not restore on SIGTERM (the handler must restore): %r" % axo["primary"][:400])
    check("gexdump.signal.ioctl_stream_identical", axv["primary"] == axo["primary"],
          "A=%r\nB=%r" % (axv["primary"][:500], axo["primary"][:500]))
    check("gexdump.signal.EXPECT_stdout_differs_pkt_count",
          axv["stdout"] != axo["stdout"] and b"pkt_count" in axv["stdout"] and b"pkt_count" not in axo["stdout"],
          "vendor=%r ours=%r" % (axv["stdout"][:120], axo["stdout"][:120]))


def control_mutant(a, build, workroot, mut):
    # W761 §11.5: the mutant drops ex_cfg_restore -> the recorded stream loses the restore SETs -> it MUST
    # diverge from the vendor on a capture run. A pass = BROKEN PROBE.
    print("== gexdump MUTANT (ours skips the restore): the suite MUST catch it")
    tv = place_vendor(a, build, workroot, "mv")
    tm = place_ours(a, build, workroot, "mm", mut)
    axv = run_case(tv, ["-m", "0xffffffff", "-C", "1"])
    axm = run_case(tm, ["-m", "0xffffffff", "-C", "1"])
    cmp = compare_axes(axv, axm)
    report_cmp("mut", cmp)
    check("gexdump.mutant.caught", not cmp["primary"][0],
          "the skip-restore mutant did NOT change the ioctl stream -> the suite would not bite")


OUR_BINS = [
    ("--our-gexdump", "OUR gexdump applet (static build/mips/gexdump_cli_test): run the gexdump our-vs-vendor controls"),
    ("--our-gexdump-mut1", "the mutant applet that skips the GPE config restore (build/mips/gexdump_cli_test_mut1)"),
]


def run(a, build, workroot):
    control_determinism(a, build, workroot)
    if a.our_gexdump:
        if not os.path.isfile(a.our_gexdump):
            broken("--our-gexdump is not a file: %s" % a.our_gexdump)
        our = os.path.realpath(a.our_gexdump)
        control_ours(a, build, workroot, our)
        control_signal(a, build, workroot, our)
    if a.our_gexdump_mut1:
        if not os.path.isfile(a.our_gexdump_mut1):
            broken("--our-gexdump-mut1 is not a file: %s" % a.our_gexdump_mut1)
        control_mutant(a, build, workroot, os.path.realpath(a.our_gexdump_mut1))


def register(h):
    h.add_tool("gexdump", 20, "gexdump", OUR_BINS, run)
