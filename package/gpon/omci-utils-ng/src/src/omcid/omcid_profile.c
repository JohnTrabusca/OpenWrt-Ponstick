/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_profile.c — THE PROFILE IN FORCE (TASKS #734; the build spec W1189 §1.4 the rules R0-R7, §1.5 the document, §1.7
 * the export; omcid_profile.h; STATUS_SCHEMA.md §24). PURE tier.
 *
 * FOUR PARTS, one resolved struct (struct omcid_profile, inside struct omcid_cfg):
 *   THE RESOLVER   omcid_profile_resolve (R1, R2, the owner's rows, R5, R6) and omcid_profile_finish (R4's shape-bound facts,
 *                  the keys) — called by omcid_cfg_resolve (omcid_config.c), which resolves the scalars (R3) and the shape
 *                  (R4) between the two. The answer rules read the result through omcid_persona.c's accessors.
 *   THE KEYS       persona.key / model_key / base.key (below).
 *   THE DOCUMENT   omcid_profile_render: omcid.json `persona`, version 2 — computed from the resolved profile, never from
 *                  the options again; and omcid_profile_library_render: /var/run/omci-ng/library.json, the picker's list.
 *   THE EXPORT     omcid_profile_export: the profile as ONE device entry of the library's schema, every owner's change
 *                  folded in (W1189 §1.7).
 *
 * WHAT THE DOCUMENT'S WORDS MEAN
 *   from   owner   the option is set and taken (a command-line -o / -i is the owner's too)
 *          device  the base gives it (its label_values sample, omcc, tm_option, ident_pad, cp_hw_ver_sync, iop_mask, its ME 7
 *                  picture, its template)
 *          stack   the stack in force gives it (its OMCC version)
 *          module  none of them: the module's own. Where only the RUNNING module knows that value — the EEPROM's vendor id,
 *                  equipment id and version, the boot loader's software versions, the template's traffic management option —
 *                  `value` is null: the configuration does not hold it
 *   base   what R3 gives WITHOUT the owner's option: the device's own value of the field, else the stack's, else the
 *          module's where the configuration knows it (the page's placeholder and its undo preview)
 *   a change's state   applied (it is what the OLT gets) · same (equal to `base`: not counted) · refused (not a value the field
 *          takes: named, the next layer applies) · unused (valid, and not read under the profile in force: why says so)
 * THE KEYS: the first 16 hex digits of a SHA-256 over a canonical byte stream — every item a tag byte, a 32-bit big-endian
 * length and its bytes, numbers big-endian, so the host and the unit give one key.
 *   key        what the OLT sees, RESOLVED: every presented row (its id, then its bytes or text; "the module's own" where the
 *              value is not the configuration's), the shape (a device's own template by its TEXT's digest, any /etc/mibs
 *              template by its name; the transforms), accept, the Dying Gasp rule and the EFFECTIVE answer facts — the quirks
 *              in force, the class set as omcid_prof_known answers it, every class fact as omcid_prof_class_fact gives it, the
 *              fixed answers in the order they answer, the refusal rows, the extended lengths, the shape facts in force.
 *              Never a name, a `from`, an evidence grade or WHO states a fact (the owner's row, the base, the stack): two
 *              profiles that present the same values and answer by the same facts have one key — so an export, which folds
 *              the owner's changes into its device entry, resolves to the key it was made from (W1189 §5 T1)
 *   model_key  the same without the label rows (equal for two units of one profile)
 *   base.key   the device entry's own content (its samples, template, scalars and every fact it carries, applied or not)
 * A command-line -o / -i (a tinkerer's start; the init script gives none) is outside the configuration: its value is not in
 * the keys (the row reads "the module's own" there), and it is shown by the document, which gets the parsed options.
 */
#include "omcid.h"
#include "omcid_profile.h"
#include "omcid_config.h"
#include "omcid_persona.h"
#include "omcid_library.h"
#include "omcid_asked.h"            /* omcid_asked_action_name: the ONE action vocabulary */
#include "omcid_reload.h"           /* W1230: the draft's plan is the reload's own (omcid_rl_plan) */
#include "../common/omng_draft.h"   /* W1230: the profile draft */
#include "omcid_equip.h"            /* OMCID_OMCC_DEFAULT */
#include "omcid_rbjson.h"           /* the export as JSON text */
#include "../common/profile_fields.h"
#include "../common/omng_ident.h"
#include "../common/omng_line.h"    /* OMNG_LINE_DYING_GASP_NO_PERSONA */
#include "../common/gpon_keys.h"
#include "../config_onu/co_pure.h"   /* co_omcc_known: the versions omcid presents as configured */
#include "sha256/sha256.h"
#include "str/str.h"
#include "parse/parse.h"
#include <stddef.h>
#include <string.h>
#include <stdio.h>

_Static_assert((int)OMCID_PV_VENDOR == (int)OMCID_PL_VENDOR && (int)OMCID_PV_EQUIP == (int)OMCID_PL_EQUIP &&
	       (int)OMCID_PV_VERSION == (int)OMCID_PL_VERSION &&
	       (int)OMCID_PV_SW0 == (int)OMCID_PL_SW0 && (int)OMCID_PV_SW1 == (int)OMCID_PL_SW1, "the label rows are the label samples, in order");

static const char *const BY_W[] = { "owner", "device", "stack", "module" };
static const char *const ST_W[] = { "applied", "same", "refused", "unused" };
static const char *const ACC_W[] = { "strict", "promiscuous", "default" };   /* OMCID_PA_* */
static const char *ev_word(u8 e) { return e == OMCID_PEV_MODEL ? "model" : e == OMCID_PEV_MAKER ? "maker" : "provisional"; }

/* W1208: what a device's evidence was confirmed from — [firmware, recording] in that order, the words it states; null for no
 * device, a local profile (made on this module) or an entry that states none */
static void evfrom_render(const struct omcid_rb_ops *rb, const char *key, const struct omcid_persona *d)
{
	const char *w;
	u32 bit;
	if (!d || d->local || !d->evidence_from) {
		rb->null(rb->u, key);
		return;
	}
	rb->array_open(rb->u, key);
	for (u32 i = 0; (w = omcid_library_evfrom_word(i, &bit)) != NULL; i++)
		if (d->evidence_from & bit)
			rb->str(rb->u, NULL, w);
	rb->array_close(rb->u);
}

/* the five row options, by enum omng_prow_kind, and the field (PROFILE_FIELDS' id) each is the home of */
static const char *const ROW_UCI[5] = { "gpon.onu.persona_quirk", "gpon.onu.persona_answer", "gpon.onu.persona_attr",
					"gpon.onu.persona_class", "gpon.onu.persona_fact" };
/* a fact word of the row grammar (omng_prow_fact_words(), in its order) -> its OMCID_PF_* kind; -1 = omcc, a scalar */
static const s8 FACT_KIND[] = { OMCID_PF_KNOWN, OMCID_PF_SUCCESS, OMCID_PF_ABSENT, OMCID_PF_REFUSALS, OMCID_PF_FIXED,
				OMCID_PF_CLASSES, OMCID_PF_QUIRKS, OMCID_PF_EXT_LEN, -1 };
#define FACT_WORDS ((u32)ARRAY_LEN(FACT_KIND))
#define FACT_OMCC  (FACT_WORDS - 1u)

static const char *base_of(const char *p)
{
	const char *s = p ? strrchr(p, '/') : NULL;
	return s ? s + 1 : (p ? p : "");
}

/* =================================================================================================== THE RESOLVER */
/* q states the fact `kind` (a fact it does not state is neither in force nor listed) */
static bool stated(const struct omcid_persona *q, u8 kind)
{
	switch (kind) {
	case OMCID_PF_QUIRKS:   return q->quirks_set;
	case OMCID_PF_KNOWN:    return q->nknown != 0;
	case OMCID_PF_ABSENT:   return q->nabsent != 0;
	case OMCID_PF_SUCCESS:  return q->nsuccess != 0;
	case OMCID_PF_REFUSALS: return q->nrefusals != 0;
	case OMCID_PF_FIXED:    return q->nfixed != 0;
	case OMCID_PF_CLASSES:  return q->nclasses != 0;
	case OMCID_PF_EXT_LEN:  return q->next_len != 0;
	case OMCID_PF_SINK:     return q->nsink != 0;
	case OMCID_PF_ROUTER:   return q->router_cls != 0;
	case OMCID_PF_SWIMG:    return q->nswimg != 0;
	case OMCID_PF_READINGS: return q->nreadings != 0;
	case OMCID_PF_ME_TYPES: return q->nme_types != 0;
	default:                return false;
	}
}

static void fact_off(struct omcid_profile *p, u32 src, u8 kind, u8 why)
{
	if (p->on[kind] >> src & 1u) {
		p->on[kind] &= (u8)~(1u << src);
		p->why[src][kind] = why;
	}
}

static bool by_name(const struct omcid_profile *p) { return p->base && p->base_by == OMCID_BASE_OWNER; }

/* the next item of a row option's text (blank-separated) into item; false past the last */
static bool item_next(const char **s, char *item, u32 cap)
{
	const char *q = *s, *e;
	while (*q == ' ')
		q++;
	if (!*q)
		return false;
	e = q;
	while (*e && *e != ' ')
		e++;
	if ((u32)(e - q) >= cap) {
		memcpy(item, q, cap - 1u);
		item[cap - 1u] = 0;
	} else {
		memcpy(item, q, (size_t)(e - q));
		item[e - q] = 0;
	}
	*s = e;
	return true;
}

static void row_set(struct omcid_prof_rows *l, u32 i, u8 state, u8 why)
{
	l->state[i] = state;
	l->why[i] = why;
}

/* the parsed rows of ONE option: fn judges each row the grammar takes (the item's index, the row) */
typedef void (*row_fn)(struct omcid_profile *p, void *u, u32 i, const struct omng_prow *r);
static void rows_walk(struct omcid_profile *p, const char *text, enum omng_prow_kind kind, row_fn fn, void *u)
{
	struct omcid_prof_rows *l = &p->rows[kind];
	const struct gpon_key_form *f = gk_form(ROW_UCI[kind]);
	u32 max = f ? gk_list_max(f) : OMNG_PROW_MAX;
	char item[48];
	if (!max || max > OMNG_PROW_MAX)
		max = OMNG_PROW_MAX;
	memset(l, 0, sizeof *l);
	while (item_next(&text, item, sizeof item)) {
		struct omng_prow r;
		if (l->n >= max) {
			l->over = true;   /* (the rest is refused together: named once) */
			break;
		}
		if (!omng_prow_parse(kind, item, &r, NULL, 0))
			row_set(l, l->n, OMCID_CS_REFUSED, OMCID_RW_GRAMMAR);
		else
			fn(p, u, l->n, &r);
		l->n++;
	}
}

/* ---- gpon.onu.persona_fact (R6): the switches, first row of a (scope, fact) wins ---- */
struct fsw { u8 sw[2][FACT_WORDS]; bool seen[2][FACT_WORDS]; };   /* sw: 0 none, 1 '+' (apply), 2 '-' (set aside) */

static bool fact_states(const struct omcid_persona *q, u32 word)
{
	if (!q)
		return false;
	return FACT_KIND[word] < 0 ? q->omcc >= 0 : stated(q, (u8)FACT_KIND[word]);
}

static void fact_row(struct omcid_profile *p, void *u, u32 i, const struct omng_prow *r)
{
	struct fsw *f = u;
	struct omcid_prof_rows *l = &p->rows[OMNG_PROW_FACT];
	const struct omcid_persona *main_ = r->scope == OMNG_PS_DEVICE ? p->base : p->stack;
	bool m = fact_states(main_, r->word), h = fact_states(main_ ? main_->held : NULL, r->word);
	bool held_applies = r->scope == OMNG_PS_DEVICE && by_name(p);   /* R6: a base chosen by name applies its held facts */
	if (r->word >= FACT_WORDS || f->seen[r->scope][r->word]) {
		row_set(l, i, OMCID_CS_REFUSED, OMCID_RW_TWICE);
		return;
	}
	f->seen[r->scope][r->word] = true;
	if (!m && !h) {
		row_set(l, i, OMCID_CS_UNUSED, OMCID_RW_NOT_STATED);
	} else if (r->on) {
		if (!h)
			row_set(l, i, OMCID_CS_SAME, OMCID_RW_NOT_HELD);
		else if (held_applies)
			row_set(l, i, OMCID_CS_SAME, OMCID_RW_ALREADY);
		else
			f->sw[r->scope][r->word] = 1;
	} else {
		if (!m && !held_applies)
			row_set(l, i, OMCID_CS_SAME, OMCID_RW_ALREADY);   /* held back already: nothing to set aside */
		else
			f->sw[r->scope][r->word] = 2;
	}
}

/* ---- gpon.onu.persona_quirk (R5): + adds, - removes, over the quirks the base / the stack give ---- */
struct qsw { u32 seen; };
static void quirk_row(struct omcid_profile *p, void *u, u32 i, const struct omng_prow *r)
{
	struct qsw *q = u;
	struct omcid_prof_rows *l = &p->rows[OMNG_PROW_QUIRK];
	u32 bit = 0;
	if (!omcid_library_quirk_word(r->word, &bit) || (q->seen & bit)) {
		row_set(l, i, OMCID_CS_REFUSED, OMCID_RW_TWICE);
		return;
	}
	q->seen |= bit;
	if (((p->quirks & bit) != 0) == (r->on != 0)) {
		row_set(l, i, OMCID_CS_SAME, OMCID_RW_ALREADY);
		return;
	}
	if (r->on)
		p->quirks |= bit;      /* profile-mutant:quirk_row */
	else
		p->quirks &= ~bit;
}

/* ---- gpon.onu.persona_answer (R5): a fixed answer, before every other path ---- */
static void answer_row(struct omcid_profile *p, void *u, u32 i, const struct omng_prow *r)
{
	(void)u;
	for (u32 k = 0; k < p->nanswer; k++)
		if (p->answer[k].cls == r->cls && p->answer[k].action == r->action && p->answer[k].any_inst == r->any_inst &&
		    p->answer[k].inst == r->inst && p->answer[k].mask == r->mask) {
			row_set(&p->rows[OMNG_PROW_ANSWER], i, OMCID_CS_REFUSED, OMCID_RW_TWICE);
			return;
		}
	p->answer[p->nanswer++] = *r;
}

/* ---- gpon.onu.persona_attr (R5): the access / presence of one attribute of a class omcid models ---- */
static void attr_row(struct omcid_profile *p, void *u, u32 i, const struct omng_prow *r)
{
	struct omcid_prof_rows *l = &p->rows[OMNG_PROW_ATTR];
	const struct omcid_model_class *mc = omcid_model_find(r->cls);
	const struct omcid_model_attr *ma = mc ? omcid_model_attr(mc, r->attr) : NULL;
	const struct omcid_lib_class *lc = omcid_prof_lib_class(p, r->cls);
	u16 bit = (u16)(0x8000u >> (r->attr - 1u));
	bool access = r->access == OMNG_PA_R || r->access == OMNG_PA_RW, same;
	(void)u;
	if (!mc || !mc->fallback || (lc && lc->cls.attrs)) {
		row_set(l, i, OMCID_CS_REFUSED, OMCID_RW_NO_CLASS);   /* what only omcid can judge: named, costs no other row */
		return;
	}
	if (!ma) {
		row_set(l, i, OMCID_CS_REFUSED, OMCID_RW_NO_ATTR);
		return;
	}
	for (u32 k = 0; k < p->nattr; k++) {
		bool ka = p->attr[k].access == OMNG_PA_R || p->attr[k].access == OMNG_PA_RW;
		if (p->attr[k].cls == r->cls && p->attr[k].attr == r->attr && ka == access) {
			row_set(l, i, OMCID_CS_REFUSED, OMCID_RW_TWICE);
			return;
		}
	}
	if (access) {
		bool wr = (ma->prop & OMCID_AP_WR) != 0;
		if (lc)
			wr = (wr || (lc->wr_on & bit)) && !(lc->wr_off & bit);
		same = wr == (r->access == OMNG_PA_RW);
	} else {
		same = lc && ((r->access == OMNG_PA_ABSENT ? lc->absent : lc->present) & bit);
	}
	if (same) {
		row_set(l, i, OMCID_CS_SAME, OMCID_RW_ALREADY);
		return;
	}
	p->attr[p->nattr++] = *r;
}

/* ---- gpon.onu.persona_class (R5): a class the stock ONT lacks / has, whatever the class sets say ---- */
static void class_row(struct omcid_profile *p, void *u, u32 i, const struct omng_prow *r)
{
	struct omcid_prof_rows *l = &p->rows[OMNG_PROW_CLASS];
	bool *read = u, known;
	for (u32 k = 0; k < p->ncls; k++)
		if (p->cls[k].cls == r->cls) {
			row_set(l, i, OMCID_CS_REFUSED, OMCID_RW_TWICE);
			return;
		}
	if (!*read) {
		row_set(l, i, OMCID_CS_UNUSED, OMCID_RW_NO_EFFECT);   /* an own rule without unknown_class_4 reads no class set */
		return;
	}
	known = omcid_prof_known(p, r->cls);
	if (known == (r->access == OMNG_PA_PRESENT)) {
		row_set(l, i, OMCID_CS_SAME, OMCID_RW_ALREADY);
		return;
	}
	p->cls[p->ncls++] = *r;
}

/* the rules R5 / R6 over the base and the stack p names, with the owner's changes c (NULL = none) */
static void prof_core(struct omcid_profile *p, const struct omcid_prof_opts *c)
{
	const struct omcid_persona *d = p->base;
	struct fsw fs;
	struct qsw qs = { 0 };
	bool own, devq, dev_set, dev_ext, read_set;
	u8 rule_why;
	memset(&fs, 0, sizeof fs);
	memset(p->on, 0, sizeof p->on);
	memset(p->why, 0, sizeof p->why);
	memset(p->rows, 0, sizeof p->rows);
	p->nanswer = p->nattr = p->ncls = 0;
	/* R3: the answer rule and the Dying Gasp rule — the owner's option, else the base's, else the module's */
	p->accept = OMCID_PA_DEFAULT;
	p->accept_from = OMCID_BY_MODULE;
	p->dying_gasp = OMNG_LINE_DYING_GASP_NO_PERSONA;
	p->dying_gasp_from = OMCID_BY_MODULE;
	if (d && d->accept_set) {
		p->accept = d->accept;
		p->accept_from = OMCID_BY_DEVICE;
	}
	if (d && d->dying_gasp_set) {
		p->dying_gasp = d->dying_gasp;
		p->dying_gasp_from = OMCID_BY_DEVICE;
	}
	if (c && c->accept && c->accept[0] && gk_check("gpon.onu.persona_accept", c->accept, NULL, NULL, NULL, 0) == GK_OK) {
		p->accept = str_eq(c->accept, "strict") ? OMCID_PA_STRICT : str_eq(c->accept, "promiscuous") ? OMCID_PA_PROMISC :
			    OMCID_PA_DEFAULT;   /* profile-mutant:accept_owner */
		p->accept_from = OMCID_BY_OWNER;
	}
	if (c && c->dying_gasp && c->dying_gasp[0] &&
	    gk_check("gpon.onu.persona_dying_gasp", c->dying_gasp, NULL, NULL, NULL, 0) == GK_OK) {
		p->dying_gasp = str_eq(c->dying_gasp, "1");
		p->dying_gasp_from = OMCID_BY_OWNER;
	}
	own = omcid_prof_own_rule(p);
	rule_why = p->accept_from == OMCID_BY_OWNER ? OMCID_PW_OWNER_RULE : OMCID_PW_OWN_RULE;
	/* R6: the owner's fact switches, then which stated fact of which source is in force */
	if (c && c->rows[OMNG_PROW_FACT])
		rows_walk(p, c->rows[OMNG_PROW_FACT], OMNG_PROW_FACT, fact_row, &fs);
	p->omcc_off[0] = fs.sw[OMNG_PS_DEVICE][FACT_OMCC] == 2;
	p->omcc_off[1] = fs.sw[OMNG_PS_STACK][FACT_OMCC] == 2;
	p->omcc_held = fs.sw[OMNG_PS_STACK][FACT_OMCC] == 1;
	for (u32 src = 0; src < OMCID_PSRC__N; src++) {
		const struct omcid_persona *q = omcid_prof_src(p, src);
		bool dev = src <= OMCID_PSRC_DEV_HELD, held = src == OMCID_PSRC_DEV_HELD || src == OMCID_PSRC_STK_HELD;
		for (u8 kind = 0; q && kind < OMCID_PF__N; kind++) {
			u8 sw = 0;
			if (!stated(q, kind))
				continue;
			for (u32 w = 0; w < FACT_WORDS; w++)
				if (FACT_KIND[w] == (s8)kind)
					sw = fs.sw[dev ? OMNG_PS_DEVICE : OMNG_PS_STACK][w];
			if (sw == 2)
				p->why[src][kind] = OMCID_PW_ASIDE;
			else if (held && !(dev && by_name(p)) && sw != 1)   /* profile-mutant:provisional */
				p->why[src][kind] = OMCID_PW_PROVISIONAL;
			else
				p->on[kind] |= (u8)(1u << src);
		}
	}
	/* R5, the quirks: the base's when it states any or the profile answers by its own rule, else the stack's */
	devq = omcid_prof_on(p, OMCID_PF_QUIRKS, OMCID_PSRC_DEV) || omcid_prof_on(p, OMCID_PF_QUIRKS, OMCID_PSRC_DEV_HELD);
	for (u32 src = OMCID_PSRC_STK; src <= OMCID_PSRC_STK_HELD; src++)
		if (own || devq)   /* profile-mutant:quirk_layers */
			fact_off(p, src, OMCID_PF_QUIRKS, own ? rule_why : OMCID_PW_OWN_FACT);
	p->quirks = 0;
	p->quirks_src = OMCID_PSRC__N;
	for (u32 src = 0; src < OMCID_PSRC__N; src++)
		if (omcid_prof_on(p, OMCID_PF_QUIRKS, src)) {
			p->quirks |= omcid_prof_src(p, src)->quirks;
			if (p->quirks_src == OMCID_PSRC__N)
				p->quirks_src = (u8)src;
		}
	if (c && c->rows[OMNG_PROW_QUIRK])
		rows_walk(p, c->rows[OMNG_PROW_QUIRK], OMNG_PROW_QUIRK, quirk_row, &qs);
	/* the class set: the base's when it states one (a known set, or the classes it lacks), else the stack's; the success
	 * classes ride with the known set of their own scope; an own rule reads the set only through the quirk unknown_class_4 */
	dev_set = false;
	for (u32 src = OMCID_PSRC_DEV; src <= OMCID_PSRC_DEV_HELD; src++)
		dev_set = dev_set || omcid_prof_on(p, OMCID_PF_KNOWN, src) || omcid_prof_on(p, OMCID_PF_ABSENT, src);
	for (u32 src = OMCID_PSRC_STK; dev_set && src <= OMCID_PSRC_STK_HELD; src++) {
		fact_off(p, src, OMCID_PF_KNOWN, OMCID_PW_OWN_FACT);
		fact_off(p, src, OMCID_PF_ABSENT, OMCID_PW_OWN_FACT);
		fact_off(p, src, OMCID_PF_SUCCESS, OMCID_PW_OWN_FACT);
	}
	for (u32 sc = 0; sc < 2; sc++) {
		u32 a = sc ? OMCID_PSRC_STK : OMCID_PSRC_DEV;
		if (!omcid_prof_on(p, OMCID_PF_KNOWN, a) && !omcid_prof_on(p, OMCID_PF_KNOWN, a + 1u)) {
			fact_off(p, a, OMCID_PF_SUCCESS, OMCID_PW_NO_SET);
			fact_off(p, a + 1u, OMCID_PF_SUCCESS, OMCID_PW_NO_SET);
		}
	}
	read_set = !own || (p->quirks & OMCID_PQ_UNKNOWN_CLASS_4);
	for (u32 src = 0; src < OMCID_PSRC__N; src++) {
		bool stk = src >= OMCID_PSRC_STK;
		if (!read_set) {
			fact_off(p, src, OMCID_PF_KNOWN, rule_why);
			fact_off(p, src, OMCID_PF_ABSENT, rule_why);
			fact_off(p, src, OMCID_PF_SUCCESS, rule_why);
		}
		/* the refusal rows are the default policy's alone; an own rule shuts the stack's fixed answers and class facts out */
		if (own) {
			fact_off(p, src, OMCID_PF_REFUSALS, rule_why);
			if (stk) {   /* profile-mutant:own_rule_stack */
				fact_off(p, src, OMCID_PF_FIXED, rule_why);
				fact_off(p, src, OMCID_PF_CLASSES, rule_why);
			}
		}
	}
	/* the extended lengths: the base's rows when it states them or the profile answers by its own rule, else the stack's */
	dev_ext = omcid_prof_on(p, OMCID_PF_EXT_LEN, OMCID_PSRC_DEV) || omcid_prof_on(p, OMCID_PF_EXT_LEN, OMCID_PSRC_DEV_HELD);
	for (u32 src = OMCID_PSRC_STK; src <= OMCID_PSRC_STK_HELD; src++)
		if (own || dev_ext)
			fact_off(p, src, OMCID_PF_EXT_LEN, own ? rule_why : OMCID_PW_OWN_FACT);
	/* the owner's answer, attribute and class rows, judged against the facts in force */
	if (c && c->rows[OMNG_PROW_ANSWER])
		rows_walk(p, c->rows[OMNG_PROW_ANSWER], OMNG_PROW_ANSWER, answer_row, NULL);
	if (c && c->rows[OMNG_PROW_ATTR])
		rows_walk(p, c->rows[OMNG_PROW_ATTR], OMNG_PROW_ATTR, attr_row, NULL);
	if (c && c->rows[OMNG_PROW_CLASS])
		rows_walk(p, c->rows[OMNG_PROW_CLASS], OMNG_PROW_CLASS, class_row, &read_set);
}

/* R4's shape-bound facts: the base's sinks and router point apply only while its own template is the shape */
static void prof_shape(struct omcid_profile *p)
{
	if (p->shape_device)
		return;
	fact_off(p, OMCID_PSRC_DEV, OMCID_PF_SINK, OMCID_PW_SHAPE);
	fact_off(p, OMCID_PSRC_DEV, OMCID_PF_ROUTER, OMCID_PW_SHAPE);
}

static void keys_build(struct omcid_profile *p, const struct omcid_cfg *c);

void omcid_profile_of(struct omcid_profile *p, const struct omcid_persona *d, const struct omcid_persona *s, bool named,
		      const struct omcid_prof_opts *own)
{
	memset(p, 0, sizeof *p);
	p->base = d;
	p->stack = s;
	p->base_by = !d ? OMCID_BASE_NONE : named ? OMCID_BASE_OWNER : OMCID_BASE_IDENTITY;
	p->stack_by = s ? OMCID_STK_SERIAL : OMCID_STK_NONE;
	p->idmatch = -1;
	for (u32 i = 0; i < OMCID_PV__N; i++)
		p->from[i] = OMCID_BY_MODULE;
	p->shape_from = d && d->mib ? OMCID_BY_DEVICE : OMCID_BY_MODULE;
	p->shape_device = d && d->mib;
	prof_core(p, own);
	prof_shape(p);
}

/* the validator's lists: this library's own device and stack names (gpon_keys.c gk_check takes no other) */
static void names_set(const struct omcid_library *lib)
{
	static char dn[GK_PERSONA_LIST_MAX], sn[GK_PSTACK_LIST_MAX];
	strbuf db, sb;
	sb_init(&db, dn, sizeof dn);
	sb_init(&sb, sn, sizeof sn);
	for (u32 i = 0; lib && i < lib->ndev; i++)
		sb_printf(&db, i ? "|%s" : "%s", lib->p[i].name);
	for (u32 i = lib ? lib->ndev : 0; lib && i < lib->n; i++)
		sb_printf(&sb, i > lib->ndev ? "|%s" : "%s", lib->p[i].name);
	(void)gk_persona_devices_set(sb_ok(&db) && db.len ? dn : NULL);
	(void)gk_persona_stacks_set(sb_ok(&sb) && sb.len ? sn : NULL);
}

void omcid_profile_resolve(struct omcid_cfg *c, const struct omcid_cfg_io *io)
{
	struct omcid_profile *p = &c->prof;
	const struct omcid_persona *d, *s = NULL;
	(void)io;   /* (every option was read by omcid_cfg_resolve: the profile reads none itself) */
	memset(p, 0, sizeof *p);
	for (u32 i = 0; i < OMCID_PV__N; i++)
		p->from[i] = OMCID_BY_MODULE;
	p->shape_from = OMCID_BY_MODULE;
	names_set(c->lib);
	/* R1: the base. Empty / auto = the device the configured identity names (an AUTOMATIC one: omcid_persona_match_id);
	 * generic = none; a device's name = that device, whatever the identity says. THE validator decides (gpon_keys.c gk_check
	 * over this library's names): a name it refuses is NAMED (base_bad: a log line, omcid.json persona.base.option.rejected,
	 * the reload's refusal) and the automatic choice runs — it never costs another value (W1023) */
	p->matched = omcid_persona_match_id(c->vendor_id, c->equipment_id, &p->matched_id);
	d = p->matched;
	p->base_by = d ? OMCID_BASE_IDENTITY : OMCID_BASE_NONE;
	if (c->persona_opt[0] && !str_eq(c->persona_opt, "auto")) {
		if (gk_check("gpon.onu.persona", c->persona_opt, NULL, NULL, NULL, 0) != GK_OK) {
			p->base_bad = true;
		} else if (str_eq(c->persona_opt, "generic")) {
			d = NULL;
			p->generic = true;
			p->base_by = OMCID_BASE_OWNER;
		} else {
			d = omcid_persona_device(c->persona_opt);   /* (the validator took only this library's names) */
			p->base_by = d ? OMCID_BASE_OWNER : OMCID_BASE_NONE;   /* profile-mutant:base_owner */
		}
	}
	p->base = d;
	p->idmatch = (s8)omcid_persona_ids_match(d, c->vendor_id, c->equipment_id);
	/* R2: the stack — the owner's gpon.onu.persona_stack, else the base's own (`stack`), else the one whose prefixes hold the
	 * maker code of the serial in use (the serial stays a credential: only its code is kept), else none */
	if (c->persona_stack[0]) {
		if (gk_check("gpon.onu.persona_stack", c->persona_stack, NULL, NULL, NULL, 0) == GK_OK &&
		    (s = omcid_persona_stack_named(c->persona_stack)) != NULL)
			p->stack_by = OMCID_STK_OWNER;
		else
			p->stack_bad = true;
	}
	if (!s && d && d->stack_name && (s = omcid_persona_stack_named(d->stack_name)) != NULL)   /* profile-mutant:stack_layers */
		p->stack_by = OMCID_STK_DEVICE;
	if (!s && (s = omcid_persona_stack_of(c->serial_prefix)) != NULL)
		p->stack_by = OMCID_STK_SERIAL;
	p->stack = s;
	{
		const struct omcid_prof_opts own = { c->persona_accept, c->persona_dying_gasp,
						     { c->persona_rows[0], c->persona_rows[1], c->persona_rows[2], c->persona_rows[3],
						       c->persona_rows[4] } };
		prof_core(p, &own);
	}
}

void omcid_profile_finish(struct omcid_cfg *c)
{
	prof_shape(&c->prof);
	keys_build(&c->prof, c);
}

/* =================================================================================================== THE VALUES */
#define PV_TEXT 100u       /* a value as text: 20 bytes rendered \xHH (80) + NUL; an option's text is at most 95 */
#define PV_CHANGES 24u

struct pval {
	bool known;
	u8   nbytes;             /* the bytes the OLT reads (0 = the value is no wire attribute) */
	u8   bytes[20];
	char text[PV_TEXT];
};
struct pv_row {
	const struct profile_field *f;
	u8   from;               /* OMCID_BY_* */
	struct pval val, base;
	const char *runs;        /* what the module itself runs where that differs (NULL = what it presents) */
	char runs_buf[12];
};
struct pv_change {
	const struct profile_field *f;
	const char *uci, *value; /* the option, and its text as stored (a row option: one item) */
	char item[48];
	u8   state;              /* OMCID_CS_* */
	const char *why;
	char why_buf[176];
	const struct pval *from_v, *to_v;   /* a scalar's: the base's value and the value in force (the export's from / to) */
};
struct pview {
	const struct omcid_cfg *c;
	const struct omcid_opts *o;          /* NULL = the resolve (the keys): what a command line gives is not known */
	const struct omcid_profile *p;
	const struct omcid_persona *d, *s;   /* the base and the stack in force */
	bool uci;                            /* the UCI start (a start from the command line reads no option) */
	struct pv_row row[OMCID_PV__N];
	bool prx126;
	const char *tmpl, *uni_type, *veip_layout;
	int  slot, ip_hosts;                 /* -1 = the template's / not a parameter of the source in force */
	struct { const char *uci, *why; } unused[4];
	u32  nunused;
};

static void val_bytes(struct pval *p, const u8 *b, u32 n)
{
	p->known = true;
	p->nbytes = (u8)n;
	memcpy(p->bytes, b, n);
	(void)omng_ident_render(b, n, p->text);
}

/* a number: its decimal text, and `wire` big-endian bytes where the OLT reads it */
static void val_num(struct pval *p, u32 v, u8 wire)
{
	p->known = true;
	p->nbytes = wire;
	for (u8 i = 0; i < wire; i++)
		p->bytes[i] = (u8)(v >> (8u * (wire - 1u - i)));
	snprintf(p->text, sizeof p->text, "%u", (unsigned)v);
}

static void val_word(struct pval *p, const char *w, int wire)
{
	p->known = true;
	p->nbytes = wire >= 0 ? 1 : 0;
	p->bytes[0] = wire >= 0 ? (u8)wire : 0;
	strlcpy(p->text, w, sizeof p->text);
}

/* two values are the same value; a label value's padding at its end (0x00 / blanks) is no difference */
static bool val_same(const struct pv_row *r)
{
	u32 na = r->val.nbytes, nb = r->base.nbytes;
	if (!r->val.known || !r->base.known)
		return false;
	if (!na || !nb)
		return na == nb && str_eq(r->val.text, r->base.text);
	if (str_eq(r->f->pclass, "label")) {
		while (na && (!r->val.bytes[na - 1] || r->val.bytes[na - 1] == ' '))
			na--;
		while (nb && (!r->base.bytes[nb - 1] || r->base.bytes[nb - 1] == ' '))
			nb--;
	}
	return na == nb && !memcmp(r->val.bytes, r->base.bytes, na);
}

/* the device's own value of a label field into b (len bytes, 0x00-padded): its label_values sample, a software version also
 * from its ME 7 picture (sw_images: the loader takes one of the two; image 1 takes image 0's sample unless it has its own);
 * false = the device states none */
static bool dev_sample(const struct omcid_persona *d, u32 which, u8 *b, u32 len)
{
	memset(b, 0, len);
	if (!d)
		return false;
	if (d->sample[which]) {
		(void)omng_ident_decode(d->sample[which], b, len);
		return true;
	}
	if (which >= OMCID_PL_SW0 && which - OMCID_PL_SW0 < d->nswimg) {
		memcpy(b, d->swimg[which - OMCID_PL_SW0].version, len < 14u ? len : 14u);
		return true;
	}
	if (which == OMCID_PL_SW1 && d->sample[OMCID_PL_SW0]) {
		(void)omng_ident_decode(d->sample[OMCID_PL_SW0], b, len);
		return true;
	}
	return false;
}

static bool opt_valid(const char *key, const char *text)
{
	return text[0] && gk_check(key, text, NULL, NULL, NULL, 0) == GK_OK;
}

static bool is_tm(const char *t) { return str_eq(t, "0") || str_eq(t, "1") || str_eq(t, "2"); }

/* the ten presented rows: the value in force, who gives it (the resolver's `from`), the base's value, what the module runs */
static void rows_fill(struct pview *v)
{
	static const u8 LEN[OMCID_PL__N] = { 4, 20, 14, 14, 14 };
	static const char *const CARD[] = { "0", "1", "all" };
	const struct omcid_cfg *c = v->c;
	const struct omcid_ident *id = &c->id;
	const struct omcid_persona *d = v->d, *s = v->s;
	bool on = v->uci && id->on;
	u32 n = 0;
	u8 b[20];
	for (u32 i = 0; i < PROFILE_FIELDS_N && n < OMCID_PV__N; i++)
		if (str_eq(PROFILE_FIELDS[i].kind, "value")) {   /* profile-mutant:row */
			v->row[n].f = &PROFILE_FIELDS[i];
			v->row[n].from = v->p->from[n];
			n++;
		}
	/* the label rows */
	if (on && id->vendor_src == OMCID_ID_CONFIG)
		val_bytes(&v->row[OMCID_PV_VENDOR].val, id->vendor, 4);
	if (on && (id->equip_src == OMCID_ID_CONFIG || id->equip_pad))
		val_bytes(&v->row[OMCID_PV_EQUIP].val, id->equip, 20);
	if (on && id->version_set)
		val_bytes(&v->row[OMCID_PV_VERSION].val, id->version, 14);
	for (u32 i = 0; i < 2; i++) {
		if (on && id->sw_set[i])
			val_bytes(&v->row[OMCID_PV_SW0 + i].val, id->sw[i], 14);
		else if (d && omcid_prof_on(v->p, OMCID_PF_SWIMG, OMCID_PSRC_DEV) && i < d->nswimg)
			val_bytes(&v->row[OMCID_PV_SW0 + i].val, d->swimg[i].version, 14);   /* its ME 7 picture (omcid_me_swimage.c) */
	}
	for (u32 i = 0; i < OMCID_PL__N; i++)
		if (dev_sample(d, i, b, LEN[i]))
			val_bytes(&v->row[i].base, b, LEN[i]);
	/* ONU2-G attribute 2: the base's or the stack's version where one applies, else the one omcid runs (an -o it does not know
	 * is told as 0x82, omcid_omcc_version_set) */
	{
		struct pv_row *r = &v->row[OMCID_PV_OMCC];
		bool by = on && id->omcc >= 0, have = true;
		u32 run = 0;
		if (v->o) {
			run = v->o->omcc;
		} else if (c->omcc_src == OMCID_SRC_ARGV) {
			have = false;   /* the command line's -o: not the configuration's */
		} else {
			run = OMCID_OMCC_DEFAULT;
			for (int i = 0; i + 1 < c->argc; i++)
				if (str_eq(c->argv[i], "-o"))
					(void)parse_u32_full(c->argv[i + 1], 10, &run);
		}
		if (by || have) {
			u32 shown = by ? (u32)id->omcc : co_omcc_known(run) ? run : 0x82u;
			val_num(&r->val, shown, 1);
			if (have && run != shown) {
				snprintf(r->runs_buf, sizeof r->runs_buf, "%u", (unsigned)run);
				r->runs = r->runs_buf;
			}
		}
		val_num(&r->base, !v->uci ? 0x82u : d && d->omcc >= 0 && !v->p->omcc_off[0] ? (u32)d->omcc :
			s && s->omcc >= 0 && !v->p->omcc_off[1] ? (u32)s->omcc : OMCID_OMCC_DEFAULT, 1);
	}
	if (on && id->tm >= 0) {
		val_num(&v->row[OMCID_PV_TM].val, (u32)id->tm, 1);
		v->row[OMCID_PV_TM].runs = "template";   /* the module runs the template's option whatever attribute 4 presents */
	}
	if (d && d->tm >= 0)
		val_num(&v->row[OMCID_PV_TM].base, (u32)d->tm, 1);
	val_word(&v->row[OMCID_PV_PAD].val, on && id->pad_space ? "space" : "nul", on && id->pad_space ? ' ' : 0);
	val_word(&v->row[OMCID_PV_PAD].base, d && d->ident_pad == 2u ? "space" : "nul", d && d->ident_pad == 2u ? ' ' : 0);
	val_word(&v->row[OMCID_PV_CARD].val, CARD[on ? id->me6 % 3u : 0u], -1);
	val_word(&v->row[OMCID_PV_CARD].base, CARD[d && d->cp_sync ? (d->cp_sync - 1u) % 3u : 0u], -1);
	if (v->o)
		val_num(&v->row[OMCID_PV_IOP].val, v->o->iop_mask, 0);
	else if (c->iop_src != OMCID_SRC_ARGV) {
		u32 m = 0;
		(void)parse_u32_full(c->iop_word, 10, &m);
		val_num(&v->row[OMCID_PV_IOP].val, m, 0);
	}
	val_num(&v->row[OMCID_PV_IOP].base, d && d->iop_set ? d->iop_mask : 0u, 0);
}

/* the shape option of the field `id` is SET and does not parameterise the source in force: listed with the reason (the
 * option's path is the field's ONE home, PROFILE_FIELDS') */
static void unused_add(struct pview *v, const char *id, const char *set, const char *why)
{
	const struct profile_field *f = profile_field_find(id);
	if (f && f->uci && set[0] && v->nunused < ARRAY_LEN(v->unused)) {
		v->unused[v->nunused].uci = f->uci;
		v->unused[v->nunused++].why = why;
	}
}

/* the shape (R4): ONE group with one source — the template in force and the options that parameterise that source */
static void shape_build(struct pview *v)
{
	static const char *const OWN = "the template in force is the device's own";
	static const char *const NAMED = "a MIB template is named: this is the template's";
	static const char *const DEVN = "the device names the module's template";
	const struct omcid_cfg *c = v->c;
	v->slot = v->ip_hosts = -1;
	if (!v->uci) {
		v->tmpl = v->o ? base_of(v->o->mib_path ? v->o->mib_path : "/etc/mib.ini") : NULL;   /* -p: loaded as it is */
		return;
	}
	if (v->p->shape_device && v->d) {
		v->tmpl = v->d->mib_file;
		unused_add(v, "shape.uni_type", c->uni_type, OWN);
		unused_add(v, "shape.veip_layout", c->veip_layout, OWN);
		unused_add(v, "shape.pon_slot", c->pon_slot, OWN);
		unused_add(v, "shape.ip_hosts", c->ip_hosts, OWN);
		return;
	}
	v->tmpl = base_of(c->tmpl);
	v->slot = c->xf.slot;
	v->ip_hosts = c->xf.ip_hosts ? c->xf.ip_hosts : 1;
	v->prx126 = c->xf.prx126;
	if (c->tmpl_src == OMCID_SRC_AUTO) {
		bool veip = str_eq(v->tmpl, OMCID_CFG_AUTO_VEIP);
		v->uni_type = veip ? "veip" : "pptp";
		v->veip_layout = !veip ? NULL : c->xf.prx126 ? "prx126" : "stock";
		if (!veip)
			unused_add(v, "shape.veip_layout", c->veip_layout, "it applies to the veip port type only");
	} else {
		const char *why = c->tmpl_src == OMCID_SRC_PERSONA ? DEVN : NAMED;   /* the base's module_mib / gpon.onu.mib_file */
		unused_add(v, "shape.uni_type", c->uni_type, why);
		unused_add(v, "shape.veip_layout", c->veip_layout, why);
	}
}

static void view_build(struct pview *v, const struct omcid_cfg *c, const struct omcid_opts *o)
{
	memset(v, 0, sizeof *v);
	v->c = c;
	v->o = o;
	v->p = &c->prof;
	v->uci = c->from_uci;
	v->d = c->prof.base;
	v->s = c->prof.stack;
	shape_build(v);
	rows_fill(v);
}

static const char *unused_why(const struct pview *v, const char *uci)
{
	for (u32 i = 0; i < v->nunused; i++)
		if (str_eq(v->unused[i].uci, uci))
			return v->unused[i].why;
	return NULL;
}

/* gpon.onu.<option> of a SCALAR field as the resolve read it; NULL = not a scalar option of the profile */
static const char *opt_text(const struct pview *v, const struct profile_field *f)
{
	static const struct { const char *uci; size_t off; } MAP[] = {
		{ "gpon.onu.vendor_id", offsetof(struct omcid_cfg, vendor_id) },
		{ "gpon.onu.equipment_id", offsetof(struct omcid_cfg, equipment_id) },
		{ "gpon.onu.ont_version", offsetof(struct omcid_cfg, ont_version) },
		{ "gpon.onu.omcid_version", offsetof(struct omcid_cfg, omcid_version) },
		{ "gpon.onu.omcid_version2", offsetof(struct omcid_cfg, omcid_version2) },
		{ "gpon.onu.tm_option", offsetof(struct omcid_cfg, tm_option) },
		{ "gpon.onu.ident_pad", offsetof(struct omcid_cfg, ident_pad) },
		{ "gpon.onu.cp_hw_ver_sync", offsetof(struct omcid_cfg, cp_hw_ver_sync) },
		{ "gpon.onu.omci_iop_mask", offsetof(struct omcid_cfg, iop_uci) },
		{ "gpon.onu.mib_file", offsetof(struct omcid_cfg, mib_uci) },
		{ "gpon.onu.uni_type", offsetof(struct omcid_cfg, uni_type) },
		{ "gpon.onu.veip_layout", offsetof(struct omcid_cfg, veip_layout) },
		{ "gpon.onu.pon_slot", offsetof(struct omcid_cfg, pon_slot) },
		{ "gpon.onu.ip_hosts", offsetof(struct omcid_cfg, ip_hosts) },
		{ "gpon.onu.persona_stack", offsetof(struct omcid_cfg, persona_stack) },
		{ "gpon.onu.persona_accept", offsetof(struct omcid_cfg, persona_accept) },
		{ "gpon.onu.persona_dying_gasp", offsetof(struct omcid_cfg, persona_dying_gasp) },
	};
	const struct omcid_cfg *c = v->c;
	if (str_eq(f->uci, "gpon.onu.omcc_version")) {
		if (c->omcc_bad)
			return c->omcc_raw;
		for (int i = 0; c->omcc_src == OMCID_SRC_UCI && i + 1 < c->argc; i++)
			if (str_eq(c->argv[i], "-o"))
				return c->argv[i + 1];
		return NULL;
	}
	for (u32 i = 0; i < ARRAY_LEN(MAP); i++)
		if (str_eq(MAP[i].uci, f->uci))
			return (const char *)c + MAP[i].off;
	return NULL;
}

static const struct pv_row *row_of(const struct pview *v, const struct profile_field *f)
{
	for (u32 i = 0; i < OMCID_PV__N; i++)
		if (v->row[i].f == f)
			return &v->row[i];
	return NULL;
}

/* what a SET scalar option of the owner's does to the profile in force (the header's "a change's state") */
static u8 chg_judge(const struct pview *v, const struct profile_field *f, const char *t, const char **why)
{
	const struct omcid_cfg *c = v->c;
	const struct omcid_profile *p = v->p;
	const struct pv_row *r = row_of(v, f);
	const char *n = f->id, *un = unused_why(v, f->uci);
	u8 kept = r && r->from == OMCID_BY_OWNER && val_same(r) ? OMCID_CS_SAME : OMCID_CS_APPLIED;   /* profile-mutant:same */
	*why = NULL;
	if (un) {
		*why = un;
		return OMCID_CS_UNUSED;
	}
	if (str_eq(n, "vendor_id") || str_eq(n, "equipment_id")) {
		if (r->from == OMCID_BY_OWNER)
			return kept;
		*why = str_eq(n, "vendor_id") ? "it does not fit the 4 bytes of the vendor ID" :
		       "it does not fit the 20 bytes of the equipment ID";
		return OMCID_CS_REFUSED;
	}
	if (str_eq(n, "sw_version_0") || str_eq(n, "sw_version_1")) {
		if (!p->label_bad[n[11] == '1' ? OMCID_PV_SW1 : OMCID_PV_SW0])
			return kept;
		*why = "it decodes to an empty value";
		return OMCID_CS_REFUSED;
	}
	if (str_eq(n, "omcc")) {
		if (!c->omcc_bad)
			return kept;
		*why = "it is not an OMCC version the module knows";
		return OMCID_CS_REFUSED;
	}
	if (str_eq(n, "tm_option")) {
		if (is_tm(t))
			return kept;
		*why = "it is not 0, 1 or 2";
		return OMCID_CS_REFUSED;
	}
	if (str_eq(n, "ident_pad")) {
		if (opt_valid(f->uci, t))
			return kept;
		*why = "it is not nul or space";
		return OMCID_CS_REFUSED;
	}
	if (str_eq(n, "card_identity")) {
		if (opt_valid(f->uci, t))
			return kept;
		*why = "it is not 0, 1 or all";
		return OMCID_CS_REFUSED;
	}
	if (str_eq(n, "iop_mask")) {
		if (c->iop_src == OMCID_SRC_UCI)
			return kept;
		if (c->iop_bad_uci) {
			*why = "it is not a number";
			return OMCID_CS_REFUSED;
		}
		*why = "the command line gives the mask";
		return OMCID_CS_UNUSED;
	}
	if (str_eq(n, "shape.template"))
		return c->tmpl_src == OMCID_SRC_UCI ? OMCID_CS_APPLIED : OMCID_CS_SAME;   /* auto.ini: the automatic choice */
	if (str_eq(n, "shape.uni_type")) {
		const char *b = v->d && v->d->uni_type ? v->d->uni_type : "pptp";
		if (!str_eq(t, "veip") && !str_eq(t, "pptp") && !str_eq(t, "VEIP") && !str_eq(t, "PPTP")) {
			*why = "it is not pptp or veip";
			return OMCID_CS_REFUSED;
		}
		return v->uni_type && str_eq(v->uni_type, b) ? OMCID_CS_SAME : OMCID_CS_APPLIED;
	}
	if (str_eq(n, "shape.veip_layout")) {
		bool bprx = v->d && v->d->veip_layout && str_eq(v->d->veip_layout, "prx126");
		if (!opt_valid(f->uci, t) && !str_eq(t, "PRX126")) {
			*why = "it is not stock or prx126";
			return OMCID_CS_REFUSED;
		}
		return v->prx126 == bprx ? OMCID_CS_SAME : OMCID_CS_APPLIED;
	}
	if (str_eq(n, "shape.pon_slot")) {
		if (!c->slot_bad)
			return OMCID_CS_APPLIED;
		*why = "it is not a number from 0 to 255";
		return OMCID_CS_REFUSED;
	}
	if (str_eq(n, "shape.ip_hosts")) {
		if (c->ip_hosts_bad) {
			*why = "it is not a number from 1 to 10";
			return OMCID_CS_REFUSED;
		}
		return c->xf.ip_hosts ? OMCID_CS_APPLIED : OMCID_CS_SAME;
	}
	if (str_eq(n, "stack")) {
		const struct omcid_persona *b = v->d && v->d->stack_name ? omcid_persona_stack_named(v->d->stack_name) : NULL;
		if (p->stack_bad) {
			*why = "it is not a stack of the library";
			return OMCID_CS_REFUSED;
		}
		if (!b)
			b = omcid_persona_stack_of(c->serial_prefix);
		return b == p->stack ? OMCID_CS_SAME : OMCID_CS_APPLIED;
	}
	if (str_eq(n, "accept")) {
		u8 b = v->d && v->d->accept_set ? v->d->accept : (u8)OMCID_PA_DEFAULT;
		if (p->accept_from != OMCID_BY_OWNER) {
			*why = "it is not default, strict or promiscuous";
			return OMCID_CS_REFUSED;
		}
		return b == p->accept ? OMCID_CS_SAME : OMCID_CS_APPLIED;
	}
	if (str_eq(n, "dying_gasp")) {
		bool b = v->d && v->d->dying_gasp_set ? v->d->dying_gasp : OMNG_LINE_DYING_GASP_NO_PERSONA;
		if (p->dying_gasp_from != OMCID_BY_OWNER) {
			*why = "it is not 0 or 1";
			return OMCID_CS_REFUSED;
		}
		return b == p->dying_gasp ? OMCID_CS_SAME : OMCID_CS_APPLIED;
	}
	return kept;   /* ont_version: a set text is what the OLT reads */
}

/* every option of the owner's that is part of what the OLT sees and is SET — but gpon.onu.persona, the base choice itself
 * (persona.base.option) — in PROFILE_FIELDS' order: fn(the change). A row option gives one change per item */
typedef void (*chg_fn)(void *u, const struct pv_change *x);
static void changes_walk(const struct pview *v, chg_fn fn, void *u)
{
	for (u32 i = 0; v->uci && i < PROFILE_FIELDS_N; i++) {
		const struct profile_field *f = &PROFILE_FIELDS[i];
		struct pv_change x;
		const char *t;
		int kind = -1;
		if (!f->uci || !f->exported || str_eq(f->id, "base"))
			continue;
		memset(&x, 0, sizeof x);
		x.f = f;
		x.uci = f->uci;
		for (int k = 0; k < 5; k++)
			if (str_eq(ROW_UCI[k], f->uci))
				kind = k;
		if (kind < 0) {
			const struct pv_row *r = row_of(v, f);
			if (!(t = opt_text(v, f)) || !t[0])
				continue;
			x.value = t;
			x.state = chg_judge(v, f, t, &x.why);
			if (r) {
				x.from_v = &r->base;
				x.to_v = &r->val;
			}
			fn(u, &x);
			continue;
		}
		/* a row option: the items in their order, each as the resolver judged it */
		{
			const struct omcid_prof_rows *l = &v->p->rows[kind];
			const char *s = v->c->persona_rows[kind];
			for (u32 k = 0; k < l->n && item_next(&s, x.item, sizeof x.item); k++) {
				x.value = x.item;
				x.state = l->state[k];
				x.why = omcid_profile_row_why(l->why[k]);
				if (l->why[k] == OMCID_RW_GRAMMAR) {
					(void)omng_prow_parse((enum omng_prow_kind)kind, x.item, NULL, x.why_buf, sizeof x.why_buf);
					x.why = x.why_buf;
				}
				fn(u, &x);
			}
			if (l->over) {
				x.value = "";
				x.item[0] = 0;
				x.state = OMCID_CS_REFUSED;
				x.why = omcid_profile_row_why(OMCID_RW_TOO_MANY);
				fn(u, &x);
			}
		}
	}
}

/* =================================================================================================== THE KEYS */
/* the canonical stream: an item = a tag byte, a 32-bit big-endian length, its bytes */
static void k_item(struct sha256 *h, char tag, const void *p, u32 n)
{
	const u8 hd[5] = { (u8)tag, (u8)(n >> 24), (u8)(n >> 16), (u8)(n >> 8), (u8)n };
	sha256_update(h, hd, sizeof hd);
	if (n)
		sha256_update(h, p, n);
}

static void k_str(struct sha256 *h, char tag, const char *s)
{
	k_item(h, tag, s ? s : "", s ? (u32)strlen(s) : 0u);
}

static void k_u32(struct sha256 *h, char tag, u32 v)
{
	const u8 b[4] = { (u8)(v >> 24), (u8)(v >> 16), (u8)(v >> 8), (u8)v };
	k_item(h, tag, b, sizeof b);
}

static void k_ids(struct sha256 *h, char tag, const u16 *a, u32 n)
{
	k_u32(h, tag, n);
	for (u32 i = 0; i < n; i++) {
		const u8 b[2] = { (u8)(a[i] >> 8), (u8)a[i] };
		sha256_update(h, b, sizeof b);
	}
}

/* one class fact: its layout (a class of its own), its defaults, the access / presence of a modelled class's attributes, the
 * value refusals, and the values its Get presents (gets: the persona's that states the class) */
static void k_class(struct sha256 *h, const struct omcid_persona *owner, const struct omcid_lib_class *lc)
{
	const struct me_class *c = &lc->cls;
	k_u32(h, 'c', c->class_id);
	k_u32(h, 'n', c->attrs ? c->nattr : 0u);
	for (u8 i = 0; c->attrs && i < c->nattr; i++) {
		const u8 a[4] = { c->attrs[i].number, c->attrs[i].size, c->attrs[i].readable, c->attrs[i].writable };
		k_item(h, 'a', a, sizeof a);
	}
	k_u32(h, 's', c->sbc_mask);
	k_u32(h, 'C', c->actions[OMCI_ACT_CREATE] != NULL);
	k_u32(h, 't', c->tbl ? c->tbl->tbl_mask : 0u);
	k_u32(h, 'm', lc->def_mask);
	if (lc->def)
		k_item(h, 'd', lc->def, OMCID_ME_DATA_MAX);
	k_u32(h, 'w', (u32)lc->wr_on << 16 | lc->wr_off);
	k_u32(h, 'p', (u32)lc->absent << 16 | lc->present);
	for (u8 i = 0; i < lc->nrefuse; i++) {
		const struct omcid_val_refusal *x = &lc->refuse[i];
		k_u32(h, 'R', (u32)x->n << 16 | (u32)x->result << 8 | x->olt_maker);
		k_u32(h, 'l', x->min);
		k_u32(h, 'h', x->max);
	}
	for (u32 i = 0; owner && i < owner->ngets; i++)   /* the values its Get presents in place of the stored bytes */
		if (owner->gets[i].cls == c->class_id) {
			k_u32(h, 'g', (u32)owner->gets[i].attr << 8 | owner->gets[i].len);
			k_item(h, 'G', owner->gets[i].v, sizeof owner->gets[i].v);
		}
}

/* ---- the EFFECTIVE facts of a profile: what the answer rules read, whoever states it (the keys' and the export's view) ---- */
#define EFF_IDS 2048u
static void ids_sort(u16 *a, u32 n)
{
	for (u32 gap = n / 2u; gap; gap /= 2u)
		for (u32 i = gap; i < n; i++) {
			u16 t = a[i];
			u32 j = i;
			for (; j >= gap && a[j - gap] > t; j -= gap)
				a[j] = a[j - gap];
			a[j] = t;
		}
}

static u32 ids_uniq(u16 *a, u32 n)
{
	u32 o = 0;
	ids_sort(a, n);
	for (u32 i = 0; i < n; i++)
		if (!o || a[o - 1] != a[i])
			a[o++] = a[i];
	return o;
}

static u32 ids_add(u16 *a, u32 n, const u16 *more, u32 m)
{
	for (u32 i = 0; i < m && n < EFF_IDS; i++)
		a[n++] = more[i];
	return n;
}

/* the class set in force as omcid_prof_known answers it: *set true = a set is stated — out = the classes the stock ONT HAS;
 * *set false = none — out = the classes it LACKS. Returns the count (ascending) */
static u32 eff_class_set(const struct omcid_profile *p, u16 *out, bool *set)
{
	u32 n = 0, k = 0;
	*set = false;
	for (u32 s = 0; s < OMCID_PSRC__N; s++)
		*set = *set || omcid_prof_on(p, OMCID_PF_KNOWN, s);
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		if (*set && omcid_prof_on(p, OMCID_PF_KNOWN, s))
			n = ids_add(out, n, q->known, q->nknown);
		if (*set && omcid_prof_on(p, OMCID_PF_SUCCESS, s))
			n = ids_add(out, n, q->success, q->nsuccess);
		if (!*set && omcid_prof_on(p, OMCID_PF_ABSENT, s))
			n = ids_add(out, n, q->absent, q->nabsent);
	}
	for (u32 i = 0; i < p->ncls && n < EFF_IDS; i++)
		out[n++] = p->cls[i].cls;
	n = ids_uniq(out, n);
	for (u32 i = 0; i < n; i++)
		if (omcid_prof_known(p, out[i]) == *set)
			out[k++] = out[i];
	return k;
}

/* the classes a fact in force or an owner's row names (ascending) */
static u32 eff_class_ids(const struct omcid_profile *p, u16 *out)
{
	u32 n = 0;
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		for (u32 i = 0; omcid_prof_on(p, OMCID_PF_CLASSES, s) && i < q->nclasses && n < EFF_IDS; i++)
			out[n++] = q->classes[i].cls.class_id;
	}
	for (u32 i = 0; i < p->nattr && n < EFF_IDS; i++)
		out[n++] = p->attr[i].cls;
	return ids_uniq(out, n);
}

