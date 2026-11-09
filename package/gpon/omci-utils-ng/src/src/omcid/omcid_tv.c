/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_tv.c — the TV / multicast overview (omcid_tv.h; W1150, design W1149 §1). PURE tier: the document, its tick and its
 * counter reads (through ctx->dev_issue like every omci_api call). It READS: the Service Map (omcid_svc.h / omcid_place.h:
 * which services are multicast, their GEM ports, VLAN steps, delivery), the MIB and the multicast handlers' tables
 * (omcid_mcast.h: ME 281 / 309 / 65531 / 310), the multicast core (omcid_mcc.h: the joined groups, its frame counts) and two
 * read-only driver totals (omcid_pm.h). Nothing here changes what omcid does or answers.
 *
 * DATA vs INFERENCE (the field layouts): every ME data offset is omcid_mcast.h's (stock2's attribute descriptors); the ACL row
 * fields are the MCC's own reads of them (omcid_mcc.c omci_policy_wlist / match_309_v4 / match_309_v6 / match_65531_v4: 309
 * part 0 GEM @2, VID @4, source @6, range @10 / @14, imputed bandwidth @18, the IPv6 MSBs in parts 1 / 2 @2; 65531 VID @4,
 * imputed bandwidth @6, range @32 / @62 — its source is never read by the core and is not shown); the code names are G.988
 * 9.3.27 / 9.3.28's (INFERENCE: the words a reader needs, not omcid's behaviour, which omcid_place.c states).
 */
#include "omcid_tv.h"
#include "omcid.h"
#include "omcid_place.h"
#include "omcid_mcast.h"
#include "omcid_mcc.h"
#include "omcid_pm.h"
#include "omcid_uni.h"     /* omcid_v6_fmt */
#include "omcid_oltreq.h"  /* omcid_oltreq_mono */
#include "omcid_rbjson.h"
#include "../common/omng_status.h"
#include "sysglue/omcid_rb.h"
#include <stdio.h>
#include <string.h>
#if defined(__mips__)
#include "slog/slog.h"
#include <syslog.h>
#include <unistd.h>
#endif

/* per multicast service: the measured counters (two reads make a rate) */
struct tv_ctr {
	bool used, ok, has_prev;
	u16 key;                      /* the service's ME 47 (an `mc:` service: its ME 281 | 0x8000 0000 is not needed — tp_inst) */
	bool unbridged;
	u64 frames, bytes;            /* the GEM ports' received totals, summed */
	u64 pframes, pbytes;          /* ... at the read before */
	u32 ms, pms;
	u32 read_s;
};
static struct {
	struct omci_ctx *ctx;
	const char *doc;
	u32 pid;
	u32 now_ms;
	bool map_compiled;
	u32 map_gen, map_ms;
	u32 mcc_chg;
	bool dirty, wrote;
	u32 last_write_ms;
	bool read_once;
	u32 last_read_ms;
	bool watched;
	u32 watch_ms;
	struct tv_ctr ctr[OMCID_TV_SVC_MAX];
	bool lan_ok, lan_prev;
	u32 lan;
	u64 lan_mc, lan_pmc;
	u32 lan_ms, lan_pms;
	u32 updated_s;
} T = { .doc = OMCID_TV_DOC };

void omcid_tv_set_pid(u32 pid) { T.pid = pid; }
void omcid_tv_doc_at(const char *path) { T.doc = path; }

void omcid_tv_init(struct omci_ctx *ctx)
{
	const char *doc = T.doc;
	u32 pid = T.pid;
	memset(&T, 0, sizeof T);
	T.ctx = ctx;
	T.doc = doc;
	T.pid = pid;
	T.dirty = true;
}

/* ------------------------------------------------------------------------------------------------ helpers == */
static bool tv_svc(const struct omcid_pl_svc *s) { return s->mc && !s->video; }

static void ip_json(const struct omcid_rb_ops *rb, const char *name, const u8 a[16], bool v6)
{
	char b[48];
	if (v6)
		omcid_v6_fmt(b, sizeof b, a);
	else
		snprintf(b, sizeof b, "%u.%u.%u.%u", a[0], a[1], a[2], a[3]);
	rb->str(rb->u, name, b);
}

