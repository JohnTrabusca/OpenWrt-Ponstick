#!/bin/sh
# install.sh (v5.1, 2026-11-03) — THE one installer of Peter-Pon (OpenWrt) for a Lantiq Falcon GPON SFP stick (Huawei MA5671A,
# Nokia/Alcatel-Lucent G-010S-P, Nokia G-010S-A and relatives): run ON the stick, as root, from whatever it runs now:
#
#     sh /tmp/install.sh
#
# It takes the image from /tmp/fw.bin (or the one /tmp/*sysupgrade*.bin) and:
#   · on PETER-PON already (/etc/peterpon_release, booted from flash): UPGRADES IN PLACE with OpenWrt's sysupgrade — the
#     settings are kept (raising max_kernel_size first when the new kernel needs it);
#   · on anything else (vendor stock, a vendor mod, Nokia/ALU stock), or with --free-slot: writes the image to the UNUSED flash
#     slot, reads it back, points U-Boot at that slot for good (`committed_image`, fixing a `bootcmd` that bypasses the slot
#     choice) and reboots into it. The slot it runs from now is never touched: the closing text prints, with the real slot
#     numbers, the command that goes back to the old firmware and the one that comes back to ours (`fw_setenv`, which every
#     Falcon firmware we know ships as /usr/sbin/fw_setenv — and which this script needs anyway to install).
# WHY v5.1 (2026-11-03, the Nokia G-010S-A; DATA: NOKIA-16MB, its 16 MiB flash dump): its U-Boot (2015.04) carries the same
#   select_image as the Huawei / ALU envs, but boot_image = 'setenv boot_fail;run boot_image${c_img};' — v5 matched boot_image
#   exactly and refused the stick. A G-010S-A that a vendor 19.07 mod has sysupgraded carries that mod's select_image instead
#   (its /lib/upgrade/common.sh): c_img = next_active unless next_active is -1, and next_active != committed_image boots
#   next_active ONCE and then the other slot — v5's model knew neither (it refused it too, its select_image matching no
#   pattern). Since v5.1: both boot_image forms; that select_image, recognised byte for byte, modelled as written, with
#   next_active planned = the free slot right after committed_image (config_onu's own slot switch writes the two together on a
#   2015.04 U-Boot, is_nokia_device), and the way back prints both.
# WHY v5 (user, 2026-10-28, TASKS #670): a tester flashed with v4's --trial, his stick booted ours, then went back to the old
#   firmware because nobody "kept" it — an automatic revert reads as "the new firmware does not work". The boot-once trial
#   (--trial / --commit, U-Boot's one-shot mailbox, our image's trial_boot service) is gone: every install commits, and prints
#   how to go back. Anyone who flashes has LAN access, enough to run that one command.
# WHY v4.1 (2026-10-17, a tester's non-Huawei Falcon stick came back on its old firmware after a reboot; TASKS #627): before
# anything is written, the stick's /etc/fw_env.config must describe OUR env layout (two copies at uboot_env+0x0 / +0x40000,
# 0x10000 each), U-Boot's env_offs / env_offs_redund (when set) must agree, and U-Boot must keep no boot counter (bootlimit /
# altbootcmd / upgrade_available / bootcount) — else refuse; the closing text also prints how to point U-Boot at our slot again.
# WHY v4 (user, 2026-10-15: "Can't we use a single install script instead of three?"): the overlay shipped a stock-only
# install-from-stock.sh, the tester kit this script as ma5671a_flash_free_slot.sh, and the README a hand-typed sysupgrade for
# upgrades. One script, one README command for every case. Source of record: port_scoping/OVERLAY_INSTALL.sh.
#
# WHY v3 (user, 2026-10-14): one command and nothing to read — no dry-run step, no flags.
# WHY v2 (a tester's Alcatel-Lucent stick, r647): v1 set `committed_image` and reset — but that unit's U-Boot env had
# `bootcmd=run boot_image0`, which boots image0 directly and never reads `committed_image` (Nokia/ALU units are known to ship
# that way). The new slot was written and verified, and the unit simply kept booting stock. So, since v2:
#   · the running slot comes from what U-Boot told the kernel (/proc/cmdline mtdparts, cross-checked with /proc/mtd),
#     never from `committed_image` (which a bypassing bootcmd makes meaningless);
#   · U-Boot's decision is MODELLED from the env (bootcmd -> flash_flash -> select_image -> boot_image<N>), and the script
#     refuses unless the model says the next boot starts the slot it should;
#   · a bypassing `bootcmd` (run boot_image0/1) becomes `run flash_flash`, the chain the env already holds.
#
#  THE TWO INVARIANTS (unchanged since v1)
#    1. It writes ONLY the FREE slot (the one the running system did NOT boot), never mtd0 (U-Boot) nor the running slot.
#    2. The U-Boot env (mtd1 — it also holds this unit's laser calibration goi_config) is written ONLY with fw_setenv, one
#       variable at a time, each read back, and only after the free slot is written and read back equal to the image.
#       Every prefix of the env writes leaves a normal boot on the running slot or on the verified new one.
#
# USAGE
#   sh install.sh [IMAGE]             install (free slot) or, on Peter-Pon, upgrade in place keeping the settings (the default)
#   sh install.sh [IMAGE] --dry-run   only print what it would do (writes nothing)
#   sh install.sh [IMAGE] --free-slot on Peter-Pon too: the free-slot install (the settings are NOT carried over)
#   sh install.sh [IMAGE] --backup DIR   (free-slot install) also save mtd0, mtd1, the env and the free slot to DIR first
#   IMAGE = our ...-erofs-sysupgrade.bin; default /tmp/fw.bin, else the only /tmp/*sysupgrade*.bin.
#   --go and --fix-bootcmd (v2's flags) are accepted and change nothing; --trial and --commit (v4's) are refused (rc 3).
# EXIT 0 ok · 1 a write/verify failed (the message says what state the unit is in) · 2 refused, nothing written · 3 usage
#
# GROUND TRUTH: port_scoping/FLASHING_PROCEDURE.md; the select_image script of the Huawei and the ALU U-Boot envs (identical
# chain; DATA from the spare/live dumps and a public ALU G-010S-P flash dump). Where fw_setenv lives on each firmware: the
# unpacked images (TASKS #670 — /usr/sbin/fw_setenv and /sbin/reboot on every Falcon image, both on its login PATH).
# SHELL NOTE: it runs under `set -e` on old busybox ash (the ALU reference ships 1.19.4) — every function and loop body ends
# in a command that succeeds, never in a `[ … ] && …` list (whether such a list fails a compound under -e varies by shell).

