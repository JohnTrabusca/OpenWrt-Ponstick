'use strict';
'require view';
'require uci';
'require ui';
'require tools.gpon as gpon';
'require tools.pp_pages as ppg';
'require tools.pp_models as ppmod';
'require tools.pp_theme as ppt';

/*
 * GPON › ONT Profile (W1234; the design W1225 §3, decided W1228 §1 / §4) — an Expert page — THE editor of what the module
 * presents to the OLT besides the label values: the model it answers as (gpon.onu.persona: the same option and the same chooser
 * as ONU Configuration's — one widget, two doors), its software family (gpon.onu.persona_stack: its only field) and the owner's
 * CHANGES over the model: the presented values, the ports and cards, the answers, the compatibility switches (gpon.onu.
 * omci_iop_mask — W1231 C1: moved here from ONU Configuration › Advanced, one editor) and Dying Gasp. ONE store, the gpon.onu
 * options (W1225 §3.2 (a)); a kept profile is a frozen model, chosen or removed, never edited.
 *  · BLOCKS: a block is one option set, or one row of a row list (persona_quirk / _answer / _attr / _class / _fact). Blocks are
 *    added and removed, never moved: the page sorts them (order has no effect in the data, W1225 §3.4). A block's editor opens
 *    in place. Rows are read and written through gpon.rowParse / gpon.rowFormat (THE row grammar, omng_prof_rows.c) and every
 *    value is checked by gpon.vKey (the module's own validator); a stored row nobody edited keeps its text (an option whose set
 *    of rows did not change is never rewritten).
 *  · "WHAT THE OLT WILL SEE": omcid's own resolver on the draft (luci.gpon profile_preview = omcid's ubus profile_resolve, W1230).
 *    The draft is every option this page changed plus every one LuCI's session holds unsaved (uci changes): omcid resolves the
 *    COMMITTED settings, so a change saved and not applied must be in the draft to be seen. "" / [] unset an option. One call
 *    800 ms after the last valid edit, at most one a second (gpon.latest), cached by the draft's text; none while a value is
 *    refused by the validator. Its answer gives each block its state (persona.changes[], checks[], plan.refused[]), the
 *    comparison with now (profile_get) and what Save & Apply does (plan). There is no resolver in the browser.
 *  · "FROM THIS LINE": omcid's suggest[] (W1230: each refused or kept request of the olt_asked ledger the draft does not answer).
 *    W1228 decision 1: a suggestion with evidence (a fact of the profile's own sources) opens its answer filled in and says where
 *    it comes from; one with none opens with the answer NOT chosen — the module never guesses what the operator's ONT answers.
 *    The Connection page's ledger links here with #add=answer:CLASS.ACTION (Expert mode).
 *  · SAVE: LuCI's footer (D39). handleSave writes the changed options (uci.set / uci.unset, then uci.save); handleSaveApply is
 *    LuCI's apply after it — not when the save was refused (a change not complete, a value refused). "Try it first" = luci.gpon
 *    profile_try (the agent API's journal through `omng profile try`: kept if the line stays up, else undone; W1230 measured that
 *    the journal never commits LuCI's unsaved session changes, so nothing is refused for them); its open trial is gpon.trialBar.
 *    "Keep as a profile" = profile_keep: the profile IN FORCE frozen into a local x_ profile — only while this page holds no
 *    unsaved change and the saved settings are in force (the preview's `same`). "Use it now" then puts into the page what choosing
 *    it means — the applet's own plan, profile_keep's `changes` (omci-utils-ng pf_doc.c pf_plan with every label option left as it
 *    is: the base, every model / family / change option unset but the owner's OMCC version — the module RUNS it; a device entry
 *    only presents one — and the software family's fact rows; W1242: staged as the module answered it, never re-made here) —
 *    which Save / Save & Apply then apply. Download / Upload / the local profiles moved here from ONU Configuration's Share
 *    (W1225 §3.7).
 *  · Simple mode: no menu entry (the expert menu file titles the node); the URL works and shows the expert note.
 * Reads: uci gpon (+ uci changes); luci.gpon key_forms, apply_caps, profile_get, mib_templates, olt_asked, profile_library (the
 * chooser, the families' labels); omci.agent page. Writes: uci gpon.onu (the footer); luci.gpon profile_try, profile_keep,
 * profile_import_try, profile_remove; omci.agent confirm / revert (the trial bar).
 * ⚠ LIMITATIONS: the preview is omcid's: with the GPON service stopped, blocks carry the validator's check only. The entity
 *   names of a row's class come from the olt_asked ledger (a class the OLT never addressed shows its number). A row the owner
 *   types into the row text field is taken once the grammar takes it whole.
 */

/* PROFILE-OPTS BEGIN — the options this page edits, all gpon.onu (gpon_keys_check.py K1 / K10 and luci_local_render.py read this
 * block as JSON). group: where the page shows it (model = the Model card); kind: one (a value), rows (a row list of row kind
 * `row`), mask (the compatibility switches: one number drawn as switches). */
const PROFILE_OPTS = {
	"persona": { "group": "model", "kind": "one" },
	"persona_stack": { "group": "model", "kind": "one" },
	"omcc_version": { "group": "values", "kind": "one" },
	"tm_option": { "group": "values", "kind": "one" },
	"ident_pad": { "group": "values", "kind": "one" },
	"cp_hw_ver_sync": { "group": "values", "kind": "one" },
	"uni_type": { "group": "ports", "kind": "one" },
	"veip_layout": { "group": "ports", "kind": "one" },
	"pon_slot": { "group": "ports", "kind": "one" },
	"ip_hosts": { "group": "ports", "kind": "one" },
	"mib_file": { "group": "ports", "kind": "one" },
	"persona_accept": { "group": "answers", "kind": "one" },
	"persona_quirk": { "group": "answers", "kind": "rows", "row": "quirk", "max": 16 },
	"persona_answer": { "group": "answers", "kind": "rows", "row": "answer", "max": 32 },
	"persona_attr": { "group": "answers", "kind": "rows", "row": "attr", "max": 32 },
	"persona_class": { "group": "answers", "kind": "rows", "row": "class", "max": 32 },
	"persona_fact": { "group": "answers", "kind": "rows", "row": "fact", "max": 16 },
	"omci_iop_mask": { "group": "iop", "kind": "mask" },
	"persona_dying_gasp": { "group": "leave", "kind": "one" }
};
/* PROFILE-OPTS END */

const OPTS = Object.keys(PROFILE_OPTS);
const SHAPE = [ 'uni_type', 'veip_layout', 'pon_slot', 'ip_hosts' ];   /* set by a model's own template (R4); mib_file is not */
const NOTE_PROFILE = 'the ONT profile page';                            /* omci-utils-ng profile.c cmd_try's --note */

function str(v) { return (v == null) ? '' : String(v); }
function presented(pe, id) {
	return ((pe && Array.isArray(pe.presented)) ? pe.presented : []).filter(function(r) { return r && r.id === id; })[0] || null;
}
function sameVal(a, b) {
	if (Array.isArray(a) || Array.isArray(b))
		return JSON.stringify(a || []) === JSON.stringify(b || []);
	return str(a) === str(b);
}
function num(s, lo, hi) {
	const t = str(s).trim();
	return (/^[0-9]{1,5}$/.test(t) && +t >= lo && +t <= hi) ? +t : null;
}
function hex2(n) { return ('0' + (+n).toString(16).toUpperCase()).slice(-2); }
function hex4(n) { return '0x' + ('000' + (+n).toString(16)).slice(-4); }

function injectStyle() {
	ppt.css('gpp', [
		'.gpp-top { display:flex; flex-wrap:wrap; align-items:baseline; gap:.3em 1em; margin:0 0 .4em }',
		'.gpp-sum { font-weight:600 }',
		'.gpp-model { display:flex; flex-wrap:wrap; align-items:center; gap:.5em 1em }',
		'.gpp-model-name { font-size:1.15em; font-weight:650; overflow-wrap:anywhere; flex:1 1 14em; min-width:0 }',
		'.gpp-line { margin:.45em 0; line-height:1.5 }',
		'.gpp-lockline { display:flex; gap:.45em; align-items:flex-start } .gpp-lockline > .gpa-icon { margin-top:.2em }',
		'.gpp-strip > h4 > .gpa-icon, .gpp-it-lock { flex:none }',
		'.gpp-row { display:flex; flex-wrap:wrap; align-items:center; gap:.4em .8em; margin:.55em 0 }',
		'.gpp-row > label { font-weight:600 }',
		'.gpp-row > select { flex:0 1 22em; min-width:0; max-width:100% }',
		'.gpp-src { font-size:90%; color:var(--pp-muted-fg, #5f6b7a) }',
		'.gpp-ed { display:grid; grid-template-columns:repeat(auto-fit, minmax(min(100%, 13em), 1fr)); gap:.6em 1em; align-items:start }',
		'.gpp-f { display:flex; flex-direction:column; gap:.25em; min-width:0 }',
		'.gpp-f > label { font-weight:600; font-size:92% }',
		'.gpp-f input[type="text"], .gpp-f select { width:100% !important; max-width:100% !important; min-width:0; box-sizing:border-box }',
		'.gpp-f-wide { grid-column:1 / -1 }',
		'.gpp-bits { display:flex; flex-wrap:wrap; gap:.25em .7em; margin-top:.2em }',
		'.gpp-bits label { display:inline-flex; align-items:center; gap:.25em; font-weight:normal; cursor:pointer; min-width:2.6em }',
		'.gpp-bits label.gpp-seen { font-weight:700 }',
		'.gpp-err { color:var(--pp-err-fg, var(--error-color-high, #c62828)); font-size:92% }',
		'.gpp-err:empty { display:none }',
		'.gpp-help { font-size:92%; color:var(--pp-muted-fg, #5f6b7a); line-height:1.45 }',
		'.gpp-strip { border-radius:10px; padding:.55em .8em; margin:.2em 0 .7em; border:1px solid var(--border-color-low, rgba(127,127,127,.25)) }',
		'.gpp-strip > h4 { margin:0 0 .35em; font-size:.98em; display:flex; align-items:center; gap:.4em }',
		'.gpp-q { display:flex; gap:.6em; align-items:flex-start; margin:.35em 0 }',
		'.gpp-q label { cursor:pointer; font-family:var(--fs-font-sans, inherit) }',
		'.gpp-q-desc { display:block; font-size:.88em; color:var(--pp-muted-fg, #5f6b7a) }',
		'.gpp-facts { list-style:none; margin:.2em 0 0; padding:0 } .gpp-facts > li { display:flex; flex-wrap:wrap; gap:.3em .8em; ' +
			'align-items:center; margin:.3em 0; color:inherit }',
		'.gpp-facts > li > span { flex:1 1 14em; min-width:0 }',
		'.gpp-sw { display:flex; gap:.6em; align-items:center; margin:.3em 0 }',
		'.gpp-sw label { cursor:pointer; font-family:var(--fs-font-sans, inherit) }',
		'.gpp-sug { list-style:none; margin:.4em 0 0; padding:0; display:flex; flex-direction:column; gap:.55em }',
		'.gpp-sug > li { border:1px solid var(--border-color-medium, rgba(127,127,127,.3)); border-radius:12px; padding:.55em .8em; ' +
			'display:flex; flex-wrap:wrap; gap:.4em .9em; align-items:center; color:inherit; margin:0 }',
		'.gpp-sug > li > div { flex:1 1 16em; min-width:0 }',
		'.gpp-sug p { margin:.15em 0; line-height:1.45 }',
		'.gpp-acts { display:flex; flex-wrap:wrap; gap:.6em; align-items:center; margin:.6em 0 }',
		'.gpp-locals { margin:.4em 0 0 } .gpp-locals > div { display:flex; flex-wrap:wrap; gap:.6em; align-items:center; margin:.25em 0 }',
		'.gpp-pv-sum { font-weight:600; margin:.2em 0 .5em }',
		'.gpp-pv .ppg-kv td:first-child { width:40% }',
		'.gpp-plan { margin:.6em 0 0; line-height:1.45 }',
		'.gpp-try { margin:.7em 0 .9em; padding:.7em 0; border-top:1px solid var(--border-color-low, rgba(127,127,127,.2)); ' +
			'border-bottom:1px solid var(--border-color-low, rgba(127,127,127,.2)) }',
		'.gpp-dlg-f { display:flex; flex-direction:column; gap:.3em; margin:.6em 0 }',
		'.gpp-dlg-f > label { font-weight:600 }',
		'.gpp-dlg-f input[type="text"] { width:100% !important; max-width:30em !important; box-sizing:border-box }',
		'.gpp-check { display:flex; gap:.5em; align-items:flex-start; margin:.6em 0 } .gpp-check input { margin-top:.2em; flex:none }'
	]);
}

/* ---------------------------------------------------------------- words (one place each) */
/* a block's title: one row of a row list by its own word, every other option by the pages' one table (gpon.optionName, W1242) */
function optTitle(opt) {
	return {
		persona_quirk: _('Quirk'), persona_answer: _('Fixed answer'), persona_attr: _('Attribute'), persona_class: _('Entity class'),
		persona_fact: _('Fact switch')
	}[opt] || gpon.optionName(opt) || opt;
}

