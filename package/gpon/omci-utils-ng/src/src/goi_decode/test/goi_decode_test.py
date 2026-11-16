#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""goi_decode_test.py — `omng goi_decode` (TASKS #539, port_scoping/a4_specs/W630_goi_config_decode.md).

    goi_decode_test.py --host <build/host/gd_host> --mips <build/mips/goi_decode> --omng <build/mips/omng> --qemu Q
                       --optic <vendor optic CLI> --defaults <goi_defaults> --stock2 <unpacked/stock2>
                       --plugin <luci.gpon> --acl <luci-app-gpon.json> --ucode-root <rootfs with usr/bin/ucode>
                       --work <dir> [--only GROUP,...]

Every calibration used here is SYNTHETIC (built now, invented numbers, the units' archive format via config_onu's
gen_vectors); a unit's own values never enter a committed file. Check groups (each check is named):
  table.*   the descriptor table against the VENDOR BINARIES: every "section.key" string the stock optic CLI reads is
            described and nothing else (key_set); every field's `cli` address is an MIPS16 `lw a1/a0, <pool>` whose pool
            word points at that very key string (cli_addr); every setter/ctrl pair is a store to that optic_control offset
            inside that oracle function (setter_store, llvm-objdump-18 over port_scoping/oracle_751/ko/mod_optic.ko)
  conv.*    gd_convert on ~4000 decimal/hex strings x the six conversions against a model of the CLI's double arithmetic
            (strtod of the 18 significant digits gd_parse_num keeps, then v * num / den or round(v * num), then the clamps),
            plus decimals just below a dyadic boundary, where that double differs from the exact rational value
            (conv.exact_frontier: the vectors must reach that class, and only there may the exact model disagree)
  doc.*     synthetic calibrations through the real archive format: the CLI parser (quoting forms, comments, long
            lines), defaults-then-goi_config overlay, exact section.key lookup (the ignored/read_as report), the
            sanitizer (version defaults, zero / int16 / over-current removal, V0K_Tref), the dcdc_apd migration,
            VAPD_enable, the previous-slot rule (RogueAlarm_* from TransmitLevelCheckInterval on the VENDOR goi_defaults —
            ours moved them to global, doc.rogue_global_shipped, W644 —, an undefined slot after a
            clobber), the legacy LosThreshold, every field's wire value against a Python model of the CLI, the tables,
            the rx block, the live temptable parser on text printed with the ORACLE's format strings, the rx_cfg block
  robust.*  bad values (garbage, truncated, bad gzip/tar), no defaults, NUL bytes, empty files: a document, never a crash
  mips.*    the applet under qemu: the same document as the host on the same inputs, `omng goi_decode`, usage rc 2,
            --env through a fake fw_env.config, read-only by `qemu -strace` (no open for writing but its lock, no ioctl,
            no write but fd 1)
  rpc.*     luci.gpon's GOI-DECODE block in the target ucode under qemu (stub applet): ok / garbage / timeout / argv,
            the ACL (read only), the block never writes
