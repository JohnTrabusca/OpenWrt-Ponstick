#!/bin/sh
# Standalone external migration/upgrade script for MaxLinear PRX126 / PRX300 SFP+ PON sticks.
# Installs an OpenWrt prx300 erofs-sysupgrade.bin (or squashfs-sysupgrade.bin) from stock
# (0.0.7 / 0.0.9 / BFW) or 8311 firmware onto the inactive dual-bank slot with safe UBI
# resizing and U-Boot A/B trial-boot env updates.

set -u

WORKDIR="/tmp/prx126_upg"
RAM_ROOT="/tmp/root"
MIN_TMP_KB=32768
MIN_KERNEL_VOL_BYTES=6291456
MIN_ROOTFS_VOL_BYTES=10485760

TAR_FILE=""
FORCE_MODE="auto"
TARGET_BANK_ARG=""
OPT_VALIDATE=0
OPT_YES=0
OPT_REBOOT=0
OPT_KEEP_IP=1
OPT_MIGRATE_PON=0
OPT_MIGRATE_8311=0
CLEANUP_ON_ERR=1
CLI_IP=""
CLI_MASK=""
CLI_GW=""

die() {
	echo "ERROR: $*" >&2
	if [ "${CLEANUP_ON_ERR:-1}" -eq 1 ] && [ -n "${WORKDIR:-}" ] && [ -d "$WORKDIR" ]; then
		rm -rf "$WORKDIR" 2>/dev/null || true
	fi
	exit 1
}

warn() {
	echo "WARNING: $*" >&2
}

info() {
	echo "==> $*"
}

usage() {
	cat <<'EOF'
Usage: prx126-upgrade.sh [options] <openwrt-lantiq-prx300-...-erofs-sysupgrade.bin>

External migration tool for upgrading a PRX126 / PRX300 SFP+ stick from stock
firmware (0.0.7 / 0.0.9 / BFW) or 8311 firmware to this OpenWrt 6.18 firmware.

Options:
  -v, --validate        Validate image and print UBI/network/PON migration plan without flashing
  -y, --yes             Non-interactive mode (answer yes to confirmation prompts)
  -r, --reboot          Reboot automatically after direct-mode upgrade (stage2 always reboots)
      --bank <A|B>      Override target bank (default: inactive bank)
      --ip <ADDR>       Set management LAN IPv4 address on first boot
      --netmask <MASK>  Set management LAN IPv4 netmask (e.g. 255.255.255.0)
      --gateway <GW>    Set management LAN IPv4 gateway
      --no-keep-ip      Do not preserve current management IP (resets first-boot LAN to 192.168.1.1)
      --migrate-pon     Migrate PON identity (SN/Vendor/Equip/HW/SW/LOID/MgmtVLAN/MIB) into gpon.onu
      --no-migrate-pon  Do not migrate PON identity (default)
      --migrate-8311    Force reading 8311_* U-Boot env vars when migrating PON / network settings
      --direct          Force direct flashing (only safe when rootfs_data is NOT mounted)
      --stage2          Force procd stage2 ramfs upgrade (required when rootfs_data is mounted)
  -h, --help            Show this help message

Examples:
  # 1. Validate image & inspect plan (dry run):
  sh /tmp/prx126-upgrade.sh --validate /tmp/sysupgrade.bin

  # 2. Upgrade from stock 0.0.7 / 0.0.9 (keeps current management IP):
  sh /tmp/prx126-upgrade.sh /tmp/sysupgrade.bin

  # 3. Upgrade from 8311 and migrate PON settings non-interactively:
  sh /tmp/prx126-upgrade.sh -y -r --migrate-pon /tmp/sysupgrade.bin
EOF
}

yesno() {
	local default="${1:-n}"
	local ans=""
	if [ "$OPT_YES" -eq 1 ]; then
		return 0
	fi
	read -r ans || ans=""
	ans=$(printf '%s' "$ans" | tr 'A-Z' 'a-z')
	[ -z "$ans" ] && ans="$default"
	case "$ans" in
		y|yes) return 0 ;;
		*) return 1 ;;
	esac
}

sh_quote() {
	printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

abs_path() {
	local p="$1"
	local d b
	[ -n "$p" ] || return 1
	if command -v readlink >/dev/null 2>&1; then
		d=$(readlink -f "$p" 2>/dev/null)
		if [ -n "$d" ] && [ -f "$d" ]; then
			printf '%s\n' "$d"
			return 0
		fi
	fi
	case "$p" in
		/*) d=$(dirname "$p"); b=$(basename "$p") ;;
		*)  d=$(dirname "$PWD/$p"); b=$(basename "$p") ;;
	esac
	(cd "$d" 2>/dev/null && printf '%s/%s\n' "$(pwd)" "$b")
}

valid_ipv4_syntax() {
	local ip="$1"
	local o1 o2 o3 o4 rest oldifs
	case "$ip" in
		*[!0-9.]*|""|.*|*.|*..*) return 1 ;;
	esac
	oldifs="$IFS"
	IFS='.'
	set -- $ip
	IFS="$oldifs"
	[ "$#" -eq 4 ] || return 1
	o1="$1"; o2="$2"; o3="$3"; o4="$4"
	for rest in "$o1" "$o2" "$o3" "$o4"; do
		case "$rest" in
			""|*[!0-9]*) return 1 ;;
		esac
		[ "$rest" -ge 0 ] 2>/dev/null && [ "$rest" -le 255 ] 2>/dev/null || return 1
	done
	return 0
}

valid_host_ipv4() {
	local ip="$1"
	local o1 oldifs
	valid_ipv4_syntax "$ip" || return 1
	oldifs="$IFS"
	IFS='.'
	set -- $ip
	IFS="$oldifs"
	o1="$1"
	[ "$o1" -ge 1 ] && [ "$o1" -le 223 ] && [ "$o1" -ne 127 ] || return 1
	[ "$ip" != "255.255.255.255" ] || return 1
	return 0
}

mask_to_prefix() {
	local mask="$1"
	local o octets seen_zero=0 p=0
	valid_ipv4_syntax "$mask" || return 1
	octets=$(printf '%s' "$mask" | tr '.' ' ')
	for o in $octets; do
		if [ "$seen_zero" -eq 1 ]; then
			[ "$o" -eq 0 ] || return 1
			continue
		fi
		case "$o" in
			255) p=$((p + 8)) ;;
			254) p=$((p + 7)); seen_zero=1 ;;
			252) p=$((p + 6)); seen_zero=1 ;;
			248) p=$((p + 5)); seen_zero=1 ;;
			240) p=$((p + 4)); seen_zero=1 ;;
			224) p=$((p + 3)); seen_zero=1 ;;
			192) p=$((p + 2)); seen_zero=1 ;;
			128) p=$((p + 1)); seen_zero=1 ;;
			0)   seen_zero=1 ;;
			*)   return 1 ;;
		esac
	done
	[ "$p" -ge 1 ] && [ "$p" -le 32 ] || return 1
	printf '%s\n' "$p"
}

prefix_to_mask() {
	local p="$1"
	local i=0 out="" rem val
	case "$p" in
		""|*[!0-9]*) return 1 ;;
	esac
	[ "$p" -ge 1 ] && [ "$p" -le 32 ] || return 1
	rem="$p"
	while [ "$i" -lt 4 ]; do
		if [ "$rem" -ge 8 ]; then
			val=255
			rem=$((rem - 8))
		elif [ "$rem" -gt 0 ]; then
			case "$rem" in
				7) val=254 ;;
				6) val=252 ;;
				5) val=248 ;;
				4) val=240 ;;
				3) val=224 ;;
				2) val=192 ;;
				1) val=128 ;;
			esac
			rem=0
		else
			val=0
		fi
		[ -z "$out" ] && out="$val" || out="$out.$val"
		i=$((i + 1))
	done
	printf '%s\n' "$out"
}

mask_serial_preview() {
	local s="$1"
	local n
	[ -n "$s" ] || { printf '(unset)'; return; }
	n=${#s}
	if [ "$n" -gt 4 ]; then
		printf '%s********' "$(printf '%s' "$s" | cut -c1-4)"
	else
		printf '%s' "$s"
	fi
}

mask_secret_preview() {
	local s="$1"
	[ -n "$s" ] && printf '<set (masked)>' || printf '(unset)'
}

find_mtd_index() {
	awk -F: -v name="\"$1\"" '$0 ~ name { gsub(/[^0-9]/, "", $1); print $1; exit }' /proc/mtd
}

ubi_sysfs_dir() {
	local vol_name="$1"
	local dir
	for dir in /sys/class/ubi/ubi0_*; do
		if [ -f "$dir/name" ] && [ "$(cat "$dir/name" 2>/dev/null)" = "$vol_name" ]; then
			printf '%s\n' "$dir"
			return 0
		fi
	done
	return 1
}

ubi_vol_node() {
	local dir
	dir=$(ubi_sysfs_dir "$1") || return 1
	printf '/dev/%s\n' "${dir##*/}"
}

ubi_vol_bytes() {
	local dir ebs usz
	dir=$(ubi_sysfs_dir "$1") || return 1
	ebs=$(cat "$dir/reserved_ebs" 2>/dev/null)
	usz=$(cat "$dir/usable_eb_size" 2>/dev/null)
	if [ -n "$ebs" ] && [ -n "$usz" ]; then
		printf '%s\n' "$((ebs * usz))"
		return 0
	fi
	command -v ubinfo >/dev/null 2>&1 || return 1
	ubinfo /dev/ubi0 -N "$1" 2>/dev/null | grep "Size:" | tr '(),' '   ' | awk '{print $4}'
}

