/* SPDX-License-Identifier: GPL-2.0-only */
/* prx300.h — MaxLinear PRX300 / PRX126 hardware backend (pon_mbox Generic Netlink + SFF-8472 DDM). */
#ifndef OMNG_LIB_GPON_PRX300_H
#define OMNG_LIB_GPON_PRX300_H

#include "base/base.h"

#define PRX300_PON_MODE_UNKNOWN		0u
#define PRX300_PON_MODE_GPON		1u
#define PRX300_PON_MODE_XGPON		2u
#define PRX300_PON_MODE_XGSPON		3u

#define PRX300_MBOX_D_WRITE		0u
#define PRX300_MBOX_D_READ		1u

#define PRX300_FW_VERSION_CMD_ID	0x0001u
#define PRX300_OPTIC_CFG_CMD_ID		0x000au
#define PRX300_XGPON_CFG_CMD_ID		0x2003u
#define PRX300_GPON_CFG_CMD_ID		0x200fu
#define PRX300_PLOAMD_CFG_CMD_ID	0x201cu
#define PRX300_GTC_STATUS_CMD_ID	0x2023u
#define PRX300_PLOAM_STATE_CMD_ID	0x2024u
#define PRX300_OMCI_IK_CMD_ID		0x2027u
#define PRX300_GTC_CFG_CMD_ID		0x2040u
#define PRX300_OMCI_CFG_CMD_ID		0x204bu
#define PRX300_XGPON_CRED_CMD_ID	0x2055u
#define PRX300_GPON_CRED_CMD_ID		0x2056u
#define PRX300_FEC_COUNTERS_CMD_ID	0x2081u

struct prx300_ddm {
	s32 temp_c100;		/* temperature in 0.01 degC */
	u32 vcc_mv;		/* supply voltage in mV */
	u32 bias_ua;		/* TX bias current in uA */
	u32 tx_nw;		/* TX optical power in nW */
	u32 rx_nw;		/* RX optical power in nW */
	u16 raw_temp;		/* SFF-8472 A2[96..97] */
	u16 raw_vcc;		/* SFF-8472 A2[98..99] */
	u16 raw_bias;		/* SFF-8472 A2[100..101] */
	u16 raw_tx;		/* SFF-8472 A2[102..103] */
	u16 raw_rx;		/* SFF-8472 A2[104..105] */
	u8 status_ctrl;		/* SFF-8472 A2[110] */
	bool tx_enabled;
	bool rx_los;
};

/* Returns true on PRX300 (no /dev/onu0, PRX300 SFP/I2C or pon_mbox present). */
bool prx300_is_active(void);

/* Send a PON FW mailbox command over the kernel "pon_mbox" Generic Netlink family.
 * Returns reply payload byte count (>= 0) on success, or -errno on error. */
int prx300_mbox_send(u16 cmd, u8 rw, const void *in, u32 in_len, void *out, u32 out_cap);

/* Reset PON IP into the requested PON mode (PRX300_PON_MODE_*). */
int prx300_mbox_reset(u8 mode);

/* Query current PLOAM state (normalized to 0..7) via PONFW_PLOAM_STATE_CMD_ID. */
int prx300_ploam_state_get(u32 *curr, u32 *prev, u32 *elapsed_ms);

/* Query live GTC status (ONU-ID, EqD, response time, DS/US FEC) via PONFW 0x2023. */
struct prx300_gtc_status {
	u32 onu_id;
	u32 eqd;
	u32 response_time;
	u32 psm_state;
	u32 gtc_stat;
	bool ds_fec;
	bool us_fec;
};
int prx300_gtc_status_get(struct prx300_gtc_status *st);

/* Query live FEC / GTC counters via PONFW 0x2081. */
struct prx300_fec_counters {
	u64 words_corr;
	u64 words_uncorr;
	u64 bytes_corr;
	u64 fec_sec;
};
int prx300_fec_counters_get(struct prx300_fec_counters *fc);

/* Query PON firmware version string via PONFW_FW_VERSION_CMD_ID. */
int prx300_fw_version_get(char *out, u32 cap);

/* Rebind at24 PMD EEPROM drivers (0-0050/51, 0-004e/4f) if boot-time probe missed them. */
void prx300_at24_ensure_bound(void);

/* Read SFF-8472 DDM telemetry from physical PMD EEPROM (0-0051 / /dev/sfp_eeprom1). */
int prx300_ddm_read(struct prx300_ddm *ddm);

/* Emulate Falcon typed getters (TY_RX/TX/LT/DT/VCC/PLOAM/PSM/VERSION) for omci_ngd. */
int prx300_typed_ioctl(bool is_optic, u32 req, void *buf, u32 len);