set -eu
# the vendor directory LAST: a stock or pre-r663 unit keeps its GPON programs there (our image has no such directory since W941)
PATH=/usr/sbin:/usr/bin:/sbin:/bin:/usr/libexec/omci-ng:/opt/lantiq/bin:$PATH
export PATH

ME=install
VERSION=5.1
LOCK=/tmp/ma5671a_flash.lock
MARK=/tmp/ma5671a_mtd.done
MLOG=/tmp/ma5671a_mtd.log
DOFLASH=/tmp/ma5671a_doflash.sh

EXP_UBOOT_HEX=00040000          # mtd "uboot"      256 KiB
EXP_ENV_HEX=00080000            # mtd "uboot_env"  512 KiB (HOLDS goi_config)
EXP_IMG0_HEX=00740000           # image0 @0xC0000  7424 KiB
EXP_IMG1_HEX=00800000           # image1 @0x800000 8192 KiB
MAX_KERNEL_INITRAMFS=3145728

say()  { echo "[$ME] $*"; }
die()  { echo "[$ME] ERROR: $2" >&2; exit "$1"; }
h2d()  { printf '%d' "0x$1"; }
md5of() { md5sum | cut -d' ' -f1; }
is_ipv4() {
	case "$1" in ""|*[!0-9.]*) return 1 ;; esac
	( IFS=.; set -- $1; [ $# -eq 4 ] || exit 1; for o in "$@"; do case "$o" in ""|*[!0-9]*) exit 1;; esac; [ "$o" -le 255 ] || exit 1; done; exit 0 )
}
rd4() {
	_hx=$(dd if="$1" bs=1 skip="$2" count=4 2>/dev/null | {
		if   command -v hexdump >/dev/null 2>&1; then hexdump -v -e '/1 "%02x"' 2>/dev/null
		elif command -v od      >/dev/null 2>&1; then od -A n -t x1 2>/dev/null | sed 's/ //g' | sed -n 1p
		elif command -v xxd     >/dev/null 2>&1; then xxd -p 2>/dev/null | sed -n 1p
		fi
	} || true)
	case "$_hx" in ''|*[!0-9a-fA-F]*) return 0 ;; esac
	if [ ${#_hx} -eq 8 ]; then printf '%d' "0x$_hx"; fi
	return 0
}
usage() {
	cat >&2 <<EOF
$ME v$VERSION — install Peter-Pon (OpenWrt) on a Falcon GPON SFP stick. Run ON the stick, as root:
  sh $0                      install /tmp/fw.bin (unused slot) — or, on Peter-Pon, upgrade keeping the settings
  sh $0 --free-slot          on Peter-Pon too: write the unused slot instead (settings not carried over)
  sh $0 IMAGE                the same with another image file
  sh $0 --dry-run            only print what it would do
  sh $0 --backup DIR         save mtd0, mtd1, the env and the unused slot to DIR first
It installs for good and prints how to go back to the old firmware.
EOF
	exit "${1:-3}"
}

# ---------------------------------------------------------------- arguments
IMAGE=""; DRY=0; BACKUP=""; FREE_SLOT=0
while [ $# -gt 0 ]; do
	case "$1" in
		--dry-run|-n) DRY=1 ;;
		--trial|--commit) die 3 "$1 no longer exists: every install now starts the new firmware for good and prints how to go back" ;;
		--free-slot) FREE_SLOT=1 ;;
		--go|--fix-bootcmd) ;;                      # v2's flags: installing and fixing bootcmd are the default now
		--backup) shift; [ $# -gt 0 ] || die 3 "--backup needs a directory"; BACKUP="$1" ;;
		--backup=*) BACKUP="${1#--backup=}" ;;
		-h|--help) usage 0 ;;
		-*) die 3 "unknown option $1 (try: sh $0 --help)" ;;
		*) [ -z "$IMAGE" ] || die 3 "more than one image given ($IMAGE, $1)"; IMAGE="$1" ;;
	esac
	shift
done

