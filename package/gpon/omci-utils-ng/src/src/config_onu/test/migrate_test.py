#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
r"""migrate_test.py --rootfs ROOT --script FILE --stub FILE --say FILE --work DIR [--mutants] [--only RE] [-v]
                   [--corpus-testers DIR] [--corpus-configs DIR ...]
— /usr/libexec/omci-ng/gpon_config_migrate (W922, TASKS #657 D2 step 4: the retired option gpon.ploam.nPassword; W927, D3: THE
table's other rows — the renames to 7.5.1's names, the retired options, olt_remote_debug, six PEs; see TABLE CASES below) RUN with the
image's own busybox sh + uci under qemu-mips (tools/image_box.py run_root), on a throw-away box per case, through its uci-defaults
caller /etc/uci-defaults/96_gpon_config_migrate (the stub — the same script `omng unit_env restore` runs after a restore). The box:
/etc/config/gpon as a unit upgraded from an image before W922 keeps it; `fw_printenv` a stub answering `-n nPassword` from the case's
env (exit 1 when the env holds none, as uboot-envtools does); `logger` a stub recording every line; --say the shared log helper
(src/common/files/omng_say.sh) at /lib/functions/omng_say.sh, which the script sources; /dev/log a socket node
(logd up) and /dev/kmsg a plain file — a case with logd=False (t_before_logd, W1023) has no socket, as at S10 before logd
starts, and its lines must be in the kernel log as "<13>TAG: TEXT", none handed to logger. Per case it checks:
  R  the result: gpon.ploam's and gpon.onu's options after the run equal the case's EXPECTED ones (the decision table in the
     script's header: the vendor default deleted; another password the boot used moved into gpon.onu.ploam_password in hex
     notation; one it did not use, or not a password at all, deleted)
  N  no-op: a case without the option leaves the file BYTE-identical (nothing committed)
  I  idempotent: a second run leaves the file byte-identical to the first run's
  L  the log: each expected phrase present; NO password value — neither its words nor its hex digits (D12, the brief)
  X  exit status 0 of both runs (a uci-defaults script that fails is kept and re-run at every boot)
TABLE CASES (W927): each a set of configuration files (/etc/config/gpon, nmea, synce, sfp_eeprom) and the uci view EXPECTED of
each after the run (`uci show` of the FILES in the box, the readers' view): R (every key), N, I, L and X as above, C (no uci
delta left uncommitted: a change only in /tmp/.uci is lost — or committed by the next writer); and T, a static check —
the script's RENAMES block is exactly EXPECTED_RENAMES (each new name cited to mod_onu's CLI help) and lists no goi key, no
U-Boot env name and not gpon.onu.nSerial.
CORPUS (W927; property checks, not a fixed expectation): --corpus-testers DIR — every `uci show` of gpon + sfp_eeprom in a
tester report's BUILD*.scrubbed.txt under DIR (scrubbed values become the placeholder BLANKED), --corpus-configs DIR — every
directory holding etc/config/gpon under DIR (a shipped tree, the vendors' images: their files byte for byte, comments and
quoting included). Per corpus entry: X, I, and P — every old name gone with its value under the new name (the new name's own
value when both were set), every retired option gone, the log level / six-PE rows as the table says, EVERY other key and every
section the same value. An empty corpus where one was asked for is a BROKEN PROBE.
--mutants: each MUTANT (one needle of the script) and each SAY_MUTANT (one needle of the log helper — its own selftest is
src/common/test/say_test.py; these prove THIS script reaches the helper's rule) must make at least one case fail (the corpus is
not re-run for them).
Exit: 0 pass · 1 a check failed · 2 BROKEN PROBE (no rootfs / uci / busybox, no image box, the box did not run, a mutant needle
not exactly once, an empty corpus) · 3 usage.
LIMITATIONS: emulation — logger and fw_printenv are stubs (the real fw_printenv reads the U-Boot env through /etc/fw_env.config;
the stub models only its `-n NAME` answer and exit code); the boot readers' constant (config_onu co_pure.h
CO_PW_VENDOR_DEFAULT_WORDS) is proven by their own tests (cb_box_test cfg_bad, omcid_test, cc_test), not here. Synthetic values only.
"""
import argparse, os, re, shutil, stat, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
import image_box  # noqa: E402  (W929: THE image box)

DEFAULT = "0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x30"
OTHER = "0x51 0x58 0x43 0x41 0x4e 0x41 0x52 0x59 0x37 0x37"           # "QXCANARY77": a canary, never in a log
OTHER_HEX = "51584341" + "4e415259" + "3737"
SHORT = "0x1 0x2 0x3 0x4 0x5 0x6 0x7 0x8 0x9 0xA"
SHORT_HEX = "0102030405060708090a"
PLOAM = {"ploam_timeout_1": "10", "ploam_timeout_2": "100"}            # the section's other options: never touched
LOG_MOVED = "The PLOAM password moved from the old option gpon.ploam.nPassword to gpon.onu.ploam_password."
LOG_BAD = "The old option gpon.ploam.nPassword held no PLOAM password the module could use: removed."


class Broken(Exception):
    pass


def check(out, name, ok, detail=""):
    if not ok:
        out.append("FAIL %s%s" % (name, (": " + str(detail)) if detail else ""))
    return ok


def gpon_text(npw, onu=None, ploam_section=True):
    t = "config gpon 'onu'\n\toption mib_file 'data_1g_8q_us1280_ds512.ini'\n"
    for k, v in (onu or {}).items():
        t += "\toption %s '%s'\n" % (k, v)
    if ploam_section:
        t += "\nconfig gpon 'ploam'\n"
        if npw is not None:
            t += "\toption nPassword '%s'\n" % npw
        for k, v in PLOAM.items():
            t += "\toption %s '%s'\n" % (k, v)
    return t


def C(name, npw, onu=None, env=None, want_onu=None, logs=(), absent_logs=(), ploam_section=True, files=(), noop=False):
    """want_onu: gpon.onu's options after (None = unchanged); the ploam section must end without nPassword, its other options
    as they were — except a noop case (the option absent to uci): the file byte-identical"""
    return dict(name=name, npw=npw, onu=onu or {}, env=env, want_onu=want_onu, logs=logs, absent_logs=absent_logs,
                ploam_section=ploam_section, files=files, noop=noop or npw is None)


