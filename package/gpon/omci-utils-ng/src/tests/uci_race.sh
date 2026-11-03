#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# uci_race.sh — REVIEW_RT_ENV U1 regression: two concurrent ucf_commit_ops on one package must keep BOTH changes.
# Writer A (uci_race_slow) sets onu.a=A and holds the lock across a delayed rename; writer B (uci_race) sets onu.b=B,
# opening the file while A holds the lock. Before W493, B locked the OLD (renamed-away) inode after A finished, parsed
# a='0' from it and renamed its result over A's file: both returned 0, A's change was gone.
# usage: uci_race.sh <qemu> <uci_race> <uci_race_slow> <work dir>
# exit 0 = both changes present; 1 = a change was lost or a writer failed; 2 = BROKEN PROBE (the race never set up)
set -u
Q=$1; WB=$2; WA=$3; D=${4:?}
rm -rf "${D:?}"
mkdir -p "$D/cfg" "$D/save" && cd "$D" || exit 2
printf "\nconfig onu 'onu'\n\toption a '0'\n\toption b '0'\n" > cfg/gpon
"$Q" "$WA" onu a A > a.out 2>&1 &
PA=$!
i=0
while [ ! -e a_holds_lock ] && [ $i -lt 200 ]; do sleep 0.05; i=$((i + 1)); done
if [ ! -e a_holds_lock ]; then
	echo "uci_race: BROKEN PROBE — writer A never reached its rename"
	kill "$PA" 2>/dev/null; wait "$PA" 2>/dev/null
	exit 2
fi
"$Q" "$WB" onu b B > b.out 2>&1
RB=$?
wait "$PA"
RA=$?
sed 's/^/  /' a.out b.out
if ! kill -0 "$PA" 2>/dev/null && [ -e a_holds_lock ] && [ "$RA" = 0 ] && [ "$RB" = 0 ] &&
   grep -q "option a 'A'" cfg/gpon && grep -q "option b 'B'" cfg/gpon; then
	echo "uci_race: both concurrent commits kept (a='A', b='B')"
	rc=0
else
	echo "uci_race: FAIL — writers rc A=$RA B=$RB; file afterwards:"
	sed 's/^/  | /' cfg/gpon
	rc=1
fi
cd / && rm -rf "${D:?}"
exit $rc
