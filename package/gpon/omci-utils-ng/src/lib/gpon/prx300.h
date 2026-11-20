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
#define PRX300_PLOAM_STATE_CMD_ID	0x2024u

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

/* Query PON firmware version string via PONFW_FW_VERSION_CMD_ID. */
int prx300_fw_version_get(char *out, u32 cap);

/* Read SFF-8472 DDM telemetry from physical PMD EEPROM (0-0051 / /dev/sfp_eeprom1). */
int prx300_ddm_read(struct prx300_ddm *ddm);

/* Emulate Falcon typed getters (TY_RX/TX/LT/DT/VCC/PLOAM/PSM/VERSION) for omci_ngd. */
int prx300_typed_ioctl(bool is_optic, u32 req, void *buf, u32 len);

/* Read LAN (eth0_0) link state & speed in Mbps from sysfs. */
int prx300_lan_status(bool *up, u32 *speed_mbps);

#endif
