#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""envtest_sbx.py — `omng unit_env envtest | rebuild | calgate` end to end (W846, TASKS #638 design step 7): the RELEASE omng and
the test-only cut build under qemu (binfmt) in a user-namespace chroot per case, on a FILE-backed env partition (/dev/mtd1, 8
blocks of 64 KiB: copy 0 in block 0, copy 1 in block 4, as on both units) named "uboot_env" by a synthetic /proc/mtd, a synthetic
boot id, and the box's /var/run. Synthetic values only (ue_sbx.py's units: invented calibrations, serials, MACs — never a unit's
data, D12). Every EXPECTED state is computed HERE from the env bytes (both readers' rules re-implemented in ue_sbx.env_read /
below), never by the code under test.

  envtest_sbx.py --omng build/mips/omng --cut build/mips/unit_env_cut --root <image rootfs> --status-check src/common/status_check.py \\
                 --work <dir> [--only CASE]

Cases (every name starts with "esbx:"; ue_mutate.py keys on them):
  calgate   the calibration gate: verify before a download refused; download to standard output (the value, exactly) and to a
            file (0600); the gate file holds no value; a mismatching upload (another module's calibration, one byte short or more,
            a changed letter) refused and an earlier proof withdrawn; the downloaded file (also through standard input) verified;
            the proof void on another boot and when the env's calibration changes; clear
  plan      read-only (every byte of the partition, the gate file), the document valid (status_check + canaries), no value in
            it; the rebuild's counts; --go refused without the gate and nothing written
  run       envtest --go (quick) with the gate: every block ok, the unused blocks blank, both copies valid and EQUAL, their
            variables byte for byte the start's, the stale bytes behind the terminator gone; the release omng (the files'
            counter scheme) and the cut build on the NOR flag scheme (canonical flags at the end, both readers agree); --full
            (five patterns per block); rebuild (no pattern, the unused blocks never touched, even one holding data);
            --detach (the progress document, then done)
  refuse    copies that disagree, a duplicate name, a single-copy config, copies on two devices, an unreadable env, a run
            already holding the run lock: rc 1, nothing written
  fault     a stuck bit in an unused block: failed there, the two copies never touched; a stuck bit in the first copy's block:
            failed, the other copy still the one both readers boot with the start's variables; a write landing in another
            block (address alias): caught; a concurrent env writer between two steps: its change kept, the run completes
  cut       a power cut at EVERY step (erase, program, each env write) of envtest quick / rebuild / envtest --full, and each
            erase / program also cut HALF done: at every cut a copy is valid, both readers boot the same one, and EVERY valid
            copy holds exactly the start's variables; then the next run completes to the rebuilt state
