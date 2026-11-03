'use strict';
'require view';
'require dom';
'require poll';
'require ui';
'require rpc';
'require fs';
'require tools.gpon as gpon';
'require tools.gpon_svg as gsvg';
'require tools.pp_qos as ppq';
'require tools.pp_live as live';
'require tools.pp_theme as ppt';

/*
 * GPON › Connection (OURS; TASKS #486 P4, the Connection Assistant; design: port_scoping/isp_compat/DESIGN_COMPAT_ASSISTANT.md
 * §0 and §5; as built: port_scoping/isp_compat/IMPL_P4_LUCI.md).
 *
 * The one page a person who knows nothing about GPON reads top to bottom:
 *   1. the HERO: one sentence of the overall state, what to do next, and the fix button when a fix exists;
 *   2. the JOURNEY: Light · Registered · Management · Services · Traffic, a metro line of five stations
 *      (green / amber / red / grey = not yet / blue = information), the first station that does not work opened;
 *   3. SERVICES (TASKS #672): omcid's Service Map (`luci.gpon services`) — first the one line the router needs ("Router WAN:
 *      VLAN 12"), then the OLT ═ fibre ═ the module ─ cable ─ the router, one coloured lane per service named by its router VLAN
 *      (tools/gpon_svg.js serviceLanes: each side's VLAN, what the module does, delivered or why not), the local VLAN settings
 *      when set (a link to ONU Configuration), and "What the module adjusts" (collapsed): the module's overlay, one line per
 *      placement rule — the OLT never sees it;
 *   4. FINDINGS: one card per problem, with its meaning, "Why we think so", a button saying what it does and its risk;
 *      identity questions open a guided form (where to find each value on the operator's equipment, presets when shipped);
 *   5. PROTECTION: when the OLT tried to install its firmware (#485's guard blocked it), or when the guard is off — its state
 *      and a link to ONU Configuration, where the setting is saved (D39, W816);
 *   6. SPEEDS AND PRIORITIES (collapsed; TASKS #498 phase 5): what the OLT set up for QoS — services → GEM ports (p-bits) →
 *      queues → T-CONTs with its bandwidth limits, from the Service Map — beside what the chip was programmed with (tools/pp_qos.js panel); the
 *      chip's side (`luci.gpon qos_hw_get`, ~0.45 s on the unit) is read only when the box is opened, again at most every 30 s;
 *   7. FOR EXPERTS (collapsed): the OLT's identity, links to the module's own identity in the MIB, the Service Map decoded
 *      (per service its GEM ports, T-CONTs, queues, limits and VLAN rows; the conflicts), every finding's code and facts, the
 *      downloads (OMCI recording as text and pcap, the assistant's report with the Service Map as JSON).
 *   6 and 7 are shown in expert mode only (TASKS #518, gpon.ui.expert; LUCI_SIMPLE_EXPERT_SPEC_2026-10-01.md §2): simple mode
 *      ends with one line saying what expert mode adds, and where its switch is.
 * The assistant's documents come from luci.gpon (the ASSIST block of the rpcd plugin): assist_get = omci-utils-ng's
 * diagnose.uc run in rpcd's process (cached 30 s), assist_apply / assist_undo = its fixes.uc (result codes: omci-utils-ng/
 * src/assist/CODES.md §6), services = omcid's Service Map, trace_* = `omci_trace`. The page TRANSLATES each stage, finding,
 * evidence line and button from its `code` + `facts` (CODES.md §1-§4; the tables in the CONN-PURE block) and shows the
 * assistant's English `text` / `label` only for a code it does not know. No hex, ME number or mask outside "For experts".
 * The Traffic station (TASKS #503): the assistant judges it from omci_ngd's live counters (CODES.md §1 traffic: per service when
 * the chip's GEM map is known, else the port to the router, which also carries this page's own traffic), and those are fresh
 * only while a page polls live_get — so the page subscribes to the port and GEM ids through tools/pp_live.js ({ every: 3000 }:
 * it keeps the sampler's 1 s tier running) and shows the live ↓/↑ rate under the station and per service in its panel. When the
 * assistant answered "not watched yet" / "just started", one fresh diagnosis is asked for after ~9 s of live samples.
 * traffic.unknown is drawn as INFORMATION (blue), not as a failure, and a
 * line whose other four stages are green reads "working". Polls assist_get every 10 s and redraws only when a document
 * changed; what the user opened (a station, a details box) stays open. A fix whose problem went away leaves its finding list
 * and appears under "Changes made by the assistant", with Undo. Without omci-utils-ng's assistant (assist_get: error
 * not_installed) the first two stations come from the basic status.
 */

/* why a call failed: the backend's own reason, else (the call never reached it) the ubus status rpc.js resolved with */
function why(x) {
	if (x && typeof x === 'object' && x.error) return x.error;
	return (typeof x === 'number') ? _('the module refused the request (status %d)').format(x) : _('unknown error');
}

const callAssist = rpc.declare({ object: 'luci.gpon', method: 'assist_get', params: [ 'refresh' ] });
/* TASKS #672: omcid's Service Map (service_map.json) — the services the OLT set up, how the module delivers each */
const callTrace = rpc.declare({ object: 'luci.gpon', method: 'trace_get', params: [ 'format', 'last', 'mask' ] });
const callPcap = rpc.declare({ object: 'luci.gpon', method: 'trace_pcap' });
const callPresets = rpc.declare({ object: 'luci.gpon', method: 'assist_presets' });
const callApply = rpc.declare({ object: 'luci.gpon', method: 'assist_apply', params: [ 'id', 'values', 'confirm' ], nobatch: true });
const callUndo = rpc.declare({ object: 'luci.gpon', method: 'assist_undo', params: [ 'id', 'force' ], nobatch: true });
const callGuard = rpc.declare({ object: 'luci.gpon', method: 'guard_set', params: [ 'enabled' ], nobatch: true });
/* D35/D36 (TASKS #622): what the OLT asked the stick to do that it never does (STATUS_SCHEMA §25) */
const callOltReq = rpc.declare({ object: 'luci.gpon', method: 'olt_requests' });
const callFwForget = rpc.declare({ object: 'luci.gpon', method: 'olt_fw_forget', params: [ 'confirm', 'restart' ], nobatch: true });
const callFwImageDelete = rpc.declare({ object: 'luci.gpon', method: 'olt_fw_image_delete', params: [ 'confirm' ], nobatch: true });

/* ---------------------------------------------------------------- pure helpers (luci_rules_check.py runs them) */
/* CONN-PURE BEGIN */
const STAGE_IDS = [ 'light', 'registered', 'omci', 'service', 'traffic' ];
const STAGE_ICONS = { light: 'light', registered: 'key', omci: 'talk', service: 'sliders', traffic: 'traffic' };
/* the OLT's brand from assist.olt / model.olt: vendor_name (omci-utils-ng's knowledge base names it — E4, W676: no table of
 * makers in this file), else the raw vendor id; null when unknown */
function oltName(olt) {
	const o = olt || {};
	if (o.vendor_name)
		return String(o.vendor_name);
	const id = String(o.vendor_id || '').toUpperCase();
	return id ? id : null;
}

/* -19.8 -> "−19.8 dBm" (a real minus sign); null for no reading */
function dbmText(x) {
	if (x == null || x === '' || isNaN(+x))
		return null;
	const v = +x;
	return (v < 0 ? '−' : '') + Math.abs(v).toFixed(1) + ' dBm';
}

/* received optical power -> a word a person understands (GPON class B+: overload −8 dBm, sensitivity −27/−28 dBm) */
function lightQuality(x) {
	if (x == null || isNaN(+x))
		return null;
	const v = +x;
	if (v > -8) return _('very strong');
	if (v >= -24) return _('good');
	if (v >= -27) return _('weak but usable');
	return _('too weak');
}

/* the dBm figure of otop's power text ("12.34uW -19.09dBm"; "--mW --dBm" = none): the number before "dBm", never the leading
   µW / mW one; a bare number is taken as dBm */
function dbmOf(x) {
	const s = String(x == null ? '' : x), m = s.match(/(-?\d+(?:\.\d+)?)\s*dBm/);
	if (m) return parseFloat(m[1]);
	return /^\s*-?\d+(\.\d+)?\s*$/.test(s) ? parseFloat(s) : null;
}

function num(x) {
	return (x == null || x === '' || isNaN(+x)) ? null : +x;
}

/* kbit/s (the sampler's integer unit, STATUS_SCHEMA §12.1) -> "850 kbit/s" · "12.4 Mbit/s" · "1.20 Gbit/s"; null for none */
function rateText(kbps) {
	const v = num(kbps);
	if (v == null || v < 0)
		return null;
	if (v < 1000) return _('%d kbit/s').format(Math.round(v));
	if (v < 1000000) return _('%s Mbit/s').format((v / 1000).toFixed(v < 10000 ? 1 : 0));
	return _('%s Gbit/s').format((v / 1000000).toFixed(2));
}

/* "↓ 12.4 Mbit/s · ↑ 850 kbit/s" (down = towards your router); null when neither direction is known */
function ratePair(down, up) {
	const d = rateText(down), u = rateText(up);
	if (d == null && u == null)
		return null;
	return _('↓ %s · ↑ %s').format(d || '—', u || '—');
}

/* the sampler's GEM indices (gem.<i>.*_kbps, i < GEM_IDX_N: omci_ngd's live section, W974 F8) of one traffic-finding service row
 * (CODES.md §1 traffic: `gem_indices`, one per followed GEM port) */
const GEM_IDX_N = 16;
function gemIdx(r) {
	return (r && Array.isArray(r.gem_indices) ? r.gem_indices : []).filter(function(i) { return num(i) != null && i >= 0 && i < GEM_IDX_N; });
}

/* the live rates now, from a poller's latest() and the traffic stage's facts (CODES.md §1 traffic): each service the assistant
 * followed, summed over its GEM ports' indices (gem.<i>.rx_kbps = down, tx_kbps = up), and their total; else the port (uni.tx_kbps =
 * down, to the router; uni.rx_kbps = up). latest(id) -> number | null. -> { down, up, source: 'service'|'port', per: {id: {down, up}} } */
function liveRates(facts, latest) {
	const f = facts || {}, per = {};
	const followed = (f.source === 'service' && Array.isArray(f.services)) ? f.services.filter(function(r) { return gemIdx(r).length; }) : [];
	if (followed.length) {
		let down = 0, up = 0, known = false;
		followed.forEach(function(r) {
			let d = null, u = null;
			gemIdx(r).forEach(function(i) {
				const di = num(latest('gem.' + i + '.rx_kbps')), ui = num(latest('gem.' + i + '.tx_kbps'));
				if (di != null) d = (d || 0) + di;
				if (ui != null) u = (u || 0) + ui;
			});
			/* an index the sampler does not read (never counted a frame) reads null: the assistant called it idle */
			const dd = (d == null && r.idle) ? 0 : d, uu = (u == null && r.idle) ? 0 : u;
			per[r.id] = { down: dd, up: uu };
			if (dd != null) { down += dd; known = true; }
			if (uu != null) { up += uu; known = true; }
		});
		return known ? { down: down, up: up, source: 'service', per: per } : { down: null, up: null, source: 'service', per: per };
	}
	return { down: num(latest('uni.tx_kbps')), up: num(latest('uni.rx_kbps')), source: 'port', per: per };
}

/* the live ids the page subscribes to for the traffic stage */
function liveIds(facts) {
	const ids = [ 'uni.rx_kbps', 'uni.tx_kbps' ], f = facts || {};
	(Array.isArray(f.services) ? f.services : []).forEach(function(r) {
		gemIdx(r).forEach(function(i) {
			if (ids.indexOf('gem.' + i + '.rx_kbps') < 0)
				ids.push('gem.' + i + '.rx_kbps', 'gem.' + i + '.tx_kbps');
		});
	});
	return ids;
}

function stageLabel(id) {
	switch (id) {
	case 'light': return _('Light');
	case 'registered': return _('Registered');
	case 'omci': return _('Communicating with the OLT');
	case 'service': return _('Service set up');
	case 'traffic': return _('Traffic');
	}
	return String(id);
}

/* the short caption under a station, from the stage's own facts (codes and facts: omci-utils-ng/src/assist/CODES.md §1);
 * ctx: { olt, services } */
function stageCaption(st, ctx) {
	const s = st || {}, f = s.facts || {}, c = ctx || {}, code = String(s.code || '');
	const state = s.state || 'unknown';
	switch (s.id) {
	case 'light':
		if (code === 'light.none' || f.los === true) return _('no light');
		if (code === 'light.unknown') return _('not checked');
		return dbmText(f.rx_dbm) || (state === 'ok' ? _('light present') : null);
	case 'registered':
		if (state === 'ok') return _('accepted');
		if (code === 'reg.password' || code === 'reg.loid' || code === 'reg.no_id' || code === 'reg.disabled') return _('refused');
		if (code === 'reg.flap' || code === 'reg.lost') return _('keeps dropping');
		if (code === 'reg.reset_loop') return _('keeps restarting');
		if (code === 'reg.o1o2') return _('no answer yet');
		if (code === 'reg.in_progress' || code === 'reg.ranging') return _('registering…');
		break;
	case 'omci':
		if (state === 'ok') return c.olt ? _('%s OLT').format(c.olt) : _('talking');
		if (code === 'omci.silent') return _('silent');
		if (code === 'omci.stalled') return _('stopped');
		if (code === 'omci.in_progress') return _('setting up…');
		/* refused_shown = the refusals the cards below account for (the actionable warnings + omci.other_refused), i.e. every
		   non-harmless refusal — so the chip and the cards reconcile (routine harmless OLT probes are not counted here). Older
		   builds without the fact fall back to facts.errors (the raw total). */
		if (code === 'omci.errors') { const rn = (num(f.refused_shown) != null) ? num(f.refused_shown) : num(f.errors);
			return (rn != null) ? N_(rn, 'one refused', '%d refused').format(rn) : _('refused'); }
		break;
	case 'service':
		if (state === 'ok') return c.services || _('set up');
		if (code === 'svc.none') return _('nothing yet');
		if (code === 'svc.not_delivered') return _('not reaching the router');
		if (code === 'svc.partial') return _('partly delivered');
		if (code === 'svc.settings') return _('check settings');
		if (code === 'svc.unclear') return _('not confirmed yet');
		break;
	case 'traffic':
		if (state === 'ok') return ratePair(f.down_kbps, f.up_kbps) || _('↓↑ flowing');
		if (code === 'traffic.down_only') return _('↓ only');
		if (code === 'traffic.up_only') return _('↑ only');
		if (code === 'traffic.none') return _('none yet');
		if (code === 'traffic.unknown') return (f.reason === 'not-watched' || f.reason === 'few-samples') ? _('counting…') : _('not counted');
		break;
	}
	if (state === 'wait') return _('not yet');
	if (state === 'unknown') return _('not checked');
	return null;
}

/* a stage in words: { text, todo } (todo = what to do, null when nothing); ctx: { olt, services }. Every code of CODES.md §1
 * has its own sentence here; a code the page does not know shows the assistant's English text. */
