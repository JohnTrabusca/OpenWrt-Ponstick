// SPDX-License-Identifier: GPL-2.0-only
// fake_bus.uc — the objects the Connection Assistant calls over ubus, as the assistant's tests play them (#658 F6 / F10, W910):
//   service   event (procd's config.change after a UCI fix: recorded only)
//   omci_ngd  live (the documents the test put in <root>/fake_bus/live.json and live_slow.json; none = no object answer)
// TASKS #672: omcid is no longer called — the assistant reads omcid's Service Map from its file, and the rules check, the rules
// load, the recipe run and the MIB reads it asked omcid for went with the rules language and the model.
// ONE implementation for both ways a test reaches them: loadfile(fake_bus.uc)() -> { answer(root, obj, method, args), conn(root) }
//   answer(...)      -> { st, r }
//   conn(root)       a connection object with call(obj, method, args) / error() — what rpcd hands the modules as opts.ubus
//                    (diag_driver.uc: hundreds of roots in one process)
//   fake_bus_srv.uc  publishes the same answers on a real ubusd (the CLI sandboxes: omci_assist opens its own connection)
// Every ACTION is appended to <root>/calls.log as `ubus call <object> <method> <args as compact JSON>` (the line the tests grep).
// LIMITS: a MODEL of the producers' replies — omci_ngd's live method is proven against the real daemon in omci_ngd's live_check /
// live_sbx (the assistant's reads).
'use strict';
const fs = require('fs');

function cj(v) {
	const t = type(v);
	if (t == 'array')
		return '[' + join(',', map(v, cj)) + ']';
	if (t == 'object')
		return '{' + join(',', map(keys(v), (k) => sprintf('%J', k) + ':' + cj(v[k]))) + '}';
	return sprintf('%J', v);
}

function rd(p) {
	const t = fs.readfile(p);
	if (t == null)
		return null;
	try { return json(t); } catch (e) { return 'unparseable'; }
}

function log(root, obj, method, args) {
	const f = fs.open(root + '/calls.log', 'a');
	if (f) {
		f.write(sprintf('ubus call %s %s %s\n', obj, method, cj(args ?? {})));
		f.close();
	}
}

// omci_ngd's `live` (STATUS_SCHEMA §34) over the test's documents: the newest FAST document always, the SLOW one when asked
function live(root, a) {
	const L = rd(root + '/fake_bus/live.json'), S = rd(root + '/fake_bus/live_slow.json');
	if (L == null && S == null)
		return null;
	const sec = (d, k) => (type(d) == 'object' && type(d[k]) == 'object') ? d[k] : {};
	const r = { ok: true, seq: sec(L, 'live').seq ?? 0, pid: (type(L) == 'object' ? L.pid : null) ?? (type(S) == 'object' ? S.pid : null),
		slow_seq: sec(S, 'live_slow').seq ?? 0, docs: [ (L != null) ? sprintf('%J', L) : null ] };
	if ((a.slow === true || a.slow === 1) && S != null)
		push(r.docs, sprintf('%J', S));
	return r;
}

// -> { st: the ubus status (0, or 4 = no such object / method), r: the reply or null (no data) }. The ACTIONS (procd's event)
// are appended to calls.log; the reads (live) are not — as bin/ubus recorded them
function answer(root, obj, method, args) {
	if (obj == 'omci_ngd' && method == 'live') { const r = live(root, args ?? {}); return { st: r ? 0 : 4, r: r }; }
	log(root, obj, method, args);
	if (obj == 'service' && method == 'event') return { st: 0, r: null };
	return { st: 4, r: null };
}

function conn(root) {
	let st = 0;
	return {
		call: (obj, method, args) => {
			const a = answer(root, obj, method, args);
			st = a.st;
			return a.r;
		},
		error: () => st,
		disconnect: () => true,
	};
}

return { answer: answer, conn: conn, cj: cj };
