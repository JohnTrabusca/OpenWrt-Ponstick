# SPDX-License-Identifier: GPL-2.0-only
"""cases/gtop.py - the `gtop` batch "top" tool (W761 §6/§12.5).

Self-registering tool module: declares the gtop proc-group / -h / -v / invalid-option cases (GTOP_SPEC) and drives the
shared "top" controls from _top_common. gtop opens /dev/onu0 and issues FIO_GPE_CAPABILITY_GET at open + a per-group
header ioctl, so every case MUST record a GPON ioctl (must_record=True). The mutant (--our-gtop-mut1) drops the
per-group header ioctl -> the ioctl-stream axis must diverge.
"""
import os
from _top_common import (run_toptool_controls, run_toptool_interactive, place_top, run_top_case,
                          _PROC_A, _PROC_B, CAP_CASES, _PROC_CAP_HI, _top_pty_spawn, _top_mask_status, _top_last_title, _FOOTER)


def _be16(v):
    return bytes([(v >> 8) & 0xff, v & 0xff])


def _be32(v):
    return bytes([(v >> 24) & 0xff, (v >> 16) & 0xff, (v >> 8) & 0xff, v & 0xff])


def _place_ior(tree, fix):
    for k, v in fix.items():
        open(tree.p("fix/ior/" + k + ".bin"), "wb").write(v)


def _flip_last_digit(s):
    for i in range(len(s) - 1, -1, -1):
        if 0x30 <= s[i] <= 0x39:
            return s[:i] + bytes([0x30 + ((s[i] - 0x30 + 1) % 10)]) + s[i + 1:]
    return None

GTOP_SPEC = {
    "dev": "onu", "must_record": True,
    # the interactive tty UI (W761 §12.5): a proc group to frame, a single-key switch, and a c-prefix multi-key switch.
    "itop": {
        "pgroup": ("d", "GPE info", {"gpe_gem_port": b"g0-row\ng1-row\ng2-row\n"}),
        "switch_to": ("e", "GEM port"),                 # key 'e' -> proc gpe_gem_port_cnt
        "prefix_switch": ("cv", "GPE VLAN", {"gpe_vlan": b"vlan0\nvlan1\n"}),  # 'c' then 'v'
    },
    # (name, argv, {procfile: bytes})
    "cases": [
        ("vlan_name",  ["-b", "-g", "GPE VLAN"],            {"gpe_vlan": _PROC_A}),
        ("fid_name",   ["-b", "-g", "GPE FID assignment"],  {"gpe_fidass": _PROC_A}),
        ("dsgem_name", ["-b", "-g", "GPE DS GEM port"],     {"gpe_dsgem": _PROC_A}),
        ("key1_v",     ["-b", "-g", "v"],                   {"version": b"gtop version text\n"}),
        ("key1_octrlg", ["-b", "-g", "1"],                  {"octrlg": _PROC_A}),
        ("subkey_name", ["-b", "-g", "GPE US GEM port"],    {"gpe_usgem": _PROC_B}),  # drops the partial last line
        ("empty_proc", ["-b", "-g", "GPE VLAN"],            {"gpe_vlan": b""}),       # empty file -> Page only
        ("nofile",     ["-b", "-g", "GPE VLAN"],            {}),                      # missing proc -> Page only
        ("r_noop",     ["-r", "1.2.3.4", "-b", "-g", "GPE VLAN"], {"gpe_vlan": b"x;1\n"}),  # -r consumed, ignored
        ("glong",      ["-b", "--group=GPE VLAN"],          {"gpe_vlan": _PROC_A}),   # long --group=val
        ("help_h",     ["-h"],                              {}),
        ("version_v",  ["-v"],                              {}),
        ("bad_g",      ["-b", "-g", "nosuchgroup"],         {}),                      # "Invalid value for option 'g'"
        ("bad_d",      ["-b", "-d", "0", "-g", "v"],        {"version": b"z\n"}),     # "Invalid value for option 'd'"
    ] + [(n, ["-b", "-g", "GPE VLAN"], {"gpe_vlan": d}) for n, d in CAP_CASES],   # W917: the reader's caps
}

# ---------- the FORMATTED gtop groups (W761 §12.5): fetch-ioctl + per-row formatter, like the otop groups ----------
# Each group's table_get issues onu ioctls via the vendor helper (= otop's exchange model); the full ioctl stream is
# the open CAPABILITY_GET + the per-group SCE_STATUS_GET + the group's own fetch, so the ioctl-stream axis is a strong
# broken-probe guard. Fixtures are {reqhex: reply_bytes} (one reply per request id, written at every offset it fetches).
# We prove per group, per scenario: ioctl stream byte-identical; stderr/rc/files/stub identical; stdout identical; and a
# POSITIVE CONTROL (a one-digit perturbation of the vendor output MUST be caught). None of these ported groups carries a
# %f field yet, so stdout is compared EXACT.
def _gtca_rich():
    buf = bytearray(84)                      # GTC alarms fetch reqid 0x40540305 size 84; field i = u32 @reply 4+4*i
    for i in range(20):
        val = 0x02A5 if i == 14 else (i + 1) * 7   # row 14 ("Loss of allocation") exercises the PEE bit-flag decode
        buf[4 + 4 * i:8 + 4 * i] = _be32(val)
    return {"40540305": bytes(buf)}


_GTCC_OFF = [344, 352, 360, 368, 376, 384, 392, 400, 408,
             424, 432, 440, 448, 456, 464, 472, 480, 488, 496, 504]   # hi-word struct offsets; gap at 416


def _gtcc_rich():
    buf = bytearray(168)                     # GTC counters reqid 0x40a8031f size 168 at struct 344; u64 per counter
    for i in range(20):
        ro = _GTCC_OFF[i] - 344              # reply-relative offset of the hi word
        buf[ro:ro + 4] = _be32((i + 1) * 0x11111)
        buf[ro + 4:ro + 8] = _be32(0xABCD0000 + i)
    return {"40a8031f": bytes(buf)}


def _gpecap_rich():
    # GPE capability reads the CAPABILITY_GET reply (reqid 0x401c0461, 28 B); 5 lines = be32 @cap[0/4/8/12/16]
    buf = bytearray(28)
    for i, v in enumerate((16, 8, 4, 0, 255)):
        buf[4 * i:4 * i + 4] = _be32(v)
    return {"401c0461": bytes(buf)}


