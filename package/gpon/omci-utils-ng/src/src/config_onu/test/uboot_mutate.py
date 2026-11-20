#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""uboot_mutate.py — every write-path rule of the U-Boot page verbs (TASKS #497, co_uboot.c / co_uboot_cmd.c) is load-bearing:
each mutant removes ONE rule in a COPY of src/config_onu, builds config_onu from it (the shipped flavour, MTD switch 1, as
mutate.py builds its drop-in) and runs test/uboot_e2e.py --only <its cases>: every named case must FAIL.

A CONTROL build of the unmutated copy must pass every e2e case first; a needle that does not occur exactly once is BROKEN
(rc 2), never a pass. Nothing outside --work is written.
NOT MUTATED HERE, and why (DATA): the W523 credential guard inside co_env_set (omng_envguard.h) — every credential name is
outside this verb's allow-list, so the allow-list refuses first and the guard is unreachable through uboot_set; its own
proof is src/common/envguard_test.py (make test-common-envguard).

usage: uboot_mutate.py --top <omci-utils-ng> --work <abs dir ending in /build/scratch/config_onu_uboot_mut> --cc <cross gcc>
                       --cflags "<STATICFL + -DCONFIG_ONU_MTD_WRITE=1>" --ldflags "<LDSTATIC>" [--only name,...]