exit 0 all PASS · 1 a case FAILED · 2 BROKEN PROBE
"""
import argparse, fcntl, json, os, shutil, stat, struct, subprocess, sys, zlib

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ue_sbx  # noqa: E402
from ue_sbx import Box, unit_env, UNITS, make_goi  # noqa: E402

check = ue_sbx.check
ENVSZ, C1, IMG, ES = 0x10000, 0x40000, 0x80000, 0x10000
STALE = b"rebootcause=3\0xyz"           # what a delete-then-append leaves behind the terminator (W846 §2: 26-55 bytes per dump)
BOOT_A, BOOT_B = "11111111-2222-3333-4444-555555555555", "99999999-8888-7777-6666-555555555555"


def area(pairs, tail=STALE):
    d = b"".join(("%s=%s" % kv).encode("latin1") + b"\0" for kv in pairs) + b"\0"
    d = d + tail
    return d.ljust(ENVSZ - 5, b"\0")


def image(pairs, flags=(1, 0), tail=STALE, second=None, fill=None):
    img = bytearray(b"\xff" * IMG)
    for i, (off, fl) in enumerate(((0, flags[0]), (C1, flags[1]))):
        d = area(second if (second is not None and i == 1) else pairs, tail)
        img[off:off + ENVSZ] = struct.pack(">I", zlib.crc32(d) & 0xffffffff) + bytes([fl]) + d
    for blk, data in (fill or {}).items():
        img[blk * ES:blk * ES + len(data)] = data
    return bytes(img)


def image_single(pairs):
    """a single-copy env (4-byte header: CRC, then the data)"""
    img = bytearray(b"\xff" * IMG)
    d = (b"".join(("%s=%s" % kv).encode("latin1") + b"\0" for kv in pairs) + b"\0").ljust(ENVSZ - 4, b"\0")
    img[0:ENVSZ] = struct.pack(">I", zlib.crc32(d) & 0xffffffff) + d
    return bytes(img)


def copies(raw):
    out = []
    for off in (0, C1):
        im = raw[off:off + ENVSZ]
        out.append((zlib.crc32(im[5:]) & 0xffffffff == struct.unpack(">I", im[:4])[0], im[4], im[5:]))
    return out


def booted(raw, scheme):
    """the copy both readers boot (None = no valid copy / they disagree) — U-Boot 2011.12 and fw_env re-implemented"""
    (c0, f0, d0), (c1, f1, d1) = copies(raw)
    if not c0 and not c1:
        return None
    if c0 != c1:
        return 0 if c0 else 1
    if scheme == "inc":
        return 1 if (f0 == 255 and f1 == 0) else 0 if ((f1 == 255 and f0 == 0) or f0 >= f1) else 1
    ub = 0 if (f0, f1) == (1, 0) else 1
    fw = 0 if (f0, f1) == (1, 0) else 1 if (f0, f1) == (0, 1) else 0 if f0 == f1 else 0 if f0 == 0xff else 1 if f1 == 0xff else 0
    return ub if ub == fw else None


def entries(d):
    """the variables in their order (the area through its terminator)"""
    return d.split(b"\0\0")[0].split(b"\0")


def rebuilt(pairs):
    return area(pairs, tail=b"")


class EBox(Box):
    def ebuild(self, u="A", env=None, img=None, boot=BOOT_A, cfg=None):
        self.pairs = env or unit_env(u)
        self.build(u, envimg=img or image(self.pairs))
        R = self.R
        os.rename(os.path.join(R, "dev/envfile"), os.path.join(R, "dev/mtd1"))
        self.put("etc/fw_env.config", cfg or "/dev/mtd1 0x0 0x10000 0x10000\n/dev/mtd1 0x40000 0x10000 0x10000\n")
        self.put("proc/mtd", 'dev:    size   erasesize  name\nmtd0: 00040000 00010000 "uboot"\nmtd1: 00080000 00010000 "uboot_env"\n')
        self.put("proc/sys/kernel/random/boot_id", boot + "\n")
        self.raw0 = self.mtd()
        return self

    def mtd(self):
        return self.get("dev/mtd1")

    def go(self, *argv, cut=None, partial=False, boolean=False, extra=None, prog=None):
        env = dict(extra or {})
        if boolean:
            env["UE_FORCE_BOOLEAN"] = "1"
        if cut:
            env["UE_CUT_AT"] = str(cut)
        if partial:
            env["UE_CUT_PARTIAL"] = "1"
        if prog == "cut" or cut or boolean or extra:
            return self.run(*argv, prog="/usr/sbin/unit_env_cut", env=env)
        return self.run("unit_env", *argv)

    def gate_ok(self, boolean=False):
        """the user's two steps: download the calibration backup, upload it back"""
        rc, out, err = self.go("calgate", "download", "--out", "/tmp/cal.txt", boolean=boolean)
        if rc != 0:
            raise SystemExit("BROKEN PROBE: calgate download rc %d %s %s" % (rc, out, err))
        rc, out, err = self.go("calgate", "verify", "/tmp/cal.txt", boolean=boolean)
        if rc != 0:
            raise SystemExit("BROKEN PROBE: calgate verify rc %d %s %s" % (rc, out, err))


def jdoc(out, tool):
    try:
        return json.loads(out)[tool]
    except (ValueError, KeyError, TypeError):
        return None


def final_ok(b, tag, scheme, pairs, unused_blank=True):
    """both copies valid, equal, their variables the start's byte for byte, nothing behind the terminator; readers agree"""
    raw = b.mtd()
    cs = copies(raw)
    want = rebuilt(pairs)
    sel = booted(raw, scheme)
    ok = cs[0][0] and cs[1][0] and cs[0][2] == want and cs[1][2] == want and sel is not None
    check(ok, "esbx:%s.copies_rebuilt" % tag, "crc %s/%s equal %s/%s sel %s" % (cs[0][0], cs[1][0], cs[0][2] == want,
                                                                                   cs[1][2] == want, sel))
    if scheme == "bool":
        check(sorted((cs[0][1], cs[1][1])) == [0, 1], "esbx:%s.canonical_flags" % tag, "flags %d,%d" % (cs[0][1], cs[1][1]))
    if unused_blank:
        blank = all(raw[k * ES:(k + 1) * ES] == b"\xff" * ES for k in (1, 2, 3, 5, 6, 7))
        check(blank, "esbx:%s.unused_blank" % tag)
    return ok


