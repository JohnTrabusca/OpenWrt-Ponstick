/* SPDX-License-Identifier: GPL-2.0-only */
/* prx300.c — MaxLinear PRX300 / PRX126 hardware backend (pon_mbox Generic Netlink + SFF-8472 DDM). */
#include "gpon/prx300.h"
#include "gpon/gpon.h"
#include "base/base.h"
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/ioctl.h>
#include <sys/eventfd.h>
#include <sys/uio.h>
#include <net/if.h>
#include <arpa/inet.h>
#include <linux/netlink.h>
#include <linux/genetlink.h>
#include <linux/rtnetlink.h>
#include <linux/if_packet.h>
#include <linux/if_ether.h>
#include <linux/if_arp.h>

#define PRX300_GENL_NAME	"pon_mbox"
#define PRX300_MBOX_C_MSG	1u
#define PRX300_MBOX_C_RESET	5u

#define PRX300_MBOX_A_RW	1u
#define PRX300_MBOX_A_CMD	2u
#define PRX300_MBOX_A_ACK	3u
#define PRX300_MBOX_A_DATA	4u
#define PRX300_MBOX_A_MODE	8u

static int g_prx300_active = -1;
static int g_genl_family = -1;
static u32 g_genl_seq = 1u;
static u32 g_last_ploam_state = 0u;

bool prx300_is_active(void)
{
	if (g_prx300_active < 0) {
		if (access(GPON_ONU_DEV, F_OK) == 0)
			g_prx300_active = 0;
		else if (access("/dev/sfp_eeprom0", F_OK) == 0 ||
			 access("/sys/bus/i2c/devices/0-0050/eeprom", F_OK) == 0 ||
			 access("/sys/class/net/pon0", F_OK) == 0)
			g_prx300_active = 1;
		else
			g_prx300_active = 0;
	}
	return g_prx300_active == 1;
}

static u8 *nla_append(u8 *p, u16 type, const void *val, u16 len)
{
	struct nlattr hdr;
	u16 total = (u16)NLA_ALIGN(NLA_HDRLEN + len);

	hdr.nla_len = (u16)(NLA_HDRLEN + len);
	hdr.nla_type = type;
	memcpy(p, &hdr, NLA_HDRLEN);
	if (len && val)
		memcpy(p + NLA_HDRLEN, val, len);
	if (total > NLA_HDRLEN + len)
		memset(p + NLA_HDRLEN + len, 0, (size_t)(total - (NLA_HDRLEN + len)));
	return p + total;
}

static int genl_open_sock(void)
{
	struct sockaddr_nl sa;
	struct timeval tv;
	int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_GENERIC);
	if (fd < 0)
		return -errno;

	memset(&sa, 0, sizeof sa);
	sa.nl_family = AF_NETLINK;
	if (bind(fd, (struct sockaddr *)&sa, sizeof sa) < 0) {
		int e = -errno;
		close(fd);
		return e;
	}

	tv.tv_sec = 2;
	tv.tv_usec = 0;
	(void)setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
	(void)setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
	return fd;
}

static int genl_resolve_family(int fd)
{
	u8 buf[256];
	struct nlmsghdr *nlh;
	struct genlmsghdr *gh;
	u8 *p;
	ssize_t n;
	u32 seq;

	if (g_genl_family > 0)
		return g_genl_family;

	memset(buf, 0, sizeof buf);
	nlh = (struct nlmsghdr *)buf;
	gh = (struct genlmsghdr *)(buf + NLMSG_HDRLEN);
	seq = ++g_genl_seq;

	nlh->nlmsg_type = GENL_ID_CTRL;
	nlh->nlmsg_flags = NLM_F_REQUEST;
	nlh->nlmsg_seq = seq;
	gh->cmd = CTRL_CMD_GETFAMILY;
	gh->version = 1;

	p = buf + NLMSG_HDRLEN + GENL_HDRLEN;
	p = nla_append(p, CTRL_ATTR_FAMILY_NAME, PRX300_GENL_NAME, (u16)(strlen(PRX300_GENL_NAME) + 1u));
	nlh->nlmsg_len = (u32)(p - buf);

	if (send(fd, buf, nlh->nlmsg_len, 0) < 0)
		return -errno;

	n = recv(fd, buf, sizeof buf, 0);
	if (n < (ssize_t)(NLMSG_HDRLEN + GENL_HDRLEN))
		return n < 0 ? -errno : -EPROTO;

	if (nlh->nlmsg_type == NLMSG_ERROR) {
		struct nlmsgerr *err = (struct nlmsgerr *)(buf + NLMSG_HDRLEN);
		return err->error ? err->error : -EIO;
	}

	p = buf + NLMSG_HDRLEN + GENL_HDRLEN;
	while (p + NLA_HDRLEN <= buf + n) {
		struct nlattr a;
		memcpy(&a, p, NLA_HDRLEN);
		if (a.nla_len < NLA_HDRLEN || p + a.nla_len > buf + n)
			break;
		if ((a.nla_type & NLA_TYPE_MASK) == CTRL_ATTR_FAMILY_ID &&
		    a.nla_len >= NLA_HDRLEN + 2) {
			u16 fam = 0;
			memcpy(&fam, p + NLA_HDRLEN, 2);
			g_genl_family = (int)fam;
			return g_genl_family;
		}
		p += NLA_ALIGN(a.nla_len);
	}
	return -ENOENT;
}

int prx300_mbox_send(u16 cmd, u8 rw, const void *in, u32 in_len, void *out, u32 out_cap)
{
	u8 buf[1024];
	struct nlmsghdr *nlh;
	struct genlmsghdr *gh;
	u8 *p;
	u8 ack = 1u;
	ssize_t n;
	int fd, fam, ret = 0;

	if (in_len > 512u)
		return -EMSGSIZE;

	fd = genl_open_sock();
	if (fd < 0)
		return fd;

	fam = genl_resolve_family(fd);
	if (fam < 0) {
		close(fd);
		return fam;
	}

	memset(buf, 0, sizeof buf);
	nlh = (struct nlmsghdr *)buf;
	gh = (struct genlmsghdr *)(buf + NLMSG_HDRLEN);

	nlh->nlmsg_type = (u16)fam;
	nlh->nlmsg_flags = NLM_F_REQUEST;
	nlh->nlmsg_seq = ++g_genl_seq;
	gh->cmd = PRX300_MBOX_C_MSG;
	gh->version = 1;

	p = buf + NLMSG_HDRLEN + GENL_HDRLEN;
	p = nla_append(p, PRX300_MBOX_A_RW, &rw, 1u);
	p = nla_append(p, PRX300_MBOX_A_CMD, &cmd, 2u);
	p = nla_append(p, PRX300_MBOX_A_ACK, &ack, 1u);
	if (in && in_len)
		p = nla_append(p, PRX300_MBOX_A_DATA, in, (u16)in_len);
	nlh->nlmsg_len = (u32)(p - buf);

	if (send(fd, buf, nlh->nlmsg_len, 0) < 0) {
		ret = -errno;
		close(fd);
		return ret;
	}

	n = recv(fd, buf, sizeof buf, 0);
	close(fd);
	if (n < (ssize_t)(NLMSG_HDRLEN + GENL_HDRLEN))
		return n < 0 ? -errno : -EPROTO;

	if (nlh->nlmsg_type == NLMSG_ERROR) {
		struct nlmsgerr *err = (struct nlmsgerr *)(buf + NLMSG_HDRLEN);
		return err->error ? err->error : -EIO;
	}

	p = buf + NLMSG_HDRLEN + GENL_HDRLEN;
	while (p + NLA_HDRLEN <= buf + n) {
		struct nlattr a;
		memcpy(&a, p, NLA_HDRLEN);
		if (a.nla_len < NLA_HDRLEN || p + a.nla_len > buf + n)
			break;
		if ((a.nla_type & NLA_TYPE_MASK) == PRX300_MBOX_A_DATA) {
			u32 dlen = (u32)(a.nla_len - NLA_HDRLEN);
			if (out && out_cap) {
				u32 copy = dlen < out_cap ? dlen : out_cap;
				memcpy(out, p + NLA_HDRLEN, copy);
			}
			return (int)dlen;
		}
		p += NLA_ALIGN(a.nla_len);
	}
	return 0;
}