def cases():
    L = []
    # ---- the vendor default (ten 0x30, DECODED: any case of the 0x prefix and of the digits): deleted, nothing logged
    L.append(C("default_deleted", DEFAULT, absent_logs=(LOG_MOVED, LOG_BAD)))
    L.append(C("default_upper", "0X30 0x30 0x30 0x30 0x30 0X30 0x30 0x30 0x30 0x30", absent_logs=(LOG_MOVED, LOG_BAD)))
    L.append(C("default_with_env", DEFAULT, env=OTHER, absent_logs=(LOG_MOVED, LOG_BAD)))
    # ---- no option / no section: nothing changes
    L.append(C("absent", None))
    L.append(C("no_ploam_section", None, ploam_section=False))
    # ---- another password, used by the boot (no configured one, no env nPassword): moved in hex notation
    L.append(C("other_moved", OTHER, want_onu={"ploam_password": OTHER_HEX, "ploam_password_fmt": "hex"}, logs=(LOG_MOVED,)))
    L.append(C("other_upper_digits", OTHER.upper().replace("0X", "0x"),
               want_onu={"ploam_password": OTHER_HEX, "ploam_password_fmt": "hex"}, logs=(LOG_MOVED,)))
    L.append(C("short_words_padded", SHORT, want_onu={"ploam_password": SHORT_HEX, "ploam_password_fmt": "hex"},
               logs=(LOG_MOVED,)))
    # ---- another password the boot did NOT use: the env's came first / the configured one came first — deleted, not moved
    L.append(C("other_env_first", OTHER, env=DEFAULT, absent_logs=(LOG_MOVED,)))
    L.append(C("other_cfg_first", OTHER, onu={"ploam_password": "CFGPLOAM01"}, absent_logs=(LOG_MOVED,)))
    # ---- not a password the boot's `onu gtccs` took (not exactly ten 0xH / 0xHH words): deleted, one line
    L.append(C("nine_words", " ".join(OTHER.split()[:9]), logs=(LOG_BAD,)))
    L.append(C("eleven_words", OTHER + " 0x31", logs=(LOG_BAD,)))
    L.append(C("text_value", "QXCANARY77", logs=(LOG_BAD,)))
    L.append(C("three_digit_word", "0x301 " + " ".join(DEFAULT.split()[1:]), logs=(LOG_BAD,)))
    # an EMPTY value is no option to libuci (its parser drops it — what every reader saw): nothing to do, nothing logged
    L.append(C("empty_value_is_absent", "", noop=True, absent_logs=(LOG_MOVED, LOG_BAD)))
    # a word a shell would glob: with a file of that name in the working directory it must stay a word (set -f), never a match
    L.append(C("glob_word_literal", "0x5[1] " + " ".join(OTHER.split()[1:]), logs=(LOG_BAD,), files=("0x51",)))
    return L


# ------------------------------------------------------------------------------------------------ the box
def build_box(rootfs, d, say_text):
    for sub in ("lib", "lib/functions", "bin", "sbin", "usr/bin", "usr/sbin", "usr/libexec/omci-ng", "etc/config", "etc/uci-defaults",
                "tmp", "var", "dev"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    open(os.path.join(d, "lib/functions/omng_say.sh"), "w").write(say_text)
    open(os.path.join(d, "dev/null"), "w").close()      # the bind-mount target (run_box): the script's 2>/dev/null
    # W1023: logd's /dev/log (a socket node: the script tests `-S /dev/log`, the logger stub records the line) and the kernel
    # log (a plain file here) — a case with logd=False removes the socket, as at S10 before logd starts
    os.mknod(os.path.join(d, "dev/log"), stat.S_IFSOCK | 0o666)
    open(os.path.join(d, "dev/kmsg"), "w").close()
    for f in os.listdir(os.path.join(rootfs, "lib")):
        p = os.path.join(rootfs, "lib", f)
        if f.startswith(("ld-musl", "libc.so", "libgcc_s", "libuci", "libubox")):
            if os.path.islink(p):
                os.symlink(os.readlink(p), os.path.join(d, "lib", f))
            else:
                shutil.copy2(p, os.path.join(d, "lib", f))
    shutil.copy2(os.path.join(rootfs, "bin/busybox"), os.path.join(d, "bin/busybox"))
    for a in ("sh", "grep", "tr", "cat", "echo", "rm", "chmod"):   # chmod: row 6's root-only mode (W1038; the image has /bin/chmod)
        os.symlink("busybox", os.path.join(d, "bin", a))
    shutil.copy2(os.path.join(rootfs, "sbin/uci"), os.path.join(d, "sbin/uci"))
    with open(os.path.join(d, "usr/bin/logger"), "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> /tmp/logger.out\n")
    # uboot-envtools' fw_printenv: `-n NAME` prints the value, exit 1 when the env holds none (the case's env in /tmp/env.NAME)
    with open(os.path.join(d, "usr/sbin/fw_printenv"), "w") as f:
        f.write("#!/bin/sh\n[ \"$1\" = -n ] || exit 2\n[ -f \"/tmp/env.$2\" ] || { echo \"## Error: \\\"$2\\\" not defined\" >&2; "
                "exit 1; }\ncat \"/tmp/env.$2\"\n")
    for p in ("usr/bin/logger", "usr/sbin/fw_printenv"):
        os.chmod(os.path.join(d, p), 0o755)


def run_box(d, script, timeout=120):
    env = dict(os.environ, QEMU_CPU="34Kf", PATH="/usr/sbin:/usr/bin:/sbin:/bin")
    env.pop("QEMU_STRACE", None)
    return image_box.run_root(d, ["/bin/busybox", "sh", "-c", "cd / && sh " + script], kill_after=timeout, env=env, netns=False,
                              raise_timeout=True)


def parse_uci(text):
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^config (\S+)(?: '([^']*)')?", line)
        if m:
            cur = out.setdefault(m.group(2) or "", {})
            continue
        m = re.match(r"^\s+option (\S+) '((?:[^']|'\\'')*)'", line)
        if m and cur is not None:
            cur[m.group(1)] = m.group(2).replace("'\\''", "'")
    return out


def one(a, case, script_text, tag="", say_text=None):
    d = tempfile.mkdtemp(prefix="gcm.", dir=a.work)
    try:
        build_box(a.rootfs, d, a.say_text if say_text is None else say_text)
        sp = os.path.join(d, "usr/libexec/omci-ng/gpon_config_migrate")
        open(sp, "w").write(script_text)
        os.chmod(sp, 0o755)
        st = os.path.join(d, "etc/uci-defaults/96_gpon_config_migrate")
        shutil.copy2(a.stub, st)
        os.chmod(st, 0o755)
        if case["env"] is not None:
            open(os.path.join(d, "tmp/env.nPassword"), "w").write(case["env"] + "\n")
        for f in case["files"]:
            open(os.path.join(d, f), "w").close()
        gp = os.path.join(d, "etc/config/gpon")
        open(gp, "w").write(gpon_text(case["npw"], case["onu"], case["ploam_section"]))
        os.chmod(gp, 0o644)                                   # W1038: as shipped / as an older image left it
        before = open(gp, "rb").read()
        r1 = run_box(d, "/etc/uci-defaults/96_gpon_config_migrate")
        after1 = open(gp, "rb").read()
        mode1 = os.stat(gp).st_mode & 0o777
        lp = os.path.join(d, "tmp/logger.out")
        log1 = open(lp).read() if os.path.exists(lp) else ""
        r2 = run_box(d, "/etc/uci-defaults/96_gpon_config_migrate")
        after2 = open(gp, "rb").read()
        n = case["name"] + tag
        out = []
        check(out, "%s X exit" % n, r1.returncode == 0 and r2.returncode == 0,
              "rc %d/%d %s" % (r1.returncode, r2.returncode, (r1.stderr + r2.stderr)[-300:]))
        u = parse_uci(after1.decode("utf-8", "replace"))
        if case["ploam_section"]:
            want_ploam = dict(PLOAM, nPassword=case["npw"]) if case["noop"] and case["npw"] is not None else PLOAM
            check(out, "%s R gpon.ploam" % n, u.get("ploam") == want_ploam, "got %s want %s" % (u.get("ploam"), want_ploam))
        want_onu = dict({"mib_file": "data_1g_8q_us1280_ds512.ini"}, **case["onu"])
        if case["want_onu"]:
            want_onu.update(case["want_onu"])
        check(out, "%s R gpon.onu" % n, u.get("onu") == want_onu, "got %s want %s" % (u.get("onu"), want_onu))
        if case["noop"]:
            check(out, "%s N untouched" % n, after1 == before, "a no-op case changed the file")
        check(out, "%s I idempotent" % n, after2 == after1, "the second run changed the file")
        check(out, "%s M root-only" % n, mode1 == 0o600, "/etc/config/gpon mode %s after the run (want 0600, W1038)" % oct(mode1))
        for phrase in case["logs"]:
            check(out, "%s L log %r" % (n, phrase[:40]), phrase in log1, log1[-300:])
        for phrase in case["absent_logs"]:
            check(out, "%s L no %r" % (n, phrase[:40]), phrase not in log1, log1[-300:])
        leaked = [v for v in (OTHER, OTHER_HEX, SHORT_HEX, "QXCANARY77", "CFGPLOAM01", " ".join(OTHER.split()[:3]))
                  if v.lower() in log1.lower()]
        check(out, "%s L no value logged" % n, not leaked, "the log holds a password value")
        if a.verbose:
            out.append("  %-26s %s  %s" % (n, "FAIL" if out else "ok", log1.strip().replace("\n", " | ")[:200]))
        return out
    finally:
        if not a.keep:
            shutil.rmtree(d, ignore_errors=True)


