#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""omcid_difffuzz.py - TASKS #375: DIFFERENTIAL fuzz of OUR omcid against stock2's. The SAME generated OMCI request sequence is
fed to stock2's shipped omcid and to OUR instrumented build (build/mips/omcid_xdiff) under qemu, on the exec-diff harness's
ONE fake driver (tools/omcid_exec_diff: Root / omcidev_core.h / the comparator xdiff + its EXPECTED-difference ledger,
imported READ-ONLY; the session runner is xsession.py). Every reply and every frame's ioctl stream is compared; each
difference is CLASSIFIED, and an UNEXPLAINED one is SHRUNK to the smallest sequence that still reproduces it.

    omcid_difffuzz.py --stock2 <rootfs> --cc <cross gcc> --ours build/mips/omcid_xdiff --work DIR
                      [--seed N] [--sequences N] [--frames N] [--mib T] [--prefix-dir DIR [--prefix-every K]]
                      [--max-shrink N] [--shrink-trials N] [--time-budget S] [--json OUT] [--replay SEQ.json]

GENERATION (deterministic from --seed; src/omcid/me_desc/omcid751_me.json = the classes, attribute sizes, R/W/S flags; the
template's instances parsed from stock2's etc/mibs/<T>): an opening MIB reset, then Creates (set-by-create images: zeros,
pointers to template / earlier-created instances, edge values), Sets (writable masks, values at / around the size), Gets /
Get current data / Get next, Deletes of what the sequence created, MIB upload (+ next), Get all alarms (+ next), Synchronize
time, Test, extended frames, AR-clear frames, short frames (expected to differ - OMCID-FIX short baseline / extended frame),
and a share of random frames. With --prefix-dir, every K-th sequence opens with a recorded OLT session (omcid_corpus.py).

CLASSIFICATION of a differing frame (first match wins):
  ledger      the harness's EXPECTED ledger absorbed it (xdiff's own ledger; reported by entry)
  fix:<name>  an OMCID-FIX (port_scoping/omcid_build/OMCID_FIXES.md) whose condition the frame meets (FIX_RULES below)
  cascade     an earlier frame on the same ME already differed (or a MIB-wide reply - upload / ONU data - after any)
  stock2-died a frame after stock2's daemon exited (its crash frame is classified by FIX_RULES, else UNEXPLAINED)
  UNEXPLAINED everything else -> shrunk: the target frame alone, then with the frames that touch its ME / class, then
              delta-debugging over the prefix (each trial = one stock2 + one ours session), within --shrink-trials
