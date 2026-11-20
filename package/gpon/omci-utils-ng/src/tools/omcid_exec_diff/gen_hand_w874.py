#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""gen_hand_w874.py — writes hand_w874_bounds.txt, the exec-diff feed of W874 (TASKS #648 (4) + the omcid-wide census,
port_scoping/a4_specs/W874_omcid_bounds.md): each pool / table our omcid held in a fixed static array, driven ONE PAST the old
bound by OLT frames, so stock2's omcid (a malloc per object, no count limit) and ours must answer alike.

    python3 omci-utils-ng/tools/omcid_exec_diff/gen_hand_w874.py [OUT]   (default: hand_w874_bounds.txt beside this script)

Run the feed with the template data_1g_8q_us1280_ds512.ini at OMCC 0xA2 (ME 310's attribute 6 is OMCC-gated):
    --hand-file …/hand_w874_bounds.txt --mib data_1g_8q_us1280_ds512.ini --lct --omcc 162 --ours …/omcid_xdiff --then-reset

What it drives (the old bound of ours in brackets):
  * the provisioning of r604 wacke PPTP (its encoder's Create contents): 45 0x0001, 268 0x0105 + 266 0x0105 + 47 0x0101,
    47 0x2081 on PPTP UNI 0x0101, a multicast GEM port 268 0x0fff + 281 0x0fff + 47 0x01ff
  * ME 281 0x0fff: 70 IPv4 address rows [64] and 40 IPv6 rows [32], each table's size read back
  * ME 309 0x0001 + a SACL row of 300 addresses, then ME 310 0x2081 (its update applies one static group per address: the
    MCC's 256 static groups), 20 service package rows [16], the package table's size
  * ME 309 0x0002 .. 0x000c: 11 more operations profiles [8 per class]
  * ME 171 0x2081 on bridge port 0x2081 + 130 RX VLAN table rows whose filter matches no rule [128 rows with the defaults],
    the table's size; then sudo's B rows k41-k50 (real rules, an IPv6 / IPv4 Ethertype: the custom Ethertype registration's
    FIO_GPE_EXT_VLAN_CUSTOM_SET, W874 §4)
  * ME 310 0x2081 deleted (its teardown removes the 300 static groups — in both daemons at the same frame)
  * ME 272 0x1000 .. 0x1351: 850 GAL Ethernet profiles (a Create runs the class init only — no driver call) — the MIB past
    its 512 static nodes and the upload past its 1,024 static entries [512 / 1,024]; then MIB upload and the upload's last
    upload-next commands
Every row / Create is a baseline frame (content <= 32 B). Limitations: one OLT session's shape only; the MCC's joins (a LAN
side), ME 49 / 301 rows and the PM contexts are not driven here (the fake driver models no MAC filter lists; the PM classes
need a GEM CTP per ME) — the unit tests t_w874_* cover them."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "hand_w874_bounds.txt")
    lines = []
    tci = [0x8000]

    def f(act, cls, inst, hexs="", note=""):
        lines.append("0x%04x  %-3d %-5d 0x%04x %s%s" % (tci[0], act, cls, inst, hexs, ("  # " + note) if note else ""))
        tci[0] += 1

    C, S, G, GN, UP, UPN = 4, 8, 9, 26, 13, 14
    # ---- the provisioning (r604 wacke PPTP's Create contents, from its encoder)
    f(C, 45, 0x0001, "010101ffff0f0005000f0000000000012c", "MAC bridge service profile 1")
    f(C, 268, 0x0105, "01058000038007000000870000", "GEM port network CTP 0x0105 (port 0x105)")
    f(C, 266, 0x0105, "010501000100000fff", "GEM IWTP 0x0105")
    f(C, 47, 0x0101, "0001010501050000000101010000", "bridge port 0x0101: the GEM IWTP")
    f(C, 47, 0x2081, "0001210101010000000101010000", "bridge port 0x2081: PPTP UNI 0x0101")
    f(C, 268, 0x0fff, "0fff800002800700000000000000", "GEM port network CTP 0x0fff (multicast, DS)")
    f(C, 281, 0x0fff, "0fff01000100000fff00", "multicast GEM IWTP 0x0fff")
    f(C, 47, 0x01ff, "00011f060fff0000000101010000", "bridge port 0x01ff: the multicast IWTP")
    # ---- ME 281: 70 IPv4 rows (secondary index k) and 40 IPv6 rows
    for k in range(70):
        f(S, 281, 0x0fff, "0080" + "0fff%04x" % k + "e801%02x00" % k + "e801%02xff" % k, "281 IPv4 row %d" % (k + 1))
    f(G, 281, 0x0fff, "0080", "Get attr 9: 70 x 12 = 840")
    for k in range(40):
        f(S, 281, 0x0fff, "0040" + "0fff%04x" % k + "00000001" + "00000009" + "ff3e" + "00" * 10, "281 IPv6 row %d" % (k + 1))
    f(G, 281, 0x0fff, "0040", "Get attr 10: 40 x 24 = 960")
    # ---- ME 309 0x0001 + a SACL of 300 addresses (232.0.0.1 .. 232.0.1.44), then ME 310 0x2081 and 20 packages
    f(C, 309, 0x0001, "0200000000000000000000000000007d00000064010000", "309 0x0001")
    f(S, 309, 0x0001, "0100" + "4001" + "0fff" + "0000" + "00000000" + "e8000001" + "e800012c" + "00000000" + "0000",
      "SACL row: 300 addresses")
    f(C, 310, 0x2081, "00000100000000000000", "310 0x2081 (profile 1): 300 static groups")
    for k in range(20):
        f(S, 310, 0x2081, "0400" + "40%02x" % k + "%04x" % (100 + k) + "0004" + "000003e8" + "0001" + "00" * 8,
          "310 package row %d" % (k + 1))
    f(G, 310, 0x2081, "0400", "Get attr 6: 20 x 20 = 400")
    # ---- 11 more ME 309 instances (the 9th of the class past the old 8)
    for k in range(2, 13):
        f(C, 309, k, "0200000000000000000000000000007d00000064010000", "309 0x%04x" % k)
    # ---- ME 171 on bridge port 0x2081 + 130 rows that match no rule (priority 9: neither a tag nor a default)
    f(C, 171, 0x2081, "002081", "171 0x2081 (association 0: bridge port 0x2081)")
    for k in range(130):
        w0 = 0x90000000 | ((k + 1) & 0x1fff) << 15
        f(S, 171, 0x2081, "0400" + "%08x" % w0 + "90000000" + "000f0000" + "000f0000", "171 row %d (no rule)" % (k + 1))
    # sudo's B session k41-k50 (W871 §6 (b)): his OLT's ME 171 rows on the same table — rules the hardware takes, two of them
    # filtering an Ethertype (IPv6 0x86dd, IPv4): the custom Ethertype registration issues FIO_GPE_EXT_VLAN_CUSTOM_SET (W874 §4:
    # stock2 exchanges 32 B; ours did 84)
    for k, row in enumerate(("f800000080005000ffffffffffffffff", "f800000080005004ffffffffffffffff",
                             "f800000080325000402f000000080322", "f8000000f0325004002f0000000a0322",
                             "f8000000f0325001002f0000000a0322", "f8000000f0325003002f0000000a0322",
                             "f8000000f0325002002f0000000a0322", "f8000000f0325000002f000000000322",
                             "f800000080005000402f000000080322", "f800000080005004402f000000080322")):
        f(S, 171, 0x2081, "0400" + row, "171: sudo's B row k%d" % (41 + k))
    f(G, 171, 0x2081, "0400", "Get attr 6: the 133 rows + B's")
    # ---- 850 ME 272: the MIB past 512 nodes, the upload past 1,024 entries
    for k in range(850):
        f(C, 272, 0x1000 + k, "0030", "272 0x%04x" % (0x1000 + k))
    # ---- ME 310 deleted before the end: its teardown removes the 300 static groups in BOTH daemons. Left to the MIB reset,
    # stock2 removes them at 310's teardown and ours at 309's (OMCID-FIX(acl fwd rem client): stock2's 309 removal names the
    # client 0xff x 16, which no group holds) — the same calls in another order (W874 §6)
    f(6, 310, 0x2081, "", "Delete 310 0x2081: the 300 static groups removed")
    f(UP, 2, 0, "", "MIB upload: the command count (past 1,024)")
    for s in (0, 1, 1020, 1024, 1025, 1100):
        f(UPN, 2, 0, "%04x" % s, "MIB upload next %d" % s)
    with open(out, "w") as fp:
        fp.write("# hand_w874_bounds.txt — GENERATED by gen_hand_w874.py (W874, TASKS #648 (4)): every pool past its old bound.\n")
        fp.write("# Run: --hand-file …/hand_w874_bounds.txt --mib data_1g_8q_us1280_ds512.ini --lct --omcc 162 --ours …/omcid_xdiff"
                 " --then-reset\n")
        fp.write("# TCI ACTION CLASS INSTANCE [CONTENT-HEX]   (actions: 4 Create, 6 Delete, 8 Set, 9 Get, 13 MIB upload, 14 MIB upload next)\n")
        fp.write("\n".join(lines) + "\n")
    print("gen_hand_w874: %d frames -> %s" % (len(lines), out))


if __name__ == "__main__":
    main()