/* the persona whose entry omcid_prof_lib_class gives for cls (its get_values go with the class), and its source */
static const struct omcid_persona *class_owner(const struct omcid_profile *p, u16 cls, u32 *src)
{
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		for (u32 i = 0; omcid_prof_on(p, OMCID_PF_CLASSES, s) && i < q->nclasses; i++)
			if (q->classes[i].cls.class_id == cls) {
				if (src)
					*src = s;
				return q;
			}
	}
	return NULL;
}

/* one fixed answer of the effective list */
struct eff_fixed { u16 cls, inst, mask /* W1208: 0 = any */; u8 action /* OMCI_ACT_* */, result; bool any_inst; };
/* the fixed answers in the order they answer — the owner's rows, then each source's in force — a row an earlier one
 * shadows (the same class, action, instance and mask) left out. from_stack (may be NULL): the index of the stack's first
 * row */
static u32 eff_fixed(const struct omcid_profile *p, struct eff_fixed *out, u32 cap, u32 *from_stack)
{
	u32 n = 0;
	if (from_stack)
		*from_stack = 0;
	for (u32 pass = 0; pass <= OMCID_PSRC__N; pass++) {
		const struct omcid_persona *q = pass ? omcid_prof_src(p, pass - 1u) : NULL;
		u32 m = !pass ? p->nanswer : omcid_prof_on(p, OMCID_PF_FIXED, pass - 1u) ? q->nfixed : 0u;
		if (pass == 1u + OMCID_PSRC_STK && from_stack)
			*from_stack = n;
		for (u32 i = 0; i < m && n < cap; i++) {
			struct eff_fixed f;
			bool dup = false;
			if (!pass) {
				f = (struct eff_fixed){ p->answer[i].cls, p->answer[i].inst, p->answer[i].mask,
							omcid_profile_pact(p->answer[i].action), p->answer[i].result,
							p->answer[i].any_inst != 0 };
			} else {
				f = (struct eff_fixed){ q->fixed[i].cls, q->fixed[i].inst, q->fixed[i].mask, q->fixed[i].action,
							q->fixed[i].result, q->fixed[i].any_inst };
			}
			for (u32 k = 0; k < n; k++)
				dup = dup || (out[k].cls == f.cls && out[k].action == f.action && out[k].any_inst == f.any_inst &&
					      (f.any_inst || out[k].inst == f.inst) && out[k].mask == f.mask);
			if (!dup)
				out[n++] = f;
		}
	}
	if (from_stack && *from_stack > n)
		*from_stack = n;
	return n;
}

