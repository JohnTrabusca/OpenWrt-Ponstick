#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""bcmlog2rec.py - an OEM ONT's OWN omcid debug syslog (Broadcom CMS omcid, as MEO's Altice Labs gateways run it: the FGW5 /
GR241, the FGW6 / GR141) -> what the OLT asked and what the OEM ONT answered, for the persona work (TASKS #687, #734) and for a
replay of the OLT's provisioning into OUR omcid (corpus_run.py, like pcap2rec.py's output). W1185 follow-up, 2026-11-09.

    bcmlog2rec.py LOG OUTDIR [--session N]     writes OUTDIR/oem_session.json and OUTDIR/run-omci_trace.txt, prints a summary
    bcmlog2rec.py --selftest                   a synthetic log through every rule, plus its mutants (< 1 s)

THE INPUT: the gateway's syslog with omcid's debug on (`<pri>Mon dd hh:mm:ss syslog: omcid:<uptime>:<func>:<line>:<text>`, the
message's further lines without the prefix). Only records of the `syslog` tag whose first line is omcid's are read; a prefix-less line
continues the record above it (another CMS daemon's - `ssk:` - continuation lines are its own). A SESSION is one omcid run: a new
one starts where omcid's uptime goes back (a reboot). Blank lines are ignored.

WHAT omcid PRINTS, AND WHAT THIS TOOL TAKES FROM IT (all DATA unless named):
  a request       `Message type`, `Managed entity class / instance / attribute mask`, `Sequence number` (= the TCI) - for a MIB
                  upload next its 2-byte command number is the field printed as the attribute mask
  an answer       Get and MIB upload next: `attrNbr N: name X, msgIndex M, attrSize S, mask ..` + `value: ..` - M is the value's
                  offset in the answer's 32 content bytes, S its size; an attribute omcid printed with no value ("Object id .. is
                  too big") is not in that answer (the MIB upload's next fragment carries it). MIB upload: `Copying <ME name>/<k>
                  in entry E (oid O, currCount C)` = the upload's table, C after the last entry = its command count. Upload next:
                  `MIB Upload: count <c>, instIndex <E>, frag <f>` names the table entry it answers
  its own notes   a line naming what it did instead ("Message Type 'Set' is not supported", "Promiscuous mode: Unknown ME class",
                  "Default handler mib_data_snc_update", an error) goes to the request's `oem.notes` (the worker's to the request it runs)
  THE PAIRING     omcid closes every request with `DONE Sequence number: <n>`. An answer (its value lines, its upload-next entry, its
                  notes) is kept for a request ONLY when the DONE that closes it names that request's sequence number: syslog loses
                  lines, and a lost header puts the NEXT request's answer under the previous header (W1201 §4: the OLT-G Gets 323 /
                  324 - 323's header, then 324's TimeInfo print and "DONE 324"). An answer closed by another number, or never closed
                  (its DONE lost), or holding two answers (a second `MIB Upload: count` / `Get ME` line under one header - the gateway's
                  log of 104 / 106), is dropped - the request's answer is unknown, `oem.answer_lost` says why, `left_out` lists it;
                  a dropped upload-next answer fills no upload-table entry. A note printed after the DONE (another thread's: the
                  PM poller's lock errors) belongs to no request.
                  The early ACK is taken only when it names the request's own sequence number
  the OLT's values a Create / Set is ACKED at once ("Send ACK for seq_num<n>") and run later by omcid's worker, which prints
                  `meClass<c>` `meInst<i>` and per attribute `name *X* : attrNbr N/n, attrSize S, type T ..` + `curr: .., new: ..`
                  (numbers in decimal, octet strings in hex): paired to the request in arrival order by (type, class, instance)
WHAT IT CANNOT HAVE (each marked, never invented): the RESULT code of any answer (omcid never prints it: `result` null); the
INSTANCE id of an uploaded ME (only its ordinal `k`: the entry's `inst` null) and its CLASS number - the ME's name is mapped by
NAME_CLASS below (G.988 names; the two Nokia/ALU vendor MEs by the FGW6's upload: INFERENCE, marked `class_src`); an octet
string's bytes past its first NUL and any byte omcid's %s printed as a non-ASCII byte (the log arrives with them replaced: 0xFD /
U+FFFD) - such bytes are `??` in a value's hex; a Get Next's / a Synchronize Time's / a Get All Alarms' request content (not
printed: those records are left out of the replay and listed).

OUTPUT
  oem_session.json   {"source", "sessions": [summary per session], "session": the chosen one: {"requests": [{seq, tci, t, type,
                     class, inst, mask, content (hex or null), acked_early, response_ms, oem: {kind, attrs {n: {name, size, offset,
                     value}}, ..}}], "mib_upload": {"count", "entries": [{entry, name, class, class_src, ordinal, attrs}]}, "left_out"}}
  run-omci_trace.txt the session's requests as omci_trace RAW records (src/trace/rec_parse.c raw_line: "seq clock_s down 48 0x00
                     <hex96>"; baseline, TCI = the sequence number, MIC zero) - every request whose content is fully known: what
                     corpus_run.py replays into our omcid (pcap2rec.py's form; the OEM's answers are NOT in it - they are in the
                     JSON, with their unknown bytes, for a comparison that skips what the log could not show)
The output carries the line's identity as the gateway printed it (its serial, MAC, the OLT's values): PERSONAL DATA - write it beside
the log in the git-ignored stash (firmware_stash/<vendor>/captures/derived/...), never in the repository (D12).
Exit: 0 written · 1 the log holds no omcid request (nothing written) · 2 usage. Selftest 0 / 1.
LIMITS: built on ONE gateway's log format (omcid's debug of a Broadcom CMS build, the MEO GR241's, 2026-11-09): another build may print
otherwise - a request block this tool cannot close is counted in `left_out`; the worker's values are paired by (type, class, instance)
in order, so two identical pending Creates are paired in arrival order (as the worker runs them); a value line omcid printed for an
attribute is trusted for its declared size (a numeric value wider than its size is refused: `left_out`)."""
import json, os, re, struct, sys

sys.dont_write_bytecode = True

MT = {"Create": 4, "Delete": 6, "Set": 8, "Get": 9, "Get All Alarms": 11, "Get All Alarms Next": 12, "MIB Upload": 13,
      "MIB Upload Next": 14, "MIB Reset": 15, "Test": 18, "Start Software Download": 19, "Download Section": 20,
      "End Software Download": 21, "Activate Software": 22, "Commit Software": 23, "Synchronize Time": 24, "Reboot": 25,
      "Get Next": 26, "Get Current Data": 28, "Set Table": 29}
WORKER_MT = {"CREATE": "Create", "SET": "Set", "DELETE": "Delete", "SETTABLE": "Set Table"}
# omcid's ME names (its MDM) -> G.988 class numbers; the two ALU MEs by the FGW6's upload (the same maker's gateway: INFERENCE)
NAME_CLASS = {"ONT Data": 2, "Cardholder": 5, "Circuit Pack": 6, "Software Image": 7, "PPTP Ethernet UNI": 11,
              "PPTP Video UNI": 82, "PPTP Video ANI": 90, "OLT-G": 131, "ONU power shedding": 133, "IP Host Config Data": 134,
              "ONT-G": 256, "ONT2-G": 257, "T-CONT": 262, "ANI-G": 263, "UNI-G": 264, "Priority Queue-G": 277,
              "Traffic Scheduler-G": 278, "Virtual Ethernet Interface Point": 329, "Enhanced Security Control": 332,
              "TR-069 management server": 340, "IPv6 Host Config Data": 347, "HuaweiEnt 350": 350, "HuaweiEnt 367": 367,
              "HuaweiEnt 373": 373, "ALU ONT GENERIC V2": 65296, "ALU UNI SUPPLEMENTAL V2": 65297}
INFERRED = {"ALU ONT GENERIC V2", "ALU UNI SUPPLEMENTAL V2"}
NOT_REPLAYED = {"Get Next", "Synchronize Time", "Get All Alarms", "Get All Alarms Next", "Test", "Download Section",
                "Start Software Download", "End Software Download", "Activate Software", "Commit Software", "Set Table"}

NOTE = re.compile(r"not supported|Promiscuous|Unknown ME|Invalid ME|Default handler|[Ee]rror|[Ff]ail")
SYSLOG = re.compile(r"^<\d+>(\w{3} +\d+ [\d:]+) (\S+?)(?:\[\d+\])?: ?(.*)$")
OMCID = re.compile(r"^omcid:(\d+\.\d+):(\w+):\d+:(.*)$")
OTHER = re.compile(r"^\w+:\d+\.\d+:\w+:\d+:")


def records(lines):
    """the syslog lines -> [(t, func, text)] of omcid's records, each record's continuation lines as further (t, "", text)"""
    out, owner = [], None
    for raw in lines:
        raw = raw.rstrip("\r\n")
        if not raw.strip():
            continue
        m = SYSLOG.match(raw)
        if m:
            if m.group(2) != "syslog":
                continue                     # another daemon's line between two lines of one omcid record (radvd, kernel)
            body = m.group(3)
        else:
            body = raw                       # a log already stripped of its syslog prefix (the selftest, a pasted excerpt)
        if "/sbin/reboot called" in body:
            out.append((None, "REBOOT", body))        # the gateway restarts: the next omcid record is a new session
            owner = None
            continue
        o = OMCID.match(body)
        if o:
            owner = float(o.group(1))
            out.append((owner, o.group(2), o.group(3)))
        elif OTHER.match(body) or (m is None and body.startswith("<")):
            owner = None
        elif owner is not None:
            out.append((owner, "", body))
    return out


JITTER_S = 5.0    # omcid's threads log out of order by milliseconds (DATA: 331.2 then 331.1); only a step back past this is a new run


def sessions(recs):
    """[[(t, func, text)]] per omcid run: a new one after the gateway's `/sbin/reboot called`, or where omcid's uptime goes back
    otherwise (by more than JITTER_S). omcid prints its uptime MODULO 1000 s (DATA: `omcid:469.492:cmsTmr_set:..(at 2470.492)`): a step from past 990 s
    to under 10 s is that wrap, unwrapped here, not a new run"""
    out, cur, last, base = [], [], None, 0.0
    for t, fn, text in recs:
        if fn == "REBOOT":
            if cur:
                out.append(cur)
            cur, last, base = [], None, 0.0
            continue
        u = t + base
        if base and t > 990 and last is not None and last - base < 10:
            u = t + base - 1000.0                     # a line from just before the wrap, logged just after it
        elif last is not None and u < last - JITTER_S:
            if last - base >= 990 and t < 10:
                base += 1000.0
                u = t + base
            else:
                out.append(cur)
                cur, base, u = [], 0.0, t
        cur.append((u, fn, text))
        last = max(last, u) if last is not None and cur[:-1] else u
    if cur:
        out.append(cur)
    return out


VAL_NUM = re.compile(r"^value: (-?\d+)(?: \(0x[0-9A-Fa-f]+\))?$")
VAL_STR = re.compile(r"^value: '(.*)'$", re.S)


def str_bytes(text, size):
    """an octet string as omcid's %s printed it -> [byte or None]*size: the printed bytes (a non-ASCII one - the log arrives with it
    replaced - is unknown), then the NUL that ended the print, then unknown"""
    b = text.encode("latin-1", "replace") if isinstance(text, str) else text
    out = []
    for c in b:
        if len(out) == size:
            break
        out.append(c if 0x20 <= c < 0x7f else None)
    if len(out) < size:
        out.append(0)                        # %s stopped here: this byte is the NUL
    return (out + [None] * size)[:size]


def num_bytes(v, size):
    if v < 0:
        v &= (1 << (8 * size)) - 1
    if v >> (8 * size):
        raise ValueError("value %d does not fit %d byte(s)" % (v, size))
    return list(v.to_bytes(size, "big"))


def hexq(bs):
    return "".join("??" if b is None else "%02x" % b for b in bs)


def worker_value(text, size):
    """`curr: .., new: ..` -> the new value's bytes (decimal number or an octet string's hex), or None"""
    m = re.search(r"new: (?:'([0-9a-fA-F]*)'|(-?\d+))", text)
    if not m:
        return None
    if m.group(1) is not None:
        h = m.group(1)
        if len(h) != 2 * size:
            return None                      # printed short: not trusted
        return list(bytes.fromhex(h))
    return num_bytes(int(m.group(2)), size)


def done_pairs(tci, done, mixed=False):
    """the pairing rule (THE PAIRING above): an answer belongs to the request whose sequence number its closing DONE names, and
    only when its header holds ONE answer (mixed: a second answer began under it)"""
    return tci is not None and done == tci and not mixed


def parse_session(recs):
    reqs, pending, upload, left = [], [], {"entries": [], "count": None}, []
    cur, attr, wk, wattr, phase = None, None, None, None, "handler"   # phase: whose lines these are (a request's, or the worker's)
    ordinal = {}

    def settle(r, done, t):
        """the request r's answer closes with the DONE of sequence `done` (None: none was printed before the next request or
        the log's end): kept only when done_pairs(r's TCI, done); else dropped, said in oem.answer_lost and in left_out"""
        a = r.pop("ans", None)
        if a is None:
            return
        mixed = a.pop("mixed", False)
        if done_pairs(r["tci"], done, mixed):
            r["oem"]["attrs"].update(a.pop("attrs"))
            r["oem"]["notes"].extend(a.pop("notes"))
            r["oem"].update(a)
            return
        if a["attrs"] or a["notes"] or len(a) > 2:
            why = ("its answer closes with the DONE of sequence %d: the lines between were lost, the answer is unknown" % done
                   if done is not None and done != r["tci"] else
                   "two answers were printed under its header (the lines between were lost): the answer is unknown" if mixed
                   else "its DONE line was never printed: the answer is not paired")
            r["oem"]["answer_lost"] = why
            left.append({"t": t, "tci": r["tci"], "why": why, "line": "%s class %s inst %s" % (r["type"], r["class"], r["inst"])})

    for t, fn, text in recs:
        s = text.strip()
        m = re.search(r"Message type:\s+(.+?)\s*$", s)
        if m and fn == "omci_msg_handler":
            if cur is not None:
                settle(cur, None, t)             # the previous request never printed its DONE: its answer is not paired
            cur = {"t": t, "type": m.group(1), "class": None, "inst": None, "mask": None, "tci": None, "acked_early": False,
                   "response_ms": None, "oem": {"result": None, "attrs": {}, "notes": []}, "worker": None,
                   "ans": {"attrs": {}, "notes": []}}
            reqs.append(cur)
            attr, phase = None, "handler"
            if cur["type"] in ("Create", "Set", "Delete", "Set Table"):
                pending.append(cur)
            continue
        if fn == "omci_msg_handler" and cur is not None:
            for key, rx in (("class", r"Managed entity class:\s+(\d+)"), ("inst", r"Managed entity instance:\s+(\d+)"),
                            ("mask", r"Managed entity attribute mask:\s+0x([0-9A-Fa-f]+)"),
                            ("tci", r"^\S+ omcid_msg\.c omci_msg_handler \d+:\s+Sequence number:\s+(\d+)")):
                mm = re.search(rx, s)
                if mm:
                    cur[key] = int(mm.group(1), 16 if key == "mask" else 10)
            mm = re.search(r"DONE\s+Sequence number:\s+(\d+)", s)
            if mm:
                settle(cur, int(mm.group(1)), t)
                attr = None
            continue
        if fn == "omci_stack":
            mm = re.search(r"response time in (\d+) milli-seconds", s)
            if mm and cur is not None and cur["response_ms"] is None:
                cur["response_ms"] = int(mm.group(1))
            continue
        mm = re.search(r"Send ACK for seq_num<(\d+)>", s) if fn == "send_response" else None
        if mm and cur is not None:
            if int(mm.group(1)) == cur["tci"]:
                cur["acked_early"] = True
            continue
        # ---- what omcid says it did with a request it does not run as asked (DATA for the persona: a refused or a faked answer)
        if NOTE.search(s) and fn != "":
            if phase == "worker":
                tgt = (wk or {}).get("req")
                if tgt is not None:
                    tgt["oem"]["notes"].append("%s: %s" % (fn, s[:160]))
            elif cur is not None and cur.get("ans") is not None:
                cur["ans"]["notes"].append("%s: %s" % (fn, s[:160]))   # the request's own: kept once its DONE pairs it
        # ---- the MIB upload's table
        mm = re.match(r"^Copying (.+)/(\d+) in entry (\d+) \(oid=(\d+), currCount=(\d+)\)$", s)
        if mm:
            name = mm.group(1)
            ordinal[name] = ordinal.get(name, 0) + 1
            upload["entries"].append({"entry": int(mm.group(3)), "name": name, "class": NAME_CLASS.get(name),
                                      "class_src": "INFERENCE: the FGW6's upload" if name in INFERRED else
                                      ("G.988 name" if name in NAME_CLASS else "unknown name"),
                                      "ordinal": ordinal[name], "inst": None, "oid": int(mm.group(4)), "attrs": {}})
            upload["count"] = int(mm.group(5))
            continue
        mm = re.match(r"^MIB Upload: count <(\d+)>, instIndex <(\d+)>, frag <(\d+)>$", s)
        if mm and cur is not None and cur.get("ans") is not None:
            cur["ans"]["mixed"] = cur["ans"].get("mixed") or "kind" in cur["ans"]   # a second answer under one header
            cur["ans"]["kind"] = "upload_next"
            cur["ans"]["entry"], cur["ans"]["frag"] = int(mm.group(2)), int(mm.group(3))
            cur["ans"]["remaining"] = int(mm.group(1))
            continue
        mm = re.match(r"^\*\*\* Get ME: '(.*)' \*\*\*$", s)
        if mm and cur is not None and cur.get("ans") is not None:
            cur["ans"]["mixed"] = cur["ans"].get("mixed") or "kind" in cur["ans"]
            cur["ans"]["kind"], cur["ans"]["me"] = "get", mm.group(1)
            continue
        mm = re.match(r"^attrNbr (\d+): name (\S+), msgIndex (\d+), attrSize (\d+), mask 0x[0-9A-Fa-f]+$", s)
        if mm and cur is not None and cur.get("ans") is not None and fn == "":
            attr = {"n": int(mm.group(1)), "name": mm.group(2), "offset": int(mm.group(3)), "size": int(mm.group(4))}
            continue
        if attr is not None and fn == "" and s.startswith("value:"):
            try:
                n_ = VAL_NUM.match(s)
                if n_:
                    bs = num_bytes(int(n_.group(1)), attr["size"])
                else:
                    sm = VAL_STR.match(text.strip())
                    if not sm:
                        raise ValueError("an unreadable value line")
                    bs = str_bytes(sm.group(1), attr["size"])
                cur["ans"]["attrs"][attr["n"]] = {"name": attr["name"], "size": attr["size"], "offset": attr["offset"],
                                                  "value": hexq(bs)}
            except ValueError as e:
                left.append({"t": t, "tci": cur and cur["tci"], "why": str(e), "line": s[:120]})
            attr = None
            continue
        # ---- the worker: the OLT's Create / Set values
        mm = re.search(r"Worker calling handler OMCI_MSG_TYPE_(\w+)", s)
        if mm:
            wk = {"type": WORKER_MT.get(mm.group(1), mm.group(1)), "class": None, "inst": None, "attrs": [], "req": None}
            wattr, phase = None, "worker"
            continue
        mm = re.search(r"omci_msg_handler_\w+_proxy \d+: meClass<(\d+)>", s)
        if mm and wk is not None:
            wk["class"] = int(mm.group(1))
            continue
        mm = re.match(r"^meInst<(\d+)>$", s)
        if mm and wk is not None and wk["inst"] is None:
            wk["inst"] = int(mm.group(1))
            for i, p in enumerate(pending):
                if (p["type"], p["class"], p["inst"]) == (wk["type"], wk["class"], wk["inst"]):
                    p["worker"] = wk["attrs"]
                    wk["req"] = p
                    del pending[i]
                    break
            else:
                left.append({"t": t, "tci": None, "why": "a worker run no pending request matches",
                             "line": "%s class %s inst %s" % (wk["type"], wk["class"], wk["inst"])})
            continue
        mm = re.match(r"^name \*(\w+)\* : attrNbr (\d+)/\d+, attrSize (\d+), type (\d+)", s)
        if mm and wk is not None:
            wattr = {"n": int(mm.group(2)), "name": mm.group(1), "size": int(mm.group(3))}
            continue
        if s.startswith("curr:") and wk is not None and wattr is not None:
            try:
                wattr["value"] = worker_value(s, wattr["size"])
            except ValueError:
                wattr["value"] = None
            wk["attrs"].append(wattr)
            wattr = None
            continue
    if cur is not None:
        settle(cur, None, cur["t"])
    for p in pending:
        left.append({"t": p["t"], "tci": p["tci"], "why": "a %s the worker never ran (no values)" % p["type"], "line": ""})
    for r in reqs:
        if r["oem"].get("kind") == "upload_next":
            e = r["oem"]["entry"]
            if 0 <= e < len(upload["entries"]):
                upload["entries"][e]["attrs"].update(r["oem"]["attrs"])
    return reqs, upload, left


def content_of(r):
    """a request's 32 content bytes (or None when the log does not give them all) and why not"""
    ty = r["type"]
    if ty in NOT_REPLAYED:
        return None, "its request content is not printed"
    if ty in ("MIB Upload", "MIB Reset", "Delete", "Reboot"):
        return b"", None
    if ty == "MIB Upload Next":
        return struct.pack(">H", r["mask"] or 0), None
    if ty in ("Get", "Get Current Data"):
        return struct.pack(">H", r["mask"] or 0), None
    w = r.get("worker")
    if w is None:
        return None, "the worker's values are missing"
    if any(a.get("value") is None for a in w):
        return None, "a worker value is unreadable"
    if ty == "Create":
        body = b"".join(bytes(a["value"]) for a in w)
        return (body, None) if len(body) <= 32 else (None, "the values exceed 32 bytes")
    if ty == "Set":
        want = r["mask"] or 0
        got = {a["n"]: a for a in w}
        body = struct.pack(">H", want)
        for n in range(1, 17):
            if want & (0x8000 >> (n - 1)):
                if n not in got:
                    return None, "attribute %d is in the mask but the worker printed no value" % n
                body += bytes(got[n]["value"])
        return (body, None) if len(body) <= 32 else (None, "the values exceed 32 bytes")
    return None, "message type %s not modelled" % ty


def build(lines, choose=None):
    ss = sessions(records(lines))
    summ = []
    parsed = []
    for k, s in enumerate(ss):
        reqs, up, left = parse_session(s)
        parsed.append((reqs, up, left))
        types = {}
        for r in reqs:
            types[r["type"]] = types.get(r["type"], 0) + 1
        summ.append({"session": k, "uptime_from": s[0][0], "uptime_to": s[-1][0], "requests": len(reqs), "types": types,
                     "upload_entries": len(up["entries"])})
    if not parsed or not any(p[0] for p in parsed):
        return None
    if choose is None:
        choose = max(range(len(parsed)), key=lambda i: len(parsed[i][0]))
    reqs, up, left = parsed[choose]
    out, raw = [], []
    for i, r in enumerate(reqs, 1):
        body, why = content_of(r)
        rec = {k: r[k] for k in ("t", "tci", "type", "class", "inst", "mask", "acked_early", "response_ms")}
        rec["seq"] = i
        rec["content"] = body.hex() if body is not None else None
        if why:
            rec["not_replayed"] = why
        o = dict(r["oem"])
        o["attrs"] = {str(k): v for k, v in sorted(o["attrs"].items())}
        rec["oem"] = o
        if r.get("worker") is not None:
            rec["olt_values"] = [{"n": a["n"], "name": a["name"], "size": a["size"],
                                  "value": None if a.get("value") is None else hexq(a["value"])} for a in r["worker"]]
        out.append(rec)
        if body is not None and None not in (r["tci"], r["class"], r["inst"]) and r["type"] in MT:
            frame = struct.pack(">HBBHH", r["tci"] & 0xffff, 0x40 | MT[r["type"]], 0x0A, r["class"], r["inst"]) + \
                body.ljust(32, b"\0") + b"\0\0\0\x28" + b"\0" * 4
            raw.append((int(r["t"]), frame))
    t0 = raw[0][0] if raw else 0
    lines_out = ["# bcmlog2rec: session %d, %d request(s), %d replayable (down only: the OEM's answers are in oem_session.json)"
                 % (choose, len(reqs), len(raw)),
                 "# omci_trace: %d record(s) shown, %d written since the ring was created (it holds the last %d), 0 skipped "
                 "(being written or overwritten); recording OFF" % (len(raw), len(raw), len(raw))]
    for i, (t, f) in enumerate(raw, 1):
        lines_out.append("%d %d down 48 0x00 %s" % (i, max(0, t - t0), f.hex()))
    for e in up["entries"]:
        e["attrs"] = {str(k): v for k, v in sorted(e["attrs"].items())}
    doc = {"sessions": summ, "chosen": choose,
           "session": {"requests": out, "mib_upload": up, "left_out": left}}
    return doc, lines_out


# ---------------------------------------------------------------------------------------------------------------- selftest
SAMPLE = r"""<31>Nov  9 16:56:38 syslog: omcid:862.787:cmsTmr_set:205:added event omcipmd_TEST
<65>Nov  9 16:57:38 syslog: /sbin/reboot called - rebooting system
<31>Jan  1 00:01:21 syslog: omcid:81.603:omci_stack:711:   81602.0mS omcid.c omci_stack 711: Waiting for OMCI message

<31>Jan  1 00:01:22 syslog: omcid:82.711:omci_msg_handler:4189:   82711.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   Get
<31>Jan  1 00:01:22 syslog: omcid:82.714:omci_msg_handler:4190:   82714.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           256 (0x100)
<31>Jan  1 00:01:22 syslog: omcid:82.714:omci_msg_handler:4191:   82714.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        0 (0x0)
<31>Jan  1 00:01:22 syslog: omcid:82.714:omci_msg_handler:4192:   82714.0mS omcid_msg.c omci_msg_handler 4192:     Managed entity attribute mask:  0xC000
<31>Jan  1 00:01:22 syslog: omcid:82.715:omci_msg_handler:4193:   82715.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                7
<29>Jan  1 00:01:22 syslog: omcid:82.725:omci_msg_handler_Get:1780:*** Get ME: 'ONT-G' ***
<29>Jan  1 00:01:22 syslog: attrMask = 0xC000
<29>Jan  1 00:01:22 syslog: attrNbr 1: name VendorId, msgIndex 3, attrSize 4, mask 0xC000
<30>Jan  1 00:01:22 radvd[3282]: an unrelated line between
<29>Jan  1 00:01:22 syslog:            value: 'PT""" + "\xfd" + r"""N'
<29>Jan  1 00:01:22 syslog: attrNbr 2: name Version, msgIndex 7, attrSize 14, mask 0x4000
<29>Jan  1 00:01:22 syslog:            value: 'AB'
<31>Jan  1 00:01:22 syslog: omcid:82.731:omci_msg_handler:4357:   82731.0mS omcid_msg.c omci_msg_handler 4357: DONE    Sequence number:                7
<31>Jan  1 00:01:22 syslog: omcid:82.732:omci_stack:775:OMCI message response time in 21 milli-seconds
<31>Jan  1 00:01:22 syslog: omcid:82.852:omci_msg_handler:4189:   82852.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   MIB Upload
<31>Jan  1 00:01:22 syslog: omcid:82.852:omci_msg_handler:4190:   82852.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           2 (0x2)
<31>Jan  1 00:01:22 syslog: omcid:82.853:omci_msg_handler:4191:   82853.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        0 (0x0)
<31>Jan  1 00:01:22 syslog: omcid:82.853:omci_msg_handler:4193:   82853.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                8
<31>Jan  1 00:01:22 syslog: Copying ONT Data/1 in entry 0 (oid=2108, currCount=1)
<31>Jan  1 00:01:22 syslog: Copying Cardholder/1 in entry 1 (oid=2110, currCount=3)
<31>Jan  1 00:01:22 syslog: omcid:82.900:omci_msg_handler:4189:   82900.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   MIB Upload Next
<31>Jan  1 00:01:22 syslog: omcid:82.900:omci_msg_handler:4190:   82900.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           2 (0x2)
<31>Jan  1 00:01:22 syslog: omcid:82.900:omci_msg_handler:4191:   82900.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        0 (0x0)
<31>Jan  1 00:01:22 syslog: omcid:82.900:omci_msg_handler:4192:   82900.0mS omcid_msg.c omci_msg_handler 4192:     Managed entity attribute mask:  0x0001
<31>Jan  1 00:01:22 syslog: omcid:82.900:omci_msg_handler:4193:   82900.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                9
<31>Jan  1 00:01:22 syslog: MIB Upload: count <2>, instIndex <1>, frag <1>
<31>Jan  1 00:01:22 syslog: attrNbr 1: name ActualPlugInUnitType, msgIndex 6, attrSize 1, mask 0xFF80
<31>Jan  1 00:01:22 syslog:            value: 47 (0x0000002F)
<31>Jan  1 00:01:22 syslog: attrNbr 5: name ActualEquipmentId, msgIndex 29, attrSize 20, mask 0x0F80
<31>Jan  1 00:01:22 syslog: omcid:82.901:omci_msg_copy_to_packet:1302:Object id 2110 is too big: mask 0xFF80, index 29, attr size 20
<31>Jan  1 00:01:22 syslog: omcid:82.902:omci_msg_handler:4357:   82902.0mS omcid_msg.c omci_msg_handler 4357: DONE    Sequence number:                9
<31>Jan  1 00:01:23 syslog: omcid:83.090:omci_msg_handler:4189:   83090.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   Create
<31>Jan  1 00:01:23 syslog: omcid:83.091:omci_msg_handler:4190:   83091.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           45 (0x2d)
<31>Jan  1 00:01:23 syslog: omcid:83.091:omci_msg_handler:4191:   83091.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        1 (0x1)
<31>Jan  1 00:01:23 syslog: omcid:83.092:omci_msg_handler:4193:   83092.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                10
<31>Jan  1 00:01:23 syslog: omcid:83.094:send_response:4168:   83094.0mS omcid_msg.c send_response 4168: Send ACK for seq_num<10>
<31>Jan  1 00:01:23 syslog: omcid:83.100:omci_msg_handler:4189:   83100.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   Set
<31>Jan  1 00:01:23 syslog: omcid:83.101:omci_msg_handler:4190:   83101.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           131 (0x83)
<31>Jan  1 00:01:23 syslog: omcid:83.101:omci_msg_handler:4191:   83101.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        0 (0x0)
<31>Jan  1 00:01:23 syslog: omcid:83.101:omci_msg_handler:4192:   83101.0mS omcid_msg.c omci_msg_handler 4192:     Managed entity attribute mask:  0xA000
<31>Jan  1 00:01:23 syslog: omcid:83.102:omci_msg_handler:4193:   83102.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                11
<31>Jan  1 00:01:24 syslog: omcid:84.461:worker:87:Worker calling handler OMCI_MSG_TYPE_SET
<31>Jan  1 00:01:24 syslog: omcid:84.461:omci_msg_handler_Set_proxy:4540:  84461.0mS omcid_msg.c omci_msg_handler_Set_proxy 4540: meClass<131>
<31>Jan  1 00:01:24 syslog: meInst<0>
<31>Jan  1 00:01:24 syslog: name *OltVendorId* : attrNbr 1/5, attrSize 4, type 6, minVal 0 maxVal 8
<31>Jan  1 00:01:24 syslog: curr: '20202020', new: '5054494e'
<31>Jan  1 00:01:24 syslog: name *Version* : attrNbr 3/5, attrSize 14, type 6, minVal 0 maxVal 28
<31>Jan  1 00:01:24 syslog: curr: '2020202020202020202020202020', new: '5051000000000000000000000000'
<31>Jan  1 00:01:24 syslog: omcid:84.496:worker:87:Worker calling handler OMCI_MSG_TYPE_CREATE
<31>Jan  1 00:01:24 syslog: omcid:84.496:omci_msg_handler_Create_proxy:4388:  84496.0mS omcid_msg.c omci_msg_handler_Create_proxy 4388: meClass<45>
<31>Jan  1 00:01:24 syslog: meInst<1>
<31>Jan  1 00:01:24 syslog: name *SpanningTree* : attrNbr 1/11, attrSize 1, type 3, minVal 0 maxVal 0
<31>Jan  1 00:01:24 syslog: curr: 0, new: 0
<31>Jan  1 00:01:24 syslog: name *MaxAge* : attrNbr 5/11, attrSize 2, type 2, minVal 0 maxVal 65535
<31>Jan  1 00:01:24 syslog: curr: 1536 (0x00000600), new: 5120 (0x00001400)
<31>Jan  1 00:01:25 syslog: omcid:85.000:omci_msg_handler:4189:   85000.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   Set
<31>Jan  1 00:01:25 syslog: omcid:85.001:omci_msg_handler:4190:   85001.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           281 (0x119)
<31>Jan  1 00:01:25 syslog: omcid:85.001:omci_msg_handler:4191:   85001.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        60 (0x3c)
<31>Jan  1 00:01:25 syslog: omcid:85.001:omci_msg_handler:4192:   85001.0mS omcid_msg.c omci_msg_handler 4192:     Managed entity attribute mask:  0x0080
<31>Jan  1 00:01:25 syslog: omcid:85.002:omci_msg_handler:4193:   85002.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                13
<31>Jan  1 00:01:25 syslog: omcid:85.003:omci_msg_handler_NotSupported:1666:*** Message Type 'Set' is not supported ***
<31>Jan  1 00:01:25 syslog: omcid:85.004:omci_msg_handler:4357:   85004.0mS omcid_msg.c omci_msg_handler 4357: DONE    Sequence number:                13
<31>Jan  1 00:01:25 syslog: omcid:85.100:omci_msg_handler:4189:   85100.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   Get
<31>Jan  1 00:01:25 syslog: omcid:85.101:omci_msg_handler:4190:   85101.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           131 (0x83)
<31>Jan  1 00:01:25 syslog: omcid:85.101:omci_msg_handler:4191:   85101.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        0 (0x0)
<31>Jan  1 00:01:25 syslog: omcid:85.101:omci_msg_handler:4192:   85101.0mS omcid_msg.c omci_msg_handler 4192:     Managed entity attribute mask:  0x2000
<31>Jan  1 00:01:25 syslog: omcid:85.102:omci_msg_handler:4193:   85102.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                14
<29>Jan  1 00:01:25 syslog: attrNbr 4: name TimeInfo, msgIndex 3, attrSize 14, mask 0x1000
<29>Jan  1 00:01:25 syslog:            value: ''
<31>Jan  1 00:01:25 syslog: omcid:85.110:omci_msg_handler:4357:   85110.0mS omcid_msg.c omci_msg_handler 4357: DONE    Sequence number:                15
<31>Jan  1 00:01:25 syslog: omcid:85.200:omci_msg_handler:4189:   85200.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   Get
<31>Jan  1 00:01:25 syslog: omcid:85.201:omci_msg_handler:4190:   85201.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           2 (0x2)
<31>Jan  1 00:01:25 syslog: omcid:85.201:omci_msg_handler:4191:   85201.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        0 (0x0)
<31>Jan  1 00:01:25 syslog: omcid:85.201:omci_msg_handler:4192:   85201.0mS omcid_msg.c omci_msg_handler 4192:     Managed entity attribute mask:  0x8000
<31>Jan  1 00:01:25 syslog: omcid:85.202:omci_msg_handler:4193:   85202.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                16
<29>Jan  1 00:01:25 syslog: attrNbr 1: name MibDataSync, msgIndex 3, attrSize 1, mask 0x8000
<29>Jan  1 00:01:25 syslog:            value: 3 (0x00000003)
<31>Jan  1 00:01:25 syslog: omcid:85.300:omci_msg_handler:4189:   85300.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   MIB Upload Next
<31>Jan  1 00:01:25 syslog: omcid:85.300:omci_msg_handler:4190:   85300.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           2 (0x2)
<31>Jan  1 00:01:25 syslog: omcid:85.300:omci_msg_handler:4191:   85300.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        0 (0x0)
<31>Jan  1 00:01:25 syslog: omcid:85.300:omci_msg_handler:4192:   85300.0mS omcid_msg.c omci_msg_handler 4192:     Managed entity attribute mask:  0x0002
<31>Jan  1 00:01:25 syslog: omcid:85.300:omci_msg_handler:4193:   85300.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                17
<31>Jan  1 00:01:25 syslog: MIB Upload: count <1>, instIndex <0>, frag <1>
<31>Jan  1 00:01:25 syslog: attrNbr 1: name MibDataSync, msgIndex 6, attrSize 1, mask 0x8000
<31>Jan  1 00:01:25 syslog:            value: 7 (0x00000007)
<31>Jan  1 00:01:25 syslog: MIB Upload: count <0>, instIndex <1>, frag <1>
<31>Jan  1 00:01:25 syslog: attrNbr 1: name ActualPlugInUnitType, msgIndex 6, attrSize 1, mask 0xFF80
<31>Jan  1 00:01:25 syslog:            value: 48 (0x00000030)
<31>Jan  1 00:01:25 syslog: omcid:85.310:omci_msg_handler:4357:   85310.0mS omcid_msg.c omci_msg_handler 4357: DONE    Sequence number:                17
<31>Jan  1 00:16:39 syslog: omcid:999.100:cmsTmr_set:205:added event omcipmd_TEST, expires in 1000ms (at 999.100)
<31>Jan  1 00:16:41 syslog: omcid:1.600:omci_msg_handler:4189:   1600.0mS omcid_msg.c omci_msg_handler 4189:     Message type:                   Get Next
<31>Jan  1 00:16:41 syslog: omcid:1.601:omci_msg_handler:4190:   84601.0mS omcid_msg.c omci_msg_handler 4190:     Managed entity class:           84 (0x54)
<31>Jan  1 00:16:41 syslog: omcid:1.601:omci_msg_handler:4191:   1601.0mS omcid_msg.c omci_msg_handler 4191:     Managed entity instance:        1 (0x1)
<31>Jan  1 00:16:41 syslog: omcid:1.602:omci_msg_handler:4193:   84602.0mS omcid_msg.c omci_msg_handler 4193:     Sequence number:                12
"""


def _check(build_fn=None):
    """-> [(clause, held)] over the SAMPLE run through build (or a mutant's)"""
    got = (build_fn or build)(SAMPLE.splitlines())
    if got is None:
        return [("the sample parses at all", False)]
    doc, raw = got
    s = doc["session"]
    by = {r["tci"]: r for r in s["requests"]}
    g = by.get(7, {})
    ga = g.get("oem", {}).get("attrs", {})
    up = s["mib_upload"]
    ch = up["entries"][1] if len(up["entries"]) > 1 else {}
    rec = [l for l in raw if not l.startswith("#")]
    frames = {int(l.split()[5][:4], 16): bytes.fromhex(l.split()[5]) for l in rec}
    return [
        ("sessions: a new omcid run where its uptime goes back (the 862 s tail, then the boot)",
         len(doc["sessions"]) == 2 and doc["chosen"] == 1),
        ("a Get: class / instance / mask / TCI from the handler, the result left unknown", g.get("class") == 256
         and g.get("mask") == 0xC000 and g.get("oem", {}).get("result") is None and g.get("response_ms") == 21),
        ("a Get answer's value across another daemon's line; a non-ASCII byte is unknown",
         ga.get("1", {}).get("value") == "5054??4e" and ga.get("1", {}).get("offset") == 3),
        ("an octet string printed short: its NUL, then unknown", ga.get("2", {}).get("value") == "414200" + "??" * 11),
        ("the MIB upload's table: name -> G.988 class, ordinal, no instance id, the command count",
         up.get("count") == 3 and ch.get("class") == 5 and ch.get("ordinal") == 1 and ch.get("inst") is None),
        ("an upload next fills its table entry; the attribute printed with no value (too big) is not in it",
         ch.get("attrs", {}).get("1", {}).get("value") == "2f" and "5" not in ch.get("attrs", {})),
        ("a Create is paired to the worker's later run and replayed with the OLT's values in order",
         frames.get(10, b"")[8:11] == bytes([0, 0x14, 0]) and by.get(10, {}).get("acked_early") is True),
        ("a Set is replayed as its mask + the values of the masked attributes",
         frames.get(11, b"")[8:10] == b"\xa0\x00" and frames.get(11, b"")[10:14] == b"PTIN"
         and frames.get(11, b"")[14:28] == bytes.fromhex("5051000000000000000000000000")),
        ("an upload next's request content is its command number", frames.get(9, b"")[8:10] == b"\x00\x01"),
        ("a Get Next (content not printed) is listed, never replayed", 12 not in frames
         and by.get(12, {}).get("not_replayed") is not None),
        ("omcid's own note on a request it does not run (a Set it does not support) is kept; the request is not replayed",
         any("not supported" in n for n in by.get(13, {}).get("oem", {}).get("notes", [])) and 13 not in frames),
        ("an answer whose closing DONE names another sequence number (the header between was lost) is dropped, never paired "
         "with the earlier request; the request keeps its own fields and says why (answer_lost, left_out)",
         by.get(14, {}).get("class") == 131 and by.get(14, {}).get("oem", {}).get("attrs") == {}
         and "15" in (by.get(14, {}).get("oem", {}).get("answer_lost") or "")
         and any(x.get("tci") == 14 for x in s["left_out"])),
        ("an answer whose DONE was never printed (the next header, or the log's end, came first) is not paired",
         by.get(16, {}).get("oem", {}).get("attrs") == {} and by.get(16, {}).get("oem", {}).get("answer_lost") is not None),
        ("two answers printed under one header (a second `MIB Upload: count` line), even closed by its own DONE, pair with "
         "nothing and fill no upload-table entry", by.get(17, {}).get("oem", {}).get("attrs") == {}
         and "two answers" in (by.get(17, {}).get("oem", {}).get("answer_lost") or "")
         and (up["entries"][0] if up["entries"] else {}).get("attrs") == {}
         and ch.get("attrs", {}).get("1", {}).get("value") == "2f"),
        ("omcid's uptime wraps at 1000 s: the same session, unwrapped", abs((by.get(12, {}).get("t") or 0) - 1001.6) < 0.01),
        ("the recording: AR set, baseline, the header corpus_run reads whole",
         all(f[2] & 0x40 and f[3] == 0x0A for f in frames.values()) and raw[1].startswith("# omci_trace: %d record" % len(rec))),
    ]


def selftest():
    ok = True
    checks = _check()
    import types
    me = sys.modules[__name__]

    def mutant(name, attr, repl):
        saved = getattr(me, attr)
        setattr(me, attr, repl)
        try:
            bad = [n for n, g in _check() if not g]
        except Exception as e:          # noqa: BLE001 — a crash is a caught mutant too
            bad = ["crashed: %s" % e]
        finally:
            setattr(me, attr, saved)
        return ("MUTANT %s: caught (%s)" % (name, "; ".join(b.split(":")[0] for b in bad) or "NOT CAUGHT"), bool(bad))

    orig_str = str_bytes
    checks.append(mutant("a non-ASCII byte taken as printed", "str_bytes",
                         lambda t, sz: (list(t.encode("latin-1", "replace")) + [0] * sz)[:sz]))
    checks.append(mutant("bytes past the NUL taken as zero", "str_bytes",
                         lambda t, sz: [b if b is not None else 0 for b in orig_str(t, sz)]))
    orig_sessions = sessions
    checks.append(mutant("no session split", "sessions", lambda recs: [recs]))
    checks.append(mutant("an answer paired whatever its closing DONE names", "done_pairs", lambda tci, done, mixed=False: True))
    checks.append(mutant("two answers under one header paired", "done_pairs",
                         lambda tci, done, mixed=False: tci is not None and done == tci))

    def wrap_is_reboot(recs):
        out, cur, last = [], [], None
        for t, fn, text in recs:
            if fn == "REBOOT" or (last is not None and t < last):
                if cur:
                    out.append(cur)
                cur = []
            if fn != "REBOOT":
                cur.append((t, fn, text))
                last = t
        return out + ([cur] if cur else [])
    checks.append(mutant("the 1000-s wrap taken as a new omcid run", "sessions", wrap_is_reboot))
    orig_content = content_of

    def no_mask(r):
        b, w = orig_content(r)
        return (b[2:] if (b is not None and r["type"] == "Set") else b), w
    checks.append(mutant("a Set without its mask", "content_of", no_mask))

    def replay_all(r):
        b, w = orig_content(r)
        return (b if b is not None else b"", None)
    checks.append(mutant("an unprinted request content replayed as zeros", "content_of", replay_all))
    _ = (types, orig_sessions)
    for n, g in checks:
        print("  %s  %s" % ("PASS" if g else "FAIL", n))
        ok &= g
    print("bcmlog2rec.py selftest %s (%d clauses)" % ("PASSED" if ok else "FAILED", len(checks)))
    return 0 if ok else 1


def main(argv):
    if argv == ["--selftest"]:
        return selftest()
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    choose = None
    if "--session" in argv:
        i = argv.index("--session")
        try:
            choose = int(argv[i + 1])
        except (IndexError, ValueError):
            print("bcmlog2rec: --session wants a number", file=sys.stderr)
            return 2
        argv = argv[:i] + argv[i + 2:]
    bad = [a for a in argv if a.startswith("-")]
    if bad:
        print("bcmlog2rec: unknown option '%s' (usage: bcmlog2rec.py LOG OUTDIR [--session N] | --selftest)" % bad[0],
              file=sys.stderr)
        return 2
    if len(argv) != 2:
        print("usage: bcmlog2rec.py LOG OUTDIR [--session N] | --selftest", file=sys.stderr)
        return 2
    log, outdir = argv
    try:
        lines = open(log, encoding="latin-1", newline="").read().split("\n")   # a value may hold a \r or a \x1c: lines end at \n only
    except OSError as e:
        print("bcmlog2rec: %s" % e, file=sys.stderr)
        return 2
    got = build(lines, choose)
    if got is None:
        print("bcmlog2rec: %s holds no omcid request (is omcid's debug on?)" % log, file=sys.stderr)
        return 1
    doc, raw = got
    doc["source"] = os.path.basename(log)
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "oem_session.json"), "w") as f:
        json.dump(doc, f, indent=1)
    with open(os.path.join(outdir, "run-omci_trace.txt"), "w") as f:
        f.write("\n".join(raw) + "\n")
    s = doc["session"]
    print("bcmlog2rec: %d session(s); chosen %d: %d request(s), %d replayable; MIB upload %d entries, %s commands; %d left out"
          % (len(doc["sessions"]), doc["chosen"], len(s["requests"]), len(raw) - 2, len(s["mib_upload"]["entries"]),
             s["mib_upload"]["count"], len(s["left_out"])))
    for x in doc["sessions"]:
        print("  session %d: uptime %.0f..%.0f s, %d request(s) %s" % (x["session"], x["uptime_from"], x["uptime_to"],
                                                                     x["requests"], json.dumps(x["types"], sort_keys=True)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
