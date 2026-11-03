# SPDX-License-Identifier: GPL-2.0-only
"""cases/otop.py - the `otop` batch "top" tool (W761 §5/§12.5).

Self-registering tool module. otop opens /dev/optic0 and issues NO GPON ioctl on the plain proc-group paths, so those
cases are compared on stdout/stderr/rc/files only (OTOP_SPEC, must_record=False, via the shared _top_common controls).
This module also owns the vendor-side-only controls (determinism / instrument-bites / FUZZ / broken-probe, which run the
shipped ELF against a copy of itself through run_otop), and the FORMATTED groups that DO issue a fixed ioctl fetch:
status (1), which carries soft-float dBm/mW fields compared float-aware, plus range / fusing / alarms / config (every
line integer or fixed-point -> compared EXACT). The mutants: --our-otop-mut1 drops the "Page: " space (stdout diverges);
--our-otop-mut2 scales status dBm by 2x (the float-aware comparison MUST catch it).
"""
import os
import re as _re
from _top_common import (place_top, run_top_case, run_toptool_controls, run_toptool_interactive,
                          _PROC_A, _PROC_B, CAP_CASES)

OTOP_STATUS = ["-b", "-g", "s"]

OTOP_SPEC = {
    "dev": "optic", "must_record": False,
    # the interactive tty UI (W761 §12.5): a proc group to frame, a single-key switch target, no prefixed groups.
    "itop": {
        "pgroup": ("v", "Version", {"version": b"V1-line\nV2-line\nV3-line\n"}),
        "switch_to": ("S", "Status (2)"),
        "prefix_switch": None,   # otop has no c/l/p/t prefix groups (all 11 rows are prefix-0)
    },
    "cases": [
        ("gain_name",  ["-b", "-g", "gain settings"],   {"gainset": _PROC_A}),
        ("key1_v",     ["-b", "-g", "v"],               {"version": b"otop version text\n"}),
        ("key1_S",     ["-b", "-g", "S"],               {"status": _PROC_A}),       # Status (2) = /proc .../status
        ("tt_name",    ["-b", "-g", "temp trans table"], {"temptrans": _PROC_B}),
        ("empty_proc", ["-b", "-g", "v"],               {"version": b""}),
        ("nofile",     ["-b", "-g", "v"],               {}),
        ("r_noop",     ["-r", "1.2.3.4", "-b", "-g", "v"], {"version": b"q\n"}),
        ("glong",      ["-b", "--group=gain settings"], {"gainset": _PROC_A}),
        ("help_h",     ["-h"],                          {}),
        ("version_v",  ["-v"],                          {}),
        ("bad_g",      ["-b", "-g", "nope"],            {}),
        ("bad_d",      ["-b", "-d", "0", "-g", "v"],    {"version": b"z\n"}),
    ] + [(n, ["-b", "-g", "v"], {"version": d}) for n, d in CAP_CASES],   # W917: the reader's caps (same body as gtop's)
}


def run_otop(tree, elf_path, argv, mode="fixed"):
    """one batch run of the (already placed) otop ELF at elf_path (relative to root); returns the axes"""
    tree.reset_out()
    tree.set_mode(mode)
    rel = os.path.relpath(elf_path, tree.R)
    rc, out, err = run_chroot(tree, ["/" + rel] + argv)
    return tree.axes(out, err, rc, "out/ioctl.log")


# ------------------------------------------------------------------ vendor-side-only controls -------------------
def control_determinism(a, build, workroot, prog):
    print("== %s determinism (vendor vs vendor, all six axes must match)" % prog)
    t = Tree(a, build, os.path.join(workroot, "otop_det"))
    elf = t.put_vendor("otop", "otop.inj", inject=True)
    ax1 = run_otop(t, elf, OTOP_STATUS)
    ax2 = run_otop(t, elf, OTOP_STATUS)
    if not ioctl_evidence(ax1):     # the shim-injected otop MUST record ioctls; zero = the instrument is broken
        broken("otop+shim recorded no ioctls - the fakedev injection failed (stderr %r)" % ax1["stderr"][:200])
    check("otop.determinism.records_ioctls", True)
    cmp = compare_axes(ax1, ax2)
    report_cmp("det", cmp)
    check("otop.determinism.all_axes_identical", all_equal(cmp))