static void k_hex(struct sha256 *h, char out[OMCID_PROFILE_KEY_HEX + 1])
{
	static const char hx[] = "0123456789abcdef";
	u8 d[SHA256_LEN];
	sha256_final(h, d);
	for (u32 i = 0; i < OMCID_PROFILE_KEY_HEX / 2u; i++) {
		out[2 * i] = hx[d[i] >> 4];
		out[2 * i + 1] = hx[d[i] & 15u];
	}
	out[OMCID_PROFILE_KEY_HEX] = 0;
}

/* the digest of ONE fact of a persona's own entry (base.key: every row the library loaded for it) */
static void fact_digest(const struct omcid_persona *p, u8 kind, struct sha256 *h)
{
	u32 bit;
	const char *w;
	switch (kind) {
	case OMCID_PF_QUIRKS:
		for (u32 i = 0; (w = omcid_library_quirk_word(i, &bit)) != NULL; i++)
			if ((p->quirks & bit) == bit)
				k_str(h, 'q', w);
		break;
	case OMCID_PF_KNOWN:    k_ids(h, 'k', p->known, p->nknown); break;
	case OMCID_PF_ABSENT:   k_ids(h, 'k', p->absent, p->nabsent); break;
	case OMCID_PF_SUCCESS:  k_ids(h, 'k', p->success, p->nsuccess); break;
	case OMCID_PF_SINK:     k_ids(h, 'k', p->sink, p->nsink); break;
	case OMCID_PF_ME_TYPES: k_ids(h, 'k', p->me_types, p->nme_types); break;
	case OMCID_PF_ROUTER:   k_u32(h, 'r', p->router_cls); break;
	case OMCID_PF_REFUSALS:
		for (u32 i = 0; i < p->nrefusals; i++) {
			k_u32(h, 'c', p->refusals[i].cls);
			k_u32(h, 'a', p->refusals[i].actions);
			k_u32(h, 'r', (u32)(s32)p->refusals[i].result);
		}
		break;
	case OMCID_PF_FIXED:
		for (u32 i = 0; i < p->nfixed; i++) {
			k_u32(h, 'c', (u32)p->fixed[i].cls << 16 | p->fixed[i].inst);
			k_u32(h, 'a', (u32)p->fixed[i].action << 16 | (u32)p->fixed[i].any_inst << 8 | p->fixed[i].result);
			if (p->fixed[i].mask)   /* (W1208: only a row naming a mask hashes one — every key without one unchanged) */
				k_u32(h, 'm', p->fixed[i].mask);
		}
		break;
	case OMCID_PF_CLASSES:
		for (u32 i = 0; i < p->nclasses; i++)
			k_class(h, p, &p->classes[i]);
		break;
	case OMCID_PF_EXT_LEN:
		for (u32 i = 0; i < p->next_len; i++) {
			k_u32(h, 'a', p->ext_len[i].actions);
			k_u32(h, 'r', (u32)p->ext_len[i].results << 8 | p->ext_len[i].len);
		}
		break;
	case OMCID_PF_SWIMG:
		for (u32 i = 0; i < p->nswimg; i++) {
			const u8 f[3] = { p->swimg[i].committed, p->swimg[i].active, p->swimg[i].valid };
			k_item(h, 'v', p->swimg[i].version, sizeof p->swimg[i].version);
			k_item(h, 'f', f, sizeof f);
		}
		break;
	case OMCID_PF_READINGS:
		for (u32 i = 0; i < p->nreadings; i++)
			k_u32(h, 'r', (u32)p->readings[i].type << 16 | p->readings[i].value);
		break;
	default:
		break;
	}
}