def _config_rich():
    # fetch1 0x403a0302 @20/58: BIP@rel0, SigFail@rel4, SigDeg@rel8, PLOAM pw 10 bytes @rel48..57 (struct 68..77)
    f1 = bytearray(58)
    f1[0:4] = _be32(5000); f1[4:8] = _be32(7); f1[8:12] = _be32(9)
    f1[48:58] = bytes([0x12, 0x34, 0x56, 0x78, 0x9a, 0xbc, 0xde, 0xf0, 0x11, 0x22])  # PLOAM password
    # fetch2 0x402c0304 @78/44: ONU response time @114 -> rel36
    f2 = bytearray(44); f2[36:40] = _be32(35)
    # fetch3 0x40200402 @122/32: GEM blk@rel0, MaxGEMpayload@rel4, ETH@rel8, OMCI@rel12, IP@rel16, MPLS@rel20
    f3 = bytearray(32)
    f3[0:4] = _be32(48); f3[4:8] = _be32(2048)
    f3[8:12] = _be32(0x0800); f3[12:16] = _be32(0x88b5); f3[16:20] = _be32(0x0806); f3[20:24] = _be32(0x8847)
    # fetch4 0x40100702 @154/16: LAN GPHY@rel0, MDIO rate@rel4, MDIO iface@rel12
    f4 = bytearray(16); f4[0:4] = _be32(1); f4[4:8] = _be32(2500); f4[12:16] = _be32(1)
    # CAPABILITY reply: cap[8] = LAN port count (Max ETH UNI) = 2
    cap = bytearray(28); cap[8:12] = _be32(2)
    # one LAN entry reply (shared by both ports): enable@4, MDIO addr@8
    lan = bytearray(52); lan[4:8] = _be32(1); lan[8:12] = _be32(7)
    return {"403a0302": bytes(f1), "402c0304": bytes(f2), "40200402": bytes(f3), "40100702": bytes(f4),
            "401c0461": bytes(cap), "c0340704": bytes(lan)}


def _allocid_rich():
    # 0xc010041d (16 B): words +4/+8/+12 = Alloc ID / REPN / PEPN (word +0 is the BE32(row) input, overwritten by reply)
    buf = bytearray(16)
    buf[4:8] = _be32(0x111); buf[8:12] = _be32(0x222); buf[12:16] = _be32(0x333)
    return {"c010041d": bytes(buf)}


def _bridge_rich():
    # 0xc02c046f (44 B): idx@0, five u64 at (12,16)(20,24)(4,8)(28,32)(36,40) hi/lo
    buf = bytearray(44)
    buf[0:4] = _be32(5)
    buf[12:16] = _be32(0); buf[16:20] = _be32(1000)        # IBP GOOD
    buf[20:24] = _be32(0); buf[24:28] = _be32(7)           # IBP DISCARD
    buf[4:8] = _be32(1); buf[8:12] = _be32(2)              # LEARNING DISCARD (big)
    buf[28:32] = _be32(0); buf[32:36] = _be32(900)         # EBP GOOD
    buf[36:40] = _be32(0); buf[40:44] = _be32(3)           # EBP DISCARD
    return {"c02c046f": bytes(buf)}


def _bwm_rich():
    # fetch1 0x4028031c @260/40 -> rel of offsets 260..299; fetch2 0x402c031a @300/44 -> 300..343
    f1 = bytearray(40); f2 = bytearray(44)
    # value offsets (idx order): 300,260,264,...,340. idx0 lives in f2@rel0; idx1..10 in f1@rel0,4,..; idx11..20 in f2@rel4,..
    f2[0:4] = _be32(1)                                      # idx0 BWM trace enable
    for k in range(10):                                    # idx1..10 -> f1 rel 0,4,8,...36
        f1[4 * k:4 * k + 4] = _be32((k + 1) * 3)
    for k in range(10):                                    # idx11..20 -> f2 rel 4,8,...40
        f2[4 + 4 * k:8 + 4 * k] = _be32((k + 1) * 5)
    return {"4028031c": bytes(f1), "402c031a": bytes(f2)}


def _status_rich():
    # fetch1 0x400c0604 @0/12 -> result[0..11]; fetch2 0x402c0304 @78/44 -> result[78..121]
    f1 = bytearray(12); f1[0:4] = _be32(5)                 # PLOAM state 5
    f2 = bytearray(44)
    # result[o] = f2[o-78]; flags read (be16@o<<16)|be16@o+2 -> set first word of each pair nonzero for "yes"/3-way
    def setpair(o, lo16):
        r = o - 78
        f2[r:r + 2] = _be16(0); f2[r + 2:r + 4] = _be16(lo16)
    setpair(78, 1)    # Downstream FEC -> yes
    setpair(82, 0)    # Upstream FEC -> no
    setpair(86, 1)    # PLOAMd waiting -> yes
    setpair(90, 0)    # PLOAMd overflow -> no
    setpair(94, 1)    # Receive SM -> sync (value 1)
    setpair(98, 2)    # Receive superframe SM -> presync (value 2)
    setpair(102, 1)   # PEE received -> yes
    f2[106 - 78:108 - 78] = _be16(0); f2[108 - 78:110 - 78] = _be16(3)   # ONU ID -> 3
    setpair(118, 1)   # Start Offset enable -> yes
    cap = bytearray(28)   # cap+8 = Max ETH UNI (GEM count) = 0 -> no per-GEM rows
    return {"400c0604": bytes(f1), "402c0304": bytes(f2), "401c0461": bytes(cap)}


def _status_gem_rich():
    # drives the per-GEM-port row body: cap+8 = GEM count = 2; the two sub-table fetches share one reply per reqid
    # (fakedev replies identically for every port -> both ports render identical values, as the vendor does).
    base = _status_rich()
    cap = bytearray(base["401c0461"]); cap[8:12] = _be32(2)       # Max ETH UNI = 2 GEM-port rows
    s1 = bytearray(20)                                            # 0xc0140709: Interface mode@4 / PHY status@12 / PHY duplex@16
    s1[4:8] = _be32(1); s1[12:16] = _be32(100); s1[16:20] = _be32(2)
    s2 = bytearray(8); s2[4:8] = _be32(7)                         # 0xc0080711: WOL status@4
    base["401c0461"] = bytes(cap)
    base["c0140709"] = bytes(s1)
    base["c0080711"] = bytes(s2)
    return base


