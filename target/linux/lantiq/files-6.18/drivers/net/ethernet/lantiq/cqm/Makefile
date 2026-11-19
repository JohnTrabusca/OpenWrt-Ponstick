ccflags-y += -DCONFIG_INTEL_DATAPATH_HAL_GSWIP31=1 -Wno-error=empty-body -Wno-error=format
ccflags-y += -Wno-error=implicit-fallthrough -Wno-error=missing-prototypes -Wno-error=missing-declarations -Wno-error=unused-function -Wno-error=enum-conversion -Wno-error=dangling-pointer -Wno-error=cast-function-type -Wno-error=address -Wno-error=enum-int-mismatch -Wno-error=unused-value
#
# Makefile for CBM driver.
#

obj-$(CONFIG_LTQ_CBM) +=  cqm_dev.o cqm_common.o cbm_wrapper.o
ifneq ($(CONFIG_GRX500_CBM),)
obj-$(CONFIG_LTQ_CBM) += grx500/
endif
ifneq ($(CONFIG_PRX300_CQM),)
obj-$(CONFIG_LTQ_CBM) += prx300/
endif