rc 0 every mutant caught · 1 a mutant survived · 2 BROKEN
The control and the mutants run in parallel (each in its own <work>/<name>, built and e2e-run there; tools/test_slots.py's
pool bounds them); the lines are printed afterwards in the order below, and output stops at the first BROKEN exactly as
the serial loop did (TASKS #512). OMNG_TEST_SLOTS=1 = one at a time, in order.
"""
import argparse, os, re, shlex, shutil, subprocess, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
import test_slots  # noqa: E402  (TASKS #512: the control and every mutant build + run at once, under the machine-wide pool)
import mkvars  # noqa: E402  (config_onu's program as make expands it, and the copy layout — 2026-10-25)
TOP = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
IN_CO, OTHERS = mkvars.co_program(TOP)
INC = mkvars.omng_inc(TOP)
U, C = "co_uboot.c", "co_uboot_cmd.c"
# name, file, needle, replacement, the e2e cases that must FAIL
MUTANTS = [
    ("allow_any", U, "\t\tif (str_eq(name, DEL_NAMES[i])) return 2;\n\treturn 0;",
     "\t\tif (str_eq(name, DEL_NAMES[i])) return 2;\n\treturn 1;", ["refuse_bootcmd", "undo_bad_name"]),
    ("delete_only_set", C, "\t\tif (a == 2 && d->value[i] && !undo) {", "\t\tif (0) {", ["refuse_mib_set"]),
    ("set_only_delete", C, "\t\tif (a == 1 && !d->value[i]) {", "\t\tif (0) {", ["refuse_bootdelay_delete"]),
    ("no_base", C, "\t\tif (!str_eq(cur, base)) return refuse(", "\t\tif (0) return refuse(", ["refuse_base"]),
    ("template_soft", U, 'fnd(out, CU_ERROR, "script_template", SCRIPTS[i]);', 'fnd(out, CU_INFO, "script_template", SCRIPTS[i]);',
     ["refuse_sf_erase"]),
    # (W1051) uboot_set's refusal, not uboot_check's (W947 added a second `if (cu_errors(&fs))` one tab deeper)
    ("ignore_errors", C, "\n\tif (cu_errors(&fs)) {\n\t\tsay(\"refused: the new values fail validation\");\n\t\tfor",
     "\n\tif (0) {\n\t\tsay(\"refused: the new values fail validation\");\n\t\tfor", ["refuse_sf_erase", "refuse_mks_small", "undo_refused_kept"]),
    ("no_mks_small", U, '\t\t\tif (mks < sf->kernel) fnd_slot(out, CU_ERROR, "mks_small", s);\n', "", ["refuse_mks_small"]),
    # W1186: max_kernel_size read the way U-Boot reads it — its 0x form accepted (a tester's bring-up was refused), 0X not
    ("mks_no_0x", U, "\tif (s[0] == '0' && s[1] == 'x' && hex_digit(s[2]) >= 0) s += 2;", "",
     ["set_mks_0x", "sf_fast_mks_0x"]),
    ("mks_any_case_x", U, "\tif (s[0] == '0' && s[1] == 'x' && hex_digit(s[2]) >= 0) s += 2;",
     "\tif (s[0] == '0' && (s[1] == 'x' || s[1] == 'X') && hex_digit(s[2]) >= 0) s += 2;", ["refuse_mks_0X"]),
    ("no_undo_file", C, "\t\tint w = io_replace_file(UNDO_FILE, ub, sb.len, 0600);", "\t\tint w = 0;",
     ["set_one", "undo_roundtrip", "undo_multi"]),
    ("undo_file_0644", C, "io_replace_file(UNDO_FILE, ub, sb.len, 0600)", "io_replace_file(UNDO_FILE, ub, sb.len, 0644)", ["set_one"]),
    ("undo_cannot_restore", C, "\t\tif (a == 2 && d->value[i] && !undo) {", "\t\tif (a == 2 && d->value[i]) {", ["undo_multi"]),
    ("one_write_per_name", C, "\tint r = co_env_set(names, vals, ch.n);",
     "\tint r = 0;\n\tfor (u32 k = 0; k < ch.n && !r; k++) r = co_env_set(&names[k], &vals[k], 1);", ["one_batch"]),
    ("undo_kept_after_fail", C, "\t\tif (mode == AB_SET) unlink(UNDO_FILE);\n", "", ["write_fail"]),
    ("undo_deleted_on_refusal", C, "\tif (r == 0 || r == 1) unlink(UNDO_FILE);", "\tunlink(UNDO_FILE);", ["undo_refused_kept"]),
    ("nothing_is_written", C, '\tif (!ch.n) {\n\t\tsay("nothing");', '\tif (0) {\n\t\tsay("nothing");', ["nothing"]),
    # re-aimed 2026-09-30: the classifier became generation-aware (stock2's "MIPS OpenWrt Linux-3.10.108" is stock, r591)
    ("checker_blind", U, "\to->kind = (str_startswith(o->name, pfx) && o->name[sizeof pfx - 1] >= '5'", "\to->kind = ('o' || o->name[sizeof pfx - 1] >= '5'", ["state_json"]),
    ("checker_any_openwrt", U, "\to->kind = (str_startswith(o->name, pfx) && o->name[sizeof pfx - 1] >= '5' && o->name[sizeof pfx - 1] <= '9' &&\n\t\t   o->name[sizeof pfx] == '.') ? 'o' : 's';",
     "\to->kind = str_startswith(o->name, pfx) ? 'o' : 's';", ["state_stock2_slot"]),
    # W840 (TASKS #638): a slot a flash test retired (env flash_bad) is not bootable, and switch never starts it
    ("retired_still_ok", C, "\t\tif (omng_flash_bad_names(co_env_peek(OMNG_FLASH_BAD_VAR), s)) {", "\t\tif (0) {",
     ["state_retired_slot1", "refuse_valid_retired"]),
    ("switch_ignores_retired", "config_onu.c", "\tif (omng_flash_bad_names(co_env_peek(OMNG_FLASH_BAD_VAR), c - '0')) {", "\tif (0) {",
     ["switch_retired"]),
    # W1039 (W1034 F5): a switch while a flash job holds the slots
    ("switch_ignores_jobs", "config_onu.c", "\tif (switch_locks_take(fds)) {", "\tif (switch_locks_take(fds) && 0) {",
     ["switch_busy_map", "switch_busy_test"]),
    ("switch_ignores_flash_test", "config_onu.c", "\"/var/lock/omng_flash_map.lock\", \"/var/lock/omng_flash_test.lock\" };",
     "\"/var/lock/omng_flash_map.lock\", \"/var/lock/omng_other.lock\" };", ["switch_busy_test"]),
    ("checker_no_peterpon", U, "\tif (str_startswith(o->name, pp)) o->kind = 'o';\n", "", ["state_peterpon_slot"]),
    # W735: config_onu uboot_sf (the 100 MHz kernel read + the stock-speed retry)
    ("sf_not_allowed", U, '\t\t\t\t\t "kernel0_from_sf", "kernel1_from_sf" };', '\t\t\t\t\t "kernel1_from_sf" };', ["sf_fast"]),
    ("sf_no_retry", U, "\t\tboot_template(bt, sizeof bt, s, addip[s], mode == CU_SF_FAST);",
     "\t\tboot_template(bt, sizeof bt, s, addip[s], 0);", ["sf_fast"]),
    ("sf_wrong_offset", U, "\t\tsf_template(k, sizeof k, s, mode == CU_SF_STOCK ? 0 : CU_SF_FAST_ARG);",
     "\t\tsf_template(k, sizeof k, s ^ 1, mode == CU_SF_STOCK ? 0 : CU_SF_FAST_ARG);", ["sf_fast"]),
    ("sf_retry_reads_fast", U, "\t\tsf_template(st, sizeof st, s, 0);\n\t\tboot_template",
     "\t\tsf_template(st, sizeof st, s, CU_SF_FAST_ARG);\n\t\tboot_template", ["sf_fast"]),
    ("sf_std_from_current", U, "\t\tsf_template(st, sizeof st, s, 0);\n\t\tboot_template",
     "\t\tstrlcpy(st, cu_get(e, kn[s]) ? cu_get(e, kn[s]) : \"\", sizeof st);\n\t\tboot_template", ["sf_twice"]),
    ("sf_no_verify_check", U, "\tif (mode != CU_SF_STOCK && vf && vf[0] == 'n') {", "\tif (0) {", ["sf_refuse_verify"]),
    ("sf_custom_rewritten", U, "\t\tif (cu_parse_sf(cu_get(e, kn[s]), s, NULL) < 0) { *why = wk[s][0]; return -1; }\n", "",
     ["sf_refuse_custom"]),
    ("sf_writes_undo", C, "\treturn apply_batch(&d, NULL, AB_INTERNAL);", "\treturn apply_batch(&d, NULL, AB_SET);", ["sf_keeps_page_undo"]),
    ("sf_std_not_deletable", U, "\t\tif (str_eq(name, SETDEL_NAMES[i])) return 3;", "\t\tif (str_eq(name, SETDEL_NAMES[i])) return 1;",
     ["sf_stock_back"]),
    ("sf_fallback_rule_soft", U, 'fnd_slot(out, CU_ERROR, "sf_fallback", s);', 'fnd_slot(out, CU_INFO, "sf_fallback", s);',
     ["refuse_retry_without_std"]),
]


def build(a, co, out):
    """config_onu built from the mutated copy `co` (mkvars.co_tree) + the rest of CO_PROG from the real tree"""
    top = a.top
    cmd = ([a.cc] + shlex.split(a.cflags) + ["-Wno-error", "-I" + os.path.join(top, "lib"), "-I" + co] + INC
           + shlex.split(a.ldflags) + ["-o", out] + [os.path.join(co, x) for x in IN_CO]
           + [os.path.join(top, x) for x in OTHERS] + [os.path.join(top, "build", "mips", "libng.a"), "-lm"])
    return subprocess.run(cmd, cwd=top, capture_output=True, text=True)


def e2e(a, binary, work, only):
    return subprocess.run([sys.executable, os.path.join(a.top, "src", "config_onu", "test", "uboot_e2e.py"), "--co", binary, "--src",
                           os.path.join(a.top, "src", "config_onu"), "--work", work, "--only", only],
                          capture_output=True, text=True, env=dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf")))


def results(out):
    r = {}
    for l in out.splitlines():
        w = l.split()
        if len(w) >= 2 and w[1] in ("PASS", "FAIL", "BROKEN"):
            r[w[0]] = w[1]
    return r


def main():
    ap = argparse.ArgumentParser()
    for k in ("top", "work", "cc", "cflags", "ldflags"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    a.top, a.work = os.path.abspath(a.top), os.path.abspath(a.work)
    if not a.work.endswith("/build/scratch/config_onu_uboot_mut"):
        print("uboot_mutate: refusing work dir %r" % a.work)
        return 2
    if os.path.lexists(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    only = set(a.only.split(",")) if a.only else None
    bad = 0
    todo = [m for m in [("CONTROL", None, None, None, None)] + MUTANTS if not (only and m[0] != "CONTROL" and m[0] not in only)]

    def one(m):
        """(text, rc): rc 2 = BROKEN (the serial loop returned there), else the line's text and caught (0) / not (1)"""
        name, f, old, new, must = m
        d = os.path.join(a.work, name)
        src = mkvars.co_tree(a.top, d)
        if f:
            p = os.path.join(src, f)
            s = open(p).read()
            if s.count(old) != 1:
                return "MUTANT %s: BROKEN (needle found %dx in %s)" % (name, s.count(old), f), 2
            open(p, "w").write(s.replace(old, new))
        b = os.path.join(d, "config_onu")
        r = build(a, src, b)
        if r.returncode:
            return "MUTANT %s: BROKEN (build failed)\n%s" % (name, r.stderr[-1500:]), 2
        r = e2e(a, b, os.path.join(a.work, name, "run"), "" if f is None else "^(%s)$" % "|".join(must))
        got = results(r.stdout)
        if r.returncode == 2 or "BROKEN" in got.values():
            return "MUTANT %s: BROKEN (e2e rc 2)\n%s" % (name, r.stdout[-1200:]), 2
        if f is None:
            if r.returncode != 0 or len(got) < 15:
                return ("CONTROL: BROKEN (the unmutated copy does not pass: rc %d, %d cases)\n%s"
                        % (r.returncode, len(got), r.stdout[-1500:])), 2
            out = "CONTROL                    unmutated copy: %d e2e cases PASS" % len(got), 0
        else:
            caught = all(got.get(x) == "FAIL" for x in must)
            out = ("MUTANT %-22s %s: %s" % (name, ",".join(must), "caught" if caught else "NOT CAUGHT %s"
                                             % {x: got.get(x) for x in must}), 0 if caught else 1)
        shutil.rmtree(d, ignore_errors=True)
        return out

    for text, rc in test_slots.pmap(one, todo, rss_mb=400, label="co_uboot_mut"):
        print(text)
        if rc == 2:
            return 2
        bad += rc
    print("uboot_mutate: %s" % ("every mutant caught" if not bad else "%d mutant(s) survived" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
