/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_library.c — THE PERSONA LIBRARY's one loader (TASKS #694 / #695, W1091; library format 3: TASKS #734, W1189 §1.2; the
 * format and the rules: omcid_library.h). PURE tier: the files come through the caller's reader and lister.
 * OMCID-FIX(persona): stock2 has no persona and no library. */
#include "omcid.h"
#include "omcid_library.h"
#include "omcid_persona.h"
#include "omcid_table.h"
#include "omcid_asked.h"            /* THE action words: the ledger's (omcid_asked_action_name) */
#include "omcid_config.h"           /* OMCID_ME6_*: the modes a device's cp_hw_ver_sync names */
#include "../common/omng_prof_rows.h"
#include "../common/gpon_keys.h"
#include "../common/omng_ident.h"
#include "json/json.h"
#include "sha256/sha256.h"
#include "str/str.h"
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* the persona classes' handlers (omcid_persona.c; the tables name them) */
enum omci_result omcid_persona_tbl_copy(struct omci_ctx *ctx, struct mib *mib, struct me *me, u8 attr, u8 *buf, u32 cap,
					u32 *size);

/* ------------------------------------------------------------------------------------------------ the memory */
/* an ARENA per parsed text: everything an entry points to lives in the arena of the text it was read from, and goes with it */
struct blk { struct blk *next; u32 used, cap; u8 *mem; };
struct arena { struct blk *blocks; };

static void *aalloc(struct arena *A, u32 n)
{
	struct blk *b = A->blocks;
	n = (n + 7u) & ~7u;
	if (!b || b->used + n > b->cap) {
		u32 cap = n > 16384u ? n : 16384u;
		struct blk *nb = calloc(1, sizeof *nb + cap);
		if (!nb)
			return NULL;
		nb->mem = (u8 *)(nb + 1);
		nb->cap = cap;
		nb->next = A->blocks;
		A->blocks = b = nb;
	}
	b->used += n;
	return b->mem + b->used - n;
}

static void arena_free(struct arena *A)
{
	for (struct blk *b = A->blocks, *n; b; b = n) {
		n = b->next;
		free(b);
	}
	A->blocks = NULL;
}

/* A PARSED TEXT: the shipped library (its devices, then its stacks) or ONE local profile (its device) */
struct src {
	struct src *next;               /* the cache's list */
	struct arena A;
	u8   key[SHA256_LEN];           /* SHA-256 over what it was read from */
	const struct src *ship;         /* a local profile: the shipped text it was checked against; NULL = the shipped text itself */
	struct omcid_persona *p;
	u32  n, ndev;
	bool ok;                        /* it loaded */
	char error[192];                /* why not */
	bool cached, mark;
};

/* A LIBRARY: the shipped text + the local profiles that loaded, as one array of entries */
struct lib_full {
	struct omcid_library pub;
	struct lib_full *next;          /* the cache's list */
	struct src *ship;
	struct src *loc[OMCID_LIB_LOCAL_MAX];
	u32  nloc;
	struct omcid_persona *arr;      /* pub.p when a local device is in it (the entries' structs copied: devices, local
					 * devices, stacks), else NULL: pub.p is the shipped text's own array */
	bool mark;
};

static void src_free(struct src *S)
{
	if (!S)
		return;
	arena_free(&S->A);
	free(S);
}

/* ------------------------------------------------------------------------------------------------ the context */
struct pctx {
	struct arena *A;
	char err[192];
	char where[64];                 /* "device fgw6", "stack huawei" */
	const char *tmpl_dir;           /* where a shipped device's `mib` file is read from */
	omcid_lib_read_fn rd;
	void *user;
	const struct src *ship;         /* a profile document (one device): the shipped entries it is checked against */
	const char *tmpl_text;          /* ... and its template's text as handed over (NULL = it has none) */
	u32  tmpl_len;
	bool gate;                      /* the entry being parsed holds its provisional facts back (omcid_library.h EVIDENCE) */
};

static bool fail(struct pctx *c, const char *fmt, ...) ATTR_PRINTF(2, 3);
static bool fail(struct pctx *c, const char *fmt, ...)
{
	char m[160];
	va_list ap;
	if (c->err[0])
		return false;
	va_start(ap, fmt);
	vsnprintf(m, sizeof m, fmt, ap);
	va_end(ap);
	if (c->where[0])
		snprintf(c->err, sizeof c->err, "%s: %s", c->where, m);
	else
		snprintf(c->err, sizeof c->err, "%s", m);
	return false;
}

static char *lstrn(struct pctx *c, const char *s, u32 n)
{
	char *d = aalloc(c->A, n + 1u);
	if (!d)
		return NULL;
	memcpy(d, s, n);
	d[n] = 0;
	return d;
}

/* ---------------------------------------------------------------------------- the JSON helpers */
static bool key_text(struct jv k, char *out, u32 cap) { return jv_str(k, out, cap); }

/* the member `key` of an object, false when absent */
static bool member(struct jv obj, const char *key, struct jv *out)
{
	struct jit it;
	struct jv k, v;
	char kt[48];
	if (!obj.n || !jit_start(obj, &it) || !it.obj)
		return false;
	while (jit_next(&it, &k, &v))
		if (key_text(k, kt, sizeof kt) && str_eq(kt, key)) {
			*out = v;
			return true;
		}
	return false;
}

static bool is_text_key(const char *k)
{
	size_t n = strlen(k);
	return str_eq(k, "src") || str_eq(k, "note") || str_eq(k, "about") || (n > 4 && !strcmp(k + n - 4, "_src"));
}

static bool in_list(const char *k, const char *const *allowed)
{
	for (u32 i = 0; allowed[i]; i++)
		if (str_eq(k, allowed[i]))
			return true;
	return false;
}

/* every key of an object is allowed (the fence: an unknown field is refused, never ignored); extra = one more key taken
 * (NULL = none) */
static bool keys_ok(struct pctx *c, struct jv obj, const char *const *allowed, const char *what, const char *extra)
{
	struct jit it;
	struct jv k, v;
	char kt[48];
	if (!obj.n)
		return true;
	if (!jit_start(obj, &it) || !it.obj)
		return fail(c, "%s is not an object", what);
	while (jit_next(&it, &k, &v)) {
		if (!key_text(k, kt, sizeof kt))
			return fail(c, "%s: a key longer than 47 characters", what);
		if (!is_text_key(kt) && !in_list(kt, allowed) && !str_eq(kt, extra))
			return fail(c, "%s: unknown field \"%s\"", what, kt);
		if (is_text_key(kt) && !jv_is(v, '"') && !jv_is_null(v))
			return fail(c, "%s: \"%s\" must be a text", what, kt);
	}
	return true;
}

static bool vstr(struct pctx *c, struct jv v, u32 maxlen, const char *what, const char **out)
{
	char t[256];
	if (maxlen >= sizeof t)
		maxlen = sizeof t - 1u;
	if (!jv_is(v, '"') || !jv_str(v, t, maxlen + 2u) || strlen(t) > maxlen)
		return fail(c, "%s must be a text of at most %u characters", what, (unsigned)maxlen);
	if (!(*out = lstrn(c, t, (u32)strlen(t))))
		return fail(c, "out of memory");
	return true;
}

static bool fstr(struct pctx *c, struct jv o, const char *key, u32 maxlen, bool need, const char **out)
{
	struct jv v;
	*out = NULL;
	if (!member(o, key, &v))
		return need ? fail(c, "\"%s\" is missing", key) : true;
	return vstr(c, v, maxlen, key, out);
}

static bool vint(struct pctx *c, struct jv v, s64 lo, s64 hi, const char *what, s64 *out)
{
	s64 x;
	if (!jv_is(v, '0') || !jv_s64(v, &x) || x < lo || x > hi)
		return fail(c, "%s must be a whole number %lld-%lld", what, (long long)lo, (long long)hi);
	for (u32 i = 0; i < v.n; i++)
		if (v.p[i] == '.' || v.p[i] == 'e' || v.p[i] == 'E')
			return fail(c, "%s must be a whole number", what);
	*out = x;
	return true;
}

static bool vbool(struct pctx *c, struct jv v, const char *what, bool *out)
{
	return jv_bool(v, out) ? true : fail(c, "%s must be true or false", what);
}

static bool word_of(struct pctx *c, struct jv v, const char *const *words, const char *what, u32 *out)
{
	char t[32] = "";
	if (!jv_str(v, t, sizeof t))
		return fail(c, "%s must be one of its words", what);
	for (u32 i = 0; words[i]; i++)
		if (str_eq(t, words[i])) {
			*out = i;
			return true;
		}
	return fail(c, "%s \"%s\" is not one of its words", what, t);
}

static int cmp_u16(const void *a, const void *b) { return (int)*(const u16 *)a - (int)*(const u16 *)b; }

/* a list of distinct class ids (1-65535); sorted when asked */
static bool vids(struct pctx *c, struct jv v, const char *what, bool sorted, const u16 **out, u32 *n)
{
	struct jit it;
	struct jv x;
	u32 k = 0, cnt = jv_count(v);
	u16 *a;
	*out = NULL;
	*n = 0;
	if (!jv_is(v, '['))
		return fail(c, "%s must be a list of class ids", what);
	if (!cnt)
		return true;
	if (cnt > 4096u || !(a = aalloc(c->A, cnt * 2u)))
		return fail(c, "%s: too many entries", what);
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		s64 id;
		if (!vint(c, x, 1, 65535, what, &id))
			return false;
		for (u32 i = 0; i < k; i++)
			if (a[i] == (u16)id)
				return fail(c, "%s names class %u twice", what, (unsigned)id);
		a[k++] = (u16)id;
	}
	if (sorted)
		qsort(a, k, sizeof *a, cmp_u16);
	*out = a;
	*n = k;
	return true;
}

/* a value of the owner's option `opt` (gpon.onu.<option>) as a library field: a text — or, number true, a whole number,
 * kept as its decimal text — that THE option validator takes (gpon_keys.c gk_check: one grammar for the option and the
 * library) */
static bool opt_value(struct pctx *c, struct jv o, const char *key, const char *opt, bool number, const char **out)
{
	struct jv v;
	char t[100] = "", form[160];
	*out = NULL;
	if (!member(o, key, &v))
		return true;
	if (number) {
		s64 x;
		if (!vint(c, v, 0, 4294967295ll, key, &x))
			return false;
		snprintf(t, sizeof t, "%lld", (long long)x);
	} else if (!jv_is(v, '"') || !jv_str(v, t, sizeof t)) {
		return fail(c, "%s must be a text of at most %u characters", key, (unsigned)sizeof t - 1u);
	}
	if (!t[0] || gk_check(opt, t, NULL, NULL, NULL, 0) != GK_OK) {
		const struct gpon_key_form *f = gk_form(opt);
		form[0] = 0;
		if (f)
			gk_format_text(f, form, sizeof form);
		return fail(c, "%s \"%s\" is not a value of the option %s (%s)", key, t, opt + 9, form);
	}
	if (!(*out = lstrn(c, t, (u32)strlen(t))))
		return fail(c, "out of memory");
	return true;
}

/* ---------------------------------------------------------------------------- evidence and the facts */
static const char *const EV_WORDS[] = { "model", "maker", "provisional", NULL };

/* the facts of the entry being parsed that are not applied: their names, and the twin that holds their content */
struct prov { const char *v[16]; u32 n; struct omcid_persona *held; };

/* a fact's evidence: its own, else def (the entry's) */
static bool fact_ev(struct pctx *c, struct jv obj, u8 def, u8 *ev)
{
	struct jv v;
	u32 w = def;
	if (member(obj, "evidence", &v) && !word_of(c, v, EV_WORDS, "evidence", &w))
		return false;
	*ev = (u8)w;
	return true;
}

/* where a fact of evidence ev goes (omcid_library.h EVIDENCE): the entry itself when it applies; else its held twin (made at
 * its first held fact), the fact named for the owner. NULL = out of memory (said) */
static struct omcid_persona *fact_to(struct pctx *c, struct omcid_persona *p, u8 ev, const char *fact, struct prov *pv)
{
	if (ev != OMCID_PEV_PROVISIONAL || !c->gate)
		return p;
	if (pv->n < ARRAY_LEN(pv->v))
		pv->v[pv->n++] = fact;
	if (!pv->held) {
		struct omcid_persona *h = aalloc(c->A, (u32)sizeof *h);
		if (!h) {
			(void)fail(c, "out of memory");
			return NULL;
		}
		memset(h, 0, sizeof *h);
		h->name = p->name;
		h->label = p->label;
		h->kind = p->kind;
		h->evidence = p->evidence;
		h->omcc = -1;
		h->tm = -1;
		h->accept = OMCID_PA_DEFAULT;
		h->answers_ev = -1;
		h->dying_gasp = true;
		pv->held = h;
	}
	return pv->held;
}

