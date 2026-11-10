#!/bin/sh
# g010sa_layout.sh (v1, 2026-11-10) — move a Nokia G-010S-A from its stock flash map to the SPS one, so that our firmware
# (6.8 MB) fits a slot. Run it ON the stick, as root, from the firmware it runs now (an older Peter-Pon, a 19.07 mod),
# BEFORE the web sysupgrade:
#
#     sh /tmp/g010sa_layout.sh        then copy /tmp/g010sa_backup off, reboot, and flash our image on the web page
#
# WHY (user, 2026-11-10: "写一个单独的切换env的脚本，用户sysupgrade前运行，然后web执行sysupgrade"): the stock map, which
# U-Boot passes on the kernel command line from its env (DATA: the user's unit's fw_printenv, 2026-11-10),
#     uboot 256k · uboot_env 512k · image0 6144k · image1 6144k (kernel1_offs 0x6C0000) · configfs 1024k · logfs 2112k ·
#     ri 64k · sfp 64k · ribackup 64k
# leaves a 6144 KiB slot; the SPS map every other Falcon stick uses (the user chose it, 2026-11-10)
#     uboot 256k · uboot_env 512k · image0 7424k · image1 8192k (kernel1_offs 0x800000)
# gives 7424 / 8192 KiB. It lives in the env only: addmtdparts0 / addmtdparts1, kernel1_offs, image1_addr.
#
# WHAT IT DOES, only from slot 0 (0xC0000 — its offset is the same in both maps; slot 1 moves, so running from it refuses):
#   1. saves ri / sfp / ribackup (this unit's RI and A2h page: the SPS image1 covers them, and the first upgrade into it
#      overwrites them) to /tmp/g010sa_backup;
#   2. makes U-Boot start slot 0 whatever the env held (committed_image 0, next_active 0, image0_is_valid 1, image1_is_valid
#      0, a bootcmd that boots slot 1 directly becomes `run flash_flash`) and raises max_kernel_size to our kernel's need;
#   3. erases the stock image1 (it is not running; it becomes the tail of the SPS image0 and the head of the SPS image1);
#   4. writes slot 1's map (kernel1_offs, image1_addr, addmtdparts1), then slot 0's (addmtdparts0) LAST.
# Every env write is one fw_setenv, read back. Every prefix of them boots slot 0 — on the stock map, or on the SPS map,
# where the running firmware's partition simply grows by the erased 1280 KiB. It does NOT reboot: copy the backup off first.
# After the reboot /proc/mtd shows linux 00740000 and image1 00800000; the web sysupgrade then fits either way an old
# firmware upgrades (in place into slot 0, or into slot 1 like the 19.07 mod and our platform.sh since e3d8a9f162).
#
# USAGE   sh g010sa_layout.sh [--dry-run]
# EXIT    0 done (or already done) · 1 a write failed (the message says the state) · 2 refused, nothing written · 3 usage
# SHELL NOTE: old busybox ash under `set -e` (install.sh's rule): no function or loop body ends in a `[ … ] && …` list.

set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin:$PATH
export PATH

ME=g010sa_layout
BACKUP=/tmp/g010sa_backup
NOKIA_MP0='setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),6144k(linux),6144k(image1),1024k(configfs),2112k(logfs),64k(ri),64k(sfp),64k(ribackup)'
NOKIA_MP1='setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),6144k(image0),6144k(linux),1024k(configfs),2112k(logfs),64k(ri),64k(sfp),64k(ribackup)'
SPS_MP0='setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(linux),8192k(image1)'
SPS_MP1='setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(image0),8192k(linux)'
# our kernel's uImage is 2,031,616 B (r678 build, 2026-11-09): + 10 % up to 64 KiB, as platform.sh check 6 sets it
MKS_MIN=230000

say() { echo "[$ME] $*"; }
die() { echo "[$ME] ERROR: $2" >&2; exit "$1"; }

DRY=0
case "${1:-}" in
	"") ;;
	--dry-run|-n) DRY=1 ;;
	-h|--help) sed -n '2,6p' "$0"; exit 0 ;;
	*) die 3 "unknown argument $1 (only --dry-run)" ;;
esac

for t in fw_printenv fw_setenv mtd dd md5sum sed cut; do
	command -v "$t" >/dev/null 2>&1 || die 2 "required tool '$t' not found on this firmware — refusing"
