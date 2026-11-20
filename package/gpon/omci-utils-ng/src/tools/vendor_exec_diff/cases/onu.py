# SPDX-License-Identifier: GPL-2.0-only
"""cases/onu.py - the `onu` CLI front end (W761 §8/§12.4).

Self-registering tool module. OUR static applet build/mips/onu_cli_test (onu_cli.o + onu_sim.o, the --wrap=ioctl
fake /dev/onu0) is run at the fixed path "/onu" beside the vendor ELF across the CLI / -v / -h / option cases; every
axis must match, and build/mips/onu_cli_test_mut1 (no trailing space in the join) MUST diverge. onu_sim.c writes
/out/ioctl.log identically to fakedev.c so the ioctl-stream axis compares across sides.

The onu CLI (every verb is the SAME code path), plus -v and -h and the leading-option gate. Each case is ONE process
invocation: argv for the program and, for CLI verbs, a canned reply fixture keyed on the FIRST word (the "verb", exactly
how fakedev/onu_sim key it). The program is invoked at the fixed path "/onu" on BOTH sides so the usage screen's argv[0]
(`%s`) matches byte for byte. The GPON ioctl stream (/out/ioctl.log) is axis 1 — fakedev (vendor) and onu_sim (ours)
write it identically for both the CLI and the typed (version) arms.

The driver-error paths the harness CANNOT reach (documented, not a gap): the CLI driver arm always sets
exchange.error=0 and encodes errors in the REPLY TEXT (rt_gpon.h), so fakedev/onu_sim do too — the vendor's
"x.error != 0 → can't execute command" and the "ioctl.err=-1" branches are only reachable on the real driver
(one bench run, W761 §12 Done-when (e)). rc-on-driver-error is still covered via an "errorcode=-4001" reply.
"""
import os, re, shutil

ONU_CLI_FIX = {
    "ploamsg": b"errorcode=0 nStatus=O5 nOnuState=5\n",
    "onurg":   b"errorcode=0 0xBDC00108 0x000000a2\n",
    "lanpsg":  b"errorcode=0 nLan=0 bLink=1",                 # no trailing newline: exercises the +'\n'
    "badverb": b"errorcode=-4001 not available\n",            # rc 255 (reply does not start errorcode=0)
    "weird":   b"free-form reply with no errorcode field\n",  # rc 255
    "emptyv":  b"",                                           # empty reply: rc 255, prints just '\n'
    "help":    b"errorcode=0 available commands: ...\n",      # the argc<2 default verb
    "-s":      b"errorcode=0 silenced=yes\n",                 # the option-word-is-the-verb case (`onu -s ...`)
    "-f":      b"errorcode=0 logfile ok\n",                   # `onu -f FILE verb`: the joined verb is "-f"
}

# A 254-byte name is accepted (strlen < 255 -> "using log file"); a 255-byte one is rejected ("missing log
# file name"). The vendor's guard is `sltiu 255` @0x400b64 (DATA), qemu-confirmed on the shipped ELF.
LOGNAME_254 = "a" * 254
LOGNAME_255 = "a" * 255

# (name, argv). A verb with NO fixture ("nofix") exercises the missing-file reply "errorcode=-1 ".
ONU_CASES = [
    ("ploamsg",  ["ploamsg"]),
    ("onurg",    ["onurg", "32", "0xBDC00108"]),
    ("lanpsg",   ["lanpsg", "0"]),
    ("err4001",  ["badverb"]),
    ("no_ec",    ["weird"]),
    ("empty",    ["emptyv"]),
    ("missing",  ["nofix"]),
    ("noarg",    []),
    ("silence",  ["-s", "ploamsg"]),
    ("optfirst", ["-s", "onurg", "32", "0x0"]),
    ("help_h",   ["-h"]),
    ("version",  ["-v"]),
    ("bad_long", ["--badopt"]),
    ("bad_short", ["-z"]),
    # -f / --log-file argument handling (W761 §12.4 chunk 2): the "using log file %s" / "missing log file name"
    # stdout line printed during option parsing, before the CLI reply. The joined verb is the first word of the
    # raw argv join (so "-f", "-fmylog", "--log-file", "--log-file=mylog"); only "-f" has a fixture, the rest use
    # the missing-fixture "errorcode=-1 " reply -- byte-identical on both sides either way.
    ("logfile",       ["-f", "mylog", "ploamsg"]),           # using log file mylog + rc0 reply
    ("logfile_attach", ["-fmylog", "ploamsg"]),              # -fFILE: rest of the cluster is the arg
    ("logfile_long",  ["--log-file", "mylog", "ploamsg"]),   # long, separate arg
    ("logfile_longeq", ["--log-file=mylog", "ploamsg"]),     # long, =value
    ("logfile_254",   ["-f", LOGNAME_254, "ploamsg"]),       # 254 bytes: accepted
    ("logfile_toolong", ["-f", LOGNAME_255, "ploamsg"]),     # 255 bytes: "missing log file name"
    ("f_noarg",       ["-f"]),                               # short, no arg -> getopt msg, rc255, NO ioctl
    ("logfile_noarg", ["--log-file"]),                       # long, no arg -> getopt msg, rc255, NO ioctl
]


