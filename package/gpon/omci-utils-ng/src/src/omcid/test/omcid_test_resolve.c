/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test_resolve.c — TASKS #734 (W1189 §1.4, package C2): THE RESOLVER IN FORCE — one test per rule R0-R7 of
 * omcid_profile.h, the owner's change rows at their sites, the export's fold. Every test is named t_persona_resolve_*:
 * OMCID_TEST_ONLY=t_persona runs them with the persona tests (make test-omcid-persona), and every check says "persona resolve"
 * (the mutants' group, cli_mutants.py).
 *
 *   t_persona_resolve_r0      the resolved profile is part of the configuration (copied with it); the owner's rows never
 *                             reach the library or its cache
 *   t_persona_resolve_r1      the base: a name, generic, auto (an automatic device only), a name the library lacks
 *   t_persona_resolve_r2      the stack: the owner's option -> the base's own -> the serial's maker code -> none
 *   t_persona_resolve_r3      every scalar, layer by layer: the owner's option -> the base -> the stack -> the module (the label
 *                             values, the software versions, the OMCC version, the TM option, the padding, the card identity,
 *                             the IOP mask, the answer rule, the Dying Gasp rule); a refused owner's value falls to the next
 *   t_persona_resolve_r4      the shape's one source: a named template (the base stays in force, its sinks do not), the base's
 *                             own, the module's (the one the base names, the automatic one by the base's port type)
 *   t_persona_resolve_r5      the answer facts and the owner's rows AT THEIR SITES, through the real dispatcher: a quirk row, a
 *                             class row, an attribute row, an answer row before every other path (then the library's fixed
 *                             answers), the ledger's `owner` kind; a refused row costs no other
 *   t_persona_resolve_r6      evidence: an automatic base and every stack hold a provisional fact back, a base chosen by name
 *                             applies it, a +row applies it, a -row sets any fact aside; how each fact row is judged
 *   t_persona_resolve_r7      credentials, delivery and hardware never resolve from a profile
 *   t_persona_resolve_notjones  the tester's configuration (PTIN / GR241AG, persona fgw6) and a hand-edit change row, each as
 *                             the OLT reads it (Get of ONU-G / ONU2-G / ME 7 through the dispatcher)
 *   t_persona_resolve_export  the export folds every change into ONE device entry THE loader takes, and that entry — the shipped
 *                             one gone, only the credentials left — resolves to the key it was made from
 *   t_persona_resolve_library the library document (library.json): every device and stack, the row grammar's words; a local
 *                             profile's entry is its name and label alone (on the host with OMCID_STATUS_JSON: the fixture
 *                             `make test-omcid-status` hands status_check.py)
 */
#include "omcid_test.h"
#include "omcid_config.h"
#include "omcid_profile.h"
#include "omcid_persona.h"
#include "omcid_library.h"
#include "omcid_asked.h"
#include "omcid_oltreq.h"
#include "omcid_svc.h"
#include "omcid_equip.h"
#include "omcid_table.h"
#include "omcid_rbjson.h"
#include "omcid_ubusapi.h"
#include "../common/omng_prof_rows.h"
#include "../common/profile_fields.h"
#include "omcid_reload.h"            /* W1230: choosing a kept copy, by the reload's own plan */
#include "json/json.h"
#include "str/str.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if !defined(__mips__)
#include <sys/stat.h>
#endif

/* ------------------------------------------------------------------------------------------------ a configuration */
struct rkv { const char *k, *v; };
static const struct rkv *g_uci, *g_env;
static long r_uci(void *user, const char *path, char *out, u32 cap)
{
	(void)user;
	for (const struct rkv *p = g_uci; p && p->k; p++)
		if (str_eq(p->k, path))
			return (long)strlcpy(out, p->v, cap);
	return -1;
}
static int r_env(void *user, const char *name, char *out, u32 cap)
{
	(void)user;
	for (const struct rkv *p = g_env; p && p->k; p++)
		if (str_eq(p->k, name)) {
			strlcpy(out, p->v, cap);
			return 0;
		}
	return -16;
}
static bool r_file(void *user, const char *path)
{
	(void)user;
	return !strncmp(path, "/etc/mibs/", 10);
}
static void rv(struct omcid_cfg *c, const struct rkv *uci, const struct rkv *env)
{
	struct omcid_cfg_io io = { NULL, r_uci, r_env, r_file, NULL };
	g_uci = uci;
	g_env = env;
	omcid_cfg_resolve(c, 0, &io);
}
static bool has_word(const struct omcid_cfg *c, const char *o, const char *v)
{
	for (int i = 0; i + 1 < c->argc; i++)
		if (str_eq(c->argv[i], o) && str_eq(c->argv[i + 1], v))
			return true;
	return false;
}
#define END { NULL, NULL }

/* ------------------------------------------------------------------------------------------------ a small library
 * dv: an AUTOMATIC device (TEST / DEV…) with every scalar a base can give, facts of evidence model and PROVISIONAL ones (held);
 * dm: names a module template and its slot / IP hosts; du: names the VEIP port type (prx126); dt: a template device (the
 * FGW6's template) with a sink and a router point; sx: a stack with a maker fact, provisional ones and a provisional OMCC
 * version; sy: a stack with a maker OMCC version */
static const char LIB[] =
	"{'format': 3, 'devices': ["
	"{'name': 'dv', 'label': 'Dev', 'evidence': 'model', 'match': [{'vendor_id': 'TEST', 'equipment_id_prefix': 'DEV'}], "
	"'stack': 'sx', 'label_values': {'vendor_id': 'TEST', 'equipment_id': 'DEVMODEL', 'ont_version': 'DV1', 'sw_version': "
	"'SW-A', 'sw_version2': 'SW-B'}, 'omcc': 150, 'tm_option': 2, 'ident_pad': 'space', 'cp_hw_ver_sync': '1', 'iop_mask': 5, "
	"'dying_gasp': false, 'quirks': ['ani_g_test_any_select'], "
	"'refusals': [{'class': 300, 'actions': ['get'], 'result': 3}, {'class': 301, 'actions': ['get'], 'result': 3, 'evidence': "
	"'provisional'}], "
	"'fixed_answers': [{'class': 310, 'action': 'get', 'result': 6}, {'class': 311, 'action': 'get', 'result': 6, 'evidence': "
	"'provisional'}, {'class': 312, 'action': 'set', 'result': 2}, {'class': 312, 'action': 'set', 'mask': 128, 'result': 0}], "
	"'evidence_from': ['recording'], "
	"'absent_classes': {'v': [320], 'evidence': 'provisional'}}, "
	"{'name': 'dm', 'label': 'Dev module template', 'module_mib': 'data_1v_8q.ini', 'pon_slot': 7, 'ip_hosts': 3}, "
	"{'name': 'du', 'label': 'Dev veip', 'uni_type': 'veip', 'veip_layout': 'prx126'}, "
	"{'name': 'dt', 'label': 'Dev template', 'evidence': 'model', 'match': [{'vendor_id': 'TEST', 'equipment_id_prefix': 'TPL'}], "
	"'mib': 'fgw6.ini', 'accept': 'promiscuous', 'sink_classes': [329], 'router_point': 11, "
	"'classes': [{'class': 65400, 'name': 'Vendor class', 'attrs': [{'n': 1, 'size': 2, 'access': 'RW'}]}]}"
	"], 'stacks': ["
	"{'name': 'sx', 'label': 'SX', 'maker': 'MX', 'stack': 'sx stack', 'prefixes': ['SXSX'], "
	"'omcc': {'v': 133, 'evidence': 'provisional'}, 'quirks': {'v': ['unknown_class_4'], 'evidence': 'maker'}, "
	"'known_classes': {'v': [11, 256, 257, 263], 'evidence': 'provisional'}, "
	"'fixed_answers': [{'class': 330, 'action': 'get', 'result': 2, 'evidence': 'maker'}]}, "
	"{'name': 'sy', 'label': 'SY', 'maker': 'MY', 'stack': 'sy stack', 'prefixes': ['SYSY'], 'omcc': {'v': 129, 'evidence': "
	"'maker'}}"
	"]}";

/* the small library, current (THE loader, omcid_test_lib_load) until small_end */
static bool small_use(void)
{
	static char t[sizeof LIB];
	const struct omcid_library *l;
	memcpy(t, LIB, sizeof LIB);
	for (char *s = t; *s; s++)
		if (*s == '\'')
			*s = '"';
	omcid_test_lib_sweep();
	l = omcid_test_lib_load(t, NULL, NULL, NULL);
	if (!l || !l->loaded) {
		SAY("  persona resolve: the small library: %s\n", l ? l->error : "no memory");
		omcid_test_lib_sweep();
		return false;
	}
	return true;
}
static void small_end(void)
{
	omcid_test_lib_sweep();
}

#define ID(v, e) { "gpon.onu.vendor_id", v }, { "gpon.onu.equipment_id", e }
static const struct rkv SN_SX[] = { { "nSerial", "SXSX0000A001" }, END };
static const struct rkv SN_SY[] = { { "nSerial", "SYSY0000A001" }, END };

/* ================================================================================================ R0 */
static void t_persona_resolve_r0(void)
{
	static struct omcid_cfg a, b, c;
	static const struct rkv u0[] = { ID("PTIN", "GR141IG"), END };
	static const struct rkv u1[] = { ID("PTIN", "GR141IG"), { "gpon.onu.persona_quirk", "+unknown_class_4 -cp_type_any" },
					 { "gpon.onu.persona_answer", "257.get=6 65300.set.3=0" },
					 { "gpon.onu.persona_attr", "278.3=rw" }, { "gpon.onu.persona_class", "336=absent" },
					 { "gpon.onu.persona_fact", "-stack.quirks" }, END };
	const struct omcid_library *lib = omcid_library_current();
	u32 texts0 = 0, texts1 = 0, n0 = omcid_library_cached(&texts0), n1;
	rv(&a, u0, NULL);
	rv(&b, u1, NULL);
	n1 = omcid_library_cached(&texts1);
	expect(a.lib == lib && b.lib == lib && a.prof.base == b.prof.base && n0 == n1 && texts0 == texts1,
	       "persona resolve R0: the owner's rows never reach the library — the same library, the same cache, the same device "
	       "entry with and without them");
	expect(b.prof.nanswer == 2 && b.prof.nattr == 1 && b.prof.ncls == 1 && (b.prof.quirks & OMCID_PQ_UNKNOWN_CLASS_4) &&
	       !(b.prof.quirks & OMCID_PQ_CP_TYPE_ANY) && !a.prof.nanswer && (a.prof.quirks & OMCID_PQ_CP_TYPE_ANY) &&
	       !str_eq(a.prof.key, b.prof.key) && !str_eq(a.prof.model_key, b.prof.model_key) &&
	       str_eq(a.prof.base_key, b.prof.base_key),
	       "persona resolve R0: the rows are in the configuration's own profile (the parsed rows, the quirks in force, the keys); "
	       "the base's key is the library entry's");
	omcid_cfg_copy(&c, &b);
	expect(!memcmp(&c.prof, &b.prof, sizeof c.prof) && c.prof.base == b.prof.base && str_eq(c.prof.key, b.prof.key) &&
	       str_eq(c.persona_rows[OMNG_PROW_ANSWER], "257.get=6 65300.set.3=0") && sizeof(struct omcid_profile) < 8192u,
	       "persona resolve R0: the profile is a fixed-size part of struct omcid_cfg, copied with it");
}
OMCID_UTEST(t_persona_resolve_r0);

