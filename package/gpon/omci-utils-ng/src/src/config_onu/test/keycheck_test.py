#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""keycheck_test.py — `config_onu key_check` checks a batch WHOLE or refuses it (W1036, R2 #1).

Until W1036 the verb stopped at its 64th line and at 32 KiB of input SILENTLY and still exited 0 ("every value accepted"):
a 65-change agent call passed its tail unvalidated. Each case below hands one batch on standard input to the config_onu
build given (under qemu-mips) and states the exit code and the refused keys it must print:
  tail65     64 accepted values, then a refused one            -> rc 1, the 65th named      (rc 0, nothing, before W1036)
  full       1024 accepted lines                              -> rc 0
  over       1025 lines                                       -> rc 2, nothing checked
  big        a 65535-byte gpon.goi.goivalue (the registry's longest) and a refused value after it -> rc 1, named
  toolong    more than 128 KiB                                -> rc 2
  nul        a NUL byte                                       -> rc 2
  notkv      a line without '='                               -> rc 2
  blanks     values with a blank at either end (gpon_keys.h BLANKS: refused by the validator) -> rc 1
  rows16 / rows17 / rows_joined / rows_bad (W1189) a row list as one KEY=ITEM line per item: its items counted over its lines —
             16 quirk rows accepted, 17 refused ONCE; lines that each hold rows joined by one space counted the same; a refused
             row reported once, with no count line on top (rows_bad33: 33 rows, one of them refused)
usage: keycheck_test.py --bin <build/mips/config_onu(.sbx)> [--qemu qemu-mips-static] [--only a,b]
rc 0 every case PASS · 1 a case FAILED · 2 BROKEN PROBE (the binary did not run)"""
import argparse, os, subprocess, sys


def cases():
    ok = "gpon.onu.ip_hosts=2\n"
    bad = "gpon.gpe.num_pe=99\n"
    return [
        ("tail65", (ok * 64 + bad).encode(), 1, ["gpon.gpe.num_pe"]),
        ("full", (ok * 1024).encode(), 0, []),
        ("over", (ok * 1025).encode(), 2, []),
        ("big", ("gpon.goi.goivalue=" + "A" * 65535 + "\n" + ok * 10 + bad).encode(), 1, ["gpon.gpe.num_pe"]),
        ("toolong", ("gpon.goi.goivalue=" + "A" * (128 * 1024) + "\n").encode(), 2, []),
        ("nul", (ok + "gpon.onu.ip_hosts=1\0\n").encode(), 2, []),
        ("notkv", (ok + "gpon.onu.ip_hosts\n").encode(), 2, []),
        ("blanks", "gpon.onu.ip_hosts= 2\ngpon.gpe.num_pe=6 \ngpon.onu.uni_type=pptp\n".encode(), 1,
         ["gpon.onu.ip_hosts", "gpon.gpe.num_pe"]),
        ("rows16", ("gpon.onu.persona_quirk=+dyn_pwr_later\n" * 16 + ok).encode(), 0, []),
        ("rows17", ("gpon.onu.persona_quirk=+dyn_pwr_later\n" * 17 + ok).encode(), 1, ["gpon.onu.persona_quirk"]),
        ("rows_joined", ("gpon.onu.persona_quirk=+dyn_pwr_later -unknown_class_4\n" * 9).encode(), 1, ["gpon.onu.persona_quirk"]),
        ("rows_bad", ("gpon.onu.persona_answer=257.get=0\ngpon.onu.persona_answer=257.get=8\n" + ok).encode(), 1,
         ["gpon.onu.persona_answer"]),
        ("rows_bad33", ("".join("gpon.onu.persona_answer=%d.get=0\n" % (1000 + i) for i in range(32)) +
                        "gpon.onu.persona_answer=257.get=8\n").encode(), 1, ["gpon.onu.persona_answer"]),
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True)
    ap.add_argument("--qemu", default=os.environ.get("QEMU", "qemu-mips-static"))
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    if not os.path.isfile(a.bin):
        print("keycheck_test: BROKEN PROBE: no %s" % a.bin); return 2
    only = set(x for x in a.only.split(",") if x)
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    # control: the binary answers at all (an empty batch = rc 0, nothing printed)
    p = subprocess.run([a.qemu, a.bin, "key_check"], input=b"", capture_output=True, env=env, timeout=60)
    if p.returncode != 0 or p.stdout:
        print("keycheck_test: BROKEN PROBE: an empty batch gave rc %d %r" % (p.returncode, p.stdout[:200])); return 2
    bad = 0
    for name, data, rc, keys in cases():
        if only and name not in only:
            continue
        p = subprocess.run([a.qemu, a.bin, "key_check"], input=data, capture_output=True, env=env, timeout=120)
        got = [l.split("\t")[1] for l in p.stdout.decode("utf-8", "replace").splitlines()
               if l.startswith("refused\t") and l.count("\t") >= 2]
        good = p.returncode == rc and sorted(got) == sorted(keys) and (rc != 2 or not p.stdout)
        print("%-8s %s  rc %d (want %d)  refused %s (want %s)%s" % (
            name, "PASS" if good else "FAIL", p.returncode, rc, got, keys,
            "" if good else "  stderr: " + p.stderr.decode("utf-8", "replace").strip()[:200]))
        bad += not good
    print("keycheck_test:", "every case PASS" if not bad else "%d case(s) FAILED" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
