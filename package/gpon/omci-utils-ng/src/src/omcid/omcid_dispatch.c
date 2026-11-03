/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_dispatch.c — the central router msg_handle (PURE tier).
 *
 * DATA shape: SPEC_transport_mib §4.2 — rsp_create (echo TCI/MT) -> drop a response/malformed frame -> find the
 * ME instance -> resolve the me_class -> me_class->actions[MT] -> lock -> call -> unlock. A NULL action slot is
 * OMCI_MR_CMD_NOT_SUPPORTED; an unknown class is OMCI_MR_UNKNOWN_ME; a known class with no instance is
 * OMCI_MR_UNKNOWN_ME_INST. The MIC + framing are the codec's (omcid_omci.c).
 */
#include "omcid.h"
#include "omcid_overlay.h"   /* TASKS #672: the OLT never sees the overlay (W973) */
#include "omcid_svc.h"
#include "omcid_alarm.h"   /* omcid_notify_rx */
#include "base/base.h"
#include <string.h>
#include <errno.h>

/* ---- the retransmission cache (omcid.h; stock2 service_retransmission 0x409dc8 + the action thread's store
 * 0x409a84-0x409acc + mib_reset's clear 0x40c704). Slot = TCI >> 15 (`srl v0,s1,8; srl v0,7; sll v0,3` @0x409dd8: ctx+1512
 * + 8 * priority = {u8 valid, u16 tci, msg *copy}). One daemon, one context: file-static as stock2's ctx fields. ---- */
static struct { bool valid; u16 tci; u32 len; u8 rsp[OMCI_FRAME_MAX]; } retx[2];

bool omcid_retx_lookup(const u8 *req, u32 req_len, const u8 **out, u32 *out_len)
{
	u16 tci;
	u32 s;
	if (!req || req_len < 3)
		return false;
	tci = (u16)((u32)req[0] << 8 | req[1]);
	s = tci >> 15;
	if (!retx[s].valid || retx[s].tci != tci)
		return false;
	/* stock2 (@0x409e0a-0x409e18): a cached message without AK is dropped from the cache's use ("service_retransmission -
	 * Drop message with Ak == 0") and the request goes on to the dispatch; only AK responses are ever stored, so this
	 * is the same test */
	if (!omci_rsp_wants_reply(retx[s].rsp, retx[s].len))
		return false;
	*out = retx[s].rsp;
	*out_len = retx[s].len;
	return true;
}

void omcid_retx_store(const u8 *req, u32 req_len, const u8 *rsp, u32 rsp_len)
{
	u32 s;
	if (!req || req_len < 2 || !rsp || rsp_len > sizeof retx[0].rsp || !omci_rsp_wants_reply(rsp, rsp_len))
		return;
	s = req[0] >> 7;
	retx[s].tci = (u16)((u32)req[0] << 8 | req[1]);
	retx[s].len = rsp_len;
	memcpy(retx[s].rsp, rsp, rsp_len);
	retx[s].valid = true;
}

void omcid_retx_clear(void)
{
	retx[0].valid = retx[1].valid = false;
}

/* stock2 msg_handle 0x4095b8's return, for failsafe mode (omcid_core.c): non-zero on the -9 paths (@0x4096c4-0x4096da
 * a response / DB / out-of-range / unknown-device request with AK cleared; @0x409692 unknown instance, result 5;
 * @0x4097f2 unknown class, result 4; @0x409862 unsupported action, result 2) and when the class's action handler returns
 * non-zero (@0x4098aa-0x4098b0, its return IS msg_handle's). INFERENCE: a handler of ours that answers a result other than
 * 0 is one whose stock2 twin returned non-zero (DATA for the generic Set: set_action_handle 0x42a154 returns the set
 * core's error, 0x42a1c2 / 0x42a23a). */
static bool g_failed;

bool omcid_msg_handle_failed(void) { return g_failed; }

/* the result the handler put in the answer (its first content byte), else its return */
static u8 rsp_result(const struct omci_rsp *r, enum omci_result hr)
{
	return r->clen ? r->content[0] : (u8)hr;
}

/* Build a result-only response (the error/ack case: result byte, the rest zero-padded by the codec). */
static int result_only(struct omci_rsp *rsp, u8 result, u8 *out, u32 cap, u32 *out_len)
{
	omci_rsp_put_u8(rsp, result);
	return omci_rsp_finalize(rsp, out, cap, out_len) == 0 ? (int)*out_len : -ENOBUFS;
}