/* the long help of each option (the texts ONU Configuration carried, moved with the options) */
function optHelp(opt) {
	switch (opt) {
	case 'omcc_version': return _('The OMCC version as a decimal number. 160 (0xA0) is the G.988 baseline, sent when the field is empty unless the device or the serial number\'s maker has its own (Huawei: 133, 0x85). 161-164 (0xA1-0xA4) are later G.988 versions; 176-180 (0xB0-0xB4) also announce the extended message set. 128-134 and 150 are G.984.4 versions: omcid then behaves like a G.984.4 ONU (fewer attributes, the older VLAN filter table). Leave it empty unless the operator\'s own ONT reports another value.');
	case 'tm_option': return _('The OLT reads this number to decide how to set up the module\'s upload queues.\n0: each queue in priority order. 1: each queue gets a fixed share of the upload speed. 2: both. By default this module reports 2.\nA wrong value can leave uploads slow or not working. Change it only if the operator names a value, or if uploads fail while everything else works.\nSeen in the wild: T&W\'s firmware sends 2 to Huawei equipment and 0 to other equipment; Vivo and Movistar lines use 1.');
	case 'ident_pad': return _('The equipment ID, ONT version and software versions have a fixed length. A shorter text typed on this page is filled with zero bytes. Some operators\' ONTs fill it with spaces, and equipment that compares the whole field then expects spaces.\nUse Spaces only if the operator refuses the module although the identity values are right.');
	case 'cp_hw_ver_sync': return _('The OLT reads a hardware version for the whole ONU (the ONT Version above) and again for every card in it (OMCI ME 6, circuit pack: the PON card, the Ethernet card and any other), where the MIB file has its own values. Some OLTs compare them and refuse the module when the ONT Version was copied from the operator\'s ONT.\n"Version = ONT Version" copies the ONT Version to every card. The third choice also copies the vendor and equipment ID, when all three are set above.\nUse it only if the operator refuses the module after you set the ONT identity. It does nothing while the ONT Version is empty.');
	case 'uni_type': return _('The OMCI model of this ONU\'s Ethernet port.\nPPTP: a physical Ethernet UNI (ME 11) — the classic bridged SFU model most OLTs expect.\nVEIP: a virtual Ethernet interface point (ME 329) — the router/HGU model some OLTs require.\nPick the type the operator\'s original ONT used. Each type has one MIB template that omcid loads when it starts.\nOther shipped templates (some operators\' variants number the Ethernet port in another slot or use another set of upstream schedulers) are chosen with "MIB Template" on the ONT Profile page (Expert mode). The MIB page shows which template is in use.') + '\n' +
		_('It changes only what the OLT sees: the module delivers the OLT\'s services to the router on either type.');
	case 'veip_layout': return _('How the VEIP is numbered in the OMCI MIB file omcid loads.\nStock: the VEIP and the hidden Ethernet port behind it are instance 0x0101 (slot 1, port 1), as in the stock firmware.\nPRX126 / 8311: the numbering of the WAS-110 module with the 8311 firmware (MaxLinear PRX126): the VEIP and its hidden Ethernet port are 0x0e01 (slot 14), its cardholder and circuit pack 0x010e, and the VEIP has no TCP/UDP configuration (0xffff). Traffic still goes to the router on the same Ethernet port; only what the OLT sees changes.\nIgnored when a MIB file is chosen explicitly. If "Ethernet Port Slot" (below) is set, it gives the slot instead of 14.');
	case 'pon_slot': return _('The OLT finds the module\'s Ethernet port by an address: the slot it sits in and the port on that slot — slot 1, port 1 here. Operators whose own ONTs number the port differently (slot 10 is common) look for it there. The services reach the router either way: only what the OLT sees changes.\nLeave it empty unless the Connection page says the OLT requested another slot; it then names the number to enter.\nThe number is written into the MIB file omcid loads (the Ethernet port, its card and its downstream queues).');
	case 'ip_hosts': return _('Some OLTs (ZTE) provision several internet connections on the ONT, one per IP host. This module offers one; it answers for the extra ones as the device it presents would, and the Connection page offers the number when it matters.\nThe extra IP hosts only answer the operator: the module runs no connection on them, the router does.');
	case 'mib_file': return _('Each UNI type has one template that is used automatically. The other shipped templates are variants of other operators\' ONTs: another Ethernet port slot, other upstream schedulers, phone ports. Choose one only when a guide for the operator names it; the MIB page shows the template in use.');
	case 'persona_accept': return _('What the module answers when the OLT requests something it cannot carry out.\nAccept and store: the module answers done and keeps the request; the Connection page lists it.\nRefuse: the module answers that it cannot do it.\nAs the model: the rule of the operator\'s ONT model above.');
	case 'persona_dying_gasp': return _('A Dying Gasp tells the OLT that the module is about to go off the line, so the OLT does not report a fault.');
	case 'persona_quirk': return _('Answer rules found in the firmware of particular ONT models. A checked rule is in force; "(model)" marks the rules of the model above. Change one only when a guide for the operator names it.');
	case 'persona_answer': return _('A fixed answer: the OLT\'s matching request is answered with RESULT before anything else, and nothing is carried out. RESULT 0 is done, 2 not supported, 4 unknown entity, 6 or 9 a refusal.');
	case 'persona_attr': return _('How the model has one attribute of an entity: read only (r), writable (rw), absent or present.');
	case 'persona_class': return _('Whether the model has an entity class at all. An absent class is answered as the model answers it.');
	case 'persona_fact': return _('A fact of the model (device) or of its software family (stack): + applies one that is not yet confirmed, - sets one aside.');
	}
	return null;
}

function choices(opt, o) {
	switch (opt) {
	case 'tm_option': return [ [ '0', _('0: by priority') ], [ '1', _('1: by rate') ], [ '2', _('2: by priority and rate') ] ];
	case 'ident_pad': return [ [ 'nul', _('Zero bytes') ], [ 'space', _('Spaces') ] ];
	case 'cp_hw_ver_sync': return [ [ '0', _('As in the MIB file (off)') ], [ '1', _('Version = ONT Version') ], [ 'all', _('Version, vendor and equipment ID = the ONT\'s') ] ];
	case 'uni_type': return [ [ 'pptp', _('PPTP Ethernet UNI (bridge)') ], [ 'veip', _('VEIP (virtual Ethernet interface)') ] ];
	case 'veip_layout': return [ [ 'stock', _('Stock (slot 1, 0x0101)') ], [ 'prx126', _('PRX126 / 8311 (slot 14, 0x0e01)') ] ];
	case 'persona_accept': return [ [ 'default', _('Accept and store') ], [ 'strict', _('Refuse') ], [ 'promiscuous', _('Accept without storing') ] ];
	case 'persona_dying_gasp': return [ [ '1', _('Announce it') ], [ '0', _('Never announce it') ] ];
	case 'ip_hosts': return [ 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 ].map(function(n) { return [ String(n), String(n) ]; });
	case 'omcc_version': return (o.omcc || []).map(function(n) { return [ String(n), '0x%s (%d)'.format(hex2(n), n) ]; });
	case 'mib_file': return (o.templates || []).map(function(t) {
		const port = t.veip ? 'VEIP' : t.pptp_uni ? (t.pptp_uni > 1 ? _('%d Ethernet ports').format(t.pptp_uni) : _('1 Ethernet port')) : '—';
		return [ String(t.file), String(t.file) + ' (' + port + ')' ];
	});
	}
	return null;
}

function actionWord(a) {
	switch (a) {
	case 'create': return _('Create', 'an OLT request');
	case 'delete': return _('Delete', 'an OLT request');
	case 'set': return _('Set', 'an OLT request');
	case 'get': return _('Read', 'an OLT request');
	case 'get_next': return _('Read a table', 'an OLT request');
	case 'get_current_data': return _('Read counters', 'an OLT request');
	case 'set_table': return _('Set a table', 'an OLT request');
	case 'test': return _('Test', 'an OLT request');
	}
	return String(a);
}

function resultWord(r) {
	switch (+r) {
	case 0: return _('0: done');
	case 1: return _('1: processing error');
	case 2: return _('2: not supported');
	case 3: return _('3: parameter error');
	case 4: return _('4: unknown entity');
	case 5: return _('5: unknown instance');
	case 6: return _('6: busy');
	case 7: return _('7: instance exists');
	case 9: return _('9: attributes failed');
	}
	return String(r);
}

function accessWord(a) {
	return { r: _('read only'), rw: _('writable'), absent: _('absent'), present: _('present') }[a] || String(a);
}

function factWord(w) {
	return { known_classes: _('the classes it has'), success_classes: _('the classes it accepts'), absent_classes: _('the classes it lacks'),
		refusals: _('the requests it refuses'), fixed_answers: _('its fixed answers'), classes: _('its attribute layouts'),
		quirks: _('its quirks'), ext_lengths: _('its answer lengths'), omcc: _('its OMCC version') }[w] || String(w);
}

/* what each quirk does, in plain words (the user, 2026-11-11: one line under its word; moved from ONU Configuration). THE word list
 * is omng_prof_rows.c QUIRK_WORDS (the meanings: omcid_persona.h OMCID_PQ_*); luci_local_render's profile checks fail a word without
 * a line here */
function quirkDesc(w) {
	return {
		ext_vlan_tpid_8100: _('New VLAN rule tables start with the tag type 0x8100, as this model\'s do.'),
		table_get_with_others: _('A read of a table together with other values answers all of them at once.'),
		cp_vendor_from_mib: _('The cards report the vendor code of the MIB template, not the module\'s.'),
		cp_type_any: _('Cards of any type are accepted.'),
		dyn_pwr_later: _('Power saving is reported in the newer layout; the module itself never sleeps.'),
		ani_g_test_any_select: _('Any optical test the OLT asks for runs the self test.'),
		unknown_class_4: _('A request for an entity this model does not have is answered "unknown entity".'),
		absent_instance_5: _('A request for an instance that does not exist is answered "unknown instance".')
	}[w] || null;
}

/* the six compatibility switches (omcid's IOP mask, one bit each; decoded from stock2's omcid: W679 §3, ISPC6 C6-42a-f) — moved
 * from ONU Configuration › Advanced (W1231 C1). `known` false: what the bit does is only partly decoded, and the switch says so */
function iopBits() {
	return [
		{ bit: 1, known: true, label: _('Multicast: accept joins the OLT did not authorize, and multicast without a VLAN (automatic on an Alcatel-Lucent OLT)') },
		{ bit: 2, known: true, label: _('Keep upstream bandwidth when the OLT resets a T-CONT') },
		{ bit: 4, known: false, label: _('Extended VLAN: when a rule changes upstream frames, drop downstream frames no rule matches (not on Huawei or Alcatel-Lucent OLTs)') },
		{ bit: 8, known: false, label: _('Downstream VLAN rules ignore the 802.1p priority when matching') },
		{ bit: 16, known: true, label: _('Rate limits sent in kbit/s: multiply the OLT\'s rates by 125') },
		{ bit: 32, known: true, label: _('Common IP handling for extended VLAN, Layer 2 metering only') }
	];
}
function maskOf(v) {
	const t = str(v).trim();
	if (t === '') return 0;
	if (/^[0-9]+$/.test(t)) return parseInt(t, 10);
	if (/^0x[0-9a-f]+$/i.test(t)) return parseInt(t, 16);
	return null;
}

/* pf_doc.c pf_label_ok / pf_name_of_label: a kept profile's label and the name it gets */
function labelOk(v) {
	const s = str(v);
	if (!s.length || s.charAt(0) === ' ' || s.charAt(s.length - 1) === ' ' || /[\x00-\x1f\x7f]/.test(s))
		return false;
	return unescape(encodeURIComponent(s)).length <= 64;
}
function nameOfLabel(v) {
	let out = 'x_', gap = false;
	String(v || '').toLowerCase().split('').forEach(function(c) {
		if (/[a-z0-9]/.test(c)) {
			if (gap && out.length > 2 && out.length < 40)
				out += '_';
			gap = false;
			if (out.length < 40)
				out += c;
		}
		else
			gap = true;
	});
	out = out.replace(/_+$/, '');
	return out.length > 2 ? out : null;
}

/* a persona (version 2) in words */
function baseLabel(pe) {
	if (!pe)
		return null;
	if (pe.name)
		return String(pe.label || pe.name);
	return (pe.stack && pe.stack.maker) ? _('a generic %s ONT').format(String(pe.stack.maker)) : _('a generic ONT');
}
function familyLabel(pe) {
	const st = (pe && pe.stack) || {};
	return st.label ? String(st.label) : st.name ? String(st.name) : null;
}
function baseTemplate(pe) {
	return !!(pe && pe.name && pe.shape && pe.shape.from === 'device' && pe.shape.ip_hosts == null);
}
function quirksInForce(pe) {
	const on = {};
	((pe && pe.facts) || []).forEach(function(f) {
		if (f && f.kind === 'quirks' && f.applied && Array.isArray(f.items))
			f.items.forEach(function(w) { on[w] = true; });
	});
	((pe && pe.changes) || []).forEach(function(c) {
		const m = (c && c.uci === 'gpon.onu.persona_quirk' && c.state === 'applied') ? /^([+-])(.+)$/.exec(str(c.value)) : null;
		if (m) { if (m[1] === '+') on[m[2]] = true; else delete on[m[2]]; }
	});
	return Object.keys(on).sort();
}
function factCount(pe, kinds, opt) {
	let n = 0;
	((pe && pe.facts) || []).forEach(function(f) { if (f && f.applied && kinds.indexOf(f.kind) >= 0) n += +f.n || 0; });
	((pe && pe.changes) || []).forEach(function(c) { if (c && c.uci === 'gpon.onu.' + opt && c.state === 'applied') n++; });
	return n;
}

