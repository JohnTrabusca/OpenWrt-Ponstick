/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_persona.c — the persona mechanism (TASKS #672 requirement (1), #687; W1064; W1091: the library at run time; TASKS
 * #734, W1189: every rule reads THE PROFILE IN FORCE, omcid_profile.h). The rules are omcid_persona.h's; the personas are
 * DATA read at run time by omcid_library.c (build/personas.json -> /usr/share/omci-ng/personas.json, + the owner's local
 * profiles); what is in force of them — the base, the stack, the owner's rows — is resolved once per configuration
 * (omcid_profile.c) and read here. PURE tier.
 * OMCID-FIX(persona): stock2 has no persona; with no profile set every persona hook here is a no-op and the answer is the
 * default policy's (omcid_accept.c, OMCID-FIX(default accept)), refined by the stack in force when one applies. */
#include "omcid.h"
#include "omcid_persona.h"
#include "omcid_profile.h"
#include "omcid_library.h"
#include "omcid_table.h"
#include "omcid_asked.h"    /* omcid_asked_action_name: the ONE action vocabulary */
#include "omcid_oltreq.h"   /* W1079: the resource refusal's syslog line */
#include "../common/omng_ident.h"
#include "../common/omng_line.h"   /* TASKS #688: OMNG_LINE_DYING_GASP_NO_PERSONA */
#include "../config_onu/co_pure.h"
#include "str/str.h"
#include <string.h>
#include <stdio.h>

/* the RUNNING profile (omcid_profile_set keeps a copy) and what is derived from it once: the class facts a persona_attr row
 * of the owner's changes (one per class named), at stable addresses for the callers of omcid_persona_class_fact */
static struct omcid_profile g_run;
static bool g_have;
static struct omcid_lib_class g_merged[OMNG_PROW_MAX];
static u32 g_nmerged;
static char g_base_name[28];
#define RUN (g_have ? (const struct omcid_profile *)&g_run : NULL)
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

bool omcid_persona_automatic(const struct omcid_persona *p)
{
	return p && p->kind == OMCID_PK_DEVICE && p->nids && p->evidence != OMCID_PEV_PROVISIONAL;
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
		/* W1189 §1.2: only an AUTOMATIC device is the identity's (a provisional one is offered by name, never chosen) */
		const struct omcid_persona_id *hit = omcid_persona_automatic(&lib->p[i]) ? ids_hit(&lib->p[i], v, e) : NULL;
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

/* W1189 (R2): a STACK of the current library by name (gpon.onu.persona_stack, a device's `stack`), else NULL */
const struct omcid_persona *omcid_persona_stack_named(const char *name)
{
	const struct omcid_library *lib = omcid_library_current();
	for (u32 i = lib->ndev; name && name[0] && i < lib->n; i++)
		if (str_eq(lib->p[i].name, name))
			return &lib->p[i];
	return NULL;
}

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

/* ============================================================ THE RULES OVER A PROFILE (omcid_profile.h; W1189 §1.4 R5 / R6)
 * Pure functions of a resolved profile: the accessors below hand them the running one, the keys / the document / the export
 * (omcid_profile.c) any configuration's. A fact is read from each SOURCE that is in force for its kind (struct
 * omcid_profile.on: the base, its held twin, the stack, its held twin — in that order), the owner's rows first. */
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

const struct omcid_persona *omcid_prof_src(const struct omcid_profile *p, u32 src)
{
	if (!p)
		return NULL;
	switch (src) {
	case OMCID_PSRC_DEV:      return p->base;
	case OMCID_PSRC_DEV_HELD: return p->base ? p->base->held : NULL;
	case OMCID_PSRC_STK:      return p->stack;
	case OMCID_PSRC_STK_HELD: return p->stack ? p->stack->held : NULL;
	default:                  return NULL;
	}
}

bool omcid_prof_own_rule(const struct omcid_profile *p) { return p && p->accept != OMCID_PA_DEFAULT; }

/* false = the stock ONT lacks the class: an owner's persona_class row says so; else a class set in force is stated and the
 * class is outside it (and not one of its success classes), or an absent_classes list in force names it */
bool omcid_prof_known(const struct omcid_profile *p, u16 cls)
{
	bool set = false, in = false;
	if (!p)
		return true;
	for (u32 i = 0; i < p->ncls; i++)
		if (p->cls[i].cls == cls)
			return p->cls[i].access == OMNG_PA_PRESENT;   /* profile-mutant:class_row */
	for (u32 i = 0; i < OMCID_PSRC__N; i++) {
		const struct omcid_persona *q = omcid_prof_src(p, i);
		if (omcid_prof_on(p, OMCID_PF_ABSENT, i) && in_sorted(q->absent, q->nabsent, cls))
			return false;
		if (omcid_prof_on(p, OMCID_PF_KNOWN, i)) {
			set = true;
			in = in || in_sorted(q->known, q->nknown, cls);
		}
		if (omcid_prof_on(p, OMCID_PF_SUCCESS, i))
			in = in || in_sorted(q->success, q->nsuccess, cls);
	}
	return !set || in;   /* no class set stated: assume the stock ONT has it (the user's rule) */
}

const struct omcid_refusal_row *omcid_prof_refusal(const struct omcid_profile *p, u16 cls, u8 action)
{
	if (!p || action >= 32)
		return NULL;
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		for (u32 i = 0; omcid_prof_on(p, OMCID_PF_REFUSALS, s) && i < q->nrefusals; i++) {
			const struct omcid_refusal_row *r = &q->refusals[i];
			if (r->cls == cls && (r->actions & (1u << action)))
				return r;
		}
	}
	return NULL;
}

u8 omcid_profile_pact(u8 pact)
{
	static const u8 A[OMNG_PACT__N] = { OMCI_ACT_CREATE, OMCI_ACT_DELETE, OMCI_ACT_SET, OMCI_ACT_GET, OMCI_ACT_GET_NEXT,
					    OMCI_ACT_GET_CURRENT, OMCI_ACT_SET_TABLE, OMCI_ACT_TEST };
	return pact < OMNG_PACT__N ? A[pact] : 0xffu;
}

/* how specifically a fixed answer names a request: -1 = it does not match; else the instance's own row before the class-wide
 * one, and at each a row naming the request's attribute mask before one naming none (W1208) */
static int fixed_rank(bool any_inst, u16 rinst, u16 rmask, u16 inst, u16 mask)
{
	if ((!any_inst && rinst != inst) || (rmask && rmask != mask))
		return -1;
	return (any_inst ? 0 : 2) + (rmask ? 1 : 0);
}

bool omcid_prof_fixed(const struct omcid_profile *p, u16 cls, u8 action, u16 inst, u16 mask, u8 *result,
		      const struct omng_prow **row)
{
	const struct omng_prow *any = NULL;
	int best = -1;
	if (row)
		*row = NULL;
	if (!p)
		return false;
	/* the owner's rows first (R5), the most specific that matches */
	for (u32 i = 0; i < p->nanswer; i++) {
		const struct omng_prow *r = &p->answer[i];
		int k;
		if (r->cls != cls || omcid_profile_pact(r->action) != action)
			continue;
		k = fixed_rank(r->any_inst != 0, r->inst, r->mask, inst, mask);
		if (k > best) {
			best = k;
			any = r;
		}
	}
	if (any) {
		*result = any->result;
		if (row)
			*row = any;
		return true;
	}
	/* then the base's fixed answers, then the stack's */
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		const struct omcid_fixed_answer *fa = NULL;
		best = -1;
		for (u32 i = 0; omcid_prof_on(p, OMCID_PF_FIXED, s) && i < q->nfixed; i++) {
			const struct omcid_fixed_answer *f = &q->fixed[i];
			int k;
			if (f->cls != cls || f->action != action)
				continue;
			k = fixed_rank(f->any_inst, f->inst, f->mask, inst, mask);
			if (k > best) {
				best = k;
				fa = f;
			}
		}
		if (fa) {
			*result = fa->result;
			return true;
		}
	}
	return false;
}