int msg_handle(struct omci_ctx *ctx, struct mib *mib, const u8 *req, u32 req_len, u8 *rsp, u32 rsp_cap)
{
	struct omci_msg m;
	struct omci_rsp r;
	struct me *me, transient;
	const struct me_class *cls;
	me_action_fn handler;
	u32 out_len = 0;
	int rc;

	bool olt;
	g_failed = true;
	if (!mib || !req || !rsp)
		return -EINVAL;
	olt = mib->origin == OMCID_ORIGIN_OLT;

	/* parse + validate (bad device id / MIC / short frame -> drop, SPEC §4.2) */
	if (omci_parse(req, req_len, &m) != 0)
		return 0;
	/* a response (AK set), a DB-set frame, or an action outside the request set -> drop with no reply */
	if (m.ak || m.db || m.action < OMCI_ACTION_MIN || m.action > OMCI_ACTION_MAX)
		return 0;
	/* an accepted extended request switches the ONU's notifications to the extended format until MIB-Reset (stock2
	 * msg_handle @0x409614-0x409636; the latch is the alarm group's) */
	omcid_notify_rx(&m);

	omci_rsp_start(&r, &m);

	me  = mib_me_find(mib, m.class_id, m.instance);
	cls = mib_class_lookup(mib, m.class_id);
	/* ME 287 (OMCI) has no MIB instance: stock2 serves instance 0 from a transient ME (msg_handle 0x4096de;
	 * omcid_me_selfdesc.c) */
	if (!me && m.action != OMCI_ACT_CREATE && omcid_selfdesc_transient(cls, m.class_id, m.instance, &transient))
		me = &transient;

	if (!cls)
		return result_only(&r, OMCI_MR_UNKNOWN_ME, rsp, rsp_cap, &out_len);
	/* TASKS #672 (W970 §0, W973): the OLT's frame — its activity times the compile (omcid_svc.c); a LOCAL instance of the
	 * overlay is not the OLT's: it answers as an absent one, and an OLT Create of an id of a LOCAL family takes the id back
	 * (ours goes, with what its id names: a ME 84 Create at our bridge port's id too — else the OLT's filter would bind our
	 * port, where stock2 refuses a ME 84 with no ME 47 — W1030 F3); a Create the class does not take answers as it would */
	if (olt) {
		omcid_svc_olt_frame(m.class_id, m.action);
		if (me != &transient && omcid_overlay_is_local(m.class_id, m.instance)) {
			if (m.action == OMCI_ACT_CREATE && cls->actions[OMCI_ACT_CREATE]) {
				omcid_overlay_yield(ctx, mib, m.class_id, m.instance);
				me = mib_me_find(mib, m.class_id, m.instance);
			} else {
				me = NULL;
			}
		}
	}
	/* DATA (stock2 create_handle_helper @0x429c34): an existing instance -> "OLT tried to create ME %u@%u that already
	 * exists", result 7, nothing touched */
	if (me && m.action == OMCI_ACT_CREATE)
		return result_only(&r, OMCI_MR_INSTANCE_EXISTS, rsp, rsp_cap, &out_len);

	if (!me) {
		if (m.action != OMCI_ACT_CREATE)
			return result_only(&r, OMCI_MR_UNKNOWN_ME_INST, rsp, rsp_cap, &out_len);
		/* Create on a supported class: none of the stub classes (2/256/257) is OLT-created, so the slot is
		 * NULL -> CMD_NOT_SUPPORTED. TODO (later): create the instance, then call actions[CREATE]
		 * (SPEC_me_handlers create path). */
		if (!cls->actions[OMCI_ACT_CREATE])
			return result_only(&r, OMCI_MR_NOT_SUPPORTED, rsp, rsp_cap, &out_len);
		me = mib_me_create(mib, m.class_id, m.instance, NULL);
		if (!me)
			return result_only(&r, OMCI_MR_PROC_ERR, rsp, rsp_cap, &out_len);
	}

	handler = me->cls ? me->cls->actions[m.action] : NULL;
	if (!handler)
		return result_only(&r, OMCI_MR_NOT_SUPPORTED, rsp, rsp_cap, &out_len);

	/* lock -> call -> unlock. TODO (SPEC §4.2): the daemon takes the per-ME read/write lock here (and the
	 * MIB-wide write lock for MIB-Reset/Delete instead); the skeleton's depth guard proves the wrap + no
	 * double-lock (omcid.h struct mib_lock). */
	mib_lock(mib);
	{
		/* the request's context is the one every hook reached from this handler runs under (mib_me_delete's
		 * shutdown hooks included — a MIB built ctx-less by mib_init still tears down through the driver) */
		struct omci_ctx *prev = mib->ctx;
		enum omci_result hr;
		/* TASKS #672: an OLT read sees the OLT's values, never the overlay's; an OLT Set naming an attribute the overlay
		 * overrides runs on the OLT's image, as stock2 would on its MIB, and the ME's overrides wait for the next compile
		 * (omcid_overlay.h) */
		bool view = olt && (m.action == OMCI_ACT_GET || m.action == OMCI_ACT_GET_NEXT || m.action == OMCI_ACT_GET_CURRENT);
		bool oset = olt && m.action == OMCI_ACT_SET && m.content_len >= 2 &&
			    omcid_overlay_set_begin(me, get_be16(m.content));
		if (ctx)
			mib->ctx = ctx;
		if (view)
			omcid_overlay_view_begin(me);
		hr = handler(ctx, mib, me, &m, &r);
		if (view)
			omcid_overlay_view_end(me);
		if (oset)
			omcid_overlay_set_end(mib_me_find(mib, m.class_id, m.instance));
		mib->ctx = prev;
		g_failed = hr != OMCI_MR_OK && hr != OMCI_RESULT_NO_REPLY;
		/* TASKS #672: a row the OLT wrote may have taken ours' place; a Delete drops the ME's entries */
		if (olt && (m.action == OMCI_ACT_SET || m.action == OMCI_ACT_SET_TABLE || m.action == OMCI_ACT_DELETE))
			omcid_overlay_olt_wrote(mib, m.class_id, m.instance, m.action,
						m.action == OMCI_ACT_SET && m.content_len >= 2 ? get_be16(m.content) : 0,
						rsp_result(&r, hr));
		if (hr == OMCI_RESULT_NO_REPLY) {   /* the handler declines a reply (ME 7, an AR=0 Download Section) */
			mib_unlock(mib);
			return 0;
		}
	}
	mib_unlock(mib);

	rc = omci_rsp_finalize(&r, rsp, rsp_cap, &out_len);
	if (rc != 0)
		return rc;
	return (int)out_len;
}
