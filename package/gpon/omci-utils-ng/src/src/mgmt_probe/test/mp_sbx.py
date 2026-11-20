#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""mp_sbx.py — `omng mgmt_probe` as a PROGRAM under qemu (TASKS #604, W779).

    mp_sbx.py --sbx <mgmt_probe.sbx> --mips <mgmt_probe> --omng <omng> --qemu Q --work DIR [--only sbx,mips,schema]
    mp_sbx.py --json-only --sbx <mgmt_probe.sbx> --qemu Q --work DIR --status-json DIR   (the test-status-json fixture)

Groups (each prints PASS/FAIL <name>; the mutation runner keys on the names):
  sbx.*     the MP_SANDBOX build over synthetic inputs written here (./sbx/net_dev.<n> with its "t_ms=" clock, status,
            carrier, ifaddr, mgmt_vlan). EVERY expected verdict is recomputed by this file's own model (decide() below),
            never read back from mp_core.c. Scenarios: (a) VLAN not reaching, (b) reaches but no lease, working (leased),
            no_tx, not_o5 (O1), port_down (carrier down / admin down), no_netdev, not_configured, a window with arrivals,
            a window with none, a torn window (a counter reset), a signal mid-window ("interrupted"), a canary never echoed
  mips.*    the REAL program read-only by `qemu -strace`: O_RDONLY opens only, an AF_INET socket used ONLY for
            SIOCGIFFLAGS/SIOCGIFADDR (no SIOCSIF*), no write but fd 1, nothing created/renamed/removed; usage; the human
            summary; `omng mgmt_probe` dispatch
  schema.*  every document validates against the golden schema (status_check.py, tool mgmt_probe) with the canaries
rc 0 all passed · 1 a check failed · 2 BROKEN PROBE (a tool or input missing: nothing was measured).
LIMITS: the sandbox replaces exactly the input functions (read a view, the clock, sleep, the link); the mips group runs the
real ones but against files, not the driver or a real `host` netdev — only a fibre bench shows real frames arriving. The
RX>0 ⇒ "VLAN carried" inference rests on the IP-host port carrying only the management path (W779 §5.1): untestable here.
"""
import argparse, json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATUS_CHECK = os.path.join(HERE, "..", "..", "common", "status_check.py")
CANARY = "ZZMPCANARY5519"
results = {"fail": 0, "n": 0}


def check(name, cond, detail=""):
    results["n"] += 1
    if cond:
        print("PASS %s" % name)
    else:
        results["fail"] += 1
        print("FAIL %s %s" % (name, str(detail)[:900]))


def broken(msg):
    print("BROKEN PROBE: " + msg)
    sys.exit(2)


# ------------------------------------------------------------------------------------------------ the independent model
def decide(inp):
    """the verdict + diagnosis mp_decide() must give for these inputs (rx/tx already window-or-snapshot resolved)"""
    if not inp["configured"]:
        return "not_configured", None
    if not inp["present"]:
        return "no_netdev", None
    st = inp["state"]
    if st >= 0 and st != 5:
        return "not_o5", None
    if inp["have"] and not inp["up"]:
        return "port_down", None
    if inp["carrier_known"] and not inp["carrier"]:
        return "port_down", None
    if st < 0 and not (inp["carrier_known"] and inp["carrier"]):
        return "not_o5", None
    if inp["leased"]:
        return "working", "working"
    if inp["tx"] == 0:
        return "no_tx", None
    if inp["rx"] > 0:
        return "vlan_not_served", "b"
    return "vlan_not_reaching", "a"


# ------------------------------------------------------------------------------------------------ the sandbox inputs
def netdev_row(dev, rxb, rxp, txb, txp, t_ms, signal=None):
    """a /proc/net/dev text with lo + the device's 16-column row, the "t_ms=" clock first, a canary comment last"""
    hdr = ("Inter-|   Receive                                                |  Transmit\n"
           " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n")
    lo = "    lo: 100 2 0 0 0 0 0 0 100 2 0 0 0 0 0 0\n"
    row = "  %s: %d %d 0 0 0 0 0 0 %d %d 0 0 0 0 0 0\n" % (dev, rxb, rxp, txb, txp)
    sig = "# signal=%d\n" % signal if signal is not None else ""
    return "t_ms=%d\n" % t_ms + hdr + lo + row + sig