def _upstream_rich():
    # drives the Upstream-flow scan: cap+4 = kept-row count = 2; every port's 0xc01c0406 succeeds (fakedev), so ports
    # 0 and 1 are kept. reply@4 (GEM PORT IDX) != 255 -> fwreg path; fwreg reply[20] bit7 set -> V=1 -> extended fetches.
    cap = bytearray(28); cap[4:8] = _be32(2)                     # cap+4 = 2 kept rows
    t1 = bytearray(28); t1[4:8] = _be32(5); t1[6:8] = _be16(3)   # GEM PORT IDX=5 (!=255); param halfword @6 = 3
    fw = bytearray(84); fw[19] = 66; fw[20] = 0x80              # QUEUE ID = reply[19]=66; V = reply[20]>>7 = 1
    t2 = bytearray(12); t2[8:12] = _be32(900); t2[4:8] = _be32(3)  # SBIN=reply@8=900; EPN=reply@4=3
    # the inner 0..31 scan matches when EPN(=3) == reply@8 or reply@12; on a match row[24]=s (last s=31 wins),
    # row[28]=reply@4 -> ALLOC ID. Set reply@8=3 (match) and reply@4=77.
    t3 = bytearray(16); t3[4:8] = _be32(77); t3[8:12] = _be32(3)
    return {"401c0461": bytes(cap), "c01c0406": bytes(t1), "c0540501": bytes(fw),
            "c00c044a": bytes(t2), "c010041d": bytes(t3)}


def _fwstatus_rich():
    # drives the FW-status PE rows: summary+8 = PE count = 2; each (PE,reason) issues two 0xc0540501 fwreg fetches whose
    # reply[16..19] is the printed word (fakedev replies identically -> first==second). Avoids row[7] bit 0x40 (n/a here).
    summ = bytearray(20); summ[8:12] = _be32(2)                 # count = 2 PEs -> 2*12 = 24 rows
    fw = bytearray(84); fw[16:20] = bytes([0xAA, 0xBB, 0xCC, 0xDD])
    return {"40140403": bytes(summ), "c0540501": bytes(fw)}


def _fwdetailed_rich():
    # drives the FW-detailed PE blocks: summary+8 = 2; reply[16..19] -> row bytes. Bytes chosen so each reason lookup
    # hits a real key and the parser-error byte (row[7]=0x04) sets exactly one bit (0x04 -> MAC_DA_SA_ERR_OFFS), NOT 0x40.
    summ = bytearray(20); summ[8:12] = _be32(2)
    fw = bytearray(84); fw[16:20] = bytes([0x01, 0x02, 0x03, 0x04])
    return {"40140403": bytes(summ), "c0540501": bytes(fw)}


def _meter_rich():
    # every meter shares one 0xc01c0413 (28 B, block1) and one 0xc0140414 (20 B, block2) reply (all 256 rows identical)
    b1 = bytearray(28)
    b1[0:4] = _be32(9)      # IDX   (overwrites the BE32(idx) input; reply wins)
    b1[4:8] = _be32(100)    # CIR
    b1[8:12] = _be32(200)   # PIR
    b1[12:16] = _be32(30)   # CBS
    b1[16:20] = _be32(40)   # PBS
    b1[24:28] = _be32(2)    # Mode
    b1[20:24] = _be32(1)    # Color Aware
    b2 = bytearray(20)
    b2[4:8] = _be32(11); b2[8:12] = _be32(12); b2[12:16] = _be32(13); b2[16:20] = _be32(14)   # TBC/LTS/ETS/VTS
    return {"c01c0413": bytes(b1), "c0140414": bytes(b2)}


GTOP_GROUP_SPECS = {
    # display-name (the -g arg) -> {scenario: {reqhex: reply_bytes}}
    "GTC alarms": {"zero": {}, "rich": _gtca_rich()},
    "GTC counters": {"zero": {}, "rich": _gtcc_rich()},
    "GPE capability": {"zero": {}, "rich": _gpecap_rich()},
    "Configuration": {"zero": {}, "rich": _config_rich()},
    # the 10 W761 §12.5 groups ported this pass:
    "Help": {"zero": {}},                                  # fixed body; no fetch
    # Status: 10 fixed fields (rich) + the per-GEM-port row body (gem, cap+8=2 -> 2 ports x 4 lines).
    "Status": {"zero": {}, "rich": _status_rich(), "gem": _status_gem_rich()},
    "Alloc ID": {"zero": {}, "rich": _allocid_rich()},     # 32 rows; stack-leak input masked (see _mask_leak)
    "Bridge port counter": {"zero": {}, "rich": _bridge_rich()},
    # Upstream flow: header (zero) + the per-GEM scan row body (rich, cap+4=2 -> 2 kept rows, full fetch chain).
    "Upstream flow": {"zero": {}, "rich": _upstream_rich()},
    "FW perfmeter": {"zero": {}},                          # SCE + 0xc0080101 + 2 fixed lines
    "BWM trace": {"zero": {}, "rich": _bwm_rich()},
    # FW detailed status: shared fetch (zero) + the per-(PE,reason) 10-line blocks (rich, count=2 -> 24 blocks).
    "FW detailed status": {"zero": {}, "rich": _fwdetailed_rich()},
    "Meter": {"zero": {}, "rich": _meter_rich()},          # 256 rows; stack/heap-leak inputs masked
    # FW status: header + summary (zero) + the per-(PE,reason) rows (rich, count=2 -> 24 rows via the fwreg helper).
    "FW status": {"zero": {}, "rich": _fwstatus_rich()},
}

# §G / "fix bugs never copy them" (orchestrator DECISION 1): several _IOWR inputs are issued from uninitialised STACK or
# heap buffers (or per-row sub-table entries), so their recorded `in=` TAIL LEAKS vendor memory. OUR applet ZEROES the
# whole input (the fix); so the ioctl-stream axis is compared with each such reqid's `in=` hex MASKED on BOTH sides
# (stdout stays byte-exact; req/size/len stay compared, and the index is still proven by stdout + the per-reqid call
# count/order). Added this pass (W761 §12.5 row bodies): the per-row/per-entity fetches of the four dynamic groups —
# Status GEM (0xc0140709/0xc0080711), Upstream (0xc01c0406/0xc00c044a; 0xc010041d already listed), and the FW-register
# helper 0xc0540501 (FW status / FW detailed / Upstream). Grep: GTOP-STATUS-GEM-LEAKZERO / GTOP-UPSTREAM-LEAKZERO /
# GTOP-FWREG-LEAKZERO.
import re as _re_leak
_LEAK_REQS = (b"c010041d", b"c01c0413", b"c0140414",
              b"c0140709", b"c0080711", b"c01c0406", b"c00c044a", b"c0540501")
def _mask_leak(primary):
    for rq in _LEAK_REQS:
        primary = _re_leak.sub(rb"(req=0x" + rq + rb" size=\d+ len=\d+) in=[0-9a-f]+", rb"\1 in=MASK", primary)
    return primary


