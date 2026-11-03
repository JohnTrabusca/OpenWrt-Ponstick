#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""protocol_model.py — model check of the redundant U-Boot env write protocol (REVIEW_RT_ENV F1; W487's model,
kept as a regression test by W493).

At every crash point of a write, do fw_env (= uenv / fw_printenv) and this unit's U-Boot 2011.12 select the same
copy, and is it OLD or NEW? Copies: index 0 = mtd1+0x0 (U-Boot's copy 1), 1 = mtd1+0x40000 (copy 2). A copy is
(crc_valid, flag, generation). Rules: fw_env.c:1532-1548 (BOOLEAN) and the U-Boot disassembly (spare mtd0
0xf844-0xf894): both CRCs good -> copy 0 only for flags (1,0), every other pair -> copy 1.

Protocols:
  fw_env         erase, write image (CRC + flag 1), obsolete old flag     — the tools/env order (and uenv before W493)
  crc_last       erase, write image with CRC erased, obsolete, program CRC — uenv_setvars since W493
  obsolete_first erase, obsolete, write image (CRC + flag 1)               — uenv's order when the new CRC is 0xFFFFFFFF
The test also runs MUTANTS of the shipped orders; each must be caught (> 0 disagreeing crash points), which is what
makes a 0 for the shipped orders a measurement and not a model that cannot see the failure.

`flash_test` (W840, TASKS #638 step 5): the free-slot test's order on top of crc_last. At every crash point — between the
slot's erase/program operations AND inside each env transaction (crc_last's own steps) — the slot U-Boot loads must hold an
intact image: select_image (committed_image, then imageN_is_valid; the DATA script is in src/flash_test/test/ft_sbx.py) on
the copy U-Boot 2011.12 selects, both without and WITH U-Boot's one-shot mailbox naming the tested slot (select_image reads
it and a warm reset keeps it; nothing of ours arms it since TASKS #670 removed the boot-once trial, the case stays: any firmware
that ran before could have). Shipped: invalidate -> erase/program... -> erase -> retire (flash_bad + invalid). Mutants:
erase before the invalidation; the running slot invalidated instead; the slot marked valid again at the end; the retirement
transaction clearing the invalid flag. Each must be caught (> 0 bad crash points).
exit 0 = shipped orders 0, fw_env 2 (the known answer), every mutant caught; 1 otherwise."""
import sys


def fwenv(c):
    (v0, f0, _), (v1, f1, _) = c
    if v0 and not v1: return 0
    if v1 and not v0: return 1
    if not v0 and not v1: return None
    if f0 == 1 and f1 == 0: return 0
    if f0 == 0 and f1 == 1: return 1
    if f0 == f1: return 0
    if f0 == 0xff: return 0
    if f1 == 0xff: return 1
    return 0


def uboot(c):
    (v0, f0, _), (v1, f1, _) = c
    if not v0 and not v1: return None
    if v0 and not v1: return 0
    if v1 and not v0: return 1
    return 0 if (f0 == 1 and f1 == 0) else 1


def steps(cur):
    tgt = 1 - cur
    def erase(s): s[tgt] = (False, 0xff, "-")
    def write_full(s): s[tgt] = (True, 1, "NEW")        # data + CRC + flag 1 in one write()
    def write_nocrc(s): s[tgt] = (False, 1, "NEW")      # CRC field left 0xFFFFFFFF
    def obsolete(s): v, f, g = s[cur]; s[cur] = (v, 0, g)
    def program_crc(s): v, f, g = s[tgt]; s[tgt] = (True, f, g)
    def write_ff_flag(s): s[tgt] = (True, 0xff, "NEW")  # mutant: image valid, flag left erased
    def program_flag(s): v, f, g = s[tgt]; s[tgt] = (v, 1, g)
    return {
        "fw_env": [erase, write_full, obsolete],
        "crc_last": [erase, write_nocrc, obsolete, program_crc],
        "obsolete_first": [erase, obsolete, write_full],
        # mutants
        "M1 crc_last: CRC before obsolete": [erase, write_nocrc, program_crc, obsolete],
        "M2 crc_last: image written with its CRC": [erase, write_full, obsolete, program_crc],
        "M3 obsolete_first: no erase first": [obsolete, write_full],
        "M4 flag-last instead of CRC-last": [erase, write_ff_flag, obsolete, program_flag],
    }


def run(name, cur, verbose):
    st = [None, None]
    st[cur] = (True, 1, "OLD")
    st[1 - cur] = (True, 0, "OLDER")
    bad = 0
    seq = steps(cur)[name]
    for i, step in enumerate([lambda s: s] + seq):
        step(st)
        a, b = fwenv(st), uboot(st)
        ga = st[a][2] if a is not None else "none"
        gb = st[b][2] if b is not None else "none"
        ok = a == b and ga in ("OLD", "NEW")
        bad += not ok
        if verbose:
            print("  %-42s cur=%d crash after step %d: fw_env->%-5s U-Boot->%-5s %s" % (name, cur, i, ga, gb, "" if ok else "DISAGREE"))
    return bad


# ---------------------------------------------------------------------------------------------- flash_test (W840)
def ft_select(env, mailbox):
    c = mailbox if mailbox is not None else env.get("committed_image")
    if c == "0" and env.get("image0_is_valid") == "0": c = "1"
    if c == "1" and env.get("image1_is_valid") == "0": c = "0"
    if env.get("image0_is_valid") == "0" and env.get("image1_is_valid") == "0": c = "_err"
    return c


def ft_steps(kind):
    """the operations of a test of slot 1 while slot 0 runs (committed 0); each env transaction expands to crc_last's steps"""
    def env_txn(changes):
        out = []
        def mk(stepname):
            def f(st):
                cur = st["cur"]
                tgt = 1 - cur
                if stepname == "erase": st["env"][tgt] = (False, 0xff, None)
                elif stepname == "write_nocrc":
                    new = dict(st["env"][cur][2]); new.update(changes); st["env"][tgt] = (False, 1, new)
                elif stepname == "obsolete":
                    v, f_, g = st["env"][cur]; st["env"][cur] = (v, 0, g)
                elif stepname == "program_crc":
                    v, f_, g = st["env"][tgt]; st["env"][tgt] = (True, f_, g); st["cur"] = tgt
            return f
        return [mk(x) for x in ("erase", "write_nocrc", "obsolete", "program_crc")]
    def slot(state):
        def f(st): st["slot"][1] = state
        return f
    inval = env_txn({"image1_is_valid": "0"})
    body = [slot("half_erased"), slot("erased"), slot("test_data"), slot("half_erased"), slot("erased")]
    retire = env_txn({"image1_is_valid": "0", "flash_bad": "image1:3"})
    if kind == "flash_test":
        return inval + body + retire
    if kind == "M5 flash_test: erase before the invalidation":
        return [slot("half_erased")] + inval + body[1:] + retire
    if kind == "M6 flash_test: the running slot invalidated":
        return env_txn({"image0_is_valid": "0"}) + body + retire
    if kind == "M7 flash_test: marked valid again at the end":
        return inval + body + env_txn({"image1_is_valid": "1"})
    if kind == "M8 flash_test: retirement clears the invalid flag":
        return inval + body + env_txn({"image1_is_valid": "1", "flash_bad": "image1:3"})
    raise KeyError(kind)


