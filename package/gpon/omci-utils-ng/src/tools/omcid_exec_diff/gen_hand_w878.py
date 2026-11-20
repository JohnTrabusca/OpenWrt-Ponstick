#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""gen_hand_w878.py — writes hand_w878_tblcopy.txt, the exec-diff feed of W878 (TASKS #652,
port_scoping/a4_specs/W878_misc_table_copies.md): table copies of misc and non-misc classes held at once in stock2's ONE
copy store (5 slots, me_tbl_copy_empty_get 0x409b94: the keyed slot, else the first invalid, else the FIRST valid evicted;
the 60-s timeout @0x4298e0 / @0x429a16), so our omcid — whose misc group kept 4 snapshots of its own until W878 — must answer
every Get / Get-Next as stock2's does.

    python3 omci-utils-ng/tools/omcid_exec_diff/gen_hand_w878.py [OUT]   (default: hand_w878_tblcopy.txt beside this script)

Run the feed with the template data_1g_8q_us1280_ds512.ini (its ME 158 0) at OMCC 0xA2:
    --hand-file …/hand_w878_tblcopy.txt --mib data_1g_8q_us1280_ds512.ini --lct --omcc 162 --ours …/omcid_xdiff --then-reset

What it drives:
  * the provisioning of r604 wacke PPTP's Creates (as gen_hand_w874.py): 45 0x0001, the GEM IWTP bridge port 47 0x0101 and
    the UNI one 47 0x2081 (each makes its ME 48 / 49 / 50 / 79), the multicast IWTP 281 0x0fff + 3 IPv4 rows, ME 171 0x2081
    + 3 RX VLAN rows, ME 305 0x0001
  * PHASE 1 — six copies at once across the classes: Get 171 (slot 0), 281 (1), 50 0x0101 (2), 49 0x0101 (3), 158 0 (4);
    171 again (its own slot, read LAST); then 305 attr 2 — the sixth, which evicts slot 0 = 171 (not the oldest copy, 281).
    The Get-Nexts that tell which copy is gone and which are kept, then more Gets of 49 / 50 0x2081 and 305 attr 3 rolling
    slot 0, and 171 copied again
  * PHASE 2 — the timeout: a `pause 65` (real time; both daemons run on the host's clock), then Get-Next of every copy (each
    expired -> 3), then new Gets: an expired copy's KEY still picks its own slot