# (label, needle, replacement) — each must make at least one case fail
MUTANTS = [
    ("the option never deleted", "uci -q delete gpon.ploam.nPassword", "true"),
    ("never committed", "uci -q commit gpon", "true"),
    ("the gpon file left world-readable (W1038)", "\t[ -f /etc/config/gpon ] && chmod 600 /etc/config/gpon\n", ""),
    ("the default moved too", "elif [ \"$hex\" != \"30303030303030303030\" ]; then", "elif true; then"),
    ("moved over the env's", "if [ -z \"$cur\" ] && [ -z \"$env\" ]; then", "if [ -z \"$cur\" ]; then"),
    ("moved over the configured one", "if [ -z \"$cur\" ] && [ -z \"$env\" ]; then", "if [ -z \"$env\" ]; then"),
    ("no hex notation", "\t\tuci -q set gpon.onu.ploam_password_fmt=hex\n", ""),
    ("a short word not padded", "0[xX][0-9a-fA-F]) hex=\"${hex}0${w#??}\" ;;", "0[xX][0-9a-fA-F]) hex=\"${hex}${w#??}\" ;;"),
    ("any word count", "[ \"$n\" -eq 10 ] || form=0", ":"),
    ("a bad word accepted", "\t\t*) form=0 ;;", "\t\t*) : ;;"),
    ("globbing on", "set -f   ", ":   "),
    ("upper case kept", "hex=$(echo \"$hex\" | tr 'A-F' 'a-f')", ":"),
    ("a value logged", "to gpon.onu.ploam_password.\"", "to gpon.onu.ploam_password. $hex\""),
    ("the bad form silent", "\tomng_say config_onu \"The old option gpon.ploam.nPassword held no PLOAM password",
     "\t: \"The old option gpon.ploam.nPassword held no PLOAM password"),
]


# ------------------------------------------------------------------------------------------------ W927 (TASKS #657 D3)
# THE SPEC of the renames: <config> <section> <old> <new>, each new name the parameter the option becomes in a 7.5.1 driver verb,
# from mod_onu.ko's own CLI help (`strings -a port_scoping/oracle_751/ko/mod_onu.ko`): gtc_cfg_set (gtccs) "rogue_msg_id_upstream_
# reset … rogue_msg_enable, ploam_timeout_1, ploam_timeout_2"; gtc_init (gtci) "dlos_enable … laser_en_start_ext"; psm_cfg_set
# (psmcs) "enum psm mode"; gpe_init (gpei) "num_pe" (uni_port_enable0..3 feed its ictrll[i] AND octrll[i]: no one 7.5.1 name);
# gpe_tod_nmea_cfg_set (gpetncs) "format, time_offset"; lan_synce_cfg_set (lanscs) "synce_mode, sgmii_squelch_enable"
EXPECTED_RENAMES = [
    ("gpon", "ploam", "nT01", "ploam_timeout_1"), ("gpon", "ploam", "nT02", "ploam_timeout_2"),
    ("gpon", "ploam", "nRogueMsgIdUpstreamReset", "rogue_msg_id_upstream_reset"),
    ("gpon", "ploam", "nRogueMsgRepeatUpstreamReset", "rogue_msg_repeat_upstream_reset"),
    ("gpon", "ploam", "nRogueMsgIdDeviceReset", "rogue_msg_id_device_reset"),
    ("gpon", "ploam", "nRogueMsgRepeatDeviceReset", "rogue_msg_repeat_device_reset"),
    ("gpon", "ploam", "nRogueEnable", "rogue_msg_enable"),
    ("gpon", "gtc", "bDlosEnable", "dlos_enable"), ("gpon", "gtc", "bDlosInversion", "dlos_inversion"),
    ("gpon", "gtc", "nDlosWindowSize", "dlos_window_size"), ("gpon", "gtc", "nDlosTriggerThreshold", "dlos_trigger_threshold"),
    ("gpon", "gtc", "nLaserGap", "laser_gap"), ("gpon", "gtc", "nLaserOffset", "laser_offset"),
    ("gpon", "gtc", "nLaserEnEndExt", "laser_en_end_ext"), ("gpon", "gtc", "nLaserEnStartExt", "laser_en_start_ext"),
    ("gpon", "gtc", "ePower", "psm_mode"),
    ("gpon", "ethernet", "bUNI_PortEnable0", "uni_port_enable0"), ("gpon", "ethernet", "bUNI_PortEnable1", "uni_port_enable1"),
    ("gpon", "ethernet", "bUNI_PortEnable2", "uni_port_enable2"), ("gpon", "ethernet", "bUNI_PortEnable3", "uni_port_enable3"),
    ("gpon", "gpe", "nPeNumber", "num_pe"),
    ("nmea", "message", "nmea_format", "format"),
    ("synce", "ethernet", "nSyncE_Mode", "synce_mode"), ("synce", "ethernet", "bSyncE_SGMII_Squelch", "sgmii_squelch_enable"),
]
# never renamed (W887 §4.2, DESIGN_657 §2): a U-Boot env name (U-Boot itself, a stock image in the other slot, the host's
# EEPROM commands read them), a goi key (the calibration travels inside the env variable goi_config), gpon.onu.nSerial
ENV_NAMES = {"nSerial", "nPassword", "omci_loid", "omci_lpwd", "sfp_a2_info", "sfp_a0_low_128", "goi_config", "goi_calibrated",
             "gSerial", "olt_type", "mib_file", "omci_iop_mask", "sgmii_mode", "ploam_emergency_stop_state", "nDyingGaspEnable",
             "bertEnable", "gDtiaGentEnable", "is1PPS_mode", "isTod_init", "tx_fault_pin", "preboot", "image0_version",
             "image1_version", "nOntVersion", "nOmcidVersion", "pp_reset", "ethaddr", "ipaddr", "netmask", "gatewayip",
             "serverip", "asc0"}