def control_mutant(a, build, workroot, prog):
    print("== %s instrument-bites (a byte-patched copy MUST differ from the shipped ELF)" % prog)
    t = Tree(a, build, os.path.join(workroot, "otop_mut"))
    ref = t.put_vendor("otop", "otop.inj", inject=True)
    mut = t.put_vendor("otop", "otop.mut", inject=True)
    byte_patch(mut, b"Signal detect\x00", b"Signal detecX\x00")    # W761 M5-style: one status-label byte
    axr = run_otop(t, ref, OTOP_STATUS)
    axm = run_otop(t, mut, OTOP_STATUS)
    if not ioctl_evidence(axr):
        broken("otop+shim recorded no ioctls in the mutant control - the fakedev injection failed")
    cmp = compare_axes(axr, axm)
    report_cmp("mut", cmp)
    check("otop.mutant.caught", not all_equal(cmp),
          "the label swap changed nothing on any axis")
    check("otop.mutant.on_stdout", not cmp["stdout"][0], "expected stdout to differ")
    check("otop.mutant.ioctl_stream_unchanged", cmp["primary"][0],
          "the label swap must not change the ioctl stream")


def control_fuzz(a, build, workroot):
    # FUZZ mode (seeded PRNG replies) exists in the shim for later constrained use, but UNCONSTRAINED random struct
    # bytes CRASH the vendor otop during formatting (MEASURED: rc -11, empty stdout - the tool was never written to
    # handle arbitrary kernel replies). So the only honest, NON-VACUOUS property to assert here is that the shim's
    # typed-reply path runs and is DETERMINISTIC given the seed: two same-seed runs record the identical ioctl stream
    # AND reach the identical outcome (same rc, same stdout). We do NOT assert the output is meaningful - that needs
    # constrained generation (valid enums/counts), which is a later step. This keeps the fuzz path exercised, not dead.
    print("== otop FUZZ path (deterministic given the seed; unconstrained random replies crash the vendor tool)")
    t = Tree(a, build, os.path.join(workroot, "otop_fuzz"))
    elf = t.put_vendor("otop", "otop.inj", inject=True)
    ax_f1 = run_otop(t, elf, OTOP_STATUS, mode="fuzz 12345")
    ax_f2 = run_otop(t, elf, OTOP_STATUS, mode="fuzz 12345")
    if not check("otop.fuzz.reply_path_ran", ax_f1["primary"].count(10) > 0,
                 "no typed reads recorded in fuzz mode"):
        return
    cmp = compare_axes(ax_f1, ax_f2)
    report_cmp("fuzz", cmp)
    check("otop.fuzz.deterministic_given_seed", all_equal(cmp),
          "two runs at the same seed must be byte-identical (incl. the same crash) for a vendor-vs-ours diff to work")
    print("      note: vendor otop rc in fuzz mode = %s (unconstrained random replies crash it; a documented residual)"
          % ax_f1["rc"])


def control_broken_probe(a, build, workroot):
    # A two-sided positive control (METHOD 4): the evidence predicate must FIRE on the broken case and NOT fire on the
    # valid one. Without the shim, qemu fails every GPON ioctl with ENOTTY and otop zero-fills and still prints a page -
    # a run that looks fine but saw ZERO ioctls. The real comparison paths call broken() (rc 2) on exactly this, so it
    # can never be mistaken for a pass.
    print("== otop broken-probe (no shim -> zero ioctls -> ioctl_evidence() must fire; with shim it must not)")
    t = Tree(a, build, os.path.join(workroot, "otop_broken"))
    plain = t.put_vendor("otop", "otop.plain", inject=False)     # NO shim
    inj = t.put_vendor("otop", "otop.inj", inject=True)          # the same verb, WITH the shim
    ax_plain = run_otop(t, plain, OTOP_STATUS)
    ax_inj = run_otop(t, inj, OTOP_STATUS)
    ran = ax_plain["rc"] == 0 and len(ax_plain["stdout"]) > 0
    check("otop.broken_probe.plain_ran_but_no_evidence", ran and not ioctl_evidence(ax_plain),
          "ran=%s primary_len=%d" % (ran, len(ax_plain["primary"])))
    check("otop.broken_probe.evidence_predicate_discriminates",
          (not ioctl_evidence(ax_plain)) and ioctl_evidence(ax_inj),
          "plain=%d inj=%d (the predicate must be False without the shim, True with it)"
          % (len(ax_plain["primary"]), len(ax_inj["primary"])))


