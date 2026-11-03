# /lib/functions/gpon_board.sh — which Falcon SFP BOARD this image runs on, for the files that differ per board. Sourced:
#   . /lib/functions/gpon_board.sh
#   gpon_board          prints  sps  the Source Photonics board: Huawei MA5671A, Alcatel-Lucent / Nokia G-010S-P (one U-Boot,
#                                    DTB and laser; the EEPROM chip-or-emulation difference is the sfp_i2c probe's, W842)
#                                    cig  the CIG board: Nokia G-010S-A (another laser: goi_defaults, synce)
# The board is the U-Boot's: the SPS sticks run U-Boot 2011.12-lantiq-gpon-1.2.24, the G-010S-A 2015.04-lantiq-gpon-1.3.x
# (DATA: NOKIA-16MB, a G-010S-A flash dump, 2022-02; omci-utils-ng stick_id sticks.json). U-Boot writes `ver` at every boot,
# so it cannot go stale; without one (a RAM boot) the U-Boot partition itself is read. `fw_setenv board_vendor nokia` (cig) or
# huawei / alcatel (sps) overrides it. Read-only: nothing here writes the env or the flash.
gpon_board() {
	local v

	case "$(fw_printenv -n board_vendor 2>/dev/null)" in
	nokia) echo cig; return 0 ;;
	huawei|alcatel) echo sps; return 0 ;;
	esac
	v=$(fw_printenv -n ver 2>/dev/null)
	# (busybox tr here has no [:print:] class: FEATURE_TR_CLASSES is off)
	[ -n "$v" ] || v=$(dd if=/dev/mtd0 bs=64k count=4 2>/dev/null | tr -c ' -~' '\n' | grep 'U-Boot 20' | head -n 1)
	# config_onu's is_nokia_device() rule (asc0 = 3, next_active), the one definition: the release names 2015.04
	case "$v" in
	*2015.04*) echo cig ;;
	*) echo sps ;;
	esac
}