# Every tool used is checked here — nothing optional is assumed (a stock busybox may lack od/xxd/cmp/tr/…; the reference ALU
# dump ships busybox 1.19.4 with hexdump but no od/xxd). Required: the env tools, md5sum, dd, sed, cut, wc, sleep (+ mtd below).
for t in fw_printenv fw_setenv sed cut wc dd md5sum sleep; do
	command -v "$t" >/dev/null 2>&1 || die 2 "required tool '$t' not found on this firmware — refusing (send the maintainer: busybox --list)"
done
if command -v id >/dev/null 2>&1; then [ "$(id -u)" = 0 ] || die 2 "must run as root"; fi
FW_PRINTENV=$(command -v fw_printenv); FW_SETENV=$(command -v fw_setenv)
getenv() { "$FW_PRINTENV" "$1" 2>/dev/null | sed -n "s/^$1=//p"; }
HEADC=0; if [ "$(printf 'abc' | head -c 2 2>/dev/null || true)" = "ab" ]; then HEADC=1; fi
# readlen <file> <len>: the first <len> bytes to stdout — `head -c` when it works, else two dd's (whole 4 KiB blocks, then the tail)
readlen() {
	if [ "$HEADC" = 1 ]; then head -c "$2" "$1"; return 0; fi
	_q=$(( $2 / 4096 )); _r=$(( $2 % 4096 ))
	dd if="$1" bs=4096 count="$_q" 2>/dev/null
	if [ "$_r" -gt 0 ]; then dd if="$1" bs=1 skip=$(( _q * 4096 )) count="$_r" 2>/dev/null; fi
	return 0
}
mtd_line() { sed -n "s/^\(mtd[0-9]*\): \([0-9a-fA-F]*\) [0-9a-fA-F]* \"$1\"\$/\1 \2/p" /proc/mtd; }
setenv_rb() { # name value — write one variable, read it back
	"$FW_SETENV" "$1" "$2"
	_got=$(getenv "$1")
	[ "$_got" = "$2" ] || die 1 "fw_setenv $1 did not take (read back '${_got}')"
	say "  $1 = $2 (read back OK)"
}

# ---------------------------------------------------------------- the running slot: what U-Boot told the kernel
RUN=""
MP=""; for w in $(cat /proc/cmdline); do case "$w" in mtdparts=*) MP=${w#mtdparts=} ;; esac; done
case "$MP" in
	*"(linux)"*"(image1)"*) RUN=0 ;;
	*"(image0)"*"(linux)"*) RUN=1 ;;
esac
[ -n "$RUN" ] || die 2 "the kernel command line names no booted slot (mtdparts= without linux/image0/image1) — not a flash boot of the expected layout; refusing"
FREE=$((1 - RUN))
FREE_NAME="image$FREE"
FREE_LINE=$(mtd_line "$FREE_NAME")
[ -n "$FREE_LINE" ] || die 2 "/proc/mtd has no \"$FREE_NAME\" although the kernel was booted from image$RUN — refusing"
[ -n "$(mtd_line linux)" ] || die 2 "/proc/mtd has no \"linux\" (the running slot) — refusing"
FREE_DEV="/dev/$(echo "$FREE_LINE" | cut -d' ' -f1)"
FREE_SIZE_HEX=$(echo "$FREE_LINE" | cut -d' ' -f2)
FREE_SIZE=$(h2d "$FREE_SIZE_HEX")

command -v mtd >/dev/null 2>&1 || die 2 "mtd not found"
MTD=$(command -v mtd)