ubi_data_bytes() {
	local dir
	dir=$(ubi_sysfs_dir "$1") || { printf '0\n'; return 1; }
	cat "$dir/data_bytes" 2>/dev/null || printf '0\n'
}

ubi_avail_bytes() {
	local avail eb
	avail=$(cat /sys/class/ubi/ubi0/avail_eraseblocks 2>/dev/null)
	eb=$(cat /sys/class/ubi/ubi0/eraseblock_size 2>/dev/null)
	[ -n "$avail" ] && [ -n "$eb" ] && printf '%s\n' "$((avail * eb))" || printf '0\n'
}

ubi_mknodes() {
	local d name dev maj min
	for d in /sys/class/ubi/ubi0 /sys/class/ubi/ubi0_*; do
		[ -f "$d/dev" ] || continue
		name="${d##*/}"
		[ -c "/dev/$name" ] && continue
		dev=$(cat "$d/dev")
		maj="${dev%:*}"
		min="${dev#*:}"
		mknod "/dev/$name" c "$maj" "$min" || return 1
	done
}

is_rootfs_data_mounted() {
	local rdev rdir rname mp fstype dev
	rdir=$(ubi_sysfs_dir "rootfs_data" 2>/dev/null) || rdir=""
	rname=""
	[ -n "$rdir" ] && rname="${rdir##*/}"
	while read -r dev mp fstype _; do
		[ "$fstype" = "ubifs" ] || continue
		case "$dev" in
			ubi0:rootfs_data|ubi0_*)
				if [ "$dev" = "ubi0:rootfs_data" ] || [ -z "$rname" ] || [ "${dev##*/}" = "$rname" ]; then
					return 0
				fi
				;;
			/dev/ubi0_*)
				if [ -n "$rname" ] && [ "${dev#/dev/}" = "$rname" ]; then
					return 0
				fi
				;;
		esac
		[ "$mp" = "/overlay" ] && return 0
	done < /proc/mounts
	return 1
}

read_fwenv() {
	local val
	if val=$(fw_printenv -n "$1" 2>/dev/null); then
		printf '%s\n' "$val"
		return 0
	fi
	val=$(fw_printenv "$1" 2>/dev/null) || return 1
	case "$val" in
		"$1"=*) printf '%s\n' "${val#*=}" ;;
		*) printf '%s\n' "$val" ;;
	esac
}

get_tmp_free_kb() {
	local total="" kb="" line=""
	line=$(df -k /tmp 2>/dev/null | awk 'NR > 1 && NF >= 5 { print $(NF-4), $(NF-2); exit }')
	if [ -n "$line" ]; then
		total="${line%% *}"
		kb="${line#* }"
	fi
	case "$total" in
		""|*[!0-9]*|0) kb="" ;;
	esac
	case "$kb" in
		""|*[!0-9]*) kb="" ;;
	esac
	if [ -z "$kb" ]; then
		kb=$(awk '/^MemAvailable:/ { print $2; exit }' /proc/meminfo 2>/dev/null)
	fi
	if [ -z "$kb" ]; then
		kb=$(awk '/^MemFree:/ { print $2; exit }' /proc/meminfo 2>/dev/null)
	fi
	case "$kb" in
		""|*[!0-9]*) kb="0" ;;
	esac
	printf '%s\n' "$kb"
}

read_magic4() {
	local skip="${2:-0}"
	if command -v hexdump >/dev/null 2>&1; then
		hexdump -v -s "$skip" -n 4 -e '4/1 "%02x"' "$1" 2>/dev/null
	elif command -v od >/dev/null 2>&1; then
		od -An -tx1 -j "$skip" -N4 "$1" 2>/dev/null | tr -d ' \n'
	else
		printf 'SKIP\n'
	fi
}

read_exact_bytes() {
	local size="$1" node="$2" blocks rem
	if head -c 1 /dev/null >/dev/null 2>&1; then
		head -c "$size" "$node"
	else
		blocks=$((size / 4096))
		rem=$((size % 4096))
		{
			[ "$blocks" -gt 0 ] && dd bs=4096 count="$blocks" 2>/dev/null
			[ "$rem" -gt 0 ] && dd bs=1 count="$rem" 2>/dev/null
		} < "$node"
	fi
}

uci_get_safe() {
	command -v uci >/dev/null 2>&1 || return 1
	uci -q get "$1" 2>/dev/null
}

detect_source_os() {
	SRC_OS="stock"
	if [ -f /etc/8311_version ] || [ -f /lib/8311.sh ]; then
		SRC_OS="8311"
		return 0
	fi
	if [ -f /tmp/sysinfo/board_name ] && grep -q 'maxlinear,prx126-sfp-pon' /tmp/sysinfo/board_name 2>/dev/null; then
		case "$(uname -r 2>/dev/null)" in
			6.*) SRC_OS="openwrt-6.18" ;;
		esac
	fi
}

parse_ip_prefix_pair() {
	local raw="$1"
	local mask_in="$2"
	local ip_part pfx_part m=""
	case "$raw" in
		*/*)
			ip_part="${raw%%/*}"
			pfx_part="${raw#*/}"
			;;
		*)
			ip_part="$raw"
			pfx_part=""
			;;
	esac
	valid_host_ipv4 "$ip_part" || return 1
	if [ -n "$pfx_part" ]; then
		m=$(prefix_to_mask "$pfx_part" 2>/dev/null) || return 1
	elif [ -n "$mask_in" ] && mask_to_prefix "$mask_in" >/dev/null 2>&1; then
		m="$mask_in"
		pfx_part=$(mask_to_prefix "$m")
	else
		m="255.255.255.0"
		pfx_part="24"
	fi
	printf '%s %s %s\n' "$ip_part" "$m" "$pfx_part"
}

detect_management_network() {
	local cand_ip="" cand_mask="" cand_gw="" parsed="" iface first_ip=""

	# 1. Try UCI interfaces in priority order
	for iface in lan lct mgmt; do
		first_ip=$(uci_get_safe "network.${iface}.ipaddr" | awk '{print $1}')
		if [ -n "$first_ip" ]; then
			cand_mask=$(uci_get_safe "network.${iface}.netmask")
			cand_gw=$(uci_get_safe "network.${iface}.gateway")
			parsed=$(parse_ip_prefix_pair "$first_ip" "$cand_mask" 2>/dev/null) && {
				cand_ip="${parsed%% *}"
				parsed="${parsed#* }"
				cand_mask="${parsed%% *}"
				break
			}
		fi
	done

	# 2. Try live interfaces via ip or ifconfig
	if [ -z "$cand_ip" ] && command -v ip >/dev/null 2>&1; then
		for iface in br-lan eth0_0_1_lct lct mgmt eth0_0; do
			first_ip=$(ip -4 addr show dev "$iface" 2>/dev/null | awk '/inet / {print $2; exit}')
			if [ -n "$first_ip" ]; then
				parsed=$(parse_ip_prefix_pair "$first_ip" "" 2>/dev/null) && {
					cand_ip="${parsed%% *}"
					parsed="${parsed#* }"
					cand_mask="${parsed%% *}"
					break
				}
			fi
		done
	fi
	if [ -z "$cand_ip" ] && command -v ifconfig >/dev/null 2>&1; then
		for iface in br-lan eth0_0_1_lct lct mgmt eth0_0; do
			first_ip=$(ifconfig "$iface" 2>/dev/null | sed -n 's/.*inet addr:\([0-9.]*\).*/\1/p' | head -n 1)
			cand_mask=$(ifconfig "$iface" 2>/dev/null | sed -n 's/.*Mask:\([0-9.]*\).*/\1/p' | head -n 1)
			if [ -n "$first_ip" ]; then
				parsed=$(parse_ip_prefix_pair "$first_ip" "$cand_mask" 2>/dev/null) && {
					cand_ip="${parsed%% *}"
					parsed="${parsed#* }"
					cand_mask="${parsed%% *}"
					break
				}
			fi
		done
	fi

	# 3. Try 8311 fwenvs if applicable
	if [ -z "$cand_ip" ] && { [ "$SRC_OS" = "8311" ] || [ "$OPT_MIGRATE_8311" -eq 1 ]; }; then
		first_ip=$(read_fwenv 8311_ipaddr)
		cand_mask=$(read_fwenv 8311_netmask)
		if [ -n "$first_ip" ]; then
			if [ -n "$cand_mask" ] && ! mask_to_prefix "$cand_mask" >/dev/null 2>&1; then
				warn "Ignoring invalid 8311_netmask '$cand_mask', using 255.255.255.0 (/24)"
				cand_mask=""
			fi
			parsed=$(parse_ip_prefix_pair "$first_ip" "$cand_mask" 2>/dev/null) && {
				cand_ip="${parsed%% *}"
				parsed="${parsed#* }"
				cand_mask="${parsed%% *}"
			}
		fi
	fi

	# 4. Fallback to live default route or 8311 env for gateway
	if [ -z "$cand_gw" ] && command -v ip >/dev/null 2>&1; then
		cand_gw=$(ip -4 route show default 2>/dev/null | awk '/default via / {print $3; exit}')
	fi
	if [ -z "$cand_gw" ] && command -v route >/dev/null 2>&1; then
		cand_gw=$(route -n 2>/dev/null | awk '$1 == "0.0.0.0" && $2 != "0.0.0.0" {print $2; exit}')
	fi
	if [ -z "$cand_gw" ] && { [ "$SRC_OS" = "8311" ] || [ "$OPT_MIGRATE_8311" -eq 1 ]; }; then
		cand_gw=$(read_fwenv 8311_gateway)
	fi

	# Apply explicit CLI overrides
	if [ -n "$CLI_IP" ]; then
		parsed=$(parse_ip_prefix_pair "$CLI_IP" "${CLI_MASK:-$cand_mask}" 2>/dev/null) \
			|| die "Invalid --ip value '$CLI_IP'"
		cand_ip="${parsed%% *}"
		parsed="${parsed#* }"
		cand_mask="${parsed%% *}"
	elif [ -n "$CLI_MASK" ]; then
		mask_to_prefix "$CLI_MASK" >/dev/null 2>&1 || die "Invalid --netmask value '$CLI_MASK'"
		cand_mask="$CLI_MASK"
	fi
	if [ -n "$CLI_GW" ]; then
		valid_host_ipv4 "$CLI_GW" || die "Invalid --gateway value '$CLI_GW'"
		cand_gw="$CLI_GW"
	fi

	MIG_IP="$cand_ip"
	MIG_MASK="${cand_mask:-255.255.255.0}"
	MIG_PREFIX=$(mask_to_prefix "$MIG_MASK" 2>/dev/null) || {
		warn "Invalid detected netmask '$MIG_MASK', falling back to 255.255.255.0 (/24)"
		MIG_MASK="255.255.255.0"
		MIG_PREFIX="24"
	}
	MIG_GW=""
	if [ -n "$cand_gw" ]; then
		if [ "$cand_gw" = "$MIG_IP" ]; then
			MIG_GW=""
		elif valid_host_ipv4 "$cand_gw"; then
			MIG_GW="$cand_gw"
		else
			warn "Ignoring invalid gateway '$cand_gw'"
		fi
	fi
}

