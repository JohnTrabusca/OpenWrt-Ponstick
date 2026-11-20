/* SPDX-License-Identifier: GPL-2.0-only */
/* profile_fields.h — PROFILE_FIELDS: every value of the ONT identity ("persona") the module can present, ONE ROW PER FIELD
 * (TASKS #734; the build spec port_scoping/a4_specs/W1189_identity_build_spec.md §1.1, §1.6). PURE: a table, no code but one
 * lookup.
 *
 * WHY ONE TABLE. A value the OLT reads has ONE class and ONE writable home (W1189 §1.1). The same list is read by omcid's
 * status document (omcid_profile.c: one `presented[]` row per `value` row, in this order; a change's `field` is a row's id),
 * by the export writer (the rows with `exported` are its allow-list), by the agent's reference (`help profile`) and by the
 * gate port_scoping/scripts/profile_fields_check.py, which proves the table against the library loader's field lists, the
 * option registry (gpon_keys.h GK_OLT) and a document omcid prints.
 *
 * (profile_field_find gives a row by its id — the one lookup a reader needs: a field's home, class and kind are the row's.)
 *
 * COLUMNS
 *   id          the field's name: a `presented[]` row's id (kind value), `shape.<member>` (kind shape), a `facts[]` kind or the
 *               member of that name (kind fact), and the name a change's `field` carries
 *   pclass      the field's class (W1189 §1.1): label · model · family · change · router-advice — the classes a profile holds —
 *               and delivery · credential · hardware — NEVER in a profile, an export or a base (listed so that the rule is a row,
 *               not a remark)
 *   me          where the OLT reads it (ME class.attribute, instance in brackets), plain words where it is no one attribute;
 *               NULL = the OLT reads it nowhere
 *   uci         the owner's ONE writable home, the full option path; NULL = the owner cannot change it (import only, or not
 *               changeable at all)
 *   lib_device  the field(s) of a library DEVICE entry that give it (omcid_library.h), blank-separated, each a path whose first
 *               component is the entry's key; NULL = never in a device
 *   lib_stack   the same for a STACK entry; NULL = never in a stack
 *   module      the module's own value, in plain words (what applies when the owner, the device and the stack give none)
 *   kind        where the document carries it: value (a `presented[]` row) · shape (a member of `shape`) · fact (answer
 *               behaviour: a `facts[]` kind, or the `accept` / `dying_gasp` members) · meta (not a value the OLT reads from the
 *               profile: the base choice, the fact switches, the stack choice, the router advice, and every row of a class
 *               that is never in a profile)
 *   exported    true = part of an export document (label after the credential scan; model folded; family as the stack's name
 *               and its rows; change as based_on + changes; router-advice) — false = never (delivery, credential, hardware)
 *
 * ⚠ Adding, renaming or removing a row: the gate's ledgers (profile_fields_check.py) and STATUS_SCHEMA.md §24 in the same
 *   change. The table is W1189 §1.6's list; a row is not added to make a check pass.
 */
#ifndef PROFILE_FIELDS_H
#define PROFILE_FIELDS_H

#include <stdbool.h>
#include <stddef.h>
#include <string.h>

struct profile_field { const char *id, *pclass, *me, *uci, *lib_device, *lib_stack, *module, *kind; bool exported; };