# ---------------------------------------------------------------- the image (default /tmp/fw.bin, else the one *sysupgrade*.bin)
if [ -z "$IMAGE" ]; then
	if [ -f /tmp/fw.bin ]; then IMAGE=/tmp/fw.bin
	else
		_n=0
		for f in /tmp/*sysupgrade*.bin; do if [ -f "$f" ]; then _n=$((_n + 1)); IMAGE=$f; fi; done
		if [ "$_n" -gt 1 ]; then die 2 "there are $_n *sysupgrade*.bin files in /tmp — name the one to install: sh $0 /tmp/<file>.bin"; fi
		[ "$_n" = 1 ] || die 2 "no firmware found: copy our ...-erofs-sysupgrade.bin to the stick as /tmp/fw.bin first (from your PC: scp -O <file>.bin root@<stick-ip>:/tmp/fw.bin)"
	fi
fi
[ -f "$IMAGE" ] && [ -r "$IMAGE" ] || die 2 "image '$IMAGE' does not exist or is not readable"

# ---------------------------------------------------------------- layout
chk_part() {
	_l=$(mtd_line "$1"); [ -n "$_l" ] || die 2 "layout: no partition named \"$1\" — refusing"
	_g=$(echo "$_l" | cut -d' ' -f2); [ "$_g" = "$2" ] || die 2 "layout: \"$1\" is 0x$_g, expected 0x$2 — refusing"
}
chk_part uboot "$EXP_UBOOT_HEX"; chk_part uboot_env "$EXP_ENV_HEX"
if [ "$FREE" = 0 ]; then EXP_FREE_HEX=$EXP_IMG0_HEX; EXP_RUN_HEX=$EXP_IMG1_HEX; else EXP_FREE_HEX=$EXP_IMG1_HEX; EXP_RUN_HEX=$EXP_IMG0_HEX; fi
[ "$FREE_SIZE_HEX" = "$EXP_FREE_HEX" ] || die 2 "layout: $FREE_NAME is 0x$FREE_SIZE_HEX, expected 0x$EXP_FREE_HEX — refusing"
chk_part linux "$EXP_RUN_HEX"
UBOOT_DEV="/dev/$(mtd_line uboot | cut -d' ' -f1)"
ENV_DEV="/dev/$(mtd_line uboot_env | cut -d' ' -f1)"

# ---------------------------------------------------------------- the U-Boot settings layout (v4.1, 2026-10-17, TASKS #627)
# OUR firmware reads and writes the env as TWO copies at uboot_env+0x0 and +0x40000, 0x10000 bytes each (the layout of every
# Huawei / ALU / Nokia unit seen so far). On a stick whose U-Boot keeps it elsewhere, our first env write could make U-Boot boot
# an older copy — or, with upstream tools, write a blank env over this unit's calibration. So the stick's own config, and
# U-Boot's own idea of where the env is, must match ours before anything is written.
hexnum() { case "$1" in 0x*|0X*) echo $(( $1 ));; [0-9a-fA-F]*) echo $(( 0x$1 ));; *) echo -1;; esac; }
envcfg_check() {
	[ -r /etc/fw_env.config ] || die 2 "this firmware has no /etc/fw_env.config: the U-Boot settings layout cannot be checked — refusing. Send the maintainer: cat /proc/mtd ; fw_printenv | cut -d= -f1"
	_n=0; _offs=""
	while read -r _d _o _s _rest; do
		case "$_d" in ''|'#'*) continue ;; esac
		_n=$(( _n + 1 ))
		case "$_d" in "$ENV_DEV") ;; *) die 2 "/etc/fw_env.config names $_d, not $ENV_DEV (uboot_env) — an env layout this script does not know; refusing. Send the maintainer: cat /etc/fw_env.config /proc/mtd" ;; esac
		case "$_o$_s" in *[!0-9a-fA-FxX]*) die 2 "/etc/fw_env.config line '$_d $_o $_s' is not numeric — refusing" ;; esac
		[ "$(( _s ))" = $(( 0x10000 )) ] || die 2 "/etc/fw_env.config: env size $_s, ours is 0x10000 — refusing. Send the maintainer: cat /etc/fw_env.config"
		_offs="$_offs $(( _o ))"
	done < /etc/fw_env.config
	case "$_n:$_offs" in "2: 0 $(( 0x40000 ))"|"2: $(( 0x40000 )) 0") ;;
		*) die 2 "/etc/fw_env.config holds $_n env cop(ies) at$_offs — ours are two, at 0x0 and 0x40000; refusing. Send the maintainer: cat /etc/fw_env.config /proc/mtd" ;; esac
	for _v in env_offs:$(( 0x40000 )) env_offs_redund:$(( 0x80000 )); do
		_x=$(getenv "${_v%%:*}")
		[ -z "$_x" ] || [ "$(hexnum "$_x")" = "${_v#*:}" ] || die 2 "U-Boot keeps its env elsewhere (${_v%%:*}=$_x) — refusing"
	done
	for _v in bootlimit altbootcmd upgrade_available bootcount; do
		[ -z "$(getenv $_v)" ] || die 2 "U-Boot has '$_v' (a boot counter that can switch back to the old firmware by itself) — this script does not know that logic; refusing. Send the maintainer: fw_printenv | cut -d= -f1"
	done
	return 0
}
envcfg_check

# ---------------------------------------------------------------- the image's own checks (no cmp/od needed: md5 of the bytes)
IMG_SIZE=$(wc -c < "$IMAGE" | sed 's/[^0-9]//g')
[ "$IMG_SIZE" -gt 4096 ] || die 2 "'$IMAGE' is only $IMG_SIZE B — not a firmware image"
# uImage magic 0x27051956 at the start
[ "$(dd if="$IMAGE" bs=4 count=1 2>/dev/null | md5of)" = "$(printf '\047\005\031\126' | md5of)" ] \
	|| die 2 "'$IMAGE' is not a uImage — not a flashable image (it must be our ...-erofs-sysupgrade.bin)"
# the sysupgrade metadata trailer (fwtool "FWx0") in the last 16 bytes: a copy cut short loses it
[ "$(dd if="$IMAGE" bs=1 skip=$(( IMG_SIZE - 16 )) count=4 2>/dev/null | md5of)" = "$(printf 'FWx0' | md5of)" ] \
	|| die 2 "'$IMAGE' has no sysupgrade trailer at its end — the copy is incomplete or it is not our sysupgrade image; copy it again"
IHSIZE=$(rd4 "$IMAGE" 12)
if [ -n "$IHSIZE" ]; then
	KSPAN=$((64 + IHSIZE))
	[ "$KSPAN" -le "$MAX_KERNEL_INITRAMFS" ] || die 2 "this looks like the RAM/initramfs image — flash the ...-erofs-sysupgrade.bin"
	[ "$KSPAN" -lt "$IMG_SIZE" ] || die 2 "the image has no rootfs after the kernel — not a sysupgrade image"
else
	KSPAN=""
fi
# ---------------------------------------------------------------- UPGRADE: already Peter-Pon from flash -> sysupgrade, settings kept
# (v4) Our own firmware, booted from flash (the EROFS /rom — a RAM boot also carries mtdparts=, and its sysupgrade would write the
# slot named "linux"), upgrades in place unless --free-slot asks for the free-slot install (--backup needs --free-slot).
UPGRADE=0
if [ -f /etc/peterpon_release ] && [ "$FREE_SLOT" = 0 ] \
   && grep -q '^[^ ]* /rom erofs ' /proc/mounts && command -v sysupgrade >/dev/null 2>&1; then UPGRADE=1; fi
if [ "$UPGRADE" = 1 ] && [ -n "$BACKUP" ]; then die 3 "--backup belongs to the free-slot install — add --free-slot (an in-place upgrade keeps the other slot as it is)"; fi
if [ "$UPGRADE" = 1 ]; then
	_rev=$(sed -n 's/^PETERPON_REVISION=//p' /etc/peterpon_release)
	MKS_CUR_HEX=$(getenv max_kernel_size); MKS_CUR_HEX=${MKS_CUR_HEX#0[xX]}; MKS_CUR=0; if [ -n "$MKS_CUR_HEX" ]; then MKS_CUR=$(h2d "$MKS_CUR_HEX"); fi
	MKS_SET=""
	if [ -n "$KSPAN" ] && [ "$MKS_CUR" -lt "$KSPAN" ]; then MKS_SET=$(printf '%x' $(( ((KSPAN * 11 / 10) + 65535) / 65536 * 65536 ))); fi
	say "this stick runs Peter-Pon ${_rev:-?} from image$RUN: upgrading it in place with sysupgrade — your settings are kept"
	if [ -n "$MKS_SET" ]; then say "  first: max_kernel_size ${MKS_CUR_HEX:-<unset>} -> $MKS_SET (the new kernel is $KSPAN B)"; fi
	if [ "$DRY" = 1 ]; then say "dry run — nothing written (would run: sysupgrade $IMAGE)"; exit 0; fi
	if [ -n "$MKS_SET" ]; then setenv_rb max_kernel_size "$MKS_SET"; fi
	say "writing and rebooting by itself (about 3 minutes); this connection closes now. It comes back on the same address."
	exec sysupgrade "$IMAGE"
fi
[ "$IMG_SIZE" -le "$FREE_SIZE" ] || die 2 "image is $IMG_SIZE B but $FREE_NAME holds only $FREE_SIZE B"
# our firmware retires a slot whose flash failed a test (`omng flash_test`: env flash_bad names it) and never writes it again;
# a running flash test owns the free slot (W840, TASKS #638 — the refusal stick-trial carried until TASKS #670)
case " $(getenv flash_bad) " in *" $FREE_NAME"[:\ ]*) die 2 "$FREE_NAME was retired after a flash failure (flash_bad=$(getenv flash_bad)) — refusing to write it";; esac
if command -v flock >/dev/null 2>&1 && [ -e /var/lock/omng_flash_test.lock ] && ! flock -n /var/lock/omng_flash_test.lock true; then
	die 2 "a flash test is running on this stick — refusing"
fi
IMG_MD5=$(md5sum "$IMAGE" | cut -d' ' -f1)

# ---------------------------------------------------------------- MODEL U-Boot's choice from the env
# The chain both the Huawei and the ALU envs carry (DATA): bootcmd='run flash_flash'; flash_flash='run select_image boot_image';
# boot_image='run boot_image${c_img};'; select_image: c_img = committed_image (U-Boot's one-shot mailbox, magic_addr ==
# magic_val -> c_img = *act_img_addr, is never armed by this script or our firmware), then a slot whose image<N>_is_valid is 0
# is swapped for the other. The Nokia G-010S-A (U-Boot 2015.04) carries the same chain, its boot_image clearing boot_fail first
# (v5.1, DATA: NOKIA-16MB) — or, once a vendor 19.07 mod has sysupgraded it, SELECT_NA below (that mod's lib/upgrade/common.sh,
# byte for byte): c_img = next_active, or committed_image while next_active is -1; a next_active other than committed_image is
# booted ONCE, then both name the other slot; no validity swap.
SELECT_NA='if test -n $committed_image ; then else setenv committed_image 0;saveenv;fi;if test -n $image0_is_valid ; then else setenv image0_is_valid 1;saveenv;fi;if test -n $image1_is_valid ; then else setenv image1_is_valid 0;saveenv;fi;if itest *${magic_addr} == ${magic_val} ; then if itest *${act_img_addr} == 0 ; then setenv next_active 0;fi;if itest *${act_img_addr} == 1 ; then setenv next_active 1;fi;mw ${magic_addr} 0x0;mw ${act_img_addr} 0x0;fi;if test $next_active = -1 ; then setenv c_img $committed_image;else setenv c_img $next_active;if test $next_active != $committed_image ;then if test $next_active = 0 ;then setenv next_active 1;setenv committed_image 1;else setenv next_active 0;setenv committed_image 0;fi;saveenv;fi;fi;setenv boot_fail 0;exit 0'
BOOTCMD=$(getenv bootcmd); FLASH_FLASH=$(getenv flash_flash); SELECT=$(getenv select_image); BOOT_IMAGE=$(getenv boot_image)
COMMITTED=$(getenv committed_image); V0=$(getenv image0_is_valid); V1=$(getenv image1_is_valid); NA=$(getenv next_active)
squash() { echo "$1" | sed 's/  */ /g; s/^ //; s/ $//; s/;$//'; }
CHAIN_OK=1; CHAIN_WHY=""; SELKIND=std
[ "$(squash "$FLASH_FLASH")" = "run select_image boot_image" ] || { CHAIN_OK=0; CHAIN_WHY="flash_flash='$FLASH_FLASH'"; }
case "$(squash "$BOOT_IMAGE")" in 'run boot_image${c_img}'|'setenv boot_fail;run boot_image${c_img}') ;; *) CHAIN_OK=0; CHAIN_WHY="$CHAIN_WHY boot_image='$BOOT_IMAGE'";; esac
if [ "$SELECT" = "$SELECT_NA" ]; then SELKIND=next_active
else
	case "$SELECT" in *'setenv c_img $committed_image'*'image0_is_valid'*'image1_is_valid'*) ;; *) CHAIN_OK=0; CHAIN_WHY="$CHAIN_WHY select_image has no committed_image/validity logic";; esac
