/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_place.c — the placement compiler (omcid_place.h; TASKS #672, W970 §1.1, W973). PURE tier.
 *
 * OMCID-FIX(placement overlay): stock2 programs the GPE from the OLT's MIB alone; ours realises the overlay R2-R7 decide over it
 * (the recipe it replaces wrote the same changes INTO the MIB, where the OLT could read them).
 * One compile: read the OLT's view of the MIB into a small model (P, the bridge ports, the ext-VLAN MEs, the filters), decide
 * R2-R4, R6 and R7 into an overlay set, realise it (omcid_overlay_apply), then describe what results — the Service Map's model.
 * R1 is not decided here: bp_uni_core asks omcid_place_lan_owner on every write of a UNI-side bridge port.
 * Bounded static arrays throughout (the daemon has no heap); a MIB larger than a bound is placed as far as it fits and the
 * rest is listed as a conflict.
 */
#include "omcid_place.h"
#include "omcid_overlay.h"
#include "omcid_svc.h"
#include "omcid.h"
#include "omcid_uni.h"   /* the VEIP -> LAN map */
#include "omcid_mcast.h" /* W995 (G1): the multicast handlers' own state (the subscriber's LAN, the ACL rows) */
#include "omcid_vlan.h"  /* W998 (G5): the ME 84 forward operation's table (omcid_tf_op_mask) */
#include "omcid_equip.h" /* ... and the OMCC version's bit that picks it */
#include <stdio.h>
#include <string.h>

#define PL_PORTS 48u
#define PL_EVS   16u
#define PL_ROWS  64u
#define PL_LOCAL_R3   0xF000u   /* the LOCAL ids by role (omcid_overlay.h: the range no corpus MIB uses) */
#define PL_LOCAL_MGMT 0xF001u
#define PL_LOCAL_P171 0xF000u
#define PL_LOCAL_M171 0xF001u
#define PL_LOCAL_R6   0xF010u

struct pl_port { u16 me, bridge, ptr; u8 pn, tp; };
struct pl_ev { u16 me, ptr; u8 assoc; };

static struct omcid_pl_map g_map;
static struct omcid_ov_set g_want;

const struct omcid_pl_map *omcid_place_map(void) { return &g_map; }

void omcid_place_reset(void)
{
	memset(&g_map, 0, sizeof g_map);
	g_map.mgmt_delivered = -1;
	g_map.untag_st.carried = g_map.mgmt_st.carried = -1;
	for (u32 i = 0; i < OMCID_INTENT_TR_MAX; i++)
		g_map.tr_st[i].carried = -1;
}

/* ---- the OLT's view of the MIB ---- */
static const struct me_attr *attr_of(const struct me_class *cls, u8 n)
{
	for (u8 i = 0; cls && i < cls->nattr; i++)
		if (cls->attrs[i].number == n)
			return &cls->attrs[i];
	return NULL;
}

static void olt_bytes(const struct me *me, u8 attr, u8 *out, u32 size)
{
	const struct me_attr *at = attr_of(me->cls, attr);
	memset(out, 0, size);
	if (!at)
		return;
	memcpy(out, me->data + at->offset, size < at->size ? size : at->size);
	(void)omcid_overlay_olt_value(me->class_id, me->instance, attr, out, size);
}

static u32 olt_num(const struct me *me, u8 attr)
{
	const struct me_attr *at = attr_of(me->cls, attr);
	u8 b[4];
	u32 v = 0;
	if (!at || at->size > 4)
		return 0;
	olt_bytes(me, attr, b, at->size);
	for (u8 i = 0; i < at->size; i++)
		v = v << 8 | b[i];
	return v;
}

/* the OLT's MEs of a class, in instance order (a LOCAL instance is not the OLT's) */
static struct me *olt_next(struct mib *mib, u16 cls, struct me *prev)
{
	struct me *me = mib_me_next(mib, cls, prev);
	while (me && omcid_overlay_is_local(cls, me->instance))
		me = mib_me_next(mib, cls, me);
	return me;
}

static struct me *olt_find(struct mib *mib, u16 cls, u16 inst)
{
	return omcid_overlay_is_local(cls, inst) ? NULL : mib_me_find(mib, cls, inst);
}

/* ---- the model of one compile ---- */
static struct {
	struct mib *mib;
	struct omci_ctx *ctx;              /* the compile's (W998: the LAN map is per context; mib->ctx is set only inside a handler) */
	u16 p_cls, p_inst;
	u8  p_tp, p_assoc;                 /* ME 47 TP type / ME 171 association type naming P */
	bool has_p;
	u32 nport;
	struct pl_port port[PL_PORTS];
	u32 nev;
	struct pl_ev ev[PL_EVS];
	/* decisions */
	bool has_lan;
	u16 lan_me, lan_bridge;
	u8  lan_rule;
	bool has_p171, p171_local;
	u16 p171;
	u32 nrow;                          /* P's rows as they will be (the OLT's, then the overlay's in place) */
	u8  row[PL_ROWS][16];
	u8  row_rule[PL_ROWS];
	u8  row_olt[PL_ROWS][16];          /* R6: the OLT's row a kept row came from */
	u32 nr6b;
	u16 r6b[PL_PORTS];                 /* W998 (G7): the bridge ports R6 put a LOCAL ME 171 behind (DISCARD defaults) */
	u16 r6id[PL_PORTS];                /* ... and that LOCAL ME 171 (one per port, every R6 row naming it in it) */
	struct omcid_ov *r6e[PL_PORTS];    /* ... its want (its note names the translation, or how many it holds) */
	u8  r6n[PL_PORTS];
	u16 mgmt_port, mgmt_ev;            /* W1010: the management VLAN's LOCAL ME 47 / ME 171 (0 = not placed) */
} M;

static void conflict(u8 rule, const char *fmt, ...) ATTR_PRINTF(2, 3);
static void conflict(u8 rule, const char *fmt, ...)
{
	va_list ap;
	if (g_map.nconf >= OMCID_PL_CONF_MAX)
		return;
	g_map.conf[g_map.nconf].rule = rule;
	va_start(ap, fmt);
	vsnprintf(g_map.conf[g_map.nconf].text, sizeof g_map.conf[0].text, fmt, ap);
	va_end(ap);
	g_map.nconf++;
}

static void unknown(u16 cls, u16 inst, const char *field, u32 raw)
{
	if (g_map.nunk >= OMCID_PL_UNK_MAX)
		return;
	g_map.unk[g_map.nunk].cls = cls;
	g_map.unk[g_map.nunk].inst = inst;
	snprintf(g_map.unk[g_map.nunk].field, sizeof g_map.unk[0].field, "%s", field);
	g_map.unk[g_map.nunk].raw = raw;
	g_map.nunk++;
}

/* one entry per key (an attribute; a row's 8 filter bytes): a later want of a key this compile already named REPLACES its
 * value where it stands — two wants of one key were both written on every compile, the second undoing the first (W1030 F1:
 * two R6 rows of one port, each a ME 84 list; mgmt_vlan's DISCARD then its VID row under one filter) */
static struct omcid_ov *want_same(u8 op, u16 cls, u16 inst, u8 attr, const u8 *row)
{
	for (u32 i = 0; i < g_want.n; i++) {
		struct omcid_ov *e = &g_want.e[i];
		if (e->op == op && e->cls == cls && e->inst == inst &&
		    (op == OMCID_OV_ATTR ? e->attr == attr : op == OMCID_OV_ROW && !memcmp(e->val, row, 8)))
			return e;
	}
	return NULL;
}

static struct omcid_ov *want_add(u8 op, u8 rule, u16 cls, u16 inst, u8 attr, const char *note)
{
	struct omcid_ov *e;
	if (g_want.n >= OMCID_OV_MAX) {
		conflict(rule, "the overlay is full (%u entries): R%u's entry for ME %u 0x%04x not placed", (unsigned)OMCID_OV_MAX,
			 (unsigned)rule, (unsigned)cls, (unsigned)inst);
		return NULL;
	}
	e = &g_want.e[g_want.n++];
	memset(e, 0, sizeof *e);
	e->op = op;
	e->rule = rule;
	e->cls = cls;
	e->inst = inst;
	e->attr = attr;
	snprintf(e->note, sizeof e->note, "%s", note ? note : "");
	return e;
}

static void want_attr(u8 rule, u16 cls, u16 inst, u8 attr, const u8 *val, u8 len, const char *note)
{
	struct omcid_ov *e = want_same(OMCID_OV_ATTR, cls, inst, attr, NULL);
	if (e) {
		e->rule = rule;
		snprintf(e->note, sizeof e->note, "%s", note ? note : "");
	} else if (!(e = want_add(OMCID_OV_ATTR, rule, cls, inst, attr, note))) {
		return;
	}
	e->len = len < OMCID_OV_VAL ? len : (u8)OMCID_OV_VAL;
	memset(e->val, 0, sizeof e->val);
	memcpy(e->val, val, e->len);
}

static void want_row(u8 rule, u16 inst, const u8 *row, const char *note)
{
	struct omcid_ov *e = want_same(OMCID_OV_ROW, 171, inst, 6, row);
	if (e) {
		e->rule = rule;
		snprintf(e->note, sizeof e->note, "%s", note ? note : "");
	} else if (!(e = want_add(OMCID_OV_ROW, rule, 171, inst, 6, note))) {
		return;
	}
	e->len = 16;
	memcpy(e->val, row, 16);
}

/* a LOCAL create (its image set by img_set / img_bytes: mec's create, hidden); ident: what it is (struct omcid_ov) */
static struct omcid_ov *want_local(u8 rule, u16 cls, u16 inst, u32 ident, const char *note)
{
	struct omcid_ov *e = want_add(OMCID_OV_LOCAL, rule, cls, inst, 0, note);
	if (e)
		e->ident = ident;
	return e;
}

/* attribute n of a LOCAL create's image (the class's own layout, big-endian as the wire) */
static void img_set(struct omcid_ov *e, u8 n, u32 v)
{
	const struct me_class *c = e ? mib_class_lookup(M.mib, e->cls) : NULL;
	const struct me_attr *at = attr_of(c, n);
	if (!at || at->offset + at->size > OMCID_OV_IMG || at->size > 4)
		return;
	for (u8 i = 0; i < at->size; i++)
		e->img[at->offset + i] = (u8)(v >> (8u * (at->size - 1u - i)));
}

static void img_bytes(struct omcid_ov *e, u8 n, const u8 *b, u32 len)
{
	const struct me_class *c = e ? mib_class_lookup(M.mib, e->cls) : NULL;
	const struct me_attr *at = attr_of(c, n);
	if (!at || at->offset + at->size > OMCID_OV_IMG || len > at->size)
		return;
	memcpy(e->img + at->offset, b, len);
}

/* a LOCAL bridge port: attributes 1-9 as vi_core.c's `mec 47 <id> <bridge> <pn> <tp> <ptr> 0 1 <span> 1 1` */
static void img_port(struct omcid_ov *e, u16 bridge, u8 pn, u8 tp, u16 ptr, u8 span)
{
	img_set(e, 1, bridge);
	img_set(e, 2, pn);
	img_set(e, 3, tp);
	img_set(e, 4, ptr);
	img_set(e, 5, 0);
	img_set(e, 6, 1);
	img_set(e, 7, span);
	img_set(e, 8, 1);
	img_set(e, 9, 1);
}

/* a LOCAL instance of this compile already holds (cls, id) */
static bool id_claimed(u16 cls, u16 id)
{
	for (u32 i = 0; i < g_want.n; i++)
		if (g_want.e[i].op == OMCID_OV_LOCAL && g_want.e[i].cls == cls && g_want.e[i].inst == id)
			return true;
	return false;
}

/* a LOCAL id of class cls for one role, ident what the instance is (struct omcid_ov): the id an instance of that identity holds
 * in force, else the first id from the role's own that is free — no instance of the class there (the OLT's, or ours of another
 * identity: an id handed to another role or another mapper kept the first one's image, as the create is skipped for an id in
 * force — R6's id came from the row's index, so a row the OLT added in front moved every R6 row onto its neighbour's LOCAL ME
 * 171, bound to the other mapper), for a bridge port no ME 84 its id would name, and not this compile's (W1030 F3: with the
 * OLT holding 0xF000 of ME 171 the router point's ext-VLAN and the management one both took 0xF001) */
static u16 local_id(u16 cls, u16 base, u32 ident)
{
	const struct omcid_ov *e;
	for (u32 i = 0; (e = omcid_overlay_at(i)) != NULL; i++)
		if (e->op == OMCID_OV_LOCAL && e->cls == cls && e->ident == ident && !id_claimed(cls, e->inst))
			return e->inst;
	for (u32 id = base; id <= OMCID_OV_LOCAL_HI; id++)
		if (!mib_me_find(M.mib, cls, (u16)id) && !(cls == 47 && mib_me_find(M.mib, 84, (u16)id)) && !id_claimed(cls, (u16)id))
			return (u16)id;
	return 0;
}

/* ---- the rows of the intent, byte for byte vi_core.c's ---- */
void omcid_place_row_discard_untagged(u8 row[16])
{
	static const u8 r[16] = { 0xf8, 0, 0, 0, 0xf8, 0, 0, 0, 0xc0, 0x0f, 0, 0, 0, 0x0f, 0, 0 };   /* vi_str.c ME171_F[2] */
	memcpy(row, r, 16);
}

/* uvlan_set: "u" -> the untagged pass row; N -> untagged in, a tag VID N priority 0 added (TCI N * 8 + 4) */
bool omcid_place_row_untag(const struct omcid_vid_map *m, u8 row[16])
{
	static const u8 head[8] = { 0xf8, 0, 0, 0, 0xf8, 0, 0, 0 };
	u32 t;
	memcpy(row, head, 8);
	if (m->to_pcp == 15) {
		static const u8 pass[8] = { 0, 0x0f, 0, 0, 0, 0x0f, 0, 0 };
		memcpy(row + 8, pass, 8);
		return true;
	}
	if (m->to_vid > 4094)
		return false;
	t = (u32)m->to_vid * 8u + 4u;
	row[8] = 0;
	row[9] = 0x0f;
	row[10] = 0x80;
	row[11] = 0;
	row[12] = 0;
	row[13] = 0;
	row[14] = (u8)(t >> 8);
	row[15] = (u8)t;
	return true;
}

/* vt_row: "a[@pa]:b[@pb]" -> filter: no outer, inner priority pa (8 = any) VID a; treatment: remove 1, no outer, inner
 * priority pb (8 = copy) VID b — or no tag for b = "u" (to_pcp 15) */
bool omcid_place_row_tvlan(const struct omcid_vid_map *m, u8 row[16])
{
	u32 pa = m->from_pcp < 0 ? 8u : (u32)m->from_pcp;
	u32 va = (u32)m->from_vid * 8u, vb = 0, bp = 15;
	if (m->from_vid > 4094)
		return false;
	if (m->to_pcp != 15) {
		vb = (u32)m->to_vid * 8u;
		bp = m->to_pcp < 0 ? 8u : (u32)m->to_pcp;
	}
	row[0] = 0xf8;
	row[1] = row[2] = row[3] = 0;
	row[4] = (u8)(pa << 4 | ((va >> 12) & 0xfu));
	row[5] = (u8)(va >> 4);
	row[6] = (u8)((va & 0xfu) << 4);
	row[7] = 0;
	row[8] = 0x40;
	row[9] = 0x0f;
	row[10] = row[11] = row[12] = 0;
	row[13] = (u8)bp;
	row[14] = (u8)(vb >> 8);
	row[15] = (u8)vb;
	return true;
}

/* ---- the model ---- */
static void model_read(struct mib *mib)
{
	struct me *me;
	memset(&M, 0, sizeof M);
	M.mib = mib;
	if ((me = olt_next(mib, 329, NULL)) != NULL) {
		M.has_p = true;
		M.p_cls = 329;
		M.p_inst = me->instance;
		M.p_tp = 11;
		M.p_assoc = 10;
	} else if ((me = olt_next(mib, 11, NULL)) != NULL) {
		M.has_p = true;
		M.p_cls = 11;
		M.p_inst = me->instance;
		M.p_tp = 1;
		M.p_assoc = 2;
	}
	for (me = olt_next(mib, 47, NULL); me; me = olt_next(mib, 47, me)) {
		struct pl_port *p;
		if (M.nport >= PL_PORTS) {
			conflict(0, "more than %u bridge ports: ME 47 0x%04x and later not read", (unsigned)PL_PORTS,
				 (unsigned)me->instance);
			break;
		}
		p = &M.port[M.nport++];
		p->me = me->instance;
		p->bridge = (u16)olt_num(me, 1);
		p->pn = (u8)olt_num(me, 2);
		p->tp = (u8)olt_num(me, 3);
		p->ptr = (u16)olt_num(me, 4);
	}
	for (me = olt_next(mib, 171, NULL); me; me = olt_next(mib, 171, me)) {
		if (M.nev >= PL_EVS)
			break;
		M.ev[M.nev].me = me->instance;
		M.ev[M.nev].assoc = (u8)olt_num(me, 1);
		M.ev[M.nev].ptr = (u16)olt_num(me, 7);
		M.nev++;
	}
}

static bool uni_side(u8 tp) { return tp == 1 || tp == 11; }
static bool ani_side(u8 tp) { return tp == 3 || tp == 5 || tp == 6; }

static const struct pl_port *port_of(u16 me47)
{
	for (u32 i = 0; i < M.nport; i++)
		if (M.port[i].me == me47)
			return &M.port[i];
	return NULL;
}

static u8 bridge_max_pn(u16 bridge)
{
	u8 pn = 0;
	for (u32 i = 0; i < M.nport; i++)
		if (M.port[i].bridge == bridge && M.port[i].pn > pn)
			pn = M.port[i].pn;
	return pn;
}

static u8 span_of(u16 bridge)
{
	struct me *b = olt_find(M.mib, 45, bridge);
	return b ? (u8)olt_num(b, 1) : 0;
}

/* R1-R3: which bridge port is the LAN's */
/* R2's candidate (r2_candidate; R4's is the same test, ev_uni_side): a port on a UNI-side point the module HAS (G.988: a TP
 * pointer names an existing ME) — a PPTP UNI that exists, or a VEIP (one the module lacks too, when it has exactly one: TASKS
 * #665's case). A port on a PPTP the module lacks (an ALCL OLT's UNI-2..4 bridges; anime4000's UNI-1 port on a prx126 layout,
 * whose PPTP is 0x0e01) cannot be realised by stock2 either (its map misses) and is not re-pointed: re-pointing it while the OLT
 * is still building the line (a compile between bursts) moved the router's LAN into that bridge until the OLT's own VEIP port
 * came (anime4000 10-16 / 10-26) */
static bool uni_point_has(u16 cls, u16 ptr, u16 self)
{
	u16 v;
	if (cls == 11)
		return olt_find(M.mib, 11, ptr) != NULL;
	if (cls == 329)
		return olt_find(M.mib, 329, ptr) != NULL || (M.p_cls == 329 && omcid_place_veip_fallback(M.mib, self, ptr, &v));
	return false;
}

static bool r2_candidate(const struct pl_port *p)
{
	return p->tp == 1 ? uni_point_has(11, p->ptr, 0xffffu) : p->tp == 11 && uni_point_has(329, p->ptr, 0xffffu);
}

static void place_lan(void)
{
	const struct pl_port *own = NULL, *uni = NULL;
	bool any_uni = false;
	for (u32 i = 0; i < M.nport; i++) {
		const struct pl_port *p = &M.port[i];
		if (p->tp == M.p_tp && p->ptr == M.p_inst && !own)
			own = p;
		any_uni = any_uni || uni_side(p->tp);
		if (r2_candidate(p) && !uni)
			uni = p;
	}
	if (own) {
		M.has_lan = true;
		M.lan_me = own->me;
		M.lan_bridge = own->bridge;
		M.lan_rule = 1;
		return;
	}
	if (uni) {
		u8 v[2] = { (u8)(M.p_inst >> 8), (u8)M.p_inst };
		char note[OMCID_OV_NOTE];
		snprintf(note, sizeof note, "bridge port 0x%04x (TP type %u -> 0x%04x) placed at the router point", (unsigned)uni->me,
			 (unsigned)uni->tp, (unsigned)uni->ptr);
		want_attr(2, 47, uni->me, 3, &M.p_tp, 1, note);
		want_attr(2, 47, uni->me, 4, v, 2, note);
		M.has_lan = true;
		M.lan_me = uni->me;
		M.lan_bridge = uni->bridge;
		M.lan_rule = 2;
		return;
	}
	/* R3: no port on a UNI-side point at all — ours, in the bridge that carries the ANI ports (the most of them). (The OLT made
	 * a UNI-side port, on a point the module lacks: it is building the line its own way — nothing placed) */
	if (any_uni)
		return;
	{
		u16 best = 0;
		u32 bestn = 0;
		u16 id;
		struct omcid_ov *e;
		for (struct me *b = olt_next(M.mib, 45, NULL); b; b = olt_next(M.mib, 45, b)) {
			u32 n = 0;
			for (u32 i = 0; i < M.nport; i++)
				if (M.port[i].bridge == b->instance && ani_side(M.port[i].tp))
					n++;
			if (n > bestn) {
				bestn = n;
				best = b->instance;
			}
		}
		if (!bestn)
			return;
		id = local_id(47, PL_LOCAL_R3, (u32)M.p_tp << 16 | best);
		if (!id) {
			conflict(3, "no free LOCAL ME 47 id: the router point gets no bridge port");
			return;
		}
		{
			u8 pn = bridge_max_pn(best);
			pn = pn >= 255 ? 255 : (u8)(pn + 1u);
			e = want_local(3, 47, id, (u32)M.p_tp << 16 | best,
				       "the router point's bridge port (the OLT made none on a UNI-side point)");
			img_port(e, best, pn, M.p_tp, M.p_inst, span_of(best));
			/* (the port is in the model from here: a later LOCAL port numbers after it) */
			if (M.nport < PL_PORTS) {
				M.port[M.nport].me = id;
				M.port[M.nport].bridge = best;
				M.port[M.nport].pn = pn;
				M.port[M.nport].tp = M.p_tp;
				M.port[M.nport].ptr = M.p_inst;
				M.nport++;
			}
		}
		M.has_lan = true;
		M.lan_me = id;
		M.lan_bridge = best;
		M.lan_rule = 3;
	}
}

/* is ME 171 `e` associated with P (by its OLT values)? */
static bool ev_at_p(const struct pl_ev *e)
{
	u16 v;
	if (e->assoc == M.p_assoc && e->ptr == M.p_inst)
		return true;
	if (e->assoc == 10 && M.p_cls == 329 && !mib_me_find(M.mib, 329, e->ptr) &&
	    omcid_place_veip_fallback(M.mib, e->me, e->ptr, &v) && v == M.p_inst) {
		conflict(4, "ext-VLAN 0x%04x names VEIP 0x%04x, which the module lacks: bound to its VEIP 0x%04x", (unsigned)e->me,
			 (unsigned)e->ptr, (unsigned)v);
		return true;   /* the handler binds it there itself (OMCID-FIX(veip-id-fallback)) */
	}
	if (e->assoc == 0) {
		const struct pl_port *p = port_of(e->ptr);
		return p && p->tp == M.p_tp && p->ptr == M.p_inst;
	}
	return false;
}

/* R4's candidate: a ME 171 on a UNI-side point the module HAS — R2's test (r2_candidate). One on a PPTP the module lacks
 * (association 2 to it, or 0 to a bridge port on it) stays where the OLT put it: re-pointed between two bursts it took LAN 0's
 * ext-VLAN slot (one key per LAN, omcid_api_vlan.c) and the OLT's own ME 171 at P, created later, was refused (W1030 F6) */
static bool ev_uni_side(const struct pl_ev *e)
{
	if (e->assoc == 2 || e->assoc == 10)
		return uni_point_has(e->assoc == 2 ? 11 : 329, e->ptr, e->me);
	if (e->assoc == 0) {
		const struct pl_port *p = port_of(e->ptr);
		return p && r2_candidate(p);
	}
	return false;
}

/* R4: P's ext-VLAN ME */
static void place_ext_vlan(void)
{
	const struct pl_ev *at = NULL, *cand = NULL;
	for (u32 i = 0; i < M.nev; i++) {
		if (!at && ev_at_p(&M.ev[i]))
			at = &M.ev[i];
		if (!cand && ev_uni_side(&M.ev[i]))
			cand = &M.ev[i];
	}
	if (at) {
		M.has_p171 = true;
		M.p171 = at->me;
		return;
	}
	if (cand) {
		u8 v[2] = { (u8)(M.p_inst >> 8), (u8)M.p_inst };
		char note[OMCID_OV_NOTE];
		snprintf(note, sizeof note, "ext-VLAN 0x%04x (association %u -> 0x%04x) placed at the router point",
			 (unsigned)cand->me, (unsigned)cand->assoc, (unsigned)cand->ptr);
		want_attr(4, 171, cand->me, 1, &M.p_assoc, 1, note);
		want_attr(4, 171, cand->me, 7, v, 2, note);
		M.has_p171 = true;
		M.p171 = cand->me;
	}
}

/* P's rows as the OLT wrote them (none for a LOCAL ME 171) */
static void rows_read(void)
{
	static u8 rows[PL_ROWS][16];
	u32 n;
	M.nrow = 0;
	if (!M.has_p171 || M.p171_local)
		return;
	n = omcid_ev_olt_rows(M.p171, rows, PL_ROWS);
	for (u32 i = 0; i < n; i++) {
		memcpy(M.row[M.nrow], rows[i], 16);
		M.row_rule[M.nrow] = 0;
		M.nrow++;
	}
}

static bool row_held(const u8 *row)
{
	for (u32 i = 0; i < M.nrow; i++)
		if (!memcmp(M.row[i], row, 16))
			return true;
	return false;
}

/* a row the overlay puts on P: replaces the model's row of the same filter (8 bytes) or is added */
static void row_model(const u8 *row, u8 rule)
{
	for (u32 i = 0; i < M.nrow; i++)
		if (!memcmp(M.row[i], row, 8)) {
			memcpy(M.row[i], row, 16);
			M.row_rule[i] = rule;
			return;
		}
	if (M.nrow < PL_ROWS) {
		memcpy(M.row[M.nrow], row, 16);
		M.row_rule[M.nrow] = rule;
		M.nrow++;
	}
}

/* the LAN port P is mapped to (the PPTP UNI map, or the VEIP map): false = not mapped (yet) */
static bool p_lan(u32 *lan)
{
	struct omci_ctx *c = M.ctx ? M.ctx : M.mib->ctx;
	if (!M.has_p)
		return false;
	return M.p_cls == 11 ? c && omci_map_index_get(c, OMCI_MAP_PPTPETHUNI, M.p_inst, lan) == OMCI_API_SUCCESS :
	       omcid_uni_map_index_get(OMCID_UNI_MAP_VEIP, M.p_inst, lan) == OMCI_API_SUCCESS;
}

/* W1010: the PVID and every translation pair were not placed, for one reason: each one's plain `why` (the Service Map's
 * local.untag.why / tvlan[].why; conflicts[] keeps the engineer's text) */
static void intent_why(const struct omcid_intent *in, const char *fmt, ...) ATTR_PRINTF(2, 3);
static void intent_why(const struct omcid_intent *in, const char *fmt, ...)
{
	char b[sizeof g_map.untag_st.why];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(b, sizeof b, fmt, ap);
	va_end(ap);
	if (in->has_untag)
		snprintf(g_map.untag_st.why, sizeof g_map.untag_st.why, "%s", b);
	for (u32 i = 0; i < in->n_tr && i < OMCID_INTENT_TR_MAX; i++)
		snprintf(g_map.tr_st[i].why, sizeof g_map.tr_st[i].why, "%s", b);
}

/* ... and the management VLAN's */
static void mgmt_why(const char *fmt, ...) ATTR_PRINTF(1, 2);
static void mgmt_why(const char *fmt, ...)
{
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(g_map.mgmt_st.why, sizeof g_map.mgmt_st.why, fmt, ap);
	va_end(ap);
}

/* the three rows a ME 171 holds from its create (G.988 9.3.13: untagged / single- / double-tagged frames, no treatment — the
 * handler's ev_defaults, omcid_me_vlan.c) */
static const u8 pl_defaults[3][16] = {
	{ 0xf8, 0, 0, 0, 0xf8, 0, 0, 0, 0, 0x0f, 0, 0, 0, 0x0f, 0, 0 },
	{ 0xf8, 0, 0, 0, 0xe8, 0, 0, 0, 0, 0x0f, 0, 0, 0, 0x0f, 0, 0 },
	{ 0xe8, 0, 0, 0, 0xe8, 0, 0, 0, 0, 0x0f, 0, 0, 0, 0x0f, 0, 0 },
};

/* R7: the intent's rows at P (a LOCAL ME 171 at P when the OLT made none) */
static void place_intent_rows(const struct omcid_intent *in)
{
	u8 row[16];
	bool any = in->has_untag || in->n_tr;
	if (!any)
		return;
	if (!M.has_p171) {
		u16 id;
		/* the OLT runs the router point's VLAN operation with the older ME 78 (G.988 9.3.12; association 10 = PPTP UNI, 11 =
		 * VEIP, 3 = a bridge port): the LAN's ext-VLAN is its (Micallan 10-28's Huawei OLT) — a ME 171 beside it would take
		 * the LAN's ext-VLAN slot from it. Its rows stand; the intent's are not placed, and said */
		for (struct me *t = olt_next(M.mib, 78, NULL); t; t = olt_next(M.mib, 78, t)) {
			u8 as = (u8)olt_num(t, 4);
			u16 ptr = (u16)olt_num(t, 5);
			if ((as == 10 && M.p_cls == 11 && ptr == M.p_inst) || (as == 11 && M.p_cls == 329 && ptr == M.p_inst) ||
			    (as == 3 && M.has_lan && ptr == M.lan_me)) {
				conflict(7, "uvlan / tvlan not placed: the OLT sets the router point's VLAN operation with ME 78 0x%04x "
					 "(G.988 9.3.12), whose rows stand", (unsigned)t->instance);
				intent_why(in, "not in force: the OLT sets the VLAN handling of the router port with the older VLAN tagging "
					   "ME 78 (0x%04x), and the module keeps the OLT's rule there", (unsigned)t->instance);
				return;
			}
		}
		/* the LAN's ext-VLAN slot already held by another ME's key (a refused ME 78 of the OLT's leaves its key: Micallan
		 * 10-28) — a ME 171 there would be refused at its LAN binding: not tried, said */
		{
			u32 lan = 0, key = 0;
			/* (W1010: not by the module's OWN LOCAL ME 171 of the previous compile — still in force until this compile's
			 * realisation replaces it: counted as the OLT's, every second compile refused the intent and undid it, so a
			 * translation alternated in force / not in force with each OLT burst) */
			if (p_lan(&lan) && omcid_ev_lan_held(lan, &key) &&
			    !omcid_overlay_is_local((u16)(key / 65536u), (u16)(key % 65536u))) {
				conflict(7, "uvlan / tvlan not placed: LAN %u's VLAN operation slot is held by ME %u 0x%04x", (unsigned)lan,
					 (unsigned)(key / 65536u), (unsigned)(key % 65536u));
				intent_why(in, "not in force: the VLAN handling of the router's port (LAN %u) is already taken by ME %u 0x%04x "
					   "of the OLT's", (unsigned)lan, (unsigned)(key / 65536u), (unsigned)(key % 65536u));
				return;
			}
		}
		id = local_id(171, PL_LOCAL_P171, (u32)M.p_assoc << 16 | M.p_inst);
		struct omcid_ov *e;
		static const u8 tpid[2] = { 0x81, 0x00 }, ds0 = 0;
		if (!id) {
			conflict(7, "no free LOCAL ME 171 id: uvlan / tvlan not placed");
			intent_why(in, "not in force: the module has no free instance for its own VLAN rule");
			return;
		}
		e = want_local(7, 171, id, (u32)M.p_assoc << 16 | M.p_inst,
			       "the router point's ext-VLAN (the OLT made none): uvlan / tvlan");
		img_set(e, 1, M.p_assoc);
		img_set(e, 7, M.p_inst);
		want_attr(7, 171, id, 3, tpid, 2, "TPIDs and downstream mode as vi_core.c's template");
		want_attr(7, 171, id, 4, tpid, 2, "TPIDs and downstream mode as vi_core.c's template");
		want_attr(7, 171, id, 5, &ds0, 1, "TPIDs and downstream mode as vi_core.c's template");
		/* OMCID-FIX(local ext-vlan untagged default): vi_core.c's template replaced the untagged default row with a DISCARD,
		 * so a translation set alone (no PVID) dropped every untagged frame of the router's that crossed this point unchanged
		 * before the setting (the OLT made no VLAN operation here). G.988 9.3.13: a ME 171's three default rows pass their
		 * frames untreated; a local setting changes only what it names — the untagged default stands unless a PVID is set,
		 * whose row replaces it below. The model holds the three defaults as the handler creates them (W1010) */
		M.has_p171 = true;
		M.p171 = id;
		M.p171_local = true;
		M.nrow = 0;
		for (u32 d = 0; d < 3; d++)
			row_model(pl_defaults[d], 0);
	}
	if (in->has_untag && omcid_place_row_untag(&in->untag, row)) {
		if (!row_held(row))
			want_row(7, M.p171, row, "uvlan");
		row_model(row, 7);
		g_map.untag_placed = true;
	}
	for (u32 i = 0; i < in->n_tr && i < OMCID_INTENT_TR_MAX; i++)
		if (omcid_place_row_tvlan(&in->tr[i], row)) {
			char note[OMCID_OV_NOTE];
			snprintf(note, sizeof note, "tvlan %u", (unsigned)(i + 1));
			if (!row_held(row))
				want_row(7, M.p171, row, note);
			row_model(row, 7);
			g_map.tr_placed |= (u16)(1u << i);
		}
}

/* R7: mgmt_vlan — the IP-host port on P's bridge (vi_core.c ip_host_port, every write in its order) */
static void place_mgmt(const struct omcid_intent *in)
{
	u16 port, ev;
	u8 pn, list[24], v1 = 1, op = 0x16, n1 = 1, row[16];
	struct omcid_ov *e;
	static const u8 tpid[2] = { 0x81, 0x00 }, zero2[2] = { 0, 0 }, ds0 = 0, assoc3 = 3;
	static const u8 f79[] = { 1, 2, 4, 5, 6, 7, 8, 10 };
	struct omcid_vid_map m;
	if (!in->mgmt_vid)
		return;
	for (u32 i = 0; i < M.nport; i++)
		if (M.port[i].tp == 4 && !omcid_overlay_is_local(47, M.port[i].me)) {
			conflict(7, "mgmt_vlan %u not placed: the OLT provisions the IP host port itself (ME 47 0x%04x)",
				 (unsigned)in->mgmt_vid, (unsigned)M.port[i].me);
			mgmt_why("not in force: the OLT sets up the module's own management port itself (ME 47 0x%04x), and "
				 "its setup stands", (unsigned)M.port[i].me);
			return;
		}
	if (!M.has_lan) {
		conflict(7, "mgmt_vlan %u not placed: the router point has no bridge", (unsigned)in->mgmt_vid);
		mgmt_why("not in force: the OLT has put the router's port on no bridge yet");
		return;
	}
	if (!olt_find(M.mib, 134, 0)) {
		conflict(7, "mgmt_vlan %u not placed: the MIB has no IP host config data (ME 134 0)", (unsigned)in->mgmt_vid);
		mgmt_why("not in force: the MIB file in use has no IP host (ME 134 0) to terminate the VLAN on");
		return;
	}
	port = local_id(47, PL_LOCAL_MGMT, 4u << 16 | M.lan_bridge);
	ev = local_id(171, PL_LOCAL_M171, 3u << 16);
	if (!port || !ev) {
		conflict(7, "mgmt_vlan %u not placed: no free LOCAL id", (unsigned)in->mgmt_vid);
		mgmt_why("not in force: the module has no free instance for its management port");
		return;
	}
	pn = bridge_max_pn(M.lan_bridge);
	pn = pn >= 255 ? 255 : (u8)(pn + 1u);
	e = want_local(7, 47, port, 4u << 16 | M.lan_bridge, "mgmt_vlan: the IP host's bridge port (TP type 4 -> ME 134 0)");
	img_port(e, M.lan_bridge, pn, 4, 0, span_of(M.lan_bridge));
	memset(list, 0, sizeof list);
	list[0] = (u8)((in->mgmt_vid & 0x0fffu) >> 8);
	list[1] = (u8)in->mgmt_vid;
	e = want_local(7, 84, port, 0, "mgmt_vlan: the IP host port admits the VID on egress (forward operation 0x16)");
	img_bytes(e, 1, list, sizeof list);
	img_set(e, 2, op);
	img_set(e, 3, n1);
	want_attr(7, 84, port, 1, list, 24, "mgmt_vlan: the filter list");
	want_attr(7, 84, port, 2, &op, 1, "mgmt_vlan: forward operation 0x16");
	want_attr(7, 84, port, 3, &n1, 1, "mgmt_vlan: one entry");
	e = want_local(7, 171, ev, 3u << 16, "mgmt_vlan: the IP host's ext-VLAN (association 3 -> ME 134 0)");
	img_set(e, 1, 3);
	img_set(e, 7, 0);
	want_attr(7, 171, ev, 3, tpid, 2, "TPIDs and downstream mode as vi_core.c's template");
	want_attr(7, 171, ev, 4, tpid, 2, "TPIDs and downstream mode as vi_core.c's template");
	want_attr(7, 171, ev, 5, &ds0, 1, "TPIDs and downstream mode as vi_core.c's template");
	omcid_place_row_discard_untagged(row);
	want_row(7, ev, row, "untagged frames discarded (vi_core.c's template)");
	want_attr(7, 171, ev, 1, &assoc3, 1, "association type 3 (IP host)");
	want_attr(7, 171, ev, 7, zero2, 2, "associated ME: IP host config data 0");
	memset(&m, 0, sizeof m);
	m.to_vid = in->mgmt_vid;
	(void)omcid_place_row_untag(&m, row);
	want_row(7, ev, row, "mgmt_vlan: the VID added upstream, removed downstream");
	for (u32 i = 0; i < sizeof f79; i++)
		want_attr(7, 79, port, f79[i], &v1, 1, "mgmt_vlan: IPv4 broadcast and ARP forwarded, the rest filtered");
	g_map.mgmt_placed = true;
	M.mgmt_port = port;
	M.mgmt_ev = ev;
	if (M.nport < PL_PORTS) {
		M.port[M.nport].me = port;
		M.port[M.nport].bridge = M.lan_bridge;
		M.port[M.nport].pn = pn;
		M.port[M.nport].tp = 4;
		M.nport++;
	}
}

/* W979: what the OLT provisioned for the GEM port on CTP `ctp` (G.988 9.2.3 and the MEs its pointers name). The traffic
 * management option (ONU-G attr 4) decides what ME 268 attr 4 names: 1 (rate controlled) a T-CONT, else a priority queue */
static void gem_read(struct me *ctp, struct omcid_pl_gem *g)
{
	struct me *onug = olt_find(M.mib, 256, 0), *t, *q, *d;
	u16 v;
	g->id = (u16)olt_num(ctp, 1);
	g->ctp = ctp->instance;
	g->dir = (u8)olt_num(ctp, 3);
	if ((t = olt_find(M.mib, 262, (u16)olt_num(ctp, 2))) != NULL) {
		g->has_tcont = true;
		g->tcont = t->instance;
		v = (u16)olt_num(t, 1);
		g->has_alloc = v != 0x00ffu && v != 0xffffu;
		g->alloc = g->has_alloc ? v : 0;
	}
	if ((!onug || olt_num(onug, 4) != 1) && (q = olt_find(M.mib, 277, (u16)olt_num(ctp, 4))) != NULL) {
		u32 rp = olt_num(q, 6);
		struct me *sc = olt_find(M.mib, 278, (u16)olt_num(q, 7));
		struct me *qt = (q->instance & 0x8000u) ? olt_find(M.mib, 262, (u16)(rp >> 16)) : NULL;
		g->has_queue = true;
		g->queue = q->instance;
		g->q_prio = (u16)rp;
		g->q_weight = (u8)olt_num(q, 8);
		g->q_policy = sc ? (u8)olt_num(sc, 3) : qt ? (u8)olt_num(qt, 3) : 0;
	}
	if ((d = olt_find(M.mib, 280, (u16)olt_num(ctp, 5))) != NULL) {
		g->has_up = true;
		g->up.cir = olt_num(d, 1);
		g->up.pir = olt_num(d, 2);
	}
	if ((d = olt_find(M.mib, 280, (u16)olt_num(ctp, 9))) != NULL) {
		g->has_down = true;
		g->down.cir = olt_num(d, 1);
		g->down.pir = olt_num(d, 2);
	}
}

/* the CTP into the list (one entry per GEM port id; a mapper's p-bit `pbit` >= 0 selects it) */
static void gem_add(struct me *ctp, int pbit, bool mapper, struct omcid_pl_gem *gem, u8 *n, u8 max)
{
	u16 id = (u16)olt_num(ctp, 1);
	struct omcid_pl_gem *g = NULL;
	for (u8 j = 0; j < *n && !g; j++)
		if (gem[j].id == id)
			g = &gem[j];
	if (!g) {
		if (*n >= max)
			return;
		g = &gem[(*n)++];
		memset(g, 0, sizeof *g);
		gem_read(ctp, g);
	}
	if (mapper) {
		g->has_pbits = true;
		if (pbit >= 0)
			g->pbits |= (u8)(1u << pbit);
	}
}

/* the GEM ports behind a bridge port's TP (mapper -> GEM IW TPs -> CTPs, with the p-bits that select each; GEM IW TP -> CTP;
 * multicast GEM IW TP -> CTP), sorted by GEM port id */
static u8 gems_of(const struct pl_port *p, struct omcid_pl_gem *gem, u8 max)
{
	u8 n = 0;
	if (p->tp == 3) {
		struct me *pm = olt_find(M.mib, 130, p->ptr);
		for (u8 a = 2; pm && a <= 9; a++) {
			u16 v = (u16)olt_num(pm, a);
			struct me *gi = v != 0xffffu ? olt_find(M.mib, 266, v) : NULL;
			struct me *ctp = gi ? olt_find(M.mib, 268, (u16)olt_num(gi, 1)) : NULL;
			if (ctp)
				gem_add(ctp, a - 2, true, gem, &n, max);
		}
	} else if (p->tp == 5 || p->tp == 6) {
		struct me *gi = olt_find(M.mib, p->tp == 5 ? 266 : 281, p->ptr);
		struct me *ctp = gi ? olt_find(M.mib, 268, (u16)olt_num(gi, 1)) : NULL;
		if (ctp)
			gem_add(ctp, -1, false, gem, &n, max);
	}
	for (u8 i = 1; i < n; i++)
		for (u8 j = i; j > 0 && gem[j - 1].id > gem[j].id; j--) {
			struct omcid_pl_gem t = gem[j];
			gem[j] = gem[j - 1];
			gem[j - 1] = t;
		}
	return n;
}

/* W979: the T-CONTs with an Alloc-ID no service's GEM port uses, and the GEM ports on them (those are outside every service) */
static void tconts_outside(void)
{
	g_map.ntc = 0;
	for (struct me *t = olt_next(M.mib, 262, NULL); t; t = olt_next(M.mib, 262, t)) {
		u16 a = (u16)olt_num(t, 1);
		bool used = false;
		if (a == 0x00ffu || a == 0xffffu)
			continue;
		for (u32 i = 0; i < g_map.nsvc && !used; i++)
			for (u8 k = 0; k < g_map.svc[i].ngem && !used; k++)
				used = g_map.svc[i].gem[k].has_tcont && g_map.svc[i].gem[k].tcont == t->instance;
		if (used)
			continue;
		if (g_map.ntc >= OMCID_PL_TC_MAX)
			break;
		g_map.tc[g_map.ntc].inst = t->instance;
		g_map.tc[g_map.ntc].alloc = a;
		g_map.tc[g_map.ntc].ngem = 0;
		for (struct me *c = olt_next(M.mib, 268, NULL); c; c = olt_next(M.mib, 268, c))
			if ((u16)olt_num(c, 2) == t->instance && g_map.tc[g_map.ntc].ngem < OMCID_PL_GEMS)
				g_map.tc[g_map.ntc].gems[g_map.tc[g_map.ntc].ngem++] = (u16)olt_num(c, 1);
		g_map.ntc++;
	}
}

/* a bridge port's ME 84 as this compile leaves it: the OLT's list, count and forward operation (its view) with what this compile
 * already wants for them in — false = no ME 84 */
static bool filter_now(u16 me47, u8 list[24], u8 *cnt, u8 *op)
{
	struct me *f = mib_me_find(M.mib, 84, me47);
	if (!f)
		return false;
	olt_bytes(f, 1, list, 24);
	*cnt = (u8)olt_num(f, 3);
	*op = (u8)olt_num(f, 2);
	for (u32 i = 0; i < g_want.n; i++)
		if (g_want.e[i].op == OMCID_OV_ATTR && g_want.e[i].cls == 84 && g_want.e[i].inst == me47) {
			if (g_want.e[i].attr == 1)
				memcpy(list, g_want.e[i].val, 24);
			else if (g_want.e[i].attr == 3)
				*cnt = g_want.e[i].val[0];
			else if (g_want.e[i].attr == 2)
				*op = g_want.e[i].val[0];
		}
	return true;
}

/* the VIDs a bridge port's ME 84 lists (its effective list: an overlay value in force or wanted), 0 = no ME 84; *has = a
 * filter is programmed (a count of 0 programs none: omci_api_vlan_tagging_filter_data_update); *op (NULL = not wanted) its
 * forward operation (attr 2, W998 G5) */
static u8 filter_op(u16 me47, u16 *vid, u8 max, bool *has, u8 *op)
{
	u8 list[24], n, k = 0, fop;
	*has = false;
	if (op)
		*op = 0;
	if (!filter_now(me47, list, &n, &fop))
		return 0;
	if (op)
		*op = fop;
	if (n > 12)
		n = 12;
	*has = n > 0;
	for (u8 i = 0; i < n && k < max; i++) {
		u16 v = (u16)(((u32)list[2 * i] << 8 | list[2 * i + 1]) & 0x0fffu);
		if (v)
			vid[k++] = v;
	}
	return k;
}

static u8 filter_of(u16 me47, u16 *vid, u8 max, bool *has)
{
	return filter_op(me47, vid, max, has, NULL);
}

static bool port_takes(u16 me47, u16 t);

/* R6's need: how many unicast ANI-side ports of P's bridge take treated VID t (a downstream broadcast GEM never counts) */
static u32 r6_takers(u16 t)
{
	u32 takers = 0;
	for (u32 i = 0; i < M.nport; i++) {
		const struct pl_port *q = &M.port[i];
		struct me *gi;
		if (q->bridge != M.lan_bridge || (q->tp != 3 && q->tp != 5))
			continue;
		gi = q->tp == 5 ? olt_find(M.mib, 266, q->ptr) : NULL;
		if (gi && olt_num(gi, 2) == 6)
			continue;   /* a downstream broadcast GEM */
		if (port_takes(q->me, t))
			takers++;
	}
	return takers;
}

/* R6: rows of P's ME 171 whose padding names an ANI-side port of P's bridge */
static void place_r6(void)
{
	u32 nrow = M.nrow;
	if (!M.has_p171 || M.p171_local || !M.has_lan)
		return;
	for (u32 r = 0; r < nrow; r++) {
		struct omcid_ev_fields f;
		const struct pl_port *ap = NULL;
		struct me *pm;
		u8 keep[16], list[24], n;
		bool has84;
		u16 vids[12];
		omcid_ev_row_decode(M.row[r], &f);
		if (!f.pad)
			continue;
		for (u32 i = 0; i < M.nport && !ap; i++)
			if (M.port[i].bridge == M.lan_bridge && ani_side(M.port[i].tp) && M.port[i].pn == f.pad)
				ap = &M.port[i];
		if (!ap) {
			unknown(171, M.p171, "row padding", f.pad);
			continue;
		}
		/* W995 (G4): R6 is needed only where the OLT's own filters cannot steer the row — its treated VID reaching more than
		 * one unicast ANI port of P's bridge. A row whose output is one defined tag (no outer tag in or added, not a discard)
		 * that one port alone takes is delivered as the OLT made it, whatever its shape: tested BEFORE the shape test, which
		 * called sudo CIG's five untagged-by-ethertype rows (VID 100 added, priority from DSCP) conflicts on a line whose
		 * single unicast port carries VID 100 (W991 §G4). An output that is untagged or not one defined VID keeps the
		 * shape test first (it cannot be steered by a VID filter) */
		if (f.f_o_prio == 15 && f.t_o_prio == 15 && f.t_remove != 3 && f.t_i_prio != 15 &&
		    (f.t_i_vid < 4096 || (f.t_i_vid == 4096 && f.f_i_prio < 14 && f.f_i_vid < 4096)) &&
		    r6_takers(f.t_i_vid < 4096 ? f.t_i_vid : f.f_i_vid) <= 1)
			continue;
		M.row_rule[r] = 6;
		memcpy(M.row_olt[r], M.row[r], 16);
		if (ap->tp != 3 || f.f_o_prio != 15 || f.f_i_prio == 15 || f.f_i_prio == 14 || f.f_i_vid >= 4096 ||
		    f.t_remove != 1 || f.t_i_prio == 15) {
			conflict(6, "row %02x%02x%02x%02x… names port %u (ME 47 0x%04x) but is not a single-tag VID translation on a "
				 "mapper: reported, not realised", M.row[r][0], M.row[r][1], M.row[r][2], M.row[r][3], (unsigned)ap->pn,
				 (unsigned)ap->me);
			continue;
		}
		pm = olt_find(M.mib, 130, ap->ptr);
		if (!pm)
			continue;
		/* needed only where the OLT's own filters cannot steer the row: its treated VID reaches more than one unicast ANI
		 * port of P's bridge (MEO: 724 on both mappers). A row whose treated VID one port alone takes (anime4000's 209 /
		 * 400 / 500, each its own filter) is delivered as the OLT made it: nothing placed, the OLT's provisioning stands */
		if (r6_takers(f.t_i_vid < 4096 ? f.t_i_vid : f.f_i_vid) <= 1) {
			M.row_rule[r] = 0;
			continue;
		}
		if (!OMCID_PLACE_R6_REALISE)
			continue;
		/* 1. P's row keeps the tag: a pure pass (W966 casea's `…000f0000000f0000`) when the OLT's treatment copies the
		 *    priority, else the same VID with the OLT's priority */
		memcpy(keep, M.row[r], 16);
		if (f.t_i_prio == 8 || f.t_i_prio == 9) {
			static const u8 pass[8] = { 0, 0x0f, 0, 0, 0, 0x0f, 0, 0 };
			memcpy(keep + 8, pass, 8);
		} else {
			u32 w = (u32)f.f_i_vid << 3 | f.t_i_tpid;
			keep[14] = (u8)(w >> 8);
			keep[15] = (u8)w;
		}
		{
			char note[OMCID_OV_NOTE];
			snprintf(note, sizeof note, "row VID %u (padding %u): VID %u kept at the router point", (unsigned)f.f_i_vid,
				 (unsigned)f.pad, (unsigned)f.f_i_vid);
			want_row(6, M.p171, keep, note);
			memcpy(M.row[r], keep, 16);
		}
		/* 2. the per-GEM translation: a LOCAL ME 171 (association 1) on the port's mapper — ONE per port, every R6 row naming
		 *    the port in it (two on one mapper bound its GEM ports to the second one alone, whose DISCARD defaults then
		 *    dropped the first row's VID — W1030 F1): the OLT's rows + DISCARD defaults */
		{
			static const u8 tpid[2] = { 0x81, 0x00 }, ds0 = 0;
			static const u8 dis[3][16] = {
				{ 0xf8, 0, 0, 0, 0xf8, 0, 0, 0, 0xc0, 0x0f, 0, 0, 0, 0x0f, 0, 0 },
				{ 0xf8, 0, 0, 0, 0xe8, 0, 0, 0, 0xc0, 0x0f, 0, 0, 0, 0x0f, 0, 0 },
				{ 0xe8, 0, 0, 0, 0xe8, 0, 0, 0, 0xc0, 0x0f, 0, 0, 0, 0x0f, 0, 0 },
			};
			u16 id = 0;
			u32 b;
			for (b = 0; b < M.nr6b && M.r6b[b] != ap->me; b++) {}
			if (b < M.nr6b) {
				/* the port's LOCAL ME 171 of this compile: one more translation in it */
				id = M.r6id[b];
				if (M.r6n[b] < 255)
					M.r6n[b]++;
				if (M.r6e[b])
					snprintf(M.r6e[b]->note, sizeof M.r6e[b]->note,
						 "association 1 on p-mapper 0x%04x: %u translations, DISCARD defaults", (unsigned)ap->ptr,
						 (unsigned)M.r6n[b]);
				want_row(6, id, M.row_olt[r], "the OLT's translation, at the GEMs");
			} else {
				struct omcid_ov *e;
				char note[OMCID_OV_NOTE];
				id = local_id(171, (u16)(PL_LOCAL_R6 + (u16)r), 1u << 16 | ap->ptr);
				if (!id) {
					conflict(6, "no free LOCAL ME 171 id for port %u", (unsigned)ap->pn);
					continue;
				}
				snprintf(note, sizeof note, "association 1 on p-mapper 0x%04x: %u <-> %u, DISCARD defaults", (unsigned)ap->ptr,
					 (unsigned)f.f_i_vid, (unsigned)f.t_i_vid);
				if (!(e = want_local(6, 171, id, 1u << 16 | ap->ptr, note)))
					continue;
				if (M.nr6b < PL_PORTS) {
					M.r6b[M.nr6b] = ap->me;
					M.r6id[M.nr6b] = id;
					M.r6e[M.nr6b] = e;
					M.r6n[M.nr6b] = 1;
					M.nr6b++;
				}
				img_set(e, 1, 1);
				img_set(e, 7, ap->ptr);
				want_attr(6, 171, id, 3, tpid, 2, "TPIDs and downstream mode");
				want_attr(6, 171, id, 4, tpid, 2, "TPIDs and downstream mode");
				want_attr(6, 171, id, 5, &ds0, 1, "TPIDs and downstream mode");
				want_row(6, id, M.row_olt[r], "the OLT's translation, at the GEMs");
				for (u32 d = 0; d < 3; d++)
					want_row(6, id, dis[d], "DISCARD default");
			}
		}
		/* 3. the port's ME 84 admits the kept VID (the egress filter tests the TREATED VID, W966 Q1a): the kept VIDs of every
		 *    row naming the port, then the OLT's — built on what this compile already wants for it (W1030 F1: built on the
		 *    OLT's list alone, the port admitted only the last row's VID) */
		{
			u8 cnt, fop, nn;
			if (filter_now(ap->me, list, &cnt, &fop) && cnt > 0 && cnt < 12) {
				bool in_list = false;
				n = filter_of(ap->me, vids, 12, &has84);
				for (u8 i = 0; i < n; i++)
					in_list = in_list || vids[i] == f.f_i_vid;
				if (!in_list) {
					char note[OMCID_OV_NOTE];
					memmove(list + 2, list, 22);
					list[0] = (u8)(f.f_i_vid >> 8);
					list[1] = (u8)f.f_i_vid;
					nn = (u8)(cnt + 1u);
					snprintf(note, sizeof note, "filter of bridge port 0x%04x admits VID %u", (unsigned)ap->me,
						 (unsigned)f.f_i_vid);
					want_attr(6, 84, ap->me, 1, list, 24, note);
					want_attr(6, 84, ap->me, 3, &nn, 1, note);
				}
			}
		}
	}
}

/* R5 (merge; W970 D5: not built — it changes no corpus session): another bridge holding a UNI-side port and an ANI port whose
 * filter carries a VID no ANI port of P's bridge carries. Said in conflicts[] so the line that needs it is seen. */
static void note_r5(void)
{
	u16 have[48], nh = 0;
	if (!M.has_lan)
		return;
	for (u32 i = 0; i < M.nport; i++) {
		u16 v[12];
		bool has;
		u8 n;
		if (M.port[i].bridge != M.lan_bridge || !ani_side(M.port[i].tp))
			continue;
		n = filter_of(M.port[i].me, v, 12, &has);
		for (u8 k = 0; k < n && nh < 48; k++)
			have[nh++] = v[k];
	}
	for (u32 i = 0; i < M.nport; i++) {
		const struct pl_port *u = &M.port[i];
		if (u->bridge == M.lan_bridge || !uni_side(u->tp))
			continue;
		for (u32 j = 0; j < M.nport; j++) {
			u16 v[12];
			bool has;
			u8 n;
			if (M.port[j].bridge != u->bridge || !ani_side(M.port[j].tp))
				continue;
			n = filter_of(M.port[j].me, v, 12, &has);
			for (u8 k = 0; k < n; k++) {
				bool found = false;
				for (u16 h = 0; h < nh && !found; h++)
					found = have[h] == v[k];
				if (!found) {
					conflict(5, "bridge 0x%04x (UNI-side port 0x%04x) carries VID %u on port 0x%04x, which the router "
						 "point's bridge 0x%04x lacks: R5 (merge) is not built", (unsigned)u->bridge, (unsigned)u->me,
						 (unsigned)v[k], (unsigned)M.port[j].me, (unsigned)M.lan_bridge);
					return;
				}
			}
		}
	}
}

/* ---- the Service Map's services ---- */
/* one pair into a list (once; W998 G10: a row's Ethertype filter makes its own entry — sudo's IPoE / PPPoE / ARP / IPv6 rows
 * that all tag VID 100 are four, not one) */
static void svc_vid_ety(struct omcid_pl_vid *a, u8 *n, s32 router, s32 olt, s8 pcp, u8 ety)
{
	for (u8 i = 0; i < *n; i++)
		if (a[i].router_vid == router && a[i].olt_vid == olt && a[i].ety == ety)
			return;
	if (*n < OMCID_PL_VIDS) {
		a[*n].router_vid = router;
		a[*n].olt_vid = olt;
		a[*n].pcp = pcp;
		a[*n].ety = ety;
		(*n)++;
	}
}

static void svc_vid(struct omcid_pl_vid *a, u8 *n, s32 router, s32 olt, s8 pcp)
{
	svc_vid_ety(a, n, router, olt, pcp, 0);
}

/* W998 (G5): a bridge port's programmed filter as the GPE applies it — the forward operation's TCI mask and flags from the
 * update's own table (omcid_tf_op_mask). false = no filter programmed (no ME 84, or a count of 0) */
static bool port_filter(u16 me47, u16 *v, u8 *n, u16 *mask, u8 *fl)
{
	bool has;
	u8 op;
	*n = filter_op(me47, v, 12, &has, &op);
	if (!has)
		return false;
	*mask = omcid_tf_op_mask(op, omcid_omcc_bit(), fl);
	return true;
}

/* does a bridge port pass treated VID t upstream (its effective filter; no ME 84 = every VID). W998 (G5): as the forward
 * operation programs it — tagged frames dropped (flag 6: op 0x01) none; tagged frames passed (flag 7: 0x00 / 0x02 / 0x15)
 * every VID; a mask that does not compare the VID (0 / 0xe000, the priority-only ops) every VID; else a list match passes
 * when the op passes on a match (flag 5, positive filtering) and fails when it does not (negative filtering) */
static bool port_takes(u16 me47, u16 t)
{
	u16 v[12], mask;
	u8 n, fl;
	bool match = false;
	if (!port_filter(me47, v, &n, &mask, &fl))
		return true;
	if (fl & 0x40u)
		return false;
	if ((fl & 0x80u) || !(mask & 0x0fffu))
		return true;
	for (u8 i = 0; i < n; i++)
		match = match || (v[i] & mask & 0x0fffu) == (t & mask & 0x0fffu);
	return match ? (fl & 0x20u) != 0 : !(fl & 0x20u);
}

/* the VIDs a unicast service of P's bridge carries: P's rows naming this port (R6), else the rows whose treated VID it takes */
static void svc_vids_unicast(struct omcid_pl_svc *s, const struct pl_port *p)
{
	for (u32 r = 0; r < M.nrow; r++) {
		struct omcid_ev_fields f;
		const u8 *row = M.row_rule[r] == 6 ? M.row_olt[r] : M.row[r];
		s32 rv, ov;
		s8 pcp;
		omcid_ev_row_decode(row, &f);
		if (f.t_remove == 3 || f.f_o_prio != 15 || f.f_i_prio == 14)
			continue;   /* a discard, a double-tag filter, a default rule */
		rv = f.f_i_prio == 15 ? OMCID_PL_VID_UNTAGGED : f.f_i_vid < 4096 ? (s32)f.f_i_vid : OMCID_PL_VID_NULL;
		if (rv == OMCID_PL_VID_NULL)
			continue;
		if (f.t_i_prio == 15)
			ov = f.t_remove ? OMCID_PL_VID_UNTAGGED : rv;
		else
			ov = f.t_i_vid < 4096 ? (s32)f.t_i_vid : f.t_i_vid == 4096 ? rv : OMCID_PL_VID_NULL;
		pcp = f.t_i_prio < 8 ? (s8)f.t_i_prio : -1;
		if (M.row_rule[r] == 6) {
			if (f.pad != p->pn)
				continue;
			s->rules |= 1u << 5;
		} else if (ov < 0 || !port_takes(p->me, (u16)ov)) {
			continue;
		}
		svc_vid_ety(s->us, &s->nus, rv, ov, pcp, f.f_ety);
		svc_vid(s->ds, &s->nds, rv, ov, -1);
	}
}

/* W995 (G2): a downstream broadcast GEM port (G.988 9.2.4 interworking option 6) carries nothing upstream; downstream, a frame
 * it brings meets P's rows as they are in force (an R6 row kept at P included): the OLT VID of each row that the port's
 * effective filter admits (no ME 84 = every VID). As for a unicast port, only a TAGGED OLT side is judged (the rows' untagged
 * defaults are on every ME 171 and say nothing about this port). -> the number of rows with a tagged OLT side (0 = nothing to
 * judge it by: sudo's scrubbed reports leave P only the defaults) */
static u32 svc_vids_broadcast(struct omcid_pl_svc *s, const struct pl_port *p)
{
	u32 cand = 0;
	for (u32 r = 0; r < M.nrow; r++) {
		struct omcid_ev_fields f;
		s32 rv, ov;
		omcid_ev_row_decode(M.row[r], &f);
		if (f.t_remove == 3 || f.f_o_prio != 15 || f.f_i_prio == 14)
			continue;
		rv = f.f_i_prio == 15 ? OMCID_PL_VID_UNTAGGED : f.f_i_vid < 4096 ? (s32)f.f_i_vid : OMCID_PL_VID_NULL;
		if (rv == OMCID_PL_VID_NULL)
			continue;
		if (f.t_i_prio == 15)
			ov = f.t_remove ? OMCID_PL_VID_UNTAGGED : rv;
		else
			ov = f.t_i_vid < 4096 ? (s32)f.t_i_vid : f.t_i_vid == 4096 ? rv : OMCID_PL_VID_NULL;
		if (ov < 0)
			continue;
		cand++;
		if (port_takes(p->me, (u16)ov))
			svc_vid(s->ds, &s->nds, rv, ov, -1);
	}
	return cand;
}

/* W998 (G6): the VLAN operation in force at the router point — the ME that holds P's LAN port's ext-VLAN slot (omcid's own
 * handler state, as place_intent_rows reads it): P's ME 171 rows (the OLT's, or the overlay's) · NONE (the slot is free: no
 * VLAN operation, frames cross P unchanged, G.988 9.3.13 / 9.3.12 both absent) · a ME 78 (G.988 9.3.12, *t78) · OTHER (another
 * ME holds it, or P is not mapped to a LAN port yet: nothing to judge by) */
enum { PV_ROWS, PV_NONE, PV_78, PV_OTHER };
static u8 p_vlan_op(struct me **t78, u32 *held)
{
	u32 lan = 0, key = 0;
	*t78 = NULL;
	*held = 0;
	if (M.has_p171)
		return PV_ROWS;
	if (!p_lan(&lan))
		return PV_OTHER;
	if (!omcid_ev_lan_held(lan, &key))
		return PV_NONE;
	*held = key;
	/* W998 (G11): a ME 78 holds it (its handler bound it to P's LAN port: association 0 / 10 / 11 by its own id, 3 by the
	 * bridge port — omci_api_vlan_tagging_operation_conf_data_update), and it is in the MIB */
	if (key >> 16 == 78 && (*t78 = olt_find(M.mib, 78, (u16)key)) != NULL)
		return PV_78;
	return PV_OTHER;
}

/* W998 (G6): does a bridge port's effective filter pass every tagged VID (no ME 84 programmed: a count of 0 programs none —
 * omci_api_vlan_tagging_filter_data_update) */
static bool port_any(u16 me47)
{
	u16 v[12], mask;
	u8 n, fl;
	if (!port_filter(me47, v, &n, &mask, &fl))
		return true;
	/* W998 (G5): tagged frames passed, the VID not compared, or negative filtering (every VID but the listed: "any" is
	 * the nearest the pairs can say) */
	return !(fl & 0x40u) && ((fl & 0x80u) || !(mask & 0x0fffu) || !(fl & 0x20u));
}

/* ... and untagged frames (W998 G5: the forward operation's flag 2) */
static bool port_takes_untagged(u16 me47)
{
	u16 v[12], mask;
	u8 n, fl;
	return !port_filter(me47, v, &n, &mask, &fl) || (fl & 0x04u);
}

/* a VID of the map (an int, OMCID_PL_VID_UNTAGGED or OMCID_PL_VID_ANY) through a bridge port */
static bool port_takes_v(u16 me47, s32 t)
{
	if (t == OMCID_PL_VID_UNTAGGED)
		return port_takes_untagged(me47);
	if (t == OMCID_PL_VID_ANY)
		return port_any(me47);
	return t >= 0 && port_takes(me47, (u16)t);
}

/* the tagged VIDs that cross unchanged between P's own bridge port (the router-side admission) and port p: those both admit
 * (the list of whichever restricts, p's first) into v[]; true (and n 0) = every VID ("any": neither filters) */
static bool cand_vids(const struct pl_port *p, u16 *v, u8 *n)
{
	u16 c[12];
	bool has;
	u8 k;
	*n = 0;
	if (port_any(p->me) && port_any(M.lan_me))
		return true;
	k = filter_of(port_any(p->me) ? M.lan_me : p->me, c, 12, &has);
	for (u8 i = 0; i < k; i++)
		if (port_takes(p->me, c[i]) && port_takes(M.lan_me, c[i]))
			v[(*n)++] = c[i];
	return false;
}

/* W998 (G6): no VLAN operation at P — frames cross the router point unchanged both ways, so a VID reaches this port when
 * both P's own bridge port (the router-side admission) and this one admit it: {v -> v} for each such VID; "any" when
 * neither filters; untagged when both pass untagged frames. us_too false = a downstream broadcast port (ds only). The
 * number of entries */
static u8 svc_vids_open(struct omcid_pl_svc *s, const struct pl_port *p, bool us_too)
{
	u16 v[12];
	u8 n;
	if (cand_vids(p, v, &n)) {
		if (us_too)
			svc_vid(s->us, &s->nus, OMCID_PL_VID_ANY, OMCID_PL_VID_ANY, -1);
		svc_vid(s->ds, &s->nds, OMCID_PL_VID_ANY, OMCID_PL_VID_ANY, -1);
	}
	for (u8 i = 0; i < n; i++) {
		if (us_too)
			svc_vid(s->us, &s->nus, v[i], v[i], -1);
		svc_vid(s->ds, &s->nds, v[i], v[i], -1);
	}
	if (port_takes_untagged(p->me) && port_takes_untagged(M.lan_me)) {
		if (us_too)
			svc_vid(s->us, &s->nus, OMCID_PL_VID_UNTAGGED, OMCID_PL_VID_UNTAGGED, -1);
		svc_vid(s->ds, &s->nds, OMCID_PL_VID_UNTAGGED, OMCID_PL_VID_UNTAGGED, -1);
	}
	return us_too ? s->nus : s->nds;
}

/* W998 (G11): the router point's VLAN operation is a ME 78 (G.988 9.3.12; the modes as its handler realises them, omcid_api_vlan.c
 * ev78_us_mode_1 / _2 / ev78_ds_mode_1). Tagging sits farther from the bridge than filtering (9.3.12), so P's own bridge port
 * (ME 84) and this port see the TREATED frame upstream. Upstream mode 0 — frames as sent: what crosses unchanged (as G6);
 * 1 — every frame (untagged or single-tagged) tagged / overwritten with attr 2's TCI: {untagged -> V} and {"any" -> V}, the
 * TCI's priority, when both ports admit V; 2 — attr 2's tag added: {untagged -> V} (a tagged frame leaves double-tagged — not a
 * pair: the why says so). Downstream mode 0 — as received (the OLT's VID reaches the router); 1 — the outer tag removed
 * (untagged at the router). us_too false = a downstream broadcast port (ds only). The number of entries */
static u8 svc_vids_78(struct omcid_pl_svc *s, const struct pl_port *p, const struct me *t78, bool us_too)
{
	u8 us = (u8)olt_num(t78, 1), ds = (u8)olt_num(t78, 3);
	u16 tci = (u16)olt_num(t78, 2), V = tci & 0x0fffu, v[12];
	s8 pcp = (s8)(tci >> 13);
	u8 n;
	bool any;
	if (us > 2 || ds > 1)
		return 0;   /* not a mode the handler realises (the validate refuses it) */
	if (!us_too || us == 0) {
		/* what reaches the port unchanged (a broadcast port downstream: its frames before the strip) */
		any = cand_vids(p, v, &n);
		if (any) {
			if (us_too)
				svc_vid(s->us, &s->nus, OMCID_PL_VID_ANY, OMCID_PL_VID_ANY, -1);
			svc_vid(s->ds, &s->nds, OMCID_PL_VID_ANY, ds ? OMCID_PL_VID_UNTAGGED : OMCID_PL_VID_ANY, -1);
		}
		for (u8 i = 0; i < n; i++) {
			if (us_too)
				svc_vid(s->us, &s->nus, v[i], v[i], -1);
			svc_vid(s->ds, &s->nds, ds ? OMCID_PL_VID_UNTAGGED : (s32)v[i], v[i], -1);
		}
		if (port_takes_untagged(p->me) && port_takes_untagged(M.lan_me)) {
			if (us_too)
				svc_vid(s->us, &s->nus, OMCID_PL_VID_UNTAGGED, OMCID_PL_VID_UNTAGGED, -1);
			svc_vid(s->ds, &s->nds, OMCID_PL_VID_UNTAGGED, OMCID_PL_VID_UNTAGGED, -1);
		}
		return us_too ? s->nus : s->nds;
	}
	if (!port_takes(p->me, V) || !port_takes(M.lan_me, V))
		return 0;
	svc_vid(s->us, &s->nus, OMCID_PL_VID_UNTAGGED, V, pcp);
	if (us == 1)
		svc_vid(s->us, &s->nus, OMCID_PL_VID_ANY, V, pcp);
	svc_vid(s->ds, &s->nds, ds ? OMCID_PL_VID_UNTAGGED : (s32)V, V, -1);
	return s->nus;
}

/* W998 (G11): the why of a ME 78 router point */
static void why_78(char *b, u32 n, const struct me *t78, bool bcast, bool none)
{
	static const char *const usw[3] = { "frames pass as sent", "frames tagged with VID %u", "VID %u added" };
	u8 us = (u8)olt_num(t78, 1), ds = (u8)olt_num(t78, 3);
	u16 V = (u16)olt_num(t78, 2) & 0x0fffu;
	char up[40];
	if (us > 2 || ds > 1) {
		snprintf(b, n, "the router point's VLAN operation (ME 78 0x%04x) has modes omcid does not realise (%u / %u)",
			 (unsigned)t78->instance, (unsigned)us, (unsigned)ds);
		return;
	}
	snprintf(up, sizeof up, usw[us], (unsigned)V);
	if (none)
		snprintf(b, n, "%sthe router point's VLAN operation (ME 78 0x%04x: %s upstream) leaves no VLAN both its filter "
			 "and the router's bridge port's admit", bcast ? "downstream only; " : "", (unsigned)t78->instance, up);
	else
		snprintf(b, n, "%sthe router point's VLAN operation (ME 78 0x%04x): %s upstream, %s downstream%s",
			 bcast ? "downstream only; " : "", (unsigned)t78->instance, up,
			 ds ? "the outer tag removed" : "frames as received", us == 2 && !bcast ? " (a tagged frame gets a second tag)" : "");
}

/* W998 (G7): is bridge port me47 one R6 put a LOCAL ME 171 behind (its DISCARD defaults drop every frame but the row's)? */
static bool r6_bound(u16 me47)
{
	for (u32 i = 0; i < M.nr6b; i++)
		if (M.r6b[i] == me47)
			return true;
	return false;
}

/* W998 (G7): P's rows other than the defaults (the ones a frame is tested against first): `vid` >= 0 = does one's single-tag
 * filter take tagged VID vid (its VID, or any VID); olt true = does one send `vid` to the OLT (its treated VID — downstream, a
 * frame of that VID meets that row's inverse, not the default) */
static bool rows_take(u16 vid, bool olt)
{
	for (u32 r = 0; r < M.nrow; r++) {
		struct omcid_ev_fields f;
		omcid_ev_row_decode(M.row_rule[r] == 6 ? M.row_olt[r] : M.row[r], &f);
		if (f.f_o_prio != 15 || f.f_i_prio == 14 || f.t_remove == 3)
			continue;   /* a double-tag row, the tagged defaults, a discard */
		if (!olt) {
			if (f.f_i_prio < 14 && (f.f_i_vid == vid || f.f_i_vid == 4096))
				return true;
			continue;
		}
		/* the OLT side (the untagged rows count: their inverse takes the VID back downstream) */
		if (f.t_i_prio != 15 && (f.t_i_vid == vid || (f.t_i_vid == 4096 && f.f_i_prio < 14 && f.f_i_vid == vid)))
			return true;
		if (f.t_i_prio == 15 && !f.t_remove && f.f_i_prio < 14 && f.f_i_vid == vid)
			return true;
	}
	return false;
}

/* W998 (G7): another unicast port of P's bridge (the OLT's, not a downstream broadcast GEM) that passes VID t upstream */
static bool other_takes(const struct pl_port *p, s32 t)
{
	for (u32 j = 0; j < M.nport; j++) {
		const struct pl_port *q = &M.port[j];
		struct me *gi;
		if (q == p || q->bridge != M.lan_bridge || (q->tp != 3 && q->tp != 5) || omcid_overlay_is_local(47, q->me))
			continue;
		gi = q->tp == 5 ? olt_find(M.mib, 266, q->ptr) : NULL;
		if (gi && olt_num(gi, 2) == 6)
			continue;
		if (t == OMCID_PL_VID_ANY || port_takes_v(q->me, t))
			return true;   /* (for "any": any other unicast port at all makes it ambiguous) */
	}
	return false;
}

/* W998 (G7): P's default rule for single-tagged frames (G.988 9.3.13: filter outer priority 15, inner 14 — a tagged frame no
 * other row takes) when it PASSES them unchanged (nothing removed and nothing added, or the tag removed and re-added as
 * copied): the router's tagged VLANs other than the rows' cross P as they are. Upstream, {v -> v} for each VID P's own bridge
 * port and this port admit that no other row takes and that reaches no other unicast port of P's bridge (an ambiguous VID is
 * left out: never a duplicate made from a default); "any" only for the bridge's one unicast port when neither filters; none
 * behind an R6 LOCAL ME 171 (its DISCARD defaults drop them). Downstream {v -> v} where no row sends v to the OLT (that row's
 * inverse takes it back). Tagged frames only: an untagged OLT side says nothing about one port (W995). us_too false = a
 * downstream broadcast port. The number of entries added */
static u8 svc_vids_default(struct omcid_pl_svc *s, const struct pl_port *p, bool us_too)
{
	struct omcid_ev_fields d;
	bool found = false;
	u8 added = 0, n;
	u16 v[12];
	for (u32 r = 0; r < M.nrow && !found; r++) {
		omcid_ev_row_decode(M.row[r], &d);
		found = d.f_o_prio == 15 && d.f_i_prio == 14;
	}
	if (!found || d.t_o_prio != 15 ||
	    !((d.t_remove == 0 && d.t_i_prio == 15) || (d.t_remove == 1 && d.t_i_prio == 8 && d.t_i_vid == 4096)))
		return 0;
	if (us_too && r6_bound(p->me))
		return 0;
	for (u32 r = 0; r < M.nrow; r++) {
		struct omcid_ev_fields f;
		omcid_ev_row_decode(M.row_rule[r] == 6 ? M.row_olt[r] : M.row[r], &f);
		if (f.f_o_prio == 15 && f.f_i_prio < 14 && f.f_i_vid == 4096 && f.t_remove != 3)
			return 0;   /* a row takes every tagged VID: the default never applies */
	}
	if (cand_vids(p, v, &n)) {
		if (!us_too || !other_takes(p, OMCID_PL_VID_ANY)) {
			if (us_too)
				svc_vid(s->us, &s->nus, OMCID_PL_VID_ANY, OMCID_PL_VID_ANY, -1);
			svc_vid(s->ds, &s->nds, OMCID_PL_VID_ANY, OMCID_PL_VID_ANY, -1);
			added++;
		}
		return added;
	}
	for (u8 i = 0; i < n; i++) {
		bool ds = !rows_take(v[i], true);
		if (us_too && (rows_take(v[i], false) || other_takes(p, v[i])))
			continue;
		if (us_too)
			svc_vid(s->us, &s->nus, v[i], v[i], -1);
		if (ds)
			svc_vid(s->ds, &s->nds, v[i], v[i], -1);
		if (us_too || ds)
			added++;
	}
	return added;
}

/* W995 (G3): does bridge `bridge` (not P's) serve only UNIs the module does not have — at least one UNI-side port, and every
 * one of them on a PPTP / VEIP the MIB lacks (the R2 test, r2_candidate)? The first such port into *u */
static bool bridge_absent_uni(u16 bridge, const struct pl_port **u)
{
	bool any = false;
	*u = NULL;
	for (u32 i = 0; i < M.nport; i++) {
		const struct pl_port *q = &M.port[i];
		if (q->bridge != bridge || !uni_side(q->tp))
			continue;
		if (r2_candidate(q))
			return false;
		if (!*u)
			*u = q;
		any = true;
	}
	return any;
}

/* W995 (G1): the router side of a downstream multicast VID under the profile's downstream control (G.988 9.3.27 attr 16). What
 * omcid DOES: controls 5-7 are realised as 2-4 (omcid_api_mcast.c mc_ds_tpl rows 5-7 = rows 2-4, stock2's .rodata): the
 * package row's VID (UNI) is not used */
static s32 mc_ds_router(u8 ctrl, u16 tci, s32 ani)
{
	if (ctrl == 0)
		return ani;
	if (ctrl == 1)
		return OMCID_PL_VID_UNTAGGED;
	if (ctrl <= 7)
		return (s32)(tci & 0x0fffu);
	return OMCID_PL_VID_NULL;   /* not a control omcid realises (the update fails) */
}

static const char *mc_proto(u8 v, char *b, u32 n)
{
	if (v == 16 || v == 17)
		snprintf(b, n, "MLDv%u", (unsigned)(v - 15u));
	else
		snprintf(b, n, "IGMPv%u", (unsigned)v);
	return b;
}

/* W995 (G1): a multicast service. The subscriber is the ME 310 of the router's bridge port (G.988 9.3.28: its instance is the
 * bridge port's); its profile, the first package row's profile pointer, else attr 2 — msc_update's choice. Downstream: the ANI
 * VIDs of the dynamic access control list (0 = an untagged flow) and of the multicast port's ME 84 (none = every VID), each
 * with the router-side VID the profile's downstream control gives. Upstream: one entry, the IGMP joins as the router sent them
 * and as the profile's upstream control tags them (they ride the unicast path). delivered: STRUCTURAL — the port in P's
 * bridge, a subscriber with a profile, bound by its handler to a LAN port */
static void mc_describe(struct omcid_pl_svc *s, const struct pl_port *p)
{
	struct omcid_pl_igmp *g = &s->igmp;
	struct me *sub = M.has_lan ? olt_find(M.mib, 310, M.lan_me) : NULL, *prof = NULL;
	const struct omci_msc_inst *mi = NULL;
	char pr[8];
	u16 pid;
	if (sub) {
		mi = omci_mcast_msc(sub->instance);
		g->has_sub = true;
		g->sub = sub->instance;
		pid = mi && mi->n ? get_be16(mi->pkg[0] + 10) : (u16)olt_num(sub, 2);
		if ((prof = mib_me_find(M.mib, 309, pid)) == NULL)
			prof = mib_me_find(M.mib, 65531, pid);
	}
	if (prof) {
		bool ext = prof->class_id != 309;
		const u8 *pd = prof->data, *t = pd + (ext ? EMOP_D_DS_TCI : MOP_D_DS_TCI);
		g->has_prof = true;
		g->prof_cls = prof->class_id;
		g->prof_inst = prof->instance;
		g->version = pd[MOP_D_VERSION];
		g->us_ctrl = pd[MOP_D_US_CTRL];
		g->us_tci = get_be16(pd + MOP_D_US_TCI);
		g->zte = mib_me_find(M.mib, 65282, prof->instance) != NULL;
		g->ds_ctrl = g->zte ? 0 : t[0];
		g->ds_tci = g->zte ? 0 : get_be16(t + 1);
		if (!ext) {
			const struct omci_mop_inst *in = omci_mcast_mop(prof->instance);
			for (u32 i = 0; in && i < in->nd; i++)
				if (in->d[i].have[0]) {
					u16 v = get_be16(in->d[i].part[0] + 4) & 0x0fffu;
					svc_vid(s->ds, &s->nds, OMCID_PL_VID_NULL, v ? (s32)v : OMCID_PL_VID_UNTAGGED, -1);
				}
			g->groups = in ? in->nd : 0;
		} else {
			const struct omci_emop_inst *in = omci_mcast_emop(prof->instance);
			for (u32 i = 0; in && i < in->nd; i++) {
				u16 v = get_be16(in->d[i].part[0] + 4) & 0x0fffu;
				svc_vid(s->ds, &s->nds, OMCID_PL_VID_NULL, v ? (s32)v : OMCID_PL_VID_UNTAGGED, -1);
			}
			g->groups = in ? in->nd : 0;
		}
	}
	if (p) {
		u16 v[12];
		bool has;
		u8 n = filter_of(p->me, v, 12, &has);
		for (u8 i = 0; i < n; i++)
			svc_vid(s->ds, &s->nds, OMCID_PL_VID_NULL, v[i], -1);
	}
	if (!s->nds)
		svc_vid(s->ds, &s->nds, OMCID_PL_VID_NULL, OMCID_PL_VID_ANY, -1);
	for (u8 i = 0; i < s->nds; i++)
		s->ds[i].router_vid = !prof || g->zte ? OMCID_PL_VID_NULL :
				      g->ds_ctrl == 0 ? s->ds[i].olt_vid : mc_ds_router(g->ds_ctrl, g->ds_tci, s->ds[i].olt_vid);
	if (prof)
		svc_vid(s->us, &s->nus, OMCID_PL_VID_ANY,
			g->us_ctrl == 0 ? OMCID_PL_VID_ANY : g->us_ctrl <= 3 ? (s32)(g->us_tci & 0x0fffu) : OMCID_PL_VID_NULL,
			(g->us_ctrl == 1 || g->us_ctrl == 2) ? (s8)(g->us_tci >> 13) : -1);
	/* delivered */
	if (!p) {
		s->delivered = "unknown";
		snprintf(s->why, sizeof s->why, "the multicast GEM port is on no bridge (no bridge port of TP type 6)");
	} else if (p->bridge != M.lan_bridge || !M.has_lan) {
		s->delivered = "no";
		snprintf(s->why, sizeof s->why, "its bridge 0x%04x holds no port at the router point", (unsigned)p->bridge);
	} else if (!sub) {
		s->delivered = "no";
		snprintf(s->why, sizeof s->why, "the OLT set up no multicast subscriber (ME 310) for the router's bridge port "
			 "0x%04x", (unsigned)M.lan_me);
	} else if (!prof) {
		s->delivered = "no";
		snprintf(s->why, sizeof s->why, "its multicast subscriber (ME 310 0x%04x) names no multicast operations profile",
			 (unsigned)sub->instance);
	} else if (!mi || mi->lan < 0) {
		s->delivered = "no";
		snprintf(s->why, sizeof s->why, "its multicast subscriber (ME 310 0x%04x) is bound to no LAN port",
			 (unsigned)sub->instance);
	} else if (!s->ngem) {
		s->delivered = "no";
		snprintf(s->why, sizeof s->why, "no GEM port behind its TP");
	} else if (g->zte) {
		s->delivered = "yes";
		snprintf(s->why, sizeof s->why, "%s (ME %u 0x%04x); downstream tags as the OLT's ME 65282 0x%04x sets them",
			 mc_proto(g->version, pr, sizeof pr), (unsigned)g->prof_cls, (unsigned)g->prof_inst, (unsigned)g->prof_inst);
	} else {
		static const char *const dsw[] = { "tags as sent", "outer tag stripped", "a tag added", "the tag replaced",
						   "the VID replaced" };
		u8 c = g->ds_ctrl;
		s->delivered = "yes";
		if (c >= 5 && c <= 7)   /* G1b: what omcid does (the package row's VID (UNI) is not used) */
			snprintf(s->why, sizeof s->why, "%s (ME %u 0x%04x); downstream: %s (control %u, realised as control %u)",
				 mc_proto(g->version, pr, sizeof pr), (unsigned)g->prof_cls, (unsigned)g->prof_inst, dsw[c - 3u],
				 (unsigned)c, (unsigned)(c - 3u));
		else
			snprintf(s->why, sizeof s->why, "%s (ME %u 0x%04x); downstream: %s", mc_proto(g->version, pr, sizeof pr),
				 (unsigned)g->prof_cls, (unsigned)g->prof_inst, c <= 4 ? dsw[c] : "a control omcid does not realise");
	}
}

/* the duplicate-upstream test of a unicast service judged yes: an upstream VID of it that another unicast port of the same
 * bridge also passes -> no + why. An untagged / "any" side is judged only where the pairs are the whole service (`whole`:
 * W998 — a transparent router point or a ME 78 one) */
static void dup_check(struct omcid_pl_svc *s, const struct pl_port *p, bool whole)
{
	for (u8 k = 0; k < s->nus; k++) {
		s32 t = s->us[k].olt_vid;
		bool judge;
		if (s->rules & (1u << 5))
			t = s->us[k].router_vid;   /* kept at P: the bridge sees the router's VID */
		judge = t >= 0 || (whole && (t == OMCID_PL_VID_UNTAGGED || t == OMCID_PL_VID_ANY));
		for (u32 j = 0; j < M.nport && judge; j++) {
			const struct pl_port *q = &M.port[j];
			if (q->me == p->me || q->bridge != p->bridge || (q->tp != 3 && q->tp != 5) || omcid_overlay_is_local(47, q->me))
				continue;
			if (q->tp == 5) {
				struct me *gi = olt_find(M.mib, 266, q->ptr);
				if (gi && olt_num(gi, 2) == 6)
					continue;   /* a downstream broadcast GEM: never upstream */
			}
			if (port_takes_v(q->me, t)) {
				s->delivered = "no";
				if (t >= 0)
					snprintf(s->why, sizeof s->why, "VID %d also reaches bridge port 0x%04x (a duplicate upstream)",
						 (int)t, (unsigned)q->me);
				else
					snprintf(s->why, sizeof s->why, "%s also reach bridge port 0x%04x (a duplicate upstream)",
						 t == OMCID_PL_VID_ANY ? "frames of every VLAN" : "untagged frames", (unsigned)q->me);
				break;
			}
		}
	}
}

static void services(void)
{
	struct me *t78 = NULL;
	u32 held = 0;
	u8 pv = M.has_lan ? p_vlan_op(&t78, &held) : PV_OTHER;
	bool open = pv == PV_NONE || pv == PV_78;   /* the pairs below are the whole service (no rows of P to add to) */
	g_map.nsvc = 0;
	for (u32 i = 0; i < M.nport; i++) {
		const struct pl_port *p = &M.port[i];
		struct omcid_pl_svc *s;
		struct me *tp;
		const struct pl_port *u;
		u32 bcand = 0;
		u8 rows_n = 0;
		bool dflt = false;            /* W998 (G7): P's default rule passes tagged frames to it */
		if (!ani_side(p->tp) || omcid_overlay_is_local(47, p->me))
			continue;
		if (g_map.nsvc >= OMCID_PL_SVC_MAX)
			break;
		s = &g_map.svc[g_map.nsvc++];
		memset(s, 0, sizeof *s);
		s->me47 = p->me;
		s->bridge = p->bridge;
		s->port_num = p->pn;
		s->tp_cls = p->tp == 3 ? 130 : p->tp == 5 ? 266 : 281;
		s->tp_inst = p->ptr;
		s->mc = p->tp == 6;
		s->ngem = gems_of(p, s->gem, OMCID_PL_GEMS);
		tp = p->tp == 5 ? olt_find(M.mib, 266, p->ptr) : NULL;
		s->role = s->mc ? "multicast" : tp && olt_num(tp, 2) == 6 ? "broadcast" : "unicast";
		if (p->bridge != M.lan_bridge && bridge_absent_uni(p->bridge, &u)) {
			/* W995 (G3): a service of a UNI the module lacks (an ALCL OLT's UNI-1 bridge on a VEIP layout): not
			 * delivered, and not a fault of this line — the page and the assistant set it apart */
			if (s->mc)
				mc_describe(s, p);   /* its subscriber and profile as for any multicast port; the verdict is this */
			s->absent_uni = true;
			s->delivered = "no";
			snprintf(s->why, sizeof s->why, "it serves %s 0x%04x, which this module does not have",
				 u->tp == 11 ? "VEIP" : "UNI", (unsigned)u->ptr);
			continue;
		}
		if (s->mc) {
			mc_describe(s, p);
			continue;
		}
		if (p->bridge == M.lan_bridge && M.has_lan) {
			if (pv == PV_78) {
				bcand = svc_vids_78(s, p, t78, strcmp(s->role, "broadcast") != 0);
			} else if (open) {
				bcand = svc_vids_open(s, p, strcmp(s->role, "broadcast") != 0);
			} else if (!strcmp(s->role, "broadcast")) {
				bcand = svc_vids_broadcast(s, p);
				bcand += svc_vids_default(s, p, false);
			} else {
				svc_vids_unicast(s, p);
				rows_n = s->nus;
				dflt = svc_vids_default(s, p, true) > 0;
			}
		}
		/* delivered: structural */
		if (p->bridge != M.lan_bridge || !M.has_lan) {
			s->delivered = "no";
			snprintf(s->why, sizeof s->why, "its bridge 0x%04x holds no port at the router point", (unsigned)p->bridge);
		} else if (!s->ngem) {
			s->delivered = "no";
			snprintf(s->why, sizeof s->why, "no GEM port behind its TP");
		} else if (pv == PV_78) {
			bool bc = !strcmp(s->role, "broadcast");
			s->delivered = bcand ? "yes" : "no";
			why_78(s->why, sizeof s->why, t78, bc, !bcand);
			if (bcand && !bc)
				dup_check(s, p, true);
		} else if (open && !bcand) {
			s->delivered = "no";
			snprintf(s->why, sizeof s->why, "%sno VLAN operation at the router point, and no VLAN passes both its filter "
				 "and the router's bridge port's", strcmp(s->role, "broadcast") ? "" : "downstream only (a broadcast GEM "
				 "port); ");
		} else if (open && !strcmp(s->role, "broadcast")) {
			s->delivered = "yes";
			snprintf(s->why, sizeof s->why, "downstream only (a broadcast GEM port); no VLAN operation at the router "
				 "point: frames pass unchanged");
		} else if (!strcmp(s->role, "broadcast")) {
			if (!bcand) {
				s->delivered = "unknown";
				snprintf(s->why, sizeof s->why, "downstream only (a broadcast GEM port); no VLAN row of the router "
					 "point's ext-VLAN to judge it by");
			} else if (s->nds) {
				s->delivered = "yes";
				snprintf(s->why, sizeof s->why, "downstream only (a broadcast GEM port): its filter admits the router "
					 "point's VLANs listed");
			} else {
				s->delivered = "no";
				snprintf(s->why, sizeof s->why, "downstream only (a broadcast GEM port): its filter admits none of the "
					 "router point's VLANs");
			}
		} else if (!s->nus && pv == PV_OTHER && held) {
			s->delivered = "unknown";
			snprintf(s->why, sizeof s->why, "the router point's VLAN operation slot is held by ME %u 0x%04x, which the map "
				 "cannot read", (unsigned)(held >> 16), (unsigned)(held & 0xffffu));
		} else if (!s->nus) {
			s->delivered = "unknown";
			snprintf(s->why, sizeof s->why, "no row of the router point's ext-VLAN reaches it");
		} else {
			s->delivered = "yes";
			snprintf(s->why, sizeof s->why, "%s", s->rules & (1u << 5) ? "R6: the router point's row names this port" :
				 open ? "no VLAN operation at the router point: frames pass unchanged both ways" :
				 dflt && !rows_n ? "the router point's default rule passes tagged frames unchanged" :
				 "reachable from the router point both ways");
			dup_check(s, p, open);
		}
	}
	/* W995 (G1): a multicast GEM IW TP (ME 281) that no bridge port names — its own service, mc:0x<281 inst> */
	for (struct me *mg = olt_next(M.mib, 281, NULL); mg; mg = olt_next(M.mib, 281, mg)) {
		struct omcid_pl_svc *s;
		struct me *ctp;
		bool named = false;
		for (u32 i = 0; i < M.nport && !named; i++)
			named = M.port[i].tp == 6 && M.port[i].ptr == mg->instance;
		if (named)
			continue;
		if (g_map.nsvc >= OMCID_PL_SVC_MAX)
			break;
		s = &g_map.svc[g_map.nsvc++];
		memset(s, 0, sizeof *s);
		s->unbridged = true;
		s->tp_cls = 281;
		s->tp_inst = mg->instance;
		s->mc = true;
		s->role = "multicast";
		if ((ctp = olt_find(M.mib, 268, (u16)olt_num(mg, 1))) != NULL)
			gem_add(ctp, -1, false, s->gem, &s->ngem, OMCID_PL_GEMS);
		mc_describe(s, NULL);
	}
}

/* W995 (G8): a placed management VLAN is DELIVERED only when an ANI port of the router point's bridge (the OLT's, a mapper or
 * a unicast GEM IW TP) passes the VID: the IP host port sits in that bridge, and the OLT reaches it only through such a port */
static bool mgmt_carried(u16 vid)
{
	for (u32 i = 0; i < M.nport; i++) {
		const struct pl_port *q = &M.port[i];
		struct me *gi;
		if (q->bridge != M.lan_bridge || (q->tp != 3 && q->tp != 5) || omcid_overlay_is_local(47, q->me))
			continue;
		gi = q->tp == 5 ? olt_find(M.mib, 266, q->ptr) : NULL;
		if (gi && olt_num(gi, 2) == 6)
			continue;   /* a downstream broadcast GEM: never upstream */
		if (port_takes(q->me, vid))
			return true;
	}
	return false;
}

/* ---- W1010: where each local setting stands (after the realisation: what the handlers hold, not what was decided) ---- */
/* is `row` in force on ME 171 inst (the row of its filter there is this one: the overlay's, or the OLT's own equal row) */
static bool row_in_force(u16 inst, const u8 *row)
{
	struct omcid_ev_rowinfo ri;
	return omcid_ev_row_find(inst, row, &ri) && !memcmp(ri.data, row, 16);
}

/* the management VLAN's IP-host port, its ext-VLAN and its row are in force (a refused write leaves it half-made: not placed) */
static bool mgmt_in_force(u16 vid)
{
	struct omcid_vid_map m;
	u8 row[16];
	if (!M.mgmt_port || !mib_me_find(M.mib, 47, M.mgmt_port) || !omcid_overlay_is_local(47, M.mgmt_port))
		return false;
	memset(&m, 0, sizeof m);
	m.to_vid = vid;
	return omcid_place_row_untag(&m, row) && row_in_force(M.mgmt_ev, row);
}

static const char *vid_words(s32 v, char *b, u32 n)
{
	if (v == OMCID_PL_VID_UNTAGGED)
		snprintf(b, n, "untagged frames");
	else
		snprintf(b, n, "VLAN %d", (int)v);
	return b;
}

/* does a service of the OLT carry what the router point sends it (`ov`: a VID, or untagged) upstream? The structural test
 * mgmt_carried makes for the management VLAN (W995 G8), for P's own traffic: P's bridge port admits it (its ME 84 sees the
 * treated frame: tagging sits farther from the bridge, G.988 9.3.12) and a unicast service of P's bridge with a GEM port
 * passes it. 1 yes · 0 no · 2 unknown (only a port behind its own per-GEM translation takes it, or the map holds fewer
 * services than the MIB) — the why into st */
static void judge_carried(struct omcid_pl_local *st, s32 ov, u16 p171)
{
	char w[24];
	u16 behind = 0;
	(void)vid_words(ov, w, sizeof w);
	if (!M.has_lan) {
		st->carried = 0;
		snprintf(st->why, sizeof st->why, "in force on ME 171 0x%04x, but the router's port is on no bridge: nothing reaches "
			 "the OLT", (unsigned)p171);
		return;
	}
	if (!port_takes_v(M.lan_me, ov)) {
		st->carried = 0;
		snprintf(st->why, sizeof st->why, "in force, but the VLAN filter of the router's bridge port 0x%04x does not admit %s",
			 (unsigned)M.lan_me, w);
		return;
	}
	for (u32 i = 0; i < g_map.nsvc; i++) {
		const struct omcid_pl_svc *s = &g_map.svc[i];
		if (s->mc || s->unbridged || s->absent_uni || strcmp(s->role, "unicast") || s->bridge != M.lan_bridge || !s->ngem ||
		    !port_takes_v(s->me47, ov))
			continue;
		if (r6_bound(s->me47)) {
			if (!behind)
				behind = s->me47;
			continue;
		}
		st->carried = 1;
		snprintf(st->why, sizeof st->why, "in force; service bp:0x%04x carries %s to the OLT", (unsigned)s->me47, w);
		return;
	}
	if (behind) {
		st->carried = 2;
		snprintf(st->why, sizeof st->why, "in force; only bridge port 0x%04x takes %s, and its own per-GEM VLAN rule decides "
			 "whether they pass", (unsigned)behind, w);
	} else if (g_map.nsvc >= OMCID_PL_SVC_MAX) {
		st->carried = 2;
		snprintf(st->why, sizeof st->why, "in force; no service the map lists carries %s, and the OLT set up more services "
			 "than the map holds", w);
	} else {
		st->carried = 0;
		snprintf(st->why, sizeof st->why, "in force, but no service of the OLT carries %s: no port towards the OLT in the "
			 "router's bridge 0x%04x admits it", w, (unsigned)M.lan_bridge);
	}
}

/* the OLT side of a mapping: the VID it sends (OMCID_PL_VID_UNTAGGED for "u") */
static s32 olt_side(const struct omcid_vid_map *m)
{
	return m->to_pcp == 15 ? OMCID_PL_VID_UNTAGGED : (s32)m->to_vid;
}

static void local_judge(const struct omcid_intent *in)
{
	u8 row[16];
	if (in->has_untag) {
		g_map.untag_placed = M.has_p171 && omcid_place_row_untag(&in->untag, row) && row_in_force(M.p171, row);
		if (g_map.untag_placed)
			judge_carried(&g_map.untag_st, olt_side(&in->untag), M.p171);
		else if (!g_map.untag_st.why[0])
			snprintf(g_map.untag_st.why, sizeof g_map.untag_st.why, "not in force: the module could not write the rule on "
				 "the router port's VLAN handling (ME 171 0x%04x)", (unsigned)M.p171);
	}
	for (u32 i = 0; i < in->n_tr && i < OMCID_INTENT_TR_MAX; i++) {
		struct omcid_pl_local *st = &g_map.tr_st[i];
		bool on = M.has_p171 && omcid_place_row_tvlan(&in->tr[i], row) && row_in_force(M.p171, row);
		if (on)
			g_map.tr_placed |= (u16)(1u << i);
		else
			g_map.tr_placed &= (u16)~(1u << i);
		if (on) {
			judge_carried(st, olt_side(&in->tr[i]), M.p171);
			continue;
		}
		if (st->why[0])
			continue;   /* refused with the others (intent_why) */
		/* a later pair with the same router VLAN and priority (the same filter) replaces this one's row */
		for (u32 j = in->n_tr; j-- > i + 1;) {
			u8 rj[16];
			if (j < OMCID_INTENT_TR_MAX && omcid_place_row_tvlan(&in->tr[j], rj) && !memcmp(rj, row, 8)) {
				snprintf(st->why, sizeof st->why, "not in force: pair %u has the same router VLAN and priority, and the later "
					 "pair is the one used", (unsigned)(j + 1));
				break;
			}
		}
		if (!st->why[0])
			snprintf(st->why, sizeof st->why, "not in force: the module could not write the rule on the router port's VLAN "
				 "handling (ME 171 0x%04x)", (unsigned)M.p171);
	}
	if (in->mgmt_vid) {
		if (!g_map.mgmt_placed) {
			if (!g_map.mgmt_st.why[0])
				mgmt_why("not in force: the module could not create its management port");
		} else if (g_map.mgmt_delivered > 0) {
			mgmt_why("in force; a port towards the OLT in the router's bridge 0x%04x admits VLAN %u", (unsigned)M.lan_bridge,
				 (unsigned)in->mgmt_vid);
		} else {
			mgmt_why("in force, but no service of the OLT carries VLAN %u: no port towards the OLT in the router's bridge "
				 "0x%04x admits it", (unsigned)in->mgmt_vid, (unsigned)M.lan_bridge);
		}
	}
}

/* ---- R1 / #665 ---- */
static bool p_of(struct mib *mib, u16 *cls, u16 *inst)
{
	struct me *me;
	if ((me = olt_next(mib, 329, NULL)) != NULL)
		*cls = 329;
	else if ((me = olt_next(mib, 11, NULL)) != NULL)
		*cls = 11;
	else
		return false;
	*inst = me->instance;
	return true;
}

bool omcid_place_lan_owner(struct omci_ctx *ctx, u16 bp_inst)
{
	struct mib *mib = ctx ? ctx->mib : NULL;
	struct me *bp;
	u16 pc, pi;
	u8 tp;
	if (!mib || !p_of(mib, &pc, &pi) || !(bp = mib_me_find(mib, 47, bp_inst)))
		return true;
	tp = bp->data[3];   /* the EFFECTIVE TP (an R2 override included): what the handler realises */
	return get_be16(bp->data + 4) == pi && ((pc == 329 && tp == 11) || (pc == 11 && tp == 1));
}

bool omcid_place_veip_fallback(struct mib *mib, u16 self, u16 ptr, u16 *veip)
{
	struct me *v, *e;
	u32 n = 0;
	u16 only = 0;
	if (!mib)
		return false;
	for (v = mib_me_next(mib, 329, NULL); v; v = mib_me_next(mib, 329, v)) {
		only = v->instance;
		n++;
	}
	if (n != 1 || ptr == only)
		return false;
	for (e = mib_me_next(mib, 171, NULL); e; e = mib_me_next(mib, 171, e))
		if (e->instance != self && e->data[0] == 10 && get_be16(e->data + 24) == only)
			return false;   /* bound by its own pointer: that one is P's (TASKS #665 design (1)) */
	*veip = only;
	return true;
}

/* ---- the compile ---- */
int omcid_place_compile(struct omci_ctx *ctx, const struct omcid_intent *in, u32 now_ms)
{
	static const struct omcid_intent none;
	struct mib *mib = ctx ? ctx->mib : NULL;
	int rc;
	if (!mib)
		return -1;
	if (!in)
		in = &none;
	omcid_place_reset();
	g_map.intent = *in;
	g_want.n = 0;
	(void)omcid_bridge_pmapper_resolve(ctx, mib);
	model_read(mib);
	M.ctx = ctx;
	/* nothing to place before the OLT made a bridge: the overlay is empty then (what was in force is undone) */
	if (M.has_p && olt_next(mib, 45, NULL)) {
		place_lan();
		place_ext_vlan();
		rows_read();
		place_intent_rows(in);
		place_mgmt(in);
		place_r6();
		note_r5();
	} else if (in->has_untag || in->n_tr || in->mgmt_vid) {
		conflict(7, "%s: the local intent waits for the OLT's bridge", M.has_p ? "no MAC bridge yet" :
			 "no router point (no PPTP UNI or VEIP in the MIB)");
		intent_why(in, "%s", M.has_p ? "waiting: the OLT has set up no bridge yet" :
			   "not in force: the MIB file in use has no Ethernet UNI or VEIP for the router");
		mgmt_why("%s", M.has_p ? "waiting: the OLT has set up no bridge yet" :
			 "not in force: the MIB file in use has no Ethernet UNI or VEIP for the router");
	}
	rc = omcid_overlay_apply(ctx, mib, &g_want);
	if (rc < 0) {
		struct omcid_ov_refusal rf;
		if (omcid_overlay_refusal(&rf))
			conflict(0, "the overlay's %s of ME %u 0x%04x%s was refused (%d): the entries in force are listed in overlay[]",
				 rf.op == OMCID_OV_LOCAL ? "create" : rf.op == OMCID_OV_ROW ? "row" : "attribute", (unsigned)rf.cls,
				 (unsigned)rf.inst, rf.op == OMCID_OV_ATTR ? " (an attribute)" : "", rf.rc);
		else
			conflict(0, "a write of the overlay was refused: the entries in force are listed in overlay[]");
	}
	g_map.compiled = true;
	g_map.mib_gen = mib->gen;
	g_map.compiled_ms = now_ms;
	g_map.has_p = M.has_p;
	g_map.p_cls = M.p_cls;
	g_map.p_inst = M.p_inst;
	g_map.has_lan = M.has_lan;
	g_map.lan_bridge = M.lan_bridge;
	g_map.lan_port = M.lan_me;
	g_map.lan_rule = M.lan_rule;
	services();
	tconts_outside();
	/* W995 (G8): placed -> carried or not; not placed -> null (conflicts[] says why) */
	g_map.mgmt_placed = g_map.mgmt_placed && mgmt_in_force(in->mgmt_vid);
	g_map.mgmt_delivered = g_map.mgmt_placed ? (mgmt_carried(in->mgmt_vid) ? 1 : 0) : -1;
	local_judge(in);
	return rc < 0 ? rc : (int)omcid_overlay_count();
}
