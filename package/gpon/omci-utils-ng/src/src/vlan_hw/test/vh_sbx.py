#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""vh_sbx.py — `vlan_hw` (TASKS #542) under qemu against a FAKE driver: the live sampler sandbox's LiveDev
(src/omci_ngd/sandbox/live_sbx.py: ./dev/onu0.live, the CLIQ protocol of ngd_drv.c's NGD_SANDBOX build) answering `gpegpg`,
`gpevtfg` and `gpetr` from a synthetic GPE (no unit data) whose table rows are BUILT here from the bit positions of
port_scoping/a4_specs/W642_gpe_vlan_tables.md §1 and printed the way the driver prints them (COP tables word-reversed, PE tables in
data order, §2). The expected section is computed HERE by an independent Python decoder of the same spec (rules: W642 §4).

    vh_sbx.py --root <empty dir> --bin <vlan_hw.sbx> --omng <build/mips/omng> --unit <build/host/vh_test> [--keep-status <dir>]

Scenarios (each a fresh directory under --root):
  basic      rc 0; the document validates against the golden schema with a canary planted in every gpegpg / gpevtfg reply; every
             section equals the model's; EVERY command received is a vh_verbs[] getter in bounds (gpetr only on the seven tables,
             a row inside each), none a never-list verb, each at most once, and the sequence is exactly the walk's (4096 GEM IDs +
             two rows per kept GEM port, 8 LAN + 88 bridge port rows, the referenced filters, the referenced sets and their rows up
             to the end bit). 40 seeded-random rule/treatment rows in one set check the decoder field by field
  ids        --gem-ids: only those GEM port IDs; --gem-max 0: none; bad arguments = usage rc 2
  vanish     the fake closes the handle after 200 commands: rc 0, errors = ["transport:gpegpg"], no later command, valid
  nodev      no ./dev/onu0.live: rc 2, errors = ["no_device"], a valid document
  omng       the SHIPPED program: `omng vlan_hw` dispatches (rc 2 + no_device on the host), `omng vlan_hw --bogus` = usage rc 2
  unitdoc    vh_test --emit (the C unit test's synthetic walk) validates against the golden schema too
Every assertion is named "vh.*"; test/vh_mutate.py keys on them. rc 0 pass · 1 a failure · 2 BROKEN PROBE.
LIMITS: qemu-user, a fake driver built from the spec: this proves the walk, the gate, the decode against the SPEC and the exit
codes — not that the spec matches the silicon (W642 §4 is the inference part) nor the real driver's reply timing.
"""
import argparse, json, os, random, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(TOP, "src", "omci_ngd", "sandbox"))
sys.path.insert(0, os.path.join(TOP, "src", "common"))
import live_sbx as LS  # noqa: E402
import status_check as SC  # noqa: E402

CANARY = "GOICANARY78"
VERBS = {"gpegpg", "gpevtfg", "gpetr"}
NEVER = ("gtcag", "gtc_alarm_get", "gtc_counter_get", "gpegcg", "gpe_gem_counter_get", "lan_counter_get", "gtctcr", "onurg",
         "gpevtfs", "gpevtfc", "gpevtfd", "gpets", "gpetw")
TABLES = {17: (128, 2, True), 25: (256, 4, True), 33: (256, 2, True), 41: (128, 2, True), 42: (1024, 2, True),
          43: (1024, 2, True), 65: (88, 4, False), 67: (8, 8, False)}     # id: (rows, words, printed reversed)
FAILS, PASSES = [], []


def check(name, cond, detail=""):
    (PASSES if cond else FAILS).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name, (" -- " + str(detail)[:900]) if (detail and not cond) else ""))
    return cond


def bits(**kw):
    """{lsb: value} -> word: bits(b15=1, f8_7=5) style kept simple: kw name 'p<lsb>' = value placed at that lsb"""
    w = 0
    for k, v in kw.items():
        w |= v << int(k[1:])
    return w & 0xffffffff


# ---- the synthetic GPE: one PPPoE-like service on VLAN 100 (values invented, no unit data) ----
GEMS = {1100: 1, 1200: 2}                           # GEM port ID -> index; any other ID answers -3011
ROWS = {}                                           # (table, row) -> data words (DATA order); absent = all zero
# US GEM rows (W631 §1.1): w1[31] valid; ext VLAN en w0[15], idx w0[14:8], egress mode w0[21:20], incremental w0[19]
ROWS[(33, 1)] = (bits(p15=1, p8=4, p20=1, p0=7), bits(p31=1))
ROWS[(33, 2)] = (bits(p19=1, p0=9), bits(p31=1))
# DS GEM rows (W631 §1.2): w3[31] valid, max bridge idx w3[14:12], lan w3[19:17]; ext VLAN en w2[20] idx w2[19:13] mode w2[11:10]
ROWS[(25, 1)] = (bits(p0=1, p8=2), 0, bits(p20=1, p13=5, p10=3), bits(p31=1, p12=1, p17=0))
ROWS[(25, 2)] = (0, 0, 0, 0)                                                             # void
# LAN port rows (W642 §1.6): d0[31] valid; d3 ingress en [7] idx [6:0] mode [19:18], egress en [15] idx [14:8] mode [17:16],
# incremental [20], mc ingress en [31] with idx d2[12:6]; d4[27] mc egress en with idx d2[25:19]; d5 egress2 en [7] idx [6:0] mode [9:8]
ROWS[(67, 0)] = (bits(p31=1), 0, bits(p6=6, p19=7), bits(p7=1, p0=0, p18=1, p15=1, p8=1, p16=2, p31=1), bits(p27=1), 0, 0, 0)
ROWS[(67, 1)] = (bits(p31=1), 0, 0, 0, 0, bits(p7=1, p0=8, p8=3), 0, 0)
ROWS[(67, 5)] = (0, 0, 0, bits(p7=1, p0=33), 0, 0, 0, 0)                                  # not valid: never followed
# bridge port rows (W642 §1.5): w0[31] valid, tp_type w0[9:8], tp w0[7:0]; egress filter w1[6:0] en w3[6]; ingress filter w2[22:16]
# en w3[1]; bridge w3[18:16]; state w3[20:19]; untagged drop w3[2] ingress, w3[7] egress
ROWS[(65, 0)] = (bits(p31=1, p8=0, p0=0), bits(p0=3), bits(p16=3), bits(p1=1, p6=1, p2=1, p16=0, p19=3))
ROWS[(65, 1)] = (bits(p31=1, p8=1, p0=2), 0, bits(p16=4), bits(p1=1, p7=1, p16=1, p19=1))
ROWS[(65, 40)] = (0, bits(p0=9), 0, bits(p6=1))                                          # not valid
ROWS[(65, 2)] = (bits(p31=1), bits(p0=12), bits(p16=13), bits(p2=1))                     # filters present but NOT enabled
ROWS[(17, 3)] = (bits(p16=1, p19=1, p0=0x0fff), bits(p31=1))
ROWS[(17, 4)] = (bits(p18=1), bits(p31=1))
FILTERS = {3: (0x0fff, 1, 0, 0, [100 | (5 << 13), 200]), 4: (0, 0, 1, 0, [])}            # gpevtfg: mask pom drop pass tcis; others -3011
# ext VLAN sets (W642 §1.1): w0 = output TPID [31:16] | input TPID [15:0]; w1[31] valid, ptr [29:16], dscp [2:0]
SETS = {0: (0x81008100, 0, 1), 1: (0x81008100, 64, 0), 4: (0x88a88100, 256, 2), 5: (0x81008100, 320, 0),
        6: (0x81008100, 384, 0), 7: (0x81008100, 448, 0), 8: (0x81008100, 0x3fc, 0)}
VOID_SETS = {5}


def rule_rows(ptr, rules):
    """lay rules out as gpe_ext_vlan_set does (W642 §3): valid bit set, end bit on the last; treatment on the same row"""
    for k, (r0, r1, t0, t1) in enumerate(rules):
        r1 = (r1 | (1 << 31)) & ~(1 << 30)
        if k == len(rules) - 1:
            r1 |= 1 << 30
        ROWS[(42, ptr + k)] = (r0, r1)
        ROWS[(43, ptr + k)] = (t0, t1 | (1 << 31))
    if not rules:
        ROWS[(42, ptr)] = (0, 1 << 30)


NT = 15                                              # a "no tag" treatment
def tg(tr, vid, tpid):
    return tr | (vid << 4) | (tpid << 17)


# set 0 (LAN 0 ingress, upstream): untagged -> add VLAN 100 prio 0 (default rule); single-tagged VLAN 100 -> unchanged
rule_rows(0, [(bits(p0=1), bits(p29=1), NT, bits(p25=1, p26=1) | tg(0, 100, 6)),
              (bits(p1=1, p12=1, p13=100), 0, NT, bits(p26=1) | tg(NT, 0, 0))])
# set 1 (LAN 0 egress, downstream): single-tagged VLAN 100 -> tag removed
rule_rows(1 * 64, [(bits(p1=1, p12=1, p13=100), 0, NT, bits(p25=1, p26=1) | NT)])
# set 4 (GEM 1100 upstream): 40 seeded-random rule rows — the decoder checked field by field against decode() below
RNG = random.Random(542)
rand_rules = []
for _ in range(40):
    r0 = RNG.getrandbits(32)
    r0 = (r0 & ~7) | RNG.choice([1, 2, 4, 2, 4, 3])            # mostly one tag count, sometimes two
    r1 = RNG.getrandbits(32) & ~(3 << 30)
    t0 = RNG.getrandbits(32)
    t1 = RNG.getrandbits(32) & ~(1 << 24) if RNG.random() < 0.8 else RNG.getrandbits(32)
    for w in ("t0", "t1"):                                        # bias the treatments to the meaningful codes
        if RNG.random() < 0.7:
            code = RNG.choice([0, 3, 7, 8, 9, 10, 15, 15])
            vid = RNG.choice([5, 100, 4094, 4096, 4097])
            if w == "t0":
                t0 = (t0 & ~0xfffff) | tg(code, vid, RNG.randrange(8))
            else:
                t1 = (t1 & ~0xfffff) | tg(code, vid, RNG.randrange(8))
    rand_rules.append((r0, r1, t0, t1))
# + fixed rows so every copy name is exercised: double-tagged, a tag added copying the received OUTER VID; double-tagged kept as is
rand_rules += [(bits(p2=1, p12=1, p13=300, p8=1, p9=2), bits(p4=1, p5=400), NT, tg(9, 4097, 4)),
               (bits(p2=1), bits(p0=1, p1=6), NT, NT),
               (bits(p1=1), bits(p18=1), tg(2, 77, 6), tg(12, 55, 6)),       # only w1[18] unnamed; taga 12 = no tag, tagb added
               (bits(p0=1), 0, tg(3, 9, 4), tg(14, 4094, 2) | bits(p25=1, p26=1))]
rule_rows(256, rand_rules)
rule_rows(320, [])                                    # (set 5 is void anyway)
rule_rows(384, [])                                    # set 6: valid, no rule (slot 0 invalid + end)
for k in range(64):                                   # set 7: 64 valid rows, never an end bit
    ROWS[(42, 448 + k)] = (bits(p1=1), bits(p31=1))
    ROWS[(43, 448 + k)] = (0, bits(p31=1, p26=1) | NT)
for k in range(4):                                    # set 8: pointer 1020, the table ends after 4 rows
    ROWS[(42, 0x3fc + k)] = (bits(p0=1), bits(p31=1))
    ROWS[(43, 0x3fc + k)] = (0, bits(p31=1, p25=1, p26=1) | NT)
for i, (tp, ptr, dscp) in SETS.items():
    ROWS[(41, i)] = (tp, (0 if i in VOID_SETS else 1 << 31) | (ptr << 16) | dscp)


class VlanDev(LS.LiveDev):
    def __init__(self, tree, name, vanish_after=0):
        self.vanish_after, self.n = vanish_after, 0
        super().__init__(tree, name)

    def cli(self, cmd):
        a = cmd.split()
        if a[0] == "gpetr":
            if len(a) != 3 or not (a[1].isdigit() and a[2].isdigit()):
                return None
            t, r = int(a[1]), int(a[2])
            if t not in TABLES or r >= TABLES[t][0]:
                return None
            n, rev = TABLES[t][1], TABLES[t][2]
            d = list(ROWS.get((t, r), ()))
            d += [0] * (n - len(d))
            return "errorcode=0 data=" + "".join("%08x " % w for w in (reversed(d) if rev else d)) + "\n"
        if len(a) != 2 or not a[1].isdigit():
            return None
        v, x = a[0], int(a[1])
        if v == "gpegpg":
            if x not in GEMS:
                return ("errorcode=-3011 gem_port_id=%d gem_port_index=9 gem_port_is_omci=1 gem_port_is_mc=0 data_direction=3 "
                        "gem_port_enable=1 encryption_enable=0 " % x)
            return ("errorcode=0 gem_port_id=%d gem_port_index=%d gem_port_is_omci=0 gem_port_is_mc=%d data_direction=3 "
                    "gem_port_enable=1 encryption_enable=0 zz=%s " % (x, GEMS[x], int(x == 1200), CANARY))
        if v == "gpevtfg":
            if x not in FILTERS:
                return ('errorcode=-3011 index=%d vlan_count=0 vlan="" vlan_mask=0 pass_on_match_enable=0 tagged_drop_enable=0 '
                        'tagged_pass_enable=0 ' % x)
            m, pom, dr, pa, tcis = FILTERS[x]
            return ('errorcode=0 index=%d vlan_count=%d vlan="%s" vlan_mask=%d pass_on_match_enable=%d tagged_drop_enable=%d '
                    'tagged_pass_enable=%d zz=%s ' % (x, len(tcis), "".join("%d " % t for t in tcis), m, pom, dr, pa, CANARY))
        return None

    def serve(self, c):
        while not self.stop_flag:
            try:
                req = c.recv(512)
            except OSError:
                return
            if not req:
                return
            if req[:4] != b"CLIQ":
                out = LS.be("4si", b"RPLY", -22)
            else:
                cmd = req[8:].split(b"\0")[0].decode("latin1")
                with self.lock:
                    self.log.append(cmd)
                    self.n += 1
                    gone = self.vanish_after and self.n > self.vanish_after
                if gone:
                    c.close()
                    return
                r = self.cli(cmd)
                out = LS.be("4si", b"RPLY", 0) + r.encode() if r is not None else LS.be("4si", b"RPLY", -5)
            try:
                c.send(out)
            except OSError:
                return


class Dir:
    def __init__(self, top, name):
        self.d = os.path.join(top, name)
        assert self.d.startswith(top + "/")
        os.makedirs(os.path.join(self.d, "dev"))


def run(argv, cwd, timeout=240):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "QEMU_CPU": os.environ.get("QEMU_CPU", "34Kf")}
    t0 = time.time()
    p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    return p.returncode, p.stdout.decode("latin1"), p.stderr.decode("latin1"), time.time() - t0


# ---- the independent decoder (W642 §1 bit positions, §4 semantics) ----
def fld(w, lo, n):
    return (w >> lo) & ((1 << n) - 1)


ETH_NAME = [None, "ipoe", "pppoe", "arp", "ipv6", "filter5"]
OUR_W = {"r0": 0x1BFFFF07, "r1": 0xE3FBFFFF, "t0": 0x000FFFFF, "t1": 0x870FFFFF}


def side(w, prio_en, prio_lo, vid_en, vid_lo, tpid, de_en, de):
    return {"prio": fld(w, prio_lo, 3) if fld(w, prio_en, 1) else None, "vid": fld(w, vid_lo, 12) if fld(w, vid_en, 1) else None,
            "input_tpid": bool(fld(w, tpid, 1)), "de": fld(w, de, 1) if fld(w, de_en, 1) else None}


def decode(row, r0, r1, t0, t1):
    filt = {"tags": [n for n in (0, 1, 2) if fld(r0, n, 1)], "default": bool(fld(r1, 29, 1)),
            "ethertype": [n for n in range(1, 6) if fld(r1, 20 + n, 1)],
            "outer": side(r0, 8, 9, 12, 13, 25, 27, 28), "inner": side(r1, 0, 1, 4, 5, 17, 19, 20)}
    ta = {"treatment": fld(t1, 0, 4), "vid": fld(t1, 4, 13), "tpid": fld(t1, 17, 3)}
    tb = {"treatment": fld(t0, 0, 4), "vid": fld(t0, 4, 13), "tpid": fld(t0, 17, 3)}
    treat = {"discard": bool(fld(t1, 24, 1)), "keep_outer": not fld(t1, 25, 1), "keep_inner": not fld(t1, 26, 1), "taga": ta, "tagb": tb}
    out = {"row": row, "treatment_valid": t1 >> 31, "raw": "%08x %08x %08x %08x" % (r0, r1, t0, t1), "filter": filt,
           "treatment": treat, "from": None, "to": None,
           "unnamed_bits": bool((r0 & ~OUR_W["r0"]) | (r1 & ~OUR_W["r1"]) | (t0 & ~OUR_W["t0"]) | (t1 & ~OUR_W["t1"]))}
    if len(filt["tags"]) == 1:
        n = filt["tags"][0]
        o, i = filt["outer"], filt["inner"]
        ets = filt["ethertype"]
        fr = {"tags": n, "vid": o["vid"] if n else None, "prio": o["prio"] if n else None,
              "inner_vid": i["vid"] if n == 2 else None, "inner_prio": i["prio"] if n == 2 else None,
              "ethertype": ETH_NAME[ets[0]] if len(ets) == 1 else None}
        out["from"] = fr
        if treat["discard"]:
            out["to"] = {"discard": True, "tags": None, "vid": None, "prio": None, "vid_copy": None, "prio_copy": None,
                         "added": None, "removed": None, "stack": []}
        else:
            added = [(nm, t) for nm, t in (("taga", ta), ("tagb", tb)) if t["treatment"] <= 10]
            rx = [nm for nm, keep in (("rx_outer", n >= 1 and treat["keep_outer"]), ("rx_inner", n == 2 and treat["keep_inner"]))
                  if keep]
            to = {"discard": False, "tags": len(added) + len(rx), "vid": None, "prio": None, "vid_copy": None, "prio_copy": None,
                  "added": len(added), "removed": n - len(rx)}

            def name_of(outer):                    # model.uc's names: a single-tagged frame's only tag is "inner"
                return ("outer" if outer else "inner") if n == 2 else ("inner" if n == 1 and outer else "absent")

            def vid_of(outer):
                if n == 2:
                    return fr["vid"] if outer else fr["inner_vid"]
                return fr["vid"] if (n == 1 and outer) else None
            if added:
                t = added[0][1]
                if t["vid"] <= 4094:
                    to["vid"] = t["vid"]
                elif t["vid"] in (4096, 4097):
                    to["vid_copy"], to["vid"] = name_of(t["vid"] == 4097), vid_of(t["vid"] == 4097)
                c = t["treatment"]
                if c <= 7:
                    to["prio"] = c
                else:
                    to["prio_copy"] = "dscp" if c == 10 else name_of(c == 9)
            elif rx:
                if rx[0] == "rx_outer":
                    to["vid_copy"], to["vid"] = ("outer" if n == 2 else "inner"), fr["vid"]
                else:
                    to["vid_copy"], to["vid"] = "inner", fr["inner_vid"]
            to["stack"] = [{"src": nm, "vid_code": t["vid"], "prio_code": t["treatment"], "tpid_code": t["tpid"]} for nm, t in added] + \
                          [{"src": nm, "vid_code": None, "prio_code": None, "tpid_code": None} for nm in rx]
            out["to"] = to
    return out


def row_of(t, r):
    n = TABLES[t][1]
    d = list(ROWS.get((t, r), ()))
    return d + [0] * (n - len(d))


def model(gem_ids=None):
    """the expected vlan_hw section (without calls / errors / cost_ms) and the expected command sequence"""
    cmds, refs = [], []
    gems = []
    for gid in (range(4096) if gem_ids is None else gem_ids):
        if gid >= 4096:
            continue
        cmds.append("gpegpg %d" % gid)
        if gid not in GEMS:
            continue
        x = GEMS[gid]
        cmds += ["gpetr 33 %d" % x, "gpetr 25 %d" % x]
        us, ds = row_of(33, x), row_of(25, x)
        e = {"id": gid, "idx": x, "is_omci": 0, "is_mc": int(gid == 1200), "direction": 3, "us": None, "ds": None}
        if us[1] >> 31:
            ev = {"index": fld(us[0], 8, 7), "mode": fld(us[0], 20, 2)} if fld(us[0], 15, 1) else None
            e["us"] = {"incremental": fld(us[0], 19, 1), "ext_vlan": ev}
            if ev:
                refs.append((ev["index"], {"by": "gem_us", "gem": gid, "lan_port": None, "mode": ev["mode"]}))
        if ds[3] >> 31:
            ev = {"index": fld(ds[2], 13, 7), "mode": fld(ds[2], 10, 2)} if fld(ds[2], 20, 1) else None
            nb = fld(ds[3], 12, 3) + 1
            e["ds"] = {"lan_port": fld(ds[3], 17, 3), "bridge_ports": [fld(ds[k // 4], 8 * (k % 4), 7) for k in range(nb)], "ext_vlan": ev}
            if ev:
                refs.append((ev["index"], {"by": "gem_ds", "gem": gid, "lan_port": None, "mode": ev["mode"]}))
        gems.append(e)
    lans = []
    for l in range(8):
        cmds.append("gpetr 67 %d" % l)
        d = row_of(67, l)
        if not d[0] >> 31:
            continue
        def ev(en, idx, mode=None):
            if not en:
                return None
            return {"index": idx} if mode is None else {"index": idx, "mode": mode}
        e = {"idx": l, "incremental": fld(d[3], 20, 1),
             "ingress": ev(fld(d[3], 7, 1), fld(d[3], 0, 7), fld(d[3], 18, 2)),
             "egress": ev(fld(d[3], 15, 1), fld(d[3], 8, 7), fld(d[3], 16, 2)),
             "egress2": ev(fld(d[5], 7, 1), fld(d[5], 0, 7), fld(d[5], 8, 2)),
             "mc_ingress": ev(fld(d[3], 31, 1), fld(d[2], 6, 7)), "mc_egress": ev(fld(d[4], 27, 1), fld(d[2], 19, 7)),
             "interworking": {"option": fld(d[4], 7, 1), "bridge_port": fld(d[4], 0, 7), "base_queue": fld(d[4], 8, 8)}}
        lans.append(e)
        for k, by in (("ingress", "lan_ingress"), ("egress", "lan_egress"), ("egress2", "lan_egress2"),
                      ("mc_ingress", "lan_mc_ingress"), ("mc_egress", "lan_mc_egress")):
            if e[k]:
                refs.append((e[k]["index"], {"by": by, "gem": None, "lan_port": l, "mode": e[k].get("mode", 0)}))
    bps, tf_used = [], set()
    for b in range(88):
        cmds.append("gpetr 65 %d" % b)
        d = row_of(65, b)
        if not d[0] >> 31:
            continue
        ing = fld(d[2], 16, 7) if fld(d[3], 1, 1) else None
        eg = fld(d[1], 0, 7) if fld(d[3], 6, 1) else None
        tf_used |= {x for x in (ing, eg) if x is not None}
        bps.append({"idx": b, "bridge": fld(d[3], 16, 3), "tp_type": fld(d[0], 8, 2), "tp": fld(d[0], 0, 8), "state": fld(d[3], 19, 2),
                    "ingress_filter": ing, "egress_filter": eg, "ingress_untagged_drop": fld(d[3], 2, 1),
                    "egress_untagged_drop": fld(d[3], 7, 1)})
    tfs = []
    for k in sorted(tf_used):
        cmds.append("gpevtfg %d" % k)
        if k not in FILTERS:
            continue
        cmds.append("gpetr 17 %d" % k)
        m, pom, dr, pa, tcis = FILTERS[k]
        inv = {0x0fff: "vid", 0xe000: "prio", 0xefff: "tci", 0xffff: "tci", 0: None}.get(m, "mask")
        tfs.append({"idx": k, "tci_mask": m, "pass_on_match": pom, "tagged_drop": dr, "tagged_pass": pa, "investigate": inv,
                    "tagged": "drop" if dr else "pass" if pa else "positive" if pom else "negative",
                    "untagged_drop_bit": fld(row_of(17, k)[0], 16, 1), "tcis": tcis, "vids": [t & 0xfff for t in tcis]})
    evs = []
    for i in sorted({r[0] for r in refs}):
        cmds.append("gpetr 41 %d" % i)
        e = row_of(41, i)
        ptr = fld(e[1], 16, 14)
        x = {"idx": i, "valid": e[1] >> 31, "input_tpid": e[0] & 0xffff, "output_tpid": e[0] >> 16, "rule_ptr": ptr,
             "dscp_ptr": e[1] & 7, "used_by": [u for (j, u) in refs if j == i], "rules": [], "rule_count": 0, "rows_read": 0,
             "end_seen": False}
        k = 0
        while x["valid"] and k < 64 and ptr + k < 1024:
            x["rows_read"] += 1
            cmds.append("gpetr 42 %d" % (ptr + k))
            r = row_of(42, ptr + k)
            if r[1] >> 31:
                cmds.append("gpetr 43 %d" % (ptr + k))
                t = row_of(43, ptr + k)
                x["rules"].append(decode(ptr + k, r[0], r[1], t[0], t[1]))
            if fld(r[1], 30, 1):
                x["end_seen"] = True
                break
            k += 1
        x["rule_count"] = len(x["rules"])
        evs.append(x)
    return {"gem_ports": gems, "lan_ports": lans, "bridge_ports": bps, "tagging_filters": tfs, "ext_vlans": evs}, cmds


def tr_ok(c):
    a = c.split()
    return (len(a) == 3 and a[0] == "gpetr" and a[1].isdigit() and int(a[1]) in TABLES and a[2].isdigit() and
            int(a[2]) < TABLES[int(a[1])][0])


def gate(dev, name):
    got = dev.cmds()
    bad = [c for c in got if not tr_ok(c) and (len(c.split()) != 2 or c.split()[0] not in VERBS or c.split()[0] == "gpetr" or
                                               c.split()[0] in NEVER or not c.split()[1].isdigit())]
    dup = len(got) - len(set(got))
    check(name, got and not bad and not dup, "bad %s, %d duplicates" % (bad[:5], dup))


def section(out):
    try:
        d = json.loads(out)
        return d, d.get("vlan_hw") or {}
    except ValueError:
        return None, {}


def scen_basic(a, keep):
    t = Dir(a.root, "basic")
    dev = VlanDev(t, "onu0")
    rc, out, err, dt = run([a.bin], t.d)
    print("info vh: the full walk took %.2f s under qemu (%d commands)" % (dt, len(dev.cmds())))
    d, s = section(out)
    check("vh.rc0", rc == 0, (rc, err[-300:]))
    errs = SC.validate_text(out, "vlan_hw", [CANARY]) if d else ["not JSON: " + out[:200]]
    check("vh.golden_schema_no_canary", not errs, "; ".join(errs[:4]))
    want, cmds = model()
    for k in want:
        if k == "ext_vlans":
            continue
        check("vh.section:" + k, s.get(k) == want[k], {"got": (s.get(k) or [])[:3], "want": want[k][:3]})
    got_ev = s.get("ext_vlans") or []
    check("vh.section:ext_vlans_heads", [{k: v for k, v in e.items() if k != "rules"} for e in got_ev] ==
          [{k: v for k, v in e.items() if k != "rules"} for e in want["ext_vlans"]],
          {"got": [(e.get("idx"), e.get("rows_read"), e.get("end_seen")) for e in got_ev],
           "want": [(e["idx"], e["rows_read"], e["end_seen"]) for e in want["ext_vlans"]]})
    bad = []
    for ge, we in zip(got_ev, want["ext_vlans"]):
        for gr, wr in zip(ge.get("rules") or [], we["rules"]):
            for key in wr:
                if gr.get(key) != wr[key]:
                    bad.append((we["idx"], wr["row"], key, gr.get(key), wr[key]))
        if len(ge.get("rules") or []) != len(we["rules"]):
            bad.append((we["idx"], "count", len(ge.get("rules") or []), len(we["rules"])))
    nr = sum(len(e["rules"]) for e in want["ext_vlans"])
    check("vh.rules_decoded", not bad and nr >= 40 + 3, "%d differences, first %s" % (len(bad), bad[:3]))
    seen = {(r["from"] or {}).get("tags") for e in want["ext_vlans"] for r in e["rules"]}
    copies = {(r["to"] or {}).get("vid_copy") for e in want["ext_vlans"] for r in e["rules"]}
    check("vh.random_rules_cover", {0, 1, 2, None} <= seen and {"outer", "inner", "absent", None} <= copies,
          (seen, copies))
    check("vh.section_tail", s.get("errors") == [] and s.get("calls") == len(cmds) and isinstance(s.get("cost_ms"), int) and
          list(s)[-3:] == ["calls", "errors", "cost_ms"], {k: s.get(k) for k in ("calls", "errors", "cost_ms")})
    check("vh.commands_exact", dev.cmds() == cmds, "got %d, want %d; first diff %s" % (
        len(dev.cmds()), len(cmds), next(((i, x, y) for i, (x, y) in enumerate(zip(dev.cmds(), cmds)) if x != y), None)))
    gate(dev, "vh.only_getters")
    check("vh.envelope", d and d.get("tool") == "vlan_hw" and d.get("schema") == "omci-ng/1" and
          list(d)[-2:] == ["uptime_s", "updated_s"], (d or {}).get("tool"))
    if keep and not errs:
        k = os.path.join(keep, "vlan_hw")
        os.makedirs(k, exist_ok=True)
        open(os.path.join(k, "vlan_hw.json"), "w").write(out)
        open(os.path.join(k, "vlan_hw.canaries"), "w").write(CANARY + "\n")
    dev.stop_flag = True


def scen_ids(a):
    t = Dir(a.root, "ids")
    dev = VlanDev(t, "onu0")
    rc, out, err, _ = run([a.bin, "--gem-ids", "1200,5,1100"], t.d)
    d, s = section(out)
    want, cmds = model([1200, 5, 1100])
    check("vh.gem_ids", rc == 0 and s.get("gem_ports") == want["gem_ports"] and dev.cmds() == cmds,
          (rc, s.get("gem_ports"), len(dev.cmds()), len(cmds)))
    n0 = len(dev.cmds())
    rc, out, err, _ = run([a.bin, "--gem-max", "0"], t.d)
    d, s = section(out)
    check("vh.gem_max_0", rc == 0 and s.get("gem_ports") == [] and not [c for c in dev.cmds()[n0:] if c.startswith("gpegpg")], rc)
    for bad in (["--gem-ids", "1,x"], ["--gem-ids", "4096"], ["--gem-max", "4097"], ["--nope"], ["--gem-ids"]):
        rc, out, err, _ = run([a.bin] + bad, t.d)
        # W855: rc 2 (was 1), the bad argument named before the usage
        check("vh.usage_rc2:" + " ".join(bad), rc == 2 and out == "" and "usage" in err and
              ("'%s'" % bad[-1]) in err.split("usage:")[0], (rc, out[:80], err[:160]))
    rc, out, err, _ = run([a.bin, "--help"], t.d)
    check("vh.help_rc0", rc == 0 and out.startswith("usage: vlan_hw") and err == "", (rc, err[:80]))
    dev.stop_flag = True


def scen_vanish(a):
    t = Dir(a.root, "vanish")
    dev = VlanDev(t, "onu0", vanish_after=200)
    rc, out, err, _ = run([a.bin], t.d)
    d, s = section(out)
    errs = SC.validate_text(out, "vlan_hw", [CANARY]) if d else ["not JSON"]
    check("vh.vanish", rc == 0 and not errs and s.get("errors") == ["transport:gpegpg"] and s.get("gem_ports") == [] and
          s.get("lan_ports") == [] and s.get("ext_vlans") == [] and len(dev.cmds()) == 201 and s.get("calls") == 201,
          (rc, errs[:2], s.get("errors"), len(dev.cmds()), s.get("calls")))
    dev.stop_flag = True


def scen_nodev(a):
    t = Dir(a.root, "nodev")
    rc, out, err, _ = run([a.bin], t.d)
    d, s = section(out)
    errs = SC.validate_text(out, "vlan_hw", [CANARY]) if d else ["not JSON"]
    check("vh.nodev_rc2", rc == 2 and not errs and s.get("errors") == ["no_device"] and s.get("calls") == 0, (rc, errs[:2], s))


def scen_omng(a):
    t = Dir(a.root, "omng")
    rc, out, err, _ = run([a.omng, "vlan_hw"], t.d)
    d, s = section(out)
    errs = SC.validate_text(out, "vlan_hw", [CANARY]) if d else ["not JSON: " + out[:100] + err[:200]]
    check("vh.omng_dispatch_nodev", rc == 2 and not errs and s.get("errors") == ["no_device"], (rc, errs[:2]))
    rc, out, err, _ = run([a.omng, "vlan_hw", "--bogus"], t.d)
    check("vh.omng_usage", rc == 2 and "usage: vlan_hw" in err, (rc, err[:120]))


def scen_unitdoc(a):
    p = os.path.join(a.root, "unit_emit.json")
    r = subprocess.run([a.unit, "--emit", p], capture_output=True, text=True)
    errs = SC.validate_text(open(p, encoding="latin1").read(), "vlan_hw", [CANARY]) if r.returncode == 0 else ["rc %d" % r.returncode]
    check("vh.unit_doc_schema", not errs, "; ".join(errs[:4]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--bin", required=True)
    ap.add_argument("--omng", required=True)
    ap.add_argument("--unit", required=True)
    ap.add_argument("--keep-status")
    ap.add_argument("--scen", default="all")
    a = ap.parse_args()
    a.root = os.path.realpath(a.root)
    if a.root.count("/") < 3 or not os.path.isdir(a.root) or os.listdir(a.root):
        print("vh_sbx: BROKEN PROBE: --root must be an existing EMPTY directory: %s" % a.root)
        return 2
    for x in (a.bin, a.omng, a.unit):
        if not os.access(x, os.X_OK):
            print("vh_sbx: BROKEN PROBE: %s is not executable" % x)
            return 2
    scen = {"basic": lambda: scen_basic(a, a.keep_status), "ids": lambda: scen_ids(a), "vanish": lambda: scen_vanish(a),
            "nodev": lambda: scen_nodev(a), "omng": lambda: scen_omng(a), "unitdoc": lambda: scen_unitdoc(a)}
    for n in (scen if a.scen == "all" else a.scen.split(",")):
        scen[n]()
    print("vh_sbx: %d passed, %d failed%s" % (len(PASSES), len(FAILS), (": " + ", ".join(FAILS)) if FAILS else ""))
    if not PASSES:
        print("vh_sbx: BROKEN PROBE: nothing asserted")
        return 2
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