def onu_fixtures(tree):
    base = tree.p("fix/cli")
    for verb, data in ONU_CLI_FIX.items():
        open(os.path.join(base, "onu.%s.txt" % verb), "wb").write(data)
    # the FIO_ONU_VERSION_GET (0x41e00104) typed reply: 480 B, five NUL-bounded 80-byte fields (-v prints 0/80/160/240/320)
    v = bytearray(480)
    for off, s in ((0, b"7.5.1.0 driver"), (80, b"fw 1.2.3.4"), (160, b"cop 0x5"),
                   (240, b"sce 7.5.1"), (320, b"FALCON-ON")):
        v[off:off + len(s)] = s
    open(tree.p("fix/ior/41e00104.bin"), "wb").write(bytes(v))


def place_onu_vendor(a, build, workroot, tag):
    t = Tree(a, build, os.path.join(workroot, tag))
    onu_fixtures(t)
    t.put_vendor("onu", "onu", inject=True)            # the fakedev shim answers the GPON ioctls
    return t


def place_onu_ours(a, build, workroot, tag, our_elf):
    t = Tree(a, build, os.path.join(workroot, tag))
    onu_fixtures(t)
    shutil.copyfile(our_elf, t.p("onu"))               # our static musl applet (onu_sim is linked in)
    os.chmod(t.p("onu"), 0o755)
    return t


def run_onu_case(tree, argv):
    tree.reset_out()
    tree.set_mode("fixed")
    rc, out, err = run_chroot(tree, ["/onu"] + argv)
    return tree.axes(out, err, rc, "out/ioctl.log")


W855_ONU_USAGE = ("bad_long", "bad_short", "f_noarg", "logfile_noarg")


def onu_case_must_record(name):
    """Which cases MUST record a GPON ioctl (CLI + version). -h, the unknown-option cases and the -f/--log-file
    missing-argument cases exit (255 / usage) before opening the device, so they do no ioctl."""
    return name not in ("help_h", "bad_long", "bad_short", "f_noarg", "logfile_noarg")


def control_determinism_onu(a, build, workroot):
    print("== onu determinism (vendor vs vendor, every case, all six axes must match)")
    t1 = place_onu_vendor(a, build, workroot, "onu_det1")
    t2 = place_onu_vendor(a, build, workroot, "onu_det2")
    for name, argv in ONU_CASES:
        ax1 = run_onu_case(t1, argv)
        ax2 = run_onu_case(t2, argv)
        if onu_case_must_record(name) and not ioctl_evidence(ax1):
            broken("onu+shim recorded no ioctls for %r (fakedev injection failed? stderr %r)"
                   % (name, ax1["stderr"][:160]))
        cmp = compare_axes(ax1, ax2)
        if not all_equal(cmp):
            report_cmp("det." + name, cmp)
        check("onu.determinism.%s" % name, all_equal(cmp))


def control_our_onu(a, build, workroot, our):
    print("== onu OURS vs vendor (the musl CLI front end behaves like the shipped ELF, every axis, every case)")
    tv = place_onu_vendor(a, build, workroot, "onu_v")
    to = place_onu_ours(a, build, workroot, "onu_o", our)
    for name, argv in ONU_CASES:
        axv = run_onu_case(tv, argv)
        axo = run_onu_case(to, argv)
        if onu_case_must_record(name):
            if not check("onu.ours.%s.records_ioctl" % name, ioctl_evidence(axo),
                         "ours recorded no ioctl (stderr %r)" % axo["stderr"][:160]):
                continue
        cmp = compare_axes(axv, axo)
        # W855 (DEVIATIONS §G "onu / optic command line"): an unknown option or one without its value is a usage error,
        # rc 2 (the vendor: 255); the message is getopt's, the same on both sides
        may = ("rc",) if name in W855_ONU_USAGE else ()
        same = all(eq for k, (eq, _) in cmp.items() if k not in may)
        if not same:
            report_cmp("ours." + name, cmp)
        check("onu.ours.%s" % name, same,
              "OUR onu applet diverges from the vendor on case %r" % name)
        if may:
            check("onu.ours.%s.w855_rc2" % name, axo["rc"] == 2 and axv["rc"] == 255, "ours rc %r vendor %r" % (axo["rc"], axv["rc"]))


