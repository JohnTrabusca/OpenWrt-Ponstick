/* SPDX-License-Identifier: GPL-2.0-only */
/* pf.h — `omng profile`: the owner's ONT profile (the identity, "persona") taken out of one module and into another (TASKS #734;
 * the build spec port_scoping/a4_specs/W1189_identity_build_spec.md §1.7 export / import / intake, §1.8 the applet).
 *
 * THE APPLET (profile.c, SYS):
 *   export [--out FILE] [--operator T] [--country CC] [--json]
 *       omcid's resolve of the configuration it APPLIED (ubus `omcid profile_export`), written by the ALLOW-LIST writer below,
 *       with the line it ran on and a verdict taken from the status documents, then the CREDENTIAL SCAN over the result: a hit
 *       REFUSES the export (rc 4) and names the FIELD, never the value. Nothing is masked.
 *   scan FILE [--json]            the same scan over any file (an export, a template): rc 0 clean, 4 refused
 *   import FILE [--plan | --install-only] [--labels] [--json]
 *       an export document -> the caps -> the device normalised (name x_<slug>, evidence provisional, the template out of
 *       mib_text) -> THE ONE LOADER (`omcid --check-profile` on the very files that get installed) -> the scan again -> the PLAN.
 *       --plan stops there; --install-only installs the pair /etc/omci-ng/profiles/x_<name>.json (+ .ini); neither = the TRIAL:
 *       the agent API's journal (agent.uc `try profile:FILE --keep-if-held --note import`), which installs through
 *       --install-only, sets the plan's options, reverts by itself unless the line then holds, and removes the file at a revert.
 *   list [--json] · remove NAME (refused while gpon.onu.persona names it; removing an absent profile is no error: a revert
 *       repeats it)
 *   use NAME [--json] (W1245) — what choosing NAME as the model changes: pf_plan with keep_labels over the installed pair and its
 *       .use record (an x_ profile), or over no fact at all (a shipped device, auto, generic). Nothing written. The profile page
 *       (keep's `changes`) and the agent API (`try profile:NAME`) take this plan and no other
 *   rc 0 ok · 1 failed (a file or an answer that cannot be read or written) · 2 usage · 3 refused by the loader's rules (the
 *       file, the caps, at most PF_LOCAL_MAX profiles; remove: the profile is the base; use: not installed) · 4 refused by the
 *       credential scan · 5 the
 *       trial could not start · 6 omcid is not running (export)
 *
 * THE PURE PART (pf_scan.c, pf_doc.c — host-tested by test/pf_test.c):
 *   the scan     needles (this unit's own values, each searched as text in any case, as hex in any notation and as base64 at
 *                every alignment) and SHAPES (another unit's values: a serial, a MAC, a long base64 run) over every string of a
 *                JSON document by its path, and over the raw bytes
 *   the writer   the export document from omcid's answer: ONLY the device fields PROFILE_FIELDS exports (pf_device_key_ok), no
 *                provenance text at any depth, the line and the verdict from the status documents
 *   the import   an export document -> the local profile pair, and the plan of the trial (the uci changes in the agent's syntax)
 */
#ifndef PF_H
#define PF_H

#include "base/base.h"
#include "str/str.h"
#include "json/json.h"

#define PF_LOCAL_MAX 4u                /* local profiles installed at most (W1189 §1.2) */
#define PF_DEVICE_MAX (64u * 1024u)    /* an installed device file, at most */
#define PF_INI_MAX (32u * 1024u)       /* its template, at most */
#define PF_FILE_MAX (160u * 1024u)     /* an export document, at most (the device + the template escaped + the rest) */
#define PF_NAME_MAX 40u                /* x_ + 1..38 of [a-z0-9_] */
#define PF_TEXT_MAX 40u                /* the owner's operator text */

