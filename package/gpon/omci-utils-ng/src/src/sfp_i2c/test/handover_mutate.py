#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""handover_mutate.py — W922 (TASKS #657 D2 step 3): do sbx_diff's hand-over checks BITE?

The rule (sfp_img.c sfp_ident_changed, sfp_i2c.c sfp_same_image, sfp_daemon.c flush_saves): when the daemon's D7 save STORES an
A2 image whose identity fields (serial, PLOAM password / LOID pair in the image's auth mode, equipment id, vendor id) differ from
the stored one — a HOST write — ours hands exactly those fields to config_onu (`config_onu host_identity <fields>`; the sandbox
build records the request, sfp_io_fake.c sio_handover). sbx_diff checks it on every daemon row (handover_check, against an
independent python model) and pins the rows that write identity bytes (chk_handover). This script rebuilds
build/mips/sfp_i2c.sbx with ONE source mutation at a time — with the exact compile command `make -n` prints for it (sbx_mut.py) —
and requires each mutant to turn its named rows UNEXPECTED; the unmutated build must pass the rows first. The runner is
tools/mutlib.py (control first, needles exactly once, mutants in parallel, each with its own sandbox under --mut-dir).

  handover_mutate.py --make-dir <omci-utils-ng> --mut-dir <scratch dir> --sandbox <port_scoping/omci_utils/sandbox_w472>
rc 0 every mutant CAUGHT · 1 a mutant SURVIVED · 2 BROKEN (no compile command, a mutation text not found exactly once, a mutant
that does not compile, the control failing, sbx_diff not producing a row)
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbx_mut as sm  # noqa: E402

# the daemon rows whose host writes reach the stored A2 image (the identity bytes, and others that must hand over nothing)
ROWS = "dm_ident_serial|dm_coalesce|dm_zero_thr|dm_hostbytes|dm_page|dm_wp_on"
# (name, file under src/sfp_i2c, old text (must occur exactly once), new text, rows that must go UNEXPECTED)
MUTANTS = [
    # the hand-over itself dropped: a host write lasts until the next start again (W771 FD3)
    ("no_handover", "sfp_daemon.c", "\t\tint h = sio_handover(fields, str_eq(why, \"host write\") ? 0 : 3000);",
     "\t\tint h = 0;\n\t\t(void)fields;",
     ["dm_ident_serial", "dm_coalesce", "dm_zero_thr"]),
    # every identity field named whatever changed: a save of other bytes would rewrite the configuration
    ("names_all", "sfp_i2c.c", "c->ident[i] = sfp_ident_changed(st, c->img[i]);", "c->ident[i] = SFP_ID_ALL;",
     ["dm_ident_serial", "dm_coalesce", "dm_hostbytes"]),
    # the serial's bytes not compared
    ("serial_ignored", "sfp_img.c", "\tif (memcmp(stored + 233, now + 233, 8)) m |= SFP_ID_SERIAL;\n", "",
     ["dm_ident_serial"]),
    # the password counted outside its auth mode... and the LOID pair in mode 2: the coalesced A2[200..202] save names them all
    ("mode_ignored", "sfp_img.c", "\tif (now[232] == 1 && (mode || memcmp(stored + 191, now + 191, 24))) m |= SFP_ID_LOID;",
     "\tif (memcmp(stored + 191, now + 191, 24)) m |= SFP_ID_LOID;", ["dm_coalesce"]),
]


def control_ok(r0):
    """the unmutated build passes every row"""
    names = [n for n in r0 if re.match("^(%s)$" % ROWS, n)]
    return len(names) == len(ROWS.split("|")) and all(r0[n] in ("IDENTICAL", "DOCUMENTED") for n in names)


if __name__ == "__main__":
    sys.exit(sm.unexpected_rows_main("handover_mutate", MUTANTS, "^(%s)$" % ROWS, control_ok))