RETIRED_GPON = ["gtc.nDyingGaspEnable", "gtc.nDyingGaspHyst", "gtc.nDyingGaspMsg", "onu.omci_status", "onu.dual_vlan",
                "onu.vlan_mapper_map", "onu.dual_vlan_mapper_list", "onu.tai_utc_offset", "onu.hook_debug"]
# W1036 (R2 #7 — not a defect): the options TASKS #672 retired (iopmask, igmp_version, the recipes' and the rules' switches) and
# the rules engine's /etc/config/omci_rules are NOT this table's: the user, 2026-10-29 — no migration code during testing, a
# stale option is inert (DEVIATIONS §G "Dead options removed …", its #672 clause). t_r660_shipped pins it on r660's shipped files
R660 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "r660_config", "etc", "config")
RETIRED_EEPROM = ["vendor_name", "vendor_partno", "vendor_rev", "vendor_oui", "serial_no", "datecode", "addr_eeprom_0",
                  "addr_eeprom_1"]
CONFIGS = ("gpon", "nmea", "synce", "sfp_eeprom")
LOG_RENAMED = "Settings renamed to the names the GPON driver uses:"
LOG_OLTDBG = "olt_remote_debug '1' removed: an OLT's remote-debug command (ME 158) is never run now"
SHOW_SH = "".join("echo '@@ %s'; uci -q show %s; " % (c, c) for c in CONFIGS)


def script_renames(text):
    """the script's RENAMES='…' block -> [(config, section, old, new)]"""
    m = re.search(r"^RENAMES='\n(.*?)^'$", text, re.M | re.S)
    if not m:
        raise Broken("migrate_test: BROKEN PROBE: no RENAMES='…' block in the script")
    return [tuple(l.split()) for l in m.group(1).splitlines() if l.strip()]


def check_table_static(text):
    """T: the script's table is the spec, and never names an env name, a goi key or nSerial"""
    out = []
    rows = script_renames(text)
    check(out, "T RENAMES == EXPECTED_RENAMES", rows == EXPECTED_RENAMES,
          "missing %s / extra %s" % (sorted(set(EXPECTED_RENAMES) - set(rows)), sorted(set(rows) - set(EXPECTED_RENAMES))))
    for r in rows:
        check(out, "T %s.%s.%s: four words" % r[:3] if len(r) == 4 else "T row %r" % (r,), len(r) == 4)
        if len(r) != 4:
            continue
        c, s, o, n = r
        check(out, "T %s.%s.%s: not an env name / goi key / nSerial" % (c, s, o),
              o not in ENV_NAMES and n not in ENV_NAMES and c not in ("goi_config", "goi_defaults") and s != "goi")
    return out


def uq(raw):
    """a uci show value 'x' (single option) -> x; None stays None"""
    if raw is None:
        return None
    m = re.fullmatch(r"'((?:[^']|'\\'')*)'", raw)
    return m.group(1).replace("'\\''", "'") if m else raw


def parse_show(text):
    """the box's SHOW_SH output -> {config: {key: raw value}} (a config uci cannot read: {})"""
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^@@ (\S+)$", line)
        if m:
            cur = out.setdefault(m.group(1), {})
            continue
        if cur is not None and "=" in line:
            k, v = line.split("=", 1)
            cur[k] = v
    return out


def pending(d):
    """the uci deltas left in the box's savedir (/tmp/.uci): names of the configs with an uncommitted change"""
    p = os.path.join(d, "tmp/.uci")
    return sorted(n for n in os.listdir(p) if os.path.getsize(os.path.join(p, n))) if os.path.isdir(p) else []


def show_box(d):
    """the box's configuration FILES through uci (`uci show`): a delta left in /tmp/.uci is moved aside while it reads, so an
    uncommitted change is not mistaken for a written one"""
    with open(os.path.join(d, "show.sh"), "w") as f:
        f.write(SHOW_SH + "exit 0\n")
    sv, aside = os.path.join(d, "tmp/.uci"), os.path.join(d, "tmp/.uci.aside")
    moved = os.path.isdir(sv)
    if moved:
        os.rename(sv, aside)
    try:
        p = run_box(d, "/show.sh")
    finally:
        if moved:
            os.rename(aside, sv)
    if p.returncode != 0 or "@@ gpon" not in p.stdout:
        raise Broken("migrate_test: BROKEN PROBE: uci show in the box failed (rc %d, %r)" % (p.returncode, p.stderr[-200:]))
    return parse_show(p.stdout)


def T(name, configs, edits=None, logs=(), absent_logs=(), noop=False, env=None, logd=True, kept_files=()):
    """a table case: configs {name: file text}; edits = the EXPECTED change of the uci view, by hand — {key: raw value} sets
    (None deletes), plus "@ren": [(config, section, old, new)] moves (the value under the new name). logd False (W1023): no
    /dev/log socket — the uci-defaults run at S10, before logd (S12): the log lines must reach the KERNEL log instead.
    kept_files: files under /etc/config the run must leave byte-identical (W1036: omci_rules)"""
    return dict(kind="table", name=name, configs=configs, edits=edits or {}, logs=logs, absent_logs=absent_logs, noop=noop,
                env=env, logd=logd, kept_files=kept_files)


def apply_edits(view, edits):
    exp = {c: dict(v) for c, v in view.items()}
    for c, s, o, n in edits.get("@ren", ()):
        ko, kn = "%s.%s.%s" % (c, s, o), "%s.%s.%s" % (c, s, n)
        if ko in exp.get(c, {}):
            exp[c][kn] = exp[c].pop(ko)
    for k, v in edits.items():
        if k.startswith("@"):
            continue
        c = k.split(".", 1)[0]
        if v is None:
            exp.setdefault(c, {}).pop(k, None)
        else:
            exp.setdefault(c, {})[k] = v
    return exp


# the shipped files before W927 (gpon-stack-config's, comments dropped; nmea / synce in stock2's own quoting and comments)
PRE_GPON = """config gpon 'ploam'
\toption nT01 '11000'
\toption nT02 '100'
\toption nRogueMsgIdUpstreamReset '255'
\toption nRogueMsgRepeatUpstreamReset '3'
\toption nRogueMsgIdDeviceReset '255'
\toption nRogueMsgRepeatDeviceReset '3'
\toption nRogueEnable '0'

config gpon 'gtc'
\toption bDlosEnable '0'
\toption bDlosInversion '0'
\toption nDlosWindowSize '0'
\toption nDlosTriggerThreshold '0'
\toption ePower '0'
\toption nLaserGap '0'
\toption nLaserOffset '0'
\toption nLaserEnEndExt '0'
\toption nLaserEnStartExt '0'

config gpon 'ethernet'
\toption bUNI_PortEnable0 '1'
\toption bUNI_PortEnable1 '1'
\toption bUNI_PortEnable2 '1'
\toption bUNI_PortEnable3 '1'

config gpon 'gpe'
\toption nPeNumber '6'

config gpon 'onu'
\toption iopmask '1'
\toption igmp_version '3'
\toption disable_rx_los_status '1'
\toption o1_watchdog '0'
\toption lan_watchdog '0'
\toption lan_policer '0'
\toption olt_fw_download 'pretend'

config gpon 'goi'
"""
PRE_NMEA = ("config 'nmea' 'message'\n\toption 'nmea_format'\t'1'\t# 0:NMEA_GPZDA 1:NMEA_GPZDG\n"
            "\toption 'time_offset'\t'19'\t# ignored when using NMEA_GPZDG\n")