static const struct profile_field PROFILE_FIELDS[] = {
	/* ==== label: the identity texts the OLT reads; the base gives a sample used while the option is empty ==== */
	{ "vendor_id", "label", "256.1, 6.5", "gpon.onu.vendor_id", "label_values.vendor_id", NULL, "the EEPROM's, else SPGA", "value", true },
	{ "equipment_id", "label", "257.1", "gpon.onu.equipment_id", "label_values.equipment_id", NULL, "the EEPROM's, else SPGMAC", "value", true },
	{ "ont_version", "label", "256.2", "gpon.onu.ont_version", "label_values.ont_version", NULL, "the EEPROM's", "value", true },
	{ "sw_version_0", "label", "7[0].1", "gpon.onu.omcid_version", "sw_images[0].version label_values.sw_version", NULL, "the boot loader's image0_version", "value", true },
	{ "sw_version_1", "label", "7[1].1", "gpon.onu.omcid_version2", "sw_images[1].version label_values.sw_version2", NULL, "the boot loader's image1_version", "value", true },
	/* ==== model: what the stock ONT model is — scalars the OLT reads ==== */
	{ "omcc", "model", "257.2", "gpon.onu.omcc_version", "omcc", "omcc", "160", "value", true },
	{ "tm_option", "model", "256.4", "gpon.onu.tm_option", "tm_option", NULL, "the template's", "value", true },
	{ "ident_pad", "model", "the padding of the label values", "gpon.onu.ident_pad", "ident_pad", NULL, "nul", "value", true },
	{ "card_identity", "model", "6.4, 6.5, 6.9", "gpon.onu.cp_hw_ver_sync", "cp_hw_ver_sync", NULL, "0", "value", true },
	{ "iop_mask", "model", NULL, "gpon.onu.omci_iop_mask", "iop_mask", NULL, "0", "value", true },
	{ "sw_image_state", "model", "7.2-7.4", NULL, "sw_images", NULL, "the unit's", "fact", true },
	/* ==== model: the shape (the MIB the OLT uploads) — ONE group with one source ==== */
	{ "shape.template", "model", "the MIB upload", "gpon.onu.mib_file", "mib module_mib", NULL, "automatic", "shape", true },
	{ "shape.uni_type", "model", "the MIB upload", "gpon.onu.uni_type", "uni_type", NULL, "pptp", "shape", true },
	{ "shape.veip_layout", "model", "the MIB upload", "gpon.onu.veip_layout", "veip_layout", NULL, "stock", "shape", true },
	{ "shape.pon_slot", "model", "the MIB upload", "gpon.onu.pon_slot", "pon_slot", NULL, "the template's", "shape", true },
	{ "shape.ip_hosts", "model", "the MIB upload", "gpon.onu.ip_hosts", "ip_hosts", NULL, "1", "shape", true },
	/* ==== model: the answer facts ==== */
	{ "sink_classes", "model", "the answers", NULL, "sink_classes", NULL, "none", "fact", true },
	{ "router_point", "model", "the answers", NULL, "router_point", NULL, "the placement's own rule", "fact", true },
	{ "me_types", "model", "287.1", NULL, "me_types", NULL, "omcid's own list", "fact", true },
	{ "test_readings", "model", "the ANI-G test result", NULL, "test_readings", NULL, "none", "fact", true },
	{ "ext_lengths", "model", "the answers", NULL, "ext_lengths", "ext_lengths", "G.988's lengths", "fact", true },
	{ "refusals", "model", "the answers", NULL, "refusals", "refusals", "the default policy", "fact", true },
	{ "accept", "model", "the answers", "gpon.onu.persona_accept", "accept", NULL, "default", "fact", true },
	{ "quirks", "model", "the answers", "gpon.onu.persona_quirk", "quirks", "quirks", "none", "fact", true },
	{ "class_set", "model", "the answers", "gpon.onu.persona_class", "known_classes success_classes absent_classes", "known_classes success_classes absent_classes", "every class assumed present", "fact", true },
	{ "class_facts", "model", "the answers, the MIB upload", "gpon.onu.persona_attr", "classes", "classes", "omcid's model", "fact", true },
	{ "fixed_answers", "model", "the answers", "gpon.onu.persona_answer", "fixed_answers", "fixed_answers", "none", "fact", true },
	{ "dying_gasp", "model", "PLOAM", "gpon.onu.persona_dying_gasp", "dying_gasp", NULL, "true", "fact", true },
	/* ==== family · change · router-advice ==== */
	{ "stack", "family", NULL, "gpon.onu.persona_stack", "stack", NULL, "by the serial's maker code", "meta", true },
	{ "base", "change", NULL, "gpon.onu.persona", NULL, NULL, "automatic", "meta", true },
	{ "fact_switches", "change", NULL, "gpon.onu.persona_fact", NULL, NULL, "by each fact's evidence", "meta", true },
	{ "router_advice", "router-advice", NULL, NULL, "router_advice", NULL, "none", "meta", true },
	/* ==== NEVER in a profile: delivery (the Connection lanes write it) ==== */
	{ "delivery.uvlan", "delivery", NULL, "gpon.onu.uvlan", NULL, NULL, "as the OLT set it", "meta", false },
	{ "delivery.tvlan", "delivery", NULL, "gpon.onu.tvlan", NULL, NULL, "as the OLT set it", "meta", false },
	{ "delivery.mc_vlan", "delivery", NULL, "gpon.onu.mc_vlan", NULL, NULL, "as the OLT set it", "meta", false },
	{ "delivery.mgmt_vlan", "delivery", NULL, "gpon.onu.mgmt_vlan", NULL, NULL, "as the OLT set it", "meta", false },
	/* ==== NEVER in a profile: the credentials ==== */
	{ "credential.serial", "credential", "PLOAM", "gpon.onu.nSerial", NULL, NULL, "the boot loader's", "meta", false },
	{ "credential.ploam_password", "credential", "PLOAM", "gpon.onu.ploam_password", NULL, NULL, "the boot loader's", "meta", false },
	{ "credential.ploam_password_fmt", "credential", "PLOAM", "gpon.onu.ploam_password_fmt", NULL, NULL, "the boot loader's", "meta", false },
	{ "credential.loid", "credential", "256.10", "gpon.onu.omci_loid", NULL, NULL, "the boot loader's", "meta", false },
	{ "credential.loid_password", "credential", "256.11", "gpon.onu.omci_lpwd", NULL, NULL, "the boot loader's", "meta", false },
	/* ==== NEVER in a profile: the hardware (not changeable; a template keeps the module's rows) ==== */
	{ "hardware.mib_data", "hardware", "2", NULL, NULL, NULL, "the module", "meta", false },
	{ "hardware.tconts", "hardware", "262", NULL, NULL, NULL, "the module", "meta", false },
	{ "hardware.queues", "hardware", "277", NULL, NULL, NULL, "the module", "meta", false },
	{ "hardware.schedulers", "hardware", "278", NULL, NULL, NULL, "the module", "meta", false },
	{ "hardware.firmware_slots", "hardware", "7 (the real slots)", NULL, NULL, NULL, "the module", "meta", false },
	{ "hardware.measurements", "hardware", "the measured values", NULL, NULL, NULL, "the module", "meta", false },
	{ "hardware.macs", "hardware", NULL, NULL, NULL, NULL, "the module", "meta", false },
	{ "hardware.eeprom_a0", "hardware", NULL, NULL, NULL, NULL, "the module", "meta", false },
};
#define PROFILE_FIELDS_N (sizeof PROFILE_FIELDS / sizeof PROFILE_FIELDS[0])

/* the row of that id, else NULL */
static inline const struct profile_field *profile_field_find(const char *id)
{
	for (size_t i = 0; id && i < PROFILE_FIELDS_N; i++)
		if (!strcmp(PROFILE_FIELDS[i].id, id))
			return &PROFILE_FIELDS[i];
	return NULL;
}

#endif
