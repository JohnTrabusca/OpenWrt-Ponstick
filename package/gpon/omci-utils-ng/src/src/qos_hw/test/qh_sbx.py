#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""qh_sbx.py — `qos_hw` (TASKS #498 phase 5) under qemu against a FAKE driver: the live sampler sandbox's LiveDev
(src/omci_ngd/sandbox/live_sbx.py: ./dev/onu0.live, the CLIQ protocol of ngd_drv.c's NGD_SANDBOX build) answering the GPE
config getters from a synthetic QoS configuration (no unit data). The expected document is computed HERE from the model with
the documented keep rules (qh.h), independently of the C.

    qh_sbx.py --root <empty dir> --bin <qos_hw.sbx> --omng <build/mips/omng> --unit <build/host/qh_test> [--keep-status <dir>]

Scenarios (each a fresh directory under --root):
  basic      rc 0; the document validates against the golden schema with a canary planted in every T-CONT reply; the section
             equals the model's (every list, in order); EVERY command received is a qh_verbs[] getter with one integer argument
             (or `gpetr 25|33 <0..255>`, the GEM port table rows), none a never-list verb, each at most once, and the sequence is
             exactly the walk's (32 T-CONTs, 128 schedulers, 256 shapers, 256 queues, 256 meter pairs, 4096 GEM IDs + two rows per
             kept GEM port, the kept objects' second getters, the used egress ports). The rows are decoded HERE from W631 §1.1/§1.2
             (independently of the C), the queues' scheduler paths and shapers from the model's topology
  ids        --gem-ids: only those GEM port IDs are asked; --gem-max 0: none
  vanish     the fake closes the handle after 100 commands: rc 0, errors = ["transport:gpegpg"], the T-CONTs kept, no later
             command, the document still valid
  nodev      no ./dev/onu0.live: rc 2, errors = ["no_device"], a valid document
  omng       the SHIPPED program: `omng qos_hw` dispatches (no /dev/onu0 on the host: rc 2 + the no_device document), `omng
             qos_hw --bogus` = usage rc 2, `omng qos_hw --gem-max 5000` = usage rc 2
  unitdoc    qh_test --emit (the C unit test's synthetic walk) validates against the golden schema too
Every assertion is named "qh.*"; test/qh_mutate.py keys on them. rc 0 pass · 1 a failure · 2 BROKEN PROBE.
LIMITS: qemu-user on the host kernel, a fake driver: this proves the walk, the gate, the JSON and the exit codes, not the real
driver's replies (the bench run in IMPL_QOS_HW.md §4 is that part). The timing printed is qemu's, not the 34Kc's.
"""
import argparse, json, os, shutil, socket, struct, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(TOP, "src", "omci_ngd", "sandbox"))
sys.path.insert(0, os.path.join(TOP, "src", "common"))
import live_sbx as LS  # noqa: E402  (LiveDev: the sampler's fake handle)
import status_check as SC  # noqa: E402

CANARY = "GOICANARY77"
VERBS = {"gpe_tcont_get", "gpegpg", "gpeeqcg", "gpeeqg", "gpescg", "gpe_scheduler_get", "gpetbscg", "gpetbsg", "gpemcg",
         "gpeepcg", "gpetr"}
NEVER = ("gtcag", "gtc_alarm_get", "gtc_counter_get", "gpegcg", "gpe_gem_counter_get", "lan_counter_get", "gtctcr",
         "gtc_total_counter_reset", "lanplsg", "calmr1490g", "gtccg", "gtcpg", "wolcg", "onurg", "onu_register_get")
FAILS, PASSES = [], []

# ---- the synthetic QoS configuration (shapes like the bench's and the census's, values invented) ----
TCONTS = {0: (1024, 0, 127), 5: (2000, 127, 127)}                  # idx: (alloc_id, reg_egress_port, pre_egress_port)
GEMS = {1024: (0, 1, 0, 3, 1, 0), 3000: (1, 0, 0, 3, 1, 1), 4000: (3, 0, 0, 1, 1, 0), 4095: (2, 0, 1, 2, 1, 0)}  # id: idx omci mc dir enable enc
QUEUES = {0: (0, 0), 1: (0, 1), 7: (0, 7), 130: (64, 520), 255: (66, 24)}              # q: (egress port, scheduler input)
SCHED = {0, 3, 127}                     # gpe_scheduler_get: use_tcont = (idx == 0), port_idx 255, connected (idx + 93) % 128
SHAPERS = {2: 536, 255: 24}                                          # enabled: tbs scheduler block input (255 = queue 255's)
METERS = {0, 510}
# GEM port table rows by GEM port index, in DATA order (w0 first); the fake prints them reversed, like the driver. None = the
# read answers an error code. US: w1[31] valid, w0[7:0] queue, w0[31]/w1[8:0] meter, w0[30:28] exception, w0[24:22] queue
# marking, w0[18:16] color marking, w0[15]/w0[14:8] ext VLAN. DS: w3[31] valid, bridge ports w0/w1 7-bit, w3[14:12] max bridge
# index, w3[28] loop, w3[19:17] LAN port, w3[21] queue selection, w3[5:3] queue offset, w3[20] mc, w3[2:0] interworking,
# w2[9]/w2[8:0] meter, w2[28:26] color marking, w2[23:21] exception, w2[20]/w2[19:13] ext VLAN (W631 §1.1/§1.2)
US_ROWS = {0: (7, 1 << 31),
           1: ((1 << 31) | (2 << 28) | (6 << 22) | (3 << 16) | (1 << 15) | (5 << 8) | 130, (1 << 31) | 12),
           2: (0xffffff00, 0),                                       # void: valid clear, the other bits never decoded
           3: (1, 1 << 31)}
DS_ROWS = {0: (0x00030201, 0, (1 << 9) | 4, (1 << 31) | (2 << 12) | (1 << 17) | 6),
           1: None,
           2: (0x55, 0, (3 << 26) | (6 << 21) | (1 << 20) | (100 << 13), (1 << 31) | (1 << 28) | (1 << 20) | (5 << 3) | 5),
           3: (0x7f7f7f7f, 0x7f7f7f7f, 0xffffffff, 0x7fffffff)}     # void: every bit but valid set


def check(name, cond, detail=""):
    (PASSES if cond else FAILS).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name, (" -- " + str(detail)[:900]) if (detail and not cond) else ""))
    return cond


class QosDev(LS.LiveDev):
    """LiveDev answering the GPE config getters from the model; vanish_after closes every handle after N commands"""

    def __init__(self, tree, name, vanish_after=0):
        self.vanish_after, self.n = vanish_after, 0
        super().__init__(tree, name)

    def cli(self, cmd):
        a = cmd.split()
        if a[0] == "gpetr":
            if len(a) != 3 or not (a[1].isdigit() and a[2].isdigit()):
                return None
            t, r = int(a[1]), int(a[2])
            rows, n = (US_ROWS, 2) if t == 33 else (DS_ROWS, 4) if t == 25 else (None, 0)
            if rows is None or r > 255:
                return None
            d = rows.get(r, (0,) * n)
            if d is None:
                return "errorcode=-3995\n"
            return "errorcode=0 data=" + "".join("%08x " % w for w in reversed(d)) + "\n"
        v, x = a[0], int(a[1]) if len(a) == 2 and a[1].isdigit() else None
        if x is None:
            return None
        if v == "gpe_tcont_get":
            if x >= 32:
                return "errorcode=-5 tcont_idx=%d alloc_id=3228430336 reg_egress_port=1 pre_egress_port=2 " % x
            al, r, p = TCONTS.get(x, (255, 127, 127))
            return "errorcode=0 tcont_idx=%d alloc_id=%d reg_egress_port=%d pre_egress_port=%d zz=%s " % (x, al, r, p, CANARY)
        if v == "gpegpg":
            if x >= 4096:
                return "errorcode=-5 gem_port_id=3228397576 gem_port_index=1 gem_port_is_omci=0 gem_port_is_mc=0 data_direction=1 " \
                       "gem_port_enable=1 encryption_enable=0 "
            if x not in GEMS:          # the driver prints its uninitialised out struct: stale values that must not be used
                return "errorcode=-3011 gem_port_id=%d gem_port_index=9 gem_port_is_omci=1 gem_port_is_mc=0 data_direction=3 " \
                       "gem_port_enable=1 encryption_enable=0 " % x
            g = GEMS[x]
            return ("errorcode=0 gem_port_id=%d gem_port_index=%d gem_port_is_omci=%d gem_port_is_mc=%d data_direction=%d "
                    "gem_port_enable=%d encryption_enable=%d " % ((x,) + g))
        if v == "gpeeqcg":
            return ("errorcode=0 index=%d enable=%d sbin_enable=1 weight=%d wred_enable=1 avg_weight=3 drop_threshold_unassigned=4 "
                    "reservation_threshold=40 drop_threshold_red=0 drop_threshold_green_max=1280 drop_threshold_green_min=1270 "
                    "drop_threshold_yellow_max=1260 drop_threshold_yellow_min=1250 drop_probability_green=0 "
                    "drop_probability_yellow=1 coloring_mode=%d " % (x, x in QUEUES, x % 7 + 1, x % 3))
        if v == "gpeeqg":
            e, s = QUEUES.get(x, (0, 0))
            return "errorcode=0 index=%d egress_port_number=%d scheduler_input=%d " % (x, e, s)
        if v == "gpescg":
            return "errorcode=0 index=%d output_enable=%d weight=%d " % (x, x in SCHED, x * 2)
        if v == "gpe_scheduler_get":
            return ("errorcode=0 index=%d use_tcont=%d level=%d scheduler_id=%d port_idx=255 connected_scheduler_index=%d "
                    "use_regular=0 scheduler_policy=2 priority_weight=0 " % (x, x == 0, x % 4, 65280 + x, (x + 93) % 128))
        if v == "gpetbscg":
            return ("errorcode=0 index=%d enable=%d mode=%d cir=312500000 pir=312500000 cbs=16000000 pbs=%d "
                    % (x, x in SHAPERS, x % 2, 16000000 + x))
        if v == "gpetbsg":
            return "errorcode=0 index=%d tbs_scheduler_block_input=%d " % (x, SHAPERS.get(x, 0))
        if v == "gpemcg":
            if x in METERS:
                return "errorcode=0 index=%d cir=%d pir=2000 cbs=100 pbs=200 color_aware=1 mode=1 " % (x, 1000 + x)
            return "errorcode=-3011 index=%d cir=0 pir=0 cbs=0 pbs=0 color_aware=0 mode=0 " % x
        if v == "gpeepcg":
            return ("errorcode=0 epn=%d enable=1 egress_port_threshold_unassigned=1375 egress_port_threshold_green=%d "
                    "egress_port_threshold_yellow=1200 egress_port_threshold_red=1100 " % (x, 1300 + x))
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
                if gone:                                   # the device goes away: the handle closes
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


def path_of(sbin):
    """the scheduler path the model's topology gives: follow kept, chained (not T-CONT, port 255) schedulers, <= 9, no repeat"""
    p, s = [], sbin >> 3
    while s < 128 and len(p) < 9 and s not in p:
        p.append(s)
        if s not in SCHED or s == 0:                 # not kept, or use_tcont (only scheduler 0 ends at a T-CONT)
            break
        s = (s + 93) % 128
    return p


def us_row(d, qs):
    if d[1] >> 31 == 0:
        return 0, None
    q = d[0] & 0xff
    kq = next((x for x in qs if x["idx"] == q), None)
    return 1, {"queue": q, "egress_port": kq["egress_port"] if kq else None, "tcont": kq["tcont"] if kq else None,
               "meter": d[1] & 0x1ff if d[0] >> 31 else None, "queue_marking": (d[0] >> 22) & 7, "color_marking": (d[0] >> 16) & 7,
               "exception_profile": (d[0] >> 28) & 7, "ext_vlan": (d[0] >> 8) & 0x7f if (d[0] >> 15) & 1 else None}


def ds_row(d):
    if d[3] >> 31 == 0:
        return 0, None
    nb = ((d[3] >> 12) & 7) + 1
    bps = [((d[0] if k < 4 else d[1]) >> (8 * (k % 4))) & 0x7f for k in range(nb)]
    return 1, {"bridge_ports": bps, "loop": (d[3] >> 28) & 1, "lan_port": (d[3] >> 17) & 7, "queue_select": (d[3] >> 21) & 1,
               "queue_offset": (d[3] >> 3) & 7, "mc": (d[3] >> 20) & 1, "interworking": d[3] & 7,
               "meter": d[2] & 0x1ff if (d[2] >> 9) & 1 else None, "color_marking": (d[2] >> 26) & 7,
               "exception_profile": (d[2] >> 21) & 7, "ext_vlan": (d[2] >> 13) & 0x7f if (d[2] >> 20) & 1 else None}


def model(gem_ids=None):
    """the expected qos_hw section (without calls / errors / cost_ms) and the expected command sequence"""
    cmds = []
    tc = []
    used = set()
    for i in range(32):
        cmds.append("gpe_tcont_get %d" % i)
        if i in TCONTS:
            al, r, p = TCONTS[i]
            tc.append({"idx": i, "alloc_id": al, "egress_port": None if r == 127 else r, "preempt_port": None if p == 127 else p})
            used |= {x for x in (r, p) if x < 72}
    sc = []
    for s in range(128):
        cmds.append("gpescg %d" % s)
        if s in SCHED:
            cmds.append("gpe_scheduler_get %d" % s)
            sc.append({"idx": s, "weight": s * 2, "level": s % 4, "use_tcont": int(s == 0), "scheduler_id": 65280 + s,
                       "port_idx": 255, "connected": (s + 93) % 128, "use_regular": 0, "policy": 2, "priority_weight": 0})
    sh = []
    for i in range(256):
        cmds.append("gpetbscg %d" % i)
        if i in SHAPERS:
            cmds.append("gpetbsg %d" % i)
            b = SHAPERS[i]
            sh.append({"idx": i, "mode": i % 2, "cir": 312500000, "pir": 312500000, "cbs": 16000000, "pbs": 16000000 + i,
                       "sbin": b, "scheduler": b >> 3, "input": b & 7})
    qs = []
    for q in range(256):
        cmds.append("gpeeqcg %d" % q)
        if q not in QUEUES:
            continue
        cmds.append("gpeeqg %d" % q)
        e, s = QUEUES[q]
        used.add(e)
        t = next((i for i in sorted(TCONTS) if e in TCONTS[i][1:]), None)
        qs.append({"idx": q, "egress_port": e, "sbin": s, "scheduler": s >> 3, "input": s & 7, "tcont": t, "weight": q % 7 + 1,
                   "mode": q % 3, "sbin_enable": 1, "wred": 1, "avg_weight": 3, "size": 4, "reservation": 40, "thr_red": 0,
                   "thr_green_max": 1280, "thr_green_min": 1270, "thr_yellow_max": 1260, "thr_yellow_min": 1250, "p_green": 0,
                   "p_yellow": 1, "path": path_of(s), "shaper": next((i for i in sorted(SHAPERS) if SHAPERS[i] == s), None)})
    me = []
    for m in range(0, 512, 2):
        cmds.append("gpemcg %d" % m)
        if m in METERS:
            me.append({"idx": m, "cir": 1000 + m, "pir": 2000, "cbs": 100, "pbs": 200, "color_aware": 1, "mode": 1})
    gems = []
    for gid in (range(4096) if gem_ids is None else gem_ids):
        if gid >= 4096:
            continue
        cmds.append("gpegpg %d" % gid)
        if gid in GEMS:
            g = GEMS[gid]
            e = dict(zip(("id", "idx", "is_omci", "is_mc", "direction", "enable", "encryption"), (gid,) + g))
            cmds += ["gpetr 33 %d" % g[0], "gpetr 25 %d" % g[0]]
            e["us_valid"], e["us"] = us_row(US_ROWS.get(g[0], (0, 0)), qs)
            d = DS_ROWS.get(g[0], (0, 0, 0, 0))
            e["ds_valid"], e["ds"] = (None, None) if d is None else ds_row(d)
            gems.append(e)
    ep = []
    for e in sorted(used):
        cmds.append("gpeepcg %d" % e)
        ep.append({"epn": e, "enable": 1, "thr_unassigned": 1375, "thr_green": 1300 + e, "thr_yellow": 1200, "thr_red": 1100})
    return {"tconts": tc, "gem_ports": gems, "queues": qs, "schedulers": sc, "shapers": sh, "meters": me, "egress_ports": ep}, cmds


def tr_ok(c):
    """`gpetr <25|33> <0..255>`: the only three-token command (an unmasked row would change the COP command — W631 §2.4)"""
    a = c.split()
    return len(a) == 3 and a[0] == "gpetr" and a[1] in ("25", "33") and a[2].isdigit() and int(a[2]) < 256


def gate(dev, name):
    got = dev.cmds()
    bad = [c for c in got if not tr_ok(c) and (len(c.split()) != 2 or c.split()[0] not in VERBS or c.split()[0] == "gpetr" or
                                               c.split()[0] in NEVER or not c.split()[1].isdigit())]
    dup = len(got) - len(set(got))
    check(name, got and not bad and not dup, "bad %s, %d duplicates" % (bad[:5], dup))


def section(out):
    try:
        d = json.loads(out)
        return d, d.get("qos_hw") or {}
    except ValueError:
        return None, {}


def scen_basic(a, keep):
    t = Dir(a.root, "basic")
    dev = QosDev(t, "onu0")
    rc, out, err, dt = run([a.bin], t.d)
    print("info qh: the full walk took %.2f s under qemu (%d commands)" % (dt, len(dev.cmds())))
    d, s = section(out)
    check("qh.rc0", rc == 0, (rc, err[-300:]))
    errs = SC.validate_text(out, "qos_hw", [CANARY]) if d else ["not JSON: " + out[:200]]
    check("qh.golden_schema_no_canary", not errs, "; ".join(errs[:4]))
    want, cmds = model()
    for k in want:
        check("qh.section:" + k, s.get(k) == want[k], {"got": (s.get(k) or [])[:3], "want": want[k][:3],
                                                       "n": (len(s.get(k) or []), len(want[k]))})
    check("qh.section_tail", s.get("errors") == [] and s.get("calls") == len(cmds) and isinstance(s.get("cost_ms"), int) and
          list(s)[-3:] == ["calls", "errors", "cost_ms"], {k: s.get(k) for k in ("calls", "errors", "cost_ms")})
    check("qh.commands_exact", dev.cmds() == cmds, "got %d, want %d; first diff %s" % (
        len(dev.cmds()), len(cmds), next(((i, x, y) for i, (x, y) in enumerate(zip(dev.cmds(), cmds)) if x != y), None)))
    gate(dev, "qh.only_getters")
    check("qh.envelope", d and d.get("tool") == "qos_hw" and d.get("schema") == "omci-ng/1" and list(d)[-2:] == ["uptime_s", "updated_s"],
          (d or {}).get("tool"))
    if keep and not errs:
        k = os.path.join(keep, "qos_hw")
        os.makedirs(k, exist_ok=True)
        open(os.path.join(k, "qos_hw.json"), "w").write(out)
        open(os.path.join(k, "qos_hw.canaries"), "w").write(CANARY + "\n")
    dev.stop_flag = True


def scen_ids(a):
    t = Dir(a.root, "ids")
    dev = QosDev(t, "onu0")
    rc, out, err, _ = run([a.bin, "--gem-ids", "3000,5,4095"], t.d)
    d, s = section(out)
    want, cmds = model([3000, 5, 4095])
    check("qh.gem_ids", rc == 0 and s.get("gem_ports") == want["gem_ports"] and
          [c for c in dev.cmds() if c.startswith("gpegpg")] == ["gpegpg 3000", "gpegpg 5", "gpegpg 4095"], (rc, s.get("gem_ports")))
    n0 = len(dev.cmds())
    rc, out, err, _ = run([a.bin, "--gem-max", "0"], t.d)
    d, s = section(out)
    check("qh.gem_max_0", rc == 0 and s.get("gem_ports") == [] and not [c for c in dev.cmds()[n0:] if c.startswith("gpegpg")],
          rc)
    for bad in (["--gem-ids", "1,x"], ["--gem-ids", "4096"], ["--gem-max", "4097"], ["--nope"], ["--gem-ids"]):
        rc, out, err, _ = run([a.bin] + bad, t.d)
        # W855: rc 2 (was 1), the bad argument named before the usage
        check("qh.usage_rc2:" + " ".join(bad), rc == 2 and out == "" and "usage" in err and
              ("'%s'" % bad[-1]) in err.split("usage:")[0], (rc, out[:80], err[:160]))
    rc, out, err, _ = run([a.bin, "--help"], t.d)
    check("qh.help_rc0", rc == 0 and out.startswith("usage: qos_hw") and err == "", (rc, err[:80]))
    dev.stop_flag = True


def scen_vanish(a):
    t = Dir(a.root, "vanish")
    dev = QosDev(t, "onu0", vanish_after=100)
    rc, out, err, _ = run([a.bin], t.d)
    d, s = section(out)
    errs = SC.validate_text(out, "qos_hw", [CANARY]) if d else ["not JSON"]
    want, cmds = model()
    vv = cmds[100].split()[0]                        # the command the device vanished on (the 101st)
    check("qh.vanish", rc == 0 and not errs and s.get("errors") == ["transport:" + vv] and s.get("tconts") == want["tconts"] and
          s.get("queues") == [] and s.get("gem_ports") == [] and s.get("egress_ports") == [] and len(dev.cmds()) == 101 and
          s.get("calls") == 101, (rc, errs[:2], s.get("errors"), vv, len(dev.cmds()), s.get("calls")))
    dev.stop_flag = True


def scen_nodev(a):
    t = Dir(a.root, "nodev")
    rc, out, err, _ = run([a.bin], t.d)
    d, s = section(out)
    errs = SC.validate_text(out, "qos_hw", [CANARY]) if d else ["not JSON"]
    check("qh.nodev_rc2", rc == 2 and not errs and s.get("errors") == ["no_device"] and s.get("calls") == 0, (rc, errs[:2], s))


def scen_omng(a):
    t = Dir(a.root, "omng")
    rc, out, err, _ = run([a.omng, "qos_hw"], t.d)
    d, s = section(out)
    errs = SC.validate_text(out, "qos_hw", [CANARY]) if d else ["not JSON: " + out[:100] + err[:200]]
    check("qh.omng_dispatch_nodev", rc == 2 and not errs and s.get("errors") == ["no_device"], (rc, errs[:2]))
    rc, out, err, _ = run([a.omng, "qos_hw", "--bogus"], t.d)
    check("qh.omng_usage", rc == 2 and "usage: qos_hw" in err, (rc, err[:120]))


def scen_unitdoc(a):
    p = os.path.join(a.root, "unit_emit.json")
    r = subprocess.run([a.unit, "--emit", p], capture_output=True, text=True)
    errs = SC.validate_text(open(p, encoding="latin1").read(), "qos_hw", [CANARY]) if r.returncode == 0 else ["rc %d" % r.returncode]
    check("qh.unit_doc_schema", not errs, "; ".join(errs[:4]))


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
        print("qh_sbx: BROKEN PROBE: --root must be an existing EMPTY directory: %s" % a.root)
        return 2
    for x in (a.bin, a.omng, a.unit):
        if not os.access(x, os.X_OK):
            print("qh_sbx: BROKEN PROBE: %s is not executable" % x)
            return 2
    scen = {"basic": lambda: scen_basic(a, a.keep_status), "ids": lambda: scen_ids(a), "vanish": lambda: scen_vanish(a),
            "nodev": lambda: scen_nodev(a), "omng": lambda: scen_omng(a), "unitdoc": lambda: scen_unitdoc(a)}
    for n in (scen if a.scen == "all" else a.scen.split(",")):
        scen[n]()
    print("qh_sbx: %d passed, %d failed%s" % (len(PASSES), len(FAILS), (": " + ", ".join(FAILS)) if FAILS else ""))
    if not PASSES:
        print("qh_sbx: BROKEN PROBE: nothing asserted")
        return 2
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