fi
for v in boot_image0 boot_image1 "kernel${FREE}_from_sf"; do
	if [ -z "$(getenv "$v")" ]; then CHAIN_OK=0; CHAIN_WHY="$CHAIN_WHY $v missing"; fi
done
bootmode() {
	case "$(squash "$1")" in
		'run flash_flash') echo chain ;;
		'run boot_image0') echo fixed0 ;;
		'run boot_image1') echo fixed1 ;;
		*) echo unknown ;;
	esac
}
BOOTMODE=$(bootmode "$BOOTCMD")
# predict(bootcmd-mode, committed, v0, v1, next_active) -> slot U-Boot boots ("?" = cannot tell)
predict() {
	case "$1" in fixed0) echo 0; return 0;; fixed1) echo 1; return 0;; chain) ;; *) echo "?"; return 0;; esac
	if [ "$CHAIN_OK" != 1 ]; then echo "?"; return 0; fi
	_c=$2
	if [ "$SELKIND" = next_active ]; then
		# an unset next_active makes c_img empty in U-Boot: nothing boots
		case "$5" in 0|1) _c=$5 ;; -1) ;; *) echo "?"; return 0;; esac
		case "$_c" in 0|1) echo "$_c" ;; *) echo "?" ;; esac
		return 0
	fi
	case "$_c" in 0|1) ;; *) echo "?"; return 0;; esac
	if [ "$3" = 0 ] && [ "$4" = 0 ]; then echo "?"; return 0; fi
	if [ "$_c" = 0 ] && [ "$3" = 0 ]; then _c=1; elif [ "$_c" = 1 ] && [ "$4" = 0 ]; then _c=0; fi
	echo "$_c"
}
NOW_NORMAL=$(predict "$BOOTMODE" "$COMMITTED" "$V0" "$V1" "$NA")

