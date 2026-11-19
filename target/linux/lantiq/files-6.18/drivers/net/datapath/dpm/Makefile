ccflags-y += -Wall -Wno-error -I$(src) -I$(src)/hal
obj-$(CONFIG_INTEL_DATAPATH) += gwdpa-dpm.o

gwdpa-dpm-y := datapath_api.o datapath_misc.o datapath_notifier.o datapath_logical_dev.o
gwdpa-dpm-y += datapath_instance.o datapath_soc.o datapath_qos.o datapath_tx.o datapath_cqm.o datapath_pce.o
gwdpa-dpm-y += datapath_proc_api.o datapath_proc.o datapath_proc_qos.o datapath_api_fn.o datapath_api_fn_shim.o
gwdpa-dpm-y += datapath_ioctl.o datapath_dflt_q_map.o
gwdpa-dpm-$(CONFIG_INTEL_DATAPATH_SWITCHDEV) += datapath_swdev.o datapath_br_vlan.o
gwdpa-dpm-y += hal/datapath_misc.o hal/datapath_gswip.o
gwdpa-dpm-y += hal/datapath_ppv4.o hal/datapath_ppv4_api.o hal/datapath_rx.o hal/datapath_tx.o
gwdpa-dpm-y += hal/datapath_ppv4_session.o hal/datapath_spl_conn.o
gwdpa-dpm-$(CONFIG_INTEL_DATAPATH_SWITCHDEV) += hal/datapath_switchdev.o
gwdpa-dpm-y += hal/datapath_ext_vlan.o hal/datapath_tc_asym_vlan.o
gwdpa-dpm-y += hal/datapath_proc.o hal/datapath_mib_proc.o