def control_onu_mutant(a, build, workroot, mut):
    # W761 §11.5 M1: a build that drops the join's trailing space MUST diverge from the vendor on the ioctl stream
    # (text=[ploamsg] vs [ploamsg ]) for a plain CLI verb. If it matched, the suite would not bite -> BROKEN PROBE.
    print("== onu MUTANT (ours drops the CLI join's trailing space): the suite MUST catch it")
    tv = place_onu_vendor(a, build, workroot, "onu_mut_v")
    tm = place_onu_ours(a, build, workroot, "onu_mut_m", mut)
    axv = run_onu_case(tv, ["ploamsg"])
    axm = run_onu_case(tm, ["ploamsg"])
    cmp = compare_axes(axv, axm)
    report_cmp("mut", cmp)
    check("onu.mutant.caught", not all_equal(cmp),
          "the no-trailing-space mutant did NOT diverge from the vendor -> the suite would not bite")
    check("onu.mutant.on_ioctl_stream", not cmp["primary"][0],
          "the mutant must change the recorded command text (the ioctl-stream axis)")


# ------------------------------------------------------------------ SCE table dumps (W761 §8; #589) ----------
# `onu <xml_table|json_table> <table> <index>` dumps a GPE SCE (classification) table via FIO_GPE_TABLE_ENTRY_READ
# (0xc0540504, 84 B). OUR src/onu_cli/onu_sce.c is a schema-driven generator (per-bit field schema extracted from
# the vendor ELF); it must be byte-identical to the shipped `onu` ELF on stdout AND the GPON ioctl stream, for all
# 48 tables, both modes, index-N and index -1 ("dump all").
#
# The fixed 84-byte entry fixture every SCE read is answered with (incrementing bytes -> each field's bits are
# exercised; the driver returns the entry at reply offset 16). onu_sim/fakedev serve it for req 0xc0540504.
SCE_FIX = bytes((i & 0xff) for i in range(84))

# table name -> GPE table id (the first 4 request bytes, big-endian), DATA from the vendor ELF's xml dispatch table.
SCE_TID = {
    "gpe_ds_gem_port_table": 25,
    "gpe_us_gem_port_table": 33,
    "gpe_fwd_id_table": 1,
    "gpe_fwd_id_masked_table": 6,
    "gpe_fwd_id_hash_table": 2,
    "gpe_bridge_port_table": 65,
    "gpe_tagging_filter_table": 17,
    "gpe_vlan_table": 18,
    "gpe_extended_vlan_table": 41,
    "gpe_vlan_rule_table": 42,
    "gpe_vlan_treatment_table": 43,
    "gpe_pmapper_table": 66,
    "gpe_short_fwd_hash_table": 9,
    "gpe_short_fwd_table_mac": 10,
    "gpe_short_fwd_alternate_table_mac": 12,
    "gpe_short_fwd_table_mac_mc": 10,
    "gpe_short_fwd_table_ip": 10,
    "gpe_short_fwd_table_ip_mc": 10,
    "gpe_ipv6_reduction_hash_table": 26,
    "gpe_ipv6_reduction_table": 27,
    "gpe_ds_mc_ip_source_filter_table": 34,
    "gpe_learning_limitation_table": 11,
    "gpe_l4_filter_table": 44,
    "gpe_lan_port_table": 67,
    "gpe_pcp_decoding_table": 69,
    "gpe_dscp_decoding_table": 70,
    "gpe_pcp_encoding_table": 71,
    "gpe_dscp_encoding_table": 72,
    "gpe_exception_table": 78,
    "gpe_redirection_table": 73,
    "gpe_mac_filter_table": 19,
    "gpe_bridge_table": 76,
    "gpe_ethertype_exception_table": 79,
    "gpe_ethertype_filter_table": 3,
    "gpe_enqueue_table": 68,
    "gpe_vlan_start_id_table": 74,
    "gpe_acl_filter_table_lane0": 45,
    "gpe_acl_filter_table_lane0_ternary": 46,
    "gpe_acl_filter_table_lane1": 20,
    "gpe_acl_filter_table_lane1_ternary": 21,
    "gpe_acl_filter_table_lane2": 28,
    "gpe_acl_filter_table_lane2_ternary": 29,
    "gpe_acl_filter_table_lane3": 4,
    "gpe_acl_filter_table_lane3_ternary": 5,
    "gpe_counter_table": 35,
    "gpe_vlan_metering_table": 36,
    "gpe_status_table": 77,
    "gpe_constants_table": 64,
}

