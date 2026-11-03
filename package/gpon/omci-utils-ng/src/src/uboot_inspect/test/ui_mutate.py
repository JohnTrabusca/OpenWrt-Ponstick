#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""ui_mutate.py — every rule of `omng uboot_inspect` is load-bearing: each MUTANT below (one needle of src/uboot_inspect
replaced) must make its NAMED check of uboot_inspect_test.py FAIL; the unmutated copy must pass those checks first.

    ui_mutate.py --top <omci-utils-ng> --work <dir> --host-cc "<cc + flags + includes>" --pure "<lib/ PURE sources>"
                 --mips-cc "<cc + flags + includes + link flags>" --mips-lib <librt.a> --test-args "--qemu Q"

Each mutant: a copy of src/uboot_inspect with ONE needle replaced (the needle must occur exactly once — else BROKEN PROBE),
the host core (and, for a MIPS-side mutant, the standalone MIPS program) rebuilt from the copy, then uboot_inspect_test.py
run on it with --only <group> (the other side: the unmutated build). The runner is tools/mutlib.py (control first, mutants in
parallel, caught copies removed). rc 0 every mutant caught · 1 a mutant survived · 2 BROKEN PROBE (the control failing included).
"""
import argparse, os, shutil, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
import mutlib  # noqa: E402

# (name, file, needle, replacement, side host|mips, group, the check that must FAIL)
MUTANTS = [
    ("md5_length_le", "ui_hash.c", "len[i] = (u8)(bits >> (8 * i));", "len[i] = (u8)(bits >> (8 * (7 - i)));", "host", "host",
     "host.digest_lengths"),
    # TASKS #572 (W747): the SHA-256 core moved to the runtime (lib/sha256/sha256.c); a file "lib/<f>" is copied into the mutant
    # and replaces its entry in --pure (host side only: the MIPS program keeps the real libng.a)
    ("sha_pad_edge", "lib/sha256/sha256.c", "sha256_update(c, pad, have < 56 ? 56 - have : 120 - have);",
     "sha256_update(c, pad, have < 55 ? 56 - have : 120 - have);", "host", "host", "host.digest_lengths"),
    ("sha_k0", "lib/sha256/sha256.c", "0x428a2f98,", "0x428a2f99,", "host", "host", "host.digest"),
    ("md5_r", "ui_hash.c", "7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,",
     "7, 12, 17, 21, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,", "host", "host", "host.digest"),
    ("used_ff", "ui_core.c", "while (used > 0 && u->buf[used - 1] == 0xFF) used--;",
     "while (used > 0 && u->buf[used - 1] == 0x00) used--;", "host", "host", "host.sizes"),
    ("whole_tail", "ui_core.c", "ui_md5_update(&m2, u->buf + used, u->len - used);", "", "host", "host", "host.digest"),
    ("padded_day", "ui_core.c", "(is_digit(c) || (k == 4 && c == ' '))", "is_digit(c)", "host", "host",
     "host.banner_padded_day"),
    ("iso_day_pad", "ui_core.c", "d[4] == ' ' ? '0' : d[4]", "d[4]", "host", "host", "host.banner_padded_day"),
    ("env_min", "ui_core.c", "if (n < UI_ENV_MIN) continue;", "if (n < 3) continue;", "host", "robust", "robust.too_few_entries"),
    ("trim_suffix", "ui_core.c", "for (u32 t = p; t < e; t++) {", "for (u32 t = e; t < e; t++) {", "host", "host",
     "host.second_copy"),
    ("same_bytes", "ui_core.c", "memcmp(u->buf + a->e[k].off, u->buf + b->e[k].off, la)", "0", "host", "host",
     "host.different_copy"),
    ("build_fmt", "ui_core.c", 'if (find(raw, rawn, "%s, Build: %s", 0)) {', "if (0) {", "host", "host", "host.strings"),
    ("fmt_excluded", "ui_core.c", 'bool fmt = find(raw, rawn, "%", 0) != NULL;', "bool fmt = false;", "host", "host",
     "host.strings"),
    ("value_ctrl", "ui_core.c", "if (!printable(c) && c != '\\t' && c != '\\n' && c != '\\r') return 0;", "(void)c;", "host", "robust",
     "robust.control_byte"),
    ("erased", "ui_core.c", "	if (!used) {\n		ui_error(u, \"erased\");", "	if (0) {\n		ui_error(u, \"erased\");", "host",
     "robust", "robust.erased"),
    ("env_cut_flag", "ui_core.c", "			ui_error(u, \"env_truncated\");\n", "", "host", "robust", "robust.env_cut"),
    ("open_rdwr", "uboot_inspect.c", "O_RDONLY | O_CLOEXEC", "O_RDWR | O_CLOEXEC", "mips", "mips", "mips.readonly"),
    ("too_big", "uboot_inspect.c", "else if (size > UI_DEV_CAP) fail = \"device_too_big\";", "", "mips", "mips",
     "mips.device_too_big"),
    # W858: the environment partition is refused — by its CRC, and (both CRCs bad) by an env right after the header
    ("env_crc_off", "ui_core.c", "	if (env_partition_crc(u)) {", "	if (env_partition_crc(u) && 0) {", "host", "robust", "robust.envpart_single_refused"),
    ("env_at_start_off", "ui_core.c", "if (u->nblocks && u->blocks[0].off <= 5) {", "if (0) {", "host", "robust",
     "robust.envpart_badcrc_refused"),
    ("env_le_off", "ui_core.c", "if (crc == be || crc == le) return true;", "if (crc == be || (crc == le && 0)) return true;", "host", "robust",
     "robust.envpart_single_refused"),
    ("env_said_off", "uboot_inspect.c", "if (str_eq(u.err[i], \"env_partition\"))", "if (0)", "mips", "mips",
     "mips.envpart_said"),
]


def build(a, src, out, pure=None):
    """host ui_host and the MIPS program from the source dir src; returns (host, mips) or raises"""
    os.makedirs(out, exist_ok=True)
    host = os.path.join(out, "ui_host")
    mips = os.path.join(out, "uboot_inspect")
    for what, cmd in (("host", "%s -I%s -o %s %s/test/ui_host.c %s/ui_core.c %s/ui_hash.c src/common/omng_status.c %s" % (
                           a.host_cc, src, host, src, src, src, pure or a.pure)),
                      ("mips", "%s -I%s -o %s %s/uboot_inspect.c %s/ui_core.c %s/ui_hash.c src/common/omng_status.c %s" % (
                           a.mips_cc, src, mips, src, src, src, a.mips_lib))):
        p = mutlib.sh(cmd, cwd=a.top)
        if p.rc:
            raise mutlib.Broken("%s build: %s" % (what, p.out[-600:]))
    return host, mips


def run_test(a, host, mips, group, work):
    cmd = [sys.executable, os.path.join(a.top, "src/uboot_inspect/test/uboot_inspect_test.py"), "--host", host, "--mips", mips,
           "--omng", os.path.join(a.top, "build/mips/omng"), "--work", work, "--only", group, "--fuzz", "30"] + a.test_args.split()
    p = mutlib.sh(cmd, timeout=1800, stderr=False)
    fails = [l.split()[1] for l in p.out.splitlines() if l.startswith("FAIL ")]
    return p.rc, fails, p.out[-400:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--host-cc", required=True)
    ap.add_argument("--pure", required=True)
    ap.add_argument("--mips-cc", required=True)
    ap.add_argument("--mips-lib", required=True)
    ap.add_argument("--test-args", default="")
    a = ap.parse_args()
    a.work = mutlib.fresh_dir(a.work)
    # the unmutated build: the control's, and the other side of every mutant (a host mutant runs the unmutated MIPS program)
    ctl = os.path.join(a.work, "_unmutated")
    a.ctl_host, a.ctl_mips = build(a, mutlib.copy_dir(os.path.join(a.top, "src/uboot_inspect"), os.path.join(ctl, "src")), ctl)

    def control(d):
        for g in sorted(set(m[5] for m in MUTANTS)):
            rc, fails, tail = run_test(a, a.ctl_host, a.ctl_mips, g, os.path.join(d, "t." + g))
            if rc != 0:
                return "group %s: %s %s" % (g, fails, tail)

    def one(m, d):
        name, fn, needle, repl, side, group, want = m.row
        pure = None
        if fn.startswith("lib/"):                         # a runtime file: mutated in a copy that replaces it in --pure
            if fn not in a.pure.split():
                raise mutlib.Broken("%s is not in --pure" % fn)
            os.makedirs(os.path.dirname(os.path.join(d, fn)))
            shutil.copy(os.path.join(a.top, fn), os.path.join(d, fn))
            mutlib.apply_once(d, m)
            pure = " ".join(os.path.join(d, fn) if x == fn else x for x in a.pure.split())
        src = mutlib.copy_dir(os.path.join(a.top, "src/uboot_inspect"), os.path.join(d, "src"),
                              None if fn.startswith("lib/") else m)
        host, mips = build(a, src, d, pure)
        if side == "host":
            mips = a.ctl_mips
        else:
            host = a.ctl_host
        rc, fails, tail = run_test(a, host, mips, group, os.path.join(d, "t"))
        return mutlib.verdict(want in fails, "rc %d fails %s" % (rc, fails[:6]))

    muts = [mutlib.Mutant(m[0], [(m[1], m[2], m[3])], m) for m in MUTANTS]
    return mutlib.run("ui_mutate", muts, one, control=control, work=os.path.join(a.work, "mut"))


if __name__ == "__main__":
    sys.exit(mutlib.main("ui_mutate", main))