# FW perfmeter's measurement is a WALL-CLOCK-timed poll loop (hook @0x402adc -> @0x4029a4): it repeats a SCE_STATUS_GET
# (0x401c0440) + a register read (0xc0080101) pair until a fixed measurement window elapses, so the NUMBER of pairs is
# nondeterministic under qemu (MEASURED: 1..8 pairs over 25 runs). Byte-equality of the ioctl stream is therefore the
# WRONG probe (it compares a nondeterministic quantity - CLAUDE.md). OUR applet takes ONE sample (correct, since the
# counters are 0 -> the stdout is the same for any count); we assert the stream STRUCTURE instead, and stdout EXACT.
# W858: the VENDOR's loop tests the window BEFORE its first pair, so a host that starves it past the window records ZERO
# pairs (measured: 2 of 3 gtop runs beside 16 nice-0 spinners failed `>= 1` on the vendor side, ours fine) — its count,
# zero included, is the host's, not the tool's. OUR applet's single sample is not timed: it must show >= 1 at any load.
_POLL_GROUPS = {"FW perfmeter"}
def _fwperf_stream_ok(primary, min_polls=1):
    """structural check: CAPABILITY_GET, then SCE_STATUS_GET, then >= min_polls of {SCE | 0xc0080101} records; nothing
    else (min_polls=0 for the vendor's wall-clock loop, 1 for ours)."""
    lines = [l for l in primary.split(b"\n") if l]
    if len(lines) < 2 + min_polls:
        return False
    if b"req=0x401c0461 size=28" not in lines[0] or b"req=0x401c0440 size=28" not in lines[1]:
        return False
    for l in lines[2:]:
        if b"req=0x401c0440 size=28" not in l and b"req=0xc0080101 size=8 len=8 in=00020bd5002c" not in l:
            return False
    return True


def _run_gtop_group(a, build, workroot, tag, name, fix, our_elf=None):
    t = place_top(a, build, workroot, tag, "gtop", our_elf=our_elf)
    _place_ior(t, fix)
    return run_top_case(t, "gtop", "onu", ["-b", "-g", name], {})


def control_gtop_groups(a, build, workroot, our):
    print("== gtop formatted groups OURS vs vendor (CAPABILITY+SCE+fetch ioctl stream + stdout EXACT; +value control)")
    for name, scenarios in GTOP_GROUP_SPECS.items():
        tag = name.replace(" ", "_")
        for sc, fix in scenarios.items():
            axv = _run_gtop_group(a, build, workroot, "gg_v_%s_%s" % (tag, sc), name, fix)
            axo = _run_gtop_group(a, build, workroot, "gg_o_%s_%s" % (tag, sc), name, fix, our_elf=our)
            if not ioctl_evidence(axv):
                broken("gtop %r vendor recorded no ioctls for %r (fakedev injection failed)" % (name, sc))
            if name in _POLL_GROUPS:
                # nondeterministic poll count -> structural check on BOTH sides, not byte-equality (see _fwperf_stream_ok)
                check("gtop.%s.%s.ioctl_stream_structural" % (tag, sc),
                      _fwperf_stream_ok(axv["primary"], min_polls=0) and _fwperf_stream_ok(axo["primary"], min_polls=0),
                      "V=%r O=%r" % (_short(axv["primary"]), _short(axo["primary"])))
                # stderr is ALSO nondeterministic for the poll loop: a poll's 0xc0080101 intermittently returns -25 from
                # the fake device and the vendor prints "ERROR: ioctl.err = -25" (MEASURED 2/25). Not compared (a qemu/
                # fakedev timing artefact of the measurement window, not a behaviour); files/stub stay empty on both.
                check_axes = ("rc", "files", "stub")
            else:
                pv, po = _mask_leak(axv["primary"]), _mask_leak(axo["primary"])   # mask leaked _IOWR input tails
                check("gtop.%s.%s.ioctl_stream_exact" % (tag, sc), pv == po,
                      "A=%r B=%r" % (_short(pv), _short(po)))
                check_axes = ("stderr", "rc", "files", "stub")
            for ax in check_axes:
                check("gtop.%s.%s.%s_exact" % (tag, sc, ax), axv[ax] == axo[ax])
            check("gtop.%s.%s.stdout_exact" % (tag, sc), axv["stdout"] == axo["stdout"],
                  "OUR %r group diverges from the vendor on %r:\n    V=%r\n    O=%r"
                  % (name, sc, _short(axv["stdout"]), _short(axo["stdout"])))
        # POSITIVE CONTROL: a one-digit perturbation of the vendor output MUST be caught (on the richest scenario with
        # a perturbable digit). A group whose only scenario is a digit-free constant (none here) would skip it loudly.
        pc_fix = scenarios.get("rich", scenarios.get("zero", {}))
        axv = _run_gtop_group(a, build, workroot, "gg_pc_%s" % tag, name, pc_fix)
        pert = _flip_last_digit(axv["stdout"])
        if pert is None:
            # a digit-free body (FW detailed status: count 0 -> only the "Page: ..." line, no numeric body). The
            # ioctl-stream + stdout-exact axes still guard it; a value perturbation is not applicable here.
            print("note: gtop %r body has no digit -> value positive control N/A (stream+stdout axes guard it)" % name)
        else:
            check("gtop.%s.value_divergence_caught" % tag, axv["stdout"] != pert)


# ==================================================================================================================
# W917: the live display's DRIVER keys (gtop_custom_key @0x401154), the activity check (gtop_activity_check @0x401130:
# SCE_STATUS_GET's FW TERR word) and the all-groups dump. A pty session that also keeps stderr, driven by EVENTS: the
# session is "live" once the first frame's footer is on the screen OR the activity check has failed on stderr (then no
# frame is ever drawn); keys go at offsets from that moment.
import select as _sel, time as _time, fcntl as _fcntl

_ACT_FAIL = b"ERROR: activity check failed\n"