# EXPECT'd divergence (DEVIATIONS §G class): the FIRST table-read's request buffer TAIL (bytes [12..esize)) is
# uninitialised stack in the vendor (it fills only the 12-byte header table_id/flag/index; the driver overwrites the
# rest with the reply). We zero it (do not reproduce a stack leak). So on the FIRST read line only, we keep the
# 12-byte header (verified to match) and mask the tail on BOTH sides; every later read reuses the buffer (reply echo,
# byte-identical) exactly like the vendor.
def _sce_hdr_hex(tid, idx):
    b = tid.to_bytes(4, "big") + (1).to_bytes(4, "big") + ((idx) & 0xffffffff).to_bytes(4, "big")
    return b"".join(b"%x" % x for x in b)       # unpadded %x per byte, exactly as fakedev/onu_sim record


def _sce_mask_first(log, tid, first_idx):
    """Return (masked_log, header_ok). The first read line's `in=<hex>` is replaced by `in=<header-hex>`; header_ok
    is True iff the original first in= began with the computed 12-byte header (table_id/flag=1/index)."""
    lines = log.split(b"\n")
    ok = False
    for i, ln in enumerate(lines):
        m = re.search(rb"in=([0-9a-f]+)", ln)
        if m:
            hh = _sce_hdr_hex(tid, first_idx)
            ok = m.group(1).startswith(hh)
            lines[i] = re.sub(rb"in=[0-9a-f]+", b"in=" + hh, ln, count=1)
            break
    return b"\n".join(lines), ok


def place_onu_sce(a, build, workroot, tag, our_elf=None):
    t = Tree(a, build, os.path.join(workroot, tag))
    onu_fixtures(t)
    if our_elf is None:
        t.put_vendor("onu", "onu", inject=True)
    else:
        shutil.copyfile(our_elf, t.p("onu")); os.chmod(t.p("onu"), 0o755)
    open(t.p("fix/ior/c0540504.bin"), "wb").write(SCE_FIX)
    return t


def run_sce_case(tree, mode, table, index):
    tree.reset_out()
    tree.set_mode("fixed")
    open(tree.p("fix/ior/c0540504.bin"), "wb").write(SCE_FIX)   # reset_out does not touch /fix, but be explicit
    rc, out, err = run_chroot(tree, ["/onu", mode, table, str(index)])
    return tree.axes(out, err, rc, "out/ioctl.log")


# Every one of the 48 SCE tables, both table modes, at index 0 (exercises the full field decode of each formatter).
SCE_TABLES = list(SCE_TID.keys())
SCE_IDX0 = [(m, tb, 0) for tb in SCE_TABLES for m in ("xml_table", "json_table")]
# A curated set of index -1 ("dump all") cases, both modes, covering the -1 loop shapes (hardcoded count:
# status/enqueue/exception/vlan_start_id/pcp_decoding/bridge; valid-gated: ds_gem/lan_port/fwd_id_hash/acl_lane0;
# with endmax kept small for harness speed). Both the multi-entry framing and the 0-entry close are checked.
SCE_M1 = [(m, tb, -1) for tb in (
    "gpe_status_table", "gpe_enqueue_table", "gpe_exception_table", "gpe_vlan_start_id_table",
    "gpe_pcp_decoding_table", "gpe_bridge_table", "gpe_constants_table",
    "gpe_ds_gem_port_table", "gpe_lan_port_table", "gpe_fwd_id_hash_table", "gpe_acl_filter_table_lane0",
) for m in ("xml_table", "json_table")]


