#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""trace_cli_test.py — omci_trace end to end (TASKS #486 P1). TEST ONLY.

    trace_cli_test.py --qemu qemu-mips-static --trace <omci_trace> --mkring <trace_mkring> --golden <dir> --work <abs dir>
                      [--update]

The rings are written by trace_mkring (the library's own writer and credential marks, MIPS: big-endian like omcid's) and read by
the SHIPPED omci_trace binary, both under qemu. Checks (each named; rc 0 all pass, 1 a failure, 2 broken probe):
  golden    text, --json, --raw and --assist (W714 P1) of the `golden` session equal the reviewed files in <golden>/ byte
            for byte (--update
            rewrites them: review the diff before committing); --json parses, its records match --raw record by record
  pcap      --pcap FILE and --pcap - (stdout): libpcap header, one frame per record, ethertype 0x88B5, the direction in
            the MAC addresses, the payload = the recorded bytes, orig_len = the real length of a truncated message
  canary    (ring version 2, TASKS #521) the session's canaries (serial number, ME 148 password) ARE in the default text /
            --json / --raw output, and only where marked: every text/raw line holding one (as text or hex) ends with
            " [secret]", every JSON record whose hex holds one has "secret": true and a secret_mask covering each of its
            bytes, every JSON attribute holding one has "secret": true; NONE in --mask text / --json / --raw / --pcap; the
            DEFAULT --pcap holds them (D38, W815: nothing on the unit masks — until W815 a pcap was masked by default)
  select    --last / --since on a wrapped ring (2 laps + 5): counts and seq ranges
  off       a ring with recording off: exit 0, header says OFF, the records written before are shown
  exit      missing file / bad magic / too small = 2 with a plain line naming the file on stderr and nothing on stdout; usage
            errors = 2 naming the bad argument, --help = 0 on stdout, an unwritable --pcap = 3 WITH a message (W855)
  keep.*    (TASKS #737, W1157) the logs omcid KEEPS, made by `trace_mkring keep` from a --raw session (exact bytes) through
            omcid's own machine: the first pin's header and records (its 60-s pre-roll, nothing after the silence), the latest
            pin, the refused log (distinct, the Test request's bytes on its --hex line, an unanswered request, a credential's
            bytes masked by --mask and marked without), --json's "kept", --hex refused with --json
  v3.*      (TASKS #632 N2.6) the same omci_trace on OUR omcid's log (format 3, trace_mkring --v3, omcid's own writer):
            v3.golden.* — text / --json / --raw / --assist equal the reviewed files <golden>/trace3.* byte for byte;
            v3.render_equal.* — tools/trace_render_cmp.py: every record of the golden / off / wrap / changed sessions renders
            exactly as format 2 rendered the same messages, but the declared differences (a CONTROL must fail: one byte of a
            format-3 message changed); v3.canary.* — the canaries kept and marked by default and NONE in any --mask output,
            including one in a before-image and one past byte 48 of an extended message; v3.select.* — a wrapped log holds
            more than 1023 records, consecutive up to the newest, --last / --since; v3.off.*; v3.pcap.* — one frame per record,
            a long message whole; v3.exit.* — a bad magic / too small = 2
The only delete: <work>, after a check that it is an absolute path under a build/scratch directory.
"""
import argparse, json, os, shutil, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools"))
import trace_render_cmp  # noqa: E402  (TASKS #632 N2.6)

FAILS, PASSES = [], []
CANARIES = [b"CANARYSN", b"CANARYS", b"CANARYAUTH", b"CANARYLPWD12"]


def check(name, cond, detail=""):
    (PASSES if cond else FAILS).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name, (" -- " + str(detail)[:600]) if (detail and not cond) else ""))
    return cond


def broken(msg):
    print("trace_cli_test: BROKEN PROBE: " + msg)
    sys.exit(2)


def main():
    ap = argparse.ArgumentParser()
    for k in ("qemu", "trace", "mkring", "golden", "work"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args()
    W = os.path.realpath(a.work)
    if not W.startswith("/") or "/build/scratch/" not in W + "/":
        broken("--work must be an absolute path under a build/scratch directory")
    if os.path.lexists(W):
        shutil.rmtree(W)
    os.makedirs(W)

    def run(argv, stdin=None):
        return subprocess.run([a.qemu] + argv, capture_output=True, timeout=120, input=stdin)

    def ring(scen):
        p = os.path.join(W, scen + ".ring")
        r = run([a.mkring, p, scen])
        if r.returncode:
            broken("trace_mkring %s rc %d" % (scen, r.returncode))
        return p

    def trace(*args):
        return run([a.trace] + list(args))

    g = ring("golden")
    outs = {}
    for mode, args, fname in (("text", [], "trace.txt"), ("json", ["--json"], "trace.json"), ("raw", ["--raw"], "trace.raw"),
                              ("assist", ["--assist"], "trace.assist")):
        r = trace("--file", g, *args)
        if r.returncode:
            broken("omci_trace %s rc %d: %s" % (mode, r.returncode, r.stderr[-300:]))
        outs[mode] = r.stdout
        gp = os.path.join(a.golden, fname)
        if a.update:
            os.makedirs(a.golden, exist_ok=True)
            open(gp, "wb").write(r.stdout)
            print("updated %s (review the diff)" % gp)
        if not os.path.exists(gp):
            broken("no golden file %s (run with --update, then REVIEW it)" % gp)
        want = open(gp, "rb").read()
        check("golden.%s" % mode, r.stdout == want, "first difference at byte %d" %
              next((i for i in range(min(len(want), len(r.stdout))) if want[i] != r.stdout[i]), min(len(want), len(r.stdout))))
    try:
        doc = json.loads(outs["json"])
    except ValueError as e:
        doc = None
        check("golden.json_parses", False, e)
    if doc is not None:
        check("golden.json_parses", True)
        raw = [l.split() for l in outs["raw"].decode().splitlines()]
        recs = doc.get("records", [])
        same = len(recs) == len(raw) == doc["ring"]["written"] == 29
        for j, rw in zip(recs, raw):
            same = same and j["seq"] == int(rw[0]) and j["clock_s"] == int(rw[1]) and j["dir"] == rw[2] and \
                j["len"] == int(rw[3]) and rw[5].startswith(j["hex"])
        check("golden.json_matches_raw", same, "json %d records, raw %d" % (len(recs), len(raw)))
        by = {r["seq"]: r for r in recs}
        check("golden.json_decodes_171_row", any(at.get("value", {}) and isinstance(at["value"], dict) and
                                                 at["value"]["treat_inner"]["vid"] == 100 for at in by[19]["attrs"]),
              by.get(19))
        check("golden.json_secret_serial", by[6]["secret"] and not by[6]["masked"] and by[6]["uploaded"]["class"] == 256 and
              [x["secret"] for x in by[6]["attrs"]] == [False, False, True] and
              by[6]["attrs"][2]["raw"] == b"CANARYSN".hex(), by.get(6))
        check("golden.json_version_2", doc.get("version") == 2 and doc.get("masked") is False, {k: doc.get(k) for k in ("version", "masked")})
        check("golden.json_result_names", by[18]["result"] == 7 and by[18]["result_name"] == "instance exists" and
              by[25]["result_name"] == "unknown ME" and by[25]["class_name"] is None, (by.get(18), by.get(25)))
        check("golden.json_flags", "changed" not in by[26] and by[27]["extended"] and by[27]["truncated"] and by[27]["len"] == 60,
              (by.get(26), by.get(27)))
    # pcap
    pf = os.path.join(W, "golden.pcap")
    r = trace("--file", g, "--pcap", pf)
    r2 = trace("--file", g, "--pcap", "-")
    ok = r.returncode == 0 and os.path.exists(pf) and r2.returncode == 0 and open(pf, "rb").read() == r2.stdout
    check("pcap.file_equals_stdout", ok, (r.returncode, r2.returncode, r.stderr[-200:]))
    rm = trace("--file", g, "--raw")                                 # D38: the default pcap is the recorded form
    if ok:
        b = open(pf, "rb").read()
        magic, vmaj, vmin, _, _, snap, link = struct.unpack(">IHHiIII", b[:24])
        check("pcap.header", magic == 0xA1B2C3D4 and (vmaj, vmin) == (2, 4) and snap == 65535 and link == 1)
        raw = [l.split() for l in rm.stdout.decode().splitlines()]
        off, k, good = 24, 0, True
        while off < len(b):
            ts, us, incl, orig = struct.unpack(">IIII", b[off:off + 16])
            fr = b[off + 16:off + 16 + incl]
            rw = raw[k]
            want_orig = 14 + int(rw[3]) if int(rw[3]) > 48 else 62
            up = rw[2] == "up"
            good = good and incl == 62 and orig == want_orig and ts == int(rw[1]) and \
                fr[12:14] == b"\x88\xb5" and fr[14:] == bytes.fromhex(rw[5]) and \
                fr[0:6] == (b"\x02\x00\x00OLT" if up else b"\x02\x00\x00ONU") and \
                fr[6:12] == (b"\x02\x00\x00ONU" if up else b"\x02\x00\x00OLT")
            off += 16 + incl
            k += 1
        check("pcap.frames", good and k == len(raw) == 29, "frames %d raw %d" % (k, len(raw)))
        outs["pcap"] = b
    # canaries (ring version 2): kept and marked in the default outputs, absent from every masked one
    def holds(body):
        return any(c in body or c.hex().encode() in body.lower() for c in CANARIES)
    for mode in ("text", "raw"):
        lines = outs[mode].split(b"\n")
        with_c = [l for l in lines if holds(l)]
        check("canary.%s_kept_and_every_line_marked" % mode, len(with_c) >= 1 and all(l.endswith(b" [secret]") for l in with_c),
              [l for l in with_c if not l.endswith(b" [secret]")][:3] or len(with_c))
    if doc is not None:
        bad, n_sec = [], 0
        for j in doc["records"]:
            hx = bytes.fromhex(j["hex"])
            for c in CANARIES:
                at = hx.find(c)
                if at < 0:
                    continue
                n_sec += 1
                sm = bytes.fromhex(j["secret_mask"]) if j.get("secret") and j.get("secret_mask") else b""
                if not (j["secret"] and len(sm) == len(hx) and all(sm[i] == 0xff for i in range(at, at + len(c)))):
                    bad.append((j["seq"], c))
            for x in j.get("attrs", []):
                if holds(json.dumps(x).encode()) and not x.get("secret"):
                    bad.append((j["seq"], x.get("index")))
        check("canary.json_kept_and_marked", n_sec >= 2 and not bad, bad or n_sec)
    leak = []
    for mode, args in (("text", []), ("json", ["--json"]), ("raw", ["--raw"]), ("pcap", ["--pcap", "-"])):
        r = trace("--file", g, "--mask", *args)
        if r.returncode or not r.stdout:
            leak.append((mode, "rc %d" % r.returncode))
        elif holds(r.stdout):
            leak.append(mode)
    check("canary.none_in_masked_outputs", not leak, leak)
    r = trace("--file", g, "--pcap", "-")
    r2 = trace("--file", g, "--pcap", "-", "--no-mask")
    check("canary.pcap_default_holds_them", r.returncode == 0 and holds(r.stdout) and r2.returncode == 0 and r2.stdout == r.stdout,
          (r.returncode, r2.returncode))
    r = trace("--file", g, "--mask", "--json")
    check("canary.mask_json_says_masked", r.returncode == 0 and json.loads(r.stdout).get("masked") is True and
          json.loads(r.stdout)["records"][5]["masked"] is True, r.stdout[:200])
    # --last / --since on a wrapped ring
    w = ring("wrap")
    r = trace("--file", w, "--raw")
    seqs = [int(l.split()[0]) for l in r.stdout.decode().splitlines()]
    total = 2 * 1023 + 5
    check("select.wrapped_holds_1023", r.returncode == 0 and seqs == list(range(total - 1022, total + 1)),
          (len(seqs), seqs[:2], seqs[-2:]))
    r = trace("--file", w, "--raw", "--last", "7")
    seqs = [int(l.split()[0]) for l in r.stdout.decode().splitlines()]
    check("select.last_7", seqs == list(range(total - 6, total + 1)), seqs)
    r = trace("--file", w, "--raw", "--since", str(total - 3))
    seqs = [int(l.split()[0]) for l in r.stdout.decode().splitlines()]
    check("select.since", seqs == [total - 2, total - 1, total], seqs)
    r = trace("--file", w, "--json", "--since", str(total))
    check("select.since_head_empty_json", r.returncode == 0 and json.loads(r.stdout)["records"] == [], r.stdout[:200])
    # recording off
    o = ring("off")
    r = trace("--file", o)
    check("off.header_and_records", r.returncode == 0 and b"recording OFF" in r.stdout and r.stdout.count(b"\n#") == 3,
          r.stdout[:300])
    r = trace("--file", o, "--json")
    check("off.json_enabled_false", r.returncode == 0 and json.loads(r.stdout)["ring"]["enabled"] is False)
    # W714 P1: --assist on a ring with recording off = trace_norm's "off" document, the ring's count as `held`
    r = trace("--file", o, "--assist")
    check("off.assist_off", r.returncode == 0 and r.stdout ==
          b'{"assist":1,"available":false,"reason":"off","records":[],"held":3}\n', r.stdout[:200])
    # the --assist document of the golden session: what the assistant's signatures read (diagnose.uc trace_norm's rule)
    try:
        ad = json.loads(outs["assist"])
    except ValueError:
        ad = {}
    seqs = [x.get("seq") for x in ad.get("records", [])]
    check("golden.assist_selection", ad.get("assist") == 1 and ad.get("count") == 28 and ad.get("total") == 29 and
          ad.get("held") == 29 and all(x["dir"] == "down" or (x["result"] not in (None, 0, 6)) for x in ad.get("records", []))
          and 18 in seqs and 25 in seqs and 2 not in seqs and [i["cls"] for i in ad.get("identity", [])] == [256, 257, 256],
          {k: ad.get(k) for k in ("count", "total", "held")})
    # exit codes
    for scen, label in (("badmagic", "bad_magic"), ("small", "too_small")):
        p = ring(scen)
        r = trace("--file", p)
        check("exit.%s_is_2" % label, r.returncode == 2 and p.encode() in r.stderr and b"BROKEN PROBE" not in r.stderr
              and r.stdout == b"", (r.returncode, r.stderr[-200:]))
    r = trace("--file", os.path.join(W, "absent"))
    check("exit.missing_is_2", r.returncode == 2 and b"No such file" in r.stderr and b"BROKEN PROBE" not in r.stderr
          and r.stdout == b"", (r.returncode, r.stderr))
    for args, label in ((["--json", "--raw"], "two_modes"), (["--assist", "--json"], "assist_and_json"),
                        (["--assist", "--pcap", "-"], "assist_and_pcap"), (["--last", "0"], "last_0"), (["--since", "x"], "since_nan"),
                        (["--bogus"], "unknown_option"), (["--pcap"], "pcap_no_file"), (["--mask", "--no-mask"], "mask_and_no_mask")):
        r = trace("--file", g, *args)
        named = {"last_0": b"--last", "since_nan": b"x", "unknown_option": b"--bogus",
                 "pcap_no_file": b"--pcap"}.get(label)
        check("exit.usage_%s_is_2" % label, r.returncode == 2 and b"usage:" in r.stderr and r.stdout == b"" and
              (named is None or named in r.stderr.split(b"usage:")[0]), (r.returncode, r.stderr[:160]))
    for h in ("--help", "-h"):
        r = trace(h)
        check("exit.help_%s_is_0" % h, r.returncode == 0 and r.stdout.startswith(b"usage: omci_trace") and r.stderr == b"",
              (r.returncode, r.stderr[:100]))
    r = trace("--file", g, "--pcap", os.path.join(W, "no", "such", "dir.pcap"))
    check("exit.pcap_unwritable_is_3", r.returncode == 3 and b"cannot create" in r.stderr, (r.returncode, r.stderr))
    # W855 (r659: `--pcap /proc/version` exited 3 with no message): a file that opens but takes no write says so
    if os.path.exists("/dev/full"):
        r = trace("--file", g, "--pcap", "/dev/full")
        check("exit.pcap_write_fails_is_3_said", r.returncode == 3 and b"cannot write /dev/full" in r.stderr,
              (r.returncode, r.stderr))
    v3_suite(a, W, run, trace, holds)
    shutil.rmtree(W)
    print("trace_cli_test: %d passed, %d failed%s" % (len(PASSES), len(FAILS), (": " + ", ".join(FAILS)) if FAILS else ""))
    if not PASSES:
        print("trace_cli_test: BROKEN PROBE: nothing asserted")
        return 2
    return 1 if FAILS else 0


def v3_suite(a, W, run, trace, holds):
    """TASKS #632 N2.6: format 3 (OUR omcid's log) through the same omci_trace"""
    def log(scen, v3=True):
        p = os.path.join(W, scen + (".log" if v3 else ".ring"))
        r = run([a.mkring] + (["--v3"] if v3 else []) + [p, scen])
        if r.returncode:
            broken("trace_mkring %s%s rc %d" % ("--v3 " if v3 else "", scen, r.returncode))
        return p
    g = log("golden")
    outs = {}
    for mode, args, fname in (("text", [], "trace3.txt"), ("json", ["--json"], "trace3.json"), ("raw", ["--raw"], "trace3.raw"),
                              ("assist", ["--assist"], "trace3.assist")):
        r = trace("--file", g, *args)
        if r.returncode:
            broken("omci_trace (format 3) %s rc %d: %s" % (mode, r.returncode, r.stderr[-300:]))
        outs[mode] = r.stdout
        gp = os.path.join(a.golden, fname)
        if a.update:
            open(gp, "wb").write(r.stdout)
            print("updated %s (review the diff)" % gp)
        if not os.path.exists(gp):
            broken("no golden file %s (run with --update, then REVIEW it)" % gp)
        check("v3.golden.%s" % mode, r.stdout == open(gp, "rb").read())
    doc = json.loads(outs["json"])
    by = {x["seq"]: x for x in doc["records"]}
    check("v3.golden.json_extras", doc["ring"].get("format") == 3 and "changed" not in by[26] and by[26].get("before") and
          by[26]["before"][16:18] == "03" and by[27]["extended"] and not by[27]["truncated"] and by[27]["len"] == 60 and
          len(by[27]["hex"]) == 120 and all(x.get("origin") == "olt" and x.get("mono_ms") == x["clock_s"] * 1000
                                            for x in doc["records"]),
          (by.get(26), by.get(27)))
    # every rendering equal to format 2's, but the declared differences (tools/trace_render_cmp.py D1-D5)
    for scen in ("golden", "off", "wrap", "changed"):
        ok, rep_ = trace_render_cmp.compare(a.trace, a.qemu, log(scen, False), log(scen))
        check("v3.render_equal.%s" % scen, ok and not rep_["broken"], rep_["broken"] or rep_["diffs"][:3])
    # the control: one byte of one message changed in the format-3 golden — the comparison must FAIL
    bad = os.path.join(W, "golden_bad.log")
    b = bytearray(open(g, "rb").read())
    at = b.find(bytes.fromhex("0400f8000000f8000000000f800000000324"))        # the ME 171 row of record 19
    if at < 0:
        broken("control: the ME 171 row is not in the format-3 golden")
    b[at + 17] ^= 0x01
    open(bad, "wb").write(bytes(b))
    ok, rep_ = trace_render_cmp.compare(a.trace, a.qemu, log("golden", False), bad)
    check("v3.render_equal.control_fails", not ok and not rep_["broken"] and any(d[1] == 19 for d in rep_["diffs"]),
          rep_["diffs"][:2])
    # canaries: kept and marked by default (a before-image's and one past byte 48 included), none in any masked output
    c = log("changed")
    for path in (g, c):
        for mode in ("text", "raw"):
            r = trace("--file", path, *(["--raw"] if mode == "raw" else []))
            with_c = [l for l in r.stdout.split(b"\n") if holds(l) or b"CANARYTAIL".hex().encode() in l.lower()]
            check("v3.canary.%s_%s_kept_and_marked" % (os.path.basename(path), mode),
                  r.returncode == 0 and len(with_c) >= 1 and all(l.endswith(b" [secret]") for l in with_c),
                  [l for l in with_c if not l.endswith(b" [secret]")][:2] or len(with_c))
        leak = []
        for mode, args in (("text", []), ("json", ["--json"]), ("raw", ["--raw"]), ("pcap", ["--pcap", "-"]),
                           ("assist", ["--assist"])):
            r = trace("--file", path, "--mask", *args)
            if r.returncode or not r.stdout:
                leak.append((mode, "rc %d" % r.returncode))
            elif holds(r.stdout) or b"CANARYTAIL" in r.stdout or b"CANARYTAIL".hex().encode() in r.stdout.lower():
                leak.append(mode)
        check("v3.canary.%s_none_in_masked_outputs" % os.path.basename(path), not leak, leak)
    r = trace("--file", c, "--json")
    d = {x["seq"]: x for x in json.loads(r.stdout)["records"]}
    sm = d[1].get("before_secret_mask") or ""
    check("v3.canary.before_image_marked", d[1].get("before") and b"CANARYSN".hex() in d[1]["before"] and
          sm[22:38] == "ff" * 8 and d[1]["secret"], d.get(1))
    check("v3.canary.extended_whole_and_marked", d[2]["len"] == 300 and len(d[2]["hex"]) == 600 and
          (d[2].get("secret_mask") or "")[560:580] == "ff" * 10 and d[3]["secret"] is False and
          "OLTGVISIBL".encode().hex() in d[3]["hex"], (d.get(2, {}).get("len"), d.get(3, {}).get("secret")))
    # a wrapped log holds more than the ring's 1023, consecutive up to the newest
    w = log("wrap")
    total = 2 * 1023 + 5
    r = trace("--file", w, "--raw")
    seqs = [int(l.split()[0]) for l in r.stdout.decode().splitlines()]
    check("v3.select.wrapped_holds_more", r.returncode == 0 and len(seqs) > 1023 and seqs == list(range(total - len(seqs) + 1,
                                                                                                  total + 1)),
          (len(seqs), seqs[:2], seqs[-2:]))
    r = trace("--file", w, "--raw", "--last", "7")
    check("v3.select.last_7", [int(l.split()[0]) for l in r.stdout.decode().splitlines()] == list(range(total - 6, total + 1)))
    r = trace("--file", w, "--raw", "--since", str(total - 3))
    check("v3.select.since", [int(l.split()[0]) for l in r.stdout.decode().splitlines()] == [total - 2, total - 1, total])
    r = trace("--file", w)
    check("v3.select.header_holds", r.returncode == 0 and ("it holds the last %d)" % len(seqs)).encode() in r.stdout and
          ("%d written" % total).encode() in r.stdout, r.stdout[:200])
    o = log("off")
    r = trace("--file", o)
    check("v3.off.header_and_records", r.returncode == 0 and b"recording OFF" in r.stdout and r.stdout.count(b"\n#") == 3)
    r = trace("--file", o, "--assist")
    check("v3.off.assist_off", r.stdout == b'{"assist":1,"available":false,"reason":"off","records":[],"held":3}\n', r.stdout)
    # pcap: one frame per record; a long message whole (incl == orig == 14 + len), the ms in the microseconds
    r = trace("--file", c, "--pcap", "-")
    b, off, fr = r.stdout, 24, []
    while off + 16 <= len(b):
        ts, us, incl, orig = struct.unpack(">IIII", b[off:off + 16])
        fr.append((ts, us, incl, orig))
        off += 16 + incl
    check("v3.pcap.frames_whole", r.returncode == 0 and off == len(b) and [x[2] for x in fr] == [62, 314, 314] and
          [x[3] for x in fr] == [62, 314, 314] and [x[0] for x in fr] == [300, 301, 302], fr)
    for scen, label in (("badmagic", "bad_magic"), ("small", "too_small")):
        r = trace("--file", log(scen))
        check("v3.exit.%s_is_2" % label, r.returncode == 2 and b"not an OMCI recording" in r.stderr and r.stdout == b"",
              (r.returncode, r.stderr[-200:]))
    keep_suite(a, W, run, trace, holds)


def keep_msg(tci, mt, cls, inst, content=b"", up=False):
    """a baseline message: 48 bytes down (content to 40, 00 00 00 28, a CRC stand-in), 44 up (content to 40, 00 00 00 28)"""
    m = struct.pack(">HBBHH", tci, mt, 0x0A, cls, inst) + content
    m = m + bytes(40 - len(m)) + b"\x00\x00\x00\x28"
    return m if up else m + b"\xc1\xc2\xc3\xc4"


def keep_suite(a, W, run, trace, holds):
    """TASKS #737 (W1157): the logs omcid KEEPS (src/common/omci_keep.h), made by trace_mkring keep from a --raw recording
    (exact bytes) through omcid's own machine, read by the shipped omci_trace"""
    recs = []

    def put(t, down, m):
        recs.append((t, "down" if down else "up", m))
    put(5, 1, keep_msg(0x0010, 0x49, 256, 0, b"\x80\x00")); put(5, 0, keep_msg(0x0010, 0x29, 256, 0, b"\x00\x80\x00", up=True))
    put(70, 1, keep_msg(0x0011, 0x49, 257, 0, b"\x40\x00")); put(70, 0, keep_msg(0x0011, 0x29, 257, 0, b"\x00\x40\x00", up=True))
    put(100, 1, keep_msg(0x0012, 0x4F, 2, 0)); put(100, 0, keep_msg(0x0012, 0x2F, 2, 0, b"\x00", up=True))
    put(101, 1, keep_msg(0x0013, 0x52, 263, 0x8001, b"\x07")); put(101, 0, keep_msg(0x0013, 0x32, 263, 0x8001, b"\x03", up=True))
    put(102, 1, keep_msg(0x0014, 0x48, 148, 1, b"\x80\x00CANARYAUTH")); put(102, 0, keep_msg(0x0014, 0x28, 148, 1, b"\x03", up=True))
    put(103, 1, keep_msg(0x0015, 0x52, 263, 0x8001, b"\x07")); put(103, 0, keep_msg(0x0015, 0x32, 263, 0x8001, b"\x03", up=True))
    put(104, 1, keep_msg(0x0016, 0x49, 262, 0x8001, b"\x80\x00"))                       # no answer
    for k in range(8):
        put(105, 1, keep_msg(0x0020 + k, 0x49, 263, 0x8001, b"\x80\x00"))
        put(105, 0, keep_msg(0x0020 + k, 0x29, 263, 0x8001, b"\x00\x80\x00", up=True))
    put(200, 1, keep_msg(0x0030, 0x49, 263, 0x8001, b"\x80\x00")); put(200, 0, keep_msg(0x0030, 0x29, 263, 0x8001, b"\x00\x80\x00", up=True))
    put(300, 1, keep_msg(0x0031, 0x4F, 2, 0)); put(300, 0, keep_msg(0x0031, 0x2F, 2, 0, b"\x00", up=True))
    src = os.path.join(W, "keep_session.raw")
    with open(src, "w") as f:
        for i, (t, d, m) in enumerate(recs):
            f.write("%d %d %s %d 0x00 %s\n" % (i + 1, t, d, len(m), (m + bytes(max(0, 48 - len(m)))).hex()))
    kd = os.path.join(W, "keep")
    os.makedirs(kd)
    r = run([a.mkring, "keep", kd, src, "00"])
    if r.returncode:
        broken("trace_mkring keep rc %d: %s" % (r.returncode, r.stderr[-300:]))
    fp, lp, rp = (os.path.join(kd, n) for n in ("omci_first.log", "omci_latest.log", "omci_refused.log"))
    f = trace("--mask", "--file", fp)
    lines = f.stdout.decode().splitlines()
    seqs = [int(l.split()[0][1:]) for l in lines if l.startswith("#") and l[1:2].isdigit()]
    check("keep.first_header", f.returncode == 0 and lines and "the first provisioning since the boot" in lines[0] and
          "MIB reset at t=100s" in lines[0] and "ended: 60 s without an OLT message" in lines[0] and "0 record(s) not kept" in lines[0],
          lines[:1])
    check("keep.first_records", seqs == list(range(3, 30)), seqs)                       # #1-2 > 60 s before; #30 after the silence
    lt = trace("--mask", "--file", lp).stdout.decode().splitlines()
    check("keep.latest", lt and "the latest re-provisioning" in lt[0] and "still open" in lt[0] and
          [int(l.split()[0][1:]) for l in lt[1:] if l.startswith("#")] == [32, 33], lt[:3])
    rf = trace("--mask", "--hex", "--file", rp)
    rl = rf.stdout.decode().splitlines()
    hexes = [l.strip()[6:-1] for l in rl if l.startswith("      [hex: ") and l.endswith("]")]
    check("keep.refused_header", rf.returncode == 0 and rl and "every distinct OLT request omcid refused or did not answer" in rl[0],
          rl[:1])
    check("keep.refused_distinct", len([l for l in rl if l.startswith("#") and l[1:2].isdigit()]) == 5 and
          rl[1].startswith("#1 t=101s down") and " Test request class 263 " in rl[1] and " result 3 " in rl[3] + " ", rl[:8])
    check("keep.refused_hex_has_test_select", len(hexes) >= 1 and hexes[0] == recs[6][2].hex(), hexes[:1])
    check("keep.refused_noanswer", any(l.startswith("#5 ") and "[no answer: omcid did not answer it]" in l and "class 262" in l
                                       for l in rl), rl[-3:])
    canary = b"CANARYAUTH".hex()
    secret_lines = [l for l in rl if "class 148" in l or (l.startswith("      [hex: ") and l.endswith("[secret]"))]
    check("keep.refused_mask_hex", rf.returncode == 0 and canary not in rf.stdout.decode() and not holds(rf.stdout) and
          any(l.startswith("      [hex: ") and l.endswith(" [secret]") for l in rl), secret_lines)
    rn = trace("--hex", "--file", rp)
    check("keep.refused_unmasked_hex_marked", canary in rn.stdout.decode() and
          all(l.endswith(" [secret]") for l in rn.stdout.decode().splitlines() if canary in l), rn.stdout[-300:])
    j = trace("--json", "--file", fp)
    try:
        doc = json.loads(j.stdout)
    except ValueError as e:
        doc = {"error": str(e)}
    check("keep.json_kept", doc.get("ring", {}).get("kept") == {"kind": "first", "open": False, "ended": "quiet", "opened_s": 100,
                                                                   "not_kept": 0}, doc.get("ring"))
    r = trace("--hex", "--json", "--file", rp)
    check("keep.hex_text_only", r.returncode == 2 and b"--hex" in r.stderr, (r.returncode, r.stderr[-200:]))


if __name__ == "__main__":
    sys.exit(main())
