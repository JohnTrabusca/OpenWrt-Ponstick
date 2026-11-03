/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test_place.c — TASKS #672 Part 1 (W970 §1.1, W973): the placement compiler (omcid_place.c), the overlay store and the
 * OLT's view of it (omcid_overlay.c, msg_handle, the MIB upload), the Service Map's tick and document (omcid_svc.c).
 *
 * Every test builds its own ctx + MIB (cap_ctx + mib_init, the shared fake GPE table store) and provisions it with real OMCI
 * frames under origin OLT — as msg_handle sees the OLT's. The router point is seeded as the template would: a PPTP UNI 0x0101
 * (ME 11, PPTP map -> LAN 0) or a VEIP 0x0e01 (ME 329, VEIP map -> LAN 0). Every rule has a positive case and a MUTANT (the
 * same MIB one fact different, or the compile not run) that must come out the other way. The expected rows are vi_core.c's,
 * re-derived from its own format strings below (vi_row_*), never from the code under test.
 */
#include "omcid_test.h"
#include "omcid_svc.h"
#include "omcid_place.h"
#include "omcid_overlay.h"
#include "omcid_uni.h"
#include "omcid_equip.h"
#include "omcid_table.h"
#include "omcid_ubusapi.h"
#include "omcid_vlan.h"   /* the ext-VLAN entry sizes the fake driver keeps */
#include "omcid_mcast.h"  /* W995: the ANI exception meter a ME 309 create needs */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static struct omci_ctx C;
static struct mib M;
static struct cap K;
static u16 g_tci = 0x4000;

/* the fake driver's ext-VLAN entries and tagging filters (as omcid_test_vlan.c's vlan_issue): GET answers what SET stored,
 * a filter CREATE hands out the next index; the rest is the shared capture shim's table store */
static u8 g_ev[OMCID_EXT_VLAN_ENTRIES][OMCID_EXT_VLAN_BUF];
static u32 g_tf_next;
static bool g_fail_tf;    /* W1035: the driver refuses every tagging filter create (a refused ME 84 write) */
static u32 g_issued;      /* every request this fake answered */
static int pl_issue(struct omci_ctx *ctx, u32 cmd, void *data, u32 size)
{
	u32 *w = (u32 *)data;
	g_issued++;
	switch (cmd) {
	case OMCID_IOC_GPE_EXT_VLAN_GET:
		if (w[0] < OMCID_EXT_VLAN_ENTRIES) {
			u32 idx = w[0];
			memcpy(data, g_ev[idx], 1042);
			w[0] = idx;
		}
		return 0;
	case OMCID_IOC_GPE_EXT_VLAN_SET:
		if (w[0] < OMCID_EXT_VLAN_ENTRIES)
			memcpy(g_ev[w[0]], data, 1042);
		return 0;
	case OMCID_IOC_GPE_TAGGING_FILTER_CREATE:
		if (g_fail_tf)
			return -1;
		w[0] = g_tf_next++;
		return 0;
	case OMCID_IOC_GPE_TAGGING_FILTER_DELETE:
	case OMCID_IOC_GPE_EXT_VLAN_CUSTOM_GET:
	case OMCID_IOC_GPE_EXT_VLAN_CUSTOM_SET:
	case OMCID_IOC_GPE_PARSER_CFG_GET:
	case OMCID_IOC_GPE_PARSER_CFG_SET:
	case OMCID_IOC_GPE_SCE_CONSTANTS_GET:
	case OMCID_IOC_GPE_SCE_CONSTANTS_SET:
		if ((cmd >> 29) & 2u)
			memset(data, 0, size);
		return 0;
	default:
		return cap_issue(ctx, cmd, data, size);
	}
}

