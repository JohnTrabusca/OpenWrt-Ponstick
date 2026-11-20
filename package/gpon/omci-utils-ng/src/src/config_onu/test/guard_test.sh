#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# guard_test.sh — config_onu's MTD rule, end to end, on the REAL shipped program (W495: W489 F-01 + W487 F2).
#
# The rule (co_sys.c, IMPL_CONFIG_ONU §4): an env on a CHARACTER device is written only by the shipped build, running
# as exactly /usr/sbin/omng (config_onu is an applet of it since TASKS #492, reached through the symlink
# /usr/sbin/config_onu; the vendor-path compatibility link of TASKS #657 D1 left the image with W941, and its case with it), on
# the mtdN /proc/mtd calls "uboot_env" — and the same rule gates every
# spawn of `sfp_i2c -s`, which writes the env itself. The differential (diffrun.sh) cannot see this: its env is a
# regular file. Here /etc/fw_env.config names /dev/mtd1, which is a BIND MOUNT OF THE HOST'S /dev/null (a char device
# that nothing can harm), inside `unshare -rm -n` + chroot under qemu-mips (binfmt). /proc/mtd is a plain file in
# the chroot; qemu answers readlink(/proc/self/exe) with the real path of what it executed (a symlink resolved, as the
# kernel does). The sfp_i2c stand-in (argrec) records
# its argv in /cfg/stub.log. Verb: factoryreset (6 x `sfp_i2c -iN -s ""`), the verb W489 F-01 measured. Counted: the env-WRITING
# spawns (`-s` / `-X`). W922 (TASKS #657 D2 step 2): factoryreset also reads the factory serial with `sfp_i2c -g`, which writes
# nothing since W922 and so runs whatever the rule says — it must run in every case (a READ the guard has no business with).
#
# usage: guard_test.sh <the shipped program: omng, or a config_onu build> <config_onu.sbx> <argrec> <base dir (abs, ends in
#                      /config_onu_guard)>
#                      <src/config_onu>
# SAFETY: every write and rm is under "${BASE:?}/root"; the only device ever bound is /dev/null; no real /dev/mtd*
# is named anywhere. rc 0 = every case as expected; 1 = a case failed; 2 = BROKEN PROBE (the harness did not run).
set -u
PROG=${1:?program} SBX=${2:?sbx} REC=${3:?argrec} BASE=${4:?base} SRC=${5:?src}
case "$BASE" in /*/config_onu_guard) ;; *) echo "guard_test: refusing base '$BASE'"; exit 2 ;; esac
[ -f "$PROG" ] && [ -f "$SBX" ] && [ -f "$REC" ] && [ -c /dev/null ] || { echo "guard_test: BROKEN PROBE: missing input"; exit 2; }
R="${BASE:?}/root"
mkdir -p "$(dirname "$BASE")" || exit 2
exec 9>"$BASE.lock"                                  # one run per base dir (a second one waits, then refuses)
flock -w 600 9 || { echo "guard_test: BROKEN PROBE: $BASE is in use by another run"; exit 2; }
MTD_OK='dev:    size   erasesize  name\nmtd0: 00040000 00010000 "uboot"\nmtd1: 00080000 00010000 "uboot_env"\n'
MTD_OTHER='dev:    size   erasesize  name\nmtd0: 00040000 00010000 "uboot"\nmtd1: 00080000 00010000 "rootfs_data"\n'
fails=0 n=0

# one case: name | binary | where it is in the chroot | the path run (a symlink to it when different) | env kind (mtd|file) |
#           /proc/mtd text | expected spawns | log substring
one() {
	local name=$1 bin=$2 where=$3 path=$4 kind=$5 procmtd=$6 want=$7 logsub=$8
	n=$((n + 1))
	rm -rf "${R:?}"
	mkdir -p "$R/etc" "$R/dev" "$R/proc" "$R/tmp" "$R/var/lock" "$R/cfg" "$R/usr/sbin" || return 2
	cp "$REC" "$R/usr/sbin/sfp_i2c"
	mkdir -p "$R$(dirname "$where")" "$R$(dirname "$path")"
	cp "$bin" "$R$where"
	[ "$where" = "$path" ] || ln -s "$where" "$R$path"
	chmod 755 "$R$where" "$R/usr/sbin/sfp_i2c"
	printf '%b' "$procmtd" > "$R/proc/mtd"
	: > "$R/dev/null"                                                   # bind target: proc_spawn opens it for the child
	if [ "$kind" = mtd ]; then
		: > "$R/dev/mtd1"                                             # bind target for /dev/null
		printf '/dev/mtd1 0x0 0x10000 0x10000\n/dev/mtd1 0x40000 0x10000 0x10000\n' > "$R/etc/fw_env.config"
	else
		python3 "$SRC/sandbox/mkenv_ng.py" "$R/dev/envfile"             # a regular file: never an MTD
		printf '/dev/envfile 0x0 0x10000 0x10000\n/dev/envfile 0x40000 0x10000 0x10000\n' > "$R/etc/fw_env.config"
	fi
	# the syslog sink: bound by a RELATIVE name (an absolute path under a deep scratch dir exceeds sun_path's 108
	# bytes); it creates the log file only once bound, so a missing file = the listener never ran = BROKEN PROBE
	rm -f "$BASE/syslog_$name.txt"
	python3 - "$R/dev" "$BASE/syslog_$name.txt" <<'PY' &
import os, socket, sys
os.chdir(sys.argv[1])
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); s.bind("log"); s.settimeout(6)
with open(sys.argv[2], "w") as out:
    out.flush()
    try:
        while True:
            out.write(s.recv(4096).decode(errors="replace").rstrip("\0") + "\n"); out.flush()
    except Exception:
        pass
PY
	local lpid=$! t=0
	while [ ! -f "$BASE/syslog_$name.txt" ] && [ $t -lt 50 ]; do sleep 0.1; t=$((t + 1)); done
	[ -f "$BASE/syslog_$name.txt" ] && [ -S "$R/dev/log" ] || { echo "guard_test: BROKEN PROBE: syslog listener did not start"; exit 2; }
	# shellcheck disable=SC2016
	timeout -s KILL 60 unshare -rm -n sh -c '
		R=$1; P=$2; K=$3
		mount --bind /dev/null "$R/dev/null" || exit 90
		if [ "$K" = mtd ]; then mount --bind /dev/null "$R/dev/mtd1" || exit 90; [ -c "$R/dev/mtd1" ] || exit 91; fi
		exec chroot "$R" "$P" factoryreset' guard "$R" "$path" "$kind" > "$BASE/out_$name.txt" 2>&1
	local rc=$?
	sleep 0.3
	kill "$lpid" 2>/dev/null; wait "$lpid" 2>/dev/null
	if [ $rc -ge 90 ] && [ $rc -le 91 ]; then echo "guard_test: BROKEN PROBE: cannot bind /dev/null in the namespace (rc $rc)"; exit 2; fi
	local got=0 reads=0
	[ -f "$R/cfg/stub.log" ] && got=$(grep -c '^sfp_i2c .*\[-[sX]\]' "$R/cfg/stub.log")
	[ -f "$R/cfg/stub.log" ] && reads=$(grep -c '^sfp_i2c \[-g\]$' "$R/cfg/stub.log")
	local v=PASS why=""
	[ "$rc" -eq 0 ] || { v=FAIL; why="config_onu rc $rc"; }
	[ "$got" -eq "$want" ] || { v=FAIL; why="$why spawns $got (want $want)"; }
	[ "$reads" -eq 1 ] || { v=FAIL; why="$why sfp_i2c -g runs $reads (want 1: the read-only spawn, W922)"; }
	if [ -n "$logsub" ] && ! grep -qF "$logsub" "$BASE/syslog_$name.txt"; then v=FAIL; why="$why no log line '$logsub'"; fi
	[ $v = PASS ] || fails=$((fails + 1))
	printf '%-26s %s  spawns=%d %s\n' "$name" "$v" "$got" "$why"
}

mkdir -p "$BASE" || exit 2
# control first: the harness must be able to see spawns at all (else every "0 spawns" below would be vacuous)
one installed          "$PROG" /usr/sbin/omng               /usr/sbin/config_onu                mtd  "$MTD_OK"    6 ""
one copy_tmp           "$PROG" /tmp/ng/omng                 /tmp/ng/config_onu                  mtd  "$MTD_OK"    0 \
    "sfp_i2c -i6 -s not run: it writes the U-Boot environment on /dev/mtd1, which this copy may not (not running as /usr/sbin/omng)"
one copy_pkgtree       "$PROG" /tmp/pkg/usr/sbin/omng       /tmp/pkg/usr/sbin/config_onu        mtd  "$MTD_OK"    0 "not running as /usr/sbin/omng"
one copy_applet_path   "$PROG" /usr/sbin/config_onu         /usr/sbin/config_onu                mtd  "$MTD_OK"    0 "not running as /usr/sbin/omng"
one not_ubootenv       "$PROG" /usr/sbin/omng               /usr/sbin/config_onu                mtd  "$MTD_OTHER" 0 "it is not the uboot_env partition"
one sbx_realpath       "$SBX"  /usr/sbin/omng               /usr/sbin/config_onu                mtd  "$MTD_OK"    0 "this build has MTD writes disabled"
one copy_tmp_fileenv   "$PROG" /tmp/ng/omng                 /tmp/ng/config_onu                  file "$MTD_OK"    6 ""
echo "guard_test: $n cases, $fails FAIL"
[ -z "${CO_GUARD_KEEP:-}" ] && rm -rf "${R:?}"
[ $fails -eq 0 ]
