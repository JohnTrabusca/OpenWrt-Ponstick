# SPDX-License-Identifier: GPL-2.0-only
"""fw_counters — the INDEPENDENT check of a frame walk: the tick file's per-bridge-port / per-GEM traffic counters against what the
model predicts from the tables alone. The model never reads a counter; this module reads both and reports agreements and
disagreements. Counters are cumulative since boot while the tables are a snapshot, so a table change during the run makes a
disagreement explainable — each check therefore needs >= MIN frames before it can disagree.

Checks (each row: id, bridge port / GEM, observed, predicted, verdict ok | DISAGREE | n/a):
  C-REACH     a bridge port with frames OFFERED at egress (ebp_good + ebp_discard >= MIN) must be a port the model floods some class to
  C-FLOOD     learning off in the bridge: a port X must be offered >= 0.9 x the frames admitted (ibp_good - ibp_discard) at the
              entry ports whose EVERY admitted class the model floods to X
  C-CONSERVE  a port X cannot be offered more than its predicted feeders (the entry ports SOME class floods to X from) admitted,
              + 2 % + 50 (the counters are read one after another while traffic flows)
  C-EDROP     a port with ebp_discard >= MIN must be one where the model drops some class at egress (filter / untagged drop)
  C-IDROP     a DS entry port where the model drops EVERY class at entry must show ibp_discard ~ ibp_good, and one where it
              drops none must show ibp_discard << ibp_good
  C-GEM-TX    a GEM with tx_frames >= MIN must be an upstream destination of some class
  C-PMAPPER   a p-mapper port with ebp_good >= MIN must have >= 1 of the model's GEMs for it transmitting
"""
MIN = 1000