/* a 4-byte IPv4 address (wire order) */
static void ip4_json(const struct omcid_rb_ops *rb, const char *name, const u8 *p)
{
	u8 a[16] = { 0 };
	memcpy(a, p, 4);
	ip_json(rb, name, a, false);
}

static bool zero(const u8 *p, u32 n)
{
	for (u32 i = 0; i < n; i++)
		if (p[i])
			return false;
	return true;
}

/* ---------------------------------------------------------------------------------------- the OLT's set-up == */
/* G.988 9.3.27 attribute 2 (IGMP function), 5 (upstream IGMP tag control), 16 byte 0 (downstream IGMP and multicast TCI
 * control) — the codes a page words */
static const char *const FN[3] = { "snooping", "snooping_proxy", "proxy" };
static const char *const US_ACT[4] = { "as_sent", "add_tag", "replace_tag", "replace_vid" };
static const char *const DS_ACT[8] = { "as_sent", "strip_tag", "add_tag", "replace_tag", "replace_vid", "add_tag_uni_vid",
				       "replace_tag_uni_vid", "replace_vid_uni_vid" };

static void code_json(const struct omcid_rb_ops *rb, const char *name, const char *const *t, u32 n, u32 v)
{
	char b[16];
	if (v < n) {
		rb->str(rb->u, name, t[v]);
		return;
	}
	snprintf(b, sizeof b, "code %u", (unsigned)v);
	rb->str(rb->u, name, b);
}

static void tci_json(const struct omcid_rb_ops *rb, u16 tci, bool has)
{
	rb->u32(rb->u, "tci", tci);
	if (has) {
		rb->u32(rb->u, "vid", tci & 0x0fffu);
		rb->u32(rb->u, "pcp", (u32)(tci >> 13));
	} else {
		rb->null(rb->u, "vid");
		rb->null(rb->u, "pcp");
	}
}

static void profile_json(const struct omcid_rb_ops *rb, const struct omcid_pl_svc *s, struct me *prof)
{
	const struct omcid_pl_igmp *g = &s->igmp;
	const u8 *d;
	bool ext;
	u8 v, uc, dc;
	char pr[8];
	if (!prof) {
		rb->null(rb->u, "profile");
		return;
	}
	d = prof->data;
	ext = prof->class_id != 309;
	v = d[MOP_D_VERSION];
	rb->table_open(rb->u, "profile");
	rb->u32(rb->u, "class", prof->class_id);
	rb->u32(rb->u, "inst", prof->instance);
	rb->u32(rb->u, "version", v);
	if (v == 16 || v == 17)
		snprintf(pr, sizeof pr, "MLDv%u", (unsigned)(v - 15u));
	else if (v >= 1 && v <= 3)
		snprintf(pr, sizeof pr, "IGMPv%u", (unsigned)v);
	else
		pr[0] = 0;
	omcid_rb_kstr(rb, "protocol", pr);
	code_json(rb, "function", FN, 3, d[MOP_D_FUNCTION]);
	rb->boolean(rb->u, "immediate_leave", d[MOP_D_IMMLEAVE] != 0);
	rb->u32(rb->u, "robustness", d[ext ? EMOP_D_ROBUST : MOP_D_ROBUST]);
	if (ext) {
		const u8 *q = d + EMOP_D_QUERIER;
		if (zero(q, 16))
			rb->null(rb->u, "querier");
		else if (zero(q, 12))
			ip4_json(rb, "querier", q + 12);
		else
			ip_json(rb, "querier", q, true);
	} else if (zero(d + MOP_D_QUERIER, 4)) {
		rb->null(rb->u, "querier");
	} else {
		ip4_json(rb, "querier", d + MOP_D_QUERIER);
	}
	rb->u32(rb->u, "query_interval_s", get_be32(d + (ext ? EMOP_D_QI : MOP_D_QI)));
	rb->u32(rb->u, "max_response_ds", get_be32(d + (ext ? EMOP_D_QMRT : MOP_D_QMRT)));
	rb->u32(rb->u, "last_member_ds", get_be32(d + (ext ? EMOP_D_LMQI : MOP_D_LMQI)));
	rb->str(rb->u, "unauth_join", d[ext ? EMOP_D_UNAUTH : MOP_D_UNAUTH] ? "forward" : "drop");
	uc = d[MOP_D_US_CTRL];
	rb->table_open(rb->u, "up");
	rb->u32(rb->u, "ctrl", uc);
	code_json(rb, "action", US_ACT, 4, uc);
	tci_json(rb, (u16)get_be16(d + MOP_D_US_TCI), uc >= 1 && uc <= 3);
	if (get_be32(d + MOP_D_US_RATE))
		rb->u32(rb->u, "rate_pps", get_be32(d + MOP_D_US_RATE));
	else
		rb->null(rb->u, "rate_pps");   /* (0: no limit — G.988 9.3.27 attribute 6) */
	rb->table_close(rb->u);
	{
		const u8 *t = d + (ext ? EMOP_D_DS_TCI : MOP_D_DS_TCI);
		dc = t[0];
		rb->table_open(rb->u, "down");
		rb->u32(rb->u, "ctrl", dc);
		code_json(rb, "action", DS_ACT, 8, dc);
		/* what omcid realises (omcid_place.c G1b: 5-7 take the profile's TCI as 2-4; a ZTE ME 65282 sets the tags itself) */
		if (g->zte)
			rb->str(rb->u, "realised", "zte_65282");
		else if (dc >= 5 && dc <= 7)
			rb->str(rb->u, "realised", DS_ACT[dc - 3u]);
		else
			rb->null(rb->u, "realised");
		tci_json(rb, (u16)get_be16(t + 1), dc >= 2);
		rb->table_close(rb->u);
	}
	rb->table_close(rb->u);
}

