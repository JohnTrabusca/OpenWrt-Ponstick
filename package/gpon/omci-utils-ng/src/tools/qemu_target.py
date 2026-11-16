# SPDX-License-Identifier: GPL-2.0-only
"""qemu_target.py -- THE library path of an image's dynamic MIPS program run under qemu-user with a prefix (`-L ROOT` or
QEMU_LD_PREFIX=ROOT): one helper, used at every such call site.

WHY: qemu-user looks a guest path up inside the prefix and, when the prefix lacks it, FALLS BACK TO THE HOST PATH. The image's
loader (musl's, and stock2's uClibc) probes its default directories in turn (/lib, /usr/local/lib, /usr/lib): for a library the
image keeps in /usr/lib, the /lib probe misses the prefix and lands on the HOST's /lib. Debian keeps its x86 libraries in
/usr/lib/x86_64-linux-gnu, so that probe found nothing and the loader went on to the image's /usr/lib. Arch's /lib IS /usr/lib:
the guest loader mapped the host's x86 libjson-c and stopped ("Error loading shared library libjson-c.so.5: Exec format error",
"symbol not found"; every test running the image's ucode failed, 2026-11-11). Naming the image's own library directories by their
HOST paths (LD_LIBRARY_PATH, read by musl and uClibc before the defaults) makes each probe find the image's file or nothing: the
host path of ROOT/usr/lib exists only as the image's directory.

    <FINDER below, verbatim>
    sys.path.insert(0, _qemu_target_dir())
    import qemu_target
    [qemu, "-cpu", "34Kf", "-L", root] + qemu_target.args(root) + [prog, ...]     # an argv: the GUEST's environment only
    env.update(qemu_target.env(root))                                              # beside QEMU_LD_PREFIX in an environment

    $(QEMU) -cpu 34Kf -L $(ROOT) $$(python3 tools/qemu_target.py --args $(ROOT)) $(ROOT)/usr/bin/ucode …  # a Makefile recipe

A Python importer finds this file with FINDER (`python3 qemu_target.py --finder` prints it), copied verbatim above its
`sys.path.insert(0, _qemu_target_dir())`: it walks up from the importer's own file, so a COPY of the importer — a mutation
harness's tree under omci-utils-ng/build/scratch/ — finds omci-utils-ng/tools too (W1257: a path computed relative to the
importer named a tools/ that no copy has, and the r682 bless's omci_ngd / qos_hw / vlan_hw mutation controls all died on
"No module named 'qemu_target'"). one_way_lint's qprefix rule fails an importer without it.
`args()` sets the variable in the guest only (`qemu -E`); `env()` is for callers that hand qemu its prefix by environment. There
qemu copies the variable into the guest, and host programs in the same environment ignore the image's MIPS libraries (glibc's
loader skips an object of another machine).
`--finder` prints FINDER. `--args ROOT` prints args(ROOT) as shell words for a Makefile recipe or a shell site (W1248: test-kb's recipe ran the image's
ucode with `$(QEMU) -L` and no library path); it refuses (rc 2) a ROOT that is not a directory or whose path holds white space,
which no unquoted word list can carry.
LIMITATIONS: a library the image does not have at all still falls back to the host path and fails as before (the image is
incomplete: the test is right to fail). A static program needs neither (no loader). `python3 qemu_target.py --selftest` runs the
image's ucode with and without the path (BROKEN PROBE, rc 2, when there is no image or no qemu).
"""
import os
import shutil
import subprocess
import sys

DIRS = ("usr/lib", "lib")

# THE way a Python file finds this module (W1257): copied verbatim, then `sys.path.insert(0, _qemu_target_dir())`. Walking up
# from the importer's real path, at each level it takes tools/ (inside omci-utils-ng) or omci-utils-ng/tools/ (the repo root,
# from port_scoping/scripts/); none above the importer is a BROKEN PROBE.
FINDER = '''def _qemu_target_dir():
    """omci-utils-ng/tools (qemu_target.py), walking up from this file: a COPY of it under build/scratch finds it too (W1257)"""
    d = os.path.dirname(os.path.realpath(__file__))
    while True:
        for t in ("tools", "omci-utils-ng/tools"):
            if os.path.isfile(os.path.join(d, t, "qemu_target.py")):
                return os.path.join(d, t)
        if d == os.path.dirname(d):
            sys.exit("BROKEN PROBE: no tools/qemu_target.py above " + os.path.realpath(__file__))
        d = os.path.dirname(d)
'''


def lib_path(root):
    """the image's library directories by their host paths, /usr/lib first (where the image keeps its shared libraries)"""
    r = os.path.abspath(root)
    return ":".join(os.path.join(r, d) for d in DIRS if os.path.isdir(os.path.join(r, d)))


def args(root):
    """qemu options that give the GUEST the image's library path"""
    return ["-E", "LD_LIBRARY_PATH=" + lib_path(root)]


def env(root):
    """the same path for an environment that already names the prefix (QEMU_LD_PREFIX)"""
    return {"LD_LIBRARY_PATH": lib_path(root)}


def _selftest():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.join(here, "../../openwrt-build/openwrt/build_dir/target-mips_24kc_musl/root-lantiq")
    qemu = shutil.which("qemu-mips-static")
    ucode = os.path.join(root, "usr/bin/ucode")
    if not qemu or not os.access(ucode, os.X_OK):
        print("qemu_target selftest: BROKEN PROBE: no qemu-mips-static or no image ucode at %s" % ucode)
        return 2
    prog = ["-e", 'print(sprintf("%J", json("[1]")))']
    base = [qemu, "-cpu", "34Kf", "-L", root]
    fixed = subprocess.run(base + args(root) + [ucode] + prog, capture_output=True, text=True, timeout=60)
    bare = subprocess.run(base + [ucode] + prog, capture_output=True, text=True, timeout=60)
    fails = []
    if fixed.returncode != 0 or fixed.stdout.strip() != "[ 1 ]":
        fails.append("with the image's library path the image's ucode does not run (rc %d, %r %r)"
                     % (fixed.returncode, fixed.stdout[:80], fixed.stderr[:160]))
    # the control: says whether THIS host has the fallback hazard (it reads either way; only the fixed run must pass)
    hazard = bare.returncode != 0 and ("Exec format error" in bare.stderr or "symbol not found" in bare.stderr)
    for f in fails:
        print("qemu_target selftest FAIL: " + f)
    if not fails:
        print("qemu_target selftest OK (the image's ucode runs with the path; without it this host %s)"
              % ("loads a HOST library — the hazard the path removes" if hazard else "happens to find the image's libraries"))
    return 1 if fails else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a in (["-h"], ["--help"]):
        print(__doc__)
        sys.exit(0)
    if a == ["--finder"]:
        print(FINDER, end="")
        sys.exit(0)
    if len(a) == 2 and a[0] == "--args":
        w = args(a[1])
        if not os.path.isdir(a[1]) or any(c.isspace() for c in "".join(w)):
            print("qemu_target: %s: not a directory, or a path with white space (no unquoted word list carries it)" % a[1],
                  file=sys.stderr)
            sys.exit(2)
        print(" ".join(w))
        sys.exit(0)
    if a != ["--selftest"]:
        print("usage: qemu_target.py --selftest | --args ROOT | --finder", file=sys.stderr)
        sys.exit(3)
    sys.exit(_selftest())