# ---------------------------------------------------------------------------------------------------- cases
def case_calgate(a):
    b = EBox(a, "e_cal").ebuild()
    goi = dict(b.pairs)["goi_config"]
    rc, out, _ = b.go("calgate", "status", "--json")
    d = jdoc(out, "unit_env_calgate") or {}
    check(rc == 0 and d.get("state") == "none" and d.get("valid") is False, "esbx:calgate.status_none", out[-200:])
    ue_sbx.validate(a, out, "unit_env_calgate", "esbx:calgate.schema")
    b.put("tmp/up.txt", goi + "\n")
    rc, out, _ = b.go("calgate", "verify", "/tmp/up.txt", "--json")
    d = jdoc(out, "unit_env_calgate") or {}
    check(rc == 1 and d.get("refused") == "not_downloaded", "esbx:calgate.verify_before_download", out[-200:])
    # download to standard output: the value, exactly, and nothing else
    rc, out, err = b.go("calgate", "download")
    check(rc == 0 and out == goi + "\n", "esbx:calgate.download_stdout", "rc=%d len %d/%d %s" % (rc, len(out), len(goi) + 1, err[-200:]))
    gp = os.path.join(b.R, "var/run/omci-ng/unit_env.calgate")
    gt = b.get("var/run/omci-ng/unit_env.calgate") or b""
    check(gt.startswith(b"omng unit_env calgate 1\nstate downloaded\nboot " + BOOT_A.encode()) and
          stat.S_IMODE(os.stat(gp).st_mode) == 0o600, "esbx:calgate.gate_file", gt[:80])
    check(goi.encode() not in gt and goi[30:60].encode() not in gt, "esbx:calgate.gate_file_no_value")
    rc, out, _ = b.go("calgate", "download", "--json")
    check(rc == 2, "esbx:calgate.download_json_needs_out")
    rc, out, _ = b.go("calgate", "download", "--out", "/tmp/cal.txt", "--json")
    d = jdoc(out, "unit_env_calgate") or {}
    fp = os.path.join(b.R, "tmp/cal.txt")
    # a download whose file cannot be written: no copy was handed out, so the gate must not say "downloaded" (state stays as it was)
    gt_before = b.get("var/run/omci-ng/unit_env.calgate")
    rc2, out2, _ = b.go("calgate", "download", "--out", "/no/such/dir/cal.txt", "--json")
    check(rc2 == 1 and (jdoc(out2, "unit_env_calgate") or {}).get("refused") == "cannot_write" and
          b.get("var/run/omci-ng/unit_env.calgate") == gt_before, "esbx:calgate.download_failed_no_state", out2[-200:])
    check(rc == 0 and d.get("result") == "downloaded" and b.get("tmp/cal.txt") == (goi + "\n").encode() and
          stat.S_IMODE(os.stat(fp).st_mode) == 0o600, "esbx:calgate.download_file", out[-200:])
    ue_sbx.validate(a, out, "unit_env_calgate", "esbx:calgate.download_schema")
    ue_sbx.no_values(out, ("A",), "esbx:calgate.download_no_values")
    # uploads that are not this file
    other = make_goi(2)
    for name, text in (("other_module", other + "\n"), ("short", goi[:-1] + "\n"), ("longer", goi + "A\n"),
                       ("letter", goi[:40] + goi[40:].replace("a", "A", 1) + "\n"), ("empty", "\n")):
        b.put("tmp/up.txt", text)
        rc, out, _ = b.go("calgate", "verify", "/tmp/up.txt", "--json")
        d = jdoc(out, "unit_env_calgate") or {}
        check(rc == 1 and d.get("result") == "refused" and d.get("refused") in ("upload_mismatch", "upload_empty"),
              "esbx:calgate.mismatch_%s" % name, out[-200:])
        ue_sbx.no_values(out, ("A", "B"), "esbx:calgate.mismatch_no_values")
    rc, out, _ = b.go("calgate", "verify", "/tmp/cal.txt", "--json")
    d = jdoc(out, "unit_env_calgate") or {}
    check(rc == 0 and d.get("result") == "verified" and d.get("valid") is True, "esbx:calgate.verified", out[-200:])
    rc, out, _ = b.go("calgate", "status", "--json")
    check(rc == 0 and (jdoc(out, "unit_env_calgate") or {}).get("valid") is True, "esbx:calgate.status_verified", out[-200:])
    # a mismatching upload after the proof withdraws it
    b.put("tmp/up.txt", other + "\n")
    b.go("calgate", "verify", "/tmp/up.txt")
    rc, out, _ = b.go("calgate", "status", "--json")
    check((jdoc(out, "unit_env_calgate") or {}).get("valid") is False, "esbx:calgate.withdrawn", out[-200:])
    # through standard input (sysupgrade-style "-"): verified again
    p = subprocess.run(["timeout", "-s", "KILL", "60", "unshare", "-r", "-n", "chroot", b.R, "/usr/sbin/omng", "unit_env", "calgate",
                        "verify", "-"], input=(goi + "\r\n").encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env={"PATH": "/usr/sbin:/bin", "QEMU_CPU": os.environ.get("QEMU_CPU", "34Kf")})
    rc, out, _ = b.go("calgate", "status", "--json")
    check(p.returncode == 0 and (jdoc(out, "unit_env_calgate") or {}).get("valid") is True, "esbx:calgate.stdin", p.stdout[-200:])
    # another boot: the proof is void
    b.put("proc/sys/kernel/random/boot_id", BOOT_B + "\n")
    rc, out, _ = b.go("calgate", "status", "--json")
    d = jdoc(out, "unit_env_calgate") or {}
    check(d.get("valid") is False and d.get("refused") == "calibration_not_verified", "esbx:calgate.other_boot", out[-200:])
    b.put("proc/sys/kernel/random/boot_id", BOOT_A + "\n")
    # the env's calibration changes (an import): the proof is void
    raw = b.mtd()
    open(os.path.join(b.R, "dev/mtd1"), "wb").write(image(unit_env("A", goi_config=make_goi(3))))
    rc, out, _ = b.go("calgate", "status", "--json")
    d = jdoc(out, "unit_env_calgate") or {}
    check(d.get("valid") is False and d.get("refused") == "calibration_changed", "esbx:calgate.env_changed", out[-200:])
    open(os.path.join(b.R, "dev/mtd1"), "wb").write(raw)
    rc, out, _ = b.go("calgate", "clear", "--json")
    check(rc == 0 and not os.path.exists(gp), "esbx:calgate.clear", out[-200:])
    # no calibration in the env: no download
    b2 = EBox(a, "e_cal2").ebuild(env=unit_env("A", goi_config=None))
    rc, out, _ = b2.go("calgate", "download", "--out", "/tmp/x", "--json")
    check(rc == 1 and (jdoc(out, "unit_env_calgate") or {}).get("refused") == "calibration_missing" and b2.get("tmp/x") is None,
          "esbx:calgate.no_calibration", out[-200:])
    check(b.mtd() == raw and b2.mtd() == b2.raw0, "esbx:calgate.env_never_written")


