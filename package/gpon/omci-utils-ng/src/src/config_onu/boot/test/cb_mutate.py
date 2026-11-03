#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""cb_mutate.py --src CO_DIR --work DIR --hostcc CC --hostfl FLAGS --pure "LIB SOURCES" --busybox BB --tree OWRT
— the mutants of `config_onu boot`'s L0 (TASKS #657 step B, W884 §5.1, W888): each defect below, put into a COPY of
boot/cb_pure.c, must make boot/test/cb_test FAIL on the scripts' vectors (cb_vectors.py). A mutant that passes = the test does
not see that defect. The unmutated copy must PASS first (control; tools/mutlib.py runs it first, then the mutants in parallel). Run
under port_scoping/scripts/host_guard.sh (the vectors run the image's busybox under qemu). rc 0 every mutant killed · 1 one survived · 2 BROKEN (a needle not found exactly once,
the control failing, a build failing)."""
import argparse, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "..", "tools"))
import mkvars  # noqa: E402
import mutlib  # noqa: E402
# (name, needle, replacement) — each needle must occur exactly once in cb_pure.c; a needle of None is a COMPILE switch
# instead (the replacement is a -D flag): the CLI join is lib/gpon/cli_join.c since W917 (#658 F-Q), one copy for onu,
# optic and the boot, and its trailing-space defect is that file's GPON_MUTANT_JOIN_NO_SPACE (it is in --pure)
MUTANTS = [
    ("no trailing space (the CLI join)", None, "-DGPON_MUTANT_JOIN_NO_SPACE"),
    ("quoting instead of splitting", "\tif (!v) return;\n\tfor (const char *p = v; *p;) {\n\t\twhile (*p && cb_is_ifs(*p)) p++;\n"
     "\t\tif (!*p) break;\n\t\tconst char *e = p;\n\t\twhile (*e && !cb_is_ifs(*e)) e++;\n\t\tgpon_join_word(&c->j, p, (u32)(e - p));\n"
     "\t\tp = e;\n\t}\n", "\tif (!v || !*v) return;\n\tgpon_join_word(&c->j, v, (u32)strlen(v));\n"),
    ("UCI before the env (the PLOAM password)", "\treturn env_v && env_v[0] ? env_v : (uci_v ? uci_v : \"\");",
     "\treturn uci_v && uci_v[0] ? uci_v : (env_v ? env_v : \"\");"),
    ("olt_type >= 3 accepted from the file", "if (str_eq(t, \"0\") || str_eq(t, \"1\") || str_eq(t, \"2\")) {",
     "if (str_eq(t, \"0\") || str_eq(t, \"1\") || str_eq(t, \"2\") || str_eq(t, \"3\")) {"),
    ("cut_f2 keeps the text after the second '='", "\t\tconst char *eq2 = memchr(b, '=', (size_t)(e - b));\n\t\tif (eq2) e = eq2;\n\t}\n\tsize_t k",
     "\t}\n\tsize_t k"),
    ("the optic rule fails on any reply that is not errorcode=0", "\tif (!eq) return str_eq(l, \"errorcode\");",
     "\tif (!eq) return !str_eq(l, \"errorcode=0\");"),
    ("the wait ignores its bound", "\t\tif (el >= bound_ms) return false;\n", "\t\tif (el >= bound_ms * 4u) return false;\n"),
    ("the wait's last nap overshoots the bound", "nap(step_ms && step_ms < rem ? step_ms : (u32)rem);", "nap(step_ms);"),
    ("a skipped step stops the stage", "\t\tif (miss || dep) {\n\t\t\tops->skipped(s, miss, dep, ctx);\n\t\t\tr[i] = CB_R_SKIPPED;\n",
     "\t\tif (miss || dep) {\n\t\t\tops->skipped(s, miss, dep, ctx);\n\t\t\tr[i] = CB_R_SKIPPED;\n\t\t\tbreak;\n"),
    ("the onu step runs before the optic step (N before O)",
     "\t{ \"O\", CB_CHAIN, \"optic\", \"optic.sh\", CB_NEED_OPTIC, 0, NULL, 600 },\n"
     "\t{ \"N\", CB_CHAIN, \"onu\", \"onu.sh\", 0, 0, \"O\", 1200 },\n",
     "\t{ \"N\", CB_CHAIN, \"onu\", \"onu.sh\", 0, 0, \"O\", 1200 },\n"
     "\t{ \"O\", CB_CHAIN, \"optic\", \"optic.sh\", CB_NEED_OPTIC, 0, NULL, 600 },\n"),
    ("N runs after a skipped / stopped O (W898 F4)", "\t{ \"N\", CB_CHAIN, \"onu\", \"onu.sh\", 0, 0, \"O\", 1200 },",
     "\t{ \"N\", CB_CHAIN, \"onu\", \"onu.sh\", 0, 0, NULL, 1200 },"),
    ("a crashed O skips N too (W898 F3)", "(r[j] == CB_R_SKIPPED || r[j] == CB_R_TIMEOUT))",
     "(r[j] == CB_R_SKIPPED || r[j] == CB_R_TIMEOUT || r[j] == CB_R_CRASHED))"),
    ("a missing /dev/onu0 skips its step (a wait made a need)", "\t\t\tif ((s->needs & b) && !(met & b)) miss |= b;",
     "\t\t\tif (!(met & b)) miss |= b;"),
    ("a signal reads as its number, not 128 + it", "return (st & 0x7f) ? 128 + (st & 0x7f) : (st >> 8) & 0xff;",
     "return (st & 0x7f) ? (st & 0x7f) : (st >> 8) & 0xff;"),
    ("the hardware stages run without --at-boot / --force (W898 F8)", "\treturn at_boot || force ? 0 : 2;", "\treturn 0;"),
    ("the sgmii default is plain SGMII", "\tdefault: o->mux = \"4 15\";", "\tdefault: o->mux = \"4 3\";"),
    ("the board name keeps its case", "\t\tif (*c >= 'A' && *c <= 'Z') *c = (char)(*c - 'A' + 'a');\n", ""),
    ("lct.sh's ip4 accepts 255", "if (!d || x >= lim) return;", "if (!d || x > lim) return;"),
]


def main():
    ap = argparse.ArgumentParser()
    for o in ("src", "work", "hostcc", "hostfl", "pure", "busybox", "tree"):
        ap.add_argument("--" + o, required=True)
    a = ap.parse_args()
    mutlib.fresh_dir(a.work)
    vec = os.path.join(a.work, "vectors.txt")
    if mutlib.sh([sys.executable, os.path.join(HERE, "cb_vectors.py"), "--busybox", a.busybox, "--tree", a.tree,
                  "--work", os.path.join(a.work, "vw"), "--out", vec]).rc:
        print("cb_mutate: BROKEN: the vectors")
        return 2
    orig_path = os.path.join(a.src, "boot", "cb_pure.c")
    cc = a.hostcc.split() + a.hostfl.split() + ["-I" + a.src, "-I" + os.path.join(a.src, "boot")]
    # cb_test's sources as make lists them (CB_TEST_SRC, src/config_onu/tool.mk), cb_pure.c replaced by each mutant's copy —
    # never re-modelled here (W908: a hand list missed src/common/omng_cmdline.c)
    top = os.path.abspath(os.path.join(a.src, "..", ".."))
    test_srcs = mkvars.mkvars(top, "CB_TEST_SRC")["CB_TEST_SRC"]
    if "src/config_onu/boot/cb_pure.c" not in test_srcs:
        print("cb_mutate: BROKEN: CB_TEST_SRC does not name src/config_onu/boot/cb_pure.c")
        return 2
    others = [os.path.join(top, s) for s in test_srcs if s != "src/config_onu/boot/cb_pure.c"]

    def cb_test(d, m, flags=()):
        """cb_test built in d from cb_pure.c with m's edits (m None = unmutated) and run on the vectors: its rc, or the word hang"""
        c = os.path.join(d, "cb_pure.c")
        text = mutlib.mutate_texts(m, lambda f: open(orig_path).read())["cb_pure.c"] if m and m.edits else open(orig_path).read()
        open(c, "w").write(text)
        exe = os.path.join(d, "cb_test")
        b = mutlib.sh(cc + list(flags) + ["-o", exe] + others + [c] + a.pure.split())
        if b.rc:
            raise mutlib.Broken("does not build:\n%s" % b.out[-1500:])
        try:
            return mutlib.sh([exe, vec], timeout=60, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0")).rc
        except mutlib.subprocess.TimeoutExpired:
            return "hang"                            # a test that never ends sees the defect too (cb_wait's own bound gone)

    def control(d):
        rc = cb_test(d, None)
        if rc != 0:
            return "the unmutated cb_pure.c fails cb_test (rc %s)" % rc

    def one(m, d):
        name, needle, repl = m.row
        if needle is None:
            if not any(p == "lib/gpon/cli_join.c" or p.endswith("/lib/gpon/cli_join.c") for p in a.pure.split()):
                raise mutlib.Broken("--pure does not name lib/gpon/cli_join.c")
            rc = cb_test(d, m, [repl])
        else:
            rc = cb_test(d, m)
        ok = rc in (1, "hang")
        return mutlib.verdict(ok, ("killed" if rc == 1 else "killed (cb_test never ended: 60 s)") if ok else "(rc %s)" % rc)

    muts = [mutlib.Mutant(r[0], [("cb_pure.c", r[1], r[2])] if r[1] is not None else [], r) for r in MUTANTS]
    return mutlib.run("cb_mutate", muts, one, control=control, work=os.path.join(a.work, "mut"))


if __name__ == "__main__":
    sys.exit(mutlib.main("cb_mutate", main))
