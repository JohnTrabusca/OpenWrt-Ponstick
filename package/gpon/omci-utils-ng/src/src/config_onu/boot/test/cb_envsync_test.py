#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""cb_envsync_test.py --prog build/mips/cb_envsync_co --work DIR — #CLONE-DELTA(native bring-up) D-6 (TASKS #657 step B, W888;
W884 §4.6 / K3): onu.sh's `fw_setenv nDyingGaspEnable 0` became config_onu's env writer, which must keep uboot-tools'
rule — fw_env.c marks the env dirty when the value changes OR the two copies' data differ OR a copy's CRC is bad (a RESYNC:
the current copy written over the other; ENV_WRITE_AT_BOOT_R569.md) — where co_env_set alone writes only on a change.
Each case: a synthetic redundant env file (two copies at 0x0 and 0x40000, fake values), the writer run once in a user-namespace
chroot under qemu (binfmt), the file compared before/after. Expected per case, for `sync` (co_env_set_sync) and `plain`
(co_env_set, the control that shows the difference is real):
  agree    copies equal, the value already 0          sync: no write              plain: no write
  differ   copy 0 current, copy 1 older (other data)  sync: WRITE, copies equal   plain: no write
  badcrc   copy 1's CRC bad                           sync: WRITE, copies equal   plain: no write
  change   copies equal, the value 1                  sync: write                 plain: write
  absent   copies equal, no nDyingGaspEnable          sync: write (created)       plain: write
  bothbad  both CRCs bad                              sync: refused, no write     plain: refused (fw_env would write its
                                                      DEFAULT environment here: never copied)