def case_plan(a):
    b = EBox(a, "e_plan").ebuild()
    rc, out, err = b.go("envtest", "--plan", "--json")
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 0 and d.get("result") == "planned", "esbx:plan.rc", out[-300:] + err[-300:])
    ue_sbx.validate(a, out, "unit_env_envtest", "esbx:plan.schema")
    ue_sbx.no_values(out, ("A",), "esbx:plan.no_values")
    roles = [k["role"] for k in d.get("blocks", [])]
    check(roles == ["copy0", "unused", "unused", "unused", "copy1", "unused", "unused", "unused"], "esbx:plan.roles", str(roles))
    rbd = d.get("rebuild", {})
    check(rbd.get("vars") == len(b.pairs) and rbd.get("residue") == sum(1 for x in STALE if x) and rbd.get("refused") is None,
          "esbx:plan.rebuild_counts", str(rbd))
    check(d.get("gate", {}).get("ok") is False and d["gate"].get("refused") == "calibration_not_verified" and
          d.get("device", {}).get("booted") == 0, "esbx:plan.gate", str(d.get("gate")))
    check(d.get("patterns") == ["zeros"], "esbx:plan.patterns_quick")
    rc, out, _ = b.go("envtest", "--plan", "--full", "--json")
    check((jdoc(out, "unit_env_envtest") or {}).get("patterns") == ["zeros", "0x55", "0xaa", "address", "random"],
          "esbx:plan.patterns_full", out[-200:])
    rc, txt, _ = b.go("envtest", "--plan")
    check(rc == 0 and "calibration backup check" in txt, "esbx:plan.text", txt[:300])
    ue_sbx.no_values(txt, ("A",), "esbx:plan.text_no_values")
    for argv in (("envtest", "--go", "--json"), ("rebuild", "--go", "--json")):
        rc, out, _ = b.go(*argv)
        d = jdoc(out, "unit_env_envtest") or {}
        check(rc == 1 and d.get("result") == "refused" and d.get("refused") == "calibration_not_verified",
              "esbx:plan.go_needs_gate_%s" % argv[0], out[-300:])
    check(b.mtd() == b.raw0 and b.get("var/run/omci-ng/unit_env.calgate") is None, "esbx:plan.read_only")
    check(b.go("envtest")[0] == 2 and b.go("envtest", "--plan", "--go")[0] == 2 and b.go("envtest", "--plan", "--detach")[0] == 2 and
          b.go("rebuild", "--plan", "--full")[0] == 2 and b.go("calgate")[0] == 2 and b.go("calgate", "verify")[0] == 2,
          "esbx:plan.usage")