const struct omcid_lib_class *omcid_prof_lib_class(const struct omcid_profile *p, u16 cls)
{
	for (u32 s = 0; p && s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		for (u32 i = 0; omcid_prof_on(p, OMCID_PF_CLASSES, s) && i < q->nclasses; i++)
			if (q->classes[i].cls.class_id == cls)
				return &q->classes[i];
	}
	return NULL;
}

const struct omcid_lib_class *omcid_prof_class_fact(const struct omcid_profile *p, u16 cls, struct omcid_lib_class *tmp)
{
	const struct omcid_lib_class *lc = omcid_prof_lib_class(p, cls);
	bool any = false;
	for (u32 i = 0; p && tmp && i < p->nattr; i++) {
		const struct omng_prow *r = &p->attr[i];
		u16 bit;
		if (r->cls != cls)
			continue;
		if (!any) {
			if (lc) {
				*tmp = *lc;
			} else {
				memset(tmp, 0, sizeof *tmp);
				tmp->cls.class_id = cls;   /* (cls.attrs NULL: a class omcid models — the resolver takes no other) */
				tmp->evidence = OMCID_PEV_PROVISIONAL;
			}
			any = true;
		}
		bit = (u16)(0x8000u >> (r->attr - 1u));
		switch (r->access) {                     /* profile-mutant:attr_row */
		case OMNG_PA_R:
			tmp->wr_off |= bit;
			tmp->wr_on &= (u16)~bit;
			break;
		case OMNG_PA_RW:
			tmp->wr_on |= bit;
			tmp->wr_off &= (u16)~bit;
			break;
		case OMNG_PA_ABSENT:
			tmp->absent |= bit;
			tmp->present &= (u16)~bit;
			break;
		default:
			tmp->present |= bit;
			tmp->absent &= (u16)~bit;
			break;
		}
	}
	return any ? tmp : lc;
}

