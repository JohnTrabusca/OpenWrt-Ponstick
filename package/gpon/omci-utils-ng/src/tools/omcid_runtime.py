#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""omcid_runtime.py - put a DYNAMIC MIPS musl program's loader and its NEEDED libraries into a root (TASKS #375, 2026-10-14).

WHY: OUR omcid links OpenWrt's libuci / libubus / libubox since the libuci / libubus step (DECISIONS D32(b)), so every place
that RAN it as a static ELF — the exec-diff chroot (tools/omcid_exec_diff/omcid_exec_diff.py Root), the crash fail-fast
test (src/omcid/hooktest/crash_inproc.py), the fuzz sessions (tools/omcid_fuzz/xsession.py, through Root) — now needs
/lib/ld-musl-mips-sf.so.1 and the libraries inside its root. This copies them from the build's own toolchain and target
staging dir (the same files the program was linked against; the image installs the same packages' builds).

    omcid_runtime.py --elf ELF --toolchain DIR --staging DIR --out ROOT [--libdir /usr/lib/omcid-musl]
    omcid_runtime.py --selftest

  --libdir   where the libraries go inside ROOT (default /lib). Any other directory is written to ROOT/etc/ld-musl-mips-sf.path
             (musl's search-path file) — the exec-diff chroot uses one because stock2's uClibc /lib/libgcc_s.so.1 sits at the
             name musl's libraries NEED.
LIBRARY: install(root, elf, toolchain, staging, libdir="/lib") -> [the files copied, as ROOT-relative paths].
EXIT: 0 copied; 1 a NEEDED library (or the loader) not found in the search dirs; 2 usage / not a 32-bit big-endian ELF.
LIMITATIONS: DT_NEEDED only (no dlopen'd modules, no DT_RPATH/RUNPATH honoured: the search dirs are the toolchain's lib/
and the staging dir's usr/lib + lib); "libc.so" is the loader itself (musl answers it), never copied; a static ELF (no
PT_INTERP) copies nothing and returns [].
"""
import argparse, os, shutil, struct, sys, tempfile

PATH_FILE = "etc/ld-musl-mips-sf.path"


class NotElf(Exception):
    pass


def _elf(path):
    d = open(path, "rb").read()
    if d[:4] != b"\x7fELF" or d[4] != 1 or d[5] != 2:
        raise NotElf("%s: not a 32-bit big-endian ELF" % path)
    phoff, = struct.unpack_from(">I", d, 28)
    phentsize, phnum = struct.unpack_from(">HH", d, 42)
    phs = [struct.unpack_from(">IIIIIIII", d, phoff + i * phentsize) for i in range(phnum)]
    return d, phs


def interp_and_needed(path):
    """(PT_INTERP or None, [DT_NEEDED names])"""
    d, phs = _elf(path)
    interp, dyn, loads = None, None, []
    for p_type, off, vaddr, _pa, fsz, _msz, _fl, _al in phs:
        if p_type == 3:
            interp = d[off:off + fsz].split(b"\0")[0].decode()
        elif p_type == 2:
            dyn = (off, fsz)
        elif p_type == 1:
            loads.append((vaddr, off, fsz))
    if not dyn:
        return interp, []

    def v2o(va):
        for v, o, n in loads:
            if v <= va < v + n:
                return o + va - v
        return None
    ents, strtab = [], None
    for i in range(dyn[1] // 8):
        tag, val = struct.unpack_from(">iI", d, dyn[0] + 8 * i)
        if tag == 0:
            break
        if tag == 5:
            strtab = v2o(val)
        ents.append((tag, val))
    if strtab is None:
        return interp, []
    out = []
    for tag, val in ents:
        if tag == 1:
            o = strtab + val
            out.append(d[o:d.index(b"\0", o)].decode())
    return interp, out


def _find(name, dirs):
    for dd in dirs:
        p = os.path.join(dd, name)
        if os.path.exists(p):
            return os.path.realpath(p)
    return None


def install(root, elf, toolchain, staging, libdir="/lib"):
    interp, needed = interp_and_needed(elf)
    if not interp:
        return []
    dirs = [os.path.join(staging, "usr/lib"), os.path.join(staging, "lib"), os.path.join(toolchain, "lib")]
    copied = []
    src = _find(os.path.basename(interp), [os.path.join(toolchain, "lib")])
    if not src:
        raise FileNotFoundError("loader %s not in %s/lib" % (interp, toolchain))
    dst = os.path.join(root, interp.lstrip("/"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o755)
    copied.append(interp.lstrip("/"))
    seen, todo = set(), list(needed)
    while todo:
        n = todo.pop(0)
        if n in seen or n == "libc.so":
            continue
        seen.add(n)
        src = _find(n, dirs)
        if not src:
            raise FileNotFoundError("NEEDED %s not in %s" % (n, ", ".join(dirs)))
        rel = os.path.join(libdir.strip("/"), n)
        dst = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        copied.append(rel)
        todo.extend(interp_and_needed(src)[1])
    if libdir.strip("/") not in ("lib", "usr/lib"):
        pf = os.path.join(root, PATH_FILE)
        os.makedirs(os.path.dirname(pf), exist_ok=True)
        open(pf, "w").write(libdir + "\n")
        copied.append(PATH_FILE)
    return copied


def selftest():
    """a fake toolchain / staging with hand-built ELFs: a program NEEDing a.so, which NEEDs b.so + libc.so"""
    def mk(path, needed, interp=None):
        strs = b"\0" + b"".join(n.encode() + b"\0" for n in needed)
        offs, o = [], 1
        for n in needed:
            offs.append(o)
            o += len(n) + 1
        dyn = b"".join(struct.pack(">iI", 1, x) for x in offs) + struct.pack(">iI", 5, 0x1000 + 0x200) + struct.pack(">iI", 0, 0)
        interp_b = (interp.encode() + b"\0") if interp else b""
        phs = [(1, 0, 0x1000, 0x1000, 0x400, 0x400, 5, 0x1000), (2, 0x100, 0x1100, 0x1100, len(dyn), len(dyn), 6, 4)]
        if interp:
            phs.append((3, 0x300, 0x1300, 0x1300, len(interp_b), len(interp_b), 4, 1))
        hdr = b"\x7fELF\x01\x02\x01" + b"\0" * 9 + struct.pack(">HHIIIIIHHHHHH", 2, 8, 1, 0, 52, 0, 0, 52, 32, len(phs), 0, 0, 0)
        img = bytearray(0x400)
        img[:len(hdr)] = hdr
        for i, p in enumerate(phs):
            struct.pack_into(">IIIIIIII", img, 52 + 32 * i, *p)
        img[0x100:0x100 + len(dyn)] = dyn
        img[0x200:0x200 + len(strs)] = strs
        img[0x300:0x300 + len(interp_b)] = interp_b
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "wb").write(bytes(img))
    fails = []
    with tempfile.TemporaryDirectory() as t:
        tc, st, prog = os.path.join(t, "tc"), os.path.join(t, "st"), os.path.join(t, "prog")
        mk(os.path.join(tc, "lib/libc.so"), [])
        os.symlink("libc.so", os.path.join(tc, "lib/ld-musl-mips-sf.so.1"))
        mk(os.path.join(st, "usr/lib/a.so.1"), ["b.so.2", "libc.so"])
        mk(os.path.join(st, "usr/lib/b.so.2"), ["libc.so"])
        mk(prog, ["a.so.1", "libc.so"], interp="/lib/ld-musl-mips-sf.so.1")
        got = install(os.path.join(t, "r1"), prog, tc, st)
        if sorted(got) != ["lib/a.so.1", "lib/b.so.2", "lib/ld-musl-mips-sf.so.1"]:
            fails.append("closure into /lib: %r" % got)
        got = install(os.path.join(t, "r2"), prog, tc, st, libdir="/usr/lib/omcid-musl")
        if PATH_FILE not in got or open(os.path.join(t, "r2", PATH_FILE)).read() != "/usr/lib/omcid-musl\n":
            fails.append("libdir path file: %r" % got)
        mk(os.path.join(t, "static"), [])
        if install(os.path.join(t, "r3"), os.path.join(t, "static"), tc, st) != []:
            fails.append("a static ELF copied something")
        mk(os.path.join(t, "bad"), ["missing.so"], interp="/lib/ld-musl-mips-sf.so.1")
        try:
            install(os.path.join(t, "r4"), os.path.join(t, "bad"), tc, st)
            fails.append("a missing NEEDED was not refused")
        except FileNotFoundError:
            pass
        open(os.path.join(t, "txt"), "w").write("not an elf")
        try:
            interp_and_needed(os.path.join(t, "txt"))
            fails.append("a non-ELF was read")
        except NotElf:
            pass
    for f in fails:
        print("omcid_runtime selftest: FAIL " + f)
    print("omcid_runtime selftest: %d of 5 cases right" % (5 - len(fails)))
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--elf")
    ap.add_argument("--toolchain")
    ap.add_argument("--staging")
    ap.add_argument("--out")
    ap.add_argument("--libdir", default="/lib")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.elf and a.toolchain and a.staging and a.out):
        ap.error("--elf, --toolchain, --staging and --out are required")
    try:
        got = install(a.out, a.elf, a.toolchain, a.staging, a.libdir)
    except NotElf as e:
        print("omcid_runtime: %s" % e)
        return 2
    except FileNotFoundError as e:
        print("omcid_runtime: %s" % e)
        return 1
    print("omcid_runtime: %d file(s) into %s: %s" % (len(got), a.out, " ".join(got) or "(static: nothing)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