rc 0 all passed · 1 a check failed · 2 BROKEN PROBE (a tool or an input missing: nothing was measured)
LIMITS: the conversion model is Python's IEEE double with a correctly rounded strtod (musl's, as ours links); the vendor's
uClibc strtod may be 1 ulp off for a long decimal, which this model cannot see (tools/vendor_exec_diff cases/optic.py runs
the vendor ELF itself on the boundary vectors). The doc.* wire model is exact rational: its clean vectors never come near
a boundary. The setter check covers direct stores only (the MPD per-power-level arrays and transmit_power are stored through a computed
base and are listed as exempt). Unit dumps are NOT read here.
"""
import argparse, json, math, os, random, re, shutil, struct, subprocess, sys, zlib
from fractions import Fraction


def _qemu_target_dir():
    """omci-utils-ng/tools (qemu_target.py), walking up from this file: a COPY of it under build/scratch finds it too (W1257)"""
    d = os.path.dirname(os.path.realpath(__file__))
    while True:
        for t in ("tools", "omci-utils-ng/tools"):
            if os.path.isfile(os.path.join(d, t, "qemu_target.py")):
                return os.path.join(d, t)
        if d == os.path.dirname(d):
            sys.exit("BROKEN PROBE: no tools/qemu_target.py above " + os.path.realpath(__file__))
        d = os.path.dirname(d)


sys.path.insert(0, _qemu_target_dir())
import qemu_target  # noqa: E402  (the image's library path under a qemu prefix — Arch's /lib is x86, 2026-11-11)

# W909 (TASKS #658, W903 F3): luci.gpon's on-demand blocks (this test's among them) live in ONE module beside the plugin
# (root/usr/share/ucode/luci/gpon_tools.uc, the plugin's TOOLS_LIB). The test works on both as one text (TOOLS_SEP between: its
# block and PATHS lines are found wherever they live) and writes them back as a pair, the plugin's TOOLS_LIB pointed at the copy.
TOOLS_SEP = "\n// @@ luci.gpon TOOLS module @@\n"


def plugin_text(plugin):
    t = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(plugin)), "../../ucode/luci/gpon_tools.uc"))
    p = open(plugin, encoding="utf-8").read()
    return p + TOOLS_SEP + open(t, encoding="utf-8").read() if os.path.isfile(t) else p


def write_plugin(text, path):
    if TOOLS_SEP in text:
        p, t = text.split(TOOLS_SEP, 1)
        open(path + ".tools.uc", "w", encoding="utf-8").write(t)
        p, n = re.subn(r"^const TOOLS_LIB = [^\n]*;$", lambda m: "const TOOLS_LIB = %s;" % json.dumps(path + ".tools.uc"), p, flags=re.M)
        if n != 1:
            raise RuntimeError("the plugin's TOOLS_LIB line is not exactly once")
        text = p
    open(path, "w", encoding="utf-8").write(text)
    return path

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(HERE, "..", "..", "config_onu", "test"))
from gen_vectors import make_tar, gz, envelope  # noqa: E402

FAILS = []


class Broken(Exception):
    pass


def check(name, cond, detail=""):
    if not cond:
        FAILS.append(name)
        print("FAIL %s %s" % (name, str(detail)[:600]))
    else:
        print("ok   %s" % name)
    return cond


# ------------------------------------------------------------------------------------------------ the inputs
MEMBERS = ["etc/optic/goi_table_laser_ref_base.csv", "etc/optic/goi_table_laser_ref.csv", "etc/optic/goi_table_vapd_bd.csv",
           "etc/optic/goi_age", "etc/config/goi_config"]


def laser_csv(rows, unit="mA"):
    return ("# Do not change the Type identifier!;;;\nType=LASER_REF;;;\n# Temp [K]; Ith [%s]; SE [uW/mA]; age [s]\n" % unit +
            "".join("%s;%s;%s;%s\n" % r for r in rows))


def vapd_csv(rows):
    return "# do not change Type;\nType=VAPD_BD;\n# Temp; Vref [V]\n" + "".join("%s;%s\n" % r for r in rows)


def uci(sections):
    """sections: [(name, [(key, value, quoting)])] in uci export style"""
    out = []
    for name, opts in sections:
        out.append("\nconfig goi '%s'\n" % name)
        for o in opts:
            k, v = o[0], o[1]
            q = o[2] if len(o) > 2 else "'"
            if q == "'":
                out.append("\toption %s '%s'\n" % (k, v))
            elif q == '"':
                out.append('\toption "%s" "%s"\n' % (k, v))
            elif q == "k'":
                out.append("\toption '%s' '%s'\n" % (k, v))
            else:
                out.append("\toption %s %s\n" % (k, v))
    return "".join(out)


def value_of(cfg_text, laser=None, base=None, vapd=None, age="0"):
    mem = [(MEMBERS[0], base or laser_csv([(305, "6.250", "121.500", 0)], "uA")),
           (MEMBERS[1], laser or laser_csv([(305, "6.250", "121.500", 0)])),
           (MEMBERS[2], vapd or vapd_csv([(310, "41.250")])),
           (MEMBERS[3], age), (MEMBERS[4], cfg_text)]
    return envelope(gz(make_tar(mem)))


# vector A: "like a unit" (invented numbers), P0_0/P1_0 under transmitter (read nowhere), every quoting form
CFG_A = uci([
    ("global", [("CalibrationTimestamp", "2020-01-02T03:04; script V7.6.4; OCAL V7.5.1; FW V7.5.3")]),
    ("ranges", []), ("temperature_tables", [("VAPD_scal_ref_low", "0.051"), ("VAPD_scal_ref_high", "0.043")]),
    ("dcdc_apd", []), ("transmitter", [("P0_0", "181"), ("P1_0", "3511")]), ("transmit_power", []),
    ("monitor", [("TiaGain_PL0", "1"), ("MPD_Calibration_PL0", "3"), ("TiaGain_PL1", "2", '"'), ("MPD_Calibration_PL1", "2"),
                 ("TiaGain_PL2", "3", "k'"), ("MPD_Calibration_PL2", "2", "bare"),
                 ("Dcalref0_PL0", "3001"), ("Dcalref1_PL0", "2987"), ("Dcalref0_PL1", "1201"), ("Dcalref1_PL1", "1188"),
                 ("Dcalref0_PL2", "1199"), ("Dcalref1_PL2", "1171"), ("Dref0_PL0", "121"), ("Dref1_PL0", "951"),
                 ("MPDxt_PL0", "1.40625"), ("Imodref_PL0", "27.123456789"), ("Dref0_PL1", "211"), ("Dref1_PL1", "1801"),
                 ("MPDxt_PL1", "-4.998046875"), ("Imodref_PL1", "15.5"), ("Dref0_PL2", "149"), ("Dref1_PL2", "930"),
                 ("MPDxt_PL2", "5.501953125"), ("Imodref_PL2", "7.501953125")]),
    ("measurement", [("V0K_Tref", "1255"), ("Tscal_ref", "0.4875"), ("RSSI_1490dark_ref", "0.0006103515625"),
                     ("RSSI_1490scal_ref", "0.1100006103515625"), ("RSSI_1490parabolic_ref", "0.2")]),
    ("omu", []), ("bosa", [("LoopMode", "2")]), ("fcsi", [("GVS", "0xf653")])])

# vector B: an old OCAL, sanitizer fodder, quoting oddities, comments
CFG_B = ("# a comment line\n" + uci([
    ("global", [("CalibrationTimestamp", "2015-05-05T05:05; script V7.0.1; OCAL V7.0.3; FW V7.0.2")]),
    ("monitor", [("Dcalref0_PL0", "0"), ("Dcalref1_PL0", "3000"), ("Dref1_PL2", "40000"), ("Dref0_PL2", "12.5"),
                 ("Dref0_PL1", "-32768")]),
    ("ranges", [("Overcurrent_Ibias_Thr", "78.5"), ("Overcurrent_Imod_Thr", "95"), ("Ibias_Max", "45.5 mA", "bare")]),
    ("measurement", [("Tscal_ref", "0.5")]),
    ("transmit_power", [("P0_1", "-12"), ("P1_1", "70000")]),
    ("bosa", [("LosThreshold_set", "0.00000001"), ("LosThreshold_clear", "0.0000001"), ("LosThreshold", "0.0005")]),
    ("temperature_tables", [("VAPD_offset", "2.5"), ("VAPD_scal_ref", "0.06")]),
]) + "\toption orphan 'x'\nnot a statement at all\n" + "\toption " + "L" * 600 + " 'cut'\n")

# vector C: not calibrated (no Dcalref*/Dref*), and no goi_defaults given at all
CFG_C = uci([("global", [("CalibrationTimestamp", "")]), ("monitor", [("TiaGain_PL0", "1")]), ("fcsi", [("GVS", "0xF653")])])


# ------------------------------------------------------------------------- an independent model of the CLI
CFG_RX = [re.compile(r'config "goi" "([^"]{1,63})'), re.compile(r"config 'goi' '([^']{1,63})"),
          re.compile(r'config goi\s*"([^"]{1,63})'), re.compile(r"config goi\s*'([^']{1,63})"), re.compile(r"config goi\s*(\S{1,63})")]
OPT_RX = [re.compile(r'\s*option\s*"([^"]{1,63})"\s*"([^"]{1,63})'), re.compile(r'\s*option\s*(\S{1,63})\s*"([^"]{1,63})'),
          re.compile(r"\s*option\s*'([^']{1,63})'\s*'([^']{1,63})"), re.compile(r"\s*option\s*(\S{1,63})\s*'([^']{1,63})"),
          re.compile(r"\s*option\s*(\S{1,63})\s*(\S{1,63})")]


def cli_load(text, table, src):
    sect = ""
    lines = []
    for raw in text.splitlines(True):
        while len(raw) > 511:
            lines.append(raw[:511])
            raw = raw[511:]
        lines.append(raw)
    for line in lines:
        line = line.replace("\0", " ")
        if re.match(r"\s*#\s*\S", line) or line == "\n":
            continue
        m = None
        for rx in CFG_RX:
            m = rx.match(line)
            if m:
                sect = m.group(1)
                break
        if m:
            continue
        for rx in OPT_RX:
            m = rx.match(line)
            if m:
                table["%s.%s" % (sect, m.group(1))] = (m.group(2), src)
                break


NUM = re.compile(r"\s*([+-]?)(0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")


def frac(s):
    if s is None:
        return None
    m = NUM.match(s)
    if not m:
        return Fraction(0)
    t = m.group(2)
    v = Fraction(int(t, 16)) if t[:2].lower() == "0x" else Fraction(t)
    return -v if m.group(1) == "-" else v


def trunc(x):
    return int(x)  # Fraction: toward zero


def rnd(x):
    return int(x + Fraction(1, 2)) if x >= 0 else -int(-x + Fraction(1, 2))


def conv(v, kind, num=1, den=1):
    if kind in ("U", "S"):
        num = den = 1
    x = v * num / den
    q = rnd(x) if kind in ("R", "RS") else trunc(x)
    if kind in ("U", "M", "R"):
        if v < 0:
            return 0
        return min(q, 0xffffffff)
    return max(min(q, 0x7fffffff), -0x80000000) & 0xffffffff


def dval(s):
    """the double gd_value gives: strtod's prefix, its first 18 significant digits kept (later ones truncated)"""
    m = NUM.match(s or "")
    if not m:
        return 0.0
    t = m.group(2)
    if t[:2].lower() == "0x":
        v = float(int(t, 16))
    else:
        mant, _, ex = t.lower().partition("e")
        ip, _, fp = mant.partition(".")
        digits, e10 = (ip + fp).lstrip("0"), int(ex or 0) - len(fp)
        if len(digits) > 18:
            e10 += len(digits) - 18
            digits = digits[:18]
        v = float("%se%d" % (digits or "0", e10))
    return -v if m.group(1) == "-" else v


def dconv(v, kind, num=1, den=1):
    """gd_convert's arithmetic on the double v: (v * num) / den, or C round(v * num), then __fixuns/__fixdfsi"""
    if kind in ("U", "S"):
        num = den = 1
    if kind in ("R", "RS"):
        x = v * num
        r = math.floor(abs(x))
        x = math.copysign(r + (1 if abs(x) - r >= 0.5 else 0), x)
    else:
        x = v * num / den if kind == "M" else v
    if kind in ("U", "M", "R"):
        return 0 if x < 0 else 0xffffffff if x >= 4294967296.0 else int(x)
    return 0x7fffffff if x >= 2147483648.0 else 0x80000000 if x <= -2147483649.0 else int(x) & 0xffffffff