/* one ACL row (309 node / 65531 node) -> a member of `acl` */
static void acl309_json(const struct omcid_rb_ops *rb, const struct omci_mop_node *n, bool sacl)
{
	const u8 *p0 = n->part[0];
	u8 a[16];
	bool v6 = false;
	if (n->have[1] && n->have[2]) {   /* an IPv6 row unless both MSB parts hold an IPv4-mapped prefix (match_309_v4's test) */
		for (u32 k = 1; k < 3; k++) {
			const u8 *q = n->part[k];
			if (!zero(q + 2, 10) || !((q[12] == 0 && q[13] == 0) || (q[12] == 0xff && q[13] == 0xff)))
				v6 = true;
		}
	}
	rb->table_open(rb->u, NULL);
	rb->str(rb->u, "list", sacl ? "static" : "dynamic");
	rb->u32(rb->u, "gem", get_be16(p0 + 2));
	rb->u32(rb->u, "vid", get_be16(p0 + 4) & 0x0fffu);
	if (v6) {
		memcpy(a, n->part[1] + 2, 12);
		memcpy(a + 12, p0 + 6, 4);
		if (zero(a, 16))
			rb->null(rb->u, "source");
		else
			ip_json(rb, "source", a, true);
		memcpy(a, n->part[2] + 2, 12);
		memcpy(a + 12, p0 + 10, 4);
		ip_json(rb, "first", a, true);
		memcpy(a + 12, p0 + 14, 4);
		ip_json(rb, "last", a, true);
	} else {
		if (zero(p0 + 6, 4))
			rb->null(rb->u, "source");   /* (0.0.0.0: any source) */
		else
			ip4_json(rb, "source", p0 + 6);
		ip4_json(rb, "first", p0 + 10);
		ip4_json(rb, "last", p0 + 14);
	}
	rb->u32(rb->u, "imputed_bw", get_be32(p0 + 18));
	rb->table_close(rb->u);
}

static void acl65531_json(const struct omcid_rb_ops *rb, const struct omci_emop_node *n, bool sacl)
{
	const u8 *b = (const u8 *)(const void *)n;   /* the node's 120 bytes (4 x 30, contiguous) */
	bool v4 = zero(b + 32, 12) && zero(b + 62, 12);
	rb->table_open(rb->u, NULL);
	rb->str(rb->u, "list", sacl ? "static" : "dynamic");
	rb->null(rb->u, "gem");
	rb->u32(rb->u, "vid", get_be16(b + 4) & 0x0fffu);
	rb->null(rb->u, "source");
	if (v4) {
		ip4_json(rb, "first", b + 44);
		ip4_json(rb, "last", b + 74);
	} else {
		ip_json(rb, "first", b + 32, true);
		ip_json(rb, "last", b + 62, true);
	}
	rb->u32(rb->u, "imputed_bw", get_be32(b + 6));
	rb->table_close(rb->u);
}