/* key and model_key are one stream: a label row's items go to key alone */
struct k2 { struct sha256 full, model; };
static void k2_item(struct k2 *k, bool label, char tag, const void *p, u32 n)
{
	k_item(&k->full, tag, p, n);
	if (!label)
		k_item(&k->model, tag, p, n);   /* profile-mutant:model_key */
}
static void k2_u32(struct k2 *k, char tag, u32 v)
{
	k_u32(&k->full, tag, v);
	k_u32(&k->model, tag, v);
}

/* the fixed answers in the order they answer (their own digest: a change of them is live, omcid_reload.c) */
static void k_fixed(struct sha256 *h, const struct omcid_profile *p)
{
	struct eff_fixed fx[3u * OMNG_PROW_MAX];
	u32 n = eff_fixed(p, fx, (u32)ARRAY_LEN(fx), NULL);
	for (u32 i = 0; i < n; i++) {
		k_u32(h, 'f', (u32)fx[i].cls << 16 | fx[i].inst);
		k_u32(h, 'F', (u32)fx[i].action << 16 | (u32)fx[i].any_inst << 8 | fx[i].result);
		if (fx[i].mask)   /* (W1208: as fact_digest) */
			k_u32(h, 'M', fx[i].mask);
	}
}

/* the other effective answer facts into h */
static void k_facts(struct sha256 *h, const struct omcid_profile *p)
{
	u16 ids[EFF_IDS];
	struct omcid_lib_class tmp;
	const struct omcid_ext_len *xl;
	const struct omcid_persona *d = p->base;
	const char *w;
	u32 n, bit, nx = 0;
	bool set;
	for (u32 i = 0; (w = omcid_library_quirk_word(i, &bit)) != NULL; i++)
		if ((p->quirks & bit) == bit)
			k_str(h, 'q', w);
	n = eff_class_set(p, ids, &set);
	if (set || n)
		k_ids(h, set ? 'K' : 'L', ids, n);   /* profile-mutant:key_class_set */
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		for (u32 i = 0; omcid_prof_on(p, OMCID_PF_REFUSALS, s) && i < q->nrefusals; i++) {
			k_u32(h, 'r', q->refusals[i].cls);
			k_u32(h, 'a', q->refusals[i].actions);
			k_u32(h, 'R', (u32)(s32)q->refusals[i].result);
		}
	}
	n = eff_class_ids(p, ids);
	for (u32 i = 0; i < n; i++) {
		const struct omcid_lib_class *lc = omcid_prof_class_fact(p, ids[i], &tmp);
		if (lc)
			k_class(h, class_owner(p, ids[i], NULL), lc);
	}
	xl = omcid_prof_ext_len(p, &nx);
	for (u32 i = 0; xl && i < nx; i++) {
		k_u32(h, 'x', xl[i].actions);
		k_u32(h, 'X', (u32)xl[i].results << 8 | xl[i].len);
	}
	/* the base's shape facts in force */
	if (omcid_prof_on(p, OMCID_PF_SINK, OMCID_PSRC_DEV))
		k_ids(h, 's', d->sink, d->nsink);
	if (omcid_prof_on(p, OMCID_PF_ROUTER, OMCID_PSRC_DEV))
		k_u32(h, 'P', d->router_cls);
	/* (the ME 7 picture's VERSIONS are the two software version rows — the owner's typed version over them is a value, and an
	 * export folds it into the picture: only the picture's state flags are a fact of their own) */
	if (omcid_prof_on(p, OMCID_PF_SWIMG, OMCID_PSRC_DEV))
		for (u32 i = 0; i < d->nswimg; i++)
			k_u32(h, 'v', (u32)d->swimg[i].committed << 16 | (u32)d->swimg[i].active << 8 | d->swimg[i].valid);
	for (u8 kind = OMCID_PF_READINGS; kind <= OMCID_PF_ME_TYPES; kind++)
		if (omcid_prof_on(p, kind, OMCID_PSRC_DEV)) {
			k_str(h, 'T', omcid_persona_fact_name(kind));
			fact_digest(d, kind, h);
		}
}