valid_vid_num() {
	case "$1" in
		""|*[!0-9]*) return 1 ;;
		*) [ "$1" -ge 1 ] && [ "$1" -le 4094 ] ;;
	esac
}

format_mcast_vlan() {
	local mv="$1" ms="$2" lhs rhs rvid rp

	[ -z "$mv" ] && return 0
	case "$mv" in
		*:*)
			lhs="${mv%%:*}"
			rhs="${mv#*:}"
			valid_vid_num "$rhs" || return 0
			;;
		*)
			lhs="$mv"
			rhs=""
			;;
	esac
	case "$lhs" in
		*@*)
			rvid="${lhs%@*}"
			rp="${lhs#*@}"
			case "$rp" in
				[0-7]) ;;
				*) return 0 ;;
			esac
			;;
		*)
			rvid="$lhs"
			;;
	esac
	valid_vid_num "$rvid" || return 0
	if [ -n "$rhs" ]; then
		printf '%s\n' "$mv"
	elif valid_vid_num "$ms"; then
		printf '%s:%s\n' "$mv" "$ms"
	else
		printf '%s\n' "$mv"
	fi
}

collect_pon_migration() {
	local raw_mib vid use_8311=0 mv ms iv

	PON_NSERIAL=""
	PON_VENDOR=""
	PON_EQUIP=""
	PON_ONTV=""
	PON_SW1=""
	PON_SW2=""
	PON_LOID=""
	PON_LPWD=""
	PON_MGMT_VLAN=""
	PON_MCAST_VLAN=""
	PON_IGMP_VER=""
	PON_MIB=""

	[ "$SRC_OS" = "8311" ] || [ "$OPT_MIGRATE_8311" -eq 1 ] && use_8311=1

	if [ "$use_8311" -eq 1 ]; then
		PON_NSERIAL=$(read_fwenv 8311_gpon_sn)
		PON_VENDOR=$(read_fwenv 8311_vendor_id)
		PON_EQUIP=$(read_fwenv 8311_equipment_id)
		PON_ONTV=$(read_fwenv 8311_hw_ver)
		PON_SW1=$(read_fwenv 8311_sw_verA)
		PON_SW2=$(read_fwenv 8311_sw_verB)
		PON_LOID=$(read_fwenv 8311_loid)
		PON_LPWD=$(read_fwenv 8311_lpwd)
		vid=$(read_fwenv 8311_lct_vlan)
		case "$vid" in
			""|*[!0-9]*) ;;
			*) [ "$vid" -ge 1 ] && [ "$vid" -le 4094 ] && PON_MGMT_VLAN="$vid" ;;
		esac
		raw_mib=$(read_fwenv 8311_mib_file)
		[ -n "$raw_mib" ] && PON_MIB=$(basename "$raw_mib")
	elif [ "$SRC_OS" = "openwrt-6.18" ]; then
		PON_NSERIAL=$(uci_get_safe gpon.onu.nSerial)
		PON_VENDOR=$(uci_get_safe gpon.onu.vendor_id)
		PON_EQUIP=$(uci_get_safe gpon.onu.equipment_id)
		PON_ONTV=$(uci_get_safe gpon.onu.ont_version)
		PON_SW1=$(uci_get_safe gpon.onu.omcid_version)
		PON_SW2=$(uci_get_safe gpon.onu.omcid_version2)
		PON_LOID=$(uci_get_safe gpon.onu.omci_loid)
		PON_LPWD=$(uci_get_safe gpon.onu.omci_lpwd)
		PON_MGMT_VLAN=$(uci_get_safe gpon.onu.mgmt_vlan)
		mv=$(uci_get_safe gpon.onu.mcast_vlan)
		PON_MCAST_VLAN=$(format_mcast_vlan "$mv" "")
		iv=$(uci_get_safe gpon.onu.igmp_version)
		case "$iv" in 1|2|3) PON_IGMP_VER="$iv" ;; esac
		raw_mib=$(uci_get_safe gpon.onu.mib_file)
		[ -n "$raw_mib" ] && PON_MIB=$(basename "$raw_mib")
	else
		PON_NSERIAL=$(uci_get_safe gpon.ploam.nSerial)
		PON_VENDOR=$(uci_get_safe gpon.onu.vendor_id)
		PON_EQUIP=$(uci_get_safe gpon.onu.equipment_id)
		mv=$(uci_get_safe stick.settings.multicast_vlan)
		[ -z "$mv" ] && mv=$(uci_get_safe gpon.onu.mvlan)
		[ -z "$mv" ] && mv=$(uci_get_safe gpon.onu.mcast_vlan)
		ms=$(uci_get_safe stick.settings.mvlansource)
		[ -z "$ms" ] && ms=$(uci_get_safe gpon.onu.mvlansource)
		PON_MCAST_VLAN=$(format_mcast_vlan "$mv" "$ms")
		iv=$(uci_get_safe stick.settings.igmp_version)
		[ -z "$iv" ] && iv=$(uci_get_safe gpon.onu.igmp_version)
		case "$iv" in 1|2|3) PON_IGMP_VER="$iv" ;; esac
		raw_mib=$(uci_get_safe omci.default.mib_file)
		[ -n "$raw_mib" ] && PON_MIB=$(basename "$raw_mib")
	fi
}

