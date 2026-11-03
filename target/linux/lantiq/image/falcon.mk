# (2026-09-26, D27 EROFS tuning) the LZMA dictionary of the EROFS rootfs. image.mk's lzma,109 lets mkfs.erofs pick 4 x pcluster
# (512 KiB at our 128), and the kernel vmalloc()s one decoder dictionary of that size PER LZMA STREAM for as long as the rootfs
# is mounted (fs/erofs/decompressor_lzma.c: lzma_streams defaults to num_possible_cpus() — 2 on the SMP kernel since #535, so
# 2 x 256 KiB; two faults on two CPUs decode in parallel, W711). 256 KiB: -256 KiB of RAM per stream for +8 KB of rootfs,
# rootfs_data unchanged (17 erase blocks); 128 KiB would cost +96 KB and two erase blocks. Sweep: port_scoping/EROFS_TRIAL_W548.md §6.
ifeq ($(CONFIG_EROFS_FS_ZIP_LZMA),y)
# (#581, 2026-10-11) kernel 6.18's vmlinux grew ~1 erase block (organic core growth over 6.12->6.18),
# tightening the image0 fit. For 6.18 we recompress the rootfs harder — 512 KiB lzma dict + 512 KiB
# pcluster — which restores ~7 image0 overlay blocks (parity with 6.12), at ~+1 s boot and +512 KiB
# decode RAM (2 x dict on SMP). 6.12 already fits at 7 blocks with the lighter 256 KiB default below, so
# the SHIPPING 6.12 image keeps its boot/RAM profile unchanged (user decision 2026-10-11, 6.18-only).
# Boot/size analysis + the pcluster-vs-boot trade: resume box 2026-10-11.
ifeq ($(CONFIG_LINUX_6_18),y)
EROFSCOMP := lzma,level=109,dictsize=524288
EROFS_PCLUSTERSIZE := 524288
else
EROFSCOMP := lzma,level=109,dictsize=262144
endif
endif

define Device/lantiq_easy88388
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := EASY88388 Falcon FTTDP8 Reference Board
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_easy88388

define Device/lantiq_easy88444
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := EASY88444 Falcon FTTdp G.FAST Reference Board
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_easy88444

define Device/lantiq_easy98020
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := Falcon SFU Reference Board (EASY98020)
  DEVICE_VARIANT := v1.0-v1.7
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_easy98020

define Device/lantiq_easy98020-v18
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := Falcon SFU Reference Board (EASY98020)
  DEVICE_VARIANT := v1.8
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_easy98020-v18

define Device/lantiq_easy98021
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := Falcon HGU Reference Board (EASY98021)
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_easy98021

define Device/lantiq_easy98035synce
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := Falcon SFP Stick (EASY98035SYNCE)
  DEVICE_VARIANT := with Synchronous Ethernet
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_easy98035synce

define Device/lantiq_easy98035synce1588
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := Falcon SFP Stick (EASY98035SYNCE1588)
  DEVICE_VARIANT := with SyncE and IEEE1588
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_easy98035synce1588

define Device/lantiq_easy98000-nand
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := EASY98000 Falcon Eval Board
  DEVICE_VARIANT := NAND
  IMAGE_SIZE := 3904k
  DEVICE_PACKAGES := kmod-dm9000 kmod-i2c-lantiq kmod-eeprom-at24
  DEFAULT := n
endef
TARGET_DEVICES += lantiq_easy98000-nand

define Device/lantiq_easy98000-nor
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := EASY98000 Falcon Eval Board
  DEVICE_VARIANT := NOR
  IMAGE_SIZE := 3904k
  DEVICE_PACKAGES := kmod-dm9000 kmod-i2c-lantiq kmod-eeprom-at24
  DEFAULT := n
endef
TARGET_DEVICES += lantiq_easy98000-nor

define Device/lantiq_easy98000-sflash
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := EASY98000 Falcon Eval Board
  DEVICE_VARIANT := SFLASH
  IMAGE_SIZE := 7424k
  DEVICE_PACKAGES := kmod-dm9000 kmod-i2c-lantiq kmod-eeprom-at24
endef
TARGET_DEVICES += lantiq_easy98000-sflash

define Device/lantiq_falcon-mdu
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := Falcon / VINAXdp MDU Board
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_falcon-mdu

define Device/lantiq_falcon-sfp
  DEVICE_VENDOR := Lantiq
  DEVICE_MODEL := Falcon SFP Stick
  IMAGE_SIZE := 7424k
endef
TARGET_DEVICES += lantiq_falcon-sfp

