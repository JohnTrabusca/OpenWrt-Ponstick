/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_place.h — the PLACEMENT COMPILER of TASKS #672 (port_scoping/a4_specs/W970_672_core_build_plan.md §1.1, rules R1-R7):
 * (the OLT's MIB, the router point P, the local intent) -> the overlay (omcid_overlay.h) + the Service Map's model (rendered by
 * omcid_svc.c). PURE tier (host + mips). Part 1's own: Parts 2 / 3 reach it only through omcid_svc.h.
 *
 * WHAT IT READS: the OLT's view of the MIB only — an attribute the overlay overrides is read as its shadow, a LOCAL instance
 * is not there (omcid_overlay.h) — so a compile is a function of (the OLT's MIB, the intent) and compiling twice changes
 * nothing. It reads no driver.
 * P, the router point: the MIB's VEIP (ME 329) when it has one, else its PPTP Ethernet UNI (ME 11) — the first instance. DATA
 * (unpacked/stock2/rootfs/etc/mibs): the `*v*` templates carry ME 329 AND hidden PPTPs (`? 11 0x0101`: data_1v_4q.ini:49,
 * data_1v_8q.ini:53), the others ME 11 and no ME 329; gpon.onu.uni_type chooses the template (omcid_config.c Phase 1), so the
 * VEIP-first test IS uni_type's meaning, read where it took effect. A port on a VEIP template's hidden PPTP is not at P: R1
 * refuses it the LAN until R2 re-points it (W1030 F6 corrected the old "exactly one of the two classes").
 * THE RULES (each an OMCID-FIX of port_scoping/omcid_build/OMCID_FIXES.md where it departs from stock2):
 *   R1 the LAN owner — only a bridge port whose TP is P binds LAN 0 (omcid_place_lan_owner, asked by bp_uni_core);
 *   R2 no port at P — the first bridge port on a UNI-side point (PPTP / VEIP) is realised at P (ME 47 attrs 3 / 4);
 *   R3 no UNI-side port — a LOCAL ME 47 at P in the bridge that carries the ANI ports;
 *   R4 ext-VLAN at P — the ME 171 associated with P; else the first ME 171 on a UNI-side point the module HAS (R2's test)
 *      realised at P (attrs 1 / 7); a VEIP id
 *      the MIB lacks resolves to P (TASKS #665: omcid_place_veip_fallback, asked by the ME 171 validate / update);
 *   R5 merge — ANI ports of another UNI-side bridge carrying a VID P's bridge lacks (not built: it changes no corpus session,
 *      W970 D5; listed as a conflict when its condition is met);
 *   R6 per-row ANI binding — a row of P's ME 171 whose G.988 padding (treatment word bits 29:20) is the port number of an
 *      ANI-side ME 47 in P's bridge: P's row keeps the tag, ONE LOCAL ME 171 (association 1) on that port's mapper does the
 *      per-GEM translation of every such row naming the port, with DISCARD defaults, and the port's ME 84 admits every kept
 *      VID (W1030 F1);
 *   R7 the local intent — uvlan / tvlan rows at P (a LOCAL ME 171 at P when the OLT made none, which keeps G.988 9.3.13's
 *      three default rows: no DISCARD over the untagged one, W1010) and mgmt_vlan's IP-host port (LOCAL ME 47 TP 4 + ME 84 +
 *      ME 171 association 3 + ME 79), every intent row byte-equal to vi_core.c's.
 *   After the realisation the map says, per setting, whether it is IN FORCE (the handler's row / port), why, and whether a
 *   service of the OLT carries what it sends (W1010: untag_st / tr_st / mgmt_st).
 */
#ifndef OMCID_PLACE_H
#define OMCID_PLACE_H
#include "base/base.h"
#include "omcid_svc.h"

struct omci_ctx;
struct mib;

/* R6 is realised (W966, 2026-10-29: F1 / F2 CONFIRMED on the spare, case A delivers). 0 = the Service Map reports R6's binding
 * and nothing is placed (W970 D7's fallback) */
#ifndef OMCID_PLACE_R6_REALISE
#define OMCID_PLACE_R6_REALISE 1
#endif

/* compile the overlay from the MIB in ctx->mib and the intent, realise it (omcid_overlay_apply) and keep the Service Map's
 * model: the number of entries in force, < 0 = a write was refused (the map says which in conflicts) */
int  omcid_place_compile(struct omci_ctx *ctx, const struct omcid_intent *in, u32 now_ms);
/* R1 (applied at once, inside bp_uni_core): may the bridge port (class 47, inst) bind LAN 0? true = its TP is P, or the MIB
 * has no router point to compare with (no ME 11 / 329: stock2's behaviour) */
bool omcid_place_lan_owner(struct omci_ctx *ctx, u16 bp_inst);
/* R4 / TASKS #665: an association to VEIP `ptr` the MIB lacks — the VEIP it binds to (true + *veip) when the MIB has exactly
 * one VEIP and no other ME 171 than `self` is bound to it by its own pointer; false = keep stock2's answer */
bool omcid_place_veip_fallback(struct mib *mib, u16 self, u16 ptr, u16 *veip);

/* OMCID-FIX(mapper forward pointer) (omcid_me_bridge.c): re-run the update of every 802.1p mapper whose interworking TP
 * pointers did not all resolve when it was written and now do (G.988: a pointer may name an ME created later). The number of
 * mappers refreshed. The compile calls it first. */
u32  omcid_bridge_pmapper_resolve(struct omci_ctx *ctx, struct mib *mib);

/* ---- the Service Map's model (omcid_svc.c renders it, W970 §2.2) ---- */
#define OMCID_PL_SVC_MAX  24u
#define OMCID_PL_VIDS     8u
#define OMCID_PL_CONF_MAX 8u
#define OMCID_PL_UNK_MAX  8u
#define OMCID_PL_TC_MAX   16u
#define OMCID_PL_VID_UNTAGGED (-1)    /* router_vid / olt_vid: untagged */
#define OMCID_PL_VID_NULL     (-2)    /* not established */
#define OMCID_PL_VID_ANY      (-3)    /* W995: every VID (a multicast flow with no VID list; an IGMP join as the router sent it) */
struct omcid_pl_vid { s32 router_vid, olt_vid; s8 pcp;    /* pcp -1 = null (the priority is copied or not set) */
		      u8 ety; };                         /* W998 (G10): the row's Ethertype filter (G.988 9.3.13 code; 0 = none) */
/* W979: what the OLT provisioned for one GEM port of a service (its CTP, ME 268, and what its pointers name), read at the compile.
 * A pointer that names no ME reads as absent (has_* false) */
struct omcid_pl_rate { u32 cir, pir; };            /* ME 280 attrs 1 / 2, bytes per second (G.988 9.2.12) */
#define OMCID_PL_GEMS 8u
struct omcid_pl_gem {
	u16 id, ctp;                      /* GEM port id (ME 268 attr 1), the CTP's instance */
	u8  dir;                          /* ME 268 attr 3 (G.988 9.2.3): 1 UNI-to-ANI (up), 2 ANI-to-UNI (down), 3 both */
	u8  pbits;                        /* bit p = p-bit p selects this GEM port (the service's 802.1p mapper); has_pbits */
	bool has_pbits, has_tcont, has_alloc, has_queue, has_up, has_down;
	u16 tcont, alloc;                 /* ME 262 instance (attr 2), its Alloc-ID (ME 262 attr 1; none = 0x00ff / 0xffff) */
	u16 queue, q_prio;                /* upstream priority queue (ME 268 attr 4 -> ME 277) and its priority (attr 6 bits 15:0) */
	u8  q_weight, q_policy;           /* ME 277 attr 8; the policy serving it: its scheduler's (ME 278 attr 3), else its
					   * T-CONT's (ME 262 attr 3) — 1 strict priority, 2 weighted round robin, else unknown */
	struct omcid_pl_rate up, down;    /* ME 268 attr 5 / attr 9 -> ME 280 */
};
/* W995 (G1): the multicast subscriber of the router's bridge port and its profile, as omcid's own handlers realise them
 * (msc_update, omcid_me_mcast.c; G.988 9.3.27 / 9.3.28) */
struct omcid_pl_igmp {
	bool has_sub, has_prof;
	u16 sub;                          /* ME 310 instance (= the router's bridge port, G.988 9.3.28) */
	u16 prof_cls, prof_inst;          /* ME 309 / 65531: the first package row's profile, else attr 2 */
	u8  version;                      /* 309 attr 1: 1-3 IGMP, 16 / 17 MLD v1 / v2 */
	u8  us_ctrl, ds_ctrl;             /* attr 5; attr 16 byte 0 (0 when a ZTE ME 65282 of the profile's id exists) */
	u16 us_tci, ds_tci;
	bool zte;                         /* a ZTE ME 65282 of the profile's id sets the downstream tags */
	u32 groups;                       /* the dynamic access control list's rows (309 attr 7 / 65531 attr 7) */
};
struct omcid_pl_svc {
	u16 me47, bridge, tp_cls, tp_inst;
	u8  port_num, ngem, nus, nds;
	bool mc;
	bool unbridged;                   /* W995 (G1): a multicast GEM IW TP no bridge port names (id mc:0x<281 inst>) */
	bool absent_uni;                  /* W995 (G3): its bridge serves only UNIs (PPTP / VEIP) this module does not have */
	struct omcid_pl_igmp igmp;        /* multicast only */
	struct omcid_pl_gem gem[OMCID_PL_GEMS];   /* sorted by GEM port id */
	struct omcid_pl_vid us[OMCID_PL_VIDS], ds[OMCID_PL_VIDS];
	const char *role;                 /* unicast | multicast | broadcast */
	const char *delivered;            /* yes | no | unknown */
	char why[144];
	u8  rules;                        /* bit n-1 = Rn */
};
struct omcid_pl_map {
	bool compiled;
	u32 mib_gen, compiled_ms;
	bool has_p, has_lan;
	u16 p_cls, p_inst, lan_bridge, lan_port;
	u8  lan_rule;
	u32 nsvc;
	struct omcid_pl_svc svc[OMCID_PL_SVC_MAX];
	struct omcid_intent intent;
	bool untag_placed, mgmt_placed;   /* W1010: IN FORCE after the realisation (the handler's row / port), not only decided */
	u16 tr_placed;                    /* bit i = tvlan entry i in force */
	s8  mgmt_delivered;               /* -1 null (no mgmt_vlan, or not placed: conflicts[] says why), 0 placed but no ANI
					   * port of the router point's bridge carries the VID, 1 placed and carried (W995 G8) */
	/* W1010: where each local setting stands, in plain words (the Service Map's local.untag.why / tvlan[].why / mgmt_why) and,
	 * for a PVID / translation in force, whether a service of the OLT carries the VID it sends (local.*.carried: -1 not judged —
	 * not in force —, 0 no, 1 yes, 2 unknown) */
	struct omcid_pl_local { char why[160]; s8 carried; } untag_st, tr_st[OMCID_INTENT_TR_MAX], mgmt_st;
	u32 nconf;
	struct { u8 rule; char text[128]; } conf[OMCID_PL_CONF_MAX];
	u32 nunk;
	struct { u16 cls, inst; char field[24]; u32 raw; } unk[OMCID_PL_UNK_MAX];
	/* W979: the T-CONTs with an Alloc-ID that no service's GEM port uses, with the GEM ports (outside every service) on them */
	u32 ntc;
	struct { u16 inst, alloc; u8 ngem; u16 gems[OMCID_PL_GEMS]; } tc[OMCID_PL_TC_MAX];
};
const struct omcid_pl_map *omcid_place_map(void);
/* forget the model (a MIB rebuilt, the start) */
void omcid_place_reset(void);

/* the ME 171 rows the intent asks for, byte for byte vi_core.c's (uvlan_set, vt_row, ip_host_port): 0 = none */
bool omcid_place_row_untag(const struct omcid_vid_map *m, u8 row[16]);
bool omcid_place_row_tvlan(const struct omcid_vid_map *m, u8 row[16]);
void omcid_place_row_discard_untagged(u8 row[16]);

#endif
