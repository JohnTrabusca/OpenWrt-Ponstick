// SPDX-License-Identifier: GPL-2.0-only
// qos_prov.uc — which provider LIMIT programmed which shaper / meter (TASKS #531, W764; document
// port_scoping/omci_utils/STATUS_SCHEMA.md §20, rule port_scoping/a4_specs/W764_531_shaper_provenance.md §2).
//
//   const QP = loadfile('/usr/share/omci-ng/assist/qos_prov.uc')();      a SCRIPT, not a module (rpcd may load it once)
//   QP.mib_from_doc(doc)        mib.json (STATUS_SCHEMA §17, the whole envelope or its `mib` section) -> a MIB view
//   QP.mib_from_doc_text(txt)   the same from mib.json's TEXT, one ME at a time (TASKS #636: rpcd's qos_prov_get)
//   QP.mib_from_text(text)      a logger MIB file: its mib.json line (since #523) or the retired text dump (`me <class> 0x<inst> …`
//                               / `  attr <n> … = 0x<hex>`), the LAST in the file -> a MIB view (TASKS #632 (a))
//   QP.trace_from_text(text)    omci_trace's printed text (a tester's run-omci_trace) -> { events, reset_seq } for QP.join
//   QP.join({ mib, qos_hw, iop_mask, trace })  -> the `qos_prov` section (prov_join: ucode's own join() stays usable here)
//   QP.document(section, pid, uptime_s)        -> the omci-ng/1 envelope (tool `qos_prov`)
//   QP.text(section)            -> English text (the CLI)
//   QP.meter_readback(td) · QP.shaper_readback(td)   -> what the hardware reads back after omcid programs a TD (tests)
//
// THE RULE (stock2's omcid, decoded from the binary — W764 §2; every address there):
//   ME 280 Create/Set -> omci_api_traffic_descriptor_update: refused (nothing stored, nothing programmed) when PBS > 0xFFFFF,
//     CBS > 0xFFFFF, PIR > 312,500,000 or CIR > 312,500,000, CIR and PIR first scaled x125 when omcid's IOP mask has 0x10;
//     a Set re-programs every shaper / meter the TD is attached to.
//   ME 268 (GEM port network CTP), upstream (direction & 1): ONU-G attr 4 (traffic management option) 2 -> the TD (attr 5)
//     becomes the METER of that GEM port (US GEM port table row: w1[8:0] meter, w0[31] enable); 1 -> the SHAPER of the priority
//     queue omcid assigned (the queue's scheduler input); 0 -> nothing. Downstream (direction & 2, any option): the DS TD (attr 9)
//     becomes the METER of the GEM port's DS row (w2[8:0], w2[9]). A TD that did not exist when the GEM port was created or last
//     set is never applied (omcid looks the TD up then, and a TD create attaches nothing).
//   ME 47 attrs 12 inbound / 11 outbound TD -> a bridge-port ingress / egress METER (its table is not read here: matched by value).
//   Values in hardware are QUANTISED (the oracle's formulas, W710 §3-§5 for meters, W119 / W124 for shapers): compared after the
//   same conversion, never as sent.
// Every shipped MIB template sets option 2 (W764 §2.3): the provider's limits are GEM-port meters, and no OLT limit programs a
// token-bucket shaper on this userland.
//
// INPUTS are documents, never omcid: the MIB comes from mib.json (or a text dump), the hardware from `omng qos_hw`'s section, the
// recording from mib.json's per-ME history (or omci_trace's text). Pure: no file, no process, no clock here (the CLI does those).
'use strict';

const VERSION = 1;
const MAX_RATE = 312500000;                 // ONU_GPE_TBS_*_MAX = ONU_GPE_METER_*_MAX, and omcid's own limit (0x12a05f20)
const TD_BURST_MAX = 0xFFFFF;               // omcid's acceptance limit for CBS / PBS (0x442388)

// ---------------------------------------------------------------------------------------------------- exact integer maths
// ucode's `/` turns a non-exact integer quotient into a double; every operand here stays below 2^53, and the remainder makes the
// quotient exact first
function idiv(a, b) { return int((a - a % b) / b); }

