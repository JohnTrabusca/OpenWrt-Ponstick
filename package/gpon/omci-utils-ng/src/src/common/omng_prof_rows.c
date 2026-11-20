/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_prof_rows.c — THE ROW GRAMMAR of the owner's identity changes: the parser, the formatter and the three word tables
 * (omng_prof_rows.h; TASKS #734, W1189 §1.3 / §1.8). PURE: no syscall, no omcid header.
 *
 * ONE VOCABULARY. The action words are the ledger's (omcid_asked.c omcid_asked_action_name), the quirk words the library
 * loader's (omcid_library.c gives each its OMCID_PQ_* bit), the fact words the kinds a persona_fact row may switch. Every
 * reader of a row calls omng_prow_parse; nothing else spells a word (the omcid unit test ties each table to its user:
 * omcid_test_persona.c t_persona_rows).
 *
 * NUMBERS: 1-5 decimal digits (an attribute number: 1-2), no sign, no blank — the agent's `answer:` grammar, kept (a leading
 * zero is taken; omng_prow_format writes none, so the canonical text of a row is one text). An answer's MASK (W1208) is 0x and
 * 1-4 hex digits, either case; omng_prow_format writes 0x and four lower-case digits.
 * A REFUSAL's reason (why) is one plain sentence of at most 160 characters: the option validator shows it after the item
 * (gpon_keys.c: `<option>: the row "<item>" is refused: <why>`), the page and the agent pass it on. */
#include "omng_prof_rows.h"
#include <stdio.h>
#include <string.h>

static const char *const QUIRK_WORDS[] = { "ext_vlan_tpid_8100", "table_get_with_others", "cp_vendor_from_mib", "cp_type_any",
					   "dyn_pwr_later", "ani_g_test_any_select", "unknown_class_4", "absent_instance_5",
					   NULL };
static const char *const ACTION_WORDS[] = { "create", "delete", "set", "get", "get_next", "get_current_data", "set_table",
					    "test", NULL };
static const char *const FACT_WORDS[] = { "known_classes", "success_classes", "absent_classes", "refusals", "fixed_answers",
					  "classes", "quirks", "ext_lengths", "omcc", NULL };
static const char *const ACCESS_WORDS[] = { "r", "rw", "absent", "present", NULL };   /* OMNG_PA_* */
static const char *const SCOPE_WORDS[] = { "device", "stack", NULL };                 /* OMNG_PS_* */

const char *const *omng_prow_quirk_words(void) { return QUIRK_WORDS; }
const char *const *omng_prow_action_words(void) { return ACTION_WORDS; }
const char *const *omng_prow_fact_words(void) { return FACT_WORDS; }

static unsigned words_n(const char *const *w)
{
	unsigned n = 0;
	while (w[n])
		n++;
	return n;
}

/* the word s[0..n) in the table: its index, or -1 */
static int word_at(const char *const *w, const char *s, size_t n)
{
	for (int i = 0; w[i]; i++)
		if (strlen(w[i]) == n && !memcmp(w[i], s, n))
			return i;
	return -1;
}

/* 1-maxdig decimal digits at *s, at most max: the value, *s past them; false = no number there, or too large */
static bool number(const char **s, unsigned maxdig, unsigned max, unsigned *out)
{
	const char *q = *s;
	unsigned v = 0, n = 0;
	while (*q >= '0' && *q <= '9' && n < maxdig) {
		v = v * 10u + (unsigned)(*q - '0');
		q++;
		n++;
	}
	if (!n || (*q >= '0' && *q <= '9') || v > max)
		return false;
	*s = q;
	*out = v;
	return true;
}

static bool no(char *why, size_t cap, const char *text)
{
	if (why && cap)
		snprintf(why, cap, "%s", text);
	return false;
}

/* +WORD | -WORD */
static bool quirk_row(const char *s, struct omng_prow *r, char *why, size_t cap)
{
	int w;
	if (s[0] != '+' && s[0] != '-')
		return no(why, cap, "a quirk is written +WORD (apply it) or -WORD (set it aside)");
	if ((w = word_at(QUIRK_WORDS, s + 1, strlen(s + 1))) < 0)
		return no(why, cap, "its word is not a quirk the module knows");
	r->on = s[0] == '+';
	r->word = (unsigned char)w;
	return true;
}

