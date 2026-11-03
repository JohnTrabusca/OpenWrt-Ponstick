#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""check_static.py — a program must be a self-contained static MIPS32 BE o32 ELF (musl, linked -static since TASKS #492):
ET_EXEC, no PT_INTERP, no PT_DYNAMIC, no undefined symbol except a WEAK one or `_gp_disp` (the MIPS linker's own symbol for PIC code,
which musl's objects are: it is resolved in the link and only listed UND), entry == __start, and no .MIPS.abiflags FP mode other than
soft/any. rc 0 ok, 1 violation, 2 broken probe.   tools/check_static.py --readelf <cross-readelf> ELF...
LIMITS: structure only — it says nothing about what the program does."""
import argparse, re, subprocess, sys

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--readelf", required=True)
    ap.add_argument("elf", nargs="+")
    a = ap.parse_args()
    bad = 0
    for e in a.elf:
        try:
            h = subprocess.run([a.readelf, "-W", "-h", "-l", "-s", "-A", e], capture_output=True, text=True, check=True).stdout
        except Exception as ex:
            print("check_static: BROKEN PROBE:", ex); return 2
        errs = []
        if "EXEC (Executable file)" not in h: errs.append("not ET_EXEC")
        if "big endian" not in h: errs.append("not big-endian")
        if not re.search(r"Flags:.*o32", h): errs.append("not o32")
        if re.search(r"^\s*INTERP\b", h, re.M): errs.append("has PT_INTERP")
        if re.search(r"^\s*DYNAMIC\b", h, re.M): errs.append("has PT_DYNAMIC")
        m = re.search(r"Entry point address:\s+0x([0-9a-f]+)", h)
        entry = int(m.group(1), 16) if m else None
        starts = [int(x.split()[1], 16) for x in h.splitlines() if re.search(r"\s__start$", x)]
        if starts and entry not in starts: errs.append("entry is not __start")
        und = [x for x in h.splitlines() if re.search(r"\sUND\s+\S", x) and not re.search(r"\sWEAK\s", x)
               and x.split()[-1] != "_gp_disp"]
        if und: errs.append("undefined symbols: %s" % [u.split()[-1] for u in und])
        fp = re.search(r"FP ABI:\s*(.*)", h)
        if fp and not re.search(r"soft|Any|Hard or soft", fp.group(1), re.I): errs.append("FP ABI %s" % fp.group(1))
        print("check_static: %s: %s" % (e, "OK" if not errs else "; ".join(errs)))
        bad += bool(errs)
    return 1 if bad else 0

sys.exit(main())