// the oracle's meter conversion (W710 §3: tbm_meter_cfg_set @0x618e4; §5: tbm_meter_cfg_get @0x619f4)
function meter_rate_rb(rate) {
	const D = 19531250;
	let qd = idiv(rate, D), rd = rate % D;
	let n = qd * 67108864 + idiv(rd * 67108864, D);          // floor(rate * 2^26 / D), in two exact halves
	let k = 0;
	while ((n >> k) >= 4096) k++;
	let mrm = n >> k, mre = 22 - k;
	return idiv(mrm * D, 1 << (mre + 4));
}
// find_meter_mode @0x61aac: meter type 1 -> MOD 0 / 1 (colour blind / aware); 0 or 2 -> MOD 2 / 3; else -1 (the driver: -5)
function meter_mod(meter_type, color_mode) {
	if (color_mode != 0 && color_mode != 1) return -1;
	if (meter_type == 1) return color_mode;
	if (meter_type == 0 || meter_type == 2) return 2 + color_mode;
	return -1;
}
// what `gpemcg` reads after omcid's meter_set(td) (gpe_meter_cfg_set worker @0x26e48 + the reader @0x26c50); null = the driver
// refuses it (-5)
function meter_readback(td) {
	let cir = td.cir < 3 ? 3 : td.cir, pir = td.pir == 0 ? MAX_RATE : (td.pir < 3 ? 3 : td.pir);
	let cbs = td.cbs == 0 ? 0xFFFFF : td.cbs, pbs = td.pbs == 0 ? 0xFFFFF : td.pbs;
	let mod = meter_mod(td.meter_type, td.color_mode);
	if (mod < 0 || cir > MAX_RATE || pir > MAX_RATE || cbs >= 0x100000 || pbs >= 0x100000) return null;
	return { cir: meter_rate_rb(cir), pir: meter_rate_rb(pir), cbs, pbs, mode: mod < 2 ? 1 : 2,
		 color_aware: (mod == 1 || mod == 3) ? 1 : 0 };
}

// the oracle's shaper conversion (W119 / W124: tmu_token_bucket_shaper_cfg_set @0x645d4, _cfg_get @0x64924)
const TBS_T = [ 1, 16, 256, 1024 ];
function shaper_rate_rb(rate) {
	let kbps = idiv((rate * 8) % 4294967296, 1000);
	if (kbps == 0) return null;                               // rate < 125: the TMU divides by zero (W119); never from a TD (>= 2500)
	let sel = kbps < 501 ? 0 : (kbps < 8001 ? 1 : (kbps < 128001 ? 2 : 3));
	let t = TBS_T[sel];
	let f = idiv(t * 625000, 2 * kbps) & 0x3FFF;
	if (f == 0) return null;                                  // unreachable after the 2500 floor (W119: q >= 128)
	return (idiv(t * 625000, 2 * f) * 125) & 0x1FFFFFFF;
}
// what `gpetbscg` reads after omcid's tbs_from_td(td) (gpe_token_bucket_shaper_cfg_set @0x24498: CBS / PBS 0 -> 16,000,000 —
// ours too since 999zzzzzzzzz881, `#FAITHFUL-PORT(473 shaper cbs default)`, the W574 §24 row)
function shaper_readback(td) {
	let cir = td.cir < 2500 ? 2500 : td.cir, pir = td.pir == 0 ? MAX_RATE : (td.pir < 2500 ? 2500 : td.pir);
	let cbs = td.cbs == 0 ? 16000000 : td.cbs, pbs = td.pbs == 0 ? 16000000 : td.pbs;
	if (cir > MAX_RATE || pir > MAX_RATE || cbs >= 16777216 || pbs >= 16777216) return null;
	return { cir: shaper_rate_rb(cir), pir: shaper_rate_rb(pir), cbs: cbs & 0xFFFFFF, pbs: pbs & 0xFFFFFF, mode: td.meter_type & 3,
		 color_aware: null };
}

// omcid's ME 280 me_update @0x424254 + the acceptance check of traffic_descriptor_update @0x44211a: the values it stores, or
// { reject } (u32 arithmetic: MIPS16 mult / mflo keep the low word)
function td_effective(a, iop) {
	let scale = (iop != null && (iop & 0x10)) ? 125 : 1;
	let cir = (a.cir * scale) % 4294967296, pir = (a.pir * scale) % 4294967296;
	let e = { cir, pir, cbs: a.cbs, pbs: a.pbs, color_mode: a.color_mode, meter_type: a.meter_type, scale };
	if (a.pbs > TD_BURST_MAX) e.reject = 'pbs';
	else if (a.cbs > TD_BURST_MAX) e.reject = 'cbs';
	else if (pir > MAX_RATE) e.reject = 'pir';
	else if (cir > MAX_RATE) e.reject = 'cir';
	return e;
}

// ---------------------------------------------------------------------------------------------------- the MIB view
// { complete, source, built_s, mib_sync, tm_option, me: { "<class>": { "<inst>": { a: { "<n>": int }, hist: [ev] } } },
//   reset_seq, recording }  — only integer attribute values are kept (every attribute this reads is a 1/2/4-byte number)
const WANT = { '2': true, '256': true, '268': true, '280': true, '47': true, '277': true, '262': true };

function view_new(source) {
	return { complete: false, source, built_s: null, mib_sync: null, tm_option: null, me: {}, reset_seq: null, recording: false,
		 recording_complete: null };
}
function view_put(v, c, i, n, val) {
	c = '' + c; i = '' + i;
	v.me[c] ??= {};
	v.me[c][i] ??= { a: {}, hist: [] };
	if (n != null) v.me[c][i].a['' + n] = val;
}

