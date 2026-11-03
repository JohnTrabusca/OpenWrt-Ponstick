/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_svc.c — the Service Map and the local intent (omcid_svc.h; TASKS #672, W970 §2.1 / §2.2, W973). PURE tier.
 *
 * WHEN THE COMPILE RUNS (W970 §1.1): after the OLT writes to a class the placement reads (CLASSES below), once 1 s passes
 * with no OMCI frame from the OLT — or SVC_READS_MS with no such write, whatever else it sends: the OLT's reads alone never
 * hold it back for good (W1030 F6: a poll at 1 Hz or faster after the writes left no second of quiet; the longest stretch of
 * seconds that each carry an OLT frame in the tester corpus is 8, DATA: port_scoping/tester_logs, every run-omci_trace, so the
 * 1-s rule decided every recorded session); after a MIB rebuild the same way (the OLT provisions again); at once on intent_set
 * (the start, every reload). Never on a timer of its own: the tick only looks at three counters and the clock. In process,
 * no driver read.
 * The intent's grammar is vi_core.c's (the recipe's uvlan_set / vt_group / vt_row / ip_host_port), as its parse below.
 */
#include "omcid_svc.h"
#include "omcid_place.h"
#include "omcid_overlay.h"
#include "omcid.h"
#include "omcid_rbjson.h"
#include "omcid_oltreq.h"
#include "../common/omng_status.h"
#include "sysglue/omcid_rb.h"
#include <stdio.h>
#include <string.h>
#if defined(__mips__)
#include "slog/slog.h"
#include <syslog.h>
#include <unistd.h>
#endif

#define SVC_QUIET_MS 1000u
#define SVC_READS_MS 10000u

static struct omcid_intent g_intent;   /* the intent in force (the last omcid_svc_intent_set) */
static u32 g_frames, g_seen;            /* the OLT's frames msg_handle counted / the count the tick last saw */
static u32 g_writes, g_wseen;           /* ... its writes to a placement class (and MIB resets), the same way */
static u32 g_write_since;               /* the tick that last saw one */
static u32 g_quiet_since;
static bool g_dirty;                    /* a write to a placement class (or a MIB rebuild) since the last compile */
static bool g_has_gen;
static u32 g_gen;
static const char *g_doc = OMCID_SVC_DOC;
/* W1007: the document's header (STATUS_SCHEMA §39): the writer's pid (the daemon sets it; 0 = unknown: null) and updated_s, the
 * CLOCK_MONOTONIC second of the compile that made the map (omcid_oltreq_mono: the daemon's mono_s hook) — so a reader has the
 * map's AGE (`omng agent get doc:service_map` answers age_s) without the u32 compiled_ms, which wraps at 49.7 days */
static u32 g_pid, g_updated_s;
void omcid_svc_set_pid(u32 pid) { g_pid = pid; }

/* the classes a compile reads (W970 §1.1 "when it runs"). W995 (G9): + what the GEM ports' description reads (ONU-G 256's
 * traffic management option, T-CONT 262, priority queue 277, traffic scheduler 278, traffic descriptor 280: gem_read) and the
 * multicast profiles G1 reads (65531 extended operations profile, ZTE's 65282) — a write of one alone left the map stale */
static bool placement_class(u16 cls)
{
	static const u16 c[] = { 11, 45, 47, 78, 79, 84, 130, 134, 171, 256, 262, 266, 268, 277, 278, 280, 281, 309, 310, 329,
				 65282, 65531 };
	for (u32 i = 0; i < ARRAY_LEN(c); i++)
		if (c[i] == cls)
			return true;
	return false;
}

/* ---- the intent: its parser is src/common/omng_intent.c (W1023: one grammar with the option registry's validator) ---- */

/* ---- the document ---- */
/* W1010: a local setting's state: why (plain words) and carried (yes / no / unknown; null when not in force) */
static void local_st_json(const struct omcid_rb_ops *rb, const struct omcid_pl_local *st)
{
	static const char *const cw[3] = { "no", "yes", "unknown" };
	omcid_rb_kstr(rb, "why", st->why);
	if (st->carried >= 0 && st->carried <= 2)
		rb->str(rb->u, "carried", cw[st->carried]);
	else
		rb->null(rb->u, "carried");
}

static void vid_json(const struct omcid_rb_ops *rb, const char *name, s32 v)
{
	if (v == OMCID_PL_VID_UNTAGGED)
		rb->str(rb->u, name, "untagged");
	else if (v == OMCID_PL_VID_ANY)
		rb->str(rb->u, name, "any");
	else if (v < 0)
		rb->null(rb->u, name);
	else
		rb->u32(rb->u, name, (u32)v);
}

/* W998 (G10): a row's Ethertype filter (G.988 9.3.13 filter Ethertype: 1 0x0800, 2 0x8863 / 0x8864, 3 0x0806, 4 0x86DD; any
 * other code as "code N" — omcid's realisation takes 1-5, omcid_api_vlan.c ev_ethertype) */
static void ety_json(const struct omcid_rb_ops *rb, u8 ety)
{
	static const char *const nm[5] = { NULL, "ipv4", "pppoe", "arp", "ipv6" };
	char b[12];
	if (ety < 5) {
		rb->str(rb->u, "ethertype", nm[ety]);
		return;
	}
	snprintf(b, sizeof b, "code %u", (unsigned)ety);
	rb->str(rb->u, "ethertype", b);
}

/* W995 (G1): a multicast service's subscriber and profile (null for any other role) */
static void igmp_json(const struct omcid_rb_ops *rb, const struct omcid_pl_svc *s)
{
	const struct omcid_pl_igmp *g = &s->igmp;
	if (!s->mc) {
		rb->null(rb->u, "igmp");
		return;
	}
	rb->table_open(rb->u, "igmp");
	if (g->has_sub)
		rb->u32(rb->u, "subscriber", g->sub);
	else
		rb->null(rb->u, "subscriber");
	if (g->has_prof) {
		rb->table_open(rb->u, "profile");
		rb->u32(rb->u, "class", g->prof_cls);
		rb->u32(rb->u, "inst", g->prof_inst);
		rb->table_close(rb->u);
		rb->u32(rb->u, "version", g->version);
		rb->u32(rb->u, "us_ctrl", g->us_ctrl);
		rb->u32(rb->u, "ds_ctrl", g->ds_ctrl);
	} else {
		rb->null(rb->u, "profile");
		rb->null(rb->u, "version");
		rb->null(rb->u, "us_ctrl");
		rb->null(rb->u, "ds_ctrl");
	}
	rb->u32(rb->u, "groups", g->groups);
	rb->table_close(rb->u);
}

/* a provisioned rate pair (ME 280: bytes per second) or null */
static void rate_json(const struct omcid_rb_ops *rb, const char *name, bool has, const struct omcid_pl_rate *r)
{
	if (!has) {
		rb->null(rb->u, name);
		return;
	}
	rb->table_open(rb->u, name);
	rb->u32(rb->u, "cir", r->cir);
	rb->u32(rb->u, "pir", r->pir);
	rb->table_close(rb->u);
}

/* W979: one GEM port of a service as the OLT provisioned it */
static void gem_json(const struct omcid_rb_ops *rb, const struct omcid_pl_gem *g)
{
	static const char *const dir[4] = { NULL, "up", "down", "both" };
	rb->table_open(rb->u, NULL);
	rb->u32(rb->u, "id", g->id);
	rb->u32(rb->u, "ctp", g->ctp);
	if (g->dir >= 1 && g->dir <= 3)
		rb->str(rb->u, "direction", dir[g->dir]);
	else
		rb->null(rb->u, "direction");
	if (g->has_tcont) {
		rb->table_open(rb->u, "tcont");
		rb->u32(rb->u, "inst", g->tcont);
		if (g->has_alloc)
			rb->u32(rb->u, "alloc_id", g->alloc);
		else
			rb->null(rb->u, "alloc_id");
		rb->table_close(rb->u);
	} else {
		rb->null(rb->u, "tcont");
	}
	/* the mapper's p-bits that select it; [] = the service has no 802.1p mapper (a mapper's GEM port has at least one) */
	rb->array_open(rb->u, "pbits");
	for (u8 p = 0; g->has_pbits && p < 8; p++)
		if (g->pbits & (1u << p))
			rb->u32(rb->u, NULL, p);
	rb->array_close(rb->u);
	if (g->has_queue) {
		rb->table_open(rb->u, "queue");
		rb->u32(rb->u, "inst", g->queue);
		rb->u32(rb->u, "priority", g->q_prio);
		rb->u32(rb->u, "weight", g->q_weight);
		if (g->q_policy == 1 || g->q_policy == 2)
			rb->str(rb->u, "policy", g->q_policy == 1 ? "strict" : "weighted");
		else
			rb->null(rb->u, "policy");
		rb->table_close(rb->u);
	} else {
		rb->null(rb->u, "queue");
	}
	rate_json(rb, "rate_up", g->has_up, &g->up);
	rate_json(rb, "rate_down", g->has_down, &g->down);
	rb->table_close(rb->u);
}

static void map_json(const struct omcid_rb_ops *rb)
{
	const struct omcid_pl_map *m = omcid_place_map();
	char id[24];
	rb->str(rb->u, "tool", "service_map");
	rb->u32(rb->u, "v", 1);
	if (g_pid)
		rb->u32(rb->u, "pid", g_pid);
	else
		rb->null(rb->u, "pid");
	if (!m->compiled) {
		rb->null(rb->u, "mib_gen");
		rb->null(rb->u, "compiled_ms");
	} else {
		rb->u32(rb->u, "mib_gen", m->mib_gen);
		rb->u32(rb->u, "compiled_ms", m->compiled_ms);
	}
	if (m->compiled && m->has_p) {
		rb->table_open(rb->u, "router_point");
		rb->u32(rb->u, "class", m->p_cls);
		rb->u32(rb->u, "inst", m->p_inst);
		rb->table_close(rb->u);
	} else {
		rb->null(rb->u, "router_point");
	}
	if (m->compiled && m->has_lan) {
		char r[4];
		snprintf(r, sizeof r, "R%u", (unsigned)m->lan_rule);
		rb->table_open(rb->u, "lan");
		rb->u32(rb->u, "bridge", m->lan_bridge);
		rb->u32(rb->u, "port", m->lan_port);
		rb->str(rb->u, "rule", r);
		rb->table_close(rb->u);
	} else {
		rb->null(rb->u, "lan");
	}
	rb->array_open(rb->u, "services");
	for (u32 i = 0; m->compiled && i < m->nsvc; i++) {
		const struct omcid_pl_svc *s = &m->svc[i];
		rb->table_open(rb->u, NULL);
		/* W995 (G1): a multicast GEM IW TP on no bridge is its own service, named by its ME 281 */
		snprintf(id, sizeof id, s->unbridged ? "mc:0x%04x" : "bp:0x%04x", (unsigned)(s->unbridged ? s->tp_inst : s->me47));
		rb->str(rb->u, "id", id);
		if (s->unbridged)
			rb->null(rb->u, "bridge");
		else
			rb->u32(rb->u, "bridge", s->bridge);
		rb->table_open(rb->u, "ani");
		if (s->unbridged) {
			rb->null(rb->u, "me47");
			rb->null(rb->u, "port_num");
		} else {
			rb->u32(rb->u, "me47", s->me47);
			rb->u32(rb->u, "port_num", s->port_num);
		}
		rb->u32(rb->u, "class", s->tp_cls);
		rb->u32(rb->u, "inst", s->tp_inst);
		rb->table_close(rb->u);
		rb->array_open(rb->u, "gems");
		for (u8 k = 0; k < s->ngem; k++)
			rb->u32(rb->u, NULL, s->gem[k].id);
		rb->array_close(rb->u);
		rb->array_open(rb->u, "gem_ports");
		for (u8 k = 0; k < s->ngem; k++)
			gem_json(rb, &s->gem[k]);
		rb->array_close(rb->u);
		rb->boolean(rb->u, "mc", s->mc);
		rb->array_open(rb->u, "us");
		for (u8 k = 0; k < s->nus; k++) {
			rb->table_open(rb->u, NULL);
			vid_json(rb, "router_vid", s->us[k].router_vid);
			vid_json(rb, "olt_vid", s->us[k].olt_vid);
			if (s->us[k].pcp >= 0)
				rb->u32(rb->u, "pcp", (u32)s->us[k].pcp);
			else
				rb->null(rb->u, "pcp");
			if (s->us[k].ety)   /* W998 (G10): only when the row filters on an Ethertype */
				ety_json(rb, s->us[k].ety);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
		rb->array_open(rb->u, "ds");
		for (u8 k = 0; k < s->nds; k++) {
			rb->table_open(rb->u, NULL);
			vid_json(rb, "olt_vid", s->ds[k].olt_vid);
			vid_json(rb, "router_vid", s->ds[k].router_vid);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
		rb->str(rb->u, "role", s->role);
		rb->str(rb->u, "delivered", s->delivered);
		omcid_rb_kstr(rb, "why", s->why);
		rb->array_open(rb->u, "rules");
		for (u8 r = 0; r < 7; r++)
			if (s->rules & (1u << r)) {
				char rn[4];
				snprintf(rn, sizeof rn, "R%u", (unsigned)(r + 1u));
				rb->str(rb->u, NULL, rn);
			}
		rb->array_close(rb->u);
		rb->boolean(rb->u, "absent_uni", s->absent_uni);   /* W995 (G3) */
		igmp_json(rb, s);                                 /* W995 (G1) */
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	/* the T-CONTs with an Alloc-ID outside every service (and the GEM ports on them, outside every service too) */
	rb->array_open(rb->u, "tconts");
	for (u32 i = 0; m->compiled && i < m->ntc; i++) {
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "inst", m->tc[i].inst);
		rb->u32(rb->u, "alloc_id", m->tc[i].alloc);
		rb->array_open(rb->u, "gems");
		for (u8 k = 0; k < m->tc[i].ngem; k++)
			rb->u32(rb->u, NULL, m->tc[i].gems[k]);
		rb->array_close(rb->u);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	/* the local intent and whether each part was placed */
	rb->table_open(rb->u, "local");
	if (m->compiled && m->intent.has_untag) {
		rb->table_open(rb->u, "untag");
		rb->str(rb->u, "router_vid", "untagged");
		if (m->intent.untag.to_pcp == 15)
			rb->str(rb->u, "olt_vid", "untagged");
		else
			rb->u32(rb->u, "olt_vid", m->intent.untag.to_vid);
		rb->boolean(rb->u, "placed", m->untag_placed);
		local_st_json(rb, &m->untag_st);
		rb->table_close(rb->u);
	} else {
		rb->null(rb->u, "untag");
	}
	rb->array_open(rb->u, "tvlan");
	for (u32 i = 0; m->compiled && i < m->intent.n_tr; i++) {
		const struct omcid_vid_map *t = &m->intent.tr[i];
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "router_vid", t->from_vid);
		if (t->from_pcp >= 0)
			rb->u32(rb->u, "router_pcp", (u32)t->from_pcp);
		else
			rb->null(rb->u, "router_pcp");
		if (t->to_pcp == 15)
			rb->str(rb->u, "olt_vid", "untagged");
		else
			rb->u32(rb->u, "olt_vid", t->to_vid);
		if (t->to_pcp >= 0 && t->to_pcp < 8)
			rb->u32(rb->u, "olt_pcp", (u32)t->to_pcp);
		else
			rb->null(rb->u, "olt_pcp");
		rb->boolean(rb->u, "placed", (m->tr_placed >> i) & 1u);
		if (i < OMCID_INTENT_TR_MAX)
			local_st_json(rb, &m->tr_st[i]);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	if (m->compiled && m->intent.mgmt_vid)
		rb->u32(rb->u, "mgmt_vid", m->intent.mgmt_vid);
	else
		rb->null(rb->u, "mgmt_vid");
	if (m->compiled && m->mgmt_delivered >= 0)
		rb->boolean(rb->u, "mgmt_delivered", m->mgmt_delivered > 0);
	else
		rb->null(rb->u, "mgmt_delivered");
	/* W1010: the management VLAN in force (its IP-host port, ext-VLAN and row as the handlers hold them) and where it stands */
	if (m->compiled && m->intent.mgmt_vid) {
		rb->boolean(rb->u, "mgmt_placed", m->mgmt_placed);
		omcid_rb_kstr(rb, "mgmt_why", m->mgmt_st.why);
	} else {
		rb->null(rb->u, "mgmt_placed");
		rb->null(rb->u, "mgmt_why");
	}
	/* W1010: what of the three option texts was not used (a refused text, a 17th translation pair) */
	rb->array_open(rb->u, "refused");
	for (u32 i = 0; m->compiled && i < m->intent.n_ref && i < OMCID_INTENT_REF_MAX; i++) {
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "option", m->intent.ref[i].opt);
		omcid_rb_kstr(rb, "text", m->intent.ref[i].text);
		omcid_rb_kstr(rb, "why", m->intent.ref[i].why);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->table_close(rb->u);
	rb->array_open(rb->u, "overlay");
	for (u32 i = 0; m->compiled && i < omcid_overlay_count(); i++) {
		const struct omcid_ov *e = omcid_overlay_at(i);
		char r[4];
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "op", e->op == OMCID_OV_ATTR ? "attr" : e->op == OMCID_OV_ROW ? "row" : "local");
		rb->u32(rb->u, "class", e->cls);
		rb->u32(rb->u, "inst", e->inst);
		if (e->op == OMCID_OV_LOCAL)
			rb->null(rb->u, "attr");
		else
			rb->u32(rb->u, "attr", e->attr);
		snprintf(r, sizeof r, "R%u", (unsigned)e->rule);
		rb->str(rb->u, "rule", r);
		omcid_rb_kstr(rb, "note", e->note);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->array_open(rb->u, "conflicts");
	for (u32 i = 0; m->compiled && i < m->nconf; i++) {
		char r[4];
		rb->table_open(rb->u, NULL);
		snprintf(r, sizeof r, "R%u", (unsigned)m->conf[i].rule);
		if (m->conf[i].rule)
			rb->str(rb->u, "rule", r);
		else
			rb->null(rb->u, "rule");
		rb->str(rb->u, "text", m->conf[i].text);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->array_open(rb->u, "unknown");
	for (u32 i = 0; m->compiled && i < m->nunk; i++) {
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", m->unk[i].cls);
		rb->u32(rb->u, "inst", m->unk[i].inst);
		rb->str(rb->u, "field", m->unk[i].field);
		rb->u32(rb->u, "raw", m->unk[i].raw);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	/* (the header's time LAST, as an envelope's: before the first compile null) */
	if (m->compiled)
		rb->u32(rb->u, "updated_s", g_updated_s);
	else
		rb->null(rb->u, "updated_s");
}

void omcid_svc_ubus(const struct omcid_rb_ops *rb)
{
	map_json(rb);
}

/* the document as one JSON object (the file, the tests) into buf: its length, 0 = it did not fit */
u32 omcid_svc_doc(char *buf, u32 cap)
{
	struct omcid_rbjson j;
	strbuf sb;
	sb_init(&sb, buf, cap);
	sb_putc(&sb, '{');
	map_json(omcid_rbjson_init(&j, &sb, false));
	sb_puts(&sb, "}\n");
	return sb.overflow ? 0u : sb.len;
}

void omcid_svc_doc_at(const char *path) { g_doc = path; }

/* the document after a compile. One larger than the buffer (OMCID_SVC_DOC_CAP holds the model's every bound filled: test
 * t_svc_doc_bound) is not written, and the previous one goes with a line in the log — a reader must never take an older
 * compile's map for the current one (W1030 F6: it stayed, unsaid) */
static void doc_write(void)
{
#if defined(__mips__)
	static char buf[OMCID_SVC_DOC_CAP];
	u32 n;
	if (!g_doc)
		return;
	n = omcid_svc_doc(buf, sizeof buf);
	if (n) {
		(void)omng_status_write(g_doc, buf, n);
	} else {
		(void)unlink(g_doc);
		slog(LOG_ERR, "[omcid] the Service Map is larger than %u bytes: not written, %s removed", (unsigned)sizeof buf, g_doc);
	}
#endif
}

static int compile(struct omci_ctx *ctx, u32 now_ms)
{
	int rc = omcid_place_compile(ctx, &g_intent, now_ms);
	g_updated_s = omcid_oltreq_mono();
	doc_write();
	return rc;
}

int omcid_svc_intent_set(struct omci_ctx *ctx, const struct omcid_intent *in)
{
	if (in)
		g_intent = *in;
	else
		memset(&g_intent, 0, sizeof g_intent);
	if (!ctx || !ctx->mib)
		return 0;
	g_dirty = false;
	return compile(ctx, ctx->run.now_ms ? (u32)ctx->run.now_ms() : 0u) < 0 ? -1 : 0;
}

void omcid_svc_init(struct omci_ctx *ctx)
{
	memset(&g_intent, 0, sizeof g_intent);
	omcid_overlay_clear();
	omcid_place_reset();
	g_frames = g_seen = g_quiet_since = 0;
	g_writes = g_wseen = g_write_since = 0;
	g_dirty = false;
	g_has_gen = ctx && ctx->mib;
	g_gen = g_has_gen ? ctx->mib->gen : 0;
}

void omcid_svc_olt_frame(u16 cls, u8 action)
{
	g_frames++;
	if (action == OMCI_ACT_MIB_RESET ||
	    ((action == OMCI_ACT_CREATE || action == OMCI_ACT_DELETE || action == OMCI_ACT_SET ||
	      action == OMCI_ACT_SET_TABLE) && placement_class(cls))) {
		g_dirty = true;
		g_writes++;
	}
}

void omcid_svc_tick(struct omci_ctx *ctx, u32 now_ms)
{
	if (!ctx || !ctx->mib)
		return;
	if (!g_has_gen || ctx->mib->gen != g_gen) {   /* the MIB was rebuilt: nothing of the overlay is left; compile again */
		g_has_gen = true;
		g_gen = ctx->mib->gen;
		omcid_overlay_clear();
		omcid_place_reset();
		g_dirty = true;
		g_quiet_since = g_write_since = now_ms;
	}
	if (g_frames != g_seen) {
		g_seen = g_frames;
		g_quiet_since = now_ms;
	}
	if (g_writes != g_wseen) {
		g_wseen = g_writes;
		g_write_since = now_ms;
	}
	if (!g_dirty || ((u32)(now_ms - g_quiet_since) < SVC_QUIET_MS && (u32)(now_ms - g_write_since) < SVC_READS_MS))
		return;
	g_dirty = false;
	(void)compile(ctx, now_ms);
}
