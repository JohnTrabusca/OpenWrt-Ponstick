#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""corpus_gate.py - TASKS #672 (W970 §3, W974): THE CORPUS GATE. Every recorded OLT session with a golden is replayed into a
build's omcid by the corpus runner (corpus_run.py), and each session's end state is classified against its golden - by a rule,
never by hand:

  SAME                 every compared axis equals the golden
  DIFFERS-AS-INTENDED  the session differs ONLY on axes a row of the declarations file (corpus_changes.json) names for THAT
                       session, every differing answer is one the row allows, and the frame walk (tools/frame_walk) of the
                       build's end state satisfies the label of every row naming the session
  UNEXPECTED           any other difference (an undeclared session, an axis no row names, a label not met, an answer no row
                       allows, an instance in the MIB upload the golden never uploaded - the last is never declarable)
  BROKEN               the runner could not run the session (no output, NOT RUN, BROKEN PROBE), its golden is incomplete, or the
                       frame walk could not read the build's state

    corpus_gate.py run      --out DIR [--repo R | --trees T] [--jobs N] [--recipe auto|live|recorded|off] [SESSION…]
                            prepare R's COMMITTED HEAD (git archive: uncommitted edits are NOT in the build) unless --trees names a
                            prepared tree (T/head), run every session that has a golden, then classify
    corpus_gate.py classify --out DIR [SESSION…]          classify an existing run directory (corpus_run.py run --image head)
    corpus_gate.py pin-answers --out DIR [SESSION…]       write the ANSWER goldens from a run (refused unless the run's canon is
                                                          SAME as every golden it pins)
    corpus_gate.py pin-service-maps --out DIR --why TEXT [SESSION…]
                                                          write the SERVICE MAP goldens from a run (refused unless every session it
                                                          pins classifies SAME or DIFFERS-AS-INTENDED on every OTHER axis; `why`
                                                          is stored in each golden)
    corpus_gate.py selftest                               the gate's mutants (no qemu, no run: built from the goldens), ~10 s
    common: --changes FILE (default corpus_changes.json beside this file) · --goldens DIR · --answers DIR · --service-maps DIR ·
            --household-goldens DIR (default ~/ma5671a_scratch_keep/agents/W961/goldens_household; absent = said, not failed;
            its answers/ and service_maps/ hold the household's answer and map goldens) ·
            --json FILE (the per-session verdicts) · --show N (difference lines per session)
    classify / pin-* want the RUN directory (corpus_run's --out: the session *.json files); given `run`'s --out (their parent,
    which holds run/ and trees/) they refuse with a usage error naming the directory they want

THE AXES (each compared whole; a declaration names the ones it may change):
  canon.gem_ports · canon.lan_ports · canon.bridge_ports · canon.tagging_filters · canon.ext_vlans
        corpus_run.canon() recomputed from the build's vlan_hw: the indexes omcid / the driver ALLOCATE are named by content, so a
        changed write ORDER is not a difference
  bridges       the bridge table (PE 0x4c: member slots + flood mask, W962 §6) and the bridge-port bits (PE 0x41 w0/w1/w3, W962
                §5), decoded from the CHIP STATE rows - what vlan_hw does not read and the frame walk needs (W963 §5.3)
  tables_other  every other CHIP STATE table row vlan_hw does not decode (raw words; e.g. 0x0b learning limits, 0x42 p-mapper,
                0x46) - ⚠ raw, so a GEM re-index shows here
  api           the last in-bytes of every other typed driver request (QoS, LAN port, GTC …: corpus_run's `api`)
  tconts        the T-CONTs the fake driver holds
  answers       omcid's answer to every fed frame: (request header, result byte, sha1 of the whole answer without its TCI,
                its VOLATILE attributes zeroed: ONU2-G SysUpTime and every PM class's interval end time, which depend on when
                the run answered - W978; located by omcid's descriptor table, src/omcid/me_desc)
                - a row may allow answers only for the ME classes it lists and only with the results it lists
  upload_missing  (class, instance) pairs the golden's MIB upload carried and the build's does not
  service_map   omcid's own Service Map (TASKS #672: var/run/omci-ng/service_map.json at the session's end, corpus_run's
                `service_map`), without corpus_run.SERVICE_MAP_VOLATILE (compiled_ms, mib_gen, the header pid / updated_s), services compared by id (their order is not a difference) -
                DESCRIPTION, not programming: a row naming only this axis carries `map` assertions (below) instead of a label
  (upload_extra   a pair the build uploads that the golden never did = a LOCAL instance leaking to the OLT: always UNEXPECTED)
  NOT AN AXIS - UNCALIBRATED (W1000, W991 G14): a run whose corpus_run `uncalibrated` marks are not empty (a value fed from the
  report's MIB snapshot that equals a recorded recipe write, or - W1126 - a value the report masked that the feed substituted:
  the OLT's own value is not recoverable) gets `UNCALIBRATED …` lines under
  its verdict whatever its class, ` [UNCALIBRATED]` on every difference line under a Service Map member naming a marked ME, the marks
  in its --json row, and a summary line; pin-service-maps stores them beside the map. The class is never changed by it.
  THE SERIAL CONTROL (W1095, not an axis): the runner replays every session with its report's serial maker code (corpus_run.py
  serial_of: a synthetic serial, the code kept); a session with a code whose omcid.json persona does not name that code
  (version 2: persona.stack.serial_maker_code; an older tree's version 1: persona.serial.maker_code — corpus_run.persona_record)
  - or a run without the runner's serial record (older than W1095), or no persona at all - is BROKEN; otherwise its lines start
  `persona: serial CODE -> device D, stack S`. The stack's answer changes are ordinary axis differences.

THE DECLARATIONS (corpus_changes.json, DATA - the parts edit it, never this file): {"format": 1, "changes": [ROW…]}; a ROW is
  {"rule": "R6", "sessions": ["<exact session name>", …], "axes": [AXIS…], "label": {frame_walk --expect document} |
   "<repo-relative path of one>", "answers": {"classes": [350, 373], "results": ["04", "09"]} (only with the axis answers),
   "why": "<the reason, with its source>",
   "map": [{"path": "services[id=bp:0x110a].delivered", "is": "yes"} | {"path": P, "absent": true} | {"path": P, "present": true}, …]}
  `map` (required with the axis service_map): what the build's Service Map must now say. A path is dot-separated members; a
  member may select list elements - `[N]` the Nth, `[key=value]` every element whose key prints as value (at least one must
  exist, and the assertion must hold for each). A row naming ONLY service_map needs no label (no programming moved: the frame
  walk is not run for it); any other row still needs one.
  REFUSED (exit 3): a household session named (its golden is in --household-goldens, or the name starts `household:`); a session
  with no golden; a pattern instead of a name; an unknown axis (upload_extra included); a row without a label assertion
  (up / down / findings / no_findings) unless its only axis is service_map, or without `why`; `answers` without its classes and
  results; service_map without `map`, `map` without service_map, or an assertion that does not parse.
  ⚠ The household's Service Map cannot be declared either (no row may name it): a description change that moves it is re-pinned
  with pin-service-maps (household sessions only, --why) once the gate shows every other axis SAME.
  A row whose sessions all come out SAME is printed UNUSED (not a failure: the change may not have landed yet).

Exit: 0 every session SAME or DIFFERS-AS-INTENDED · 1 an UNEXPECTED session · 2 a BROKEN session (takes precedence over 1) ·
3 usage / the declarations refused. The household goldens must be SAME: no row may name them, so any difference there is
UNEXPECTED. Every qemu run is the caller's to wrap: `port_scoping/scripts/host_guard.sh -- corpus_gate.py run …`.
LIMITS: the runner's (tools_doc corpus_run row: the fake driver is not the GPE, QoS only as raw api, the OLT vendor id from
corpus_labels.json, the scrubbed recordings); the frame walk's (W963 §6: no MAC / IGMP model, the p-mapper's PCP not read); the
answer goldens were pinned from one run (`pinned_from` in each file) whose result bytes were checked against the run that made the
canon goldens (W974), re-pinned with the volatile attributes zeroed (W978: the raw hashes of the re-run equal the old pins); a session subset proves only that subset (printed PARTIAL)."""
import argparse, copy, glob, hashlib, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_DEFAULT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FW_DIR = os.path.join(HERE, "..", "frame_walk")
sys.dont_write_bytecode = True
sys.path.insert(0, FW_DIR)
import fw_input  # noqa: E402
import frame_walk  # noqa: E402


def _load_runner():
    spec = importlib.util.spec_from_file_location("corpus_run", os.path.join(HERE, "corpus_run.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


CR = _load_runner()
RUNNER = os.path.join(HERE, "corpus_run.py")
CANON_AXES = ("canon.gem_ports", "canon.lan_ports", "canon.bridge_ports", "canon.tagging_filters", "canon.ext_vlans")
AXES = CANON_AXES + ("bridges", "tables_other", "api", "tconts", "answers", "upload_missing", "service_map")
# the CHIP STATE tables another axis covers: vlan_hw's reads (corpus_run ROWS: tagging filter 0x11, 0x19, 0x21, ext-VLAN 0x29-0x2b,
# bridge port 0x41, LAN port 0x43) + the VLAN list 0x12 it follows + the bridge table 0x4c (axis bridges)
COVERED = set(CR.ROWS) | {0x12, 0x4c}
HOUSEHOLD_DEFAULT = os.path.expanduser("~/ma5671a_scratch_keep/agents/W961/goldens_household")
CLASSES = ("SAME", "DIFFERS-AS-INTENDED", "UNEXPECTED", "BROKEN")


class Refused(Exception):
    """the declarations file is not acceptable (exit 3)"""


def jload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------------------------------------------------ decoding
def table_rows(tables, tid):
    """{row: [8 words]} of one CHIP STATE table (corpus_run's `tables`: "0xTT:ROW" -> hex words, trailing zeros trimmed)"""
    out = {}
    for k, v in (tables or {}).items():
        t, r = k.split(":")
        if int(t, 16) == tid:
            w = [int(x, 16) for x in v.split()]
            out[int(r)] = w + [0] * (8 - len(w))
    return out


def decode_bridges(tables):
    """PE 0x4c (W962 §6, DATA: formatter anon@0x304c8): slot n = data byte (0x17 - n) & 0x7f, 127 = empty; d6[31:16] = flood
    mask. Same void rules as fw_input.parse_bridges (the read-back side)."""
    out = {}
    for row, d in sorted(table_rows(tables, 0x4c).items()):
        b = [(d[i // 4] >> (24 - 8 * (i % 4))) & 0xff for i in range(32)]
        slots = {n: b[0x17 - n] & 0x7f for n in range(16) if b[0x17 - n] & 0x7f != 127}
        mask = (d[6] >> 16) & 0xffff
        if mask == 0 and len(slots) == 16 and all(v == 0 for v in slots.values()):
            continue
        if not slots and not mask:
            continue
        out[row] = {"slots": slots, "flood_mask": mask}
    return out


def decode_bp_bits(tables):
    """PE 0x41 (W962 §5, DATA: formatter @0x2e9bc-0x2eae8): the fields fw_input.BP_BITS names"""
    out = {}
    for row, w in sorted(table_rows(tables, 0x41).items()):
        w0, w1, w3 = w[0], w[1], w[3]
        out[row] = {"tp_type": (w0 >> 8) & 3, "tp_pointer": w0 & 0xff, "egress_filter_mask": (w1 >> 16) & 0x3ff,
                    "port_state": (w3 >> 19) & 3, "bridge_index": (w3 >> 16) & 7, "forwarding_method": (w3 >> 12) & 0xf,
                    "port_lock_enable": (w3 >> 11) & 1, "umc_flood_disable_ipv6": (w3 >> 10) & 1,
                    "local_switching_enable": (w3 >> 8) & 1, "umc_flood_disable": (w3 >> 4) & 1,
                    "uuc_flood_disable": (w3 >> 3) & 1, "learning_enable": w3 & 1}
    return out


def walk_state(res):
    """the frame walk's input (frame_walk-state/1) from a run's end state: vlan_hw + the decoded bridge table and bits"""
    return {"format": fw_input.STATE_FORMAT, "vlan_hw": res["vlan_hw"], "bridges": decode_bridges(res.get("tables")),
            "bp_bits": decode_bp_bits(res.get("tables")), "fids": None, "source": "corpus_gate (corpus_run end state)"}


# ---- VOLATILE ATTRIBUTES (W978): values that depend on WHEN the run answered, not on what it was fed. Their bytes are
# zeroed before an answer is hashed, in the golden's pin and in the build alike, so run timing (`--jobs 4` vs 1) cannot
# move an answer; every other byte of the answer still counts. By G.988 attribute NAME, over omcid's own descriptor table:
#   SysUpTime          ONU2-G (257) a10: 10 ms ticks since omcid started (OMCID-FIX(sysuptime))
#   Interval end time  attribute 1 of every PM history-data class: the 15-min interval counter since Synchronize time
# The layout (attribute sizes) is omcid's descriptor table (src/omcid/me_desc: 7.5.1's + 8.19.3's appended attributes).
VOLATILE_ATTR_NAMES = ("SysUpTime", "Interval end time")
ME_DESC = os.path.join(HERE, "..", "..", "src", "omcid", "me_desc")
_LAYOUT = None


def me_layout():
    """{class: {attr n: (size, volatile)}} from omcid's descriptor tables"""
    global _LAYOUT
    if _LAYOUT is None:
        lay = {}
        for c, v in jload(os.path.join(ME_DESC, "omcid751_me.json"))["classes"].items():
            lay[int(c)] = {a["n"]: (a["size"], a["name"] in VOLATILE_ATTR_NAMES) for a in v["attrs"]}
        for c, rows in (jload(os.path.join(ME_DESC, "omcid819_later.json")).get("append") or {}).items():
            for a in rows:
                lay.setdefault(int(c), {})[a["n"]] = (a["size"], a["name"] in VOLATILE_ATTR_NAMES)
        _LAYOUT = lay
    return _LAYOUT


def _zero_attrs(b, at, cls, mask, end):
    """zero the volatile attributes of class `cls` laid out from byte `at` per `mask` (attribute 1 = bit 15); -> the offset
    after the last attribute, or None when the class or an attribute is unknown (nothing past it can be located)"""
    lay = me_layout().get(cls)
    if lay is None:
        return None
    o = at
    for n in range(1, 17):
        if not mask & (0x8000 >> (n - 1)):
            continue
        if n not in lay:
            return None
        size, vol = lay[n]
        if vol:
            for i in range(o, min(o + size, end)):
                b[i] = 0
        o += size
    return o


def normalise_answer(rep):
    """the answer (hex from the message type, TCI dropped) with its volatile attribute bytes zeroed; -> (hex, upload pairs).
    MIB upload next (baseline: ONE record at content+0; extended: records {class, inst, mask, values} back to back — walked
    while each class is in the descriptor table) and Get (baseline: attributes at content+3; extended: at content+7, after
    the optional / execution masks). Any other answer, or one too short to carry its header, is returned unchanged."""
    up = []
    try:
        b = bytearray.fromhex(rep)
    except ValueError:
        return rep, up
    if len(b) < 6:
        return rep, up
    orig = bytes(b)
    act, ext = b[0] & 0x1f, b[1] == 0x0b
    c0 = 8 if ext else 6
    end = min(len(b), c0 + int.from_bytes(b[6:8], "big")) if ext and len(b) >= 8 else len(b)
    if act == 0x0e and len(b) >= c0 + 4:                       # MIB upload next
        o = c0
        while o + 4 <= end:
            cls, inst = int.from_bytes(b[o:o + 2], "big"), int.from_bytes(b[o + 2:o + 4], "big")
            if o > c0 and cls == 0 and inst == 0:              # an extended message's zero tail
                break
            up.append("%d:%d" % (cls, inst))
            if o + 6 > end:
                break
            nxt = _zero_attrs(b, o + 6, cls, int.from_bytes(b[o + 4:o + 6], "big"), end)
            if not ext or nxt is None:
                break
            o = nxt
    elif act == 0x09 and len(b) >= c0 + 3:                     # Get
        cls = int.from_bytes(b[2:4], "big")
        mask = int.from_bytes(b[c0 + 1:c0 + 3], "big")
        _zero_attrs(b, c0 + (7 if ext else 3), cls, mask, end if ext else min(len(b), c0 + 28))
    if bytes(b) == orig:
        return rep, up                                         # untouched: the very string (its sha1 = the pinned one)
    h = b.hex()
    return (h.upper() if rep.isupper() else h), up


def answer_rows(replies):
    """[(k, request header, result byte, sha1 of the answer, volatile bytes zeroed)] and the MIB upload's (class, instance)
    pairs"""
    rows, up = [], set()
    for r in replies or []:
        rep = r.get("reply")
        if rep is None:
            raise ValueError("the run's replies carry no whole answer (a runner older than W974)")
        norm, pairs = normalise_answer(rep) if rep else (rep, [])
        rows.append([r["k"], r["req"], r.get("result") or "", hashlib.sha1(norm.encode()).hexdigest()[:12] if rep else ""])
        if r["req"][:2] in ("4e", "0e"):                    # MIB upload next; rep starts at the message type (TCI dropped)
            up.update(pairs)
    return rows, sorted(up, key=lambda x: tuple(int(y) for y in x.split(":")))


def axes_of(res):
    """the compared view of one end state (a run's OUT/<session>.json, or a golden)"""
    cn = CR.canon(res["vlan_hw"])
    v = {"canon." + k: cn[k] for k in ("gem_ports", "lan_ports", "bridge_ports", "tagging_filters", "ext_vlans")}
    v["bridges"] = {"bridges": {str(k): {"slots": {str(a): b for a, b in x["slots"].items()}, "flood_mask": x["flood_mask"]}
                                for k, x in decode_bridges(res.get("tables")).items()},
                    "bp_bits": {str(k): x for k, x in decode_bp_bits(res.get("tables")).items()}}
    v["tables_other"] = {k: x for k, x in (res.get("tables") or {}).items() if int(k.split(":")[0], 16) not in COVERED}
    v["api"] = res.get("api")
    v["tconts"] = res.get("tconts")
    v["service_map"] = map_view(res.get("service_map"))
    return v


def map_view(doc):
    """the compared Service Map (axis service_map): corpus_run.service_map_view (the volatile members dropped), services keyed
    by id so their ORDER is not a difference (a list with a missing or repeated id stays a list)"""
    d = CR.service_map_view(doc)
    if not isinstance(d, dict):
        return d
    d = dict(d)
    sv = d.get("services")
    if isinstance(sv, list):
        ids = [x.get("id") if isinstance(x, dict) else None for x in sv]
        if None not in ids and len(set(ids)) == len(ids):
            d["services"] = {i: x for i, x in zip(ids, sv)}
    return d


# ---- the `map` assertions of a service_map declaration
_SEG = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)((?:\[[^\]]+\])*)$")


def parse_path(path):
    """'services[id=bp:0x110a].delivered' -> [(member, [selector…])…]; a selector is int N or (key, value); raises ValueError"""
    if not isinstance(path, str) or not path:
        raise ValueError("a path must be a non-empty string")
    out = []
    for seg in path.split("."):
        m = _SEG.match(seg)
        if not m:
            raise ValueError("%r: segment %r is not member[selector]…" % (path, seg))
        sels = []
        for sel in re.findall(r"\[([^\]]+)\]", m.group(2)):
            if re.fullmatch(r"\d+", sel):
                sels.append(int(sel))
            elif "=" in sel and sel.split("=", 1)[0]:
                sels.append(tuple(sel.split("=", 1)))
            else:
                raise ValueError("%r: selector [%s] is neither [N] nor [key=value]" % (path, sel))
        out.append((m.group(1), sels))
    return out


def _elems(x):
    return list(x.values()) if isinstance(x, dict) else (x if isinstance(x, list) else None)


_MISSING = object()


def resolve(doc, path):
    """-> the values the path selects in the RAW map document (services as the list omcid writes); a member a value lacks
    resolves to _MISSING for that value; a [key=value] selector matching nothing resolves to [] (the assertion fails)"""
    vals = [doc]
    for member, sels in parse_path(path):
        nxt = []
        for v in vals:
            nxt.append(v.get(member, _MISSING) if isinstance(v, dict) else _MISSING)
        vals = nxt
        for sel in sels:
            nxt = []
            for v in vals:
                el = _elems(v)
                if el is None:
                    nxt.append(_MISSING)
                elif isinstance(sel, int):
                    nxt.append(el[sel] if sel < len(el) else _MISSING)
                else:
                    k, want = sel
                    nxt += [e for e in el if isinstance(e, dict) and k in e and
                            (e[k] if isinstance(e[k], str) else json.dumps(e[k])) == want]
            vals = nxt
    return vals


def check_map(doc, asserts):
    """-> [failure lines] of a row's `map` assertions on a build's Service Map (raw: services as a list)"""
    fails = []
    for a in asserts:
        vals = resolve(doc, a["path"])
        if not vals:
            fails.append("map %s: selects nothing" % a["path"])
            continue
        for v in vals:
            if "is" in a and v != a["is"]:
                fails.append("map %s: %s, not %s" % (a["path"], "absent" if v is _MISSING else json.dumps(v)[:120],
                                                       json.dumps(a["is"])[:120]))
            elif a.get("absent") and v is not _MISSING:
                fails.append("map %s: present (%s), declared absent" % (a["path"], json.dumps(v)[:120]))
            elif a.get("present") and v is _MISSING:
                fails.append("map %s: absent, declared present" % a["path"])
    return fails


def validate_map(asserts, where):
    if not isinstance(asserts, list) or not asserts:
        raise Refused("%s: axis service_map needs \"map\": [{\"path\": …, \"is\": …} …] (what the map must now say)" % where)
    for a in asserts:
        if not isinstance(a, dict) or sum(1 for k in ("is", "absent", "present") if k in a) != 1 or \
                set(a) - {"path", "is", "absent", "present", "note"}:
            raise Refused("%s: map assertion %r: one of is / absent / present beside its path" % (where, a))
        if ("absent" in a and a["absent"] is not True) or ("present" in a and a["present"] is not True):
            raise Refused("%s: map assertion %r: absent / present take true" % (where, a))
        try:
            parse_path(a.get("path"))
        except ValueError as e:
            raise Refused("%s: map assertion: %s" % (where, e))


# ------------------------------------------------------------------------------------------------------------ the corpus
class Corpus:
    def __init__(self, goldens, answers, household, service_maps=None):
        self.goldens_dir, self.answers_dir, self.household_dir = goldens, answers, household
        self.maps_dir = service_maps or os.path.join(HERE, "service_maps")
        self.golden, self.house = {}, set()
        for g in sorted(glob.glob(os.path.join(goldens, "*.json"))):
            self.golden[jload(g)["session"]] = g
        self.household_present = bool(household and os.path.isdir(household) and glob.glob(os.path.join(household, "*.json")))
        if self.household_present:
            for g in sorted(glob.glob(os.path.join(household, "*.json"))):
                s = jload(g)["session"]
                self.golden[s] = g
                self.house.add(s)

    def is_household(self, s):
        return s in self.house or s.startswith("household:")

    def answers_path(self, s):
        d = os.path.join(self.household_dir, "answers") if s in self.house else self.answers_dir
        return os.path.join(d, CR.safe(s) + ".json")

    def map_path(self, s):
        d = os.path.join(self.household_dir, "service_maps") if s in self.house else self.maps_dir
        return os.path.join(d, CR.safe(s) + ".json")

    def household_dirs(self):
        """the capture directories the runner needs (--household), from each household golden's own inputs"""
        return sorted({os.path.dirname(jload(self.golden[s])["inputs"]["recording"]) for s in self.house})


def load_changes(path, corpus, repo):
    """the declarations, validated; -> {session: [row…]}"""
    try:
        doc = jload(path)
    except (OSError, ValueError) as e:
        raise Refused("%s: %s" % (path, e))
    if doc.get("format") != 1 or not isinstance(doc.get("changes"), list):
        raise Refused("%s: not a corpus_changes document (format 1, a `changes` list)" % path)
    by = {}
    for i, row in enumerate(doc["changes"]):
        where = "%s row %d (%s)" % (os.path.basename(path), i, row.get("rule") if isinstance(row, dict) else "?")
        if not isinstance(row, dict) or not isinstance(row.get("rule"), str) or not row["rule"].strip():
            raise Refused("%s: no rule id" % where)
        if not isinstance(row.get("why"), str) or not row["why"].strip():
            raise Refused("%s: no `why` (the reason and its source)" % where)
        ss = row.get("sessions")
        if not isinstance(ss, list) or not ss or not all(isinstance(s, str) for s in ss):
            raise Refused("%s: `sessions` must be a non-empty list of session names" % where)
        for s in ss:
            if corpus.is_household(s):
                raise Refused("%s: names the household session %s - the household line must not change (W970 §3); no "
                              "declaration may name it" % (where, s))
            if re.search(r"[*?\[\]|^$\\]", s):
                raise Refused("%s: %r is a pattern; a declaration names sessions exactly" % (where, s))
            if s not in corpus.golden:
                raise Refused("%s: no golden for session %s" % (where, s))
        ax = row.get("axes")
        if not isinstance(ax, list) or not ax:
            raise Refused("%s: `axes` must list what the change may alter (%s)" % (where, ", ".join(AXES)))
        bad = [a for a in ax if a not in AXES]
        if bad:
            raise Refused("%s: unknown axis %s%s" % (where, bad, " (a LOCAL instance in the upload is never declarable)"
                                                     if "upload_extra" in bad else ""))
        if "answers" in ax:
            an = row.get("answers") or {}
            if not (isinstance(an.get("classes"), list) and an["classes"] and all(isinstance(c, int) for c in an["classes"])
                    and isinstance(an.get("results"), list) and an["results"] and
                    all(isinstance(r, str) and re.fullmatch(r"[0-9a-f]{2}", r) for r in an["results"])):
                raise Refused("%s: axis answers needs \"answers\": {\"classes\": [ME class…], \"results\": [\"04\"…]}" % where)
        elif row.get("answers"):
            raise Refused("%s: `answers` given without the axis answers" % where)
        if "service_map" in ax:
            validate_map(row.get("map"), where)
        elif "map" in row:
            raise Refused("%s: `map` given without the axis service_map" % where)
        lab = row.get("label")
        if lab is None and ax == ["service_map"]:
            r2 = dict(row, label=None, _where=where)
            for s in ss:
                by.setdefault(s, []).append(r2)
            continue
        if isinstance(lab, str):
            try:
                lab = jload(os.path.join(repo, lab))
            except (OSError, ValueError) as e:
                raise Refused("%s: label file %s: %s" % (where, lab, e))
        if not isinstance(lab, dict) or not any(lab.get(k) for k in ("up", "down", "findings", "no_findings")):
            raise Refused("%s: no label - a frame-walk --expect document with at least one up / down / findings / "
                          "no_findings assertion (the services that must be delivered)" % where)
        r2 = dict(row, label=lab, _where=where)
        for s in ss:
            by.setdefault(s, []).append(r2)
    return doc["changes"], by


# ------------------------------------------------------------------------------------------------------------ classify
def golden_view(corpus, s, need_map=True):
    """-> (axes view, answer rows, upload set) of the golden, or raises ValueError (an incomplete golden = BROKEN)"""
    g = jload(corpus.golden[s])
    v = axes_of(g)
    if v["canon.ext_vlans"] != g["canon"]["ext_vlans"] or v["canon.gem_ports"] != g["canon"]["gem_ports"]:
        raise ValueError("the golden's stored canon is not canon(its vlan_hw): a golden from another runner")
    ap = corpus.answers_path(s)
    if not os.path.isfile(ap):
        raise ValueError("no answer golden %s (corpus_gate.py pin-answers)" % ap)
    a = jload(ap)
    mp = corpus.map_path(s)
    if not need_map:
        v["service_map"] = None
    elif not os.path.isfile(mp):
        raise ValueError("no service-map golden %s (corpus_gate.py pin-service-maps)" % mp)
    else:
        v["service_map"] = map_view(jload(mp)["service_map"])
    return v, a["answers"], set(a["upload"])


def build_view(out, s):
    """-> (result json, axes view, answer rows, upload set) of a run, or raises ValueError with the runner's verdict"""
    p = os.path.join(out, CR.safe(s) + ".json")
    if not os.path.isfile(p):
        raise ValueError("no end state (%s)" % p)
    r = jload(p)
    if r.get("verdict") != "RUN":
        raise ValueError(str(r.get("verdict")))
    w = jload(os.path.join(out, "work", CR.safe(s), "worker.json"))
    rows, up = answer_rows(w.get("replies"))
    return r, axes_of(r), rows, set(up)


def diff_lines(x, y, show):
    d = CR.field_diff(x, y)
    return [s.replace(": ours ", ": build ").replace(" unit ", " golden ") for s in d[:show]], len(d)


def classify(s, build, gold, rows, show=6):
    """-> (class, [detail lines]); build/gold = (axes view, answer rows, upload set) or an Exception"""
    if isinstance(gold, Exception):
        return "BROKEN", ["golden: %s" % gold]
    if isinstance(build, Exception):
        return "BROKEN", ["runner: %s" % build]
    bv, ba, bu = build
    gv, ga, gu = gold
    det, diff_axes, bad_answers = [], [], []
    for ax in AXES:
        if ax in ("answers", "upload_missing"):
            continue
        if bv.get(ax) != gv.get(ax):
            diff_axes.append(ax)
            dl, n = diff_lines(bv.get(ax), gv.get(ax), show)
            det += ["%s: %d field(s) differ" % (ax, n)] + ["  " + x for x in dl]
    extra = sorted(bu - gu)
    if extra:
        det.append("upload_extra: the build uploads %d instance(s) the golden never did (a LOCAL instance reaching the OLT): %s"
                   % (len(extra), ", ".join(extra[:8])))
    if gu - bu:
        diff_axes.append("upload_missing")
        det.append("upload_missing: %s" % ", ".join(sorted(gu - bu)[:8]))
    if len(ba) != len(ga) or [x[:2] for x in ba] != [x[:2] for x in ga]:
        det.append("answers: the fed frames differ (%d vs the golden's %d): not a comparable session" % (len(ba), len(ga)))
        bad_answers.append(None)
    else:
        for b, g in zip(ba, ga):
            if b != g:
                bad_answers.append((b, g))
        if bad_answers:
            diff_axes.append("answers")
            det.append("answers: %d differ" % len(bad_answers))
            det += ["  frame %d req %s: result %s (golden %s), answer %s (golden %s)" % (b[0], b[1], b[2], g[2], b[3], g[3])
                    for b, g in bad_answers[:show]]
    if not diff_axes and not extra and not bad_answers:
        return "SAME", []
    if extra or None in bad_answers:
        return "UNEXPECTED", det
    if not rows:
        return "UNEXPECTED", ["no declaration names this session"] + det
    allowed = set(a for r in rows for a in r["axes"])
    undeclared = [a for a in diff_axes if a not in allowed]
    if undeclared:
        return "UNEXPECTED", ["differs on %s, which no declaration for this session names (rules %s)"
                              % (", ".join(undeclared), ", ".join(r["rule"] for r in rows))] + det
    if bad_answers:
        ok = [r["answers"] for r in rows if "answers" in r["axes"]]
        for b, g in bad_answers:
            cls = int(b[1][4:8], 16)
            if not any(cls in an["classes"] and b[2] in an["results"] for an in ok):
                return "UNEXPECTED", ["frame %d (class %d) answers %s: no declaration allows that class with that result"
                                      % (b[0], cls, b[2])] + det
    return "WALK", det


def walk_rows(res, rows):
    """the frame walk of a build's end state against every declaring row's label, and the build's Service Map against every
    row's `map` assertions -> (class, lines). A row naming only service_map carries no label: the walk runs only for rows
    that have one."""
    fails, ok = [], []
    labelled = [r for r in rows if r.get("label")]
    if labelled:
        try:
            st = fw_input.normalise(walk_state(res))
            fw = frame_walk.run(st, sensitivity=False)
        except Exception as e:                    # the walk could not read the state: a probe failure, not a verdict
            return "BROKEN", ["frame walk: %s" % e]
        if fw.get("broken"):
            return "BROKEN", ["frame walk: BROKEN PROBE: %s" % "; ".join(fw["broken"])]
        for r in labelled:
            fails += ["label of %s: %s" % (r["rule"], f) for f in frame_walk.check_expect(fw, r["label"])]
        ok.append("label of %s: delivered" % ", ".join(r["rule"] for r in labelled))
    for r in rows:
        if r.get("map"):
            fails += ["%s: %s" % (r["rule"], f) for f in check_map(res.get("service_map"), r["map"])]
    mapped = [r["rule"] for r in rows if r.get("map")]
    if mapped:
        ok.append("map of %s: as declared" % ", ".join(mapped))
    if fails:
        return "UNEXPECTED", fails
    return "DIFFERS-AS-INTENDED", ok


def uncal_lines(res):
    """W1000 (W991 G14): the UNCALIBRATED values a run rests on (corpus_run.uncalibrated: fed from the report's MIB snapshot AND
    equal to a recorded recipe write) -> (lines, the field_diff prefixes of the Service Map members naming them). A run without
    the mark (a recording that prints its Create bodies, or no recipe write) gives none."""
    u = (res or {}).get("uncalibrated") or {}
    mk = u.get("marks") or []
    if not mk:
        return [], []
    lines = []
    for kind, text in (("recipe", "fed from the report's MIB snapshot and equal to a recorded recipe write"),
                       ("masked", "masked in the report and fed as zeros / 'X' (W1126)")):
        per = {}
        for x in mk:
            if x.get("kind", "recipe") == kind:
                per.setdefault((x["class"], x["inst"]), set()).add(x["attr"])
        if per:
            lines.append("UNCALIBRATED %s: %s - the OLT's own value is not recoverable" % (
                ", ".join("%d:0x%04x a%s" % (c, i, "/a".join(str(n) for n in sorted(at))) for (c, i), at in sorted(per.items())),
                text))
    if u.get("in_map"):
        lines.append("UNCALIBRATED in the Service Map: %s" % ", ".join(u["in_map"]))
    return lines, [CR.map_path_prefix(p) for p in u.get("in_map") or []]


def tag_uncal(lines, prefixes):
    """a difference line whose path is (under) a Service Map member naming an UNCALIBRATED value gets ` [UNCALIBRATED]`"""
    return [x + " [UNCALIBRATED]" if any(x.lstrip().startswith(p + ".") or x.lstrip().startswith(p + ":") or
                                        x.lstrip().startswith(p + "[") for p in prefixes) else x for x in lines]


def serial_control(res):
    """W1095: the positive control that a session's serial reached omcid — None, or why not (BROKEN). The runner gives every
    session its report's maker code (corpus_run.serial_of); omcid.json's persona must then name that code (the run record's
    persona.maker_code: corpus_run.persona_record reads version 2's stack.serial_maker_code, version 1's serial.maker_code). A run
    without the runner's `serial` record predates W1095; a run whose omcid wrote no persona cannot be checked."""
    s = (res.get("run") or {}).get("serial")
    if s is None:
        return "the run carries no serial record (a runner older than W1095)"
    if not s.get("code"):
        return None
    p = res.get("persona")
    if not isinstance(p, dict):
        return "omcid.json carries no persona: the maker code %s cannot be shown to have reached omcid" % s["code"]
    if p.get("maker_code") != s["code"]:
        return "omcid read maker code %s, the runner fed %s" % (p.get("maker_code"), s["code"])
    return None


def gate(corpus, out, by, sessions=None, show=6, quiet=False):
    """classify every session (or the subset) of a run directory -> [{session, class, lines, household}]"""
    names = sessions or sorted(corpus.golden)
    res_rows = []
    for s in names:
        try:
            gold = golden_view(corpus, s)
        except (OSError, ValueError, KeyError) as e:
            gold = e
        res = None
        try:
            res, *bview = build_view(out, s)
            build = tuple(bview)
        except (OSError, ValueError, KeyError) as e:
            build = e
        c, lines = classify(s, build, gold, by.get(s, []), show)
        sc = serial_control(res) if res is not None and not isinstance(build, Exception) else None
        if sc:
            c, lines = "BROKEN", ["serial: %s" % sc] + lines
        elif res is not None and ((res.get("run") or {}).get("serial") or {}).get("code"):
            sr, pe = res["run"]["serial"], res.get("persona") or {}
            lines = ["persona: serial %s -> device %s, stack %s" % (sr["code"], pe.get("name") or "-",
                                                                   pe.get("stack") or "-")] + lines
        if c == "WALK":
            c2, l2 = walk_rows(res, by[s])
            c, lines = c2, l2 + lines
        ul, pre = uncal_lines(res)
        res_rows.append({"session": s, "class": c, "lines": ul + tag_uncal(lines, pre), "household": corpus.is_household(s),
                         "declared": [r["rule"] for r in by.get(s, [])],
                         "uncalibrated": ((res or {}).get("uncalibrated") or {}).get("marks") or []})
    return res_rows


def report(corpus, rows, decl, partial, show_lines=True):
    cnt = {c: 0 for c in CLASSES}
    for r in rows:
        cnt[r["class"]] += 1
        tag = " [household]" if r["household"] else ""
        print("%-46s %-20s%s%s" % (r["session"], r["class"], tag, (" (declared: %s)" % ", ".join(r["declared"]))
                                   if r["declared"] else ""))
        if show_lines:
            for x in r["lines"][:24]:
                print("      %s" % x)
    used = {r["session"] for r in rows if r["class"] != "SAME"}
    for row in decl:
        if not any(s in used for s in row.get("sessions") or []):
            print("UNUSED declaration %s (%s): every session it names is SAME" % (row.get("rule"), ", ".join(row["sessions"])))
    uc = [r["session"] for r in rows if r.get("uncalibrated")]
    if uc:
        print("uncalibrated: %d session(s) rest on a snapshot value a recorded recipe write may have stored (the lines "
              "UNCALIBRATED above): %s" % (len(uc), ", ".join(uc)))
    if corpus.household_present:
        hh = [r for r in rows if r["household"]]
        print("household goldens: %d checked from %s (%d SAME)" % (len(hh), corpus.household_dir,
                                                                  sum(1 for r in hh if r["class"] == "SAME")))
    else:
        print("household goldens: ABSENT (%s) - the household line was NOT checked" % corpus.household_dir)
    print("corpus_gate: %s%s" % (" · ".join("%s %d" % (c, cnt[c]) for c in CLASSES), " · PARTIAL (a session subset)"
                                 if partial else ""))
    return 2 if cnt["BROKEN"] else (1 if cnt["UNEXPECTED"] else 0)


# ------------------------------------------------------------------------------------------------------------ commands
def cmd_run(a, corpus):
    os.makedirs(a.out, exist_ok=True)
    trees = a.trees
    if not trees:
        trees = os.path.join(a.out, "trees")
        if os.path.isdir(os.path.join(trees, "head")):
            shutil.rmtree(os.path.join(trees, "head"))     # corpus_run prepare keeps an existing tree: never a stale build
        r = CR.spawn_tied([sys.executable, "-I", RUNNER, "prepare", "--trees", trees, "--labels", "head", "--repo", a.repo])
        r.wait()
        if r.returncode != 0:
            print("corpus_gate: BROKEN PROBE: corpus_run prepare rc %d" % r.returncode)
            return 2
    names = a.sessions or sorted(corpus.golden)
    gone = {s for s in names if s in corpus.house and
            not os.path.isdir(os.path.dirname(jload(corpus.golden[s])["inputs"]["recording"]))}
    for s in sorted(gone):                    # not run: classify reports it BROKEN (no end state); the others still run
        print("corpus_gate: %s: its capture directory is gone - BROKEN" % s)
    names = [s for s in names if s not in gone]
    hh = sum((["--household", d] for d in corpus.household_dirs() if os.path.isdir(d)), []) \
        if any(s in corpus.house for s in names) else []
    run_out = os.path.join(a.out, "run")
    if os.path.isdir(run_out):
        shutil.rmtree(run_out)
    t0 = time.time()
    # tied to this process (W991 §0): killing corpus_gate.py ends the runner, its workers and their daemons
    pr = CR.spawn_tied([sys.executable, "-I", RUNNER, "run", "--trees", trees, "--image", "head", "--out", run_out, "--repo",
                        a.repo, "--jobs", str(a.jobs), "--recipe", a.recipe] + hh + names)
    pr.wait()
    print("corpus_gate: corpus_run run rc %d, %.0f s" % (pr.returncode, time.time() - t0))
    a.out = run_out
    return cmd_classify(a, corpus)


def cmd_classify(a, corpus):
    decl, by = load_changes(a.changes, corpus, a.repo)
    rows = gate(corpus, a.out, by, a.sessions or None, a.show)
    if a.json:
        json.dump(rows, open(a.json, "w"), indent=1)
    return report(corpus, rows, decl, bool(a.sessions))


def run_commit(a):
    """the commit a run directory's omcid was built from: its prepared tree's COMMIT (corpus_run prepare, W995: `run --out D`
    keeps the tree at D/trees/head beside the run D/run), else the repository's HEAD now, said as such"""
    p = os.path.join(os.path.dirname(os.path.abspath(a.out)), "trees", "head", "COMMIT")
    if os.path.isfile(p):
        return open(p).read().strip()
    head = subprocess.run(["git", "-C", a.repo, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    return "%s (HEAD when pinned: the run's tree records no commit)" % head


def cmd_pin(a, corpus):
    commit = run_commit(a)
    names = a.sessions or sorted(corpus.golden)
    todo = []
    for s in names:
        try:
            res, bv, rows, up = build_view(a.out, s)
        except (OSError, ValueError, KeyError) as e:
            print("corpus_gate pin-answers: REFUSED: %s: %s" % (s, e))
            return 2
        g = axes_of(jload(corpus.golden[s]))
        if any(bv[k] != g[k] for k in CANON_AXES):
            print("corpus_gate pin-answers: REFUSED: %s: the run's canon differs from the golden (pin only a run that "
                  "reproduces the canon goldens)" % s)
            return 1
        todo.append((s, rows, up))
    for s, rows, up in todo:
        p = corpus.answers_path(s)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump({"session": s, "pinned_from": {"commit": commit, "run": os.path.abspath(a.out)},
                       "about": "omcid's answer to every fed frame: [frame, request header (type dev class inst), result "
                                "byte, sha1[:12] of the answer without its TCI]; upload = the MIB upload's class:instance",
                       "answers": rows, "upload": sorted(up, key=lambda x: tuple(int(y) for y in x.split(":")))}, f, indent=0)
            f.write("\n")
    print("corpus_gate pin-answers: %d answer golden(s) written (commit %s)" % (len(todo), commit))
    return 0


def cmd_pin_maps(a, corpus):
    """the Service Map goldens from a run: every session pinned must classify SAME or DIFFERS-AS-INTENDED on every OTHER axis
    (the map is pinned only from a run the gate accepts); `--why` is stored in each golden"""
    if not (a.why or "").strip():
        print("corpus_gate pin-service-maps: REFUSED: --why TEXT is required (the reason the maps are pinned, stored in each "
              "golden)", file=sys.stderr)
        return 3
    commit = run_commit(a)
    decl, by = load_changes(a.changes, corpus, a.repo)
    names = a.sessions or sorted(corpus.golden)
    todo = []
    for s in names:
        try:
            res, bv, rows, up = build_view(a.out, s)
            gv, ga, gu = golden_view(corpus, s, need_map=False)
        except (OSError, ValueError, KeyError) as e:
            print("corpus_gate pin-service-maps: REFUSED: %s: %s" % (s, e))
            return 2
        if not isinstance(res.get("service_map"), dict) or "unparseable" in res["service_map"]:
            print("corpus_gate pin-service-maps: REFUSED: %s: the run holds no Service Map (%r)" % (s, res.get("service_map")))
            return 2
        bv = dict(bv, service_map=None)
        gv = dict(gv, service_map=None)
        c, lines = classify(s, (bv, rows, set(up)), (gv, ga, gu), [r for r in by.get(s, []) if r["axes"] != ["service_map"]])
        if c == "WALK":
            c, lines = walk_rows(dict(res, service_map=None), [r for r in by[s] if r.get("label")])
        if c not in ("SAME", "DIFFERS-AS-INTENDED"):
            print("corpus_gate pin-service-maps: REFUSED: %s classifies %s on the other axes:\n  %s" % (s, c, "\n  ".join(lines[:8])))
            return 1
        todo.append((s, res["service_map"], res.get("uncalibrated")))
    for s, m, uc in todo:
        p = corpus.map_path(s)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump({"session": s, "pinned_from": {"commit": commit, "run": os.path.abspath(a.out), "why": a.why},
                       "about": "omcid's Service Map (var/run/omci-ng/service_map.json) at the session's end, without "
                                "compiled_ms / mib_gen: the corpus gate's axis service_map",
                       "service_map": m,
                       # W1000: not compared - which values of the map's session rest on a recipe-written snapshot value
                       "uncalibrated": (uc or {}).get("marks") or [], "uncalibrated_in_map": (uc or {}).get("in_map") or []},
                      f, indent=1, sort_keys=True)
            f.write("\n")
    print("corpus_gate pin-service-maps: %d Service Map golden(s) written (commit %s)" % (len(todo), commit))
    return 0


def run_dir_problem(out):
    """classify / pin-* read a RUN directory (the session *.json corpus_run wrote); `run`'s --out is its parent (run/ + trees/).
    -> a usage message naming the directory wanted, or None (W991 §0: given the parent, classify called all 39 BROKEN)"""
    def has_runs(d):
        for f in glob.glob(os.path.join(d, "*.json")):
            try:
                if "verdict" in jload(f):
                    return True
            except (OSError, ValueError):
                pass
        return False
    if not os.path.isdir(out):
        return "--out %s: no such directory" % out
    if not has_runs(out) and os.path.isdir(os.path.join(out, "run")) and has_runs(os.path.join(out, "run")):
        return ("--out %s is the run's parent (corpus_gate.py run --out); this command reads the run directory itself: --out %s"
                % (out, os.path.join(out, "run")))
    return None


# ------------------------------------------------------------------------------------------------------------ selftest
SELF_SESSION = "2026-10-28_r660_meo_jpatriarca"        # calibrates EQUAL to its unit's read-back (W961 §3)
SELF_LABEL = "port_scoping/frame_walk/labels/2026-10-28_r660_meo_jpatriarca__4320.json"   # its read-back tick's label (W963)


def selftest(a, corpus):
    """mutants on views built from the goldens themselves (no run): every one must land in its class; then the CLI's exit
    codes on a synthetic run directory"""
    fails = []

    def expect(name, got, want):
        ok = got == want
        print("selftest %-62s %-20s %s" % (name, got, "ok" if ok else "FAIL (want %s)" % (want,)))
        if not ok:
            fails.append(name)

    if SELF_SESSION not in corpus.golden:
        print("corpus_gate selftest: BROKEN PROBE: no golden for %s" % SELF_SESSION)
        return 2
    g = jload(corpus.golden[SELF_SESSION])
    mp = corpus.map_path(SELF_SESSION)
    if not os.path.isfile(mp):
        print("corpus_gate selftest: BROKEN PROBE: no service-map golden %s" % mp)
        return 2
    g["service_map"] = jload(mp)["service_map"]        # the build view of a run carries it as corpus_run writes it
    # 1. the decoder against the unit's own proc tables (the read-back the golden calibrates EQUAL to)
    rb = g["plan"]["readback"]["file"]                                # absolute in the golden: re-rooted at --repo
    tick = fw_input.load(os.path.join(a.repo, rb[rb.index("port_scoping/tester_logs/"):]))
    dec_b, dec_bits = decode_bridges(g["tables"]), decode_bp_bits(g["tables"])
    expect("decode: bridge table == the unit's gpe_bridge", dec_b == tick["bridges"], True)
    expect("decode: bridge-port bits == the unit's gpe_bridgeport", all(
        tick["bp_bits"].get(k) == {f: v[f] for f in fw_input.BP_BITS} for k, v in dec_bits.items()) and bool(dec_bits), True)
    lab = jload(os.path.join(a.repo, SELF_LABEL))
    fw = frame_walk.run(fw_input.normalise(walk_state(g)), sensitivity=False)
    expect("walk: the golden end state meets its read-back's label", frame_walk.check_expect(fw, lab) == [] and not fw["broken"],
           True)

    def view(res, ans=None, up=None):
        v = axes_of(res)
        return v, copy.deepcopy(ans if ans is not None else ANS), set(up if up is not None else UP)
    # synthetic answers (the real ones need a run): 3 frames of class 2 (MIB upload), 1 Set on class 171, 1 Get on 350
    ANS = [[0, "4f0a00020000", "00", "a" * 12], [1, "4e0a00020000", "00", "b" * 12], [2, "480a00ab0101", "00", "c" * 12],
           [3, "490a015e0000", "00", "d" * 12]]
    UP = {"256:0", "171:257"}
    gold = view(g)
    row = {"rule": "T1", "sessions": [SELF_SESSION], "axes": ["api"], "label": lab, "why": "selftest"}

    def run1(build, rows, res=None):
        c, _l = classify(SELF_SESSION, build, gold, rows)
        if c == "WALK":
            c, _l = walk_rows(res if res is not None else g, rows)
        return c
    expect("unmutated -> SAME", run1(view(g), []), "SAME")
    # 2. an undeclared difference (one ext-VLAN treatment VID changed)
    m = copy.deepcopy(g)
    rr = next(e for e in m["vlan_hw"]["ext_vlans"] if e.get("rules"))["rules"][0]
    w = rr["raw"].split()
    w[3] = "%08x" % (int(w[3], 16) ^ 0x10)                          # one bit of the treatment word
    rr["raw"] = " ".join(w)
    expect("changed ext-VLAN rule word, undeclared -> UNEXPECTED", run1(view(m), []), "UNEXPECTED")
    # 3. re-indexed tables: ext-VLAN sets and tagging filters renumbered consistently -> canon unchanged
    m = copy.deepcopy(g)
    vh = m["vlan_hw"]
    perm = {e["idx"]: e["idx"] + 40 for e in vh.get("ext_vlans") or []}
    for e in vh.get("ext_vlans") or []:
        e["idx"] = perm[e["idx"]]

    def re_ev(x):
        if isinstance(x, dict) and isinstance(x.get("index"), int) and x["index"] in perm:
            x["index"] = perm[x["index"]]
    for gp in vh.get("gem_ports") or []:
        for d in ("us", "ds"):
            if gp.get(d):
                re_ev(gp[d].get("ext_vlan"))
    for lp in vh.get("lan_ports") or []:
        for k in ("ingress", "egress", "egress2", "mc_ingress", "mc_egress"):
            re_ev(lp.get(k))
    tperm = {f["idx"]: 127 - f["idx"] for f in vh.get("tagging_filters") or []}
    for f in vh.get("tagging_filters") or []:
        f["idx"] = tperm[f["idx"]]
    for bp in vh.get("bridge_ports") or []:
        for k in ("ingress_filter", "egress_filter"):
            if bp.get(k) is not None:
                bp[k] = tperm.get(bp[k], bp[k])
    expect("re-indexed ext-VLAN sets + tagging filters -> SAME", run1(view(m), []) if perm and tperm else "no index", "SAME")
    # 4. a declared change whose label holds -> DIFFERS-AS-INTENDED
    m = copy.deepcopy(g)
    k0 = sorted(m["api"])[0]
    m["api"][k0] = "ffffffff"
    expect("declared api change, label delivered -> DIFFERS-AS-INTENDED", run1(view(m), [row], m), "DIFFERS-AS-INTENDED")
    # 5. the same change, the label not delivered
    bad = dict(row, label={"no_findings": ["DUP_UPSTREAM"]})
    expect("declared change, label NOT delivered -> UNEXPECTED", run1(view(m), [bad], m), "UNEXPECTED")
    bad = dict(row, label={"up": [{"lan": 0, "frame": "vid 12", "reaches": [4000]}]})
    expect("declared change, a service not reached -> UNEXPECTED", run1(view(m), [bad], m), "UNEXPECTED")
    # 6. a declared session differing on an axis its row does not name
    m2 = copy.deepcopy(m)
    m2["tconts"]["0"]["alloc"] = "999"
    expect("declared api, differs on tconts too -> UNEXPECTED", run1(view(m2), [row], m2), "UNEXPECTED")
    # 7. answers: undeclared / a deleted class answered 4 when declared / a result the row does not allow / a frame list change
    a2 = copy.deepcopy(ANS)
    a2[3][2:] = ["04", "e" * 12]
    expect("answer changed, undeclared -> UNEXPECTED", run1(view(g, a2), []), "UNEXPECTED")
    rowa = dict(row, axes=["answers"], answers={"classes": [350, 373], "results": ["04", "09"]})
    expect("class 350 answered 04, declared -> DIFFERS-AS-INTENDED", run1(view(g, a2), [rowa]), "DIFFERS-AS-INTENDED")
    a3 = copy.deepcopy(ANS)
    a3[3][2:] = ["06", "e" * 12]
    expect("class 350 answered 06 (not allowed) -> UNEXPECTED", run1(view(g, a3), [rowa]), "UNEXPECTED")
    a4 = copy.deepcopy(ANS)
    a4[2][2:] = ["04", "e" * 12]
    expect("class 171 answer changed under a 350/373 row -> UNEXPECTED", run1(view(g, a4), [rowa]), "UNEXPECTED")
    expect("a frame missing from the answers -> UNEXPECTED", run1(view(g, ANS[:3]), [rowa]), "UNEXPECTED")
    # 8. the upload: a LOCAL instance appears (never declarable); an instance missing (declarable)
    every = dict(row, axes=list(AXES), answers={"classes": [350], "results": ["04"]})
    expect("a new instance in the upload, every axis declared -> UNEXPECTED", run1(view(g, None, UP | {"171:61698"}), [every]),
           "UNEXPECTED")
    expect("an uploaded instance missing, undeclared -> UNEXPECTED", run1(view(g, None, {"256:0"}), []), "UNEXPECTED")
    rowu = dict(row, axes=["upload_missing"])
    expect("an uploaded instance missing, declared -> DIFFERS-AS-INTENDED", run1(view(g, None, {"256:0"}), [rowu]),
           "DIFFERS-AS-INTENDED")
    # 8b. volatile attributes (W978): an answer differing ONLY in SysUpTime / a PM interval end time is the same answer; a
    #     difference in any other attribute of the same answer still is not; the extended upload's later records are read
    def frame(typ, dev, cls, inst, content, size=32):
        body = bytes(content) + bytes(max(0, size - len(content)))
        hdr = bytes([typ, dev]) + cls.to_bytes(2, "big") + inst.to_bytes(2, "big")
        if dev == 0x0b:
            hdr += len(content).to_bytes(2, "big")
            body = bytes(content)
        return (hdr + body).hex()

    def up_next(a9, up_t, a11):                 # MIB upload next: ONU2-G a9 (2) a10 SysUpTime (4) a11 (2)
        return frame(0x2e, 0x0a, 2, 0, (257).to_bytes(2, "big") + b"\x00\x00" + (0x00e0).to_bytes(2, "big") +
                     a9.to_bytes(2, "big") + up_t.to_bytes(4, "big") + a11.to_bytes(2, "big"))

    def get257(up_t):                           # Get ONU2-G a10
        return frame(0x29, 0x0a, 257, 0, b"\x00" + (0x0040).to_bytes(2, "big") + up_t.to_bytes(4, "big"))

    def get_pm(iet, cnt):                       # Get Ethernet PMHD (24) a1 interval end time (1) + a3 a counter (4)
        return frame(0x29, 0x0a, 24, 1, b"\x00" + (0xa000).to_bytes(2, "big") + bytes([iet]) + cnt.to_bytes(4, "big"))

    def up_ext(up_t):                           # extended upload next: ONU-G (256) a1 + ONU2-G (257) a10, two records
        return frame(0x2e, 0x0b, 2, 0, (256).to_bytes(2, "big") + b"\x00\x00\x80\x00" + b"HWTC" +
                     (257).to_bytes(2, "big") + b"\x00\x00\x00\x40" + up_t.to_bytes(4, "big"))

    def rows_of(reps):
        return answer_rows([{"k": i, "req": ("4e0a00020000" if r[:2] == "2e" else "490a%s" % r[4:12]), "result": "00",
                             "reply": r} for i, r in enumerate(reps)])
    base = [up_next(8, 1000, 3), get257(1000), get_pm(0, 7)]
    va, upa = rows_of(base)
    expect("volatile: the inputs differ raw (SysUpTime / interval end time changed)",
           hashlib.sha1(up_next(8, 2000, 3).encode()).hexdigest() != hashlib.sha1(base[0].encode()).hexdigest(), True)
    vb, upb = rows_of([up_next(8, 2000, 3), get257(77777), get_pm(5, 7)])
    expect("volatile: SysUpTime (upload + Get) and a PM interval end time moved -> SAME",
           (va == vb, classify(SELF_SESSION, (gold[0], vb, set(upb)), (gold[0], va, set(upa)), [])[0]), (True, "SAME"))
    vc, upc = rows_of([up_next(9, 1000, 3), get257(1000), get_pm(0, 7)])
    expect("volatile: ONU2-G a9 changed in the same upload frame -> UNEXPECTED", (va != vc, classify(
        SELF_SESSION, (gold[0], vc, set(upc)), (gold[0], va, set(upa)), [])[0]), (True, "UNEXPECTED"))
    vd, upd = rows_of([up_next(8, 1000, 4), get257(1000), get_pm(0, 7)])
    expect("volatile: ONU2-G a11 (after SysUpTime) changed -> UNEXPECTED", classify(
        SELF_SESSION, (gold[0], vd, set(upd)), (gold[0], va, set(upa)), [])[0], "UNEXPECTED")
    ve, upe = rows_of([up_next(8, 1000, 3), get257(1000), get_pm(0, 8)])
    expect("volatile: a PM counter changed -> UNEXPECTED", classify(
        SELF_SESSION, (gold[0], ve, set(upe)), (gold[0], va, set(upa)), [])[0], "UNEXPECTED")
    x1, ux1 = rows_of([up_ext(1)])
    x2, ux2 = rows_of([up_ext(2)])
    expect("volatile: extended upload, both records seen, SysUpTime in the 2nd normalised", (ux1, x1 == x2), (["256:0", "257:0"], True))
    expect("volatile: an answer with nothing volatile hashes as before (the pinned goldens stay valid)",
           rows_of([base[0][:12] + "00" * 32])[0][0][3] == hashlib.sha1((base[0][:12] + "00" * 32).encode()).hexdigest()[:12], True)
    # 8c. the Service Map axis (W995): order and volatile members are not differences; a moved map is, unless a row declares
    #     it with `map` assertions the build meets
    sm = g["service_map"]
    svcs = sm.get("services") or []
    expect("map: the golden's map has services to mutate", len(svcs) >= 2 and any(x.get("us") for x in svcs), True)

    def mview(mut):
        m = copy.deepcopy(g)
        mut(m["service_map"])
        return m
    m = mview(lambda d: d.__setitem__("services", list(reversed(d["services"]))))
    expect("map: services reordered -> SAME", run1(view(m), [], m), "SAME")
    m = mview(lambda d: d.update(compiled_ms=1, mib_gen=99, pid=4242, updated_s=777))
    expect("map: compiled_ms / mib_gen / the header (pid, updated_s) moved -> SAME", run1(view(m), [], m), "SAME")
    s0 = svcs[0]["id"]
    flip = {"yes": "no", "no": "yes"}.get(svcs[0].get("delivered"), "yes")
    m_flip = mview(lambda d: d["services"][0].__setitem__("delivered", flip))
    expect("map: a service's delivered flipped, undeclared -> UNEXPECTED", run1(view(m_flip), [], m_flip), "UNEXPECTED")
    ki = next(i for i, x in enumerate(svcs) if x.get("us"))
    m = mview(lambda d: d["services"][ki]["us"].pop())
    expect("map: an upstream VID dropped, undeclared -> UNEXPECTED", run1(view(m), [], m), "UNEXPECTED")
    m = mview(lambda d: d.__setitem__("services", d["services"][1:]))
    expect("map: a service gone, undeclared -> UNEXPECTED", run1(view(m), [], m), "UNEXPECTED")
    m = copy.deepcopy(g)
    m["service_map"] = None
    expect("map: the build wrote no map -> UNEXPECTED", run1(view(m), [], m), "UNEXPECTED")
    rowm = {"rule": "TM", "sessions": [SELF_SESSION], "axes": ["service_map"], "label": None, "why": "selftest",
            "map": [{"path": "services[id=%s].delivered" % s0, "is": flip}]}
    expect("map: flip declared, its assertion met -> DIFFERS-AS-INTENDED", run1(view(m_flip), [rowm], m_flip),
           "DIFFERS-AS-INTENDED")
    expect("map: flip declared, the build unchanged (assertion unmet) -> SAME", run1(view(g), [rowm], g), "SAME")
    rowm_bad = dict(rowm, map=[{"path": "services[id=%s].delivered" % s0, "is": "unknown-x"}])
    expect("map: flip declared with another value -> UNEXPECTED", run1(view(m_flip), [rowm_bad], m_flip), "UNEXPECTED")
    rowm_none = dict(rowm, map=[{"path": "services[id=no:such].delivered", "is": flip}])
    expect("map: an assertion selecting no service -> UNEXPECTED", run1(view(m_flip), [rowm_none], m_flip), "UNEXPECTED")
    m2 = copy.deepcopy(m_flip)
    m2["tconts"]["0"]["alloc"] = "999"
    expect("map: map declared, tconts moved too -> UNEXPECTED", run1(view(m2), [rowm], m2), "UNEXPECTED")
    expect("map: an api change under a map-only row -> UNEXPECTED", run1(view(dict(m_flip, api=dict(
        m_flip["api"], **{sorted(m_flip["api"])[0]: "ffffffff"}))), [rowm], m_flip), "UNEXPECTED")
    # 8d. W1000 (W991 G14): the UNCALIBRATED mark - a snapshot-fed value equal to a recorded recipe write is marked; the same
    #     Create printed by the recording (a W996 trace: TEXT), a snapshot value the recipe did not write, a write outside the
    #     session's window and a pointer fed null are not
    def cframe(src, a3=b"\x0b", a4=b"\x0e\x01", seq=10, what="attr %d x: snapshot"):
        fr = bytes(8) + bytes([0, 1]) + a3 + a4 + bytes(28)          # ME 47 Create: a1 (2) a2 (1)... laid out as offsets below
        return {"act": 4, "cls": 47, "inst": 0x101, "rec_seq": seq, "frame": fr,
                "parts": [{"off": 10, "len": 1, "src": src, "what": what % 3}, {"off": 11, "len": 2, "src": src, "what": what % 4}]}
    runs = [{"start_s": 100, "end_s": 120, "writes": [{"request": "meads 47 257 3 0b"}, {"request": "meads 47 257 4 0e 01"},
                                                      {"request": "rmr (40 bytes)"}]}]
    u = CR.uncalibrated([cframe("SNAP")], [], [], runs, 50, None)
    expect("uncal: snapshot value == the recipe's write -> marked (47:0x101 a3, a4)",
           sorted((x["class"], x["inst"], x["attr"]) for x in u["marks"]), [(47, 0x101, 3), (47, 0x101, 4)])
    expect("uncal: an rmr write is counted as unattributed", u["unattributed"]["rmr"], 1)
    expect("uncal: STALE is snapshot-fed too -> marked", len(CR.uncalibrated([cframe("STALE")], [], [], runs, 50)["marks"]), 2)
    expect("uncal: a W996 recording (Create body TEXT) -> no mark", CR.uncalibrated(
        [cframe("TEXT", what="attr %d x: the recorded Create body")], [], [], runs, 50)["marks"], [])
    expect("uncal: snapshot value != the recipe's write -> no mark", CR.uncalibrated(
        [cframe("SNAP", a3=b"\x01", a4=b"\x01\x01")], [], [], runs, 50)["marks"], [])
    expect("uncal: no recorded recipe write -> no mark", CR.uncalibrated([cframe("SNAP")], [], [], [], 50)["marks"], [])
    expect("uncal: the write's run predates the session's MIB reset -> no mark",
           CR.uncalibrated([cframe("SNAP")], [], [], runs, 150)["marks"], [])
    expect("uncal: the write's run is after the next MIB reset -> no mark",
           CR.uncalibrated([cframe("SNAP")], [], [], runs, 50, 90)["marks"], [])
    expect("uncal: a pointer unset_stale_creates fed null -> only the other attribute",
           [x["attr"] for x in CR.uncalibrated([cframe("STALE")], [{"seq": 10, "unset": ["attr 4 x: snapshot"]}], [], runs,
                                               50)["marks"]], [3])
    mk = u["marks"]
    smap = {"router_point": {"class": 329, "inst": 0x0e01}, "lan": {"bridge": 257, "port": 257, "rule": "R1"},
            "services": [{"id": "bp:0x1102", "bridge": 257, "ani": {"class": 130, "inst": 0x1102, "me47": 0x1102}},
                         {"id": "bp:0x0101", "bridge": 9, "ani": {"class": 11, "inst": 0x0101, "me47": 0x0101}}],
            "conflicts": [{"rule": "R5", "text": "the router point's bridge 0x0101 lacks VID 400"}, {"rule": "R2", "text": "x"}]}
    expect("uncal: in the map - the router point (the TP the marked a4 selects), lan.port, the service of 47:0x101, the conflict",
           CR.uncalibrated_in_map(smap, mk), ["conflicts[0]", "lan.port", "router_point", "services[id=bp:0x0101].ani"])
    expect("uncal: in the map - no marks -> nothing", CR.uncalibrated_in_map(smap, []), [])
    ul, pre = uncal_lines({"uncalibrated": dict(u, in_map=CR.uncalibrated_in_map(smap, mk))})
    expect("uncal: the gate prints the mark", bool(ul) and ul[0].startswith("UNCALIBRATED 47:0x0101 a3/a4"), True)
    expect("uncal: a difference under a marked map member is tagged",
           tag_uncal(["  .services.bp:0x0101.ani.inst: build 1 golden 2", "  .services.bp:0x1102.us: build 1 golden 2",
                      "  .lan.port: build 1 golden 2"], pre),
           ["  .services.bp:0x0101.ani.inst: build 1 golden 2 [UNCALIBRATED]", "  .services.bp:0x1102.us: build 1 golden 2",
            "  .lan.port: build 1 golden 2 [UNCALIBRATED]"])
    expect("uncal: a run without the mark prints nothing", uncal_lines({"uncalibrated": {"marks": []}}), ([], []))
    # W1126 (W1121's side finding): a value the report masked and the encoder substituted (SUBST) is marked `masked`, the OLT-G
    #     vendor id patch_olt_vendor restored is not, a TEXT value is not; the gate prints the kind on its own line
    def mframe(cls, inst, srcs, seq=30, act=4):
        return {"act": act, "cls": cls, "inst": inst, "rec_seq": seq, "frame": bytes(48),
                "parts": [{"off": 8 + k, "len": 1, "src": s_, "what": "attr %d x: recorded [masked: personal, no consent]" % (k + 1)}
                          for k, s_ in enumerate(srcs)]}
    mm_ = CR.masked_marks([mframe(78, 0x101, ["SUBST"] * 5), mframe(84, 1, ["TEXT", "TEXT"]),
                           mframe(131, 0, ["SUBST", "SUBST"], seq=31, act=8)], [{"seq": 31, "vendor": "HWTC"}])
    expect("uncal: masked - a masked ME 78 Create body: five marks of kind masked; TEXT none; the restored OLT-G vendor id none",
           sorted((x["class"], x["attr"], x["kind"]) for x in mm_),
           [(78, 1, "masked"), (78, 2, "masked"), (78, 3, "masked"), (78, 4, "masked"), (78, 5, "masked"), (131, 2, "masked")])
    ulm, _ = uncal_lines({"uncalibrated": {"marks": [dict(x, kind="recipe") for x in mk] + mm_}})
    expect("uncal: masked - the gate prints the recipe line and the masked line apart",
           (len(ulm), ulm[0].startswith("UNCALIBRATED 47:0x0101 a3/a4: fed from"),
            ulm[1].startswith("UNCALIBRATED 78:0x0101 a1/a2/a3/a4/a5, 131:0x0000 a2: masked in the report")), (2, True, True))
    # 9. BROKEN: the runner could not run it / the golden is incomplete
    expect("runner NOT RUN -> BROKEN", classify(SELF_SESSION, ValueError("NOT RUN: x"), gold, [])[0], "BROKEN")
    expect("golden without answers -> BROKEN", classify(SELF_SESSION, view(g), ValueError("no answer golden"), [])[0], "BROKEN")
    m = copy.deepcopy(g)
    m["vlan_hw"]["ext_vlans"][0]["end_seen"] = False                  # a set read without its end bit (frame_walk: BROKEN)
    c, _l = walk_rows(m, [row])
    expect("frame walk cannot read the state -> BROKEN", c, "BROKEN")
    # 9b. W1095: the serial control and the runner's derivation of the maker code (corpus_run.serial_of / serial_fixture)
    sr = {"code": "HWTC", "where": "uci", "factory_code": "HWTC"}
    pr = {"maker_code": "HWTC", "stack": "huawei"}
    expect("serial: omcid read the fed code -> no finding", serial_control({"run": {"serial": sr}, "persona": pr}), None)
    expect("serial: a run before W1095 (no record) -> BROKEN", bool(serial_control({"run": {}, "persona": pr})), True)
    expect("serial: omcid read no code (mutant no-serial) -> BROKEN",
           bool(serial_control({"run": {"serial": sr}, "persona": dict(pr, maker_code=None)})), True)
    expect("serial: omcid read another code -> BROKEN",
           bool(serial_control({"run": {"serial": sr}, "persona": dict(pr, maker_code="PTIN")})), True)
    expect("serial: no persona in omcid.json -> BROKEN", bool(serial_control({"run": {"serial": sr}, "persona": None})), True)
    expect("serial: a session without a code needs no persona",
           serial_control({"run": {"serial": dict(sr, code=None)}, "persona": None}), None)
    for name, txt, want in (
            ("uci nSerial, gSerial other maker -> uci", "gSerial=HWTC<tester>\nnSerial=ALCL<tester>\n"
             "gpon.onu.nSerial='ALCL<tester>'\n", ("ALCL", "uci", "HWTC")),
            ("env nSerial only -> env", "gSerial=HWTC********\nnSerial=PTIN********\n", ("PTIN", "env", "HWTC")),
            ("same code as gSerial -> uci", "gSerial=HWTC<tester>\ngpon.onu.nSerial='HWTC<tester>'\n", ("HWTC", "uci", "HWTC")),
            ("gSerial only -> gserial", "gSerial=HWTC<tester>\n", ("HWTC", "gserial", "HWTC")),
            ("gSerial masked whole -> no code", "gSerial=<vendor-sn>\n", (None, None, None)),
            ("no serial -> no code", "", (None, None, None))):
        r = CR.serial_of(txt)
        expect("serial_of: " + name, (r["code"], r["where"], r["factory_code"]), want)
    u, e = CR.serial_fixture(CR.serial_of("gSerial=HWTC<tester>\ngpon.onu.nSerial='HWTC<tester>'\n"))
    expect("serial_fixture: uci nSerial -> it + a different gSerial",
           (u, e), ({"nSerial": "HWTC" + CR.SERIAL_HEX_IN_USE}, {"gSerial": "HWTC" + CR.SERIAL_HEX_FACTORY}))
    u, e = CR.serial_fixture(CR.serial_of("gSerial=HWTC<tester>\n"))
    expect("serial_fixture: gSerial only -> gSerial = the serial in use", (u, e), ({}, {"gSerial": "HWTC" + CR.SERIAL_HEX_IN_USE}))
    try:
        CR.serial_fixture(CR.serial_of("nSerial=PTIN\n"), ["... PTIN%s ..." % CR.SERIAL_HEX_IN_USE.lower()])
        got = "accepted"
    except CR.Broken:
        got = "refused"
    expect("serial_fixture: a synthetic value found in the session's own files -> refused", got, "refused")
    # 10. the declarations: refusals, then the CLI's exit codes on a synthetic run directory
    rc = cli_selftest(a, corpus, g, expect)
    # 11. a killed gate leaves no runner (W991 §0): a spawn_tied chain dies with its top; plain Popen (the control) does not
    expect("kill: SIGKILL of the top of a spawn_tied chain ends its grandchild", kill_chain(True), True)
    expect("kill: control - the same chain on plain Popen leaves it running", kill_chain(False), False)
    print("corpus_gate selftest: %s (%d check(s) failed)" % ("PASS" if not fails and rc == 0 else "FAIL", len(fails)))
    return 0 if not fails and rc == 0 else 1


def kill_chain(tied):
    """top (python) -> middle (python, started like corpus_run by the gate) -> a `sleep` (started like a worker); SIGKILL the
    top; -> True when the sleep is gone within 5 s (the sleep is killed here either way)"""
    import signal
    mid = ("import subprocess, sys, time\nsys.path.insert(0, %r)\nimport importlib.util as u\n"
           "s = u.spec_from_file_location('cr', %r); m = u.module_from_spec(s); s.loader.exec_module(m)\n"
           "p = (m.spawn_tied if %r else subprocess.Popen)(['sleep', '60'])\nprint(p.pid, flush=True)\np.wait()\n"
           % (HERE, RUNNER, tied))
    top = ("import subprocess, sys, time\nimport importlib.util as u\n"
           "s = u.spec_from_file_location('cr', %r); m = u.module_from_spec(s); s.loader.exec_module(m)\n"
           "p = (m.spawn_tied if %r else subprocess.Popen)([sys.executable, '-c', %r], stdout=sys.stdout)\np.wait()\n"
           % (RUNNER, tied, mid))
    pr = subprocess.Popen([sys.executable, "-c", top], stdout=subprocess.PIPE, text=True)
    pid = int(pr.stdout.readline().split()[0])
    pr.kill()
    pr.wait()
    gone = False
    for _ in range(50):
        try:
            os.kill(pid, 0)
            with open("/proc/%d/stat" % pid) as f:
                if f.read().split(")")[-1].split()[0] == "Z":
                    gone = True
                    break
        except (ProcessLookupError, FileNotFoundError):
            gone = True
            break
        time.sleep(0.1)
    if not gone:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return gone


def quiet_main(argv):
    """main() with stdout / stderr discarded -> its exit code"""
    so, se = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = open(os.devnull, "w")
    try:
        return main(argv)
    except SystemExit as e:
        return e.code
    finally:
        sys.stdout.close()
        sys.stdout, sys.stderr = so, se


def cli_selftest(a, corpus, g, expect):
    """a synthetic corpus (2 tester goldens + 1 fake household golden, synthetic answers) through main(): exit codes"""
    tmp = tempfile.mkdtemp(prefix="corpus_gate_st.")
    try:
        gd, hd, ad, md, out = (os.path.join(tmp, x) for x in ("goldens", "household", "answers", "maps", "run"))
        for d in (gd, hd, ad, md, os.path.join(hd, "answers"), os.path.join(hd, "service_maps"), out):
            os.makedirs(d)
        names = [SELF_SESSION, "2026-10-23_r660_wacke_veip"]
        sess = {n: jload(corpus.golden[n]) for n in names if n in corpus.golden}
        h = copy.deepcopy(sess[SELF_SESSION])
        h["session"] = "household:selftest"
        sess["household:selftest"] = h
        reps = [{"k": 0, "req": "4e0a00020000", "result": "00", "reply": "2e0a0002000000000100000000"},
                {"k": 1, "req": "480a00ab0101", "result": "00", "reply": "280a00ab010100"}]
        for n, x in sess.items():
            hh = n.startswith("household:")
            json.dump(x, open(os.path.join(hd if hh else gd, CR.safe(n) + ".json"), "w"))
            rows, up = answer_rows(reps)
            json.dump({"session": n, "answers": rows, "upload": up},
                      open(os.path.join(os.path.join(hd, "answers") if hh else ad, CR.safe(n) + ".json"), "w"))
            x["service_map"] = copy.deepcopy(g["service_map"])
            json.dump({"session": n, "service_map": x["service_map"]},
                      open(os.path.join(os.path.join(hd, "service_maps") if hh else md, CR.safe(n) + ".json"), "w"))
            os.makedirs(os.path.join(out, "work", CR.safe(n)))
            # (W1095: the runner's serial record; HWTC + omcid's matching persona, the control's passing case)
            x["run"] = dict(x.get("run") or {}, serial={"code": "HWTC", "where": "uci", "factory_code": "HWTC", "own": False,
                                                       "placed": ["env:gSerial", "uci:nSerial"]})
            x["persona"] = {"v": 2, "name": None, "accept": "default", "by": "none", "stack": "huawei", "stack_by": "serial",
                            "maker_code": "HWTC"}
            json.dump(dict(x, verdict="RUN"), open(os.path.join(out, CR.safe(n) + ".json"), "w"))
            json.dump({"replies": reps}, open(os.path.join(out, "work", CR.safe(n), "worker.json"), "w"))
        ch = os.path.join(tmp, "changes.json")
        base = ["classify", "--out", out, "--goldens", gd, "--answers", ad, "--household-goldens", hd, "--changes", ch,
                "--repo", a.repo, "--service-maps", md]

        def rc_of(changes, mutate=None):
            json.dump({"format": 1, "changes": changes}, open(ch, "w"))
            if mutate:
                mutate()
            return quiet_main(base)
        lab = {"up": [{"lan": 0, "frame": "vid 12", "reaches": [319]}]}
        ok_row = {"rule": "T", "sessions": [SELF_SESSION], "axes": ["api"], "label": lab, "why": "selftest"}
        expect("cli: clean synthetic run -> rc 0", rc_of([]), 0)
        expect("cli: a declaration naming the household -> rc 3 (refused)",
               rc_of([dict(ok_row, sessions=["household:selftest"])]), 3)
        expect("cli: a declaration naming household:<absent> -> rc 3", rc_of([dict(ok_row, sessions=["household:other"])]), 3)
        expect("cli: a declaration with a pattern -> rc 3", rc_of([dict(ok_row, sessions=["2026-10-28_r660_meo.*"])]), 3)
        expect("cli: a declaration without a label -> rc 3", rc_of([dict(ok_row, label={})]), 3)
        expect("cli: a declaration for an unknown session -> rc 3", rc_of([dict(ok_row, sessions=["no_such_session"])]), 3)
        expect("cli: axis upload_extra -> rc 3", rc_of([dict(ok_row, axes=["upload_extra"])]), 3)
        expect("cli: an unused declaration -> rc 0", rc_of([ok_row]), 0)

        def no_serial():          # W1095: the runner fed HWTC, omcid read none (the --mutant no-serial run's persona)
            p = os.path.join(out, CR.safe(SELF_SESSION) + ".json")
            x = jload(p)
            x["persona"]["maker_code"], x["persona"]["stack"] = None, None
            json.dump(x, open(p, "w"))
        expect("cli: omcid never read the session's maker code -> rc 2 (BROKEN)", rc_of([], no_serial), 2)
        p0 = os.path.join(out, CR.safe(SELF_SESSION) + ".json")
        x0 = jload(p0)
        x0["persona"]["maker_code"], x0["persona"]["stack"] = "HWTC", "huawei"
        json.dump(x0, open(p0, "w"))
        expect("cli: the serial restored -> rc 0", rc_of([]), 0)

        def hh_diff():
            p = os.path.join(out, "household_selftest.json")
            x = jload(p)
            x["api"][sorted(x["api"])[0]] = "ffffffff"
            json.dump(x, open(p, "w"))
        expect("cli: the household differs -> rc 1", rc_of([], hh_diff), 1)

        def broken():
            p = os.path.join(out, CR.safe(names[1]) + ".json")
            x = jload(p)
            x["verdict"] = "BROKEN PROBE: selftest"
            json.dump(x, open(p, "w"))
        expect("cli: a session the runner could not run -> rc 2", rc_of([], broken), 2)
        def unbreak():                            # every end state back to its golden (the mutants above persist)
            for n, x in sess.items():
                json.dump(dict(x, verdict="RUN"), open(os.path.join(out, CR.safe(n) + ".json"), "w"))
        expect("cli: every end state restored -> rc 0", rc_of([], unbreak), 0)
        s0 = g["service_map"]["services"][0]["id"]
        mrow = {"rule": "TM", "sessions": [SELF_SESSION], "axes": ["service_map"], "why": "selftest",
                "map": [{"path": "services[id=%s].delivered" % s0, "is": "yes"}]}
        expect("cli: a map-only declaration without a label -> rc 0", rc_of([mrow]), 0)
        expect("cli: axis service_map without `map` -> rc 3", rc_of([{k: v for k, v in mrow.items() if k != "map"}]), 3)
        expect("cli: `map` without the axis service_map -> rc 3", rc_of([dict(ok_row, map=mrow["map"])]), 3)
        expect("cli: a map assertion that does not parse -> rc 3", rc_of([dict(mrow, map=[{"path": "services[]", "is": 1}])]), 3)
        expect("cli: a map assertion with two predicates -> rc 3",
               rc_of([dict(mrow, map=[{"path": "local", "is": 1, "absent": True}])]), 3)
        expect("cli: a map row with another axis and no label -> rc 3", rc_of([dict(mrow, axes=["service_map", "api"])]), 3)

        def hh_map():
            p = os.path.join(out, "household_selftest.json")
            x = jload(p)
            x["service_map"]["services"][0]["delivered"] = "moved"
            json.dump(x, open(p, "w"))
        expect("cli: the household's Service Map moved -> rc 1", rc_of([], hh_map), 1)

        expect("cli: restored -> rc 0", rc_of([], unbreak), 0)
        # W1000: a marked run keeps its class (the mark is not an axis) and the verdicts carry it; a clean run carries none
        def marked():
            p = os.path.join(out, CR.safe(SELF_SESSION) + ".json")
            x = jload(p)
            x["uncalibrated"] = {"marks": [{"class": 47, "inst": 257, "attr": 4, "seq": 1, "fed": "0e01", "recipe_wrote": "0e01",
                                            "run_start": 1}], "in_map": ["lan.port"]}
            json.dump(x, open(p, "w"))
        jv = os.path.join(tmp, "verdicts.json")
        base += ["--json", jv]
        expect("cli: an UNCALIBRATED session, otherwise SAME -> rc 0", rc_of([], marked), 0)
        vr = {r["session"]: r for r in jload(jv)}
        expect("cli: ... its verdict row carries the mark and the line, the class stays SAME",
               (vr[SELF_SESSION]["class"], len(vr[SELF_SESSION]["uncalibrated"]),
                vr[SELF_SESSION]["lines"][0].startswith("UNCALIBRATED 47:0x0101 a4")), ("SAME", 1, True))
        expect("cli: ... and a clean session carries none", vr[names[1]]["uncalibrated"], [])
        del base[-2:]
        expect("cli: restored -> rc 0", rc_of([], unbreak), 0)

        def no_map_golden():
            os.rename(os.path.join(md, CR.safe(SELF_SESSION) + ".json"), os.path.join(tmp, "moved_map.json"))
        expect("cli: a session without a service-map golden -> rc 2", rc_of([], no_map_golden), 2)
        os.rename(os.path.join(tmp, "moved_map.json"), os.path.join(md, CR.safe(SELF_SESSION) + ".json"))
        # the run's parent given where the run directory is wanted: a usage error naming it (W991 §0), never 3x BROKEN
        par = os.path.join(tmp, "par")
        os.makedirs(os.path.join(par, "trees"))
        shutil.copytree(out, os.path.join(par, "run"))
        pbase = [x if x != out else par for x in base]
        expect("cli: classify --out <the run's parent> -> rc 3 (usage)", quiet_main(pbase), 3)
        msg = run_dir_problem(par) or ""
        expect("cli: ... and the message names the run directory", os.path.join(par, "run") in msg, True)
        expect("cli: pin-service-maps without --why -> rc 3", quiet_main(["pin-service-maps"] + base[1:]), 3)
        expect("cli: classify without --out -> rc 3", quiet_main(["classify"]), 3)
        expect("cli: an unknown subcommand -> rc 3", quiet_main(["frobnicate"]), 3)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("cmd", choices=("run", "classify", "pin-answers", "pin-service-maps", "selftest"))
    ap.add_argument("sessions", nargs="*")
    ap.add_argument("--repo", default=REPO_DEFAULT)
    ap.add_argument("--out", default=None)
    ap.add_argument("--trees", default=None)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--recipe", choices=("auto", "live", "recorded", "off"), default="auto",
                    help="passed to corpus_run run (auto = the mode the goldens were made with; Part 1 runs `off`, W970 Part 1 (c))")
    ap.add_argument("--changes", default=os.path.join(HERE, "corpus_changes.json"))
    ap.add_argument("--goldens", default=os.path.join(HERE, "goldens"))
    ap.add_argument("--answers", default=os.path.join(HERE, "answers"))
    ap.add_argument("--service-maps", default=os.path.join(HERE, "service_maps"))
    ap.add_argument("--why", default="", help="pin-service-maps: the reason the maps are pinned (stored in each golden)")
    ap.add_argument("--household-goldens", default=HOUSEHOLD_DEFAULT)
    ap.add_argument("--json", default="")
    ap.add_argument("--show", type=int, default=6)

    def usage_error(msg):
        ap.print_usage(sys.stderr)
        print("corpus_gate: %s" % msg, file=sys.stderr)
        sys.exit(3)
    ap.error = usage_error
    a = ap.parse_intermixed_args(argv)
    for k in ("out", "trees", "goldens", "answers", "service_maps", "household_goldens", "changes"):
        if getattr(a, k):
            setattr(a, k, os.path.abspath(getattr(a, k)))
    corpus = Corpus(a.goldens, a.answers, a.household_goldens, a.service_maps)
    if not corpus.golden:
        print("corpus_gate: BROKEN PROBE: no golden in %s" % a.goldens)
        return 2
    unknown = [s for s in a.sessions if s not in corpus.golden]
    if unknown:
        ap.error("no golden for session(s) %s" % ", ".join(unknown))
    try:
        if a.cmd == "selftest":
            return selftest(a, corpus)
        if not a.out:
            ap.error("--out DIR is required for %s" % a.cmd)
        if a.cmd in ("classify", "pin-answers", "pin-service-maps"):
            prob = run_dir_problem(a.out)
            if prob:
                ap.error(prob)
        if a.cmd == "pin-answers":
            return cmd_pin(a, corpus)
        if a.cmd == "pin-service-maps":
            return cmd_pin_maps(a, corpus)
        if a.cmd == "run":
            load_changes(a.changes, corpus, a.repo)           # refuse a bad declarations file before a 30-minute run
            return cmd_run(a, corpus)
        return cmd_classify(a, corpus)
    except Refused as e:
        print("corpus_gate: REFUSED: %s" % e, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
