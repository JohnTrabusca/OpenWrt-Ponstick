#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic redundant U-Boot env for the config_onu differential (2 x 0x10000 copies at 0x0 / 0x40000 of a
512 KiB FILE, BE CRC32 + flag byte — the layout W467's mkenv.py writes). Same variables and FAKE values as W467's,
except goi_config, which here is a STRUCTURALLY VALID fake calibration (gen_vectors.make_goi: the units' member
names, section/option names and CSV shapes, invented numbers) so that `update` can be exercised.

usage: mkenv_ng.py <out> [name=value ...] [name= (delete)] [goi@<file> (goi_config from a file)]
                   [free=<N>]   append `filler=AAA…` so that exactly N bytes of the data area stay free (W489 F-04:
                                a write that needs more than N more bytes overflows)
       mkenv_ng.py --bigcur <N> print a FAKE goi_config-shaped value of exactly N characters (W487 F3: a current
                                value longer than any parse buffer)
"""
import os, struct, sys, zlib

sys.dont_write_bytecode = True                       # never leave __pycache__ in the source tree
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test"))
from gen_vectors import make_goi  # noqa: E402

V = [("ver", "U-Boot 2011.12-lantiq-gpon-1.2.24"), ("asc0", "1"), ("ethaddr", "e8:68:19:00:00:01"),
     ("ipaddr", "192.168.1.10"), ("gatewayip", "192.168.2.0"), ("netmask", "255.255.255.0"), ("committed_image", "1"),
     ("image0_is_valid", "1"), ("image1_is_valid", "1"), ("goi_config", make_goi(0)), ("nSerial", "HWTC12345678"),
     ("omci_loid", "loidA"), ("omci_lpwd", "lpwdA"), ("nPassword", "0x41 0x42 0x43 0x44 0x45 0x46 0x47 0x48 0x49 0x4a"),
     ("rebootcause", "3"), ("reboottry", "2")]


def bigcur(n):
    head, tail = "begin-base64 644 goi_config@", "@====@"
    body = "QUJD" * ((n - len(head) - len(tail)) // 4 + 1)
    return head + body[:n - len(head) - len(tail)] + tail


def main():
    if sys.argv[1] == "--bigcur":
        sys.stdout.write(bigcur(int(sys.argv[2])))
        return
    out = sys.argv[1]
    env = list(V)
    free = None
    for a in sys.argv[2:]:
        if a.startswith("free="):
            free = int(a[5:])
            continue
        if a.startswith("goi@"):
            k, v = "goi_config", open(a[4:]).read()
        else:
            k, _, v = a.partition("=")
        env = [(n, x) for n, x in env if n != k]
        if v:
            env.append((k, v))
    data = b"".join(("%s=%s" % kv).encode() + b"\0" for kv in env) + b"\0"
    if free is not None:                              # "filler=" + value + NUL, then the final NUL stays
        fill = 0x10000 - 5 - len(data) - free - len("filler=") - 1
        assert fill > 0, fill
        data = data[:-1] + b"filler=" + b"A" * fill + b"\0\0"
    assert len(data) <= 0x10000 - 5, len(data)
    data = data.ljust(0x10000 - 5, b"\0")
    img = bytearray(b"\xff" * 0x80000)
    for base, flag in ((0, 1), (0x40000, 0)):
        img[base:base + 0x10000] = struct.pack(">I", zlib.crc32(data) & 0xffffffff) + bytes([flag]) + data
    open(out, "wb").write(img)


if __name__ == "__main__":
    main()