int prx300_mbox_reset(u8 mode)
{
	u8 buf[128];
	struct nlmsghdr *nlh;
	struct genlmsghdr *gh;
	u8 *p;
	int fd, fam, ret = 0;

	fd = genl_open_sock();
	if (fd < 0)
		return fd;
	fam = genl_resolve_family(fd);
	if (fam < 0) {
		close(fd);
		return fam;
	}

	memset(buf, 0, sizeof buf);
	nlh = (struct nlmsghdr *)buf;
	gh = (struct genlmsghdr *)(buf + NLMSG_HDRLEN);
	nlh->nlmsg_type = (u16)fam;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	gh->cmd = PRX300_MBOX_C_RESET;
	gh->version = 1;

	p = buf + NLMSG_HDRLEN + GENL_HDRLEN;
	p = nla_append(p, PRX300_MBOX_A_MODE, &mode, 1u);
	nlh->nlmsg_len = (u32)(p - buf);

	if (send(fd, buf, nlh->nlmsg_len, 0) < 0)
		ret = -errno;
	else {
		ssize_t n = recv(fd, buf, sizeof buf, 0);
		if (n >= (ssize_t)(NLMSG_HDRLEN + sizeof(struct nlmsgerr)) &&
		    nlh->nlmsg_type == NLMSG_ERROR) {
			struct nlmsgerr *err = (struct nlmsgerr *)(buf + NLMSG_HDRLEN);
			ret = err->error;
		}
	}
	close(fd);
	return ret;
}

static u32 prx300_norm_ploam(u32 raw)
{
	/* PRX300 XGS-PON / XG-PON FW reports O1=10/11, O2-3=20/23, O4=40, O5=50/51, O6=60, O7=70
	 * or legacy GPON 0..7. Normalize both to standard ITU-T O1..O7 (1..7). */
	if (raw <= 7u)
		return raw;
	if (raw >= 10u && raw < 80u)
		return raw / 10u;
	return 1u;
}

int prx300_ploam_state_get(u32 *curr, u32 *prev, u32 *elapsed_ms)
{
	u32 rep[6];
	int n;

	memset(rep, 0, sizeof rep);
	n = prx300_mbox_send(PRX300_PLOAM_STATE_CMD_ID, PRX300_MBOX_D_READ, NULL, 0, rep, sizeof rep);
	if (n < 8)
		return n < 0 ? n : -EPROTO;

	/* PONFW 0x2024 reply: rep[1] (bytes 4..7) = current PLOAM state (O1=10..O7=70 or 0..7) */
	u32 st = prx300_norm_ploam(rep[1] & 0xffu);
	if (prev)
		*prev = g_last_ploam_state;
	g_last_ploam_state = st;
	if (curr)
		*curr = st;
	if (elapsed_ms)
		*elapsed_ms = 0u;
	return 0;
}

int prx300_fw_version_get(char *out, u32 cap)
{
	u32 rep[4];
	int n;

	if (!out || cap < 8u)
		return -EINVAL;
	memset(rep, 0, sizeof rep);
	n = prx300_mbox_send(PRX300_FW_VERSION_CMD_ID, PRX300_MBOX_D_READ, NULL, 0, rep, sizeof rep);
	if (n < 8)
		return n < 0 ? n : -EPROTO;

	/* rep[1] = major.minor.patch.build in bytes [31:24].[23:16].[15:8].[7:0] */
	snprintf(out, cap, "PRX300 PON FW v%u.%u.%u.%u",
		 (rep[1] >> 24) & 0xffu, (rep[1] >> 16) & 0xffu,
		 (rep[1] >> 8) & 0xffu, rep[1] & 0xffu);
	return 0;
}

