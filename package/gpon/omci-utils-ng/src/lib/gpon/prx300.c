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
#include <net/if.h>
#include <arpa/inet.h>
#include <linux/netlink.h>
#include <linux/genetlink.h>
#include <linux/rtnetlink.h>
#include <linux/if_packet.h>
#include <linux/if_ether.h>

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
		memcpy(payload + 8, g_prx300_reg, 10u);
		return prx300_mbox_send(PRX300_GPON_CRED_CMD_ID, PRX300_MBOX_D_WRITE,
					payload, 20u, NULL, 0);
	}
	memcpy(payload + 8, g_prx300_reg, 36u);
	return prx300_mbox_send(PRX300_XGPON_CRED_CMD_ID, PRX300_MBOX_D_WRITE,
				payload, 44u, NULL, 0);
}

/* ---- PRX300 pon_eth RTNL GEM netdev & AF_PACKET OMCI transport ---- */

static int if_set_up(const char *ifname)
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
		ifr.ifr_flags |= IFF_UP;
		if (ioctl(fd, SIOCSIFFLAGS, &ifr) < 0)
			rc = -errno;
	}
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

int prx300_gem_netdev_add(const char *ifname, u8 gem_idx, u16 gem_id)
{
	u8 buf[512];
	struct nlmsghdr *nlh;
	struct ifinfomsg *ifi;
	struct sockaddr_nl sa;
	u8 *p, *linkinfo_start, *infodata_start;
	u32 link_idx;
	int fd, rc = 0;

	if (!ifname || !ifname[0])
		return -EINVAL;

	if (if_nametoindex(ifname) != 0)
		return if_set_up(ifname);

	link_idx = if_nametoindex("pon0");
	if (link_idx == 0)
		return -ENODEV;
	(void)if_set_up("pon0");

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

	memset(buf, 0, sizeof buf);
	nlh = (struct nlmsghdr *)buf;
	ifi = (struct ifinfomsg *)(buf + NLMSG_HDRLEN);
	nlh->nlmsg_type = RTM_NEWLINK;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_CREATE | NLM_F_EXCL | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	ifi->ifi_family = AF_UNSPEC;

	p = buf + NLMSG_HDRLEN + NLMSG_ALIGN(sizeof(*ifi));
	p = rta_append(p, IFLA_IFNAME, ifname, (u16)(strlen(ifname) + 1u));
	p = rta_append(p, IFLA_LINK, &link_idx, 4u);

	/* Nested IFLA_LINKINFO { IFLA_INFO_KIND="gem", IFLA_INFO_DATA { IDX=1, ID=2 } } */
	linkinfo_start = p;
	p = rta_append(p, IFLA_LINKINFO, NULL, 0);
	p = rta_append(p, IFLA_INFO_KIND, "gem", 4u);
	infodata_start = p;
	p = rta_append(p, IFLA_INFO_DATA, NULL, 0);
	p = rta_append(p, 1u /* IFLA_PON_GEM_IDX */, &gem_idx, 1u);
	p = rta_append(p, 2u /* IFLA_PON_GEM_ID */, &gem_id, 2u);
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

	if (send(fd, buf, nlh->nlmsg_len, 0) < 0)
		rc = -errno;
	else {
		ssize_t n = recv(fd, buf, sizeof buf, 0);
		if (n >= (ssize_t)(NLMSG_HDRLEN + sizeof(struct nlmsgerr)) &&
		    nlh->nlmsg_type == NLMSG_ERROR) {
			struct nlmsgerr *err = (struct nlmsgerr *)(buf + NLMSG_HDRLEN);
			rc = err->error;
		}
	}
	close(fd);
	if (rc == 0 || rc == -EEXIST)
		return if_set_up(ifname);
	return rc;
}

int prx300_gem_netdev_del(const char *ifname)
{
	u8 buf[256];
	struct nlmsghdr *nlh;
	struct ifinfomsg *ifi;
	struct sockaddr_nl sa;
	u32 ifidx;
	int fd, rc = 0;

	if (!ifname || !ifname[0])
		return -EINVAL;
	ifidx = if_nametoindex(ifname);
	if (ifidx == 0)
		return 0;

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

	memset(buf, 0, sizeof buf);
	nlh = (struct nlmsghdr *)buf;
	ifi = (struct ifinfomsg *)(buf + NLMSG_HDRLEN);
	nlh->nlmsg_type = RTM_DELLINK;
	nlh->nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK;
	nlh->nlmsg_seq = ++g_genl_seq;
	ifi->ifi_family = AF_UNSPEC;
	ifi->ifi_index = (int)ifidx;
	nlh->nlmsg_len = (u32)(NLMSG_HDRLEN + NLMSG_ALIGN(sizeof(*ifi)));

	if (send(fd, buf, nlh->nlmsg_len, 0) < 0)
		rc = -errno;
	else {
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

int prx300_omci_sock_open(bool *is_packet_sock)
{
	struct sockaddr_ll sll;
	unsigned int ifidx;
	int fd;

	if (is_packet_sock)
		*is_packet_sock = false;

	(void)prx300_gem_netdev_add("gem-omci", 0u, 0u);
	ifidx = if_nametoindex("gem-omci");
	if (ifidx != 0) {
		fd = socket(AF_PACKET, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC,
			    htons(ETH_P_ALL));
		if (fd >= 0) {
			memset(&sll, 0, sizeof sll);
			sll.sll_family = AF_PACKET;
			sll.sll_protocol = htons(ETH_P_ALL);
			sll.sll_ifindex = (int)ifidx;
			if (bind(fd, (struct sockaddr *)&sll, sizeof sll) == 0) {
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
	ssize_t n;

	if (fd < 0 || !msg || !len)
		return -EINVAL;
	if (!is_packet_sock)
		return 0;
	n = send(fd, msg, len, MSG_DONTWAIT);
	return n < 0 ? -errno : 0;
}

int prx300_omci_recv(int fd, bool is_packet_sock, u8 *out, u32 cap, u32 *out_len)
{
	ssize_t n;

	if (out_len)
		*out_len = 0u;
	if (fd < 0 || !is_packet_sock)
		return 0;
	n = recv(fd, out, cap, MSG_DONTWAIT);
	if (n < 0)
		return (errno == EAGAIN || errno == EWOULDBLOCK) ? 0 : -errno;
	if (n < 14)
		return 0;
	if (out_len)
		*out_len = (u32)n;
	return 1;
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
			set_be32(b + 4, 256u);  /* max_tcont */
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
	case 0xc01c0404u: { /* OMCID_IOC_GPE_GEM_PORT_ADD (28 B): gem_idx @0, gem_id @4 */
		if (b && size >= 8u) {
			u32 gidx = get_be32(b + 0);
			u32 gid = get_be32(b + 4);
			if (gidx > 0u && gidx < 256u) {
				char name[16];
				snprintf(name, sizeof name, "gem%u", gidx);
				(void)prx300_gem_netdev_add(name, (u8)gidx, (u16)gid);
			}
		}
		return 0;
	}
	case 0x80040405u: { /* OMCID_IOC_GPE_GEM_PORT_DELETE (4 B): gem_idx @0 */
		if (b && size >= 4u) {
			u32 gidx = get_be32(b + 0);
			if (gidx > 0u && gidx < 256u) {
				char name[16];
				snprintf(name, sizeof name, "gem%u", gidx);
				(void)prx300_gem_netdev_del(name);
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
