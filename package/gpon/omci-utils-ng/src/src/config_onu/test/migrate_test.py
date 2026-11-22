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
delta left uncommitted: a change only in /tmp/.uci is lost — or committed by the next writer), F (W1133: every file under
the box's /etc after the run — exactly the case's EXPECTED removals gone, every other file present, and every file that is not
one of the uci-checked configurations byte-identical; /etc/omci-ng/rules.d gone only where the case expects it); and T, a static
check — the script's RENAMES block is exactly EXPECTED_RENAMES (each new name cited to mod_onu's CLI help) and lists no goi key,
no U-Boot env name and not gpon.onu.nSerial; its RETIRED block (W1133) is exactly EXPECTED_RETIRED, with no env name, no goi key,
no renamed name and no credential among them.
W1189 (the identity redesign, the user 2026-11-10): t_mod_omcid_* — the retired switch gpon.onu.mod_omcid (a version stored
while it was set and not '1' deleted with it, one line each; a version with the switch on, or with no switch, kept);
t_agent_files — /etc/omci-ng/persona_overlay.json and agent_answers.json removed, one line each; t_uni_* — row 8, ONCE per unit:
a stored gpon.onu.uni_type 'pptp' deleted and the row recorded in /etc/omci-ng/gpon_config_migrate.once (ONCE below), never
again once recorded (the owner's later 'pptp' is kept), 'veip' kept. Every table case: F expects the once file as the one new
file, holding exactly the rows that ran; L also checks that no credential value of the case's configuration (the GPON serial,
the PLOAM password, the LOID pair) is in the log.
LEFTOVERS (W1133): t_leftovers* — an /etc tree holding everything an image from r600 to r677 (or stock2 / another firmware a
tester kept) left that this image does not read: every RETIRED option, the sfp_pins tx_fault / mod_def sections, /etc/config/
omci_rules and omci, /etc/omci-ng/rules.d (README + rule files, the assistant's 60-assistant-*.rules among them),
/etc/omci-ng/olt_memory.json — beside the state this image DOES read (registered options, the los / tx_disable pins, the
calibration files, /etc/omci-ng/assistant.state, cred_change.state, olt_type, agent/, a file of another kind in rules.d):
exactly the leftovers removed, one log line each, nothing else touched.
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
Every case (and every mutant's case) runs in tools/test_slots.py's machine-wide pool (W1168); OMNG_TEST_SLOTS=1 = the serial reference.
LIMITATIONS: emulation — logger and fw_printenv are stubs (the real fw_printenv reads the U-Boot env through /etc/fw_env.config;
the stub models only its `-n NAME` answer and exit code); the boot readers' constant (config_onu co_pure.h
CO_PW_VENDOR_DEFAULT_WORDS) is proven by their own tests (cb_box_test cfg_bad, omcid_test, cc_test), not here. Synthetic values only.
"""
import argparse, os, re, shutil, stat, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
import image_box  # noqa: E402  (W929: THE image box)
import test_slots  # noqa: E402  (W1168: every case — the mutants' too — in the machine-wide case pool)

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
    # chmod: row 6's root-only mode (W1038; the image has /bin/chmod); rmdir: row 7's emptied rules.d (W1133; /bin/rmdir);
    # mkdir: row 8's record directory (W1189; /bin/mkdir)
    for a in ("sh", "grep", "tr", "cat", "echo", "rm", "chmod", "rmdir", "mkdir"):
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
# THE SPEC of the retired options (W1133 — an independent copy of the script's RETIRED block; T pins the two equal): every option an
# image from r600 on shipped or wrote, or a tester's kept configuration holds, that no reader of this image takes (DATA: the
# r600-r677 images' /etc/config, LuCI forms, uci-defaults and program strings; gpon_keys.h's history; the tester reports'
# `uci show`). Since W1133 the #672 options (iopmask, the recipes' and the rules' switches) are this table's too:
# deleting a dead option converts nothing (the user's 2026-10-29 rule forbids converters — W1036's reading, that it forbade the
# deletion as well, is superseded by W1133's brief: the one-way rule, no unused state left).
RETIRED_GPON = ["gtc.nDyingGaspEnable", "gtc.nDyingGaspHyst", "gtc.nDyingGaspMsg", "onu.omci_status", "onu.dual_vlan",
                "onu.vlan_mapper_map", "onu.dual_vlan_mapper_list", "onu.tai_utc_offset", "onu.hook_debug",
                "onu.mib_customized", "onu.override_commit", "onu.omcidrestart", "onu.totalomcidtry", "onu.mod_omcc",
                "onu.iopmask", "onu.mtvlan", "onu.forceuvlan",
                "onu.forceme309", "onu.forcemerule", "onu.ds_split", "onu.lan_mode", "onu.mock_mibs", "onu.olt_vendor",
                "onu.engine", "onu.engine_auto", "onu.mod_omcid"]
RETIRED_EEPROM = ["vendor_name", "vendor_partno", "vendor_rev", "vendor_oui", "serial_no", "datecode", "addr_eeprom_0",
                  "addr_eeprom_1"]
RETIRED_PONWATCH = ["slow_off_applied"]
EXPECTED_RETIRED = ([("gpon",) + tuple(k.split(".")) for k in RETIRED_GPON] +
                    [("sfp_eeprom", "default", o) for o in RETIRED_EEPROM] + [("pon_watch", "main", o) for o in RETIRED_PONWATCH])
# never retired: a credential (the identity settings carry over with no code, user 2026-10-29), anything the registry or a
# shipped file names (gpon_keys_check.py K9 proves those over the real sources; these are the ones a slip would cost the line)
NEVER_RETIRED = {"nSerial", "ploam_password", "ploam_password_fmt", "omci_loid", "omci_lpwd", "vendor_id", "equipment_id",
                 "ont_version", "omcid_version", "omcid_version2", "omci_iop_mask", "uvlan", "tvlan", "mgmt_vlan",
                 "igmp_version", "mcast_vlan", "omcc_version",
                 "goivalue", "overwrite", "a0_vendor_name", "a0_vendor_pn", "a0_vendor_rev", "a0_vendor_oui", "a0_vendor_sn",
                 "a0_date_code", "slow_divisor", "vlandebug"}
R660 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "r660_config", "etc", "config")
CONFIGS = ("gpon", "nmea", "synce", "sfp_eeprom", "sfp_pins", "pon_watch")
LOG_REMOVED = "Removed the setting %s, which this firmware does not read: "
LOG_FILE = "Removed the file %s, which this firmware does not read: "
LOG_PIN = "Removed the sfp_pins entry %s, which this firmware does not read: "
LOG_RENAMED = "Settings renamed to the names the GPON driver uses:"
# row 8 (user 2026-11-11): the 19.07 firmware's mvlan / mvlansource -> gpon.onu.mcast_vlan, tvlan's form, router side first
LOG_MCAST = "The multicast VLAN settings gpon.onu.mvlan / mvlansource are now gpon.onu.mcast_vlan '%s'."
LOG_MCAST_SET = "Removed the settings gpon.onu.mvlan / mvlansource of an older firmware: gpon.onu.mcast_vlan is set already."
LOG_MCAST_NONE = ("Removed the settings gpon.onu.mvlan / mvlansource of an older firmware: they held no multicast VLAN this "
                  "firmware can use.")
LOG_OLTDBG = "olt_remote_debug '1' removed: an OLT's remote-debug command (ME 158) is never run now"
# W1189: row 1's versions held off by the switch, row 8's default port type, the record of the rows that run once
LOG_VERSION = "Removed the setting gpon.onu.%s: it was stored while its switch was off, so the OLT never received it"
LOG_PPTP = "Removed the setting gpon.onu.uni_type 'pptp': it is the default, the same as no setting."
ONCE = "omci-ng/gpon_config_migrate.once"
ONCE_ROWS = ("uni_type_default",)
# the credential options whose values never reach a log line (D12)
CRED_OPTS = ("nSerial", "ploam_password", "omci_loid", "omci_lpwd", "nPassword")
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
    # W1133: the RETIRED block — `<config> <section> <option> <what it did>`, exactly EXPECTED_RETIRED, each with a text
    ret = script_retired(text)
    keys = [r[:3] for r in ret]
    check(out, "T RETIRED == EXPECTED_RETIRED", keys == EXPECTED_RETIRED,
          "missing %s / extra %s" % (sorted(set(EXPECTED_RETIRED) - set(keys)), sorted(set(keys) - set(EXPECTED_RETIRED))))
    four = [r for r in rows if len(r) == 4]
    renamed = {(c, s, o) for c, s, o, n in four} | {(c, s, n) for c, s, o, n in four}
    for r in ret:
        c, s, o = r[:3]
        check(out, "T RETIRED %s.%s.%s: a text says what it did" % (c, s, o), len(r) > 3 and len(" ".join(r[3:])) >= 20)
        # (gpon.gtc.nDyingGaspEnable shares its NAME with the env variable the bring-up writes itself; the option is stock2's
        #  dead copy, W927 row 1)
        check(out, "T RETIRED %s.%s.%s: no env name, goi key, credential, renamed or live name" % (c, s, o),
              (o not in ENV_NAMES or (c, s, o) == ("gpon", "gtc", "nDyingGaspEnable")) and o not in NEVER_RETIRED and c not in ("goi_config", "goi_defaults") and s != "goi" and
              (c, s, o) not in renamed)
    return out


def script_retired(text):
    """the script's RETIRED='…' block -> [(config, section, option, word…)]"""
    m = re.search(r"^RETIRED='\n(.*?)^'$", text, re.M | re.S)
    if not m:
        raise Broken("migrate_test: BROKEN PROBE: no RETIRED='…' block in the script")
    return [tuple(l.split()) for l in m.group(1).splitlines() if l.strip()]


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


def T(name, configs, edits=None, logs=(), absent_logs=(), noop=False, env=None, logd=True, etc=None, gone=(), once=None):
    """a table case: configs {name: file text}; edits = the EXPECTED change of the uci view, by hand — {key: raw value} sets
    (None deletes), plus "@ren": [(config, section, old, new)] moves (the value under the new name), plus "@pins": the names of
    the sfp_pins sections EXPECTED gone (the view re-numbered). logd False (W1023): no /dev/log socket — the uci-defaults run at
    S10, before logd (S12): the log lines must reach the KERNEL log instead.
    etc (W1133): {path under /etc: bytes} — more files of the box's /etc; gone: the paths under /etc (files, or a directory with a
    trailing /) the run must REMOVE — every other path stays, and every file that is not a uci-checked configuration (CONFIGS)
    stays byte-identical (F)
    once (W1189): the rows of ONCE_ROWS the case expects the record to hold after the run (default: all of them — every case
    starts without a record unless etc holds one)"""
    return dict(kind="table", name=name, configs=configs, edits=edits or {}, logs=logs, absent_logs=absent_logs, noop=noop,
                env=env, logd=logd, etc=etc or {}, gone=tuple(gone), once=ONCE_ROWS if once is None else tuple(once))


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
    if edits.get("@pins"):
        exp["sfp_pins"] = drop_pins(exp.get("sfp_pins", {}), edits["@pins"])
    return exp


def drop_pins(view, names):
    """the sfp_pins uci view without its `pin` sections named in names, the anonymous rest re-numbered in order (what uci shows
    after deleting them); a named section or another type is kept as it is"""
    secs, other = {}, {}
    for k, v in view.items():
        m = re.match(r"^sfp_pins\.@pin\[(\d+)\](?:\.(.+))?$", k)
        if m:
            secs.setdefault(int(m.group(1)), {})[m.group(2)] = v
        else:
            other[k] = v
    out, j = dict(other), 0
    for i in sorted(secs):
        if uq(secs[i].get("name")) in names:
            continue
        for o, v in secs[i].items():
            out["sfp_pins.@pin[%d]%s" % (j, "" if o is None else "." + o)] = v
        j += 1
    return out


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
    """a file with the new names (what an image after W927 ships): every option line renamed, quoting kept — and without the
    two options TASKS #672 Part 2 (W975) took out of the shipped file (iopmask, igmp_version: RETIRED rows since W1133)"""
    for c, s, o, n in EXPECTED_RENAMES:
        text = re.sub(r"(\toption '?)%s('?\s)" % re.escape(o), r"\g<1>%s\g<2>" % n, text)
    return re.sub(r"(?m)^\toption (?:iopmask|igmp_version) '[^']*'\n", "", text)


def table_cases():
    L = []
    # every pre-W975 file below carries r660's shipped iopmask '1' / igmp_version '3': RETIRED since W1133, so they go too
    ALL = {"@ren": EXPECTED_RENAMES, "gpon.onu.iopmask": None, "gpon.onu.igmp_version": None}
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
    L.append(T("t_retired", {"gpon": ret, "sfp_eeprom": eep}, gone, absent_logs=(LOG_RENAMED,),
               logs=tuple(LOG_REMOVED % ("gpon." + k) for k in RETIRED_GPON) +
               tuple(LOG_REMOVED % ("sfp_eeprom.default." + o) for o in RETIRED_EEPROM)))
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
    # ---- THE shipped configuration of r660 (the 2026-10-23 tester release; fixtures/r660_config, package defaults): renamed,
    #      the vendor-default nPassword deleted, and (W1133) its #672-retired default iopmask '1' and its omci_rules file
    #      removed — each said in the log; gpon.onu.igmp_version is active again and kept
    r660 = {c: open(os.path.join(R660, c), "rb").read() for c in ("gpon", "nmea", "synce", "sfp_eeprom", "omci_rules")}
    L.append(T("t_r660_shipped", r660, dict(ALL, **{"gpon.ploam.nPassword": None, "gpon.onu.iopmask": None,
                                                     "gpon.onu.igmp_version": "'3'"}),
               logs=(LOG_RENAMED, LOG_REMOVED % "gpon.onu.iopmask",
                     LOG_FILE % "/etc/config/omci_rules"),
               absent_logs=("omci_iop_mask",), gone=("config/omci_rules",)))
    L += mcast_cases()
    L += leftover_cases()
    L += identity_cases()
    return L


# ---------------------------------------------------------------- W1189: the identity redesign's rows (the user, 2026-11-10)
# a configuration carrying every credential (canaries: none of them may reach a log line) beside the rows under test
CANARY_ONU = ("\toption nSerial 'QXCA00C0FFEE'\n\toption ploam_password 'QXCANARY99'\n\toption omci_loid 'qxloid-canary'\n"
              "\toption omci_lpwd 'qxlpwd-can'\n")


def onu_with(text):
    """today's configuration (post_d3) with these onu option lines and the canaries"""
    return post_d3(PRE_GPON).replace("config gpon 'onu'\n", "config gpon 'onu'\n" + CANARY_ONU + text)


def identity_cases():
    L = []
    sw = LOG_REMOVED % "gpon.onu.mod_omcid"
    v1, v2 = LOG_VERSION % "omcid_version", LOG_VERSION % "omcid_version2"
    # row 1: the switch off ('0') -> both versions were never sent: deleted with it, one line each
    L.append(T("t_mod_omcid_off", {"gpon": onu_with("\toption mod_omcid '0'\n\toption omcid_version 'V5R019C10S125'\n"
                                                     "\toption omcid_version2 'V5R019C10S100'\n")},
               {"gpon.onu.mod_omcid": None, "gpon.onu.omcid_version": None, "gpon.onu.omcid_version2": None},
               logs=(sw, v1, v2), absent_logs=("V5R019",)))
    # the switch on: the versions were sent and stay; the switch goes
    L.append(T("t_mod_omcid_on", {"gpon": onu_with("\toption mod_omcid '1'\n\toption omcid_version 'V5R019C10S125'\n"
                                                    "\toption omcid_version2 'V5R019C10S100'\n")},
               {"gpon.onu.mod_omcid": None}, logs=(sw,), absent_logs=(v1, v2)))
    # any other stored value of the switch is "not 1": its versions go (the old page tested == '1')
    L.append(T("t_mod_omcid_other", {"gpon": onu_with("\toption mod_omcid 'yes'\n\toption omcid_version2 'W2'\n")},
               {"gpon.onu.mod_omcid": None, "gpon.onu.omcid_version2": None}, logs=(sw, v2), absent_logs=(v1,)))
    # no switch stored: a version is this image's own (or the boot's anchor of one typed with the switch on) -> kept, no line
    L.append(T("t_mod_omcid_absent", {"gpon": onu_with("\toption omcid_version 'V5R019C10S125'\n")}, noop=True,
               absent_logs=("Removed the",)))
    # the switch alone
    L.append(T("t_mod_omcid_off_alone", {"gpon": onu_with("\toption mod_omcid '0'\n")}, {"gpon.onu.mod_omcid": None},
               logs=(sw,), absent_logs=(v1, v2)))
    # row 7: what an agent's trials left (the format changed: removed, never converted), one line each; another file stays
    files = {"omci-ng/persona_overlay.json": b'{"format": 2, "overlay": true, "use": {"device": "fgw6"}}\n',
             "omci-ng/agent_answers.json": b'{"answers": [{"class": 257, "action": "get", "result": 0}]}\n'}
    L.append(T("t_agent_files", {"gpon": onu_with("")}, logs=tuple(LOG_FILE % ("/etc/" + k) for k in files),
               etc=dict(KEEP_ETC, **files), gone=tuple(files)))
    # row 8, once per unit: the old page's stored default port type goes, the row is recorded
    L.append(T("t_uni_pptp", {"gpon": onu_with("\toption uni_type 'pptp'\n")}, {"gpon.onu.uni_type": None},
               logs=(LOG_PPTP,)))
    L.append(T("t_uni_veip", {"gpon": onu_with("\toption uni_type 'veip'\n")}, noop=True, absent_logs=(LOG_PPTP,)))
    # recorded already (a later upgrade, or a restore on a unit that ran it): the owner's 'pptp' stays, the record unchanged
    L.append(T("t_uni_pptp_once_done", {"gpon": onu_with("\toption uni_type 'pptp'\n")}, noop=True, absent_logs=(LOG_PPTP,),
               etc={ONCE: b"uni_type_default\n"}))
    # the record holding another word (a row of a later image): this row still runs once, its word appended
    L.append(T("t_uni_pptp_once_other", {"gpon": onu_with("\toption uni_type 'pptp'\n")}, {"gpon.onu.uni_type": None},
               logs=(LOG_PPTP,), etc={ONCE: b"zz_later_row\n"}, once=("zz_later_row", "uni_type_default")))
    # every row of this image's redesign on one old configuration (r680's shape), credentials beside them
    old = ("\toption uni_type 'pptp'\n\toption mod_omcid '0'\n\toption omcid_version 'V5R1'\n\toption persona 'fgw6'\n"
           "\toption vendor_id 'PTIN'\n")
    L.append(T("t_r680_identity", {"gpon": onu_with(old)},
               {"gpon.onu.uni_type": None, "gpon.onu.mod_omcid": None, "gpon.onu.omcid_version": None},
               logs=(LOG_PPTP, sw, v1) + tuple(LOG_FILE % ("/etc/" + k) for k in files),
               etc=dict(KEEP_ETC, **files), gone=tuple(files)))
    # before logd (S10): the same lines in the kernel log
    L.append(T("t_uni_pptp_before_logd", {"gpon": onu_with("\toption uni_type 'pptp'\n")}, {"gpon.onu.uni_type": None},
               logs=(LOG_PPTP,), logd=False))
    return L


def mcast_cases():
    """row 8: the 19.07 firmware's mvlan (the VLAN the router got multicast on) and mvlansource (the operator's multicast VLAN)
    -> ONE gpon.onu.mcast_vlan 'mvlan[:mvlansource]'; both old options always go, one log line"""
    L = []
    onu = lambda o: {"gpon": "config gpon 'onu'\n\toption uvlan '10'\n" + "".join("\toption %s '%s'\n" % kv for kv in o)}
    gone = {"gpon.onu.mvlan": None, "gpon.onu.mvlansource": None}
    L.append(T("t_mcast_pair", onu([("mvlan", "45"), ("mvlansource", "4000")]), dict(gone, **{"gpon.onu.mcast_vlan": "'45:4000'"}),
               logs=(LOG_MCAST % "45:4000",), absent_logs=(LOG_MCAST_SET, LOG_MCAST_NONE)))
    L.append(T("t_mcast_pcp", onu([("mvlan", "43@5"), ("mvlansource", "40")]), dict(gone, **{"gpon.onu.mcast_vlan": "'43@5:40'"}),
               logs=(LOG_MCAST % "43@5:40",), absent_logs=(LOG_MCAST_SET, LOG_MCAST_NONE)))
    L.append(T("t_mcast_alone", onu([("mvlan", "45")]), dict(gone, **{"gpon.onu.mcast_vlan": "'45'"}), logs=(LOG_MCAST % "45",)))
    L.append(T("t_mcast_source_only", onu([("mvlansource", "4000")]), gone, logs=(LOG_MCAST_NONE,),
               absent_logs=("mcast_vlan '",)))
    for i, (mv, ms) in enumerate((("abc", "10"), ("0", ""), ("4095", ""), ("45", "x1"), ("045", ""))):
        L.append(T("t_mcast_bad%d" % i, onu([("mvlan", mv)] + ([("mvlansource", ms)] if ms else [])), gone, logs=(LOG_MCAST_NONE,)))
    L.append(T("t_mcast_already", onu([("mcast_vlan", "50"), ("mvlan", "45"), ("mvlansource", "4000")]), gone,
               logs=(LOG_MCAST_SET,), absent_logs=(LOG_MCAST % "45:4000",)))
    # nothing of row 8's: the file stays as it is
    L.append(T("t_mcast_none", onu([("mcast_vlan", "50")]), noop=True, absent_logs=(LOG_MCAST_SET, LOG_MCAST_NONE)))
    return L


# ---------------------------------------------------------------- W1133: what the removed features left, beside what stays
# today's configuration (post_d3) with every retired option, a value per option (a crossed delete shows)
LEFT_GPON = post_d3(PRE_GPON).replace("config gpon 'onu'\n", "config gpon 'onu'\n" + "".join(
    "\toption %s 'v%d'\n" % (k.split(".")[1], i) for i, k in enumerate(RETIRED_GPON) if k.startswith("onu.")) +
    "\toption omci_iop_mask '18'\n\toption uvlan '10'\n\toption tvlan '20:30'\n\toption vlandebug '0'\n"
    "\toption nSerial 'ZZZZ00000001'\n\toption omcc_version '0xa0'\n").replace(
    "config gpon 'gtc'\n", "config gpon 'gtc'\n\toption nDyingGaspEnable '1'\n\toption nDyingGaspHyst '3'\n"
    "\toption nDyingGaspMsg '3'\n") + "\toption goivalue 'KEEP-GOI'\n\nconfig ui 'ui'\n\toption expert '1'\n"
LEFT_EEPROM = PRE_EEPROM + "".join("\toption %s 'x%d'\n" % (o, i) for i, o in enumerate(RETIRED_EEPROM)) + \
    "\toption a0_vendor_name 'KEEP'\n\toption allow_host_boot_env '1'\n"
# r660's shipped sfp_pins (stock2's order: tx_fault, tx_disable, los, mod_def) — the two the readers take stay, by name
LEFT_PINS = ("config pin\n\toption name 'tx_fault'\n\toption pin '2'\n\nconfig pin\n\toption name 'tx_disable'\n\toption pin '255'\n\n"
             "config pin\n\toption name 'los'\n\toption pin '5'\n\toption restriction 'ASC_RX'\n\n"
             "config pin\n\toption name 'mod_def'\n\toption pin '32'\n")
LEFT_PONWATCH = ("config pon_watch 'main'\n\toption enabled '1'\n\toption slow_divisor '0'\n\toption slow_off_applied '1'\n"
                 "\toption pack_file '/tmp/pon_report.tgz'\n")
# files this image reads or owns: each must stay byte for byte
KEEP_ETC = {
    "config/goi_config": b"config goi_config 'onu'\n\toption calibrated '1'\n",
    "config/goi_defaults": b"config goi_defaults 'monitor'\n\toption RogueAlarm_Threshold_P0 '7'\n",
    "config/omci_agent": b"config omci_agent 'main'\n\toption enabled '0'\n",
    "config/network": b"config interface 'lct'\n\toption device 'lct0'\n",
    "omci-ng/assistant.state": b"{\"seq\": 1}\n",
    "omci-ng/cred_change.state": b"salted\n",
    "omci-ng/olt_type": b"1\n",
    "omci-ng/sfp_a0_original": b"\x00\x01\x02",
    "omci-ng/agent/open.json": b"{}\n",
}
LEFT_ETC = {
    "config/omci_rules": b"config rules 'main'\n\toption enabled '1'\n\toption user_rules '1'\n\tlist disable 'mock-listed'\n",
    "config/omci": b"config omci 'default'\n\toption status_file '/tmp/omci_status'\n",
    "omci-ng/olt_memory.json": b"{\"olts\": {}}\n",
    "omci-ng/rules.d/README": b"Your rule files go here.\n",
    "omci-ng/rules.d/50-myisp.rules": b"rule myisp\n",
    "omci-ng/rules.d/60-assistant-me.unknown_class_441.rules": b"rule assistant\n",
}


def leftover_cases():
    L = []
    configs = {"gpon": LEFT_GPON, "sfp_eeprom": LEFT_EEPROM, "sfp_pins": LEFT_PINS, "pon_watch": LEFT_PONWATCH}
    edits = {"gpon." + k: None for k in RETIRED_GPON}
    edits.update({"sfp_eeprom.default." + o: None for o in RETIRED_EEPROM})
    edits.update({"pon_watch.main." + o: None for o in RETIRED_PONWATCH})
    edits["@pins"] = ("tx_fault", "mod_def")
    logs = tuple(LOG_REMOVED % "%s.%s.%s" % r for r in EXPECTED_RETIRED) + \
        tuple(LOG_FILE % ("/etc/" + p) for p in LEFT_ETC) + (LOG_PIN % "tx_fault", LOG_PIN % "mod_def")
    # every leftover beside the state that stays: exactly the leftovers removed; rules.d emptied -> the directory goes too
    L.append(T("t_leftovers", configs, edits, logs=logs, absent_logs=(LOG_RENAMED, "omci_iop_mask", "ploam"),
               etc=dict(KEEP_ETC, **LEFT_ETC), gone=tuple(LEFT_ETC) + ("omci-ng/rules.d/",)))
    # a file of another kind in rules.d (the owner's notes): it stays, and so does the directory
    L.append(T("t_leftovers_rulesd_other", configs, edits, logs=logs,
               etc=dict(KEEP_ETC, **dict(LEFT_ETC, **{"omci-ng/rules.d/notes.txt": b"mine\n"})), gone=tuple(LEFT_ETC)))
    # before logd (S10): the same removals, the lines in the kernel log (the box's /dev/kmsg is a plain file that each `>` write
    # truncates — the device's is a record device —, so only the LAST line can be checked by text; one_table's before-logd
    # clause checks that every line there is a kernel-log line and that none went to logger)
    L.append(T("t_leftovers_before_logd", configs, edits, logs=(LOG_PIN % "mod_def",), logd=False, etc=dict(KEEP_ETC, **LEFT_ETC),
               gone=tuple(LEFT_ETC) + ("omci-ng/rules.d/",)))
    # the two dead pin sections next to each other, first in the file (a delete re-numbers the rest: the next one is at the
    # same index), the readers' two after them
    adj = ("config pin\n\toption name 'tx_fault'\n\toption pin '2'\n\nconfig pin\n\toption name 'mod_def'\n\toption pin '32'\n\n"
           "config pin\n\toption name 'tx_disable'\n\toption pin '255'\n\nconfig pin\n\toption name 'los'\n\toption pin '5'\n")
    L.append(T("t_leftovers_pins_adjacent", {"gpon": post_d3(PRE_GPON), "sfp_pins": adj}, {"@pins": ("tx_fault", "mod_def")},
               logs=(LOG_PIN % "tx_fault", LOG_PIN % "mod_def")))
    # today's state only: nothing removed, nothing written, no line
    L.append(T("t_leftovers_none", {"gpon": post_d3(PRE_GPON), "sfp_eeprom": PRE_EEPROM,
                                    "sfp_pins": LEFT_PINS.split("config pin\n\toption name 'mod_def'")[0].replace(
                                        "config pin\n\toption name 'tx_fault'\n\toption pin '2'\n\n", ""),
                                    "pon_watch": LEFT_PONWATCH.replace("\toption slow_off_applied '1'\n", "")},
               noop=True, etc=KEEP_ETC, absent_logs=("Removed the ",)))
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
        for rel, data in case.get("etc", {}).items():   # W1133: more of /etc (the leftovers and the state that stays)
            p = os.path.join(d, "etc", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(data)
        if not case.get("logd", True):
            os.unlink(os.path.join(d, "dev/log"))

        def files():
            return {c: open(os.path.join(d, "etc/config", c), "rb").read() for c in CONFIGS
                    if os.path.exists(os.path.join(d, "etc/config", c))}

        def tree():
            """every path under the box's /etc: {rel: bytes} for a file, {rel + '/': None} for a directory"""
            out = {}
            for dp, dns, fns in os.walk(os.path.join(d, "etc")):
                rel = os.path.relpath(dp, os.path.join(d, "etc"))
                for n in dns:
                    out[os.path.normpath(os.path.join(rel, n)) + "/"] = None
                for n in fns:
                    out[os.path.normpath(os.path.join(rel, n))] = open(os.path.join(dp, n), "rb").read()
            return out
        before_t = tree()
        before_f = files()
        before = show_box(d)
        # the two callers: a table case through the uci-defaults stub, a corpus entry (a backup's file) as `omng unit_env
        # restore` runs it — the table's own path, no stub
        caller = ("/etc/uci-defaults/96_gpon_config_migrate" if case["kind"] == "table"
                  else "/usr/libexec/omci-ng/gpon_config_migrate")
        r1 = run_box(d, caller)
        after1_f = files()
        after1_t = tree()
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
        after2_t = tree()
        n = case["name"] + tag
        out = []
        check(out, "%s X exit" % n, r1.returncode == 0 and r2.returncode == 0,
              "rc %d/%d %s" % (r1.returncode, r2.returncode, (r1.stderr + r2.stderr)[-300:]))
        check(out, "%s I idempotent" % n, after2_f == after1_f and after2_t == after1_t, "the second run changed a file")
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
            # F (W1133): exactly the expected removals; every other path stays, byte-identical unless uci-checked (R)
            gone = set(case.get("gone", ()))
            uci_checked = {"config/" + c for c in CONFIGS}
            missing = sorted(k for k in before_t if k not in after1_t and k not in gone)
            extra_gone = sorted(k for k in gone if k in after1_t)
            never_there = sorted(k for k in gone if k not in before_t)
            changed_ = sorted(k for k in before_t if k in after1_t and k not in uci_checked and after1_t[k] != before_t[k])
            # W1189: row 8's record — the one file the table may add; it holds exactly the rows the case expects to have run
            want_once = "".join(w + "\n" for w in case["once"]).encode()
            changed_ = [k for k in changed_ if k != ONCE]
            new = sorted(k for k in after1_t if k not in before_t and k not in (ONCE, "omci-ng/"))
            check(out, "%s F the once record" % n, after1_t.get(ONCE, b"") == want_once,
                  "%s holds %r, want %r" % (ONCE, after1_t.get(ONCE), want_once))
            check(out, "%s F removed exactly" % n, not (missing or extra_gone or never_there or changed_ or new),
                  "removed but kept-expected %s / expected removed, still there %s / expected but never there %s / "
                  "changed %s / new %s" % (missing, extra_gone, never_there, changed_, new))
            for phrase in case["logs"]:
                check(out, "%s L log %r" % (n, phrase[:40]), phrase in log1, log1[-300:])
            for phrase in case["absent_logs"]:
                check(out, "%s L no %r" % (n, phrase[:40]), phrase not in log1, log1[-300:])
            creds = [uq(v) for c in before.values() for k, v in c.items() if k.rsplit(".", 1)[-1] in CRED_OPTS]
            leaked = [v for v in creds if v and len(v) >= 4 and v.lower() in log1.lower()]
            check(out, "%s L no credential" % n, not leaked, "the log holds a credential value")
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
    g = exp.setdefault("gpon", {})
    exp.setdefault("sfp_eeprom", {})
    # step 1 (retired; the log level)
    lvl, mod = uq(g.get("gpon.onu.omci_log_level")), uq(g.get("gpon.onu.mod_omci_log_level"))
    if lvl and mod != "1" and "gpon.onu.mod_omci_log_level" in g:
        g.pop("gpon.onu.omci_log_level")
        lvl = ""
    g.pop("gpon.onu.mod_omci_log_level", None)
    if lvl in ("5", "6", "7"):
        g["gpon.onu.omci_log_level"] = "'0'"
    # (W1189) a version stored while the software-version switch was set and not '1' goes with it
    if "gpon.onu.mod_omcid" in g and uq(g["gpon.onu.mod_omcid"]) != "1":
        g.pop("gpon.onu.omcid_version", None)
        g.pop("gpon.onu.omcid_version2", None)
    # step 8 (W1189, once: a corpus box holds no record): the old page's stored default port type
    if uq(g.get("gpon.onu.uni_type")) == "pptp":
        g.pop("gpon.onu.uni_type")
    for c, s, o in EXPECTED_RETIRED:
        exp.get(c, {}).pop("%s.%s.%s" % (c, s, o), None)
    # step 7 (W1133): the sfp_pins sections no reader takes
    if exp.get("sfp_pins"):
        exp["sfp_pins"] = drop_pins(exp["sfp_pins"], ("tx_fault", "mod_def"))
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
    ("W927 dead options kept", 'uci -q delete "$cfg.$sec.$opt" || continue', "continue"),
    ("W1133 dead options deleted unmarked (never committed)", '\t\tchanged "$cfg"\n\t\tomng_say', "\t\tomng_say"),
    ("W1133 a removal not logged", 'omng_say config_onu "Removed the setting $cfg.$sec.$opt', ': "Removed the setting $cfg.$sec.$opt'),
    ("W1133 the r660 default iopmask kept", "gpon onu iopmask the switch of the VLAN rules, a removed feature\n", ""),
    ("W1133 an EEPROM row dropped", "sfp_eeprom default addr_eeprom_1 an EEPROM address no program used\n", ""),
    ("W1133 the pon_watch marker kept", "pon_watch main slow_off_applied a one-time marker of an older update\n", ""),
    ("W1133 pon_watch never committed", "uci -q commit pon_watch", "true"),
    ("W1133 sfp_pins never committed", "uci -q commit sfp_pins", "true"),
    ("W1133 the files row not run", "private_mode\nleftovers\n", "private_mode\n"),
    ("W1133 a retired file kept", 'rm -f "$f" && omng_say config_onu "Removed the file $f, which this firmware does not read: $why."',
     ': "$f"'),
    ("W1133 omci_rules kept", "/etc/config/omci_rules the switches of the OMCI rules, a removed feature\n", ""),
    ("W1133 rule files kept", "for f in /etc/omci-ng/rules.d/*.rules /etc/omci-ng/rules.d/README; do",
     "for f in /etc/omci-ng/rules.d/zz-none; do"),
    ("W1133 every file of rules.d removed", "for f in /etc/omci-ng/rules.d/*.rules /etc/omci-ng/rules.d/README; do",
     "for f in /etc/omci-ng/rules.d/*; do"),
    ("W1133 rules.d removed with what it holds", "rmdir /etc/omci-ng/rules.d 2>/dev/null", "rm -rf /etc/omci-ng/rules.d"),
    ("W1133 an emptied rules.d left", "rmdir /etc/omci-ng/rules.d 2>/dev/null", ":"),
    ("W1133 the dead pins kept", "\t\t\ttx_fault|mod_def)\n", "\t\t\tzz_none)\n"),
    ("W1133 every pin deleted", "\t\t\ttx_fault|mod_def)\n", "\t\t\t*)\n"),
    ("W1133 the pin after a deleted one skipped", "\t\t\t\tchanged sfp_pins\n", "\t\t\t\tchanged sfp_pins; i=$((i + 1))\n"),
    ("W927 olt_remote_debug kept", "uci -q delete gpon.onu.olt_remote_debug", "true"),
    ("W927 olt_remote_debug silent", 'omng_say gpon "olt_remote_debug', ': "olt_remote_debug'),
    ("W927 no onu section made for the move", "uci -q get gpon.onu >/dev/null || uci -q set gpon.onu=gpon", ":"),
    ("W1025 the helper not sourced (every log line lost)", ". /lib/functions/omng_say.sh\n", "omng_say() { :; }\n"),
]
# W1189: the identity redesign's rows — each must make at least one table case fail
MUTANTS += [
    ("W1189 a version kept while its switch was off", 'if has gpon.onu.mod_omcid && [ "$sw" != "1" ]; then', "if false; then"),
    ("W1189 versions deleted with the switch on", 'if has gpon.onu.mod_omcid && [ "$sw" != "1" ]; then',
     "if has gpon.onu.mod_omcid; then"),
    ("W1189 versions deleted with no switch stored", 'if has gpon.onu.mod_omcid && [ "$sw" != "1" ]; then',
     'if [ "$sw" != "1" ]; then'),
    ("W1189 a version deleted silently", '\t\t\tomng_say config_onu "Removed the setting gpon.onu.$o: it was stored',
     '\t\t\t: "Removed the setting gpon.onu.$o: it was stored'),
    # (EQUIVALENT, not a mutant: the version step's own `changed gpon` — a version is deleted only where the switch is stored,
    #  and the switch's RETIRED row deletes it in the same run and marks gpon, so the commit happens either way; the line stays
    #  because every step marks what it changes, the table's rule. Measured: the mutant survived every case, 2026-11-10)
    ("W1189 the software-version switch kept",
     "gpon onu mod_omcid the switch of the software version fields; gpon.onu.omcid_version applies without it\n", ""),
    ("W1189 the persona overlay kept",
     "/etc/omci-ng/persona_overlay.json the ONT model changes an agent tried, a removed format; such changes are settings of "
     "the ONU Configuration page now\n", ""),
    ("W1189 the agent's answer table kept",
     "/etc/omci-ng/agent_answers.json the fixed answers an agent tried, a removed format; gpon.onu.persona_answer holds such "
     "answers now\n", ""),
    ("W1189 a stored pptp kept", 'if [ "$(uci -q get gpon.onu.uni_type)" = "pptp" ]; then', "if false; then"),
    ("W1189 veip deleted too", 'if [ "$(uci -q get gpon.onu.uni_type)" = "pptp" ]; then',
     'if [ -n "$(uci -q get gpon.onu.uni_type)" ]; then'),
    ("W1189 pptp deleted again after the record", "\tonce_done uni_type_default && return 0\n", ""),
    ("W1189 the record never written", '\techo "$w" >> "$ONCE_FILE"\n', "\t:\n"),
    ("W1189 the record written at every run", '\tonce_done uni_type_default && return 0\n',
     '\tonce_done uni_type_default && { ONCE_NEW="$ONCE_NEW uni_type_default"; return 0; }\n'),
    ("W1189 the row not run", "leftovers\nuni_default\n", "leftovers\n"),
    ("W1189 a deleted pptp not logged", "\t\tomng_say config_onu \"Removed the setting gpon.onu.uni_type 'pptp'",
     "\t\t: \"Removed the setting gpon.onu.uni_type 'pptp'"),
    ("W1189 a credential in the log line", "so the OLT never received it; enter it again to send it.\"",
     "so the OLT never received it; enter it again to send it. $(uci -q get gpon.onu.ploam_password)\""),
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
    ap.add_argument("--jobs", type=int, default=None, help="at most this many cases at once (default: the machine-wide pool's size)")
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

        def one_any(c, script_text, tag="", say_text=None):
            return (one_table if c.get("kind") else one)(a, c, script_text, tag, say_text)

        def run_all(script_text, tag="", which=None, say_text=None):
            return test_slots.pmap(lambda c: one_any(c, script_text, tag, say_text), cs if which is None else which,
                                   jobs=a.jobs, rss_mb=100, label="migrate")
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
            muts = [m + ("script",) for m in MUTANTS] + [m + ("say",) for m in SAY_MUTANTS]
            for label, needle, repl, where in muts:              # every needle first: a broken one runs nothing
                src = text if where == "script" else a.say_text
                if src.count(needle) != 1:
                    raise Broken("migrate_test: BROKEN PROBE: mutant %r: the needle matches %d times" % (label, src.count(needle)))
            # W1168: every (mutant, case) pair in ONE pool run — mutant after mutant, each waiting for its slowest case, held the
            # row at ~20 min; the verdicts are counted per mutant from the results, in the mutants' order, as before
            texts = [(" [%s]" % label,) + ((text.replace(needle, repl), None) if where == "script" else
                                            (text, a.say_text.replace(needle, repl))) for label, needle, repl, where in muts]
            pairs = [(t, c) for t in texts for c in cs]       # (one mutated text per mutant, shared by its cases)
            flat = test_slots.pmap(lambda p: one_any(p[1], p[0][1], p[0][0], p[0][2]), pairs, jobs=a.jobs, rss_mb=100,
                                   label="migrate-mut")
            for k, (label, _, _, _) in enumerate(muts):
                runs = flat[k * len(cs):(k + 1) * len(cs)]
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
