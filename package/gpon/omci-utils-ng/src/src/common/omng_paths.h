/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_paths.h — THE path registry of omci-utils-ng's C code (TASKS #657 D1, W932): every program, script and file of OUR
 * installed layout that C code names is spelled HERE and nowhere else; gate 2kr (port_scoping/scripts/opt_lantiq_check.py)
 * fails on the vendor directory anywhere outside this file's vendor release-file definition.
 *
 * THE PROGRAM (TASKS #492, DESIGN_OMNG_492.md §3): every tool is an applet of /usr/sbin/omng and runs through a symlink, so
 * /proc/self/exe of any tool on the unit is OMNG_PROGRAM_PATH. The env-write guards of config_onu and sfp_i2c require EXACTLY it
 * (W487 F2: a copy elsewhere — /tmp, an install tree, the overlay, a copy at a tool's other path — may never write the U-Boot
 * environment).
 *
 * THE LAYOUT (OpenWrt's): administrator commands and daemons in OMNG_SBIN; programs run only by other programs (procd, omcid,
 * the monitor, rpcd) in OMNG_LIBEXEC. The vendor's program directory /opt/lantiq/bin is not on the image at all (W941, the user
 * 2026-10-27: its 27 compatibility symlinks, kept from TASKS #657 D1 to r665, were removed — no program of ours called through
 * them, and one way of naming each program is the rule). */
#ifndef OMNG_PATHS_H
#define OMNG_PATHS_H
#define OMNG_PROGRAM_PATH "/usr/sbin/omng"

#define OMNG_SBIN "/usr/sbin/"                         /* administrator commands: omng's applets, omcid, the donor tools */
#define OMNG_LIBEXEC "/usr/libexec/omci-ng/"          /* internal programs: run by procd, omcid, the monitor, rpcd only */

#define OMNG_BIN_CONFIG_ONU OMNG_SBIN "config_onu"
#define OMNG_BIN_OMCI_TRACE OMNG_SBIN "omci_trace"
#define OMNG_BIN_OMCID OMNG_SBIN "omcid"
#define OMNG_BIN_ONU OMNG_SBIN "onu"
#define OMNG_BIN_OPTIC OMNG_SBIN "optic"
#define OMNG_BIN_SFP_I2C OMNG_SBIN "sfp_i2c"
#define OMNG_BIN_GPIO_SETUP OMNG_SBIN "gpio_setup.sh"   /* a donor tool (gpon-stack-config); only the sandbox builds run it */
#define OMNG_BIN_DEBUG OMNG_LIBEXEC "debug"             /* the donor's "one click" collector the monitor runs (gpon-stack-bin) */
#define OMNG_BIN_OMCI_HOOK OMNG_LIBEXEC "omci_hook"
#define OMNG_BIN_OMCI_ASSIST "/usr/bin/omci_assist"  /* the Connection assistant (ucode, package omci-utils-ng-assist — optional) */
#define OMNG_BIN_FW_PRINTENV OMNG_SBIN "fw_printenv"   /* uboot-envtools: the boot loader's settings, read */
#define OMNG_BIN_UCODE "/usr/bin/ucode"
/* the agent API's write verbs and THE trial mechanism, the journal (ucode, package omci-utils-ng-assist — optional): `omng
 * profile import` tries an imported profile through it (W1189 §1.7) */
#define OMNG_AGENT_PROG "/usr/share/omci-ng/agent/agent.uc"

/* the owner's local ONT profiles (W1189 §1.2, §1.7): x_<name>.json + its template x_<name>.ini, at most four, written and removed
 * only by `omng profile`; omcid's library loader reads them beside the shipped library. Under /etc/omci-ng: kept across a
 * sysupgrade (keep.d omci-ng) and in a backup */
#define OMNG_PROFILES_DIR "/etc/omci-ng/profiles"

/* The package manager's per-package file lists (apk: <dir>/<package>.list, one installed path per line, shipped in each package):
 * the GPON userland's name list — pon_watch's BUILD.txt hashes every program the GPON packages install (W941). */
#define OMNG_APK_LISTS "/lib/apk/packages"

/* The VENDOR's release file: read only as one of the release files of a slot that may hold a foreign (stock) image
 * (slot_inspect; ocal's vendor read). Our image does not carry it. */
#define OMNG_VENDOR_IMAGE_VERSION "/opt/lantiq/image_version"
#endif