/* ------------------------------------------------------------------------------------------------------------- the scan */
#define PF_NEEDLE_MIN 6u               /* a value shorter than this is reported as not scannable, never searched */
#define PF_NEEDLE_BYTES 64u
#define PF_NEEDLE_N 64u
enum pf_vkind {
	PF_V_TEXT,                     /* the value as typed (a LOID, a LOID password, the A0h serial) */
	PF_V_SERIAL,                   /* a GPON serial: its text, its 8-hex tail and its 8 bytes */
	PF_V_SECRET,                   /* a password: hex in any notation is decoded to its bytes (env nPassword), else its text */
	PF_V_MAC,                      /* a MAC in any notation: its 6 bytes, and its EUI-64 interface id */
	PF_V_ADDR,                     /* an address, as text */
};
struct pf_needle { const char *name; u8 b[PF_NEEDLE_BYTES]; u32 n; bool text; };
struct pf_skip { const char *name; const char *why; };
struct pf_needles {
	struct pf_needle nd[PF_NEEDLE_N];
	u32 n;
	struct pf_skip sk[PF_NEEDLE_N];
	u32 nsk;
};
void pf_needles_init(struct pf_needles *s);
/* one value of this unit (name: plain words, e.g. "the GPON serial") -> its needles; a value too short, or one byte repeated (the
 * vendor default PLOAM password), becomes a pf_skip — said, never silently dropped. The name is kept by pointer (a literal). */
void pf_needle_add(struct pf_needles *s, const char *name, enum pf_vkind kind, const char *value);

/* a hit: where (a document path, e.g. "device.label_values.equipment_id"; a template: "device.mib_text line 23") and why (plain
 * words naming WHAT was found, never the value) */
struct pf_hit { char field[192]; const char *what; };
/* the scan of a JSON text: every key and every string value (unescaped) by its path, then the raw bytes. The shapes are applied
 * to the strings. true = clean; false = *hit says where */
bool pf_scan_json(const struct pf_needles *s, const char *text, u32 n, struct pf_hit *hit);
/* the scan of a text that is no JSON (a template file): its lines; field = the name shown */
bool pf_scan_text(const struct pf_needles *s, const char *field, const char *text, u32 n, struct pf_hit *hit);
/* the shape detectors alone over one string: the plain words of what it looks like, else NULL */
const char *pf_shape(const u8 *b, u32 n);

/* ------------------------------------------------------------------------------------------------------------ the writer */
/* true = a key a device entry of an export carries: the first component of every `lib_device` path of an exported
 * PROFILE_FIELDS row, and name, label, evidence, mib_text (the template carried inline). Never `mib` (the importer names the
 * file), oem, match, lines, operators (no field: profile_fields_check.py NO_FIELD_DEV) */
bool pf_device_key_ok(const char *key, u32 n);
/* a provenance text the loader ignores (about, note, src, <field>_src): never written, at any depth */
bool pf_is_text_key(const char *key, u32 n);

struct pf_export_in {
	struct jv answer;              /* omcid's profile_export answer: {device, based_on, changes, stack_rows} */
	const char *op, *country;      /* the owner's two texts (NULL = none), already checked: pf_operator_ok / pf_country_ok */
	struct jv omcid;               /* omcid.json (n 0 = absent): the OLT's identity, the PLOAM state */
	struct jv stats;               /* omci_stats.json: the MIB uploads and resets */
	struct jv svc;                 /* service_map.json: the services and whether each reaches the router */
	u64 now_ms;                    /* CLOCK_MONOTONIC, the clock of those documents */
	const char *made_with;         /* the image's revision (NULL = unknown) */
};
/* the export document (one line of JSON) into out; 0, or -1 and why (plain words) — an answer that is not one the writer can
 * read whole is refused, never written in part */
int pf_export_write(const struct pf_export_in *in, strbuf *out, char *why, u32 cap);
bool pf_operator_ok(const char *s);    /* 1..40 bytes of letters, digits, blanks and . , - & ( ) ' / + */
bool pf_country_ok(const char *s);     /* two capital letters */

/* ------------------------------------------------------------------------------------------------------------ the import */
struct pf_imp {
	char name[PF_NAME_MAX + 1];     /* x_<slug> */
	struct jv device, based_on, stack_rows;   /* spans of the export's text: the plan shows based_on, the trial sets the rows */
	bool has_ini;
	u32 dropped_texts;              /* provenance texts left out of the installed file */
	char omcc_runs[8];              /* the export's change of field omcc (the owner's gpon.onu.omcc_version): the module RUNS
					 * that version as well as presenting it, which a device's omcc never does — so the plan sets the
					 * owner option again (W1203 T1); empty = no such change */
};
/* an export document -> the local profile's two files: dev (the installed device file {"format":3,"device":{…}}, its `mib`
 * naming <name>.ini when the export carried a template) and ini (the template text). 0, or -1 and why */
