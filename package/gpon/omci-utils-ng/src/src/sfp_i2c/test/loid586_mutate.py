#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""loid586_mutate.py — TASKS #586 (W751): do the auth-mode rows of sbx_diff BITE?

The rule (sfp_img.h sfp_loid_write_mode, sfp_i2c.c set_field / patch_stored_image / loid_clear_mode): an EMPTY write of the LOID
(-i9) or the LOID password (-i10) no longer forces A2[232] = 1. sbx_diff's rows w523_loid_set_clear and s586_* hold ours to the
decided mode against stock2's ELF (which ends in 1). This script rebuilds build/mips/sfp_i2c.sbx with ONE source mutation at a
time — with the exact compile command `make -n` prints for it (sbx_mut.py) — and requires each mutant to turn its named rows
UNEXPECTED; the unmutated build must pass those rows first. The runner is tools/mutlib.py (control first, needles exactly once,
mutants in parallel, each with its own sandbox under --mut-dir, removed once caught).

  loid586_mutate.py --make-dir <omci-utils-ng> --mut-dir <scratch dir> --sandbox <port_scoping/omci_utils/sandbox_w472>
rc 0 every mutant CAUGHT · 1 a mutant SURVIVED · 2 BROKEN (no compile command, a mutation text not found exactly once, a mutant
that does not compile, the control failing, sbx_diff not producing a row)
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbx_mut as sm  # noqa: E402

ROWS = "w523_loid_set_clear|s586_|s1036_"
# (name, file under src/sfp_i2c, old text (must occur exactly once), new text, rows that must go UNEXPECTED)
MUTANTS = [
    ("env_restore_off", "sfp_img.c", "if (env_pw) { *pw = env_pw; return 2; }", "if (env_pw) return 1;",
     ["w523_loid_set_clear", "s586_set_clear_both", "s586_unloaded_clear"]),
    ("keep_pw_off", "sfp_img.c", "if (idx == 9) *pw = pw_before;", "(void)pw_before;", ["s586_clear_on_pw"]),
    ("other_half_ignored", "sfp_img.c", "if (sfp_loid_has_value(a2 + o->off, o->len)) return 1;", "(void)o;",
     ["s586_lpwd_remains"]),
    ("no_npw_stock_mode", "sfp_img.c", "if (env_pw) { *pw = env_pw; return 2; }\n\treturn 0;",
     "if (env_pw) { *pw = env_pw; return 2; }\n\treturn 1;", ["s586_no_npassword", "s586_npassword_upper_lo", "s586_npassword_upper_hi"]),
    ("canon_any_case", "sfp_img.c", "if (a > 15 || hx[a] != t[2]) return false;", "if (a > 15) return false;",
     ["s586_npassword_upper_hi"]),
    ("canon_any_case2", "sfp_img.c", "if (b > 15 || hx[b] != t[3]) return false;", "if (b > 15) return false;",
     ["s586_npassword_upper_lo"]),
    ("device_pw_off", "sfp_i2c.c", "if (pw) dev_set(1, pw, 10, 191);", "(void)pw;", ["s586_clear_on_pw"]),
    ("stored_path_off", "sfp_i2c.c", "if (minor == 1 && (idx == 9 || idx == 10) && !sfp_loid_has_value(field, len)) {",
     "if (0 && minor == 1 && (idx == 9 || idx == 10) && !sfp_loid_has_value(field, len)) {", ["s586_unloaded_clear"]),
    # W1036 (W1044 O1): a PLOAM password clear gives the factory mode 0 (stock2: 2); in LOID mode it writes nothing
    ("pw_clear_mode2", "sfp_img.c", "\treturn prev == 2 ? 0 : prev;", "\treturn 2;", ["s1036_pw_clear", "s1036_pw_clear_unloaded"]),
    ("pw_clear_loid_written", "sfp_img.c", "\t\t*write = false;", "\t\t*write = true;", ["s1036_pw_clear_loid_mode"]),
    ("stored_pw_mode2", "sfp_i2c.c", "\t\t\timg[232] = sfp_pw_write_mode(field, prev, &wr);", "\t\t\timg[232] = 2; wr = true;",
     ["s1036_pw_clear_unloaded"]),
]


def control_ok(r0):
    """the unmutated build passes every row"""
    names = [n for n in r0 if re.match(ROWS, n)]
    return len(names) >= 10 and all(r0[n] in ("IDENTICAL", "DOCUMENTED") for n in names)


if __name__ == "__main__":
    sys.exit(sm.unexpected_rows_main("loid586_mutate", MUTANTS, ROWS, control_ok))
