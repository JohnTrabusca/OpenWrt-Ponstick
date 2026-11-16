/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_profile.h — THE PROFILE IN FORCE: what the OLT sees of the module, resolved (TASKS #734; the build spec
 * port_scoping/a4_specs/W1189_identity_build_spec.md §1.4 the rules R0-R7, §1.5 the document, §1.7 the export, §1.8 this
 * interface). PURE tier.
 *
 * VOCABULARY (one word each): a DEVICE is a stock ONT model (the library's devices[]); a STACK an OMCI software family (its
 * stacks[]); the BASE the device in force; a CHANGE an owner's value over the base; THE PROFILE IN FORCE = base + stack +
 * changes, resolved — one precedence rule per value: the owner's option (when valid) -> the base -> the stack -> the module.
 * The status member stays `persona`; PROFILE_FIELDS (../common/profile_fields.h) lists every field.
 *
 * THE RULES (W1189 §1.4; each is one place in omcid_config.c / omcid_profile.c, named there by its number):
 *   R0  the resolved profile is PART OF struct omcid_cfg (fixed size, copied with it): the owner's rows never enter the library
 *       or its cache key.
 *   R1  the base: gpon.onu.persona = a device's name -> that device; generic -> none; empty / auto -> the device whose match
 *       list names the configured vendor id and equipment id, among the AUTOMATIC devices (evidence model | maker); else none.
 *       A name the library lacks is refused and named; the automatic choice runs.
 *   R2  the stack: gpon.onu.persona_stack -> the base's `stack` -> the stack whose prefixes hold the serial's maker code -> none.
 *   R3  every scalar: the owner's option (when valid) -> the base -> the stack -> the module. The label values too: while an
 *       identity option is empty the base's sample (label_values) is presented. A refused owner's value is named and the next
 *       layer applies. Card identity (cp_hw_ver_sync) mode 1 = every circuit pack's version is the ONU-G version in force (the
 *       owner's text, else the base's sample) unless that text is "CC4.A". A software version applies whenever its decoded
 *       first byte is not 0; image 1 takes image 0's unless it has its own (in each layer).
 *   R4  the shape is ONE group with one source: (a) the owner names gpon.onu.mib_file -> that /etc/mibs template, with the
 *       owner's pon_slot / ip_hosts; (b) else the base's own template (`mib`), no transform; (c) else the module's: the base's
 *       `module_mib`, else the automatic one for uni_type (+ veip_layout), with pon_slot / ip_hosts — each of the four by R3.
 *       A named template replaces the SHAPE only: the base stays in force. The shape-bound facts (sink_classes, router_point)
 *       apply only under (b) — `shape_device`; every other fact of the base under any source; a template device's own classes
 *       register whenever the device is in force.
 *   R5  the answer facts, per kind: the owner's rows -> the base -> the stack -> the default policy. accept by R3. Quirks:
 *       (the base's when it states any or the profile answers by its own rule, else the stack's) + the `+` rows - the `-`
 *       rows. gpon.onu.persona_class rows, absent_classes and known_classes feed omcid_persona_known; persona_attr rows sit in
 *       front of omcid_persona_class_fact; persona_answer rows, then fixed_answers, answer at the dispatcher's first step. A
 *       profile that answers by its own rule (the RESOLVED accept is strict / promiscuous) shuts the stack's facts out.
 *   R6  evidence: a base the owner chose BY NAME applies every fact it carries (the pick is the consent). A base the identity
 *       chose, and every stack, apply the facts of evidence model | maker; a gpon.onu.persona_fact row +SCOPE.FACT applies a
 *       provisional one (the library's held twin, omcid_persona.h), -SCOPE.FACT sets any fact aside.
 *   R7  credentials, delivery and hardware never resolve from a profile.
 *
 * WHERE A FACT COMES FROM. The library keeps an entry's provisional facts apart (struct omcid_persona.held), so a fact of the
 * profile has four possible SOURCES — the base, the base's held twin, the stack, the stack's held twin (OMCID_PSRC_*). The
 * resolver decides, per fact kind (OMCID_PF_*) and source, whether it is IN FORCE (struct omcid_profile.on) and, where it is
 * stated and not in force, why (.why: the document's facts[].why). Every answer rule reads the profile through the
 * accessors of omcid_persona.h (omcid_persona_known, _quirk, _class_fact, …), which read the RUNNING profile
 * (omcid_profile_set); the keys, the document and the export read the same rules over any profile (omcid_prof_*).
 */
#ifndef OMCID_PROFILE_H
#define OMCID_PROFILE_H
#include "omcid.h"
#include "omcid_persona.h"
#include "sysglue/omcid_rb.h"
#include "str/str.h"
#include "../common/omng_prof_rows.h"

struct omcid_cfg;
struct omcid_cfg_io;

#define OMCID_PROFILE_DOC_V  2u     /* persona.v */
#define OMCID_PROFILE_KEY_HEX 16u   /* persona.key / model_key / base.key: the first 16 hex digits of a SHA-256 */

/* who gives a value (persona.presented[].from, shape.from, accept_from, dying_gasp_from) */
enum { OMCID_BY_OWNER = 0, OMCID_BY_DEVICE, OMCID_BY_STACK, OMCID_BY_MODULE };
/* who chose the base (persona.base.by) and the stack (persona.stack.by) */
enum { OMCID_BASE_NONE = 0, OMCID_BASE_IDENTITY, OMCID_BASE_OWNER };
enum { OMCID_STK_NONE = 0, OMCID_STK_SERIAL, OMCID_STK_DEVICE, OMCID_STK_OWNER };
/* the value rows of PROFILE_FIELDS, in its order (persona.presented[]) */
enum { OMCID_PV_VENDOR = 0, OMCID_PV_EQUIP, OMCID_PV_VERSION, OMCID_PV_SW0, OMCID_PV_SW1, OMCID_PV_OMCC, OMCID_PV_TM,
       OMCID_PV_PAD, OMCID_PV_CARD, OMCID_PV_IOP, OMCID_PV__N };
/* a change's state (persona.changes[].state) */
enum { OMCID_CS_APPLIED = 0, OMCID_CS_SAME, OMCID_CS_REFUSED, OMCID_CS_UNUSED };
/* the sources of a fact */
enum { OMCID_PSRC_DEV = 0, OMCID_PSRC_DEV_HELD, OMCID_PSRC_STK, OMCID_PSRC_STK_HELD, OMCID_PSRC__N };
/* why a stated fact is not in force (persona.facts[].why: omcid_profile_why_text) */
enum { OMCID_PW_NONE = 0, OMCID_PW_PROVISIONAL, OMCID_PW_ASIDE, OMCID_PW_SHAPE, OMCID_PW_OWN_RULE, OMCID_PW_OWN_FACT,
       OMCID_PW_NO_SET, OMCID_PW_OWNER_RULE, OMCID_PW__N };
/* why a row of the owner's is not applied (struct omcid_prof_rows.why: omcid_profile_row_why) */
enum { OMCID_RW_NONE = 0, OMCID_RW_GRAMMAR, OMCID_RW_TOO_MANY, OMCID_RW_TWICE, OMCID_RW_NO_CLASS, OMCID_RW_NO_ATTR,
       OMCID_RW_ALREADY, OMCID_RW_NOT_STATED, OMCID_RW_NOT_HELD, OMCID_RW_LATER, OMCID_RW_NO_EFFECT, OMCID_RW__N };

/* one row option of the owner's as judged: item i of the option's list (in its order) has state[i] (OMCID_CS_*) and why[i]
 * (OMCID_RW_*); n = the items judged (at most OMNG_PROW_MAX; more = the rest is refused together: over) */
struct omcid_prof_rows {
	u8   n;
	bool over;
	u8   state[OMNG_PROW_MAX], why[OMNG_PROW_MAX];
};

/* THE RESOLVED PROFILE (R0: inside struct omcid_cfg). Pointers go into the library the configuration was resolved with
 * (struct omcid_cfg.lib: kept alive while a live configuration holds it) */
struct omcid_profile {
	/* R1 / R2 */
	const struct omcid_persona *base;          /* the device in force (NULL = none) */
	const struct omcid_persona *stack;         /* the stack in force (NULL = none) */
	const struct omcid_persona *matched;       /* the device the configured identity names (shown whoever chose) */
	const struct omcid_persona_id *matched_id; /* ... and the identity of its match list it matched */
	u8   base_by, stack_by;                    /* OMCID_BASE_* / OMCID_STK_* */
	bool generic;                              /* gpon.onu.persona is generic: no device */
	bool base_bad, stack_bad;                  /* the option names no device / no stack of the library (refused, named) */
	s8   idmatch;                              /* the base's match list names the configured identity: 1, 0; -1 = no base, or
						    * one that names no identity */
	/* R4 */
	u8   shape_from;                           /* OMCID_BY_OWNER (a named template, -p) | _DEVICE | _MODULE */
	bool shape_device;                         /* the base's own template is the shape: its sinks and router point apply */
	/* R3: who gives each presented value */
	u8   from[OMCID_PV__N];                    /* OMCID_BY_* */
	bool label_bad[OMCID_PV_SW1 + 1];          /* the owner's text of a label option was refused (it does not fit / decodes
						    * to nothing): the next layer applies */
	/* R5 */
	u8   accept, accept_from;                  /* OMCID_PA_* / OMCID_BY_* */
	bool dying_gasp;
	u8   dying_gasp_from;
	u32  quirks;                               /* OMCID_PQ_*: the quirks in force */
	u8   quirks_src;                           /* the source whose quirks apply (OMCID_PSRC_*), OMCID_PSRC__N = none */
	u8   on[OMCID_PF__N];                      /* bit OMCID_PSRC_*: that source states the fact and it is in force */
	u8   why[OMCID_PSRC__N][OMCID_PF__N];      /* OMCID_PW_*: a stated fact that is not in force */
	bool omcc_off[2];                          /* a -device.omcc / -stack.omcc row: that layer's OMCC version is set aside */
	bool omcc_held;                            /* a +stack.omcc row: the stack's provisional OMCC version applies */
	/* the owner's rows in force (the parsed ones, in their order) and how each item of the five options was judged */
	struct omng_prow answer[OMNG_PROW_MAX], attr[OMNG_PROW_MAX], cls[OMNG_PROW_MAX];
	u8   nanswer, nattr, ncls;
	struct omcid_prof_rows rows[5];            /* by enum omng_prow_kind */
	/* the keys (computed once, at the resolve). rereg_key / answer_key are the reload plan's (omcid_reload.c): the part of
	 * the profile the OLT must re-read to see that no other comparison of the plan covers (the base's own template, the
	 * answer rule, the answer facts but the fixed answers), and the fixed answers — which apply at once */
	char key[OMCID_PROFILE_KEY_HEX + 1], model_key[OMCID_PROFILE_KEY_HEX + 1], base_key[OMCID_PROFILE_KEY_HEX + 1];
	char rereg_key[OMCID_PROFILE_KEY_HEX + 1], answer_key[OMCID_PROFILE_KEY_HEX + 1];
};

/* the resolver (R1-R6): c's profile from its inputs — called by omcid_cfg_resolve in two steps, since the shape and the
 * identity (omcid_config.c) sit between them:
 *   omcid_profile_resolve   R1, R2, the owner's rows, R5, R6 (the base, the stack, accept, the Dying Gasp rule, the facts in
 *                           force). It reads c's option texts (the resolve has read them) and c->lib
 *   omcid_profile_finish    once c's shape and identity are resolved: the shape-bound facts (R4) and the three keys */
void omcid_profile_resolve(struct omcid_cfg *c, const struct omcid_cfg_io *io);
void omcid_profile_finish(struct omcid_cfg *c);
/* the owner's changes of the answer facts, as the options hold them (NULL / "" = the option is not set): gpon.onu.
 * persona_accept, persona_dying_gasp and the five row options (by enum omng_prow_kind) */
struct omcid_prof_opts {
	const char *accept, *dying_gasp;
	const char *rows[5];
};
/* the profile a device d and a stack s give (R5 / R6; the resolver's own core, and the tests'): by_name = d was chosen by
 * name (R6: its held facts apply too); own = the owner's changes over them (NULL = none); the shape is d's own when it has a
 * template. The keys are not computed (they cover the configuration's values: omcid_profile_finish) */
void omcid_profile_of(struct omcid_profile *p, const struct omcid_persona *d, const struct omcid_persona *s, bool by_name,
		      const struct omcid_prof_opts *own);
/* the running one — every omcid_persona_* accessor reads it. A copy is kept: p may go (NULL = none: the module's own
 * answers). A change of the base (by name) clears the record of what was answered without being carried out */
void omcid_profile_set(const struct omcid_profile *p);
const struct omcid_profile *omcid_profile_get(void);

/* ---- the rules over ANY profile (the accessors of omcid_persona.h read the running one through these) ---- */
const struct omcid_persona *omcid_prof_src(const struct omcid_profile *p, u32 src);    /* the persona of OMCID_PSRC_* (NULL = none) */
static inline bool omcid_prof_on(const struct omcid_profile *p, u8 kind, u32 src) { return p && (p->on[kind] >> src & 1u); }
bool omcid_prof_own_rule(const struct omcid_profile *p);                               /* the resolved accept is strict / promiscuous */
bool omcid_prof_known(const struct omcid_profile *p, u16 cls);
const struct omcid_refusal_row *omcid_prof_refusal(const struct omcid_profile *p, u16 cls, u8 action);
/* the fixed answer of this request (the owner's rows first, then the base's, then the stack's; in each the most specific
 * matching row: the instance's own before the class-wide one, a row naming the request's attribute mask before one naming none
 * — W1208; mask = the request's, 0 = it carries none): true + *result; *row (may be NULL) = the owner's row that answered,
 * NULL = a library fact */
bool omcid_prof_fixed(const struct omcid_profile *p, u16 cls, u8 action, u16 inst, u16 mask, u8 *result,
		      const struct omng_prow **row);
/* the library's fact about class cls (the first source in force that has one), else NULL */
const struct omcid_lib_class *omcid_prof_lib_class(const struct omcid_profile *p, u16 cls);
/* ... with the owner's persona_attr rows of that class laid over it: the library's own entry when no row names the class;
 * else *tmp (the caller's), filled; NULL = no fact and no row */
const struct omcid_lib_class *omcid_prof_class_fact(const struct omcid_profile *p, u16 cls, struct omcid_lib_class *tmp);
const struct omcid_ext_len *omcid_prof_ext_len(const struct omcid_profile *p, u32 *n);   /* the table in force (NULL = G.988's) */
const char *omcid_profile_why_text(u8 why);          /* OMCID_PW_* in the document's words (NULL = in force) */
const char *omcid_profile_row_why(u8 why);           /* OMCID_RW_* in plain words (NULL = none; _GRAMMAR: the parser's own) */
/* the OMCI action of an answer row's action index (OMNG_PACT_*) */
u8 omcid_profile_pact(u8 pact);

/* the `persona` member of the status document, version 2 (STATUS_SCHEMA.md §24). o = the options in force after the parse
 * (omcid.h): what the module itself RUNS — the OMCC version (-o), the IOP mask (-i), the template (-p) — which a command line
 * can set without the configuration knowing. brief = the FILE's second try (omcid_main.c doc_write: the document with every
 * row of the owner's listed did not fit its 16 KiB): changes[] lists the scalar options alone, changes_more says how many
 * row items it leaves out (changes_n still counts every applied one; `ubus call omcid status` is never brief) */
void omcid_profile_render(const struct omcid_rb_ops *rb, const struct omcid_cfg *c, const struct omcid_opts *o, bool brief);
/* the export of c's profile (W1189 §1.7): {"device": {…}, "based_on": {…}, "changes": […], "stack_rows": […]} as JSON text into
 * out — `device` a DEVICE entry of the library's schema with every owner's change FOLDED in (omcid_library.h: a local
 * profile's loader takes it), its own template inline as mib_text; 0, or -1 and why (plain words: nothing usable was
 * written). A text that is not UTF-8 cannot travel as JSON: refused */
int  omcid_profile_export(const struct omcid_cfg *c, strbuf *out, char *why, size_t cap);
/* ... its four members through the reply builder, into the caller's open table (the ubus method `profile_export`) */
int  omcid_profile_export_rb(const struct omcid_rb_ops *rb, const struct omcid_cfg *c, char *why, size_t cap);
/* W1230 (the profile builder's "From this line", W1225 §3.8): THE SUGGESTED ANSWERS — every request of the OLT the module REFUSED
 * or KEPT without effect since its start (omcid_asked.h: the ledger) that profile p does not answer by a fixed answer (an owner's
 * row, or the stock ONT's in force), offered as ONE ready row of gpon.onu.persona_answer (CLASS.ACTION[.INSTANCE][/MASK]=RESULT,
 * written and read back by THE row grammar, omng_prof_rows.h). Its RESULT, first that applies:
 *   the evidence of p's sources (the base, its held provisional twin, the stack, its held twin — IN FORCE OR NOT): a fixed answer
 *     the library states for the request (its own instance / mask scope kept), else a refusal row with a result of its own;
 *     evidence + source + not_in_force (why that fact is not applied: the document's facts[].why words) name it. A fact IN FORCE
 *     offers nothing: the module answers as the stock ONT already (a refusal it documents: the stock ONT refuses too);
 *   no evidence: a refused request -> 0 (done); a kept one -> the result the module's own path gave before the default policy kept
 *     it (omcid_asked_row.own), none -> not offered. evidence / source / not_in_force are null: nothing in the library says so.
 * The instance is the ledger's when the OLT asked for one instance only, else every instance. Members: suggest[] {row, class,
 * name, action, inst, result, answer, why, n, retried, reset, evidence, source, not_in_force} — the OLT's reaction first (a MIB
 * reset after it, then a repeat, then how often), at most OMCID_SUGGEST_MAX — and suggest_more (the rest). Two rows of one text
 * are offered once. Nothing is written or applied: the owner adds the row (the page's block, an agent's `try uci:…+=ROW`) */
#define OMCID_SUGGEST_MAX 32u
/* W1230: the answer of the ubus method `profile_resolve` (the profile builder's "What the OLT will see", W1225 §3.6) into the
 * caller's open table — now = the configuration omcid applied (+ its parsed options), dc = the draft's resolve
 * (omcid_config.h omcid_cfg_resolve_draft) + its options, d = the draft:
 *   ok        true
 *   same      the draft resolves to the profile in force (persona.key equal: the OLT sees no difference)
 *   checks[]  {uci, ok, why} per option of d — THE validator (gpon_keys.c gk_check): what a Save & Apply or the journal refuses
 *   plan      {reregister[], live[], refused[{key, why}]} — omcid_reload.h omcid_rl_plan(now, dc): what a Save & Apply of the draft
 *             would do, by effect (re-register for these options, apply those at once, refuse those)
 *   persona   the version-2 document of dc (omcid_profile_render: every value, the changes' states and reasons)
 *   suggest[], suggest_more   omcid_profile_suggest_render over dc's profile */
struct omng_draft;
void omcid_profile_draft_render(const struct omcid_rb_ops *rb, const struct omcid_cfg *now, const struct omcid_opts *now_o,
				const struct omcid_cfg *dc, const struct omcid_opts *dc_o, const struct omng_draft *d);
void omcid_profile_suggest_render(const struct omcid_rb_ops *rb, const struct omcid_profile *p);
/* /var/run/omci-ng/library.json (STATUS_SCHEMA.md): the library as the picker reads it — every device and stack, the row
 * grammar's words — as the document's members (no envelope), through the reply builder */
struct omcid_library;
void omcid_profile_library_render(const struct omcid_rb_ops *rb, const struct omcid_library *lib);

#endif