def _sce_compare(axv, axo, tid, first_idx, name):
    """Compare all six axes, with the GPON ioctl stream normalised for the first-read uninitialised tail."""
    mv, okv = _sce_mask_first(axv["primary"], tid, first_idx)
    mo, oko = _sce_mask_first(axo["primary"], tid, first_idx)
    check("onu.sce.%s.header_ok" % name, okv and oko,
          "first-read header (table_id/flag/index) mismatch: vendor=%s ours=%s" % (okv, oko))
    av = dict(axv); ao = dict(axo); av["primary"] = mv; ao["primary"] = mo
    cmp = compare_axes(av, ao)
    if not all_equal(cmp):
        report_cmp("sce." + name, cmp)
    return all_equal(cmp)


def control_sce_determinism(a, build, workroot):
    print("== onu SCE determinism (vendor vs vendor; a sanity that the dump + ioctl stream are deterministic)")
    t1 = place_onu_sce(a, build, workroot, "sce_det1")
    t2 = place_onu_sce(a, build, workroot, "sce_det2")
    for mode, tb, idx in [("xml_table", "gpe_ds_gem_port_table", 0), ("json_table", "gpe_status_table", -1)]:
        ax1 = run_sce_case(t1, mode, tb, idx)
        ax2 = run_sce_case(t2, mode, tb, idx)
        first = idx if idx >= 0 else 0
        check("onu.sce.det.%s.%s.%d" % (mode, tb, idx), _sce_compare(ax1, ax2, SCE_TID[tb], first, "det_%s_%s" % (mode, tb)))


def control_our_sce(a, build, workroot, our):
    print("== onu SCE OURS vs vendor (48 tables x {xml,json} index 0, + curated -1; all six axes, ioctl-stream masked)")
    tv = place_onu_sce(a, build, workroot, "sce_v")
    to = place_onu_sce(a, build, workroot, "sce_o", our)
    for mode, tb, idx in SCE_IDX0 + SCE_M1:
        axv = run_sce_case(tv, mode, tb, idx)
        axo = run_sce_case(to, mode, tb, idx)
        nm = "%s.%s.%d" % (mode, tb, idx)
        if not check("onu.sce.%s.records_ioctl" % nm, ioctl_evidence(axo),
                     "ours recorded no ioctl (stderr %r)" % axo["stderr"][:160]):
            continue
        first = idx if idx >= 0 else 0
        check("onu.sce.%s" % nm, _sce_compare(axv, axo, SCE_TID[tb], first, nm),
              "OUR SCE dump diverges from the vendor on %r" % nm)


def control_sce_mutant(a, build, workroot, mut):
    # The SCE generator built with -DONU_SCE_MUTANT emits "0X" instead of "0x": the suite MUST catch it.
    print("== onu SCE MUTANT (0X vs 0x): the suite MUST catch it")
    tv = place_onu_sce(a, build, workroot, "sce_mut_v")
    tm = place_onu_sce(a, build, workroot, "sce_mut_m", mut)
    axv = run_sce_case(tv, "xml_table", "gpe_ds_gem_port_table", 0)
    axm = run_sce_case(tm, "xml_table", "gpe_ds_gem_port_table", 0)
    same = _sce_compare(axv, axm, SCE_TID["gpe_ds_gem_port_table"], 0, "mut")
    check("onu.sce.mutant.caught", not same,
          "the 0X-vs-0x SCE mutant did NOT diverge from the vendor -> the SCE suite would not bite")


# ------------------------------------------------------------------ SCE wrapper dumps (W794; #589) ----------
# `onu <xml_wrapper|json_wrapper> <table> <index>` dumps a GPE config wrapper via the FIO_GPE_*_GET/_CFG_GET ioctls
# (a DISTINCT mechanism from the table dumps: 1-2 C structs read, each 32-bit word printed `0x%x`, type cosmetic).
# OUR src/onu_cli/onu_sce.c schema (wr_tables/wr_fields) must be byte-identical to the shipped ELF on stdout AND the
# GPON ioctl stream, for all 6 wrappers, both modes, index-N and (small-range) index -1.
#
# table -> the ordered GET/CFG ioctl request numbers (DATA from the vendor formatters) and the -1 "dump all" cap.
WR_READS = {
    "gpe_egress_queue":        [0xc00c044a, 0xc040040a],
    "gpe_egress_port":         [0xc018042c, 0xc018044e],
    "gpe_scheduler":           [0xc024044b, 0xc00c040f],
    "gpe_token_bucket_shaper": [0xc0080448, 0xc01c0423],
    "gpe_gem_port_id":         [0xc01c0406],
    "gpe_tcont":               [0xc010041d],
}
WR_ENDMAX = {"gpe_egress_queue": 255, "gpe_egress_port": 71, "gpe_scheduler": 127,
             "gpe_token_bucket_shaper": 255, "gpe_gem_port_id": 4095, "gpe_tcont": 31}
