/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test_onu3g.c — TASKS #664 (W936, port_scoping/a4_specs/W936_664_onu3g_oem_answer.md): a Nokia/ALCL OLT reads ONU3-G
 * (ME 441) attribute 2 after every software-image read. The operator's own ONT (CIG's 3FE49717AOCK38, the image that OLT pushes)
 * refuses it: its receive path (MecMgr 0x4c84fc) finds no MIB table for the class (MIB_GetTableIndexByClassId = 0), names 441 only
 * to keep the refusal out of its flash log (@0x4c87ac), and answers omci_ResponseMsg(msg, 4, 1): the 32 content bytes zeroed, byte
 * 0 = 4 (unknown ME), AK set, AR clear; the sender frames it as a 48-byte baseline message, trailer 0x00000028 + the CRC
 * (W936 §2). Our answer must be THAT frame, byte for byte — built here independently of omcid's codec (the CRC included).
 *
 *   t_onu3g_oem       always: one Get 441 inst 0 mask 0x4000 through msg_handle on the PPTP template's daemon MIB
 *   t_onu3g_recorded  with OMCID_ONU3G_RECORDINGS=<trace>[:<trace>…] (make test-omcid-onu3g): every Get of class 441 in sudo's
 *                     recorded session, with its own TCI / instance / mask; the recording's answers must be 4 + mask 0 (what
 *                     the trace decodes) and ours the OEM frame
 */
#include "omcid_test.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ONU3G_CLASS 441u

/* ITU-T I.363.5 CRC-32 (AAL5: poly 0x04C11DB7 MSB-first, init and final XOR 0xFFFFFFFF), written here so the expected frame
 * does not come from the codec under test */
static u32 crc_aal5_ref(const u8 *p, u32 n)
{
	u32 c = 0xffffffffu;
	for (u32 i = 0; i < n; i++) {
		c ^= (u32)p[i] << 24;
		for (int b = 0; b < 8; b++)
			c = (c & 0x80000000u) ? (c << 1) ^ 0x04c11db7u : c << 1;
	}
	return ~c;
}

/* the OEM ONT's answer to a baseline request it does not know the class of (W936 §2) */
static void oem_unknown_me(u8 *f, u16 tci, u8 action, u16 cls, u16 inst)
{
	u32 crc;
	memset(f, 0, OMCI_BASELINE_LEN);
	f[0] = (u8)(tci >> 8);
	f[1] = (u8)tci;
	f[2] = (u8)(0x20u | action);          /* AK set, AR / DB clear */
	f[3] = 0x0a;                          /* baseline device id */
	f[4] = (u8)(cls >> 8);
	f[5] = (u8)cls;
	f[6] = (u8)(inst >> 8);
	f[7] = (u8)inst;
	f[8] = 4;                             /* result: unknown ME; content bytes 9..39 (attribute mask included) zero */
	f[43] = 0x28;                         /* trailer: CPCS-UU 0, CPI 0, length 0x0028 */
	crc = crc_aal5_ref(f, OMCI_BASELINE_LEN - 4);
	f[44] = (u8)(crc >> 24);
	f[45] = (u8)(crc >> 16);
	f[46] = (u8)(crc >> 8);
	f[47] = (u8)crc;
}

/* our answer to Get <cls> <inst> <mask> with this TCI, in the daemon environment; its length, or <= 0 = no answer */
static int ours_get(u16 tci, u16 cls, u16 inst, u16 mask, u8 *rsp, u32 cap)
{
	u8 req[OMCI_BASELINE_LEN], c[2];
	c[0] = (u8)(mask >> 8);
	c[1] = (u8)mask;
	if (mk_req(req, tci, OMCI_ACT_GET, cls, inst, c, 2) != OMCI_BASELINE_LEN)
		return -1;
	return msg_handle(omcid_test_cli_ctx(), omcid_test_cli_mib(), req, OMCI_BASELINE_LEN, rsp, cap);
}

static bool same_as_oem(u16 tci, u16 inst, u16 mask)
{
	u8 rsp[OMCI_FRAME_MAX], want[OMCI_BASELINE_LEN];
	int n = ours_get(tci, ONU3G_CLASS, inst, mask, rsp, sizeof rsp);
	oem_unknown_me(want, tci, OMCI_ACT_GET, ONU3G_CLASS, inst);
	return n == OMCI_BASELINE_LEN && memcmp(rsp, want, OMCI_BASELINE_LEN) == 0;
}

