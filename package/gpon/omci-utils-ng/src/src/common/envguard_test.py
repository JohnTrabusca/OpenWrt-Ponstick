#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""envguard_test.py — W523: the credential guard (src/common/omng_envguard.h) in EVERY U-Boot env writer of the tree.

omci-utils-ng writes the U-Boot environment in exactly three places (W523 census, `grep -rn "uenv_setvars\\|fw_setenv"`
over src/): sfp_i2c's sfp_env.c env_update, config_onu's co_sys.c co_env_set, monitor's env_set (a fw_setenv spawn). Each
must REFUSE, whole, a batch that would delete a PRESENT nPassword / nSerial / goi_config / ethaddr, and let every other
write through. Each writer is compiled into a small MIPS program (envguard_sfp / envguard_co / envguard_mon) that runs ONE
batch from its argv; this driver runs them under qemu (binfmt) in a user-namespace chroot with a FILE-backed synthetic
redundant env (src/config_onu/sandbox/mkenv_ng.py: fake values only) and compares the env before/after.

  envguard_test.py --sfp B --co B --mon B [--ue B] --mkenv src/config_onu/sandbox/mkenv_ng.py --work <.../build/scratch/envguard>

W844 (TASKS #637): --ue adds the FOURTH writer, `omng unit_env`'s (src/unit_env/test/envguard_ue.c), three ways — its restore
rule, its reset rule from a committed marker (the envguard's ONE exception armed: nPassword's delete — and only that one — is
allowed, which makes that row its positive control), and its reset rule without the marker (unarmed: refused like everywhere).
Those writers write nothing a restore or a reset never writes (an identity SET, a LOID delete on restore), so their expected
outcome differs per case: UE_WANT below.

Expected per case: "refused" = rc -1 (-EPERM) and the env file byte-identical; "allowed" = rc 0 and exactly the
batch's effect (sfp/co write the file; monitor, whose chroot has no /usr/sbin/fw_setenv, shows "allowed" as the spawn
failing, rc -2, file untouched — the point is that it got PAST the guard); "noop" = rc 0, file untouched.
rc 0 all PASS · 1 a case FAILED · 2 BROKEN PROBE (a program did not run, or the positive control saw no write)
"""
import argparse, os, shutil, struct, subprocess, sys, zlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from image_box import run_root  # noqa: E402  (W929: THE image box)

sys.dont_write_bytecode = True
NPW2 = "0x31 0x32 0x33 0x34 0x35 0x36 0x37 0x38 0x39 0x30"

# name, batch, env extras for mkenv_ng (name= deletes from the default env), expected outcome
CASES = [
    ("control_change_nPassword", [("nPassword", NPW2)], [], "allowed"),     # the path whose purpose IS the change
    ("delete_nPassword", [("nPassword", "")], [], "refused"),
    ("delete_nSerial", [("nSerial", "")], [], "refused"),
    ("delete_goi_config", [("goi_config", "")], [], "refused"),
    ("delete_ethaddr", [("ethaddr", "")], [], "refused"),
    # the shape of sfp_i2c -g's pre-W523 mode-1 batch: the LOID mirror AND the nPassword delete in ONE write
    ("gmode1_batch", [("omci_loid", "BENCHLOID01"), ("omci_lpwd", ""), ("nPassword", "")], [], "refused"),
    ("delete_omci_loid", [("omci_loid", "")], [], "allowed"),              # `Clearing LOID.`: not a protected variable
    ("delete_omci_lpwd", [("omci_lpwd", "")], [], "allowed"),
    ("delete_absent_ethaddr", [("ethaddr", "")], ["ethaddr="], "noop"),      # deleting an ABSENT one stays a no-op
    ("delete_empty_nPassword", [("nPassword", "")], ["nPassword="], "noop"),
]


def parse_env(path):
    """the active copy of a redundant env file (valid CRC, newer flag) -> {name: value}"""
    d = open(path, "rb").read()
    best = None
    for base in (0, 0x40000):
        crc = struct.unpack(">I", d[base:base + 4])[0]
        body = d[base + 5:base + 0x10000]
        if zlib.crc32(body) & 0xffffffff != crc:
            continue
        flag = d[base + 4]
        if best is None or (((flag - best[0]) & 0xff) < 0x80 and flag != best[0]):
            best = (flag, body)
    if best is None:
        return None
    kv = {}
    for e in best[1].split(b"\0\0")[0].split(b"\0"):
        k, _, v = e.decode("latin1").partition("=")
        if k:
            kv[k] = v
    return kv


def build_root(R, prog, mkenv, extras):
    if os.path.lexists(R):
        shutil.rmtree(R)
    for d in ("etc", "dev", "proc", "tmp", "var/lock", "var/run", "bin", "usr/sbin"):
        os.makedirs(os.path.join(R, d))
    open(os.path.join(R, "dev/null"), "w").close()
    open(os.path.join(R, "proc/mtd"), "w").write(
        'dev:    size   erasesize  name\nmtd0: 00040000 00010000 "uboot"\nmtd1: 00080000 00010000 "uboot_env"\n')
    open(os.path.join(R, "etc/fw_env.config"), "w").write("/dev/envfile 0x0 0x10000 0x10000\n"
                                                           "/dev/envfile 0x40000 0x10000 0x10000\n")
    subprocess.run([sys.executable, mkenv, os.path.join(R, "dev/envfile")] + extras, check=True)
    shutil.copy(prog, os.path.join(R, "bin/prog"))
    os.chmod(os.path.join(R, "bin/prog"), 0o755)


# the unit_env writers' outcome where it differs from CASES' (the rest: as CASES says); "control" = this writer's positive control
UE_WANT = {
    "unit_env reset": {"control_change_nPassword": "refused", "delete_nPassword": "allowed+control", "delete_omci_loid": "allowed",
                       "delete_omci_lpwd": "allowed"},
    "unit_env reset-unarmed": {"control_change_nPassword": "refused", "delete_omci_loid": "refused", "delete_omci_lpwd": "refused"},
    "unit_env restore": {"control_change_nPassword": "refused", "delete_omci_loid": "refused", "delete_omci_lpwd": "refused"},
    # W1036 (R2 #5): config_onu's PLOAM password clear — the exception armed for nPassword's delete (its positive control) and
    # nothing else: nSerial / goi_config / ethaddr stay refused
    "config_onu pw-clear": {"delete_nPassword": "allowed+control", "gmode1_batch": "allowed"},
}


def run_case(R, batch, pre=()):
    args = list(pre) + ["%s=%s" % kv for kv in batch]
    p = run_root(R, ["/bin/prog"] + args, host_devs=())
    out = p.stdout.strip()
    return int(out[3:]) if out.startswith("rc=") and out[3:].lstrip("-").isdigit() else None


def main():
    ap = argparse.ArgumentParser()
    for w in ("sfp", "co", "mon"):
        ap.add_argument("--" + w, required=True)
    ap.add_argument("--ue", default="")
    ap.add_argument("--mkenv", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    work = os.path.realpath(a.work)
    if not work.endswith("/build/scratch/envguard"):
        print("envguard_test: refusing work dir %r (must end in /build/scratch/envguard)" % work)
        return 2
    for f in (a.sfp, a.co, a.mon, a.mkenv) + ((a.ue,) if a.ue else ()):
        if not os.path.isfile(f):
            print("envguard_test: BROKEN PROBE: missing %s" % f)
            return 2
    os.makedirs(work, exist_ok=True)
    fails = n = 0
    writers = [("sfp_i2c", a.sfp, ()), ("config_onu", a.co, ()), ("config_onu pw-clear", a.co, ("pw-clear",)),
               ("monitor", a.mon, ())]
    if a.ue:
        writers += [("unit_env " + m, a.ue, (m,)) for m in ("restore", "reset", "reset-unarmed")]
    for w, prog, pre in writers:
        for name, batch, extras, want in CASES:
            want = UE_WANT.get(w, {}).get(name, want)
            control = want.endswith("+control")
            want = want.split("+")[0]
            R = os.path.join(work, "root")
            build_root(R, prog, a.mkenv, extras)
            envf = os.path.join(R, "dev/envfile")
            raw0, kv0 = open(envf, "rb").read(), parse_env(envf)
            rc = run_case(R, batch, pre)
            raw1, kv1 = open(envf, "rb").read(), parse_env(envf)
            n += 1
            if rc is None or kv0 is None or kv1 is None:
                print("%-22s %-26s BROKEN (rc %r, env readable before %s after %s)" % (w, name, rc, kv0 is not None,
                                                                                    kv1 is not None))
                return 2
            why = []
            if want == "refused":
                if rc != -1:
                    why.append("rc %d (want -1, refused)" % rc)
                if raw1 != raw0:
                    why.append("the env file changed: %s" % sorted(k for k in set(kv0) | set(kv1) if kv0.get(k) != kv1.get(k)))
            elif want == "noop":   # every writer, the monitor too since W861 (its LOS restore deletes gatewayip): an absent
                # variable's delete is no change — rc 0, nothing spawned or written
                if rc != 0 or raw1 != raw0:
                    why.append("rc %d, env changed %s (want rc 0, untouched)" % (rc, raw1 != raw0))
            else:                                   # allowed
                exp = dict(kv0)
                for k, v in batch:
                    if v:
                        exp[k] = v
                    else:
                        exp.pop(k, None)
                if w == "monitor":                  # past the guard = the fw_setenv spawn was attempted (-ENOENT)
                    if rc != -2 or raw1 != raw0:
                        why.append("rc %d (want -2: the spawn attempted), env changed %s" % (rc, raw1 != raw0))
                else:
                    if rc != 0 or kv1 != exp:
                        why.append("rc %d, env %s (want rc 0 and exactly the batch's effect)" % (
                            rc, sorted(k for k in set(exp) | set(kv1) if exp.get(k) != kv1.get(k))))
                    # the harness cannot see a write: the writer CLAIMED one (rc 0) and the file is unchanged. A control the writer
                    # REFUSED (rc -1) ran fine — that is the case failing (above), e.g. the reset's exception dropped (W844)
                    if (name.startswith("control") or control) and raw1 == raw0 and rc == 0:
                        print("envguard_test: BROKEN PROBE (%s's positive control wrote nothing)" % w)
                        return 2
            print("%-22s %-26s %s %s" % (w, name, "FAIL" if why else "PASS", "; ".join(why)))
            fails += bool(why)
    shutil.rmtree(os.path.join(work, "root"), ignore_errors=True)
    print("envguard_test: %d cases, %d FAIL" % (n, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