function stageWords(st, ctx) {
	const s = st || {}, f = s.facts || {}, c = ctx || {}, code = String(s.code || ''), state = s.state || 'unknown';
	const dbm = dbmText(f.rx_dbm), q = lightQuality(f.rx_dbm);
	const W = function(text, todo) { return { text: text, todo: todo || null }; };
	switch (code) {
	case 'light.ok':
		return W(dbm ? _('Light from the OLT reaches the module (%s, %s).').format(dbm, q) : _('Light from the OLT reaches the module.'));
	case 'light.none':
		return W(_('No light reaches the module from the fibre.'),
			_('Check that the fibre is plugged in firmly, clean and not bent.'));
	case 'light.low':
		return W(dbm ? _('The light from the fibre is too weak (%s).').format(dbm) : _('The light from the fibre is too weak.'),
			_('Clean the fibre connector and check for sharp bends. If it stays weak, the fault is further along the fibre.'));
	case 'light.high':
		return W(dbm ? _('The light from the fibre is stronger than the module is made for (%s).').format(dbm)
			: _('The light from the fibre is stronger than the module is made for.'), _('An optical attenuator between the fibre and the module brings it into range.'));
	case 'light.unknown':
	case 'reg.unknown':
	case 'omci.unknown':
		return W(f.no_counters ? _('This cannot be checked: the module\'s message counters are not running.')
			: _('This cannot be checked: one of the module\'s status programs is not running.'), _('Restarting the module usually fixes this.'));
	case 'reg.ok':
		return W(_('The OLT accepted this module.'));
	case 'reg.wait_light':
		return W(_('Registration starts once light reaches the module.'));
	case 'reg.in_progress':
		return W(_('The module is registering with the OLT. This normally takes less than a minute.'));
	case 'reg.o1o2':
		return W(_('The module receives light, but the OLT has not responded yet.'),
			_('Wait a minute. If this persists, check that the fibre is in the correct port.'));
	case 'reg.no_id':
		return W(_('The OLT detects this module but does not recognise its serial number.'),
			_('Set the module\'s serial number to that of the operator\'s ONT (see below).'));
	case 'reg.password':
		return W(_('The OLT refused the password this module sent.'), _('Enter the password supplied by the operator (see below).'));
	case 'reg.loid': {
		/* TASKS #656: the OLT's own LOID verdict (omcid's olt_requests.json logical_id_check) outranks the password inference;
		   facts.loid_status 2 = the LOID unknown, 3 = its password wrong, 4 = another device on the fibre uses it (W992) */
		const ls = num(f.loid_status);
		if (ls === 3)
			return W(_('The OLT refused the LOID password this module sent.'), _('Enter the LOID password supplied by the operator (see below).'));
		if (ls === 4)
			return W(_('The OLT reports that another device on this fibre already uses this LOID.'), _('Disconnect the operator\'s own device. Nothing needs to be entered here.'));
		return W(_('The OLT refused the LOID this module sent.'), _('Enter the LOID supplied by the operator (see below).'));
	}
	case 'reg.disabled':
		/* W722: the o2o3_cycle rule — the OLT knew the stick (gave it an ONU-ID or reached O4) and keeps sending it back (facts.cycles) */
		return W((num(f.cycles) > 0) ? N_(num(f.cycles), 'The OLT accepted this module, then reset its registration.',
				'The OLT accepts this module, then keeps resetting its registration (%d times).').format(num(f.cycles))
			: _('The OLT has switched this module off.'), _('Check the serial number: the OLT accepts only the device it was set up for.'));
	case 'reg.ranging':
		return W(_('The OLT started to register the module but did not finish.'), _('Check the fibre, then restart the module.'));
	case 'reg.flap':
		return W((num(f.o5_leaves_10min) != null) ? N_(num(f.o5_leaves_10min), 'The registration dropped once in 10 minutes.', 'The registration keeps dropping (%d times in 10 minutes).').format(num(f.o5_leaves_10min))
			: _('The registration keeps dropping.'), _('Check the fibre connection, and that no other device with this serial number is connected to the same OLT.'));
	case 'reg.lost':
		return W(_('The module briefly lost the operator\'s signal and is reconnecting.'), _('Check the fibre if this repeats.'));
	case 'reg.reset_loop':   /* W943: reg.flap's condition while omci.reset_loop names the answer the OLT rejects */
		return W(_('The OLT accepts this module, then keeps restarting its set-up.'), _('The finding below names the answer it rejects.'));
	case 'omci.ok':
		return W(c.olt ? _('The OLT (%s) is communicating with the module and has read its settings.').format(c.olt)
			: _('The OLT is communicating with the module and has read its settings.'));
	case 'omci.wait_reg':
		return W(_('The OLT sends the configuration once the module is registered.'));
	case 'omci.in_progress':
		return W(_('The operator is setting up this module. This can take a minute or two.'));
	case 'omci.silent':
		return W(_('The OLT accepted the module but has not started provisioning it.'),
			_('Wait a few minutes. If nothing changes, restart the module.'));
	case 'omci.stalled':
		return W(_('The OLT read the module\'s identity, then stopped.'),
			_('The OLT probably checks the ONT model. Copy the identity of the operator\'s ONT (see below).'));
	case 'omci.errors':
		return W(_('The module could not answer some OLT requests.'), _('See the findings below.'));
	case 'svc.ok':
		/* TASKS #660 (W934): two-way traffic observed on a service outranks a setting the assistant reads as not matching (facts
		   outranked = the code it replaced); the findings stay listed below */
		if (f.outranked)
			return W(c.services ? _('The OLT provisioned: %s. Traffic passes on it both ways.').format(c.services)
				: _('The OLT provisioned an internet service on this module, and traffic passes on it both ways.'));
		return W(c.services ? _('The OLT provisioned: %s.').format(c.services) : _('The OLT provisioned a service on this module.'));
	case 'svc.wait_omci':
		return W(_('The service is set up after the operator has sent its settings.'));
	case 'svc.none':
		return W(_('The operator has not set up any service on this module yet.'),
			_('The line may still be awaiting activation.'));
	case 'svc.not_delivered':
		return W(_('The OLT set up its services, but none of them reaches the router.'), _('See the findings below.'));
	case 'svc.partial':
		return W(_('Some of the services the OLT set up do not reach the router.'), _('See the findings below.'));
	case 'svc.settings':
		return W(_('The service is set up, but the module\'s own settings need attention.'), _('See the findings below.'));
	case 'svc.unclear':
		return W(_('The OLT set up a service, but the module cannot tell yet whether it reaches the router.'));
	case 'svc.unknown':
		return W(_('The module cannot tell which services the OLT provisioned yet.'));
	case 'traffic.ok':
		return W((f.source === 'port') ? _('Traffic flows between the router and the module in both directions. This page\'s own traffic counts too.')
			: _('Traffic flows in both directions.'));
	case 'traffic.wait_service':
		return W(_('Traffic can flow once the service is set up.'));
	case 'traffic.none':
		return W(_('Everything is set up, but no traffic passes yet.'),
			_('Check that the router is set to connect to the internet (PPPoE or DHCP) on this port.'));
	case 'traffic.down_only':
		return W(_('Traffic arrives from the OLT, but nothing goes back.'), _('The router\'s VLAN setting may be wrong. See the findings below.'));
	case 'traffic.up_only':
		return W(_('The router sends traffic, but nothing comes back from the OLT.'), _('Check the router\'s VLAN and login settings.'));
	case 'traffic.unknown':
		if (f.reason === 'not-watched' || f.reason === 'few-samples')
			return W(_('The module counts traffic only while a page watches it. This page does, so the result follows in a few seconds.'));
		return W(_('The module cannot count the traffic. If the router is online, the service is working.'));
	}
	if (state === 'wait')
		return W(_('Not reached yet: the step before this one has to work first.'));
	if (s.text)
		return W(String(s.text));
	return W(state === 'ok' ? _('Working') : state === 'unknown' ? _('This step could not be checked.') : stateWordPlain(state));
}

function stateWordPlain(state) {
	switch (state) {
	case 'ok': return _('Working');
	case 'warn': return _('Needs attention');
	case 'err': return _('Not working');
	}
	return _('Unknown');
}

/* a finding in words: { title, meaning, action, known } from its code + facts (CODES.md §2, §4); for a code the page does
 * not know: the assistant's English text, detail and button label */
function findingWords(fd) {
	const f = fd || {}, x = f.facts || {}, fix = f.fix || {}, code = String(f.code || '');
	const vid = num(x.vid);
	const w = { title: null, meaning: null, action: null, known: true };
	const vids = Array.isArray(x.vids) ? x.vids : [];
	switch (code) {
	case 'id.serial':
		w.title = _('The OLT does not recognise this module\'s serial number');
		w.meaning = _('Operators register the serial number of the ONT they supplied. This module must present that number.');
		w.action = _('Enter the serial number');
		break;
	case 'reg.power_stepping':
		/* TASKS #605 (W872): the O3 stall's second cause — the provider never hears the stick at its launch power. The offer
		   switches gpon.onu.sn_power_cycling on (ONU Configuration's Expert "Discovery Power Stepping"); facts.on: already on */
		w.title = _('The OLT may not receive this module at the requested power');
		w.meaning = (x.on === true) ? _('The module already alternates between full and reduced power. If the OLT still does not respond, check the fibre.')
			: _('If the serial number is correct, the module can alternate between full and reduced power until the OLT responds.');
		w.action = _('Alternate full and reduced power');
		break;
	case 'id.loid':
		/* TASKS #656: by the OLT's verdict — 2 the LOID is unknown, 3 its password is wrong, 4 another ONU uses it */
		if (num(x.status) === 4) {
			w.title = _('Another device on this fibre uses the same LOID');
			w.meaning = _('The OLT already has another device registered with this LOID. Disconnect the operator\'s ONT: the OLT accepts one device per LOID.');
		} else if (num(x.status) === 3) {
			w.title = _('The OLT rejected the LOID password');
			w.meaning = _('The OLT knows the LOID, but the password does not match. Enter the password that belongs to the LOID.');
			w.action = _('Enter the LOID password');
		} else {
			w.title = _('The OLT does not recognise this module\'s LOID');
			w.meaning = _('Operators that check a LOID register the one of the ONT they supplied. Enter that LOID, and its password if the operator uses one.');
			w.action = _('Enter the LOID');
		}
		break;
	case 'id.password':
		w.title = _('The OLT rejected the registration password');
		w.meaning = _('Some operators check a password when the module registers. It must be the one they gave you.');
		w.action = _('Enter the password');
		break;
	case 'id.olt_checks_identity':
		w.title = _('The OLT checks which ONT model is connected');
		w.meaning = _('The OLT read this module\'s model and versions, then stopped. Copying the operator\'s ONT identity typically fixes this.');
		w.action = _('Copy the operator\'s ONT identity');
		break;
	case 'id.not_applied':
		/* E5 (W685, FD13): what the OLT read differs from the settings (ev.identity_sent lists each value) */
		w.title = _('The OLT received a different identity than the configured one');
		w.meaning = _('The module did not send the configured values, so the OLT receives different ones. Restart the module; if this persists, report it.');
		break;
	case 'me.unknown_class': {
		if (x.maker_refuses) {   /* TASKS #664: the operator's own device refuses this poll the same way — information, nothing to do */
			w.title = _('The OLT reads the module\'s restart history');
			w.meaning = _('The OLT asked for the module\'s restart history (item 441). The operator\'s own device does not have it either and answers the same way, so this has no effect.');
			break;
		}
		w.title = _('The OLT requests an entity this module does not implement');
		/* facts.owner 'vendor-specific' = a vendor range whose maker is not known (diagnose.uc class_owner): no maker to name */
		const maker = (x.owner && x.owner !== 'vendor-specific') ? x.owner : null;
		/* W695: a standard class carries its G.988 name (facts.g988_name, null for a vendor class) */
		const what = (typeof x.g988_name === 'string' && x.g988_name && num(x['class']) != null)
			? _('The OLT requested "%s" (standard entity %d).').format(x.g988_name, num(x['class']))
			: maker ? _('The OLT requested entity %d, specific to %s.').format(num(x['class']), maker)
			: _('The OLT requested entity %d.').format(num(x['class']));
		/* TASKS #672 (spec first): the module answers as G.988 says — it does not have it; nothing to switch */
		w.meaning = what + ' ' + _('The module answers as the standard says: it does not have this entity.') + ' ' + (x.harmless
			? _('The service does not depend on this entity.')
			: _('If the service does not work, download the message recording (For experts) and send it with a report.'));
		break;
	}
	case 'omci.reset_loop': {   /* W943: the OLT restarts the set-up right after one answer it rejects */
		w.title = _('The OLT restarts the set-up over one answer');
		const cls = num(x['class']);
		const what = (typeof x.g988_name === 'string' && x.g988_name) ? _('Each time, the OLT restarted right after requesting "%s" (standard entity %d).').format(x.g988_name, cls)
			: (x.owner && x.owner !== 'vendor-specific') ? _('Each time, the OLT restarted right after requesting entity %d, specific to %s.').format(cls, x.owner)
			: _('Each time, the OLT restarted right after requesting entity %d.').format(cls);
		w.meaning = what + ' ' + _('Download the message recording (For experts) and send it with a report, so support for it can be added.');
		break;
	}
	case 'me.unknown_instance':
		w.title = _('The operator expects the Ethernet port under another number');
		w.meaning = _('It looks for the port where this module does not put it. The module can use the number it expects.');
		w.action = (num(x.slot) != null) ? _('Use port number %d').format(num(x.slot)) : _('Use the number the OLT expects');
		break;
	case 'me.uni_type':
		w.title = _('The operator expects a different kind of Ethernet port');
		w.meaning = (x.wants === 'veip') ? _('It set up a home-gateway style port (VEIP), but the module shows a plain Ethernet port.')
			: (x.wants === 'pptp') ? _('It set up a plain Ethernet port, but the module shows a home-gateway style port (VEIP).')
			: _('It set up its service on a port type the module does not show.');
		/* W681 (#526 FD10) */
		w.meaning += ' ' + _('With the fibre in, a wrong type can make the operator drop the module\'s registration.');
		w.action = (x.wants === 'veip') ? _('Switch to the home-gateway port type') : (x.wants === 'pptp') ? _('Switch to the plain Ethernet port type')
			: _('Switch to the port type the OLT expects');
		break;
	case 'id.host_serial':
		/* W771 (#597 FD3/IO5); W922 (#657 D2): a usable serial the router writes becomes gpon.onu.nSerial — only a refused one */
		w.title = _('The router wrote a serial number into the module that the module cannot use');
		w.meaning = _('A serial number the router writes becomes the module\'s setting when it is 4 characters followed by 8 hex digits. This one is not, so the module keeps registering with the serial number in its settings.');
		break;
	case 'omci.other_refused':
		/* the refused requests the warnings above do not cover — so the count under "Talking to your provider" adds up.
		   Each one is detailed in its evidence line (ev.other_refused); no action, it does not affect the service. */
		w.title = _('The OLT also requests data this module does not keep');
		w.meaning = _('These do not affect the internet service. The OLT keeps requesting counters and entities this module does not implement; each request is declined. No action is needed.');
		break;
	case 'svc.not_delivered_one': {   /* TASKS #672: one service of the Service Map that does not reach the router */
		const gems = Array.isArray(x.gems) ? x.gems.filter(function(g) { return num(g) != null; }) : [];
		w.title = _('A service the OLT set up does not reach the router');
		w.meaning = (gems.length ? N_(gems.length, 'It travels on GEM port %s.', 'It travels on GEM ports %s.').format(gems.join(', ')) + ' ' : '') +
			_('The module could not connect it to the router. The Services section shows which one; For experts has the details.');
		break;
	}
	case 'svc.conflict':   /* TASKS #672: a local VLAN setting the compile could not place on the OLT's services */
		w.title = _('A local VLAN setting cannot be applied');
		w.meaning = _('It does not fit the services the OLT set up, so the module could not place it. Check the VLAN settings on the ONU Configuration page.');
		break;
	case 'mgmt.not_delivered':   /* TASKS #672: local.mgmt_delivered false */
		w.title = _('The management VLAN does not reach the module');
		w.meaning = (vid != null || num(x.mgmt_vlan) != null)
			? _('None of the OLT\'s services carries VLAN %d, so the module cannot receive it. Check the management VLAN on the ONU Configuration page.').format(num(x.mgmt_vlan) != null ? num(x.mgmt_vlan) : vid)
			: _('None of the OLT\'s services carries the management VLAN, so the module cannot receive it. Check it on the ONU Configuration page.');
		break;
	case 'mgmt.vlan_local':
		/* W784 (#604): information only — a management VLAN terminates on the stick */
		w.title = _('The management VLAN stays on the module');
		w.meaning = _('You set a management VLAN, so the module handles it here. By default it tries to get an address on that VLAN. For now its traffic stays on the module and does not go to the LAN.');
		break;
	case 'omcid.not_answering':
		/* TASKS #583 (W740): the model build got no answer from omcid; the monitor restarts it by itself */
		w.title = _('omcid does not answer');
		w.meaning = _('It handles the OLT configuration. The module restarts it by itself; check again in a minute. If this stays, restart the module.');
		break;
	case 'fw.push_blocked':
		w.title = _('The operator tried to install its own firmware');
		w.meaning = _('The module blocked it. The firmware and the backup are intact.');
		break;
	case 'fw.guard_off':
		w.title = _('Firmware protection is off');
		w.meaning = _('If the OLT pushes a firmware image, it would replace this one.');
		w.action = _('Turn protection back on');
		break;
	case 'reg.ranging_loop':
		/* #599 FD5 (W774): the OLT keeps starting ranging and falling back; info only, no apply (gpon.ploam.ploam_timeout_1 is Expert-only) */
		w.title = _('The OLT keeps starting this module\'s registration without completing it');
		w.meaning = _('If the serial number is right and the fibre is good, the operator\'s registration may be running out of time. Check the fibre and the distance first. An advanced setting can give each attempt longer, but it rarely helps.');
		break;
	case 'me.ip_hosts':
		/* #599 MT1 (W774): a ZTE OLT provisions ME 134 instances the bridging stick does not have — info only */
		w.title = _('The OLT provisions more internet connections on this module than it offers');
		w.meaning = _('This module passes the operator\'s connections through to the router, which handles them. The extra ones are not needed here.');
		/* W866 (TASKS #633 MT1): the offer — gpon.onu.ip_hosts = facts.offer (ONU Configuration's "IP Hosts") */
		if (fix.label_code === 'fix.set_ip_hosts' && num(x.offer) != null)
			w.action = N_(num(x.offer), 'Offer %d connection', 'Offer %d connections').format(num(x.offer));
		break;
	case 'us.header_clip':
		/* #599 (W773 §4.8): the OLT asked for an upstream burst header longer than 1024 bits; the stick clips it like 7.5.1 */
		w.title = _('The OLT requested a longer upstream burst preamble than this module sends');
		w.meaning = _('The chip sends at most 1024 bits of burst preamble; the OLT requested more. This module truncates it, exactly as the original firmware does. This is an OLT setting, not a module fault.');
		break;
	case 'ploam.alloc_reorder':
		/* #599 (W773 §5): a re-ranging re-sent the same upload channels in a new order; info only, the stick matches 7.5.1 */
		w.title = _('The OLT reordered this module\'s upstream channels after a reconnection');
		w.meaning = _('This module handles the new order the same way the original firmware does. If the upload stops working after a reconnection, report it to the operator.');
		break;
	default:
		w.known = false;
		w.title = f.text ? String(f.text) : _('Something to check');
		w.meaning = f.detail ? String(f.detail) : null;
		w.action = fix.label ? String(fix.label) : _('Make this change');
	}
	return w;
}