WR_FIX = bytes((i & 0xff) for i in range(64))   # each GET reply: incrementing bytes -> every struct word distinct


def _wr_hdr(idx):
    """the 4-byte index@0 request header as fakedev/onu_sim record it (unpadded %x per byte)."""
    return b"".join(b"%x" % x for x in (idx & 0xffffffff).to_bytes(4, "big"))


def _wr_mask(log, nread, indices):
    """Mask each wrapper read line's uninitialised request TAIL to its 4-byte index header (§G). Returns
    (masked_log, ok). ok is False if the count of read lines != nread*len(indices) or any line's in= did not
    begin with its expected index header (which would be a real wrong-index-in-request defect)."""
    exp = [idx for idx in indices for _ in range(nread)]
    lines = log.split(b"\n")
    ok, k = True, 0
    for i, ln in enumerate(lines):
        if b"req=0x" in ln and b"in=" in ln:
            if k < len(exp):
                hh = _wr_hdr(exp[k])
                m = re.search(rb"in=([0-9a-f]+)", ln)
                if not m or not m.group(1).startswith(hh):
                    ok = False
                lines[i] = re.sub(rb"in=[0-9a-f]+", b"in=" + hh, ln, count=1)
            else:
                ok = False
            k += 1
    if k != len(exp):
        ok = False
    return b"\n".join(lines), ok


def place_onu_wr(a, build, workroot, tag, our_elf=None):
    t = Tree(a, build, os.path.join(workroot, tag))
    onu_fixtures(t)
    if our_elf is None:
        t.put_vendor("onu", "onu", inject=True)
    else:
        shutil.copyfile(our_elf, t.p("onu")); os.chmod(t.p("onu"), 0o755)
    for reqs in WR_READS.values():
        for r in reqs:
            open(t.p("fix/ior/%x.bin" % r), "wb").write(WR_FIX)
    return t


def run_wr_case(tree, mode, table, index):
    tree.reset_out()
    tree.set_mode("fixed")
    for reqs in WR_READS.values():
        for r in reqs:
            open(tree.p("fix/ior/%x.bin" % r), "wb").write(WR_FIX)   # reset_out does not touch /fix, but be explicit
    rc, out, err = run_chroot(tree, ["/onu", mode, table, str(index)])
    return tree.axes(out, err, rc, "out/ioctl.log")


def _wr_compare(axv, axo, table, index, name):
    nread = len(WR_READS[table])
    indices = [index] if index >= 0 else list(range(0, WR_ENDMAX[table] + 1))
    mv, okv = _wr_mask(axv["primary"], nread, indices)
    mo, oko = _wr_mask(axo["primary"], nread, indices)
    check("onu.sce.wr.%s.header_ok" % name, okv and oko,
          "per-read index header mismatch/count: vendor=%s ours=%s" % (okv, oko))
    av = dict(axv); ao = dict(axo); av["primary"] = mv; ao["primary"] = mo
    cmp = compare_axes(av, ao)
    if not all_equal(cmp):
        report_cmp("sce.wr." + name, cmp)
    return all_equal(cmp)


# all 6 wrappers, both modes, at index 0 and a non-zero index (3); plus -1 "dump all" on the small-range tables
# (1-read tcont 0..31, 2-read egress_port 0..71 and scheduler 0..127 -> both loop shapes + the multi-entry framing).
WR_IDX = ([(m, tb, 0) for tb in WR_READS for m in ("xml_wrapper", "json_wrapper")] +
          [(m, tb, 3) for tb in WR_READS for m in ("xml_wrapper", "json_wrapper")])
WR_M1 = [(m, tb, -1) for tb in ("gpe_tcont", "gpe_egress_port", "gpe_scheduler")
         for m in ("xml_wrapper", "json_wrapper")]


