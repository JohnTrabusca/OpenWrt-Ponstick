#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""profile_roundtrip.py - W1203 (W1189 §5 T1, TASKS #734): THE ROUND TRIP IS A FIXPOINT. Whatever the engine resolves for a
configuration must survive being exported from one module and imported into another: anything the engine uses that the export
cannot carry fails here, mechanically.

For every CASE (below): root A = the shipped library + the case's configuration -> resolve (omcid's own loader and resolver) ->
omcid's profile_export answer -> the applet's export writer (the allow-list) -> the applet's installer (the local-profile pair,
x_<name>.json + .ini) -> root B = the shipped library WITH THE DEVICE IN FORCE REMOVED, the pair installed under
/etc/omci-ng/profiles, THE LOADER checking the pair, UCI = A's minus every option of what the OLT sees (gpon_keys.h GK_OLT) +
the applet's plan of the import (`omng profile import --plan --labels`: persona = x_<name>, the stack rows, the label options) ->
resolve. MUST HOLD, A against B: the profile key and model key; `presented[]` value for value (id, value, hex, runs); `shape`
(the template compared by CONTENT: x_<name>.ini against the device's own file); `accept`, `dying_gasp`, the stack; every fact IN
FORCE (scope, kind, items); the router advice. B's base must be the installed local profile.

THE CASES (each named in the report; `--list` prints them):
  device:<d>:name / :identity / :rows / :template     every shipped device of evidence model | maker — chosen by name, by its
                                                     identity (a device with a `match`), with one row of each kind and a typed
                                                     scalar and label (quirk, answer, attr, class, fact, accept, dying gasp,
                                                     OMCC, ONT version), and under a named module template
  stack:<s>                                          every stack: by the serial's maker code (a stack with prefixes), else by
                                                     persona_stack; nothing else typed
  stack:<s>:+stack.<fact> / :-stack.<fact>           each fact of each stack switched: a provisional one on, a maker / model
                                                     one aside (persona_fact: what the export carries as stack_rows)
  label:<d>                                          one label-only device by name (the first of the library: its provisional
                                                     facts apply because it was chosen by name)
  corpus:<session>                                   every corpus session's configuration as the corpus gate replays it
                                                     (corpus_run.py: stock2's onu section + the report's options, recorded
                                                     mode, the migration, the synthetic serial)

    profile_roundtrip.py [--work DIR] [--bin PROFILE_RT] [--only SUBSTR] [--list] [-v]        the gate (host only, no qemu)
    profile_roundtrip.py --selftest [--work DIR]       the mutants below must each make at least one case fail, the clean run
                                                       none
    profile_roundtrip.py corpus --trees T --out DIR [SESSION…] [--jobs N]
                                                       T1's corpus half (qemu; run inside port_scoping/scripts/host_guard.sh):
                                                       each session (default: one per device the corpus runs in force + one per
                                                       stack) replayed by corpus_run.py on root A and on root B (--library
                                                       without the device, --local-profile the pair, --unset / --set the
                                                       plan): every corpus-gate axis and every answer must be the SAME

THE MUTANTS (--selftest; each at one stage of the chain, the stage named):
  writer-drops-omcc / writer-drops-template / writer-drops-classes / writer-drops-label   the export document loses one folded
                                                       device member (what an exporter that forgets a field writes)
  importer-ignores-fixed_answers / importer-ignores-quirks / importer-ignores-known_classes   the installed device file
                                                       loses one fact kind (an importer that ignores it)
  plan-no-stack-rows                                   the plan's persona_fact rows are not applied
  plan-no-base                                         the plan does not name the installed profile (B resolves without it)
  src-export-no-ident-pad / src-export-no-omcc         omcid_profile_export compiled without one folded scalar (SOURCE
                                                       mutants: profile_rt rebuilt from a mutated copy of omcid_profile.c)
  src-loader-ignores-fixed_answers                     THE LOADER compiled to ignore a device's fixed_answers (omcid_library.c)
  A mutant is CAUGHT when it adds a difference to the clean run's (a case that fails, or fails otherwise): a defect the clean
  run already shows does not hide one.

Exit: 0 every case a fixpoint (selftest: every mutant caught, the clean run passing) · 1 a case differs (a mutant survived) ·
2 BROKEN PROBE (the build failed, the library is not built — `make -C omci-utils-ng library` —, stock2's templates are absent, a
step that cannot run, a case whose A-side cannot be exported) · 3 usage.
WHERE IT RUNS: the gate is host-only and quick (one host build + about 300 short runs): a suite row or a build_verify gate (the
orchestrator wires it). The corpus half is a corpus run (qemu, minutes per session): beside corpus_gate.py, not gated.
LIMITS: it proves the round trip ON THE RESOLVE (what the module would present and answer by); the corpus half proves it on the
replayed answers of the sessions it runs. UCI is read with ucf (the libuci model), so a libuci-only quirk is not seen. A field
NO case sets is not looked for (the cases set one row of each kind, not every value of each). Credentials never reach a profile:
both roots carry the same synthetic serial, so a fold that leaks one is invisible here (profile_fields_check.py clause E and the
applet's privacy tests catch that)."""
import argparse, copy, glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", ".."))          # omci-utils-ng
REPO = os.path.dirname(TOP)
sys.dont_write_bytecode = True
PIN = ["taskset", "-c", "0,4-7,12-15"] if shutil.which("taskset") else []
MODULE_TEMPLATE = "data_1g_8q_us1280_ds512.ini"      # a module template every unit ships (stock2's etc/mibs; the image's)


class Broken(Exception):
    pass


def _load(name, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------------------------------------------------ the build
def make_var(name, top=TOP):
    r = subprocess.run(["make", "-s", "--no-print-directory", "-C", top, "--eval", "print-%: ; @echo $($*)", "print-" + name],
                       capture_output=True, text=True)
    if r.returncode:
        raise Broken("make cannot print %s: %s" % (name, r.stderr.strip()[-200:]))
    return r.stdout.split()


def build(out, top=TOP, src_override=None):
    """profile_rt from THIS tree's sources (the omcid pure tier + the applet's pure part + lib/), with the flags of the host unit
    tests (ASan / UBSan). src_override {repo-relative path: replacement file}: a source mutant. -> the binary"""
    fl = make_var("HOST_TEST_FL", top)
    inc = make_var("OMCID_INC", top) + make_var("PF_INC", top)
    src, seen = [], set()
    for v in ("OMCID_PURE_SRC", "OMCID_DET_SRC", "PF_PURE", "PURE_SRC"):
        for s in make_var(v, top):
            if s not in seen:
                seen.add(s)
                src.append((src_override or {}).get(s, s))
    cc = make_var("HOSTCC", top) or ["gcc"]
    cmd = PIN + cc + fl + inc + ["-o", out, os.path.join(HERE, "profile_rt.c")] + src
    r = subprocess.run(cmd, cwd=top, capture_output=True, text=True)
    if r.returncode:
        raise Broken("profile_rt did not build: %s" % (r.stderr.strip()[-1200:]))
    return out


# ------------------------------------------------------------------------------------------------------------ the roots
def stock2_dir():
    cr = _load("corpus_run_rt", os.path.join(HERE, "corpus_run.py"))
    s2 = os.path.join(cr.big_of(REPO), "unpacked", "stock2", "rootfs")
    if not os.path.isfile(os.path.join(s2, "etc", "config", "gpon")):
        raise Broken("stock2's rootfs is absent (%s): its templates and its gpon configuration are the corpus's base" % s2)
    return cr, s2


def uci_text(sections):
    """{section: (type, {option: value})} -> a UCI file (a list option's items joined by one blank -> `list` lines)"""
    out = []
    for sec, (typ, opts) in sections.items():
        out.append("config %s '%s'" % (typ, sec))
        for k, v in opts.items():
            if isinstance(v, list):
                for it in v:
                    out.append("\tlist %s '%s'" % (k, it))
            else:
                out.append("\toption %s '%s'" % (k, v))
        out.append("")
    return "\n".join(out) + "\n"


LIST_KEYS = ("persona_quirk", "persona_answer", "persona_attr", "persona_class", "persona_fact")


def make_root(d, library, onu, env, s2, extra_sections=None):
    """a unit root: the library (a dict, written as JSON) + the shipped templates, stock2's module templates, etc/config/gpon with
    the onu section `onu` ({option: value}; the persona_* lists as lists), w532/env"""
    if os.path.isdir(d):
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, "usr/share/omci-ng/persona"))
    os.makedirs(os.path.join(d, "etc/config"))
    os.makedirs(os.path.join(d, "etc/mibs"))
    os.makedirs(os.path.join(d, "etc/omci-ng/profiles"))
    os.makedirs(os.path.join(d, "w532"))
    with open(os.path.join(d, "usr/share/omci-ng/personas.json"), "w") as f:
        json.dump(library, f)
    for t in glob.glob(os.path.join(TOP, "src", "presets", "persona", "*.ini")):
        shutil.copyfile(t, os.path.join(d, "usr/share/omci-ng/persona", os.path.basename(t)))
    for t in glob.glob(os.path.join(s2, "etc", "mibs", "*.ini")):
        shutil.copyfile(t, os.path.join(d, "etc/mibs", os.path.basename(t)))
    o = {}
    for k, v in onu.items():
        o[k] = v.split() if k in LIST_KEYS and isinstance(v, str) else v
    secs = dict(extra_sections or {})
    secs["onu"] = ("gpon", o)
    with open(os.path.join(d, "etc/config/gpon"), "w") as f:
        f.write(uci_text(secs))
    with open(os.path.join(d, "w532/env"), "w") as f:
        f.write("".join("%s=%s\n" % kv for kv in sorted(env.items())))
    return d


# ------------------------------------------------------------------------------------------------------------ one case
def run(binary, args, what):
    r = subprocess.run(PIN + [binary] + args, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr.strip()


def resolve(binary, root):
    rc, out, err = run(binary, ["resolve", "--root", root], "resolve")
    if rc:
        raise Broken("resolve of %s: rc %d %s" % (root, rc, err[-400:]))
    try:
        return json.loads(out)
    except ValueError as e:
        raise Broken("resolve of %s printed no JSON (%s): %s" % (root, e, out[:300]))


def template_lines(text):
    """a template's lines as the loader reads them: comment and blank lines dropped (the export carries the loaded text: DATA,
    fgw6.ini's 18 header lines are absent from its mib_text, every other line equal)"""
    return [l.rstrip() for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]


def template_digest(root, persona):
    """the template in force by CONTENT: the device's own (usr/share/omci-ng/persona/<t> or a local profile's beside it), else
    the module's file of etc/mibs; None when none can be read"""
    sh = persona.get("shape") or {}
    t = sh.get("template")
    if not t:
        return None
    for p in ("usr/share/omci-ng/persona/" + t, "etc/omci-ng/profiles/" + t, "etc/mibs/" + t):
        f = os.path.join(root, p)
        if os.path.isfile(f):
            return hashlib.sha256("\n".join(template_lines(open(f, errors="replace").read())).encode()).hexdigest()[:16]
    return None


# the change rows a document lists in changes[] beside facts[] (A: the owner's rows; B folds them into its device's facts)
ROW_FIELDS = ("quirks", "class_set", "class_facts", "fixed_answers", "fact_switches")


def quirks_in_force(persona):
    """the quirk words in force: the applied facts' quirks, then the applied +/- rows (W1189 §1.4 R5)"""
    q = set()
    for f in persona.get("facts") or []:
        if f.get("applied") and f.get("kind") == "quirks":
            q.update(f.get("items") or [])
    for c in persona.get("changes") or []:
        if c.get("field") == "quirks" and c.get("state") == "applied" and isinstance(c.get("value"), str):
            w = c["value"]
            (q.add if w.startswith("+") else q.discard)(w[1:])
    return sorted(q)


def compared(persona, root):
    """the view of a resolved `persona` member the fixpoint compares (see the docstring). The answer facts are the KEY's: it
    hashes every EFFECTIVE fact through the accessors the dispatcher answers by (omcid_profile.c keys_build: quirks, the class
    set, every class fact, the fixed answers in order, refusals, extended lengths, the shape facts) and never who states one —
    so A's owner rows and B's folded device facts compare there. The readable view adds the quirks in force, and the facts list
    item by item where A holds no applied row (then both lists are the library's own and must agree as sets)"""
    sh = dict(persona.get("shape") or {})
    sh["template"] = template_digest(root, persona)
    sh.pop("from", None)               # (who states it is never compared: owner's mib_file -> the device's module_mib)
    sh.pop("unused", None)             # (why an option is unused names the option: B sets other options than A)
    rows = [c for c in persona.get("changes") or [] if c.get("field") in ROW_FIELDS and c.get("state") == "applied"]
    facts = None if rows else sorted(json.dumps({"kind": f.get("kind"), "n": f.get("n"),
                                                 "items": sorted((json.dumps(x, sort_keys=True) for x in f.get("items")))
                                                 if isinstance(f.get("items"), list) else f.get("items")}, sort_keys=True)
                                     for f in persona.get("facts") or [] if f.get("applied"))
    return {"key": persona.get("key"), "model_key": persona.get("model_key"),
            "presented": [{k: r.get(k) for k in ("id", "value", "hex", "runs")} for r in persona.get("presented") or []],
            "shape": sh, "accept": persona.get("accept"), "dying_gasp": persona.get("dying_gasp"),
            "stack": (persona.get("stack") or {}).get("name"), "quirks": quirks_in_force(persona),
            "router_advice": persona.get("router_advice"), "facts_in_force": facts}


def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += diff(a.get(k), b.get(k), "%s.%s" % (path, k) if path else k)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, "%s[%d]" % (path, i))
        return out
    return [] if a == b else ["%s: A %s / B %s" % (path or ".", json.dumps(a)[:140], json.dumps(b)[:140])]


def apply_changes(onu, changes):
    """the plan's lines (uci:KEY=VALUE, uci:KEY= unset, uci:KEY+=ITEM) over an onu option dict -> a new dict"""
    o = dict(onu)
    for c in changes:
        m = re.match(r"^uci:gpon\.onu\.([A-Za-z0-9_]+)(\+?=)(.*)$", c)
        if not m:
            raise Broken("a plan line the replay does not know: %r" % c)
        k, op, v = m.groups()
        if op == "+=":
            o[k] = (o.get(k) + " " + v).strip() if o.get(k) else v
        elif v == "":
            o.pop(k, None)
        else:
            o[k] = v
    return o


def one_case(binary, work, name, library, onu, env, s2, olt_keys, mutant=None, verbose=False):
    """-> (ok, [lines]); raises Broken when the A side cannot be exported"""
    wd = os.path.join(work, re.sub(r"[^A-Za-z0-9_.-]", "_", name))
    ra = make_root(os.path.join(wd, "A"), library, onu, env, s2)
    da = resolve(binary, ra)
    pa = da.get("persona") or {}
    if da.get("export") is None:
        raise Broken("%s: A's profile cannot be exported: %s" % (name, da.get("export_why")))
    ans = os.path.join(wd, "answer.json")
    with open(ans, "w") as f:
        json.dump(da["export"], f)
    rc, text, err = run(binary, ["write", "--answer", ans], "write")
    if rc:
        return False, ["the applet's writer refuses A's export: %s" % err]
    exp = json.loads(text)
    if mutant and mutant.startswith("writer-drops-"):
        key = {"writer-drops-omcc": "omcc", "writer-drops-template": "mib_text", "writer-drops-classes": "classes",
               "writer-drops-label": "label_values"}[mutant]
        exp["device"].pop(key, None)
    ef = os.path.join(wd, "export.ontprofile.json")
    with open(ef, "w") as f:
        json.dump(exp, f)
    inst = os.path.join(wd, "inst")
    os.makedirs(inst, exist_ok=True)
    rc, out, err = run(binary, ["install", "--file", ef, "--dir", inst], "install")
    if rc:
        return False, ["the applet's installer refuses the export: %s" % err]
    xi = json.loads(out)
    xname = xi["name"]
    if mutant and mutant.startswith("importer-ignores-"):
        kind = mutant[len("importer-ignores-"):]
        p = os.path.join(inst, xname + ".json")
        dj = json.load(open(p))
        dj["device"].pop(kind, None)
        json.dump(dj, open(p, "w"))
    # root B: the device in force removed from the library, the pair installed, UCI reduced
    lib_b = copy.deepcopy(library)
    base = pa.get("name")
    if base and not (pa.get("base") or {}).get("local"):
        lib_b["devices"] = [d for d in lib_b["devices"] if d.get("name") != base]
    onu_b = {k: v for k, v in onu.items() if "gpon.onu." + k not in olt_keys}
    rb = make_root(os.path.join(wd, "B"), lib_b, onu_b, env, s2)
    for f in glob.glob(os.path.join(inst, xname + ".*")):
        shutil.copyfile(f, os.path.join(rb, "etc/omci-ng/profiles", os.path.basename(f)))
    rc, out, err = run(binary, ["check", "--root", rb, "--file", os.path.join(rb, "etc/omci-ng/profiles", xname + ".json")],
                       "check")
    if rc:
        return False, ["THE LOADER refuses the installed pair in B: %s %s" % (out.strip(), err)]
    rc, out, err = run(binary, ["plan", "--root", rb, "--file", ef, "--labels"], "plan")
    if rc:
        return False, ["the applet's plan refuses the import: %s" % err]
    changes = [l for l in out.splitlines() if l.strip()]
    if mutant == "plan-no-stack-rows":
        changes = [c for c in changes if not c.startswith("uci:gpon.onu.persona_fact")]
    if mutant == "plan-no-base":
        changes = [c for c in changes if not c.startswith("uci:gpon.onu.persona=")]
    onu_b = apply_changes(onu_b, changes)
    make_root(rb, lib_b, onu_b, env, s2)
    for f in glob.glob(os.path.join(inst, xname + ".*")):
        shutil.copyfile(f, os.path.join(rb, "etc/omci-ng/profiles", os.path.basename(f)))
    db = resolve(binary, rb)
    pb = db.get("persona") or {}
    lines = []
    if pb.get("name") != xname or not (pb.get("base") or {}).get("local"):
        lines.append("B's base is %s (by %s), not the installed profile %s" % (
            pb.get("name"), (pb.get("base") or {}).get("by"), xname))
    ca, cb = compared(pa, ra), compared(pb, rb)
    if ca["facts_in_force"] is None:
        cb["facts_in_force"] = None    # (A holds owner rows: the key compares the effective facts, see compared())
    lines += diff(ca, cb)
    if verbose and not lines:
        lines.append("fixpoint: key %s, base %s -> %s, %d presented, plan %d line(s)" % (
            pa.get("key"), base or "-", xname, len(pa.get("presented") or []), len(changes)))
    return not [l for l in lines if not l.startswith("fixpoint:")], lines


# ------------------------------------------------------------------------------------------------------------ the cases
SN = "C0DE0001"


def stack_fact_kinds(stack, words):
    """{fact word: its evidence} of a stack entry (a fact {v, evidence}, or rows each with an evidence: the weakest row's)"""
    out = {}
    for k, v in stack.items():
        if k not in words:
            continue
        if isinstance(v, dict) and "evidence" in v:
            out[k] = v["evidence"]
        elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            ev = [x.get("evidence") or "maker" for x in v]
            out[k] = "provisional" if "provisional" in ev else ev[0]
    return out


def cases(library, s2, cr, only=None, fact_words=()):
    """-> [(name, onu options, env)]"""
    out = []
    shipped_dev = [d for d in library["devices"] if d.get("evidence") in ("model", "maker")]
    label_dev = [d for d in library["devices"] if d.get("evidence") == "provisional" and not d.get("mib") and
                 d.get("label_values")]
    stacks = library.get("stacks") or []
    stk = {s["name"]: s for s in stacks}

    def serial_for(dev):
        s = stk.get(dev.get("stack") or "")
        pre = (s or {}).get("prefixes") or []
        return ({"nSerial": pre[0] + SN} if pre else {})

    for d in shipped_dev:
        n = d["name"]
        sn = serial_for(d)
        out.append(("device:%s:name" % n, dict(sn, persona=n), {}))
        if d.get("match"):
            m = d["match"][0]
            out.append(("device:%s:identity" % n, dict(sn, vendor_id=m["vendor_id"],
                                                       equipment_id=m["equipment_id_prefix"]), {}))
        out.append(("device:%s:rows" % n, dict(sn, persona=n, ont_version="OWNVER1", omcc_version="162", ident_pad="space",
                                               persona_quirk="+unknown_class_4", persona_answer="65300.set.3=0 310.get=6 281.set/0x0080=0",
                                               persona_attr="278.3=rw", persona_class="336=absent",
                                               persona_fact="-stack.quirks", persona_accept="strict",
                                               persona_dying_gasp="0"), {}))
        out.append(("device:%s:template" % n, dict(sn, persona=n, mib_file=MODULE_TEMPLATE, pon_slot="5"), {}))
        # every other scalar of the owner's (the IOP mask, the TM option, the card identity, the shape's options, both
        # software versions, the padding) and an answer row naming an instance
        out.append(("device:%s:scalars" % n, dict(sn, persona=n, omci_iop_mask="16", tm_option="2", cp_hw_ver_sync="all",
                                                  uni_type="veip", veip_layout="prx126", ip_hosts="3", ident_pad="nul",
                                                  omcid_version="OWNSW1", omcid_version2="OWNSW2",
                                                  persona_answer="65300.get.3=6"), {}))
    for s in stacks:
        pre = s.get("prefixes") or []
        who = {"nSerial": pre[0] + SN} if pre else {"persona_stack": s["name"]}
        out.append(("stack:%s" % s["name"], dict(who), {}))
        # the fact switches of the stack (the export's stack_rows: the one thing a device cannot fold) — a provisional fact
        # switched on, a maker / model one set aside
        for k, ev in sorted(stack_fact_kinds(s, fact_words).items()):
            row = ("+stack." if ev == "provisional" else "-stack.") + k
            out.append(("stack:%s:%s" % (s["name"], row), dict(who, persona_fact=row), {}))
    if label_dev:
        d = label_dev[0]
        out.append(("label:%s" % d["name"], {"persona": d["name"], "nSerial": "HWTC" + SN}, {}))
    # a provisional device that is more than a label (its own template / facts: the GR241) — chosen only by its name (R1, R6)
    for d in library["devices"]:
        if d.get("evidence") == "provisional" and d.get("mib"):
            out.append(("provisional:%s" % d["name"], dict(serial_for(d), persona=d["name"]), {}))
    # the corpus configurations (corpus_gate's recorded mode)
    base_onu = cr.uci_section(open(os.path.join(s2, "etc/config/gpon")).read(), "onu")
    reads = cr.omcid_reads(REPO)
    for info in cr.inventory(os.path.join(REPO, "port_scoping", "tester_logs"), []):
        uci, _rules, _rec = cr.config_of(info, "recorded", (), (), None, reads)
        try:
            s_uci, s_env = cr.serial_fixture(info.get("serial"))
        except cr.Broken:
            s_uci, s_env = {}, {}
        if "nSerial" in uci:
            s_uci = {}
        onu = dict(base_onu)
        onu.update(uci)
        onu.update(s_uci)
        onu.pop("iopmask", None)
        out.append(("corpus:%s" % info["session"], onu, s_env))
    if only:
        out = [c for c in out if only in c[0]]
    return out


def gate(a, binary=None, mutant=None, quiet=False):
    """-> (n ok, [(case, lines)] failures, [(case, why)] broken)"""
    lib_path = os.path.join(TOP, "build", "personas.json")
    if not os.path.isfile(lib_path):
        raise Broken("%s is not built (make -C omci-utils-ng library)" % lib_path)
    library = json.load(open(lib_path))
    cr, s2 = stock2_dir()
    binary = binary or a.bin or build(os.path.join(a.work, "profile_rt"))
    rk, out, err = run(binary, ["olt-keys"], "olt-keys")
    olt = set(out.split())
    if rk or not olt:
        raise Broken("profile_rt olt-keys: rc %d, %d keys" % (rk, len(olt)))
    ok, bad, broken = 0, [], []
    rf, out, _e = run(binary, ["fact-words"], "fact-words")
    fw = set(out.split())
    if rf or not fw:
        raise Broken("profile_rt fact-words: rc %d, %d words" % (rf, len(fw)))
    cs = cases(library, s2, cr, a.only, fw)
    for name, onu, env in cs:
        try:
            good, lines = one_case(binary, os.path.join(a.work, "cases" if not mutant else "mut_" + mutant), name, library,
                                   onu, env, s2, olt, mutant, a.verbose)
        except Broken as e:
            broken.append((name, str(e)))
            if not quiet:
                print("BROKEN  %s: %s" % (name, e))
            continue
        if good:
            ok += 1
            if a.verbose and not quiet:
                print("ok      %s%s" % (name, ("  (%s)" % lines[0]) if lines else ""))
        else:
            bad.append((name, lines))
            if not quiet:
                print("DIFFERS %s" % name)
                for l in lines[:12]:
                    print("          %s" % l)
    return ok, bad, broken, len(cs)


# ------------------------------------------------------------------------------------------------------------ selftest
DATA_MUTANTS = ("writer-drops-omcc", "writer-drops-template", "writer-drops-classes", "writer-drops-label",
                "importer-ignores-fixed_answers", "importer-ignores-quirks", "importer-ignores-known_classes",
                "plan-no-stack-rows", "plan-no-base")
# the SOURCE mutants: (name, repo-relative file, the exact text (found once, else BROKEN PROBE: the code moved, re-aim it), its
# replacement) — profile_rt rebuilt from the mutated copy of that one file
SRC_MUTANTS = (
    ("src-export-no-ident-pad", "src/omcid/omcid_profile.c",
     '\t\trb->str(rb->u, "ident_pad", c->id.pad_space ? "space" : "nul");\n',
     "\t\t(void)0;   /* MUTANT: the export forgets ident_pad */\n"),
    ("src-export-no-omcc", "src/omcid/omcid_profile.c",
     '\t\trb->u32(rb->u, "omcc", v.row[OMCID_PV_OMCC].val.bytes[0]);\n',
     "\t\t(void)0;   /* MUTANT: the export forgets the OMCC version */\n"),
    ("src-loader-ignores-fixed_answers", "src/omcid/omcid_library.c",
     '\tif (!member(o, "fixed_answers", &v))\n\t\treturn true;\n',
     '\tif (1 || !member(o, "fixed_answers", &v))   /* MUTANT: the loader ignores the kind */\n\t\treturn true;\n'),
)


def src_mutant_override(work, name, rel, old, new):
    """{repo-relative path: the mutated copy} of one source mutant; Broken when its text is not found exactly once"""
    text = open(os.path.join(TOP, rel)).read()
    if text.count(old) != 1:
        raise Broken("%s: its text is found %d time(s) in %s (re-aim it)" % (name, text.count(old), rel))
    d = os.path.join(work, "src_" + name)
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, os.path.basename(rel))
    with open(out, "w") as f:
        f.write(text.replace(old, new))
    return {rel: out}


