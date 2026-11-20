#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""vendor_exec_diff.py - TASKS #589 step 0: the exec-diff harness for the vendor userland CLIs (W761 sec 11).

    vendor_exec_diff.py --stock2 <rootfs> --cc <cross-gcc> --readelf <cross-readelf> [--work DIR] [--only otop,onu]
                        [--keep] [--our-onu BIN --our-onu-mut1 BIN] ...

LAYOUT (W782-era refactor): this file is the CORE only - the chroot/shim build, the per-case Tree, the chroot/socket
runners' shared primitives, the six-axis comparison and the float-aware comparator - plus an AUTO-DISCOVERY loader. Each
vendor tool's cases AND controls live in a SELF-REGISTERING module under cases/ (cases/onu.py, cases/otop.py,
cases/gtop.py, …; cases/_top_common.py is the shared "top" machinery otop+gtop reuse). A tool whose applet left the image is
RETIRED (the RETIRED ledger below, with its verdict): its module is deleted, `--only <it>` is refused with the verdict (rc 2),
and a module registering a retired name again is a BROKEN PROBE until the ledger row is removed on purpose. A tool module declares
its name/order/vendor-ELF/our-binaries/cases/controls and calls harness.add_tool() from register(h); the loader imports
the cases/*.py it needs, injects the CORE_API helpers into each module's globals (so a control body calls check()/Tree()/...
by bare name), builds argparse (--only + each tool's --our-* flags) from the discovered tools, and dispatches them in ORDER.
Adding a tool is a NEW cases/<tool>.py and nothing here changes. The contract is cases/README.md.

SCOPED IMPORT (parallel #589 agents in ONE tree): by default the loader imports EVERY cases/*.py, so several agents each
dropping a new cases/<tool>.py concurrently can make one agent's run import another's half-written module -> ImportError ->
a spurious failure (the broken-instrument trap). When the run is scoped to a SUBSET of tools - `--only <tools>` and/or the
`VEXD_ONLY_LOAD=<tools>` env - the loader imports ONLY those tool modules plus the shared helper modules (cases/_top_common.py
and any `_`-prefixed file), so a sibling's broken/incomplete cases/*.py is never imported. The default run (no --only, or
--only listing every discovered tool) imports everything exactly as before. The per-tool isolated invocation is
`make test-vexd-only TOOL=<tool>` (cases/README.md "Parallel/isolated runs"): it builds ONLY that tool's --our-* binaries
and runs ONLY its tool, so a sibling that does not compile yet is neither built nor imported.

WHAT IT IS. Every #589 step (replacing a uClibc vendor CLI with a musl omng applet) needs an instrument that proves the
replacement BEHAVES like the shipped binary - request bytes to the driver, stdout, stderr, exit code, files written, and
the shell commands it runs - on the host, with no hardware. The CORE below builds the VENDOR side of that instrument and
the comparison; each cases/ module proves its tool with its own controls (W761 sec 11.5).

HOW (W761 sec 11.1/11.2, every mechanism MEASURED before it was coded here):
  - A per-case chroot of stock2's uClibc 0.9.33 ld.so + libs, the shipped vendor ELF, /dev/{onu0,optic0} as regular
    files, /fix fixtures and /out record dir, run in tools/image_box.py (W919: `chroot <root> <elf>` under its own binfmt entry, no
    PID namespace, the ELF killed with the harness).
  - The fake GPON device is fakedev.c: a freestanding shared object injected by renaming the vendor copy's DT_NEEDED
    `libgcc_s.so.1` to the same-length `libvxdf0.so.1` (the clishim.c / W476 pattern - only the NEEDED string changes,
    cmp-checked), so its open/close/ioctl precede libc's. It RECORDS every GPON ioctl (CLI arm: the command text; typed
    _IOR/_IOWR: req + _IOC_SIZE + write-direction in-bytes) and ANSWERS from /fix or a seeded PRNG (FUZZ). Every other
    ioctl (TCGETS/SIOC...) goes to the real syscall.
  - Every chroot's /bin/sh is a logging stub (shstub.c): a command a tool runs through system()/popen is recorded (axis 6).

THE SIX AXES (W761 sec 11.3), compared per case: (1) the GPON ioctl stream; (2) stdout; (3)
stderr; (4) exit code; (5) files written under /tmp and /out (minus the two record files); (6) the stub-command log.

EXIT: 0 every control green; 1 a control failed; 2 BROKEN PROBE (no binfmt/qemu/toolchain/vendor ELF, chroot assembly
failed, socket path too long, a mandatory record empty where it must not be) - and argparse's own rc 2 for a usage error;
75 (tools/host_starve.py RC_STARVED, W858) when nothing failed but a TIMED row was left unmeasured by a starved host: such
a row prints "BRKN <row> -- BROKEN PROBE (host starved: ...)" and is appended to $SUITE_STARVED_LOG. Only the interactive
top rows are timed (cases/_top_common.py: the frame must appear, the process must exit after Ctrl-X, each within its
bound on the wall clock, or within it once the tool's own run-queue wait is taken off = BRKN; neither = FAIL).

LIMITATIONS: qemu-user is NOT the kernel (sec 11 and TOOLS.md) - the driver's real ioctl semantics are only exercised by
one bench run per replacement (W761 sec 12 Done-when (e)); the socket/signal/AF_UNIX behaviour is qemu 8.2's emulation.
FUZZ covers VALUES, not control-flow PATHS. The shipped omng binary is not the binary under test on the host (the test
variant adds only --wrap); that gap is closed on the bench. (A qemu-mips 8.2 residual measured for the retired usock tool,
kept because it bites any future AF_UNIX case: a zero-length recv() on an AF_UNIX stream poisons the socket, so the next
send() gets EPIPE - a qemu artefact, not a kernel behaviour; W761 sec 11 residual.)
"""
import argparse, importlib, os, shutil, subprocess, sys, tempfile
import re as _re

HERE = os.path.dirname(os.path.abspath(__file__))
CASES_DIR = os.path.join(HERE, "cases")
CHROOT = shutil.which("chroot") or shutil.which("chroot", path="/usr/sbin:/sbin")
QCPU = os.environ.get("QEMU_CPU", "34Kf")
SHIM_NEEDED = b"libgcc_s.so.1\x00"
SHIM_INJECT = b"libvxdf0.so.1\x00"          # same length as SHIM_NEEDED (13 + NUL); only the NEEDED string changes
CLI_IDS = {"onu": 0x200001ff, "optic": 0x2000c864}

FAILS, PASSES, STARVED = [], [], []
sys.path.insert(0, os.path.dirname(HERE))           # tools/: host_starve.py (W837's run-queue-wait meter)
import host_starve as HS                            # noqa: E402
from image_box import ImageBox, BoxBroken           # noqa: E402  THE box (W919, #658 F-BOX)

# RETIRED tools — a tool whose OUR side left the image has nothing of ours to compare: its cases module is deleted and its
# row here is the verdict (never a silent deletion of coverage). `--only <name>` is refused with the verdict (rc 2); a cases
# module registering a retired name again is a BROKEN PROBE until its row is removed on purpose.
RETIRED = {
    "usock": "RETIRED 2026-10-15 (TASKS #610 / #618, D34): the omci_usock_server applet and usock.sh left the image - no "
             "client of /tmp/omci_usock was left (our omcid uses libuci / libubus, D32(b)). Its last proof (OUR applet vs "
             "the vendor ELF, len {1,255,256,257}, the two EXPECT'd fixes, the 257-accept mutant) is cases/usock.py in git "
             "history; DEVIATIONS.md section G 'usock server removed'.",
}


def check(name, cond, detail=""):
    (PASSES if cond else FAILS).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name, (" -- " + str(detail)) if (detail and not cond) else ""))
    return cond


def judge(name, verdict, detail=""):
    """a TIMED row (W858): verdict = host_starve.verdict(raw_ok, corrected_ok) — PASS / BROKEN (the bound held only with
    the host's run-queue wait taken off: not measured, not failed) / FAIL"""
    if verdict == "BROKEN":
        STARVED.append(name)
        print("BRKN %s -- BROKEN PROBE (host starved: %s)" % (name, detail))
        HS.note_starved(name, str(detail))
        return None
    return check(name, verdict == "PASS", detail)


def broken(msg):
    print("vendor_exec_diff: BROKEN PROBE: " + msg)
    sys.exit(2)


# ------------------------------------------------------------------ build the shim + the sh stub (once) ----------
class Build:
    def __init__(self, a, out):
        self.a = a
        self.out = out
        os.makedirs(out, exist_ok=True)
        gccinc = run_ck([a.cc, "-print-file-name=include"]).strip()
        # the OpenWrt toolchain wrapper needs STAGING_DIR for the hosted (static) sh-stub build; derive it from the cc
        # path (staging_dir/toolchain-X/bin/<cc>) unless the environment already set it (the Makefile exports it).
        staging = os.environ.get("STAGING_DIR") or \
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(a.cc))))
        env = dict(os.environ, STAGING_DIR=staging)
        # a stub libgcc_s.so.1 the shim NEEDs, so the real libgcc_s stays loaded for the vendor tool's soft-float helpers
        stub_c = os.path.join(out, "stub.c")
        open(stub_c, "w").write("int vexd_stub;\n")
        self.libgcc_stub = os.path.join(out, "libgcc_s.so.1")
        run_ck([a.cc, "-fPIC", "-shared", "-nostdlib", "-Wl,-soname,libgcc_s.so.1", "-o", self.libgcc_stub, stub_c], env=env)
        self.shim = os.path.join(out, "libvxdf0.so.1")
        run_ck([a.cc, "-O2", "-fPIC", "-shared", "-nostdlib", "-fno-stack-protector", "-ffreestanding", "-mno-mips16",
                "-nostdinc", "-isystem", gccinc, "-G0", "-mips32r2", "-EB", "-Wl,-soname,libvxdf0.so.1",
                "-o", self.shim, os.path.join(HERE, "fakedev.c"), "-Wl,--no-as-needed", self.libgcc_stub], env=env)
        self.sh = os.path.join(out, "sh")
        run_ck([a.cc, "-static", "-O2", "-mips32r2", "-EB", "-o", self.sh, os.path.join(HERE, "shstub.c")], env=env)
        for p in (self.shim, self.sh):
            if not os.path.isfile(p):
                broken("build did not produce %s" % p)


def run_ck(cmd, env=None):
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode:
        broken("command failed (%s): %s" % (" ".join(cmd), (r.stderr or r.stdout).strip()[:400]))
    return r.stdout


# ------------------------------------------------------------------ one chroot per case -------------------------
LIBS = ("ld-uClibc.so.0", "libc.so.0", "libgcc_s.so.1", "libm.so.0", "libpthread.so.0", "libdl.so.0")


class Tree:
    def __init__(self, a, build, root, dev_regfiles=("onu0", "optic0")):
        self.R = root
        self.a = a
        self.build = build
        for d in ("lib", "dev", "tmp", "bin", "fix/cli", "fix/ior", "fix/force", "out", "proc/driver/onu",
                  "proc/driver/optic"):
            os.makedirs(self.p(d), exist_ok=True)
        s2 = os.path.realpath(a.stock2)
        for lib in LIBS:
            src = os.path.realpath(os.path.join(s2, "lib", lib))
            if not src.startswith(s2 + "/") or not os.path.isfile(src):
                broken("stock2 library lib/%s not found under %s" % (lib, a.stock2))
            shutil.copyfile(src, self.p("lib/" + lib))
        shutil.copyfile(build.shim, self.p("lib/libvxdf0.so.1"))
        shutil.copyfile(build.sh, self.p("bin/sh"))
        os.chmod(self.p("bin/sh"), 0o755)
        for d in dev_regfiles:
            open(self.p("dev/" + d), "w").close()
        open(self.p("fix/mode"), "w").write("fixed")

    def p(self, rel):
        return os.path.join(self.R, rel.lstrip("/"))

    def put_vendor(self, name, dst, inject):
        """copy the shipped vendor ELF to <root>/<dst>; inject the fakedev shim via the NEEDED rename when asked"""
        src = os.path.realpath(os.path.join(self.a.stock2, "opt/lantiq/bin", name))
        if not os.path.isfile(src):
            broken("vendor binary %s not found (%s)" % (name, src))
        dpath = self.p(dst)
        shutil.copyfile(src, dpath)
        if inject:
            inject_shim(dpath)
        os.chmod(dpath, 0o755)
        return dpath

    def reset_out(self):
        for f in ("out/ioctl.log", "out/stublog"):
            open(self.p(f), "w").close()
        for n in os.listdir(self.p("tmp")):
            fp = self.p("tmp/" + n)
            if os.path.isfile(fp):
                os.remove(fp)

    def set_mode(self, mode):
        open(self.p("fix/mode"), "w").write(mode)

    def axes(self, stdout, stderr, rc, primary_file):
        """the six axes as a dict; files = everything under /tmp and /out except the two record files"""
        files = {}
        for base in ("tmp", "out"):
            d = self.p(base)
            for n in sorted(os.listdir(d)):
                if base == "out" and n in ("ioctl.log", "stublog", "acklog"):
                    continue    # the three RECORD files (acklog was the retired usock tool's `primary` axis): never part of `files`
                fp = os.path.join(d, n)
                if os.path.isfile(fp):
                    files["%s/%s" % (base, n)] = open(fp, "rb").read()
        return {"primary": read_bytes(self.p(primary_file)), "stdout": stdout, "stderr": stderr,
                "rc": rc, "files": files, "stub": read_bytes(self.p("out/stublog"))}


def read_bytes(p):
    try:
        return open(p, "rb").read()
    except OSError:
        return b""


def inject_shim(path):
    d = bytearray(open(path, "rb").read())
    i = d.find(SHIM_NEEDED)
    if i < 0 or d.find(SHIM_NEEDED, i + 1) >= 0:
        broken("NEEDED string libgcc_s.so.1 not unique in %s" % path)
    d[i:i + len(SHIM_NEEDED)] = SHIM_INJECT
    open(path, "wb").write(d)


def byte_patch(path, find, repl):
    """ko_mutate.py-style: one occurrence of `find` -> `repl` (same length); BROKEN if not unique"""
    if len(find) != len(repl):
        broken("byte_patch lengths differ")
    d = bytearray(open(path, "rb").read())
    i = d.find(find)
    if i < 0 or d.find(find, i + 1) >= 0:
        broken("patch target %r not unique in %s" % (find, path))
    d[i:i + len(find)] = repl
    open(path, "wb").write(d)


# ------------------------------------------------------------------ runners ------------------------------------
# THE box (W919, tools/image_box.py): the case's minimal tree as it is (no busybox: bare — `chroot TREE ELF`), no PID namespace
# (a case's SIGTERM reaches the ELF with its default action, as `unshare -r -m chroot` did), no /proc, no /dev node bound, the
# private binfmt entry (QEMU_CPU from the env below, 34Kf if a program clears it); the ELF dies with this process (PDEATHSIG)
_BOXES = {}
ENV = {"PATH": "/bin:/usr/bin", "QEMU_CPU": QCPU}


def box_of(tree):
    if tree.R not in _BOXES:
        try:
            _BOXES[tree.R] = ImageBox(tree.R, root=tree.R, binds=(), proc=False, passwd=False, host_devs=(),
                                      fixed_urandom=False, bare=True, pidns=False)
        except BoxBroken as e:
            broken(str(e))
    return _BOXES[tree.R]


def box_popen(tree, argv, env=None, **kw):
    """a guarded Popen of argv (the ELF + its arguments) in the case's tree; kw = subprocess.Popen's (stdin, stdout, …)"""
    return box_of(tree).popen(list(argv), env=dict(env or ENV), **kw)


def run_chroot(tree, argv, timeout=60):
    r = box_of(tree).run(list(argv), env=dict(ENV), timeout=timeout, text=False)
    return r.returncode, r.stdout, r.stderr


# ------------------------------------------------------------------ comparison ---------------------------------
AXES = ("primary", "stdout", "stderr", "rc", "files", "stub")


def compare_axes(a, b):
    """returns {axis: (equal_bool, short_detail)} over the six axes"""
    out = {}
    for k in AXES:
        va, vb = a[k], b[k]
        eq = va == vb
        out[k] = (eq, "" if eq else "A=%r B=%r" % (_short(va), _short(vb)))
    return out


def _short(v):
    if isinstance(v, dict):
        return {k: _short(x) for k, x in v.items()}
    if isinstance(v, bytes):
        return v[:120]
    return v


def all_equal(cmp):
    return all(eq for eq, _ in cmp.values())


def ioctl_evidence(ax):
    """True iff the run recorded at least one GPON ioctl. W761 sec 11.5: a verb that MUST issue one but recorded zero
    is a BROKEN PROBE, never a pass - the real comparison paths call broken() (rc 2) on it."""
    return len(ax["primary"]) > 0


def report_cmp(tag, cmp):
    for k in AXES:
        eq, det = cmp[k]
        print("      %-7s %s%s" % (k, "=" if eq else "DIFF", ("  " + det[:160]) if not eq else ""))


# ------------------------------------------------------------------ the float-aware comparator -----------------
# W761 §5/§11.5 M6: the %f fields (dBm / mW) differ by at most ~1 ULP between musl and uClibc - a DOCUMENTED §G class -
# so a number glued to a §G float unit is compared within a tight tolerance; every other byte is compared exactly. The
# uW/mV/mA/V/K fields are %d.%02d (integer) and stay EXACT.
_FLOAT_UNIT = _re.compile(rb"(-?\d+\.\d+|-?inf|-?nan)(dBm|mW)")
FLOAT_TOL = 0.02   # two units in the last printed place: accepts a 1-ULP/rounding delta, rejects a real divergence


def _mask_floats(line):
    vals = []
    def repl(m):
        vals.append((m.group(1), m.group(2)))
        return b"<F" + m.group(2) + b">"
    return _FLOAT_UNIT.sub(repl, line), vals


def float_aware_line_eq(lv, lo, tol=FLOAT_TOL):
    """True iff the two lines are equal once the §G float fields (numbers glued to dBm/mW) are compared within `tol`
    and every other byte is compared exactly."""
    if lv == lo:
        return True
    mv, fv = _mask_floats(lv)
    mo, fo = _mask_floats(lo)
    if mv != mo or len(fv) != len(fo):
        return False
    for (av, uv), (ao, uo) in zip(fv, fo):
        if uv != uo:
            return False
        if av == ao:
            continue
        if b"inf" in av or b"inf" in ao or b"nan" in av or b"nan" in ao:
            return False          # inf/nan must match exactly (they are not within a numeric tolerance)
        if abs(float(av) - float(ao)) > tol:
            return False
    return True


def float_aware_stdout_eq(av, bv, tol=FLOAT_TOL):
    la, lb = av.split(b"\n"), bv.split(b"\n")
    if len(la) != len(lb):
        return False, "line count %d vs %d" % (len(la), len(lb))
    for i, (x, y) in enumerate(zip(la, lb)):
        if not float_aware_line_eq(x, y, tol):
            return False, "line %d: %r vs %r" % (i, x[:120], y[:120])
    return True, ""


# ------------------------------------------------------------------ auto-discovery of the cases modules ---------
# The CORE helpers a cases/ module (and cases/_top_common.py) calls by BARE NAME. The loader injects these into each
# module's globals after import, so a moved control body stays byte-identical to its pre-refactor form. See cases/README.md.
CORE_API = ("check", "judge", "HS", "broken", "Tree", "compare_axes", "all_equal", "report_cmp", "_short", "AXES", "ioctl_evidence",
            "run_chroot", "box_popen", "byte_patch", "read_bytes", "float_aware_stdout_eq", "float_aware_line_eq", "CHROOT", "QCPU")


class Tool:
    def __init__(self, name, order, vendor_elf, our_bins, run):
        self.name = name            # the --only token and the assertion-name prefix
        self.order = order          # dispatch order (lower runs first)
        self.vendor_elf = vendor_elf  # the shipped ELF under opt/lantiq/bin (documentation / preflight)
        self.our_bins = our_bins    # [(flag, help), ...] -> argparse --our-* flags (dest = flag without -- , - -> _)
        self.run = run              # run(a, build, workroot): this tool's whole control block


class Harness:
    """Passed to each cases module's register(h); the one documented registration interface."""
    def __init__(self):
        self.tools = []
        self.all_tool_stems = []    # every cases/<stem>.py that is a tool candidate (not _-prefixed), imported or NOT

    def add_tool(self, name, order, vendor_elf, our_bins, run):
        self.tools.append(Tool(name, order, vendor_elf, our_bins, run))


def requested_load_scope():
    """The set of tool names this run is scoped to, or None for 'load everything'. Sources, UNIONed: the VEXD_ONLY_LOAD
    env and any --only on argv (`--only a,b` or `--only=a,b`). None when NEITHER is given, so the default run imports
    every cases module exactly as before. Peeked from argv/env because load_cases() runs before argparse (the --only
    default and the per-tool --our-* flags are built FROM the discovered tools)."""
    names, given = set(), False
    env = os.environ.get("VEXD_ONLY_LOAD")
    if env and env.strip():
        given = True
        names.update(t for t in env.replace(",", " ").split() if t)
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--only" and i + 1 < len(argv):
            given = True
            names.update(t for t in argv[i + 1].split(",") if t)
            i += 2
            continue
        if tok.startswith("--only="):
            given = True
            names.update(t for t in tok[len("--only="):].split(",") if t)
        i += 1
    return names if given else None


def load_cases(want=None):
    """Import the needed cases/*.py, inject CORE_API into each module's globals (so their bare-name calls resolve to the
    core helpers), and let the tool modules register themselves. A module is a TOOL iff it defines register(); the others
    (cases/_top_common.py, any `_`-prefixed file) are shared helpers that only receive the injection.

    When `want` is a set (the run is scoped via --only / VEXD_ONLY_LOAD and does NOT cover every discovered tool), ONLY
    those tool modules are imported; a shared helper (cases/_top_common.py) loads TRANSITIVELY via the importing tool's
    `from _top_common import ...`, so a helper is pulled in iff a loaded tool needs it, and a sibling agent's
    broken/incomplete cases/*.py that no loaded tool imports is never imported (the broken-instrument trap). When `want`
    is None, or names every discovered tool, every cases/*.py is imported exactly as before. Returns a Harness with tools
    order-sorted; harness.all_tool_stems lists every discovered tool candidate whether imported or not (used to absorb a
    non-loaded sibling's --our-* flags in main)."""
    if CASES_DIR not in sys.path:
        sys.path.insert(0, CASES_DIR)
    api = {n: globals()[n] for n in CORE_API}
    harness = Harness()
    stems = sorted(fn[:-3] for fn in os.listdir(CASES_DIR) if fn.endswith(".py") and not fn.startswith("__"))
    tool_stems = [s for s in stems if not s.startswith("_")]
    harness.all_tool_stems = tool_stems
    if want is None or want >= set(tool_stems):
        to_import = stems                                      # default, or --only lists every tool: import everything
    else:
        to_import = [s for s in tool_stems if s in want]       # SCOPED: import ONLY the requested tool modules
    for n in to_import:
        importlib.import_module(n)                             # a shared helper loads transitively from the tool that needs it
    # Inject CORE_API into EVERY cases-dir module now resident (covers a transitively-imported helper like _top_common),
    # then register. Injection is post-import, so a module's bare-name CORE_API calls (all inside run()/controls) resolve.
    cases_mods = [m for m in sys.modules.values()
                  if getattr(m, "__file__", None) and os.path.dirname(os.path.abspath(m.__file__)) == CASES_DIR]
    for m in cases_mods:
        m.__dict__.update(api)          # make the core helpers available as bare names inside the module
    for m in cases_mods:
        if hasattr(m, "register"):
            m.register(harness)
    back = sorted(t.name for t in harness.tools if t.name in RETIRED)
    if back:
        broken("a RETIRED tool registered again: %s - remove its RETIRED row on purpose (with the reason it is back)"
               % ", ".join(back))
    harness.tools.sort(key=lambda t: t.order)
    return harness


# ------------------------------------------------------------------ preflight ----------------------------------
def preflight(a):
    try:                                     # the box's own preconditions (binfmt, qemu, the private entry, namespaces)
        import image_box
        image_box.precheck()
    except BoxBroken as e:
        broken(str(e))
    for k in ("cc", "stock2"):
        if not getattr(a, k):
            broken("missing --%s" % k)
    if not os.path.isdir(a.stock2):
        broken("--stock2 is not a directory: %s" % a.stock2)
    r = subprocess.run([a.cc, "--version"], capture_output=True, text=True)
    if r.returncode:
        broken("cc not runnable: %s" % a.cc)
    # catch a wrong --stock2 (or a host-architecture rootfs) early: the vendor ELFs must be big-endian MIPS EXEC. The probe
    # is the donor's `onu` (it was omci_usock_server until that tool was RETIRED, 2026-10-15 — any donor ELF serves).
    if a.readelf:
        probe = os.path.join(a.stock2, "opt/lantiq/bin/onu")
        if not os.path.isfile(probe):
            broken("vendor binary not found under --stock2: %s" % probe)
        h = subprocess.run([a.readelf, "-hW", probe], capture_output=True, text=True)
        if h.returncode or "MIPS" not in h.stdout or "big endian" not in h.stdout:
            broken("vendor ELF is not big-endian MIPS (wrong --stock2?): %s" % probe)


def main():
    want = requested_load_scope()
    harness = load_cases(want)
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock2", required=True, help="stock2 rootfs (libs + opt/lantiq/bin vendor ELFs)")
    ap.add_argument("--cc", required=True, help="cross gcc (mips-openwrt-linux-gcc)")
    ap.add_argument("--readelf", default="", help="cross readelf (optional: a MIPS sanity check on --stock2)")
    ap.add_argument("--work", default=None, help="work dir (default: a short mkdtemp under TMPDIR, for the AF_UNIX path)")
    ap.add_argument("--only", default=",".join(t.name for t in harness.tools),
                    help="comma list of tools to run (discovered: %s)" % ",".join(t.name for t in harness.tools))
    for t in harness.tools:                 # each tool's --our-* flags, declared by its module (no central edit)
        for flag, helptext in t.our_bins:
            # argparse %-formats every help string: a module's literal '%' (otop's "%2.1f") crashed --help.
            ap.add_argument(flag, default="", help=helptext.replace("%", "%%"))
    ap.add_argument("--keep", action="store_true", help="keep the work dir")
    # When scoped (--only / VEXD_ONLY_LOAD), the non-loaded tools' modules are not imported, so their --our-* flags are
    # unknown to argparse - yet the Makefile's isolated run passes the FULL $(VEXD_ARGS). Absorb a leftover ONLY when it
    # is a `--our-<stem>`/`--our-<stem>-...` flag (and its following value) for a DISCOVERED-but-not-loaded tool; every
    # other unknown arg is still a usage error (a typo must NOT pass silently - CLAUDE.md PROCESS 6). In the default run
    # `absorb` is empty, so any leftover errors exactly as argparse would today.
    a, extra = ap.parse_known_args()
    absorb = (set(harness.all_tool_stems) - {t.name for t in harness.tools}) if want is not None else set()
    bad, i = [], 0
    while i < len(extra):
        tok = extra[i]
        if tok.startswith("--our-"):
            stem = tok[len("--our-"):].split("=", 1)[0].split("-", 1)[0]
            if stem in absorb:
                i += 1
                if i < len(extra) and not extra[i].startswith("-"):
                    i += 1          # swallow the flag's path value (space form: `--our-gtop /abs/path`)
                continue
        bad.append(tok)
        i += 1
    if bad:
        ap.error("unrecognized arguments: %s" % " ".join(bad))
    progs = [p for p in a.only.split(",") if p]
    for p in progs:
        if p in RETIRED:
            broken("tool '%s' is %s" % (p, RETIRED[p]))
    preflight(a)
    # Each run does its own `unshare -r -m chroot` (measured to work for otop and the retired usock tool; no outer namespace
    # needed). The work root must be SHORT for any AF_UNIX case (the retired usock tool's socket lived at <root>/tmp/omci_usock;
    # sun_path caps at 108 bytes),
    # so the repo's build/scratch path (already ~70 bytes) overflows it. Default to a short mkdtemp under /tmp (the
    # harness's own runtime dir; the AF_UNIX limit requires it - the Makefile relies on this default, not --work).
    if a.work:
        workroot = os.path.realpath(a.work)
        os.makedirs(workroot, exist_ok=True)
        rmwork = False          # never auto-delete a user-provided --work dir
    else:
        workroot = tempfile.mkdtemp(prefix="vexd.", dir="/tmp")
        rmwork = not a.keep
    try:
        build = Build(a, os.path.join(workroot, "build"))
        for t in harness.tools:
            if t.name in progs:
                t.run(a, build, workroot)
    finally:
        if rmwork and not a.keep:
            shutil.rmtree(workroot, ignore_errors=True)
    print("vendor_exec_diff: %d passed, %d failed%s%s"
          % (len(PASSES), len(FAILS), (": " + ", ".join(FAILS)) if FAILS else "",
             ("; %d BROKEN PROBE (host starved): %s" % (len(STARVED), ", ".join(STARVED))) if STARVED else ""))
    if not PASSES:
        broken("nothing asserted")
    return HS.end_rc(len(FAILS), len(STARVED))


if __name__ == "__main__":
    sys.exit(main())