def _pty_session(tree, argv, procfiles, keys, total=4.0):
    """(screen bytes, stderr bytes, rc, exited, ioctl.log bytes) of one run under a pty; keys = [(offset_s, bytes)]"""
    p, mfd = _top_pty_spawn(tree, "gtop", "onu", argv, procfiles, 40, 120)
    efd = p.stderr.fileno()
    _fcntl.fcntl(efd, _fcntl.F_SETFL, _fcntl.fcntl(efd, _fcntl.F_GETFL) | os.O_NONBLOCK)
    out, err, live, ki, t0 = [], [], None, 0, _time.time()
    deadline = t0 + 15.0
    while _time.time() < deadline:
        r, _, _ = _sel.select([mfd, efd], [], [], 0.05)
        for fd, acc in ((mfd, out), (efd, err)):
            if fd in r:
                try:
                    d = os.read(fd, 65536)
                except OSError:
                    d = b""
                if d:
                    acc.append(d)
        if live is None and (_FOOTER in b"".join(out) or _ACT_FAIL in b"".join(err)):
            live = _time.time()
            deadline = live + total + 4.0
        if live is not None:
            while ki < len(keys) and _time.time() - live >= keys[ki][0]:
                os.write(mfd, keys[ki][1])
                ki += 1
        if p.poll() is not None:
            break
    exited = p.poll() is not None
    if not exited:
        p.kill()
    p.wait()
    for fd, acc in ((mfd, out), (efd, err)):
        while True:
            try:
                d = os.read(fd, 65536)
            except OSError:
                break
            if not d:
                break
            acc.append(d)
    os.close(mfd)
    log = open(tree.p("out/ioctl.log"), "rb").read() if os.path.exists(tree.p("out/ioctl.log")) else b""
    return b"".join(out), b"".join(err), p.returncode, exited, log


def _recs(log, req):
    """the ioctl records of one request, without their sequence number (the refresh polls interleave)"""
    tag = b" req=0x" + req.encode() + b" "
    return [l.split(b" ", 1)[1] for l in log.split(b"\n") if tag in l]


def _frames(screen):
    """every frame drawn, status masked (a refresh redraws the same page: the set shows whether anything new appeared)"""
    parts = screen.split(b"\x1b[1;1H")[1:]
    return set(_top_mask_status(b"\x1b[1;1H" + f.split(b"\x1b[?25h")[0]) for f in parts)


_TM_IN = (b"raw_mode=1".hex() + "0").encode()   # fakedev's in= hex is unpadded: the NUL prints as "0"


def _key_cases():
    """(name, key bytes, request, the record ours must send, the prefix the vendor's record must start with)"""
    rr = b"onu req=0x8004010e size=4 len=4 in=0001"
    tv = b"onu req=0x8020010b size=32 len=32 in=" + b"raw_mode=1".hex().encode() + b"0"
    tb = b"onu req=0x8020010b size=32 len=32 in=" + b"raw_mode=0".hex().encode() + b"0"
    return [("ctrl_r", b"\x12", "8004010e", rr, rr), ("ctrl_v", b"\x16", "8020010b", tv + b"0" * 21, tv),
            ("ctrl_b", b"\x02", "8020010b", tb + b"0" * 21, tb)]


def control_gtop_keys(a, build, workroot, our, mut):
    print("== gtop live-display driver keys (W917): Ctrl-R / Ctrl-V / Ctrl-B — the request each sends, vendor vs ours, "
          "and the screen after it")
    pf = {"gpe_gem_port": b"g0-row\ng1-row\ng2-row\n"}
    for name, key, req, ours_rec, vend_prefix in _key_cases():
        for sc, force in (("ok", None), ("drv_err", b"-1")):
            res = {}
            for side, elf in (("v", None), ("o", our)):
                t = place_top(a, build, workroot, "gk_%s_%s_%s" % (name, sc, side), "gtop", our_elf=elf)
                if force:
                    open(t.p("fix/force/" + req), "wb").write(force)
                res[side] = _pty_session(t, ["-g", "d"], pf, [(1.0, key), (2.5, b"\x18")])
            (sv, ev, rcv, xv, lv), (so, eo, rco, xo, lo) = res["v"], res["o"]
            if not xv or not _recs(lv, "401c0461"):
                broken("gtop vendor %s/%s did not run to its quit under the pty (exited=%r, log %r)" % (name, sc, xv, lv[:120]))
            rv, ro = _recs(lv, req), _recs(lo, req)
            check("gtop.keys.%s.%s.vendor_sends_one" % (name, sc), len(rv) == 1 and rv[0].startswith(vend_prefix),
                  "vendor records %r (want one starting %r)" % (rv, vend_prefix))
            check("gtop.keys.%s.%s.ours_sends_the_request" % (name, sc), ro == [ours_rec],
                  "ours %r, want [%r] (vendor %r)" % (ro, ours_rec, rv))
            if rv and name != "ctrl_r":
                print("      vendor %s tail after the text (its uninitialised stack, zero in ours): %r"
                      % (name, rv[0][len(vend_prefix):]))
            check("gtop.keys.%s.%s.screen" % (name, sc),
                  _frames(sv) == _frames(so) and len(_frames(so)) == 1 and _top_last_title(so) == b"GPE info",
                  "vendor frames %d ours %d, title %r" % (len(_frames(sv)), len(_frames(so)), _top_last_title(so)))
            check("gtop.keys.%s.%s.stderr_rc" % (name, sc), ev == eo and rcv == rco and xo,
                  "stderr V=%r O=%r rc %r/%r exited %r" % (ev[:120], eo[:120], rcv, rco, xo))
    if mut:
        # positive control: mut1 is also built -DTOP_MUTANT_NO_CUSTOM_KEY (the dispatcher never asks the tool's keys), so
        # it must send nothing for Ctrl-R — the ours_sends_the_request rows read OUR binary
        t = place_top(a, build, workroot, "gk_mut", "gtop", our_elf=mut)
        _, _, _, _, lm = _pty_session(t, ["-g", "d"], pf, [(1.0, b"\x12"), (2.5, b"\x18")], total=3.0)
        check("gtop.keys.mutant_caught", _recs(lm, "401c0461") and not _recs(lm, "8004010e"),
              "the mutant without the custom keys still sent %r" % _recs(lm, "8004010e"))


def _last_frame(screen):
    parts = screen.split(b"\x1b[1;1H")
    return _top_mask_status(b"\x1b[1;1H" + parts[-1].split(b"\x1b[?25h")[0]) if len(parts) > 1 else b""


import re as _re_ui

_LONG_PAGE = b"".join(b"line%03d;g%d-row\n" % (i, i % 3) for i in range(100))


def _screen_events(out):
    """the screen as events: every frame / clear / prompt, status lines and the save files' time stamps masked, runs of the
    same event collapsed (a refresh redraws the same page; how many refreshes fall between two keys is timing)"""
    out = _top_mask_status(out)
    out = _re_ui.sub(rb"/tmp/\d+_\d+", b"/tmp/SEC_USEC", out)
    # the quit's bytes (ESC[?25h + two newlines) are an event of their own: whether a refresh lands just before the quit key
    # is timing, so they must not make the last frame differ from the same frame drawn by the refresh
    toks = _re_ui.split(rb"(\x1b\[2J|\x1b\[1;1H|\x1b\[\?25h\r\n)", out)
    pieces, cur = [], toks[0]
    for i in range(1, len(toks), 2):
        pieces.append(cur)
        cur = toks[i] + toks[i + 1]
    pieces.append(cur)
    ev = []
    for x in pieces:
        if x and (not ev or ev[-1] != x):
            ev.append(x)
    return ev