PRE_SYNCE = "config 'synce' 'ethernet'\n\toption 'nSyncE_Mode' '1'\t# 0: Dis  1: En\n\toption 'bSyncE_SGMII_Squelch' '0'\n"
PRE_EEPROM = "config 'sfp_eeprom' 'default'\n\toption 'eeprom' '1'\n"


def post_d3(text):
    """a file with the new names (what an image after W927 ships): every option line renamed, quoting kept"""
    for c, s, o, n in EXPECTED_RENAMES:
        text = re.sub(r"(\toption '?)%s('?\s)" % re.escape(o), r"\g<1>%s\g<2>" % n, text)
    return text


def table_cases():
    L = []
    ALL = {"@ren": EXPECTED_RENAMES}
    shipped = {"gpon": PRE_GPON, "nmea": PRE_NMEA, "synce": PRE_SYNCE, "sfp_eeprom": PRE_EEPROM}
    # ---- the shipped files before W927: every row renamed, every value kept, one log line
    L.append(T("t_shipped_pre_d3", shipped, ALL, logs=(LOG_RENAMED,)))
    # ---- W1023 (W1020 O2): the upgrade's first boot runs the table at S10, before logd: the line goes to the kernel log
    L.append(T("t_before_logd", shipped, ALL, logs=(LOG_RENAMED,), logd=False))
    # ---- a DISTINCT value per option: a table that maps one old name onto another's new name shows here
    dist = PRE_GPON
    for i, (c, s, o, n) in enumerate(r for r in EXPECTED_RENAMES if r[0] == "gpon"):
        dist = re.sub(r"(\toption %s ')[^']*'" % o, r"\g<1>%d'" % (101 + i), dist)
    L.append(T("t_distinct_values", {"gpon": dist, "nmea": PRE_NMEA.replace("'1'", "'7'"),
                                     "synce": PRE_SYNCE.replace("'1'", "'2'").replace("'0'", "'5'")}, ALL, logs=(LOG_RENAMED,)))
    # ---- the files after W927 (new names): nothing to do, the files byte-identical, no log line
    L.append(T("t_already_new", {k: post_d3(v) for k, v in shipped.items()}, noop=True, absent_logs=(LOG_RENAMED,)))
    # ---- both names set: the new name's value stays the one in force, the old option goes
    both = PRE_GPON.replace("\toption nT01 '11000'\n", "\toption nT01 '11000'\n\toption ploam_timeout_1 '22000'\n")
    L.append(T("t_both_names", {"gpon": both, "synce": PRE_SYNCE + "\toption synce_mode '0'\n"},
               dict(ALL, **{"gpon.ploam.nT01": None, "gpon.ploam.ploam_timeout_1": "'22000'", "synce.ethernet.nSyncE_Mode": None,
                            "synce.ethernet.synce_mode": "'0'"}), logs=(LOG_RENAMED,)))
    # ---- an unknown option, an unknown section and an ANONYMOUS gpon section with an old name: untouched (the readers read
    #      named sections only)
    unk = PRE_GPON.replace("config gpon 'gpe'\n", "config gpon 'gpe'\n\toption zz_unknown 'keep me'\n") + \
        "\nconfig gpon 'zz_section'\n\toption nT01 '5'\n\nconfig gpon\n\toption nT01 '6'\n\toption nPeNumber '4'\n"
    L.append(T("t_unknown_kept", {"gpon": unk}, ALL, logs=(LOG_RENAMED,)))
    # ---- no nmea / synce / sfp_eeprom file (a unit whose package never installed them): gpon alone
    L.append(T("t_gpon_only", {"gpon": PRE_GPON}, ALL, logs=(LOG_RENAMED,)))
    # ---- a value with a space, a quote and shell characters: the same bytes under the new name
    odd = PRE_GPON.replace("\toption nT01 '11000'\n", "\toption nT01 '11 000 it'\\''s $x *'\n")
    L.append(T("t_value_bytes", {"gpon": odd}, ALL, logs=(LOG_RENAMED,)))
    # ---- some old names only
    part = "config gpon 'ploam'\n\toption nT01 '9000'\n\toption ploam_timeout_2 '100'\n\nconfig gpon 'gtc'\n\toption laser_gap '0'\n"
    L.append(T("t_partial", {"gpon": part, "nmea": PRE_NMEA}, ALL, logs=(LOG_RENAMED,)))
    # ---- an EMPTY old value is no option to libuci (its parser drops it): nothing to rename, nothing written
    L.append(T("t_empty_old_value", {"gpon": "config gpon 'ploam'\n\toption nT01 ''\n\toption ploam_timeout_2 '100'\n"}, noop=True,
               absent_logs=(LOG_RENAMED,)))
    # ---- six packet engines (TASKS #540): the vendor's '4' moves to '6' under the new name; any other value stays
    L.append(T("t_six_pe_4", {"gpon": PRE_GPON.replace("nPeNumber '6'", "nPeNumber '4'")}, dict(ALL, **{"gpon.gpe.num_pe": "'6'"}),
               logs=(LOG_RENAMED,)))
    L.append(T("t_six_pe_5", {"gpon": PRE_GPON.replace("nPeNumber '6'", "nPeNumber '5'")}, ALL, logs=(LOG_RENAMED,)))
    L.append(T("t_six_pe_new_4", {"gpon": post_d3(PRE_GPON).replace("num_pe '6'", "num_pe '4'")}, {"gpon.gpe.num_pe": "'6'"},
               absent_logs=(LOG_RENAMED,)))
    # ---- W922's move into a file WITHOUT the onu section (a Zyxel / OEM file: the vendor corpus found it — `uci set` of an
    #      option fails without its section, and the password the boot used was deleted, not moved)
    L.append(T("t_npw_no_onu_section", {"gpon": "config 'gpon' 'ploam'\n\toption 'nPassword' '%s'\n" % OTHER},
               {"gpon.ploam.nPassword": None, "gpon.onu": "gpon", "gpon.onu.ploam_password": "'%s'" % OTHER_HEX,
                "gpon.onu.ploam_password_fmt": "'hex'"}, logs=(LOG_MOVED,)))
    # ---- the options nothing reads (TASKS #620): deleted; a log level the switch had disabled goes with the switch
    ret = post_d3(PRE_GPON).replace("config gpon 'onu'\n", "config gpon 'onu'\n" + "".join(
        "\toption %s 'x'\n" % k.split(".")[1] for k in RETIRED_GPON if k.startswith("onu.")) +
        "\toption mod_omci_log_level '0'\n\toption omci_log_level '2'\n").replace(
        "config gpon 'gtc'\n", "config gpon 'gtc'\n\toption nDyingGaspEnable '1'\n\toption nDyingGaspHyst '3'\n"
        "\toption nDyingGaspMsg '3'\n")
    eep = PRE_EEPROM + "".join("\toption %s 'x'\n" % o for o in RETIRED_EEPROM) + "\toption a0_vendor_name 'KEEP'\n"
    gone = {"gpon." + k: None for k in RETIRED_GPON}
    gone.update({"sfp_eeprom.default." + o: None for o in RETIRED_EEPROM})
    gone.update({"gpon.onu.mod_omci_log_level": None, "gpon.onu.omci_log_level": None})
    L.append(T("t_retired", {"gpon": ret, "sfp_eeprom": eep}, gone, absent_logs=(LOG_RENAMED,)))
    # ---- the OMCI log level: 5..7 -> 0 (the old scale's "everything"); a switch '1' goes, its level stays; 0..4 kept
    lv = post_d3(PRE_GPON).replace("config gpon 'onu'\n", "config gpon 'onu'\n\toption mod_omci_log_level '1'\n"
                                   "\toption omci_log_level '6'\n")
    L.append(T("t_loglevel_switch_on", {"gpon": lv}, {"gpon.onu.mod_omci_log_level": None, "gpon.onu.omci_log_level": "'0'"}))
    L.append(T("t_loglevel_7", {"gpon": post_d3(PRE_GPON).replace("config gpon 'onu'\n", "config gpon 'onu'\n"
                                                                  "\toption omci_log_level '7'\n")},
               {"gpon.onu.omci_log_level": "'0'"}))
    L.append(T("t_loglevel_3", {"gpon": post_d3(PRE_GPON).replace("config gpon 'onu'\n", "config gpon 'onu'\n"
                                                                  "\toption omci_log_level '3'\n")}, noop=True))
    # ---- olt_remote_debug (TASKS #622): deleted; '1' says so in the log
    for v, logs, absent in (("1", (LOG_OLTDBG,), ()), ("0", (), (LOG_OLTDBG,))):
        L.append(T("t_olt_remote_debug_%s" % v, {"gpon": post_d3(PRE_GPON).replace(
            "config gpon 'onu'\n", "config gpon 'onu'\n\toption olt_remote_debug '%s'\n" % v)},
            {"gpon.onu.olt_remote_debug": None}, logs=logs, absent_logs=absent))
    # ---- W1036: THE shipped configuration of r660 (the 2026-10-23 tester release; fixtures/r660_config, package defaults):
    #      renamed, the vendor-default nPassword deleted — and its #672-retired options (iopmask, igmp_version) and its
    #      omci_rules file KEPT as they are (the user's 2026-10-29 rule: no migration code during testing)
    r660 = {c: open(os.path.join(R660, c), "rb").read() for c in ("gpon", "nmea", "synce", "sfp_eeprom", "omci_rules")}
    L.append(T("t_r660_shipped", r660, dict(ALL, **{"gpon.ploam.nPassword": None}), logs=(LOG_RENAMED,),
               kept_files=("omci_rules",)))
    return L


