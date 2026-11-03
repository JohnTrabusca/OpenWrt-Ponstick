#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# suite.sh fast|sbs <workdir> <bindir> — the W476 monitor sandbox suite (TEST ONLY; no device is ever touched).
#   fast : OUR monitor_sim on every scenario at 100 ms per monitor second on player.py's VIRTUAL clock (W817: the timeline
#          advances by the scenario's own events, never by the host's load), plus the SHIPPED binary (real clock) on the
#          driver-absent scenario; every run asserted by check.py. Part of `make test`. Each run in its own copy of the
#          sandbox, in parallel (par.py, TASKS #512); a run costs its CPU work, not its scenario's duration.
#   sbs  : stock2's ELF AND ours, both at real time and under strace (process-creation counts), on every scenario;
#          check.py asserts ours and writes the side-by-side table <workdir>/sbs_table.txt (~35 min).
#          SBS_RESUME=1: keep finished legs (results are written as .part and renamed only when complete).
# The sandbox (<workdir>/sbx) is built once by setup.sh and reused while its READY marker matches the setup inputs
# (setup.sh --ensure, W837); `rm -rf <workdir>` rebuilds it.
set -u
MODE=${1:?fast|sbs}; W=$(realpath -m "${2:?workdir}"); B=$(realpath -m "${3:?bindir}")
HERE=$(cd "$(dirname "$0")" && pwd)
[ -n "$W" ] && [ "$W" != "/" ] || { echo "refusing: bad workdir"; exit 2; }
mkdir -p "$(dirname "$W")"
exec 9>"$W.lock"                                  # one suite per sandbox: a concurrent `make test` waits, never corrupts
flock -w 3600 9 || { echo "BROKEN: sandbox $W busy for an hour"; exit 2; }
# W837: reused only when setup.sh's READY marker matches these inputs (a half-built sandbox is rebuilt, never reused: the
# 142-assertion failure of every agent worktree was a setup that died at the compiler, reused ever after)
bash "$HERE/setup.sh" --ensure "$W" || { echo "BROKEN: the monitor sandbox could not be set up (above)"; exit 3; }
R="${W:?}/sbx/root"
# install atomically (new inode): a cp over a binary that a qemu guest is still running rewrites its mapped file and
# crashes it (SIGSEGV seen 2026-09-25 when a second suite ran into a live one)
for b in monitor_sim monitor mon_vsleep; do cp "$B/$b" "${R:?}/cfg/w476/bin/.$b.new" && mv -f "${R:?}/cfg/w476/bin/.$b.new" "${R:?}/cfg/w476/bin/$b"; done
mkdir -p "${W:?}/out/$MODE"
SC=$(python3 "$HERE/player.py" --list | awk '{print $1}')
fail=0
if [ "$MODE" = fast ]; then
  # TASKS #512: every scenario (ours at --scale 100, then the shipped binary on nodriver) in its OWN copy of the sandbox,
  # in parallel under tools/test_slots.py's pool; their output printed in this serial order (par.py)
  python3 "$HERE/par.py" "$W" "$W/out/fast" || fail=1
  python3 "$HERE/check.py" fast "$W/out/fast" || fail=1
else
  # SBS_RESUME=1 keeps results already on disk (same binaries: the caller checks) and runs only the missing legs
  for s in $SC; do
    for who in stock ours; do
      f="$W/out/sbs/$s.$who.json"
      [ "${SBS_RESUME:-0}" = 1 ] && [ -s "$f" ] && continue
      python3 "$HERE/player.py" "$W" "$s" $who "$f.part" --strace && mv "$f.part" "$f" || fail=1
    done
  done
  python3 "$HERE/check.py" sbs "$W/out/sbs" "$W/sbs_table.txt" || fail=1
fi
exit $fail