// the view from a mib section (its `mes` aside) and the MEs it holds, handed one at a time and in order by each(cb)
function view_of(m, each) {
	let v = view_new('mib.json');
	v.complete = !!m.complete;
	v.built_s = type(m.built_s) == 'int' ? m.built_s : null;
	v.mib_sync = type(m.mib_sync) == 'int' ? m.mib_sync : null;
	let rec = m.recording;
	if (type(rec) == 'object') {
		v.recording = !!rec.available;
		v.recording_complete = (rec.complete === true || rec.complete === false) ? rec.complete : null;
		v.reset_seq = type(rec.reset_seq) == 'int' ? rec.reset_seq : null;
	}
	each((me) => {
		if (type(me) != 'object' || !WANT['' + me.class]) return;
		view_put(v, me.class, me.inst, null);
		for (let n, a in me.attrs ?? {})
			if (type(a) == 'object' && type(a.v) == 'int') view_put(v, me.class, me.inst, n, a.v);
		for (let h in me.history ?? [])
			if (type(h) == 'object' && type(h.seq) == 'int')
				push(v.me['' + me.class]['' + me.inst].hist,
				     { seq: h.seq, t: type(h.t) == 'int' ? h.t : null, type: h.type, from: h.from,
				       result: type(h.result) == 'int' ? h.result : null });
	});
	v.tm_option = type(m.tm_option) == 'int' ? m.tm_option : (v.me['256']?.['0']?.a['4'] ?? null);
	return v;
}

function mib_from_doc(doc) {
	let m = (type(doc) == 'object' && type(doc.mib) == 'object') ? doc.mib : doc;
	if (type(m) != 'object' || type(m.mes) != 'array') { let v = view_new('mib.json'); v.error = 'mib:shape'; return v; }
	return view_of(m, (cb) => { for (let me in m.mes) cb(me); });
}

// TASKS #636 (W824): mib.json as TEXT -> the SAME view as mib_from_doc(json(text)), parsing the document ONE ME at a time and only
// the MEs of the classes read here — rpcd's qos_prov_get parsed the whole 177-274 KB document into objects in a long-lived process
// (VmHWM 5.6-6.4 MB on the spare, W824). The text is the producer's (mib.uc writes `%J` of the document, W822): the ME list sits
// between `"mes": [` and `], "links": [`, one ME per `}, { "class": ` boundary (a string cannot hold it: JSON escapes its quotes).
// Any other shape, or a piece that does not parse (the boundary inside an ME: a nested object whose first key is "class"), is read
// the whole way as before: the view is the same by construction (qos_prov_test `mib_text`).
function mib_text_parts(txt) {
	if (type(txt) != 'string') return null;
	let a = index(txt, '"mes": ['), b = index(txt, '], "links": [');
	if (a < 0 || b < a + 7) return null;
	let head = null;
	try { head = json(substr(txt, 0, a) + '"mes": [ ]' + substr(txt, b + 1)); } catch (e) { return null; }
	if (type(head) != 'object') return null;
	let body = trim(substr(txt, a + 7, b + 1 - (a + 7))), items = [];
	if (length(body) >= 4) {
		items = split(substr(body, 2, length(body) - 4), '}, { "class": ');
		for (let k = 0, n = length(items); k < n; k++)
			items[k] = (k ? '{ "class": ' : '') + items[k] + (k < n - 1 ? '}' : '');
	}
	return { head, items };
}

