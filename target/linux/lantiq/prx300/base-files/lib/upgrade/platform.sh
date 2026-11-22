PART_NAME=firmware
REQUIRE_IMAGE_METADATA=1

RAMFS_COPY_BIN='fw_printenv fw_setenv ubinfo ubiblock tr head mknod sort'
RAMFS_COPY_DATA='/etc/fw_env.config /var/lock/fw_printenv.lock'

platform_check_image() {
	local board=$(board_name)

	case "$board" in
	maxlinear,prx126-sfp-pon)
		nand_do_platform_check "$board" "$1"
		return $?
		;;
	*)
		return 0
		;;
	esac
}

prx126_select_target_bank() {
	local active

	active=$(grep -o 'rootfsname=rootfs[AB]' /proc/cmdline | sed 's/.*rootfs//')

	# Temporarily flash into the SAME active bank so the other bank (e.g. bankB 0.0.9) stays intact
	case "$active" in
	B) echo "B" ;;
	*) echo "A" ;;
	esac
}

prx126_get_ubi_node() {
	local vol_name="$1"
	local dir

	for dir in /sys/class/ubi/ubi0_*; do
		if [ -f "$dir/name" ] && [ "$(cat "$dir/name")" = "$vol_name" ]; then
			echo "/dev/${dir##*/}"
			return 0
		fi
	done
	return 1
}

prx126_ubi_vol_size() {
	ubinfo /dev/ubi0 -N "$1" 2>/dev/null | grep "Size:" | tr '(),' '   ' | awk '{print $4}'
}

prx126_ubi_mknodes() {
	local d name dev maj min

	for d in /sys/class/ubi/ubi0 /sys/class/ubi/ubi0_*; do
		[ -f "$d/dev" ] || continue
		name="${d##*/}"
		[ -c "/dev/$name" ] && continue
		dev=$(cat "$d/dev")
		maj="${dev%:*}"
		min="${dev#*:}"
		mknod "/dev/$name" c "$maj" "$min"
	done
}

prx126_unmount_rootfs_data() {
	local mp

	# Detach old root overlay (e.g. /mnt) before unmounting ubifs (/mnt/overlay)
	for mp in $(awk '$3 == "overlay" && $2 != "/" { print $2 }' /proc/mounts | sort -r); do
		umount "$mp" 2>/dev/null || umount -l "$mp" 2>/dev/null || true
	done
	for mp in $(awk '$3 == "ubifs" { print $2 }' /proc/mounts | sort -r); do
		umount "$mp" 2>/dev/null || umount -l "$mp" 2>/dev/null || true
	done
}