TASKS #632 (b) — the OLT's emergency-stop latch (O7) left the env for /etc/omci-ng/ploam_emergency_stop_state (omng_estop.h):
the same program's `estop-boot` (config_onu boot's read, co_estop_boot) and `estop-store 0|1` (omcid's write, omng_estop_store),
each case on a fresh root, a STEP list run in order, checked after each step (estop / file / env variable / env image unchanged):
  none        no file, no variable                      -> 0; NOTHING written (no file, the env image byte-equal: the steady state)
  env1/env0   the variable 1 / 0, no file               -> 1 / 0; the file written with it, the variable deleted (copies valid)
  envjunk     the variable 7                            -> 0 (the old reader's rule); file "0", the variable deleted
  envcut      the variable "1=x"                        -> 1 (falcon_cut_f2: the value up to a '='); file "1", deleted
  file1       the file "1", no variable                 -> 1; the env image byte-equal
  file1env0   the file "1" and a leftover variable 0    -> 1 (the file decides); the file kept, the variable deleted
  filejunk / filecrlf  the file "2" / "1\r\n"            -> 0 / 1
  reboot      env1, then a second boot                  -> 1 both times; the second writes NOTHING (the move happens once)
  reset       env1, /etc/omci-ng removed (a factory reset: the overlay), a second boot -> 0, nothing written
  nostore     env1 with /etc/omci-ng a FILE (the file cannot be written) -> 1 from the variable, which STAYS
  bothbad     the variable 1 in an env whose copies both fail their CRC -> 0, nothing written (unreadable, as the old read)
  store       omcid's latch: store 1 -> the file "1", boot -> 1 (a restart keeps the stop); store 0 -> "0", boot -> 0; no
              env write anywhere
--only estop: the estop cases alone (the guard of boot/test/cb_estop_mutate.py: each of its mutants must make them FAIL).
rc 0 PASS · 1 a case failed · 2 BROKEN (the program did not run). Run under port_scoping/scripts/host_guard.sh."""
import argparse, os, shutil, struct, subprocess, sys, zlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "tools"))
from image_box import run_root  # noqa: E402  (W929: THE image box)

SIZE = 0x10000
BASE = {"bootdelay": "3", "ethaddr": "ac:9a:96:00:00:01", "nSerial": "HWTC00000001", "asc0": "1", "goi_calibrated": "1"}


def image(kv, flag, crc_ok=True):
    data = b"".join(("%s=%s" % (k, v)).encode() + b"\0" for k, v in kv.items()) + b"\0"
    body = data + b"\0" * (SIZE - 5 - len(data))
    crc = zlib.crc32(body) & 0xffffffff
    if not crc_ok:
        crc ^= 0xdeadbeef
    return struct.pack(">I", crc) + bytes([flag]) + body


def envfile(c0, c1):
    return c0 + b"\xff" * (0x40000 - SIZE) + c1 + b"\xff" * (0x40000 - SIZE)


def copies(raw):
    return raw[:SIZE], raw[0x40000:0x40000 + SIZE]


def kv_of(img):
    out = {}
    for e in img[5:].split(b"\0\0")[0].split(b"\0"):
        k, _, v = e.decode("latin1").partition("=")
        if k:
            out[k] = v
    return out


def crc_ok(img):
    return zlib.crc32(img[5:]) & 0xffffffff == struct.unpack(">I", img[:4])[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prog", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", choices=("estop",), help="only the estop cases (cb_estop_mutate.py's guard)")
    a = ap.parse_args()
    if not os.path.isfile(a.prog):
        print("cb_envsync_test: BROKEN: no %s" % a.prog)
        return 2
    z = dict(BASE, nDyingGaspEnable="0")
    older = dict(BASE, nDyingGaspEnable="0", rebootcause="1")
    cases = {
        "agree": (image(z, 1), image(z, 0)),
        "differ": (image(z, 1), image(older, 0)),
        "badcrc": (image(z, 1), image(z, 0, crc_ok=False)),
        "change": (image(dict(BASE, nDyingGaspEnable="1"), 1), image(dict(BASE, nDyingGaspEnable="1"), 0)),
        "absent": (image(BASE, 1), image(BASE, 0)),
        "bothbad": (image(z, 1, crc_ok=False), image(z, 0, crc_ok=False)),
    }
    want = {("agree", "sync"): "nowrite", ("agree", "plain"): "nowrite", ("differ", "sync"): "resync",
            ("differ", "plain"): "nowrite", ("badcrc", "sync"): "resync", ("badcrc", "plain"): "nowrite",
            ("change", "sync"): "write", ("change", "plain"): "write", ("absent", "sync"): "write", ("absent", "plain"): "write",
            ("bothbad", "sync"): "refused", ("bothbad", "plain"): "refused"}
    fails = 0
    for (case, mode), w in ([] if a.only == "estop" else want.items()):
        R = os.path.join(a.work, "root")
        shutil.rmtree(R, ignore_errors=True)
        for d in ("etc", "dev", "proc", "tmp", "var/lock", "var/run", "bin"):
            os.makedirs(os.path.join(R, d))
        open(os.path.join(R, "dev/null"), "w").close()
        open(os.path.join(R, "proc/mtd"), "w").write('dev:    size   erasesize  name\nmtd1: 00080000 00010000 "uboot_env"\n')
        open(os.path.join(R, "etc/fw_env.config"), "w").write("/dev/envfile 0x0 0x10000 0x10000\n"
                                                               "/dev/envfile 0x40000 0x10000 0x10000\n")
        raw0 = envfile(*cases[case])
        open(os.path.join(R, "dev/envfile"), "wb").write(raw0)
        shutil.copy(a.prog, os.path.join(R, "bin/prog"))
        os.chmod(os.path.join(R, "bin/prog"), 0o755)
        p = run_root(R, ["/bin/prog", mode, "nDyingGaspEnable=0"], host_devs=())   # (the root's dev/null: a regular file)
        out = p.stdout.strip()
        if not out.startswith("rc="):
            print("cb_envsync_test: BROKEN: %s/%s: %r %r" % (case, mode, out, p.stderr[-300:]))
            return 2
        rc = int(out[3:])
        raw1 = open(os.path.join(R, "dev/envfile"), "rb").read()
        c0, c1 = copies(raw1)
        same = crc_ok(c0) and crc_ok(c1) and c0[5:] == c1[5:]
        # the copy a reader takes (two regular files are the incremental-flag scheme: the newer flag, envguard_test's rule)
        cur = c0 if not crc_ok(c1) else c1 if not crc_ok(c0) else \
            (c1 if ((c1[4] - c0[4]) & 0xff) < 0x80 and c1[4] != c0[4] else c0)
        if w == "nowrite":
            ok = rc == 0 and raw1 == raw0
        elif w == "resync":
            ok = rc == 0 and raw1 != raw0 and same and kv_of(cur).get("nDyingGaspEnable") == "0"
        elif w == "write":
            ok = rc == 0 and raw1 != raw0 and crc_ok(cur) and kv_of(cur).get("nDyingGaspEnable") == "0"
        else:
            ok = rc < 0 and raw1 == raw0
        fails += not ok
        print("%-8s %-6s want %-8s rc=%-4d written=%-5s copies_equal=%-5s %s" % (case, mode, w, rc, raw1 != raw0, same,
                                                                             "PASS" if ok else "FAIL"))
        if not ok:
            for i, c in enumerate((c0, c1)):
                print("   copy %d: flag %d crc_ok %s nDyingGaspEnable=%r" % (i, c[4], crc_ok(c), kv_of(c).get("nDyingGaspEnable")))
    print("cb_envsync_test: %d cases, %d failed" % (len(want), fails))
    ef, en = estop_cases(a)
    if ef < 0:
        return 2
    print("cb_envsync_test: estop: %d cases, %d failed" % (en, ef))
    return 1 if fails or ef else 0


ESTOP = "etc/omci-ng/ploam_emergency_stop_state"
EV = "ploam_emergency_stop_state"


def estop_root(a, kv, crc=True, files=None, dirs_as_file=()):
    R = os.path.join(a.work, "root")
    shutil.rmtree(R, ignore_errors=True)
    for d in ("etc", "dev", "proc", "tmp", "var/lock", "var/run", "bin"):
        os.makedirs(os.path.join(R, d))
    open(os.path.join(R, "dev/null"), "w").close()
    open(os.path.join(R, "proc/mtd"), "w").write('dev:    size   erasesize  name\nmtd1: 00080000 00010000 "uboot_env"\n')
    open(os.path.join(R, "etc/fw_env.config"), "w").write("/dev/envfile 0x0 0x10000 0x10000\n"
                                                           "/dev/envfile 0x40000 0x10000 0x10000\n")
    open(os.path.join(R, "dev/envfile"), "wb").write(envfile(image(kv, 1, crc), image(kv, 0, crc)))
    for d in dirs_as_file:
        open(os.path.join(R, d), "w").write("not a directory\n")
    for k, t in (files or {}).items():
        os.makedirs(os.path.dirname(os.path.join(R, k)), exist_ok=True)
        open(os.path.join(R, k), "w").write(t)
    shutil.copy(a.prog, os.path.join(R, "bin/prog"))
    os.chmod(os.path.join(R, "bin/prog"), 0o755)
    return R


def estop_cases(a):
    """-> (failures, cases); failures -1 = BROKEN"""
    B = dict(BASE)
    W = dict(BASE, **{EV: "1"})
    # (name, env kv, env crc ok, files, dirs made files, steps); a step = (argv, want stdout, want file content or None (absent)
    # or ... (not checked), want variable value or None (absent), env image unchanged by THIS step)
    cases = [
        ("none", B, True, {}, (), [(["estop-boot"], "estop=0", None, None, True)]),
        ("env1", W, True, {}, (), [(["estop-boot"], "estop=1", "1\n", None, False)]),
        ("env0", dict(BASE, **{EV: "0"}), True, {}, (), [(["estop-boot"], "estop=0", "0\n", None, False)]),
        ("envjunk", dict(BASE, **{EV: "7"}), True, {}, (), [(["estop-boot"], "estop=0", "0\n", None, False)]),
        ("envcut", dict(BASE, **{EV: "1=x"}), True, {}, (), [(["estop-boot"], "estop=1", "1\n", None, False)]),
        ("file1", B, True, {ESTOP: "1\n"}, (), [(["estop-boot"], "estop=1", "1\n", None, True)]),
        ("file1env0", dict(BASE, **{EV: "0"}), True, {ESTOP: "1\n"}, (), [(["estop-boot"], "estop=1", "1\n", None, False)]),
        ("filejunk", B, True, {ESTOP: "2\n"}, (), [(["estop-boot"], "estop=0", "2\n", None, True)]),
        ("filecrlf", B, True, {ESTOP: "1\r\n"}, (), [(["estop-boot"], "estop=1", "1\r\n", None, True)]),
        ("reboot", W, True, {}, (), [(["estop-boot"], "estop=1", "1\n", None, False),
                                     (["estop-boot"], "estop=1", "1\n", None, True)]),
        ("reset", W, True, {}, (), [(["estop-boot"], "estop=1", "1\n", None, False), ("RESET",),
                                    (["estop-boot"], "estop=0", None, None, True)]),
        ("nostore", W, True, {}, ("etc/omci-ng",), [(["estop-boot"], "estop=1", ..., "1", True)]),
        ("bothbad", W, False, {}, (), [(["estop-boot"], "estop=0", None, ..., True)]),
        ("store", B, True, {}, (), [(["estop-store", "1"], "rc=0", "1\n", None, True),
                                    (["estop-boot"], "estop=1", "1\n", None, True),
                                    (["estop-store", "0"], "rc=0", "0\n", None, True),
                                    (["estop-boot"], "estop=0", "0\n", None, True)]),
    ]
    fails = 0
    for name, kv, crc, files, dfile, steps in cases:
        R = estop_root(a, kv, crc, files, dfile)
        ok, why = True, []
        for st in steps:
            if st[0] == "RESET":
                shutil.rmtree(os.path.join(R, "etc/omci-ng"))
                continue
            argv, wout, wfile, wvar, unchanged = st
            raw0 = open(os.path.join(R, "dev/envfile"), "rb").read()
            p = run_root(R, ["/bin/prog"] + argv, host_devs=())
            out = p.stdout.strip()
            if not out.startswith(("rc=", "estop=")):
                print("cb_envsync_test: BROKEN: estop %s %s: %r %r" % (name, argv, out, p.stderr[-300:]))
                return -1, 0
            raw1 = open(os.path.join(R, "dev/envfile"), "rb").read()
            fp = os.path.join(R, ESTOP)
            got_file = open(fp, newline="").read() if os.path.isfile(fp) else None
            c0, c1 = copies(raw1)
            cur = c0 if not crc_ok(c1) else c1 if not crc_ok(c0) else \
                (c1 if ((c1[4] - c0[4]) & 0xff) < 0x80 and c1[4] != c0[4] else c0)
            var = kv_of(cur).get(EV) if crc_ok(cur) else ...
            if out != wout: why.append("%s: %r, want %r" % (argv, out, wout))
            if wfile is not ... and got_file != wfile: why.append("%s: file %r, want %r" % (argv, got_file, wfile))
            if wvar is not ... and var != wvar: why.append("%s: variable %r, want %r" % (argv, var, wvar))
            if unchanged and raw1 != raw0: why.append("%s: the env image was written" % argv)
            if not unchanged and raw1 == raw0: why.append("%s: the env image was not written" % argv)
            if not unchanged and not (crc_ok(c0) and crc_ok(c1)): why.append("%s: a copy's CRC is bad after the write" % argv)
            if not unchanged and {k: x for k, x in kv_of(cur).items() if k != EV} != {k: x for k, x in kv.items() if k != EV}:
                why.append("%s: another variable changed" % argv)
        ok = not why
        fails += not ok
        print("estop %-10s %s%s" % (name, "PASS" if ok else "FAIL", "" if ok else ": " + "; ".join(why)))
    return fails, len(cases)


if __name__ == "__main__":
    sys.exit(main())
