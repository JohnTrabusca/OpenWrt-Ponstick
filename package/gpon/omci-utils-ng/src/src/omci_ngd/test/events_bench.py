#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""events_bench.py — omci_ngd's driver-event subscription (task #452 step 2d, W486) on a REAL unit. BENCH SPARE ONLY.

What a fibre-less unit can show (the rest needs an OLT — see IMPL_STATUS_HUB.md §9.8):
  · the SHIPPED omci_ngd, in a throwaway chroot (/tmp/ngdbench, own /var/run/omci-ng: no collision with a running
    omci_ngd or omcid), opens the REAL /dev/onu0 and /dev/optic0 (the two device nodes and /dev/log are bind-mounted
    as single files into the chroot; nothing else of /dev is visible), subscribes, and publishes events.json;
  · the driver keeps our mask (0x37e1ee) and sizes our ONU FIFO at 4 KiB; the optic handle is enabled;
  · the timeline's first entry is the unit's PLOAM state (compared with `onu ploamsg`);
  · the optic BOSA servo tick arrives and servo_active is true (if the optic FSM is in RUN in BOSA mode);
  · `optic bosaasc` (bosa_alarm_status_clear) announces a CLEAR for each latched optic alarm and the measurement
    re-latches it (e.g. loss_of_signal on a fibre-less unit): the alarms ring shows the edges;
  · cost on the 34Kc: CPU time and voluntary context switches of the daemon over 30 s, VmRSS;
  · no new "FIFO[device] overflow" kernel line during the run (the oracle prints one per lost clone, and stock's monitor
    reboots after 25 — our handle must never be the cause); the stall guardian runs and never had to act;
  · --inject (OPTIONAL, the orchestrator's call): `onu onudea` puts synthetic elements in EVERY subscribed FIFO — an
    id-15 element (no other consumer known) and three upstream PLOAM Password elements carrying a planted canary.
    ⚠ omcid gets them too if its mask has bit 2 (not measured: omcid's ELF has no section headers). The check: the
    Password entries are marked secret and the canary is in no file under the chroot and in no syslog line.
  · --long: also wait (up to 16 min) for a 15-minute interval_end entry.

  events_bench.py --host 192.168.1.10 [--inject] [--long] [--ssh-opt ...]     rc 0 pass · 1 a check failed · 2 broken
  events_bench.py --print-script                                                print the remote script (review / sh -n)

Nothing outside /tmp/ngdbench is written; the bind mounts are removed by a trap, and the tree is deleted only if
/proc/mounts shows no mount under it any more (else STILL_MOUNTED is reported and nothing is deleted).
"""
import argparse, json, os, re, subprocess, sys, tempfile

TOP = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
BIN = os.path.join(TOP, "build", "mips", "omci_ngd")
sys.path.insert(0, os.path.join(TOP, "src", "common"))
CANARY = "PWBENCH123"          # 10 bytes, never a real password
MASK = 0x0037E1EE


def remote_script(inject, long_wait):
    hexpw = " ".join("%02x" % b for b in CANARY.encode())
    inj = f"""
onu onudea 15 >/dev/null 2>&1 || echo INJECT15_FAILED
for i in 1 2 3; do onu onudea 2 03 02 {hexpw} >/dev/null 2>&1 || echo INJECT2_FAILED; done
sleep 2
""" if inject else ""
    lng = """
i=0; while [ $i -lt 100 ]; do kill -USR1 $NGD; sleep 10; grep -q '"interval_end"' "$R"/var/run/omci-ng/events.json && break; i=$((i+1)); done
""" if long_wait else ""
    return f"""set -e
# a non-interactive ssh has no /opt/lantiq/bin in PATH (stock2 and the clone): the bare onu/optic calls below
# failed silently into INJECT*_FAILED / BOSAASC_FAILED on the 2026-09-25 clone run
export PATH="$PATH:/opt/lantiq/bin"
R=/tmp/ngdbench; : "${{R:?}}"
case "$R" in /tmp/ngdbench) ;; *) echo "BROKEN: R=$R"; exit 2 ;; esac
cleanup() {{
  for n in onu0 optic0 log; do umount "$R/dev/$n" 2>/dev/null || true; done
  if grep -q " $R/" /proc/mounts; then echo "STILL_MOUNTED"; else rm -rf "$R"; fi
}}
if [ -e "$R" ]; then grep -q " $R/" /proc/mounts && {{ echo "BROKEN: a mount under $R already"; exit 2; }}; rm -rf "$R"; fi
mkdir -p "$R"/dev "$R"/var/run "$R"/tmp "$R"/etc/config "$R"/opt/lantiq/bin
trap cleanup EXIT
cd "$R"; tar xf -
chmod 755 "$R"/omci_ngd
printf "config gpon 'onu'\\n\\toption iopmask '0'\\n" > "$R"/etc/config/gpon
for n in onu0 optic0 log; do [ -e /dev/$n ] || {{ echo "BROKEN: no /dev/$n"; exit 2; }}; touch "$R"/dev/$n; mount -o bind /dev/$n "$R"/dev/$n; done
OVF0=$(dmesg | grep -c 'FIFO\\[device\\] overflow' || true)
echo ==PLOAMSG==; onu ploamsg 2>&1 | head -3
chroot "$R" /omci_ngd --prepare
chroot "$R" /omci_ngd & NGD=$!
sleep 4; kill -USR1 $NGD; sleep 1
echo ==DOC0==; cat "$R"/var/run/omci-ng/events.json; echo
S0=$(awk '{{print $14+$15}}' /proc/$NGD/stat); C0=$(awk '/^voluntary_ctxt_switches/{{print $2}}' /proc/$NGD/status)
sleep 30
S1=$(awk '{{print $14+$15}}' /proc/$NGD/stat); C1=$(awk '/^voluntary_ctxt_switches/{{print $2}}' /proc/$NGD/status)
echo "==COST== ticks=$((S1-S0)) ctxt=$((C1-C0)) hz=$(getconf CLK_TCK 2>/dev/null || echo 100) $(grep VmRSS /proc/$NGD/status)"
optic bosaasc >/dev/null 2>&1 || echo BOSAASC_FAILED
sleep 3
{inj}{lng}
kill -USR1 $NGD; sleep 1
echo ==DOC1==; cat "$R"/var/run/omci-ng/events.json; echo
kill -TERM $NGD; wait $NGD 2>/dev/null || true
OVF1=$(dmesg | grep -c 'FIFO\\[device\\] overflow' || true)
echo "==OVF== $OVF0 $OVF1"
echo ==LEAK==; grep -rl "{CANARY}" "$R"/var "$R"/tmp "$R"/etc 2>/dev/null || true; logread 2>/dev/null | grep -c "{CANARY}" || true
echo ==LOG==; logread 2>/dev/null | grep omci_ngd | tail -20
echo ==END==
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host")
    ap.add_argument("--ssh-opt", action="append", default=[])
    ap.add_argument("--inject", action="store_true")
    ap.add_argument("--long", action="store_true")
    ap.add_argument("--print-script", action="store_true")
    a = ap.parse_args()
    script = remote_script(a.inject, a.long)
    if a.print_script:
        sys.stdout.write(script)
        return 0
    if not a.host:
        print("BROKEN: --host (the bench spare) or --print-script"); return 2
    if a.host.endswith(".253"):
        print("BROKEN: refusing the live unit"); return 2
    if not os.path.exists(BIN):
        print("BROKEN: missing " + BIN + " (make -C omci-utils-ng build/mips/omci_ngd)"); return 2
    with tempfile.TemporaryDirectory() as td:
        tar = os.path.join(td, "x.tar")
        # -h: build/mips/omci_ngd is the omng applet symlink (TASKS #663) — the archive carries omng's bytes AS omci_ngd, which
        # omng dispatches by that name
        subprocess.run(["tar", "chf", tar, "--owner=0", "--group=0", "--numeric-owner", "-C", os.path.dirname(BIN),
                        "omci_ngd"], check=True)
        ssh = ["ssh", "-o", "BatchMode=yes"] + [x for o in a.ssh_opt for x in ("-o", o)] + ["root@" + a.host]
        r = subprocess.run(ssh + [script], stdin=open(tar, "rb"), capture_output=True, timeout=1300 if a.long else 180)
    out = r.stdout.decode(errors="replace")
    if r.returncode != 0 or "==END==" not in out:
        print("BROKEN: remote run rc %d\n%s\n%s" % (r.returncode, out[-1500:], r.stderr.decode(errors="replace")[-800:]))
        return 2
    part = lambda a_, b_: out.split(a_)[1].split(b_)[0]
    fails = []

    def check(name, ok, detail=""):
        print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else "  " + str(detail)[:500]))
        if not ok:
            fails.append(name)
    import status_check
    d0, d1 = json.loads(part("==DOC0==", "==COST==").strip()), json.loads(part("==DOC1==", "==OVF==").strip())
    s0, s1 = d0["ngd_events"], d1["ngd_events"]
    check("events.json v1 schema (start / end)", not status_check.validate_doc(d0, "ngd_events", [CANARY]) and
          not status_check.validate_doc(d1, "ngd_events", [CANARY]),
          status_check.validate_doc(d1, "ngd_events", [CANARY])[:3])
    check("onu subscribed, the driver holds our mask, 4 KiB FIFO", s0["onu"]["subscribed"] and s0["onu"]["mask"] == MASK and
          s0["onu"]["fifo_bytes"] == 4096, s0["onu"])
    check("optic subscribed", s0["optic"]["subscribed"], s0["optic"])
    check("the stall guardian runs (a second omci_ngd process)", s0["guard"]["running"] and s0["guard"]["starts"] == 1 and
          s1["guard"]["suspends"] == 0, (s0["guard"], s1["guard"]))
    m = re.search(r"curr_state=(\d+)", part("==PLOAMSG==", "==DOC0=="))
    tl = s0["timeline"]
    check("timeline seeded with the unit's PLOAM state", tl and tl[-1]["source"] == "initial" and
          (m is None or tl[-1]["state"] == int(m.group(1))), (tl[-1:] if tl else tl, m and m.group(0)))
    print("  INFO optic state %s (%s), servo_ticks %d, servo_active %s" % (s1["optic"]["state"], s1["optic"]["state_name"],
          s1["optic"]["servo_ticks"], s1["optic"]["servo_active"]))
    opt_al = [e for e in s1["alarms"] if e["source"] == "optic"]
    print("  INFO optic alarm edges after bosaasc: %s" % [(e["name"], e["set"]) for e in opt_al[:8]])
    check("bosaasc: optic alarm edges seen (a latched alarm is cleared and re-latched)", "BOSAASC_FAILED" not in out and
          (len(opt_al) > 0 or s1["optic"]["by_id"][4] == 0), opt_al[:4])
    cost = part("==COST==", "==DOC1==").strip()
    mc = re.search(r"ticks=(\d+) ctxt=(\d+) hz=(\d+)", cost)
    print("  INFO cost over 30 s: %s" % cost)
    check("cost: <= 3 wake-ups/s and < 1% CPU over 30 s", mc and int(mc.group(2)) <= 90 and
          int(mc.group(1)) * 100 < 30 * int(mc.group(3)), cost)
    ov = part("==OVF==", "==LEAK==").split()
    check("no new FIFO[device] overflow kernel line during the run", len(ov) == 2 and ov[0] == ov[1], ov)
    check("no FIFO overflow on our handle", s1["onu"]["overflows"] == 0 and s1["onu"]["overflow_reads"] == 0, s1["onu"])
    check("no malformed element from the real driver", s1["onu"]["malformed"] == 0 and s1["optic"]["malformed"] == 0,
          (s1["onu"], s1["optic"]))
    if a.inject:
        red = [e for e in s1["ploam"] if e["dir"] == "us" and e["id"] == 2]
        check("injected id 15 counted", s1["onu"]["by_id"][15] >= 1 and "INJECT15_FAILED" not in out, s1["onu"]["by_id"])
        check("injected Password marked secret", red and red[0]["secret"] and red[0]["onu_id"] is None and
              red[0]["info"] == "" and "INJECT2_FAILED" not in out, red)
        leak = part("==LEAK==", "==LOG==").split()
        check("canary in no file and no syslog line", leak == ["0"], leak)
    if a.long:
        check("15-minute interval_end seen", any(e["kind"] == "interval_end" for e in s1["link"]), s1["link"][:3])
    check("tree removed (no mount left)", "STILL_MOUNTED" not in out)
    print("LOG:\n" + part("==LOG==", "==END==").rstrip())
    print("RESULT:", "PASS" if not fails else "FAIL %d: %s" % (len(fails), ", ".join(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