int prx300_ddm_read(struct prx300_ddm *ddm)
{
	u8 a2[16];
	int fd;
	ssize_t n;

	if (!ddm)
		return -EINVAL;
	memset(ddm, 0, sizeof *ddm);

	/* Prefer live physical PMD EEPROM (0-0051) over cached /dev/sfp_eeprom1 */
	fd = open("/sys/bus/i2c/devices/0-0051/eeprom", O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		fd = open("/dev/sfp_eeprom1", O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return -errno;

	n = pread(fd, a2, sizeof a2, 96);
	close(fd);
	if (n < 15)
		return n < 0 ? -errno : -EIO;

	ddm->raw_temp = get_be16(a2 + 0);
	ddm->raw_vcc = get_be16(a2 + 2);
	ddm->raw_bias = get_be16(a2 + 4);
	ddm->raw_tx = get_be16(a2 + 6);
	ddm->raw_rx = get_be16(a2 + 8);
	ddm->status_ctrl = a2[14];

	ddm->temp_c100 = ((s32)(s16)ddm->raw_temp * 100) / 256;
	ddm->vcc_mv = ((u32)ddm->raw_vcc + 5u) / 10u;
	ddm->bias_ua = (u32)ddm->raw_bias * 2u;
	ddm->tx_nw = (u32)ddm->raw_tx * 100u;
	ddm->rx_nw = (u32)ddm->raw_rx * 100u;
	ddm->tx_enabled = !(ddm->status_ctrl & 0x80u) && ddm->raw_tx > 0u;
	ddm->rx_los = (ddm->status_ctrl & 0x02u) != 0u || ddm->raw_rx == 0u;
	return 0;
}

int prx300_lan_status(bool *up, u32 *speed_mbps)
{
	char buf[64];
	int fd;
	ssize_t n;

	if (up)
		*up = false;
	if (speed_mbps)
		*speed_mbps = 0u;

	fd = open("/sys/class/net/eth0_0/operstate", O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return -errno;
	n = read(fd, buf, sizeof buf - 1u);
	close(fd);
	if (n > 0) {
		buf[n] = '\0';
		if (up && (strncmp(buf, "up", 2) == 0 || strncmp(buf, "unknown", 7) == 0))
			*up = true;
	}

	fd = open("/sys/class/net/eth0_0/speed", O_RDONLY | O_CLOEXEC);
	if (fd >= 0) {
		n = read(fd, buf, sizeof buf - 1u);
		close(fd);
		if (n > 0) {
			buf[n] = '\0';
			long sp = strtol(buf, NULL, 10);
			if (sp > 0 && speed_mbps)
				*speed_mbps = (u32)sp;
		}
	}
	if (up && *up && speed_mbps && *speed_mbps == 0u)
		*speed_mbps = 10000u; /* PRX126 10GBASE-R host link */
	return 0;
}

int prx300_typed_ioctl(bool is_optic, u32 req, void *buf, u32 len)
{
	u8 *b = (u8 *)buf;

	if (!buf || !len)
		return -EINVAL;
	memset(buf, 0, len);

	if (is_optic) {
		struct prx300_ddm ddm;
		if (prx300_ddm_read(&ddm) < 0)
			return -EIO;

		switch (req) {
		case 0x4020cf0cu: /* TY_RX (32 B): rx_enable @0, rssi @4, los @16, lol @20 */
			if (len < 24u) return -EINVAL;
			set_be32(b + 0, 1u);
			set_be32(b + 4, (u32)(((u64)ddm.rx_nw * 131072ull + 500000ull) / 1000000ull));
			set_be32(b + 16, ddm.rx_los ? 1u : 0u);
			set_be32(b + 20, ddm.rx_los ? 1u : 0u);
			return 0;
		case 0x4018cf0du: /* TY_TX (24 B): tx_enable @0, bias @4, mod @6, thr @12, slope @14 */
			if (len < 16u) return -EINVAL;
			set_be32(b + 0, ddm.tx_enabled ? 1u : 0u);
			{
				u32 bias_q8 = (u32)(((u64)ddm.bias_ua * 256ull + 500ull) / 1000ull);
				if (bias_q8 > 0xffffu) bias_q8 = 0xffffu;
				set_be16(b + 4, (u16)bias_q8);
				if (ddm.tx_nw > 0u) {
					u32 denom = bias_q8 ? (2u * bias_q8) : 256u;
					if (!bias_q8)
						set_be16(b + 6, 256u);
					u64 slope = ((u64)ddm.tx_nw * 32768ull + (u64)denom * 500ull) / ((u64)denom * 1000ull);
					if (slope > 0xffffu) slope = 0xffffu;
					set_be16(b + 14, (u16)slope);
				}
			}
			return 0;
		case 0x4002cb03u: /* TY_LT (2 B): laser temperature in Kelvin (SFP DDM) */
			if (len < 2u) return -EINVAL;
			{
				s32 k = (ddm.temp_c100 + 27315 + 50) / 100;
				if (k < 0) k = 0;
				set_be16(b + 0, (u16)k);
			}
			return 0;
		case 0x4002cb02u: /* TY_DT (2 B): SoC die temperature in Kelvin (prefer thermal_zone0) */
			if (len < 2u) return -EINVAL;
			{
				s32 temp_c100 = ddm.temp_c100;
				FILE *tf = fopen("/sys/class/thermal/thermal_zone0/temp", "r");
				if (tf) {
					long mc = 0;
					if (fscanf(tf, "%ld", &mc) == 1 && mc > -50000 && mc < 150000)
						temp_c100 = (s32)(mc / 10);
					fclose(tf);
				}
				s32 k = (temp_c100 + 27315 + 50) / 100;
				if (k < 0) k = 0;
				set_be16(b + 0, (u16)k);
			}
			return 0;
		case 0x4004cb0au: /* TY_VCC (4 B): u16 @2 in V * 16384 */
			if (len < 4u) return -EINVAL;
			{
				u32 vq14 = (u32)(((u64)ddm.vcc_mv * 16384ull + 500ull) / 1000ull);
				if (vq14 > 0xffffu) vq14 = 0xffffu;
				set_be16(b + 2, (u16)vq14);
			}
			return 0;
		case 0x405cc90fu: /* otop ext-status (92 B): manage@26, bias@44, rssi@60, pll@72, los@76 */
			if (len < 80u) return -EINVAL;
			b[26] = 1u; /* OMU */
			{
				u32 bias_q8 = (u32)(((u64)ddm.bias_ua * 256ull + 500ull) / 1000ull);
				if (bias_q8 > 0xffffu) bias_q8 = 0xffffu;
				set_be16(b + 44, (u16)bias_q8);
			}
			set_be32(b + 60, (u32)(((u64)ddm.rx_nw * 131072ull + 500000ull) / 1000000ull));
			set_be32(b + 72, 1u);
			set_be32(b + 76, ddm.rx_los ? 1u : 0u);
			return 0;
		default:
			return -ENOTTY;
		}
	}

	switch (req) {
	case 0x400c0604u: { /* TY_PLOAM (12 B): curr @0, prev @4, elapsed_ms @8 */
		u32 cur = 0, prev = 0, el = 0;
		if (len < 12u) return -EINVAL;
		if (prx300_ploam_state_get(&cur, &prev, &el) < 0)
			return -EIO;
		set_be32(b + 0, cur);
		set_be32(b + 4, prev);
		set_be32(b + 8, el);
		return 0;
	}
	case 0x40080802u: /* TY_PSM (8 B): normal active */
		return 0;
	case GPON_FIO_ONU_VERSION_GET: { /* 480 B: 5 x 80-byte strings */
		if (len < 400u) return -EINVAL;
		if (prx300_fw_version_get((char *)(b + 0), 80u) < 0)
			snprintf((char *)(b + 0), 80u, "PRX300 PON FW");
		snprintf((char *)(b + 80), 80u, "pon_mbox (Linux 6.18)");
		snprintf((char *)(b + 160), 80u, "PRX300 rev 1.3");
		snprintf((char *)(b + 240), 80u, "PRX126 SFP+ XGS-PON");
		snprintf((char *)(b + 320), 80u, "pon_eth");
		return 0;
	}
	default:
		return -ENOTTY;
	}
}

/* ---- PRX300 credentials (SN / Registration ID) ---- */

static u8 g_prx300_sn[8] = { 'P', 'O', 'T', 'R', 0x00, 0x00, 0x00, 0x01 };
static u8 g_prx300_reg[36];
static u8 g_prx300_mode = PRX300_PON_MODE_XGSPON;

void prx300_cred_get(u8 sn[8], u8 reg_id[36])
{
	if (sn)
		memcpy(sn, g_prx300_sn, 8u);
	if (reg_id)
		memcpy(reg_id, g_prx300_reg, 36u);
}

int prx300_cred_set(const u8 sn[8], const u8 *reg_id, u32 reg_len, u8 pon_mode)
{
	u8 payload[44];

	if (sn)
		memcpy(g_prx300_sn, sn, 8u);
	if (reg_id && reg_len) {
		u32 copy = reg_len < 36u ? reg_len : 36u;
		memset(g_prx300_reg, 0, sizeof g_prx300_reg);
		memcpy(g_prx300_reg, reg_id, copy);
	}
	if (pon_mode != PRX300_PON_MODE_UNKNOWN)
		g_prx300_mode = pon_mode;

	memset(payload, 0, sizeof payload);
	memcpy(payload, g_prx300_sn, 8u);
	if (g_prx300_mode == PRX300_PON_MODE_GPON) {
		/* PONFW_GPON_CRED_CMD_ID (0x2056, 20 B): SN[0..7], pad[8..9], Password[10..19] */
		memcpy(payload + 10, g_prx300_reg, 10u);
		return prx300_mbox_send(PRX300_GPON_CRED_CMD_ID, PRX300_MBOX_D_WRITE,
					payload, 20u, NULL, 0);
	}
	memcpy(payload + 8, g_prx300_reg, 36u);
	return prx300_mbox_send(PRX300_XGPON_CRED_CMD_ID, PRX300_MBOX_D_WRITE,
				payload, 44u, NULL, 0);
}

/* ---- Compact AES-128-CMAC (RFC 4493) + GPON OMCI CRC-32 for PRX300 OMCI MIC ---- */

static const u8 aes_sbox[256] = {
	0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
	0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
	0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
	0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
	0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
	0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
	0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
	0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
	0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
	0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
	0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
	0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
	0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
	0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
	0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
	0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16
};

static u8 aes_xtime(u8 x) { return (u8)((x << 1) ^ ((x & 0x80u) ? 0x1bu : 0u)); }

static void aes128_encrypt(const u8 key[16], const u8 in[16], u8 out[16])
{
	static const u8 rcon[10] = { 0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36 };
	u8 rk[176], s[16];
	int i, r;

	memcpy(rk, key, 16u);
	for (i = 16; i < 176; i += 4) {
		u8 t[4] = { rk[i - 4], rk[i - 3], rk[i - 2], rk[i - 1] };
		if ((i & 15) == 0) {
			u8 tmp = t[0];
			t[0] = aes_sbox[t[1]] ^ rcon[(i / 16) - 1];
			t[1] = aes_sbox[t[2]];
			t[2] = aes_sbox[t[3]];
			t[3] = aes_sbox[tmp];
		}
		for (int j = 0; j < 4; j++)
			rk[i + j] = rk[i - 16 + j] ^ t[j];
	}

	for (i = 0; i < 16; i++)
		s[i] = in[i] ^ rk[i];

	for (r = 1; r <= 10; r++) {
		u8 t[16];
		for (i = 0; i < 16; i++)
			s[i] = aes_sbox[s[i]];
		/* ShiftRows */
		t[0]=s[0];  t[1]=s[5];  t[2]=s[10]; t[3]=s[15];
		t[4]=s[4];  t[5]=s[9];  t[6]=s[14]; t[7]=s[3];
		t[8]=s[8];  t[9]=s[13]; t[10]=s[2]; t[11]=s[7];
		t[12]=s[12];t[13]=s[1]; t[14]=s[6]; t[15]=s[11];
		if (r < 10) {
			for (i = 0; i < 16; i += 4) {
				u8 a = t[i], b = t[i+1], c = t[i+2], d = t[i+3];
				u8 e = a ^ b ^ c ^ d;
				s[i]   = a ^ e ^ aes_xtime(a ^ b);
				s[i+1] = b ^ e ^ aes_xtime(b ^ c);
				s[i+2] = c ^ e ^ aes_xtime(c ^ d);
				s[i+3] = d ^ e ^ aes_xtime(d ^ a);
			}
		} else {
			memcpy(s, t, 16u);
		}
		for (i = 0; i < 16; i++)
			s[i] ^= rk[r * 16 + i];
	}
	memcpy(out, s, 16u);
}

static void cmac_subkey(const u8 in[16], u8 out[16])
{
	u8 carry = 0;
	for (int i = 15; i >= 0; i--) {
		out[i] = (u8)((in[i] << 1) | carry);
		carry = (in[i] & 0x80u) ? 1u : 0u;
	}
	if (in[0] & 0x80u)
		out[15] ^= 0x87u;
}

static void prx300_omci_cmac_mic(const u8 key[16], u8 dir, const u8 *msg, u32 len, u8 mic[4])
{
	u8 zero[16] = { 0 }, l[16], k1[16], k2[16], x[16] = { 0 }, blk[16];
	u32 total = 1u + len;
	u32 nblk = (total + 15u) / 16u;
	bool complete = (total % 16u) == 0u;

	aes128_encrypt(key, zero, l);
	cmac_subkey(l, k1);
	cmac_subkey(k1, k2);

	for (u32 b = 0; b < nblk; b++) {
		u32 off = b * 16u;
		memset(blk, 0, 16u);
		for (u32 i = 0; i < 16u; i++) {
			u32 pos = off + i;
			if (pos < total)
				blk[i] = (pos == 0u) ? dir : msg[pos - 1u];
			else if (pos == total)
				blk[i] = 0x80u;
		}
		if (b + 1u == nblk) {
			const u8 *sk = complete ? k1 : k2;
			for (u32 i = 0; i < 16u; i++)
				blk[i] ^= sk[i];
		}
		for (u32 i = 0; i < 16u; i++)
			x[i] ^= blk[i];
		aes128_encrypt(key, x, x);
	}
	memcpy(mic, x, 4u);
}

static void prx300_omci_crc32(const u8 *msg, u32 len, u8 out[4])
{
	u32 crc = 0xffffffffu;
	for (u32 i = 0; i < len; i++) {
		crc ^= (u32)msg[i] << 24;
		for (int b = 0; b < 8; b++)
			crc = (crc & 0x80000000u) ? ((crc << 1) ^ 0x04c11db7u) : (crc << 1);
	}
	crc ^= 0xffffffffu;
	set_be32(out, crc);
}

/* ---- PRX300 pon_eth RTNL netdev helpers (tcont / gem / bridge) ---- */

static int if_set_flags(const char *ifname, unsigned int add_flags)
{
	struct ifreq ifr;
	int fd, rc = 0;

	fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -errno;
	memset(&ifr, 0, sizeof ifr);
	snprintf(ifr.ifr_name, sizeof ifr.ifr_name, "%s", ifname);
	if (ioctl(fd, SIOCGIFFLAGS, &ifr) < 0) {
		rc = -errno;
	} else {
		ifr.ifr_flags |= (short)add_flags;
		if (ioctl(fd, SIOCSIFFLAGS, &ifr) < 0)
			rc = -errno;
	}
	close(fd);
	return rc;
}

static int if_set_up(const char *ifname)
{
	return if_set_flags(ifname, IFF_UP);
}

static int if_set_mtu(const char *ifname, int mtu)
{
	struct ifreq ifr;
	int fd, rc = 0;

	fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -errno;
	memset(&ifr, 0, sizeof ifr);
	snprintf(ifr.ifr_name, sizeof ifr.ifr_name, "%s", ifname);
	ifr.ifr_mtu = mtu;
	if (ioctl(fd, SIOCSIFMTU, &ifr) < 0)
		rc = -errno;
	close(fd);
	return rc;
}

static int if_set_mac(const char *ifname, const u8 mac[6])
{
	struct ifreq ifr;
	int fd, rc = 0;

	fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -errno;
	memset(&ifr, 0, sizeof ifr);
	snprintf(ifr.ifr_name, sizeof ifr.ifr_name, "%s", ifname);
	ifr.ifr_hwaddr.sa_family = ARPHRD_ETHER;
	memcpy(ifr.ifr_hwaddr.sa_data, mac, 6u);
	if (ioctl(fd, SIOCSIFHWADDR, &ifr) < 0)
		rc = -errno;
	close(fd);
	return rc;
}

static u8 *rta_append(u8 *p, u16 type, const void *val, u16 len)
{
	struct rtattr rta;
	u16 total = (u16)RTA_ALIGN(RTA_LENGTH(len));

	rta.rta_len = (u16)RTA_LENGTH(len);
	rta.rta_type = type;
	memcpy(p, &rta, sizeof rta);
	if (len && val)
		memcpy(p + sizeof rta, val, len);
	if (total > RTA_LENGTH(len))
		memset(p + RTA_LENGTH(len), 0, (size_t)(total - RTA_LENGTH(len)));
	return p + total;
}

static int rtnl_send_ack(const void *msg, u32 len)
{
	u8 buf[512];
	struct sockaddr_nl sa;
	struct nlmsghdr *nlh = (struct nlmsghdr *)buf;
	int fd, rc = 0;

	fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE);
	if (fd < 0)
		return -errno;
	memset(&sa, 0, sizeof sa);
	sa.nl_family = AF_NETLINK;
	if (bind(fd, (struct sockaddr *)&sa, sizeof sa) < 0) {
		rc = -errno;
		close(fd);
		return rc;
	}
	if (send(fd, msg, len, 0) < 0) {
		rc = -errno;
	} else {
		ssize_t n = recv(fd, buf, sizeof buf, 0);
		if (n >= (ssize_t)(NLMSG_HDRLEN + sizeof(struct nlmsgerr)) &&
		    nlh->nlmsg_type == NLMSG_ERROR) {
			struct nlmsgerr *err = (struct nlmsgerr *)(buf + NLMSG_HDRLEN);
			rc = err->error;
		}
	}
	close(fd);
	return rc;
}

static int if_set_master(const char *ifname, const char *master_name)
{
	u8 buf[256];
	struct nlmsghdr *nlh = (struct nlmsghdr *)buf;
	struct ifinfomsg *ifi = (struct ifinfomsg *)(buf + NLMSG_HDRLEN);
	u32 ifidx = if_nametoindex(ifname);
	u32 master_idx = master_name ? if_nametoindex(master_name) : 0u;
	u8 *p;

	if (ifidx == 0u || (master_name && master_idx == 0u))
		return -ENODEV;

	memset(buf, 0, sizeof buf);
	nlh->nlmsg_type = RTM_SETLINK;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	ifi->ifi_family = AF_UNSPEC;
	ifi->ifi_index = (int)ifidx;

	p = buf + NLMSG_HDRLEN + NLMSG_ALIGN(sizeof(*ifi));
	p = rta_append(p, IFLA_MASTER, &master_idx, 4u);
	nlh->nlmsg_len = (u32)(p - buf);
	return rtnl_send_ack(buf, nlh->nlmsg_len);
}

static int prx300_bridge_ensure(const char *brname)
{
	u8 buf[256];
	struct nlmsghdr *nlh = (struct nlmsghdr *)buf;
	struct ifinfomsg *ifi = (struct ifinfomsg *)(buf + NLMSG_HDRLEN);
	u8 *p, *linkinfo_start;
	int rc;

	if (if_nametoindex(brname) != 0)
		return if_set_up(brname);

	memset(buf, 0, sizeof buf);
	nlh->nlmsg_type = RTM_NEWLINK;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_CREATE | NLM_F_EXCL | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	ifi->ifi_family = AF_UNSPEC;

	p = buf + NLMSG_HDRLEN + NLMSG_ALIGN(sizeof(*ifi));
	p = rta_append(p, IFLA_IFNAME, brname, (u16)(strlen(brname) + 1u));
	linkinfo_start = p;
	p = rta_append(p, IFLA_LINKINFO, NULL, 0);
	p = rta_append(p, IFLA_INFO_KIND, "bridge", 7u);
	{
		struct rtattr hdr;
		u16 len = (u16)(p - linkinfo_start);
		memcpy(&hdr, linkinfo_start, sizeof hdr);
		hdr.rta_len = len;
		memcpy(linkinfo_start, &hdr, sizeof hdr);
	}
	nlh->nlmsg_len = (u32)(p - buf);

	rc = rtnl_send_ack(buf, nlh->nlmsg_len);
	if (rc == 0 || rc == -EEXIST)
		return if_set_up(brname);
	return rc;
}

static void prx300_gem_attach_dataplane(const char *gem_ifname)
{
	/* If eth0_0 is NOT in br-lan (i.e. management is on eth0_0_1_lct),
	 * use a dedicated data-plane bridge sw1 (eth0_0 + gem*).
	 * Otherwise (legacy config where eth0_0 is in br-lan), attach to br-lan. */
	if (access("/sys/class/net/br-lan/brif/eth0_0", F_OK) == 0) {
		(void)if_set_master(gem_ifname, "br-lan");
		return;
	}
	if (prx300_bridge_ensure("sw1") == 0) {
		(void)if_set_up("eth0_0");
		(void)if_set_master("eth0_0", "sw1");
		(void)if_set_master(gem_ifname, "sw1");
	}
}

static int prx300_tcont_netdev_add(const char *ifname, u16 tcont_idx, u16 alloc_id)
{
	u8 buf[512];
	struct nlmsghdr *nlh = (struct nlmsghdr *)buf;
	struct ifinfomsg *ifi = (struct ifinfomsg *)(buf + NLMSG_HDRLEN);
	u8 *p, *linkinfo_start, *infodata_start;
	u32 link_idx;
	int rc;

	if (!ifname || !ifname[0])
		return -EINVAL;
	if (if_nametoindex(ifname) != 0)
		return 0;

	link_idx = if_nametoindex("pon0");
	if (link_idx == 0)
		return -ENODEV;

	memset(buf, 0, sizeof buf);
	nlh->nlmsg_type = RTM_NEWLINK;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_CREATE | NLM_F_EXCL | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	ifi->ifi_family = AF_UNSPEC;

	p = buf + NLMSG_HDRLEN + NLMSG_ALIGN(sizeof(*ifi));
	p = rta_append(p, IFLA_IFNAME, ifname, (u16)(strlen(ifname) + 1u));
	p = rta_append(p, IFLA_LINK, &link_idx, 4u);

	linkinfo_start = p;
	p = rta_append(p, IFLA_LINKINFO, NULL, 0);
	p = rta_append(p, IFLA_INFO_KIND, "tcont", 6u);
	infodata_start = p;
	p = rta_append(p, IFLA_INFO_DATA, NULL, 0);
	p = rta_append(p, 1u /* IFLA_PON_TCONT_IDX */, &tcont_idx, 2u);
	p = rta_append(p, 2u /* IFLA_PON_TCONT_ID */, &alloc_id, 2u);
	{
		struct rtattr hdr;
		u16 len = (u16)(p - infodata_start);
		memcpy(&hdr, infodata_start, sizeof hdr);
		hdr.rta_len = len;
		memcpy(infodata_start, &hdr, sizeof hdr);
		len = (u16)(p - linkinfo_start);
		memcpy(&hdr, linkinfo_start, sizeof hdr);
		hdr.rta_len = len;
		memcpy(linkinfo_start, &hdr, sizeof hdr);
	}
	nlh->nlmsg_len = (u32)(p - buf);

	rc = rtnl_send_ack(buf, nlh->nlmsg_len);
	return (rc == 0 || rc == -EEXIST) ? 0 : rc;
}

static int prx300_gem_netdev_add_ext(const char *ifname, u8 gem_idx, u16 gem_id,
				     u32 tcont_ifidx, u8 dir, u8 enc, u8 traffic_type, u8 mc)
{
	u8 buf[512];
	struct nlmsghdr *nlh = (struct nlmsghdr *)buf;
	struct ifinfomsg *ifi = (struct ifinfomsg *)(buf + NLMSG_HDRLEN);
	u8 *p, *linkinfo_start, *infodata_start;
	u32 link_idx;
	u16 max_sz = mc ? 4095u : 2048u;
	int rc;

	if (!ifname || !ifname[0])
		return -EINVAL;
	if (if_nametoindex(ifname) != 0)
		return if_set_up(ifname);

	link_idx = if_nametoindex("pon0");
	if (link_idx == 0)
		return -ENODEV;
	(void)if_set_up("pon0");

	memset(buf, 0, sizeof buf);
	nlh->nlmsg_type = RTM_NEWLINK;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_CREATE | NLM_F_EXCL | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	ifi->ifi_family = AF_UNSPEC;

	p = buf + NLMSG_HDRLEN + NLMSG_ALIGN(sizeof(*ifi));
	p = rta_append(p, IFLA_IFNAME, ifname, (u16)(strlen(ifname) + 1u));
	p = rta_append(p, IFLA_LINK, &link_idx, 4u);

	linkinfo_start = p;
	p = rta_append(p, IFLA_LINKINFO, NULL, 0);
	p = rta_append(p, IFLA_INFO_KIND, "gem", 4u);
	infodata_start = p;
	p = rta_append(p, IFLA_INFO_DATA, NULL, 0);
	p = rta_append(p, 1u /* IFLA_PON_GEM_IDX */, &gem_idx, 1u);
	p = rta_append(p, 2u /* IFLA_PON_GEM_ID */, &gem_id, 2u);
	if (tcont_ifidx)
		p = rta_append(p, 3u /* IFLA_PON_GEM_TCONT */, &tcont_ifidx, 4u);
	p = rta_append(p, 4u /* IFLA_PON_GEM_DIR */, &dir, 1u);
	p = rta_append(p, 5u /* IFLA_PON_GEM_ENC */, &enc, 1u);
	p = rta_append(p, 6u /* IFLA_PON_GEM_TRAFFIC_TYPE */, &traffic_type, 1u);
	p = rta_append(p, 7u /* IFLA_PON_GEM_MAX_SIZE */, &max_sz, 2u);
	p = rta_append(p, 8u /* IFLA_PON_GEM_MC */, &mc, 1u);
	{
		struct rtattr hdr;
		u16 len = (u16)(p - infodata_start);
		memcpy(&hdr, infodata_start, sizeof hdr);
		hdr.rta_len = len;
		memcpy(infodata_start, &hdr, sizeof hdr);
		len = (u16)(p - linkinfo_start);
		memcpy(&hdr, linkinfo_start, sizeof hdr);
		hdr.rta_len = len;
		memcpy(linkinfo_start, &hdr, sizeof hdr);
	}
	nlh->nlmsg_len = (u32)(p - buf);

	rc = rtnl_send_ack(buf, nlh->nlmsg_len);
	if (rc == 0 || rc == -EEXIST)
		return if_set_up(ifname);
	return rc;
}

int prx300_gem_netdev_add(const char *ifname, u8 gem_idx, u16 gem_id)
{
	return prx300_gem_netdev_add_ext(ifname, gem_idx, gem_id, 0u, 3u, 0u,
					 gem_idx == 0u ? 1u : 0u, 0u);
}

int prx300_gem_netdev_del(const char *ifname)
{
	u8 buf[256];
	struct nlmsghdr *nlh = (struct nlmsghdr *)buf;
	struct ifinfomsg *ifi = (struct ifinfomsg *)(buf + NLMSG_HDRLEN);
	u32 ifidx;

	if (!ifname || !ifname[0])
		return -EINVAL;
	ifidx = if_nametoindex(ifname);
	if (ifidx == 0)
		return 0;

	memset(buf, 0, sizeof buf);
	nlh->nlmsg_type = RTM_DELLINK;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	ifi->ifi_family = AF_UNSPEC;
	ifi->ifi_index = (int)ifidx;
	nlh->nlmsg_len = (u32)(NLMSG_HDRLEN + NLMSG_ALIGN(sizeof(*ifi)));
	return rtnl_send_ack(buf, nlh->nlmsg_len);
}

/* ---- PRX300 PON IP startup initialization & AF_PACKET 0x88b7 OMCI transport ---- */

static const u8 PRX300_OMCI_MAC_ONU[6] = { 0x02, 0x50, 0xf1, 0x00, 0x00, 0x01 };
static const u8 PRX300_OMCI_MAC_PON[6] = { 0x02, 0x50, 0xf1, 0x00, 0x00, 0x02 };
static const u8 PRX300_OMCI_PROTO[5]   = { 0x00, 0x19, 0xa7, 0x00, 0x02 };

static u8 g_omci_ik[16];
static bool g_omci_ik_valid = false;
static unsigned int g_omci_ifidx = 0u;

static u8 prx300_read_uci_pon_mode(void)
{
	FILE *f = fopen("/etc/config/gpon", "r");
	char line[256];
	u8 mode = PRX300_PON_MODE_XGSPON;

	if (!f)
		return mode;
	while (fgets(line, sizeof line, f)) {
		if (strstr(line, "pon_mode")) {
			if (strstr(line, "xgspon"))
				mode = PRX300_PON_MODE_XGSPON;
			else if (strstr(line, "xgpon"))
				mode = PRX300_PON_MODE_XGPON;
			else if (strstr(line, "gpon"))
				mode = PRX300_PON_MODE_GPON;
			break;
		}
	}
	fclose(f);
	return mode;
}

static u8 prx300_read_kernel_pon_mode(void)
{
	FILE *f = fopen("/sys/kernel/debug/pon_mbox/status", "r");
	char line[128];
	u8 mode = PRX300_PON_MODE_UNKNOWN;

	if (!f)
		return mode;
	while (fgets(line, sizeof line, f)) {
		unsigned int m = 0;
		if (sscanf(line, "mode: %u", &m) == 1) {
			mode = (u8)m;
			break;
		}
	}
	fclose(f);
	return mode;
}

static void prx300_pon_init(void)
{
	u8 want_mode = prx300_read_uci_pon_mode();
	u8 cur_mode = prx300_read_kernel_pon_mode();
	u32 clk_ps = (want_mode == PRX300_PON_MODE_GPON) ? 6430u : 3215u;
	u8 cfg[24];
	int n;

	g_prx300_mode = want_mode;
	if (cur_mode != PRX300_PON_MODE_UNKNOWN && cur_mode != want_mode) {
		if (prx300_mbox_reset(want_mode) == 0) {
			char ver[64];
			for (int i = 0; i < 30; i++) {
				usleep(100000);
				if (prx300_fw_version_get(ver, sizeof ver) == 0)
					break;
			}
		}
	}

	/* 1. PONFW_OPTIC_CFG_CMD_ID (0x000a, 24 B): apply PRX126 optical transceiver timing & TX enable */
	memset(cfg, 0, sizeof cfg);
	n = prx300_mbox_send(PRX300_OPTIC_CFG_CMD_ID, PRX300_MBOX_D_READ, NULL, 0, cfg, sizeof cfg);
	if (n == 24) {
		u32 serdes_hold = 3288945u / clk_ps;
		u32 bias_hold = 202545u / clk_ps;
		if (serdes_hold > 0x3ffu) serdes_hold = 0x3ffu;
		if (bias_hold > 0xffffu) bias_hold = 0xffffu;

		set_be32(cfg + 0, 0u);                                    /* laser setup/hold = 0 */
		set_be32(cfg + 4, serdes_hold & 0x3ffu);                  /* serdes hold = 3288945 ps */
		cfg[8] = (u8)((cfg[8] & 0x3fu) | (2u << 6));              /* rogue_auto_en = 2 */
		set_be32(cfg + 12, bias_hold & 0xffffu);                  /* bias hold = 202545 ps */
		set_be32(cfg + 16, 0x0000ffffu);                          /* burst_idle_pattern = 0xFFFF */
		cfg[22] &= (u8)~((1u << 5) | (1u << 2));                  /* opt_tx_sd_pol=0, sd_polarity=0 */
		cfg[23] = (u8)((cfg[23] & 0x82u) | (3u << 5));            /* tx_en_mode=3, tx_pup_mode=0, pse_en=0, burst_en=0 */
		(void)prx300_mbox_send(PRX300_OPTIC_CFG_CMD_ID, PRX300_MBOX_D_WRITE,
				       cfg, sizeof cfg, NULL, 0);
	}

	/* 2. PONFW_OMCI_CFG_CMD_ID (0x204b, 24 B): configure 0x88b7 Ethernet OMCI framing */
	memset(cfg, 0, sizeof cfg);
	set_be16(cfg + 0, 0x88b7u);
	cfg[3] = PRX300_OMCI_PROTO[0];
	memcpy(cfg + 4, PRX300_OMCI_PROTO + 1, 4u);
	memcpy(cfg + 10, PRX300_OMCI_MAC_PON, 6u); /* mac_sa (PON IP -> CPU) */
	memcpy(cfg + 18, PRX300_OMCI_MAC_ONU, 6u); /* mac_da (PON IP -> CPU) */
	(void)prx300_mbox_send(PRX300_OMCI_CFG_CMD_ID, PRX300_MBOX_D_WRITE,
			       cfg, sizeof cfg, NULL, 0);

	/* 3. Create tcont-omci (idx=0) and gem-omci (idx=0, MTU 2030, MAC 02:50:f1:00:00:01, PROMISC, UP) */
	(void)prx300_tcont_netdev_add("tcont-omci", 0u, 0u);
	(void)prx300_gem_netdev_add_ext("gem-omci", 0u, 0u, if_nametoindex("tcont-omci"),
					3u, 0u, 1u, 0u);
	{
		/* Linux requires interface DOWN before SIOCSIFHWADDR */
		struct ifreq ifr;
		int sfd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
		if (sfd >= 0) {
			memset(&ifr, 0, sizeof ifr);
			snprintf(ifr.ifr_name, sizeof ifr.ifr_name, "gem-omci");
			if (ioctl(sfd, SIOCGIFFLAGS, &ifr) == 0 && (ifr.ifr_flags & IFF_UP)) {
				ifr.ifr_flags &= (short)~IFF_UP;
				(void)ioctl(sfd, SIOCSIFFLAGS, &ifr);
			}
			close(sfd);
		}
	}
	(void)if_set_mac("gem-omci", PRX300_OMCI_MAC_ONU);
	(void)if_set_mtu("gem-omci", 2030);
	(void)if_set_flags("gem-omci", IFF_UP | IFF_PROMISC);
}

static bool prx300_omci_ik_refresh(void)
{
	u8 rep[24];
	int n;

	memset(rep, 0, sizeof rep);
	n = prx300_mbox_send(PRX300_OMCI_IK_CMD_ID, PRX300_MBOX_D_READ, NULL, 0, rep, sizeof rep);
	if (n >= 16) {
		memcpy(g_omci_ik, rep, 16u);
		g_omci_ik_valid = true;
		return true;
	}
	return false;
}

int prx300_omci_sock_open(bool *is_packet_sock)
{
	struct sockaddr_ll sll;
	unsigned int ifidx;
	int fd;

	if (is_packet_sock)
		*is_packet_sock = false;

	prx300_pon_init();
	ifidx = if_nametoindex("gem-omci");
	if (ifidx != 0) {
		fd = socket(AF_PACKET, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC,
			    htons(0x88b7u));
		if (fd >= 0) {
			memset(&sll, 0, sizeof sll);
			sll.sll_family = AF_PACKET;
			sll.sll_protocol = htons(0x88b7u);
			sll.sll_ifindex = (int)ifidx;
			if (bind(fd, (struct sockaddr *)&sll, sizeof sll) == 0) {
				g_omci_ifidx = ifidx;
				if (is_packet_sock)
					*is_packet_sock = true;
				return fd;
			}
			close(fd);
		}
	}

	/* Fallback sentinel fd so omcid's poll() loop sleeps cleanly */
	return eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
}

int prx300_omci_send(int fd, bool is_packet_sock, const u8 *msg, u32 len)
{
	u8 ethhdr[14];
	u8 omci_hdr[7];
	u8 mic[4] = { 0 };
	struct sockaddr_ll sll;
	struct iovec iov[4];
	struct msghdr mh;
	ssize_t n;

	if (fd < 0 || !msg || !len)
		return -EINVAL;
	if (!is_packet_sock)
		return 0;

	/* 14B Ethernet header: DA=PON IP, SA=gem-omci, EtherType=0x88b7 */
	memcpy(ethhdr + 0, PRX300_OMCI_MAC_PON, 6u);
	memcpy(ethhdr + 6, PRX300_OMCI_MAC_ONU, 6u);
	set_be16(ethhdr + 12, 0x88b7u);

	/* 7B IEEE OUI + length (includes 4B MIC/CRC32) */
	memcpy(omci_hdr, PRX300_OMCI_PROTO, 5u);
	set_be16(omci_hdr + 5, (u16)(len + 4u));

	/* 4B trailing MIC (XGPON/XGSPON: AES-128-CMAC with dir=0x02; GPON: CRC-32) */
	if (g_prx300_mode == PRX300_PON_MODE_GPON) {
		prx300_omci_crc32(msg, len, mic);
	} else {
		if (!g_omci_ik_valid)
			(void)prx300_omci_ik_refresh();
		if (g_omci_ik_valid)
			prx300_omci_cmac_mic(g_omci_ik, 0x02u, msg, len, mic);
	}

	memset(&sll, 0, sizeof sll);
	sll.sll_family = AF_PACKET;
	sll.sll_protocol = htons(0x88b7u);
	sll.sll_ifindex = (int)g_omci_ifidx;
	sll.sll_halen = 6u;
	memcpy(sll.sll_addr, PRX300_OMCI_MAC_PON, 6u);

	iov[0].iov_base = ethhdr;
	iov[0].iov_len = sizeof ethhdr;
	iov[1].iov_base = omci_hdr;
	iov[1].iov_len = sizeof omci_hdr;
	iov[2].iov_base = (void *)msg;
	iov[2].iov_len = len;
	iov[3].iov_base = mic;
	iov[3].iov_len = sizeof mic;

	memset(&mh, 0, sizeof mh);
	mh.msg_name = &sll;
	mh.msg_namelen = sizeof sll;
	mh.msg_iov = iov;
	mh.msg_iovlen = 4u;

	n = sendmsg(fd, &mh, MSG_DONTWAIT);
	return n < 0 ? -errno : 0;
}

int prx300_omci_recv(int fd, bool is_packet_sock, u8 *out, u32 cap, u32 *out_len)
{
	u8 ethhdr[14];
	u8 omci_hdr[7];
	struct iovec iov[3];
	struct msghdr mh;
	ssize_t n;
	u32 payload_len;

	if (out_len)
		*out_len = 0u;
	if (fd < 0 || !is_packet_sock)
		return 0;

	iov[0].iov_base = ethhdr;
	iov[0].iov_len = sizeof ethhdr;
	iov[1].iov_base = omci_hdr;
	iov[1].iov_len = sizeof omci_hdr;
	iov[2].iov_base = out;
	iov[2].iov_len = cap;

	memset(&mh, 0, sizeof mh);
	mh.msg_iov = iov;
	mh.msg_iovlen = 3u;

	n = recvmsg(fd, &mh, MSG_DONTWAIT);
	if (n < 0)
		return (errno == EAGAIN || errno == EWOULDBLOCK) ? 0 : -errno;
	if (n < (ssize_t)(14 + 7 + 14))
		return 0;
	if (get_be16(ethhdr + 12) != 0x88b7u)
		return 0;
	if (memcmp(omci_hdr, PRX300_OMCI_PROTO, 5u) != 0)
		return 0;

	/* Refresh OMCI_IK once we start receiving OMCI frames (implies O5) */
	if (g_prx300_mode != PRX300_PON_MODE_GPON && !g_omci_ik_valid)
		(void)prx300_omci_ik_refresh();

	payload_len = (u32)(n - 21);
	{
		u16 hdr_len = get_be16(omci_hdr + 5);
		if (hdr_len >= 14u && (u32)hdr_len <= payload_len)
			payload_len = hdr_len;
	}
	/* Strip trailing 4-byte MIC/CRC32 before handing bare OMCI frame to omcid */
	if (payload_len > 4u)
		payload_len -= 4u;
	if (payload_len > cap)
		payload_len = cap;
	if (out_len)
		*out_len = payload_len;
	return 1;
}

/* ---- PRX300 T-CONT & GEM state table for omcid dataplane translation ---- */

struct prx300_tcont_ent {
	bool used;
	u32 alloc_id;
	u32 reg_ep;
	u32 pre_ep;
	char ifname[16];
};

struct prx300_gem_ent {
	bool used;
	u32 gem_id;
	u32 is_omci;
	u32 is_mc;
	u32 dir;
	u32 enable;
	u32 enc;
	char ifname[16];
};

static struct prx300_tcont_ent g_tconts[32];
static struct prx300_gem_ent g_gems[256];

static int prx300_gem_find_by_id(u32 gem_id)
{
	for (int i = 1; i < 256; i++) {
		if (g_gems[i].used && g_gems[i].gem_id == gem_id)
			return i;
	}
	return -1;
}

static int prx300_gem_alloc_slot(u32 gem_id)
{
	int existing = prx300_gem_find_by_id(gem_id);
	if (existing > 0)
		return existing;
	for (int i = 1; i < 256; i++) {
		if (!g_gems[i].used)
			return i;
	}
	return -1;
}

static u32 prx300_first_active_tcont_ifidx(void)
{
	for (int i = 0; i < 32; i++) {
		if (g_tconts[i].used && g_tconts[i].alloc_id > 0u && g_tconts[i].ifname[0]) {
			u32 idx = if_nametoindex(g_tconts[i].ifname);
			if (idx != 0u)
				return idx;
		}
	}
	return 0u;
}

/* ---- PRX300 omcid Falcon-ioctl translator ---- */

int prx300_omcid_ioctl(bool is_optic, u32 cmd, void *data, u32 size)
{
	u8 *b = (u8 *)data;
	int rc;

	/* First try the shared typed getters (DDM RX/TX/LT/DT/VCC, PLOAM, PSM, VERSION) */
	rc = prx300_typed_ioctl(is_optic, cmd, data, size);
	if (rc != -ENOTTY)
		return rc;

	if (is_optic)
		return 0;

	switch (cmd) {
	case 0x400c0111u: /* OMCID_IOC_ONU_PORTMAP_GET (12 B): cnt_lport @0, map[11] @1 */
		if (b && size >= 2u) {
			memset(b, 0, size);
			b[0] = 1u; /* 1 physical LAN UNI port (eth0_0 10GBASE-R) */
			b[1] = 0u;
		}
		return 0;
	case 0x401c0461u: /* OMCID_IOC_GPE_CAPABILITY_GET (28 B) */
		if (b && size >= 28u) {
			memset(b, 0, size);
			set_be32(b + 0, 256u);  /* max_gem_port */
			set_be32(b + 4, 32u);   /* max_tcont */
			set_be32(b + 8, 1u);    /* max_eth_uni */
			set_be32(b + 12, 0u);
			set_be32(b + 16, 88u);  /* max_queue */
			set_be32(b + 20, 2594u);
			set_be32(b + 24, 4u);
		}
		return 0;
	case 0x40080314u: /* OMCID_IOC_GTC_SERIAL_NUMBER_GET (8 B) */
		if (b && size >= 8u)
			prx300_cred_get(b, NULL);
		return 0;
	case 0x80080313u: /* FIO_GTC_SERIAL_NUMBER_SET (8 B) */
		if (b && size >= 8u)
			(void)prx300_cred_set(b, NULL, 0u, PRX300_PON_MODE_UNKNOWN);
		return 0;
	case 0x800a0315u: /* FIO_GTC_PASSWORD_SET (10 B) */
	case 0x80240315u: /* FIO_GTC_PASSWORD_SET (36 B) */
		if (b && size >= 10u)
			(void)prx300_cred_set(NULL, b, size, PRX300_PON_MODE_UNKNOWN);
		return 0;
	case 0x402c0304u: { /* OMCID_IOC_GTC_STATUS_GET (44 B) */
		u32 cur = 1u;
		if (b && size >= 4u) {
			memset(b, 0, size);
			(void)prx300_ploam_state_get(&cur, NULL, NULL);
			set_be32(b + 0, cur);
		}
		return 0;
	}
	case 0xc0340704u: /* OMCID_IOC_LAN_PORT_CFG_GET (52 B) */
	case 0xc010070au: { /* FIO_LAN_PORT_STATUS_GET (16 B) */
		bool up = false;
		u32 sp = 0u;
		(void)prx300_lan_status(&up, &sp);
		if (b && size >= 16u) {
			memset(b, 0, size);
			set_be32(b + 4, 1u);
			set_be32(b + 8, up ? 1u : 0u);
			set_be32(b + 12, sp);
		}
		return 0;
	}
	case 0x8008041bu: { /* OMCID_IOC_GPE_TCONT_CREATE (8 B): tcont_idx @0, alloc_id @4 */
		if (b && size >= 8u) {
			u32 idx = get_be32(b + 0);
			u32 aid = get_be32(b + 4);
			if (idx < 32u) {
				g_tconts[idx].used = true;
				g_tconts[idx].alloc_id = aid;
				snprintf(g_tconts[idx].ifname, sizeof g_tconts[idx].ifname,
					 "tcont%u", idx);
				if (aid > 0u && aid < 0xffffu)
					(void)prx300_tcont_netdev_add(g_tconts[idx].ifname,
								      (u16)(idx + 1u), (u16)aid);
			}
		}
		return 0;
	}
	case 0x8010041cu: { /* OMCID_IOC_GPE_TCONT_SET (16 B): idx @0, alloc_id @4, reg_ep @8, pre_ep @12 */
		if (b && size >= 16u) {
			u32 idx = get_be32(b + 0);
			u32 aid = get_be32(b + 4);
			if (idx < 32u) {
				bool changed = g_tconts[idx].used && g_tconts[idx].alloc_id != aid;
				g_tconts[idx].used = true;
				g_tconts[idx].alloc_id = aid;
				g_tconts[idx].reg_ep = get_be32(b + 8);
				g_tconts[idx].pre_ep = get_be32(b + 12);
				snprintf(g_tconts[idx].ifname, sizeof g_tconts[idx].ifname,
					 "tcont%u", idx);
				if (changed)
					(void)prx300_gem_netdev_del(g_tconts[idx].ifname);
				if (aid > 0u && aid < 0xffffu)
					(void)prx300_tcont_netdev_add(g_tconts[idx].ifname,
								      (u16)(idx + 1u), (u16)aid);
			}
		}
		return 0;
	}
	case 0xc010041du: { /* OMCID_IOC_GPE_TCONT_GET (16 B): idx @0 */
		if (b && size >= 16u) {
			u32 idx = get_be32(b + 0);
			if (idx < 32u && g_tconts[idx].used) {
				set_be32(b + 4, g_tconts[idx].alloc_id);
				set_be32(b + 8, g_tconts[idx].reg_ep);
				set_be32(b + 12, g_tconts[idx].pre_ep);
				return 0;
			}
		}
		return -ENOENT;
	}
	case 0x8004041eu: { /* OMCID_IOC_GPE_TCONT_DELETE (4 B): idx @0 */
		if (b && size >= 4u) {
			u32 idx = get_be32(b + 0);
			if (idx < 32u && g_tconts[idx].used) {
				(void)prx300_gem_netdev_del(g_tconts[idx].ifname);
				memset(&g_tconts[idx], 0, sizeof g_tconts[idx]);
			}
		}
		return 0;
	}
	case 0xc01c0404u: /* OMCID_IOC_GPE_GEM_PORT_ADD (28 B): gem_id @0, gem_idx @4, is_omci @8, is_mc @12, dir @16, en @20, enc @24 */
	case 0x801c045cu: { /* OMCID_IOC_GPE_GEM_PORT_SET (28 B) */
		if (b && size >= 28u) {
			u32 gid = get_be32(b + 0);
			u32 is_omci = get_be32(b + 8);
			u32 is_mc = get_be32(b + 12);
			u32 dir = get_be32(b + 16);
			u32 en = get_be32(b + 20);
			u32 enc = get_be32(b + 24);
			if (is_omci || gid == 0u) {
				set_be32(b + 4, 0u);
				return 0;
			}
			int slot = prx300_gem_alloc_slot(gid);
			if (slot > 0) {
				struct prx300_gem_ent *g = &g_gems[slot];
				g->used = true;
				g->gem_id = gid;
				g->is_omci = is_omci;
				g->is_mc = is_mc;
				g->dir = dir ? dir : 3u;
				g->enable = en;
				g->enc = enc;
				snprintf(g->ifname, sizeof g->ifname, "gem%u", gid);
				set_be32(b + 4, (u32)slot);
				(void)prx300_gem_netdev_add_ext(
					g->ifname, (u8)slot, (u16)gid,
					is_mc ? 0u : prx300_first_active_tcont_ifidx(),
					(u8)(is_mc ? 2u : g->dir),
					(u8)(enc ? 1u : 0u), 0u, (u8)(is_mc ? 1u : 0u));
				/* Attach data GEM to sw1 (or legacy br-lan) for 10G SFP+ bridging */
				prx300_gem_attach_dataplane(g->ifname);
			}
		}
		return 0;
	}
	case 0xc01c0406u: { /* OMCID_IOC_GPE_GEM_PORT_GET (28 B): gem_id @0 */
		if (b && size >= 28u) {
			u32 gid = get_be32(b + 0);
			int slot = prx300_gem_find_by_id(gid);
			if (slot > 0) {
				struct prx300_gem_ent *g = &g_gems[slot];
				set_be32(b + 4, (u32)slot);
				set_be32(b + 8, g->is_omci);
				set_be32(b + 12, g->is_mc);
				set_be32(b + 16, g->dir);
				set_be32(b + 20, g->enable);
				set_be32(b + 24, g->enc);
				return 0;
			}
		}
		return -ENOENT;
	}
	case 0x80040405u: { /* OMCID_IOC_GPE_GEM_PORT_DELETE (4 B): gem_port_id @0 */
		if (b && size >= 4u) {
			u32 gid = get_be32(b + 0);
			int slot = prx300_gem_find_by_id(gid);
			if (slot > 0) {
				(void)prx300_gem_netdev_del(g_gems[slot].ifname);
				memset(&g_gems[slot], 0, sizeof g_gems[slot]);
			}
		}
		return 0;
	}
	default:
		/* Falcon-only GPE/SCE internal table ioctls succeed as no-ops on PRX300 */
		if (b && size && ((cmd >> 29) == 2u))
			memset(b, 0, size);
		return 0;
	}
}