def write_case(root, *, configured=True, vlan=4015, state=5, present=True, dev="host",
               have=True, up=True, running=True, carrier_known=True, carrier=True,
               leased=False, ipv4="", rx0=0, tx0=0, rxb0=0, txb0=0,
               window=None, rx1=None, tx1=None, rxb1=None, txb1=None, signal=None):
    shutil.rmtree(root, ignore_errors=True)
    sbx = os.path.join(root, "sbx")
    os.makedirs(sbx)
    if present:
        open(os.path.join(sbx, "net_dev.0"), "w").write(netdev_row(dev, rxb0, rx0, txb0, tx0, 1000, signal))
        if window is not None:
            open(os.path.join(sbx, "net_dev.1"), "w").write(
                netdev_row(dev, rxb0 if rxb1 is None else rxb1, rx0 if rx1 is None else rx1,
                           txb0 if txb1 is None else txb1, tx0 if tx1 is None else tx1, 1000 + window * 1000))
    else:
        open(os.path.join(sbx, "net_dev.0"), "w").write("Inter-|\n face |\n  wan: 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0\n")
    if state is not None and state >= 0:
        open(os.path.join(sbx, "status"), "w").write(
            "spinlocks\nPLOAM[0]\ncurrent state = %d\nprevious state = 4\nloid %s\n" % (state, CANARY))
    open(os.path.join(sbx, "carrier"), "w").write(("1" if carrier else "0") + "\n") if carrier_known else None
    lk = "have=%d up=%d running=%d leased=%d ipv4=%s\n" % (int(have), int(up), int(running), int(leased), ipv4)
    open(os.path.join(sbx, "ifaddr"), "w").write(lk if have else "have=0\n")
    if configured:
        open(os.path.join(sbx, "mgmt_vlan"), "w").write("%d\n" % vlan)
    else:
        open(os.path.join(sbx, "mgmt_vlan"), "w").write("\n")


def resolved(*, configured=True, state=5, present=True, have=True, up=True, carrier_known=True, carrier=True,
             leased=False, rx0=0, tx0=0, window=None, rx1=None, tx1=None):
    """the model's input dict for these case parameters (rx/tx resolved to window delta or cumulative)"""
    if window is not None and present:
        r1, t1 = rx0 if rx1 is None else rx1, tx0 if tx1 is None else tx1
        delta_ok = r1 >= rx0 and t1 >= tx0
        rx, tx = (r1 - rx0, t1 - tx0) if delta_ok else (rx0, tx0)
    else:
        rx, tx = rx0, tx0
    return dict(configured=configured, state=state, present=present, have=have, up=up,
                carrier_known=carrier_known, carrier=carrier, leased=leased, rx=rx, tx=tx)


def qenv(extra=None):
    e = dict(os.environ)
    e.setdefault("QEMU_CPU", "34Kf")
    e.update(extra or {})
    return e


def run_sbx(a, root, *args):
    p = subprocess.run([shutil.which(a.qemu), a.sbx, "--json"] + list(args), cwd=root, capture_output=True, text=True,
                       timeout=120, env=qenv())
    try:
        return json.loads(p.stdout), p
    except ValueError:
        return None, p


def sec(d):
    return (d or {}).get("mgmt_probe") or {}


DOCS = []


def scenario(a, name, *, args=(), **kw):
    root = os.path.join(a.work, "sbx_" + name)
    write_case(root, **kw)
    mkw = {k: kw[k] for k in ("configured", "state", "present", "have", "up", "carrier_known", "carrier", "leased",
                              "rx0", "tx0", "window", "rx1", "tx1") if k in kw}
    want_v, want_d = decide(resolved(**mkw))
    full = list(args)
    if kw.get("window") is not None:
        full += ["--window", str(kw["window"] * 1000)]     # the test's `window` is in seconds; --window is ms
    d, p = run_sbx(a, root, *full)
    s = sec(d)
    check("sbx.%s" % name, d is not None and s.get("verdict") == want_v and s.get("diagnosis") == want_d,
          {"got": (s.get("verdict"), s.get("diagnosis")), "want": (want_v, want_d), "rc": p.returncode,
           "err": p.stderr[-200:]})
    check("sbx.%s.rc" % name, p.returncode == 0, (p.returncode, p.stderr[-200:]))
    if d is not None:
        DOCS.append(("sbx." + name, p.stdout))
    return d


