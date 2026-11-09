/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test_persona.c — TASKS #687 / #672 requirement (1) (W1064): the persona mechanism (omcid_persona.h) and the FGW6
 * persona (src/presets/personas.json, persona/fgw6.ini — read at run time by the loader, W1091; t_persona_library tests the loader). Every expected answer below is the FGW6's own, as the W1062 capture
 * holds it (record numbers cited); the capture itself is never read here (git-ignored, D12) — the whole recording is the
 * corpus tool's (tools/corpus/oem_answer_diff.py).
 *
 *   t_persona_match    the identity selects the persona and nothing else does (another vendor / model, a PTIN SFU, absent)
 *   t_persona_config   what the persona sets in the configuration — the template word, -o 134, the presented tm 1 — and what
 *                      wins over it (an explicit mib_file, omcc_version, tm_option); no identity = no change
 *   t_persona_mib      the FGW6 MIB: built with no "non-supported" line, the FGW6's classes and instances, the sink VEIP
 *   t_persona_answers  the FGW6's answers to the PTIN OLT's requests that omcid refused without the persona (#593-#623,
 *                      #6862), the cosmetic ones (#543, #767, #771, #521), the data sync (30 after 26 writes) and the owner's
 *                      record of what was accepted and not done; with the persona off, the same requests get omcid's own
 *                      answers (unchanged)
 */
#include "omcid_test.h"
#include "omcid_config.h"
#include "omcid_persona.h"
#include "omcid_library.h"
#include "omcid_ubusapi.h"
#include "omcid_rbjson.h"
#include "omcid_place.h"
#include "str/str.h"
#include <string.h>
#include <stdio.h>

struct pkv { const char *k, *v; };
static const struct pkv *g_uci;
static long p_uci(void *user, const char *path, char *out, u32 cap)
{
	(void)user;
	for (const struct pkv *p = g_uci; p && p->k; p++)
		if (str_eq(p->k, path))
			return (long)strlcpy(out, p->v, cap);
	return -1;
}
static int p_env(void *user, const char *name, char *out, u32 cap)
{
	(void)user; (void)name; (void)out; (void)cap;
	return -16;
}
static bool p_file(void *user, const char *path)
{
	(void)user;
	return str_eq(path, "/etc/mibs/data_1g_8q_us1280_ds512.ini");
}
static void p_resolve(struct omcid_cfg *c, const struct pkv *uci)
{
	struct omcid_cfg_io io = { NULL, p_uci, p_env, p_file, NULL };
	g_uci = uci;
	omcid_cfg_resolve(c, 0, &io);
}
static bool has_word(const struct omcid_cfg *c, const char *o, const char *v)
{
	for (int i = 0; i + 1 < c->argc; i++)
		if (str_eq(c->argv[i], o) && str_eq(c->argv[i + 1], v))
			return true;
	return false;
}

static void t_persona_match(void)
{
	const struct omcid_persona *f = omcid_persona_find("fgw6");
	expect(f != NULL && omcid_library_current()->ndev >= 1, "persona: the FGW6 persona is in the shipped library (read at run time)");
	expect(omcid_persona_match("PTIN", "GR141IG") == f, "persona match: PTIN + GR141IG -> fgw6");
	expect(omcid_persona_match(" PTIN ", "GR141IG\\x00\\x00") == f, "persona match: trimmed, \\xHH decoded (config_onu's reading)");
	expect(omcid_persona_match("PTIN", "GR141IG_2226") == f, "persona match: the equipment id is a PREFIX (the FGW6's own test)");
	expect(omcid_persona_match("PTIN", "GS0100GH") == NULL, "persona match: a PTIN SFU (another model) -> none");
	expect(omcid_persona_match("ALCL", "GR141IG") == NULL, "persona match: another vendor id -> none");
	expect(omcid_persona_match("PTIN", "GR141I") == NULL, "persona match: a shorter equipment id -> none");
	expect(omcid_persona_match(NULL, "GR141IG") == NULL && omcid_persona_match("PTIN", NULL) == NULL,
	       "persona match: an absent option -> none");
	expect(omcid_persona_of_word(omcid_persona_mib_word(f)) == f && omcid_persona_of_word("/etc/mibs/x.ini") == NULL,
	       "persona: the template word names its persona");
	/* TASKS #688 (W1092): a reboot of ours is announced with a Dying_Gasp — on with no persona and for the FGW6 (W1061),
	 * off for the module's own firmware (7.5.1 sends none, W967); a re-registration never is (W1107: t_rereg_seq) */
	const struct omcid_persona *own = omcid_persona_find("ma5671a_own");
	expect(own != NULL && f && f->dying_gasp && !own->dying_gasp && omcid_persona_dying_gasp_of(f) &&
	       !omcid_persona_dying_gasp_of(own) && omcid_persona_dying_gasp_of(NULL),
	       "persona dying_gasp: the FGW6 announces a reboot, ma5671a_own does not, no persona does");
}
OMCID_UTEST(t_persona_match);

static void t_persona_config(void)
{
	static struct omcid_cfg c;
	static const struct pkv id[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" }, { NULL, NULL } };
	static const struct pkv id_veip[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" },
					      { "gpon.onu.uni_type", "veip" }, { "gpon.onu.pon_slot", "3" }, { NULL, NULL } };
	static const struct pkv id_omcc[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" },
					      { "gpon.onu.omcc_version", "160" }, { "gpon.onu.tm_option", "2" }, { NULL, NULL } };
	static const struct pkv id_mib[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" },
					     { "gpon.onu.mib_file", "data_1g_8q_us1280_ds512.ini" }, { NULL, NULL } };
	static const struct pkv other[] = { { "gpon.onu.vendor_id", "HWTC" }, { "gpon.onu.equipment_id", "HG8010H" }, { NULL, NULL } };
	const struct omcid_persona *f = omcid_persona_find("fgw6");

	p_resolve(&c, id);
	expect(c.persona == f && str_eq(c.tmpl, "persona:fgw6") && c.tmpl_src == OMCID_SRC_PERSONA,
	       "persona config: the FGW6 identity -> its template (persona:fgw6)");
	expect(has_word(&c, "-o", "160") && c.omcc_src == OMCID_SRC_DEFAULT && c.id.omcc == 134,
	       "persona config: ONU2-G presents OMCC 134 (the FGW6's 0x86) when unset; omcid runs -o 160 (its own tables)");
	expect(c.id.tm == 1, "persona config: ONU-G attribute 4 presented 1 (the FGW6's) when tm_option is unset");
	expect(c.persona_nignored == 0 && !c.persona_why[0], "persona config: nothing ignored, applied");

	p_resolve(&c, id_veip);
	expect(c.persona == f && str_eq(c.tmpl, "persona:fgw6") && c.persona_nignored == 2 &&
	       str_eq(c.persona_ignored[0], "uni_type") && str_eq(c.persona_ignored[1], "pon_slot") && c.xf.slot < 0 &&
	       !c.xf.prx126, "persona config: uni_type / pon_slot are not applied under the persona, and named");

	p_resolve(&c, id_omcc);
	expect(c.persona == f && has_word(&c, "-o", "160") && c.omcc_src == OMCID_SRC_UCI && c.id.tm == 2 && c.id.omcc == -1,
	       "persona config: the owner's omcc_version / tm_option win over the persona's");

	p_resolve(&c, id_mib);
	expect(c.persona == NULL && c.persona_seen == f && c.persona_why[0] && c.tmpl_src == OMCID_SRC_UCI &&
	       has_word(&c, "-o", "160") && c.id.tm == -1,
	       "persona config: an explicit mib_file -> the persona is NOT applied (said why), omcid's own defaults");

	p_resolve(&c, other);
	expect(c.persona == NULL && c.persona_seen == NULL && str_eq(c.tmpl, "/etc/mibs/data_1g_8q_us1280_ds512.ini") &&
	       has_word(&c, "-o", "160") && c.id.tm == -1, "persona config: another identity -> no persona, the defaults");
	p_resolve(&c, NULL);
	expect(c.persona == NULL && c.tmpl_src == OMCID_SRC_AUTO, "persona config: no identity -> no persona, the module's own "
	       "template");
}
OMCID_UTEST(t_persona_config);

/* ------------------------------------------------------------------------------- W1153: THE OWNER'S CHOICE (gpon.onu.persona)
 * empty / auto = the identity chooses (each library device by its own match list); a device name = that device whatever the
 * identity says; generic = no device (the serial maker's stack stays); a name the library lacks = logged, the identity chooses;
 * an overlay's `use` still wins; identity_match says whether the device in force is the one the identity names; the document
 * carries who chose, the option, what the identity names and every device */
static char g_say[2048];
static void say_cat(void *user, const char *line)
{
	(void)user;
	strlcat(g_say, line, sizeof g_say);
	strlcat(g_say, "\n", sizeof g_say);
}

static const char *doc_of(const struct omcid_cfg *c)
{
	static char buf[16384];
	struct omcid_rbjson j;
	strbuf sb;
	const struct omcid_rb_ops *rb;
	const struct omcid_persona_choice ch = { c->persona_by, c->persona_generic, c->persona_bad, c->persona_opt, c->persona_auto,
						 c->persona_auto_id, c->persona_idmatch };
	sb_init(&sb, buf, sizeof buf);
	rb = omcid_rbjson_init(&j, &sb, true);
	rb->table_open(rb->u, NULL);
	omcid_persona_render(rb, omcid_cfg_persona(c), NULL, c->persona_ignored, c->persona_nignored, c->serial_prefix,
			     omcid_cfg_stack(c), c->lib, &ch);
	rb->table_close(rb->u);
	return sb.overflow ? "" : buf;
}

static void t_persona_owner(void)
{
	static struct omcid_cfg c;
	static struct pkv u[6];
	const struct omcid_library *lib = omcid_library_current();
	const struct omcid_persona *f = omcid_persona_find("fgw6"), *own = omcid_persona_find("ma5671a_own");
	u32 nid = 0;
	char t[160];
	/* auto: every device with a match list is chosen by its first identity, and by nothing else */
	for (u32 i = 0; i < lib->ndev; i++) {
		const struct omcid_persona *d = &lib->p[i];
		if (!d->nids)
			continue;
		nid++;
		u[0] = (struct pkv){ "gpon.onu.vendor_id", d->ids[0].vendor };
		u[1] = (struct pkv){ "gpon.onu.equipment_id", d->ids[0].equip };
		u[2] = (struct pkv){ NULL, NULL };
		p_resolve(&c, u);
		snprintf(t, sizeof t, "persona owner auto: %s / %s -> %s, chosen by the identity, identity_match", d->ids[0].vendor,
			 d->ids[0].equip, d->name);
		expect(c.persona == d && c.persona_seen == d && c.persona_auto == d && c.persona_auto_id == &d->ids[0] &&
		       c.persona_by == OMCID_PBY_AUTO && !c.persona_bad && c.persona_idmatch == 1, t);
		u[2] = (struct pkv){ "gpon.onu.persona", "auto" };
		u[3] = (struct pkv){ NULL, NULL };
		p_resolve(&c, u);
		snprintf(t, sizeof t, "persona owner auto: the option 'auto' is the automatic choice (%s)", d->name);
		expect(c.persona == d && c.persona_by == OMCID_PBY_AUTO && !c.persona_bad && str_eq(c.persona_opt, "auto"), t);
	}
	expect(nid >= 3 && own && !own->nids, "persona owner auto: the library's identity devices were tried; ma5671a_own has none");
	/* the owner names each device, with an identity that names none (HWTC / HG8010H) */
	for (u32 i = 0; i < lib->ndev; i++) {
		const struct omcid_persona *d = &lib->p[i];
		static const struct pkv base[] = { { "gpon.onu.vendor_id", "HWTC" }, { "gpon.onu.equipment_id", "HG8010H" } };
		u[0] = base[0];
		u[1] = base[1];
		u[2] = (struct pkv){ "gpon.onu.persona", d->name };
		u[3] = (struct pkv){ NULL, NULL };
		p_resolve(&c, u);
		snprintf(t, sizeof t, "persona owner device: gpon.onu.persona %s -> that device, chosen by the owner, identity_match %s",
			 d->name, d->nids ? "false" : "null");
		expect(c.persona == d && c.persona_by == OMCID_PBY_OWNER && !c.persona_auto && !c.persona_bad &&
		       c.persona_idmatch == (d->nids ? 0 : -1) && (omcid_persona_shape(d) ? c.tmpl_src == OMCID_SRC_PERSONA :
								   c.tmpl_src == OMCID_SRC_AUTO), t);
	}
	/* the owner names the device the identity names: identity_match true */
	{
		static const struct pkv pf[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" },
						 { "gpon.onu.persona", "fgw6" }, { NULL, NULL } };
		p_resolve(&c, pf);
		expect(c.persona == f && c.persona_by == OMCID_PBY_OWNER && c.persona_auto == f && c.persona_idmatch == 1,
		       "persona owner device: fgw6 over its own identity -> identity_match true");
	}
	/* generic: no device, the serial maker's stack stays */
	{
		static const struct pkv pg[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" },
						 { "gpon.onu.nSerial", "PTIN12345678" }, { "gpon.onu.persona", "generic" },
						 { NULL, NULL } };
		p_resolve(&c, pg);
		expect(!c.persona && !c.persona_seen && c.persona_generic && c.persona_by == OMCID_PBY_OWNER && c.persona_auto == f &&
		       c.persona_idmatch == -1 && c.tmpl_src == OMCID_SRC_AUTO && c.stack && str_eq(c.stack->name, "ptin"),
		       "persona owner generic: no device (the PTIN identity's fgw6 set aside), the auto template, the PTIN stack");
		g_say[0] = 0;
		omcid_cfg_log(&c, say_cat, NULL);
		expect(strstr(g_say, "gpon.onu.persona generic") != NULL, "persona owner generic: logged");
	}
	/* a name the library lacks, and words that are not the option's: logged, the identity chooses, nothing else lost */
	{
		static const char *const bad[] = { "no_such_device", "Auto", "FGW6", "huawei", "fgw6 x", "../fgw6" };
		for (u32 i = 0; i < ARRAY_LEN(bad); i++) {
			u[0] = (struct pkv){ "gpon.onu.vendor_id", "PTIN" };
			u[1] = (struct pkv){ "gpon.onu.equipment_id", "GR141IG" };
			u[2] = (struct pkv){ "gpon.onu.persona", bad[i] };
			u[3] = (struct pkv){ "gpon.onu.tm_option", "2" };
			u[4] = (struct pkv){ NULL, NULL };
			p_resolve(&c, u);
			g_say[0] = 0;
			omcid_cfg_log(&c, say_cat, NULL);
			snprintf(t, sizeof t, "persona owner refused: '%s' -> rejected, logged, the identity's fgw6, tm_option kept",
				 bad[i]);
			expect(c.persona_bad && c.persona == f && c.persona_by == OMCID_PBY_AUTO && c.id.tm == 2 &&
			       strstr(g_say, "is not a device of the persona library") && strstr(g_say, bad[i]), t);
		}
	}
	/* the identity_match warning is logged */
	{
		static const struct pkv pz[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" },
						 { "gpon.onu.persona", "zte_f601" }, { NULL, NULL } };
		p_resolve(&c, pz);
		g_say[0] = 0;
		omcid_cfg_log(&c, say_cat, NULL);
		expect(c.persona && str_eq(c.persona->name, "zte_f601") && c.persona_idmatch == 0 &&
		       strstr(g_say, "the OLT may refuse the module") && strstr(g_say, "chosen in the settings"),
		       "persona owner device: a device the identity does not name -> identity_match false, said in the log");
		/* the document */
		{
			const char *d = doc_of(&c);
			bool all = true;
			for (u32 i = 0; i < lib->ndev; i++) {
				char nm[48];
				snprintf(nm, sizeof nm, "{\"name\":\"%s\"", lib->p[i].name);
				all = all && strstr(d, nm);
			}
			expect(strstr(d, "\"chosen_by\":\"owner\"") && strstr(d, "\"rule\":\"owner\"") &&
			       strstr(d, "\"option\":{\"value\":\"zte_f601\",\"rejected\":false}") &&
			       strstr(d, "\"matched\":{\"device\":\"fgw6\"") && strstr(d, "\"vendor_id\":\"PTIN\",\"equipment_id_prefix\":\"GR141IG\"") &&
			       strstr(d, "\"identity_match\":false") && strstr(d, "\"devices\":[") && all &&
			       strstr(d, "\"select\":\"use\""),
			       "persona doc: chosen_by owner, the option, what the identity names, identity_match false, every device");
		}
	}
	/* the document under auto, no device */
	{
		static const struct pkv ph[] = { { "gpon.onu.vendor_id", "HWTC" }, { "gpon.onu.equipment_id", "HG8010H" }, { NULL, NULL } };
		const char *d;
		p_resolve(&c, ph);
		d = doc_of(&c);
		expect(strstr(d, "\"chosen_by\":\"auto\"") && strstr(d, "\"option\":{\"value\":null,\"rejected\":false}") &&
		       strstr(d, "\"matched\":null") && strstr(d, "\"identity_match\":null"),
		       "persona doc: auto with no device -> matched null, identity_match null, option null");
	}
	/* an overlay's `use` wins over the setting (an agent's trial is in force while it runs) */
	{
		char ship[256], tmpl[256];
		static char sbuf[OMCID_LIB_TEXT_MAX];
		static const char ov[] = "{\"format\": 2, \"overlay\": true, \"use\": {\"device\": \"g010g_r\"}}";
		static const struct pkv po[] = { { "gpon.onu.persona", "fgw6" }, { NULL, NULL } };
		const struct omcid_library *base = omcid_library_current(), *l;
		long n;
		snprintf(ship, sizeof ship, "%s/personas.json", omcid_test_lib_dir());
		snprintf(tmpl, sizeof tmpl, "%s/persona/", omcid_test_lib_dir());
		n = omcid_test_lib_read(NULL, ship, sbuf, sizeof sbuf);
		l = n > 0 ? omcid_library_parse(sbuf, (u32)n, ov, (u32)strlen(ov), tmpl, omcid_test_lib_read, NULL) : NULL;
		expect(l && l->ov_applied, "persona owner overlay: the overlay library loads");
		if (l && l->ov_applied) {
			omcid_library_use(l);
			p_resolve(&c, po);
			omcid_library_use(base);
			expect(c.persona && str_eq(c.persona->name, "g010g_r") && c.persona_by == OMCID_PBY_OVERLAY &&
			       strstr(doc_of(&c), "\"chosen_by\":\"overlay\""),
			       "persona owner overlay: the overlay's use wins over gpon.onu.persona (chosen_by overlay)");
		}
		omcid_library_free(l);
	}
	/* a library may not name a device auto or generic (the option's words) */
	{
		char ship[256], tmpl[256];
		static char sbuf[OMCID_LIB_TEXT_MAX];
		static const char ov[] = "{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"generic\", \"label\": \"x\", "
					 "\"select\": \"use\"}]}";
		const struct omcid_library *l;
		long n;
		snprintf(ship, sizeof ship, "%s/personas.json", omcid_test_lib_dir());
		snprintf(tmpl, sizeof tmpl, "%s/persona/", omcid_test_lib_dir());
		n = omcid_test_lib_read(NULL, ship, sbuf, sizeof sbuf);
		l = n > 0 ? omcid_library_parse(sbuf, (u32)n, ov, (u32)strlen(ov), tmpl, omcid_test_lib_read, NULL) : NULL;
		expect(l && l->loaded && !l->ov_applied && strstr(l->ov_error, "reserved"),
		       "persona owner library: a device named generic is refused (the option's word), the shipped library stays");
		omcid_library_free(l);
	}
}
OMCID_UTEST(t_persona_owner);

/* ------------------------------------------------------------------------------------------------ THE LOADER (W1091)
 * omcid_library.h: the shipped library loads; an overlay is a DELTA (a field replaces the shipped one, null removes it, a new
 * name adds an entry, `use` forces, `apply` turns provisional facts on); the schema is a fence (an unknown field, a bad word or
 * number refuses the overlay and the shipped library stays); a reload of unchanged files is the same library */
static char g_ship[OMCID_LIB_TEXT_MAX];
static long g_nship;
static const char *g_ov_text;
static long lib_mem_read(void *user, const char *path, char *buf, u32 cap)
{
	(void)user;
	if (str_eq(path, "OVERLAY")) {
		size_t n = g_ov_text ? strlen(g_ov_text) : 0;
		if (!g_ov_text)
			return -2;   /* -ENOENT */
		if (n >= cap)
			return -27;  /* -EFBIG */
		memcpy(buf, g_ov_text, n + 1);
		return (long)n;
	}
	return omcid_test_lib_read(user, path, buf, cap);
}

/* (each parse frees the previous one: a library never made current is the caller's — omcid_library_free) */
static const struct omcid_library *g_prev_parse;
static const struct omcid_library *ov_parse(const char *ov)
{
	char tmpl[256];
	omcid_library_free(g_prev_parse);
	snprintf(tmpl, sizeof tmpl, "%s/persona/", omcid_test_lib_dir());
	return g_prev_parse = omcid_library_parse(g_ship, (u32)g_nship, ov, ov ? (u32)strlen(ov) : 0u, tmpl, omcid_test_lib_read,
						  NULL);
}

static const struct omcid_persona *in_lib(const struct omcid_library *l, const char *name)
{
	for (u32 i = 0; l && i < l->n; i++)
		if (str_eq(l->p[i].name, name))
			return &l->p[i];
	return NULL;
}

static void t_persona_library(void)
{
	char ship[256], tmpl[256];
	const struct omcid_library *l, *l2, *base = omcid_test_library();
	const struct omcid_persona *p;
	snprintf(ship, sizeof ship, "%s/personas.json", omcid_test_lib_dir());
	snprintf(tmpl, sizeof tmpl, "%s/persona/", omcid_test_lib_dir());
	g_nship = omcid_test_lib_read(NULL, ship, g_ship, sizeof g_ship);
	expect(g_nship > 0 && base && base->loaded && base->ndev >= 4 && base->n - base->ndev >= 5 && !base->ov_present,
	       "persona library: the shipped file loads (devices, stacks), no overlay");
	p = in_lib(base, "fgw6");
	expect(p && p->mib && p->mib_len > 1000 && str_eq(p->mib_file, "fgw6.ini") && p->kind == OMCID_PK_DEVICE &&
	       p->evidence == OMCID_PEV_MODEL, "persona library: the FGW6 device reads its template file (persona/fgw6.ini)");
	/* a field replaced, a field removed (null), provisional facts turned on */
	l = ov_parse("{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"g010g_r\", \"known_classes\": {\"v\": [2, 5], "
		     "\"evidence\": \"model\"}}], \"stacks\": [{\"name\": \"huawei\", \"refusals\": null}], \"apply\": [\"fiberhome\"]}");
	expect(l && l->loaded && l->ov_applied && in_lib(l, "g010g_r") && in_lib(l, "g010g_r")->nknown == 2 &&
	       in_lib(l, "g010g_r")->nclasses == in_lib(base, "g010g_r")->nclasses && in_lib(l, "huawei") &&
	       in_lib(l, "huawei")->nrefusals == 0 && in_lib(l, "huawei")->nknown == in_lib(base, "huawei")->nknown,
	       "persona library: an overlay field REPLACES the shipped one (null removes it), the rest stays");
	expect(l && in_lib(l, "fiberhome") && in_lib(l, "fiberhome")->nknown > 100 && in_lib(l, "fiberhome")->nsuccess == 5 &&
	       !in_lib(l, "fiberhome")->nprovisional && in_lib(base, "fiberhome")->nprovisional,
	       "persona library: `apply` turns a stack's provisional facts on (FiberHome's one image)");
	expect(l && l->ov_sha[0] && strlen(l->ov_sha) == 16 && l->ov_text && strstr(l->ov_text, "g010g_r"),
	       "persona library: the overlay's text and sha256 are kept for the owner's view and the report");
	l = ov_parse("{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"fgw6\", \"dying_gasp\": false}]}");
	expect(l && l->ov_applied && in_lib(l, "fgw6") && !in_lib(l, "fgw6")->dying_gasp && in_lib(base, "fgw6")->dying_gasp &&
	       !in_lib(base, "ma5671a_own")->dying_gasp && in_lib(base, "g010g_r")->dying_gasp,
	       "persona library: dying_gasp (W1092) read at run time — absent = on, the overlay may turn a device's off");
	/* a new entry, forced by `use` */
	l = ov_parse("{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"t_dev\", \"label\": \"a test\", \"select\": \"use\", "
		     "\"refusals\": [{\"class\": 65001, \"actions\": [\"get\", \"set\"], \"result\": 2, \"evidence\": \"model\"}]}], "
		     "\"use\": {\"device\": \"t_dev\", \"stack\": \"huawei\"}}");
	expect(l && l->ov_applied && in_lib(l, "t_dev") && in_lib(l, "t_dev")->nrefusals == 1 &&
	       in_lib(l, "t_dev")->refusals[0].result == 2 && str_eq(l->use_device, "t_dev") && str_eq(l->use_stack, "huawei"),
	       "persona library: a new device by an overlay, chosen by its `use`");
	if (l && l->ov_applied) {
		static struct omcid_cfg c;
		static const struct pkv none[] = { { NULL, NULL } };
		omcid_library_use(l);
		p_resolve(&c, none);
		expect(c.persona && str_eq(c.persona->name, "t_dev") && c.stack && str_eq(c.stack->name, "huawei") && c.lib == l,
		       "persona library: the configuration takes the overlay's `use` (device and stack) whatever the identity says");
		omcid_library_use(base);
	}
	/* TASKS #707: the MA5671A's own firmware (strict) is never chosen by the identity — an overlay's `use` (and, W1153,
	 * gpon.onu.persona: t_persona_owner) still can */
	l = ov_parse("{\"format\": 2, \"overlay\": true, \"use\": {\"device\": \"ma5671a_own\"}}");
	expect(l && l->ov_applied && str_eq(l->use_device, "ma5671a_own") && in_lib(l, "ma5671a_own") &&
	       in_lib(l, "ma5671a_own")->accept == OMCID_PA_STRICT, "persona library: an overlay's `use` chooses ma5671a_own");
	if (l && l->ov_applied) {
		static struct omcid_cfg c;
		static const struct pkv none[] = { { NULL, NULL } };
		omcid_library_use(l);
		p_resolve(&c, none);
		expect(c.persona && str_eq(c.persona->name, "ma5671a_own") && c.persona->accept == OMCID_PA_STRICT,
		       "persona library: the configuration takes it (the strict answers of the MA5671A's own firmware)");
		omcid_library_use(base);
	}
	/* the stack's OMCC fact (TASKS #707): an overlay may replace it or remove it; a provisional one is not presented */
	l = ov_parse("{\"format\": 2, \"overlay\": true, \"stacks\": [{\"name\": \"huawei\", \"omcc\": null}, "
		     "{\"name\": \"zte\", \"omcc\": {\"v\": 160, \"evidence\": \"provisional\"}}]}");
	expect(l && l->ov_applied && in_lib(base, "huawei")->omcc == 0x85 && in_lib(l, "huawei")->omcc < 0 &&
	       in_lib(l, "zte")->omcc < 0 && in_lib(l, "zte")->nprovisional >= 1,
	       "persona library: a stack's omcc is a fact (null removes it; a provisional one is listed, not presented)");
	/* the fence: every refusal keeps the shipped library, says why */
	{
		static const struct { const char *ov, *why; } bad[] = {
			{ "{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"fgw6\", \"bogus\": 1}]}", "unknown field" },
			{ "{\"format\": 2, \"devices\": []}", "overlay" },
			{ "{\"format\": 1, \"overlay\": true}", "format 2" },
			{ "{\"format\": 2, \"overlay\": true, \"stacks\": [{\"name\": \"huawei\", \"known_classes\": {\"v\": [70000], "
			  "\"evidence\": \"maker\"}}]}", "1-65535" },
			{ "{\"format\": 2, \"overlay\": true, \"stacks\": [{\"name\": \"huawei\", \"answers\": {\"v\": \"strict\", "
			  "\"evidence\": \"sure\"}}]}", "evidence" },
			{ "{\"format\": 2, \"overlay\": true, \"use\": {\"device\": \"nobody\"}}", "nobody" },
			{ "{\"format\": 2, \"overlay\": true, \"apply\": [\"nobody\"]}", "nobody" },
			{ "{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"x1\", \"label\": \"x\", \"match\": [{\"vendor_id\": "
			  "\"PTIN\", \"equipment_id_prefix\": \"GR141\"}]}]}", "overlap" },
			{ "{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"x2\", \"label\": \"x\", \"select\": \"use\", "
			  "\"mib\": \"../../etc/passwd.ini\"}]}", "plain file name" },
			{ "{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"x3\", \"label\": \"x\", \"select\": \"use\", "
			  "\"classes\": [{\"class\": 11, \"attrs\": [{\"n\": 1, \"size\": 1, \"access\": \"R\"}]}]}]}", "model classes" },
			{ "{\"format\": 2, \"overlay\": true,", "JSON" },
			/* TASKS #688 (W1092's rule): dying_gasp false needs its evidence; it is a device's property */
			{ "{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"x4\", \"label\": \"x\", \"select\": \"use\", "
			  "\"dying_gasp\": false}]}", "dying_gasp_src" },
			{ "{\"format\": 2, \"overlay\": true, \"stacks\": [{\"name\": \"huawei\", \"dying_gasp\": true}]}", "unknown field" },
			/* TASKS #707: no device is chosen by the stick's own serial any more; a stack's omcc is a fact of 0-255 */
			{ "{\"format\": 2, \"overlay\": true, \"devices\": [{\"name\": \"x5\", \"label\": \"x\", \"select\": "
			  "\"own_serial\"}]}", "select" },
			{ "{\"format\": 2, \"overlay\": true, \"stacks\": [{\"name\": \"huawei\", \"omcc\": {\"v\": 300, "
			  "\"evidence\": \"maker\"}}]}", "omcc" },
		};
		for (u32 i = 0; i < ARRAY_LEN(bad); i++) {
			l = ov_parse(bad[i].ov);
			expect(l && l->loaded && !l->ov_applied && l->ov_present && strstr(l->ov_error, bad[i].why) &&
			       in_lib(l, "fgw6") && in_lib(l, "huawei"), "persona library: a refused overlay keeps the shipped library, says why");
			if (l && !strstr(l->ov_error, bad[i].why))
				SAY("  persona library: overlay %u: \"%s\" (wanted \"%s\")\n", (unsigned)i, l->ov_error, bad[i].why);
		}
	}
	omcid_library_free(g_prev_parse);
	g_prev_parse = NULL;
	/* a reload of unchanged files is the SAME library (configuration copies keep pointers into it); a changed one is not */
	g_ov_text = "{\"format\": 2, \"overlay\": true, \"stacks\": [{\"name\": \"zte\", \"answers\": null}]}";
	l = omcid_library_refresh(ship, tmpl, "OVERLAY", lib_mem_read, NULL);
	l2 = omcid_library_refresh(ship, tmpl, "OVERLAY", lib_mem_read, NULL);
	expect(l && l == l2 && l->ov_applied && omcid_library_current() == l, "persona library: unchanged files -> the same library");
	g_ov_text = NULL;
	l2 = omcid_library_refresh(ship, tmpl, "OVERLAY", lib_mem_read, NULL);
	expect(l2 && l2 != l && !l2->ov_present, "persona library: the overlay removed -> another library (the shipped one again)");
	g_ov_text = NULL;
	omcid_library_use(base);
}
OMCID_UTEST(t_persona_library);

/* the FGW6's daemon MIB (persona set, its template, -o 134), the OLT's origin */
static bool fgw6_env(void)
{
	const struct omcid_persona *f = omcid_persona_find("fgw6");
	omcid_persona_set(f);
	if (!f || !omcid_test_cli_env_text(f->mib, f->mib_len, 160u)) {
		omcid_persona_set(NULL);
		return false;
	}
	(void)omcid_mib_origin(omcid_test_cli_mib(), OMCID_ORIGIN_OLT);
	return true;
}
static void fgw6_end(void)
{
	omcid_test_cli_env_end();
	omcid_persona_set(NULL);
}

static bool uploads(struct mib *m, u16 cls, u16 inst)
{
	for (u32 i = 0; i < m->copy_num; i++) {
		const struct mib_copy_entry *e = mib_copy_at(m, i);
		if (e && e->class_id == cls && e->instance == inst)
			return true;
	}
	return false;
}

static void t_persona_mib(void)
{
	struct mib *dm;
	const struct omcid_mibfile_res *res;
	if (!fgw6_env()) {
		expect(0, "persona mib: the FGW6 daemon MIB builds");
		return;
	}
	dm = omcid_test_cli_mib();
	res = omcid_test_cli_tmpl_res();
	{
		u32 lines = 0;
		for (u32 i = 0; i < omcid_persona_find("fgw6")->mib_len; i++)
			lines += omcid_persona_find("fgw6")->mib[i] == '\n';
		expect(res->err == 0 && res->unsupported == 0 && res->created == lines,
	       "persona mib: the FGW6 template loads, every line one ME of the persona's MIB (none passed over)");
	}
	if (res->err || res->unsupported)
		SAY("  persona mib: %u created, %u unsupported, line %u: %s\n", res->created, res->unsupported, res->err_line, res->msg);
	expect(mib_class_lookup(dm, 329) == omcid_model_find(329)->fallback, "persona mib: ME 329 (VEIP) is a SINK (the model's "
	       "store-only stand-in, nothing driven)");
	expect(mib_class_lookup(dm, 82) && mib_class_lookup(dm, 90) && mib_class_lookup(dm, 330) && mib_class_lookup(dm, 350) &&
	       mib_class_lookup(dm, 367) && mib_class_lookup(dm, 373) && mib_class_lookup(dm, 65296) &&
	       mib_class_lookup(dm, 65297), "persona mib: the FGW6's classes omcid lacks are registered");
	{
		static const u16 want[][2] = { { 5, 0x0101 }, { 5, 0x0104 }, { 5, 0x0180 }, { 5, 0x0100 }, { 5, 0x0103 },
					       { 6, 0x0101 }, { 6, 0x0180 }, { 11, 0x0101 }, { 82, 0x0301 }, { 90, 0 },
					       { 134, 1 }, { 329, 0x0101 }, { 350, 0 }, { 367, 0 }, { 373, 0 }, { 65296, 0 },
					       { 65297, 0x0101 }, { 263, 0x8001 }, { 264, 0x0101 } };
		bool ok = true;
		for (u32 i = 0; i < ARRAY_LEN(want); i++)
			ok = ok && uploads(dm, want[i][0], want[i][1]);
		expect(ok, "persona mib: the upload holds the FGW6's instances (cardholders / circuit packs at its slots, the video "
		       "UNI / ANI, the VEIP, IP host 1, its vendor MEs)");
	}
	{
		const struct me *cp = mib_me_find(dm, 6, 0x0180);
		expect(cp && !memcmp(cp->data + 24, "BRCM", 4) && cp->data[0] == 0,
		       "persona mib: the circuit packs keep the FGW6's vendor id BRCM and type 0 at the ANI slot");
	}
	expect(!uploads(dm, 158, 0) && !uploads(dm, 134, 0) && !uploads(dm, 65530, 0) && !uploads(dm, 297, 0) &&
	       mib_me_find(dm, 158, 0) && mib_me_find(dm, 134, 0),
	       "persona mib: what the FGW6 does not upload is not uploaded (158 and IP host 0 stay in the MIB)");
	fgw6_end();
}
OMCID_UTEST(t_persona_mib);

static int send1(u16 tci, u8 act, u16 cls, u16 inst, const u8 *c, u32 n, struct omci_msg *r, u8 *rsp)
{
	return xfer(omcid_test_cli_ctx(), omcid_test_cli_mib(), tci, act, cls, inst, c, n, rsp, r);
}
static bool zero_after(const struct omci_msg *r, u32 from)
{
	for (u32 i = from; i < r->content_len; i++)
		if (r->content[i])
			return false;
	return true;
}

/* the PTIN OLT's requests (W1062: their content, DATA — the provisioning #547-#623 in the order the OLT sent them, cut to
 * what each test needs) */
static void ptin_session(bool persona, u8 *results, u8 *mds)
{
	static u8 rsp[OMCI_FRAME_MAX];
	struct omci_msg r;
	u8 c[32];
	u32 k = 0;
	memset(c, 0, sizeof c);
	c[0] = 0x80; c[2] = 3;                                                     /* #537 Set MDS = 3 */
	(void)send1(0x2150, OMCI_ACT_SET, 2, 0, c, 3, &r, rsp);
	memset(c, 0, sizeof c);
	c[0] = 0x80;                                                               /* #593 Set VEIP 0x0101 admin 0 */
	results[k++] = send1(0x216c, OMCI_ACT_SET, 329, 0x0101, c, 3, &r, rsp) == 0 ? r.content[0] : 0xff;
	memset(c, 0, sizeof c);
	c[0] = 10; c[1] = 0x01; c[2] = 0x01;                                       /* #597 Create 171 0x0006 assoc 10 -> 0x0101 */
	results[k++] = send1(0x216e, OMCI_ACT_CREATE, 171, 0x0006, c, 3, &r, rsp) == 0 ? r.content[0] : 0xff;
	memset(c, 0, sizeof c);
	c[0] = 0x08;                                                               /* #599 Set 171 0x0006 ds mode 0 */
	results[k++] = send1(0x216f, OMCI_ACT_SET, 171, 0x0006, c, 3, &r, rsp) == 0 ? r.content[0] : 0xff;
	memset(c, 0, sizeof c);                                                    /* #605 Create 330 0x0101 */
	results[k++] = send1(0x2172, OMCI_ACT_CREATE, 330, 0x0101, c, 1, &r, rsp) == 0 ? r.content[0] : 0xff;
	c[0] = 0x10; c[3] = 0x09;                                                  /* #615 Set VEIP TCP/UDP pointer 0x0009 */
	results[k++] = send1(0x2177, OMCI_ACT_SET, 329, 0x0101, c, 4, &r, rsp) == 0 ? r.content[0] : 0xff;
	memset(c, 0, sizeof c);
	c[0] = 0x80;                                                               /* #619 Set 82 0x0301 admin 0 */
	results[k++] = send1(0x2179, OMCI_ACT_SET, 82, 0x0301, c, 3, &r, rsp) == 0 ? r.content[0] : 0xff;
	c[0] = 0x80; c[2] = 0x02;                                                  /* #621 Set 65302 0 attr 1 */
	results[k++] = send1(0x217a, OMCI_ACT_SET, 65302, 0, c, 4, &r, rsp) == 0 ? r.content[0] : 0xff;
	if (persona)
		expect(zero_after(&r, 0), "persona answers: #621 Set 65302 -> every content byte 0 (the FGW6's answer)");
	c[0] = 0x80; c[2] = 0x00; c[3] = 0x30;                                     /* #623 Set 65303 0x0301 attr 1 */
	results[k++] = send1(0x217b, OMCI_ACT_SET, 65303, 0x0301, c, 5, &r, rsp) == 0 ? r.content[0] : 0xff;
	memset(c, 0, sizeof c);
	c[0] = 0x41;                                                               /* #6862 Get 90 attrs 2 + 8 */
	results[k++] = send1(0x2da9, OMCI_ACT_GET, 90, 0, c, 2, &r, rsp) == 0 ? r.content[0] : 0xff;
	if (persona)
		expect(r.content[0] == 0 && get_be16(r.content + 1) == 0x4100 && r.content[3] == 0x00 && r.content[4] == 0x19 &&
		       zero_after(&r, 5) && 1, "persona answers: #6862 Get 90 0x4100 -> 0, 0x4100, op state 0, level 0x19 (the FGW6's)");
	c[0] = 0x80;
	(void)send1(0x2178, OMCI_ACT_GET, 2, 0, c, 2, &r, rsp);
	*mds = r.content[3];
}

static void t_persona_answers(void)
{
	static u8 rsp[OMCI_FRAME_MAX];
	struct omci_msg r;
	u8 c[32], res[10], mds = 0;
	const struct omcid_persona_note *nt;
	u32 total = 0, n;
	if (!fgw6_env()) {
		expect(0, "persona answers: the FGW6 daemon MIB builds");
		return;
	}
	ptin_session(true, res, &mds);
	expect(res[0] == 0 && res[1] == 0 && res[2] == 0 && res[3] == 0 && res[4] == 0 && res[5] == 0 && res[6] == 0 &&
	       res[7] == 0 && res[8] == 0, "persona answers: the FGW6's result 0 to the VEIP Sets, the ME 171 assoc-10 Create / "
	       "Set, the ME 330 Create, the ME 82 / 65302 / 65303 Sets and the ME 90 Get");
	/* MDS = 3 -> 4 (the Set counts), + 8 writes = 12 */
	expect(mds == 12, "persona answers: the data sync counts every accepted write, the promiscuous ones included (the FGW6's "
	       "rule: 4 + 26 = 30 at #617)");
	n = omcid_persona_notes(&nt, &total);
	for (u32 i = 0; i < n && (n != 2 || total != 2); i++)
		SAY("  persona note: class %u inst 0x%04x action %u result %u count %u\n", nt[i].cls, nt[i].inst, nt[i].action,
		    nt[i].result, nt[i].count);
	expect(n == 2 && total == 2 && nt[0].cls == 65302 && nt[0].action == OMCI_ACT_SET && nt[0].result == 4 &&
	       nt[1].cls == 65303, "persona answers: the owner's record names the two Sets accepted and not done (65302 / 65303, "
	       "omcid's own answer 4)");
	/* the stored and read back */
	{
		const struct me *v = mib_me_find(omcid_test_cli_mib(), 329, 0x0101), *u = mib_me_find(omcid_test_cli_mib(), 82, 0x0301);
		expect(v && get_be16(v->data + 27) == 0x0009 && u && u->data[0] == 0 && mib_me_find(omcid_test_cli_mib(), 330, 0x0101),
		       "persona answers: the VEIP's TCP/UDP pointer, the video UNI's admin state and the ME 330 are STORED");
	}
	/* #543 Get OLT-G attr 4: 14 zero bytes */
	memset(c, 0, sizeof c);
	c[0] = 0x10;
	expect(send1(0x2153, OMCI_ACT_GET, 131, 0, c, 2, &r, rsp) == 0 && r.content[0] == 0 && zero_after(&r, 3),
	       "persona answers: #543 Get OLT-G time of day -> 14 zero bytes (the FGW6's; omcid's default template answers ASCII)");
	/* #521 Get 287 attr 1: the FGW6's 93 classes */
	c[0] = 0x80;
	expect(send1(0x2148, OMCI_ACT_GET, 287, 0, c, 2, &r, rsp) == 0 && r.content[0] == 0 && get_be32(r.content + 3) == 186,
	       "persona answers: #521 Get ME 287 ME type table -> 186 bytes (the FGW6's 93 classes)");
	/* #555 Create 171 0x0003 assoc 2 -> PPTP 0x0101, #767 Get TPIDs, #771 Get 0x4400 */
	memset(c, 0, sizeof c);
	c[0] = 2; c[1] = 0x01; c[2] = 0x01;
	expect(send1(0x2159, OMCI_ACT_CREATE, 171, 0x0003, c, 3, &r, rsp) == 0 && r.content[0] == 0,
	       "persona answers: #555 Create 171 0x0003 on the PPTP -> 0");
	memset(c, 0, sizeof c);
	c[0] = 0x38;
	expect(send1(0x22ff, OMCI_ACT_GET, 171, 0x0003, c, 2, &r, rsp) == 0 && r.content[0] == 0 &&
	       get_be16(r.content + 1) == 0x3800 && get_be16(r.content + 3) == 0x8100 && get_be16(r.content + 5) == 0x8100,
	       "persona answers: #767 Get 171 TPIDs -> 0x8100 / 0x8100 (the FGW6's default)");
	c[0] = 0x44;
	expect(send1(0x2303, OMCI_ACT_GET, 171, 0x0003, c, 2, &r, rsp) == 0 && r.content[0] == 0 &&
	       get_be16(r.content + 1) == 0x4400 && get_be16(r.content + 3) == 0 && get_be32(r.content + 5) == 48 &&
	       zero_after(&r, 9), "persona answers: #771 Get 171 0x4400 -> 0, 0x4400, attribute 2 = 0, table size 48 (the FGW6's)");
	/* W1065: a Get naming an attribute the ME lacks at this OMCC version (ONU-G attr 13 Ext TC options: 0xA2 only) answers 0
	 * with the supported subset (the FGW6's promiscuous Get); omcid's own answer is 1 (below, persona off) */
	memset(c, 0, sizeof c);
	c[0] = 0x80; c[1] = 0x08;
	expect(send1(0x2400, OMCI_ACT_GET, 256, 0, c, 2, &r, rsp) == 0 && r.content[0] == 0 && get_be16(r.content + 1) == 0x8000,
	       "persona answers: Get ONU-G attrs 1 + 13 -> 0 with attribute 1 only (the FGW6's promiscuous Get)");
	/* the router point stays the PPTP (personas.json router_point): #549 Create 45 0x0002, #553 Create 47 0x0003 TP 1 -> 0x0101 */
	memset(c, 0, sizeof c);
	msbp_content(c, 1, 1, 0, 0, 300);
	(void)send1(0x2156, OMCI_ACT_CREATE, 45, 0x0002, c, 32, &r, rsp);
	mbpcd_content(c, 0x0002, 1, 0x0101, 0);
	expect(send1(0x2158, OMCI_ACT_CREATE, 47, 0x0003, c, 32, &r, rsp) == 0 && r.content[0] == 0 &&
	       omcid_place_lan_owner(omcid_test_cli_ctx(), 0x0003),
	       "persona answers: the PPTP's bridge port owns the LAN (the router point is the PPTP, not the VEIP sink)");
	/* ONU2-G attribute 2 PRESENTS the FGW6's OMCC 0x86 (the identity's omcc), omcid running at 160 */
	{
		static struct omcid_ident id;
		memset(&id, 0, sizeof id);
		id.on = true;
		id.tm = -1;
		id.omcc = 134;
		omcid_ident_set(&id);
		memset(c, 0, sizeof c);
		c[0] = 0x40;
		expect(send1(0x2401, OMCI_ACT_GET, 257, 0, c, 2, &r, rsp) == 0 && r.content[0] == 0 && r.content[3] == 0x86,
		       "persona answers: ONU2-G OMCC version presented 0x86 (the FGW6's)");
		omcid_ident_set(NULL);
	}
	/* the owner's document carries the persona */
	{
		static char buf[8192];
		struct omcid_rbjson j;
		strbuf sb;
		const struct omcid_rb_ops *rb;
		static const char *const ign[1] = { "uni_type" };
		sb_init(&sb, buf, sizeof buf);
		rb = omcid_rbjson_init(&j, &sb, true);
		rb->table_open(rb->u, NULL);
		omcid_persona_render(rb, omcid_persona_find("fgw6"), NULL, ign, 1, "PTIN", NULL, omcid_library_current(), NULL);
		rb->table_close(rb->u);
		expect(!sb.overflow && strstr(buf, "\"dying_gasp\":true"),
		       "persona doc: persona.dying_gasp is the persona's decision (TASKS #688: a reboot of ours reads it)");
		expect(!sb.overflow && strstr(buf, "\"name\":\"fgw6\"") && strstr(buf, "\"accept\":\"promiscuous\"") &&
		       strstr(buf, "\"ignored\":[\"uni_type\"]") && strstr(buf, "\"class\":90") && strstr(buf, "\"class\":329") &&
		       strstr(buf, "\"accepted_unapplied\":3") && strstr(buf, "\"class\":65302"),
		       "persona doc: the status names the persona, what it does not deliver and what it accepted without doing");
	}
	fgw6_end();

	/* the persona OFF (the default template, -o 160): the DEFAULT POLICY (TASKS #689, W1066; omcid_test_accept.c has its
	 * rules one by one) — omcid's own refusals of the writes (W1062 §4.1: 5 3 5 4 5 4 4 4) are answered done and stored, the
	 * Get of ME 90 (nobody created it: a probe) is answered as present (W1079: 0), and NOTHING is a persona's: no promiscuous
	 * Get subset */
	if (!omcid_test_cli_env("mibs/data_1g_8q_us1280_ds512.ini")) {
		expect(0, "persona off: the default daemon MIB builds");
		return;
	}
	(void)omcid_mib_origin(omcid_test_cli_mib(), OMCID_ORIGIN_OLT);
	ptin_session(false, res, &mds);
	expect(res[0] == 0 && res[1] == 0 && res[2] == 0 && res[3] == 0 && res[4] == 0 && res[5] == 0 && res[6] == 0 &&
	       res[7] == 0 && res[8] == 0, "persona off: the default policy answers the 8 refused writes done and the probe Get 90 "
	       "as present");
	expect(mds == 12, "persona off: the writes answered done count in the data sync as carried-out ones (4 + 8)");
	memset(c, 0, sizeof c);
	c[0] = 0x80; c[1] = 0x08;
	expect(send1(0x2400, OMCI_ACT_GET, 256, 0, c, 2, &r, rsp) == 0 && r.content[0] != 0,
	       "persona off: Get ONU-G attrs 1 + 13 -> omcid's own refusal (no persona: no promiscuous Get)");
	n = omcid_persona_notes(&nt, &total);
	expect(total == 9, "persona off: the 8 writes answered done and the faked probe are in the owner's record");
	/* W1140 F2: the OLT's MIB reset rebuilds the MIB, and the record of what was kept / refused for the old one goes with it
	 * (the bench spare kept thaad's 27 entries across a MIB rebuild; on fibre every rejoin added to them) */
	memset(c, 0, sizeof c);
	(void)send1(0x2500, OMCI_ACT_MIB_RESET, 2, 0, c, 0, &r, rsp);
	n = omcid_persona_notes(&nt, &total);
	expect(n == 0 && total == 0, "persona off: an OLT MIB reset empties the owner's record (it belonged to the old MIB)");
	omcid_test_cli_env_end();
}
OMCID_UTEST(t_persona_answers);