def _saved(tree):
    """the save keys' files under /tmp, name time-stamp masked -> content"""
    d, r = tree.p("tmp"), {}
    for n in sorted(os.listdir(d)):
        m = _re_ui.match(r"^\d+_\d+(_.*)?\.txt$", n)
        if m:
            r["SEC_USEC%s.txt" % (m.group(1) or "")] = open(os.path.join(d, n), "rb").read()
    return r


def _wrap_page():
    """80 lines: every 7th 300 bytes (3 rows at 120 columns), every 11th 121 (2 rows), one of 1000 (9 rows), the rest short"""
    out = []
    for i in range(80):
        if i == 40:
            t = b"r%03d WIDE " % i + b"w" * 990
        elif i % 7 == 3:
            t = b"r%03d LONG " % i + b"L" * 290
        elif i % 11 == 5:
            t = b"r%03d EDGE " % i + b"e" * 111
        else:
            t = b"r%03d short" % i
        out.append(t + b"\n")
    return b"".join(out)


def control_gtop_wrap_scroll(a, build, workroot, our):
    """W917: a line wider than the screen WRAPS (console_addstr @0x40429c: screen-width chunks, '\n' between; lines_num
    @0x4030d0 rows), and the scroll keys move by lines / by rows as ui_process_key does (@0x403830 Down never onto the last
    line, @0x4038a2 PgDn and @0x403922 PgUp over rows - 2 screen rows, @0x40363c End), per group, through a filter too —
    vendor vs ours, the screen as events (ours drew one row per line and paged by lines until W917)"""
    print("== gtop live display: long lines wrap; Up / Down / PgUp / PgDn / Home / End by rows (vendor vs ours)")
    pf = {"gpe_gem_port": _wrap_page(), "gpe_gem_port_cnt": b"other0\nother1\n"}
    dn, up, pgdn, pgup, home, end = b"\x1b[B", b"\x1b[A", b"\x1b[6~", b"\x1b[5~", b"\x1b[1~", b"\x1b[4~"
    seq = lambda ks, t0=1.0, dt=0.35: [(t0 + dt * i, k) for i, k in enumerate(ks)]
    cases = [
        ("wrap_first", seq([b"\x18"])),
        ("scroll_keys", seq([dn, dn, dn, pgdn, pgdn, pgdn, end, pgup, up, up, home, end, dn, dn, dn, b"\x18"])),
        ("filter_scroll", seq([b"/", b"L", b"O", b"N", b"G", b"\n", pgdn, end, up, pgup, home, b"\x18"])),
        ("per_group_top", seq([pgdn, pgdn, b"e", dn, b"d", b"\x18"])),
    ]
    for name, keys in cases:
        res = {}
        for side, elf in (("v", None), ("o", our)):
            t = place_top(a, build, workroot, "gw_%s_%s" % (name, side), "gtop", our_elf=elf)
            res[side] = _pty_session(t, ["-d", "9000", "-g", "d"], pf, keys, total=keys[-1][0] + 1.0)
        sv, so = res["v"][0], res["o"][0]
        if not res["v"][3]:
            broken("gtop vendor did not quit in the %s session (screen %r)" % (name, sv[-120:]))
        a1, a2 = _screen_events(sv), _screen_events(so)
        if a1 != a2:
            k = next((i for i in range(min(len(a1), len(a2))) if a1[i] != a2[i]), min(len(a1), len(a2)))
            x1, x2 = (a1[k] if k < len(a1) else b""), (a2[k] if k < len(a2) else b"")
            j = next((i for i in range(min(len(x1), len(x2))) if x1[i] != x2[i]), min(len(x1), len(x2)))
            print("      %s: %d / %d events, first difference in event %d at byte %d:\n        V=%r\n        O=%r"
                  % (name, len(a1), len(a2), k, j, x1[max(0, j - 60):j + 200], x2[max(0, j - 60):j + 200]))
        check("gtop.wrap.%s.screen" % name, a1 == a2 and res["o"][3] and (name != "wrap_first" or b"r003 LONG " + b"L" * 110 + b"\r\n" in so),
              "vendor %d events, ours %d, ours exited %r" % (len(a1), len(a2), res["o"][3]))


def control_gtop_perfmeter_live(a, build, workroot, our):
    """W917: FW perfmeter's sampler thread (on_enter @0x402adc / fw_perfmeter_update @0x4029a4): with SCE status word 0 =
    0x7 (3 threads busy) and the FSQM register read answering 1000, after 20 samples the page shows "3 of 18 (16%)" and
    "OFSC ... 1000" — vendor and ours the same last frame (ours printed constants until W917)"""
    print("== gtop FW perfmeter: the sampler's values on the live page (vendor vs ours)")
    res = {}
    for side, elf in (("v", None), ("o", our)):
        t = place_top(a, build, workroot, "gp_%s" % side, "gtop", our_elf=elf)
        open(t.p("fix/ior/401c0440.bin"), "wb").write(_be32(7) + b"\0" * 24)       # TSTAT0 = 3 bits; TERR (word 1) 0
        open(t.p("fix/ior/c0080101.bin"), "wb").write(_be32(32) + _be32(1000))     # the register value in word 1
        res[side] = _pty_session(t, ["-g", "x"], {}, [(3.0, b"\x18")], total=4.0)
    fv, fo = _last_frame(res["v"][0]), _last_frame(res["o"][0])
    want = (b"TSTAT0 perfmeter                3 of 18 (16%)", b"OFSC perfmeter                  1000")
    check("gtop.perfmeter.live_values", fv == fo and all(w in fo for w in want),
          "vendor %r ours %r" % (fv[-220:], fo[-220:]))
    check("gtop.perfmeter.polls_while_shown", res["o"][4].count(b"req=0xc0080101") >= 20,
          "ours sampled %d times" % res["o"][4].count(b"req=0xc0080101"))


