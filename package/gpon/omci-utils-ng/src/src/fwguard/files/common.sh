# SPDX-License-Identifier: GPL-2.0-only
# /usr/libexec/omci-ng/guard/common.sh — the OLT firmware guard (omci-utils-ng, TASKS #485). Sourced by the three wrappers.
#
# WHY: when an OLT pushes a software image (OMCI Start/End Software Download on ME 7), the vendor omcid (7.5.1, which this
# image shipped until r650) stored it with `mtd write <file> <the slot NOT running>` (fork + execlp, a PATH lookup), ran
# goi_store_uboot.sh (which re-packs /etc/optic into the U-Boot variable goi_config, the unit's only
# calibration copy) and committed it with `fw_setenv committed_image N` + `imageN_is_valid`/`imageN_version`; stock2's
# omcid patch removed only the reboot, so the unit's other slot would have been overwritten and booted at the next power
# cycle (port_scoping/isp_compat/ISP_COMPAT_REPORT.md §5). OUR omcid (r651+) captures a pushed image to RAM and never
# installs it; this guard stays as defence in depth against any path that would still reach the flash or the env.
#
# HOW: this directory is FIRST in omcid's PATH and nobody else's (omcid.sh: procd env PATH). Every command omcid runs
# by bare name (mtd, fw_setenv, fw_printenv — our omcid never runs them by absolute path, CLAUDE.md) comes here first.
# With the guard ON (the default: gpon.onu.olt_fw_guard absent or not '0'):
#   mtd …                         not run; exit 0 (omcid logs "Stored ONU SW image" and answers the OLT as usual)
#   fw_setenv <protected> …       not written; the value is remembered in the shadow file
#   fw_printenv [-n] <protected>  answered from the shadow file when the name is there (omcid reads back what it wrote)
#   anything else                 exec the real command, arguments untouched
# The OLT sees the same OMCI exchange as before; the flash and the U-Boot env are never written. After a reboot omcid
# reports the real (old) versions again, so an OLT that insists pushes again — each time blocked and logged.
# With the guard OFF ('0'), every call goes straight to the real command (stock behaviour).
#
# Logged: one syslog line per blocked call (tag omci-fw-guard) and the last 20 in $GUARD_LOG for LuCI. Values are
# NEVER logged: goi_config is this unit's calibration and is kilobytes long; only the variable NAME is.

GUARD_RUN="${OMCI_NG_RUN:-/var/run/omci-ng}"
GUARD_LOG="$GUARD_RUN/fw_guard.log"
GUARD_SHADOW="$GUARD_RUN/fw_guard.shadow"

guard_on() {
	[ "$(uci -q get gpon.onu.olt_fw_guard)" != "0" ]
}

# the U-Boot variables omcid writes for an OLT software download (and nothing else it writes)
guard_protected() {
	case "$1" in
		committed_image|image0_is_valid|image1_is_valid|image0_version|image1_version|goi_config) return 0 ;;
	esac
	return 1
}

# guard_log <what>: one line, no values
guard_log() {
	logger -t omci-fw-guard "OLT software download: blocked $1 (the flash and the U-Boot env are unchanged; LuCI: GPON > Connection)"
	mkdir -p "$GUARD_RUN" 2>/dev/null
	{ [ -f "$GUARD_LOG" ] && tail -n 19 "$GUARD_LOG"; echo "$(date +%s) $1"; } > "$GUARD_LOG.tmp" 2>/dev/null &&
		mv -f "$GUARD_LOG.tmp" "$GUARD_LOG"
}
