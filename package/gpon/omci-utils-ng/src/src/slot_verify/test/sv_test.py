#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sv_test.py — `omng slot_verify` under qemu over fake slots built from REAL images (W840, TASKS #638 step 6).

    sv_test.py --sbx <slot_verify.sbx> --omng <omng> --qemu Q --stock2 <unpacked/stock2> --ours <erofs sysupgrade .bin>
               --hostbin <staging host/bin> --work DIR [--only GROUPS]
    sv_test.py --json-only --sbx … --qemu Q --ours … --hostbin … --work DIR --status-json DIR

Fixtures (in --work, never committed): the flash of ft_sbx.py's tree (this board's map, the env with the spare's select_image)
with slot 0 = our newest EROFS sysupgrade image (as `mtd write` leaves it: the image's bytes up to the root file system's end,
then the "deadc0de" first-boot marker the image carries) and slot 1 = stock2's kernel + squashfs; ./dev/mtd2 ("linux") and
./dev/mtd6 ("image1") are the two windows; the door's eccsr a file of planted status bytes. GROUND TRUTH is the host's own
extraction (fsck.erofs --extract / unsquashfs): the counts of files, directories and links and the bytes of every regular file.
Groups (PASS/FAIL <name>; the mutation runner keys on the names):
  ours.*     the running slot: verdict intact, the counts and bytes equal the host's, the superblock CRC, `proves` lists all four
             checks, --compare with the image itself (identical) and with a copy differing in one byte (damaged, the offset)
  stock2.*   the free slot holding stock2's squashfs: intact, the counts equal unsquashfs's, no superblock CRC (squashfs has none)
  flip.*     one byte changed in the slot: in the kernel (CRC bad: damaged), in the EROFS superblock (CRC bad: damaged), inside
             compressed root file system data (the walk alone: what it sees is RECORDED, never assumed; --compare: damaged)
  ecc.*      planted ECC events: a corrected bit in the root file system (intact_corrected, rc 0, region counts), one after it
             (intact), units with ECC off (counted, `units_programmed_twice`), an unreadable unit; the W25Q128: no scan, `weak_cells`
  slot.*     an erased slot (empty, rc 1); --slot free / 0 / 1; the running slot unknown (no mtdparts=): rc 2, nothing printed
  misc.*     the deadline (incomplete, rc 2), read-only (qemu -strace: no write but fd 1, no open for writing but the lock file),
             the real applet's usage
