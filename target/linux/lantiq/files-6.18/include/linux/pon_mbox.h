/* SPDX-License-Identifier: GPL-2.0 */
#ifndef _LINUX_PON_MBOX_H
#define _LINUX_PON_MBOX_H

#include <linux/types.h>

enum pon_mode {
	PON_MODE_UNKNOWN = 0,
	PON_MODE_GPON = 1,
	PON_MODE_XGPON = 2,
	PON_MODE_XGSPON = 3,
	PON_MODE_NGPON2_2G5 = 4,
	PON_MODE_NGPON2_10G = 5,
};

#define PON_MBOX_D_WRITE	0
#define PON_MBOX_D_READ		1

/* Common PON FW mailbox command IDs (verified against PRX126 XG_v0.0.9 mod_pon_mbox.ko / mod_pon_eth.ko) */
#define PONFW_FW_VERSION_CMD_ID		0x0001
#define PONFW_RANDOM_NUM_CMD_ID		0x0006
#define PONFW_HW_VERSION_CMD_ID		0x001b
#define PONFW_ALARM_SET_CMD_ID		0x0021
#define PONFW_ALARM_CLEAR_CMD_ID	0x0022
#define PONFW_PLOAM_STATE_CMD_ID	0x2024
#define PONFW_GEM_PORT_CMD_ID		0x2060
#define PONFW_GEM_PORT_REMOVE_CMD_ID	0x2062
#define PONFW_ALLOC_ID_LINK_CMD_ID	0x2063
#define PONFW_ALLOC_ID_UNLINK_CMD_ID	0x2064
#define PONFW_ALLOC_ID_READ_CMD_ID	0x206b

/* Generic Netlink family & attributes (compatible with pon-mbox-drv) */
#define PON_MBOX_GENL_NAME	"pon_mbox"
#define PON_MBOX_GENL_VERSION	1

enum pon_mbox_genl_cmd {
	PON_MBOX_C_UNSPEC = 0,
	PON_MBOX_C_MSG = 1,
	PON_MBOX_C_RESET = 5,
};

enum pon_mbox_genl_attr {
	PON_MBOX_A_UNSPEC = 0,
	PON_MBOX_A_READ_WRITE = 1,
	PON_MBOX_A_COMMAND = 2,
	PON_MBOX_A_ACK = 3,
	PON_MBOX_A_DATA = 4,
	PON_MBOX_A_MODE = 8,
	__PON_MBOX_A_MAX = 26,
};
#define PON_MBOX_A_MAX (__PON_MBOX_A_MAX - 1)

enum pon_mode pon_mbox_get_pon_mode(void);
int pon_mbox_send(u16 cmd, u8 rw, const void *in, size_t in_len,
		  void *out, size_t out_len);
int pon_mbox_send_ack(u16 cmd, u8 rw, u8 seq);
int pon_mbox_set_mode_and_reset(enum pon_mode mode);

void pon_mbox_save_pon_dp_flags(u8 *flags);
void pon_mbox_ploam_state_callback_func_register(void (*cb)(u32 state));
void pon_mbox_alloc_id_link_callback_register(void (*cb)(const void *msg, size_t len));
void pon_mbox_alloc_id_unlink_callback_register(void (*cb)(const void *msg, size_t len, u8 seq));
void pon_mbox_mode_callback_register(int (*cb)(enum pon_mode mode));

#endif /* _LINUX_PON_MBOX_H */