const struct omcid_ext_len *omcid_prof_ext_len(const struct omcid_profile *p, u32 *n)
{
	for (u32 s = 0; p && s < OMCID_PSRC__N; s++)
		if (omcid_prof_on(p, OMCID_PF_EXT_LEN, s)) {
			const struct omcid_persona *q = omcid_prof_src(p, s);
			*n = q->next_len;
			return q->ext_len;
		}
	*n = 0;
	return NULL;
}

const char *omcid_profile_why_text(u8 why)
{
	static const char *const W[OMCID_PW__N] = {
		NULL, "provisional", "set aside", "shape not in force", "the device answers by its own rule",
		"the device states its own", "no class set is stated with it", "the answer rule is the owner's choice",
	};
	return why < OMCID_PW__N ? W[why] : NULL;
}

const char *omcid_profile_row_why(u8 why)
{
	static const char *const W[OMCID_RW__N] = {
		NULL, NULL, "there are more rows than the option holds", "an earlier row already names it",
		"the module does not model that class", "that class has no such attribute", "it is so already",
		"neither the device nor the stack states that fact", "that fact is not held back: it applies already",
		"a later row changes the same fact", "it changes nothing",
	};
	return why < OMCID_RW__N ? W[why] : NULL;
}

/* ============================================================================================ the running profile */
void omcid_profile_set(const struct omcid_profile *p)
{
	const char *name = p && p->base ? p->base->name : "";
	/* the same base (by name: a reloaded library holds it at another address) keeps its record */
	bool same = str_eq(name, g_base_name);
	g_have = p != NULL;
	if (p)
		g_run = *p;
	else
		memset(&g_run, 0, sizeof g_run);
	strlcpy(g_base_name, name, sizeof g_base_name);
	/* the class facts the owner's persona_attr rows change, once (one entry per class a row names) */
	g_nmerged = 0;
	for (u32 i = 0; g_have && i < g_run.nattr; i++) {
		u16 cls = g_run.attr[i].cls;
		bool seen = false;
		for (u32 k = 0; k < g_nmerged; k++)
			seen = seen || g_merged[k].cls.class_id == cls;
		if (!seen && g_nmerged < ARRAY_LEN(g_merged) && omcid_prof_class_fact(&g_run, cls, &g_merged[g_nmerged]))
			g_nmerged++;
	}
	if (!same)
		omcid_persona_record_reset();
}

const struct omcid_profile *omcid_profile_get(void) { return RUN; }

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