/* ================================================================================================ R1 */
static void t_persona_resolve_r1(void)
{
	static struct omcid_cfg c;
	static const struct rkv by_id[] = { ID("TEST", "DEVMODEL-X"), END };
	static const struct rkv named[] = { ID("TEST", "DEVMODEL-X"), { "gpon.onu.persona", "du" }, END };
	static const struct rkv generic[] = { ID("TEST", "DEVMODEL-X"), { "gpon.onu.persona", "generic" }, END };
	static const struct rkv autow[] = { ID("TEST", "DEVMODEL-X"), { "gpon.onu.persona", "auto" }, END };
	static const struct rkv nomatch[] = { ID("TEST", "OTHER"), END };
	static const struct rkv lacks[] = { ID("TEST", "DEVMODEL-X"), { "gpon.onu.persona", "fgw6" }, { "gpon.onu.tm_option", "0" }, END };
	if (!small_use())
		return;
	rv(&c, by_id, NULL);
	expect(c.prof.base && str_eq(c.prof.base->name, "dv") && c.prof.base_by == OMCID_BASE_IDENTITY && c.prof.matched == c.prof.base &&
	       c.prof.idmatch == 1, "persona resolve R1: empty -> the automatic device the identity names");
	rv(&c, autow, NULL);
	expect(c.prof.base && str_eq(c.prof.base->name, "dv") && c.prof.base_by == OMCID_BASE_IDENTITY,
	       "persona resolve R1: auto is the automatic choice");
	rv(&c, named, NULL);
	expect(c.prof.base && str_eq(c.prof.base->name, "du") && c.prof.base_by == OMCID_BASE_OWNER && c.prof.matched &&
	       str_eq(c.prof.matched->name, "dv") && c.prof.idmatch == -1,
	       "persona resolve R1: a device's name -> that device, whatever the identity names");   /* (du names no identity) */
	rv(&c, generic, NULL);
	expect(!c.prof.base && c.prof.generic && c.prof.base_by == OMCID_BASE_OWNER, "persona resolve R1: generic -> no device");
	rv(&c, nomatch, NULL);
	expect(!c.prof.base && c.prof.base_by == OMCID_BASE_NONE && !c.prof.matched, "persona resolve R1: an identity no device "
	       "names -> none");
	rv(&c, lacks, NULL);
	expect(c.prof.base_bad && c.prof.base && str_eq(c.prof.base->name, "dv") && c.prof.base_by == OMCID_BASE_IDENTITY &&
	       c.id.tm == 0, "persona resolve R1: a name the library lacks is refused and named; the automatic choice runs and no "
	       "other value is lost");
	small_end();
}
OMCID_UTEST(t_persona_resolve_r1);

