/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_fallback.c — the model lookups and the hand-written parts of the generated fallback classes (PURE tier;
 * TASKS #375 framework layer).
 *
 * The generated omcid_model.c (gen_model.py) holds one STORE-ONLY me_class per model class: Get/Set/Create/Delete as
 * stock2's class record allows (its action slots ∩ {4,6,8,9}, DATA record+0x588), attribute data kept in me.data, no
 * driver call. The MIB registers a fallback for every class no handler group registers (omcid_mib.c), so a template
 * line, an OLT Create or a MIB-upload of such a class behaves like stock2's at the OMCI level while the class's group is
 * still to land. A group's class always wins (omcid_class_resolve).
 * (Stand-in hardware hooks for a class whose group has not landed would live here — gen_model.py STANDIN_UPDATE; none
 * today: the 263 ANI-G stand-in was retired when the equipment group registered ANI-G.)
 */
#include "omcid.h"
#include "base/base.h"

const struct omcid_model_class *omcid_model_find(u16 class_id)
{
	u32 lo = 0, hi = omcid_model_nclasses;
	/* OMCID-FIX(dyn pwr a4 layout): at OMCC 0xA4 / 0xB4 a class with a later layout answers with it (8.19.3's selector
	 * 0x76240 picks its record the same way); every other version keeps stock2's */
	if (omcid_omcc_a4() || (class_id == 336 && omcid_dyn_pwr_later()))   /* TASKS #736: a template device's layout too */
		for (u32 i = 0; i < omcid_model_a4_n; i++)
			if (omcid_model_a4[i].class_id == class_id)
				return &omcid_model_a4[i];
	while (lo < hi) {
		u32 mid = (lo + hi) / 2;
		u16 c = omcid_model_classes[mid].class_id;
		if (c == class_id)
			return &omcid_model_classes[mid];
		if (c < class_id)
			lo = mid + 1;
		else
			hi = mid;
	}
	return NULL;
}

const struct omcid_model_attr *omcid_model_attr(const struct omcid_model_class *mc, u8 n)
{
	if (!mc)
		return NULL;
	for (u8 i = 0; i < mc->nattr; i++)
		if (mc->attrs[i].n == n)
			return &mc->attrs[i];
	return NULL;
}

const struct me_class *omcid_class_resolve(u16 class_id)
{
	const struct me_class *c = omci_me_class_find(class_id);
	const struct omcid_model_class *mc;
	if (c)
		return omcid_class_variant(c);
	mc = omcid_model_find(class_id);
	return mc ? mc->fallback : NULL;
}

/* Delete (action 6) for a store-only class: drop the instance, answer the result byte (dp_delete_common). */
enum omci_result omcid_fb_delete(struct omci_ctx *ctx, struct mib *mib, struct me *me,
				 const struct omci_msg *req, struct omci_rsp *rsp)
{
	(void)ctx; (void)req;
	return dp_delete_common(mib, me, rsp);
}
