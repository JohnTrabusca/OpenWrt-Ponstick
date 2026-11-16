#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""profile_intake.py — a tester's exported ONT profile -> a PROVISIONAL library entry, "works on 1 line" (TASKS #734; W1189 §1.7
"Intake"). Host only: never run on a unit, and an entry it writes is never chosen automatically (W1189 §1.4 R1: a provisional
device is chosen only by its name).

    profile_intake.py EXPORT --report <port_scoping/tester_logs/DIR> [--name NAME] [--out <src/presets>] [--omng <build/mips/omng>]
                      [--omcid <build/mips/omcid>] [--trees T] [--skip-replay] [--operator T] [--country CC]
    profile_intake.py --selftest [--omng <build/mips/omng>]

THE CHECKS, each the one rule there is for it — nothing re-implemented here:
  1. the applet's own import (`omng profile import EXPORT --plan`, the MIPS build under qemu, its root a scratch tree): the caps,
     the allow-list reader, THE LOADER (`omcid --check-profile` on the very device file an install would write: --omcid, the
     build's), and its credential scan — here the SHAPES (another unit's serial, a MAC, encoded data): this host knows none of
     the tester's values; his own were searched on his unit when the export was made (the applet refuses an export before it
     writes one)
  2. tester_report.py's credential rule (port_scoping/scripts/tester_report.py credential_scan: every credential-named member, the
     scrubber's D38 list) over the export's text
  3. the line held: the export's verdict says O5 and at least one service reached the router
  4. the contributor's own recorded session replayed WITH the profile is not worse than his unit's own run: `corpus_identity.py
     profile --out D --profile EXPORT SESSION` (package V of W1189 builds that mode; until then this step is BROKEN PROBE and
     --skip-replay writes the entry with "replay: not run" in its provenance — never a silent pass)
  5. the entry joins the library: lib_dist.parts() (one name per entry, its stack known, its template named) and test_library's
     device_problems() / personal() over it