# ---------- otop status (1): the ONE reached FORMATTED group (ioctl + soft-float), W761 §12.5 PRIORITY 1 ----------
# rpcd luci.gpon status() parses 5 regexes from `otop -b -g s` for the LuCI Overview. We port it fully (src/otop/
# otop_status.c) and compare OURS vs the vendor byte-for-byte on the ioctl stream + all non-float bytes + the Page
# framing + field labels; the %f fields (RSSI 1490 power dBm, tx power mW+dBm) differ by at most ~1 ULP between musl
# and uClibc (W761 §5/§11.5 M6) — a DOCUMENTED §G class — so they are compared within a tight tolerance, NOT exactly.
# The comparison still catches a real divergence (wrong value/field/scale): the --our-otop-mut2 mutant (dBm wrong by
# 2x) MUST be caught (W761 §11.5 M5-style), proving it is not a float rubber-stamp.
# the 5 rpcd regexes (luci.gpon status(), lines 383-387) — the parse LuCI depends on.
RPCD_STATUS_RES = {
    "signal":       _re.compile(rb"Signal detect[ \t]+([a-z]+)"),
    "rx_power":     _re.compile(rb"RSSI 1490 power[ \t]+([^\n]+)"),
    "tx_power":     _re.compile(rb"tx power [^\n]*\)[ \t]+([^\n]+)"),
    "die_temp_k":   _re.compile(rb"die temperature[^\n]*[ \t]([0-9]+)K"),
    "laser_temp_k": _re.compile(rb"laser temperature[^\n]*[ \t]([0-9]+)K"),
}


def control_otop_status_comparator():
    """Self-test of the float-aware comparator (METHOD 4 positive+negative control, independent of the vendor): it
    must ACCEPT a 1-ULP/rounding delta on a §G float, REJECT a change beyond tolerance, and REJECT any change to a
    non-float (integer / label / inf) byte."""
    print("== otop status float-aware COMPARATOR self-test (accepts 1 ULP, rejects a real divergence)")
    acc = float_aware_line_eq(b"RSSI 1490 power  0.00uW -33.59dBm ", b"RSSI 1490 power  0.00uW -33.60dBm ")
    check("otop.status.cmp.accepts_1ulp_dbm", acc, "must accept a last-digit dBm rounding delta")
    rej2x = not float_aware_line_eq(b"tx power )  0.00mW -33.59dBm ", b"tx power )  0.00mW -67.18dBm ")
    check("otop.status.cmp.rejects_2x_dbm", rej2x, "must reject a 2x dBm divergence")
    rej_fx = not float_aware_line_eq(b"RSSI 1490 power  0.00uW -infdBm ", b"RSSI 1490 power  0.01uW -infdBm ")
    check("otop.status.cmp.rejects_fixedpoint_uW", rej_fx, "a %d.%02duW (integer) field must be compared exactly")
    rej_inf = not float_aware_line_eq(b"x -infdBm ", b"x -33.59dBm ")
    check("otop.status.cmp.rejects_inf_vs_finite", rej_inf, "-inf vs a finite dBm must be caught")
    rej_lbl = not float_aware_line_eq(b"Signal detect  true", b"Signal detect  false")
    check("otop.status.cmp.rejects_label", rej_lbl, "a label/enum change must be caught")


# status fetch ioctl ids -> their destination offset in the result struct (DATA: src/otop/otop_status.c STATUS_IOCS)
def _be16(v):
    return bytes([(v >> 8) & 0xff, v & 0xff])


def _be32(v):
    return bytes([(v >> 24) & 0xff, (v >> 16) & 0xff, (v >> 8) & 0xff, v & 0xff])