def one_table(a, case, script_text, tag="", say_text=None):
    d = tempfile.mkdtemp(prefix="gcm.", dir=a.work)
    try:
        build_box(a.rootfs, d, a.say_text if say_text is None else say_text)
        sp = os.path.join(d, "usr/libexec/omci-ng/gpon_config_migrate")
        open(sp, "w").write(script_text)
        os.chmod(sp, 0o755)
        st = os.path.join(d, "etc/uci-defaults/96_gpon_config_migrate")
        shutil.copy2(a.stub, st)
        os.chmod(st, 0o755)
        if case.get("env") is not None:
            open(os.path.join(d, "tmp/env.nPassword"), "w").write(case["env"] + "\n")
        for c, text in case["configs"].items():       # a corpus file byte for byte
            with open(os.path.join(d, "etc/config", c), "wb" if isinstance(text, bytes) else "w") as fh:
                fh.write(text)
        if not case.get("logd", True):
            os.unlink(os.path.join(d, "dev/log"))

        def files():
            return {c: open(os.path.join(d, "etc/config", c), "rb").read() for c in CONFIGS
                    if os.path.exists(os.path.join(d, "etc/config", c))}
        before_f = files()
        before = show_box(d)
        # the two callers: a table case through the uci-defaults stub, a corpus entry (a backup's file) as `omng unit_env
        # restore` runs it — the table's own path, no stub
        caller = ("/etc/uci-defaults/96_gpon_config_migrate" if case["kind"] == "table"
                  else "/usr/libexec/omci-ng/gpon_config_migrate")
        r1 = run_box(d, caller)
        after1_f = files()
        lp = os.path.join(d, "tmp/logger.out")
        log1 = open(lp).read() if os.path.exists(lp) else ""
        kmsg1 = open(os.path.join(d, "dev/kmsg")).read()
        if not case.get("logd", True):
            # W1023: no logd yet — every line in the kernel log as "<13>TAG: TEXT" (user.notice), none handed to logger
            bad = [l for l in kmsg1.splitlines() if not re.match(r"<13>(config_onu|gpon): \S", l)]
            if log1 or bad or not kmsg1:
                return ["FAIL %s%s L before logd: logger %r, kernel log %r" % (case["name"], tag, log1[-200:], kmsg1[-200:])]
            log1 = kmsg1
        elif kmsg1:
            return ["FAIL %s%s L logd up: a line went to the kernel log too: %r" % (case["name"], tag, kmsg1[-200:])]
        after = show_box(d)
        r2 = run_box(d, caller)
        after2_f = files()
        n = case["name"] + tag
        out = []
        check(out, "%s X exit" % n, r1.returncode == 0 and r2.returncode == 0,
              "rc %d/%d %s" % (r1.returncode, r2.returncode, (r1.stderr + r2.stderr)[-300:]))
        check(out, "%s I idempotent" % n, after2_f == after1_f, "the second run changed a file")
        check(out, "%s C committed" % n, not pending(d), "uncommitted uci changes left: %s" % pending(d))
        if case["kind"] == "table":
            exp = apply_edits(before, case["edits"])
            for c in CONFIGS:
                e, g = exp.get(c, {}), after.get(c, {})
                if e != g:
                    diff = sorted(set(e.items()) ^ set(g.items()))[:6]
                    check(out, "%s R %s" % (n, c), False, "differs (expected ^ got): %s" % diff)
            if case["noop"]:
                check(out, "%s N untouched" % n, after1_f == before_f, "a no-op case changed a file")
            for kf in case.get("kept_files", ()):
                p = os.path.join(d, "etc/config", kf)
                check(out, "%s K /etc/config/%s kept" % (n, kf), os.path.exists(p) and open(p, "rb").read() ==
                      case["configs"][kf])
            for phrase in case["logs"]:
                check(out, "%s L log %r" % (n, phrase[:40]), phrase in log1, log1[-300:])
            for phrase in case["absent_logs"]:
                check(out, "%s L no %r" % (n, phrase[:40]), phrase not in log1, log1[-300:])
        else:
            for f in corpus_props(before, after):
                check(out, "%s P %s" % (n, f), False)
            if not before.get("gpon"):      # uci cannot read it: no reader can either, so nothing is migrated (P holds)
                out.append("NOTE %s: uci cannot read its gpon file" % n)
        if a.verbose:
            out.append("  %-34s %s  %s" % (n, "FAIL" if out else "ok", log1.strip().replace("\n", " | ")[:200]))
        return out
    finally:
        if not a.keep:
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- the corpus: property checks (an independent model of THE table)
def corpus_props(before, after):
    """the findings of one corpus entry: `after` against the table's model applied to `before` (every key not named here the
    same value; every section kept)"""
    exp = {c: dict(v) for c, v in before.items()}
    g, e = exp.setdefault("gpon", {}), exp.setdefault("sfp_eeprom", {})
    # step 1 (retired; the log level)
    lvl, mod = uq(g.get("gpon.onu.omci_log_level")), uq(g.get("gpon.onu.mod_omci_log_level"))
    if lvl and mod != "1" and "gpon.onu.mod_omci_log_level" in g:
        g.pop("gpon.onu.omci_log_level")
        lvl = ""
    g.pop("gpon.onu.mod_omci_log_level", None)
    if lvl in ("5", "6", "7"):
        g["gpon.onu.omci_log_level"] = "'0'"
    for k in RETIRED_GPON:
        g.pop("gpon." + k, None)
    for o in RETIRED_EEPROM:
        e.pop("sfp_eeprom.default." + o, None)
    # step 2, step 3 (W922's decision; the box holds no env nPassword)
    g.pop("gpon.onu.olt_remote_debug", None)
    npw = g.pop("gpon.ploam.nPassword", None)
    if npw is not None:
        words = (uq(npw) or "").split()
        if len(words) == 10 and all(re.fullmatch(r"0[xX][0-9a-fA-F]{1,2}", w) for w in words):
            hx = "".join(w[2:].rjust(2, "0") for w in words).lower()
            if hx != "30" * 10 and not uq(g.get("gpon.onu.ploam_password")):
                g.setdefault("gpon.onu", "gpon")             # the section made when the file had none
                g["gpon.onu.ploam_password"] = "'%s'" % hx
                g["gpon.onu.ploam_password_fmt"] = "'hex'"
    # step 4 (the renames) and step 5 (six PEs)
    for c, s, o, n in EXPECTED_RENAMES:
        cv = exp.setdefault(c, {})
        ko, kn = "%s.%s.%s" % (c, s, o), "%s.%s.%s" % (c, s, n)
        if ko in cv:
            v = cv.pop(ko)
            cv.setdefault(kn, v)
    if uq(g.get("gpon.gpe.num_pe")) == "4":
        g["gpon.gpe.num_pe"] = "'6'"
    finds = []
    for c in CONFIGS:
        ev, gv = {k: v for k, v in exp.get(c, {}).items()}, after.get(c, {})
        for k in sorted(set(ev) | set(gv)):
            if ev.get(k) != gv.get(k):
                finds.append("%s: expected %s got %s" % (k, ev.get(k), gv.get(k)))
    for c, s, o, n in EXPECTED_RENAMES:
        if "%s.%s.%s" % (c, s, o) in after.get(c, {}):
            finds.append("%s.%s.%s: an old name left" % (c, s, o))
    return finds[:8]