# ---------------------------------------------------------------- PLAN the env (applied only after the slot verifies)
# Order matters: every prefix of the plan must leave a NORMAL boot on the running slot or on the verified new slot.
#   bootcmd fix · validity · kernel size · mtdparts · committed_image=FREE · (SELECT_NA) next_active=FREE LAST
# (SELECT_NA with committed_image=FREE written and next_active still the running slot: that slot boots once, then both name FREE.)
PLAN=""          # lines "name value"
plan() { PLAN="$PLAN
$1 $2"; }
case "$BOOTMODE" in
	fixed0|fixed1)
		[ "$CHAIN_OK" = 1 ] || die 2 "bootcmd is '$BOOTCMD' (it ignores committed_image) and the env's own select chain is not the expected one ($CHAIN_WHY) — this script will not rebuild U-Boot logic blind. Send the maintainer: fw_printenv bootcmd flash_flash select_image boot_image boot_image0 boot_image1"
		NEED_FIX=1 ;;
	chain) [ "$CHAIN_OK" = 1 ] || die 2 "the env's boot chain is not the expected one ($CHAIN_WHY) — refusing; send the maintainer: fw_printenv bootcmd flash_flash select_image boot_image boot_image0 boot_image1"; NEED_FIX=0 ;;
	*) die 2 "bootcmd is '$BOOTCMD' — not a boot scheme this script knows; refusing. Send the maintainer: fw_printenv bootcmd flash_flash select_image boot_image" ;;