build_backup_archive() {
	local mig="$WORKDIR/cfgroot/etc/uci-defaults/99-prx-migrate"
	local need_net=0 need_pon=0

	HAS_BACKUP=0
	if [ "$OPT_KEEP_IP" -eq 1 ] && [ -n "$MIG_IP" ]; then
		if [ "$MIG_IP" != "192.168.1.1" ] || [ "$MIG_PREFIX" != "24" ] || [ -n "$MIG_GW" ]; then
			need_net=1
		fi
	fi
	if [ "$OPT_MIGRATE_PON" -eq 1 ]; then
		if [ -n "${PON_NSERIAL}${PON_VENDOR}${PON_EQUIP}${PON_ONTV}${PON_SW1}${PON_SW2}${PON_LOID}${PON_LPWD}${PON_MGMT_VLAN}${PON_MCAST_VLAN}${PON_IGMP_VER}${PON_MIB}" ]; then
			need_pon=1
		fi
	fi
	if [ "$need_net" -eq 0 ] && [ "$need_pon" -eq 0 ]; then
		return 0
	fi

	mkdir -p "$WORKDIR/cfgroot/etc/uci-defaults" || die "Failed to create migration cfg dir"
	{
		echo "#!/bin/sh"
		if [ "$need_net" -eq 1 ]; then
			echo "uci -q del network.lan.ipaddr"
			echo "uci -q del network.lan.netmask"
			echo "uci set network.lan.proto='static'"
			echo "uci add_list network.lan.ipaddr=$(sh_quote "${MIG_IP}/${MIG_PREFIX}")"
			if [ -n "$MIG_GW" ]; then
				echo "uci set network.lan.gateway=$(sh_quote "$MIG_GW")"
			else
				echo "uci -q del network.lan.gateway"
			fi
			echo "uci commit network"
		fi
		if [ "$need_pon" -eq 1 ]; then
			[ -n "$PON_NSERIAL" ]   && echo "uci set gpon.onu.nSerial=$(sh_quote "$PON_NSERIAL")"
			[ -n "$PON_VENDOR" ]    && echo "uci set gpon.onu.vendor_id=$(sh_quote "$PON_VENDOR")"
			[ -n "$PON_EQUIP" ]     && echo "uci set gpon.onu.equipment_id=$(sh_quote "$PON_EQUIP")"
			[ -n "$PON_ONTV" ]      && echo "uci set gpon.onu.ont_version=$(sh_quote "$PON_ONTV")"
			[ -n "$PON_SW1" ]       && echo "uci set gpon.onu.omcid_version=$(sh_quote "$PON_SW1")"
			[ -n "$PON_SW2" ]       && echo "uci set gpon.onu.omcid_version2=$(sh_quote "$PON_SW2")"
			[ -n "$PON_LOID" ]      && echo "uci set gpon.onu.omci_loid=$(sh_quote "$PON_LOID")"
			[ -n "$PON_LPWD" ]      && echo "uci set gpon.onu.omci_lpwd=$(sh_quote "$PON_LPWD")"
			[ -n "$PON_MGMT_VLAN" ] && echo "uci set gpon.onu.mgmt_vlan=$(sh_quote "$PON_MGMT_VLAN")"
			[ -n "$PON_MCAST_VLAN" ] && echo "uci set gpon.onu.mcast_vlan=$(sh_quote "$PON_MCAST_VLAN")"
			[ -n "$PON_IGMP_VER" ]   && echo "uci set gpon.onu.igmp_version=$(sh_quote "$PON_IGMP_VER")"
			if [ -n "$PON_MIB" ]; then
				echo "if [ -f $(sh_quote "/etc/mibs/${PON_MIB}") ]; then"
				echo "	uci set gpon.onu.mib_file=$(sh_quote "$PON_MIB")"
				echo "fi"
			fi
			echo "uci commit gpon"
		fi
		echo "exit 0"
	} > "$mig" || die "Failed to write $mig"
	chmod 755 "$mig"

	tar -czf "$WORKDIR/sysupgrade.tgz" -C "$WORKDIR/cfgroot" etc || die "Failed to create sysupgrade.tgz"
	rm -rf "$WORKDIR/cfgroot"
	HAS_BACKUP=1
}

write_flash_scripts() {
	local m="$1"
	local env_file="$WORKDIR/plan.env"
	local script_file="$WORKDIR/do_flash.sh"

	cat > "$env_file" <<EOF
FLASH_MODE=$(sh_quote "$m")
WORKDIR=$(sh_quote "$WORKDIR")
MTD_NUM=$(sh_quote "$MTD_NUM")
TARGET_BANK=$(sh_quote "$TARGET_BANK")
ACTIVE_BANK=$(sh_quote "$ACTIVE_BANK")
KERNEL_SIZE=$(sh_quote "$KERNEL_SIZE")
KERNEL_HASH=$(sh_quote "$KERNEL_HASH")
ROOTFS_SIZE=$(sh_quote "$ROOTFS_SIZE")
ROOTFS_HASH=$(sh_quote "$ROOTFS_HASH")
HASH_CMD=$(sh_quote "$HASH_CMD")
ALLOC_KSIZE=$(sh_quote "$ALLOC_KSIZE")
ALLOC_RSIZE=$(sh_quote "$ALLOC_RSIZE")
NEED_K_RESIZE=$(sh_quote "$NEED_K_RESIZE")
NEED_R_RESIZE=$(sh_quote "$NEED_R_RESIZE")
NEED_RESIZE=$(sh_quote "$NEED_RESIZE")
NEED_BC_CLONE=$(sh_quote "$NEED_BC_CLONE")
NEED_BC_RESIZE=$(sh_quote "$NEED_BC_RESIZE")
BC_SIZE=$(sh_quote "$BC_SIZE")
BC_SRC_VOL=$(sh_quote "$BC_SRC_VOL")
BC_TGT_VOL=$(sh_quote "$BC_TGT_VOL")
RESET_BOOTCMD=$(sh_quote "$RESET_BOOTCMD")
NEW_BOOTCMD=$(sh_quote "$NEW_BOOTCMD")
FIX_FLASHARGS=$(sh_quote "$FIX_FLASHARGS")
NEW_FLASHARGS=$(sh_quote "$NEW_FLASHARGS")
HAS_BACKUP=$(sh_quote "$HAS_BACKUP")
EOF

	cat > "$script_file" <<'EOF'
#!/bin/sh
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH

. /tmp/prx126_upg/plan.env

if [ "$FLASH_MODE" = "stage2" ] && [ -c /dev/console ]; then
	exec >/dev/console 2>&1
fi

log() {
	echo "[prx126-upgrade] $*"
}

abort_flash() {
	echo "[prx126-upgrade] FATAL: $*" >&2
	if [ "$FLASH_MODE" = "stage2" ]; then
		echo "[prx126-upgrade] Leaving U-Boot boot bank untouched; rebooting to recover." >&2
		sync
		umount -a 2>/dev/null || true
		reboot -f 2>/dev/null || echo b 2>/dev/null >/proc/sysrq-trigger
	fi
	exit 1
}

ubi_sysfs_dir() {
	local d
	for d in /sys/class/ubi/ubi0_*; do
		if [ -f "$d/name" ] && [ "$(cat "$d/name" 2>/dev/null)" = "$1" ]; then
			printf '%s\n' "$d"
			return 0
		fi
	done
	return 1
}

ubi_vol_node() {
	local d
	d=$(ubi_sysfs_dir "$1") || return 1
	printf '/dev/%s\n' "${d##*/}"
}

ubi_vol_bytes() {
	local d ebs usz
	d=$(ubi_sysfs_dir "$1") || return 1
	ebs=$(cat "$d/reserved_ebs" 2>/dev/null)
	usz=$(cat "$d/usable_eb_size" 2>/dev/null)
	if [ -n "$ebs" ] && [ -n "$usz" ]; then
		printf '%s\n' "$((ebs * usz))"
		return 0
	fi
	command -v ubinfo >/dev/null 2>&1 || return 1
	ubinfo /dev/ubi0 -N "$1" 2>/dev/null | grep "Size:" | tr '(),' '   ' | awk '{print $4}'
}

read_fwenv() {
	local val
	if val=$(fw_printenv -n "$1" 2>/dev/null); then
		printf '%s\n' "$val"
		return 0
	fi
	val=$(fw_printenv "$1" 2>/dev/null) || return 1
	case "$val" in
		"$1"=*) printf '%s\n' "${val#*=}" ;;
		*) printf '%s\n' "$val" ;;
	esac
}

read_exact_bytes() {
	local size="$1" node="$2" blocks rem
	if head -c 1 /dev/null >/dev/null 2>&1; then
		head -c "$size" "$node"
	else
		blocks=$((size / 4096))
		rem=$((size % 4096))
		{
			[ "$blocks" -gt 0 ] && dd bs=4096 count="$blocks" 2>/dev/null
			[ "$rem" -gt 0 ] && dd bs=1 count="$rem" 2>/dev/null
		} < "$node"
	fi
}

ubi_avail_bytes() {
	local avail eb
	avail=$(cat /sys/class/ubi/ubi0/avail_eraseblocks 2>/dev/null)
	eb=$(cat /sys/class/ubi/ubi0/eraseblock_size 2>/dev/null)
	[ -n "$avail" ] && [ -n "$eb" ] && printf '%s\n' "$((avail * eb))" || printf '0\n'
}

ubi_mknodes() {
	local d name dev maj min
	for d in /sys/class/ubi/ubi0 /sys/class/ubi/ubi0_*; do
		[ -f "$d/dev" ] || continue
		name="${d##*/}"
		[ -c "/dev/$name" ] && continue
		dev=$(cat "$d/dev")
		maj="${dev%:*}"
		min="${dev#*:}"
		mknod "/dev/$name" c "$maj" "$min" || return 1
	done
}

unmount_rootfs_data() {
	local mp sort_rev="cat"
	if command -v sort >/dev/null 2>&1 && sort -r </dev/null >/dev/null 2>&1; then
		sort_rev="sort -r"
	fi
	for mp in $(awk '$3 == "overlay" && $2 != "/" { print $2 }' /proc/mounts | $sort_rev); do
		umount "$mp" 2>/dev/null || umount -l "$mp" 2>/dev/null || true
	done
	for mp in $(awk '$3 == "ubifs" { print $2 }' /proc/mounts | $sort_rev); do
		umount "$mp" 2>/dev/null || umount -l "$mp" 2>/dev/null || true
	done
}

mk_rootfs_data() {
	local avail eb
	if ubi_sysfs_dir "rootfs_data" >/dev/null 2>&1; then
		return 0
	fi
	if ! ubimkvol /dev/ubi0 -N rootfs_data -m 2>/dev/null; then
		avail=$(cat /sys/class/ubi/ubi0/avail_eraseblocks 2>/dev/null || echo 0)
		eb=$(cat /sys/class/ubi/ubi0/eraseblock_size 2>/dev/null || echo 126976)
		[ "$avail" -gt 0 ] || abort_flash "No free PEBs left to recreate rootfs_data"
		ubimkvol /dev/ubi0 -N rootfs_data -s "$((avail * eb))" || abort_flash "ubimkvol rootfs_data failed"
	fi
	ubi_mknodes || abort_flash "Failed to mknod after creating rootfs_data"
}