function mib_from_doc_text(txt) {
	let whole = () => { let d = null; try { d = json(txt ?? ''); } catch (e) { d = null; } return mib_from_doc(d); };
	let p = mib_text_parts(txt);
	let m = p ? ((type(p.head.mib) == 'object') ? p.head.mib : p.head) : null;
	if (type(m) != 'object' || type(m.mes) != 'array') return whole();
	let v = null;
	try {
		v = view_of(m, (cb) => {
			for (let k = 0; k < length(p.items); k++) {
				let t = p.items[k], c = match(t, /^\{ "class": ([0-9]+),/);
				p.items[k] = null;                                // (each ME's text released once read)
				if (c && !WANT[c[1]]) continue;                    // a class never read here: not parsed (view_of skips it too)
				cb(json(t));                                       // (a text that does not parse throws: the whole way below)
			}
		});
	} catch (e) { v = null; }
	return v ?? whole();
}

// the retired text form (pon_watch "omci-mib: dump …"): the LAST dump in the text wins
function mib_from_text_dump(lines) {
	let v = view_new('text'), cur = null, cl = null, seen = false;
	for (let line in lines) {
		if (match(line, /^===== omci-mib: dump /)) { v = view_new('text'); seen = true; cur = null; continue; }
		let m = match(line, /^me ([0-9]+) 0x([0-9a-fA-F]+) /);
		if (m) {
			seen = true;
			cl = m[1]; cur = WANT[cl] ? '' + hex(m[2]) : null;
			if (cur != null) view_put(v, cl, cur, null);
			continue;
		}
		if (cur == null) continue;
		let a = match(line, /^ +attr ([0-9]+) .* = 0x([0-9a-fA-F]+)( \(-?[0-9]+\))?$/);
		if (a && length(a[2]) <= 8) view_put(v, cl, cur, a[1], hex(a[2]));
	}
	v.complete = seen && length(keys(v.me)) > 0;
	v.mib_sync = v.me['2']?.['0']?.a['1'] ?? null;
	v.tm_option = v.me['256']?.['0']?.a['4'] ?? null;
	return v;
}

// a logger MIB file (a tester's run-mib.scrubbed.txt): the LAST dump in it wins, in either of the forms the logger has written —
// since TASKS #523 (W746) the mib.json document itself, one JSON line under its "===== omci-ng mib.json (tool mib; …) =====" header
// (stripped of personal values without consent; every value this reads is classed diagnostic), and before that the retired text
// form (pon_watch "omci-mib: dump …"). TASKS #632 (a): until N1.2 only the text form was read, so every recording the logger
// wrote since #523 (the JSON form) gave qos_prov no MIB.
function mib_from_text(text) {
	let lines = split(text ?? '', '\n'), last_doc = -1, last_txt = -1;
	for (let k = 0; k < length(lines); k++) {
		if (substr(lines[k], 0, 16) == '{"schema":"omci-' && index(lines[k], '"tool":"mib"') > 0) last_doc = k;
		else if (match(lines[k], /^(===== omci-mib: dump |me [0-9]+ 0x)/)) last_txt = k;
	}
	if (last_doc > last_txt) {
		let d = null;
		try { d = json(lines[last_doc]); } catch (e) { d = null; }
		let v = mib_from_doc(d);
		v.source = 'log';
		if (d == null) v.error = 'mib:unreadable';
		return v;
	}
	return mib_from_text_dump(lines);
}

// omci_trace's text: OLT requests (down) paired with the ONU's answers (up) by TCI; Create / Set / Delete / MIB reset only
function trace_from_text(text) {
	let out = { events: [], reset_seq: null }, open = {}, seen = {};
	for (let line in split(text ?? '', '\n')) {
		let m = match(line, /^#([0-9]+) t=([0-9]+)s (down|up) [A-Z]+>[A-Z]+ tci=(0x[0-9a-f]+) (Create|Set|Delete|MIB reset) (request|response) class ([0-9]+)( \([^)]*\))? inst 0x([0-9a-f]+)(.*)$/);
		if (!m) continue;
		let seq = int(m[1]);
		if (seen[seq]) continue;                 // the logger's overlapping --since sections repeat records
		seen[seq] = true;
		if (m[3] == 'down' && m[6] == 'request') {
			let ev = { seq, t: int(m[2]), type: m[5], class: int(m[7]), inst: hex(m[9]), from: 'olt', result: null };
			push(out.events, ev);
			open[m[4]] = ev;
			if (m[5] == 'MIB reset') out.reset_seq = seq;
		}
		else if (m[3] == 'up' && m[6] == 'response' && open[m[4]]) {
			let r = match(m[10], / result ([0-9]+)/);
			if (r) open[m[4]].result = int(r[1]);
			delete open[m[4]];
		}
	}
	return out;
}

// a recording (trace_from_text) folded into a view: events after the last MIB reset, newest first per ME
function view_add_trace(v, tr) {
	if (type(tr) != 'object') return;
	v.recording = true;
	v.reset_seq = tr.reset_seq;
	v.recording_complete = tr.reset_seq != null;
	for (let ev in tr.events) {
		if (tr.reset_seq != null && ev.seq < tr.reset_seq) continue;
		let c = '' + ev.class, i = '' + ev.inst;
		if (!v.me[c]?.[i]) continue;
		unshift(v.me[c][i].hist, { seq: ev.seq, t: ev.t, type: ev.type, from: ev.from, result: ev.result });
	}
}

function a_of(v, c, i, n) { return v.me['' + c]?.['' + i]?.a['' + n]; }
// the newest accepted OLT message of a type on an ME: { seq, t } or null
function last_ev(v, c, i, types) {
	for (let h in v.me['' + c]?.['' + i]?.hist ?? [])
		if (types[h.type] && (h.result == null || h.result == 0) && h.from != 'onu') return { seq: h.seq, t: h.t };
	return null;
}
// the NEWEST accepted Create since the last MIB reset: a TD deleted and created again starts with nothing attached (its destroy
// @0x44240c clears every slot and leaves the meters at their last values — W764 §2.1)
function last_create(v, c, i) {
	let e = last_ev(v, c, i, { Create: true });
	return (e != null && (v.reset_seq == null || e.seq > v.reset_seq)) ? e : null;
}

// ---------------------------------------------------------------------------------------------------- the join
function same(a, b, keys_) {
	if (a == null || b == null) return false;
	for (let k in keys_) if (a[k] != b[k]) return false;
	return true;
}
const MK = [ 'cir', 'pir', 'cbs', 'pbs', 'mode', 'color_aware' ], SK = [ 'cir', 'pir', 'cbs', 'pbs', 'mode' ];

function prov_join(opts) {
	let v = opts.mib, hw = opts.qos_hw, iop = opts.iop_mask;
	let S = { version: VERSION, complete: false, source: null, tm_option: null, iop_mask: iop ?? null, iop_known: iop != null,
		  td_target: null, descriptors: [], objects: [], counts: null, errors: [] };
	if (type(v) != 'object' || !v.complete) {
		push(S.errors, v?.error ?? 'no_mib');
		S.source = { mib: v?.source ?? null, mib_built_s: v?.built_s ?? null, mib_sync: v?.mib_sync ?? null, hardware: false,
			     recording: false, recording_complete: null };
		S.counts = { descriptors: 0, uses: 0, applied: 0, objects: 0, from_omci: 0 };
		return S;
	}
	if (type(opts.trace) == 'object') view_add_trace(v, opts.trace);
	if (hw != null && type(hw) == 'object' && type(hw.qos_hw) == 'object') hw = hw.qos_hw;
	let have_hw = type(hw) == 'object' && type(hw.meters) == 'array' && type(hw.shapers) == 'array';
	if (hw != null && !have_hw) push(S.errors, 'qos_hw:shape');
	S.complete = true;
	S.source = { mib: v.source, mib_built_s: v.built_s, mib_sync: v.mib_sync, hardware: have_hw, recording: v.recording,
		     recording_complete: v.recording_complete };
	let tmo = v.tm_option;
	S.tm_option = tmo;
	S.td_target = tmo == 2 ? 'meter' : (tmo == 1 ? 'shaper' : (tmo == 0 ? 'none' : null));
	if (iop == null) push(S.errors, 'iop:unknown');

	// the hardware indices
	let gem_by_id = {}, meter_at = {}, shaper_at = {}, queue_at = {}, claimed = {};
	if (have_hw) {
		for (let g in hw.gem_ports ?? []) gem_by_id['' + g.id] = g;
		for (let m in hw.meters) meter_at['' + m.idx] = m;
		for (let s in hw.shapers) shaper_at['' + s.idx] = s;
		for (let q in hw.queues ?? []) queue_at['' + q.idx] = q;
	}

	// the traffic descriptors
	let tds = {};
	for (let i in sort(map(keys(v.me['280'] ?? {}), (x) => int(x)), (a, b) => a - b)) {
		let A = (n) => a_of(v, 280, i, n);
		let raw = { cir: A(1), pir: A(2), cbs: A(3), pbs: A(4), color_mode: A(5), meter_type: A(8) };
		let d = { inst: i, exists: true, cir: raw.cir ?? null, pir: raw.pir ?? null, cbs: raw.cbs ?? null, pbs: raw.pbs ?? null,
			  color_mode: raw.color_mode ?? null, ingress_color_marking: A(6) ?? null, egress_color_marking: A(7) ?? null,
			  meter_type: raw.meter_type ?? null, rate_scale: 1, accepted: false, reject: null,
			  created: last_create(v, 280, i), set: last_ev(v, 280, i, { Set: true }), uses: [] };
		if (raw.cir == null || raw.pir == null || raw.cbs == null || raw.pbs == null || raw.color_mode == null ||
		    raw.meter_type == null)
			d.reject = 'unreadable';
		else {
			let e = td_effective(raw, iop);
			d.rate_scale = e.scale;
			d.accepted = e.reject == null;
			d.reject = e.reject ?? null;
			d.eff = e;
		}
		tds['' + i] = d;
		push(S.descriptors, d);
	}

	function use_new(c, i, attr, dir, td_inst, gem_port) {
		return { class: c, inst: i, attr, dir, td: td_inst, gem_port, applied: 'yes', why_not: null, target: null, expect: null,
			 hw: null, match: null, candidates: [], order_known: false };
	}
	// a TD is applied only when it existed at the user ME's newest create / set (W764 §2.4)
	function order_check(u, c, i, d) {
		let tdc = d.created, uc = last_ev(v, c, i, { Create: true, Set: true });
		if (tdc != null && uc != null) {
			u.order_known = true;
			if (tdc.seq > uc.seq) { u.applied = 'no'; u.why_not = 'td_after_user'; }
		}
	}
	function expect_for(u, d, kind) {
		u.target = kind;
		if (u.applied != 'yes') return;
		u.expect = kind == 'meter' ? meter_readback(d.eff) : (kind == 'shaper' ? shaper_readback(d.eff) : null);
		if (u.expect == null) { u.applied = 'no'; u.why_not = 'driver_rejects'; }
	}
	// a pointer to no ME 280: a stub descriptor (exists false) so the page can still show who points where
	function td_of(t) {
		if (tds['' + t] == null) {
			let d = { inst: t, exists: false, cir: null, pir: null, cbs: null, pbs: null, color_mode: null,
				  ingress_color_marking: null, egress_color_marking: null, meter_type: null, rate_scale: 1, accepted: false,
				  reject: 'missing', created: null, set: null, uses: [] };
			tds['' + t] = d;
			push(S.descriptors, d);
		}
		return tds['' + t];
	}
	function gate(u, d) {
		if (!d.exists) { u.applied = 'no'; u.why_not = 'td_missing'; return false; }
		if (!d.accepted) { u.applied = 'no'; u.why_not = 'td_rejected'; return false; }
		return true;
	}
	let uses = [];

	// GEM port network CTPs (ME 268)
	for (let i in sort(map(keys(v.me['268'] ?? {}), (x) => int(x)), (a, b) => a - b)) {
		let port = a_of(v, 268, i, 1), dirn = a_of(v, 268, i, 3) ?? 0, us_td = a_of(v, 268, i, 5), ds_td = a_of(v, 268, i, 9);
		let us_pq = a_of(v, 268, i, 4);
		let g = have_hw ? gem_by_id['' + port] : null;
		if (us_td != null && us_td != 0 && us_td != 0xFFFF) {
			let d = td_of(us_td), u = use_new(268, i, 5, 'us', us_td, port);
			if (!(dirn & 1)) { u.applied = 'no'; u.why_not = 'direction'; }
			else if (tmo != 1 && tmo != 2) { u.applied = 'no'; u.why_not = tmo == null ? 'tm_option_unknown' : 'tm_option'; }
			else if (tmo == 1 && (us_pq == null || us_pq == 0 || us_pq == 0xFFFF)) { u.applied = 'no'; u.why_not = 'no_queue'; }
			else if (gate(u, d)) order_check(u, 268, i, d);
			expect_for(u, d, tmo == 1 ? 'shaper' : (tmo == 2 ? 'meter' : 'none'));
			if (have_hw && u.applied == 'yes') {
				if (g == null || g.us_valid != 1 || g.us == null) u.match = 'missing';
				else if (tmo == 2) {
					if (g.us.meter == null || !meter_at['' + g.us.meter]) u.match = 'missing';
					else { u.hw = { kind: 'meter', idx: g.us.meter, queue: null }; }
				}
				else {
					let q = queue_at['' + g.us.queue];
					if (q == null || q.shaper == null || !shaper_at['' + q.shaper]) u.match = 'missing';
					else u.hw = { kind: 'shaper', idx: q.shaper, queue: g.us.queue };
				}
			}
			push(uses, u); push(d.uses, u);
		}
		if (ds_td != null && ds_td != 0 && ds_td != 0xFFFF) {
			let d = td_of(ds_td), u = use_new(268, i, 9, 'ds', ds_td, port);
			if (!(dirn & 2)) { u.applied = 'no'; u.why_not = 'direction'; }
			else if (gate(u, d)) order_check(u, 268, i, d);
			expect_for(u, d, 'meter');
			if (have_hw && u.applied == 'yes') {
				if (g == null || g.ds_valid != 1 || g.ds == null || g.ds.meter == null || !meter_at['' + g.ds.meter])
					u.match = 'missing';
				else u.hw = { kind: 'meter', idx: g.ds.meter, queue: null };
			}
			push(uses, u); push(d.uses, u);
		}
	}
	// MAC bridge port configuration data (ME 47): attr 12 inbound -> ingress meter, attr 11 outbound -> egress meter
	for (let i in sort(map(keys(v.me['47'] ?? {}), (x) => int(x)), (a, b) => a - b)) {
		for (let p in [ [ 12, 'in' ], [ 11, 'out' ] ]) {
			let t = a_of(v, 47, i, p[0]);
			if (t == null || t == 0 || t == 0xFFFF) continue;
			let d = td_of(t), u = use_new(47, i, p[0], p[1], t, null);
			if (gate(u, d)) order_check(u, 47, i, d);
			expect_for(u, d, 'meter');
			push(uses, u); push(d.uses, u);
		}
	}

	// links named by the hardware first: exact (values agree) or topology (they do not)
	for (let u in uses) {
		if (u.hw == null) continue;
		let o = u.hw.kind == 'meter' ? meter_at['' + u.hw.idx] : shaper_at['' + u.hw.idx];
		u.match = same(o, u.expect, u.hw.kind == 'meter' ? MK : SK) ? 'exact' : 'differs';
		claimed[u.hw.kind + ':' + u.hw.idx] = true;
	}
	// every GEM row's meter is the GEM port's, whatever named it: a bridge-port limit is never one of them
	if (have_hw)
		for (let g in hw.gem_ports ?? []) {
			if (g.us?.meter != null) claimed['meter:' + g.us.meter] = true;
			if (g.ds?.meter != null) claimed['meter:' + g.ds.meter] = true;
		}
	// bridge-port meters (and any applied use the rows did not resolve): by predicted readback among the unclaimed meters
	let by_rate = {};
	for (let u in uses) {
		if (!have_hw || u.applied != 'yes' || u.hw != null || u.match == 'missing' || u.expect == null || u.target != 'meter')
			continue;
		let c = [];
		for (let m in hw.meters) if (!claimed['meter:' + m.idx] && same(m, u.expect, MK)) push(c, m.idx);
		if (length(c) == 0) { u.match = 'missing'; continue; }
		u.match = length(c) == 1 ? 'rate_only' : 'ambiguous';
		u.candidates = c;
		for (let idx in c) push(by_rate[idx] ??= [], u);
	}

	// the objects: every enabled shaper and meter the hardware holds, with its source
	if (have_hw) {
		let q_of_shaper = {}, gem_of_meter = {};
		for (let q in hw.queues ?? []) if (q.shaper != null) push(q_of_shaper['' + q.shaper] ??= [], q);
		for (let g in hw.gem_ports ?? []) {
			if (g.us?.meter != null) push(gem_of_meter['' + g.us.meter] ??= [], { port: g.id, dir: 'us' });
			if (g.ds?.meter != null) push(gem_of_meter['' + g.ds.meter] ??= [], { port: g.id, dir: 'ds' });
		}
		function obj(kind, x) {
			let o = { kind, idx: x.idx, cir: x.cir, pir: x.pir, cbs: x.cbs, pbs: x.pbs, mode: x.mode,
				  color_aware: kind == 'meter' ? x.color_aware : null, at_max: x.cir >= MAX_RATE && x.pir >= MAX_RATE,
				  where: null, source: 'none', td: null, td_alts: [], via: null, confidence: null };
			if (kind == 'shaper') {
				let qs = q_of_shaper['' + x.idx];
				o.where = { queue: qs ? qs[0].idx : null, tcont: qs ? qs[0].tcont : null, scheduler: x.scheduler,
					    input: x.input, gem_port: null, dir: null };
			}
			else {
				let gs = gem_of_meter['' + x.idx];
				o.where = gs ? { queue: null, tcont: null, scheduler: null, input: null, gem_port: gs[0].port, dir: gs[0].dir }
					     : null;
			}
			for (let u in uses) {
				if (u.hw == null || u.hw.kind != kind || u.hw.idx != x.idx) continue;
				o.source = 'omci'; o.td = u.td;
				o.via = { class: u.class, inst: u.inst, attr: u.attr, dir: u.dir, gem_port: u.gem_port };
				o.confidence = u.match == 'exact' ? 'exact' : 'topology';
			}
			if (o.source == 'none' && kind == 'meter' && by_rate['' + x.idx]) {
				let us_ = by_rate['' + x.idx];
				o.source = 'omci';
				o.td = us_[0].td;
				o.via = { class: us_[0].class, inst: us_[0].inst, attr: us_[0].attr, dir: us_[0].dir, gem_port: null };
				o.confidence = (length(us_) == 1 && us_[0].match == 'rate_only') ? 'rate' : 'ambiguous';
				for (let k = 1; k < length(us_); k++) push(o.td_alts, us_[k].td);
			}
			return o;
		}
		for (let s in hw.shapers) push(S.objects, obj('shaper', s));
		for (let m in hw.meters) push(S.objects, obj('meter', m));
	}

	for (let d in S.descriptors) delete d.eff;
	let applied = 0, from = 0;
	for (let u in uses) if (u.applied == 'yes') applied++;
	for (let o in S.objects) if (o.source == 'omci') from++;
	S.counts = { descriptors: length(S.descriptors), uses: length(uses), applied, objects: length(S.objects), from_omci: from };
	return S;
}

function document(section, pid, uptime_s) {
	return { schema: 'omci-ng/1', tool: 'qos_prov', version: 'omci-utils-ng qos_prov ' + VERSION, pid: pid ?? 0,
		 qos_prov: section, uptime_s: uptime_s ?? 0, updated_s: uptime_s ?? 0 };
}

// ---------------------------------------------------------------------------------------------------- text
const WHY = {
	direction: 'the GEM port does not carry that direction', tm_option: 'ONU-G traffic management option 0: no upstream limit is applied',
	tm_option_unknown: 'ONU-G traffic management option unknown', no_queue: 'no priority queue pointer',
	td_missing: 'the pointer names no traffic descriptor', td_rejected: 'omcid refused the descriptor (outside its limits)',
	td_after_user: 'the descriptor came AFTER this ME: omcid never applied it', driver_rejects: 'the driver refuses these values',
};
function rate_txt(b) { return b == null ? '?' : sprintf('%d B/s (%.1f Mbit/s)', b, b * 8 / 1e6); }
function text(S) {
	let o = [];
	push(o, sprintf('QoS provenance: MIB %s%s, hardware %s, recording %s', S.source?.mib ?? 'none',
		S.source?.mib_sync != null ? sprintf(' (data sync %d)', S.source.mib_sync) : '',
		S.source?.hardware ? 'read' : 'not read', S.source?.recording ? 'yes' : 'no'));
	if (!S.complete) { push(o, 'no MIB: ' + join(', ', S.errors)); return join('\n', o) + '\n'; }
	push(o, sprintf('ONU-G traffic management option %s -> an upstream traffic descriptor programs %s; IOP mask %s',
		S.tm_option ?? '?', S.td_target == 'meter' ? 'the GEM port\'s METER (policer)' :
		(S.td_target == 'shaper' ? 'the priority queue\'s SHAPER' : 'nothing'), S.iop_known ? sprintf('0x%x', S.iop_mask) : 'unknown'));
	if (!length(S.descriptors)) push(o, 'No traffic descriptor (ME 280) in the MIB: the OLT set no rate limit.');
	for (let d in S.descriptors) {
		if (!d.exists) {
			push(o, sprintf('Traffic descriptor %d: pointed at, but there is no such ME 280', d.inst));
			for (let u in d.uses) push(o, sprintf('  by ME %d 0x%04x attr %d', u.class, u.inst, u.attr));
			continue;
		}
		push(o, sprintf('Traffic descriptor %d: CIR %s, PIR %s, CBS %s B, PBS %s B, colour mode %s, meter type %s%s%s',
			d.inst, rate_txt(d.cir), rate_txt(d.pir), d.cbs ?? '?', d.pbs ?? '?', d.color_mode ?? '?', d.meter_type ?? '?',
			d.rate_scale != 1 ? sprintf(' (x%d: IOP 0x10)', d.rate_scale) : '', d.accepted ? '' : ' — REFUSED (' + d.reject + ')'));
		if (d.created) push(o, sprintf('  created by the OLT: record #%d at t=%ds%s', d.created.seq, d.created.t ?? -1,
			d.set ? sprintf(', last set #%d at t=%ds', d.set.seq, d.set.t ?? -1) : ''));
		if (!length(d.uses)) push(o, '  no GEM port or bridge port points at it');
		for (let u in d.uses) {
			let who = u.class == 268 ? sprintf('GEM port %s (ME 268 0x%04x attr %d, %s)', u.gem_port ?? '?', u.inst, u.attr,
							   u.dir == 'us' ? 'upstream' : 'downstream')
						 : sprintf('bridge port ME 47 0x%04x attr %d (%s)', u.inst, u.attr, u.dir == 'in' ? 'inbound' : 'outbound');
			if (u.applied != 'yes') { push(o, sprintf('  %s: NOT applied — %s', who, WHY[u.why_not] ?? u.why_not)); continue; }
			let e = u.expect;
			push(o, sprintf('  %s -> %s; the hardware should read CIR %s, PIR %s, CBS %d, PBS %d%s', who, u.target,
				rate_txt(e.cir), rate_txt(e.pir), e.cbs, e.pbs, u.hw ? sprintf(': %s %d (%s)', u.hw.kind, u.hw.idx, u.match)
				: (u.match ? ': ' + u.match + (length(u.candidates) ? ' ' + join(',', u.candidates) : '') : '')));
		}
	}
	if (S.source.hardware) {
		let n = { shaper: 0, meter: 0 }, f = { shaper: 0, meter: 0 };
		for (let x in S.objects) { n[x.kind]++; if (x.source == 'omci') f[x.kind]++; }
		push(o, sprintf('Hardware: %d enabled shapers (%d from an OLT limit), %d enabled meters (%d from an OLT limit)',
			n.shaper, f.shaper, n.meter, f.meter));
		for (let x in S.objects)
			if (x.source == 'omci')
				push(o, sprintf('  %s %d <- traffic descriptor %d via ME %d 0x%04x attr %d (%s)', x.kind, x.idx, x.td, x.via.class,
					x.via.inst, x.via.attr, x.confidence));
	}
	if (length(S.errors)) push(o, 'notes: ' + join(', ', S.errors));
	return join('\n', o) + '\n';
}

return { join: prov_join, document, text, mib_from_doc, mib_from_doc_text, mib_from_text, trace_from_text, meter_readback, shaper_readback,
	 meter_rate_rb, shaper_rate_rb, td_effective };
