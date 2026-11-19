ccflags-y += -Wno-error=empty-body -Wno-error=format
ccflags-y += -Wno-error=implicit-fallthrough -Wno-error=missing-prototypes -Wno-error=missing-declarations -Wno-error=unused-function -Wno-error=enum-conversion -Wno-error=dangling-pointer -Wno-error=cast-function-type -Wno-error=address -Wno-error=enum-int-mismatch -Wno-error=unused-value
#
# Makefile for CBM driver.
#

obj-$(CONFIG_LTQ_CBM) += cqm.o cqm_config.o cqm_debugfs.o
#CFLAGS_cqm.o := -DDEBUG
ccflags-y       += -Iinclude/net