/* a fact object {v, evidence, src}: its value in *val */
static bool fact_obj(struct pctx *c, struct jv obj, const char *fact, struct jv *val)
{
	static const char *const ok[] = { "v", "evidence", NULL };
	if (!jv_is(obj, '{'))
		return fail(c, "\"%s\" must be an object {v, evidence, src}", fact);
	if (!keys_ok(c, obj, ok, fact, NULL))
		return false;
	if (!member(obj, "v", val))
		return fail(c, "\"%s\" has no v", fact);
	return true;
}

/* ---------------------------------------------------------------------------- the action and quirk words */
/* THE ACTION WORDS are the ledger's (omcid_asked_action_name): the message types a fact may name (refusals, ext_lengths) —
 * the OLT's requests with an answer of a fixed header (TASKS #745: the upload-next / alarm-next answers are laid out by
 * their handlers, never named) */
static const u8 FACT_ACTS[] = { OMCI_ACT_CREATE, OMCI_ACT_DELETE, OMCI_ACT_SET, OMCI_ACT_GET, OMCI_ACT_GET_NEXT,
				OMCI_ACT_GET_CURRENT, OMCI_ACT_TEST, OMCI_ACT_SET_TABLE, OMCI_ACT_GET_ALL_ALARMS,
				OMCI_ACT_MIB_UPLOAD, OMCI_ACT_MIB_RESET, OMCI_ACT_SW_DL_START, OMCI_ACT_SW_DL_SECTION,
				OMCI_ACT_SW_DL_END, OMCI_ACT_SW_ACTIVATE, OMCI_ACT_SW_COMMIT, OMCI_ACT_SYNC_TIME, OMCI_ACT_REBOOT };
/* ... and the eight a FIXED ANSWER may name, in ../common/omng_prof_rows.h's order (OMNG_PACT_*: the owner's
 * gpon.onu.persona_answer rows name the same ones) */
static const u8 PACT_IDS[OMNG_PACT__N] = { OMCI_ACT_CREATE, OMCI_ACT_DELETE, OMCI_ACT_SET, OMCI_ACT_GET, OMCI_ACT_GET_NEXT,
					   OMCI_ACT_GET_CURRENT, OMCI_ACT_SET_TABLE, OMCI_ACT_TEST };

static bool act_of(struct pctx *c, struct jv v, const char *what, u8 *id)
{
	char t[32] = "";
	if (!jv_str(v, t, sizeof t))
		return fail(c, "%s must be one of its words", what);
	for (u32 i = 0; i < ARRAY_LEN(FACT_ACTS); i++)
		if (str_eq(t, omcid_asked_action_name(FACT_ACTS[i]))) {
			*id = FACT_ACTS[i];
			return true;
		}
	return fail(c, "%s \"%s\" is not one of its words", what, t);
}

/* the quirk words (../common/omng_prof_rows.c) and the OMCID_PQ_* bit of each, in the words' order */
static const u32 QUIRK_BITS[] = { OMCID_PQ_EVTOCD_TPID_8100, OMCID_PQ_TBL_GET_WITH_OTHERS, OMCID_PQ_CP_VENDOR_FROM_MIB,
				  OMCID_PQ_CP_TYPE_ANY, OMCID_PQ_DYN_PWR_LATER, OMCID_PQ_ANIG_TEST_ANY, OMCID_PQ_UNKNOWN_CLASS_4,
				  OMCID_PQ_ABSENT_INST_5 };

static const char *const EVFROM_WORDS[] = { "firmware", "recording", NULL };
static const u32 EVFROM_BITS[] = { OMCID_PEF_FIRMWARE, OMCID_PEF_RECORDING };

const char *omcid_library_evfrom_word(u32 i, u32 *bit)
{
	if (i >= ARRAY_LEN(EVFROM_BITS))
		return NULL;
	if (bit)
		*bit = EVFROM_BITS[i];
	return EVFROM_WORDS[i];
}

const char *omcid_library_quirk_word(u32 i, u32 *bit)
{
	if (i >= ARRAY_LEN(QUIRK_BITS))
		return NULL;
	if (bit)
		*bit = QUIRK_BITS[i];
	return omng_prow_quirk_words()[i];
}

/* a list of quirk words -> their bits */
static bool quirk_list(struct pctx *c, struct jv v, u32 *bits)
{
	struct jit it;
	struct jv x;
	*bits = 0;
	if (!jv_is(v, '['))
		return fail(c, "quirks must be a list of quirk words");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		char t[32] = "";
		const char *w;
		u32 i, bit = 0;
		if (!jv_str(x, t, sizeof t))
			return fail(c, "quirk must be one of its words");
		for (i = 0; (w = omcid_library_quirk_word(i, &bit)) != NULL; i++)
			if (str_eq(t, w))
				break;
		if (!w)
			return fail(c, "quirk \"%s\" is not one of its words", t);
		*bits |= bit;
	}
	return true;
}

/* ---------------------------------------------------------------------------- the classes */
static const char *const ACCESS[] = { "R", "RW", "RWS", NULL };

static bool hex_bytes(struct pctx *c, struct jv v, u8 *out, u32 want, const char *what)
{
	char t[2 * 255 + 2];
	if (!jv_str(v, t, sizeof t) || strlen(t) != want * 2u)
		return fail(c, "%s: hex of %u byte(s) expected", what, (unsigned)want);
	for (u32 i = 0; i < want * 2u; i++) {
		char h = (char)(t[i] | 0x20);
		if (!((h >= '0' && h <= '9') || (h >= 'a' && h <= 'f')))
			return fail(c, "%s: not hex", what);
	}
	for (u32 i = 0; i < want; i++) {
		char h0 = (char)(t[2 * i] | 0x20), h1 = (char)(t[2 * i + 1] | 0x20);
		u8 a = (u8)(h0 <= '9' ? h0 - '0' : h0 - 'a' + 10), b = (u8)(h1 <= '9' ? h1 - '0' : h1 - 'a' + 10);
		out[i] = (u8)(a << 4 | b);
	}
	return true;
}

static const struct me_attr *attr_of(const struct me_class *k, u8 n)
{
	for (u8 i = 0; k && i < k->nattr; i++)
		if (k->attrs[i].number == n)
			return &k->attrs[i];
	return NULL;
}

struct gl { struct omcid_persona_get v[64]; u32 n; };

/* one `classes` entry into lc (its final place: the class points at its own table record); its evidence is the caller's */
static bool one_class(struct pctx *c, struct jv o, bool template_dev, u8 ev, struct omcid_lib_class *lc, struct gl *gl)
{
	static const char *const ok[] = { "class", "name", "evidence", "creatable", "attrs", "get_values", "defaults", "access",
					  "absent", "present", "refuse", NULL };
	static const char *const aok[] = { "n", "name", "size", "access", "table", NULL };
	static const char *const gok[] = { "n", "hex", NULL };
	struct jv v, x;
	struct jit it;
	s64 id;
	const struct omcid_model_class *mc;
	const struct me_class *layout;
	char what[48];
	bool creatable = false;
	memset(lc, 0, sizeof *lc);
	if (!jv_is(o, '{'))
		return fail(c, "classes: an entry is not an object");
	if (!member(o, "class", &v) || !vint(c, v, 1, 65535, "classes: class", &id))
		return fail(c, "classes: an entry without a class id");
	snprintf(what, sizeof what, "class %u", (unsigned)id);
	if (!keys_ok(c, o, ok, what, NULL))
		return false;
	lc->evidence = ev;
	lc->cls.class_id = (u16)id;
	if (member(o, "name", &v) && !vstr(c, v, 63, what, &lc->cls.name))
		return false;
	if (member(o, "creatable", &v) && !vbool(c, v, "creatable", &creatable))
		return false;
	mc = omcid_model_find((u16)id);
	if (member(o, "attrs", &v)) {
		struct me_attr *at;
		u32 na = jv_count(v), k = 0;
		u16 off = 0, tblm = 0, sbc = 0;
		u8 prev = 0;
		bool any_w = false;
		if (mc)
			return fail(c, "%s is one of omcid's model classes: %s", what, template_dev ? "name it in sink_classes" :
				    "give its defaults only (its layout is omcid's)");
		/* TASKS #748: an empty list = a class with no OLT-readable attribute (the G-010G-R's ME 40: libmib's PON PPTP
		 * table holds its entity id alone, and the upload carries it with mask 0 — W1137 §3.2) */
		if (!jv_is(v, '[') || na > 16u)
			return fail(c, "%s: attrs must list 0-16 attributes", what);
		if (!(at = aalloc(c->A, (na ? na : 1u) * (u32)sizeof *at)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n, size;
			u32 acc;
			bool tbl = false;
			struct jv y;
			if (!keys_ok(c, x, aok, what, NULL))
				return false;
			if (!member(x, "n", &y) || !vint(c, y, 1, 16, "attribute n", &n) || n <= prev)
				return fail(c, "%s: attributes numbered 1-16, ascending", what);
			if (!member(x, "size", &y) || !vint(c, y, 1, 255, "attribute size", &size))
				return fail(c, "%s attribute %u: a size 1-255", what, (unsigned)n);
			if (!member(x, "access", &y) || !word_of(c, y, ACCESS, "access", &acc))
				return fail(c, "%s attribute %u: access R / RW / RWS", what, (unsigned)n);
			if (member(x, "table", &y) && !vbool(c, y, "table", &tbl))
				return false;
			at[k].number = (u8)n;
			at[k].size = (u8)size;
			at[k].offset = off;
			at[k].readable = 1;
			at[k].writable = acc >= 1u;
			if (member(x, "name", &y) && !vstr(c, y, 63, "attribute name", &at[k].name))
				return false;
			any_w |= acc >= 1u;
			if (tbl)
				tblm |= (u16)(0x8000u >> (n - 1));
			if (acc == 2u)
				sbc |= (u16)(0x8000u >> (n - 1));
			off = (u16)(off + size);
			prev = (u8)n;
			k++;
		}
		if (off > OMCID_ME_DATA_MAX)
			return fail(c, "%s: %u bytes of attributes (at most %u)", what, (unsigned)off, (unsigned)OMCID_ME_DATA_MAX);
		lc->cls.attrs = at;
		lc->cls.nattr = (u8)k;
		lc->cls.data_size = off;
		lc->cls.sbc_mask = sbc;
		lc->cls.actions[OMCI_ACT_GET] = omcid_persona_cls_get;
		if (tblm) {
			lc->tbl.tbl_mask = tblm;
			lc->tbl.copy = omcid_persona_tbl_copy;
			lc->cls.tbl = &lc->tbl;
			lc->cls.actions[OMCI_ACT_GET_NEXT] = omci_tbl_get_next;
		}
		if (any_w)
			lc->cls.actions[OMCI_ACT_SET] = dp_set;
		if (creatable) {
			lc->cls.actions[OMCI_ACT_CREATE] = dp_create;
			lc->cls.actions[OMCI_ACT_DELETE] = omcid_generic_delete;
		}
		layout = &lc->cls;
	} else {
		/* a modelled class: its defaults, and (TASKS #735 / #736) the OEM's ACCESS of its attributes - `access` [{n, access
		 * R | RW | RWS}] - the attributes its class LACKS - `absent` [n...] (never uploaded) - and (TASKS #748) those it
		 * uploads where stock2's record leaves them out at the session's OMCC version - `present` [n...]; a template device's
		 * entry for a modelled class may carry only those (its layout is a sink's or omcid's own) */
		bool only_acc = !member(o, "get_values", &x) && !member(o, "defaults", &x) &&
				(member(o, "access", &x) || member(o, "absent", &x) || member(o, "present", &x) ||
				 member(o, "refuse", &x));
		if (template_dev && !only_acc)
			return fail(c, "%s: a template device's class needs its attrs", what);
		if (!mc || !mc->fallback)
			return fail(c, "%s: no attrs, and omcid does not model the class (its layout is unknown)", what);
		layout = mc->fallback;   /* lc->cls.attrs stays NULL: defaults on the model's layout */
	}
	if (member(o, "access", &v) || member(o, "absent", &v) || member(o, "present", &v)) {
		if (lc->cls.attrs)
			return fail(c, "%s: access / absent / present restate a modelled class (a class of its own gives its attrs' "
				    "access)", what);
	}
	if (member(o, "access", &v)) {
		static const char *const xok[] = { "n", "access", NULL };
		if (!jv_is(v, '[') || !jv_count(v))
			return fail(c, "%s: access must list attributes", what);
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n;
			u32 acc;
			struct jv y;
			if (!keys_ok(c, x, xok, what, NULL) || !member(x, "n", &y) || !vint(c, y, 1, 16, "access n", &n) ||
			    !attr_of(layout, (u8)n))
				return fail(c, "%s: access names an attribute n the class has", what);
			if (!member(x, "access", &y) || !word_of(c, y, ACCESS, "access", &acc))
				return fail(c, "%s attribute %u: access R / RW / RWS", what, (unsigned)n);
			if (acc >= 1u)
				lc->wr_on |= (u16)(0x8000u >> (n - 1));
			else
				lc->wr_off |= (u16)(0x8000u >> (n - 1));
		}
	}
	if (member(o, "absent", &v)) {
		if (!jv_is(v, '[') || !jv_count(v))
			return fail(c, "%s: absent must list attributes", what);
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n;
			if (!vint(c, x, 1, 16, "absent n", &n) || !attr_of(layout, (u8)n))
				return fail(c, "%s: absent names an attribute n the class has", what);
			lc->absent |= (u16)(0x8000u >> (n - 1));
		}
	}
	if (member(o, "present", &v)) {
		if (!jv_is(v, '[') || !jv_count(v))
			return fail(c, "%s: present must list attributes", what);
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n;
			if (!vint(c, x, 1, 16, "present n", &n) || !attr_of(layout, (u8)n))
				return fail(c, "%s: present names an attribute n the class has", what);
			lc->present |= (u16)(0x8000u >> (n - 1));
		}
		if (lc->present & lc->absent)
			return fail(c, "%s: an attribute both absent and present", what);
	}
	/* W1164: `refuse` [{n, min, max, result, olt}] — the values the OEM's Set of attribute n refuses (omcid_persona_value_refusal):
	 * an attribute the layout has, of at most 4 bytes; min / max inclusive (absent: 0 / the attribute's largest); the OEM's
	 * result 1-7 or 9; olt "maker" = only while the OLT is not identified as another maker's */
	if (member(o, "refuse", &v)) {
		static const char *const rok[] = { "n", "min", "max", "result", "olt", NULL };
		static const char *const OLT[] = { "maker", NULL };
		struct omcid_val_refusal *rr;
		u32 nr = jv_count(v), k = 0;
		if (!jv_is(v, '[') || !nr || nr > 16u)
			return fail(c, "%s: refuse must list 1-16 rules", what);
		if (!(rr = aalloc(c->A, nr * (u32)sizeof *rr)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n, lo = 0, hi, res;
			u32 w;
			struct jv y;
			const struct me_attr *a;
			if (!keys_ok(c, x, rok, what, NULL) || !member(x, "n", &y) || !vint(c, y, 1, 16, "refuse n", &n) ||
			    !(a = attr_of(layout, (u8)n)) || a->size > 4u)
				return fail(c, "%s: refuse names an attribute n of the class, of at most 4 bytes", what);
			hi = a->size == 4u ? 0xffffffffll : (1ll << (8 * a->size)) - 1;
			if (member(x, "min", &y) && !vint(c, y, 0, hi, "refuse min", &lo))
				return false;
			if (member(x, "max", &y) && !vint(c, y, lo, hi, "refuse max", &hi))
				return fail(c, "%s attribute %u: refuse max from min to the attribute's largest", what, (unsigned)n);
			if (!member(x, "result", &y) || !vint(c, y, 1, 9, "refuse result", &res) || res == 8)
				return fail(c, "%s attribute %u: refuse names the OEM's result 1-7 or 9", what, (unsigned)n);
			rr[k].olt_maker = false;
			if (member(x, "olt", &y)) {
				if (!word_of(c, y, OLT, "refuse olt", &w))
					return false;
				rr[k].olt_maker = true;
			}
			rr[k].n = (u8)n;
			rr[k].result = (u8)res;
			rr[k].min = (u32)lo;
			rr[k].max = (u32)hi;
			k++;
		}
		lc->refuse = rr;
		lc->nrefuse = (u8)k;
	}
	if (member(o, "get_values", &v)) {
		if (!jv_is(v, '['))
			return fail(c, "%s: get_values must be a list", what);
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n;
			struct jv y;
			const struct me_attr *a;
			if (!keys_ok(c, x, gok, what, NULL) || !member(x, "n", &y) || !vint(c, y, 1, 16, "get_values n", &n))
				return fail(c, "%s: a get value names its attribute n", what);
			a = attr_of(layout, (u8)n);
			if (!a || a->size > 4u)
				return fail(c, "%s: get_values attribute %u is not one of its attributes of at most 4 bytes", what,
					    (unsigned)n);
			if (gl->n >= ARRAY_LEN(gl->v))
				return fail(c, "too many get_values");
			if (!member(x, "hex", &y) || !hex_bytes(c, y, gl->v[gl->n].v, a->size, what))
				return false;
			gl->v[gl->n].cls = (u16)id;
			gl->v[gl->n].attr = (u8)n;
			gl->v[gl->n].len = a->size;
			gl->n++;
		}
	}
	if (member(o, "defaults", &v)) {
		u8 *img;
		if (!jv_is(v, '['))
			return fail(c, "%s: defaults must be a list", what);
		if (!(img = aalloc(c->A, OMCID_ME_DATA_MAX)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n;
			struct jv y;
			const struct me_attr *a;
			if (!keys_ok(c, x, gok, what, NULL) || !member(x, "n", &y) || !vint(c, y, 1, 16, "defaults n", &n))
				return fail(c, "%s: a default names its attribute n", what);
			a = attr_of(layout, (u8)n);
			if (!a)
				return fail(c, "%s: default of attribute %u, which the layout lacks", what, (unsigned)n);
			if (layout->tbl && (layout->tbl->tbl_mask & (0x8000u >> (n - 1))))
				return fail(c, "%s: attribute %u is a table (no default)", what, (unsigned)n);
			if (!member(x, "hex", &y) || !hex_bytes(c, y, img + a->offset, a->size, what))
				return false;
			lc->def_mask |= (u16)(0x8000u >> (n - 1));
		}
		lc->def = img;
	}
	return true;
}