def caught_by(clean_bad, mut_bad):
    """a mutant is caught when a case fails that the clean run passes, or a failing case fails otherwise -> (bool, example)"""
    cb = dict(clean_bad)
    for c, lines in mut_bad:
        if c not in cb:
            return True, "%s: %s" % (c, (lines or ["?"])[0][:100])
        if lines != cb[c]:
            new = [l for l in lines if l not in cb[c]]
            return True, "%s: %s" % (c, (new or lines or ["?"])[0][:100])
    return False, None


def selftest(a):
    """the clean run, then every mutant: each must be caught (caught_by) — a clean run that already differs (a defect the gate
    found) does not hide a mutant: the mutant must ADD a difference"""
    ok, bad, broken, n = gate(a, quiet=True)
    res = []
    res.append(("the clean run: %d case(s), %d fixpoint, %d differ, %d BROKEN" % (n, ok, len(bad), len(broken)),
                not broken))
    for c, l in bad:
        print("  clean DIFFERS %s: %s" % (c, "; ".join(l[:2])))
    for c, w in broken[:6]:
        print("  clean BROKEN %s: %s" % (c, w))
    binary = os.path.join(a.work, "profile_rt")
    for mname in DATA_MUTANTS:
        _ok, b, br, _n = gate(a, binary=binary, mutant=mname, quiet=True)
        got, ex = caught_by(bad, b)
        res.append(("mutant %s caught%s" % (mname, (" (%s)" % ex) if got else ": NOT CAUGHT"), got and not br))
    for mname, rel, old, new in SRC_MUTANTS:
        try:
            ov = src_mutant_override(a.work, mname, rel, old, new)
            mb = build(os.path.join(a.work, "profile_rt_" + mname), src_override=ov)
        except Broken as e:
            res.append(("mutant %s: BROKEN PROBE %s" % (mname, e), False))
            continue
        _ok, b, br, _n = gate(a, binary=mb, mutant=None, quiet=True)
        got, ex = caught_by(bad, b)
        res.append(("mutant %s caught%s" % (mname, (" (%s)" % ex) if got else ": NOT CAUGHT"), got))
    for what, good in res:
        print("  %-4s %s" % ("ok" if good else "FAIL", what))
    nbad = sum(1 for _w, g in res if not g)
    print("profile_roundtrip selftest: %d passed, %d failed" % (len(res) - nbad, nbad))
    return 0 if not nbad else 1


