#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""no_fork_check.py — a child is started SPAWN-STYLE (lib/proc: proc_spawn), and the forks that are left are each KNOWN (TASKS #673, W1038).

Why: a fork() of a long-running daemon copies it page by page on its next writes; on the live unit the PON line lost frame sync
right after such copies (port_scoping/ISSUE_LIVE_PON_DROPS_R660.md steps 14-19), and a fork of a THREADED daemon (omci_ngd hosts
the EEPROM monitor and ocal on threads) that runs code in the copy is unsafe besides. The one way to START A PROGRAM is posix_spawn
(lib/proc: proc_spawn — musl's posix_spawn, CLONE_VM|CLONE_VFORK, no copy — the child started with no signal blocked or ignored).

TWO AXES:
  ELF     no_fork_check.py --readelf R [--anchor NAME]... ELF...
          every THREADED or RESIDENT program has NO fork-family function linked: omcid, omci_ngd (+ its modules: the EEPROM
          monitor, ocal's server), ngd_guard, the agent's daemons (`omng agent idle|timer`). Read from what was LINKED, never from
          source text: an ELF fails when any of fork, vfork, _Fork, clone, daemon, forkpty is a FUNC in its symbol tables (.symtab
          and .dynsym), defined (a static link kept it) or undefined (a dynamic import). musl's __clone is allowed: it is
          posix_spawn's and pthread_create's own (CLONE_VM). An omng applet's ELF is build/mips/<applet>.reach: the applet's object
          linked ALONE with every shared object, libng.a and libubus/libubox, --gc-sections (src/omng/tool.mk), so only what the
          applet can reach is left in it. --anchor NAME: that FUNC must be DEFINED in every ELF named.
  CENSUS  no_fork_check.py --census ROOT [--src FILE]...            (no --readelf)
          every fork-family CALL in our C sources — omci-utils-ng src/ and lib/ (tests, sandboxes and fakes left out) plus each
          --src FILE (pon_watch.c: its `#ifdef PW_SELFTEST` regions left out) — is a LEDGER row (file, enclosing function, count)
          with its reason; a new call, a changed count or a stale row fails. A remaining fork runs OUR C CODE in the child (a
          bounded boot step, a detached job keeping what the parent holds); a program is never started with one.
    no_fork_check.py --selftest --cc CROSS-GCC --readelf R      (the ELF axis on three tiny programs and the census on known texts)
rc 0 clean · 1 a fork-family function present / a census difference · 2 BROKEN PROBE (readelf failed, no symbol table, an anchor
missing, a census that found no source, or the selftest's controls did not come out as expected) · 3 usage.

LIMITS: function-section granularity — a kept function that calls fork() only on a path never taken still fails (intended: it is
in the program). A raw `syscall(SYS_fork)` / `syscall(SYS_clone, …)` or inline asm is neither a symbol nor a call by name; omcid's
sources also poison fork / vfork / posix_spawn per file (#pragma GCC poison). The ELF axis reads an UNSTRIPPED ELF only. The
census's enclosing function is found by brace depth on comment- and string-stripped text (a function-like macro defining a
function would confuse it); `#if` regions other than PW_SELFTEST count as compiled. pon_watch (resident, its own package) is
on the census axis only: its binary is built by OpenWrt, not here. The monitor (resident) is the one resident program left with
a fork — its reboot, its last act (the LEDGER row says why); it is therefore not on the ELF axis.
"""
import argparse, os, re, subprocess, sys, tempfile

BANNED = ("fork", "vfork", "_Fork", "clone", "daemon", "forkpty")

# ---------------------------------------------------------------------------------------------------------------- the census
# (file relative to the repository root, enclosing function) -> (calls, reason). Every remaining fork runs OUR C code in the
# child; none starts a program (that is proc_spawn's); none is in a threaded program; the monitor's is its last act.
LEDGER = {
    ("omci-utils-ng/src/common/omng_reboot.c", "omng_reboot_start"): (2, (
        "the reset sequence (omng_reboot_run: our C code) in a detached grandchild that init adopts; callers: the monitor (its "
        "reboot is its LAST act — the unit goes down within the watchdog's 25-30 s, so no copy-on-write can matter; a fork needs "
        "no file, which a recovery reboot must not depend on), config_onu, unit_env and `omng reboot_unit` (one-shot, "
        "single-threaded). A THREADED caller never comes here: the EEPROM monitor spawns `omng reboot_unit` (sfp_io_rt.c)")),
    ("omci-utils-ng/src/config_onu/boot/cb_main.c", "run"): (1, (
        "each boot step (our C code) in a child of the one-shot, single-threaded `config_onu boot`: the old scripts' process "
        "boundary — a step that hangs is STOPPED at its bound (a thread cannot be) and one that crashes ends alone")),
    ("omci-utils-ng/src/flash_map/flash_map.c", "detach"): (1, (
        "`omng flash_map copy --bg`: the copy (our C code) continues in a detached child that keeps the locks and the flash "
        "handles the one-shot parent took; an exec would have to re-take them (a window another writer could enter)")),
    ("omci-utils-ng/src/unit_env/unit_env.c", "do_envtest"): (2, (
        "`omng unit_env envtest|rebuild --go --detach`: the run (our C code) in a grandchild init adopts, keeping the run lock "
        "the one-shot parent took")),
    ("omci-utils-ng/src/pipes/pipe_client.c", "drain_in_child"): (1, (
        "a pipe client that gave up hands the ack FIFO to a detached child that drains it to EOF (our C code), keeping the "
        "per-pipe lock it inherits, so a server that does not ignore SIGPIPE (ocal) is never killed; one-shot CLIs only")),
}
CALL = re.compile(r"\b(%s)\s*\(" % "|".join(BANNED))
SKIP_DIR = re.compile(r"(^|/)(test|tests|sandbox|sbx|fake[^/]*)(/|$)")
SKIP_FILE = re.compile(r"(_test|_fake|_sim|_vclock|_vsleep)\.c$|^(sfp_io_fake|mon_sim)\.c$")


TOK = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)


def strip_c(t):
    """comments and string / char literals blanked (newlines kept, so line numbers survive)"""
    return TOK.sub(lambda m: "".join(ch if ch == "\n" else " " for ch in m.group(0)), t)


def drop_selftest(t):
    """the regions of `#ifdef PW_SELFTEST` / `#if defined(PW_SELFTEST)` (nesting followed; an #else branch kept) blanked"""
    out, stack = [], []                               # stack: True = this level is a PW_SELFTEST region being dropped
    for line in t.split("\n"):
        s = line.strip()
        if re.match(r"#\s*if(def)?\b", s):
            stack.append(bool(re.match(r"#\s*(ifdef\s+PW_SELFTEST\b|if\s+defined\s*\(\s*PW_SELFTEST\s*\))", s)))
            out.append("" if any(stack) else line)
            continue
        if re.match(r"#\s*else\b", s) and stack:
            was = stack[-1]
            out.append("")
            stack[-1] = False if was else stack[-1]
            continue
        if re.match(r"#\s*endif\b", s) and stack:
            stack.pop()
            out.append("")
            continue
        out.append("" if any(stack) else line)
    return "\n".join(out)


SCAN = re.compile(r"[{};]|\b(?:%s)\s*\(" % "|".join(BANNED))


def name_before(seg):
    """the function a top-level `{` opens: the identifier before the LAST balanced (...) group of the text before it"""
    j = seg.rfind(")")
    if j < 0:
        return None
    depth = 0
    for k in range(j, -1, -1):
        if seg[k] == ")":
            depth += 1
        elif seg[k] == "(":
            depth -= 1
            if depth == 0:
                m = re.search(r"(\w+)\s*$", seg[:k])
                return m.group(1) if m else None
    return None


def calls_in(text):
    """[(enclosing function, line)] of every fork-family call in a C text"""
    t = strip_c(text)
    res, depth, fn, seg = [], 0, None, 0
    for m in SCAN.finditer(t):
        c = m.group(0)
        i = m.start()
        if c == "{":
            if depth == 0:
                fn = name_before(t[max(seg, i - 2000):i])
            depth += 1
        elif c == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                seg = i + 1
        elif c == ";":
            if depth == 0:
                seg = i + 1
        elif depth > 0 and not (i > 0 and (t[i - 1].isalnum() or t[i - 1] in "_.>")):
            res.append((fn or "?", t.count("\n", 0, i) + 1))
    return res


def census(root, extra):
    """{(rel, fn): [lines]} over omci-utils-ng/src + lib (+ extra files)"""
    found, nfiles = {}, 0
    files = []
    for top in ("omci-utils-ng/src", "omci-utils-ng/lib"):
        base = os.path.join(root, top)
        for d, dirs, fs in os.walk(base):
            rel_d = os.path.relpath(d, root)
            dirs[:] = sorted(x for x in dirs if not SKIP_DIR.search(x + "/") and x != "__pycache__")
            for f in sorted(fs):
                if f.endswith(".c") and not SKIP_FILE.search(f):
                    files.append((os.path.join(rel_d, f), False))
    for x in extra:
        files.append((os.path.relpath(os.path.abspath(x), root), True))
    for rel, selftest in files:
        try:
            text = open(os.path.join(root, rel), errors="replace").read()
        except OSError as e:
            raise RuntimeError("cannot read %s: %s" % (rel, e))
        nfiles += 1
        if selftest:
            text = drop_selftest(text)
        for fn, ln in calls_in(text):
            found.setdefault((rel, fn), []).append(ln)
    if nfiles < 50:
        raise RuntimeError("only %d source file(s) under %s (not the omci-utils-ng tree?)" % (nfiles, root))
    return found, nfiles


def census_check(root, extra):
    try:
        found, nfiles = census(root, extra)
    except RuntimeError as e:
        print("no_fork_check: BROKEN PROBE: %s" % e)
        return 2
    bad = 0
    for k, lines in sorted(found.items()):
        want = LEDGER.get(k)
        if want is None:
            print("no_fork_check: NEW fork in %s %s() (line %s): start a program with proc_spawn; a fork that runs our code needs a "
                  "LEDGER row with its reason" % (k[0], k[1], ", ".join(map(str, lines))))
            bad += 1
        elif want[0] != len(lines):
            print("no_fork_check: %s %s(): %d fork call(s), the LEDGER says %d" % (k[0], k[1], len(lines), want[0]))
            bad += 1
    for k in sorted(set(LEDGER) - set(found)):
        print("no_fork_check: STALE LEDGER row %s %s(): no fork call there any more — delete the row" % k)
        bad += 1
    print("no_fork_check: census of %d C file(s): %d fork site(s), %s" % (nfiles, sum(len(v) for v in found.values()),
          "each a LEDGER row with its reason" if not bad else "%d finding(s) against the LEDGER" % bad))
    for k in sorted(found):
        if k in LEDGER:
            print("    %s %s() x%d: %s" % (k[0], k[1], len(found[k]), LEDGER[k][1][:110] + ("…" if len(LEDGER[k][1]) > 110 else "")))
    return 1 if bad else 0
SYM = re.compile(r"^\s*\d+:\s+[0-9a-f]+\s+\d+\s+(\w+)\s+(\w+)\s+\w+\s+(\S+)\s+(\S+)\s*$")


def symbols(readelf, elf):
    """[(type, bind, ndx, name)] of .symtab + .dynsym; raises RuntimeError when nothing could be read"""
    p = subprocess.run([readelf, "-W", "-s", "--dyn-syms", elf], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("readelf failed on %s: %s" % (elf, p.stderr.strip()[:200]))
    if "Symbol table" not in p.stdout:
        raise RuntimeError("%s has no symbol table (stripped?)" % elf)
    out = []
    for l in p.stdout.splitlines():
        m = SYM.match(l)
        if m:
            name = m.group(4).split("@")[0]
            out.append((m.group(1), m.group(2), m.group(3), name))
    if not out:
        raise RuntimeError("no symbol parsed from %s" % elf)
    return out


def findings(syms):
    hits = set()
    for typ, bind, ndx, name in syms:
        if typ == "FUNC" and name in BANNED:
            hits.add("%s (%s)" % (name, "imported" if ndx == "UND" else "linked in"))
        elif ndx == "UND" and typ == "NOTYPE" and name in BANNED:
            hits.add("%s (imported)" % name)
    return sorted(hits)


def check(readelf, elfs, anchors):
    bad = broken = 0
    for e in elfs:
        try:
            syms = symbols(readelf, e)
        except RuntimeError as ex:
            print("no_fork_check: BROKEN PROBE: %s" % ex)
            broken += 1
            continue
        missing = [a for a in anchors if not any(t == "FUNC" and n == a and x != "UND" for t, _, x, n in syms)]
        if missing:
            print("no_fork_check: BROKEN PROBE: %s does not define %s (not the program it claims to be)" % (e, ", ".join(missing)))
            broken += 1
            continue
        f = findings(syms)
        print("no_fork_check: %s: %s" % (e, "OK (no fork-family function)" if not f else "FORK-FAMILY: " + ", ".join(f)))
        bad += bool(f)
    return 2 if broken else 1 if bad else 0


def selftest(cc, readelf):
    progs = {
        "static_fork": ("#include <unistd.h>\nint main(void) { return fork() > 0; }\n", ["-static"], 1),
        "dynamic_fork": ("#include <unistd.h>\nint main(void) { return fork() > 0; }\n", [], 1),
        "static_spawn": ("#include <spawn.h>\nint main(int c, char **v, char **e) { int p; "
                         "return posix_spawn(&p, \"/bin/true\", 0, 0, v, e); }\n", ["-static", "-Wl,--gc-sections"], 0),
    }
    ok = True
    with tempfile.TemporaryDirectory() as d:
        for name, (src, fl, want) in progs.items():
            c, o = os.path.join(d, name + ".c"), os.path.join(d, name)
            open(c, "w").write(src)
            p = subprocess.run([cc, "-Os", "-o", o, c] + fl, capture_output=True, text=True)
            if p.returncode:
                print("no_fork_check: BROKEN PROBE: selftest %s does not build: %s" % (name, p.stderr.strip()[-300:]))
                return 2
            rc = check(readelf, [o], ["main"] + (["posix_spawn"] if name == "static_spawn" else []))
            print("no_fork_check: selftest %s: rc %d (want %d)" % (name, rc, want))
            ok &= rc == want
    # the census's reader on known texts: a call per function, comments / strings / members / PW_SELFTEST not counted
    texts = [
        ("static int a(void)\n{\n\tint p = fork();\n\tif (!p) { if (fork()) _exit(0); }\n\treturn p;\n}\n", [("a", 3), ("a", 4)]),
        ("/* fork() */ static const char *s = \"fork()\";\nint b(int x) { x->fork(1); y.fork(2); return my_fork(); }\n", []),
        ("int c(void) {\n#ifdef PW_SELFTEST\n\tfork();\n#else\n\tvfork();\n#endif\n\treturn 0;\n}\n", [("c", 5)]),
        ("static void d(const struct x *c,\n\t\tint a)\n{\n\tlong pid = fork();\n}\n", [("d", 4)]),
    ]
    for k, (t, want) in enumerate(texts):
        got = calls_in(drop_selftest(t))
        print("no_fork_check: selftest census text %d: %s (want %s)" % (k, got, want))
        ok &= got == want
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--readelf", help="the cross readelf (the ELF axis and --selftest)")
    ap.add_argument("--anchor", action="append", default=[])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--cc")
    ap.add_argument("--census", metavar="ROOT", help="the repository root (the checkout holding omci-utils-ng/)")
    ap.add_argument("--src", action="append", default=[], help="a further C file of ours (pon_watch.c)")
    ap.add_argument("elf", nargs="*")
    try:
        a = ap.parse_args()
    except SystemExit as e:
        return 0 if e.code == 0 else 3
    if not a.census and not a.readelf:
        print("no_fork_check: --readelf is needed (the ELF axis, --selftest)", file=sys.stderr)
        return 3
    if a.selftest:
        if not a.cc:
            print("no_fork_check: --selftest needs --cc", file=sys.stderr)
            return 3
        return selftest(a.cc, a.readelf)
    if a.census:
        if a.elf:
            print("no_fork_check: --census takes no ELF", file=sys.stderr)
            return 3
        return census_check(os.path.abspath(a.census), a.src)
    if not a.elf:
        print("no_fork_check: name at least one ELF", file=sys.stderr)
        return 3
    return check(a.readelf, a.elf, a.anchor)


if __name__ == "__main__":
    sys.exit(main())