/* ================================================================================================ R2 */
static void t_persona_resolve_r2(void)
{
	static struct omcid_cfg c;
	static const struct rkv dev[] = { ID("TEST", "DEVMODEL"), END };
	static const struct rkv own[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona_stack", "sy" }, END };
	static const struct rkv bad[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona_stack", "nostack" }, END };
	static const struct rkv nodev[] = { ID("TEST", "OTHER"), END };
	static const struct rkv nodev_own[] = { ID("TEST", "OTHER"), { "gpon.onu.persona_stack", "sx" }, END };
	static const struct rkv du[] = { { "gpon.onu.persona", "du" }, END };
	if (!small_use())
		return;
	rv(&c, own, SN_SX);
	expect(c.prof.stack && str_eq(c.prof.stack->name, "sy") && c.prof.stack_by == OMCID_STK_OWNER && !c.prof.stack_bad,
	       "persona resolve R2: the owner's persona_stack comes first (over the base's own and the serial's)");
	rv(&c, dev, SN_SY);
	expect(c.prof.stack && str_eq(c.prof.stack->name, "sx") && c.prof.stack_by == OMCID_STK_DEVICE && str_eq(c.serial_prefix, "SYSY"),
	       "persona resolve R2: then the base's own stack (over the serial's maker code)");
	rv(&c, nodev, SN_SY);
	expect(c.prof.stack && str_eq(c.prof.stack->name, "sy") && c.prof.stack_by == OMCID_STK_SERIAL,
	       "persona resolve R2: then the stack of the serial's maker code");
	rv(&c, du, SN_SY);
	expect(c.prof.base && !c.prof.base->stack_name && c.prof.stack && str_eq(c.prof.stack->name, "sy") &&
	       c.prof.stack_by == OMCID_STK_SERIAL, "persona resolve R2: a base that names no stack leaves it to the serial");
	rv(&c, nodev, NULL);
	expect(!c.prof.stack && c.prof.stack_by == OMCID_STK_NONE, "persona resolve R2: no serial known -> no stack");
	rv(&c, nodev_own, NULL);
	expect(c.prof.stack && str_eq(c.prof.stack->name, "sx") && c.prof.stack_by == OMCID_STK_OWNER,
	       "persona resolve R2: the owner names a stack with no device and no serial");
	rv(&c, bad, SN_SY);
	expect(c.prof.stack_bad && c.prof.stack && str_eq(c.prof.stack->name, "sx") && c.prof.stack_by == OMCID_STK_DEVICE,
	       "persona resolve R2: a name that is no stack of the library is refused and named; the next layer applies");
	small_end();
}
OMCID_UTEST(t_persona_resolve_r2);

/* ================================================================================================ R3 */
static void t_persona_resolve_r3(void)
{
	static struct omcid_cfg c;
	/* the base alone (chosen by name, nothing typed) */
	static const struct rkv base[] = { { "gpon.onu.persona", "dv" }, END };
	/* the owner over the base, field by field */
	static const struct rkv own[] = { { "gpon.onu.persona", "dv" }, ID("OWNR", "OWNEQUIP"), { "gpon.onu.ont_version", "OV9" },
					  { "gpon.onu.omcid_version", "OSW0" }, { "gpon.onu.omcid_version2", "OSW1" },
					  { "gpon.onu.omcc_version", "162" }, { "gpon.onu.tm_option", "0" }, { "gpon.onu.ident_pad", "nul" },
					  { "gpon.onu.cp_hw_ver_sync", "0" }, { "gpon.onu.omci_iop_mask", "9" },
					  { "gpon.onu.persona_accept", "strict" }, { "gpon.onu.persona_dying_gasp", "1" }, END };
	/* owner's values the fields refuse: each falls to the base's */
	static const struct rkv refused[] = { { "gpon.onu.persona", "dv" }, ID("TOOLONG", "AN-EQUIPMENT-ID-OF-MORE-THAN-20"),
					      { "gpon.onu.omcid_version", "\\0X" }, { "gpon.onu.omcc_version", "999" },
					      { "gpon.onu.tm_option", "7" }, { "gpon.onu.ident_pad", "tabs" },
					      { "gpon.onu.cp_hw_ver_sync", "maybe" }, { "gpon.onu.omci_iop_mask", "0x" },
					      { "gpon.onu.persona_accept", "lenient" }, { "gpon.onu.persona_dying_gasp", "yes" }, END };
	static const struct rkv none[] = { ID("TEST", "OTHER"), END };
	static const struct rkv typed_sw[] = { { "gpon.onu.omcid_version", "V5R019" }, END };
	static const struct rkv sw1_only[] = { { "gpon.onu.persona", "dv" }, { "gpon.onu.omcid_version", "OSW0" }, END };
	static const struct rkv cc4[] = { { "gpon.onu.persona", "dv" }, { "gpon.onu.ont_version", "CC4.A" }, END };
	static const struct rkv stk_omcc[] = { ID("TEST", "OTHER"), { "gpon.onu.persona_fact", "+stack.omcc" }, END };
	if (!small_use())
		return;

	rv(&c, base, NULL);
	expect(c.id.vendor_src == OMCID_ID_CONFIG && !memcmp(c.id.vendor, "TEST", 4) && c.prof.from[OMCID_PV_VENDOR] == OMCID_BY_DEVICE &&
	       c.id.equip_pad && !memcmp(c.id.equip, "DEVMODEL            ", 20) && c.prof.from[OMCID_PV_EQUIP] == OMCID_BY_DEVICE &&
	       c.id.version_set && !memcmp(c.id.version, "DV1           ", 14) && c.prof.from[OMCID_PV_VERSION] == OMCID_BY_DEVICE,
	       "persona resolve R3 label: a pinned base with empty identity options presents the base's samples (vendor id, "
	       "equipment id, ONT version — padded by the base's own ident_pad)");
	expect(c.id.sw_set[0] && !memcmp(c.id.sw[0], "SW-A          ", 14) && c.id.sw_set[1] && !memcmp(c.id.sw[1], "SW-B          ", 14) &&
	       c.prof.from[OMCID_PV_SW0] == OMCID_BY_DEVICE && c.prof.from[OMCID_PV_SW1] == OMCID_BY_DEVICE,
	       "persona resolve R3 label: ... and the base's software versions on ME 7's two instances");
	expect(c.id.omcc == 150 && c.prof.from[OMCID_PV_OMCC] == OMCID_BY_DEVICE && has_word(&c, "-o", "160") && c.id.tm == 2 &&
	       c.prof.from[OMCID_PV_TM] == OMCID_BY_DEVICE && c.id.pad_space && c.prof.from[OMCID_PV_PAD] == OMCID_BY_DEVICE &&
	       c.id.me6 == OMCID_ME6_VERSION && c.prof.from[OMCID_PV_CARD] == OMCID_BY_DEVICE && c.id.me6_version_set &&
	       !memcmp(c.id.me6_version, "DV1\0", 4) && has_word(&c, "-i", "5") && c.prof.from[OMCID_PV_IOP] == OMCID_BY_DEVICE &&
	       c.iop_src == OMCID_SRC_PERSONA,
	       "persona resolve R3 model: the base's OMCC version (presented; omcid runs 160), TM option, padding, card identity "
	       "(every circuit pack: the ONT version in force) and IOP mask (the one omcid runs)");
	expect(c.prof.accept == OMCID_PA_DEFAULT && c.prof.accept_from == OMCID_BY_MODULE && !c.prof.dying_gasp &&
	       c.prof.dying_gasp_from == OMCID_BY_DEVICE,
	       "persona resolve R3 model: the answer rule the module's (the base states none), the Dying Gasp rule the base's");

	rv(&c, own, NULL);
	expect(!memcmp(c.id.vendor, "OWNR", 4) && c.prof.from[OMCID_PV_VENDOR] == OMCID_BY_OWNER && !c.id.equip_pad &&
	       !memcmp(c.id.equip, "OWNEQUIP\0", 9) && c.prof.from[OMCID_PV_EQUIP] == OMCID_BY_OWNER &&
	       !memcmp(c.id.version, "OV9\0", 4) && c.prof.from[OMCID_PV_VERSION] == OMCID_BY_OWNER &&
	       !memcmp(c.id.sw[0], "OSW0\0", 5) && !memcmp(c.id.sw[1], "OSW1\0", 5) && c.prof.from[OMCID_PV_SW0] == OMCID_BY_OWNER &&
	       c.prof.from[OMCID_PV_SW1] == OMCID_BY_OWNER,
	       "persona resolve R3 label: the owner's option comes before the base's sample, field by field");
	expect(c.id.omcc == -1 && has_word(&c, "-o", "162") && c.prof.from[OMCID_PV_OMCC] == OMCID_BY_OWNER && c.id.tm == 0 &&
	       c.prof.from[OMCID_PV_TM] == OMCID_BY_OWNER && !c.id.pad_space && c.prof.from[OMCID_PV_PAD] == OMCID_BY_OWNER &&
	       c.id.me6 == OMCID_ME6_OFF && !c.id.me6_version_set && c.prof.from[OMCID_PV_CARD] == OMCID_BY_OWNER &&
	       has_word(&c, "-i", "9") && c.prof.from[OMCID_PV_IOP] == OMCID_BY_OWNER && c.iop_src == OMCID_SRC_UCI,
	       "persona resolve R3 model: the owner's OMCC version, TM option, padding nul, card identity 0 (a valid 0 is the "
	       "owner's value, over the base's 1) and IOP mask come before the base's");
	expect(c.prof.accept == OMCID_PA_STRICT && c.prof.accept_from == OMCID_BY_OWNER && c.prof.dying_gasp &&
	       c.prof.dying_gasp_from == OMCID_BY_OWNER,
	       "persona resolve R3 model: the owner's answer rule and Dying Gasp rule come before the base's");

	rv(&c, refused, NULL);
	expect(c.prof.label_bad[OMCID_PV_VENDOR] && !memcmp(c.id.vendor, "TEST", 4) && c.prof.from[OMCID_PV_VENDOR] == OMCID_BY_DEVICE &&
	       c.prof.label_bad[OMCID_PV_SW0] && !memcmp(c.id.sw[0], "SW-A", 4) && c.prof.from[OMCID_PV_SW0] == OMCID_BY_DEVICE &&
	       c.omcc_bad && c.id.omcc == 150 && c.id.tm == 2 && c.id.pad_space && c.id.me6 == OMCID_ME6_VERSION &&
	       c.iop_bad_uci && has_word(&c, "-i", "5") && c.prof.accept == OMCID_PA_DEFAULT && !c.prof.dying_gasp &&
	       c.prof.dying_gasp_from == OMCID_BY_DEVICE,
	       "persona resolve R3: a refused owner's value is named and the next layer applies — the base's, for every field");

	rv(&c, none, NULL);
	expect(c.id.vendor_src == OMCID_ID_CONFIG && c.prof.from[OMCID_PV_VENDOR] == OMCID_BY_OWNER && !c.id.version_set &&
	       c.prof.from[OMCID_PV_VERSION] == OMCID_BY_MODULE && !c.id.sw_set[0] && c.id.omcc == -1 && c.id.tm == -1 &&
	       !c.id.pad_space && c.id.me6 == OMCID_ME6_OFF && has_word(&c, "-i", "0") && c.prof.dying_gasp &&
	       c.prof.dying_gasp_from == OMCID_BY_MODULE && c.prof.from[OMCID_PV_OMCC] == OMCID_BY_MODULE,
	       "persona resolve R3: with no base and no stack every value the owner does not give is the module's own");
	rv(&c, typed_sw, NULL);
	expect(c.id.sw_set[0] && c.id.sw_set[1] && !memcmp(c.id.sw[1], "V5R019\0", 7) && c.prof.from[OMCID_PV_SW1] == OMCID_BY_OWNER,
	       "persona resolve R3 label: a typed software version applies (no switch beside it), on both images");
	rv(&c, sw1_only, NULL);
	expect(!memcmp(c.id.sw[0], "OSW0", 4) && !memcmp(c.id.sw[1], "OSW0", 4) && c.prof.from[OMCID_PV_SW1] == OMCID_BY_OWNER,
	       "persona resolve R3 label: the owner's image-0 version is image 1's too unless image 1 has its own (over the "
	       "base's second sample)");
	rv(&c, cc4, NULL);
	expect(c.id.me6 == OMCID_ME6_VERSION && !c.id.me6_version_set && !memcmp(c.id.version, "CC4.A", 5),
	       "persona resolve R3 card identity: mode 1 leaves the circuit packs alone when the ONT version in force is the text "
	       "CC4.A");
	/* the stack layer: its OMCC version where neither the owner nor the base gives one */
	rv(&c, none, SN_SY);
	expect(c.id.omcc == 129 && c.prof.from[OMCID_PV_OMCC] == OMCID_BY_STACK, "persona resolve R3: then the stack's (its OMCC "
	       "version of evidence maker)");
	rv(&c, none, SN_SX);
	expect(c.id.omcc == -1 && c.prof.from[OMCID_PV_OMCC] == OMCID_BY_MODULE, "persona resolve R3 / R6: a stack's provisional "
	       "OMCC version is held back: the module's");
	rv(&c, stk_omcc, SN_SX);
	expect(c.id.omcc == 133 && c.prof.from[OMCID_PV_OMCC] == OMCID_BY_STACK && c.prof.rows[OMNG_PROW_FACT].state[0] == OMCID_CS_APPLIED,
	       "persona resolve R3 / R6: ... applied by the owner's row +stack.omcc");
	small_end();
}
OMCID_UTEST(t_persona_resolve_r3);

/* ================================================================================================ R4 */
static void t_persona_resolve_r4(void)
{
	static struct omcid_cfg c;
	static const struct rkv own_tpl[] = { ID("TEST", "TPLX"), END };
	static const struct rkv named[] = { ID("TEST", "TPLX"), { "gpon.onu.mib_file", "custom.ini" }, { "gpon.onu.pon_slot", "9" },
					    { "gpon.onu.ip_hosts", "4" }, { "gpon.onu.uni_type", "veip" }, END };
	static const struct rkv dm[] = { { "gpon.onu.persona", "dm" }, END };
	static const struct rkv dm_own[] = { { "gpon.onu.persona", "dm" }, { "gpon.onu.pon_slot", "2" }, { "gpon.onu.uni_type", "pptp" }, END };
	static const struct rkv dm_named[] = { { "gpon.onu.persona", "dm" }, { "gpon.onu.mib_file", "custom.ini" }, END };
	static const struct rkv du[] = { { "gpon.onu.persona", "du" }, END };
	static const struct rkv du_own[] = { { "gpon.onu.persona", "du" }, { "gpon.onu.uni_type", "pptp" }, END };
	struct omcid_profile was;
	const struct me_class *k;
	bool had = omcid_profile_get() != NULL;
	if (had)
		was = *omcid_profile_get();
	if (!small_use())
		return;
	/* (b) the base's own template */
	rv(&c, own_tpl, NULL);
	omcid_profile_set(&c.prof);
	expect(c.prof.base && str_eq(c.prof.base->name, "dt") && str_eq(c.tmpl, "persona:dt") && c.tmpl_src == OMCID_SRC_PERSONA &&
	       c.prof.shape_from == OMCID_BY_DEVICE && c.prof.shape_device && c.xf.slot < 0 && !c.xf.ip_hosts &&
	       omcid_persona_sink(329) && omcid_persona_router() == 11 && omcid_persona_shape_in_force() &&
	       (k = omcid_persona_class(65400)) != NULL && k->class_id == 65400,
	       "persona resolve R4 (b): the base's own template — no transform; its sinks, its router point and its own classes apply");
	/* (a) a template the owner names: the SHAPE only is replaced */
	rv(&c, named, NULL);
	omcid_profile_set(&c.prof);
	expect(c.prof.base && str_eq(c.prof.base->name, "dt") && str_eq(c.tmpl, "/etc/mibs/custom.ini") && c.tmpl_src == OMCID_SRC_UCI &&
	       c.prof.shape_from == OMCID_BY_OWNER && !c.prof.shape_device && c.xf.slot == 9 && c.xf.ip_hosts == 4 && !c.xf.prx126 &&
	       c.prof.accept == OMCID_PA_PROMISC && omcid_persona_accept() == OMCID_PA_PROMISC,
	       "persona resolve R4 (a): a named template replaces the shape — with the owner's slot and IP hosts — and the base "
	       "stays in force (its answer rule)");
	expect(!omcid_persona_sink(329) && omcid_persona_router() == 0 && !omcid_persona_shape_in_force() &&
	       c.prof.why[OMCID_PSRC_DEV][OMCID_PF_SINK] == OMCID_PW_SHAPE && c.prof.why[OMCID_PSRC_DEV][OMCID_PF_ROUTER] == OMCID_PW_SHAPE &&
	       (k = omcid_persona_class(65400)) != NULL && k->class_id == 65400 && omcid_persona_class_at(0) == k &&
	       !omcid_persona_class_at(1),
	       "persona resolve R4 (a): the base's shape-bound facts — its sinks, its router point — do not apply under a named "
	       "template; its own classes still register");
	/* (c) the module's template: the one the base names, with the base's slot / IP hosts; the owner's first */
	rv(&c, dm, NULL);
	expect(str_eq(c.tmpl, "/etc/mibs/data_1v_8q.ini") && c.tmpl_src == OMCID_SRC_PERSONA && c.prof.shape_from == OMCID_BY_DEVICE &&
	       !c.prof.shape_device && c.xf.slot == 7 && c.xf.ip_hosts == 3,
	       "persona resolve R4 (c): the module's template the base names, with the base's slot and IP hosts");
	rv(&c, dm_own, NULL);
	expect(str_eq(c.tmpl, "/etc/mibs/data_1v_8q.ini") && c.xf.slot == 2 && c.xf.ip_hosts == 3,
	       "persona resolve R4 (c): the owner's slot comes before the base's (R3); the port type does not parameterise a "
	       "template the base names");
	rv(&c, dm_named, NULL);
	expect(str_eq(c.tmpl, "/etc/mibs/custom.ini") && c.prof.shape_from == OMCID_BY_OWNER && c.xf.slot < 0 && !c.xf.ip_hosts,
	       "persona resolve R4 (a) over (c): the owner's template first; the base's slot and IP hosts shape the base's "
	       "template alone");
	/* (c) the automatic template, by the port type: the owner's -> the base's -> pptp */
	rv(&c, du, NULL);
	expect(str_eq(c.tmpl, "/etc/mibs/data_1v_8q.ini") && c.tmpl_src == OMCID_SRC_AUTO && c.prof.shape_from == OMCID_BY_MODULE &&
	       c.xf.prx126 && c.xf.slot == 14, "persona resolve R4 (c): the automatic template for the base's port type (veip, "
	       "its prx126 layout)");
	rv(&c, du_own, NULL);
	expect(str_eq(c.tmpl, "/etc/mibs/data_1g_8q_us1280_ds512.ini") && !c.xf.prx126 && c.xf.slot < 0,
	       "persona resolve R4 (c): the owner's port type comes before the base's");
	omcid_profile_set(had ? &was : NULL);
	small_end();
}
OMCID_UTEST(t_persona_resolve_r4);

/* ================================================================================================ R5: the rows at their sites */
static struct omci_ctx C;
static struct mib M;
static struct cap K;
static u16 g_tci = 0x7400;
static u64 g_mono = 100;
static bool mono(void *user, u64 *s)
{
	(void)user;
	*s = g_mono;
	return true;
}

/* a MIB of the test's own under the configuration's profile (the daemon's order: the profile set, then the MIB built) */
static void fix(const struct omcid_cfg *c)
{
	static const u8 zero4[4];
	struct omcid_oltreq_hooks h;
	omcid_test_persona_set(NULL);
	omcid_test_stack_set(NULL);
	omcid_profile_set(&c->prof);
	mib_init(&M);
	cap_ctx(&C, &M, &K);
	K.fake = true;
	omcid_olt_vendor_set(zero4);
	omcid_omcc_version_set(0xa0);
	omci_tbl_clock_set(NULL);
	omcid_svc_doc_at(NULL);
	omcid_svc_init(&C);
	(void)omcid_mib_origin(&M, OMCID_ORIGIN_OLT);
	(void)mib_me_create(&M, 256, 0, NULL);
	(void)mib_me_create(&M, 257, 0, NULL);
	(void)mib_me_create(&M, 263, 0x8001, NULL);
	(void)mib_me_create(&M, 278, 0xff00, NULL);
	memset(&h, 0, sizeof h);
	h.mono_s = mono;
	omcid_oltreq_hooks_set(&h);
	omcid_asked_init(4243, NULL);
}
static void fix_done(void)
{
	omcid_ident_set(NULL);
	omcid_oltreq_hooks_set(NULL);
	omcid_test_persona_set(NULL);
	omcid_test_stack_set(NULL);
}

static struct omci_msg g_r;
static u8 g_rsp[OMCI_FRAME_MAX];
static u8 send_o(u8 origin, u8 action, u16 cls, u16 inst, const u8 *c, u32 n)
{
	u8 prev = omcid_mib_origin(&M, origin);
	int rc = xfer(&C, &M, g_tci++, action, cls, inst, c, n, g_rsp, &g_r);
	omcid_mib_origin(&M, prev);
	return rc == 0 && g_r.content_len ? g_r.content[0] : 0xff;
}
static u8 olt(u8 action, u16 cls, u16 inst, const u8 *c, u32 n) { return send_o(OMCID_ORIGIN_OLT, action, cls, inst, c, n); }
static u8 olt_get(u16 cls, u16 inst, u16 mask)
{
	u8 c[2];
	set_be16(c, mask);
	return olt(OMCI_ACT_GET, cls, inst, c, 2);
}
static const struct omcid_asked_row *arow(u16 cls, u8 action, u8 kind)
{
	const struct omcid_asked_row *r;
	for (u32 i = 0; (r = omcid_asked_row_at(i)) != NULL; i++)
		if (r->cls == cls && r->action == action && r->kind == kind)
			return r;
	return NULL;
}

static void t_persona_resolve_r5(void)
{
	static struct omcid_cfg c;
	static const struct rkv none[] = { ID("TEST", "OTHER"), END };
	const struct omcid_asked_row *r;
	const struct omcid_lib_class *lc;
	struct me *ani;
	u8 before[OMCID_ME_DATA_MAX], b[16];
	if (!small_use())
		return;

	/* ---- the quirks: (the base's when it states any or the profile answers by its own rule, else the stack's) + / - rows */
	{
		static const struct rkv dev[] = { ID("TEST", "DEVMODEL"), END };
		/* (the row that is no row comes FIRST: the rows after it must still be read) */
		static const struct rkv rows[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona_quirk", "+nosuchword +cp_type_any "
						   "-ani_g_test_any_select +ani_g_test_any_select -table_get_with_others" }, END };
		static const struct rkv stk[] = { ID("TEST", "OTHER"), END };
		static const struct rkv stk_strict[] = { ID("TEST", "OTHER"), { "gpon.onu.persona_accept", "strict" }, END };
		rv(&c, dev, SN_SX);
		expect(c.prof.quirks == OMCID_PQ_ANIG_TEST_ANY && c.prof.quirks_src == OMCID_PSRC_DEV &&
		       c.prof.why[OMCID_PSRC_STK][OMCID_PF_QUIRKS] == OMCID_PW_OWN_FACT,
		       "persona resolve R5 quirks: the base states its own: the stack's are not in force");
		rv(&c, rows, SN_SX);
		expect(c.prof.quirks == OMCID_PQ_CP_TYPE_ANY && c.prof.rows[OMNG_PROW_QUIRK].n == 5 &&
		       c.prof.rows[OMNG_PROW_QUIRK].state[0] == OMCID_CS_REFUSED && c.prof.rows[OMNG_PROW_QUIRK].why[0] == OMCID_RW_GRAMMAR &&
		       c.prof.rows[OMNG_PROW_QUIRK].state[1] == OMCID_CS_APPLIED && c.prof.rows[OMNG_PROW_QUIRK].state[2] == OMCID_CS_APPLIED &&
		       c.prof.rows[OMNG_PROW_QUIRK].state[3] == OMCID_CS_REFUSED && c.prof.rows[OMNG_PROW_QUIRK].why[3] == OMCID_RW_TWICE &&
		       c.prof.rows[OMNG_PROW_QUIRK].state[4] == OMCID_CS_SAME,
		       "persona resolve R5 quirks: a +row adds, a -row removes; a word named twice and a word that is none are "
		       "refused, a row that changes nothing is the same — and none costs another row");
		rv(&c, stk, SN_SX);
		expect(c.prof.quirks == OMCID_PQ_UNKNOWN_CLASS_4 && c.prof.quirks_src == OMCID_PSRC_STK,
		       "persona resolve R5 quirks: no base: the stack's quirks apply");
		rv(&c, stk_strict, SN_SX);
		expect(c.prof.quirks == 0 && c.prof.why[OMCID_PSRC_STK][OMCID_PF_QUIRKS] == OMCID_PW_OWNER_RULE &&
		       !omcid_prof_on(&c.prof, OMCID_PF_FIXED, OMCID_PSRC_STK) && omcid_prof_own_rule(&c.prof),
		       "persona resolve R5: a profile that answers by its own rule (the owner's persona_accept strict) shuts the "
		       "stack's quirks and facts out");
	}
	/* ---- a class row: through the dispatcher (the quirk unknown_class_4 answers 4 for a class outside the set) */
	{
		static const struct rkv rows[] = { ID("TEST", "OTHER"), { "gpon.onu.persona_quirk", "+unknown_class_4" },
						   { "gpon.onu.persona_class", "257=absent 263=present 257=present" }, END };
		static const struct rkv quirk[] = { ID("TEST", "OTHER"), { "gpon.onu.persona_quirk", "+unknown_class_4" }, END };
		rv(&c, quirk, NULL);
		fix(&c);
		expect(olt_get(257, 0, 0x8000) == OMCI_MR_OK, "persona resolve R5 class: with no class set every class is the stock "
		       "ONT's (the quirk alone refuses nothing)");
		rv(&c, rows, NULL);
		fix(&c);
		expect(c.prof.ncls == 1 && c.prof.rows[OMNG_PROW_CLASS].state[0] == OMCID_CS_APPLIED &&
		       c.prof.rows[OMNG_PROW_CLASS].state[1] == OMCID_CS_SAME && c.prof.rows[OMNG_PROW_CLASS].state[2] == OMCID_CS_REFUSED &&
		       olt_get(257, 0, 0x8000) == OMCI_MR_UNKNOWN_ME && g_r.content_len >= 1 && olt_get(256, 0, 0x8000) == OMCI_MR_OK,
		       "persona resolve R5 class: CLASS=absent — the OLT's request of that class is answered 4 (the stock ONT lacks "
		       "it); a row that says what holds already is the same; a second row of the class is refused");
		fix_done();
	}
	/* ---- an attribute row: in front of omcid_persona_class_fact (ME 278's Policy, read-only in the model: Set answers 9) */
	{
		static const struct rkv rows[] = { ID("TEST", "OTHER"), { "gpon.onu.persona_attr", "278.3=rw 65400.1=rw 278.99=r 278.3=r "
						   "256.2=absent" }, END };
		const struct me *ts;
		rv(&c, none, NULL);
		fix(&c);
		set_be16(b, 0x2000);
		b[2] = 2;
		expect(olt(OMCI_ACT_SET, 278, 0xff00, b, 3) == OMCI_MR_ATTR_FAILED && !omcid_persona_class_fact(278),
		       "persona resolve R5 attr: without a row the Set of ME 278's Policy answers 9 (omcid's model: read-only)");
		rv(&c, rows, NULL);
		fix(&c);
		ts = mib_me_find(&M, 278, 0xff00);
		lc = omcid_persona_class_fact(278);
		expect(c.prof.nattr == 2 && c.prof.rows[OMNG_PROW_ATTR].state[0] == OMCID_CS_APPLIED &&
		       c.prof.rows[OMNG_PROW_ATTR].state[1] == OMCID_CS_REFUSED && c.prof.rows[OMNG_PROW_ATTR].why[1] == OMCID_RW_NO_CLASS &&
		       c.prof.rows[OMNG_PROW_ATTR].state[2] == OMCID_CS_REFUSED && c.prof.rows[OMNG_PROW_ATTR].why[2] == OMCID_RW_GRAMMAR &&
		       c.prof.rows[OMNG_PROW_ATTR].state[3] == OMCID_CS_REFUSED && c.prof.rows[OMNG_PROW_ATTR].why[3] == OMCID_RW_TWICE &&
		       c.prof.rows[OMNG_PROW_ATTR].state[4] == OMCID_CS_APPLIED,
		       "persona resolve R5 attr: a class omcid does not model, an attribute number that is none and a second row of "
		       "one attribute are refused and named — the other rows apply");
		expect(lc && (lc->wr_on & 0x2000u) && ts && olt(OMCI_ACT_SET, 278, 0xff00, b, 3) == OMCI_MR_OK && ts->data[4] == 2 &&
		       (lc = omcid_persona_class_fact(256)) != NULL && (lc->absent & 0x4000u),
		       "persona resolve R5 attr: CLASS.N=rw — the OLT's Set of that attribute is carried out; CLASS.N=absent marks the "
		       "attribute the stock ONT lacks");
		fix_done();
	}
	/* ---- an answer row: BEFORE every other path, nothing carried out; then the library's fixed answers */
	{
		static const struct rkv rows[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona_answer", "256.get=6 263.set.32769=0 "
						   "45.create=0 256.get.0=1 310.get=5 256.get=3" }, END };
		static const struct rkv dev[] = { ID("TEST", "DEVMODEL"), END };
		bool have;
		rv(&c, dev, SN_SX);
		fix(&c);
		expect(olt_get(256, 0, 0xc000) == OMCI_MR_OK && g_r.content_len > 3 && arow(256, OMCI_ACT_GET, OMCID_ASK_CARRIED_OUT),
		       "persona resolve R5 answer: without a row the ONU-G Get is the engine's (carried out)");
		expect(olt_get(310, 7, 0x8000) == OMCI_MR_DEVICE_BUSY && (r = arow(310, OMCI_ACT_GET, OMCID_ASK_AS_OEM)) && !r->row[0],
		       "persona resolve R5 answer: the base's fixed answer (fixed_answers) answers the request before any other path; "
		       "the ledger reads as_oem");
		expect(olt_get(311, 7, 0x8000) != OMCI_MR_DEVICE_BUSY, "persona resolve R5 / R6 answer: the base's provisional fixed "
		       "answer is held back (an automatic base)");
		rv(&c, rows, SN_SX);
		fix(&c);
		expect(c.prof.nanswer == 5 && c.prof.rows[OMNG_PROW_ANSWER].state[5] == OMCID_CS_REFUSED &&
		       c.prof.rows[OMNG_PROW_ANSWER].why[5] == OMCID_RW_TWICE,
		       "persona resolve R5 answer: five rows in force; a second row of one request is refused");
		expect(olt_get(256, 1, 0xc000) == OMCI_MR_DEVICE_BUSY && g_r.content_len >= 1 &&
		       (r = arow(256, OMCI_ACT_GET, OMCID_ASK_OWNER)) && str_eq(r->row, "256.get=6") && r->result == OMCI_MR_DEVICE_BUSY,
		       "persona resolve R5 answer: the OLT gets the row's result; the ledger reads answer owner with the row's text");
		expect(olt_get(256, 0, 0xc000) == OMCI_MR_PROC_ERR, "persona resolve R5 answer: the instance's own row wins over the "
		       "class-wide one");
		ani = mib_me_find(&M, 263, 0x8001);
		have = ani != NULL;
		if (have)
			memcpy(before, ani->data, sizeof before);
		memset(b, 0, sizeof b);
		set_be16(b, 0x0200);   /* attribute 7 (the SF threshold) */
		b[2] = 0x09;
		expect(have && olt(OMCI_ACT_SET, 263, 0x8001, b, 3) == OMCI_MR_OK && (ani = mib_me_find(&M, 263, 0x8001)) &&
		       !memcmp(ani->data, before, sizeof before) && arow(263, OMCI_ACT_SET, OMCID_ASK_OWNER),
		       "persona resolve R5 answer: a Set a row answers 0 changes nothing in the MIB (nothing carried out)");
		expect(olt(OMCI_ACT_CREATE, 45, 0x0001, b, 8) == OMCI_MR_OK && !mib_me_find(&M, 45, 0x0001),
		       "persona resolve R5 answer: a Create a row answers 0 creates nothing");
		expect(olt_get(310, 7, 0x8000) == OMCI_MR_UNKNOWN_ME_INST && (r = arow(310, OMCI_ACT_GET, OMCID_ASK_OWNER)) &&
		       str_eq(r->row, "310.get=5"), "persona resolve R5 answer: the owner's row comes before the base's fixed answer");
		expect(send_o(OMCID_ORIGIN_CLI, OMCI_ACT_GET, 256, 0, (const u8 *)"\xc0\x00", 2) == OMCI_MR_OK,
		       "persona resolve R5 answer: the CLI's frame is never answered by a row");
		/* ... live: the rows gone, the engine answers again — no MIB rebuild between */
		rv(&c, dev, SN_SX);
		omcid_profile_set(&c.prof);
		expect(olt_get(256, 0, 0xc000) == OMCI_MR_OK && g_r.content_len > 3,
		       "persona resolve R5 answer: the rows removed (the profile set again, no rebuild) = the engine's answer again");
		fix_done();
	}
	/* ---- W1208: a row keyed on the request's attribute MASK (exactly that mask), and the MIB data sync a write answered 0
	 * here counts (the stock ONT's own rule on this path: W1201 §2.3) — the owner's rows and the base's fixed_answers */
	{
		static const struct rkv rows[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona_answer", "281.set=2 281.set/0x0080=0 "
						   "281.get/0x8000=6 263.set.32769=6 263.set=5 263.set.32769/0x0200=4 45.delete=0 46.create=0 "
						   "47.delete=3 282.get=0" }, END };
		static const struct rkv dev[] = { ID("TEST", "DEVMODEL"), END };
		u8 s0;
		rv(&c, dev, SN_SX);
		fix(&c);
		memset(b, 0, sizeof b);
		set_be16(b, 0x0080);
		s0 = mib_data_sync_get(&M);
		expect(olt(OMCI_ACT_SET, 312, 1, b, 6) == OMCI_MR_OK && mib_data_sync_get(&M) == (u8)(s0 + 1u) &&
		       (r = arow(312, OMCI_ACT_SET, OMCID_ASK_AS_OEM)) && r->result == OMCI_MR_OK,
		       "persona resolve R5 answer mask: the base's row of mask 0x0080 answers a Set of that mask 0, nothing carried out, "
		       "counted in the MIB data sync (as_oem)");
		set_be16(b, 0x00c0);
		s0 = mib_data_sync_get(&M);
		expect(olt(OMCI_ACT_SET, 312, 1, b, 6) == OMCI_MR_NOT_SUPPORTED && mib_data_sync_get(&M) == s0,
		       "persona resolve R5 answer mask: a Set whose mask holds 0x0080 among others is not that row's — the base's row "
		       "with no mask answers it (2); a refused write is not counted");
		rv(&c, rows, SN_SX);
		fix(&c);
		expect(c.prof.nanswer == 10 && c.prof.rows[OMNG_PROW_ANSWER].state[1] == OMCID_CS_APPLIED &&
		       c.prof.rows[OMNG_PROW_ANSWER].state[5] == OMCID_CS_APPLIED,
		       "persona resolve R5 answer mask: rows that differ only by their mask (or by none) are ten rows, none refused "
		       "(each row naming a mask listed AFTER its row naming none: the more specific wins whatever the order)");
		set_be16(b, 0x0080);
		s0 = mib_data_sync_get(&M);
		expect(olt(OMCI_ACT_SET, 281, 1, b, 6) == OMCI_MR_OK && mib_data_sync_get(&M) == (u8)(s0 + 1u) &&
		       (r = arow(281, OMCI_ACT_SET, OMCID_ASK_OWNER)) && str_eq(r->row, "281.set/0x0080=0"),
		       "persona resolve R5 answer mask: the owner's row 281.set/0x0080=0 answers a Set of mask 0x0080 with 0 and counts "
		       "it in the MIB data sync; the ledger reads the row's text with its mask");
		set_be16(b, 0x0040);
		s0 = mib_data_sync_get(&M);
		expect(olt(OMCI_ACT_SET, 281, 1, b, 6) == OMCI_MR_NOT_SUPPORTED && mib_data_sync_get(&M) == s0,
		       "persona resolve R5 answer mask: a Set of another mask takes the class-wide row (2), not counted");
		s0 = mib_data_sync_get(&M);
		expect(olt_get(281, 1, 0x8000) == OMCI_MR_DEVICE_BUSY && olt_get(281, 1, 0x4000) != OMCI_MR_DEVICE_BUSY &&
		       olt_get(282, 1, 0x8000) == OMCI_MR_OK && mib_data_sync_get(&M) == s0,
		       "persona resolve R5 answer mask: a Get takes the row of its mask (6), a Get of another mask not; a Get a row "
		       "answers 0 is not counted (no write)");
		set_be16(b, 0x0200);
		expect(olt(OMCI_ACT_SET, 263, 0x8001, b, 3) == 4,
		       "persona resolve R5 answer mask: the instance's own row naming the mask wins over the instance's row naming none "
		       "and the class-wide one");
		set_be16(b, 0x0100);
		expect(olt(OMCI_ACT_SET, 263, 0x8001, b, 3) == 6 && olt(OMCI_ACT_SET, 263, 0x8002, b, 3) == 5,
		       "persona resolve R5 answer mask: another mask takes the instance's row naming none, another instance the "
		       "class-wide row");
		s0 = mib_data_sync_get(&M);
		memset(b, 0, sizeof b);
		expect(olt(OMCI_ACT_DELETE, 45, 1, NULL, 0) == OMCI_MR_OK && olt(OMCI_ACT_CREATE, 46, 1, b, 8) == OMCI_MR_OK &&
		       mib_data_sync_get(&M) == (u8)(s0 + 2u) && !mib_me_find(&M, 46, 1),
		       "persona resolve R5 answer sync: a Delete and a Create a row answers 0 count in the MIB data sync (G.988: each "
		       "successful write) — the Create still creates nothing");
		s0 = mib_data_sync_get(&M);
		expect(olt(OMCI_ACT_DELETE, 47, 1, NULL, 0) == OMCI_MR_PARAM_ERR && mib_data_sync_get(&M) == s0,
		       "persona resolve R5 answer sync: a write a row answers with an error is not counted");
		fix_done();
	}
	small_end();
}
OMCID_UTEST(t_persona_resolve_r5);

