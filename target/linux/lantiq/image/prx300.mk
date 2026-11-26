# The PRX126's U-Boot loads the uImage at 0xa0020000 (physical 0x20020000, the EVA kernel's
# 0x60020000) and starts it there, as the vendor's.
KERNEL_LOADADDR := 0xa0020000
KERNEL_ENTRY := 0xa0020000

# Lantiq/MaxLinear PRX300 U-Boot "update_fullimage" multi-uImage format:
#   outer IH_TYPE_MULTI wrapping concatenated [kernel uImage] + [Bootcore uImage] + [RootFS uImage].
# Defaults to target/linux/lantiq/prx300/bootcore.uimg if present (override via PRX300_BOOTCORE=...).
PRX300_BOOTCORE ?= $(wildcard ../prx300/bootcore.uimg)
define Build/prx300-fullimage
	dd if=$(IMAGE_ROOTFS) of=$@.rootfs bs=16 conv=sync
	mkimage -A mips -O linux -C lzma -T filesystem -a 0x00 \
		-e 0x00 -n 'UGW RootFS' \
		-d $@.rootfs $@.rootfs.uimg
	cat $(IMAGE_KERNEL) $(if $(PRX300_BOOTCORE),$(PRX300_BOOTCORE)) $@.rootfs.uimg > $@.multi
	mkimage -A mips -O linux -T multi -a 0x00 -C none \
		-e 0x00 -n 'OpenWrt fullimage' \
		-d $@.multi $@
	rm -f $@.rootfs $@.rootfs.uimg $@.multi
endef

define Device/maxlinear_prx126-sfp-pon
  $(Device/NAND)
  DEVICE_VENDOR := MaxLinear
  DEVICE_MODEL := PRX126 SFP PON
  KERNEL := kernel-bin | append-dtb | lzma | pad-to 16 | uImage lzma
  DEVICE_PACKAGES := omci-utils-ng omci-utils-ng-assist gpon-pon-watch tr069d ethtool kmod-prx300-mpe luci-ssl luci-app-gpon \
	luci-theme-footstrap luci-i18n-base-zh-cn luci-i18n-firewall-zh-cn \
	luci-i18n-package-manager-zh-cn luci-i18n-footstrap-zh-cn luci-i18n-gpon-zh-cn
  IMAGES := sysupgrade.bin fullimage.img
  IMAGE/fullimage.img := prx300-fullimage
endef
TARGET_DEVICES += maxlinear_prx126-sfp-pon
