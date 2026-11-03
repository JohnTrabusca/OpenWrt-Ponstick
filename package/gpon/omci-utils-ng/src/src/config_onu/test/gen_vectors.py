#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test vectors for config_onu's PURE parsers (co_inflate, co_goi). Writes into <outdir> (a git-ignored build dir):

  inflate/*.in + *.out     raw deflate (levels 0/1/6/9, Z_FIXED, Z_HUFFMAN_ONLY, Z_RLE) and gzip members (plain,
                           FNAME, FEXTRA+FCOMMENT+FHCRC) with the expected output; manifest inflate/cases.txt
  goi/*.txt                goi_config VALUES: a FAKE calibration with the REAL structure (member names, UCI section
                           and option names, CSV shapes of the two units' dumps; every number is invented) and
                           variants; manifest goi/cases.txt: "<new> <cur|-> ok|refuse <reason substring>"
  ploam/cases.txt          the PLOAM password vectors (test/ploam_vectors.json — the file LuCI's JS and the rpcd plugin are
                           tested on too) in a form C reads byte-exact: every string as the hex of its UTF-8 bytes ("-" = empty
                           or absent). Lines "E <fmt> <value> <result> <bytes>", "D <bytes> <fmt> <value>",
                           "V <env> <form> <bytes>"

The fake is also what the sandbox differential uses (sandbox/mkenv_ng.py imports make_goi()). No unit's calibration,
serial or password is in here.
"""
import base64, gzip, io, json, os, random, struct, sys, tarfile, zlib

ALLOW = ["etc/optic/goi_table_laser_ref_base.csv", "etc/optic/goi_table_laser_ref.csv",
         "etc/optic/goi_table_vapd_bd.csv", "etc/optic/goi_age", "etc/config/goi_config"]

# section -> options, as in the units' goi_config (names only; DATA: device_backup env dumps, 2026-09-25)
UCI = [("global", ["CalibrationTimestamp"]), ("ranges", []), ("temperature_tables", ["VAPD_scal_ref_low", "VAPD_scal_ref_high"]),
       ("dcdc_apd", []), ("transmitter", ["P0_0", "P1_0"]), ("transmit_power", []),
       ("monitor", ["TiaGain_PL0", "MPD_Calibration_PL0", "TiaGain_PL1", "MPD_Calibration_PL1", "TiaGain_PL2",
                    "MPD_Calibration_PL2", "Dcalref0_PL0", "Dcalref1_PL0", "Dcalref0_PL1", "Dcalref1_PL1", "Dcalref0_PL2",
                    "Dcalref1_PL2", "Dref0_PL0", "Dref1_PL0", "MPDxt_PL0", "Imodref_PL0", "Dref0_PL1", "Dref1_PL1",
                    "MPDxt_PL1", "Imodref_PL1", "Dref0_PL2", "Dref1_PL2", "MPDxt_PL2", "Imodref_PL2"]),
       ("measurement", ["V0K_Tref", "Tscal_ref", "RSSI_1490dark_ref", "RSSI_1490scal_ref", "RSSI_1490parabolic_ref"]),
       ("omu", []), ("bosa", ["LoopMode"]), ("fcsi", ["GVS"])]


def fake_value(opt, seed):
    r = random.Random("%s/%d" % (opt, seed))
    if opt == "CalibrationTimestamp":
        return "2000-01-%02dT00:00; script V0.0.0; OCAL V0.0.0; FW V0.0.0" % (1 + seed % 28)
    if opt == "GVS":
        return "0x%04x" % r.randrange(0x10000)
    if opt.startswith(("MPDxt", "Imodref", "Tscal", "RSSI", "VAPD")):
        return "%.11f" % r.uniform(0.001, 20.0)
    return str(r.randrange(0, 4000))


def uci_text(seed=0, drop=None, move=None, bad=None, extra=None):
    out = []
    for sec, opts in UCI:
        out.append("\nconfig goi '%s'\n" % sec)
        for o in opts:
            if o == drop:
                continue
            if move and o == move[0]:
                continue
            v = "abc" if o == bad else fake_value(o, seed)
            out.append("\toption %s '%s'\n" % (o, v))
        if move and sec == move[1]:
            out.append("\toption %s '%s'\n" % (move[0], fake_value(move[0], seed)))
        if extra and sec == extra[0]:
            out.append("\toption %s '%s'\n" % (extra[1], extra[2]))
    return "".join(out)


def csv_laser(unit, seed, bad=False, typ="LASER_REF", rows=1):
    r = random.Random(seed)
    row = "\n".join("%d;%.3f;%.3f;0" % (r.randrange(280, 330), r.uniform(1, 9), r.uniform(100, 300)) for _ in range(rows))
    if bad:
        row = "300;x.123;200.5;0"
    return "# Do not change the Type identifier!;;;\nType=%s;;;\n# Temp [K]; Ith [%s]; SE [uW/mA]; age [s]\n%s\n" % (typ, unit, row)


def csv_vapd(seed):
    r = random.Random(seed + 7)
    return "# do not change Type;\nType=VAPD_BD;\n# Temp; Vref [V]\n%d;%.3f\n" % (r.randrange(280, 330), r.uniform(30, 60))


def members(seed=0, **kw):
    m = [(ALLOW[0], csv_laser("uA", seed, bad=kw.get("badcsv", False), typ=kw.get("typ", "LASER_REF"), rows=kw.get("rows", 1))),
         (ALLOW[1], csv_laser("mA", seed + 1)),
         (ALLOW[2], csv_vapd(seed)),
         (ALLOW[3], kw.get("age", "0")),
         (ALLOW[4], uci_text(seed, drop=kw.get("drop"), move=kw.get("move"), bad=kw.get("bad"), extra=kw.get("extra")))]
    if kw.get("omit"):
        m = [x for x in m if x[0] != kw["omit"]]
    return m


def make_tar(mem, fmt=tarfile.GNU_FORMAT, link=None, extra_member=None):
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode="w", format=fmt) as tf:
        for name, text in mem:
            data = text.encode()
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode, ti.mtime, ti.uname, ti.gname = len(data), 0o644, 946684800, "root", "root"
            tf.addfile(ti, io.BytesIO(data))
        if extra_member:
            data = b"x"
            ti = tarfile.TarInfo(extra_member)
            ti.size, ti.mtime = 1, 946684800
            tf.addfile(ti, io.BytesIO(data))
        if link:
            ti = tarfile.TarInfo(link[0])
            ti.type, ti.linkname, ti.mtime = tarfile.SYMTYPE, link[1], 946684800
            tf.addfile(ti)
    raw = bio.getvalue()
    # busybox tar writes the two zero blocks and no record padding (DATA: the units' tar is 7168 = 14 blocks)
    end = len(raw)
    while end >= 512 and raw[end - 512:end] == b"\0" * 512:
        end -= 512
    return raw[:end] + b"\0" * 1024


def patch_header(raw, idx, prefix=None, name=None):
    """Rewrite member idx's header name (bytes 0..99) and/or prefix field (345..499) and fix its checksum."""
    t, off, i = bytearray(raw), 0, 0
    while t[off:off + 512] != b"\0" * 512:
        size = int(bytes(t[off + 124:off + 136]).rstrip(b"\0 ") or b"0", 8)
        if i == idx:
            if name is not None:
                t[off:off + 100] = name.encode().ljust(100, b"\0")[:100]
            if prefix is not None:
                t[off + 345:off + 500] = prefix.encode().ljust(155, b"\0")[:155]
            t[off + 148:off + 156] = b" " * 8
            t[off + 148:off + 156] = ("%06o\0 " % sum(t[off:off + 512])).encode()
        off += 512 + (size + 511) // 512 * 512
        i += 1
    return bytes(t)


def gz(data):
    bio = io.BytesIO()
    with gzip.GzipFile(fileobj=bio, mode="wb", mtime=946684800, filename="") as g:
        g.write(data)
    return bio.getvalue()


def envelope(gzdata, prefix="begin-base64 644 goi_config", suffix="====", linelen=60):
    b = base64.b64encode(gzdata).decode()
    lines = [b[i:i + linelen] for i in range(0, len(b), linelen)]
    return prefix + "@" + "@".join(lines) + "@" + suffix + "@"


def make_goi(seed=0, **kw):
    return envelope(gz(make_tar(members(seed, **kw), link=kw.get("link"), extra_member=kw.get("extra_member"))))


def raw_deflate(data, level=6, strategy=zlib.Z_DEFAULT_STRATEGY):
    c = zlib.compressobj(level, zlib.DEFLATED, -15, 9, strategy)
    return c.compress(data) + c.flush()


def gz_member(data, name=None, extra=None, comment=None, hcrc=False):
    flg = (8 if name else 0) | (4 if extra else 0) | (16 if comment else 0) | (2 if hcrc else 0)
    h = bytearray(b"\x1f\x8b\x08" + bytes([flg]) + struct.pack("<I", 946684800) + b"\x00\x03")
    if extra:
        h += struct.pack("<H", len(extra)) + extra
    if name:
        h += name + b"\0"
    if comment:
        h += comment + b"\0"
    if hcrc:
        h += struct.pack("<H", zlib.crc32(bytes(h)) & 0xffff)
    return bytes(h) + raw_deflate(data) + struct.pack("<II", zlib.crc32(data) & 0xffffffff, len(data) & 0xffffffff)


def main():
    out = sys.argv[1]
    os.makedirs(out + "/inflate", exist_ok=True)
    os.makedirs(out + "/goi", exist_ok=True)
    rnd = random.Random(475)
    corpora = {
        "empty": b"",
        "one": b"a",
        "text": (b"The quick brown fox jumps over the lazy dog. " * 300),
        "random": bytes(rnd.randrange(256) for _ in range(20000)),
        "lowent": bytes(rnd.choice(b"ab\0\xff") for _ in range(30000)),
        "tar": make_tar(members(3)),
        "long_run": b"\0" * 70000,
    }
    cases = []
    for cname, data in corpora.items():
        variants = [("l0", raw_deflate(data, 0)), ("l1", raw_deflate(data, 1)), ("l6", raw_deflate(data, 6)),
                    ("l9", raw_deflate(data, 9)), ("fixed", raw_deflate(data, 6, zlib.Z_FIXED)),
                    ("huff", raw_deflate(data, 6, zlib.Z_HUFFMAN_ONLY)), ("rle", raw_deflate(data, 6, zlib.Z_RLE))]
        for vname, comp in variants:
            base = "%s_%s" % (cname, vname)
            open("%s/inflate/%s.in" % (out, base), "wb").write(comp)
            open("%s/inflate/%s.out" % (out, base), "wb").write(data)
            cases.append("raw %s ok" % base)
        for vname, comp in [("gz", gz_member(data)), ("gzname", gz_member(data, name=b"goi.tar")),
                            ("gzall", gz_member(data, name=b"n", extra=b"XYZW", comment=b"c", hcrc=True))]:
            base = "%s_%s" % (cname, vname)
            open("%s/inflate/%s.in" % (out, base), "wb").write(comp)
            open("%s/inflate/%s.out" % (out, base), "wb").write(data)
            cases.append("gz %s ok" % base)
    good = gz_member(corpora["text"])
    bads = {"trunc": good[:-9], "crc": good[:-8] + bytes([good[-8] ^ 1]) + good[-7:],
            "isize": good[:-1] + bytes([good[-1] ^ 1]), "trail": good + b"\0", "magic": b"\x1f\x8c" + good[2:],
            "method": good[:2] + b"\x07" + good[3:], "resflag": good[:3] + b"\x80" + good[4:],
            "body": good[:20] + bytes([good[20] ^ 0x55]) + good[21:]}
    for k, v in bads.items():
        open("%s/inflate/bad_%s.in" % (out, k), "wb").write(v)
        open("%s/inflate/bad_%s.out" % (out, k), "wb").write(b"")
        cases.append("gz bad_%s refuse" % k)
    open(out + "/inflate/cases.txt", "w").write("\n".join(cases) + "\n")

    g = {}
    g["base"] = make_goi(0)
    g["recal"] = make_goi(1)                                        # new numbers, same keys: ok
    g["moved"] = make_goi(1, move=("P0_0", "transmit_power"))       # P0_0 in another section (as live vs spare)
    g["dropopt"] = make_goi(1, drop="Dref1_PL2")
    g["badnum"] = make_goi(1, bad="MPDxt_PL1")
    g["badtext"] = make_goi(1, bad="CalibrationTimestamp")          # text stays text: ok
    g["badcsv"] = make_goi(1, badcsv=True)
    g["typ"] = make_goi(1, typ="LASER_XX")
    g["omit"] = make_goi(1, omit="etc/optic/goi_age")
    g["nouci"] = make_goi(1, omit="etc/config/goi_config", rows=60)   # padded above the 1000-character floor
    g["extra"] = make_goi(1, extra_member="etc/shadow")
    g["abs"] = make_goi(1, extra_member="/etc/optic/goi_age2")
    g["dotdot"] = make_goi(1, extra_member="etc/optic/../../root/x")
    g["link"] = make_goi(1, link=("etc/optic/goi_age", "/etc/shadow"), omit="etc/optic/goi_age")
    g["age"] = make_goi(1, age="x")
    g["newopt"] = make_goi(1, extra=("bosa", "NewOption", "1"))     # an extra key: ok
    g["big_ok"] = make_goi(1, rows=6)                                # valid, longer than base (W489 F-04 overflow)
    b = g["base"]
    g["short"] = b[:834]
    g["nosuffix"] = b[:-1]
    g["noprefix"] = "begin-base64 600 goi_config@" + b[len("begin-base64 644 goi_config@"):]
    g["space"] = b[:200] + " " + b[201:]
    g["pad_mid"] = b[:100] + "=" + b[101:]
    g["linelen"] = b[:50] + b[51:]                                  # first base64 line: 59 characters
    g["toolong"] = b[:-6] + "@" + "@".join(["AAAA" * 15] * 120) + "@====@"
    g["ustar"] = envelope(gz(make_tar(members(1), fmt=tarfile.USTAR_FORMAT)))
    t = bytearray(make_tar(members(1)))
    t[512 + 512 + 150] ^= 1                                          # 2nd header's stored checksum, one bit
    g["tarsum"] = envelope(gz(bytes(t)))
    # W489 F-03: the member name as stock2's busybox 1.36.1 extracts it (DATA, W495: busybox tar tvf on these headers
    # under qemu): the prefix field applies to GNU headers too; concat_path_file joins with one '/'
    gt = make_tar(members(1))                                        # member 4 = etc/config/goi_config
    g["gnu_prefix"] = envelope(gz(patch_header(gt, 4, prefix="w489pfx")))            # busybox: w489pfx/etc/config/…
    g["gnu_split"] = envelope(gz(patch_header(gt, 4, prefix="etc/config", name="goi_config")))
    g["gnu_split_slash"] = envelope(gz(patch_header(gt, 4, prefix="etc/config/", name="/goi_config")))
    g["ustar_split"] = envelope(gz(patch_header(make_tar(members(1), fmt=tarfile.USTAR_FORMAT), 4,
                                                prefix="etc/config", name="goi_config")))
    g["gnu_prefix_dotdot"] = envelope(gz(patch_header(gt, 4, prefix="..")))         # busybox strips "../": refused
    lines = b[len("begin-base64 644 goi_config@"):-len("@====@")].split("@")
    g["short_marked"] = "begin-base64 644 goi_config@" + "@".join(lines[:13]) + "@====@"   # W467's 834-char case
    g["trunc"] = "begin-base64 644 goi_config@" + "@".join(lines[:18]) + "@====@"          # > 1000 chars, cut gzip
    for k, v in g.items():
        open("%s/goi/%s.txt" % (out, k), "w").write(v)
    gc = [
        "base - ok", "recal base ok", "base base ok", "badtext base ok", "newopt base ok", "ustar base ok",
        "moved base refuse option transmitter.P0_0 is missing", "dropopt base refuse option monitor.Dref1_PL2 is missing",
        "badnum base refuse option monitor.MPDxt_PL1 is not a number", "badcsv - refuse is not a number",
        "typ base refuse Type= line differs", "omit base refuse member etc/optic/goi_age is missing",
        "omit - ok", "nouci - refuse no etc/config/goi_config", "extra - refuse not listed in /etc/goiupgrade.conf",
        "abs - refuse unsafe member name", "dotdot - refuse unsafe member name", "link - refuse not a regular file",
        "age - refuse not an integer", "short - refuse size 834 outside", "nosuffix - refuse does not end with",
        "noprefix - refuse does not start with", "space - refuse is not base64", "pad_mid - refuse padding before the end",
        "linelen - refuse characters (need 4..76", "toolong - refuse outside the known range",
        "short_marked - refuse outside the known range", "trunc - refuse gzip: truncated",
        "tarsum - refuse bad header checksum at block 2",
        "big_ok base ok", "gnu_prefix - refuse 'w489pfx/etc/config/goi_config' is not listed", "gnu_split base ok",
        "gnu_split_slash base ok", "ustar_split base ok", "gnu_prefix_dotdot - refuse unsafe member name",
    ]
    open(out + "/goi/cases.txt", "w").write("\n".join(gc) + "\n")

    os.makedirs(out + "/ploam", exist_ok=True)
    pv = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ploam_vectors.json"), encoding="utf-8"))
    hx = lambda v: v.encode("utf-8").hex() if v else "-"
    pl = ["E %s %s %s %s" % (hx(c["fmt"]), hx(c["value"]), c["result"], c["bytes"] or "-") for c in pv["encode"]]
    pl += ["D %s %s %s" % (c["bytes"], c["fmt"], hx(c["value"])) for c in pv["decode"]]
    pl += ["V %s %s %s" % (hx(c["env"]), c["form"], c["bytes"] or "-") for c in pv["env"]]
    open(out + "/ploam/cases.txt", "w").write("\n".join(pl) + "\n")


if __name__ == "__main__":
    main()