static void keys_build(struct omcid_profile *p, const struct omcid_cfg *c)
{
	static const u8 LEN[OMCID_PL__N] = { 4, 20, 14, 14, 14 };
	const struct omcid_persona *d = p->base;
	u8 tmpl[SHA256_LEN], facts[SHA256_LEN], fixed[SHA256_LEN];
	struct sha256 fh, rr;
	struct pview v;
	struct k2 k;
	view_build(&v, c, NULL);
	if (d && d->mib) {
		struct sha256 h;
		sha256_init(&h);
		sha256_update(&h, d->mib, d->mib_len);
		sha256_final(&h, tmpl);
	}
	sha256_init(&k.full);
	sha256_init(&k.model);
	for (u32 i = 0; i < OMCID_PV__N; i++) {
		const struct pv_row *r = &v.row[i];
		bool label = str_eq(r->f->pclass, "label");
		k2_item(&k, label, 'i', r->f->id, (u32)strlen(r->f->id));
		if (!r->val.known)
			k2_item(&k, label, 'M', NULL, 0);   /* the module's own, which the configuration does not hold */
		else if (r->val.nbytes)
			k2_item(&k, label, 'B', r->val.bytes, r->val.nbytes);   /* profile-mutant:key_value */
		else
			k2_item(&k, label, 'V', r->val.text, (u32)strlen(r->val.text));
	}
	/* the shape: the device's own template by the digest of its text, a template of /etc/mibs by its name; the transforms */
	if (p->shape_device && d && d->mib)
		k2_item(&k, false, 'T', tmpl, sizeof tmpl);
	else
		k2_item(&k, false, 'N', v.tmpl ? v.tmpl : "", v.tmpl ? (u32)strlen(v.tmpl) : 0u);
	k2_u32(&k, 'x', v.prx126);
	k2_u32(&k, 'o', (u32)v.slot);
	k2_u32(&k, 'h', (u32)v.ip_hosts);
	k2_u32(&k, 'A', p->accept);
	/* the effective answer facts, hashed once: the fixed answers apart */
	sha256_init(&fh);
	k_facts(&fh, p);
	sha256_final(&fh, facts);
	k2_item(&k, false, 'E', facts, sizeof facts);
	/* the reload plan's key (omcid_reload.c): what of the profile the OLT must re-read to see and no other part of the plan
	 * compares — the base's own template (its text), the answer rule, the answer facts but the fixed answers. (The presented
	 * values, the template's name and the transforms are the plan's own comparisons; the Dying Gasp rule and the fixed
	 * answers apply at once) */
	sha256_init(&rr);
	if (p->shape_device && d && d->mib)
		k_item(&rr, 'T', tmpl, sizeof tmpl);
	k_u32(&rr, 'A', p->accept);
	k_item(&rr, 'E', facts, sizeof facts);
	k_hex(&rr, p->rereg_key);
	sha256_init(&fh);
	k_fixed(&fh, p);
	sha256_final(&fh, fixed);
	fh = (struct sha256){ 0 };
	sha256_init(&fh);
	k_item(&fh, 'e', fixed, sizeof fixed);
	k_hex(&fh, p->answer_key);
	k2_u32(&k, 'G', p->dying_gasp);
	k2_item(&k, false, 'e', fixed, sizeof fixed);
	k_hex(&k.full, p->key);
	k_hex(&k.model, p->model_key);
	p->base_key[0] = 0;
	if (d) {
		/* the device entry's own content, whatever is in force (its held twin's facts too) */
		struct sha256 h;
		u8 b[20];
		sha256_init(&h);
		for (u32 i = 0; i < OMCID_PL__N; i++)
			if (dev_sample(d, i, b, LEN[i]))
				k_item(&h, (char)('0' + i), b, LEN[i]);
		if (d->mib)
			k_item(&h, 'T', tmpl, sizeof tmpl);
		k_str(&h, 'N', d->module_mib);
		k_str(&h, 'u', d->uni_type);
		k_str(&h, 'y', d->veip_layout);
		k_str(&h, 'o', d->pon_slot);
		k_str(&h, 'h', d->ip_hosts);
		k_str(&h, 'K', d->stack_name);
		k_u32(&h, 'O', (u32)d->omcc);
		k_u32(&h, 'M', (u32)d->tm);
		k_u32(&h, 'P', (u32)d->ident_pad << 8 | d->cp_sync);
		k_u32(&h, 'I', d->iop_set ? d->iop_mask : 0u);
		k_u32(&h, 'J', d->iop_set);
		k_u32(&h, 'A', d->accept);
		k_u32(&h, 'G', d->dying_gasp);
		for (u8 kind = 0; kind < OMCID_PF__N; kind++) {
			k_str(&h, 'F', omcid_persona_fact_name(kind));
			fact_digest(d, kind, &h);
			if (d->held) {
				k_str(&h, 'H', omcid_persona_fact_name(kind));
				fact_digest(d->held, kind, &h);
			}
		}
		for (u32 i = 0; i < d->nadvice; i++) {
			k_u32(&h, 'a', (u32)d->advice[i].kind << 24 | (u32)d->advice[i].required << 17 | (u32)d->advice[i].tagged << 16 |
			      d->advice[i].num);
			k_str(&h, 't', d->advice[i].text);
		}
		k_hex(&h, p->base_key);
	}
}

/* =================================================================================================== THE DOCUMENT */
/* a row's D12 class, read by every stripper through the schema's `own` form (status_schema_v1.json): a label value is
 * personal, everything else diagnostic */
static const char *d12_of(const struct profile_field *f) { return str_eq(f->pclass, "label") ? "personal" : "diagnostic"; }

static void val_render(const struct omcid_rb_ops *rb, const char *text_key, const char *hex_key, const struct pval *p)
{
	omcid_rb_kstr(rb, text_key, p->known ? (p->text[0] ? p->text : NULL) : NULL);
	if (!hex_key)
		return;
	if (p->known && p->nbytes)
		rb->hex(rb->u, hex_key, p->bytes, p->nbytes);
	else
		rb->null(rb->u, hex_key);
}

static void actions_render(const struct omcid_rb_ops *rb, u32 actions)
{
	rb->array_open(rb->u, "actions");
	for (u32 a = 0; a < 32u; a++)
		if (actions & (1u << a))
			rb->str(rb->u, NULL, omcid_asked_action_name((u8)a));
	rb->array_close(rb->u);
}

/* how many items the fact `kind` of q holds; ev >= 0 = only the rows of that evidence (a refusal row, a fixed answer and a
 * class carry their own) */
static u32 fact_n(const struct omcid_persona *q, u8 kind, int ev)
{
	u32 n = 0, bit;
	switch (kind) {
	case OMCID_PF_QUIRKS:
		for (u32 i = 0; omcid_library_quirk_word(i, &bit); i++)
			n += (q->quirks & bit) == bit;
		return n;
	case OMCID_PF_KNOWN:    return q->nknown;
	case OMCID_PF_ABSENT:   return q->nabsent;
	case OMCID_PF_SUCCESS:  return q->nsuccess;
	case OMCID_PF_REFUSALS:
		for (u32 i = 0; i < q->nrefusals; i++)
			n += ev < 0 || q->refusals[i].evidence == ev;
		return n;
	case OMCID_PF_FIXED:
		for (u32 i = 0; i < q->nfixed; i++)
			n += ev < 0 || q->fixed[i].evidence == ev;
		return n;
	case OMCID_PF_CLASSES:
		for (u32 i = 0; i < q->nclasses; i++)
			n += ev < 0 || q->classes[i].evidence == ev;
		return n;
	case OMCID_PF_EXT_LEN:  return q->next_len;
	case OMCID_PF_SINK:     return q->nsink;
	case OMCID_PF_ROUTER:   return q->router_cls ? 1u : 0u;
	case OMCID_PF_SWIMG:    return q->nswimg;
	case OMCID_PF_READINGS: return q->nreadings;
	case OMCID_PF_ME_TYPES: return q->nme_types;
	default:                return 0;
	}
}

#define FACT_ROWS_LISTED 16u   /* the rows of a row table a facts[] entry lists (the document's size) */
static bool fact_per_row(u8 kind) { return kind == OMCID_PF_REFUSALS || kind == OMCID_PF_CLASSES || kind == OMCID_PF_FIXED; }

/* the evidence of a fact that is ONE object in the library; a device's plain fields have the device's */
static u8 fact_ev_of(const struct omcid_persona *q, u8 kind)
{
	return kind == OMCID_PF_QUIRKS || kind == OMCID_PF_KNOWN || kind == OMCID_PF_SUCCESS || kind == OMCID_PF_ABSENT ||
	       kind == OMCID_PF_EXT_LEN ? q->fact_ev[kind] : q->evidence;
}

/* one entry of persona.facts[]: the fact `kind` of the source src (the rows of evidence ev where it is a row table) */
static void fact_render(const struct omcid_rb_ops *rb, const struct omcid_profile *p, u32 src, u8 kind, u8 ev, u32 n)
{
	const struct omcid_persona *q = omcid_prof_src(p, src);
	const char *w;
	u32 bit;
	rb->table_open(rb->u, NULL);
	rb->str(rb->u, "scope", src >= OMCID_PSRC_STK ? "stack" : "device");
	rb->str(rb->u, "kind", omcid_persona_fact_name(kind));
	rb->u32(rb->u, "n", n);
	/* `items` where the fact is words or a short list of classes; `rows` where it is a row table (a refusal table, the fixed
	 * answers: at most FACT_ROWS_LISTED of them — n is the count); the full class tables say how many */
	switch (kind) {
	case OMCID_PF_QUIRKS:
		rb->array_open(rb->u, "items");
		for (u32 i = 0; (w = omcid_library_quirk_word(i, &bit)) != NULL; i++)
			if ((q->quirks & bit) == bit)
				rb->str(rb->u, NULL, w);
		rb->array_close(rb->u);
		break;
	case OMCID_PF_SUCCESS:
	case OMCID_PF_ABSENT:
	case OMCID_PF_SINK:
	case OMCID_PF_ROUTER:
	case OMCID_PF_CLASSES: {
		const u16 *a = kind == OMCID_PF_SUCCESS ? q->success : kind == OMCID_PF_SINK ? q->sink :
			       kind == OMCID_PF_ABSENT ? q->absent : NULL;
		rb->array_open(rb->u, "items");
		for (u32 i = 0; a && i < n; i++)
			rb->u32(rb->u, NULL, a[i]);
		if (kind == OMCID_PF_ROUTER)
			rb->u32(rb->u, NULL, q->router_cls);
		for (u32 i = 0; kind == OMCID_PF_CLASSES && i < q->nclasses; i++)
			if (q->classes[i].evidence == ev)
				rb->u32(rb->u, NULL, q->classes[i].cls.class_id);
		rb->array_close(rb->u);
		break;
	}
	default:
		rb->null(rb->u, "items");
		break;
	}
	if (kind == OMCID_PF_REFUSALS) {
		u32 shown = 0;
		rb->array_open(rb->u, "rows");
		for (u32 i = 0; i < q->nrefusals && shown < FACT_ROWS_LISTED; i++) {
			if (q->refusals[i].evidence != ev)
				continue;
			shown++;
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "class", q->refusals[i].cls);
			actions_render(rb, q->refusals[i].actions);
			if (q->refusals[i].result >= 0)
				rb->u32(rb->u, "result", (u32)q->refusals[i].result);
			else
				rb->null(rb->u, "result");
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	} else if (kind == OMCID_PF_FIXED) {
		u32 shown = 0;
		rb->array_open(rb->u, "rows");
		for (u32 i = 0; i < q->nfixed && shown < FACT_ROWS_LISTED; i++) {
			if (q->fixed[i].evidence != ev)
				continue;
			shown++;
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "class", q->fixed[i].cls);
			rb->str(rb->u, "action", omcid_asked_action_name(q->fixed[i].action));
			if (q->fixed[i].any_inst)
				rb->null(rb->u, "instance");
			else
				rb->u32(rb->u, "instance", q->fixed[i].inst);
			if (q->fixed[i].mask)   /* (W1208: the request's attribute mask the row keys on; null = any) */
				rb->u32(rb->u, "mask", q->fixed[i].mask);
			else
				rb->null(rb->u, "mask");
			rb->u32(rb->u, "result", q->fixed[i].result);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	} else {
		rb->null(rb->u, "rows");
	}
	rb->str(rb->u, "evidence", ev_word(ev));
	rb->boolean(rb->u, "applied", omcid_prof_on(p, kind, src));
	omcid_rb_kstr(rb, "why", omcid_profile_why_text(p->why[src][kind]));
	rb->table_close(rb->u);
}