/* ================================================================================================ R6 */
static void t_persona_resolve_r6(void)
{
	static struct omcid_cfg c;
	static const struct rkv by_id[] = { ID("TEST", "DEVMODEL"), END };
	static const struct rkv by_name[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona", "dv" }, END };
	static const struct rkv plus[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona_fact", "+device.refusals +stack.known_classes "
					   "+device.quirks +device.ext_lengths +device.refusals" }, END };
	static const struct rkv minus[] = { ID("TEST", "DEVMODEL"), { "gpon.onu.persona_fact", "-device.fixed_answers -stack.quirks "
					    "-device.quirks -device.absent_classes" }, END };
	static const struct rkv nostack[] = { ID("TEST", "OTHER"), { "gpon.onu.persona_fact", "-stack.quirks +device.refusals" }, END };
	const struct omcid_persona *d, *s;
	const struct omcid_prof_rows *l;
	u8 res = 0;
	if (!small_use())
		return;
	rv(&c, by_id, NULL);
	d = c.prof.base;
	s = c.prof.stack;
	expect(d && d->held && d->nrefusals == 1 && d->held->nrefusals == 1 && d->held->nabsent == 1 && s && s->held &&
	       s->held->nknown == 4 && s->quirks_set, "persona resolve R6: the library holds the provisional facts of an automatic "
	       "device and of a stack apart (their held twins)");
	expect(omcid_prof_on(&c.prof, OMCID_PF_REFUSALS, OMCID_PSRC_DEV) && !omcid_prof_on(&c.prof, OMCID_PF_REFUSALS, OMCID_PSRC_DEV_HELD) &&
	       c.prof.why[OMCID_PSRC_DEV_HELD][OMCID_PF_REFUSALS] == OMCID_PW_PROVISIONAL &&
	       c.prof.why[OMCID_PSRC_DEV_HELD][OMCID_PF_ABSENT] == OMCID_PW_PROVISIONAL &&
	       c.prof.why[OMCID_PSRC_STK_HELD][OMCID_PF_KNOWN] == OMCID_PW_PROVISIONAL && omcid_prof_refusal(&c.prof, 300, OMCI_ACT_GET) &&
	       !omcid_prof_refusal(&c.prof, 301, OMCI_ACT_GET) && omcid_prof_known(&c.prof, 320) && omcid_prof_known(&c.prof, 999) &&
	       !omcid_prof_fixed(&c.prof, 311, OMCI_ACT_GET, 0, 0, &res, NULL),
	       "persona resolve R6: a base the identity chose and every stack apply the facts of evidence model | maker; a "
	       "provisional one is listed as held back, not in force");
	rv(&c, by_name, NULL);
	expect(c.prof.base == d && c.prof.base_by == OMCID_BASE_OWNER && omcid_prof_on(&c.prof, OMCID_PF_REFUSALS, OMCID_PSRC_DEV_HELD) &&
	       omcid_prof_refusal(&c.prof, 301, OMCI_ACT_GET) && !omcid_prof_known(&c.prof, 320) &&
	       omcid_prof_fixed(&c.prof, 311, OMCI_ACT_GET, 0, 0, &res, NULL) && res == 6 &&
	       !omcid_prof_on(&c.prof, OMCID_PF_KNOWN, OMCID_PSRC_STK_HELD),
	       "persona resolve R6: a base the owner chose BY NAME applies every fact it carries (the pick is the consent); the "
	       "stack's provisional facts stay held");
	rv(&c, plus, NULL);
	l = &c.prof.rows[OMNG_PROW_FACT];
	expect(l->n == 5 && l->state[0] == OMCID_CS_APPLIED && l->state[1] == OMCID_CS_APPLIED && l->state[2] == OMCID_CS_SAME &&
	       l->why[2] == OMCID_RW_NOT_HELD && l->state[3] == OMCID_CS_UNUSED && l->why[3] == OMCID_RW_NOT_STATED &&
	       l->state[4] == OMCID_CS_REFUSED && l->why[4] == OMCID_RW_TWICE,
	       "persona resolve R6 rows: +SCOPE.FACT applies a held fact; one that is not held is the same, one nobody states "
	       "unused, a fact named twice refused");
	expect(omcid_prof_refusal(&c.prof, 301, OMCI_ACT_GET) && omcid_prof_on(&c.prof, OMCID_PF_KNOWN, OMCID_PSRC_STK_HELD) &&
	       omcid_prof_known(&c.prof, 256) && !omcid_prof_known(&c.prof, 999) &&
	       !omcid_prof_on(&c.prof, OMCID_PF_ABSENT, OMCID_PSRC_DEV_HELD) && !omcid_prof_fixed(&c.prof, 311, OMCI_ACT_GET, 0, 0, &res, NULL),
	       "persona resolve R6 rows: the facts the rows name apply (the base's held refusal, the stack's held class set) — "
	       "the others stay held");
	rv(&c, minus, NULL);
	l = &c.prof.rows[OMNG_PROW_FACT];
	expect(l->n == 4 && l->state[0] == OMCID_CS_APPLIED && l->state[1] == OMCID_CS_APPLIED && l->state[2] == OMCID_CS_APPLIED &&
	       l->state[3] == OMCID_CS_SAME && c.prof.why[OMCID_PSRC_DEV][OMCID_PF_FIXED] == OMCID_PW_ASIDE &&
	       !omcid_prof_fixed(&c.prof, 310, OMCI_ACT_GET, 0, 0, &res, NULL) && c.prof.quirks == 0 &&
	       c.prof.why[OMCID_PSRC_STK][OMCID_PF_QUIRKS] == OMCID_PW_ASIDE && c.prof.why[OMCID_PSRC_DEV][OMCID_PF_QUIRKS] == OMCID_PW_ASIDE &&
	       omcid_prof_fixed(&c.prof, 330, OMCI_ACT_GET, 0, 0, &res, NULL) && res == 2,
	       "persona resolve R6 rows: -SCOPE.FACT sets any fact aside (the base's fixed answers, both quirk lists); a held fact "
	       "set aside is the same already; the stack's other facts stay");
	rv(&c, nostack, NULL);
	l = &c.prof.rows[OMNG_PROW_FACT];
	expect(l->n == 2 && l->state[0] == OMCID_CS_UNUSED && l->state[1] == OMCID_CS_UNUSED,
	       "persona resolve R6 rows: a row for a scope that is not in force (no stack, no base) is unused");
	/* the fact words a row may name are the kinds the document lists (ONE vocabulary) */
	{
		const char *const *w = omng_prow_fact_words();
		u32 n = 0, ok = 0;
		for (; w[n]; n++)
			for (u8 k = 0; k < OMCID_PF__N; k++)
				ok += str_eq(w[n], omcid_persona_fact_name(k));
		expect(n == 9 && ok == 8 && str_eq(w[8], "omcc"), "persona resolve R6 rows: every fact word is a fact kind of the "
		       "document (and omcc, the OMCC version)");
	}
	small_end();
}
OMCID_UTEST(t_persona_resolve_r6);