done
if command -v id >/dev/null 2>&1; then [ "$(id -u)" = 0 ] || die 2 "must run as root"; fi
getenv() { fw_printenv "$1" 2>/dev/null | sed -n "s/^$1=//p"; }
mtd_dev() { sed -n "s/^\(mtd[0-9]*\): [0-9a-fA-F]* [0-9a-fA-F]* \"$1\"\$/\1/p" /proc/mtd; }
mtd_size() { sed -n "s/^mtd[0-9]*: \([0-9a-fA-F]*\) [0-9a-fA-F]* \"$1\"\$/\1/p" /proc/mtd; }
setenv_rb() { # name value — one variable, read back
	fw_setenv "$1" "$2" || die 1 "fw_setenv $1 failed — $3"
	[ "$(getenv "$1")" = "$2" ] || die 1 "fw_setenv $1 did not take (read back '$(getenv "$1")') — $3"
	say "  $1 = $2"
}

# ---------------------------------------------------------------- already on the SPS map?
MP0=$(getenv addmtdparts0); MP1=$(getenv addmtdparts1); K1=$(getenv kernel1_offs)
if [ "$MP0" = "$SPS_MP0" ] && [ "$MP1" = "$SPS_MP1" ] && [ "$K1" = 0x800000 ]; then
	if [ "$(mtd_size linux)" = 00740000 ] || [ "$(mtd_size linux)" = 00800000 ]; then
		say "this stick already runs the SPS map (/proc/mtd: linux $(mtd_size linux)) — flash our image on the web page"
	else
		say "the env already holds the SPS map, the running kernel not yet: reboot, then flash our image on the web page"
	fi
	exit 0
fi

# ---------------------------------------------------------------- the stock map, every variable of it
# (slot 1's variables may already hold the SPS values: a run interrupted in step 4 is run again; addmtdparts0 goes last)
case "$(getenv ver)" in *2015.04*) ;; *) die 2 "U-Boot is '$(getenv ver)', not the G-010S-A's 2015.04 — this script is for the Nokia G-010S-A only" ;; esac
[ "$MP0" = "$NOKIA_MP0" ] || die 2 "addmtdparts0 is not the stock G-010S-A map — refusing (fw_printenv addmtdparts0: '$MP0')"
[ "$MP1" = "$NOKIA_MP1" ] || [ "$MP1" = "$SPS_MP1" ] || die 2 "addmtdparts1 is not the stock G-010S-A map — refusing (fw_printenv addmtdparts1: '$MP1')"
case "$K1" in 0x6C0000|0x6c0000|0x800000) ;; *) die 2 "kernel1_offs is '$K1', not the stock 0x6C0000 — refusing" ;; esac
case "$(getenv kernel0_offs)" in 0xC0000|0xc0000) ;; *) die 2 "kernel0_offs is '$(getenv kernel0_offs)', not 0xC0000 — refusing" ;; esac
for v in boot_image0 boot_image1 flash_flash; do
	[ -n "$(getenv "$v")" ] || die 2 "the env has no $v — not the boot chain this script knows; refusing"
done
for v in bootlimit altbootcmd upgrade_available bootcount; do
	[ -z "$(getenv "$v")" ] || die 2 "U-Boot has '$v' (a boot counter this script does not know) — refusing"
done

# the running slot, as U-Boot told the kernel: slot 0 is the one whose offset both maps share
MP=""; for w in $(cat /proc/cmdline); do case "$w" in mtdparts=*) MP=${w#mtdparts=} ;; esac; done
case "$MP" in
	*"6144k(linux),6144k(image1)"*) ;;
	*"6144k(image0),6144k(linux)"*) die 2 "this firmware runs from slot 1 (0x6C0000), which the SPS map moves. Start slot 0 first: fw_setenv committed_image 0 ; fw_setenv next_active 0 ; reboot — then run this again (slot 0 must hold a firmware that boots)" ;;
	*) die 2 "the kernel command line carries no stock G-010S-A mtdparts= (a RAM boot?) — refusing" ;;
esac
for p in uboot:00040000 uboot_env:00080000 linux:00600000 image1:00600000 ri:00010000 sfp:00010000 ribackup:00010000; do
	[ "$(mtd_size "${p%%:*}")" = "${p#*:}" ] || die 2 "/proc/mtd: \"${p%%:*}\" is '$(mtd_size "${p%%:*}")', expected ${p#*:} — refusing"
done
IMG1=/dev/$(mtd_dev image1)
if grep -q "^/dev/mtdblock${IMG1#/dev/mtd} " /proc/mounts; then die 2 "image1 ($IMG1) is mounted — refusing"; fi

