#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""keys_mutate.py --top OMCI_UTILS_NG --work DIR --cc "CC FLAGS" --srcs "SOURCES" --shipped CONFIG_DIR
— the mutants of THE option validator (src/common/gpon_keys.c) and its table (src/common/gpon_keys.h GPON_KEY_FORM), W1023:
each mutant is one needle replaced in a COPY of the file (the tree is never touched), keys_test.c rebuilt against the copy (the
copy's directory first on the include path, the other sources from the tree) and run on the shipped configuration; each must
FAIL it. The control (no mutant) must pass first.
rc 0 every mutant caught · 1 a mutant survived or the control failed · 2 BROKEN PROBE (a needle not exactly once, a build that
fails)."""
import argparse, os, shutil, subprocess, sys

# (label, file under src/common, needle, replacement)
MUTANTS = [
    ("repeat range widened (W1020 O3)", "gpon_keys.h",
     '{ "gpon.ploam.rogue_msg_repeat_upstream_reset", GKF_UINT, 1u, 3u,',
     '{ "gpon.ploam.rogue_msg_repeat_upstream_reset", GKF_UINT, 0u, 4294967295u,'),
    ("the bring-up default drifts from the shipped file", "gpon_keys.h",
     'the PLOAM password included)", "3" },\n\t{ "gpon.ploam.rogue_msg_id_device_reset"',
     'the PLOAM password included)", "4" },\n\t{ "gpon.ploam.rogue_msg_id_device_reset"'),
    ("a form row dropped (uvlan)", "gpon_keys.h",
     '\t{ "gpon.onu.uvlan", GKF_UVLAN,', '\t{ "gpon.onu.uvlan_gone", GKF_UVLAN,'),
    ("the local intent not asked (W1022 banana)", "gpon_keys.c",
     "\t\tif (rc == 0)\n\t\t\treturn GK_OK;\n", "\t\treturn GK_OK;\n"),
    ("a credential's value in the reason", "gpon_keys.c",
     "refuse(why, cap, key, NULL, co_ploam_error(rc))", "refuse(why, cap, \"x\", value, co_ploam_error(rc))"),
    ("empty is no longer the default", "gpon_keys.c",
     "\tif (!value || !*value)\n\t\treturn GK_OK;", "\tif (!value)\n\t\treturn GK_OK;"),
    ("a number's range not checked", "gpon_keys.c",
     "\treturn x >= lo && x <= hi;", "\treturn true;"),
    ("the OMCC refusal does not name the stock firmware's 130", "gpon_keys.c",
     "\t\tsnprintf(r, sizeof r, \"not %s (%s)\", fmt, CO_OMCC_STOCK_ELSE);", "\t\t;"),
    ("an enum takes anything", "gpon_keys.c",
     "\t\treturn enum_has(f->arg, value) ? GK_OK", "\t\treturn true ? GK_OK"),
    # W1036 (R2 #2): the number grammar of the masks / ids omcid reads (gk_num) — octal again, hex gone, no range
    ("gk_num: a leading 0 is octal again (%i's reading)", "gpon_keys.c",
     "\tif (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {\n\t\tbase = 16;\n\t\ts += 2;\n\t}",
     "\tif (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {\n\t\tbase = 16;\n\t\ts += 2;\n\t} else if (s[0] == '0') {\n\t\tbase = 8;\n\t}"),
    ("gk_num: no hex form", "gpon_keys.c",
     "\t\tbase = 16;\n\t\ts += 2;\n", "\t\treturn false;\n"),
    ("GKF_NUM's range not checked", "gpon_keys.c",
     "\t\treturn gk_num(value, &v) && v >= f->lo && v <= f->hi ? GK_OK", "\t\treturn gk_num(value, &v) ? GK_OK"),
    ("the IOP mask back to decimal only", "gpon_keys.h",
     '{ "gpon.onu.omci_iop_mask", GKF_NUM,', '{ "gpon.onu.omci_iop_mask", GKF_UINT,'),
    ("the A0 field grammar not asked", "gpon_keys.c",
     "\t\treturn rc >= 0 ? GK_OK : refuse(why, cap, key, value, sfp_a0v_error(rc));",
     "\t\treturn GK_OK;"),
    # W1153: gpon.onu.persona — a device name taken without the installed library's list; the list's names not checked; the
    # program's form without the library's devices
    ("a persona name taken without the library's list", "gpon_keys.c",
     "return gk_persona_name_ok(value) && g_pdev_set && enum_has(g_pdev, value) ? GK_OK",
     "return gk_persona_name_ok(value) ? GK_OK"),
    ("the persona list's names not checked", "gpon_keys.c",
     "\t\tif (!gk_persona_name_ok(one))\n\t\t\treturn false;\n\t\tp = e ? e + 1 : p + l;\n\t\tif (e && !*p)",
     "\t\tp = e ? e + 1 : p + l;\n\t\tif (e && !*p)"),
    ("the persona form without the library's devices", "gpon_keys.c",
     'case GKF_PERSONA: sb_printf(&sb, "enum:auto|generic%s%s", g_pdev_set && g_pdev[0] ? "|" : "", g_pdev_set ? g_pdev : ""); break;',
     'case GKF_PERSONA: sb_puts(&sb, "enum:auto|generic"); break;'),
    # W1189 (§1.3, §2 G9): the stack option, `omcid --library-names`, the five row lists
    ("a stack name taken without the library's list", "gpon_keys.c",
     "return gk_persona_name_ok(value) && g_pstk_set && enum_has(g_pstk, value) ? GK_OK",
     "return gk_persona_name_ok(value) ? GK_OK"),
    ("the stack form without the library's stacks", "gpon_keys.c",
     'case GKF_PSTACK: sb_printf(&sb, "pstack:%s", g_pstk_set ? g_pstk : ""); break;',
     'case GKF_PSTACK: sb_puts(&sb, "pstack:"); break;'),
    ("the loader's answer: a line of another shape skipped, the rest kept", "gpon_keys.c",
     "\t\tif (l < 3 || p[1] != ' ' || (p[0] != 'd' && p[0] != 's') || l - 2 >= sizeof one)\n\t\t\treturn false;",
     "\t\tif (l < 3 || p[1] != ' ' || (p[0] != 'd' && p[0] != 's') || l - 2 >= sizeof one) {\n\t\t\tp = e ? e + 1 : p + l;\n"
     "\t\t\tcontinue;\n\t\t}"),
    ("the loader's answer: devices and stacks in one list", "gpon_keys.c",
     "\t\tto = p[0] == 'd' ? &d : &s;", "\t\tto = &d;"),
    ("a row item not asked to the row grammar", "gpon_keys.c",
     "\t\t\tif (!omng_prow_parse((enum omng_prow_kind)k, item, &row, pw, sizeof pw)) {", "\t\t\tif (0) {"),
    ("a row list's item count not checked", "gpon_keys.c",
     "\t\tif (n > f->hi) {", "\t\tif (0) {"),
    ("an empty item (two spaces) taken", "gpon_keys.c",
     "\t\t\tif (!l)\n\t\t\t\treturn refuse(why, cap, key, value, \"not rows separated by one space (an empty item)\");\n", ""),
    ("a blank at a row list's end taken", "gpon_keys.c",
     " || value[0] == ' ' || value[strlen(value) - 1] == ' ')", ")"),
    ("the row form without its most items", "gpon_keys.c",
     'sb_printf(&sb, "prow:%s:%u", f->arg ? f->arg : "", f->hi);', 'sb_printf(&sb, "prow:%s", f->arg ? f->arg : "");'),
    ("the row form without the grammar's words", "gpon_keys.c",
     "\t\t\tput_words(&sb, w, \"|\");\n", ""),
    ("the answer list takes 64 rows", "gpon_keys.h",
     '{ "gpon.onu.persona_answer", GKF_PROW, 0u, 32u, "answer",', '{ "gpon.onu.persona_answer", GKF_PROW, 0u, 64u, "answer",'),
    ("the class list read as attribute rows", "gpon_keys.h",
     '{ "gpon.onu.persona_class", GKF_PROW, 0u, 32u, "class",', '{ "gpon.onu.persona_class", GKF_PROW, 0u, 32u, "attr",'),
]


def run(cmd, cwd=None):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout + p.stderr


def one(a, d, f=None, needle=None, repl=None):
    """a tree copy of src/common + keys_test.c under d (keys_test.c's "../../common/gpon_keys.h" and gpon_keys.c's
    "gpon_keys.h" both reach the copy; every other source is the tree's), the needle replaced in the copy of f, built, run on
    the shipped configuration -> (built, rc, output)"""
    common = os.path.join(a.top, "src/common")
    mt = os.path.join(d, "src")
    shutil.copytree(common, os.path.join(mt, "common"), ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(os.path.join(mt, "config_onu", "test"))
    shutil.copy(os.path.join(a.top, "src/config_onu/test/keys_test.c"), os.path.join(mt, "config_onu", "test"))
    if f:
        text = open(os.path.join(common, f)).read()
        open(os.path.join(mt, "common", f), "w").write(text.replace(needle, repl))
    srcs = " ".join(os.path.join(mt, "common", os.path.basename(s)) if s.startswith("src/common/") else s for s in a.srcs.split())
    exe = os.path.join(d, "keys_test")
    rc, out = run('%s -I%s -Ilib -o %s %s %s' % (a.cc, os.path.join(mt, "common"), exe,
                                                os.path.join(mt, "config_onu/test/keys_test.c"), srcs), a.top)
    if rc:
        return False, rc, out
    rc, out = run("%s %s" % (exe, a.shipped), a.top)
    return True, rc, out


def main():
    ap = argparse.ArgumentParser()
    for o in ("top", "work", "cc", "srcs", "shipped"):
        ap.add_argument("--" + o, required=True)
    a = ap.parse_args()
    common = os.path.join(a.top, "src/common")
    if os.path.lexists(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    built, rc, out = one(a, os.path.join(a.work, "control"))
    if not built:
        print("keys_mutate: BROKEN PROBE: the control does not build:\n%s" % out[-1500:])
        return 2
    if rc != 0:
        print("keys_mutate: the CONTROL failed (rc %d) — no mutant can be judged:\n%s" % (rc, out[-1500:]))
        return 1
    survived = 0
    for i, (label, f, needle, repl) in enumerate(MUTANTS):
        n = open(os.path.join(common, f)).read().count(needle)
        if n != 1:
            print("keys_mutate: BROKEN PROBE: mutant %r: the needle is in %s %d times" % (label, f, n))
            return 2
        built, rc, out = one(a, os.path.join(a.work, "m%02d" % i), f, needle, repl)
        if not built:
            print("keys_mutate: BROKEN PROBE: mutant %r does not build:\n%s" % (label, out[-1200:]))
            return 2
        caught = rc != 0
        print("  mutant %-52s %s" % (label, "caught (%s)" % out.strip().splitlines()[-1] if caught else "SURVIVED"))
        survived += not caught
    print("keys_mutate: %d mutants, %d survived" % (len(MUTANTS), survived))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
