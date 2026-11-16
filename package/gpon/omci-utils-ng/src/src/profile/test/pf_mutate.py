#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""pf_mutate.py — every rule of `omng profile`'s PURE part is load-bearing (W1189 §4 X: test-profile-mutants): each MUTANT below
(one needle of src/profile replaced) must make its NAMED check of test/pf_test.c FAIL; the unmutated control must pass first.

    pf_mutate.py --top <omci-utils-ng> --work <dir> --host-cc "<cc + flags + includes>" --pure "<sources pf_test links>"
                 [--library build/personas.json --persona-dir src/presets/persona]

Each mutant: a copy of src/profile with ONE needle replaced (it must occur exactly once, else BROKEN PROBE); the host pf_test is
built from the copy and run; the check (an fnmatch pattern over its "FAIL pf:…" lines) must then fail. The applet's SYS side
(profile.c: where the needles come from, the exit codes, the journal's argv) is test/profile_test.py's — these mutants are the
PURE rules: the scan, its notations, its refusal, the allow-list, the forced fields, the plan's label rule (and keep_labels, W1242),
the .use record of an installed profile (W1245).
rc 0 every mutant caught · 1 a mutant survived / the control failed · 2 BROKEN PROBE.
"""
import argparse, fnmatch, os, re, shlex, shutil, subprocess, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
import test_slots  # noqa: E402

# (name, file, needle, replacement, the check that must FAIL)
MUTANTS = [
    # ---- the scan made a no-op: nothing is searched, nothing refused
    ("scan_noop", "pf_scan.c", "bool pf_scan_json(const struct pf_needles *s, const char *text, u32 n, struct pf_hit *hit)\n{",
     "bool pf_scan_json(const struct pf_needles *s, const char *text, u32 n, struct pf_hit *hit)\n{\n\tif (n) return true;",
     "pf:serial-in-equipment-id*"),
    # ---- a needle notation dropped: text, hex, base64, the serial's forms, the decoded password, the MAC's EUI-64
    ("no_text_form", "pf_scan.c", "if (d->text && (o = find(h, n, d->b, d->n, true)) >= 0) goto hit;", "(void)0;",
     "pf:loid-in-label"),
    ("text_case_exact", "pf_scan.c", "if (d->text && (o = find(h, n, d->b, d->n, true)) >= 0) goto hit;",
     "if (d->text && (o = find(h, n, d->b, d->n, false)) >= 0) goto hit;", "pf:serial-any-case"),
    ("no_hex_form", "pf_scan.c", "if ((o = find(g_sq, sn, (const u8 *)f->hex, (u32)strlen(f->hex), true)) >= 0) {",
     "if (0) {", "pf:mac-notation-*"),
    ("no_squeeze_0x", "pf_scan.c", "if ((c == '0' || c == '\\\\') && i + 1 < hn && lower(h[i + 1]) == 'x' && i + 2 < hn && is_hex(h[i + 2])) {",
     "if (0) {", "pf:serial-bytes-in-template-row*"),
    ("no_base64_form", "pf_scan.c", "\t\tfor (u32 k = 0; k < 3; k++)\n\t\t\tif (strlen(f->b64[k]) >= PF_NEEDLE_MIN",
     "\t\tfor (u32 k = 0; k < 0; k++)\n\t\t\tif (strlen(f->b64[k]) >= PF_NEEDLE_MIN", "pf:serial-base64-align-*"),
    ("base64_one_alignment", "pf_scan.c", "\tfor (u32 k = 0; k < 3; k++)\n\t\tb64_core(b, n, k, f->b64[k], sizeof f->b64[k]);",
     "\tb64_core(b, n, 0, f->b64[0], sizeof f->b64[0]);", "pf:serial-base64-align-[12]"),
    ("serial_no_tail", "pf_scan.c", "\t\tadd(s, name, (const u8 *)t + 4, 8);                   /* its 8-hex tail */", "",
     "pf:serial-tail*"),
    ("serial_no_bytes", "pf_scan.c", "\t\tadd(s, name, b, 8);\n", "\n", "pf:serial-bytes-hex"),
    ("secret_not_decoded", "pf_scan.c", "\t\tif (m >= PF_NEEDLE_MIN) add(s, name, b, m);", "\t\t(void)m;",
     "pf:ploam-text-of-env-notation"),
    ("mac_no_eui64", "pf_scan.c", "\t\tadd(s, name, e, 8);", "\t\t(void)e;", "pf:mac-notation-4"),
    # ---- the skips: said, never silently dropped
    ("short_silent", "pf_scan.c", "\t\tskip(s, name, \"shorter than 6 characters: too short to search for\");", "",
     "pf:skip-short*"),
    # ---- the refusal turned into a mask: a hit no longer refuses (and its field is no longer named)
    ("refusal_masked", "pf_scan.c", "\t\thit->what = g_what;\n\t\treturn false;\n\t}\n\tif (shapes && n >= 16",
     "\t\thit->what = g_what;\n\t\treturn true;\n\t}\n\tif (shapes && n >= 16", "pf:serial-in-equipment-id*"),
    ("refusal_carries_value", "pf_scan.c", "\t\tsnprintf(g_what, sizeof g_what, \"this unit's own value: %s\", d->name);\n\t\thit->what = g_what;\n\t\treturn false;\n\t}\n\tif (shapes",
     "\t\tsnprintf(g_what, sizeof g_what, \"this unit's own value: %s %.*s\", d->name, (int)d->n, (const char *)d->b);\n\t\thit->what = g_what;\n\t\treturn false;\n\t}\n\tif (shapes",
     "pf:refusal-names-never-the-value"),
    # ---- the shapes
    ("no_serial_shape", "pf_scan.c", "\t\t\tif (serial_at(b, n, i)) return", "\t\t\tif (0) return", "pf:shape-serial-in-template"),
    ("no_mac_shape", "pf_scan.c", "\t\tif ((i == 0 || !is_alnum(b[i - 1])) && mac_at(b, n, i))", "\t\tif (0)", "pf:shape-mac-*"),
    ("mac_shape_takes_multicast", "pf_scan.c", "\treturn !(hexval(b[i + 1]) & 1u);", "\treturn true;", "pf:shape-control-*"),
    ("no_base64_shape", "pf_scan.c", "\t\t\tif (hit) return \"a long run of encoded data (base64)\";", "\t\t\t(void)hit;",
     "pf:shape-base64-run"),
    ("base64_shape_takes_names", "pf_scan.c", "(sym || pad || nd >= 3u || len >= 40u)", "(true)", "pf:shipped-library-clean*"),
    # ---- the allow-list opened; the forced fields
    ("allow_list_open", "pf_doc.c", "\tif (n == 3 && !memcmp(key, \"mib\", 3)) return false;", "\treturn true;", "pf:deny-*"),
    ("provenance_kept", "pf_doc.c", "\t\t\t\tif (jv_str(k, key, sizeof key) && pf_is_text_key(key, (u32)strlen(key))) {",
     "\t\t\t\tif (0) {", "pf:writer-no-provenance"),
    ("evidence_kept", "pf_doc.c", "\tsb_puts(sb, \",\\\"evidence\\\":\\\"provisional\\\"}\");", "\tsb_putc(sb, '}');",
     "pf:writer-evidence-provisional"),
    ("name_not_forced", "pf_doc.c", "\tif (name[2] == 'x' && name[3] == '_') memmove(name, name + 2, strlen(name + 2) + 1);\n\telse memcpy(name, \"x_\", 2);\n\tif (!pf_name_ok(name)) {\n\t\tsnprintf(why, cap, \"the profile's name",
     "\tmemmove(name, name + 2, strlen(name + 2) + 1);\n\tif (!pf_name_ok(name) && 0) {\n\t\tsnprintf(why, cap, \"the profile's name",
     "pf:import-shipped-name-and-evidence-forced"),
    ("unknown_field_taken", "pf_doc.c", "\t\tif (!pf_device_key_ok(key, kn)) {\n\t\t\tsnprintf(why, cap, \"the profile has a field",
     "\t\tif (0) {\n\t\t\tsnprintf(why, cap, \"the profile has a field", "pf:refuse-unknown-field"),
    ("stack_row_unchecked", "pf_doc.c", "\t\tif (!stack_row_ok(row, why, cap)) return false;\n\t}\n\treturn true;",
     "\t\t(void)stack_row_ok;\n\t}\n\treturn true;", "pf:refuse-bad-row"),
    # ---- the plan: the label rule inverted (an owner's value overwritten without --labels), the validator skipped
    ("labels_always", "pf_doc.c", "\t\tif (have && (in->labels || !set)) {", "\t\tif (have) {", "pf:plan-labels-only-where-empty"),
    ("plan_validator_skipped", "pf_doc.c", "\t\t\t\tif (!planned_ok(f->uci, pv, why, cap)) return -1;\n\t\t\t\tchange(&p, \"uci:%s=%s\", f->uci, pv);",
     "\t\t\t\tchange(&p, \"uci:%s=%s\", f->uci, pv);", "pf:plan-validator-refuses"),
    ("plan_touches_delivery", "pf_doc.c", "\t\tif (!(str_eq(f->pclass, \"model\") || str_eq(f->pclass, \"family\") || str_eq(f->pclass, \"change\"))) continue;",
     "", "pf:plan-never-delivery-or-credentials"),
    # ---- W1235: a ME 7 picture whose image 1 no option holds — typing image 0 anyway lays it over image 1 (R3)
    ("picture_r3_typed", "pf_doc.c", "\t\tbool clash = i == 3 && sw_r3_clash;", "\t\tbool clash = false;",
     "pf:plan-picture-r3-untyped"),
    # ---- W1242: `keep`'s plan (choosing a kept profile) copying the profile's label values as the owner's own (W1241 N4)
    ("keep_labels_ignored", "pf_doc.c", "\t\tif (!f || in->keep_labels) continue;", "\t\tif (!f) continue;", "pf:plan-keep-labels"),
    # ---- W1245: the .use record (what choosing an installed profile sets beside its model) lost on either side
    ("use_no_omcc", "pf_doc.c", "\tput_str_or_null(out, imp->omcc_runs[0] ? imp->omcc_runs : NULL);",
     "\tput_str_or_null(out, NULL);", "pf:use-plan-same-as-keep"),
    ("use_rows_not_read", "pf_doc.c", "\tif (!stack_rows_read(doc, \"the installed profile's record\", imp, why, cap))\n\t\treturn -1;",
     "", "pf:use-plan-same-as-keep"),
    ("use_record_unchecked", "pf_doc.c", "\t\tif (!known)\n\t\t\treturn fail(why, cap, \"the installed profile's record",
     "\t\tif (0)\n\t\t\treturn fail(why, cap, \"the installed profile's record", "pf:use-record-refusals"),
]

PF_FILES = ("pf_scan.c", "pf_doc.c", "pf.h")


def build_run(a, srcdir, out):
    """build pf_test from srcdir's copy of src/profile; -> (built, the FAIL names, its output)"""
    exe = os.path.join(out, "pf_test")
    pure = [os.path.join(srcdir, os.path.basename(p)) if os.path.basename(p) in PF_FILES and "/profile/" in p else
            os.path.join(a.top, p) if not os.path.isabs(p) else p for p in a.pure.split()]
    cmd = shlex.split(a.host_cc) + ["-I" + srcdir, "-o", exe, os.path.join(a.top, "src/profile/test/pf_test.c")] + pure
    b = subprocess.run(cmd, cwd=a.top, capture_output=True, text=True)
    if b.returncode != 0:
        return False, set(), b.stderr[-1500:]
    args = [exe]
    if a.library:
        args += ["--library", a.library]
    if a.persona_dir:
        args += ["--persona-dir", a.persona_dir]
    r = subprocess.run(args, cwd=a.top, capture_output=True, text=True, timeout=300)
    fails = set(m.group(1) for m in re.finditer(r"^FAIL (pf:\S+)", r.stderr, re.M))
    return True, fails, r.stderr[-1500:]


def mutate(a, m):
    name, f, needle, rep, want = m
    d = os.path.join(a.work, name)
    src = os.path.join(d, "src")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(src)
    for x in PF_FILES:
        shutil.copy(os.path.join(a.top, "src/profile", x), src)
    p = os.path.join(src, f)
    t = open(p).read()
    if t.count(needle) != 1:
        return name, "broken", "the needle occurs %d times in %s" % (t.count(needle), f)
    open(p, "w").write(t.replace(needle, rep))
    ok, fails, out = build_run(a, src, d)
    if not ok:
        return name, "broken", "the mutant does not build: " + out
    hit = [x for x in fails if fnmatch.fnmatch(x, want)]
    return name, ("caught" if hit else "survived"), ("%s failed" % ", ".join(sorted(hit))) if hit else (
        "none of %s failed (failed: %s)" % (want, ", ".join(sorted(fails)) or "nothing"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--host-cc", required=True)
    ap.add_argument("--pure", required=True)
    ap.add_argument("--library")
    ap.add_argument("--persona-dir")
    try:
        a = ap.parse_args()
    except SystemExit as e:
        sys.exit(0 if e.code == 0 else 3)
    a.top = os.path.abspath(a.top)
    os.makedirs(a.work, exist_ok=True)
    ctl = os.path.join(a.work, "control")
    os.makedirs(ctl, exist_ok=True)
    ok, fails, out = build_run(a, os.path.join(a.top, "src/profile"), ctl)
    if not ok or fails:
        print("BROKEN PROBE: the unmutated control %s: %s" % ("does not build" if not ok else "fails " + ", ".join(sorted(fails)),
                                                                out))
        sys.exit(2)
    res = test_slots.pmap(lambda m: mutate(a, m), MUTANTS, label="pf_mutate")
    bad = broken = 0
    for name, verdict, why in res:
        print("%-28s %-9s %s" % (name, verdict, why))
        bad += verdict == "survived"
        broken += verdict == "broken"
    print("pf_mutate: %d mutants, %d caught, %d survived, %d broken" % (len(res), len(res) - bad - broken, bad, broken))
    sys.exit(2 if broken else 1 if bad else 0)


if __name__ == "__main__":
    main()