EXIT: 0 no UNEXPLAINED difference; 1 an UNEXPLAINED difference (or OUR daemon died); 2 BROKEN PROBE (no binfmt / chroot,
stock2 or ours never reached the receive loop, no frame compared).
LIMITATIONS: the harness's (README there): a STATELESS fake driver for GEM ports / table entries, qemu-user not the kernel,
stock2's own nondeterminism; plus: the sequence is fixed before it runs (no feedback from the replies), so most Creates of
deep classes fail on BOTH sides alike; one session costs ~15 s + 0.4 s per frame, so a run covers tens of sequences, not
millions; the usock server is a host thread (xsession.py).
"""
import argparse, json, os, random, re, struct, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import xsession as xs          # noqa: E402
oxd = xs.oxd

# OMCID-FIX conditions a frame can be matched on (name -> predicate(frame dict, stock2 row, ours row)). Narrow: action,
# class, instance or length, as each OMCID_FIXES.md row states it.
def _f(fr):
    b = fr["frame"]
    return {"len": len(b), "act": b[2] & 0x1f if len(b) > 2 else -1, "dev": b[3] if len(b) > 3 else -1,
            "cls": int.from_bytes(b[4:6], "big") if len(b) >= 6 else -1,
            "inst": int.from_bytes(b[6:8], "big") if len(b) >= 8 else -1,
            "clen": int.from_bytes(b[8:10], "big") if len(b) >= 10 else -1,
            # a Get / Set's attribute mask: baseline content bytes 0-1, extended 2-3 (after the length)
            "amask": (int.from_bytes(b[8:10], "big") if len(b) >= 10 and b[3] == 0x0a else
                      int.from_bytes(b[10:12], "big") if len(b) >= 12 else -1)}

FIX_RULES = [
    ("short baseline frame", lambda d: d["dev"] == 0x0a and d["len"] < 40),
    ("short extended frame", lambda d: d["dev"] == 0x0b and d["len"] >= 10 and d["len"] < 10 + d["clen"]),
    ("ip host ifname assert", lambda d: d["cls"] == 134 and d["inst"] >= 2),
    ("selfdesc instance assert", lambda d: (d["cls"] == 287 and d["inst"] != 0) or d["cls"] == 288),
    ("swdl no image buffer", lambda d: d["cls"] == 7 and d["act"] == 19),
    ("swdl no store", lambda d: d["cls"] == 7 and d["act"] in (20, 21)),
    ("swdl no activate", lambda d: d["cls"] == 7 and d["act"] == 22),
    ("swdl no commit", lambda d: d["cls"] == 7 and d["act"] == 23),
    ("reboot via omng", lambda d: d["cls"] == 256 and d["act"] == 25),
    # ONU-G attrs 10-12 below OMCC 0xA1: stock2 1 (Get) / 9 (Set of 12), ours answers / stores (2026-10-17)
    ("onu-g logical at any omcc", lambda d: d["cls"] == 256 and d["act"] in (8, 9) and d["amask"] > 0 and
     (d["amask"] & 0x0070) != 0),
    ("sysuptime", lambda d: d["cls"] == 257 and d["act"] in (9, 28)),
    ("tx level no power", lambda d: d["cls"] == 263 and d["act"] in (9, 28)),
    ("remote debug no exec", lambda d: d["cls"] == 158),
    ("getnext ext len", lambda d: d["act"] == 26 and d["dev"] == 0x0b),
    # stock2 dies (SIGSEGV in the 65528 shutdown after its init's -12 for an instance other than 0); ours answers 3
    ("loopdet create inst", lambda d: d["cls"] == 65528 and d["act"] == 4 and d["inst"] != 0),
    # reply-only: an accepted extended Test — stock2 declares content length 0, ours 1 + the result byte
    ("test ext len", lambda d: d["act"] == 18 and d["dev"] == 0x0b),
    # ioctl-only: a GEM port PMHD's shutdown (a Delete, or a Create whose init found no CTP) — stock2 resets GEM port
    # index 0's counters, ours its own gpix or none
    ("gem pmhd reset index", lambda d: d["cls"] == 267 and d["act"] in (4, 6) and not d.get("reply_differs")),
    # (no 272 rule: since 2026-10-14 ours stops after a successful GPE_CFG_GET as stock2 does; `gal cfg get fail` differs
    #  only after a FAILED GET, which the fake driver never returns — any 272 difference is UNEXPLAINED again)
]

ACT = {4: "Create", 6: "Delete", 8: "Set", 9: "Get", 11: "GetAllAlarms", 12: "GetAllAlarmsNext", 13: "MIBUpload",
       14: "MIBUploadNext", 15: "MIBReset", 18: "Test", 19: "StartSWDL", 20: "DLSection", 21: "EndSWDL", 22: "Activate",
       23: "Commit", 24: "SyncTime", 25: "Reboot", 26: "GetNext", 28: "GetCurrent", 29: "SetTable"}


# ------------------------------------------------------------------------------------------------- generation


def baseline(tci, mt, cls, inst, content, bad_mic=False):
    body = struct.pack(">HBBHH", tci, mt, 0x0a, cls, inst) + content[:32].ljust(32, b"\0") + b"\0\0\0\x28"
    mic = oxd.crc32_i363(body)
    if bad_mic:
        mic ^= 1
    return body + struct.pack(">I", mic)


def extended(tci, mt, cls, inst, content, lie=None):
    body = struct.pack(">HBBHHH", tci, mt, 0x0b, cls, inst, len(content) if lie is None else lie) + content
    return body + struct.pack(">I", oxd.crc32_i363(body))


def template_instances(path):
    out = {}
    for line in open(path, errors="replace"):
        t = line.split("#", 1)[0].split()
        if len(t) < 2:
            continue
        c = t[0].lstrip("*?")
        try:
            cls, inst = int(c, 0), int(t[1], 0)
        except ValueError:
            continue
        out.setdefault(cls, []).append(inst)
    return out


class Gen:
    def __init__(self, seed, model, tinst):
        self.r = random.Random(seed)
        self.m = model
        self.tinst = {c: list(v) for c, v in tinst.items()}
        self.created = []
        self.tci = 0x100

    def ntci(self):
        self.tci = (self.tci + 1) & 0xffff or 1
        return self.tci

    def ptr(self):
        r = self.r
        pool = [i for v in self.tinst.values() for i in v] + [i for _, i in self.created]
        if pool and r.random() < 0.75:
            return r.choice(pool)
        return r.choice([0, 1, 0xff, 0x100, 0x101, 0x8001, 0xfffe, 0xffff, r.randrange(65536)])

    def value(self, size):
        r = self.r
        if size == 2 and r.random() < 0.6:
            return struct.pack(">H", self.ptr())
        if size == 1 and r.random() < 0.7:
            return bytes([r.randrange(4) if r.random() < 0.7 else r.randrange(256)])
        k = r.random()
        if k < 0.35:
            return bytes(size)
        if k < 0.6:
            return bytes([r.choice([0xff, 0x7f, 0x80, 1])]) * size
        return bytes(r.randrange(256) for _ in range(size))

    def attrs(self, cls):
        return self.m.get(str(cls), {}).get("attrs", [])

    def frame(self):
        r = self.r
        kind = r.random()
        classes = [int(c) for c in self.m]
        if kind < 0.03:                                   # random bytes
            n = r.choice([48, r.randrange(8, 60)])
            b = bytearray(r.randrange(256) for _ in range(n))
            if n > 3:
                b[3] = r.choice([0x0a, 0x0b])
            tci = int.from_bytes(b[:2], "big")
            return {"frame": bytes(b), "tci": tci, "expect_reply": False, "label": "random"}
        if kind < 0.06:                                   # a short baseline frame (OMCID-FIX short baseline frame)
            b = baseline(self.ntci(), 0x49, 256, 0, b"\x80\x00")[:r.randrange(10, 40)]
            return {"frame": b, "tci": self.tci, "expect_reply": False, "label": "short"}
        act = r.choices([4, 6, 8, 9, 28, 26, 11, 12, 13, 14, 24, 18, 29, 15],
                        weights=[18, 8, 22, 18, 5, 4, 2, 2, 2, 3, 2, 2, 3, 1])[0]
        ext = r.random() < 0.15
        if act == 4:
            cands = [c for c in classes if any(a["prop"][2] == "S" for a in self.attrs(c))]
            cls = r.choice(cands)
            inst = r.choice([r.randrange(1, 16), 0x100 + r.randrange(16), 0x8001, r.randrange(65536)])
            content = b"".join(self.value(a["size"]) for a in self.attrs(cls) if a["prop"][2] == "S")
            self.created.append((cls, inst))
            mt, label = 4, "Create %d/0x%x" % (cls, inst)
        elif act == 6:
            if self.created and r.random() < 0.8:
                cls, inst = self.created.pop(r.randrange(len(self.created)))
            else:
                cls = r.choice(classes)
                inst = r.choice(self.tinst.get(cls, [0]))
            content, mt, label = b"", 6, "Delete %d/0x%x" % (cls, inst)
        elif act in (8, 9, 28, 26, 29):
            pool = [(c, i) for c, v in self.tinst.items() for i in v] + self.created
            cls, inst = r.choice(pool) if pool and r.random() < 0.9 else (r.choice(classes), r.randrange(65536))
            at = self.attrs(cls)
            if act in (8, 29):
                w = [a for a in at if a["prop"][1] == "W"]
                sel = [a for a in w if r.random() < 0.4] or (w[:1] if w else [])
                mask = 0
                for a in sel:
                    mask |= 0x8000 >> (a["n"] - 1)
                if r.random() < 0.1:
                    mask = r.randrange(65536)
                content = struct.pack(">H", mask)
                for a in sorted(sel, key=lambda a: a["n"]):
                    sz = a["size"] if r.random() < 0.9 else max(0, a["size"] + r.choice([-1, 1, 2]))
                    content += self.value(sz)
            else:
                mask = 0
                for a in at:
                    if r.random() < 0.3:
                        mask |= 0x8000 >> (a["n"] - 1)
                if r.random() < 0.1:
                    mask = r.choice([0xffff, r.randrange(65536)])
                content = struct.pack(">H", mask or 0x8000)
                if act == 26:
                    content += struct.pack(">H", r.choice([0, 1, 2, r.randrange(300)]))
            mt, label = act, "%s %d/0x%x" % (ACT[act], cls, inst)
            if act == 29:
                ext = True
        elif act in (11, 13, 15):
            cls, inst = 2, 0
            content = bytes([r.randrange(2)]) if act == 11 else b""
            mt, label = act, ACT[act]
        elif act in (12, 14):
            cls, inst = 2, 0
            content = struct.pack(">H", r.choice([0, 1, 2, 3, r.randrange(300)]))
            mt, label = act, ACT[act]
        elif act == 24:
            cls, inst = 256, 0
            content = struct.pack(">HBBBBB", r.choice([2026, 0, 65535]), r.randrange(14), r.randrange(33),
                                  r.randrange(25), r.randrange(61), r.randrange(61))
            mt, label = act, "SyncTime"
        else:                                             # Test
            cls = r.choice([256, 263, 6])
            inst = r.choice(self.tinst.get(cls, [0]) or [0])
            content = bytes([r.choice([7, 7, 0, r.randrange(256)])])
            mt, label = act, "Test %d/0x%x" % (cls, inst)
        ar = r.random() > 0.03
        mtb = mt | (0x40 if ar else 0)
        tci = self.ntci()
        f = extended(tci, mtb, cls, inst, content) if ext else baseline(tci, mtb, cls, inst, content, r.random() < 0.02)
        return {"frame": f, "tci": tci, "expect_reply": ar, "label": label + (" ext" if ext else "") + ("" if ar else " AR=0")}

    def sequence(self, n):
        f = [{"frame": baseline(1, 0x4f, 2, 0, b""), "tci": 1, "expect_reply": True, "label": "MIBReset"}]
        while len(f) < n:
            f.append(self.frame())
        return f


# ------------------------------------------------------------------------------------------------- running
class Runner:
    def __init__(self, a, work):
        self.a = a
        self.work = work
        self.build = oxd.Build(a.cc, os.path.join(work, "build"))
        self.abi = oxd.load_abi(a.abi_dir)
        self.n = 0
        self.sessions = 0

    def pair(self, frames, tag):
        """stock2 then ours on the same frames; returns (xdiff result, stock2 res, ours res)"""
        self.n += 1
        h = xs.harness_args(mib=self.a.mib, stock2=self.a.stock2)
        wdir = os.path.join(self.work, "%s_%03d" % (tag, self.n))
        os.makedirs(wdir, exist_ok=True)
        ra_root, ra = xs.session(h, self.build, wdir, frames, "stock2")
        rb_root, rb = xs.session(h, self.build, wdir, frames, "ours", ours=self.a.ours)
        self.sessions += 2
        if not ra["loop"] or not rb["loop"]:
            return None, ra, rb
        led = oxd.ledger_new()
        x = oxd.xdiff(ra, ra_root, rb, rb_root, frames, self.abi, verbose=False, ledger=led)
        x["ledger"] = led
        return x, ra, rb


def result_of(hexreply):
    if not hexreply:
        return None
    b = bytes.fromhex(hexreply)
    return b[10] if b[3] == 0x0b and len(b) > 10 else (b[8] if len(b) > 8 else None)


def classify(frames, x, ra, rb):
    """each differing frame -> (class, detail); the cascade state is per (class, instance)"""
    out = []
    tainted, any_diff = set(), False
    died_a = len(ra["frames"]) - 1 if (ra["frames"] and "exited" in (ra.get("stopped") or "")) else None
    for row in x["frames"]:
        k = row["k"]
        d = _f(frames[k])
        diff_reply = not row["reply_equal"]
        diff_io = row["ioctls_equal"] is False
        if not diff_reply and not diff_io:
            continue
        d["reply_differs"] = diff_reply
        sig = {"k": k, "label": frames[k].get("label", ""), "act": d["act"], "cls": d["cls"], "inst": d["inst"],
               "reply_differs": diff_reply, "ioctls_differ": diff_io,
               "stock2_result": result_of(row.get("reply_stock2")), "ours_result": result_of(row.get("reply_ours"))}
        if row.get("ledgered"):
            cl = "ledger:" + row["ledgered"]
        elif died_a is not None and k > died_a:
            cl = "stock2-died"
        else:
            cl = next(("fix:" + n for n, p in FIX_RULES if p(d)), None)
            if not cl and ((d["cls"], d["inst"]) in tainted or (any_diff and d["act"] in (13, 14, 11, 12)) or
                           (any_diff and d["cls"] == 2)):
                cl = "cascade"
            if not cl:
                cl = "UNEXPLAINED"
        tainted.add((d["cls"], d["inst"]))
        any_diff = True
        sig["class"] = cl
        out.append(sig)
    if died_a is not None:
        d = _f(frames[died_a])
        cl = next(("fix:" + n for n, p in FIX_RULES if p(d)), "UNEXPLAINED")
        out.append({"k": died_a, "label": frames[died_a].get("label", ""), "act": d["act"], "cls": d["cls"], "inst": d["inst"],
                    "class": cl, "stock2_died": True})
    return out


def same_sig(a, b):
    return all(a.get(k) == b.get(k) for k in ("act", "cls", "reply_differs", "ioctls_differ", "stock2_result", "ours_result"))


def shrink(run, frames, target, budget):
    """the smallest sequence (opening MIB reset kept) whose LAST frame differs with target's signature"""
    k = target["k"]
    tries = []

    def trial(idx):
        if len(tries) >= budget:
            return False
        seq = [frames[i] for i in idx]
        x, ra, rb = run.pair(seq, "shrink")
        ok = False
        if x:
            cl = classify(seq, x, ra, rb)
            ok = any(c["k"] == len(seq) - 1 and same_sig(c, target) for c in cl)
        tries.append((len(idx), ok))
        return ok
    cand = [0, k]
    if trial(cand):
        return cand, tries
    same = [i for i in range(1, k) if _f(frames[i])["cls"] == target["cls"] and _f(frames[i])["inst"] == target["inst"]]
    cand = [0] + same + [k]
    if same and trial(cand):
        best = cand
    else:
        best = list(range(0, k + 1))
    # ddmin over the middle (keep 0 and k)
    mid = best[1:-1]
    chunk = max(1, len(mid) // 2)
    while mid and chunk >= 1 and len(tries) < budget:
        i, reduced = 0, False
        while i < len(mid) and len(tries) < budget:
            t = mid[:i] + mid[i + chunk:]
            if trial([0] + t + [k]):
                mid, reduced = t, True
            else:
                i += chunk
        if not reduced:
            if chunk == 1:
                break
            chunk //= 2
    return [0] + mid + [k], tries


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stock2", required=True)
    ap.add_argument("--cc", required=True)
    ap.add_argument("--ours", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--seed", type=int, default=375)
    ap.add_argument("--sequences", type=int, default=4)
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--mib", default=oxd.DEFAULT_MIB)
    ap.add_argument("--prefix-dir", default="")
    ap.add_argument("--prefix-every", type=int, default=0)
    ap.add_argument("--max-shrink", type=int, default=2, help="UNEXPLAINED root differences to shrink (each costs trials)")
    ap.add_argument("--shrink-trials", type=int, default=6)
    ap.add_argument("--time-budget", type=float, default=600, help="stop starting new sequences after S seconds")
    ap.add_argument("--abi-dir", default=os.path.join(HERE, "..", "..", "..", "port_scoping", "oracle_751"))
    ap.add_argument("--trace-dec", default=os.path.join(HERE, "..", "..", "src", "trace", "trace_dec.c"))
    ap.add_argument("--model", default=os.path.join(HERE, "..", "..", "src", "omcid", "me_desc", "omcid751_me.json"))
    ap.add_argument("--json", default="")
    ap.add_argument("--replay", default="", help="a sequence JSON written by an earlier run (its frames, hex)")
    ap.add_argument("--shrink-from", default="", help="a --json report of an earlier run: shrink its UNEXPLAINED roots (from "
                    "--skip-roots on, at most --max-shrink of them) without re-running its sequences")
    ap.add_argument("--skip-roots", type=int, default=0)
    a = ap.parse_args()
    t0 = time.time()
    try:
        oxd.image_box.precheck()            # the sessions' image box (xsession: oxd.box_of; W929)
    except oxd.image_box.BoxBroken as e:
        print("omcid_difffuzz: BROKEN PROBE: the image box: %s" % e)
        return 2
    oxd.check_ours_elf(a.ours)              # exits 2 (BROKEN PROBE) for an uninstrumented / wrong ELF
    oxd.TT = oxd.TraceTable(a.trace_dec)
    model = json.load(open(a.model))["classes"]
    tpath = os.path.join(a.stock2, "etc", "mibs", a.mib)
    if not os.path.isfile(tpath):
        print("omcid_difffuzz: BROKEN PROBE: no template %s" % tpath)
        return 2
    tinst = template_instances(tpath)
    os.makedirs(a.work, exist_ok=True)
    run = Runner(a, a.work)
    prefixes = sorted(os.path.join(a.prefix_dir, f) for f in os.listdir(a.prefix_dir) if f.endswith(".txt")) \
        if a.prefix_dir else []
    report = {"seed": a.seed, "sequences": [], "unexplained": [], "classes": {}}
    seqs = []
    if a.shrink_from:
        prev = json.load(open(a.shrink_from))
        todo = [u for u in prev["unexplained"] if u.get("diff")][a.skip_roots:a.skip_roots + a.max_shrink]
        for u in todo:
            sj = json.load(open(u.get("seq_file") or u.get("file")))
            seq = [{"frame": bytes.fromhex(f["frame"]), "tci": f["tci"], "expect_reply": f.get("expect_reply", True),
                    "label": f.get("label", "")} for f in sj["frames"]]
            c = u["diff"]
            idx, tries = shrink(run, seq, c, a.shrink_trials)
            ok = any(t[1] for t in tries)
            mp = os.path.join(a.work, "minimal_%s_k%d.json" % (re.sub(r"\W+", "_", c["label"])[:30], c["k"]))
            json.dump({"frames": [{"frame": seq[i]["frame"].hex(), "tci": seq[i]["tci"],
                                   "expect_reply": seq[i].get("expect_reply", True), "label": seq[i].get("label", "")}
                                  for i in idx], "target": c, "tries": tries, "reproduced": ok}, open(mp, "w"), indent=1)
            print("SHRUNK k%d %-30s stock2 %s ours %s%s%s: %d -> %d frame(s) %s (%s) -> %s" % (
                c["k"], c["label"][:30], c.get("stock2_result"), c.get("ours_result"),
                " [reply]" if c.get("reply_differs") else "", " [ioctls]" if c.get("ioctls_differ") else "",
                c["k"] + 1, len(idx), "REPRODUCED" if ok else "not reproduced within the trials",
                ", ".join("%d:%s" % t for t in tries), mp))
            report["unexplained"].append({"diff": c, "minimal": mp, "minimal_frames": len(idx), "tries": tries,
                                          "reproduced": ok})
        if a.json:
            json.dump(report, open(a.json, "w"), indent=1, default=str)
        return 1 if report["unexplained"] else 0
    if a.replay:
        d = json.load(open(a.replay))
        seqs = [[{"frame": bytes.fromhex(f["frame"]), "tci": f["tci"], "expect_reply": f.get("expect_reply", True),
                  "label": f.get("label", "")} for f in d["frames"]]]
    else:
        for s in range(a.sequences):
            g = Gen(a.seed * 1000 + s, model, tinst)
            seq = g.sequence(a.frames)
            if prefixes and a.prefix_every and s % a.prefix_every == a.prefix_every - 1:
                pf = prefixes[(s // a.prefix_every) % len(prefixes)]
                pre = []
                for line in open(pf):
                    if line.startswith("O "):
                        b = bytes.fromhex(line.split()[2])
                        pre.append({"frame": b, "tci": int.from_bytes(b[:2], "big"), "expect_reply": bool(b[2] & 0x40),
                                    "label": "prefix " + os.path.basename(pf)})
                seq = pre + seq[1:]
            seqs.append(seq)
    nframes = ncompared = 0
    roots = []
    for si, seq in enumerate(seqs):
        if time.time() - t0 > a.time_budget:
            print("time budget reached: %d of %d sequences run" % (si, len(seqs)))
            break
        x, ra, rb = run.pair(seq, "seq")
        if x is None:
            print("seq %d: BROKEN PROBE - a daemon never reached its loop (stock2 %s, ours %s)" % (si, ra["loop"], rb["loop"]))
            return 2
        cl = classify(seq, x, ra, rb)
        nframes += len(seq)
        ncompared += x["frames_both"]
        sj = {"frames": [{"frame": f["frame"].hex(), "tci": f["tci"], "expect_reply": f.get("expect_reply", True),
                          "label": f.get("label", "")} for f in seq]}
        sp = os.path.join(a.work, "sequence_%02d.json" % si)
        json.dump(sj, open(sp, "w"))
        ours_died = rb.get("stopped") and "exited" in rb["stopped"]
        info = {"seq": si, "file": sp, "frames": len(seq), "both": x["frames_both"], "reply_diffs": x["reply_diffs"],
                "ioctl_diffs": x["ioctl_diffs"], "startup_equal": x["startup"]["equal"], "stock2_stopped": ra.get("stopped"),
                "ours_stopped": rb.get("stopped"), "ledger_hits": {k: v for k, v in x["ledger"]["hits"].items() if v},
                "diffs": cl}
        report["sequences"].append(info)
        print("seq %d: %d frames (%d compared): replies differ %d, frames' ioctls differ %d; startup %s; stock2 %s; ours %s"
              % (si, len(seq), x["frames_both"], x["reply_diffs"], x["ioctl_diffs"],
                 "equal" if x["startup"]["equal"] else "DIFFERS", ra.get("stopped") or "ran to the end",
                 rb.get("stopped") or "ran to the end"))
        for c in cl:
            report["classes"][c["class"]] = report["classes"].get(c["class"], 0) + 1
            print("   k%-3d %-34s %-24s stock2 %s ours %s%s%s" % (c["k"], c["label"][:34], c["class"], c.get("stock2_result"),
                  c.get("ours_result"), " [reply]" if c.get("reply_differs") else "", " [ioctls]" if c.get("ioctls_differ") else ""))
            if c["class"] == "UNEXPLAINED" and not any(same_sig(c, r[1]) for r in roots):
                roots.append((seq, c, sp))
        if ours_died:
            report["unexplained"].append({"seq": si, "what": "OUR daemon exited: %s" % rb["stopped"], "file": sp})
    if not ncompared:
        print("omcid_difffuzz: BROKEN PROBE: no frame was compared")
        return 2
    for seq, c, sp in roots[:a.max_shrink]:
        if time.time() - t0 > a.time_budget * 1.5:
            report["unexplained"].append({"seq_file": sp, "diff": c, "minimal": None, "note": "not shrunk (time budget)"})
            continue
        idx, tries = shrink(run, seq, c, a.shrink_trials)
        mp = os.path.join(a.work, "minimal_%s_k%d.json" % (re.sub(r"\W+", "_", c["label"])[:30], c["k"]))
        json.dump({"frames": [{"frame": seq[i]["frame"].hex(), "tci": seq[i]["tci"],
                               "expect_reply": seq[i].get("expect_reply", True), "label": seq[i].get("label", "")}
                              for i in idx], "target": c, "tries": tries}, open(mp, "w"), indent=1)
        print("SHRUNK k%d %s: %d -> %d frame(s) in %d trial(s) (%s) -> %s" % (c["k"], c["label"], c["k"] + 1, len(idx),
              len(tries), ", ".join("%d:%s" % t for t in tries), mp))
        report["unexplained"].append({"seq_file": sp, "diff": c, "minimal": mp, "minimal_frames": len(idx), "tries": tries})
    for seq, c, sp in roots[a.max_shrink:]:
        report["unexplained"].append({"seq_file": sp, "diff": c, "minimal": None, "note": "not shrunk (--max-shrink)"})
    print("omcid_difffuzz: %d sequence(s), %d frames fed, %d compared, %d sessions, %.0f s; differences by class: %s; "
          "UNEXPLAINED roots: %d" % (len(report["sequences"]), nframes, ncompared, run.sessions, time.time() - t0,
                                     json.dumps(report["classes"], sort_keys=True), len(report["unexplained"])))
    if a.json:
        json.dump(report, open(a.json, "w"), indent=1, default=str)
    return 1 if report["unexplained"] else 0


if __name__ == "__main__":
    sys.exit(main())