if [ "$FLASH_MODE" = "stage2" ]; then
	log "Starting stage2 flash onto bank ${TARGET_BANK}..."
	unmount_rootfs_data
fi

if [ ! -d /sys/class/ubi/ubi0 ]; then
	[ -n "$MTD_NUM" ] || abort_flash "system_sw mtd index missing"
	ubiattach -m "$MTD_NUM" || abort_flash "ubiattach system_sw failed"
fi
ubi_mknodes || abort_flash "Failed to create UBI device nodes"

KVOL="kernel${TARGET_BANK}"
RVOL="rootfs${TARGET_BANK}"

if [ "$NEED_RESIZE" -eq 1 ]; then
	eb=$(cat /sys/class/ubi/ubi0/eraseblock_size 2>/dev/null || echo 126976)
	avail_bytes=$(ubi_avail_bytes)
	extra_bytes=0

	if [ "$NEED_K_RESIZE" -eq 1 ]; then
		ck=$(ubi_vol_bytes "$KVOL" 2>/dev/null || echo 0)
		[ -n "$ck" ] || ck=0
		[ "$ALLOC_KSIZE" -gt "$ck" ] && extra_bytes=$((extra_bytes + ALLOC_KSIZE - ck + eb))
	fi
	if [ "$NEED_R_RESIZE" -eq 1 ]; then
		cr=$(ubi_vol_bytes "$RVOL" 2>/dev/null || echo 0)
		[ -n "$cr" ] || cr=0
		[ "$ALLOC_RSIZE" -gt "$cr" ] && extra_bytes=$((extra_bytes + ALLOC_RSIZE - cr + eb))
	fi
	if [ "$NEED_BC_RESIZE" -eq 1 ]; then
		cb=$(ubi_vol_bytes "$BC_TGT_VOL" 2>/dev/null || echo 0)
		[ -n "$cb" ] || cb=0
		[ "$BC_SIZE" -gt "$cb" ] && extra_bytes=$((extra_bytes + BC_SIZE - cb + eb))
	fi

	if [ "$avail_bytes" -lt "$((extra_bytes + eb * 2))" ] && ubi_sysfs_dir "rootfs_data" >/dev/null 2>&1; then
		log "Removing rootfs_data to free UBI PEBs for resize..."
		removed=0
		for try in 1 2 3 4 5; do
			unmount_rootfs_data
			if ubirmvol /dev/ubi0 -N rootfs_data 2>/dev/null; then
				removed=1
				break
			fi
			sleep 1
		done
		[ "$removed" -eq 1 ] || abort_flash "Unable to remove busy rootfs_data"
	fi

	if [ "$NEED_K_RESIZE" -eq 1 ]; then
		log "Sizing ${KVOL} to ${ALLOC_KSIZE} bytes..."
		if ubi_sysfs_dir "$KVOL" >/dev/null 2>&1; then
			ubirsvol /dev/ubi0 -N "$KVOL" -s "$ALLOC_KSIZE" || abort_flash "ubirsvol $KVOL failed"
		else
			ubimkvol /dev/ubi0 -N "$KVOL" -s "$ALLOC_KSIZE" || abort_flash "ubimkvol $KVOL failed"
		fi
	fi

	if [ "$NEED_R_RESIZE" -eq 1 ]; then
		rnode=$(ubi_vol_node "$RVOL" 2>/dev/null || echo "")
		[ -n "$rnode" ] && ubiblock -r "$rnode" 2>/dev/null || true
		log "Sizing ${RVOL} to ${ALLOC_RSIZE} bytes..."
		if ubi_sysfs_dir "$RVOL" >/dev/null 2>&1; then
			ubirsvol /dev/ubi0 -N "$RVOL" -s "$ALLOC_RSIZE" || abort_flash "ubirsvol $RVOL failed"
		else
			ubimkvol /dev/ubi0 -N "$RVOL" -s "$ALLOC_RSIZE" || abort_flash "ubimkvol $RVOL failed"
		fi
	fi

	if [ "$NEED_BC_RESIZE" -eq 1 ]; then
		log "Sizing ${BC_TGT_VOL} to ${BC_SIZE} bytes..."
		if ubi_sysfs_dir "$BC_TGT_VOL" >/dev/null 2>&1; then
			ubirsvol /dev/ubi0 -N "$BC_TGT_VOL" -s "$BC_SIZE" || abort_flash "ubirsvol $BC_TGT_VOL failed"
		else
			ubimkvol /dev/ubi0 -N "$BC_TGT_VOL" -s "$BC_SIZE" || abort_flash "ubimkvol $BC_TGT_VOL failed"
		fi
	fi

	mk_rootfs_data
	ubi_mknodes || abort_flash "Failed to refresh UBI device nodes"
fi

KNODE=$(ubi_vol_node "$KVOL") || abort_flash "Volume $KVOL not found"
RNODE=$(ubi_vol_node "$RVOL") || abort_flash "Volume $RVOL not found"

log "Flashing ${KVOL} (${KNODE}, ${KERNEL_SIZE} bytes)..."
ubiupdatevol "$KNODE" "$WORKDIR/kernel.bin" || abort_flash "ubiupdatevol $KVOL failed"
actual_k=$(read_exact_bytes "$KERNEL_SIZE" "$KNODE" | "$HASH_CMD" | awk '{print $1}')
[ "$actual_k" = "$KERNEL_HASH" ] || abort_flash "Checksum mismatch on ${KVOL} (expected ${KERNEL_HASH}, got ${actual_k})"
log "${KVOL} verified (${HASH_CMD}: ${actual_k})."
rm -f "$WORKDIR/kernel.bin"

log "Flashing ${RVOL} (${RNODE}, ${ROOTFS_SIZE} bytes)..."
ubiblock -r "$RNODE" 2>/dev/null || true
ubiupdatevol "$RNODE" "$WORKDIR/rootfs.bin" || abort_flash "ubiupdatevol $RVOL failed"
actual_r=$(read_exact_bytes "$ROOTFS_SIZE" "$RNODE" | "$HASH_CMD" | awk '{print $1}')
[ "$actual_r" = "$ROOTFS_HASH" ] || abort_flash "Checksum mismatch on ${RVOL} (expected ${ROOTFS_HASH}, got ${actual_r})"
log "${RVOL} verified (${HASH_CMD}: ${actual_r})."
rm -f "$WORKDIR/rootfs.bin"

if [ "$NEED_BC_CLONE" -eq 1 ]; then
	BNODE=$(ubi_vol_node "$BC_TGT_VOL") || abort_flash "Volume $BC_TGT_VOL not found"
	log "Cloning ${BC_SRC_VOL} -> ${BC_TGT_VOL} (${BNODE}, ${BC_SIZE} bytes)..."
	ubiupdatevol "$BNODE" "$WORKDIR/bootcore.bin" || abort_flash "ubiupdatevol $BC_TGT_VOL failed"
	rm -f "$WORKDIR/bootcore.bin"
fi

mk_rootfs_data
DNODE=$(ubi_vol_node "rootfs_data") || abort_flash "Volume rootfs_data missing"
unmount_rootfs_data
log "Formatting/truncating rootfs_data (${DNODE})..."
ubiupdatevol "$DNODE" -t || abort_flash "ubiupdatevol -t on rootfs_data failed"

if [ "$HAS_BACKUP" -eq 1 ] && [ -s "$WORKDIR/sysupgrade.tgz" ]; then
	log "Installing migration bundle sysupgrade.tgz into rootfs_data..."
	mkdir -p /tmp/restore_data || abort_flash "Failed to mkdir /tmp/restore_data"
	mount -t ubifs "$DNODE" /tmp/restore_data || abort_flash "Failed to mount $DNODE as ubifs"
	cp "$WORKDIR/sysupgrade.tgz" /tmp/restore_data/sysupgrade.tgz || {
		umount /tmp/restore_data 2>/dev/null || true
		abort_flash "Failed to copy sysupgrade.tgz"
	}
	sync
	umount /tmp/restore_data || umount -l /tmp/restore_data 2>/dev/null || true
fi

log "Updating U-Boot environment for bank ${TARGET_BANK}..."
if [ "$RESET_BOOTCMD" -eq 1 ]; then
	log "Sanitizing U-Boot bootcmd -> '${NEW_BOOTCMD}'..."
	fw_setenv bootcmd "$NEW_BOOTCMD" || abort_flash "fw_setenv bootcmd (1) failed"
	fw_setenv bootcmd "$NEW_BOOTCMD" || abort_flash "fw_setenv bootcmd (2) failed"
	[ "$(read_fwenv bootcmd || echo "")" = "$NEW_BOOTCMD" ] || abort_flash "bootcmd verification failed"
fi
if [ "$FIX_FLASHARGS" -eq 1 ]; then
	log "Updating U-Boot flashargs -> '${NEW_FLASHARGS}'..."
	fw_setenv flashargs "$NEW_FLASHARGS" || abort_flash "fw_setenv flashargs (1) failed"
	fw_setenv flashargs "$NEW_FLASHARGS" || abort_flash "fw_setenv flashargs (2) failed"
	[ "$(read_fwenv flashargs || echo "")" = "$NEW_FLASHARGS" ] || abort_flash "flashargs verification failed"
