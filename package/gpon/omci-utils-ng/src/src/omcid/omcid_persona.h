/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_persona.h — OUR omcid's PERSONAS (TASKS #672 requirement (1), #687; W1064; TASKS #694 / #695, W1091). PURE tier.
 *
 * WHY (user, 2026-11-03): "we want to pass as the oem equipment and the only way is lying so we should. From the OLT point
 * of view there should be no distinction we are not the oem Ont." To the OLT the module is the STOCK ONT the cloned serial's
 * maker names — results, masks, values, MIB shape, accept-and-store where the OEM's stack accepts — taken from its recording
 * or its firmware; the default policy (fake it) where no OEM evidence exists; stock2 last. The OWNER (omcid.json `persona`,
 * LuCI, the logger, the agent API) always sees what the module really does.
 *
 * ONE MECHANISM, PERSONAS AS DATA READ AT RUN TIME (W1091): /usr/share/omci-ng/personas.json (src/presets/personas.json,
 * format 2) + one MIB template per template device (persona/<file>) + the owner's / an agent's overlay
 * (/etc/omci-ng/persona_overlay.json), read by ONE loader at every configuration load (omcid_library.h: the schema, the
 * overlay's delta rules, the fallbacks). Adding a persona is a JSON entry (and a template for a template device); only an
 * answer rule no persona had before needs code: one quirk bit implemented at its site here or in the handler.
 *
 * THE RULE (W1079, the user 2026-11-03, final): "if the OLT asks for a ME, we should always assume the OEM ONT has it and we
 * should fake, unless of course we have data (logs, firmware) that tell us the OEM ONT does not have it and replies in some
 * other way." So THE DEFAULT POLICY below answers every identity, and overrides need EVIDENCE — each fact carries its own:
 * `model` (a recording or the firmware of that model), `maker` (every decoded image of the maker agrees: the orchestrator's
 * maker consensus, W1091 brief) or `provisional` (one image, a tester patch: loaded and shown, applied only when an overlay's
 * `apply` names the persona — Q12's guards are P5's). TWO KINDS of persona, resolved per fact (the device's first):
 *   a DEVICE           a stock ONT MODEL, chosen by the CONFIGURED identity (one of its `ids`: gpon.onu.vendor_id equal,
 *                      gpon.onu.equipment_id starting with the prefix, both decoded and trimmed as config_onu reads them,
 *                      omng_ident.h), or only by the owner's gpon.onu.persona / an overlay's `use` (select use: `ma5671a_own`, STRICT — W1081: Huawei's
 *                      MA5671A firmware; TASKS #707, the user 2026-11-05: the stick's own serial no longer selects it — an
 *                      HWTC serial is a Huawei ONT, the huawei stack, unless an ISP is shown to issue the MA5671A itself).
 *                      A TEMPLATE device (mib: the FGW6) brings the OEM's MIB template and its shape (an explicit MIB
 *                      template — U-Boot mib_file, gpon.onu.mib_file — sets it aside: persona_why); a device with `accept` strict / promiscuous replaces the default policy,
 *                      one with `accept` default (the G-010G-R, the F601) refines it with its facts.
 *   a STACK            a maker's OMCI stack, chosen by the 4-letter maker code of the serial in use (the user's rule: the
 *                      stock ONT is the one the serial names — the stick's own HWTC serial included, TASKS #707): it refines
 *                      the default policy with its facts of evidence `maker` (Huawei: 28 images agree), presents its `omcc`
 *                      where the device does not (Huawei: 0x85, W1086) and shows the rest (omcid.json persona.serial / .stack).
 * THE ANSWER FACTS (omcid_accept.c applies them): `known_classes` (the OEM's class set: outside it omcid's own answer stands —
 * 4 for a class omcid lacks too — nothing is faked or stored), `success_classes` (answered done though outside it: FiberHome's
 * five), `refusals` (class + actions keep omcid's answer, or get the OEM's own `result`: Huawei's 2 for a message type the
 * class has no handler for), `classes` (the OEM's layout of a class omcid does not model and its `defaults`: what a FAKED Get
 * answers — never "success, mask 0", which a Huawei OLT re-sends and resets on, W942). An OLT's maker never chooses anything:
 * the refusal rows W1079 keyed on the OLT-G vendor are the stock ONT's now (ME 441: the G-010G-R's firmware has none, and no
 * Huawei stack has it; ME 247's Test: the ZTE F601's). The serial is a credential: only its 4-letter vendor code is kept
 * (omcid_config.c).
 *
 * WHAT A PERSONA SETS (each where omcid already decides it):
 *   mib        the MIB template (the loader reads its file into memory; the -p word is "persona:<name>", omcid_main.c tmpl_load); uni_type /
 *              veip_layout / pon_slot / ip_hosts are not applied (the persona's layout is the OEM's) — named in the status;
 *   omcc       ONU2-G attribute 2 PRESENTED when gpon.onu.omcc_version is absent or refused (omcid_ident.omcc): a template
 *              device's, else the stack's (a fact {v, evidence}); omcid itself runs -o's version (160): it selects internal
 *              tables the OEM's stack does not share (the ME 84 operations, omcid_me_equip.c);
 *   tm         ONU-G attribute 4 PRESENTED when gpon.onu.tm_option is absent (omcid_ident.tm: the MIB keeps the template's);
 *   router     the class of the module's own point P0 (omcid_place.c) when the MIB holds both a PPTP and a VEIP — the
 *              router point when the OLT's plan names none of the module's points, and its tie-break (TASKS #696);
 *   dying_gasp (TASKS #688, W1092) a reboot of ours (omng_reboot.c, reading omcid.json persona.dying_gasp) is announced to
 *              the OLT with a PLOAM Dying_Gasp first, as the OEM's stack announces a clean stop (omng_line.h: the message,
 *              the O5 gate, the evidence). Absent = true; false for `ma5671a_own` (7.5.1 sends none). No persona: true. A
 *              re-registration (omcid's reload, the start after a restart or a crash) never sends one, whatever this says
 *              (W1107, omng_line.h: the data). OMCID-FIX(dying gasp);
 *   accept     OMCID_PA_PROMISC: omcid_persona_answer (the dispatcher) answers a failing Create / Delete / Set / Get / Set
 *              table with success, every other content byte 0, a write counted in the MIB data sync — and records it
 *              (nothing stored: the FGW6's stack does not store a class outside its table); OMCID_PA_STRICT = omcid's own
 *              answers (stock2's: a request the module cannot carry out is refused with the class's own code, nothing
 *              stored); OMCID_PA_DEFAULT (W1091: a device with no rule of its own, every stack) = the default policy below,
 *              refined by the persona's answer facts. A strict / promiscuous device replaces the default policy;
 *   sink       classes whose handler group is replaced by the model's store-only stand-in (omcid_persona_class);
 *   classes    a TEMPLATE device: the OEM's classes omcid lacks, store-only (their Get presents `gets`); any other persona:
 *              layouts and defaults for a faked Get (omcid_persona_layout);
 *   me_types   ME 287 attribute 1;
 *   quirks     OMCID_PQ_* below.
 *
 * THE DEFAULT POLICY (TASKS #689 "Added", W1066; W1079; omcid_accept.c) — every OLT session no strict / promiscuous device
 * answers, refined by the facts of the device (accept default) and of the stack in force (W1091, THE ANSWER FACTS above).
 * OMCID-FIX(default accept). OLT frames only (the CLI / API / overlay keep omcid's own answers):
 *   1. a CONFIGURATION request — Create, Delete, Set, Set table — is answered success. The class's handler runs first, as it
 *      always did: what it carries out is carried out. What it refuses is STORED (omcid_accept.c: an unknown class, a Create
 *      the class refused, an instance the module lacks, a value the class refused on an ME it has) — never in the MIB, never
 *      driven, so a refused value cannot reach the GPE — and counted in the MIB data sync as a write carried out. A Delete of
 *      what is not there is answered done (the state the OLT asked for holds).
 *   2. a READ (Get, Get next, Get current data) of an entity the OLT CREATED or SET reads back what is stored (never "Set 0 /
 *      Get 5"); an OLT Get of an ME the module has reads the values it held for it.
 *   3. a PROBE — a Get, Get next, Get current data or Test of a class or instance nobody created or set — answers as an
 *      existing ME would (W1079): a Get / Get current data with the stock ONT's values where its layout is known (the model's
 *      layout, else the persona library's — W1091 — filled with the stock ONT's defaults where the library has them, zeros
 *      elsewhere), else success with no attribute; a Get next as an empty table does; a Test with success (no Test result
 *      follows: an open question). Nothing is stored; the request is recorded. A refusal row keeps omcid's answer (or gives the
 *      OEM's own result), and so does a class outside the stock ONT's class set.
 *   EXCEPTIONS (each keeps omcid's own answer): ME 2 (the MIB itself) · ME 7 (the software images: TASKS #485's capture and
 *   pretence) · ME 256 / 257 (the identity the module presents follows the configured identity) · a Set naming an attribute
 *   the class defines read-only, does not define, or does not support at the session's OMCC version (G.988's 9: not
 *   configuration — the module's own report) · result 7 (instance exists) · result 6 (device busy: the OLT retries) · the
 *   Delete of an ME the module has and could not delete (it still runs) · a full store (ACC_N entries) · a refusal row · a
 *   RESOURCE REFUSAL (below).
 *   The owner reads every request answered as done or as present and not carried out — probes too: omcid.json `persona`
 *   (accept "default", accepted[]).
 *
 * THE RESOURCE REFUSAL (W1079, user 2026-11-03 Q2; the rule above concerns MEs, not a full table) — a write the module DRIVES
 * and cannot fit, told apart from "hardware the module lacks" by what happened while the request ran, never by its result
 * byte (both answer 1 / 3): a driver request failed (omci_api_issue / _optic / _fd: an ext-VLAN or other GPE table full, the
 * driver refusing), a growable table could not grow (omcid_rows: the memory floor), or the dispatcher could not add the ME to
 * the MIB. Every refusal of "hardware we lack" issues no failing driver request (the handler refuses before it drives: an
 * absent class, instance or associated ME). The dispatcher starts each OLT frame with omcid_resource_begin();
 * omcid_resource_mark() records the cause. A refused write with a cause is answered with the class's own code under a STRICT
 * persona and under the default policy (never stored: the OLT must learn the service failed); only a PROMISCUOUS persona
 * answers 0, as its OEM does. In every mode the owner reads it: omcid.json `persona.refused[]` (class, its name, instance,
 * action, the result, the cause, count, last_s) and one syslog warning per entry naming the item that is not delivered.
 */
#ifndef OMCID_PERSONA_H
#define OMCID_PERSONA_H
#include "omcid.h"
#include "omcid_table.h"
#include "base/base.h"
#include "sysglue/omcid_rb.h"

/* the answer rule: STRICT = omcid's own answers (the module IS that ONT: ma5671a_own, by an overlay's `use`); PROMISC = a
 * failing request answered success (the FGW6's stack); DEFAULT = the default policy below, refined by the persona's answer
 * facts (known_classes, refusals, layouts and defaults) — a device persona that has no rule of its own, and every stack */
enum { OMCID_PA_STRICT = 0, OMCID_PA_PROMISC = 1, OMCID_PA_DEFAULT = 2 };
/* what a persona is: a stock ONT MODEL (chosen by the identity, or by an overlay's `use`) or a MAKER's stack (the serial's
 * maker code) */
enum { OMCID_PK_DEVICE = 0, OMCID_PK_STACK = 1 };
/* the evidence of a fact (omcid_library.h): a recording / the firmware of that model; every decoded image of the maker; one
 * image or a tester patch (not applied unless an overlay's `apply` names the persona) */
enum { OMCID_PEV_MODEL = 0, OMCID_PEV_MAKER = 1, OMCID_PEV_PROVISIONAL = 2 };

/* the quirks: one bit per OEM answer rule, implemented once at its site */
#define OMCID_PQ_EVTOCD_TPID_8100   0x1u   /* omcid_me_vlan.c evcd_create: a new ME 171 holds input / output TPID 0x8100 */
#define OMCID_PQ_TBL_GET_WITH_OTHERS 0x2u  /* omcid_table.c omci_tbl_get: a table attribute + others -> all, the size in place */
#define OMCID_PQ_CP_VENDOR_FROM_MIB 0x4u   /* omcid_me_equip.c circuit_pack_init: the template's vendor id stays */
#define OMCID_PQ_CP_TYPE_ANY        0x8u   /* omcid_me_equip.c omcid_default_validate: a cardholder / circuit pack of any plug-in type */

/* a value a persona class's Get PRESENTS in place of the stored bytes */
struct omcid_persona_get {
	u16 cls;
	u8  attr, len;
	u8  v[4];
};

/* one identity a persona matches: vendor id + equipment-id prefix */
struct omcid_persona_id {
	const char *vendor, *equip;
};

/* a documented refusal of the stock ONT (TASKS #664, ISPC12 Z12-05, W1085 §5 — re-keyed onto the stock ONT by W1091: the
 * device or the stack in force carries it, never the OLT's maker): these requests of this class keep omcid's answer, or get
 * the OEM's own result */
struct omcid_refusal_row {
	u16 cls;
	u32 actions;                           /* 1 << OMCI_ACT_* */
	s16 result;                            /* the OEM's result code; -1 = omcid's own answer */
	u8  evidence;                          /* OMCID_PEV_* */
};

/* a class the library lays out: a TEMPLATE device's store-only class (registered in its MIB), or a layout + the OEM's default
 * values for a FAKED Get (the default policy's probe answer) */
struct omcid_lib_class {
	struct me_class cls;                   /* cls.attrs NULL = a class omcid models: defaults on the model's layout */
	struct omci_tbl_class tbl;
	const u8 *def;                         /* the default image (OMCID_ME_DATA_MAX bytes, the layout's offsets); NULL = none */
	u16 def_mask;                          /* the attributes that have a default */
	u8  evidence;
};

struct omcid_persona {
	const char *name, *label, *oem;
	u8  kind;                              /* OMCID_PK_* */
	u8  evidence;                          /* the persona's own (OMCID_PEV_*) */
	/* a DEVICE's selection */
	const struct omcid_persona_id *ids;
	u32 nids;
	/* a STACK's selection and what it shows */
	const char *const *prefixes;           /* the serial maker codes (4 letters) */
	u32 nprefixes;
	const char *maker, *stack;
	u8  answers;                           /* OMCID_PA_STRICT / PROMISC: how the stack answers what it cannot do (shown) */
	s8  answers_ev;                        /* its evidence, -1 = not stated */
	/* a DEVICE's presented values and shape */
	const char *ont_version;               /* ONU-G attribute 2 when gpon.onu.ont_version is absent (NULL = the EEPROM's) */
	const char *mib;                       /* the template text (read from mib_file); NULL = no template (the module's MIB) */
	u32 mib_len;
	const char *mib_file;
	int omcc;                              /* ONU2-G attr 2 presented when the option is absent or refused (-1 = none: a
						* template device's own, or a stack's fact when it applies) */
	int tm;                                /* ONU-G attribute 4 presented when the option is absent (-1 = the template's) */
	u16 router_cls;                        /* 11 / 329: P0's class (0 = the placement's own rule: the VEIP first) */
	u8  accept;                            /* OMCID_PA_* */
	bool dying_gasp;                       /* TASKS #688: a reboot is announced with a Dying_Gasp (omng_line.h) */
	u32 quirks;                            /* OMCID_PQ_* */
	const u16 *sink;
	u32 nsink;
	const struct omcid_lib_class *classes; /* a template device: its store-only classes; any persona: layouts / defaults */
	u32 nclasses;
	const struct omcid_persona_get *gets;
	u32 ngets;
	const u16 *me_types;
	u32 nme_types;
	/* THE ANSWER FACTS (each applied only with evidence model / maker, or named by an overlay's `apply`) */
	const u16 *known;                      /* the OEM's class set, ascending (nknown 0 = none stated) */
	u32 nknown;
	const u16 *success;                    /* classes a strict stack answers success though it lacks them (FiberHome's five) */
	u32 nsuccess;
	const struct omcid_refusal_row *refusals;
	u32 nrefusals;
	const char *const *provisional;        /* the facts NOT applied (provisional evidence), "<fact>" each — for the owner */
	u32 nprovisional;
};

/* the persona the configured identity names (vendor / equipment = the option texts as read, NULL = absent), else NULL */
const struct omcid_persona *omcid_persona_match(const char *vendor, const char *equip);
/* W1153: the same, and *id (may be NULL) = the identity of its `match` that the texts matched */
const struct omcid_persona *omcid_persona_match_id(const char *vendor, const char *equip, const struct omcid_persona_id **id);
/* W1153: p's own `match` list names the configured identity (the texts as omcid_persona_match reads them): 1 yes, 0 no, -1 = p
 * is no device or names no identity of its own (select use: ma5671a_own) */
int omcid_persona_ids_match(const struct omcid_persona *p, const char *vendor, const char *equip);
/* W1153: a DEVICE of the current library by name (a stack's name answers NULL), else NULL */
const struct omcid_persona *omcid_persona_device(const char *name);
/* the STACK of the serial's 4-letter maker code (the stick's own serial included: TASKS #707), else NULL */
const struct omcid_persona *omcid_persona_stack_of(const char *prefix);
/* true = p carries its own MIB template (a SHAPE persona); false = an ANSWER persona, or none */
bool omcid_persona_shape(const struct omcid_persona *p);
/* a persona of the current library (omcid_library.h) by name, else NULL */
const struct omcid_persona *omcid_persona_find(const char *name);
/* the "persona:<name>" -p word of a persona's template (static storage) and its reverse */
const char *omcid_persona_mib_word(const struct omcid_persona *p);
const struct omcid_persona *omcid_persona_of_word(const char *word);

/* the running persona (the daemon: the applied configuration's, before every MIB build; NULL = none) — clears the record
 * when the persona changes (compared by name: a reloaded library holds the same persona at another address) */
void omcid_persona_set(const struct omcid_persona *p);
/* the record omcid_persona_render shows, emptied (a MIB rebuild: omcid_mib.c mib_reset_ex; a persona change) */
void omcid_persona_record_reset(void);
const struct omcid_persona *omcid_persona_get(void);
bool omcid_persona_quirk(u32 q);
/* the stack in force (beside omcid_persona_set; NULL = none) */
void omcid_persona_stack_set(const struct omcid_persona *s);
/* true = the device in force answers by its own rule (strict / promiscuous): the default policy stands aside */
bool omcid_persona_replaces_policy(void);
/* the default policy's facts of the device + stack in force (the device's first, then the stack's):
 *   omcid_persona_known      false = the stock ONT lacks this class (a class set is stated and the class is outside it and
 *                            not one of its success classes): omcid's own answer stands, nothing is faked or stored
 *   omcid_persona_refusal    the refusal row for this request, else NULL
 *   omcid_persona_layout     the layout + defaults for a faked Get of this class, else NULL */
bool omcid_persona_known(u16 cls);
const struct omcid_refusal_row *omcid_persona_refusal(u16 cls, u8 action);
const struct omcid_lib_class *omcid_persona_layout(u16 cls);

/* the class the MIB registers FIRST for class_id under the running persona (a sink's stand-in, a persona class), else NULL;
 * omcid_persona_class_at walks the persona's own classes (for registration) */
const struct me_class *omcid_persona_class(u16 class_id);
const struct me_class *omcid_persona_class_at(u32 i);
/* true = class_id is one of the running persona's store-only classes (a sink, or a class of its own): an ME associated with
 * it is stored, never driven (omcid_me_vlan.c evcd_update) */
bool omcid_persona_sink(u16 class_id);
/* P0's class for the placement (0 = no persona rule) */
u16 omcid_persona_router(void);
/* TASKS #688: whether a reboot of ours sends a Dying_Gasp first (published in omcid.json persona.dying_gasp for omng_reboot.c) —
 * p's property (personas.json `dying_gasp`), OMNG_LINE_DYING_GASP_NO_PERSONA (on) with no persona */
bool omcid_persona_dying_gasp_of(const struct omcid_persona *p);
/* ME 287 attribute 1 under the running persona into buf: the bytes, or 0 = no persona list (omcid's own) */
u32 omcid_persona_me_types(u8 *buf, u32 cap);

/* the dispatcher's last step before a response is framed (OLT frames only): under OMCID_PA_PROMISC, a Create / Delete /
 * Set / Get / Set table whose result is not 0 is answered 0 with every other content byte 0, a write bumps the MIB data
 * sync; with no persona, the default policy's answer (omcid_accept_answer); true = the answer was rewritten. Every rewrite is
 * recorded (omcid_persona_render). */
bool omcid_persona_answer(struct mib *mib, const struct omci_msg *m, struct omci_rsp *r);
/* the record of a request answered done without being carried out (the result omcid's own path would have answered) */
void omcid_persona_note(const struct omci_msg *m, u8 result);

/* ---- THE RESOURCE REFUSAL (the rules above; omcid_accept.c) ---- */
enum { OMCID_RES_NONE = 0, OMCID_RES_DRIVER = 1, OMCID_RES_MEMORY = 2, OMCID_RES_MIB = 3 };
void omcid_resource_begin(void);          /* the dispatcher, at each OLT frame: no cause */
void omcid_resource_mark(u8 cause);       /* a driver request failed / a table could not grow / the MIB is full (first wins) */
u8   omcid_resource_cause(void);          /* the cause marked since the frame began (OMCID_RES_NONE = none) */
/* the owner's record of resource refusals (every mode): one entry per (class, instance, action), the oldest giving way */
#define OMCID_PERSONA_REFUSALS 16u
struct omcid_persona_refusal {
	u16 cls, inst;
	u8  action, result, cause;   /* the result answered by the class (what the OLT got unless a promiscuous persona) */
	u32 count, last_s;
};
u32 omcid_persona_refusals(const struct omcid_persona_refusal **out, u32 *total);

/* ---- THE DEFAULT POLICY's store (omcid_accept.c; the rules above). Each a no-op while a persona is selected. ---- */
/* before the dispatch: a request on a STORED entity (created by the OLT, or configured only) answered from the store; true =
 * answered (rsp staged). A probe of a configured-only entity and every request the store does not hold: false */
bool omcid_accept_serve(struct omci_ctx *ctx, struct mib *mib, const struct omci_msg *m, struct omci_rsp *rsp);
/* after the handler, on an ME the module has: a Set it accepted ends what was held for those attributes, its Delete ends the
 * entry, an OLT Get reads the held values */
void omcid_accept_after(struct mib *mib, struct me *me, const struct omci_msg *m, struct omci_rsp *rsp);
/* a refused configuration request: stored and answered done (true), or an exception (false: the answer stands) */
bool omcid_accept_answer(struct mib *mib, const struct omci_msg *m, struct omci_rsp *rsp);
void omcid_accept_reset(void);                    /* a MIB rebuild: the store is emptied (mib_reset_ex) */
u32  omcid_accept_stored(u32 *full);              /* entries held now; *full = requests the store had no room for */
int  omcid_accept_kind(u16 cls, u16 inst, u16 *held);   /* the tests: 0 none, 1 created, 2 configured, 3 held */
/* the placement's read of a CREATED entry (R5, omcid_place.c): the next of class cls after prev (NULL = the first); its table
 * rows of attribute attr in arrival order (row i, *len its size; NULL past the last) */
const struct me *omcid_accept_created_next(u16 cls, const struct me *prev);
const u8 *omcid_accept_row_at(const struct me *me, u8 attr, u32 i, u32 *len);
/* TASKS #717 (W1123): an entity of class cls the OLT created or configured is stored (any layout) — the placement's SIP test */
bool omcid_accept_class_held(u16 cls);
/* W1090 (TASKS #700): the next CONFIGURED entity of class cls after instance prev (-1 = the first; -1 past the last), *admin its
 * attribute 1 as the OLT wrote it (-1 = never) — the placement's RF video service */
s32 omcid_accept_configured_next(u16 cls, s32 prev, s32 *admin);

/* the status document's `persona` member (omcid.json, STATUS_SCHEMA.md §24): the persona in force (name, its kind:
 * `template`), what the OLT sent that the module accepted without doing — the classes stored, never driven, and every
 * promiscuous answer — and every resource refusal (`refused`) */
/* serial_prefix = the 4-letter vendor code of the serial in use ("" = none known); stack = the stack in force (NULL = none);
 * lib = the library the configuration was resolved with (its file, overlay, errors) */
/* W1153 (the owner's choice, gpon.onu.persona): who chose the device in force and how it relates to the identity (NULL = the
 * automatic choice, nothing matched: the tests' documents) — omcid_config.c fills it at every resolve */
enum { OMCID_PBY_AUTO = 0, OMCID_PBY_OWNER = 1, OMCID_PBY_OVERLAY = 2 };
struct omcid_persona_choice {
	u8   by;                                  /* OMCID_PBY_*: the identity / the option / the overlay's `use` */
	bool generic;                             /* the option is generic: no device, the serial maker's stack only */
	bool rejected;                            /* the option names no device of the library (the automatic choice ran) */
	const char *option;                       /* gpon.onu.persona as read, trimmed ("" = absent) */
	const struct omcid_persona *matched;      /* the device the configured identity names (NULL = none) */
	const struct omcid_persona_id *matched_id;   /* ... and the identity of its match list it matched */
	s8   identity_match;                      /* omcid_persona_ids_match of the device in force (-1 = none in force) */
};
struct omcid_library;
void omcid_persona_render(const struct omcid_rb_ops *rb, const struct omcid_persona *applied, const char *why_not,
			  const char *const *ignored, u32 nignored, const char *serial_prefix,
			  const struct omcid_persona *stack, const struct omcid_library *lib,
			  const struct omcid_persona_choice *ch);
/* the record of promiscuous answers (for the tests and the document): entries kept, total rewrites. One entry per (class,
 * instance, action); at the cap the entry whose newest request is the OLDEST gives way (W1071: the record outlives MIB resets
 * and re-registrations — only a persona change clears it — so a full table must keep the current set-up's requests, which the
 * Connection assistant reads; the total still counts every one) */
#define OMCID_PERSONA_NOTES 32u
struct omcid_persona_note {
	u16 cls, inst;
	u8  action, result;   /* the request's action and the result omcid would have answered */
	u32 count;
	u32 last_s;           /* W1071: the newest one, on omcid's monotonic clock in s (omci_stats.json's: mib.last_reset_s) */
};
/* the record's clock (monotonic ms; omcid's loop sets the same one as the OMCI counters'). NULL (the unit tests unless they set
 * one) = every last_s 0 */
void omcid_persona_clock_set(u64 (*now_ms)(void));
/* W1065 (DATA, the FGW6's Get, bin/omcid 0x18854 promiscuous arm @0x18a2c): a Get naming attributes the ME does not have
 * answers 0 with the SUPPORTED subset — the request's mask cut to them before the handler runs (the dispatcher). Returns
 * mask itself when the running persona is not promiscuous */
u16 omcid_persona_get_mask(const struct mib *mib, const struct me *me, u16 mask);
void omcid_persona_note_get(const struct omci_msg *m, u16 dropped);   /* the owner's record of such a Get */
u32 omcid_persona_notes(const struct omcid_persona_note **out, u32 *total);

/* the persona classes' Get (generated tables name it): the stored image with `gets` presented */
enum omci_result omcid_persona_cls_get(struct omci_ctx *ctx, struct mib *mib, struct me *me, const struct omci_msg *req,
				       struct omci_rsp *rsp);

#endif