const struct omcid_persona *omcid_persona_get(void) { return g_have ? g_run.base : NULL; }

bool omcid_persona_shape_in_force(void) { return g_have && g_run.shape_device; }

u8 omcid_persona_accept(void) { return g_have ? g_run.accept : (u8)OMCID_PA_DEFAULT; }

bool omcid_persona_replaces_policy(void) { return omcid_prof_own_rule(RUN); }

bool omcid_persona_quirk(u32 q) { return g_have && (g_run.quirks & q) == q; }

/* W1164 (TASKS #745): G.988's extended answer lengths, the table in force when no persona states one (omcid_persona.h
 * ext_lengths). OMCID-FIX(ext lengths g988): stock2's msg_handle answers a refusal it makes itself (no class 4, no action 2, no
 * instance 5, an existing instance 7) with the result alone, a Create / Set / Get the 1 byte too (stock2 executed: omcid_exec_diff
 * on an extended feed, W1164); that is stock2's own (ma5671a_own states it) and no other stock ONT's evidence — G.988 Annex A's
 * extended set (ITU-T G.988 A.3, INFERENCE: from the standard's message layouts, no copy in the tree) answers every request with
 * its fixed header: Create 3 (result, attribute execution mask), Set 5 (result, optional-attribute and execution masks), Get /
 * Get current data 7 + values (result, attribute, optional-attribute and execution masks), Get next 3 + the table bytes, Get all
 * alarms / MIB upload 2 (the command count), Download section 2 (result, section number), Start / End software download 3 / 2
 * (result, window size - 1, the number of instances responding: 0 / result, that number: 0 — the image alone answers), every
 * other one 1 (the result). Huawei's table (11 HGU stacks, DATA)
 * is this one but for its Set and its two download answers; the Nokia ONT of nokiaOnu_extended (DATA) answers a Create and a
 * Set 1 */
#define A_(x) (1u << OMCI_ACT_##x)
static const struct omcid_ext_len g988_len[] = {
	{ A_(CREATE), 0, 3 },
	{ A_(SET), 0, 5 },
	{ A_(GET) | A_(GET_CURRENT), 0, 7 },
	{ A_(GET_NEXT), 0, 3 },
	{ A_(GET_ALL_ALARMS) | A_(MIB_UPLOAD) | A_(SW_DL_SECTION) | A_(SW_DL_END), 0, 2 },
	{ A_(SW_DL_START), 0, 3 },
	{ A_(DELETE) | A_(MIB_RESET) | A_(TEST) | A_(SW_ACTIVATE) | A_(SW_COMMIT) | A_(SYNC_TIME) | A_(REBOOT) | A_(SET_TABLE), 0, 1 },
};
#undef A_

/* TASKS #745 (W1163, W1164): an EXTENDED answer's content length as the stock ONT's stack builds it — the table in force
 * (omcid_prof_ext_len: the base's rows when it states them, else the stack's unless the profile answers by its own rule),
 * else G.988's. The values an answer carries (Get, Get current data, Get next) follow the header the row sizes; any other
 * answer is exactly the row's length; an answer no row of the table in force names keeps its length */
void omcid_persona_ext_shape(const struct omci_msg *m, struct omci_rsp *r)
{
	const struct omcid_ext_len *t;
	u32 n = 0;
	if (!m || !r || !m->extended || r->overflow)
		return;
	t = omcid_prof_ext_len(RUN, &n);
	if (!t || !n) {
		t = g988_len;
		n = (u32)ARRAY_LEN(g988_len);
	}
	for (u32 i = 0; i < n; i++) {
		const struct omcid_ext_len *x = &t[i];
		bool values = m->action == OMCI_ACT_GET || m->action == OMCI_ACT_GET_CURRENT || m->action == OMCI_ACT_GET_NEXT;
		if (!(x->actions & (1u << m->action)) ||
		    (x->results && (!r->clen || r->content[0] > 9u || !(x->results & (1u << r->content[0])))))
			continue;
		if (r->clen < x->len) {
			memset(r->content + r->clen, 0, x->len - r->clen);
			r->clen = x->len;
		} else if (!values) {
			r->clen = x->len;
		}
		return;
	}
}

