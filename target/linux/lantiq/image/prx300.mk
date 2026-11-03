# The PRX126's U-Boot loads the uImage at 0xa0020000 (physical 0x20020000, the EVA kernel's
# 0x60020000) and starts it there, as the vendor's.
KERNEL_LOADADDR := 0xa0020000
KERNEL_ENTRY := 0xa0020000

define Device/maxlinear_prx126-sfp-pon
  DEVICE_VENDOR := MaxLinear
  DEVICE_MODEL := PRX126 SFP PON
  # RAM boot only for now (U-Boot: tftpboot + bootm): no flash layout, no sysupgrade image
  IMAGES :=
endef
TARGET_DEVICES += maxlinear_prx126-sfp-pon
