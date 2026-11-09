#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""envlock_test.py — omng_env.c's bounded wait for the U-Boot environment lock (TASKS #732, W1147) on the MIPS build, end to end:
envlock_prog (src/common/envlock_prog.c) opens a FILE-backed env in an image box whose /proc is the host's, while a HOLDER process
on the host (named "envholder" by prctl) holds /var/lock/fw_printenv.lock of the box's root with flock(2) — the lock every fw_*
tool and every omci-utils-ng env reader takes.

THE CASES (each asserts the outcome AND the log lines; the holder's pid is the one /proc/locks must name):
  free      nobody holds the lock: read at once, no lock line
  short     the holder lets go after 300 ms (a reader's normal hold is ≤ ~70 ms on the unit: omng_env.h): read, NO lock line —
            until W1147 any contention printed the notice
  long      held 2.5 s, a 5 s bound: read; ONE notice naming "pid <holder> (envholder)" after 1000 ms, "waiting up to 4000 ms
            more"; no warning
  stuck     held 4 s, a 2 s bound: not read (-ETIMEDOUT, -145 on MIPS), within the bound; the notice, then the warning "still held by pid <holder> (envholder)
            after 2000 ms: gave up waiting"
--mutants: each MUTANT of lock_take / lock_holder (a copy of the sources with one rule removed) must fail a case.

    envlock_test.py --mips-build "<cc cmd with {dir} {out}>" --work <.../build/scratch/envlock> [--mutants]
rc 0 all PASS · 1 a case FAILED (or a mutant survived) · 2 BROKEN PROBE (the build failed, the program printed no result line,
the holder never took the lock) · 3 usage
LIMITS: timing cases on a loaded host — the short case's holder lets go at 300 ms against a 1000 ms quiet wait (3x), the long
case's at 2500 against 5000; a host starved for seconds can still fail them (the run says the waited ms).
"""
import argparse, os, re, shutil, struct, subprocess, sys, zlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from image_box import ImageBox  # noqa: E402  (W929: THE image box)

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = ["envlock_prog.c", "omng_env.c", "omng_env.h", "omng_envsafe.h", "omng_paths.h"]
ES = 0x10000
VARS = "bootcmd=run flash_flash\0committed_image=0\0image0_is_valid=1\0"
HOLDER = r'''
import ctypes, fcntl, os, sys, time
ctypes.CDLL(None).prctl(15, b"envholder", 0, 0, 0)          # PR_SET_NAME: /proc/<pid>/comm
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT, 0o666)
fcntl.flock(fd, fcntl.LOCK_EX)
sys.stdout.write("held %d\n" % os.getpid()); sys.stdout.flush()
time.sleep(float(sys.argv[2]))
fcntl.flock(fd, fcntl.LOCK_UN)
'''


def copy(flag):
    data = VARS.encode().ljust(ES - 5, b"\0")
    return struct.pack(">I", zlib.crc32(data) & 0xffffffff) + bytes([flag]) + data


def build_root(R, prog):
    if os.path.lexists(R):
        shutil.rmtree(R)
    for d in ("etc", "dev", "proc", "tmp", "var/lock", "bin"):
        os.makedirs(os.path.join(R, d))
    open(os.path.join(R, "dev/null"), "w").close()
    open(os.path.join(R, "etc/fw_env.config"), "w").write("/dev/envfile 0x0 0x10000 0x10000\n"
                                                           "/dev/envfile 0x40000 0x10000 0x10000\n")
    img = bytearray(b"\xff" * 0x80000)
    img[0:ES] = copy(1)
    img[0x40000:0x40000 + ES] = copy(0)
    open(os.path.join(R, "dev/envfile"), "wb").write(bytes(img))
    open(os.path.join(R, "var/lock/fw_printenv.lock"), "w").close()
    shutil.copy(prog, os.path.join(R, "bin/prog"))
    os.chmod(os.path.join(R, "bin/prog"), 0o755)


def one_case(work, prog, name, hold_s, lock_ms):
    """-> (ok, text) or (None, text) for a broken probe"""
    R = os.path.join(work, "root")
    build_root(R, prog)
    holder = None
    hpid = None
    if hold_s:
        holder = subprocess.Popen([sys.executable, "-c", HOLDER, os.path.join(R, "var/lock/fw_printenv.lock"), str(hold_s)],
                                  stdout=subprocess.PIPE, text=True)
        line = holder.stdout.readline()
        m = re.match(r"held (\d+)$", line.strip())
        if not m:
            holder.kill()
            return None, "the holder never took the lock (%r)" % line
        hpid = int(m.group(1))
    box = ImageBox(R, root=R, binds=(), bare=True, pidns=False, proc="host", netns=True, host_devs=(), passwd=False,
                   fixed_urandom=False)
    p = box.run(["/bin/prog", "read", str(lock_ms), "committed_image"], env=None, text=True, errors="replace", timeout=120,
                wrap=("timeout", "-s", "KILL", "60"))
    if holder:
        holder.wait(timeout=30)
    out, err = (p.stdout or "").strip(), p.stderr or ""
    m = re.match(r"rc=(-?\d+) ms=(\d+) value=(\S+)$", out)
    if not m:
        return None, "no result line (rc %s): %r %r" % (p.returncode, out, err[-300:])
    rc, ms, val = int(m.group(1)), int(m.group(2)), m.group(3)
    # slog's stderr copy is "TAG: MSG" (slog.h SLOG_STDERR) and the message itself starts with the caller's tag
    notices = [l[len("envlock: "):] if l.startswith("envlock: ") else l for l in err.splitlines() if "U-Boot environment lock" in l]
    who = "pid %d (envholder)" % hpid if hpid else None
    why = []
    if name in ("free", "short", "long") and (rc != 0 or val != "0"):
        why.append("not read: rc %d value %s" % (rc, val))
    if name in ("free", "short") and notices:
        why.append("a lock line for a wait of %d ms: %r" % (ms, notices))
    if name == "long":
        want = "envlock: U-Boot environment lock /var/lock/fw_printenv.lock held by %s for 1000 ms already: waiting up to " \
               "4000 ms more" % who
        if notices != [want]:
            why.append("the lines %r, not [%r]" % (notices, want))
        if ms < 2000:
            why.append("read after %d ms: the holder let go at 2500" % ms)
    if name == "stuck":
        want = ["envlock: U-Boot environment lock /var/lock/fw_printenv.lock held by %s for 1000 ms already: waiting up to "
                "1000 ms more" % who,
                "envlock: U-Boot environment lock /var/lock/fw_printenv.lock still held by %s after 2000 ms: gave up waiting" % who]
        if rc != -145 or val != "-":
            why.append("rc %d value %s (want -145 = -ETIMEDOUT on MIPS, nothing read)" % (rc, val))
        if ms > 2600:
            why.append("waited %d ms: the 2000-ms bound not kept" % ms)
        if notices != want:
            why.append("the lines %r, not %r" % (notices, want))
    return not why, "waited %d ms%s" % (ms, ("; " + "; ".join(why)) if why else "")


CASES = [("free", 0, 5000), ("short", 0.3, 5000), ("long", 2.5, 5000), ("stuck", 4.0, 2000)]

# each removes ONE rule; the file and the exact text replaced
MUTANTS = [
    ("notice_on_any_wait", "omng_env.c", "\t\tu32 quiet = lock_ms < OMNG_UENV_LOCK_NOTICE_MS ? lock_ms : OMNG_UENV_LOCK_NOTICE_MS;",
     "\t\tu32 quiet = 1;"),
    ("holder_unnamed", "omng_env.c", "\tif (fstat(fd, &st)) return;", "\treturn;"),
    ("holder_wrong_inode", "omng_env.c", " && ino == (unsigned long long)st.st_ino && p > 0)", " && p > 0)"),
    ("no_giveup_warning", "omng_env.c", "\t\tif (r == -ETIMEDOUT) {\n\t\t\tlock_holder(fd, who, sizeof who);",
     "\t\tif (0) {\n\t\t\tlock_holder(fd, who, sizeof who);"),
    ("bound_not_kept", "omng_env.c", "\t\t\tr = io_flock_timeout(fd, LOCK_EX, lock_ms - quiet);",
     "\t\t\tr = io_flock_timeout(fd, LOCK_EX, lock_ms);"),
]


def run_all(work, prog, quiet=False):
    fails = 0
    for name, hold, ms in CASES:
        ok, txt = one_case(work, prog, name, hold, ms)
        if ok is None:
            if not quiet:
                print("%-8s BROKEN PROBE: %s" % (name, txt))
            return None
        fails += not ok
        if not quiet:
            print("%-8s %s %s" % (name, "PASS" if ok else "FAIL", txt))
    return fails


def build(cmd, d, out):
    p = subprocess.run(cmd.format(dir=d, out=out), shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode == 0, p.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mips-build", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--mutants", action="store_true")
    a = ap.parse_args()
    work = os.path.realpath(a.work)
    if not work.endswith("/build/scratch/envlock"):
        print("envlock_test: refusing work dir %r (must end in /build/scratch/envlock)" % work)
        return 3
    if os.path.lexists(work):
        shutil.rmtree(work)
    os.makedirs(work)
    srcd = os.path.join(work, "src")
    os.makedirs(srcd)
    for f in SRC:
        shutil.copy(os.path.join(HERE, f), srcd)
    prog = os.path.join(work, "envlock_prog")
    ok, log = build(a.mips_build, srcd, prog)
    if not ok:
        print("envlock_test: BROKEN PROBE: the build failed\n" + log)
        return 2
    fails = run_all(work, prog)
    if fails is None:
        return 2
    print("envlock_test: %s" % ("all cases PASS" if not fails else "%d case(s) FAIL" % fails))
    if fails:
        return 1
    if not a.mutants:
        return 0
    survived = 0
    for mname, f, old, new in MUTANTS:
        md = os.path.join(work, "mut_" + mname)
        shutil.copytree(srcd, md)
        p = os.path.join(md, f)
        t = open(p).read()
        if t.count(old) != 1:
            print("mutant %-20s BROKEN PROBE: the text to replace occurs %d times in %s" % (mname, t.count(old), f))
            return 2
        open(p, "w").write(t.replace(old, new))
        mp = os.path.join(md, "envlock_prog")
        ok, log = build(a.mips_build, md, mp)
        if not ok:
            print("mutant %-20s BROKEN PROBE: does not build\n%s" % (mname, log))
            return 2
        r = run_all(os.path.join(md, "w"), mp, quiet=True)
        if r is None:
            print("mutant %-20s CAUGHT (a case could not run)" % mname)
        elif r:
            print("mutant %-20s CAUGHT (%d case(s) failed)" % (mname, r))
        else:
            print("mutant %-20s SURVIVED" % mname)
            survived += 1
    print("envlock_test: %d mutants, %d survived" % (len(MUTANTS), survived))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