def g_sbx(a):
    # (a) we transmit, nothing returns: VLAN not carried to us
    scenario(a, "not_reaching", tx0=10, txb0=3400, rx0=0)
    # (b) frames return, still no lease: carried, BNG not serving
    scenario(a, "not_served", tx0=10, txb0=3400, rx0=5, rxb0=1500)
    # working: an address is present
    scenario(a, "working", leased=True, ipv4="100.70.1.9", tx0=10, rx0=5)
    # our side not emitting
    scenario(a, "no_tx", tx0=0, rx0=0)
    # off fibre (O1): cannot judge
    scenario(a, "not_o5", state=1, carrier=False)
    # carrier down while O5-claimed, and admin down
    scenario(a, "port_down_carrier", carrier=False)
    scenario(a, "port_down_admin", up=False)
    # the netdev is absent
    scenario(a, "no_netdev", present=False)
    # no management VLAN configured
    scenario(a, "not_configured", configured=False)
    # a window with real arrivals -> (b)
    d = scenario(a, "window_served", window=2, tx0=100, rx0=0, tx1=105, rx1=3)
    check("sbx.window_served.delta", (sec(d).get("window") or {}).get("rx_packets") == 3 and
          (sec(d).get("window") or {}).get("delta_ok") is True, sec(d).get("window"))
    # a window with none -> (a)
    scenario(a, "window_none", window=2, tx0=100, rx0=0, tx1=104, rx1=0)
    # a torn window (rx counter reset): delta dropped, falls back to cumulative, window_torn error
    d = scenario(a, "window_torn", window=2, tx0=100, rx0=50, tx1=105, rx1=1)
    check("sbx.window_torn.err", "window_torn" in sec(d).get("errors", []) and
          (sec(d).get("window") or {}).get("delta_ok") is False, sec(d))
    # a signal raised mid-window: still a complete document, "interrupted"
    d = scenario(a, "interrupted", window=3, tx0=10, rx0=0, tx1=10, rx1=0, signal=15)
    check("sbx.interrupted", "interrupted" in sec(d).get("errors", []), sec(d).get("errors"))
    # --vlan overrides the config file (and --dev)
    root = os.path.join(a.work, "sbx_vlan_flag")
    write_case(root, configured=False, present=True, tx0=1, rx0=0)
    d, p = run_sbx(a, root, "--vlan", "4015")
    check("sbx.vlan_flag", sec(d).get("configured") is True and sec(d).get("mgmt_vlan") == 4015, sec(d))
    # the canary (planted in status) never appears in any document
    leaks = [n for n, txt in DOCS if CANARY in txt]
    check("sbx.no_echo", DOCS and not leaks, leaks)


# ------------------------------------------------------------------------------------------------ the real program
def strace_lines(err):
    return [l for l in err.splitlines() if re.match(r"^\d+ \w+\(", l)]