def show_to_uci(lines, cfg):
    """a report's `uci show` lines of one config -> that config's file (sections in order; a scrubbed value -> 'BLANKED'; a
    list -> list lines); anonymous sections (cfg.@type[N]) stay anonymous"""
    secs, order = {}, []
    tok = r"'(?:[^']|'\\'')*'"
    for l in lines:
        m = re.match(r"^%s\.([^.=]+)=(.*)$" % re.escape(cfg), l)
        if m:
            name, typ = m.groups()
            typ = typ if re.fullmatch(r"[A-Za-z0-9_]+", typ) else cfg
            if name not in secs:
                order.append(name)
            secs[name] = (typ, secs.get(name, (None, []))[1])
            continue
        m = re.match(r"^%s\.([^.=]+)\.([A-Za-z0-9_]+)=(.*)$" % re.escape(cfg), l)
        if m:
            sec, opt, val = m.groups()
            if sec not in secs:
                order.append(sec)
                secs[sec] = (cfg, [])
            secs[sec][1].append((opt, val))
    out = []
    for name in order:
        typ, opts = secs[name]
        anon = re.fullmatch(r"@[A-Za-z0-9_]+\[\d+\]", name)
        out.append("config %s%s" % (typ, "" if anon else " '%s'" % name))
        for opt, val in opts:
            if re.fullmatch(tok, val):
                out.append("\toption %s %s" % (opt, val))
            elif re.fullmatch(r"%s(?: %s)+" % (tok, tok), val):
                out += ["\tlist %s %s" % (opt, t) for t in re.findall(tok, val)]
            else:
                out.append("\toption %s 'BLANKED'" % opt)
        out.append("")
    return "\n".join(out) + "\n"


def corpus_testers(root):
    """every BUILD*.scrubbed.txt under root holding a `uci show` of gpon -> corpus cases (gpon + sfp_eeprom)"""
    L = []
    for dp, dns, fns in os.walk(root):
        dns.sort()
        for f in sorted(fns):
            if not re.fullmatch(r"(?:[A-Z]_)?BUILD\.scrubbed\.txt", f):
                continue
            text = open(os.path.join(dp, f), encoding="utf-8", errors="replace").read()
            m = re.search(r"^===== uci show \([^\n]*=====\n(.*?)(?=^===== |\Z)", text, re.M | re.S)
            if not m or not re.search(r"^gpon\.", m.group(1), re.M):
                continue
            lines = m.group(1).splitlines()
            cfgs = {"gpon": show_to_uci(lines, "gpon")}
            if any(l.startswith("sfp_eeprom.") for l in lines):
                cfgs["sfp_eeprom"] = show_to_uci(lines, "sfp_eeprom")
            L.append(dict(kind="corpus", name="tester:" + os.path.relpath(os.path.join(dp, f), root), configs=cfgs))
    return L


def corpus_configs(root):
    """every directory under root holding etc/config/gpon (a shipped tree, a vendor image) -> one corpus case: its gpon, nmea,
    synce and sfp_eeprom files byte for byte"""
    L = []
    for dp, dns, fns in os.walk(root):
        dns.sort()
        if os.path.basename(dp) == "config" and "gpon" in fns and os.path.basename(os.path.dirname(dp)) == "etc":
            cfgs = {}
            for c in CONFIGS:
                p = os.path.join(dp, c)
                if os.path.isfile(p) and not os.path.islink(p):
                    cfgs[c] = open(p, "rb").read()
            L.append(dict(kind="corpus", name="config:" + os.path.relpath(os.path.dirname(dp), root), configs=cfgs))
    return L


