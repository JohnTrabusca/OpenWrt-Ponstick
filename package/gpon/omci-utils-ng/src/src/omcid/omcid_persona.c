/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_persona.c — the persona mechanism (TASKS #672 requirement (1), #687; W1064; W1091: the library at run time). The rules
 * are omcid_persona.h's; the personas are DATA read at run time by omcid_library.c (src/presets/personas.json -> /usr/share/
 * omci-ng/personas.json, + the owner's overlay). PURE tier.
 * OMCID-FIX(persona): stock2 has no persona; with none matched every persona hook here is a no-op and the answer is the
 * default policy's (omcid_accept.c, OMCID-FIX(default accept)), refined by the stack of the serial's maker when one applies. */
#include "omcid.h"
#include "omcid_persona.h"
#include "omcid_library.h"
#include "omcid_table.h"
#include "omcid_oltreq.h"   /* W1079: the resource refusal's syslog line */
#include "../common/omng_ident.h"
#include "../common/omng_line.h"   /* TASKS #688: OMNG_LINE_DYING_GASP_NO_PERSONA */
#include "../config_onu/co_pure.h"
#include "str/str.h"
#include <string.h>
#include <stdio.h>

static const struct omcid_persona *g_p, *g_s;
static struct omcid_persona_note g_note[OMCID_PERSONA_NOTES];
static u32 g_nnote, g_total;
static struct omcid_persona_refusal g_ref[OMCID_PERSONA_REFUSALS];
static u32 g_nref, g_rtotal;
static u64 (*g_now)(void);

void omcid_persona_clock_set(u64 (*now_ms)(void)) { g_now = now_ms; }

/* ------------------------------------------------------------------------------------------------------ selection */
/* an option text as config_onu reads it (trimmed, \xHH decoded: omng_ident.h) into n bytes, NUL-terminated */
static void ident_text(const char *raw, char *out, u32 n)
{
	char t[96];
	u8 b[24];
	u32 k;
	strlcpy(t, raw ? raw : "", sizeof t);
	co_trim(t);
	k = omng_ident_decode(t, b, n - 1u < sizeof b ? n - 1u : (u32)sizeof b);
	if (k > n - 1u)
		k = n - 1u;
	memcpy(out, b, k);
	out[k] = 0;
	explicit_bzero(t, sizeof t);
}

/* the identity of p's match list the decoded texts name, else NULL */
static const struct omcid_persona_id *ids_hit(const struct omcid_persona *p, const char *v, const char *e)
{
	for (u32 k = 0; p && k < p->nids; k++) {
		const struct omcid_persona_id *id = &p->ids[k];
		if (str_eq(v, id->vendor) && !strncmp(e, id->equip, strlen(id->equip)))
			return id;
	}
	return NULL;
}

/* the two option texts decoded as config_onu reads them; false = either absent or empty */
static bool ident_pair(const char *vendor, const char *equip, char v[5], char e[21])
{
	if (!vendor || !equip)
		return false;
	ident_text(vendor, v, 5);
	ident_text(equip, e, 21);
	return v[0] && e[0];
}

const struct omcid_persona *omcid_persona_match_id(const char *vendor, const char *equip, const struct omcid_persona_id **id)
{
	char v[5], e[21];
	const struct omcid_library *lib = omcid_library_current();
	if (id)
		*id = NULL;
	if (!ident_pair(vendor, equip, v, e))
		return NULL;
	for (u32 i = 0; i < lib->ndev; i++) {
		const struct omcid_persona_id *hit = ids_hit(&lib->p[i], v, e);
		if (hit) {
			if (id)
				*id = hit;
			return &lib->p[i];
		}
	}
	return NULL;
}

const struct omcid_persona *omcid_persona_match(const char *vendor, const char *equip)
{
	return omcid_persona_match_id(vendor, equip, NULL);
}

int omcid_persona_ids_match(const struct omcid_persona *p, const char *vendor, const char *equip)
{
	char v[5], e[21];
	if (!p || p->kind != OMCID_PK_DEVICE || !p->nids)
		return -1;
	return ident_pair(vendor, equip, v, e) && ids_hit(p, v, e) ? 1 : 0;
}

const struct omcid_persona *omcid_persona_device(const char *name)
{
	const struct omcid_library *lib = omcid_library_current();
	for (u32 i = 0; name && i < lib->ndev; i++)
		if (str_eq(lib->p[i].name, name))
			return &lib->p[i];
	return NULL;
}

/* W1091: the stack of the serial's maker code (the user's rule, 2026-11-03: the OEM is the stock ONT the serial names). TASKS
 * #707 (the user, 2026-11-05): the stick's own serial too — an HWTC serial is a Huawei ONT, never automatically the MA5671A */
const struct omcid_persona *omcid_persona_stack_of(const char *prefix)
{
	const struct omcid_library *lib = omcid_library_current();
	if (!prefix || strlen(prefix) != 4)
		return NULL;
	for (u32 i = lib->ndev; i < lib->n; i++)
		for (u32 k = 0; k < lib->p[i].nprefixes; k++)
			if (str_eq(prefix, lib->p[i].prefixes[k]))
				return &lib->p[i];
	return NULL;
}

bool omcid_persona_shape(const struct omcid_persona *p) { return p && p->mib; }

const struct omcid_persona *omcid_persona_find(const char *name) { return omcid_library_find(name); }

#define WORD_PREFIX "persona:"
const char *omcid_persona_mib_word(const struct omcid_persona *p)
{
	static char w[40];
	if (!p)
		return NULL;
	snprintf(w, sizeof w, WORD_PREFIX "%s", p->name);
	return w;
}

const struct omcid_persona *omcid_persona_of_word(const char *word)
{
	if (!word || strncmp(word, WORD_PREFIX, sizeof WORD_PREFIX - 1))
		return NULL;
	return omcid_persona_find(word + sizeof WORD_PREFIX - 1);
}

/* --------------------------------------------------------------------------------------------- the running one */
void omcid_persona_set(const struct omcid_persona *p)
{
	/* the same persona (by name: a reloaded library holds it at another address) keeps its record */
	bool same = p == g_p || (p && g_p && str_eq(p->name, g_p->name));
	g_p = p;
	if (same)
		return;
	omcid_persona_record_reset();
}

/* W1140 F2: the record (answered done without being carried out, and refused) belongs to one MIB of the OLT's: a rebuild
 * clears it with the MIB, as the default policy's store goes (omcid_accept_reset). Kept, the page and the assistant counted
 * an earlier session's requests ("keeps 27 settings" for MEs gone since), and every rejoin on fibre added to it */
void omcid_persona_record_reset(void)
{
	g_nnote = g_total = 0;
	memset(g_note, 0, sizeof g_note);
	g_nref = g_rtotal = 0;
	memset(g_ref, 0, sizeof g_ref);
}

const struct omcid_persona *omcid_persona_get(void) { return g_p; }

void omcid_persona_stack_set(const struct omcid_persona *s) { g_s = s; }

bool omcid_persona_replaces_policy(void) { return g_p && g_p->accept != OMCID_PA_DEFAULT; }

bool omcid_persona_quirk(u32 q) { return g_p && (g_p->quirks & q) == q; }

/* ---------------------------------------------- W1091: the default policy's facts (the device's first, then the stack's) */
static bool in_sorted(const u16 *a, u32 n, u16 v)
{
	u32 lo = 0, hi = n;
	while (lo < hi) {
		u32 mid = (lo + hi) / 2u;
		if (a[mid] == v)
			return true;
		if (a[mid] < v)
			lo = mid + 1u;
		else
			hi = mid;
	}
	return false;
}

bool omcid_persona_known(u16 cls)
{
	const struct omcid_persona *k = g_p && g_p->nknown ? g_p : g_s && g_s->nknown ? g_s : NULL;
	if (!k)
		return true;   /* no class set stated: assume the stock ONT has it (the user's rule) */
	return in_sorted(k->known, k->nknown, cls) || (k->nsuccess && in_sorted(k->success, k->nsuccess, cls));
}

const struct omcid_refusal_row *omcid_persona_refusal(u16 cls, u8 action)
{
	const struct omcid_persona *const two[2] = { g_p, g_s };
	if (action >= 32)
		return NULL;
	for (u32 t = 0; t < 2; t++)
		for (u32 i = 0; two[t] && i < two[t]->nrefusals; i++) {
			const struct omcid_refusal_row *r = &two[t]->refusals[i];
			if (r->cls == cls && (r->actions & (1u << action)))
				return r;
		}
	return NULL;
}

const struct omcid_lib_class *omcid_persona_layout(u16 cls)
{
	const struct omcid_persona *const two[2] = { g_p, g_s };
	for (u32 t = 0; t < 2; t++)
		for (u32 i = 0; two[t] && i < two[t]->nclasses; i++)
			if (two[t]->classes[i].cls.class_id == cls)
				return &two[t]->classes[i];
	return NULL;
}

const struct me_class *omcid_persona_class(u16 class_id)
{
	if (!g_p || !g_p->mib)
		return NULL;   /* only a TEMPLATE device registers classes of its own */
	for (u32 i = 0; i < g_p->nsink; i++)
		if (g_p->sink[i] == class_id) {
			const struct omcid_model_class *mc = omcid_model_find(class_id);
			return mc ? mc->fallback : NULL;
		}
	for (u32 i = 0; i < g_p->nclasses; i++)
		if (g_p->classes[i].cls.class_id == class_id && g_p->classes[i].cls.attrs)
			return &g_p->classes[i].cls;
	return NULL;
}

const struct me_class *omcid_persona_class_at(u32 i)
{
	if (!g_p || !g_p->mib)
		return NULL;
	if (i < g_p->nsink)
		return omcid_persona_class(g_p->sink[i]);
	i -= g_p->nsink;
	return i < g_p->nclasses ? &g_p->classes[i].cls : NULL;
}

bool omcid_persona_sink(u16 class_id) { return omcid_persona_class(class_id) != NULL; }

u16 omcid_persona_router(void) { return g_p ? g_p->router_cls : 0; }

bool omcid_persona_dying_gasp_of(const struct omcid_persona *p)
{
	return p ? p->dying_gasp : OMNG_LINE_DYING_GASP_NO_PERSONA;   /* persona-mutant:dying_gasp */
}

u32 omcid_persona_me_types(u8 *buf, u32 cap)
{
	u32 n = 0;
	if (!g_p || !g_p->nme_types)
		return 0;
	for (u32 i = 0; i < g_p->nme_types && n + 2 <= cap; i++, n += 2)
		set_be16(buf + n, g_p->me_types[i]);
	return n;
}

/* -------------------------------------------------------------------------------------------- the accept rule */
static void note(const struct omci_msg *m, u8 result)
{
	const u32 now = g_now ? (u32)(g_now() / 1000u) : 0u;
	struct omcid_persona_note *n;
	g_total++;
	for (u32 i = 0; i < g_nnote; i++)
		if (g_note[i].cls == m->class_id && g_note[i].inst == m->instance && g_note[i].action == m->action) {
			g_note[i].result = result;
			g_note[i].count++;
			g_note[i].last_s = now;
			return;
		}
	if (g_nnote < OMCID_PERSONA_NOTES)
		n = &g_note[g_nnote++];
	else {
		/* W1071: full — the entry whose newest request is the oldest gives way (the first of equals) */
		n = &g_note[0];
		for (u32 i = 1; i < g_nnote; i++)
			if (g_note[i].last_s < n->last_s)
				n = &g_note[i];
	}
	n->cls = m->class_id;
	n->inst = m->instance;
	n->action = m->action;
	n->result = result;
	n->count = 1;
	n->last_s = now;
}

void omcid_persona_note(const struct omci_msg *m, u8 result)
{
	if (m)
		note(m, result);
}

/* ------------------------------------------------------------------------------------- THE RESOURCE REFUSAL */
static const char *act_word(u8 a)
{
	switch (a) {
	case OMCI_ACT_CREATE: return "creation";
	case OMCI_ACT_DELETE: return "removal";
	case OMCI_ACT_SET_TABLE: return "table change";
	default: return "change";
	}
}

static const char *cause_text(u8 c)
{
	switch (c) {
	case OMCID_RES_DRIVER: return "the hardware refused it (a table may be full)";
	case OMCID_RES_MEMORY: return "the module is short of memory";
	case OMCID_RES_MIB:    return "the module has no room for another item";
	default:               return "it could not be carried out";
	}
}

static const char *cause_name(u8 c)
{
	switch (c) {
	case OMCID_RES_DRIVER: return "driver";
	case OMCID_RES_MEMORY: return "memory";
	case OMCID_RES_MIB:    return "mib_full";
	default:               return "other";
	}
}

static const char *class_name(u16 cls)
{
	const struct omcid_model_class *mc = omcid_model_find(cls);
	return mc && mc->name ? mc->name : NULL;
}

/* OMCID-FIX(resource refusal): stock2 tells only the OLT; ours records it for the owner in every mode (omcid_persona.h) */
static void refusal(const struct omci_msg *m, u8 result, u8 cause)
{
	const u32 now = g_now ? (u32)(g_now() / 1000u) : 0u;
	struct omcid_persona_refusal *n;
	const char *nm;
	g_rtotal++;
	for (u32 i = 0; i < g_nref; i++)
		if (g_ref[i].cls == m->class_id && g_ref[i].inst == m->instance && g_ref[i].action == m->action) {
			g_ref[i].result = result;
			g_ref[i].cause = cause;
			g_ref[i].count++;
			g_ref[i].last_s = now;
			return;
		}
	if (g_nref < OMCID_PERSONA_REFUSALS)
		n = &g_ref[g_nref++];
	else {
		n = &g_ref[0];   /* full: the entry whose newest refusal is the oldest gives way (the first of equals) */
		for (u32 i = 1; i < g_nref; i++)
			if (g_ref[i].last_s < n->last_s)
				n = &g_ref[i];
	}
	n->cls = m->class_id;
	n->inst = m->instance;
	n->action = m->action;
	n->result = result;
	n->cause = cause;
	n->count = 1;
	n->last_s = now;
	/* one line per entry: the item the OLT's service needs and the module does not deliver */
	nm = class_name(m->class_id);
	if (nm)
		omcid_oltreq_log(OMCID_LOG_WARNING, "[omcid] The OLT's %s of %s (ME %u, instance 0x%04x) failed: %s. The service "
				 "that needs it is not delivered.", act_word(m->action), nm, m->class_id, m->instance, cause_text(cause));
	else
		omcid_oltreq_log(OMCID_LOG_WARNING, "[omcid] The OLT's %s of ME %u (instance 0x%04x) failed: %s. The service that "
				 "needs it is not delivered.", act_word(m->action), m->class_id, m->instance, cause_text(cause));
}

u32 omcid_persona_refusals(const struct omcid_persona_refusal **out, u32 *total)
{
	if (out)
		*out = g_ref;
	if (total)
		*total = g_rtotal;
	return g_nref;
}

bool omcid_persona_answer(struct mib *mib, const struct omci_msg *m, struct omci_rsp *r)
{
	u8 result, cause;
	if (!m || !r || !r->clen)
		return false;
	/* W1079 (Q2): a write the module drives and could not fit — the owner's record in every mode; the class's own answer
	 * stands under a strict persona and under the default policy (only a promiscuous persona answers 0, below) */
	cause = omcid_resource_cause();
	if (cause && r->content[0] != OMCI_MR_OK && r->content[0] != OMCI_MR_DEVICE_BUSY &&
	    r->content[0] != OMCI_MR_INSTANCE_EXISTS &&
	    (m->action == OMCI_ACT_CREATE || m->action == OMCI_ACT_DELETE || m->action == OMCI_ACT_SET ||
	     m->action == OMCI_ACT_SET_TABLE)) {
		refusal(m, r->content[0], cause);
		if (!g_p || g_p->accept != OMCID_PA_PROMISC)
			return false;
	}
	if (!omcid_persona_replaces_policy())
		return omcid_accept_answer(mib, m, r);   /* TASKS #689 (W1066): the default policy (omcid_accept.c) */
	if (g_p->accept != OMCID_PA_PROMISC)
		return false;
	if (m->action != OMCI_ACT_CREATE && m->action != OMCI_ACT_DELETE && m->action != OMCI_ACT_SET &&
	    m->action != OMCI_ACT_GET && m->action != OMCI_ACT_SET_TABLE)
		return false;
	result = r->content[0];
	if (result == OMCI_MR_OK)
		return false;
	/* the FGW6's promiscuous arm (W1061 §6.1: the error result is replaced by a zero store): result 0, every other content
	 * byte as a fresh answer leaves it — 0 (W1062: its answers to the Sets of 65302 / 65303) */
	memset(r->content, 0, r->clen);
	r->clen = 1;
	/* a write the OEM answered counts in its MIB data sync (W1062: 4 + 101 writes = 105, the promiscuous ones included) */
	if (mib && m->action != OMCI_ACT_GET)
		mib_data_sync_bump(mib);
	note(m, result);
	return true;
}

void omcid_persona_note_get(const struct omci_msg *m, u16 dropped)
{
	if (g_p && m && dropped)
		note(m, OMCI_MR_ATTR_FAILED);   /* the attributes omcid's own answer would have failed (9 or 1) */
}

u16 omcid_persona_get_mask(const struct mib *mib, const struct me *me, u16 mask)
{
	u16 keep = 0, valid, nsup;
	if (!g_p || g_p->accept != OMCID_PA_PROMISC || !me || !me->cls)
		return mask;
	valid = omcid_me_valid_mask(mib, me->cls);
	nsup = omcid_me_nsup_mask(me->cls);
	for (u8 i = 0; i < me->cls->nattr; i++) {
		u16 bit = (u16)(0x8000u >> (me->cls->attrs[i].number - 1));
		if (me->cls->attrs[i].readable && (valid & bit) && !(nsup & bit))
			keep |= bit;
	}
	return mask & keep;
}

u32 omcid_persona_notes(const struct omcid_persona_note **out, u32 *total)
{
	if (out)
		*out = g_note;
	if (total)
		*total = g_total;
	return g_nnote;
}

/* ------------------------------------------------------------------------------------------ the persona classes */
enum omci_result omcid_persona_tbl_copy(struct omci_ctx *ctx, struct mib *mib, struct me *me, u8 attr, u8 *buf, u32 cap,
					u32 *size);
enum omci_result omcid_persona_tbl_copy(struct omci_ctx *ctx, struct mib *mib, struct me *me, u8 attr, u8 *buf, u32 cap,
					u32 *size)
{
	(void)ctx; (void)mib; (void)me; (void)attr; (void)buf; (void)cap;
	*size = 0;   /* a document table the module never fills: empty */
	return OMCI_MR_OK;
}

enum omci_result omcid_persona_cls_get(struct omci_ctx *ctx, struct mib *mib, struct me *me, const struct omci_msg *req,
				       struct omci_rsp *rsp)
{
	struct me tmp = *me;
	for (u32 i = 0; g_p && i < g_p->ngets; i++) {
		const struct omcid_persona_get *g = &g_p->gets[i];
		if (g->cls != me->class_id)
			continue;
		for (u8 k = 0; k < me->cls->nattr; k++)
			if (me->cls->attrs[k].number == g->attr && me->cls->attrs[k].size == g->len)
				memcpy(tmp.data + me->cls->attrs[k].offset, g->v, g->len);
	}
	return me->cls->tbl ? omci_tbl_get(ctx, mib, &tmp, req, rsp) : omci_generic_get(ctx, mib, &tmp, req, rsp);
}

/* --------------------------------------------------------------------------------------------- the owner's view */
static const char *act_name(u8 a)
{
	switch (a) {
	case OMCI_ACT_CREATE:    return "create";
	case OMCI_ACT_DELETE:    return "delete";
	case OMCI_ACT_SET:       return "set";
	case OMCI_ACT_GET:       return "get";
	case OMCI_ACT_SET_TABLE: return "set_table";
	case OMCI_ACT_GET_NEXT:  return "get_next";      /* W1079: a probe answered as present is recorded too */
	case OMCI_ACT_GET_CURRENT: return "get_current";
	case OMCI_ACT_TEST:      return "test";
	default:                 return "other";
	}
}

static const char *ev_word(u8 e) { return e == OMCID_PEV_MODEL ? "model" : e == OMCID_PEV_MAKER ? "maker" : "provisional"; }

/* W1091: a persona's answer facts in force, for the owner (the known class set's size, the refusal rows, the layouts) */
static void facts_render(const struct omcid_rb_ops *rb, const struct omcid_persona *p)
{
	static const u8 acts[] = { OMCI_ACT_CREATE, OMCI_ACT_DELETE, OMCI_ACT_SET, OMCI_ACT_GET, OMCI_ACT_GET_NEXT,
				   OMCI_ACT_GET_CURRENT, OMCI_ACT_TEST, OMCI_ACT_SET_TABLE };
	if (p && p->nknown)
		rb->u32(rb->u, "known_classes", p->nknown);
	else
		rb->null(rb->u, "known_classes");
	rb->array_open(rb->u, "refusals");
	for (u32 i = 0; p && i < p->nrefusals; i++) {
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", p->refusals[i].cls);
		rb->array_open(rb->u, "actions");
		for (u32 k = 0; k < ARRAY_LEN(acts); k++)
			if (p->refusals[i].actions & (1u << acts[k]))
				rb->str(rb->u, NULL, act_name(acts[k]));
		rb->array_close(rb->u);
		if (p->refusals[i].result >= 0)
			rb->u32(rb->u, "result", (u32)p->refusals[i].result);
		else
			rb->null(rb->u, "result");
		rb->str(rb->u, "evidence", ev_word(p->refusals[i].evidence));
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->array_open(rb->u, "layouts");    /* the classes a faked Get answers with the OEM's layout / defaults */
	for (u32 i = 0; p && !p->mib && i < p->nclasses; i++)
		rb->u32(rb->u, NULL, p->classes[i].cls.class_id);
	rb->array_close(rb->u);
	rb->array_open(rb->u, "provisional");   /* facts the library holds for it and does not apply (one image, a tester patch) */
	for (u32 i = 0; p && i < p->nprovisional; i++)
		rb->str(rb->u, NULL, p->provisional[i]);
	rb->array_close(rb->u);
}

/* W1153: the library's devices, for the owner's choice (the page offers them): name, label, how each is chosen, its identities */
static void devices_render(const struct omcid_rb_ops *rb, const struct omcid_library *lib)
{
	rb->array_open(rb->u, "devices");
	for (u32 i = 0; lib && i < lib->ndev; i++) {
		const struct omcid_persona *d = &lib->p[i];
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "name", d->name);
		omcid_rb_kstr(rb, "label", d->label);
		omcid_rb_kstr(rb, "oem", d->oem);
		rb->str(rb->u, "select", d->nids ? "identity" : "use");
		rb->str(rb->u, "accept", d->accept == OMCID_PA_DEFAULT ? "default" : d->accept == OMCID_PA_PROMISC ? "promiscuous" :
			"strict");
		rb->boolean(rb->u, "template", omcid_persona_shape(d));
		rb->array_open(rb->u, "match");
		for (u32 k = 0; k < d->nids; k++) {
			rb->table_open(rb->u, NULL);
			rb->str(rb->u, "vendor_id", d->ids[k].vendor);
			rb->str(rb->u, "equipment_id_prefix", d->ids[k].equip);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
}

void omcid_persona_render(const struct omcid_rb_ops *rb, const struct omcid_persona *applied, const char *why_not,
			  const char *const *ignored, u32 nignored, const char *serial_prefix,
			  const struct omcid_persona *stack, const struct omcid_library *lib,
			  const struct omcid_persona_choice *ch)
{
	static const struct omcid_persona_choice AUTO = { OMCID_PBY_AUTO, false, false, "", NULL, NULL, -1 };
	const struct omcid_persona *p = applied;
	/* (the maker's stack is SHOWN even when an overlay's `use` set it aside) */
	const struct omcid_persona *fam = stack ? stack : serial_prefix && serial_prefix[0] ?
					  omcid_persona_stack_of(serial_prefix) : NULL;
	bool forced;
	char why[160];
	if (!ch) {
		/* (a document with no configuration behind it: the overlay's `use` is still read off the library) */
		ch = &AUTO;
		forced = p && lib && lib->use_device && lib->use_device[0];
	} else {
		forced = ch->by == OMCID_PBY_OVERLAY;
	}
	rb->table_open(rb->u, "persona");
	omcid_rb_kstr(rb, "name", p ? p->name : NULL);
	omcid_rb_kstr(rb, "label", p ? p->label : NULL);
	omcid_rb_kstr(rb, "oem", p ? p->oem : NULL);
	omcid_rb_kstr(rb, "evidence", p ? ev_word(p->evidence) : NULL);
	omcid_rb_kstr(rb, "not_applied", why_not);
	/* TASKS #689 (W1066): no persona = the default policy (omcid_persona.h); W1091: a device with no rule of its own too */
	rb->str(rb->u, "accept", !p || p->accept == OMCID_PA_DEFAULT ? "default" : p->accept == OMCID_PA_PROMISC ?
		"promiscuous" : "strict");
	/* W1079: true = the persona's own MIB template (the OEM's layout); false = an answer persona (the module's own MIB) */
	rb->boolean(rb->u, "template", omcid_persona_shape(p));
	/* TASKS #688: a reboot of ours sends a Dying_Gasp first (omng_line.h) — the decision omng_reboot.c reads from here
	 * (omng_line_doc_dying_gasp; a re-registration never sends one, W1107). The only boolean "dying_gasp" member. */
	rb->boolean(rb->u, "dying_gasp", omcid_persona_dying_gasp_of(p));
	/* W1079: why this rule — and the serial's maker (only its 4-letter vendor code: the serial is a credential) */
	if (forced)
		snprintf(why, sizeof why, "chosen by the persona overlay");
	else if (ch->by == OMCID_PBY_OWNER && ch->generic && stack)
		snprintf(why, sizeof why, "no device, chosen in the settings (generic); the answers of the %s stack (maker from the "
			 "serial: %s)", stack->maker, serial_prefix ? serial_prefix : "");
	else if (ch->by == OMCID_PBY_OWNER && ch->generic)
		snprintf(why, sizeof why, "no device, chosen in the settings (generic)");
	else if (ch->by == OMCID_PBY_OWNER)
		snprintf(why, sizeof why, "chosen in the settings");
	else if (p)
		snprintf(why, sizeof why, "the configured identity");
	else if (stack)
		snprintf(why, sizeof why, "no device profile for this identity; the answers of the %s stack (maker from the serial: "
			 "%s)", stack->maker, serial_prefix ? serial_prefix : "");
	else if (serial_prefix && serial_prefix[0])
		snprintf(why, sizeof why, "no device profile for this identity (maker from the serial: %s)", serial_prefix);
	else
		snprintf(why, sizeof why, "no device profile for this identity");
	rb->str(rb->u, "rule", forced ? "overlay" : ch->by == OMCID_PBY_OWNER ? "owner" : p ? "identity" : "default");
	rb->str(rb->u, "why", why);   /* (personal: it carries the serial's maker code) */
	/* W1153: the owner's choice (gpon.onu.persona) — who chose the device in force, the option as read, what the identity
	 * names, whether the device in force is the one the identity names, and every device the library offers */
	rb->str(rb->u, "chosen_by", ch->by == OMCID_PBY_OVERLAY ? "overlay" : ch->by == OMCID_PBY_OWNER ? "owner" : "auto");
	rb->table_open(rb->u, "option");
	omcid_rb_kstr(rb, "value", ch->option);
	rb->boolean(rb->u, "rejected", ch->rejected);
	rb->table_close(rb->u);
	if (ch->matched) {
		rb->table_open(rb->u, "matched");   /* (personal: the configured identity's vendor id and equipment id prefix) */
		rb->str(rb->u, "device", ch->matched->name);
		omcid_rb_kstr(rb, "label", ch->matched->label);
		omcid_rb_kstr(rb, "vendor_id", ch->matched_id ? ch->matched_id->vendor : NULL);
		omcid_rb_kstr(rb, "equipment_id_prefix", ch->matched_id ? ch->matched_id->equip : NULL);
		rb->table_close(rb->u);
	} else {
		rb->null(rb->u, "matched");
	}
	if (ch->identity_match >= 0)
		rb->boolean(rb->u, "identity_match", ch->identity_match == 1);
	else
		rb->null(rb->u, "identity_match");
	devices_render(rb, lib);
	rb->table_open(rb->u, "serial");
	omcid_rb_kstr(rb, "maker_code", serial_prefix && serial_prefix[0] ? serial_prefix : NULL);
	omcid_rb_kstr(rb, "maker", fam ? fam->maker : NULL);
	omcid_rb_kstr(rb, "stack", fam ? fam->stack : NULL);
	omcid_rb_kstr(rb, "stack_answers", fam && fam->answers_ev >= 0 ? (fam->answers == OMCID_PA_PROMISC ? "promiscuous" :
				"strict") : NULL);
	rb->table_close(rb->u);
	/* W1091: the device's own answer facts in force (diagnostic) */
	facts_render(rb, p);
	/* W1091: the stack of the serial's maker in force (personal: it names the serial's maker) */
	rb->table_open(rb->u, "stack");
	omcid_rb_kstr(rb, "name", stack ? stack->name : NULL);
	omcid_rb_kstr(rb, "maker", stack ? stack->maker : NULL);
	facts_render(rb, stack);
	rb->table_close(rb->u);
	/* W1091: the library this configuration was resolved with, and the owner's overlay (omcid_library.h) */
	rb->table_open(rb->u, "library");
	rb->str(rb->u, "file", OMCID_LIB_SHIPPED);
	rb->boolean(rb->u, "loaded", lib && lib->loaded);
	omcid_rb_kstr(rb, "error", lib ? lib->error : NULL);
	rb->u32(rb->u, "devices", lib ? lib->ndev : 0u);
	rb->u32(rb->u, "stacks", lib ? lib->n - lib->ndev : 0u);
	rb->table_open(rb->u, "overlay");
	rb->str(rb->u, "file", OMCID_LIB_OVERLAY);
	rb->boolean(rb->u, "present", lib && lib->ov_present);
	rb->boolean(rb->u, "applied", lib && lib->ov_applied);
	omcid_rb_kstr(rb, "error", lib ? lib->ov_error : NULL);
	omcid_rb_kstr(rb, "sha256", lib ? lib->ov_sha : NULL);
	if (lib && lib->use_device)
		omcid_rb_kstr(rb, "use_device", lib->use_device);
	else
		rb->null(rb->u, "use_device");
	if (lib && lib->use_stack)
		omcid_rb_kstr(rb, "use_stack", lib->use_stack);
	else
		rb->null(rb->u, "use_stack");
	omcid_rb_kstr(rb, "text", lib && lib->ov_text ? lib->ov_text : NULL);   /* (personal: it may carry identity texts) */
	rb->table_close(rb->u);
	rb->table_close(rb->u);
	rb->array_open(rb->u, "ignored");
	for (u32 i = 0; p && i < nignored; i++)
		rb->str(rb->u, NULL, ignored[i]);
	rb->array_close(rb->u);
	/* what the OLT can provision and read back, and the module never delivers (stored only): a template device's classes */
	rb->array_open(rb->u, "not_delivered");
	for (u32 i = 0; p && p->mib && i < p->nsink + p->nclasses; i++) {
		const struct me_class *c = i < p->nsink ? NULL : &p->classes[i - p->nsink].cls;
		u16 id = i < p->nsink ? p->sink[i] : c->class_id;
		const struct omcid_model_class *mc = c ? NULL : omcid_model_find(id);
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", id);
		omcid_rb_kstr(rb, "name", c ? c->name : mc ? mc->name : NULL);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	/* every request omcid answered success without doing it (the OEM's promiscuous rule, or the default policy's) */
	rb->u32(rb->u, "accepted_unapplied", g_total);
	rb->array_open(rb->u, "accepted");
	for (u32 i = 0; i < g_nnote; i++) {
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", g_note[i].cls);
		rb->u32(rb->u, "instance", g_note[i].inst);
		rb->str(rb->u, "action", act_name(g_note[i].action));
		rb->u32(rb->u, "result", g_note[i].result);
		rb->u32(rb->u, "count", g_note[i].count);
		rb->u32(rb->u, "last_s", g_note[i].last_s);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	/* W1079 (Q2): every write the module drives and could not fit, in every mode (the item is not delivered) */
	rb->u32(rb->u, "refused_total", g_rtotal);
	rb->array_open(rb->u, "refused");
	for (u32 i = 0; i < g_nref; i++) {
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", g_ref[i].cls);
		omcid_rb_kstr(rb, "name", class_name(g_ref[i].cls));
		rb->u32(rb->u, "instance", g_ref[i].inst);
		rb->str(rb->u, "action", act_name(g_ref[i].action));
		rb->u32(rb->u, "result", g_ref[i].result);
		rb->str(rb->u, "cause", cause_name(g_ref[i].cause));
		rb->u32(rb->u, "count", g_ref[i].count);
		rb->u32(rb->u, "last_s", g_ref[i].last_s);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->table_close(rb->u);
}