Every frame is a baseline frame. Limitations: ME 49 has no rows (the fake driver models no MAC filter lists) and ME 50's walk
reads the model's empty short-forward table — both copies are 0 bytes, which still hold a slot; a failed copy (a slot valid
with no timeout, @0x4298a4) needs ME 50 without its ME 47, which no OLT frame makes (the unit test t_w878_copies covers it);
the 65 s of the pause add ~2 min to the run (one per daemon)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    if len(sys.argv) > 2 or (len(sys.argv) == 2 and sys.argv[1].startswith("-")):
        print(__doc__ if sys.argv[1:] in (["-h"], ["--help"]) else "usage: gen_hand_w878.py [OUT.txt]  (default: hand_w878_tblcopy.txt beside it)")
        return 0 if sys.argv[1:] in (["-h"], ["--help"]) else 2
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "hand_w878_tblcopy.txt")
    lines = []
    tci = [0x8000]

    def f(act, cls, inst, hexs="", note=""):
        lines.append("0x%04x  %-3d %-5d 0x%04x %s%s" % (tci[0], act, cls, inst, hexs, ("  # " + note) if note else ""))
        tci[0] += 1

    def pause(secs, note):
        lines.append("pause %d  # %s" % (secs, note))

    C, S, G, GN = 4, 8, 9, 26
    T171, T281, T50, T49, T158, T305A, T305B = ((171, 0x2081, "0400"), (281, 0x0fff, "0080"), (50, 0x0101, "8000"),
                                                (49, 0x0101, "8000"), (158, 0x0000, "2000"), (305, 0x0001, "4000"),
                                                (305, 0x0001, "2000"))

    def get(t, note):
        f(G, t[0], t[1], t[2], note)

    def nxt(t, seq, note):
        f(GN, t[0], t[1], t[2] + "%04x" % seq, note)

    # ---- the provisioning (r604 wacke PPTP's Create contents, as gen_hand_w874.py)
    f(C, 45, 0x0001, "010101ffff0f0005000f0000000000012c", "MAC bridge service profile 1")
    f(C, 268, 0x0105, "01058000038007000000870000", "GEM port network CTP 0x0105 (port 0x105)")
    f(C, 266, 0x0105, "010501000100000fff", "GEM IWTP 0x0105")
    f(C, 47, 0x0101, "0001010501050000000101010000", "bridge port 0x0101: the GEM IWTP (+ its 48 / 49 / 50 / 79)")
    f(C, 47, 0x2081, "0001210101010000000101010000", "bridge port 0x2081: PPTP UNI 0x0101 (+ its 48 / 49 / 50 / 79)")
    f(C, 268, 0x0fff, "0fff800002800700000000000000", "GEM port network CTP 0x0fff (multicast, DS)")
    f(C, 281, 0x0fff, "0fff01000100000fff00", "multicast GEM IWTP 0x0fff")
    f(C, 47, 0x01ff, "00011f060fff0000000101010000", "bridge port 0x01ff: the multicast IWTP")
    for k in range(3):
        f(S, 281, 0x0fff, "0080" + "0fff%04x" % k + "e801%02x00" % k + "e801%02xff" % k, "281 IPv4 row %d" % (k + 1))
    f(C, 171, 0x2081, "002081", "171 0x2081 (association 0: bridge port 0x2081)")
    for k in range(3):
        w0 = 0x90000000 | ((k + 1) & 0x1fff) << 15
        f(S, 171, 0x2081, "0400" + "%08x" % w0 + "90000000" + "000f0000" + "000f0000", "171 row %d" % (k + 1))
    f(C, 305, 0x0001, "", "Dot1ag CFM stack 1")
    # ---- PHASE 1: six copies at once, misc and non-misc
    get(T171, "copy 1: 171 attr 6 -> slot 0")
    get(T281, "copy 2: 281 attr 9 -> slot 1")
    get(T50, "copy 3: 50 0x0101 -> slot 2 (the 1,024-row walk)")
    get(T49, "copy 4: 49 0x0101 -> slot 3")
    get(T158, "copy 5: 158 attr 3 -> slot 4 (the store is full)")
    get(T171, "171 again: its own slot 0, now the copy read LAST")
    get(T305A, "copy 6: 305 attr 2 -> evicts slot 0 = 171 (the FIRST valid, not 281, the oldest)")
    nxt(T171, 0, "171's copy is gone -> 3")
    nxt(T281, 0, "281 kept: chunk 0")
    nxt(T281, 1, "281: chunk 1 (the last 7 B)")
    nxt(T281, 2, "281: past the end -> 3")
    nxt(T50, 0, "50: a 0-byte copy -> 3")
    nxt(T158, 0, "158: a 0-byte copy -> 3")
    nxt(T305A, 0, "305 attr 2: a 0-byte copy -> 3")
    f(G, 49, 0x2081, "8000", "copy 7: 49 0x2081 -> evicts slot 0 = 305 attr 2")
    nxt(T305A, 0, "305 attr 2 gone -> 3")
    f(G, 50, 0x2081, "8000", "copy 8: 50 0x2081 -> evicts slot 0 = 49 0x2081")
    get(T305B, "copy 9: 305 attr 3 -> evicts slot 0 = 50 0x2081")
    nxt(T281, 0, "281 still kept")
    get(T171, "171 copied again -> evicts slot 0 = 305 attr 3")
    nxt(T171, 0, "171: chunk 0")
    nxt(T171, 1, "171: chunk 1")
    get(T281, "281 re-read (its own slot 1): the timeout re-armed")
    # ---- PHASE 2: the 60-s timeout
    pause(65, "65 s: every copy's timeout (60 s after its last use) has fired in stock2")
    nxt(T281, 0, "281 expired -> 3")
    nxt(T171, 0, "171 expired -> 3")
    get(T158, "158 again: its own (expired) slot 4")
    get(T49, "49 0x0101 again: its own slot 3")
    get(T281, "281 again: its own slot 1")
    nxt(T281, 0, "281: chunk 0 of the new copy")
    with open(out, "w") as fp:
        fp.write("# hand_w878_tblcopy.txt — GENERATED by gen_hand_w878.py (W878, TASKS #652): table copies of misc and non-misc\n"
                 "# classes held at once in the 5-slot store, then the 60-s timeout.\n")
        fp.write("# Run: --hand-file …/hand_w878_tblcopy.txt --mib data_1g_8q_us1280_ds512.ini --lct --omcc 162 --ours …/omcid_xdiff"
                 " --then-reset\n")
        fp.write("# TCI ACTION CLASS INSTANCE [CONTENT-HEX]   (actions: 4 Create, 8 Set, 9 Get, 26 Get next); `pause S` = wait S s\n")
        fp.write("\n".join(lines) + "\n")
    print("gen_hand_w878: %d frames -> %s" % (sum(1 for l in lines if not l.startswith("pause")), out))


if __name__ == "__main__":
    sys.exit(main())
