# /lib/functions/gpon_board.sh — which Falcon SFP BOARD this image runs on, for the files that differ per board. Sourced:
#   . /lib/functions/gpon_board.sh
#   gpon_board          prints  sps  the Source Photonics board: Huawei MA5671A, Alcatel-Lucent / Nokia G-010S-P (one U-Boot,
#                                    DTB and laser; the EEPROM chip-or-emulation difference is the sfp_i2c probe's, W842)
#                                    cig  the CIG board: Nokia G-010S-A (another laser: goi_defaults, synce)
#   gpon_vendor / gpon_hostname   the stick's maker, and the hostname it gets (below)
# An explicit board_vendor wins. Next is the physical EEPROM's exact part number (sfp_hw_a0.id), then U-Boot's release:
# the SPS sticks run U-Boot 2011.12-lantiq-gpon-1.2.24, the G-010S-A 2015.04-lantiq-gpon-1.3.x. Unknown or unreadable
# EEPROM content always falls through to U-Boot. Read-only: nothing here writes the env or the flash.
gpon_a0_pn() {
	local p
	p=$(sed -n 's/^part_number=//p' /var/run/omci-ng/sfp_hw_a0.id 2>/dev/null)
	echo "$p" | tr -d ' -_'
}

gpon_board() {
	local v

	case "$(fw_printenv -n board_vendor 2>/dev/null)" in
	nokia) echo cig; return 0 ;;
	huawei|alcatel) echo sps; return 0 ;;
	esac
	case "$(gpon_a0_pn)" in
	G010SA) echo cig; return 0 ;;
	G010SP) echo sps; return 0 ;;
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

# gpon_vendor   prints  huawei   the factory serial key gSerial carries HWTC (Huawei's firmware wrote it)
#                       nokia    the CIG board (G-010S-A)
#                       alcatel  any other SPS board (G-010S-P)
# board_vendor overrides it, then a known physical EEPROM model, then the factory gSerial / board rules. Only the vendor
# code is tested; the serial is never printed.
gpon_vendor() {
	local v

	v=$(fw_printenv -n board_vendor 2>/dev/null)
	case "$v" in huawei|alcatel|nokia) echo "$v"; return 0 ;; esac
	case "$(gpon_a0_pn)" in
	G010SA) echo nokia; return 0 ;;
	G010SP) echo alcatel; return 0 ;;
	esac
	case "$(fw_printenv -n gSerial 2>/dev/null)" in *HWTC*) echo huawei; return 0 ;; esac
	case "$(gpon_board)" in
	cig) echo nokia ;;
	*) echo alcatel ;;
	esac
}

# gpon_hostname   the hostname of the vendor's own image (the 19.07 huawei / nokia / alcatel images' system config)
gpon_hostname() {
	case "$(gpon_vendor)" in
	huawei) echo HUAWEI ;;
	nokia) echo NOKIA ;;
	*) echo Alcatel-Lucent ;;
	esac
}