fi
if [ "$TARGET_BANK" != "$ACTIVE_BANK" ]; then
	log "Arming U-Boot A/B trial-boot for bank ${TARGET_BANK} (rollback bank: ${ACTIVE_BANK})..."
	fw_setenv "img_valid${ACTIVE_BANK}" true 2>/dev/null || true
	fw_setenv "img_valid${TARGET_BANK}" true 2>/dev/null || true
	fw_setenv commit_bank "$ACTIVE_BANK" || abort_flash "fw_setenv commit_bank (1) failed"
	fw_setenv commit_bank "$ACTIVE_BANK" || abort_flash "fw_setenv commit_bank (2) failed"
	fw_setenv img_activate "$TARGET_BANK" || abort_flash "fw_setenv img_activate failed"

	rb_cb=$(read_fwenv commit_bank || echo "")
	rb_ia=$(read_fwenv img_activate || echo "")
	[ "$rb_cb" = "$ACTIVE_BANK" ] && [ "$rb_ia" = "$TARGET_BANK" ] || abort_flash "U-Boot bank readback mismatch (commit=$rb_cb img_activate=$rb_ia)"
else
	fw_setenv img_activate 2>/dev/null || true
	fw_setenv "img_valid${TARGET_BANK}" true 2>/dev/null || true
	fw_setenv commit_bank "$TARGET_BANK" || abort_flash "fw_setenv commit_bank (1) failed"
	fw_setenv commit_bank "$TARGET_BANK" || abort_flash "fw_setenv commit_bank (2) failed"
	fw_setenv active_bank "$TARGET_BANK" || abort_flash "fw_setenv active_bank failed"

	rb_cb=$(read_fwenv commit_bank || echo "")
	rb_ab=$(read_fwenv active_bank || echo "")
	[ "$rb_cb" = "$TARGET_BANK" ] && [ "$rb_ab" = "$TARGET_BANK" ] || abort_flash "U-Boot bank readback mismatch (commit=$rb_cb active=$rb_ab)"
fi

sync
log "Upgrade to bank ${TARGET_BANK} verified (trial-boot armed)!"

if [ "$FLASH_MODE" = "stage2" ]; then
	umount -a 2>/dev/null || true
	reboot -f 2>/dev/null || echo b 2>/dev/null >/proc/sysrq-trigger
fi
exit 0
EOF
	chmod 755 "$script_file"
}

stage2_install_file() {
	local src target dest dir
	for src in "$@"; do
		[ -e "$src" ] || continue
		if [ -L "$src" ]; then
			target=$(readlink -f "$src" 2>/dev/null || echo "$src")
			dest="$RAM_ROOT/$src"
			if [ ! -e "$dest" ]; then
				mkdir -p "$(dirname "$dest")"
				ln -sf "$target" "$dest"
			fi
			src="$target"
		fi
		dest="$RAM_ROOT/$src"
		if [ -f "$src" ] && [ ! -f "$dest" ]; then
			mkdir -p "$(dirname "$dest")"
			cp "$src" "$dest" || return 1
		fi
	done
}

stage2_install_bin() {
	local bin="$1"
	local libs lib
	[ -x "$bin" ] || return 0
	if [ -x /usr/bin/ldd ]; then
		libs=$(/usr/bin/ldd "$bin" 2>/dev/null | sed -n 's/.*=> \([^ ]*\) (.*/\1/p; s/^[[:space:]]*\(\/[^ ]*\) (.*/\1/p')
	else
		libs=$(LD_TRACE_LOADED_OBJECTS=1 "$bin" 2>/dev/null | sed -n 's/.*=> \([^ ]*\) (.*/\1/p; s/^[[:space:]]*\(\/[^ ]*\) (.*/\1/p')
	fi
	stage2_install_file "$bin"
	for lib in $libs; do
		stage2_install_file "$lib"
	done
}

prepare_ramroot_stage2() {
	local b path stage2_bins

	stage2_bins="/sbin/upgraded /bin/busybox /usr/sbin/fw_printenv /usr/sbin/fw_setenv \
		ubiupdatevol ubiattach ubiblock ubirmvol ubimkvol ubirsvol ubinfo \
		$HASH_CMD head dd tr sort awk grep sed wc cat cut mkdir cp mv rm sync sleep mount umount reboot"

	if awk '{print $2}' /proc/mounts | grep -qx "$RAM_ROOT"; then
		die "$RAM_ROOT is currently a mountpoint; cannot prepare stage2 ramfs"
	fi
	rm -rf "$RAM_ROOT"
	mkdir -p "$RAM_ROOT/var/lock" "$RAM_ROOT/tmp" || die "Failed to create $RAM_ROOT"

	if [ -f /lib/upgrade/common.sh ]; then
		(
			. /lib/upgrade/common.sh
			RAM_ROOT="/tmp/root"
			for b in $stage2_bins; do
				path=$(command -v "$b" 2>/dev/null || true)
				[ -n "$path" ] && install_bin "$path" 2>/dev/null || true
			done
			install_file /etc/fw_env.config /var/lock/fw_printenv.lock 2>/dev/null || true
		)
	fi

	# Ensure required tools and musl loader are present even if host common.sh was partial
	for b in $stage2_bins; do
		path=$(command -v "$b" 2>/dev/null || true)
		[ -n "$path" ] && stage2_install_bin "$path"
	done
	for path in /lib/ld-musl-*.so* /lib/ld-uClibc*.so* /etc/fw_env.config /var/lock/fw_printenv.lock; do
		[ -e "$path" ] && stage2_install_file "$path"
	done

	[ -x "$RAM_ROOT/sbin/upgraded" ] || die "Failed to stage /sbin/upgraded into $RAM_ROOT"
	[ -x "$RAM_ROOT/usr/sbin/fw_setenv" ] || die "Failed to stage fw_setenv into $RAM_ROOT"
	[ -f "$RAM_ROOT/etc/fw_env.config" ] || die "Failed to stage /etc/fw_env.config into $RAM_ROOT"
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		-v|--validate) OPT_VALIDATE=1 ;;
		-y|--yes) OPT_YES=1 ;;
		-r|--reboot) OPT_REBOOT=1 ;;
		--bank)
			[ "$#" -ge 2 ] || die "--bank requires A or B"
			TARGET_BANK_ARG=$(printf '%s' "$2" | tr 'a-z' 'A-Z')
			case "$TARGET_BANK_ARG" in
				A|B) ;;
				*) die "Invalid --bank '$2' (must be A or B)" ;;
			esac
			shift
			;;
		--ip)
			[ "$#" -ge 2 ] || die "--ip requires an IPv4 address"
			CLI_IP="$2"
			OPT_KEEP_IP=1
			shift
			;;
		--netmask)
			[ "$#" -ge 2 ] || die "--netmask requires a netmask"
			CLI_MASK="$2"
			OPT_KEEP_IP=1
			shift
			;;
		--gateway)
			[ "$#" -ge 2 ] || die "--gateway requires a gateway IPv4 address"
			CLI_GW="$2"
			OPT_KEEP_IP=1
			shift
			;;
		--no-keep-ip) OPT_KEEP_IP=0 ;;
		--migrate-pon) OPT_MIGRATE_PON=1 ;;
		--no-migrate-pon) OPT_MIGRATE_PON=0 ;;
		--migrate-8311) OPT_MIGRATE_8311=1 ;;
		--direct) FORCE_MODE="direct" ;;
		--stage2) FORCE_MODE="stage2" ;;
		-h|--help)
			usage
			exit 0
			;;
		--)
			shift
			if [ "$#" -eq 1 ]; then
				TAR_FILE="$1"
			fi
			break
			;;
		-*)
			die "Unknown option '$1' (see --help)"
			;;
		*)
			[ -z "$TAR_FILE" ] || die "Unexpected extra argument '$1'"
			TAR_FILE="$1"
			;;
	esac
	shift
done

[ -n "$TAR_FILE" ] || { usage >&2; exit 1; }
[ -r "$TAR_FILE" ] || die "Firmware file '$TAR_FILE' not found or unreadable"

# Platform & tool checks
grep -q '"system_sw"' /proc/mtd 2>/dev/null || die "MTD partition 'system_sw' not found; not a PRX126/PRX300 target"
grep -qiE 'prx300|prx126' /proc/cmdline /proc/cpuinfo /tmp/sysinfo/board_name /tmp/sysinfo/model 2>/dev/null \
	|| die "Hardware check failed: neither prx300 nor prx126 found"

for cmd in tar awk grep sed wc fw_printenv fw_setenv ubiupdatevol ubimkvol ubirsvol ubirmvol; do
	command -v "$cmd" >/dev/null 2>&1 || die "Required tool '$cmd' not found"
done
[ -r /etc/fw_env.config ] || die "/etc/fw_env.config not found or unreadable"
FW_ENV_DUMP=$(fw_printenv 2>&1) || die "fw_printenv failed; cannot read U-Boot environment safely"
printf '%s\n' "$FW_ENV_DUMP" | grep -qi "Bad CRC" \
	&& die "U-Boot environment has Bad CRC (using default env); refusing to modify env to avoid bricking"

if command -v sha256sum >/dev/null 2>&1; then
	HASH_CMD="sha256sum"
elif command -v md5sum >/dev/null 2>&1; then
	HASH_CMD="md5sum"
else
	die "Neither sha256sum nor md5sum found"
fi

