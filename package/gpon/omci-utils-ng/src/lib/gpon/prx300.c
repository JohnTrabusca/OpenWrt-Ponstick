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
#include <linux/netlink.h>
#include <linux/genetlink.h>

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
		case 0x4002cb03u: /* TY_LT (2 B): laser temperature in Kelvin */
		case 0x4002cb02u: /* TY_DT (2 B): die temperature in Kelvin */
			if (len < 2u) return -EINVAL;
			{
				s32 k = (ddm.temp_c100 + 27315 + 50) / 100;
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