prx126_do_upgrade() {
	local tar_file="$1"
	local target_bank kernel_path rootfs_path
	local kernel_file="/tmp/kernel.bin"
	local rootfs_file="/tmp/rootfs.bin"
	local kernel_vol rootfs_vol kernel_size rootfs_size
	local cur_ksize cur_rsize need_resize=0
	local kernel_node rootfs_node data_node mtdnum

	if [ ! -d /sys/class/ubi/ubi0 ]; then
		mtdnum=$(find_mtd_index system_sw)
		[ -n "$mtdnum" ] || { echo "FATAL: mtd 'system_sw' not found"; return 1; }
		ubiattach -m "$mtdnum" || { echo "FATAL: ubiattach system_sw failed"; return 1; }
	fi
	prx126_ubi_mknodes

	kernel_path=$(tar tf "$tar_file" | grep -E '/kernel(\.bin)?$' | head -n 1)
	rootfs_path=$(tar tf "$tar_file" | grep -E '/root(fs\.img)?$' | head -n 1)
	if [ -z "$kernel_path" ] || [ -z "$rootfs_path" ]; then
		echo "FATAL: Failed to locate kernel or rootfs inside $tar_file"
		return 1
	fi

	target_bank=$(prx126_select_target_bank)
	kernel_vol="kernel${target_bank}"
	rootfs_vol="rootfs${target_bank}"
	echo "PRX126 same-bank upgrade: installing to bank ${target_bank} (${kernel_vol} + ${rootfs_vol})"

	tar xf "$tar_file" "$kernel_path" -O > "$kernel_file" || return 1
	tar xf "$tar_file" "$rootfs_path" -O > "$rootfs_file" || return 1

	kernel_size=$(wc -c < "$kernel_file" | awk '{print $1}')
	rootfs_size=$(wc -c < "$rootfs_file" | awk '{print $1}')
	cur_ksize=$(prx126_ubi_vol_size "$kernel_vol")
	cur_rsize=$(prx126_ubi_vol_size "$rootfs_vol")

	if [ -z "$cur_ksize" ] || [ "$kernel_size" -gt "$cur_ksize" ]; then
		need_resize=1
	fi
	if [ -z "$cur_rsize" ] || [ "$rootfs_size" -gt "$cur_rsize" ]; then
		need_resize=1
	fi

	if [ "$need_resize" -eq 1 ]; then
		local alloc_ksize="$kernel_size"
		local alloc_rsize="$rootfs_size"
		[ "$alloc_ksize" -lt 6291456 ] && alloc_ksize=6291456
		[ "$alloc_rsize" -lt 10485760 ] && alloc_rsize=10485760

		echo "Resizing ${kernel_vol}/${rootfs_vol} (unmounting and recreating rootfs_data for free PEBs)..."
		prx126_unmount_rootfs_data
		if prx126_get_ubi_node "rootfs_data" >/dev/null; then
			ubirmvol /dev/ubi0 -N rootfs_data || return 1
		fi
		if [ -z "$cur_ksize" ]; then
			ubimkvol /dev/ubi0 -N "$kernel_vol" -s "$alloc_ksize" || return 1
		elif [ "$kernel_size" -gt "$cur_ksize" ]; then
			ubirsvol /dev/ubi0 -N "$kernel_vol" -s "$alloc_ksize" || return 1
		fi
		if [ -z "$cur_rsize" ]; then
			ubimkvol /dev/ubi0 -N "$rootfs_vol" -s "$alloc_rsize" || return 1
		elif [ "$rootfs_size" -gt "$cur_rsize" ]; then
			ubirsvol /dev/ubi0 -N "$rootfs_vol" -s "$alloc_rsize" || return 1
		fi
		ubimkvol /dev/ubi0 -N rootfs_data -m || return 1
		prx126_ubi_mknodes
	fi

	kernel_node=$(prx126_get_ubi_node "$kernel_vol") || { echo "FATAL: $kernel_vol not found"; return 1; }
	rootfs_node=$(prx126_get_ubi_node "$rootfs_vol") || { echo "FATAL: $rootfs_vol not found"; return 1; }

	echo "Flashing ${kernel_vol} (${kernel_node}, ${kernel_size} bytes)..."
	ubiupdatevol "$kernel_node" "$kernel_file" || return 1
	echo "Releasing active rootfs mount / ubiblock before flashing ${rootfs_vol}..."
	prx126_unmount_rootfs_data
	for mp in $(awk '$3 == "squashfs" && $2 != "/" { print $2 }' /proc/mounts | sort -r); do
		umount "$mp" 2>/dev/null || umount -l "$mp" 2>/dev/null || true
	done
	ubiblock -r "$rootfs_node" 2>/dev/null || true
	echo "Flashing ${rootfs_vol} (${rootfs_node}, ${rootfs_size} bytes)..."
	ubiupdatevol "$rootfs_node" "$rootfs_file" || return 1

	data_node=$(prx126_get_ubi_node "rootfs_data")
	if [ -n "$data_node" ]; then
		prx126_unmount_rootfs_data
		if [ -s "$UPGRADE_BACKUP" ]; then
			echo "Restoring config backup into rootfs_data (${data_node})..."
			ubiupdatevol "$data_node" -t
			mkdir -p /tmp/restore_data
			if mount -t ubifs "$data_node" /tmp/restore_data; then
				cp "$UPGRADE_BACKUP" "/tmp/restore_data/$BACKUP_FILE"
				sync
				umount /tmp/restore_data
			else
				echo "WARNING: Failed to mount $data_node for config backup"
			fi
		else
			echo "Truncating rootfs_data (${data_node})..."
			ubiupdatevol "$data_node" -t || true
		fi
	fi

	if command -v fw_setenv >/dev/null 2>&1; then
		echo "Switching U-Boot commit_bank & active_bank to ${target_bank}..."
		fw_setenv commit_bank "$target_bank" || return 1
		fw_setenv commit_bank "$target_bank" || return 1
		fw_setenv active_bank "$target_bank" || return 1
	fi

	sync
	echo "PRX126 upgrade to bank ${target_bank} complete!"
	return 0
}

platform_do_upgrade() {
	local board=$(board_name)

	case "$board" in
	maxlinear,prx126-sfp-pon)
		prx126_do_upgrade "$1"
		;;
	*)
		default_do_upgrade "$1"
		;;
	esac
}
