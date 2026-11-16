/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test_iphost.c — ME 47 with TP type 4 (IP host): the host-MAC DA filter (TASKS #375, coverage ledger §0 item 2;
 * stock2 @0x41a258 / @0x41a2d4 / @0x41a544, called from the ME 47 init @0x41a522 and shutdown @0x41a68c).
 * The host seam answers `uci get network.host.macaddr`; a wrapper over the capture shim answers FIO_GPE_MAC_FILTER_ADD /
 * _DELETE with a scripted list index (the driver's reply word 0). */
#include "omcid_test.h"
#include "omcid_uni.h"
#include "omcid_misc.h"
#include "base/base.h"
#include <string.h>

static const char *g_mac_val;            /* NULL = no such option (uci exits 1) */
static u32 g_add_reply, g_del_reply[2], g_ndel;

static long t_uci_get(void *user, const char *path, char *out, u32 cap)
{
	(void)user;
	if (!g_mac_val || strcmp(path, "network.host.macaddr") != 0) {
		out[0] = 0;
		return -1;
	}
	u32 n = (u32)strnlen(g_mac_val, cap - 1);
	memcpy(out, g_mac_val, n);
	out[n] = 0;
	return (long)n;
}

static int t_issue(struct omci_ctx *ctx, u32 cmd, void *data, u32 size)
{
	int rc = cap_issue(ctx, cmd, data, size);
	if (cmd == OMCID_IOC_GPE_MAC_FILTER_ADD)
		((struct gpe_mac_filter_io *)data)->index = g_add_reply;
	else if (cmd == OMCID_IOC_GPE_MAC_FILTER_DELETE)
		((struct gpe_mac_filter_io *)data)->index = g_del_reply[g_ndel++ & 1u];
	return rc;
}

static void setup(struct omci_ctx *ctx, struct mib *mib, struct cap *cap)
{
	static const struct omcid_uni_host h = { .uci_get = t_uci_get };
	u8 rsp[OMCI_FRAME_MAX], c[32];
	struct omci_msg r;
	omcid_uni_host_set(&h);
	mib_init(mib);
	cap_ctx(ctx, mib, cap);
	cap->fake = true;
	ctx->dev_issue = t_issue;
	msbp_content(c, 1, 0, 0, 0, 0);
	(void)xfer(ctx, mib, 0x200, OMCI_ACT_CREATE, 45, 1, c, 17, rsp, &r);
}

static int find(const struct cap *c, u32 cmd, u32 from)
{
	for (u32 i = from; i < c->n; i++)
		if (c->ev[i].cmd == cmd)
			return (int)i;
	return -1;
}

static int filt_is(const struct cap_ev *e, u32 cmd, u32 index, const u8 *mac)
{
	const struct gpe_mac_filter_io *io = (const struct gpe_mac_filter_io *)e->buf;
	return e->cmd == cmd && e->size == 10 && io->index == index && memcmp(io->mac, mac, 6) == 0;
}

static void t_iphost_filter(void)
{
	static const u8 host[6] = { 0xe8, 0x68, 0x19, 0x67, 0x5f, 0x0b }, bc[6] = { 0xff, 0xff, 0xff, 0xff, 0xff, 0xff };
	struct mib mib;
	struct omci_ctx ctx;
	static struct cap cap;
	u8 rsp[OMCI_FRAME_MAX], c[32];
	struct omci_msg r;
	int a1, a2, k;

	setup(&ctx, &mib, &cap);
	g_mac_val = "e8:68:19:67:5f:0b";
	g_add_reply = 5;
	omcid_bridge_iphost_list_set(0xffffffffu);   /* stock2 .data @0x4a27a0 at load */
	mbpcd_content(c, 1, 4, 1, 0);                /* bridge 1, TP type 4 (IP host), tp ptr 1 */
	cap.n = cap.total = 0;
	expect(xfer(&ctx, &mib, 0x201, OMCI_ACT_CREATE, 47, 0x0201, c, 14, rsp, &r) == 0 && r.content[0] == OMCI_MR_OK,
	       "iphost: 47 (TP 4) Create -> result 0");
	a1 = find(&cap, OMCID_IOC_GPE_MAC_FILTER_ADD, 0);
	a2 = a1 < 0 ? -1 : find(&cap, OMCID_IOC_GPE_MAC_FILTER_ADD, (u32)a1 + 1);
	expect(a1 >= 0 && filt_is(&cap.ev[a1], OMCID_IOC_GPE_MAC_FILTER_ADD, 0xffffffffu, host),
	       "iphost: MAC_FILTER_ADD {list -1 (the static @0x4a27a0), the uci MAC} (10 B)");
	/* the list changed (-1 -> 5): DA filter assign (bridge-port row RMW) between the two adds */
	expect(a2 > a1 + 2 && cap.ev[a1 + 1].cmd == OMCID_IOC_GPE_TABLE_ENTRY_GET &&
	       cap.ev[a1 + 2].cmd == OMCID_IOC_GPE_TABLE_ENTRY_SET && ev_tbl(&cap, (u32)a1 + 2)->id == OMCID_GPE_TBL_BRIDGE_PORT &&
	       gte_get(ev_tbl(&cap, (u32)a1 + 2), BP_DA_FILTER_POINTER) == 5 &&
	       gte_get(ev_tbl(&cap, (u32)a1 + 2), BP_DA_FILTER_MODE) == 3,
	       "iphost: list -1 -> 5: the port's DA filter = list 5, mode 3 (@0x41a38a)");
	expect(a2 >= 0 && filt_is(&cap.ev[a2], OMCID_IOC_GPE_MAC_FILTER_ADD, 5, bc) && a2 == a1 + 3,
	       "iphost: MAC_FILTER_ADD {list 5, broadcast}, no second assign (the list did not change)");
	expect(omcid_bridge_iphost_list_get() == 5, "iphost: the static holds list 5");
	/* preassign f = {1,1,1,1,1,1,1,1,0,1}: NetBEUI filtered -> MC_PORT_MODIFY port_add 0; egress mask = all but ARP */
	k = find(&cap, OMCID_IOC_GPE_SHORT_FWD_MAC_MC_PORT_MODIFY, (u32)a2);
	expect(k > a2 && ((const struct gpe_mac_mc_port_modify *)cap.ev[k].buf)->port_add == 0,
	       "iphost: preassign NetBEUI = 1 -> the NetBIOS entry with port_add 0");
	expect(rowget(&cap, OMCID_GPE_TBL_BRIDGE_PORT, 0, BP_EGRESS_FILTER_MASK) == 0x3bfu,
	       "iphost: preassign leaves only ARP (bit 6) forwarded: egress filter mask 0x3bf");

	/* Delete: removes first (@0x41a68c), list 5 read once; reply 5 then -1 -> the second assigns (list 0, mode 0) */
	g_del_reply[0] = 5; g_del_reply[1] = 0xffffffffu; g_ndel = 0;
	cap.n = cap.total = 0;
	expect(xfer(&ctx, &mib, 0x202, OMCI_ACT_DELETE, 47, 0x0201, NULL, 0, rsp, &r) == 0 && r.content[0] == OMCI_MR_OK,
	       "iphost: 47 Delete -> result 0");
	expect(filt_is(&cap.ev[0], OMCID_IOC_GPE_MAC_FILTER_DELETE, 5, host) &&
	       filt_is(&cap.ev[1], OMCID_IOC_GPE_MAC_FILTER_DELETE, 5, bc),
	       "iphost: Delete starts with MAC_FILTER_DELETE {5, host} then {5, broadcast} (no assign after the first)");
	expect(cap.ev[2].cmd == OMCID_IOC_GPE_TABLE_ENTRY_GET && cap.ev[3].cmd == OMCID_IOC_GPE_TABLE_ENTRY_SET &&
	       ev_tbl(&cap, 3)->id == OMCID_GPE_TBL_BRIDGE_PORT && gte_get(ev_tbl(&cap, 3), BP_DA_FILTER_POINTER) == 0 &&
	       gte_get(ev_tbl(&cap, 3), BP_DA_FILTER_MODE) == 0,
	       "iphost: the list emptied (-1) -> DA filter list 0, mode 0 (@0x41a5f6-0x41a5fe)");
	expect(omcid_bridge_iphost_list_get() == 0xffffffffu, "iphost: the static holds the -1 the driver answered");
	omcid_uni_host_set(NULL);
}
OMCID_UTEST(t_iphost_filter);

/* the MAC read: no option -> stock2's default ac:9a:96:00:02:00; a value whose sixth octet ends on NUL cannot happen
 * through popen (the newline follows) — a 5-octet value parses the 6th from the command's leftover bytes (".host…" ->
 * 0); not TP 4 -> no filter ioctl at all */
static void t_iphost_mac_read(void)
{
	static const u8 dflt[6] = { 0xac, 0x9a, 0x96, 0x00, 0x02, 0x00 }, five[6] = { 0xe8, 0x68, 0x19, 0x67, 0x5f, 0x00 };
	struct mib mib;
	struct omci_ctx ctx;
	static struct cap cap;
	u8 rsp[OMCI_FRAME_MAX], c[32];
	struct omci_msg r;
	int a;

	setup(&ctx, &mib, &cap);
	g_add_reply = 3;
	omcid_bridge_iphost_list_set(0xffffffffu);
	g_mac_val = NULL;
	mbpcd_content(c, 1, 4, 1, 0);
	cap.n = cap.total = 0;
	(void)xfer(&ctx, &mib, 0x210, OMCI_ACT_CREATE, 47, 0x0210, c, 14, rsp, &r);
	a = find(&cap, OMCID_IOC_GPE_MAC_FILTER_ADD, 0);
	expect(a >= 0 && filt_is(&cap.ev[a], OMCID_IOC_GPE_MAC_FILTER_ADD, 0xffffffffu, dflt),
	       "iphost: no network.host.macaddr -> the default MAC ac:9a:96:00:02:00 (@0x4639f4)");

	g_mac_val = "e8:68:19:67:5f";
	cap.n = cap.total = 0;
	(void)xfer(&ctx, &mib, 0x211, OMCI_ACT_CREATE, 47, 0x0211, c, 14, rsp, &r);
	a = find(&cap, OMCID_IOC_GPE_MAC_FILTER_ADD, 0);
	expect(a >= 0 && filt_is(&cap.ev[a], OMCID_IOC_GPE_MAC_FILTER_ADD, 3, five),
	       "iphost: a 5-octet value -> octet 6 from the command's leftover bytes (0); list_in = the static (3)");

	/* a value as long as the command (28 chars): its newline is all that follows the sixth octet (the command's
	 * leftover bytes end exactly there), so it parses only because popen's output carries the newline */
	g_mac_val = "00000000000e8:68:19:67:5f:0b";
	cap.n = cap.total = 0;
	(void)xfer(&ctx, &mib, 0x213, OMCI_ACT_CREATE, 47, 0x0213, c, 14, rsp, &r);
	a = find(&cap, OMCID_IOC_GPE_MAC_FILTER_ADD, 0);
	{
		static const u8 host[6] = { 0xe8, 0x68, 0x19, 0x67, 0x5f, 0x0b };
		expect(a >= 0 && filt_is(&cap.ev[a], OMCID_IOC_GPE_MAC_FILTER_ADD, 3, host),
		       "iphost: a 28-char value parses: the output's newline ends the sixth octet");
	}

	g_mac_val = "e8:68:19:67:5f:0b";
	mbpcd_content(c, 1, 5, 5, 0);   /* TP type 5: no filter leg */
	cap.n = cap.total = 0;
	(void)xfer(&ctx, &mib, 0x212, OMCI_ACT_CREATE, 47, 0x0212, c, 14, rsp, &r);
	expect(find(&cap, OMCID_IOC_GPE_MAC_FILTER_ADD, 0) < 0, "iphost: TP type 5 -> no MAC filter ioctl");
	omcid_uni_host_set(NULL);
}
OMCID_UTEST(t_iphost_mac_read);
