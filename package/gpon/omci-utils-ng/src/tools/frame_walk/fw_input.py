# SPDX-License-Identifier: GPL-2.0-only
"""fw_input — load the frame walk's INPUT: an `omng vlan_hw` document (STATUS_SCHEMA §15), optionally with the two PE tables
vlan_hw does not read (the bridge table 0x4c: member slots + flood mask; the bridge port's flood / learning bits), taken from a
pon_watch tick file's `/proc/driver/onu/gpe_bridge` and `gpe_bridgeport` sections. The per-GEM / per-bridge-port COUNTERS of a tick
file are parsed by `counters()` ONLY for validation — the model never reads them.

Accepted inputs: a pon_watch tick file (`*.scrubbed.txt`), a vlan_hw document (`{"tool":"vlan_hw","vlan_hw":{…}}`), a bare vlan_hw
section, or a state document written by `state_json()` (`{"format":"frame_walk-state/1","vlan_hw":…,"bridges":…,"bp_bits":…}` —
the form a simulated end state (the corpus runner) hands over).
"""
import json
import re

STATE_FORMAT = "frame_walk-state/1"


class InputError(Exception):
    """the input is not a document the model can read (the CLI's rc 2, BROKEN PROBE)"""


def _proc_section(lines, name):
    """the lines of `===== /proc/driver/onu/<name> =====` up to the next `=====`/`==` header (header line excluded)"""
    hdr = "===== /proc/driver/onu/%s =====" % name
    out, on = [], False
    for ln in lines:
        if ln.strip() == hdr:
            on = True
            continue
        if on:
            if ln.startswith("=====") or ln.startswith("== "):
                break
            out.append(ln)
    return out if on else None


def _csv_rows(sec):
    """a `no;col;col…` proc table: list of dicts (blank cell = 0, as the driver's formatter prints a zero)"""
    head, rows = None, []
    for ln in sec:
        if not ln.strip() or ":" in ln.split(";")[0]:
            continue
        cells = ln.rstrip("\n").split(";")
        if cells[0] == "no":
            head = cells
            continue
        if head is None or not cells[0].strip().isdigit():
            continue
        row = {}
        for k, c in zip(head, cells):
            c = c.strip()
            if c == "":
                row[k] = 0
            elif re.fullmatch(r"-?\d+", c):
                row[k] = int(c)
            elif re.fullmatch(r"0x[0-9a-fA-F]+", c):
                row[k] = int(c, 16)
            else:
                row[k] = c
        rows.append(row)
    return head, rows


def parse_bridges(sec):
    """gpe_bridge (PE 0x4c): {bridge: {"slots": {slot: bp}, "flood_mask": int}} — a slot of 127 is empty (DATA: the
    formatter prints the 7-bit field; every unused slot reads 127 in the corpus); only bridges with a member are kept"""
    head, rows = _csv_rows(sec)
    if head is None:
        return None
    out = {}
    for r in rows:
        slots = {}
        for n in range(16):
            v = r.get("bp%d" % n, 0)
            if isinstance(v, int) and v != 127:
                slots[n] = v
        mask = r.get("flooding_bridge_port_enable", 0)
        # an all-blank row (a bridge never written) prints every slot as blank = 0: treat a row whose slots are ALL 0 and
        # mask 0 as void (16 copies of bridge port 0 is not a configuration anyone writes)
        if mask == 0 and slots and all(v == 0 for v in slots.values()) and len(slots) == 16:
            continue
        if not slots and not mask:
            continue
        out[int(r["no"])] = {"slots": slots, "flood_mask": mask}
    return out


BP_BITS = ("umc_flood_disable", "umc_flood_disable_ipv6", "uuc_flood_disable", "local_switching_enable", "port_lock_enable",
           "learning_enable", "port_state", "forwarding_method", "egress_filter_mask", "bridge_index", "tp_type", "tp_pointer")


def parse_bp_bits(sec):
    """gpe_bridgeport (PE 0x41, every field): {bp: {field: int}} for the fields the bridge model reads"""
    head, rows = _csv_rows(sec)
    if head is None:
        return None
    return {int(r["no"]): {k: r.get(k, 0) for k in BP_BITS} for r in rows}


def parse_fids(sec):
    head, rows = _csv_rows(sec or [])
    if head is None:
        return None
    return [{"row": r["no"], "vid": r.get("vid_outer", 0), "cross_connect": r.get("cross_connect", 0)} for r in rows]