THE ENTRY: <out>/devices.d/<NAME>.json (the export's device, the template out to <out>/persona/<NAME>.ini and named by `mib`,
evidence provisional, `lines` = the contributor's one line, `operators`, provenance in `src` / `lines[0].src`: the report). NAME:
--name, else the export's name without x_ (the x_ space is the units' local profiles'). PROMOTION to model / maker is a
reviewed commit: a second independent line, or an OEM recording whose oem_answer_diff.py has 0 OPEN — the tool prints what is
missing.
Exit 0 written · 1 refused (the check, in words; nothing is left written) · 2 BROKEN PROBE (a program missing, a step that cannot
run) · 3 usage. Every qemu run belongs inside port_scoping/scripts/host_guard.sh (the caller's).
LIMITS: the shapes catch another unit's values by their form only (a credential with no recognisable form passes if the tester's
unit did not have it); the replay is corpus_identity's (its own LIMITS: the OLT's RECORDED requests).
"""
import argparse, copy, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ONG = os.path.abspath(os.path.join(HERE, "..", ".."))
TOP = os.path.dirname(ONG)
PR = os.path.join(ONG, "src", "presets")
sys.dont_write_bytecode = True
sys.path.insert(0, PR)
sys.path.insert(0, os.path.join(TOP, "port_scoping", "scripts"))

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,38}$")


class Refused(Exception):
    pass


class Broken(Exception):
    pass


# ------------------------------------------------------------------------------------------------------------ step 1: the applet
FAKE_ENV = "#!/bin/sh\necho bootdelay=3\n"
GPON = "config onu 'onu'\n"


def applet_import(export, omng, omcid, work):
    """`omng profile import EXPORT --plan --json` in a scratch root (no unit values; the loader = omcid): the plan, or Refused"""
    root = os.path.join(work, "root")
    for d in ("etc/config", "usr/sbin", "tmp", "var/run/omci-ng"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    with open(os.path.join(root, "etc/config/gpon"), "w") as f:
        f.write(GPON)
    p = os.path.join(root, "usr/sbin/fw_printenv")
    with open(p, "w") as f:
        f.write(FAKE_ENV)
    os.chmod(p, 0o755)
    p = os.path.join(root, "usr/sbin/omcid")
    with open(p, "w") as f:
        f.write("#!/bin/sh\nexec %s \"$@\"\n" % omcid)
    os.chmod(p, 0o755)
    env = dict(os.environ, OMNG_PROFILE_ROOT=root, QEMU_CPU="34Kf")
    stage = os.path.join(TOP, "openwrt-build", "openwrt", "staging_dir", "target-mips_24kc_musl")
    if not os.path.isdir(stage):
        stage = os.path.join(os.path.dirname(TOP), "openwrt-build", "openwrt", "staging_dir", "target-mips_24kc_musl")
    env.setdefault("QEMU_LD_PREFIX", os.path.join(stage, "root-lantiq") if os.path.isdir(os.path.join(stage, "root-lantiq")) else stage)
    try:
        r = subprocess.run([omng, "profile", "import", export, "--plan", "--json"], capture_output=True, text=True, env=env,
                           timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        raise Broken("omng profile could not run: %s" % e)
    try:
        j = json.loads(r.stdout) if r.stdout.strip() else None
    except ValueError:
        j = None
    if r.returncode == 0 and j and j.get("ok"):
        return j
    why = (j or {}).get("error") or r.stderr.strip()[-300:]
    if r.returncode in (3, 4):
        ref = (j or {}).get("refused")
        raise Refused("the module's own import refuses it: %s%s" % (why, (" (%s: %s)" % (ref["field"], ref["why"])) if ref else ""))
    raise Broken("omng profile import could not judge it (exit %d): %s" % (r.returncode, why))


# ------------------------------------------------------------------------------------------------------------ step 2: D38's rule
def credential_rule(text):
    import tester_report
    _, n = tester_report.credential_scan(text)
    if n:
        raise Refused("tester_report's credential rule finds %d credential value(s) in the export" % n)


# ------------------------------------------------------------------------------------------------------------ step 3: the line
def line_held(doc, op, cc):
    v = doc.get("verdict") or {}
    if v.get("o5") is not True:
        raise Refused("the export's line was not in O5 when it was made: no evidence the profile works on it")
    svcs = [s for s in v.get("services") or [] if s.get("delivered") is True]
    if not svcs:
        raise Refused("the export's line delivered no service to the router: no evidence the profile works on it")
    ln = doc.get("line") or {}
    op = op or ln.get("operator")
    cc = cc or ln.get("country")
    olt = ((ln.get("olt") or {}).get("vendor") or "")
    if not op or not cc:
        raise Refused("a line needs its operator and country (the export carries none: --operator / --country)")
    if not re.fullmatch(r"[A-Z]{2}", cc):
        raise Refused("the country must be two capital letters")
    if not re.fullmatch(r"[A-Za-z0-9]{4}", olt):
        raise Refused("the export does not name the OLT's vendor (4 characters): the line cannot be cited")
    return op, cc, olt, v, svcs


# ------------------------------------------------------------------------------------------------------------ step 4: the replay
def replay(export, session, trees, work):
    ci = os.path.join(HERE, "corpus_identity.py")
    src = open(ci).read()
    if '"profile"' not in src:
        raise Broken("the replay with a profile is corpus_identity.py's `profile` mode (package V of W1189), which this tree does "
                     "not have yet — --skip-replay writes the entry unreplayed (its provenance says so)")
    out = os.path.join(work, "replay")
    cmd = [sys.executable, "-I", ci, "profile", "--out", out, "--profile", export, session] + (["--trees", trees] if trees else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        res = json.load(open(os.path.join(out, "profile_check.json")))
    except (OSError, ValueError):
        raise Broken("corpus_identity.py profile gave no profile_check.json (exit %d): %s" % (r.returncode, r.stdout[-300:]))
    if res.get("not_worse") is not True:
        raise Refused("the contributor's own session replayed with the profile is worse than his unit's run: %s" %
                      (res.get("why") or "no reason given"))
    return res


# ------------------------------------------------------------------------------------------------------------ step 5: the entry
def entry_of(doc, name, op, cc, olt, verdict, svcs, report, replayed):
    dev = copy.deepcopy(doc["device"])
    tmpl = dev.pop("mib_text", None)
    dev.pop("mib", None)
    dev["name"] = name
    if tmpl:
        dev["mib"] = name + ".ini"
    dev["evidence"] = "provisional"
    rel = os.path.relpath(os.path.abspath(report), TOP)
    made = doc.get("made_with") or "?"
    dev["lines"] = [{"operator": op, "country": cc, "olt_vendor": olt, "image": made[:16],
                     "src": "DATA: %s — the contributor's export (made with %s): O5 held %s s, %d service(s) delivered (%s); "
                            "replay: %s" % (rel, made, verdict.get("held_s"), len(svcs),
                                            ", ".join(sorted({s.get("kind") or "?" for s in svcs})), replayed)}]
    ops = list(dev.get("operators") or [])
    if op not in ops:
        ops.append(op)
    dev["operators"] = ops[:16]
    bo = doc.get("based_on") or {}
    dev["src"] = ("INTAKE (tools/corpus/profile_intake.py): the profile a tester exported from his unit — based on %s, %d change(s) "
                  "— filed as %s; provisional until a second independent line or an OEM recording proves it" % (
                      bo.get("label") or bo.get("name") or "no shipped device", len(doc.get("changes") or []), rel))
    return dev, tmpl


def write_entry(out, dev, tmpl):
    import lib_dist, test_library
    dd, pd = os.path.join(out, "devices.d"), os.path.join(out, "persona")
    pj, pi = os.path.join(dd, dev["name"] + ".json"), os.path.join(pd, dev["name"] + ".ini")
    if os.path.exists(pj) or os.path.exists(pi):
        raise Refused("%s is a device of the library already" % dev["name"])
    probs = test_library.device_problems(dev, dev["name"], False) + ["%s at %s" % (r, p) for r, p, _ in test_library.personal(dev)]
    if probs:
        raise Refused("the entry does not pass the library's checks: " + "; ".join(probs[:4]))
    os.makedirs(dd, exist_ok=True)
    written = [pj]
    with open(pj, "w") as f:
        f.write(json.dumps(dev, indent=1, ensure_ascii=False) + "\n")
    if tmpl:
        os.makedirs(pd, exist_ok=True)
        with open(pi, "w") as f:
            f.write(tmpl)
        written.append(pi)
    try:
        lib_dist.parts(out)
    except lib_dist.Refused as e:
        for p in written:
            os.unlink(p)
        raise Refused("the entry does not join the library: %s" % e)
    return written


def intake(a, export, work):
    try:
        text = open(export, encoding="utf-8").read()
        doc = json.loads(text)
    except (OSError, ValueError) as e:
        raise Refused("%s is not a readable export: %s" % (export, e))
    if not isinstance(doc, dict) or doc.get("kind") != "export" or doc.get("format") != 3:
        raise Refused("%s is not a profile export (format 3, kind export)" % export)
    name = a.name or re.sub(r"^x_", "", str((doc.get("device") or {}).get("name") or ""))
    if not NAME_RE.match(name) or name.startswith("x_"):
        raise Refused("the entry's name %r is not one a library device may have (a-z, 0-9, _; never x_…): --name" % name)
    plan = applet_import(export, a.omng, a.omcid, work)
    credential_rule(text)
    op, cc, olt, verdict, svcs = line_held(doc, a.operator, a.country)
    if a.skip_replay:
        replayed = "not run (--skip-replay)"
    else:
        r = replay(export, os.path.basename(os.path.normpath(a.report)), a.trees, work)
        replayed = "not worse than the unit's own run (%s)" % (r.get("why") or "corpus_identity")
    dev, tmpl = entry_of(doc, name, op, cc, olt, verdict, svcs, a.report, replayed)
    written = write_entry(a.out, dev, tmpl)
    return plan, dev, written


# ------------------------------------------------------------------------------------------------------------ selftest
def selftest(a):
    import lib_dist
    work = tempfile.mkdtemp(prefix="pf_intake_")
    ok = bad = 0

    def check(cond, what, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
        else:
            bad += 1
            print("  FAIL %s %s" % (what, str(detail)[:400]))

    try:
        devs, labels, stacks = lib_dist.parts(PR)
        fgw6 = [d for d in devs if d["name"] == "fgw6"][0]
        pr = os.path.join(work, "presets")
        shutil.copytree(PR, pr, ignore=shutil.ignore_patterns("__pycache__"))
        stand = os.path.join(work, "omcid_standin")
        with open(stand, "w") as f:
            f.write("#!/bin/sh\n[ \"$1\" = --check-profile ] || exit 2\ngrep -q LOADER_REFUSES \"$2\" && { echo "
                    "'{\"ok\":false,\"error\":\"not a quirk word\"}'; exit 1; }\necho '{\"ok\":true,\"error\":null}'\n")
        os.chmod(stand, 0o755)
        dev = {k: v for k, v in fgw6.items() if not lib_dist.is_text(k) and k not in ("oem", "match", "lines", "operators", "mib")}
        dev["name"] = "x_mybox"
        dev["evidence"] = "provisional"
        dev["mib_text"] = open(os.path.join(PR, "persona", fgw6["mib"])).read()
        good = {"format": 3, "kind": "export", "made_with": "r681", "device": dev,
                "based_on": {"name": "fgw6", "key": None, "label": fgw6.get("label")}, "changes": [{"field": "ont_version",
                                                                                                    "from": "a", "to": "b"}],
                "stack_rows": [], "line": {"operator": "MEO", "country": "PT", "olt": {"vendor": "PTIN", "version": "1"}},
                "verdict": {"o5": True, "held_s": 86400, "mib_uploads": 1, "mib_resets_24h": 0,
                            "services": [{"kind": "internet", "delivered": True}]}}
        report = os.path.join(TOP, "port_scoping", "tester_logs", "2026-11-09_r679_notjones_ptin")

        def run(doc, name=None, replay_res=None, tag="x"):
            p = os.path.join(work, tag + ".json")
            with open(p, "w") as f:
                f.write(json.dumps(doc))
            ns = argparse.Namespace(name=name, out=pr, omng=a.omng, omcid=stand, operator=None, country=None,
                                    skip_replay=replay_res is None, trees=None, report=report)
            before = sorted(os.listdir(os.path.join(pr, "devices.d"))) + sorted(os.listdir(os.path.join(pr, "persona")))
            global replay
            keep = replay
            if replay_res is not None:
                replay = lambda *x: (_ for _ in ()).throw(Refused("worse: " + replay_res["why"])) if not replay_res["not_worse"] \
                    else replay_res
            try:
                res = ("ok", intake(ns, p, os.path.join(work, "w_" + tag)))
            except Refused as e:
                res = ("refused", str(e))
            except Broken as e:
                res = ("broken", str(e))
            finally:
                replay = keep
            after = sorted(os.listdir(os.path.join(pr, "devices.d"))) + sorted(os.listdir(os.path.join(pr, "persona")))
            return res, before, after

        (v, r), b0, a0 = run(good, tag="good")
        check(v == "ok", "a clean export becomes an entry", r)
        if v == "ok":
            e = json.load(open(os.path.join(pr, "devices.d", "mybox.json")))
            check(e["name"] == "mybox" and e["evidence"] == "provisional" and len(e["lines"]) == 1 and
                  e["lines"][0]["operator"] == "MEO" and e["lines"][0]["olt_vendor"] == "PTIN" and e["mib"] == "mybox.ini" and
                  "mib_text" not in e and "replay: not run" in e["lines"][0]["src"] and e["operators"] == ["MEO"],
                  "the entry: provisional, works on 1 line (cited), its template beside it, unreplayed said", json.dumps(e)[:400])
            check(open(os.path.join(pr, "persona", "mybox.ini")).read() == dev["mib_text"], "the template byte for byte")
            m = {d["name"] for d in lib_dist.parts(pr)[0]}
            check("mybox" in m, "the entry joins the library (lib_dist.parts)")
        cases = [
            ("a credential-named member (tester_report's rule)", lambda d: d["device"].setdefault("classes", []).append(
                {"class": 256, "password": "abc123x"}), None, "credential"),
            ("another unit's serial in the template (the applet's scan)", lambda d: d["device"].__setitem__(
                "mib_text", d["device"]["mib_text"] + "6 0x0101 ALCLF8E5D6C2\n"), None, "serial"),
            ("the loader refuses", lambda d: d["device"].__setitem__("quirks", ["LOADER_REFUSES"]), None, "not a quirk word"),
            ("the line did not hold", lambda d: d["verdict"].__setitem__("o5", False), None, "O5"),
            ("no service delivered", lambda d: d["verdict"].__setitem__("services", []), None, "no service"),
            ("a name the library has", lambda d: None, "fgw6", "already"),
            ("an x_ name asked for", lambda d: None, "x_y", "never x_"),
        ]
        for i, (what, mut, nm, want) in enumerate(cases):
            d = copy.deepcopy(good)
            d["device"]["name"] = "x_case%d" % i
            mut(d)
            (v, r), b, af = run(d, name=nm, tag="c%d" % i)
            check(v == "refused" and want in r and b == af, "refused, nothing written: " + what, "%s: %s" % (v, r))
        d = copy.deepcopy(good)
        d["device"]["name"] = "x_rep"
        (v, r), b, af = run(d, replay_res={"not_worse": False, "why": "the internet service no longer reaches the router"},
                            tag="rep")
        check(v == "refused" and "worse" in r and b == af, "the replay worse than the unit's run: refused", r)
        (v, r), b, af = run(dict(d, device=dict(d["device"], name="x_rep2")), replay_res={"not_worse": True, "why": "SAME"},
                            tag="rep2")
        check(v == "ok" and os.path.exists(os.path.join(pr, "devices.d", "rep2.json")) and
              "not worse" in json.load(open(os.path.join(pr, "devices.d", "rep2.json")))["lines"][0]["src"],
              "the replay not worse: written, said in the line's source", r)
        # the replay step without corpus_identity's profile mode: BROKEN PROBE, never a pass
        try:
            replay(os.path.join(work, "good.json"), "x", None, work)
            src_has = True
        except Broken:
            src_has = False
        except Exception:  # noqa: BLE001
            src_has = True
        check(src_has == ('"profile"' in open(os.path.join(HERE, "corpus_identity.py")).read()),
              "the replay is BROKEN PROBE while corpus_identity has no profile mode")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("profile_intake selftest: %d checks, %d failed" % (ok + bad, bad))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export", nargs="?")
    ap.add_argument("--report")
    ap.add_argument("--name")
    ap.add_argument("--out", default=PR)
    ap.add_argument("--omng", default=os.path.join(ONG, "build", "mips", "omng"))
    ap.add_argument("--omcid", default=os.path.join(ONG, "build", "mips", "omcid"))
    ap.add_argument("--trees")
    ap.add_argument("--operator")
    ap.add_argument("--country")
    ap.add_argument("--skip-replay", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    try:
        a = ap.parse_args()
    except SystemExit as e:
        sys.exit(0 if e.code == 0 else 3)
    if not os.path.isfile(a.omng):
        print("BROKEN PROBE: no %s (make -C omci-utils-ng build/mips/omng)" % a.omng)
        sys.exit(2)
    if a.selftest:
        sys.exit(selftest(a))
    if not a.export or not a.report:
        print("usage: profile_intake.py EXPORT --report <tester_logs dir> [options] (see --help)")
        sys.exit(3)
    if not os.path.isdir(a.report):
        print("usage: --report %s is not a directory" % a.report)
        sys.exit(3)
    work = tempfile.mkdtemp(prefix="pf_intake_")
    try:
        plan, dev, written = intake(a, os.path.abspath(a.export), work)
    except Refused as e:
        print("REFUSED: %s" % e)
        sys.exit(1)
    except Broken as e:
        print("BROKEN PROBE: %s" % e)
        sys.exit(2)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("written: %s" % ", ".join(os.path.relpath(p, TOP) for p in written))
    print("grade: provisional — works on 1 line (%s, %s); chosen only by its name, never automatically" % (
        dev["lines"][0]["operator"], dev["lines"][0]["country"]))
    print("the import's plan on a unit: %d change(s); %s" % (len(plan.get("changes") or []), "; ".join(plan.get("warnings") or [])))
    print("promotion to model / maker (a reviewed commit) needs: a second independent line, or an OEM recording whose "
          "oem_answer_diff.py has 0 OPEN")
    sys.exit(0)


if __name__ == "__main__":
    main()