def g_mips(a):
    q = shutil.which(a.qemu)
    empty = os.path.join(a.work, "mips_empty")
    os.makedirs(empty, exist_ok=True)
    # read-only: --vlan avoids the uci read; the empty root has no /proc, no /sys, no `host` device
    p = subprocess.run([q, "-strace", a.mips, "--vlan", "4015", "--json"], capture_output=True, text=True, timeout=60,
                       env=qenv({"QEMU_LD_PREFIX": empty}))
    try:
        d = json.loads(p.stdout)
    except ValueError:
        d = None
    check("mips.runs", p.returncode == 0 and sec(d).get("verdict") == "no_netdev", (p.returncode, sec(d), p.stderr[-200:]))
    sl = strace_lines(p.stderr)
    opens = [l for l in sl if re.search(r" open(at)?\(", l)]
    rw = [l for l in opens if re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)", l)]
    writes = [l for l in sl if re.search(r" (write|writev|pwrite64|pwritev)\(", l) and not re.search(r" (write|writev)\(1,", l)]
    forbidden = [l for l in sl if re.search(r" (unlink|unlinkat|rename|renameat2?|mkdir|mkdirat|ftruncate64|truncate64|"
                                            r"fsync|sync|mount|umount2?|chmod|fchmod|connect|bind)\(", l)]
    ioctls = [l for l in sl if re.search(r" ioctl\(", l)]
    # only the two read-only queries (qemu -strace names them; hex fallback 0x8913/0x8915); any SIOC*S* set is forbidden
    bad_ioctl = [l for l in ioctls if not re.search(r"ioctl\(\d+,\s*(SIOCGIFFLAGS|SIOCGIFADDR|0x891[35])\b", l)]
    sockets = [l for l in sl if re.search(r" socket\(", l)]
    bad_sock = [l for l in sockets if not re.search(r"socket\((PF_INET|AF_INET|2),", l)]   # AF_INET only
    check("mips.readonly", d is not None and not rw and not writes and not forbidden and not bad_ioctl and not bad_sock,
          {"rw": rw[:2], "writes": writes[:2], "forbidden": forbidden[:2], "bad_ioctl": bad_ioctl[:2], "bad_sock": bad_sock[:2]})
    if d is not None:
        DOCS.append(("mips.runs", p.stdout))
    # W855: --help = the usage on stdout, rc 0
    p = subprocess.run([q, a.mips, "--help"], capture_output=True, text=True, timeout=30, env=qenv({"QEMU_LD_PREFIX": empty}))
    check("mips.help_rc0", p.returncode == 0 and p.stdout.startswith("usage: mgmt_probe") and not p.stderr, (p.returncode, p.stderr[:100]))
    # usage
    for args in (["--window", "999"], ["--window", "30001"], ["--window", "x"], ["--bogus"], ["--window"], ["--vlan"]):
        p = subprocess.run([q, a.mips] + args, capture_output=True, text=True, timeout=30, env=qenv({"QEMU_LD_PREFIX": empty}))
        check("mips.usage_%s" % "_".join(re.sub(r"\W", "", x) for x in args), p.returncode == 2 and not p.stdout and
              "usage: mgmt_probe" in p.stderr and ("'%s'" % args[-1]) in p.stderr.split("usage:")[0], (p.returncode, p.stdout[:80], p.stderr[:160]))
    # the human summary (no --json): plain text, exit 0, carries the verdict
    p = subprocess.run([q, a.mips, "--vlan", "4015"], capture_output=True, text=True, timeout=30,
                       env=qenv({"QEMU_LD_PREFIX": empty}))
    check("mips.text", p.returncode == 0 and p.stdout.startswith("management VLAN probe") and "verdict" in p.stdout and
          "no_netdev" in p.stdout, (p.returncode, p.stdout[:120]))
    # `omng mgmt_probe`
    if a.omng:
        p = subprocess.run([q, a.omng, "mgmt_probe", "--vlan", "4015", "--json"], capture_output=True, text=True,
                           timeout=60, env=qenv({"QEMU_LD_PREFIX": empty}))
        try:
            d = json.loads(p.stdout)
        except ValueError:
            d = None
        check("mips.omng_dispatch", p.returncode == 0 and d and d.get("tool") == "mgmt_probe", (p.returncode, p.stdout[:160]))


def g_schema(a):
    if not DOCS:
        check("schema.docs", False, "no document to validate")
        return
    for name, txt in DOCS:
        f = os.path.join(a.work, "doc_%s.json" % re.sub(r"\W", "_", name))
        open(f, "w").write(txt)
        p = subprocess.run([sys.executable, STATUS_CHECK, "--tool", "mgmt_probe", "--canary", CANARY, f],
                           capture_output=True, text=True)
        check("schema.%s" % name, p.returncode == 0, p.stdout[-500:])


def json_only(a):
    root = os.path.join(a.work, "json")
    write_case(root, tx0=10, rx0=4, rxb0=1500, txb0=3400)
    d, p = run_sbx(a, root)
    if d is None or p.returncode != 0:
        broken("the sandbox produced no document: rc %d %s" % (p.returncode, p.stderr[-300:]))
    out = os.path.join(a.status_json, "mgmt_probe")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "mgmt_probe.json"), "w").write(p.stdout)
    open(os.path.join(out, "mgmt_probe.canaries"), "w").write(CANARY + "\n")
    print("mp_sbx: wrote %s" % os.path.join(out, "mgmt_probe.json"))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sbx", required=True)
    ap.add_argument("--mips")
    ap.add_argument("--omng")
    ap.add_argument("--qemu", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--json-only", action="store_true")
    ap.add_argument("--status-json")
    a = ap.parse_args()
    for k in ("sbx", "mips", "omng", "work", "status_json"):
        if getattr(a, k):
            setattr(a, k, os.path.abspath(getattr(a, k)))
    if not shutil.which(a.qemu):
        broken("qemu %s not found" % a.qemu)
    for f in [a.sbx] + ([a.mips] if a.mips else []):
        if not os.path.isfile(f):
            broken("%s missing" % f)
    os.makedirs(a.work, exist_ok=True)
    if a.json_only:
        if not a.status_json:
            broken("--json-only needs --status-json")
        return json_only(a)
    only = set(x for x in a.only.split(",") if x)
    if not only or "sbx" in only:
        g_sbx(a)
    if not only or "mips" in only:
        if not a.mips:
            broken("--mips missing")
        g_mips(a)
    if not only or "schema" in only:
        g_schema(a)
    print("mp_sbx: %d checks, %d failed" % (results["n"], results["fail"]))
    return 1 if results["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