rc 0 all passed · 1 a check failed · 2 BROKEN PROBE.
LIMITS: the slots are files and the door a file; the decoders are slot_inspect's (their own tests: test-slot_inspect).
"""
import argparse, json, os, re, shutil, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(TOP, "src", "flash_test", "test"))
sys.path.insert(0, os.path.join(TOP, "tools"))
import ft_sbx  # noqa: E402
import test_slots  # noqa: E402

results = {"fail": 0, "n": 0}
S0, S0SZ, S1, S1SZ = 0xC0000, 0x740000, 0x800000, 0x800000
ECC_MIN, UNITS = 0xC0000, (0x1000000 - 0xC0000) // 16


def check(name, cond, detail=""):
    results["n"] += 1
    if cond:
        print("PASS %s" % name)
    else:
        results["fail"] += 1
        print("FAIL %s%s" % (name, (" — " + detail) if detail else ""))
    sys.stdout.flush()
    return cond


def broken(msg):
    print("BROKEN PROBE: " + msg)
    sys.exit(2)


def tool(a, *names):
    for n in names:
        p = os.path.join(a.hostbin, n) if a.hostbin else None
        if p and os.path.isfile(p):
            return p
        w = shutil.which(n)
        if w:
            return w
    broken("none of %s found" % (names,))


# ---------------------------------------------------------------------------------------------- fixtures
def our_span(ob):
    kend = 64 + struct.unpack(">I", ob[12:16])[0]
    eoff = next((o for o in (kend, (kend + 0xFFFF) & ~0xFFFF) if struct.unpack("<I", ob[o + 1024:o + 1028])[0] == 0xE0F5E1E2), None)
    if eoff is None:
        broken("no EROFS superblock after the kernel in the image")
    blocks, bbits = struct.unpack("<I", ob[eoff + 1060:eoff + 1064])[0], ob[eoff + 1036]
    return kend, eoff, eoff + (blocks << bbits)


def tree_counts(root):
    files = dirs = links = 0
    nbytes = 0
    for dp, dns, fns in os.walk(root):
        for n in dns:
            if os.path.islink(os.path.join(dp, n)):
                links += 1
            else:
                dirs += 1
        for n in fns:
            p = os.path.join(dp, n)
            if os.path.islink(p):
                links += 1
            elif os.path.isfile(p):
                files += 1
                nbytes += os.path.getsize(p)
    return {"files": files, "dirs": dirs + 1, "links": links, "bytes": nbytes}


def fixtures(a, work):
    if not os.path.isfile(a.ours):
        broken("our EROFS sysupgrade image missing: %s" % a.ours)
    ob = open(a.ours, "rb").read()
    kend, eoff, rend = our_span(ob)
    fx = {"ob": ob, "kend": kend, "eoff": eoff, "rend": rend}
    # what `mtd write` leaves: the image up to the end of its root file system + the deadc0de marker (the fwtool trailer is
    # stripped by sysupgrade); the rest of the 7424 KiB slot erased
    span = ob[:rend + 4] if ob[rend:rend + 4] == b"\xde\xad\xc0\xde" else ob[:rend]
    fx["slot0"] = span.ljust(S0SZ, b"\xff")
    fx["bin"] = os.path.join(work, "ours.bin")
    open(fx["bin"], "wb").write(ob)
    fsck = tool(a, "fsck.erofs")
    ef = os.path.join(work, "ours.erofs")
    open(ef, "wb").write(ob[eoff:rend])
    t0 = os.path.join(work, "tree_ours")
    shutil.rmtree(t0, ignore_errors=True)
    if subprocess.run([fsck, "--extract=" + t0, ef], capture_output=True).returncode:
        broken("fsck.erofs --extract failed")
    fx["truth_ours"] = tree_counts(t0)
    if a.stock2:
        k, r = os.path.join(a.stock2, "kernel.uImage"), os.path.join(a.stock2, "rootfs.squashfs")
        if not (os.path.isfile(k) and os.path.isfile(r)):
            broken("stock2 kernel.uImage / rootfs.squashfs missing under %s" % a.stock2)
        kb, rb = open(k, "rb").read(), open(r, "rb").read()
        fx["slot1"] = (kb + rb).ljust(S1SZ, b"\xff")
        t2 = os.path.join(work, "tree_stock2")
        shutil.rmtree(t2, ignore_errors=True)
        if subprocess.run([tool(a, "unsquashfs", "unsquashfs4"), "-q", "-no-xattrs", "-d", t2, r], capture_output=True).returncode:
            broken("unsquashfs failed")
        fx["truth_stock2"] = tree_counts(t2)
        fx["sq_off"] = len(kb)
    else:
        fx["slot1"] = b"\xff" * S1SZ
    return fx


def tree(a, fx, name, slot0=None, slot1=None, eccsr=None, **kw):
    d = ft_sbx.make_tree(os.path.join(a.work, name), **kw)
    f = bytearray(open(os.path.join(d, "flash.img"), "rb").read())
    f[S0:S0 + S0SZ] = slot0 if slot0 is not None else fx["slot0"]
    f[S1:S1 + S1SZ] = slot1 if slot1 is not None else fx["slot1"]
    open(os.path.join(d, "flash.img"), "wb").write(f)
    os.makedirs(os.path.join(d, "dev"), exist_ok=True)
    open(os.path.join(d, "dev/mtd2"), "wb").write(f[S0:S0 + S0SZ])
    open(os.path.join(d, "dev/mtd6"), "wb").write(f[S1:S1 + S1SZ])
    open(os.path.join(d, "sys/kernel/debug/spi-falcon/flash_health/eccsr"), "wb").write(eccsr or bytes(UNITS))
    return d


def run(a, d, *args, strace=False, sbx=None):
    cmd = [a.qemu] + (["-strace"] if strace else []) + [sbx or a.sbx] + list(args)
    env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
    p = subprocess.run(cmd, cwd=d, capture_output=True, text=True, env=env, timeout=900)
    try:
        doc = json.loads(p.stdout)["slot_verify"]
    except Exception:
        doc = None
    return p.returncode, doc, p


def counts_match(doc, truth):
    r = doc["rootfs"]
    return r["files"] == truth["files"] and r["dirs"] == truth["dirs"] and r["links"] == truth["links"] and \
        r["file_bytes"] == truth["bytes"]


# ---------------------------------------------------------------------------------------------- groups
def g_ours(a, fx):
    d = tree(a, fx, "ours")
    rc, doc, p = run(a, d, "--json")
    check("ours.rc", rc == 0, "rc %d %s" % (rc, p.stderr[-300:]))
    if not doc:
        return
    t = fx["truth_ours"]
    check("ours.verdict", doc["verdict"] == "intact" and doc["running"] is True and doc["slot"] == 0 and doc["mtd"] == 2, str(doc)[:300])
    check("ours.counts", counts_match(doc, t), "doc %s truth %s" % ({k: doc["rootfs"][k] for k in ("files", "dirs", "links", "file_bytes")}, t))
    check("ours.read_all", doc["read_bytes"] >= doc["rootfs"]["bytes"] + doc["kernel"]["size"] and
          doc["rootfs"]["decoded_extents"] > 0 and doc["rootfs"]["extents_too_big"] == 0,
          "read %d bytes of a %d-byte root file system" % (doc["read_bytes"], doc["rootfs"]["bytes"] or 0))
    check("ours.superblock", doc["rootfs"]["superblock_crc_ok"] is True and doc["rootfs"]["type"] == "erofs")
    check("ours.proves", doc["proves"] == ["kernel_crc", "rootfs_superblock", "rootfs_readable", "ecc_clean"], str(doc["proves"]))
    check("ours.cannot_prove", doc["cannot_prove"] == ["rootfs_content", "overlay_content", "multi_bit_errors"], str(doc["cannot_prove"]))
    check("ours.overlay", doc["overlay"] and doc["overlay"]["offset"] == S0 + ((fx["rend"] + 0xffff) & ~0xffff), str(doc["overlay"]))
    check("ours.env_flags", doc["valid"] is True and doc["committed"] is True and doc["retired"] is False)
    rc, doc, p = run(a, d, "--json", "--compare", fx["bin"])
    check("ours.compare_equal", rc == 0 and doc["compare"]["equal"] is True and doc["compare"]["bytes"] == fx["rend"] and
          "identical_to_file" in doc["proves"] and "rootfs_content" not in doc["cannot_prove"], str(doc and doc["compare"]))
    other = bytearray(fx["ob"])
    off = fx["eoff"] + 300000
    other[off] ^= 0x10
    ob2 = os.path.join(a.work, "other.bin")
    open(ob2, "wb").write(other)
    rc, doc, p = run(a, d, "--json", "--compare", ob2)
    check("ours.compare_differs", rc == 1 and doc["verdict"] == "damaged" and doc["compare"]["first_difference"] == off,
          str(doc and doc["compare"]))
    bad = os.path.join(a.work, "notanimage.bin")
    open(bad, "wb").write(b"\x00" * 1024)
    rc, doc, p = run(a, d, "--json", "--compare", bad)
    check("ours.compare_unusable", rc == 2 and doc["compare"]["file_unusable"] is True and doc["verdict"] == "incomplete",
          "rc %d %s" % (rc, doc and doc["compare"]))
    rc, _, p = run(a, d)
    check("ours.text", rc == 0 and "verdict         : intact" in p.stdout and "not proven" in p.stdout, p.stdout[-400:])


def g_stock2(a, fx):
    if "truth_stock2" not in fx:
        return
    d = tree(a, fx, "stock2")
    rc, doc, p = run(a, d, "--json", "--slot", "free")
    check("stock2.rc", rc == 0, "rc %d %s" % (rc, p.stderr[-300:]))
    if not doc:
        return
    check("stock2.verdict", doc["verdict"] == "intact" and doc["slot"] == 1 and doc["mtd"] == 6 and doc["running"] is False and
          doc["rootfs"]["type"] == "squashfs" and doc["rootfs"]["superblock_crc_ok"] is None, str(doc)[:300])
    check("stock2.counts", counts_match(doc, fx["truth_stock2"]),
          "doc %s truth %s" % ({k: doc["rootfs"][k] for k in ("files", "dirs", "links", "file_bytes")}, fx["truth_stock2"]))
    rc2, doc2, _ = run(a, d, "--json", "--slot", "1")
    check("stock2.by_number", rc2 == 0 and doc2["slot"] == 1 and doc2["mtd"] == 6)


def g_flip(a, fx):
    def flipped(off, bit=0x01):
        s = bytearray(fx["slot0"])
        s[off] ^= bit
        return bytes(s)
    d = tree(a, fx, "flip_kernel", slot0=flipped(100000))
    rc, doc, _ = run(a, d, "--json")
    check("flip.kernel", rc == 1 and doc["verdict"] == "damaged" and doc["kernel"]["data_crc_ok"] is False and
          "kernel_crc" not in doc["proves"], str(doc and doc["kernel"]))
    d = tree(a, fx, "flip_sb", slot0=flipped(fx["eoff"] + 1024 + 48))       # the superblock's uuid: harmless to the decoders
    rc, doc, _ = run(a, d, "--json")
    check("flip.superblock", rc == 1 and doc["verdict"] == "damaged" and doc["rootfs"]["superblock_crc_ok"] is False,
          str(doc and doc["rootfs"]))
    # inside the root file system's data: what the walk sees is recorded (DATA), --compare must see it every time
    seen = []
    for k, frac in enumerate((0.25, 0.5, 0.75)):
        off = fx["eoff"] + int((fx["rend"] - fx["eoff"]) * frac)
        d = tree(a, fx, "flip_data%d" % k, slot0=flipped(off, 0x08))
        rc, doc, _ = run(a, d, "--json")
        rc2, doc2, _ = run(a, d, "--json", "--compare", fx["bin"])
        seen.append((off, doc["verdict"] if doc else None, doc2["compare"]["first_difference"] if doc2 else None))
        check("flip.data%d.compare" % k, rc2 == 1 and doc2["verdict"] == "damaged" and doc2["compare"]["first_difference"] == off,
              str(doc2 and doc2["compare"]))
    print("INFO flip.data walk verdicts (offset, walk alone, compare's first difference): %s" % seen)
    # the walk alone is no proof of content (sv.h): but a flip it does see must make the slot damaged — DATA on r658: 3 of 3
    check("flip.data_walk", any(v == "damaged" for _o, v, _f in seen), "no sampled flip was seen by the walk: %s" % seen)
    a.flip_seen = seen


def g_ecc(a, fx):
    def u(addr):
        return (addr - ECC_MIN) // 16
    e = bytearray(UNITS)
    e[u(S0 + fx["eoff"] + 4096)] = 2                     # a corrected bit in the root file system
    e[u(S0 + fx["eoff"] + 8192)] = 1                     # a unit with ECC off
    e[u(S0 + 0x700000)] = 4                              # an ECC-code error after the root file system (the overlay)
    d = tree(a, fx, "ecc", eccsr=bytes(e))
    rc, doc, _ = run(a, d, "--json")
    reg = {r["region"]: r for r in doc["ecc"]["regions"]} if doc else {}
    check("ecc.corrected", rc == 0 and doc["verdict"] == "intact_corrected" and reg["rootfs"]["eeccd"] == 1 and
          reg["rootfs"]["eccdi"] == 1 and reg["rest"]["eecc"] == 1 and reg["kernel"]["eeccd"] == 0 and
          doc["ecc"]["first_event"] == S0 + fx["eoff"] + 4096 and "ecc_clean" not in doc["proves"] and
          "units_programmed_twice" in doc["cannot_prove"], str(doc and doc["ecc"]))
    check("ecc.units", doc and sum(r["units"] for r in doc["ecc"]["regions"]) == S0SZ // 16 and doc["ecc"]["complete"] is True)
    e = bytearray(UNITS)
    e[u(S0 + 0x700000)] = 2
    d = tree(a, fx, "ecc_rest", eccsr=bytes(e))
    rc, doc, _ = run(a, d, "--json")
    check("ecc.rest_only", rc == 0 and doc["verdict"] == "intact" and "ecc_clean" in doc["proves"], str(doc and doc["verdict"]))
    d = tree(a, fx, "ecc_w25", status=ft_sbx.ST_W25)
    rc, doc, _ = run(a, d, "--json")
    check("ecc.w25q128", rc == 0 and doc["ecc"]["supported"] is False and doc["ecc"]["scanned"] is False and
          "weak_cells" in doc["cannot_prove"] and "ecc_clean" not in doc["proves"], str(doc and doc["ecc"]))
    d = tree(a, fx, "ecc_skip")
    rc, doc, _ = run(a, d, "--json", "--no-ecc")
    check("ecc.no_ecc", rc == 2 and doc["verdict"] == "incomplete" and doc["ecc"]["scanned"] is False, str(doc and doc["verdict"]))


def g_slot(a, fx):
    d = tree(a, fx, "slot_erased", slot1=b"\xff" * S1SZ)
    rc, doc, _ = run(a, d, "--json", "--slot", "free")
    check("slot.erased", rc == 1 and doc["verdict"] == "empty", str(doc and doc["verdict"]))
    d = tree(a, fx, "slot_nocmd", cmdline="console=ttyLTQ0,115200\n")
    rc, doc, p = run(a, d, "--json")
    check("slot.running_unknown", rc == 2 and doc is None and "cannot be found" in p.stderr, "rc %d" % rc)
    rc, doc, _ = run(a, d, "--json", "--slot", "0")
    check("slot.by_number_without_cmdline", rc == 0 and doc["slot"] == 0 and doc["running"] is False, "rc %d" % rc)
    d = tree(a, fx, "slot_retired", env={"flash_bad": "image1:3", "image1_is_valid": "0"}, slot1=b"\xff" * S1SZ)
    rc, doc, _ = run(a, d, "--json", "--slot", "1")
    check("slot.flags", rc == 1 and doc["retired"] is True and doc["valid"] is False and doc["committed"] is False, str(doc)[:200])
    # W950: the image0 / image1 boundary moved to 9 MiB (`omng flash_map layout`): the slots where U-Boot's table puts them
    mp9 = ft_sbx.CMD0.replace("7424k(linux),8192k(image1)", "8448k(linux),7168k(image1)")
    mtd9 = ft_sbx.MTD_IMAGE0[:2] + [(2, "linux", S0, 0x840000), (3, "kernel", S0, 0x1f0000), (4, "rootfs", 0x2B0000, 0x650000),
                                    (5, "rootfs_data", 0x750000, 0x1b0000), (6, "image1", 0x900000, 0x700000)]
    d = tree(a, fx, "slot_moved", mtd=mtd9, cmdline=mp9, slot1=b"\xff" * S1SZ)
    f = open(os.path.join(d, "flash.img"), "rb").read()
    open(os.path.join(d, "dev/mtd2"), "wb").write(f[S0:0x900000])
    open(os.path.join(d, "dev/mtd6"), "wb").write(f[0x900000:0x1000000])
    rc, doc, p = run(a, d, "--json", "--slot", "free")
    check("slot.moved_free", doc is not None and doc["slot"] == 1 and doc["mtd"] == 6 and doc["verdict"] == "empty", "rc %d %s %s" % (rc, doc and str(doc)[:200], p.stderr[-200:]))
    rc, doc, p = run(a, d, "--json")
    check("slot.moved_running", rc == 0 and doc["slot"] == 0 and doc["mtd"] == 2 and doc["verdict"] == "intact", "rc %d %s" % (rc, p.stderr[-200:]))
    # W950: the single-slot layout: the running slot is image0 (the whole flash after the env); there is no free slot
    mps = ft_sbx.CMD0.replace("7424k(linux),8192k(image1)", "15616k(linux)")
    mtds = ft_sbx.MTD_IMAGE0[:2] + [(2, "linux", S0, 0xF40000), (3, "kernel", S0, 0x1f0000), (4, "rootfs", 0x2B0000, 0xD50000),
                                    (5, "rootfs_data", 0x750000, 0x8b0000)]
    d = tree(a, fx, "slot_single", mtd=mtds, cmdline=mps, slot1=b"\xff" * S1SZ)
    f = open(os.path.join(d, "flash.img"), "rb").read()
    open(os.path.join(d, "dev/mtd2"), "wb").write(f[S0:0x1000000])
    os.unlink(os.path.join(d, "dev/mtd6"))
    rc, doc, p = run(a, d, "--json")
    check("slot.single_running", rc == 0 and doc["slot"] == 0 and doc["mtd"] == 2 and doc["running"] is True and doc["verdict"] == "intact",
          "rc %d %s" % (rc, p.stderr[-200:]))
    rc, doc, p = run(a, d, "--json", "--slot", "free")
    check("slot.single_free", rc == 2 and doc is None and "cannot be found" in p.stderr, "rc %d %s" % (rc, p.stderr[-200:]))
    rc, doc, p = run(a, d, "--json", "--slot", "1")
    check("slot.single_1", rc == 2 and doc is None, "rc %d" % rc)


def g_misc(a, fx):
    d = tree(a, fx, "misc")
    rc, doc, _ = run(a, d, "--json", "--timeout-ms", "1")
    check("misc.deadline", rc == 2 and doc["verdict"] == "incomplete", "rc %d %s" % (rc, doc and doc["verdict"]))
    rc, doc, p = run(a, d, "--json", "--compare", fx["bin"], strace=True)
    bad, opens = [], 0
    for line in p.stderr.splitlines():
        m = re.search(r"\b(write|pwrite64|ioctl|unlinkat|unlink|renameat2?|ftruncate|mkdir)\((\d+|\")", line)
        if m and not (m.group(1) == "write" and m.group(2) == "1") and not (m.group(1) == "mkdir"):
            bad.append(line.strip())
        m = re.search(r'\bopen(?:at)?\((?:[^,"]*,)?"([^"]+)",(\S+)', line)
        if m:
            opens += m.group(1).endswith("dev/mtd2")
            if ("O_WRONLY" in m.group(2) or "O_RDWR" in m.group(2)) and not m.group(1).endswith(".lock"):
                bad.append(line.strip())
    check("misc.strace_sees", opens >= 1, "the probe saw no open of the slot: it is not measuring")
    check("misc.read_only", rc == 0 and not bad, "; ".join(bad[:4]))
    if a.omng:
        env = dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))
        p = subprocess.run([a.qemu, a.omng, "slot_verify", "--bogus"], capture_output=True, text=True, env=env)
        check("misc.usage", p.returncode == 2 and "usage: slot_verify" in p.stderr)


CANARY = "ZZSVCANARY8402"


def json_only(a):
    """the running slot checked against its image (a canary planted in the env's credentials: never echoed)"""
    out = os.path.join(a.status_json, "slot_verify")
    os.makedirs(out, exist_ok=True)
    a.stock2 = None
    fx = fixtures(a, a.work)
    d = tree(a, fx, "json", env={"goi_config": CANARY + "calib", "nSerial": CANARY, "nPassword": CANARY + "pw"})
    rc, doc, p = run(a, d, "--json", "--compare", fx["bin"])
    ok = rc == 0 and doc is not None
    if ok:
        open(os.path.join(out, "slot_verify.json"), "w").write(p.stdout)
        open(os.path.join(out, "slot_verify.canaries"), "w").write(CANARY + "\n")
    print("%s slot_verify status-json fixture (rc %d)" % ("PASS" if ok else "FAIL", rc))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sbx", required=True)
    ap.add_argument("--omng")
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--stock2")
    ap.add_argument("--ours", required=True)
    ap.add_argument("--hostbin")
    ap.add_argument("--work", required=True)
    ap.add_argument("--only")
    ap.add_argument("--json-only", action="store_true")
    ap.add_argument("--status-json")
    a = ap.parse_args()
    if not os.path.isfile(a.sbx) or not shutil.which(a.qemu):
        broken("%s or %s missing" % (a.sbx, a.qemu))
    os.makedirs(a.work, exist_ok=True)
    if a.json_only:
        return json_only(a)
    fx = fixtures(a, a.work)
    groups = [("ours", g_ours), ("stock2", g_stock2), ("flip", g_flip), ("ecc", g_ecc), ("slot", g_slot), ("misc", g_misc)]
    only = set(a.only.split(",")) if a.only else None
    for name, fn in groups:
        if not only or name in only:
            fn(a, fx)
    print("sv_test: %d checks, %d failed" % (results["n"], results["fail"]))
    return 1 if results["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
