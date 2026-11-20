/* SPDX-License-Identifier: GPL-2.0-only */
/* omng_prof_rows.h — THE ROW GRAMMAR of the owner's identity changes (TASKS #734; the build spec
 * port_scoping/a4_specs/W1189_identity_build_spec.md §1.3, §1.8). PURE: no syscall, no omcid header.
 *
 * WHAT: the list options of gpon.onu that change what the OLT sees hold one ROW per item. ONE grammar and ONE validator for
 * every reader and writer of them — the option validator (gpon_keys.c gk_check, per ITEM), the library loader
 * (omcid_library.c: the quirk words of a device / stack entry), omcid's resolver (omcid_profile.h) and, through gk_form_spec's
 * `prow:<kind>:<words>` forms, LuCI's validators and the agent's reference.
 *
 *   option                 kind            one item is
 *   gpon.onu.persona_quirk   OMNG_PROW_QUIRK   +WORD | -WORD                    WORD = one of omng_prow_quirk_words()
 *   gpon.onu.persona_answer  OMNG_PROW_ANSWER  CLASS.ACTION[.INSTANCE][/MASK]=RESULT   CLASS / INSTANCE 0-65535 (decimal), ACTION =
 *                                                                              one of omng_prow_action_words(), RESULT 0-7 or 9;
 *                                                                              MASK (W1208) 0x + 1-4 hex digits, 0x0001-0xffff: the
 *                                                                              request's attribute mask must EQUAL it (absent = any
 *                                                                              mask) — only for an action whose request carries one
 *                                                                              (set get get_next get_current_data set_table)
 *   gpon.onu.persona_attr    OMNG_PROW_ATTR    CLASS.N=r | rw | absent | present   N 1-16
 *   gpon.onu.persona_class   OMNG_PROW_CLASS   CLASS=absent | present
 *   gpon.onu.persona_fact    OMNG_PROW_FACT    +SCOPE.FACT | -SCOPE.FACT         SCOPE device | stack, FACT = one of
 *                                                                              omng_prow_fact_words()
 * No item holds a blank (a C reader gets a list joined by one space). What only omcid can judge (an attr row's class is one
 * it models) is the resolver's: the parser takes any class 0-65535.
 *
 * THE PARSED ROW (struct omng_prow) — the members a kind does not use are 0:
 *   kind      OMNG_PROW_*
 *   on        QUIRK: 1 = +WORD (the quirk applies), 0 = -WORD (set aside) · FACT: 1 = +SCOPE.FACT (apply a provisional fact),
 *             0 = -SCOPE.FACT (set the fact aside)
 *   word      QUIRK: the index of WORD in omng_prow_quirk_words() · FACT: the index of FACT in omng_prow_fact_words()
 *   scope     FACT: OMNG_PS_DEVICE | OMNG_PS_STACK
 *   cls       ANSWER / ATTR / CLASS: the ME class
 *   action    ANSWER: the index of ACTION in omng_prow_action_words() (OMNG_PACT_*)
 *   any_inst  ANSWER: 1 = no instance was given (every instance), then inst is 0
 *   inst      ANSWER: the instance
 *   mask      ANSWER: the attribute mask the request must carry, 1-0xffff; 0 = no mask given (any mask)
 *   result    ANSWER: 0-7 or 9
 *   attr      ATTR: N, 1-16
 *   access    ATTR: OMNG_PA_R | _RW | _ABSENT | _PRESENT · CLASS: OMNG_PA_ABSENT | OMNG_PA_PRESENT
 *
 * THE WORD TABLES (each NULL-terminated, the order fixed — a row's index is its place):
 *   omng_prow_action_words()   create delete set get get_next get_current_data set_table test — ONE vocabulary, the ledger's
 *                              (omcid_asked_action_name): the library's data and every C table spell an action this way
 *   omng_prow_fact_words()     known_classes success_classes absent_classes refusals fixed_answers classes quirks ext_lengths omcc
 *   omng_prow_quirk_words()    the loader's quirk words (one per OEM answer rule, omcid_persona.h OMCID_PQ_*), in the loader's order
 *
 * WHO IMPLEMENTS WHAT (W1189 §4): this header is package C0's (the interface every other package branches from);
 * omng_prof_rows.c — the parser, the formatter and the three tables — is package C1's; gk_check's per-item call and the
 * `prow:` / `pstack:` forms are package K's.
 */
#ifndef OMNG_PROF_ROWS_H
#define OMNG_PROF_ROWS_H

#include <stdbool.h>
#include <stddef.h>

enum omng_prow_kind { OMNG_PROW_QUIRK, OMNG_PROW_ANSWER, OMNG_PROW_ATTR, OMNG_PROW_CLASS, OMNG_PROW_FACT };
enum { OMNG_PA_R, OMNG_PA_RW, OMNG_PA_ABSENT, OMNG_PA_PRESENT };
/* a fact row's scope, and an answer row's action (the index in omng_prow_action_words()) */
enum { OMNG_PS_DEVICE, OMNG_PS_STACK };
enum { OMNG_PACT_CREATE, OMNG_PACT_DELETE, OMNG_PACT_SET, OMNG_PACT_GET, OMNG_PACT_GET_NEXT, OMNG_PACT_GET_CURRENT_DATA,
       OMNG_PACT_SET_TABLE, OMNG_PACT_TEST, OMNG_PACT__N };

struct omng_prow { unsigned char kind, on, any_inst, action, result, attr, access, word, scope;
		   unsigned short cls, inst, mask; };
/* true = a request of this action (OMNG_PACT_*) carries an attribute mask, its content's first two bytes (G.988 A.2 / A.3: Set,
 * Get, Get next, Get current data; Set table: mask + rows) — the actions an answer row may key on a MASK */
bool omng_prow_action_masked(unsigned action);

/* one ITEM of a row option -> *out. false = not a row of that kind: why (cap bytes, may be NULL) says so in plain words,
 * without a reference to this file (the page and the agent show it) */
bool omng_prow_parse(enum omng_prow_kind kind, const char *item, struct omng_prow *out, char *why, size_t cap);
/* the canonical text: parse(format(r)) == r */
void omng_prow_format(const struct omng_prow *r, char *out, size_t cap);
const char *const *omng_prow_quirk_words(void);    /* NULL-terminated; the loader's quirk words */
const char *const *omng_prow_action_words(void);   /* the eight actions an answer row may name */
const char *const *omng_prow_fact_words(void);     /* the fact names a fact row may name */
/* the most items a row option holds (persona_answer, persona_attr, persona_class: 32; persona_quirk, persona_fact: 16) */
#define OMNG_PROW_MAX 32u

#endif
