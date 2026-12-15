# The PRX126's U-Boot loads the uImage at 0xa0020000 (physical 0x20020000, the EVA kernel's
# 0x60020000) and starts it there, as the vendor's.
KERNEL_LOADADDR := 0xa0020000
KERNEL_ENTRY := 0xa0020000

# Lantiq/MaxLinear PRX300 U-Boot "update_fullimage" multi-uImage format:
#   outer IH_TYPE_MULTI wrapping concatenated [kernel uImage] + [Bootcore uImage] + [RootFS uImage].
# Builds the open-source MIPS 4Kec Bootcore uImage from ../prx300/bootcore by default
# (override via PRX300_BOOTCORE=/path/to/custom.uimg if needed).
PRX300_BOOTCORE_SRC := ../prx300/bootcore
PRX300_BOOTCORE_OUT := $(KDIR)/bootcore/bootcore.uimg
PRX300_BOOTCORE ?= $(PRX300_BOOTCORE_OUT)

define Build/prx300-bootcore
	$(if $(filter $(PRX300_BOOTCORE_OUT),$(PRX300_BOOTCORE)), \
		flock $(KDIR)/bootcore.lock env -u MAKEFLAGS make -C $(PRX300_BOOTCORE_SRC) \
			CROSS_COMPILE="$(TARGET_CROSS)" \
			MKIMAGE="$(STAGING_DIR_HOST)/bin/mkimage" \
			BUILD_DIR="$(KDIR)/bootcore" \
			OUT="$(PRX300_BOOTCORE_OUT)" \
	)
endef

define Build/prx300-sysupgrade-bootcore
	$(call Build/prx300-bootcore)
	@if [ -n "$(PRX300_BOOTCORE)" ] && [ -f "$(PRX300_BOOTCORE)" ]; then \
		rm -rf $@.bcdir && mkdir -p $@.bcdir/sysupgrade-$(DEVICE_NAME) && \
		cp "$(PRX300_BOOTCORE)" $@.bcdir/sysupgrade-$(DEVICE_NAME)/bootcore && \
		$(TAR) -rf $@ -C $@.bcdir --numeric-owner --owner=0 --group=0 \
			$(if $(SOURCE_DATE_EPOCH),--mtime="@$(SOURCE_DATE_EPOCH)") \
			sysupgrade-$(DEVICE_NAME)/bootcore && \
		rm -rf $@.bcdir; \
	fi
endef

define Build/prx300-fullimage
	$(call Build/prx300-bootcore)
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

# PRX126 has 108 MiB system_sw NAND and 1 GiB RAM: use EROFS with ZSTD (level 15,
# 64 KiB pcluster) for a balanced size (~17 MiB rootfs) and fast decompression.
EROFSCOMP := zstd,15
EROFS_PCLUSTERSIZE := 65536

define Device/maxlinear_prx126-sfp-pon
  $(Device/NAND)
  FILESYSTEMS := erofs
  DEVICE_VENDOR := MaxLinear
  DEVICE_MODEL := PRX126 SFP PON
  KERNEL := kernel-bin | append-dtb | lzma | pad-to 16 | uImage lzma
  DEVICE_PACKAGES := -urngd -urandom-seed -odhcpd-ipv6only omci-utils-ng omci-utils-ng-assist gpon-pon-watch tr069d ethtool kmod-prx300-mpe luci-ssl luci-app-gpon \
	luci-theme-footstrap luci-i18n-base-zh-cn luci-i18n-firewall-zh-cn \
	luci-i18n-package-manager-zh-cn luci-i18n-footstrap-zh-cn luci-i18n-gpon-zh-cn
  IMAGES := sysupgrade.bin fullimage.img
  IMAGE/sysupgrade.bin := sysupgrade-tar | prx300-sysupgrade-bootcore | append-metadata
  IMAGE/fullimage.img := prx300-fullimage
endef
TARGET_DEVICES += maxlinear_prx126-sfp-pon