def _otop_status_fixtures():
    """Scenarios: (name, {reqhex: reply_bytes}). ZERO = the bench/no-lasing case (byte-exact: "--" tx, "-inf" dBm,
    "true"/"not locked"). RICH exercises the integer / fixed-point / enum lines with VALID enum indices (manage 0-3,
    powerlevel 0-2, loop 0-3 — out-of-range indices read vendor stack, a documented faithful residual). DBM_FINITE
    sets a finite non-zero RSSI 1490 power so the dBm float is finite — the scenario the mutant must diverge on."""
    L = 712
    rich_block = bytearray(92)
    for off, val in {712: _be16(0x1234), 714: bytes([5]),
                     715: bytes([1, 2, 3, 0, 1, 0, 2, 3, 1, 0]), 725: bytes([1, 0, 1, 0, 1]),
                     730: bytes([1, 1, 0, 0, 1, 0, 1, 1]), 738: bytes([2]), 740: _be16(0xFFF0),
                     742: _be16(0x0280), 744: _be16(0x0310), 756: _be16(0x0140), 758: _be16(0x0090),
                     760: _be16(0x0333), 762: _be16(0x0222), 764: _be16(0x0111), 766: _be16(0x0444),
                     772: _be32(0x00040000), 784: _be32(1), 788: _be32(0)}.items():
        rich_block[off - L:off - L + len(val)] = val
    rich = {
        "405cc90f": bytes(rich_block), "4004cb0a": _be32(0x00001388), "4004d004": _be32(1),
        "400ccd05": _be32(1) + bytes(8), "4004cd07": _be32(42), "4004cf09": _be32(2), "4004cf0b": _be32(1),
        "4002cb03": _be16(0x012C), "4002cb02": _be16(0x0140), "4004d005": _be32(3661),
        "400bd104": (_be16(0x0190) + _be16(0) + _be16(0x0190) + _be16(0x0005) + _be16(0x0003) + bytes([7]))[:11],
        "4004d202": _be32(1), "4002cf10": _be16(0x0506), "4002d030": _be16(0),
        "4018cf0d": bytes(24),   # tx power zero -> "--" (tx non-zero is a §G line; the DBM_FINITE scenario covers dBm)
    }
    finite = {"405cc90f": bytes(bytearray(92)[:60]) + _be32(0x00080000) + bytes(28)}  # power raw -> 4.0 -> 6.02 dBm
    return [("zero", {}), ("rich", rich), ("dbm_finite", finite)], finite


def _place_ior(tree, fix):
    for k, v in fix.items():
        open(tree.p("fix/ior/" + k + ".bin"), "wb").write(v)


def _run_otop_status(a, build, workroot, tag, fix, our_elf=None):
    t = place_top(a, build, workroot, tag, "otop", our_elf=our_elf)
    _place_ior(t, fix)
    return run_top_case(t, "otop", "optic", OTOP_STATUS, {})


# ---------- the OTHER formatted otop groups (range / fusing / alarms), W761 §12.5 PRIORITY 2 ----------------------
# Each is the same shape as status (1) — a fixed ioctl fetch into a result struct + per-line snprintf — but carries NO
# %f field (every line is an integer or a %d.%02d fixed-point value), so the stdout comparison is EXACT. We prove, per
# group: (1) the ioctl stream is byte-identical; (2) stderr/rc/files/stub are identical; (3) stdout is identical on a
# ZERO and a RICH fixture; and (4) a POSITIVE CONTROL — a one-digit perturbation of the vendor output MUST be caught by
# the same comparator (so the match is not vacuous). The fetch map (req, offset, size) is DATA from each group's
# table_get (src/otop/otop_*.c headers); fixtures are keyed by ABSOLUTE result-struct offset and sliced per req.
def _mk_otop_fix(iocs, fields):
    """build {reqhex: reply_bytes} from a {abs_offset: bytes} field map, slicing each req's [off, off+size) window"""
    out = {}
    for req, off, size in iocs:
        buf = bytearray(size)
        for ao, val in fields.items():
            if off <= ao < off + size:
                buf[ao - off:ao - off + len(val)] = val
        out["%x" % req] = bytes(buf)
    return out


def _otop_config_ramp(iocs):
    """config RICH fixture: a full-range ramp over the whole [0,287) result struct (so a wrong offset in the port shows
    up immediately), with the enum-controlling u32 fields overridden to exercise each branch. Built as one struct then
    sliced per req (overriding into the ramp AFTER filling, so be32 overrides are not re-clobbered)."""
    struct_len = max(off + size for _r, off, size in iocs)
    s = bytearray((i * 37 + 11) & 0xff for i in range(struct_len))
    for ao, val in {18: _be32(1), 22: _be32(0), 26: _be32(5),      # polarity regular/inverse/regular
                    54: _be32(0), 58: _be32(2),                     # RSSI mode differential, iref 400uA
                    66: _be32(1), 70: _be32(3),                     # vref 0.5V / 1.5V
                    164: _be32(1), 204: _be32(0), 211: _be32(0),    # power save active, OMU no, laser differential
                    215: _be32(7)}.items():                          # dead-zone yes
        s[ao:ao + len(val)] = val
    out = {}
    for req, off, size in iocs:
        out["%x" % req] = bytes(s[off:off + size])
    return out