esac
NEW_BOOTMODE=chain
NEW_V0=$V0; NEW_V1=$V1
if [ "$NEED_FIX" = 1 ]; then plan bootcmd 'run flash_flash'; fi
# both slots valid: the new one so select_image takes it, the running one so it stays the fallback
if [ "$V0" != 1 ]; then plan image0_is_valid 1; NEW_V0=1; fi
if [ "$V1" != 1 ]; then plan image1_is_valid 1; NEW_V1=1; fi
# max_kernel_size: U-Boot reads this many bytes of the slot before bootm; too small = "Bad Data CRC"
MKS_CUR_HEX=$(getenv max_kernel_size); MKS_CUR_HEX=${MKS_CUR_HEX#0[xX]}; MKS_CUR=0; if [ -n "$MKS_CUR_HEX" ]; then MKS_CUR=$(h2d "$MKS_CUR_HEX"); fi
if [ -n "$KSPAN" ]; then MKS_NEED=$KSPAN; MKS_TGT=$(( ((KSPAN * 11 / 10) + 65535) / 65536 * 65536 ))
else MKS_TGT=$(( (IMG_SIZE + 65535) / 65536 * 65536 )); if [ "$MKS_TGT" -gt "$FREE_SIZE" ]; then MKS_TGT=$FREE_SIZE; fi; MKS_NEED=$MKS_TGT; fi
if [ "$MKS_CUR" -lt "$MKS_NEED" ]; then plan max_kernel_size "$(printf '%x' "$MKS_TGT")"; fi
for kv in "addmtdparts0 setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(linux),8192k(image1)" \
          "addmtdparts1 setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(image0),8192k(linux)" \
          "kernel0_offs 0xC0000" "kernel1_offs 0x800000"; do
	_n=${kv%% *}; if [ -z "$(getenv "$_n")" ]; then plan "$_n" "${kv#* }"; fi
done
if [ "$COMMITTED" != "$FREE" ]; then plan committed_image "$FREE"; fi
NEW_COMMITTED=$FREE
NEW_NA=$NA
if [ "$SELKIND" = next_active ] && [ "$NA" != "$FREE" ]; then plan next_active "$FREE"; NEW_NA=$FREE; fi
WANT_NORMAL=$FREE
AFTER_NORMAL=$(predict "$NEW_BOOTMODE" "$NEW_COMMITTED" "$NEW_V0" "$NEW_V1" "$NEW_NA")

# the address our firmware will answer on (it adopts U-Boot's ip=, which boot_image<N> builds with addip)
UBOOT_IPADDR=$(getenv ipaddr)
# (v4 fix, measured on the spare 2026-10-15: its boot_image0 has no addip, the running kernel's ip= came from boot_image1's addip,
#  and v3 predicted that address — the new slot booted with NO ip= and answered on OpenWrt's default 192.168.1.1)
case "$(getenv "boot_image$FREE")" in *addip*) KEEP_IP=$UBOOT_IPADDR ;; *) KEEP_IP="" ;; esac
is_ipv4 "$KEEP_IP" || KEEP_IP=""
OUR_IP=${KEEP_IP:-192.168.1.1}

# ---------------------------------------------------------------- print everything (always)
echo "=================================================================="
say "v$VERSION · kernel $(cut -d' ' -f3 /proc/version) · running slot image$RUN (from the kernel command line) · FREE slot $FREE_NAME -> $FREE_DEV (0x$FREE_SIZE_HEX)"
say "U-Boot env: bootcmd='$BOOTCMD'  committed_image=${COMMITTED:-<unset>}  image0_is_valid=${V0:-?}  image1_is_valid=${V1:-?}"
if [ "$SELKIND" = next_active ]; then say "  select_image: a vendor 19.07 mod's — next_active=${NA:-<unset>} decides (-1 = committed_image)"; fi
case "$BOOTMODE" in fixed*) say "  ⚠ bootcmd boots image${BOOTMODE#fixed} directly and IGNORES committed_image — it becomes 'run flash_flash'";; esac
[ "$COMMITTED" = "$RUN" ] || say "  ⚠ committed_image=$COMMITTED but the unit runs image$RUN — U-Boot did not follow committed_image"
say "  next normal boot as the env stands now: image$NOW_NORMAL"
say "image: $IMAGE  $IMG_SIZE B  md5 $IMG_MD5  kernel span ${KSPAN:-unreadable} B"
say "mode: INSTALL — $FREE_NAME boots from now on"
say "env writes, in this order, only after $FREE_NAME is written and read back:"
echo "$PLAN" | while read -r n v; do if [ -n "$n" ]; then say "    $n = $v"; fi; done
say "  after them: every boot -> image$AFTER_NORMAL"
say "our firmware will answer at: ssh root@$OUR_IP"
echo "=================================================================="
[ "$AFTER_NORMAL" = "$WANT_NORMAL" ] || die 2 "after the planned env a normal boot would start image$AFTER_NORMAL, not image$WANT_NORMAL — refusing; nothing was written"

# ---------------------------------------------------------------- backups (read-only)
if [ -n "$BACKUP" ]; then
	mkdir -p "$BACKUP" || die 2 "cannot create $BACKUP"
	dd if="$ENV_DEV" of="$BACKUP/mtd_uboot_env.bin" bs=65536 2>/dev/null || die 2 "backup of $ENV_DEV failed"
	dd if="$UBOOT_DEV" of="$BACKUP/mtd_uboot.bin" bs=65536 2>/dev/null || die 2 "backup of $UBOOT_DEV failed"
	dd if="$FREE_DEV" of="$BACKUP/$FREE_NAME.before.bin" bs=65536 2>/dev/null || die 2 "backup of $FREE_DEV failed"
	"$FW_PRINTENV" > "$BACKUP/fw_printenv.txt" 2>/dev/null || true
	say "backups in $BACKUP (mtd_uboot_env.bin = YOUR calibration + identity; fw_printenv.txt holds your GPON serial/password — keep it private)"
	if [ "$DRY" = 1 ]; then say "⚠ /tmp is RAM: copy them off now (scp -O 'root@<stick-ip>:$BACKUP/*' .)"
	else say "⚠ /tmp is RAM and this run reboots at the end — for backups you can copy off, run with --dry-run --backup first"; fi
fi
if [ "$DRY" = 1 ]; then
	_i=""; if [ "$IMAGE" != /tmp/fw.bin ]; then _i=" $IMAGE"; fi
	_t=""; if [ "$FREE_SLOT" = 1 ] && [ -f /etc/peterpon_release ]; then _t=" --free-slot"; fi
	say "DRY RUN — nothing was written. To install: sh $0$_i$_t"
	exit 0