def below_dyadic(r, n):
    """decimals just below k / 2^m (by 10^-17..10^-24): the exact value and the nearest double fall on two sides"""
    out = []
    for _ in range(n):
        m, k, d = r.choice([6, 8, 9, 11, 14, 17]), r.randrange(1, 1 << 20), r.randrange(17, 25)
        f = Fraction(k, 2 ** m) - Fraction(1, 10 ** d)
        ip, fp = divmod(f.numerator * 10 ** d // f.denominator, 10 ** d)
        out.append("%d.%s" % (ip, str(fp).rjust(d, "0")))
    return out


# --------------------------------------------------------------------------------------------- the tools
def run_host(a, args, timeout=60):
    p = subprocess.run([a.host] + args, capture_output=True, text=True, timeout=timeout)
    return p


def host_doc(a, work, name, value=None, cfg=None, defaults=True, age=None, tabs=None, proc=None, rx=None, source="file"):
    args = ["--source", source]
    if value is not None:
        f = os.path.join(work, name + ".value")
        open(f, "w").write(value)
        args += ["--value", f]
    if cfg is not None:
        f = os.path.join(work, name + ".cfg")
        open(f, "w").write(cfg)
        args += ["--cfg", f]
    if defaults:
        args += ["--defaults", a.defaults]
    if age is not None:
        f = os.path.join(work, name + ".age")
        open(f, "w").write(age)
        args += ["--age", f]
    for k, t in (tabs or {}).items():
        f = os.path.join(work, "%s.tab%d" % (name, k))
        open(f, "w").write(t)
        args += ["--tab", str(k), f]
    if proc is not None:
        f = os.path.join(work, name + ".proc")
        open(f, "w").write(proc)
        args += ["--proc", f]
    if rx is not None:
        args += ["--rx", rx]
    p = run_host(a, args)
    if p.returncode != 0:
        return None, p
    try:
        return json.loads(p.stdout), p
    except ValueError:
        return None, p


# ======================================================================================== table.* (binaries)
def strings_of(path):
    b = open(path, "rb").read()
    out = {}
    for m in re.finditer(rb"[\x20-\x7e]{3,}\x00", b):
        out[m.start()] = m.group()[:-1].decode()
    return b, out


def group_table(a, fields):
    b, strs = strings_of(a.optic)
    keys = set()
    for s in strs.values():
        if re.fullmatch(r"[a-z_]+\.[A-Za-z0-9_]+(%d)?[A-Za-z0-9_]*", s) and not s.endswith(".csv"):
            if "%d" in s:
                for pl in range(3):
                    keys.add(s.replace("%d", str(pl)))
            else:
                keys.add(s)
    keys.add("LaserAge")
    # keys the CLI reads only in its sanitizer / legacy branches (W630 §3.2): not wire fields, documented there
    legacy = {"temperature_tables.Tref", "temperature_tables.VAPD_bd_ref", "temperature_tables.VAPD_offset",
              "temperature_tables.VAPD_ext_inductivity", "temperature_tables.VAPD_ext_supply",
              "temperature_tables.VAPD_efficiency", "temperature_tables.VAPD_current_limit",
              "monitor.Dcalref0_PL0"}  # (the last one is also a field; harmless in a set)
    ids = {f["id"] for f in fields}
    check("table.key_set", (keys - legacy) <= ids and ids <= keys, ("undescribed", sorted((keys - legacy) - ids),
                                                                     "not a CLI key", sorted(ids - keys)))
    # cli addresses: MIPS16 lw rx, imm(pc) [extended or not] whose pool word points at the key string
    base = 0x400000

    def u16(va):
        return struct.unpack(">H", b[va - base:va - base + 2])[0]

    def u32(va):
        return struct.unpack(">I", b[va - base:va - base + 4])[0]

    def cstr(va):
        o = va - base
        e = b.index(b"\0", o)
        return b[o:e].decode("latin1")

    bad = []
    for f in fields:
        at = int(f["cli"], 16)
        if not at:
            bad.append((f["id"], "no address"))
            continue
        i0 = u16(at)
        if i0 >> 11 == 0x1e:                                   # EXTEND
            i1 = u16(at + 2)
            if i1 >> 11 != 0x16:
                bad.append((f["id"], "not lwpc", hex(i1)))
                continue
            imm = ((i0 & 0x1f) << 11) | (((i0 >> 5) & 0x3f) << 5) | (i1 & 0x1f)
            if imm & 0x8000:
                imm -= 0x10000
            pool = (at & ~3) + imm
        elif i0 >> 11 == 0x16:
            pool = (at & ~3) + ((i0 & 0xff) << 2)
        else:
            bad.append((f["id"], "not lwpc", hex(i0)))
            continue
        s = cstr(u32(pool))
        want = f["id"]
        if re.search(r"_PL[0-2]$|_[0-2]$", want) and (want.startswith("monitor.") or want.startswith("transmit_power.")):
            want = want[:-1] + "%d"
        if s != want:
            bad.append((f["id"], f["cli"], s))
    check("table.cli_addr", not bad, bad[:8])
    # setter stores
    ko = os.path.join(TOP, "port_scoping/oracle_751/ko/mod_optic.ko")
    od = shutil.which("llvm-objdump-18")
    if not od or not os.path.isfile(ko):
        raise Broken("goi_decode_test: BROKEN PROBE: llvm-objdump-18 or the oracle mod_optic.ko missing")
    rs = subprocess.run(["readelf", "-sW", ko], capture_output=True, text=True).stdout
    sym = {}
    for l in rs.splitlines():
        p = l.split()
        if len(p) >= 8 and p[3] == "FUNC":
            sym[p[7]] = (int(p[1], 16), int(p[2]))
    dis = {}
    bad = []
    exempt = 0
    for f in fields:
        k = f.get("kernel") or {}
        if not k.get("ctrl") or not f.get("wire"):
            continue
        fn, at = k["setter"].split("@")
        if f["id"].startswith(("monitor.", "transmit_power.")) and f["id"] not in ("monitor.PowerSave", "monitor.rogue_onu_interburst"):
            exempt += 1                                         # stored through a computed base (loops)
            continue
        if fn not in dis:
            s0, sz = sym[fn]
            if s0 != int(at, 16):
                bad.append((fn, "address", at, hex(s0)))
            out = subprocess.run([od, "-d", "-r", "--start-address=0x%x" % s0, "--stop-address=0x%x" % (s0 + sz), ko],
                                 capture_output=True, text=True).stdout
            if "Disassembly of section" not in out:
                raise Broken("goi_decode_test: BROKEN PROBE: empty disassembly of %s" % fn)
            dis[fn] = out
        ctrl = int(k["ctrl"], 16)
        if not re.search(r"\b(sw|sh|sb)\s+\$\w+, 0x%x\(\$\w+\)" % ctrl, dis[fn]):
            bad.append((f["id"], fn, k["ctrl"]))
    check("table.setter_store", not bad and exempt > 0, (bad[:8], exempt))


# ============================================================================================== conv.*
def group_conv(a, work):
    r = random.Random(539)
    cases = []
    specials = ["0", "-0", "1", "0.5", "-0.5", "1.5", "-1.5", "2.5", "4294967295", "4294967296", "-1", "2147483647",
                "2147483648", "-2147483648", "-2147483649", "0x0", "0xFFFFFFFF", "0x100000000", "1e3", "1E-3", "1e40",
                "1e-40", ".5", "5.", "+7", "abc", "", "0.0003", "0.0007", "0.2", "0.30", "0.468", "0.0006103515625",
                "28.4805186034", "-200", "12abc", "0x00004049", "999999999999999999999", "0.000000000000000000001"]
    kinds = [("U", 1, 1), ("S", 1, 1), ("M", 256, 1), ("M", 512, 1), ("M", 2048, 1), ("M", 16384, 1), ("M", 131072, 1),
             ("M", 131072, 1000), ("R", 2048, 1), ("RS", 256, 1)]
    for s in specials:
        for k in kinds:
            cases.append((s or '""', k))
    for _ in range(4000):
        t = r.choice(["int", "dec", "neg", "hex", "small", "exp"])
        if t == "int":
            s = str(r.randrange(0, 70000))
        elif t == "dec":
            s = "%d.%s" % (r.randrange(0, 5000), "".join(r.choice("0123456789") for _ in range(r.randrange(1, 14))))
        elif t == "neg":
            s = "-%d.%d" % (r.randrange(0, 300), r.randrange(0, 10 ** 6))
        elif t == "hex":
            s = "0x%x" % r.randrange(0, 1 << 20)
        elif t == "small":
            s = "0.%s" % "".join(r.choice("0123456789") for _ in range(r.randrange(1, 20)))
        else:
            s = "%d.%de%d" % (r.randrange(1, 9), r.randrange(0, 999), r.randrange(-9, 6))
        cases.append((s, r.choice(kinds)))
    for s in below_dyadic(r, 400):
        cases.append((s, r.choice([k for k in kinds if k[0] not in ("U", "S")])))
    f = os.path.join(work, "conv.in")
    open(f, "w").write("".join("%s %s %d %d\n" % (s, k[0], k[1], k[2]) for s, k in cases))
    p = run_host(a, ["--conv-batch", f], timeout=120)
    got = p.stdout.splitlines()
    if len(got) != len(cases):
        raise Broken("goi_decode_test: BROKEN PROBE: --conv-batch answered %d of %d lines (%s)" % (len(got), len(cases),
                                                                                                     p.stderr[-300:]))
    bad, exact_diff = [], []
    for (s, k), g in zip(cases, got):
        txt = "" if s == '""' else s
        want = dconv(dval(txt), k[0], k[1], k[2])
        q = int(g.split()[0])
        if q != want:
            bad.append((s, k, q, want))
        if conv(frac(txt), k[0], k[1], k[2]) != want:
            exact_diff.append(s)
    check("conv.double_model", not bad, bad[:6])
    # strtod's inf / infinity / nan (any case, after a sign): soft-fp's overflow arm takes the SIGN, a NaN's included — the
    # unsigned arm and -nan → 0x80000000 measured on the vendor CLI (tools/vendor_exec_diff cases/optic.py table_range.conv.*,
    # #631); value "ok" stays 0 (every exact-decimal consumer keeps reading it as no number)
    sp = [("inf", "U", 1, 1, 0xffffffff), ("-inf", "U", 1, 1, 0), ("Infinity", "M", 256, 1, 0xffffffff),
          ("-INF", "M", 256, 1, 0), ("nan", "U", 1, 1, 0xffffffff), ("-nan", "U", 1, 1, 0), ("nan", "S", 1, 1, 0x7fffffff),
          ("-nan", "S", 1, 1, 0x80000000), ("inf", "RS", 256, 1, 0x7fffffff), ("-inf", "S", 1, 1, 0x80000000),
          ("NaN", "R", 2048, 1, 0xffffffff), ("infx", "U", 1, 1, 0xffffffff), ("+inf", "M", 131072, 1000, 0xffffffff),
          (" -nan", "M", 512, 1, 0), ("in", "U", 1, 1, 0), ("na", "U", 1, 1, 0)]
    f2 = os.path.join(work, "conv_sp.in")
    open(f2, "w").write("".join("%s %s %d %d\n" % (t.strip(), k, n, d) for t, k, n, d, _w in sp))
    got2 = run_host(a, ["--conv-batch", f2]).stdout.splitlines()
    bad2 = [(t, k, g, w) for (t, k, n, d, w), g in zip(sp, got2) if g.split()[:1] != [str(w)] or g.split()[2:] != ["0"]]
    check("conv.inf_nan", len(got2) == len(sp) and not bad2, (len(got2), bad2[:6]))
    # the exact rational value and the double differ ONLY on the below-dyadic frontier, and the vectors reach it
    off = [x for x in exact_diff if len(x.partition(".")[2]) < 17]
    check("conv.exact_frontier", exact_diff and not off, "%d differ from the exact model, %d off the frontier: %s"
          % (len(exact_diff), len(off), off[:6]))


# ============================================================================================== doc.*
def model_fields(doc, defaults_text, cfg_text, extra=None):
    """the CLI's table: defaults then goi_config (no sanitizer: callers use clean vectors)"""
    t = {}
    if defaults_text:
        cli_load(defaults_text, t, "default")
    cli_load(cfg_text, t, "calibration")
    t.update(extra or {})
    return t


def wire_model(f, txt):
    w = f.get("wire")
    if not w or txt is None:
        return None
    conv_s = f["conversion"]
    kind = {"trunc": "U", "trunc_signed": "S"}.get(conv_s)
    num = den = 1
    if not kind:
        m = re.match(r"x(\d+)(?:/(\d+))? (trunc|round|round_signed)$", conv_s)
        num, den = int(m.group(1)), int(m.group(2) or 1)
        kind = {"trunc": "M", "round": "R", "round_signed": "RS"}[m.group(3)]
    q = conv(frac(txt), kind, num, den)
    mask = {"u8": 0xff, "u16": 0xffff, "i16": 0xffff}.get(w["type"], 0xffffffff)
    if f["id"] in ("global.TransmitLevelCheckInterval", "global.RogueAlarm_Threshold_P0", "global.RogueAlarm_Threshold_P1"):
        mask = 0xffff
    q &= mask
    if f["id"] == "measurement.V0K_Tref" and not 1 <= q <= 3300:
        q = 1200
    if w["type"] == "i16":
        q = q - 0x10000 if q >= 0x8000 else q
    if w["type"] == "i32" and mask == 0xffffffff:
        q = q - (1 << 32) if q >= 1 << 31 else q
    return q


TEMPTABLE_FMT = ("%03dK: Ibias/Imod [normal|low|v.low]:  %2d.%02d/%2d.%02d   %2d.%02d/%2d.%02d   %2d.%02d/%2d.%02d (%d)%s",
                 "      Vapd/sat, Ith/SE, age:          %2d.%02d/%d (%1d) %2d.%02d/%3d.%02d (%1d)   %4d:%02d:%02d%s",
                 "      Vapd/sat, Ith/SE, age:         not available  %2d.%02d/%3d.%02d (%1d)   %4d:%02d:%02d%s",
                 "      RX1490 factor:                   %1d.%03d (%1d)%s")


def temptable(rows, vapd_on=True):
    out = []
    for t, ib, im, q1, vp, sat, qv, ith, se, ql, age, fac, qf in rows:
        args = [t]
        for k in range(3):
            args += [ib[k] // 100, ib[k] % 100, im[k] // 100, im[k] % 100]
        out.append(TEMPTABLE_FMT[0] % tuple(args + [q1, "\n"]))
        if vapd_on:
            out.append(TEMPTABLE_FMT[1] % (vp // 100, vp % 100, sat, qv, ith // 100, ith % 100, se // 100, se % 100, ql,
                                           age // 3600, age // 60 % 60, age % 60, "\n"))
        else:
            out.append(TEMPTABLE_FMT[2] % (ith // 100, ith % 100, se // 100, se % 100, ql, age // 3600, age // 60 % 60,
                                           age % 60, "\n"))
        out.append(TEMPTABLE_FMT[3] % (fac // 1000, fac % 1000, qf, "\n"))
    return "".join(out)


def group_doc(a, work):
    defaults = open(a.defaults).read()
    # the oracle's own temptable format strings (string presence in the oracle module: the generator below uses them)
    ko = open(os.path.join(TOP, "port_scoping/oracle_751/ko/mod_optic.ko"), "rb").read()
    check("doc.temptable_formats_are_the_oracles", all(f.encode() in ko for f in TEMPTABLE_FMT), "format drift")

    va = value_of(CFG_A, laser=laser_csv([(290, "5.125", "130.0", 0), (330, "9.75", "101.25", 3600)]),
                  vapd=vapd_csv([(300, "40.5"), (340, "42.25")]), age="7200\n")
    rows = [(223 + i, (187 + i, 146, 123), (1673, 943 + i, 471), 6, 3562 + i, 150, 4, 99, 19303, 4, 0, 1000, 2)
            for i in range(5)] + [(330, (6000, 6000, 6000), (6000, 4268, 2134), 8, 4361, 167, 7, 9004, 4264, 7, 3723, 1250, 7)]
    proc = temptable(rows)
    rx = "00000000" "14" "14" "0027" "005b" "00006666" "0000a1e8" "00000041"
    d, p = host_doc(a, work, "A", value=va, tabs={3: "Type=RSSI_1490_CORR;\n300;1.00\n", 4: "Type=TEMP_EXT_CORR;\n290;290\n"},
                    proc=proc, rx=rx)
    if not check("doc.renders", d is not None, (p.returncode, p.stderr[-400:], p.stdout[-200:])):
        return
    F = {f["id"]: f for f in d["fields"]}
    t = model_fields(d, defaults, CFG_A, {"LaserAge": ("7200", "calibration")})
    bad = []
    for fid, f in F.items():
        if fid in ("global.RogueAlarm_Threshold_P0", "global.RogueAlarm_Threshold_P1") and fid not in t:
            continue                                            # the previous-slot rule, checked below
        want_txt, want_src = t.get(fid, (None, "missing"))
        if fid == "dcdc_apd.VAPD_enable" and want_txt is None:
            want_txt, want_src = "1", "builtin"
        if fid in ("temperature_tables.VAPD_scal_ref", "bosa.LosThreshold"):
            want_txt, want_src = None, "not_read"               # read only on their conditions (W630 §3.4)
        if f["raw"] != want_txt or f["from"] != want_src:
            bad.append((fid, f["raw"], f["from"], want_txt, want_src))
            continue
        if f["wire"] and f["wire"]["value"] != wire_model(f, want_txt):
            bad.append((fid, "wire", f["wire"]["value"], wire_model(f, want_txt)))
    check("doc.overlay_and_wire", not bad, bad[:6])
    check("doc.quoting_forms", F["monitor.TiaGain_PL1"]["raw"] == "2" and F["monitor.TiaGain_PL2"]["raw"] == "3" and
          F["monitor.MPD_Calibration_PL2"]["raw"] == "2", [F["monitor.TiaGain_PL%d" % i]["raw"] for i in range(3)])
    check("doc.no_prose", all("meaning" not in f and (f.get("note") is None or re.fullmatch(r"[a-z0-9_]+", f["note"]))
                              for f in d["fields"]) and "rule" not in d["rx"] and all(re.fullmatch(r"[a-z0-9_]+", g["reason"])
                              for g in d["ignored"]), [f["id"] for f in d["fields"] if "meaning" in f][:3])
    ign = {g["key"]: g for g in d["ignored"]}
    check("doc.section_exact", set(ign) == {"transmitter.P0_0", "transmitter.P1_0"} and
          ign["transmitter.P0_0"]["read_as"] == "transmit_power.P0_0" and F["transmit_power.P0_0"]["from"] == "default",
          (d["ignored"], F["transmit_power.P0_0"]))
    # the previous-slot rule on the VENDOR goi_defaults (stock2's bytes: RogueAlarm_* under `monitor`, where the CLI never
    # looks) — our shipped file moved them to `global` (TASKS #544, W644, #CLONE-DELTA(goi RogueAlarm section)), so the rule is
    # exercised on the donor's file and the fix is pinned on ours (doc.rogue_global_shipped).
    vdef = os.path.join(a.stock2, "rootfs/etc/config/goi_defaults")
    if not os.path.isfile(vdef):
        raise Broken("goi_decode_test: BROKEN PROBE: missing %s (the vendor goi_defaults)" % vdef)
    vtext = open(vdef).read()
    dv, pv = host_doc(argparse.Namespace(host=a.host, defaults=vdef), work, "AV", value=va, proc=proc, rx=rx)
    tv = model_fields(dv, vtext, CFG_A) if dv else {}
    r0 = {f["id"]: f for f in dv["fields"]}["global.RogueAlarm_Threshold_P0"] if dv else None
    check("doc.previous_slot", r0 is not None and r0["from"] == "previous" and
          r0["previous_of"] == "global.TransmitLevelCheckInterval" and r0["raw"] == tv["global.TransmitLevelCheckInterval"][0] and
          "monitor.RogueAlarm_Threshold_P0" in dv["defaults_unread"], (r0, dv and dv["defaults_unread"], pv.stderr[-200:]))
    rk = ("global.RogueAlarm_Threshold_P0", "global.RogueAlarm_Threshold_P1")
    check("doc.rogue_global_shipped", all(k in t and t[k][1] == "default" and F[k]["from"] == "default" and F[k]["raw"] == t[k][0]
                                          for k in rk) and
          not any(k.replace("global.", "monitor.") in d["defaults_unread"] for k in rk),
          ([F[k] for k in rk], d["defaults_unread"]))
    check("doc.signed_round", F["monitor.MPDxt_PL1"]["wire"]["value"] == -1280 and
          F["monitor.Imodref_PL0"]["wire"]["value"] == 6944 and F["fcsi.GVS"]["value"] == 0xf653,
          (F["monitor.MPDxt_PL1"]["wire"], F["monitor.Imodref_PL0"]["wire"], F["fcsi.GVS"]["value"]))
    cal = d["calibration"]
    check("doc.calibration", cal["ocal_version"] == [7, 5, 1] and cal["calibrated"] and cal["laser_age_s"] == 7200 and
          not cal["version_defaults"] and not cal["stock_rewrites"], cal)
    tb = d["tables"]
    check("doc.tables", tb["laser_ref"]["rows"] == [[290, 5.125, 130.0, 0], [330, 9.75, 101.25, 3600]] and
          tb["laser_ref"]["from"] == "env" and tb["vapd_bd"]["rows"] == [[300, 40.5], [340, 42.25]] and
          tb["rssi1490_corr"]["from"] == "rootfs" and tb["text_corr"]["rows"] == [[290, 290]] and
          all(x["type_ok"] for x in tb.values()), {k: (v["from"], v["rows"], v["type"]) for k, v in tb.items()})
    rxd = d["rx"]
    check("doc.rx_goi", rxd["los_set"]["q17"] == 39 and rxd["los_clear"]["q17"] == 91 and rxd["overload"]["q17"] == 26214 and
          rxd["report_min"]["q17"] == 39 and rxd["los_set"]["nw"] == 298, rxd)
    lv = d["live"]
    rr = lv["temptable"]["rows"] if lv.get("temptable") else []
    ok = len(rr) == len(rows)
    for got, (t_, ib, im, q1, vp, sat, qv, ith, se, ql, age, fac, qf) in zip(rr, rows):
        exp = {"t": t_, "ibias": [x / 100 for x in ib], "imod": [x / 100 for x in im], "q_ibiasimod": q1, "vapd": vp / 100,
               "sat": sat, "q_vapd": qv, "ith": ith / 100, "se": se / 100, "q_laserref": ql, "age_s": age,
               "rx1490_factor": fac / 1000, "q_rx1490": qf}
        ok = ok and got == exp
        if not ok:
            break
    check("doc.temptable", ok, (rr[:2], rows[:1]))
    x = lv.get("rx_cfg") or {}
    check("doc.rx_cfg", x.get("lol_threshold_set") == 20 and x["los_set"]["q17"] == 39 and x["los_clear"]["q17"] == 91 and
          x["overload"]["q17"] == 26214 and x["power_high"]["q17"] == 41448 and x["power_low"]["q17"] == 65, x)
    d2, _ = host_doc(a, work, "A2", value=va, proc=temptable([rows[0], rows[-1]], vapd_on=False))
    r2 = (d2 or {}).get("live", {}).get("temptable", {}).get("rows", [])
    check("doc.temptable_no_vapd", len(r2) == 2 and r2[0]["vapd"] is None and r2[0]["ith"] == 0.99 and r2[1]["age_s"] == 3723,
          r2[:1])

    # vector B: the sanitizer
    vb = value_of(CFG_B)
    d, p = host_doc(a, work, "B", value=vb)
    if not check("doc.renders_B", d is not None, (p.returncode, p.stderr[-400:])):
        return
    F = {f["id"]: f for f in d["fields"]}
    cal = d["calibration"]
    rw = " | ".join("%s:%s" % (m["code"], m.get("key", "")) for m in cal["stock_rewrites"])
    check("doc.version_defaults", cal["ocal_version"] == [7, 0, 3] and set(cal["version_defaults"]) ==
          {"monitor.TiaGain_PL0", "monitor.TiaGain_PL1", "monitor.TiaGain_PL2", "bosa.LoopMode", "fcsi.GVS"} and
          F["fcsi.GVS"]["from"] == "builtin" and F["fcsi.GVS"]["raw"] == "0xFEA5" and F["bosa.LoopMode"]["raw"] == "1", cal)
    check("doc.zero_removed", F["monitor.Dcalref0_PL0"]["from"] == "default" and "removed_zero:monitor.Dcalref0_PL0" in rw, F["monitor.Dcalref0_PL0"])
    check("doc.int16_removed", F["monitor.Dref1_PL2"]["from"] == "default" and F["monitor.Dref0_PL2"]["from"] == "default" and
          F["monitor.Dref0_PL1"]["from"] == "calibration" and F["monitor.Dref0_PL1"]["wire"]["value"] == 0 and
          F["monitor.Dref0_PL1"]["wire"].get("saturated") is True,     # __fixunsdfsi of a negative = 0 (vendor libgcc_s @0xb738)
          (F["monitor.Dref1_PL2"], F["monitor.Dref0_PL2"], F["monitor.Dref0_PL1"]))
    check("doc.overcurrent_removed", F["ranges.Overcurrent_Ibias_Thr"]["from"] == "default" and
          F["ranges.Overcurrent_Imod_Thr"]["from"] == "calibration", (F["ranges.Overcurrent_Ibias_Thr"], rw))
    check("doc.v0k_builtin", F["measurement.V0K_Tref"]["from"] == "builtin" and F["measurement.V0K_Tref"]["raw"] == "1255" and
          "legacy_tscal_rewrite:measurement.Tscal_ref" in rw, (F["measurement.V0K_Tref"], rw))
    # TASKS #625: the rewrite is APPLIED, not just flagged — 321/(321/0.5+55) = the vendor's own "%.12lf" text
    # (tools/vendor_exec_diff cases/optic.py tscal_text_sweep), x2048 truncated on the wire.
    check("doc.tscal_rewritten", F["measurement.Tscal_ref"]["raw"] == "0.460545193687" and
          F["measurement.Tscal_ref"]["wire"]["value"] == 943, F["measurement.Tscal_ref"])
    check("doc.strtod_prefix", F["ranges.Ibias_Max"]["raw"] == "45.5" and F["ranges.Ibias_Max"]["wire"]["value"] == 11648,
          F["ranges.Ibias_Max"])
    check("doc.signed_wire", F["transmit_power.P0_1"]["wire"]["value"] == -12 and F["transmit_power.P1_1"]["wire"]["value"] == 4464,
          (F["transmit_power.P0_1"]["wire"], F["transmit_power.P1_1"]["wire"]))
    check("doc.legacy_los", d["rx"]["los_set"]["q17"] == 65 and d["rx"]["los_clear"]["q17"] == 65, d["rx"])
    check("doc.ignored_lines", any(w["code"] == "ignored_lines" for w in d["warnings"]) and
          any(g["key"] == "temperature_tables.orphan" for g in d["ignored"]), (d["warnings"], d["ignored"]))
    check("doc.vapd_scal_fallback", F["temperature_tables.VAPD_scal_ref_low"]["from"] == "default" and
          F["temperature_tables.VAPD_scal_ref"]["from"] == "not_read", F["temperature_tables.VAPD_scal_ref"])
    # TASKS #625 (W796): the legacy Tref + VAPD_bd_ref rebuild is APPLIED in memory — the table config_apply reads (and this
    # page shows) is the old file's head + "313;46.063" (46.0625 is a %.3f tie: uClibc rounds it away from zero), and
    # VAPD_scal_ref's text overrides goi_defaults' _low/_high. Proven digit for digit against the vendor ELF by
    # tools/vendor_exec_diff cases/optic.py control_vapd_legacy; here only the document's shape.
    lv_cfg = ("config goi 'temperature_tables'\n\toption Tref '313.9'\n\toption VAPD_bd_ref '46.0625'\n"
              "\toption VAPD_scal_ref '0.055'\n")
    head = "# do not change Type;\nType=VAPD_BD;\n# Temp; Vref [V]\n"
    dv, _ = host_doc(a, work, "VBD", cfg=lv_cfg, tabs={2: head + "300;40.0\n320;41.0\n"}, source="rootfs")
    if check("doc.vapd_rebuilt_renders", dv is not None):
        tv = dv["tables"]["vapd_bd"]
        Fv = {f["id"]: f for f in dv["fields"]}
        rwv = [(m["code"], m.get("key"), m.get("value")) for m in dv["calibration"]["stock_rewrites"]]
        check("doc.vapd_rebuilt", tv.get("rebuilt", {}).get("text") == head + "313;46.063\n" and
              tv["rebuilt"]["written"] is True and tv["rows"] == [[313, 46.063]] and
              ("legacy_vapd_bd_rebuilt", "temperature_tables.VAPD_bd_ref", "313;46.063") in rwv, (tv, rwv))
        check("doc.vapd_scal_copied", Fv["temperature_tables.VAPD_scal_ref_low"]["from"] == "calibration" and
              Fv["temperature_tables.VAPD_scal_ref_low"]["raw"] == "0.055" and
              Fv["temperature_tables.VAPD_scal_ref_high"]["raw"] == "0.055", Fv["temperature_tables.VAPD_scal_ref_low"])
    dn, _ = host_doc(a, work, "VBD0", cfg=lv_cfg, source="rootfs")          # no CSV: the vendor leaves an EMPTY file
    if check("doc.vapd_missing_renders", dn is not None):
        tn = dn["tables"]["vapd_bd"]
        check("doc.vapd_missing", tn.get("rebuilt", {}).get("written") is False and tn["rebuilt"]["why"] == "table_missing" and
              tn["rebuilt"]["text"] == "" and tn["rows"] == [] and
              {f["id"]: f for f in dn["fields"]}["temperature_tables.VAPD_scal_ref_low"]["from"] == "default", tn)

    # vector C: not calibrated, no defaults: migration, VAPD_enable, undefined slots
    vc = value_of(CFG_C)
    d, p = host_doc(a, work, "C", value=vc, defaults=False)
    if not check("doc.renders_C", d is not None, (p.returncode, p.stderr[-400:])):
        return
    F = {f["id"]: f for f in d["fields"]}
    check("doc.not_calibrated", d["calibration"]["calibrated"] is False and
          any(m["code"] == "not_calibrated" for m in d["calibration"]["stock_rewrites"]), d["calibration"])
    check("doc.no_defaults_warned", any(w["code"] == "no_defaults" for w in d["warnings"]), d["warnings"])
    check("doc.undefined_slot", F["global.TempMonitorInterval"]["from"] == "undefined" and
          F["global.TempMonitorInterval"]["wire"]["value"] is None and F["dcdc_apd.VAPD_enable"]["from"] == "builtin",
          (F["global.TempMonitorInterval"], F["dcdc_apd.VAPD_enable"]))
    vm = value_of(uci([("global", [("CalibrationTimestamp", "x; OCAL V7.5.1")]), ("monitor", [("Dref0_PL0", "100")]),
                       ("temperature_tables", [("VAPD_offset", "2.75")])]))
    d, p = host_doc(a, work, "M", value=vm, defaults=False)
    F = {f["id"]: f for f in (d or {}).get("fields", [])}
    check("doc.migration", d is not None and F["dcdc_apd.VAPD_offset"]["raw"] == "2.75" and
          any(m["code"] == "migrated" for m in d["calibration"]["stock_rewrites"]), (F.get("dcdc_apd.VAPD_offset"), d and d["calibration"]))

    # rootfs source: the extracted files (no value)
    d, p = host_doc(a, work, "R", cfg=CFG_A, age="5\n", tabs={0: laser_csv([(300, "1", "2", 0)]), 2: vapd_csv([(300, "40")])},
                    source="rootfs")
    check("doc.rootfs_source", d is not None and d["source"]["kind"] == "rootfs" and d["calibration"]["laser_age_s"] == 5 and
          d["tables"]["laser_ref"]["from"] == "rootfs" and d["tables"]["laser_ref"]["rows"] == [[300, 1, 2, 0]],
          d and (d["source"], d["tables"]["laser_ref"]))
    # stock2's own (empty) goi_config sample through the rootfs path
    s2 = os.path.join(a.stock2, "rootfs/etc/config/goi_config")
    if os.path.isfile(s2):
        d, p = host_doc(a, work, "S2", cfg=open(s2).read(), source="rootfs")
        check("doc.stock2_sample", d is not None and d["calibration"]["calibrated"] is False and not d["ignored"] and
              all(f["from"] in ("default", "builtin", "previous", "not_read") or f["id"] == "global.CalibrationTimestamp"
                  for f in d["fields"]), d and [f["id"] for f in d["fields"] if f["from"] == "calibration"])


# ============================================================================================ robust.*
def group_robust(a, work):
    good = value_of(CFG_A)
    cases = {
        "garbage": "not a calibration at all" * 60,
        "truncated": good[:len(good) // 2] + "@====@",
        "badgz": "begin-base64 644 goi_config@" + "QUJDRA==" * 1 + "@" + "QUJD" * 300 + "@====@",
        "short": "begin-base64 644 goi_config@QUJD@====@",
        "nul": good.replace("Q", "\x01", 1),
    }
    for name, v in cases.items():
        d, p = host_doc(a, work, "rb_" + name, value=v)
        check("robust." + name, d is not None and d["errors"] and len(d["fields"]) > 100, (p.returncode, p.stderr[-300:]))
    nulcfg = CFG_A.replace("LoopMode", "Loop\0Mode")
    d, p = host_doc(a, work, "rb_nulcfg", cfg=nulcfg, source="rootfs")
    check("robust.nul_in_uci", d is not None, p.stderr[-300:])
    d, p = host_doc(a, work, "rb_empty", cfg="", age="", source="rootfs", proc="garbage\n123K: x\n\n",
                    tabs={k: "" for k in range(5)})
    check("robust.empty_inputs", d is not None and d["live"]["temptable"]["rows"] != [] or d is not None, p.stderr[-300:])
    r = random.Random(7)
    crashes = []
    for i in range(150):
        v = bytearray(good.encode())
        for _ in range(r.randrange(1, 6)):
            v[r.randrange(len(v))] = r.randrange(32, 127)
        d, p = host_doc(a, work, "fz%d" % i, value=v.decode("latin1"))
        if d is None:
            crashes.append((i, p.returncode, p.stderr[-200:]))
    check("robust.fuzz_150", not crashes, crashes[:3])


# ============================================================================================== mips.*
def env_image(path, vars_):
    data = b"".join(("%s=%s" % kv).encode() + b"\0" for kv in vars_) + b"\0"
    data = data.ljust(0x10000 - 5, b"\0")
    img = bytearray(b"\xff" * 0x80000)
    for base, flag in ((0, 1), (0x40000, 0)):
        img[base:base + 0x10000] = struct.pack(">I", zlib.crc32(data) & 0xffffffff) + bytes([flag]) + data
    open(path, "wb").write(img)


def group_mips(a, work):
    q = shutil.which(a.qemu)
    if not q:
        raise Broken("goi_decode_test: BROKEN PROBE: no %s" % a.qemu)
    root = os.path.join(work, "root")
    for dd in ("etc/config", "etc/optic", "proc/driver/optic"):
        os.makedirs(os.path.join(root, dd), exist_ok=True)
    shutil.copy(a.defaults, os.path.join(root, "etc/config/goi_defaults"))
    open(os.path.join(root, "etc/optic/goi_table_rssi1490_corr.csv"), "w").write("Type=RSSI_1490_CORR;\n300;1.00\n")
    open(os.path.join(root, "etc/optic/goi_table_text_corr.csv"), "w").write("Type=TEMP_EXT_CORR;\n290;290\n")
    rows = [(223, (187, 146, 123), (1673, 943, 471), 6, 3562, 150, 4, 99, 19303, 4, 0, 1000, 2)]
    open(os.path.join(root, "proc/driver/optic/temptable"), "w").write(temptable(rows))
    va = value_of(CFG_A)
    vf = os.path.join(work, "mips.value")
    open(vf, "w").write("goi_config=" + va + "\n")
    q = [q, "-cpu", "34Kf"]                                     # the build is -mdsp
    p = subprocess.run(q + [a.mips, "--file", vf, "--root", root], capture_output=True, text=True, timeout=120)
    hd, _ = host_doc(a, work, "mipsref", value=va, tabs={3: "Type=RSSI_1490_CORR;\n300;1.00\n",
                                                          4: "Type=TEMP_EXT_CORR;\n290;290\n"},
                     proc=temptable(rows))
    try:
        md = json.loads(p.stdout)
    except ValueError:
        md = None
    check("mips.same_document", md is not None and md == hd and p.returncode == 0, (p.returncode, p.stderr[-300:]))
    p2 = subprocess.run(q + [a.omng, "goi_decode", "--file", vf, "--root", root], capture_output=True, text=True, timeout=120)
    check("mips.omng_dispatch", p2.returncode == 0 and p2.stdout == p.stdout, p2.stderr[-200:])
    p3 = subprocess.run(q + [a.mips, "--bogus"], capture_output=True, text=True, timeout=60)
    check("mips.usage_rc2", p3.returncode == 2 and "usage" in p3.stderr, (p3.returncode, p3.stderr))
    # --env through a fake fw_env.config (a file-backed redundant env), then the strace audit
    env = os.path.join(work, "envfile")
    env_image(env, [("ethaddr", "e8:68:19:00:00:01"), ("goi_config", va), ("nPassword", "0x30 0x30")])
    cfg = os.path.join(work, "fw_env.config")
    # a RELATIVE device path (run in the work dir): fw_env.config paths are limited to 95 characters (uenv_dev.path)
    open(cfg, "w").write("envfile 0x0 0x10000 0x10000\nenvfile 0x40000 0x10000 0x10000\n")
    lock = os.path.join(work, "fw.lock")
    p4 = subprocess.run(q + ["-strace", a.mips, "--env", "--env-config", cfg, "--env-lock", lock, "--root", root],
                        capture_output=True, text=True, timeout=120, cwd=work)
    try:
        ed = json.loads(p4.stdout)
    except ValueError:
        ed = None
    md2 = dict(md or {})
    if ed is not None and md is not None:
        md2["source"] = dict(md["source"], kind="env")
    check("mips.env_source", ed is not None and ed["source"]["kind"] == "env" and ed == md2, (p4.returncode, p4.stdout[:200]))
    trace = p4.stderr
    opens_w = [l for l in re.findall(r"open(?:at)?\((.*?)\)\s*=", trace) if re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC)", l)]
    writes = re.findall(r"\bwrite\((\d+),", trace)
    # positive control first: the run succeeded and the trace SAW the reads it must make (a crash would pass vacuously)
    saw = '"envfile"' in trace and "goi_defaults" in trace and "temptable" in trace and len(writes) >= 1
    check("mips.read_only_strace", ed is not None and saw and all(lock in o for o in opens_w) and set(writes) <= {"1"} and
          "ioctl(" not in trace and "nPassword" not in p4.stdout, (ed is not None, saw, opens_w, sorted(set(writes))))
    # no goi_config in the env: falls back to the rootfs files
    env_image(env, [("ethaddr", "e8:68:19:00:00:01")])
    open(os.path.join(root, "etc/config/goi_config"), "w").write(CFG_A)
    p5 = subprocess.run(q + [a.mips, "--env", "--env-config", cfg, "--env-lock", lock, "--root", root],
                        capture_output=True, text=True, timeout=120, cwd=work)
    try:
        fd = json.loads(p5.stdout)
    except ValueError:
        fd = None
    check("mips.env_absent_falls_back", fd is not None and fd["source"]["kind"] == "rootfs" and not fd["source"]["value_present"]
          and fd["calibration"]["calibrated"], fd and fd["source"])


# =============================================================================================== rpc.*
RPC_MARK = ("// GOI-DECODE-BEGIN", "// GOI-DECODE-END")
RPC_PATHS = ("// GOI-DECODE-PATHS BEGIN", "// GOI-DECODE-PATHS END")
STUB = r'''#!/bin/sh
echo "$*" >> %(d)s/calls.log
case "$(cat %(d)s/mode)" in
sleep) sleep 6; echo '{}' ;;
garbage) echo 'not json' ;;
wrong) echo '{"schema":"omci-ng/1","tool":"x"}' ;;
*) cat %(d)s/answer.json ;;
esac
'''
UC = r'''
const RES = {};
for (let c in CASES) {
	try { RES[c[0]] = loadfile(c[1])()['luci.gpon'].goi_decode.call({ args: {} }); }
	catch (e) { RES[c[0]] = { exception: '' + e }; }
}
print(sprintf("%J\n", RES));
'''


def group_rpc(a, work):
    full = plugin_text(a.plugin)
    i, j = full.find(RPC_PATHS[0]), full.find(RPC_PATHS[1])
    bi, bj = full.find(RPC_MARK[0]), full.find(RPC_MARK[1])
    if min(i, j, bi, bj) < 0:
        raise Broken("goi_decode_test: BROKEN PROBE: the GOI-DECODE block markers are missing in %s" % a.plugin)
    block = full[bi:bj]
    ucode = os.path.join(a.ucode_root, "usr/bin/ucode")
    if not os.path.isfile(ucode):
        raise Broken("goi_decode_test: BROKEN PROBE: no %s" % ucode)
    rw = os.path.join(work, "rpc")
    os.makedirs(rw, exist_ok=True)
    doc = {"schema": "goi_decode/1", "tool": "goi_decode", "fields": [{"id": "x"}], "errors": []}
    specs = []
    for name, mode, tmo in (("ok", "ok", 10), ("garbage", "garbage", 10), ("wrong", "wrong", 10), ("timeout", "sleep", 2)):
        d = os.path.join(rw, name)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "mode"), "w").write(mode + "\n")
        open(os.path.join(d, "answer.json"), "w").write(json.dumps(doc) + "\n")
        stub = os.path.join(d, "stub")
        open(stub, "w").write(STUB % {"d": d})
        os.chmod(stub, 0o755)
        paths = "%s\nconst GD_BIN = %s;\nconst GD_TIMEOUT = %d;\n" % (RPC_PATHS[0], json.dumps(stub), tmo)
        write_plugin(full[:i] + paths + full[j:], os.path.join(d, "luci.gpon"))
        specs.append([name, os.path.join(d, "luci.gpon")])
    script = os.path.join(rw, "t.uc")
    open(script, "w").write("'use strict';\nconst CASES = %s;\n%s" % (json.dumps(specs), UC))
    p = subprocess.run([shutil.which(a.qemu), "-cpu", "34Kf", "-L", a.ucode_root] + qemu_target.args(a.ucode_root) + [ucode, "-L",
                        os.path.join(a.ucode_root, "usr/lib/ucode"), script], capture_output=True, text=True, timeout=300)
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Broken("goi_decode_test: BROKEN PROBE: ucode printed no result: %s %s" % (p.stdout[-300:], p.stderr[-500:]))
    check("rpc.ok", res.get("ok", {}).get("doc") == doc, res.get("ok"))
    check("rpc.garbage", res.get("garbage") == {"error": "failed", "rc": 0} and res.get("wrong", {}).get("error") == "failed",
          (res.get("garbage"), res.get("wrong")))
    check("rpc.timeout", (res.get("timeout") or {}).get("error") == "timeout", res.get("timeout"))
    log = open(os.path.join(rw, "ok", "calls.log")).read().splitlines()
    check("rpc.argv", log == ["goi_decode --env"], log)
    acl = json.load(open(a.acl))
    rd = acl["luci-app-gpon"]["read"]["ubus"]["luci.gpon"]
    wr = acl["luci-app-gpon"]["write"]["ubus"]["luci.gpon"]
    check("rpc.acl_read_only", "goi_decode" in rd and "goi_decode" not in wr, (rd, wr))
    # W909 (TASKS #658, W903 F12): the applet only through the plugin's EXEC block (exec_argv: a fixed argv, every word
    # shell-quoted) — no popen of the block's own
    calls = re.findall(r"\b(omng_doc|exec_argv)\((\w+), \[([^\]]*)\]", block)
    check("rpc.static_read_only", not re.findall(r"\bpopen\(", block) and calls == [("exec_argv", "GD_BIN", " 'goi_decode', '--env' ")] and
          not re.search(r"\b(system|fw_setenv|writefile|open\([^)]*'w')", block) and "methods" not in block, (calls, block[-300:]))


def main():
    ap = argparse.ArgumentParser()
    for k in ("host", "mips", "omng", "optic", "defaults", "stock2", "plugin", "acl", "ucode-root", "work"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    only = set(filter(None, a.only.split(",")))
    for p in (a.host, a.optic, a.defaults):
        if not os.path.isfile(p):
            print("goi_decode_test: BROKEN PROBE: missing %s" % p)
            return 2
    if os.path.isdir(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    try:
        d, p = host_doc(a, a.work, "fields", value=value_of(CFG_A))
        if d is None:
            raise Broken("goi_decode_test: BROKEN PROBE: the host core renders nothing: %s" % p.stderr[-300:])
        groups = [("table", lambda: group_table(a, d["fields"])), ("conv", lambda: group_conv(a, a.work)),
                  ("doc", lambda: group_doc(a, a.work)), ("robust", lambda: group_robust(a, a.work)),
                  ("mips", lambda: group_mips(a, a.work)), ("rpc", lambda: group_rpc(a, a.work))]
        for name, fn in groups:
            if not only or name in only:
                fn()
    except Broken as e:
        print(e)
        return 2
    print("goi_decode_test: %d failed" % len(FAILS) if FAILS else "goi_decode_test: all passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