static bool gets_keep(struct pctx *c, struct omcid_persona *p, const struct gl *gl)
{
	struct omcid_persona_get *g;
	if (!gl->n)
		return true;
	if (!(g = aalloc(c->A, gl->n * (u32)sizeof *g)))
		return fail(c, "out of memory");
	memcpy(g, gl->v, gl->n * sizeof *g);
	p->gets = g;
	p->ngets = gl->n;
	return true;
}

static bool classes_of(struct pctx *c, struct jv o, struct omcid_persona *p, struct prov *pv)
{
	struct jv v, x;
	struct jit it;
	struct omcid_lib_class *a, *ah = NULL;
	struct gl *gl;   /* [0] the entry's, [1] its held twin's */
	u32 n, k = 0, kh = 0;
	bool ok = false;
	if (!member(o, "classes", &v))
		return true;
	n = jv_count(v);
	if (!jv_is(v, '[') || n > 512u)
		return fail(c, "classes must be a list");
	if (!n)
		return true;
	if (!(a = aalloc(c->A, n * (u32)sizeof *a)) || !(gl = calloc(2, sizeof *gl)))
		return fail(c, "out of memory");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		struct omcid_persona *dst;
		struct omcid_lib_class *lc;
		u8 ev;
		if (!fact_ev(c, x, p->evidence, &ev) || !(dst = fact_to(c, p, ev, "classes", pv)))
			goto out;
		if (dst != p && !ah && !(ah = aalloc(c->A, n * (u32)sizeof *ah))) {
			(void)fail(c, "out of memory");
			goto out;
		}
		lc = dst == p ? &a[k] : &ah[kh];
		if (!one_class(c, x, p->mib != NULL, ev, lc, &gl[dst != p]))
			goto out;
		for (u32 i = 0; i < k + kh; i++) {
			const struct omcid_lib_class *o2 = i < k ? &a[i] : &ah[i - k];
			if (o2 != lc && o2->cls.class_id == lc->cls.class_id) {
				(void)fail(c, "classes: class %u twice", (unsigned)lc->cls.class_id);
				goto out;
			}
		}
		if (dst == p)
			k++;
		else
			kh++;
	}
	p->classes = a;
	p->nclasses = k;
	if (kh) {
		pv->held->classes = ah;
		pv->held->nclasses = kh;
	}
	ok = gets_keep(c, p, &gl[0]) && (!kh || gets_keep(c, pv->held, &gl[1]));
out:
	free(gl);
	return ok;
}

/* ---------------------------------------------------------------------------- the facts both kinds carry */
static bool refusals_of(struct pctx *c, struct jv o, struct omcid_persona *p, struct prov *pv)
{
	static const char *const ok[] = { "class", "actions", "result", "evidence", NULL };
	struct jv v, x, y;
	struct jit it, it2;
	struct omcid_refusal_row *r, *rh = NULL;
	u32 n, k = 0, kh = 0;
	if (!member(o, "refusals", &v))
		return true;
	n = jv_count(v);
	if (!jv_is(v, '[') || n > 256u)
		return fail(c, "refusals must be a list");
	if (!n)
		return true;
	if (!(r = aalloc(c->A, n * (u32)sizeof *r)))
		return fail(c, "out of memory");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		struct omcid_refusal_row row;
		struct omcid_persona *dst;
		s64 id, res = -1;
		struct jv w1;
		memset(&row, 0, sizeof row);
		if (!keys_ok(c, x, ok, "refusal", NULL))
			return false;
		if (!member(x, "class", &y) || !vint(c, y, 1, 65535, "refusal class", &id))
			return fail(c, "a refusal names its class");
		if (member(x, "result", &y) && (!vint(c, y, 1, 9, "refusal result", &res) || res == 8))
			return fail(c, "refusal of class %u: result 1-7 or 9", (unsigned)id);
		if (!member(x, "actions", &y) || !jv_is(y, '[') || !jv_count(y))
			return fail(c, "refusal of class %u: a list of actions", (unsigned)id);
		if (!fact_ev(c, x, p->evidence, &row.evidence))
			return false;
		row.cls = (u16)id;
		row.result = (s16)res;
		(void)jit_start(y, &it2);
		while (jit_next(&it2, NULL, &w1)) {
			u8 act;
			if (!act_of(c, w1, "refusal action", &act))
				return false;
			row.actions |= 1u << act;
		}
		if (!(dst = fact_to(c, p, row.evidence, "refusals", pv)))
			return false;
		if (dst == p) {
			r[k++] = row;
			continue;
		}
		if (!rh && !(rh = aalloc(c->A, n * (u32)sizeof *rh)))
			return fail(c, "out of memory");
		rh[kh++] = row;
	}
	p->refusals = r;
	p->nrefusals = k;
	if (kh) {
		pv->held->refusals = rh;
		pv->held->nrefusals = kh;
	}
	return true;
}

/* W1189: `fixed_answers` [{class 0-65535, action (one of the eight a fixed answer may name), instance (absent = every
 * instance), mask (W1208: 1-65535, the request's attribute mask must equal it; absent = any mask; only for an action whose
 * request carries one — omng_prow_action_masked), result 0-7 | 9, evidence}], at most 32 — the request is answered with this
 * result before any other path, nothing carried out: the library form of an owner's gpon.onu.persona_answer row */
static bool fixed_of(struct pctx *c, struct jv o, struct omcid_persona *p, struct prov *pv)
{
	static const char *const ok[] = { "class", "action", "instance", "mask", "result", "evidence", NULL };
	struct jv v, x, y;
	struct jit it;
	struct omcid_fixed_answer *r, *rh = NULL;
	u32 n, k = 0, kh = 0, w;
	if (!member(o, "fixed_answers", &v))
		return true;
	n = jv_count(v);
	if (!jv_is(v, '[') || n > OMNG_PROW_MAX)
		return fail(c, "fixed_answers must be a list of at most %u rows", (unsigned)OMNG_PROW_MAX);
	if (!n)
		return true;
	if (!(r = aalloc(c->A, n * (u32)sizeof *r)))
		return fail(c, "out of memory");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		struct omcid_fixed_answer row;
		struct omcid_persona *dst;
		s64 id, inst = 0, res, mask = 0;
		memset(&row, 0, sizeof row);
		if (!keys_ok(c, x, ok, "fixed answer", NULL))
			return false;
		if (!member(x, "class", &y) || !vint(c, y, 0, 65535, "fixed answer class", &id))
			return fail(c, "a fixed answer names its class (0-65535)");
		if (!member(x, "action", &y) || !word_of(c, y, omng_prow_action_words(), "fixed answer action", &w))
			return fail(c, "fixed answer of class %u: its action is one of the requests it may answer", (unsigned)id);
		row.any_inst = !member(x, "instance", &y);
		if (!row.any_inst && !vint(c, y, 0, 65535, "fixed answer instance", &inst))
			return false;
		if (member(x, "mask", &y)) {
			if (!vint(c, y, 1, 65535, "fixed answer mask", &mask))
				return false;
			if (!omng_prow_action_masked(w))
				return fail(c, "fixed answer of class %u: a mask is only for a request that carries one (set, get, get_next, "
					    "get_current_data, set_table)", (unsigned)id);
		}
		if (!member(x, "result", &y) || !vint(c, y, 0, 9, "fixed answer result", &res) || res == 8)
			return fail(c, "fixed answer of class %u: result 0-7 or 9", (unsigned)id);
		if (!fact_ev(c, x, p->evidence, &row.evidence))
			return false;
		row.cls = (u16)id;
		row.inst = (u16)inst;
		row.mask = (u16)mask;
		row.action = PACT_IDS[w];
		row.result = (u8)res;
		for (u32 i = 0; i < k + kh; i++) {
			const struct omcid_fixed_answer *q = i < k ? &r[i] : &rh[i - k];
			if (q->cls == row.cls && q->action == row.action && q->any_inst == row.any_inst && q->inst == row.inst &&
			    q->mask == row.mask)
				return fail(c, "fixed_answers: the request of class %u is answered twice", (unsigned)id);
		}
		if (!(dst = fact_to(c, p, row.evidence, "fixed_answers", pv)))
			return false;
		if (dst == p) {
			r[k++] = row;
			continue;
		}
		if (!rh && !(rh = aalloc(c->A, n * (u32)sizeof *rh)))
			return fail(c, "out of memory");
		rh[kh++] = row;
	}
	p->fixed = r;
	p->nfixed = k;
	if (kh) {
		pv->held->fixed = rh;
		pv->held->nfixed = kh;
	}
	return true;
}