/* Read LAN (eth0_0) link state & speed in Mbps from sysfs. */
int prx300_lan_status(bool *up, u32 *speed_mbps);

struct prx300_mac_entry {
	u8 mac[6];
	u32 fid;
	u32 bp;
	u16 subif;
	int age;
	bool is_static;
	bool hit;
};

/* Query GSWIP-3.1 CTP RMON counters via /dev/switch_api/0. */
int prx300_gsw_rmon_ctp(u16 logical_port, u32 subif_group,
			u64 *rx_bytes, u64 *tx_bytes,
			u32 *rx_pkts, u32 *tx_pkts);

/* Read GSWIP-3.1 hardware MAC bridge table via /dev/switch_api/0. */
int prx300_gsw_mac_table(struct prx300_mac_entry *out, u32 cap);

/* Configure ONU Serial Number & Registration ID / Password via pon_mbox. */
int prx300_cred_set(const u8 sn[8], const u8 *reg_id, u32 reg_len, u8 pon_mode);
void prx300_cred_get(u8 sn[8], u8 reg_id[36]);
/* Read active ONU Serial Number & Registration ID / Password directly from PON FW (0x2055/0x2056). */
int prx300_cred_hw_read(u8 sn[8], u8 reg_id[36], u8 *mode_out);

/* Create/delete a pon_eth RTNL "gem" netdevice on pon0 and bring it UP. */
int prx300_gem_netdev_add(const char *ifname, u8 gem_idx, u16 gem_id);
int prx300_gem_netdev_del(const char *ifname);

/* Open/close non-blocking AF_PACKET OMCI socket on gem-omci (or eventfd fallback). */
int prx300_omci_sock_open(bool *is_packet_sock);
int prx300_omci_send(int fd, bool is_packet_sock, const u8 *msg, u32 len);
int prx300_omci_recv(int fd, bool is_packet_sock, u8 *out, u32 cap, u32 *out_len);

/* Translate Falcon omcid ioctls to PRX300 pon_mbox / pon_eth / SFF-8472 DDM. */
int prx300_omcid_ioctl(bool is_optic, u32 cmd, void *data, u32 size);
/* Hint the exact T-CONT index (0..31) for a unicast GEM port before/on GEM_PORT_ADD/SET. */
void prx300_gem_tcont_hint(u16 gem_port_id, int tcont_idx);
/* Hint the ME 268 attr 10 Encryption key ring (0..3) for XGS-PON GEM ports. */
void prx300_gem_enc_hint(u16 gem_port_id, u8 enc_ring);

/* Periodic watchdog called by omcid: if stuck in O1 with valid optical RX signal
 * (e.g. after fiber unplug/replug or booting dark), re-run PON SerDes/FW bringup. */
void prx300_link_recovery_tick(u64 now_ms);

#define PRX300_SVC_VID_UNTAGGED	(-1)
#define PRX300_SVC_VID_ANY	(-3)

struct prx300_svc_rule {
	u16 gem_id;
	s32 router_vid;	/* 1..4094, PRX300_SVC_VID_UNTAGGED (-1), or PRX300_SVC_VID_ANY (-3) */
	s32 olt_vid;	/* 1..4094, PRX300_SVC_VID_UNTAGGED (-1), or PRX300_SVC_VID_ANY (-3) */
	s8 router_pcp;	/* -1 = unspecified/passthrough, 0..7 = explicit 802.1p egress PCP */
	s8 olt_pcp;	/* -1 = unspecified/passthrough, 0..7 = explicit 802.1p egress PCP */
	bool mc;
};

#define PRX300_MGMT_IFNAME	"pon_mgmt"

/* Configure desired IGMP version (0 = auto/default, 1..3 = explicit) on managed PRX300 bridges. */
void prx300_igmp_ver_set(u8 ver);

/* Enable or disable N:1 shared-VLAN bridge mode (multiple eth0_0.<rvid> sharing one swv<ovid> with gem<id>.<ovid>). */
void prx300_nto1_mode_set(bool enable);

/* Synchronize PRX300 Linux 802.1Q VLAN sub-interfaces & per-service bridges with omcid's Service Map. */
void prx300_svc_sync(const struct prx300_svc_rule *rules, u32 nrules);
void prx300_svc_ensure_up(void);

/* Manage the management/TR-069 virtual NIC (pon_mgmt) on its backing GEM netdev.
 * When router_vid is 1..4094, pon_mgmt is created as a bridge containing both
 * gem<id>.<olt_vid> and eth0_0.<router_vid> so the VLAN passes through to the
 * backend router while the module also runs local DHCP on pon_mgmt. */
void prx300_mgmt_prepare(u16 gem_id, s32 olt_vid, s32 router_vid);
void prx300_mgmt_sync(u16 gem_id, s32 olt_vid, s32 router_vid);

#endif