/* ================================================================================================ R7 */
static void t_persona_resolve_r7(void)
{
	static struct omcid_cfg a, b;
	static const struct rkv cred[] = { { "gpon.onu.nSerial", "PTIN0000A001" }, { "gpon.onu.omci_loid", "LOID1" },
					   { "gpon.onu.omci_lpwd", "PW1" }, { "gpon.onu.uvlan", "100" }, { "gpon.onu.tvlan", "10:20" },
					   { "gpon.onu.mgmt_vlan", "4000" }, { "gpon.onu.mc_vlan", "12" }, END };
	const struct omcid_library *lib = omcid_library_current();
	bool same = true;
	u32 never = 0;
	rv(&a, cred, NULL);
	for (u32 i = 0; i < lib->ndev; i++) {
		struct rkv u[ARRAY_LEN(cred) + 1];
		memcpy(u, cred, sizeof cred);
		u[ARRAY_LEN(cred) - 1] = (struct rkv){ "gpon.onu.persona", lib->p[i].name };
		u[ARRAY_LEN(cred)] = (struct rkv)END;
		rv(&b, u, NULL);
		same = same && b.prof.base == &lib->p[i] && !memcmp(b.id.cred, a.id.cred, sizeof a.id.cred) &&
		       !memcmp(b.id.cred_src, a.id.cred_src, sizeof a.id.cred_src) && str_eq(b.serial_prefix, a.serial_prefix) &&
		       str_eq(b.uvlan, a.uvlan) && str_eq(b.tvlan, a.tvlan) && str_eq(b.mgmt_vlan, a.mgmt_vlan) &&
		       str_eq(b.mc_vlan, a.mc_vlan) && !memcmp(&b.intent, &a.intent, sizeof a.intent) && b.intent_rc == a.intent_rc;
	}
	expect(same && lib->ndev >= 87 && a.id.cred_src[0] == OMCID_CRED_CONFIG,
	       "persona resolve R7: with every device of the library as the base the credentials (the serial's maker code, the "
	       "LOID pair) and the delivery (uvlan, tvlan, mgmt_vlan, mc_vlan: the local intent) are the configuration's own");
	for (u32 i = 0; i < PROFILE_FIELDS_N; i++) {
		const struct profile_field *f = &PROFILE_FIELDS[i];
		if (str_eq(f->pclass, "credential") || str_eq(f->pclass, "delivery") || str_eq(f->pclass, "hardware"))
			never += !f->lib_device && !f->lib_stack && !f->exported;
	}
	expect(never == 17, "persona resolve R7: no credential, delivery or hardware row of PROFILE_FIELDS names a library field or "
	       "is exported");
}
OMCID_UTEST(t_persona_resolve_r7);