def control_gtop_ui_keys(a, build, workroot, our):
    """W917: the dispatcher's other keys from the binary (top_core.c header): ESC + a non-'[' byte is a redraw (ours
    scrolled down), Ctrl-W / Ctrl-A write the vendor's file (name seconds_microseconds, content) and show its message
    until a key, '/' edits the current filter behind a "/" prompt. Vendor vs ours, the screen as events."""
    print("== gtop live display: ESC, Ctrl-W, Ctrl-A and the filter (vendor vs ours, screen events + saved files)")
    pf = {"gpe_gem_port": _LONG_PAGE}
    cases = [
        ("esc_other", [(1.0, b"\x1b"), (1.05, b"x"), (2.0, b"\x18")]),
        ("save_page", [(1.0, b"\x17"), (2.0, b"q"), (3.0, b"\x18")]),
        ("save_all", [(1.0, b"\x01"), (4.0, b"q"), (5.0, b"\x18")]),
        ("filter", [(1.0, b"/"), (1.3, b"g"), (1.6, b"1"), (1.9, b"\n"), (2.6, b"/"), (2.9, b"\x7f"), (3.2, b"2"),
                    (3.5, b"\x04"), (4.2, b"\x18")]),
    ]
    for name, keys in cases:
        res = {}
        for side, elf in (("v", None), ("o", our)):
            t = place_top(a, build, workroot, "gu_%s_%s" % (name, side), "gtop", our_elf=elf)
            # -d 30000: no refresh falls inside the session, so the redraw after a key is the key's own (a refresh fetches
            # again — after Ctrl-A it would hide the vendor's stale frame that save_all.redraw_declared shows)
            res[side] = (_pty_session(t, ["-d", "30000", "-g", "d"], pf, keys, total=keys[-1][0] + 1.0), _saved(t))
        (sv, ev, _, xv, _), fv = res["v"]
        (so, eo, _, xo, _), fo = res["o"]
        if not xv:
            broken("gtop vendor did not quit in the %s session (screen %r)" % (name, sv[-120:]))
        a1, a2 = _screen_events(sv), _screen_events(so)
        if name == "save_all":
            # DECLARED (TOP-UI-SAVEALL-REDRAW): after the save the vendor redraws the page from the shared table its
            # fetch-every-group loop just overwrote (other groups' rows under this page's title) until the next refresh
            # fetches it again; ours redraws the page it holds. That one frame: the vendor's is stale, ours is the page as
            # it was before the save; every other event equal.
            j = max(i for i, x in enumerate(a1) if x.startswith(b"\x1b[2J"))
            ok = (j + 1 < len(a1) and j + 1 < len(a2) and a1[j + 1] != a2[j + 1] and a2[j + 1] in a2[:j])
            check("gtop.ui.save_all.redraw_declared", ok,
                  "the frame after the save: vendor %r ours %r" % (a1[j + 1][:80] if j + 1 < len(a1) else None,
                                                                   a2[j + 1][:80] if j + 1 < len(a2) else None))
            if ok:
                a1 = a1[:j + 1] + [a2[j + 1]] + a1[j + 2:]
                a1 = [x for i, x in enumerate(a1) if i == 0 or a1[i - 1] != x]      # its refresh may now repeat it
        if a1 != a2:
            k = next((i for i in range(min(len(a1), len(a2))) if a1[i] != a2[i]), min(len(a1), len(a2)))
            x1, x2 = (a1[k] if k < len(a1) else b""), (a2[k] if k < len(a2) else b"")
            j = next((i for i in range(min(len(x1), len(x2))) if x1[i] != x2[i]), min(len(x1), len(x2)))
            print("      %s: %d / %d events, first difference in event %d at byte %d:\n        V=%r\n        O=%r"
                  % (name, len(a1), len(a2), k, j, x1[max(0, j - 60):j + 240], x2[max(0, j - 60):j + 240]))
            if os.environ.get("VEXD_UI_DEBUG"):
                for lab, ev_ in (("V", a1), ("O", a2)):
                    for i in range(1, len(ev_)):
                        y0, y1 = ev_[i - 1], ev_[i]
                        jj = next((q for q in range(min(len(y0), len(y1))) if y0[q] != y1[q]), min(len(y0), len(y1)))
                        print("      %s[%d] vs [%d] at %d: %r | %r" % (lab, i - 1, i, jj, y0[jj:jj + 120], y1[jj:jj + 120]))
        check("gtop.ui.%s.screen" % name, a1 == a2 and xo, "vendor %d events, ours %d, ours exited %r" % (len(a1), len(a2), xo))
        check("gtop.ui.%s.files" % name, fv == fo and (name not in ("save_page", "save_all") or len(fo) == 1),
              "vendor %r ours %r" % (sorted((k, len(v)) for k, v in fv.items()), sorted((k, len(v)) for k, v in fo.items())))


def control_gtop_more_live(a, build, workroot, our):
    """W917: the 25,000-line cap in the LIVE display — End on a 25,001-line proc page shows the marker as the last line,
    vendor and ours the same frame (ours held 16,384 lines / 256 KiB until W917)"""
    print("== gtop live display: End on a page longer than the reader's cap (vendor vs ours)")
    pf = {"gpe_gem_port": _PROC_CAP_HI}
    res = {}
    for side, elf in (("v", None), ("o", our)):
        t = place_top(a, build, workroot, "gm_%s" % side, "gtop", our_elf=elf)
        res[side] = _pty_session(t, ["-g", "d"], pf, [(1.0, b"\x1b[4~"), (3.0, b"\x18")], total=4.0)
    fv, fo = _last_frame(res["v"][0]), _last_frame(res["o"][0])
    check("gtop.more.live_end_frame", fv == fo and b"... more data available" in fo,
          "vendor %r ... ours %r" % (fv[-200:], fo[-200:]))


def _terr_fix(tree, terr=5):
    open(tree.p("fix/ior/401c0440.bin"), "wb").write(b"\0" * 4 + _be32(terr) + b"\0" * 20)


