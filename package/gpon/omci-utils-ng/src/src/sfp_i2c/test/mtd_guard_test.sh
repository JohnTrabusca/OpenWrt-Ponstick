#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# mtd_guard_test.sh <mtd_guard_test binary> <scratch dir ending in /build/scratch/sfp_i2c_mtdguard>
# W487 F2 regression (the guard must match the EXACT path of the installed program, /usr/sbin/omng, never a suffix — sfp_i2c
# is an applet of it since TASKS #492, run through the symlink /usr/sbin/sfp_i2c; the vendor-path compatibility link of
# TASKS #657 D1 left the image with W941, and its case with it): the shipped MTD guard runs from
# several paths inside a user-namespace chroot (no network) whose /proc/mtd is a FAKE file; qemu-user (binfmt) answers
# readlink(/proc/self/exe) with the real path of what it started (a symlink resolved, as the kernel does).
# rc 0 = every case as expected, 1 = a case differs, 2 = BROKEN (the chroot could not run: no verdict).
set -u
BIN=$1; S=$2
case "$(realpath -m "$S")" in */build/scratch/sfp_i2c_mtdguard) ;; *) echo "refusing scratch dir $S"; exit 2;; esac
R="${S:?}/root"
rm -rf "${R:?}"
mkdir -p "$R/proc" "$R/usr/sbin" "$R/tmp/ng" "$R/tmp/pkg/usr/sbin" "$R/overlay/upper/usr/sbin" "$R/dev"
mtd() { printf 'dev:    size   erasesize  name\nmtd0: 00040000 00010000 "uboot"\nmtd1: 00080000 00010000 "%s"\n' "$1" > "$R/proc/mtd"; }
fail=0; ran=0
check() {   # <where the binary is> <the path run: a symlink to it when different> <mtd1 name> <want rc>
	rm -f "$R$1" "$R$2"; mkdir -p "$R$(dirname "$1")" "$R$(dirname "$2")"
	cp "$BIN" "$R$1"
	[ "$1" = "$2" ] || ln -s "$1" "$R$2"
	mtd "$3"
	out=$(unshare -r -n chroot "$R" "$2" 2>/dev/null) || true
	case "$out" in *"guard="*) ran=$((ran + 1));; esac
	got=${out##*guard=}
	if [ "$got" = "$4" ]; then echo "ok   $2 -> $1 (mtd1 \"$3\") guard=$got"; else echo "FAIL $2 -> $1 (mtd1 \"$3\") guard=${got:-<none>} want $4"; fail=1; fi
}
check /usr/sbin/omng /usr/sbin/sfp_i2c uboot_env 0                        # the installed program, the env partition: allowed
check /tmp/ng/omng /tmp/ng/sfp_i2c uboot_env -1                           # a copy in /tmp
check /tmp/pkg/usr/sbin/omng /tmp/pkg/usr/sbin/sfp_i2c uboot_env -1       # W487 F2: the install layout unpacked under /tmp
check /overlay/upper/usr/sbin/omng /usr/sbin/sfp_i2c uboot_env -1         # any other prefix
check /usr/sbin/omng_old /usr/sbin/sfp_i2c uboot_env -1                   # a longer name
check /usr/sbin/sfp_i2c /usr/sbin/sfp_i2c uboot_env -1                    # a COPY at the applet's path (the symlink's place)
check /usr/sbin/omng /usr/sbin/sfp_i2c rootfs -1                          # right program, but mtd1 is not uboot_env (guard 3)
rm -rf "${R:?}"
[ "$ran" -eq 7 ] || { echo "mtd_guard_test: BROKEN — only $ran of 7 cases ran (user namespaces / binfmt qemu?)"; exit 2; }
[ "$fail" -eq 0 ] && echo "mtd_guard_test: 7 cases OK" || { echo "mtd_guard_test: FAILED"; exit 1; }