static void t_onu3g_oem(void)
{
	static const u8 kat[] = "123456789";
	u8 req[OMCI_BASELINE_LEN], c[2] = { 0x40, 0x00 };
	/* the reference CRC: its known answer (CRC-32/BZIP2 = the AAL5 CRC, check value 0xFC891918), and it agrees with the MIC the
	 * request builder writes (two implementations, one result) */
	expect(crc_aal5_ref(kat, 9) == 0xfc891918u, "onu3g: the reference AAL5 CRC gives its known answer");
	expect(mk_req(req, 0x559e, OMCI_ACT_GET, ONU3G_CLASS, 0, c, 2) == OMCI_BASELINE_LEN &&
	       get_be32(req + 44) == crc_aal5_ref(req, 44), "onu3g: the reference CRC = the codec's MIC on a request");
	if (!omcid_test_cli_env("mibs/data_1g_8q_us1280_ds512.ini")) {
		expect(0, "onu3g: the PPTP template's daemon MIB builds");
		return;
	}
	expect(mib_class_lookup(omcid_test_cli_mib(), ONU3G_CLASS) == NULL,
	       "onu3g: ME 441 is no class of omcid's MIB (no shipped model class, every shipped virtual off)");
	expect(same_as_oem(0x559e, 0, 0x4000),
	       "onu3g: Get 441 inst 0 mask 0x4000 -> the OEM ONT's frame (result 4 unknown ME, mask 0, every content byte 0)");
	/* the same refusal for the other TCI priority and every attribute the OLT could ask (CIG answers before reading the mask) */
	expect(same_as_oem(0x8001, 0, 0x4000) && same_as_oem(0x0001, 0, 0xffc0) && same_as_oem(0x0002, 1, 0x8000),
	       "onu3g: Get 441, any TCI / mask / instance -> the OEM ONT's frame");
	omcid_test_cli_env_end();
}
OMCID_UTEST(t_onu3g_oem);

/* "#N t=..s down OLT>ONU tci=0xTTTT Get request class 441 inst 0xIIII mask 0xMMMM" and its "up ... Get response class 441 inst
 * 0xIIII result R (...) mask 0xMMMM" (omci_trace's text; the scrubbed copy keeps these fields) */
static void t_onu3g_recorded(void)
{
	const char *list = getenv("OMCID_ONU3G_RECORDINGS");
	char paths[4096], *save = NULL, nm[512];
	if (!list || !*list)
		return;
	strlcpy(paths, list, sizeof paths);
	SAY("onu3g recorded | trace | Get 441 requests | answered (recording) | recorded 4 + mask 0 | ours = the OEM frame\n");
	for (char *p = strtok_r(paths, ":", &save); p; p = strtok_r(NULL, ":", &save)) {
		const char *base = strrchr(p, '/') ? strrchr(p, '/') + 1 : p;
		FILE *f = fopen(p, "r");
		char line[1024];
		static struct { u16 tci, inst, mask; bool answered, rec_ok; } q[4096];
		u32 nq = 0, answered = 0, rec_ok = 0, ours_ok = 0, overflow = 0;
		bool envok;
		snprintf(nm, sizeof nm, "onu3g recorded: %s opens", base);
		expect(f != NULL, nm);
		if (!f)
			continue;
		while (fgets(line, sizeof line, f)) {
			unsigned tci, cls, inst, mask, res;
			const char *t = strstr(line, " tci=0x");
			if (!t)
				continue;
			if (strstr(line, " down OLT>ONU ") &&
			    sscanf(t, " tci=0x%x Get request class %u inst 0x%x mask 0x%x", &tci, &cls, &inst, &mask) == 4 &&
			    cls == ONU3G_CLASS) {
				if (nq == sizeof q / sizeof q[0]) {
					overflow++;
					continue;
				}
				q[nq].tci = (u16)tci;
				q[nq].inst = (u16)inst;
				q[nq].mask = (u16)mask;
				q[nq].answered = q[nq].rec_ok = false;
				nq++;
				continue;
			}
			if (strstr(line, " up ONU>OLT ") &&
			    sscanf(t, " tci=0x%x Get response class %u inst 0x%x result %u", &tci, &cls, &inst, &res) == 4 &&
			    cls == ONU3G_CLASS) {
				const char *m = strstr(t, ") mask 0x");
				unsigned rmask = 0xffffffffu;
				if (m)
					(void)sscanf(m, ") mask 0x%x", &rmask);
				/* pair with the latest unanswered request of this TCI */
				for (u32 i = nq; i-- > 0;)
					if (q[i].tci == (u16)tci && !q[i].answered) {
						q[i].answered = true;
						q[i].rec_ok = res == 4 && rmask == 0 && inst == q[i].inst;
						break;
					}
			}
		}
		fclose(f);
		envok = omcid_test_cli_env("mibs/data_1g_8q_us1280_ds512.ini");
		expect(envok, "onu3g recorded: the PPTP template's daemon MIB builds");
		for (u32 i = 0; i < nq; i++) {
			answered += q[i].answered;
			rec_ok += q[i].rec_ok;
			ours_ok += envok && same_as_oem(q[i].tci, q[i].inst, q[i].mask);
		}
		if (envok)
			omcid_test_cli_env_end();
		SAY("onu3g recorded | %s | %u | %u | %u | %u\n", base, nq, answered, rec_ok, ours_ok);
		snprintf(nm, sizeof nm, "onu3g recorded: %s holds Get 441 requests (%u), every one answered in the recording", base, nq);
		expect(nq > 0 && overflow == 0 && answered == nq, nm);
		snprintf(nm, sizeof nm, "onu3g recorded: %s — the recording answered all %u with 4 (unknown ME) and mask 0", base, nq);
		expect(rec_ok == nq, nm);
		snprintf(nm, sizeof nm, "onu3g recorded: %s — ours answers all %u with the OEM ONT's frame, byte for byte", base, nq);
		expect(nq > 0 && ours_ok == nq, nm);
	}
}
OMCID_UTEST(t_onu3g_recorded);