def case_run(a):
    # the release omng: a regular file = the counter scheme
    b = EBox(a, "e_run").ebuild()
    b.gate_ok()
    sp = os.path.join(b.R, "etc/omci-ng/unit_env.snapshot")
    if os.path.exists(sp):
        os.unlink(sp)
    rc, out, err = b.go("envtest", "--go", "--json")
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 0 and d.get("result") == "done" and all(k["result"] == "ok" for k in d.get("blocks", [])) and
          d.get("env_write", {}).get("writes") == 2, "esbx:run.done", out[-400:] + err[-300:])
    ue_sbx.validate(a, out, "unit_env_envtest", "esbx:run.schema")
    ue_sbx.no_values(out, ("A",), "esbx:run.no_values")
    final_ok(b, "run", "inc", b.pairs)
    rep = (b.get("var/run/omci-ng/unit_env_envtest.json") or b"").decode()
    check((jdoc(rep, "unit_env_envtest") or {}).get("result") == "done", "esbx:run.report_file", rep[-200:])
    # the env writer's write-through (omng_env_written_hook) ran after the rewrite: the backup's snapshot exists again
    s = b.get("etc/omci-ng/unit_env.snapshot") or b""
    check(s.startswith(b"# omng unit_env snapshot 1\n") and b"\nbootdelay 3\n" in s, "esbx:run.snapshot_written_through", s[:80])
    # the NOR flag scheme (the units'): canonical flags, the orientation of the start
    for start in ((1, 0), (0, 1)):
        b = EBox(a, "e_runb").ebuild(img=image(unit_env("A"), flags=start))
        b.gate_ok(boolean=True)
        rc, out, err = b.go("envtest", "--go", "--json", boolean=True)
        d = jdoc(out, "unit_env_envtest") or {}
        check(rc == 0 and d.get("result") == "done", "esbx:run.nor_done", out[-300:] + err[-200:])
        final_ok(b, "run_nor", "bool", b.pairs)
        cs = copies(b.mtd())
        check((cs[0][1], cs[1][1]) == start, "esbx:run.nor_orientation", "%s -> %d,%d" % (start, cs[0][1], cs[1][1]))
    # --full: five patterns per block
    b = EBox(a, "e_full").ebuild()
    b.gate_ok(boolean=True)
    rc, out, err = b.go("envtest", "--go", "--full", "--json", boolean=True)
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 0 and d.get("result") == "done" and all(k["patterns"] == 5 for k in d.get("blocks", [])), "esbx:run.full",
          out[-300:] + err[-200:])
    final_ok(b, "full", "bool", b.pairs)
    # rebuild: no pattern; an unused block holding data is never touched
    junk = b"NOT-OURS" * 64
    b = EBox(a, "e_rebuild").ebuild(img=image(unit_env("A"), fill={2: junk}))
    b.gate_ok(boolean=True)
    rc, out, err = b.go("rebuild", "--go", "--json", boolean=True)
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 0 and d.get("result") == "done" and d.get("mode") == "rebuild" and d["blocks"][2]["holds_data"] is True and
          d["blocks"][2]["result"] == "skipped", "esbx:run.rebuild", out[-300:] + err[-200:])
    final_ok(b, "rebuild", "bool", b.pairs, unused_blank=False)
    check(b.mtd()[2 * ES:3 * ES] == b.raw0[2 * ES:3 * ES], "esbx:run.rebuild_unused_untouched")
    # a second rebuild: the same bytes (idempotent), both copies rewritten again
    rc, out, _ = b.go("rebuild", "--go", "--json", boolean=True)
    final_ok(b, "rebuild_again", "bool", b.pairs, unused_blank=False)
    # --detach: the answer at once ("started"), the run in the background, its document in the report file
    b = EBox(a, "e_detach").ebuild()
    b.gate_ok()
    rc, out, err = b.go("envtest", "--go", "--detach", "--json")
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 0 and d.get("result") == "started", "esbx:run.detach_started", out[-300:] + err[-200:])
    import time
    for _ in range(120):
        rep = (b.get("var/run/omci-ng/unit_env_envtest.json") or b"").decode()
        r = jdoc(rep, "unit_env_envtest") or {}
        if r.get("result") in ("done", "failed"):
            break
        time.sleep(0.5)
    check(r.get("result") == "done", "esbx:run.detach_done", rep[-300:])
    ue_sbx.validate(a, rep, "unit_env_envtest", "esbx:run.detach_schema")
    final_ok(b, "detach", "inc", b.pairs)