/* ================================================================================================ the tester's configuration */
static void t_persona_resolve_notjones(void)
{
	/* TASKS #759: PTIN / GR241AG, gpon.onu.persona fgw6, an ONT version typed (the report's values are the tester's: these are
	 * stand-ins of the same shape) */
	static struct omcid_cfg c;
	static const struct rkv nj[] = { ID("PTIN", "GR241AG"), { "gpon.onu.ont_version", "3FE56557AAAA" },
					 { "gpon.onu.persona", "fgw6" }, END };
	static const struct rkv nj_row[] = { ID("PTIN", "GR241AG"), { "gpon.onu.ont_version", "3FE56557AAAA" },
					     { "gpon.onu.persona", "fgw6" }, { "gpon.onu.tm_option", "2" },
					     { "gpon.onu.persona_answer", "65296.get=4" }, END };
	static const struct rkv sn[] = { { "nSerial", "PTIN0000A001" }, END };
	const struct omcid_persona *f = omcid_persona_find("fgw6");
	const struct me *g;
	rv(&c, nj, sn);
	expect(f && c.prof.base == f && c.prof.base_by == OMCID_BASE_OWNER && c.prof.idmatch == 0 && c.prof.shape_device &&
	       str_eq(c.tmpl, "persona:fgw6") && c.prof.stack && str_eq(c.prof.stack->name, "broadcom") &&
	       c.prof.accept == OMCID_PA_PROMISC && c.id.omcc == 134 && c.id.tm == 1,
	       "persona resolve notjones: base fgw6 by the owner's pick over a GR241AG identity — its template, its stack, its "
	       "answer rule, OMCC 134 and TM option 1 presented");
	if (!f || c.prof.base != f)
		return;
	/* what the OLT reads: the FGW6's MIB built under the profile, the identity applied as the daemon applies it */
	omcid_test_persona_set(NULL);
	omcid_profile_set(&c.prof);
	omcid_ident_set(&c.id);
	if (!omcid_test_cli_env_text(f->mib, f->mib_len, 160u)) {
		expect(false, "persona resolve notjones: the FGW6's MIB builds under the profile");
		omcid_ident_set(NULL);
		omcid_test_persona_set(NULL);
		return;
	}
	g = mib_me_find(omcid_test_cli_mib(), 256, 0);
	expect(g && !memcmp(g->data, "PTIN", 4) && !memcmp(g->data + 4, "3FE56557AAAA\0\0", 14) && g->data[26] == 1,
	       "persona resolve notjones: ONU-G as the OLT reads it — vendor PTIN, the owner's ONT version, TM option 1 (the base's)");
	g = mib_me_find(omcid_test_cli_mib(), 257, 0);
	expect(g && !memcmp(g->data, "GR241AG\0", 8), "persona resolve notjones: ONU2-G's equipment id is the owner's GR241AG (over "
	       "the base's sample GR141IG)");
	omcid_test_cli_env_end();
	/* a hand edit: one scalar and one answer row, each reaching the OLT-visible value it should */
	rv(&c, nj_row, sn);
	omcid_profile_set(&c.prof);
	omcid_ident_set(&c.id);
	if (omcid_test_cli_env_text(f->mib, f->mib_len, 160u)) {
		struct omci_msg r;
		u8 rsp[OMCI_FRAME_MAX], b[2];
		u8 prev = omcid_mib_origin(omcid_test_cli_mib(), OMCID_ORIGIN_OLT);
		g = mib_me_find(omcid_test_cli_mib(), 256, 0);
		set_be16(b, 0x8000);
		expect(g && g->data[26] == 2 && c.prof.from[OMCID_PV_TM] == OMCID_BY_OWNER &&
		       xfer(omcid_test_cli_ctx(), omcid_test_cli_mib(), 0x7a01, OMCI_ACT_GET, 65296, 0, b, 2, rsp, &r) == 0 &&
		       r.content_len >= 1 && r.content[0] == OMCI_MR_UNKNOWN_ME,
		       "persona resolve notjones: a hand edit reaches the OLT — the TM option typed (2) is ONU-G's attribute 4, and the "
		       "answer row 65296.get=4 answers the OLT's Get of that class 4");
		(void)omcid_mib_origin(omcid_test_cli_mib(), prev);
		omcid_test_cli_env_end();
	}
	omcid_ident_set(NULL);
	omcid_test_persona_set(NULL);
}
OMCID_UTEST(t_persona_resolve_notjones);

/* ================================================================================================ the export's fold */
/* a memory directory of local profiles: one profile (x_<name>.json) and its template (x_<name>.ini) */
#define XDIR "XLOCAL/"
static char g_xjson[OMCID_LIB_LOCAL_TEXT_MAX], g_xini[OMCID_LIB_TMPL_MAX], g_xname[40];
static bool g_xhas_ini;
static long x_read(void *user, const char *path, char *buf, u32 cap)
{
	const char *t = NULL;
	size_t n;
	if (strncmp(path, XDIR, sizeof XDIR - 1))
		return omcid_test_lib_read(user, path, buf, cap);
	if (!strncmp(path + sizeof XDIR - 1, g_xname, strlen(g_xname)) && str_eq(path + sizeof XDIR - 1 + strlen(g_xname), ".json"))
		t = g_xjson;
	else if (g_xhas_ini && !strncmp(path + sizeof XDIR - 1, g_xname, strlen(g_xname)) &&
		 str_eq(path + sizeof XDIR - 1 + strlen(g_xname), ".ini"))
		t = g_xini;
	if (!t)
		return -ENOENT;
	n = strlen(t);
	if (n >= cap)
		return -EFBIG;
	memcpy(buf, t, n + 1);
	return (long)n;
}
static long x_list(void *user, const char *dir, char *names, u32 cap)
{
	int n;
	(void)user;
	if (!str_eq(dir, XDIR))
		return -ENOENT;
	n = snprintf(names, cap, "%s.json", g_xname);
	if (n < 0 || (u32)n + 1u > cap)
		return -EFBIG;
	return (long)n + 1;
}

/* the export's `device` as a local profile file: {"format": 3, "device": {…}} — its inline template (mib_text) taken out into
 * g_xini and named by `mib` (what the installer does). tmpl = the base's own template text (what mib_text must decode to) */
static bool to_local(const char *exp, const char *tmpl)
{
	struct jv doc, dev, nm, mt;
	strbuf sb;
	const char *q;
	if (!jv_strict(exp, (u32)strlen(exp), 16, true, &doc) || !jv_get(doc, "device", &dev) || !jv_get(dev, "name", &nm) ||
	    !jv_str(nm, g_xname, sizeof g_xname))
		return false;
	g_xhas_ini = jv_get(dev, "mib_text", &mt);
	sb_init(&sb, g_xjson, sizeof g_xjson);
	sb_puts(&sb, "{\"format\": 3, \"device\": ");
	if (!g_xhas_ini) {
		sb_putn(&sb, dev.p, dev.n);
	} else {
		/* "mib_text":"…" -> "mib":"x_<name>.ini" (the member's own bytes cut out of the object's text) */
		q = mt.p;
		while (q > dev.p && *q != ':')
			q--;
		while (q > dev.p && q[-1] != ',' && q[-1] != '{')
			q--;
		sb_putn(&sb, dev.p, (u32)(q - dev.p));
		sb_printf(&sb, "\"mib\":\"%s.ini\"", g_xname);
		sb_putn(&sb, mt.p + mt.n, (u32)(dev.p + dev.n - (mt.p + mt.n)));
		strlcpy(g_xini, tmpl ? tmpl : "", sizeof g_xini);
	}
	sb_putc(&sb, '}');
	return sb_ok(&sb);
}