/* TASKS #745 (W1163, W1164): `ext_lengths` — a fact {v: [{actions: [words], result 0-9 or a list of them (absent = any),
 * len 1-64}...], evidence, src}: the content length of an EXTENDED answer as the OEM's stack builds it (omcid_persona_ext_shape;
 * the table in force, G.988's when no persona states one). A result needs an answer that carries one (Get all alarms / MIB
 * upload answer a command count) */
static bool ext_results(struct pctx *c, struct jv y, u16 *out)
{
	struct jv w;
	struct jit it;
	s64 res;
	*out = 0;
	if (!jv_is(y, '[')) {
		if (!vint(c, y, 0, 9, "ext_lengths result", &res))
			return false;
		*out = (u16)(1u << res);
		return true;
	}
	if (!jv_count(y))
		return fail(c, "ext_lengths: a result list names at least one result");
	(void)jit_start(y, &it);
	while (jit_next(&it, NULL, &w)) {
		if (!vint(c, w, 0, 9, "ext_lengths result", &res))
			return false;
		*out |= (u16)(1u << res);
	}
	return true;
}

static bool ext_lengths_of(struct pctx *c, struct jv e, struct omcid_persona *p, struct prov *pv)
{
	static const char *const ok[] = { "actions", "result", "len", NULL };
	struct jv o, v, x, y, w1;
	struct jit it, it2;
	struct omcid_ext_len *r;
	struct omcid_persona *dst;
	u8 ev;
	u32 n, k = 0;
	if (!member(e, "ext_lengths", &o))
		return true;
	if (!fact_obj(c, o, "ext_lengths", &v) || !fact_ev(c, o, p->evidence, &ev))
		return false;
	n = jv_count(v);
	if (!jv_is(v, '[') || !n || n > 32u)
		return fail(c, "ext_lengths: a list of 1-32 rows {actions, result, len}");
	if (!(r = aalloc(c->A, n * (u32)sizeof *r)))
		return fail(c, "out of memory");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		s64 len;
		u16 res = 0;
		if (!keys_ok(c, x, ok, "ext_lengths row", NULL))
			return false;
		if (!member(x, "len", &y) || !vint(c, y, 1, 64, "ext_lengths len", &len))
			return fail(c, "an ext_lengths row names its len (1-64)");
		if (member(x, "result", &y) && !ext_results(c, y, &res))
			return false;
		if (!member(x, "actions", &y) || !jv_is(y, '[') || !jv_count(y))
			return fail(c, "an ext_lengths row names its actions");
		r[k].results = res;
		r[k].len = (u8)len;
		r[k].actions = 0;
		(void)jit_start(y, &it2);
		while (jit_next(&it2, NULL, &w1)) {
			u8 act;
			if (!act_of(c, w1, "ext_lengths action", &act))
				return false;
			if (res && (act == OMCI_ACT_GET_ALL_ALARMS || act == OMCI_ACT_MIB_UPLOAD))
				return fail(c, "ext_lengths: the %s answer carries no result", omcid_asked_action_name(act));
			r[k].actions |= 1u << act;
		}
		k++;
	}
	if (!(dst = fact_to(c, p, ev, "ext_lengths", pv)))
		return false;
	dst->ext_len = r;
	dst->next_len = k;
	dst->fact_ev[OMCID_PF_EXT_LEN] = ev;   /* W1189: the status document's facts[].evidence */
	return true;
}

/* a class-set fact {v: [class ids], evidence}: known_classes, success_classes, absent_classes */
static bool ids_fact(struct pctx *c, struct jv e, const char *key, u8 kind, struct omcid_persona *p, struct prov *pv)
{
	struct jv o, v;
	struct omcid_persona *dst;
	u8 ev;
	const u16 *a;
	u32 k;
	if (!member(e, key, &o))
		return true;
	if (!fact_obj(c, o, key, &v) || !fact_ev(c, o, p->evidence, &ev) || !vids(c, v, key, true, &a, &k) ||
	    !(dst = fact_to(c, p, ev, key, pv)))
		return false;
	if (kind == OMCID_PF_KNOWN) {
		dst->known = a;
		dst->nknown = k;
	} else if (kind == OMCID_PF_SUCCESS) {
		dst->success = a;
		dst->nsuccess = k;
	} else {
		dst->absent = a;
		dst->nabsent = k;
	}
	dst->fact_ev[kind] = ev;   /* W1189 */
	return true;
}

/* TASKS #688 (W1092): a DEVICE's `dying_gasp` — true / false (absent = true: every OEM stack with evidence announces a
 * clean stop; false for ma5671a_own: 7.5.1 sends none). That a `false` has its evidence is the build's rule
 * (src/presets/test_library.py reads the fragment's dying_gasp_src): the installed file carries no provenance text. A stack
 * carries none: with no device a reboot is announced (OMNG_LINE_DYING_GASP_NO_PERSONA); a re-registration never is
 * (omng_line.h, W1107) */
static bool dying_gasp_of(struct pctx *c, struct jv o, struct omcid_persona *p)
{
	struct jv v;
	bool b = true;
	p->dying_gasp = true;
	if (!member(o, "dying_gasp", &v))
		return true;
	if (!vbool(c, v, "dying_gasp", &b))
		return false;
	p->dying_gasp = b;
	p->dying_gasp_set = true;   /* W1189: the entry states it (the document's dying_gasp_from) */
	return true;
}

/* TASKS #735: a STACK's quirks - a fact {v: [quirk words], evidence, src} (a device's are its plain list, device_of) */
static bool stack_quirks_of(struct pctx *c, struct jv e, struct omcid_persona *p, struct prov *pv)
{
	struct jv o, v;
	struct omcid_persona *dst;
	u8 ev;
	u32 bits;
	if (!member(e, "quirks", &o))
		return true;
	if (!fact_obj(c, o, "quirks", &v) || !fact_ev(c, o, p->evidence, &ev) || !quirk_list(c, v, &bits) ||
	    !(dst = fact_to(c, p, ev, "quirks", pv)))
		return false;
	dst->quirks = bits;
	dst->quirks_set = true;
	dst->fact_ev[OMCID_PF_QUIRKS] = ev;   /* W1189 */
	return true;
}

/* the common facts, then the list of what was not applied */
static bool facts_of(struct pctx *c, struct jv o, struct omcid_persona *p)
{
	struct prov pv;
	struct jv v;
	memset(&pv, 0, sizeof pv);
	if (member(o, "absent_classes", &v) && member(o, "known_classes", &v))
		return fail(c, "absent_classes beside known_classes: the class set already says which classes the stock ONT lacks");
	if (!ids_fact(c, o, "known_classes", OMCID_PF_KNOWN, p, &pv) || !refusals_of(c, o, p, &pv) || !classes_of(c, o, p, &pv))
		return false;
	if (!ids_fact(c, o, "success_classes", OMCID_PF_SUCCESS, p, &pv) ||
	    !ids_fact(c, o, "absent_classes", OMCID_PF_ABSENT, p, &pv) || !fixed_of(c, o, p, &pv) ||
	    !ext_lengths_of(c, o, p, &pv))
		return false;
	if (p->kind == OMCID_PK_STACK) {
		struct jv f;
		u8 ev;
		u32 w;
		static const char *const AW[] = { "strict", "promiscuous", NULL };
		if (!stack_quirks_of(c, o, p, &pv))
			return false;
		p->answers_ev = -1;
		if (member(o, "answers", &f)) {
			/* (answers is shown whatever its evidence: answer-format data, never a rule by itself) */
			if (!fact_obj(c, f, "answers", &v) || !word_of(c, v, AW, "answers", &w) || !fact_ev(c, f, p->evidence, &ev))
				return false;
			p->answers = (u8)w;
			p->answers_ev = (s8)ev;
		}
		/* TASKS #707: the OMCC version the maker's ONTs PRESENT (ONU2-G attribute 2) — a fact {v 0-255, evidence}; applied
		 * like any fact (provisional: held, not presented). omcid_config.c presents it where the device in force names none
		 * and gpon.onu.omcc_version is absent or refused */
		if (member(o, "omcc", &f)) {
			struct omcid_persona *dst;
			s64 i64;
			if (!fact_obj(c, f, "omcc", &v) || !vint(c, v, 0, 255, "omcc", &i64) || !fact_ev(c, f, p->evidence, &ev) ||
			    !(dst = fact_to(c, p, ev, "omcc", &pv)))
				return false;
			dst->omcc = (int)i64;
		}
	}
	p->held = pv.held;
	if (pv.n) {
		const char **a = aalloc(c->A, pv.n * (u32)sizeof *a);
		if (!a)
			return fail(c, "out of memory");
		/* one entry per fact name */
		for (u32 i = 0; i < pv.n; i++) {
			bool seen = false;
			for (u32 j = 0; j < p->nprovisional; j++)
				seen |= str_eq(a[j], pv.v[i]);
			if (!seen)
				a[p->nprovisional++] = pv.v[i];
		}
		p->provisional = a;
	}
	return true;
}

/* ---------------------------------------------------------------------------- a device */
static const char *const DEV_KEYS[] = { "name", "label", "oem", "evidence", "evidence_from", "match", "stack", "label_values", "lines",
					"operators", "router_advice", "accept", "mib", "module_mib", "uni_type", "veip_layout",
					"pon_slot", "ip_hosts", "omcc", "tm_option", "ident_pad", "cp_hw_ver_sync", "iop_mask",
					"router_point", "sink_classes", "me_types", "sw_images", "test_readings", "quirks",
					"classes", "known_classes", "success_classes", "absent_classes", "refusals",
					"fixed_answers", "ext_lengths", "dying_gasp", NULL };

/* TASKS #736: a template device's presentation of what its OEM uploads and sends - sw_images [{image 0 | 1, version (14 bytes
 * hex), committed, active, valid (0 / 1)}] (both images, each once), test_readings [{type 1-255, hex (2 bytes)}] (1-4) */
static bool shape_of(struct pctx *c, struct jv o, struct omcid_persona *p)
{
	struct jv v, x, y;
	struct jit it;
	s64 i64;
	u32 n;
	if (member(o, "sw_images", &v)) {
		struct omcid_persona_swimg *a;
		bool seen[2] = { false, false };
		if (!jv_is(v, '[') || jv_count(v) != 2u || !(a = aalloc(c->A, 2u * (u32)sizeof *a)))
			return fail(c, "sw_images: both images (0 and 1)");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			static const char *const ok[] = { "image", "version", "committed", "active", "valid", NULL };
			static const char *const fl[] = { "committed", "active", "valid" };
			u8 *fv[3];
			struct omcid_persona_swimg *s;
			if (!keys_ok(c, x, ok, "sw_images", NULL) || !member(x, "image", &y) || !vint(c, y, 0, 1, "image", &i64) ||
			    seen[i64])
				return fail(c, "sw_images: image 0 and image 1, each once");
			seen[i64] = true;
			s = &a[i64];
			if (!member(x, "version", &y) || !hex_bytes(c, y, s->version, 14, "sw_images version"))
				return false;
			fv[0] = &s->committed;
			fv[1] = &s->active;
			fv[2] = &s->valid;
			for (u32 k = 0; k < 3; k++) {
				if (!member(x, fl[k], &y) || !vint(c, y, 0, 1, fl[k], &i64))
					return fail(c, "sw_images: %s 0 or 1", fl[k]);
				*fv[k] = (u8)i64;
			}
		}
		p->swimg = a;
		p->nswimg = 2;
	}
	if (member(o, "test_readings", &v)) {
		struct omcid_persona_reading *a;
		if (!jv_is(v, '[') || !(n = jv_count(v)) || n > 4u || !(a = aalloc(c->A, n * (u32)sizeof *a)))
			return fail(c, "test_readings: 1-4 readings");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			static const char *const ok[] = { "type", "hex", NULL };
			u8 b[2];
			if (!keys_ok(c, x, ok, "test_readings", NULL) || !member(x, "type", &y) || !vint(c, y, 1, 255, "type", &i64))
				return fail(c, "test_readings: a type 1-255");
			a[p->nreadings].type = (u8)i64;
			if (!member(x, "hex", &y) || !hex_bytes(c, y, b, 2, "test_readings hex"))
				return false;
			a[p->nreadings++].value = (u16)(b[0] << 8 | b[1]);
		}
		p->readings = a;
	}
	return true;
}

static bool name_ok(const char *s)
{
	if (!s || !s[0] || strlen(s) > 24 || !(s[0] >= 'a' && s[0] <= 'z'))
		return false;
	for (const char *q = s; *q; q++)
		if (!((*q >= 'a' && *q <= 'z') || (*q >= '0' && *q <= '9') || *q == '_'))
			return false;
	return true;
}

