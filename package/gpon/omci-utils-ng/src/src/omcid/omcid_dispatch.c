/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_dispatch.c — the central router msg_handle (PURE tier).
 *
 * DATA shape: SPEC_transport_mib §4.2 — rsp_create (echo TCI/MT) -> drop a response/malformed frame -> find the
 * ME instance -> resolve the me_class -> me_class->actions[MT] -> lock -> call -> unlock. A NULL action slot is
 * OMCI_MR_CMD_NOT_SUPPORTED; an unknown class is OMCI_MR_UNKNOWN_ME; a known class with no instance is
 * OMCI_MR_UNKNOWN_ME_INST. The MIC + framing are the codec's (omcid_omci.c).
 * An OLT frame's answer then takes the persona's rule, or with no persona THE DEFAULT POLICY (TASKS #689, omcid_persona.h):
 * a refused configuration request stored (omcid_accept.c) and answered done; a request on what is stored answered from the
 * store before the class lookup; a probe keeps the codes above.
 */
#include "omcid.h"
#include "omcid_overlay.h"   /* TASKS #672: the OLT never sees the overlay (W973) */
#include "omcid_svc.h"
#include "omcid_place.h"   /* TASKS #696: an OLT ME 171 takes back the slot a LOCAL one holds */
#include "omcid_alarm.h"   /* omcid_notify_rx */
#include "omcid_persona.h" /* TASKS #687: the persona's answer rule */
#include "omcid_asked.h"   /* W1158 (TASKS #738): the ledger of what the OLT asked and how it was answered */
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

/* TASKS #687 (W1064): an OLT frame's answer as the persona's OEM gives it (omcid_persona_answer: under a promiscuous persona
 * a failing Create / Delete / Set / Get / Set table answers success, omcid_persona.h); with no persona, the default policy's
 * answer (TASKS #689, W1066: a refused configuration request stored and answered done, omcid_accept.c) */
static const struct omci_msg *g_olt_msg;
static struct mib *g_olt_mib;

/* W1158 (TASKS #738, omcid_asked.h): what this OLT request was and how each step answered it — filled along the paths below
 * (the result before and after the answer rule, the store), recorded by msg_handle once the answer is built. Observes only. */
static struct omcid_asked_obs g_ob;
static bool g_ob_on;

/* the answer framed: an OLT frame's extended answer first takes the stock ONT's content length (TASKS #745,
 * omcid_persona_ext_shape) — every path below ends here */
static int finish(struct omci_rsp *rsp, u8 *out, u32 cap, u32 *out_len)
{
	int rc;
	if (g_olt_msg)
		omcid_persona_ext_shape(g_olt_msg, rsp);
	g_olt_msg = NULL;
	rc = omci_rsp_finalize(rsp, out, cap, out_len);
	return rc != 0 ? rc : (int)*out_len;
}

/* Build a result-only response (the error/ack case: result byte, the rest zero-padded by the codec). */
static int result_only(struct omci_rsp *rsp, u8 result, u8 *out, u32 cap, u32 *out_len)
{
	omci_rsp_put_u8(rsp, result);
	g_ob.own = omcid_asked_result(g_ob.action, rsp);
	if (g_olt_msg && omcid_persona_answer(g_olt_mib, g_olt_msg, rsp)) {
		g_failed = false;   /* answered success (a persona's rule or the default policy's, TASKS #689) */
		g_ob.rewritten = true;
	}
	g_ob.result = omcid_asked_result(g_ob.action, rsp);
	return finish(rsp, out, cap, out_len);
}

static int handle(struct omci_ctx *ctx, struct mib *mib, const u8 *req, u32 req_len, u8 *rsp, u32 rsp_cap)
{
	struct omci_msg m;
	struct omci_rsp r;
	struct me *me, transient;
	const struct me_class *cls;
	me_action_fn handler;
	u32 out_len = 0;

	bool olt;
	g_failed = true;
	g_olt_msg = NULL;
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
	if (olt) {
		memset(&g_ob, 0, sizeof g_ob);
		g_ob.cls = m.class_id;
		g_ob.inst = m.instance;
		g_ob.tci = m.tci;
		g_ob.action = m.action;
		g_ob.content = m.content;
		g_ob.content_len = m.content_len;
		g_ob.own = g_ob.result = 0xff;   /* (no answer until one is built: an AR=0 download section stays so) */
		g_ob_on = true;
	}

	omci_rsp_start(&r, &m);
	g_olt_msg = olt ? &m : NULL;   /* (TASKS #687) the persona's answer rule: OLT frames only */
	omcid_resource_begin();        /* W1079: what this frame's handling could not fit (omcid_persona.h) */
	(void)omcid_persona_value_take();   /* W1164: no OEM value refusal of an earlier frame carries over */
	g_olt_mib = mib;

	/* W1189 (TASKS #734, omcid_profile.h R5; TASKS #739 item 6 before it): THE FIXED ANSWER — a row of the owner's
	 * gpon.onu.persona_answer for this (class, action[, instance]), else a fixed_answers row of the base, else of the stack,
	 * decides the answer before every other path: its result alone, NOTHING carried out (no store, no answer rule, no handler,
	 * no driver). A success answer carries no data (a Get: no attribute); a Create answered 0 creates nothing. OLT frames
	 * only; no row = this is never true (every answer the engine's). The ledger records the owner's row as answer `owner`
	 * with the row's text, the stock ONT's own as `as_oem` (omcid_asked.h). W1208: a row may name the request's attribute
	 * MASK (the content's first two bytes of a Set / Get / Get next / Get current data / Set table); a write answered 0
	 * here counts in the MIB data sync like one carried out — G.988's counter of the successful Creates, Deletes and Sets
	 * the OLT's MIB copy now holds, and the stock ONT's own rule on this path (W1201 §2.3: the FGW5 increments it at once
	 * for the requests its not-supported handler answers 0) */
	if (olt) {
		u8 ar = 0;
		const struct omng_prow *row = NULL;
		/* (the content's first two bytes whatever the action: a row names a mask only for an action whose request carries
		 * one — omng_prow_action_masked, the loader's and the row grammar's rule — so a Create's never meets a mask) */
		u16 rmask = m.content_len >= 2 ? get_be16(m.content) : 0;
		if (omcid_persona_fixed(m.class_id, m.action, m.instance, rmask, &ar, &row)) {   /* profile-mutant:answer_first */
			omci_rsp_put_u8(&r, ar);
			g_failed = ar != OMCI_MR_OK;
			if (ar == OMCI_MR_OK && (m.action == OMCI_ACT_CREATE || m.action == OMCI_ACT_DELETE ||
						 m.action == OMCI_ACT_SET || m.action == OMCI_ACT_SET_TABLE))
				mib_data_sync_bump(mib);   /* profile-mutant:answer_sync */
			g_ob.fixed = true;
			g_ob.owner = row;
			g_ob.own = g_ob.result = omcid_asked_result(m.action, &r);
			/* the result is the row's; the frame stays the stock ONT's (finish: the extended lengths in force, W1163) */
			return finish(&r, rsp, rsp_cap, &out_len);
		}
	}

	/* TASKS #748 (W1171): a stock ONT whose stack refuses a class outside its class set before any handler (quirk
	 * unknown_class_4: CIG's MecMgr — its receive path looks the class up in libmib's tables and answers 4, every other byte
	 * 0, for every message type: W1171's harness, Get / Set / Create / Delete / Get current data of 336, 297, 48, 79, 65529,
	 * 347 and 287) — answered so whatever the module holds of the class (its own ME 287 included); nothing carried out */
	if (olt && omcid_persona_quirk(OMCID_PQ_UNKNOWN_CLASS_4) && !omcid_persona_known(m.class_id))
		return result_only(&r, (u8)OMCI_MR_UNKNOWN_ME, rsp, rsp_cap, &out_len);

	me  = mib_me_find(mib, m.class_id, m.instance);
	cls = mib_class_lookup(mib, m.class_id);
	/* ME 287 (OMCI) has no MIB instance: stock2 serves instance 0 from a transient ME (msg_handle 0x4096de;
	 * omcid_me_selfdesc.c) */
	if (!me && m.action != OMCI_ACT_CREATE && omcid_selfdesc_transient(cls, m.class_id, m.instance, &transient))
		me = &transient;

	/* TASKS #689 (W1066): THE DEFAULT POLICY — a request on what the module STORED for the OLT (an entity it created and the
	 * module could not, an instance it configured that the module lacks) is answered from the store (omcid_accept.c); a probe
	 * of a configured-only one falls through to omcid's own answer. No persona selected only; OLT frames only. */
	if (olt && !me && omcid_accept_serve(ctx, mib, &m, &r)) {
		omcid_svc_olt_frame(m.class_id, m.action);   /* TASKS #696: a write kept there is the OLT's plan too (R5 reads it) */
		g_failed = r.clen && r.content[0] != OMCI_MR_OK;
		g_ob.served = true;
		g_ob.own = g_ob.result = omcid_asked_result(m.action, &r);
		return finish(&r, rsp, rsp_cap, &out_len);
	}
	if (!cls)
		return result_only(&r, OMCI_MR_UNKNOWN_ME, rsp, rsp_cap, &out_len);
	/* TASKS #672 (W970 §0, W973): the OLT's frame — its activity times the compile (omcid_svc.c); a LOCAL instance of the
	 * overlay is not the OLT's: it answers as an absent one, and an OLT Create of an id of a LOCAL family takes the id back
	 * (ours goes, with what its id names: a ME 84 Create at our bridge port's id too — else the OLT's filter would bind our
	 * port, where stock2 refuses a ME 84 with no ME 47 — W1030 F3); a Create the class does not take answers as it would */
	if (olt) {
		omcid_svc_olt_frame(m.class_id, m.action);
		/* TASKS #696: an ME 171 of the OLT's naming a LAN whose ext-VLAN slot a LOCAL one of ours holds takes it back first */
		if (m.class_id == 171 && (m.action == OMCI_ACT_CREATE || m.action == OMCI_ACT_SET))
			omcid_place_olt_ev(ctx, mib, m.action, m.instance, m.content, m.content_len);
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
		if (!me) {
			omcid_resource_mark(OMCID_RES_MIB);   /* W1079: no room for the ME (a resource refusal, never answered done) */
			return result_only(&r, OMCI_MR_PROC_ERR, rsp, rsp_cap, &out_len);
		}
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
		/* TASKS #687 (W1065): a promiscuous persona's Get answers the supported attributes only (omcid_persona_get_mask) */
		struct omci_msg pm;
		u8 pmc[OMCI_EXT_CONTENT_MAX];
		const struct omci_msg *mp = &m;
		if (olt && m.action == OMCI_ACT_GET && m.content_len >= 2 && m.content_len <= sizeof pmc) {
			u16 mk = get_be16(m.content), keep = omcid_persona_get_mask(mib, me, mk);
			if (keep != mk) {
				pm = m;
				memcpy(pmc, m.content, m.content_len);
				set_be16(pmc, keep);
				pm.content = pmc;
				mp = &pm;
				omcid_persona_note_get(&m, mk & (u16)~keep);
			}
		}
		if (ctx)
			mib->ctx = ctx;
		if (view)
			omcid_overlay_view_begin(me);
		hr = handler(ctx, mib, me, mp, &r);
		if (view)
			omcid_overlay_view_end(me);
		if (oset)
			omcid_overlay_set_end(mib_me_find(mib, m.class_id, m.instance));
		/* TASKS #689 (W1066): what the default policy HELD for this ME (a value its class refused): read by an OLT Get, ended
		 * by a Set the class accepts or by its Delete */
		if (olt && me != &transient)
			g_ob.held_read = omcid_accept_after(mib, me, &m, &r);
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

	g_ob.own = omcid_asked_result(m.action, &r);
	/* W1164: the stock ONT refuses the value (omcid_set_perm: a persona `refuse` rule) — its answer stands, no answer rule
	 * rewrites it (the default policy would store a refused value and answer it done) */
	g_ob.oem_value = g_olt_msg && omcid_persona_value_take();
	if (g_olt_msg && !g_ob.oem_value && omcid_persona_answer(mib, &m, &r)) {
		g_failed = false;
		g_ob.rewritten = true;
	}
	g_ob.result = omcid_asked_result(m.action, &r);
	return finish(&r, rsp, rsp_cap, &out_len);
}

/* the central router (above) and, for an OLT request, its record (W1158, TASKS #738: omcid_asked.h — the ledger reads what the
 * paths above set; it changes no answer) */
int msg_handle(struct omci_ctx *ctx, struct mib *mib, const u8 *req, u32 req_len, u8 *rsp, u32 rsp_cap)
{
	struct omcid_asked_obs prev = g_ob;   /* (a frame handled inside another's handling keeps the outer one's record) */
	bool prev_on = g_ob_on;
	int rc;
	g_ob_on = false;
	rc = handle(ctx, mib, req, req_len, rsp, rsp_cap);
	if (g_ob_on) {
		g_ob.cause = omcid_resource_cause();
		omcid_asked_note(&g_ob);
	}
	g_ob = prev;
	g_ob_on = prev_on;
	return rc;
}