FT_KINDS = ["flash_test", "M5 flash_test: erase before the invalidation", "M6 flash_test: the running slot invalidated",
            "M7 flash_test: marked valid again at the end", "M8 flash_test: retirement clears the invalid flag"]


def ft_run(kind, mailbox, verbose):
    env0 = {"committed_image": "0", "image0_is_valid": "1", "image1_is_valid": "1"}
    st = {"cur": 0, "env": [(True, 1, dict(env0)), (True, 0, dict(env0))], "slot": {0: "image", 1: "image"}}
    bad = 0
    for i, step in enumerate([lambda s: s] + ft_steps(kind)):
        step(st)
        c = [(v, f, g) for v, f, g in st["env"]]
        u = uboot(c)
        a = fwenv(c)
        env = c[u][2] if u is not None else None
        boots = ft_select(env, mailbox) if env is not None else "_err"
        ok = u is not None and u == a and boots in ("0", "1") and st["slot"][int(boots)] == "image"
        bad += not ok
        if verbose:
            print("  %-48s mailbox=%s crash after step %2d: U-Boot boots %s (%s) %s" %
                  (kind, mailbox, i, boots, st["slot"].get(int(boots)) if boots in ("0", "1") else "-", "" if ok else "BAD"))
    return bad


def main():
    verbose = "-v" in sys.argv
    tot = {}
    for name in steps(0):
        tot[name] = sum(run(name, cur, verbose) for cur in (0, 1))
    for name, n in tot.items():
        print("  %-42s disagreeing crash points: %d" % (name, n))
    fails = []
    if tot["fw_env"] != 2:
        fails.append("BROKEN PROBE: fw_env's order must show W487's 2 disagreeing crash points, got %d" % tot["fw_env"])
    for name in ("crc_last", "obsolete_first"):
        if tot[name]:
            fails.append("%s: %d disagreeing crash points" % (name, tot[name]))
    for name in tot:
        if name.startswith("M") and tot[name] == 0:
            fails.append("mutant not caught: %s" % name)
    ft = {k: sum(ft_run(k, mb, verbose) for mb in (None, "1")) for k in FT_KINDS}
    for name, n in ft.items():
        print("  %-48s bad crash points: %d" % (name, n))
    if ft["flash_test"]:
        fails.append("flash_test: %d crash points boot a damaged slot or nothing" % ft["flash_test"])
    for name in FT_KINDS[1:]:
        if not ft[name]:
            fails.append("mutant not caught: %s" % name)
    for f in fails:
        print("FAIL " + f)
    print("protocol_model: %s" % ("FAILED" if fails else "shipped orders 0, fw_env 2, flash_test 0, all 8 mutants caught"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