/* a template's text into the entry, its comment and blank lines dropped (the MIB loader skips them too) */
static bool template_keep(struct pctx *c, const char *file, const char *raw, u32 n, struct omcid_persona *p)
{
	char *out = aalloc(c->A, n + 1u);
	u32 o = 0;
	if (!out)
		return fail(c, "out of memory");
	for (const char *s = raw; s < raw + n;) {
		const char *e = memchr(s, '\n', (size_t)(raw + n - s));
		const char *t = s;
		u32 len = e ? (u32)(e - s + 1) : (u32)(raw + n - s);
		while (t < s + len && (*t == ' ' || *t == '\t' || *t == '\r'))
			t++;
		if (t < s + len && *t != '\n' && *t != '#') {
			memcpy(out + o, s, len);
			o += len;
		}
		s += len;
	}
	out[o] = 0;
	p->mib = out;
	p->mib_len = o;
	if (!(p->mib_file = lstrn(c, file, (u32)strlen(file))))
		return fail(c, "out of memory");
	return true;
}

/* a device's `mib`: a shipped device's file beside the library, read through the reader; a profile document's own template
 * (named <device name>.ini), handed over with it */
static bool read_template(struct pctx *c, const char *file, struct omcid_persona *p)
{
	char path[160], *raw;
	long n;
	bool ok;
	size_t fl = strlen(file);
	if (fl < 5 || fl > 48 || strcmp(file + fl - 4, ".ini"))
		return fail(c, "mib \"%s\": a template file name ending .ini", file);
	for (const char *q = file; *q; q++)
		if (!((*q >= 'a' && *q <= 'z') || (*q >= 'A' && *q <= 'Z') || (*q >= '0' && *q <= '9') || *q == '_' || *q == '-' ||
		      *q == '.') || (q[0] == '.' && q[1] == '.'))
			return fail(c, "mib \"%s\": not a plain file name", file);
	if (c->ship) {
		snprintf(path, sizeof path, "%s.ini", p->name);
		if (!str_eq(file, path))
			return fail(c, "mib \"%s\": a local profile's template is named %s", file, path);
		if (!c->tmpl_text || !c->tmpl_len)
			return fail(c, "mib %s: the template is not beside the profile", file);
		return template_keep(c, file, c->tmpl_text, c->tmpl_len, p);
	}
	snprintf(path, sizeof path, "%s%s", c->tmpl_dir ? c->tmpl_dir : "", file);
	if (!c->rd || !(raw = malloc(OMCID_LIB_TMPL_MAX)))
		return fail(c, "mib %s: cannot be read", file);
	n = c->rd(c->user, path, raw, OMCID_LIB_TMPL_MAX);
	if (n <= 0) {
		free(raw);
		return fail(c, "mib %s: %s", path, n == -EFBIG ? "larger than 32 KiB" : n == 0 ? "empty" : "cannot be read");
	}
	ok = template_keep(c, file, raw, (u32)n, p);
	free(raw);
	return ok;
}

/* W1189: `label_values` — the device's sample of each label value, a text in its option's own grammar */
static bool label_values_of(struct pctx *c, struct jv o, struct omcid_persona *p)
{
	static const char *const K[] = { "vendor_id", "equipment_id", "ont_version", "sw_version", "sw_version2", NULL };
	static const char *const OPT[OMCID_PL__N] = { "gpon.onu.vendor_id", "gpon.onu.equipment_id", "gpon.onu.ont_version",
						      "gpon.onu.omcid_version", "gpon.onu.omcid_version2" };
	static const u8 LEN[OMCID_PL__N] = { 4, 20, 14, 14, 14 };
	struct jv lv, v;
	if (!member(o, "label_values", &lv))
		return true;
	if (!jv_is(lv, '{'))
		return fail(c, "label_values must be an object");
	if (!keys_ok(c, lv, K, "label_values", NULL))
		return false;
	for (u32 i = 0; i < OMCID_PL__N; i++) {
		char t[100] = "";
		if (!member(lv, K[i], &v))
			continue;
		if (!jv_is(v, '"') || !jv_str(v, t, sizeof t) || !t[0] || gk_check(OPT[i], t, NULL, NULL, NULL, 0) != GK_OK)
			return fail(c, "label_values.%s must be a text of at most %u bytes, as the option %s takes it", K[i],
				    (unsigned)LEN[i], OPT[i] + 9);
		if (!(p->sample[i] = lstrn(c, t, (u32)strlen(t))))
			return fail(c, "out of memory");
	}
	if ((p->sample[OMCID_PL_SW0] || p->sample[OMCID_PL_SW1]) && member(o, "sw_images", &v))
		return fail(c, "label_values.sw_version / sw_version2 beside sw_images: the images' versions are the sample");
	return true;
}

/* W1189: `lines` (the lines the device is proven on: the count is kept) and `operators` (who issues the model) */
static bool lines_of(struct pctx *c, struct jv o, struct omcid_persona *p)
{
	static const char *const ok[] = { "operator", "country", "olt_vendor", "image", NULL };
	struct jv v, x, y;
	struct jit it;
	const char *t;
	u32 n;
	if (member(o, "lines", &v)) {
		if (!jv_is(v, '[') || (n = jv_count(v)) > 16u)
			return fail(c, "lines must be a list of at most 16 lines");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			if (!jv_is(x, '{') || !keys_ok(c, x, ok, "lines", NULL))
				return fail(c, "lines: a line is an object {operator, country, olt_vendor, image}");
			if (member(x, "operator", &y) && (!vstr(c, y, 40, "lines: operator", &t) || !t[0]))
				return fail(c, "lines: operator is a text of 1-40 characters");
			if (member(x, "country", &y) && (!vstr(c, y, 2, "lines: country", &t) || strlen(t) != 2 ||
							 t[0] < 'A' || t[0] > 'Z' || t[1] < 'A' || t[1] > 'Z'))
				return fail(c, "lines: country is two capital letters");
			if (member(x, "olt_vendor", &y) && (!vstr(c, y, 4, "lines: olt_vendor", &t) || strlen(t) != 4))
				return fail(c, "lines: olt_vendor is 4 characters");
			if (member(x, "image", &y) && (!vstr(c, y, 24, "lines: image", &t) || !t[0]))
				return fail(c, "lines: image is a text of 1-24 characters");
		}
		p->nlines = n;
	}
	if (member(o, "operators", &v)) {
		const char **a = NULL;
		if (!jv_is(v, '[') || (n = jv_count(v)) > 16u)
			return fail(c, "operators must be a list of at most 16 names");
		if (n && !(a = aalloc(c->A, n * (u32)sizeof *a)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			if (!vstr(c, x, 40, "operators: a name", &a[p->noperators]) || !a[p->noperators][0])
				return fail(c, "operators: a name is a text of 1-40 characters");
			p->noperators++;
		}
		p->operators = a;
	}
	return true;
}

/* W1189: `router_advice` — what the router must do outside OMCI (shown, never applied). The kinds are a CLOSED list and each
 * takes only its own keys: never a value that identifies a unit (no MAC, no address) */
static const char *const RA_KINDS[] = { "wan_vlan", "wan_proto", "dhcp_vendor_class", "dhcp_client_id", "wan_mac_gateway",
					"igmp_version", "mtu", NULL };   /* OMCID_RA_* */
static bool advice_of(struct pctx *c, struct jv o, struct omcid_persona *p)
{
	static const char *const KEYS[OMCID_RA__N][7] = {
		{ "kind", "required", "evidence", "lines", "vid", "tagged", NULL },
		{ "kind", "required", "evidence", "lines", "proto", NULL },
		{ "kind", "required", "evidence", "lines", "text", NULL },
		{ "kind", "required", "evidence", "lines", "form", NULL },
		{ "kind", "required", "evidence", "lines", NULL },
		{ "kind", "required", "evidence", "lines", "v", NULL },
		{ "kind", "required", "evidence", "lines", "bytes", NULL },
	};
	static const char *const PROTO[] = { "dhcp", "pppoe", "static", NULL };
	static const char *const FORM[] = { "mac", "text", NULL };
	struct jv v, x, y;
	struct jit it;
	struct omcid_router_advice *a;
	u32 n, w;
	if (!member(o, "router_advice", &v))
		return true;
	if (!jv_is(v, '[') || (n = jv_count(v)) > 8u)
		return fail(c, "router_advice must be a list of at most 8 rows");
	if (!n)
		return true;
	if (!(a = aalloc(c->A, n * (u32)sizeof *a)))
		return fail(c, "out of memory");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		struct omcid_router_advice *r = &a[p->nadvice];
		char what[48];
		s64 i64 = 0;
		memset(r, 0, sizeof *r);
		if (!jv_is(x, '{') || !member(x, "kind", &y) || !word_of(c, y, RA_KINDS, "router_advice kind", &w))
			return fail(c, "router_advice: a row names its kind");
		snprintf(what, sizeof what, "router_advice %s", RA_KINDS[w]);
		if (!keys_ok(c, x, KEYS[w], what, NULL))
			return false;
		r->kind = (u8)w;
		if (!member(x, "required", &y) || !vbool(c, y, "required", &r->required))
			return fail(c, "%s: required is true or false", what);
		if (!fact_ev(c, x, p->evidence, &r->evidence))
			return false;
		if (member(x, "lines", &y)) {
			if (!vint(c, y, 0, 255, "router_advice lines", &i64))
				return false;
			r->lines = (u8)i64;
		}
		switch (w) {
		case OMCID_RA_WAN_VLAN:
			if (!member(x, "vid", &y) || !vint(c, y, 1, 4094, "vid", &i64) || !member(x, "tagged", &y) ||
			    !vbool(c, y, "tagged", &r->tagged))
				return fail(c, "%s: vid 1-4094 and tagged true or false", what);
			r->num = (u16)i64;
			break;
		case OMCID_RA_WAN_PROTO:
			if (!member(x, "proto", &y) || !word_of(c, y, PROTO, "proto", &w))
				return fail(c, "%s: proto dhcp, pppoe or static", what);
			r->text = PROTO[w];
			break;
		case OMCID_RA_DHCP_VENDOR_CLASS:
			if (!member(x, "text", &y) || !vstr(c, y, 32, "text", &r->text) || !r->text[0])
				return fail(c, "%s: text of 1-32 characters", what);
			for (const char *q = r->text; *q; q++)
				if (*q < 0x20 || *q > 0x7e)
					return fail(c, "%s: text of plain characters", what);
			break;
		case OMCID_RA_DHCP_CLIENT_ID:
			if (!member(x, "form", &y) || !word_of(c, y, FORM, "form", &w))
				return fail(c, "%s: form mac or text", what);
			r->text = FORM[w];
			break;
		case OMCID_RA_IGMP_VERSION:
			if (!member(x, "v", &y) || !vint(c, y, 2, 3, "v", &i64))
				return fail(c, "%s: v 2 or 3", what);
			r->num = (u16)i64;
			break;
		case OMCID_RA_MTU:
			if (!member(x, "bytes", &y) || !vint(c, y, 576, 9216, "bytes", &i64))
				return fail(c, "%s: bytes 576-9216", what);
			r->num = (u16)i64;
			break;
		default:   /* wan_mac_gateway: the kind says it all */
			break;
		}
		p->nadvice++;
	}
	p->advice = a;
	return true;
}

/* the stack of that name among S's entries, else NULL */
static const struct omcid_persona *src_stack(const struct src *S, const char *name)
{
	for (u32 i = S ? S->ndev : 0; S && i < S->n; i++)
		if (str_eq(S->p[i].name, name))
			return &S->p[i];
	return NULL;
}

/* a JSON string decoded BY RFC 8259 into out (cap bytes, NUL-terminated): a \uXXXX escape is a code point, written as
 * UTF-8 (a surrogate pair as one); a raw byte stands for itself. lib/json's jv_str reads \u0080-\u00ff as ONE byte (the pair
 * of the status writer's rule for a byte that is no text, omng_status.c) — right for a status value read back, wrong for a
 * template's text another writer made: an export's "\u00a7" (the G-010G-R template's section sign) must come back as the
 * two bytes it was. false = it does not fit, or an escape is malformed */