# Check free /tmp space
FREE_TMP_KB=$(get_tmp_free_kb)
[ -n "$FREE_TMP_KB" ] && [ "$FREE_TMP_KB" -ge "$MIN_TMP_KB" ] 2>/dev/null \
	|| die "Insufficient /tmp space (${FREE_TMP_KB:-0} KiB free, need >= ${MIN_TMP_KB} KiB)"

# Attach UBI if needed
MTD_NUM=$(find_mtd_index system_sw)
[ -n "$MTD_NUM" ] || die "Cannot resolve mtd index for system_sw"
if [ ! -d /sys/class/ubi/ubi0 ]; then
	command -v ubiattach >/dev/null 2>&1 || die "ubi0 not attached and ubiattach not found"
	ubiattach -m "$MTD_NUM" || die "ubiattach system_sw failed"
fi
ubi_mknodes || die "Failed to create UBI character device nodes"

# Prepare clean workspace
if awk '{print $2}' /proc/mounts | grep -qx "/tmp/restore_data"; then
	umount /tmp/restore_data 2>/dev/null || umount -l /tmp/restore_data 2>/dev/null || true
fi
rm -rf "$WORKDIR"
mkdir -p "$WORKDIR" || die "Failed to create $WORKDIR"

TAR_ABS=$(abs_path "$TAR_FILE") || die "Failed to resolve path of '$TAR_FILE'"
TAR_LIST=$(tar -tf "$TAR_ABS" 2>/dev/null) || die "Failed to read tar archive '$TAR_ABS'"
CONTROL_PATH=$(printf '%s\n' "$TAR_LIST" | grep -E '/CONTROL$' | head -n 1)
KERNEL_PATH=$(printf '%s\n' "$TAR_LIST" | grep -E '/kernel(\.bin)?$' | head -n 1)
ROOTFS_PATH=$(printf '%s\n' "$TAR_LIST" | grep -E '/root(fs\.img)?$' | head -n 1)

[ -n "$CONTROL_PATH" ] || die "CONTROL file missing in '$TAR_ABS' (expected OpenWrt sysupgrade tar)"
[ -n "$KERNEL_PATH" ] && [ -n "$ROOTFS_PATH" ] || die "kernel or rootfs entry missing in '$TAR_ABS'"

CONTROL_TXT=$(tar -xOf "$TAR_ABS" "$CONTROL_PATH" 2>/dev/null) || die "Failed to read $CONTROL_PATH"
printf '%s\n' "$CONTROL_TXT" | tr -d '\r' | grep -q '^BOARD=maxlinear_prx126-sfp-pon$' \
	|| die "Unexpected image board in CONTROL (expected BOARD=maxlinear_prx126-sfp-pon)"

info "Extracting and verifying images from $(basename "$TAR_ABS")..."
tar -xOf "$TAR_ABS" "$KERNEL_PATH" > "$WORKDIR/kernel.bin" || die "Failed to extract kernel"
tar -xOf "$TAR_ABS" "$ROOTFS_PATH" > "$WORKDIR/rootfs.bin" || die "Failed to extract rootfs"

KERNEL_SIZE=$(wc -c < "$WORKDIR/kernel.bin" | awk '{print $1}')
ROOTFS_SIZE=$(wc -c < "$WORKDIR/rootfs.bin" | awk '{print $1}')
[ "$KERNEL_SIZE" -ge 1048576 ] 2>/dev/null || die "Kernel image unexpectedly small (${KERNEL_SIZE} bytes)"
[ "$ROOTFS_SIZE" -ge 1048576 ] 2>/dev/null || die "Rootfs image unexpectedly small (${ROOTFS_SIZE} bytes)"

KERNEL_MAGIC=$(read_magic4 "$WORKDIR/kernel.bin" 0)
ROOTFS_MAGIC=$(read_magic4 "$WORKDIR/rootfs.bin" 0)
ROOTFS_EROFS_MAGIC=$(read_magic4 "$WORKDIR/rootfs.bin" 1024)
ROOTFS_TYPE="unknown"
if [ "$KERNEL_MAGIC" = "SKIP" ] || [ "$ROOTFS_MAGIC" = "SKIP" ]; then
	warn "Neither hexdump nor od found; skipping binary header magic check"
else
	[ "$KERNEL_MAGIC" = "27051956" ] || die "Invalid uImage magic '${KERNEL_MAGIC}' on kernel (expected 27051956)"
	if [ "$ROOTFS_EROFS_MAGIC" = "e2e1f5e0" ] || [ "$ROOTFS_EROFS_MAGIC" = "e0f5e1e2" ]; then
		ROOTFS_TYPE="EROFS"
	else
		case "$ROOTFS_MAGIC" in
			68737173|73717368) ROOTFS_TYPE="SquashFS" ;;
			*) die "Invalid RootFS magic (offset0='${ROOTFS_MAGIC}', offset1024='${ROOTFS_EROFS_MAGIC}'; expected EROFS or SquashFS)" ;;
		esac
	fi
fi

KERNEL_HASH=$($HASH_CMD "$WORKDIR/kernel.bin" | awk '{print $1}')
ROOTFS_HASH=$($HASH_CMD "$WORKDIR/rootfs.bin" | awk '{print $1}')

# Determine banks
ACTIVE_BANK=$(sed -n 's/.*rootfsname=rootfs\([AB]\).*/\1/p' /proc/cmdline 2>/dev/null | head -n 1)
[ -n "$ACTIVE_BANK" ] || ACTIVE_BANK=$(read_fwenv active_bank)
case "$ACTIVE_BANK" in
	A|B) ;;
	*) die "Cannot determine active firmware bank from /proc/cmdline or active_bank env" ;;
esac

if [ -n "$TARGET_BANK_ARG" ]; then
	TARGET_BANK="$TARGET_BANK_ARG"
else
	if [ "$ACTIVE_BANK" = "A" ]; then
		TARGET_BANK="B"
	else
		TARGET_BANK="A"
	fi
fi

detect_source_os

# Determine flash mode
RDATA_MOUNTED=0
is_rootfs_data_mounted && RDATA_MOUNTED=1

if [ "$FORCE_MODE" = "auto" ]; then
	if [ "$RDATA_MOUNTED" -eq 1 ]; then
		FLASH_MODE="stage2"
	else
		FLASH_MODE="direct"
	fi
else
	FLASH_MODE="$FORCE_MODE"
fi

if [ "$FLASH_MODE" = "direct" ] && [ "$TARGET_BANK" = "$ACTIVE_BANK" ]; then
	die "Refusing direct flash onto active bank ${ACTIVE_BANK}"
fi

if [ "$FLASH_MODE" = "stage2" ]; then
	command -v ubus >/dev/null 2>&1 || die "ubus not found for stage2 upgrade"
	[ -x /sbin/upgraded ] || die "/sbin/upgraded not found for stage2 upgrade"
	[ -x /lib/upgrade/stage2 ] || die "/lib/upgrade/stage2 not found for stage2 upgrade"
	ubus -v list system 2>/dev/null | grep -q 'sysupgrade' || die "procd ubus system.sysupgrade method not available"
fi

# Check current UBI volumes and compute resize / bootcore clone plan
KVOL="kernel${TARGET_BANK}"
RVOL="rootfs${TARGET_BANK}"
BC_SRC_VOL="bootcore${ACTIVE_BANK}"
BC_TGT_VOL="bootcore${TARGET_BANK}"

CUR_KSIZE=$(ubi_vol_bytes "$KVOL" 2>/dev/null || echo "")
CUR_RSIZE=$(ubi_vol_bytes "$RVOL" 2>/dev/null || echo "")
CUR_BCSIZE=$(ubi_vol_bytes "$BC_TGT_VOL" 2>/dev/null || echo "")
CUR_BC_DATA=$(ubi_data_bytes "$BC_TGT_VOL" 2>/dev/null || echo 0)
SRC_BC_DATA=$(ubi_data_bytes "$BC_SRC_VOL" 2>/dev/null || echo 0)

ALLOC_KSIZE="$KERNEL_SIZE"
[ "$ALLOC_KSIZE" -lt "$MIN_KERNEL_VOL_BYTES" ] && ALLOC_KSIZE="$MIN_KERNEL_VOL_BYTES"
ALLOC_RSIZE="$ROOTFS_SIZE"
[ "$ALLOC_RSIZE" -lt "$MIN_ROOTFS_VOL_BYTES" ] && ALLOC_RSIZE="$MIN_ROOTFS_VOL_BYTES"

NEED_K_RESIZE=0
NEED_R_RESIZE=0
NEED_BC_CLONE=0
NEED_BC_RESIZE=0
NEED_RESIZE=0
BC_SIZE=0

if [ -z "$CUR_KSIZE" ] || [ "$CUR_KSIZE" -lt "$ALLOC_KSIZE" ] 2>/dev/null; then
	NEED_K_RESIZE=1
	NEED_RESIZE=1
fi
if [ -z "$CUR_RSIZE" ] || [ "$CUR_RSIZE" -lt "$ALLOC_RSIZE" ] 2>/dev/null; then
	NEED_R_RESIZE=1
	NEED_RESIZE=1
fi

