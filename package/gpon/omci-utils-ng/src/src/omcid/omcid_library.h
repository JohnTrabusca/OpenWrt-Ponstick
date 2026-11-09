/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_library.h — THE PERSONA LIBRARY at run time (TASKS #694 / #695, W1091; the rules it feeds: omcid_persona.h). PURE tier
 * (the file reads go through the caller's reader: the daemon's io_read_file, the tests' stdio).
 *
 * WHAT: /usr/share/omci-ng/personas.json (src/presets/personas.json, format 2) + one MIB template per template device
 * (/usr/share/omci-ng/persona/<file>, src/presets/persona/) + the owner's / an agent's OVERLAY /etc/omci-ng/persona_overlay.json
 * (a delta, `omng agent try persona:<file>`). ONE LOADER (omcid_library_parse): it is the daemon's (every configuration load —
 * the start, `ubus call omcid reload`, SIGHUP), the build's validator (make test-omcid-persona: the shipped files load with no
 * error) and the unit's (`omcid --check-persona FILE`, run by the agent before it writes an overlay). There is no compiled-in
 * table (gen_persona.py / omcid_persona_tbl.c were removed with it).
 *
 * THE SCHEMA (format 2; every field typed and bounded, an unknown field refused — the fence that keeps an overlay data, never
 * code): {"format": 2, "devices": [DEVICE…], "stacks": [STACK…]} — every object may also carry "about", "note", "src" and
 * "<field>_src" texts (read by people, never by omcid).
 *   DEVICE (a stock ONT MODEL): name (a-z0-9_, <= 24) · label · oem · evidence (model | maker | provisional; default model) ·
 *     select identity (match: [{vendor_id: 4 characters, equipment_id_prefix: 1-20}…]) | use (only gpon.onu.persona or an overlay's `use` chooses
 *     it; TASKS #707: the stick's own serial chooses no device) · accept strict | promiscuous | default (default: default) · mib (a template file name beside the library:
 *     a TEMPLATE device) · ont_version (<= 14) · omcc (0-255) · tm_option (0-2) · router_point (11 | 329) · sink_classes ·
 *     me_types · quirks · classes · known_classes · success_classes · refusals · dying_gasp (TASKS #688, W1092's property: true
 *     / false, absent = true, false only with its `dying_gasp_src` — a reboot announced with a Dying_Gasp, omng_line.h)
 *   STACK (a maker's OMCI stack, chosen by the serial's maker code): name · label · maker · stack · prefixes ([4 characters…]) ·
 *     answers ({v: strict | promiscuous, evidence}: shown, never a rule by itself) · omcc ({v: 0-255, evidence}: the OMCC
 *     version the maker's ONTs present, TASKS #707) · known_classes · success_classes · refusals · classes
 *   FACT objects carry {v, evidence, src}: known_classes / success_classes ({v: [class ids]}), answers. refusals: [{class,
 *     actions: [create delete set get get_next get_current test set_table…], result (1-9, absent =
 *     omcid's own), evidence, src}]. classes: [{class, name, evidence, creatable, attrs: [{n 1-16 ascending, name, size 1-255,
 *     access R | RW | RWS, table}], get_values: [{n, hex <= 4 bytes}], defaults: [{n, hex = the attribute's size}]}] — a class
 *     omcid models takes `defaults` only (its own layout; sizes checked against it); a template device's classes are never
 *     omcid's model classes (sink_classes instead).
 *   EVIDENCE: a stack fact must name it; a device fact without one has the device's. A `provisional` fact is NOT applied (it is
 *     listed in the persona's provisional[] for the owner) unless the overlay's `apply` names the persona.
 *   OVERLAY: {"format": 2, "overlay": true, "devices": […], "stacks": […], "use": {"device": NAME | null, "stack": NAME | null},
 *     "apply": [NAME…]}. An entry whose name the library has: every field it gives REPLACES the shipped one (null removes it); a
 *     new name adds an entry (then validated as a whole one). `use` forces the device / stack in force (null: none) whatever
 *     the identity and the serial say; `apply` turns the named personas' provisional facts on.
 *
 * FAILURE (one sentence each, omcid.json persona.library): a shipped library that does not load -> no persona at all (the
 * default policy answers, said); an overlay that does not load -> the shipped library alone, said. A library is never freed:
 * a reload whose files are byte-identical to a loaded one reuses it (the configuration copies keep pointers into it), and at
 * most OMCID_LIB_KEEP distinct ones load per process — a further change is refused (the newest kept), said.
 */
#ifndef OMCID_LIBRARY_H
#define OMCID_LIBRARY_H
#include "omcid.h"
#include "omcid_persona.h"

#define OMCID_LIB_SHIPPED   "/usr/share/omci-ng/personas.json"
#define OMCID_LIB_TEMPLATES "/usr/share/omci-ng/persona/"
#define OMCID_LIB_OVERLAY   "/etc/omci-ng/persona_overlay.json"
#define OMCID_LIB_TEXT_MAX  (192u * 1024u)    /* the shipped library's text (src/presets/personas.json: under 100 KB) */
#define OMCID_LIB_OV_MAX    (32u * 1024u)     /* an overlay's text */
#define OMCID_LIB_TMPL_MAX  (32u * 1024u)     /* one template's text (fgw6.ini: 9 KB) */
#define OMCID_LIB_KEEP      8u

/* the reader of a file: its text into buf (at most cap - 1 bytes, NUL-terminated), the length, or -errno (-ENOENT = absent,
 * -EFBIG = larger than cap - 1) */
typedef long (*omcid_lib_read_fn)(void *user, const char *path, char *buf, u32 cap);

struct omcid_library {
	struct omcid_persona *p;        /* devices first (ndev of them), then the stacks */
	u32 n, ndev;
	bool loaded;                    /* false: no persona (the shipped file did not load, or none was read) */
	char error[192];                /* why the shipped library did not load ("" = it did) */
	bool ov_present, ov_applied;    /* an overlay file was there / it applied */
	char ov_error[192];             /* why it did not apply */
	char ov_sha[17];                /* the overlay's SHA-256, its first 16 hex digits ("" = none) */
	const char *ov_text;            /* the overlay as read (omcid.json persona.library.overlay.text) */
	u32 ov_len;
	const char *use_device, *use_stack;   /* the overlay's `use` (NULL = not given; "" = forced to none) */
	u8 key[32];                     /* the content key: SHA-256 over the files' texts */
};

/* parse a library: the shipped text (NULL / slen 0 = none) + an overlay text (NULL = none); templates are read through rd
 * from tmpl_dir. Never NULL (an allocation failure gives a library that did not load). The result is not current. */
const struct omcid_library *omcid_library_parse(const char *shipped, u32 slen, const char *overlay, u32 olen,
						const char *tmpl_dir, omcid_lib_read_fn rd, void *user);
/* read the three paths through rd, reuse or parse, and make it current; returns the current library */
const struct omcid_library *omcid_library_refresh(const char *shipped_path, const char *tmpl_dir, const char *overlay_path,
						  omcid_lib_read_fn rd, void *user);
const struct omcid_library *omcid_library_current(void);
/* the tests: make this one current */
void omcid_library_use(const struct omcid_library *lib);
/* free a library omcid_library_parse gave that was never made current (the check mode, the tests); a cached or the current one
 * is never freed (the call is then a no-op) */
void omcid_library_free(const struct omcid_library *lib);
/* the persona of that name in the current library (a device or a stack), else NULL */
const struct omcid_persona *omcid_library_find(const char *name);

#endif