def _vlan_hw_from_obj(o):
    if isinstance(o, dict) and o.get("format") == STATE_FORMAT:
        return o
    if isinstance(o, dict) and "vlan_hw" in o and isinstance(o["vlan_hw"], dict):
        return {"format": STATE_FORMAT, "vlan_hw": o["vlan_hw"], "bridges": None, "bp_bits": None, "fids": None,
                "source": "vlan_hw document"}
    if isinstance(o, dict) and "gem_ports" in o and "bridge_ports" in o:
        return {"format": STATE_FORMAT, "vlan_hw": o, "bridges": None, "bp_bits": None, "fids": None,
                "source": "vlan_hw section"}
    raise InputError("not a vlan_hw document, section or frame_walk state")


def load(path, supplements=True):
    """-> state dict. A tick file: the LAST vlan_hw document in it + (supplements=True) the proc tables of the same file."""
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError as e:
        raise InputError("cannot read %s: %s" % (path, e))
    s = text.lstrip()
    if s.startswith("{"):
        try:
            return _vlan_hw_from_obj(json.loads(s))
        except ValueError:
            pass
    lines = text.split("\n")
    vh = None
    for ln in lines:
        if ln.startswith("{") and '"tool":"vlan_hw"' in ln:
            try:
                vh = json.loads(ln)["vlan_hw"]
            except (ValueError, KeyError):
                raise InputError("%s: a vlan_hw line that does not parse" % path)
    if vh is None:
        raise InputError("%s: no vlan_hw document in the file" % path)
    st = {"format": STATE_FORMAT, "vlan_hw": vh, "bridges": None, "bp_bits": None, "fids": None, "source": "tick file"}
    if supplements:
        sec = _proc_section(lines, "gpe_bridge")
        if sec is not None:
            st["bridges"] = parse_bridges(sec)
        sec = _proc_section(lines, "gpe_bridgeport")
        if sec is not None:
            st["bp_bits"] = parse_bp_bits(sec)
        sec = _proc_section(lines, "gpe_fidass")
        if sec is not None:
            st["fids"] = parse_fids(sec)
    return st


def state_json(st):
    """the state as one JSON document (bridge / bp keys as strings)"""
    o = dict(st)
    if o.get("bridges") is not None:
        o["bridges"] = {str(b): {"slots": {str(k): v for k, v in x["slots"].items()}, "flood_mask": x["flood_mask"]}
                        for b, x in o["bridges"].items()}
    if o.get("bp_bits") is not None:
        o["bp_bits"] = {str(k): v for k, v in o["bp_bits"].items()}
    return json.dumps(o, sort_keys=True)


def normalise(st):
    """string keys (a state read back from JSON) -> ints"""
    if st.get("bridges") is not None:
        st["bridges"] = {int(b): {"slots": {int(k): int(v) for k, v in x["slots"].items()}, "flood_mask": int(x["flood_mask"])}
                         for b, x in st["bridges"].items()}
    if st.get("bp_bits") is not None:
        st["bp_bits"] = {int(k): v for k, v in st["bp_bits"].items()}
    return st


_GEMC = re.compile(r"^gem idx=(\d+) port_id=(\d+) rx_bytes=(\d+) tx_bytes=(\d+) rx_frames=(\d+) tx_frames=(\d+)")
_BPC = re.compile(r"^bp idx=(\d+) .*?ibp_good=(\d+) ibp_discard=(\d+) ebp_good=(\d+) ebp_discard=(\d+)")


def counters(path):
    """VALIDATION ONLY: {"gem": {port_id: {rx_frames, tx_frames}}, "bp": {idx: {ibp_good, ibp_discard, ebp_good, ebp_discard}}}
    from the tick file's `per-GEM traffic` / `per-bridge-port traffic` sections (first occurrence of each line)"""
    gem, bp = {}, {}
    resets = None
    for ln in open(path, encoding="utf-8", errors="replace"):
        mr = re.search(r"omci-mib: key sync=\S+ resets=(\d+)", ln)
        if mr and resets is None:
            resets = int(mr.group(1))
        m = _GEMC.match(ln)
        if m and int(m.group(2)) not in gem:
            gem[int(m.group(2))] = {"idx": int(m.group(1)), "rx_frames": int(m.group(5)), "tx_frames": int(m.group(6))}
        m = _BPC.match(ln)
        if m and int(m.group(1)) not in bp:
            bp[int(m.group(1))] = {"ibp_good": int(m.group(2)), "ibp_discard": int(m.group(3)), "ebp_good": int(m.group(4)),
                                   "ebp_discard": int(m.group(5))}
    return {"gem": gem, "bp": bp, "resets": resets}
