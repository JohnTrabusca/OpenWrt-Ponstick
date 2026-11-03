#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""proc_enable_test.py — D22 (TASKS #470, W534): `sfp_i2c -P enable` switches the EEPROM emulation's
processing on (the driver's nr 12, `processing_enable`) ONLY when both instances hold loaded content, and after that
content (stock's `-P` only parses, SPEC §1.2). Runs in W472's sandbox through sbx_diff.py's runner
(the same fake device, file-backed env and run_sfp.sh), one binary per scenario — there is no stock counterpart to
compare with, so every scenario states its own property:
  alone_empty   fresh device, `-P enable`                -> no nr 12, refusal on stderr, rc 1
  load_enable   stored images, `-d yes -e 1 -P enable`   -> nr 12 val=01 AFTER the last `set` of both instances, rc 0
  badenv        env unreadable, `-d yes -P enable`       -> no nr 12 (nothing was loaded), rc 1
  separate      `-d yes` (stock, prep) then `-P enable`  -> nr 12 val=01 (the content is there)
SFP-A0-CHIP (TASKS #640, W842): `-d yes` switches the emulated A0h OFF (address 0xFF) when a physical EEPROM answers at
i2c-0 0x50 — the fake device's i2c.rc "3" (a chip) and "s" (no chip, but i2c-0 on the host's wires: our own A0h answers while it
is at 0x50 and processing is on):
  chip_enable   chip, `-d yes -e 1 -P enable`            -> addr_set(0, 0xff), A0h never loaded, A2h loaded, nr 12 val=01, rc 0,
                                                            inst0 at 0xff, the notice in syslog
  chip_was_on   no chip (prep: A0h at 0x50, processing on), then the chip, `-d yes` -> A0h off, a second probe confirms it,
                                                            A0h not reloaded, inst0 at 0xff
  self_echo     "s" (prep: absent, A0h at 0x50, processing on), `-d yes` -> the probe finds our own A0h; switched off, the
                                                            re-probe finds nothing: A0h back at 0x50 and loaded, the warning
  nochip_same   no chip, `-d yes -e 1 -P enable`         -> exactly one addr_set, val=50 (the MA5671A: unchanged)
  W847 (`omng stick_id`'s input): every `-d yes` leaves the record /var/run/omci-ng/sfp_i2c.hw_eeprom = "<this boot's id>
  chip|none|nobus a0=<the address it left>": chip_enable / chip_was_on `chip a0=255`, self_echo / nochip_same `none a0=80`,
  load_enable (no i2c-0 device in the sandbox) `nobus a0=80`
Exit 0 all hold · 1 a property failed · 2 BROKEN PROBE (a run produced no rc).
  proc_enable_test.py --bin build/mips/sfp_i2c.sbx --work <.../build/scratch/sfp_i2c_sandbox>
                      --sandbox <sandbox_w472> [--keep]
  proc_enable_test.py ... --mutate --make-dir <omci-utils-ng> --mut-dir <scratch dir>
      builds each MUTANT of sfp_i2c.c (MUTANTS below: no A0h switch-off, no re-probe, no -P exemption for an A0h that is off)
      and requires the named scenarios to FAIL; the unmutated binary must pass first. rc 0 all caught · 1 one survived · 2 BROKEN
"""
import argparse, os, re, shlex, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbx_diff as sd                                       # noqa: E402


def nr12(res):
    return [l for l in res["ioctl"].splitlines() if "nr=12(" in l]


def last_set_before(res, line):
    lines = res["ioctl"].splitlines()
    i = lines.index(line)
    sets = [j for j, l in enumerate(lines) if "nr=0(set)" in l]
    mins = {m for m in (0, 1) if any(("SFP%d " % m) in lines[j] for j in sets if j < i)}
    return mins == {0, 1} and all(j < i for j in sets)


I2C = ": > $R/dev/i2c-0; echo %s > $R/cfg/w472/canned/i2c.rc"
ADDR_SET = re.compile(r"SFP0 cmd=80015302 nr=2\(addr_set\) ctrl\.len=\d+ val=([0-9a-f]{2}) ")
I2C_XFER = re.compile(r"I2C cmd=00000720 ")

MUTANTS = [
    # name, old, new, the scenarios that must FAIL
    ("no_a0_off", "present = a0_chip();", "present = 0 ? a0_chip() : 0;", ("chip_enable", "chip_was_on")),   # = stock2
    ("no_reprobe", "if ((!known || was == 0x50) && check_hw_eeprom() != 0) {",
     "if (0 && (!known || was == 0x50) && check_hw_eeprom() != 0) {", ("self_echo",)),
    ("no_P_exempt", "if (m == 0 && a0_off()) continue;", "if (m == 0 && 0 && a0_off()) continue;", ("chip_enable",)),
    # W847: the record stick_id reads
    ("rec_inverted", 'chip ? "chip" : g_probe_nobus', '!chip ? "chip" : g_probe_nobus', ("chip_enable", "nochip_same")),
    ("rec_no_nobus", 'g_probe_nobus ? "nobus" : "none"', '0 ? "nobus" : "none"', ("load_enable",)),
    ("rec_absent", "hw_record(present != -1);", "if (0) hw_record(present != -1);", ("chip_enable", "nochip_same", "load_enable")),
    ("rec_a0_stale", "\tg_a0_left = SFP_A0_OFF;\n", "\n", ("chip_enable",)),
]

HW_REC = "tmp/run/omci-ng/sfp_i2c.hw_eeprom"             # /var/run/omci-ng inside the sandbox (var -> /tmp)


def boot_id():
    try:
        return open("/proc/sys/kernel/random/boot_id").read().strip()
    except OSError:
        return None


def rec_is(res, result, a0):
    """the record's result and A0h address, stamped with a boot id: the host's, or "-" (the sandbox's root has no
    /proc/sys/kernel/random/boot_id — sfp_i2c's boot_id() rule, the one the other per-boot markers use)"""
    t = (res or {}).get("hw_rec")
    if not t or not t.endswith("\n"):
        return False
    w = t[:-1].split(" ")
    return len(w) == 3 and w[0] in (boot_id(), "-") and w[1:] == [result, "a0=%s" % a0]


def addr_sets(res):
    return [m.group(1) for m in map(ADDR_SET.search, res["ioctl"].splitlines()) if m]


def a0_loads(res):
    return [l for l in res["ioctl"].splitlines() if "SFP0 cmd=" in l and "nr=0(set)" in l]


def a1_loads(res):
    return [l for l in res["ioctl"].splitlines() if "SFP1 cmd=" in l and "nr=0(set)" in l]


def xfers(res):
    return [l for l in res["ioctl"].splitlines() if I2C_XFER.search(l)]


def inst0_addr(res):
    return res["inst0"][0x3C2] if res and len(res["inst0"]) > 0x3C2 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--sandbox", required=True)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--mutate", action="store_true")
    ap.add_argument("--make-dir")
    ap.add_argument("--mut-dir")
    a = ap.parse_args()
    lk = sd.lock_workdir(a.work, "pe")                      # noqa: F841 (held until exit; <work>/pe is this tool's)
    if a.mutate:
        sys.exit(mutate(a))
    rc, failed, broken = run_all(a, a.bin, a.keep, True)
    sys.exit(rc)


def run_all(a, binary, keep, verbose):
    bad, broken = 0, 0
    failed = set()
    # (name, steps). Run ONE AT A TIME in one sandbox (#512, measured: ~3 s serial; four short CLI runs gain ~1.5 s from
    # the pool and lose more waiting for a slot when the pool is busy); <work>/pe is this tool's alone, so under make -j
    # it runs beside sbx_diff and thr_restore_test. Raise n to parallelise: each scenario then gets its own sandbox.
    SCEN = [("alone_empty", [("test", ["-P", "enable"], "")]),
            ("load_enable", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG)]),
            ("badenv", [("test", ["-d", "yes", "-P", "enable"], sd.IMG + "; " + sd.BADCRC)]),
            ("separate", [("prep", ["-d", "yes"], sd.IMG), ("test", ["-P", "enable"], "")]),
            ("chip_enable", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "3")]),
            ("chip_was_on", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "2"),
                             ("test", ["-d", "yes"], I2C % "3")]),
            ("self_echo", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "s"),
                           ("test", ["-d", "yes"], I2C % "s")]),
            ("nochip_same", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "2")])]
    n = 1
    import queue
    free = queue.Queue()
    for sb_ in sd.sandboxes(a.work, "pe", a.sandbox, binary, keep, n):
        free.put(sb_)

    def run(item):
        name, steps = item
        sb = free.get()
        try:
            chained, last = False, None
            for i, (kind, args, setup) in enumerate(steps):
                sb.install("stock" if kind == "prep" else "ours")        # oprep: ours prepares (SFP-A0-CHIP)
                last = sb.run("pe_%s_%d" % (name, i), args, setup.replace("%R%", sb.R), chained, 20)
                chained = True
            if last is not None:                                  # W847: the EEPROM-check record this run left
                try:
                    last["hw_rec"] = open(os.path.join(sb.R, HW_REC)).read()
                except OSError:
                    last["hw_rec"] = None
            return last
        finally:
            free.put(sb)

    res = dict(zip([s[0] for s in SCEN], sd.test_slots.pmap(run, SCEN, jobs=n, rss_mb=sd.RSS_MB, label="proc_enable")))

    def report(name, ok, why, res):
        nonlocal bad, broken
        if res is None or res["rc"] is None:
            broken += 1
            print("  BROKEN %-12s no rc" % name)
            return
        if verbose or not ok:
            print("  %-4s %-12s %s" % ("ok" if ok else "FAIL", name, why))
        if not ok:
            bad += 1
            failed.add(name)
            if verbose:
                print("    rc=%s stdout=%r stderr=%r\n    nr12=%r addr_set=%r inst0 addr=%r hw_rec=%r" % (
                    res["rc"], res["stdout"][-200:], res["stderr"][-200:], nr12(res), addr_sets(res), inst0_addr(res),
                    res.get("hw_rec")))

    r = res["alone_empty"]
    report("alone_empty", r and not nr12(r) and r["rc"] == 1 and "processing NOT enabled" in r["stderr"],
           "no processing_enable on an empty EEPROM, refused, rc 1", r)

    r = res["load_enable"]
    n = nr12(r) if r else []
    report("load_enable", r and len(n) == 1 and "val=01" in n[0] and last_set_before(r, n[0]) and r["rc"] == 0 and
           "processing enabled" in r["stdout"] and rec_is(r, "nobus", 80),
           "one processing_enable(1) after both instances were set, rc 0; record: nobus a0=80 (no i2c-0 here)", r)

    r = res["badenv"]
    report("badenv", r and not nr12(r) and r["rc"] == 1, "env unreadable: nothing loaded, not enabled, rc 1", r)

    r = res["separate"]
    n = nr12(r) if r else []
    report("separate", r and len(n) == 1 and "val=01" in n[0] and r["rc"] == 0,
           "a later `-P enable` on loaded content enables", r)

    # SFP-A0-CHIP (TASKS #640, W842)
    r = res["chip_enable"]
    n = nr12(r) if r else []
    report("chip_enable", r and addr_sets(r) == ["ff"] and not a0_loads(r) and a1_loads(r) and len(n) == 1 and
           "val=01" in n[0] and r["rc"] == 0 and inst0_addr(r) == 0xFF and "skip A0 init value" in r["stdout"] and
           "a physical EEPROM answers at i2c-0 0x50" in r["syslog"] and rec_is(r, "chip", 255),
           "a physical EEPROM: A0h switched off (0xff) and never loaded, A2h loaded, processing enabled, rc 0; record: chip a0=255", r)

    r = res["chip_was_on"]
    report("chip_was_on", r and addr_sets(r) == ["ff"] and len(xfers(r)) == 2 and not a0_loads(r) and r["rc"] == 0 and
           inst0_addr(r) == 0xFF and rec_is(r, "chip", 255),
           "A0h at 0x50 when the chip is found: off, confirmed by a second probe, not reloaded; record: chip a0=255", r)

    r = res["self_echo"]
    report("self_echo", r and addr_sets(r) == ["ff", "50"] and a0_loads(r) and r["rc"] == 0 and inst0_addr(r) == 0x50 and
           "own emulated A0h" in r["syslog"] and rec_is(r, "none", 80),
           "the probe found our own A0h: off, nothing answers, back at 0x50 and loaded; record: none a0=80", r)

    r = res["nochip_same"]
    report("nochip_same", r and addr_sets(r) == ["50"] and a0_loads(r) and inst0_addr(r) == 0x50 and r["rc"] == 0 and
           rec_is(r, "none", 80), "no chip (the MA5671A): one addr_set(0, 0x50), A0h loaded — as before; record: none a0=80", r)

    if verbose:
        print("proc_enable_test: %d scenarios, %d FAIL, %d BROKEN" % (len(SCEN), bad, broken))
    return (2 if broken else (1 if bad else 0)), failed, broken


