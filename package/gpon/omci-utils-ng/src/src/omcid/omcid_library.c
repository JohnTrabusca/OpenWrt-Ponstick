/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_library.c — THE PERSONA LIBRARY's one loader (TASKS #694 / #695, W1091; the format and the rules: omcid_library.h). PURE
 * tier: the files come through the caller's reader. OMCID-FIX(persona): stock2 has no persona and no library. */
#include "omcid.h"
#include "omcid_library.h"
#include "omcid_persona.h"
#include "omcid_table.h"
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
struct blk { struct blk *next; u32 used, cap; u8 *mem; };
struct lib_full {
	struct omcid_library pub;
	struct blk *blocks;
};

static void *lalloc(struct lib_full *L, u32 n)
{
	struct blk *b = L->blocks;
	n = (n + 7u) & ~7u;
	if (!b || b->used + n > b->cap) {
		u32 cap = n > 16384u ? n : 16384u;
		struct blk *nb = calloc(1, sizeof *nb + cap);
		if (!nb)
			return NULL;
		nb->mem = (u8 *)(nb + 1);
		nb->cap = cap;
		nb->next = L->blocks;
		L->blocks = b = nb;
	}
	b->used += n;
	return b->mem + b->used - n;
}

static void lib_free(struct lib_full *L)
{
	if (!L)
		return;
	for (struct blk *b = L->blocks, *n; b; b = n) {
		n = b->next;
		free(b);
	}
	free(L);
}

/* ------------------------------------------------------------------------------------------------ the context */
struct pctx {
	struct lib_full *L;
	char err[192];
	char where[64];                 /* "device fgw6", "stack huawei", "overlay" */
	const char *tmpl_dir;
	omcid_lib_read_fn rd;
	void *user;
	struct jv apply;                /* the overlay's `apply` (n 0 = none) */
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
	char *d = lalloc(c->L, n + 1u);
	if (!d)
		return NULL;
	memcpy(d, s, n);
	d[n] = 0;
	return d;
}

/* ---------------------------------------------------------------------------- an entry: shipped + overlay delta */
struct ent { struct jv ship, over; };   /* n 0 = that side absent */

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