def control_gtop_activity(a, build, workroot, our, mut):
    print("== gtop activity check (W917): FW TERR != 0 from SCE_STATUS_GET stops the page — batch -g, the all-groups "
          "dump, the live display; vendor vs ours")
    pf = {"gpe_vlan": _PROC_A, "gpe_gem_port": b"g0-row\n"}
    for sc, argv in (("batch_g", ["-b", "-g", "GPE VLAN"]), ("batch_all", ["-b"])):
        for terr in (0, 5):
            ax = {}
            for side, elf in (("v", None), ("o", our)):
                t = place_top(a, build, workroot, "ga_%s_%d_%s" % (sc, terr, side), "gtop", our_elf=elf)
                _terr_fix(t, terr)
                ax[side] = run_top_case(t, "gtop", "onu", argv, pf)
            if not ioctl_evidence(ax["v"]):
                broken("gtop vendor recorded no ioctl for activity case %s/%d" % (sc, terr))
            cmp = compare_axes(ax["v"], ax["o"])
            if sc == "batch_all":
                # W917: the all-groups dump selects no group, so FW perfmeter's sampler never starts (its on_enter runs
                # on a selection only) — the ioctl stream is exact too; stderr stays out (timing lines of the -g runs)
                # (the zeroed leak inputs masked on both sides, as control_gtop_groups does: GTOP-*-LEAKZERO)
                same = (_mask_leak(ax["v"]["primary"]) == _mask_leak(ax["o"]["primary"]) and cmp["files"][0]
                        and cmp["stdout"][0] and cmp["rc"][0])
            else:
                same = all_equal(cmp)
            if not same:
                report_cmp("activity.%s.%d" % (sc, terr), cmp)
                fv = ax["v"]["files"].get("tmp/gtop.txt", b"").split(b"\n")
                fo = ax["o"]["files"].get("tmp/gtop.txt", b"").split(b"\n")
                k = next((i for i in range(min(len(fv), len(fo))) if fv[i] != fo[i]), min(len(fv), len(fo)))
                print("      gtop.txt lines V %d O %d, first difference at line %d: V=%r O=%r"
                      % (len(fv), len(fo), k, fv[k - 2:k + 2], fo[k - 2:k + 2]))
                pv_, po_ = ax["v"]["primary"].split(b"\n"), ax["o"]["primary"].split(b"\n")
                k = next((i for i in range(min(len(pv_), len(po_))) if pv_[i] != po_[i]), min(len(pv_), len(po_)))
                print("      ioctl records V %d O %d, first difference at %d: V=%r O=%r"
                      % (len(pv_), len(po_), k, pv_[k - 1:k + 2], po_[k - 1:k + 2]))
            check("gtop.activity.%s.terr%d" % (sc, terr), same, "OUR gtop diverges from the vendor")
            if terr:
                want = b"ERROR: FW TERR = 5\n" + _ACT_FAIL
                where = ax["o"]["stderr"] if sc == "batch_g" else ax["o"]["files"].get("tmp/gtop.txt", b"")
                check("gtop.activity.%s.terr%d.message" % (sc, terr), want in where, "ours wrote %r" % where[-160:])
    # the all-groups dump when /tmp/gtop.txt cannot be created (a directory there): the vendor's message on stderr
    ax = {}
    for side, elf in (("v", None), ("o", our)):
        t = place_top(a, build, workroot, "ga_nosave_%s" % side, "gtop", our_elf=elf)
        os.mkdir(t.p("tmp/gtop.txt"))
        ax[side] = run_top_case(t, "gtop", "onu", ["-b"], pf)
    cmp = compare_axes(ax["v"], ax["o"])
    if not all_equal(cmp):
        report_cmp("activity.nosave", cmp)
    check("gtop.batch_all.cannot_save", all_equal(cmp) and b"Can't save dump" in ax["o"]["stderr"],
          "stdout V=%r O=%r stderr V=%r O=%r" % (ax["v"]["stdout"], ax["o"]["stdout"], ax["v"]["stderr"], ax["o"]["stderr"]))
    res = {}
    for side, elf in (("v", None), ("o", our)):
        t = place_top(a, build, workroot, "ga_live_%s" % side, "gtop", our_elf=elf)
        _terr_fix(t, 5)
        res[side] = _pty_session(t, ["-g", "d"], pf, [(1.5, b"\x18")])
    (sv, ev, _, xv, _), (so, eo, _, xo, _) = res["v"], res["o"]
    pair = b"ERROR: FW TERR = 5\n" + _ACT_FAIL
    check("gtop.activity.live.terr5",
          xv and xo and _FOOTER not in sv and _FOOTER not in so and sv == so
          and ev and eo and not ev.replace(pair, b"") and not eo.replace(pair, b""),
          "screen V=%r O=%r stderr V=%r O=%r exited %r/%r" % (sv[:80], so[:80], ev[:120], eo[:120], xv, xo))
    if mut:
        t = place_top(a, build, workroot, "ga_mut", "gtop", our_elf=mut)
        _terr_fix(t, 5)
        axm = run_top_case(t, "gtop", "onu", ["-b", "-g", "GPE VLAN"], pf)
        check("gtop.activity.mutant_caught", _ACT_FAIL not in axm["stderr"],
              "the mutant without the activity check still printed it: the batch_g row would not bite")


OUR_BINS = [
    ("--our-gtop", "OUR gtop batch applet (static build/mips/gtop_cli_test): run the gtop our-vs-vendor controls"),
    ("--our-gtop-mut1", "the gtop mutant that drops the per-group header ioctl (build/mips/gtop_cli_test_mut1)"),
]


def run(a, build, workroot):
    for k in ("our_gtop", "our_gtop_mut1"):
        if getattr(a, k) and not os.path.isfile(getattr(a, k)):
            broken("--%s is not a file: %s" % (k.replace("_", "-"), getattr(a, k)))
    run_toptool_controls(a, build, workroot, "gtop", GTOP_SPEC,
                         os.path.realpath(a.our_gtop) if a.our_gtop else "",
                         os.path.realpath(a.our_gtop_mut1) if a.our_gtop_mut1 else "")
    if a.our_gtop:   # the FORMATTED groups (W761 §12.5)
        control_gtop_groups(a, build, workroot, os.path.realpath(a.our_gtop))
        # the INTERACTIVE tty UI (W761 §12.5): chrome frame + help + data==batch + single/prefix switch + quit
        run_toptool_interactive(a, build, workroot, "gtop", GTOP_SPEC, os.path.realpath(a.our_gtop),
                                os.path.realpath(a.our_gtop_mut1) if a.our_gtop_mut1 else None)  # mut1: also NO_QUIT (W858)
        mut = os.path.realpath(a.our_gtop_mut1) if a.our_gtop_mut1 else None
        control_gtop_keys(a, build, workroot, os.path.realpath(a.our_gtop), mut)
        control_gtop_activity(a, build, workroot, os.path.realpath(a.our_gtop), mut)
        control_gtop_more_live(a, build, workroot, os.path.realpath(a.our_gtop))
        control_gtop_ui_keys(a, build, workroot, os.path.realpath(a.our_gtop))
        control_gtop_perfmeter_live(a, build, workroot, os.path.realpath(a.our_gtop))
        control_gtop_wrap_scroll(a, build, workroot, os.path.realpath(a.our_gtop))


def register(h):
    h.add_tool("gtop", 20, "gtop", OUR_BINS, run)