# ------------------------------------------------------------------------------------------------------------ the corpus half
def corpus(a):
    """T1's corpus half: root A = the corpus gate's replay, root B = the same session through the import"""
    cr, s2 = stock2_dir()
    cg = _load("corpus_gate_rt", os.path.join(HERE, "corpus_gate.py"))
    lib_path = os.path.join(TOP, "build", "personas.json")
    if not os.path.isfile(lib_path):
        raise Broken("%s is not built (make -C omci-utils-ng library)" % lib_path)
    library = json.load(open(lib_path))
    os.makedirs(a.out, exist_ok=True)
    binary = a.bin or build(os.path.join(a.out, "profile_rt"))
    _rc, out, _e = run(binary, ["olt-keys"], "olt-keys")
    olt = set(out.split())
    trees = a.trees
    if not os.path.isfile(os.path.join(trees, "head", "vh_host")):
        raise Broken("--trees %s holds no prepared head tree (corpus_run.py prepare --labels head)" % trees)
    # per session: A's resolve at resolve level (the same configuration the runner replays) to learn the device in force
    base_onu = cr.uci_section(open(os.path.join(s2, "etc/config/gpon")).read(), "onu")
    reads = cr.omcid_reads(os.path.join(trees, "head"))
    inv = {i["session"]: i for i in cr.inventory(os.path.join(REPO, "port_scoping", "tester_logs"), [])}
    goldens = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(HERE, "goldens", "*.json"))}
    plan_rows, chosen = [], {}
    for s in sorted(inv):
        if a.sessions and s not in a.sessions:
            continue
        if not a.sessions and cr.safe(s) not in goldens:
            continue
        info = inv[s]
        uci, _r, _rec = cr.config_of(info, "recorded", (), (), None, reads)
        try:
            s_uci, s_env = cr.serial_fixture(info.get("serial"))
        except cr.Broken:
            continue
        if "nSerial" in uci:
            s_uci = {}
        onu = dict(base_onu)
        onu.update(uci)
        onu.update(s_uci)
        wd = os.path.join(a.out, "resolve", cr.safe(s))
        ra = make_root(os.path.join(wd, "A"), library, onu, s_env, s2)
        pa = resolve(binary, ra).get("persona") or {}
        key = ("device", pa.get("name")) if pa.get("name") else ("stack", (pa.get("stack") or {}).get("name"))
        if a.sessions or key not in chosen:
            chosen[key] = s
            plan_rows.append((s, info, uci, onu, s_env, ra, pa))
    results = []
    for s, info, uci, onu, env, ra, pa in plan_rows:
        wd = os.path.join(a.out, "resolve", cr.safe(s))
        da = resolve(binary, ra)
        if da.get("export") is None:
            results.append((s, "BROKEN", ["A's profile cannot be exported: %s" % da.get("export_why")]))
            continue
        ans = os.path.join(wd, "answer.json")
        json.dump(da["export"], open(ans, "w"))
        rc, text, err = run(binary, ["write", "--answer", ans], "write")
        ef = os.path.join(wd, "export.ontprofile.json")
        open(ef, "w").write(text)
        inst = os.path.join(wd, "inst")
        os.makedirs(inst, exist_ok=True)
        rc2, out2, err2 = run(binary, ["install", "--file", ef, "--dir", inst], "install")
        if rc or rc2:
            results.append((s, "BROKEN", ["writer / installer refused: %s %s" % (err, err2)]))
            continue
        xname = json.loads(out2)["name"]
        lib_b = copy.deepcopy(library)
        if pa.get("name"):
            lib_b["devices"] = [d for d in lib_b["devices"] if d.get("name") != pa["name"]]
        lib_b_path = os.path.join(wd, "personas_b.json")
        json.dump(lib_b, open(lib_b_path, "w"))
        onu_b = {k: v for k, v in onu.items() if "gpon.onu." + k not in olt}
        rb = make_root(os.path.join(wd, "B"), lib_b, onu_b, env, s2)
        for f in glob.glob(os.path.join(inst, xname + ".*")):
            shutil.copyfile(f, os.path.join(rb, "etc/omci-ng/profiles", os.path.basename(f)))
        rc, out, err = run(binary, ["plan", "--root", rb, "--file", ef, "--labels"], "plan")
        if rc:
            results.append((s, "BROKEN", ["the plan refuses: %s" % err]))
            continue
        changes = [l for l in out.splitlines() if l.strip()]
        onu_b = apply_changes(onu_b, changes)
        unset = sorted(k for k in onu if k not in onu_b)
        sets = ["%s=%s" % (k, v) for k, v in sorted(onu_b.items()) if onu.get(k) != v]
        locs = sorted(glob.glob(os.path.join(inst, xname + ".*")))
        common = [sys.executable, "-I", os.path.join(HERE, "corpus_run.py"), "run", "--trees", trees, "--image", "head",
                  "--repo", REPO, "--jobs", "1", s]
        for side, extra in (("A", []), ("B", sum((["--unset", k] for k in unset), []) + sum((["--set", x] for x in sets), []) +
                                         ["--library", lib_b_path] + sum((["--local-profile", x] for x in locs), []))):
            od = os.path.join(a.out, "run_" + side)
            lg = os.path.join(a.out, "run_%s_%s.log" % (side, cr.safe(s)))
            with open(lg, "w") as f:
                subprocess.run(common + ["--out", od] + extra, stdout=f, stderr=subprocess.STDOUT)
        try:
            ra_, ax_a, rows_a, up_a = cg.build_view(os.path.join(a.out, "run_A"), s)
            rb_, ax_b, rows_b, up_b = cg.build_view(os.path.join(a.out, "run_B"), s)
        except (OSError, ValueError, KeyError) as e:
            results.append((s, "BROKEN", ["a side did not run: %s" % e]))
            continue
        lines = []
        pb = rb_.get("persona") or {}
        if pb.get("name") != xname:
            lines.append("B's replay ran base %s, not %s" % (pb.get("name"), xname))
        for ax in sorted(ax_a):
            if ax_a[ax] != ax_b[ax]:
                lines += ["%s: %s" % (ax, x) for x in cr.field_diff(ax_a[ax], ax_b[ax])[:4]]
        ra2 = [r[1:] for r in rows_a]
        rb2 = [r[1:] for r in rows_b]
        if ra2 != rb2:
            nd = sum(1 for x, y in zip(ra2, rb2) if x != y) + abs(len(ra2) - len(rb2))
            lines.append("answers: %d frame(s) differ (of %d / %d)" % (nd, len(ra2), len(rb2)))
        if up_a != up_b:
            lines.append("upload: only A %s, only B %s" % (sorted(up_a - up_b)[:6], sorted(up_b - up_a)[:6]))
        results.append((s, "SAME" if not lines else "DIFFERS", ["base %s -> %s, stack %s" % (
            pa.get("name") or "-", xname, (pa.get("stack") or {}).get("name") or "-")] + lines))
    worst = 0
    for s, c, lines in results:
        print("%-46s %s" % (s, c))
        for l in lines[:10]:
            print("      %s" % l)
        worst = max(worst, {"SAME": 0, "DIFFERS": 1, "BROKEN": 2}[c])
    print("profile_roundtrip corpus: %d session(s): %s" % (len(results), ", ".join(
        "%s %d" % (c, sum(1 for r in results if r[1] == c)) for c in ("SAME", "DIFFERS", "BROKEN"))))
    json.dump([{"session": s, "class": c, "lines": l} for s, c, l in results], open(os.path.join(a.out, "corpus.json"), "w"),
              indent=1)
    return worst


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("cmd", nargs="?", choices=("gate", "corpus"), default="gate")
    ap.add_argument("sessions", nargs="*")
    ap.add_argument("--work", default=None)
    ap.add_argument("--bin", default=None, help="a built profile_rt (default: build one from this tree into --work)")
    ap.add_argument("--only", default=None, help="only the cases whose name holds this text")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--trees", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("-v", "--verbose", action="store_true")

    def usage_error(msg):
        ap.print_usage(sys.stderr)
        print("profile_roundtrip: %s" % msg, file=sys.stderr)
        sys.exit(3)
    ap.error = usage_error
    a = ap.parse_intermixed_args(argv)
    tmp = None
    if not a.work:
        tmp = a.work = tempfile.mkdtemp(prefix="profile_rt_")
    a.work = os.path.abspath(a.work)
    os.makedirs(a.work, exist_ok=True)
    try:
        if a.list:
            cr, s2 = stock2_dir()
            for n, _o, _e in cases(json.load(open(os.path.join(TOP, "build", "personas.json"))), s2, cr, a.only,
                                   ("known_classes", "success_classes", "absent_classes", "refusals", "fixed_answers",
                                    "classes", "quirks", "ext_lengths", "omcc")):
                print(n)
            return 0
        if a.selftest:
            return selftest(a)
        if a.cmd == "corpus":
            if not a.trees or not a.out:
                usage_error("corpus needs --trees T and --out DIR")
            a.trees, a.out = os.path.abspath(a.trees), os.path.abspath(a.out)
            return corpus(a)
        if a.sessions:
            usage_error("sessions are the corpus half's (profile_roundtrip.py corpus …)")
        ok, bad, broken, n = gate(a)
        print("profile_roundtrip: %d case(s): %d fixpoint, %d differ, %d BROKEN" % (n, ok, len(bad), len(broken)))
        return 2 if broken else 1 if bad else 0
    except Broken as e:
        print("profile_roundtrip: BROKEN PROBE: %s" % e)
        return 2
    finally:
        if tmp and not a.verbose:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