static bool str_rfc(struct jv v, char *out, u32 cap)
{
	u32 o = 0;
	if (!cap || v.n < 2 || v.p[0] != '"')
		return false;
	for (u32 i = 1; i + 1 < v.n; i++) {
		u32 cp = (u8)v.p[i], nb;
		if (v.p[i] == '\\' && i + 2 < v.n) {
			char e = v.p[++i];
			switch (e) {
			case 'n': cp = '\n'; break;
			case 't': cp = '\t'; break;
			case 'r': cp = '\r'; break;
			case 'b': cp = '\b'; break;
			case 'f': cp = '\f'; break;
			case 'u': {
				u32 w[2] = { 0, 0 }, nw = 1;
				for (u32 k = 0; k < nw; k++) {
					if (i + 4 >= v.n)
						return false;
					for (u32 d = 1; d <= 4; d++) {
						char h = (char)(v.p[i + d] | 0x20);
						if (!((h >= '0' && h <= '9') || (h >= 'a' && h <= 'f')))
							return false;
						w[k] = w[k] * 16u + (u32)(h <= '9' ? h - '0' : h - 'a' + 10);
					}
					i += 4;
					/* a high surrogate takes the low one that follows it */
					if (!k && w[0] >= 0xd800u && w[0] <= 0xdbffu && i + 6 < v.n && v.p[i + 1] == '\\' && v.p[i + 2] == 'u') {
						i += 2;
						nw = 2;
					}
				}
				cp = nw == 2 && w[1] >= 0xdc00u && w[1] <= 0xdfffu ? 0x10000u + ((w[0] - 0xd800u) << 10) + (w[1] - 0xdc00u) : w[0];
				if (nw == 2 && !(w[1] >= 0xdc00u && w[1] <= 0xdfffu))
					return false;
				nb = cp < 0x80u ? 1u : cp < 0x800u ? 2u : cp < 0x10000u ? 3u : 4u;
				if (o + nb >= cap)
					return false;
				if (nb == 1u) {
					out[o++] = (char)cp;
				} else if (nb == 2u) {
					out[o++] = (char)(0xc0u | (cp >> 6));
					out[o++] = (char)(0x80u | (cp & 0x3fu));
				} else if (nb == 3u) {
					out[o++] = (char)(0xe0u | (cp >> 12));
					out[o++] = (char)(0x80u | ((cp >> 6) & 0x3fu));
					out[o++] = (char)(0x80u | (cp & 0x3fu));
				} else {
					out[o++] = (char)(0xf0u | (cp >> 18));
					out[o++] = (char)(0x80u | ((cp >> 12) & 0x3fu));
					out[o++] = (char)(0x80u | ((cp >> 6) & 0x3fu));
					out[o++] = (char)(0x80u | (cp & 0x3fu));
				}
				continue;
			}
			default: cp = (u8)e; break;
			}
		}
		if (o + 1 >= cap)
			return false;
		out[o++] = (char)cp;
	}
	out[o] = 0;
	return true;
}

/* one DEVICE. mib_text (may be NULL) = the template an export document carries inline (the key is taken only then) */
static bool device_of(struct pctx *c, struct jv o, struct omcid_persona *p, bool export_doc)
{
	static const char *const ACC[] = { "strict", "promiscuous", "default", NULL };
	struct jv v, x;
	struct jit it;
	u32 w;
	s64 i64;
	const char *mib = NULL, *pad = NULL, *sync = NULL;
	p->kind = OMCID_PK_DEVICE;
	p->omcc = -1;
	p->tm = -1;
	p->accept = OMCID_PA_DEFAULT;
	if (!keys_ok(c, o, DEV_KEYS, "the entry", export_doc ? "mib_text" : NULL))
		return false;
	if (!fstr(c, o, "label", 80, true, &p->label) || !fstr(c, o, "oem", 200, false, &p->oem))
		return false;
	if (member(o, "evidence", &v)) {
		if (!word_of(c, v, EV_WORDS, "evidence", &w))
			return false;
		p->evidence = (u8)w;
	}
	/* W1208: what the facts were confirmed from — a list of 1-2 distinct words (shown, never a rule) */
	if (member(o, "evidence_from", &v)) {
		if (!jv_is(v, '[') || !jv_count(v) || jv_count(v) > ARRAY_LEN(EVFROM_BITS))
			return fail(c, "evidence_from must be a list of 1-2 of: firmware, recording");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			if (!word_of(c, x, EVFROM_WORDS, "evidence_from", &w))
				return false;
			if (p->evidence_from & EVFROM_BITS[w])
				return fail(c, "evidence_from: \"%s\" listed twice", EVFROM_WORDS[w]);
			p->evidence_from |= (u8)EVFROM_BITS[w];
		}
	}
	if (c->ship) {
		/* a local profile: never automatic, whatever its file says (the owner's pick by name is the consent); made on this
		 * module, so confirmed from nothing (W1208) */
		p->evidence = OMCID_PEV_PROVISIONAL;
		p->evidence_from = 0;
		p->local = true;
	}
	if (member(o, "match", &v)) {
		struct omcid_persona_id *ids;
		u32 n;
		if (!jv_is(v, '[') || !(n = jv_count(v)) || n > 32u)
			return fail(c, "match must be a list of 1-32 identities");
		if (!(ids = aalloc(c->A, n * (u32)sizeof *ids)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			static const char *const ok[] = { "vendor_id", "equipment_id_prefix", NULL };
			struct jv y;
			if (!keys_ok(c, x, ok, "match", NULL))
				return false;
			if (!member(x, "vendor_id", &y) || !vstr(c, y, 4, "vendor_id", &ids[p->nids].vendor) ||
			    strlen(ids[p->nids].vendor) != 4)
				return fail(c, "match: a vendor_id of 4 characters");
			if (!member(x, "equipment_id_prefix", &y) || !vstr(c, y, 20, "equipment_id_prefix", &ids[p->nids].equip) ||
			    !ids[p->nids].equip[0])
				return fail(c, "match: an equipment_id_prefix of 1-20 characters");
			for (u32 k = 0; k < p->nids; k++)
				if (str_eq(ids[k].vendor, ids[p->nids].vendor) && str_eq(ids[k].equip, ids[p->nids].equip))
					return fail(c, "match: an identity listed twice");
			p->nids++;
		}
		p->ids = ids;
	}
	/* an AUTOMATIC device (omcid_library.h): only its facts of evidence model | maker apply without the owner's word */
	c->gate = omcid_persona_automatic(p);
	if (!fstr(c, o, "stack", 24, false, &p->stack_name))
		return false;
	if (p->stack_name && (!name_ok(p->stack_name) || (c->ship && !src_stack(c->ship, p->stack_name))))
		return fail(c, "stack \"%s\" is not a stack of the library", p->stack_name);
	if (!label_values_of(c, o, p) || !lines_of(c, o, p) || !advice_of(c, o, p))
		return false;
	if (member(o, "accept", &v)) {
		if (!word_of(c, v, ACC, "accept", &w))
			return false;
		p->accept = (u8)w;
		p->accept_set = true;   /* W1189: the entry states it (the document's accept_from) */
	}
	/* the shape's source: the device's own template (`mib`; an export document: `mib_text`), a module template by name
	 * (`module_mib`), or neither */
	if (!fstr(c, o, "mib", 48, false, &mib) || !opt_value(c, o, "module_mib", "gpon.onu.mib_file", false, &p->module_mib))
		return false;
	if (export_doc && member(o, "mib_text", &v)) {
		char *t, nm[40];
		bool ok;
		if (mib)
			return fail(c, "mib beside mib_text: an export carries its template inline");
		if (!(t = malloc(OMCID_LIB_TMPL_MAX)))
			return fail(c, "out of memory");
		snprintf(nm, sizeof nm, "%s.ini", p->name);
		ok = jv_is(v, '"') && str_rfc(v, t, OMCID_LIB_TMPL_MAX) && t[0] ? template_keep(c, nm, t, (u32)strlen(t), p) :
		     fail(c, "mib_text must be a template's text of at most 32 KiB");
		free(t);
		if (!ok)
			return false;
	} else if (mib && !read_template(c, mib, p)) {
		return false;
	}
	if (p->mib && p->module_mib)
		return fail(c, "mib and module_mib: a device has one template");
	if (!opt_value(c, o, "uni_type", "gpon.onu.uni_type", false, &p->uni_type) ||
	    !opt_value(c, o, "veip_layout", "gpon.onu.veip_layout", false, &p->veip_layout) ||
	    !opt_value(c, o, "pon_slot", "gpon.onu.pon_slot", true, &p->pon_slot) ||
	    !opt_value(c, o, "ip_hosts", "gpon.onu.ip_hosts", true, &p->ip_hosts))
		return false;
	if (p->mib && (p->uni_type || p->veip_layout || p->pon_slot || p->ip_hosts))
		return fail(c, "uni_type / veip_layout / pon_slot / ip_hosts shape the module's template: a device with its own "
			    "(mib) has none");
	if (member(o, "omcc", &v)) {
		if (!vint(c, v, 0, 255, "omcc", &i64))
			return false;
		p->omcc = (int)i64;
	}
	if (member(o, "tm_option", &v)) {
		if (!vint(c, v, 0, 2, "tm_option", &i64))
			return false;
		p->tm = (int)i64;
	}
	if (!opt_value(c, o, "ident_pad", "gpon.onu.ident_pad", false, &pad) ||
	    !opt_value(c, o, "cp_hw_ver_sync", "gpon.onu.cp_hw_ver_sync", false, &sync))
		return false;
	if (pad)
		p->ident_pad = str_eq(pad, "space") ? 2u : 1u;
	if (sync)
		p->cp_sync = (u8)(1u + (str_eq(sync, "all") ? OMCID_ME6_ALL : str_eq(sync, "1") ? OMCID_ME6_VERSION : OMCID_ME6_OFF));
	if (member(o, "iop_mask", &v)) {
		if (!vint(c, v, 0, 4294967295ll, "iop_mask", &i64))
			return false;
		p->iop_mask = (u32)i64;
		p->iop_set = true;
	}
	if (member(o, "router_point", &v)) {
		if (!vint(c, v, 11, 329, "router_point", &i64) || (i64 != 11 && i64 != 329))
			return fail(c, "router_point 11 or 329");
		p->router_cls = (u16)i64;
	}
	/* the SHAPE-BOUND facts need the device's own template (omcid_profile.h R4: they apply only while it is the shape). The
	 * other three a template device shipped with — me_types, sw_images, test_readings — apply under any shape, so a device
	 * without a template of its own may state them: an export of a template device under a template the owner named keeps
	 * them (W1189 §1.7) */
	if (!p->mib && (p->router_cls || member(o, "sink_classes", &v)))
		return fail(c, "router_point / sink_classes shape a template device (mib)");
	if (!shape_of(c, o, p))
		return false;
	if (member(o, "sink_classes", &v)) {
		if (!vids(c, v, "sink_classes", false, &p->sink, &p->nsink))
			return false;
		for (u32 k = 0; k < p->nsink; k++)
			if (!omcid_model_find(p->sink[k]))
				return fail(c, "sink class %u is not one of omcid's model classes", (unsigned)p->sink[k]);
	}
	if (member(o, "me_types", &v) && !vids(c, v, "me_types", false, &p->me_types, &p->nme_types))
		return false;
	if (member(o, "quirks", &v)) {
		if (!quirk_list(c, v, &p->quirks))
			return false;
		p->quirks_set = true;
		p->fact_ev[OMCID_PF_QUIRKS] = p->evidence;   /* W1189: a device's plain list has the device's evidence */
	}
	return dying_gasp_of(c, o, p) && facts_of(c, o, p);
}

/* ---------------------------------------------------------------------------- a stack */
static const char *const STK_KEYS[] = { "name", "label", "maker", "stack", "prefixes", "evidence", "answers", "omcc",
					"known_classes", "success_classes", "absent_classes", "refusals", "fixed_answers",
					"classes", "quirks", "ext_lengths", NULL };

static bool stack_of(struct pctx *c, struct jv o, struct omcid_persona *p)
{
	struct jv v, x;
	struct jit it;
	u32 n, w;
	p->kind = OMCID_PK_STACK;
	p->omcc = -1;
	p->tm = -1;
	p->accept = OMCID_PA_DEFAULT;
	p->evidence = OMCID_PEV_PROVISIONAL;   /* a stack fact that names no evidence is held, not applied */
	c->gate = true;
	if (!keys_ok(c, o, STK_KEYS, "the entry", NULL))
		return false;
	if (!fstr(c, o, "label", 80, true, &p->label) || !fstr(c, o, "maker", 80, true, &p->maker) ||
	    !fstr(c, o, "stack", 120, true, &p->stack))
		return false;
	if (member(o, "evidence", &v)) {
		if (!word_of(c, v, EV_WORDS, "evidence", &w))
			return false;
		p->evidence = (u8)w;
	}
	/* the serial maker codes whose fallback guess the stack is: 0-8 (a stack only devices name has none) */
	if (member(o, "prefixes", &v)) {
		const char **pre = NULL;
		if (!jv_is(v, '[') || (n = jv_count(v)) > 8u || (n && !(pre = aalloc(c->A, n * (u32)sizeof *pre))))
			return fail(c, "prefixes: at most 8 serial maker codes");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			if (!vstr(c, x, 4, "prefix", &pre[p->nprefixes]) || strlen(pre[p->nprefixes]) != 4)
				return fail(c, "prefixes: 4 characters each");
			p->nprefixes++;
		}
		p->prefixes = pre;
	}
	return facts_of(c, o, p);
}

