# The PRX126's U-Boot loads the uImage at 0xa0020000 (physical 0x20020000, the EVA kernel's
# 0x60020000) and starts it there, as the vendor's.
KERNEL_LOADADDR := 0xa0020000
KERNEL_ENTRY := 0xa0020000

define Device/maxlinear_prx126-sfp-pon
  $(Device/NAND)
  DEVICE_VENDOR := MaxLinear
  DEVICE_MODEL := PRX126 SFP PON
  DEVICE_PACKAGES := omci-utils-ng omci-utils-ng-assist gpon-pon-watch ethtool kmod-prx300-mpe luci-ssl luci-app-gpon \
	luci-theme-footstrap luci-i18n-base-zh-cn luci-i18n-firewall-zh-cn \
	luci-i18n-package-manager-zh-cn luci-i18n-footstrap-zh-cn luci-i18n-gpon-zh-cn
  IMAGES := sysupgrade.bin
endef
TARGET_DEVICES += maxlinear_prx126-sfp-pon