bool omng_prow_action_masked(unsigned action)
{
	return action == OMNG_PACT_SET || action == OMNG_PACT_GET || action == OMNG_PACT_GET_NEXT ||
	       action == OMNG_PACT_GET_CURRENT_DATA || action == OMNG_PACT_SET_TABLE;
}

/* 0x + 1-4 hex digits at *s (either case), 1-0xffff: the value, *s past them; false = no mask there */
static bool hex_mask(const char **s, unsigned *out)
{
	const char *q = *s;
	unsigned v = 0, n = 0;
	if (q[0] != '0' || q[1] != 'x')
		return false;
	for (q += 2; n < 5; q++, n++) {
		unsigned d = (*q >= '0' && *q <= '9') ? (unsigned)(*q - '0') : (*q >= 'a' && *q <= 'f') ? (unsigned)(*q - 'a' + 10) :
			     (*q >= 'A' && *q <= 'F') ? (unsigned)(*q - 'A' + 10) : 16u;
		if (d == 16u)
			break;
		v = v << 4 | d;
	}
	if (!n || n > 4 || !v)
		return false;
	*s = q;
	*out = v;
	return true;
}

/* CLASS.ACTION[.INSTANCE][/MASK]=RESULT */
static bool answer_row(const char *s, struct omng_prow *r, char *why, size_t cap)
{
	const char *q = s, *e;
	unsigned cls, inst = 0, mask = 0;
	int a;
	if (!number(&q, 5, 65535, &cls) || *q != '.')
		return no(why, cap, "an answer is written CLASS.ACTION=RESULT, CLASS.ACTION.INSTANCE=RESULT or either with /MASK "
			  "before the =, CLASS 0-65535");
	q++;
	e = q;
	while ((*e >= 'a' && *e <= 'z') || *e == '_')
		e++;
	if ((a = word_at(ACTION_WORDS, q, (size_t)(e - q))) < 0)
		return no(why, cap, "its ACTION is not one of create, delete, set, get, get_next, get_current_data, set_table, test");
	q = e;
	r->any_inst = 1;
	if (*q == '.') {
		q++;
		if (!number(&q, 5, 65535, &inst))
			return no(why, cap, "its INSTANCE is not a number 0-65535 (leave it out for every instance)");
		r->any_inst = 0;
	}
	if (*q == '/') {
		q++;
		if (!hex_mask(&q, &mask))
			return no(why, cap, "its MASK is not an attribute mask 0x0001-0xffff (leave it out for any mask)");
		if (!omng_prow_action_masked((unsigned)a))
			return no(why, cap, "a MASK is only for a request that carries one: set, get, get_next, get_current_data, set_table");
	}
	if (*q != '=' || !((q[1] >= '0' && q[1] <= '7') || q[1] == '9') || q[2])
		return no(why, cap, "it does not end =RESULT, a result code 0-7 or 9 (0 = done)");
	r->cls = (unsigned short)cls;
	r->inst = (unsigned short)inst;
	r->action = (unsigned char)a;
	r->mask = (unsigned short)mask;
	r->result = (unsigned char)(q[1] - '0');
	return true;
}

/* CLASS.N=r | rw | absent | present */
static bool attr_row(const char *s, struct omng_prow *r, char *why, size_t cap)
{
	const char *q = s;
	unsigned cls, n;
	int a;
	if (!number(&q, 5, 65535, &cls) || *q++ != '.')
		return no(why, cap, "an attribute change is written CLASS.N=r, CLASS.N=rw, CLASS.N=absent or CLASS.N=present, CLASS "
			  "0-65535");
	if (!number(&q, 2, 16, &n) || !n)
		return no(why, cap, "its N is not an attribute's number 1-16");
	if (*q++ != '=' || (a = word_at(ACCESS_WORDS, q, strlen(q))) < 0)
		return no(why, cap, "it does not end =r, =rw, =absent or =present");
	r->cls = (unsigned short)cls;
	r->attr = (unsigned char)n;
	r->access = (unsigned char)a;
	return true;
}