# the env copies our tools write must be the ones U-Boot reads (install.sh v4.1's check)
ENVDEV=/dev/$(mtd_dev uboot_env)
[ -r /etc/fw_env.config ] || die 2 "no /etc/fw_env.config — the env layout cannot be checked; refusing"
N=0; OFFS=""
while read -r d o s rest; do
	case "$d" in ""|'#'*) continue ;; esac
	N=$((N + 1))
	[ "$d" = "$ENVDEV" ] || die 2 "/etc/fw_env.config names $d, not $ENVDEV (uboot_env) — refusing"
	[ "$((s))" = $((0x10000)) ] || die 2 "/etc/fw_env.config: env size $s, expected 0x10000 — refusing"
	OFFS="$OFFS $((o))"
done < /etc/fw_env.config
case "$N:$OFFS" in "2: 0 $((0x40000))"|"2: $((0x40000)) 0") ;; *) die 2 "/etc/fw_env.config holds $N env cop(ies) at$OFFS, expected 0x0 and 0x40000 — refusing" ;; esac

# ---------------------------------------------------------------- the plan
MKS=$(getenv max_kernel_size); MKS=${MKS#0[xX]}
case "$MKS" in ""|*[!0-9a-fA-F]*) MKS=0 ;; esac
NEED_MKS=0; if [ $((0x$MKS)) -lt $((0x$MKS_MIN)) ]; then NEED_MKS=1; fi
BOOTCMD=$(getenv bootcmd | sed 's/  */ /g; s/^ //; s/[ ;]*$//')
say "running slot 0 (0xC0000) on the stock map; U-Boot $(getenv ver)"
say "env now: bootcmd='$BOOTCMD' committed_image=$(getenv committed_image) next_active=$(getenv next_active) image0_is_valid=$(getenv image0_is_valid) image1_is_valid=$(getenv image1_is_valid) max_kernel_size=$(getenv max_kernel_size)"
say "will: back up ri/sfp/ribackup to $BACKUP · start slot 0 for good · erase the stock image1 ($IMG1) · move to the SPS map:"
say "  image0 0xC0000 7424k · image1 0x800000 8192k (configfs, logfs, ri, sfp, ribackup leave the map)"
if [ "$DRY" = 1 ]; then say "DRY RUN — nothing written"; exit 0; fi

# ---------------------------------------------------------------- 1. backup
mkdir -p "$BACKUP"
for p in ri sfp ribackup; do
	dd if="/dev/$(mtd_dev $p)" of="$BACKUP/$p.bin" bs=65536 2>/dev/null || die 2 "backup of $p failed — nothing written"
done
fw_printenv > "$BACKUP/fw_printenv.txt" 2>/dev/null || true
( cd "$BACKUP" && md5sum ri.bin sfp.bin ribackup.bin > MD5SUMS )
say "saved $BACKUP (ri.bin sfp.bin ribackup.bin; fw_printenv.txt holds your GPON serial/password — keep it private)"

# ---------------------------------------------------------------- 2. start slot 0 for good
STATE="nothing that changes the boot is written yet; the stick boots as before"
case "$BOOTCMD" in "run boot_image1") setenv_rb bootcmd 'run flash_flash' "$STATE" ;; esac
setenv_rb image0_is_valid 1 "$STATE"
setenv_rb committed_image 0 "$STATE"
setenv_rb next_active 0 "$STATE"
setenv_rb image1_is_valid 0 "$STATE"
if [ "$NEED_MKS" = 1 ]; then setenv_rb max_kernel_size "$MKS_MIN" "$STATE"; fi

# ---------------------------------------------------------------- 3. erase the stock image1
STATE="the stick still boots slot 0 on the stock map; run this script again"
say "erasing $IMG1 (the stock image1, 6144k)..."
mtd erase image1 >/dev/null 2>&1 || die 1 "mtd erase image1 failed — $STATE"

# ---------------------------------------------------------------- 4. the SPS map: slot 1 first, slot 0 last
setenv_rb kernel1_offs 0x800000 "$STATE"
setenv_rb image1_addr 0xB0800000 "$STATE"
setenv_rb addmtdparts1 "$SPS_MP1" "$STATE"
setenv_rb addmtdparts0 "$SPS_MP0" "the stick still boots slot 0 on the stock map; run this script again"

cat <<EOF
[$ME] ==================================================================
[$ME] DONE: the env holds the SPS map; slot 0 starts. Nothing rebooted yet.
[$ME]   1. copy the backup off now (/tmp is lost at the reboot):  scp -O 'root@<stick-ip>:$BACKUP/*' .
[$ME]   2. reboot
[$ME]   3. check: grep -E 'linux|image1' /proc/mtd   ->  linux 00740000, image1 00800000
[$ME]   4. flash our ...-erofs-sysupgrade.bin on the web page (System > Backup / Flash Firmware)
[$ME] ==================================================================
EOF