def case_refuse(a):
    pairs = unit_env("A")
    cases = (
        ("copies_disagree", dict(img=image(pairs, flags=(1, 1), second=unit_env("A", bootdelay="9"))), True, ("env_unsafe", "copies_disagree")),
        ("duplicate", dict(img=image(pairs + [("bootdelay", "4")])), True, ("duplicate",)),
        ("single_copy", dict(cfg="/dev/mtd1 0x0 0x10000 0x10000\n", img=image_single(pairs)), False, ("single_copy",)),
        ("two_devices", dict(cfg="/dev/mtd1 0x0 0x10000 0x10000\n/dev/mtd1b 0x0 0x10000 0x10000\n"), False, ("geometry_devices",)),
        ("unreadable", dict(img=b"\xff" * IMG), False, ("env_unreadable",)),
    )
    for name, kw, boolean, codes in cases:
        b = EBox(a, "e_ref").ebuild(**kw)
        if name == "two_devices":
            shutil.copy(os.path.join(b.R, "dev/mtd1"), os.path.join(b.R, "dev/mtd1b"))
        raw = b.mtd()
        # a verified gate is planted directly (the refusal under test is not the gate's)
        if name not in ("unreadable", "single_copy", "two_devices"):
            try:
                b.gate_ok(boolean=boolean)
            except SystemExit:
                pass
        rc, out, err = b.go("envtest", "--go", "--json", boolean=boolean)
        d = jdoc(out, "unit_env_envtest") or {}
        check(rc == 1 and d.get("result") == "refused" and d.get("refused") in codes, "esbx:refuse.%s" % name,
              "rc=%d %s %s" % (rc, str(d.get("refused")), err[-200:]))
        check(b.mtd() == raw, "esbx:refuse.%s_nothing_written" % name)
    # a run already in progress (the run lock held): refused "busy"
    b = EBox(a, "e_busy").ebuild()
    b.gate_ok()
    lk = os.path.join(b.R, "var/lock/unit_env_envtest.lock")
    fd = os.open(lk, os.O_WRONLY | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        rc, out, _ = b.go("envtest", "--go", "--json")
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    check(rc == 1 and (jdoc(out, "unit_env_envtest") or {}).get("refused") == "busy" and b.mtd() == b.raw0, "esbx:refuse.busy",
          out[-200:])
    # the env lock held by another program for the whole run: the run waits (uenv's 10 s while reading, then each step's own
    # bound), then gives up; nothing written
    b = EBox(a, "e_lock").ebuild()
    b.gate_ok(boolean=True)
    lk = os.path.join(b.R, "var/lock/fw_printenv.lock")
    fd = os.open(lk, os.O_WRONLY | os.O_CREAT, 0o666)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        rc, out, _ = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_LOCK_MS": "300"})
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 1 and (d.get("refused") == "env_unreadable" or "locked" in (d.get("env_write", {}).get("why") or "")) and
          b.mtd() == b.raw0, "esbx:refuse.env_locked", out[-300:])