fi

# ---------------------------------------------------------------- write the free slot (skip if it already holds the image)
HAVE=$(readlen "$FREE_DEV" "$IMG_SIZE" | md5of)
if [ "$HAVE" = "$IMG_MD5" ]; then
	say "$FREE_NAME already holds this image (md5 $IMG_MD5) — not rewriting"
else
	mkdir "$LOCK" 2>/dev/null || die 2 "lock $LOCK is held — another flash is running (or one was interrupted: rmdir $LOCK); refusing"
	rm -f "$MARK" "$MLOG"
	say "erasing + writing $FREE_NAME (a few minutes — do NOT power off)..."
	cat > "$DOFLASH" <<EOF
#!/bin/sh
trap "" HUP INT TERM
"$MTD" erase $FREE_NAME >"$MLOG" 2>&1
e=\$?
"$MTD" -n write "$IMAGE" $FREE_NAME >>"$MLOG" 2>&1
echo "ERASE_RC=\$e WRITE_RC=\$?" > "$MARK"
rmdir "$LOCK" 2>/dev/null
EOF
	chmod +x "$DOFLASH"
	sh "$DOFLASH" </dev/null >/dev/null 2>&1 &
	R=""; i=0
	while [ "$i" -lt 90 ]; do sleep 10; i=$((i + 1)); if [ -f "$MARK" ]; then R=$(cat "$MARK"); break; fi; printf .; done
	echo
	[ "$R" = "ERASE_RC=0 WRITE_RC=0" ] || die 1 "write NOT confirmed (${R:-no marker after 15 min}): $(sed -n '$p' "$MLOG" 2>/dev/null || true) — the env is untouched, the unit still boots as before; run the script again"
	BACK=$(readlen "$FREE_DEV" "$IMG_SIZE" | md5of)
	[ "$BACK" = "$IMG_MD5" ] || die 1 "read-back md5 $BACK != image $IMG_MD5 — $FREE_NAME is bad; the env is untouched, the unit still boots as before; run the script again"
	say "written and read back equal (md5 $IMG_MD5)"
fi

# ---------------------------------------------------------------- env, then re-check the model against what is really stored
say "writing the U-Boot env (fw_setenv, each read back)..."
echo "$PLAN" | { while read -r n v; do if [ -n "$n" ]; then setenv_rb "$n" "$v"; fi; done; } \
	|| die 1 "an env write failed (see above) — $FREE_NAME holds our firmware; NOT rebooting. Stored now: bootcmd='$(getenv bootcmd)' committed_image=$(getenv committed_image)"
BM=$(bootmode "$(getenv bootcmd)"); COMMITTED=$(getenv committed_image); V0=$(getenv image0_is_valid); V1=$(getenv image1_is_valid)
NA=$(getenv next_active)
[ "$(predict "$BM" "$COMMITTED" "$V0" "$V1" "$NA")" = "$WANT_NORMAL" ] \
	|| die 1 "the stored env does not boot image$WANT_NORMAL normally — NOT rebooting. Send the maintainer this output."
# the two ways back, with this stick's slot numbers (TASKS #670). fw_setenv is /usr/sbin/fw_setenv on our firmware and on every
# Falcon firmware we know (the unpacked images: huawei, nokia, zyxel, oem, rel250925, stock2 — a bare name on each login PATH),
# so both lines work on either firmware; on a firmware that keeps it elsewhere the line names the path this run used.
case "$FW_SETENV" in /usr/sbin/fw_setenv|/usr/bin/fw_setenv|/sbin/fw_setenv|/bin/fw_setenv) FWS=fw_setenv; EITHER="each works on either firmware" ;;
	*) FWS=$FW_SETENV; EITHER="on our firmware the command is plain fw_setenv" ;; esac
# SELECT_NA: next_active decides, so each way back names it too (else U-Boot boots it once more and only then follows)
BACK_OLD=""; BACK_OURS=""
if [ "$SELKIND" = next_active ]; then BACK_OLD=" ; $FWS next_active $RUN"; BACK_OURS=" ; $FWS next_active $FREE"; fi
cat <<EOF
[$ME] ==================================================================
[$ME] DONE: our firmware is in image$FREE and starts from now on. Rebooting; in ~2 minutes: ssh root@$OUR_IP
[$ME] Your old firmware stays in image$RUN. Keep these two lines ($EITHER):
[$ME]   start the old firmware from now on:  $FWS committed_image $RUN$BACK_OLD ; reboot
[$ME]   start our firmware from now on:      $FWS image${FREE}_is_valid 1 ; $FWS committed_image $FREE$BACK_OURS ; reboot
[$ME] Our firmware never answers? Serial console, at the FALCON => prompt: run boot_image$RUN — then the first line.
[$ME] ==================================================================
EOF
sync
( sleep 1; reboot ) </dev/null >/dev/null 2>&1 &
sleep 15
# a stock shell may lack a working reboot: sysrq-b (the env is on flash)
if [ -w /proc/sysrq-trigger ]; then echo 1 > /proc/sys/kernel/sysrq 2>/dev/null || true; echo b > /proc/sysrq-trigger 2>/dev/null || true; fi