static void fix(bool veip)
{
	static const u8 zero4[4];
	mib_init(&M);
	cap_ctx(&C, &M, &K);
	K.fake = true;
	memset(g_ev, 0, sizeof g_ev);
	g_tf_next = 3;
	g_fail_tf = false;
	C.dev_issue = pl_issue;
	omcid_olt_vendor_set(zero4);
	omcid_omcc_version_set(0xa0);
	omci_tbl_clock_set(NULL);
	omcid_svc_doc_at(NULL);
	omcid_svc_init(&C);
	(void)omcid_mib_origin(&M, OMCID_ORIGIN_OLT);
	if (veip) {
		(void)mib_me_create(&M, 329, 0x0e01, NULL);
		(void)omcid_uni_map_explicit(OMCID_UNI_MAP_VEIP, 0x0e01, 0);
	} else {
		(void)mib_me_create(&M, 11, 0x0101, NULL);
		(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	}
	(void)mib_me_create(&M, 134, 0, NULL);
}

/* one OLT frame: the answer's result byte (0xff = no answer) */
static u8 olt(u8 action, u16 cls, u16 inst, const u8 *c, u32 n)
{
	u8 rsp[OMCI_FRAME_MAX];
	struct omci_msg r;
	u8 prev = omcid_mib_origin(&M, OMCID_ORIGIN_OLT);
	int rc = xfer(&C, &M, g_tci++, action, cls, inst, c, n, rsp, &r);
	omcid_mib_origin(&M, prev);
	return rc == 0 && r.content_len ? r.content[0] : 0xff;
}

/* an OLT Get of one attribute: the answer's value bytes (after result + mask) into out */
static u8 olt_get(u16 cls, u16 inst, u8 attr, u8 *out, u32 n)
{
	u8 rsp[OMCI_FRAME_MAX], c[2];
	struct omci_msg r;
	u8 prev = omcid_mib_origin(&M, OMCID_ORIGIN_OLT);
	int rc;
	set_be16(c, (u16)(0x8000u >> (attr - 1u)));
	rc = xfer(&C, &M, g_tci++, OMCI_ACT_GET, cls, inst, c, 2, rsp, &r);
	omcid_mib_origin(&M, prev);
	if (rc != 0 || !r.content_len)
		return 0xff;
	if (out && r.content_len >= 3u + n)
		memcpy(out, r.content + 3, n);
	return r.content[0];
}

static void bridge(u16 inst)
{
	u8 c[17];
	msbp_content(c, 1, 0, 0x8000, 0, 300);
	expect(olt(OMCI_ACT_CREATE, 45, inst, c, 17) == 0, "place: OLT Create ME 45");
}

static u8 port(u16 inst, u16 br, u8 pn, u8 tp, u16 ptr)
{
	u8 c[14];
	mbpcd_content(c, br, tp, ptr, 0);
	c[2] = pn;
	return olt(OMCI_ACT_CREATE, 47, inst, c, 14);
}

static u8 ev171(u16 inst, u8 assoc, u16 ptr)
{
	u8 c[3] = { assoc, (u8)(ptr >> 8), (u8)ptr };
	return olt(OMCI_ACT_CREATE, 171, inst, c, 3);
}

static u8 ev_row(u16 inst, const u8 *row)
{
	u8 c[18];
	set_be16(c, 0x0400);
	memcpy(c + 2, row, 16);
	return olt(OMCI_ACT_SET, 171, inst, c, 18);
}

static u8 filter84(u16 inst, const u16 *vid, u8 n, u8 op)
{
	u8 c[26];
	memset(c, 0, sizeof c);
	for (u8 i = 0; i < n; i++)
		set_be16(c + 2 * i, vid[i]);
	c[24] = op;
	c[25] = n;
	return olt(OMCI_ACT_CREATE, 84, inst, c, 26);
}

static int compile(const struct omcid_intent *in)
{
	return omcid_place_compile(&C, in, 1000);
}

static const struct omcid_ov *ov_find(u8 op, u16 cls, u16 inst, u8 attr)
{
	for (u32 i = 0; i < omcid_overlay_count(); i++) {
		const struct omcid_ov *e = omcid_overlay_at(i);
		if (e->op == op && e->cls == cls && e->inst == inst && (op != OMCID_OV_ATTR || e->attr == attr))
			return e;
	}
	return NULL;
}

/* ====================================================================== the rows: vi_core.c's own format strings */
static void hexrow(const char *txt, u8 row[16])
{
	unsigned b[16];
	memset(row, 0, 16);
	if (sscanf(txt, "%x %x %x %x %x %x %x %x %x %x %x %x %x %x %x %x", &b[0], &b[1], &b[2], &b[3], &b[4], &b[5], &b[6],
		   &b[7], &b[8], &b[9], &b[10], &b[11], &b[12], &b[13], &b[14], &b[15]) == 16)
		for (u32 i = 0; i < 16; i++)
			row[i] = (u8)b[i];
}

/* vi_core.c uvlan_set (N) / ip_host_port's rule */
static void vi_row_untag(int uv, u8 row[16])
{
	char m[128];
	int t = uv * 8 + 4;
	snprintf(m, sizeof m, "f8 00 00 00 f8 00 00 00 00 0f 80 00 00 00 %02x %02x", (t >> 8) & 0xFF, t & 0xFF);
	hexrow(m, row);
}

/* vi_core.c vt_row */
static void vi_row_tvlan(int ia, int pa, int ib, int pb, u8 row[16])
{
	char set[128];
	int val_a = ia * 8, val_b = ib >= 0 ? ib * 8 : 0, b_prio = ib >= 0 ? pb : 0xf;
	snprintf(set, sizeof set, "f8 00 00 00 %x%01x %02x %x0 00 40 0f 00 00 00 0%x %02x %02x", pa, (val_a >> 12) & 0xF,
		 (val_a >> 4) & 0xFF, val_a & 0xF, b_prio, ib >= 0 ? (val_b >> 8) & 0xFF : 0, ib >= 0 ? val_b & 0xFF : 0);
	hexrow(set, row);
}

static void t_place_intent_parse(void)
{
	struct omcid_intent in;
	u8 row[16], want[16];
	expect(omcid_svc_intent_parse("2007", NULL, NULL, &in) == 0 && in.has_untag && in.untag.to_vid == 2007 &&
	       in.untag.to_pcp == 0, "intent: uvlan 2007");
	expect(omcid_place_row_untag(&in.untag, row), "intent: uvlan 2007 has a row");
	vi_row_untag(2007, want);
	expect(!memcmp(row, want, 16), "intent: uvlan 2007's row = vi_core.c's (Daniil's recorded ...3e bc)");
	hexrow("f8 00 00 00 f8 00 00 00 00 0f 80 00 00 00 3e bc", want);
	expect(!memcmp(row, want, 16), "intent: uvlan 2007's row = the recorded recipe write");
	expect(omcid_svc_intent_parse(" u ", NULL, NULL, &in) == 0 && in.has_untag && in.untag.to_pcp == 15 &&
	       omcid_place_row_untag(&in.untag, row), "intent: uvlan u");
	hexrow("f8 00 00 00 f8 00 00 00 00 0f 00 00 00 0f 00 00", want);
	expect(!memcmp(row, want, 16), "intent: uvlan u = vi_core.c's untagged pass row");
	expect(omcid_svc_intent_parse("2u", NULL, NULL, &in) < 0 && !in.has_untag, "intent: uvlan '2u' refused");
	expect(omcid_svc_intent_parse("4095", NULL, NULL, &in) < 0 && !in.has_untag, "intent: uvlan 4095 refused");
	expect(omcid_svc_intent_parse(NULL, "6:47", NULL, &in) == 0 && in.n_tr == 1 && in.tr[0].from_vid == 6 &&
	       in.tr[0].to_vid == 47 && in.tr[0].from_pcp == -1 && in.tr[0].to_pcp == -1, "intent: tvlan 6:47");
	expect(omcid_place_row_tvlan(&in.tr[0], row), "intent: tvlan 6:47 has a row");
	hexrow("f8 00 00 00 80 03 00 00 40 0f 00 00 00 08 01 78", want);
	expect(!memcmp(row, want, 16), "intent: tvlan 6:47's row = Wacke's recorded recipe write");
	expect(omcid_svc_intent_parse(NULL, "307:307,3987:3987,3988:3988", NULL, &in) == 0 && in.n_tr == 3,
	       "intent: Micallan's three groups");
	{
		static const int v[3] = { 307, 3987, 3988 };
		bool all = true;
		for (u32 i = 0; i < 3; i++) {
			vi_row_tvlan(v[i], 8, v[i], 8, want);
			all = all && omcid_place_row_tvlan(&in.tr[i], row) && !memcmp(row, want, 16);
		}
		expect(all, "intent: 307 / 3987 / 3988 rows = vi_core.c vt_row's");
		hexrow("f8 00 00 00 80 99 80 00 40 0f 00 00 00 08 09 98", want);
		expect(omcid_place_row_tvlan(&in.tr[0], row) && !memcmp(row, want, 16),
		       "intent: 307:307 = Micallan's unit read-back row f800000080998000400f000000080998");
	}
	expect(omcid_svc_intent_parse(NULL, "10@3:20@5, 30:u", NULL, &in) == 0 && in.n_tr == 2 && in.tr[0].from_pcp == 3 &&
	       in.tr[0].to_pcp == 5 && in.tr[1].to_pcp == 15, "intent: priorities and an untag");
	vi_row_tvlan(10, 3, 20, 5, want);
	expect(omcid_place_row_tvlan(&in.tr[0], row) && !memcmp(row, want, 16), "intent: 10@3:20@5 = vi_core.c's");
	vi_row_tvlan(30, 8, -1, 8, want);
	expect(omcid_place_row_tvlan(&in.tr[1], row) && !memcmp(row, want, 16), "intent: 30:u = vi_core.c's");
	expect(omcid_svc_intent_parse(NULL, "5000:1,7:8", NULL, &in) < 0 && in.n_tr == 1 && in.tr[0].from_vid == 7,
	       "intent: a bad group refused, the others kept");
	expect(omcid_svc_intent_parse(NULL, NULL, "4015", &in) == 0 && in.mgmt_vid == 4015, "intent: mgmt_vlan 4015");
	{
		struct omcid_vid_map m = { 0, 4015, -1, 0 };
		hexrow("f8 00 00 00 f8 00 00 00 00 0f 80 00 00 00 7d 7c", want);
		expect(omcid_place_row_untag(&m, row) && !memcmp(row, want, 16), "intent: mgmt 4015's row = Wacke's recorded");
	}
	expect(omcid_svc_intent_parse(NULL, NULL, "0", &in) < 0 && !in.mgmt_vid, "intent: mgmt_vlan 0 refused");
	expect(omcid_svc_intent_parse(NULL, NULL, NULL, &in) == 0 && !in.has_untag && !in.n_tr && !in.mgmt_vid,
	       "intent: nothing set = the empty intent");
}
OMCID_UTEST(t_place_intent_parse);

/* R1: only the bridge port whose TP is P binds LAN 0 */
static void t_place_r1(void)
{
	u32 lw0, lw1;
	fix(true);
	bridge(0x0101);
	bridge(0x0e01);
	expect(port(0x0e01, 0x0e01, 1, 11, 0x0e01) == 0, "r1: the VEIP bridge's port at P");
	expect(omcid_place_lan_owner(&C, 0x0e01), "r1: the port at P owns the LAN");
	(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	expect(port(0x0101, 0x0101, 1, 1, 0x0101) == 0, "r1: the UNI-1 bridge's port on PPTP 0x0101 (also LAN 0)");
	expect(!omcid_place_lan_owner(&C, 0x0101), "r1: the port on another UNI does not");
	lw0 = rowget(&K, OMCID_GPE_TBL_LAN_PORT, 0, 0, 0, 0xffffffffu);
	lw1 = rowget(&K, OMCID_GPE_TBL_LAN_PORT, 0, 1, 0, 0xffffffffu);
	{
		u8 c[3] = { 0x00, 0x08, 4 };   /* a Set of attr 13 (learning depth): the port's update runs again */
		expect(olt(OMCI_ACT_SET, 47, 0x0101, c, 3) == 0, "r1: an OLT write to the other port later");
	}
	expect(rowget(&K, OMCID_GPE_TBL_LAN_PORT, 0, 0, 0, 0xffffffffu) == lw0 &&
	       rowget(&K, OMCID_GPE_TBL_LAN_PORT, 0, 1, 0, 0xffffffffu) == lw1,
	       "r1: ... leaves the LAN port's row as the port at P wrote it");
	/* mutant: no router point -> stock2's last writer wins */
	fix(false);
	(void)mib_me_delete(&M, 11, 0x0101);
	expect(omcid_place_lan_owner(&C, 0x0101), "r1 mutant: no ME 11 / 329 in the MIB -> every port binds (stock2)");
}
OMCID_UTEST(t_place_r1);

/* R2: no port at P -> the first UNI-side port is realised at P; the OLT still reads its own values */
static void t_place_r2(void)
{
	struct omcid_intent none;
	struct me *bp;
	u8 v[2];
	u8 ds0;
	memset(&none, 0, sizeof none);
	fix(true);
	bridge(1);
	(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	(void)mib_me_create(&M, 11, 0x0101, NULL);
	expect(port(0x5901, 1, 1, 1, 0x0101) == 0, "r2: the OLT's port on PPTP 0x0101 (P is the VEIP)");
	ds0 = mib_data_sync_get(&M);
	expect(compile(&none) > 0, "r2: compiled");
	bp = mib_me_find(&M, 47, 0x5901);
	expect(bp && bp->data[3] == 11 && get_be16(bp->data + 4) == 0x0e01, "r2: the handlers see the port at P (tp 11, 0x0e01)");
	expect(ov_find(OMCID_OV_ATTR, 47, 0x5901, 3) && ov_find(OMCID_OV_ATTR, 47, 0x5901, 4), "r2: two overrides in force");
	expect(omcid_place_lan_owner(&C, 0x5901), "r2: the realised port owns the LAN");
	expect(olt_get(47, 0x5901, 3, v, 1) == 0 && v[0] == 1, "r2: the OLT's Get of attr 3 answers its own TP type 1");
	expect(olt_get(47, 0x5901, 4, v, 2) == 0 && get_be16(v) == 0x0101, "r2: ... and its own pointer 0x0101");
	expect(mib_data_sync_get(&M) == ds0, "r2: the MIB data sync did not move");
	expect(compile(&none) >= 0 && omcid_overlay_count() == 2, "r2: compiling again changes nothing");
	expect(omcid_place_map()->lan_rule == 2 && omcid_place_map()->lan_port == 0x5901, "r2: the map names R2's port");
	/* the OLT re-points it itself: its value is the new shadow, the next compile re-applies R2 */
	{
		u8 c[5];
		set_be16(c, 0x3000);
		c[2] = 1;
		set_be16(c + 3, 0x0101);
		expect(olt(OMCI_ACT_SET, 47, 0x5901, c, 5) == 0, "r2: the OLT Sets attrs 3 / 4");
	}
	bp = mib_me_find(&M, 47, 0x5901);
	expect(bp->data[3] == 1, "r2: the OLT's write is in force until the compile");
	expect(compile(&none) >= 0 && bp->data[3] == 11, "r2: the compile re-applies");
	expect(olt_get(47, 0x5901, 3, v, 1) == 0 && v[0] == 1, "r2: ... and the OLT still reads the value it wrote");
	/* mutant: the port is on a PPTP the module lacks (anime4000's UNI-1 port on a prx126 layout) -> not re-pointed, and the OLT
	 * made a UNI-side port, so no LOCAL one either (it is building the line its own way) */
	fix(true);
	bridge(1);
	mk_gem_pair(&C, &M, &K, 0x0105, 0x105, 3);
	(void)port(0x0110, 1, 2, 5, 0x0105);
	expect(port(0x0101, 1, 1, 1, 0x0101) == 0 && compile(&none) >= 0 && omcid_overlay_count() == 0 &&
	       !omcid_place_map()->has_lan, "r2 mutant: a port on an absent PPTP -> nothing placed (no R2, no R3)");
	/* mutant: the port IS at P -> no override */
	fix(true);
	bridge(1);
	expect(port(0x5901, 1, 1, 11, 0x0e01) == 0 && compile(&none) >= 0 && omcid_overlay_count() == 0 &&
	       omcid_place_map()->lan_rule == 1, "r2 mutant: a port at P -> R1, no overlay");
}
OMCID_UTEST(t_place_r2);

/* R3: no UNI-side port at all -> a LOCAL ME 47 at P in the ANI ports' bridge, invisible to the OLT */
static void t_place_r3(void)
{
	struct omcid_intent none;
	u16 id;
	u8 ds0;
	memset(&none, 0, sizeof none);
	fix(true);
	bridge(1);
	mk_gem_pair(&C, &M, &K, 0x0105, 0x105, 3);
	expect(port(0x0101, 1, 1, 5, 0x0105) == 0, "r3: the OLT's only port, on a GEM IW TP");
	ds0 = mib_data_sync_get(&M);
	expect(compile(&none) > 0, "r3: compiled");
	id = omcid_place_map()->lan_port;
	expect(omcid_place_map()->lan_rule == 3 && id >= OMCID_OV_LOCAL_LO && id <= OMCID_OV_LOCAL_HI,
	       "r3: the LAN port is a LOCAL one in the local range");
	expect(mib_me_find(&M, 47, id) && mib_me_find(&M, 47, id)->data[3] == 11 && omcid_overlay_is_local(47, id) &&
	       omcid_overlay_is_local(79, id), "r3: a ME 47 at P exists; it and its ME 79 child are LOCAL");
	expect(olt_get(47, id, 3, NULL, 1) == OMCI_MR_UNKNOWN_ME_INST, "r3: the OLT's Get of it answers unknown instance");
	expect(mib_data_sync_get(&M) == ds0, "r3: the MIB data sync did not move");
	{
		bool seen = false;
		(void)mib_copy_ex(&C, &M);
		for (u32 i = 0; mib_copy_at(&M, i); i++)
			seen = seen || (mib_copy_at(&M, i)->instance == id && (mib_copy_at(&M, i)->class_id == 47 ||
									      mib_copy_at(&M, i)->class_id == 79));
		expect(!seen, "r3: the MIB upload holds neither the LOCAL port nor its children");
	}
	/* the OLT creates its own port at P: the next compile drops ours */
	expect(port(0x0e01, 1, 2, 11, 0x0e01) == 0 && compile(&none) >= 0 && !mib_me_find(&M, 47, id) &&
	       omcid_place_map()->lan_rule == 1, "r3: an OLT port at P replaces the LOCAL one");
	/* the OLT creates an instance a LOCAL holds: ours yields, the Create succeeds */
	fix(true);
	bridge(1);
	mk_gem_pair(&C, &M, &K, 0x0105, 0x105, 3);
	(void)port(0x0101, 1, 1, 5, 0x0105);
	(void)compile(&none);
	id = omcid_place_map()->lan_port;
	expect(port(id, 1, 7, 5, 0x0105) == 0 && !omcid_overlay_is_local(47, id), "r3: the OLT's Create of the LOCAL id wins");
	/* mutant: no ANI port -> no bridge to put P in */
	fix(true);
	bridge(1);
	expect(compile(&none) >= 0 && !omcid_place_map()->has_lan && omcid_overlay_count() == 0,
	       "r3 mutant: no ANI port in any bridge -> nothing placed");
}
OMCID_UTEST(t_place_r3);

/* R4 + R7 rows: P's ext-VLAN realised at P, the intent's rows on it, the OLT reads its own rows */
static void t_place_r4_r7(void)
{
	struct omcid_intent in;
	u8 row[16], olt_row[16], v[2];
	struct me *ev;
	fix(true);
	bridge(1);
	(void)mib_me_create(&M, 11, 0x0101, NULL);
	(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	expect(port(0x5901, 1, 1, 11, 0x0e01) == 0, "r4: the OLT's port at P");
	expect(ev171(0x5901, 2, 0x0101) == 0, "r4: the OLT's ME 171 on PPTP 0x0101 (not P, the VEIP)");
	(void)omcid_svc_intent_parse("2007", NULL, NULL, &in);
	expect(compile(&in) > 0, "r4: compiled");
	ev = mib_me_find(&M, 171, 0x5901);
	expect(ov_find(OMCID_OV_ATTR, 171, 0x5901, 1) && ov_find(OMCID_OV_ATTR, 171, 0x5901, 7), "r4: two overrides");
	expect(ev && ev->data[0] == 10 && get_be16(ev->data + 24) == 0x0e01, "r4: the handlers see association 10 -> P");
	expect(olt_get(171, 0x5901, 1, v, 1) == 0 && v[0] == 2, "r4: the OLT reads its own association 2");
	vi_row_untag(2007, row);
	expect(ov_find(OMCID_OV_ROW, 171, 0x5901, 6) && !memcmp(ov_find(OMCID_OV_ROW, 171, 0x5901, 6)->val, row, 16),
	       "r7: the uvlan row in force on P's ME 171");
	{
		u8 rows[8][16];
		u32 n = omcid_ev_olt_rows(0x5901, rows, 8);
		bool hidden = true;
		for (u32 i = 0; i < n; i++)
			hidden = hidden && memcmp(rows[i], row, 16) != 0;
		expect(n == 3 && hidden, "r7: the OLT's view of the table: its 3 default rows, not ours");
	}
	/* the OLT writes a row with the uvlan row's filter: it is the OLT's now, the compile puts ours back over it */
	hexrow("f8 00 00 00 f8 00 00 00 00 0f 80 00 00 00 00 0c", olt_row);
	expect(ev_row(0x5901, olt_row) == 0, "r7: the OLT's own untagged row arrives");
	{
		struct omcid_ev_rowinfo ri;
		expect(omcid_ev_row_find(0x5901, row, &ri) && !ri.ours && !memcmp(ri.data, olt_row, 16),
		       "r7: ... and is in force until the compile");
		(void)compile(&in);
		expect(omcid_ev_row_find(0x5901, row, &ri) && ri.ours && ri.has_olt && !memcmp(ri.olt, olt_row, 16) &&
		       !memcmp(ri.data, row, 16), "r7: the compile puts ours back, the OLT's row kept as its shadow");
	}
	/* the intent goes: the OLT's row comes back */
	memset(&in, 0, sizeof in);
	(void)compile(&in);
	{
		struct omcid_ev_rowinfo ri;
		expect(omcid_ev_row_find(0x5901, row, &ri) && !ri.ours && !memcmp(ri.data, olt_row, 16),
		       "r7: uvlan unset -> the OLT's row is back");
	}
	/* mutant: the OLT's own row equal to ours -> nothing written */
	fix(true);
	bridge(1);
	(void)port(0x5901, 1, 1, 11, 0x0e01);
	(void)ev171(0x5901, 10, 0x0e01);
	vi_row_untag(2007, row);
	(void)ev_row(0x5901, row);
	(void)omcid_svc_intent_parse("2007", NULL, NULL, &in);
	expect(compile(&in) == 0 && omcid_overlay_count() == 0, "r7 mutant: the OLT's row is already uvlan's -> no overlay");
}
OMCID_UTEST(t_place_r4_r7);

/* R7 without an OLT ME 171 at P: a LOCAL one from vi_core.c's template; mgmt_vlan's IP-host port */
static void t_place_r7_local(void)
{
	struct omcid_intent in;
	const struct omcid_ov *loc;
	u8 row[16];
	fix(false);
	bridge(1);
	expect(port(0x2081, 1, 0x21, 1, 0x0101) == 0, "r7: Wacke's port at P");
	(void)omcid_svc_intent_parse(NULL, "6:47", "4015", &in);
	expect(compile(&in) > 0, "r7: compiled");
	loc = ov_find(OMCID_OV_LOCAL, 171, OMCID_OV_LOCAL_LO, 0);
	expect(loc && mib_me_find(&M, 171, OMCID_OV_LOCAL_LO) && mib_me_find(&M, 171, OMCID_OV_LOCAL_LO)->data[0] == 2,
	       "r7: a LOCAL ME 171 at P (association 2 -> PPTP 0x0101)");
	{
		struct omcid_ev_rowinfo ri;
		u8 dis[16];
		/* OMCID-FIX(local ext-vlan untagged default), W1010: no PVID set -> the untagged default row stays G.988 9.3.13's
		 * (no treatment: frames pass), where vi_core.c's template wrote a DISCARD over it */
		hexrow("f8 00 00 00 f8 00 00 00 00 0f 00 00 00 0f 00 00", row);
		omcid_place_row_discard_untagged(dis);
		expect(omcid_ev_row_find(OMCID_OV_LOCAL_LO, row, &ri) && !memcmp(ri.data, row, 16) && memcmp(ri.data, dis, 16),
		       "r7: its untagged row passes untagged frames (the default; no PVID set)");
		vi_row_tvlan(6, 8, 47, 8, row);
		expect(omcid_ev_row_find(OMCID_OV_LOCAL_LO, row, &ri) && !memcmp(ri.data, row, 16), "r7: the tvlan row on it");
	}
	expect(omcid_place_map()->mgmt_placed && mib_me_find(&M, 47, OMCID_OV_LOCAL_LO + 1u) &&
	       mib_me_find(&M, 47, OMCID_OV_LOCAL_LO + 1u)->data[3] == 4 && mib_me_find(&M, 84, OMCID_OV_LOCAL_LO + 1u) &&
	       mib_me_find(&M, 171, OMCID_OV_LOCAL_LO + 1u) && mib_me_find(&M, 171, OMCID_OV_LOCAL_LO + 1u)->data[0] == 3,
	       "r7: mgmt_vlan: the IP host's LOCAL port (TP 4), its ME 84 and its ME 171 (association 3)");
	{
		struct me *f = mib_me_find(&M, 84, OMCID_OV_LOCAL_LO + 1u);
		struct me *b = mib_me_find(&M, 79, OMCID_OV_LOCAL_LO + 1u);
		expect(f && get_be16(f->data) == 4015 && f->data[24] == 0x16 && f->data[25] == 1,
		       "r7: mgmt's ME 84: {4015}, forward operation 0x16, one entry (vi_core.c's writes)");
		expect(b && omcid_overlay_is_local(79, OMCID_OV_LOCAL_LO + 1u), "r7: mgmt's ME 79 is LOCAL with its port");
		vi_row_untag(4015, row);
		{
			struct omcid_ev_rowinfo ri;
			expect(omcid_ev_row_find(OMCID_OV_LOCAL_LO + 1u, row, &ri) && !memcmp(ri.data, row, 16),
			       "r7: mgmt's row untagged <-> 4015 (vi_core.c's)");
		}
	}
	/* mutant: no tvlan, no mgmt -> nothing created */
	fix(false);
	bridge(1);
	(void)port(0x2081, 1, 0x21, 1, 0x0101);
	memset(&in, 0, sizeof in);
	expect(compile(&in) == 0 && omcid_overlay_count() == 0 && !mib_me_find(&M, 171, OMCID_OV_LOCAL_LO),
	       "r7 mutant: no intent -> no LOCAL ME 171 (the OLT's provisioning stands)");
	/* mutant: an OLT IP-host port -> mgmt_vlan is not placed, said */
	(void)port(0x0400, 1, 0x30, 4, 0);
	(void)omcid_svc_intent_parse(NULL, NULL, "4015", &in);
	expect(compile(&in) >= 0 && !omcid_place_map()->mgmt_placed && omcid_place_map()->nconf >= 1,
	       "r7 mutant: the OLT's own IP host port -> mgmt_vlan not placed, a conflict said");
}
OMCID_UTEST(t_place_r7_local);

/* R6: P's row whose padding names an ANI mapper port: kept at P, translated per GEM, the port's filter admits the VID */
/* MEO's shape: two mapper ports of P's bridge whose filters both take the OLT's 724; P's row VID 10 -> 724 names port `pad`.
 * second = 724 in the second port's filter too (false: VID 12 — the anime4000 shape, where the filters steer it already) */
static void r6_line(u8 pad, bool second)
{
	u16 itp[8], f724 = 724, f12 = 12;
	u8 c[21], row[16];
	fix(false);
	{
		static const u8 alcl[4] = { 'A', 'L', 'C', 'L' };
		omcid_olt_vendor_set(alcl);
	}
	bridge(0x0101);
	expect(port(0x0101, 0x0101, 1, 1, 0x0101) == 0, "r6: the UNI port at P");
	mk_gem_pair(&C, &M, &K, 0x8001, 312, 6);
	mk_gem_pair(&C, &M, &K, 0x8005, 316, 7);
	memset(c, 0, sizeof c);
	for (u32 i = 0; i < 8; i++)
		itp[i] = 0x8001;
	d1pm_content(c, 0xffff, itp, 0, 0, 0);
	expect(olt(OMCI_ACT_CREATE, 130, 0x1102, c, 21) == 0, "r6: mapper 0x1102 -> GEM IW TP 0x8001");
	for (u32 i = 0; i < 8; i++)
		itp[i] = 0x8005;
	d1pm_content(c, 0xffff, itp, 0, 0, 0);
	expect(olt(OMCI_ACT_CREATE, 130, 0x1103, c, 21) == 0, "r6: mapper 0x1103 -> GEM IW TP 0x8005");
	expect(port(0x1102, 0x0101, 2, 3, 0x1102) == 0, "r6: bridge port 0x1102, port number 2, on mapper 0x1102");
	expect(port(0x1103, 0x0101, 3, 3, 0x1103) == 0, "r6: bridge port 0x1103, port number 3, on mapper 0x1103");
	expect(filter84(0x1102, &f724, 1, 0x10) == 0, "r6: its filter {724}");
	expect(filter84(0x1103, second ? &f724 : &f12, 1, 0x10) == 0, "r6: the other port's filter");
	expect(ev171(0x0101, 2, 0x0101) == 0, "r6: P's ME 171");
	hexrow("f8 00 00 00 80 05 50 00 40 2f 00 00 00 08 16 a2", row);   /* MEO's VID 10 -> 724 row, padding 2 */
	row[8] = (u8)(0x40 | ((pad >> 4) & 0x3f));
	row[9] = (u8)(((pad & 0xf) << 4) | 0x0f);
	expect(ev_row(0x0101, row) == 0, "r6: P's row VID 10 -> 724 with its padding");
}

static void t_place_r6(void)
{
	struct omcid_intent none;
	struct omcid_ev_rowinfo ri;
	u8 key[16], kept[16];
	struct me *f;
	memset(&none, 0, sizeof none);
	r6_line(2, true);
	expect(compile(&none) > 0, "r6: compiled");
	hexrow("f8 00 00 00 80 05 50 00 00 0f 00 00 00 0f 00 00", kept);
	memcpy(key, kept, 16);
	expect(omcid_ev_row_find(0x0101, key, &ri) && ri.ours && !memcmp(ri.data, kept, 16),
	       "r6: P's row keeps VID 10 (pure pass: the OLT's treatment copies the priority) — W966 casea's");
	expect(mib_me_find(&M, 171, 0xF010) && mib_me_find(&M, 171, 0xF010)->data[0] == 1 &&
	       get_be16(mib_me_find(&M, 171, 0xF010)->data + 24) == 0x1102 && omcid_overlay_is_local(171, 0xF010),
	       "r6: a LOCAL ME 171, association 1 on mapper 0x1102");
	{
		u8 dis[16];
		hexrow("f8 00 00 00 f8 00 00 00 c0 0f 00 00 00 0f 00 00", dis);
		expect(omcid_ev_row_find(0xF010, dis, &ri) && !memcmp(ri.data, dis, 16), "r6: ... its untagged default discards");
		hexrow("f8 00 00 00 80 05 50 00 40 2f 00 00 00 08 16 a2", dis);
		expect(omcid_ev_row_find(0xF010, dis, &ri) && !memcmp(ri.data, dis, 16), "r6: ... and translates 10 -> 724");
	}
	f = mib_me_find(&M, 84, 0x1102);
	expect(f && f->data[25] == 2 && get_be16(f->data) == 10 && get_be16(f->data + 2) == 724,
	       "r6: the port's filter is {10, 724} (the egress filter tests the TREATED VID: W966 Q1a)");
	{
		u8 v[24];
		expect(olt_get(84, 0x1102, 1, v, 24) == 0 && get_be16(v) == 724 && get_be16(v + 2) == 0,
		       "r6: the OLT reads its own filter {724}");
	}
	expect(!strcmp(omcid_place_map()->svc[0].delivered, "yes") || omcid_place_map()->nsvc >= 1, "r6: a service in the map");
	/* mutant: the OLT's filters steer 724 already (one port takes it) -> nothing placed, the OLT's provisioning stands */
	r6_line(2, false);
	expect(compile(&none) == 0 && omcid_overlay_count() == 0, "r6 mutant: 724 reaches one port only -> nothing placed");
	/* mutant: padding 0 (G.988's value) -> no R6 */
	r6_line(0, true);
	expect(compile(&none) == 0 && omcid_overlay_count() == 0, "r6 mutant: padding 0 -> nothing placed");
	/* mutant: padding naming no port -> unknown, not placed */
	r6_line(9, true);
	expect(compile(&none) == 0 && omcid_place_map()->nunk == 1, "r6 mutant: padding 9 names no port -> unknown[]");
}
OMCID_UTEST(t_place_r6);

/* W986: an R6 row that strips the tag (padding 2, VID 10, one tag removed, none added) is reported, not realised — and its
 * service's OLT side is UNTAGGED: the Service Map writes olt_vid "untagged" (omcid_svc.c vid_json), which STATUS_SCHEMA §39
 * types int | "untagged" | null. The producer's own document for status_check.py: service_map.untagged_olt.json. */
static void t_svc_untagged_olt(void)
{
	struct omcid_intent none;
	static char doc[49152];
	const char *d;
	u8 row[16];
	memset(&none, 0, sizeof none);
	r6_line(2, true);
	hexrow("f8 00 00 00 80 05 50 00 40 2f 00 00 00 0f 00 00", row);   /* VID 10 -> untagged, padding 2 */
	expect(ev_row(0x0101, row) == 0, "svc untagged olt: P's row VID 10 -> untagged, padding 2");
	(void)compile(&none);
	d = omcid_svc_doc(doc, sizeof doc) ? doc : "";
	expect(strstr(d, "\"us\":[{\"router_vid\":10,\"olt_vid\":\"untagged\"") != NULL &&
	       strstr(d, "\"ds\":[{\"olt_vid\":\"untagged\",\"router_vid\":10}") != NULL,
	       "svc untagged olt: the service's us / ds read router 10 <-> OLT untagged");
	expect(omcid_place_map()->nconf >= 1 && omcid_place_map()->conf[0].rule == 6,
	       "svc untagged olt: the row is reported (R6), not realised");
#if !defined(__mips__)
	{
		const char *dir = getenv("OMCID_STATUS_JSON");
		if (dir && *dir) {
			char path[512];
			FILE *f;
			snprintf(path, sizeof path, "%s/service_map", dir);
			(void)mkdir(path, 0755);
			snprintf(path, sizeof path, "%s/service_map/service_map.untagged_olt.json", dir);
			f = fopen(path, "wb");
			expect(f && fputs(d, f) >= 0, "svc untagged olt: document written for status_check.py");
			if (f)
				fclose(f);
		}
	}
#endif
}
OMCID_UTEST(t_svc_untagged_olt);

/* the OLT-visible stream (upload, Get, MIB data sync, AVC / notifications) is byte-equal with and without the overlay */
static u8 g_up[2][64][32];
static u32 g_nup[2];
static void snap(int k, bool with)
{
	struct omcid_intent in;
	(void)omcid_svc_intent_parse("2007", "6:47", "4015", &in);
	fix(true);
	bridge(1);
	(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	(void)mib_me_create(&M, 11, 0x0101, NULL);
	(void)port(0x5901, 1, 1, 1, 0x0101);
	(void)ev171(0x5901, 2, 0x0101);
	if (with)
		(void)compile(&in);
	(void)mib_copy_ex(&C, &M);
	g_nup[k] = 0;
	for (u32 i = 0; mib_copy_at(&M, i) && g_nup[k] < 64; i++)
		memcpy(g_up[k][g_nup[k]++], mib_copy_at(&M, i), 32);
}

static void t_place_olt_view(void)
{
	u8 a[2][4][24], ds[2], n1[2];
	memset(a, 0, sizeof a);
	for (int k = 0; k < 2; k++) {
		u32 tx0;
		snap(k, k == 1);
		tx0 = K.total;
		(void)olt_get(47, 0x5901, 3, a[k][0], 1);
		(void)olt_get(47, 0x5901, 4, a[k][1], 2);
		(void)olt_get(171, 0x5901, 1, a[k][2], 1);
		(void)olt_get(171, 0x5901, 7, a[k][3], 2);
		ds[k] = mib_data_sync_get(&M);
		n1[k] = (u8)omcid_overlay_count();
		(void)tx0;
	}
	expect(n1[0] == 0 && n1[1] > 5, "view: the overlay is empty without the compile and full with it");
	expect(g_nup[0] == g_nup[1] && !memcmp(g_up[0], g_up[1], sizeof g_up[0]), "view: the MIB upload is byte-equal");
	for (u32 i = 0; i < g_nup[0] && i < g_nup[1]; i++)
		if (memcmp(g_up[0][i], g_up[1][i], 32)) {
			const struct mib_copy_entry *x = (const void *)g_up[0][i], *y = (const void *)g_up[1][i];
			SAY("  view: upload entry %u differs: %u:%04x mask %04x n %u / %u:%04x mask %04x n %u\n", (unsigned)i,
			    x->class_id, x->instance, x->attr_mask, x->nvalues, y->class_id, y->instance, y->attr_mask, y->nvalues);
			break;
		}
	expect(!memcmp(a[0], a[1], sizeof a[0]), "view: every Get of an overridden attribute answers the same bytes");
	expect(ds[0] == ds[1], "view: the MIB data sync is equal");
	/* mutant: the upload without the OLT's view (an override leaks) differs */
	{
		struct me *bp = mib_me_find(&M, 47, 0x5901);
		u8 save = bp->data[3];
		bool leak = false;
		bp->data[3] = 11;   /* effective = the override; the copy reads the OLT's view through omcid_overlay_olt_image */
		(void)mib_copy_ex(&C, &M);
		for (u32 i = 0; mib_copy_at(&M, i); i++)
			if (mib_copy_at(&M, i)->class_id == 47 && mib_copy_at(&M, i)->instance == 0x5901)
				leak = mib_copy_at(&M, i)->values[3] != 1;
		bp->data[3] = save;
		expect(!leak, "view: the upload reads the shadow, not me->data");
	}
}
OMCID_UTEST(t_place_olt_view);

/* the 802.1p mapper written before its GEM IW TPs exist: the compile re-runs its update once they do */
static void t_place_mapper_forward(void)
{
	u16 itp[8];
	u8 c[21];
	struct omcid_intent none;
	u32 pm = 0;
	memset(&none, 0, sizeof none);
	for (int mutant = 0; mutant < 2; mutant++) {
		fix(false);
		bridge(1);
		for (u32 i = 0; i < 8; i++)
			itp[i] = 0x8001;
		memset(c, 0, sizeof c);
		d1pm_content(c, 0xffff, itp, 0, 0, 0);
		expect(olt(OMCI_ACT_CREATE, 130, 0x1102, c, 21) == 0, "mapper: created first, pointing at 0x8001");
		mk_gem_pair(&C, &M, &K, 0x8001, 312, 6);
		(void)omci_map_index_get(&C, OMCI_MAP_DOT1PMAPPER, 0x1102, &pm);
		expect(rowget(&K, OMCID_GPE_TBL_PMAPPER, pm, 0, 0, 0xffu) != 6, "mapper: its row has no GEM yet (as stock2)");
		if (!mutant)
			(void)compile(&none);
		if (!mutant)
			expect(rowget(&K, OMCID_GPE_TBL_PMAPPER, pm, 0, 0, 0xffu) == 6 ||
			       rowget(&K, OMCID_GPE_TBL_PMAPPER, pm, 0, 8, 0xffu) == 6 ||
			       rowget(&K, OMCID_GPE_TBL_PMAPPER, pm, 1, 0, 0xffu) == 6,
			       "mapper: the compile re-ran its update: gpix 6 in the row");
		else
			expect(rowget(&K, OMCID_GPE_TBL_PMAPPER, pm, 0, 0, 0xffu) != 6,
			       "mapper mutant: without the compile the row stays empty");
	}
}
OMCID_UTEST(t_place_mapper_forward);

/* the tick: a placement write, then 1 s of quiet, compiles; frames meanwhile push it back; intent_set compiles at once */
static void t_svc_tick(void)
{
	struct omcid_intent none;
	memset(&none, 0, sizeof none);
	fix(true);
	omcid_svc_tick(&C, 100);
	expect(!omcid_place_map()->compiled, "tick: nothing written by the OLT yet: no compile");
	bridge(1);   /* a write to class 45 */
	omcid_svc_tick(&C, 200);
	omcid_svc_tick(&C, 1100);
	expect(!omcid_place_map()->compiled, "tick: 0.9 s after the OLT's write: no compile yet");
	(void)olt_get(47, 1, 3, NULL, 1);   /* any OLT frame pushes it back */
	omcid_svc_tick(&C, 1150);
	omcid_svc_tick(&C, 2100);
	expect(!omcid_place_map()->compiled, "tick: a frame at 1.15 s restarts the second");
	omcid_svc_tick(&C, 2200);
	expect(omcid_place_map()->compiled && omcid_place_map()->compiled_ms == 2200, "tick: 1 s of quiet -> one compile");
	omcid_svc_tick(&C, 9000);
	expect(omcid_place_map()->compiled_ms == 2200, "tick: never on a timer");
	(void)olt_get(47, 1, 3, NULL, 1);
	omcid_svc_tick(&C, 9100);
	omcid_svc_tick(&C, 11000);
	expect(omcid_place_map()->compiled_ms == 2200, "tick: a read alone compiles nothing");
	expect(omcid_svc_intent_set(&C, &none) == 0 && omcid_place_map()->compiled_ms == 0,
	       "tick: intent_set compiles at once (no clock in the test: compiled_ms 0)");
	{
		static char doc[16384];
		expect(omcid_svc_doc(doc, sizeof doc) > 0 && strstr(doc, "\"tool\":\"service_map\"") &&
		       strstr(doc, "\"router_point\":{\"class\":329,\"inst\":3585}"), "tick: the document names P");
	}
	{
		/* W1007: the header — updated_s (the compile's monotonic second) LAST, a number once compiled; pid from the daemon */
		static char doc[16384];
		u32 n;
		omcid_svc_set_pid(4321);
		n = omcid_svc_doc(doc, sizeof doc);
		expect(n > 0 && strstr(doc, "{\"tool\":\"service_map\",\"v\":1,\"pid\":4321,") && strstr(doc, ",\"updated_s\":") &&
		       !strstr(doc, "\"updated_s\":null") && doc[n - 2] == '}' && strstr(doc, "\"updated_s\":") > strstr(doc, "\"unknown\":"),
		       "header: pid as set, updated_s a number and the last member once compiled");
		omcid_svc_set_pid(0);
	}
}
OMCID_UTEST(t_svc_tick);

/* the local ids: the range no corpus MIB uses (port_scoping/tester_logs, every mib.json: W973 scan — the max OLT ids per class
 * are below 0xe200 or at 0xfffe / 0xffff); the roles' ids inside it */
static void t_place_local_ids(void)
{
	expect(OMCID_OV_LOCAL_LO == 0xF000u && OMCID_OV_LOCAL_HI == 0xF0FFu, "local ids: [0xF000, 0xF0FF]");
	expect(OMCID_OV_LOCAL_HI < 0xfffd && OMCID_OV_LOCAL_LO > 0xe10b, "local ids: clear of every id the corpus OLTs use");
}
OMCID_UTEST(t_place_local_ids);

/* R4 / TASKS #665: an ext-VLAN ME naming a VEIP the module lacks binds to its only VEIP — while none is bound by its own pointer */
static void t_place_veip_fallback(void)
{
	u8 v[2];
	fix(true);   /* the module's VEIP is 0x0e01 */
	bridge(0x0e01);
	(void)port(0x0e01, 0x0e01, 1, 11, 0x0e01);
	expect(ev171(0x0101, 10, 0x0101) == 0, "veip fallback: association 10 -> VEIP 0x0101 (absent) accepted");
	expect(rowget(&K, OMCID_GPE_TBL_LAN_PORT, 0, 3, 0, 0xffffffffu) != 0 ||
	       rowget(&K, OMCID_GPE_TBL_LAN_PORT, 0, 2, 0, 0xffffffffu) != 0, "veip fallback: the LAN port got its ext-VLAN");
	expect(olt_get(171, 0x0101, 7, v, 2) == 0 && get_be16(v) == 0x0101, "veip fallback: the OLT reads its own pointer");
	/* mutant: an exact binding first -> the second is refused (stock2's answer) */
	fix(true);
	bridge(0x0e01);
	(void)port(0x0e01, 0x0e01, 1, 11, 0x0e01);
	expect(ev171(0x0e01, 10, 0x0e01) == 0, "veip fallback mutant: the exact one first");
	expect(ev171(0x0101, 10, 0x0101) == OMCI_MR_PARAM_ERR, "veip fallback mutant: then the one naming 0x0101 is refused");
	/* mutant: two VEIPs -> no guess */
	fix(true);
	(void)mib_me_create(&M, 329, 0x0e02, NULL);
	expect(ev171(0x0101, 10, 0x0101) == OMCI_MR_PARAM_ERR, "veip fallback mutant: two VEIPs -> refused");
}
OMCID_UTEST(t_place_veip_fallback);

/* R5 (not built, W970 D5): its condition is said in the map's conflicts */
static bool r5_said(u16 other_vid)
{
	struct omcid_intent none;
	u16 v500 = 500;
	memset(&none, 0, sizeof none);
	fix(true);
	(void)mib_me_create(&M, 11, 0x0101, NULL);
	(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	bridge(0x0e01);
	bridge(0x0101);
	(void)port(0x0e01, 0x0e01, 1, 11, 0x0e01);
	mk_gem_pair(&C, &M, &K, 0x0107, 0x107, 3);
	(void)port(0xe102, 0x0e01, 2, 5, 0x0107);
	(void)filter84(0xe102, &v500, 1, 0x10);
	(void)port(0x0101, 0x0101, 1, 1, 0x0101);
	mk_gem_pair(&C, &M, &K, 0x0108, 0x108, 4);
	(void)port(0x1102, 0x0101, 2, 5, 0x0108);
	(void)filter84(0x1102, &other_vid, 1, 0x10);
	(void)compile(&none);
	for (u32 i = 0; i < omcid_place_map()->nconf; i++)
		if (omcid_place_map()->conf[i].rule == 5)
			return true;
	return false;
}

static void t_place_r5(void)
{
	expect(r5_said(400), "r5: the UNI-1 bridge carries VID 400 the VEIP bridge lacks -> said (not built)");
	expect(!r5_said(500), "r5 mutant: the other bridge's VIDs are all in P's -> nothing said");
}
OMCID_UTEST(t_place_r5);

/* R7 on a Huawei OLT that makes no ME 171 (Micallan 10-28: bridge 0, port 4 on PPTP 0x0101, tvlan 307:307,3987:3987,3988:3988):
 * the LOCAL ME 171 at P carries the three rows (his unit's own read-back, made by the assistant's rule file, held them) */
static void t_place_r7_hwtc(void)
{
	struct omcid_intent in;
	u8 row[16];
	struct omcid_ev_rowinfo ri;
	static const u8 hwtc[4] = { 'H', 'W', 'T', 'C' };
	fix(false);
	omcid_olt_vendor_set(hwtc);
	omcid_omcc_version_set(0x86);   /* his omcc_version 134 */
	bridge(0);
	expect(port(4, 0, 4, 1, 0x0101) == 0, "r7 hwtc: the port at P in bridge 0");
	(void)omcid_svc_intent_parse(NULL, "307:307,3987:3987,3988:3988", NULL, &in);
	expect(compile(&in) > 0, "r7 hwtc: compiled");
	for (u32 i = 0; i < omcid_place_map()->nconf; i++)
		SAY("  r7 hwtc conflict: %s\n", omcid_place_map()->conf[i].text);
	vi_row_tvlan(3988, 8, 3988, 8, row);
	expect(mib_me_find(&M, 171, OMCID_OV_LOCAL_LO) && omcid_ev_row_find(OMCID_OV_LOCAL_LO, row, &ri) &&
	       !memcmp(ri.data, row, 16), "r7 hwtc: the LOCAL ME 171 at P holds 3988:3988");
	/* ...but his OLT sets the PPTP's VLAN operation with ME 78 (association 10 -> PPTP 0x0101): its rows stand */
	fix(false);
	omcid_olt_vendor_set(hwtc);
	bridge(0);
	(void)port(4, 0, 4, 1, 0x0101);
	{
		u8 c[7] = { 0, 0, 0, 0, 10, 0x01, 0x01 };   /* US mode 0, TCI 0, DS mode 0, association 10, PPTP 0x0101 */
		expect(olt(OMCI_ACT_CREATE, 78, 0x0101, c, 7) == 0, "r7 me78: the OLT's ME 78 on the PPTP");
	}
	(void)compile(&in);
	expect(!mib_me_find(&M, 171, OMCID_OV_LOCAL_LO) && omcid_overlay_count() == 0 && omcid_place_map()->nconf >= 1 &&
	       omcid_place_map()->conf[0].rule == 7, "r7 me78: no LOCAL ME 171 beside the OLT's ME 78; said");
}
OMCID_UTEST(t_place_r7_hwtc);

/* ====================================================================== W979: what the OLT provisioned per GEM port */
/* attribute n of an ME's store (big-endian, the class's own layout) — a template-style record, as mk_gem_pair makes its QoS */
static void me_set(u16 cls, u16 inst, u8 n, u32 v)
{
	struct me *me = mib_me_find(&M, cls, inst);
	if (!me)
		me = mib_me_create(&M, cls, inst, NULL);
	for (u8 i = 0; me && me->cls && i < me->cls->nattr; i++)
		if (me->cls->attrs[i].number == n)
			for (u8 k = 0; k < me->cls->attrs[i].size; k++)
				me->data[me->cls->attrs[i].offset + k] = (u8)(v >> (8u * (me->cls->attrs[i].size - 1u - k)));
}

/* a mapper service whose p-bits 0-3 select GEM 312 (CTP 0x8001) and 4-7 GEM 313 (CTP 0x8002), both on T-CONT 1 (Alloc-ID
 * 1024); GEM 312 upstream through queue 0x8003 (priority 3, on the weighted scheduler 0xff00) with a 10 / 20 Mbit/s descriptor;
 * T-CONT 2 has an Alloc-ID (1025) and no service; T-CONT 3 has none */
static void qos_line(void)
{
	u16 itp[8];
	u8 c[21];
	fix(false);
	bridge(0x0101);
	(void)port(0x0101, 0x0101, 1, 1, 0x0101);
	mk_gem_pair(&C, &M, &K, 0x8001, 312, 6);
	mk_gem_pair(&C, &M, &K, 0x8002, 313, 7);
	for (u32 i = 0; i < 8; i++)
		itp[i] = i < 4 ? 0x8001 : 0x8002;
	memset(c, 0, sizeof c);
	d1pm_content(c, 0xffff, itp, 0, 0, 0);
	expect(olt(OMCI_ACT_CREATE, 130, 0x1102, c, 21) == 0, "svc qos: mapper 0x1102");
	expect(port(0x1102, 0x0101, 2, 3, 0x1102) == 0, "svc qos: bridge port 0x1102 on the mapper");
	mk_gem_pair(&C, &M, &K, 0x8004, 400, 8);
	expect(port(0x1104, 0x0101, 4, 5, 0x8004) == 0, "svc qos: bridge port 0x1104 on GEM IW TP 0x8004 (no mapper)");
	me_set(256, 0, 4, 0);   /* priority controlled: ME 268 attr 4 names a queue (the test base's ONU-G says 1) */
	me_set(262, 1, 1, 1024);
	me_set(262, 2, 1, 1025);
	me_set(262, 3, 1, 0x00ff);
	me_set(278, 0xff00, 3, 2);
	me_set(277, 0x8003, 6, 0x00010003);
	me_set(277, 0x8003, 8, 7);
	me_set(280, 5, 1, 1250000);
	me_set(280, 5, 2, 2500000);
	me_set(268, 0x8001, 4, 0x8003);
	me_set(268, 0x8001, 5, 5);
}

static const char *qos_doc(void)
{
	static char doc[49152];
	struct omcid_intent none;
	memset(&none, 0, sizeof none);
	memset(doc, 0, sizeof doc);
	(void)compile(&none);
	return omcid_svc_doc(doc, sizeof doc) ? doc : "";
}

static void t_svc_qos(void)
{
	const char *d;
	qos_line();
	d = qos_doc();
	if (getenv("SVC_QOS_SHOW"))
		SAY("%s\n", d);
	expect(strstr(d, "\"gems\":[312,313],\"gem_ports\":[{\"id\":312,\"ctp\":32769,\"direction\":\"both\","
			 "\"tcont\":{\"inst\":1,\"alloc_id\":1024},\"pbits\":[0,1,2,3],"
			 "\"queue\":{\"inst\":32771,\"priority\":3,\"weight\":7,\"policy\":\"weighted\"},"
			 "\"rate_up\":{\"cir\":1250000,\"pir\":2500000},\"rate_down\":null}") != NULL,
	       "svc qos: GEM 312 — its T-CONT, p-bits, queue and upstream rates");
	expect(strstr(d, "{\"id\":313,\"ctp\":32770,\"direction\":\"both\",\"tcont\":{\"inst\":1,\"alloc_id\":1024},"
			 "\"pbits\":[4,5,6,7],\"queue\":null,\"rate_up\":null,\"rate_down\":null}") != NULL,
	       "svc qos: GEM 313 — no queue / descriptor named: null");
	expect(strstr(d, "\"gems\":[400],\"gem_ports\":[{\"id\":400,\"ctp\":32772,\"direction\":\"both\","
			 "\"tcont\":{\"inst\":1,\"alloc_id\":1024},\"pbits\":[],\"queue\":null,") != NULL,
	       "svc qos: a service on a GEM IW TP: its GEM port, p-bits [] (no mapper)");
	expect(strstr(d, "\"tconts\":[{\"inst\":2,\"alloc_id\":1025,\"gems\":[]}]") != NULL,
	       "svc qos: tconts[] = the Alloc-ID'd T-CONT no service uses (not T-CONT 1, not the unassigned 3)");
#if !defined(__mips__)
	{
		/* the producer's own document for status_check.py (make test-status-json, STATUS_SCHEMA §39): this line with a local
		 * intent too, so `local` carries every member */
		const char *dir = getenv("OMCID_STATUS_JSON");
		if (dir && *dir) {
			static char doc[49152];
			struct omcid_intent in;
			char path[512];
			FILE *f;
			(void)omcid_svc_intent_parse("2007", "6@3:47,30:u", "4015", &in);
			(void)compile(&in);
			d = omcid_svc_doc(doc, sizeof doc) ? doc : "";
			expect(strstr(d, "\"untag\":{") && strstr(d, "\"tvlan\":[{") && strstr(d, "\"gem_ports\":[{"),
			       "svc qos: the status-json document carries the intent and the GEM ports");
			snprintf(path, sizeof path, "%s/service_map", dir);
			(void)mkdir(path, 0755);
			snprintf(path, sizeof path, "%s/service_map/service_map.json", dir);
			f = fopen(path, "wb");
			expect(f && fputs(d, f) >= 0, "svc qos: document written for status_check.py");
			if (f)
				fclose(f);
			snprintf(path, sizeof path, "%s/service_map/service_map.canaries", dir);
			if ((f = fopen(path, "wb")) != NULL) {
				fputs("CANARY-SERVICE-MAP-W979\n", f);   /* nothing secret is in the map: a value that must never appear */
				fclose(f);
			}
		}
	}
#endif
	/* mutant: traffic management option 1 (rate controlled) -> ME 268 attr 4 names a T-CONT, not a queue */
	qos_line();
	me_set(256, 0, 4, 1);
	expect(strstr(qos_doc(), "\"pbits\":[0,1,2,3],\"queue\":null,\"rate_up\":{") != NULL,
	       "svc qos mutant: rate-controlled -> GEM 312 has no queue");
	/* mutant: T-CONT 1 loses its Alloc-ID -> alloc_id null, and it is not listed apart (it has no Alloc-ID) */
	qos_line();
	me_set(262, 1, 1, 0xffff);
	d = qos_doc();
	expect(strstr(d, "\"tcont\":{\"inst\":1,\"alloc_id\":null}") && strstr(d, "\"tconts\":[{\"inst\":2,"),
	       "svc qos mutant: no Alloc-ID on T-CONT 1 -> alloc_id null");
	/* mutant: a GEM port on T-CONT 2 outside every service; p-bit 7 names no GEM IW TP */
	qos_line();
	me_set(268, 0x8009, 1, 401);
	me_set(268, 0x8009, 2, 2);
	me_set(130, 0x1102, 9, 0x7777);   /* p-bit 7: a GEM IW TP the MIB lacks */
	d = qos_doc();
	expect(strstr(d, "\"tconts\":[{\"inst\":2,\"alloc_id\":1025,\"gems\":[401]}]") != NULL,
	       "svc qos mutant: a GEM port outside every service is listed on its T-CONT");
	expect(strstr(d, "\"pbits\":[4,5,6]") != NULL, "svc qos mutant: p-bit 7 names nothing -> GEM 313 has p-bits 4-6");
	/* mutant: before the compile the document lists no T-CONT */
	fix(false);
	{
		static char doc[4096];
		expect(omcid_svc_doc(doc, sizeof doc) && strstr(doc, "\"tconts\":[]"), "svc qos: before the compile, tconts []");
	}
}
OMCID_UTEST(t_svc_qos);

/* ====================================================================== W995: the Service Map's measured gaps (W991) */
static const char *svc_doc_now(void)
{
	static char doc[49152];
	memset(doc, 0, sizeof doc);
	return omcid_svc_doc(doc, sizeof doc) ? doc : "";
}

static const struct omcid_pl_svc *svc_by(u16 me47)
{
	for (u32 i = 0; i < omcid_place_map()->nsvc; i++)
		if (!omcid_place_map()->svc[i].unbridged && omcid_place_map()->svc[i].me47 == me47)
			return &omcid_place_map()->svc[i];
	return NULL;
}

static void svc_doc_write(const char *name, const char *d)
{
#if !defined(__mips__)
	const char *dir = getenv("OMCID_STATUS_JSON");
	if (dir && *dir) {
		char path[512];
		FILE *f;
		snprintf(path, sizeof path, "%s/service_map", dir);
		(void)mkdir(path, 0755);
		snprintf(path, sizeof path, "%s/service_map/%s", dir, name);
		f = fopen(path, "wb");
		expect(f && fputs(d, f) >= 0, "svc: document written for status_check.py");
		if (f)
			fclose(f);
	}
#else
	(void)name; (void)d;
#endif
}

/* a PPTP router point in bridge 0x0101 (its port 0x0101, port number 1) and a mapper port 0x1102 (port number 2) on GEM 312
 * whose filter lists `vids` (n 0 = no ME 84); P's ME 171 0x0101 with `row` (NULL = none) */
static void w995_line(const u16 *vids, u8 n, const u8 *row)
{
	u16 itp[8];
	u8 c[21];
	fix(false);
	bridge(0x0101);
	expect(port(0x0101, 0x0101, 1, 1, 0x0101) == 0, "w995: the UNI port at P");
	mk_gem_pair(&C, &M, &K, 0x8001, 312, 6);
	for (u32 i = 0; i < 8; i++)
		itp[i] = 0x8001;
	memset(c, 0, sizeof c);
	d1pm_content(c, 0xffff, itp, 0, 0, 0);
	expect(olt(OMCI_ACT_CREATE, 130, 0x1102, c, 21) == 0, "w995: mapper 0x1102");
	expect(port(0x1102, 0x0101, 2, 3, 0x1102) == 0, "w995: bridge port 0x1102 on the mapper");
	if (n)
		expect(filter84(0x1102, vids, n, 0x10) == 0, "w995: its filter");
	if (row) {
		expect(ev171(0x0101, 2, 0x0101) == 0, "w995: P's ME 171");
		expect(ev_row(0x0101, row) == 0, "w995: P's row");
	}
}

/* G4: R6 runs its single-port test BEFORE its row-shape test. sudo CIG's row: untagged frames of ethertype 4 get VID 100
 * (priority from DSCP), padding 2 = the only unicast port, whose filter carries 100 -> delivered as the OLT made it, no
 * conflict. Mutant: a second unicast port takes 100 too -> the shape test runs and reports it (not a single-tag translation) */
static void t_place_r6_single_port_first(void)
{
	struct omcid_intent none;
	u16 v100 = 100;
	u8 row[16];
	memset(&none, 0, sizeof none);
	hexrow("f8 00 00 00 f0 32 50 04 00 2f 00 00 00 0a 03 22", row);   /* sudo_cig, its 10-24 recording #7480 burst */
	w995_line(&v100, 1, row);
	(void)compile(&none);
	expect(omcid_place_map()->nconf == 0 && omcid_overlay_count() == 0,
	       "g4: an untagged-by-ethertype row naming the only port that carries its VID -> no conflict, nothing placed");
	expect(svc_by(0x1102) && !strcmp(svc_by(0x1102)->delivered, "yes") && svc_by(0x1102)->nus == 2 &&
	       svc_by(0x1102)->us[0].router_vid == OMCID_PL_VID_UNTAGGED && svc_by(0x1102)->us[0].olt_vid == 100 &&
	       svc_by(0x1102)->us[1].router_vid == 100 && svc_by(0x1102)->us[1].olt_vid == 100 && svc_by(0x1102)->nds == 1,
	       "g4: ... its service carries untagged <-> 100 (and, W998 G7, tagged 100 upstream through P's default rule)");
	/* mutant: a second mapper port that takes 100 */
	w995_line(&v100, 1, row);
	{
		u16 itp[8];
		u8 c[21];
		mk_gem_pair(&C, &M, &K, 0x8005, 316, 7);
		for (u32 i = 0; i < 8; i++)
			itp[i] = 0x8005;
		memset(c, 0, sizeof c);
		d1pm_content(c, 0xffff, itp, 0, 0, 0);
		(void)olt(OMCI_ACT_CREATE, 130, 0x1103, c, 21);
		(void)port(0x1103, 0x0101, 3, 3, 0x1103);
		(void)filter84(0x1103, &v100, 1, 0x10);
	}
	(void)compile(&none);
	expect(omcid_place_map()->nconf == 1 && omcid_place_map()->conf[0].rule == 6 && omcid_overlay_count() == 0,
	       "g4 mutant: 100 reaches two ports -> the shape test reports the row (R6, not realised)");
}
OMCID_UTEST(t_place_r6_single_port_first);

/* G3: a bridge whose only UNI-side port is on a PPTP the module lacks (anime4000's UNI-1 bridge on a VEIP layout): its service
 * is `no` with absent_uni; mutant: the module has that PPTP -> the plain "no port at the router point" */
static void absent_line(bool have_pptp)
{
	u16 v400 = 400;
	fix(true);
	if (have_pptp)
		(void)mib_me_create(&M, 11, 0x0101, NULL);
	bridge(0x0e01);
	bridge(0x0101);
	(void)port(0x0e01, 0x0e01, 1, 11, 0x0e01);
	mk_gem_pair(&C, &M, &K, 0x0107, 0x107, 3);
	(void)port(0xe102, 0x0e01, 2, 5, 0x0107);
	(void)port(0x0101, 0x0101, 1, 1, 0x0101);
	mk_gem_pair(&C, &M, &K, 0x0108, 0x108, 4);
	(void)port(0x1102, 0x0101, 2, 5, 0x0108);
	(void)filter84(0x1102, &v400, 1, 0x10);
}

static void t_svc_absent_uni(void)
{
	struct omcid_intent none;
	const struct omcid_pl_svc *s;
	memset(&none, 0, sizeof none);
	absent_line(false);
	(void)compile(&none);
	s = svc_by(0x1102);
	expect(s && s->absent_uni && !strcmp(s->delivered, "no") && strstr(s->why, "UNI 0x0101, which this module does not have"),
	       "g3: the service of UNI 0x0101 (no such PPTP) -> no, absent_uni, said");
	expect(svc_by(0xe102) && !svc_by(0xe102)->absent_uni, "g3: the router point's own service is not absent_uni");
	expect(strstr(svc_doc_now(), "\"absent_uni\":true") != NULL, "g3: the document carries absent_uni");
	absent_line(true);
	(void)compile(&none);
	s = svc_by(0x1102);
	expect(s && !s->absent_uni && !strcmp(s->delivered, "no") && strstr(s->why, "holds no port at the router point"),
	       "g3 mutant: the module has PPTP 0x0101 -> not absent_uni, the plain why");
}
OMCID_UTEST(t_svc_absent_uni);

/* G2: a downstream broadcast GEM port (GEM IW TP interworking option 6): no upstream; downstream the row VIDs its filter
 * admits. Mutant: its filter admits none of them -> no */
static void bcast_line(const u16 *bvid, u8 bn, bool no_row)
{
	u16 v100 = 100;
	u8 row[16];
	struct omcid_vid_map tv;
	memset(&tv, 0, sizeof tv);
	tv.from_vid = 100;
	tv.from_pcp = -1;
	tv.to_vid = 100;
	tv.to_pcp = -1;
	(void)omcid_place_row_tvlan(&tv, row);   /* VID 100 <-> 100, the priority copied */
	w995_line(&v100, 1, no_row ? NULL : row);
	if (no_row)   /* sudo's scrubbed reports: P's ME 171 with its default rows only (W998: no ME 171 at all is G6's case) */
		expect(ev171(0x0101, 2, 0x0101) == 0, "g2: P's ME 171, no OLT row");
	/* W998: P's single-tagged default discards (as most OLTs set it): what reaches the port is P's rows only (G7 is
	 * t_svc_default's) */
	hexrow("f8 00 00 00 e8 00 00 00 c0 0f 00 00 00 0f 00 00", row);
	expect(ev_row(0x0101, row) == 0, "g2: P's single-tagged default discards");
	mk_gem_pair(&C, &M, &K, 0x8009, 4094, 9);
	me_set(266, 0x8009, 2, 6);               /* interworking option 6: downstream broadcast */
	expect(port(0x110b, 0x0101, 11, 5, 0x8009) == 0, "g2: bridge port 0x110b on the broadcast GEM IW TP");
	if (bn)
		(void)filter84(0x110b, bvid, bn, 0x10);
}

static void t_svc_broadcast(void)
{
	struct omcid_intent none;
	const struct omcid_pl_svc *s;
	u16 v200 = 200;
	memset(&none, 0, sizeof none);
	bcast_line(NULL, 0, false);
	(void)compile(&none);
	s = svc_by(0x110b);
	if (getenv("W995_SHOW"))
		SAY("%s\n", svc_doc_now());
	expect(s && !strcmp(s->role, "broadcast") && s->nus == 0 && s->nds == 1 && s->ds[0].olt_vid == 100 &&
	       s->ds[0].router_vid == 100 && !strcmp(s->delivered, "yes"),
	       "g2: the broadcast port: us [], ds 100 -> 100, yes (judged downstream only)");
	expect(svc_by(0x1102) && svc_by(0x1102)->nus == 1 && !strcmp(svc_by(0x1102)->delivered, "yes") &&
	       strstr(svc_doc_now(), "\"absent_uni\":false,\"igmp\":null"),
	       "g2: the unicast service is unchanged (its igmp null)");
	bcast_line(&v200, 1, false);
	(void)compile(&none);
	s = svc_by(0x110b);
	expect(s && s->nus == 0 && s->nds == 0 && !strcmp(s->delivered, "no") && strstr(s->why, "admits none"),
	       "g2 mutant: its filter {200} admits none of P's VLANs -> no");
	bcast_line(NULL, 0, true);
	(void)compile(&none);
	s = svc_by(0x110b);
	expect(s && s->nds == 0 && !strcmp(s->delivered, "unknown"),
	       "g2 mutant: P has no VLAN row (sudo's scrubbed reports) -> unknown, never no");
}
OMCID_UTEST(t_svc_broadcast);

/* G1: multicast. ME 309 `prof` (IGMPv2, upstream control us, downstream control ds / TCI), its dynamic ACL one row on `acl_vid`
 * (< 0 = none), ME 310 on the router's bridge port 0x0101 (unless no_sub) naming `sub_prof`; the multicast GEM IW TP 0x0001 on
 * GEM 4095, on bridge port 0x01ff (port number 31) unless unbridged; the multicast port's filter `mvid` (0 = none) */
static void mc_line(u8 us, u8 ds, u16 ds_tci, int acl_vid, bool no_sub, u16 sub_prof, bool unbridged, u16 mvid)
{
	u8 c[32];
	fix(false);
	bridge(0x0101);
	expect(port(0x0101, 0x0101, 1, 1, 0x0101) == 0, "mc: the UNI port at P");
	mk_gem_pair(&C, &M, &K, 0x8010, 4095, 10);
	memset(c, 0, sizeof c);
	set_be16(c, 0x8010);                  /* 281: GEM port network CTP 0x8010, interworking option 0 */
	expect(olt(OMCI_ACT_CREATE, 281, 0x0001, c, 11) == 0, "mc: the multicast GEM IW TP 0x0001");
	if (!unbridged)
		expect(port(0x01ff, 0x0101, 31, 6, 0x0001) == 0, "mc: bridge port 0x01ff on it (TP type 6)");
	if (mvid)
		(void)filter84(0x01ff, &mvid, 1, 0x10);
	(void)omci_api_ani_exception_meter_create(&C);
	memset(c, 0, sizeof c);               /* 309 Create: attrs 1-6, 10-13, 16 in number order (26 B) */
	c[0] = 2;
	set_be16(c + 3, 0x0064);
	c[5] = us;
	c[10] = 2;
	c[23] = ds;
	set_be16(c + 24, ds_tci);
	expect(olt(OMCI_ACT_CREATE, 309, 0x0001, c, 26) == 0, "mc: ME 309 0x0001");
	if (acl_vid >= 0) {
		u8 r[26];
		memset(r, 0, sizeof r);
		set_be16(r, 0x8000 >> 6);           /* attr 7 (dynamic ACL) */
		r[2] = 0x40; r[3] = 1;              /* write, key 1 */
		set_be16(r + 4, 4095);
		set_be16(r + 6, (u16)acl_vid);
		set_be32(r + 12, 0xe0000001u);
		set_be32(r + 16, 0xefffffffu);
		expect(olt(OMCI_ACT_SET, 309, 0x0001, r, 26) == 0, "mc: one dynamic ACL row");
	}
	if (!no_sub) {
		memset(c, 0, sizeof c);           /* 310 Create: attrs 1-5 (10 B) */
		set_be16(c + 1, sub_prof);
		expect(olt(OMCI_ACT_CREATE, 310, 0x0101, c, 10) == 0, "mc: ME 310 on the router's bridge port");
	}
}

static const struct omcid_pl_svc *svc_mc(void)
{
	for (u32 i = 0; i < omcid_place_map()->nsvc; i++)
		if (omcid_place_map()->svc[i].mc)
			return &omcid_place_map()->svc[i];
	return NULL;
}

static void t_svc_multicast(void)
{
	struct omcid_intent none;
	const struct omcid_pl_svc *s;
	const char *d;
	memset(&none, 0, sizeof none);
	/* the household / CIG shape: downstream control 1 (strip), one ACL row on VID 99 */
	mc_line(0, 1, 0, 99, false, 1, false, 0);
	(void)compile(&none);
	s = svc_mc();
	expect(s && !strcmp(s->delivered, "yes") && s->igmp.has_sub && s->igmp.sub == 0x0101 && s->igmp.has_prof &&
	       s->igmp.prof_cls == 309 && s->igmp.prof_inst == 1 && s->igmp.version == 2 && s->igmp.groups == 1,
	       "g1: a subscriber on the router's port with its profile -> yes, igmp described");
	expect(s && s->nds == 1 && s->ds[0].olt_vid == 99 && s->ds[0].router_vid == OMCID_PL_VID_UNTAGGED && s->nus == 1 &&
	       s->us[0].router_vid == OMCID_PL_VID_ANY && s->us[0].olt_vid == OMCID_PL_VID_ANY,
	       "g1: downstream OLT 99 -> untagged (control 1); joins as sent (control 0)");
	d = svc_doc_now();
	if (getenv("W995_SHOW"))
		SAY("%s\n", d);
	expect(strstr(d, "\"igmp\":{\"subscriber\":257,\"profile\":{\"class\":309,\"inst\":1},\"version\":2,\"us_ctrl\":0,"
			 "\"ds_ctrl\":1,\"groups\":1}") && strstr(d, "\"ds\":[{\"olt_vid\":99,\"router_vid\":\"untagged\"}]") &&
	       strstr(d, "\"us\":[{\"router_vid\":\"any\",\"olt_vid\":\"any\",\"pcp\":null}]"),
	       "g1: the document: igmp{}, ds, us");
	svc_doc_write("service_map.multicast.json", d);
	/* the MEO shape: control 3 (replace TCI: PCP 5 VID 12), ACL VID 0 (untagged flow), the multicast port's filter {724} */
	mc_line(0, 3, 0xa00c, 0, false, 1, false, 724);
	(void)compile(&none);
	s = svc_mc();
	expect(s && !strcmp(s->delivered, "yes") && s->nds == 2 && s->ds[0].olt_vid == OMCID_PL_VID_UNTAGGED &&
	       s->ds[0].router_vid == 12 && s->ds[1].olt_vid == 724 && s->ds[1].router_vid == 12,
	       "g1 meo: downstream untagged and 724 -> router VID 12 (control 3)");
	/* the joins tagged: upstream control 1 adds the TCI 0x0064 (VID 100, PCP 0) */
	mc_line(1, 0, 0, -1, false, 1, false, 0);
	(void)compile(&none);
	s = svc_mc();
	expect(s && s->nus == 1 && s->us[0].olt_vid == 100 && s->us[0].pcp == 0 && s->nds == 1 &&
	       s->ds[0].olt_vid == OMCID_PL_VID_ANY && s->ds[0].router_vid == OMCID_PL_VID_ANY,
	       "g1: upstream control 1 -> joins to VID 100; no ACL row, no filter -> downstream any -> any");
	/* G1b: control 6 is realised as control 3 — the map says what omcid does */
	mc_line(0, 6, 0x0020, 99, false, 1, false, 0);
	(void)compile(&none);
	s = svc_mc();
	expect(s && s->ds[0].router_vid == 32 && strstr(s->why, "control 6, realised as control 3"),
	       "g1b: downstream control 6 -> VID 32 as control 3, and said");
	/* no subscriber: the OLT set up no IGMP for this module (the ZTE / Daniil shape) */
	mc_line(0, 1, 0, 99, true, 1, false, 0);
	(void)compile(&none);
	s = svc_mc();
	expect(s && !strcmp(s->delivered, "no") && !s->igmp.has_sub && strstr(s->why, "no multicast subscriber (ME 310)"),
	       "g1 mutant: no ME 310 on the router's port -> no, said");
	expect(strstr(svc_doc_now(), "\"igmp\":{\"subscriber\":null,\"profile\":null,\"version\":null,\"us_ctrl\":null,"
				     "\"ds_ctrl\":null,\"groups\":0}") != NULL, "g1 mutant: igmp members null");
	/* a subscriber naming a profile that does not exist */
	mc_line(0, 1, 0, 99, false, 7, false, 0);
	(void)compile(&none);
	s = svc_mc();
	expect(s && !strcmp(s->delivered, "no") && s->igmp.has_sub && !s->igmp.has_prof &&
	       strstr(s->why, "names no multicast operations profile"), "g1 mutant: its profile 7 does not exist -> no");
	/* a ZTE ME 65282 of the profile's id: the downstream tags are its */
	mc_line(0, 1, 0, 99, false, 1, false, 0);
	(void)mib_me_create(&M, 65282, 0x0001, NULL);
	(void)compile(&none);
	s = svc_mc();
	expect(s && s->igmp.zte && s->igmp.ds_ctrl == 0 && s->ds[0].router_vid == OMCID_PL_VID_NULL && strstr(s->why, "65282"),
	       "g1: a ZTE ME 65282 of the profile's id sets the downstream tags (router VID not established)");
	/* the ALCL shape: the multicast GEM IW TP on no bridge port -> its own service mc:0x0001, unknown */
	mc_line(0, 1, 0, 99, false, 1, true, 0);
	(void)compile(&none);
	s = svc_mc();
	d = svc_doc_now();
	expect(s && s->unbridged && s->tp_inst == 1 && !strcmp(s->delivered, "unknown") && s->ngem == 1 && s->gem[0].id == 4095 &&
	       strstr(d, "{\"id\":\"mc:0x0001\",\"bridge\":null,\"ani\":{\"me47\":null,\"port_num\":null,\"class\":281,\"inst\":1}"),
	       "g1: a multicast GEM port on no bridge -> service mc:0x0001, unknown");
	svc_doc_write("service_map.mc_unbridged.json", d);
}
OMCID_UTEST(t_svc_multicast);

/* G8: a placed management VLAN is delivered only when an ANI port of P's bridge carries it. Mutants: the filter lists it ->
 * true; no ME 134 (not placed) -> null */
static void t_place_mgmt_delivered(void)
{
	struct omcid_intent in;
	u16 f[2] = { 47, 4015 };
	(void)omcid_svc_intent_parse(NULL, NULL, "4015", &in);
	w995_line(f, 1, NULL);
	(void)compile(&in);
	expect(omcid_place_map()->mgmt_placed && omcid_place_map()->mgmt_delivered == 0 &&
	       strstr(svc_doc_now(), "\"mgmt_vid\":4015,\"mgmt_delivered\":false"),
	       "g8: placed, but the only ANI port's filter {47} lacks 4015 -> mgmt_delivered false");
	w995_line(f, 2, NULL);
	(void)compile(&in);
	expect(omcid_place_map()->mgmt_delivered == 1, "g8 mutant: the filter {47, 4015} carries it -> true");
	w995_line(f, 0, NULL);
	(void)compile(&in);
	expect(omcid_place_map()->mgmt_delivered == 1, "g8 mutant: no filter (every VID) -> true");
	w995_line(f, 1, NULL);
	(void)mib_me_delete(&M, 134, 0);
	(void)compile(&in);
	expect(!omcid_place_map()->mgmt_placed && omcid_place_map()->mgmt_delivered == -1 &&
	       strstr(svc_doc_now(), "\"mgmt_delivered\":null"), "g8 mutant: not placed (no ME 134) -> null (conflicts[] says why)");
}
OMCID_UTEST(t_place_mgmt_delivered);

/* G9: a write of a class only the GEM ports' description reads (T-CONT 262, traffic descriptor 280, …) compiles again;
 * mutant: a class the compile does not read (ONU data 2) does not */
static void t_svc_trigger_classes(void)
{
	u8 c[4];
	static const u16 cls[] = { 256, 262, 277, 278, 280, 65282, 65531 };
	fix(false);
	bridge(0x0101);
	omcid_svc_tick(&C, 100);
	omcid_svc_tick(&C, 1200);
	expect(omcid_place_map()->compiled && omcid_place_map()->compiled_ms == 1200, "g9: the first compile");
	set_be16(c, 0x8000);
	set_be16(c + 2, 1025);
	(void)olt(OMCI_ACT_SET, 262, 1, c, 4);   /* T-CONT 1's Alloc-ID */
	omcid_svc_tick(&C, 1300);
	omcid_svc_tick(&C, 2400);
	expect(omcid_place_map()->compiled_ms == 2400, "g9: an OLT Set of ME 262 -> a compile after 1 s of quiet");
	c[2] = 1;
	(void)olt(OMCI_ACT_SET, 2, 0, c, 3);      /* ONU data: MIB data sync */
	omcid_svc_tick(&C, 2500);
	omcid_svc_tick(&C, 3600);
	expect(omcid_place_map()->compiled_ms == 2400, "g9 mutant: a Set of ME 2 compiles nothing");
	for (u32 i = 0; i < ARRAY_LEN(cls); i++) {
		u32 t = 4000u + 2000u * i;
		omcid_svc_olt_frame(cls[i], OMCI_ACT_SET);
		omcid_svc_tick(&C, t);
		omcid_svc_tick(&C, t + 1100);
		expect(omcid_place_map()->compiled_ms == t + 1100, "g9: every class the description reads is a trigger");
	}
}
OMCID_UTEST(t_svc_trigger_classes);

/* ======================================================================================= W998: W991 G6 G7 G11 G5 G10 */
/* Micallan-stable's shape (its Huawei OLT, 10-28): a PPTP router point whose bridge port 0x0004 (port number 4) filters
 * `lan` (n 0 = no ME 84), three GEM IW TP ports 0x0001-0x0003 (GEM 397 / 909 / 1165) each filtering its own VID of `ani`
 * (nani 0 = no ME 84 on them), forward operation `op`; no ME 171 */
static void open_line(const u16 *lan, u8 nlan, const u16 *ani, u8 nani, u8 op)
{
	static const u16 gem[3] = { 397, 909, 1165 };
	fix(false);
	bridge(0x0000);
	for (u16 i = 0; i < 3; i++) {
		mk_gem_pair(&C, &M, &K, (u16)(i + 1u), gem[i], 20u + i);
		expect(port((u16)(i + 1u), 0x0000, (u8)(i + 1u), 5, (u16)(i + 1u)) == 0, "w998: a GEM IW TP bridge port");
		if (i < nani)
			(void)filter84((u16)(i + 1u), &ani[i], 1, op);
	}
	expect(port(0x0004, 0x0000, 4, 1, 0x0101) == 0, "w998: the router point's bridge port");
	if (nlan)
		(void)filter84(0x0004, lan, nlan, op);
}

/* G6: no VLAN operation at the router point (no ME 171, no ME 78: LAN 0's ext-VLAN slot free) -> frames cross P unchanged:
 * each port's VID that P's own bridge port also admits, {v -> v}, yes. Mutants: P's port admits none of a port's VID -> no;
 * nothing filters -> "any" and untagged both ways; two unfiltered ports -> a duplicate upstream, no; a ME 171 at P with no
 * row for the VID -> the rows decide again (unknown) */
static void t_svc_open(void)
{
	static const u16 three[3] = { 307, 3987, 3988 };
	struct omcid_intent none;
	const struct omcid_pl_svc *s;
	memset(&none, 0, sizeof none);
	open_line(three, 3, three, 3, 4);
	(void)compile(&none);
	if (getenv("W998_SHOW"))
		SAY("%s\n", svc_doc_now());
	for (u16 i = 0; i < 3; i++) {
		s = svc_by((u16)(i + 1u));
		expect(s && !strcmp(s->delivered, "yes") && s->nus == 1 && s->us[0].router_vid == three[i] &&
		       s->us[0].olt_vid == three[i] && s->nds == 1 && s->ds[0].olt_vid == three[i] && s->ds[0].router_vid == three[i] &&
		       strstr(s->why, "no VLAN operation at the router point"),
		       "g6: a transparent router point: each port's own VID both ways, yes");
	}
	expect(omcid_place_map()->nconf == 0 && omcid_overlay_count() == 0, "g6: nothing placed, no conflict");
	/* mutant: P's port admits only 307 */
	open_line(three, 1, three, 3, 4);
	(void)compile(&none);
	s = svc_by(0x0002);
	expect(s && !strcmp(s->delivered, "no") && s->nus == 0 && strstr(s->why, "no VLAN passes both"),
	       "g6 mutant: P's port does not admit 3987 -> port 0x0002 no");
	expect(svc_by(0x0001) && !strcmp(svc_by(0x0001)->delivered, "yes"), "g6 mutant: ... 307 still yes");
	/* mutant: no filter anywhere, one GEM port only (the other two filtered on VIDs nobody sends... none: remove them) */
	open_line(NULL, 0, three, 0, 4);
	(void)compile(&none);
	s = svc_by(0x0001);
	expect(s && !strcmp(s->delivered, "no") && strstr(s->why, "duplicate upstream"),
	       "g6 mutant: three unfiltered ports -> every VLAN reaches them all: a duplicate upstream, no");
	open_line(NULL, 0, three + 1, 0, 4);
	(void)mib_me_delete(&M, 47, 0x0002);
	(void)mib_me_delete(&M, 47, 0x0003);
	(void)compile(&none);
	s = svc_by(0x0001);
	expect(s && !strcmp(s->delivered, "yes") && s->nus == 2 && s->us[0].router_vid == OMCID_PL_VID_ANY &&
	       s->us[0].olt_vid == OMCID_PL_VID_ANY && s->us[1].router_vid == OMCID_PL_VID_UNTAGGED &&
	       s->us[1].olt_vid == OMCID_PL_VID_UNTAGGED && strstr(svc_doc_now(), "\"router_vid\":\"any\""),
	       "g6 mutant: one port and no filter -> any and untagged, yes");
	/* mutant: an OLT ME 171 at P (its default rows only) -> the rows decide: no row reaches the port */
	open_line(three, 3, three, 3, 4);
	expect(ev171(0x0101, 2, 0x0101) == 0, "g6 mutant: P's ME 171");
	(void)compile(&none);
	s = svc_by(0x0001);
	expect(s && !strstr(s->why, "no VLAN operation") && strstr(s->why, "default rule") && s->nus == 1 &&
	       s->us[0].router_vid == 307 && s->us[0].olt_vid == 307,
	       "g6 mutant: a ME 171 at P -> not transparent: its default rule decides (G7)");
}
OMCID_UTEST(t_svc_open);

/* G7: P's default rule for single-tagged frames PASSES them (tester2 / Daniil's row f8000000e8000000000f0000000f0000, which
 * the OLT writes before its untagged -> 2007 row): a router frame tagged with a VID no other row takes crosses P unchanged.
 * Daniil's shape: the mapper port 0x1102 filters {2007, 300}, a second mapper port 0x1103 filters {300}; P's rows untagged ->
 * 2007 and the pass default. Upstream: u > 2007 and (G7) 2007 > 2007 — 300 left out (it reaches 0x1103 too); downstream only
 * 2007 > untagged (the untagged row's inverse takes 2007 back). Mutants: the default discards -> no G7 pair; the second port
 * gone -> 300 too; nothing filters -> "any"; an R6-bound port -> none behind its LOCAL ME 171; a broadcast port -> ds */
static void dflt_line(bool discard, bool second, bool nofilter)
{
	u16 f[2] = { 2007, 300 }, itp[8];
	u8 row[16], c[21];
	w995_line(f, nofilter ? 0 : 2, NULL);
	if (second) {
		mk_gem_pair(&C, &M, &K, 0x8005, 316, 7);
		for (u32 i = 0; i < 8; i++)
			itp[i] = 0x8005;
		memset(c, 0, sizeof c);
		d1pm_content(c, 0xffff, itp, 0, 0, 0);
		(void)olt(OMCI_ACT_CREATE, 130, 0x1103, c, 21);
		(void)port(0x1103, 0x0101, 3, 3, 0x1103);
		(void)filter84(0x1103, f + 1, 1, 0x10);
	}
	expect(ev171(0x0101, 2, 0x0101) == 0, "g7: P's ME 171");
	hexrow(discard ? "f8 00 00 00 e8 00 00 00 c0 0f 00 00 00 0f 00 00" : "f8 00 00 00 e8 00 00 00 00 0f 00 00 00 0f 00 00", row);
	expect(ev_row(0x0101, row) == 0, "g7: P's single-tagged default");
	hexrow("f8 00 00 00 f8 00 00 00 00 0f 00 00 00 00 3e bc", row);   /* Daniil 10-15 #504: untagged -> 2007, priority 0 */
	expect(ev_row(0x0101, row) == 0, "g7: P's untagged -> 2007");
}

static void t_svc_default(void)
{
	struct omcid_intent none;
	const struct omcid_pl_svc *s;
	memset(&none, 0, sizeof none);
	dflt_line(false, true, false);
	(void)compile(&none);
	if (getenv("W998_SHOW"))
		SAY("G7 %s\n", svc_doc_now());
	s = svc_by(0x1102);
	expect(s && !strcmp(s->delivered, "yes") && s->nus == 2 && s->us[0].router_vid == OMCID_PL_VID_UNTAGGED &&
	       s->us[0].olt_vid == 2007 && s->us[1].router_vid == 2007 && s->us[1].olt_vid == 2007 && s->nds == 1 &&
	       s->ds[0].olt_vid == 2007 && s->ds[0].router_vid == OMCID_PL_VID_UNTAGGED,
	       "g7: u > 2007 and 2007 > 2007 upstream (300 is ambiguous), 2007 > untagged downstream");
	expect(svc_by(0x1103) && svc_by(0x1103)->nus == 0, "g7: 300 reaches two ports -> neither gets it from the default");
	dflt_line(true, true, false);
	(void)compile(&none);
	s = svc_by(0x1102);
	expect(s && s->nus == 1 && s->us[0].router_vid == OMCID_PL_VID_UNTAGGED, "g7 mutant: the default discards -> u > 2007 only");
	dflt_line(false, false, false);
	(void)compile(&none);
	s = svc_by(0x1102);
	expect(s && s->nus == 3 && s->us[2].router_vid == 300 && s->us[2].olt_vid == 300 && s->nds == 2,
	       "g7 mutant: one port -> 300 > 300 too, both ways");
	dflt_line(false, false, true);
	(void)compile(&none);
	s = svc_by(0x1102);
	expect(s && s->nus == 2 && s->us[1].router_vid == OMCID_PL_VID_ANY && s->us[1].olt_vid == OMCID_PL_VID_ANY &&
	       !strcmp(s->delivered, "yes"), "g7 mutant: nothing filters -> any > any (the bridge's one unicast port)");
	/* a broadcast port beside it, no filter: downstream every tagged VID the rows do not take back */
	dflt_line(false, false, false);
	mk_gem_pair(&C, &M, &K, 0x8009, 4094, 9);
	me_set(266, 0x8009, 2, 6);
	(void)port(0x110b, 0x0101, 11, 5, 0x8009);
	(void)compile(&none);
	s = svc_by(0x110b);
	expect(s && s->nus == 0 && s->nds == 2 && s->ds[0].olt_vid == 2007 && s->ds[0].router_vid == OMCID_PL_VID_UNTAGGED &&
	       s->ds[1].olt_vid == OMCID_PL_VID_ANY && s->ds[1].router_vid == OMCID_PL_VID_ANY && !strcmp(s->delivered, "yes"),
	       "g7: a broadcast port with no filter -> ds 2007 > untagged (the row) and any > any (the default), yes");
	/* R6: the port R6 binds (its LOCAL ME 171 discards every other frame) gets nothing from P's default */
	{
		u16 f2[2] = { 724, 99 };
		u8 c[27];
		r6_line(2, true);
		memset(c, 0, sizeof c);
		set_be16(c, 0xa000);
		for (u32 i = 0; i < 2; i++)
			set_be16(c + 2 + 2 * i, f2[i]);
		c[2 + 24] = 2;
		(void)olt(OMCI_ACT_SET, 84, 0x1102, c, 2 + 24 + 1);
		(void)compile(&none);
		s = svc_by(0x1102);
		expect(s && (s->rules & (1u << 5)) && s->nus == 1 && s->us[0].router_vid == 10,
		       "g7: the R6-bound port's own VID 99 is not passed by P's default (its LOCAL ME 171 drops it)");
	}
}
OMCID_UTEST(t_svc_default);

/* G11 (a) + (b): a ME 78 holds the router point's VLAN operation (Micallan-stable: the replay's body is all zero — DATA,
 * corpus run ioctl.log `be85440a004e0101` + zeros; the OLT's own body is unrecorded, G11 (c) stays open). Modes decoded as
 * its handler realises them; P's own bridge port and the GEM port see the TREATED frame (G.988 9.3.12: tagging farther from
 * the bridge than filtering) */
static u8 me78(u16 inst, u8 us, u16 tci, u8 ds, u8 assoc, u16 ptr)
{
	u8 c[7] = { us, (u8)(tci >> 8), (u8)tci, ds, assoc, (u8)(ptr >> 8), (u8)ptr };
	return olt(OMCI_ACT_CREATE, 78, inst, c, 7);
}

static void t_svc_me78(void)
{
	static const u16 three[3] = { 307, 3987, 3988 };
	struct omcid_intent none;
	const struct omcid_pl_svc *s;
	memset(&none, 0, sizeof none);
	/* the replay's zero body: association 0 (the PPTP of its own id, 0x0101 = P), both modes "as is" */
	open_line(three, 3, three, 3, 4);
	expect(me78(0x0101, 0, 0, 0, 0, 0) == 0, "g11: ME 78 0x0101 (the replay's zero body) accepted");
	(void)compile(&none);
	if (getenv("W998_SHOW"))
		SAY("G11 %s\n", svc_doc_now());
	for (u16 i = 0; i < 3; i++) {
		s = svc_by((u16)(i + 1u));
		expect(s && !strcmp(s->delivered, "yes") && s->nus == 1 && s->us[0].router_vid == three[i] &&
		       s->us[0].olt_vid == three[i] && s->nds == 1 && s->ds[0].router_vid == three[i] &&
		       strstr(s->why, "ME 78 0x0101") && strstr(s->why, "frames pass as sent"),
		       "g11: modes 0 / 0 -> each port's own VID unchanged both ways, yes, the why names ME 78");
	}
	expect(omcid_place_map()->nconf == 0, "g11: no conflict (no local intent)");
	/* upstream 1 (tag / overwrite with VID 3987, priority 5), downstream 1 (strip): only the 3987 port carries it */
	open_line(three, 3, three, 3, 4);
	expect(me78(0x0101, 1, (u16)(5u << 13 | 3987u), 1, 10, 0x0101) == 0, "g11: ME 78 tagging with 3987");
	(void)compile(&none);
	s = svc_by(0x0002);
	expect(s && !strcmp(s->delivered, "yes") && s->nus == 2 && s->us[0].router_vid == OMCID_PL_VID_UNTAGGED &&
	       s->us[0].olt_vid == 3987 && s->us[0].pcp == 5 && s->us[1].router_vid == OMCID_PL_VID_ANY && s->us[1].olt_vid == 3987 &&
	       s->nds == 1 && s->ds[0].olt_vid == 3987 && s->ds[0].router_vid == OMCID_PL_VID_UNTAGGED &&
	       strstr(s->why, "tagged with VID 3987") && strstr(s->why, "outer tag removed"),
	       "g11: mode 1 / 1 -> untagged and any > 3987 (priority 5) up, 3987 > untagged down");
	s = svc_by(0x0001);
	expect(s && !strcmp(s->delivered, "no") && s->nus == 0 && strstr(s->why, "leaves no VLAN"),
	       "g11: ... the 307 port gets nothing: no");
	/* upstream 2 (add VID 307), downstream 0 */
	open_line(three, 3, three, 3, 4);
	expect(me78(0x0101, 2, 307, 0, 10, 0x0101) == 0, "g11: ME 78 adding 307");
	(void)compile(&none);
	s = svc_by(0x0001);
	expect(s && !strcmp(s->delivered, "yes") && s->nus == 1 && s->us[0].router_vid == OMCID_PL_VID_UNTAGGED &&
	       s->us[0].olt_vid == 307 && s->nds == 1 && s->ds[0].router_vid == 307 && strstr(s->why, "second tag"),
	       "g11: mode 2 / 0 -> untagged > 307 (a tagged frame double-tagged: said), 307 > 307 down");
	/* (b) P's own bridge port does not admit the treated VID -> no */
	open_line(three, 2, three, 3, 4);
	expect(me78(0x0101, 1, 3988, 1, 10, 0x0101) == 0, "g11 mutant: ME 78 tagging with 3988");
	(void)compile(&none);
	s = svc_by(0x0003);
	expect(s && !strcmp(s->delivered, "no"), "g11 mutant: P's bridge port {307, 3987} does not admit 3988 -> no");
	/* a ME 78 its handler binds elsewhere (association 10 by its OWN id 0x0102, no such PPTP: omcid's update misses the map
	 * and the Create is refused) -> P's slot is free: transparent (G6) */
	open_line(three, 3, three, 3, 4);
	expect(me78(0x0102, 1, 3987, 1, 10, 0x0101) != 0, "g11 mutant: ME 78 0x0102 (association 10 -> 0x0101) refused");
	(void)compile(&none);
	s = svc_by(0x0001);
	expect(s && !strcmp(s->delivered, "yes") && strstr(s->why, "no VLAN operation"), "g11 mutant: ... P stays transparent");
}
OMCID_UTEST(t_svc_me78);

/* G5: the placement reader honours ME 84's forward operation from the driver path's own table (omcid_tf_op_mask). The table
 * words are re-read here from stock2's .rodata as omcid_api_vlan.c cites it (@0x48fc24 for OMCC versions with bit 0x380,
 * @0x48fcac for the others), not from the code under test */
static u8 set84_op(u16 inst, u8 op)
{
	u8 c[3] = { 0x40, 0x00, op };
	return olt(OMCI_ACT_SET, 84, inst, c, 3);
}

static void t_place_tf_op(void)
{
	struct omcid_intent none;
	static const u16 three[3] = { 307, 3987, 3988 };
	const struct omcid_pl_svc *s;
	u8 fl;
	memset(&none, 0, sizeof none);
	expect(omcid_tf_op_mask(0x10, 0x80, &fl) == 0x0fff && fl == 0x38 && omcid_tf_op_mask(0x10, 0x01, &fl) == 0x0fff && fl == 0x30,
	       "g5: op 0x10 -> mask 0x0fff, flags 0x38 (bit 0x380 set) / 0x30 (not)");
	expect(omcid_tf_op_mask(0x07, 0x80, &fl) == 0xe000 && fl == 0x3c && omcid_tf_op_mask(0x01, 0x80, &fl) == 0 && fl == 0x5c &&
	       omcid_tf_op_mask(0x00, 0x80, &fl) == 0 && fl == 0xa4 && omcid_tf_op_mask(40, 0x80, NULL) == 0,
	       "g5: op 0x07 -> priority only; 0x01 -> mask 0, tagged dropped; 0x00 -> mask 0, everything passes; op 40 -> as op 0");
	/* R6's takers: MEO's two mapper ports both list 724 — but the second's op 0x01 drops tagged frames -> 724 reaches one
	 * port: nothing placed (before G5 the list alone made it two: R6 placed) */
	r6_line(2, true);
	expect(set84_op(0x1103, 0x01) == 0, "g5: port 0x1103's forward operation 0x01");
	expect(compile(&none) == 0 && omcid_overlay_count() == 0, "g5: op 0x01 drops 724 at 0x1103 -> one taker, R6 not placed");
	r6_line(2, true);
	expect(set84_op(0x1103, 0x10) == 0, "g5 control: op 0x10");
	expect(compile(&none) > 0 && omcid_overlay_count() > 0, "g5 control: op 0x10 -> two takers, R6 placed");
	/* a priority-only op (0x07) takes every VID: the anime4000 shape (the second port lists 12, not 724) becomes two takers */
	r6_line(2, false);
	expect(compile(&none) == 0, "g5: 12 at 0x1103 under op 0x10 -> one taker, nothing placed");
	r6_line(2, false);
	expect(set84_op(0x1103, 0x07) == 0, "g5: port 0x1103's forward operation 0x07 (priority only)");
	expect(compile(&none) > 0 && omcid_overlay_count() > 0, "g5: op 0x07 -> 0x1103 takes every VID -> two takers, R6 placed");
	/* ... and with priority entries only (VID 0, priority 5: G.988's user-priority filtering) the list names no VID at all */
	r6_line(2, false);
	{
		u8 c[27];
		memset(c, 0, sizeof c);
		set_be16(c, 0xa000);
		set_be16(c + 2, 0xa000);   /* TCI: priority 5, VID 0 */
		c[26] = 1;
		expect(olt(OMCI_ACT_SET, 84, 0x1103, c, 27) == 0 && set84_op(0x1103, 0x07) == 0,
		       "g5: port 0x1103 lists priority 5 only, op 0x07");
	}
	expect(compile(&none) > 0 && omcid_overlay_count() > 0, "g5: a priority-only filter takes every VID -> R6 placed");
	/* negative filtering (op 0x05: a listed VID is discarded, the others pass): the second port listing 724 does NOT take it */
	r6_line(2, true);
	expect(set84_op(0x1103, 0x05) == 0, "g5: port 0x1103's forward operation 0x05 (negative filtering)");
	expect(compile(&none) == 0 && omcid_overlay_count() == 0, "g5: op 0x05 discards 724 at 0x1103 -> one taker, nothing placed");
	/* untagged frames: flag 2. Op 0x03 (positive VID filtering, untagged frames forwarded) on every port of Micallan's shape
	 * with no VLAN operation -> each service carries untagged both ways too; op 0x04 (untagged discarded) does not */
	open_line(three, 3, three, 3, 0x03);
	(void)compile(&none);
	s = svc_by(0x0001);
	expect(s && s->nus == 2 && s->us[1].router_vid == OMCID_PL_VID_UNTAGGED && !strcmp(s->delivered, "no") &&
	       strstr(s->why, "untagged frames also reach"),
	       "g5: op 0x03 passes untagged frames on all three ports -> untagged both ways, a duplicate upstream: no");
	open_line(three, 3, three, 3, 0x04);
	(void)compile(&none);
	s = svc_by(0x0001);
	expect(s && s->nus == 1 && !strcmp(s->delivered, "yes"), "g5 control: op 0x04 discards untagged frames -> 307 only, yes");
}
OMCID_UTEST(t_place_tf_op);

/* G10: rows that filter on an Ethertype (sudo CIG 10-24: untagged IPoE / PPPoE / ARP / IPv6 frames each get VID 100, priority
 * from DSCP) are one entry each, `ethertype` naming the filter; an entry whose row does not filter on one has no member.
 * Mutant: one Ethertype row only -> one such entry */
static void t_svc_ethertype(void)
{
	static const char *const nm[4] = { "\"ethertype\":\"ipv4\"", "\"ethertype\":\"pppoe\"", "\"ethertype\":\"arp\"",
					   "\"ethertype\":\"ipv6\"" };
	struct omcid_intent none;
	const struct omcid_pl_svc *s;
	const char *doc;
	u16 v100 = 100;
	u8 row[16];
	memset(&none, 0, sizeof none);
	hexrow("f8 00 00 00 f0 32 50 01 00 2f 00 00 00 0a 03 22", row);
	w995_line(&v100, 1, row);
	for (u8 e = 2; e <= 4; e++) {
		row[7] = e;
		expect(ev_row(0x0101, row) == 0, "g10: P's Ethertype row");
	}
	(void)compile(&none);
	doc = svc_doc_now();
	if (getenv("W998_SHOW"))
		SAY("G10 %s\n", doc);
	s = svc_by(0x1102);
	{
		u8 n = 0;
		for (u8 k = 0; s && k < s->nus; k++)
			if (s->us[k].router_vid == OMCID_PL_VID_UNTAGGED && s->us[k].olt_vid == 100 && s->us[k].ety >= 1 && s->us[k].ety <= 4)
				n++;
		expect(s && n == 4 && !strcmp(s->delivered, "yes"), "g10: four entries untagged > 100, one per Ethertype, yes");
	}
	for (u32 i = 0; i < 4; i++)
		expect(strstr(doc, nm[i]) != NULL, "g10: the document names each Ethertype");
	expect(strstr(doc, "{\"router_vid\":100,\"olt_vid\":100,\"pcp\":null}") != NULL,
	       "g10: an entry whose row filters on no Ethertype carries no member");
	svc_doc_write("service_map.ethertype.json", doc);   /* status_check.py validates the member (test-status-json) */
	hexrow("f8 00 00 00 f0 32 50 02 00 2f 00 00 00 0a 03 22", row);
	w995_line(&v100, 1, row);
	(void)compile(&none);
	s = svc_by(0x1102);
	expect(s && s->us[0].ety == 2 && strstr(svc_doc_now(), nm[1]) && !strstr(svc_doc_now(), nm[0]),
	       "g10 mutant: one PPPoE row -> one pppoe entry");
}
OMCID_UTEST(t_svc_ethertype);

/* W1010: where each local setting stands — `placed` = IN FORCE (the handler's row), its `why`, and `carried` (a service of
 * the OLT passes the VID it sends); the LOCAL ME 171's untagged default with and without a PVID; the parse's refusals */
static void t_place_local_state(void)
{
	struct omcid_intent in;
	struct omcid_ev_rowinfo ri;
	u8 row[16], pass[16];
	const struct omcid_pl_map *m;
	u16 f47[1] = { 47 }, f472007[2] = { 47, 2007 }, f474015[2] = { 47, 4015 };
	char many[200];
	hexrow("f8 00 00 00 f8 00 00 00 00 0f 00 00 00 0f 00 00", pass);
	/* A: tvlan alone where the OLT made no ME 171 at P: a LOCAL one, its untagged default PASSES (G.988 9.3.13), the pair in
	 * force and carried by the mapper port whose filter takes 47 */
	w995_line(f47, 1, NULL);
	(void)omcid_svc_intent_parse(NULL, "6:47", NULL, &in);
	(void)compile(&in);
	m = omcid_place_map();
	expect(omcid_ev_row_find(OMCID_OV_LOCAL_LO, pass, &ri) && !memcmp(ri.data, pass, 16),
	       "local: tvlan alone -> the LOCAL ME 171's untagged row passes (no PVID: untagged frames cross as before)");
	expect((m->tr_placed & 1u) && m->tr_st[0].carried == 1 && strstr(m->tr_st[0].why, "bp:0x1102") &&
	       strstr(svc_doc_now(), "\"placed\":true,\"why\":\"in force; service bp:0x1102 carries VLAN 47 to the OLT\","
				     "\"carried\":\"yes\""), "local: tvlan 6:47 in force, carried by bp:0x1102 (its filter takes 47)");
	expect(strstr(svc_doc_now(), "\"mgmt_placed\":null,\"mgmt_why\":null,\"refused\":[]") != NULL,
	       "local: no management VLAN -> mgmt_placed / mgmt_why null, nothing refused");
	/* a second compile with the same intent (an OLT burst, a reload): still in force — the module's own LOCAL ME 171 of the
	 * first compile holds the LAN's VLAN slot and must not read as the OLT's */
	(void)compile(&in);
	expect((m->tr_placed & 1u) && m->tr_st[0].carried == 1 && m->nconf == 0 &&
	       omcid_ev_row_find(OMCID_OV_LOCAL_LO, pass, &ri) && !memcmp(ri.data, pass, 16),
	       "local: compiled again -> still in force, no conflict (its own LOCAL ME 171 holds the slot)");
	(void)compile(&in);
	expect((m->tr_placed & 1u) && m->nconf == 0, "local: and a third time");
	/* mutant: the filter lacks 47 -> in force, carried no */
	w995_line(f472007 + 1, 1, NULL);
	(void)compile(&in);
	expect((m->tr_placed & 1u) && m->tr_st[0].carried == 0 && strstr(m->tr_st[0].why, "no service of the OLT carries VLAN 47") &&
	       strstr(svc_doc_now(), "\"carried\":\"no\""), "local mutant: the only ANI filter {2007} lacks 47 -> carried no");
	/* B: a PVID too -> its row replaces the untagged default (the PVID rule applies), and is judged on its own VID */
	w995_line(f47, 1, NULL);
	(void)omcid_svc_intent_parse("2007", "6:47", NULL, &in);
	(void)compile(&in);
	vi_row_untag(2007, row);
	expect(omcid_ev_row_find(OMCID_OV_LOCAL_LO, pass, &ri) && !memcmp(ri.data, row, 16),
	       "local: PVID 2007 set -> the untagged row is the PVID's (tag 2007)");
	expect(m->untag_placed && m->untag_st.carried == 0 && (m->tr_placed & 1u) && m->tr_st[0].carried == 1,
	       "local: PVID 2007 in force but no filter takes 2007 (carried no); tvlan 6:47 carried");
	w995_line(f472007, 2, NULL);
	(void)compile(&in);
	expect(m->untag_placed && m->untag_st.carried == 1, "local mutant: the filter {47, 2007} -> the PVID carried");
	/* C: two pairs with the same router VLAN: the later one is in force, the earlier one says so */
	w995_line(f472007, 2, NULL);
	(void)omcid_svc_intent_parse(NULL, "6:47,6:2007", NULL, &in);
	(void)compile(&in);
	expect(!(m->tr_placed & 1u) && (m->tr_placed & 2u) && m->tr_st[0].carried == -1 && strstr(m->tr_st[0].why, "pair 2") &&
	       m->tr_st[1].carried == 1, "local: 6:47 then 6:2007 -> pair 1 not in force (pair 2 replaces it), pair 2 carried");
	/* D: the OLT runs P's VLAN operation with ME 78 -> neither placed, the why names it */
	w995_line(f47, 1, NULL);
	expect(me78(0x0101, 0, 0, 0, 10, 0x0101) == 0, "local: ME 78 at P (association 10 -> PPTP 0x0101)");
	(void)omcid_svc_intent_parse("2007", "6:47", NULL, &in);
	(void)compile(&in);
	expect(!m->untag_placed && !(m->tr_placed & 1u) && m->untag_st.carried == -1 && strstr(m->untag_st.why, "ME 78") &&
	       strstr(m->tr_st[0].why, "ME 78") && strstr(svc_doc_now(), "\"placed\":false,\"why\":\"not in force:") &&
	       strstr(svc_doc_now(), "\"carried\":null"), "local: ME 78 at P -> PVID and pair not in force, why = ME 78");
	/* E: no bridge yet -> waiting */
	fix(false);
	(void)omcid_svc_intent_parse(NULL, "6:47", "4015", &in);
	(void)compile(&in);
	expect(!(m->tr_placed & 1u) && strstr(m->tr_st[0].why, "waiting") && !m->mgmt_placed && strstr(m->mgmt_st.why, "waiting") &&
	       strstr(svc_doc_now(), "\"mgmt_placed\":false,\"mgmt_why\":\"waiting:"), "local: no bridge -> both waiting, said");
	/* F: the management VLAN placed: carried / not carried in plain words */
	w995_line(f47, 1, NULL);
	(void)omcid_svc_intent_parse(NULL, NULL, "4015", &in);
	(void)compile(&in);
	expect(m->mgmt_placed && m->mgmt_delivered == 0 && strstr(m->mgmt_st.why, "no service of the OLT carries VLAN 4015"),
	       "local: mgmt 4015 in force, the filter {47} lacks it -> why says so");
	w995_line(f474015, 2, NULL);
	(void)compile(&in);
	expect(m->mgmt_placed && m->mgmt_delivered == 1 && strstr(m->mgmt_st.why, "in force; a port towards the OLT") &&
	       strstr(svc_doc_now(), "\"mgmt_placed\":true,\"mgmt_why\":\"in force;"), "local mutant: {47, 4015} -> carried, said");
	/* G: the parse's refusals reach the document: a 17th pair (the first 16 kept), a bad PVID, a bad management VLAN */
	many[0] = 0;
	for (u32 i = 1; i <= 17; i++)
		snprintf(many + strlen(many), sizeof many - strlen(many), "%s%u:%u", i > 1 ? "," : "", (unsigned)i, (unsigned)(i + 100u));
	expect(omcid_svc_intent_parse("x1", many, "0", &in) < 0 && in.n_tr == 16 && in.n_ref == 3 &&
	       !strcmp(in.ref[1].opt, "tvlan") && !strcmp(in.ref[1].text, "17:117") && strstr(in.ref[1].why, "more than 16") &&
	       !strcmp(in.ref[0].opt, "uvlan") && !strcmp(in.ref[2].opt, "mgmt_vlan"),
	       "local: 17 pairs -> 16 kept, the 17th refused and said; PVID 'x1' and management VLAN 0 refused and said");
	w995_line(f47, 1, NULL);
	(void)compile(&in);
	expect(strstr(svc_doc_now(), "\"refused\":[{\"option\":\"uvlan\",\"text\":\"x1\"") &&
	       strstr(svc_doc_now(), "{\"option\":\"tvlan\",\"text\":\"17:117\",\"why\":\"more than 16 pairs"),
	       "local: refused[] in the document");
	(void)omcid_svc_intent_parse(NULL, "6:47", NULL, &in);
	(void)compile(&in);
	svc_doc_write("local_state.json", svc_doc_now());
}
OMCID_UTEST(t_place_local_state);

/* ============================================================ W1035: the r671 review of the overlay (W1030 F1-F4, F6) */
/* one of P's rows on MEO's R6 line: VID `vid` (inner priority 8, TPID 5) -> 724 with priority from the inner tag, padding pad */
static void r6_row_vid(u16 vid, u8 pad, u8 row[16])
{
	u32 w = 0x80000000u | ((u32)vid << 15) | (5u << 12);
	hexrow("f8 00 00 00 80 05 50 00 40 2f 00 00 00 08 16 a2", row);
	row[4] = (u8)(w >> 24);
	row[5] = (u8)(w >> 16);
	row[6] = (u8)(w >> 8);
	row[7] = (u8)w;
	row[8] = (u8)(0x40 | ((pad >> 4) & 0x3f));
	row[9] = (u8)(((pad & 0xf) << 4) | 0x0f);
}

static bool f84_has(u16 inst, u16 vid)
{
	const struct me *f = mib_me_find(&M, 84, inst);
	for (u8 i = 0; f && i < f->data[25] && i < 12; i++)
		if ((get_be16(f->data + 2 * i) & 0x0fff) == vid)
			return true;
	return false;
}

/* the LOCAL ME 171s with association 1 on mapper `pm`: how many, the first one's id in *id */
static u32 r6_locals_on(u16 pm, u16 *id)
{
	u32 n = 0;
	for (u32 i = 0; i < omcid_overlay_count(); i++) {
		const struct omcid_ov *e = omcid_overlay_at(i);
		const struct me *ev = e->op == OMCID_OV_LOCAL && e->cls == 171 ? mib_me_find(&M, 171, e->inst) : NULL;
		if (ev && ev->data[0] == 1 && get_be16(ev->data + 24) == pm) {
			if (!n && id)
				*id = e->inst;
			n++;
		}
	}
	return n;
}

/* F1: two of P's rows name ONE port (VID 10 -> 724 and VID 11 -> 724, padding 2): the port's filter admits both kept VIDs and
 * ONE LOCAL ME 171 on its mapper translates both; a second compile writes nothing. Before the fix the filter list was built from
 * the OLT's alone for each row (the port admitted VID 11 only) and each row had its own LOCAL ME 171 on the mapper (the GEM
 * ports bound to the second, whose DISCARD defaults dropped VID 10) */
static void t_place_r6_one_port(void)
{
	struct omcid_intent none;
	struct omcid_ev_rowinfo ri;
	u8 row10[16], row11[16], v[24];
	u16 id = 0;
	u32 n0;
	memset(&none, 0, sizeof none);
	r6_line(2, true);
	r6_row_vid(11, 2, row11);
	expect(ev_row(0x0101, row11) == 0, "w1035 r6: P's second row, VID 11 -> 724, padding 2");
	expect(compile(&none) > 0, "w1035 r6: compiled");
	expect(f84_has(0x1102, 10) && f84_has(0x1102, 11) && f84_has(0x1102, 724) && mib_me_find(&M, 84, 0x1102)->data[25] == 3,
	       "w1035 r6: the port's filter admits 10, 11 and the OLT's 724 (count 3)");
	expect(r6_locals_on(0x1102, &id) == 1, "w1035 r6: ONE LOCAL ME 171 on the port's mapper");
	expect(ov_find(OMCID_OV_LOCAL, 171, id, 0) &&
	       !strcmp(ov_find(OMCID_OV_LOCAL, 171, id, 0)->note, "association 1 on p-mapper 0x1102: 2 translations, DISCARD defaults"),
	       "w1035 r6: ... its note counts both translations");
	r6_row_vid(10, 2, row10);
	expect(omcid_ev_row_find(id, row10, &ri) && !memcmp(ri.data, row10, 16) && omcid_ev_row_find(id, row11, &ri) &&
	       !memcmp(ri.data, row11, 16), "w1035 r6: ... translating both rows");
	expect(olt_get(84, 0x1102, 1, v, 24) == 0 && get_be16(v) == 724 && get_be16(v + 2) == 0,
	       "w1035 r6: the OLT reads its own filter {724}");
	n0 = g_issued;
	expect(compile(&none) > 0 && g_issued == n0, "w1035 r6: compiling again issues no driver request");
	/* mutant: the two rows on different ports (MEO's own shape) -> one LOCAL per mapper, each filter its row's VID */
	r6_line(2, true);
	r6_row_vid(11, 3, row11);
	(void)ev_row(0x0101, row11);
	(void)compile(&none);
	expect(r6_locals_on(0x1102, NULL) == 1 && r6_locals_on(0x1103, NULL) == 1 && f84_has(0x1102, 10) && !f84_has(0x1102, 11) &&
	       f84_has(0x1103, 11) && !f84_has(0x1103, 10), "w1035 r6 mutant: rows on two ports -> a LOCAL and a VID each");
}
OMCID_UTEST(t_place_r6_one_port);

/* the identity of a LOCAL instance: the OLT adds a row that sorts before P's R6 rows (their indices move up): each LOCAL ME 171
 * keeps its id and its mapper — the id came from the row's index, so a row's LOCAL took the id of the next row's (bound to the
 * other mapper: its create skipped, the translation landed on the wrong GEM ports) */
static void t_place_r6_ids_follow_mapper(void)
{
	struct omcid_intent none;
	u8 row[16];
	u16 a = 0, b = 0, a2 = 0, b2 = 0;
	memset(&none, 0, sizeof none);
	r6_line(2, true);
	r6_row_vid(12, 3, row);
	expect(ev_row(0x0101, row) == 0, "w1035 ids: P's row VID 12 -> 724 on port 3");
	(void)compile(&none);
	expect(r6_locals_on(0x1102, &a) == 1 && r6_locals_on(0x1103, &b) == 1 && a != b, "w1035 ids: a LOCAL per mapper");
	r6_row_vid(5, 0, row);   /* VID 5: sorts before both; padding 0 (not R6's) */
	expect(ev_row(0x0101, row) == 0, "w1035 ids: the OLT adds a row VID 5 (no padding)");
	(void)compile(&none);
	expect(r6_locals_on(0x1102, &a2) == 1 && r6_locals_on(0x1103, &b2) == 1, "w1035 ids: still one LOCAL on each mapper");
	expect(a2 == a && b2 == b, "w1035 ids: ... each with the id it had");
	{
		struct omcid_ev_rowinfo ri;
		u8 r10[16], r12[16];
		r6_row_vid(10, 2, r10);
		r6_row_vid(12, 3, r12);
		expect(omcid_ev_row_find(a2, r10, &ri) && !omcid_ev_row_find(a2, r12, &ri) && omcid_ev_row_find(b2, r12, &ri) &&
		       !omcid_ev_row_find(b2, r10, &ri), "w1035 ids: each mapper's LOCAL translates its own port's row only");
		/* the OLT deletes port 2's row: port 3's LOCAL keeps its id and its mapper, port 2's goes */
		{
			static const u8 d8[8] = { 0xc0, 0x0f, 0xff, 0xff, 0x00, 0x0f, 0xff, 0xff };
			u8 del[16];
			memcpy(del, r10, 8);
			memcpy(del + 8, d8, 8);
			expect(ev_row(0x0101, del) == 0, "w1035 ids: the OLT deletes its VID 10 row");
			(void)compile(&none);
			expect(r6_locals_on(0x1102, NULL) == 0 && r6_locals_on(0x1103, &b2) == 1 && b2 == b &&
			       omcid_ev_row_find(b2, r12, &ri), "w1035 ids: port 3's LOCAL stays itself, port 2's is gone");
		}
	}
}
OMCID_UTEST(t_place_r6_ids_follow_mapper);


/* F2: the driver refuses a re-write of attributes in force (the OLT moved P's row from VID 10 to 12; the filter write fails):
 * what the OLT reads stays its own (Get, upload, the next compile's view) and the entries stay in force with what me->data
 * holds, so the next compile writes again; the same for a refused undo. Before the fix the refused entries were dropped with
 * their shadows: the OLT read {10, 724} with count 1, and after the next compile {10, 724, 0} for good */
static void t_place_overlay_refused(void)
{
	static const u8 d8[8] = { 0xc0, 0x0f, 0xff, 0xff, 0x00, 0x0f, 0xff, 0xff };
	struct omcid_intent none;
	u8 row[16], del[16], v[24], n = 0;
	const struct omcid_ov *e;
	memset(&none, 0, sizeof none);
	r6_line(2, true);
	expect(compile(&none) > 0 && f84_has(0x1102, 10), "w1035 refused: R6 in force, the port admits {10, 724}");
	r6_row_vid(10, 2, row);
	memcpy(del, row, 8);
	memcpy(del + 8, d8, 8);
	expect(ev_row(0x0101, del) == 0, "w1035 refused: the OLT deletes its VID 10 row");
	r6_row_vid(12, 2, row);
	expect(ev_row(0x0101, row) == 0, "w1035 refused: ... and adds VID 12 -> 724 (ME 84 untouched)");
	g_fail_tf = true;
	expect(compile(&none) < 0, "w1035 refused: the compile's filter write is refused");
	expect(olt_get(84, 0x1102, 1, v, 24) == 0 && get_be16(v) == 724 && get_be16(v + 2) == 0,
	       "w1035 refused: the OLT's Get of the list answers its own {724}");
	expect(olt_get(84, 0x1102, 3, &n, 1) == 0 && n == 1, "w1035 refused: ... and its own count 1");
	e = ov_find(OMCID_OV_ATTR, 84, 0x1102, 1);
	expect(e && get_be16(e->val) == 10 && f84_has(0x1102, 10), "w1035 refused: the list in force ({10, 724}) is listed");
	{
		bool leak = false;
		(void)mib_copy_ex(&C, &M);
		for (u32 i = 0; mib_copy_at(&M, i); i++)
			if (mib_copy_at(&M, i)->class_id == 84 && mib_copy_at(&M, i)->instance == 0x1102)
				leak = leak || get_be16(mib_copy_at(&M, i)->values) != 724;
		expect(!leak, "w1035 refused: the MIB upload carries the OLT's list");
	}
	g_fail_tf = false;
	expect(compile(&none) > 0 && f84_has(0x1102, 12) && !f84_has(0x1102, 10), "w1035 refused: the next compile writes {12, 724}");
	expect(olt_get(84, 0x1102, 1, v, 24) == 0 && get_be16(v) == 724 && get_be16(v + 2) == 0,
	       "w1035 refused: the OLT still reads {724}");
	/* a refused UNDO: the OLT deletes its VID 12 row (R6 no longer needed); the shadow write back is refused */
	memcpy(del, row, 8);
	(void)ev_row(0x0101, del);
	g_fail_tf = true;
	(void)compile(&none);
	expect(olt_get(84, 0x1102, 1, v, 24) == 0 && get_be16(v) == 724 && get_be16(v + 2) == 0 && f84_has(0x1102, 12),
	       "w1035 refused undo: me->data keeps {12, 724}, the OLT reads {724}");
	expect(ov_find(OMCID_OV_ATTR, 84, 0x1102, 1) != NULL, "w1035 refused undo: the entry stays in force");
	g_fail_tf = false;
	(void)compile(&none);
	expect(!ov_find(OMCID_OV_ATTR, 84, 0x1102, 1) && !f84_has(0x1102, 12) && f84_has(0x1102, 724),
	       "w1035 refused undo: the next compile undoes it");
}
OMCID_UTEST(t_place_overlay_refused);

/* F3: the OLT creates the id of the LOCAL management port: ours goes with its ME 84 (they share the id), the OLT's own ME 84 of
 * that id is created, and the next compile puts the management port at another id. A ME 84 Create at the id of the LOCAL port
 * at P (R3, no ME 84 of ours) answers as stock2's with no such port (3); a Create of a class the OLT cannot create leaves ours */
static void t_place_yield_family(void)
{
	struct omcid_intent in;
	u16 f100 = 100, id;
	u8 v[24];
	fix(false);
	bridge(1);
	expect(port(0x2081, 1, 0x21, 1, 0x0101) == 0, "w1035 yield: the port at P");
	mk_gem_pair(&C, &M, &K, 0x0105, 0x105, 3);
	(void)omcid_svc_intent_parse(NULL, NULL, "4015", &in);
	expect(compile(&in) > 0 && omcid_overlay_is_local(47, 0xF001) && omcid_overlay_is_local(84, 0xF001),
	       "w1035 yield: mgmt_vlan's LOCAL port 0xF001 and its ME 84");
	expect(olt(OMCI_ACT_CREATE, 79, 0xF001, NULL, 0) != OMCI_MR_OK && mib_me_find(&M, 47, 0xF001) &&
	       omcid_overlay_is_local(47, 0xF001), "w1035 yield: a Create of ME 79 (not the OLT's to create) leaves ours");
	expect(port(0xF001, 1, 7, 5, 0x0105) == 0, "w1035 yield: the OLT's Create of ME 47 0xF001");
	expect(!mib_me_find(&M, 84, 0xF001) && !omcid_overlay_is_local(84, 0xF001), "w1035 yield: our ME 84 went with our port");
	expect(olt_get(84, 0xF001, 1, v, 24) == OMCI_MR_UNKNOWN_ME_INST, "w1035 yield: the OLT's Get of ME 84 0xF001: no instance");
	expect(filter84(0xF001, &f100, 1, 0x10) == 0 && f84_has(0xF001, 100), "w1035 yield: the OLT's own ME 84 0xF001 is created");
	(void)compile(&in);
	expect(omcid_place_map()->mgmt_placed && !omcid_overlay_is_local(47, 0xF001) && mib_me_find(&M, 47, 0xF002) &&
	       omcid_overlay_is_local(84, 0xF002) && f84_has(0xF001, 100) && get_be16(mib_me_find(&M, 84, 0xF002)->data) == 4015,
	       "w1035 yield: the next compile puts the management port at 0xF002; the OLT's ME 84 0xF001 is its own");
	/* R3's LOCAL port at P (no ME 84 of ours): the OLT's ME 84 Create at its id answers as with no such port */
	fix(true);
	bridge(1);
	mk_gem_pair(&C, &M, &K, 0x0105, 0x105, 3);
	(void)port(0x0101, 1, 1, 5, 0x0105);
	memset(&in, 0, sizeof in);
	(void)compile(&in);
	id = omcid_place_map()->lan_port;
	expect(omcid_place_map()->lan_rule == 3 && omcid_overlay_is_local(47, id), "w1035 yield: R3's LOCAL port");
	expect(filter84(id, &f100, 1, 0x10) == OMCI_MR_PARAM_ERR && !mib_me_find(&M, 84, id) && !mib_me_find(&M, 47, id),
	       "w1035 yield: the OLT's ME 84 Create at its id: ours went, the Create answers 3 (no ME 47: stock2's)");
}
OMCID_UTEST(t_place_yield_family);

/* F3 (the same compile): with the OLT holding a LOCAL role's id, the next free id goes to ONE role — the router point's ext-VLAN
 * and the management one each get their own ME 171 (both took 0xF001), R3's port and the management port their own ME 47 (the
 * management VLAN was refused for "no free LOCAL id") */
static void t_place_local_id_unique(void)
{
	struct omcid_intent in;
	const struct me *p171, *m171;
	fix(false);
	bridge(1);
	expect(port(0x2081, 1, 0x21, 1, 0x0101) == 0, "w1035 ids: the port at P");
	mk_gem_pair(&C, &M, &K, 0x0105, 0x105, 3);
	expect(port(0x1102, 1, 2, 5, 0x0105) == 0, "w1035 ids: an ANI port");
	expect(ev171(0xF000, 0, 0x1102) == 0, "w1035 ids: the OLT's ME 171 0xF000 on the ANI port");
	(void)omcid_svc_intent_parse(NULL, "6:47", "4015", &in);
	(void)compile(&in);
	p171 = mib_me_find(&M, 171, 0xF001);
	m171 = mib_me_find(&M, 171, 0xF002);
	expect(p171 && omcid_overlay_is_local(171, 0xF001) && p171->data[0] == 2 && get_be16(p171->data + 24) == 0x0101,
	       "w1035 ids: the router point's LOCAL ME 171 at 0xF001 (association 2 -> PPTP 0x0101)");
	expect(m171 && omcid_overlay_is_local(171, 0xF002) && m171->data[0] == 3, "w1035 ids: the management one at 0xF002 (3)");
	expect(omcid_place_map()->mgmt_placed && (omcid_place_map()->tr_placed & 1u), "w1035 ids: both in force");
	/* the translation cleared: the management ext-VLAN keeps its id (the router point's goes) */
	(void)omcid_svc_intent_parse(NULL, NULL, "4015", &in);
	(void)compile(&in);
	expect(!mib_me_find(&M, 171, 0xF001) && mib_me_find(&M, 171, 0xF002) && mib_me_find(&M, 171, 0xF002)->data[0] == 3,
	       "w1035 ids: tvlan cleared -> the management ME 171 stays at 0xF002, the router point's is gone");
	/* ME 47: the OLT's ANI port at 0xF000, no UNI-side port -> R3 at 0xF001, the management port at 0xF002 */
	fix(true);
	bridge(1);
	mk_gem_pair(&C, &M, &K, 0x0105, 0x105, 3);
	expect(port(0xF000, 1, 1, 5, 0x0105) == 0, "w1035 ids: the OLT's only port, at 0xF000");
	(void)omcid_svc_intent_parse(NULL, NULL, "4015", &in);
	(void)compile(&in);
	expect(omcid_place_map()->lan_rule == 3 && omcid_place_map()->lan_port == 0xF001 && omcid_place_map()->mgmt_placed &&
	       mib_me_find(&M, 47, 0xF002) && mib_me_find(&M, 47, 0xF002)->data[3] == 4,
	       "w1035 ids: R3's port at 0xF001, the management port (TP 4) at 0xF002");
}
OMCID_UTEST(t_place_local_id_unique);

/* F4: on a Huawei OLT (REPLACE: its own rows to the head) uvlan over the OLT's untagged default row, then cleared: the OLT's
 * table reads back as it wrote it while uvlan is in force and after (the overlay row takes the default's place and flag), and
 * an OLT delete of the untagged key still leaves the default (a default row is never deleted, stock2 @0x415aee). Before the
 * fix the overlay row went to the head as a non-default and its undo put the default back there, no longer a default */
static void t_place_hwtc_rows(void)
{
	static const u8 hwtc[4] = { 'H', 'W', 'T', 'C' };
	static const u8 d8[8] = { 0xc0, 0x0f, 0xff, 0xff, 0x00, 0x0f, 0xff, 0xff };
	struct omcid_intent in;
	u8 row[16], del[16], before[8][16], now[8][16];
	u32 nb, nn;
	fix(true);
	omcid_olt_vendor_set(hwtc);
	bridge(1);
	expect(port(0x5901, 1, 1, 11, 0x0e01) == 0 && ev171(0x5901, 10, 0x0e01) == 0, "w1035 hwtc: the OLT's port and ME 171 at P");
	hexrow("f8 00 00 00 f8 00 00 01 00 0f 80 00 00 00 03 20", row);   /* untagged IPv4 -> VID 100 */
	expect(ev_row(0x5901, row) == 0, "w1035 hwtc: the OLT's untagged-IPv4 row (at the head)");
	nb = omcid_ev_olt_rows(0x5901, before, 8);
	expect(nb == 4 && !memcmp(before[0], row, 16), "w1035 hwtc: 4 rows, the OLT's first, its 3 defaults after");
	(void)omcid_svc_intent_parse("2007", NULL, NULL, &in);
	expect(compile(&in) > 0, "w1035 hwtc: uvlan in force");
	nn = omcid_ev_olt_rows(0x5901, now, 8);
	expect(nn == nb && !memcmp(now, before, nb * 16u), "w1035 hwtc: the OLT reads its table in its order while uvlan is in force");
	memset(&in, 0, sizeof in);
	(void)compile(&in);
	nn = omcid_ev_olt_rows(0x5901, now, 8);
	expect(nn == nb && !memcmp(now, before, nb * 16u) && omcid_overlay_count() == 0, "w1035 hwtc: uvlan cleared: the table as before");
	memcpy(del, "\xf8\0\0\0\xf8\0\0\0", 8);
	memcpy(del + 8, d8, 8);
	(void)ev_row(0x5901, del);
	expect(omcid_ev_olt_rows(0x5901, now, 8) == 4, "w1035 hwtc: the OLT's delete of the untagged key leaves its default row");
}
OMCID_UTEST(t_place_hwtc_rows);

/* F6: an OLT Set naming an attribute the overlay overrides runs on the OLT's image (R2's port re-pointed to the VEIP; the OLT
 * re-sends attr 4 alone, its own PPTP pointer: stock2 answers 0 — ours refused it, the update seeing the overlay's TP type 11
 * with the OLT's pointer); the overrides wait for the compile. A Set naming none runs on the effective image (the port stays at P) */
static void t_place_set_olt_view(void)
{
	struct omcid_intent none;
	struct me *bp;
	u8 c[5], v[2];
	memset(&none, 0, sizeof none);
	fix(true);
	bridge(1);
	(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	(void)mib_me_create(&M, 11, 0x0101, NULL);
	expect(port(0x5901, 1, 1, 1, 0x0101) == 0 && compile(&none) > 0, "w1035 set: R2 in force (port at P)");
	bp = mib_me_find(&M, 47, 0x5901);
	expect(bp && bp->data[3] == 11, "w1035 set: the handlers see TP type 11");
	set_be16(c, 0x0008);
	c[2] = 4;
	expect(olt(OMCI_ACT_SET, 47, 0x5901, c, 3) == 0 && bp->data[3] == 11 && get_be16(bp->data + 4) == 0x0e01,
	       "w1035 set: a Set of attr 13 (not overridden) runs on the effective image: the port stays at P");
	set_be16(c, 0x1000);
	set_be16(c + 2, 0x0101);
	expect(olt(OMCI_ACT_SET, 47, 0x5901, c, 4) == 0, "w1035 set: the OLT re-sends attr 4 alone (its own pointer): 0, as stock2");
	expect(bp->data[3] == 1 && get_be16(bp->data + 4) == 0x0101, "w1035 set: ... the OLT's values in force until the compile");
	expect(olt_get(47, 0x5901, 3, v, 1) == 0 && v[0] == 1, "w1035 set: the OLT reads its TP type 1");
	expect(compile(&none) >= 0 && bp->data[3] == 11 && get_be16(bp->data + 4) == 0x0e01, "w1035 set: the compile re-applies R2");
	expect(olt_get(47, 0x5901, 4, v, 2) == 0 && get_be16(v) == 0x0101, "w1035 set: ... and the OLT reads its own pointer");
}
OMCID_UTEST(t_place_set_olt_view);

/* F6: R4's candidate is R2's: a ME 171 on a bridge port whose PPTP the module lacks stays where the OLT put it. Mutant: the
 * module has that PPTP -> re-pointed to P */
static void t_place_r4_absent_uni(void)
{
	struct omcid_intent none;
	memset(&none, 0, sizeof none);
	for (int have = 0; have < 2; have++) {
		fix(true);
		bridge(1);
		if (have) {
			(void)mib_me_create(&M, 11, 0x0102, NULL);
			(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0102, 1);
		}
		expect(port(0x0102, 1, 1, 1, 0x0102) == 0, "w1035 r4: a port on PPTP 0x0102");
		expect(ev171(0x0102, 0, 0x0102) == 0, "w1035 r4: the OLT's ME 171 on it (association 0)");
		(void)compile(&none);
		if (!have)
			expect(!ov_find(OMCID_OV_ATTR, 171, 0x0102, 1) && !ov_find(OMCID_OV_ATTR, 171, 0x0102, 7),
			       "w1035 r4: PPTP 0x0102 absent -> the ME 171 is not re-pointed");
		else
			expect(ov_find(OMCID_OV_ATTR, 171, 0x0102, 1) && ov_find(OMCID_OV_ATTR, 171, 0x0102, 7),
			       "w1035 r4 mutant: the module has PPTP 0x0102 -> re-pointed to P");
	}
}
OMCID_UTEST(t_place_r4_absent_uni);

/* F6: the Service Map's document with every bound of the model filled (24 services of 8 GEM ports, 8 VIDs each way, every text
 * at its length, 16 T-CONTs, 8 conflicts / unknowns, 16 translation pairs, a full overlay store) fits the daemon's buffer: the
 * 48 KiB one did not — a map that large was silently not written, its predecessor left standing */
static void t_svc_doc_bound(void)
{
	static char doc[OMCID_SVC_DOC_CAP + 1];
	struct omcid_pl_map *m;
	char note[OMCID_OV_NOTE], one[256];
	u32 n, ov;
	fix(true);
	m = (struct omcid_pl_map *)(uintptr_t)omcid_place_map();   /* the model the compile fills, filled to its bounds */
	memset(m, 0, sizeof *m);
	m->compiled = m->has_p = m->has_lan = true;
	m->mib_gen = m->compiled_ms = 0xffffffffu;
	m->p_cls = m->p_inst = m->lan_bridge = m->lan_port = 0xffff;
	m->lan_rule = 255;
	m->nsvc = OMCID_PL_SVC_MAX;
	for (u32 i = 0; i < OMCID_PL_SVC_MAX; i++) {
		struct omcid_pl_svc *s = &m->svc[i];
		s->me47 = s->bridge = s->tp_cls = s->tp_inst = 0xffff;
		s->port_num = 255;
		s->ngem = OMCID_PL_GEMS;
		s->nus = s->nds = OMCID_PL_VIDS;
		s->mc = s->absent_uni = true;
		s->igmp.has_sub = s->igmp.has_prof = true;
		s->igmp.sub = s->igmp.prof_cls = s->igmp.prof_inst = 0xffff;
		s->igmp.version = s->igmp.us_ctrl = s->igmp.ds_ctrl = 255;
		s->igmp.groups = 0xffffffffu;
		for (u32 k = 0; k < OMCID_PL_GEMS; k++) {
			struct omcid_pl_gem *g = &s->gem[k];
			g->id = g->ctp = g->tcont = g->alloc = g->queue = g->q_prio = 0xffff;
			g->dir = 3;
			g->pbits = 0xff;
			g->has_pbits = g->has_tcont = g->has_alloc = g->has_queue = g->has_up = g->has_down = true;
			g->q_weight = 255;
			g->q_policy = 2;
			g->up.cir = g->up.pir = g->down.cir = g->down.pir = 0xffffffffu;
		}
		for (u32 k = 0; k < OMCID_PL_VIDS; k++) {
			s->us[k].router_vid = s->us[k].olt_vid = s->ds[k].router_vid = s->ds[k].olt_vid = 4095;
			s->us[k].pcp = 7;
			s->us[k].ety = 255;
		}
		s->role = "broadcast";
		s->delivered = "unknown";
		memset(s->why, 'x', sizeof s->why - 1u);
		s->rules = 0x7f;
	}
	m->untag_placed = m->mgmt_placed = true;
	m->tr_placed = 0xffff;
	m->mgmt_delivered = 1;
	m->intent.has_untag = 1;
	m->intent.untag.to_vid = 4094;
	m->intent.n_tr = OMCID_INTENT_TR_MAX;
	for (u32 i = 0; i < OMCID_INTENT_TR_MAX; i++) {
		m->intent.tr[i].from_vid = m->intent.tr[i].to_vid = 4094;
		m->intent.tr[i].from_pcp = m->intent.tr[i].to_pcp = 7;
		memset(m->tr_st[i].why, 'x', sizeof m->tr_st[i].why - 1u);
		m->tr_st[i].carried = 2;
	}
	memset(m->untag_st.why, 'x', sizeof m->untag_st.why - 1u);
	memset(m->mgmt_st.why, 'x', sizeof m->mgmt_st.why - 1u);
	m->untag_st.carried = m->mgmt_st.carried = 2;
	m->intent.mgmt_vid = 4094;
	m->intent.n_ref = OMCID_INTENT_REF_MAX;
	for (u32 i = 0; i < OMCID_INTENT_REF_MAX; i++) {
		memset(m->intent.ref[i].opt, 'x', sizeof m->intent.ref[i].opt - 1u);
		memset(m->intent.ref[i].text, 'x', sizeof m->intent.ref[i].text - 1u);
		memset(m->intent.ref[i].why, 'x', sizeof m->intent.ref[i].why - 1u);
	}
	m->nconf = OMCID_PL_CONF_MAX;
	for (u32 i = 0; i < OMCID_PL_CONF_MAX; i++) {
		m->conf[i].rule = 255;
		memset(m->conf[i].text, 'x', sizeof m->conf[i].text - 1u);
	}
	m->nunk = OMCID_PL_UNK_MAX;
	for (u32 i = 0; i < OMCID_PL_UNK_MAX; i++) {
		m->unk[i].cls = m->unk[i].inst = 0xffff;
		m->unk[i].raw = 0xffffffffu;
		memset(m->unk[i].field, 'x', sizeof m->unk[i].field - 1u);
	}
	m->ntc = OMCID_PL_TC_MAX;
	for (u32 i = 0; i < OMCID_PL_TC_MAX; i++) {
		m->tc[i].inst = m->tc[i].alloc = 0xffff;
		m->tc[i].ngem = OMCID_PL_GEMS;
		for (u32 k = 0; k < OMCID_PL_GEMS; k++)
			m->tc[i].gems[k] = 0xffff;
	}
	omcid_svc_set_pid(0xffffffffu);
	n = omcid_svc_doc(doc, sizeof doc);
	/* the overlay store's entries, each at its widest (the renderer's members: op, class, inst, attr, rule "R%u" in 4 B, note) */
	memset(note, 'x', sizeof note - 1u);
	note[sizeof note - 1u] = 0;
	ov = (u32)snprintf(one, sizeof one, "{\"op\":\"local\",\"class\":65535,\"inst\":65535,\"attr\":null,\"rule\":\"R25\",\"note\":\"%s\"},",
			   note) * OMCID_OV_MAX;
	SAY("  svc doc bound: the model at its bounds %u B + the overlay at its bound %u B, buffer %u B\n", (unsigned)n, (unsigned)ov,
	    (unsigned)OMCID_SVC_DOC_CAP);
	expect(n > 0 && n + ov <= OMCID_SVC_DOC_CAP, "w1035 svc doc: the model with every bound filled fits the daemon's buffer");
	expect(n > 49152u, "w1035 svc doc: ... which the 48 KiB buffer did not hold");
	omcid_svc_set_pid(0);
	omcid_place_reset();
}
OMCID_UTEST(t_svc_doc_bound);

/* F6: an OLT that never leaves 1 s of quiet: its reads alone (a frame every 0.5 s) hold the compile back 10 s after its last
 * placement write at most — it waited for good; writes that keep coming (the OLT still provisioning) still hold it back */
static void t_svc_tick_max(void)
{
	u32 t = 100;
	fix(true);
	bridge(1);   /* a write to class 45 */
	omcid_svc_tick(&C, t);
	for (t = 600; t < 30000; t += 500) {   /* the OLT keeps writing: a Set of ME 45 every 0.5 s */
		omcid_svc_olt_frame(45, OMCI_ACT_SET);
		omcid_svc_tick(&C, t);
	}
	expect(!omcid_place_map()->compiled, "w1035 tick: writes every 0.5 s for 30 s: no compile (still provisioning)");
	for (; t < 39500; t += 500) {
		omcid_svc_olt_frame(256, OMCI_ACT_GET);
		omcid_svc_tick(&C, t);
	}
	expect(!omcid_place_map()->compiled, "w1035 tick: then reads every 0.5 s: no compile within 10 s of the last write");
	for (; t <= 41000 && !omcid_place_map()->compiled; t += 500) {
		omcid_svc_olt_frame(256, OMCI_ACT_GET);
		omcid_svc_tick(&C, t);
	}
	expect(omcid_place_map()->compiled && omcid_place_map()->compiled_ms >= 39500 && omcid_place_map()->compiled_ms <= 40000,
	       "w1035 tick: ... the compile runs 10 s after the last write, the reads going on");
	{
		u32 c0 = omcid_place_map()->compiled_ms;
		for (t += 500; t < 80000; t += 500) {
			omcid_svc_olt_frame(256, OMCI_ACT_GET);
			omcid_svc_tick(&C, t);
		}
		expect(omcid_place_map()->compiled_ms == c0, "w1035 tick: reads alone, however many, compile nothing more");
	}
}
OMCID_UTEST(t_svc_tick_max);