/* CLASS=absent | present */
static bool class_row(const char *s, struct omng_prow *r, char *why, size_t cap)
{
	const char *q = s;
	unsigned cls;
	int a;
	if (!number(&q, 5, 65535, &cls) || *q++ != '=' || (a = word_at(ACCESS_WORDS, q, strlen(q))) < OMNG_PA_ABSENT)
		return no(why, cap, "a class change is written CLASS=absent or CLASS=present: CLASS 0-65535");
	r->cls = (unsigned short)cls;
	r->access = (unsigned char)a;
	return true;
}

/* +SCOPE.FACT | -SCOPE.FACT */
static bool fact_row(const char *s, struct omng_prow *r, char *why, size_t cap)
{
	const char *dot = strchr(s, '.');
	int sc, f;
	if ((s[0] != '+' && s[0] != '-') || !dot || (sc = word_at(SCOPE_WORDS, s + 1, (size_t)(dot - s - 1))) < 0)
		return no(why, cap, "a fact switch is written +SCOPE.FACT (apply it) or -SCOPE.FACT (set it aside), SCOPE device or "
			  "stack");
	if ((f = word_at(FACT_WORDS, dot + 1, strlen(dot + 1))) < 0)
		return no(why, cap, "its FACT is not a fact name the module knows");
	r->on = s[0] == '+';
	r->scope = (unsigned char)sc;
	r->word = (unsigned char)f;
	return true;
}

bool omng_prow_parse(enum omng_prow_kind kind, const char *item, struct omng_prow *out, char *why, size_t cap)
{
	struct omng_prow r;
	bool ok;
	memset(&r, 0, sizeof r);
	r.kind = (unsigned char)kind;
	if (why && cap)
		why[0] = 0;
	if (!item)
		item = "";
	switch (kind) {
	case OMNG_PROW_QUIRK:  ok = quirk_row(item, &r, why, cap); break;
	case OMNG_PROW_ANSWER: ok = answer_row(item, &r, why, cap); break;
	case OMNG_PROW_ATTR:   ok = attr_row(item, &r, why, cap); break;
	case OMNG_PROW_CLASS:  ok = class_row(item, &r, why, cap); break;
	case OMNG_PROW_FACT:   ok = fact_row(item, &r, why, cap); break;
	default:               ok = no(why, cap, "not a kind of row"); break;
	}
	if (ok && out)
		*out = r;
	return ok;
}

void omng_prow_format(const struct omng_prow *r, char *out, size_t cap)
{
	if (!out || !cap)
		return;
	out[0] = 0;
	if (!r)
		return;
	switch (r->kind) {
	case OMNG_PROW_QUIRK:
		if (r->word < words_n(QUIRK_WORDS))
			snprintf(out, cap, "%c%s", r->on ? '+' : '-', QUIRK_WORDS[r->word]);
		break;
	case OMNG_PROW_ANSWER:
	{
		char inst[8] = "", mask[8] = "";
		if (r->action >= OMNG_PACT__N)
			break;
		if (!r->any_inst)
			snprintf(inst, sizeof inst, ".%u", (unsigned)r->inst);
		if (r->mask)
			snprintf(mask, sizeof mask, "/0x%04x", (unsigned)r->mask);
		snprintf(out, cap, "%u.%s%s%s=%u", (unsigned)r->cls, ACTION_WORDS[r->action], inst, mask, (unsigned)r->result);
		break;
	}
	case OMNG_PROW_ATTR:
		if (r->access <= OMNG_PA_PRESENT)
			snprintf(out, cap, "%u.%u=%s", (unsigned)r->cls, (unsigned)r->attr, ACCESS_WORDS[r->access]);
		break;
	case OMNG_PROW_CLASS:
		if (r->access == OMNG_PA_ABSENT || r->access == OMNG_PA_PRESENT)
			snprintf(out, cap, "%u=%s", (unsigned)r->cls, ACCESS_WORDS[r->access]);
		break;
	case OMNG_PROW_FACT:
		if (r->scope <= OMNG_PS_STACK && r->word < words_n(FACT_WORDS))
			snprintf(out, cap, "%c%s.%s", r->on ? '+' : '-', SCOPE_WORDS[r->scope], FACT_WORDS[r->word]);
		break;
	default:
		break;
	}
}
