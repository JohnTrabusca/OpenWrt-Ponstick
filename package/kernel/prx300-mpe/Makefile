include $(TOPDIR)/rules.mk
include $(INCLUDE_DIR)/kernel.mk

PKG_NAME:=prx300-mpe
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

define KernelPackage/prx300-mpe
  SUBMENU:=Network Devices
  TITLE:=PRX300 MPE L3 Hardware Offload HAL & nf_flow_table Bridge
  DEPENDS:=@TARGET_lantiq_prx300 +kmod-nft-offload
  FILES:=$(PKG_BUILD_DIR)/prx300_mpe_hal.ko $(PKG_BUILD_DIR)/prx300_mpe_offload.ko
  AUTOLOAD:=$(call AutoLoad,70,prx300_mpe_hal prx300_mpe_offload)
endef

define KernelPackage/prx300-mpe/description
  MaxLinear/Intel PRX300 MPE (Multi-Purpose Engine) HAL driver for
  launching mpe_fw_be.img on VPE cpu3 and providing L3 hardware offload.
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
	$(CP) ./src/* $(PKG_BUILD_DIR)/
endef

define Build/Compile
	$(KERNEL_MAKE) M="$(PKG_BUILD_DIR)" modules
endef

$(eval $(call KernelPackage,prx300-mpe))