def case_fault(a):
    pairs = unit_env("A")
    # a stuck bit in unused block 2: failed there; neither copy touched
    b = EBox(a, "e_f1").ebuild()
    b.gate_ok(boolean=True)
    rc, out, _ = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_STUCK": "2"})
    d = jdoc(out, "unit_env_envtest") or {}
    raw = b.mtd()
    check(rc == 1 and d.get("result") == "failed" and d["blocks"][2]["result"] == "failed" and
          d["blocks"][2]["why"] == "erase_incomplete", "esbx:fault.unused_detected", out[-300:])
    check(raw[0:ENVSZ] == b.raw0[0:ENVSZ] and raw[C1:C1 + ENVSZ] == b.raw0[C1:C1 + ENVSZ], "esbx:fault.unused_copies_untouched")
    # a stuck bit in the first copy's block (copy 1: the copy not booted): failed; copy 0 still booted, holding the start's variables
    b = EBox(a, "e_f2").ebuild()
    b.gate_ok(boolean=True)
    rc, out, _ = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_STUCK": "4"})
    d = jdoc(out, "unit_env_envtest") or {}
    raw = b.mtd()
    sel = booted(raw, "bool")
    cs = copies(raw)
    check(rc == 1 and d.get("result") == "failed" and d["blocks"][4]["result"] == "failed", "esbx:fault.copy_detected", out[-300:])
    check(sel is not None and entries(cs[sel][2]) == entries(area(pairs)) and raw[0:ENVSZ] == b.raw0[0:ENVSZ],
          "esbx:fault.copy_other_booted", "sel %s" % sel)
    check(all(not c[0] or entries(c[2]) == entries(area(pairs)) for c in cs), "esbx:fault.copy_no_other_valid_content")
    # a write landing in another block (address alias of block 1 into block 2): caught
    b = EBox(a, "e_f3").ebuild()
    b.gate_ok(boolean=True)
    rc, out, _ = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_ALIAS": "1"})
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 1 and d["blocks"][1]["why"] == "other_block_changed" and b.mtd()[0:ENVSZ] == b.raw0[0:ENVSZ],
          "esbx:fault.alias_detected", out[-300:])
    # a concurrent env writer between the two copy steps (a variable set through omng_uenv_setvars, the normal writer path):
    # its change is kept, the second copy is still tested, the run completes
    b = EBox(a, "e_f4").ebuild()
    b.gate_ok(boolean=True)
    rc, out, err = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_WRITER": "1"})
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 0 and d.get("result") == "done" and d["blocks"][0]["result"] == "ok" and d["blocks"][4]["result"] == "ok",
          "esbx:fault.concurrent_writer_done", out[-300:] + err[-200:])
    final_ok(b, "fault_writer", "bool", pairs + [("zz_concurrent", "1")])
    # a calibration import between the two copy steps: the gate (re-checked under the lock before each copy) stops the run; the
    # import is what both readers boot, the second copy is never tested
    b = EBox(a, "e_f5").ebuild()
    b.gate_ok(boolean=True)
    rc, out, err = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_WRITER": "goi"})
    d = jdoc(out, "unit_env_envtest") or {}
    raw = b.mtd()
    sel = booted(raw, "bool")
    check(rc == 1 and d.get("result") == "failed" and d.get("gate", {}).get("refused") == "calibration_changed" and
          d["blocks"][0]["result"] == "pending" and sel is not None and b"goi_config=begin-base64 644 goi_config@Y2hhbmdlZA==@====@"
          in copies(raw)[sel][2], "esbx:fault.gate_rechecked", out[-400:] + err[-200:])
    # a byte that does not program: caught by the read-back
    b = EBox(a, "e_f6").ebuild()
    b.gate_ok(boolean=True)
    rc, out, _ = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_NOPROG": "6"})
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 1 and d["blocks"][6]["why"] == "pattern_mismatch" and b.mtd()[0:ENVSZ] == b.raw0[0:ENVSZ] and
          b.mtd()[C1:C1 + ENVSZ] == b.raw0[C1:C1 + ENVSZ], "esbx:fault.program_detected", out[-300:])
    # the booted copy decays while the other copy's block is tested: THE BLOCK RULE (re-read from the media) stops the next
    # erase / program of the tested block at once
    b = EBox(a, "e_f7").ebuild()
    b.gate_ok(boolean=True)
    rc, out, _ = b.go("envtest", "--go", "--json", boolean=True, extra={"UE_ET_DECAY": "1"})
    d = jdoc(out, "unit_env_envtest") or {}
    check(rc == 1 and d["blocks"][4]["why"] == "rule" and d["blocks"][4]["patterns"] == 1, "esbx:fault.decay_stops", out[-300:])


def cut_problems(b, pairs):
    """the checks at the instant of a cut, as a list of the names that fail: a valid copy both readers boot, and every valid copy
    holding exactly the start's variables"""
    raw = b.mtd()
    if booted(raw, "bool") is None:
        return ["esbx:cut.bootable"]
    want = entries(area(pairs))
    bad = [i for i, c in enumerate(copies(raw)) if c[0] and entries(c[2]) != want]
    return ["esbx:cut.valid_copies_unchanged"] if bad else []