if { [ -z "$CUR_BCSIZE" ] || [ "$CUR_BC_DATA" -eq 0 ] 2>/dev/null; } && [ "$SRC_BC_DATA" -gt 0 ] 2>/dev/null; then
	cur_free=$(get_tmp_free_kb)
	[ "$cur_free" -ge 7168 ] 2>/dev/null || die "Insufficient /tmp space to stage bootcore clone (${cur_free:-0} KiB free, need >= 7168 KiB)"
	BC_SRC_NODE=$(ubi_vol_node "$BC_SRC_VOL") || die "Source $BC_SRC_VOL node not found"
	read_exact_bytes "$SRC_BC_DATA" "$BC_SRC_NODE" > "$WORKDIR/bootcore.bin" || die "Failed to extract $BC_SRC_VOL"
	NEED_BC_CLONE=1
	BC_SIZE="$SRC_BC_DATA"
	if [ -z "$CUR_BCSIZE" ] || [ "$CUR_BCSIZE" -lt "$BC_SIZE" ] 2>/dev/null; then
		NEED_BC_RESIZE=1
		NEED_RESIZE=1
	fi
fi

# Validate critical U-Boot environment macros and sanitize destructive settings
CUR_BOOTCMD=$(read_fwenv bootcmd || echo "")
CUR_FLASH_FLASH=$(read_fwenv flash_flash || echo "")
CUR_SELECT_IMAGE=$(read_fwenv select_image || echo "")
CUR_SWITCHBANK=$(read_fwenv "switchbank${TARGET_BANK}" || echo "")
CUR_UBI_INIT=$(read_fwenv ubi_init || echo "")
CUR_FLASHARGS=$(read_fwenv flashargs || echo "")
CUR_MTDPARTS=$(read_fwenv mtdparts || echo "")
CUR_MACHTYPE=$(read_fwenv machtype || echo "")
CUR_IMG_ACTIVATE=$(read_fwenv img_activate || echo "")

[ -n "$CUR_FLASH_FLASH" ] || die "U-Boot env missing 'flash_flash'; refusing to flash"
[ -n "$CUR_SELECT_IMAGE" ] || die "U-Boot env missing 'select_image'; refusing to flash"
[ -n "$CUR_SWITCHBANK" ] || die "U-Boot env missing 'switchbank${TARGET_BANK}'; refusing to flash"
[ -n "$CUR_UBI_INIT" ] || die "U-Boot env missing 'ubi_init'; refusing to flash"
[ -n "$CUR_FLASHARGS" ] || die "U-Boot env missing 'flashargs'; refusing to flash"
case "$CUR_MTDPARTS" in
	*system_sw*) ;;
	*) warn "U-Boot env 'mtdparts' does not mention 'system_sw' ('${CUR_MTDPARTS:-unset}')" ;;
esac

RESET_BOOTCMD=0
NEW_BOOTCMD="$CUR_BOOTCMD"
case "$CUR_BOOTCMD" in
	""|*"ubi remove rootfs_data"*)
		RESET_BOOTCMD=1
		NEW_BOOTCMD=$(printf '%s' "$CUR_BOOTCMD" | sed -E 's/(run[[:space:]]+ubi_init[[:space:]]*;[[:space:]]*)?ubi[[:space:]]+remove[[:space:]]+rootfs_data[[:space:]]*;?[[:space:]]*//g' | sed -E 's/^[[:space:];]+|[[:space:];]+$//g')
		[ -n "$NEW_BOOTCMD" ] || NEW_BOOTCMD="run flash_flash"
		;;
esac

FIX_FLASHARGS=0
NEW_FLASHARGS="$CUR_FLASHARGS"
case "$CUR_FLASHARGS" in
	*"rootfstype=ubifs"*)
		FIX_FLASHARGS=1
		NEW_FLASHARGS=$(printf '%s' "$CUR_FLASHARGS" | sed 's/rootfstype=ubifs/rootfstype=squashfs/g')
		;;
	*"rootfstype=squashfs"*) ;;
	*)
		warn "U-Boot 'flashargs' does not explicitly set rootfstype=squashfs ('${CUR_FLASHARGS}')"
		;;
esac

# Migration config
MIG_IP=""; MIG_MASK=""; MIG_PREFIX=""; MIG_GW=""
if [ "$OPT_KEEP_IP" -eq 1 ]; then
	detect_management_network
fi
if [ "$OPT_MIGRATE_PON" -eq 1 ]; then
	collect_pon_migration
fi
build_backup_archive

# Print clear summary
echo ""
echo "================ PRX126 Upgrade Plan ================"
echo "Source OS           : ${SRC_OS} ($(uname -r))"
echo "Active Bank         : ${ACTIVE_BANK} (rootfs_data mounted=${RDATA_MOUNTED})"
echo "Target Bank         : ${TARGET_BANK} (${KVOL} + ${RVOL})"
echo "Flash Mode          : ${FLASH_MODE}"
echo "Kernel              : ${KERNEL_SIZE} B -> vol ${KVOL} (cur=${CUR_KSIZE:-none}, target=${ALLOC_KSIZE}, resize=${NEED_K_RESIZE})"
echo "                      ${HASH_CMD}=${KERNEL_HASH}"
echo "RootFS              : ${ROOTFS_SIZE} B -> vol ${RVOL} (cur=${CUR_RSIZE:-none}, target=${ALLOC_RSIZE}, resize=${NEED_R_RESIZE})"
echo "                      ${HASH_CMD}=${ROOTFS_HASH}"
echo "Bootcore            : clone=${NEED_BC_CLONE} (${BC_SRC_VOL} -> ${BC_TGT_VOL}, cur=${CUR_BCSIZE:-none}, data=${CUR_BC_DATA} B)"
echo "U-Boot Env Check    : CRC=OK, machtype=${CUR_MACHTYPE:-unset}, img_activate=${CUR_IMG_ACTIVATE:-empty}, macros=OK"
if [ "$RESET_BOOTCMD" -eq 1 ]; then
	echo "U-Boot bootcmd      : WILL SANITIZE '${CUR_BOOTCMD}' -> '${NEW_BOOTCMD}'"
else
	echo "U-Boot bootcmd      : keep '${CUR_BOOTCMD}'"
fi
if [ "$FIX_FLASHARGS" -eq 1 ]; then
	echo "U-Boot flashargs    : WILL FIX '${CUR_FLASHARGS}' -> '${NEW_FLASHARGS}'"
else
	echo "U-Boot flashargs    : keep '${CUR_FLASHARGS}'"
fi
if [ "$OPT_KEEP_IP" -eq 1 ] && [ -n "$MIG_IP" ]; then
	echo "Management IP       : preserve ${MIG_IP}/${MIG_PREFIX} (mask ${MIG_MASK}, gw=${MIG_GW:-none})"
else
	echo "Management IP       : default 192.168.1.1/24 (fresh config)"
fi
if [ "$OPT_MIGRATE_PON" -eq 1 ]; then
	echo "PON Migration       : enabled (SN=$(mask_serial_preview "${PON_NSERIAL:-}"), vendor=${PON_VENDOR:-(unset)}, equip=${PON_EQUIP:-(unset)}, hw=${PON_ONTV:-(unset)}, sw=${PON_SW1:-(unset)}/${PON_SW2:-(unset)}, loid=$(mask_secret_preview "${PON_LOID:-}"), lpwd=$(mask_secret_preview "${PON_LPWD:-}"), mgmt_vlan=${PON_MGMT_VLAN:-(unset)}, mib=${PON_MIB:-(unset)})"
else
	echo "PON Migration       : disabled (use --migrate-pon to import)"
fi
echo "Migration Backup    : HAS_BACKUP=${HAS_BACKUP}"
echo "====================================================="
echo ""

if [ "$OPT_VALIDATE" -eq 1 ]; then
	info "Validation passed (--validate mode; flash untouched)."
	rm -rf "$WORKDIR"
	exit 0
fi

echo -n "Proceed with flashing bank ${TARGET_BANK} via ${FLASH_MODE} mode? (y/N) "
if ! yesno n; then
	echo "Aborted by user."
	rm -rf "$WORKDIR"
	exit 0
fi

write_flash_scripts "$FLASH_MODE"
sh -n "$WORKDIR/do_flash.sh" || die "Internal syntax error in generated flash script"

if [ "$FLASH_MODE" = "direct" ]; then
	/bin/sh "$WORKDIR/do_flash.sh" || exit 1
	rm -rf "$WORKDIR"
	if [ "$OPT_REBOOT" -eq 1 ]; then
		info "Rebooting into bank ${TARGET_BANK}..."
		sync
		reboot
		exit 0
	fi
	echo -n "Upgrade complete. Reboot now into bank ${TARGET_BANK}? (y/N) "
	if yesno n; then
		sync
		reboot
	else
		info "Please reboot manually to boot bank ${TARGET_BANK}."
	fi
	exit 0
fi

# stage2 mode via procd
info "Preparing ramfs root at ${RAM_ROOT}..."
prepare_ramroot_stage2

info "Launching stage2 upgrade (SSH will disconnect as procd pivots to ramfs)..."
CLEANUP_ON_ERR=0
sync
ubus call system sysupgrade "{\"prefix\":\"${RAM_ROOT}\",\"path\":\"${TAR_ABS}\",\"force\":true,\"command\":\"/bin/sh ${WORKDIR}/do_flash.sh\",\"options\":{\"save_partitions\":1}}"
rc=$?
if [ "$rc" -ne 0 ]; then
	# ubus socket closes mid-upgrade when procd execs upgraded; note this clearly
	warn "ubus call returned code ${rc} (normal if connection dropped as stage2 started)."
fi
exit 0
