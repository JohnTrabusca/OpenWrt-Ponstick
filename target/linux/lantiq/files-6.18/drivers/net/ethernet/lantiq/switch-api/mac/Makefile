ccflags-y += -Wno-error=implicit-fallthrough -Wno-error=missing-prototypes -Wno-error=missing-declarations -Wno-error=unused-function -Wno-error=enum-conversion -Wno-error=dangling-pointer -Wno-error=cast-function-type -Wno-error=address -Wno-error=enum-int-mismatch -Wno-error=unused-value
#
# Makefile for MAC
#

ccflags-y += -I$(src)
obj-$(CONFIG_LTQ_ETHSW_API) += mac_driver.o

mac_driver-objs = macsec_drv.o 
mac_driver-objs += mac_drv.o 
mac_driver-objs += xgmac_main.o 
mac_driver-objs += xgmac_debug.o 
mac_driver-objs += xgmac_mtl_api.o 
mac_driver-objs += xgmac_ptp.o 
mac_driver-objs += xgmac_mac_api.o 
mac_driver-objs += mac_cli.o 
mac_driver-objs += xgmac_mdio.o 
mac_driver-objs += mac_cfg.o 
mac_driver-objs += gswss_api.o 
mac_driver-objs += gswss_mac_api.o 
mac_driver-objs += lmac_api.o
mac_driver-objs += mac_tx_fifo.o