/* the stock ONT's own facts about class cls: the library's entry in force (the base's first, then the stack's), with the
 * owner's persona_attr rows of that class laid over it (R5) */
const struct omcid_lib_class *omcid_persona_class_fact(u16 cls)
{
	for (u32 k = 0; k < g_nmerged; k++)
		if (g_merged[k].cls.class_id == cls)
			return &g_merged[k];
	return omcid_prof_lib_class(RUN, cls);
}

/* W1164: the OLT counts as the stack's own maker's while it is not identified (its OLT-G vendor id unset — zeros, or the four
 * spaces of the MIB template's OLT-G, which its update caches at the build and treats as unset too: a Huawei HGU's OLT type starts
 * Huawei, R020 OMCI_PRO_OltIdentifyInit @0x282f8) or names one of the stack's maker codes (Huawei's "HWTC",
 * OMCI_PRO_OltIdentifying131 @0x27b60) */
static bool olt_is_makers(const u8 v[4])
{
	const struct omcid_persona *s = g_have ? g_run.stack : NULL;
	char t[5];
	if (!v || !(v[0] | v[1] | v[2] | v[3]) || !memcmp(v, "    ", 4))
		return true;
	memcpy(t, v, 4);
	t[4] = 0;
	for (u32 k = 0; s && k < s->nprefixes; k++)
		if (str_eq(t, s->prefixes[k]))
			return true;
	return false;
}

static bool g_vref;   /* the frame being answered met an OEM value rule (the dispatcher takes it) */
bool omcid_persona_value_take(void)
{
	bool v = g_vref;
	g_vref = false;
	return v;
}

s16 omcid_persona_value_refusal(const struct me *me, const struct omci_msg *m, const u8 olt_vendor[4])
{
	const struct omcid_lib_class *lc = me && me->cls ? omcid_persona_class_fact(me->class_id) : NULL;
	u32 cur = 2;
	u16 mask;
	if (!lc || !lc->nrefuse || !m || m->content_len < 2)
		return -1;
	mask = get_be16(m->content);
	for (u8 n = 1; n <= 16; n++) {
		const struct me_attr *at = NULL;
		u32 v = 0;
		if (!(mask & (0x8000u >> (n - 1))))
			continue;
		for (u8 i = 0; i < me->cls->nattr; i++)
			if (me->cls->attrs[i].number == n)
				at = &me->cls->attrs[i];
		if (!at || cur + at->size > m->content_len)
			return -1;   /* the class's own answer (a short content, an attribute it lacks) */
		for (u8 i = 0; at->size <= 4u && i < at->size; i++)
			v = v << 8 | m->content[cur + i];
		for (u8 k = 0; at->size <= 4u && k < lc->nrefuse; k++) {
			const struct omcid_val_refusal *x = &lc->refuse[k];
			if (x->n == n && v >= x->min && v <= x->max && (!x->olt_maker || olt_is_makers(olt_vendor))) {
				g_vref = true;
				return x->result;
			}
		}
		cur += at->size;
	}
	return -1;
}

const struct omcid_persona_swimg *omcid_persona_swimage(u32 img)
{
	const struct omcid_persona *d = omcid_persona_get();
	return d && omcid_prof_on(RUN, OMCID_PF_SWIMG, OMCID_PSRC_DEV) && img < d->nswimg ? &d->swimg[img] : NULL;
}

u32 omcid_persona_readings(const struct omcid_persona_reading **out)
{
	const struct omcid_persona *d = omcid_prof_on(RUN, OMCID_PF_READINGS, OMCID_PSRC_DEV) ? omcid_persona_get() : NULL;
	if (out)
		*out = d ? d->readings : NULL;
	return d ? d->nreadings : 0;
}

/* ---------------------------------------------- W1091: the default policy's facts (the base's first, then the stack's) */
bool omcid_persona_known(u16 cls) { return omcid_prof_known(RUN, cls); }

const struct omcid_refusal_row *omcid_persona_refusal(u16 cls, u8 action) { return omcid_prof_refusal(RUN, cls, action); }

