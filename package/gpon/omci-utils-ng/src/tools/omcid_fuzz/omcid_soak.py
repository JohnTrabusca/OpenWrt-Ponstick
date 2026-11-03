#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""omcid_soak.py - TASKS #375: does OUR omcid leak over a long life? A whole recorded OLT session (default: the longest usable
tester recording, its downstream requests from the first MIB reset on, encoded by the exec-diff harness's omci_encode.py) is
fed N times back to back to ONE daemon process under qemu - each loop opens with the recording's own MIB reset, as an OLT
re-ranging would - and the daemon's process is sampled at every loop boundary (and every --every frames): VmRSS, VmHWM and
the open fds of its qemu process (/proc/<pid>/status, /proc/<pid>/fd; the pid is the daemon's own: xsession.py). A leak
shows as growth from loop to loop; loop 1 is the warm-up (first-touch of the static MIB / pools), so the verdict compares
loops 2..N.

    omcid_soak.py --stock2 <rootfs> --cc <cross gcc> --ours build/mips/omcid_xdiff --work DIR [--loops N]
                  [--recording <tester dir>/run-omci_trace.scrubbed.txt] [--mib T] [--also-stock2] [--every 100]
                  [--frame-quiet S] [--rss-slack-kb 64] [--json OUT]

VERDICT: GROWTH when, over loops 2..N, the fd count rises at all or the GUEST's RSS (the mappings inside qemu's 4-GiB guest
window, xsession.guest_rss; the process VmRSS when that cannot be located) rises by more than --rss-slack-kb per loop on
average AND ends higher than it started; also the answered-frame count per loop must be stable (a loop that stops answering is
not a soak). --also-stock2 runs stock2's daemon the same way first (its curve = the reference).
CONTROL: --control-inflate-kb K adds K kB per loop to every sample (the verdict's positive control: GROWTH, rc 1).
EXIT: 0 no growth; 1 GROWTH (or the daemon exited / stopped answering); 2 BROKEN PROBE (no recording / encoder failure / the
daemon never reached its loop / /proc of the daemon unreadable).
LIMITATIONS: qemu-user's RSS includes qemu's own memory (its TB cache grows with code coverage, not with a leak - hence the
warm-up loop and the slack); a static musl daemon whose MIB is a fixed pool cannot show heap growth there - what can grow is
the libc heap of the helpers it spawns (none persist), fds, and stack-held tables; the fake driver is stateless (the harness's
limitation), so a GEM-port / table leak in the DRIVER is invisible here (the host fuzzer's storm checks own that axis).
"""
import argparse, glob, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import xsession as xs          # noqa: E402
oxd = xs.oxd


def frames_of(recording, work, mib_snapshot=None):
    sys.path.insert(0, os.path.join(HERE, "..", "omcid_exec_diff"))
    import omci_encode as oe
    os.makedirs(os.path.join(work, "enc"), exist_ok=True)
    helper = oe.Helper(None, os.path.join(work, "enc"))
    enc = oe.Encoder(oe.Model(), helper, recording, mib_snapshot or oe.find_mib(recording), rendered_dir=work)
    ef = enc.encode_all()
    resets = [i for i, f in enumerate(ef) if f.get("act") == 15]
    if not resets:
        return None
    return [{"frame": f["frame"], "tci": f["tci"], "expect_reply": bool(f["frame"][2] & 0x40), "label": "#%d" % f["rec_seq"]}
            for f in ef[resets[0]:] if f["frame"] is not None]


def run_side(a, build, work, base, tag, ours):
    h = xs.harness_args(mib=a.mib, stock2=a.stock2, frame_quiet=a.frame_quiet, max_silent=0, frame_timeout=8.0)
    frames, n = [], len(base)
    tci = 1
    for loop in range(a.loops):
        for f in base:
            # a fresh TCI per frame so a reply is matched to THIS loop's request (the content is the recording's)
            b = bytearray(f["frame"])
            b[0:2] = tci.to_bytes(2, "big")
            b = bytes(b)
            if b[3] == 0x0a and len(b) >= 48:
                b = b[:44] + oxd.crc32_i363(b[:44]).to_bytes(4, "big")
            elif b[3] == 0x0b:
                cl = int.from_bytes(b[8:10], "big")
                b = b[:10 + cl] + oxd.crc32_i363(b[:10 + cl]).to_bytes(4, "big")
            frames.append({"frame": b, "tci": tci, "expect_reply": f["expect_reply"], "label": "loop%d %s" % (loop, f["label"])})
            tci = tci % 0xffff + 1
    samples = []

    def on_frame(k, res, pid):
        if (k + 1) % n == 0 or (a.every and k % a.every == 0):
            s = xs.proc_sample(pid)
            samples.append({"k": k, "loop": k // n, "end_of_loop": (k + 1) % n == 0, "t": time.time(),
                            "answered": sum(1 for f in res["frames"][k - (k % n):k + 1] if f["reply"]),
                            "proc": s})
    t0 = time.time()
    root, res = xs.session(h, build, work, frames, tag, ours=ours, sample=True, on_frame=on_frame)
    return res, samples, time.time() - t0


def verdict(samples, loops, slack):
    ends = [s for s in samples if s["end_of_loop"] and s["proc"]]
    if len(ends) < 3:
        return "BROKEN", "fewer than 3 loop-end samples (%d)" % len(ends)
    use_guest = all(s["proc"][3] is not None for s in ends)
    rs = [s["proc"][3] if use_guest else s["proc"][0] for s in ends[1:]]   # loops 2..N: the guest's RSS when measurable
    fds = [s["proc"][2] for s in ends[1:]]
    ans = [s["answered"] for s in ends]
    per = (rs[-1] - rs[0]) / max(1, len(rs) - 1)
    why = []
    if fds[-1] > fds[0]:
        why.append("fds %d -> %d" % (fds[0], fds[-1]))
    if per > slack and rs[-1] > rs[0]:
        why.append("%s RSS +%.0f kB/loop (%d -> %d kB)" % ("guest" if use_guest else "process", per, rs[0], rs[-1]))
    if len(set(ans)) > 1:
        why.append("answered per loop varies: %s" % ans)
    return ("GROWTH" if why else "STABLE"), "; ".join(why) or "%s RSS %d -> %d kB (loops 2..%d), fds %d -> %d" % (
        "guest" if use_guest else "process", rs[0], rs[-1], len(ends), fds[0], fds[-1])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stock2", required=True)
    ap.add_argument("--cc", required=True)
    ap.add_argument("--ours", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--loops", type=int, default=5)
    ap.add_argument("--recording", default="")
    ap.add_argument("--tester-logs", default=os.path.join(HERE, "..", "..", "..", "port_scoping", "tester_logs"))
    ap.add_argument("--mib", default="")
    ap.add_argument("--also-stock2", action="store_true")
    ap.add_argument("--every", type=int, default=0)
    ap.add_argument("--frame-quiet", type=float, default=0.0, help="per-frame driver quiet wait (0: the soak needs no "
                    "per-frame ioctl attribution)")
    ap.add_argument("--rss-slack-kb", type=float, default=64)
    ap.add_argument("--trace-dec", default=os.path.join(HERE, "..", "..", "src", "trace", "trace_dec.c"))
    ap.add_argument("--json", default="")
    ap.add_argument("--control-inflate-kb", type=float, default=0, help="VERDICT CONTROL: add this many kB x loop to every "
                    "measured RSS (synthetic growth) - the verdict must then say GROWTH, rc 1")
    a = ap.parse_args()
    oxd.check_ours_elf(a.ours)
    oxd.TT = oxd.TraceTable(a.trace_dec)
    os.makedirs(a.work, exist_ok=True)
    rec = a.recording
    if not rec:
        # the longest usable recording: the most downstream requests after its first MIB reset
        best = None
        for r in sorted(glob.glob(os.path.join(a.tester_logs, "*", "run-omci_trace.scrubbed.txt"))):
            try:
                fr = frames_of(r, os.path.join(a.work, "probe"))
            except Exception:
                fr = None
            if fr and (best is None or len(fr) > len(best[1])):
                best = (r, fr)
        if not best:
            print("omcid_soak: BROKEN PROBE: no usable recording under %s" % a.tester_logs)
            return 2
        rec, base = best
    else:
        base = frames_of(rec, os.path.join(a.work, "probe"))
        if not base:
            print("omcid_soak: BROKEN PROBE: %s holds no MIB reset" % rec)
            return 2
    if not a.mib:
        sys.path.insert(0, HERE)
        import omcid_corpus
        a.mib = omcid_corpus.template_of(os.path.dirname(rec))[0]
    print("soak: %s, %d frames per loop (from its first MIB reset), template %s, %d loops" % (
        os.path.basename(os.path.dirname(rec)), len(base), a.mib, a.loops))
    build = oxd.Build(a.cc, os.path.join(a.work, "build"))
    out = {"recording": rec, "frames_per_loop": len(base), "loops": a.loops, "mib": a.mib, "sides": {}}
    rc = 0
    sides = (["stock2"] if a.also_stock2 else []) + ["ours"]
    for tag in sides:
        res, samples, secs = run_side(a, build, a.work, base, tag, a.ours if tag == "ours" else None)
        if not res["loop"]:
            print("omcid_soak: BROKEN PROBE: %s never reached its receive loop" % tag)
            return 2
        if a.control_inflate_kb:
            for s in samples:
                if s["proc"]:
                    p = list(s["proc"])
                    p[0] = int(p[0] + a.control_inflate_kb * s["loop"])
                    if p[3] is not None:
                        p[3] = int(p[3] + a.control_inflate_kb * s["loop"])
                    s["proc"] = tuple(p)
        v, why = verdict(samples, a.loops, a.rss_slack_kb)
        print("%s: %.0f s, %d frames fed, stopped: %s" % (tag, secs, len(res["frames"]), res.get("stopped") or "no"))
        print("   loop  answered  VmRSS kB  VmHWM kB  fds  guest RSS kB")
        for s in samples:
            if s["end_of_loop"]:
                p = s["proc"] or ("?", "?", "?", "?")
                print("   %4d  %8d  %8s  %8s  %3s  %12s" % (s["loop"] + 1, s["answered"], p[0], p[1], p[2], p[3]))
        print("   VERDICT %s: %s" % (v, why))
        out["sides"][tag] = {"seconds": secs, "stopped": res.get("stopped"), "samples": samples, "verdict": v, "why": why}
        if v == "BROKEN":
            return 2
        if tag == "ours" and (v == "GROWTH" or (res.get("stopped") and "exited" in res["stopped"])):
            rc = 1
    if a.json:
        json.dump(out, open(a.json, "w"), indent=1, default=str)
    return rc


if __name__ == "__main__":
    sys.exit(main())