static void acl_json(const struct omcid_rb_ops *rb, struct me *prof)
{
	u32 total = 0, shown = 0;
	rb->array_open(rb->u, "acl");
	if (prof && prof->class_id == 309) {
		const struct omci_mop_inst *in = omci_mcast_mop(prof->instance);
		for (u32 l = 0; in && l < 2; l++) {
			const struct omci_mop_node *nodes = l ? in->s : in->d;
			u32 nn = l ? in->ns : in->nd;
			for (u32 i = 0; i < nn; i++) {
				if (!nodes[i].have[0])
					continue;   /* (a node without its part 0 holds no range: the core matches nothing on it) */
				total++;
				if (shown < OMCID_TV_ACL_MAX) {
					acl309_json(rb, &nodes[i], l == 1);
					shown++;
				}
			}
		}
	} else if (prof) {
		const struct omci_emop_inst *in = omci_mcast_emop(prof->instance);
		for (u32 l = 0; in && l < 2; l++) {
			const struct omci_emop_node *nodes = l ? in->s : in->d;
			u32 nn = l ? in->ns : in->nd;
			for (u32 i = 0; i < nn; i++) {
				total++;
				if (shown < OMCID_TV_ACL_MAX) {
					acl65531_json(rb, &nodes[i], l == 1);
					shown++;
				}
			}
		}
	}
	rb->array_close(rb->u);
	rb->u32(rb->u, "acl_total", total);
}

/* ME 281 attributes 9 / 10: the address ranges the multicast GEM IW TP carries */
static void ranges_json(const struct omcid_rb_ops *rb, const struct omcid_pl_svc *s)
{
	const struct omci_mgi_inst *in = s->tp_cls == 281 ? omci_mcast_mgi(s->tp_inst) : NULL;
	u32 total = in ? in->n4 + in->n6 : 0, shown = 0;
	rb->array_open(rb->u, "ranges");
	for (u32 i = 0; in && i < in->n4 && shown < OMCID_TV_RANGE_MAX; i++, shown++) {
		const u8 *r = in->v4[i];
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "gem", get_be16(r));
		ip4_json(rb, "first", r + 4);
		ip4_json(rb, "last", r + 8);
		rb->table_close(rb->u);
	}
	for (u32 i = 0; in && i < in->n6 && shown < OMCID_TV_RANGE_MAX; i++, shown++) {
		const u8 *r = in->v6[i];
		u8 a[16];
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "gem", get_be16(r));
		memcpy(a, r + 12, 12);
		memcpy(a + 12, r + 4, 4);
		ip_json(rb, "first", a, true);
		memcpy(a + 12, r + 8, 4);
		ip_json(rb, "last", a, true);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->u32(rb->u, "ranges_total", total);
}

