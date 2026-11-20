#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""uenv_fault.py — REVIEW_RT_ENV F1 regression: does any crash point or I/O failure of uenv_setvars leave this
unit's U-Boot 2011.12 and fw_env/uenv selecting DIFFERENT env copies, or report a result that is not what they
select?

Drives build/mips/uenv_fault (tests/uenv_fault.c: uenv.c compiled with -include tests/uenv_inject.h) under
qemu-mips-static on SYNTHETIC 512 KiB mtd1 images (fake values only — never unit data, DECISIONS D12(4)).
For every start state it runs:
  · W487's six named cases (read-back flip / obsolete-write failure / death before the obsolete write, from flags
    (0,1) and (1,0)) — each must AGREE;
  · an exhaustive sweep: death before EVERY op, failure of EVERY op, a flipped read at EVERY pread, failure of
    every PAIR of ops (the second one inside the recovery path), and every read failing from each op on (the
    recovery path cannot re-read the media and must invalidate the new copy);
  · the same on an image whose NEW CRC is forged to 0xFFFFFFFF (the p = 2^-32 corner that takes the
    obsolete-first order), and on the INCREMENTAL scheme (plain files; fw_env's rule only);
  · the same with `omng unit_env restore`'s transaction shape (W841: several sets, a delete, a new variable — the expected
    NEW area from an independent model of uenv_set), from flags (0,1) and (1,0);
  · the same with `omng unit_env reset`'s phase-B transaction shape (W844: 12 variables — the serial set, a ~900-character A2
    image replaced, eight deletes, the LCT default, the marker to its second stage), from flags (0,1) and (1,0);
  · W1036 (the R2 review): a POWER LOSS INSIDE every write op (torn K,F: its first byte, its first half, all but its last byte
    reached the media — a NOR program's byte at the cut half programmed; an erase fill stopped after the prefix) — what a power
    cut or a kill during one write leaves (a SIGKILL, e.g. config_onu's 30-s bound on `sfp_i2c -s`, is `die`: between calls);
  · the same with `omng unit_env rebuild`'s write (W846: uenv_setimage, forced — the variables kept, the stale bytes behind the
    terminator cleared; and the rotation's second write, the same area into an ERASED target), from flags (0,1) and (1,0).
Checks after each run (file re-read in Python, both selection rules re-implemented here from their sources):
  1. some copy is selected; BOOLEAN: fw_env's rule == U-Boot 2011.12's rule (AGREE)
  2. the selected copy's data is EXACTLY the old or the new image data
  3. died -> either; rc 0 -> NEW and written=1; rc != 0 -> OLD and written=0
  4. the old copy changed at most in its flag byte; no byte outside the two copies changed
  5. W1036: the selected copy holds goi_config (the unit's calibration: one valid copy with it ALWAYS remains)
usage: uenv_fault.py <uenv_fault binary> <work dir: name starts with uenv_fault, created and DELETED> [--qemu Q] [--quick]
exit 0 = every check held; 1 = a check failed (printed); 2 = BROKEN PROBE (the harness did not run as expected)."""
import os, shutil, subprocess, sys, zlib

ENV = 0x10000
C1 = 0x40000
IMG = 0x80000
DLEN = ENV - 5


def fake_vars():
    goi = "begin-base64 644 goi_config@" + "QUFB" * 300 + "@====@"      # FAKE: structure only
    return [("bootdelay", "3"), ("committed_image", "1"), ("image0_is_valid", "1"), ("image1_is_valid", "1"),
            ("ethaddr", "02:00:00:00:00:01"), ("ipaddr", "192.168.1.10"), ("reboottry", "0"),
            ("goi_config", goi), ("nSerial", "FAKE00000001")]


def data_area(pairs, tail=b"\0\0\0\0"):
    d = b"".join(("%s=%s" % kv).encode() + b"\0" for kv in pairs) + b"\0"
    d = d + b"\0" * (DLEN - len(d))
    return d[:-4] + tail


def crc(d):
    return zlib.crc32(d) & 0xffffffff


def forge_tail(pairs_new):
    """4 tail bytes that make crc32(new data area) == 0xFFFFFFFF (CRC32 is affine over GF(2))."""
    base = crc(data_area(pairs_new))
    want = base ^ 0xffffffff
    cols = []
    for bit in range(32):
        t = bytearray(4)
        t[bit // 8] ^= 1 << (bit % 8)
        cols.append(crc(data_area(pairs_new, bytes(t))) ^ base)
    # solve sum(x_b * cols[b]) = want by Gaussian elimination
    rows = [(cols[b], 1 << b) for b in range(32)]
    basis = {}
    for v, m in rows:
        for hb in range(31, -1, -1):
            if not (v >> hb) & 1:
                continue
            if hb in basis:
                v ^= basis[hb][0]; m ^= basis[hb][1]
            else:
                basis[hb] = (v, m); break
    x, v = 0, want
    for hb in range(31, -1, -1):
        if (v >> hb) & 1:
            if hb not in basis:
                raise SystemExit("BROKEN PROBE: CRC forging failed")
            v ^= basis[hb][0]; x ^= basis[hb][1]
    t = bytes((x >> (8 * i)) & 0xff for i in range(4))
    assert crc(data_area(pairs_new, t)) == 0xffffffff
    return t


def make_image(f0, f1, collision=False):
    old = fake_vars()
    new = old + [("rt_probe", "NEW")]
    tail = forge_tail(new) if collision else b"\x5a\x5a\0\0"
    dold, dnew = data_area(old, tail), data_area(new, tail)
    img = bytearray(b"\xff" * IMG)
    for off, fl in ((0, f0), (C1, f1)):
        img[off:off + ENV] = crc(dold).to_bytes(4, "big") + bytes([fl]) + dold
    return bytes(img), dold, dnew


# W841 (TASKS #639): `omng unit_env restore`'s transaction shape — sets, a delete, a new variable, the probe — and an exact model
# of lib/uenv/uenv.c uenv_set on the data area (delete = the tail through the terminator moved down, the bytes behind it left
# as they were; append at the terminator), so the expected NEW area is computed independently of the C code
BATCH = [("ipaddr", "192.168.1.77"), ("netmask", "255.255.0.0"), ("gatewayip", ""), ("asc0", "0"), ("mib_file", "data/x.ini"),
         ("rt_probe", "NEW")]


def _entries(d):
    out, i = [], 0
    while i < len(d) and d[i] != 0:
        z = d.find(b"\0", i)
        if z < 0:
            break
        out.append((i, z))
        i = z + 1
    return out


def _used(d):
    es = _entries(d)
    if not es:
        return 0 if d[0] == 0 else -1
    pos = es[-1][1] + 1
    return pos if pos < len(d) and d[pos] == 0 else -1


def uenv_set_model(d, name, value):
    ent = old = None
    for s0, z in _entries(d):
        e = bytes(d[s0:z])
        if e.startswith(name.encode() + b"="):
            ent, old = (s0, z), e[len(name) + 1:]
            break
    if ent is None and not value:
        return
    if ent and value and old == value.encode():
        return
    used = _used(d)
    if ent:
        s0, z = ent
        src = z + 1
        tail = used + 1 - src
        if tail <= 1:
            d[s0] = 0
            if s0 + 1 < len(d):
                d[s0 + 1] = 0
        else:
            d[s0:s0 + tail] = d[src:src + tail]
    if value:
        u = max(_used(d), 0)
        w = name.encode() + b"=" + value.encode() + b"\0\0"
        d[u:u + len(w)] = w


# W844 (TASKS #637): `omng unit_env reset`'s phase-B transaction (tests/uenv_fault.c "reset" has the same values)
A2_OLD = "begin-base64 644 sfp_a2_info @" + "QUFB" * 225 + "@====@"
A2_NEW = "begin-base64 644 sfp_a2_info @" + "QkJC" * 225 + "@====@"
BATCH_RESET = [("nSerial", "FAKE00000002"), ("sfp_a2_info", A2_NEW), ("nPassword", ""), ("omci_loid", ""), ("ipaddr", "192.168.1.1"),
               ("netmask", "255.255.255.0"), ("gatewayip", ""), ("nOntVersion", ""), ("mib_file", ""), ("reboottry", ""),
               ("swlog_0", ""), ("pp_reset", "1:2")]


def make_reset_image(f0, f1):
    old = fake_vars() + [("gatewayip", "192.168.1.254"), ("asc0", "1"), ("nPassword", "0x41 0x41 0x41"), ("omci_loid", "FAKELOID"),
                         ("nOntVersion", "FAKEVER"), ("mib_file", "data/x.ini"), ("sfp_a2_info", A2_OLD), ("swlog_0", "x" * 40),
                         ("pp_reset", "1")]
    tail = b"\x5a\x5a\0\0"
    dold = data_area(old, tail)
    dn = bytearray(dold)
    for k, v in BATCH_RESET:
        uenv_set_model(dn, k, v)
    dnew = bytes(dn)
    img = bytearray(b"\xff" * IMG)
    for off, fl in ((0, f0), (C1, f1)):
        img[off:off + ENV] = crc(dold).to_bytes(4, "big") + bytes([fl]) + dold
    return bytes(img), dold, dnew


def make_batch_image(f0, f1):
    old = fake_vars() + [("gatewayip", "192.168.1.254"), ("asc0", "1")]
    tail = b"\x5a\x5a\0\0"
    dold = data_area(old, tail)
    dn = bytearray(dold)
    for k, v in BATCH:
        uenv_set_model(dn, k, v)
    dnew = bytes(dn)
    img = bytearray(b"\xff" * IMG)
    for off, fl in ((0, f0), (C1, f1)):
        img[off:off + ENV] = crc(dold).to_bytes(4, "big") + bytes([fl]) + dold
    return bytes(img), dold, dnew


# W846 (TASKS #638): `omng unit_env rebuild`'s write — uenv_setimage(force) of the current copy's variables, the bytes behind the
# terminator cleared. "rebuild": both copies hold the variables + stale bytes (what every unit dump shows); "rebuild_same": the
# rotation's second write — the current copy already clean, the target copy ERASED, the same area written again (NEW == OLD: the
# harness tells them apart by WHICH copy the readers boot)
def make_rebuild_image(f0, f1, same=False):
    pairs = fake_vars() + [("gatewayip", "192.168.1.254")]
    clean = b"".join(("%s=%s" % kv).encode() + b"\0" for kv in pairs) + b"\0"
    dnew = clean + b"\0" * (DLEN - len(clean))
    stale = clean + b"rebootcause=3\0xyz"
    dold = dnew if same else stale + b"\0" * (DLEN - len(stale))
    img = bytearray(b"\xff" * IMG)
    for off, fl in ((0, f0), (C1, f1)):
        img[off:off + ENV] = crc(dold).to_bytes(4, "big") + bytes([fl]) + dold
    if same:                                   # the target (the copy not booted) erased by the test that just ran
        tgt = 0 if (f0, f1) == (0, 1) else 1
        img[tgt * C1:tgt * C1 + ENV] = b"\xff" * ENV
    return bytes(img), dold, dnew


def copy_state(b, off):
    im = b[off:off + ENV]
    return crc(im[5:]) == int.from_bytes(im[:4], "big"), im[4], im[5:]


def fwenv_bool(s):
    (c0, f0, _), (c1, f1, _) = s
    if c0 and not c1: return 0
    if c1 and not c0: return 1
    if not c0 and not c1: return None
    if f0 == 1 and f1 == 0: return 0
    if f0 == 0 and f1 == 1: return 1
    if f0 == f1: return 0
    if f0 == 0xff: return 0
    if f1 == 0xff: return 1
    return 0


def uboot2011(s):                      # spare mtd0 env_relocate_spec 0xf834-0xf894 (REVIEW_RT_ENV F1)
    (c0, f0, _), (c1, f1, _) = s
    if not c0 and not c1: return None
    if c0 and not c1: return 0
    if c1 and not c0: return 1
    return 0 if (f0 == 1 and f1 == 0) else 1


def fwenv_inc(s):
    (c0, f0, _), (c1, f1, _) = s
    if c0 and not c1: return 0
    if c1 and not c0: return 1
    if not c0 and not c1: return None
    if f0 == 255 and f1 == 0: return 1
    if (f1 == 255 and f0 == 0) or f0 >= f1: return 0
    return 1


class Harness:
    def __init__(self, binary, work, qemu):
        self.bin, self.work, self.qemu = os.path.abspath(binary), work, qemu
        self.fails, self.runs = [], 0
        self.batch = False                     # False | "batch" (W841's restore shape) | "reset" (W844's)
        os.makedirs(work, exist_ok=True)
        with open(os.path.join(work, "fw_env.config"), "w") as f:
            f.write("t.bin 0x0 0x10000 0x10000\nt.bin 0x40000 0x10000 0x10000\n")

    def run(self, img, mode, arg="", scheme="bool"):
        p = os.path.join(self.work, "t.bin")
        with open(p, "wb") as f:
            f.write(img)
        cmd = [self.qemu, self.bin, "fw_env.config", mode] + ([arg] if arg else [""]) + [scheme] + ([self.batch] if self.batch else [])
        r = subprocess.run(cmd, cwd=self.work, capture_output=True, text=True, timeout=60)
        self.runs += 1
        with open(p, "rb") as f:
            after = f.read()
        out = {}
        for tok in r.stdout.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                out[k] = v
        return r.returncode, out, after, r.stdout + r.stderr

    def check(self, label, img, dold, dnew, cur, rc, out, after, scheme, text):
        def bad(msg):
            self.fails.append("%s: %s  [%s]" % (label, msg, text.strip().replace("\n", " | ")))
        if rc not in (0, 99) or (rc == 0 and "rc" not in out):
            return bad("harness did not run (exit %d)" % rc)
        s = (copy_state(after, 0), copy_state(after, C1))
        a = fwenv_bool(s) if scheme == "bool" else fwenv_inc(s)
        if a is None:
            return bad("no valid copy left")
        if scheme == "bool":
            b = uboot2011(s)
            if a != b:
                return bad("DISAGREE: fw_env -> copy %d, U-Boot 2011.12 -> copy %d (flags %d,%d crc %s,%s)" %
                           (a, b, s[0][1], s[1][1], s[0][0], s[1][0]))
        data = s[a][2]
        if dold == dnew:                       # the same area rewritten: NEW = the target copy (the one not booted before)
            gen = ("NEW" if a != cur else "OLD") if data == dnew else None
        else:
            gen = "NEW" if data == dnew else "OLD" if data == dold else None
        if gen is None:
            return bad("selected copy %d holds neither the old nor the new data" % a)
        if b"\0goi_config=begin-base64 644 goi_config@" not in b"\0" + data:
            return bad("the selected copy %d holds no goi_config" % a)
        old_off = cur * C1
        o0, o1 = img[old_off:old_off + ENV], after[old_off:old_off + ENV]
        if o0[:4] != o1[:4] or o0[5:] != o1[5:]:
            return bad("the old copy changed outside its flag byte")
        if img[ENV:C1] != after[ENV:C1] or img[C1 + ENV:] != after[C1 + ENV:]:
            return bad("a byte outside the two copies changed")
        if rc == 99:
            return gen
        r, w = int(out["rc"]), int(out["written"])
        if r == 0 and (gen != "NEW" or w != 1):
            return bad("rc 0 but readers select %s (written=%d)" % (gen, w))
        if r != 0 and (gen != "OLD" or w != 0):
            return bad("rc %d but readers select %s (written=%d)" % (r, gen, w))
        return gen

    def one(self, label, img, dold, dnew, cur, mode, arg="", scheme="bool"):
        rc, out, after, text = self.run(img, mode, arg, scheme)
        g = self.check(label, img, dold, dnew, cur, rc, out, after, scheme, text)
        return rc, out, g


def config_and_swap_tests(h):
    """W487 F6 (overlapping copies, also through a symlink or a hard link: readable, never written — W494) and F5 (the path swapped between the
    check and the write, to another regular file and to a character device)."""
    w = h.work
    img, _, _ = make_image(0, 1)
    def fresh():
        for n in ("t.bin", "t.alias", "t.hard", "t.keep", "t.decoy", "t.swap"):
            if os.path.lexists(os.path.join(w, n)):
                os.unlink(os.path.join(w, n))
        with open(os.path.join(w, "t.bin"), "wb") as f:
            f.write(img)
    def prog(cfg_text, mode, arg=""):
        with open(os.path.join(w, "x.config"), "w") as f:
            f.write(cfg_text)
        r = subprocess.run([h.qemu, h.bin, "x.config", mode, arg, "bool"], cwd=w, capture_output=True, text=True, timeout=60)
        h.runs += 1
        return r.returncode, r.stdout.strip()
    def expect(label, got, want):
        ok = want in got[1]
        print("  %-62s %-28s %s" % (label, got[1][:28], "ok" if ok else "FAIL"))
        if not ok:
            h.fails.append("%s: got '%s' (exit %d), want '%s'" % (label, got[1], got[0], want))
    L = "%s 0x%x 0x10000 0x10000\n"
    print("W487 F6 (overlapping copies) and F5 (path swapped before the write):")
    fresh(); os.symlink("t.bin", os.path.join(w, "t.alias")); os.link(os.path.join(w, "t.bin"), os.path.join(w, "t.hard"))
    # overlapping copies: READ like fw_printenv (open rc 0), never WRITTEN (setvars -22, image byte-identical)
    for label, second in (("both copies at 0x0 of t.bin", "t.bin"), ("t.bin 0x0 + symlink to t.bin 0x0", "t.alias"),
                          ("t.bin 0x0 + hard link to t.bin 0x0", "t.hard")):
        c = L % ("t.bin", 0) + L % (second, 0)
        expect("F6 read:  " + label, prog(c, "open"), "open rc=0")
        expect("F6 write: " + label, prog(c, "none"), "rc=-22 written=0")
        with open(os.path.join(w, "t.bin"), "rb") as f:
            if f.read() != img:
                h.fails.append("F6: %s: the image was written" % label)
                print("  FAIL F6 %s: the image was written" % label)
    expect("F6 t.bin 0x0 + symlink to t.bin 0x40000 (disjoint)", prog(L % ("t.bin", 0) + L % ("t.alias", 0x40000), "none"), "rc=0 written=1")
    cfg = L % ("t.bin", 0) + L % ("t.bin", 0x40000)
    fresh(); os.link(os.path.join(w, "t.bin"), os.path.join(w, "t.keep"))
    with open(os.path.join(w, "t.decoy"), "wb") as f:
        f.write(img)
    os.symlink("t.decoy", os.path.join(w, "t.swap"))
    got = prog(cfg, "swap", "t.swap")
    expect("F5 t.bin -> symlink to another regular file", got, "rc=-151 written=0")
    for n in ("t.decoy", "t.keep"):
        with open(os.path.join(w, n), "rb") as f:
            if f.read() != img:
                h.fails.append("F5: %s was written" % n)
                print("  FAIL %s was written" % n)
    fresh(); os.link(os.path.join(w, "t.bin"), os.path.join(w, "t.keep"))
    os.symlink("/dev/null", os.path.join(w, "t.swap"))
    got = prog(cfg, "swap", "t.swap")
    expect("F5 t.bin -> symlink to a char device (/dev/null), no ALLOW", got, "rc=-1 written=0")
    with open(os.path.join(w, "t.keep"), "rb") as f:
        if f.read() != img:
            h.fails.append("F5: the original image was written")
    fresh()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    qemu = "qemu-mips-static"
    if "--qemu" in sys.argv:
        qemu = sys.argv[sys.argv.index("--qemu") + 1]
        args.remove(qemu)
    quick = "--quick" in sys.argv
    if len(args) != 2:
        print(__doc__)
        return 2
    if not os.path.basename(os.path.normpath(args[1])).startswith("uenv_fault"):
        print("uenv_fault: refusing work dir %s (its name must start with uenv_fault: it is deleted afterwards)" % args[1])
        return 2
    h = Harness(args[0], args[1], qemu)
    try:
        return run_all(h, quick)
    finally:
        shutil.rmtree(args[1], ignore_errors=True)


def run_all(h, quick):
    # ---- W487's six cases, as a table
    print("W487 F1 cases (after the fix every row must AGREE):")
    for f0, f1 in ((0, 1), (1, 0)):
        img, dold, dnew = make_image(f0, f1)
        cur = 1 if (f0, f1) == (0, 1) else 0
        for mode in ("none", "readback", "obsolete", "die-obsolete"):
            n = len(h.fails)
            rc, out, g = h.one("start (%d,%d) %s" % (f0, f1, mode), img, dold, dnew, cur, mode)
            verdict = "AGREE" if len(h.fails) == n else "FAIL: " + h.fails[-1].split(": ", 1)[1].split("  [")[0]
            print("  start (%d,%d) %-12s exit=%-3d rc=%-4s written=%-2s readers -> %-4s %s" % (
                f0, f1, mode, rc, out.get("rc", "-"), out.get("written", "-"), g or "-", verdict))
    # ---- exhaustive sweep
    starts = [("bool", 0, 1, False), ("bool", 1, 0, False), ("bool", 0, 1, True), ("bool", 1, 0, True),
              ("inc", 4, 5, False), ("bool", 0, 1, "batch"), ("bool", 1, 0, "batch"), ("bool", 0, 1, "reset"),
              ("bool", 1, 0, "reset"), ("bool", 0, 1, "rebuild"), ("bool", 1, 0, "rebuild"), ("bool", 0, 1, "rebuild_same"),
              ("bool", 1, 0, "rebuild_same")]
    if quick:
        starts = starts[:2] + starts[5:]
    for scheme, f0, f1, coll in starts:
        h.batch = coll if coll in ("batch", "reset") else "rebuild" if coll in ("rebuild", "rebuild_same") else False
        img, dold, dnew = (make_batch_image(f0, f1) if h.batch == "batch" else make_reset_image(f0, f1) if h.batch == "reset"
                           else make_rebuild_image(f0, f1, coll == "rebuild_same") if h.batch == "rebuild"
                           else make_image(f0, f1, coll))
        cur = (1 if (f0, f1) == (0, 1) else 0) if scheme == "bool" else (1 if f1 > f0 else 0)
        tag = "%s (%d,%d)%s" % (scheme, f0, f1, " restore batch" if h.batch == "batch" else " reset batch" if h.batch == "reset"
                                else " rebuild (same area, target erased)" if coll == "rebuild_same"
                                else " rebuild" if h.batch == "rebuild" else " crc=0xFFFFFFFF" if coll is True else "")
        n0 = len(h.fails)
        rc, out, g = h.one(tag + " clean", img, dold, dnew, cur, "count", "", scheme)
        kinds = out.get("kinds", "")
        nops = int(out.get("ops", "0"))
        if rc == 0 and out.get("rc") == "0" and nops == 0:
            # the harness ran and the write path did nothing at all: the code under test failed to write (W846: a forced
            # uenv_setimage of an unchanged area must still write), not a broken probe
            print("%-30s FAIL on the CLEAN run: nothing was written (%s)" % (tag, out))
            h.fails.append("%s: clean run wrote nothing (%s)" % (tag, out))
            continue
        if rc != 0 or "rc" not in out or nops < 1 or len(kinds) != nops:
            print("BROKEN PROBE: the harness did not run for %s: exit %d out %s" % (tag, rc, out))
            return 2
        if len(h.fails) > n0 or out.get("rc") != "0" or g != "NEW":
            print("%-30s FAIL on the CLEAN run (no fault injected): %s" % (tag, h.fails[-1] if len(h.fails) > n0 else out))
            if len(h.fails) == n0:
                h.fails.append("%s: clean run did not commit (%s)" % (tag, out))
            continue
        before = h.runs
        for k in range(1, nops + 2):
            h.one("%s die before op %d" % (tag, k), img, dold, dnew, cur, "die", str(k), scheme)
        for k in range(1, nops + 1):
            if kinds[k - 1] in "wWP":                  # W1036: a power loss INSIDE the write
                for frac in (1, 2, 3):
                    h.one("%s torn op %d (%s) part %d" % (tag, k, kinds[k - 1], frac), img, dold, dnew, cur, "torn",
                          "%d,%d" % (k, frac), scheme)
            rc, out, g = h.one("%s fail op %d (%s)" % (tag, k, kinds[k - 1]), img, dold, dnew, cur, "fail", str(k), scheme)
            if kinds[k - 1] == "p":
                h.one("%s flip read %d" % (tag, k), img, dold, dnew, cur, "flip", str(k), scheme)
            h.one("%s every read from op %d fails" % (tag, k), img, dold, dnew, cur, "failreads", str(k), scheme)
            nk = int(out.get("ops", "0"))
            if not quick:
                for m in range(k + 1, nk + 1):
                    h.one("%s fail ops %d,%d" % (tag, k, m), img, dold, dnew, cur, "fail", "%d,%d" % (k, m), scheme)
        print("%-30s %2d ops (%s), %4d runs" % (tag, nops, kinds, h.runs - before))
    h.batch = False
    config_and_swap_tests(h)
    if h.fails:
        for f in h.fails[:40]:
            print("FAIL " + f)
        print("uenv_fault: %d of %d runs FAILED" % (len(h.fails), h.runs))
        return 1
    print("uenv_fault: all %d runs AGREE and report what the readers select" % h.runs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