const struct omcid_lib_class *omcid_persona_layout(u16 cls) { return omcid_prof_lib_class(RUN, cls); }

bool omcid_persona_fixed(u16 cls, u8 action, u16 inst, u16 mask, u8 *result, const struct omng_prow **row)
{
	return omcid_prof_fixed(RUN, cls, action, inst, mask, result, row);
}

/* a TEMPLATE device's classes (R4): its own (never omcid's model classes) register whenever the device is in force; its
 * sinks — the model classes its template stores without driving — only while its template is the shape */
const struct me_class *omcid_persona_class(u16 class_id)
{
	const struct omcid_persona *d = omcid_persona_get();
	if (!d || !d->mib)
		return NULL;   /* only a TEMPLATE device registers classes of its own */
	for (u32 i = 0; omcid_prof_on(RUN, OMCID_PF_SINK, OMCID_PSRC_DEV) && i < d->nsink; i++)   /* profile-mutant:sink_shape */
		if (d->sink[i] == class_id) {
			const struct omcid_model_class *mc = omcid_model_find(class_id);
			return mc ? mc->fallback : NULL;
		}
	for (u32 s = OMCID_PSRC_DEV; s <= OMCID_PSRC_DEV_HELD; s++) {
		const struct omcid_persona *q = omcid_prof_src(RUN, s);
		for (u32 i = 0; omcid_prof_on(RUN, OMCID_PF_CLASSES, s) && i < q->nclasses; i++)
			if (q->classes[i].cls.class_id == class_id && q->classes[i].cls.attrs)
				return &q->classes[i].cls;
	}
	return NULL;
}

const struct me_class *omcid_persona_class_at(u32 i)
{
	const struct omcid_persona *d = omcid_persona_get();
	if (!d || !d->mib)
		return NULL;
	if (omcid_prof_on(RUN, OMCID_PF_SINK, OMCID_PSRC_DEV)) {
		if (i < d->nsink)
			return omcid_persona_class(d->sink[i]);
		i -= d->nsink;
	}
	/* the classes of its own (an entry about a modelled class - its access / absent attributes - registers nothing) */
	for (u32 s = OMCID_PSRC_DEV; s <= OMCID_PSRC_DEV_HELD; s++) {
		const struct omcid_persona *q = omcid_prof_src(RUN, s);
		for (u32 k = 0; omcid_prof_on(RUN, OMCID_PF_CLASSES, s) && k < q->nclasses; k++)
			if (q->classes[k].cls.attrs && i-- == 0)
				return &q->classes[k].cls;
	}
	return NULL;
}

bool omcid_persona_sink(u16 class_id) { return omcid_persona_class(class_id) != NULL; }

u16 omcid_persona_router(void)
{
	return omcid_prof_on(RUN, OMCID_PF_ROUTER, OMCID_PSRC_DEV) ? g_run.base->router_cls : 0;
}

/* TASKS #688: the Dying Gasp rule of the running profile (R3: the owner's gpon.onu.persona_dying_gasp, else the base's, else
 * the module's: on) */
bool omcid_persona_dying_gasp(void)
{
	return g_have ? g_run.dying_gasp : OMNG_LINE_DYING_GASP_NO_PERSONA;   /* persona-mutant:dying_gasp */
}

u32 omcid_persona_me_types(u8 *buf, u32 cap)
{
	const struct omcid_persona *d = omcid_prof_on(RUN, OMCID_PF_ME_TYPES, OMCID_PSRC_DEV) ? omcid_persona_get() : NULL;
	u32 n = 0;
	if (!d || !d->nme_types)
		return 0;
	for (u32 i = 0; i < d->nme_types && n + 2 <= cap; i++, n += 2)
		set_be16(buf + n, d->me_types[i]);
	return n;
}

/* ------------------------------------------------------------------------------------------------ the names */
const char *omcid_persona_advice_name(u8 kind)
{
	static const char *const n[OMCID_RA__N] = { "wan_vlan", "wan_proto", "dhcp_vendor_class", "dhcp_client_id",
						    "wan_mac_gateway", "igmp_version", "mtu" };
	return kind < OMCID_RA__N ? n[kind] : "";
}

