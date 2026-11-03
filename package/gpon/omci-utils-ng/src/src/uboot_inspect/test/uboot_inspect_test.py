#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""uboot_inspect_test.py — `omng uboot_inspect` against SYNTHESIZED U-Boot-like partitions (TASKS #531 item 16).

    uboot_inspect_test.py --host <build/host/ui_host> --mips <build/mips/uboot_inspect> --omng <build/mips/omng> --qemu Q
                          --work <dir> [--real <mtd0 dump>]... [--real-env <mtd1 dump>]... [--only host,robust,mips,real]
                          [--fuzz N]
    uboot_inspect_test.py --json-only --mips M --qemu Q --work W --status-json DIR
        the synthetic partition's document (+ canaries) for common/tool.mk's test-status-json

Fixtures are built NOW in --work (no real U-Boot binary is in the repo): a 256 KiB partition of pseudo-random "code" with
the strings a U-Boot carries placed in it (the version banner, the toolchain strings, "Board: …", the "%s, Build: %s"
format + its build name, the prompt, a format string that only LOOKS like a banner), one or more copies of a default
environment (NUL-separated name=value strings ending in an empty string; the second copy preceded by binary bytes with no
NUL, as in the real dumps), canary strings that must NEVER be reported (a lone credential-named name=value string, a free
string), and a 0xFF tail. Ground truth = the builder's own lists and python's hashlib, never the program.
Check groups (every check is named; ui_mutate.py keys on the names):
  host.*     the PURE core (ASan/UBSan): sizes, both digests, banner parse (release/date/time/ident/built, a space-padded
             day), toolchain/board/build/prompt, the default env (entries == the builder's, offset, bytes, count), the
             other copies (same_as_first, trimmed, a DIFFERENT copy listed in full), md5 + sha256 on every length 0..300
  robust.*   erased, all zero, no banner, an unparsable banner, too few entries (not an env), U-Boot's ENVIRONMENT partition
             (redundant / single copy / both CRCs bad: refused, env_partition, no default_env — W858), 512+ entries (cut +
             env_truncated), a non-printable byte inside the env (the block restarts after it), a block with no NUL before
             it, the fuzz (--fuzz runs; the sanitizers abort on any memory error)
  mips.*     the applet under qemu: the same document as the host build on every fixture (cost fields and dev aside),
             read-only by `qemu -strace` (the device opened O_RDONLY, no write but fd 1, no ioctl / rename / unlink / mmap
             shared), usage rc 2, a missing device (open_failed), an empty one (device_empty), > 1 MiB (device_too_big), the
             env partition said on stderr too, --help naming the in-document errors (W858), the
             default device /dev/mtd0, `omng uboot_inspect`
  real_env.* only with --real-env: both units' mtd1 dumps are refused (env_partition, no env in the document; W858)
  real.*     only with --real (the git-ignored device_backup dumps, read in place, never copied): the version string,
             the default-env count and its entries re-parsed here from the bytes at the document's offset, the digests
             against hashlib, the second copy, the build/board/prompt strings; and all --real files give the same document
  schema.*   every document validates against the golden schema (status_check.py, tool uboot_inspect) with the canaries
rc 0 all passed · 1 a check failed · 2 BROKEN PROBE (a tool or an input missing: nothing was measured)
LIMITS: the synthetic images model the layout of the ONE U-Boot measured (2011.12-lantiq-gpon-1.2.24, the same bytes on both
units); a U-Boot that compresses itself (an LZMA payload) shows no strings and reports no_banner / no_default_env — never a
guess. The fuzz proves no crash and a rendered document, not that every corruption is detected.
"""
import argparse, hashlib, json, os, random, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _d in (os.path.join(HERE, "..", "..", "common"),):
    sys.path.insert(0, _d)
import status_check as SC  # noqa: E402

FAILS, PASSES = [], []
COST_KEYS = ("cost_ms", "cpu_ms", "rss_peak_kb", "dev")
CANARIES = ["PWCANARY42", "GOICANARY77"]
# what the real dumps hold (DATA, 2026-10-03, W636: device_backup/mtd0_uboot.bin = the live unit's, spare_mtd0_uboot.bin =
# the spare's; byte-identical, md5 992b31a6…)
REAL_VERSION = "U-Boot 2011.12-lantiq-gpon-1.2.24 (Nov 03 2014 - 22:46:28)"
REAL_ENV_COUNT = 48


def check(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print("ok   %s" % name)
    else:
        FAILS.append(name)
        print("FAIL %s %s" % (name, str(detail)[:600]))
    return cond


def broken(msg):
    print("uboot_inspect_test: BROKEN PROBE: %s" % msg)
    sys.exit(2)


# ------------------------------------------------------------------------------------------------ fixtures
ENV = [("bootcmd", "run flash_flash"), ("bootdelay", "5"), ("baudrate", "115200"), ("loads_echo", ""),
       ("ethaddr", "ac:9a:96:00:00:00"), ("preboot", 'echo;echo Type \\"run flash_nfs\\" to mount;echo'),
       ("select_image", "setenv c_img $committed_image;if test $c_img = 0 ; then exit 0;fi"),
       ("max_kernel_size", "180000"), ("addmtdparts0", "setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env)"),
       ("serial#", "x"), ("asc0", "0")]


def env_block(entries):
    return b"".join(("%s=%s" % kv).encode() + b"\0" for kv in entries) + b"\0"


def code(rng, n):
    """pseudo-random 'machine code': no long printable run, few NULs"""
    return bytes(rng.choice(range(0x80, 0x100)) if i % 3 else rng.choice(range(1, 0x20)) for i in range(n))


def build(spec, size=0x40000, seed=1):
    """spec: a list of pieces (bytes placed after a code gap; ("raw", b) placed with no gap and no NUL in front)"""
    rng = random.Random(seed)
    out = bytearray()
    for p in spec:
        if isinstance(p, tuple) and p[0] == "raw":
            out += p[1]
            continue
        out += code(rng, rng.randrange(40, 400)) + b"\0\0\0\0" + p
    out += code(rng, 64)
    assert len(out) <= size
    return bytes(out) + b"\xff" * (size - len(out))


def strs(*ss):
    return b"".join(s.encode() + b"\0" for s in ss)


STD = [strs("Chip:  FALCON-%s", "U-Boot %s", "Board: %s"),        # formats: never a banner / board
       strs("mips-openwrt-linux-uclibc-gcc (Linaro GCC 4.6-2012.02) 4.6.3 20120201 (prerelease)\n"),
       strs("GNU ld (GNU Binutils) 2.22\n", "version"),
       strs("FALCON => "),
       strs("\n\n%s, Build: %s\n\n") + b"\0\0" + strs("falcon_sfp_linux"),
       strs("serial#", "Board: SFP", ", serial# "),
       strs("        ", "U-Boot 2011.12-lantiq-gpon-1.2.24 (Nov 03 2014 - 22:46:28)"),
       strs("nPassword=" + CANARIES[0], CANARIES[1])]                # canaries: a lone entry, a free string


def fixtures():
    """tag -> (bytes, expectations)"""
    fx = {}
    two = STD[:3] + [env_block(ENV)] + STD[3:] + [("raw", b"\x02\x8d\xef\x02-" + env_block(ENV))]
    fx["std"] = build(two)
    other = ENV[:-1] + [("asc0", "1")]
    fx["diff"] = build(STD + [env_block(ENV), env_block(other)])
    fx["padday"] = build([strs("U-Boot 2016.07 (Nov  3 2016 - 01:02:03) ident X"), env_block(ENV)])
    fx["nobanner"] = build([strs("U-Boot is great", "U-Boot %s"), env_block(ENV)])
    fx["badbanner"] = build([strs("U-Boot 2020.01-rc1"), env_block(ENV)])
    fx["fewenv"] = build(STD[:2] + [env_block(ENV[:3])])
    fx["fourenv"] = build(STD[:2] + [env_block(ENV[:4])])
    big = [("v%04d" % i, "x" * (i % 7)) for i in range(600)]
    fx["bigenv"] = build(STD[:2] + [env_block(big)])
    broke = env_block(ENV[:5])[:-1] + b"bad=x\x01value\0" + env_block(ENV[5:])   # a control byte breaks the block
    fx["broken"] = build(STD[:2] + [broke])
    fx["erased"] = b"\xff" * 0x40000
    fx["zero"] = b"\0" * 0x40000
    fx["small"] = build(STD[:2] + [env_block(ENV)], size=0x10000)
    # W858: U-Boot's ENVIRONMENT partition (mtd1's layout, DATA from both units' dumps: two copies at 0x0 / 0x40000 of
    # [crc32 BE][flag 0 / 1][0x10000 - 5 bytes of name=value strings, zero-filled]), a single-copy one ([crc32 LE][data],
    # 0x4000), and the redundant one with both CRCs spoiled — none of them is U-Boot, none may yield a default_env
    fx["envpart"] = env_part(ENV, 0x10000, 5, ">", spoil=False)
    fx["envpart_single"] = env_part(ENV, 0x4000, 4, "<", spoil=False)
    fx["envpart_badcrc"] = env_part(ENV, 0x10000, 5, ">", spoil=True)
    return fx


def env_part(es, size, hdr, order, spoil, total=0x80000):
    import struct, zlib
    data = env_block(es)
    data += b"\0" * (size - hdr - len(data))
    out = bytearray(b"\xff" * total)
    for k, off in enumerate((0, 0x40000) if hdr == 5 else (0,)):
        crc = 0 if spoil else zlib.crc32(data)
        head = struct.pack(order + "I", crc) + (bytes([k]) if hdr == 5 else b"")
        out[off:off + size] = head + data
    return bytes(out)


def host_doc(a, path):
    p = subprocess.run([a.host, path], capture_output=True, text=True, timeout=120)
    try:
        return json.loads(p.stdout), p
    except ValueError:
        return None, p


def sec(d):
    return (d or {}).get("uboot_inspect", {})


def schema_ok(name, d, canaries=CANARIES):
    errs = SC.validate_doc(d, "uboot_inspect", list(canaries)) if d is not None else ["no document"]
    return check(name, not errs, errs[:4])


def dig(data):
    return {"md5": "md5:" + hashlib.md5(data).hexdigest(), "sha256": "sha256:" + hashlib.sha256(data).hexdigest()}


def used_len(b):
    n = len(b)
    while n and b[n - 1] == 0xFF:
        n -= 1
    return n


def entries(es):
    return [{"name": k, "value": v} for k, v in es]


# ------------------------------------------------------------------------------------------------ host
def g_host(a, fx, paths):
    d, p = host_doc(a, paths["std"])
    s = sec(d)
    b = fx["std"]
    check("host.sizes", s.get("dev_bytes") == len(b) and s.get("used_bytes") == used_len(b) and s.get("read_bytes") == len(b),
          (s.get("dev_bytes"), s.get("used_bytes"), used_len(b)))
    check("host.digest", s.get("digest") == {"used": dig(b[:used_len(b)]), "whole": dig(b)}, s.get("digest"))
    check("host.version", s.get("version") == "U-Boot 2011.12-lantiq-gpon-1.2.24 (Nov 03 2014 - 22:46:28)", s.get("version"))
    bn = s.get("banners") or [{}]
    check("host.banner_parse", len(bn) == 1 and bn[0].get("release") == "2011.12-lantiq-gpon-1.2.24" and
          bn[0].get("date") == "Nov 03 2014" and bn[0].get("time") == "22:46:28" and bn[0].get("ident") == "" and
          bn[0].get("built") == "2014-11-03 22:46:28" and b[bn[0]["offset"]:bn[0]["offset"] + 6] == b"U-Boot", bn)
    check("host.strings", (s.get("compiler"), s.get("linker"), s.get("board"), s.get("build"), s.get("prompt")) ==
          ("mips-openwrt-linux-uclibc-gcc (Linaro GCC 4.6-2012.02) 4.6.3 20120201 (prerelease)", "GNU ld (GNU Binutils) 2.22",
           "SFP", "falcon_sfp_linux", "FALCON => "),
          (s.get("compiler"), s.get("linker"), s.get("board"), s.get("build"), s.get("prompt")))
    de = s.get("default_env") or {}
    blk = env_block(ENV)
    off = b.find(blk)
    check("host.default_env", de.get("entries") == entries(ENV) and de.get("count") == len(ENV) and de.get("offset") == off and
          de.get("bytes") == len(blk) and de.get("trimmed") is False, {k: v for k, v in de.items() if k != "entries"})
    ob = s.get("other_env_blocks") or [{}]
    off2 = b.find(blk, off + 1)
    check("host.second_copy", len(ob) == 1 and ob[0].get("same_as_first") is True and ob[0].get("entries") is None and
          ob[0].get("trimmed") is True and ob[0].get("offset") == off2 and ob[0].get("count") == len(ENV), ob)
    check("host.no_errors", s.get("errors") == [], s.get("errors"))
    text = json.dumps(d)
    check("host.canaries_absent", not any(c in text for c in CANARIES), [c for c in CANARIES if c in text])
    schema_ok("schema.std", d)

    d, _ = host_doc(a, paths["diff"])
    ob = sec(d).get("other_env_blocks") or [{}]
    check("host.different_copy", len(ob) == 1 and ob[0].get("same_as_first") is False and
          ob[0].get("entries") == entries(ENV[:-1] + [("asc0", "1")]) and sec(d).get("default_env", {}).get("entries") == entries(ENV),
          ob)
    schema_ok("schema.diff", d)
    d, _ = host_doc(a, paths["padday"])
    bn = (sec(d).get("banners") or [{}])[0]
    check("host.banner_padded_day", bn.get("date") == "Nov  3 2016" and bn.get("built") == "2016-11-03 01:02:03" and
          bn.get("release") == "2016.07" and bn.get("ident") == " ident X", bn)
    d, _ = host_doc(a, paths["small"])
    s = sec(d)
    check("host.small_partition", s.get("dev_bytes") == 0x10000 and s.get("default_env", {}).get("count") == len(ENV), s.get("dev_bytes"))

    # md5 + sha256 on every length 0..300 (padding edges 55/56/63/64/119/120…); the tail 0xFF bytes are the "unused" part
    rng = random.Random(7)
    bad = []
    for n in range(0, 301):
        data = bytes(rng.randrange(256) for _ in range(n))
        data += b"\xff" * (n % 5)
        pth = os.path.join(a.work, "len.bin")
        open(pth, "wb").write(data)
        d, p = host_doc(a, pth)
        want = {"used": dig(data[:used_len(data)]), "whole": dig(data)}
        if d is None or sec(d).get("digest") != want:
            bad.append((n, p.stderr[-200:] if d is None else sec(d).get("digest")))
    check("host.digest_lengths", not bad, bad[:3])


# ------------------------------------------------------------------------------------------------ robust
def g_robust(a, fx, paths):
    d, _ = host_doc(a, paths["erased"])
    s = sec(d)
    check("robust.erased", s.get("errors") == ["erased"] and s.get("used_bytes") == 0 and s.get("version") is None and
          s.get("default_env") is None and s.get("digest", {}).get("used") == dig(b""), s)
    schema_ok("schema.erased", d)
    d, _ = host_doc(a, paths["zero"])
    s = sec(d)
    check("robust.zero", set(s.get("errors", [])) == {"no_banner", "no_default_env"} and s.get("used_bytes") == 0x40000, s.get("errors"))
    d, _ = host_doc(a, paths["nobanner"])
    check("robust.no_banner", sec(d).get("errors") == ["no_banner"] and sec(d).get("version") is None and
          sec(d).get("default_env", {}).get("count") == len(ENV), sec(d).get("errors"))
    d, _ = host_doc(a, paths["badbanner"])
    bn = (sec(d).get("banners") or [{}])[0]
    check("robust.unparsed_banner", sec(d).get("version") == "U-Boot 2020.01-rc1" and bn.get("release") is None and
          bn.get("built") is None and sec(d).get("errors") == [], bn)
    schema_ok("schema.badbanner", d)
    d, _ = host_doc(a, paths["fewenv"])
    check("robust.too_few_entries", sec(d).get("default_env") is None and "no_default_env" in sec(d).get("errors", []),
          sec(d).get("default_env"))
    d, _ = host_doc(a, paths["fourenv"])
    check("robust.four_entries", (sec(d).get("default_env") or {}).get("entries") == entries(ENV[:4]), sec(d).get("default_env"))
    d, _ = host_doc(a, paths["bigenv"])
    de = sec(d).get("default_env") or {}
    check("robust.env_cut", de.get("count") == 512 and len(de.get("entries", [])) == 512 and
          de["entries"][0] == {"name": "v0000", "value": ""} and "env_truncated" in sec(d).get("errors", []),
          (de.get("count"), sec(d).get("errors")))
    schema_ok("schema.bigenv", d)
    d, _ = host_doc(a, paths["broken"])
    de = sec(d).get("default_env") or {}
    check("robust.control_byte", de.get("entries") == entries(ENV[5:]) and de.get("trimmed") is False, de.get("entries"))
    # W858: given the ENVIRONMENT partition, the saved settings are never reported as U-Boot's default_env
    for tag in ("envpart", "envpart_single"):
        d, _ = host_doc(a, paths[tag])
        s = sec(d)
        check("robust.%s_refused" % tag, s.get("errors") == ["env_partition"] and s.get("default_env") is None and
              s.get("other_env_blocks") == [] and s.get("version") is None and s.get("digest") is not None,
              (s.get("errors"), (s.get("default_env") or {}).get("offset"), len(s.get("other_env_blocks") or [])))
        schema_ok("schema.%s" % tag, d)
    d, _ = host_doc(a, paths["envpart_badcrc"])
    s = sec(d)
    check("robust.envpart_badcrc_refused", "env_partition" in s.get("errors", []) and s.get("default_env") is None and
          s.get("other_env_blocks") == [], (s.get("errors"), (s.get("default_env") or {}).get("offset")))
    for tag in ("std", "diff", "bigenv"):
        p = subprocess.run([a.host, paths[tag], "--fuzz", "0x%x" % (0x9e3779b9 + len(tag)), str(a.fuzz)], capture_output=True,
                           text=True, timeout=1800)
        check("robust.fuzz.%s" % tag, p.returncode == 0 and ("fuzz: %d runs" % a.fuzz) in p.stdout, (p.returncode, p.stdout[-200:],
                                                                                                    p.stderr[-300:]))


# ------------------------------------------------------------------------------------------------ mips
def qenv():
    return dict(os.environ, QEMU_CPU=os.environ.get("QEMU_CPU", "34Kf"))


def mips_doc(a, *args, strace=False, binary=None):
    cmd = [shutil.which(a.qemu)] + (["-strace"] if strace else []) + [binary or a.mips] + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=qenv())
    try:
        return json.loads(p.stdout), p
    except ValueError:
        return None, p


def strip_cost(d):
    s = dict(sec(d))
    for k in COST_KEYS:
        s.pop(k, None)
    return s


def g_mips(a, fx, paths):
    bad = []
    for tag in sorted(paths):
        dm, pm = mips_doc(a, paths[tag])
        dh, _ = host_doc(a, paths[tag])
        if dm is None or pm.returncode != 0 or strip_cost(dm) != strip_cost(dh):
            bad.append((tag, pm.returncode, pm.stderr[-200:]))
        elif not (dm["tool"] == "uboot_inspect" and dm["version"].startswith("omci-utils-ng uboot_inspect") and
                  sec(dm)["dev"] == paths[tag] and sec(dm)["cost_ms"] >= 0 and sec(dm)["rss_peak_kb"] is not None):
            bad.append((tag, "envelope"))
    check("mips.same_doc", not bad, bad)
    d, p = mips_doc(a, paths["std"], strace=True)
    sys_lines = [l for l in p.stderr.splitlines() if re.match(r"^\d+ \w+\(", l)]
    dev_opens = [l for l in sys_lines if re.search(r" open(at)?\(.*%s" % re.escape(paths["std"]), l)]
    writes = [l for l in sys_lines if re.search(r" (write|writev|pwrite64|pwritev)\((\d+)", l) and
              not re.search(r" (write|writev)\(1,", l)]
    forbidden = [l for l in sys_lines if re.search(r" (ioctl|unlink|unlinkat|rename|renameat2?|mkdir|mkdirat|ftruncate64|"
                                                   r"truncate64|fsync|sync|mount|umount2?|chmod|fchmod)\(", l)]
    shared = [l for l in sys_lines if " mmap" in l and "MAP_SHARED" in l]
    opens_rw = [l for l in sys_lines if re.search(r" open(at)?\(", l) and re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)", l)]
    check("mips.readonly", d is not None and len(dev_opens) == 1 and "O_RDONLY" in dev_opens[0] and not writes and
          not forbidden and not shared and not opens_rw and len(sys_lines) > 5,
          {"opens": dev_opens, "writes": writes[:3], "forbidden": forbidden[:3], "shared": shared, "rw": opens_rw,
           "n": len(sys_lines)})
    rcs = []
    for args in (["--bogus"], ["-"], [paths["std"], paths["std"]], ["--json", paths["std"]]):
        p = subprocess.run([shutil.which(a.qemu), a.mips] + args, capture_output=True, text=True, timeout=60, env=qenv())
        rcs.append((args[:1], p.returncode, p.stdout == ""))
    check("mips.usage", all(rc == 2 and empty for _, rc, empty in rcs), rcs)
    d, p = mips_doc(a, os.path.join(a.work, "no-such-device"))
    check("mips.open_failed", p.returncode == 0 and sec(d).get("errors") == ["open_failed"] and sec(d).get("digest") is None and
          sec(d).get("default_env") is None, sec(d))
    schema_ok("schema.open_failed", d)
    empty = os.path.join(a.work, "empty.bin")
    open(empty, "wb").close()
    d, p = mips_doc(a, empty)
    check("mips.device_empty", p.returncode == 0 and sec(d).get("errors") == ["device_empty"], sec(d).get("errors"))
    big = os.path.join(a.work, "big.bin")
    open(big, "wb").write(fx["std"] * 4 + b"\xff")
    d, p = mips_doc(a, big)
    check("mips.device_too_big", p.returncode == 0 and sec(d).get("errors") == ["device_too_big"] and
          sec(d).get("dev_bytes") == 4 * 0x40000 + 1 and sec(d).get("read_bytes") == 0, sec(d))
    d, p = mips_doc(a, paths["envpart"])
    check("mips.envpart_said", p.returncode == 0 and sec(d).get("errors") == ["env_partition"] and
          "environment partition" in p.stderr and paths["envpart"] in p.stderr, (p.returncode, p.stderr[-200:]))
    d, p = mips_doc(a, "--help")
    check("mips.help_says_exit0_doc", p.returncode == 0 and "open_failed" in p.stdout and "env_partition" in p.stdout,
          p.stdout[-300:])
    d, p = mips_doc(a)
    check("mips.default_device", p.returncode == 0 and sec(d).get("dev") == "/dev/mtd0", (p.returncode, sec(d).get("dev")))
    do, p = mips_doc(a, "uboot_inspect", paths["std"], binary=a.omng)
    dh, _ = host_doc(a, paths["std"])
    check("mips.omng_dispatch", p.returncode == 0 and do is not None and strip_cost(do) == strip_cost(dh), p.stderr[-300:])


# ------------------------------------------------------------------------------------------------ real
def g_real_env(a):
    """W858: the real mtd1 dumps (git-ignored, read in place) are refused as env_partition. Only the error list and the
    absence of any env in the document are looked at — the dumps hold the units' credentials and calibration, and nothing
    of their content is printed."""
    ran = 0
    for f in a.real_env:
        if not os.path.isfile(f):
            continue
        ran += 1
        d, p = host_doc(a, f)
        s = sec(d)
        check("real_env.%s.refused" % os.path.basename(f), p.returncode == 0 and s.get("errors") == ["env_partition"] and
              s.get("default_env") is None and s.get("other_env_blocks") == [], s.get("errors"))
    if not ran:
        print("uboot_inspect_test: real_env: no dump present — the env-partition checks did NOT run (not a pass)")


def parse_block(b, off):
    out = []
    while b[off] != 0:
        e = b.index(b"\0", off)
        k, _, v = b[off:e].partition(b"=")
        out.append({"name": k.decode(), "value": v.decode()})
        off = e + 1
    return out


def g_real(a):
    docs = []
    for r in a.real:
        if not os.path.isfile(r):
            print("SKIP real %s: not present (git-ignored dump)" % r)
            continue
        b = open(r, "rb").read()
        d, p = host_doc(a, r)
        dm, pm = mips_doc(a, r)
        s = sec(d)
        tag = os.path.basename(r)
        check("real.%s.version" % tag, s.get("version") == REAL_VERSION, s.get("version"))
        de = s.get("default_env") or {}
        check("real.%s.env_count" % tag, de.get("count") == REAL_ENV_COUNT and
              de.get("entries") == parse_block(b, de.get("offset", 0)), de.get("count"))
        check("real.%s.digest" % tag, s.get("digest") == {"used": dig(b[:used_len(b)]), "whole": dig(b)} and
              s.get("used_bytes") == used_len(b) and s.get("dev_bytes") == len(b), s.get("digest"))
        ob = s.get("other_env_blocks") or []
        check("real.%s.second_copy" % tag, len(ob) == 1 and ob[0].get("same_as_first") is True, ob)
        check("real.%s.strings" % tag, s.get("board") == "SFP" and s.get("build") == "falcon_sfp_linux" and
              s.get("prompt") == "FALCON => " and (s.get("compiler") or "").startswith("mips-openwrt-linux-uclibc-gcc") and
              s.get("errors") == [], {k: s.get(k) for k in ("board", "build", "prompt", "compiler", "errors")})
        check("real.%s.mips_same" % tag, dm is not None and strip_cost(dm) == strip_cost(d), pm.stderr[-200:])
        schema_ok("schema.real.%s" % tag, d, ["NOCANARYINREAL"])
        docs.append(strip_cost(d))
    if len(docs) > 1:
        check("real.identical", all(x == docs[0] for x in docs), "the dumps differ")
    return len(docs)


# ------------------------------------------------------------------------------------------------ main
def write_fixtures(a, fx):
    os.makedirs(a.work, exist_ok=True)
    paths = {}
    for tag, b in fx.items():
        p = os.path.join(a.work, tag + ".bin")
        open(p, "wb").write(b)
        paths[tag] = p
    return paths


def json_only(a):
    fx = {"std": fixtures()["std"]}
    paths = write_fixtures(a, fx)
    d, pm = mips_doc(a, paths["std"])
    if d is None or pm.returncode != 0:
        broken("the applet printed no document: rc %s %s" % (pm.returncode, pm.stderr[-300:]))
    out = os.path.join(a.status_json, "uboot_inspect")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "uboot_inspect.json"), "w").write(pm.stdout)
    open(os.path.join(out, "uboot_inspect.canaries"), "w").write("".join(c + "\n" for c in CANARIES))
    ok = schema_ok("schema.status_json", d) and sec(d).get("default_env", {}).get("entries") == entries(ENV)
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host")
    ap.add_argument("--mips")
    ap.add_argument("--omng")
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--work", required=True)
    ap.add_argument("--real", action="append", default=[])
    ap.add_argument("--real-env", action="append", default=[], help="a U-Boot ENVIRONMENT partition dump (mtd1): refused")
    ap.add_argument("--only", default="", help="comma list of groups: host,robust,mips,real")
    ap.add_argument("--fuzz", type=int, default=400, help="fuzzed runs per fuzzed fixture")
    ap.add_argument("--json-only", action="store_true")
    ap.add_argument("--status-json")
    a = ap.parse_args()
    if a.json_only:
        if not (a.mips and a.status_json and shutil.which(a.qemu)):
            broken("--json-only needs --mips, --status-json and %s" % a.qemu)
        return json_only(a)
    only = set(x for x in a.only.split(",") if x) or {"host", "robust", "mips", "real"}
    need = [("--host", a.host)] + ([("--mips", a.mips), ("--omng", a.omng)] if only & {"mips", "real"} else [])
    for flag, v in need:
        if not v or not os.path.exists(v):
            broken("%s %s missing" % (flag, v))
    if only & {"mips", "real"} and not shutil.which(a.qemu):
        broken("no %s" % a.qemu)
    fx = fixtures()
    paths = write_fixtures(a, fx)
    if "host" in only:
        g_host(a, fx, paths)
    if "robust" in only:
        g_robust(a, fx, paths)
    if "mips" in only:
        g_mips(a, fx, paths)
    if "real" in only and a.real:
        if not g_real(a):
            print("uboot_inspect_test: real: no dump present — the real-partition checks did NOT run (not a pass)")
    if "real" in only and a.real_env:
        g_real_env(a)
    if not PASSES and not FAILS:
        broken("no check ran")
    print("uboot_inspect_test: %d passed, %d failed%s" % (len(PASSES), len(FAILS), (": " + " ".join(FAILS)) if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
