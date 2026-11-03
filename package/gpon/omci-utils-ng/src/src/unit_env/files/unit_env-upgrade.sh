# SPDX-License-Identifier: GPL-2.0-only
# /lib/upgrade/unit_env.sh — W841 (TASKS #639): a configuration backup carries the boot loader settings (omci-utils-ng
# src/unit_env/; design port_scoping/omci_utils/DESIGN_FACTORY_RESET_FLASH_TOOLS.md §4.2). Before sysupgrade builds a backup
# (`sysupgrade -b`, LuCI's "Generate archive", the archive an upgrade keeps, `sysupgrade -l`), refresh
# /etc/omci-ng/unit_env.snapshot so the archive carries the env as it is NOW (/etc/omci-ng/ is in keep.d). sysupgrade sets
# sysupgrade_init_conffiles, sources every /lib/upgrade/*.sh, then runs those hooks with the list file as their argument, in
# order: this hook goes FIRST, so the list built after it already sees the file. A failure changes nothing: the archive then
# carries the copy the last env write or boot made. (The RESTORE is target platform.sh's platform_restore_backup, which hands
# the archive to `omng unit_env restore`.)

unit_env_backup_hook() {
	/usr/sbin/omng unit_env snapshot --quiet >/dev/null 2>&1
	return 0
}

case " $sysupgrade_init_conffiles " in
	*" unit_env_backup_hook "*) ;;
	*) sysupgrade_init_conffiles="unit_env_backup_hook $sysupgrade_init_conffiles" ;;
esac
