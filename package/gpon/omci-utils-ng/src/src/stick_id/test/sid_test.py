#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sid_test.py — `omng stick_id` on SYNTHETIC trees: the three verdicts, the safety line, the documents (TASKS #640, W847).

    sid_test.py --host <build/host/sid_host> --mips <build/mips/stick_id> --omng <build/mips/omng> --qemu Q --work DIR
                [--tester-logs DIR] [--real DIR] [--only maker,board,eeprom,user,corpus,mips,d12,fuzz]
    sid_test.py --host H --work DIR --only maker,board,eeprom,user,corpus       (the mutation runner: host core only)
    sid_test.py --json-only --mips M --qemu Q --work W --status-json DIR         (common/tool.mk's test-status-json fixture)

A TREE is what the applet reads under --root: proc/cmdline (U-Boot's mtdparts=), proc/device-tree/model, the boot id,
var/run/omci-ng/sfp_i2c.hw_eeprom (the record `sfp_i2c -d yes` writes) and sfp_i2c.json; the env is a fw_printenv-format text
(--env-text) or, in mips.*, a file IMAGE read through the env layer (--env-config). U-Boot: fw_zyxel.bin's first 384 KiB (the
`tw` row: tracked in the repo), the git-ignored device_backup dumps (the `sps` row; SKIPPED without them), or synthetic bytes.
EXPECTATIONS are written here from STICK_IDENTIFICATION.md §1.5 / §5 (the design's table), never read back from the program.
Groups (each check prints PASS/FAIL <name>; sid_mutate.py keys on the names):
  maker.*   the maker rows: Huawei factory (gSerial HWTC + swlog), probably (one of them; the live unit's shape), two swlog_N
            = still ONE mark, a G-010S-P env (LOID keys, no sfp_a0_low_128) = probably Nokia, the same keys on an MA5671A
            with a user's LOID (sfp_a0_low_128 present) = not a mark, FS (no factory mark) = unknown, conflicting marks = no
            label, gSerial of another vendor (listed, not counted), a swlog without a V…R… version, the env unreadable
  user.*    USER-class values never decide: an MA5671A-looking env made only of user values (nSerial HWTC, a Huawei MAC, the
            EEPROM text HUAWEI/MA5671A, Huawei image names, the Huawei preboot) reads unknown; the values are SHOWN (codes,
            OUI, EEPROM text decoded from the stored A0h image, preboot class)
  board.*   S1 x S2: certain, likely (either alone), conflicting (two rows), unknown; mtdparts in hex, a '-' size, two
            mtdparts= words (the last wins), unparsable; built_for_differs + fits per EEPROM variant
  eeprom.*  the record of this boot (chip / none / nobus), of another boot, malformed; the sfp_i2c.json fallback (255 / 80 /
            other); nothing; the safety line (ok / collision from either source / unknown / not_applicable)
  corpus.*  every committed tester BUILD.scrubbed.txt (port_scoping/tester_logs) whose report holds the whole env: its env and
            mtdparts through the core; the maker and EEPROM verdicts pinned per report in test/corpus_pins.json (the design's
            table, §1.5, by hand; `--pin DIR` adds a report's row with the core's evidence — TASKS #715), the board `likely`
  mips.*    the applet under qemu = the host core (cost aside) on every scenario; the env layer path (a redundant file image,
            U-Boot's selection) = the text path; READ-ONLY by `qemu -strace` (no open for writing but the env lock, no write
            but fd 1, no ioctl / unlink / rename / mkdir); usage rc 2; `omng stick_id`; the text summary
  d12.*     status_check (the golden schema, canaries planted in the env: the serial digits, the MAC's tail, the PLOAM
            password, goi_config, the LOID pair, never echoed); without consent every personal field is gone (status_check AND
            omng_strip, the logger's), with consent kept; the TEXT summary carries no personal value
  fuzz.*    the host core over mutated inputs (ASan/UBSan abort on a memory error)
rc 0 all passed · 1 a check failed · 2 BROKEN PROBE (a tool or an input missing: nothing was measured).
--pin DIR (TASKS #715): pins ONE report — rc 0 pinned (a row appended, or an existing row agrees, or no whole env: nothing to pin) ·
1 REFUSED (the existing row disagrees, or a verdict the corpus check cannot hold) · 2 BROKEN PROBE.
LIMITS: the trees are files; on the unit the env is mtd1 and U-Boot /dev/mtd0 — the mips group reads a file image through the
same env layer, not the mtd ioctls. The maker pins of the corpus are the testers' SCRUBBED envs (a scrubbed gSerial reads as
"present, vendor unreadable"). One G-010S-P sample exists (§6): its row is that unit's env.
"""
import argparse, base64, glob, hashlib, json, os, random, re, shutil, struct, subprocess, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
NG = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
TOP = os.path.dirname(NG)
COMMON = os.path.join(NG, "src", "common")
sys.path.insert(0, COMMON)
import status_check as SC  # noqa: E402

STATUS_CHECK = os.path.join(COMMON, "status_check.py")
SCHEMA = os.path.join(COMMON, "status_schema_v1.json")
RESULTS = {"fail": 0, "n": 0, "failed": []}
COST = ("cost_ms",)
BOOT = "1b9a1c50-0b7e-4c63-9a52-5d2f8c6c0a01"
SPS_MAP = "mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(image0),8192k(linux)"
TW_MAP = ("mtdparts=sflash:384k(Boot)ro,64k(Env),3648k(ImageA),3648k(ImageB),0x60000(Config),0x10000(SECTION_EGIS),"
          "2624k@1472k(rootfs)")
CIG_MAP = "mtdparts=sflash:256k(uboot)ro,512k(uboot_env),6144k(image0),6144k(image1),1024k(configfs),2112k(logfs),64k(ri),64k(sfp),64k(ribackup)"
MODEL_OURS = "SFP - Huawei MA5671A\0"
MODEL_GENERIC = "SFP - Lantiq Falcon SFP Stick\0"
# canaries: values that must never appear in any document (status_check fails on them anywhere outside a secret field)
CAN = {"gserial": "C4A7E1B2", "nserial": "D5B8F2C3", "mac": "ab:cd:ef", "npw": "NPWCANARY91", "goi": "GOICANARY77",
       "loid": "LOIDCANARY5", "lpwd": "LPWCAN3"}
SWLOG = "2018-07-09 09:08:16 Software successfully upgraded. Source version: V8R017C00S201. Target version: V8R017C00S207"
PREBOOT_SPS_A = ("gpio input 105;gpio input 106;gpio input 107;gpio input 108;gpio set 3;gpio set 109;gpio set 110;"
                 "gpio clear 423;gpio clear 422;gpio clear 325;gpio clear 402;gpio clear 424")
PREBOOT_SPS_B = "gpio set 3;gpio input 2;gpio input 105;gpio input 106;gpio input 107;gpio input 108"
PREBOOT_G010SP = "gpio intput 100;gpio input 105;gpio input 106;gpio input 107;gpio input 108;gpio set 3"


def check(name, cond, detail=""):
    RESULTS["n"] += 1
    if cond:
        print("PASS %s" % name)
    else:
        RESULTS["fail"] += 1
        RESULTS["failed"].append(name)
        print("FAIL %s %s" % (name, str(detail)[:700]))
    return cond


def broken(msg):
    print("BROKEN PROBE: %s" % msg)
    sys.exit(2)


def a0_image(vendor="HUAWEI", pn="MA5671A"):
    """the env's stored A0h image as sfp_i2c stores it (sfp_encode): 640 bytes, vendor name at 20..35, PN at 40..55"""
    b = bytearray(640)
    b[0:3] = b"\x03\x04\x01"
    b[20:36] = vendor.encode().ljust(16, b" ")
    b[40:56] = pn.encode().ljust(16, b" ")
    out = "begin-base64 644 sfp_a0_low_128 "
    for i in range(0, len(b), 45):
        out += "@" + base64.b64encode(bytes(b[i:i + 45])).decode()
    return out + "@====@"


def env_base(**over):
    """an env with every non-identity key a MA5671A-family env carries + the canaries in the keys that must never leak"""
    e = {"bootdelay": "1", "ver": "U-Boot 2011.12-lantiq-gpon-1.2.24 (Nov 03 2014 - 22:46:28)",
         "addmtdparts0": "setenv mtdparts " + SPS_MAP.replace("image0", "linux").replace("(linux)", "(image1)"),
         "nPassword": "0x30 " + CAN["npw"], "goi_config": CAN["goi"], "committed_image": "0", "sfp_a2_info": "x"}
    e.update(over)
    return {k: v for k, v in e.items() if v is not None}


def env_text(env):
    return "".join("%s=%s\n" % (k, v) for k, v in env.items())


def env_image(env, envsize=0x10000, flag=1):
    data = b"".join(("%s=%s" % (k, v)).encode("latin1") + b"\0" for k, v in env.items()) + b"\0"
    data = data.ljust(envsize - 5, b"\0")
    return struct.pack(">I", zlib.crc32(data) & 0xffffffff) + bytes([flag]) + data


def tree(work, name, cmdline=None, model=MODEL_OURS, boot=BOOT, rec=None, sfp=None):
    r = os.path.join(work, "t", name)
    shutil.rmtree(r, ignore_errors=True)
    for d in ("proc/sys/kernel/random", "proc/device-tree", "var/run/omci-ng"):
        os.makedirs(os.path.join(r, d), exist_ok=True)
    if cmdline is not None:
        open(os.path.join(r, "proc/cmdline"), "w").write("rootfstype=squashfs,jffs2 ethaddr=" + "e8:68:19:" + CAN["mac"] +
                                                          " machtype=SFP " + cmdline + "\n")
    if model is not None:
        open(os.path.join(r, "proc/device-tree/model"), "w").write(model)
    if boot is not None:
        open(os.path.join(r, "proc/sys/kernel/random/boot_id"), "w").write(boot + "\n")
    if rec is not None:
        open(os.path.join(r, "var/run/omci-ng/sfp_i2c.hw_eeprom"), "w").write(rec)
    if sfp is not None:
        open(os.path.join(r, "var/run/omci-ng/sfp_i2c.json"), "w").write(sfp)
    return r


def sfp_json(a0, a2=81):
    return ('{"schema":"omci-ng/1","tool":"sfp_i2c","version":"x","pid":1,"sfp_i2c":{\n  "status_period_s": 5,\n'
            '  "eeprom_addr": [%d, %d], "processing": true}, "uptime_s": 1, "updated_s": 2}\n' % (a0, a2))


class Runner:
    def __init__(self, a):
        self.a = a
        self.n = 0
        self.uboot = {}
        z = os.path.join(TOP, "fw_zyxel.bin")
        if not os.path.isfile(z):
            broken("fw_zyxel.bin (tracked, the `tw` row's U-Boot) is missing at %s" % z)
        p = os.path.join(a.work, "uboot_tw.bin")
        open(p, "wb").write(open(z, "rb").read()[:384 * 1024])
        self.uboot["tw"] = p
        rng = random.Random(7)
        p = os.path.join(a.work, "uboot_syn.bin")
        open(p, "wb").write(bytes(rng.getrandbits(8) for _ in range(0x10000)) + b"U-Boot 2099.01-x (Jan 01 2099 - 00:00:00)\0" +
                            b"\xff" * 0x2fd6)
        self.uboot["syn"] = p
        self.uboot["sps"] = None
        if a.real and os.path.isfile(os.path.join(a.real, "mtd0_uboot.bin")):
            self.uboot["sps"] = os.path.abspath(os.path.join(a.real, "mtd0_uboot.bin"))   # read in place, never copied

    def env_file(self, env):
        self.n += 1
        p = os.path.join(self.a.work, "env_%d.txt" % self.n)
        open(p, "w", encoding="utf-8").write(env_text(env) if isinstance(env, dict) else env)
        return p

    def host(self, root, uboot=None, env=None, json_out=True):
        args = [self.a.host, "--root", root]
        if uboot:
            args += ["--uboot", uboot]
        if env is not None:
            args += ["--env-text", env]
        if json_out:
            args.append("--json")
        p = subprocess.run(args, capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            return None, p
        if not json_out:
            return p.stdout, p
        try:
            return json.loads(p.stdout), p
        except ValueError:
            return None, p

    def mips(self, root, uboot=None, env=None, json_out=True, extra=(), strace=False, binary=None, cwd=None):
        cmd = [shutil.which(self.a.qemu)] + (["-strace"] if strace else []) + [binary or self.a.mips] + list(extra)
        cmd += ["--root", root, "--uboot", uboot or os.path.join(root, "no-uboot")]
        if env is not None:
            cmd += ["--env-text", env]
        if json_out:
            cmd.append("--json")
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=qenv(), cwd=cwd)
        if not json_out:
            return p.stdout, p
        try:
            return json.loads(p.stdout), p
        except ValueError:
            return None, p


def qenv():
    return dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))


def S(d):
    return (d or {}).get("stick_id", {})


def strip_cost(d):
    s = json.loads(json.dumps(S(d)))
    for k in COST:
        s.pop(k, None)
    s.get("board", {}).get("uboot", {}).pop("dev", None)
    return s


SCEN = []            # (name, tree kwargs, uboot key, env) — every scenario runs on the host core, mips.same_doc reruns them


def scen(R, name, uboot=None, env=None, **tk):
    root = tree(R.a.work, name, **tk)
    ef = R.env_file(env) if env is not None else None
    ub = R.uboot.get(uboot) if uboot else None
    SCEN.append((name, root, ub, ef))
    d, p = R.host(root, ub, ef)
    if d is None:
        check("%s.runs" % name, False, p.stderr[-400:])
    return d


def maker(d):
    m = S(d).get("maker", {})
    return m.get("verdict"), m.get("vendor"), [x["id"] for x in m.get("marks", [])]


# ------------------------------------------------------------------------------------------------ maker / user
def g_maker(R):
    sps = dict(cmdline=SPS_MAP, rec=BOOT + " none a0=80\n")
    d = scen(R, "huawei_factory", env=env_base(gSerial="HWTC" + CAN["gserial"], swlog_0=SWLOG, recordPointer="1",
                                                 sfp_a0_low_128=a0_image()), **sps)
    check("maker.huawei_factory", maker(d) == ("factory", "HWTC", ["gserial", "swlog"]) and
          S(d)["maker"]["name"] == "Huawei" and S(d)["maker"]["gserial_vendor"] == "HWTC" and
          S(d)["maker"]["swlog_version"] == "V8R017C00S201", maker(d))
    d = scen(R, "huawei_gserial_only", env=env_base(gSerial="HWTC" + CAN["gserial"], sfp_a0_low_128=a0_image()), **sps)
    check("maker.probably_gserial", maker(d) == ("probably", "HWTC", ["gserial"]), maker(d))
    d = scen(R, "huawei_swlog_only", env=env_base(swlog_0=SWLOG, sfp_a0_low_128=a0_image()), **sps)
    check("maker.probably_swlog", maker(d) == ("probably", "HWTC", ["swlog"]), maker(d))
    d = scen(R, "huawei_two_swlogs", env=env_base(swlog_0=SWLOG, swlog_1=SWLOG.replace("S201", "S207"),
                                                    sfp_a0_low_128=a0_image()), **sps)
    check("maker.two_swlogs_one_mark", maker(d) == ("probably", "HWTC", ["swlog"]) and S(d)["maker"]["swlog_entries"] == 2,
          maker(d))
    # the G-010S-P env (the dump's KEYS; values synthetic): LOID keys, no stored A0h image, ALCL serial, Source Photonics MAC
    g = env_base(omci_loid=CAN["loid"], omci_lpwd=CAN["lpwd"], nSerial="ALCL" + CAN["nserial"],
                 ethaddr="00:06:b5:" + CAN["mac"], image0_version="3FE56853AOPD39", image_name="openwrt-lantiq-falcon-SFP",
                 preboot=PREBOOT_G010SP)
    d = scen(R, "g010sp", env=g, cmdline=SPS_MAP, rec=BOOT + " chip a0=255\n")
    s = S(d)
    check("maker.g010sp_probably_nokia", maker(d) == ("probably", "ALCL", ["omci_loid"]) and s["maker"]["name"] == "Nokia" and
          s["maker"]["aka"] == "Alcatel-Lucent", maker(d))
    check("board.g010sp_fits_built_for", s.get("board", {}).get("fits") == ["Alcatel-Lucent G-010S-P"] and
          s["board"]["built_for_differs"] is True and s["eeprom"]["verdict"] == "chip" and s["safety"] == "ok",
          (s.get("board", {}).get("fits"), s.get("board", {}).get("built_for_differs"), s.get("eeprom"), s.get("safety")))
    check("user.g010sp_shown", s["user_set"]["nserial_vendor"] == "ALCL" and s["user_set"]["mac_oui"] == "00:06:B5" and
          s["user_set"]["mac_oui_name"] == "Source Photonics" and s["user_set"]["preboot"] == "g010sp" and
          s["user_set"]["eeprom_vendor"] is None, s.get("user_set"))
    d = scen(R, "ma5671a_user_loid", env=env_base(gSerial="HWTC" + CAN["gserial"], omci_loid=CAN["loid"], omci_lpwd=CAN["lpwd"],
                                                    sfp_a0_low_128=a0_image()), **sps)
    check("maker.user_loid_not_a_mark", maker(d) == ("probably", "HWTC", ["gserial"]), maker(d))
    d = scen(R, "fs", env=env_base(nSerial="HWTC" + CAN["nserial"], image0_version="FS v5", image1_version="FS v5",
                                     preboot=PREBOOT_SPS_B, sfp_a0_low_128=a0_image("HUAWEI", "MA5671B")),
             cmdline=SPS_MAP.replace("image0", "linux").replace("(linux)", "(image1)"), rec=BOOT + " none a0=80\n")
    check("maker.fs_unknown", maker(d) == ("unknown", None, []) and S(d)["user_set"]["nserial_vendor"] == "HWTC" and
          S(d)["user_set"]["preboot"] == "sps_b", (maker(d), S(d).get("user_set")))
    d = scen(R, "conflicting", env=env_base(gSerial="HWTC" + CAN["gserial"], omci_loid=CAN["loid"]), **sps)
    check("maker.conflicting", maker(d) == ("conflicting", None, ["gserial", "omci_loid"]) and S(d)["maker"]["name"] is None,
          maker(d))
    d = scen(R, "gserial_other", env=env_base(gSerial="ALCL" + CAN["gserial"], sfp_a0_low_128=a0_image()), **sps)
    check("maker.gserial_other_vendor", maker(d) == ("unknown", None, []) and S(d)["maker"]["gserial_unexpected"] is True and
          S(d)["maker"]["gserial_vendor"] == "ALCL", (maker(d), S(d).get("maker")))
    d = scen(R, "gserial_scrubbed", env=env_base(gSerial="<vendor-sn>", sfp_a0_low_128=a0_image()), **sps)
    check("maker.gserial_unreadable_counts", maker(d) == ("probably", "HWTC", ["gserial"]) and
          S(d)["maker"]["gserial_vendor"] is None, maker(d))
    d = scen(R, "swlog_garbage", env=env_base(swlog_0="2018 Software successfully upgraded. Source version: ????",
                                                swlog_x=SWLOG, sfp_a0_low_128=a0_image()), **sps)
    check("maker.swlog_needs_version", maker(d) == ("unknown", None, []) and S(d)["maker"]["swlog_entries"] == 1, maker(d))
    root = tree(R.a.work, "env_unreadable", **sps)
    SCEN.append(("env_unreadable", root, None, os.path.join(R.a.work, "no-env.txt")))
    d, _ = R.host(root, None, os.path.join(R.a.work, "no-env.txt"))
    check("maker.env_unreadable", d is not None and maker(d) == ("unknown", None, []) and "env_unreadable" in S(d)["errors"] and
          S(d)["env"]["readable"] is False and S(d)["user_set"]["preboot"] is None, S(d).get("errors"))
    # USER-class values never decide (STICK_IDENTIFICATION.md §5 rule 4)
    u = env_base(nSerial="HWTC" + CAN["nserial"], ethaddr="e8:68:19:" + CAN["mac"], image_name="huawei_ma5671a_full",
                 image0_version="V8R017C00S201", image1_version="V8R017C00S207", preboot=PREBOOT_SPS_A,
                 sfp_a0_low_128=a0_image())
    d = scen(R, "user_only", env=u, **sps)
    s = S(d)
    check("user.values_never_decide", maker(d) == ("unknown", None, []), maker(d))
    check("user.values_shown", s["user_set"] == {"nserial_vendor": "HWTC", "nserial_vendor_name": "Huawei", "mac_oui": "E8:68:19",
                                                  "mac_oui_name": "Huawei", "eeprom_vendor": "HUAWEI",
                                                  "eeprom_part_number": "MA5671A", "image_name": "huawei_ma5671a_full",
                                                  "image0_version": "V8R017C00S201", "image1_version": "V8R017C00S207",
                                                  "preboot": "sps_a"}, s.get("user_set"))
    # the text summary (what the logger's BUILD section stores as printed) carries no personal value
    planted = {"nSerial": "QZ9X" + CAN["nserial"], "image_name": "IMGNAMEQZ7", "image0_version": "IMGVERQZ8",
               "image1_version": "IMGVERQZ9"}
    root = tree(R.a.work, "user_text", cmdline=SPS_MAP, rec=BOOT + " none a0=80\n")
    t, p = R.host(root, None, R.env_file(env_base(gSerial="HWTC" + CAN["gserial"], sfp_a0_low_128=a0_image("VENDQZ5", "PNQZ6"),
                                                  **planted)), json_out=False)
    leak = [x for x in list(planted.values()) + ["QZ9X", "VENDQZ5", "PNQZ6", CAN["gserial"]] if t and x in t]
    check("user.text_no_personal", t is not None and not leak and "Maker:   probably Huawei" in t, (leak, (t or p.stderr)[:300]))
    d = scen(R, "user_oddities", env=env_base(nSerial="PT", ethaddr="zz:68:19:00:00:00", preboot="gpio set 3",
                                                sfp_a0_low_128="not base64 at all"), **sps)
    s = S(d)
    check("user.unreadable_values_null", s["user_set"]["nserial_vendor"] is None and s["user_set"]["mac_oui"] is None and
          s["user_set"]["preboot"] == "other" and s["user_set"]["eeprom_vendor"] is None and
          "eeprom_image_undecodable" in s["errors"], s.get("user_set"))


# ------------------------------------------------------------------------------------------------ board
def g_board(R):
    e = env_base(gSerial="HWTC" + CAN["gserial"], sfp_a0_low_128=a0_image())
    rec = BOOT + " none a0=80\n"
    if R.uboot["sps"]:
        d = scen(R, "sps_certain", uboot="sps", env=e, cmdline=SPS_MAP, rec=rec)
        b = S(d).get("board", {})
        check("board.sps_certain", b.get("verdict") == "certain" and b.get("id") == "sps" and b["uboot"]["match"] == "sps" and
              b["flash_map"]["match"] == "sps" and b["uboot"]["release"] == "2011.12-lantiq-gpon-1.2.24" and
              b["uboot"]["bytes"] == 262144 and b["fits"] == ["Huawei MA5671A", "FS GPON-ONU-34-20BI"] and
              b["built_for_differs"] is False, b)
        d = scen(R, "sps_uboot_only", uboot="sps", env=e, cmdline="console=ttyLTQ0", rec=rec)
        b = S(d).get("board", {})
        check("board.sps_uboot_only_likely", b.get("verdict") == "likely" and b.get("id") == "sps" and
              b["flash_map"]["source"] == "none" and b["flash_map"]["match"] is None, b)
        d = scen(R, "sps_uboot_tw_map", uboot="sps", env=e, cmdline=TW_MAP, rec=rec)
        b = S(d).get("board", {})
        check("board.conflicting", b.get("verdict") == "conflicting" and b.get("id") is None and b["uboot"]["match"] == "sps" and
              b["flash_map"]["match"] == "tw" and b["fits"] == [], b)
    else:
        print("SKIP board.sps_* (no device_backup dump: --real) — the tw row covers S1 below")
    d = scen(R, "tw_certain", uboot="tw", env=e, cmdline=TW_MAP, rec=rec)
    b = S(d).get("board", {})
    check("board.tw_certain", b.get("verdict") == "certain" and b.get("id") == "tw" and
          b["uboot"]["release"] == "2011.12-lantiq-gpon-1.2.16-svn24575" and b["flash_map"]["sizes_k"] ==
          [384, 64, 3648, 3648, 384, 64, 2624] and b["built_for_differs"] is True, b)
    d = scen(R, "tw_uboot_sps_map", uboot="tw", env=e, cmdline=SPS_MAP, rec=rec)
    check("board.conflicting_tw_sps", S(d)["board"]["verdict"] == "conflicting", S(d).get("board"))
    d = scen(R, "sps_map_only", env=e, cmdline=SPS_MAP, rec=rec)
    b = S(d).get("board", {})
    check("board.sps_map_only_likely", b.get("verdict") == "likely" and b.get("id") == "sps" and b["uboot"]["read"] is False and
          "uboot_open_failed" in S(d)["errors"], b)
    d = scen(R, "sps_map_hex", env=e, rec=rec,
             cmdline="mtdparts=sflash:0x40000(uboot)ro,0x80000(uboot_env),0x740000(linux),8M(image1)")
    check("board.mtdparts_hex", S(d)["board"]["verdict"] == "likely" and S(d)["board"]["flash_map"]["sizes_k"] ==
          [256, 512, 7424, 8192], S(d).get("board"))
    d = scen(R, "sps_map_last_wins", env=e, rec=rec, cmdline=TW_MAP + " " + SPS_MAP)
    check("board.mtdparts_last_wins", S(d)["board"]["flash_map"]["match"] == "sps", S(d)["board"]["flash_map"])
    d = scen(R, "map_rest", env=e, rec=rec, cmdline="mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(linux),-(image1)")
    check("board.mtdparts_rest_no_match", S(d)["board"]["verdict"] == "unknown" and
          S(d)["board"]["flash_map"]["sizes_k"] == [256, 512, 7424, None], S(d).get("board"))
    d = scen(R, "map_bad", env=e, rec=rec, cmdline="mtdparts=sflash:256q(uboot)")
    check("board.mtdparts_unparsable", S(d)["board"]["verdict"] == "unknown" and "mtdparts_unparsable" in S(d)["errors"] and
          S(d)["board"]["flash_map"]["source"] == "none", (S(d).get("board"), S(d).get("errors")))
    d = scen(R, "unknown_board", uboot="syn", env=e, rec=rec, cmdline="mtdparts=sflash:1024k(boot),15360k(rest)")
    b = S(d).get("board", {})
    check("board.unknown", b.get("verdict") == "unknown" and b.get("id") is None and b["uboot"]["read"] is True and
          b["uboot"]["release"] == "2099.01-x" and b["models"] == [] and b["built_for_differs"] is False, b)
    d = scen(R, "cig_map", env=env_base(), rec=BOOT + " chip a0=255\n", cmdline=CIG_MAP)
    b = S(d).get("board", {})
    check("board.cig_likely", b.get("verdict") == "likely" and b.get("id") == "cig" and b["fits"] == ["Nokia G-010S-A"] and
          b["built_for_differs"] is True, b)
    # upstream's generic model (the one image for every stick, 2026-11-10) names no stick: never "built for another board"
    for nm, cl in (("generic_cig", CIG_MAP), ("generic_tw", TW_MAP), ("generic_sps", SPS_MAP)):
        d = scen(R, nm, env=env_base(), rec=BOOT + " chip a0=255\n", cmdline=cl, model=MODEL_GENERIC)
        b = S(d).get("board", {})
        check("board." + nm + "_built_for_all", b.get("verdict") == "likely" and b["built_for_differs"] is False and
              b.get("built_for") == MODEL_GENERIC.rstrip("\0"), b)
    d = scen(R, "no_cmdline", env=e, rec=rec)
    check("board.no_cmdline", "cmdline_unreadable" in S(d)["errors"] and S(d)["board"]["verdict"] == "unknown",
          S(d).get("errors"))
    d = scen(R, "fits_unmeasured", env=e, cmdline=SPS_MAP, boot=None)
    check("board.fits_all_when_unmeasured", S(d)["board"]["fits"] == ["Huawei MA5671A", "Alcatel-Lucent G-010S-P", "FS GPON-ONU-34-20BI"]
          and S(d)["board"]["built_for_differs"] is False, S(d).get("board"))


# ------------------------------------------------------------------------------------------------ eeprom
def g_eeprom(R):
    e = env_base(gSerial="HWTC" + CAN["gserial"], sfp_a0_low_128=a0_image())
    cases = [
        # name, rec, sfp a0 (None = no file), verdict, basis, record, probe, safety
        ("rec_chip", BOOT + " chip a0=255\n", None, "chip", "boot_probe", "this_boot", "chip", "ok"),
        ("rec_none", BOOT + " none a0=80\n", None, "emulated", "boot_probe", "this_boot", "none", "not_applicable"),
        ("rec_nobus", BOOT + " nobus a0=80\n", None, "not_measured", "boot_probe", "this_boot", "nobus", "not_applicable"),
        ("rec_other_json80", "0000-old none a0=80\n", 80, "emulated", "a0_address", "other_boot", None, "not_applicable"),
        ("rec_other_json255", "0000-old none a0=80\n", 255, "chip", "a0_address", "other_boot", None, "ok"),
        ("json_other_addr", None, 0x52, "not_measured", "none", "absent", None, "not_applicable"),
        ("nothing", None, None, "not_measured", "none", "absent", None, "not_applicable"),
        ("rec_malformed", BOOT + " maybe a0=80\n", 80, "emulated", "a0_address", "malformed", None, "not_applicable"),
        ("rec_bad_a0", BOOT + " chip a0=300\n", None, "not_measured", "none", "malformed", None, "not_applicable"),
        ("collision_rec", BOOT + " chip a0=80\n", None, "chip", "boot_probe", "this_boot", "chip", "collision"),
        ("collision_json", BOOT + " chip a0=255\n", 80, "chip", "boot_probe", "this_boot", "chip", "collision"),
        ("chip_addr_unknown", BOOT + " chip a0=?\n", None, "chip", "boot_probe", "this_boot", "chip", "unknown"),
    ]
    for name, rec, sa0, verdict, basis, record, probe, safety in cases:
        d = scen(R, "ee_" + name, env=e, cmdline=SPS_MAP, rec=rec, sfp=sfp_json(sa0) if sa0 is not None else None)
        ee = S(d).get("eeprom", {})
        got = (ee.get("verdict"), ee.get("basis"), ee.get("record"), ee.get("probe"), S(d).get("safety"))
        check("eeprom.%s" % name, got == (verdict, basis, record, probe, safety), got)
    # W1060: "none" without the stored A0h image (a G-010S-P's env: sudo r674, Daniil's friend) is not "emulated"
    g = env_base(ethaddr="00:06:b5:" + CAN["mac"], nSerial="ALCL" + CAN["nserial"])
    for name, rec, sa0, verdict, basis, safety in (
            ("noimg_rec_none", BOOT + " none a0=80\n", None, "undetermined", "boot_probe", "unknown"),
            ("noimg_json80", None, 80, "undetermined", "a0_address", "unknown"),
            ("noimg_rec_chip", BOOT + " chip a0=255\n", None, "chip", "boot_probe", "ok"),
            ("noimg_rec_nobus", BOOT + " nobus a0=80\n", None, "not_measured", "boot_probe", "not_applicable")):
        d = scen(R, "ee_" + name, env=g, cmdline=SPS_MAP, rec=rec, sfp=sfp_json(sa0) if sa0 is not None else None)
        got = (S(d).get("eeprom", {}).get("verdict"), S(d).get("eeprom", {}).get("basis"), S(d).get("safety"))
        check("eeprom.%s" % name, got == (verdict, basis, safety), got)
    d = scen(R, "ee_noimg_fits", env=g, cmdline=SPS_MAP, rec=BOOT + " none a0=80\n")
    check("eeprom.noimg_fits_every_model", sorted(S(d)["board"]["fits"]) == sorted(S(d)["board"]["models"]) and
          "Alcatel-Lucent G-010S-P" in S(d)["board"]["fits"], S(d).get("board", {}).get("fits"))
    d = scen(R, "ee_img_fits", env=e, cmdline=SPS_MAP, rec=BOOT + " none a0=80\n")
    check("eeprom.img_fits_emulated_models", "Alcatel-Lucent G-010S-P" not in S(d)["board"]["fits"] and
          "Huawei MA5671A" in S(d)["board"]["fits"], S(d).get("board", {}).get("fits"))
    d = scen(R, "ee_no_bootid", env=e, cmdline=SPS_MAP, rec=BOOT + " chip a0=255\n", boot=None)
    check("eeprom.no_boot_id_is_other_boot", S(d)["eeprom"]["record"] == "other_boot" and
          S(d)["eeprom"]["verdict"] == "not_measured", S(d).get("eeprom"))
    d = scen(R, "ee_json_noaddr", env=e, cmdline=SPS_MAP, sfp='{"sfp_i2c":{}}')
    check("eeprom.json_without_addr", "sfp_json_no_eeprom_addr" in S(d)["errors"] and S(d)["eeprom"]["status_a0"] is None,
          S(d).get("errors"))


# ------------------------------------------------------------------------------------------------ corpus
# the maker / EEPROM verdict per tester report: corpus_pins.json (TASKS #715: rows by hand from the design's table, rows added by
# `sid_test.py --pin DIR` — which tester_report.py --file runs — with the core's own evidence)
PINS_FILE = os.path.join(HERE, "corpus_pins.json")


def corpus_pins(path=PINS_FILE):
    """[(compiled match, row)] in file order (the FIRST matching row decides); a malformed file is BROKEN PROBE"""
    try:
        rows = json.load(open(path, encoding="utf-8"))["pins"]
        return [(re.compile(r["match"]), r) for r in rows if r["maker"] and r["eeprom"]]
    except (OSError, ValueError, KeyError, TypeError, re.error) as e:
        broken("%s: %s" % (path, e))


def pin_of(tag, pins):
    return next((r for rx, r in pins if rx.search(tag)), None)


def corpus_env(path):
    t = open(path, encoding="utf-8", errors="replace").read()
    m = re.search(r"^===== fw_printenv \(whole environment[^\n]*\n(.*?)(?=^===== )", t, re.M | re.S)
    c = re.search(r"^===== /proc/cmdline =====\n([^\n]*)", t, re.M)
    if not m or "=" not in m.group(1):
        return None, None
    return m.group(1), (c.group(1) if c else "")


def g_corpus(R):
    if not R.a.tester_logs or not os.path.isdir(R.a.tester_logs):
        check("corpus.present", False, "no --tester-logs directory")
        return
    files = sorted(glob.glob(os.path.join(R.a.tester_logs, "*", "*BUILD.scrubbed.txt")))
    pins = corpus_pins()
    n = 0
    for f in files:
        env, cmd = corpus_env(f)
        if env is None:
            continue
        tag = os.path.basename(os.path.dirname(f))
        row = pin_of(tag, pins)
        if row is None:
            check("corpus.%s.pinned" % tag, False, "a tester report with an env but no pin: file it with "
                  "`port_scoping/scripts/tester_report.py --file` (or `make test-stick_id-pin SID_PIN=%s`)" % tag)
            continue
        n += 1
        got, got_ee, p = corpus_verdicts(R, tag, env, cmd)
        want = row["maker"]
        exp = (want, "HWTC" if want in ("factory", "probably") else None, "likely", "sps")
        check("corpus.%s" % tag, got == exp, (got, exp, (p.stderr or "")[-200:]))
        # W1060: every unit's real probe read "none" (5 of 5 reads failed); with its own env that is "emulated" where the env holds
        # the stored A0h image and "undetermined" on the two G-010S-P-history units (no image: sudo, Daniil's friend)
        check("corpus.%s.eeprom" % tag, got_ee.get("verdict") == row["eeprom"], (got_ee, row["eeprom"]))
    check("corpus.measured", n >= 10, "only %d tester envs found" % n)


def corpus_verdicts(R, tag, env, cmd):
    """the host core over one report's env: ((maker verdict, vendor, board verdict, board id), the eeprom section with the probe
    record `none a0=80`, the first run's process) — and the core's own document as R.last_doc"""
    root = tree(R.a.work, "corpus_" + tag, cmdline=cmd)
    d, p = R.host(root, None, R.env_file(env))
    R.last_doc = S(d)
    got = (S(d).get("maker", {}).get("verdict"), S(d).get("maker", {}).get("vendor"), S(d).get("board", {}).get("verdict"),
           S(d).get("board", {}).get("id"))
    root = tree(R.a.work, "corpus_ee_" + tag, cmdline=cmd, rec=BOOT + " none a0=80\n")
    d2, _p2 = R.host(root, None, R.env_file(env))
    return got, S(d2).get("eeprom", {}) or {}, p


def mark_keys(env):
    """the env keys the reference table's factory marks read (sticks.json marks[].key; a key ending in `_` is a prefix)"""
    marks = json.load(open(os.path.join(HERE, "..", "sticks.json")))["marks"]
    names = [ln.split("=", 1)[0] for ln in env.splitlines() if "=" in ln]
    return sorted({k for k in names for m in marks if m.get("key") and (k == m["key"] or (m["key"].endswith("_") and k.startswith(m["key"])))})


def pin_report(a):
    """TASKS #715: `--pin DIR` — compute the maker / EEPROM verdict of ONE tester report (port_scoping/tester_logs/DIR) with the host
    core, show it and the env keys it rests on, and pin it: a row already matching must agree (else REFUSED, rc 1: a human decides
    whether the core or the pin is wrong); with none, a row for exactly this directory is appended to corpus_pins.json — refused
    (rc 1) when the verdict is one the corpus check cannot hold (a maker verdict other than factory / probably / unknown, a factory
    or probably maker not HWTC, a board not `likely sps`, an EEPROM verdict other than emulated / undetermined, several BUILD files
    that disagree). A report without a whole env needs no pin (rc 0)."""
    R = Runner(a)
    R.last_doc = {}
    d = os.path.join(a.tester_logs, a.pin)
    files = sorted(glob.glob(os.path.join(d, "*BUILD.scrubbed.txt")))
    if not os.path.isdir(d):
        broken("--pin %s: no such tester_logs directory" % a.pin)
    pins = corpus_pins()
    seen = set()
    for f in files:
        env, cmd = corpus_env(f)
        if env is None:
            print("pin %s: %s holds no whole env — no stick_id pin needed" % (a.pin, os.path.basename(f)))
            continue
        got, ee, p = corpus_verdicts(R, a.pin, env, cmd)
        if got[0] is None:
            broken("the host core printed no document for %s: rc %s %s" % (f, p.returncode, (p.stderr or "")[-300:]))
        mk = R.last_doc.get("maker", {}) or {}
        ev = {"marks": [m.get("text") for m in mk.get("marks") or []], "gserial_vendor": mk.get("gserial_vendor"),
              "swlog_entries": mk.get("swlog_entries"), "env_keys": mark_keys(env), "board": "%s %s" % (got[2], got[3])}
        print("pin %s: maker %s (vendor %s), board %s %s, eeprom %s — rests on: marks %s; env keys %s; gSerial vendor %s; "
              "swlog entries %s" % (a.pin, got[0], got[1], got[2], got[3], ee.get("verdict"), ev["marks"] or "none",
                                    ev["env_keys"] or "none", ev["gserial_vendor"], ev["swlog_entries"]))
        seen.add((got[0], ee.get("verdict"), json.dumps(ev, sort_keys=True)))
        why = []
        if got[0] not in ("factory", "probably", "unknown"):
            why.append("maker verdict %r" % got[0])
        if got[0] in ("factory", "probably") and got[1] != "HWTC":
            why.append("a %s maker %r (the corpus check holds HWTC only)" % (got[0], got[1]))
        if got[2:] != ("likely", "sps"):
            why.append("board %s %s (the corpus check holds `likely sps`)" % got[2:])
        if ee.get("verdict") not in ("emulated", "undetermined"):
            why.append("eeprom verdict %r" % ee.get("verdict"))
        if why:
            print("pin %s: REFUSED — cannot be decided automatically: %s" % (a.pin, "; ".join(why)))
            return 1
    if not seen:
        return 0
    if len(seen) > 1:
        print("pin %s: REFUSED — its BUILD files disagree: %s" % (a.pin, sorted(x[:2] for x in seen)))
        return 1
    maker, eev, evj = seen.pop()
    row = pin_of(a.pin, pins)
    if row is not None:
        if (row["maker"], row["eeprom"]) == (maker, eev):
            print("pin %s: already pinned by row %r (%s, %s) — agrees" % (a.pin, row["match"], maker, eev))
            return 0
        print("pin %s: REFUSED — row %r pins (%s, %s), the core says (%s, %s): a human decides which is wrong"
              % (a.pin, row["match"], row["maker"], row["eeprom"], maker, eev))
        return 1
    doc = json.load(open(PINS_FILE, encoding="utf-8"))
    doc["pins"].append({"match": "^%s$" % re.escape(a.pin), "maker": maker, "eeprom": eev, "filed": a.pin,
                        "evidence": json.loads(evj)})
    tmp = PINS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    os.replace(tmp, PINS_FILE)
    print("pin %s: row added to %s (maker %s, eeprom %s)" % (a.pin, os.path.relpath(PINS_FILE, TOP), maker, eev))
    return 0


# ------------------------------------------------------------------------------------------------ mips
def strace_lines(err):
    return [l for l in err.splitlines() if re.match(r"^\d+ \w+\(", l)]


def g_mips(R):
    bad = []
    for name, root, ub, ef in SCEN:
        dh, _ = R.host(root, ub, ef)
        dm, pm = R.mips(root, ub, ef)
        if dm is None or pm.returncode != 0 or strip_cost(dm) != strip_cost(dh):
            bad.append((name, pm.returncode, pm.stderr[-200:]))
        th, _ = R.host(root, ub, ef, json_out=False)
        tm, pt = R.mips(root, ub, ef, json_out=False)
        if pt.returncode != 0 or th != tm:
            bad.append((name, "text", pt.returncode))
    check("mips.same_doc", not bad and len(SCEN) > 20, bad[:4])
    # the env layer: a redundant image (copy 1 newer by U-Boot's rule: flags 0/1) = the same verdicts as the text
    env = env_base(gSerial="HWTC" + CAN["gserial"], swlog_0=SWLOG, sfp_a0_low_128=a0_image(), ethaddr="e8:68:19:" + CAN["mac"])
    old = env_base(sfp_a0_low_128=a0_image())
    w = R.a.work
    open(os.path.join(w, "env0.bin"), "wb").write(env_image(old, flag=0))
    open(os.path.join(w, "env1.bin"), "wb").write(env_image(env, flag=1))
    cfg = os.path.join(w, "fw_env.config")
    # RELATIVE device paths (run with cwd = the work dir): the env layer keeps a device path in 96 bytes (uenv_dev.path)
    open(cfg, "w").write("env0.bin 0x0 0x10000 0x10000\nenv1.bin 0x0 0x10000 0x10000\n")
    lock = os.path.join(w, "fw_printenv.lock")
    root = tree(w, "uenv", cmdline=SPS_MAP, rec=BOOT + " none a0=80\n")
    ub = R.uboot["sps"] or R.uboot["tw"]
    du, pu = R.mips(root, ub, None, extra=["--env-config", cfg, "--env-lock", lock], strace=True, cwd=w)
    dt, _ = R.mips(root, ub, R.env_file(env))
    su, st = strip_cost(du), strip_cost(dt)
    if su:
        su["env"].pop("source", None)
        su["env"].pop("entries", None)
    if st:
        st["env"].pop("source", None)
        st["env"].pop("entries", None)
    diff = sorted(k for k in set(su or {}) | set(st or {}) if (su or {}).get(k) != (st or {}).get(k))
    check("mips.uenv_path", du is not None and pu.returncode == 0 and su == st and S(du)["env"]["source"] == "uenv" and
          S(du)["maker"]["verdict"] == "factory",
          (pu.returncode, pu.stderr[-300:] if du is None else [(k, (su or {}).get(k), (st or {}).get(k)) for k in diff]))
    sl = strace_lines(pu.stderr)
    opens = [l for l in sl if re.search(r" open(at)?\(", l)]
    rw = [l for l in opens if re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)", l) and "fw_printenv.lock" not in l]
    writes = [l for l in sl if re.search(r" (write|writev|pwrite64|pwritev)\((\d+)", l) and not re.search(r" (write|writev)\(1,", l)]
    forbidden = [l for l in sl if re.search(r" (ioctl|unlink|unlinkat|rename|renameat2?|mkdir|mkdirat|ftruncate64|truncate64|"
                                            r"fsync|mount|umount2?|chmod|fchmod)\(", l)]
    check("mips.readonly", du is not None and len(sl) > 10 and not rw and not writes and not forbidden and
          any("env1.bin" in l for l in opens), {"rw": rw[:3], "writes": writes[:3], "forbidden": forbidden[:3], "n": len(sl)})
    rcs = []
    for args in (["--bogus"], ["--root"], ["x"]):
        p = subprocess.run([shutil.which(R.a.qemu), R.a.mips] + args, capture_output=True, text=True, timeout=60, env=qenv())
        rcs.append((args, p.returncode, p.stdout == "", "usage: stick_id" in p.stderr))
    check("mips.usage", all(rc == 2 and e and u for _, rc, e, u in rcs), rcs)
    name, root, ub, ef = SCEN[0]
    do, po = R.mips(root, ub, ef, binary=R.a.omng, extra=["stick_id"])
    dm, _ = R.mips(root, ub, ef)
    check("mips.omng_dispatch", do is not None and strip_cost(do) == strip_cost(dm), po.stderr[-300:])
    t, _ = R.mips(root, ub, ef, json_out=False)
    check("mips.text_summary", t.startswith("Board:   ") and "EEPROM:  " in t and "Maker:   factory: Huawei" in t and
          "never decides" in t, t[:600])


# ------------------------------------------------------------------------------------------------ d12
PERSONAL_PLANT = {"nSerial": "QZ9X" + CAN["nserial"], "image_name": "IMGNAMEQZ7", "image0_version": "IMGVERQZ8",
                  "image1_version": "IMGVERQZ9", "sfp_a0_low_128": None}


def g_d12(R):
    env = env_base(gSerial="HWTC" + CAN["gserial"], swlog_0=SWLOG, ethaddr="e8:68:19:" + CAN["mac"],
                   omci_loid=CAN["loid"], omci_lpwd=CAN["lpwd"], nSerial=PERSONAL_PLANT["nSerial"],
                   image_name=PERSONAL_PLANT["image_name"], image0_version=PERSONAL_PLANT["image0_version"],
                   image1_version=PERSONAL_PLANT["image1_version"], sfp_a0_low_128=a0_image("VENDQZ5", "PNQZ6"))
    root = tree(R.a.work, "d12", cmdline=SPS_MAP, rec=BOOT + " none a0=80\n", sfp=sfp_json(80))
    ub = R.uboot["sps"] or R.uboot["tw"]
    ef = R.env_file(env)
    d, p = R.mips(root, ub, ef)
    if d is None:
        check("d12.doc", False, p.stderr[-300:])
        return
    f = os.path.join(R.a.work, "d12_doc.json")
    open(f, "w").write(p.stdout)
    canaries = [CAN["gserial"], CAN["nserial"], CAN["mac"], CAN["npw"], CAN["goi"], CAN["loid"], CAN["lpwd"]]
    errs = SC.validate_doc(d, "stick_id", canaries)
    check("d12.schema_canaries", not errs, errs[:4])
    planted = ["QZ9X", "IMGNAMEQZ7", "IMGVERQZ8", "IMGVERQZ9", "VENDQZ5", "PNQZ6"]
    check("d12.personal_present_on_unit", all(x in p.stdout for x in planted), [x for x in planted if x not in p.stdout])
    nc = SC.strip_personal(json.loads(p.stdout), "stick_id", keep_personal=False)
    nct = json.dumps(nc)
    check("d12.strip_no_consent", not any(x in nct for x in planted) and S(nc)["maker"]["verdict"] == "factory" and
          S(nc)["board"]["verdict"] in ("certain", "likely") and S(nc)["user_set"].get("mac_oui") == "E8:68:19",
          [x for x in planted if x in nct])
    kc = json.dumps(SC.strip_personal(json.loads(p.stdout), "stick_id", keep_personal=True))
    check("d12.strip_consent_keeps", all(x in kc for x in planted), [x for x in planted if x not in kc])
    strip = os.path.join(os.path.dirname(R.a.mips), "omng_strip")
    if os.path.exists(strip):
        q = subprocess.run([shutil.which(R.a.qemu), strip, SCHEMA, "stick_id", f], capture_output=True, text=True, timeout=60,
                           env=qenv())
        try:
            same = json.loads(q.stdout) == nc
        except ValueError:
            same = False
        check("d12.omng_strip_no_consent", q.returncode == 0 and not any(x in q.stdout for x in planted) and same,
              (q.returncode, q.stdout[:300], q.stderr[-200:]))
    else:
        check("d12.omng_strip_present", False, strip)
    t, pt = R.mips(root, ub, ef, json_out=False)
    leak = [x for x in planted + canaries if x in t]
    check("d12.text_summary_diagnostic_only", pt.returncode == 0 and not leak and "Maker:   factory: Huawei" in t, (leak, t[:400]))


def g_fuzz(R):
    name, root, ub, ef = SCEN[0]
    p = subprocess.run([R.a.host, "--fuzz", "3000", "--root", root, "--env-text", ef] + (["--uboot", ub] if ub else []),
                       capture_output=True, text=True, timeout=600)
    check("fuzz.host_core", p.returncode == 0 and "fuzz ok 3000" in p.stdout, (p.returncode, p.stderr[-400:]))


def json_only(a):
    R = Runner(a)
    env = env_base(gSerial="HWTC" + CAN["gserial"], swlog_0=SWLOG, ethaddr="e8:68:19:" + CAN["mac"], omci_loid=CAN["loid"],
                   sfp_a0_low_128=a0_image(), nSerial="HWTC" + CAN["nserial"])
    root = tree(a.work, "json", cmdline=SPS_MAP, rec=BOOT + " none a0=80\n")
    d, p = R.mips(root, R.uboot["tw"], R.env_file(env))
    if d is None or p.returncode != 0:
        broken("the applet printed no document: rc %s %s" % (p.returncode, p.stderr[-300:]))
    out = os.path.join(a.status_json, "stick_id")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "stick_id.json"), "w").write(p.stdout)
    can = [CAN["gserial"], CAN["nserial"], CAN["mac"], CAN["npw"], CAN["goi"], CAN["loid"]]
    open(os.path.join(out, "stick_id.canaries"), "w").write("".join(c + "\n" for c in can))
    errs = SC.validate_doc(d, "stick_id", can)
    print("%s schema.status_json %s" % ("PASS" if not errs else "FAIL", errs[:3]))
    return 0 if not errs else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host")
    ap.add_argument("--mips")
    ap.add_argument("--omng")
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--work", required=True)
    ap.add_argument("--tester-logs")
    ap.add_argument("--real")
    ap.add_argument("--only")
    ap.add_argument("--json-only", action="store_true")
    ap.add_argument("--status-json")
    ap.add_argument("--pin", metavar="DIR", help="pin ONE tester report's stick_id verdict (TASKS #715; needs --host, --tester-logs)")
    a = ap.parse_args()
    a.work = os.path.abspath(a.work)
    os.makedirs(a.work, exist_ok=True)
    # W912: every scenario path goes through a SHORT symlink, so the verdict does not depend on where the tree lives — in a git
    # worktree the work dir is long enough that stick_id's 160-byte --uboot buffer (g_dev) cut `<root>/no-uboot` to a directory
    # prefix (open() of a directory succeeds, so mips said uboot_too_big where the host said uboot_open_failed: mips.same_doc)
    link = "/tmp/sid_test.%d" % os.getpid()
    if os.path.lexists(link):
        os.unlink(link)
    os.symlink(a.work, link)
    import atexit
    atexit.register(lambda: os.path.lexists(link) and os.unlink(link))
    a.work = link
    if a.pin:
        if not a.host or not os.access(a.host, os.X_OK) or not a.tester_logs:
            broken("--pin needs --host and --tester-logs")
        return pin_report(a)
    if a.json_only:
        if not (a.mips and a.status_json):
            broken("--json-only needs --mips and --status-json")
        return json_only(a)
    groups = (a.only or "maker,board,eeprom,user,corpus,mips,d12,fuzz").split(",")
    if not a.host or not os.access(a.host, os.X_OK):
        broken("no host core (--host)")
    if any(g in groups for g in ("mips", "d12")) and (not a.mips or not shutil.which(a.qemu)):
        broken("the mips groups need --mips and qemu")
    R = Runner(a)
    if any(g in groups for g in ("mips", "fuzz")):             # they rerun the scenarios: build them first
        groups = list(dict.fromkeys(["maker", "board", "eeprom"] + groups))
    if "maker" in groups or "user" in groups:
        g_maker(R)
    if "board" in groups:
        g_board(R)
    if "eeprom" in groups:
        g_eeprom(R)
    if "corpus" in groups:
        g_corpus(R)
    if "mips" in groups:
        g_mips(R)
    if "d12" in groups:
        g_d12(R)
    if "fuzz" in groups:
        g_fuzz(R)
    if RESULTS["n"] == 0:
        broken("no check ran")
    print("sid_test: %d checks, %d FAIL%s" % (RESULTS["n"], RESULTS["fail"],
                                             (" (" + ", ".join(RESULTS["failed"][:12]) + ")") if RESULTS["fail"] else ""))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