const char *omcid_persona_fact_name(u8 kind)
{
	static const char *const n[OMCID_PF__N] = {
		"quirks", "known_classes", "absent_classes", "success_classes", "refusals", "fixed_answers", "classes", "ext_lengths",
		"sink_classes", "router_point", "sw_images", "test_readings", "me_types",
	};
	return kind < OMCID_PF__N ? n[kind] : "other";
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
	 * stands under a strict rule and under the default policy (only a promiscuous one answers 0, below) */
	cause = omcid_resource_cause();
	if (cause && r->content[0] != OMCI_MR_OK && r->content[0] != OMCI_MR_DEVICE_BUSY &&
	    r->content[0] != OMCI_MR_INSTANCE_EXISTS &&
	    (m->action == OMCI_ACT_CREATE || m->action == OMCI_ACT_DELETE || m->action == OMCI_ACT_SET ||
	     m->action == OMCI_ACT_SET_TABLE)) {
		refusal(m, r->content[0], cause);
		if (omcid_persona_accept() != OMCID_PA_PROMISC)
			return false;
	}
	if (!omcid_persona_replaces_policy()) {
		bool done = omcid_accept_answer(mib, m, r);   /* TASKS #689 (W1066): the default policy (omcid_accept.c) */
		/* TASKS #746: the store itself could not grow (the memory floor) — a resource refusal like any other */
		if (!done && !cause && (cause = omcid_resource_cause()) != OMCID_RES_NONE)
			refusal(m, r->content[0], cause);
		return done;
	}
	if (omcid_persona_accept() != OMCID_PA_PROMISC)
		return false;
	if (m->class_id == 332u)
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
	if (g_have && m && dropped)
		note(m, OMCI_MR_ATTR_FAILED);   /* the attributes omcid's own answer would have failed (9 or 1) */
}

u16 omcid_persona_get_mask(const struct mib *mib, const struct me *me, u16 mask)
{
	u16 keep = 0, valid, nsup;
	if (omcid_persona_accept() != OMCID_PA_PROMISC || !me || !me->cls)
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
	for (u32 s = OMCID_PSRC_DEV; s <= OMCID_PSRC_DEV_HELD; s++) {
		const struct omcid_persona *q = omcid_prof_src(RUN, s);
		for (u32 i = 0; omcid_prof_on(RUN, OMCID_PF_CLASSES, s) && i < q->ngets; i++) {
			const struct omcid_persona_get *g = &q->gets[i];
			if (g->cls != me->class_id)
				continue;
			for (u8 k = 0; k < me->cls->nattr; k++)
				if (me->cls->attrs[k].number == g->attr && me->cls->attrs[k].size == g->len)
					memcpy(tmp.data + me->cls->attrs[k].offset, g->v, g->len);
		}
	}
	return me->cls->tbl ? omci_tbl_get(ctx, mib, &tmp, req, rsp) : omci_generic_get(ctx, mib, &tmp, req, rsp);
}

/* --------------------------------------------------------------------------------------------- the owner's view */
/* the record's members of the status document's `persona` (omcid_profile.c renders the rest): every request omcid answered
 * success without doing it (the promiscuous rule, or the default policy's) and every write the module drives and could not
 * fit. The action words are the ledger's (omcid_asked_action_name: ONE vocabulary, ../common/omng_prof_rows.h) */
void omcid_persona_record_render(const struct omcid_rb_ops *rb)
{
	rb->u32(rb->u, "accepted_unapplied", g_total);
	rb->array_open(rb->u, "accepted");
	for (u32 i = 0; i < g_nnote; i++) {
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", g_note[i].cls);
		rb->u32(rb->u, "instance", g_note[i].inst);
		rb->str(rb->u, "action", omcid_asked_action_name(g_note[i].action));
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
		rb->str(rb->u, "action", omcid_asked_action_name(g_ref[i].action));
		rb->u32(rb->u, "result", g_ref[i].result);
		rb->str(rb->u, "cause", cause_name(g_ref[i].cause));
		rb->u32(rb->u, "count", g_ref[i].count);
		rb->u32(rb->u, "last_s", g_ref[i].last_s);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
}