/* the field: the overlay's when it names it (null = removed), else the shipped one */
static bool field(const struct ent *e, const char *key, struct jv *out)
{
	struct jv v;
	if (member(e->over, key, &v)) {
		if (jv_is_null(v))
			return false;
		*out = v;
		return true;
	}
	if (member(e->ship, key, &v) && !jv_is_null(v)) {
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

/* every key of an object is allowed (the fence: an unknown field is refused, never ignored) */
static bool keys_ok(struct pctx *c, struct jv obj, const char *const *allowed, const char *what)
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
		if (!is_text_key(kt) && !in_list(kt, allowed))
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

static bool fstr(struct pctx *c, const struct ent *e, const char *key, u32 maxlen, bool need, const char **out)
{
	struct jv v;
	*out = NULL;
	if (!field(e, key, &v))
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
	char t[32];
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
	if (cnt > 4096u || !(a = lalloc(c->L, cnt * 2u)))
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

/* ---------------------------------------------------------------------------- evidence and the facts */
static const char *const EV_WORDS[] = { "model", "maker", "provisional", NULL };

/* is the persona named in the overlay's `apply` */
static bool applied_by_overlay(struct pctx *c, const char *name)
{
	struct jit it;
	struct jv x;
	char t[32];
	if (!c->apply.n || !jit_start(c->apply, &it))
		return false;
	while (jit_next(&it, NULL, &x))
		if (jv_str(x, t, sizeof t) && str_eq(t, name))
			return true;
	return false;
}

struct prov { const char *v[16]; u32 n; };

/* a fact's evidence (default: the persona's) and whether it applies; a fact that does not is listed for the owner */
static bool fact_ev(struct pctx *c, struct jv obj, u8 def, const char *pname, const char *fact, struct prov *pv, u8 *ev,
		    bool *apply)
{
	struct jv v;
	u32 w = def;
	if (member(obj, "evidence", &v) && !word_of(c, v, EV_WORDS, "evidence", &w))
		return false;
	*ev = (u8)w;
	*apply = w != OMCID_PEV_PROVISIONAL || applied_by_overlay(c, pname);
	if (!*apply && pv->n < ARRAY_LEN(pv->v))
		pv->v[pv->n++] = fact;
	return true;
}

/* a fact object {v, evidence, src}: its value in *val */
static bool fact_obj(struct pctx *c, struct jv obj, const char *fact, struct jv *val)
{
	static const char *const ok[] = { "v", "evidence", NULL };
	if (!jv_is(obj, '{'))
		return fail(c, "\"%s\" must be an object {v, evidence, src}", fact);
	if (!keys_ok(c, obj, ok, fact))
		return false;
	if (!member(obj, "v", val))
		return fail(c, "\"%s\" has no v", fact);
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

static bool one_class(struct pctx *c, struct jv o, bool template_dev, u8 pev, const char *pname, struct prov *pv,
		      struct omcid_lib_class *lc, struct gl *gl, bool *keep)
{
	static const char *const ok[] = { "class", "name", "evidence", "creatable", "attrs", "get_values", "defaults", NULL };
	static const char *const aok[] = { "n", "name", "size", "access", "table", NULL };
	static const char *const gok[] = { "n", "hex", NULL };
	struct jv v, x;
	struct jit it;
	s64 id;
	const struct omcid_model_class *mc;
	const struct me_class *layout;
	char what[48];
	bool apply, creatable = false;
	memset(lc, 0, sizeof *lc);
	if (!jv_is(o, '{'))
		return fail(c, "classes: an entry is not an object");
	if (!member(o, "class", &v) || !vint(c, v, 1, 65535, "classes: class", &id))
		return fail(c, "classes: an entry without a class id");
	snprintf(what, sizeof what, "class %u", (unsigned)id);
	if (!keys_ok(c, o, ok, what))
		return false;
	if (!fact_ev(c, o, pev, pname, "classes", pv, &lc->evidence, &apply))
		return false;
	*keep = apply;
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
		if (!jv_is(v, '[') || !na || na > 16u)
			return fail(c, "%s: attrs must list 1-16 attributes", what);
		if (!(at = lalloc(c->L, na * (u32)sizeof *at)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n, size;
			u32 acc;
			bool tbl = false;
			struct jv y;
			if (!keys_ok(c, x, aok, what))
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
		if (template_dev)
			return fail(c, "%s: a template device's class needs its attrs", what);
		if (!mc || !mc->fallback)
			return fail(c, "%s: no attrs, and omcid does not model the class (its layout is unknown)", what);
		layout = mc->fallback;   /* lc->cls.attrs stays NULL: defaults on the model's layout */
	}
	if (member(o, "get_values", &v)) {
		if (!jv_is(v, '['))
			return fail(c, "%s: get_values must be a list", what);
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n;
			struct jv y;
			const struct me_attr *a;
			if (!keys_ok(c, x, gok, what) || !member(x, "n", &y) || !vint(c, y, 1, 16, "get_values n", &n))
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
		if (!(img = lalloc(c->L, OMCID_ME_DATA_MAX)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			s64 n;
			struct jv y;
			const struct me_attr *a;
			if (!keys_ok(c, x, gok, what) || !member(x, "n", &y) || !vint(c, y, 1, 16, "defaults n", &n))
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

static bool classes_of(struct pctx *c, const struct ent *e, struct omcid_persona *p, struct prov *pv)
{
	struct jv v, x;
	struct jit it;
	struct omcid_lib_class *a;
	struct gl *gl;
	u32 n, k = 0;
	if (!field(e, "classes", &v))
		return true;
	n = jv_count(v);
	if (!jv_is(v, '[') || n > 512u)
		return fail(c, "classes must be a list");
	if (!n)
		return true;
	if (!(a = lalloc(c->L, n * (u32)sizeof *a)) || !(gl = calloc(1, sizeof *gl)))
		return fail(c, "out of memory");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		bool keep = true;
		if (!one_class(c, x, p->mib != NULL, p->evidence, p->name, pv, &a[k], gl, &keep)) {
			free(gl);
			return false;
		}
		for (u32 i = 0; i < k; i++)
			if (a[i].cls.class_id == a[k].cls.class_id) {
				free(gl);
				return fail(c, "classes: class %u twice", (unsigned)a[k].cls.class_id);
			}
		if (keep)
			k++;
	}
	p->classes = a;
	p->nclasses = k;
	if (gl->n) {
		struct omcid_persona_get *g = lalloc(c->L, gl->n * (u32)sizeof *g);
		if (!g) {
			free(gl);
			return fail(c, "out of memory");
		}
		memcpy(g, gl->v, gl->n * sizeof *g);
		p->gets = g;
		p->ngets = gl->n;
	}
	free(gl);
	return true;
}

/* ---------------------------------------------------------------------------- the facts both kinds carry */
static const char *const ACT_WORDS[] = { "create", "delete", "set", "get", "get_next", "get_current", "test", "set_table",
					 NULL };
static const u8 ACT_IDS[] = { OMCI_ACT_CREATE, OMCI_ACT_DELETE, OMCI_ACT_SET, OMCI_ACT_GET, OMCI_ACT_GET_NEXT,
			      OMCI_ACT_GET_CURRENT, OMCI_ACT_TEST, OMCI_ACT_SET_TABLE };

static bool refusals_of(struct pctx *c, const struct ent *e, struct omcid_persona *p, struct prov *pv)
{
	static const char *const ok[] = { "class", "actions", "result", "evidence", NULL };
	struct jv v, x, y;
	struct jit it, it2;
	struct omcid_refusal_row *r;
	u32 n, k = 0;
	if (!field(e, "refusals", &v))
		return true;
	n = jv_count(v);
	if (!jv_is(v, '[') || n > 256u)
		return fail(c, "refusals must be a list");
	if (!n)
		return true;
	if (!(r = lalloc(c->L, n * (u32)sizeof *r)))
		return fail(c, "out of memory");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		s64 id, res = -1;
		bool apply;
		struct jv w1;
		if (!keys_ok(c, x, ok, "refusal"))
			return false;
		if (!member(x, "class", &y) || !vint(c, y, 1, 65535, "refusal class", &id))
			return fail(c, "a refusal names its class");
		if (member(x, "result", &y) && (!vint(c, y, 1, 9, "refusal result", &res) || res == 8))
			return fail(c, "refusal of class %u: result 1-7 or 9", (unsigned)id);
		if (!member(x, "actions", &y) || !jv_is(y, '[') || !jv_count(y))
			return fail(c, "refusal of class %u: a list of actions", (unsigned)id);
		if (!fact_ev(c, x, p->evidence, p->name, "refusals", pv, &r[k].evidence, &apply))
			return false;
		r[k].cls = (u16)id;
		r[k].result = (s16)res;
		(void)jit_start(y, &it2);
		while (jit_next(&it2, NULL, &w1)) {
			u32 w;
			if (!word_of(c, w1, ACT_WORDS, "refusal action", &w))
				return false;
			r[k].actions |= 1u << ACT_IDS[w];
		}
		if (apply)
			k++;   /* a provisional row is listed (provisional[]) and not kept */
		else
			memset(&r[k], 0, sizeof r[k]);
	}
	p->refusals = r;
	p->nrefusals = k;
	return true;
}

static bool ids_fact(struct pctx *c, const struct ent *e, const char *key, struct omcid_persona *p, struct prov *pv,
		     const u16 **out, u32 *n)
{
	struct jv o, v;
	u8 ev;
	bool apply;
	const u16 *a;
	u32 k;
	*out = NULL;
	*n = 0;
	if (!field(e, key, &o))
		return true;
	if (!fact_obj(c, o, key, &v) || !fact_ev(c, o, p->evidence, p->name, key, pv, &ev, &apply) ||
	    !vids(c, v, key, true, &a, &k))
		return false;
	if (apply) {
		*out = a;
		*n = k;
	}
	return true;
}

/* TASKS #688 (W1092): a DEVICE's `dying_gasp` — true / false (absent = true: every OEM stack with evidence announces a
 * clean stop; false only with its evidence, `dying_gasp_src` — ma5671a_own: 7.5.1 sends none). W1092's rule, kept by the
 * run-time loader (gen_persona.py's check until W1091). A stack carries none: with no device a reboot is announced
 * (OMNG_LINE_DYING_GASP_NO_PERSONA); a re-registration never is (omng_line.h, W1107) */
static bool dying_gasp_of(struct pctx *c, const struct ent *e, struct omcid_persona *p)
{
	struct jv v;
	bool b = true;
	p->dying_gasp = true;
	if (!field(e, "dying_gasp", &v))
		return true;
	if (p->kind != OMCID_PK_DEVICE)
		return fail(c, "dying_gasp is a device's property");
	if (!vbool(c, v, "dying_gasp", &b))
		return false;
	if (!b && !field(e, "dying_gasp_src", &v))
		return fail(c, "dying_gasp false needs its evidence (dying_gasp_src)");
	p->dying_gasp = b;
	return true;
}

/* the common facts, then the list of what was not applied */
static bool facts_of(struct pctx *c, const struct ent *e, struct omcid_persona *p)
{
	struct prov pv;
	memset(&pv, 0, sizeof pv);
	if (!ids_fact(c, e, "known_classes", p, &pv, &p->known, &p->nknown) || !refusals_of(c, e, p, &pv) ||
	    !classes_of(c, e, p, &pv) || !dying_gasp_of(c, e, p))
		return false;
	if (!ids_fact(c, e, "success_classes", p, &pv, &p->success, &p->nsuccess))
		return false;
	if (p->kind == OMCID_PK_STACK) {
		struct jv o, v;
		u8 ev;
		bool apply;
		u32 w;
		static const char *const AW[] = { "strict", "promiscuous", NULL };
		p->answers_ev = -1;
		if (field(e, "answers", &o)) {
			struct prov none;   /* (answers is shown whatever its evidence: answer-format data, never a rule by itself) */
			memset(&none, 0, sizeof none);
			if (!fact_obj(c, o, "answers", &v) || !word_of(c, v, AW, "answers", &w) ||
			    !fact_ev(c, o, p->evidence, p->name, "answers", &none, &ev, &apply))
				return false;
			p->answers = (u8)w;
			p->answers_ev = (s8)ev;
		}
		/* TASKS #707: the OMCC version the maker's ONTs PRESENT (ONU2-G attribute 2) — a fact {v 0-255, evidence}; applied
		 * like any fact (provisional: listed, not presented). omcid_config.c presents it where the device in force names none
		 * and gpon.onu.omcc_version is absent or refused */
		if (field(e, "omcc", &o)) {
			s64 i64;
			if (!fact_obj(c, o, "omcc", &v) || !vint(c, v, 0, 255, "omcc", &i64) ||
			    !fact_ev(c, o, p->evidence, p->name, "omcc", &pv, &ev, &apply))
				return false;
			if (apply)
				p->omcc = (int)i64;
		}
	}
	if (pv.n) {
		const char **a = lalloc(c->L, pv.n * (u32)sizeof *a);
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
static const char *const DEV_KEYS[] = { "name", "label", "oem", "evidence", "select", "match", "accept", "mib", "ont_version",
					"omcc", "tm_option", "router_point", "sink_classes", "me_types", "quirks", "classes",
					"known_classes", "success_classes", "refusals", "dying_gasp", NULL };
static const char *const QUIRK_WORDS[] = { "ext_vlan_tpid_8100", "table_get_with_others", "cp_vendor_from_mib", "cp_type_any",
					   NULL };
static const u32 QUIRK_BITS[] = { OMCID_PQ_EVTOCD_TPID_8100, OMCID_PQ_TBL_GET_WITH_OTHERS, OMCID_PQ_CP_VENDOR_FROM_MIB,
				  OMCID_PQ_CP_TYPE_ANY };

static bool name_ok(const char *s)
{
	if (!s || !s[0] || strlen(s) > 24 || !(s[0] >= 'a' && s[0] <= 'z'))
		return false;
	for (const char *q = s; *q; q++)
		if (!((*q >= 'a' && *q <= 'z') || (*q >= '0' && *q <= '9') || *q == '_'))
			return false;
	return true;
}

/* the template file: read through the reader, its comment and blank lines dropped (the MIB loader skips them too) */
static bool read_template(struct pctx *c, const char *file, struct omcid_persona *p)
{
	char path[160], *raw, *out;
	long n;
	u32 o = 0;
	const char *s;
	size_t fl = strlen(file);
	if (fl < 5 || fl > 48 || strcmp(file + fl - 4, ".ini"))
		return fail(c, "mib \"%s\": a template file name ending .ini", file);
	for (const char *q = file; *q; q++)
		if (!((*q >= 'a' && *q <= 'z') || (*q >= 'A' && *q <= 'Z') || (*q >= '0' && *q <= '9') || *q == '_' || *q == '-' ||
		      *q == '.') || (q[0] == '.' && q[1] == '.'))
			return fail(c, "mib \"%s\": not a plain file name", file);
	snprintf(path, sizeof path, "%s%s", c->tmpl_dir ? c->tmpl_dir : "", file);
	if (!c->rd || !(raw = malloc(OMCID_LIB_TMPL_MAX)))
		return fail(c, "mib %s: cannot be read", file);
	n = c->rd(c->user, path, raw, OMCID_LIB_TMPL_MAX);
	if (n <= 0) {
		free(raw);
		return fail(c, "mib %s: %s", path, n == -EFBIG ? "larger than 32 KiB" : n == 0 ? "empty" : "cannot be read");
	}
	if (!(out = lalloc(c->L, (u32)n + 1u))) {
		free(raw);
		return fail(c, "out of memory");
	}
	for (s = raw; s < raw + n;) {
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
	free(raw);
	p->mib = out;
	p->mib_len = o;
	if (!(p->mib_file = lstrn(c, file, (u32)fl)))
		return fail(c, "out of memory");
	return true;
}

static bool device_of(struct pctx *c, const struct ent *e, struct omcid_persona *p)
{
	struct jv v, x;
	struct jit it;
	u32 w;
	s64 i64;
	const char *mib = NULL;
	/* identity: its `match`; use: only gpon.onu.persona (W1153) or an overlay's `use` chooses it (TASKS #707: the stick's own serial chooses no device) */
	static const char *const SEL[] = { "identity", "use", NULL };
	static const char *const ACC[] = { "strict", "promiscuous", "default", NULL };
	u32 sel = 0;
	p->kind = OMCID_PK_DEVICE;
	p->omcc = -1;
	p->tm = -1;
	p->accept = OMCID_PA_DEFAULT;
	if (!keys_ok(c, e->ship, DEV_KEYS, "the entry") || !keys_ok(c, e->over, DEV_KEYS, "the overlay's entry"))
		return false;
	if (!fstr(c, e, "label", 80, true, &p->label) || !fstr(c, e, "oem", 200, false, &p->oem))
		return false;
	if (field(e, "evidence", &v)) {
		if (!word_of(c, v, EV_WORDS, "evidence", &w))
			return false;
		p->evidence = (u8)w;
	}
	if (field(e, "select", &v) && !word_of(c, v, SEL, "select", &sel))
		return false;
	if (sel == 0) {
		struct omcid_persona_id *ids;
		u32 n;
		if (!field(e, "match", &v) || !jv_is(v, '[') || !(n = jv_count(v)) || n > 32u)
			return fail(c, "select identity needs a match list (1-32 identities)");
		if (!(ids = lalloc(c->L, n * (u32)sizeof *ids)))
			return fail(c, "out of memory");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			static const char *const ok[] = { "vendor_id", "equipment_id_prefix", NULL };
			struct jv y;
			if (!keys_ok(c, x, ok, "match"))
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
	} else if (field(e, "match", &v))
		return fail(c, "a device not chosen by its identity has no match");
	if (field(e, "accept", &v)) {
		if (!word_of(c, v, ACC, "accept", &w))
			return false;
		p->accept = (u8)w;
	}
	if (!fstr(c, e, "mib", 48, false, &mib))
		return false;
	if (mib && !read_template(c, mib, p))
		return false;
	if (!fstr(c, e, "ont_version", 14, false, &p->ont_version))
		return false;
	if (field(e, "omcc", &v)) {
		if (!vint(c, v, 0, 255, "omcc", &i64))
			return false;
		p->omcc = (int)i64;
	}
	if (field(e, "tm_option", &v)) {
		if (!vint(c, v, 0, 2, "tm_option", &i64))
			return false;
		p->tm = (int)i64;
	}
	if (field(e, "router_point", &v)) {
		if (!vint(c, v, 11, 329, "router_point", &i64) || (i64 != 11 && i64 != 329))
			return fail(c, "router_point 11 or 329");
		p->router_cls = (u16)i64;
	}
	if (!p->mib && (p->omcc >= 0 || p->tm >= 0 || p->router_cls || p->ont_version || field(e, "sink_classes", &v) ||
			field(e, "me_types", &v) || field(e, "quirks", &v)))
		return fail(c, "omcc / tm_option / router_point / ont_version / sink_classes / me_types / quirks shape a "
			    "template device (mib)");
	if (field(e, "sink_classes", &v)) {
		if (!vids(c, v, "sink_classes", false, &p->sink, &p->nsink))
			return false;
		for (u32 k = 0; k < p->nsink; k++)
			if (!omcid_model_find(p->sink[k]))
				return fail(c, "sink class %u is not one of omcid's model classes", (unsigned)p->sink[k]);
	}
	if (field(e, "me_types", &v) && !vids(c, v, "me_types", false, &p->me_types, &p->nme_types))
		return false;
	if (field(e, "quirks", &v)) {
		if (!jv_is(v, '['))
			return fail(c, "quirks must be a list");
		(void)jit_start(v, &it);
		while (jit_next(&it, NULL, &x)) {
			if (!word_of(c, x, QUIRK_WORDS, "quirk", &w))
				return false;
			p->quirks |= QUIRK_BITS[w];
		}
	}
	return facts_of(c, e, p);
}

/* ---------------------------------------------------------------------------- a stack */
static const char *const STK_KEYS[] = { "name", "label", "maker", "stack", "prefixes", "evidence", "answers", "omcc",
					"known_classes", "success_classes", "refusals", "classes", NULL };

static bool stack_of(struct pctx *c, const struct ent *e, struct omcid_persona *p)
{
	struct jv v, x;
	struct jit it;
	const char **pre;
	u32 n, w;
	p->kind = OMCID_PK_STACK;
	p->omcc = -1;
	p->tm = -1;
	p->accept = OMCID_PA_DEFAULT;
	p->evidence = OMCID_PEV_PROVISIONAL;   /* a stack fact that names no evidence applies only through an overlay */
	if (!keys_ok(c, e->ship, STK_KEYS, "the entry") || !keys_ok(c, e->over, STK_KEYS, "the overlay's entry"))
		return false;
	if (!fstr(c, e, "label", 80, true, &p->label) || !fstr(c, e, "maker", 80, true, &p->maker) ||
	    !fstr(c, e, "stack", 120, true, &p->stack))
		return false;
	if (field(e, "evidence", &v)) {
		if (!word_of(c, v, EV_WORDS, "evidence", &w))
			return false;
		p->evidence = (u8)w;
	}
	if (!field(e, "prefixes", &v) || !jv_is(v, '[') || !(n = jv_count(v)) || n > 8u ||
	    !(pre = lalloc(c->L, n * (u32)sizeof *pre)))
		return fail(c, "prefixes: 1-8 serial maker codes");
	(void)jit_start(v, &it);
	while (jit_next(&it, NULL, &x)) {
		if (!vstr(c, x, 4, "prefix", &pre[p->nprefixes]) || strlen(pre[p->nprefixes]) != 4)
			return fail(c, "prefixes: 4 characters each");
		p->nprefixes++;
	}
	p->prefixes = pre;
	return facts_of(c, e, p);
}

/* ---------------------------------------------------------------------------- the whole document */
/* the entries of one kind: every shipped one (with the overlay's delta of the same name), then the overlay's new ones */
static bool entries(struct pctx *c, struct jv ship_list, struct jv over_list, bool dev, struct omcid_persona *out, u32 cap,
		    u32 *n)
{
	struct jit it, it2;
	struct jv x, y, nm;
	char name[32], n2[32];
	const char *kind = dev ? "device" : "stack";
	*n = 0;
	for (int side = 0; side < 2; side++) {
		struct jv list = side ? over_list : ship_list;
		if (!list.n)
			continue;
		if (!jv_is(list, '['))
			return fail(c, "%ss must be a list", kind);
		(void)jit_start(list, &it);
		while (jit_next(&it, NULL, &x)) {
			struct ent e = { { NULL, 0 }, { NULL, 0 } };
			bool dup = false;
			if (!jv_is(x, '{') || !member(x, "name", &nm) || !jv_str(nm, name, sizeof name) || !name_ok(name))
				return fail(c, "a %s without a name (a-z, 0-9, _; at most 24)", kind);
			if (side == 0) {
				e.ship = x;
				if (over_list.n && jit_start(over_list, &it2))
					while (jit_next(&it2, NULL, &y))
						if (member(y, "name", &nm) && jv_str(nm, n2, sizeof n2) && str_eq(n2, name))
							e.over = y;
			} else {
				/* an overlay entry the library has was merged above; a new one stands alone */
				if (ship_list.n && jit_start(ship_list, &it2))
					while (jit_next(&it2, NULL, &y))
						if (member(y, "name", &nm) && jv_str(nm, n2, sizeof n2) && str_eq(n2, name))
							dup = true;
				if (dup)
					continue;
				e.ship = x;
			}
			for (u32 k = 0; k < *n; k++)
				if (str_eq(out[k].name, name))
					return fail(c, "two %ss named %s", kind, name);
			if (*n >= cap)
				return fail(c, "more than %u %ss", (unsigned)cap, kind);
			memset(&out[*n], 0, sizeof out[*n]);
			snprintf(c->where, sizeof c->where, "%s %s", kind, name);
			if (!(out[*n].name = lstrn(c, name, (u32)strlen(name))))
				return fail(c, "out of memory");
			if (!(dev ? device_of(c, &e, &out[*n]) : stack_of(c, &e, &out[*n])))
				return false;
			c->where[0] = 0;
			(*n)++;
		}
	}
	return true;
}

/* the identities two devices match must not overlap (the choice would depend on the order) — gen_persona.py's rule */
static bool cross_checks(struct pctx *c, struct omcid_persona *p, u32 ndev, u32 n)
{
	/* W1153: gpon.onu.persona's two words are never a device's name (the option would mean two things) */
	for (u32 i = 0; i < ndev; i++)
		if (str_eq(p[i].name, "auto") || str_eq(p[i].name, "generic"))
			return fail(c, "a device named %s: the name is reserved (gpon.onu.persona %s)", p[i].name, p[i].name);
	for (u32 i = 0; i < ndev; i++) {
		for (u32 j = i + 1; j < ndev; j++)
			for (u32 a = 0; a < p[i].nids; a++)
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

#define LIB_DEV_MAX 64u
#define LIB_STK_MAX 64u

/* one attempt: shipped + overlay (NULL = none) -> L->pub filled, or c->err */
static bool parse_into(struct pctx *c, const char *shipped, u32 slen, const char *overlay, u32 olen)
{
	static const char *const TOP[] = { "format", "devices", "stacks", NULL };
	static const char *const OTOP[] = { "format", "overlay", "devices", "stacks", "use", "apply", NULL };
	struct omcid_library *lib = &c->L->pub;
	struct jv sd, od = { NULL, 0 }, sdev = { NULL, 0 }, sstk = { NULL, 0 }, odev = { NULL, 0 }, ostk = { NULL, 0 }, v;
	struct omcid_persona *p;
	u32 nd = 0, ns = 0;
	s64 fmt;
	bool ov;
	if (!jv_strict(shipped, slen, 32, true, &sd) || !jv_is(sd, '{'))
		return fail(c, "the library is not one JSON object");
	if (!keys_ok(c, sd, TOP, "the library"))
		return false;
	if (!member(sd, "format", &v) || !jv_s64(v, &fmt) || fmt != 2)
		return fail(c, "the library is not format 2");
	(void)member(sd, "devices", &sdev);
	(void)member(sd, "stacks", &sstk);
	c->apply.n = 0;
	if (overlay) {
		snprintf(c->where, sizeof c->where, "overlay");
		if (!jv_strict(overlay, olen, 32, true, &od) || !jv_is(od, '{'))
			return fail(c, "not one JSON object");
		if (!keys_ok(c, od, OTOP, "the overlay"))
			return false;
		if (!member(od, "format", &v) || !jv_s64(v, &fmt) || fmt != 2)
			return fail(c, "not format 2");
		if (!member(od, "overlay", &v) || !jv_bool(v, &ov) || !ov)
			return fail(c, "\"overlay\": true is missing (a full library is not an overlay)");
		(void)member(od, "devices", &odev);
		(void)member(od, "stacks", &ostk);
		if (member(od, "apply", &v)) {
			if (!jv_is(v, '['))
				return fail(c, "apply must be a list of persona names");
			c->apply = v;
		}
		c->where[0] = 0;
	}
	{
		/* (room for every entry both files name: the shipped ones and the overlay's — a delta of a shipped one included) */
		u32 want = jv_count(sdev) + jv_count(odev) + jv_count(sstk) + jv_count(ostk);
		if (want > LIB_DEV_MAX + LIB_STK_MAX)
			return fail(c, "more than %u devices and stacks", (unsigned)(LIB_DEV_MAX + LIB_STK_MAX));
		if (!(p = lalloc(c->L, (want ? want : 1u) * (u32)sizeof *p)))
			return fail(c, "out of memory");
	}
	if (!entries(c, sdev, odev, true, p, jv_count(sdev) + jv_count(odev), &nd) ||
	    !entries(c, sstk, ostk, false, p + nd, jv_count(sstk) + jv_count(ostk), &ns))
		return false;
	if (!cross_checks(c, p, nd, nd + ns))
		return false;
	lib->p = p;
	lib->ndev = nd;
	lib->n = nd + ns;
	if (overlay) {
		struct jit it;
		struct jv x;
		char t[32];
		snprintf(c->where, sizeof c->where, "overlay");
		if (c->apply.n && jit_start(c->apply, &it))
			while (jit_next(&it, NULL, &x)) {
				bool found = false;
				if (!jv_str(x, t, sizeof t))
					return fail(c, "apply: names only");
				for (u32 i = 0; i < lib->n; i++)
					found |= str_eq(p[i].name, t);
				if (!found)
					return fail(c, "apply names %s, which the library does not have", t);
			}
		if (member(od, "use", &v)) {
			static const char *const UOK[] = { "device", "stack", NULL };
			const char *const which[2] = { "device", "stack" };
			if (!keys_ok(c, v, UOK, "use"))
				return false;
			for (int k = 0; k < 2; k++) {
				struct jv u;
				const char **dst = k ? &lib->use_stack : &lib->use_device;
				bool found = false;
				if (!member(v, which[k], &u))
					continue;
				if (jv_is_null(u)) {
					*dst = "";
					continue;
				}
				if (!jv_str(u, t, sizeof t))
					return fail(c, "use.%s: a name or null", which[k]);
				for (u32 i = k ? nd : 0; i < (k ? lib->n : nd); i++)
					if (str_eq(p[i].name, t)) {
						*dst = p[i].name;
						found = true;
					}
				if (!found)
					return fail(c, "use.%s names %s, which the library has no %s of", which[k], t, which[k]);
			}
		}
		c->where[0] = 0;
	}
	lib->loaded = true;
	return true;
}

static struct lib_full *attempt(const char *shipped, u32 slen, const char *overlay, u32 olen, const char *tmpl_dir,
				omcid_lib_read_fn rd, void *user, char *err, u32 ecap)
{
	struct pctx c;
	struct lib_full *L = calloc(1, sizeof *L);
	memset(&c, 0, sizeof c);
	if (!L) {
		snprintf(err, ecap, "out of memory");
		return NULL;
	}
	c.L = L;
	c.tmpl_dir = tmpl_dir;
	c.rd = rd;
	c.user = user;
	if (!shipped || !slen) {
		snprintf(err, ecap, "no library file");
		lib_free(L);
		return NULL;
	}
	if (parse_into(&c, shipped, slen, overlay, olen))
		return L;
	snprintf(err, ecap, "%s", c.err[0] ? c.err : "the library does not load");
	lib_free(L);
	return NULL;
}

static void hex16(const u8 *k, char *out)
{
	static const char h[] = "0123456789abcdef";
	for (u32 i = 0; i < 8; i++) {
		out[2 * i] = h[k[i] >> 4];
		out[2 * i + 1] = h[k[i] & 15];
	}
	out[16] = 0;
}

const struct omcid_library *omcid_library_parse(const char *shipped, u32 slen, const char *overlay, u32 olen,
						const char *tmpl_dir, omcid_lib_read_fn rd, void *user)
{
	char e1[192] = "", e2[192] = "";
	struct lib_full *L = NULL;
	if (overlay && olen)
		L = attempt(shipped, slen, overlay, olen, tmpl_dir, rd, user, e1, sizeof e1);
	if (!L) {
		L = attempt(shipped, slen, NULL, 0, tmpl_dir, rd, user, e2, sizeof e2);
		if (!L && !(L = calloc(1, sizeof *L)))
			return NULL;
		if (e2[0])
			snprintf(L->pub.error, sizeof L->pub.error, "%s", e2);
		if (overlay && olen)
			snprintf(L->pub.ov_error, sizeof L->pub.ov_error, "%s", e1[0] ? e1 : "not applied: the library did not load");
	} else
		L->pub.ov_applied = true;
	L->pub.ov_present = overlay && olen;
	if (L->pub.ov_present) {
		struct sha256 h;
		u8 d[SHA256_LEN];
		char *t = lalloc(L, olen + 1u);
		sha256_init(&h);
		sha256_update(&h, overlay, olen);
		sha256_final(&h, d);
		hex16(d, L->pub.ov_sha);
		if (t) {
			memcpy(t, overlay, olen);
			t[olen] = 0;
			L->pub.ov_text = t;
			L->pub.ov_len = olen;
		}
	}
	return &L->pub;
}

/* ------------------------------------------------------------------------------------------------ the cache */
static const struct omcid_library *g_cache[OMCID_LIB_KEEP];
static u32 g_ncache;
static const struct omcid_library *g_cur;
static struct omcid_library g_empty;   /* before any load: nothing (the default policy) */

const struct omcid_library *omcid_library_current(void) { return g_cur ? g_cur : &g_empty; }
void omcid_library_use(const struct omcid_library *lib) { g_cur = lib; }

const struct omcid_library *omcid_library_refresh(const char *shipped_path, const char *tmpl_dir, const char *overlay_path,
						  omcid_lib_read_fn rd, void *user)
{
	static char sbuf[OMCID_LIB_TEXT_MAX], obuf[OMCID_LIB_OV_MAX];
	long sn = rd ? rd(user, shipped_path, sbuf, sizeof sbuf) : -ENOENT;
	long on = rd && overlay_path ? rd(user, overlay_path, obuf, sizeof obuf) : -ENOENT;
	struct sha256 h;
	u8 key[SHA256_LEN];
	const struct omcid_library *lib;
	struct lib_full *L;
	sha256_init(&h);
	sha256_update(&h, "S", 1);
	if (sn > 0)
		sha256_update(&h, sbuf, (size_t)sn);
	sha256_update(&h, "O", 1);
	if (on > 0)
		sha256_update(&h, obuf, (size_t)on);
	else if (on != -ENOENT)
		sha256_update(&h, "E", 1);   /* (an unreadable overlay is not an absent one) */
	sha256_final(&h, key);
	for (u32 i = 0; i < g_ncache; i++)
		if (!memcmp(g_cache[i]->key, key, sizeof key))
			return g_cur = g_cache[i];
	if (g_ncache >= OMCID_LIB_KEEP)
		return omcid_library_current();   /* the bound: the current one stays (its overlay text says what it holds) */
	if (sn <= 0) {
		if (!(L = calloc(1, sizeof *L)))
			return omcid_library_current();
		snprintf(L->pub.error, sizeof L->pub.error, "%s: %s", shipped_path, sn == -ENOENT ? "absent" : sn == -EFBIG ?
			 "larger than the loader reads" : sn == 0 ? "empty" : "cannot be read");
		lib = &L->pub;
	} else
		lib = omcid_library_parse(sbuf, (u32)sn, on > 0 ? obuf : NULL, on > 0 ? (u32)on : 0u, tmpl_dir, rd, user);
	if (!lib)
		return omcid_library_current();
	if (on < 0 && on != -ENOENT) {
		L = (struct lib_full *)(void *)lib;
		L->pub.ov_present = true;
		snprintf(L->pub.ov_error, sizeof L->pub.ov_error, "%s: %s", overlay_path, on == -EFBIG ?
			 "larger than 32 KiB" : "cannot be read");
	}
	memcpy(((struct omcid_library *)(void *)lib)->key, key, sizeof key);
	g_cache[g_ncache++] = lib;
	return g_cur = lib;
}

const struct omcid_persona *omcid_library_find(const char *name)
{
	const struct omcid_library *lib = omcid_library_current();
	for (u32 i = 0; name && i < lib->n; i++)
		if (str_eq(name, lib->p[i].name))
			return &lib->p[i];
	return NULL;
}

void omcid_library_free(const struct omcid_library *lib)
{
	if (!lib || lib == g_cur || lib == &g_empty)
		return;
	for (u32 i = 0; i < g_ncache; i++)
		if (g_cache[i] == lib)
			return;   /* (a cached one is never freed: configurations point into it) */
	lib_free((struct lib_full *)(void *)lib);
}