/* an evidence line in words (CODES.md §3); an unknown code shows the assistant's English text */
function evidenceWords(e) {
	const x = (e && e.facts) || {}, n = function(k) { return num(x[k]); };
	switch (e && e.code) {
	case 'ev.identity_sent': {
		/* E5 (W685, FD13): one value the OLT read (as sent) next to the setting */
		const label = { vendor_id: _('The maker code'), ont_version: _('The hardware version'), equipment_id: _('The model'),
			sw_version: _('The software version'), sw_version2: _('The second software version') }[x.field];
		return label ? _('%s: the OLT read "%s", and the configured value is "%s".').format(label, String(x.sent != null ? x.sent : ''),
			String(x.setting != null ? x.setting : '')) : null;
	}
	case 'ev.sn_no_id': return _('The module announced its serial number, but the operator never gave it a connection number.');
	case 'ev.password_then_stop': return _('The OLT requested the password, then deregistered the module immediately after the response.');
	case 'ev.loid_verdict': return (n('status') === 4) ? _('The OLT checked the LOID and reported that another device already uses it.')
		: (n('status') === 3) ? _('The OLT checked the LOID and reported that its password is wrong.')
		: _('The OLT checked the LOID and reported that it does not know it.');
	case 'ev.stall': return _('The OLT stopped sending configuration and has been silent for over a minute.');
	case 'ev.identity_reads': return _('Just before it stopped, it read this module\'s make, model and software version.');
	case 'ev.no_recording': return _('No recording of the messages is available, so this is a likely cause, not a certain one.');
	case 'ev.unknown_me': return (n('answers') != null) ? N_(n('answers'), 'The module answered "unknown item" once.', 'The module answered "unknown item" %d times.').format(n('answers')) : _('The module answered "unknown item".');
	case 'ev.other_refused': {
		/* one declined class, by its item number (the raw OMCI name carries jargon) and a plain kind, counted by reads vs
		   set-ups so the overall count reconciles (CODES.md §3) */
		const cls = num(x['class']);
		const nm = (x.kind === 'pm') ? _('A performance-monitoring counter (item %d)').format(cls)
			: x.stick_item ? _('An item this module uses for something else (item %d)').format(cls)   /* W771 FD4 */
			: _('A feature this module does not keep (item %d)').format(cls);
		const r = n('reads') || 0, wr = n('writes') || 0;
		if (r && wr) return _('%s: the module declined %d reads and %d set-up requests.').format(nm, r, wr);
		if (wr) return N_(wr, '%s: the module declined one set-up request.', '%s: the module declined %d set-up requests.').format(nm, wr);
		return N_(r, '%s: the module declined one read.', '%s: the module declined %d reads.').format(nm, r);
	}
	case 'ev.host_serial': return _('The serial number the router wrote is not 4 characters followed by 8 hex digits.');
	case 'ev.unknown_instance': return (n('slot') != null) ? _('The module answered "unknown port" to requests for port number %d.').format(n('slot')) : _('The module answered "unknown port".');
	case 'ev.uni_pointer': return (x.wants === 'veip') ? _('The OLT provisioned its service on a virtual port, as for a router-type ONT.')
		: _('The OLT provisioned its service on a physical Ethernet port.');
	case 'ev.service_traffic': return (ratePair(n('down_kbps'), n('up_kbps')) != null)
		? _('Traffic passes both ways on this service (%s).').format(ratePair(n('down_kbps'), n('up_kbps')))
		: _('Traffic passes both ways on this service.');
	case 'ev.guard_blocked': return guardLine(x);
	case 'ev.remote_control': return remoteControlLine(x);   /* TASKS #600 */
	case 'ev.ranging_loop': return (n('loops') != null && n('secs') != null) ? _('Registration started and stopped %d times in the last %d seconds.').format(n('loops'), n('secs')) : null;   /* #599 FD5 */
	case 'ev.ip_hosts': return (n('answers') != null) ? N_(n('answers'), 'The module answered "unknown" to %d request for another internet connection.', 'The module answered "unknown" to %d requests for another internet connection.').format(n('answers')) : null;   /* #599 MT1 */
	case 'ev.header_clip': return (n('bits') != null) ? _('The OLT requested a %d-bit upstream burst preamble; the limit is 1024.').format(n('bits')) : null;   /* #599 W773 §4.8 */
	case 'ev.alloc_reorder': return (n('count') != null) ? N_(n('count'), 'The operator re-sent %d upload channel in a new order after a reconnection.', 'The operator re-sent %d upload channels in a new order after a reconnection.').format(n('count')) : null;   /* #599 W773 §5 */
	case 'ev.guard_setting': return _('The protection setting is off.');
	case 'ev.omcid_no_answer': return _('omcid gave no answer within 1.5 seconds.');   /* TASKS #583 */
	/* W681 (#526) */
	case 'ev.veip_pointer': return (n('slot') != null) ? _('The module refused VLAN settings for a virtual port in slot %d, which it does not have.').format(n('slot'))
		: null;
	case 'ev.mgmt_local': return _('A management VLAN is set, so the module keeps it and does not pass it to the LAN.');
	}
	return null;
}

/* the risk chip's key (CODES.md §5 fix.risk; else from tier and kind): 0 = safe · 1 = the provider can notice (tested first)
 * · 'ask' = needs your provider's box · 2 = the stick reconnects · 'down' = it changes how the provider's traffic reaches the
 * router (vlan.ds_collision: tier 2, nothing reaches the provider, no reconnect) · 'power' = the provider sees the stick's
 * launch power change (reg.power_stepping, W872: tier 2, no reconnect); null = no fix */
function riskKey(fix) {
	if (!fix || !fix.kind || fix.kind === 'none')
		return null;
	switch (fix.risk) {
	case 'safe': return 0;
	case 'needs_info': return 'ask';
	case 'reconnects': return 2;
	case 'launch_power': return 'power';
	}
	if (fix.kind === 'ask')
		return 'ask';
	const t = num(fix.tier);
	return (t === 0 || t === 1) ? t : 2;
}

/* 'open' | 'applied' — from the finding's `applied` (CODES.md §0) */
function applyState(f) {
	return (f && f.applied) ? 'applied' : 'open';
}

/* findings to show as cards: the firmware ones live in the Protection card; errors first, then warnings, then information;
 * applied ones after the open ones; otherwise in the assistant's order */
function cardFindings(list) {
	const rank = { err: 0, warn: 1, info: 2 };
	return (Array.isArray(list) ? list : []).map(function(f, i) { return { f: f, i: i }; })
		.filter(function(x) { return x.f && x.f.code !== 'fw.push_blocked' && x.f.code !== 'fw.guard_off' && x.f.code !== 'olt.remote_control'; })
		.sort(function(a, b) {
			const ap = applyState(a.f) === 'applied' ? 1 : 0, bp = applyState(b.f) === 'applied' ? 1 : 0;
			if (ap !== bp) return ap - bp;
			const ra = rank[a.f.severity] != null ? rank[a.f.severity] : 1, rb = rank[b.f.severity] != null ? rank[b.f.severity] : 1;
			return (ra - rb) || (a.i - b.i);
		}).map(function(x) { return x.f; });
}

/* can this finding be fixed (or moved from watch mode to real) from the page now? */
function fixable(f) {
	return !!(f && f.fix && f.fix.kind && f.fix.kind !== 'none' && applyState(f) !== 'applied');
}

/* the overall state -> { state, icon, title, text, stage, finding } (finding = the one whose button the hero shows) */
function heroOf(doc, ctx) {
	const d = doc || {};
	const stages = Array.isArray(d.stages) ? d.stages : [];
	const cards = cardFindings(d.findings);
	/* traffic.unknown (no counters) after four green stages is the normal case of a working line, not a problem */
	const bad = stages.filter(function(s) { return s && s.state !== 'ok' && !(s.code === 'traffic.unknown'); });
	/* the worst stage leads (err > warn > wait / unknown), the first of equal ones: a red Services station outranks an amber
	   OMCI one before it */
	const RANK = { err: 3, warn: 2 };
	const first = bad.reduce(function(a, s) { return (!a || (RANK[s.state] || 1) > (RANK[a.state] || 1)) ? s : a; }, null);
	const open = cards.filter(function(f) { return applyState(f) === 'open' && (f.severity === 'err' || f.severity === 'warn'); });
	const pick = function(stageId) {
		const fx = cards.filter(fixable);
		return fx.filter(function(f) { return f.stage === stageId; })[0] || fx.filter(function(f) { return f.severity === 'err'; })[0] || fx[0] || null;
	};
	if (!stages.length)
		return { state: 'unknown', icon: 'question', title: _('The connection could not be checked'), text: _('The assistant returned no result. It runs again in 10 seconds.'), stage: null, finding: null };
	if (!first) {
		if (open.length)
			return { state: 'warn', icon: 'alert', title: _('Fibre link up, with warnings'),
				text: open.length === 1 ? _('One thing below may cause trouble later.') : _('%d things below may cause trouble later.').format(open.length),
				stage: null, finding: pick(null) };
		/* a green Traffic from the port alone also counts this page's own traffic: not proof that the internet works */
		const counted = stages.some(function(s) { return s && s.id === 'traffic' && s.state === 'ok' && !(s.facts && s.facts.source === 'port'); });
		return { state: 'ok', icon: 'check', title: _('Fibre link up'),
			text: counted ? _('All checks from the fibre to the router passed. No action is needed.')
				: _('Everything is set up. If the router is online, nothing needs to be done.'), stage: null, finding: null };
	}
	const w = stageWords(first, ctx);
	const code = String(first.code || '');
	const h = { state: first.state === 'err' ? 'err' : (first.state === 'wait' || first.state === 'unknown') ? 'info' : 'warn',
		icon: STAGE_ICONS[first.id] || 'alert', title: null, text: w.todo || w.text, stage: first.id, finding: pick(first.id) };
	const warn = function(t) { h.title = t; h.state = 'warn'; };
	if (code === 'light.none') h.title = _('No light on the fibre');
	else if (code === 'light.low') h.title = _('The fibre light is too weak');
	else if (code === 'light.high') h.title = _('The fibre light is too strong');
	else if (code === 'reg.o1o2') h.title = _('The operator does not answer');
	else if (code === 'reg.in_progress' || code === 'omci.in_progress' || code === 'reg.lost') { h.title = _('Connecting to the OLT…'); h.state = 'info'; }
	else if (code === 'reg.no_id') h.title = _('The operator does not recognise this module');
	else if (code === 'reg.password') h.title = _('The OLT rejected this module\'s password');
	else if (code === 'reg.loid') h.title = _('The OLT rejected this module\'s LOID');
	else if (code === 'reg.disabled') h.title = _('The OLT disabled this module');
	else if (code === 'reg.ranging') h.title = _('Registration did not finish');
	else if (code === 'reg.flap') h.title = _('The connection keeps dropping');
	else if (code === 'reg.reset_loop') h.title = _('The OLT keeps restarting the set-up');
	else if (code === 'omci.silent' || code === 'omci.stalled' || code === 'svc.none')
		warn(_('Not in service: the OLT has not provisioned internet on this module yet'));
	else if (code === 'omci.errors') warn(_('The module could not answer some OLT requests'));
	else if (code === 'svc.not_delivered') h.title = _('No service reaches the router');
	else if (code === 'svc.partial') warn(_('Some services do not reach the router'));
	else if (code === 'svc.settings') warn(_('One of the module\'s settings needs attention'));
	else if (code === 'svc.unclear') { h.title = _('Service set up — delivery not confirmed yet'); h.state = 'info'; }
	else if (code === 'traffic.none') { h.title = _('Connected — waiting for the router'); h.state = 'info'; }
	else if (code === 'traffic.down_only' || code === 'traffic.up_only') warn(_('Not in service: traffic flows in one direction only'));
	else if (first.state === 'unknown') h.title = _('Some checks could not run');
	else if (first.state === 'wait') h.title = _('Not connected yet');
	else h.title = (first.state === 'err') ? _('%s: not working').format(stageLabel(first.id)) : _('%s: needs attention').format(stageLabel(first.id));
	/* the stage's own finding says it better than "see below" (a fixable one, else any open one of that stage) */
	const own = (h.finding && h.finding.stage === first.id) ? h.finding
		: cards.filter(function(f) { return f.stage === first.id && applyState(f) === 'open' && (f.severity === 'err' || f.severity === 'warn'); })[0];
	if (own && findingWords(own).meaning)
		h.text = findingWords(own).meaning;
	return h;
}

/* the facts a finding's id carries in its suffix (CODES.md §2: `_<vid>`, `_<class>`, `_slot<N>`, `_veip`/`_pptp`), for a
 * fix listed in applied_fixes after its finding is gone */
function factsFromId(code, id) {
	const suf = String(id || '').substr(String(code || '').length);
	let m;
	if ((m = suf.match(/^_slot([0-9]+)$/))) return { slot: +m[1] };
	if ((m = suf.match(/^_(veip|pptp)$/))) return { wants: m[1] };
	if ((m = suf.match(/^_([0-9]+)$/))) return (code === 'vlan.untagged_expected') ? { vid: +m[1] } : { 'class': +m[1] };
	return {};
}

