#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""reset_sbx.py — `omng unit_env reset` end to end (W844, TASKS #637): the RELEASE omng and the test-only cut build under qemu
(binfmt) in a user-namespace chroot per case, on FILE-backed mtds named by a synthetic /proc/mtd — the redundant U-Boot env
(/dev/mtd1), rootfs_data (with a fake old overlay in it) and the other slot (a fake image) — and a synthetic /proc/mounts (a
flash boot: "/" an overlay; a RAM boot: "/" the rootfs). Synthetic values only (ue_sbx.py's two units: invented serials, MACs,
passwords, calibrations — never a unit's data, D12). The EXPECTED env after a reset is computed HERE from W834 §2.1's table
(the class lists below, typed by hand), never by the code under test.

  reset_sbx.py --omng build/mips/omng --cut build/mips/unit_env_cut --root <image rootfs> --hook src/unit_env/files/unit_env-preinit.sh \\
               --co build/mips/config_onu.vie \\
               --status-check src/common/status_check.py --work <dir>

Cases (every name starts with "rsbx:"; ue_mutate.py keys on them):
  plan       read-only (the whole tree, every mtd file byte-identical), the document valid (status_check --tool
             unit_env_reset + canaries), no value in it or in the text output, the batch as the table says
  refuse     a RAM boot, a pending slot switch (committed_image names the other slot), no calibration, a broken one, a marker
             for the other slot, --other-slot without another slot, an unreadable env: rc 1 and nothing written
  run        --go writes ONLY the marker; the preinit run then leaves exactly the expected env (the factory serial, the A2
             identity fields reset, the credentials / anchors / settings / runtime / leftovers gone, the LCT default, every
             factory / boot / console / unknown variable as it was), rootfs_data erased with fstools' 0xdeadc0de mark, the
             marker gone, the report valid; a second start changes nothing; a start of the OTHER slot ignores the marker
  noserial   without a usable gSerial: nSerial and the A2 serial field kept, the rest reset
  cancel     --cancel withdraws a committed reset (the env otherwise as it was); refused once the env half is done
  other      --other-slot: the other slot invalid + its version gone + erased, then the reset as in `run`
  cut        a power cut at EVERY step of phase A (with and without --other-slot) and of phase B (each erase block also cut
             HALF erased), each followed by the next start's preinit run, and every cut of phase B cut AGAIN on its retry:
             at every cut the env is readable and both readers (U-Boot 2011.12's rule and fw_env's) pick the same copy, the boot
             and factory variables are as they were, a marker-less env never sits on a half-erased overlay; after the next
             start(s) the unit is EITHER exactly as before (cut before the marker committed; the other slot possibly retired) OR
             exactly reset
  preinit    the hook file under the image's busybox + /lib/functions/preinit.sh + the image's 70_initramfs_test and a stub
             80_mount_root: the reset runs BEFORE mount_root; INITRAMFS=1 never runs it; no marker / another slot's: nothing
  addip      (W880) the FIRST start's address: on a slot whose boot runs addip (this start's ip= built by U-Boot from the OLD env,
             Huawei's 192.168.1.10 / 192.168.2.0) the preinit run leaves unit_env_reset.ip = the ip= U-Boot builds from the reset
             env (expanded here from the spare's addip), and the image's LCT set-up (--co: `config_onu boot lan`'s step C, lct.sh's
             body since the native bring-up) then sets 192.168.1.1/24 and no gateway
             on the fresh configuration; the start after it (ip= rebuilt, tmpfs gone) the same, no file; a slot without addip,
             a retry start (ip= already the reset's), a start without a reset (the user's address kept) and an env the reset
             cannot write: no file
exit 0 all PASS · 1 a case FAILED · 2 BROKEN PROBE
"""
import argparse, base64, hashlib, json, os, re, shutil, subprocess, sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ue_sbx  # noqa: E402
from ue_sbx import Box, env_image, env_read, unit_env, UNITS, make_goi  # noqa: E402

check = ue_sbx.check
LCT_DEFAULTS = ("192.168.1.1", "255.255.255.0")       # the reset's own constants (ue.h Q2): not a value of the unit


def no_values(text, units, name):
    leaks = [v[:24] for v in ue_sbx.values_of(*units) if v in text and v not in LCT_DEFAULTS]
    return check(not leaks, name, "values in the output: %s" % leaks)
OV_SIZE, OTHER_SIZE, ES = 0x30000, 0x40000, 0x10000

# ---------------------------------------------------------------------------------------------------- the model (W834 §2.1)
DELETE = {
    "credential": ("nPassword", "omci_loid", "omci_lpwd"),
    "anchor": ("nOntVersion", "nOmcidVersion"),
    "setting": ("mib_file", "omci_iop_mask", "olt_type", "sgmii_mode", "bertEnable", "gDtiaGentEnable", "is1PPS_mode",
                "isTod_init", "sfp_i2c_addr_eeprom_0", "sfp_i2c_addr_eeprom_1"),
    "runtime": ("rebootcause", "reboottry", "omcidreboot", "ploam_emergency_stop_state", "nDyingGaspEnable", "trial_revert_min",
                "pp_reset"),
    "leftover": ("swlog_0", "recordPointer", "ssh_username", "ssh_password", "ssh_public_key"),
    "lct": ("gatewayip",),
}
BOOT = ("ver", "bootdelay", "baudrate", "flashargs", "addmisc", "committed_image", "image0_is_valid", "image1_is_valid",
        "max_kernel_size", "image0_version", "image1_version")
FACTORY = ("ethaddr", "goi_config", "gSerial", "sfp_a0_low_128", "tx_fault_pin", "goi_calibrated")


def a2_image(serial=b"ISPX\x12\x34\x56\x78"):
    a2 = bytearray((i * 11 + 5) & 0xff for i in range(640))
    a2[0:40] = bytes(range(41, 81))
    for off, ln, data in ((512, 20, b"FAKEEQUIPA"), (532, 4, b"FKVA"), (191, 24, b"FAKELOIDA001"), (215, 12, b"FAKEPWA1"),
                          (233, 8, serial)):
        a2[off:off + ln] = data.ljust(ln, b"\0")[:ln]
    a2[232] = 1
    return a2


def a2_text(img):
    return "begin-base64 644 sfp_a2_info " + "".join("@" + base64.b64encode(bytes(img[i:i + 45])).decode()
                                                    for i in range(0, 640, 45)) + "@====@"


def a2_reset(img, serial):
    r = bytearray(img)
    r[512:532] = bytes(20)
    r[532:536] = bytes(4)
    r[191:227] = bytes(36)
    r[232] = 0                                     # Q5 (ue.h UE_RESET_A2_AUTH_MODE)
    if serial:
        r[233:241] = serial[:4].encode() + bytes.fromhex(serial[4:])
    return r


def start_env(u="A", **over):
    base = dict(unit_env(u))
    base.update({"sfp_a2_info": a2_text(a2_image()), "gatewayip": "192.168.1.254", "nOntVersion": "FAKEVER", "mib_file": "data/x.ini",
                 "olt_type": "2", "omci_loid": "FAKELOIDA001", "omci_lpwd": "FAKEPWA1", "swlog_0": "x" * 20, "zz_unknown": "keepme",
                 "trial_revert_min": "10", "image1_version": "rOLD", "tx_fault_pin": "12", "goi_calibrated": "1",
                 "ipaddr": "192.168.1.10", "asc": "1"})
    for k, v in over.items():
        if v is None:
            base.pop(k, None)
        else:
            base[k] = v
    return list(base.items())


def expected_reset(pairs):
    e = dict(pairs)
    for names in DELETE.values():
        for n in names:
            e.pop(n, None)
    g = e.get("gSerial", "")
    fs = g.upper() if len(g) == 12 and all(0x20 < ord(c) < 0x7f for c in g[:4]) and \
        all(c in "0123456789ABCDEF" for c in g[4:].upper()) else None
    if fs:
        e["nSerial"] = fs
    if "sfp_a2_info" in e:
        img = bytearray(640)
        raw = b"".join(base64.b64decode(c) for c in e["sfp_a2_info"].split(" ", 3)[3].split("@") if c and c != "====")
        img[:640] = raw[:640]
        e["sfp_a2_info"] = a2_text(a2_reset(img, fs))
    e["ipaddr"], e["netmask"] = "192.168.1.1", "255.255.255.0"
    return e


# ---------------------------------------------------------------------------------------------------- the box
class RBox(Box):
    def rbuild(self, u="A", env=None, slot=0, ram=False, other=True, envimg=None):
        self.build(u, env=env or start_env(u), envimg=envimg)
        R = self.R
        os.rename(os.path.join(R, "dev/envfile"), os.path.join(R, "dev/mtd1"))
        self.put("etc/fw_env.config", "/dev/mtd1 0x0 0x10000 0x10000\n/dev/mtd1 0x40000 0x10000 0x10000\n")
        self.slot = slot
        lines = ['dev:    size   erasesize  name', 'mtd0: 00040000 00010000 "uboot"', 'mtd1: 00080000 00010000 "uboot_env"']
        if slot == 0:
            lines += ['mtd2: 00740000 00010000 "linux"', 'mtd3: 001f0000 00010000 "kernel"', 'mtd4: 00550000 00010000 "rootfs"',
                      'mtd5: %08x 00010000 "rootfs_data"' % OV_SIZE]
            if other:
                lines.append('mtd6: %08x 00010000 "image1"' % OTHER_SIZE)
            self.ov, self.oth = "dev/mtd5", "dev/mtd6"
        else:
            if other:
                lines.append('mtd2: %08x 00010000 "image0"' % OTHER_SIZE)
            lines += ['mtd3: 00800000 00010000 "linux"', 'mtd4: 001f0000 00010000 "kernel"', 'mtd5: 00550000 00010000 "rootfs"',
                      'mtd6: %08x 00010000 "rootfs_data"' % OV_SIZE]
            self.ov, self.oth = "dev/mtd6", "dev/mtd2"
        self.put("proc/mtd", "\n".join(lines) + "\n")
        self.put("proc/mounts", "rootfs / rootfs rw 0 0\n" if ram else
                 "/dev/root /rom erofs ro 0 0\nproc /proc proc rw 0 0\noverlayfs:/overlay / overlay rw 0 0\n")
        self.put(self.ov, b"\x19\x85\x20\x03" + hashlib.sha256(b"old overlay").digest() * (OV_SIZE // 32 - 1) + b"\0" * 28)
        if other:
            self.put(self.oth, (b"FAKEIMAGE-" * (OTHER_SIZE // 10 + 1))[:OTHER_SIZE])
        self.put("dev/kmsg", b"")
        return self

    def envd(self, scheme="inc"):
        return env_read(os.path.join(self.R, "dev/mtd1"), scheme)[0]

    def rraw(self, rel):
        return self.get(rel)

    def go(self, *extra, cut=None, partial=False, boolean=False):
        env = {}
        if boolean:
            env["UE_FORCE_BOOLEAN"] = "1"
        if cut:
            env["UE_CUT_AT"] = str(cut)
        if partial:
            env["UE_CUT_PARTIAL"] = "1"
        if cut or boolean:
            return self.run("reset", "--go", *extra, prog="/usr/sbin/unit_env_cut", env=env)
        return self.run("unit_env", "reset", "--go", *extra)

    def boot(self, cut=None, partial=False, boolean=False, env=None):
        """the next start's preinit: no /etc/fw_env.config yet (it comes from uci-defaults in the overlay). env: test-build
        variables (the cut build then runs)"""
        cfg = os.path.join(self.R, "etc/fw_env.config")
        keep = open(cfg, "rb").read() if os.path.exists(cfg) else None
        if keep is not None:
            os.unlink(cfg)
        extra, env = env, {}
        if extra:
            env.update(extra)
        if boolean:
            env["UE_FORCE_BOOLEAN"] = "1"
        if cut:
            env["UE_CUT_AT"] = str(cut)
        if partial:
            env["UE_CUT_PARTIAL"] = "1"
        try:
            if cut or boolean or extra:
                return self.run("reset", "--preinit", prog="/usr/sbin/unit_env_cut", env=env)
            return self.run("unit_env", "reset", "--preinit")
        finally:
            if keep is not None:
                open(cfg, "wb").write(keep)

    def ov_state(self):
        d = self.get(self.ov)
        if d == b"\xde\xad\xc0\xde" + b"\xff" * (OV_SIZE - 4):
            return "reset"
        if d.startswith(b"\x19\x85\x20\x03") and len(d) == OV_SIZE and d[4:36] == hashlib.sha256(b"old overlay").digest():
            # untouched only when every block still holds the old pattern
            return "old" if d == self.ov_old else "mixed"
        return "mixed"

    def snap_files(self):
        self.ov_old = self.get(self.ov)
        self.oth_old = self.get(self.oth) if os.path.exists(os.path.join(self.R, self.oth)) else None


def jdoc(out):
    try:
        return json.loads(out)["unit_env_reset"]
    except (ValueError, KeyError, TypeError):
        return None


def all_files(b):
    return {r: hashlib.sha256(b.get(r) or b"").hexdigest() for r in ("dev/mtd1", b.ov, b.oth)} | {
        k: v[0] for k, v in b.tree(skip=("proc", "sys", "usr", "bin", "opt", "dev", "tmp", "var", ".qemu")).items()}
# (".qemu": tools/image_box.py's own binfmt wrapper, made in the box root at its first run — the box's file, not the unit's)


# ---------------------------------------------------------------------------------------------------- cases
def case_plan(a):
    b = RBox(a, "r_plan").rbuild()
    before = all_files(b)
    rc, out, err = b.run("unit_env", "reset", "--plan", "--json")
    check(rc == 0, "rsbx:plan.rc", out[-300:] + err[-300:])
    ue_sbx.validate(a, out, "unit_env_reset", "rsbx:plan.schema")
    no_values(out, ("A",), "rsbx:plan.no_values")
    check(all_files(b) == before, "rsbx:plan.read_only")
    d = jdoc(out) or {}
    rows = {r["name"]: r for r in d.get("env", [])}
    check(d.get("result") == "planned" and d.get("serial") == "factory" and d.get("eeprom") == "reset" and
          d.get("boot") == "flash" and d.get("slot") == {"running": 0, "committed": 0} and
          d.get("lct") == {"address": "192.168.1.1", "netmask": "255.255.255.0"}, "rsbx:plan.content", str(d)[:400])
    want = expected_reset(start_env())
    start = dict(start_env())
    acts = {n: ("set" if n in want else "delete") for n in set(start) | set(want) if start.get(n) != want.get(n)}
    acts["pp_reset"] = "set"
    got = {n: r["action"] for n, r in rows.items() if r["action"] in ("set", "delete")}
    check(got == acts, "rsbx:plan.batch", "got-want %s want-got %s" % (sorted(set(got.items()) - set(acts.items())),
                                                                     sorted(set(acts.items()) - set(got.items()))))
    check(all(rows.get(n, {}).get("action") == "keep" for n in BOOT + FACTORY + ("asc0", "asc", "zz_unknown") if n in start),
          "rsbx:plan.kept", str([(n, rows.get(n)) for n in BOOT + FACTORY if n in start and rows.get(n, {}).get("action") != "keep"]))
    rc, txt, _ = b.run("unit_env", "reset", "--plan")
    check(rc == 0 and "factory serial" in txt and "192.168.1.1" in txt, "rsbx:plan.text", txt[:300])
    no_values(txt, ("A",), "rsbx:plan.text_no_values")
    check(b.run("unit_env", "reset")[0] == 2 and b.run("unit_env", "reset", "--plan", "--go")[0] == 2 and
          b.run("unit_env", "reset", "--plan", "--reboot")[0] == 2 and b.run("unit_env", "reset", "--cancel", "--other-slot")[0] == 2,
          "rsbx:plan.usage")
    check(all_files(b) == before, "rsbx:plan.usage_read_only")


def case_refuse(a):
    cases = (
        ("ram_boot", dict(ram=True), start_env(), ()),
        ("switch_pending", {}, start_env(committed_image="1"), ()),
        ("calibration_missing", {}, start_env(goi_config=None), ()),
        ("calibration_invalid", {}, start_env(goi_config="begin-base64 644 goi @AAAA@====@"), ()),
        ("marker_other_slot", {}, start_env(pp_reset="1"), ()),
        ("no_other_slot", dict(other=False), start_env(), ("--other-slot",)),
        # W852: a flash test retired the BOOTING slot — --other-slot would leave only a retired slot startable
        ("running_retired", {}, start_env(flash_bad="image0:3"), ("--other-slot",)),
        ("a2_invalid", {}, start_env(sfp_a2_info="begin-base64 644 sfp_a2_info @AAAA@====@"), ()),
    )
    for code, kw, env, extra in cases:
        b = RBox(a, "r_ref").rbuild(env=env, **kw)
        before = all_files(b)
        rc, out, err = b.run("unit_env", "reset", "--go", "--json", *extra)
        d = jdoc(out) or {}
        check(rc == 1 and d.get("result") == "refused" and d.get("refused") == code, "rsbx:refuse.%s" % code,
              "rc=%d %s %s" % (rc, str(d)[:200], err[-200:]))
        check(all_files(b) == before, "rsbx:refuse.%s_nothing_written" % code)
        if code == "ram_boot":
            ue_sbx.validate(a, out, "unit_env_reset", "rsbx:refuse.schema")
    b = RBox(a, "r_ref").rbuild()
    open(os.path.join(b.R, "dev/mtd1"), "wb").write(b"\xff" * 0x80000)
    rc, out, _ = b.run("unit_env", "reset", "--go", "--json")
    check(rc == 1 and (jdoc(out) or {}).get("refused") == "env_unreadable", "rsbx:refuse.env_unreadable", out[-200:])


def case_run(a):
    for slot in (0, 1):
        tag = "run" if slot == 0 else "run_slot1"
        env = start_env(committed_image=str(slot))
        b = RBox(a, "r_" + tag).rbuild(env=env, slot=slot)
        b.snap_files()
        e0 = b.envd()
        rc, out, err = b.run("unit_env", "reset", "--go", "--json")
        d = jdoc(out) or {}
        e1 = b.envd()
        diff = {k for k in set(e0) | set(e1) if e0.get(k) != e1.get(k)}
        check(rc == 0 and d.get("result") == "pending" and diff == {"pp_reset"} and e1.get("pp_reset") == str(slot),
              "rsbx:%s.go_marker_only" % tag, "rc=%d %s %s %s" % (rc, diff, str(d)[:200], err[-200:]))
        ue_sbx.validate(a, out, "unit_env_reset", "rsbx:%s.go_schema" % tag)
        check(b.ov_state() == "old" and b.get(b.oth) == b.oth_old, "rsbx:%s.go_overlay_untouched" % tag)
        rc, out, err = b.boot()
        e2 = b.envd()
        want = expected_reset(env)
        check(rc == 0 and e2 == want, "rsbx:%s.env" % tag, "rc=%d %s" % (rc, sorted(
            k for k in set(want) | set(e2 or {}) if want.get(k) != (e2 or {}).get(k))))
        check(b.ov_state() == "reset", "rsbx:%s.overlay_erased" % tag, b.ov_state())
        check(b.get(b.oth) == b.oth_old, "rsbx:%s.other_slot_untouched" % tag)
        rep = b.get("var/run/omci-ng/unit_env_reset.json") or b""
        ue_sbx.validate(a, rep.decode(), "unit_env_reset", "rsbx:%s.report_schema" % tag)
        r = jdoc(rep.decode()) or {}
        check(r.get("result") == "done" and r.get("overlay", {}).get("erased") and r["overlay"]["blocks"] == OV_SIZE // ES and
              r.get("env_write", {}).get("written"), "rsbx:%s.report" % tag, str(r)[:300])
        km = (b.get("dev/kmsg") or b"").decode()
        check("<5>unit_env: reset to defaults: done" in km, "rsbx:%s.kmsg" % tag, km[-300:])
        no_values(km + rep.decode(), ("A",), "rsbx:%s.no_values" % tag)
        raw, ov = b.get("dev/mtd1"), b.get(b.ov)
        rc, out, _ = b.boot()
        check(rc == 0 and b.get("dev/mtd1") == raw and b.get(b.ov) == ov and out == "", "rsbx:%s.next_start_nothing" % tag)
    # the OTHER slot's start ignores the marker (and says so)
    b = RBox(a, "r_otherstart").rbuild(env=start_env(pp_reset="1"))
    b.snap_files()
    raw = b.get("dev/mtd1")
    rc, _, _ = b.boot()
    r = jdoc((b.get("var/run/omci-ng/unit_env_reset.json") or b"").decode()) or {}
    check(rc == 0 and b.get("dev/mtd1") == raw and b.ov_state() == "old" and r.get("result") == "other_slot",
          "rsbx:run.other_slot_marker_ignored", str(r)[:200])
    # a RAM boot never consumes it (the hook is not registered there, and the program itself returns on a RAM root)
    b = RBox(a, "r_ramstart").rbuild(env=start_env(pp_reset="0"), ram=True)
    b.snap_files()
    raw = b.get("dev/mtd1")
    rc, _, _ = b.boot()
    check(rc == 0 and b.get("dev/mtd1") == raw and b.ov_state() == "old", "rsbx:run.ram_boot_not_consumed")
    # the env cannot be written at the start (its two copies disagree: U-Boot and fw_env would pick different ones): NOTHING is
    # erased — the settings are never lost to a reset whose identity half cannot land — the marker stays, the report says why
    env = start_env(pp_reset="0")
    img = env_image(env, flags=(1, 1), second=start_env(pp_reset="0", bootdelay="9"))
    b = RBox(a, "r_unsafe").rbuild(envimg=img)
    b.snap_files()
    rc, _, _ = b.boot(boolean=True)
    r = jdoc((b.get("var/run/omci-ng/unit_env_reset.json") or b"").decode()) or {}
    check(rc == 1 and b.get("dev/mtd1") == img and b.ov_state() == "old" and r.get("result") == "failed" and
          r.get("env_write", {}).get("error") is not None, "rsbx:run.env_refused_overlay_kept", "rc=%d %s" % (rc, str(r)[:300]))
    km = (b.get("dev/kmsg") or b"").decode()
    check("NOT done" in km, "rsbx:run.env_refused_logged", km[-200:])
    # a block that does not erase (a stuck bit, read back): the reset is NOT reported done, the marker stays at its second
    # stage, the next start erases again and completes
    b = RBox(a, "r_stuck").rbuild(env=start_env(pp_reset="0"))
    b.snap_files()
    rc, _, _ = b.boot(env={"UE_ERASE_STUCK": "1"})
    r = jdoc((b.get("var/run/omci-ng/unit_env_reset.json") or b"").decode()) or {}
    e = b.envd()
    check(rc == 1 and r.get("result") == "failed" and e.get("pp_reset") == "0:2" and not r.get("overlay", {}).get("erased"),
          "rsbx:run.erase_fault_detected", "rc=%r %s" % (rc, str(r)[:300]))
    rc, _, _ = b.boot()
    check(rc == 0 and b.envd() == expected_reset(start_env()) and b.ov_state() == "reset", "rsbx:run.erase_fault_retried")


def case_noserial(a):
    env = start_env(gSerial="notaserial")
    b = RBox(a, "r_noser").rbuild(env=env)
    b.go()
    b.boot()
    e = b.envd()
    want = expected_reset(env)
    check(e == want and e.get("nSerial") == UNITS["A"]["serial"], "rsbx:noserial.kept",
          str(sorted(k for k in set(want) | set(e) if want.get(k) != e.get(k))))
    b2 = RBox(a, "r_noser2").rbuild(env=start_env(gSerial=None))
    rc, out, _ = b2.run("unit_env", "reset", "--plan", "--json")
    check(rc == 0 and (jdoc(out) or {}).get("serial") == "kept", "rsbx:noserial.plan")


def case_cancel(a):
    b = RBox(a, "r_cancel").rbuild()
    e0 = b.envd()
    b.go()
    rc, out, _ = b.run("unit_env", "reset", "--cancel", "--json")
    d = jdoc(out) or {}
    check(rc == 0 and d.get("result") == "cancelled" and b.envd() == e0, "rsbx:cancel.withdrawn", str(d)[:200])
    ue_sbx.validate(a, out, "unit_env_reset", "rsbx:cancel.schema")
    rc, out, _ = b.run("unit_env", "reset", "--cancel", "--json")
    check(rc == 0 and (jdoc(out) or {}).get("result") == "nothing", "rsbx:cancel.nothing")
    # the env half done (a cut before the erase): cancel refused, the next start completes the reset
    b2 = RBox(a, "r_cancel2").rbuild()
    b2.snap_files()
    b2.go(boolean=True)
    k = 1
    while k < 40:                                   # find the cut just after the env transaction of phase B
        bb = RBox(a, "r_cancel3").rbuild()
        bb.go(boolean=True)
        rc, out, _ = bb.boot(cut=k, boolean=True)
        if rc == 99 and (bb.envd("bool") or {}).get("pp_reset") == "0:2":
            break
        k += 1
    rc, out, _ = bb.run("unit_env", "reset", "--cancel", "--json")
    check(rc == 1 and (jdoc(out) or {}).get("refused") == "reset_half_done", "rsbx:cancel.half_done_refused", out[-200:])


def case_other(a):
    b = RBox(a, "r_other").rbuild()
    b.snap_files()
    rc, out, err = b.run("unit_env", "reset", "--go", "--other-slot", "--json")
    d = jdoc(out) or {}
    e = b.envd()
    check(rc == 0 and d.get("result") == "pending" and d["other_slot"]["erased"] and d["other_slot"]["blocks"] == OTHER_SIZE // ES,
          "rsbx:other.go", "rc=%d %s %s" % (rc, str(d)[:300], err[-200:]))
    check(e.get("image1_is_valid") == "0" and "image1_version" not in e and e.get("committed_image") == "0" and
          e.get("image0_is_valid") == "1" and e.get("pp_reset") == "0", "rsbx:other.env")
    check(b.get(b.oth) == b"\xff" * OTHER_SIZE, "rsbx:other.erased")
    b.boot()
    want = expected_reset(start_env(image1_is_valid="0", image1_version=None))
    check(b.envd() == want and b.ov_state() == "reset", "rsbx:other.reset_after")
    # W852 (the r660 integration): the OTHER slot already retired by W840's flash test (flash_bad + invalid) — the reset with
    # --other-slot erases it, never marks it valid, and flash_bad (factory class) survives both phases
    env = start_env(flash_bad="image1:5,17", image1_is_valid="0")
    b = RBox(a, "r_other_retired").rbuild(env=env)
    rc, out, err = b.run("unit_env", "reset", "--go", "--other-slot", "--json")
    d = jdoc(out) or {}
    e = b.envd()
    check(rc == 0 and d.get("result") == "pending" and e.get("image1_is_valid") == "0" and e.get("flash_bad") == "image1:5,17" and
          e.get("image0_is_valid") == "1", "rsbx:other.retired_go", "rc=%d %s %s" % (rc, str(d)[:300], err[-200:]))
    b.boot()
    e = b.envd()
    want = expected_reset(start_env(flash_bad="image1:5,17", image1_is_valid="0", image1_version=None))
    check(e == want and e.get("flash_bad") == "image1:5,17" and e.get("image1_is_valid") == "0" and b.ov_state() == "reset",
          "rsbx:other.retired_kept_after", str(sorted(set(e.items()) ^ set(want.items())))[:300])
    # a plain reset (no --other-slot) over a retired other slot: the slot rows and flash_bad untouched
    b = RBox(a, "r_retired_plain").rbuild(env=env)
    rc, out, err = b.run("unit_env", "reset", "--go", "--json")
    b.boot()
    e = b.envd()
    check(rc == 0 and e == expected_reset(env) and e.get("flash_bad") == "image1:5,17" and e.get("image1_is_valid") == "0",
          "rsbx:other.retired_plain_kept", "rc=%d %s" % (rc, err[-200:]))


# ---------------------------------------------------------------------------------------------------- power cuts
BOOT_FACTORY = BOOT + FACTORY


def cut_invariants(b, tag, k, e0):
    """at the instant of the cut: the env readable, both readers agree; boot + factory variables as they were (the other-slot
    rows excepted); a marker-less env never sits on a half-erased overlay"""
    e = b.envd("bool")
    if not check(e is not None, "rsbx:cut.env_readable", "%s step %d" % (tag, k)):
        return None
    slot_rows = {"image1_is_valid", "image1_version"}
    bad = [n for n in BOOT_FACTORY if n not in slot_rows and e.get(n) != e0.get(n)]
    check(not bad, "rsbx:cut.boot_factory_kept", "%s step %d: %s" % (tag, k, bad))
    ov = b.ov_state()
    if "pp_reset" not in e:
        check(ov in ("old", "reset"), "rsbx:cut.no_marker_on_mixed_overlay", "%s step %d: overlay %s" % (tag, k, ov))
        if ov == "reset":
            check(strip_slot(e) == strip_slot(expected_reset(list(e0.items()))), "rsbx:cut.reset_env_complete",
                  "%s step %d" % (tag, k))
    return e


def strip_slot(d):
    """the other slot's rows left out (a cut after --other-slot retired it is still "before": the running slot boots)"""
    return {x: y for x, y in (d or {}).items() if x not in ("image1_is_valid", "image1_version")}


def outcome(b, e0, other):
    """after the start(s): exactly before, or exactly reset"""
    e = b.envd("bool")
    if e is None:
        return "unreadable"
    if strip_slot(e) == strip_slot(e0) and b.ov_state() == "old":
        return "old"
    if strip_slot(e) == strip_slot(expected_reset(list(e0.items()))) and b.ov_state() == "reset":
        return "reset"
    return "MIXED"


def case_cut(a):
    total = 0
    for other in (False, True):
        extra = ("--other-slot",) if other else ()
        tag = "A_other" if other else "A"
        k, cuts = 1, 0
        while k < 60:
            b = RBox(a, "r_cut").rbuild()
            b.snap_files()
            e0 = b.envd("bool")
            rc, out, _ = b.go(*extra, cut=k, boolean=True)
            if rc == 0:
                break
            if not check(rc == 99, "rsbx:cut.exit", "%s step %d rc %d %s" % (tag, k, rc, out[-200:])):
                break
            cuts += 1
            cut_invariants(b, tag, k, e0)
            rc, _, _ = b.boot(boolean=True)                  # the next start
            o = outcome(b, e0, other)
            check(rc in (0, 1) and o in ("old", "reset"), "rsbx:cut.old_or_reset", "%s step %d: %s" % (tag, k, o))
            # the marker committed = reset; not committed = old (the other slot may already be retired: harmless)
            k += 1
        want = 3 + (3 + OTHER_SIZE // ES if other else 0)    # [slot, env, env_done, each block,] mark, env, env_done
        check(cuts == want, "rsbx:cut.phase_a_steps", "%s: %d cuts, want %d" % (tag, cuts, want))
        total += cuts
    # phase B: every step, whole and (erase steps) half done, then the next start — and the retry cut again at the same step
    for partial in (False, True):
        k, cuts = 1, 0
        while k < 80:
            b = RBox(a, "r_cutb").rbuild()
            b.snap_files()
            e0 = b.envd("bool")
            b.go(boolean=True)
            rc, out, _ = b.boot(cut=k, partial=partial, boolean=True)
            if rc == 0:
                break
            if not check(rc == 99, "rsbx:cut.exit_b", "step %d rc %d %s" % (k, rc, out[-200:])):
                break
            cuts += 1
            cut_invariants(b, "B%s" % ("p" if partial else ""), k, e0)
            rc, _, _ = b.boot(cut=k, partial=partial, boolean=True)      # cut again on the retry (wherever step k falls now)
            if rc == 99:
                cut_invariants(b, "B-again", k, e0)
            rc, _, _ = b.boot(boolean=True)
            o = outcome(b, e0, False)
            check(rc == 0 and o == "reset", "rsbx:cut.b_converges", "step %d%s: %s" % (k, " partial" if partial else "", o))
            k += 1
        want = 2 + OV_SIZE // ES + 1 + 1 + 2                  # env, env_done, each erase block, mark, done, the final env pair
        check(cuts == want, "rsbx:cut.phase_b_steps", "%d cuts, want %d (partial=%s)" % (cuts, want, partial))
        total += cuts
    print("rsbx: %d cut points, each followed by the next start" % total)


# ---------------------------------------------------------------------------------------------------- the preinit hook
def preinit_box(a, name, env, initramfs=False):
    b = RBox(a, name).rbuild(env=env)
    b.snap_files()
    R, I = b.R, a.root
    for d in ("lib/functions", "lib/preinit", "sbin"):
        os.makedirs(os.path.join(R, d), exist_ok=True)
    shutil.copy(os.path.join(I, "lib/functions.sh"), os.path.join(R, "lib/functions.sh"))
    shutil.copy(os.path.join(I, "lib/functions/preinit.sh"), os.path.join(R, "lib/functions/preinit.sh"))
    shutil.copy(os.path.join(I, "lib/preinit/70_initramfs_test"), os.path.join(R, "lib/preinit/70_initramfs_test"))
    shutil.copy(a.hook, os.path.join(R, "lib/preinit/79_unit_env_reset"))
    # a stub 80_mount_root: registered exactly like the image's, records what it finds on rootfs_data when it runs
    b.put("lib/preinit/80_mount_root",
          'stub_mount_root() {\n\thead -c 4 /%s > /tmp/mount_root.saw\n}\n'
          '[ "$INITRAMFS" = "1" ] || boot_hook_add preinit_main stub_mount_root\n' % b.ov)
    if not os.path.lexists(os.path.join(R, "bin", "head")):
        os.symlink("busybox", os.path.join(R, "bin", "head"))
    os.unlink(os.path.join(R, "etc/fw_env.config"))        # preinit: the overlay (and its fw_env.config) is not mounted yet
    b.preinit_env = {"INITRAMFS": "1"} if initramfs else {}
    return b


def run_preinit(b):
    script = (". /lib/functions.sh; . /lib/functions/preinit.sh; boot_hook_init preinit_main; boot_hook_init initramfs; "
              "for pi_source_file in /lib/preinit/*; do . $pi_source_file; done; boot_run_hook preinit_main")
    return b.run("-c", script, prog="/bin/sh", env=b.preinit_env)


def case_preinit(a):
    b = preinit_box(a, "r_pre", start_env(pp_reset="0"))
    rc, out, err = run_preinit(b)
    log = b.get("tmp/mount_root.saw")
    check(rc == 0 and log == b"\xde\xad\xc0\xde", "rsbx:preinit.before_mount_root", "rc=%d %r %s %s" % (rc, log, out, err))
    check(b.envd() == expected_reset(start_env()) and b.ov_state() == "reset", "rsbx:preinit.reset_done")
    b = preinit_box(a, "r_pre_ram", start_env(pp_reset="0"), initramfs=True)
    raw = b.get("dev/mtd1")
    rc, out, err = run_preinit(b)
    check(rc == 0 and b.get("dev/mtd1") == raw and b.ov_state() == "old" and b.get("tmp/mount_root.saw") is None,
          "rsbx:preinit.initramfs_skipped", "rc=%d %s %s" % (rc, out, err))
    for name, env in (("r_pre_none", start_env()), ("r_pre_other", start_env(pp_reset="1"))):
        b = preinit_box(a, name, env)
        raw = b.get("dev/mtd1")
        rc, out, err = run_preinit(b)
        log = b.get("tmp/mount_root.saw")
        check(rc == 0 and b.get("dev/mtd1") == raw and b.ov_state() == "old" and log == b"\x19\x85\x20\x03",
              "rsbx:preinit.%s" % name[6:], "rc=%d %r %s %s" % (rc, log, out, err))


# ---------------------------------------------------------------------------------------------------- the first start's address (W880)
# U-Boot's addip, as the spare's env holds it (W861 §2, DATA: device_backup/spare/spare_mtd1_uboot_env.bin); boot_image1 runs it,
# boot_image0 does not. An unset variable expands to nothing. Expanded HERE, never by the code under test.
UBOOT_ADDIP = "ip=${ipaddr}:${serverip}:${gatewayip}:${netmask}:${hostname}:${netdev}:off"
# what target/linux/lantiq/falcon/base-files/etc/board.d/02_network generates for a fresh overlay (lct, 192.168.1.1/24, no
# gateway) + 91-gpon-network-device's ifname: the configuration lct.sh finds on the first start after the erase
FRESH_NETWORK = ("\nconfig interface 'loopback'\n\toption device 'lo'\n\toption proto 'static'\n\toption ipaddr '127.0.0.1'\n"
                 "\toption netmask '255.0.0.0'\n\nconfig interface 'lct'\n\toption device 'lct0'\n\toption proto 'static'\n"
                 "\toption ipaddr '192.168.1.1'\n\toption netmask '255.255.255.0'\n\toption ifname 'lct0'\n")


def addip(env):
    e = dict(env)
    return re.sub(r"\$\{(\w+)\}", lambda m: e.get(m.group(1), ""), UBOOT_ADDIP)


def set_cmdline(b, env, slot_addip=True):
    b.put("proc/cmdline", "console=ttyLTQ0,115200 rootfstype=erofs%s ethaddr=%s mem=63M\n"
          % ((" " + addip(env)) if slot_addip else "", UNITS["A"]["mac"]))


def lct_setup(b):
    """the network set-up of the start: `config_onu boot lan --force` limited to its step C (gpon_lct_setup, lct.sh's body
    since the native bring-up; CB_TEST_ONLY=C of the sandbox build --co, config_onu.vie) in the box, on the configuration a
    fresh overlay holds, with the image's uci; the driver CLI, ubus, ip, logger stubbed (the MAC / VLAN programming is outside
    this axis: vendor_init_equiv.py --native). Returns (rc, out, err, network.lct as {option: value})."""
    R, I = b.R, b.a.root
    if not getattr(b, "lct_ready", False):
        for rel in ("sbin/uci", "lib/libuci.so.20250120", "lib/libubox.so.20260721", "lib/libgcc_s.so.1", "lib/libc.so"):
            src = os.path.join(I, rel)
            if not os.path.exists(src):                         # another soname in a newer image: take what NEEDED names
                base = rel.split(".so")[0] + ".so"
                cands = sorted(n for n in os.listdir(os.path.join(I, "lib")) if n.startswith(os.path.basename(base)))
                src = os.path.join(I, "lib", cands[-1]) if cands else src
                rel = "lib/" + os.path.basename(src)
            os.makedirs(os.path.dirname(os.path.join(R, rel)), exist_ok=True)
            shutil.copy(src, os.path.join(R, rel))
        if not os.path.lexists(os.path.join(R, "lib/ld-musl-mips-sf.so.1")):
            os.symlink("libc.so", os.path.join(R, "lib/ld-musl-mips-sf.so.1"))
        for t in ("awk", "grep", "sed", "cat"):
            if not os.path.lexists(os.path.join(R, "bin", t)):
                os.symlink("busybox", os.path.join(R, "bin", t))
        b.put("usr/sbin/onu", "#!/bin/sh\necho \"onu $*\" >> /tmp/stub.log\necho errorcode=0\n", 0o755)
        b.put("bin/ubus", "#!/bin/sh\necho \"ubus $*\" >> /tmp/stub.log\nexit 0\n", 0o755)
        b.put("sbin/ip", "#!/bin/sh\necho \"ip $*\" >> /tmp/stub.log\nexit 0\n", 0o755)
        b.put("usr/bin/logger", "#!/bin/sh\necho \"logger $*\" >> /tmp/stub.log\n", 0o755)
        if os.path.lexists(os.path.join(R, "usr/sbin/config_onu")):
            os.unlink(os.path.join(R, "usr/sbin/config_onu"))
        b.put("usr/sbin/config_onu", open(b.a.co, "rb").read(), 0o755)
        b.lct_ready = True
    b.put("etc/config/network", FRESH_NETWORK)
    rc, out, err = b.run("-c", "CB_TEST_ONLY=C CB_TEST_WAIT_MS=0 exec /usr/sbin/config_onu boot lan --force", prog="/bin/sh")
    lct = {k[4:]: v for k, v in b.uci("network").items() if k.startswith("lct.")}
    return rc, out, err, lct


def case_addip(a):
    """W880: the first start after a reset answers on the reset's address on a slot whose boot runs addip (U-Boot built this
    start's ip= from the OLD env before preinit reset it), and on one that does not; nothing changes for any other start"""
    want_lct = {"ipaddr": "192.168.1.1", "netmask": "255.255.255.0"}

    def lct_ok(lct):
        return all(lct.get(k) == v for k, v in want_lct.items()) and "gateway" not in lct

    # 1. the r660 spare: image1 (addip), Huawei's factory LCT values in the env
    env = start_env(committed_image="1", ipaddr="192.168.1.10", serverip="192.168.1.2", gatewayip="192.168.2.0")
    b = RBox(a, "r_addip").rbuild(env=env, slot=1)
    set_cmdline(b, env)
    rc, out, err = b.run("unit_env", "reset", "--go", "--json")
    check(rc == 0 and (jdoc(out) or {}).get("result") == "pending", "rsbx:addip.go", "rc=%d %s" % (rc, err[-200:]))
    rc, out, err = b.boot()
    after = b.envd()
    check(rc == 0 and after == expected_reset(env), "rsbx:addip.env", "rc=%d %s" % (rc, err[-300:]))
    fact = b.get("var/run/omci-ng/unit_env_reset.ip")
    want_ip = addip(after)[3:]
    check(fact == (want_ip + "\n").encode(), "rsbx:addip.boot_ip_is_next_uboot",
          "file %r, U-Boot builds %r from the reset env" % (fact, want_ip))
    km = (b.get("dev/kmsg") or b"").decode()
    check("this start uses 192.168.1.1 (netmask 255.255.255.0)" in km, "rsbx:addip.kmsg", km[-300:])
    no_values(km, ("A",), "rsbx:addip.kmsg_no_values")
    rc, out, err, lct = lct_setup(b)
    check(rc == 0 and lct_ok(lct), "rsbx:addip.first_start_answers_on_reset_address",
          "rc=%d lct %s; %s" % (rc, lct, (out + err)[-300:]))
    # the next start: U-Boot builds ip= from the reset env, the tmpfs file is gone — the same address, no file
    shutil.rmtree(os.path.join(b.R, "var/run/omci-ng"))
    os.makedirs(os.path.join(b.R, "var/run/omci-ng"))
    set_cmdline(b, after)
    rc, _, _ = b.boot()
    rc2, _, _, lct = lct_setup(b)
    check(rc == 0 and b.get("var/run/omci-ng/unit_env_reset.ip") is None and rc2 == 0 and lct_ok(lct),
          "rsbx:addip.next_start_same_address", "rc=%d/%d lct %s" % (rc, rc2, lct))
    # 2. image0 (boot_image0 runs no addip: no ip=): no file; the fresh configuration's address
    env0 = start_env(ipaddr="192.168.1.10", serverip="192.168.1.2", gatewayip="192.168.2.0")
    b = RBox(a, "r_addip0").rbuild(env=env0, slot=0)
    set_cmdline(b, env0, slot_addip=False)
    b.go()
    rc, _, _ = b.boot()
    check(rc == 0 and b.envd() == expected_reset(env0) and b.get("var/run/omci-ng/unit_env_reset.ip") is None,
          "rsbx:addip.no_ip_no_file")
    rc, out, err, lct = lct_setup(b)
    check(rc == 0 and lct_ok(lct), "rsbx:addip.no_ip_answers_on_reset_address", "lct %s" % lct)
    # 3. a retry start (the env half done at a cut; U-Boot built this ip= from the RESET env): no file
    envr = list(expected_reset(env).items()) + [("pp_reset", "1:2")]
    b = RBox(a, "r_addip_retry").rbuild(env=envr, slot=1)
    set_cmdline(b, envr)
    rc, _, _ = b.boot()
    r = jdoc((b.get("var/run/omci-ng/unit_env_reset.json") or b"").decode()) or {}
    check(rc == 0 and r.get("result") == "done" and b.get("var/run/omci-ng/unit_env_reset.ip") is None, "rsbx:addip.retry_no_file",
          str(r)[:200])
    rc, _, _, lct = lct_setup(b)
    check(rc == 0 and lct_ok(lct), "rsbx:addip.retry_answers_on_reset_address", "lct %s" % lct)
    # 4. a start without a reset: nothing written, lct.sh takes ip= as the vendor's does (the user's address kept)
    b = RBox(a, "r_addip_none").rbuild(env=env, slot=1)
    set_cmdline(b, env)
    rc, out, _ = b.boot()
    check(rc == 0 and out == "" and b.get("var/run/omci-ng/unit_env_reset.ip") is None, "rsbx:addip.no_reset_no_file")
    rc, _, _, lct = lct_setup(b)
    check(rc == 0 and lct.get("ipaddr") == "192.168.1.10", "rsbx:addip.no_reset_ip_kept", "lct %s" % lct)
    # 5. the env cannot be written at the start (its copies disagree): nothing reset, so ip= is still true — no file
    envm = start_env(committed_image="1", pp_reset="1", ipaddr="192.168.1.10")
    img = env_image(envm, flags=(1, 1), second=start_env(committed_image="1", pp_reset="1", ipaddr="192.168.1.10", bootdelay="9"))
    b = RBox(a, "r_addip_unsafe").rbuild(envimg=img, slot=1)
    set_cmdline(b, envm)
    rc, _, _ = b.boot(boolean=True)
    check(rc == 1 and b.get("dev/mtd1") == img and b.get("var/run/omci-ng/unit_env_reset.ip") is None,
          "rsbx:addip.env_refused_no_file", "rc=%d" % rc)
    # 6. two ip= words (no U-Boot addip builds that; lct.sh's awk reads both): left to lct.sh as it is — no file
    b = RBox(a, "r_addip_two").rbuild(env=env, slot=1)
    b.put("proc/cmdline", "console=ttyLTQ0,115200 %s %s\n" % (addip(env), addip(env)))
    b.go()
    rc, _, _ = b.boot()
    check(rc == 0 and b.envd() == expected_reset(env) and b.get("var/run/omci-ng/unit_env_reset.ip") is None,
          "rsbx:addip.two_ip_no_file", "rc=%d" % rc)


def case_lctsync(a):
    """W1036 (R5 #1): the boot's LCT step leaves the U-Boot env's address EQUAL to network.lct — on a slot without addip (the
    configuration's address is the one in force: written into the env, so the other slot's next start answers on it too) and
    on one with addip (ip= taken into network.lct: the env already equal, nothing written). Until W1036 the env followed only a
    LuCI change, and an image0 unit answering on 192.168.1.1 kept stock's 192.168.1.10 / 192.168.2.0 in it — the address
    "Start this one" then moved the module to."""
    env0 = start_env(ipaddr="192.168.1.10", serverip="192.168.1.2", gatewayip="192.168.2.0")
    b = RBox(a, "r_lctsync0").rbuild(env=env0, slot=0)
    set_cmdline(b, env0, slot_addip=False)
    before = b.get("dev/mtd1")
    rc, out, err, lct = lct_setup(b)
    e = b.envd()
    check(rc == 0 and lct.get("ipaddr") == "192.168.1.1" and e.get("ipaddr") == "192.168.1.1" and
          e.get("netmask") == "255.255.255.0" and "gatewayip" not in e, "rsbx:lctsync.noaddip_env_follows_config",
          "rc=%d lct %s env ipaddr %r netmask %r gatewayip %r; %s" % (rc, lct, e.get("ipaddr"), e.get("netmask"),
                                                                   e.get("gatewayip"), (out + err)[-300:]))
    check(all(e.get(k) == v for k, v in env0 if k not in ("ipaddr", "netmask", "gatewayip")) and before != b.get("dev/mtd1"),
          "rsbx:lctsync.only_the_address", "other variables changed")
    rc, _, _, _ = lct_setup(b)
    after1 = b.get("dev/mtd1")
    rc, _, _, _ = lct_setup(b)
    check(rc == 0 and b.get("dev/mtd1") == after1, "rsbx:lctsync.steady_writes_nothing")
    # addip: ip= (a usable gateway) is taken into network.lct, which then equals the env — nothing written
    env1 = start_env(committed_image="1", ipaddr="192.168.1.10", serverip="192.168.1.2", gatewayip="192.168.1.254")
    b = RBox(a, "r_lctsync1").rbuild(env=env1, slot=1)
    set_cmdline(b, env1)
    before = b.get("dev/mtd1")
    rc, out, err, lct = lct_setup(b)
    check(rc == 0 and lct.get("ipaddr") == "192.168.1.10" and lct.get("gateway") == "192.168.1.254" and
          b.get("dev/mtd1") == before, "rsbx:lctsync.addip_env_unchanged", "rc=%d lct %s; %s" % (rc, lct, (out + err)[-300:]))
    # addip with stock's gateway 192.168.2.0 (no host of the LCT subnet: the step drops it from network.lct, W861): the env's
    # goes too, so the next start's ip= carries none
    env2 = start_env(committed_image="1", ipaddr="192.168.1.10", serverip="192.168.1.2", gatewayip="192.168.2.0")
    b = RBox(a, "r_lctsync2").rbuild(env=env2, slot=1)
    set_cmdline(b, env2)
    rc, out, err, lct = lct_setup(b)
    e = b.envd()
    check(rc == 0 and lct.get("ipaddr") == "192.168.1.10" and "gateway" not in lct and e.get("ipaddr") == "192.168.1.10" and
          "gatewayip" not in e, "rsbx:lctsync.addip_unusable_gateway_goes", "rc=%d lct %s env gw %r" % (rc, lct, e.get("gatewayip")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--omng", required=True)
    ap.add_argument("--cut", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--hook", required=True, help="src/unit_env/files/unit_env-preinit.sh (/lib/preinit/79_unit_env_reset)")
    ap.add_argument("--co", required=True, help="build/mips/config_onu.vie: `config_onu boot lan` step C, the LCT set-up (W880: case addip)")
    ap.add_argument("--status-check", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    a.status_check, a.hook, a.co = os.path.abspath(a.status_check), os.path.abspath(a.hook), os.path.abspath(a.co)
    for p in (a.omng, a.cut, a.hook, a.co, os.path.join(a.root, "sbin/uci"), os.path.join(a.root, "bin/busybox"), os.path.join(a.root, "lib/functions/preinit.sh"),
              os.path.join(a.root, "lib/preinit/70_initramfs_test")):
        if not os.path.exists(p):
            print("BROKEN PROBE: %s missing" % p)
            return 2
    if os.path.lexists(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    b = RBox(a, "probe").rbuild()
    rc, out, err = b.run("unit_env", "reset", "--plan")
    if rc != 0 or "192.168.1.1" not in out:
        print("BROKEN PROBE: omng did not run in the chroot: rc %d %s %s" % (rc, out[:200], err[:200]))
        return 2
    cases = [case_plan, case_refuse, case_run, case_noserial, case_cancel, case_other, case_cut, case_preinit, case_addip, case_lctsync]
    for c in cases:
        if a.only and a.only not in c.__name__:
            continue
        n = len(ue_sbx.FAILS)
        c(a)
        print("rsbx: %-10s %s" % (c.__name__[5:], "PASS" if len(ue_sbx.FAILS) == n else "FAIL"))
    print("reset_sbx: %d/%d checks passed" % (ue_sbx.CHECKS[0] - len(ue_sbx.FAILS), ue_sbx.CHECKS[0]))
    return 1 if ue_sbx.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