def cut_state(b, tag, k, pairs):
    got = cut_problems(b, pairs)
    for name in ("esbx:cut.bootable", "esbx:cut.valid_copies_unchanged"):
        check(name not in got, name, "%s step %d" % (tag, k))
    return not got


def cut_checker_control(a, pairs):
    """the cut checks must be able to fail: an image with BOTH copies erased, and one whose valid copy holds another variable —
    each must be reported (else the sweep below measures nothing: BROKEN PROBE). Quiet: nothing is printed or counted here."""
    b = EBox(a, "e_ctl").ebuild()
    raw = bytearray(b.mtd())
    raw[0:ENVSZ] = b"\xff" * ENVSZ
    raw[C1:C1 + ENVSZ] = b"\xff" * ENVSZ
    open(os.path.join(b.R, "dev/mtd1"), "wb").write(bytes(raw))
    blank = cut_problems(b, pairs)
    open(os.path.join(b.R, "dev/mtd1"), "wb").write(image(pairs, second=pairs + [("zz", "1")]))
    other = cut_problems(b, pairs)
    open(os.path.join(b.R, "dev/mtd1"), "wb").write(image(pairs))
    clean = cut_problems(b, pairs)
    return blank == ["esbx:cut.bootable"] and other == ["esbx:cut.valid_copies_unchanged"] and clean == []


def case_cut(a):
    pairs = unit_env("A")
    if not check(cut_checker_control(a, pairs), "esbx:cut.checker_positive_control"):
        print("BROKEN PROBE: the cut checks do not detect an unbootable or changed env")
        return
    total = 0
    for tag, argv, partial in (("envtest", ("envtest", "--go"), False), ("envtest_half", ("envtest", "--go"), True),
                               ("rebuild", ("rebuild", "--go"), False), ("full", ("envtest", "--go", "--full"), False),
                               ("full_half", ("envtest", "--go", "--full"), True)):
        k, cuts = 1, 0
        while k < 400:
            b = EBox(a, "e_cut").ebuild()
            b.gate_ok(boolean=True)
            rc, out, _ = b.go(*argv, cut=k, partial=partial, boolean=True)
            if rc == 0:
                break
            if not check(rc == 99, "esbx:cut.exit", "%s step %d rc %d %s" % (tag, k, rc, out[-200:])):
                break
            cuts += 1
            cut_state(b, tag, k, pairs)
            # the next run (the same boot: the proof still holds) completes to the rebuilt state
            rc, out, err = b.go(*argv, boolean=True)
            d = jdoc(out, "unit_env_envtest") if out.startswith("{") else None
            check(rc == 0, "esbx:cut.next_run_done", "%s step %d rc %d %s %s" % (tag, k, rc, out[-200:], err[-200:]))
            final_ok(b, "cut", "bool", pairs, unused_blank=argv[0] == "envtest")
            k += 1
        check(cuts >= (4 if tag == "rebuild" else 10), "esbx:cut.steps_%s" % tag, "%d cuts" % cuts)
        print("esbx: cut %-13s %3d points, each followed by the next run" % (tag, cuts))
        total += cuts
    print("esbx: %d cut points" % total)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--omng", required=True)
    ap.add_argument("--cut", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--status-check", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    a.status_check = os.path.abspath(a.status_check)
    for p in (a.omng, a.cut, os.path.join(a.root, "bin/busybox")):
        if not os.path.exists(p):
            print("BROKEN PROBE: %s missing" % p)
            return 2
    if os.path.lexists(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    b = EBox(a, "probe").ebuild()
    rc, out, err = b.go("envtest", "--plan", "--json")
    if rc != 0 or (jdoc(out, "unit_env_envtest") or {}).get("result") != "planned":
        print("BROKEN PROBE: omng did not run in the chroot: rc %d %s %s" % (rc, out[:300], err[:300]))
        return 2
    cases = [case_calgate, case_plan, case_run, case_refuse, case_fault, case_cut]
    for c in cases:
        if a.only and a.only not in c.__name__:
            continue
        n = len(ue_sbx.FAILS)
        c(a)
        print("esbx: %-10s %s" % (c.__name__[5:], "PASS" if len(ue_sbx.FAILS) == n else "FAIL"))
    print("envtest_sbx: %d/%d checks passed" % (ue_sbx.CHECKS[0] - len(ue_sbx.FAILS), ue_sbx.CHECKS[0]))
    return 1 if ue_sbx.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