/* ME 310 (G.988 9.3.28): the limits and the service packages (0 = no limit) */
static void sub_json(const struct omcid_rb_ops *rb, const struct omcid_pl_svc *s, struct mib *mib)
{
	struct me *sub = s->igmp.has_sub && mib ? mib_me_find(mib, 310, s->igmp.sub) : NULL;
	const struct omci_msc_inst *mi = sub ? omci_mcast_msc(sub->instance) : NULL;
	const u8 *d;
	if (!sub) {
		rb->null(rb->u, "subscriber");
		return;
	}
	d = sub->data;
	rb->table_open(rb->u, "subscriber");
	rb->u32(rb->u, "inst", sub->instance);
	if (get_be16(d + MSC_D_MAXGRP))
		rb->u32(rb->u, "max_groups", get_be16(d + MSC_D_MAXGRP));
	else
		rb->null(rb->u, "max_groups");
	if (get_be32(d + MSC_D_MAXBW))
		rb->u32(rb->u, "max_bw", get_be32(d + MSC_D_MAXBW));
	else
		rb->null(rb->u, "max_bw");
	rb->boolean(rb->u, "enforce", d[MSC_D_BWENF] != 0);
	if (mi && mi->lan >= 0)
		rb->u32(rb->u, "lan", (u32)mi->lan);
	else
		rb->null(rb->u, "lan");
	rb->array_open(rb->u, "packages");
	for (u32 i = 0; mi && i < mi->n && i < OMCID_TV_PKG_MAX; i++) {
		const u8 *r = mi->pkg[i];
		u16 vid = (u16)get_be16(r + 2);
		rb->table_open(rb->u, NULL);
		if (vid == 4096)
			rb->str(rb->u, "vid", "untagged");
		else if (vid == 4097)
			rb->str(rb->u, "vid", "any");
		else
			rb->u32(rb->u, "vid", vid & 0x0fffu);
		if (get_be16(r + 4))
			rb->u32(rb->u, "max_groups", get_be16(r + 4));
		else
			rb->null(rb->u, "max_groups");
		if (get_be32(r + 6))
			rb->u32(rb->u, "max_bw", get_be32(r + 6));
		else
			rb->null(rb->u, "max_bw");
		rb->u32(rb->u, "profile", get_be16(r + 10));
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->u32(rb->u, "packages_total", mi ? mi->n : 0);
	rb->table_close(rb->u);
}

/* ME 311's three counts as the multicast core keeps them (what the OLT reads) — the module's, not the OLT's */
static void monitor_json(const struct omcid_rb_ops *rb, const struct omcid_pl_svc *s, struct mib *mib)
{
	u32 v[3];
	if (!s->igmp.has_sub || !mib || !mib_me_find(mib, 311, s->igmp.sub) || !T.ctx) {
		rb->null(rb->u, "monitor");
		return;
	}
	for (u8 k = 0; k < 3; k++)
		if (omci_mcc_port_monitor_data_get(T.ctx, s->igmp.sub, k, &v[k]) != 0) {
			rb->null(rb->u, "monitor");
			return;
		}
	rb->table_open(rb->u, "monitor");
	rb->str(rb->u, "source", "module");
	rb->u32(rb->u, "inst", s->igmp.sub);
	rb->u32(rb->u, "cur_bw", v[0]);
	rb->u32(rb->u, "joins", v[1]);
	rb->u32(rb->u, "bw_exceeded", v[2]);
	rb->table_close(rb->u);
}

/* --------------------------------------------------------------------------------------- the measurements == */
static u16 svc_key(const struct omcid_pl_svc *s) { return s->unbridged ? s->tp_inst : s->me47; }

static struct tv_ctr *ctr_find(const struct omcid_pl_svc *s, bool make)
{
	for (u32 i = 0; i < OMCID_TV_SVC_MAX; i++)
		if (T.ctr[i].used && T.ctr[i].key == svc_key(s) && T.ctr[i].unbridged == s->unbridged)
			return &T.ctr[i];
	for (u32 i = 0; make && i < OMCID_TV_SVC_MAX; i++)
		if (!T.ctr[i].used) {
			memset(&T.ctr[i], 0, sizeof T.ctr[i]);
			T.ctr[i].used = true;
			T.ctr[i].key = svc_key(s);
			T.ctr[i].unbridged = s->unbridged;
			return &T.ctr[i];
		}
	return NULL;
}

/* a rate from two reads (null without two, or across a counter that went down): units per second x mul / div */
static void rate_json(const struct omcid_rb_ops *rb, const char *name, bool ok, u64 cur, u64 prev, u32 ms, u32 pms, u64 mul)
{
	u32 dt = ms - pms;
	if (!ok || dt == 0 || cur < prev) {
		rb->null(rb->u, name);
		return;
	}
	omcid_rb_unum(rb, name, (cur - prev) * mul / dt);
}

static void traffic_json(const struct omcid_rb_ops *rb, const struct omcid_pl_svc *s)
{
	const struct tv_ctr *c = ctr_find(s, false);
	rb->table_open(rb->u, "traffic");
	rb->str(rb->u, "source", "measured");
	/* (the bridge-port evidence — arrived / forwarded / seen — is the Service Map's services[].traffic: ONE place) */
	if (c && c->ok) {
		rb->u64(rb->u, "gem_rx_packets", c->frames);
		rb->u64(rb->u, "gem_rx_bytes", c->bytes);
	} else {
		rb->null(rb->u, "gem_rx_packets");
		rb->null(rb->u, "gem_rx_bytes");
	}
	/* bytes / ms x 8 = kbit/s */
	rate_json(rb, "rx_kbps", c && c->ok && c->has_prev, c ? c->bytes : 0, c ? c->pbytes : 0, c ? c->ms : 0, c ? c->pms : 0, 8u);
	rate_json(rb, "rx_pps", c && c->ok && c->has_prev, c ? c->frames : 0, c ? c->pframes : 0, c ? c->ms : 0, c ? c->pms : 0,
		  1000u);
	if (T.lan_ok) {
		rb->u32(rb->u, "lan", T.lan);
		rb->u64(rb->u, "to_router_packets", T.lan_mc);
	} else {
		rb->null(rb->u, "lan");
		rb->null(rb->u, "to_router_packets");
	}
	rate_json(rb, "to_router_pps", T.lan_ok && T.lan_prev, T.lan_mc, T.lan_pmc, T.lan_ms, T.lan_pms, 1000u);
	if (c && c->ok && c->has_prev)
		rb->u32(rb->u, "window_s", (c->ms - c->pms + 500u) / 1000u);
	else
		rb->null(rb->u, "window_s");
	if (c && c->read_s)
		rb->u32(rb->u, "read_s", c->read_s);
	else
		rb->null(rb->u, "read_s");
	rb->table_close(rb->u);
}

/* every TV_READ_*: the GEM ports' totals per multicast service, and the router's LAN port's multicast frames */
static void ctr_read(struct omci_ctx *ctx, u32 now_ms)
{
	const struct omcid_pl_map *m = omcid_place_map();
	bool any = false;
	s32 lan = -1;
	for (u32 i = 0; i < OMCID_TV_SVC_MAX; i++) {   /* a service the map no longer has is forgotten */
		bool in = false;
		for (u32 k = 0; T.ctr[i].used && k < m->nsvc && !in; k++)
			in = tv_svc(&m->svc[k]) && svc_key(&m->svc[k]) == T.ctr[i].key && m->svc[k].unbridged == T.ctr[i].unbridged;
		if (T.ctr[i].used && !in)
			memset(&T.ctr[i], 0, sizeof T.ctr[i]);
	}
	for (u32 k = 0; k < m->nsvc; k++) {
		const struct omcid_pl_svc *s = &m->svc[k];
		struct tv_ctr *c;
		u64 f = 0, b = 0;
		bool ok = s->ngem > 0;
		if (!tv_svc(s))
			continue;
		any = true;
		if (lan < 0 && s->igmp.has_sub) {
			const struct omci_msc_inst *mi = omci_mcast_msc(s->igmp.sub);
			if (mi && mi->lan >= 0)
				lan = mi->lan;
		}
		if (!(c = ctr_find(s, true)))
			continue;   /* (more than OMCID_TV_SVC_MAX: the document shows only that many) */
		for (u8 g = 0; ok && g < s->ngem; g++) {
			u32 gpix = 0;
			u64 gf = 0, gb = 0;
			ok = omci_pm_gemctp_gpix(ctx, s->gem[g].ctp, &gpix) == 0 && omci_api_gem_rx_total_get(ctx, gpix, &gf, &gb) == 0;
			f += gf;
			b += gb;
		}
		if (ok) {
			c->has_prev = c->ok && f >= c->frames && b >= c->bytes;   /* (a total that went down: its port made again) */
			c->pframes = c->frames;
			c->pbytes = c->bytes;
			c->pms = c->ms;
			c->frames = f;
			c->bytes = b;
			c->ms = now_ms;
			c->read_s = omcid_oltreq_mono();
		} else {
			c->has_prev = false;
		}
		c->ok = ok;
	}
	if (any) {   /* the module's one LAN port unless the subscriber names another */
		u64 mc = 0;
		u32 l = lan >= 0 ? (u32)lan : 0u;
		bool ok = omci_api_lan_tx_mc_total_get(ctx, l, &mc) == 0;
		T.lan_prev = ok && T.lan_ok && T.lan == l && mc >= T.lan_mc;
		T.lan_pmc = T.lan_mc;
		T.lan_pms = T.lan_ms;
		if (ok) {
			T.lan_mc = mc;
			T.lan_ms = now_ms;
		}
		T.lan = l;
		T.lan_ok = ok;
	} else {
		T.lan_ok = T.lan_prev = false;
	}
}

/* ------------------------------------------------------------------------------------ the router's joins == */
static struct omci_mcc_group_info g_grp[OMCID_TV_CHAN_MAX];

static void watching_json(const struct omcid_rb_ops *rb)
{
	u32 n = omci_mcc_groups(g_grp, OMCID_TV_CHAN_MAX);
	rb->table_open(rb->u, "watching");
	rb->str(rb->u, "source", "router");
	rb->array_open(rb->u, "channels");
	for (u32 i = 0; i < n && i < OMCID_TV_CHAN_MAX; i++) {
		const struct omci_mcc_group_info *g = &g_grp[i];
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "port", g->port);
		if (g->svid)
			rb->u32(rb->u, "vid", g->svid);
		else
			rb->null(rb->u, "vid");
		ip_json(rb, "group", g->da, g->v6);
		rb->str(rb->u, "mode", g->exclude ? "exclude" : "include");
		rb->array_open(rb->u, "sources");
		for (u32 k = 0; k < g->nsrc && k < OMCI_MCC_INFO_SRC; k++)
			ip_json(rb, NULL, g->src[k], g->v6);
		rb->array_close(rb->u);
		rb->u32(rb->u, "sources_total", g->nsrc);
		rb->array_open(rb->u, "clients");
		for (u32 k = 0; k < g->nclt && k < OMCI_MCC_INFO_CLT; k++)
			ip_json(rb, NULL, g->clt[k], g->v6);
		rb->array_close(rb->u);
		rb->u32(rb->u, "clients_total", g->nclt);
		if (g->ibw)
			rb->u32(rb->u, "imputed_bw", g->ibw);
		else
			rb->null(rb->u, "imputed_bw");
		rb->u32(rb->u, "since_s", (u32)(g->joined_ms / 1000u));
		rb->u32(rb->u, "report_s", (u32)(g->report_ms / 1000u));
		if (g->age_armed)
			rb->u32(rb->u, "expires_s", (u32)(g->age_due_ms / 1000u));
		else
			rb->null(rb->u, "expires_s");
		rb->boolean(rb->u, "static", g->is_static);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->u32(rb->u, "total", n);
	rb->table_close(rb->u);
}

static void igmp_json(const struct omcid_rb_ops *rb)
{
	const struct omci_mcc_stats *st = omci_mcc_stats();
	rb->table_open(rb->u, "igmp");
	rb->str(rb->u, "source", "module");
	rb->u32(rb->u, "reports", st->reports);
	rb->u32(rb->u, "leaves", st->leaves);
	rb->u32(rb->u, "queries", st->queries);
	rb->u32(rb->u, "rate_dropped", st->rate_dropped);
	rb->u32(rb->u, "refused", st->refused);
	rb->u32(rb->u, "malformed", st->malformed);
	rb->u32(rb->u, "failed", st->failed);
	rb->table_close(rb->u);
}

/* ---------------------------------------------------------------------------------------------- the document == */
static void tv_json(const struct omcid_rb_ops *rb)
{
	const struct omcid_pl_map *m = omcid_place_map();
	struct mib *mib = T.ctx ? T.ctx->mib : NULL;
	u32 nmc = 0, shown = 0;
	char id[24], why[96];
	for (u32 i = 0; m->compiled && i < m->nsvc; i++)
		nmc += tv_svc(&m->svc[i]);
	rb->str(rb->u, "tool", "tv");
	rb->u32(rb->u, "v", 1);
	if (T.pid)
		rb->u32(rb->u, "pid", T.pid);
	else
		rb->null(rb->u, "pid");
	if (m->compiled) {
		rb->u32(rb->u, "mib_gen", m->mib_gen);
		rb->boolean(rb->u, "present", nmc > 0);
		if (nmc)
			snprintf(why, sizeof why, "the OLT set up %u multicast service%s", (unsigned)nmc, nmc == 1 ? "" : "s");
		else
			snprintf(why, sizeof why, "the OLT set up no multicast service on this line");
	} else {
		rb->null(rb->u, "mib_gen");
		rb->null(rb->u, "present");
		snprintf(why, sizeof why, "the OLT's set-up has not been read yet");
	}
	rb->str(rb->u, "why", why);
	rb->array_open(rb->u, "services");
	for (u32 i = 0; m->compiled && i < m->nsvc && shown < OMCID_TV_SVC_MAX; i++) {
		const struct omcid_pl_svc *s = &m->svc[i];
		struct me *prof = NULL;
		if (!tv_svc(s))
			continue;
		shown++;
		if (s->igmp.has_prof && mib)
			prof = mib_me_find(mib, s->igmp.prof_cls, s->igmp.prof_inst);
		rb->table_open(rb->u, NULL);
		snprintf(id, sizeof id, s->unbridged ? "mc:0x%04x" : "bp:0x%04x", (unsigned)(s->unbridged ? s->tp_inst : s->me47));
		rb->str(rb->u, "service", id);   /* the Service Map's id */
		rb->str(rb->u, "source", "olt");
		rb->array_open(rb->u, "gems");
		for (u8 k = 0; k < s->ngem; k++)
			rb->u32(rb->u, NULL, s->gem[k].id);
		rb->array_close(rb->u);
		profile_json(rb, s, prof);
		acl_json(rb, prof);
		ranges_json(rb, s);
		sub_json(rb, s, mib);
		monitor_json(rb, s, mib);
		traffic_json(rb, s);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->u32(rb->u, "services_total", nmc);
	watching_json(rb);
	igmp_json(rb);
	if (T.updated_s)
		rb->u32(rb->u, "updated_s", T.updated_s);
	else
		rb->null(rb->u, "updated_s");
}

void omcid_tv_ubus(const struct omcid_rb_ops *rb)
{
	T.watched = true;
	T.watch_ms = T.now_ms;
	tv_json(rb);
}

u32 omcid_tv_doc(char *buf, u32 cap)
{
	struct omcid_rbjson j;
	strbuf sb;
	sb_init(&sb, buf, cap);
	sb_putc(&sb, '{');
	tv_json(omcid_rbjson_init(&j, &sb, false));
	sb_puts(&sb, "}\n");
	return sb.overflow ? 0u : sb.len;
}

static void doc_write(void)
{
	T.updated_s = omcid_oltreq_mono();
#if defined(__mips__)
	static char buf[OMCID_TV_DOC_CAP];
	u32 n;
	if (!T.doc)
		return;
	n = omcid_tv_doc(buf, sizeof buf);
	if (n) {
		(void)omng_status_write(T.doc, buf, n);
	} else {
		(void)unlink(T.doc);
		slog(LOG_ERR, "[omcid] the TV document is larger than %u bytes: not written, %s removed", (unsigned)sizeof buf, T.doc);
	}
#endif
}

void omcid_tv_tick(struct omci_ctx *ctx, u32 now_ms)
{
	const struct omcid_pl_map *m = omcid_place_map();
	bool mc = false;
	u32 every;
	if (!ctx)
		return;
	T.ctx = ctx;
	T.now_ms = now_ms;
	if (m->compiled != T.map_compiled || m->mib_gen != T.map_gen || m->compiled_ms != T.map_ms) {
		if (m->mib_gen != T.map_gen) {   /* a new MIB generation: its GEM ports and LAN binding made again */
			memset(T.ctr, 0, sizeof T.ctr);
			T.lan_ok = T.lan_prev = false;
		}
		T.map_compiled = m->compiled;
		T.map_gen = m->mib_gen;
		T.map_ms = m->compiled_ms;
		T.dirty = true;
	}
	if (omci_mcc_change() != T.mcc_chg) {
		T.mcc_chg = omci_mcc_change();
		T.dirty = true;
	}
	for (u32 i = 0; m->compiled && i < m->nsvc && !mc; i++)
		mc = tv_svc(&m->svc[i]);
	if (T.watched && (u32)(now_ms - T.watch_ms) >= TV_WATCH_MS)
		T.watched = false;
	every = T.watched ? TV_READ_WATCHED_MS : TV_READ_IDLE_MS;
	if (mc && (!T.read_once || (u32)(now_ms - T.last_read_ms) >= every)) {
		ctr_read(ctx, now_ms);
		T.read_once = true;
		T.last_read_ms = now_ms;
		T.dirty = true;
	} else if (!mc && T.read_once) {
		T.read_once = false;   /* (multicast went: the next one starts with a read) */
		T.dirty = true;
	}
	if (T.dirty && (!T.wrote || (u32)(now_ms - T.last_write_ms) >= TV_WRITE_MIN_MS)) {
		T.dirty = false;
		T.wrote = true;
		T.last_write_ms = now_ms;
		doc_write();
	}
}
