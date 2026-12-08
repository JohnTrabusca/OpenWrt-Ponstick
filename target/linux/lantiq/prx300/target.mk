ARCH:=mips
SUBTARGET:=prx300
BOARDNAME:=PRX300
FEATURES+=no-mips16 nand ramdisk erofs squashfs ubifs
CPU_TYPE:=24kc

DEFAULT_PACKAGES+=uboot-envtools

define Target/Description
	MaxLinear (Intel) PRX300: the PRX126 XGS-PON SFP stick.
endef
