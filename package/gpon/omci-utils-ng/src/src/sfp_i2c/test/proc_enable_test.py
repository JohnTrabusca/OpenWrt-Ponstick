#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""proc_enable_test.py — the EEPROM set-up of `sfp_i2c -d yes` / `-P enable` (D22, TASKS #470; W1291 SFP-TC-SHARE), in W472's
sandbox through sbx_diff.py's runner (the same fake device, file-backed env and run_sfp.sh), one binary per scenario — there is
no stock counterpart (stock2 measured i2c-0), so every scenario states its own property. The census of the router's bus is
mod_sfp_i2c's (its stats view: the fake device's /cfg/w472/state/vpe1_stats, `host_a0` / `host_a2`; the A0h bytes it read:
/cfg/w472/state/chip_a0); `-d yes` sets each bank from it — free = serve (0x50 / 0x51), occupied = OFF (0xff), unknown or no
census = LISTEN (0xd0 / 0xd1) — and touches no I2C bus of its own:
  alone          fresh device, `-P enable`                        -> nr 12 val=01, rc 0 (nothing judges "is it loaded?" any more)
  load_enable    stored images, no census, `-d yes -e 1 -P enable` -> both banks LISTEN, both loaded, nr 12 AFTER the last set
  badenv         env unreadable, `-d yes -P enable`                -> no nr 12 (this run loaded nothing), rc 1
  free           census free/free                                 -> addr 50 / 51, both loaded, enabled
  occupied       census occupied/free + a valid chip A0h          -> A0h 0xff never loaded ("skip A0 init value"), A2h 51, enabled;
                                                                     the census line no warning
  auto_blank     census occupied/free + a BLANK chip (256 x 0xFF)  -> A0h 50, loaded (RV3: the chip never pulls the data line, the
                                                                     router reads ours through it — r682's result); said, no warning
  auto_nearblank census occupied/free + 0xFF but one byte (the 201st) -> not blank: A0h OFF + the warning (every byte is judged)
  auto_invalid   census occupied/free + a chip without valid data   -> A0h 0xff, the census line a WARNING naming 'emulated'
  auto_unread    census occupied/free, the chip's data not read     -> A0h 0xff, "could not be read", no warning (as before RV3)
  a2_occupied    census occupied/occupied                         -> both OFF; A2h still LOADED (its region is the module's own
                                                                     store: omcid's vendor / equipment ids — W1298); enabled
  unknown        census unknown/unknown                           -> d0 / d1, both loaded
  not_run        host_census: not run                             -> d0 / d1 (an older module: no census)
  no_i2c         no scenario opens /dev/i2c-0 (the bus of the old check)
  src_chip       a0_source chip, census unknown                   -> A0h LISTEN d0 (W1307 F-A1: never OFF on an unknown census — the
                 engine turns OFF itself on the chip's second ACK)
  src_chip_free  a0_source chip, census free                      -> refused (one line), A0h 50
  src_chip_valid / src_chip_blank / src_chip_invalid / src_chip_unread  a0_source chip beside each device -> A0h 0xff (the owner's
                 word), the warning beside a blank or invalid one
  src_emul       a0_source emulated, census unknown               -> A0h 50 (obeyed while the census is unknown)
  src_emul_chip  a0_source emulated, census occupied, valid chip  -> refused (one line), A0h 0xff
  src_emul_invalid a0_source emulated, census occupied, chip without valid data -> obeyed with a warning, A0h 50
  src_emul_blank a0_source emulated, census occupied, blank chip  -> obeyed, A0h 50, no "both together" warning (ours is read)
  src_emul_unread a0_source emulated, census occupied, chip not read -> refused ("could not be read"), A0h 0xff
  src_bad        a0_source 'yes'                                  -> the validator's line, read as auto
  live_chip      daemon reload, a0_source chip over census occupied after an emulated boot (blank chip) -> A0h off at once
  live_emul      daemon reload, a0_source emulated beside a chip without valid data, A0h off and never loaded at boot -> A0h
                 loaded by the reload and at 0x50
  live_auto_blank daemon reload, a0_source chip -> auto beside a blank chip, A0h off and never loaded at boot -> loaded, A0h 50
  live_same      daemon reload, auto, the request unchanged -> no address set (the engine's own decisions live in the engine
                 and survive: a reload never re-enables a bank it turned off — W1298)
  mon_disabled   the early step never ran (driver: A2h not loaded), the monitor starts -> it sets the EEPROM up itself: both
                 loaded, 50 / 51, processing on (W1298 §8 B2: ONE owner, the early step only does it sooner)
  mon_failed     the early step ran and loaded nothing (env unreadable then, readable now) -> the monitor's set-up loads, enables
  mon_failed_again  the env still unreadable at the monitor -> nothing loaded, processing stays off, said
  mon_loaded     the early step loaded (driver: loaded 1 1) -> the monitor sets nothing up, enables
  mon_no_optic   the early step never ran AND /dev/optic0 is missing (W1307 R-7): the monitor sets up, cannot run, and still enables
                 processing before it gives up (the router reads the module)
  mon_unreadable the stats view exists but cannot be read, no early step -> the monitor sets up (d0 / d1: no census), enables
                 (W1298 §9 F14: "cannot read" is "never loaded" — the fail-safe direction)
Exit 0 all hold · 1 a property failed · 2 BROKEN PROBE (a run produced no rc).
  proc_enable_test.py --bin build/mips/sfp_i2c.sbx --work <.../build/scratch/sfp_i2c_sandbox>
                      --sandbox <sandbox_w472> [--keep] [--only SCENARIO,…]   (--only: run and judge those alone)
  proc_enable_test.py ... --mutate --make-dir <omci-utils-ng> --mut-dir <scratch dir>
      builds each MUTANT of sfp_i2c.c / sfp_daemon.c (MUTANTS below) from build/mips/sfp_i2c.sbx.plan (tools/mutlib.py Plan: the
      tree plus the mutated file) and requires its named scenarios to FAIL, each mutant a child of this tool (`--only` those
      scenarios, a sandbox of its own, killed whole past MUT_LIMIT_S: TIMEOUT), side by side through the machine's test pool; the
      unmutated binary passes every scenario first, each scenario a control of its own (TASKS #834 part BL7). rc 0 all caught ·
      1 one survived · 2 BROKEN / TIMEOUT; mutlib's controls MUTLIB_PLANT_SURVIVOR=1|each, MUTLIB_PLANT_BROKEN=1, MUTLIB_PLANT_HUNG=1
"""
import argparse, json, os, re, signal, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbx_diff as sd                                       # noqa: E402
sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools")))
import mutlib                                               # noqa: E402  (TASKS #834 part BL7: --mutate)


def nr12(res):
    return [l for l in res["ioctl"].splitlines() if "nr=12(" in l]


def last_set_before(res, line):
    lines = res["ioctl"].splitlines()
    i = lines.index(line)
    sets = [j for j, l in enumerate(lines) if "nr=0(set)" in l]
    mins = {m for m in (0, 1) if any(("SFP%d " % m) in lines[j] for j in sets if j < i)}
    return mins == {0, 1} and all(j < i for j in sets)


ADDR_SET = re.compile(r"SFP([01]) cmd=80015302 nr=2\(addr_set\) ctrl\.len=\d+ val=([0-9a-f]{2}) ")


def stats(a0, a2, ran=True, loaded="0 0"):
    """the fake device's stats view with a census (sfp_rd.h sfp_census_parse reads it), one line per row — real newlines: a
    printf FORMAT turns `\\n` into a newline, an ARGUMENT keeps it as two characters (until W1298 §8 the rows went in the format
    doubled, so the file held literal backslash-n, nothing was parsed, and every census scenario saw "no census"). The fake never
    updates it, so `loaded` is what the real driver would say when the step that READS it runs: "1 1" after a successful set-up"""
    rows = ["engine: tc", "state: present", "host_census: %s" % ("ran" if ran else "not run"),
            "host_a0: %s acks 0 naks 3" % a0, "host_a2: %s acks 0 naks 3" % a2, "loaded: %s" % loaded]
    return "mkdir -p $R/cfg/w472/state; printf '%%s\\n' %s > $R/cfg/w472/state/vpe1_stats" % " ".join("'%s'" % r for r in rows)


def chip(valid=True, blank=False, hole=None):
    """the A0h bytes the census read at 0x50: 03 04, a right CC_BASE — or a wrong one; blank = all 256 bytes 0xFF (RV3), with
    hole = one byte index 0x00 instead (a chip that is NOT blank)"""
    b = bytearray(256)
    b[0], b[1] = 3, 4
    b[63] = (sum(b[:63]) & 0xFF) ^ (0 if valid else 0xFF)
    if blank:
        b = bytearray(b"\xff" * 256)
        if hole is not None:
            b[hole] = 0
    # one backslash: printf's FORMAT turns \NNN into the byte (doubled, until W1298 §8, the file held the escapes as text)
    return "printf '%s' > $R/cfg/w472/state/chip_a0" % "".join("\\%03o" % x for x in b)


SRC = "uciset sfp_eeprom.default.a0_source=%s"
BLANK, INVALID = chip(blank=True), chip(False)
CENSUS_LINE = re.compile(r"<(\d+)>[^\n]*?(EEPROM: on the router's I2C bus [^\n]*)")
UNRECOGNISED = "the router may not recognise the module: setting sfp_eeprom.default.a0_source to 'emulated'"


def census_line(res):
    """(syslog severity, text) of the boot's census line, (None, '') if absent (severity = PRI & 7: 4 warning, 5 notice)"""
    m = CENSUS_LINE.search(res.get("syslog", "")) if res else None
    return (int(m.group(1)) & 7, m.group(2)) if m else (None, "")


def warned(res):
    sev, txt = census_line(res)
    return sev == 4 and UNRECOGNISED in txt


def quiet(res):
    sev, txt = census_line(res)
    return sev is not None and sev > 4 and UNRECOGNISED not in txt

STATE_FILES = ("cfg/w472/state/vpe1_stats", "cfg/w472/state/chip_a0")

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
    ("live_ignored", "int sfp_a0_source_live(void)\n{\n", "int sfp_a0_source_live(void)\n{\n\treturn -1;\n",
     ("live_chip", "live_emul")),
    ("live_no_load", "\tif (want != SFP_OFF && !sfp_region_loaded(0, NULL)) {", "\tif (0) {", ("live_emul",)),
    ("live_sets_unchanged", "\tu8 want = bank_addr(0, s, &c, chip);\n\tif (want == cur) return cur;",
     "\tu8 want = bank_addr(0, s, &c, chip);", ("live_same",)),
    # W1298 §8 B2 — the monitor owns the set-up (5th field: the file mutated, default sfp_i2c.c)
    ("monitor_never_sets_up", "\tif (sfp_load_needed()) {", "\tif (0) {", ("mon_disabled", "mon_failed"), "sfp_daemon.c"),
    ("no_enable_without_devices", "\t\tif (load_ok && dev_processing(1) == 0)\n", "\t\tif (0)\n", ("mon_no_optic",),
     "sfp_daemon.c"),   # W1307 R-7
    ("monitor_enables_empty", "\tD.processing_ok = load_ok && dev_processing(1) == 0;", "\tD.processing_ok = dev_processing(1) == 0;",
     ("mon_failed_again",), "sfp_daemon.c"),
    ("chip_a0_cut", "long n = sio_read_chip_a0(a0, sizeof a0);", "long n = sio_read_chip_a0(a0, 256);",
     ("src_emul_invalid", "src_emul_chip", "auto_blank")),   # io_read_file's terminator byte: a 256-byte read of 256 is -EFBIG
    ("unreadable_says_loaded", "\treturn l == 0 || l == -2;", "\treturn l == 0;", ("mon_unreadable",)),
    ("monitor_always_sets_up", "\treturn l == 0 || l == -2;", "\t(void)l;\n\treturn true;", ("mon_loaded",)),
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


def addr_sets(res, inst=0):
    return [m.group(2) for m in map(ADDR_SET.search, res["ioctl"].splitlines()) if m and m.group(1) == str(inst)]


LOAD = re.compile(r"SFP([01]) cmd=\S+ nr=0\(set\) ctrl\.len=\d+ count=(\d+) start=0 ")


def loads(res, inst):
    """the set-up's loads of instance `inst`: the whole region from offset 0 (640 bytes; >= 256 here) — never the monitor's DDM
    writes (A2h 96..127 every pass) nor fix_checksums' 96-byte rewrite of A2h 0..95 (CC_DMI), which follows every set-up"""
    return [l for l in res["ioctl"].splitlines() for m in [LOAD.search(l)] if m and m.group(1) == str(inst) and int(m.group(2)) >= 256]


def load_before_start_writes(res):
    """the monitor's set-up loads A2h BEFORE its start writes A2h 110 (a load after them would overwrite them)"""
    lines = res["ioctl"].splitlines()
    ld = [i for i, l in enumerate(lines) for m in [LOAD.search(l)] if m and m.group(1) == "1" and int(m.group(2)) >= 256]
    w110 = [i for i, l in enumerate(lines) if "SFP1 cmd=" in l and "nr=0(set)" in l and " start=110 " in l]
    return bool(ld and w110) and ld[-1] < w110[0]


def a0_loads(res):
    return loads(res, 0)


def a1_loads(res):
    return loads(res, 1)


def inst0_addr(res):
    return res["inst0"][0x3C2] if res and len(res["inst0"]) > 0x3C2 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--sandbox", required=True)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--only", default="", help="comma list of scenarios: run and judge only those (a mutant's run)")
    ap.add_argument("--mutate", action="store_true")
    ap.add_argument("--make-dir")
    ap.add_argument("--mut-dir")
    a = ap.parse_args()
    if a.mutate:                                            # (each mutant's child locks its own sandbox)
        sys.exit(mutlib.main("proc_enable_test --mutate", lambda: mutate(a)))
    lk = sd.lock_workdir(a.work, "pe")                      # noqa: F841 (held until exit; <work>/pe is this tool's)
    rc, failed, broken = run_all(a, a.bin, a.keep, True, [x for x in a.only.split(",") if x] or None)
    sys.exit(rc)


def scenarios():
    """(name, steps) of every scenario, in the report's order"""
    I, P = ["-d", "yes", "-e", "1", "-P", "enable"], sd.IMG
    return [("alone", [("test", ["-P", "enable"], "")]),
            ("load_enable", [("test", I, P)]),
            ("badenv", [("test", ["-d", "yes", "-P", "enable"], P + "; " + sd.BADCRC)]),
            ("free", [("test", I, P + "; " + stats("free", "free"))]),
            ("occupied", [("test", I, P + "; " + stats("occupied", "free") + "; " + chip())]),
            ("auto_blank", [("test", I, P + "; " + stats("occupied", "free") + "; " + BLANK)]),
            ("auto_nearblank", [("test", I, P + "; " + stats("occupied", "free") + "; " + chip(blank=True, hole=200))]),
            ("auto_invalid", [("test", I, P + "; " + stats("occupied", "free") + "; " + INVALID)]),
            ("auto_unread", [("test", I, P + "; " + stats("occupied", "free"))]),
            ("a2_occupied", [("test", I, P + "; " + stats("occupied", "occupied"))]),
            ("unknown", [("test", I, P + "; " + stats("unknown", "unknown"))]),
            ("not_run", [("test", I, P + "; " + stats("unknown", "unknown", ran=False))]),
            ("src_chip", [("test", I, P + "; " + stats("unknown", "free") + "; " + SRC % "chip")]),
            ("src_chip_free", [("test", I, P + "; " + stats("free", "free") + "; " + SRC % "chip")]),
            ("src_chip_valid", [("test", I, P + "; " + stats("occupied", "free") + "; " + chip() + "; " + SRC % "chip")]),
            ("src_chip_blank", [("test", I, P + "; " + stats("occupied", "free") + "; " + BLANK + "; " + SRC % "chip")]),
            ("src_chip_invalid", [("test", I, P + "; " + stats("occupied", "free") + "; " + INVALID + "; " + SRC % "chip")]),
            ("src_chip_unread", [("test", I, P + "; " + stats("occupied", "free") + "; " + SRC % "chip")]),
            ("src_emul", [("test", I, P + "; " + stats("unknown", "free") + "; " + SRC % "emulated")]),
            ("src_emul_chip", [("test", I, P + "; " + stats("occupied", "free") + "; " + chip() + "; " + SRC % "emulated")]),
            ("src_emul_invalid", [("test", I, P + "; " + stats("occupied", "free") + "; " + INVALID + "; " + SRC % "emulated")]),
            ("src_emul_blank", [("test", I, P + "; " + stats("occupied", "free") + "; " + BLANK + "; " + SRC % "emulated")]),
            ("src_emul_unread", [("test", I, P + "; " + stats("occupied", "free") + "; " + SRC % "emulated")]),
            ("src_bad", [("test", I, P + "; " + stats("free", "free") + "; " + SRC % "yes")]),
            # the switch applied at once by the daemon's reload (steps: kind, args, setup, events)
            ("live_chip", [("oprep", I, P + "; " + stats("occupied", "free", loaded="1 1") + "; " + chip(False) + "; " + SRC % "emulated"),
                           ("test", ["-a"], sd.CANNED, live_events("chip"))]),
            ("live_emul", [("oprep", I, P + "; " + stats("occupied", "free", loaded="0 1") + "; " + chip(False)),
                           ("test", ["-a"], sd.CANNED, live_events("emulated"))]),
            ("live_auto_blank", [("oprep", I, P + "; " + stats("occupied", "free", loaded="0 1") + "; " + BLANK + "; " + SRC % "chip"),
                                 ("test", ["-a"], sd.CANNED, live_events("auto"))]),
            ("live_same", [("oprep", I, P + "; " + stats("unknown", "free", loaded="1 1")),
                           ("test", ["-a"], sd.CANNED, live_events(None))]),  # the engine decided "free": A0h 0x50
            # W1298 §8 B2: the monitor's own set-up
            ("mon_disabled", [("test", ["-a"], sd.CANNED + "; " + P + "; " + stats("free", "free"), live_events(None))]),
            ("mon_no_optic", [("test", ["-a"], sd.CANNED + "; " + P + "; " + stats("free", "free") + "; rm -f $R/dev/optic0",
                               live_events(None))]),
            ("mon_failed", [("oprep", ["-d", "yes", "-P", "enable"], P + "; " + sd.BADCRC + "; " + stats("free", "free")),
                            ("test", ["-a"], sd.CANNED + "; " + P, live_events(None))]),
            ("mon_failed_again", [("oprep", ["-d", "yes", "-P", "enable"], P + "; " + sd.BADCRC + "; " + stats("free", "free")),
                                  ("test", ["-a"], sd.CANNED, live_events(None))]),
            ("mon_unreadable", [("test", ["-a"], sd.CANNED + "; " + P + "; mkdir -p $R/cfg/w472/state/vpe1_stats",
                                 live_events(None))]),       # a directory: open() works, read() fails (EISDIR)
            ("mon_loaded", [("oprep", I, P + "; " + stats("free", "free", loaded="1 1")),
                            ("test", ["-a"], sd.CANNED, live_events(None))])]


def run_all(a, binary, keep, verbose, only=None):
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
            for f in STATE_FILES:                                 # planted files are one scenario's alone
                q = os.path.join(sb.R, f)
                try:
                    os.rmdir(q) if os.path.isdir(q) else os.remove(q)   # mon_unreadable plants a directory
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
            return last
        finally:
            free.put(sb)

    ran = {s_[0] for s_ in SCEN}
    res = dict(zip([s[0] for s in SCEN], sd.test_slots.pmap(run, SCEN, jobs=n, rss_mb=sd.RSS_MB, label="proc_enable")))

    def report(name, ok, why, res):
        nonlocal bad, broken
        if name != "no_i2c" and name not in ran:          # BL7: a scenario that did not run (--only) is not judged
            return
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
                print("    rc=%s stdout=%r stderr=%r\n    nr12=%r addr_set=%r/%r inst0 addr=%r\n    syslog=%r" % (
                    res["rc"], res["stdout"][-200:], res["stderr"][-200:], nr12(res), addr_sets(res), addr_sets(res, 1),
                    inst0_addr(res), res.get("syslog", "")[-400:]))

    def enabled(r):
        n = nr12(r) if r else []
        return len(n) == 1 and "val=01" in n[0] and r["rc"] == 0

    def banks(r, a0, a2):
        return r and addr_sets(r) == [a0] and addr_sets(r, 1) == [a2]

    r = res.get("alone")
    report("alone", r and enabled(r), "processing_enable(1), rc 0 — no judging from bytes or a marker file", r)
    r = res.get("load_enable")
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


# TASKS #834 part BL7: a mutant's run is a CHILD of this tool (`--only` its named scenarios, in a sandbox of its own, a session of
# its own: mutlib.sh_mutant kills it whole past MUT_LIMIT_S — TIMEOUT, never caught); the longest needs 2 daemon scenarios of
# ~11 s at their 30 s limits
MUT_LIMIT_S = 600
MUT_RSS_MB = 250                 # a child: python + one sandbox's qemu sfp_i2c and its syslogd
FAIL_RE = re.compile(r"^  (FAIL|BROKEN) (\S+)", re.M)


def mut_list():
    """MUTANTS as mutlib mutants: (name, [(src/sfp_i2c/<file>, needle, replacement)], row = the scenarios that must FAIL)"""
    return [mutlib.Mutant(m[0], [("src/sfp_i2c/" + (m[4] if len(m) > 4 else "sfp_i2c.c"), m[1], m[2])], row=tuple(m[3]))
            for m in MUTANTS]


def mutate(a):
    """every MUTANT built from the sandbox build's plan (build/mips/sfp_i2c.sbx.plan: the tree plus the one mutated file, in a
    shadow of the tree — no copy, no make) and run on the scenarios that must FAIL, side by side through the machine's test
    pool (tools/mutlib.py run); the unmutated binary passes every scenario first, each scenario a control of its own, side by
    side. CAUGHT = every named scenario FAILED and none was BROKEN (no rc); SURVIVED = one of them passed. The verdict reads the
    named scenarios only — the old serial loop ran all 34 per mutant and read the same ones (a BROKEN one elsewhere then failed
    the mutant; the controls prove every scenario runs on the unmutated binary)."""
    if not (a.make_dir and a.mut_dir):
        raise mutlib.Broken("--mutate needs --make-dir and --mut-dir")
    mk, md = os.path.realpath(a.make_dir), os.path.realpath(a.mut_dir)
    plan = mutlib.Plan(mk, "build/mips/sfp_i2c.sbx.plan")
    me = os.path.abspath(__file__)
    muts = mut_list()

    def child(binary, d, scen, limit, m=None):
        """(failed, broken) of one child run of `scen` on `binary` in d's own sandbox"""
        cmd = [sys.executable, me, "--bin", binary, "--work", os.path.join(d, "build/scratch/sfp_i2c_sandbox"), "--sandbox",
               a.sandbox, "--only", ",".join(scen)]
        r = mutlib.sh_mutant(m, cmd, limit) if m else mutlib.sh_bounded(cmd, limit)
        got = FAIL_RE.findall(r.out)
        failed, broken = {n for k, n in got if k == "FAIL"}, {n for k, n in got if k == "BROKEN"}
        if r.rc not in (0, 1, 2) or (r.rc == 1 and not failed) or (r.rc == 2 and not broken) or (r.rc == 0 and got):
            raise mutlib.Broken("proc_enable_test rc %d%s, FAIL %s BROKEN %s:\n%s" % (
                r.rc, r.signal_note(), sorted(failed), sorted(broken), r.out[-1500:]))
        return failed, broken

    def control_of(name):
        def control(d):
            failed, broken = child(a.bin, d, (name,), MUT_LIMIT_S)
            return "failed %s broken %s" % (sorted(failed), sorted(broken)) if failed or broken else None
        return control

    def one(m, d):
        prog = plan.rebuild(mutlib.mutate_texts(m, lambda f: open(os.path.join(mk, f)).read()), os.path.join(d, "b"))
        failed, broken = child(prog, d, m.row, MUT_LIMIT_S, m)
        detail = "failed %s, required %s" % (sorted(failed), list(m.row))
        if broken:
            raise mutlib.Broken("%s; BROKEN (no rc) %s" % (detail, sorted(broken)))
        return mutlib.verdict(set(m.row) <= failed, detail)

    scen = [n for n, _ in scenarios()]
    bad = sorted({x for m in muts for x in m.row} - set(scen))
    if bad:
        raise mutlib.Broken("MUTANTS name scenarios that do not exist: %s" % ", ".join(bad))
    if os.environ.get("MUTLIB_ONLY"):                 # a targeted run: the controls of the scenarios its mutants name
        named = {x for m in mutlib.select(muts, os.environ["MUTLIB_ONLY"]) for x in m.row}
        scen = [n for n in scen if n in named]
    return mutlib.run("proc_enable_test", muts, one, control=[(n, control_of(n)) for n in scen], work=md, rss_mb=MUT_RSS_MB,
                      cost_file=md + ".cost.json", plant_key=lambda m: ",".join(m.row), bounded=True,
                      plant_broken=lambda ms: mutlib.Mutant("_planted_broken", [(ms[0].edits[0][0], ms[0].edits[0][1],
                                                            ms[0].edits[0][1] + "\n#error planted build failure\n")], ms[0].row))


if __name__ == "__main__":
    main()
