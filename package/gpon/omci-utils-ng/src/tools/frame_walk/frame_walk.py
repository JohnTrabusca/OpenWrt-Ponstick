#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""frame_walk — the chip forwarding model: which services does this GPE table state deliver? (TASKS #672, W963)

usage: frame_walk.py INPUT [--json] [--expect EXPECT.json] [--no-supplement] [--classes] [--selftest]

INPUT is a pon_watch tick file (`*.scrubbed.txt`: its `omng vlan_hw` document + the `/proc/driver/onu/gpe_bridge` and
`gpe_bridgeport` tables beside it), an `omng vlan_hw` document (STATUS_SCHEMA §15), or a `frame_walk-state/1` document (the
corpus runner's simulated end state). The model reads TABLES only: the tick file's traffic counters are never an input.

It enumerates the frame classes that matter — upstream on every valid LAN port: untagged (per Ethertype when a rule filters one),
priority-tagged, every VID any rule / filter / FID mentions, one VID nobody mentions, the double-tagged shapes the rules name;
downstream on every non-OMCI GEM with a DS row: the same shapes — and walks each through
  up:   LAN ingress ext-VLAN -> the LAN port's interworking bridge port -> ingress tagging filter -> bridge membership -> flood set
        (split horizon, flood-disable bits) -> egress tagging filter -> tp: p-mapper -> GEM(s) / GEM / LAN -> US GEM ext-VLAN
  down: DS GEM ext-VLAN -> each bridge port the DS row names -> ingress filter -> membership -> flood set -> egress filter
        -> LAN egress (or multicast-egress) ext-VLAN -> LAN port
  igmp: (TASKS #740) the router's IGMP joins, an upstream class of their own (DA kind `igmp`, IPv4 shapes) where the line has
        multicast: LAN multicast-ingress set (H-MC-INGRESS) instead of the plain ingress set, then as `up`; never in SERVICES or
        FINDINGS (those read the `bc` classes) — an --expect `up` row with "da": "igmp" asserts it
Each class gets its destinations with the tags as they leave (more than one GEM path = duplication; none = dropped, with the step).
Then a SERVICES view (per GEM: the LAN-side frames reaching it upstream, what it delivers downstream) and FINDINGS (duplicate
upstream, an unreachable ext-VLAN rule, a LAN VID with no return path, a stranded GEM, a void LAN entry).

Every step is tagged with what it rests on: the table FIELDS are DATA (oracle formatter layouts, W642 / W962), what the PE firmware
and COP microcode DO with them is INFERENCE (W962 §2 item 1). Each such inference is a named HYPOTHESIS below; the model re-walks
the state with each hypothesis flipped to its alternative, and every class / service / finding lists the hypotheses it RESTS ON
(used on its path) and the ones it is SENSITIVE TO (the flip changes the outcome).

--json          the whole result as one document (format frame_walk/1)
--expect FILE   assertions (`up` / `down` service rows, `findings`): rc 1 when any fails
--no-supplement ignore the tick file's bridge / bridge-port proc tables (vlan_hw's own content only)
--classes       print every class, not only the services and findings
--selftest      the mutation selftest (fw_selftest.py)

exit: 0 printed (and every --expect assertion held) · 1 an --expect assertion failed · 2 BROKEN PROBE (the input is not a
readable table state: no vlan_hw document, the document's walk reported errors, an ext-VLAN set read without its end bit, or the
enumeration produced no class while a LAN port and a GEM exist)

LIMITATIONS: see W963_frame_walk.md §6 — no MAC-level model (learned = "one of these ports"), no multicast forwarding tables
(IGMP joins), the p-mapper row is not read (a p-mapper's GEMs = the DS rows naming its bridge port; which one by PCP is not
known), egress_filter_mask / port_state / forwarding_method / FID cross_connect are reported, not modelled, TPIDs ignored.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_input  # noqa: E402

FORMAT = "frame_walk/1"
ETH_CODE = {"ipoe": 1, "pppoe": 2, "arp": 3, "ipv6": 4}
ETHS_ALL = ["ipoe", "pppoe", "arp", "ipv6", "other"]
KIND = {0: "lan", 1: "unknown", 2: "pmapper", 3: "gem"}   # stock2 omcid @0x490ac8 (omcid_api_vlan.c:956), DATA secondary
ANI = ("pmapper", "gem")

# ---------------------------------------------------------------------------------------------------------- hypotheses
# id -> (statement, basis, the alternative the sensitivity pass walks, the semantics key, base value, alt value)
HYP = {
    "H-EXT-ORDER": ("an ext-VLAN set is searched non-default rows first (row order, first match), then default rows",
                    "INFERENCE: W642 §4.4 (the default bit = 'applies when no other matches'); the order is microcode",
                    "every row in row order, first match", "ext_order", "twopass", "row"),
    "H-EXT-NOMATCH": ("a frame no rule of a set matches passes that stage unchanged",
                      "INFERENCE: G.988 9.3.13's implicit pass; the microcode is not read", "it is dropped",
                      "ext_nomatch", "pass", "drop"),
    "H-ENTRY": ("a frame received on LAN port L enters the bridge port in L's interworking_index (option 0)",
                "DATA: the field (W962 §4.1, the LAN row's only forwarding selector); INFERENCE: the firmware uses it so",
                None, None, None, None),
    "H-FLOOD-DOMAIN": ("a flooded frame goes to the bridge's member slots whose flood bit is set (PE 0x4c)",
                       "DATA: the slot / flood-mask layout (W962 §6); INFERENCE: the firmware floods by it",
                       "every valid bridge port with the same bridge_index", "flood_domain", "table", "index"),
    "H-MEMBER-INGRESS": ("a frame entering a bridge port that is NOT in its bridge's member slots is still flooded to the "
                         "member list (membership governs where a flood GOES, not where a frame may come FROM)",
                         "INFERENCE, CALIBRATED on counters (W963 §4.2: the first base 'dropped' was refuted — in 9 of 9 Daniil "
                         "walks the LAN port's egress count exceeds its member feeders by exactly what the non-member MC "
                         "port admitted)", "such a frame is dropped", "member_ingress", False, True),
    "H-SPLIT-ANI": ("no forwarding from an ANI-side bridge port (p-mapper / GEM) to another ANI-side port",
                    "INFERENCE (validated by counters, §4: MEO bp1 ibp_good == bp0 ebp_good)",
                    "ANI-to-ANI flooding happens", "split_ani", True, False),
    "H-LAN-LAN": ("LAN-side bridge ports (tp_type 0) forward to each other (LAN port 0 <-> the IP-host port 4)",
                  "INFERENCE: the bridge default; local_switching_enable's meaning is firmware (W962 §2 item 4)",
                  "no LAN-to-LAN forwarding", "lan_lan", True, False),
    "H-TF": ("a bridge port's egress tagging filter tests frames LEAVING through it, the ingress filter frames ENTERING; a "
             "tagged frame passes per the filter's mode on (TCI & mask); an untagged frame per the port's untagged-drop bit",
             "DATA: fields (W559 §4, W642 §1.4); INFERENCE: the direction convention (W962 §2 item 5)",
             "the two directions swapped", "tf_dir", "named", "swapped"),
    "H-PMAPPER": ("a p-mapper bridge port reaches the GEMs whose DS row names that bridge port (one of them per frame, by PCP)",
                  "INFERENCE: the p-mapper row (PE 0x42) is not read by vlan_hw; the DS rows are its only witness",
                  None, None, None, None),
    "H-MC-EGRESS": ("a frame from a multicast GEM leaves a LAN port through the LAN row's multicast-egress set when enabled",
                    "INFERENCE: field names (W642 §1.6 ext_vlan_mc_enable_egress / index)", "the plain egress set",
                    "mc_egress", "mc", "plain"),
    "H-MC-INGRESS": ("an IGMP / MLD frame from a LAN port (a join) takes the LAN row's multicast-ingress set when enabled, in "
                     "place of the plain ingress set (TASKS #740)",
                     "INFERENCE: field names (W642 §1.6 ext_vlan_mc_enable_ingress / index); stock2 programs the profile's "
                     "upstream IGMP tag control (G.988 9.3.27 attr 5) there (omcid_api_mcast.c omci_api_mcast_ext_vlan_set)",
                     "the plain ingress set", "mc_ingress", "mc", "plain"),
    "H-FLOOD-DISABLE": ("uuc/umc_flood_disable on a bridge port stop the flooding of unknown unicast / multicast that ENTERS "
                        "the bridge through that port (the vendor sets umc on the multicast GEM's own port)",
                        "INFERENCE from field names (W962 §2 item 4), CALIBRATED on counters (W963 §4.2: sudo's multicast "
                        "port drops 100 % of 418 M frames with no filter and no other table reason once H-MEMBER-INGRESS "
                        "fell); indistinguishable from 'an MC GEM's multicast needs an MC forwarding entry'",
                        "they stop flooding TO that port", "flood_disable_at", "ingress", "egress"),
    "H-STAGE": ("upstream: LAN ingress ext-VLAN before the bridge, US GEM ext-VLAN after; downstream: DS GEM ext-VLAN before, "
                "LAN egress then egress2 after; filters see the frame between the two",
                "INFERENCE: W962 §10 (the order of DS GEM vs LAN egress is UNDETERMINABLE from mod_onu)", None, None, None, None),
    "H-LEARN": ("a known unicast DA goes to the one bridge port its MAC was learned on, if that port has learning_enable; "
                "with learning off everywhere, known unicast floods like unknown",
                "DATA: learning_enable (gpe_bridgeport); INFERENCE: the firmware's learning", None, None, None, None),
}
BASE_SEM = {v[3]: v[4] for v in HYP.values() if v[3]}


def sem_alt(hid, base=None):
    s = dict(base or BASE_SEM)
    s[HYP[hid][3]] = HYP[hid][5]
    return s


# ------------------------------------------------------------------------------------------------------------- frames
def fdesc(fr):
    t = fr["tags"]
    if not t:
        s = "untagged"
    elif len(t) == 1:
        s = "prio-tagged" if t[0][0] == 0 else "vid %s" % t[0][0]
    else:
        s = "vid %s/%s" % (t[0][0], t[1][0])
    if t and any(x[1] not in (0,) for x in t):
        s += " pcp " + "/".join(str(x[1]) for x in t)
    if fr.get("eth", "any") != "any":
        s += " " + fr["eth"]
    return s


def tags_desc(tags):
    if tags is None:
        return None
    if not tags:
        return "untagged"
    return "/".join(("prio" if v == 0 else str(v)) for v, _ in tags)


class Model:
    def __init__(self, st, probe_vids=()):
        self.st = st
        self.probe_vids = tuple(probe_vids or ())     # VIDs a caller names (W1127): walked as their own class, never "other"
        vh = st["vlan_hw"]
        self.vh = vh
        self.bps = {b["idx"]: b for b in vh.get("bridge_ports", [])}
        self.lans = {l["idx"]: l for l in vh.get("lan_ports", [])}
        self.gems = [g for g in vh.get("gem_ports", []) if not g.get("is_omci")]
        self.gem_by_idx = {g["idx"]: g for g in self.gems}
        self.tfs = {t["idx"]: t for t in vh.get("tagging_filters", [])}
        self.sets = {e["idx"]: e for e in vh.get("ext_vlans", [])}
        self.bridges = st.get("bridges")
        self.bits = st.get("bp_bits")
        self.fids = st.get("fids")
        self.rule_hits = {}        # (set, row) -> count, base semantics only
        self.base_sem = BASE_SEM
        self.trace = {"entered": [], "offered": [], "egress_dropped": []}
        self.warn = []

    # -------------------------------------------------------------------- inputs that make the probe unusable
    def broken(self):
        why = []
        errs = self.vh.get("errors") or []
        if errs:
            why.append("the vlan_hw walk reported errors: %s" % ",".join(errs))
        for e in self.sets.values():
            if e.get("valid") and not e.get("end_seen", True):
                why.append("ext-VLAN set %d read without its end bit" % e["idx"])
        return why

    # -------------------------------------------------------------------- the enumeration
    def vids(self):
        v = set()
        for e in self.sets.values():
            for r in e.get("rules", []):
                f = r["filter"]
                for side in ("outer", "inner"):
                    if f[side].get("vid") is not None:
                        v.add(f[side]["vid"])
                for tg in ("taga", "tagb"):
                    t = r["treatment"][tg]
                    if t["treatment"] <= 10 and t["vid"] <= 4094:
                        v.add(t["vid"])
        for t in self.tfs.values():
            for x in t.get("vids", []):
                v.add(x)
        for f in self.fids or []:
            if f["vid"]:
                v.add(f["vid"])
        v.update(int(x) for x in self.probe_vids)
        v.discard(0)
        return sorted(x for x in v if 0 < x <= 4094)

    def other_vid(self, vids):
        x = 4000
        while x in vids:
            x -= 1
        return x

    def eth_variants(self):
        for e in self.sets.values():
            for r in e.get("rules", []):
                if r["filter"].get("ethertype"):
                    return ETHS_ALL
        return ["any"]

    def classes(self):
        vids = self.vids()
        other = self.other_vid(vids)
        eths = self.eth_variants()
        shapes = [[]] + [[(0, 0)]] + [[(v, 0)] for v in vids + [other]]
        dbl = set()
        for e in self.sets.values():
            for r in e.get("rules", []):
                f = r["filter"]
                if 2 in f["tags"]:
                    dbl.add((f["outer"].get("vid") if f["outer"].get("vid") is not None else other,
                             f["inner"].get("vid") if f["inner"].get("vid") is not None else other))
        dbl.add((other, other))
        shapes += [[(a, 0), (b, 0)] for a, b in sorted(dbl)]
        out = []
        for s in shapes:
            for eth in eths:
                out.append({"tags": [list(x) for x in s], "eth": eth,
                            "other": any(x[0] == other for x in s)})
        return out, vids, other

    # -------------------------------------------------------------------- ext-VLAN
    def _match(self, r, fr):
        f = r["filter"]
        tags = fr["tags"]
        n = min(len(tags), 2)
        if n not in f["tags"]:
            return False
        if f.get("ethertype"):
            if ETH_CODE.get(fr["eth"]) not in f["ethertype"]:
                return False
        if n >= 1:
            o = f["outer"]
            if o.get("vid") is not None and tags[0][0] != o["vid"]:
                return False
            if o.get("prio") is not None and tags[0][1] != o["prio"]:
                return False
        if n == 2:
            i = f["inner"]
            if i.get("vid") is not None and tags[1][0] != i["vid"]:
                return False
            if i.get("prio") is not None and tags[1][1] != i["prio"]:
                return False
        return True

    def _treat(self, r, fr):
        t = r["treatment"]
        if t["discard"]:
            return None
        tags = fr["tags"]
        n = min(len(tags), 2)
        new = []
        for tg in ("taga", "tagb"):
            x = t[tg]
            if x["treatment"] > 10:
                continue
            vc, pc = x["vid"], x["treatment"]
            if vc <= 4094:
                vid = vc
            elif vc == 4096:
                vid = tags[1][0] if n == 2 else "?"
            elif vc == 4097:
                vid = tags[0][0] if n >= 1 else "?"
            else:
                vid = "?"
            if pc <= 7:
                pcp = pc
            elif pc == 8:
                pcp = tags[1][1] if n == 2 else "?"
            elif pc == 9:
                pcp = tags[0][1] if n >= 1 else "?"
            else:
                pcp = "?"       # 10: from DSCP
            new.append([vid, pcp])
        if n >= 1 and t["keep_outer"]:
            new.append(list(tags[0]))
        if n >= 2 and t["keep_inner"]:
            new.append(list(tags[1]))
        new += [list(x) for x in tags[2:]]
        return {"tags": new, "eth": fr["eth"], "other": fr.get("other", False)}

    def ext_apply(self, sidx, fr, sem, used):
        """-> (frame or None, step dict)"""
        e = self.sets.get(sidx)
        if e is None or not e.get("valid"):
            return fr, {"step": "ext-vlan %s" % sidx, "basis": "DATA", "note": "set not valid: frame unchanged"}
        used.add("H-EXT-ORDER")
        used.add("H-EXT-NOMATCH")
        rules = [r for r in e.get("rules", []) if r.get("treatment_valid", 1)]
        if sem["ext_order"] == "twopass":
            order = [r for r in rules if not r["filter"].get("default")] + [r for r in rules if r["filter"].get("default")]
        else:
            order = rules
        for r in order:
            if self._match(r, fr):
                if sem is self.base_sem:
                    self.rule_hits[(sidx, r["row"])] = self.rule_hits.get((sidx, r["row"]), 0) + 1
                out = self._treat(r, fr)
                return out, {"step": "ext-vlan %d row %d" % (sidx, r["row"]), "set": sidx, "row": r["row"], "basis": "INFERENCE",
                             "result": "discard" if out is None else tags_desc(out["tags"])}
        if sem["ext_nomatch"] == "drop":
            return None, {"step": "ext-vlan %d: no rule matches" % sidx, "set": sidx, "basis": "INFERENCE", "result": "discard"}
        return fr, {"step": "ext-vlan %d: no rule matches" % sidx, "set": sidx, "basis": "INFERENCE", "result": "unchanged"}

    # -------------------------------------------------------------------- tagging filters
    def tf_pass(self, bp, direction, fr, sem, used):
        """direction 'in' (entering the bridge through bp) / 'out' (leaving through bp) -> (ok, why)"""
        used.add("H-TF")
        d = direction
        if sem["tf_dir"] == "swapped":
            d = "out" if d == "in" else "in"
        fidx = bp["ingress_filter"] if d == "in" else bp["egress_filter"]
        udrop = bp["ingress_untagged_drop"] if d == "in" else bp["egress_untagged_drop"]
        name = "%s filter" % ("ingress" if d == "in" else "egress")
        if not fr["tags"]:
            if udrop:
                return False, "%s untagged-drop on bp %d" % (name, bp["idx"])
            return True, None
        if fidx is None:
            return True, None
        tf = self.tfs.get(fidx)
        if tf is None:
            return True, "%s %d enabled but not read" % (name, fidx)
        vid, pcp = fr["tags"][0]
        m = tf["tci_mask"]
        if (vid == "?" and m & 0x0fff) or (pcp == "?" and m & 0xe000):
            return False, "%s %d: the tested TCI part is unknown (copied from an absent tag / DSCP)" % (name, fidx)
        tci = ((0 if pcp == "?" else pcp) << 13) | (0 if vid == "?" else vid)
        hit = any((tci & m) == (x & m) for x in tf.get("tcis", []))
        mode = tf["tagged"]
        ok = mode == "pass" or (mode == "positive" and hit) or (mode == "negative" and not hit)
        if not ok:
            return False, "%s %d (%s, vids %s) on bp %d" % (name, fidx, mode, tf.get("vids"), bp["idx"])
        return True, None

    # -------------------------------------------------------------------- bridge
    def kind(self, bpi):
        b = self.bps.get(bpi)
        return KIND.get(b["tp_type"], "unknown") if b else "void"

    def members(self, br, sem, used):
        """-> (flood targets list, all member list or None)"""
        if sem["flood_domain"] == "table" and self.bridges is not None:
            used.add("H-FLOOD-DOMAIN")
            row = self.bridges.get(br)
            if row is None:
                return [], []
            fl = [bp for s, bp in sorted(row["slots"].items()) if row["flood_mask"] >> s & 1]
            return list(dict.fromkeys(fl)), list(row["slots"].values())
        used.add("H-FLOOD-DOMAIN")
        return [b["idx"] for b in self.bps.values() if b["bridge"] == br], None

    def bit(self, bpi, name):
        if self.bits is None or bpi not in self.bits:
            return None
        return self.bits[bpi].get(name)

    def flood(self, bp_in, fr, da, sem, used, notes):
        """-> (list of (target bp, frame), list of drops (bp, why)); fr already passed bp_in's ingress filter"""
        b = self.bps[bp_in]
        br = b["bridge"]
        fl, allm = self.members(br, sem, used)
        drops = []
        if allm is not None and bp_in not in allm and sem["member_ingress"]:
            used.add("H-MEMBER-INGRESS")
            return [], [(bp_in, "bp %d is not a member of bridge %d's slots" % (bp_in, br))]
        if allm is not None and bp_in not in allm:
            used.add("H-MEMBER-INGRESS")
        if da in ("uuc", "mc") and sem["flood_disable_at"] == "ingress":
            key = "uuc_flood_disable" if da == "uuc" else "umc_flood_disable"
            v = self.bit(bp_in, key)
            if v is not None:
                used.add("H-FLOOD-DISABLE")
                if v:
                    return [], [(bp_in, "%s on entry bp %d (unknown %s not flooded)" %
                                 (key, bp_in, "unicast" if da == "uuc" else "multicast"))]
        k_in = self.kind(bp_in)
        self.trace["entered"].append(bp_in)
        out = []
        for t in fl:
            if t == bp_in:
                continue
            if t not in self.bps:
                drops.append((t, "bridge %d slot names void bp %d" % (br, t)))
                continue
            k_t = self.kind(t)
            if k_in in ANI and k_t in ANI:
                used.add("H-SPLIT-ANI")
                if sem["split_ani"]:
                    drops.append((t, "split horizon ANI bp %d -> ANI bp %d" % (bp_in, t)))
                    continue
            if k_in == "lan" and k_t == "lan":
                used.add("H-LAN-LAN")
                if not sem["lan_lan"]:
                    drops.append((t, "no LAN-LAN forwarding bp %d -> bp %d" % (bp_in, t)))
                    continue
            if da in ("uuc", "mc") and sem["flood_disable_at"] == "egress":
                key = "uuc_flood_disable" if da == "uuc" else "umc_flood_disable"
                at = t
                v = self.bit(at, key)
                if v is not None:
                    used.add("H-FLOOD-DISABLE")
                    if v:
                        drops.append((t, "%s on bp %d" % (key, at)))
                        continue
            for nm in ("egress_filter_mask", "port_state", "forwarding_method"):
                v = self.bit(t, nm)
                if v:
                    notes.add("bp %d %s=%#x not modelled" % (t, nm, v))
            self.trace["offered"].append(t)
            ok, why = self.tf_pass(self.bps[t], "out", fr, sem, used)
            if not ok:
                drops.append((t, why))
                self.trace["egress_dropped"].append(t)
                continue
            out.append((t, fr))
        return out, drops

    # -------------------------------------------------------------------- tp resolution
    def pm_gems(self, bpi):
        return [g for g in self.gems if g.get("ds") and bpi in g["ds"].get("bridge_ports", [])]

    def to_ani_up(self, t, fr, sem, used, steps):
        """-> list of dest dicts or drops"""
        b = self.bps[t]
        k = self.kind(t)
        dests, drops = [], []
        if k == "pmapper":
            used.add("H-PMAPPER")
            cands = [g for g in self.pm_gems(t) if g.get("us") is not None]
            if not cands:
                return [], [(t, "p-mapper %d (bp %d): no GEM with an upstream row names this bridge port" % (b["tp"], t))]
            gl = cands
        elif k == "gem":
            g = self.gem_by_idx.get(b["tp"])
            if g is None:
                return [], [(t, "bp %d: GEM index %d is not a known GEM port" % (t, b["tp"]))]
            if g.get("us") is None:
                return [], [(t, "GEM %d (bp %d) has no upstream row (downstream-only)" % (g["id"], t))]
            gl = [g]
        else:
            return [], [(t, "bp %d tp_type %d: unknown termination" % (t, b["tp_type"]))]
        for g in gl:
            f2 = fr
            ev = g["us"].get("ext_vlan")
            st2 = []
            if ev is not None:
                used.add("H-STAGE")
                f2, s = self.ext_apply(ev["index"], fr, sem, used)
                st2.append(s)
                if f2 is None:
                    drops.append((t, "US GEM %d ext-VLAN discard" % g["id"]))
                    continue
            dests.append({"to": "gem", "gem": g["id"], "bp": t, "via": ("pmapper %d" % b["tp"]) if k == "pmapper" else "gem",
                          "tags": f2["tags"], "steps": st2})
        return dests, drops

    def to_lan_down(self, t, fr, mc, sem, used):
        b = self.bps[t]
        lan = self.lans.get(b["tp"])
        if lan is None:
            return [], [(t, "bp %d: LAN port %d has no valid LAN row" % (t, b["tp"]))]
        f2 = fr
        steps = []
        sets = []
        if mc and lan.get("mc_egress"):
            used.add("H-MC-EGRESS")
            if sem["mc_egress"] == "mc":
                sets.append(("mc_egress", lan["mc_egress"]["index"]))
            elif lan.get("egress"):
                sets.append(("egress", lan["egress"]["index"]))
        elif lan.get("egress"):
            sets.append(("egress", lan["egress"]["index"]))
        if lan.get("egress2"):
            used.add("H-STAGE")
            sets.append(("egress2", lan["egress2"]["index"]))
        for nm, si in sets:
            f2, s = self.ext_apply(si, f2, sem, used)
            s["stage"] = "lan %d %s" % (lan["idx"], nm)
            steps.append(s)
            if f2 is None:
                return [], [(t, "LAN %d %s ext-VLAN %d discards" % (lan["idx"], nm, si))]
        return [{"to": "lan", "lan": lan["idx"], "bp": t, "tags": f2["tags"], "steps": steps}], []

    # -------------------------------------------------------------------- the two walks
    def walk_up(self, L, fr0, da, sem):
        self.trace = {"entered": [], "offered": [], "egress_dropped": []}
        used, notes, steps, drops = {"H-ENTRY"}, set(), [], []
        lan = self.lans[L]
        fr = fr0
        iset, iname = lan.get("ingress"), "ingress"
        if da == "igmp" and lan.get("mc_ingress"):
            # TASKS #740: a join meets the multicast-ingress set (H-MC-INGRESS) — the profile's IGMP tag control
            used.add("H-MC-INGRESS")
            if sem["mc_ingress"] == "mc":
                iset, iname = lan["mc_ingress"], "mc_ingress"
        if da == "igmp":
            da = "bc"      # (a join is flooded like any multicast control frame: no learning, no unknown-MC bit)
        if iset:
            fr, s = self.ext_apply(iset["index"], fr, sem, used)
            s["stage"] = "lan %d %s" % (L, iname)
            steps.append(s)
            if fr is None:
                return self._res([], [("lan%d" % L, "LAN %d %s ext-VLAN discards" % (L, iname))], steps, used, notes)
        iw = lan["interworking"]
        if iw.get("option"):
            notes.add("interworking_option=1: what interworking_index names is UNDETERMINABLE (W962 §2 item 2)")
            return self._res([], [("lan%d" % L, "interworking_option 1 (not modelled)")], steps, used, notes, broken=True)
        bpi = iw["bridge_port"]
        if bpi not in self.bps:
            return self._res([], [("lan%d" % L, "LAN %d enters bp %d, which is not a valid bridge port" % (L, bpi))],
                             steps, used, notes)
        steps.append({"step": "lan %d -> bp %d (bridge %d)" % (L, bpi, self.bps[bpi]["bridge"]), "basis": "DATA+INFERENCE"})
        ok, why = self.tf_pass(self.bps[bpi], "in", fr, sem, used)
        if not ok:
            return self._res([], [(bpi, why)], steps, used, notes)
        tg, dr = self.flood(bpi, fr, da, sem, used, notes)
        drops += dr
        dests = []
        passed = [t for t, _ in tg]
        for t, f in tg:
            k = self.kind(t)
            if k == "lan":
                d, dr = self.to_lan_down(t, f, False, sem, used)
            else:
                d, dr = self.to_ani_up(t, f, sem, used, steps)
            dests += d
            drops += dr
        r = self._res(dests, drops, steps, used, notes)
        r["passed"] = passed
        r["entry"] = [bpi]
        return r

    def walk_down(self, g, fr0, da, sem):
        self.trace = {"entered": [], "offered": [], "egress_dropped": []}
        used, notes, steps, drops = set(), set(), [], []
        fr = fr0
        ds = g["ds"]
        if ds.get("ext_vlan") is not None:
            used.add("H-STAGE")
            fr, s = self.ext_apply(ds["ext_vlan"]["index"], fr, sem, used)
            s["stage"] = "DS GEM %d" % g["id"]
            steps.append(s)
            if fr is None:
                return self._res([], [("gem%d" % g["id"], "DS GEM ext-VLAN discards")], steps, used, notes)
        dests, passed = [], []
        for bpi in ds.get("bridge_ports", []):
            if bpi not in self.bps:
                drops.append((bpi, "DS GEM %d names bp %d, not a valid bridge port" % (g["id"], bpi)))
                continue
            ok, why = self.tf_pass(self.bps[bpi], "in", fr, sem, used)
            if not ok:
                drops.append((bpi, why))
                continue
            tg, dr = self.flood(bpi, fr, da, sem, used, notes)
            drops += dr
            passed += [t for t, _ in tg]
            for t, f in tg:
                if self.kind(t) == "lan":
                    d, dr = self.to_lan_down(t, f, bool(g.get("is_mc")), sem, used)
                else:
                    d, dr = self.to_ani_up(t, f, sem, used, steps)
                    for x in d:
                        x["loop"] = True
                dests += d
                drops += dr
        r = self._res(dests, drops, steps, used, notes)
        r["passed"] = passed
        r["entry"] = list(ds.get("bridge_ports", []))
        return r

    def _res(self, dests, drops, steps, used, notes, broken=False):
        return {"trace": {k: sorted(set(v)) for k, v in self.trace.items()}, "dests": dests, "drops": [{"at": a, "why": w} for a, w in drops], "steps": steps,
                "rests_on": sorted(used), "notes": sorted(notes), "broken": broken}

    # -------------------------------------------------------------------- learned unicast
    def learned(self, res):
        """known unicast: the frame goes to ONE of the flood destinations — the bridge port its DA was learned on, if that port
        learns. -> (list of bp, str)"""
        if self.bits is None:
            return None, "learning bits not in the input"
        bps = sorted({d["bp"] for d in res["dests"]})
        lrn = [b for b in bps if self.bit(b, "learning_enable")]
        if not bps:
            return [], "nothing to learn toward"
        if not lrn:
            return None, "learning off on every destination port: known unicast floods like unknown"
        return lrn, "one of these bridge ports (where the DA was learned)"


def dkey(d):
    return (d["to"], d.get("gem", d.get("lan")), json.dumps(d["tags"]))


def sig(res):
    return tuple(sorted((d["to"], d.get("gem", d.get("lan")), json.dumps(d["tags"])) for d in res["dests"]))


def dest_text(d):
    if d["to"] == "gem":
        return "GEM %d %s (bp %d %s)%s" % (d["gem"], tags_desc(d["tags"]), d["bp"], d["via"], " LOOP" if d.get("loop") else "")
    return "LAN %d %s (bp %d)" % (d["lan"], tags_desc(d["tags"]), d["bp"])


# ---------------------------------------------------------------------------------------------------------- the run
def run(st, base=None, sensitivity=True, probe_vids=()):
    """base: a semantics dict (default BASE_SEM); sensitivity=False skips the alternative walks; probe_vids: VIDs the caller
    names, enumerated as their own classes besides every VID the tables mention (W1127: the identity-only replay probes the
    VLANs a tester's line needed, which no rule of the identity-only state names - without it they fall into the one "other"
    class)"""
    m = Model(st, probe_vids)
    B = base or BASE_SEM
    m.base_sem = B
    broken = m.broken()
    classes, vids, other = m.classes()
    alts = [h for h, v in HYP.items() if v[3] and not (v[3] in ("flood_domain", "member_ingress") and m.bridges is None)
            and not (v[3] == "flood_disable_at" and m.bits is None)]
    out_classes = []

    def das_for(mc):
        """bc = broadcast / flooded control (the 'flood' case), uuc = unknown unicast (only when a uuc bit makes it differ),
        mc = unknown multicast (an MC GEM's data; upstream only when a umc bit is set somewhere)"""
        anyu = m.bits is not None and any(m.bits[b].get("uuc_flood_disable") for b in m.bits)
        anym = m.bits is not None and any(m.bits[b].get("umc_flood_disable") for b in m.bits)
        if mc is None:          # upstream
            return ["bc"] + (["uuc"] if anyu else []) + (["mc"] if anym else [])
        if mc:
            return ["mc", "bc"]
        return ["bc"] + (["uuc"] if anyu else [])

    jobs = []
    for L in sorted(m.lans):
        for fr in classes:
            for da in das_for(None):
                jobs.append(("up", L, None, fr, da))
    # TASKS #740: the router's IGMP joins (IPv4 frames, DA kind "igmp") on every LAN port, where the line has multicast (an MC
    # GEM, or a LAN row with a multicast ext-VLAN set) — what reaches the OLT for them, through H-MC-INGRESS
    if any(g.get("is_mc") for g in m.gems) or any(l.get("mc_ingress") or l.get("mc_egress") for l in m.lans.values()):
        for L in sorted(m.lans):
            for fr in classes:
                if fr["eth"] in ("any", "ipoe"):
                    jobs.append(("up", L, None, fr, "igmp"))
    for g in sorted(m.gems, key=lambda x: x["id"]):
        if g.get("ds") is None:
            continue
        # a GEM is walked as a multicast source when the driver flags it so, or when a bridge port it feeds carries
        # umc_flood_disable (the table's own mark of a multicast source port, as the vendor sets it on the MC GEM's port)
        mcsrc = bool(g.get("is_mc")) or any(m.bit(b, "umc_flood_disable") for b in g["ds"].get("bridge_ports", []))
        for fr in classes:
            for da in das_for(mcsrc):
                jobs.append(("down", None, g, fr, da))
    if m.lans and m.gems and not jobs:
        broken.append("no frame class enumerated")
    any_broken_class = False
    for dirn, L, g, fr, da in jobs:
        f0 = {"tags": [list(x) for x in fr["tags"]], "eth": fr["eth"], "other": fr["other"]}
        base = m.walk_up(L, f0, da, B) if dirn == "up" else m.walk_down(g, f0, da, B)
        any_broken_class |= base["broken"]
        sens = []
        dsens = [[] for _ in base["dests"]]
        for h in (alts if sensitivity else []):
            s = sem_alt(h, B)
            r = m.walk_up(L, f0, da, s) if dirn == "up" else m.walk_down(g, f0, da, s)
            if sig(r) != sig(base):
                ak = {dkey(d) for d in r["dests"]}
                bk = {dkey(d) for d in base["dests"]}
                sens.append({"hyp": h, "alt_dests": [dest_text(d) for d in r["dests"]],
                             "lost": [dest_text(d) for d in base["dests"] if dkey(d) not in ak],
                             "gained": [dest_text(d) for d in r["dests"] if dkey(d) not in bk]})
                for i, d in enumerate(base["dests"]):
                    if dkey(d) not in ak:
                        dsens[i].append(h)
        # the step that MATCHED in the LAN ingress set (service frames = a translating, non-default rule — see findings)
        lan_rule = None
        if dirn == "up":
            for st0 in base["steps"]:
                if "row" in st0 and st0.get("stage", "").endswith("ingress"):
                    lan_rule = (st0["set"], st0["row"])
        lr, lwhy = m.learned(base) if (dirn == "up" and da != "igmp") or (dirn == "down" and not g.get("is_mc")) else \
            (None, "multicast: no learning")
        groups = sorted({(d["bp"]) for d in base["dests"] if d["to"] == "gem"})
        out_classes.append({
            "dir": dirn, "src": ("lan %d" % L) if dirn == "up" else ("gem %d" % g["id"]),
            "lan": L, "gem": g["id"] if g else None, "frame": fdesc(f0), "tags_in": f0["tags"], "eth": f0["eth"],
            "da": da, "other_vid": f0["other"],
            "dests": [{k: v for k, v in d.items() if k != "steps"} | {"text": dest_text(d), "sensitive_to": dsens[i]}
                      for i, d in enumerate(base["dests"])],
            "lan_rule": lan_rule,
            "dest_steps": [d.get("steps", []) for d in base["dests"]],
            "gem_paths": len(groups), "dropped": base["drops"] if not base["dests"] else [],
            "partial_drops": base["drops"] if base["dests"] else [],
            "steps": base["steps"], "rests_on": base["rests_on"], "sensitive_to": sens, "notes": base["notes"],
            "entry_bps": base.get("entry", []), "egress_passed_bps": sorted(set(base.get("passed", []))),
            "entered_bps": base["trace"]["entered"], "offered_bps": base["trace"]["offered"],
            "egress_dropped_bps": base["trace"]["egress_dropped"],
            "learned": {"bps": lr, "why": lwhy}})
    if any_broken_class:
        broken.append("a class crossed interworking_option 1 (not modelled)")
    out_classes = merge_eth(out_classes)
    services = build_services(m, out_classes)
    findings = build_findings(m, out_classes, services, other)
    return {"format": FORMAT, "source": st.get("source"),
            "supplement": {"bridges": m.bridges is not None, "bp_bits": m.bits is not None},
            "vids": vids, "other_vid": other, "broken": broken,
            "hypotheses": {h: {"statement": v[0], "basis": v[1], "alternative": v[2]} for h, v in HYP.items()},
            "walked_alternatives": alts, "classes": out_classes, "services": services, "findings": findings}


def _okey(c):
    return json.dumps([sorted(d["text"] for d in c["dests"]), sorted(x["why"] for x in c["dropped"]),
                       sorted(x["why"] for x in c["partial_drops"]), sorted(x["hyp"] for x in c["sensitive_to"]),
                       c["learned"]], sort_keys=True)


def merge_eth(classes):
    """one class per (direction, source, tag shape, DA kind) when every Ethertype variant has the same outcome; otherwise the
    variants stay apart (their frame text names the Ethertype)"""
    groups = {}
    for c in classes:
        groups.setdefault((c["dir"], c["src"], json.dumps(c["tags_in"]), c["da"]), []).append(c)
    out = []
    for k, grp in groups.items():
        if len(grp) > 1 and len({_okey(c) for c in grp}) == 1:
            c = dict(grp[0])
            c["eth"] = "any"
            c["frame"] = fdesc({"tags": c["tags_in"], "eth": "any"})
            c["rests_on"] = sorted(set().union(*[set(x["rests_on"]) for x in grp]))
            out.append(c)
        else:
            out += grp
    return out


def _collapse(entries):
    """merge entries differing only by eth into one with eth 'any' when the eth variants agree"""
    by = {}
    for e in entries:
        k = tuple((x, json.dumps(e[x])) for x in sorted(e) if x not in ("eth", "sensitive_to", "rests_on"))
        by.setdefault(k, []).append(e)
    out = []
    for k, grp in by.items():
        e = dict(grp[0])
        eths = sorted({x["eth"] for x in grp})
        if len(eths) == len(ETHS_ALL) or eths == ["any"]:
            e["eth"] = "any"
            e["frame"] = e["frame"].split(" ipoe")[0].split(" pppoe")[0].split(" arp")[0].split(" ipv6")[0].split(" other")[0]
        else:
            e["eth"] = ",".join(eths)
        e["rests_on"] = sorted(set().union(*[set(x["rests_on"]) for x in grp]))
        e["sensitive_to"] = sorted(set().union(*[set(x["sensitive_to"]) for x in grp]))
        out.append(e)
    return out


def build_services(m, classes):
    svc = {}
    for g in sorted(m.gems, key=lambda x: x["id"]):
        svc[g["id"]] = {"gem": g["id"], "idx": g["idx"], "is_mc": g.get("is_mc"), "up": [], "down": []}
    for c in classes:
        if c["da"] == "uuc" or (c["dir"] == "up" and c["da"] != "bc"):
            continue
        if c["dir"] == "up":
            gems = [d for d in c["dests"] if d["to"] == "gem"]
            paths = sorted({d["bp"] for d in gems})
            for d in gems:
                svc[d["gem"]]["up"].append({"lan": c["lan"], "frame": c["frame"], "eth": c["eth"], "other_vid": c["other_vid"],
                                            "gem_frame": tags_desc(d["tags"]), "via": "bp %d %s" % (d["bp"], d["via"]),
                                            "also_paths": [p for p in paths if p != d["bp"]],
                                            "rests_on": c["rests_on"], "sensitive_to": d["sensitive_to"]})
        else:
            for d in c["dests"]:
                if d["to"] != "lan":
                    continue
                svc[c["gem"]]["down"].append({"frame": c["frame"] + (" (unknown MC)" if c["da"] == "mc" else ""),
                                              "eth": c["eth"], "other_vid": c["other_vid"],
                                              "lan": d["lan"], "lan_frame": tags_desc(d["tags"]),
                                              "rests_on": c["rests_on"], "sensitive_to": d["sensitive_to"]})
    for s in svc.values():
        s["up"] = _collapse(s["up"])
        s["down"] = _collapse(s["down"])
    return [s for s in svc.values()]


def translating(m, lr):
    """a SERVICE frame: the LAN ingress set matched it with a rule that is not a default row, or that adds a tag (a pass-through
    'keep' default says nothing about which services the line has)"""
    if lr is None:
        return False
    e = m.sets.get(lr[0])
    r = next((x for x in e.get("rules", []) if x["row"] == lr[1]), None) if e else None
    if r is None or r["treatment"]["discard"]:
        return False
    adds = any(r["treatment"][t]["treatment"] <= 10 for t in ("taga", "tagb"))
    return adds or not r["filter"].get("default")


def build_findings(m, classes, services, other):
    F = []
    bases = [c for c in classes if c["da"] == "bc" or (c["dir"] == "down" and c["da"] == "mc")]
    # duplicate upstream
    for c in bases:
        if c["dir"] == "up" and c["gem_paths"] > 1 and not c["other_vid"]:
            gs = sorted({d["gem"] for d in c["dests"] if d["to"] == "gem"})
            lw = c["learned"]
            F.append({"id": "DUP_UPSTREAM", "lan": c["lan"], "frame": c["frame"], "gem_paths": c["gem_paths"], "gems": gs,
                      "known_unicast": "also flooded (learning off)" if lw["bps"] is None and m.bits is not None else lw["why"],
                      "sensitive_to": [s["hyp"] for s in c["sensitive_to"]], "rests_on": c["rests_on"]})
    # unreachable (shadowed) ext-VLAN rule, in a set some walk used
    used_sets = {s["set"] for c in bases for s in c["steps"] + sum(c["dest_steps"], []) if "set" in s}
    for si in sorted(used_sets):
        e = m.sets[si]
        for r in e.get("rules", []):
            if r["filter"].get("default"):
                continue
            if (si, r["row"]) not in m.rule_hits:
                shadow = None
                for r2 in e["rules"]:
                    if r2["row"] < r["row"] and not r2["filter"].get("default") and r2["filter"]["tags"] == r["filter"]["tags"] \
                            and r2["filter"]["outer"].get("vid") == r["filter"]["outer"].get("vid") \
                            and r2["filter"]["inner"].get("vid") == r["filter"]["inner"].get("vid") \
                            and r2["filter"].get("ethertype") == r["filter"].get("ethertype"):
                        shadow = r2["row"]
                        break
                F.append({"id": "UNREACHABLE_RULE", "set": si, "row": r["row"],
                          "used_by": [u["by"] for u in e.get("used_by", [])], "shadowed_by": shadow,
                          "rests_on": ["H-EXT-ORDER"]})
    # LAN-side frames that go upstream but get nothing back (per LAN port, by the LAN-side tag shape)
    up_by_lan, desc = {}, {}
    for c in bases:
        if c["dir"] == "up" and not c["other_vid"] and any(d["to"] == "gem" for d in c["dests"]) and \
                translating(m, c.get("lan_rule")):
            k = (c["lan"], tags_desc(c["tags_in"]))
            up_by_lan.setdefault(k, set()).update(d["gem"] for d in c["dests"] if d["to"] == "gem")
            desc[k] = fdesc({"tags": c["tags_in"], "eth": "any"})
    down_lan = {}
    for c in bases:
        if c["dir"] == "down" and not c["other_vid"]:
            for d in c["dests"]:
                if d["to"] == "lan":
                    down_lan.setdefault((d["lan"], tags_desc(d["tags"])), set()).add(c["gem"])
    for k, gs in sorted(up_by_lan.items(), key=str):
        back = down_lan.get(k, set())
        if not back & gs:
            F.append({"id": "NO_RETURN_PATH", "lan": k[0], "frame": desc[k], "up_gems": sorted(gs),
                      "down_gems_on_this_frame": sorted(back),
                      "text": "LAN %d %s reaches GEM %s upstream; none of them delivers %s to LAN %d downstream" %
                              (k[0], desc[k], sorted(gs), desc[k], k[0])})
    # stranded GEMs
    for s in services:
        g = m.gem_by_idx.get(s["idx"])
        if g and g.get("ds") is not None and not any(not x["other_vid"] for x in s["down"]):
            F.append({"id": "STRANDED_DS_GEM", "gem": s["gem"], "is_mc": s["is_mc"],
                      "why": sorted({d["why"] for c in bases if c["dir"] == "down" and c["gem"] == s["gem"]
                                     for d in c["dropped"]})[:4]})
    # LAN entries into a void bridge port
    for L, l in sorted(m.lans.items()):
        if not l["interworking"].get("option") and l["interworking"]["bridge_port"] not in m.bps:
            F.append({"id": "VOID_LAN_ENTRY", "lan": L, "bridge_port": l["interworking"]["bridge_port"]})
    # bridges with GEMs no LAN port enters
    entered = {m.bps[l["interworking"]["bridge_port"]]["bridge"] for l in m.lans.values()
               if l["interworking"]["bridge_port"] in m.bps}
    for br in sorted({b["bridge"] for b in m.bps.values() if KIND.get(b["tp_type"]) in ANI}):
        if br not in entered:
            F.append({"id": "BRIDGE_NOT_ENTERED", "bridge": br,
                      "ani_bps": sorted(b["idx"] for b in m.bps.values() if b["bridge"] == br and KIND.get(b["tp_type"]) in ANI)})
    return F


# ------------------------------------------------------------------------------------------------------------- expect
def check_expect(res, exp):
    fails = []
    svc = {s["gem"]: s for s in res["services"]}
    cls = res["classes"]
    for e in exp.get("up", []):
        hits = [c for c in cls if c["dir"] == "up" and c["lan"] == e["lan"] and c["da"] == e.get("da", "bc") and
                (c["frame"] == e["frame"] or c["frame"].startswith(e["frame"] + " "))]
        if not hits:
            fails.append("up %s: no such class" % json.dumps(e))
            continue
        for c in hits:
            got = {d["gem"]: tags_desc(d["tags"]) for d in c["dests"] if d["to"] == "gem"}
            for gid in e.get("reaches", []):
                if gid not in got:
                    fails.append("up lan %d %s: GEM %d not reached (got %s)" % (e["lan"], c["frame"], gid, sorted(got)))
                elif e.get("gem_frame") and got[gid] != e["gem_frame"]:
                    fails.append("up lan %d %s: GEM %d gets %s, expected %s" % (e["lan"], c["frame"], gid, got[gid],
                                                                                e["gem_frame"]))
            for gid in e.get("not_reaches", []):
                if gid in got:
                    fails.append("up lan %d %s: GEM %d reached, expected not" % (e["lan"], c["frame"], gid))
            if "paths" in e and c["gem_paths"] != e["paths"]:
                fails.append("up lan %d %s: %d GEM paths, expected %d" % (e["lan"], c["frame"], c["gem_paths"], e["paths"]))
            if e.get("dropped") and c["dests"]:
                fails.append("up lan %d %s: delivered, expected dropped" % (e["lan"], c["frame"]))
            if "lan_dests" in e:
                ld = sorted("%d:%s" % (d["lan"], tags_desc(d["tags"])) for d in c["dests"] if d["to"] == "lan")
                if ld != sorted(e["lan_dests"]):
                    fails.append("up lan %d %s: LAN destinations %s, expected %s" % (e["lan"], c["frame"], ld, e["lan_dests"]))
    for e in exp.get("down", []):
        hits = [c for c in cls if c["dir"] == "down" and c["gem"] == e["gem"] and c["da"] == e.get("da", "bc") and
                (c["frame"] == e["frame"] or c["frame"].startswith(e["frame"] + " "))]
        if not hits:
            fails.append("down %s: no such class" % json.dumps(e))
            continue
        for c in hits:
            got = sorted("%d:%s" % (d["lan"], tags_desc(d["tags"])) for d in c["dests"] if d["to"] == "lan")
            if e.get("dropped"):
                if got:
                    fails.append("down gem %d %s: delivered %s, expected dropped" % (e["gem"], c["frame"], got))
                continue
            want = "%d:%s" % (e["lan"], e["lan_frame"])
            if want not in got:
                fails.append("down gem %d %s: LAN gets %s, expected %s" % (e["gem"], c["frame"], got, want))
            if e.get("only") and got != [want]:
                fails.append("down gem %d %s: LAN gets %s, expected only %s" % (e["gem"], c["frame"], got, want))
    have = {f["id"] for f in res["findings"]}
    for fid in exp.get("findings", []):
        if fid not in have:
            fails.append("finding %s absent" % fid)
    for fid in exp.get("no_findings", []):
        if fid in have:
            fails.append("finding %s present: %s" % (fid, [f for f in res["findings"] if f["id"] == fid][:2]))
    return fails


# ------------------------------------------------------------------------------------------------------------- text
def text(res, all_classes=False):
    o = []
    sup = res["supplement"]
    o.append("frame_walk: %s · supplement bridge table %s, bridge-port bits %s · VIDs %s, other %d" %
             (res["source"], "yes" if sup["bridges"] else "NO (flood domain = bridge_index)",
              "yes" if sup["bp_bits"] else "NO", res["vids"], res["other_vid"]))
    if res["broken"]:
        o.append("BROKEN PROBE: " + "; ".join(res["broken"]))
    o.append("SERVICES (per GEM; [sens: …] = hypotheses whose flip changes the row)")
    groups = {}
    for s in res["services"]:
        k = json.dumps([s["is_mc"], [{x: y for x, y in u.items()} for u in s["up"]], s["down"]], sort_keys=True)
        groups.setdefault(k, []).append(s)
    for grp in groups.values():
        s = grp[0]
        o.append("  GEM %s (idx %s%s)" % (",".join(str(x["gem"]) for x in grp), ",".join(str(x["idx"]) for x in grp),
                                          ", multicast" if s["is_mc"] else ""))
        for u in s["up"]:
            if u["other_vid"]:
                continue
            o.append("    up   LAN %d %-22s -> %-10s via %s%s%s" % (u["lan"], u["frame"], u["gem_frame"], u["via"],
                     ("  ALSO bp %s" % u["also_paths"]) if u["also_paths"] else "",
                     ("  [sens: %s]" % ",".join(u["sensitive_to"])) if u["sensitive_to"] else ""))
        if any(u["other_vid"] for u in s["up"]):
            o.append("    up   (an unlisted VID passes through: %s)" %
                     ", ".join(sorted({"%s->%s" % (u["frame"], u["gem_frame"]) for u in s["up"] if u["other_vid"]})))
        for d in s["down"]:
            if d["other_vid"]:
                continue
            o.append("    down %-22s -> LAN %d %s%s" % (d["frame"], d["lan"], d["lan_frame"],
                     ("  [sens: %s]" % ",".join(d["sensitive_to"])) if d["sensitive_to"] else ""))
        if not s["up"] and not s["down"]:
            o.append("    (delivers nothing)")
    o.append("FINDINGS")
    for f in res["findings"]:
        o.append("  " + json.dumps(f, sort_keys=True))
    if not res["findings"]:
        o.append("  (none)")
    if all_classes:
        o.append("CLASSES")
        for c in res["classes"]:
            d = "; ".join(x["text"] for x in c["dests"]) or ("DROPPED: " + "; ".join(x["why"] for x in c["dropped"]))
            o.append("  %-4s %-7s %-24s %-3s -> %s%s" % (c["dir"], c["src"], c["frame"], c["da"], d,
                     ("  [sens: %s]" % ",".join(s["hyp"] for s in c["sensitive_to"])) if c["sensitive_to"] else ""))
    return "\n".join(o)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__)
    ap.add_argument("input", nargs="?")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--expect")
    ap.add_argument("--no-supplement", action="store_true")
    ap.add_argument("--classes", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        import fw_selftest
        return fw_selftest.main()
    if not a.input:
        ap.print_usage(sys.stderr)
        sys.stderr.write("frame_walk: an INPUT is required\n")
        return 2
    try:
        st = fw_input.normalise(fw_input.load(a.input, supplements=not a.no_supplement))
        res = run(st)
    except fw_input.InputError as e:
        sys.stderr.write("frame_walk: BROKEN PROBE: %s\n" % e)
        return 2
    except (KeyError, TypeError, ValueError) as e:
        sys.stderr.write("frame_walk: BROKEN PROBE: the document lacks a field the model reads (%s: %s)\n" %
                         (type(e).__name__, e))
        return 2
    fails = []
    if a.expect:
        try:
            exp = json.load(open(a.expect))
        except (OSError, ValueError) as e:
            sys.stderr.write("frame_walk: cannot read --expect %s: %s\n" % (a.expect, e))
            return 2
        fails = check_expect(res, exp)
        res["expect"] = {"file": a.expect, "failed": fails}
    if a.json:
        print(json.dumps(res, sort_keys=True))
    else:
        print(text(res, a.classes))
        for f in fails:
            print("EXPECT FAILED: " + f)
    if res["broken"]:
        sys.stderr.write("frame_walk: BROKEN PROBE: %s\n" % "; ".join(res["broken"]))
        return 2
    if fails:
        sys.stderr.write("frame_walk: %d expectation(s) failed\n" % len(fails))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