# W927: the table's other rows — each must make at least one TABLE case fail (the static T check is not run for mutants)
MUTANTS += [
    ("W927 rename never applied", 'uci -q rename "$cfg.$sec.$old=$new"', "true"),
    ("W927 the old name wins over the new", 'uci -q delete "$cfg.$sec.$old"\n',
     'uci -q delete "$cfg.$sec.$new"; uci -q rename "$cfg.$sec.$old=$new"\n'),
    ("W927 a row dropped", "gpon gpe nPeNumber num_pe\n", ""),
    ("W927 two rows crossed", "gpon gtc nLaserGap laser_gap\ngpon gtc nLaserOffset laser_offset\n",
     "gpon gtc nLaserGap laser_offset\ngpon gtc nLaserOffset laser_gap\n"),
    ("W927 nmea never committed", "uci -q commit nmea", "true"),
    ("W927 synce never committed", "uci -q commit synce", "true"),
    ("W927 sfp_eeprom never committed", "uci -q commit sfp_eeprom", "true"),
    ("W927 nothing marked changed", 'case "$CHANGED" in *" $1 "*) ;; *) CHANGED="$CHANGED$1 " ;; esac', ":"),
    ("W927 no rename log", 'omng_say config_onu "Settings renamed to the names the GPON driver uses:$done_list."', ":"),
    ("W927 six PEs read the old name", '[ "$(uci -q get gpon.gpe.num_pe)" = "4" ]', '[ "$(uci -q get gpon.gpe.nPeNumber)" = "4" ]'),
    ("W927 six PEs move any value", '[ "$(uci -q get gpon.gpe.num_pe)" = "4" ] || return 0', "has gpon.gpe.num_pe || return 0"),
    ("W927 six PEs before the renames", "renames\nsix_pe\n", "six_pe\nrenames\n"),
    ("W927 log level 5..7 kept", "5|6|7) uci -q set gpon.onu.omci_log_level='0' && changed gpon ;;", "5|6|7) : ;;"),
    ("W927 a disabled log level kept", "uci -q delete gpon.onu.omci_log_level && changed gpon", "true"),
    ("W927 dead gpon options kept", 'uci -q delete "gpon.$o" && changed gpon', "true"),
    ("W927 dead sfp_eeprom options kept", 'uci -q delete "sfp_eeprom.default.$o" && changed sfp_eeprom', "true"),
    ("W927 olt_remote_debug kept", "uci -q delete gpon.onu.olt_remote_debug", "true"),
    ("W927 olt_remote_debug silent", 'omng_say gpon "olt_remote_debug', ': "olt_remote_debug'),
    ("W927 no onu section made for the move", "uci -q get gpon.onu >/dev/null || uci -q set gpon.onu=gpon", ":"),
    ("W1025 the helper not sourced (every log line lost)", ". /lib/functions/omng_say.sh\n", "omng_say() { :; }\n"),
]
# W1023 / W1025: the log helper's rule as THIS script meets it (needles of src/common/files/omng_say.sh)
SAY_MUTANTS = [
    ("W1023 logger before logd (the line lost at S10)", '\tif [ -S "$IPKG_INSTROOT/dev/log" ]; then', "\tif true; then"),
    ("W1023 the kernel log always (a second copy once logd runs)", '\tif [ -S "$IPKG_INSTROOT/dev/log" ]; then', "\tif false; then"),
    ("W1025 the kernel log at another priority", "local pri=13 sev=notice", "local pri=5 sev=notice"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rootfs", required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--stub", required=True)
    ap.add_argument("--say", required=True, help="the shared log helper (src/common/files/omng_say.sh)")
    ap.add_argument("--work", required=True)
    ap.add_argument("--mutants", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("--corpus-testers", help="W927: tester reports (their BUILD*.scrubbed.txt `uci show`)")
    ap.add_argument("--corpus-configs", action="append", default=[], help="W927: trees holding etc/config/gpon (repeatable)")
    a = ap.parse_args()
    try:
        for f in ("bin/busybox", "sbin/uci", "lib/libc.so"):
            if not os.path.exists(os.path.join(a.rootfs, f)):
                raise Broken("migrate_test: BROKEN PROBE: no %s in %s" % (f, a.rootfs))
        for f in (a.script, a.stub, a.say):
            if not os.path.isfile(f):
                raise Broken("migrate_test: BROKEN PROBE: no %s" % f)
        try:
            image_box.precheck()
        except image_box.BoxBroken as e:
            raise Broken("migrate_test: BROKEN PROBE: the image box: %s" % e)
        os.makedirs(a.work, exist_ok=True)
        a.work = os.path.abspath(a.work)
        text = open(a.script).read()
        a.say_text = open(a.say).read()
        cs = [c for c in cases() + table_cases() if not a.only or re.search(a.only, c["name"])]
        if not cs:
            raise Broken("migrate_test: BROKEN PROBE: zero cases")
        corpus = []
        if a.corpus_testers:
            got = corpus_testers(a.corpus_testers)
            if not got:
                raise Broken("migrate_test: BROKEN PROBE: no tester `uci show` of gpon under %s" % a.corpus_testers)
            corpus += got
        for root in a.corpus_configs:
            got = corpus_configs(root)
            if not got:
                raise Broken("migrate_test: BROKEN PROBE: no etc/config/gpon under %s" % root)
            corpus += got
        corpus = [c for c in corpus if not a.only or re.search(a.only, c["name"])]
        # the instrument first: the box runs the image's uci and the fw_printenv stub at all
        d = tempfile.mkdtemp(prefix="gcm.", dir=a.work)
        build_box(a.rootfs, d, a.say_text)
        open(os.path.join(d, "etc/config/gpon"), "w").write(gpon_text(DEFAULT))
        open(os.path.join(d, "tmp/env.nPassword"), "w").write("probe\n")
        open(os.path.join(d, "probe.sh"), "w").write("uci -q get gpon.ploam.ploam_timeout_1; fw_printenv -n nPassword; "
                                                      "fw_printenv -n nothing || echo absent\n")
        p = run_box(d, "/probe.sh")
        shutil.rmtree(d, ignore_errors=True)
        if p.returncode or p.stdout.split() != ["10", "probe", "absent"]:
            raise Broken("migrate_test: BROKEN PROBE: the box did not answer (rc %d, %r %r)" %
                         (p.returncode, p.stdout[-200:], p.stderr[-200:]))

        def run_all(script_text, tag="", which=None, say_text=None):
            with ThreadPoolExecutor(max_workers=a.jobs) as ex:
                return list(ex.map(lambda c: (one_table if c.get("kind") else one)(a, c, script_text, tag, say_text),
                                   cs if which is None else which))
        res = [check_table_static(text)] + run_all(text)
        nfail = 0
        for lines in res:
            for l in lines:
                print(l)
                nfail += l.startswith("FAIL ")
        print("migrate_test: %d cases, %d checks failed" % (len(cs), nfail))
        if corpus:
            cres = run_all(text, which=corpus)
            cfail = 0
            for lines in cres:
                for l in lines:
                    print(l)
                    cfail += l.startswith("FAIL ")
            unread = sum(1 for lines in cres for l in lines if l.startswith("NOTE "))
            print("migrate_test: corpus %d entries (%d tester reports, %d config trees; %d uci cannot read), %d checks failed"
                  % (len(corpus), sum(c["name"].startswith("tester:") for c in corpus),
                     sum(c["name"].startswith("config:") for c in corpus), unread, cfail))
            nfail += cfail
        rc = 1 if nfail else 0
        if a.mutants and rc == 0:
            survived = []
            for label, needle, repl, where in [m + ("script",) for m in MUTANTS] + [m + ("say",) for m in SAY_MUTANTS]:
                src = text if where == "script" else a.say_text
                if src.count(needle) != 1:
                    raise Broken("migrate_test: BROKEN PROBE: mutant %r: the needle matches %d times" % (label, src.count(needle)))
                runs = (run_all(text.replace(needle, repl), " [%s]" % label) if where == "script" else
                        run_all(text, " [%s]" % label, say_text=a.say_text.replace(needle, repl)))
                caught = sum(l.startswith("FAIL ") for lines in runs for l in lines)
                print("  mutant %-34s %s" % (label, "caught (%d checks)" % caught if caught else "SURVIVED"))
                if not caught:
                    survived.append(label)
            if survived:
                print("migrate_test: %d mutant(s) survived" % len(survived))
                rc = 1
        print("migrate_test: %s" % ("PASS" if rc == 0 else "FAIL"))
        return rc
    except Broken as e:
        print(e)
        return 2
    except subprocess.TimeoutExpired as e:
        print("migrate_test: BROKEN PROBE: timeout %s" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
