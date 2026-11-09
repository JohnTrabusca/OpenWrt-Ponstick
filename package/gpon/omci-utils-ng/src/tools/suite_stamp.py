#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""suite_stamp.py — has every ROW of a test suite passed for exactly the inputs it reads? (#512, 2026-10-01; per row since W912)

    suite_stamp.py [--suite S] [--stamps DIR] check [--explain]   rc 0 every row has a passing run for its current inputs · 1 a row
                                                 has none (named, with the first input that changed) · 3 DIRTY
    suite_stamp.py [--suite S] [--stamps DIR] run [--all]   check; run ONLY the rows without a valid stamp (--all: every row),
                                                 each under strace; stamp each row that passed · rc 0 every row passed (stamped
                                                 or unchanged) · 5 a row FAILED (its rc) · 3 DIRTY · 8 NOT PASSED, NOT FAILED:
                                                 every row that did not pass ended rc 75 (W837: a timing row the host starved —
                                                 tools/host_starve.py), no stamp for them; re-run on a quieter host
    suite_stamp.py [--suite S] [--stamps DIR] forget-since EPOCH   delete the row stamps written at or after EPOCH (rc 0)
    suite_stamp.py [--suite S] rows              the suite's rows, one per line (name<TAB>command or goal)
    suite_stamp.py waived [--manifest FILE]      the waiver in force ($SUITE_WAIVE, below), validated against every suite's rows:
                                                 rc 0 prints `waived=<suite:row,...> why=<text>` (nothing when none; --manifest:
                                                 also replaces FILE's waived= line with it) · 3 REFUSED (FILE untouched)
    suite_stamp.py targets [--explain]           EVERY omci-utils-ng test target runs somewhere: rc 0 · 1 a target is in no suite
                                                 (named) or an exemption is stale · 2 BROKEN PROBE (make's database)
    suite_stamp.py --list                        the suites
    suite_stamp.py --selftest
S = omci-utils-ng (default; the goals of `make test-behaviour`) · omci-utils-ng-mutants (`make test-mutants`'s) · luci
  (port_scoping/suites/luci.tsv) · luci-mutants (port_scoping/suites/luci_mutants.tsv: the LuCI tools' mutation selftests, #524).
--stamps DIR  the stamp store (default omci-utils-ng/build/scratch/.suite_pass/; SUITE_STAMP_STORE too). With it, a DIRTY tree may
              be run and stamped — the store is an experiment's, never the bless's.

WHY. The bless built omci-utils-ng (from git HEAD) and luci-app-gpon without their test suites having run, and the suites rotted
(TASKS #512, LESSONS F.60). The stamp makes "it passed for THESE inputs" a fact: bless.sh runs a suite when a row is not stamped
(`run`, through suite_run_guarded.sh), build_verify's gate 2iz refuses an image whose suites are not stamped.
PER ROW, ON THE INPUTS IT READS (W912, F-SUITEKEY, 2026-10-25). Until W912 each suite had ONE key over coarse input groups (the whole
omci-utils-ng tree, the whole rootfs, the whole luci-app-gpon package), so an omcid-only commit re-ran all 32 LuCI rows (~58 CPU-min)
and a LuCI JS edit all 93 omci-utils-ng targets. Now every row is run under `strace` (file syscalls only, seccomp-bpf — the input
recorder of port_scoping/scripts/bvj_cache.py, the gate pool's cache) and its stamp holds the fingerprint of every path its process
tree read, stat'ed, listed, looked up or executed: a later check re-fingerprints them, and only a row whose inputs moved runs again.
  · cmds suites (luci, luci-mutants): a row = one list line (name + command); its inputs = its command's process tree.
  · make suites (omci-utils-ng, -mutants): a row = one goal of BEHAVIOUR_TESTS / MUTANT_TESTS (read from make, print-vars); its
    inputs = the traced recipe lines of every target in the goal's make closure that ran, PLUS every FILE in that closure (make's
    own database: sources and build outputs, by content — a source edit is seen even when its build output was up to date and no
    recipe ran), PLUS the goal's expanded recipes (`make -j1 -n -B <goal>`: make itself is not traced, so a recipe's text and the
    variables it uses are an input this way — another tool.mk's edit leaves the goal alone).
  · NOT inputs: /proc /sys /dev /run, /tmp, ~/.cache, the browser's profile and the desktop's dconf store (~/.config/dconf), the
    paths host_guard.sh replaces with a stub (reboot / systemctl …), an image's etc/mtab, every work directory under
    omci-utils-ng/build/scratch except the pinned references n2ref / lhref / rtlast (status_json.<pid>, ref_src/<rev>/, each
    sandbox's tree), __pycache__, the run's own output dir, the stamp store, and every path the row itself created. A path read
    INSIDE a sandbox is recorded at its in-box name: every absolute path is also taken under each box root (the staging rootfs,
    stock2's) where it exists. An input that changed WHILE the suite ran, written by nothing the suite traced, is not stamped (the
    row ran against bytes it no longer has) — a regular file whose ctime moved but whose mtime did not was linked, not rewritten,
    and counts as unchanged.
  · FINGERPRINTS (r662, W1143 — a key moves only when what the row saw can have moved): an OPENED file is keyed by its sha256
    (bvj_cache); a STAT'ed regular file by "regc:" size + mtime + mode + sha256 — unchanged while size, mode and mtime are (the stat
    is the fast pre-check, the old key's own rule), and when only the mtime moved, unchanged if the bytes are the same (r678: a rootfs
    re-install wrote identical files and rows re-ran on `stat …/root-lantiq/usr/bin/cmp changed`; a branch deletion rewrote an
    unchanged .git/config); never ctime or inode (the image boxes hard-link the staging rootfs, which moves its ctimes). Under the
    system prefixes (/usr /lib /etc /bin /sbin /opt) a file, opened or stat'ed, is keyed by size + mtime + mode (a package upgrade
    moves them; a PATH search stats dozens of binaries per row). A version-control INDEX (…/.git/index, …/.git/worktrees/<w>/index)
    is keyed by its ENTRIES — path, mode, object id, stage, flags — and its non-cache extensions (git_index_fp): every `git status`
    rewrites the index's stat cache, which changes no answer git gives; one it cannot parse (a split index) by its bytes. The only
    reader of an index in the suites is `check` (spdx_check's `git ls-files`, traced); .git/config, HEAD, packed-refs and refs stay
    inputs by content — git's answers depend on them. A stamp written before W1143 keeps its old key form until its row runs again.
    This tool's own `git status` runs with GIT_OPTIONAL_LOCKS=0, so it never rewrites the index it may be judging. A recipe's text
    reads status_json.<pid> as one token; a process inside an image box (pivot_root) reaching a path through a directory fd, an
    fchdir / getdents64 fd or a cwd strace cannot name is skipped and counted (its reads are of the box's copy, which the row's
    traced process made).
  · A row that FAILS under tracing is re-run untraced and that run is the verdict (tracing never manufactures a result). A row that
    passes untraced is traced ONCE MORE with its trace in RAM (TRACE_RETRY_ROOT = /dev/shm, W1143 + W1144: a traced timing row
    stalls when strace blocks on its own writes to a disk trace under fsync load — W1144's lv_latency failed 3/3 on ext4, passed 3/3
    on tmpfs), when twice its first trace fits min(RETRY_MAX_MB, the tmpfs's free space, MemAvailable − PARSE_RESERVE_MB); a pass
    there is stamped from that trace merged with the first (more inputs, never fewer). The rest of a run's traces stays on DISK: a
    mutants run writes 5-20 GB (W1143's 2-row sample alone 4.8 GB, one row's single line 3.1 GB) on a 22 GB machine with 7-10 GB
    available, and parsing during the rows would load the very timing rows it is meant to spare. A row that passes only untraced
    is reported, not stamped, and its disk-traced run's logs are kept and named. A trace that cannot be parsed is reported and the row is not stamped (it runs
    again next time) — never guessed.
TRACES (W1052, 2026-11-02): a full mutants run writes ~20 GB of strace output. Each target's traces are parsed ONCE, as a stream
(bvj_cache.parse_trace: a time-ordered merge of the per-process files, line by line — the old whole-trace list reached 8.5 GB of RAM
and the low-memory reaper killed the stamping), and deleted as soon as they are read; a `finally` deletes the rest whatever ends the
run (a failing row keeps its logs, never its traces). A run killed outright leaves them: its work dir's `owner` file (pid + start
time) lets the next `run` delete the trace/ of every suite_*.* work dir whose owner is gone.
PARSE POOL (W1143): r678's stamping parsed 5-7 GB of traces on ONE core — 25+ min after the omci-utils-ng rows, over an hour after
the mutants rows, the machine otherwise idle. The rows are over by then, so the traces are parsed by a pool of worker processes, one
recipe line per unit, largest first (parse_traces): min(16, the CPUs this process may run on, (MemAvailable − PARSE_RESERVE_MB) /
PARSE_MB, the number of units) — bv_jobs.sh's rule; SUITE_STAMP_PARSE_JOBS=N overrides it (1 = the serial parse, in this process).
The result is the serial parse's exactly (a target's inputs in line order, the written set the union; selftest). A worker that dies
breaks the pool: the failed units go round again, then each alone, so only a unit that kills its own worker ends BROKEN — its
target's rows are not stamped, a trace is never dropped; the parent deletes each line's trace once it holds the result. Then each
(kind, path) — not an input / changed mid-run / its fingerprint — is decided ONCE for every row that lists it (the mutants goals
share their compile targets' closure), and each target's sanitiser scan runs once. bvj_cache's argument tokenizer takes runs of plain
characters in one step (5.8x on 1.9M real trace lines, the same answers). One line reports the phase: `stamping N s — sanitiser scan,
trace parse (units, GB, workers), inputs judged and fingerprinted`.
DIRTY: an uncommitted change in omci-utils-ng (the package builds from `git archive HEAD`) or the two sandboxes stamps nothing in the
real store (rc 3): a passing run would describe bytes the image does not carry.
EVERY TARGET RUNS SOMEWHERE (`targets`, W912 — `make test` showed targets broken for days that no suite ran). From make's own rule
database (`make -qp`, nothing built): every phony target named test* / check* must be reachable from test-behaviour or test-mutants,
or be run by a suite list row (port_scoping/suites/*.tsv: `make … -C omci-utils-ng <target>`), or be an aggregate with no recipe whose
parts all are, or be in TARGET_EXEMPT with its reason (a generator, a measurement, an open-ended run, a selector, a subset re-run). An
exemption for a target that no longer exists or that a suite now runs is STALE (rc 1). `make check` runs it (a new target fails
test-behaviour) and build_verify's gate 2iz runs it at every bless (a suite list edit moves no input of the omci-utils-ng rows).
WAIVER (W1048, 2026-11-01 — on the USER's explicit word only, for a row failing only under host load): SUITE_WAIVE="suite:row[,…]"
plus a required SUITE_WAIVE_WHY="<text>". `check` and `run` (and so bless.sh and gate 2iz) skip exactly those rows — neither required
nor run nor stamped; an existing stamp is left as it is — and print one `WAIVED <suite>:<row> — <why>` line per row; the summary line
names them too. Every other row behaves as without it. REFUSED (rc 3, nothing runs): a waive without a why, an entry that is not
suite:row, an unknown suite, a row that is not a row of that suite. The waiver is not stored by this tool: bless.sh passes it to
build_verify, whose manifest write runs `waived --manifest` (`waived=… why=…` in built_images/CURRENT_IMAGE.manifest and the per-label
copy) — the record of it.
HOST STARVED (W837): a timing row that held only once the host's run-queue wait was taken off exits 75 (tools/host_starve.py
RC_STARVED; $SUITE_STARVED_LOG — set to <out>/starved.log — gets one line per such row). A run whose every failing row ended 75 is
rc 8: no stamp, and not a FAIL.
LIMITATIONS: what strace cannot see is not an input — a process inside an image box (pivot_root) reaching a path through a directory
fd or a cwd strace cannot name is skipped and counted (W932: its reads are of the box's copy, which the row's traced process made); a
path read inside a chroot is recorded at its in-box name (the box's sources
are recorded where the row copied them from), time and randomness, an environment variable (the row's command text is part of its
identity; its environment is not), a file a make recipe #includes that make's database does not list (stale for make itself too).
A stat'ed file whose size, mode and mtime are unchanged is not re-read (as before W1143: an edit that keeps all three is not seen); a
system-prefix file is judged by its metadata. The index key holds every entry of the repository, so `check` (spdx_check's
`git ls-files .` in omci-utils-ng) re-runs on any commit that changes a tracked path or blob anywhere, not only under its pathspec —
a seconds-long row. A row that failed traced and passed untraced, whose RAM retry failed too or did not fit (retry_fits), is not
stamped: no passing run of it recorded inputs.
Stamps: <store>/<suite>/rows/<sha of the row>.json; a `make clean` forgets them. SUITE_STAMP_TOP overrides the repo root (selftest).
RUN LOCK (W1142): `run` on the real store holds the repo's run lock (port_scoping/scripts/run_lock.py) for the run, or runs inside
the bless / zip that holds it (their RUN_LOCK_TOKEN); another holder -> rc 4 REFUSED, nothing runs. --stamps / SUITE_STAMP_TOP: no lock.
Exit codes as above; 2 usage; 3 also a REFUSED waiver; 4 REFUSED (the run lock is held by another run).
"""
import glob, hashlib, json, os, re, shlex, shutil, stat as stat_mod, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))                    # where the tools live (port_scoping/scripts), whatever TOP is
TOP = os.environ.get("SUITE_STAMP_TOP") or REPO
PS = os.path.join(REPO, "port_scoping", "scripts")
sys.path.insert(0, PS)
MEM_BOUND_KB = 32768                 # selftest: the streaming parse's peak-RSS growth on its synthetic trace (W1052)
RC_STARVED = 75                      # tools/host_starve.py's: a row the host starved (BROKEN PROBE), nothing failed in it

SUITES = {
    "omci-utils-ng":         {"kind": "make", "dir": "omci-utils-ng", "goals": "BEHAVIOUR_TESTS",
                              "dirty": ["omci-utils-ng", "port_scoping/omci_utils/sandbox_w467", "port_scoping/omci_utils/sandbox_w472"]},
    "omci-utils-ng-mutants": {"kind": "make", "dir": "omci-utils-ng", "goals": "MUTANT_TESTS",
                              "dirty": ["omci-utils-ng", "port_scoping/omci_utils/sandbox_w467", "port_scoping/omci_utils/sandbox_w472"]},
    "luci":                  {"kind": "cmds", "list": "port_scoping/suites/luci.tsv", "jobs": 6, "dirty": ["omci-utils-ng"]},
    "luci-mutants":          {"kind": "cmds", "list": "port_scoping/suites/luci_mutants.tsv", "jobs": 4, "dirty": ["omci-utils-ng"]},
}

# ---------------------------------------------------------------------------------------------- every test target runs somewhere
# targets that run in NO suite on purpose — each with its reason; a stale row (no such target, or now covered) fails `targets`
TARGET_EXEMPT = {
    "test-assist-golden": "a generator: rewrites src/assist/test/golden/*.json from the current code (review the diff)",
    "test-mib-update": "a generator: rewrites me751.json and the MIB scenarios from their sources (review the diff)",
    "test-qos_prov-update": "a generator: rewrites qos_prov's goldens from the current qos_prov.uc (review the diff)",
    "test-mib-icount": "a cost measurement (qemu instruction count per scenario, minutes): numbers, no verdict",
    "test-omcid-fuzz-long": "an open-ended fuzz run (OMCID_FUZZ_SECONDS, default 600 s) by hand; test-omcid-fuzz-smoke is the suite's",
    "test-omcid-soak": "a soak (a recorded session N times, RSS / fds per loop) by hand — tools/omcid_fuzz/fuzz.mk: manual",
    "test-omcid-difffuzz": "randomised sequences through stock2's omcid and ours (minutes) by hand — fuzz.mk: manual",
    "test-vexd-only": "a selector: test-vendor-exec-diff for TOOL=<name> only",
    "test-slot_inspect-rpc": "a subset re-run: test-slot_inspect runs the same slot_inspect_rpc.py --mutants",
    "test-uboot_inspect-rpc": "a subset re-run: test-uboot_inspect-mutants runs the same uboot_inspect_rpc.py --mutants",
    "test-stick_id-pin": "a filer (TASKS #715): tester_report.py --file runs it with SID_PIN=<report> to add that report's pin",
    "test-qos_prov-pin": "a filer (TASKS #715): tester_report.py --file runs it with QOS_PROV_REC=<report> to write its golden",
}


def make_db(ng):
    """make's rule database of a tree, nothing built -> (deps {target: set}, phony set, recipe {target: makefile}, makefiles) | None"""
    try:
        r = subprocess.run(["make", "-C", ng, "-qp", "-f", "Makefile", "__suite_stamp_targets__"], capture_output=True,
                           text=True, timeout=120, env=dict(os.environ, MAKEFLAGS="", MAKELEVEL=""))
    except (OSError, subprocess.TimeoutExpired):
        return None
    deps, phony, recipe, files, cur, mfl = {}, set(), {}, False, None, []
    for l in r.stdout.splitlines():
        if l.startswith("MAKEFILE_LIST :="):
            mfl = l.split(":=", 1)[1].split()
        if l.startswith("# Files"):
            files = True
            continue
        if not files:
            continue
        m = re.match(r"^#  recipe to execute \(from '([^']+)'", l)
        if m and cur:
            for t in cur:
                recipe[t] = m.group(1)
            continue
        if not l or l[0] in "#\t ":
            continue
        m = re.match(r"^([^:=]+?):(?!=)(.*)$", l)
        if not m or re.match(r"^\s*\S+\s*[:+?]?=", m.group(2)):
            cur = None
            continue
        tg, pre = m.group(1).split(), m.group(2).replace("|", " ").split()
        cur = tg
        for t in tg:
            if t == ".PHONY":
                phony.update(pre)
            else:
                deps.setdefault(t, set()).update(pre)
    return deps, phony, recipe, [os.path.join(ng, f) if not f.startswith("/") else f for f in mfl]


def closure(deps, roots):
    seen, st = set(), list(roots)
    while st:
        t = st.pop()
        if t not in seen:
            seen.add(t)
            st += deps.get(t, ())
    return seen


def suite_list_targets(ng_rel="omci-utils-ng"):
    """{target: list file} for every `make … -C omci-utils-ng <target>…` row of port_scoping/suites/*.tsv"""
    out = {}
    for f in sorted(glob.glob(os.path.join(TOP, "port_scoping/suites/*.tsv"))):
        for name, cmd in list_rows(f):
            try:
                argv = shlex.split(cmd)
            except ValueError:
                continue
            if argv[:1] != ["make"] or "-C" not in argv:
                continue
            i = argv.index("-C")
            if i + 1 < len(argv) and argv[i + 1].rstrip("/") == ng_rel:
                for t in argv[i + 2:]:
                    if not t.startswith("-") and "=" not in t:
                        out[t] = os.path.relpath(f, TOP)
    return out


def do_targets(explain=False, ng=None, exempt=None):
    ng = ng or os.path.join(TOP, "omci-utils-ng")
    exempt = TARGET_EXEMPT if exempt is None else exempt
    db = make_db(ng)
    if db is None or "test-behaviour" not in db[0]:
        print("suite_stamp: targets BROKEN PROBE: make's rule database could not be read in %s" % ng)
        return 2
    deps, phony, recipe, _ = db
    beh, mut = closure(deps, ["test-behaviour"]), closure(deps, ["test-mutants"])
    tests = sorted(t for t in phony if t.startswith(("test", "check")))
    if len(beh & set(tests)) < 10:
        print("suite_stamp: targets BROKEN PROBE: test-behaviour reaches %d test targets (a database this thin is a parse failure)"
              % len(beh & set(tests)))
        return 2
    lists = suite_list_targets()
    top3 = ("test", "test-behaviour", "test-mutants")
    where = {}
    for t in tests:
        if t in top3:
            continue
        if t in beh:
            where[t] = "test-behaviour"
        elif t in mut:
            where[t] = "test-mutants"
        elif t in lists:
            where[t] = lists[t]
    changed = True                       # an aggregate (no recipe of its own) is covered when every test target it names is
    while changed:
        changed = False
        for t in tests:
            if t in where or t in top3 or t in recipe:
                continue
            parts = [p for p in deps.get(t, ()) if p in phony and p.startswith(("test", "check"))]
            if parts and all(p in where for p in parts):
                where[t] = "aggregate of " + " ".join(sorted(parts))
                changed = True
    orphans = [t for t in tests if t not in where and t not in exempt and t not in top3]
    stale = sorted(e for e in exempt if e not in phony or e in where)
    if explain:
        for t in tests:
            print("  %-40s %s" % (t, where.get(t) or ("EXEMPT: " + exempt[t] if t in exempt else "-")))
    for t in orphans:
        print("ORPHAN %s — in neither test-behaviour nor test-mutants nor a suite list: put it in BEHAVIOUR_TESTS / MUTANT_TESTS "
              "(the top Makefile) or, with its reason, in suite_stamp.py TARGET_EXEMPT" % t)
    for t in stale:
        print("STALE exemption %s — %s: delete its TARGET_EXEMPT row" % (t, "no such target" if t not in phony else "now run by " + where[t]))
    print("suite_stamp: targets %s — %d test targets: %d test-behaviour, %d test-mutants, %d suite list, %d aggregate, %d exempt%s"
          % ("FAIL" if orphans or stale else "PASS", len(tests) - 3, sum(1 for v in where.values() if v == "test-behaviour"),
             sum(1 for v in where.values() if v == "test-mutants"), sum(1 for v in where.values() if v.endswith(".tsv")),
             sum(1 for v in where.values() if v.startswith("aggregate")), len([e for e in exempt if e in phony and e not in where]),
             "; %d orphan(s), %d stale exemption(s)" % (len(orphans), len(stale)) if orphans or stale else ""))
    return 1 if orphans or stale else 0


# ---------------------------------------------------------------------------------------------- rows and their stamps
def list_rows(path):
    """name<TAB>command lines of a suite list (comments and blank lines skipped)"""
    out = []
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return out
    for l in lines:
        if not l.strip() or l.lstrip().startswith("#") or "\t" not in l:
            continue
        n, c = l.split("\t", 1)
        out.append((n, c))
    return out


def make_var(ng, var):
    r = subprocess.run(["make", "-s", "-C", ng, "print-vars", "VARS=" + var], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, MAKEFLAGS="", MAKELEVEL=""))
    for l in r.stdout.splitlines():
        if l.startswith(var + "="):
            return l.split("=", 1)[1].split()
    return None


def suite_rows(suite):
    """-> [(name, command-or-goal)] in suite order; None = BROKEN (the list or make's variable cannot be read)"""
    sp = SUITES[suite]
    if sp["kind"] == "cmds":
        rows = list_rows(os.path.join(TOP, sp["list"]))
    else:
        g = sp["goals"] if isinstance(sp["goals"], list) else make_var(os.path.join(TOP, sp["dir"]), sp["goals"])
        rows = [(x, x) for x in g] if g else []
    return rows or None


def store_dir(suite, store=None):
    base = store or os.environ.get("SUITE_STAMP_STORE") or os.path.join(TOP, "omci-utils-ng", "build", "scratch", ".suite_pass")
    return os.path.join(base, suite, "rows")


def row_path(suite, name, cmd, store=None):
    return os.path.join(store_dir(suite, store), hashlib.sha256(("%s\0%s\0%s" % (suite, name, cmd)).encode()).hexdigest()[:32] + ".json")


def _git(*args):
    # GIT_OPTIONAL_LOCKS=0 (W1143): this tool's own `git status` must not rewrite the index it may be judging — a status refreshes
    # the index's stat cache and writes it back, which made a row reading .git/index ("check": spdx_check's `git ls-files`) read
    # "an input changed while the suite ran" (the selftest's content-key clauses caught it)
    r = subprocess.run(["git", "-C", TOP] + list(args), capture_output=True, text=True, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    return r.returncode, r.stdout.strip()


def index_paths():
    """the version-control index files of TOP: its own git dir's (a worktree's lives under the common dir's worktrees/<name>/) and the
    common dir's — the ones a row reading the tree's index reads"""
    out = []
    for a in ("--absolute-git-dir", "--git-common-dir"):
        rc, o = _git("rev-parse", "--path-format=absolute", a)
        p = os.path.join(o, "index") if rc == 0 and o else None
        if p and p not in out and os.path.isfile(p):
            out.append(p)
    return out


def dirty_paths(suite):
    out = []
    for rel in SUITES[suite]["dirty"]:
        rc, o = _git("status", "--porcelain", "--", rel)
        if rc != 0:
            out.append("%s (git status rc %d)" % (rel, rc))
        out += [l for l in o.splitlines() if l.strip()]
    return out


class Fp:
    """fingerprints, memoised for one check (a row's inputs overlap heavily with its neighbours'). `fp(kind, path)` is the fingerprint
    a NEW stamp stores; `fp.holds(kind, path, stored)` asks whether a STORED one still holds, in the form it was stored in (a stamp
    written before W1143 keeps its old stat key until its row runs again).
    W1143 — keys that move only when CONTENT moves (r678: rows re-ran for `stat …/root-lantiq/usr/bin/cmp changed` after a rootfs
    re-install wrote identical bytes, and for `stat …/.git/config changed` after a branch deletion rewrote the file unchanged):
      · a regular file a row STAT'ed (or lstat'ed) outside the system prefixes is keyed "regc:size:mtime:mode:sha256" — the stat is
        the fast pre-check (same size, mode and mtime: unchanged, exactly as the old "reg:" key judged it), and a moved mtime is a
        change only if the bytes moved. The system prefixes (/usr /lib /etc /bin /sbin /opt) keep bvj's size + mtime key, as an
        opened system file does (a package upgrade moves them; hashing every binary a PATH search stats would cost seconds per row).
      · a version-control index (…/.git/index, …/.git/worktrees/<w>/index) is keyed by its ENTRIES — path, mode, object id, stage,
        assume-valid / skip-worktree / intent-to-add — and its non-cache extensions (git_index_fp): every `git status` rewrites the
        stat cache, which changes no answer a git command gives. An index this parser does not know (split index, unknown version or
        checksum) is keyed by its bytes, as before."""
    def __init__(self):
        import bvj_cache
        self.fp, self.memo, self.sha, self.bvj = bvj_cache.fingerprint, {}, {}, {}
        self.mode, self.sysp = bvj_cache._mode, bvj_cache.SYSTEM_PREFIXES

    def __call__(self, kind, p):
        k = (kind, p)
        if k not in self.memo:
            self.memo[k] = recipe_fp(p) if kind == "recipe" else self._content_fp(kind, p)
        return self.memo[k]

    def _bvj(self, kind, p):
        k = (kind, p)
        if k not in self.bvj:
            self.bvj[k] = self.fp(kind, p)
        return self.bvj[k]

    def _content_fp(self, kind, p):
        if kind in ("file", "stat", "lstat") and GIT_INDEX.search(p):
            g = git_index_fp(p)
            if g is not None:
                return g
        f = self._bvj(kind, p)
        if kind in ("stat", "lstat") and isinstance(f, str) and f.startswith("reg:") and not p.startswith(self.sysp):
            h = self._sha(kind, p)
            if h is None:
                return None
            _, size, mt, _ct, mode = f.split(":")
            return "regc:%s:%s:%s:%s" % (size, mt, mode, h)
        return f

    def _sha(self, kind, p):
        """the sha256 of a regular file, None when it changed while being hashed (size or mtime moved) or vanished"""
        if p not in self.sha:
            h, ok = hashlib.sha256(), False
            try:
                s0 = os.lstat(p) if kind == "lstat" else os.stat(p)
                with open(p, "rb") as f:
                    for b in iter(lambda: f.read(1 << 20), b""):
                        h.update(b)
                s1 = os.lstat(p) if kind == "lstat" else os.stat(p)
                ok = (s0.st_size, s0.st_mtime_ns, s0.st_ino) == (s1.st_size, s1.st_mtime_ns, s1.st_ino)
            except OSError:
                pass
            self.sha[p] = h.hexdigest() if ok else None
        return self.sha[p]

    def holds(self, kind, p, stored):
        """does the stored fingerprint of (kind, p) still hold?"""
        if not isinstance(stored, str):
            return False
        if stored.startswith("regc:"):
            _, size, mt, mode, h = stored.split(":", 4)
            try:
                s = os.lstat(p) if kind == "lstat" else os.stat(p)
            except OSError:
                return False
            if not stat_mod.S_ISREG(s.st_mode) or str(s.st_size) != size or self.mode(s) != mode:
                return False
            return str(s.st_mtime_ns) == mt or self._sha(kind, p) == h
        if stored.startswith("gitidx:"):
            return self(kind, p) == stored
        # a stamp's other forms, and every pre-W1143 one: as before
        return same(kind, stored, self(kind, p) if kind == "recipe" else self._bvj(kind, p))


# a version-control index file (the main checkout's or a worktree's); git_index_fp's extensions that are pure caches (W1143)
GIT_INDEX = re.compile(r"/\.git/(?:worktrees/[^/]+/)?index$")
GIT_INDEX_CACHES = (b"TREE", b"UNTR", b"FSMN", b"EOIE", b"IEOT")


def git_index_fp(p, out=None):
    """a git index -> "gitidx:<sha256 over its entries and non-cache extensions>", or None when this parser does not know the file
    (the caller then keys it by its bytes). Read per gitformat-index(5): versions 2, 3, 4 (v4's prefix-compressed names); an entry
    contributes its name, mode, object id, stage and the assume-valid / skip-worktree / intent-to-add bits — NOT its stat cache
    (ctime, mtime, dev, ino, uid, gid, size), which `git status` refreshes without changing any answer; the extensions TREE, UNTR,
    FSMN, EOIE, IEOT are caches of the entries / the work tree and are skipped, every other one (REUC, sdir, an unknown one) is
    keyed by its bytes; a split index ("link": its entries live in another file) or a checksum that is neither SHA-1 nor SHA-256 of
    the file -> None. `out` (a list: the selftest's known-answer check against `git ls-files -s`) receives (name, mode, oid, stage)."""
    import struct
    try:
        data = open(p, "rb").read()
    except OSError:
        return None
    if len(data) < 32 or data[:4] != b"DIRC":
        return None
    hl = 20 if hashlib.sha1(data[:-20]).digest() == data[-20:] else (
        32 if len(data) >= 44 and hashlib.sha256(data[:-32]).digest() == data[-32:] else 0)
    if not hl:
        return None
    ver, n = struct.unpack(">II", data[4:12])
    if ver not in (2, 3, 4):
        return None
    end, off, prev, h = len(data) - hl, 12, b"", hashlib.sha256(b"gitidx1\0")
    try:
        for _ in range(n):
            e0 = off
            mode = data[e0 + 24:e0 + 28]
            oid = data[e0 + 40:e0 + 40 + hl]
            flags = struct.unpack(">H", data[e0 + 40 + hl:e0 + 42 + hl])[0]
            off = e0 + 42 + hl
            xflags = 0
            if flags & 0x4000:
                if ver < 3:
                    return None
                xflags = struct.unpack(">H", data[off:off + 2])[0]
                off += 2
            if ver == 4:
                b = data[off]
                off += 1
                strip = b & 0x7f
                while b & 0x80:
                    b = data[off]
                    off += 1
                    strip = ((strip + 1) << 7) | (b & 0x7f)
                if strip > len(prev):
                    return None
                z = data.index(b"\0", off, end)
                name = prev[:len(prev) - strip] + data[off:z]
                off = z + 1
            else:
                z = data.index(b"\0", off, end)
                name = data[off:z]
                off = e0 + ((off - e0 + len(name) + 8) & ~7)
            prev = name
            if out is not None:
                out.append((name.decode("utf-8", "surrogateescape"), "%o" % struct.unpack(">I", mode)[0], oid.hex(), (flags >> 12) & 3))
            h.update(name + b"\0" + mode + oid + struct.pack(">HH", flags & 0xb000, xflags & 0x6000))
        while off + 8 <= end:
            sig, size = data[off:off + 4], struct.unpack(">I", data[off + 4:off + 8])[0]
            body = data[off + 8:off + 8 + size]
            if len(body) != size:
                return None
            if sig == b"link":
                return None
            if sig not in GIT_INDEX_CACHES:
                h.update(sig + struct.pack(">I", size) + body)
            off += 8 + size
    except (IndexError, ValueError, struct.error):
        return None
    if off != end:
        return None
    return "gitidx:" + h.hexdigest()


def recipe_fp(p):
    """kind "recipe", path "<make dir>::<goal>": the sha256 of `make -j1 -n -B <goal>` — every command make would run for the goal's
    whole closure, variables EXPANDED (W912: make itself is not traced, so a recipe's text and the variables it uses are inputs this
    way; until then every makefile was an input of every goal, and any agent's tool.mk edit re-ran all of them)"""
    d, _, goal = p.partition("::")
    try:
        r = subprocess.run(["make", "-C", d, "-j1", "-n", "-B", "--no-print-directory", goal], capture_output=True, timeout=120,
                           env=dict(os.environ, MAKEFLAGS="", MAKELEVEL=""))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    # a `make test` run names its status-document directory by its own pid (STATUS_JSON_DIR = build/scratch/status_json.<pid>,
    # top Makefile, #514): each `make -n` has another pid, so the expanded text differed on every call and test-status-json was
    # never stamped ("its recipes changed while the suite ran", r662) — the pid is not part of the recipe
    out = re.sub(rb"(\bstatus_json\.)[0-9]+", rb"\1<pid>", r.stdout)
    return "sha256:" + hashlib.sha256(out).hexdigest()


def row_state(suite, name, cmd, fp, store=None):
    """-> (True, stamp) when the row's stamp holds for its current inputs, else (False, why)"""
    p = row_path(suite, name, cmd, store)
    try:
        rec = json.load(open(p))
    except FileNotFoundError:
        return False, "never stamped"
    except (OSError, ValueError) as e:
        return False, "unreadable stamp (%s)" % e.__class__.__name__
    if rec.get("row") != name or rec.get("cmd") != cmd:
        return False, "stamp for another row (hash collision)"
    for kind, path, f in rec.get("inputs", []):
        if ignored_input(path, ()):
            continue      # not an input (any more): a stamp written before the rule still lists it
        if f is None or not fp.holds(kind, path, f):
            return False, "%s %s changed" % (kind, os.path.relpath(path, TOP) if path.startswith(TOP + "/") else path)
    return True, rec


def box_roots():
    """the image roots the suites' sandboxes chroot into (copied or BIND-mounted: ubus_box rbinds the image's lib, bin, sbin, usr/lib
    into its box) — a path a row read inside a box is recorded at its in-box name, so each recorded absolute path is ALSO taken
    under every box root where it exists (W912)"""
    return [os.path.join(TOP, "openwrt-build/openwrt/build_dir/target-mips_24kc_musl/root-lantiq"),
            os.path.join(TOP, "unpacked/stock2/rootfs")]


def expand_inputs(ins):
    """[(kind, path)] -> the same plus every in-box name mapped under the box roots; a 'file' / 'stat' path that exists neither
    on the host nor under a box root (an in-box file the row created inside its own copy) is dropped"""
    roots = [r for r in box_roots() if os.path.isdir(r)]
    out = []
    for kind, p in ins:
        if p.startswith("/memfd:") or not p.startswith("/"):
            continue                                         # an anonymous memory file, not a path
        mapped = []
        if not p.startswith(TOP + "/"):
            for r in roots:
                q = r + p
                if os.path.lexists(q):
                    mapped.append((kind, q))
        if os.path.lexists(p) or kind not in ("file", "stat", "lstat", "link", "resolve") or not mapped:
            if not (kind in ("file", "stat", "lstat", "link", "resolve") and not os.path.lexists(p) and not mapped
                    and not p.startswith(TOP + "/")):
                out.append((kind, p))
        out += mapped
    return out


def own_work(kind, p, written, written_dirs):
    """was the input at p changed by the suite itself? `written` holds the REAL paths the traced processes created, wrote, renamed,
    deleted or modified (bvj_cache.analyse). An input read THROUGH a symlink (file / stat / listdir / resolve follow it) changed when
    its target did, and a listing changed when an entry was created or removed in it: r665, 2026-10-27 — the suite relinked
    build/mips/omng.full (libubus.a had changed) and the rows reading an applet's <applet>.full -> omng.full link, and the one listing
    build/mips/vi_host, read "changed while the suite ran (written by nothing it traced)" on two blesses running"""
    if p in written:
        return True
    if kind in ("lstat", "lookupl", "link"):
        return False                     # the link itself, not its target
    real = os.path.realpath(p)
    if real in written:
        return True
    return kind == "listdir" and real in written_dirs


def mid_run(kind, p, t0):
    """did the input at p change while the suite ran? A symlink observed WITHOUT following it (lstat / readlink / a nofollow
    lookup) is judged by its own times only — following it (bvj's _changed_since) reads the target's: the image's etc/mtab ->
    /proc/mounts read as 'changed' on every run"""
    import bvj_cache
    if kind == "recipe":
        return False                     # judged against its value before the run (do_run's recipe_before)
    if kind in ("lookup", "lookupl"):
        # a lookup's fingerprint IS its outcome (errno / type), taken after the run: bvj's mid-run test looks at the nearest existing
        # ancestor's times instead, and a busy directory moves them (git writes .git/index.lock — the stamp tool's own `git status`
        # tripped every git-reading row: ".git/commondir changed")
        return False
    if kind in ("lstat", "lookupl", "link") and os.path.islink(p):
        return bvj_cache._changed_lstat(p, t0 - bvj_cache.MARGIN_S)
    if not bvj_cache.changed_mid_run(kind, p, t0):
        return False
    # (r662) a REGULAR file whose ctime moved but whose mtime did not was linked or re-owned, not rewritten: the image boxes
    # hard-link the staging rootfs into their copies, and every new link moves the source inode's ctime — 13 rows read "an input
    # changed while the suite ran" for a rootfs file nothing wrote. Content and mode are the stamp's own fingerprint (same()).
    try:
        st_ = os.stat(p) if kind not in ("lstat", "lookupl", "link") else os.lstat(p)
    except OSError:
        return True
    import stat as stat_mod
    if stat_mod.S_ISREG(st_.st_mode) and st_.st_mtime < t0 - bvj_cache.MARGIN_S:
        return False
    return True


def same(kind, stored, now):
    """is the stored fingerprint the current one? A regular file's stat fingerprint ("reg:size:mtime:ctime:mode") and a system
    file's ("sys:size:mtime:ctime:ino:mode") are compared WITHOUT ctime / inode (r662: a box's hard link moved the staging rootfs's
    ctimes, so every row reading it went stale right after its stamp); everything else byte for byte"""
    if stored == now:
        return True
    if not (isinstance(stored, str) and isinstance(now, str)):
        return False
    a, b = stored.split(":"), now.split(":")
    if a[0] == b[0] == "reg" and len(a) == len(b) == 5:
        return a[1:3] + a[4:] == b[1:3] + b[4:]
    if a[0] == b[0] == "sys" and len(a) == len(b) == 6:
        return a[1:3] + a[5:] == b[1:3] + b[5:]
    return False


SCRATCH_LISTING = "omci-utils-ng/build/scratch"
# the shared build OUTPUT dirs: rows build into them concurrently through make (2026-10-26, r664's blesses: every full run left
# test-rules-replay-mutants unstamped — "listdir build/mips changed while the suite ran"); every file a row READS there stays an
# input by its content, only the directory's listing is not
SHARED_LISTINGS = (SCRATCH_LISTING, "omci-utils-ng/build/mips", "omci-utils-ng/build/host")


def ignored_listing(kind, p):
    """the LISTING of the shared test work area (every row makes and removes its own dirs there) or of a shared build output dir
    (rows build into it concurrently): no verdict depends on it — the files read there are inputs by their content"""
    return kind == "listdir" and p.rstrip("/") in tuple(os.path.join(TOP, x) for x in SHARED_LISTINGS)


HOST_GUARD_STUBBED = {"/usr/bin/systemctl", "/usr/bin/loginctl", "/usr/bin/busctl", "/usr/bin/dbus-send", "/usr/bin/gdbus",
                      "/run/dbus/system_bus_socket", "/sbin/reboot", "/sbin/poweroff", "/sbin/halt", "/sbin/shutdown",
                      "/usr/sbin/reboot", "/usr/sbin/poweroff", "/usr/sbin/halt", "/usr/sbin/shutdown", "/bin/systemctl"}


# every test's work directory under build/scratch is the run's own (made, filled and read by the row — much of it by processes
# inside an image box, whose writes the tracer cannot see); only the PINNED reference builds there are inputs (a commit's tree,
# built by a recipe whose text is itself an input)
_RUN_SCOPED = {}


def run_scoped(p):
    """under THIS repository's omci-utils-ng/build/scratch (anchored at TOP: the selftest's own tree lives inside scratch)"""
    rx = _RUN_SCOPED.get(TOP)
    if rx is None:
        rx = _RUN_SCOPED[TOP] = re.compile(re.escape(TOP) + r"/omci-utils-ng/build/scratch/(?!(n2ref|lhref|rtlast)(/|$))")
    return rx.match(p) is not None


def ignored_input(p, extra):
    if p.startswith(("/proc/", "/sys/", "/dev/", "/run/", "/tmp/", "/var/tmp/")) or p in ("/proc", "/sys", "/dev", "/run", "/tmp"):
        return True
    if "/__pycache__" in p or p.endswith(".pyc"):
        return True
    if "/.git/objects/" in p or p.endswith("/.git/objects"):
        return True      # content-addressed and append-only: a rev a row names is read through refs / HEAD, which stay inputs
    home = os.path.expanduser("~")
    if p.startswith((home + "/.cache/", home + "/.config/chromium", home + "/.config/dconf/", home + "/.pki/", home + "/snap/")):
        return True
    # port_scoping/scripts/host_guard.sh binds a logging stub over these inside the guard (reboot / poweroff / halt / shutdown are
    # links to systemctl on this host): a row run in the guard saw the stub, the check outside sees the real file (r662: "stat
    # /sbin/reboot changed" on every check). And an unpacked image's etc/mtab is a link into /proc/mounts.
    if p in HOST_GUARD_STUBBED or p.endswith("/etc/mtab"):
        return True
    # run-scoped scratch, not inputs (r662): every work directory under build/scratch but the pinned references (RUN_SCOPED) —
    # status_json.<pid> (a new pid every run), a pinned commit's ref_src/<rev>/ extraction, each sandbox's own tree
    if run_scoped(p):
        return True
    return any(p == x or p.startswith(x.rstrip("/") + "/") for x in extra)


def trace_inputs(tdir, written, broken):
    """every line trace under tdir (suite_profile's <target>/<line>/tr.<pid>) -> [(kind, path)]; `written` collects every path
    the traced processes created or wrote; a trace that cannot be parsed adds its reason to `broken`"""
    out = []
    for line in sorted(glob.glob(os.path.join(tdir, "*"))):
        ins, msg, _n = line_inputs(tdir, line, written, broken)
        out += ins
        if msg:
            print(msg)
    return out


def line_inputs(tdir, line, written, broken):
    """one recipe line's trace dir (<tdir>/<line>/tr.<pid>…) -> (its inputs [(kind, path)], the box-internal note or None, the number of
    trace files read); `written` and `broken` as trace_inputs'"""
    import bvj_cache
    files = glob.glob(os.path.join(line, "tr.*"))
    if not files:
        broken.append("no trace files in %s" % os.path.relpath(line, os.path.dirname(tdir)))
        return [], None, 0
    try:
        cwd = open(os.path.join(line, "cwd")).read().strip()
        boxed = []
        ins, _why = bvj_cache.analyse(bvj_cache.parse_trace(files), cwd, written=written, boxed=boxed)
        if boxed:
            # W932: a process inside tools/image_box.py runs under pivot_root, so strace names neither its directory fds nor its
            # cwd; what such a process reads is the box's copy, made by the row's own (traced) process outside the box from the
            # sources and the rootfs it copied in — those reads ARE recorded. The unresolvable events are skipped and counted.
            return ins, ("suite_stamp: %s: %d box-internal event(s) the tracer could not name, skipped (first: %s)"
                         % (os.path.relpath(line, os.path.dirname(tdir)), len(boxed), boxed[0][:80])), len(files)
        return ins, None, len(files)
    except (bvj_cache.Broken, OSError, IndexError, ValueError, AssertionError) as e:
        broken.append("unparsable trace (%s)" % str(e)[:120])
        return [], None, len(files)


# ---------------------------------------------------------------------------------------------- the parse pool (W1143)
PARSE_MB = 512          # one parse worker's RAM budget (W1143: a line trace's parse peaked at 17-31 MB on behaviour rows, 165 MB and 310 MB on
                        # the 1.7 GB and 3.1 GB single-line mutants rows;
                        # a worker the low-memory reaper kills anyway is retried alone, parse_traces)
PARSE_RESERVE_MB = 3072  # MemAvailable kept for the desktop and the stamping process itself, as bv_jobs.sh keeps


def parse_jobs(units):
    """how many parse workers: $SUITE_STAMP_PARSE_JOBS when set (1 = the serial parse, in this process), else min(16, the CPUs
    this process may run on, (MemAvailable − PARSE_RESERVE_MB) / PARSE_MB, the number of units) — bv_jobs.sh's CPU and RAM rule"""
    env = os.environ.get("SUITE_STAMP_PARSE_JOBS", "")
    if env.isdigit() and int(env) > 0:
        return max(1, min(int(env), units))
    try:
        cpus = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cpus = os.cpu_count() or 1
    try:
        avail = [int(l.split()[1]) // 1024 for l in open("/proc/meminfo") if l.startswith("MemAvailable:")][0]
    except (OSError, IndexError, ValueError):
        avail = 0
    return max(1, min(16, cpus, (avail - PARSE_RESERVE_MB) // PARSE_MB, units))


TRACE_RETRY_ROOT = "/dev/shm"   # tmpfs: where a row that failed traced and passed untraced is traced once more (W1143 + W1144)
RETRY_MAX_MB = 2048             # never more than this in RAM for the retry, whatever is free


def _tree_size(d):
    n = 0
    for root, _dirs, files in os.walk(d):
        for f in files:
            try:
                n += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return n


def retry_fits(need):
    """-> (True, "") when a retry trace of about `need` bytes (its first trace's size) may live in RAM: twice it under RETRY_MAX_MB,
    under the tmpfs's free space and under MemAvailable less PARSE_RESERVE_MB; else (False, why). The bulk of a suite's traces does
    not fit (r678: 5-7 GB per mutants run on a 22 GB machine with 7-10 GB available; W1143's 2-row mutants sample alone wrote 4.8 GB)"""
    if not os.path.isdir(TRACE_RETRY_ROOT):
        return False, "no %s" % TRACE_RETRY_ROOT
    try:
        avail = [int(l.split()[1]) * 1024 for l in open("/proc/meminfo") if l.startswith("MemAvailable:")][0]
        free = shutil.disk_usage(TRACE_RETRY_ROOT).free
    except (OSError, IndexError, ValueError) as e:
        return False, "RAM not measurable (%s)" % e
    want = 2 * max(need, 1 << 20)
    limit = min(RETRY_MAX_MB << 20, free, avail - (PARSE_RESERVE_MB << 20))
    if want > limit:
        return False, "their first trace was %.0f MB; twice that exceeds the RAM bound (%.0f MB: %d MB cap, %s free %.0f MB, " \
                      "MemAvailable − %d MB = %.0f MB)" % (need / 1e6, limit / 1e6, RETRY_MAX_MB, TRACE_RETRY_ROOT, free / 1e6,
                                                         PARSE_RESERVE_MB, (avail - (PARSE_RESERVE_MB << 20)) / 1e6)
    return True, ""


def _unit_size(line):
    try:
        with os.scandir(line) as it:
            return sum(e.stat(follow_symlinks=False).st_size for e in it)
    except OSError:
        return 0


def _parse_unit(tdir, t, line):
    """a pool worker: parse one line trace -> (t, line, inputs, written, broken, note, trace files read). The PARENT deletes the
    trace once it holds the result: a worker killed after its parse (the pool terminates every worker when one dies) loses no trace"""
    written, broken = set(), []
    ins, msg, n = line_inputs(os.path.join(tdir, t), line, written, broken)
    return t, line, ins, written, broken, msg, n


def _pool_unit(tdir, t, line):
    """what a worker runs: _parse_unit looked up in the worker's (forked) module, so a selftest mutant of it reaches the pool"""
    return globals()["_parse_unit"](tdir, t, line)


def parse_traces(tdir, jobs=None):
    """every target's traces under tdir, each read ONCE and deleted as soon as it is read -> ({target: (inputs, broken)}, written,
    {target: trace files read}, jobs, trace bytes, units). The units are the recipe lines (<target>/<line>), largest first, over `jobs` worker
    processes (parse_jobs): r678's mutants stamping parsed 5-7 GB of traces on ONE core for over an hour with the machine idle.
    The result is the serial parse's, exactly: a target's inputs are its lines' in sorted line order, `broken` likewise, `written`
    the union, the box notes printed in that order. A unit whose worker died (the low-memory reaper, a crash) is BROKEN for its
    target — a trace is never dropped silently: its row is not stamped and runs again."""
    targets = sorted(os.listdir(tdir)) if os.path.isdir(tdir) else []
    units = [(t, line) for t in targets for line in sorted(glob.glob(os.path.join(tdir, t, "*")))]
    jobs = jobs or parse_jobs(len(units))
    size = {u: _unit_size(u[1]) for u in units}
    got, written = {}, set()
    if jobs <= 1:
        for t, line in units:
            got[(t, line)] = _parse_unit(tdir, t, line)
            shutil.rmtree(line, ignore_errors=True)
    else:
        import concurrent.futures, multiprocessing
        ctx = multiprocessing.get_context("fork")
        todo, why = sorted(units, key=lambda u: -size[u]), {}
        # a worker that DIES (the low-memory reaper, a crash) breaks the whole pool: every unit not finished then fails with it. So
        # the failed units go round again — once more in a pool, then each ALONE in its own worker, so only the unit that kills its
        # worker ends BROKEN (its target's rows are not stamped) and the others are parsed
        for attempt in (1, 2, 3):
            if not todo:
                break
            fail = []
            for batch in ([todo] if attempt < 3 else [[u] for u in todo]):
                with concurrent.futures.ProcessPoolExecutor(max_workers=min(jobs, len(batch)), mp_context=ctx) as ex:
                    fut = {ex.submit(_pool_unit, tdir, t, line): (t, line) for t, line in batch}
                    for f in concurrent.futures.as_completed(fut):
                        try:
                            got[fut[f]] = f.result()
                            shutil.rmtree(fut[f][1], ignore_errors=True)      # read: deleted now, by the parent
                        except Exception as e:  # BrokenProcessPool, MemoryError, a pickling failure: the unit was not parsed
                            fail.append(fut[f])
                            why[fut[f]] = "%s: %s" % (e.__class__.__name__, str(e)[:80])
            todo = sorted(fail, key=lambda u: -size[u])
        for t, line in todo:
            got[(t, line)] = (t, line, [], set(), ["trace parse worker failed on %s (%s)" % (os.path.relpath(line, tdir),
                                                                                          why[(t, line)])], None, 0)
    parsed, ntr, of = {}, {}, {}
    for u in units:
        of.setdefault(u[0], []).append(u)
    for t in targets:
        ins, broken = [], []
        for u in of.get(t, ()):
            r = got.get(u)
            if r is None:
                broken.append("trace of %s was not parsed" % os.path.relpath(u[1], tdir))
                continue
            ins += r[2]
            written |= r[3]
            broken += r[4]
            if r[5]:
                print(r[5])
            ntr[t] = ntr.get(t, 0) + r[6]
        # first occurrences only, in order: a target's lines read the same files over and over (a compile target's 372 lines), and
        # every row's inputs are deduplicated the same way after the concatenation — the same list, first occurrence first
        parsed[t] = (list(dict.fromkeys(ins)), broken)
        shutil.rmtree(os.path.join(tdir, t), ignore_errors=True)
    return parsed, written, ntr, jobs, sum(size.values()), len(units)


def esc(t):
    return t.replace("/", "__")


def write_stamp(suite, name, cmd, inputs, wall, store):
    d = store_dir(suite, store)
    os.makedirs(d, exist_ok=True)
    p = row_path(suite, name, cmd, store)
    rec = {"suite": suite, "row": name, "cmd": cmd, "stamped": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "t": time.time(),
           "head": _git("rev-parse", "--short=12", "HEAD")[1], "wall": round(wall, 1), "inputs": inputs}
    tmp = p + ".tmp.%d" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, p)


# ---------------------------------------------------------------------------------------------- the recorded waiver (W1048)
class Refused(Exception):
    pass


def waiver():
    """-> ({suite: [row, ...]}, why) from $SUITE_WAIVE / $SUITE_WAIVE_WHY — ({}, "") when SUITE_WAIVE is unset or empty; raises
    Refused for a waive without a why, an entry that is not suite:row, an unknown suite"""
    raw = os.environ.get("SUITE_WAIVE", "").strip()
    why = " ".join(os.environ.get("SUITE_WAIVE_WHY", "").split())
    if not raw:
        return {}, ""
    if not why:
        raise Refused("SUITE_WAIVE=%s is set but SUITE_WAIVE_WHY is empty: a waiver must say why (the user's word, the host-load "
                      "failure)" % raw)
    out = {}
    for e in raw.split(","):
        e = e.strip()
        if not e:
            continue
        s, sep, r = e.partition(":")
        s, r = s.strip(), r.strip()
        if not sep or not s or not r:
            raise Refused("SUITE_WAIVE entry '%s' is not suite:row" % e)
        if s not in SUITES:
            raise Refused("SUITE_WAIVE entry '%s': there is no suite '%s' (suites: %s)" % (e, s, ", ".join(sorted(SUITES))))
        if r not in out.setdefault(s, []):
            out[s].append(r)
    if not out:
        raise Refused("SUITE_WAIVE=%s names no row" % raw)
    return out, why


def apply_waiver(suite, rows):
    """-> (rows without the waived ones, [waived names], why); raises Refused (waiver()'s, or a waived row that is not a row of
    this suite)"""
    w, why = waiver()
    names = w.get(suite, [])
    have = {n for n, _ in rows}
    unknown = [r for r in names if r not in have]
    if unknown:
        raise Refused("SUITE_WAIVE names %s, not a row of the %s suite (see: suite_stamp.py --suite %s rows)"
                      % (", ".join("%s:%s" % (suite, r) for r in unknown), suite, suite))
    return [x for x in rows if x[0] not in names], names, why


def waived_lines(suite, names, why):
    return ["WAIVED %s:%s — %s" % (suite, n, why) for n in names]


def waived_tail(names, why):
    return ("; %d row(s) WAIVED, not run, not stamped: %s (%s)" % (len(names), ", ".join(names), why)) if names else ""


def do_waived(manifest=None):
    """`waived`: the waiver validated against EVERY suite it names -> `waived=<suite:row,...> why=<text>` (the manifest's line);
    with a manifest path, that file's waived= line is replaced by it (removed when no waiver is in force)"""
    try:
        w, why = waiver()
        for suite in sorted(w):
            rows = suite_rows(suite)
            if rows is None:
                print("suite_stamp: %s BROKEN PROBE: its rows cannot be read" % suite)
                return 2
            apply_waiver(suite, rows)
    except Refused as e:
        print("suite_stamp: WAIVER REFUSED — %s; nothing ran" % e)
        return 3
    line = ("waived=%s why=%s" % (",".join("%s:%s" % (s, r) for s in sorted(w) for r in w[s]), why)) if w else ""
    for suite in sorted(w):
        print("\n".join(waived_lines(suite, w[suite], why)), file=sys.stderr)
    if line:
        print(line)
    if manifest:
        try:
            keep = [l for l in open(manifest).read().splitlines() if not l.startswith("waived=")]
        except OSError as e:
            print("suite_stamp: waived --manifest %s: %s" % (manifest, e), file=sys.stderr)
            return 2
        tmp = manifest + ".tmp.%d" % os.getpid()
        with open(tmp, "w") as f:
            f.write("".join(l + "\n" for l in keep + ([line] if line else [])))
        os.replace(tmp, manifest)
    return 0


def do_check(suite, explain=False, store=None, quiet=False):
    try:
        waiver()
    except Refused as e:
        print("suite_stamp: WAIVER REFUSED — %s; nothing ran" % e)
        return 3, None
    dirty = dirty_paths(suite)
    if dirty and not store and not os.environ.get("SUITE_STAMP_STORE"):
        print("suite_stamp: %s DIRTY — uncommitted change(s) in a keyed tree, so a run here says nothing about the commit: " % suite
              + "; ".join(dirty[:5]) + (" …" if len(dirty) > 5 else ""))
        return 3, None
    rows = suite_rows(suite)
    if rows is None:
        print("suite_stamp: %s BROKEN PROBE: its rows cannot be read" % suite)
        return 2, None
    try:
        rows, waived, why = apply_waiver(suite, rows)
    except Refused as e:
        print("suite_stamp: WAIVER REFUSED — %s; nothing ran" % e)
        return 3, None
    if not quiet:
        for l in waived_lines(suite, waived, why):
            print(l)
    fp = Fp()
    miss, newest = [], ""
    for n, c in rows:
        ok, x = row_state(suite, n, c, fp, store)
        if ok:
            newest = max(newest, x.get("stamped", ""))
        else:
            miss.append((n, c, x))
        if explain:
            print("  %-4s %-44s %s" % ("ok" if ok else "MISS", n, ("stamped %s" % x.get("stamped")) if ok else x))
    if not quiet:
        if miss:
            print("suite_stamp: %s has %d of %d row(s) without a passing run for their current inputs: %s%s" % (
                suite, len(miss), len(rows), "; ".join("%s (%s)" % (n, w) for n, _, w in miss[:6]) + (" …" if len(miss) > 6 else ""),
                waived_tail(waived, why)))
        else:
            print("suite_stamp: %s PASSED for these inputs — all %d row(s) stamped (newest %s)%s" % (suite, len(rows), newest,
                                                                                                    waived_tail(waived, why)))
    return (1 if miss else 0), (rows, miss, waived, why)


def run_rows(suite, todo, out, traced=True):
    """run `todo` [(name, cmd)] through suite_profile.py (traced into <out>/trace) -> {name: rc}; wall per name in <out>"""
    sp = SUITES[suite]
    import bvj_cache
    env = dict(os.environ, SUITE_STARVED_LOG=os.path.join(out, "starved.log"))
    if traced:
        env.update(SUITE_TRACE_DIR=os.path.join(out, "trace"), SUITE_TRACE_SYSCALLS=bvj_cache.MODELLED + "," + bvj_cache.UNMODELLED)
        # LeakSanitizer refuses to run under ptrace ("does not work under ptrace") and aborts the sanitised host helpers: the TRACED
        # run (it records inputs) keeps ASan but not leak detection; a row whose trace loaded libasan gets its verdict from an
        # untraced run with leak detection on (do_run), so no leak can be stamped as a pass
        env["ASAN_OPTIONS"] = (env.get("ASAN_OPTIONS", "") + ":detect_leaks=0").lstrip(":")
    else:
        env.pop("SUITE_TRACE_DIR", None)
    prof = os.path.join(PS, "suite_profile.py")
    if sp["kind"] == "cmds":
        lst = os.path.join(out, "list.tsv")
        with open(lst, "w") as f:
            f.write("".join("%s\t%s\n" % r for r in todo))
        argv = [sys.executable, prof, "cmds", "--list", lst, "-j", str(sp["jobs"]), "--out", out]
        subprocess.call(argv, cwd=TOP, env=env)
        rcs = {}
        for l in open(os.path.join(out, "records.tsv"), errors="replace"):
            f = l.rstrip("\n").split("\t")
            if len(f) > 3:
                rcs[f[0]] = int(f[3] or 0)
        return {n: rcs.get(n, 127) for n, _ in todo}
    argv = [sys.executable, prof, "make", "--dir", os.path.join(TOP, sp["dir"]), "--out", out, "-k", "--"] + [g for _, g in todo]
    print("suite_stamp: %s" % " ".join(shlex.quote(x) for x in argv), flush=True)
    subprocess.call(argv, cwd=TOP, env=env)
    txt = open(os.path.join(out, "make.log"), errors="replace").read()
    sys.stdout.write(txt[-20000:] if len(txt) > 20000 else txt)
    failed = {}
    for m in re.finditer(r"^make(?:\[\d+\])?: \*\*\* \[(.+?)\] Error (\d+)\s*$", txt, re.M):
        failed[m.group(1).split(": ")[-1]] = int(m.group(2))
    for m in re.finditer(r"^make(?:\[\d+\])?: Target '?`?([^'`]+)'? not remade because of errors", txt, re.M):
        failed.setdefault(m.group(1), 2)
    db = make_db(os.path.join(TOP, sp["dir"]))
    deps = db[0] if db else {}
    res = {}
    for n, g in todo:
        bad = [failed[t] for t in closure(deps, [g]) if t in failed]
        res[n] = (bad[0] if bad else 0) if deps else (failed.get(g, 0))
    return res


def _proc_start(pid):
    """a process's start time in clock ticks since boot (/proc/<pid>/stat field 22) — with the pid, its identity; None when gone"""
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError, ValueError):
        return None


def own_trace(out):
    """mark a run's work dir with its owner (pid + start time), so a later run can tell a dead run's traces from a live one's"""
    start = _proc_start(os.getpid())
    if start is not None:            # no identity, no owner file: such a dir is never pruned
        with open(os.path.join(out, "owner"), "w") as f:
            f.write("%d %s\n" % (os.getpid(), start))


def prune_stale_traces(tmp=None):
    """delete the trace/ dir of every earlier run whose owner is gone (W1052: a run killed before its stamps — the low-memory
    reaper, a SIGKILL — left 17-22 GB per mutants run in /tmp, four of them at once); its logs stay. A work dir without an owner
    file (written before W1052) is never touched: nothing says its run is over. A dead run's RAM retry dir (TRACE_RETRY_ROOT,
    W1143) goes whole -> [deleted trace dirs]"""
    gone = []
    ram = [] if tmp else glob.glob(os.path.join(TRACE_RETRY_ROOT, "suite_*.retry.*"))
    for d in glob.glob(os.path.join(tmp or tempfile.gettempdir(), "suite_*.*")) + ram:
        tr, own = (d if d in ram else os.path.join(d, "trace")), os.path.join(d, "owner")
        try:
            pid, start = open(own).read().split()
            pid = int(pid)
        except (OSError, ValueError):
            continue
        if os.path.isdir(tr) and _proc_start(pid) != start:
            shutil.rmtree(tr, ignore_errors=True)
            gone.append(tr)
            print("suite_stamp: deleted the traces of a run that ended without its stamps (pid %d): %s" % (pid, tr), flush=True)
    return gone


def do_run(suite, run_all=False, store=None):
    rc0, x = do_check(suite, store=store, quiet=True)
    if rc0 in (2, 3):
        do_check(suite, store=store)
        return rc0
    rows, miss, waived, why = x
    for l in waived_lines(suite, waived, why):
        print(l, flush=True)
    todo = [(n, c) for n, c in rows] if run_all else [(n, c) for n, c, _ in miss]
    if not todo:
        print("suite_stamp: %s PASSED for these inputs — all %d row(s) stamped, nothing to run%s" % (suite, len(rows),
                                                                                                    waived_tail(waived, why)))
        return 0
    print("suite_stamp: %s — %d of %d row(s) to run (%s)" % (suite, len(todo), len(rows), "all" if run_all else "inputs changed"), flush=True)
    prune_stale_traces()
    out = tempfile.mkdtemp(prefix="suite_%s." % suite)
    own_trace(out)
    retry_dir = None              # the RAM trace of the traced-failed rows' second run (W1143), if any
    try:
        t0 = time.time()
        # a make goal's expanded recipes before the run: one that differs after it (a makefile edited meanwhile) is not stamped
        recipe_before = ({c: recipe_fp("%s::%s" % (os.path.join(TOP, SUITES[suite]["dir"]), c)) for _, c in todo}
                         if SUITES[suite]["kind"] == "make" else {})
        # the tree's version-control index(es) by their entries before the run: a `git status` anyone runs meanwhile rewrites the stat
        # cache and moves the file's times, which alone is not "an input changed while the suite ran" (W1143; judge() below)
        index_before = {p: git_index_fp(p) for p in index_paths()}
        res = run_rows(suite, todo, out)
        # a row that fails UNDER TRACING is re-run untraced: that run is its verdict (tracing never manufactures a result)
        failed = [(n, c) for n, c in todo if res[n] != 0]
        only_traced = set()
        if failed:
            out2 = tempfile.mkdtemp(prefix="suite_%s.untraced." % suite)
            res2 = run_rows(suite, failed, out2, traced=False)
            for n, _ in failed:
                if res2[n] == 0:
                    only_traced.add(n)
                res[n] = res2[n]
            if all(res2[n] == 0 for n, _ in failed):
                shutil.rmtree(out2, ignore_errors=True)     # kept (its logs) only when a row also fails untraced
        sp = SUITES[suite]
        db = make_db(os.path.join(TOP, sp["dir"])) if sp["kind"] == "make" else None
        tdir = os.path.join(out, "trace")
        # rows whose traced run loaded a sanitiser runtime ran with leak detection OFF: their verdict is an untraced run with it on
        t_san = time.time()
        asan, san_of = [], {}

        def sanitised(t):
            # one scan per target (W1143: a target in many goals' closures — the 372-line compile targets of the mutants suite — was
            # grepped again for every goal that did not short-circuit on an earlier one)
            if t not in san_of:
                san_of[t] = subprocess.run(["grep", "-rlqE", r"lib[almt]san\.so", os.path.join(tdir, esc(t))],
                                           capture_output=True).returncode == 0
            return san_of[t]
        for n, c in todo:
            if res[n] != 0 or n in only_traced:
                continue
            names = [n] if sp["kind"] == "cmds" else [t for t in closure(db[0], [c]) if os.path.isdir(os.path.join(tdir, esc(t)))]
            if any(sanitised(t) for t in names):
                asan.append((n, c))
        t_san = time.time() - t_san
        if asan:
            print("suite_stamp: %d row(s) ran a sanitised program (leak detection is off under strace): their verdict is an untraced run"
                  % len(asan), flush=True)
            out3 = tempfile.mkdtemp(prefix="suite_%s.lsan." % suite)
            res3 = run_rows(suite, asan, out3, traced=False)
            for n, _ in asan:
                res[n] = res3[n]
            if all(res3[n] == 0 for n, _ in asan):
                shutil.rmtree(out3, ignore_errors=True)
        # W1143 + W1144: a row that failed TRACED and passed untraced is, for the timing rows, strace blocking on its own writes to a
        # disk trace under fsync load (W1144: lv_latency failed 3/3 with the trace on ext4, passed 3/3 on tmpfs). Such rows get ONE
        # more traced run with the trace in RAM (TRACE_RETRY_ROOT), when their first trace's size fits the RAM bound; a pass there
        # is stamped from THAT trace (merged with the first one's — more inputs, never fewer). The bulk of a run's traces stays on
        # disk: a mutants run writes 5-20 GB, more than this machine's RAM (retry_fits). Their verdict is already the untraced run
        # (leak detection on), so they skip the sanitiser re-run above.
        retried = set()
        if only_traced:
            rows_ = [(n, c) for n, c in todo if n in only_traced]
            need = sum(_tree_size(os.path.join(tdir, esc(t))) for t in sorted({t for n, c in rows_ for t in (
                [n] if sp["kind"] == "cmds" else closure(db[0], [c]))}))
            ok, why_not = retry_fits(need)
            if ok:
                print("suite_stamp: %d row(s) failed traced and passed untraced: one more traced run with the trace in RAM (%s, %.0f MB "
                      "expected): %s" % (len(rows_), TRACE_RETRY_ROOT, need / 1e6, ", ".join(n for n, _ in rows_)), flush=True)
                retry_dir = tempfile.mkdtemp(prefix="suite_%s.retry." % suite, dir=TRACE_RETRY_ROOT)
                own_trace(retry_dir)
                res4 = run_rows(suite, rows_, retry_dir)
                for n, _ in rows_:
                    if res4[n] == 0:
                        retried.add(n)
                only_traced -= retried
            else:
                print("suite_stamp: %d row(s) failed traced and passed untraced, not re-run in RAM: %s" % (len(rows_), why_not),
                      flush=True)
        # every path ANY traced process of this run created or wrote (failed rows included) — the suite's own work, never an
        # input that "changed while the suite ran"; analysed once, before any row's inputs are judged. Each target's traces are read
        # ONCE (W1052: a target in many goals' closures was re-parsed per goal) and deleted as soon as they are read — tens of GB on a
        # mutants run; what a row's stamp needs (its inputs, the parse failures) is kept per target. W1143: in a pool of workers,
        # one recipe line per unit (parse_traces) — the run's rows are over, the machine is otherwise idle
        t_parse = time.time()
        parsed, written, _ntr, pjobs, pbytes, punits = parse_traces(tdir)
        if retry_dir:
            rp, rw, _n, _j, rb, ru = parse_traces(os.path.join(retry_dir, "trace"))
            for t, (ins_, br_) in rp.items():
                a_ins, a_br = parsed.get(t, ([], []))
                parsed[t] = (list(dict.fromkeys(a_ins + ins_)), a_br + br_)
            written |= rw
            pbytes, punits = pbytes + rb, punits + ru
            shutil.rmtree(retry_dir, ignore_errors=True)
        t_parse = time.time() - t_parse
        t_judge = time.time()

        def row_inputs(n, c):
            """-> (the row's observed inputs, its parse failures) — built when the row is judged, never all rows at once (a mutants
            goal's list held every compile line's inputs: W1143)"""
            broken = []
            if sp["kind"] == "cmds":
                got, b = parsed.get(esc(n), ([], []))
                ins = list(got)
                broken += b
            else:
                deps, phony, recipe, mfl = db
                cl = closure(deps, [c])
                ins = []
                for t in sorted(cl):
                    if esc(t) in parsed:
                        got, b = parsed[esc(t)]
                        ins += got
                        broken += b
                    if t not in phony:
                        p = t if t.startswith("/") else os.path.join(TOP, sp["dir"], t)
                        if os.path.isfile(p):
                            ins.append(("file", os.path.normpath(p)))
                ins.append(("recipe", "%s::%s" % (os.path.join(TOP, sp["dir"]), c)))
            return ins, broken
        extra = [out, os.path.dirname(store_dir(suite, store))]
        written_dirs = {os.path.dirname(w) for w in written}
        fp = Fp()
        stamped, unstamped = [], []
        dirty = dirty_paths(suite)
        # W1143: what is decided about one (kind, path) — not an input / changed mid-run / its fingerprint — and its in-box names do
        # not depend on the row, and the goals of a make suite share most of their closure (every mutants goal holds the same
        # compile targets' inputs): each is decided once, for every row that lists it
        expanded, judged = {}, {}

        def expand(ins):
            out_ = []
            for x in ins:
                r = expanded.get(x)
                if r is None:
                    r = expanded[x] = expand_inputs([x])
                out_ += r
            return out_

        def judge(kind, p):
            r = judged.get((kind, p))
            if r is None:
                if ignored_input(p, extra) or own_work(kind, p, written, written_dirs) or ignored_listing(kind, p):
                    r = ("skip",)
                elif mid_run(kind, p, t0) and not (index_before.get(p) is not None and fp(kind, p) == index_before[p]):
                    r = ("mid",)
                else:
                    r = ("fp", fp(kind, p))
                judged[(kind, p)] = r
            return r
        for n, c in todo:
            if res[n] != 0:
                continue
            if n in only_traced:
                unstamped.append((n, "the traced run failed and the untraced re-run passed (an input changed in between, or tracing "
                                     "interfered — the row runs again next time)%s" % (
                                         "; the traced run with the trace in RAM failed too" if retry_dir else "")))
                continue
            ins_n, broken_n = row_inputs(n, c)
            if broken_n:
                unstamped.append((n, broken_n[0]))
                continue
            if dirty and not store and not os.environ.get("SUITE_STAMP_STORE"):
                unstamped.append((n, "the tree became DIRTY during the run"))
                continue
            inputs, nwhy = [], None  # not `why`: that is the waiver's reason, printed below (W1052)
            for kind, p in dict.fromkeys(expand(ins_n)):
                j = judge(kind, p)
                if j[0] == "skip":
                    continue
                if j[0] == "mid":
                    nwhy = "an input changed while the suite ran (written by nothing it traced): %s %s" % (kind, p)
                    break
                f = j[1]
                if kind == "recipe" and f != recipe_before.get(c):
                    nwhy = "its recipes changed while the suite ran (a makefile was edited)"
                    break
                if f is None and (not p.startswith(TOP + "/") or any(p.startswith(r + "/") for r in box_roots())):
                    continue      # an in-box name with no host meaning (readlink of a path that is a link only inside the box)
                if f is None:
                    nwhy = "cannot fingerprint %s %s" % (kind, p)
                    break
                inputs.append([kind, p, f])
            if nwhy:
                unstamped.append((n, nwhy))
                continue
            write_stamp(suite, n, c, inputs, 0.0, store)
            stamped.append((n, len(inputs)))
        t_judge = time.time() - t_judge
        shutil.rmtree(tdir, ignore_errors=True)      # the traces (GBs on a full suite) are read; a failure keeps only the row logs
        print("suite_stamp: stamping %.0f s — sanitiser scan %.0f s, trace parse %.0f s (%d line trace(s), %.1f GB, %d worker(s)), "
              "inputs judged and fingerprinted %.0f s (%d distinct)" % (t_san + t_parse + t_judge, t_san, t_parse, punits, pbytes / 1e9,
                                                                       pjobs, t_judge, len(judged)), flush=True)
        bad = [(n, res[n]) for n, _ in todo if res[n] != 0]
        for n, w in unstamped:
            print("suite_stamp: NOT STAMPED %s — %s" % (n, w))
        print("suite_stamp: %s — %d row(s) unchanged (not run), %d run: %d passed and stamped (%s inputs), %d passed not stamped, %d failed%s%s"
              % (suite, len(rows) - len(todo), len(todo), len(stamped), sum(k for _, k in stamped), len(unstamped), len(bad),
                 (": " + ", ".join("%s rc %d" % x for x in bad)) if bad else "", waived_tail(waived, why)))
        if bad:
            if all(r == RC_STARVED for _, r in bad):
                print("suite_stamp: the %s suite did NOT PASS and did NOT FAIL (rc 8): %d row(s) BROKEN PROBE, host starved (rc %d) — "
                      "no FAIL; those rows are not stamped — re-run on a quieter host (per-row lines: %s)" % (
                          suite, len(bad), RC_STARVED, os.path.join(out, "starved.log")))
                return 8
            print("suite_stamp: the %s suite FAILED (per-row logs: %s/logs)" % (suite, out))
            return 5
        if only_traced:
            # a row that failed under tracing and passed untraced is not stamped and runs again next time; its traced logs are the only
            # record of WHY it failed (the r666 bless: a test-status-json failure nobody could read afterwards) — kept, traces already gone
            print("suite_stamp: the traced run's logs of %s kept: %s/logs" % (", ".join(sorted(only_traced)), out))
            return 0
        shutil.rmtree(out, ignore_errors=True)
        return 0
    finally:
        # the traces (GBs on a full suite) never outlive the run, whatever ended it — a failing row keeps its logs, not its
        # traces; a run that was KILLED cannot get here, and the next run deletes its traces (prune_stale_traces)
        shutil.rmtree(os.path.join(out, "trace"), ignore_errors=True)
        if retry_dir:
            shutil.rmtree(retry_dir, ignore_errors=True)     # in RAM: never left behind

def do_forget(suite, since, store=None):
    n = 0
    for p in glob.glob(os.path.join(store_dir(suite, store), "*.json")):
        try:
            if json.load(open(p)).get("t", 0) >= since:
                os.remove(p)
                n += 1
        except (OSError, ValueError):
            pass
    print("suite_stamp: %s — %d row stamp(s) written since %d deleted" % (suite, n, since))
    return 0


def run_lock_take(what, store):
    """W1142: a run of the REAL store holds the repo's run lock (port_scoping/scripts/run_lock.py) — the tree must not move while
    the rows read it. Inside a bless / zip (their token in the environment) nothing is taken; another run holding it -> False
    (refused, said). An experiment's own --stamps store and the selftest's SUITE_STAMP_TOP take no lock. -> fd, None or False"""
    if store or os.environ.get("SUITE_STAMP_TOP"):
        return None
    try:
        import run_lock
    except ImportError:
        return None
    try:
        fd, _tok = run_lock.acquire(what, REPO)
    except run_lock.Held as e:
        print("suite_stamp: REFUSED — %s holds the run lock; %s not started (port_scoping/scripts/run_lock.py status)" % (
            run_lock.describe(e.args[0]), what), file=sys.stderr)
        return False
    except OSError as e:
        print("suite_stamp: WARNING — the run lock cannot be taken (%s); running without it" % e, file=sys.stderr)
        return None
    return fd


def run_lock_drop(fd):
    if fd:
        import run_lock
        run_lock.release(fd, REPO)


def main(argv):
    if argv == ["--selftest"]:
        return selftest()
    if argv == ["--list"]:
        print("\n".join(sorted(SUITES)))
        return 0
    if argv[:1] == ["targets"] and argv[1:] in ([], ["--explain"]):
        return do_targets(explain=bool(argv[1:]))
    if argv == ["waived"] or (len(argv) == 3 and argv[:2] == ["waived", "--manifest"]):
        return do_waived(argv[2] if len(argv) == 3 else None)
    suite, store = "omci-utils-ng", None
    while argv[:1] in (["--suite"], ["--stamps"]) and len(argv) >= 2:
        if argv[0] == "--suite":
            suite = argv[1]
        else:
            store = os.path.abspath(argv[1])
        argv = argv[2:]
    if suite not in SUITES or not argv:
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    if argv == ["check"] or argv == ["check", "--explain"]:
        return do_check(suite, explain=len(argv) == 2, store=store)[0]
    if argv in (["run"], ["run", "--all"]):
        lk = run_lock_take("suite_stamp.py --suite %s run" % suite, store)
        if lk is False:
            return 4
        try:
            return do_run(suite, run_all=len(argv) == 2, store=store)
        finally:
            run_lock_drop(lk)
    if argv == ["rows"]:
        rows = suite_rows(suite)
        if rows is None:
            print("suite_stamp: %s BROKEN PROBE: its rows cannot be read" % suite)
            return 2
        print("\n".join("%s\t%s" % r for r in rows))
        return 0
    if len(argv) == 2 and argv[0] == "forget-since" and argv[1].isdigit():
        return do_forget(suite, int(argv[1]), store)
    print(__doc__.split("\n\n")[0], file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------------------------- selftest
def selftest():
    import io, contextlib
    global TOP
    ok = True
    saved_top, saved = TOP, {k: dict(v) for k, v in SUITES.items()}
    # not under /tmp: /tmp is not an input (ignored_input), so a fixture there would record nothing
    sd = os.path.join(REPO, "omci-utils-ng", "build", "scratch")
    os.makedirs(sd, exist_ok=True)
    d = tempfile.mkdtemp(prefix="suite_stamp_selftest.", dir=sd)
    checks = []
    saved_tmp = tempfile.tempdir
    saved_env = {k: os.environ.pop(k, None) for k in ("SUITE_WAIVE", "SUITE_WAIVE_WHY")}   # an ambient waiver biases nothing here
    G = globals()
    try:
        TOP = d
        tempfile.tempdir = d             # the runs' output dirs (kept on a FAIL) go with the fixture
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

        def w(rel, txt):
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(txt)
            time.sleep(0.3)              # a fixture written just now would read as "changed while the suite ran"
        log = os.path.join(d, "ran.log")                 # NOT under /tmp-ignored paths for the fixtures; the log is a write only
        w("omci-utils-ng/src/a.c", "v1\n")
        w("inputs/a.txt", "A1\n")
        w("inputs/b.txt", "B1\n")
        w("inputs/c.txt", "C1\n")
        w("port_scoping/suites/s.tsv", "ra\tcat inputs/a.txt >/dev/null && echo ra >> %s\n"
                                       "rb\tcat inputs/b.txt >/dev/null && echo rb >> %s\n"
                                       "rc\tcat inputs/c.txt >/dev/null && test \"$(cat inputs/c.txt)\" = C1 && echo rc >> %s\n"
          % (log, log, log))
        mk = ("XMSG := ok\nBEHAVIOUR_TESTS := test-x test-y\n.PHONY: test-x test-y print-vars test-behaviour test-mutants\n"
              "test-behaviour: $(BEHAVIOUR_TESTS)\ntest-mutants:\n"
              "build/x: src/x.c\n\tmkdir -p build && cp src/x.c build/x\n"
              "test-x: build/x\n\tgrep -q $(XMSG) build/x && echo test-x >> %s\n"
              "test-y:\n\tcat src/y.txt >/dev/null && echo test-y >> %s\n"
              "print-vars:\n\t@$(foreach v,$(VARS),printf '%%s=%%s\\n' '$(v)' '$(strip $($(v)))';)\n" % (log, log))
        w("ng/Makefile", mk)
        w("ng/src/x.c", "ok 1\n")
        w("ng/src/y.txt", "y1\n")
        with open(os.path.join(d, ".gitignore"), "w") as f:
            f.write("omci-utils-ng/build/\nng/build/\nran.log\nstore/\n")
        for c in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
            subprocess.run(["git", "-C", d] + c, check=True, capture_output=True, env=env)
        store = os.path.join(d, "store")
        SUITES["fc"] = {"kind": "cmds", "list": "port_scoping/suites/s.tsv", "jobs": 2, "dirty": ["omci-utils-ng"]}
        SUITES["fm"] = {"kind": "make", "dir": "ng", "goals": "BEHAVIOUR_TESTS", "dirty": ["omci-utils-ng"]}

        def run(*a):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = main(list(a))
            return rc, buf.getvalue()

        def ran():
            got = open(log).read().split() if os.path.exists(log) else []
            if os.path.exists(log):
                os.remove(log)
            return sorted(got)
        checks.append(("check before any stamp → 1", run("--suite", "fc", "--stamps", store, "check")[0] == 1))
        # the shared listings: build/scratch, build/mips, build/host are not inputs as LISTINGS; a file read there, another dir's
        # listing and a non-listdir access stay inputs
        checks.append(("listings: the shared build dirs' listings are ignored, nothing else",
                       all(ignored_listing("listdir", os.path.join(d, x)) for x in SHARED_LISTINGS) and
                       not ignored_listing("listdir", os.path.join(d, "omci-utils-ng/build/mips/sub")) and
                       not ignored_listing("listdir", os.path.join(d, "omci-utils-ng/src")) and
                       not ignored_listing("file", os.path.join(d, "omci-utils-ng/build/mips"))))
        seen_tr, _pt = [], G["parse_traces"]

        def spy(td, jobs=None):
            r = _pt(td, jobs)
            seen_tr.append((td, dict(r[2])))
            return r
        G["parse_traces"] = spy
        try:
            rc, o = run("--suite", "fc", "--stamps", store, "run")
        finally:
            G["parse_traces"] = _pt
        checks.append(("cmds: a cold run runs every row and stamps them (rc 0)", rc == 0 and ran() == ["ra", "rb", "rc"]
                       and run("--suite", "fc", "--stamps", store, "check")[0] == 0))
        checks.append(("traces (W1052): each row's traces are read ONCE (they existed, with strace files) and are gone after the "
                       "stamping, the run's work dir too", len(seen_tr) == 1 and sorted(seen_tr[0][1]) == ["ra", "rb", "rc"]
                       and all(k > 0 for k in seen_tr[0][1].values()) and not glob.glob(os.path.join(seen_tr[0][0], "*"))
                       and not glob.glob(os.path.join(d, "suite_fc.*"))))
        rc, o = run("--suite", "fc", "--stamps", store, "run")
        checks.append(("cmds: a second run runs NOTHING (every input unchanged)", rc == 0 and ran() == []))
        w("inputs/b.txt", "B2\n")
        rc, o = run("--suite", "fc", "--stamps", store, "check")
        checks.append(("cmds: one input changed → check 1 naming only that row", rc == 1 and "rb (" in o and "ra (" not in o))
        rc, o = run("--suite", "fc", "--stamps", store, "run")
        checks.append(("cmds: ... and run re-runs only that row", rc == 0 and ran() == ["rb"]))
        w("inputs/c.txt", "C2\n")
        rc, o = run("--suite", "fc", "--stamps", store, "run")
        checks.append(("cmds: a row that FAILS → rc 5, no stamp (it runs again)", rc == 5 and
                       run("--suite", "fc", "--stamps", store, "check")[0] == 1))
        kept = [x for x in glob.glob(os.path.join(d, "suite_fc.*")) if ".untraced." not in x and ".lsan." not in x]
        checks.append(("traces (W1052): a FAILING run keeps its row logs, not its traces", len(kept) == 1
                       and os.path.isdir(os.path.join(kept[0], "logs")) and not os.path.exists(os.path.join(kept[0], "trace"))))
        # a KILLED run (no `finally`) leaves its traces: the next run deletes them when the owner is gone — never a live run's, never
        # a dir without an owner file
        pr = os.path.join(d, "prune")
        dead = subprocess.Popen(["true"])
        dead.wait()
        for nm, own in (("suite_x.dead", "%d %s\n" % (dead.pid, _proc_start(os.getpid()))),
                        ("suite_x.reused", "%d 0\n" % os.getpid()),
                        ("suite_x.live", "%d %s\n" % (os.getpid(), _proc_start(os.getpid()))), ("suite_x.noowner", None)):
            os.makedirs(os.path.join(pr, nm, "trace", "t"))
            os.makedirs(os.path.join(pr, nm, "logs"))
            if own:
                open(os.path.join(pr, nm, "owner"), "w").write(own)
        with contextlib.redirect_stdout(io.StringIO()):
            gone = prune_stale_traces(pr)
        checks.append(("traces (W1052): a dead or pid-reused owner's traces are pruned, its logs kept; a live owner's and an "
                       "ownerless dir's are not", sorted(os.path.basename(os.path.dirname(x)) for x in gone)
                       == ["suite_x.dead", "suite_x.reused"]
                       and all(os.path.isdir(os.path.join(pr, nm, "logs")) for nm in ("suite_x.dead", "suite_x.reused"))
                       and all(os.path.isdir(os.path.join(pr, nm, "trace")) for nm in ("suite_x.live", "suite_x.noowner"))))
        # bounded memory: a ~13 MB synthetic trace (150 overlapping processes) is parsed and analysed in a child; its peak RSS may
        # not grow past MEM_BOUND_KB — the mutant (the whole trace held as one list, the pre-W1052 parse) must exceed it
        mt = os.path.join(d, "memtrace")
        os.makedirs(mt)
        for k in range(150):
            with open(os.path.join(mt, "tr.%d" % (100 + k)), "w") as fh:
                fh.write("".join('%.6f openat(AT_FDCWD</x>, "/x/in/f%d", O_RDONLY|O_CLOEXEC) = 3</x/in/f%d>\n'
                                 % (1000 + k * 1e-4 + j * 1e-5, j % 50, j % 50) for j in range(1000)))
        code = ("import sys, os, glob, resource; sys.path.insert(0, sys.argv[1]); import bvj_cache\n"
                "fs = glob.glob(os.path.join(sys.argv[2], 'tr.*')); r0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
                "ev = bvj_cache.parse_trace(fs)\nev = list(ev) if sys.argv[3] == 'list' else ev\n"
                "ins, _ = bvj_cache.analyse(ev, '/x', written=set(), boxed=[])\n"
                "print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - r0, len(ins))")
        grow = {}
        for how in ("stream", "list"):
            r = subprocess.run([sys.executable, "-c", code, PS, mt, how], capture_output=True, text=True)
            f = r.stdout.split()
            grow[how] = (int(f[0]), int(f[1])) if r.returncode == 0 and len(f) == 2 else (None, None)
        checks.append(("bounded memory (W1052): a 13 MB trace grows the parse's peak RSS by %s KB (bound %d KB), every input seen; "
                       "the mutant holding the whole trace grows it by %s KB" % (grow["stream"][0], MEM_BOUND_KB, grow["list"][0]),
                       grow["stream"][1] == 50 and grow["list"][1] == 50 and grow["stream"][0] is not None
                       and grow["stream"][0] < MEM_BOUND_KB < grow["list"][0]))
        # W1048: the recorded waiver — ra, rb stamped, rc FAILING (inputs/c.txt = C2) and its stamp stale
        def waive(rows, why):
            for k, v in (("SUITE_WAIVE", rows), ("SUITE_WAIVE_WHY", why)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        ran()
        WHY = "host load, the user's word (selftest)"
        waive("fc:rc", WHY)
        rc1, o1 = run("--suite", "fc", "--stamps", store, "check")
        rc2, o2 = run("--suite", "fc", "--stamps", store, "run")
        r2 = ran()
        waive(None, None)
        rc3, o3 = run("--suite", "fc", "--stamps", store, "check")
        checks.append(("waiver: a waived (failing) row is not required — check 0, run 0 runs nothing, one loud WAIVED line, the "
                       "summary names it", rc1 == 0 and rc2 == 0 and r2 == [] and o1.count("WAIVED fc:rc — " + WHY) == 1
                       and "WAIVED, not run, not stamped: rc" in o1.strip().splitlines()[-1]
                       and o2.count("WAIVED fc:rc — " + WHY) == 1))
        checks.append(("waiver: ... and is not stamped (without the waiver the row still misses)", rc3 == 1 and "rc (" in o3
                       and "WAIVED" not in o3))
        # mutant: a waiver that does not take the row out of the set → the waived failing row runs and fails the run
        _aw = G["apply_waiver"]
        G["apply_waiver"] = lambda suite, rows: (rows,) + _aw(suite, rows)[1:]
        waive("fc:rc", WHY)
        mrc = run("--suite", "fc", "--stamps", store, "run")[0]
        G["apply_waiver"] = _aw
        ran()
        checks.append(("waiver mutant: the row not taken out → run fails (rc 5): the clause above bites", mrc == 5))
        waive("fc:ra", WHY)
        rc, o = run("--suite", "fc", "--stamps", store, "run")
        checks.append(("waiver: a NON-waived failing row still fails (rc 5) beside a waived one", rc == 5 and ran() == []
                       and "WAIVED fc:ra — " in o and "rc rc 1" in o))
        refused = []
        for rows_, why_ in (("fc:rc", ""), ("fc:rc", "   "), ("fc:rc", None)):
            waive(rows_, why_)
            refused.append(run("--suite", "fc", "--stamps", store, "check") + run("--suite", "fc", "--stamps", store, "run")
                           + run("waived"))
        checks.append(("waiver: a waive without a why → REFUSED rc 3 (check, run, waived), nothing ran",
                       all(x[0] == 3 and x[2] == 3 and x[4] == 3 and "WAIVER REFUSED" in x[1] for x in refused) and ran() == []))
        _wv = G["waiver"]
        G["waiver"] = lambda: ({"fc": ["rc"]}, "")
        waive("fc:rc", "")
        mrc = run("--suite", "fc", "--stamps", store, "check")[0]
        G["waiver"] = _wv
        checks.append(("waiver mutant: a why-less waiver accepted → check is not 3: the clause above bites", mrc != 3))
        refused = []
        for rows_ in ("fc:nope", "fc:rc,fc:nope", "zz:ra", "fc", ":ra", "fc:", ","):
            waive(rows_, WHY)
            refused.append((rows_,) + run("--suite", "fc", "--stamps", store, "check") + run("--suite", "fc", "--stamps", store, "run"))
        waive("fc:nope", WHY)
        rw = run("waived")
        checks.append(("waiver: a row that is not a row of that suite, an unknown suite, a malformed entry → REFUSED rc 3, nothing ran",
                       all(x[1] == 3 and x[3] == 3 and "WAIVER REFUSED" in x[2] for x in refused) and rw[0] == 3 and ran() == []))
        _aw = G["apply_waiver"]
        G["apply_waiver"] = lambda suite, rows: (rows, [], "")
        waive("fc:nope", WHY)
        mrc = run("--suite", "fc", "--stamps", store, "check")[0]
        G["apply_waiver"] = _aw
        checks.append(("waiver mutant: no row-membership check → an unknown row is not refused: the clause above bites", mrc != 3))
        # the record: `waived --manifest` replaces the manifest's waived= line (build_verify's manifest write runs it)
        man = os.path.join(d, "manifest")
        open(man, "w").write("md5=x\nlabel=r0\nwaived=old why=old\n")
        waive("fc:rc,fc:rc", WHY)
        rc, o = run("waived", "--manifest", man)
        m1 = open(man).read()
        waive("fc:rc", "")
        rcr = run("waived", "--manifest", man)[0]
        m2 = open(man).read()
        waive(None, None)
        rcn, on = run("waived", "--manifest", man)
        m3 = open(man).read()
        checks.append(("waiver: the manifest line `waived=<suite:row> why=<text>` is written (once, the old one replaced); a refused "
                       "waiver leaves the file alone (rc 3); no waiver removes the line",
                       rc == 0 and o.strip() == "waived=fc:rc why=" + WHY and m1 == "md5=x\nlabel=r0\nwaived=fc:rc why=%s\n" % WHY
                       and rcr == 3 and m2 == m1 and rcn == 0 and on == "" and m3 == "md5=x\nlabel=r0\n"))
        bv, bl = (open(os.path.join(REPO, f)).read() for f in ("build_verify.sh", "bless.sh"))
        checks.append(("waiver: wired — build_verify's manifest write runs `waived --manifest`, gate 2iz and bless.sh read the waiver",
                       "suite_stamp.py waived --manifest" in bv and "SUITE_WAIVE" in bv and "suite_stamp.py\" waived" in bl
                       and "SUITE_WAIVE_WHY" in bl))
        waive(None, None)
        w("inputs/c.txt", "C1\n")
        ran()
        checks.append(("cmds: back to the stamped bytes → check 0 (content, not time)", run("--suite", "fc", "--stamps", store, "check")[0] == 0))
        w("port_scoping/suites/s.tsv", open(os.path.join(d, "port_scoping/suites/s.tsv")).read().replace("echo ra", "echo  ra"))
        rc, o = run("--suite", "fc", "--stamps", store, "check")
        checks.append(("cmds: a row's command text changed → that row only", rc == 1 and "ra (never stamped)" in o and "rb (" not in o))
        # a row that fails ONLY under tracing (it asks /proc whether it is traced): passes untraced, is not stamped, and the traced
        # run's logs are kept and named (the r666 bless lost them)
        w("port_scoping/suites/t.tsv", "rt\ttest \"$(awk '/^TracerPid/{print $2}' /proc/self/status)\" = 0 && echo rt >> %s\n" % log)
        SUITES["ft"] = {"kind": "cmds", "list": "port_scoping/suites/t.tsv", "jobs": 1, "dirty": ["omci-utils-ng"]}
        rc, o = run("--suite", "ft", "--stamps", store, "run")
        kept = re.search(r"traced run's logs of rt kept: (\S+)", o)
        checks.append(("cmds: a row failing only under tracing → rc 0, not stamped, its traced logs kept and named",
                       rc == 0 and ran() == ["rt"] and kept is not None and os.path.isdir(kept.group(1))
                       and run("--suite", "ft", "--stamps", store, "check")[0] == 1))
        # W1143 + W1144: a row that fails only while its trace goes to DISK (a timing row strace stalls on its own writes): it fails
        # traced, passes untraced, passes again traced with the trace in RAM — and is stamped from that trace. Mutant: no RAM
        # retry (retry_fits refusing) → not stamped. retry_fits refuses a trace larger than the RAM bound, naming it
        w("port_scoping/suites/r.tsv", "rr\tcat inputs/a.txt >/dev/null && case \"${SUITE_TRACE_DIR:-}\" in \"\"|%s/*) echo rr >> %s ;; "
          "*) exit 1 ;; esac\n" % (TRACE_RETRY_ROOT, log))
        SUITES["fr"] = {"kind": "cmds", "list": "port_scoping/suites/r.tsv", "jobs": 1, "dirty": ["omci-utils-ng"]}
        rc, o = run("--suite", "fr", "--stamps", store, "run")
        rec = json.load(open(row_path("fr", "rr", list_rows(os.path.join(d, "port_scoping/suites/r.tsv"))[0][1], store))) \
            if rc == 0 and "NOT STAMPED" not in o else {}
        ram_left = glob.glob(os.path.join(TRACE_RETRY_ROOT, "suite_fr.retry.*"))
        checks.append(("RAM retry: a row failing only with its trace on disk → re-run traced in %s, stamped from that trace (inputs/a.txt "
                       "among its inputs), nothing left in RAM" % TRACE_RETRY_ROOT,
                       rc == 0 and ran() == ["rr", "rr"] and "trace in RAM" in o and any(p_.endswith("/inputs/a.txt") for _, p_, _f in
                                                                                     rec.get("inputs", [])) and not ram_left))
        _rf = G["retry_fits"]
        G["retry_fits"] = lambda need: (False, "mutant")
        run("--suite", "fr", "--stamps", store, "forget-since", "0")
        rc, o = run("--suite", "fr", "--stamps", store, "run")
        G["retry_fits"] = _rf
        ran()
        checks.append(("RAM retry mutant: no retry → the row is not stamped (the clause above bites)", rc == 0 and "NOT STAMPED rr" in o))
        big = retry_fits(1 << 40)
        checks.append(("RAM retry: a 1 TB first trace does not fit, and the reason names the bound (%s)" % big[1][:60],
                       not big[0] and "RAM bound" in big[1]))
        # W1143 — content keys. ru STATS a file (never opens it); rg lists the index (git ls-files reads .git/index)
        def stored(suite, row, kind, rel):
            try:
                rec = json.load(open(row_path(suite, row, dict(list_rows(os.path.join(d, "port_scoping/suites/u.tsv")))[row], store)))
            except OSError:
                return []
            return [f for k, p, f in rec["inputs"] if k == kind and p == os.path.join(d, rel)]

        def gitc(*a):
            r = subprocess.run(["git", "-C", d] + list(a), capture_output=True, env=env)
            time.sleep(0.3)              # as w(): an index written just now would read as "changed while the suite ran"
            return r
        w("inputs/s.txt", "S1\n")
        gitc("add", "inputs/s.txt")
        gitc("commit", "-qm", "s")
        w("port_scoping/suites/u.tsv", "ru\ttest -s inputs/s.txt && echo ru >> %s\nrg\tgit ls-files inputs >/dev/null && echo rg >> %s\n"
          % (log, log))
        SUITES["fu"] = {"kind": "cmds", "list": "port_scoping/suites/u.tsv", "jobs": 2, "dirty": ["omci-utils-ng"]}
        rc, o = run("--suite", "fu", "--stamps", store, "run")
        st0, ix0 = stored("fu", "ru", "stat", "inputs/s.txt"), stored("fu", "rg", "file", ".git/index")
        checks.append(("content keys: a stat'ed regular file is stored as regc (stat + sha256), the index by its entries (gitidx)",
                       rc == 0 and ran() == ["rg", "ru"] and len(st0) == 1 and st0[0].startswith("regc:")
                       and len(ix0) == 1 and ix0[0].startswith("gitidx:")))
        mt0 = os.stat(os.path.join(d, "inputs/s.txt")).st_mtime_ns
        w("inputs/s.txt", "S1\n")                                   # the same bytes, written again (a rootfs re-install)
        moved = os.stat(os.path.join(d, "inputs/s.txt")).st_mtime_ns != mt0
        rc, o = run("--suite", "fu", "--stamps", store, "check")
        checks.append(("content keys: a stat'ed file rewritten with the SAME bytes (its mtime moved: %s) → no row misses" % moved,
                       moved and rc == 0))
        _holds = Fp.holds
        Fp.holds = lambda self, kind, p, s_: (str(os.stat(p).st_mtime_ns) == s_.split(":")[2]) if s_.startswith("regc:") \
            else _holds(self, kind, p, s_)
        mrc = run("--suite", "fu", "--stamps", store, "check")[0]
        Fp.holds = _holds
        checks.append(("content keys mutant: the old mtime key → the identical rewrite misses (rc 1): the clause above bites", mrc == 1))
        w("inputs/s.txt", "S2\n")                                   # one byte changed, same size
        rc, o = run("--suite", "fu", "--stamps", store, "check")
        Fp.holds = lambda self, kind, p, s_: (str(os.stat(p).st_size) == s_.split(":")[1]) if s_.startswith("regc:") \
            else _holds(self, kind, p, s_)
        mrc = run("--suite", "fu", "--stamps", store, "check")[0]
        Fp.holds = _holds
        checks.append(("content keys: a stat'ed file whose CONTENT changed (same size) → that row misses; mutant (size + mode only, "
                       "no hash) → it does not", rc == 1 and "ru (stat inputs/s.txt changed)" in o and "rg (" not in o and mrc == 0))
        w("inputs/s.txt", "S1\n")
        ran()
        _gi = G["git_index_fp"]

        def refresh():
            """a tracked file's stat moves and `git status` refreshes the index's stat cache: did the index's BYTES move?"""
            ib = open(os.path.join(d, ".git/index"), "rb").read()
            os.utime(os.path.join(d, "inputs/a.txt"))
            time.sleep(1.1)
            gitc("status", "--porcelain")
            return open(os.path.join(d, ".git/index"), "rb").read() != ib
        # each mutant STAMPS under its own key first (a key compared only at check time would miss by its form alone)
        G["git_index_fp"] = lambda p, out=None: None                # mutant: the index keyed by its bytes, as before W1143
        run("--suite", "fu", "--stamps", store, "run")
        m_moved = refresh()
        mrc = run("--suite", "fu", "--stamps", store, "check")[0]
        G["git_index_fp"] = _gi
        run("--suite", "fu", "--stamps", store, "run")
        rc0 = run("--suite", "fu", "--stamps", store, "check")[0]
        raw_moved = refresh()
        rc1 = run("--suite", "fu", "--stamps", store, "check")[0]
        checks.append(("content keys: `git status` rewrote the index's stat cache (bytes moved: %s) → no row misses; mutant (the "
                       "index by its bytes) → rg misses [rc %s %s, mutant moved %s rc %s]" % (raw_moved, rc0, rc1, m_moved, mrc),
                       rc0 == 0 and raw_moved and rc1 == 0 and m_moved and mrc == 1))
        # this tool's own `git status` (dirty_paths, run after the rows and before their inputs are judged) leaves the index alone;
        # the control — git's default status, refresh() — rewrites it in the same state
        ib = open(os.path.join(d, ".git/index"), "rb").read()
        os.utime(os.path.join(d, "inputs/a.txt"))
        time.sleep(1.1)
        dirty_paths("fu")
        own_kept = open(os.path.join(d, ".git/index"), "rb").read() == ib
        ctl = refresh()
        checks.append(("content keys: this tool's own `git status` (GIT_OPTIONAL_LOCKS=0) does not rewrite the index (kept: %s); git's "
                       "default status does (control: %s)" % (own_kept, ctl), own_kept and ctl))
        G["git_index_fp"] = lambda p, out=None: "gitidx:constant"   # mutant: a key blind to the entries
        run("--suite", "fu", "--stamps", store, "run")
        w("inputs/n.txt", "N\n")
        gitc("add", "inputs/n.txt")                                 # a new entry: `git ls-files inputs` answers differently
        mrc = run("--suite", "fu", "--stamps", store, "check")[0]
        G["git_index_fp"] = _gi
        run("--suite", "fu", "--stamps", store, "run")
        w("inputs/n2.txt", "N2\n")
        gitc("add", "inputs/n2.txt")
        rc, o = run("--suite", "fu", "--stamps", store, "check")
        ran()
        checks.append(("content keys: a new index ENTRY → rg misses, ru does not; mutant (a constant key) → it does not [rc %s %r, "
                       "mutant rc %s]" % (rc, o.strip()[-90:], mrc),
                       rc == 1 and "rg (file .git/index changed)" in o and "ru (" not in o and mrc == 0))
        # someone else's `git status` DURING the run (the orchestrator's, another session's) rewrites the index's stat cache: not "an
        # input changed while the suite ran"; a new ENTRY during the run still is. Mutant: no snapshot before the run → it is
        _rr = G["run_rows"]

        def rr_then(act):
            def rr(suite, todo, out, traced=True):
                r = _rr(suite, todo, out, traced)
                if traced:
                    act()
                return r
            return rr
        G["run_rows"] = rr_then(refresh)
        rc, o = run("--suite", "fu", "--stamps", store, "run", "--all")
        _ip = G["index_paths"]
        G["index_paths"] = lambda: []
        mo = run("--suite", "fu", "--stamps", store, "run", "--all")[1]
        G["index_paths"] = _ip
        k = [0]

        def add_entry():
            k[0] += 1
            w("inputs/m%d.txt" % k[0], "M\n")
            gitc("add", "inputs/m%d.txt" % k[0])
        G["run_rows"] = rr_then(add_entry)
        eo = run("--suite", "fu", "--stamps", store, "run", "--all")[1]
        G["run_rows"] = _rr
        ran()
        checks.append(("content keys: a `git status` by someone else DURING the run → rg stamped; a new index entry during the run → "
                       "not stamped; mutant (no index snapshot before the run) → the refresh alone unstamps it",
                       rc == 0 and "NOT STAMPED" not in o and "NOT STAMPED rg — an input changed while the suite ran" in eo
                       and "NOT STAMPED rg — an input changed while the suite ran" in mo))
        run("--suite", "fu", "--stamps", store, "run")
        ran()
        # the index parser against git's own answer, in v2 and in v4 (prefix-compressed names): the entries git lists, one key for both
        lsf = []
        for l in gitc("ls-files", "-s", "-z").stdout.split(b"\0"):
            if l:
                meta, path_ = l.split(b"\t", 1)
                m_, oid_, st_ = meta.split()
                lsf.append((path_.decode("utf-8", "surrogateescape"), m_.decode(), oid_.decode(), int(st_)))
        e2 = []
        k2 = git_index_fp(os.path.join(d, ".git/index"), e2)
        gitc("update-index", "--index-version", "4")
        e4 = []
        k4 = git_index_fp(os.path.join(d, ".git/index"), e4)
        v4 = open(os.path.join(d, ".git/index"), "rb").read()[4:8] == b"\0\0\0\4"
        gitc("update-index", "--index-version", "2")
        checks.append(("index parser: v2 and v4 (v4 written: %s) list exactly `git ls-files -s`'s %d entries, and give one key"
                       % (v4, len(lsf)), v4 and len(lsf) >= 8 and e2 == lsf and e4 == lsf and k2 == k4 and k2 is not None))
        gitc("commit", "-qm", "n")
        # W1143 — the parse pool: the same traces parsed serially and by a pool of 3 workers give the same inputs, written set and
        # trace counts; a worker that fails marks its target BROKEN; mutant — a unit dropped silently → the pool differs
        ptr = os.path.join(d, "pooltrace")

        def mk_traces():
            shutil.rmtree(ptr, ignore_errors=True)
            for t in range(4):
                for ln in range(3):
                    ld = os.path.join(ptr, "t%d" % t, "%d.%d" % (100 + ln, ln))
                    os.makedirs(ld)
                    open(os.path.join(ld, "cwd"), "w").write(d + "\n")
                    if (t, ln) == (3, 2):
                        continue                                    # a line with no trace files: BROKEN for t3, in both
                    for k in range(2 + ln):
                        open(os.path.join(ld, "tr.%d" % (1000 + k)), "w").write("".join(
                            '%.6f openat(AT_FDCWD<%s>, "inputs/f%d_%d_%d", O_RDONLY) = 3<%s/inputs/f%d_%d_%d>\n'
                            % (10 + t + ln * 0.01 + k * 1e-4 + j * 1e-6, d, t, ln, j, d, t, ln, j) for j in range(5))
                           + '%.6f openat(AT_FDCWD<%s>, "out/w%d_%d", O_WRONLY|O_CREAT|O_EXCL, 0644) = 4<%s/out/w%d_%d>\n'
                           % (10.5 + t + ln * 0.01 + k * 1e-4, d, t, ln, d, t, ln))
        with contextlib.redirect_stdout(io.StringIO()):
            mk_traces()
            ser = parse_traces(ptr, jobs=1)
            mk_traces()
            pool = parse_traces(ptr, jobs=3)
            gone = not glob.glob(os.path.join(ptr, "*"))
            _pu = G["_parse_unit"]

            def drop(tdir, t, line):
                r = _pu(tdir, t, line)
                return r[:2] + ([] if (t, os.path.basename(line)) == ("t1", "101.1") else r[2],) + r[3:]
            G["_parse_unit"] = drop
            mk_traces()
            mut = parse_traces(ptr, jobs=3)

            def dies(tdir, t, line):
                if (t, os.path.basename(line)) == ("t2", "100.0"):
                    os._exit(9)                                      # a worker killed mid-unit (the low-memory reaper)
                return _pu(tdir, t, line)
            G["_parse_unit"] = dies
            mk_traces()
            died = parse_traces(ptr, jobs=3)
            G["_parse_unit"] = _pu
        checks.append(("parse pool: 3 workers == the serial parse (inputs per target in line order, written set, trace counts, the "
                       "empty line BROKEN), every line trace deleted", ser[:3] == pool[:3] and pool[3] == 3 and ser[3] == 1 and gone
                       and len(ser[0]["t0"][0]) == 15 and bool(ser[0]["t3"][1]) and not ser[0]["t0"][1] and len(ser[1]) == 11))
        checks.append(("parse pool mutant: a unit dropped silently → the result differs from the serial one: the clause above bites",
                       mut[0] != ser[0]))
        checks.append(("parse pool: a worker that dies → its target BROKEN (the row is not stamped), the other targets complete",
                       bool(died[0]["t2"][1]) and all(died[0]["t%d" % i] == ser[0]["t%d" % i] for i in (0, 1, 3))))
        # make suites: the goal's closure FILES are inputs even when nothing rebuilt them
        rc, o = run("--suite", "fm", "--stamps", store, "run")
        checks.append(("make: a cold run runs both goals and stamps them", rc == 0 and ran() == ["test-x", "test-y"]))
        checks.append(("make: a second run runs nothing", run("--suite", "fm", "--stamps", store, "run")[0] == 0 and ran() == []))
        w("ng/src/x.c", "ok 2\n")
        rc, o = run("--suite", "fm", "--stamps", store, "check")
        checks.append(("make: a SOURCE behind a build output changed → only that goal (make's database)", rc == 1
                       and "test-x (" in o and "test-y (" not in o))
        rc, o = run("--suite", "fm", "--stamps", store, "run")
        checks.append(("make: ... and run re-runs only it", rc == 0 and ran() == ["test-x"]))
        w("ng/Makefile", mk + "# a comment\n")
        checks.append(("make: a makefile COMMENT changes no recipe → no goal misses", run("--suite", "fm", "--stamps", store, "check")[0] == 0))
        w("ng/Makefile", mk.replace("XMSG := ok", "XMSG := o"))
        rc, o = run("--suite", "fm", "--stamps", store, "check")
        checks.append(("make: a VARIABLE one goal's recipe uses changed → only that goal (its expanded recipes)", rc == 1
                       and "test-x (recipe" in o and "test-y (" not in o))
        # DIRTY: the real store refuses; an experiment's store does not
        w("omci-utils-ng/src/a.c", "v2\n")
        checks.append(("an uncommitted omci-utils-ng change → DIRTY (3) for check and run in the real store",
                       run("--suite", "fc", "check")[0] == 3 and run("--suite", "fc", "run")[0] == 3))
        checks.append(("... and an experiment store (--stamps) is allowed", run("--suite", "fc", "--stamps", store, "check")[0] in (0, 1)))
        subprocess.run(["git", "-C", d, "commit", "-qam", "y"], check=True, capture_output=True, env=env)
        t = int(time.time())
        rc, o = run("--suite", "fc", "--stamps", store, "forget-since", str(t - 3600))
        checks.append(("forget-since deletes the stamps written since", rc == 0 and run("--suite", "fc", "--stamps", store, "check")[1].count("never stamped") == 3))
        # W837: starved rows only → 8
        w("port_scoping/suites/s.tsv", "rs\texit 75\n")
        checks.append(("a run whose only failing row ended 75 (host starved) → 8", run("--suite", "fc", "--stamps", store, "run")[0] == 8))
        w("port_scoping/suites/s.tsv", "rs\texit 75\nrf\texit 1\n")
        checks.append(("a starved row beside a FAIL → 5", run("--suite", "fc", "--stamps", store, "run")[0] == 5))
        checks.append(("usage error → 2", run("bogus")[0] == 2 and run("--suite", "nope", "check")[0] == 2))
        # own_work (r665): a change the suite made through a symlink's TARGET, or an entry it created in a listed directory, is its
        # own work; the link itself (lstat) and an unrelated path are not — the old `p in written` test failed the first two
        ow = os.path.join(d, "own_work")
        os.makedirs(os.path.join(ow, "lst"))
        os.makedirs(os.path.join(ow, "quiet"))
        open(os.path.join(ow, "omng.full"), "w").write("x")
        os.symlink("omng.full", os.path.join(ow, "monitor.full"))
        wr = {os.path.realpath(os.path.join(ow, "omng.full")), os.path.realpath(os.path.join(ow, "lst")) + "/new"}
        wd = {os.path.dirname(x) for x in wr}
        lk, ls_ = os.path.join(ow, "monitor.full"), os.path.join(ow, "lst")
        checks.append(("own_work: a file read through a link whose target the suite wrote → own work",
                       own_work("file", lk, wr, wd) and own_work("stat", lk, wr, wd)))
        checks.append(("own_work: a listing the suite added an entry to → own work", own_work("listdir", ls_, wr, wd)))
        checks.append(("own_work: the link itself (lstat / readlink), an unrelated file, a listing nothing touched → NOT own work",
                       not own_work("lstat", lk, wr, wd) and not own_work("link", lk, wr, wd)
                       and not own_work("file", os.path.join(ow, "other"), wr, wd) and not own_work("listdir", os.path.join(ow, "quiet"), wr, wd)))
        checks.append(("own_work: mutant — the exact-path test alone misses the link and the listing",
                       not (lk in wr) and not (ls_ in wr)))
        # `targets`: every test target runs somewhere — on a synthetic tree, from make's own database
        ngd = os.path.join(d, "ng_targets")
        os.makedirs(ngd)
        mk2 = (".PHONY: test test-behaviour test-mutants test-a test-a2 test-m test-agg test-listed test-gen test-orphan\n"
               "test: test-behaviour test-mutants\ntest-behaviour: test-a\ntest-mutants: test-m\n"
               "test-a: test-a2\n\t@true\ntest-a2:\n\t@true\ntest-m:\n\t@true\ntest-agg: test-a test-m\n"
               "test-listed:\n\t@true\ntest-gen:\n\t@true\ntest-orphan:\n\t@true\n")
        for i in range(10):                    # the database-thinness floor (>= 10 behaviour targets)
            mk2 = mk2.replace("test-a: test-a2", "test-a: test-a2 test-b%d" % i, 1) + ".PHONY: test-b%d\ntest-b%d:\n\t@true\n" % (i, i)
        open(os.path.join(ngd, "Makefile"), "w").write(mk2)
        w("port_scoping/suites/luci.tsv", "listed\tmake -s -C omci-utils-ng test-listed\n")

        def tg(exempt):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = do_targets(ng=ngd, exempt=exempt)
            return rc, buf.getvalue()
        rc, out = tg({"test-gen": "a generator"})
        checks.append(("targets: an orphan target → 1, named", rc == 1 and "ORPHAN test-orphan" in out
                       and "test-agg" not in out and "test-listed" not in out and "ORPHAN test-a2" not in out))
        rc, out = tg({"test-gen": "a generator", "test-orphan": "reason"})
        checks.append(("targets: behaviour / mutants / sub-target / suite-list row / aggregate / exemption → 0", rc == 0))
        rc, out = tg({"test-gen": "g", "test-orphan": "r", "test-gone": "x", "test-listed": "y"})
        checks.append(("targets: a stale exemption (no such target; a target a suite runs) → 1, named",
                       rc == 1 and "STALE exemption test-gone" in out and "STALE exemption test-listed" in out))
        open(os.path.join(ngd, "Makefile"), "w").write("this is not a makefile: (\n")
        checks.append(("targets: an unreadable database → 2 (BROKEN PROBE)", tg({})[0] == 2))
    finally:
        TOP = saved_top
        tempfile.tempdir = saved_tmp
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        SUITES.clear()
        SUITES.update(saved)
        shutil.rmtree(d, ignore_errors=True)
    for n, g in checks:
        print("  %s  %s" % ("PASS" if g else "FAIL", n))
        ok &= g
    print("suite_stamp: selftest %s (%d clauses)" % ("PASSED" if ok else "FAILED", len(checks)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