/* "28 minutes ago" from an age in seconds (the assistant computes it on the unit's own clock: CODES.md ev.guard_blocked ago_s) */
function agoWords(ago) {
	const a = num(ago);
	if (a == null || a < 0)
		return null;
	if (a < 90) return _('a moment ago');
	if (a < 5400) return _('%d minutes ago').format(Math.round(a / 60));
	if (a < 172800) return _('%d hours ago').format(Math.round(a / 3600));
	return _('%d days ago').format(Math.round(a / 86400));
}

/* TASKS #600: one remote-control attempt in words — what the OLT tried on which ME, how often, when last (ev.remote_control) */
function remoteControlLine(x) {
	const c = num(x && x.class);
	let what;
	switch (c) {
	case 158: what = _('run commands on this module (ONU remote debug)'); break;
	case 245: what = _('reset this module to factory defaults'); break;
	case 65437: what = _('open a command line on this module'); break;
	default: what = (c != null) ? _('reach a remote-control item (ME %d)').format(c) : _('reach a remote-control item');
	}
	const n = num(x && x.count), ago = agoWords(num(x && x.ago_s));
	const tail = (n != null && n > 1) ? (ago ? _('%d times, last %s').format(n, ago) : _('%d times').format(n)) : ago;
	return tail ? _('Tried to %s — %s.').format(what, tail) : _('Tried to %s.').format(what);
}

/* one kind of blocked firmware change in words, with how often and when last (CODES.md §3 ev.guard_blocked: kind, count, ago_s) */
function guardLine(x) {
	let what;
	switch (x && x.kind) {
	case 'image_write': what = _('Writing new firmware to the backup copy'); break;
	case 'image_valid': what = _('Changing whether the backup copy may start'); break;
	case 'image_version': what = _('Recording a new firmware version for the backup copy'); break;
	case 'image_commit': what = _('Making the new firmware the one that starts'); break;
	case 'calibration': what = _('Replacing the module\'s saved optical calibration'); break;
	case 'other': what = _('Another firmware change'); break;
	default: return _('A firmware change was blocked.');
	}
	const n = num(x.count), ago = agoWords(x.ago_s);
	const tail = (n != null && n > 1) ? (ago ? _('%d times, last %s').format(n, ago) : _('%d times').format(n)) : ago;
	return tail ? _('%s — %s').format(what, tail) : what;
}

/* when something happened, in words. t and now in the same clock (seconds): > 1e9 = a date, else seconds since boot */
function whenText(t, now) {
	const v = num(t), n = num(now);
	if (v == null)
		return null;
	if (v > 1e9) {
		const d = new Date(v * 1000);
		return _('on %s').format(d.toLocaleString());
	}
	if (n == null || n < v)
		return null;
	const ago = n - v;
	if (ago < 90) return _('a moment ago');
	if (ago < 5400) return _('%d minutes ago').format(Math.round(ago / 60));
	if (ago < 172800) return _('%d hours ago').format(Math.round(ago / 3600));
	return _('%d days ago').format(Math.round(ago / 86400));
}

/* a size in bytes as MB with one decimal (the provider's firmware: a few MB) */
function sizeText(b) {
	const v = num(b);
	return (v == null) ? '?' : _('%s MB').format((v / 1048576).toFixed(1));
}

/* why omcid kept no copy of the provider's firmware (olt_requests sw_download.capture / capture_reason, STATUS_SCHEMA §25) */
function notKeptWords(sw) {
	const r = String((sw && sw.capture_reason) || '');
	if (r === 'memory_pressure' || sw.capture === 'dropped')
		return _('the module needed the memory back');
	if (r === 'memory_admission' || r === 'memory_unknown')
		return _('the module had too little free memory');
	return _('it could not be stored');
}

/* one placement rule of omcid's compile (TASKS #672, omcid_place.c) -> what it does, in words. R1 (the OLT's own port) and R5 (not
 * built) never make an overlay entry */
function adjWords(rule) {
	switch (rule) {
	case 'R2': return _('The OLT\'s bridge port is moved to the module\'s router side.');
	case 'R3': return _('A bridge port to the router is added: the OLT set up none.');
	case 'R4': return _('The OLT\'s VLAN rules are moved to the module\'s router side.');
	case 'R6': return _('Each VLAN rule is applied on the GEM ports of its own service only.');
	case 'R7': return _('The local VLAN settings are applied.');
	}
	return _('Another adjustment inside the module.');
}

/* "VLAN 10 at the router + Multicast (usually TV)" from the Services lanes' titles; "%d services" above two */
function servicesText(titles) {
	const t = (titles || []).filter(function(x) { return x; });
	if (!t.length)
		return null;
	if (t.length > 2)
		return _('%d services').format(t.length);
	return t.join(' + ');
}

/* CONN-PURE END */

/* where a person finds each value an identity question asks for, and its validator: the module's own (gpon.vKey; the password is
 * typed as text — fixes.uc writes it in the unit's notation) */
const ASK_FIELDS = {
	nSerial: { label: _('Serial number'), where: _('On the sticker under the operator\'s ONT, next to "GPON SN" or "SN". It looks like HWTC1234ABCD.'),
		placeholder: 'HWTC1234ABCD', validate: gpon.vKey('gpon.onu.nSerial') },
	ploam_password: { label: _('Registration password'), where: _('The operator supplies it with the contract. It is also called PLOAM password, SLID or registration ID.'),
		validate: gpon.vKey('gpon.onu.ploam_password', function() { return { 'gpon.onu.ploam_password_fmt': 'text' }; }), password: true },
	omci_loid: { label: _('LOID (line ID)'), where: _('Some operators give a LOID and its password with the contract.'), validate: gpon.vKey('gpon.onu.omci_loid') },
	omci_lpwd: { label: _('LOID password'), where: _('Given together with the LOID.'), validate: gpon.vKey('gpon.onu.omci_lpwd'), password: true },
	vendor_id: { label: _('Vendor code'), where: _('The first 4 letters of the serial number on the operator\'s ONT, e.g. HWTC for Huawei.'),
		placeholder: 'HWTC', validate: gpon.vKey('gpon.onu.vendor_id') },
	equipment_id: { label: _('Model'), where: _('On the sticker of the operator\'s ONT, e.g. HG8245H.'), placeholder: 'HG8245H', validate: gpon.vKey('gpon.onu.equipment_id') },
	ont_version: { label: _('Hardware version'), where: _('On the web page of the operator\'s ONT, under Device Information.'), validate: gpon.vKey('gpon.onu.ont_version') },
	omcid_version: { label: _('Software version'), where: _('On the web page of the operator\'s ONT, next to "Software version", e.g. V5R019C10S125. If you cannot find it, leave it empty: it is then not changed.'),
		validate: gpon.vKey('gpon.onu.omcid_version') },
};

/* the preset fields that fill each form field */
const PRESET_MAP = { vendor_id: 'vendor_id', equipment_id: 'model', ont_version: 'ont_version', omcid_version: 'sw_version' };
/* the preset fields the identity fix also takes without asking (fix.preset, E1 / harvest AF4): sent with the form's values
 * while every field the chosen preset filled still holds the preset's value (the user picked that box and kept it) */
const PRESET_EXTRA = { omcc_version: 'omcc', uni_type: 'uni_type', omcid_version2: 'sw_version2' };

/* the extra values of preset p the fix accepts (fix.preset) — {} unless each field p filled still holds p's value */
function presetExtras(p, fix, filled) {
	const out = {};
	if (!p || !fix || !Array.isArray(fix.preset))
		return out;
	for (const n in filled)
		if (String(filled[n].input.value || '').trim() !== String(p[PRESET_MAP[n]]))
			return out;
	fix.preset.forEach(function(n) {
		const v = PRESET_EXTRA[n] ? p[PRESET_EXTRA[n]] : null;
		if (v != null && String(v) !== '')
			out[n] = String(v);
	});
	return out;
}

function injectStyle() {
	gpon.injectAssistStyle();
	ppt.css('connection', [
		'.gpc-page { max-width:1100px }',
		/* bootstrap greys every <li> (li { color:var(--text-color-medium) }, 3.95:1): our lists are body text */
		'#view :is(ul, ol):not(.cbi-tabmenu):not(.cbi-dropdown *):not(.dropdown-menu) > li { color:inherit }',
		'.gpc-sec { margin:0 0 1.8em } .gpc-sec > h3 { margin:0 0 .6em; font-size:1.2em; display:flex; align-items:center; gap:.5em }',
		'.gpc-sec > h3 .gpa-icon { opacity:.75 }',
		'.gpc-count { display:inline-block; align-self:center; font-size:.75em; line-height:1.6; font-weight:600; padding:0 .6em; ' +
			'border-radius:1em; background:var(--primary-color-high, #1976d2); color:var(--on-primary-color, #fff) }',
		'.gpc-diagram { width:100%; min-height:160px; border-radius:12px; padding:.8em .6em .4em; box-sizing:border-box; ' +
			'border:1px solid var(--border-color-medium, rgba(127,127,127,.35)); background:var(--background-color-high, transparent) }',
		'.gpc-note { margin:.5em 0 0 }',
		'.gpc-wan { display:flex; align-items:center; gap:.55em; margin:.1em 0 .8em; font-size:1.25em; font-weight:600 }',
		'.gpc-wan .gpa-icon { width:1.2em; height:1.2em; flex:none; opacity:.8 } .gpc-wan-none { font-size:1.05em; font-weight:500 }',
		'.gpc-adj { list-style:none; padding:0; margin:.4em 0 } .gpc-adj > li { margin:.3em 0 }',
		'.gpc-adj-raw { margin:.2em 0 .4em 1.2em; padding:0; list-style:disc; font-family:monospace }',
		'.gpc-kv { width:100%; border-collapse:collapse; margin:.3em 0 1em } .gpc-kv td { padding:.3em .6em .3em 0; vertical-align:top; ' +
			'border-bottom:1px solid var(--border-color-low, rgba(127,127,127,.2)) } .gpc-kv td:first-child { width:34%; font-weight:600; opacity:.85 }',
		'.gpc-mono { font-family:monospace; font-size:12px; overflow-wrap:anywhere }',
		'.gpc-dl { display:flex; flex-wrap:wrap; gap:.6em; margin:.4em 0 1em }',
		/* me.unknown_class alternatives (layoutPanel) */
		'.gpc-layouts { margin:.5em 0 .2em }',
		'.gpc-layout { display:flex; flex-wrap:wrap; align-items:center; gap:.35em .6em; margin:.3em 0 }',
		'.gpc-layout label { cursor:pointer }',
		'.gpc-layout-used { font-weight:600 }',
		'.gpc-layout-used .gpa-icon { width:1.05em; height:1.05em; color:var(--pp-ok-fg, #1a7f37) }',
		'.gpc-live-rate { margin:.3em 0 } .gpc-rates { margin:.2em 0 .5em 1.2em; padding:0 }',
		'.gpc-form .gpc-field { margin:0 0 1em } .gpc-form label { display:block; font-weight:600; margin-bottom:.2em }',
		'.gpc-form input[type=text], .gpc-form input[type=password], .gpc-form select { width:100%; max-width:26em; box-sizing:border-box }',
		'.gpc-form .gpc-where { font-size:90%; color:var(--pp-muted-fg, #666); margin:.25em 0 0; display:flex; gap:.35em; align-items:flex-start }',
		'.gpc-form .gpc-opt { font-weight:400; color:var(--pp-muted-fg, #666) }',
		'.gpc-blocked { margin:.3em 0 .2em 1.2em; padding:0 } .gpc-blocked li { margin:.15em 0 }',
		'.gpc-form .gpc-where .gpa-icon { width:1.05em; height:1.05em; margin-top:.15em; flex:none }',
		'.gpc-form .gpc-err { color:var(--pp-err-fg, #c62828); font-size:90%; margin:.25em 0 0 }',
		'.gpc-modal-actions { display:flex; flex-wrap:wrap; gap:.5em; justify-content:flex-end; margin-top:1em }',
		'.gpc-updated { font-size:85%; color:var(--pp-muted-fg, #666); margin:-.8em 0 1.2em; display:flex; align-items:center; gap:.4em; flex-wrap:wrap }',
		'.gpc-guard { margin:.6em 0 } .gpc-guard p { margin:.3em 0 }',
		'.gpc-fwbtns { margin:.6em 0 .3em; display:flex; flex-wrap:wrap; gap:.4em; align-items:center }',
		/* E6: the provider section, the picker and the plan lines */
		'.gpc-prov-box { padding:.8em 1em; border:1px solid var(--border-color-low, rgba(127,127,127,.25)); border-radius:10px }',
		'.gpc-prov-name { margin:0 0 .3em }',
		'.gpc-prov-filters { display:grid; grid-template-columns:auto 1fr; gap:.4em .7em; align-items:center; margin:.6em 0 }',
		'.gpc-prov-list { display:flex; flex-direction:column; gap:.3em; max-height:22em; overflow-y:auto; margin:.4em 0 }',
		'.gpc-prov-title { font-weight:600 }',
		/* E5: what the stick does about a finding by itself */
		'.gpc-auto { display:flex; gap:.4em; align-items:flex-start; margin:.4em 0 .2em; font-size:90%; color:var(--pp-muted-fg, #666) }',
		'.gpc-auto .gpa-icon { width:1.05em; height:1.05em; margin-top:.15em; flex:none }',
		'.gpc-earlier { list-style:none; padding:0; margin:.3em 0 } .gpc-earlier li { display:flex; flex-wrap:wrap; align-items:center; gap:.5em; ' +
			'padding:.35em 0; border-bottom:1px solid var(--border-color-low, rgba(127,127,127,.2)) }',
		/* K40: the shared-VLAN picture and the split option boxes (vlan.ds_collision) */
		'.gpc-merge { display:flex; flex-wrap:wrap; align-items:center; gap:.5em 1em; margin:.7em 0 .5em; padding:.6em .8em; border-radius:10px; ' +
			'background:color-mix(in srgb, var(--warn-color-high, #ef6c00) 7%, transparent) }',
		'.gpc-merge-pills { display:flex; flex-wrap:wrap; gap:.35em }',
		'.gpc-merge-arrow { font-size:1.4em; color:var(--pp-muted-fg, #666); line-height:1 }',
		'.gpc-pill { display:inline-flex; align-items:center; gap:.3em; padding:.15em .65em; border-radius:1em; font-size:.92em; white-space:nowrap; ' +
			'border:1px solid var(--border-color-medium, rgba(127,127,127,.35)) }',
		'.gpc-pill .gpa-icon { opacity:.8 }',
		'.gpc-pill-vlan { font-weight:600; background:color-mix(in srgb, var(--success-color-high, #2e7d32) 14%, transparent); ' +
			'border-color:color-mix(in srgb, var(--success-color-high, #2e7d32) 45%, transparent) }',
		'.gpc-pill-path { background:color-mix(in srgb, var(--primary-color-high, #1976d2) 12%, transparent); ' +
			'border-color:color-mix(in srgb, var(--primary-color-high, #1976d2) 40%, transparent) }',
		'.gpc-pill-prov { font-weight:600; background:color-mix(in srgb, var(--warn-color-high, #ef6c00) 16%, transparent); ' +
			'border-color:color-mix(in srgb, var(--warn-color-high, #ef6c00) 45%, transparent) }',
		'.gpc-split { display:grid; grid-template-columns:repeat(auto-fit, minmax(15em, 1fr)); gap:.7em; margin:.6em 0 }',
		'.gpc-opt-box { display:flex; flex-direction:column; gap:.55em; padding:.7em .8em; border-radius:10px; ' +
			'border:1px solid var(--border-color-medium, rgba(127,127,127,.35)); background:var(--background-color-high, transparent) }',
		'.gpc-opt-box.gpc-now { border-color:var(--success-color-high, #2e7d32); box-shadow:inset 4px 0 0 var(--success-color-high, #2e7d32) }',
		'.gpc-opt-head { display:flex; align-items:center; gap:.5em; flex-wrap:wrap }',
		'.gpc-badge-now { font-size:.75em; font-weight:600; padding:.05em .6em; border-radius:1em; ' +
			/* the text-safe green as the FILL and the page background as the ink: >= 5:1 by construction, on light and dark */
			'background:var(--pp-ok-fg, #2e7d32); color:var(--pp-bg, #fff) }',
		'.gpc-pairs { display:grid; grid-template-columns:auto auto 1fr; align-items:center; gap:.35em .5em }',
		'.gpc-pairs-head { font-size:.78em; color:var(--pp-muted-fg, #666) }',
		'.gpc-arrow { color:var(--pp-muted-fg, #666); text-align:center }',
		'.gpc-gem { font-size:.78em; color:var(--pp-muted-fg, #666); margin-left:.15em }',
		'.gpc-opt-box .btn { align-self:flex-start }'
	]);
}