return view.extend({
	load: function() {
		return Promise.all([
			uci.load('gpon'),
			gpon.loadKeyForms(),
			L.resolveDefault(gpon.callApplyCaps(), {}),
			L.resolveDefault(gpon.callProfileGet(), null),
			L.resolveDefault(gpon.callAgentPage(), null),
			L.resolveDefault(gpon.callMibTemplates(), null),
			L.resolveDefault(gpon.callOltAsked(), null),
			L.resolveDefault(uci.changes(), {})
		]);
	},

	/* ---------------------------------------------------------------- the draft */
	setNow: function(pg) {
		this.pg = pg || null;
		this.now = (pg && pg.running && pg.persona) ? pg.persona : null;
		this.running = !!this.now;
	},

	/* the options LuCI's session holds unsaved: they are in the draft (omcid reads the committed settings) */
	setStaged: function(ch) {
		const self = this;
		this.staged = {};
		L.toArray(ch && ch.gpon).forEach(function(c) {
			if (Array.isArray(c) && c[1] === 'onu' && PROFILE_OPTS[c[2]])
				self.staged[c[2]] = true;
		});
	},

	rowBlock: function(opt, text, parts) {
		const kind = PROFILE_OPTS[opt].row;
		const p = parts || gpon.rowParse(kind, text);
		return { uid: ++this.seq, opt: opt, row: kind, orig: parts ? null : text, parts: p ? Object.assign({}, p) : null,
			edited: !!parts, bad: !parts && !p };
	},

	oneBlock: function(opt, value, fresh) {
		return { uid: ++this.seq, opt: opt, row: null, value: str(value), fresh: !!fresh };
	},

	loadFromUci: function() {
		const self = this;
		this.vals = {};
		this.blocks = [];
		OPTS.forEach(function(opt) {
			const d = PROFILE_OPTS[opt], v = uci.get('gpon', 'onu', opt);
			if (d.kind === 'rows')
				L.toArray(v).forEach(function(t) { self.blocks.push(self.rowBlock(opt, String(t), null)); });
			else if (d.group === 'model' || d.kind === 'mask')
				self.vals[opt] = Array.isArray(v) ? v.join(' ') : str(v);
			else if (v != null && v !== '')
				self.blocks.push(self.oneBlock(opt, Array.isArray(v) ? v.join(' ') : v));
		});
		this.savedSnap = null;
		this.savedSnap = this.snapshot();
	},

	/* a block's value: a row's canonical text once edited, its stored text while not; '' = not complete. (Not "valueOf": LuCI's
	 * baseclass.extend drops a property a plain object already has — Object.prototype's valueOf would answer the view itself) */
	valOf: function(b) {
		if (b.row)
			return b.edited ? gpon.rowFormat(b.parts) : str(b.orig);
		return str(b.value);
	},
	complete: function(b) { return this.valOf(b) !== ''; },

	sortKey: function(b) {
		const order = OPTS.indexOf(b.opt), p = b.parts || {};
		const words = b.row ? gpon.rowWords(b.row === 'fact' ? 'fact' : b.row) : [];
		const pad = function(n) { return ('00000' + (n == null ? 99999 : n)).slice(-5); };
		let k = pad(order);
		if (b.row === 'answer')
			k += pad(p.cls) + pad(gpon.rowWords('answer').indexOf(p.action)) + (p.inst == null ? '1' : '0') + (p.mask ? '0' : '1') + pad(p.inst) + pad(p.mask);
		else if (b.row === 'attr')
			k += pad(p.cls) + pad(p.attr);
		else if (b.row === 'class')
			k += pad(p.cls);
		else if (b.row === 'quirk' || b.row === 'fact')
			k += pad(words.indexOf(p.word)) + (p.scope || '');
		return k + '|' + this.valOf(b);
	},

	/* {opt: value | [rows] | null} as the page holds it: an incomplete value block keeps the saved value, an incomplete row is left
	 * out (both are said on the block, and Save refuses them) */
	snapshot: function() {
		const self = this, out = {};
		OPTS.forEach(function(opt) {
			const d = PROFILE_OPTS[opt];
			if (d.group === 'model' || d.kind === 'mask') {
				out[opt] = (self.vals[opt] == null || self.vals[opt] === '') ? null : self.vals[opt];
				return;
			}
			const bs = self.blocks.filter(function(b) { return b.opt === opt; });
			if (d.kind === 'rows') {
				out[opt] = bs.filter(function(b) { return self.complete(b); }).sort(function(a, b) {
					return self.sortKey(a) < self.sortKey(b) ? -1 : 1; }).map(function(b) { return self.valOf(b); });
				return;
			}
			const b = bs[0];
			out[opt] = !b ? null : self.complete(b) ? self.valOf(b) : (self.savedSnap ? self.savedSnap[opt] : null);
		});
		return out;
	},

	changedOpts: function() {
		const snap = this.snapshot(), was = this.savedSnap || {};
		return OPTS.filter(function(opt) {
			const a = snap[opt], b = was[opt];
			if (Array.isArray(a) || Array.isArray(b))
				return JSON.stringify((a || []).slice().sort()) !== JSON.stringify((b || []).slice().sort());
			return !sameVal(a, b);
		});
	},

	/* -> { set, bad: [opt…] (values the validator refuses), incomplete: n } — set = THE draft (W1230 omng_draft grammar) */
	draftSet: function() {
		const self = this, snap = this.snapshot(), set = {}, bad = [];
		const want = {};
		this.changedOpts().forEach(function(o) { want[o] = true; });
		Object.keys(this.staged || {}).forEach(function(o) { want[o] = true; });
		OPTS.forEach(function(opt) {
			if (!want[opt])
				return;
			const v = snap[opt];
			if (PROFILE_OPTS[opt].kind === 'rows') {
				set['gpon.onu.' + opt] = v || [];
				if (v && v.length && gpon.vKey('gpon.onu.' + opt)('onu', v.join(' ')) !== true)
					bad.push(opt);
			}
			else {
				set['gpon.onu.' + opt] = (v == null) ? '' : String(v);
				if (v != null && v !== '' && gpon.vKey('gpon.onu.' + opt)('onu', v) !== true)
					bad.push(opt);
			}
		});
		const incomplete = this.blocks.filter(function(b) { return !self.complete(b); }).length;
		return { set: set, bad: bad, incomplete: incomplete };
	},

	dirty: function() { return this.changedOpts().length > 0; },
	stagedAny: function() { return Object.keys(this.staged || {}).length > 0; },

	/* ---------------------------------------------------------------- the preview */
	refreshPreview: function(immediate) {
		const self = this, d = this.draftSet();
		this.drawTop();
		if (!this.running) {
			this.mode = 'down';
			this.preview = null;
			this.drawAll();
			return;
		}
		if (d.bad.length) {
			this.mode = 'invalid';
			this.drawAll();
			return;
		}
		const key = JSON.stringify(d.set);
		this.wantKey = key;
		if (this.cache[key]) {
			this.gotPreview(key, this.cache[key]);
			return;
		}
		this.mode = 'wait';
		this.drawAll();
		const fb = { ok: false, code: 'failed', error: _('no answer') };
		const p = immediate ? L.resolveDefault(gpon.callProfilePreview(d.set), fb) : this.ask(d.set);
		p.then(function(r) {
			if (r && r.ok === true)
				self.cache[key] = r;
			if (self.wantKey === key)
				self.gotPreview(key, r);
		});
	},

	gotPreview: function(key, r) {
		this.preview = r || null;
		this.previewKey = key;
		if (r && r.ok === true) {
			this.mode = 'ok';
			this.then = r.persona || null;
		}
		else if (r && r.code === 'not_running') {
			this.mode = 'down';
			this.running = false;
		}
		else
			this.mode = 'error';
		this.drawAll();
	},

	/* the persona the page reads its model's values from: the draft's resolve, else the one in force */
	pe: function() { return (this.mode === 'ok' && this.then) ? this.then : this.now; },

	/* a block's state, in words (a chip: a word with an icon) */
	stateOf: function(b) {
		const key = 'gpon.onu.' + b.opt;
		if (b.row && b.bad && !b.edited)
			return { st: 'err', text: _('Not a valid row: correct it or remove it') };
		if (!this.complete(b))
			return { st: 'warn', text: (b.row === 'answer' && b.parts && b.parts.result == null) ? _('Not complete: choose the answer') : _('Not complete') };
		const v = this.valOf(b);
		const vk = gpon.vKey(key)('onu', v);
		if (vk !== true)
			return { st: 'err', text: String(vk) };
		if (this.mode === 'down')
			return { st: 'wait', text: _('Checked when the GPON service runs') };
		if (this.mode !== 'ok' || !this.preview)
			return { st: 'wait', text: _('Not checked yet') };
		const pr = this.preview;
		const chk = (pr.checks || []).filter(function(c) { return c && c.uci === key && c.ok === false; })[0];
		if (chk)
			return { st: 'err', text: _('Refused: %s').format(str(chk.why)) };
		const ref = ((pr.plan || {}).refused || []).filter(function(x) { return x && x.key === key; })[0];
		if (ref)
			return { st: 'err', text: _('Refused: %s').format(str(ref.why)) };
		const ch = ((pr.persona && pr.persona.changes) || []).filter(function(c) { return c && c.uci === key && (!b.row || str(c.value) === v); })[0];
		if (!ch)
			return { st: 'wait', text: _('Not checked yet') };
		switch (ch.state) {
		case 'applied': return { st: 'ok', text: _('Applies') };
		case 'same': return { st: 'info', text: _('Same as the model: no effect') };
		case 'refused': return { st: 'err', text: _('Refused: %s').format(str(ch.why)) };
		case 'unused': return { st: 'warn', text: _('Not used now: %s').format(str(ch.why)) };
		}
		return { st: 'wait', text: _('Not checked yet') };
	},

	effectWord: function(opt) {
		const e = gpon.applyEffect(this.caps, 'gpon.onu.' + opt);
		return (e === 'reregister') ? _('re-registers') : (e === 'live') ? _('at once') : null;
	},

	/* the model's own value of a value option (what removing the block gives), as text; null = not known here */
	modelValue: function(opt) {
		const pe = this.pe();
		if (!pe)
			return null;
		const set = !!this.blocks.filter(function(b) { return b.opt === opt; }).length;
		const ch = (pe.changes || []).filter(function(c) { return c && c.uci === 'gpon.onu.' + opt; })[0];
		if (ch && ch.state === 'same')
			return str(ch.value);
		const row = { omcc_version: 'omcc', tm_option: 'tm_option', ident_pad: 'ident_pad', cp_hw_ver_sync: 'card_identity' }[opt];
		if (row) {
			const r = presented(pe, row);
			return (r && r.base != null && r.base !== '') ? str(r.base) : null;
		}
		if (set && ch && ch.state === 'applied')
			return (opt === 'uni_type') ? ((str(ch.value) === 'veip') ? 'pptp' : 'veip') : null;
		switch (opt) {
		case 'uni_type': return pe.shape && pe.shape.uni_type ? str(pe.shape.uni_type) : null;
		case 'veip_layout': return pe.shape && pe.shape.veip_layout ? str(pe.shape.veip_layout) : null;
		case 'pon_slot': return (pe.shape && pe.shape.pon_slot != null) ? str(pe.shape.pon_slot) : null;
		case 'ip_hosts': return (pe.shape && pe.shape.ip_hosts != null) ? str(pe.shape.ip_hosts) : null;
		case 'mib_file': return pe.shape && pe.shape.template ? str(pe.shape.template) : null;
		case 'persona_accept': return (pe.accept_from !== 'owner') ? str(pe.accept) : null;
		case 'persona_dying_gasp': return (pe.dying_gasp_from !== 'owner') ? (pe.dying_gasp ? '1' : '0') : null;
		}
		return null;
	},

	valueText: function(opt, v) {
		if (v == null || v === '')
			return null;
		if (opt === 'omcc_version' && /^[0-9]+$/.test(v))
			return '0x%s (%d)'.format(hex2(+v), +v);
		const c = choices(opt, this.choiceCtx()) || [];
		const hit = c.filter(function(x) { return x[0] === v; })[0];
		return hit ? hit[1] : String(v);
	},

	choiceCtx: function() {
		const f = this.forms || {};
		const om = String(f['gpon.onu.omcc_version'] || '').split(':').slice(1).join(':').split(',').filter(function(x) { return /^[0-9]+$/.test(x); }).map(Number);
		return { omcc: om.length ? om : [ 128, 129, 130, 131, 132, 133, 134, 150, 160, 161, 162, 163, 164, 176, 177, 178, 179, 180 ],
			templates: (this.mt && Array.isArray(this.mt.templates)) ? this.mt.templates : [] };
	},

	className: function(cls) {
		return (cls != null && this.names[cls]) ? this.names[cls] : null;
	},

	faceOf: function(b) {
		const eff = this.effectWord(b.opt);
		if (!b.row) {
			const mv = this.modelValue(b.opt);
			return { title: optTitle(b.opt), code: this.complete(b) ? this.valueText(b.opt, b.value) : '',
				parts: [ [ _('The model\'s:'), mv != null ? this.valueText(b.opt, mv) : null ], [ _('Takes effect:'), eff ] ] };
		}
		const p = b.parts || {}, v = this.valOf(b) || (b.bad ? str(b.orig) : '');
		const parts = [];
		const ent = function(cls, self) {
			if (cls == null) return null;
			const n = self.className(cls);
			return n ? '%d %s'.format(cls, n) : String(cls);
		};
		if (b.row === 'answer') {
			parts.push([ _('Request:'), p.action ? actionWord(p.action) : null ], [ _('Entity:'), ent(p.cls, this) ],
				[ _('Instance:'), (p.cls == null) ? null : (p.inst == null) ? _('every instance') : String(p.inst) ],
				[ _('Attributes:'), (p.cls == null) ? null : !p.mask ? _('any') : this.maskAttrs(p.mask) + ' (' + hex4(p.mask) + ')' ],
				[ _('Answer:'), (p.result == null) ? _('not chosen') : resultWord(p.result) ]);
			if (b.from)
				parts.push([ _('Offered from:'), b.from ]);
		}
		else if (b.row === 'attr')
			parts.push([ _('Entity:'), ent(p.cls, this) ], [ _('Attribute:'), p.attr != null ? String(p.attr) : null ], [ _('Access:'), p.access ? accessWord(p.access) : null ]);
		else if (b.row === 'class')
			parts.push([ _('Entity:'), ent(p.cls, this) ], [ _('The model:'), p.access === 'absent' ? _('does not have it') : p.access === 'present' ? _('has it') : null ]);
		else if (b.row === 'quirk')
			parts.push([ p.on ? _('Applied:') : _('Set aside:'), p.word ? quirkDesc(p.word) : null ]);
		else if (b.row === 'fact')
			parts.push([ p.on ? _('Applied:') : _('Set aside:'), p.word ? factWord(p.word) + ' — ' + (p.scope === 'stack' ? _('of the software family') : _('of the model')) : null ]);
		parts.push([ _('Takes effect:'), eff ]);
		return { title: optTitle(b.opt), code: v, parts: parts };
	},

	maskAttrs: function(mask) {
		const out = [];
		for (let n = 1; n <= 16; n++)
			if (mask & (0x8000 >> (n - 1)))
				out.push(String(n));
		return out.join(', ');
	},

	/* ---------------------------------------------------------------- blocks: add, remove, edit */
	groupOf: function(opt) { return PROFILE_OPTS[opt].group; },

	addKinds: function(g) {
		const self = this, pe = this.pe(), locked = baseTemplate(pe);
		return OPTS.filter(function(opt) {
			const d = PROFILE_OPTS[opt];
			if (d.group !== g || d.kind === 'mask')
				return false;
			const n = self.blocks.filter(function(b) { return b.opt === opt; }).length;
			if (d.kind === 'one')
				return n === 0 && !(locked && SHAPE.indexOf(opt) >= 0);
			return n < (d.max || 32);
		}).map(function(opt) { return { id: opt, label: optTitle(opt) }; });
	},

	defaultParts: function(kind) {
		const self = this;
		switch (kind) {
		case 'quirk': {
			const w = gpon.rowWords('quirk').filter(function(x) {
				return !self.blocks.some(function(b) { return b.row === 'quirk' && b.parts && b.parts.word === x; }); })[0];
			return { kind: kind, on: true, word: w || gpon.rowWords('quirk')[0] || '' };
		}
		case 'answer': return { kind: kind, cls: null, action: 'get', inst: null, mask: 0, result: null };
		case 'attr': return { kind: kind, cls: null, attr: 1, access: 'r' };
		case 'class': return { kind: kind, cls: null, access: 'absent' };
		case 'fact': return { kind: kind, on: false, scope: 'device', word: gpon.rowWords('fact')[0] || 'known_classes' };
		}
		return null;
	},

	addBlock: function(opt, parts, focus, from) {
		const d = PROFILE_OPTS[opt];
		let b;
		if (d.kind === 'rows') {
			b = this.rowBlock(opt, '', parts || this.defaultParts(d.row));
			if (from)
				b.from = from;
		}
		else {
			/* a new value starts at the model's own where it is known; else NOT chosen (W1231 C5: no default is implied — the owner
			 * picks, and the block says it is not complete until then) */
			const mv = this.modelValue(opt), c = choices(opt, this.choiceCtx());
			b = this.oneBlock(opt, (c && c.length && mv != null && c.some(function(x) { return x[0] === mv; })) ? mv : '', true);
		}
		this.blocks.push(b);
		this.placeCard(b, focus);
		this.changed();
		return b;
	},

	placeCard: function(b, focus) {
		const self = this, list = this.lists[this.groupOf(b.opt)];
		if (!list)
			return;
		const card = this.cardOf(b);
		const k = this.sortKey(b);
		const after = list.cards().filter(function(c) { return c.block && self.sortKey(c.block) > k; })[0] || null;
		list.add(card, !!focus, after);
		if (focus && card.node.scrollIntoView)
			card.node.scrollIntoView({ block: 'nearest', behavior: ppt.reducedMotion() ? 'auto' : 'smooth' });
	},

	removeBlock: function(b, stay) {
		const self = this, list = this.lists[this.groupOf(b.opt)];
		const i = this.blocks.indexOf(b);
		if (i < 0)
			return;
		this.blocks.splice(i, 1);
		const text = optTitle(b.opt) + ' ' + (this.valOf(b) || '');
		if (list && b.card)
			list.remove(b.card, text, function() {
				self.blocks.push(b);
				self.placeCard(b, true);
				self.changed();
			}, stay);
		this.changed();
	},

	cardOf: function(b) {
		const self = this;
		const locked = !b.row && SHAPE.indexOf(b.opt) >= 0 && baseTemplate(this.pe());
		const ic = { values: 'sliders', ports: 'graph', answers: 'talk', leave: 'refresh' }[this.groupOf(b.opt)] || 'info';
		const f = this.faceOf(b);
		const card = ppg.itemCard({ kind: b.opt, icon: ic, title: f.title, code: f.code, parts: f.parts, state: this.stateOf(b), locked: locked,
			onRemove: function() { self.removeBlock(b); },
			editor: locked ? null : function(c) { return self.editorOf(b, c); } });
		card.block = b;
		card.node.setAttribute('data-uid', String(b.uid));
		card.node.setAttribute('data-opt', b.opt);
		b.card = card;
		if (!this.complete(b) || b.fresh)
			card.open();
		return card;
	},

	/* a block changed in its editor: its face and state now, the preview later */
	edited: function(b) {
		if (b.card) {
			b.card.setFace(this.faceOf(b));
			b.card.setState(this.stateOf(b));
		}
		this.changed();
	},

	changed: function() {
		this.drawGroupsMeta();
		this.refreshPreview(false);
	},

	field: function(label, ctl, o) {
		o = o || {};
		const id = 'gpp-f' + (++this.seq);
		ctl.id = id;
		return E('div', { 'class': 'gpp-f' + (o.wide ? ' gpp-f-wide' : '') }, [ E('label', { 'for': id }, [ label ]), ctl ].concat(o.extra || []));
	},

	select: function(list, value, onChange) {
		const s = E('select', { 'class': 'cbi-input-select' }, list.map(function(c) {
			return E('option', { 'value': c[0], 'selected': (String(c[0]) === String(value)) ? '' : null }, [ c[1] ]);
		}));
		s.addEventListener('change', function() { onChange(s.value); });
		return s;
	},

	editorOf: function(b, card) {
		const self = this;
		const help = optHelp(b.opt);
		const helpNode = help ? gpon.details(_('What it does'), E('div', { 'class': 'gpp-help', 'style': 'white-space:pre-line' }, [ help ])) : '';
		const err = E('div', { 'class': 'gpp-err', 'aria-live': 'polite' });
		if (!b.row) {
			const c = choices(b.opt, this.choiceCtx());
			let ctl;
			if (c && c.length) {
				const list = c.slice();
				if (b.opt === 'persona_accept' && b.value !== 'promiscuous' && this.modelValue(b.opt) !== 'promiscuous')
					list.splice(2, 1);    /* (W1207: promiscuous is offered where it is the stored or the model's rule) */
				if (b.value && !list.some(function(x) { return x[0] === b.value; }))
					list.push([ b.value, b.value ]);
				if (!b.value)
					list.unshift([ '', _('Choose a value') ]);
				ctl = this.select(list, b.value, function(v) { b.value = v; b.fresh = false; self.edited(b); });
			}
			else {
				ctl = E('input', { 'type': 'text', 'class': 'cbi-input-text', 'value': b.value, 'inputmode': 'numeric',
					'placeholder': this.modelValue(b.opt) || '' });
				ctl.addEventListener('input', function() {
					b.value = ctl.value.trim();
					const r = (b.value === '') ? true : gpon.vKey('gpon.onu.' + b.opt)('onu', b.value);
					L.dom.content(err, (r === true) ? [] : [ String(r) ]);
					ctl.setAttribute('aria-invalid', (r === true) ? 'false' : 'true');
					self.edited(b);
				});
			}
			return E('div', { 'class': 'gpp-ed' }, [ this.field(optTitle(b.opt), ctl, { extra: [ err ] }), E('div', { 'class': 'gpp-f gpp-f-wide' }, [ helpNode ]) ]);
		}
		return this.rowEditor(b, card, err, helpNode);
	},

	rowEditor: function(b, card, err, helpNode) {
		const self = this, kind = b.row;
		if (!b.parts)
			b.parts = this.defaultParts(kind);
		const p = b.parts;
		const text = E('input', { 'type': 'text', 'class': 'cbi-input-text', 'value': this.valOf(b) || (b.bad ? str(b.orig) : ''),
			'spellcheck': 'false', 'autocomplete': 'off' });
		const fields = [];
		let sync = function() {};
		const done = function() {
			b.edited = true;
			b.bad = false;
			b.fresh = false;
			text.value = gpon.rowFormat(b.parts);
			text.setAttribute('aria-invalid', 'false');
			L.dom.content(err, []);
			self.edited(b);
		};
		const clsIn = function() {
			const dl = 'gpp-dl' + (++self.seq);
			const i = E('input', { 'type': 'text', 'class': 'cbi-input-text', 'inputmode': 'numeric', 'list': dl, 'value': p.cls == null ? '' : String(p.cls),
				'placeholder': _('a number, 0-65535') });
			const opts = Object.keys(self.names).map(Number).sort(function(x, y) { return x - y; }).map(function(c) {
				return E('option', { 'value': String(c) }, [ '%d %s'.format(c, self.names[c]) ]);
			});
			i.addEventListener('input', function() { b.parts.cls = num(i.value, 0, 65535); done(); sync(); });
			return [ i, E('datalist', { 'id': dl }, opts) ];
		};
		if (kind === 'answer') {
			const ci = clsIn();
			const act = this.select(gpon.rowWords('answer').map(function(a) { return [ a, actionWord(a) ]; }), p.action, function(v) {
				b.parts.action = v;
				if (!['set', 'get', 'get_next', 'get_current_data', 'set_table'].includes(v))
					b.parts.mask = 0;
				done();
				sync();
			});
			const instIn = E('input', { 'type': 'text', 'class': 'cbi-input-text', 'inputmode': 'numeric', 'value': p.inst == null ? '' : String(p.inst),
				'placeholder': _('a number, 0-65535') });
			const instSel = this.select([ [ 'every', _('Every instance') ], [ 'one', _('One instance') ] ], p.inst == null ? 'every' : 'one', function(v) {
				b.parts.inst = (v === 'every') ? null : num(instIn.value, 0, 65535);
				instIn.hidden = (v === 'every');
				if (v !== 'every' && b.parts.inst == null) { instIn.focus(); b.parts.inst = 0; instIn.value = '0'; }
				done();
			});
			instIn.hidden = (p.inst == null);
			instIn.addEventListener('input', function() { const n = num(instIn.value, 0, 65535); if (n != null) { b.parts.inst = n; done(); } });
			const bitsBox = E('div', { 'class': 'gpp-bits' });
			const maskSel = this.select([ [ 'any', _('Any attributes') ], [ 'these', _('These attributes only') ] ], p.mask ? 'these' : 'any', function(v) {
				bitsBox.hidden = (v === 'any');
				if (v === 'any') b.parts.mask = 0;
				done();
			});
			const drawBits = function() {
				const seen = self.seenAttrs(b.parts.cls, b.parts.action);
				L.dom.content(bitsBox, Array.from({ length: 16 }, function(_x, k) {
					const n = k + 1, bit = 0x8000 >> k;
					const cb = E('input', { 'type': 'checkbox', 'value': String(n) });
					cb.checked = !!(b.parts.mask & bit);
					cb.addEventListener('change', function() { b.parts.mask = cb.checked ? (b.parts.mask | bit) : (b.parts.mask & ~bit); done(); });
					return E('label', { 'class': seen[n] ? 'gpp-seen' : null, 'title': seen[n] ? _('The OLT used this attribute') : '' }, [ cb, String(n) ]);
				}));
			};
			drawBits();
			bitsBox.hidden = !p.mask;
			const masked = function() { return ['set', 'get', 'get_next', 'get_current_data', 'set_table'].includes(b.parts.action); };
			const res = this.select([ [ '', _('Choose the answer') ] ].concat([ 0, 1, 2, 3, 4, 5, 6, 7, 9 ].map(function(r) { return [ String(r), resultWord(r) ]; })),
				p.result == null ? '' : String(p.result), function(v) { b.parts.result = (v === '') ? null : +v; done(); });
			sync = function() {
				maskSel.disabled = !masked();
				if (!masked()) { maskSel.value = 'any'; bitsBox.hidden = true; }
				drawBits();
			};
			sync();
			fields.push(this.field(_('Entity class'), ci[0], { extra: [ ci[1] ] }), this.field(_('Request'), act),
				this.field(_('Instance'), instSel, { extra: [ instIn ] }), this.field(_('Attributes'), maskSel, { extra: [ bitsBox ] }),
				this.field(_('Answer'), res));
			text.addEventListener('input', function() {
				const q = gpon.rowParse('answer', text.value.trim());
				if (!q) { text.setAttribute('aria-invalid', 'true'); return; }
				b.parts = q;
				ci[0].value = String(q.cls);
				act.value = q.action;
				instSel.value = (q.inst == null) ? 'every' : 'one';
				instIn.hidden = (q.inst == null);
				instIn.value = (q.inst == null) ? '' : String(q.inst);
				maskSel.value = q.mask ? 'these' : 'any';
				bitsBox.hidden = !q.mask;
				res.value = String(q.result);
				done();
				sync();
			});
		}
		else if (kind === 'attr') {
			const ci = clsIn();
			const at = this.select(Array.from({ length: 16 }, function(_x, k) { return [ String(k + 1), String(k + 1) ]; }), String(p.attr || 1),
				function(v) { b.parts.attr = +v; done(); });
			const ac = this.select(gpon.rowWords('attr').map(function(a) { return [ a, accessWord(a) ]; }), p.access, function(v) { b.parts.access = v; done(); });
			fields.push(this.field(_('Entity class'), ci[0], { extra: [ ci[1] ] }), this.field(_('Attribute'), at), this.field(_('Access'), ac));
			text.addEventListener('input', function() {
				const q = gpon.rowParse('attr', text.value.trim());
				if (!q) { text.setAttribute('aria-invalid', 'true'); return; }
				b.parts = q; ci[0].value = String(q.cls); at.value = String(q.attr); ac.value = q.access; done();
			});
		}
		else if (kind === 'class') {
			const ci = clsIn();
			const ac = this.select([ [ 'absent', _('The model does not have it') ], [ 'present', _('The model has it') ] ], p.access, function(v) { b.parts.access = v; done(); });
			fields.push(this.field(_('Entity class'), ci[0], { extra: [ ci[1] ] }), this.field(_('The model'), ac));
			text.addEventListener('input', function() {
				const q = gpon.rowParse('class', text.value.trim());
				if (!q) { text.setAttribute('aria-invalid', 'true'); return; }
				b.parts = q; ci[0].value = String(q.cls); ac.value = q.access; done();
			});
		}
		else if (kind === 'quirk' || kind === 'fact') {
			const on = this.select([ [ '+', _('Apply it') ], [ '-', _('Set it aside') ] ], p.on ? '+' : '-', function(v) { b.parts.on = (v === '+'); done(); });
			const wd = this.select(gpon.rowWords(kind).map(function(w) { return [ w, (kind === 'quirk') ? w : w + ' — ' + factWord(w) ]; }), p.word,
				function(v) { b.parts.word = v; done(); });
			fields.push(this.field(_('What'), on));
			if (kind === 'fact') {
				const sc = this.select([ [ 'device', _('The model') ], [ 'stack', _('The software family') ] ], p.scope, function(v) { b.parts.scope = v; done(); });
				fields.push(this.field(_('Whose'), sc));
				text.addEventListener('input', function() {
					const q = gpon.rowParse('fact', text.value.trim());
					if (!q) { text.setAttribute('aria-invalid', 'true'); return; }
					b.parts = q; on.value = q.on ? '+' : '-'; sc.value = q.scope; wd.value = q.word; done();
				});
			}
			else
				text.addEventListener('input', function() {
					const q = gpon.rowParse('quirk', text.value.trim());
					if (!q) { text.setAttribute('aria-invalid', 'true'); return; }
					b.parts = q; on.value = q.on ? '+' : '-'; wd.value = q.word; done();
				});
			fields.push(this.field(kind === 'quirk' ? _('Quirk') : _('Fact'), wd));
		}
		fields.push(this.field(_('As a row'), text, { wide: true, extra: [ err, E('div', { 'class': 'gpp-help' }, [ _('What a guide or an agent writes. Paste a row here to fill in the fields.') ]) ] }));
		fields.push(E('div', { 'class': 'gpp-f gpp-f-wide' }, [ helpNode ]));
		if (b.bad && !b.edited)
			L.dom.content(err, [ _('The stored row "%s" is not one the module takes.').format(str(b.orig)) ]);
		return E('div', { 'class': 'gpp-ed' }, fields);
	},

	/* the attributes the OLT read or wrote for a class (the ledger's expects[]: numbers, never values) */
	seenAttrs: function(cls, action) {
		const out = {};
		const ex = (this.asked && Array.isArray(this.asked.expects)) ? this.asked.expects : [];
		ex.forEach(function(c) {
			if (!c || +c['class'] !== +cls) return;
			const m = (action === 'set' || action === 'set_table') ? c.written : c.read;
			Object.keys(m || {}).forEach(function(n) { out[+n] = true; });
		});
		return out;
	},

	/* a box redrawn by fn() gives the focus back to the control of the same id (the strip's switches, the family's select) */
	refocus: function(box, fn) {
		const a = document.activeElement;
		const id = (a && box && box.contains(a) && a.id) ? a.id : null;
		fn();
		if (id) {
			const el = document.getElementById(id);
			if (el && el !== a)
				el.focus();
		}
	},

	/* ---------------------------------------------------------------- the Model card */
	modelSection: function() {
		const self = this;
		this.modelBox = E('div', {});
		this.drawModel();
		return ppg.section({ id: 'model', icon: 'plate', title: _('Model'), body: [ this.modelBox ] });
	},

	draftBaseLabel: function() {
		const v = str(this.vals.persona);
		const saved = str(uci.get('gpon', 'onu', 'persona'));
		const pe = this.pe();
		if (v === '' || v === 'auto')
			return _('Automatic (recommended)');
		if (v === 'generic')
			return (pe && pe.stack && pe.stack.maker) ? _('A generic %s ONT', 'the serial number\'s maker').format(String(pe.stack.maker))
				: _('A generic ONT of the serial number\'s maker');
		if (pe && pe.name === v && pe.label)
			return String(pe.label);
		if (this.picked[v] && this.picked[v].label)
			return String(this.picked[v].label);
		if (pe && pe.name === v)
			return baseLabel(pe);
		const d = (this.lib && Array.isArray(this.lib.devices)) ? this.lib.devices.filter(function(x) { return x && x.name === v; })[0] : null;
		return (d && d.label) ? String(d.label) : (v === saved && this.now && this.now.name === v) ? baseLabel(this.now) : v;
	},

	changeCount: function() {
		return this.blocks.length + (str(this.vals.persona_stack) !== '' ? 1 : 0) + (str(this.vals.omci_iop_mask) !== '' ? 1 : 0);
	},

	drawModel: function() {
		const self = this;
		if (!this.modelBox)
			return;
		const pe = this.pe();
		const v = str(this.vals.persona);
		const kids = [];
		const btn = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-action gpa-btn', 'aria-haspopup': 'dialog' }, [ _('Change…') ]);
		btn.addEventListener('click', function() { self.openChooser(btn); });
		kids.push(E('div', { 'class': 'gpp-model' }, [ E('span', { 'class': 'gpp-model-name' }, [ this.draftBaseLabel() ]), btn ]));
		if ((v === '' || v === 'auto') && pe && pe.base && pe.base.by === 'identity' && pe.name)
			kids.push(E('p', { 'class': 'gpp-line' }, [ _('Picks %s from the Vendor ID and Equipment ID.').format(baseLabel(pe)) ]));
		if (pe && pe.name && (v === '' || v === 'auto' || pe.name === v)) {
			const ev = pe.evidence || {};
			const chips = gpon.evidenceChips({ match: ev.match, from: ev.from, lines: ev.lines, local: pe.base && pe.base.local });
			if (chips.length)
				kids.push(E('div', { 'class': 'gpa-chips' }, chips));
		}
		if (this.trial)
			kids.push(E('p', { 'class': 'gpp-line gpa-muted' }, [ _('On trial — it is kept if the line stays up, else undone.') ]));
		/* the software family (gpon.onu.persona_stack): its one field */
		const fam = this.familyChoices();
		const sel = this.select(fam, str(this.vals.persona_stack), function(x) { self.vals.persona_stack = x; self.changed(); self.drawModel(); });
		sel.id = 'gpp-family';
		kids.push(E('div', { 'class': 'gpp-row' }, [ E('label', { 'for': 'gpp-family' }, [ _('Software family') ]), sel,
			gpon.tipBadge(_('The OMCI software family the module answers as. "As the model" takes the model\'s own family, or with no model the one of the serial number\'s maker. Change it only when a guide for the operator names one.')) ]));
		const n = this.changeCount();
		const rm = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-remove gpa-btn', 'disabled': n ? null : '' }, [ _('Remove all changes') ]);
		rm.addEventListener('click', function() { self.removeAll(); });
		kids.push(E('div', { 'class': 'gpp-row' }, [ E('span', {}, [ n ? N_(n, '%d change made on this module.', '%d changes made on this module.').format(n)
			: _('No changes: the module answers as the model does.') ]), rm ]));
		this.undoBox = this.undoBox || E('div');
		kids.push(this.undoBox);
		this.refocus(this.modelBox, L.bind(function() { L.dom.content(this.modelBox, kids); }, this));
	},

	familyChoices: function() {
		const pe = this.pe();
		const f = this.forms || {};
		const names = String(f['gpon.onu.persona_stack'] || '').split(':').slice(1).join(':').split('|').filter(function(x) { return x; });
		const labels = {};
		((this.lib && this.lib.stacks) || []).forEach(function(s) { if (s && s.name) labels[s.name] = s.label || s.name; });
		const own = (pe && pe.stack && pe.stack.by !== 'owner') ? familyLabel(pe) : null;
		const out = [ [ '', own ? _('As the model (%s)').format(own) : _('As the model') ] ];
		names.forEach(function(n) { out.push([ n, labels[n] ? labels[n] + ' (' + n + ')' : n ]); });
		const cur = str(this.vals.persona_stack);
		if (cur && names.indexOf(cur) < 0)
			out.push([ cur, cur ]);
		return out;
	},

	openChooser: function(btn) {
		const self = this, pe = this.now;
		const keyNames = String((this.forms || {})['gpon.onu.persona'] || '').replace(/^enum:/, '').split('|')
			.filter(function(n) { return n && n !== 'auto' && n !== 'generic'; });
		const pv = function(id) { const r = presented(pe, id); return (r && r.value != null) ? String(r.value) : ''; };
		const st = (pe && pe.stack) || {};
		ppmod.open({ mode: 'choose', value: str(this.vals.persona), persona: pe, names: keyNames, opener: btn,
			ctx: { vid: str(uci.get('gpon', 'onu', 'vendor_id')) || pv('vendor_id'), eid: str(uci.get('gpon', 'onu', 'equipment_id')) || pv('equipment_id'),
				stack: (st.by === 'serial') ? st.name : null },
			typed: {},
			changes: { n: this.changeCount(), from: this.draftBaseLabel() },
			onUse: function(r) {
				if (r.device)
					self.picked[r.value] = r.device;
				if (r.remove)
					self.removeAll(true);
				if (r.value != null)
					self.vals.persona = String(r.value);
				self.changed();
				self.drawModel();
			} });
	},

	removeAll: function(quiet) {
		const self = this;
		const keep = { blocks: this.blocks.slice(), stack: this.vals.persona_stack, mask: this.vals.omci_iop_mask };
		const n = this.changeCount();
		if (!n)
			return;
		this.blocks = [];
		this.vals.persona_stack = '';
		this.vals.omci_iop_mask = '';
		this.renderAll();
		this.changed();
		if (quiet)
			return;
		const u = gpon.undoLine(N_(n, 'Removed: %d change', 'Removed: %d changes').format(n), function() {
			self.blocks = keep.blocks;
			self.vals.persona_stack = keep.stack;
			self.vals.omci_iop_mask = keep.mask;
			self.renderAll();
			self.changed();
		});
		L.dom.content(this.undoBox, [ u.node ]);
		gpon.announce(N_(n, 'Removed: %d change', 'Removed: %d changes').format(n));
		u.button.focus();
	},

	/* ---------------------------------------------------------------- the groups */
	groups: function() {
		return [
			{ id: 'values', icon: 'sliders', title: _('Presented values'), lead: _('Values the OLT reads besides the label values. Each one here replaces the model\'s.'), empty: _('None: the model\'s values apply.') },
			{ id: 'ports', icon: 'graph', title: _('Ports and cards'), lead: _('How the MIB the OLT uploads is laid out.'), empty: _('None: the model\'s layout applies.') },
			{ id: 'answers', icon: 'talk', title: _('Answers'), lead: _('How the module answers what the OLT requests.'), empty: _('None set here: the model\'s answers apply.') },
			{ id: 'leave', icon: 'refresh', title: _('Leaving the line'), lead: _('What the module tells the OLT before it goes off the line.'), empty: _('As the model.') }
		];
	},

	groupSection: function(g) {
		const self = this;
		const list = ppg.itemList({ label: g.title, empty: g.empty,
			add: { label: _('Add'), kinds: function() { return self.addKinds(g.id); }, onAdd: function(opt) { self.addBlock(opt, null, true); } } });
		this.lists[g.id] = list;
		const meta = E('div', { 'class': 'gpp-gmeta' });
		this.metas[g.id] = meta;
		const sorted = this.blocks.filter(function(b) { return self.groupOf(b.opt) === g.id; }).sort(function(a, b) {
			return self.sortKey(a) < self.sortKey(b) ? -1 : 1; });
		sorted.forEach(function(b) { list.add(self.cardOf(b), false); });
		const body = [ meta ];
		if (g.id === 'answers') {
			this.stripBox = E('div', {});
			body.push(this.stripBox);
		}
		body.push(list.node);
		return ppg.section({ id: g.id, icon: g.icon, title: g.title, lead: g.lead, actions: list.addButton ? [ list.addButton ] : [], body: body });
	},

	/* what each group says beside its blocks: the locked shape, an Add with nothing left to add */
	drawGroupsMeta: function() {
		const self = this, pe = this.pe();
		Object.keys(this.lists || {}).forEach(function(g) {
			const l = self.lists[g];
			if (l.addButton)
				l.addButton.hidden = !self.addKinds(g).length;
			const m = self.metas[g];
			if (!m)
				return;
			if (g === 'ports' && baseTemplate(pe))
				L.dom.content(m, [ E('p', { 'class': 'gpp-line gpp-lockline' }, [ gpon.icon('lock', 16), E('span', {}, [ _('Set by %s\'s own model.').format(baseLabel(pe)), ' ',
					_('Only the MIB template can replace it.') ]) ]) ]);
			else
				L.dom.content(m, []);
		});
		this.drawModel();
	},

	/* the answers group's strip: the model's answer rule, its quirks (each a switch), its fact groups (set aside / apply), its fixed
	 * answers (each can be answered another way) */
	drawStrip: function() {
		const self = this;
		if (!this.stripBox)
			return;
		const pe = this.pe();
		if (!pe) {
			L.dom.content(this.stripBox, []);
			return;
		}
		const who = baseLabel(pe);
		/* a fold keeps the state it has on the page (its toggle event may not have run yet when a switch inside redraws the strip) */
		const isOpen = function(k) { const d = self.stripBox.querySelector('details.gpp-fold-' + k); return d ? d.open : !!self.open[k]; };
		const kids = [ E('h4', {}, [ gpon.icon('lock', 16), _('From %s').format(who) ]) ];
		const ACCEPT = { 'default': _('accept and store'), 'strict': _('refuse'), 'promiscuous': _('accept without storing') };
		const mv = this.modelValue('persona_accept');
		if (mv && ACCEPT[mv])
			kids.push(E('p', { 'class': 'gpp-line' }, [ _('Answer rule: %s.').format(ACCEPT[mv]) ]));
		/* the quirks: checked = in force (the model's, or the owner's row) */
		const base = {};
		(pe.facts || []).forEach(function(f) {
			if (f && f.kind === 'quirks' && (f.applied || f.why === 'set aside') && Array.isArray(f.items))
				f.items.forEach(function(w) { base[w] = true; });
		});
		const rowOf = function(w) { return self.blocks.filter(function(b) { return b.row === 'quirk' && b.parts && b.parts.word === w; })[0] || null; };
		const qs = gpon.rowWords('quirk').map(function(w) {
			const r = rowOf(w), on = r ? !!r.parts.on : !!base[w];
			const id = 'gpp-q-' + w;
			const box = E('input', { 'type': 'checkbox', 'id': id, 'data-quirk': w });
			box.checked = on;
			box.addEventListener('change', function() {
				const cur = rowOf(w);
				if (cur)
					self.removeBlock(cur, true);
				else
					self.addBlock('persona_quirk', { kind: 'quirk', on: !base[w], word: w }, false);
				self.drawStrip();
			});
			return E('div', { 'class': 'gpp-q', 'data-model': base[w] ? '1' : null }, [ E('div', { 'class': 'cbi-checkbox' }, [ box, E('label', { 'for': id }) ]),
				E('label', { 'for': id }, [ E('code', {}, [ w ]), base[w] ? ' ' + _('(model)') : '', r ? ' ' + _('(set here)') : '',
					quirkDesc(w) ? E('span', { 'class': 'gpp-q-desc' }, [ quirkDesc(w) ]) : '' ]) ]);
		});
		kids.push(gpon.details(_('Quirks'), qs, { 'class': 'gpp-fold-quirks', open: isOpen('quirks'), onToggle: function(k, o) { self.open.quirks = o; }, key: 'quirks' }));
		/* the fact groups a fact row can switch */
		const fw = gpon.rowWords('fact');
		const facts = (pe.facts || []).filter(function(f) { return f && fw.indexOf(f.kind) >= 0 && (f.scope === 'device' || f.scope === 'stack'); });
		if (facts.length) {
			const rowFact = function(f) { return self.blocks.filter(function(b) { return b.row === 'fact' && b.parts && b.parts.scope === f.scope && b.parts.word === f.kind; })[0] || null; };
			kids.push(E('ul', { 'class': 'gpp-facts' }, facts.map(function(f) {
				const r = rowFact(f);
				const whose = (f.scope === 'stack') ? _('the software family') : _('the model');
				const what = '%s (%d) — %s'.format(factWord(f.kind), +f.n || 0, whose);
				const state = f.applied ? _('in force') : f.why ? _('not in force: %s').format(String(f.why)) : _('not in force');
				let b;
				if (r)
					b = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-neutral', 'click': function() { self.removeBlock(r, true); self.drawStrip(); } }, [ _('Back to the model\'s') ]);
				else if (f.applied)
					b = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-neutral', 'click': function() {
						self.addBlock('persona_fact', { kind: 'fact', on: false, scope: f.scope, word: f.kind }, false); self.drawStrip(); } }, [ _('Set aside') ]);
				else if (f.why === 'provisional')
					b = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-neutral', 'click': function() {
						self.addBlock('persona_fact', { kind: 'fact', on: true, scope: f.scope, word: f.kind }, false); self.drawStrip(); } }, [ _('Apply') ]);
				return E('li', {}, [ E('span', {}, [ what, ' · ', state ]), b || '' ]);
			})));
		}
		/* the model's fixed answers, row by row: each can be answered another way (an answer block with the answer not chosen) */
		const fixed = [];
		(pe.facts || []).forEach(function(f) {
			if (f && f.kind === 'fixed_answers' && f.applied && Array.isArray(f.rows))
				f.rows.forEach(function(x) { fixed.push(x); });
		});
		if (fixed.length) {
			const li = fixed.slice(0, 60).map(function(x) {
				const parts = { kind: 'answer', cls: +x['class'], action: String(x.action), inst: (x.instance == null) ? null : +x.instance, mask: +x.mask || 0, result: +x.result };
				const t = gpon.rowFormat(parts);
				return E('li', {}, [ E('span', {}, [ E('code', {}, [ t || '?' ]), self.className(parts.cls) ? ' ' + self.className(parts.cls) : '' ]),
					E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-neutral', 'click': function() {
						self.addBlock('persona_answer', Object.assign({}, parts, { result: null }), true, _('the model\'s answer %s').format(t)); } },
					[ _('Answer another way') ]) ]);
			});
			kids.push(gpon.details(N_(fixed.length, 'The model\'s fixed answer (%d)', 'The model\'s fixed answers (%d)').format(fixed.length),
				E('ul', { 'class': 'gpp-facts' }, li), { 'class': 'gpp-fold-fixed', open: isOpen('fixed'), onToggle: function(k, o) { self.open.fixed = o; }, key: 'fixed' }));
		}
		this.refocus(this.stripBox, L.bind(function() { L.dom.content(this.stripBox, [ E('div', { 'class': 'gpp-strip' }, kids) ]); }, this));
	},

	/* ---------------------------------------------------------------- the compatibility switches (W1231 C1) */
	iopSection: function() {
		this.iopBox = E('div', {});
		this.drawIop();
		return ppg.section({ id: 'iop', icon: 'wrench', title: _('Compatibility switches'),
			lead: _('Workarounds built into omcid for particular OLTs. Off unless the model sets one: switch one on only when a guide for the operator names it.'),
			body: [ this.iopBox ] });
	},

	/* the mask in force without the owner's option (the model's, or the module's 0) and with it */
	iopModel: function() {
		const r = presented(this.pe(), 'iop_mask');
		if (!r)
			return { mask: 0, from: 'module' };
		const m = maskOf(r.from === 'owner' ? r.base : r.value);
		return { mask: (m == null) ? 0 : m, from: (r.from === 'owner') ? ((r.base == null || r.base === '' || maskOf(r.base) === 0) ? 'module' : 'device') : r.from };
	},

	drawIop: function() {
		const self = this;
		if (!this.iopBox)
			return;
		const here = str(this.vals.omci_iop_mask) !== '';
		const model = this.iopModel();
		const cur = here ? maskOf(this.vals.omci_iop_mask) : model.mask;
		const pe = this.pe();
		const tag = E('div', { 'class': 'gpp-row' });
		if (here)
			L.dom.content(tag, [ E('span', { 'class': 'gpp-src' }, [ _('(set here)') ]),
				E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-neutral', 'title': _('Use the model\'s value: Save & Apply then removes this setting.'),
					'click': function() { self.vals.omci_iop_mask = ''; self.drawIop(); self.changed(); } }, [ '× ', _('Use the model\'s') ]) ]);
		else
			L.dom.content(tag, [ E('span', { 'class': 'gpp-src' }, [ (model.from === 'device' && pe && pe.name) ? _('(from %s)').format(baseLabel(pe))
				: (model.from === 'stack' && familyLabel(pe)) ? _('(from the %s family)').format(familyLabel(pe)) : _('(the module\'s own)') ]) ]);
		const st = E('div', {});
		const ch = (this.mode === 'ok' && this.then) ? (this.then.changes || []).filter(function(c) { return c && c.uci === 'gpon.onu.omci_iop_mask'; })[0] : null;
		if (here && ch)
			st.appendChild(gpon.chip(ch.state === 'applied' ? 'ok' : ch.state === 'same' ? 'info' : 'err', null,
				ch.state === 'applied' ? _('Applies') : ch.state === 'same' ? _('Same as the model: no effect') : _('Refused: %s').format(str(ch.why))));
		const rows = iopBits().map(function(b) {
			const id = 'gpp-iop-' + b.bit;
			const box = E('input', { 'type': 'checkbox', 'id': id, 'data-bit': String(b.bit) });
			box.checked = cur != null && (cur & b.bit) !== 0;
			box.addEventListener('change', function() {
				const base = (str(self.vals.omci_iop_mask) !== '') ? (maskOf(self.vals.omci_iop_mask) || 0) : self.iopModel().mask;
				const m = box.checked ? (base | b.bit) : (base & ~b.bit);
				self.vals.omci_iop_mask = (m === self.iopModel().mask) ? '' : String(m);   /* the model's mask = no setting (C4: absent is unchanged) */
				self.drawIop();
				self.changed();
			});
			return E('div', { 'class': 'gpp-sw' }, [ E('div', { 'class': 'cbi-checkbox' }, [ box, E('label', { 'for': id }) ]),
				E('label', { 'for': id }, [ b.label, ' ', E('code', {}, [ '0x' + ('0' + b.bit.toString(16)).slice(-2) ]),
					b.known ? '' : E('span', { 'class': 'gpp-q-desc' }, [ _('What this switch does is only partly known.') ]) ]) ]);
		});
		const extra = (cur != null && (cur & ~63)) ? E('p', { 'class': 'gpp-help' }, [ _('The mask also sets bits no switch here stands for (%s); they are kept.').format('0x' + (cur & ~63).toString(16)) ])
			: (cur == null) ? E('p', { 'class': 'gpp-help' }, [ _('The stored value "%s" is not a number; a switch replaces it.').format(str(this.vals.omci_iop_mask)) ]) : '';
		this.refocus(this.iopBox, L.bind(function() { L.dom.content(this.iopBox, [ tag, st, E('div', {}, rows), extra,
			gpon.details(_('What each switch does'), E('div', { 'class': 'gpp-help', 'style': 'white-space:pre-line' }, [
				_('The interoperability (IOP) mask omcid gets when it starts, one switch per bit. What each bit does was read from the omcid program:\n0x01 — omcid forwards multicast (IPTV) joins the OLT has not authorized and handles multicast without a VLAN (the Alcatel-Lucent behaviour).\n0x02 — when the OLT sets a T-CONT\'s allocation ID to 0xFF or 0xFFFF, omcid keeps the upstream allocation instead of ending it (omcid logs "IOP option to skip Alloc-IDs termination upon T-CONT deactivation").\n0x04 — the extended VLAN rule programming re-reads each rule the OLT sends; the exact effect is not fully decoded.\n0x08 — the downstream extended-VLAN treatment, next to the message "Can\'t set IOP DS ExtVLAN action": two fields are cleared, not fully decoded.\n0x10 — when the OLT sets a traffic descriptor, omcid multiplies its rates (CIR/PIR) by 125, so the OLT\'s numbers are read as kbit/s.\n0x20 — enables common-IP handling for extended VLAN rules, with Layer 2 metering only.') ])) ]); }, this));
	},

	/* ---------------------------------------------------------------- from this line */
	lineSection: function() {
		this.lineBox = E('div', {});
		return ppg.section({ id: 'line', icon: 'talk', title: _('From this line'),
			lead: _('The OLT requested these and the module did not carry them out. If the operator\'s ONT answers one another way, add that answer.'),
			body: [ this.lineBox ] });
	},

	sugSource: function(s) {
		const pe = this.pe();
		const who = (s.source === 'stack') ? (familyLabel(pe) ? _('The %s family').format(familyLabel(pe)) : _('The software family'))
			: (pe && pe.name) ? baseLabel(pe) : _('The model');
		const ev = { model: _('confirmed'), maker: _('from the maker\'s firmware'), provisional: _('not yet confirmed') }[s.evidence] || str(s.evidence);
		return _('%s answers %s (%s).').format(who, resultWord(s.result), ev);
	},

	drawLine: function() {
		const self = this;
		if (!this.lineBox)
			return;
		if (this.mode === 'down') {
			L.dom.content(this.lineBox, [ E('p', { 'class': 'ppg-empty' }, [ _('The module\'s GPON service is not running: the requests are shown once it runs.') ]) ]);
			return;
		}
		if (this.mode !== 'ok' || !this.preview) {
			L.dom.content(this.lineBox, [ E('p', { 'class': 'ppg-empty' }, [ _('Not checked yet') ]) ]);
			return;
		}
		const sg = Array.isArray(this.preview.suggest) ? this.preview.suggest : [];
		const more = +this.preview.suggest_more || 0;
		const conn = E('a', { 'href': L.url('admin/gpon/connection') }, [ _('All requests: Connection ›') ]);
		if (!sg.length) {
			L.dom.content(this.lineBox, [ E('p', { 'class': 'ppg-empty' }, [ _('Nothing to answer: every request of the OLT was carried out or is answered by the profile.') ]),
				E('p', {}, [ conn ]) ]);
			return;
		}
		const items = sg.map(function(s) {
			const cls = +s['class'];
			const name = s.name ? '%s (%d)'.format(s.name, cls) : _('item %d').format(cls);
			const what = [ actionWord(s.action) ].concat(s.inst != null ? [ _('instance %d').format(+s.inst) ] : []).join(' · ');
			const how = (s.answer === 'refused') ? _('refused') : _('answered done, without effect');
			const after = [];
			if (+s.reset > 0) after.push(N_(+s.reset, 'the OLT then reset the MIB once', 'the OLT then reset the MIB %d times').format(+s.reset));
			if (+s.retried > 0) after.push(N_(+s.retried, 'the OLT asked again once', 'the OLT asked again %d times').format(+s.retried));
			const line1 = E('p', {}, [ E('strong', {}, [ name ]), ' · ', what ]);
			const line2 = E('p', { 'class': 'gpa-small' }, [ N_(+s.n || 1, '%s, once', '%s, %d times').format(how, +s.n || 1) + (after.length ? '; ' + after.join('; ') : '') + '.' ]);
			const line3 = (s.evidence != null) ? E('p', { 'class': 'gpa-small' }, [ self.sugSource(s), s.not_in_force ? ' ' + _('Not in force: %s.').format(String(s.not_in_force)) : '' ])
				: E('p', { 'class': 'gpa-small gpa-muted' }, [ _('No record says how the operator\'s ONT answers it: choose the answer when its block opens.') ]);
			const add = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-add gpa-btn', 'click': function() { self.addFromSuggestion(s); } },
				[ gpon.icon('plus', 16), _('Add an answer') ]);
			return E('li', { 'data-row': str(s.row) }, [ E('div', {}, [ line1, line2, line3 ]), add ]);
		});
		L.dom.content(this.lineBox, [ E('ul', { 'class': 'gpp-sug' }, items),
			E('p', {}, [ more ? N_(more, '%d more request.', '%d more requests.').format(more) + ' ' : '', conn ]) ]);
	},

	/* a suggestion as an answer block: class, action and instance from the request; the answer only where a fact gives it */
	addFromSuggestion: function(s) {
		const parts = { kind: 'answer', cls: +s['class'], action: String(s.action), inst: (s.inst == null) ? null : +s.inst, mask: 0,
			result: (s.evidence != null && s.result != null) ? +s.result : null };
		return this.addBlock('persona_answer', parts, true, (s.evidence != null) ? this.sugSource(s) : null);
	},

	/* #add=answer:CLASS.ACTION[.INSTANCE] (the Connection page's ledger) · #opt=OPTION (ONU Configuration's card) */
	fromHash: function() {
		const h = String(window.location.hash || '');
		let m = /^#add=answer:([0-9]{1,5})\.([a-z_]+)(?:\.([0-9]{1,5}))?$/.exec(h);
		if (m && gpon.rowWords('answer').indexOf(m[2]) >= 0 && +m[1] <= 65535) {
			const sg = (this.preview && Array.isArray(this.preview.suggest)) ? this.preview.suggest : [];
			const s = sg.filter(function(x) { return x && +x['class'] === +m[1] && x.action === m[2] && (m[3] == null || +x.inst === +m[3]); })[0];
			if (s)
				this.addFromSuggestion(s);
			else
				this.addBlock('persona_answer', { kind: 'answer', cls: +m[1], action: m[2], inst: (m[3] == null) ? null : +m[3], mask: 0, result: null }, true);
			try { history.replaceState(null, '', window.location.pathname + window.location.search); } catch (e) {}
			return;
		}
		m = /^#opt=([a-z_]+)$/.exec(h);
		if (m && PROFILE_OPTS[m[1]]) {
			const b = this.blocks.filter(function(x) { return x.opt === m[1]; })[0];
			const t = (b && b.card) ? b.card.node : document.getElementById('ppg-' + PROFILE_OPTS[m[1]].group);
			if (t && t.scrollIntoView)
				t.scrollIntoView({ block: 'center' });
			if (b && b.card)
				b.card.open();
		}
	},

	/* ---------------------------------------------------------------- share: keep, download, upload, the local profiles */
	shareSection: function() {
		const self = this;
		this.shareOut = E('div', { 'class': 'gpp-share-out', 'aria-live': 'polite' });
		this.keepBtn = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-action gpa-btn' }, [ gpon.icon('bookmark', 16), _('Keep as a profile…') ]);
		this.keepBtn.addEventListener('click', function() { self.keepDialog(); });
		this.keepWhy = E('p', { 'class': 'gpp-help' });
		const dl = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-action gpa-btn' }, [ gpon.icon('download', 16), _('Download…') ]);
		dl.addEventListener('click', function() { self.downloadDialog(dl); });
		const file = E('input', { 'type': 'file', 'accept': '.json,application/json', 'style': 'display:none' });
		file.addEventListener('change', function(ev) {
			const f = ev.target.files && ev.target.files[0];
			if (!f)
				return;
			/* uhttpd takes at most 64 KiB in one request (UH_UBUS_MAX_POST_SIZE) and the file travels JSON-escaped (+~20 %): past
			 * 48 KiB it would fail there with no word on why — the module itself takes up to 160 KiB (PF_FILE_MAX) */
			if (f.size > 49152) {
				ev.target.value = '';
				self.say('err', _('This file is too large to send from the browser (%d KB, at most 48 KB). Copy it to the module and run: omng profile import FILE').format(Math.ceil(f.size / 1024)));
				return;
			}
			const rd = new FileReader();
			rd.onload = function() { ev.target.value = ''; self.planDialog(String(rd.result || '')); };
			rd.readAsText(f);
		});
		const ul = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-action gpa-btn' }, [ gpon.icon('upload', 16), _('Upload a profile…') ]);
		ul.addEventListener('click', function() { file.click(); });
		this.localsBox = E('div', { 'class': 'gpp-locals' });
		this.drawLocals();
		this.drawKeep();
		return ppg.section({ id: 'share', icon: 'download', title: _('Share'), body: [
			E('div', { 'class': 'gpp-acts' }, [ this.keepBtn, dl, ul, file ]), this.keepWhy,
			E('p', { 'class': 'gpp-help' }, [ _('A downloaded identity never carries the serial number, passwords, LOID or addresses.') ]),
			this.shareOut, this.localsBox ] });
	},

	say: function(kind, text, more) {
		L.dom.content(this.shareOut, text ? gpon.notice(kind, [ E('p', {}, [ text ]) ].concat(more || [])) : '');
	},

	/* Keep: from what is IN FORCE only (W1225 §3.2) — the page unchanged, nothing unsaved in the session, the saved settings in force */
	keepBlocker: function() {
		if (!this.running) return _('The module\'s GPON service is not running.');
		if (this.trial) return _('Keep or undo the trial first.');
		if (this.dirty() || this.stagedAny()) return _('Save & Apply the changes first: a profile is kept from what is in force.');
		if (this.mode !== 'ok' || !this.preview) return _('Not checked yet');
		if (this.preview.same !== true) return _('The saved settings are not in force yet: Save & Apply first.');
		return null;
	},

	drawKeep: function() {
		if (!this.keepBtn)
			return;
		const why = this.keepBlocker();
		this.keepBtn.disabled = !!why;
		L.dom.content(this.keepWhy, why ? [ _('Keep as a profile:'), ' ', why ] : [ _('Keep as a profile: the profile in force kept under a name, listed under "Made on this module" when a model is chosen.') ]);
	},

	locals: function() {
		const pe = this.now;
		return ((pe && pe.library && Array.isArray(pe.library.local)) ? pe.library.local : []).filter(function(x) { return x && x.loaded === true && x.name; })
			.map(function(x) { return String(x.name); });
	},

	/* what a kept file cannot hold (pf_doc.c: the owner's OMCC version is run, not presented; the family's fact rows are stack rows) */
	keepLimits: function() {
		const ch = (this.now && this.now.changes) || [];
		const out = [];
		if (ch.some(function(c) { return c && c.uci === 'gpon.onu.omcc_version' && c.state === 'applied'; }))
			out.push(_('the OMCC version the module runs'));
		if (ch.some(function(c) { return c && c.uci === 'gpon.onu.persona_fact' && /^[+-]stack\./.test(str(c.value)); }))
			out.push(_('the software family\'s fact switches'));
		return out.length ? _('The profile file cannot hold %s: it stays a setting beside the profile.').format(out.join(_(' and '))) : null;
	},

	keepDialog: function() {
		const self = this;
		const input = E('input', { 'type': 'text', 'class': 'cbi-input-text', 'maxlength': '64', 'id': 'gpp-keep-label', 'placeholder': _('e.g. My FGW6') });
		const err = E('div', { 'class': 'gpp-err', 'aria-live': 'polite' });
		const rep = E('input', { 'type': 'checkbox', 'id': 'gpp-keep-replace' });
		const repRow = E('div', { 'class': 'gpp-check', 'hidden': '' }, [ rep, E('label', { 'for': 'gpp-keep-replace' }, [ E('span', { 'class': 'gpp-rep-t' }) ]) ]);
		const lim = this.keepLimits();
		let dlg = null;
		const check = function() {
			const v = input.value;
			const name = nameOfLabel(v);
			const ok = labelOk(v) && !!name;
			L.dom.content(err, (v === '' || ok) ? [] : [ _('1 to 64 characters with at least one letter or digit, no blank at the start or at the end.') ]);
			const exists = ok && self.locals().indexOf(name) >= 0;
			repRow.hidden = !exists;
			if (exists)
				repRow.querySelector('.gpp-rep-t').textContent = _('A profile named %s is kept already. Replace it.').format(name);
			const b = dlg && dlg.node ? dlg.node.querySelector('.gpp-keep-go') : null;
			if (b)
				b.disabled = !ok || (exists && !rep.checked);
			return ok;
		};
		input.addEventListener('input', check);
		rep.addEventListener('change', check);
		dlg = gpon.dialog({ title: _('Keep as a profile'), focus: input, body: [
			E('p', {}, [ _('The profile in force is kept on this module under the name typed here. It is then listed under "Made on this module" when a model is chosen.') ]),
			E('div', { 'class': 'gpp-dlg-f' }, [ E('label', { 'for': 'gpp-keep-label' }, [ _('Name') ]), input, err ]), repRow,
			lim ? E('p', { 'class': 'gpp-help' }, [ lim ]) : '' ],
			actions: [ { label: _('Cancel'), cancel: true },
				{ label: _('Keep'), icon: 'bookmark', cls: 'cbi-button-action important gpp-keep-go', disabled: true, fn: function(d) {
					if (!check()) return;
					d.busy(true);
					return self.keep(input.value, !repRow.hidden && rep.checked, d);
				} } ] });
		check();
	},

	keep: function(label, replace, dlg) {
		const self = this;
		return L.resolveDefault(gpon.callProfileKeep(label, replace ? true : undefined), null).then(function(r) {
			dlg.close();
			if (!r || r.ok !== true) {
				self.say('err', _('Not kept: %s').format(String((r && r.error) || _('no answer'))));
				return;
			}
			ppmod.forget();
			const name = String(r.name || nameOfLabel(label) || '');
			/* "Use it now" only with the module's plan of choosing it (profile_keep's changes; none = it is chosen as a model) */
			const use = Array.isArray(r.changes) ? E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-action gpa-btn',
				'click': function() { self.useKept(name, label, r.changes); } }, [ gpon.icon('check', 16), _('Use it now') ]) : '';
			const lim = self.keepLimits();
			self.say('info', (r.code === 'unchanged') ? _('This profile is kept already as %s.').format(label)
				: _('Kept as %s. It is listed under "Made on this module" when a model is chosen.').format(label),
				[ use ? E('div', { 'class': 'gpp-acts' }, [ use ]) : '', lim ? E('p', { 'class': 'gpp-help' }, [ lim ]) : '' ]);
			/* omcid read the new file (omng profile keep's dry-run reload): its list of local profiles again, and the option's form
			 * (the persona key form names every installed profile: without the new one the validator would refuse "Use it now") */
			return Promise.all([ L.resolveDefault(gpon.callProfileGet(), null), gpon.loadKeyForms() ]).then(function(r) {
				const pg = r[0];
				self.forms = r[1] || self.forms;
				if (pg && pg.running && pg.persona) {
					self.now = pg.persona;
					self.drawLocals();
				}
				/* and the library again (forgotten above): the new profile's label beside its name */
				return ppmod.library(self.now).then(function(lib) {
					if (lib && Array.isArray(lib.devices)) {
						self.lib = lib;
						self.drawLocals();
					}
				});
			});
		});
	},

	/* what choosing a kept profile means, into the page: the module's own plan (profile_keep's `changes`, the agent's syntax
	 * uci:gpon.onu.OPTION=VALUE | +=ROW | -=ROW, in order) staged in the draft — Save / Save & Apply apply it. A change of an option
	 * this page does not edit, or an operator a value option cannot take, stages nothing (said) */
	useKept: function(name, label, changes) {
		const self = this, ops = [];
		const ok = Array.isArray(changes) && changes.length > 0 && changes.every(function(c) {
			const m = /^uci:gpon\.onu\.([a-z0-9_]+)(\+=|-=|=)(.*)$/.exec(String(c));
			const d = m ? PROFILE_OPTS[m[1]] : null;
			if (!d || (d.kind !== 'rows' && m[2] !== '='))
				return false;
			ops.push({ opt: m[1], op: m[2], v: m[3] });
			return true;
		});
		if (!ok) {
			this.say('err', _('Not chosen: the module\'s plan for this profile holds a change this page cannot make.'));
			return;
		}
		ops.forEach(function(x) {
			const d = PROFILE_OPTS[x.opt];
			if (d.group === 'model' || d.kind === 'mask') {
				self.vals[x.opt] = x.v;
				return;
			}
			if (d.kind === 'rows' && x.op === '-=') {
				const b = self.blocks.filter(function(y) { return y.opt === x.opt && self.valOf(y) === x.v; })[0];
				self.blocks = self.blocks.filter(function(y) { return y !== b; });
				return;
			}
			if (x.op === '=')
				self.blocks = self.blocks.filter(function(b) { return b.opt !== x.opt; });
			if (x.v !== '')
				self.blocks.push(d.kind === 'rows' ? self.rowBlock(x.opt, x.v, null) : self.oneBlock(x.opt, x.v));
		});
		this.picked[name] = { name: name, label: label };
		this.renderAll();
		this.changed();
		this.say('info', _('%s is chosen as the model, with the changes it holds removed from the settings. Save & Apply makes the module use it.').format(label));
		gpon.announce(_('%s is chosen as the model.').format(label));
	},

	downloadDialog: function(btn) {
		const self = this;
		const op = E('input', { 'type': 'text', 'class': 'cbi-input-text', 'id': 'gpp-dl-op', 'maxlength': '40', 'placeholder': _('e.g. MEO') });
		const co = E('input', { 'type': 'text', 'class': 'cbi-input-text', 'id': 'gpp-dl-co', 'maxlength': '2', 'placeholder': _('e.g. PT') });
		const err = E('div', { 'class': 'gpp-err', 'aria-live': 'polite' });
		gpon.dialog({ title: _('Download this identity'), focus: op, body: [
			E('p', {}, [ _('The profile in force, as a file another module can upload. Both fields are optional: they help others find it.') ]),
			E('div', { 'class': 'gpp-dlg-f' }, [ E('label', { 'for': 'gpp-dl-op' }, [ _('Operator') ]), op ]),
			E('div', { 'class': 'gpp-dlg-f' }, [ E('label', { 'for': 'gpp-dl-co' }, [ _('Country (two capital letters)') ]), co ]), err ],
			actions: [ { label: _('Cancel'), cancel: true }, { label: _('Download'), icon: 'download', cls: 'cbi-button-action important', fn: function(d) {
				const o = op.value.trim(), c = co.value.trim().toUpperCase();
				if (o !== '' && !/^[A-Za-z0-9.,&()'\/+-]([A-Za-z0-9 .,&()'\/+-]{0,38}[A-Za-z0-9.,&()'\/+-])?$/.test(o)) {
					L.dom.content(err, [ _('Operator: 1 to 40 letters, digits, blanks and . , - & ( ) \' / +') ]);
					return;
				}
				if (c !== '' && !/^[A-Z][A-Z]$/.test(c)) {
					L.dom.content(err, [ _('Country: two capital letters.') ]);
					return;
				}
				d.busy(true);
				return self.exportIt(o || undefined, c || undefined).then(function() { d.close(); });
			} } ] });
	},

	exportIt: function(op, co) {
		const self = this;
		const slug = function(t) { return String(t || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'module'; };
		const whatWord = function(why) {
			const w = String(why || '');
			if (/serial/i.test(w)) return _('serial number', 'what an export holds');
			if (/password/i.test(w)) return _('password', 'what an export holds');
			if (/LOID/.test(w)) return _('LOID', 'what an export holds');
			if (/MAC/.test(w)) return _('MAC address', 'what an export holds');
			if (/address/i.test(w)) return _('address', 'what an export holds');
			return w;
		};
		return L.resolveDefault(gpon.callProfileExport(op, co), null).then(function(r) {
			if (r && r.ok === true && typeof r.text === 'string') {
				let label = baseLabel(self.now);
				try { const d = JSON.parse(r.text); if (d && d.device && d.device.label) label = d.device.label; } catch (e) { /* the file as it is */ }
				gpon.saveFile('identity-' + slug(label) + '.json', r.text, 'application/json');
				self.say(null, null);
			}
			else if (r && r.refused && r.refused.field)
				self.say('warn', _('Not exported: %s looks like this module\'s own %s.').format(String(r.refused.field), whatWord(r.refused.why)));
			else
				self.say('err', _('Not exported: %s').format(String((r && r.error) || _('no answer'))));
		});
	},

	planDialog: function(text) {
		const self = this;
		return L.resolveDefault(gpon.callProfileImportPlan(text), null).then(function(p) {
			if (!p || p.ok !== true) {
				self.say('err', _('Not imported: %s').format(String((p && p.error) || _('no answer'))));
				return;
			}
			const kids = [ E('p', {}, [ E('strong', {}, [ _('Model:') ]), ' ', String(p.label || p.name || ''),
				(p.based_on && p.based_on.label) ? ' ' + _('(based on %s)').format(String(p.based_on.label)) : '' ]) ];
			const diff = Array.isArray(p.diff) ? p.diff.filter(function(d) { return d && d.field; }) : [];
			kids.push(E('h5', {}, [ _('Changes', 'import plan') ]));
			kids.push(diff.length ? ppg.kvDiff(diff.map(function(d) {
				return [ String(d.field), (d.now != null && d.now !== '') ? String(d.now) : _('(empty)'), (d.then != null && d.then !== '') ? String(d.then) : _('(empty)') ];
			})) : E('p', {}, [ _('No value changes.') ]));
			const adv = Array.isArray(p.router_advice) ? p.router_advice : [];
			if (adv.length)
				kids.push(E('h5', {}, [ _('What the router must do') ]), E('ul', { 'class': 'gpon-advice' }, adv.map(function(a) { return gpon.adviceItem(a); }).filter(function(x) { return x; })),
					E('p', { 'class': 'gpa-small gpa-muted' }, [ _('Not checked by the module.') ]));
			const warns = Array.isArray(p.warnings) ? p.warnings.filter(function(w) { return w; }) : [];
			if (warns.length)
				kids.push(E('h5', {}, [ _('Warnings') ]), E('ul', {}, warns.map(function(w) { return E('li', { 'style': 'color:inherit' }, [ String(w) ]); })));
			kids.push(E('p', {}, [ _('On trial — it is kept if the line stays up, else undone.') ]));
			gpon.dialog({ title: _('Upload a profile'), body: kids,
				actions: [ { label: _('Cancel'), cancel: true },
					{ label: _('Try it'), cls: 'cbi-button-action important', fn: function(d) { d.busy(true); return self.importTry(text, d); } } ] });
		});
	},

	importTry: function(text, dlg) {
		const self = this;
		return L.resolveDefault(gpon.callProfileImportTry(text), null).then(function(r) {
			dlg.close();
			if (r && r.ok === true)
				return self.reload().then(function() { self.say('info', _('On trial — it is kept if the line stays up, else undone.')); });
			if (r && r.code === 'pending')
				self.say('info', _('The trial is starting. Reload the page in a minute to see it.'));
			else
				self.say('err', _('Not tried: %s').format(String((r && r.error) || _('no answer'))));
		});
	},

	drawLocals: function() {
		const self = this;
		if (!this.localsBox)
			return;
		const names = this.locals();
		if (!names.length) {
			L.dom.content(this.localsBox, []);
			return;
		}
		const rows = names.map(function(n) {
			const inUse = !!(self.now && self.now.name === n);
			const d = (self.lib && Array.isArray(self.lib.devices)) ? self.lib.devices.filter(function(x) { return x && x.name === n; })[0] : null;
			const lab = (d && d.label) ? String(d.label) + ' ' : '';
			const li = E('div', {}, [ E('span', {}, [ lab, E('code', {}, [ n ]) ]) ]);
			const btn = E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-remove', 'disabled': inUse ? '' : null }, [ _('Remove') ]);
			btn.addEventListener('click', function() {
				btn.disabled = true;
				L.resolveDefault(gpon.callProfileRemove(n), null).then(function(r) {
					if (r && r.ok === true) {
						li.remove();
						ppmod.forget();
						self.say('info', _('Removed: %s').format(lab.trim() || n));
						return;
					}
					btn.disabled = false;
					self.say('warn', (r && r.code === 'refused') ? _('In use — choose another model first.') : _('Not removed: %s').format(String((r && r.error) || _('no answer'))));
				});
			});
			li.appendChild(btn);
			if (inUse)
				li.appendChild(E('span', { 'class': 'gpa-small gpa-muted' }, [ _('In use — choose another model first.') ]));
			return li;
		});
		L.dom.content(this.localsBox, [ E('h4', { 'style': 'margin:1em 0 .4em' }, [ _('Made on this module') ]) ].concat(rows));
	},

	/* ---------------------------------------------------------------- what the OLT will see (the aside) */
	asideSection: function() {
		this.pvBox = E('div', { 'class': 'gpp-pv' });
		return ppg.section({ id: 'preview', icon: 'plate', title: _('What the OLT will see'), body: [ this.pvBox ] });
	},

	shapeText: function(pe) {
		const s = (pe && pe.shape) || {};
		if (s.from === 'device')
			return _('the model\'s own template (%s)').format(str(s.template || baseLabel(pe)));
		if (s.from === 'owner')
			return str(s.template);
		return [ s.uni_type ? String(s.uni_type).toUpperCase() : null, (s.uni_type === 'veip' && s.veip_layout) ? String(s.veip_layout) : null,
			(s.pon_slot != null) ? _('slot %d').format(+s.pon_slot) : null, (s.ip_hosts != null && +s.ip_hosts > 1) ? _('%d IP hosts').format(+s.ip_hosts) : null ]
			.filter(function(x) { return x; }).join(' · ') || null;
	},

	presText: function(pe, id) {
		const r = presented(pe, id);
		if (!r)
			return null;
		if (r.value == null)
			return _('the module\'s own');
		const v = String(r.value);
		switch (id) {
		case 'omcc': return /^[0-9]+$/.test(v) ? '0x%s (%d)'.format(hex2(+v), +v) : v;
		case 'tm_option': return this.valueText('tm_option', v);
		case 'ident_pad': return this.valueText('ident_pad', v);
		case 'card_identity': return this.valueText('cp_hw_ver_sync', v);
		case 'iop_mask': { const m = maskOf(v); return (m === 0) ? _('none') : (m != null) ? '0x' + ('0' + m.toString(16)).slice(-2) : v; }
		}
		return v === '' ? _('(empty)') : v;
	},

	diffRows: function(a, b) {
		const self = this;
		const lab = _('Typed on ONU Configuration.');
		const pres = [ [ 'vendor_id', _('Vendor ID'), lab ], [ 'equipment_id', _('Equipment ID'), lab ], [ 'ont_version', _('ONT Version'), lab ],
			[ 'sw_version_0', _('Software Version'), lab ], [ 'sw_version_1', _('Software Version (Image 1)'), lab ], [ 'omcc', _('OMCC Version') ],
			[ 'tm_option', _('Traffic Management Option') ], [ 'ident_pad', _('Identity Padding') ], [ 'card_identity', _('Card Identity') ],
			[ 'iop_mask', _('Compatibility switches') ] ];
		const ACC = { 'default': _('accept and store'), 'strict': _('refuse'), 'promiscuous': _('accept without storing') };
		const q = function(pe) { const w = quirksInForce(pe); return w.length ? w.join(', ') : _('none'); };
		const rows = [ [ _('Model'), baseLabel(a), baseLabel(b) ], [ _('Software family'), familyLabel(a), familyLabel(b) ] ];
		pres.forEach(function(p) { rows.push([ p[1], self.presText(a, p[0]), self.presText(b, p[0]), p[2] ]); });
		rows.push([ _('Ports'), this.shapeText(a), this.shapeText(b) ], [ _('Answer Rule'), ACC[a && a.accept] || null, ACC[b && b.accept] || null ],
			[ _('Quirks'), q(a), q(b) ], [ _('Fixed answers'), String(factCount(a, [ 'fixed_answers' ], 'persona_answer')), String(factCount(b, [ 'fixed_answers' ], 'persona_answer')) ],
			[ _('Attribute facts'), String(factCount(a, [ 'classes' ], 'persona_attr')), String(factCount(b, [ 'classes' ], 'persona_attr')) ],
			[ _('Dying Gasp'), a ? (a.dying_gasp ? _('announced') : _('not announced')) : null, b ? (b.dying_gasp ? _('announced') : _('not announced')) : null ]);
		return rows;
	},

	drawAside: function() {
		const self = this;
		if (!this.pvBox)
			return;
		/* the line, what Save & Apply does, Try it first (and an open trial), then the values: the actions stay at the top of a
		 * column that scrolls on its own */
		const kids = [];
		let table = null;
		const d = this.draftSet();
		const sum = E('p', { 'class': 'gpp-pv-sum', 'aria-live': 'polite' });
		kids.push(sum);
		if (this.mode === 'down') {
			kids.push(gpon.notice('wait', [ E('p', {}, [ _('The module\'s GPON service is not running: the changes are checked when it starts.') ]) ]));
			sum.textContent = _('Not checked');
		}
		else if (this.mode === 'invalid') {
			sum.textContent = _('Not checked: a value is refused (see the change marked in red).');
		}
		else if (this.mode === 'error') {
			sum.textContent = _('Not checked: %s').format(str((this.preview && this.preview.error) || _('no answer')));
		}
		else if (this.mode !== 'ok' || !this.preview) {
			sum.textContent = _('Checking…');
		}
		else {
			const a = this.now, b = this.then;
			const rows = this.diffRows(a, b);
			const n = rows.filter(function(r) { return str(r[1]) !== str(r[2]); }).length;
			const sameKey = !!(a && b && a.key && a.key === b.key);
			sum.textContent = sameKey ? _('The OLT sees no difference from now.') : n ? N_(n, '%d difference from now.', '%d differences from now.').format(n)
				: _('The OLT gets other answers than now; the values stay the same.');
			table = ppg.kvDiff(rows);
			if (window.matchMedia && window.matchMedia('(max-width: 700px)').matches)
				table = gpon.details(_('Show the values'), table);
			const pl = this.preview.plan || {};
			const lines = [];
			if ((pl.reregister || []).length)
				lines.push(_('Save & Apply makes the module re-register with the OLT.'));
			else if ((pl.live || []).length)
				lines.push(_('Save & Apply applies the changes at once.'));
			(pl.refused || []).forEach(function(r) { if (r && r.key) lines.push(_('Not applied: %s — %s').format(optTitle(String(r.key).replace(/^gpon\.onu\./, '')), str(r.why))); });
			lines.forEach(function(l) { kids.push(E('p', { 'class': 'gpp-plan' }, [ l ])); });
		}
		if (d.incomplete)
			kids.push(E('p', { 'class': 'gpp-plan' }, [ N_(d.incomplete, '%d change is not complete: it is left out until it is.', '%d changes are not complete: they are left out until they are.').format(d.incomplete) ]));
		/* try it first: the journal, kept if the line stays up */
		const can = this.running && !this.trial && Object.keys(d.set).length > 0 && !d.bad.length && !d.incomplete;
		const tb = E('button', { 'type': 'button', 'id': 'gpp-try-btn', 'class': 'btn cbi-button cbi-button-action gpa-btn', 'disabled': can ? null : '' },
			[ gpon.icon('flask', 16), _('Try it first') ]);
		tb.addEventListener('click', function() { self.tryFirst(tb); });
		const tryBox = E('div', { 'class': 'gpp-try' }, [ tb, E('p', { 'class': 'gpp-help' }, [ this.trial ? _('A trial is open: keep it or undo it first.')
			: !Object.keys(d.set).length ? _('Change something first: the trial tries the changes of this page.') : _('Kept if the line stays up, else undone. The page\'s changes are tried without saving them.') ]) ]);
		if (this.trial)
			tryBox.appendChild(gpon.trialBar(this.trial, { held: true, title: _('Changes on trial'), onDone: function() { return self.reload(); } }));
		kids.push(tryBox);
		if (table)
			kids.push(table);
		kids.push(E('p', { 'class': 'gpp-help' }, [ _('The label values (Vendor ID, Equipment ID, versions) are typed on ONU Configuration.'), ' ',
			E('a', { 'href': L.url('admin/gpon/config_onu') }, [ _('Open ONU Configuration') ]) ]));
		this.refocus(this.pvBox, L.bind(function() { L.dom.content(this.pvBox, kids); }, this));
	},

	tryFirst: function(btn) {
		const self = this, d = this.draftSet();
		if (!Object.keys(d.set).length || d.bad.length || d.incomplete)
			return;
		const body = E('div', {}, [ E('p', { 'class': 'spinning' }, [ _('Checking what the trial means…') ]) ]);
		let iu = null, ok = false;
		const dlg = gpon.dialog({ title: _('Try the changes first'), body: body, opener: btn,
			actions: [ { label: _('Cancel'), cancel: true },
				{ label: _('Try it'), icon: 'flask', cls: 'cbi-button-action important gpp-try-go', disabled: true, fn: function(dl) {
					if (!ok || (iu && !iu.checked)) return;
					dl.busy(true);
					return L.resolveDefault(gpon.callProfileTry(d.set, false, (iu && iu.checked) ? true : undefined), null).then(function(r) {
						dl.close();
						if (r && r.ok === true && r.code === 'unchanged')
							gpon.notify(true, _('Nothing to try: the settings already hold these values.'));
						else if (r && r.ok === true)
							return self.reload();
						else if (r && r.code === 'pending')
							gpon.notify(true, _('The trial is starting. Reload the page in a minute to see it.'));
						else
							gpon.notify(false, _('Not tried: %s').format(String((r && r.error) || _('no answer'))));
					});
				} } ] });
		const go = function() { return dlg.node ? dlg.node.querySelector('.gpp-try-go') : null; };
		L.resolveDefault(gpon.callProfileTry(d.set, true, undefined), null).then(function(r) {
			const kids = [];
			if (!r || r.ok !== true) {
				const why = (r && r.code === 'no-trials') ? _('Trials are not available on this module: save the changes instead.')
					: (r && r.code === 'experiment-open') ? _('A trial is open: keep it or undo it first.')
					: _('Not tried: %s').format(String((r && r.error) || _('no answer')));
				L.dom.content(body, [ gpon.notice('err', [ E('p', {}, [ why ]) ]) ]);
				return;
			}
			const needs = Array.isArray(r.needs) ? r.needs : [];
			const costs = r.costs || {};
			kids.push(E('p', {}, [ (+costs.reregistrations > 0) ? _('The module re-registers with the OLT: the internet stops for up to a minute.')
				: _('The changes apply at once; the module does not re-register.') ]));
			kids.push(E('p', {}, [ _('Kept if the line stays up, else undone.') ]));
			if (costs.verdict === 'not-possible')
				kids.push(gpon.notice('warn', [ E('p', {}, [ _('No light reaches the module: the trial cannot be decided, and its changes are undone when it ends.') ]) ]));
			if (needs.some(function(n) { return /^--accept-one-way/.test(n); })) {
				kids.push(gpon.notice('err', [ E('p', {}, [ _('These changes cannot be tried: save them instead.') ]) ]));
				L.dom.content(body, kids);
				return;
			}
			if (needs.indexOf('--i-understand') >= 0) {
				iu = E('input', { 'type': 'checkbox', 'id': 'gpp-try-iu' });
				iu.addEventListener('change', function() { const b = go(); if (b) b.disabled = !iu.checked; });
				kids.push(E('div', { 'class': 'gpp-check' }, [ iu, E('label', { 'for': 'gpp-try-iu' }, [
					N_(+r.attempts_24h || 0, 'The module re-registered once in the last 24 hours. Try it anyway: the OLT counts another attempt.',
						'The module re-registered %d times in the last 24 hours. Try it anyway: the OLT counts another attempt.').format(+r.attempts_24h || 0) ]) ]));
			}
			L.dom.content(body, kids);
			ok = true;
			const b = go();
			if (b)
				b.disabled = !!(iu && !iu.checked);
		});
	},

	/* ---------------------------------------------------------------- the page */
	drawTop: function() {
		if (!this.topBox)
			return;
		const n = this.changeCount();
		L.dom.content(this.topBox, [ E('span', { 'class': 'gpp-sum' }, [ n ? N_(n, '%s + %d change', '%s + %d changes').format(this.draftBaseLabel(), n) : this.draftBaseLabel() ]),
			this.dirty() ? E('span', { 'class': 'ppg-tag warn' }, [ _('not saved') ]) : this.stagedAny() ? E('span', { 'class': 'ppg-tag warn' }, [ _('saved, not applied') ]) : '' ]);
	},

	drawAll: function() {
		const self = this;
		this.blocks.forEach(function(b) {
			if (b.card) {
				b.card.setFace(self.faceOf(b));
				b.card.setState(self.stateOf(b));
			}
		});
		this.drawTop();
		this.drawModel();
		this.drawStrip();
		this.drawIop();
		this.drawLine();
		this.drawAside();
		this.drawKeep();
		this.drawGroupsMeta();
	},

	renderAll: function() {
		const self = this;
		this.lists = {};
		this.metas = {};
		this.undoBox = null;
		const model = this.modelSection();
		const groups = this.groups().map(function(g) { return self.groupSection(g); });
		const iop = this.iopSection();
		groups.splice(3, 0, iop);   /* Values · Ports and cards · Answers · Compatibility switches · Leaving the line */
		const line = this.lineSection();
		const share = this.shareSection();
		const aside = this.asideSection();
		const bar = ppg.chipBar([ { id: 'model', label: _('Model'), icon: 'plate' }, { id: 'values', label: _('Values'), icon: 'sliders' },
			{ id: 'ports', label: _('Ports and cards'), icon: 'graph' }, { id: 'answers', label: _('Answers'), icon: 'talk' },
			{ id: 'iop', label: _('Compatibility'), icon: 'wrench' }, { id: 'leave', label: _('Leaving the line'), icon: 'refresh' },
			{ id: 'line', label: _('From this line'), icon: 'talk' }, { id: 'share', label: _('Share'), icon: 'download' } ], { label: _('Sections') });
		L.dom.content(this.root, [ bar.node, ppg.split([ model ].concat(groups, [ line, share ]), aside, { asideAfter: model }) ]);
		this.drawAll();
	},

	reload: function() {
		const self = this;
		uci.unload('gpon');
		return Promise.all([ uci.load('gpon'), L.resolveDefault(gpon.callProfileGet(), null), L.resolveDefault(gpon.callAgentPage(), null),
			L.resolveDefault(uci.changes(), {}) ]).then(function(r) {
			self.setNow(r[1]);
			self.trial = gpon.trialOf(r[2]);
			self.setStaged(r[3]);
			self.loadFromUci();
			self.cache = {};
			self.preview = null;
			self.then = null;
			self.renderAll();
			self.refreshPreview(true);
		});
	},

	render: function(data) {
		const self = this;
		injectStyle();
		gpon.injectStyle();
		this.seq = 0;
		this.picked = {};
		this.open = {};
		this.cache = {};
		this.forms = data[1] || {};
		this.caps = data[2] || {};
		this.setNow(data[3]);
		this.trial = gpon.trialOf(data[4]);
		this.mt = data[5];
		this.asked = (data[6] && data[6].olt_asked) || null;
		this.names = {};
		((this.asked && this.asked.asked) || []).concat((this.asked && this.asked.expects) || []).forEach(function(r) {
			if (r && r['class'] != null && r.name)
				self.names[+r['class']] = String(r.name);
		});
		this.setStaged(data[7]);
		this.loadFromUci();
		this.mode = this.running ? 'wait' : 'down';
		this.ask = gpon.latest(function(set) {
			return L.resolveDefault(gpon.callProfilePreview(set), { ok: false, code: 'failed', error: _('no answer') });
		}, 800);
		this.root = E('div', { 'class': 'gpp-page' });
		this.topBox = E('div', { 'class': 'gpp-top' });
		const modeNote = E('div');
		gpon.loadMode().then(function(x) { if (!x) L.dom.content(modeNote, gpon.expertNote()); });
		this.renderAll();
		/* the first preview at once (no settling wait), then #add / #opt; the library (the chooser's, and the families' labels) after */
		const first = this.running ? (function() {
			const d = self.draftSet();
			const key = JSON.stringify(d.set);
			self.wantKey = key;
			return L.resolveDefault(gpon.callProfilePreview(d.set), { ok: false, code: 'failed', error: _('no answer') }).then(function(r) {
				if (r && r.ok === true)
					self.cache[key] = r;
				if (self.wantKey === key)
					self.gotPreview(key, r);
			});
		})() : Promise.resolve();
		first.then(function() { window.setTimeout(function() { self.fromHash(); }, 0); });
		ppmod.library(this.now).then(function(lib) {
			if (lib && Array.isArray(lib.devices)) {
				self.lib = lib;
				self.drawModel();
				self.drawLocals();
				self.drawTop();
			}
		});
		return E('div', {}, [
			E('h2', {}, [ _('ONT Profile') ]),
			E('div', { 'class': 'cbi-map-descr' }, [ _('What the module presents to the OLT besides the label values: the model it answers as and the changes made on this module. Save & Apply applies them.') ]),
			modeNote, this.topBox, this.root ]);
	},

	/* D39: LuCI's own footer — Save writes the options this page changed (uci.set / uci.unset, LuCI's uci.save); Save & Apply then
	 * applies with LuCI's apply, never after a refused save */
	handleSave: function(ev) {
		const self = this, d = this.draftSet();
		if (d.incomplete || d.bad.length) {
			ui.addNotification(null, E('p', {}, [ _('Complete or remove the changes marked "Not complete" or refused, then save again.') ]), 'danger');
			return Promise.resolve(false);
		}
		const snap = this.snapshot(), changed = this.changedOpts();
		changed.forEach(function(opt) {
			const v = snap[opt];
			if (v == null || v === '' || (Array.isArray(v) && !v.length))
				uci.unset('gpon', 'onu', opt);
			else
				uci.set('gpon', 'onu', opt, Array.isArray(v) ? v.slice() : String(v));
			self.staged[opt] = true;
		});
		if (!changed.length)
			return Promise.resolve(true);
		return uci.save().then(function() {
			self.loadFromUci();
			self.renderAll();
			self.refreshPreview(true);
			return true;
		});
	},

	handleSaveApply: function(ev, mode) {
		return this.handleSave(ev).then(function(ok) {
			if (ok !== false)
				ui.changes.apply(mode == '0');
		});
	},

	handleReset: function(ev) {
		this.loadFromUci();
		this.renderAll();
		this.refreshPreview(true);
		return Promise.resolve();
	}
});
