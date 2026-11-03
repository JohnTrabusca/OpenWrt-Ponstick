#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""ue_vectors.py — synthetic calibrations for ue_test.c (W841): gen_vectors.make_goi's FAKE calibration (the units' member
names, section/option names and CSV shapes; every number invented — never a unit's values, D12).

  ue_vectors.py <out dir>
writes goi_a.val (seed 1), goi_a2.val (seed 1 encoded again), goi_b.val (seed 2), goi_a.uci / goi_b.uci (their
etc/config/goi_config members), goi_a_fmt.uci (goi_a.uci reformatted: double quotes, other blanks, a comment — the same
options, so a normalised compare must call it equal).
W844 (TASKS #637, the reset): a2_in.val — a SYNTHETIC A2 EEPROM image (640 bytes, invented: thresholds 1..40, a fake ISP serial,
a fake LOID / LOID password, a fake equipment / vendor id, auth mode 1) in sfp_i2c's stored text form (encoded HERE, independently
of sfp_img.c: "begin-base64 644 sfp_a2_info " + "@" + base64 per 45-byte chunk + "@====@"); a2_out_fs.val / a2_out_keep.val — the
same image as the reset must leave it (identity fields zero, A2[232] = 0, the serial := FAKE00000001's 8 bytes / kept), computed
here by hand from the field table of W834 §1.3; a2_noncanon.val — a2_in's bytes in 48-byte chunks (decodes, but sfp_i2c would never
write it: the reset must refuse to rewrite it).
W876 (a restore of THIS module's own archive): a2_own_thr.val — a2_out_keep's identity fields with OTHER thresholds and DDM bytes (the
backup's own image: a restore over a2_in takes only its identity fields, giving a2_out_keep exactly); a2_pw.val — a2_in with another
PLOAM password over the LOID's head and auth mode 2 (the env after another module's archive and its boot)."""
import base64, os, sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "config_onu", "test"))
from gen_vectors import make_goi, members  # noqa: E402


def uci_member(seed):
    for name, data in members(seed):
        if name == "etc/config/goi_config":
            return data if isinstance(data, str) else data.decode()
    raise SystemExit("BROKEN PROBE: no etc/config/goi_config member")


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    a, a2, b = make_goi(1), make_goi(1), make_goi(2)
    if a != a2 or a == b:
        raise SystemExit("BROKEN PROBE: make_goi is not a function of its seed")
    for n, v in (("goi_a.val", a), ("goi_a2.val", a2), ("goi_b.val", b)):
        open(os.path.join(out, n), "w").write(v + "\n")
    ua, ub = uci_member(1), uci_member(2)
    if ua == ub:
        raise SystemExit("BROKEN PROBE: the two calibrations' UCI files are equal")
    open(os.path.join(out, "goi_a.uci"), "w").write(ua)
    open(os.path.join(out, "goi_b.uci"), "w").write(ub)
    fmt = "# reformatted by hand\n" + ua.replace("'", '"').replace("\toption ", "  option   ")
    if fmt == ua:
        raise SystemExit("BROKEN PROBE: the reformatting changed nothing")
    open(os.path.join(out, "goi_a_fmt.uci"), "w").write(fmt)
    a2 = bytearray((i * 7 + 3) & 0xff for i in range(640))
    a2[0:40] = bytes(range(1, 41))
    a2[95] = sum(a2[0:95]) & 0xff
    def field(off, ln, data):
        a2[off:off + ln] = data.ljust(ln, b"\0")[:ln]
    field(512, 20, b"FAKEEQUIP")             # equipment id
    field(532, 4, b"FAKV")                   # vendor id
    field(191, 24, b"FAKELOID0001")          # LOID (its first 10 bytes are the PLOAM password field)
    field(215, 12, b"FAKEPW01")              # LOID password
    a2[232] = 1                              # auth mode: LOID
    field(233, 8, b"ISPX\x12\x34\x56\x78")    # the ISP serial ISPX12345678
    open(os.path.join(out, "a2_in.val"), "w").write(enc(bytes(a2), 45) + "\n")
    open(os.path.join(out, "a2_noncanon.val"), "w").write(enc(bytes(a2), 48) + "\n")
    for name, sn in (("a2_out_fs.val", b"FAKE\x00\x00\x00\x01"), ("a2_out_keep.val", None)):
        r = bytearray(a2)
        r[512:532] = bytes(20)
        r[532:536] = bytes(4)
        r[191:227] = bytes(36)
        r[232] = 0
        if sn:
            r[233:241] = sn
        open(os.path.join(out, name), "w").write(enc(bytes(r), 45) + "\n")
        if not sn:
            # W876: THIS module's own backup image — a2_out_keep's identity fields, but OTHER thresholds and DDM bytes (what the
            # unit itself or a threshold restore changed since the backup): a restore takes only the identity fields from it, so
            # the result over a2_in is a2_out_keep byte for byte
            o = bytearray(r)
            o[0:40] = bytes(range(41, 81))
            o[96:106] = bytes(range(200, 210))
            open(os.path.join(out, "a2_own_thr.val"), "w").write(enc(bytes(o), 45) + "\n")
    # W876: the spare's state after another module's archive and its boot — a2_in with ANOTHER PLOAM password over the LOID's head
    # and the auth mode 2 (config_onu init's last write, `sfp_i2c -g` then mirrors it into nPassword)
    p = bytearray(a2)
    p[191:201] = b"FAKEPWBBBB"
    p[232] = 2
    open(os.path.join(out, "a2_pw.val"), "w").write(enc(bytes(p), 45) + "\n")
    return 0


def enc(data, chunk):
    return ("begin-base64 644 sfp_a2_info " + "".join("@" + base64.b64encode(data[i:i + chunk]).decode()
                                                     for i in range(0, len(data), chunk)) + "@====@")


if __name__ == "__main__":
    sys.exit(main())