def control_sce_wr_determinism(a, build, workroot):
    print("== onu SCE wrapper determinism (vendor vs vendor; dump + ioctl stream deterministic)")
    t1 = place_onu_wr(a, build, workroot, "scewr_det1")
    t2 = place_onu_wr(a, build, workroot, "scewr_det2")
    for mode, tb, idx in [("xml_wrapper", "gpe_egress_queue", 0), ("json_wrapper", "gpe_tcont", -1)]:
        ax1 = run_wr_case(t1, mode, tb, idx)
        ax2 = run_wr_case(t2, mode, tb, idx)
        check("onu.sce.wr.det.%s.%s.%d" % (mode, tb, idx), _wr_compare(ax1, ax2, tb, idx, "det_%s_%s" % (mode, tb)))


def control_our_sce_wr(a, build, workroot, our):
    print("== onu SCE wrapper OURS vs vendor (6 wrappers x {xml,json} at idx 0 & 3, + curated -1; all six axes)")
    tv = place_onu_wr(a, build, workroot, "scewr_v")
    to = place_onu_wr(a, build, workroot, "scewr_o", our)
    for mode, tb, idx in WR_IDX + WR_M1:
        axv = run_wr_case(tv, mode, tb, idx)
        axo = run_wr_case(to, mode, tb, idx)
        nm = "%s.%s.%d" % (mode, tb, idx)
        if not check("onu.sce.wr.%s.records_ioctl" % nm, ioctl_evidence(axo),
                     "ours recorded no ioctl (stderr %r)" % axo["stderr"][:160]):
            continue
        check("onu.sce.wr.%s" % nm, _wr_compare(axv, axo, tb, idx, nm),
              "OUR SCE wrapper dump diverges from the vendor on %r" % nm)


def control_sce_wr_mutant(a, build, workroot, mut):
    # The SCE generator built with -DONU_SCE_MUTANT emits "0X" instead of "0x" on wrappers too: MUST be caught.
    print("== onu SCE wrapper MUTANT (0X vs 0x): the suite MUST catch it")
    tv = place_onu_wr(a, build, workroot, "scewr_mut_v")
    tm = place_onu_wr(a, build, workroot, "scewr_mut_m", mut)
    for mode, tb in (("xml_wrapper", "gpe_tcont"), ("json_wrapper", "gpe_egress_queue")):
        axv = run_wr_case(tv, mode, tb, 0)
        axm = run_wr_case(tm, mode, tb, 0)
        same = _wr_compare(axv, axm, tb, 0, "mut_%s_%s" % (mode, tb))
        check("onu.sce.wr.mutant.caught.%s.%s" % (mode, tb), not same,
              "the 0X-vs-0x SCE wrapper mutant did NOT diverge from the vendor -> the suite would not bite")


OUR_BINS = [
    ("--our-onu", "OUR onu CLI applet (static build/mips/onu_cli_test): run the onu our-vs-vendor controls"),
    ("--our-onu-mut1", "the mutant applet that drops the CLI join's trailing space (build/mips/onu_cli_test_mut1)"),
    ("--our-onu-scemut", "the SCE generator built with -DONU_SCE_MUTANT (0X vs 0x): the SCE controls MUST catch it"),
]


def run(a, build, workroot):
    control_determinism_onu(a, build, workroot)
    if a.our_onu:
        if not os.path.isfile(a.our_onu):
            broken("--our-onu is not a file: %s" % a.our_onu)
        control_our_onu(a, build, workroot, os.path.realpath(a.our_onu))
    if a.our_onu_mut1:
        if not os.path.isfile(a.our_onu_mut1):
            broken("--our-onu-mut1 is not a file: %s" % a.our_onu_mut1)
        control_onu_mutant(a, build, workroot, os.path.realpath(a.our_onu_mut1))
    control_sce_determinism(a, build, workroot)
    control_sce_wr_determinism(a, build, workroot)
    if a.our_onu:
        control_our_sce(a, build, workroot, os.path.realpath(a.our_onu))
        control_our_sce_wr(a, build, workroot, os.path.realpath(a.our_onu))
    if a.our_onu_scemut:
        if not os.path.isfile(a.our_onu_scemut):
            broken("--our-onu-scemut is not a file: %s" % a.our_onu_scemut)
        control_sce_mutant(a, build, workroot, os.path.realpath(a.our_onu_scemut))
        control_sce_wr_mutant(a, build, workroot, os.path.realpath(a.our_onu_scemut))


def register(h):
    h.add_tool("onu", 40, "onu", OUR_BINS, run)
