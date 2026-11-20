// SPDX-License-Identifier: GPL-2.0-only
// fake_ngd_ubus.uc — a scripted stand-in for the ucode `ubus` module, answering omci_ngd's object (STATUS_SCHEMA §34) for
// live_check.py rpc (W900, TASKS #657 C1 / C3): the plugin's LIVE block is run with its `require('ubus')` replaced by
// `loadfile(<this file>)()(<case dir>)`, so every case has its own daemon model, read from <case dir>/ngd.json:
//
//   { "status": 3|4 (optional: every call fails with it — 3 no such method = an omci_ngd before W895, 4 no object),
//     "pid": 7, "tier": "fast", "period_ms": 1000, "inv_seq": 3,
//     "fast": [seq, n], "slow": [seq, n] | null, "page": [fast page, slow page] (default [64, 192]),
//     "pid_after": [k, pid] (calls after the k-th `live` answer come from another daemon), "more_forever": true (every `live`
//     reply says more), "inv_doc": text, "events_doc": text, "now_s": the documents' updated_s (default 2) }
//
// No <case dir>/ngd.json = no ubusd (connect answers null). Every call is appended to <case dir>/calls.jsonl {m, args}.
// The `live` window is ngd_live.c ngd_live_window (no cursor or since ≥ seq − 1 = the newest only; else from since + 1, at most
// a page, oldest first; `more` = newer samples remain); a sample q holds t = 1000 q and m[id j] = 10 q + j (live_check.py's
// mkdoc). LIMITS: the window and the reply's shape are a MODEL of the daemon's (its own proof: live_sbx.py lv_api / lv_rpcd);
// no document cut to fit 64 KiB.
'use strict';

import { readfile, open } from 'fs';

const IDS = [ 'cpu.util_pm', 'mem.avail_kb', 'pon.state' ];

// compact JSON, as omci_ngd renders (ucode's %J puts spaces in; the plugin reads a document's seq by its compact text)
function cj(v) {
	const t = type(v);
	if (t == 'array')
		return '[' + join(',', map(v, cj)) + ']';
	if (t == 'object')
		return '{' + join(',', map(keys(v), (k) => sprintf('%J', k) + ':' + cj(v[k]))) + '}';
	return sprintf('%J', v);
}

return function(dir) {
	const S = (() => { const t = readfile(dir + '/ngd.json'); return t ? json(t) : null; })();
	let last = 0, nlive = 0;

	function log(m, args) {
		const f = open(dir + '/calls.jsonl', 'a');
		if (f) {
			f.write(sprintf('%J\n', { m, args }));
			f.close();
		}
	}

	function doc(tool, pid, first, cnt, seq_empty, tier, period) {
		const q = [];
		for (let i = 0; i < cnt; i++)
			push(q, first + i);
		const m = {};
		for (let j = 0; j < length(IDS); j++)
			m[IDS[j]] = map(q, (x) => x * 10 + j);
		const sec = { seq: cnt ? first + cnt - 1 : seq_empty, ring: (tool == 'live_slow') ? 'slow' : 'fast', tier, period_ms: period,
			inv_seq: S.inv_seq ?? 3, cost: { max_us: 1, mean_us: 1, ticks: 1 }, t: map(q, (x) => 1000 * x), m,
			peak: { id: [ 'gem.1.tx_kbps' ], v: [ 93512 ], t_ms: [ 123456 ], win_ms: [ 1000 ] } };
		const d = { schema: 'omci-ng/1', tool, version: 't', pid };
		d[tool] = sec;
		d.uptime_s = 1;
		d.updated_s = S.now_s ?? 2;               // (the daemon renders at the call: its clock's now)
		return cj(d) + '\n';
	}

	// -> [first, cnt, more] (ngd_live_window)
	function window(R, have, since, page) {
		const seq = R[0], n = R[1];
		if (!n)
			return [ seq + 1, 0, false ];
		const oldest = seq - n + 1;
		let first;
		if (!have || since >= seq - 1)
			first = seq;
		else
			first = (since + 1 < oldest) ? oldest : since + 1;
		let cnt = seq - first + 1;
		if (cnt > page)
			cnt = page;
		return [ first, cnt, first + cnt - 1 != seq ];
	}

	function live(a) {
		nlive++;
		const pid = (S.pid_after && nlive > S.pid_after[0]) ? S.pid_after[1] : (S.pid ?? 7);
		const pg = S.page ?? [ 64, 192 ];
		const F = S.fast ?? [ 0, 0 ];
		const tier = S.tier ?? 'fast', period = S.period_ms ?? 1000;
		const have = a.since != null, since = have ? ((a.since < 0) ? 0 : a.since) : 0;
		const w = window(F, have, since, pg[0]);
		const r = { ok: true, seq: F[0], pid, tier, period_ms: period, inv_seq: S.inv_seq ?? 3, slow_seq: S.slow ? S.slow[0] : 0,
			docs: [ doc('live', pid, w[0], w[1], F[0], tier, period) ] };
		let more = w[2], smore = false;
		if ((a.slow === true || a.slow === 1) && S.slow && S.slow[1]) {
			const ss = (a.slow_since != null) ? ((a.slow_since < 0) ? 0 : a.slow_since) : 0;
			const v = window(S.slow, true, ss, pg[1]);
			push(r.docs, doc('live_slow', pid, v[0], v[1], S.slow[0], 'slow', 60000));
			smore = v[2];
		}
		r.more = more || S.more_forever === true;
		if (a.slow === true || a.slow === 1)
			r.slow_more = smore;
		return r;
	}

	function call(obj, method, args) {
		log(method, args);
		if (obj != 'omci_ngd' || S.status) {
			last = (obj != 'omci_ngd') ? 4 : S.status;
			return null;
		}
		last = 0;
		if (method == 'live')
			return live(args ?? {});
		if (method == 'inventory') {
			if (args && args.inv_seq === (S.inv_seq ?? 3))
				return { ok: true, inv_seq: S.inv_seq ?? 3, unchanged: true };
			return { ok: true, inv_seq: S.inv_seq ?? 3, doc: S.inv_doc };
		}
		if (method == 'events')
			return { ok: true, seq: 1, doc: S.events_doc };
		last = 3;
		return null;
	}

	return {
		connect: function(path, timeout) {
			return S ? { call, error: function() { return last; }, disconnect: function() { return true; } } : null;
		}
	};
};