/* the library document's entry of the local profile g_xname in l: its name and its label, nothing of what it holds (the
 * profile is its owner's: W1189 §1.5) */
static u32 g_local_seen, g_local_bare;
static void local_entry(const struct omcid_library *l)
{
	static char buf[131072];
	static const char bare[] = ",\"oem\":null,\"evidence\":null,\"evidence_from\":null,\"lines\":0,\"operators\":[],\"stack\":null,\"template\":false,"
				   "\"auto\":false,\"local\":true,\"label_values\":null,\"router_advice\":false}";
	struct omcid_rbjson j;
	char head[96];
	const char *e;
	strbuf sb;
	sb_init(&sb, buf, sizeof buf);
	sb_putc(&sb, '{');
	omcid_profile_library_render(omcid_rbjson_init(&j, &sb, false), l);
	sb_putc(&sb, '}');
	snprintf(head, sizeof head, "{\"name\":\"%s\",\"label\":", g_xname);
	e = sb_ok(&sb) ? strstr(buf, head) : NULL;
	g_local_seen++;
	if (e && (e = strstr(e, ",\"oem\":")) != NULL && !strncmp(e, bare, sizeof bare - 1))
		g_local_bare++;
	else
		SAY("  persona resolve library: the local entry of %s: %.300s\n", g_xname, e ? e : "(not listed)");
}

static u32 g_keep_n, g_keep_rereg;   /* W1230: the round trips that chose the kept copy, and how many of them re-registered */
/* the fixpoint of ONE configuration (W1189 §5 T1, in the small): resolve -> export -> THE loader takes the export -> the
 * export's device installed as a local profile, the configuration reduced to its credentials + persona = that profile +
 * persona_fact = the export's stack rows -> resolve: the keys are the ones the export was made from */
static bool roundtrip(const char *what, const struct rkv *uci, const struct rkv *env)
{
	static struct omcid_cfg a, b;
	static char exp[262144], wrap[262144 + 64], rows[512];
	const struct omcid_library *base = omcid_library_current(), *l;
	struct omcid_lib_local res;
	struct rkv u2[3];
	struct jv doc, sr, x;
	struct jit it;
	strbuf sb;
	char why[200] = "", t[200];
	bool ok;
	rv(&a, uci, env);
	sb_init(&sb, exp, sizeof exp);
	if (omcid_profile_export(&a, &sb, why, sizeof why) != 0) {
		SAY("  persona resolve export (%s): refused: %s\n", what, why);
		return false;
	}
	/* THE loader takes it as an export document */
	snprintf(wrap, sizeof wrap, "{\"format\": 3, \"kind\": \"export\", %s", exp + 1);
	memset(&res, 0, sizeof res);
	ok = omcid_library_check_profile(base, NULL, wrap, (u32)strlen(wrap), NULL, 0, &res);
	if (!ok) {
		SAY("  persona resolve export (%s): the loader refuses the export: %s\n  %.600s\n", what, res.error, exp);
		return false;
	}
	/* ... and as an installed local profile, the shipped entry not chosen any more */
	if (!to_local(exp, a.prof.base && a.prof.shape_device ? a.prof.base->mib : NULL))
		return false;
	l = omcid_test_lib_load(NULL, XDIR, x_read, x_list);   /* (THE loader; the tests' library current again below) */
	omcid_test_lib_base();
	if (!l || !l->loaded || l->nlocal != 1 || !l->local[0].loaded) {
		SAY("  persona resolve export (%s): the local profile does not load: %s\n", what, l && l->nlocal ? l->local[0].error :
		    l ? l->error : "no memory");
		omcid_test_lib_sweep();
		return false;
	}
	rows[0] = 0;
	if (jv_strict(exp, (u32)strlen(exp), 16, true, &doc) && jv_get(doc, "stack_rows", &sr) && jit_start(sr, &it))
		while (jit_next(&it, NULL, &x)) {
			char one[48];
			if (jv_str(x, one, sizeof one)) {
				if (rows[0])
					strlcat(rows, " ", sizeof rows);
				strlcat(rows, one, sizeof rows);
			}
		}
	local_entry(l);
	u2[0] = (struct rkv){ "gpon.onu.persona", g_xname };
	u2[1] = (struct rkv){ "gpon.onu.persona_fact", rows };
	u2[2] = (struct rkv)END;
	ok = omcid_test_lib_load(NULL, XDIR, x_read, x_list) == l;   /* the same files: the same library, current */
	rv(&b, u2, env);
	omcid_test_lib_base();
	ok = ok && b.prof.base && b.prof.base->local && str_eq(b.prof.key, a.prof.key) && str_eq(b.prof.model_key, a.prof.model_key);
	snprintf(t, sizeof t, "persona resolve export: %s — the export, installed as a local profile with the credentials alone, "
		 "resolves to the key it was made from", what);
	expect(ok, t);
	if (!ok)
		SAY("  key %s -> %s, model_key %s -> %s, base %s\n  %.1500s\n", a.prof.key, b.prof.key, a.prof.model_key, b.prof.model_key,
		    b.prof.base ? b.prof.base->name : "(none)", exp);
	/* W1230: CHOOSING THE KEPT COPY (the profile builder's Keep, then the chooser) is the import plan's writes over the module's
	 * configuration (src/profile/pf_doc.c pf_plan: the base = the local profile, every model / family / change option unset, the
	 * export's stack rows, the OMCC version it RUNS set again; the label options kept). Does the reload re-register for it? The
	 * reload's own plan between a and that configuration — the same comparison a Save & Apply's reload makes */
	if (ok) {
		static const char *const LABELS[] = { "gpon.onu.vendor_id", "gpon.onu.equipment_id", "gpon.onu.ont_version",
						      "gpon.onu.omcid_version", "gpon.onu.omcid_version2" };
		static struct omcid_cfg c3;
		static struct rkv u3[12];
		static char omcc[16];
		struct omcid_opts ao, bo;
		struct omcid_rl_plan pl;
		char *av[OMCID_CFG_ARGV_MAX + 1], rs[200];
		struct jv chs, ch;
		u32 n3 = 0;
		for (const struct rkv *q = uci; q && q->k; q++)
			for (u32 i = 0; i < ARRAY_LEN(LABELS); i++)
				if (str_eq(q->k, LABELS[i]) && n3 < 8u)
					u3[n3++] = *q;
		omcc[0] = 0;
		if (jv_get(doc, "changes", &chs) && jit_start(chs, &it))
			while (jit_next(&it, NULL, &ch)) {
				char fld[16];
				if (jv_get_str(ch, "field", fld, sizeof fld) && str_eq(fld, "omcc"))
					(void)jv_get_str(ch, "to", omcc, sizeof omcc);
			}
		if (omcc[0])
			u3[n3++] = (struct rkv){ "gpon.onu.omcc_version", omcc };
		u3[n3++] = (struct rkv){ "gpon.onu.persona", g_xname };
		u3[n3++] = (struct rkv){ "gpon.onu.persona_fact", rows };
		u3[n3] = (struct rkv)END;
		(void)omcid_test_lib_load(NULL, XDIR, x_read, x_list);
		rv(&c3, u3, env);
		av[0] = (char *)"omcid";
		for (int i = 0; i < a.argc; i++)
			av[i + 1] = (char *)a.argv[i];
		(void)omcid_opts_parse(&ao, a.argc + 1, av, NULL);
		for (int i = 0; i < c3.argc; i++)
			av[i + 1] = (char *)c3.argv[i];
		(void)omcid_opts_parse(&bo, c3.argc + 1, av, NULL);
		omcid_rl_plan(&pl, &a, &ao, &c3, &bo);
		omcid_rl_reasons(&pl, rs, sizeof rs);
		omcid_test_lib_base();
		g_keep_n++;
		g_keep_rereg += pl.n != 0;
		SAY("  persona resolve keep: %s — choosing the kept copy: %s (re-registers for: %s; key %s)\n", what,
		    pl.n ? "RE-REGISTERS" : "no re-registration", rs, str_eq(c3.prof.key, a.prof.key) ? "equal" : "DIFFERS");
	}
	omcid_test_lib_sweep();
	return ok;
}

