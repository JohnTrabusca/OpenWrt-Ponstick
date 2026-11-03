ARCH:=mips
SUBTARGET:=prx300
BOARDNAME:=PRX300
FEATURES+=no-mips16 ramdisk source-only
CPU_TYPE:=24kc

define Target/Description
	MaxLinear (Intel) PRX300: the PRX126 XGS-PON SFP stick.
	Bring-up: one core, a serial console and an initramfs; no flash, network or PON yet.
endef
