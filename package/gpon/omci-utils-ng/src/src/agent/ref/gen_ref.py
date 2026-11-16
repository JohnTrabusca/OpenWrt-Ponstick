#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
r"""gen_ref.py — generate the agent API's reference (`omng agent help`, TASKS #669, W1004) from the sources of truth.

    gen_ref.py            write src/agent/GUIDE.md, src/agent/ag_verbs.h and agent.uc's generated verbs block
    gen_ref.py --check    rc 1 when any of the three differs from what the sources make (nothing written)
    gen_ref.py --stdout   print the reference only
    exit: 0 written / current · 1 --check found a stale file · 2 usage

INPUTS (all inside omci-utils-ng, so the package build has them): src/agent/ref/agent_ref.in (the hand-written records and the
verb table), src/common/gpon_keys.h (every option), src/common/status_schema_v1.json + status_schema_v1_doc.json (every status
document: fields, types, privacy classes; the doc file adds the source, writer, cadence, units, value sets), src/agent/ag.h
(exit codes, paths), src/agent/ag_events.c (event kinds), src/agent/ag_timer.c (the revert thresholds), src/agent/agent.uc
(trial defaults, doors, credentials), src/assist/fixes.uc (the attempt limit), src/assist/CODES.md (the assistant's codes),
src/agent/rpcd/omci.agent + omci-agent.json (the HTTP methods and their ACL), src/trace/trace_dec.c (OMCI actions, results,
ME classes), src/omci_ngd/ngd_ev.c (PLOAM message names, optic states), src/common/profile_fields.h (PROFILE_FIELDS: the
profile topic's field rows and its reset line) + src/common/omng_prof_rows.h (the owner's row grammars and words).

THE FORMAT (measured in W1004 on the real content; proxy = word/punctuation tokens \w+|[^\w\s], a BPE-like count): positional
records with a per-topic legend — the keys topic 2142 tokens / 9083 B vs key=value 3055 / 9282 B vs JSON lines 5978 / 14001 B;
doc.omcid 899 / 3228 B vs 1684 / 4020 B vs 3818 / 7226 B. The file opens with the INDEX (the preamble + one "name bytes scope" line
per topic); each topic is "[name] scope", then its "L:" legend, then one record per line, fields separated by one space, free text
last (or after " | ").
The C applet prints the index, a topic, or everything; nothing else parses the text.

THE doc.* TOPICS (W1210, 2026-11-11 — the completeness pass and the streamline): a row is `path TYPE [p|s|own] [u=] [v=] [m=]`
— no class token = diagnostic; u= only for a unit the name's suffix does not say (UNIT_IN_NAME); every note of the doc file is
printed, on a `PATH o` row when its member has no row of its own (with_member_rows); rows that differ in one name fold to
`a.<x|y>.b` (fold_rows); the topic keeps its source, the catalogue (docs) says what each document holds, who writes it and when.
(W1224: a schema key this firmware writes as a constant or not at all is removed from the schema — STATUS_SCHEMA §2 rule 4 —
so every row is a reading; W1210's `legacy` lines went with the last such keys.)

LIMITS: what a status-document field MEANS is in the doc file only where a reader needs it (units come from the name suffix
convention in its "units" table, or an explicit "u"); the gate (port_scoping/scripts/agent_ref_check.py) checks completeness
against the CODE, this script only renders."""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
NG = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
P = lambda *a: os.path.join(NG, *a)                                  # noqa: E731
SRC = P("src/agent/ref/agent_ref.in")
OUT_REF = P("src/agent/GUIDE.md")
OUT_H = P("src/agent/ag_verbs.h")
OUT_UC = P("src/agent/agent.uc")
UC_BEGIN, UC_END = "// <generated verbs", "// </generated verbs>"
CLS = {"diagnostic": "d", "personal": "p", "secret": "s"}
TYPES = {"int": "i", "num": "n", "str": "s", "bool": "b", "scalar": "x"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def c_strings(expr):
    """the concatenated C string literals of an expression"""
    return "".join(bytes(m, "utf-8").decode("unicode_escape") for m in re.findall(r'"((?:[^"\\]|\\.)*)"', expr))


# ------------------------------------------------------------------------------------------------------------- the source
def parse_read(line):
    """@read NAME RUN | ARGS | shows -> {name, run, pos, opts[{name, kind, vals}], args, shows}"""
    m = re.match(r"@read (\S+) (\S+) \|(.*?)\| (.+)$", line)
    if not m:
        raise SystemExit("gen_ref: a @read line needs NAME RUN | ARGS | shows: %r" % line)
    r = {"name": m.group(1), "run": m.group(2), "pos": None, "opts": [], "args": m.group(3).strip(), "shows": m.group(4)}
    if r["run"] != "omng" and not r["run"].startswith("/"):
        raise SystemExit("gen_ref: @read %s: RUN is omng or an absolute path, not %r" % (r["name"], r["run"]))
    for tok in r["args"].split():
        t = re.match(r"\[(-[-\w]+)(?:=(u|w|e:[\w|]+))?\]$", tok)
        if t:
            kind = {None: "AGR_FLAG", "u": "AGR_U32", "w": "AGR_WORD"}.get(t.group(2), "AGR_ENUM")
            r["opts"].append({"name": t.group(1), "kind": kind, "vals": t.group(2)[2:] if kind == "AGR_ENUM" else None})
            continue
        t = re.match(r"<(mtd|e:[\w|]+)>$", tok)
        if t and r["pos"] is None:
            r["pos"] = t.group(1)
            continue
        raise SystemExit("gen_ref: @read %s: an argument it cannot read: %r" % (r["name"], tok))
    return r


def parse_src():
    pre, topics, verbs, reads = [], [], [], []
    cur = None
    verb = None
    for line in read(SRC).splitlines():
        if line.startswith("#"):
            continue
        if line.startswith("@preamble"):
            cur = ("pre", pre)
            continue
        if line.startswith("@read "):
            reads.append(parse_read(line))
            continue
        m = re.match(r"@topic (\S+) \| (.+)$", line)
        if m:
            cur = ("topic", {"name": m.group(1), "scope": m.group(2), "lines": []})
            topics.append(cur[1])
            verb = None
            continue
        m = re.match(r"@verb (\S+) ([rwso]) ([cu])$", line)
        if m:
            verb = {"name": m.group(1), "kind": m.group(2), "impl": m.group(3), "opts": [], "a": "-"}
            verbs.append(verb)
            continue
        if verb is not None and line.startswith(" "):
            k, _, v = line.strip().partition(" ")
            if k == "o":
                parts = v.split(" ", 3)
                if len(parts) < 4:
                    raise SystemExit("gen_ref: verb %s: option line needs NAME TYPE DEFAULT MEANING: %r" % (verb["name"], line))
                verb["opts"].append({"name": parts[0], "type": parts[1], "def": parts[2], "m": parts[3]})
            else:
                verb[k] = v
            continue
        if verb is not None and not line.strip():
            continue
        if verb is not None:
            raise SystemExit("gen_ref: a line after verb %s that is no verb field: %r" % (verb["name"], line))
        if cur is None:
            if line.strip():
                raise SystemExit("gen_ref: text before the first @preamble/@topic: %r" % line)
            continue
        if cur[0] == "pre":
            if line.strip():
                pre.append(line)
        else:
            cur[1]["lines"].append(line)
    for t in topics:
        while t["lines"] and not t["lines"][-1].strip():
            t["lines"].pop()
    return pre, topics, verbs, reads


# ------------------------------------------------------------------------------------------------------- the registry
def load_keys():
    h = read(P("src/common/gpon_keys.h"))
    macros = {m.group(1): c_strings(m.group(2)) for m in re.finditer(r'#define (GK_\w+)\s+((?:"[^"]*"\s*)+)', h)}
    body = h[h.index("GPON_KEYS[] = {"):h.index("#define GPON_KEYS_N")]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    keys = []
    for m in re.finditer(r'\{\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*(GK_\w+|"[^"]*"),\s*([^}]*)\}', body):
        reader = macros[m.group(5)] if m.group(5).startswith("GK_") else c_strings(m.group(5))
        flags = m.group(6)
        keys.append({"key": m.group(1), "trigger": m.group(2), "effect": m.group(3), "owner": m.group(4), "reader": reader,
                     "flags": "".join(c for c, f in (("D", "GK_DECL"), ("S", "GK_SECRET"), ("L", "GK_LUCI")) if f in flags)})
    ab = h[h.index("GPON_KEY_ALSO[] = {"):h.index("#define GPON_KEY_ALSO_N")]
    ab = re.sub(r"/\*.*?\*/", "", ab, flags=re.S)
    also = {}
    for m in re.finditer(r'\{\s*"([^"]+)",\s*((?:"(?:[^"\\]|\\.)*"\s*)+)\}', ab):
        also.setdefault(m.group(1), []).append(c_strings(m.group(2)))
    # W1024 (W1022 14, 15): W1023's format table GPON_KEY_FORM — each option's format (kind, range / values) and plain meaning
    fb = h[h.index("GPON_KEY_FORM[] = {"):h.index("#define GPON_KEY_FORM_N")]
    fb = re.sub(r"/\*.*?\*/", "", fb, flags=re.S)
    forms = {}
    for m in re.finditer(r'\{\s*"([^"]+)",\s*GKF_(\w+),\s*(\d+)u,\s*(\d+)u,\s*(NULL|"[^"]*"),\s*((?:"(?:[^"\\]|\\.)*"\s*)+),'
                         r'\s*(NULL|"[^"]*")\s*\}', fb):
        kind, lo, hi = m.group(2).lower(), int(m.group(3)), int(m.group(4))
        arg = c_strings(m.group(5)) if m.group(5) != "NULL" else None
        form = ("u:%d-%d" % (lo, hi) if kind == "uint" else "e:" + arg if kind == "enum" else
                "%s<=%d" % (kind, hi) if kind in ("text", "safe", "file", "ident") else
                "row:%s<=%d" % (arg, hi) if kind == "prow" else kind)
        forms[m.group(1)] = {"form": form, "meaning": c_strings(m.group(6)),
                             "def": c_strings(m.group(7)) if m.group(7) != "NULL" else None}
    for k in keys:
        if k["key"] not in forms:
            raise SystemExit("gen_ref: option %s has no row in gpon_keys.h GPON_KEY_FORM" % k["key"])
        k.update(forms[k["key"]])
    return keys, also


EFFECTS = [("reregister", "omcid re-registers with the OLT in process when what it presents changes: the OLT sees it; counts as an attempt"),
           ("live", "its owner applies it at once"),
           ("next_boot", "read at boot only: try --across-reboot, then omng agent do reboot"),
           ("uboot", "read by the boot loader: next boot"),
           ("action", "the option is an action (a reboot setting)"),
           ("ui", "LuCI's own state; no backend reader"),
           ("none", "no row in a covered package (gpon.*, sfp_eeprom.default.*): nothing reads it, the change changes nothing"),
           ("unknown", "outside the registry (network, firewall, ...): its effect is not known here")]


# W1116 (TASKS #702 item 10): every option is NAMED as try takes it — the registry's options are all UCI options, so each record
# starts with the target uci:CFG.SEC.OPT (Laz's agent copied the bare name into try and was refused); agent_test's group keystry
# proves every listed target is accepted by try --dry-run verbatim, but the O rows: the agent's own settings (agent.uc OWNER_ONLY),
# which try refuses by design — flagged, so a reader never plans a change it cannot make. get key: takes the name after uci:.
KEY_TARGET = "uci:"


def owner_only_cfg():
    m = re.search(r"^const OWNER_ONLY = '([a-z_]+)';", read(OUT_UC), re.M)
    if not m:
        raise SystemExit("gen_ref: agent.uc has no OWNER_ONLY (the configuration try refuses)")
    return m.group(1)


def topic_meanings(keys):
    out = ["L: target meaning [default=V: the value the bring-up uses when the option is empty or refused]. target = the option "
           "as try takes it"]
    for k in keys:
        out.append("%s%s %s%s" % (KEY_TARGET, k["key"], k["meaning"], (" default=" + k["def"]) if k.get("def") else ""))
    return out


def topic_keys(keys, also):
    # (W1022: the source file that reads an option told an owner's agent nothing: the owner column is who applies it)
    out = ["L: target effect owner flags form [also=TEXT]. target = the option as try takes it: omng agent try TARGET=VALUE "
           "(e.g. try uci:gpon.onu.uvlan=11). effect: " + "; ".join("%s = %s" % e for e in EFFECTS) +
           ". owner = the program that applies a change. flags: D declared to LuCI (its page says the effect), S secret (a credential: "
           "counts as an attempt; never in history or a report), L written by a LuCI page, O the owner's only (try refuses it: the "
           "agent's own access, set on the LuCI PON Logger page), - none. form = the values the option takes "
           "(every writer's validator refuses others; try's dry run asks it): u:LO-HI a number, e:A|B one of, text<=N / "
           "safe<=N / file<=N / ident<=N at most N characters, row:K<=N a list of at most N rows of grammar K (help profile), "
           "any other word = a grammar of its own (get key:KEY says it in words). "
           "What each option means: help keys.meaning. get key:NAME = these facts, NAME = the target without uci:."]
    oo = owner_only_cfg()
    for k in keys:
        flags = k["flags"] + ("O" if k["key"].split(".")[0] == oo else "")
        rec = "%s%s %s %s %s %s" % (KEY_TARGET, k["key"], k["effect"], k["owner"], flags or "-", k["form"])
        if k["trigger"] != "change":
            rec += " trigger=" + k["trigger"]
        for a in also.get(k["key"], []):
            rec += " also=" + a
        out.append(rec)
    return out


# --------------------------------------------------------------------------------------------------------- the documents
def schema():
    return json.load(open(P("src/common/status_schema_v1.json"))), json.load(open(P("src/common/status_schema_v1_doc.json")))


def leaf_type(spec):
    t, _, cls = spec.partition("|")
    q = t.endswith("?")
    t = t.rstrip("?")
    return TYPES.get(t, t) + ("?" if q else ""), CLS.get(cls, cls)


def unit_of(path, t, units, note):
    if note and "u" in note:
        return note["u"]
    if t.rstrip("?") not in ("i", "n", "x"):
        return None
    last = last_name(path)
    for suf, u in units.items():
        if last.endswith("_" + suf):
            return u
    return None


def join(path, key):
    """a member's path: a.b; a key that itself holds . [ or { is written ["key"] (live's m["cpu.util_pm"])"""
    if re.search(r"[.\[{]", key):
        return '%s["%s"]' % (path, key)
    return (path + "." if path else "") + key


def last_name(path):
    """the last member name of a path (["cpu.util_pm"] -> util_pm: the unit suffix is the name's)"""
    m = re.search(r'(?:\["([^"]+)"\]|([^.\[\]{}"]+))(?:\[\d*\]|\{\})*$', path)
    name = (m.group(1) or m.group(2)) if m else path
    return name.rsplit(".", 1)[-1]


def walk(spec, path, S, out, defs_used, inline_max, inlined=None):
    """(path, type, class) rows of one schema node; a def bigger than inline_max is a reference row, a smaller one is inlined
    (inlined, when given, collects (path, name): where its notes apply)"""
    if isinstance(spec, str):
        if spec.startswith("$"):
            name = spec[1:]
            d = S["defs"][name]
            if count_leaves(d, S) > inline_max:
                defs_used.add(name)
                out.append((path, "->" + name, None))
                return
            if inlined is not None:
                inlined.append((path, name))
            walk(d, path, S, out, defs_used, inline_max, inlined)
            return
        t, c = leaf_type(spec)
        out.append((path, t, c))
        return
    if isinstance(spec, dict):
        nullable = spec.get("__nullable__")
        if nullable:
            out.append((path, "o?", None))
        for k, v in spec.items():
            if k in ("__nullable__", "__optional__"):
                continue
            if k == "secret" and v is True:
                continue
            walk(v, join(path, k), S, out, defs_used, inline_max, inlined)
        return
    if isinstance(spec, list) and spec:
        if spec[0] == "list":
            n = spec[2] if len(spec) > 2 else None
            sub = path + ("[%d]" % n if isinstance(n, int) else "[]")
            if len(spec) > 3 and spec[3] == "nullable":
                out.append((path, "l?", None))
            walk(spec[1], sub, S, out, defs_used, inline_max, inlined)
            return
        if spec[0] == "map":
            walk(spec[1], path + "{}", S, out, defs_used, inline_max, inlined)
            return
    out.append((path, "?", None))


def count_leaves(spec, S, seen=()):
    if isinstance(spec, str):
        if spec.startswith("$") and spec[1:] not in seen:
            return count_leaves(S["defs"][spec[1:]], S, seen + (spec[1:],))
        return 1
    if isinstance(spec, dict):
        return sum(count_leaves(v, S, seen) for k, v in spec.items() if k not in ("__nullable__", "__optional__", "secret"))
    if isinstance(spec, list) and spec and spec[0] in ("list", "map"):
        return count_leaves(spec[1], S, seen)
    return 1


# the unit suffixes a reader takes from the NAME (the legend lists them): a row prints u= only for another unit (W1210: 421 rows
# said u=ms beside a name ending _ms — 2.8 KB)
UNIT_IN_NAME = ("ms", "us", "s", "hz", "kbps", "pps", "nw", "mw", "uw", "dbm", "ma", "v", "c", "kb", "bytes")


def unit_shown(path, t, units, note):
    """the u= a row prints: the note's own unit, or a suffix unit the name alone does not say (_ps _pm _c100 _x100 …)"""
    if note and "u" in note:
        return note["u"]
    if t.rstrip("?") not in ("i", "n", "x"):
        return None
    last = last_name(path)
    for suf, u in units.items():
        if last.endswith("_" + suf):
            return None if suf in UNIT_IN_NAME else u
    return None


def field_rec(path, t, c, units, notes):
    if t.startswith("->"):
        return "%s %s" % (path, t)
    note = notes.get(path)
    if c is None:                                   # (an object / list row: o? l? — its note says what the whole member is)
        rec = "%s %s" % (path, t)
    else:
        # (no class token = diagnostic, 92 % of the rows: W1210, 5.9 KB)
        rec = "%s %s" % (path, t) + ("" if c == "d" else " " + c)
        u = unit_shown(path, t, units, note)
        if u:
            rec += " u=" + u
    if note and note.get("v"):
        rec += " v=" + note["v"]
    if note and note.get("m"):
        rec += " m=" + note["m"]
    return rec


# the doc.* topics' own legend is SHORT (it was 470 B in each of 38 topics, 17 KB): what a reader needs to take a row apart; the
# whole legend is ONE line of the docs topic
DOC_TOPIC_LEGEND = ("L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; "
                    "->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document "
                    "holds, who writes it and when: help docs")
DOC_LEGEND = ("L: path type [class] [u=unit] [v=values] [m=meaning]. path: a.b = nested member, [] = list item, [N] = list of N, "
              "{} = any key of a map, [\"k.x\"] = a key that holds a dot (live's m[\"cpu.util_pm\"]), a.<x|y>.b = one row for a.x.b "
              "and a.y.b (members alike in everything else). type: i int, n number, s "
              "string, b bool, x int|str, ? = may be null, o?/l? = the object/list may be null, o = a member as a whole (its note "
              "covers the fields below it), ->NAME = the object's fields are in help doc.defs under NAME. class (privacy): none = "
              "diagnostic, p personal (a report carries it only with the user's consent), s secret (credential: never leaves the "
              "module), own = the class its own row names (its `class` member, or `secret` true). unit: the name's suffix says it "
              "(the units line above); u= = another unit; neither = none (a count, an id, a code). A time point's clock (monotonic "
              "or epoch) is in its m= where known. A doc topic's second line: src = where to read it; key K = the fields are "
              "under member K of the envelope {schema, tool, version, pid, uptime_s, updated_s, K:{...}}; bare = they are the "
              "whole document.")


PATH_TOK = re.compile(r"(\[\d*\])|([A-Za-z0-9_]+)|(.)", re.S)


def fold_rows(lines):
    """ROWS THAT DIFFER IN ONE NAME ARE ONE ROW (W1210: omci_stats listed me.2.create … me.other.err, 52 rows that say "int" 52
    times; live's m["gem.0.rx_kbps"][] … 16 rows): a run of consecutive rows equal in everything after the path and in every
    word of the path but one becomes `a.<x|y|z>.b REST`. A word = a member name or a part of a quoted key between its dots;
    a list size ([2]) is none. Repeated until nothing folds, so two positions fold (me.<7|47>.<create|delete>). The order of
    the rows is kept; the gate and every reader expand `<…>` back"""
    rows = []
    for l in lines:
        p, _, rest = l.partition(" ")
        toks = [(m.group(2) is not None, m.group(0)) for m in PATH_TOK.finditer(p)]
        rows.append((toks, rest))

    def once(rows):
        out, i, n = [], 0, 0
        while i < len(rows):
            t0, r0 = rows[i]
            best = None
            for pos in range(len(t0)):
                if not t0[pos][0]:
                    continue
                alts, k = [t0[pos][1]], i + 1
                while k < len(rows):
                    t1, r1 = rows[k]
                    if (r1 != r0 or len(t1) != len(t0) or t1[:pos] != t0[:pos] or t1[pos + 1:] != t0[pos + 1:] or
                            not t1[pos][0] or t1[pos][1] in alts):
                        break
                    alts.append(t1[pos][1])
                    k += 1
                if len(alts) >= 2 and (best is None or len(alts) > len(best[1])):
                    best = (pos, alts, k)
            if best:
                pos, alts, k = best
                # (the folded token is no word any more: it never folds again, the other positions of the row may)
                out.append((t0[:pos] + [(False, "<%s>" % "|".join(alts))] + t0[pos + 1:], r0))
                n += 1
                i = k
            else:
                out.append(rows[i])
                i += 1
        return out, n
    while True:
        rows, n = once(rows)
        if not n:
            break
    return ["".join(t for _, t in toks) + (" " + rest if rest else "") for toks, rest in rows]


RUN_DIR = "/var/run/omci-ng/"


def is_under(path, prefixes):
    """path is one of prefixes or a member below one (a.b under a; a[] under a; never a_b under a)"""
    return any(path == p or (path.startswith(p) and path[len(p)] in ".[{") for p in prefixes)


def with_member_rows(rows, notes, where):
    """EVERY NOTE IS PRINTED (W1210: 19 notes of the doc file sat on a member with no row — a plain object, a list: tv's
    igmp.failed_why, the profile's presented[] / facts[] / changes[] — and never reached a reader). Such a note gets a row of its
    own, `PATH o` (the member as a whole), before the member's first field. A note that names no member of the listed rows is a
    mistake of the doc file: the generator stops"""
    have = {r[0] for r in rows}
    out = list(rows)
    for p in notes:
        if p in have:
            continue
        at = next((i for i, r in enumerate(out) if is_under(r[0], [p])), None)
        if at is None:
            raise SystemExit("gen_ref: %s: the note on %r names no listed member" % (where, p))
        out.insert(at, (p, "o", None))
    return out


def doc_table():
    """(name, file stem or None, src) per live status document — the ONE naming of get doc:NAME (TASKS #702 item 1: the topics said
    doc.ngd_events while get read the file name doc:events). A src under /var/run/omci-ng named NAME-ish.json is a file get reads;
    any other src (a command, a ubus call, a name with a dot of its own) is no file"""
    S, DOC = schema()
    out = []
    for tool in S["tools"]:
        if tool in DOC.get("retired", {}):
            continue
        src = DOC["tools"][tool]["src"]
        m = re.match(re.escape(RUN_DIR) + r"([a-z0-9_]+)\.json$", src)
        out.append((tool, m.group(1) if m else None, src))
    return out


def doc_topics(S, DOC):
    units = DOC["units"]
    tools = DOC["tools"]
    defs_used = set()
    topics = []
    index = ["L: doc fields age=yes|no src | writer | cadence | what it holds. NAME (the first word) is the one name of a document: "
             "omng agent get doc:NAME reads it when src is a file under /var/run/omci-ng, and help doc.NAME lists its fields (legend "
             "below); another src = where it comes from (a command: omng agent inspect -- PROGRAM; the minute history: omng agent "
             "live). age=yes: the document carries updated_s (monotonic s when written) and pid (its envelope's, or a bare "
             "document's own), so get doc: answers age_s (seconds since written) and writer_running; age=no: both null."]
    for tool in S["tools"]:
        if tool in DOC.get("retired", {}):
            continue
        t = tools[tool]
        rows, inl = [], []
        walk(S["tools"][tool], "", S, rows, set(), 12, inl)
        defs_used |= {r[1][2:] for r in rows if r[1].startswith("->")}
        # the notes: the tool's own, and those of a shared object inlined here (the tool's own win)
        notes = {}
        for at, name in inl:
            for p, n in DOC.get("defs", {}).get(name, {}).items():
                notes[at if not p else (at + "." + p if at else p)] = n
        notes.update(t.get("fields", {}))
        rows = with_member_rows(rows, notes, "doc." + tool)
        bare = tool in S["bare"]
        # age: an envelope's updated_s, or a bare document's own top-level updated_s (W1007: the Service Map's header)
        aged = not bare or "updated_s" in S["tools"][tool]
        # the catalogue row says what the document holds (W1210: docs listed 37 documents without a word on any — the word was
        # in each topic); the topic keeps the source alone: the meaning, the writer and the cadence are the catalogue's
        nfields = sum(1 for r in rows if r[1] != "o")       # (a member row carries a note, it is no field)
        index.append("%s %d age=%s %s | %s | %s | %s" % (tool, nfields, "yes" if aged else "no", t["src"], t["w"], t["cad"], t["m"]))
        lines = [DOC_TOPIC_LEGEND, "src %s | %s" % (t["src"], "bare" if bare else "key " + tool)]
        for path, ty, c in rows:
            lines.append(field_rec(path, ty, c, units, notes))
        lines[2:] = fold_rows(lines[2:])
        topics.append({"name": "doc." + tool, "scope": "fields", "lines": lines})
    retired = DOC.get("retired", {})
    if retired:
        index.append("retired (no producer on this image; older reports only): " + " ".join(sorted(retired)))
    dl = [DOC_TOPIC_LEGEND]
    for name in sorted(defs_used):
        rows = []
        walk(S["defs"][name], "", S, rows, set(), 10 ** 6)
        # (the rows and the notes under the object's name: the notes were looked up by the bare path and never found — W1210)
        rows = [("%s.%s" % (name, p) if p else name, ty, c) for p, ty, c in rows]
        notes = {("%s.%s" % (name, p) if p else name): n for p, n in DOC.get("defs", {}).get(name, {}).items()}
        rows = with_member_rows(rows, notes, "doc.defs")
        for path, ty, c in rows:
            dl.append(field_rec(path, ty, c, units, notes))
    dl[1:] = fold_rows(dl[1:])
    if defs_used:
        topics.append({"name": "doc.defs", "scope": "shared objects the doc.* topics point at (->NAME)", "lines": dl})
    unit_line = "units by name suffix (int/number fields): " + " ".join("_%s=%s" % (k, v) for k, v in units.items())
    return index + [unit_line, DOC_LEGEND.replace("L: ", "fields legend: ", 1)], topics


# ------------------------------------------------------------------------------------------------------------ the events
EVENT_RING = {"ploam": ("ngd_events", "timeline[]"), "ploam_msg": ("ngd_events", "ploam[]"), "alarm": ("ngd_events", "alarms[]"),
              "link": ("ngd_events", "link[]"), "optic": ("ngd_events", "optic_states[]")}
EVENT_RING_WHAT = {"ploam": "the PLOAM O-state timeline (help terms: ostate)",
                   "ploam_msg": "a PLOAM message (help terms: ploam.down / ploam.up), from the 48-entry ring and the ones it pushed "
                                "out near a state change; count / last_ms = a run of the same message"}
# a document's records as events (ag_events.c read_drops): their SCALAR members but mono_ms (the event's t_ms) and wall (the event's
# own); the lists inside a record are the document's (get doc:TOOL)
EVENT_DOC = {"drop": ("drops", "records", "a frozen drop record (one per exit from O5 or host-link drop, kept apart from every "
                                          "ring): its summary; the PLOAM messages, alarms, OMCI and samples of its window: get doc:drops")}
EVENT_DOC_SKIP = ("mono_ms", "wall")
EVENT_DROP = ("mono_ms", "elapsed_ms", "driver_ms")   # ag_events.c read_ring: the time is t_ms; the driver's stamp is driver_mono_ms
EVENT_OWN = {          # kind: (its fields beside t_ms and kind, what it is) — the fields agent_ref_check.py compares with ag_events.c
    "boot": ([], "this boot (t_ms 0)"),
    "mib_reset": (["seq", "by"], "the OLT reset the MIB; seq = its record number in trace; by olt"),
    "mib_upload": (["seq", "phase"], "the OLT started a MIB upload; phase begin"),
    "refused": (["seq", "class", "inst", "action", "result", "class_name", "action_name", "result_name", "count"],
                "omcid answered with a result other than 0 (help terms: omci.action / omci.result); the same (class,action,result) "
                "within 2 s is one event with count"),
    "omcid_start": (["pid", "start", "mib_loaded", "mib_error", "running"], "the running omcid's start (omcid.json start.mono_ms, "
                    "stored once); running = still alive; an earlier omcid of this boot (start restart / respawn) is in lost[]"),
    "agent": (["id", "record", "phase", "by", "note", "changes_n", "outcome", "verdict", "by_close", "why", "action", "rc", "doors_n"],
              "the agent API's own record: record experiment|action|run, phase started|joined|closed (experiment) or done "
              "(action, run); started: by note changes_n · joined: changes_n · closed: outcome verdict by_close why changes_n · "
              "done: action rc by note doors_n"),
}


def event_kinds():
    src = read(P("src/agent/ag_events.c"))
    m = re.search(r"static const char \*const KIND\[K_N\] = \{([^}]*)\}", src)
    return re.findall(r'"([a-z_]+)"', m.group(1))


def topic_events(S, units, DOC):
    out = ["L: kind fields: meaning. Every event: t_ms (ms of this boot's monotonic clock, stored by its source: an event never "
           "changes), kind and wall (t_ms on the wall clock, UTC, through the clock of the reply: help exit clock); a source's own "
           "`kind` member is renamed type. cursor = \"BOOT8.T_MS.K\" (K = rank among same-time events; BOOT8.T_MS.0 = from moment "
           "T_MS). The rings keep their newest 32 entries (PLOAM messages 48 + 32 kept near state changes, optic 8), the OMCI "
           "recording its newest records: lost[] says, per kind, what its source no longer holds (dropped, from_t_ms)."]
    for k in event_kinds():
        if k in EVENT_DOC:
            tool, sub, what = EVENT_DOC[k]
            spec = S["tools"].get(tool, {}).get(sub)
            if not spec:
                out.append("%s: %s (no %s document on this image)" % (k, what, tool))
                continue
            fields = []
            for f, v in spec[1].items():
                if isinstance(v, str) and not v.startswith("$") and f not in EVENT_DOC_SKIP:
                    ty, _ = leaf_type(v)
                    note = DOC["tools"][tool].get("fields", {}).get("%s[].%s" % (sub, f)) or {}
                    extra = unit_of(f, ty, units, note) or note.get("v") or ""
                    fields.append("%s:%s%s" % (f, ty, ("(" + extra + ")") if extra else ""))
            out.append("%s %s: %s; entry of %s %s[] (help doc.%s)" % (k, " ".join(fields), what, tool, sub, tool))
            continue
        if k in EVENT_RING:
            tool, sub = EVENT_RING[k]
            rows = []
            spec = S["tools"][tool]
            for part in sub.rstrip("[]").split("."):
                spec = spec[part]
            walk(spec[1] if isinstance(spec, list) else spec, "", S, rows, set(), 10 ** 6)
            fields, nested = [], set()
            for path, ty, c in rows:
                top = re.split(r"[.\[]", path, 1)[0]
                if top != path:               # a member of a nested object (ploam's credential): the object, once
                    if top not in nested and top not in EVENT_DROP:
                        nested.add(top)
                        fields.append("%s:o" % top)
                    continue
                if path in EVENT_DROP or c is None:
                    continue
                name = "type" if path == "kind" else path
                note = DOC["tools"][tool].get("fields", {}).get(sub + "." + path) or {}
                u = unit_of(path, ty, units, note)
                extra = u or note.get("v") or ""
                fields.append("%s:%s%s" % (name, ty, ("(" + extra + ")") if extra else ""))
            what = EVENT_RING_WHAT.get(k)
            out.append("%s %s: %sentry of %s %s (help doc.%s)" % (k, " ".join(fields), what + "; " if what else "", tool, sub, tool))
        else:
            fields, what = EVENT_OWN.get(k, ([], "UNDOCUMENTED: add it to gen_ref.py EVENT_OWN"))
            out.append("%s%s: %s" % (k, "".join(" " + f for f in fields), what))
    return out


# --------------------------------------------------------------------------------------------------------- the assistant
REF_PAT = re.compile(r"\s*\((?:[^()]*(?:TASKS|W\d{3}|#\d|§|r\d{3}|E\d\b|FD\d|IO\d|MT\d|D\d\d)[^()]*)\)")
TAIL = re.compile(r"\s+—\s+.*$")


def plain(t, tail=True):
    """t without backticks, § numbers, reference parentheses (REF_PAT) and **; with tail, also a trailing " — …" (the
    maintainer's note after a dash in the option and document texts). The assist topic passes tail=False: in CODES.md a " — " is
    part of the meaning (W1029: "Visible to the OLT — the module re-registers", a fix's " — 3: ask …", a result's reason)."""
    t = re.sub(r"\s*§\d+(\.\d+)*", "", t.replace("`", ""))
    prev = None
    while prev != t:
        prev = t
        t = REF_PAT.sub("", t)
    if tail:
        t = TAIL.sub("", t)
    t = re.sub(r"\s*\(\s*\)", "", t)
    t = re.sub(r"\*\*", "", t)
    return re.sub(r"\s+", " ", t).strip()


def first_sentence(t, tail=True):
    """plain(t)'s first sentence: up to the first . ! ? followed by a space or the end, OUTSIDE parentheses (a "." inside one —
    "e.g." — never ends it); the whole text when it has none"""
    t = plain(t, tail)
    depth = 0
    for i, ch in enumerate(t):
        depth += ch == "("
        depth -= ch == ")" and depth > 0
        if ch in ".!?" and not depth and (i + 1 == len(t) or t[i + 1].isspace()):
            return t[:i + 1]
    return t


def code_texts(cell, codes):
    """{code: its text} of a CODES.md cell that several codes share (`bad-fix` · `internal`): the shared text for each, and a
    "(`CODE` also: TEXT)" note only in CODE's text, as "(also: TEXT)" (W1029: the note had gone to every code of the row)"""
    notes = dict(re.findall(r"\(`([a-z_][a-z_0-9.-]*)` also: ([^()]*)\)", cell))
    base = re.sub(r"\s*\(`[a-z_][a-z_0-9.-]*` also: [^()]*\)", "", cell)
    return {c: plain(base, False) + (" (also: %s)" % plain(notes[c], False) if c in notes else "") for c in codes}


def md_rows(text, start, end):
    sect = text[text.index(start):text.index(end) if end else len(text)]
    rows = []
    for line in sect.splitlines():
        if line.startswith("|") and not line.startswith("|---") and not re.match(r"\|\s*(code|meaning|risk|field)\b", line):
            rows.append([c.strip() for c in line.strip().strip("|").split(" | ")])
    return rows


def codes_of(cell):
    return re.findall(r"`([a-z_][a-z_0-9-]*(?:\.[a-z_0-9]+)?)`", cell)


def topic_assist():
    md = read(P("src/assist/CODES.md"))
    out = ["L: kind code level [stage] | text [| fix: KIND · TIER · RISK · LABEL · EFFECT (finding)]. Run omci_assist --json: stages[] {id,state,code,facts}, "
           "findings[] {id,code,severity,stage,facts,evidence[],fix,quiet}. stage levels: ok warn err wait unknown; finding severity err "
           "warn info; quiet true = the finding only explains how the module answers the OLT as the operator's own device would "
           "(omcid.persona, omcid.accepted, omci.other_refused when every refusal is harmless): no fault, nothing to do. A refusal "
           "line below with harmless=yes has no effect on the services. omci_assist apply ID = apply a finding's fix (a trial of its "
           "own: omci_assist undo ID); prefer it."]
    stage_sect = md[md.index("## 1. Stage codes"):md.index("## 2. Finding codes")]
    for line in stage_sect.splitlines():
        if line.startswith("| `"):
            c = [x.strip() for x in line.strip().strip("|").split(" | ")]
            code = codes_of(c[0])[0]
            out.append("stage %s %s | %s" % (code, plain(c[1]).replace(" ", ""), first_sentence(c[2], False)))
    for c in md_rows(md, "## 2. Finding codes", "## 3. Evidence codes"):
        code = codes_of(c[0])[0]
        raw = c[1].replace("`", "").replace("**", "")
        sev, stage = raw.split()[0], raw.rsplit(" · ", 1)[-1].split()[0] if " · " in raw else "-"
        fix = re.sub(r"\s*\([^()]*\)", "", plain(c[4], False)) if len(c) > 4 else "-"
        out.append("finding %s %s %s | %s | %s" % (code, sev, stage, first_sentence(c[3].split(" · ")[0], False), fix))
    for c in md_rows(md, "## 3. Evidence codes", "## 4. Fix label codes"):
        out.append("evidence %s - | %s" % (codes_of(c[0])[0], first_sentence(c[2], False)))
    for c in md_rows(md, "## 4. Fix label codes", "## 5. Risk codes"):
        out.append("label %s - | %s" % (codes_of(c[0])[0], first_sentence(c[1], False)))
    for c in md_rows(md, "## 5. Risk codes", "## 6. Fix results"):
        out.append("risk %s %s | %s" % (codes_of(c[0])[0], plain(c[1]).replace(" ", ""), first_sentence(c[2], False)))
    for c in md_rows(md, "## 6. Fix results", "## 7. Refusal meanings"):
        for code, text in code_texts(c[2], codes_of(c[0])).items():
            out.append("result %s ok=%s | %s" % (code, plain(c[1]), text))
    for c in md_rows(md, "## 7. Refusal meanings", None):
        out.append("refusal %s harmless=%s | %s" % (codes_of(c[0])[0], plain(c[1]), first_sentence(c[3], False)))
    return out


# ------------------------------------------------------------------------------------------------- generated small parts
def ag_h():
    return read(P("src/agent/ag.h"))


def topic_exit():
    h = ag_h()
    out = []
    for m in re.finditer(r"AG_\w+ = (\d+),?\s*/\* (.*?) \*/", h):
        out.append("%s %s" % (m.group(1), m.group(2)))
    return out


def defines(path, pat):
    return {m.group(1): m.group(2) for m in re.finditer(r"#define (%s)\s+(\d+)u?" % pat, read(path))}


def topic_safety():
    t = defines(P("src/agent/ag_timer.c"), r"AG_\w+")
    uc = read(P("src/agent/agent.uc"))
    rev = re.search(r"DEFAULT_REVERT_S = (\d+), MAX_REVERT_S = (\d+)", uc)
    fx = read(P("src/assist/fixes.uc"))
    att = {k: int(re.search(r"\b%s = (\d+)[,;]" % k, fx).group(1))
           for k in ("ACCEPTED_ACK", "REFUSED_WARN", "REFUSED_ACK", "COOLDOWN_S", "HELD_S", "REJECT_K")}
    att["PASSWORD_WINDOW_MS"] = int(re.search(r"\bPASSWORD_WINDOW_MS = (\d+);", read(P("src/assist/diagnose.uc"))).group(1))
    cred = sorted(re.findall(r"'((?:uci|env):[\w.]+)': true", uc[uc.index("const CRED"):uc.index("const HIDDEN_ONLY")]))
    hidden = sorted(re.findall(r"'((?:uci|env):[\w.]+)': true", uc[uc.index("const HIDDEN_ONLY"):uc.index("const NO_STOP")]))
    dt = door_table(uc)
    out = []
    for d in dt["doors"]:
        n = d["name"]
        out.append("door %s %s" % (n, d["what"]))
        out.append("ask.%s %s" % (n, dt["ask"][n]))
        out.append("door.%s.trial %s" % (n, "yes: try passes it with --accept-one-way=%s (the old value stored and read back before the "
                                            "write)" % n if d["trial"] else "no: try refuses it (rc 6 refused, the error gives the run "
                                            "command); run passes it with --accept-one-way=%s" % n))
        if d["env"]:
            out.append("door.%s.env try env:NAME for NAME matching (anchored): %s%s" % (n, " ".join(d["env"]), " — and every script the "
                       "boot command runs (run NAME, followed from bootcmd / preboot / altbootcmd in the module's own settings)"
                       if n == "slot" else ""))
        for var, codes, why in d["value"]:
            out.append("door.%s.value try env:%s=V when the boot loader checker (config_onu uboot_check) finds %s: %s; a checker that "
                       "cannot judge the value counts as the door" % (n, var, " / ".join(codes), why))
        for gate, opt, var, why in d["uci"]:
            pkg = gate.split(".")[0]
            out.append("door.%s.uci try uci:%s / uci:%s (%s) — when %s would get ANOTHER value, from the import the change arms or "
                       "the one its revert re-arms (an import of the value in place writes nothing: no door); while such an import is "
                       "pending also any try that commits %s, and any run; the trial keeps %s's old value as a change of its own, its "
                       "revert restores it" % (n, gate, opt, why, var, pkg, var))
        for opt, pat, why in d["item"]:
            out.append("door.%s.item try uci:%s when an item added or removed matches %s: %s" % (n, opt, pat, why))
        if d["run"]:
            out.append("door.%s.run %s" % (n, " · ".join(w for p_, w in d["run"])))
    out.append("door.run run -- COMMAND reaches door.DOOR.run (a best-effort scan of its words); run -- fw_setenv NAME [VALUE]: "
               "NAME's door from the env and value lines above, as try would judge env:NAME=VALUE")
    out.append("owner_only %s.* (try uci:%s.SEC.OPT, a run command naming %s): refused rc 6 — %s" % (dt["owner"], dt["owner"],
               dt["owner"], dt["owner_sentence"]))
    for cls, what in (("env", "the boot loader variables are read before it runs; revert EID restores every one it changed"),
                      ("config", "the /etc/config files are read before it runs; revert EID restores every one it changed, created or "
                                 "removed"),
                      ("cancel", "revert EID runs the same program's reset --cancel")):
        ws = sorted({w for c, w in dt["save"] if c == cls})
        if ws:
            out.append("run.save.%s %s: %s" % (cls, what, " · ".join(ws)))
    return out + [
        "trial.default %s s (omci_agent.main.revert_after); longest %s s (main.max_revert_after); --revert-after / extend --by inside it" %
        rev.groups(),
        "revert.deadline the trial's time ran out without confirm (--keep-if-held: verdict held/better keeps it)",
        "revert.omcid omcid not running for %s s while it ran at the apply, or %s new omcid processes" % (t["AG_OMCID_DOWN_S"], t["AG_OMCID_RESTARTS"]),
        "revert.o5 the line was in O5 at the apply, left it, not back within %s s" % t["AG_O5_GRACE_S"],
        "revert.o1 the line sits in O1 (no downstream sync: no light reaches the module, or its optics) for %s s without a break, once "
        "it was synced (O2-O7) at the apply or since: reverted at once, whatever the trial changed (the OLT cannot put a module in "
        "O1, and a revert in O1 costs no attempt); O2-O4 never trigger it (that is the OLT's pace: some take minutes)" % t["AG_O1_S"],
        "revert.reset_loop %s or more OLT MIB resets within %s s after the change settled, on a line that had no reset loop before "
        "it (fewer than %s OLT MIB resets in omcid's recording in the %s s before the apply). A line already looping is never "
        "reverted early for looping on: its verdict says better or same" % (t["AG_RESETS_LOOP"], t["AG_RESETS_WINDOW_S"],
                                                                           t["AG_RESETS_LOOP"], t["AG_RESETS_WINDOW_S"]),
        "revert.heartbeat --heartbeat S: no omng agent call for S s",
        "revert.retry a failed revert is retried 3 times (10, 30, 60 s), then left revert-failed for the next boot",
        "verdict.settle the change settles %s s after the first O5 that follows the apply (and the omcid restart it causes): the OLT "
        "MIB resets before that are the re-registration's own and the loop the line may already have been in, never counted. held = "
        "in O5 at the apply and now, no reset since it settled; better = a reset loop before (its rate from omcid's recording) stopped "
        "or slowed to at most half, judged once the old rate would have brought 2 resets (at least %s s after settling), in O5 now — "
        "or not in O5 at the apply, in O5 for %s s, no reset since it settled; same = the loop goes on; a trial closed before a "
        "verdict while settling is too-short. Written every 10 s (status: open.verdict)" % (t["AG_SETTLE_S"], t["AG_SETTLE_S"],
                                                                                         t["AG_BETTER_S"]),
        "attempts.verdict each attempt's outcome, judged from the line's record after it (the module's own leave, down to O0/O1, "
        "starts it; omci_assist --json attempts[] lists them)",
        "attempts.window each outcome is decided over the whole %d s after the attempt, by persistence and the final result — never by "
        "the first event: an OLT may reject a correct credential for a few discovery windows, then admit it (seen: a Nokia, 3)" %
        att["COOLDOWN_S"],
        "attempts.state.accepted at any point in the window an O5 held %d s with the OLT's OMCI in it, also after rejections" % att["HELD_S"],
        "attempts.state.refused the window ended with no acceptance and at least one real rejection: a Deactivate_ONU-ID / "
        "Disable_Serial_Number for the module within %d s after its upstream Password (events: ploam), the OLT's LOID verdict 2/3/4 "
        "(doc:olt_requests logical_id_check), or O7" % (att["PASSWORD_WINDOW_MS"] // 1000),
        "attempts.state.unknown the window ended with neither (or no record to judge it): counted with the accepted ones",
        "attempts.state.pending the window has not ended, no acceptance yet (rejections so far decide nothing)",
        "attempts.accepted %d accepted (or pending, unknown) in 24 h are free; the %dth needs --i-understand (rc 3 attempt-limit, limit "
        "accepted)" % (att["ACCEPTED_ACK"] - 1, att["ACCEPTED_ACK"]),
        "attempts.refused after %d refused in 24 h a warning; after %d the next needs --i-understand (rc 3 attempt-limit, limit "
        "refused): some operators block a line after %d refused attempts" % (att["REFUSED_WARN"] - 1, att["REFUSED_ACK"] - 1,
                                                                              att["REFUSED_ACK"]),
        "attempts.cooldown every re-registration of yours (try, revert, do, the timer's revert at the deadline) waits for the previous "
        "one's outcome: until it is accepted or %d s have passed, rc 3 attempt-limit, limit cooldown, retry_in_s = seconds left (wait, "
        "or --i-understand after the owner agreed); taking back a change the OLT refused goes at once; the owner's own changes in LuCI "
        "are never held" % att["COOLDOWN_S"],
        "revert.refused_credentials a trial that changes a credential (the serial, the PLOAM password, the LOID pair) reverts after %d "
        "CONSECUTIVE real rejections with no acceptance between them (one more than the 3 windows a Nokia rejected a correct password "
        "for; a CTC OLT rejecting a wrong one every ~10 s reaches it in ~40 s), or at O7; never for not being admitted yet: its O5 "
        "grace is %d s, not %s" % (att["REJECT_K"], int(t["AG_CRED_GRACE_S"]), t["AG_O5_GRACE_S"]),
        "ask.accepted %s" % dt["ask"]["accepted"],
        "ask.refused %s" % dt["ask"]["refused"],
        "ask.cooldown %s" % dt["ask"]["cooldown"],
        "credentials (value never in history / agent.json; shown (hidden); a change counts as an attempt, but %s's — no registration "
        "reads them at once): " % " / ".join(hidden) + " ".join(cred),
    ]


JS_STR = r"'((?:[^'\\]|\\.)*)'"


def js_unq(t):
    """a single-quoted ucode string's text: \\X -> X"""
    return re.sub(r"\\(.)", r"\1", t)


def door_table(uc):
    """agent.uc's door table (between "// <door table" and "// </door table>"): DOORS — one entry per door, by EFFECT (what,
    trial, env, value, uci, item, run) —, OWNER_ONLY + OWNER_SENTENCE (the latter from just below the block), RUN_SAVE and ASK (what the
    owner is told: a row per door and per attempt limit, TASKS #678)"""
    blk = uc[uc.index("// <door table"):uc.index("// </door table>")]
    S = JS_STR
    doors = []
    for m in re.finditer(r"^\t(\w+): \{\n(.*?)^\t\}", blk[blk.index("const DOORS = {"):blk.index("const OWNER_ONLY")], re.M | re.S):
        b = m.group(2)
        what = re.search(r"^\t\twhat: " + S + ",$", b, re.M)
        trial = re.search(r"^\t\ttrial: (true|false),$", b, re.M)
        env = re.search(r"^\t\tenv: \[(.*?)\],$", b, re.M | re.S)
        val = re.search(r"^\t\tvalue: \[(.*?)\],$", b, re.M | re.S)
        uci = re.search(r"^\t\tuci: \[(.*?)\],$", b, re.M | re.S)
        item = re.search(r"^\t\titem: \[(.*?)\],$", b, re.M | re.S)
        run = re.search(r"^\t\trun: \[\n(.*?)^\t\t\]$", b, re.M | re.S)
        if not (what and trial and env and val and uci and item and run):
            raise SystemExit("gen_ref: agent.uc's door %s could not be read" % m.group(1))
        doors.append({
            "name": m.group(1), "what": js_unq(what.group(1)), "trial": trial.group(1) == "true",
            "env": [js_unq(x) for x in re.findall(S, env.group(1))],
            "value": value_rows(val.group(1)),
            "uci": [tuple(js_unq(x) for x in re.findall(S, row)) for row in re.findall(r"\[ ('.*?') \]", uci.group(1))],
            "item": [tuple(js_unq(x) for x in re.findall(S, row)) for row in re.findall(r"\[ ('.*?') \]", item.group(1))],
            "run": [tuple(js_unq(x) for x in re.findall(S, row)) for row in re.findall(r"^\t\t\t\[ (.*) \],?$", run.group(1), re.M)],
        })
    owner = re.search(r"^const OWNER_ONLY = " + S + ";$", blk, re.M)
    sent = re.search(r"^const OWNER_SENTENCE = ((?:" + S + r"(?: \+\n\t)?)+);$", uc, re.M)
    save_b = blk[blk.index("const RUN_SAVE"):]
    triple = r"\[ '(\w+)', " + S + ", " + S + r" \]"
    save = [(m.group(1), js_unq(m.group(3))) for m in re.finditer(triple, save_b[:save_b.index("const ASK")])]
    ask_b = blk[blk.index("const ASK = {"):]
    ask = {m.group(1): js_unq(m.group(2)) for m in re.finditer(r"^\t(\w+): " + S + ",?$", ask_b, re.M)}
    if (len(doors) < 4 or not owner or not sent or not save or any(len(r) != 2 for d in doors for r in d["run"]) or
            any(len(r) != 4 for d in doors for r in d["uci"]) or any(len(r) != 3 for d in doors for r in d["item"]) or
            set(ask) != {d["name"] for d in doors} | {"accepted", "refused", "cooldown"}):
        raise SystemExit("gen_ref: agent.uc's door table could not be read (every door and every attempt limit needs its ASK row)")
    return {"doors": doors, "owner": owner.group(1), "save": save, "ask": ask,
            "owner_sentence": "".join(js_unq(x) for x in re.findall(S, sent.group(1)))}


def value_rows(text):
    """DOORS[d].value: [ [ 'VARIABLE', [ 'FINDING', ... ], 'WHAT' ], ... ] -> [(variable, [findings], what)]"""
    S = JS_STR
    out = []
    for m in re.finditer(r"\[ " + S + r", \[ (.*?) \], " + S + r" \]", text):
        out.append((js_unq(m.group(1)), [js_unq(x) for x in re.findall(S, m.group(2))], js_unq(m.group(3))))
    return out


def topic_inspect(reads):
    return ["%s %s | %s" % (r["name"], r["args"] or "-", r["shows"]) for r in reads]


def topic_rpcd():
    r = read(P("src/agent/rpcd/omci.agent"))
    acls = json.load(open(P("src/agent/rpcd/omci-agent.json")))
    acl, tok = acls["omci-agent"], acls["omci-agent-token"]
    rd, wr = set(acl["read"]["ubus"]["omci.agent"]), set(acl["write"]["ubus"]["omci.agent"])
    tok_m = set(tok["read"]["ubus"]["omci.agent"]) | set(tok["write"]["ubus"]["omci.agent"])
    read_v = re.findall(r"'(\w+)'", re.search(r"const READ = \[([^\]]*)\]", r).group(1))
    write_v = re.findall(r"'(\w+)'", re.search(r"const WRITE = \[([^\]]*)\]", r).group(1))
    acl_of = lambda v: "read" if v in rd else "write" if v in wr else "-"           # noqa: E731
    # (W1022 27: `page` was listed and then denied — only what this login can call is listed)
    tr = set(tok["read"]["ubus"]["omci.agent"])
    out = ["methods read (this login): %s" % " ".join(v for v in read_v if v in tr and acl_of(v) == "read"),
           "methods write (this login; recorded): %s" % " ".join(v for v in write_v if v in tok_m and v not in tr),
           "method VERB params {args:[WORD...] (<= 64 strings), stdin?:TEXT}: runs omng agent VERB --json WORD... ; reply = its "
           "--json object + rc"]
    return out


def topic_files():
    h = ag_h()
    rows = []
    want = {"AG_OPEN": "the open experiment: every change's OLD and NEW value in clear, state, deadline (flash)",
            "AG_HISTORY": "one line per closed experiment / action / command (no credential value; rotated at 16 KiB)",
            "AG_OLD_DIR": "a confirmed experiment's record (revert EID restores it); oldest pruned past 32 KiB",
            "AG_DOC": "the experiment log as a status document (help doc.agent)",
            "AG_GUIDE": "this reference",
            "AG_ASSIST_STATE": "the re-registration attempts of the last 24 h, shared with the Connection assistant",
            "AG_LOGGER_GUIDE": "how to read a logger report"}
    defs = {}
    for m in re.finditer(r"#define (AG_\w+)\s+(.+)", h):
        defs[m.group(1)] = m.group(2).strip()

    def expand(v):
        parts = []
        for tok in re.findall(r'"[^"]*"|AG_\w+', v):
            parts.append(tok.strip('"') if tok.startswith('"') else expand(defs[tok]))
        return "".join(parts)
    for k, what in want.items():
        rows.append("%s %s" % (expand(defs[k]), what))
    return rows


def topic_terms():
    ev = read(P("src/omci_ngd/ngd_ev.c"))
    out = []
    for dirn, var in (("ploam.down", "ds_names"), ("ploam.up", "us_names")):
        names = re.findall(r'"([^"]+)"', re.search(r"static const char \*const %s\[\] = \{(.*?)\};" % var, ev, re.S).group(1))
        out.append("%s %s" % (dirn, " ".join("%d=%s" % (i, n) for i, n in enumerate(names) if i)))
    ost = re.findall(r'"([^"]+)"', re.search(r"static const char \*const opt_states\[\] = \{(.*?)\};", ev, re.S).group(1))
    out.append("optic.state " + " ".join("%d=%s" % (i, n) for i, n in enumerate(ost)))
    td = read(P("src/trace/trace_dec.c"))
    types = re.findall(r'\[(\d+)\] = "([^"]+)"', re.search(r"type_names\[32\] = \{(.*?)\};", td, re.S).group(1))
    out.append("omci.action " + " ".join("%s=%s" % (i, n.replace(" ", "_")) for i, n in types))
    res = re.search(r"result_names\[16\] = \{(.*?)\};", td, re.S).group(1)
    items = [x.strip() for x in res.replace("\n", " ").split(",") if x.strip()]
    out.append("omci.result " + " ".join("%d=%s" % (i, x.strip('"').replace(" ", "_")) for i, x in enumerate(items) if x != "NULL"))
    return out


def topic_me():
    td = read(P("src/trace/trace_dec.c"))
    body = re.search(r"class_names\[\] = \{(.*?)\};", td, re.S).group(1)
    return ["%s %s" % (m.group(1), m.group(2)) for m in re.finditer(r'\{ (\d+), "([^"]+)" \}', body)]


def topic_targets(verbs):
    return [
        "uci:CFG[.SEC[.OPT]] get,try a UCI package / section / option (/etc/config); reply exists, value, secret, key (the option's facts)",
        "key:CFG.SEC.OPT get the option's registry facts: effect owner trigger secret note format meaning default also[] reader known "
        "(help keys)",
        "env:NAME get,try one U-Boot variable (fw_printenv); env:* = all",
        "me:CLASS[.INST[.ATTR]] get omcid's MIB: one ME (me.get) or every instance of a class with values (mib.dump); numbers; ATTR 1-16",
        "service:NAME get,try a procd service: init_script, state (running|stopped|crash-loop or stopped), instances, running, procd",
        "driver:onu|optic VERB [ARGS] get a driver CLI GETTER (its name ends in g); the words after it up to the next option or target",
        "file:PATH get an absolute path, up to 64 KiB; /proc/driver/onu/{gtc,gtc_clear,merge} need --read-clears",
        "proc:[NAME] get the processes, from /proc (none started): value {processes, kernel_threads (counted, not listed), cut, "
        "list[]{pid, ppid, name, state (the kernel's letter: R running, S sleeping, D waiting on I/O, Z ended and not reaped, T "
        "stopped), threads, rss_kb, vsz_kb (memory held / mapped), cpu_ms (CPU time since it started), age_s (since it started; "
        "small beside the uptime = restarted), cmd}}, largest rss_kb first; proc:NAME = only those named NAME (exists false: none)",
        "profile: get,try the module's identity to the OLT: get = doc:omcid persona + writer_running; try: help profile",
        "doc:NAME get a status document by its name in help docs (the first word: doc:ngd_events is events.json) + age_s (seconds "
        "since written, monotonic; null for a bare document: help docs age=no) + writer_running; a name that is not a file says where "
        "it comes from; doc:live adds sample_age_s (its newest sample's age: help docs)",
    ]


# -------------------------------------------------------------------------------------------------------------- profile
def profile_fields():
    """src/common/profile_fields.h PROFILE_FIELDS -> [{id, pclass, me, uci, dev, stk, module, kind, exported}]"""
    h = read(P("src/common/profile_fields.h"))
    body = re.sub(r"/\*.*?\*/", "", h[h.index("PROFILE_FIELDS[] = {"):h.index("#define PROFILE_FIELDS_N")], flags=re.S)
    S = r'(NULL|"(?:[^"\\]|\\.)*")'
    rows = []
    for m in re.finditer(r'\{ "([^"]+)", "([^"]+)", %s, %s, %s, %s, "([^"]*)", "([^"]+)", (true|false) \}' % (S, S, S, S), body):
        v = lambda g: None if m.group(g) == "NULL" else c_strings(m.group(g))     # noqa: E731
        rows.append({"id": m.group(1), "pclass": m.group(2), "me": v(3), "uci": v(4), "dev": v(5), "stk": v(6),
                     "module": m.group(7), "kind": m.group(8), "exported": m.group(9) == "true"})
    if len(rows) < 20 or len(rows) != body.count("{ \""):
        raise SystemExit("gen_ref: src/common/profile_fields.h PROFILE_FIELDS could not be read (%d rows)" % len(rows))
    return rows


# the classes a profile never holds (W1189 §1.1): listed once each, never as a field row
PROFILE_NEVER = ("delivery", "credential", "hardware")


def prow_grammar():
    """src/common/omng_prof_rows.h: {kinds: [(option, KIND, grammar)], actions: [...], facts: [...]} — the option table and the
    fact words from its header comment (the interface every package branches from), the actions from its OMNG_PACT_* enum"""
    h = read(P("src/common/omng_prof_rows.h"))
    kinds = [(m.group(1), m.group(2), re.sub(r"\s*\|\s*", "|", m.group(3).strip()))
             for m in re.finditer(r"^ \*\s+gpon\.onu\.(persona_\w+)\s+OMNG_PROW_(\w+)\s+(\S+(?: \| \S+)*)", h, re.M)]
    acts = [a.lower() for a in re.findall(r"OMNG_PACT_(\w+)", h[h.index("enum { OMNG_PACT_CREATE"):]) if a != "_N"]
    fm = re.search(r"omng_prow_fact_words\(\)\s+((?:\w+ )+\w+)\s*$", h, re.M)
    if len(kinds) != 5 or len(acts) != 8 or not fm:
        raise SystemExit("gen_ref: src/common/omng_prof_rows.h's option table, OMNG_PACT_* or fact words could not be read")
    return {"kinds": kinds, "actions": acts, "facts": fm.group(1).split()}


def profile_reset(rows):
    """the options choosing a profile as the model unsets (`omng profile use NAME`, pf_doc.c pf_plan step 2 — the plan is the
    applet's, W1245): the owner's homes of the model, family and change rows but the base itself and persona_fact (set to the
    profile's recorded family rows, step 3)"""
    return [r["uci"] for r in rows if r["uci"] and r["pclass"] in ("model", "family", "change") and
            r["uci"] not in ("gpon.onu.persona", "gpon.onu.persona_fact")]


def profile_keys(rows):
    """W1230: every identity option (the homes of the label, model, family and change rows — gpon_keys.h GK_OLT): the options a
    dry run's preview hands omcid (src/common/omng_draft.h takes these and no other)"""
    return [r["uci"] for r in rows if r["uci"] and r["pclass"] in ("label", "model", "family", "change")]


def topic_profile():
    rows, g = profile_fields(), prow_grammar()
    out = ["row.%s %s" % (o, gr) for o, _k, gr in g["kinds"]]
    out.append("row.words ACTION %s; FACT %s; SCOPE device|stack; WORD a quirk word (library.json quirks[]); RESULT 0-7|9; "
               "CLASS, INSTANCE 0-65535; MASK 0x0001-0xffff (set get get_next get_current_data set_table); "
               "N 1-16; no blank" % (" ".join(g["actions"]), " ".join(g["facts"])))
    for r in rows:
        if r["pclass"] in PROFILE_NEVER or not r["uci"]:
            continue
        out.append("f %s %s %s | %s | %s" % (r["id"], r["pclass"], (r["uci"] or "-").replace("gpon.onu.", ""), r["me"] or "-",
                                            r["module"]))
    out.append("import.only (no option: an export brings it; get profile: facts[]) %s" % " ".join(
        r["id"] for r in rows if not r["uci"] and r["pclass"] not in PROFILE_NEVER))
    for cls in PROFILE_NEVER:
        out.append("never.%s %s" % (cls, " ".join((r["uci"] or r["id"].split(".", 1)[-1]).replace("gpon.onu.", "")
                                                 for r in rows if r["pclass"] == cls)))
    out.append("reset %s" % " ".join(u.replace("gpon.onu.", "") for u in profile_reset(rows)))
    return out


# --------------------------------------------------------------------------------------------------------------- verbs
def opt_c(o):
    """the C table row of an option: kind, lo, hi (0 = no bound)"""
    t = o["type"]
    if t == "f":
        return "AGO_FLAG", 0, 0
    m = re.match(r"u:(\d+)-(\d*)$", t)
    if m:
        return "AGO_U32", int(m.group(1)), int(m.group(2)) if m.group(2) else 0
    return "AGO_STR", 0, 0


def args_text(v):
    parts = [] if v["a"] == "-" else [v["a"]]
    for o in v["opts"]:
        if o["m"].startswith("system only") or " system only" in o["m"]:
            continue
        req = o["m"].startswith("required")
        if o["type"] == "f" or o["name"].endswith("=DOOR"):
            parts.append("[%s]" % o["name"])
        else:
            arg = {"--since": "C", "--kinds": "K,...", "--id": "EID", "--join": "EID", "--note": "TEXT", "--why": "TEXT",
                   "--from-ms": "MS", "--metrics": "LIST"}.get(o["name"])
            if not arg and o["type"].startswith("e:"):
                arg = o["type"][2:]                                     # an enum: its values (bug|feature)
            if not arg and o["type"].startswith("s"):
                arg = "TEXT"
            if not arg:
                arg = "S" if re.match(r"u:", o["type"]) and ("seconds" in o["m"]) else "N"
            parts.append(("%s %s" if req else "[%s %s]") % (o["name"], arg))
    parts.append("[--json]")
    if v["name"] == "run":
        parts = [p for p in parts if p != v["a"]] + [v["a"]]
    return " ".join(parts)


def topic_verbs(verbs):
    out = []
    for v in verbs:
        out.append("v %s %s %s %s" % (v["name"], v["kind"], v["impl"], v["a"]))
        out.append(" do " + v.get("do", "-"))
        for o in v["opts"]:
            out.append(" o %s %s %s %s" % (o["name"], o["type"], o["def"], o["m"]))
        for k in ("rc", "c", "out", "fx"):
            out.append(" %s %s" % (k, v.get(k, "-")))
    return out


def c_str(t):
    return "NULL" if t is None else '"%s"' % t.replace("\\", "\\\\").replace('"', '\\"')


def gen_h(verbs, reads):
    L = ["/* SPDX-License-Identifier: GPL-2.0-only */",
         "/* ag_verbs.h — GENERATED by src/agent/ref/gen_ref.py from src/agent/ref/agent_ref.in: the verb table and every C verb's",
         " * options (agent.c parses with it and prints --help from it; the reference prints the same table). Do not edit: edit the",
         " * source and run the generator (make check-gen fails a stale copy). */",
         "#ifndef AG_VERBS_H", "#define AG_VERBS_H", "",
         "enum { AGO_FLAG, AGO_U32, AGO_STR };",
         "struct ag_opt { const char *name; u8 kind; u32 lo, hi; };      /* AGO_U32: lo..hi, hi 0 = no upper bound */",
         "struct ag_verb { const char *name, *args; bool writes, sys, ucode; const struct ag_opt *opts; u32 nopts; };", ""]
    for v in verbs:
        if v["impl"] != "c" or not v["opts"]:
            continue
        L.append("static const struct ag_opt AGO_%s[] = {" % v["name"])
        for o in v["opts"]:
            k, lo, hi = opt_c(o)
            L.append('\t{ "%s", %s, %d, %d },' % (o["name"], k, lo, hi))
        L.append("};")
    L += ["", "/* the inspect verb's programs (agent_ref.in @read): only these words run (help inspect) */",
          "enum { AGR_FLAG, AGR_U32, AGR_WORD, AGR_ENUM };",
          "struct ag_rd_opt { const char *name; u8 kind; const char *vals; };    /* AGR_ENUM: vals \"a|b\" */",
          "struct ag_read { const char *name, *run, *pos; const struct ag_rd_opt *opts; u32 nopts; };   /* run \"omng\" = an applet; "
          "pos NULL, \"mtd\" or \"e:a|b\" */"]
    for r in reads:
        if r["opts"]:
            L.append("static const struct ag_rd_opt AGR_%s[] = {" % r["name"])
            for o in r["opts"]:
                L.append("\t{ %s, %s, %s }," % (c_str(o["name"]), o["kind"], c_str(o["vals"])))
            L.append("};")
    L.append("static const struct ag_read AG_READS[] = {")
    for r in reads:
        opts = ("AGR_%s, ARRAY_LEN(AGR_%s)" % (r["name"], r["name"])) if r["opts"] else "NULL, 0"
        L.append("\t{ %s, %s, %s, %s }," % (c_str(r["name"]), c_str(r["run"]), c_str(r["pos"]), opts))
    L.append("};")
    L += ["", "/* the status documents (status_schema_v1.json tools + _doc.json src; TASKS #702 item 1): get doc:NAME takes the help doc.NAME",
          " * topic's name; file = its file under /var/run/omci-ng without .json (NULL: no such file — src says where it comes from) */",
          "struct ag_doc { const char *name, *file, *src; };",
          "static const struct ag_doc AG_DOCS[] = {"]
    for name, file, src in doc_table():
        L.append("\t{ %s, %s, %s }," % (c_str(name), c_str(file), c_str(src)))
    L.append("};")
    L.append("")
    L.append("static const struct ag_verb VERBS[] = {")
    for v in verbs:
        opts = ("AGO_%s, ARRAY_LEN(AGO_%s)" % (v["name"], v["name"])) if v["impl"] == "c" and v["opts"] else "NULL, 0"
        L.append('\t{ "%s", "%s", %s, %s, %s, %s },' % (v["name"], args_text(v).replace('"', '\\"'), "true" if v["kind"] == "w" else "false",
                                                      "true" if v["kind"] == "s" else "false", "true" if v["impl"] == "u" else "false", opts))
    L += ["};", "", "#endif", ""]
    return "\n".join(L)


def out_members(spec):
    """an `out` line -> {member: None | set of its item / object members} (top level; a nested spec one level deep)"""
    out, i, depth, cur = {}, 0, 0, ""
    for ch in (spec if spec != "-" else "") + " ":
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == " " and depth == 0:
            if cur:
                m = re.match(r"(\w+)(\[\])?(?:\{(.*)\})?$", cur)
                if not m:
                    raise SystemExit("gen_ref: an out member it cannot read: %r" % cur)
                out[m.group(1)] = set(re.findall(r"(\w+)(?:\[\])?(?:\{[^}]*\})?(?:,|$)", m.group(3))) if m.group(3) else None
            cur = ""
            continue
        cur += ch
    return out


def gen_uc_block(verbs):
    L = [UC_BEGIN + ": src/agent/ref/gen_ref.py writes this block from src/agent/ref/agent_ref.in — edit the source, run it>",
         "// each write verb's options for opts_parse: flags (no value), values (one value), accept (the doors --accept-one-way=DOOR names)",
         "const OPTS = {"]
    for v in verbs:
        if v["impl"] != "u":
            continue
        flags = [o["name"][2:] for o in v["opts"] if o["type"] == "f"]
        values = [o["name"][2:] for o in v["opts"] if o["type"] != "f" and not o["name"].endswith("=DOOR")]
        acc = [o["type"][2:].split("|") for o in v["opts"] if o["name"].endswith("=DOOR")]
        L.append("\t%s: { accept: [ %s ], flags: [ %s ], values: [ %s ] }," % (v["name"], ", ".join("'%s'" % d for d in (acc[0] if acc else [])),
                 ", ".join("'%s'" % f for f in flags), ", ".join("'%s'" % f for f in values)))
    L += ["};",
          "// each write verb's reply members (its `out` line + the envelope ok code error rc; a nested object's / list item's members):",
          "// reply() refuses to answer with a member this table lacks (rc 6 internal) — the reference documents every member",
          "const OUT = {"]
    for v in verbs:
        if v["impl"] != "u":
            continue
        om = out_members(v.get("out", "-"))
        parts = []
        for k in sorted(om):
            parts.append("%s: %s" % (k, "true" if om[k] is None else "[ %s ]" % ", ".join("'%s'" % x for x in sorted(om[k]))))
        L.append("\t%s: { %s }," % (v["name"], ", ".join(parts)))
    L += ["};",
          "// W1230: every identity option (PROFILE_FIELDS' label, model, family and change homes = gpon_keys.h GK_OLT): what a dry run's",
          "// preview hands omcid's profile_resolve",
          "const PROFILE_KEYS = [ %s ];" % ", ".join("'%s'" % u for u in profile_keys(profile_fields())),
          UC_END]
    return "\n".join(L)


# -------------------------------------------------------------------------------------------------------------- assemble
def build():
    pre, topics, verbs, reads = parse_src()
    keys, also = load_keys()
    S, DOC = schema()
    doc_index, doc_tops = doc_topics(S, DOC)
    gens = {"verbs": lambda: topic_verbs(verbs), "exit": topic_exit, "targets": lambda: topic_targets(verbs),
            "safety": topic_safety, "rpcd": topic_rpcd, "files": topic_files, "terms": topic_terms, "me": topic_me,
            "inspect": lambda: topic_inspect(reads), "profile": topic_profile}
    blocks = []
    for t in topics:
        lines = []
        for line in t["lines"]:
            m = re.match(r"@gen (\w+)$", line.strip())
            lines.extend(gens[m.group(1)]() if m else [line])
        blocks.append({"name": t["name"], "scope": t["scope"], "lines": lines})
        if t["name"] == "safety":
            blocks.append({"name": "keys", "scope": "every option of the module's registry: effect of a change, owner, format",
                           "lines": topic_keys(keys, also)})
            blocks.append({"name": "keys.meaning", "scope": "what each option of the registry means (and its default)",
                           "lines": topic_meanings(keys)})
            blocks.append({"name": "docs", "scope": "every status document: what it holds, source, writer, cadence (fields: doc.NAME)",
                           "lines": doc_index})
            blocks.append({"name": "events", "scope": "omng agent events: every kind and its fields",
                           "lines": topic_events(S, DOC["units"], DOC)})
            blocks.append({"name": "assist", "scope": "the Connection assistant's codes: stages, findings, evidence, fixes, results",
                           "lines": topic_assist()})
    blocks += doc_tops
    texts = []                                  # each topic's chunk as the applet cuts it: its header to the next one (blank line incl.)
    for b in blocks:
        texts.append("[%s] %s\n%s\n\n" % (b["name"], b["scope"], "\n".join(b["lines"])))
    index = pre + ["%s %d %s" % (b["name"], len(t.encode()), b["scope"]) for b, t in zip(blocks, texts)
                   if not b["name"].startswith("doc.")]
    docs = [(b["name"], len(t.encode())) for b, t in zip(blocks, texts) if b["name"].startswith("doc.")]
    index.append("doc.NAME (bytes): " + " ".join("%s(%d)" % d for d in docs))
    ref = "\n".join(index) + "\n\n" + "".join(texts)
    return ref, gen_h(verbs, reads), gen_uc_block(verbs)


def uc_with_block(block):
    uc = read(OUT_UC)
    i, j = uc.find(UC_BEGIN), uc.find(UC_END)
    if i < 0 or j < 0:
        raise SystemExit("gen_ref: agent.uc has no generated verbs block (%s ... %s)" % (UC_BEGIN, UC_END))
    return uc[:i] + block + uc[j + len(UC_END):]


def main():
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        return 0
    bad = [a for a in sys.argv[1:] if a not in ("--check", "--stdout")]
    if bad:
        print("gen_ref: unknown argument %s (usage: gen_ref.py [--check | --stdout])" % bad[0], file=sys.stderr)
        return 2
    ref, h, block = build()
    uc = uc_with_block(block)
    # W1182: the applet reads the reference whole, through ag_read_grow (ag.h AG_JV_FILE_MAX) — a reference that size or larger
    # is "not-installed" to every help call (fixed 256 KiB buffers did that to r680's 264,561 bytes, and no check saw it)
    m = re.search(r"#define AG_JV_FILE_MAX \((\d+)u \* (\d+)u\)", read(P("src/agent/ag.h")))
    if not m:
        print("gen_ref: BROKEN — no AG_JV_FILE_MAX (N u * M u) in src/agent/ag.h", file=sys.stderr)
        return 2
    cap = int(m.group(1)) * int(m.group(2))
    if len(ref.encode()) >= cap:
        print("gen_ref: FAIL — GUIDE.md is %d bytes, the applet reads at most %d (ag.h AG_JV_FILE_MAX)" % (len(ref.encode()), cap))
        return 1
    if "--stdout" in sys.argv:
        sys.stdout.write(ref)
        return 0
    outs = [(OUT_REF, ref), (OUT_H, h), (OUT_UC, uc)]
    if "--check" in sys.argv:
        stale = [p for p, t in outs if not os.path.exists(p) or read(p) != t]
        for p in stale:
            print("gen_ref: STALE %s — run python3 src/agent/ref/gen_ref.py" % os.path.relpath(p, NG))
        if not stale:
            print("gen_ref: PASS — GUIDE.md (%d bytes), ag_verbs.h, agent.uc's verbs block match their sources" % len(ref.encode()))
        return 1 if stale else 0
    for p, t in outs:
        if not os.path.exists(p) or read(p) != t:
            with open(p, "w", encoding="utf-8") as f:
                f.write(t)
    print("gen_ref: wrote %s (%d bytes)" % (os.path.relpath(OUT_REF, NG), len(ref.encode())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
