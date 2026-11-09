/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test_mode.c — W1079 (the user, 2026-11-03, final: "if the OLT asks for a ME, we should always assume the OEM ONT has it
 * and we should fake, unless of course we have data (logs, firmware) that tell us the OEM ONT does not have it and replies in
 * some other way"): WHICH ANSWER RULE a session gets, and the rules of the default policy W1079 added (omcid_persona.h "THE
 * RULE", "THE DEFAULT POLICY" 2. / 3., "THE RESOURCE REFUSAL"). Every serial below is synthetic.
 *
 *   t_mode_select     a persona only from model-level evidence: the FGW6 by its identity; Huawei's MA5671A only by gpon.onu.persona or an overlay's
 *                     `use` (TASKS #707: no serial and no ONU-G string selects it); the serial makers' STACKS (W1091): Huawei's
 *                     facts applied (maker consensus) and its OMCC 0x85 (W1086), FiberHome's one image provisional (listed,
 *                     not applied)
 *   t_mode_config     the serial in use (gpon.onu.nSerial, else the env's nSerial, else gSerial; either notation) -> its maker
 *                     code; identity first; an HWTC serial, cloned or the stick's own factory one -> the Huawei stack and its
 *                     presented OMCC 0x85 (the device's first, the owner's omcc_version over both, a refused one as if empty);
 *                     an answer persona keeps the module's template and layout; omcid.json says the rule, why ("maker from the
 *                     serial: PTIN") and the maker's stack — never the serial's other characters
 *   t_mode_strict     under the strict ma5671a_own the W1066 corpus refusals answer as before the default policy (Create 292
 *                     4, Create 84 with no ME 47 3, Set of an absent PPTP 5, a refused value 3, the PPTP's Get 5), nothing
 *                     stored or recorded; the same frames with no persona are answered done
 *   t_mode_coherence  the default policy never answers "Set 0 / Get 5": a Set it answered done reads back as set
 *   t_mode_probe      a probe of what nobody created or set is answered as an existing ME would (a modelled class: its layout,
 *                     zeros; any other: success, no attribute; a Test: success), recorded, nothing stored; W1091: the STOCK
 *                     ONT's facts, never the OLT's maker — the G-010G-R (no ME 441: 4; its ALU class 65296 with its own
 *                     default; 336, which it lacks, omcid's own), a cloned Huawei serial (441: 4; 350 a7 = 0 / a14, 373 a14 =
 *                     3 from the maker's MIB; a Create of 350 / a Set of 373: 2, nothing stored), the ZTE F601 (ME 247's Test:
 *                     omcid's own); behind a Nokia / ZTE OLT with no stock-ONT data both are faked; a strict persona fakes nothing
 *   t_mode_resource   a write the module drives and cannot fit (the driver refuses: a Set of ME 84 whose new GPE tagging
 *                     filter has no room) is refused with the class's own code under the default policy and a strict persona,
 *                     answered 0 only under the promiscuous one; the owner's record (`refused[]`, cause "driver") in every
 *                     mode; the next frame starts clean; the memory floor marks the cause "memory"
 */
#include "omcid_test.h"
#include "omcid_config.h"
#include "omcid_persona.h"
#include "omcid_library.h"
#include "omcid_svc.h"
#include "omcid_uni.h"
#include "omcid_equip.h"
#include "omcid_table.h"
#include "omcid_ubusapi.h"
#include "omcid_vlan.h"
#include "omcid_rbjson.h"
#include "omcid_rows.h"
#include "str/str.h"
#include <stdio.h>
#include <string.h>

/* ------------------------------------------------------------------------------------------------ the selection */
static void t_mode_select(void)
{
	const struct omcid_persona *own = omcid_persona_find("ma5671a_own"), *f = omcid_persona_find("fgw6");
	const struct omcid_persona *fh = omcid_persona_stack_of("FHTT"), *hw = omcid_persona_stack_of("HWTC");
	expect(own && f, "mode: the FGW6 and the MA5671A (its own firmware) personas are in the shipped library");
	if (!own || !f)
		return;
	expect(omcid_persona_match("PTIN", "GR141IG") == f, "mode select: PTIN / GR141IG -> the FGW6 (its identity)");
	expect(omcid_persona_match("HWTC", "MA5671A-G1") == NULL && omcid_persona_match("SPGA", "SPGMAC") == NULL &&
	       omcid_persona_match(NULL, NULL) == NULL && omcid_persona_match("", "") == NULL,
	       "mode select: the ONU-G strings alone never select the MA5671A (nor does no identity)");
	/* TASKS #707 (the user, 2026-11-05): the MA5671A's own firmware is chosen only by gpon.onu.persona or an overlay's `use` — no identity, no
	 * serial selects it */
	expect(own->accept == OMCID_PA_STRICT && !omcid_persona_shape(own) && own->nids == 0 && own->omcc < 0 && own->tm < 0 &&
	       !own->ont_version && !own->nsink && !own->nclasses && !own->quirks,
	       "mode select: ma5671a_own is a strict answer persona no identity matches (an overlay's `use` only)");
	expect(omcid_persona_stack_of("PTIN") && omcid_persona_stack_of("PTIN")->answers == OMCID_PA_PROMISC &&
	       omcid_persona_stack_of("ZTEG") && omcid_persona_stack_of("ZTEG")->answers == OMCID_PA_PROMISC &&
	       hw && hw->answers == OMCID_PA_STRICT && omcid_persona_stack_of("ALCL") &&
	       omcid_persona_stack_of("ALCL")->answers == OMCID_PA_STRICT && fh && fh->answers == OMCID_PA_STRICT &&
	       omcid_persona_stack_of("SPGA") == NULL && omcid_persona_stack_of("") == NULL && omcid_persona_stack_of(NULL) == NULL,
	       "mode select: the serial makers' stacks (W1081-W1083, W1088); another maker or none -> no stack");
	/* W1091: what each stack APPLIES — Huawei's facts are maker consensus, FiberHome's rest on one image (provisional: listed,
	 * never applied) */
	expect(hw && hw->nknown > 150 && hw->nrefusals >= 2 && hw->nclasses >= 2 && !hw->nprovisional && fh && !fh->nknown &&
	       !fh->nsuccess && fh->nprovisional >= 2, "mode select: the Huawei stack applies its maker facts; FiberHome's one "
	       "image is provisional (known / success classes listed, not applied)");
	/* TASKS #707 (W1086: 0x85 in every Huawei ONT build read): the Huawei stack presents OMCC 0x85; no other stack names one */
	expect(hw && hw->omcc == 0x85 && fh && fh->omcc < 0 && omcid_persona_stack_of("PTIN")->omcc < 0 &&
	       omcid_persona_stack_of("ZTEG")->omcc < 0 && omcid_persona_stack_of("ALCL")->omcc < 0,
	       "mode select: the Huawei stack presents OMCC 0x85 (133), the other stacks none");
}
OMCID_UTEST(t_mode_select);

/* ------------------------------------------------------------------------------------------------ the configuration */
struct mkv { const char *k, *v; };
static const struct mkv *g_uci, *g_env;
static long m_uci(void *user, const char *path, char *out, u32 cap)
{
	(void)user;
	for (const struct mkv *p = g_uci; p && p->k; p++)
		if (str_eq(p->k, path))
			return (long)strlcpy(out, p->v, cap);
	return -1;
}
static int m_env(void *user, const char *name, char *out, u32 cap)
{
	(void)user;
	for (const struct mkv *p = g_env; p && p->k; p++)
		if (str_eq(p->k, name)) {
			strlcpy(out, p->v, cap);   /* the value (omcid_main.c hook_env_get) */
			return 0;
		}
	return -16;
}
static bool m_file(void *user, const char *path)
{
	(void)user;
	return str_eq(path, "/etc/mibs/data_1g_8q_us1280_ds512.ini") || str_eq(path, "/etc/mibs/data_1v_8q.ini");
}
static void m_resolve(struct omcid_cfg *c, const struct mkv *uci, const struct mkv *env)
{
	struct omcid_cfg_io io = { NULL, m_uci, m_env, m_file, NULL };
	g_uci = uci;
	g_env = env;
	omcid_cfg_resolve(c, 0, &io);
}

static void t_mode_config(void)
{
	static struct omcid_cfg c;
	/* the household's shape: the stick's identity, a PTIN serial configured (cloned from the operator's ONT) */
	static const struct mkv hh[] = { { "gpon.onu.vendor_id", "HWTC" }, { "gpon.onu.equipment_id", "MA5671A-G1" },
					 { "gpon.onu.nSerial", "PTIN0000A001" }, { NULL, NULL } };
	static const struct mkv fac[] = { { "gSerial", "HWTC0000B002" }, { NULL, NULL } };
	static const struct mkv own_env[] = { { "nSerial", "HWTC0000B002" }, { "gSerial", "HWTC0000B002" }, { NULL, NULL } };
	static const struct mkv veip[] = { { "gpon.onu.uni_type", "veip" }, { "gpon.onu.pon_slot", "3" }, { NULL, NULL } };
	static const struct mkv cloned[] = { { "gpon.onu.nSerial", "HWTC0000C003" }, { NULL, NULL } };
	static const struct mkv hexsn[] = { { "gpon.onu.nSerial", "485754430000b002" }, { NULL, NULL } };
	static const struct mkv fgw6[] = { { "gpon.onu.vendor_id", "PTIN" }, { "gpon.onu.equipment_id", "GR141IG" }, { NULL, NULL } };
	static const struct mkv omcc_own[] = { { "gpon.onu.omcc_version", "160" }, { NULL, NULL } };
	static const struct mkv omcc_130[] = { { "gpon.onu.omcc_version", "130" }, { NULL, NULL } };
	static const struct mkv omcc_bad[] = { { "gpon.onu.omcc_version", "138" }, { NULL, NULL } };

	m_resolve(&c, hh, fac);
	expect(c.persona == NULL && str_eq(c.serial_prefix, "PTIN") && omcid_cfg_persona(&c) == NULL &&
	       c.tmpl_src == OMCID_SRC_AUTO && c.id.omcc == -1 && c.omcc_by == OMCID_OMCC_BY_RUN,
	       "mode config: the household (HWTC / MA5671A-G1, a PTIN serial) -> no persona: the default policy; maker from the "
	       "serial PTIN; the OMCC version omcid runs");
	{
		static char buf[4096];
		struct omcid_rbjson j;
		strbuf sb;
		const struct omcid_rb_ops *rb;
		sb_init(&sb, buf, sizeof buf);
		rb = omcid_rbjson_init(&j, &sb, true);
		rb->table_open(rb->u, NULL);
		omcid_persona_render(rb, NULL, NULL, NULL, 0, c.serial_prefix, omcid_cfg_stack(&c), c.lib, NULL);
		rb->table_close(rb->u);
		expect(!sb.overflow && strstr(buf, "\"accept\":\"default\"") && strstr(buf, "maker from the serial: PTIN") &&
		       strstr(buf, "\"maker_code\":\"PTIN\"") && strstr(buf, "\"maker\":\"Altice Labs\"") &&
		       strstr(buf, "\"stack_answers\":\"promiscuous\"") && !strstr(buf, "\"own\"") && !strstr(buf, "0000A001") &&
		       !strstr(buf, "B002"), "mode config: omcid.json says the rule, why, the serial's maker — never the rest of it");
		if (!strstr(buf, "maker from the serial: PTIN"))
			SAY("  %s\n", buf);
	}
	/* TASKS #707 (the user, 2026-11-05): the stick's OWN serial is a Huawei ONT's — the huawei stack, its OMCC 0x85
	 * presented; the module's template and layout stay (a stack never shapes the MIB) */
	m_resolve(&c, veip, own_env);
	expect(c.persona == NULL && c.persona_seen == NULL && str_eq(c.serial_prefix, "HWTC") && omcid_cfg_stack(&c) &&
	       str_eq(omcid_cfg_stack(&c)->name, "huawei") && c.tmpl_src == OMCID_SRC_AUTO &&
	       str_eq(c.tmpl, "/etc/mibs/data_1v_8q.ini") && c.xf.slot == 3 && c.persona_nignored == 0 && c.id.omcc == 0x85 &&
	       c.omcc_by == OMCID_OMCC_BY_STACK && c.omcc_src == OMCID_SRC_DEFAULT,
	       "mode config: the env's nSerial equal to gSerial (the stick's own) -> the Huawei stack, OMCC 0x85 presented, no "
	       "device; its template and layout stay");
	m_resolve(&c, NULL, fac);
	expect(c.persona == NULL && omcid_cfg_stack(&c) && str_eq(omcid_cfg_stack(&c)->name, "huawei") && c.id.omcc == 0x85,
	       "mode config: no serial configured anywhere but the factory one -> the Huawei stack, not the MA5671A");
	{
		static const struct mkv named[] = { { "gpon.onu.mib_file", "data_1g_8q_us1280_ds512.ini" }, { NULL, NULL } };
		m_resolve(&c, named, fac);
		expect(c.persona == NULL && c.tmpl_src == OMCID_SRC_UCI && !c.persona_why[0] && c.id.omcc == 0x85,
		       "mode config: a named template (gpon.onu.mib_file) keeps the stack's presented OMCC");
	}
	{
		/* W1079: an ANSWER persona (no template of its own: the G-010G-R, chosen by its identity) applies with any template
		 * and keeps the module's template and layout options */
		static const struct mkv g_veip[] = { { "gpon.onu.vendor_id", "ALCL" }, { "gpon.onu.equipment_id", "G-010G-R" },
						     { "gpon.onu.uni_type", "veip" }, { "gpon.onu.pon_slot", "3" }, { NULL, NULL } };
		static const struct mkv g_named[] = { { "gpon.onu.vendor_id", "ALCL" }, { "gpon.onu.equipment_id", "G-010G-R" },
						      { "gpon.onu.mib_file", "data_1g_8q_us1280_ds512.ini" }, { NULL, NULL } };
		const struct omcid_persona *g = omcid_persona_find("g010g_r");
		m_resolve(&c, g_veip, fac);
		expect(g && !omcid_persona_shape(g) && c.persona == g && c.tmpl_src == OMCID_SRC_AUTO &&
		       str_eq(c.tmpl, "/etc/mibs/data_1v_8q.ini") && c.xf.slot == 3 && c.persona_nignored == 0,
		       "mode config: an answer persona (the G-010G-R's identity) keeps the module's template and layout");
		m_resolve(&c, g_named, fac);
		expect(g && c.persona == g && c.tmpl_src == OMCID_SRC_UCI && !c.persona_why[0],
		       "mode config: an answer persona applies with a named template (gpon.onu.mib_file)");
	}
	/* the owner's explicit OMCC version always wins over the stack's; a refused one is ignored, as if empty */
	m_resolve(&c, omcc_own, fac);
	expect(c.id.omcc == -1 && c.omcc_by == OMCID_OMCC_BY_RUN && c.omcc_src == OMCID_SRC_UCI && omcid_cfg_stack(&c) &&
	       str_eq(omcid_cfg_stack(&c)->name, "huawei"), "mode config: the owner's omcc_version 160 wins over the Huawei "
	       "stack's 0x85 (presented: the one omcid runs)");
	m_resolve(&c, omcc_130, fac);
	expect(c.id.omcc == -1 && c.omcc_src == OMCID_SRC_UCI, "mode config: the owner's omcc_version 130 (what the stock firmware "
	       "sent for an unknown code) wins over the stack's");
	m_resolve(&c, omcc_bad, fac);
	expect(c.omcc_bad && c.omcc_src == OMCID_SRC_DEFAULT && c.id.omcc == 0x85 && c.omcc_by == OMCID_OMCC_BY_STACK,
	       "mode config: a refused omcc_version (138) is ignored, as if empty -> the stack's 0x85 is presented");
	{
		/* a serial cloned into the env (fw_setenv nSerial, the stock-era way): the env's nSerial is the one in use */
		static const struct mkv env_clone[] = { { "nSerial", "PTIN0000A001" }, { "gSerial", "HWTC0000B002" }, { NULL, NULL } };
		m_resolve(&c, NULL, env_clone);
		expect(c.persona == NULL && str_eq(c.serial_prefix, "PTIN") && c.id.omcc == -1,
		       "mode config: a serial cloned into the env's nSerial is the one in use -> PTIN, not the stick's own");
	}
	m_resolve(&c, cloned, fac);
	expect(c.persona == NULL && str_eq(c.serial_prefix, "HWTC") && omcid_cfg_stack(&c) &&
	       str_eq(omcid_cfg_stack(&c)->name, "huawei") && c.id.omcc == 0x85,
	       "mode config: a cloned HWTC serial -> the Huawei stack (maker consensus), as the factory one");
	m_resolve(&c, hh, fac);
	expect(omcid_cfg_stack(&c) && str_eq(omcid_cfg_stack(&c)->name, "ptin") && !omcid_cfg_stack(&c)->nknown &&
	       !omcid_cfg_stack(&c)->nrefusals && !omcid_cfg_stack(&c)->nclasses,
	       "mode config: the household's PTIN serial -> the PTIN stack, which applies nothing (one image: provisional)");
	m_resolve(&c, hexsn, fac);
	expect(c.persona == NULL && str_eq(c.serial_prefix, "HWTC") && omcid_cfg_stack(&c) &&
	       str_eq(omcid_cfg_stack(&c)->name, "huawei"), "mode config: the 16-hex notation of an HWTC serial -> HWTC");
	m_resolve(&c, fgw6, own_env);
	expect(c.persona == omcid_persona_find("fgw6") && c.id.omcc == 134 && c.omcc_by == OMCID_OMCC_BY_DEVICE,
	       "mode config: an identity a persona names comes first (the FGW6), and so does its OMCC over the stack's");
	m_resolve(&c, NULL, NULL);
	expect(c.persona == NULL && !c.serial_prefix[0] && omcid_cfg_stack(&c) == NULL && c.id.omcc == -1,
	       "mode config: no serial known -> the default policy, no stack");
	{
		struct omcid_cfg a;
		memset(&a, 0, sizeof a);   /* a start from the command line (from_uci false) */
		expect(omcid_cfg_persona(&a) == NULL, "mode config: a command-line start -> the default policy");
	}
}
OMCID_UTEST(t_mode_config);

/* ------------------------------------------------------------------------------------------------ the answers */
static struct omci_ctx C;
static struct mib M;
static struct cap K;
static u16 g_tci = 0x6000;
static u32 g_fail_cmd;                 /* the request the fake driver refuses (0 = none) */
static u32 g_issued;

static int md_issue(struct omci_ctx *ctx, u32 cmd, void *data, u32 size)
{
	u32 *w = (u32 *)data;
	g_issued++;
	if (g_fail_cmd && cmd == g_fail_cmd)
		return -1;   /* the driver refuses it (a GPE table full) */
	switch (cmd) {
	case OMCID_IOC_GPE_TAGGING_FILTER_CREATE:
		w[0] = 3;
		return 0;
	case OMCID_IOC_GPE_TAGGING_FILTER_DELETE:
	case OMCID_IOC_GPE_EXT_VLAN_GET:
	case OMCID_IOC_GPE_EXT_VLAN_SET:
	case OMCID_IOC_GPE_EXT_VLAN_CUSTOM_GET:
	case OMCID_IOC_GPE_EXT_VLAN_CUSTOM_SET:
	case OMCID_IOC_GPE_PARSER_CFG_GET:
	case OMCID_IOC_GPE_PARSER_CFG_SET:
	case OMCID_IOC_GPE_SCE_CONSTANTS_GET:
	case OMCID_IOC_GPE_SCE_CONSTANTS_SET:
		if ((cmd >> 29) & 2u)
			memset(data, 0, size);
		return 0;
	default:
		return cap_issue(ctx, cmd, data, size);
	}
}

static void mfix(const struct omcid_persona *p)
{
	static const u8 zero4[4];
	omcid_persona_set(NULL);
	omcid_persona_set(p);
	omcid_persona_stack_set(NULL);   /* W1091: a test that wants a stack sets it after mfix */
	mib_init(&M);
	cap_ctx(&C, &M, &K);
	K.fake = true;
	g_fail_cmd = 0;
	C.dev_issue = md_issue;
	omcid_olt_vendor_set(zero4);
	omcid_omcc_version_set(0xa0);
	omci_tbl_clock_set(NULL);
	omcid_svc_doc_at(NULL);
	omcid_svc_init(&C);
	(void)omcid_mib_origin(&M, OMCID_ORIGIN_OLT);
	(void)mib_me_create(&M, 11, 0x0101, NULL);
	(void)omci_map_explicit(&C, OMCI_MAP_PPTPETHUNI, 0x0101, 0);
	(void)mib_me_create(&M, 256, 0, NULL);
	(void)mib_me_create(&M, 257, 0, NULL);
}

static struct omci_msg g_r;
static u8 g_rsp[OMCI_FRAME_MAX];
static u8 msend(u8 action, u16 cls, u16 inst, const u8 *c, u32 n)
{
	int rc = xfer(&C, &M, g_tci++, action, cls, inst, c, n, g_rsp, &g_r);
	return rc == 0 && g_r.content_len ? g_r.content[0] : 0xff;
}
static u8 get1(u16 cls, u16 inst, u16 mask)
{
	u8 c[2];
	set_be16(c, mask);
	return msend(OMCI_ACT_GET, cls, inst, c, 2);
}
static void bport(u16 bp)
{
	u8 c[17];
	msbp_content(c, 1, 0, 0x8000, 0, 300);
	(void)msend(OMCI_ACT_CREATE, 45, 1, c, 17);
	mbpcd_content(c, 1, 1, 0x0101, 0);
	c[2] = 1;
	expect(msend(OMCI_ACT_CREATE, 47, bp, c, 14) == 0, "mode: fixture bridge port");
}
static u8 f84(u16 inst, u16 vid, u8 op)
{
	u8 c[26];
	memset(c, 0, sizeof c);
	set_be16(c, vid);
	c[24] = op;
	c[25] = 1;
	return msend(OMCI_ACT_CREATE, 84, inst, c, 26);
}

/* the W1066 corpus refusals: [0] Create 292, [1] Create 84 with no ME 47, [2] Set of PPTP 0x0102 (absent), [3] a refused
 * value on an ME the module has (ME 84 forward operation 0x40), [4] the Get of the PPTP just Set */
static void refusals(u8 out[5])
{
	u8 c[32];
	memset(c, 0, sizeof c);
	set_be16(c, 7);
	out[0] = msend(OMCI_ACT_CREATE, 292, 0x0101, c, 2);
	out[1] = f84(0x0e01, 100, 0x10);
	memset(c, 0, sizeof c);
	c[0] = 0x81; c[3] = 0x06; c[4] = 0x60;
	out[2] = msend(OMCI_ACT_SET, 11, 0x0102, c, 5);
	bport(0x0101);
	(void)f84(0x0101, 100, 0x10);
	memset(c, 0, sizeof c);
	c[0] = 0x40; c[2] = 0x40;
	out[3] = msend(OMCI_ACT_SET, 84, 0x0101, c, 3);
	out[4] = get1(11, 0x0102, 0x8000);
}

static void t_mode_strict(void)
{
	static const char *const names[] = { "ma5671a_own" };
	u8 got[5];
	u32 total = 0;
	for (u32 i = 0; i < ARRAY_LEN(names); i++) {
		char what[160];
		mfix(omcid_persona_find(names[i]));
		refusals(got);
		snprintf(what, sizeof what, "mode strict: %s answers as before the default policy (292 4, 84 with no 47 3, absent "
			 "PPTP 5, refused value 3, the PPTP's Get 5), nothing stored, nothing in the accept record", names[i]);
		expect(got[0] == OMCI_MR_UNKNOWN_ME && got[1] == OMCI_MR_PARAM_ERR && got[2] == OMCI_MR_UNKNOWN_ME_INST &&
		       got[3] == OMCI_MR_PARAM_ERR && got[4] == OMCI_MR_UNKNOWN_ME_INST && omcid_accept_stored(NULL) == 0 &&
		       omcid_persona_notes(NULL, &total) == 0 && total == 0, what);
		if (got[0] != OMCI_MR_UNKNOWN_ME || got[3] != OMCI_MR_PARAM_ERR)
			SAY("  %s: %u %u %u %u %u\n", names[i], got[0], got[1], got[2], got[3], got[4]);
	}
	mfix(NULL);
	refusals(got);
	expect(got[0] == 0 && got[1] == 0 && got[2] == 0 && got[3] == 0 && got[4] == 0 && omcid_accept_stored(NULL) == 4,
	       "mode strict: (the same requests under the default policy are answered done, stored and read back)");
	omcid_persona_set(NULL);
}
OMCID_UTEST(t_mode_strict);

/* ------------------------------------------------------------------------------------------------ coherence */
static void t_mode_coherence(void)
{
	u8 c[32];
	mfix(NULL);
	memset(c, 0, sizeof c);
	c[0] = 0x81; c[2] = 0; c[3] = 0x06; c[4] = 0x60;                       /* PPTP attrs 1 + 8: type 0, MFS 1632 */
	expect(msend(OMCI_ACT_SET, 11, 0x0102, c, 5) == OMCI_MR_OK && omcid_accept_kind(11, 0x0102, NULL) == 2,
	       "mode coherence: a Set of PPTP 0x0102 the module lacks -> 0 (configured)");
	expect(get1(11, 0x0102, 0x0100) == OMCI_MR_OK && get_be16(g_r.content + 1) == 0x0100 && get_be16(g_r.content + 3) == 0x0660,
	       "mode coherence: its Get reads back what was set (MFS 1632) — never Set 0 / Get 5");
	memset(c, 0, sizeof c);
	c[0] = 0x80; c[2] = 0x55;
	expect(msend(OMCI_ACT_SET, 65302, 0, c, 3) == OMCI_MR_OK && get1(65302, 0, 0x8000) == OMCI_MR_OK &&
	       get_be16(g_r.content + 1) == 0x8000 && g_r.content[3] == 0x55,
	       "mode coherence: a class omcid lacks, Set then Get of that mask -> the bytes as set");
	omcid_persona_set(NULL);
}
OMCID_UTEST(t_mode_coherence);

/* ------------------------------------------------------------------------------------------------ probes */
static bool noted(u16 cls, u16 inst, u8 action, u8 result)
{
	const struct omcid_persona_note *nt;
	u32 n = omcid_persona_notes(&nt, NULL);
	for (u32 i = 0; i < n; i++)
		if (nt[i].cls == cls && nt[i].inst == inst && nt[i].action == action && nt[i].result == result)
			return true;
	return false;
}

static void t_mode_probe(void)
{
	u8 c[4] = { 0 };
	mfix(NULL);
	expect(get1(11, 0x0103, 0x0100) == OMCI_MR_OK && get_be16(g_r.content + 1) == 0x0100 && get_be16(g_r.content + 3) == 0 &&
	       omcid_accept_kind(11, 0x0103, NULL) == 0 && noted(11, 0x0103, OMCI_ACT_GET, OMCI_MR_UNKNOWN_ME_INST),
	       "mode probe: a Get of a PPTP nobody created -> 0 with its layout's defaults, not stored, recorded (omcid's 5)");
	expect(get1(441, 0, 0x8000) == OMCI_MR_OK && get_be16(g_r.content + 1) == 0 && noted(441, 0, OMCI_ACT_GET, OMCI_MR_UNKNOWN_ME),
	       "mode probe: a Get of a class omcid lacks (ME 441, no Nokia OLT) -> 0 with no attribute, recorded (omcid's 4)");
	expect(msend(OMCI_ACT_TEST, 11, 0x0103, c, 0) == OMCI_MR_OK && noted(11, 0x0103, OMCI_ACT_TEST, OMCI_MR_UNKNOWN_ME_INST),
	       "mode probe: a Test of it -> 0, recorded");
	/* W1091: a refusal is the STOCK ONT's (the device / the stack in force), never the OLT's maker's */
	omcid_olt_vendor_set((const u8 *)"ALCL");
	expect(get1(441, 1, 0x8000) == OMCI_MR_OK, "mode probe: ME 441 behind a Nokia (ALCL) OLT, no stock-ONT data -> faked (the "
	       "OLT's maker decides nothing)");
	mfix(omcid_persona_find("g010g_r"));
	expect(get1(441, 0, 0x8000) == OMCI_MR_UNKNOWN_ME && !noted(441, 0, OMCI_ACT_GET, OMCI_MR_UNKNOWN_ME),
	       "mode probe: the Nokia G-010G-R (its firmware has no ME 441) -> 4, omcid's own (CIG's byte for byte, W936)");
	expect(get1(65296, 0, 0x8000) == OMCI_MR_OK && get_be16(g_r.content + 1) == 0x8000 && g_r.content[3] == 1,
	       "mode probe: a Get of an ALU class the G-010G-R has (65296 attribute 1) -> its layout and its own default (1)");
	expect(get1(336, 0, 0x8000) == OMCI_MR_UNKNOWN_ME_INST, "mode probe: a class omcid has and the G-010G-R lacks (336) -> "
	       "omcid's own answer, not faked");
	expect(msend(OMCI_ACT_CREATE, 441, 1, c, 0) == OMCI_MR_UNKNOWN_ME && omcid_accept_kind(441, 1, NULL) == 0,
	       "mode probe: a Create of a class the G-010G-R lacks (441) -> omcid's 4, nothing stored");
	expect(msend(OMCI_ACT_CREATE, 21, 0x0101, c, 0) == OMCI_MR_OK && omcid_accept_kind(21, 0x0101, NULL) == 1,
	       "mode probe: a Create of a class the G-010G-R has and omcid lacks (21, CES service profile) -> done, stored");
	mfix(NULL);
	omcid_persona_stack_set(omcid_persona_stack_of("HWTC"));
	expect(get1(441, 0, 0x8000) == OMCI_MR_UNKNOWN_ME, "mode probe: a cloned Huawei serial (no Huawei stack has ME 441) -> 4");
	expect(get1(350, 0, 0x0200) == OMCI_MR_OK && get_be16(g_r.content + 1) == 0x0200 && g_r.content[3] == 0,
	       "mode probe: Huawei ME 350 attribute 7 -> 00 0200 00 (the maker's MIB value, W942: what the Huawei OLT accepts)");
	expect(get1(350, 0, 0x0004) == OMCI_MR_OK && get_be16(g_r.content + 3) == 0x0108 && get_be16(g_r.content + 5) == 0x0108,
	       "mode probe: ME 350 attribute 14 -> 01080108 (Huawei's MA5671A default)");
	expect(get1(373, 0, 0x0004) == OMCI_MR_OK && g_r.content[3] == 3, "mode probe: Huawei ME 373 attribute 14 -> 3");
	expect(msend(OMCI_ACT_CREATE, 350, 1, c, 0) == OMCI_MR_NOT_SUPPORTED &&
	       msend(OMCI_ACT_SET, 373, 0, (const u8 *)"\x00\x04\x01", 3) == OMCI_MR_NOT_SUPPORTED,
	       "mode probe: a Create of 350 / a Set of 373 -> 2 (no handler: 16 of 16 Huawei stacks), nothing stored");
	expect(omcid_accept_kind(350, 1, NULL) == 0 && omcid_accept_kind(373, 0, NULL) == 0,
	       "mode probe: the Huawei refusals store nothing");
	omcid_persona_stack_set(NULL);
	omcid_olt_vendor_set((const u8 *)"ZTEG");
	expect(msend(OMCI_ACT_TEST, 247, 1, c, 0) == OMCI_MR_OK, "mode probe: ME 247's Test behind a ZTE OLT, no stock-ONT data -> "
	       "faked");
	mfix(omcid_persona_find("zte_f601"));
	expect(msend(OMCI_ACT_TEST, 247, 1, c, 0) != OMCI_MR_OK && !noted(247, 1, OMCI_ACT_TEST, OMCI_MR_UNKNOWN_ME_INST) &&
	       !noted(247, 1, OMCI_ACT_TEST, OMCI_MR_UNKNOWN_ME),
	       "mode probe: the ZTE F601 (it refuses ME 247's Test) keeps omcid's answer, not recorded");
	expect(get1(247, 0, 0x2000) == OMCI_MR_OK, "mode probe: a Get of ME 247 under the F601 is answered (no refusal row names it)");
	mfix(omcid_persona_find("ma5671a_own"));
	expect(get1(11, 0x0103, 0x0100) == OMCI_MR_UNKNOWN_ME_INST && get1(441, 0, 0x8000) == OMCI_MR_UNKNOWN_ME &&
	       omcid_persona_notes(NULL, NULL) == 0, "mode probe: the strict ma5671a_own (an overlay's `use`) fakes nothing");
	omcid_persona_set(NULL);
}
OMCID_UTEST(t_mode_probe);

/* ------------------------------------------------------------------------------------------------ resource refusal */
/* a Set of an existing ME 84's filter list: its update deletes the old GPE tagging filter and creates the new one — a
 * refused create is the class's 3 (stock2 vtfd_update -13; dp_set: update failure -> 3 + the whole mask). (Its CREATE
 * ignores the update's result, as stock2's init does @0x424c72: no refusal there to report — omcid_me_vlan.c.) */
static u8 set84(u16 inst, u16 vid)
{
	u8 c[26];
	memset(c, 0, sizeof c);
	c[0] = 0x80;
	set_be16(c + 2, vid);
	return msend(OMCI_ACT_SET, 84, inst, c, 26);
}

static u8 full_table_set(const struct omcid_persona *p)
{
	u8 r;
	mfix(p);
	bport(0x0101);
	expect(f84(0x0101, 100, 0x10) == OMCI_MR_OK, "mode: fixture ME 84");
	g_fail_cmd = OMCID_IOC_GPE_TAGGING_FILTER_CREATE;
	r = set84(0x0101, 200);
	g_fail_cmd = 0;
	return r;
}

static long low_mem(void *user)
{
	(void)user;
	return 1;   /* kB available: under any floor */
}

static void t_mode_resource(void)
{
	const struct omcid_persona_refusal *rf;
	u32 total = 0, n;
	u8 r_def, r_strict, r_pro;
	/* the default policy */
	r_def = full_table_set(NULL);
	n = omcid_persona_refusals(&rf, &total);
	expect(r_def == OMCI_MR_PARAM_ERR && omcid_accept_kind(84, 0x0101, NULL) == 0 && omcid_accept_stored(NULL) == 0 &&
	       n == 1 && total == 1 && rf[0].cls == 84 && rf[0].inst == 0x0101 && rf[0].action == OMCI_ACT_SET &&
	       rf[0].cause == OMCID_RES_DRIVER && rf[0].result == r_def,
	       "mode resource: default policy — the driver has no room -> the class's own refusal (3), not stored, recorded "
	       "(cause driver)");
	if (r_def != OMCI_MR_PARAM_ERR || n != 1)
		SAY("  r_def %u, %u refusals\n", r_def, n);
	expect(f84(0x0e01, 100, 0x10) == OMCI_MR_OK && omcid_accept_kind(84, 0x0e01, NULL) == 1,
	       "mode resource: the next frame starts clean — hardware the module lacks is still answered done");
	{
		static char buf[4096];
		struct omcid_rbjson j;
		strbuf sb;
		const struct omcid_rb_ops *rb;
		sb_init(&sb, buf, sizeof buf);
		rb = omcid_rbjson_init(&j, &sb, true);
		rb->table_open(rb->u, NULL);
		omcid_persona_render(rb, NULL, NULL, NULL, 0, "", NULL, omcid_library_current(), NULL);
		rb->table_close(rb->u);
		expect(!sb.overflow && strstr(buf, "\"refused_total\":1") && strstr(buf, "\"cause\":\"driver\"") &&
		       strstr(buf, "\"instance\":257") && strstr(buf, "\"name\":\"VLAN tagging filter data\""),
		       "mode resource: omcid.json persona.refused[] names the item, its instance and the cause");
		if (!strstr(buf, "\"cause\":\"driver\""))
			SAY("  %s\n", buf);
	}
	/* a strict persona: the same answer */
	r_strict = full_table_set(omcid_persona_find("ma5671a_own"));
	expect(r_strict == r_def && omcid_persona_refusals(NULL, &total) == 1 && total == 1,
	       "mode resource: a strict persona refuses it the same way, recorded");
	/* the promiscuous persona: its OEM answers 0, the owner still sees it */
	r_pro = full_table_set(omcid_persona_find("fgw6"));
	n = omcid_persona_refusals(&rf, &total);
	expect(r_pro == OMCI_MR_OK && n == 1 && rf[0].cause == OMCID_RES_DRIVER && rf[0].result == r_def,
	       "mode resource: the promiscuous persona answers 0 (its OEM's rule), the refusal still recorded");
	omcid_persona_set(NULL);
	/* the memory floor: a growable table that may not grow marks the cause "memory" (omcid_rows) */
	{
		struct omcid_rows rows;
		memset(&rows, 0, sizeof rows);
		omcid_resource_begin();
		omcid_rows_mem_set(low_mem, NULL);
		expect(omcid_rows_fit(&rows, 1u << 20, "mode test") != 0 && omcid_resource_cause() == OMCID_RES_MEMORY,
		       "mode resource: a table refused at the memory floor marks the cause memory");
		omcid_rows_mem_set(NULL, NULL);
		omcid_rows_free(&rows);
		omcid_resource_begin();
		expect(omcid_resource_cause() == OMCID_RES_NONE, "mode resource: a new frame begins with no cause");
	}
}
OMCID_UTEST(t_mode_resource);
