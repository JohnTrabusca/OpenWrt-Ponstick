// SPDX-License-Identifier: GPL-2.0-only
// qp_drive.uc — qos_prov_test.py's library driver (TASKS #531, W764): ONE ucode process runs a list of jobs against qos_prov.uc,
// so the scenarios cost one qemu start, not one each.   ucode qp_drive.uc <qos_prov.uc> <jobs.json>   -> a JSON list on stdout
//   {op: "join", mib?: <mib.json document>, mib_text?: PATH, trace_text?: PATH, qos_hw?: <qos_hw document>, iop?: N}
//   {op: "rates", rates: [N…]}                       the oracle's rate conversions alone (meter, shaper)
//   {op: "readback", tds: [{cir pir cbs pbs color_mode meter_type}…], iop?: N}   omcid's acceptance + both readbacks
//   {op: "trace", path: PATH}                        the recording parser's summary
'use strict';
const fs = require('fs');
const QP = loadfile(ARGV[0])();
let jobs = json(fs.readfile(ARGV[1])), out = [];
for (let j in jobs) {
	if (j.op == 'join') {
		let view = j.mib_text != null ? QP.mib_from_text(fs.readfile(j.mib_text) ?? '') : QP.mib_from_doc(j.mib);
		let tr = j.trace_text != null ? QP.trace_from_text(fs.readfile(j.trace_text) ?? '') : null;
		push(out, QP.join({ mib: view, qos_hw: j.qos_hw, iop_mask: j.iop, trace: tr }));
	}
	else if (j.op == 'rates')
		push(out, { meter: map(j.rates, (r) => QP.meter_rate_rb(r)), shaper: map(j.rates, (r) => QP.shaper_rate_rb(r)) });
	else if (j.op == 'readback') {
		let eff = map(j.tds, (t) => QP.td_effective(t, j.iop));
		push(out, { eff, meter: map(eff, (e) => e.reject ? null : QP.meter_readback(e)),
			    shaper: map(eff, (e) => e.reject ? null : QP.shaper_readback(e)) });
	}
	else if (j.op == 'trace') {
		let t = QP.trace_from_text(fs.readfile(j.path) ?? '');
		push(out, { events: length(t.events), reset_seq: t.reset_seq,
			    c280: length(filter(t.events, (e) => e.class == 280)),
			    c268: length(filter(t.events, (e) => e.class == 268)) });
	}
	else if (j.op == 'mib_text_eq') {
		// TASKS #636 (W824): the text path == the object path, on the producer's own text (`%J` of the document, as mib.uc writes
		// it) and on text it was not written as (a pretty-printed document, a broken boundary): split = the one-ME-at-a-time path
		let t = j.raw ?? sprintf('%J', j.mib), a = QP.mib_from_doc(j.raw != null ? (() => { try { return json(j.raw); } catch (e) { return null; } })() : j.mib);
		let b = QP.mib_from_doc_text(t);
		push(out, { same: sprintf('%J', a) == sprintf('%J', b), split: index(t, '"mes": [') >= 0 && index(t, '], "links": [') > 0 });
	}
	else push(out, { error: 'op' });
}
print(sprintf('%J', out), '\n');