/* every fact the four sources state, the base's first */
static void facts_render(const struct omcid_rb_ops *rb, const struct omcid_profile *p)
{
	for (u32 src = 0; src < OMCID_PSRC__N; src++) {
		const struct omcid_persona *q = omcid_prof_src(p, src);
		for (u8 kind = 0; q && kind < OMCID_PF__N; kind++) {
			if (!stated(q, kind))
				continue;
			if (!fact_per_row(kind)) {
				fact_render(rb, p, src, kind, fact_ev_of(q, kind), fact_n(q, kind, -1));
				continue;
			}
			for (u8 ev = OMCID_PEV_MODEL; ev <= OMCID_PEV_PROVISIONAL; ev++)
				if (fact_n(q, kind, ev))
					fact_render(rb, p, src, kind, ev, fact_n(q, kind, ev));
		}
	}
}

struct chg_doc { const struct omcid_rb_ops *rb; u32 applied, more; bool brief; };
static void chg_render(void *u, const struct pv_change *x)
{
	struct chg_doc *cd = u;
	const struct omcid_rb_ops *rb = cd->rb;
	cd->applied += x->state == OMCID_CS_APPLIED;
	if (cd->brief && x->item[0]) {
		cd->more++;   /* a row item, not listed in the file's brief form (counted) */
		return;
	}
	rb->table_open(rb->u, NULL);
	rb->str(rb->u, "uci", x->uci);
	rb->str(rb->u, "class", d12_of(x->f));
	rb->str(rb->u, "value", x->value);
	rb->str(rb->u, "field", x->f->id);
	rb->str(rb->u, "state", ST_W[x->state]);
	omcid_rb_kstr(rb, "why", x->why);
	rb->table_close(rb->u);
}

static void advice_render(const struct omcid_rb_ops *rb, const struct omcid_router_advice *a, bool grade)
{
	rb->table_open(rb->u, NULL);
	rb->str(rb->u, "kind", omcid_persona_advice_name(a->kind));
	switch (a->kind) {
	case OMCID_RA_WAN_VLAN:
		rb->u32(rb->u, "vid", a->num);
		rb->boolean(rb->u, "tagged", a->tagged);
		break;
	case OMCID_RA_WAN_PROTO:
		rb->str(rb->u, "proto", a->text);
		break;
	case OMCID_RA_DHCP_VENDOR_CLASS:
		rb->str(rb->u, "text", a->text);
		break;
	case OMCID_RA_DHCP_CLIENT_ID:
		rb->str(rb->u, "form", a->text);
		break;
	case OMCID_RA_IGMP_VERSION:
		rb->u32(rb->u, "v", a->num);
		break;
	case OMCID_RA_MTU:
		rb->u32(rb->u, "bytes", a->num);
		break;
	default:
		break;
	}
	rb->boolean(rb->u, "required", a->required);
	if (grade) {
		rb->str(rb->u, "evidence", ev_word(a->evidence));
		rb->u32(rb->u, "lines", a->lines);
	}
	rb->table_close(rb->u);
}

void omcid_profile_render(const struct omcid_rb_ops *rb, const struct omcid_cfg *c, const struct omcid_opts *o, bool brief)
{
	static const char *const BASE_BY[] = { "none", "identity", "owner" };
	static const char *const STK_BY[] = { "none", "serial", "device", "owner" };
	const struct omcid_profile *p = &c->prof;
	const struct omcid_persona *d = p->base, *s = p->stack;
	const struct omcid_library *lib = c->from_uci ? c->lib : omcid_library_current();
	struct pview v;
	struct chg_doc cd = { rb, 0, 0, brief };
	view_build(&v, c, o);
	rb->table_open(rb->u, "persona");
	rb->u32(rb->u, "v", OMCID_PROFILE_DOC_V);
	rb->str(rb->u, "key", p->key);               /* (personal: it covers the label values) */
	rb->str(rb->u, "model_key", p->model_key);
	omcid_rb_kstr(rb, "name", d ? d->name : NULL);
	omcid_rb_kstr(rb, "label", d ? d->label : NULL);
	omcid_rb_kstr(rb, "oem", d ? d->oem : NULL);
	rb->table_open(rb->u, "base");
	rb->str(rb->u, "by", BASE_BY[p->base_by % 3u]);
	rb->boolean(rb->u, "local", d && d->local);
	omcid_rb_kstr(rb, "key", p->base_key);
	rb->table_open(rb->u, "option");
	omcid_rb_kstr(rb, "value", v.uci ? c->persona_opt : NULL);
	rb->boolean(rb->u, "rejected", v.uci && p->base_bad);
	rb->table_close(rb->u);
	if (v.uci && p->matched) {
		rb->table_open(rb->u, "matched");   /* (personal: the configured identity's vendor id and equipment id prefix) */
		rb->str(rb->u, "device", p->matched->name);
		omcid_rb_kstr(rb, "label", p->matched->label);
		omcid_rb_kstr(rb, "vendor_id", p->matched_id ? p->matched_id->vendor : NULL);
		omcid_rb_kstr(rb, "equipment_id_prefix", p->matched_id ? p->matched_id->equip : NULL);
		rb->table_close(rb->u);
	} else {
		rb->null(rb->u, "matched");
	}
	if (v.uci && p->idmatch >= 0)
		rb->boolean(rb->u, "identity_match", p->idmatch == 1);
	else
		rb->null(rb->u, "identity_match");
	rb->table_close(rb->u);
	rb->table_open(rb->u, "stack");
	omcid_rb_kstr(rb, "name", s ? s->name : NULL);
	omcid_rb_kstr(rb, "label", s ? s->label : NULL);
	omcid_rb_kstr(rb, "maker", s ? s->maker : NULL);
	omcid_rb_kstr(rb, "stack", s ? s->stack : NULL);
	rb->str(rb->u, "by", STK_BY[p->stack_by % 4u]);
	omcid_rb_kstr(rb, "serial_maker_code", v.uci ? c->serial_prefix : NULL);   /* (personal) */
	omcid_rb_kstr(rb, "answers", s && s->answers_ev >= 0 ? ACC_W[s->answers % 3u] : NULL);
	rb->table_close(rb->u);
	rb->table_open(rb->u, "evidence");
	omcid_rb_kstr(rb, "match", d ? ev_word(d->evidence) : NULL);
	rb->u32(rb->u, "lines", d ? d->nlines : 0u);
	evfrom_render(rb, "from", d);
	rb->table_close(rb->u);
	rb->array_open(rb->u, "presented");
	for (u32 i = 0; i < OMCID_PV__N; i++) {
		const struct pv_row *r = &v.row[i];
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "id", r->f->id);
		rb->str(rb->u, "class", d12_of(r->f));
		rb->str(rb->u, "pclass", r->f->pclass);
		omcid_rb_kstr(rb, "me", r->f->me);
		val_render(rb, "value", "hex", &r->val);
		rb->str(rb->u, "from", BY_W[r->from % 4u]);
		val_render(rb, "base", NULL, &r->base);
		rb->str(rb->u, "uci", r->f->uci);
		omcid_rb_kstr(rb, "runs", r->runs);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->table_open(rb->u, "shape");
	rb->str(rb->u, "from", BY_W[(v.uci ? p->shape_from : (u8)OMCID_BY_OWNER) % 4u]);
	omcid_rb_kstr(rb, "template", v.tmpl);
	omcid_rb_kstr(rb, "uni_type", v.uni_type);
	omcid_rb_kstr(rb, "veip_layout", v.veip_layout);
	if (v.slot >= 0)
		rb->u32(rb->u, "pon_slot", (u32)v.slot);
	else
		rb->null(rb->u, "pon_slot");
	if (v.ip_hosts >= 0)
		rb->u32(rb->u, "ip_hosts", (u32)v.ip_hosts);
	else
		rb->null(rb->u, "ip_hosts");
	rb->array_open(rb->u, "unused");
	for (u32 i = 0; i < v.nunused; i++) {
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "uci", v.unused[i].uci);
		rb->str(rb->u, "why", v.unused[i].why);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->table_close(rb->u);
	/* TASKS #689 (W1066): the answer rule in force — the default policy unless the owner or the base states another */
	rb->str(rb->u, "accept", ACC_W[p->accept % 3u]);
	rb->str(rb->u, "accept_from", BY_W[p->accept_from % 4u]);
	/* TASKS #688: a reboot of ours sends a Dying_Gasp first (omng_line.h) — the decision omng_reboot.c reads from here
	 * (omng_line_doc_dying_gasp; a re-registration never sends one, W1107). The only boolean "dying_gasp" member. */
	rb->boolean(rb->u, "dying_gasp", p->dying_gasp);
	rb->str(rb->u, "dying_gasp_from", BY_W[p->dying_gasp_from % 4u]);
	rb->array_open(rb->u, "facts");
	facts_render(rb, p);
	rb->array_close(rb->u);
	rb->array_open(rb->u, "changes");
	changes_walk(&v, chg_render, &cd);
	rb->array_close(rb->u);
	rb->u32(rb->u, "changes_n", cd.applied);
	rb->u32(rb->u, "changes_more", cd.more);   /* row items not listed (the file's brief form; 0 = every one is) */
	/* what the router must do outside OMCI: the base's advice, shown — the module applies none of it */
	rb->array_open(rb->u, "router_advice");
	for (u32 i = 0; d && i < d->nadvice; i++)
		advice_render(rb, &d->advice[i], true);
	rb->array_close(rb->u);
	/* W1091: the library this configuration was resolved with, and (W1189) every file of the owner's local profiles it read
	 * or refused (omcid_library.h). The devices and stacks themselves are the library document's (library.json) */
	rb->table_open(rb->u, "library");
	rb->str(rb->u, "file", OMCID_LIB_SHIPPED);
	rb->boolean(rb->u, "loaded", lib && lib->loaded);
	omcid_rb_kstr(rb, "error", lib ? lib->error : NULL);
	rb->u32(rb->u, "devices", lib ? lib->ndev : 0u);
	rb->u32(rb->u, "stacks", lib ? lib->n - lib->ndev : 0u);
	rb->array_open(rb->u, "local");
	for (u32 i = 0; lib && i < lib->nlocal; i++) {
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "file", lib->local[i].file);
		omcid_rb_kstr(rb, "name", lib->local[i].name);
		rb->boolean(rb->u, "loaded", lib->local[i].loaded);
		omcid_rb_kstr(rb, "error", lib->local[i].error);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->table_close(rb->u);
	/* what the OLT can provision and read back, and the module never delivers (stored only): a template device's sinks
	 * (while its template is the shape) and its own classes */
	rb->array_open(rb->u, "not_delivered");
	for (u32 i = 0; d && d->mib && omcid_prof_on(p, OMCID_PF_SINK, OMCID_PSRC_DEV) && i < d->nsink; i++) {
		const struct omcid_model_class *mc = omcid_model_find(d->sink[i]);
		rb->table_open(rb->u, NULL);
		rb->u32(rb->u, "class", d->sink[i]);
		omcid_rb_kstr(rb, "name", mc ? mc->name : NULL);
		rb->table_close(rb->u);
	}
	for (u32 src = OMCID_PSRC_DEV; d && d->mib && src <= OMCID_PSRC_DEV_HELD; src++) {
		const struct omcid_persona *q = omcid_prof_src(p, src);
		for (u32 i = 0; omcid_prof_on(p, OMCID_PF_CLASSES, src) && i < q->nclasses; i++) {
			const struct me_class *k = &q->classes[i].cls;
			if (!k->attrs)
				continue;   /* a fact about a modelled class (its access / absent attributes): delivered as omcid's own */
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "class", k->class_id);
			omcid_rb_kstr(rb, "name", k->name);
			rb->table_close(rb->u);
		}
	}
	rb->array_close(rb->u);
	omcid_persona_record_render(rb);
	rb->table_close(rb->u);
}

/* =================================================================================================== THE SUGGESTED ANSWERS */
/* W1230 (omcid_profile.h omcid_profile_suggest_render): one request of the ledger and the answer row offered for it */
struct sug {
	const struct omcid_asked_row *r;
	struct omng_prow row;
	char text[32];
	s8  src;                                 /* the source whose fact gives the result (OMCID_PSRC_*), -1 = none: no evidence */
	u8  ev;                                  /* that fact's evidence (OMCID_PEV_*) */
	u8  why_not;                             /* why that fact is not in force (OMCID_PW_*) */
};

/* the OMNG_PACT_* of an OMCI action, -1 = an action an answer row cannot name */
static int pact_of(u8 action)
{
	for (u8 a = 0; a < OMNG_PACT__N; a++)
		if (omcid_profile_pact(a) == action)
			return a;
	return -1;
}

/* the evidence the profile's sources give for (cls, action, inst), in force or not: a fixed answer (the most specific of the
 * first source that has one), else a refusal row with a result of its own. true + *x filled; *on = that fact is in force */
static bool sug_evidence(const struct omcid_profile *p, u16 cls, u8 action, u16 inst, struct sug *x, bool *on)
{
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		const struct omcid_fixed_answer *fa = NULL;
		int best = -1;
		for (u32 i = 0; q && i < q->nfixed; i++) {
			const struct omcid_fixed_answer *f = &q->fixed[i];
			int k;
			if (f->cls != cls || f->action != action || (!f->any_inst && f->inst != inst))
				continue;
			k = (f->any_inst ? 0 : 2) + (f->mask ? 1 : 0);
			if (k > best) {
				best = k;
				fa = f;
			}
		}
		if (fa) {
			x->row.any_inst = fa->any_inst;
			x->row.inst = fa->any_inst ? 0 : fa->inst;
			x->row.mask = fa->mask;
			x->row.result = fa->result;
			x->src = (s8)s;
			x->ev = fa->evidence;
			x->why_not = p->why[s][OMCID_PF_FIXED];
			*on = omcid_prof_on(p, OMCID_PF_FIXED, s);
			return true;
		}
	}
	for (u32 s = 0; s < OMCID_PSRC__N; s++) {
		const struct omcid_persona *q = omcid_prof_src(p, s);
		for (u32 i = 0; q && action < 32u && i < q->nrefusals; i++) {
			const struct omcid_refusal_row *f = &q->refusals[i];
			if (f->cls != cls || !(f->actions & (1u << action)) || f->result < 0)
				continue;   /* (result -1 = omcid's own answer: no result of the OEM's to offer) */
			x->row.result = (u8)f->result;
			x->src = (s8)s;
			x->ev = f->evidence;
			x->why_not = p->why[s][OMCID_PF_REFUSALS];
			*on = omcid_prof_on(p, OMCID_PF_REFUSALS, s);
			return true;
		}
	}
	return false;
}