_RANGE_IOCS = [(0x4028c904, 304, 40)]
_FUSING_IOCS = [(0x4011d02e, 287, 17)]
_ALARM_IOCS = [(0x405cc90f, 712, 92), (0x4038cf0e, 938, 56)]
_CONFIG_IOCS = [(0x4032c902, 0, 50), (0x4036cb01, 50, 54), (0x4064cc01, 104, 100), (0x400bce01, 204, 11),
                (0x4016cf01, 215, 22), (0x4022cf03, 237, 34), (0x4010d101, 271, 16)]

OTOP_GROUP_SPECS = {
    # group: (-g arg, [(req, off, size)], {scenario: {reqhex: reply_bytes}})
    "range": ("r", _RANGE_IOCS, {
        "zero": _mk_otop_fix(_RANGE_IOCS, {}),
        "rich": _mk_otop_fix(_RANGE_IOCS, {
            304: _be16(290), 306: _be16(360), 308: _be16(291), 310: _be16(361),
            312: _be16(292), 314: _be16(362), 316: _be16(293), 318: _be16(363),
            320: _be16(0x0280), 322: _be16(0x0140), 326: _be16(0x03c0),  # fxp mA (shift 8)
            328: bytes([3]), 329: bytes([5]),
            330: _be16(0x0190), 332: _be16(0x0320),  # fxp V (shift 9)
            334: bytes([7]), 335: bytes([9]), 342: _be16(0x0004)}),       # optical power *1000 (shift 17)
    }),
    "fusing": ("f", _FUSING_IOCS, {
        "zero": _mk_otop_fix(_FUSING_IOCS, {}),
        # 300 and 302 read SIGNED (lb): 0xF0 -> -16, 0x80 -> -128; the rest unsigned
        "rich": _mk_otop_fix(_FUSING_IOCS, {
            287: bytes([2]), 288: bytes([10, 20, 30]), 291: bytes([40, 50]),
            293: bytes([60, 70, 80]), 296: bytes([90, 100]), 298: bytes([110, 120]),
            300: bytes([0xF0, 130]), 302: bytes([0x80, 140])}),
    }),
    "alarms": ("a", _ALARM_IOCS, {
        "zero": _mk_otop_fix(_ALARM_IOCS, {}),
        # a mix of present (non-zero -> 'X') and absent (zero -> '-') flags across both blocks
        "rich": _mk_otop_fix(_ALARM_IOCS, {
            784: _be32(1), 788: _be32(0), 792: _be32(7), 796: _be32(0), 800: _be32(1),
            946: _be32(0), 958: _be32(5), 950: _be32(1), 954: _be32(0),
            962: _be32(2), 966: _be32(0), 970: _be32(9), 974: _be32(0)}),
    }),
    "config": ("c", _CONFIG_IOCS, {
        "zero": _mk_otop_fix(_CONFIG_IOCS, {}),
        "rich": _otop_config_ramp(_CONFIG_IOCS),
    }),
}


def _run_otop_group(a, build, workroot, tag, arg, fix, our_elf=None):
    t = place_top(a, build, workroot, tag, "otop", our_elf=our_elf)
    _place_ior(t, fix)
    return run_top_case(t, "otop", "optic", ["-b", "-g", arg], {})


