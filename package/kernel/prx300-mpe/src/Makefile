obj-m += prx300_mpe_hal.o prx300_mpe_offload.o
prx300_mpe_hal-objs := ltq_mpe_hal.o ltq_mpe_hal_proc.o mpe_compat.o

ccflags-y += -I$(src)/include -I$(src) \
	-Wno-unused-variable -Wno-unused-function -Wno-unused-but-set-variable \
	-Wno-missing-prototypes -Wno-missing-declarations -Wno-old-style-declaration -Wno-implicit-fallthrough \
	-Wno-format -Wno-pointer-to-int-cast -Wno-int-to-pointer-cast \
	-Wno-sign-compare -Wno-parentheses -Wno-strict-prototypes \
	-Wno-misleading-indentation -Wno-address -Wno-array-bounds \
	-Wno-enum-conversion -Wno-cast-function-type -Wno-attribute-warning \
	-DCONFIG_SOC_GRX500=1 -DCONFIG_SOC_PRX=1 -DCONFIG_BIG_ENDIAN=1 -DFIRMWARE_REQUEST=1