/* ---------------------------------------------------------------------------- the shipped document */
/* the entries of one kind into out (room for every element of list) */
static bool entries(struct pctx *c, struct jv list, bool dev, struct omcid_persona *out, u32 *n)
{
	struct jit it;
	struct jv x, nm;
	char name[32];
	const char *kind = dev ? "device" : "stack";
	*n = 0;
	if (!list.n)
		return true;
	if (!jv_is(list, '['))
		return fail(c, "%ss must be a list", kind);
	(void)jit_start(list, &it);
	while (jit_next(&it, NULL, &x)) {
		if (!jv_is(x, '{') || !member(x, "name", &nm) || !jv_str(nm, name, sizeof name) || !name_ok(name))
			return fail(c, "a %s without a name (a-z, 0-9, _; at most 24)", kind);
		for (u32 k = 0; k < *n; k++)
			if (str_eq(out[k].name, name))
				return fail(c, "two %ss named %s", kind, name);
		memset(&out[*n], 0, sizeof out[*n]);
		snprintf(c->where, sizeof c->where, "%s %s", kind, name);
		if (!(out[*n].name = lstrn(c, name, (u32)strlen(name))))
			return fail(c, "out of memory");
		if (!(dev ? device_of(c, x, &out[*n], false) : stack_of(c, x, &out[*n])))
			return false;
		c->where[0] = 0;
		(*n)++;
	}
	return true;
}

static bool cross_checks(struct pctx *c, struct omcid_persona *p, u32 ndev, u32 n)
{
	for (u32 i = 0; i < n; i++) {
		/* W1153: gpon.onu.persona's two words are never a device's name (the option would mean two things) */
		if (i < ndev && (str_eq(p[i].name, "auto") || str_eq(p[i].name, "generic")))
			return fail(c, "a device named %s: the name is reserved (gpon.onu.persona %s)", p[i].name, p[i].name);
		/* W1189: x_ is the prefix of the owner's local profiles — a shipped name is never shadowed */
		if (!strncmp(p[i].name, "x_", 2))
			return fail(c, "%s: a name starting x_ is a local profile's", p[i].name);
		for (u32 j = ndev; i < ndev && j < n; j++)
			if (str_eq(p[i].name, p[j].name))
				return fail(c, "%s names a device and a stack", p[i].name);
		if (i < ndev && p[i].stack_name) {
			bool has = false;
			for (u32 j = ndev; j < n; j++)
				has |= str_eq(p[i].stack_name, p[j].name);
			if (!has)
				return fail(c, "device %s: stack \"%s\" is not a stack of the library", p[i].name, p[i].stack_name);
		}
	}
	/* the identities two AUTOMATIC devices match must not overlap (the choice would depend on the order) */
	for (u32 i = 0; i < ndev; i++) {
		for (u32 j = i + 1; omcid_persona_automatic(&p[i]) && j < ndev; j++)
			for (u32 a = 0; omcid_persona_automatic(&p[j]) && a < p[i].nids; a++)
				for (u32 b = 0; b < p[j].nids; b++) {
					const struct omcid_persona_id *x = &p[i].ids[a], *y = &p[j].ids[b];
					if (str_eq(x->vendor, y->vendor) && (str_startswith(x->equip, y->equip) ||
									  str_startswith(y->equip, x->equip)))
						return fail(c, "devices %s and %s: %s / %s and %s / %s overlap (the choice would depend "
							    "on the order)", p[i].name, p[j].name, x->vendor, x->equip, y->vendor, y->equip);
				}
	}
	for (u32 i = ndev; i < n; i++)
		for (u32 j = i + 1; j < n; j++)
			for (u32 a = 0; a < p[i].nprefixes; a++)
				for (u32 b = 0; b < p[j].nprefixes; b++)
					if (str_eq(p[i].prefixes[a], p[j].prefixes[b]))
						return fail(c, "stacks %s and %s both claim the maker code %s", p[i].name, p[j].name,
							    p[i].prefixes[a]);
	return true;
}

/* the shipped text -> S's entries, or c->err */
static bool ship_parse(struct pctx *c, struct src *S, const char *text, u32 len)
{
	static const char *const TOP[] = { "format", "devices", "stacks", NULL };
	struct jv sd, sdev = { NULL, 0 }, sstk = { NULL, 0 }, v;
	struct omcid_persona *p;
	u32 nd = 0, ns = 0, wd, ws;
	s64 fmt;
	if (!jv_strict(text, len, 32, true, &sd) || !jv_is(sd, '{'))
		return fail(c, "the library is not one JSON object");
	if (!keys_ok(c, sd, TOP, "the library", NULL))
		return false;
	if (!member(sd, "format", &v) || !jv_s64(v, &fmt) || fmt != 3)
		return fail(c, "the library is not format 3");
	(void)member(sd, "devices", &sdev);
	(void)member(sd, "stacks", &sstk);
	wd = jv_count(sdev);
	ws = jv_count(sstk);
	/* (the local profiles are devices too: the library's bound holds with every one of them loaded) */
	if (wd > OMCID_LIB_DEV_MAX - OMCID_LIB_LOCAL_MAX)
		return fail(c, "more than %u devices", (unsigned)(OMCID_LIB_DEV_MAX - OMCID_LIB_LOCAL_MAX));
	if (ws > OMCID_LIB_STK_MAX)
		return fail(c, "more than %u stacks", (unsigned)OMCID_LIB_STK_MAX);
	if (!(p = aalloc(c->A, (wd + ws ? wd + ws : 1u) * (u32)sizeof *p)))
		return fail(c, "out of memory");
	if (!entries(c, sdev, true, p, &nd) || !entries(c, sstk, false, p + nd, &ns))
		return false;
	if (!cross_checks(c, p, nd, nd + ns))
		return false;
	S->p = p;
	S->ndev = nd;
	S->n = nd + ns;
	return true;
}

/* the shipped library's text parsed: a text that did not load carries the reason (ok false). NULL = out of memory */
static struct src *ship_new(const char *text, u32 len, const char *tmpl_dir, omcid_lib_read_fn rd, void *user)
{
	struct pctx c;
	struct src *S = calloc(1, sizeof *S);
	if (!S)
		return NULL;
	memset(&c, 0, sizeof c);
	c.A = &S->A;
	c.tmpl_dir = tmpl_dir;
	c.rd = rd;
	c.user = user;
	if (!text || !len) {
		snprintf(S->error, sizeof S->error, "no library file");
	} else if (ship_parse(&c, S, text, len)) {
		S->ok = true;
	} else {
		snprintf(S->error, sizeof S->error, "%s", c.err[0] ? c.err : "the library does not load");
		arena_free(&S->A);
		S->p = NULL;
		S->n = S->ndev = 0;
	}
	return S;
}

/* ---------------------------------------------------------------------------- a profile document (a local profile) */
/* the members of an export document beside its device (W1189 §1.7): typed here, read by the importer */
static bool export_members(struct pctx *c, struct jv doc)
{
	struct jv v, x;
	struct jit it;
	char t[40];
	if (!member(doc, "kind", &v) || !jv_str(v, t, sizeof t) || !str_eq(t, "export"))
		return fail(c, "kind must be \"export\"");
	if (member(doc, "made_with", &v) && (!jv_is(v, '"') || !jv_str(v, t, sizeof t)))
		return fail(c, "made_with must be a text of at most 39 characters");
	if (member(doc, "based_on", &v) && !jv_is(v, '{'))
		return fail(c, "based_on must be an object");
	if (member(doc, "changes", &v) && !jv_is(v, '['))
		return fail(c, "changes must be a list");
	if (member(doc, "line", &v) && !jv_is(v, '{') && !jv_is_null(v))
		return fail(c, "line must be an object");
	if (member(doc, "verdict", &v) && !jv_is(v, '{') && !jv_is_null(v))
		return fail(c, "verdict must be an object");
	if (member(doc, "stack_rows", &v)) {
		/* the fact switches of scope stack: the one thing a device entry cannot fold */
		if (!jv_is(v, '[') || jv_count(v) > 16u)
			return fail(c, "stack_rows must be a list of at most 16 rows");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			struct omng_prow r;
			if (!jv_str(x, t, sizeof t) || !omng_prow_parse(OMNG_PROW_FACT, t, &r, NULL, 0) || r.scope != OMNG_PS_STACK)
				return fail(c, "stack_rows: a row is +stack.FACT or -stack.FACT");
		}
	}
	return true;
}

/* ONE profile document -> a parsed text holding its device, checked against ship's entries. file (may be NULL) = the name
 * it has in the local directory: the device's name + ".json". export_ok: an export document is taken too. The result is
 * never NULL but on an allocation failure; ok false = why in its error; name (28 bytes) = the device's name as far as read */
static struct src *local_new(const struct src *ship, const char *file, const char *text, u32 len, const char *tmpl, u32 tlen,
			     bool export_ok, char *name)
{
	static const char *const TOP[] = { "format", "device", NULL };
	static const char *const XTOP[] = { "format", "device", "kind", "made_with", "based_on", "changes", "stack_rows", "line",
					    "verdict", NULL };
	struct pctx c;
	struct src *S = calloc(1, sizeof *S);
	struct jv doc, dev, v, nm;
	struct omcid_persona *p;
	char n[32] = "", want[40];
	s64 fmt;
	bool xdoc, ok = false;
	name[0] = 0;
	if (!S)
		return NULL;
	memset(&c, 0, sizeof c);
	c.A = &S->A;
	c.ship = ship;
	c.tmpl_text = tmpl;
	c.tmpl_len = tlen;
	S->ship = ship;
	if (!jv_strict(text, len, 32, true, &doc) || !jv_is(doc, '{')) {
		(void)fail(&c, "not one JSON object");
		goto out;
	}
	xdoc = export_ok && member(doc, "kind", &v);
	if (!keys_ok(&c, doc, xdoc ? XTOP : TOP, "the profile", NULL))
		goto out;
	if (!member(doc, "format", &v) || !jv_s64(v, &fmt) || fmt != 3) {
		(void)fail(&c, "not format 3");
		goto out;
	}
	if (xdoc && !export_members(&c, doc))
		goto out;
	if (!member(doc, "device", &dev) || !jv_is(dev, '{')) {
		(void)fail(&c, "\"device\" is missing (a profile holds one device)");
		goto out;
	}
	if (!member(dev, "name", &nm) || !jv_str(nm, n, sizeof n) || !name_ok(n) || strncmp(n, "x_", 2) || !n[2]) {
		(void)fail(&c, "the device's name must start x_ (a-z, 0-9, _; at most 24)");
		goto out;
	}
	snprintf(name, 28, "%s", n);
	snprintf(want, sizeof want, "%s.json", n);
	if (file && !str_eq(file, want)) {
		(void)fail(&c, "the device is named %s: its file must be %s", n, want);
		goto out;
	}
	if (!(p = aalloc(&S->A, (u32)sizeof *p))) {
		(void)fail(&c, "out of memory");
		goto out;
	}
	memset(p, 0, sizeof *p);
	snprintf(c.where, sizeof c.where, "device %s", n);
	if (!(p->name = lstrn(&c, n, (u32)strlen(n)))) {
		(void)fail(&c, "out of memory");
		goto out;
	}
	if (!device_of(&c, dev, p, xdoc))
		goto out;
	S->p = p;
	S->n = S->ndev = 1;
	ok = true;
out:
	S->ok = ok;
	if (!ok) {
		snprintf(S->error, sizeof S->error, "%s", c.err[0] ? c.err : "the profile does not load");
		arena_free(&S->A);
		S->p = NULL;
		S->n = S->ndev = 0;
	}
	return S;
}

/* ------------------------------------------------------------------------------------------------ the cache */
static struct src *g_srcs;                 /* every parsed text a cached library holds */
static struct lib_full *g_views;           /* every library omcid_library_refresh gave and the sweep has not freed */
static const struct omcid_library *g_cur;
static struct omcid_library g_empty;       /* before any load: nothing (the default policy) */

const struct omcid_library *omcid_library_current(void) { return g_cur ? g_cur : &g_empty; }

static struct src *src_find(const u8 key[SHA256_LEN], const struct src *ship)
{
	for (struct src *S = g_srcs; S; S = S->next)
		if (S->ship == ship && !memcmp(S->key, key, SHA256_LEN))
			return S;
	return NULL;
}

static void src_cache(struct src *S)
{
	if (S->cached)
		return;
	S->cached = true;
	S->next = g_srcs;
	g_srcs = S;
}

/* the local profiles of one library being put together */
struct lset {
	struct src *loc[OMCID_LIB_LOCAL_MAX];
	u32 nloc;
	struct omcid_lib_local shown[OMCID_LIB_LOCAL_SHOWN];
	u32 nshown, more;
};

static struct omcid_lib_local *lset_row(struct lset *L, const char *file)
{
	struct omcid_lib_local *r;
	if (L->nshown >= OMCID_LIB_LOCAL_SHOWN) {
		L->more++;
		return NULL;
	}
	r = &L->shown[L->nshown++];
	memset(r, 0, sizeof *r);
	snprintf(r->file, sizeof r->file, "%s", file);
	return r;
}

static void lset_refuse(struct lset *L, const char *file, const char *why)
{
	struct omcid_lib_local *r = lset_row(L, file);
	if (r)
		snprintf(r->error, sizeof r->error, "%s", why);
}