def mutate(a):
    if not (a.make_dir and a.mut_dir):
        sys.exit("--mutate needs --make-dir and --mut-dir")
    mk, md = os.path.realpath(a.make_dir), os.path.realpath(a.mut_dir)
    os.makedirs(md, exist_ok=True)
    src = os.path.join(mk, "src/sfp_i2c/sfp_i2c.c")
    p = subprocess.run(["make", "-s", "-n", "-W", "src/sfp_i2c/sfp_i2c.c", "build/mips/sfp_i2c.sbx"], cwd=mk,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    cmd = " ".join(l.rstrip("\\").strip() for l in p.stdout.splitlines() if l.strip())
    m = re.search(r"(\S*gcc .*?-o build/mips/sfp_i2c\.sbx\.full .*?build/mips/libng\.a)", cmd)
    if p.returncode or not m or " src/sfp_i2c/sfp_i2c.c " not in m.group(1):
        print("proc_enable_test: BROKEN — cannot read the sbx compile command:\n" + p.stdout[-1500:])
        return 2
    base = m.group(1)
    text = open(src).read()
    r0, f0, b0 = run_all(a, a.bin, False, False)
    if r0:
        print("proc_enable_test: BROKEN — the unmutated binary does not pass (failed %s, broken %d)" % (sorted(f0), b0))
        return 2
    print("  %-12s passes (the control)" % "unmutated")
    rc = 0
    for name, old, new, must in MUTANTS:
        if text.count(old) != 1:
            print("  BROKEN mutant %s: its text occurs %d times" % (name, text.count(old)))
            rc = 2
            continue
        msrc, mbin = os.path.join(md, name + "_sfp_i2c.c"), os.path.join(md, name + ".sbx")
        open(msrc, "w").write(text.replace(old, new))
        c = base.replace(" src/sfp_i2c/sfp_i2c.c ", " %s " % msrc).replace("-o build/mips/sfp_i2c.sbx.full",
                                                                          "-o %s" % mbin)
        b = subprocess.run(shlex.split(c), cwd=mk, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if b.returncode:
            print("  BROKEN mutant %s: does not compile\n%s" % (name, b.stdout.decode()[-800:]))
            rc = 2
            continue
        r, failed, broken = run_all(a, mbin, True, False)
        caught = set(must) <= failed and not broken
        print("  %-12s %s — failed %s, required %s" % (name, "CAUGHT" if caught else "SURVIVED", sorted(failed), list(must)))
        if not caught:
            rc = rc or 1
    print("proc_enable_test --mutate: rc %d" % rc)
    return rc


if __name__ == "__main__":
    main()