int pf_import_read(const char *text, u32 n, struct pf_imp *imp, strbuf *dev, strbuf *ini, char *why, u32 cap);

/* the module as the plan reads it: an option's current value (a list joined by one space; NULL = not set) */
typedef const char *(*pf_opt_fn)(void *u, const char *uci);
struct pf_plan_in {
	const struct pf_imp *imp;
	pf_opt_fn opt;
	void *u;
	struct jv persona;              /* omcid.json `persona` (version 2) — the values presented now; n 0 = unknown */
	bool labels;                    /* --labels: every label option becomes the profile's (else only the empty ones) */
	bool keep_labels;               /* W1242: no label option is changed (choosing a KEPT profile, `keep`'s plan: it presents
					 * its own label values while an option is empty, so copying them would make them the owner's
					 * own — W1228 C3); wins over `labels` */
};
/* the plan: {ok, name, label, based_on, grade, diff:[{field,now,then}], changes:[…], router_advice:[…], warnings:[…]} into out.
 * changes (the trial's uci changes in the agent's syntax) are also returned one per line in chg when chg is not NULL.
 * 0, or -1 and why (a profile value the option would refuse) */
int pf_plan(const struct pf_plan_in *in, strbuf *out, strbuf *chg, char *why, u32 cap);

/* ------------------------------------------------------------------------------------------------------------ use (W1245)
 * What choosing an INSTALLED profile means needs the two facts the plan reads beside the device — the owner's OMCC version the
 * module RAN (omcc_runs) and the family's stack rows (stack_rows) — and the installed device file can hold neither (the device
 * folds the OMCC version only as presented, the stack rows not at all: pf_import_read). So the install writes them beside the
 * device: /etc/omci-ng/profiles/x_<name>.use = {"format":1,"omcc_runs":"…"|null,"stack_rows":[…]}, and `omng profile use NAME`
 * plans from the pair — the ONE plan of choosing a profile as the model, the page's (keep's `changes`) and the agent's
 * (`try profile:NAME`) alike: pf_plan with keep_labels. A shipped device (or auto / generic) records nothing: the plan with none */
#define PF_USE_MAX 2048u               /* a .use file, at most (16 stack rows of at most 63 bytes, the version) */
/* imp's two facts as the .use file holds them (one line of JSON) into out */
void pf_use_write(const struct pf_imp *imp, strbuf *out);
/* an installed profile as the plan reads it: dev (dn bytes) = its device file x_<name>.json, use (un bytes) = its .use file, NULL
 * when it has none (installed by an older firmware: *recorded false — no fact is known, so the plan sets none) -> imp (its spans
 * point into dev and use: keep both). 0, or -1 and why */
int pf_local_read(const char *dev, u32 dn, const char *use, u32 un, struct pf_imp *imp, bool *recorded, char *why, u32 cap);

/* the label value a field of the profile gives (PROFILE_FIELDS id vendor_id … sw_version_1), in the option's grammar; false =
 * the profile states none */
bool pf_label_value(const struct pf_imp *imp, const char *id, char *out, u32 cap);
/* a local profile's name: x_ and 1..38 of [a-z0-9_] */
bool pf_name_ok(const char *s);

/* ------------------------------------------------------------------------------------------------------------ keep (W1230)
 * `omng profile keep --label TEXT` (the profile builder's "Keep as a profile", W1225 §3.7): the profile IN FORCE frozen into a
 * local profile under the owner's label — the export (omcid's answer, the allow-list writer, the credential scan) with its device
 * named and labelled by the owner, then the import's own install (the caps, THE LOADER, the scan again). */
#define PF_LABEL_MAX 64u               /* the owner's label: the longest shipped one is 64 characters */
/* 1..PF_LABEL_MAX bytes of UTF-8, no control character, no blank first or last */
bool pf_label_ok(const char *s);
/* the local profile's name a label gives: x_ + its letters and digits in lower case, every other run one _ ("My FGW6 (home)" ->
 * x_my_fgw6_home), cut to PF_NAME_MAX; false = the label has no letter or digit a-z 0-9 */
bool pf_name_of_label(const char *label, char *out, u32 cap);
/* an export document (text, n) with its device's name and label replaced (name first, label second, every other member as it
 * is) into out; 0, or -1 and why */
int pf_export_relabel(const char *text, u32 n, const char *name, const char *label, strbuf *out, char *why, u32 cap);

#endif