def check(res, ctr, st, minimum=MIN):
    rows = []
    bpc, gemc = ctr["bp"], ctr["gem"]
    cls = [c for c in res["classes"] if c["da"] != "uuc"]
    offered = set()
    egress_drop = set()
    for c in res["classes"]:
        offered.update(c["offered_bps"])
        egress_drop.update(c["egress_dropped_bps"])
    up_gems = {d["gem"] for c in res["classes"] for d in c["dests"] if d["to"] == "gem"}

    def add(cid, obj, obs, pred, ok):
        rows.append({"check": cid, "at": obj, "observed": obs, "predicted": pred,
                     "verdict": "ok" if ok is True else ("n/a" if ok is None else "DISAGREE")})

    for bp, x in sorted(bpc.items()):
        off = x["ebp_good"] + x["ebp_discard"]
        if off >= minimum:
            add("C-REACH", "bp %d" % bp, "offered %d" % off, "flooded to" if bp in offered else "never offered",
                bp in offered)
        if x["ebp_discard"] >= minimum:
            add("C-EDROP", "bp %d" % bp, "ebp_discard %d" % x["ebp_discard"],
                "egress drop predicted" if bp in egress_drop else "no egress drop predicted", bp in egress_drop)
    # C-FLOOD (lower bound) and C-CONSERVE (upper bound), per egress port X over the entry ports E feeding it:
    #   always(E) = the ports EVERY class admitted at E is offered to; sometimes(E) = the ports SOME class is offered to
    bits = st.get("bp_bits")
    bridge_of = {b["idx"]: b["bridge"] for b in st["vlan_hw"]["bridge_ports"]}
    learning_bridges = None
    if bits is not None:
        learning_bridges = {bridge_of.get(b) for b, v in bits.items() if v.get("learning_enable")}
    always_in, some_in = {}, {}
    by_entry = {}
    for c in cls:
        for e in c["entered_bps"]:
            by_entry.setdefault(e, []).append(set(c["offered_bps"]))
    for e, sets in by_entry.items():
        for x in set.intersection(*sets):
            always_in.setdefault(x, set()).add(e)
        for x in set.union(*sets):
            some_in.setdefault(x, set()).add(e)
    adm = {e: bpc[e]["ibp_good"] - bpc[e]["ibp_discard"] for e in bpc}
    for x in sorted(set(always_in) | set(some_in)):
        if x not in bpc:
            continue
        off = bpc[x]["ebp_good"] + bpc[x]["ebp_discard"]
        lo = sum(adm.get(e, 0) for e in always_in.get(x, ()))
        hi = sum(adm.get(e, 0) for e in some_in.get(x, ()))
        fe = sorted(always_in.get(x, ()))
        if lo >= minimum:
            if learning_bridges is None or bridge_of.get(x) in learning_bridges:
                add("C-FLOOD", "bp %d <- %s" % (x, fe), "offered %d / admitted %d" % (off, lo),
                    "n/a: learning on in this bridge (known unicast may skip the port)", None)
            else:
                add("C-FLOOD", "bp %d <- %s" % (x, fe), "offered %d / admitted %d" % (off, lo), ">= 0.9 x admitted",
                    off >= 0.9 * lo)
        hi = sum(bpc[e]["ibp_good"] for e in some_in.get(x, ()) if e in bpc)
        exc = off - hi
        exact = [e for e in bpc if e != x and e not in some_in.get(x, ()) and adm[e] > 0 and adm[e] == exc]
        if exact:
            add("C-CONSERVE", "bp %d <- %s" % (x, sorted(some_in.get(x, ()))), "offered %d = feeders' ibp_good %d + EXACTLY "
                "bp %s's admitted %d" % (off, hi, exact, exc), "no path from bp %s to bp %d" % (exact, x), False)
        elif off >= minimum or hi >= minimum:
            add("C-CONSERVE", "bp %d <- %s" % (x, sorted(some_in.get(x, ()))), "offered %d, feeders' ibp_good %d (excess %d)"
                % (off, hi, exc), "offered <= 1.02 x feeders + 50", off <= 1.02 * hi + 50)
    # C-IDROP: DS entry ports. The counters cannot say which DA kind the bulk was: a port where the broadcast and the
    # unknown-multicast classes disagree is judged on 'mc' only when the GEM is flagged multicast, else n/a. A port that is also
    # a LAN port's entry is skipped (its ibp counters mix both directions).
    ismc = {s["gem"]: s["is_mc"] for s in res["services"]}
    lan_entries = {l["interworking"]["bridge_port"] for l in st["vlan_hw"]["lan_ports"]}
    ent = {}
    for c in res["classes"]:
        if c["dir"] != "down" or c["da"] == "uuc":
            continue
        for e in c["entry_bps"]:
            ent.setdefault(e, {}).setdefault(c["da"], []).append(e in c["entered_bps"])
            ent[e].setdefault("_mc_gem", ismc.get(c["gem"]))
    for e, by in sorted(ent.items()):
        if e not in bpc or bpc[e]["ibp_good"] < minimum or e in lan_entries:
            continue
        x = bpc[e]
        frac = x["ibp_discard"] / x["ibp_good"]
        verdicts = {}
        for da in ("bc", "mc"):
            if da in by:
                verdicts[da] = "none" if not any(by[da]) else ("all" if all(by[da]) else "some")
        if len(set(verdicts.values())) > 1 and not by.get("_mc_gem"):
            add("C-IDROP", "bp %d" % e, "discard %.3f of %d" % (frac, x["ibp_good"]),
                "n/a: broadcast %s / unknown-MC %s enter, and the GEM is not flagged multicast" %
                (verdicts.get("bc"), verdicts.get("mc")), None)
            continue
        v = verdicts.get("mc") if by.get("_mc_gem") and "mc" in verdicts else verdicts.get("bc", verdicts.get("mc"))
        if v == "none":
            add("C-IDROP", "bp %d" % e, "discard %.3f of %d" % (frac, x["ibp_good"]), "every class dropped at entry",
                frac > 0.9)
        elif v == "all":
            add("C-IDROP", "bp %d" % e, "discard %.3f of %d" % (frac, x["ibp_good"]), "no class dropped at entry",
                frac < 0.1)
    for gid, x in sorted(gemc.items()):
        if x["tx_frames"] >= minimum and x["idx"] != 255:
            add("C-GEM-TX", "GEM %d" % gid, "tx %d" % x["tx_frames"],
                "an upstream destination" if gid in up_gems else "never an upstream destination", gid in up_gems)
    pm = {}
    for c in res["classes"]:
        for d in c["dests"]:
            if d["to"] == "gem" and d["via"].startswith("pmapper"):
                pm.setdefault(d["bp"], set()).add(d["gem"])
    for bp, gems in sorted(pm.items()):
        if bp in bpc and bpc[bp]["ebp_good"] >= minimum:
            tx = {g: gemc.get(g, {}).get("tx_frames", 0) for g in sorted(gems)}
            add("C-PMAPPER", "bp %d" % bp, "GEM tx %s" % tx, "one of GEMs %s" % sorted(gems),
                any(v > 0 for v in tx.values()))
    if ctr.get("resets") and ctr["resets"] > 1:
        for r in rows:
            if r["verdict"] == "DISAGREE":
                r["note"] = "the counters span %d MIB resets (tables rebuilt; bridge-port indices may have moved)" % ctr["resets"]
    return rows
