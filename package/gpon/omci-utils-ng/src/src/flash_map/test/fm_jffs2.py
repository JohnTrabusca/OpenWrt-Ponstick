#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""fm_jffs2.py — the JFFS2 settings image of `omng flash_map` against OpenWrt's own `mtd -j` generator, byte for byte (W950).

    fm_jffs2.py --ref <fm_jffs2_ref> --ours <fm_jffs2_ours> --qemu Q --work DIR

Both are MIPS (big-endian) programs run under qemu over the SAME archive file: fm_jffs2_ref links package/system/mtd/src/jffs2.c
unchanged (mtd_replace_jffs2, what `mtd -j sysupgrade.tgz write - <slot>` writes at the image's 0xdeadc0de block — the way
stick-trial and sysupgrade's keep-settings carry a unit's settings); fm_jffs2_ours is fm_core.c's fm_jffs2_build. Sizes: every
place the generator's control flow turns (a node filling a block exactly, a remainder of <= 128 bytes, 4096-byte chunks,
the archive limit) and a real gzip tarball, each named sysupgrade.tgz (mtd names the node after the file). Both writers put the
archive's stat() atime in the inode node, so it must not move between the two runs: it is set an hour AHEAD of now (W960).
Under relatime a read updates atime when atime <= mtime OR atime <= ctime — and utime() itself sets ctime to the moment of the
call, after any atime <= now: with atime = now (until W960) the FIRST program's read moved it, and when that read fell in a
later second the second program wrote another atime (r666's bless: jffs2.size.262016, first difference at byte 103 = the LSB of
the first inode's atime; measured on build/scratch's ext4 relatime: atime = now moves on a read 1.2 s later, now + 3600 does
not). PASS/FAIL <name>; rc 0 all passed · 1 a check failed · 2 BROKEN PROBE (a program did not run).
"""
import argparse, io, os, subprocess, sys, tarfile, time

FM_ARCHIVE_MAX = 4 * (65536 - 32)   # fm.h FM_ARCHIVE_MAX: 4 stash blocks of 65504 bytes
B = 65536
ATIME_AHEAD = 3600                  # atime past ctime (and past now): relatime never moves it on a read (see above)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--ours", required=True)
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    # 12 cleanmarker + 56 dirent (40 + 14 + pad 2) = 68; a node is 68 + data
    first_room = B - 68 - 68          # data that fills block 0 exactly
    sizes = [1, 2, 3, 4, 127, 128, 129, 4095, 4096, 4097, 8192, first_room - 1, first_room, first_room + 1,
             B - 68 - 68 - 128, B - 68 - 68 - 129, 65000, 2 * B, 150001, FM_ARCHIVE_MAX - 1, FM_ARCHIVE_MAX]
    # every node is 68 + <= 4096: walk a size grid near the block ends too
    sizes += list(range(60000, 64000, 397))
    fails = 0
    n = 0
    for i, sz in enumerate(sizes):
        # mtd names the JFFS2 file after the archive's basename: sysupgrade.tgz, as stick-trial / sysupgrade pass it
        os.makedirs(os.path.join(a.work, "a%d" % i), exist_ok=True)
        p = os.path.join(a.work, "a%d" % i, "sysupgrade.tgz")
        data = os.urandom(sz)
        open(p, "wb").write(data)
        now = int(time.time())
        os.utime(p, (now + ATIME_AHEAD, now - 100))
        outs = []
        for prog, tag in ((a.ours, "ours"), (a.ref, "ref")):
            o = os.path.join(a.work, "a%d.%s" % (i, tag))
            r = subprocess.run([a.qemu, prog, p, o], env=env, capture_output=True)
            if r.returncode != 0 or not os.path.exists(o):
                print("BROKEN PROBE %s on %d bytes: rc %d %s" % (tag, sz, r.returncode, r.stderr[-200:]))
                return 2
            outs.append(open(o, "rb").read())
        n += 1
        same = outs[0] == outs[1]
        if not same:
            fails += 1
            d = next((k for k in range(min(len(outs[0]), len(outs[1]))) if outs[0][k] != outs[1][k]), None)
            print("FAIL jffs2.size.%d — ours %d bytes, mtd %d bytes, first difference at %s" % (sz, len(outs[0]), len(outs[1]), d))
        else:
            print("PASS jffs2.size.%d (%d blocks)" % (sz, len(outs[0]) // B))
    # a real settings tarball (sysupgrade -b's shape: a gzip tar of /etc files)
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode="w:gz") as t:
        for k in range(40):
            payload = ("config section%d\n\toption value '%s'\n" % (k, "x" * (k * 37))).encode()
            ti = tarfile.TarInfo("etc/config/f%d" % k)
            ti.size = len(payload)
            t.addfile(ti, io.BytesIO(payload))
    os.makedirs(os.path.join(a.work, "tgz"), exist_ok=True)
    p = os.path.join(a.work, "tgz", "sysupgrade.tgz")
    open(p, "wb").write(bio.getvalue())
    os.chmod(p, 0o600)
    now = int(time.time())
    os.utime(p, (now + ATIME_AHEAD, now - 100))
    outs = []
    for prog, tag in ((a.ours, "ours"), (a.ref, "ref")):
        o = p + "." + tag
        r = subprocess.run([a.qemu, prog, p, o], env=env, capture_output=True)
        if r.returncode:
            print("BROKEN PROBE %s on the tarball" % tag)
            return 2
        outs.append(open(o, "rb").read())
    n += 1
    if outs[0] == outs[1] and outs[0][:4] == bytes.fromhex("19852003"):
        print("PASS jffs2.tarball")
    else:
        fails += 1
        print("FAIL jffs2.tarball")
    print("fm_jffs2: %d cases, %d failed" % (n, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
