#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""corpus_run.py - TASKS #672 step 0 (W961): THE CORPUS RUNNER. Every recorded OLT session of the tester corpus (and the
household captures) replayed into OUR omcid under the fake GPON driver, and the END STATE the driver is left in - the GPE's VLAN
tables as `omng vlan_hw` reads them (its own walk and decoder, src/vlan_hw/vh.c, compiled for the host), plus every typed driver
request's last value - written as one normalised JSON per session. Calibrated against the unit's own read-back where a report
carries one (the vlan_hw documents of its slow ticks): a runner that cannot reproduce today is a BROKEN PROBE.

    corpus_run.py prepare  --trees DIR [--labels r660,r657,r653,head]       per image: its omci-utils-ng tree (git archive of the
                                                                            commit that built it), the CHIP STATE fake patch, its
                                                                            instrumented omcid (omcid_xdiff) and vh_host
    corpus_run.py inventory [--corpus DIR] [--household DIR] [--json OUT]   every session, its inputs, image, read-back
    corpus_run.py run      --trees DIR --out DIR [SESSION…] [--jobs N] [--image LABEL] [--recipe auto|recorded|live|off]
                           [--mutant NAME]                                   end states (OUT/<session>.json + work dirs)
    corpus_run.py calibrate --out DIR [SESSION…] [--json OUT]               end state vs the unit's vlan_hw read-back
    corpus_run.py check    --out DIR --goldens DIR [SESSION…]               end states vs the stored goldens
    corpus_run.py selftest --trees DIR [--session S]                        a mutant must make calibration FAIL

A SESSION is a report directory name under --corpus (port_scoping/tester_logs) or `household:<name>` for a capture under
--household (device_backup/; personal data: its products stay under --out, never the repository).

THE PIPELINE (each step re-derived from the code, W961 §1):
  1. the image: the report's BUILD md5 of omcid -> the commit whose `make build/mips/omcid.stripped` gives those bytes (IMAGES:
     each pair measured by building it, W961 §2); its tree's OWN harness (tools/omcid_exec_diff/omcid_exec_diff.py) runs it.
  2. the feed: the recording (run-omci_trace) cut to [the last MIB reset before the read-back, the read-back's uptime] when
     the ring holds that reset; else the session mib2rec.py rebuilds from the MIB snapshot's per-ME history; else (no
     snapshot) the whole recording when it holds every record since the ring was created, #1 on (W992: an OLT that never
     resets the MIB; a feed without a Create then needs no MIB document). Values the text
     omits come from the report's MIB snapshot through omci_encode.py (the harness's phase-3 encoder). A Create's body: the
     recording's own values when it printed them (a decoder since W996 does), else the snapshot's (the END state); which one,
     per ME: <work>/create_bodies.txt and run.create_bodies.
  3. the configuration: the report's `uci show` gpon.onu.* (credentials blanked by the scrub are left out) and omci_rules.*,
     the image's shipped rule files + omci_rules.config; OUR omcid started with NO argv (it configures itself from UCI + the
     env since #619, as on the unit); the OMCC GEM port (PLOAM-assigned) from the report's read-back when it has one.
  4. the recipe: `recorded` = the unit's own recipe.json writes injected through omcid's command line after the last frame
     at or before each run's end time, the in-process recipe switched off (gpon.onu.iopmask 0); `live` = iopmask as the report
     had it and omcid's own recipe runs (after the feed: the harness feeds lock-step, so MIB-quiet comes at its end); `auto` =
     recorded when the report's recipe.json has the runs, else live.
  5. the fake driver keeps the CHIP STATE (omcidev_core.h, opt-in /fix/state/chip): table rows of TABLE_ENTRY_SET/WRITE, the
     ext-VLAN rows of gpe_ext_vlan_set, the tagging filters of gpe_vlan_tagging_filter_create/delete, T-CONTs and GEM ports.
     A sentinel Get (ONU-G) after the feed (and the recipe) makes the model dump that state at its pop (out/state_pop.txt).
  6. the read-back: the driver's reply text for every command vlan_hw's walk can send (gpegpg / gpetr / gpevtfg: OUR driver's
     CLI wrappers' formats) -> vh_host (vh.c of the IMAGE's tree) -> the vlan_hw section; the other typed requests: the last
     in-bytes of each (request, first in-word) - `api` (QoS, LAN port, GEM, T-CONT …: what qos_hw would read is not modelled).

