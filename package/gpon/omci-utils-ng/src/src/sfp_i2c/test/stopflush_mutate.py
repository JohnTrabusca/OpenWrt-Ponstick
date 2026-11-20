#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""stopflush_mutate.py — W1038 (R4 #1): does sbx_diff's stop-flush row BITE?

The rule (sfp_daemon.c, the end of the loop): the EEPROM monitor's stop is waited for by every orderly shutdown (omci_ngd.init:
K05, service_stopped), inside NGD_MOD_STOP_MS — so a save pending at SIGTERM waits for the env lock SFP_STOP_LOCK_MS (3 s), not
the loop's 10 s, and a save it could not store is SAID (one error line), never dropped silently. sbx_diff's dm_stop_locked holds
the env lock 12 s across the stop and requires both; dm_stop_flush (F9) requires the flush itself. This script rebuilds
build/mips/sfp_i2c.sbx with ONE source mutation at a time (sbx_mut.py: the exact compile command `make -n` prints) and requires
each mutant to turn its named rows UNEXPECTED; the unmutated build must pass the rows first (tools/mutlib.py).

  stopflush_mutate.py --make-dir <omci-utils-ng> --mut-dir <scratch dir> --sandbox <port_scoping/omci_utils/sandbox_w472>
rc 0 every mutant CAUGHT · 1 a mutant SURVIVED · 2 BROKEN (as handover_mutate.py)
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbx_mut as sm  # noqa: E402

ROWS = "dm_stop_locked|dm_stop_flush"
# (name, file under src/sfp_i2c, old text (must occur exactly once), new text, rows that must go UNEXPECTED)
MUTANTS = [
    # the loop's 10-s lock wait at the stop (HEAD before W1038): past the shutdown's bound
    ("stop_loop_lock_wait", "sfp_daemon.c", "\tenv_lock_wait_ms(SFP_STOP_LOCK_MS);\n\tflush_saves(\"stop\");",
     "\tflush_saves(\"stop\");", ["dm_stop_locked"]),
    # a save the stop could not store dropped without a word
    ("stop_loss_silent", "sfp_daemon.c", "\tif (D.dirty[0] || D.dirty[1] || D.dirty[2])\n\t\tslog(LOG_ERR, \"stopping with",
     "\tif (0)\n\t\tslog(LOG_ERR, \"stopping with", ["dm_stop_locked"]),
    # no flush at the stop at all
    ("stop_no_flush", "sfp_daemon.c", "\tflush_saves(\"stop\");\n", "", ["dm_stop_flush"]),
]


def control_ok(r0):
    """the unmutated build passes every row"""
    names = [n for n in r0 if re.match("^(%s)$" % ROWS, n)]
    return len(names) == len(ROWS.split("|")) and all(r0[n] in ("IDENTICAL", "DOCUMENTED") for n in names)


if __name__ == "__main__":
    sys.exit(sm.unexpected_rows_main("stopflush_mutate", MUTANTS, "^(%s)$" % ROWS, control_ok))
