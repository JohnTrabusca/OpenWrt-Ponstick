/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_library.h — THE PERSONA LIBRARY at run time (TASKS #694 / #695, W1091; library FORMAT 3: TASKS #734, the build spec
 * port_scoping/a4_specs/W1189_identity_build_spec.md §1.2; the rules it feeds: omcid_persona.h). PURE tier (the file reads
 * go through the caller's reader and lister: the daemon's io_read_file, the tests' stdio).
 *
 * WHAT: /usr/share/omci-ng/personas.json (ONE file, made by src/presets/lib_dist.py from the fragments stacks.json,
 * devices.d/<name>.json and labels.json — `make library`, build/personas.json; no provenance text) + one MIB template per
 * template device (/usr/share/omci-ng/persona/<file>, src/presets/persona/) + the owner's LOCAL PROFILES
 * (/etc/omci-ng/profiles/x_<name>.json, an import: `omng profile import`). ONE LOADER: it is the daemon's (every
 * configuration load — the start, `ubus call omcid reload`, SIGHUP), the build's validator (make test-omcid-persona: the
 * built library loads with no error) and the unit's (`omcid --check-profile [FILE]`). There is no compiled-in table.
 *
 * THE SCHEMA (format 3; every field typed and bounded, an unknown field refused — the fence that keeps a profile data, never
 * code): {"format": 3, "devices": [DEVICE…], "stacks": [STACK…]} — at most OMCID_LIB_DEV_MAX devices and OMCID_LIB_STK_MAX
 * stacks, the text at most OMCID_LIB_TEXT_MAX. Every object may also carry "about", "note", "src" and "<field>_src" texts
 * (the fragments' provenance: read by people, never by omcid; lib_dist.py drops them from the installed file).
 *   DEVICE (a stock ONT MODEL): name (a-z0-9_, <= 24; never auto / generic, the option's words; never x_…, the local
 *     profiles' prefix) · label (<= 80) · oem (<= 200) · evidence (model | maker | provisional; default model)
 *     SELECTION  match ([{vendor_id: 4 characters, equipment_id_prefix: 1-20}…], 1-32) — a device with a match list and
 *       evidence model | maker is chosen AUTOMATICALLY by the configured identity (two such devices may not overlap); any
 *       other device only BY NAME (gpon.onu.persona) · stack (a stack's name, checked: the device's OMCI software family)
 *     SHOWN  evidence_from (W1208: [firmware | recording], 1-2 distinct words — what the entry's facts were confirmed from:
 *       the stock ONT's own firmware read, a recording of it answering an OLT, or both; absent = not stated; ignored in a local
 *       profile) · label_values ({vendor_id, equipment_id, ont_version, sw_version, sw_version2}, each a text in its option's own
 *       grammar — gpon_keys.c gk_check: 4 / 20 / 14 / 14 / 14 bytes: the samples the picker writes and the fallback while
 *       the option is empty; sw_version / sw_version2 are refused beside sw_images, whose versions are the sample) · lines
 *       ([{operator <= 40, country 2 letters, olt_vendor 4 characters, image <= 24}], <= 16: the lines it is proven on —
 *       the count is kept) · operators ([text 1-40], <= 16: who issues the model) · router_advice (<= 8 rows {kind, …,
 *       required, evidence, lines}: what the router must do outside OMCI — shown, never applied; kind one of wan_vlan {vid
 *       1-4094, tagged} · wan_proto {proto dhcp | pppoe | static} · dhcp_vendor_class {text <= 32} · dhcp_client_id {form
 *       mac | text} · wan_mac_gateway {} · igmp_version {v 2 | 3} · mtu {bytes 576-9216}; any other key is refused: never a
 *       value that identifies a unit)
 *     MODEL  accept strict | promiscuous | default (default: default) · omcc (0-255) · tm_option (0-2) · ident_pad (nul |
 *       space) · cp_hw_ver_sync ("0" | "1" | "all") · iop_mask (0-4294967295) · dying_gasp (TASKS #688: true / false,
 *       absent = true; that `false` has its evidence is the build's rule — src/presets/test_library.py — since the installed
 *       file carries no provenance) · quirks (a plain list of words: ../common/omng_prof_rows.h)
 *     SHAPE  mib (a template file name beside the library: a TEMPLATE device) | module_mib (a template of /etc/mibs, by
 *       name) — one of them at most; without mib: uni_type (pptp | veip) · veip_layout (stock | prx126) · pon_slot (0-255)
 *       · ip_hosts (1-10), the module template's options; with mib only, the SHAPE-BOUND facts (omcid_profile.h R4):
 *       router_point (11 | 329) · sink_classes; with or without it: me_types · sw_images (TASKS #736: [{image 0 | 1,
 *       version 14-byte hex, committed, active, valid}]) · test_readings (TASKS #736: [{type, hex 2 bytes}])
 *     FACTS  classes · known_classes · success_classes · absent_classes · refusals · fixed_answers · ext_lengths (TASKS #745)
 *     A field that is an OPTION's value (ident_pad, cp_hw_ver_sync, module_mib, uni_type, veip_layout: a text · pon_slot,
 *       ip_hosts: a whole number) is checked by THE option validator (gpon_keys.c gk_check on gpon.onu.<option>): one
 *       grammar for the owner's option and the library's field.
 *   STACK (an OMCI software family): name · label · maker · stack · prefixes ([4 characters…], 0-8: the serial maker codes
 *     whose fallback guess the stack is) · evidence (default provisional) · answers ({v: strict | promiscuous, evidence}:
 *     shown, never a rule by itself) · omcc ({v: 0-255, evidence}: the OMCC version the maker's ONTs present, TASKS #707) ·
 *     quirks (TASKS #735: a fact {v: [words], evidence}) · known_classes · success_classes · absent_classes · refusals ·
 *     fixed_answers · classes · ext_lengths
 *   FACT objects carry {v, evidence}: known_classes / success_classes / absent_classes ({v: [class ids]}; absent_classes —
 *     the classes the stock ONT lacks — only where no known_classes set is stated), answers, ext_lengths ({v: [{actions,
 *     result 0-9 or a list of them (absent = any; never on get_all_alarms / mib_upload: no result byte), len 1-64}...]}: an
 *     EXTENDED answer's content length per message type, the first row that matches; no persona stating them = G.988's
 *     table — omcid_persona.h, W1164). refusals: [{class, actions: [words], result (1-9, absent = omcid's own), evidence}].
 *     fixed_answers: [{class 0-65535, action, instance (0-65535; absent = every instance), mask (W1208: 1-65535, the
 *     request's attribute mask must equal it; absent = any; only set / get / get_next / get_current_data / set_table), result
 *     0-7 | 9, evidence}], <= 32:
 *     the request is answered with this result before any other path, nothing carried out — the library form of an owner's
 *     gpon.onu.persona_answer row. classes: [{class, name, evidence, creatable, attrs: [{n 1-16 ascending, name, size 1-255,
 *     access R | RW | RWS, table}…] (0-16 of them: an empty list = a class with no OLT-readable attribute, the G-010G-R's
 *     ME 40), get_values: [{n, hex <= 4 bytes}], defaults: [{n, hex = the attribute's size}], access: [{n, access}], absent:
 *     [n…], present: [n…], refuse: [{n, min, max, result, olt}]}] — a class omcid models takes only `defaults`, `access`
 *     (TASKS #735), `absent` (TASKS #736), `present` (TASKS #748) and `refuse` (W1164: the VALUES the OEM's Set refuses):
 *     its layout is omcid's; a template device's classes are never omcid's model classes (sink_classes instead), except an
 *     entry of `access` / `absent` / `present` / `refuse` alone. A class fact applies from the device, else from the stack
 *     unless the device answers by its own rule (omcid_persona_class_fact); so do quirks (omcid_persona_quirk).
 *   THE ACTION WORDS are the ledger's (omcid_asked.c omcid_asked_action_name; ../common/omng_prof_rows.h's eight for a fixed
 *     answer): create delete set get get_next get_current_data test set_table, and for refusals / ext_lengths also
 *     get_all_alarms mib_upload mib_reset start_download download_section end_download activate_image commit_image
 *     synchronize_time reboot.
 *   EVIDENCE (W1189 §1.4 R6): a stack fact must name it; a device fact without one has the device's. A device that can only
 *     be chosen by name (no match list, evidence provisional, or a local profile) loads EVERY fact as applied: the owner's
 *     pick is the consent. A stack and an automatic device apply the facts of evidence model | maker; a `provisional` fact
 *     of theirs is loaded whole into the entry's HELD twin (struct omcid_persona.held: the same members, never read by an
 *     answer rule) and named in provisional[] — the resolver applies it on the owner's word (gpon.onu.persona_fact, the
 *     device chosen by name).
 *
 * LOCAL PROFILES: every x_<name>.json of the local directory (OMCID_LIB_LOCAL_DIR, through the caller's lister), in name
 * order, at most OMCID_LIB_LOCAL_MAX, each at most OMCID_LIB_LOCAL_TEXT_MAX: {"format": 3, "device": {…}} — one DEVICE whose
 * name is the file's (x_<name>), its template beside it as x_<name>.ini and named by `mib`. Its evidence is forced
 * provisional (never automatic), it names a shipped stack or none, it is listed after the shipped devices. A file that does
 * not load disables ONLY itself: the library loads without it and names it (struct omcid_library.local[]: file, error).
 * omcid_library_check_profile checks ONE such document — or an export document (W1189 §1.7: "kind": "export", the template
 * inline as device.mib_text) — by the same rules, nothing installed.
 *
 * FAILURE (one sentence each, omcid.json persona.library): a shipped library that does not load -> no persona at all (the
 * default policy answers, said); a local profile that does not load -> the library without it, said.
 * THE CACHE: a reload whose files are byte-identical gives the SAME library (the configuration copies keep pointers into
 * it). The shipped text is parsed once per content, a local profile once per content; a library that holds a local profile
 * is its own array of entries. The daemon hands the libraries its live configurations hold to omcid_library_keep after each
 * refresh: every other one but the current is freed, and with it each parsed text no library left points into — an install
 * / remove cycle repeats without a bound.
 */
#ifndef OMCID_LIBRARY_H
#define OMCID_LIBRARY_H
#include "omcid.h"
#include "omcid_persona.h"

#define OMCID_LIB_SHIPPED   "/usr/share/omci-ng/personas.json"
#define OMCID_LIB_TEMPLATES "/usr/share/omci-ng/persona/"
#define OMCID_LIB_LOCAL_DIR "/etc/omci-ng/profiles/"
#define OMCID_LIB_DOC       "/var/run/omci-ng/library.json"   /* W1189 §1.5: the picker's list (omcid_profile_library_render) */
#define OMCID_LIB_TEXT_MAX  (192u * 1024u)    /* the shipped library's text (build/personas.json: under 60 KB) */
#define OMCID_LIB_TMPL_MAX  (32u * 1024u)     /* one template's text (fgw6.ini: 9 KB) */
#define OMCID_LIB_DEV_MAX   516u              /* devices, the local ones included: 512 shipped (87 in 2026-11; W1229 raised it
                                                 from 188 so the chooser's "hundreds" is not refused here first) */
#define OMCID_LIB_STK_MAX   64u
#define OMCID_LIB_LOCAL_MAX 4u                /* local profiles loaded */
#define OMCID_LIB_LOCAL_TEXT_MAX (64u * 1024u)   /* one local profile's text */
#define OMCID_LIB_LOCAL_SHOWN 8u              /* local files the library names (the loaded ones and the first refused) */
#define OMCID_LIB_DOC_MAX   ((OMCID_LIB_DEV_MAX + OMCID_LIB_STK_MAX) * 512u)   /* library.json's writer buffer: 512 B an entry
                                                 (the shipped library renders ~350; omcid_test_resolve.c pins the average) */

/* the reader of a file: its text into buf (at most cap - 1 bytes, NUL-terminated), the length, or -errno (-ENOENT = absent,
 * -EFBIG = larger than cap - 1) */
typedef long (*omcid_lib_read_fn)(void *user, const char *path, char *buf, u32 cap);
/* the lister of a directory: its entries' names into names, each NUL-terminated, one after the other (no order asked); the
 * bytes written, or -errno (-ENOENT = no such directory, -EFBIG = the names do not fit cap) */
typedef long (*omcid_lib_list_fn)(void *user, const char *dir, char *names, u32 cap);

/* one file of the local directory the library read (or refused to) */
struct omcid_lib_local {
	char file[40];                  /* its name ("x_myont.json") */
	char name[28];                  /* the device it holds ("" = it did not load) */
	bool loaded;
	char error[160];                /* why it is not in the library ("" = it is) */
};

struct omcid_library {
	struct omcid_persona *p;        /* devices first (ndev of them: the shipped ones, then the local ones), then the stacks */
	u32 n, ndev;
	bool loaded;                    /* false: no persona (the shipped file did not load, or none was read) */
	char error[192];                /* why the shipped library did not load ("" = it did) */
	struct omcid_lib_local local[OMCID_LIB_LOCAL_SHOWN];
	u32 nlocal;                     /* entries of local[] */
	u32 local_more;                 /* files of the local directory past the ones local[] names (never read) */
	u8 key[32];                     /* the content key: SHA-256 over what the library was read from */
};

/* THE loader (the daemon, its check mode and the tests — the only one, W1218): the shipped library at shipped_path and the
 * templates from tmpl_dir, read through rd; the local profiles of local_dir through ls and rd (ls or local_dir NULL = none).
 * Each text is parsed once per content (the cache), the library is reused when nothing changed, and it is made current;
 * returns the current library (the previous one when an allocation failed) */
const struct omcid_library *omcid_library_refresh(const char *shipped_path, const char *tmpl_dir, const char *local_dir,
						  omcid_lib_read_fn rd, omcid_lib_list_fn ls, void *user);
const struct omcid_library *omcid_library_current(void);
/* THE CACHE's sweep (the daemon, after each refresh): live[0..n) = the libraries its live configurations hold (struct
 * omcid_cfg.lib of each; NULL entries skipped). Every library omcid_library_refresh gave that is neither current nor one of
 * them is freed, and each parsed text no library left holds. */
void omcid_library_keep(const struct omcid_library *const *live, u32 n);
/* what the cache holds now: the libraries; *texts (may be NULL) = the parsed texts (the shipped library's and each local
 * profile's) — the tests' and the daemon's view of the sweep */
u32 omcid_library_cached(u32 *texts);
/* ONE profile document checked by the loader's rules against lib's shipped entries, nothing kept or installed: a local
 * profile ({"format": 3, "device": {…}}) with its template text tmpl (NULL = none: the device names no `mib`), or an export
 * document ("kind": "export": its own members beside, the template inline as device.mib_text). true = a local profile of
 * that device would load; res (may be NULL): name = the device's, error = why not. file = the name it would be installed
 * under (NULL = the device's name + ".json") */
bool omcid_library_check_profile(const struct omcid_library *lib, const char *file, const char *text, u32 len,
				 const char *tmpl, u32 tlen, struct omcid_lib_local *res);
/* the persona of that name in the current library (a device or a stack), else NULL */
const struct omcid_persona *omcid_library_find(const char *name);
/* the quirk words (../common/omng_prof_rows.h, in its order) — word i and its OMCID_PQ_* bit (*bit, may be NULL); NULL past
 * the last (the status document names a persona's quirks with them) */
const char *omcid_library_quirk_word(u32 i, u32 *bit);
/* W1208: the i-th word of a device's `evidence_from` (firmware, recording) and its OMCID_PEF_* bit; NULL past the last */
const char *omcid_library_evfrom_word(u32 i, u32 *bit);

#endif