function P(t, cls) { return E('p', cls ? { 'class': cls } : {}, [ t ]); }

function btn(cls, iconName, label, fn) {
	return E('button', { 'class': 'btn gpa-btn ' + cls, 'click': fn }, [ iconName ? gpon.icon(iconName, 18) : '', label ]);
}

function modalActions(kids) {
	return E('div', { 'class': 'gpc-modal-actions' }, kids);
}

function b64bytes(b64) {
	const bin = atob(b64 || '');
	const out = new Uint8Array(bin.length);
	for (let i = 0; i < bin.length; i++)
		out[i] = bin.charCodeAt(i);
	return out;
}

return view.extend({
	load: function() {
		return Promise.all([ L.resolveDefault(callAssist(false), { error: 'failed' }), L.resolveDefault(gpon.callServices(), { error: 'failed' }),
			gpon.loadMode(), L.resolveDefault(callOltReq(), null), gpon.loadKeyForms() ]);
	},

	/* ---------------------------------------------------------------- state */
	ok: function() { return this.doc && !this.doc.error && Array.isArray(this.doc.stages); },

	ctx: function() {
		const d = this.doc || {};
		let services = null;
		if (this.map && !this.map.error && Array.isArray(this.map.services))
			services = servicesText(gsvg.serviceLanes(this.map).lanes.map(function(l) { return l.title; }));
		return { olt: oltName(d.olt), services: services };
	},

	stages: function() {
		if (this.ok()) {
			const byId = {};
			this.doc.stages.forEach(function(s) { if (s && s.id) byId[s.id] = s; });
			/* traffic.unknown = nothing publishes GEM counters yet (IMPL_P3_ASSIST §9): information, not a failure — blue, "not counted" */
			return STAGE_IDS.map(function(id) {
				const s = byId[id] || { id: id, state: 'unknown' };
				return (s.code === 'traffic.unknown') ? Object.assign({}, s, { state: 'info' }) : s;
			});
		}
		/* no assistant: Light and Registered from the basic status (luci.gpon status, included by assist_get) */
		const b = (this.doc && this.doc.basic) || {};
		const rx = dbmOf(b.rx_power);
		const light = (b.signal === 'false') ? { id: 'light', state: 'err', code: 'light.none' }
			: (b.signal === 'true') ? { id: 'light', state: (rx != null && rx < -27) ? 'warn' : 'ok', code: (rx != null && rx < -27) ? 'light.low' : null,
				facts: { rx_dbm: rx } }
			: { id: 'light', state: 'unknown' };
		const ps = num(b.ploam_state);
		const reg = (ps === 5) ? { id: 'registered', state: 'ok' }
			: (ps === 6 || ps === 7) ? { id: 'registered', state: 'err', text: gpon.ponState(ps) }
			: (ps != null && ps >= 1) ? { id: 'registered', state: 'warn', code: (ps <= 2) ? 'reg.o1o2' : null, text: gpon.ponState(ps) }
			: { id: 'registered', state: 'unknown' };
		return [ light, reg ].concat(STAGE_IDS.slice(2).map(function(id) { return { id: id, state: 'unknown', text: _('This check needs the connection assistant.') }; }));
	},

	/* ---------------------------------------------------------------- hero */
	renderHero: function() {
		if (!this.ok()) {
			const ni = this.doc && this.doc.error === 'not_installed';
			return gpon.hero({ state: 'info', icon: 'info',
				title: ni ? _('The connection assistant is not installed') : _('The connection assistant did not answer'),
				text: ni ? _('This firmware lacks it, so only the first checks are shown below.') : _('It runs again in 10 seconds. The first checks are shown below.') });
		}
		const h = heroOf(this.doc, this.ctx());
		const acts = [];
		if (h.finding) {
			acts.push(this.fixButton(h.finding, 'cbi-button-action important'));
			acts.push(btn('cbi-button-neutral', null, _('Details'), L.bind(this.showCard, this, h.finding.id)));
		}
		return gpon.hero({ state: h.state, icon: h.icon, title: h.title, text: h.text, actions: acts });
	},

	/* the button of a finding's fix: what it does, a person icon when it asks for values */
	fixButton: function(f, cls) {
		return btn(cls, f.fix.kind === 'ask' ? 'person' : 'wrench', findingWords(f).action, ui.createHandlerFn(this, 'applyFinding', f));
	},

	/* the ONU-ID the provider assigned (the assistant's registration stage facts), for the QoS panel: a chip-only T-CONT with
	   Alloc-ID = ONU-ID is the OMCI channel's default one, not a difference (#531) */
	onuId: function() {
		const st = (this.doc && Array.isArray(this.doc.stages)) ? this.doc.stages : [];
		for (let i = 0; i < st.length; i++) {
			const v = st[i] && st[i].facts ? st[i].facts.onu_id : null;
			if (typeof v === 'number' && v >= 0 && v < 255)
				return v;
		}
		return null;
	},

	/* "Details" / "Show what we found": the card answers visibly even when it is already on screen (#531) */
	showCard: function(id) {
		gpon.revealCard(document.getElementById('gpa-f-' + String(id).replace(/[^A-Za-z0-9_-]/g, '_')));
	},

	/* ---------------------------------------------------------------- journey */
	renderJourney: function() {
		const ctx = this.ctx(), self = this;
		const stages = this.stages();
		const firstBad = stages.filter(function(s) { return s.state !== 'ok'; })[0];
		const sel = this.sel || (firstBad ? firstBad.id : 'traffic');
		const stations = stages.map(function(s) {
			return {
				id: s.id, label: stageLabel(s.id), state: s.state || 'unknown', icon: STAGE_ICONS[s.id], caption: stageCaption(s, ctx),
				panel: function() { return self.stationPanel(s, ctx); }
			};
		});
		const st = gpon.stepper(stations, { selected: sel, label: _('Connection, step by step'),
			onSelect: function(id) { self.sel = id; } });
		return st.node;
	},

	stationPanel: function(s, ctx) {
		const w = stageWords(s, ctx);
		const kids = [ E('h4', {}, [ gpon.icon(STAGE_ICONS[s.id], 20), stageLabel(s.id) + ' — ' + gpon.stateWord(s.state || 'unknown') ]) ];
		if (w.text) kids.push(P(w.text));
		/* the hero already says what to do for the station it is about */
		const hh = this.ok() ? heroOf(this.doc, ctx) : {};
		if (w.todo && !(s.id === hh.stage && hh.text === w.todo)) kids.push(E('p', {}, [ E('strong', {}, [ _('What to do:') ]), ' ', w.todo ]));
		if (s.id === 'traffic')
			kids.push.apply(kids, this.trafficRows(s));
		/* #545: the reading on the ITU window, with the levels this unit and your router act on */
		if (s.id === 'light')
			kids.push(gpon.lightBar({ dbm: s.code === 'light.none' ? null : (s.facts || {}).rx_dbm }));
		const fs = cardFindings(this.doc && this.doc.findings).filter(function(f) { return f.stage === s.id; });
		if (fs.length) {
			const f = fs[0];
			kids.push(E('div', { 'class': 'gpa-card-actions' }, [
				fixable(f) ? this.fixButton(f, 'cbi-button-action') : '',
				btn('cbi-button-neutral', null, _('Show what we found'), L.bind(this.showCard, this, f.id))
			]));
		}
		return kids;
	},

	/* ---------------------------------------------------------------- the live traffic (TASKS #503) */
	trafficStage: function() {
		return this.ok() ? (this.doc.stages.filter(function(s) { return s && s.id === 'traffic'; })[0] || null) : null;
	},

	/* the Traffic panel's rates: "Right now" (live, updated in place by liveUpdate) and, when the assistant followed the
	 * services, one row per service (the lane's name from the picture) */
	trafficRows: function(s) {
		const f = s.facts || {}, rows = [];
		if (f.source !== 'service' && f.source !== 'port' && f.reason !== 'not-watched' && f.reason !== 'few-samples')
			return rows;
		rows.push(E('p', { 'class': 'gpc-live-rate' }, [ E('strong', {}, [ _('Right now:') ]), ' ',
			E('span', { 'data-gpc-rate': 'total' }, [ ratePair(f.down_kbps, f.up_kbps) || '—' ]),
			(f.source === 'port') ? E('span', { 'class': 'gpa-small gpa-muted' }, [ ' ', _('(the port to the router, this page included)') ]) : '' ]));
		if (f.source === 'service' && Array.isArray(f.services) && f.services.length) {
			/* every service by the name the Services lanes give it (the Service Map's ids) */
			const titles = (this.map && !this.map.error) ? gsvg.serviceLanes(this.map).titles : {};
			rows.push(E('ul', { 'class': 'gpc-rates' }, f.services.map(function(r) {
				return E('li', {}, [ E('span', {}, [ (titles[r.id] || String(r.id)) + ': ' ]),
					E('span', { 'data-gpc-rate': String(r.id) }, [ (r.down_kbps == null && r.up_kbps == null) ? _('not counted') : ratePair(r.down_kbps, r.up_kbps) ]) ]);
			})));
		}
		return rows;
	},

	/* subscribe the page to the live ids the traffic stage needs (again when that set changes); { every: 3000 } keeps the
	 * sampler's 1 s tier running (its heartbeat lapses after 10 s) at one live_get per 3 s */
	liveSubscribe: function() {
		const ids = liveIds((this.trafficStage() || {}).facts);
		const key = ids.join(',');
		if (key === this.liveKey)
			return;
		if (this.liveOff)
			this.liveOff();
		this.liveKey = key;
		this.liveOff = this.P.subscribe(ids, L.bind(function(P, ev) {
			if (ev && ev.type === 'data')
				this.liveUpdate(true);
		}, this), { every: 3000 });
	},

	/* the station's subtitle and the panel's rates from the newest live sample; ask the assistant again once when it said
	 * "not watched yet" and ~9 s of live samples have arrived since */
	liveUpdate: function(fresh) {
		const P = this.P, st = this.trafficStage();
		if (!P || !this.root)
			return;
		const lat = function(id) { const x = P.latest(id); return (x && x.tier === 'fast') ? x.v : null; };
		const r = liveRates(st && st.facts, lat);
		const now = ratePair(r.down, r.up);
		const i = STAGE_IDS.indexOf('traffic');
		const btn = this.root.querySelectorAll('.gpa-st')[i];
		const cap = btn ? btn.querySelector('.gpa-st-cap') : null;
		const waiting = st && st.code === 'traffic.unknown' && st.facts && (st.facts.reason === 'not-watched' || st.facts.reason === 'few-samples');
		/* the live rate replaces the subtitle where it agrees with the verdict: moving traffic, or the assistant still waiting
		 * for samples — never under "none yet" (a verdict up to 30 s old) or a stage that cannot count */
		if (cap && now != null && st && (st.state === 'ok' || st.state === 'warn' || waiting))
			cap.textContent = now;
		const tot = this.root.querySelector('[data-gpc-rate="total"]');
		if (tot && now != null)
			tot.textContent = now;
		Object.keys(r.per).forEach(L.bind(function(id) {
			const e = this.root.querySelector('[data-gpc-rate="' + String(id).replace(/["\\]/g, '') + '"]');
			const t = ratePair(r.per[id].down, r.per[id].up);
			if (e && t)
				e.textContent = t;
		}, this));
		if (fresh && now != null && waiting && !this.liveKicked) {
			this.liveTicks = (this.liveTicks || 0) + 1;
			if (this.liveTicks >= 3) {
				this.liveKicked = true;
				this.refresh(true);
			}
		}
	},

	/* ---------------------------------------------------------------- your connection */
	/* ---------------------------------------------------------------- SERVICES (TASKS #672): omcid's Service Map — what the OLT set
	 * up, the VLAN the router uses for each service, what the module does in between, and what it adjusts inside itself */
	renderServices: function() {
		const m = this.map, self = this;
		const sec = E('div', { 'class': 'gpc-sec' }, [ E('h3', {}, [ gpon.icon('globe', 22), _('Services', 'operator services') ]) ]);
		/* not_available: omcid has compiled no Service Map yet — no OLT has provisioned anything (the empty map's sentence below) */
		if (!m || (m.error && m.error !== 'not_available')) {
			sec.appendChild(P(!m ? _('Reading the services…') : _('The services could not be read.'), 'gpa-muted'));
			return sec;
		}
		const svcs = (!m.error && Array.isArray(m.services)) ? m.services : [];
		if (!svcs.length) {
			sec.appendChild(P(_('The OLT has not set up a service yet.'), 'gpa-muted'));
			return sec;
		}
		/* THE ACTION: the router-side VLAN of every unicast service the module delivers */
		const wan = [];
		svcs.forEach(function(sv) {
			if (!sv || sv.mc || sv.role === 'multicast' || sv.role === 'broadcast' || sv.delivered !== 'yes')
				return;
			(Array.isArray(sv.us) ? sv.us : []).forEach(function(r) {
				const k = gsvg.vidKey(r ? r.router_vid : null);
				if (k != null && wan.indexOf(k) < 0)
					wan.push(k);
			});
		});
		/* untagged first, then the VLANs in order ('p' = priority-tagged, 'any' = the module passes or sets every VLAN) */
		wan.sort(function(a, b) { const r = function(x) { return (x === 'u') ? -2 : (x === 'p') ? -1 : (x === 'any') ? 1e5 : +x; }; return r(a) - r(b); });
		const wanText = wan.length ? _('Router WAN: %s').format(gsvg.vlanText(wan)) : null;
		sec.appendChild(E('div', { 'class': 'gpc-wan' + (wanText ? '' : ' gpc-wan-none'),
			'title': wanText ? _('What the router\'s WAN interface uses for the services the module delivers. The module handles the operator\'s side.')
				: _('No unicast service reaches the router both ways yet. The findings below name what is missing.') }, [
			gpon.icon(wanText ? 'router' : 'info', 20), E('span', {}, [ wanText || _('No service reaches the router yet.') ]) ]));
		/* the lanes */
		const by = {};
		this.stages().forEach(function(st) { by[st.id] = st.state; });
		const olt = this.ctx().olt;
		const spec = gsvg.serviceLanes(m, {
			olt: { title: olt || _('The operator'), subtitle: olt ? _('the operator') : _('operator equipment'),
				status: by.registered === 'ok' ? 'ok' : (by.registered === 'err' ? 'err' : null) },
			fibre: { label: _('fibre'), style: 'fibre', status: by.light === 'err' ? 'err' : (by.light === 'warn' ? 'warn' : null) }
		});
		const box = E('div', { 'class': 'gpc-diagram' });
		sec.appendChild(box);
		this.mounts.push([ box, spec ]);
		sec.appendChild(P(_('One coloured line per service: the operator\'s VLAN on the left, the router\'s on the right, what the module does in between. Point at a line for its GEM ports and state.'), 'gpa-muted gpa-small gpc-note'));
		/* the local VLAN settings (ONU Configuration), only when set */
		const lo = m.local || {}, local = [];
		const vidOf = function(v) { return (v === 'untagged') ? _('untagged') : String(v); };
		if (lo.untag && lo.untag.olt_vid != null)
			local.push(_('PVID %s').format(vidOf(lo.untag.olt_vid)));
		if (Array.isArray(lo.tvlan) && lo.tvlan.length)
			local.push(_('VLAN translation %s').format(lo.tvlan.map(function(t) { return vidOf(t.router_vid) + '→' + vidOf(t.olt_vid); }).join(', ')));
		if (lo.mgmt_vid != null)
			local.push((lo.mgmt_delivered === false) ? _('management VLAN %d (not reaching the module)').format(lo.mgmt_vid) : _('management VLAN %d').format(lo.mgmt_vid));
		/* the route to the VLAN settings is always there: the local line when one is set, else one hint */
		if (local.length)
			sec.appendChild(E('p', { 'class': 'gpa-small gpc-local', 'title': _('Settings on this module that change VLANs between the router and the operator. They apply at once on Save & Apply.') }, [
				_('Local VLAN settings: %s.').format(local.join(' · ')), ' ',
				E('a', { 'href': L.url('admin/gpon/config_onu') }, [ _('Change ›') ]) ]));
		else
			sec.appendChild(E('p', { 'class': 'gpa-small gpa-muted gpc-vlan-hint', 'title': _('PVID and VLAN translation change the VLANs between the router and the module; the OLT keeps its own. They apply at once on Save & Apply.') }, [
				_('The router can use other VLANs than the OLT\'s:'), ' ',
				E('a', { 'href': L.url('admin/gpon/config_onu') }, [ _('VLAN settings ›') ]) ]));
		/* what the module adjusts inside itself (the overlay): one line per rule, the entries themselves in expert mode */
		const ov = Array.isArray(m.overlay) ? m.overlay : [];
		if (ov.length) {
			const byRule = {}, order = [];
			ov.forEach(function(x) {
				const r = (x && x.rule) || '?';
				if (!byRule[r]) { byRule[r] = []; order.push(r); }
				byRule[r].push(x);
			});
			const items = order.map(function(r) {
				/* expert mode: each entry as the OMCI item it touches (the notes are omcid's, for reports) */
				const raw = self.expert ? E('ul', { 'class': 'gpc-adj-raw gpa-small gpa-muted' }, byRule[r].map(function(x) {
					return E('li', {}, [ (x.op === 'local') ? _('ME %d 0x%04x · added by the module').format(x['class'], x.inst)
						: (x.op === 'row') ? _('ME %d 0x%04x · one table row').format(x['class'], x.inst)
						: _('ME %d 0x%04x · attribute %d').format(x['class'], x.inst, x.attr) ]); })) : '';
				return E('li', { 'title': _('Inside the module only: the OLT does not see this change.') }, [
					E('span', {}, [ adjWords(r) ]), ' ', E('span', { 'class': 'gpa-muted gpa-small' }, [ '×' + byRule[r].length ]), raw ]);
			});
			sec.appendChild(gpon.details([ gpon.icon('sliders', 18), _('What the module adjusts (%d)').format(ov.length) ], [
				P(_('The OLT still sees exactly what it set up. These adjustments stay inside the module, so that each service reaches the router.'), 'gpa-small gpa-muted'),
				E('ul', { 'class': 'gpc-adj' }, items) ], { open: !!this.open.adj, key: 'adj', onToggle: function(k, o) { self.open[k] = o; } }));
		}
		return sec;
	},

	/* ---------------------------------------------------------------- findings */
	renderFindings: function() {
		if (!this.ok())
			return '';
		const list = cardFindings(this.doc.findings);
		const sec = E('div', { 'class': 'gpc-sec' }, [ E('h3', {}, [ gpon.icon('alert', 22), _('What we found'),
			list.length ? E('span', { 'class': 'gpc-count' }, [ String(list.length) ]) : '' ]) ]);
		if (!list.length) {
			const allOk = heroOf(this.doc, this.ctx()).state === 'ok';
			sec.appendChild(allOk
				? gpon.notice('ok', [ P(_('Nothing to fix. The page checks again every 10 seconds.')) ], { title: _('No problems found') })
				: gpon.notice('info', [ P(_('The later steps are checked once the step above works. The page checks again every 10 seconds.')) ],
					{ title: _('Nothing more to fix here yet') }));
			return sec;
		}
		sec.appendChild(E('div', { 'class': 'gpa-cards' }, list.map(L.bind(this.card, this))));
		return sec;
	},

	/* fixes applied whose finding is gone (the problem went away): shown, with Undo, right under the findings
	   (CODES.md §0 applied_fixes) — a fix that worked must stay undoable where the user just pressed it */
	renderEarlier: function() {
		if (!this.ok() || !Array.isArray(this.doc.applied_fixes))
			return '';
		const shown = {}, now = this.doc.time_s, self = this;
		(this.doc.findings || []).forEach(function(f) { if (f) shown[f.id] = true; });
		const list = this.doc.applied_fixes.filter(function(a) { return a && a.id && !shown[a.id]; });
		if (!list.length)
			return '';
		const epoch = Math.floor(Date.now() / 1000);
		return E('div', { 'class': 'gpc-sec' }, [
			E('h3', {}, [ gpon.icon('check', 22), _('Changes made by the assistant') ]),
			P(_('The problem each change fixed is gone. Undo one if something stopped working since.'), 'gpa-small gpa-muted'),
			E('ul', { 'class': 'gpc-earlier' }, list.map(function(a) {
				const fx = factsFromId(a.code, a.id);
				const w = findingWords({ code: a.code, facts: fx, fix: {} });
				const when = whenText(a.time_s, (+a.time_s > 1e9) ? epoch : now);
				return E('li', {}, [
					E('span', { 'class': 'gpa-done' }, [ gpon.icon('check', 18) ]),
					E('span', { 'style': 'flex:1 1 12em' }, [ w.known ? (w.action || w.title) : a.id,
						/* #559: the Undo says WHAT the change answered — the OMCI item (ME class) when the id carries it */
						(typeof fx['class'] === 'number') ? E('span', { 'class': 'gpa-small gpa-muted' }, [ ' · ', _('item %d').format(fx['class']) ]) : '',
						when ? E('span', { 'class': 'gpa-small gpa-muted' }, [ ' · ', when ]) : '' ]),
					btn('cbi-button-neutral', 'undo', _('Undo'), ui.createHandlerFn(self, 'undoFinding', { id: a.id, code: a.code, facts: fx }))
				]);
			}))
		]);
	},

	card: function(f) {
		const w = findingWords(f);
		const fix = f.fix || null, rk = riskKey(fix);
		const why = (Array.isArray(f.evidence) ? f.evidence : []).map(function(e) {
			return evidenceWords(e) || ((e && e.text) ? String(e.text) : null); }).filter(function(x) { return x; });
		const status = applyState(f);
		const action = fixable(f) ? { label: w.action, icon: (fix.kind === 'ask') ? 'person' : 'wrench', run: ui.createHandlerFn(this, 'applyFinding', f) } : null;
		const undo = (status === 'applied') ? { label: _('Undo'), run: ui.createHandlerFn(this, 'undoFinding', f) } : null;
		return gpon.findingCard({
			id: f.id, severity: f.severity, title: w.title, meaning: w.meaning, why: why,
			risk: (rk != null && status !== 'applied') ? this.riskChip(fix) : null,
			status: status, statusText: (status === 'applied') ? _('Applied') : null, action: action, undo: undo, extra: null
		});
	},

	riskChip: function(fix) {
		const rk = riskKey(fix);
		if (rk == null)
			return '';
		if (rk === 'power')
			return E('span', { 'class': 'gpa-risk gpa-s-warn' }, [ gpon.icon('light', 16), _('Launch power change visible to the OLT') ]);
		return gpon.riskBadge(rk === 'ask' ? 2 : rk, rk === 'ask' ? 'ask' : fix.kind);
	},

	/* ---------------------------------------------------------------- fixes */
	applyFinding: function(f) {
		if (!f || !f.fix)
			return;
		if (f.fix.kind === 'ask')
			return this.askForm(f);
		if (f.code === 'fw.guard_off')
			return this.setGuard();
		const w = findingWords(f), rk = riskKey(f.fix), self = this;
		const body = [ P(w.meaning || '') ];
		const effect = f.fix.effect;
		if (rk === 2 || effect === 'reregister')
			body.push(P(_('The module re-registers with the OLT: the internet stops for up to a minute. This can be undone.')));
		else if (rk === 'power')
			body.push(P(_('The OLT sees the module\'s launch power change while the module has no ONU-ID. Nothing else changes. This can be undone.')));
		else if (effect === 'reboot')
			body.push(P(_('The change takes effect after the next restart of the module. It can be undone.')));
		else
			body.push(P(_('This changes a setting on this module only. It can be undone at any time.')));
		body.push(E('div', {}, [ this.riskChip(f.fix) ]));
		return new Promise(function(resolve) {
			ui.showModal(w.action, body.concat([ modalActions([
				btn('cbi-button-neutral', null, _('Cancel'), function() { ui.hideModal(); resolve(); }),
				btn('cbi-button-action important', 'wrench', w.action, function() { ui.hideModal(); resolve(self.runApply(f, null, false)); })
			]) ]));
		});
	},

	runApply: function(f, values, confirm, retried) {
		const self = this, w = findingWords(f);
		ui.showModal(w.action, [ E('p', { 'class': 'spinning' }, [ _('Making the change…') ]) ]);
		return callApply(f.id, values || {}, !!confirm).then(function(r) {
			ui.hideModal();
			/* another change was being made: try once more */
			if (r && r.code === 'busy' && !retried)
				return new Promise(function(resolve) { window.setTimeout(function() { resolve(self.runApply(f, values, confirm, true)); }, 4000); });
			if (r && r.error === 'not_installed')
				return gpon.notify(false, _('The connection assistant is not installed in this firmware.'));
			if (r && r.code === 'attempt-limit')
				return self.attemptLimit(f, values);
			if (r && r.code === 'needs-values' && f.fix.kind === 'ask')
				return self.askForm(f);
			if (!r || !r.ok)
				return gpon.notify(false, _('The change was not made: %s').format(why(r)));
			if (r.code === 'unchanged')
				return gpon.notify(true, _('Nothing to change: the module already uses these values.'));
			gpon.notify(true, _('Done: %s').format(w.action));
			if (r.warning)
				gpon.notify(false, _('Note from the assistant: %s').format(r.warning));
			return self.refresh(true);
		}, function(err) {
			ui.hideModal();
			gpon.notify(false, _('The change was not made: %s').format(err.message || err));
		});
	},

	/* a re-registering fix tried twice within 24 h: the assistant refuses a 3rd unless confirmed (CODES.md §6) */
	attemptLimit: function(f, values) {
		const self = this;
		return new Promise(function(resolve) {
			ui.showModal(_('Try again?'), [
				P(_('This was already tried twice today. Some operators block a line after 3 wrong attempts.')),
				P(_('Try again only when the values are certain.')),
				modalActions([
					btn('cbi-button-neutral', null, _('Cancel'), function() { ui.hideModal(); resolve(); }),
					btn('cbi-button-negative important', null, _('Confirm and retry'), function() { ui.hideModal(); resolve(self.runApply(f, values, true)); })
				])
			]);
		});
	},

	undoFinding: function(f, force, retried) {
		force = (force === true);            /* ui.createHandlerFn passes the click event here: only a real true forces */
		const self = this, w = findingWords(f);
		return callUndo(f.id, force).then(function(r) {
			if (r && r.code === 'busy' && retried !== true)
				return new Promise(function(resolve) { window.setTimeout(function() { resolve(self.undoFinding(f, force, true)); }, 4000); });
			if (r && r.code === 'changed-since' && !force)
				return new Promise(function(resolve) {
					ui.showModal(_('Undo'), [
						P(_('This setting was changed again after the assistant changed it. Undo restores the value from before the fix.')),
						modalActions([
							btn('cbi-button-neutral', null, _('Cancel'), function() { ui.hideModal(); resolve(); }),
							btn('cbi-button-action important', 'undo', _('Undo anyway'), function() { ui.hideModal(); resolve(self.undoFinding(f, true)); })
						])
					]);
				});
			if (!r || !r.ok)
				return gpon.notify(false, _('Undo failed: %s').format(why(r)));
			gpon.notify(true, _('Undone: %s').format(w.action || w.title));
			return self.refresh(true);
		});
	},

	/* the guided identity form: each value with where to find it on the provider's box; presets when shipped */
	askForm: function(f) {
		const self = this, w = findingWords(f);
		const fix = f.fix, title = w.action;
		const names = (Array.isArray(fix.ask) ? fix.ask : []).filter(function(n) { return ASK_FIELDS[n]; });
		const unknown = (Array.isArray(fix.ask) ? fix.ask : []).filter(function(n) { return !ASK_FIELDS[n] && /^[A-Za-z_]{1,32}$/.test(n); });
		const suggest = (fix.suggest && typeof fix.suggest === 'object') ? fix.suggest : {};
		/* fix.optional (P5): a field that may stay empty — empty = that value is not changed; every other field is required
		 * (P3 fixes.uc answers needs-values without it) */
		const optional = {};
		(Array.isArray(fix.optional) ? fix.optional : []).forEach(function(n) { optional[n] = true; });
		const inputs = {};
		const field = function(n, spec) {
			const inp = E('input', { 'type': spec.password ? 'password' : 'text', 'id': 'gpc-ask-' + n, 'placeholder': spec.placeholder || '',
				'autocomplete': 'off', 'spellcheck': 'false', 'class': 'cbi-input-text' });
			if (suggest[n] != null)
				inp.value = String(suggest[n]);
			const err = E('div', { 'class': 'gpc-err', 'aria-live': 'polite' });
			inputs[n] = { input: inp, err: err, spec: spec, optional: !!optional[n] };
			return E('div', { 'class': 'gpc-field' }, [
				E('label', { 'for': 'gpc-ask-' + n }, [ spec.label, optional[n] ? E('span', { 'class': 'gpc-opt' }, [ ' ', _('(optional)') ]) : '' ]), inp,
				E('div', { 'class': 'gpc-where', 'id': 'gpc-ask-' + n + '-w' }, [ gpon.icon('info', 16), spec.where ]), err
			]);
		};
		const form = E('div', { 'class': 'gpc-form' });
		form.appendChild(P(w.meaning || ''));
		if (names.some(function(n) { return n !== 'tvlan'; }))
			form.appendChild(P(_('Find these values on the operator\'s ONT, or on its web page.'), 'gpa-muted'));
		const attempts = num(fix.attempts);
		let ack = null;
		if (attempts != null && attempts >= 1) {
			const txt = (attempts === 1) ? _('You already tried once. Some operators block a line after 3 wrong attempts.')
				: _('You already tried %d times. Some operators block a line after 3 wrong attempts.').format(attempts);
			const kids = [ P(txt) ];
			if (attempts >= 2) {
				ack = E('input', { 'type': 'checkbox', 'id': 'gpc-ask-ack' });
				kids.push(E('label', { 'for': 'gpc-ask-ack', 'style': 'display:flex; gap:.5em; align-items:center; font-weight:600' }, [ ack, _('Confirm and retry') ]));
			}
			form.appendChild(gpon.notice('warn', kids));
		}
		const presetBox = E('div', { 'class': 'gpc-field' });
		form.appendChild(presetBox);
		names.forEach(function(n) { form.appendChild(field(n, ASK_FIELDS[n])); });
		unknown.forEach(function(n) { form.appendChild(field(n, { label: n, where: _('The assistant requires this value.'), validate: gpon.vSafe(64) })); });
		const idNames = names.filter(function(n) { return PRESET_MAP[n]; });
		/* the preset picked last and the fields it filled (presetExtras: its other values go with the form) */
		let chosen = null, filled = {};
		if (idNames.length)
			L.resolveDefault(callPresets(), {}).then(function(r) {
				const ps = (r && Array.isArray(r.presets)) ? r.presets : [];
				if (!ps.length)
					return;
				const sel = E('select', { 'id': 'gpc-ask-preset', 'class': 'cbi-input-select' }, [ E('option', { 'value': '' }, [ _('— enter the values by hand —') ]) ].concat(
					ps.map(function(p, i) {
						const isps = Array.isArray(p.isps) && p.isps.length ? ' (' + p.isps.join(', ') + ')' : '';
						return E('option', { 'value': String(i) }, [ (p.label || p.model) + isps ]);
					})));
				const also = E('div', { 'class': 'gpc-preset-also' });
				sel.addEventListener('change', function() {
					const p = (sel.value !== '') ? ps[+sel.value] : null;
					const prev = filled;
					chosen = p || null;
					filled = {};
					dom.content(also, []);
					if (!p) return;
					/* E1: what the model also sets (fix.preset), sent only while the values it fills stay as filled */
					const takes = Array.isArray(fix.preset) ? fix.preset : [];
					const extra = [];
					if (takes.indexOf('omcc_version') >= 0 && p.omcc != null && p.omcc !== '')
						extra.push(_('OMCC version %s').format('%d (0x%02x)'.format(+p.omcc, +p.omcc)));
					if (takes.indexOf('uni_type') >= 0 && p.uni_type)
						extra.push(_('port type %s').format(String(p.uni_type).toUpperCase()));
					if (takes.indexOf('omcid_version2') >= 0 && p.sw_version2)
						extra.push(_('image 1 version %s').format(p.sw_version2));
					const lines = [];
					if (extra.length)
						lines.push(E('div', { 'class': 'gpc-where' }, [ gpon.icon('info', 16), _('This model also sets: %s. They are sent only while the values below stay as the model filled them.').format(extra.join(' · ')) ]));
					idNames.forEach(function(n) {
						const v = p[PRESET_MAP[n]];
						if (v != null) {
							inputs[n].input.value = String(v);
							filled[n] = inputs[n];
						}
					});
					/* W681 (#526 PS3): an entry whose source does not name the box's model (rpcd keeps it, without `model`): the
					 * model a previous entry filled in is cleared, and the person is told to type it */
					if (!p.model && inputs.equipment_id) {
						if (prev.equipment_id)
							inputs.equipment_id.input.value = '';
						lines.push(E('div', { 'class': 'gpc-where' }, [ gpon.icon('info', 16), _('This entry has no model: type it from the sticker on the operator\'s ONT.') ]));
					}
					/* W770 (#595 PS9): an entry built from a public summary, not from a recording of the box (presets.json source
					 * "UNVERIFIED …"; its label says so too — test_presets clause 3b) */
					if (typeof p.source === 'string' && /^UNVERIFIED/.test(p.source))
						lines.push(gpon.notice('warn', [ _('These values come from a public summary, not from a recording of this ONT on an OLT. Check them against the ONT before use.') ]));
					dom.content(also, lines);
				});
				dom.content(presetBox, [ E('label', { 'for': 'gpc-ask-preset' }, [ _('The operator\'s ONT model') ]), sel,
					E('div', { 'class': 'gpc-where' }, [ gpon.icon('info', 16), _('Pick it to fill in the values below. Check them against the operator\'s ONT.') ]), also ]);
			});
		const submit = function() {
			const values = {};
			let bad = false;
			Object.keys(inputs).forEach(function(n) {
				const x = inputs[n], v = String(x.input.value || '').trim();
				const ok = (v === '' && !x.optional && names.length + unknown.length > 1) ? _('Enter this value.')
					: x.spec.validate ? x.spec.validate(null, v) : true;
				if (ok !== true) { x.err.textContent = ok; bad = true; }
				else x.err.textContent = '';
				if (v !== '') values[n] = v;
			});
			if (!bad && !Object.keys(values).length) {
				const first = inputs[Object.keys(inputs)[0]];
				if (first) first.err.textContent = _('Enter at least one value.');
				bad = true;
			}
			if (!bad && ack && !ack.checked) {
				gpon.notify(false, _('Tick "Confirm and retry" first.'));
				bad = true;
			}
			if (bad)
				return;
			/* the chosen preset's OMCC version, port type and image 1 version (fix.preset), when its values were kept */
			const extra = presetExtras(chosen, fix, filled);
			Object.keys(extra).forEach(function(n) { if (values[n] == null) values[n] = extra[n]; });
			ui.hideModal();
			self.runApply(f, values, !!(ack && ack.checked));
		};
		const effect = fix.effect;
		form.appendChild(E('div', {}, [ this.riskChip(fix) ]));
		if (effect === 'reregister')
			form.appendChild(P(_('Applying makes the module re-register with the OLT: the internet stops for up to a minute.'), 'gpa-small'));
		else if (effect === 'reboot')
			form.appendChild(P(_('The change takes effect after the next restart of the module. It can be undone.'), 'gpa-small'));
		/* D39 (W816): an assistant fix is an ACTION, so its button is not labelled like LuCI's footer Save */
		ui.showModal(title, [ form, modalActions([
			btn('cbi-button-neutral', null, _('Cancel'), ui.hideModal),
			btn('cbi-button-action important', 'check', (effect === 'reregister') ? _('Apply and reconnect') : _('Apply'), submit)
		]) ]);
	},

	/* -------------------------------------------------------- remote control (#600) */
	/* the back-door card: shown only when an OLT addressed a remote-control ME (olt.remote_control). It names what was
	 * tried and states plainly that the stick answered but ran nothing — the reassurance the user needs about a back door. */
	renderRemoteControl: function() {
		if (!this.ok())
			return '';
		const f = (Array.isArray(this.doc.findings) ? this.doc.findings : [])
			.filter(function(f) { return f && f.code === 'olt.remote_control'; })[0];
		if (!f)
			return '';
		const ev = Array.isArray(f.evidence) ? f.evidence.filter(function(e) { return e && e.code === 'ev.remote_control'; }) : [];
		const ages = ev.map(function(e) { return num((e.facts || {}).ago_s); }).filter(function(a) { return a != null; });
		const when = ages.length ? agoWords(Math.min.apply(null, ages)) : null;
		const title = when ? _('The OLT tried to take remote control of this module %s.').format(when)
			: _('The OLT tried to take remote control of this module.');
		const kids = [ P(_('The module answered so the OLT detects no error, but it executed nothing and changed nothing.')) ];
		if (ev.length)
			kids.push(E('div', { 'class': 'gpa-small' }, [ _('What was attempted:'),
				E('ul', { 'class': 'gpc-blocked' }, ev.map(function(e) { return E('li', {}, [ evidenceWords(e) ]); })) ]));
		const cmds = this.remoteCommands();
		if (cmds.length)
			kids.push(E('div', { 'class': 'gpa-small' }, [ _('Commands the OLT requested (none was executed):'),
				E('ul', { 'class': 'gpc-blocked gpc-mono' }, cmds.map(function(c) { return E('li', {}, [ (c.when ? c.when + ': ' : '') + c.text ]); })) ]));
		kids.push(P(_('This type of request can run commands on the module. It is logged here for reference; nothing was executed.'), 'gpa-small gpa-muted'));
		return E('div', { 'class': 'gpc-sec' }, [ gpon.notice('warn', kids, { title: title, icon: 'shieldoff' }) ]);
	},

	/* -------------------------------------------- the provider's requests (D35 / D36, TASKS #622) */
	oltDoc: function() {
		const r = this.oltreq;
		return (r && r.document && typeof r.document === 'object') ? r.document : null;
	},

	/* when an entry happened: its wall clock when the stick's clock was set, else its monotonic second against the document's */
	oltWhen: function(wall, up) {
		if (num(wall) != null)
			return whenText(wall, null);
		return whenText(up, (this.oltreq || {}).updated_s);
	},

	/* the ME 158 commands of omcid's ring (newest last), shown as the provider wrote them — never run (D35) */
	remoteCommands: function() {
		const d = this.oltDoc(), self = this;
		return ((d && Array.isArray(d.recent)) ? d.recent : []).filter(function(e) {
			return e && e.kind === 'remote_debug' && e.command != null && e.command !== '';
		}).map(function(e) { return { text: String(e.command), when: self.oltWhen(e.wall_s, e.up_s) }; });
	},

	/* a firmware the provider pushed (ME 7 software download, D36): downloaded into RAM and kept for the user when memory allows,
	 * never installed; after the OLT's Activate the stick REPORTS the provider's version (the pretence) so the OLT stops pushing.
	 * Shown only when something happened: a download since omcid's start, a pretence in force, or a kept copy. */
	renderProviderFirmware: function() {
		const r = this.oltreq;
		if (!r)
			return '';
		const d = this.oltDoc() || {}, sw = d.sw_download || {}, pr = d.pretend || {};
		const started = sw.started === true;
		const pretending = d.pretend ? pr.active === true : r.pretence_file === true;
		const realSlot = pretending && d.pretend && !(Array.isArray(pr.images) && pr.images.length);
		if (!started && !pretending && !r.image)
			return '';
		const kids = [], ver = String(sw.version || '').trim();
		let title;
		if (started && sw.state === 'downloading') {
			title = _('The operator is sending its own firmware to this module');
			kids.push(P(_('Received %s of %s so far.').format(sizeText(sw.received), sizeText(sw.declared_size))));
		}
		else if (started) {
			const when = this.oltWhen(sw.end_wall_s, sw.end_up_s) || this.oltWhen(sw.start_wall_s, sw.start_up_s);
			title = when ? _('The OLT pushed a firmware image to this module %s').format(when) : _('The OLT pushed a firmware image to this module');
			switch (sw.outcome) {
			case 'stored':
				kids.push(P(ver ? _('It arrived complete and checked: version %s, %s.').format(ver, sizeText(sw.received))
					: _('It arrived complete and checked (%s).').format(sizeText(sw.received))));
				break;
			case 'crc_mismatch': case 'size_mismatch':
				kids.push(P(_('It arrived damaged or incomplete, so it was discarded. The operator may send it again.')));
				break;
			case 'timeout': case 'aborted':
				kids.push(P(_('The download did not finish. The operator may send it again.')));
				break;
			case 'rejected':
				kids.push(P(_('It arrived complete, but the module found no version in it, so it reported the download as failed. The operator may send it again.')));
				break;
			case 'refused':
				kids.push(P(_('The module refused it, as set in ONU Configuration (Firmware From the Operator).')));
				break;
			}
		}
		else
			title = realSlot ? _('The OLT switched this module to its other firmware')
				: _('The OLT considers its firmware active on this module');
		kids.push(P(_('Nothing was installed: the current firmware and settings are kept.'), 'gpa-small'));
		if (started && sw.kept === false && sw.outcome !== 'refused' && (sw.capture === 'not_kept' || sw.capture === 'dropped'))
			kids.push(P(_('No copy was kept: %s.').format(notKeptWords(sw)), 'gpa-small gpa-muted'));
		if (realSlot)
			/* W868 (TASKS #648 (3)): an Activate of a slot the stick already had — no download, pretend.images empty */
			kids.push(P(_('The OLT requested activation of the firmware in the other slot. The module reports it as active, so the OLT does not request it again.')));
		else if (pretending) {
			const im = Array.isArray(pr.images) && pr.images.length ? pr.images[pr.images.length - 1] : null;
			const v = im ? String(im.version || '').trim() : '';
			kids.push(P(v ? _('The OLT now considers firmware %s active on this module and does not resend it.').format(v)
				: _('The OLT now considers its firmware active on this module and does not resend it.')));
		}
		const btns = [];
		if (r.image)
			btns.push(btn('cbi-button-action', 'download', _('Save the firmware (%s)').format(sizeText(r.image.size)), ui.createHandlerFn(this, 'dlOltImage', ver)),
				btn('cbi-button-neutral', null, _('Delete the copy'), ui.createHandlerFn(this, 'delOltImage')));
		if (pretending)
			btns.push(btn('cbi-button-neutral', null, _('Stop simulating…'), ui.createHandlerFn(this, 'forgetPretence', realSlot)));
		if (btns.length)
			kids.push(E('div', { 'class': 'gpc-fwbtns' }, btns));
		if (r.image)
			kids.push(P(_('The copy is kept in memory: it is gone after a restart.'), 'gpa-small gpa-muted'));
		return E('div', { 'class': 'gpc-sec' }, [ gpon.notice('info', kids, { title: title, icon: 'download' }) ]);
	},

	dlOltImage: function(ver) {
		const img = (this.oltreq || {}).image;
		if (!img)
			return;
		const tag = String(ver || '').replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^_+|_+$/g, '');
		return fs.read_direct(img.path, 'blob').then(function(blob) {
			gpon.saveFile('provider_firmware' + (tag ? '_' + tag : '') + '.bin', blob, 'application/octet-stream');
		}).catch(function(e) {
			gpon.notify(false, _('The firmware could not be read: %s').format(e.message || e));
		});
	},

	delOltImage: function() {
		const self = this;
		return callFwImageDelete('delete').then(function(r) {
			if (!r || !r.ok)
				return gpon.notify(false, _('The copy was not deleted: %s').format(why(r)));
			gpon.notify(true, _('The copy of the operator\'s firmware was deleted.'));
			return self.refresh(true);
		});
	},

	forgetPretence: function(realSlot) {
		const self = this;
		return new Promise(function(resolve) {
			ui.showModal(_('Stop simulating?'), [
				P(realSlot === true
					? _('The module reports its actual firmware again. The OLT may then request activation of the other slot again; the module would respond as before.')
					: _('The module reports its actual firmware to the OLT again. The OLT may then push its firmware again; it would be downloaded again and never installed.')),
				P(_('The module re-registers with the OLT. Service stops until the OLT has provisioned it again, typically within a minute.')),
				modalActions([
					btn('cbi-button-neutral', null, _('Keep simulating'), function() { ui.hideModal(); resolve(); }),
					btn('cbi-button-negative important', null, _('Stop simulating'), function() {
						ui.hideModal();
						resolve(callFwForget('forget', true).then(function(r) {
							if (!r || !r.ok)
								return gpon.notify(false, _('Nothing was changed: %s').format(why(r)));
							gpon.notify(true, r.restarted ? _('The module now reports its real firmware and connects again.')
								: _('The module reports its real firmware after its next start.'));
							return self.refresh(true);
						}));
					})
				])
			]);
		});
	},

	/* ---------------------------------------------------------------- protection */
	guard: function() {
		const g = (this.doc && this.doc.guard) || {};
		return { enabled: g.enabled !== false, blocked: Array.isArray(g.blocked) ? g.blocked : [] };
	},

	/* D39 (user, 2026-10-18; W816): the guard is a SETTING (gpon.onu.olt_fw_guard), so it is changed on ONU Configuration with
	 * LuCI's own Save & Apply; this page shows its state and links there (it was a switch here that wrote at once). The
	 * fw.guard_off finding's one-click fix ("Turn protection back on", setGuard) stays: an assistant fix is an ACTION. */
	guardState: function() {
		const g = this.guard();
		return E('div', { 'class': 'gpc-guard' }, [
			E('p', {}, [ E('strong', {}, [ _('Extra safety net against firmware from the operator') ]) ]),
			P(g.enabled ? _('On: no program on the module can write firmware to its flash or choose which firmware starts.')
				: _('Off: only the safety net is off. This firmware still never installs the operator\'s firmware.'), 'gpa-small gpa-muted'),
			E('p', {}, [ E('a', { 'href': L.url('admin/gpon/config_onu') }, [ _('Change it on GPON → ONU Configuration ›') ]) ])
		]);
	},

	setGuard: function() {
		const self = this;
		return callGuard(true).then(function(r) {
			if (!r || !r.ok)
				return gpon.notify(false, _('The protection setting was not changed: %s').format(why(r)));
			gpon.notify(true, _('The firmware safety net is on.'));
			return self.refresh(true);
		});
	},

	renderProtection: function() {
		if (!this.ok())
			return '';
		const g = this.guard(), now = this.doc.time_s;
		if (g.blocked.length) {
			/* the finding's evidence says WHAT was blocked, one line per kind with its count and age (CODES.md §3); its ages
			 * are on the unit's own clock, so the page never compares the unit's date with the browser's */
			const pf = (Array.isArray(this.doc.findings) ? this.doc.findings : []).filter(function(f) { return f && f.code === 'fw.push_blocked'; })[0];
			const ev = (pf && Array.isArray(pf.evidence)) ? pf.evidence.filter(function(e) { return e && e.code === 'ev.guard_blocked'; }) : [];
			const ages = ev.map(function(e) { return num((e.facts || {}).ago_s); }).filter(function(a) { return a != null; });
			const last = g.blocked[g.blocked.length - 1];
			const when = ages.length ? agoWords(Math.min.apply(null, ages)) : whenText(last && last.time_s, now);
			const title = when ? _('The operator tried to install its own firmware on this module %s — blocked.').format(when)
				: _('The operator tried to install its own firmware on this module — blocked.');
			const kids = [ P(_('Firmware, settings and backup are intact. No action is needed.')) ];
			if (ev.length)
				kids.push(E('div', { 'class': 'gpa-small' }, [ _('What was blocked:'),
					E('ul', { 'class': 'gpc-blocked' }, ev.map(function(e) { return E('li', {}, [ evidenceWords(e) ]); })) ]));
			else if (g.blocked.length > 1)
				kids.push(P(_('The module blocked %d changes.').format(g.blocked.length), 'gpa-small'));
			kids.push(gpon.details(_('Protection settings'), [
				this.guardState(),
				E('div', { 'class': 'gpa-small gpa-muted' }, [ _('The blocked calls, as recorded:') ]),
				E('ul', { 'class': 'gpc-mono' }, g.blocked.slice(-10).map(function(b) {
					return E('li', {}, [ (whenText(b.time_s, now) || '?') + ': ' + String(b.what || '') ]);
				}))
			], { open: !!this.open.guard, key: 'guard', onToggle: L.bind(this.toggled, this) }));
			return E('div', { 'class': 'gpc-sec' }, [ gpon.notice(g.enabled ? 'shield' : 'warn', kids, { title: title, icon: 'shield' }) ]);
		}
		if (!g.enabled)
			return E('div', { 'class': 'gpc-sec' }, [ gpon.notice('warn', [
				P(_('This firmware still never installs the operator\'s firmware; only the second line of defence is off.')),
				this.guardState()
			], { title: _('The firmware safety net is off'), icon: 'shieldoff' }) ]);
		return '';
	},

	toggled: function(key, isOpen) {
		this.open[key] = isOpen;
	},

	/* ---------------------------------------------------------------- speeds and priorities (QoS) */
	renderQos: function() {
		const self = this;
		this.qosPanel.update(this.map, this.hw, { onuId: this.onuId(), peaks: this.P ? this.P.peaks() : null });
		if (this.open.qos)
			this.readHw();
		return E('div', { 'class': 'gpc-sec', 'data-sec': 'qos' }, [ gpon.details([ gpon.icon('sliders', 18), _('Speeds and priorities (QoS)') ], [ this.qosPanel.node ],
			{ open: !!this.open.qos, key: 'qos', onToggle: function(k, o) { self.open[k] = o; if (o) self.readHw(); } }) ]);
	},

	/* the chip's side, on demand: when the QoS box is open, at most every 30 s */
	readHw: function() {
		const self = this;
		if (this.hwBusy || (this.hwAt && Date.now() - this.hwAt < 30000))
			return;
		this.hwBusy = true;
		L.resolveDefault(ppq.callHw(), { error: 'rpc' }).then(function(h) {
			self.hwBusy = false;
			self.hwAt = Date.now();
			self.hw = h || { error: 'rpc' };
			self.qosPanel.update(self.map, self.hw, { onuId: self.onuId(), peaks: self.P ? self.P.peaks() : null });
		});
	},

	/* ---------------------------------------------------------------- for experts */
	renderExperts: function() {
		const d = this.doc || {}, m = (this.map && !this.map.error) ? this.map : null, kids = [];
		const kv = function(rows) {
			return E('table', { 'class': 'gpc-kv' }, rows.filter(function(r) { return r[1] != null && r[1] !== ''; }).map(function(r) {
				return E('tr', {}, [ E('td', {}, [ r[0] ]), E('td', { 'class': r[2] ? 'gpc-mono' : '' }, [ String(r[1]) ]) ]);
			}));
		};
		const join = function(a) { return a.reduce(function(acc, x) { if (acc.length) acc.push(' · '); acc.push(x); return acc; }, []); };
		const olt = (this.ok() && d.olt) || null;
		kids.push(E('h4', {}, [ _('The OLT') ]));
		kids.push(olt ? kv([ [ _('Brand'), oltName(olt) ], [ _('Vendor id'), olt.vendor_id, true ], [ _('Model'), olt.equipment_id, true ],
			[ _('Version'), olt.version, true ] ]) : P(_('Not identified yet.'), 'gpa-muted'));
		/* what the module tells the OLT about itself: the MIB holds it (ONU-G, ONU2-G, the software images) */
		kids.push(E('p', { 'class': 'gpc-mib' }, join([ gpon.mibLink(256, 0, _('This module\'s identity (ONU-G)')),
			gpon.mibLink(257, 0, _('ONU2-G')), gpon.mibLink(7, 0, _('Software image 0')), gpon.mibLink(7, 1, _('Software image 1')) ])));
		/* the Service Map, decoded: per service its bridge, GEM ports (T-CONT, p-bits, queue, rates) and VLAN rows */
		const vidText = function(v) { const k = gsvg.vidKey(v); return (k == null) ? '-' : (k === 'u' || k === 'p' || k === 'any') ? gsvg.vlanText([ k ]) : k; };
		const rate = function(r) { return (r && (r.cir != null || r.pir != null)) ? 'CIR %s · PIR %s'.format(r.cir != null ? r.cir : '-', r.pir != null ? r.pir : '-') : null; };
		if (m && Array.isArray(m.services) && m.services.length) {
			kids.push(E('h4', {}, [ _('Services, decoded') ]));
			const titles = gsvg.serviceLanes(m).titles;
			m.services.forEach(function(sv) {
				const gp = Array.isArray(sv.gem_ports) ? sv.gem_ports : [];
				const rows = function(list, a, b) {
					return (Array.isArray(list) && list.length) ? list.map(function(r) { return vidText(r[a]) + ' → ' + vidText(r[b]) + (r.pcp != null ? ' (p-bit %d)'.format(r.pcp) : '')
						+ (r.ethertype ? ' [%s]'.format(r.ethertype) : ''); }).join(', ') : null;
				};
				kids.push(E('h5', {}, [ titles[sv.id] || String(sv.id) ]));
				kids.push(kv([ [ _('Service id'), sv.id, true ], [ _('Kind'), sv.role, true ], [ _('Bridge'), sv.bridge, true ],
					[ _('Upstream VLAN (router → OLT)'), rows(sv.us, 'router_vid', 'olt_vid'), true ],
					[ _('Downstream VLAN (OLT → router)'), rows(sv.ds, 'olt_vid', 'router_vid'), true ],
					[ _('Delivery'), sv.delivered + (sv.why ? ' — ' + sv.why : ''), true ],
					[ _('GEM ports'), gp.length ? gp.map(function(g) {
						return [ 'GEM %d'.format(g.id), g.direction, g.tcont ? 'T-CONT 0x%04x alloc %s'.format(g.tcont.inst, g.tcont.alloc_id != null ? g.tcont.alloc_id : '-') : null,
							Array.isArray(g.pbits) ? 'p-bits %s'.format(g.pbits.join(',')) : null,
							g.queue ? 'queue 0x%04x %s prio %s w %s'.format(g.queue.inst, g.queue.policy || '', g.queue.priority, g.queue.weight) : null,
							rate(g.rate_up) ? 'up ' + rate(g.rate_up) : null, rate(g.rate_down) ? 'down ' + rate(g.rate_down) : null
						].filter(function(x) { return x; }).join(' · ');
					}).join('\n') : (Array.isArray(sv.gems) && sv.gems.length ? sv.gems.join(', ') : null), true ] ]));
				/* TASKS #520: the service's managed entities in GPON → MIB */
				const ml = gp.filter(function(g) { return g.ctp != null; }).map(function(g) { return gpon.mibLink(268, g.ctp, _('GEM port %d in the MIB').format(g.id)); });
				if (sv.ani && sv.ani.me47 != null)
					ml.push(gpon.mibLink(47, sv.ani.me47, _('its bridge port in the MIB')));
				if (ml.length)
					kids.push(E('p', { 'class': 'gpc-mib' }, join(ml)));
			});
			if (Array.isArray(m.tconts) && m.tconts.length)
				kids.push(kv([ [ _('T-CONTs no service uses'), m.tconts.map(function(t) { return 'T-CONT 0x%04x alloc %s'.format(t.inst, t.alloc_id != null ? t.alloc_id : '-'); }).join(', '), true ] ]));
			if (m.lan)
				kids.push(kv([ [ _('Router side (bridge / bridge port)'), '%s / %s (%s)'.format(m.lan.bridge, m.lan.port, m.lan.rule || '-'), true ] ]));
		}
		if (m && Array.isArray(m.conflicts) && m.conflicts.length)
			kids.push(E('ul', { 'class': 'gpc-mono gpa-small' }, m.conflicts.map(function(c) { return E('li', {}, [ (c.rule ? c.rule + ': ' : '') + String(c.text || '') ]); })));
		if (this.ok() && Array.isArray(d.findings) && d.findings.length) {
			kids.push(E('h4', {}, [ _('Findings, as the assistant reports them') ]));
			kids.push(E('ul', { 'class': 'gpc-mono' }, d.findings.map(function(f) {
				return E('li', {}, [ '%s · %s · %s'.format(f.id, f.code, JSON.stringify(f.facts || {})) +
					(f.fix ? ' · fix tier %s %s'.format(f.fix.tier, f.fix.kind) : '') ]);
			})));
		}
		if (this.doc && this.doc.error)
			kids.push(P(_('Assistant: %s (%s)').format(this.doc.error, this.doc.what || '?'), 'gpa-small gpa-muted gpc-mono'));
		if (this.map && this.map.error)
			kids.push(P(_('Service Map: %s (%s)').format(this.map.error, this.map.what || '?'), 'gpa-small gpa-muted gpc-mono'));

		/* downloads */
		const rec = (this.ok() && d.recording) || {};
		kids.push(E('h4', {}, [ _('Downloads') ]));
		const held = num(rec.held) != null ? num(rec.held) : num(rec.records);
		kids.push(P((rec.available && held != null) ? N_(held, 'The OMCI recording holds the last message between the operator and the module, in full. The files "for sharing" leave out the serial number, the LOID and the passwords.', 'The OMCI recording holds the last %d messages between the operator and the module, in full. The files "for sharing" leave out the serial number, the LOID and the passwords.').format(held)
			: rec.available ? _('An OMCI recording is available, in full. The files "for sharing" leave out the serial number, the LOID and the passwords.')
			: (rec.reason === 'disabled') ? _('The OMCI recording is switched off.')
			: (rec.reason === 'empty') ? _('The OMCI recording is still empty.')
			: (rec.reason && rec.reason !== 'not-installed') ? _('The OMCI recording cannot be read (%s).').format(rec.reason)
			: _('No OMCI recording is available in this firmware.'), 'gpa-small'));
		kids.push(E('div', { 'class': 'gpc-dl' }, [
			rec.available ? btn('cbi-button-action', 'download', _('Recording (text, in full)'), ui.createHandlerFn(this, 'dlTrace', false)) : '',
			rec.available ? btn('cbi-button-action', 'download', _('Recording for sharing (text)'), ui.createHandlerFn(this, 'dlTrace', true)) : '',
			rec.available ? btn('cbi-button-action', 'download', _('Recording for Wireshark, for sharing (pcap)'), ui.createHandlerFn(this, 'dlPcap')) : '',
			this.ok() ? btn('cbi-button-action', 'download', _('Assistant report (JSON)'), L.bind(this.dlReport, this)) : ''
		]));
		if (this.ok())
			kids.push(E('div', { 'class': 'gpc-guard' }, [ E('h4', {}, [ _('Firmware protection') ]), this.guardState() ]));
		return E('div', { 'class': 'gpc-sec', 'data-sec': 'experts' }, [ gpon.details([ gpon.icon('wrench', 18), _('For experts') ], kids,
			{ open: !!this.open.experts, key: 'experts', onToggle: L.bind(this.toggled, this) }) ]);
	},

	/* #531 (D12): the recording in full for the user, or masked (omci_trace --mask) to hand to someone else */
	dlTrace: function(share) {
		return callTrace('text', undefined, share === true).then(function(r) {
			if (!r || r.error)
				return gpon.notify(false, _('The recording could not be read: %s').format((r && r.detail) || why(r)));
			gpon.saveFile(share === true ? 'omci_recording_for_sharing.txt' : 'omci_recording.txt', r.text || '', 'text/plain');
		}, function(e) {   /* r659 nosy pass: a refused call (rpcd restarting) said nothing on the page */
			gpon.notify(false, _('The recording could not be read: %s').format((e && e.message) || String(e)));
		});
	},

	dlPcap: function() {
		return callPcap().then(function(r) {
			if (!r || r.error)
				return gpon.notify(false, _('The recording could not be read: %s').format((r && r.detail) || why(r)));
			gpon.saveFile('omci_recording.pcap', b64bytes(r.pcap), 'application/vnd.tcpdump.pcap');
		}, function(e) {
			gpon.notify(false, _('The recording could not be read: %s').format((e && e.message) || String(e)));
		});
	},

	dlReport: function() {
		gpon.saveFile('connection_report.json', JSON.stringify({ assist: this.doc, services: this.map }, null, 2), 'application/json');
	},

	/* ---------------------------------------------------------------- page */
	renderAll: function() {
		this.mounts = [];
		const d = this.doc || {};
		const kids = [ this.renderHero() ];
		if (this.ok() && d.stale)
			kids.push(E('div', { 'class': 'gpc-updated' }, [ gpon.icon('clock', 14), _('The assistant did not answer the last check; this is its previous result.') ]));
		kids.push(this.renderJourney(), this.renderRemoteControl(), this.renderProviderFirmware(), this.renderProtection(), this.renderServices(), this.renderFindings(), this.renderEarlier());
		/* TASKS #518: the T-CONT / GEM / queue detail (QoS) and the raw OMCI disclosure ("For experts") are expert mode's */
		if (this.expert)
			kids.push(this.renderQos(), this.renderExperts());
		else
			kids.push(E('p', { 'class': 'gpa-small gpa-muted gpc-more' }, [ _('Expert mode adds the speeds and priorities (QoS) and the details for experts to this page.'), ' ',
				E('a', { 'href': L.url('admin/gpon/config_onu') }, [ _('Open the switch ›') ]) ]));
		dom.content(this.root, kids);
		this.mounts.forEach(function(x) { gsvg.mount(x[0], x[1]); });
		if (this.P) {
			this.liveSubscribe();
			this.liveUpdate(false);
		}
	},

	refresh: function(force) {
		const self = this;
		return Promise.all([ L.resolveDefault(callAssist(!!force), { error: 'failed' }), L.resolveDefault(gpon.callServices(), { error: 'failed' }),
			L.resolveDefault(callOltReq(), null) ]).then(function(r) {
			const key = JSON.stringify(r);
			if (!force && key === self.key)
				return;
			self.key = key;
			self.doc = r[0];
			self.map = r[1];
			self.oltreq = r[2];
			self.renderAll();
		});
	},

	render: function(data) {
		injectStyle();
		this.doc = data[0];
		this.map = data[1];
		this.expert = data[2] === true;
		this.oltreq = data[3];
		this.key = JSON.stringify([ data[0], data[1], data[3] ]);
		this.open = {};
		this.sel = null;
		this.hw = null;
		this.qosPanel = ppq.panel();
		this.P = live.page();
		this.liveOff = null;
		this.liveKey = null;
		this.root = E('div', { 'class': 'gpc-page' });
		const page = E('div', {}, [
			E('h2', {}, [ _('Connection') ]),
			E('div', { 'class': 'cbi-map-descr' }, [ _('The state of the fibre link, step by step, and what to do when something is wrong.') ]),
			this.root
		]);
		this.renderAll();
		poll.add(L.bind(this.refresh, this, false), 10);
		return page;
	},

	handleSave: null,
	handleSaveApply: null,
	handleReset: null
});