OUTPUT (OUT/<session>.json): {"session", "image", "inputs", "recipe", "vlan_hw" (raw section), "canon" (index-free view),
"api", "service_map" (omcid's own Service Map document as the session's end left it, var/run/omci-ng/service_map.json, its
SERVICE_MAP_VOLATILE members dropped; null when omcid wrote none - W995, the corpus gate's service_map axis), "uncalibrated",
"notes"}. UNCALIBRATED (W1000, W991 G14 / §2): a recording made before W996 prints no Create body, so those values come from the
report's MIB snapshot - the END state, which also holds every write the old recipe layer made INTO the MIB; `uncalibrated.marks`
lists each (class, inst, attr) the feed took from the snapshot (SNAP / STALE parts, prior-filled zeros; not a pointer fed null,
never a printed TEXT value) whose value EQUALS the last recorded recipe `meads` write to it in the session's window (its MIB reset
to the next), `unattributed` counts the writes naming no attribute (`rmr`, printed as a byte count; `mec`), `in_map` the Service Map
members naming a marked ME (or the TP a marked ME 47 a3 / a4 selects). The OLT's own value is not recoverable; the mark is not an
axis (no golden moves); corpus_gate.py prints it. The run's line ends `UNCALIBRATED N value(s)`.
`volatile` lists what is normalised. Every child (a worker, and the harness's daemons through image_box) dies with its parent
(spawn_tied: PR_SET_PDEATHSIG), so a killed runner - or a killed corpus_gate.py above it - leaves no session running (W991 §0). Exit: 0 every compared session EQUAL / its golden · 1 a difference · 2 BROKEN
PROBE (a tree / binary / input missing, the daemon never reached its loop, no frame popped, the sentinel's state never dumped,
vh_host failed) · 3 usage. Every qemu run must be inside port_scoping/scripts/host_guard.sh (the caller's job).
LIMITS: the README of tools/corpus (W961_corpus_runner.md §LIMITATIONS)."""
import argparse, glob, hashlib, importlib.util, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_DEFAULT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.dont_write_bytecode = True

# omcid md5 (the report's BUILD line) -> (label, commit): each pair MEASURED — `git archive <commit> omci-utils-ng`, then
# `make build/mips/omcid.stripped` gives exactly these bytes (W961 §2, 2026-10-28)
IMAGES = {
    "f76445efe805d25691af65a050cb0e87": ("r660", "cfc03a9e"),
    "f9a59f1550d44b6f0cc45f3c55213f4e": ("r657", "a60faeb2"),
    "63728703df539335e77b1b545c8ba9ed": ("r653", "9d55621a"),
    "5e240bc17258f68aed9ef50ac82bce3a": ("r662", "9c6213c9"),      # (364aab69 builds the same bytes)
}
# an image whose own harness predates the pieces the runner needs (session()'s prep / steps / argv_mode, TASKS #620 2026-10-16)
# runs its omcid_xdiff under the nearest later tree's harness (the same fake-driver ABI: both rt/-era, W961 §2)
HARNESS_OF = {"r653": "r657"}
# how an image's omcid is started and where its recipe ran (DATA: r653's omcid reads /etc/mib.ini when started bare — it was
# configured by omcid.sh's argv until TASKS #619, and its recipe ran in vlan_injector under omci_ngd until TASKS #632 N2.2, so
# its recipe can only be the unit's RECORDED writes; r657 configures itself, but its recipe still ran in vlan_injector, spawned by
# omci_ngd (src/omci_ngd/omci_ngd.c:15 at a60faeb2), which the harness does not run; W961 §3.4)
START_OF = {"r653": {"argv": "stock2", "recipe": "recorded"}, "r657": {"recipe": "recorded"}}
NOT_OURS = {"5a40144bb68f036c68cf30a45bef1d79": "stock2's vendor omcid (+ lib_hook / vlan_injector)"}
HEAD_LABEL = "head"
COP_WORDS = {17: 2, 25: 4, 33: 2, 41: 2, 42: 2, 43: 2}       # cop_tbl_cfg entry_width / 32 (vh.c TBL[], W642 §2)
PE_WORDS = {65: 4, 67: 8}                                    # pe_tbl_cfg entry_width / 32
ROWS = {17: 128, 25: 256, 33: 256, 41: 128, 42: 1024, 43: 1024, 65: 88, 67: 8}
VOLATILE = ["vlan_hw.cost_ms (time)", "gem_ports[].idx (gpix: the driver's first free index, allocation order)",
            "tagging_filters[].idx + bridge_ports[].ingress_filter/egress_filter (the driver's first free header)",
            "ext_vlans[].idx / rule_ptr / dscp_ptr + the GEM / LAN references to them (omcid's own index allocation)",
            "the OMCC GEM port (PLOAM-assigned; from the report's read-back, else absent)",
            "api: T-CONT Alloc-IDs and egress port numbers as the PLOAM fixture placed them"]
SKIP_UCI = re.compile(r"(serial|password|passwd|loid|lpwd|goi|mac|ethaddr|^sn$|key)", re.I)


MUTANT_WHY = {"no-chip": "the fake driver keeps no CHIP STATE (no ext-VLAN rows, no tagging filters)",
              "no-olt-vendor": "the OLT-G vendor id stays the scrub's XXXX",
              "no-unset": "a Create's superseded pointers keep the snapshot's end value",
              "no-recipe": "no recipe at all (neither the recorded writes nor omcid's own: gpon.onu.iopmask 0)"}
MUTANTS = tuple(MUTANT_WHY)


# the Service Map members that depend on WHEN the compile ran, not on what the session fed: dropped from OUT's service_map
SERVICE_MAP_VOLATILE = ("compiled_ms", "mib_gen", "pid", "updated_s")   # W1007: + the header (the writer's pid, the compile's second)


def service_map_view(doc):
    """the compared Service Map: omcid's document without its SERVICE_MAP_VOLATILE members; None stays None"""
    if not isinstance(doc, dict):
        return doc
    return {k: v for k, v in doc.items() if k not in SERVICE_MAP_VOLATILE}


def _tie_to_parent(ppid):
    """preexec_fn: SIGTERM this child when the process that started it dies (by any signal, SIGKILL included); a parent
    already gone before the prctl took effect ends the child at once"""
    def f():
        try:
            import ctypes, signal
            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0)     # PR_SET_PDEATHSIG = 1
        except Exception:
            pass
        if os.getppid() != ppid:
            os._exit(1)
    return f


def spawn_tied(argv, **kw):
    """subprocess.Popen whose child dies with this process (W991 §0: a killed corpus_gate.py left corpus_run.py finishing all
    39 sessions). Python's default SIGTERM action ends the child, whose own spawn_tied children then follow it."""
    return subprocess.Popen(argv, preexec_fn=_tie_to_parent(os.getpid()), **kw)


class Broken(Exception):
    pass


class NotRun(Exception):
    """the session's inputs cannot be replayed (not a probe failure): worker rc 3"""


def die(msg):
    print("corpus_run: BROKEN PROBE: %s" % msg, flush=True)
    sys.exit(2)


# ---------------------------------------------------------------------------------------------------------------- reports
def read(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def docs_in(path, tool):
    """every omci-ng/1 document of `tool` in a pon_watch file: (line, document)"""
    out = []
    for i, l in enumerate(read(path).splitlines()):
        if l.startswith("{") and ('"tool":"%s"' % tool) in l[:120]:
            try:
                out.append((i + 1, json.loads(l)))
            except ValueError:
                pass
    return out


def tick_uptime(path):
    m = re.search(r"^# pon_watch snapshot \S+ tick=(\d+) uptime=([\d.]+)", read(path), re.M)
    return (int(m.group(1)), float(m.group(2))) if m else (None, None)


def build_file(d):
    for n in ("BUILD.scrubbed.txt", "BUILD.txt"):
        if os.path.isfile(os.path.join(d, n)):
            return os.path.join(d, n)
    b = sorted(glob.glob(os.path.join(d, "*BUILD*.txt")))
    return b[0] if b else None


def uci_of(build_text, pkg):
    out = {}
    for l in build_text.splitlines():
        m = re.match(r"^%s\.([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)='(.*)'$" % pkg, l)
        if m:
            out.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    return out


def recording_resets(rec):
    """[(seq, t)] of every MIB reset request in a text recording"""
    out = []
    for l in read(rec).splitlines():
        m = re.match(r"^#(\d+) t=(\d+)s down OLT>ONU tci=0x[0-9a-f]+ MIB reset request", l)
        if m:
            out.append((int(m.group(1)), int(m.group(2))))
    return out


def recording_whole(rec):
    """the recording holds EVERY record since the ring was created: its records are #1..#N without a hole and the newest dump
    says N were written (omci_trace's header). Such a session is replayable from its first frame without a MIB reset: no OLT
    frame came before #1, so omcid's MIB was the template's, the state a MIB reset gives (W992: a CTC OLT that checks the LOID
    and deregisters never resets the MIB — 2026-10-24_daniil_friend_cn, 144 records, 0 skipped)"""
    t = read(rec)
    seqs = [int(m.group(1)) for m in re.finditer(r"^#(\d+) t=\d+s ", t, re.M)]
    hdr = re.findall(r"^# omci_trace: \d+ record\(s\) shown, (\d+) written since the ring was created", t, re.M)
    return bool(seqs and hdr and sorted(set(seqs)) == list(range(1, int(hdr[-1]) + 1)))


def recording_span(rec):
    seqs = [(int(m.group(1)), int(m.group(2))) for m in re.finditer(r"^#(\d+) t=(\d+)s ", read(rec), re.M)]
    return (seqs[0], seqs[-1]) if seqs else (None, None)


def session_info(d, name):
    """everything the runner needs to know about one report directory (DATA, read from its files)"""
    info = {"session": name, "dir": d, "image": None, "image_why": None, "recording": None, "mib": None, "readbacks": [],
            "recipe_runs": [], "uci": {}, "rules_uci": {}, "template": None, "user_rules": [], "omcc_gem": None}
    b = build_file(d)
    bt = read(b) if b else ""
    m = re.search(r"^([0-9a-f]{32})  /(?:opt/lantiq/bin|usr/sbin)/omcid$", bt, re.M)
    md5 = m.group(1) if m else None
    info["omcid_md5"] = md5
    if md5 in IMAGES:
        info["image"], info["image_why"] = IMAGES[md5][0], "BUILD omcid md5 %s = %s's (commit %s)" % (md5, *IMAGES[md5])
    elif md5 in NOT_OURS:
        info["image_why"] = "BUILD omcid md5 %s = %s: not OUR omcid" % (md5, NOT_OURS[md5])
    else:
        info["image_why"] = "BUILD omcid md5 %s: no commit known to build it" % md5
    info["uci"] = {k: v for k, v in (uci_of(bt, "gpon").get("onu") or {}).items()
                   if not SKIP_UCI.search(k) and v not in ("<blanked>",) and "*" not in v}
    info["rules_uci"] = uci_of(bt, "omci_rules")
    lct = uci_of(bt, "network").get("lct") or {}
    info["lct_device"] = lct.get("device") or lct.get("ifname") or "lct0"     # the image's LCT netdev (our images: device)
    for n in ("run-omci_trace.scrubbed.txt", "run-omci_trace.txt", "omci_trace.log"):
        if os.path.isfile(os.path.join(d, n)):
            info["recording"] = os.path.join(d, n)
            break
    for n in ("run-mib.scrubbed.txt", "run-mib.txt", "mib.log"):
        if os.path.isfile(os.path.join(d, n)):
            info["mib"] = os.path.join(d, n)
            break
    ticks = sorted(f for f in glob.glob(os.path.join(d, "*.txt")) if re.match(r"^\d+(\.scrubbed)?\.txt$", os.path.basename(f)))
    for f in ticks:
        tick, up = tick_uptime(f)
        rdocs = docs_in(f, "recipe")
        for ln, doc in docs_in(f, "vlan_hw"):
            info["readbacks"].append({"file": f, "line": ln, "tick": tick, "uptime": up,
                                      "recipe_doc": bool(rdocs),       # the same snapshot's recipe.json: the runs it had seen
                                      "recipe_starts": [r.get("start_s") for _l, d in rdocs
                                                        for r in (d.get("recipe") or {}).get("runs") or []]})
            if info["omcc_gem"] is None:
                for g in (doc.get("vlan_hw") or {}).get("gem_ports") or []:
                    if g.get("is_omci"):
                        info["omcc_gem"] = g["id"]
        for _ln, doc in docs_in(f, "recipe"):
            for r in (doc.get("recipe") or {}).get("runs") or []:
                key = (r.get("start_s"), r.get("end_s"))
                if key not in [(x.get("start_s"), x.get("end_s")) for x in info["recipe_runs"]]:
                    info["recipe_runs"].append(r)
        for _ln, doc in docs_in(f, "omcid"):
            t = ((doc.get("omcid") or {}).get("mib") or {}).get("template")
            if t:
                info["template"] = t
        for _ln, doc in docs_in(f, "ngd_rules"):
            fl = (((doc.get("ngd_rules") or {}).get("load")) or {}).get("files") or []
            info["user_rules"] = [x for x in fl if x.get("origin") == "user"]
    return info


def inventory(corpus, household):
    out = []
    for d in sorted(glob.glob(os.path.join(corpus, "*"))):
        if os.path.isdir(d):
            i = session_info(d, os.path.basename(d))
            if i["recording"] or i["mib"]:
                out.append(i)
    for d in household or []:
        i = session_info(d, "household:" + os.path.basename(os.path.normpath(d)))
        if i["recording"] or i["mib"]:
            out.append(i)
    return out


def plan(info, recipe_mode):
    """the feed, the read-back to calibrate against and the recipe mode of a session (DATA from its files; the reasons kept)"""
    p = {"feed": None, "why": None, "cut": None, "readback": None, "recipe": None, "cli": []}
    rb = info["readbacks"][-1] if info["readbacks"] else None
    rec = info["recording"]
    resets = recording_resets(rec) if rec else []
    upto = rb["uptime"] if rb else None
    last = [r for r in resets if upto is None or r[1] <= upto]
    if rec and last:
        p["feed"], p["cut"] = "recording", {"from_seq": last[-1][0], "t_from": last[-1][1], "t_to": upto}
        p["why"] = "the recording holds the last MIB reset before the read-back (#%d t=%ds)" % last[-1]
    elif info["mib"]:
        p["feed"] = "mib"
        p["why"] = ("the recording holds no MIB reset before the read-back" if rec else "no recording") + \
            ": the session rebuilt from the MIB snapshot's per-ME history (mib2rec.py)"
    elif rec and not resets and recording_whole(rec):
        first, _ = recording_span(rec)
        p["feed"], p["cut"] = "recording", {"from_seq": first[0], "t_from": first[1], "t_to": upto}
        p["why"] = ("the recording holds no MIB reset but every record since the ring was created (#%d t=%ds on), and there "
                    "is no MIB snapshot" % first)
    else:
        p["feed"], p["why"] = None, "neither a recording with a MIB reset nor a MIB snapshot"
    p["readback"] = rb
    if rb and p["feed"] == "mib":
        built = sorted(mib_docs(info))
        if built and rb["uptime"] < built[0]:
            p["readback"], p["readback_refused"] = None, (
                "the only read-back (tick %s, %.0f s) predates every MIB document (first built %.0f s): it shows the module "
                "before this provisioning" % (rb["tick"], rb["uptime"], built[0]))
    runs = [r for r in info["recipe_runs"] if p["cut"] is None or
            (r.get("start_s") is not None and r["start_s"] >= p["cut"]["t_from"] and (upto is None or r["end_s"] <= upto))]
    # live by default: the unit's recipe.json names an injected OMCI message only as "rmr (N bytes)", so its writes cannot be
    # replayed whole (W961 §3.3: Wacke's runs create ME 171 65533 that way); the recorded writes CHECK the live run instead
    p["recipe"] = "live" if recipe_mode == "auto" else recipe_mode
    p["recipe_runs"] = runs
    # a read-back taken BEFORE the session's first recipe run shows the OLT's provisioning alone (Wacke hostdown 10-26: tick 0 at
    # 30 s, the recipe ran later): the recipe is left out, so the end state is the one that read-back saw
    seen = [x for x in (rb or {}).get("recipe_starts") or [] if x is not None and p["cut"] and x >= p["cut"]["t_from"]]
    if recipe_mode == "auto" and rb and rb.get("recipe_doc") and p["cut"] and not seen:
        p["recipe"], p["recipe_why"] = "off", ("the read-back's own recipe.json (tick %s, %.0f s) holds no run of this session: "
                                               "the unit had not run the recipe yet" % (rb["tick"], rb["uptime"]))
    elif recipe_mode == "auto" and rb and not rb.get("recipe_doc") and info.get("image") and info["image"] not in START_OF:
        # an in-process recipe (r660 on) writes recipe.json at its first run's end: a slow tick without one was taken before
        # that (Wacke hostdown 10-26: tick 0 at 30 s, its syslog's "Proceeding" 3 min later)
        p["recipe"], p["recipe_why"] = "off", ("the read-back's snapshot (tick %s, %.0f s) holds no recipe.json: the unit's "
                                               "in-process recipe had not finished a run yet" % (rb["tick"], rb["uptime"]))
    return p


# ---------------------------------------------------------------------------------------------------------------- prepare
def prepare(a):
    repo = a.repo
    for lab in a.labels.split(","):
        commit = {v[0]: v[1] for v in IMAGES.values()}.get(lab) or ("HEAD" if lab == HEAD_LABEL else None)
        if not commit:
            die("no commit for image %s" % lab)
        t = os.path.join(a.trees, lab)
        top = os.path.join(t, "omci-utils-ng")
        if not os.path.isdir(top):
            os.makedirs(t, exist_ok=True)
            subprocess.run("git -C %s archive %s omci-utils-ng | tar -x -C %s" % (repo, commit, t), shell=True, check=True)
            # W995: the commit the tree IS (HEAD resolved when it was archived), for the goldens a run pins
            rev = subprocess.run(["git", "-C", repo, "rev-parse", "--short", commit], capture_output=True, text=True).stdout.strip()
            open(os.path.join(t, "COMMIT"), "w").write(rev + "\n")
        core = os.path.join(top, "tools", "omcid_exec_diff", "omcidev_core.h")
        if "THE CHIP STATE (W961" not in read(core):
            r = subprocess.run(["patch", "-s", core, os.path.join(HERE, "chip_state.patch.txt")])
            if r.returncode != 0:
                die("%s: the chip-state patch does not apply" % lab)
        r = subprocess.run(["make", "-C", top, "-j4", "BIG=" + repo, "omcid-xdiff-bin"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.STDOUT)
        if r.returncode != 0:
            die("%s: make omcid-xdiff-bin failed" % lab)
        mk = read(os.path.join(top, "Makefile"))
        m = re.search(r"^PURE_SRC\s*:=((?:.*\\\n)*.*)$", mk, re.M)
        pure = m.group(1).replace("\\\n", " ").split() if m else []
        cmd = ["gcc", "-std=gnu11", "-O1", "-w", "-Ilib", "-Irt", "-Isrc/vlan_hw", "-Isrc/qos_hw", "-Isrc/common",
               "-Isrc/omci_ngd", "-o", os.path.join(t, "vh_host"), os.path.join(HERE, "vh_host.c"), "src/vlan_hw/vh.c",
               "src/qos_hw/qh.c", "src/omci_ngd/ngd_live.c", "src/common/omng_status.c"] + pure
        r = subprocess.run(cmd, cwd=top)
        if r.returncode != 0:
            die("%s: vh_host did not build" % lab)
        print("prepared %s (%s): %s" % (lab, commit, t))
    return 0


# ---------------------------------------------------------------------------------------------------------------- the worker
def load_harness(tree):
    path = os.path.join(tree, "omci-utils-ng", "tools", "omcid_exec_diff", "omcid_exec_diff.py")
    if not os.path.isfile(path):
        raise Broken("no harness %s" % path)
    spec = importlib.util.spec_from_file_location("oxd", path)
    m = importlib.util.module_from_spec(spec)
    sys.modules["oxd"] = m
    spec.loader.exec_module(m)
    return m


def harness_args(m, argv):
    """the harness's own parser defaults + argv (main() builds the parser; its parse_args is caught)"""
    class _Cap(Exception):
        pass
    orig = argparse.ArgumentParser.parse_args

    def cap(self, args=None, namespace=None):
        raise _Cap(orig(self, args, namespace))
    argparse.ArgumentParser.parse_args = cap
    old = sys.argv
    sys.argv = ["omcid_exec_diff.py"] + argv
    try:
        m.main()
    except _Cap as e:
        return e.args[0]
    finally:
        argparse.ArgumentParser.parse_args = orig
        sys.argv = old
    raise Broken("the harness's main() returned before parsing its arguments")


def mib_docs(info):
    """{built_s: ((tick, uptime), line)} — every complete MIB document of the report (run-mib + every tick file's). The run-mib
    file alone lacks the documents pon_watch wrote after change.log filled (MEO: run-mib holds built_s 173 and 962, the
    read-back's session began at 12448)"""
    docs = {}
    files = ([info["mib"]] if info.get("mib") else []) + sorted(
        f for f in glob.glob(os.path.join(info["dir"], "*.txt")) if re.match(r"^\d+(\.scrubbed)?\.txt$", os.path.basename(f)))
    for f in files:
        tick = None
        for l in read(f).splitlines():
            m = re.match(r"^# pon_watch (?:snapshot \S+ )?tick=(\d+) uptime=([\d.]+)", l)
            if m:
                tick = (m.group(1), m.group(2))
                continue
            if l.startswith("{") and re.search(r'"tool": *"mib"', l[:80]):
                try:
                    j = json.loads(l)["mib"]
                except (ValueError, KeyError):
                    continue
                b = float(j.get("built_s") or 0)
                if j.get("complete") and b not in docs:
                    docs[b] = (tick or ("0", str(b)), l)
    return docs


def snapshot_file(info, dst, upto=None):
    """the MIB documents built at or before `upto` (all when None), oldest first, each after a `# pon_watch tick=` line
    (omci_encode.load_snapshots positions a document by its build time on the recording's clock; mib2rec reads the LAST one)"""
    docs = {b: v for b, v in mib_docs(info).items() if upto is None or b <= upto}
    with open(dst, "w") as o:
        for b in sorted(docs):
            (t, u), l = docs[b]
            o.write("# pon_watch tick=%s uptime=%s\n%s\n" % (t, u, l))
    return len(docs)


def cut_recording(src, dst, from_seq, t_to):
    """the records #from_seq.. up to uptime t_to (a record's attribute lines follow it)"""
    keep, out = False, []
    for l in read(src).splitlines():
        m = re.match(r"^#(\d+) t=(\d+)s ", l)
        if m:
            keep = int(m.group(1)) >= from_seq and (t_to is None or int(m.group(2)) <= t_to)
        if keep:
            out.append(l)
    open(dst, "w").write("\n".join(out) + "\n")
    return len([l for l in out if l.startswith("#")])


def pol_writes(root):
    """the writes omcid's in-process recipe executor made (xdiff.mk's --wrap=omcid_recipe_wnote: `N POL REQ <len> <hex>` in
    /out/cli.log), as request texts"""
    out = []
    for l in root.read("out/cli.log").decode("latin-1").splitlines():
        mm = re.match(r"^\d+ POL REQ \d+ ([0-9a-f]*)$", l)
        if mm:
            out.append(" ".join(bytes.fromhex(mm.group(1)).decode("latin-1").split()))
    return out


def rmr_len(text):
    """the byte count vlan_injector's recipe.json prints for an `rmr` (an injected OMCI message): the hex after the verb"""
    return len(text.split()) - 1


def unset_stale_creates(m, frames):
    """THE RUNNER'S FIX to the encoder's STALE fill of a CREATE (W961 §3.2, MEO's 802.1p mappers): the scrubbed text holds no
    Create body, so a set-by-create value the snapshot holds but a LATER Set of the feed overwrote is the end value, not the
    Create's; fed at the Create it makes that Set a no-op for omcid's change test (stock2's is_data_updated), and the update
    the Set drove on the unit never runs (MEO: the mapper's GEM rows never joined their bridge port). Such a value is fed
    UNSET instead - POINTERS ONLY, as 0xff bytes (G.988's null pointer): MEO's read-back shows its ME 84 Creates DID carry
    their TCI list (the filters' allocation order), so a non-pointer value keeps the snapshot. Returns what was changed."""
    out = []
    for f in frames:
        if f.get("act") != 4 or not f.get("frame") or not f.get("parts"):
            continue
        fr = bytearray(f["frame"])
        hit = []
        for pt in f["parts"]:
            if pt["src"] == "STALE" and re.search(r"superseded by #\d+ \(set\)", pt["what"]) and \
                    re.search(r"pointer|ptr", pt["what"].split(":")[0], re.I):
                fill = 0xff
                for k in range(pt["off"], pt["off"] + pt["len"]):
                    fr[k] = fill
                hit.append(pt["what"][:60])
        if not hit:
            continue
        nf = m.baseline(f["tci"], 4, f["cls"], f["inst"], bytes(fr[8:40]))
        if m.baseline(f["tci"], 4, f["cls"], f["inst"], bytes(f["frame"][8:40])) != bytes(f["frame"]):
            out.append({"seq": f.get("rec_seq"), "skipped": "the harness's baseline() does not rebuild this frame"})
            continue
        f["frame"] = nf
        out.append({"seq": f.get("rec_seq"), "cls": f["cls"], "inst": f["inst"], "unset": hit})
    return out


def prior_fill_creates(m, frames, recs, info):
    """THE RUNNER'S FIX to a Create the encoder fed ZERO because no MIB document was taken after it (W961 §3.2: Daniil run2's
    second session — no document after its MIB reset, its ME 171 0x5e01 Create zero-filled, answered 3 where the unit answered
    0, and every later write to it 5): the value from the LATEST document of the report that holds that attribute of that ME,
    i.e. an EARLIER session's — the encoder's own STALE inference (an OLT re-provisions the same way), applied across a MIB reset.
    A POINTER a later Set of the feed writes is still fed null (unset_stale_creates' rule). Returns what was filled."""
    vals, docs = {}, mib_docs(info)
    for b in sorted(docs):
        try:
            j = json.loads(docs[b][1])["mib"]
        except (ValueError, KeyError):
            continue
        for me in j.get("mes") or []:
            for n, at in (me.get("attrs") or {}).items():
                raw = at.get("raw")
                if isinstance(raw, str) and re.fullmatch(r"(?:[0-9a-f]{2})+", raw):
                    vals[(me["class"], me["inst"], int(n))] = bytes.fromhex(raw)
    later = []
    for r in recs:
        mm = re.match(r"^Set request class (\d+) .*inst 0x([0-9a-f]+) mask 0x([0-9a-f]+)", r["text"]) if r["dir"] == "down" else None
        if mm:
            mk = int(mm.group(3), 16)
            later.append((r["seq"], int(mm.group(1)), int(mm.group(2), 16), {i + 1 for i in range(16) if mk & (0x8000 >> i)}))
    out = []
    for f in frames:
        if f.get("act") != 4 or not f.get("frame") or not f.get("parts"):
            continue
        fr = bytearray(f["frame"])
        hit = []
        for pt in f["parts"]:
            mm = re.match(r"^attr (\d+) ", pt["what"])
            if pt["src"] != "ZERO" or not mm:
                continue
            n = int(mm.group(1))
            v = vals.get((f["cls"], f["inst"], n))
            if v is None or len(v) != pt["len"]:
                continue
            if re.search(r"pointer|ptr", pt["what"].split(":")[0], re.I) and any(
                    s > (f.get("rec_seq") or 0) and c == f["cls"] and i == f["inst"] and n in at for s, c, i, at in later):
                v = b"\xff" * pt["len"]
            fr[pt["off"]:pt["off"] + pt["len"]] = v
            hit.append(n)
        if not hit:
            continue
        if m.baseline(f["tci"], 4, f["cls"], f["inst"], bytes(f["frame"][8:40])) != bytes(f["frame"]):
            out.append({"seq": f.get("rec_seq"), "skipped": "baseline() does not rebuild it"})
            continue
        f["frame"] = m.baseline(f["tci"], 4, f["cls"], f["inst"], bytes(fr[8:40]))
        out.append({"seq": f.get("rec_seq"), "cls": f["cls"], "inst": f["inst"], "attrs": hit})
    return out


def create_bodies(frames, work):
    """W996 (W991 G13): where each fed Create's set-by-create body came from — `recorded` (the recording printed it: a decoder
    since W996 does; the encoder feeds those values as TEXT), `snapshot` (a recording made before W996: the report's MIB
    document, i.e. the END state, W961 limit 3 — which carries any write a recipe made later), `recorded+snapshot` (both:
    e.g. a scrubbed value, or ME 84's CFI bits), `none` (a class without a set-by-create attribute). One line per ME in
    <work>/create_bodies.txt and the list in the session's JSON (run.create_bodies). Read from the encoder's own parts, so
    an older image's harness (no TEXT Create values) reads `snapshot` everywhere."""
    out = []
    for f in frames:
        if f.get("act") != 4 or not f.get("frame"):
            continue
        rec = [pt["src"] == "TEXT" or "the recorded Create body" in pt["what"]
               for pt in f.get("parts") or [] if pt["what"].startswith("attr ")]
        body = "none" if not rec else "recorded" if all(rec) else "snapshot" if not any(rec) else "recorded+snapshot"
        out.append({"seq": f.get("rec_seq"), "cls": f["cls"], "inst": f["inst"], "body": body})
    with open(os.path.join(work, "create_bodies.txt"), "w") as fh:
        fh.write("# W996: each Create's set-by-create body: recorded (the recording's own values) / snapshot (the report's "
                 "MIB document, the END state) / recorded+snapshot / none\n")
        for x in out:
            fh.write("#%s class %d inst 0x%04x: %s\n" % (x["seq"], x["cls"], x["inst"], x["body"]))
    return out


# W1000 (W991 G14): a recorded recipe write, as the unit's recipe.json prints it: `meads <class> <inst> <attr> <hex bytes>`
MEADS = re.compile(r"^meads (\d+) (\d+) (\d+)((?: [0-9a-f]{2})+)\s*$")
UNCAL_WHY = ("UNCALIBRATED: the value was fed from the report's MIB snapshot (the END state) and equals what a recorded recipe "
             "write stored in that attribute before the snapshot was taken; the OLT's own value is not recoverable from the "
             "report (a recording made since W996 prints the Create body and needs no snapshot value)")


def recipe_writes(runs, t_from=None, t_until=None):
    """the recorded recipe writes that can be in this session's MIB snapshot: every run starting at or after t_from (the
    session's MIB reset; None = no bound) and before t_until (the next MIB reset; None = no bound) -> ({(class, inst, attr):
    (value bytes, the run's start_s)} of the LAST write to each, the number of writes that name no attribute: `rmr` (an
    injected OMCI message, printed as its byte count only) and `mec` (a Create of the recipe's own instance))"""
    last, other = {}, {"rmr": 0, "mec": 0}
    for r in sorted(runs or [], key=lambda r: (r.get("start_s") is None, r.get("start_s") or 0)):
        st = r.get("start_s")
        if st is not None and ((t_from is not None and st < t_from) or (t_until is not None and st >= t_until)):
            continue
        for w in r.get("writes") or []:
            q = (w.get("request") or "").strip()
            mm = MEADS.match(q)
            if mm:
                last[(int(mm.group(1)), int(mm.group(2)), int(mm.group(3)))] = (bytes.fromhex(mm.group(4).replace(" ", "")), st)
            elif q.split()[:1] and q.split()[0] in other:
                other[q.split()[0]] += 1
    return last, other


def snapshot_sourced(frames, unset, prior):
    """{(class, inst, attr): [(rec_seq, value bytes as fed)]} of every attribute value the feed took from the MIB snapshot: the
    encoder's SNAP / STALE parts (a Create body a recording made before W996 does not print, or a Set value the text omits),
    less the pointers unset_stale_creates fed null, plus the values prior_fill_creates took from an earlier document. A value
    the recording printed (TEXT: every Create body of a W996 recording) is never in it."""
    gone = {(u.get("seq"), int(mm.group(1))) for u in unset or [] if "unset" in u
            for h in u["unset"] for mm in [re.match(r"^attr (\d+) ", h)] if mm}
    filled = {(x.get("seq"), n) for x in prior or [] if "attrs" in x for n in x["attrs"]}
    out = {}
    for f in frames:
        if f.get("act") not in (4, 8) or not f.get("frame") or not f.get("parts"):
            continue
        for pt in f["parts"]:
            mm = re.match(r"^attr (\d+) ", pt["what"])
            if not mm:
                continue
            n, seq = int(mm.group(1)), f.get("rec_seq")
            if (pt["src"] in ("SNAP", "STALE") and (seq, n) not in gone) or (pt["src"] == "ZERO" and (seq, n) in filled):
                out.setdefault((f["cls"], f["inst"], n), []).append(
                    (seq, bytes(f["frame"][pt["off"]:pt["off"] + pt["len"]])))
    return out


def uncalibrated(frames, unset, prior, runs, t_from=None, t_until=None):
    """W1000 (W991 G14, §2): the (class, inst, attr) values a replay rests on that may be a RECIPE's, not the OLT's - fed from
    the snapshot AND equal to the last recorded recipe write to that attribute in the session's window. A snapshot value that
    differs from the recipe's write is not marked (something wrote after the recipe), and neither is a value the recording
    printed. -> {"marks": [{class, inst, attr, seq, fed, recipe_wrote, run_start}], "unattributed": {rmr, mec}, "why"}"""
    writes, other = recipe_writes(runs, t_from, t_until)
    marks = []
    for key, fed in sorted(snapshot_sourced(frames, unset, prior).items()):
        w = writes.get(key)
        if not w:
            continue
        for seq, v in fed:
            if v == w[0]:
                marks.append({"class": key[0], "inst": key[1], "attr": key[2], "seq": seq, "fed": v.hex(),
                              "recipe_wrote": w[0].hex(), "run_start": w[1]})
    return {"marks": marks, "unattributed": other, "why": UNCAL_WHY}


# the Service Map members that name a managed entity: (path in corpus_gate's `map` syntax, ME class or None = the member's own
# `class`, the member holding the instance). ME 47 attributes 3 / 4 (TP type / TP pointer, G.988 9.3.4) choose the TP a bridge port
# serves, so the TP they point at (the router point, a service's ANI) is marked with them.
def uncalibrated_in_map(doc, marks):
    """-> sorted paths (corpus_gate's `map` path syntax) of the Service Map members that name an UNCALIBRATED managed entity, or
    the TP an uncalibrated ME 47 TP type / pointer selects, or a conflict whose text names one of them"""
    if not isinstance(doc, dict) or not marks:
        return []
    mes = {(x["class"], x["inst"]) for x in marks}
    by47 = {}                                              # ME 47 inst -> (TP type, TP pointer) as fed, when both marked
    for x in marks:
        if x["class"] == 47 and x["attr"] in (3, 4):
            by47.setdefault(x["inst"], {})[x["attr"]] = int(x["fed"], 16)
    tp_inst = {v[4] for v in by47.values() if 4 in v}
    out = set()

    def hit(cls, inst):
        return (cls, inst) in mes or (cls != 47 and inst in tp_inst)
    rp = doc.get("router_point")
    if isinstance(rp, dict) and hit(rp.get("class"), rp.get("inst")):
        out.add("router_point")
    lan = doc.get("lan")
    if isinstance(lan, dict):
        if hit(45, lan.get("bridge")):
            out.add("lan.bridge")
        if hit(47, lan.get("port")):
            out.add("lan.port")
    for s in doc.get("services") or []:
        if not isinstance(s, dict) or "id" not in s:
            continue
        sel = "services[id=%s]" % s["id"]
        if hit(45, s.get("bridge")):
            out.add(sel + ".bridge")
        ani = s.get("ani") if isinstance(s.get("ani"), dict) else {}
        if hit(47, ani.get("me47")) or hit(ani.get("class"), ani.get("inst")):
            out.add(sel + ".ani")
    names = {"0x%04x" % i for _c, i in mes} | {"0x%04x" % i for i in tp_inst}
    for k, c in enumerate(doc.get("conflicts") or []):
        t = c.get("text", "") if isinstance(c, dict) else str(c)
        if any(n in t for n in names) or ("router_point" in out and "router point" in t):
            out.add("conflicts[%d]" % k)
    return sorted(out)


def map_path_prefix(path):
    """a `map` path -> the prefix corpus_run.field_diff prints for it over corpus_gate's map_view (services keyed by id)"""
    return "." + re.sub(r"\[id=([^\]]+)\]", r".\1", path)


def patch_olt_vendor(m, frames, vendor):
    """the OLT-G Set's vendor id (ME 131 attr 1), masked by the scrub ("XXXX" fed), replaced by the OLT maker the labels give
    (corpus_labels.json, each with its source): omcid's ALCL arms (ME 84's TCI-0 append, the ALCL recipe) key on it"""
    out = []
    if not vendor:
        return out
    vb = vendor.encode()[:4].ljust(4, b"\0")
    for f in frames:
        if f.get("cls") != 131 or f.get("act") != 8 or not f.get("frame"):
            continue
        fr = bytearray(f["frame"])
        hit = False
        for pt in f.get("parts") or []:
            if pt["what"].startswith("attr 1 ") and pt["len"] == 4:
                fr[pt["off"]:pt["off"] + 4] = vb
                hit = True
        if hit:
            if m.baseline(f["tci"], 8, 131, f["inst"], bytes(f["frame"][8:40])) != bytes(f["frame"]):
                out.append({"seq": f.get("rec_seq"), "skipped": "baseline() does not rebuild it"})
                continue
            f["frame"] = m.baseline(f["tci"], 8, 131, f["inst"], bytes(fr[8:40]))
            out.append({"seq": f.get("rec_seq"), "vendor": vendor})
    return out


def worker(a):
    spec = json.load(open(a.spec))
    info, p, tree, work = spec["info"], spec["plan"], spec["tree"], spec["work"]
    os.makedirs(work, exist_ok=True)
    m = load_harness(spec.get("harness_tree") or tree)
    stock2 = os.path.join(a.repo, "unpacked", "stock2", "rootfs")
    cc = os.path.join(a.repo, "openwrt-build/openwrt/staging_dir/toolchain-mips_24kc_gcc-15.3.0_musl/bin/mips-openwrt-linux-gcc")
    start = spec.get("start") or {}
    argv_mode = start.get("argv", "none")
    av = ["--stock2", stock2, "--cc", cc, "--ours", os.path.join(tree, "omci-utils-ng/build/mips/omcid_xdiff"),
          "--ours-argv", argv_mode, "--ext-vlan-state", "--in-cap", "1100", "--work", work, "--keep", "--max-silent", "0"]
    if argv_mode == "stock2":           # omcid.sh's argv (r653's pinned copy, omcid_config.c's header): -o = uci omcc_version
        av += ["--lct", "--omcc", str(info["uci"].get("omcc_version") or 160)]   # else 160; -g1 for network.lct lct0
    if spec.get("frame_quiet") is not None:
        av += ["--frame-quiet", str(spec["frame_quiet"])]
    xa = harness_args(m, av)
    xa.mib = info.get("template") or "data_1g_8q_us1280_ds512.ini"
    m.TT = m.TraceTable(xa.trace_dec)
    if hasattr(m, "ME_MODEL"):
        m.ME_MODEL = xa.model
    upto = (p.get("readback") or {}).get("uptime")
    # a MIB document is a valid source up to the NEXT MIB reset after the read-back (the encoder positions each document on the
    # recording's clock; a document of a later session would be read as this one's) — sudo_cig: its only documents of the
    # read-back's session were built AFTER the read-back (W961 §3)
    nxt = [t for _s, t in (recording_resets(info["recording"]) if info.get("recording") else []) if upto is not None and t > upto]
    snap = os.path.join(work, "feed.snapshots.txt")
    nsnap = snapshot_file(info, snap, (min(nxt) - 1) if nxt else (None if p["feed"] == "recording" else upto))
    snap_late = False
    if nsnap == 0 and upto is not None:          # every MIB document postdates the read-back: take them, and say so
        nsnap, snap_late = snapshot_file(info, snap, None), True
    if not nsnap and info.get("mib") and re.search(r"^===== omci-mib: dump", read(info["mib"]), re.M) and p["feed"] == "recording":
        # an older pon_watch (r604-r621 reports): `meg` dumps, not mib.json — the encoder reads those itself (load_snapshots)
        shutil.copyfile(info["mib"], snap)
        nsnap = len(re.findall(r"^===== omci-mib: dump", read(snap), re.M))
    # a feed without a Create needs no MIB document: a Get carries no value and a Set its values in the text (a scrubbed one
    # is substituted either way) — W992: the CTC session 2026-10-24_daniil_friend_cn, Gets and a Set of ME 65530 only
    creates = p["feed"] != "recording" or any(
        int(m.group(1)) >= p["cut"]["from_seq"] and (p["cut"]["t_to"] is None or int(m.group(2)) <= p["cut"]["t_to"])
        for m in re.finditer(r"^#(\d+) t=(\d+)s down OLT>ONU \S+ Create request", read(info["recording"]), re.M))
    if not nsnap and creates:
        raise NotRun("the report holds no complete MIB document: every Create body would be fed zero (Micallan 10-26)")
    if p["feed"] == "recording":
        rec = os.path.join(work, "feed.recording.txt")
        n = cut_recording(info["recording"], rec, p["cut"]["from_seq"], p["cut"]["t_to"])
        xa.recording, xa.snapshot, xa.start = rec, snap if nsnap else "", "first"
        if not nsnap:
            xa.no_snapshot = True
    elif p["feed"] == "mib":
        sys.path.insert(0, os.path.dirname(m.__file__))
        import mib2rec
        rec = os.path.join(work, "feed.from_mib.txt")
        if not nsnap or mib2rec.main([snap, rec, "--trace-dec", xa.trace_dec]) != 0:
            raise NotRun("mib2rec rebuilt no session from the report's MIB documents (%d): the ring had lost the provisioning"
                         % nsnap)
        xa.recording, xa.snapshot, xa.start = rec, snap, "first"
    else:
        raise Broken("no feed: %s" % p["why"])
    recs = m.parse_recording(xa.recording)
    frames, skipped, encmeta = m.frames_from_encoder(xa, recs, work)
    if not frames:
        raise Broken("no feedable request (%s)" % skipped)
    m.CTX["patches"] = []
    bodies = create_bodies(frames, work)          # (before the fixes below: they rewrite snapshot values only)
    unset = unset_stale_creates(m, frames) if spec.get("mutant") != "no-unset" else []
    oltv = patch_olt_vendor(m, frames, spec.get("olt_vendor")) if spec.get("mutant") != "no-olt-vendor" else []
    prior = prior_fill_creates(m, frames, recs, info) if spec.get("mutant") != "no-unset" else []
    # W1000 (W991 G14): the values the feed took from the snapshot that a recorded recipe write may have put there
    uncal = uncalibrated(frames, unset, prior, info.get("recipe_runs"), (p.get("cut") or {}).get("t_from"),
                         min(nxt) if nxt else None)
    # the recipe: recorded writes through the command line, or omcid's own
    t_of = {r["seq"]: r["t"] for r in recs}
    xa.cli = []
    uci = dict(info["uci"])
    if p["recipe"] == "recorded":
        uci["iopmask"] = "0"
        seqs = sorted((f.get("rec_seq"), t_of.get(f.get("rec_seq"))) for f in frames if f.get("rec_seq") is not None)
        for r in p.get("recipe_runs") or []:
            due = [s for s, t in seqs if t is not None and t <= r["end_s"]]
            at = due[-1] if due else (seqs[0][0] if seqs else 0)
            for w in r.get("writes") or []:
                xa.cli.append("%d:%s" % (at, w["request"]))
    elif p["recipe"] == "off":
        uci["iopmask"] = "0"
    if spec.get("mutant") == "no-recipe":       # neither the recorded writes nor omcid's own recipe
        xa.cli = []
        uci["iopmask"] = "0"
    # the read-only tail (W961 §4): the frames after the last request that WRITES (Create, Delete, Set, Set table, MIB reset, Test,
    # Synchronize time, Reboot, the software-download family) are Gets / uploads / alarm reads; with --trim-tail they are not fed
    trimmed = 0
    if spec.get("trim_tail"):
        writes = [k for k, f in enumerate(frames) if f.get("act") in WRITE_ACTS]
        if writes and writes[-1] + 1 < len(frames):
            trimmed = len(frames) - writes[-1] - 1
            frames = frames[:writes[-1] + 1]
    # the sentinel: a Get of ONU-G attribute 1 (no state change) whose pop dumps the state the feed + recipe left
    used = {f["tci"] for f in frames}
    tci = next(t for t in range(0x7e00, 0x8000) if t not in used)
    import struct
    sentinel = {"tci": tci, "label": "corpus sentinel", "act": 9, "cls": 256, "inst": 0,
                "frame": m.baseline(tci, 9, 256, 0, struct.pack(">H", 0x8000))}
    last_k = len(frames) - 1
    frames = frames + [sentinel]
    rules_dir = os.path.join(tree, "omci-utils-ng", "src", "rules", "files")

    def prep(root):
        os.makedirs(root.p("fix/state"), exist_ok=True)
        open(root.p("fix/state/chip"), "w").write("1\n")
        if spec.get("mutant") == "no-chip":
            os.unlink(root.p("fix/state/chip"))
        if info.get("omcc_gem") is not None:
            open(root.p("fix/state/omcc_gem"), "w").write("%d\n" % info["omcc_gem"])
        for t in glob.glob(os.path.join(stock2, "etc", "mibs", "*.ini")):     # every template: OUR omcid picks its own
            dst = root.p("etc/mibs/" + os.path.basename(t))
            if not os.path.exists(dst):
                shutil.copyfile(t, dst)
        for k, v in sorted(uci.items()):
            m.uci_set(root.p("etc/config/gpon"), "onu", k, v)
        # the chroot's /etc/config/network is stock2's (`option ifname 'lct0'`); our images say `device` — and omcid reads only
        # `device` since d75ab74f (W906): without this a HEAD run has no LCT (W961 §4: every r660 session's
        # GPE_LAN_EXCEPTION_CFG_SET missing from HEAD's api until then)
        m.uci_set(root.p("etc/config/network"), "lct", "device", info.get("lct_device") or "lct0")
        rdir = os.path.join(root.R, "usr/share/omci-ng/rules.d")
        os.makedirs(rdir, exist_ok=True)
        # (TASKS #672, W975: a tree without the rules engine has no src/rules/files — nothing to install)
        for n in sorted(os.listdir(rules_dir)) if os.path.isdir(rules_dir) else []:
            if n.endswith(".rules"):
                shutil.copyfile(os.path.join(rules_dir, n), os.path.join(rdir, n))
        cfg = os.path.join(rules_dir, "omci_rules.config")
        if os.path.isfile(cfg):
            shutil.copyfile(cfg, root.p("etc/config/omci_rules"))
            for sec, opts in (info.get("rules_uci") or {}).items():
                for k, v in opts.items():
                    m.uci_set(root.p("etc/config/omci_rules"), sec, k, v)
        os.makedirs(root.p("etc/omci-ng/rules.d"), exist_ok=True)
        os.makedirs(root.p("var/run/omci-ng"), exist_ok=True)

    # (TASKS #672, W975: a tree without the recipe executor — no src/vlan_me — has no in-process recipe to wait for)
    has_recipe = os.path.isdir(os.path.join(tree, "omci-utils-ng", "src", "vlan_me"))

    def wait_recipe(root, pr, res):
        if p["recipe"] != "live" or not has_recipe:
            # TASKS #672 (W973): omcid's placement compile runs once 1 s passes with no OMCI frame (omcid_svc.c tick): the
            # sentinel waits for the Service Map document to be rewritten (at most 4 s: a feed whose tail wrote nothing the
            # placement reads compiles nothing), then for the driver to go quiet
            sm = root.p("var/run/omci-ng/service_map.json")
            m0 = os.path.getmtime(sm) if os.path.exists(sm) else None
            t0 = time.time()
            while time.time() - t0 < 4.0:
                if os.path.exists(sm) and os.path.getmtime(sm) != m0:
                    break
                time.sleep(0.1)
            lp, last, t_last, t1 = root.p("out/ioctl.log"), -1, time.time(), time.time()
            while time.time() - t_last < 0.5 and time.time() - t1 < 10.0:
                n = os.path.getsize(lp) if os.path.exists(lp) else 0
                if n != last:
                    last, t_last = n, time.time()
                time.sleep(0.05)
            return
        rj, t0 = root.p("var/run/omci-ng/recipe.json"), time.time()
        while time.time() - t0 < spec.get("recipe_wait", 75):
            try:
                runs = (json.load(open(rj)).get("recipe") or {}).get("runs") or []
                if runs and all(r.get("outcome") for r in runs) and time.time() - t0 > 20:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(1)
        time.sleep(2)

    root, res = m.session(xa, m.Build(xa.cc, os.path.join(work, "build")), work, frames, "ours",
                          ours=xa.ours, prep=prep, steps=[(last_k, wait_recipe)], argv_mode=argv_mode)
    result = {"loop": res.get("loop"), "frames": len(frames) - 1, "popped": sum(1 for f in res["frames"] if f["popped"]),
              "answered": sum(1 for f in res["frames"] if f["reply"]), "stopped": res.get("stopped"),
              "skipped": skipped, "encoder": {k: encmeta.get(k) for k in ("verdicts",)} if isinstance(encmeta, dict) else None,
              "cli": [{"cmd": c["cmd"], "reply": (c.get("reply") or "")[:200]} for c in res.get("cli") or []],
              "recipe": m.recipe_activity(root, os.path.join(work, "ours.syslog")) if hasattr(m, "recipe_activity") else None,
              "sentinel_popped": bool(res["frames"] and res["frames"][-1]["popped"] and res["frames"][-1]["label"] ==
                                      "corpus sentinel")}
    # per frame: the request header and the answer's result byte (OMCI baseline: content[0] of a Create/Set/Delete/Get answer)
    rec_w = [w["request"] for r in p.get("recipe_runs") or [] for w in r.get("writes") or []]
    live_w = [re.sub(r"^rmr\b.*$", lambda mm: "rmr (%d bytes)" % rmr_len(mm.group(0)), x) for x in pol_writes(root)]
    result["recipe_check"] = {"mode": p["recipe"], "recorded_runs": len(p.get("recipe_runs") or []),
                              "recorded_writes": rec_w, "live_writes": live_w,
                              "equal": (rec_w == live_w) if p["recipe"] == "live" and p.get("recipe_runs") else None}
    result["unset_creates"] = unset
    result["create_bodies"] = bodies
    result["olt_vendor_patched"] = oltv
    result["prior_filled_creates"] = prior
    result["uncalibrated"] = uncal
    result["trimmed_tail"] = trimmed
    result["snapshots"] = {"documents": nsnap, "all_after_the_readback": snap_late}
    want = {}
    for r in recs:
        mm = re.search(r"response .* result (\d+)", r["text"]) if r["dir"] == "up" else None
        if mm:
            want.setdefault(r["tci"], int(mm.group(1)))
    result["result_mismatch"] = [{"k": f["k"], "seq": f.get("rec_seq"), "label": f.get("label"), "ours": int(f["reply"][16:18], 16),
                                  "unit": want.get(f["tci"])} for f in res["frames"]
                                 if f.get("reply") and f["tci"] in want and f["frame"][4:6] in ("44", "48", "46") and
                                 int(f["reply"][16:18], 16) != want.get(f["tci"])]
    # `reply` = the whole answer without its TCI (hex from byte 2): corpus_gate.py compares answers and reads the MIB upload's
    # (class, instance) pairs from it (W974); `result` stays the first content byte
    result["replies"] = [{"k": f["k"], "seq": f.get("rec_seq"), "req": f["frame"][4:16], "result": (f["reply"] or "")[16:18],
                          "reply": (f["reply"] or "")[4:]} for f in res["frames"]]
    # omcid's Service Map as the session's end left it (W995: the corpus gate's service_map axis); read after the session, so
    # no compile is still rewriting it
    smt = root.read("var/run/omci-ng/service_map.json")
    try:
        result["service_map"] = json.loads(smt.decode("utf-8")) if smt else None
    except ValueError as e:
        result["service_map"] = {"unparseable": str(e)}
    st = root.read("out/state_pop.txt").decode("latin-1")
    result["state"] = st
    result["state_k"] = (re.match(r"# pop (\d+)", st) or [None, None])[1]
    result["ioctl_log"] = os.path.join(root.R, "out", "ioctl.log")
    result["ioctl_lines_at_term"] = res.get("ioctl_lines_at_term")
    json.dump(result, open(os.path.join(work, "worker.json"), "w"), indent=1, default=str)
    return 0


# ---------------------------------------------------------------------------------------------------------------- end state
def parse_state(text):
    st = {"tconts": {}, "gems": {}, "tbl": {}}
    for l in text.splitlines():
        f = l.split()
        if not f or l.startswith("#"):
            continue
        if f[0] == "tcont":
            st["tconts"][int(f[1])] = dict(x.split("=") for x in f[2:])
        elif f[0] == "gem":
            st["gems"][int(f[1])] = {k: int(v) for k, v in (x.split("=") for x in f[2:])}
        elif f[0] == "tbl":
            st["tbl"][(int(f[1], 16), int(f[2]))] = [int(x, 16) for x in f[3:]]
    return st


def trim_words(v):
    """a table entry's words without its trailing zero words (the store keeps 8; a row is 1-8 wide)"""
    v = list(v)
    while len(v) > 1 and v[-1] == 0:
        v.pop()
    return v


def reply_map(st):
    """the driver's reply text for every command vlan_hw's walk can send (OUR drv_onu_cli*.c formats, W961 §1.6)"""
    out = []
    for gid in range(4096):
        g = st["gems"].get(gid)
        if g:
            d = g["dir"] & 3
            om = g["omci"] if d & 2 else 0
            mc = 1 if (d & 2 and not g["omci"] and g["mc"]) else 0
            out.append("gpegpg %d\terrorcode=0 gem_port_id=%d gem_port_index=%d gem_port_is_omci=%d gem_port_is_mc=%d "
                       "data_direction=%d gem_port_enable=1 encryption_enable=%d " % (gid, gid, g["gpix"], om, mc, d, g["enc"]))
        else:
            out.append("gpegpg %d\terrorcode=-3011 gem_port_id=%d gem_port_index=0 gem_port_is_omci=0 gem_port_is_mc=0 "
                       "data_direction=0 gem_port_enable=0 encryption_enable=0 " % (gid, gid))
    for t, n in ROWS.items():
        w = COP_WORDS.get(t) or PE_WORDS[t]
        for r in range(n):
            d = (st["tbl"].get((t, r)) or [0] * 8)[:w]
            words = list(reversed(d)) if t in COP_WORDS else d
            out.append("gpetr %d %d\terrorcode=0 data=%s " % (t, r, " ".join("%08x" % x for x in words)))
    for k in range(128):
        h = st["tbl"].get((0x11, k)) or [0] * 8
        if not h[1] & 0x80000000:
            out.append('gpevtfg %d\terrorcode=-3011 index=0 vlan_count=0 vlan="" vlan_mask=0 pass_on_match_enable=0 '
                       'tagged_drop_enable=0 tagged_pass_enable=0 ' % k)
            continue
        seg, keys = (h[1] >> 16) & 0x3fff, []
        for i in range(seg, min(seg + 64, 0x400)):
            d0 = (st["tbl"].get((0x12, i)) or [0])[0]
            if not d0 & 0x80000000:
                break
            keys.append(d0 & 0xffff)
            if d0 & 0x40000000:
                break
        out.append('gpevtfg %d\terrorcode=0 index=%d vlan_count=%d vlan="%s" vlan_mask=%d pass_on_match_enable=%d '
                   'tagged_drop_enable=%d tagged_pass_enable=%d ' % (k, k, len(keys), "".join("%d " % x for x in keys),
                                                                    h[0] & 0xffff, (h[0] >> 19) & 1, (h[0] >> 18) & 1,
                                                                    (h[0] >> 17) & 1))
    return "\n".join(out) + "\n"


def run_vh(tree, st, work):
    mp = os.path.join(work, "vh_map.tsv")
    open(mp, "w").write(reply_map(st))
    r = subprocess.run([os.path.join(tree, "vh_host"), mp], capture_output=True, text=True)
    if r.returncode != 0:
        raise Broken("vh_host failed: %s" % r.stderr[-300:])
    return json.loads(r.stdout)


def api_state(ioctl_log, abi, n_term=None):
    """the last in-bytes of every WRITE-direction typed request (cut to the 7.5.1 size_in: bytes beyond never reach the
    driver), keyed (request name, its first in-word), up to the SIGTERM teardown (the ioctl.log line ioctl_lines_at_term)"""
    out = {}
    lines = read(ioctl_log).splitlines()
    for l in lines[:n_term] if n_term else lines:
        m = re.match(r"^\d+ (onu|optic|sfp) req=0x([0-9a-f]+) size=(\d+) len=(\d+)(?: in=([0-9a-f]*))?", l)
        if not m or not m.group(5):
            continue
        req = int(m.group(2), 16)
        if (req >> 29) & 4 == 0 or req in API_IN_TABLES:
            continue
        name, size_in = abi.get(req, ("0x%08x" % req, 0))
        if re.search(r"_(GET|READ)$", name):     # an _IOWR getter: its in-bytes are the key it reads, not a configuration
            continue
        inb = m.group(5)[:2 * size_in] if size_in else m.group(5)
        key = "%s[%s]" % (name, inb[:8] or "-")
        out[key] = inb
    return dict(sorted(out.items()))


# requests whose effect is already in `tables` / `vlan_hw` (the chip state): TABLE_ENTRY_SET / WRITE, EXT_VLAN_SET, the tagging
# filter pair, and the OMCI send (not a configuration)
WRITE_ACTS = {4, 6, 8, 15, 18, 19, 20, 21, 22, 23, 24, 25, 29}   # G.988 message types that change the MIB or the ONU
API_IN_TABLES = {0x80540500, 0x80540505, 0x84120509, 0xc118055b, 0x8004055c, 0x87c00424}


def load_abi(repo):
    """{request id: (name, size_in)} from the ORACLE-derived ABI tables (port_scoping/oracle_751/abi_{onu,optic}_751.json)"""
    abi = {}
    for n in ("abi_onu_751.json", "abi_optic_751.json"):
        try:
            d = json.load(open(os.path.join(repo, "port_scoping", "oracle_751", n)))
        except (OSError, ValueError):
            continue
        for tbl in d.values():
            for e in (tbl or {}).get("entries") or []:
                try:
                    abi[int(e["idHex"], 16)] = (e["name"], e.get("size_in") or 0)
                except (KeyError, ValueError, TypeError):
                    pass
    return abi


def canon(vh):
    """the vlan_hw section without the indexes the driver / omcid allocate: tagging filters and ext-VLAN sets named by their
    CONTENT, GEM ports by their GEM port ID (VOLATILE)"""
    def h(x):
        return hashlib.sha1(json.dumps(x, sort_keys=True).encode()).hexdigest()[:10]
    tf = {f["idx"]: "tf:" + h({k: v for k, v in f.items() if k != "idx"}) for f in vh.get("tagging_filters") or []}
    ev = {}
    for e in vh.get("ext_vlans") or []:
        body = {"valid": e["valid"], "input_tpid": e["input_tpid"], "output_tpid": e["output_tpid"],
                "rules": [{k: v for k, v in r.items() if k != "row"} for r in e.get("rules") or []]}
        ev[e["idx"]] = "ev:" + h(body)
    gpix = {g["idx"]: g["id"] for g in vh.get("gem_ports") or []}

    def evr(x):
        return None if x is None else dict(x, index=ev.get(x["index"], "ev:?%d" % x["index"]))
    out = {"gem_ports": [], "lan_ports": [], "bridge_ports": [], "tagging_filters": {}, "ext_vlans": {}}
    for g in vh.get("gem_ports") or []:
        c = {k: v for k, v in g.items() if k != "idx"}
        if c.get("us"):
            c["us"] = dict(c["us"], ext_vlan=evr(c["us"].get("ext_vlan")))
        if c.get("ds"):
            c["ds"] = dict(c["ds"], ext_vlan=evr(c["ds"].get("ext_vlan")))
        out["gem_ports"].append(c)
    for lp in vh.get("lan_ports") or []:
        c = dict(lp)
        for k in ("ingress", "egress", "egress2", "mc_ingress", "mc_egress"):
            c[k] = evr(c.get(k))
        out["lan_ports"].append(c)
    for bp in vh.get("bridge_ports") or []:
        c = dict(bp)
        for k in ("ingress_filter", "egress_filter"):
            if c.get(k) is not None:
                c[k] = tf.get(c[k], "tf:?%d" % c[k])
        if c.get("tp_type") == 3 and c.get("tp") in gpix:   # a GEM IWTP port: tp = the gpix (omcid bp_tp_modify(bp, 3, gpix),
            c["tp"] = "gem:%d" % gpix[c["tp"]]              # omcid_api_bridge.c) — named by its GEM port ID
        out["bridge_ports"].append(c)
    for f in vh.get("tagging_filters") or []:
        out["tagging_filters"][tf[f["idx"]]] = {k: v for k, v in f.items() if k != "idx"}
    for e in vh.get("ext_vlans") or []:
        out["ext_vlans"][ev[e["idx"]]] = {"valid": e["valid"], "input_tpid": e["input_tpid"], "output_tpid": e["output_tpid"],
                                         "used_by": sorted(json.dumps(u, sort_keys=True) for u in e.get("used_by") or []),
                                         "rules": [{k: v for k, v in r.items() if k not in ("row",)} for r in e["rules"]]}
    return out


def strip_volatile(vh):
    v = dict(vh)
    v.pop("cost_ms", None)
    return v


# ---------------------------------------------------------------------------------------------------------------- compare
def diff_sections(ours, unit):
    """row-level differences of two vlan_hw sections: [(section, key, ours, unit)]"""
    out = []
    keys = {"gem_ports": "id", "lan_ports": "idx", "bridge_ports": "idx", "tagging_filters": "idx", "ext_vlans": "idx"}
    for sec, k in keys.items():
        a = {x[k]: x for x in ours.get(sec) or []}
        b = {x[k]: x for x in unit.get(sec) or []}
        for key in sorted(set(a) | set(b)):
            if a.get(key) != b.get(key):
                out.append((sec, key, a.get(key), b.get(key)))
    for sec in ("errors",):
        if ours.get(sec) != unit.get(sec):
            out.append((sec, None, ours.get(sec), unit.get(sec)))
    return out


def field_diff(x, y, path=""):
    if isinstance(x, dict) and isinstance(y, dict):
        out = []
        for k in sorted(set(x) | set(y)):
            out += field_diff(x.get(k), y.get(k), path + "." + str(k))
        return out
    if isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
        out = []
        for i, (p, q) in enumerate(zip(x, y)):
            out += field_diff(p, q, "%s[%d]" % (path, i))
        return out
    return [] if x == y else ["%s: ours %s unit %s" % (path or ".", json.dumps(x)[:160], json.dumps(y)[:160])]


def unit_readback(rb):
    for ln, doc in docs_in(rb["file"], "vlan_hw"):
        if ln == rb["line"]:
            return doc["vlan_hw"]
    raise Broken("the read-back %s:%d is gone" % (rb["file"], rb["line"]))


# ---------------------------------------------------------------------------------------------------------------- run
def run(a):
    inv = {i["session"]: i for i in inventory(a.corpus, a.household)}
    names = a.sessions or sorted(inv)
    abi = load_abi(a.repo)
    labels = load_labels(a.labels_file)
    os.makedirs(a.out, exist_ok=True)
    todo, rc = [], 0
    for n in names:
        if n not in inv:
            die("no session %s" % n)
        info = inv[n]
        lab = a.image or info["image"]
        p = plan(info, (START_OF.get(lab) or {}).get("recipe", a.recipe) if a.recipe == "auto" else a.recipe)
        res = {"session": n, "image": lab, "image_why": info["image_why"], "plan": p, "volatile": VOLATILE,
               "inputs": {k: info[k] for k in ("recording", "mib", "template", "omcc_gem", "user_rules", "uci", "rules_uci")}}
        if not lab or not p["feed"]:
            res["verdict"] = "NOT RUN: %s" % (info["image_why"] if not lab else p["why"])
            json.dump(res, open(os.path.join(a.out, safe(n) + ".json"), "w"), indent=1, default=str)
            print("%-44s %s" % (n, res["verdict"]))
            continue
        tree = os.path.join(a.trees, lab)
        if not os.path.isfile(os.path.join(tree, "vh_host")):
            die("image tree %s not prepared (corpus_run.py prepare --labels %s)" % (tree, lab))
        work = os.path.join(a.out, "work", safe(n))
        lab_row = label_for(n, labels)
        res["label"] = lab_row
        spec = {"info": info, "plan": p, "tree": tree, "work": work, "trim_tail": not a.no_trim,
                "harness_tree": os.path.join(a.trees, HARNESS_OF[lab]) if lab in HARNESS_OF else None,
                "start": START_OF.get(lab), "mutant": a.mutant, "frame_quiet": a.frame_quiet,
                "olt_vendor": (lab_row or {}).get("olt_vendor")}
        sp = os.path.join(a.out, "work", safe(n) + ".spec.json")
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        json.dump(spec, open(sp, "w"), indent=1, default=str)
        todo.append((n, res, sp, work, tree))
    procs, i = [], 0
    while i < len(todo) or procs:
        while i < len(todo) and len(procs) < a.jobs:
            n, res, sp, work, tree = todo[i]
            lg = open(sp.replace(".spec.json", ".log"), "w")
            t0 = time.time()
            pr = spawn_tied([sys.executable, "-I", os.path.abspath(__file__), "_worker", "--spec", sp, "--repo", a.repo],
                            stdout=lg, stderr=subprocess.STDOUT)
            procs.append((pr, n, res, work, tree, t0))
            i += 1
        time.sleep(1)
        for x in list(procs):
            pr, n, res, work, tree, t0 = x
            if pr.poll() is None:
                continue
            procs.remove(x)
            res["run_s"] = round(time.time() - t0, 1)
            try:
                if pr.returncode == 3:
                    raise NotRun(read(os.path.join(work, "notrun.txt")))
                if pr.returncode != 0:
                    raise Broken("worker rc %d (log %s)" % (pr.returncode, work + ".log"))
                w = json.load(open(os.path.join(work, "worker.json")))
                if not w["loop"]:
                    raise Broken("our omcid never reached its loop")
                if not w["sentinel_popped"] or not w["state"]:
                    raise Broken("the sentinel's state was never dumped (popped %d of %d, stopped %s)"
                                 % (w["popped"], w["frames"], w["stopped"]))
                st = parse_state(w["state"])
                vh = run_vh(tree, st, work)
                res["run"] = {k: w.get(k) for k in ("frames", "popped", "answered", "stopped", "skipped", "cli", "recipe",
                                                    "trimmed_tail", "recipe_check", "prior_filled_creates",
                                                    "unset_creates", "olt_vendor_patched", "result_mismatch",
                                                    "create_bodies")}
                res["vlan_hw"] = strip_volatile(vh)
                res["canon"] = canon(vh)
                res["api"] = api_state(w["ioctl_log"], abi, w.get("ioctl_lines_at_term"))
                res["service_map"] = service_map_view(w.get("service_map"))
                res["uncalibrated"] = dict(w.get("uncalibrated") or {"marks": []},
                                           in_map=uncalibrated_in_map(res["service_map"],
                                                                      (w.get("uncalibrated") or {}).get("marks")))
                res["tconts"] = {str(k): v for k, v in st["tconts"].items()}
                res["gems"] = {str(k): v for k, v in sorted(st["gems"].items())}
                res["tables"] = {"0x%02x:%d" % k: " ".join("%08x" % x for x in trim_words(v))
                                 for k, v in sorted(st["tbl"].items())}
                res["verdict"] = "RUN"
            except NotRun as e:
                res["verdict"] = "NOT RUN: %s" % e
            except (Broken, OSError, ValueError, KeyError) as e:
                res["verdict"] = "BROKEN PROBE: %s" % e
                rc = 2
            json.dump(res, open(os.path.join(a.out, safe(n) + ".json"), "w"), indent=1, default=str, sort_keys=True)
            nu = len((res.get("uncalibrated") or {}).get("marks") or [])
            print("%-44s %-6s %s (%.0f s)%s" % (n, res["image"], res["verdict"][:90], res["run_s"],
                                                " UNCALIBRATED %d value(s)" % nu if nu else ""), flush=True)
    return rc


def load_labels(path):
    try:
        return json.load(open(path))
    except (OSError, ValueError) as e:
        die("labels %s: %s" % (path, e))


def label_for(session, labels):
    """the tester row whose `sessions` pattern matches the session name (first match)"""
    for row in labels.get("testers") or []:
        if re.search(row["sessions"], session):
            return row
    return None


def safe(n):
    return n.replace(":", "_").replace("/", "_")


def calibrate(a):
    outs = sorted(glob.glob(os.path.join(a.out, "*.json")))
    rows, rc, nb = [], 0, 0
    for f in outs:
        r = json.load(open(f))
        if a.sessions and r["session"] not in a.sessions:
            continue
        rb = (r.get("plan") or {}).get("readback")
        if r.get("verdict", "").startswith("BROKEN"):
            rows.append((r["session"], "BROKEN PROBE", r["verdict"], []))
            nb += 1
            continue
        if r.get("verdict") != "RUN":
            rows.append((r["session"], "NOT CALIBRATABLE", r.get("verdict"), []))
            continue
        if not rb:
            rows.append((r["session"], "NOT CALIBRATABLE", (r.get("plan") or {}).get("readback_refused") or
                         "the report carries no vlan_hw read-back", []))
            continue
        unit = strip_volatile(unit_readback(rb))
        d = diff_sections(r["vlan_hw"], unit)
        det = []
        for sec, key, x, y in d:
            det += ["%s[%s]%s" % (sec, key, s) for s in field_diff(x, y)] if (x and y) else \
                ["%s[%s]: %s" % (sec, key, "ours only" if x else "unit only")]
        cd = field_diff(r["canon"], canon(unit)) if d else []
        verdict = "EQUAL" if not d else ("EQUAL-CANON" if not cd else "DIFFERS")
        if cd:
            rc = max(rc, 1)
        mism = ((r.get("run") or {}).get("result_mismatch")) or []
        recw = [w["request"] for x in (r.get("plan") or {}).get("recipe_runs") or [] for w in x.get("writes") or []]
        if (r.get("plan") or {}).get("recipe") == "recorded" and any(w.startswith("rmr") for w in recw):
            det = ["NOTE the recorded recipe is incomplete: recipe.json names %d injected OMCI message(s) only by size (rmr)"
                   % sum(1 for w in recw if w.startswith("rmr"))] + det
        rows.append((r["session"], verdict, "%s tick %s (%d raw rows differ, %d canonical; %d answers differ from the "
                     "recording's)" % (r["image"], rb["tick"], len(d), len(cd), len(mism)), det + ["canon " + x for x in cd]))
    res = [{"session": s, "verdict": v, "what": w, "rows": det} for s, v, w, det in rows]
    if a.json:
        json.dump(res, open(a.json, "w"), indent=1)
    for s, v, w, det in rows:
        print("%-44s %-16s %s" % (s, v, w))
        for x in det[:a.show]:
            print("      %s" % x)
        if len(det) > a.show:
            print("      … %d more" % (len(det) - a.show))
    cnt = {}
    for _s, v, _w, _d in rows:
        cnt[v] = cnt.get(v, 0) + 1
    print("corpus_run calibrate: %s" % ", ".join("%s %d" % kv for kv in sorted(cnt.items())))
    if nb:
        return 2
    return rc


def check(a):
    rc, n = 0, 0
    for g in sorted(glob.glob(os.path.join(a.goldens, "*.json"))):
        gold = json.load(open(g))
        if a.sessions and gold["session"] not in a.sessions:
            continue
        p = os.path.join(a.out, os.path.basename(g))
        if not os.path.isfile(p):
            print("%-44s MISSING (no end state in %s)" % (gold["session"], a.out))
            rc = 2
            continue
        cur = json.load(open(p))
        n += 1
        if cur.get("verdict") != "RUN":
            print("%-44s %s" % (gold["session"], cur.get("verdict")))
            rc = 2 if "BROKEN" in str(cur.get("verdict")) else max(rc, 1)
            continue
        keys = ("canon",) if a.canon_only else ("canon", "api", "tables", "gems", "tconts")
        dd = field_diff({k: cur.get(k) for k in keys}, {k: gold.get(k) for k in keys})
        print("%-44s %s" % (gold["session"], "SAME" if not dd else "DIFFERS (%d)" % len(dd)))
        for x in dd[:a.show]:
            print("      %s" % x)
        if dd:
            rc = max(rc, 1)
    if n == 0 and rc == 0:
        die("no golden compared")
    return rc


# the session each mutant is tried on: one whose unmutated run calibrates EQUAL AND where the mutated input matters (DATA, W961 §4:
# MEO's two recipe writes leave every driver table as it was — its no-recipe run stays EQUAL —, Wacke r660's recipe builds the
# LAN-port ext-VLAN sets and the management bridge port)
SELFTEST_SESSIONS = {"no-chip": "2026-10-28_r660_meo_jpatriarca", "no-olt-vendor": "2026-10-28_r660_meo_jpatriarca",
                     "no-unset": "2026-10-28_r660_meo_jpatriarca", "no-recipe": "2026-10-23_r660_wacke_veip"}


def selftest(a):
    """every runner mutant must make the calibration of a session that is EQUAL unmutated FAIL (a runner that never failed is
    not evidence); rc 0 all bite, 1 a mutant passed, 2 an unmutated run is not EQUAL / BROKEN. A session argument runs every
    mutant on that one session instead of SELFTEST_SESSIONS."""
    base = os.path.join(a.out, "selftest")
    me = [sys.executable, "-I", os.path.abspath(__file__)]
    hh = sum((["--household", h] for h in a.household), [])
    com = ["--repo", a.repo, "--trees", a.trees, "--corpus", a.corpus, "--jobs", "1", "--frame-quiet", str(a.frame_quiet)] + hh
    pairs = [(m, a.sessions[0] if a.sessions else SELFTEST_SESSIONS[m]) for m in MUTANTS]
    rc = 0

    def one(s, mu):
        out = os.path.join(base, safe(s), mu or "unmutated")
        subprocess.run(me + ["run", s, "--out", out] + com + (["--mutant", mu] if mu else []), stdout=subprocess.DEVNULL)
        js = os.path.join(out, "calibrate.json")
        subprocess.run(me + ["calibrate", s, "--out", out, "--repo", a.repo, "--corpus", a.corpus, "--json", js] + hh,
                       stdout=subprocess.DEVNULL)
        try:
            return json.load(open(js))[0]["verdict"], json.load(open(os.path.join(out, safe(s) + ".json")))
        except (OSError, ValueError, IndexError, KeyError):
            return "BROKEN PROBE", {}
    for s in sorted({x[1] for x in pairs}):
        v, _r = one(s, "")
        ok = v in ("EQUAL", "EQUAL-CANON")
        print("selftest %-44s %-14s %-16s %s" % (s, "unmutated", v, "ok" if ok else "FAIL: must calibrate EQUAL unmutated"))
        if not ok:
            return 2
        for mu in [m for m, ss in pairs if ss == s]:
            v, r = one(s, mu)
            bites = v == "DIFFERS"
            print("selftest %-44s %-14s %-16s %s — %s" % (s, mu, v, "bites" if bites else "FAIL: calibration still passes",
                                                          MUTANT_WHY[mu]))
            if not bites:
                rc = 1
    print("corpus_run selftest: %s" % ("PASS" if rc == 0 else "FAIL"))
    return rc


def golden_of(r):
    """the stored golden: the session's canonical end state + its API state + the inputs that made it"""
    return {k: r.get(k) for k in ("session", "image", "image_why", "plan", "inputs", "label", "canon", "vlan_hw", "api",
                                  "tables", "gems", "tconts", "volatile")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("cmd", choices=("prepare", "inventory", "run", "calibrate", "check", "goldens", "selftest", "_worker"))
    ap.add_argument("sessions", nargs="*")
    ap.add_argument("--repo", default=REPO_DEFAULT)
    ap.add_argument("--corpus", default=None)
    ap.add_argument("--household", action="append", default=[])
    ap.add_argument("--trees", default=None)
    ap.add_argument("--labels", default="r660,r657,r653,head")
    ap.add_argument("--out", default=None)
    ap.add_argument("--goldens", default=None)
    ap.add_argument("--image", default=None, help="run every session on this image's tree (e.g. head) instead of its own")
    ap.add_argument("--recipe", choices=("auto", "recorded", "live", "off"), default="auto")
    ap.add_argument("--mutant", choices=("",) + MUTANTS, default="", help="a runner mutant (selftest): " + "; ".join(
        "%s = %s" % kv for kv in MUTANT_WHY.items()))
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--frame-quiet", type=float, default=0.1, help="the harness's --frame-quiet (0.1: MEO's end state identical to 0.3, W961 §4)")
    ap.add_argument("--show", type=int, default=12)
    ap.add_argument("--no-trim", action="store_true", help="feed the read-only tail too (every Get after the last write; "
                    "default: not fed — MEO / Wacke r660: the same end state either way, W961 §4)")
    ap.add_argument("--canon-only", action="store_true", help="check: compare only the index-free view (the rework's "
                    "behaviour gate: allocation order may move), not the raw tables / API state")
    ap.add_argument("--json", default="")
    ap.add_argument("--spec", default="")
    ap.add_argument("--labels-file", default=os.path.join(HERE, "corpus_labels.json"))
    def usage_error(msg):              # the documented usage code is 3 (argparse's own is 2 = BROKEN PROBE here)
        ap.print_usage(sys.stderr)
        print("corpus_run: %s" % msg, file=sys.stderr)
        sys.exit(3)
    ap.error = usage_error
    a = ap.parse_intermixed_args(argv)    # sessions may follow the options
    # W979: absolute — prepare's `make -C <tree> BIG=<repo>` reads it from inside the tree (a relative --repo failed that build)
    a.repo = os.path.abspath(a.repo)
    a.corpus = a.corpus or os.path.join(a.repo, "port_scoping", "tester_logs")
    a.jobs = max(1, min(a.jobs, 4))
    for k in ("trees", "out", "goldens"):
        if getattr(a, k):
            setattr(a, k, os.path.abspath(getattr(a, k)))
    if a.cmd == "_worker":
        try:
            return worker(a)
        except Broken as e:
            print("worker: BROKEN PROBE: %s" % e)
            return 2
        except NotRun as e:
            print("worker: NOT RUN: %s" % e)
            open(os.path.join(json.load(open(a.spec))["work"], "notrun.txt"), "w").write(str(e))
            return 3
    if a.cmd == "prepare":
        if not a.trees:
            ap.error("--trees DIR is required for %s" % a.cmd)
        return prepare(a)
    if a.cmd == "inventory":
        inv = inventory(a.corpus, a.household)
        for i in inv:
            p = plan(i, a.recipe)
            print("%-44s %-5s feed=%-9s recipe=%-8s readbacks=%d %s" % (i["session"], i["image"] or "-", p["feed"], p["recipe"],
                                                                     len(i["readbacks"]), (i["image_why"] or "")[:60]))
        if a.json:
            json.dump([dict(i, plan=plan(i, a.recipe)) for i in inv], open(a.json, "w"), indent=1, default=str)
        return 0
    if not a.out:
        ap.error("--out DIR is required for %s" % a.cmd)
    if a.cmd == "run":
        if not a.trees:
            ap.error("--trees DIR is required for %s" % a.cmd)
        return run(a)
    if a.cmd == "calibrate":
        return calibrate(a)
    if a.cmd == "selftest":
        if not a.trees:
            ap.error("--trees DIR is required for %s" % a.cmd)
        return selftest(a)
    if a.cmd == "goldens":
        if not a.goldens:
            ap.error("--goldens DIR is required for %s" % a.cmd)
        os.makedirs(a.goldens, exist_ok=True)
        for f in sorted(glob.glob(os.path.join(a.out, "*.json"))):
            r = json.load(open(f))
            if r.get("verdict") == "RUN" and (not a.sessions or r["session"] in a.sessions):
                json.dump(golden_of(r), open(os.path.join(a.goldens, os.path.basename(f)), "w"), indent=1, sort_keys=True)
        return 0
    if a.cmd == "check":
        if not a.goldens:
            ap.error("--goldens DIR is required for %s" % a.cmd)
        return check(a)
    return 3


if __name__ == "__main__":
    sys.exit(main())