/* the OLT reacted most to: a MIB reset after it, then a repeat, then how often it asked; then the class */
static bool sug_before(const struct sug *a, const struct sug *b)
{
	if (a->r->reset != b->r->reset)
		return a->r->reset > b->r->reset;
	if (a->r->retried != b->r->retried)
		return a->r->retried > b->r->retried;
	if (a->r->n != b->r->n)
		return a->r->n > b->r->n;
	return a->r->cls < b->r->cls;
}

void omcid_profile_suggest_render(const struct omcid_rb_ops *rb, const struct omcid_profile *p)
{
	static struct sug c[OMCID_ASKED_ROWS];
	static const char *const SRC_W[OMCID_PSRC__N] = { "device", "device", "stack", "stack" };
	const struct omcid_asked_row *r;
	u32 n = 0, out = 0;
	for (u32 i = 0; (r = omcid_asked_row_at(i)) != NULL && n < ARRAY_LEN(c); i++) {
		struct sug x;
		struct omng_prow back;
		u16 probe = r->ninst ? r->inst[0] : 0;
		int pact = pact_of(r->action);
		bool on = false, dup = false;
		u8 res;
		if ((r->kind != OMCID_ASK_REFUSED && r->kind != OMCID_ASK_KEPT) || pact < 0)
			continue;
		/* the profile answers it already: an owner's row, or a fixed answer of the stock ONT in force */
		if (omcid_prof_fixed(p, r->cls, r->action, probe, 0, &res, NULL))
			continue;
		memset(&x, 0, sizeof x);
		x.r = r;
		x.row.kind = OMNG_PROW_ANSWER;
		x.row.cls = r->cls;
		x.row.action = (u8)pact;
		x.row.any_inst = !(r->ninst == 1 && !r->inst_more);
		x.row.inst = x.row.any_inst ? 0 : r->inst[0];
		x.src = -1;
		if (sug_evidence(p, r->cls, r->action, probe, &x, &on)) {
			if (on)
				continue;   /* the stock ONT's own answer is in force (a refusal it documents: it refuses too) */
		} else if (r->kind == OMCID_ASK_REFUSED) {
			x.row.result = OMCI_MR_OK;   /* no evidence: done, instead of the refusal */
		} else if (r->own != 0xffu && r->own != OMCI_MR_OK) {
			x.row.result = r->own;      /* no evidence: what the module's own path answered before the default policy kept it */
		} else {
			continue;
		}
		if (x.row.mask && !omng_prow_action_masked(x.row.action))
			x.row.mask = 0;
		/* THE row grammar both ways: a row it would not take back is not offered */
		omng_prow_format(&x.row, x.text, sizeof x.text);
		if (!omng_prow_parse(OMNG_PROW_ANSWER, x.text, &back, NULL, 0) || back.cls != x.row.cls || back.action != x.row.action ||
		    back.any_inst != x.row.any_inst || back.inst != x.row.inst || back.mask != x.row.mask || back.result != x.row.result)
			continue;
		for (u32 k = 0; k < n && !dup; k++)
			dup = str_eq(c[k].text, x.text);
		if (dup)
			continue;
		c[n++] = x;
	}
	/* insertion sort: n is at most the ledger's rows */
	for (u32 i = 1; i < n; i++) {
		struct sug t = c[i];
		u32 k = i;
		for (; k > 0 && sug_before(&t, &c[k - 1]); k--)
			c[k] = c[k - 1];
		c[k] = t;
	}
	rb->array_open(rb->u, "suggest");
	for (u32 i = 0; i < n && out < OMCID_SUGGEST_MAX; i++, out++) {
		const struct sug *x = &c[i];
		const struct omcid_model_class *mc = omcid_model_find(x->r->cls);
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "row", x->text);
		rb->u32(rb->u, "class", x->r->cls);
		omcid_rb_kstr(rb, "name", mc && mc->name ? mc->name : NULL);
		rb->str(rb->u, "action", omcid_asked_action_name(x->r->action));
		if (x->row.any_inst)
			rb->null(rb->u, "inst");
		else
			rb->u32(rb->u, "inst", x->row.inst);
		rb->u32(rb->u, "result", x->row.result);
		rb->str(rb->u, "answer", omcid_asked_kind_name(x->r->kind));
		omcid_rb_kstr(rb, "why", omcid_asked_why_name(x->r->why));
		rb->u32(rb->u, "n", x->r->n);
		rb->u32(rb->u, "retried", x->r->retried);
		rb->u32(rb->u, "reset", x->r->reset);
		if (x->src >= 0) {
			rb->str(rb->u, "evidence", ev_word(x->ev));
			rb->str(rb->u, "source", SRC_W[x->src]);
			omcid_rb_kstr(rb, "not_in_force", omcid_profile_why_text(x->why_not));
		} else {
			rb->null(rb->u, "evidence");
			rb->null(rb->u, "source");
			rb->null(rb->u, "not_in_force");
		}
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->u32(rb->u, "suggest_more", n > out ? n - out : 0u);
}

/* =================================================================================================== THE DRAFT'S ANSWER */
void omcid_profile_draft_render(const struct omcid_rb_ops *rb, const struct omcid_cfg *now, const struct omcid_opts *now_o,
				const struct omcid_cfg *dc, const struct omcid_opts *dc_o, const struct omng_draft *d)
{
	static struct omcid_rl_plan pl;
	rb->boolean(rb->u, "ok", true);
	rb->boolean(rb->u, "same", now->from_uci && str_eq(now->prof.key, dc->prof.key));
	/* THE validator's verdict per option of the draft: what Save & Apply (config_onu's key check) and the journal would refuse */
	rb->array_open(rb->u, "checks");
	for (u32 i = 0; d && i < d->n; i++) {
		char why[200] = "";
		int r = d->kv[i].val[0] ? gk_check(d->kv[i].key, d->kv[i].val, NULL, NULL, why, sizeof why) : GK_OK;
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "uci", d->kv[i].key);
		rb->boolean(rb->u, "ok", r == GK_OK);
		omcid_rb_kstr(rb, "why", r == GK_OK ? NULL : why);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	/* what a Save & Apply of the draft would do, by effect: the reload's own plan against the configuration in force */
	omcid_rl_plan(&pl, now, now_o, dc, dc_o);
	rb->table_open(rb->u, "plan");
	rb->array_open(rb->u, "reregister");
	for (u32 i = 0; i < pl.n; i++)
		rb->str(rb->u, NULL, pl.rereg[i]);
	rb->array_close(rb->u);
	rb->array_open(rb->u, "live");
	for (u32 i = 0; i < pl.nlive; i++)
		rb->str(rb->u, NULL, pl.live[i]);
	rb->array_close(rb->u);
	rb->array_open(rb->u, "refused");
	for (u32 i = 0; i < pl.nref; i++) {
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "key", pl.ref[i].key);
		rb->str(rb->u, "why", pl.ref[i].why);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->table_close(rb->u);
	omcid_profile_render(rb, dc, dc_o, false);
	omcid_profile_suggest_render(rb, &dc->prof);
}

/* =================================================================================================== THE LIBRARY DOCUMENT */
void omcid_profile_library_render(const struct omcid_rb_ops *rb, const struct omcid_library *lib)
{
	static const char *const LV[OMCID_PL__N] = { "vendor_id", "equipment_id", "ont_version", "sw_version", "sw_version2" };
	const char *const *w;
	rb->u32(rb->u, "v", 1);
	rb->array_open(rb->u, "devices");
	for (u32 i = 0; lib && i < lib->ndev; i++) {
		const struct omcid_persona *d = &lib->p[i];
		bool any = false;
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "name", d->name);
		omcid_rb_kstr(rb, "label", d->label);   /* (personal: a local profile's is the owner's own text) */
		/* a local entry lists its name and label only (W1189 §1.5): what it holds is its owner's */
		omcid_rb_kstr(rb, "oem", d->local ? NULL : d->oem);
		omcid_rb_kstr(rb, "evidence", d->local ? NULL : ev_word(d->evidence));
		evfrom_render(rb, "evidence_from", d);
		rb->u32(rb->u, "lines", d->local ? 0u : d->nlines);
		rb->array_open(rb->u, "operators");
		for (u32 k = 0; !d->local && k < d->noperators; k++)
			rb->str(rb->u, NULL, d->operators[k]);
		rb->array_close(rb->u);
		omcid_rb_kstr(rb, "stack", d->local ? NULL : d->stack_name);
		rb->boolean(rb->u, "template", !d->local && d->mib != NULL);
		rb->boolean(rb->u, "auto", omcid_persona_automatic(d));
		rb->boolean(rb->u, "local", d->local);
		for (u32 k = 0; k < OMCID_PL__N; k++)
			any = any || d->sample[k];
		if (any && !d->local) {
			rb->table_open(rb->u, "label_values");
			for (u32 k = 0; k < OMCID_PL__N; k++)
				omcid_rb_kstr(rb, LV[k], d->sample[k]);
			rb->table_close(rb->u);
		} else {
			rb->null(rb->u, "label_values");
		}
		rb->boolean(rb->u, "router_advice", !d->local && d->nadvice != 0);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->array_open(rb->u, "stacks");
	for (u32 i = lib ? lib->ndev : 0; lib && i < lib->n; i++) {
		const struct omcid_persona *s = &lib->p[i];
		rb->table_open(rb->u, NULL);
		rb->str(rb->u, "name", s->name);
		omcid_rb_kstr(rb, "label", s->label);
		omcid_rb_kstr(rb, "maker", s->maker);
		omcid_rb_kstr(rb, "stack", s->stack);
		rb->array_open(rb->u, "prefixes");
		for (u32 k = 0; k < s->nprefixes; k++)
			rb->str(rb->u, NULL, s->prefixes[k]);
		rb->array_close(rb->u);
		rb->table_close(rb->u);
	}
	rb->array_close(rb->u);
	rb->array_open(rb->u, "quirks");
	for (w = omng_prow_quirk_words(); *w; w++)
		rb->str(rb->u, NULL, *w);
	rb->array_close(rb->u);
	rb->array_open(rb->u, "facts");
	for (w = omng_prow_fact_words(); *w; w++)
		rb->str(rb->u, NULL, *w);
	rb->array_close(rb->u);
	rb->array_open(rb->u, "actions");
	for (w = omng_prow_action_words(); *w; w++)
		rb->str(rb->u, NULL, *w);
	rb->array_close(rb->u);
}

/* =================================================================================================== THE EXPORT */
/* the export's members through the reply builder (ONE renderer: JSON text for `omcid --profile-export`, a blob for the ubus
 * method `profile_export`). A text that is not UTF-8 cannot travel as JSON: the export refuses (text_ok) */
static bool text_ok(const char *s)
{
	for (const u8 *q = (const u8 *)(s ? s : ""); *q;) {
		u8 ch = *q;
		u32 need = ch < 0x80 ? 0 : ch >= 0xc2 && ch < 0xe0 ? 1 : ch >= 0xe0 && ch < 0xf0 ? 2 : ch >= 0xf0 && ch <= 0xf4 ? 3 : 9;
		u32 cp = need == 1 ? ch & 0x1fu : need == 2 ? ch & 0x0fu : ch & 0x07u, k = 1;
		if (!need) {
			q++;
			continue;
		}
		for (; need != 9 && k <= need && (q[k] & 0xc0) == 0x80; k++)
			cp = cp << 6 | (q[k] & 0x3fu);
		if (need == 9 || k != need + 1u || (need == 2 && cp < 0x800u) || (need == 3 && (cp < 0x10000u || cp > 0x10ffffu)) ||
		    (cp >= 0xd800u && cp <= 0xdfffu))
			return false;
		q += need + 1u;
	}
	return true;
}

static void x_ids(const struct omcid_rb_ops *rb, const char *key, const u16 *a, u32 n)
{
	rb->array_open(rb->u, key);
	for (u32 i = 0; i < n; i++)
		rb->u32(rb->u, NULL, a[i]);
	rb->array_close(rb->u);
}

/* a fact object {"v": [ids]} */
static void x_ids_fact(const struct omcid_rb_ops *rb, const char *key, const u16 *a, u32 n)
{
	rb->table_open(rb->u, key);
	x_ids(rb, "v", a, n);
	rb->table_close(rb->u);
}

static void x_attr_list(const struct omcid_rb_ops *rb, const char *key, u16 mask)
{
	if (!mask)
		return;
	rb->array_open(rb->u, key);
	for (u32 n = 1; n <= 16; n++)
		if (mask & (0x8000u >> (n - 1u)))
			rb->u32(rb->u, NULL, n);
	rb->array_close(rb->u);
}

/* one class fact as a `classes` entry (omcid_library.c one_class is its reader); owner = the persona whose get_values go
 * with it */
static void x_class(const struct omcid_rb_ops *rb, const struct omcid_persona *owner, const struct omcid_lib_class *lc)
{
	const struct me_class *k = &lc->cls;
	const struct me_class *layout = k->attrs ? k : NULL;
	bool any = false;
	if (!layout) {
		const struct omcid_model_class *mc = omcid_model_find(k->class_id);
		layout = mc ? mc->fallback : NULL;
	}
	rb->table_open(rb->u, NULL);
	rb->u32(rb->u, "class", k->class_id);
	if (k->name && k->attrs)
		rb->str(rb->u, "name", k->name);
	if (k->attrs) {
		if (k->actions[OMCI_ACT_CREATE])
			rb->boolean(rb->u, "creatable", true);
		rb->array_open(rb->u, "attrs");
		for (u8 i = 0; i < k->nattr; i++) {
			const struct me_attr *a = &k->attrs[i];
			u16 bit = (u16)(0x8000u >> (a->number - 1u));
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "n", a->number);
			if (a->name)
				rb->str(rb->u, "name", a->name);
			rb->u32(rb->u, "size", a->size);
			rb->str(rb->u, "access", (k->sbc_mask & bit) ? "RWS" : a->writable ? "RW" : "R");
			if (k->tbl && (k->tbl->tbl_mask & bit))
				rb->boolean(rb->u, "table", true);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	}
	for (u32 i = 0; owner && i < owner->ngets; i++)
		any = any || owner->gets[i].cls == k->class_id;
	if (any) {
		rb->array_open(rb->u, "get_values");
		for (u32 i = 0; i < owner->ngets; i++)
			if (owner->gets[i].cls == k->class_id) {
				rb->table_open(rb->u, NULL);
				rb->u32(rb->u, "n", owner->gets[i].attr);
				rb->hex(rb->u, "hex", owner->gets[i].v, owner->gets[i].len);
				rb->table_close(rb->u);
			}
		rb->array_close(rb->u);
	}
	if (lc->def && lc->def_mask && layout) {
		rb->array_open(rb->u, "defaults");
		for (u8 i = 0; i < layout->nattr; i++) {
			const struct me_attr *a = &layout->attrs[i];
			if (!(lc->def_mask & (0x8000u >> (a->number - 1u))))
				continue;
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "n", a->number);
			rb->hex(rb->u, "hex", lc->def + a->offset, a->size);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	}
	if (!k->attrs && (lc->wr_on | lc->wr_off)) {
		rb->array_open(rb->u, "access");
		for (u32 n = 1; n <= 16; n++) {
			u16 bit = (u16)(0x8000u >> (n - 1u));
			if (!((lc->wr_on | lc->wr_off) & bit))
				continue;
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "n", n);
			rb->str(rb->u, "access", (lc->wr_on & bit) ? "RW" : "R");
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	}
	if (!k->attrs) {
		x_attr_list(rb, "absent", lc->absent);
		x_attr_list(rb, "present", lc->present);
	}
	if (lc->nrefuse) {
		rb->array_open(rb->u, "refuse");
		for (u8 i = 0; i < lc->nrefuse; i++) {
			const struct omcid_val_refusal *r = &lc->refuse[i];
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "n", r->n);
			rb->u32(rb->u, "min", r->min);
			rb->u32(rb->u, "max", r->max);
			rb->u32(rb->u, "result", r->result);
			if (r->olt_maker)
				rb->str(rb->u, "olt", "maker");
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	}
	rb->table_close(rb->u);
}