# (TASKS #541, user 2026-10-03) ONE DEVICE PROFILE PER STICK. Each FALC ON stick this tree supports gets its own Device and
# its own DTS (target/linux/lantiq/dts/falcon_<vendor>_<model>.dts) whose `model` names it; LuCI reads that model through
# `ubus call system board`. lantiq_falcon-sfp above is upstream's generic definition, untouched and NOT selected: .config is
# single-profile (CONFIG_TARGET_PROFILE="DEVICE_huawei_ma5671a"), so only the selected device's kernel and images are built.
# DEVIATIONS.md §G "one device profile per stick".
define Device/huawei_ma5671a
  DEVICE_VENDOR := Huawei
  DEVICE_MODEL := MA5671A
  # board_name is the DTS's first compatible, "huawei,ma5671a" (SUPPORTED_DEVICES' default). An r605-or-older image of ours
  # was the generic lantiq_falcon-sfp: its board_name is "lantiq,falcon-sfp", and sysupgrade (fwtool_check_image) offers this
  # image to it only because that name is listed here too. Gate 2ik (port_scoping/scripts/gate_467.py clause U) runs both.
  SUPPORTED_DEVICES += lantiq,falcon-sfp
  # #531 (user, 2026-10-03): the uImage name carries Peter-Pon (U-Boot prints it at every boot; LuCI's Flash section and
  # config_onu's slot checker read it — co_uboot.c recognises both this and the older "MIPS OpenWrt Linux-6.x"). bless.sh
  # exports PETERPON_LABEL; mkimage keeps the first 32 bytes.
  UIMAGE_NAME := Peter-Pon $$(if $$(PETERPON_LABEL),$$(PETERPON_LABEL),dev) OpenWrt $$(LINUX_VERSION)
  # (r611, user 2026-10-04: fix the cause, never silence the warning) the uImage is padded to a whole number of 64 KiB erase
  # blocks: the LZMA data gets zero bytes so that data + the 64-byte header end on a block boundary (`pad-offset 64k 64`, the
  # padding INSIDE the uImage: ih_size and the data CRC cover it; U-Boot's LZMA decoder stops at the stream's own size). The rootfs
  # that follows then starts on a block, so mtdsplit's "kernel" ends and "rootfs" starts on one, and the kernel no longer says
  # `partition "kernel" doesn't end on an erase/write block -- force read-only` (that read-only was forced by the misalignment; aligned,
  # kernel/rootfs carry 0xc00 like their parent "linux", measured r611). Inside,
  # not after, the uImage: platform.sh (r574+) and fwtool find the rootfs at the uImage's own span, so images up to r610 accept it.
  # Cost: < 64 KiB of kernel (r610: 14,945 B), and the overlay loses a block only when the padding crosses one. DEVIATIONS §G.
  KERNEL := kernel-bin | append-dtb | lzma | pad-offset 64k 64 | uImage lzma
  IMAGE_SIZE := 7424k
  # (2026-09-23) an SFP stick has no buttons: the DT (ours and the vendor's) carries no gpio-keys node,
  # so gpio-button-hotplug (a falcon DEFAULT_PACKAGE, and on stock2 too) loads, binds nothing, and only
  # taints the kernel first. No kmod-leds-gpio either (2026-10-02, user): the DT has no gpio-leds node; the
  # package was empty (LEDS_GPIO built in by lantiq config-6.12), and falcon/config-6.12 now turns LEDS_GPIO off.
  # (#482 std-services, USER DECISION) no urngd: the kernel's crng is ready in preinit (~7.2 s uptime, every r582 boot) and
  # 6.12's /dev/random never polls writable once it is (drivers/char/random.c random_poll), so urngd's whole life is one
  # jitterentropy init + one 64-byte injection into an initialised pool: 6.7-6.9 s of CPU (/proc/<pid>/stat utime, 4 flash
  # boots) in the S00-S12 window, on a single core. stock2 ships it installed but not enabled (no S00urngd).
  # (#482 std-services, USER DECISION) no odhcpd: 90-gpon-network deletes dhcp.lan/wan ("No DHCP / RA service belongs on this
  # board", 2026-09-23), so odhcpd configures no interface (config.c set_interface only for `config dhcp`; netifd data carries
  # no ra/dhcpv6 modes) and idles; dnsmasq's generated config and procd JSON are identical without it (DNSMASQ_DHCP_VER=4).
  # (TASKS #534, USER DECISION 2026-10-02) no ca-bundle (182 KB installed, ~108 KB compressed): nothing of ours uses an HTTPS
  # client; only apk / LuCI's Software page (https feeds), `sysupgrade <https URL>` and uclient-fetch did, and those now fail the
  # certificate check (DEVIATIONS §G). No urandom-seed: it only mixed a 512-byte seed, written once at first boot, uncredited.
  DEVICE_PACKAGES := -kmod-gpio-button-hotplug -kmod-leds-gpio -urngd -odhcpd-ipv6only -ca-bundle -urandom-seed
  # (W548) the rootfs is EROFS (microLZMA): Device/Default's FILESYSTEMS := squashfs is overridden; the flash
  # artefact is *-erofs-sysupgrade.bin. The kernel mounts it through patches-6.12/904 (mtdsplit) and the
  # rootfstype= in CONFIG_CMDLINE (falcon/config-6.12). Spec: port_scoping/EROFS_TRIAL_W548.md.
  FILESYSTEMS := erofs
  # (2026-09-26, TASKS #467) the settings-layout version sysupgrade checks (/lib/upgrade/fwtool.sh). 1.0 on purpose: every
  # earlier image carried 1.0 (fwtool -i on r545-r570) and its units hold NO system.compat_version, which fwtool reads as
  # 1.0; fwtool refuses a keep-settings upgrade on ANY difference (its minor test strips nothing from the string, so it compares
  # the whole string) and a MAJOR difference even with -n, and an image != 1.0 publishes its real device list only as
  # new_supported_devices, which a compat-unaware sysupgrade cannot see. (Vendor firmware is no upgrade source either way:
  # stock2's board_name is "SFP" — lantiq_board_detect, read on the spare 2026-10-03 — which no image of ours lists, and
  # stock's sysupgrade cannot write this board at all, FLASHING_PROCEDURE.md §4.) The message is dormant until a unit's value
  # differs from ours. ⛔ Bump ONLY together with etc/board.d/05_compat-version (gate 2ik).
  DEVICE_COMPAT_VERSION := 1.0
  DEVICE_COMPAT_MESSAGE := The settings on this unit were written by a firmware with a different settings layout \
    (vendor firmware, another build, or a newer release of this one) and cannot be kept. \
    Upgrade without keeping settings: untick Keep settings in LuCI, or run sysupgrade -n. \
    If it is still refused, the layouts differ by a major version: run sysupgrade -F -n.
endef
TARGET_DEVICES += huawei_ma5671a
