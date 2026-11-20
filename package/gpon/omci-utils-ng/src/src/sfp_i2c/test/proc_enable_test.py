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
  chip|none|nobus|other a0=<the address it left> acks=<hex>" (W1169: acks bit n = 0x50 + n answered): chip_enable / chip_was_on
  `chip a0=255 acks=01`, self_echo `none a0=80` (an answer at 0x51 — our own A2h on such wires — is recorded and decides nothing),
  nochip_same `none a0=80 acks=00`, load_enable (no i2c-0 device in the sandbox) `nobus a0=80 acks=00`
W1169 (TASKS #749): the check reads 0x50..0x57, read-only (every I2C transfer is a read: fakedev logs rw=1), and runs once
per boot — a later `-d yes` of the same boot takes its record:
  lc_chip       an SFF A0h whose connector byte is LC (03 04 07 …: not stock2's six-byte signature) -> a chip, A0h off
  c24lc16       a 2 KiB chip answering 0x50..0x57 -> a chip, A0h off, acks=ff, only reads
  other52       a device at 0x52 that is no SFF EEPROM -> `other`, A0h emulated at 0x50 and loaded, the warning
  self_echo_a2  as self_echo with our A2h at 0x51 answering too -> `none` (0x51 is recorded, acks=02, and decides nothing)
  reuse_chip    boot id known: the chip found by the first `-d yes`, the second takes the record — no I2C transfer at all,
                A0h off again, the record unchanged
  reuse_nobus   boot id known, the first `-d yes` had no bus: the second measures (a chip) — nobus is never reused
W1200 (the r680 review's Minor 1): the check's line names each address's errno — 0x50's too (nochip_same: the fake device's
ENXIO, 6, at 0x50 as at 0x51..0x57; it read 0 for 0x50 until W1200) — and a reused check names none (no read was made):
  reuse_none    boot id known, nothing answered at the first `-d yes`: the second takes the record, no I2C transfer, and its line
                says "nothing answers" without an errno list
W1244 (SFP-A0-SRC; Wacke's G-010S-P / G-010S-A patch): a FAILED try of the 0x50 check is followed by a 10-ms wait before the next
(the sandbox build's sio_sleep_ms logs "SLEEP ms=10" between the transfers), and sfp_eeprom.default.a0_source moves the address
the check left (auto / chip / emulated); 'chip' is refused on a module stick_id's core knows has no chip:
  gap_nochip     no chip (= nochip_same's run): T- S T- S T- S T- S T- — a wait after each failed try, none after the last
  gap_chip       a chip on the first try (= chip_enable's run): no wait at all
  busy_chip      "f": a chip busy for 15 ms after I2C_SLAVE 0x50 (its write cycle) -> found after the waits: A0h off; without
                 them all five tries fall inside the 15 ms and it reads "none"
  src_chip       a0_source chip, no chip answers -> A0h off (0xff), A0h never loaded, A2h loaded, processing on; the record
                 keeps the measurement (none a0=255)
  src_emulated   a0_source emulated, a chip answers -> A0h back at 0x50 and loaded; record: chip a0=80
  src_bad        a0_source 'yes' -> refused by THE validator (the line names the option), read as auto: A0h at 0x50
  src_reuse      the boot's second `-d yes` (the record reused) with a0_source emulated -> 0x50, no I2C transfer
  src_refused    a0_source chip on a known MA5671A (the sps row's U-Boot bytes as /dev/mtd0, its flash map on the command line,
                 two Huawei factory marks) -> ignored with one line, A0h at 0x50 and loaded; needs the live unit's U-Boot dump
                 (device_backup/mtd0_uboot.bin, git-ignored): without it SKIP, said
  src_refused_ctl the same board with no factory marks (an FS unit's env) -> not known, chip honoured: A0h off
  src_emul_refused a0_source emulated on a known G-010S-A (the CIG row's U-Boot as /dev/mtd0, its map) -> ignored with one line,
                 A0h stays off; needs a G-010S-A U-Boot dump (SID_CIG_UBOOT, a tester's, never in the tree): without it SKIP, said,
                 and its mutant is skipped with it
  The switch applies AT ONCE (the EEPROM monitor's reload, SIGHUP — sfp_i2c.c sfp_a0_source_live on this boot's record):
  live_chip      no chip at boot (A0h 0x50), the daemon runs, sfp_eeprom gets a0_source chip, SIGHUP -> A0h off with no restart;
                 record none a0=255; the status document's eeprom_addr[0] 255
  live_emul      a chip at boot (A0h off, never loaded), a0_source emulated, SIGHUP -> A0h loaded and at 0x50; record chip a0=80
  live_auto_same the same boot, no change (auto), SIGHUP -> no address set at all
Exit 0 all hold · 1 a property failed · 2 BROKEN PROBE (a run produced no rc).
  proc_enable_test.py --bin build/mips/sfp_i2c.sbx --work <.../build/scratch/sfp_i2c_sandbox>
                      --sandbox <sandbox_w472> [--keep]
  proc_enable_test.py ... --mutate --make-dir <omci-utils-ng> --mut-dir <scratch dir>
      builds each MUTANT of sfp_i2c.c (MUTANTS below: no A0h switch-off, no re-probe, no -P exemption for an A0h that is off)
      and requires the named scenarios to FAIL; the unmutated binary must pass first. rc 0 all caught · 1 one survived · 2 BROKEN
"""
import argparse, json, os, re, shlex, signal, subprocess, sys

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
# W1169: a known boot id in the sandbox's root (it has none of its own), so `-d yes` may take this boot's record
BID = "w1169-0000-boot"
# W1169: our A2h at 0x51 in the fake device's region (the engine's data_init seeds it there; the fake starts at 0)
A2_AT_51 = "mkdir -p $R/cfg/w472/state; printf '\\121' | dd of=$R/cfg/w472/state/inst1.bin bs=1 seek=962 conv=notrunc 2>/dev/null"
BOOTID = "mkdir -p $R/proc/sys/kernel/random; echo %s > $R/proc/sys/kernel/random/boot_id" % BID

MUTANTS = [
    # name, old, new, the scenarios that must FAIL
    ("no_a0_off", "present = a0_chip();", "present = 0 ? a0_chip() : 0;", ("chip_enable", "chip_was_on")),   # = stock2
    ("no_board_fallback", "const char *why = src == A0S_AUTO && present == -1 ? a0_board_chip() : NULL;",
     "const char *why = NULL;", ("board_chip",)),
    ("no_reprobe", "if ((!known || was == 0x50) && check_hw_eeprom() != 0) {",
     "if (0 && (!known || was == 0x50) && check_hw_eeprom() != 0) {", ("self_echo",)),
    ("no_P_exempt", "if (m == 0 && a0_off()) continue;", "if (m == 0 && 0 && a0_off()) continue;", ("chip_enable",)),
    # W847: the record stick_id reads
    ("rec_inverted", 'if (chip) return "chip";', 'if (!chip) return "chip";', ("chip_enable", "nochip_same")),
    ("rec_no_nobus", 'if (g_probe_nobus) return "nobus";', 'if (0) return "nobus";', ("load_enable",)),
    ("rec_absent", "hw_record(present != -1);", "if (0) hw_record(present != -1);", ("chip_enable", "nochip_same", "load_enable")),
    ("rec_a0_stale", "\tg_a0_left = SFP_A0_OFF;\n", "\n", ("chip_enable",)),
    # W1169 (TASKS #749)
    ("sig_six_bytes", "static bool sff_a0(const u8 *b) { return b[0] == 0x03 && b[1] == 0x04; }",
     "static bool sff_a0(const u8 *b) { static const u8 sig[6] = { 0x03, 0x04, 0x01, 0, 0, 0 }; return !memcmp(b, sig, 6); }",
     ("lc_chip",)),   # (stock2's six-byte signature @0x406950: sfp_defaults.h no longer carries it, W1200)
    ("no_scan", "if (!g_probe_nobus) probe_scan_rest();", "if (0) probe_scan_rest();", ("c24lc16", "other52")),
    ("other_is_none", '(g_probe_acks & 0xFDu) ? "other" : "none"', '0 ? "other" : "none"', ("other52",)),
    ("a2_decides", '(g_probe_acks & 0xFDu) ? "other" : "none"', '(g_probe_acks & 0xFFu) ? "other" : "none"', ("self_echo_a2",)),
    ("no_reuse", "bool reused = hw_record_reuse(&present);", "bool reused = 0 && hw_record_reuse(&present);", ("reuse_chip",)),
    ("reuse_nobus_too", 'if (!chip && !none && !other) return false;',
     'if (!chip && !none && !other && strncmp(r, "nobus ", 6)) return false;', ("reuse_nobus",)),
    ("scan_writes", "struct i2c_smbus_ioctl_data q = { 1, 0, 1u /* I2C_SMBUS_BYTE */, &byte };",
     "struct i2c_smbus_ioctl_data q = { 0, 0, 1u /* I2C_SMBUS_BYTE */, &byte };", ("nochip_same",)),
    # W1200 (the r680 review's Minor 1): 0x50's errno in the check's line; none for a reused check
    ("err50_unset", "\tg_probe_err[0] = g_probe_ack50 ? 0 : errs[4];", "\t;", ("nochip_same",)),
    ("reuse_errnos_printed", "\telse if (reused)   /* (W1200", "\telse if (0)   /* (W1200", ("reuse_none",)),
    # W1244 (SFP-A0-SRC)
    ("no_gap", "if (i && rets[i - 1] != 6) sio_sleep_ms(SFP_PROBE_GAP_MS);", ";", ("gap_nochip", "busy_chip")),
    ("gap_first_too", "if (i && rets[i - 1] != 6) sio_sleep_ms(SFP_PROBE_GAP_MS);",
     "if (!i || rets[i - 1] != 6) sio_sleep_ms(SFP_PROBE_GAP_MS);", ("gap_nochip", "gap_chip")),
    ("src_ignored", "int src = a0_source();", "int src = 0 ? a0_source() : A0S_AUTO;", ("src_chip", "src_emulated")),
    ("src_reuse_ignored", "\t\tif (reused) {\n\t\t\tint want = a0_want(src, present);",
     "\t\tif (reused) {\n\t\t\tint want = a0_want(A0S_AUTO, present);", ("src_reuse",)),
    ("src_no_validator", "if (gk_check(A0S_KEY, v, NULL, NULL, why, sizeof why) != GK_OK) {", "if (0) {", ("src_bad",)),
    ("src_never_refused", "\t\tif (s == A0S_CHIP && chipless) {", "\t\tif (0 && chipless) {", ("src_refused",)),
    ("src_chip_loads_a0", "bool a0_chip_serves = src == A0S_AUTO ? present != -1 : src == A0S_CHIP;",
     "bool a0_chip_serves = present != -1;", ("src_chip", "src_emulated")),
    # W1244: applied at once by the reload
    ("live_ignored", "int sfp_a0_source_live(void)\n{\n", "int sfp_a0_source_live(void)\n{\n\treturn -1;\n",
     ("live_chip", "live_emul")),
    ("live_no_load", "\t\tif (!sfp_region_loaded(0, img)) {\n\t\t\tmemset(img, 0, sizeof img);",
     "\t\tif (0) {\n\t\t\tmemset(img, 0, sizeof img);", ("live_emul",)),
    ("live_auto_moves", "int want = (s == A0S_AUTO && !rec) ? (int)cur : a0_want(s, present);",
     "int want = (s == A0S_AUTO && !rec) ? (int)cur : a0_want(A0S_EMULATED, present);", ("live_auto_same",)),
]

HW_REC = "tmp/run/omci-ng/sfp_i2c.hw_eeprom"             # /var/run/omci-ng inside the sandbox (var -> /tmp)
# W1244: a known Source Photonics board in the sandbox — the live MA5671A's U-Boot partition (its sha256 is sticks.json's sps row;
# git-ignored, read in place) as /dev/mtd0, U-Boot's flash map on /proc/cmdline; HUAWEI adds two Huawei factory marks to the env
UBOOT_DUMP = os.environ.get("SFP_UBOOT_DUMP") or os.path.join(sd.STOCK.rsplit("/unpacked/", 1)[0], "device_backup/mtd0_uboot.bin")
SPS_BOARD = ("cp %s $R/dev/mtd0; echo 'console=ttyLTQ0 mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(image0),8192k(linux)' "
             "> $R/proc/cmdline" % shlex.quote(UBOOT_DUMP))
HUAWEI = ("envset gSerial HWTC1A2B3C4D; envset swlog_0 '2018-07-09 09:08:16 Software successfully upgraded. Source version: "
          "V8R017C00S201. Target version: V8R017C00S207'")
G010SP = ('envset sfp_a2_info "$(img a2 sn=FAKE00000001 mode=2 pw=pw34567890)"; '
          'envset gSerial ZTEG12345678; envset omci_version 3FE56853BOPD09')
SRC = "uciset sfp_eeprom.default.a0_source=%s"
BOARD_FILES = ("dev/mtd0", "proc/cmdline")
# W1244: a G-010S-A (the CIG row: every model has a chip) — its U-Boot is a tester's private dump, named by SID_CIG_UBOOT only
CIG_DUMP = os.environ.get("SID_CIG_UBOOT") or ""
CIG_BOARD = ("cp %s $R/dev/mtd0; echo 'console=ttyLTQ0 mtdparts=sflash:256k(uboot)ro,512k(uboot_env),6144k(image0),6144k(image1),"
             "1024k(configfs),2112k(logfs),64k(ri),64k(sfp),64k(ribackup)' > $R/proc/cmdline" % shlex.quote(CIG_DUMP))
# W1244: the daemon's reload — sfp_eeprom with the switch written while it runs (a commit), then SIGHUP, then the stop
SFPE = open(sd.STOCK2_SFP_EEPROM, "rb").read().rstrip(b"\n") + b"\n"


def live_events(src):
    ev = [(4, ("sig", signal.SIGHUP)), (10, ("sig", signal.SIGTERM))]
    return ([(3, ("file", "etc/config/sfp_eeprom", SFPE + b"\toption 'a0_source' '%s'\n" % src.encode()))] if src else []) + ev


if CIG_DUMP and os.path.isfile(CIG_DUMP):                     # its scenario needs a G-010S-A U-Boot (SID_CIG_UBOOT)
    MUTANTS.append(("src_emul_never_refused", "\t\tif (s == A0S_EMULATED && chip) {", "\t\tif (0 && chip) {",
                    ("src_emul_refused",)))


def probe_tokens(res):
    """W1244: the 0x50 check as tokens, up to the scan of 0x51: T+ a transfer answered, T- one that failed, S a wait"""
    out = []
    for l in res["ioctl"].splitlines():
        if "I2C cmd=00000703 arg=00000051" in l:
            break
        if " SLEEP ms=10" in l:
            out.append("S")
        elif I2C_XFER.search(l):
            out.append("T+" if l.rstrip().endswith("-> 0") else "T-")
    return " ".join(out)


def boot_id():
    try:
        return open("/proc/sys/kernel/random/boot_id").read().strip()
    except OSError:
        return None


def rec_is(res, result, a0, acks=None, bid=None):
    """the record's result and A0h address (and W1169's acks when given), stamped with a boot id: the host's, or "-" (the
    sandbox's root has no /proc/sys/kernel/random/boot_id — sfp_i2c's boot_id() rule, the one the other per-boot markers use),
    or the one a scenario planted (bid)"""
    t = (res or {}).get("hw_rec")
    if not t or not t.endswith("\n"):
        return False
    w = t[:-1].split(" ")
    return (len(w) == 4 and w[0] in ((bid,) if bid else (boot_id(), "-")) and w[1:3] == [result, "a0=%s" % a0] and
            w[3].startswith("acks=") and (acks is None or w[3] == "acks=%s" % acks))


def reads_only(res):
    """W1169: every I2C transfer is a read (read_write 1), and there is at least one"""
    x = xfers(res)
    return bool(x) and all(" rw=1 " in l for l in x)


def scanned(res):
    """the I2C_SLAVE addresses the run set, in order"""
    return [l.split(" arg=")[1].split(" ")[0] for l in res["ioctl"].splitlines() if "I2C cmd=00000703 arg=" in l]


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
            ("nochip_same", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "2")]),
            ("board_chip", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], G010SP + "; " + I2C % "2")]),
            # W1169 (TASKS #749)
            ("lc_chip", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "l")]),
            ("c24lc16", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "6")]),
            ("other52", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "x")]),
            ("self_echo_a2", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "s" + "; " + A2_AT_51),
                              ("test", ["-d", "yes"], I2C % "s")]),
            ("reuse_chip", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "6" + "; " + BOOTID),
                            ("test", ["-d", "yes"], "")]),
            ("reuse_none", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "2" + "; " + BOOTID),
                            ("test", ["-d", "yes"], "")]),
            ("reuse_nobus", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + BOOTID),
                             ("test", ["-d", "yes"], I2C % "3")]),
            # W1244 (SFP-A0-SRC)
            ("busy_chip", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "f")]),
            ("src_chip", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "2" + "; " + SRC % "chip")]),
            ("src_emulated", [("test", ["-d", "yes", "-e", "1", "-P", "enable"],
                               sd.IMG + "; " + I2C % "3" + "; " + SRC % "emulated")]),
            ("src_bad", [("test", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "2" + "; " + SRC % "yes")]),
            ("src_reuse", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "3" + "; " + BOOTID),
                           ("test", ["-d", "yes"], SRC % "emulated")])]
    if os.path.isfile(UBOOT_DUMP):
        SCEN += [("src_refused", [("test", ["-d", "yes", "-e", "1", "-P", "enable"],
                                   "; ".join((sd.IMG, I2C % "2", SRC % "chip", SPS_BOARD, HUAWEI)))]),
                 ("src_refused_ctl", [("test", ["-d", "yes", "-e", "1", "-P", "enable"],
                                       "; ".join((sd.IMG, I2C % "2", SRC % "chip", SPS_BOARD)))])]
    elif verbose:
        print("  SKIP src_refused / src_refused_ctl: no MA5671A U-Boot dump at %s (SFP_UBOOT_DUMP names one)" % UBOOT_DUMP)
    if CIG_DUMP and os.path.isfile(CIG_DUMP):
        SCEN += [("src_emul_refused", [("test", ["-d", "yes", "-e", "1", "-P", "enable"],
                                        "; ".join((sd.IMG, I2C % "3", SRC % "emulated", CIG_BOARD)))])]
    elif verbose:
        print("  SKIP src_emul_refused: no G-010S-A U-Boot dump (SID_CIG_UBOOT names one; a tester's, never in the tree) — "
              "sid_test's chipboard.* checks cover the board rule on the host")
    # W1244: the switch applied at once by the daemon's reload (steps: kind, args, setup, events)
    SCEN += [("live_chip", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "2" + "; " + BOOTID),
                            ("test", ["-a"], sd.CANNED, live_events("chip"))]),
             ("live_emul", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "3" + "; " + BOOTID),
                            ("test", ["-a"], sd.CANNED, live_events("emulated"))]),
             ("live_auto_same", [("oprep", ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG + "; " + I2C % "3" + "; " + BOOTID),
                                 ("test", ["-a"], sd.CANNED, live_events(None))])]
    n = 1
    import queue
    free = queue.Queue()
    for sb_ in sd.sandboxes(a.work, "pe", a.sandbox, binary, keep, n):
        free.put(sb_)

    def run(item):
        name, steps = item
        sb = free.get()
        try:
            for f in ("proc/sys/kernel/random/boot_id",) + BOARD_FILES:   # W1169 / W1244: planted files are one scenario's alone
                try:
                    os.remove(os.path.join(sb.R, f))
                except OSError:
                    pass
            chained, last = False, None
            for i, step in enumerate(steps):
                kind, args, setup = step[:3]
                events = step[3] if len(step) > 3 else ()                # W1244: a daemon step's events (the reload)
                sb.install("stock" if kind == "prep" else "ours")        # oprep: ours prepares (SFP-A0-CHIP)
                last = sb.run("pe_%s_%d" % (name, i), args, setup.replace("%R%", sb.R), chained, 30 if events else 20,
                              events=events)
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
           "processing enabled" in r["stdout"] and rec_is(r, "nobus", 80, "00"),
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
           "a physical EEPROM answers at i2c-0 0x50" in r["syslog"] and rec_is(r, "chip", 255, "01") and reads_only(r),
           "a physical EEPROM: A0h switched off (0xff) and never loaded, A2h loaded, processing enabled, rc 0; record: chip a0=255", r)

    r = res["chip_was_on"]
    report("chip_was_on", r and addr_sets(r) == ["ff"] and len(xfers(r)) == 2 + 7 * 3 and not a0_loads(r) and r["rc"] == 0 and
           inst0_addr(r) == 0xFF and rec_is(r, "chip", 255, "01"),
           "A0h at 0x50 when the chip is found: off, confirmed by a second probe, not reloaded; record: chip a0=255", r)

    r = res["self_echo"]
    report("self_echo", r and addr_sets(r) == ["ff", "50"] and a0_loads(r) and r["rc"] == 0 and inst0_addr(r) == 0x50 and
           "own emulated A0h" in r["syslog"] and rec_is(r, "none", 80),
           "the probe found our own A0h: off, nothing answers, back at 0x50 and loaded; record: none a0=80", r)

    r = res["nochip_same"]
    report("nochip_same", r and addr_sets(r) == ["50"] and a0_loads(r) and inst0_addr(r) == 0x50 and r["rc"] == 0 and
           rec_is(r, "none", 80, "00") and reads_only(r) and len(xfers(r)) == 5 + 7 * 3 and
           scanned(r) == ["00000050"] + ["%08x" % a for a in range(0x51, 0x58)] and "nothing answers at 0x50-0x57" in r["syslog"] and
           "(errno at 0x50: 6, 0x51-0x57: 6 6 6 6 6 6 6)" in r["syslog"],
           "no chip (the MA5671A): one addr_set(0, 0x50), A0h loaded — as before; 0x50-0x57 read, only reads; record: none a0=80 "
           "acks=00; the line names each address's errno, 0x50's included (ENXIO 6)", r)

    r = res["board_chip"]
    report("board_chip", r and addr_sets(r) == ["ff"] and not a0_loads(r) and a1_loads(r) and inst0_addr(r) == 0xFF and
           r["rc"] == 0 and rec_is(r, "chip", 255, "00") and "physical EEPROM (G-010S-P): emulated A0h disabled" in r["syslog"],
           "a G-010S-P whose probe failed: the board still keeps the emulated A0h off; record: chip a0=255 acks=00", r)

    # W1169 (TASKS #749)
    r = res["lc_chip"]
    report("lc_chip", r and addr_sets(r) == ["ff"] and not a0_loads(r) and inst0_addr(r) == 0xFF and r["rc"] == 0 and
           rec_is(r, "chip", 255, "01"), "an LC-connector SFF A0h is a chip too: A0h off; record: chip a0=255 acks=01", r)
    r = res["c24lc16"]
    report("c24lc16", r and addr_sets(r) == ["ff"] and not a0_loads(r) and inst0_addr(r) == 0xFF and r["rc"] == 0 and
           rec_is(r, "chip", 255, "ff") and reads_only(r) and "an SFP EEPROM chip answers (0x50 0x51 0x52" in r["syslog"],
           "a 2 KiB chip at 0x50-0x57: A0h off, only reads; record: chip a0=255 acks=ff", r)
    r = res["other52"]
    report("other52", r and addr_sets(r) == ["50"] and a0_loads(r) and inst0_addr(r) == 0x50 and r["rc"] == 0 and
           rec_is(r, "other", 80, "04") and reads_only(r) and "a device answers at 0x52 but holds no SFP" in r["syslog"],
           "a non-EEPROM device at 0x52: A0h stays emulated at 0x50 and loaded; record: other a0=80 acks=04", r)
    r = res["self_echo_a2"]
    report("self_echo_a2", r and addr_sets(r) == ["ff", "50"] and inst0_addr(r) == 0x50 and rec_is(r, "none", 80, "02"),
           "i2c-0 on the host's wires with our A2h at 0x51: its answer is recorded (acks=02) and decides nothing (none)", r)
    r = res["reuse_chip"]
    report("reuse_chip", r and not xfers(r) and not scanned(r) and addr_sets(r) == ["ff"] and inst0_addr(r) == 0xFF and
           r["rc"] == 0 and rec_is(r, "chip", 255, "ff", BID) and "this boot's check, made before the emulation" in r["syslog"],
           "the second `-d yes` of a boot takes the first's record: no I2C transfer, A0h off; record unchanged", r)
    r = res["reuse_none"]
    report("reuse_none", r and not xfers(r) and not scanned(r) and addr_sets(r) == ["50"] and r["rc"] == 0 and
           rec_is(r, "none", 80, "00", BID) and
           "(this boot's check, made before the emulation started): nothing answers at 0x50-0x57; the emulated" in r["syslog"] and
           "errno at" not in r["syslog"],
           "the second `-d yes` takes a `none` record: no I2C transfer, A0h at 0x50, and no errno list (no read was made)", r)
    r = res["reuse_nobus"]
    report("reuse_nobus", r and addr_sets(r) == ["ff"] and xfers(r) and rec_is(r, "chip", 255, "01", BID),
           "a nobus record is never reused: the second `-d yes` measures and finds the chip", r)

    # W1244 (SFP-A0-SRC)
    r = res["nochip_same"]
    report("gap_nochip", r and probe_tokens(r) == "T- S T- S T- S T- S T-",
           "no chip: a 10-ms wait after each failed try of the check, none after the last (%s)" % (probe_tokens(r) if r else None), r)
    r = res["chip_enable"]
    report("gap_chip", r and probe_tokens(r) == "T+",
           "a chip on the first try: no wait (%s)" % (probe_tokens(r) if r else None), r)
    r = res["busy_chip"]
    report("busy_chip", r and re.fullmatch(r"(T- S )+T\+", probe_tokens(r)) is not None and addr_sets(r) == ["ff"] and
           not a0_loads(r) and inst0_addr(r) == 0xFF and r["rc"] == 0 and rec_is(r, "chip", 255, "01"),
           "a chip busy for 15 ms: found after the waits, A0h off (%s)" % (probe_tokens(r) if r else None), r)
    r = res["src_chip"]
    n = nr12(r) if r else []
    report("src_chip", r and addr_sets(r) == ["50", "ff"] and inst0_addr(r) == 0xFF and not a0_loads(r) and a1_loads(r) and
           len(n) == 1 and "val=01" in n[0] and r["rc"] == 0 and rec_is(r, "none", 255, "00") and
           "sfp_eeprom.default.a0_source is 'chip': the emulated A0h is off" in r["syslog"],
           "a0_source chip, no chip answers: A0h off and never loaded, A2h loaded, processing on; record: none a0=255", r)
    r = res["src_emulated"]
    report("src_emulated", r and addr_sets(r) == ["ff", "50"] and inst0_addr(r) == 0x50 and a0_loads(r) and r["rc"] == 0 and
           rec_is(r, "chip", 80, "01") and "sfp_eeprom.default.a0_source is 'emulated'" in r["syslog"],
           "a0_source emulated, a chip answers: A0h back at 0x50 and loaded; record: chip a0=80", r)
    r = res["src_bad"]
    report("src_bad", r and addr_sets(r) == ["50"] and inst0_addr(r) == 0x50 and a0_loads(r) and r["rc"] == 0 and
           re.search(r"sfp_eeprom\.default\.a0_source[^\n]*; the module's own EEPROM check decides", r["syslog"]) is not None,
           "a0_source 'yes': refused by the validator, said, read as auto (A0h at 0x50)", r)
    r = res["src_reuse"]
    report("src_reuse", r and not xfers(r) and addr_sets(r) == ["50"] and inst0_addr(r) == 0x50 and r["rc"] == 0 and
           rec_is(r, "chip", 255, "01", BID),
           "the boot's second `-d yes` takes the record and follows a0_source emulated: 0x50, no transfer, record unchanged", r)
    if "src_refused" in res:
        r = res["src_refused"]
        report("src_refused", r and addr_sets(r) == ["50"] and inst0_addr(r) == 0x50 and a0_loads(r) and r["rc"] == 0 and
               "a0_source 'chip' is ignored: this module is a Huawei MA5671A, which has no EEPROM chip" in r["syslog"],
               "a0_source chip on a known MA5671A: ignored with one line, A0h stays at 0x50 and loaded", r)
        r = res["src_refused_ctl"]
        report("src_refused_ctl", r and addr_sets(r) == ["50", "ff"] and inst0_addr(r) == 0xFF and r["rc"] == 0 and
               "is ignored" not in r["syslog"],
               "the same board without factory marks is not known chip-less: a0_source chip honoured (A0h off)", r)

    if "src_emul_refused" in res:
        r = res["src_emul_refused"]
        report("src_emul_refused", r and addr_sets(r) == ["ff"] and inst0_addr(r) == 0xFF and r["rc"] == 0 and
               "a0_source 'emulated' is ignored: this module is a Nokia G-010S-A, which has its own EEPROM chip" in r["syslog"],
               "a0_source emulated on a known G-010S-A: ignored with one line, A0h stays off", r)

    def a0_doc(r):
        try:
            return ((json.loads(r.get("status") or "{}") or {}).get("sfp_i2c") or {}).get("eeprom_addr", [None])[0]
        except ValueError:
            return None
    r = res["live_chip"]
    report("live_chip", r and addr_sets(r) == ["ff"] and inst0_addr(r) == 0xFF and rec_is(r, "none", 255, "00", BID) and
           "reload: the emulated A0h is off now" in r["syslog"] and a0_doc(r) == 255,
           "a0_source chip saved while the daemon runs + its reload: A0h off at once, no restart; record none a0=255, status 255", r)
    r = res["live_emul"]
    report("live_emul", r and addr_sets(r) == ["50"] and a0_loads(r) and inst0_addr(r) == 0x50 and rec_is(r, "chip", 80, "01", BID)
           and "reload: the emulated A0h answers the router at 0x50 now" in r["syslog"] and a0_doc(r) == 80,
           "a0_source emulated + the reload over a chip found at boot: A0h loaded and at 0x50 at once; record chip a0=80", r)
    r = res["live_auto_same"]
    report("live_auto_same", r and addr_sets(r) == [] and inst0_addr(r) == 0xFF and "reload: the emulated A0h" not in r["syslog"],
           "a reload with nothing changed (auto, the boot's own answer): no address set", r)

    if verbose:
        print("proc_enable_test: %d scenarios, %d FAIL, %d BROKEN" % (len(SCEN), bad, broken))
    return (2 if broken else (1 if bad else 0)), failed, broken


def mutate(a):
    if not (a.make_dir and a.mut_dir):
        sys.exit("--mutate needs --make-dir and --mut-dir")
    mk, md = os.path.realpath(a.make_dir), os.path.realpath(a.mut_dir)
    os.makedirs(md, exist_ok=True)
    if not (CIG_DUMP and os.path.isfile(CIG_DUMP)):           # said, never silent: a skipped mutant is not a caught one
        print("  SKIP mutant src_emul_never_refused: no G-010S-A U-Boot dump (SID_CIG_UBOOT names one; a tester's, never in the tree)")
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