# ---------- otop monitor calibr. (the LAST otop formatted group), W761 §12.5 ------------------------------------
# A 31-ioctl fetch (7 fixed _IOR + six _IOWR loops i=0..2 each interleaved with a trailing _IOR; every _IOWR packs
# BE32(loop-index) in its first 4 bytes) into ONE result struct, formatted into 19 lines. It carries a §G %f class: the
# tia-gain "%2.1f" fields are a 1-ULP musl-vs-uClibc class (compared float-aware); every other field is integer /
# fixed-point (compared EXACT). Fixtures are keyed by REQUEST id (one reply per reqhex, written at every offset that req
# fetches — the loop reqs share one reply across their three channels, exactly as the fakedev sim replays it).
def _mon_fixtures():
    rich = {
        # power-level s16 @reply 18/20/22/24/26/28 (struct offsets 255/257/259/261/263/265)
        "4022cf03": _slice_fields(34, {18: _be16(100), 20: _be16(101), 22: _be16(102),
                                       24: _be16(200), 26: _be16(201), 28: _be16(202)}),
        "4004d004": _be32(0),                                  # manual flag = 0 (channel markers active)
        "4004ca01": _be16(0x1234) + bytes(2),                  # tia gain sel word 0x1234
        "4064cc01": _slice_fields(100, {6: _be16(0x0280), 8: _be16(0x0300), 10: _be16(0x0380),
                                        88: _be16(0x0140), 90: _be16(0x0160), 92: _be16(0x0180)}),
        "4002d03b": _be16(0x03a0),                             # scale-factor Imod ch3
        "4002d043": _be16(0x01a0),                             # crosstalk ch3 (signed)
        "4004cf09": _be32(1),                                  # manage mode 1 -> '*' on power-level ch1
        "c005d017": bytes([0]) + bytes(4),                     # tia sel ch0-2 = 0 -> nibble (0x1234>>0)&0xF = 4
        "4001d019": bytes([1]),                                # tia sel ch3 = 1 -> nibble (0x1234>>4)&0xF = 3
        "c005d01b": bytes([2]) + bytes(4),                     # MPD ref ch0-2 = 2 -> "100uA"
        "4001d01d": bytes([3]),                                # MPD ref ch3 = 3 -> " 1mA "
        "c014d01f": _be32(10) + _be32(20) + _be32(30) + _be32(40) + bytes(4),
        "4010d021": _be32(11) + _be32(21) + _be32(31) + _be32(41),
        "c00cd023": b"".join(_be16(v) for v in (1, 2, 3, 4, 5, 6)),
        "400cd025": b"".join(_be16(v) for v in (7, 8, 9, 10, 11, 12)),
        "c006d037": _be16(0x0120) + _be16(0x0140) + _be16(0x0160),
        "4006d039": _be16(0x0180) + _be16(0x01a0) + _be16(0x01c0),
        "c004d03f": _be16(0x0820) + _be16(0x0840),
        "4004d041": _be16(0x0860) + _be16(0x0880),
    }
    inval = dict(rich)
    inval["4001d019"] = bytes([255])                           # ch3 sel == 255 -> the "inval" 3-channel format
    return [("zero", {}), ("rich", rich), ("inval", inval)], rich


def _slice_fields(size, fields):
    buf = bytearray(size)
    for ro, val in fields.items():
        buf[ro:ro + len(val)] = val
    return bytes(buf)


def _run_otop_monitor(a, build, workroot, tag, fix, our_elf=None):
    t = place_top(a, build, workroot, tag, "otop", our_elf=our_elf)
    _place_ior(t, fix)
    return run_top_case(t, "otop", "optic", ["-b", "-g", "m"], {})


def control_otop_monitor(a, build, workroot, our, mut):
    print("== otop monitor calibr. OURS vs vendor (31-ioctl stream exact; tia-gain %2.1f within §G tol; +controls)")
    scenarios, rich = _mon_fixtures()
    for name, fix in scenarios:
        axv = _run_otop_monitor(a, build, workroot, "omon_v_" + name, fix)
        axo = _run_otop_monitor(a, build, workroot, "omon_o_" + name, fix, our_elf=our)
        if not ioctl_evidence(axv):
            broken("otop monitor vendor recorded no ioctls for %r (fakedev injection failed)" % name)
        check("otop.monitor.%s.ioctl_stream_exact" % name, axv["primary"] == axo["primary"],
              "A=%r B=%r" % (_short(axv["primary"]), _short(axo["primary"])))
        for ax in ("stderr", "rc", "files", "stub"):
            check("otop.monitor.%s.%s_exact" % (name, ax), axv[ax] == axo[ax])
        ok, det = float_aware_stdout_eq(axv["stdout"], axo["stdout"])
        if not ok:
            print("      stdout DIFF  " + det)
        check("otop.monitor.%s.stdout_float_aware" % name, ok,
              "OUR monitor group diverges beyond the §G float tolerance on %r" % name)
    # POSITIVE CONTROL: a one-digit perturbation of the vendor rich output MUST be caught (not a rubber-stamp)
    axv = _run_otop_monitor(a, build, workroot, "omon_pc", rich)
    pert = _flip_last_digit(axv["stdout"])
    if pert is None:
        broken("otop monitor rich output has no digit to perturb (positive control cannot run)")
    caught, _d = float_aware_stdout_eq(axv["stdout"], pert)
    check("otop.monitor.value_divergence_caught", not caught,
          "the comparator did NOT catch a one-digit monitor divergence -> it is a rubber-stamp")
    # dedicated %f mutant: a tia-gain float scaled 2x MUST exceed the float tolerance (proves the %2.1f is not rubber)
    if mut:
        print("== otop monitor MUTANT (tia-gain float 2x): the float-aware comparison MUST catch it")
        axm = _run_otop_monitor(a, build, workroot, "omon_mm", rich, our_elf=mut)
        ok, det = float_aware_stdout_eq(axv["stdout"], axm["stdout"])
        print("      " + det)
        check("otop.monitor.tia_mutant.caught", not ok,
              "the 2x tia-gain mutant did NOT exceed the float tolerance -> the comparison is a rubber-stamp")