/* a label value as the option's text: the text in force when one is taken, else the presented bytes rendered */
static void x_label(const struct omcid_rb_ops *rb, const char *key, const struct omcid_cfg *c, u32 which, const struct pval *val)
{
	static const char *const OPT[] = { "gpon.onu.vendor_id", "gpon.onu.equipment_id", "gpon.onu.ont_version" };
	const char *t = omcid_cfg_label_text(c, which, NULL);
	char cut[PV_TEXT];
	if (t && gk_check(OPT[which], t, NULL, NULL, NULL, 0) == GK_OK) {
		rb->str(rb->u, key, t);
		return;
	}
	if (!val->known || !val->nbytes)
		return;
	/* (a value only its padding rule presents: the bytes the OLT reads, without the padding the import adds again) */
	strlcpy(cut, val->text, sizeof cut);
	for (size_t n = strlen(cut); n && cut[n - 1] == ' '; n--)
		cut[n - 1] = 0;
	if (cut[0])
		rb->str(rb->u, key, cut);
}

struct chg_x { const struct omcid_rb_ops *rb; bool stack_rows; };
static void chg_export(void *u, const struct pv_change *c)
{
	struct chg_x *cx = u;
	const struct omcid_rb_ops *rb = cx->rb;
	bool row = c->item[0] != 0, stack_row = row && str_eq(c->uci, ROW_UCI[OMNG_PROW_FACT]) && !strncmp(c->item + 1, "stack.", 6);
	if (c->state != OMCID_CS_APPLIED)
		return;
	if (cx->stack_rows) {
		if (stack_row)
			rb->str(rb->u, NULL, c->item);
		return;
	}
	rb->table_open(rb->u, NULL);
	rb->str(rb->u, "field", c->f->id);
	if (row) {
		rb->str(rb->u, "row", c->item);
	} else {
		omcid_rb_kstr(rb, "from", c->from_v && c->from_v->known ? c->from_v->text : NULL);
		rb->str(rb->u, "to", c->to_v && c->to_v->known && c->to_v->text[0] ? c->to_v->text : c->value);
	}
	rb->table_close(rb->u);
}

static int x_refuse(char *why, size_t cap, const char *text)
{
	if (why && cap)
		snprintf(why, cap, "%s", text);
	return -1;
}

int omcid_profile_export_rb(const struct omcid_rb_ops *rb, const struct omcid_cfg *c, char *why, size_t cap)
{
	static const char *const CARD[] = { "0", "1", "all" };
	u16 ids[EFF_IDS];
	const struct omcid_profile *p = &c->prof;
	const struct omcid_persona *d = p->base, *s = p->stack;
	struct eff_fixed fx[3u * OMNG_PROW_MAX];
	struct omcid_lib_class tmp;
	struct chg_x cx = { rb, false };
	struct pview v;
	char name[28];
	const char *w;
	u32 n, nf, from_stack = 0, bit, mstack = 0;
	bool set, dev_set = false, shape_own;
	if (why && cap)
		why[0] = 0;
	if (!c->from_uci)
		return x_refuse(why, cap, "omcid was started with a MIB file on its command line: it reads no configuration to export");
	view_build(&v, c, NULL);
	shape_own = p->shape_device && d && d->mib;
	if ((shape_own && !text_ok(d->mib)) || (d && (!text_ok(d->label) || !text_ok(d->oem))))
		return x_refuse(why, cap, "a text of the profile holds a byte that is no text (not UTF-8): it cannot be exported");
	n = eff_fixed(p, fx, (u32)ARRAY_LEN(fx), &from_stack);
	if (from_stack > OMNG_PROW_MAX)
		return x_refuse(why, cap, "the answer rows and the device's fixed answers are more than an export holds (32)");
	if (d && d->local)
		strlcpy(name, d->name, sizeof name);
	else
		snprintf(name, sizeof name, "x_%.22s", d ? d->name : "profile");
	/* ---- the device: a DEVICE entry of the library's schema, every model field resolved and folded ---- */
	rb->table_open(rb->u, "device");
	rb->str(rb->u, "name", name);
	rb->str(rb->u, "label", d ? d->label : "This module's own profile");
	if (d && d->oem)
		rb->str(rb->u, "oem", d->oem);
	rb->str(rb->u, "evidence", "provisional");
	if (s)
		rb->str(rb->u, "stack", s->name);
	/* the label values in force (the owner's, else the base's sample); a software version goes into the ME 7 picture when
	 * the base has one */
	rb->table_open(rb->u, "label_values");
	x_label(rb, "vendor_id", c, OMCID_PL_VENDOR, &v.row[OMCID_PV_VENDOR].val);
	x_label(rb, "equipment_id", c, OMCID_PL_EQUIP, &v.row[OMCID_PV_EQUIP].val);
	x_label(rb, "ont_version", c, OMCID_PL_VERSION, &v.row[OMCID_PV_VERSION].val);
	if (!omcid_prof_on(p, OMCID_PF_SWIMG, OMCID_PSRC_DEV)) {
		const char *s0 = omcid_cfg_sw_text(c, 0, NULL), *s1 = omcid_cfg_sw_text(c, 1, NULL);
		if (s0)
			rb->str(rb->u, "sw_version", s0);
		if (s1 && !(s0 && str_eq(s0, s1)))   /* (image 1 takes image 0's unless it has its own) */
			rb->str(rb->u, "sw_version2", s1);
	}
	rb->table_close(rb->u);
	if (d && d->nadvice) {
		rb->array_open(rb->u, "router_advice");
		for (u32 i = 0; i < d->nadvice; i++)
			advice_render(rb, &d->advice[i], true);
		rb->array_close(rb->u);
	}
	/* the scalars, resolved (the OMCC version even when the stack gives it) */
	if (v.row[OMCID_PV_OMCC].val.known && p->from[OMCID_PV_OMCC] != OMCID_BY_MODULE)
		rb->u32(rb->u, "omcc", v.row[OMCID_PV_OMCC].val.bytes[0]);
	if (c->id.tm >= 0)
		rb->u32(rb->u, "tm_option", (u32)c->id.tm);
	if (p->from[OMCID_PV_PAD] != OMCID_BY_MODULE)
		rb->str(rb->u, "ident_pad", c->id.pad_space ? "space" : "nul");
	if (p->from[OMCID_PV_CARD] != OMCID_BY_MODULE)
		rb->str(rb->u, "cp_hw_ver_sync", CARD[c->id.me6 % 3u]);
	if (p->from[OMCID_PV_IOP] != OMCID_BY_MODULE && v.row[OMCID_PV_IOP].val.known) {
		u32 m = 0;
		(void)parse_u32_full(v.row[OMCID_PV_IOP].val.text, 10, &m);
		rb->u32(rb->u, "iop_mask", m);
	}
	if (p->accept_from != OMCID_BY_MODULE)
		rb->str(rb->u, "accept", ACC_W[p->accept % 3u]);
	if (p->dying_gasp_from != OMCID_BY_MODULE)
		rb->boolean(rb->u, "dying_gasp", p->dying_gasp);
	/* the shape (R4): the base's own template inline, a template of /etc/mibs by its name, else the module's options */
	if (shape_own) {
		rb->str(rb->u, "mib_text", d->mib);
	} else {
		if (c->tmpl_src != OMCID_SRC_AUTO)
			rb->str(rb->u, "module_mib", v.tmpl);
		else if (v.uni_type && (str_eq(v.uni_type, "veip") || c->uni_type[0] || (d && d->uni_type)))
			rb->str(rb->u, "uni_type", v.uni_type);
		if (c->tmpl_src == OMCID_SRC_AUTO && v.prx126)
			rb->str(rb->u, "veip_layout", "prx126");
		/* (the prx126 layout's own slot 14 is the layout's: not a value of its own) */
		if (c->xf.slot >= 0 && !(v.prx126 && c->xf.slot == 14 && (!c->pon_slot[0] || c->slot_bad) && !(d && d->pon_slot)))
			rb->u32(rb->u, "pon_slot", (u32)c->xf.slot);
		if (c->xf.ip_hosts)
			rb->u32(rb->u, "ip_hosts", c->xf.ip_hosts);
	}
	if (omcid_prof_on(p, OMCID_PF_ROUTER, OMCID_PSRC_DEV))
		rb->u32(rb->u, "router_point", d->router_cls);
	if (omcid_prof_on(p, OMCID_PF_SINK, OMCID_PSRC_DEV))
		x_ids(rb, "sink_classes", d->sink, d->nsink);
	if (omcid_prof_on(p, OMCID_PF_ME_TYPES, OMCID_PSRC_DEV))
		x_ids(rb, "me_types", d->me_types, d->nme_types);
	if (omcid_prof_on(p, OMCID_PF_SWIMG, OMCID_PSRC_DEV)) {
		rb->array_open(rb->u, "sw_images");
		for (u32 i = 0; i < d->nswimg; i++) {
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "image", i);
			/* (the owner's software version, when one is typed, is what the OLT reads: folded into the picture) */
			rb->hex(rb->u, "version", c->id.sw_set[i] ? c->id.sw[i] : d->swimg[i].version, 14);
			rb->u32(rb->u, "committed", d->swimg[i].committed);
			rb->u32(rb->u, "active", d->swimg[i].active);
			rb->u32(rb->u, "valid", d->swimg[i].valid);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	}
	if (omcid_prof_on(p, OMCID_PF_READINGS, OMCID_PSRC_DEV)) {
		rb->array_open(rb->u, "test_readings");
		for (u32 i = 0; i < d->nreadings; i++) {
			const u8 b[2] = { (u8)(d->readings[i].value >> 8), (u8)d->readings[i].value };
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "type", d->readings[i].type);
			rb->hex(rb->u, "hex", b, 2);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	}
	/* the quirks: stated by the device entry when they differ from what the stack alone would give (the stack's own stay
	 * the stack's: the import names the same stack and its rows) */
	for (u32 src = OMCID_PSRC_STK; !omcid_prof_own_rule(p) && src <= OMCID_PSRC_STK_HELD; src++) {
		const struct omcid_persona *q = omcid_prof_src(p, src);
		if (q && stated(q, OMCID_PF_QUIRKS) && p->why[src][OMCID_PF_QUIRKS] != OMCID_PW_ASIDE &&
		    p->why[src][OMCID_PF_QUIRKS] != OMCID_PW_PROVISIONAL)
			mstack |= q->quirks;
	}
	if (p->quirks != mstack || p->quirks_src <= OMCID_PSRC_DEV_HELD) {   /* profile-mutant:fold_quirks */
		rb->array_open(rb->u, "quirks");
		for (u32 i = 0; (w = omcid_library_quirk_word(i, &bit)) != NULL; i++)
			if ((p->quirks & bit) == bit)
				rb->str(rb->u, NULL, w);
		rb->array_close(rb->u);
	}
	/* the class set: the device's own, the owner's persona_class rows folded in (a stated set as known_classes, else the
	 * classes it lacks as absent_classes) */
	for (u32 src = OMCID_PSRC_DEV; src <= OMCID_PSRC_DEV_HELD; src++)
		dev_set = dev_set || omcid_prof_on(p, OMCID_PF_KNOWN, src) || omcid_prof_on(p, OMCID_PF_ABSENT, src);
	if (dev_set || p->ncls) {
		n = eff_class_set(p, ids, &set);
		if (set)
			x_ids_fact(rb, "known_classes", ids, n);
		else if (n)
			x_ids_fact(rb, "absent_classes", ids, n);
	}
	/* the refusal rows, the fixed answers (the owner's persona_answer rows first), the class facts (the owner's persona_attr
	 * rows laid over), the extended lengths — the device's own, with its held ones that are in force */
	nf = 0;
	for (u32 src = OMCID_PSRC_DEV; src <= OMCID_PSRC_DEV_HELD; src++)
		nf += omcid_prof_on(p, OMCID_PF_REFUSALS, src) ? omcid_prof_src(p, src)->nrefusals : 0u;
	if (nf) {
		rb->array_open(rb->u, "refusals");
		for (u32 src = OMCID_PSRC_DEV; src <= OMCID_PSRC_DEV_HELD; src++) {
			const struct omcid_persona *q = omcid_prof_src(p, src);
			for (u32 i = 0; omcid_prof_on(p, OMCID_PF_REFUSALS, src) && i < q->nrefusals; i++) {
				rb->table_open(rb->u, NULL);
				rb->u32(rb->u, "class", q->refusals[i].cls);
				actions_render(rb, q->refusals[i].actions);
				if (q->refusals[i].result >= 0)
					rb->u32(rb->u, "result", (u32)q->refusals[i].result);
				rb->table_close(rb->u);
			}
		}
		rb->array_close(rb->u);
	}
	if (from_stack) {
		rb->array_open(rb->u, "fixed_answers");
		for (u32 i = 0; i < from_stack; i++) {
			rb->table_open(rb->u, NULL);
			rb->u32(rb->u, "class", fx[i].cls);
			rb->str(rb->u, "action", omcid_asked_action_name(fx[i].action));
			if (!fx[i].any_inst)
				rb->u32(rb->u, "instance", fx[i].inst);
			if (fx[i].mask)
				rb->u32(rb->u, "mask", fx[i].mask);
			rb->u32(rb->u, "result", fx[i].result);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
	}
	n = eff_class_ids(p, ids);
	nf = 0;
	for (u32 i = 0; i < n; i++) {
		u32 src = OMCID_PSRC__N;
		const struct omcid_persona *owner = class_owner(p, ids[i], &src);
		const struct omcid_lib_class *lc = omcid_prof_class_fact(p, ids[i], &tmp);
		/* the device's own entries, and every class an owner's row changes (a stack's entry then moves into the device) */
		if (!lc || (src >= OMCID_PSRC_STK && src < OMCID_PSRC__N && lc != &tmp))
			continue;
		if (!nf++)
			rb->array_open(rb->u, "classes");
		x_class(rb, owner, lc);
	}
	if (nf)
		rb->array_close(rb->u);
	for (u32 src = OMCID_PSRC_DEV; src <= OMCID_PSRC_DEV_HELD; src++) {
		const struct omcid_persona *q = omcid_prof_src(p, src);
		if (!omcid_prof_on(p, OMCID_PF_EXT_LEN, src))
			continue;
		rb->table_open(rb->u, "ext_lengths");
		rb->array_open(rb->u, "v");
		for (u32 i = 0; i < q->next_len; i++) {
			rb->table_open(rb->u, NULL);
			actions_render(rb, q->ext_len[i].actions);
			if (q->ext_len[i].results) {
				rb->array_open(rb->u, "result");
				for (u32 r = 0; r <= 9; r++)
					if (q->ext_len[i].results & (1u << r))
						rb->u32(rb->u, NULL, r);
				rb->array_close(rb->u);
			}
			rb->u32(rb->u, "len", q->ext_len[i].len);
			rb->table_close(rb->u);
		}
		rb->array_close(rb->u);
		rb->table_close(rb->u);
		break;
	}
	rb->table_close(rb->u);
	/* ---- what it was made from, and the owner's changes over it ---- */
	rb->table_open(rb->u, "based_on");
	omcid_rb_kstr(rb, "name", d ? d->name : NULL);
	omcid_rb_kstr(rb, "key", d ? p->base_key : NULL);
	omcid_rb_kstr(rb, "label", d ? d->label : NULL);
	rb->table_close(rb->u);
	rb->array_open(rb->u, "changes");
	changes_walk(&v, chg_export, &cx);
	rb->array_close(rb->u);
	/* the gpon.onu.persona_fact rows of scope stack: the one thing a device entry cannot fold */
	rb->array_open(rb->u, "stack_rows");
	cx.stack_rows = true;
	changes_walk(&v, chg_export, &cx);
	rb->array_close(rb->u);
	return 0;
}

int omcid_profile_export(const struct omcid_cfg *c, strbuf *out, char *why, size_t cap)
{
	struct omcid_rbjson j;
	const struct omcid_rb_ops *rb;
	int rc;
	sb_putc(out, '{');
	rb = omcid_rbjson_init(&j, out, false);
	rc = omcid_profile_export_rb(rb, c, why, cap);
	sb_puts(out, "}\n");
	if (rc == 0 && !sb_ok(out))
		rc = x_refuse(why, cap, "the export does not fit its buffer");
	return rc;
}