static void t_persona_resolve_export(void)
{
	static const struct rkv sn_ptin[] = { { "nSerial", "PTIN0000A001" }, END }, sn_alcl[] = { { "nSerial", "ALCL0000C003" }, END };
	static const struct rkv sn_hwtc[] = { { "nSerial", "HWTC0000B002" }, END }, sn_zteg[] = { { "nSerial", "ZTEG0000D004" }, END };
	static const struct rkv fgw6[] = { ID("PTIN", "GR141IG"), END };
	static const struct rkv g010[] = { ID("ALCL", "G-010G-R"), END };
	static const struct rkv f601[] = { ID("ZTEG", "F601"), END };
	static const struct rkv own[] = { { "gpon.onu.persona", "ma5671a_own" }, END };
	static const struct rkv gr241[] = { ID("PTIN", "GR241AG"), { "gpon.onu.persona", "gr241" }, END };
	static const struct rkv label[] = { { "gpon.onu.persona", "hwtc_hg8240h" }, END };
	static const struct rkv stack_only[] = { ID("HWTC", "HG8010H"), END };
	static const struct rkv nothing[] = { END };
	/* one row of each kind, a typed value of each label, over a template device */
	static const struct rkv fgw6_rows[] = { ID("PTIN", "GR141IG"), { "gpon.onu.ont_version", "OWNVERSION" },
						{ "gpon.onu.omcid_version", "OWNSW" }, { "gpon.onu.tm_option", "2" },
						{ "gpon.onu.persona_quirk", "+unknown_class_4 -cp_type_any" },
						{ "gpon.onu.persona_answer", "257.get=6 65300.set.3=0" },
						{ "gpon.onu.persona_attr", "278.3=rw 256.2=absent" },
						{ "gpon.onu.persona_class", "336=absent" },
						{ "gpon.onu.persona_dying_gasp", "0" }, END };
	static const struct rkv g010_rows[] = { ID("ALCL", "G-010G-R"), { "gpon.onu.persona_quirk", "-absent_instance_5" },
						{ "gpon.onu.persona_class", "336=present 256=absent" },
						{ "gpon.onu.persona_attr", "263.2=r" }, { "gpon.onu.persona_accept", "strict" },
						{ "gpon.onu.persona_fact", "+stack.ext_lengths" }, END };
	static const struct rkv hw_rows[] = { ID("HWTC", "HG8010H"), { "gpon.onu.persona_fact", "-stack.refusals -stack.quirks" },
					      { "gpon.onu.persona_class", "999=present" }, { "gpon.onu.persona_attr", "278.3=r" },
					      { "gpon.onu.omcc_version", "162" }, END };
	static const struct rkv veip[] = { { "gpon.onu.uni_type", "veip" }, { "gpon.onu.veip_layout", "prx126" },
					   { "gpon.onu.ip_hosts", "3" }, { "gpon.onu.ident_pad", "space" }, ID("ABCD", "MY-EQUIP"),
					   { "gpon.onu.cp_hw_ver_sync", "all" }, { "gpon.onu.ont_version", "V9" },
					   { "gpon.onu.omci_iop_mask", "16" }, END };
	static const struct rkv named[] = { ID("ZTEG", "F601"), { "gpon.onu.mib_file", "custom.ini" }, { "gpon.onu.pon_slot", "5" }, END };
	u32 ok = 0;
	ok += roundtrip("the FGW6 by its identity", fgw6, sn_ptin);
	ok += roundtrip("the G-010G-R by its identity", g010, sn_alcl);
	ok += roundtrip("the ZTE F601 by its identity", f601, sn_zteg);
	ok += roundtrip("the MA5671A's own firmware by name", own, sn_hwtc);
	ok += roundtrip("the GR241 by name", gr241, sn_ptin);
	ok += roundtrip("a label device by name", label, sn_hwtc);
	ok += roundtrip("a stack-only identity (the Huawei stack)", stack_only, sn_hwtc);
	ok += roundtrip("no device, no stack, nothing typed", nothing, NULL);
	ok += roundtrip("the FGW6 with typed label values and a row of each kind", fgw6_rows, sn_ptin);
	ok += roundtrip("the G-010G-R with rows, the owner's answer rule and a stack fact switched on", g010_rows, sn_alcl);
	ok += roundtrip("the Huawei stack with stack facts set aside and rows over its facts", hw_rows, sn_hwtc);
	ok += roundtrip("the module's VEIP template with its options and an identity typed", veip, NULL);
	ok += roundtrip("an answer device under a named module template", named, sn_zteg);
	expect(ok == 13, "persona resolve export: every configuration above round-trips");
	/* W1230 (OMCID-FIX(own template by its text)): choosing the kept copy — the installed export with the import plan's writes —
	 * re-registers for none of them: the profile is the same, and a template device's own template is compared by its text */
	expect(g_keep_n == 13 && g_keep_rereg == 0, "persona resolve keep: choosing the kept copy of the profile in force re-registers "
	       "for no configuration above (a template device's own template under another name is the same template)");
	expect(g_local_seen == 13 && g_local_bare == 13,
	       "persona resolve library: a local profile's entry lists its name and its label only — no stack, no template flag, "
	       "no label value, no advice (what it holds is its owner's)");
	/* the document's members, and what it never carries */
	{
		static struct omcid_cfg c;
		static char exp[262144];
		static const struct rkv cred[] = { ID("PTIN", "GR141IG"), { "gpon.onu.nSerial", "PTIN12345678" },
						   { "gpon.onu.omci_loid", "SECRETLOID" }, { "gpon.onu.omci_lpwd", "SECRETPW" },
						   { "gpon.onu.uvlan", "100" }, { "gpon.onu.ont_version", "OWNVERSION" },
						   { "gpon.onu.persona_quirk", "+unknown_class_4" },
						   { "gpon.onu.persona_fact", "+stack.answers -stack.quirks" }, END };
		struct jv doc, v;
		strbuf sb;
		char why[160] = "", t[64];
		rv(&c, cred, NULL);
		sb_init(&sb, exp, sizeof exp);
		expect(omcid_profile_export(&c, &sb, why, sizeof why) == 0 && jv_strict(exp, (u32)sb.len, 16, true, &doc) &&
		       jv_count(doc) == 4 && jv_get(doc, "device", &v) && jv_get(doc, "based_on", &v) && jv_get(doc, "changes", &v) &&
		       jv_get(doc, "stack_rows", &v),
		       "persona resolve export: one JSON object of exactly four members — device, based_on, changes, stack_rows");
		expect(jv_get_str(doc, "device.name", t, sizeof t) && str_eq(t, "x_fgw6") && jv_get_str(doc, "device.evidence", t, sizeof t) &&
		       str_eq(t, "provisional") && jv_get_str(doc, "device.stack", t, sizeof t) && str_eq(t, "broadcom") &&
		       jv_get_str(doc, "based_on.name", t, sizeof t) && str_eq(t, "fgw6") && jv_get_str(doc, "based_on.key", t, sizeof t) &&
		       str_eq(t, c.prof.base_key) && jv_get(doc, "device.mib_text", &v) && !jv_get(doc, "device.mib", &v) &&
		       jv_get_str(doc, "device.label_values.ont_version", t, sizeof t) && str_eq(t, "OWNVERSION"),
		       "persona resolve export: the device is named x_<base>, provisional, with its stack, its template inline "
		       "(mib_text) and the label values in force; based_on names the base and its key");
		expect(strstr(exp, "{\"field\":\"ont_version\",\"from\":\"3NTRGW1330r020\",\"to\":\"OWNVERSION\"}") &&
		       strstr(exp, "{\"field\":\"quirks\",\"row\":\"+unknown_class_4\"}") && strstr(exp, "\"stack_rows\":[]") &&
		       !strstr(exp, "12345678") && !strstr(exp, "SECRET") && !strstr(exp, "uvlan") && !strstr(exp, "\"lines\":[") &&
		       !strstr(exp, "_src\"") && !strstr(exp, "\"match\""),
		       "persona resolve export: changes list each applied change (a scalar's from / to, a row); no credential, no "
		       "delivery value, no provenance, no match list — and a stack row that is not applied is no stack row");
	}
	/* what cannot be exported is refused, nothing usable written */
	{
		static struct omcid_cfg c;
		static char exp[4096];
		strbuf sb;
		char why[160] = "";
		omcid_cfg_resolve(&c, OMCID_OPT_P, NULL);
		sb_init(&sb, exp, sizeof exp);
		expect(omcid_profile_export(&c, &sb, why, sizeof why) == -1 && strstr(why, "command line"),
		       "persona resolve export: a start from the command line has no configuration to export (refused, said)");
	}
}
OMCID_UTEST(t_persona_resolve_export);

/* ================================================================================================ the library document */
static void t_persona_resolve_library(void)
{
	static char buf[131072];
	const struct omcid_library *lib = omcid_test_library();
	struct omcid_rbjson j;
	struct jv doc, v;
	strbuf sb;
	char t[64];
	u32 ndev, nlab = 0;
	bool ok_doc;
	sb_init(&sb, buf, sizeof buf);
	sb_putc(&sb, '{');
	omcid_profile_library_render(omcid_rbjson_init(&j, &sb, false), lib);
	sb_putc(&sb, '}');
	expect(sb_ok(&sb) && jv_strict(buf, (u32)sb.len, 16, true, &doc) && jv_get(doc, "devices", &v) &&
	       (ndev = jv_count(v)) == lib->ndev && jv_get(doc, "stacks", &v) && jv_count(v) == lib->n - lib->ndev &&
	       jv_get_s64(doc, "v", -1) == 1 && !jv_get(doc, "schema", &v) && !jv_get(doc, "tool", &v),
	       "persona resolve library: the library document is a bare object — every device and every stack of the library");
	for (u32 i = 0; i < lib->ndev; i++)
		nlab += !lib->p[i].nids && !lib->p[i].mib;
	expect(nlab >= 82 && sb.len < 65536u && strstr(buf, "{\"name\":\"fgw6\",\"label\":\"MEO FGW6 (Altice Labs GR141IG)\"") &&
	       strstr(buf, "\"stack\":\"broadcom\",\"template\":true,\"auto\":true,\"local\":false,\"label_values\":{\"vendor_id\":\"PTIN\","
			   "\"equipment_id\":\"GR141IG\",\"ont_version\":\"3NTRGW1330r020\",\"sw_version\":null,\"sw_version2\":null},"
			   "\"router_advice\":true}") &&
	       strstr(buf, "{\"name\":\"gr241\"") && strstr(buf, "{\"name\":\"lantiq\"") && strstr(buf, "\"prefixes\":[\"HWTC\"]"),
	       "persona resolve library: a device's picker fields (label, stack, template, auto, local, the label values, whether it "
	       "has router advice), the label devices among them; a stack's maker codes");
	expect(jv_get(doc, "quirks", &v) && jv_count(v) == 8 && jv_get(doc, "facts", &v) && jv_count(v) == 9 &&
	       jv_get(doc, "actions", &v) && jv_count(v) == 8 && jv_get_str(doc, "actions.5", t, sizeof t) &&
	       str_eq(t, "get_current_data"), "persona resolve library: the row grammar's words (quirks, facts, actions: ONE "
	       "vocabulary)");
	if (!sb_ok(&sb) || !strstr(buf, "\"router_advice\":true}"))
		SAY("  %u bytes: %.900s\n", (unsigned)sb.len, buf);
	/* the writer's buffer (omcid_main.c lib_doc_write) holds a library at the loader's bounds whose entries are the shipped
	 * ones' average size */
	ok_doc = sb_ok(&sb) && lib->n && (u64)sb.len * (OMCID_LIB_DEV_MAX + OMCID_LIB_STK_MAX) / lib->n < OMCID_LIB_DOC_MAX;
	expect(ok_doc, "persona resolve library: the document of a library at the loader's bounds fits library.json's writer buffer");
	if (!ok_doc && lib->n)
		SAY("  library document: %u bytes, %u per entry (the writer's buffer allows %u)\n", (unsigned)sb.len,
		    (unsigned)(sb.len / lib->n), (unsigned)(OMCID_LIB_DOC_MAX / (OMCID_LIB_DEV_MAX + OMCID_LIB_STK_MAX)));
	/* the library with a local profile installed: what the profile HOLDS (its notes, its label values, its stack) is its
	 * owner's and never in the document — LIBCANARY is planted in each */
	{
#define LIBCANARY "LIBCANARY1189"   /* status_check.py also looks for its hex */
		const struct omcid_library *l;
		bool ok;
		strlcpy(g_xname, "x_fixture", sizeof g_xname);
		g_xhas_ini = false;
		snprintf(g_xjson, sizeof g_xjson, "{\"format\": 3, \"device\": {\"name\": \"x_fixture\", \"label\": \"a profile of "
			 "the owner's\", \"oem\": \"" LIBCANARY " notes\", \"stack\": \"huawei\", \"label_values\": {\"equipment_id\": \""
			 LIBCANARY "\"}}}");
		l = omcid_test_lib_load(NULL, XDIR, x_read, x_list);   /* (THE loader; the tests' library current again) */
		omcid_test_lib_base();
		ok = l && l->loaded && l->nlocal == 1 && l->local[0].loaded;
		sb_init(&sb, buf, sizeof buf);
		sb_putc(&sb, '{');
		omcid_profile_library_render(omcid_rbjson_init(&j, &sb, false), l);
		sb_puts(&sb, "}\n");
		expect(ok && sb_ok(&sb) && strstr(buf, "{\"name\":\"x_fixture\",\"label\":\"a profile of the owner's\",\"oem\":null,") &&
		       !strstr(buf, LIBCANARY) && jv_strict(buf, (u32)sb.len - 1u, 16, true, &doc) && jv_get(doc, "devices", &v) &&
		       jv_count(v) == lib->ndev + 1,
		       "persona resolve library: with a local profile installed the document lists it by name and label; nothing the "
		       "profile holds is in it");
		if (!ok)
			SAY("  the local profile does not load: %s\n", l && l->nlocal ? l->local[0].error : l ? l->error : "no memory");
#if !defined(__mips__)
		{
			const char *dir = getenv("OMCID_STATUS_JSON");
			if (dir && *dir && ok && sb_ok(&sb)) {
				char path[512];
				FILE *f;
				snprintf(path, sizeof path, "%s/library", dir);
				(void)mkdir(path, 0755);
				snprintf(path, sizeof path, "%s/library/library.json", dir);
				f = fopen(path, "wb");
				expect(f && fwrite(buf, 1, sb.len, f) == sb.len, "persona resolve library: written for status_check.py");
				if (f)
					fclose(f);
				snprintf(path, sizeof path, "%s/library/library.canaries", dir);
				f = fopen(path, "wb");
				if (f) {
					fputs(LIBCANARY "\n", f);
					fclose(f);
				}
			}
		}
#endif
		omcid_test_lib_sweep();
#undef LIBCANARY
	}
}
OMCID_UTEST(t_persona_resolve_library);