def _flip_last_digit(s):
    """return a copy of s with its last ASCII digit changed (positive-control perturbation), or None if none"""
    for i in range(len(s) - 1, -1, -1):
        if 0x30 <= s[i] <= 0x39:
            return s[:i] + bytes([0x30 + ((s[i] - 0x30 + 1) % 10)]) + s[i + 1:]
    return None


def control_otop_groups(a, build, workroot, our):
    print("== otop formatted groups range/fusing/alarms OURS vs vendor (ioctl stream + stdout EXACT; +value control)")
    for group, (arg, iocs, scenarios) in OTOP_GROUP_SPECS.items():
        for name, fix in scenarios.items():
            axv = _run_otop_group(a, build, workroot, "og_v_%s_%s" % (group, name), arg, fix)
            axo = _run_otop_group(a, build, workroot, "og_o_%s_%s" % (group, name), arg, fix, our_elf=our)
            if not ioctl_evidence(axv):
                broken("otop %s vendor recorded no ioctls for %r (fakedev injection failed)" % (group, name))
            check("otop.%s.%s.ioctl_stream_exact" % (group, name), axv["primary"] == axo["primary"],
                  "A=%r B=%r" % (_short(axv["primary"]), _short(axo["primary"])))
            for ax in ("stderr", "rc", "files", "stub"):
                check("otop.%s.%s.%s_exact" % (group, name, ax), axv[ax] == axo[ax])
            ok, det = float_aware_stdout_eq(axv["stdout"], axo["stdout"])
            if not ok:
                print("      stdout DIFF  " + det)
            check("otop.%s.%s.stdout_exact" % (group, name), ok,
                  "OUR %s group diverges from the vendor on %r" % (group, name))
        # POSITIVE CONTROL on the RICH scenario: a one-digit perturbation of the vendor output MUST be caught
        axv = _run_otop_group(a, build, workroot, "og_pc_%s" % group, arg, scenarios["rich"])
        pert = _flip_last_digit(axv["stdout"])
        if pert is None:
            broken("otop %s rich output has no digit to perturb (positive control cannot run)" % group)
        caught, _d = float_aware_stdout_eq(axv["stdout"], pert)
        check("otop.%s.value_divergence_caught" % group, not caught,
              "the comparator did NOT catch a one-digit divergence -> it is a rubber-stamp for %s" % group)


