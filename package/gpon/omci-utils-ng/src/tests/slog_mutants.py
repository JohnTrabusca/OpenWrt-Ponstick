#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""slog_mutants.py — the mutation test of lib/slog/slog.c's /dev/kmsg fallback (TASKS #591, W767).

Each mutant is a sed-like text edit of a COPY of lib/slog/slog.c, compiled with the program flags and linked into lib_test ahead
of libng.a (the archive's slog.o is then never pulled); lib_test runs under qemu and must FAIL at least one check of its
[syslog-kmsg] section. libng.a and lib/slog/slog.c are never altered.

usage: slog_mutants.py --cc CC --cflags 'FLAGS' --ldflags 'FLAGS' --lib libng.a --qemu QEMU --work ABSDIR -- ENV_BIN STOCK2_ETC
rc 0 every mutant caught · 1 a mutant survived · 2 BROKEN (an edit did not apply, a mutant did not compile, the unmutated copy fails)
"""
import argparse, os, shlex, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(TOP, "tools"))
import test_slots                # noqa: E402  (#512: the machine-wide case pool)

# (name, what it models, old text, new text) — each old text must occur EXACTLY once
MUTANTS = [
    ("no_fallback", "the fallback call removed (logd unreachable drops the line, as before #591)",
     "\tlog_kmsg(line, plen, len);", "\tif (0) log_kmsg(line, plen, len);"),
    ("pre591_return", "the pre-#591 early return when /dev/log cannot be connected",
     "if (log_connect()) break;", "if (log_connect()) return;"),
    ("fallback_when_up", "the fallback ALSO when logd took the line",
     "if (r >= 0 || r == -EAGAIN) return;", "if (r >= 0 || r == -EAGAIN) { log_kmsg(line, plen, len); return; }"),
    ("blocking_open", "O_NONBLOCK dropped from the kmsg open (a FIFO without a reader blocks for ever)",
     "O_WRONLY | O_APPEND | O_NONBLOCK |", "O_WRONLY | O_APPEND |"),
    ("keeps_stamp", "the 16-byte RFC 3164 stamp written to the kernel log too",
     "if (i >= plen && i < plen + 16) continue;", "if (0) continue;"),
    ("keeps_newlines", "inner newlines written as-is",
     "k[n++] = line[i] == '\\n' ? ' ' : line[i];", "k[n++] = line[i];"),
    ("cap_1024", "the 3.10 LOG_LINE_MAX cap lifted to 1024",
     "#define KMSG_LINE_MAX 992", "#define KMSG_LINE_MAX 1024"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", required=True)
    ap.add_argument("--cflags", required=True)
    ap.add_argument("--ldflags", required=True)
    ap.add_argument("--lib", required=True)
    ap.add_argument("--qemu", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("rest", nargs="*")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    if "/build/scratch/" not in work:
        print("slog_mutants: refusing work dir %r" % work)
        return 2
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    src = open(os.path.join(TOP, "lib/slog/slog.c")).read()
    cc = shlex.split(a.cc) + shlex.split(a.cflags) + ["-I" + os.path.join(TOP, "lib")]
    survived = broken = 0

    def build_run(name, text):
        c = os.path.join(work, name + ".c")
        o = os.path.join(work, name + ".o")
        exe = os.path.join(work, name + ".lib_test")
        open(c, "w").write(text)
        r = subprocess.run(cc + ["-c", c, "-o", o], capture_output=True, text=True)
        if r.returncode:
            return None, "compile: " + r.stderr[-400:]
        r = subprocess.run(shlex.split(a.cc) + shlex.split(a.cflags) + shlex.split(a.ldflags) +
                           ["-o", exe, os.path.join(TOP, "tests/lib_test.c"), o, a.lib], capture_output=True, text=True)
        if r.returncode:
            return None, "link: " + r.stderr[-400:]
        d = name + ".d"                      # RELATIVE scratch (the socket paths stay under 108 bytes)
        try:
            r = subprocess.run([a.qemu, exe, d] + a.rest, cwd=work, capture_output=True, text=True, timeout=600)
        finally:
            shutil.rmtree(os.path.join(work, d), ignore_errors=True)
        return r, ""

    # the unmutated control and every mutant: one test_slots case each (each its own .c/.o/exe and relative run dir)
    cases = [("unmutated", "", None, None)] + MUTANTS
    for name, what, old, new in MUTANTS:
        if src.count(old) != 1:
            print("%-18s BROKEN: edit text found %d times" % (name, src.count(old)))
            return 2

    def one(case):
        name, what, old, new = case
        return build_run(name, src if old is None else src.replace(old, new))

    results = test_slots.pmap(one, cases, rss_mb=150, label="slog_mutants")
    r, err = results[0]
    if r is None or r.returncode != 0:
        print("slog_mutants: BROKEN — the unmutated copy fails (%s)" % (err or (r.stdout[-600:] + r.stderr[-600:])))
        return 2
    print("%-18s PASS (unmutated copy: %s)" % ("baseline", r.stdout.strip().splitlines()[-1]))
    for (name, what, old, new), (r, err) in zip(MUTANTS, results[1:]):
        if r is None:
            print("%-18s BROKEN: %s" % (name, err))
            broken += 1
            continue
        fails = [l for l in r.stdout.splitlines() if l.startswith("FAIL [syslog-kmsg]")]
        if r.returncode != 0 and fails:
            print("%-18s CAUGHT (%d kmsg checks failed: %s) — %s" % (name, len(fails), fails[0].split(": ", 1)[-1][:90], what))
        else:
            survived += 1
            print("%-18s SURVIVED (rc %d) — %s" % (name, r.returncode, what))
    shutil.rmtree(work, ignore_errors=True)
    print("slog_mutants: %d mutants, %d caught, %d survived, %d broken" %
          (len(MUTANTS), len(MUTANTS) - survived - broken, survived, broken))
    return 2 if broken else 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
