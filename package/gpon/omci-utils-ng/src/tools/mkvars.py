# SPDX-License-Identifier: GPL-2.0-only
"""mkvars.py — make variables as MAKE expands them, for the test harnesses that build a mutated copy by hand.

WHY (2026-10-25): three config_onu harnesses each re-modelled src/config_onu/tool.mk with a one-line regex and kept only the
`$(CO_DIR)/…` words of CO_PURE / CO_SYS. When TASKS #657 B put `$(CO_BOOT)` on CO_SYS's continuation line, every control build
of test-config_onu-uboot-mutate failed to link (`co_boot_verb`) and nothing ran it to notice; cc_test.py had grown a fourth,
recursive model of its own. Make is the one source of what a variable holds — this asks it (`make print-vars`).

  mkvars(top, "CO_PROG", …)  -> {"CO_PROG": ["src/config_onu/co_pure.c", …], …}   (each word as make expands it)
  co_pure(top)               -> (in_co, others): CO_PURE (the PURE tier co_test links) split the same way
  co_program(top)            -> (in_co, others): config_onu's standalone program (CO_PROG) split into the files under
                                src/config_onu/ (relative to it: what a mutant copies and edits) and the rest (repo-relative)
  omng_inc(top)              -> omng's include flags (OMNG_INC), absolute — what every applet source compiles with
  co_tree(top, d, copy=())   -> <d>/src/config_onu, a copy of src/config_onu with its sibling directories (common, sfp_i2c,
                                optic, goi_decode) beside it as symlinks — or as copies when named in `copy`, for a mutant
                                that edits them — so every relative include ("../common/…", "../../optic/…") resolves

A variable make leaves empty or undefined is BROKEN (SystemExit), never an empty list.
"""
import os
import shutil
import subprocess

CO_PREFIX = "src/config_onu/"


def mkvars(top, *names):
    r = subprocess.run(["make", "-s", "--no-print-directory", "-C", top, "print-vars", "VARS=" + " ".join(names)],
                       capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("BROKEN: make print-vars VARS=%s: rc %d %s" % (" ".join(names), r.returncode, r.stderr[-400:]))
    out = {}
    for line in r.stdout.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            out[k] = v.split()
    missing = [n for n in names if not out.get(n)]
    if missing:
        raise SystemExit("BROKEN: make expands %s to nothing" % ", ".join(missing))
    return out


def co_program(top):
    words = mkvars(top, "CO_PROG")["CO_PROG"]
    in_co = [w[len(CO_PREFIX):] for w in words if w.startswith(CO_PREFIX)]
    others = [w for w in words if not w.startswith(CO_PREFIX)]
    return in_co, others


def omng_inc(top):
    """omng's -I list (OMNG_INC) with absolute paths: every applet source, config_onu's included, compiles with it"""
    return [("-I" + os.path.join(top, w[2:])) if w.startswith("-I") and not os.path.isabs(w[2:]) else w
            for w in mkvars(top, "OMNG_INC")["OMNG_INC"]]


def co_pure(top):
    """(in_co, others) of CO_PURE, as co_program — W908: it returned the src/config_onu/ words alone, so when F-K put
    src/common/omng_cmdline.c into CO_PURE every co_test a mutant built failed to link (omng_cmdline_get)"""
    words = mkvars(top, "CO_PURE")["CO_PURE"]
    return [w[len(CO_PREFIX):] for w in words if w.startswith(CO_PREFIX)], [w for w in words if not w.startswith(CO_PREFIX)]


CO_SIBLINGS = ("common", "sfp_i2c", "optic", "goi_decode")


def co_tree(top, d, copy=()):
    src = os.path.join(d, "src")
    os.makedirs(src, exist_ok=True)
    co = os.path.join(src, "config_onu")
    shutil.copytree(os.path.join(top, "src", "config_onu"), co, ignore=shutil.ignore_patterns("__pycache__"))
    for other in CO_SIBLINGS:
        real = os.path.join(top, "src", other)
        if other in copy:
            shutil.copytree(real, os.path.join(src, other), ignore=shutil.ignore_patterns("__pycache__", "test"))
        else:
            os.symlink(real, os.path.join(src, other))
    return co