def control_otop_status(a, build, workroot, our, mut):
    control_otop_status_comparator()
    scenarios, finite = _otop_status_fixtures()
    print("== otop status (1) OURS vs vendor (ioctl stream + non-float bytes EXACT; the dBm/mW %f within §G tol)")
    for name, fix in scenarios:
        axv = _run_otop_status(a, build, workroot, "ost_v_" + name, fix)
        axo = _run_otop_status(a, build, workroot, "ost_o_" + name, fix, our_elf=our)
        if not ioctl_evidence(axv):
            broken("otop status vendor recorded no ioctls for %r (fakedev injection failed)" % name)
        check("otop.status.%s.ioctl_stream_exact" % name, axv["primary"] == axo["primary"],
              "A=%r B=%r" % (_short(axv["primary"]), _short(axo["primary"])))
        for ax in ("stderr", "rc", "files", "stub"):
            check("otop.status.%s.%s_exact" % (name, ax), axv[ax] == axo[ax])
        ok, det = float_aware_stdout_eq(axv["stdout"], axo["stdout"])
        if not ok:
            print("      stdout DIFF  " + det)
        check("otop.status.%s.stdout_float_aware" % name, ok,
              "OUR status(1) diverges beyond the §G float tolerance on %r" % name)
        # the 5 rpcd regexes must parse our output exactly as they parse the vendor's
        for key, rx in RPCD_STATUS_RES.items():
            mv, mo = rx.search(axv["stdout"]), rx.search(axo["stdout"])
            gv = mv.group(1) if mv else None
            go = mo.group(1) if mo else None
            check("otop.status.%s.rpcd.%s" % (name, key), gv == go,
                  "rpcd regex %s: vendor=%r ours=%r" % (key, gv, go))
    if mut:
        print("== otop status MUTANT (dBm scaled 2x): the float-aware comparison MUST catch it")
        axv = _run_otop_status(a, build, workroot, "ost_mv", finite)
        axm = _run_otop_status(a, build, workroot, "ost_mm", finite, our_elf=mut)
        ok, det = float_aware_stdout_eq(axv["stdout"], axm["stdout"])
        print("      " + det)
        check("otop.status.mutant.caught", not ok,
              "the 2x-dBm mutant did NOT exceed the float tolerance -> the comparison is a rubber-stamp")


OUR_BINS = [
    ("--our-otop", "OUR otop batch applet (static build/mips/otop_cli_test): run the otop our-vs-vendor controls"),
    ("--our-otop-mut1", "the otop mutant that drops the 'Page: ' space (build/mips/otop_cli_test_mut1)"),
    ("--our-otop-mut2", "the otop status mutant that scales dBm wrong by 2x (build/mips/otop_cli_test_mut2): the "
                        "float-aware status comparison MUST catch it (W761 §11.5 M5-style positive control)"),
    ("--our-otop-mut3", "the otop monitor mutant that scales a tia-gain %2.1f float wrong by 2x "
                        "(build/mips/otop_cli_test_mut3): the float-aware monitor comparison MUST catch it"),
]


def run(a, build, workroot):
    control_determinism(a, build, workroot, "otop")
    control_mutant(a, build, workroot, "otop")
    control_fuzz(a, build, workroot)
    control_broken_probe(a, build, workroot)
    for k in ("our_otop", "our_otop_mut1", "our_otop_mut2", "our_otop_mut3"):  # proc / -h / -v / status / monitor
        if getattr(a, k) and not os.path.isfile(getattr(a, k)):
            broken("--%s is not a file: %s" % (k.replace("_", "-"), getattr(a, k)))
    run_toptool_controls(a, build, workroot, "otop", OTOP_SPEC,
                         os.path.realpath(a.our_otop) if a.our_otop else "",
                         os.path.realpath(a.our_otop_mut1) if a.our_otop_mut1 else "")
    if a.our_otop:   # the FORMATTED status (1) group: float-aware ours-vs-vendor + the 5 rpcd regexes + mutant
        control_otop_status(a, build, workroot, os.path.realpath(a.our_otop),
                            os.path.realpath(a.our_otop_mut2) if a.our_otop_mut2 else "")
        # the other formatted groups ported so far (W761 §12.5 PRIORITY 2): range / fusing / alarms / config
        control_otop_groups(a, build, workroot, os.path.realpath(a.our_otop))
        # monitor calibr. — the LAST otop formatted group (31-ioctl fetch + tia-gain §G float), W761 §12.5
        control_otop_monitor(a, build, workroot, os.path.realpath(a.our_otop),
                             os.path.realpath(a.our_otop_mut3) if a.our_otop_mut3 else "")
        # the INTERACTIVE tty UI (W761 §12.5): chrome frame + help + data==batch + switch/quit, vendor vs ours
        run_toptool_interactive(a, build, workroot, "otop", OTOP_SPEC, os.path.realpath(a.our_otop),
                                os.path.realpath(a.our_otop_mut1) if a.our_otop_mut1 else None)  # mut1: also NO_QUIT (W858)


def register(h):
    h.add_tool("otop", 10, "otop", OUR_BINS, run)
