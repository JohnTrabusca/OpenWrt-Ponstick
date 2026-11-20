/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_persona.h — OUR omcid's PERSONAS (TASKS #672 requirement (1), #687; W1064; TASKS #694 / #695, W1091; TASKS
 * #734, W1189: what is IN FORCE of them is the resolved profile, omcid_profile.h — the rules R1-R6 there). PURE tier.
 *
 * WHY (user, 2026-11-03): "we want to pass as the oem equipment and the only way is lying so we should. From the OLT point
 * of view there should be no distinction we are not the oem Ont." To the OLT the module is the STOCK ONT the cloned serial's
 * maker names — results, masks, values, MIB shape, accept-and-store where the OEM's stack accepts — taken from its recording
 * or its firmware; the default policy (fake it) where no OEM evidence exists; stock2 last. The OWNER (omcid.json `persona`,
 * LuCI, the logger, the agent API) always sees what the module really does.
 *
 * ONE MECHANISM, PERSONAS AS DATA READ AT RUN TIME (W1091; library format 3: W1189): /usr/share/omci-ng/personas.json
 * (build/personas.json, made from the fragments of src/presets/ by lib_dist.py) + one MIB template per template device
 * (persona/<file>) + the owner's local profiles (/etc/omci-ng/profiles/x_<name>.json), read by ONE loader at every
 * configuration load (omcid_library.h: the schema, the local profiles' rules, the fallbacks). Adding a persona is a JSON
 * entry (and a template for a template device); only an answer rule no persona had before needs code: one quirk bit
 * implemented at its site here or in the handler.
 *
 * THE RULE (W1079, the user 2026-11-03, final): "if the OLT asks for a ME, we should always assume the OEM ONT has it and we
 * should fake, unless of course we have data (logs, firmware) that tell us the OEM ONT does not have it and replies in some
 * other way." So THE DEFAULT POLICY below answers every identity, and overrides need EVIDENCE — each fact carries its own:
 * `model` (a recording or the firmware of that model), `maker` (every decoded image of the maker agrees: the orchestrator's
 * maker consensus, W1091 brief) or `provisional` (one image, a tester patch: loaded and shown; a stack's or an automatic
 * device's is HELD — struct omcid_persona.held — until the owner's word applies it: gpon.onu.persona_fact, or the device
 * chosen by name — omcid_library.h EVIDENCE, omcid_profile.h R6). TWO KINDS of persona, resolved per fact (the owner's rows
 * first, then the device's, then the stack's — omcid_profile.h R5):
 *   a DEVICE           a stock ONT MODEL, chosen by the CONFIGURED identity (one of its `ids`: gpon.onu.vendor_id equal,
 *                      gpon.onu.equipment_id starting with the prefix, both decoded and trimmed as config_onu reads them,
 *                      omng_ident.h — an AUTOMATIC device: a match list and evidence model | maker, omcid_persona_automatic),
 *                      or only by the owner's gpon.onu.persona (no match list: `ma5671a_own`, STRICT — W1081: Huawei's
 *                      MA5671A firmware; provisional evidence: the label devices, a local profile; TASKS #707, the user
 *                      2026-11-05: the stick's own serial no longer selects it — an
 *                      HWTC serial is a Huawei ONT, the huawei stack, unless an ISP is shown to issue the MA5671A itself).
 *                      A TEMPLATE device (mib: the FGW6, the G-010G-R — TASKS #748) brings the OEM's MIB template and its
 *                      shape (a template the owner names — gpon.onu.mib_file — replaces the SHAPE only: the device stays
 *                      in force, its sinks and router point do not apply; omcid_profile.h R4); a profile whose resolved
 *                      `accept` is strict / promiscuous replaces the default policy, one with `accept` default (the
 *                      G-010G-R, the F601) refines it with its facts.
 *   a STACK            an OMCI software family: the owner's gpon.onu.persona_stack, else the one the device names (`stack`),
 *                      else the one of the 4-letter maker code of the serial in use (the user's rule: the stock ONT is the
 *                      one the serial names — the stick's own HWTC serial included, TASKS #707; omcid_profile.h R2): it refines
 *                      the default policy with its facts of evidence `maker` (Huawei: 28 images agree), presents its `omcc`
 *                      where the device does not (Huawei: 0x85, W1086) and shows the rest (omcid.json persona.stack).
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
 *              veip_layout / pon_slot / ip_hosts are not applied (the persona's layout is the OEM's) — named in the status
 *              (persona.shape.unused);
 *   omcc       ONU2-G attribute 2 PRESENTED when gpon.onu.omcc_version is absent or refused (omcid_ident.omcc): a template
 *              device's, else the stack's (a fact {v, evidence}); omcid itself runs -o's version (160): it selects internal
 *              tables the OEM's stack does not share (the ME 84 operations, omcid_me_equip.c);
 *   tm         ONU-G attribute 4 PRESENTED when gpon.onu.tm_option is absent (omcid_ident.tm: written by the ONU-G init; the
 *              module runs the template's option whatever attribute 4 holds, OMCID-FIX(tm mode own), W1164);
 *   router     the class of the module's own point P0 (omcid_place.c) when the MIB holds both a PPTP and a VEIP — the
 *              router point when the OLT's plan names none of the module's points, and its tie-break (TASKS #696);
 *   dying_gasp (TASKS #688, W1092) a reboot of ours (omng_reboot.c, reading omcid.json persona.dying_gasp) is announced to
 *              the OLT with a PLOAM Dying_Gasp first, as the OEM's stack announces a clean stop (omng_line.h: the message,
 *              the O5 gate, the evidence). Absent = true; false for `ma5671a_own` (7.5.1 sends none). No persona: true. The
 *              owner's gpon.onu.persona_dying_gasp wins over the device's (W1189). A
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
 *              layouts and defaults for a faked Get (omcid_persona_layout); any persona, a class omcid models: the OEM's access
 *              of its attributes (Set), the attributes it lacks (not uploaded) and those it uploads where stock2's record
 *              does not at the session's OMCC version (`present`, TASKS #748) — omcid_persona_class_fact (TASKS #735 / #736);
 *   me_types   ME 287 attribute 1;
 *   quirks     OMCID_PQ_* below — a device's list; a stack's fact (TASKS #735: an answer rule every image of the maker shares);
 *              the device's apply when it states any or the profile answers by its own rule, else the stack's; the owner's
 *              gpon.onu.persona_quirk rows add (+WORD) and remove (-WORD) over that (omcid_persona_quirk);
 *   ext_lengths (TASKS #745, W1163, W1164) the content length of an EXTENDED answer (device id 0x0B) as the OEM's stack builds
 *              it, per message type, optionally per result (one or a list): the dispatcher's last step
 *              (omcid_persona_ext_shape) pads it with zero bytes to that length or cuts it there — an answer that carries
 *              attribute values (Get, Get current data, Get next) keeps them: its length is the header's. The TABLE IN FORCE:
 *              the device's when it states one or answers by its own rule, else the stack's (as quirks), else G.988's (W1164:
 *              g988_len in omcid_persona.c, OMCID-FIX(ext lengths g988) — G.988 where no OEM evidence exists). In it the first
 *              row naming the action (and the result, when the row names results) gives the length; an answer no row names
 *              keeps its length. Huawei (11 decoded HGU stacks, one table): G.988's lengths, but a Set answered with its result
 *              alone unless its handler refused it with 9 (then 5: result and both masks) — R020 bin/omci
 *              OMCI_PRO_SetOutMsgLength @0x21f70 (table @0x7f904), OMCI_PRO_SetFailOutMsgLength @0x21fa8 — and Start / End
 *              software download 6 / 5 (W1164: R020 libomci_smp.so OMCI_UPD_StartDownloadProc @0xf73c writes the result and
 *              the window, OMCI_UPD_EndDownloadProc @0xfecc the result alone, into the answer OMCI_PRO_ProcMsg zeroed,
 *              memset_s @0x24398). ma5671a_own states stock2's (W1164: stock2's msg_handle answers a refusal it makes
 *              itself — 2 / 4 / 5 / 7 — with the result alone, its handlers G.988's header; stock2 executed under
 *              omcid_exec_diff);
 *   refuse     (W1164) a class fact's VALUE rules: an OLT Set writing attribute n with a value in [min, max] is answered with the
 *              OEM's result, every other content byte 0, and nothing is carried out (omcid_persona_value_refusal, run by
 *              omcid_set_perm once the Set is otherwise valid; OLT frames only). `olt: "maker"` = only while the OLT is not
 *              identified as another maker's (its OLT-G vendor id unset, or one of the stack's maker codes). The default
 *              policy keeps the answer (the OEM refuses it). Huawei ONU-G: attribute 4 or 6 above 1 -> 3, attribute 6 = 1 -> 9
 *              on its own maker's OLT (R020 OMCI_ME_OntSet @0x56924: fcn_563e0 / fcn_56530 — every V3R016-V5R020 image);
 *   sw_images / test_readings  a template device's ME 7 and its ANI-G self-test's extra readings as its OEM presents them
 *              (TASKS #736).
 *
 * THE DEFAULT POLICY (TASKS #689 "Added", W1066; W1079; omcid_accept.c) — every OLT session no strict / promiscuous device
 * answers, refined by the facts of the device (accept default) and of the stack in force (W1091, THE ANSWER FACTS above).
 * OMCID-FIX(default accept). OLT frames only (the CLI / API / the Service Map's overlay keep omcid's own answers):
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
 *   Delete of an ME the module has and could not delete (it still runs) · a refusal row · a RESOURCE REFUSAL (below: the store
 *   itself grows under the memory floor, TASKS #746).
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

/* the answer rule: STRICT = omcid's own answers (the module IS that ONT: ma5671a_own, chosen by name); PROMISC = a
 * failing request answered success (the FGW6's stack); DEFAULT = the default policy below, refined by the persona's answer
 * facts (known_classes, refusals, layouts and defaults) — a device persona that has no rule of its own, and every stack */
enum { OMCID_PA_STRICT = 0, OMCID_PA_PROMISC = 1, OMCID_PA_DEFAULT = 2 };
/* what a persona is: a stock ONT MODEL (chosen by the identity, or by name) or a MAKER's stack (the serial's maker code) */
enum { OMCID_PK_DEVICE = 0, OMCID_PK_STACK = 1 };
/* the evidence of a fact (omcid_library.h): a recording / the firmware of that model; every decoded image of the maker; one
 * image or a tester patch (a stack's or an automatic device's: held, not applied — omcid_library.h EVIDENCE) */
enum { OMCID_PEV_MODEL = 0, OMCID_PEV_MAKER = 1, OMCID_PEV_PROVISIONAL = 2 };
/* W1208: what a device's evidence comes from (struct omcid_persona.evidence_from; the words: omcid_library_evfrom_word) —
 * its own firmware read, or a recording of it answering an OLT */
enum { OMCID_PEF_FIRMWARE = 1u << 0, OMCID_PEF_RECORDING = 1u << 1 };
/* W1189: the kinds of fact a persona carries, in the order the status document lists them (persona.facts[].kind:
 * omcid_persona_fact_name) */
enum { OMCID_PF_QUIRKS = 0, OMCID_PF_KNOWN, OMCID_PF_ABSENT, OMCID_PF_SUCCESS, OMCID_PF_REFUSALS, OMCID_PF_FIXED,
       OMCID_PF_CLASSES, OMCID_PF_EXT_LEN, OMCID_PF_SINK, OMCID_PF_ROUTER, OMCID_PF_SWIMG, OMCID_PF_READINGS,
       OMCID_PF_ME_TYPES, OMCID_PF__N };

/* the quirks: one bit per OEM answer rule, implemented once at its site */
#define OMCID_PQ_EVTOCD_TPID_8100   0x1u   /* omcid_me_vlan.c evcd_create: a new ME 171 holds input / output TPID 0x8100 */
#define OMCID_PQ_TBL_GET_WITH_OTHERS 0x2u  /* omcid_table.c omci_tbl_get: a table attribute + others -> all, the size in place */
#define OMCID_PQ_CP_VENDOR_FROM_MIB 0x4u   /* omcid_me_equip.c circuit_pack_init: the template's vendor id stays */
#define OMCID_PQ_CP_TYPE_ANY        0x8u   /* omcid_me_equip.c omcid_default_validate: a cardholder / circuit pack of any plug-in type */
#define OMCID_PQ_DYN_PWR_LATER      0x10u  /* omcid_me_equip.c (TASKS #736): ME 336 in G.988's 12-attribute layout at any OMCC version,
					    * its capability bounded to 0x7 (not 0x3), the OLT's mode stored and reported but
					    * never handed to the driver (it gets mode 0: the module never sleeps) */
#define OMCID_PQ_ANIG_TEST_ANY      0x20u  /* omcid_me_equip.c equip_test (TASKS #735): an ANI-G Test of any select byte runs the
					    * self test (stock2: select 7 only, else 3) */
#define OMCID_PQ_UNKNOWN_CLASS_4    0x40u  /* omcid_dispatch.c handle (TASKS #748): an OLT request of a class outside the stock
					    * ONT's class set (known_classes) is answered 4, every other content byte 0, before
					    * any handler or store runs — whatever the module holds of it (ME 287 too) */
#define OMCID_PQ_ABSENT_INST_5      0x80u  /* omcid_accept.c (TASKS #748): a request other than a Create naming an instance
					    * the module neither holds nor stored, of a class in the stock ONT's class set, is
					    * answered 5 (no such instance): never faked, never stored */


/* a value a persona class's Get PRESENTS in place of the stored bytes */
struct omcid_persona_get {
	u16 cls;
	u8  attr, len;
	u8  v[4];
};

/* TASKS #736: a template device's ME 7 instance as the OEM presents it (omcid_me_swimage.c: the boot picture the pretence lays
 * over; an owner's configured software version still wins for attribute 1) */
struct omcid_persona_swimg {
	u8 version[14];
	u8 committed, active, valid;
};
/* TASKS #736: a reading the OEM appends to the ANI-G self-test result (omcid_me_equip.c omcid_equip_test_result) */
struct omcid_persona_reading {
	u8  type;
	u16 value;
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

/* TASKS #745: one row of a persona's extended answer lengths — the first row naming the request's action (and the answer's
 * result, when the row states one) gives the answer's content length */
struct omcid_ext_len {
	u32 actions;                           /* 1 << OMCI_ACT_* */
	u16 results;                           /* 1 << the answer's result byte (0-9); 0 = any */
	u8  len;                               /* the content length (the header's, for an answer carrying values) */
};

/* W1164: one VALUE rule of a class fact (`refuse`): an OLT Set of attribute n with a value in [min, max] gets the OEM's result */
struct omcid_val_refusal {
	u8   n;                                /* the attribute (1-16; at most 4 bytes in the class's layout) */
	u8   result;                           /* the OEM's result (1-7, 9) */
	bool olt_maker;                        /* only while the OLT is not identified as another maker's */
	u32  min, max;                         /* the values refused, inclusive */
};

/* a class the library lays out: a TEMPLATE device's store-only class (registered in its MIB), or a layout + the OEM's default
 * values for a FAKED Get (the default policy's probe answer) */
struct omcid_lib_class {
	struct me_class cls;                   /* cls.attrs NULL = a class omcid models: defaults on the model's layout */
	struct omci_tbl_class tbl;
	const u8 *def;                         /* the default image (OMCID_ME_DATA_MAX bytes, the layout's offsets); NULL = none */
	u16 def_mask;                          /* the attributes that have a default */
	u16 wr_on, wr_off;                     /* TASKS #735: a modelled class's attributes the OEM makes writable / read-only */
	u16 absent;                            /* TASKS #736: a modelled class's attributes the OEM's class lacks (never uploaded) */
	u16 present;                           /* TASKS #748: a modelled class's attributes the OEM uploads at an OMCC version where
						* stock2's record leaves them out (the MIB upload's OMCC test, omcid_mib.c me_copy) */
	const struct omcid_val_refusal *refuse;   /* W1164: the values the OEM's Set refuses (nrefuse 0 = none) */
	u8  nrefuse;
	u8  evidence;
};

/* ---- W1189 (TASKS #734, the identity redesign: library format 3 — omcid_library.h, W1189 §1.2) ---- */
/* a DEVICE's label samples (`label_values`): the values the picker writes and the fallback while the owner's option is empty,
 * each a text in its option's own grammar (omng_ident.h; 4 / 20 / 14 / 14 / 14 bytes) */
enum { OMCID_PL_VENDOR = 0, OMCID_PL_EQUIP, OMCID_PL_VERSION, OMCID_PL_SW0, OMCID_PL_SW1, OMCID_PL__N };
/* one piece of ADVICE FOR THE ROUTER (a DEVICE's `router_advice`, at most 8): what the router must do outside OMCI. Shown,
 * never applied by the module, never a value that identifies a unit (no MAC, no address) */
enum { OMCID_RA_WAN_VLAN = 0, OMCID_RA_WAN_PROTO, OMCID_RA_DHCP_VENDOR_CLASS, OMCID_RA_DHCP_CLIENT_ID, OMCID_RA_WAN_MAC_GATEWAY,
       OMCID_RA_IGMP_VERSION, OMCID_RA_MTU, OMCID_RA__N };
struct omcid_router_advice {
	u8   kind;                             /* OMCID_RA_* */
	u8   evidence;                         /* OMCID_PEV_* */
	u8   lines;                            /* the lines it was seen on */
	bool required;
	bool tagged;                           /* wan_vlan */
	u16  num;                              /* wan_vlan: the VLAN id 1-4094 · igmp_version: 2 | 3 · mtu: bytes */
	const char *text;                      /* wan_proto: dhcp | pppoe | static · dhcp_vendor_class: the text (<= 32) ·
						* dhcp_client_id: mac | text; NULL for the other kinds */
};
/* a request the stock ONT answers with a FIXED result before any other path, nothing carried out (`fixed_answers`, at most 32:
 * the library form of an owner's gpon.onu.persona_answer row) */
struct omcid_fixed_answer {
	u16  cls, inst;
	u16  mask;                             /* W1208: the request's attribute mask must equal it; 0 = any mask */
	u8   action;                           /* OMCI_ACT_* */
	u8   result;                           /* 0-7, 9 */
	bool any_inst;                         /* no instance named: every instance */
	u8   evidence;                         /* OMCID_PEV_* */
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
	const char *mib;                       /* the template text (read from mib_file); NULL = no template (the module's MIB) */
	u32 mib_len;
	const char *mib_file;
	int omcc;                              /* ONU2-G attr 2 presented when the option is absent or refused (-1 = none: a
						* template device's own, or a stack's fact when it applies) */
	int tm;                                /* ONU-G attribute 4 presented when the option is absent (-1 = the template's) */
	u16 router_cls;                        /* 11 / 329: P0's class (0 = the placement's own rule: the VEIP first) */
	u8  accept;                            /* OMCID_PA_* */
	bool dying_gasp;                       /* TASKS #688: a reboot is announced with a Dying_Gasp (omng_line.h) */
	u32 quirks;                            /* OMCID_PQ_* (a device's list; a stack's fact, applied with its evidence) */
	bool quirks_set;                       /* the persona states quirks (a stack: an applied fact) */
	/* W1189 (the status document's `from` and facts[].evidence): the device's entry states `accept` / `dying_gasp` itself
	 * (else the value above is the module's default), and the evidence of each fact that is one object in the library
	 * (quirks, known_classes, success_classes, ext_lengths: OMCID_PEV_*; a refusal row and a class carry their own) */
	bool accept_set, dying_gasp_set;
	u8  fact_ev[OMCID_PF__N];
	const struct omcid_persona_swimg *swimg;   /* a template device: ME 7 instances 0 / 1 (nswimg 0 = the unit's own) */
	u32 nswimg;
	const struct omcid_persona_reading *readings;   /* a template device: ANI-G self-test readings after the five */
	u32 nreadings;
	const u16 *sink;
	u32 nsink;
	const struct omcid_lib_class *classes; /* a template device: its store-only classes; any persona: layouts / defaults /
						* the OEM's access of a modelled class's attributes */
	u32 nclasses;
	const struct omcid_persona_get *gets;
	u32 ngets;
	const u16 *me_types;
	u32 nme_types;
	/* THE ANSWER FACTS (a stack's and an automatic device's: those of evidence model / maker; the others are in `held`) */
	const u16 *known;                      /* the OEM's class set, ascending (nknown 0 = none stated) */
	u32 nknown;
	const u16 *success;                    /* classes a strict stack answers success though it lacks them (FiberHome's five) */
	u32 nsuccess;
	const struct omcid_refusal_row *refusals;
	u32 nrefusals;
	const struct omcid_ext_len *ext_len;   /* TASKS #745: the OEM stack's extended answer lengths (next_len 0 = none) */
	u32 next_len;
	const char *const *provisional;        /* the facts NOT applied (provisional evidence), "<fact>" each — for the owner */
	u32 nprovisional;
	/* ---- W1189, library format 3 (above): filled by the loader, read by the resolver (omcid_config.c, omcid_profile.c: the
	 * rules R2-R4) and shown by the status document, whose base.key covers every one of them ---- */
	const char *stack_name;                /* DEVICE `stack`: its OMCI software family, a stack's name (NULL = none stated) */
	const char *sample[OMCID_PL__N];       /* DEVICE `label_values` (NULL = none stated) */
	u32 nlines;                            /* DEVICE `lines`: the lines it is proven on (the list's length) */
	u8  evidence_from;                     /* W1208, DEVICE `evidence_from`: what its facts were confirmed from, a set of
						* OMCID_PEF_* bits (0 = not stated; a local profile: always 0) — shown, never a rule */
	const char *const *operators;          /* DEVICE `operators`: who issues the model (the picker's grouping) */
	u32 noperators;
	const struct omcid_router_advice *advice;   /* DEVICE `router_advice` */
	u32 nadvice;
	const struct omcid_fixed_answer *fixed;     /* `fixed_answers` (a device's / a stack's fact) */
	u32 nfixed;
	const u16 *absent;                     /* `absent_classes` (a device's / a stack's fact), ascending */
	u32 nabsent;
	u8  ident_pad;                         /* DEVICE `ident_pad`: 0 = not stated, 1 = nul, 2 = space */
	u8  cp_sync;                           /* DEVICE `cp_hw_ver_sync`: 0 = not stated, else 1 + OMCID_ME6_* (omcid_config.h) */
	bool iop_set;                          /* DEVICE `iop_mask` stated */
	u32 iop_mask;
	const char *module_mib;                /* DEVICE `module_mib`: a template of /etc/mibs (exclusive with mib) */
	const char *uni_type, *veip_layout, *pon_slot, *ip_hosts;   /* DEVICE: the module template's options, each the option's
									 * own value (refused beside mib); NULL = not stated */
	bool local;                            /* DEVICE: a local profile (/etc/omci-ng/profiles/x_<name>.json) */
	/* W1189 §1.4 R6: the facts the library holds for this entry with PROVISIONAL evidence — a stack's, an automatic device's —
	 * loaded whole into a twin of the same type (only its fact members are filled: known, success, absent, refusals, fixed,
	 * classes + gets, ext_len, a stack's quirks and omcc, fact_ev[]); NULL = none. No answer rule reads it: the members
	 * above hold what applies without the owner's word, provisional[] names what is held. The resolver applies a held fact on
	 * the owner's word — gpon.onu.persona_fact, the device chosen by name (omcid_profile.h R6) */
	const struct omcid_persona *held;
};

/* the persona the configured identity names (vendor / equipment = the option texts as read, NULL = absent), else NULL */
const struct omcid_persona *omcid_persona_match(const char *vendor, const char *equip);
/* W1153: the same, and *id (may be NULL) = the identity of its `match` that the texts matched */
const struct omcid_persona *omcid_persona_match_id(const char *vendor, const char *equip, const struct omcid_persona_id **id);
/* W1153: p's own `match` list names the configured identity (the texts as omcid_persona_match reads them): 1 yes, 0 no, -1 = p
 * is no device or names no identity of its own (ma5671a_own, the label devices) */
int omcid_persona_ids_match(const struct omcid_persona *p, const char *vendor, const char *equip);
/* W1189 §1.2: an AUTOMATIC device — the configured identity chooses it: a match list and evidence model | maker (a local
 * profile's evidence is provisional). Any other device is chosen only by name (gpon.onu.persona): omcid_persona_match
 * passes it over, and the loader holds none of its facts back */
bool omcid_persona_automatic(const struct omcid_persona *p);
/* W1153: a DEVICE of the current library by name (a stack's name answers NULL), else NULL */
const struct omcid_persona *omcid_persona_device(const char *name);
/* the STACK of the serial's 4-letter maker code (the stick's own serial included: TASKS #707), else NULL */
const struct omcid_persona *omcid_persona_stack_of(const char *prefix);
/* W1189 (R2): a STACK of the current library by its name (gpon.onu.persona_stack, a device's `stack`), else NULL */
const struct omcid_persona *omcid_persona_stack_named(const char *name);
/* true = p carries its own MIB template (a SHAPE persona); false = an ANSWER persona, or none */
bool omcid_persona_shape(const struct omcid_persona *p);
/* a persona of the current library (omcid_library.h) by name, else NULL */
const struct omcid_persona *omcid_persona_find(const char *name);
/* the "persona:<name>" -p word of a persona's template (static storage) and its reverse */
const char *omcid_persona_mib_word(const struct omcid_persona *p);
const struct omcid_persona *omcid_persona_of_word(const char *word);

/* THE RUNNING PROFILE is omcid_profile.h's (omcid_profile_set: the daemon hands it the applied configuration's before
 * every MIB build, and after a reload that re-registers nothing); every accessor below reads it */
/* the record the status document shows, emptied (a MIB rebuild: omcid_mib.c mib_reset_ex; a change of the base) */
void omcid_persona_record_reset(void);
/* the BASE of the running profile: the device in force (NULL = none) */
const struct omcid_persona *omcid_persona_get(void);
/* true = the base's own template is the shape in force (omcid_profile.h R4): the OEM's upload decides (omcid_me_uni.c) */
bool omcid_persona_shape_in_force(void);
/* the answer rule in force (OMCID_PA_*; R3: the owner's gpon.onu.persona_accept, else the base's, else the default policy) */
u8 omcid_persona_accept(void);
/* a quirk of the stock ONT in force (TASKS #735: a stack may state them too) — the device's when it states any or the profile
 * answers by its own rule (a strict / promiscuous device IS that ONT: ma5671a_own, the FGW6), else the stack's; then the
 * owner's gpon.onu.persona_quirk rows (omcid_profile.h R5) */
bool omcid_persona_quirk(u32 q);
/* TASKS #735 / #736: the stock ONT's own facts about class cls (its classes entry: layout, defaults, the access of a modelled
 * class's attributes) — the device's, else the stack's unless the profile answers by its own rule — with the owner's
 * gpon.onu.persona_attr rows of that class laid over it (R5); NULL = none */
const struct omcid_lib_class *omcid_persona_class_fact(u16 cls);
/* TASKS #736: the running template device's ME 7 instance img as its OEM presents it, else NULL */
const struct omcid_persona_swimg *omcid_persona_swimage(u32 img);
/* TASKS #736: the running device's extra ANI-G self-test readings (count; *out the array) */
u32 omcid_persona_readings(const struct omcid_persona_reading **out);
/* true = the profile in force answers by its own rule (strict / promiscuous): the default policy stands aside */
bool omcid_persona_replaces_policy(void);
/* the default policy's facts of the profile in force (the owner's rows first, then the device's, then the stack's):
 *   omcid_persona_known      false = the stock ONT lacks this class (an owner's gpon.onu.persona_class row says so; else a
 *                            class set is stated and the class is outside it and not one of its success classes, or an
 *                            absent_classes list names it): omcid's own answer stands, nothing is faked or stored
 *   omcid_persona_refusal    the refusal row for this request, else NULL
 *   omcid_persona_layout     the layout + defaults for a faked Get of this class, else NULL */
bool omcid_persona_known(u16 cls);
const struct omcid_refusal_row *omcid_persona_refusal(u16 cls, u8 action);
const struct omcid_lib_class *omcid_persona_layout(u16 cls);
/* W1189 (R5): THE FIXED ANSWER of this OLT request — an owner's gpon.onu.persona_answer row, else a fixed_answers row of the
 * device, else of the stack (in each the most specific matching row: the instance's own before the class-wide one, and at
 * each a row naming the request's attribute MASK before one naming none — W1208): true + *result; *row = the owner's
 * row that answered (NULL = a library fact). mask = the request's attribute mask (its content's first two bytes; 0 for a
 * request that carries none): a row with a mask matches only that mask. The dispatcher answers with it before every other
 * path, nothing carried out */
struct omng_prow;
bool omcid_persona_fixed(u16 cls, u8 action, u16 inst, u16 mask, u8 *result, const struct omng_prow **row);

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
 * the running profile's rule (the owner's gpon.onu.persona_dying_gasp, else the base's `dying_gasp`, else on:
 * OMNG_LINE_DYING_GASP_NO_PERSONA) */
bool omcid_persona_dying_gasp(void);
/* ME 287 attribute 1 under the running persona into buf: the bytes, or 0 = no persona list (omcid's own) */
u32 omcid_persona_me_types(u8 *buf, u32 cap);

/* the dispatcher's last step before a response is framed (OLT frames only): under OMCID_PA_PROMISC, a Create / Delete /
 * Set / Get / Set table whose result is not 0 is answered 0 with every other content byte 0, a write bumps the MIB data
 * sync; with no persona, the default policy's answer (omcid_accept_answer); true = the answer was rewritten. Every rewrite is
 * recorded (omcid_persona_record_render: persona.accepted[] / refused[]). */
bool omcid_persona_answer(struct mib *mib, const struct omci_msg *m, struct omci_rsp *r);
/* TASKS #745: the dispatcher's last step before an OLT frame's answer is framed — an EXTENDED answer takes the content length
 * the persona in force states for it (ext_lengths above); a baseline answer, or no persona stating them, is left as built */
void omcid_persona_ext_shape(const struct omci_msg *m, struct omci_rsp *r);
/* W1164: the OEM's VALUE refusal of an OLT Set (the class facts' `refuse`, the device's or the stack's: omcid_persona_class_fact)
 * — the first rule an attribute of the request's mask meets, in attribute order, gives its result; -1 = none, or the content is
 * too short to read the value (the handler answers). olt_vendor = the OLT-G vendor id the OLT set (all zero = not identified).
 * A match marks the frame: the dispatcher takes the mark (omcid_persona_value_take: true once, then cleared), keeps the answer
 * (no answer rule rewrites the OEM's refusal) and records it as the OEM's refusal */
s16  omcid_persona_value_refusal(const struct me *me, const struct omci_msg *m, const u8 olt_vendor[4]);
bool omcid_persona_value_take(void);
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
 * entry, an OLT Get reads the held values — true = the answer now carries a held value (the ledger's `kept`, omcid_asked.h) */
bool omcid_accept_after(struct mib *mib, struct me *me, const struct omci_msg *m, struct omci_rsp *rsp);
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

/* the status document's `persona` member is omcid_profile.c's (omcid_profile_render, STATUS_SCHEMA.md §24); the record's
 * members of it — accepted_unapplied, accepted[], refused_total, refused[] — are rendered here */
void omcid_persona_record_render(const struct omcid_rb_ops *rb);
/* W1189: persona.facts[].kind of OMCID_PF_*, and the kind word of a router advice row (OMCID_RA_*) */
const char *omcid_persona_fact_name(u8 kind);
const char *omcid_persona_advice_name(u8 kind);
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
