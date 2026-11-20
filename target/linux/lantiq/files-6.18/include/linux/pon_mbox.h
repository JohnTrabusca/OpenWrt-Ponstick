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

/* Common PON FW mailbox command IDs */
#define PONFW_FW_VERSION_CMD_ID		0x0001
#define PONFW_RANDOM_NUM_CMD_ID		0x0006
#define PONFW_HW_VERSION_CMD_ID		0x001b
#define PONFW_PLOAM_STATE_CMD_ID	0x0011

enum pon_mode pon_mbox_get_pon_mode(void);
int pon_mbox_send(u16 cmd, u8 rw, const void *in, size_t in_len,
		  void *out, size_t out_len);
int pon_mbox_send_ack(u16 cmd, u8 rw, u8 seq);
int pon_mbox_set_mode_and_reset(enum pon_mode mode);

#endif /* _LINUX_PON_MBOX_H */
