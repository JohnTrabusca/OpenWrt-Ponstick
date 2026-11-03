/* SPDX-License-Identifier: GPL-2.0-only */
/* api_model.c — see api_model.h. Deterministic fake MIB (same bytes on every run, every transport). */
#include "api_model.h"
#include "base/base.h"

const char *const pme_attr_name[PME_NATTR] = {
	"association_type", "rx_op_table_max_size", "input_tpid", "output_tpid",
	"downstream_mode", "associated_me_pointer", "dscp_to_pbit_mapping", "enhanced_mode",
};

static const char *const names[] = {
	"Extended VLAN tagging operation configuration data",
	"MAC bridge port configuration data",
	"GEM port network CTP",
	"VLAN tagging filter data",
	"Priority queue",
	"Physical path termination point Ethernet UNI",
};
static const u16 classes[] = { 171, 47, 268, 84, 277, 11 };

static struct pme T[PME_MAX];
static u32 ev_seq;

void model_init(void)
{
	for (u32 i = 0; i < PME_MAX; i++) {
		u32 k = i % ARRAY_LEN(classes);
		T[i].cls = classes[k];
		T[i].inst = (u16)(0x100 + i);
		T[i].name_idx = (u8)k;
		for (u32 j = 0; j < PME_NATTR; j++)
			T[i].attr[j] = (i * 31u + j * 7u) % 70000u;
	}
	ev_seq = 0;
}

u32 model_count(void) { return PME_MAX; }
const struct pme *model_at(u32 i) { return i < PME_MAX ? &T[i] : (const struct pme *)0; }
const char *pme_name(const struct pme *m) { return names[m->name_idx]; }

int model_attr_index(const char *attr)
{
	for (u32 j = 0; j < PME_NATTR; j++) {
		const char *a = pme_attr_name[j], *b = attr;
		while (*a && *a == *b) a++, b++;
		if (!*a && !*b) return (int)j;
	}
	return -1;
}

int model_set(u32 cls, u32 inst, const char *attr, u32 value, u32 *old)
{
	int j = model_attr_index(attr);
	for (u32 i = 0; i < PME_MAX; i++)
		if (T[i].cls == cls && T[i].inst == inst) {
			if (j < 0) return -2;
			*old = T[i].attr[j];
			T[i].attr[j] = value;
			return 0;
		}
	return -1;
}

void model_next_event(struct pev *e)
{
	u32 i = ev_seq % PME_MAX;
	e->seq = ++ev_seq;
	e->cls = T[i].cls;
	e->inst = T[i].inst;
	e->attr = (u8)(e->seq % PME_NATTR);
	e->value = T[i].attr[e->attr];
}