/* x_<name>.json, <name> of a-z 0-9 _ (the whole device name at most 24) */
static bool local_file_ok(const char *f)
{
	char n[32];
	size_t l = strlen(f);
	if (l < 8 || l > 24 + 5 || strcmp(f + l - 5, ".json") || strncmp(f, "x_", 2))
		return false;
	memcpy(n, f, l - 5);
	n[l - 5] = 0;
	return name_ok(n);
}

static int cmp_name(const void *a, const void *b) { return strcmp(*(const char *const *)a, *(const char *const *)b); }

/* the local directory read into L: every x_<name>.json in name order, at most OMCID_LIB_LOCAL_MAX of them; a file that does
 * not load is named with its reason and costs no other. buf (cap bytes: at least the two text bounds + 2) is the read
 * buffer. A text parsed before (the cache's, same key) is reused */
static void locals_load(struct lset *L, const struct src *ship, const char *dir, omcid_lib_read_fn rd, omcid_lib_list_fn ls,
			void *user, char *buf, u32 cap)
{
	static char names[4096];
	const char *list[64];
	u32 nlist = 0, tried = 0;
	char *text = buf, *tmpl = buf + OMCID_LIB_LOCAL_TEXT_MAX + 1u;
	long nn;
	memset(L, 0, sizeof *L);
	if (!ship || !ship->ok || !dir || !ls || !rd || cap < OMCID_LIB_LOCAL_TEXT_MAX + OMCID_LIB_TMPL_MAX + 2u)
		return;
	nn = ls(user, dir, names, sizeof names);
	if (nn == -ENOENT || nn == 0)
		return;
	if (nn < 0 || nn > (long)sizeof names || names[nn - 1]) {
		lset_refuse(L, "", nn == -EFBIG ? "the local profiles' directory holds too many files to list" :
			    "the local profiles' directory cannot be read");
		return;
	}
	for (const char *s = names; s < names + nn; s += strlen(s) + 1u) {
		size_t l = strlen(s);
		if (l < 5 || strcmp(s + l - 5, ".json"))
			continue;   /* (a template, x_<name>.ini, is read with its profile) */
		if (nlist < ARRAY_LEN(list))
			list[nlist++] = s;
		else
			L->more++;
	}
	qsort(list, nlist, sizeof list[0], cmp_name);
	/* the profiles the library reads: the first OMCID_LIB_LOCAL_MAX files with a profile's name, each with its row */
	for (u32 i = 0; i < nlist && tried < OMCID_LIB_LOCAL_MAX; i++) {
		const char *f = list[i];
		char path[200], name[28];
		struct sha256 h;
		u8 key[SHA256_LEN];
		struct src *S;
		struct omcid_lib_local *r;
		long n, tn;
		if (!local_file_ok(f))
			continue;
		tried++;
		list[i] = NULL;   /* (read: the second pass names the others) */
		r = lset_row(L, f);   /* (never NULL: at most OMCID_LIB_LOCAL_MAX rows are taken here) */
		snprintf(path, sizeof path, "%s%s", dir, f);
		n = rd(user, path, text, OMCID_LIB_LOCAL_TEXT_MAX + 1u);
		if (n <= 0) {
			snprintf(r->error, sizeof r->error, "%s", n == -EFBIG ? "larger than 64 KiB" : n == 0 ? "empty" :
				 "cannot be read");
			continue;
		}
		snprintf(path, sizeof path, "%s%.*s.ini", dir, (int)(strlen(f) - 5u), f);
		tn = rd(user, path, tmpl, OMCID_LIB_TMPL_MAX);
		if (tn < 0 && tn != -ENOENT) {
			snprintf(r->error, sizeof r->error, "%s", tn == -EFBIG ? "its template is larger than 32 KiB" :
				 "its template cannot be read");
			continue;
		}
		sha256_init(&h);
		sha256_update(&h, "L", 1);
		sha256_update(&h, f, strlen(f) + 1u);
		sha256_update(&h, text, (size_t)n);
		sha256_update(&h, tn > 0 ? "T" : "t", 1);
		if (tn > 0)
			sha256_update(&h, tmpl, (size_t)tn);
		sha256_final(&h, key);
		S = src_find(key, ship);
		if (!S) {
			if (!(S = local_new(ship, f, text, (u32)n, tn > 0 ? tmpl : NULL, tn > 0 ? (u32)tn : 0u, false, name))) {
				snprintf(r->error, sizeof r->error, "out of memory");
				continue;
			}
			if (!S->ok) {
				snprintf(r->error, sizeof r->error, "%s", S->error);
				src_free(S);
				continue;
			}
			memcpy(S->key, key, sizeof key);
		}
		snprintf(r->name, sizeof r->name, "%s", S->p[0].name);
		r->loaded = true;
		L->loc[L->nloc++] = S;
	}
	/* ... and every other .json file, named with why it is not read */
	for (u32 i = 0; i < nlist; i++)
		if (list[i])
			lset_refuse(L, list[i], local_file_ok(list[i]) ? "more local profiles than the library takes (4): not read" :
				    "not a local profile's file name (x_<name>.json: a-z, 0-9, _)");
}

/* the fresh (not cached) texts of L, freed (the library was not made) */
static void lset_drop(struct lset *L)
{
	for (u32 i = 0; i < L->nloc; i++)
		if (!L->loc[i]->cached)
			src_free(L->loc[i]);
	L->nloc = 0;
}

/* a library of the shipped text and L's local profiles. NULL = out of memory (nothing of L or ship is freed) */
static struct lib_full *view_new(struct src *ship, const struct lset *L)
{
	struct lib_full *V = calloc(1, sizeof *V);
	if (!V)
		return NULL;
	V->ship = ship;
	V->pub.loaded = ship->ok;
	snprintf(V->pub.error, sizeof V->pub.error, "%s", ship->error);
	V->pub.p = ship->p;
	V->pub.n = ship->n;
	V->pub.ndev = ship->ndev;
	if (L->nloc) {
		struct omcid_persona *a = malloc((ship->n + L->nloc) * sizeof *a);
		if (!a) {
			free(V);
			return NULL;
		}
		memcpy(a, ship->p, ship->ndev * sizeof *a);
		for (u32 i = 0; i < L->nloc; i++)
			a[ship->ndev + i] = L->loc[i]->p[0];
		memcpy(a + ship->ndev + L->nloc, ship->p + ship->ndev, (ship->n - ship->ndev) * sizeof *a);
		V->arr = V->pub.p = a;
		V->pub.ndev = ship->ndev + L->nloc;
		V->pub.n = ship->n + L->nloc;
	}
	for (u32 i = 0; i < L->nloc; i++)
		V->loc[i] = L->loc[i];
	V->nloc = L->nloc;
	memcpy(V->pub.local, L->shown, sizeof V->pub.local);
	V->pub.nlocal = L->nshown;
	V->pub.local_more = L->more;
	return V;
}

static void view_free(struct lib_full *V)
{
	free(V->arr);
	free(V);
}

/* the content key of a library: its shipped text's and what each local file gave */
static void view_key(const struct src *ship, const struct lset *L, u8 key[SHA256_LEN])
{
	struct sha256 h;
	u32 li = 0;
	sha256_init(&h);
	sha256_update(&h, "V", 1);
	sha256_update(&h, ship->key, SHA256_LEN);
	for (u32 i = 0; i < L->nshown; i++) {
		const struct omcid_lib_local *r = &L->shown[i];
		sha256_update(&h, r->file, strlen(r->file) + 1u);
		sha256_update(&h, r->loaded ? "1" : "0", 1);
		if (r->loaded)
			sha256_update(&h, L->loc[li++]->key, SHA256_LEN);
		else
			sha256_update(&h, r->error, strlen(r->error) + 1u);
	}
	sha256_update(&h, &L->more, sizeof L->more);
	sha256_final(&h, key);
}

const struct omcid_library *omcid_library_refresh(const char *shipped_path, const char *tmpl_dir, const char *local_dir,
						  omcid_lib_read_fn rd, omcid_lib_list_fn ls, void *user)
{
	static char sbuf[OMCID_LIB_TEXT_MAX];
	long sn = rd ? rd(user, shipped_path, sbuf, sizeof sbuf) : -ENOENT;
	struct sha256 h;
	u8 key[SHA256_LEN];
	struct src *ship;
	struct lset L;
	struct lib_full *V;
	/* the shipped text: parsed once per content (a file that cannot be read is a content too: its reason) */
	sha256_init(&h);
	sha256_update(&h, "S", 1);
	if (sn > 0)
		sha256_update(&h, sbuf, (size_t)sn);
	else
		sha256_update(&h, sn == -ENOENT ? "a" : sn == -EFBIG ? "b" : sn == 0 ? "e" : "x", 1);
	sha256_final(&h, key);
	if (!(ship = src_find(key, NULL))) {
		if (!(ship = ship_new(sn > 0 ? sbuf : NULL, sn > 0 ? (u32)sn : 0u, tmpl_dir, rd, user)))
			return omcid_library_current();
		if (sn <= 0)
			snprintf(ship->error, sizeof ship->error, "%s: %s", shipped_path, sn == -ENOENT ? "absent" : sn == -EFBIG ?
				 "larger than the loader reads" : sn == 0 ? "empty" : "cannot be read");
		memcpy(ship->key, key, sizeof key);
	}
	/* the local profiles (the shipped text is parsed: its buffer is free for them) */
	locals_load(&L, ship, local_dir, rd, ls, user, sbuf, sizeof sbuf);
	view_key(ship, &L, key);
	for (V = g_views; V; V = V->next)
		if (!memcmp(V->pub.key, key, sizeof key)) {
			lset_drop(&L);
			if (!ship->cached)
				src_free(ship);
			return g_cur = &V->pub;
		}
	if (!(V = view_new(ship, &L))) {
		lset_drop(&L);
		if (!ship->cached)
			src_free(ship);
		return omcid_library_current();
	}
	memcpy(V->pub.key, key, sizeof key);
	src_cache(ship);
	for (u32 i = 0; i < V->nloc; i++)
		src_cache(V->loc[i]);
	V->next = g_views;
	g_views = V;
	return g_cur = &V->pub;
}

void omcid_library_keep(const struct omcid_library *const *live, u32 n)
{
	struct lib_full **pv = &g_views;
	struct src **ps = &g_srcs;
	for (struct src *S = g_srcs; S; S = S->next)
		S->mark = false;
	for (struct lib_full *V = g_views; V; V = V->next) {
		V->mark = &V->pub == g_cur;
		for (u32 i = 0; i < n && !V->mark; i++)
			V->mark = live[i] == &V->pub;
		if (!V->mark)
			continue;
		V->ship->mark = true;
		for (u32 i = 0; i < V->nloc; i++)
			V->loc[i]->mark = true;
	}
	while (*pv) {
		struct lib_full *V = *pv;
		if (V->mark) {
			pv = &V->next;
			continue;
		}
		*pv = V->next;
		view_free(V);
	}
	while (*ps) {
		struct src *S = *ps;
		if (S->mark) {
			ps = &S->next;
			continue;
		}
		*ps = S->next;
		src_free(S);
	}
}

u32 omcid_library_cached(u32 *texts)
{
	u32 nv = 0, ns = 0;
	for (const struct lib_full *V = g_views; V; V = V->next)
		nv++;
	for (const struct src *S = g_srcs; S; S = S->next)
		ns++;
	if (texts)
		*texts = ns;
	return nv;
}

bool omcid_library_check_profile(const struct omcid_library *lib, const char *file, const char *text, u32 len,
				 const char *tmpl, u32 tlen, struct omcid_lib_local *res)
{
	const struct lib_full *V = (const struct lib_full *)(const void *)lib;
	struct omcid_lib_local r;
	struct src *S;
	bool ok = false;
	memset(&r, 0, sizeof r);
	snprintf(r.file, sizeof r.file, "%s", file ? file : "");
	if (!lib || lib == &g_empty || !lib->loaded) {
		snprintf(r.error, sizeof r.error, "the device profiles are not loaded: a profile is checked against them");
	} else if (!text || !len) {
		snprintf(r.error, sizeof r.error, "empty");
	} else if (len > OMCID_LIB_LOCAL_TEXT_MAX) {
		snprintf(r.error, sizeof r.error, "larger than 64 KiB");
	} else if (tlen >= OMCID_LIB_TMPL_MAX) {
		snprintf(r.error, sizeof r.error, "its template is larger than 32 KiB");
	} else if (!(S = local_new(V->ship, file, text, len, tmpl, tlen, true, r.name))) {
		snprintf(r.error, sizeof r.error, "out of memory");
	} else {
		ok = S->ok;
		if (!ok)
			snprintf(r.error, sizeof r.error, "%s", S->error);
		src_free(S);
	}
	r.loaded = ok;
	if (res)
		*res = r;
	return ok;
}

const struct omcid_persona *omcid_library_find(const char *name)
{
	const struct omcid_library *lib = omcid_library_current();
	for (u32 i = 0; name && i < lib->n; i++)
		if (str_eq(name, lib->p[i].name))
			return &lib->p[i];
	return NULL;
}
