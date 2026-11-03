// SPDX-License-Identifier: GPL-2.0-only
// fixes.uc — the Connection Assistant's fixes: apply / undo one finding's fix (P3, TASKS #486). Contract: port_scoping/
// isp_compat/DESIGN_COMPAT_ASSISTANT.md §4.4-§4.5; notes, safety and tests: port_scoping/isp_compat/IMPL_P3_ASSIST.md §5.
//
// Installed as /usr/share/omci-ng/assist/fixes.uc next to diagnose.uc (loaded from this file's own directory).
// `loadfile(path)()` returns:
//   apply(id, opts)   the fix of the CURRENT finding <id> (the diagnosis is run again, or opts.doc is used). TASKS #672:
//                     every fix is a SETTING change (the rules language, its assistant rules files and the per-OLT memory
//                     are deleted, W970 §1.5):
//                     uci    -> the previous values are recorded in /etc/omci-ng/assistant.state (0600), then set,
//                               committed and announced exactly as LuCI's Save & Apply does: rpcd's `uci apply` commits
//                               and calls procd's `service event {type: config.change, data: {package}}` (rpcd uci.c
//                               rpc_uci_apply_config -> rpc_uci_trigger_event, DATA) — the procd triggers of
//                               /etc/init.d/{config_onu,monitor,omci_ngd,gpon} then run as after a Save.
//                     ask    -> the same as uci, with the values the user typed (opts.values), each judged by THE option
//                               validator (key_check below: the module's registry, which LuCI's fields read too).
//                               Every value equal to the one stored (a serial number entered again) -> `unchanged`: a
//                               success, nothing written, recorded or counted — also when the ask is applied already
//                               (other values: already-applied, undo first).
//                     tier 2 -> an attempt: counted in the state file; the 2nd within 24 h warns, the 3rd is refused
//                               unless opts.i_understand (design §4.4: Movistar blacklists after 3).
//                     tier 2 with fix.counts_attempts false (nothing reaches the provider) is not counted as an attempt;
//                     nor is one the OLT cannot see (O1): the attempt rule below (line_state / olt_sees / attempt_apply /
//                     attempt_undo), the ONE copy the agent API calls too.
//                     (TASKS #672: a finding with several alternative fixes — `fixes[]`, `choice`, switching — went with the
//                     VLAN split and the emulated items; every finding offers one fix.)
//   undo(id, opts)    restores exactly what apply changed: every UCI option back to its recorded previous value (absent stays
//                     absent). Refused when the user changed an option since (opts.force overrides). A tier-2 undo is
//                     recorded as an attempt, never refused.
//   explain(id, doc)  the finding and what its fix would change, for `omci_assist explain`.
// opts: { root, values: {option: text}, i_understand, force, doc, trace, no_trace, ubus } (ubus: the caller's
//         connection — rpcd's —, else this process opens its own)
// Every result: { ok, id, code, error?, warning?, … } — `code` is stable (CODES.md "fix results"); `error` is English, and
// EVERY refusal (ok false) carries one, never empty (the page has nothing else to show; assist_test.py group `refusals`).
// ⛔ A credential value (ploam_password, LOID, LOID password) is never printed, logged or returned: only its NAME.
'use strict';

const fs = require('fs');
const uci = require('uci');
const DIR = sourcepath(0, true);
const D = loadfile(DIR + '/diagnose.uc')();

const CREDENTIAL = { ploam_password: true, omci_lpwd: true, omci_loid: true, nPassword: true };

const DAY_S = 86400;
const ATTEMPT_WARN = 2, ATTEMPT_REFUSE = 3;        // the 2nd warns, the 3rd within 24 h is refused

function shown(opt, v) {
	return CREDENTIAL[opt] ? '(hidden)' : v;
}

// ---------------------------------------------------------------------------------------------- plumbing
function sh(cmd, secs) {
	const p = fs.popen(sprintf('timeout %d sh -c %s', secs ?? 10, D.shellquote(cmd)), 'r');
	if (!p)
		return { rc: -1, out: '' };
	const out = p.read('all') ?? '';
	return { rc: p.close(), out: out };
}

// THE OPTION VALIDATOR (W1023: gpon_keys.c gk_check over the registry's format table — the ONE validator of config_onu's bring-up
// and apply, LuCI's fields (through the forms `config_onu keys` prints) and the agent API; `config_onu key_check` is its door for
// a writer that is not C). W1026: the assistant's asks are judged here too — the copy of the checks this file carried (VALIDATE)
// had drifted from the module (the PVID refused VLAN 0, a serial's vendor code had to be letters). Every [cfg, sec, opt, value]
// goes in ONE batch, KEY=VALUE lines on stdin (never argv: a credential), so a related option given in the batch (ploam_password's
// format) is judged with it. -> { refused: { 'cfg.sec.opt': why }, unknown: { … }, error } — `unknown` = an option without a row
// in the registry; `error` = the validator could not run. A credential's value is never in a reason (gk_check names it only).
function key_check(P, pairs) {
	const out = { refused: {}, unknown: {}, error: null }, lines = [];
	for (let p in pairs) {
		const k = p[0] + '.' + p[1] + '.' + p[2], v = (p[3] == null) ? '' : (type(p[3]) == 'array') ? join(',', p[3]) : '' + p[3];
		if (index(v, '\n') >= 0) {
			out.refused[k] = 'a value holds a line break';
			continue;
		}
		push(lines, k + '=' + v + '\n');
	}
	if (!length(lines))
		return out;
	const dir = fs.mkdtemp(P.tmp + '/omci_keys.XXXXXX');
	if (!dir) {
		out.error = 'no temporary directory for the option validator';
		return out;
	}
	const batch = dir + '/batch';
	fs.writefile(batch, join('', lines));
	fs.chmod(batch, 0600);
	const r = sh(sprintf('%s key_check <%s', D.shellquote(P.config_onu), D.shellquote(batch)), 30);
	fs.unlink(batch);
	fs.rmdir(dir);
	if (r.rc != 0 && r.rc != 1) {
		out.error = sprintf('the option validator could not run (config_onu key_check, exit %d)', r.rc);
		return out;
	}
	for (let l in split(r.out, '\n')) {
		const f = split(l, '\t');
		if (length(f) >= 3 && (f[0] == 'refused' || f[0] == 'unknown'))
			out[f[0]][f[1]] = join('\t', slice(f, 2));
	}
	return out;
}

// an ask's typed values ([opt, value] in gpon.onu) through key_check: the PLOAM password is typed in its TEXT notation (spaces and
// symbols included; ploam_in_notation stores it in the unit's), so the batch names that format. -> null, or { option, error }
function ask_refusal(P, vals) {
	const pairs = map(vals, (x) => [ 'gpon', 'onu', x[0], x[1] ]);
	if (length(filter(vals, (x) => x[0] == 'ploam_password')))
		unshift(pairs, [ 'gpon', 'onu', 'ploam_password_fmt', 'text' ]);
	const r = key_check(P, pairs);
	if (r.error)
		return { option: null, error: r.error };
	for (let x in vals) {
		const k = 'gpon.onu.' + x[0];
		if (r.refused[k])
			return { option: x[0], error: r.refused[k] };
		if (r.unknown[k])
			return { option: x[0], error: k + ': not an option the module knows' };
	}
	return null;
}

function logline(P, msg) {
	if (fs.stat(P.logger))
		sh(sprintf('%s -t omci_assist %s', D.shellquote(P.logger), D.shellquote(msg)), 3);
}

// omcid and procd over ubus (#658 W903 F10, W910): the process's ONE connection (diagnose.uc bus: the caller's — rpcd's opts.ubus,
// taken by every entry point below with bus_use — or one of the program's own). No `sh` + `ubus` CLI: procd's config.change
// event after a UCI fix.
function bus_use(opts) {
	D.bus_use(opts);
}
// -> { reply, status } (status 0 = answered; a reply null with status 0 = an answer without data, e.g. procd's event)
function bus_call(P, obj, method, args) {
	const c = D.bus(P);
	if (!c)
		return { reply: null, status: -1 };
	const r = c.call(obj, method, args ?? {});
	return { reply: r, status: (r == null) ? (c.error(true) ?? 0) : 0 };
}

function mkdir_p(path) {
	let cur = '';
	for (let part in split(path, '/')) {
		if (part == '') continue;
		cur += '/' + part;
		if (!fs.stat(cur))
			fs.mkdir(cur, 0755);
	}
	return fs.stat(path) != null;
}

// one assistant action at a time (the page and the CLI can both call): an atomic mkdir, taken over after 60 s
function lock(P) {
	mkdir_p(P.run);
	for (let i = 0; i < 50; i++) {
		if (fs.mkdir(P.lock, 0700))
			return true;
		const st = fs.stat(P.lock);
		if (st && time() - st.mtime > 60) {
			fs.rmdir(P.lock);
			continue;
		}
		sleep(100);
	}
	return false;
}

function unlock(P) {
	fs.rmdir(P.lock);
}

function write_atomic(path, text, mode) {
	const tmp = sprintf('%s.tmp.%d', path, time());
	const f = fs.open(tmp, 'w');
	if (!f)
		return false;
	fs.chmod(tmp, mode);
	const n = f.write(text);
	f.close();
	if (n != length(text) || !fs.rename(tmp, path)) {
		fs.unlink(tmp);
		return false;
	}
	return true;
}

// an attempt inside the last 24 h; a time AFTER now (the clock jumped back, no NTP yet) counts too — the safe side
// E5: the uptime (CLOCK_MONOTONIC s, the recording's clock) as an integer, or null
function up_now(P) {
	const u = D.read_uptime(P);
	return (u == null) ? null : int(u);
}

function in_window(t, now) {
	return type(t) == 'int' && (t > now || now - t < DAY_S);
}

function state_save(P, st) {
	st.version = 1;
	// keep the attempts of the last 24 h and never more than 20
	st.attempts = slice(filter(st.attempts, (a) => in_window(a.time_s, time())), -20);
	return mkdir_p(substr(P.state, 0, rindex(P.state, '/'))) && write_atomic(P.state, sprintf('%J\n', st), 0600);
}

function attempts_24h(st) {
	const now = time();
	return length(filter(st.attempts, (a) => in_window(a.time_s, now)));
}

// THE ATTEMPT RULE — ONE copy: the assistant's tier-2 fixes (apply_locked, undo_locked) and the agent API's trials and actions
// (agent.uc) call these (W1024). A re-registration counts against an operator's failed-attempt limit only when the OLT can SEE
// it: not in O1, where the module has no downstream sync and sends nothing upstream (an ONU transmits only once the OLT has given
// it the upstream overhead, G.984.3's activation; W1022 41: a credential trial in O1 spent 2 of the 3 daily attempts on nothing).
// An apply the OLT did not see is marked on its own record (rec.apply_uncounted) and counted at its undo when the line has come
// back by then (the OLT then saw that identity). A line state that cannot be read counts (the safe side).
// the line as the monitor reports it (its document, while its writer runs): { ploam, los }, null = not known
function line_state(P) {
	const m = D.readjson(P.monitor);
	const mon = (type(m) == 'object' && D.alive(P, m.pid) && type(m.monitor) == 'object') ? m.monitor : null;
	return { ploam: (mon && type(mon.ploam) == 'object' && type(mon.ploam.state) == 'int') ? mon.ploam.state : null,
		los: (mon && type(mon.optic) == 'object' && type(mon.optic.los) == 'bool') ? mon.optic.los : null };
}

function olt_sees(line) {
	return line.ploam == null || line.ploam != 1;
}

// an apply (or an action) that re-registers: pushed on st.attempts when the OLT sees it (true), else rec.apply_uncounted = true
function attempt_apply(P, st, id, rec) {
	if (olt_sees(line_state(P))) {
		push(st.attempts, { time_s: time(), id: id, what: 'apply' });
		return true;
	}
	if (rec)
		rec.apply_uncounted = true;
	return false;
}

// the undo of such a change: counted when the OLT sees it, after the apply it did not see (true = something was counted)
function attempt_undo(P, st, id, rec) {
	if (!olt_sees(line_state(P)))
		return false;
	if (rec && rec.apply_uncounted) {
		push(st.attempts, { time_s: time(), id: id, what: 'apply' });
		rec.apply_uncounted = false;
	}
	push(st.attempts, { time_s: time(), id: id, what: 'undo' });
	return true;
}

// ---------------------------------------------------------------------------------------------- uci
function uci_cursor(P) {
	// a private delta directory: only OUR changes are committed, never a change someone left uncommitted in /tmp/.uci
	const dd = fs.mkdtemp(P.tmp + '/omci_assist_uci.XXXXXX');
	return { c: uci.cursor(P.uci_dir, dd), dd: dd };
}

function uci_done(cu) {
	for (let e in (fs.lsdir(cu.dd) ?? []))
		fs.unlink(cu.dd + '/' + e);
	fs.rmdir(cu.dd);
}

function uci_get(c, cfg, sec, opt) {
	const v = c.get(cfg, sec, opt);
	return (type(v) == 'array') ? join(' ', v) : v;
}

// the typed (text) password in the notation the unit already stores it in (gpon.onu.ploam_password_fmt): hex = the same 10
// bytes as 20 hex digits (the text padded with 0x00) — so an ask never changes the notation option, and undo puts back
// exactly the value it replaced
function ploam_in_notation(P, v) {
	const cu = uci_cursor(P);
	const f = uci_get(cu.c, 'gpon', 'onu', 'ploam_password_fmt');
	uci_done(cu);
	if (f != 'hex')
		return v;
	let h = '';
	for (let i = 0; i < 10; i++)
		h += sprintf('%02x', i < length(v) ? ord(v, i) : 0);
	return h;
}

// set every [cfg, sec, opt, value] (null = delete), commit each package, then the config.change event per package
function uci_write(P, changes) {
	const cu = uci_cursor(P);
	const pkgs = {};
	let ok = true;
	for (let ch in changes) {
		if (ch[3] == null)
			cu.c.delete(ch[0], ch[1], ch[2]);
		else if (!cu.c.set(ch[0], ch[1], ch[2], ch[3]))
			ok = false;
		pkgs[ch[0]] = true;
	}
	for (let p in keys(pkgs))
		if (!cu.c.commit(p))
			ok = false;
	uci_done(cu);
	if (!ok)
		return { ok: false, error: 'a uci set or commit failed' };
	let ev = 0;
	for (let p in sort(keys(pkgs)))
		if (bus_call(P, 'service', 'event', { type: 'config.change', data: { package: p } }).status == 0)
			ev++;
	return { ok: true, announced: ev == length(keys(pkgs)) };
}

// true when every [cfg, sec, opt, value] already holds that value (a value equal to the stored one is no change)
function unchanged(P, pairs) {
	const cu = uci_cursor(P);
	let same = true;
	for (let p in pairs)
		if (uci_get(cu.c, p[0], p[1], p[2]) !== p[3])
			same = false;
	uci_done(cu);
	return same;
}

// the typed values of an ask (opts.values) against an applied ask's record: at least one, each an option the record set,
// valid, and (in the unit's notation) equal to the value the unit holds now
function same_values(P, rec, vals) {
	const mine = {};
	for (let c in (rec.uci ?? []))
		mine[c[2]] = c;
	const pairs = [], typed = [];
	for (let k, v in (vals ?? {})) {
		if (v == null || v === '')
			continue;
		if (!mine[k] || type(v) != 'string')
			return false;
		push(typed, [ k, v ]);
		push(pairs, [ mine[k][0], mine[k][1], k, (k == 'ploam_password') ? ploam_in_notation(P, v) : v ]);
	}
	return length(pairs) > 0 && ask_refusal(P, typed) == null && unchanged(P, pairs);
}

// ---------------------------------------------------------------------------------------------- apply / undo
// a refusal: `error` is the English reason, never empty (CODES.md §6 — the page shows it; assist_test.py group `refusals`)
function refuse(id, code, error, extra) {
	const r = { ok: false, id: id, code: code, error: error };
	for (let k in (extra ?? {})) r[k] = extra[k];
	return r;
}

function find(doc, id) {
	for (let f in doc.findings)
		if (f.id == id)
			return f;
	return null;
}

function apply_uci(P, st, id, f, fix, pairs, opts) {
	const cu = uci_cursor(P);
	const changes = [];
	for (let p in pairs)
		push(changes, [ p[0], p[1], p[2], uci_get(cu.c, p[0], p[1], p[2]), p[3] ]);
	uci_done(cu);
	const rec = { code: f.code, kind: fix.kind, tier: fix.tier, time_s: time(), mode: 'apply', uci: changes,
		effect: fix.effect ?? 'live', up_s: up_now(P) };
	if (fix.counts_attempts === false)
		rec.counts_attempts = false;
	if (opts.apply_uncounted)
		rec.apply_uncounted = true;                 // (the attempt rule: the OLT did not see this apply; its undo counts it)
	// the record (with the previous values) is on disk BEFORE the first write: a crash leaves an undoable state
	st.fixes[id] = rec;
	if (!state_save(P, st))
		return refuse(id, 'write-failed', 'cannot write ' + P.state);
	const w = uci_write(P, map(changes, (c) => [ c[0], c[1], c[2], c[4] ]));
	if (!w.ok) {
		// back to what was there before this apply
		uci_write(P, map(changes, (c) => [ c[0], c[1], c[2], c[3] ]));
		delete st.fixes[id];
		state_save(P, st);
		return refuse(id, 'write-failed', 'cannot write /etc/config/' + changes[0][0]);
	}
	logline(P, sprintf('fix %s applied: %s', id, join(', ', map(changes, (c) => sprintf('%s.%s.%s', c[0], c[1], c[2])))));
	return { ok: true, id: id, code: 'applied', mode: 'apply', announced: w.announced, effect: rec.effect,
		changes: map(changes, (c) => ({ option: sprintf('%s.%s.%s', c[0], c[1], c[2]), from: shown(c[2], c[3]), to: shown(c[2], c[4]) })) };
}

function apply_locked(P, id, opts) {
	bus_use(opts);
	const st = D.read_state(P);
	const rec = st.fixes[id];
	// W_sn_same: an applied ask fix given again exactly the values the unit holds is no change (a success); other values
	// still need an undo first
	if (rec && rec.kind == 'ask' && same_values(P, rec, opts.values))
		return { ok: true, id: id, code: 'unchanged', mode: 'apply', effect: null, changes: [], tier: rec.tier,
			attempts_24h: attempts_24h(st) };
	if (rec)
		return refuse(id, 'already-applied', 'this fix is already applied; undo it first');
	const doc = opts.doc ?? D.run({ root: P.root, service_map: opts.service_map, trace: opts.trace, no_trace: opts.no_trace });
	const f = find(doc, id);
	if (!f)
		return refuse(id, 'unknown-id', 'no current finding has this id');
	const fix = f.fix;
	if (fix.kind == 'none')
		return refuse(id, 'no-fix', 'this finding has no fix to apply');
	let pairs = null, warning = null;
	if (fix.kind == 'ask') {
		pairs = [];
		const typed = [];
		const vals = opts.values ?? {};
		const optional = {};
		for (let k in (fix.optional ?? [])) optional[k] = true;
		// fix.preset (E1, AF4): the fields a preset carries besides the asked ones — optional, never asked
		for (let k in (fix.preset ?? [])) optional[k] = true;
		let swver = false;
		for (let k in [ ...fix.ask, ...(fix.preset ?? []) ]) {
			const v = vals[k];
			if ((v == null || v === '') && optional[k])
				continue;                           // an optional field left empty: not changed
			if (type(v) != 'string' || v == '')
				return refuse(id, 'needs-values', sprintf('this fix needs a value for %s', k), { ask: fix.ask });
			push(typed, [ k, v ]);
			push(pairs, [ 'gpon', 'onu', k, (k == 'ploam_password') ? ploam_in_notation(P, v) : v ]);
			// P5 item 3: the software version is sent only with "Custom Software Version" on (the image's rule); the same
			// switch for image 1's (E1)
			if (k == 'omcid_version' || k == 'omcid_version2')
				swver = true;
		}
		// every typed value through THE option validator, in one batch (the first refused one, in the ask's order, is named)
		const bad = length(typed) ? ask_refusal(P, typed) : null;
		if (bad)
			return bad.option ? refuse(id, 'bad-value', bad.error, { option: bad.option }) : refuse(id, 'internal', bad.error);
		if (swver)
			push(pairs, [ 'gpon', 'onu', 'mod_omcid', '1' ]);
		// W_sn_same (2026-10-15): every value the person typed is the one the unit already holds (a serial number entered
		// again): nothing is written, no attempt is counted (the provider sees nothing), nothing is recorded to undo
		if (length(pairs) && unchanged(P, pairs))
			return { ok: true, id: id, code: 'unchanged', mode: 'apply', effect: null, changes: [], tier: fix.tier,
				attempts_24h: attempts_24h(st) };
	}
	else if (fix.kind == 'uci') {
		pairs = fix.uci;
		if (!length(pairs))
			return refuse(id, 'no-fix', 'nothing to change');
	}
	else
		return refuse(id, 'bad-fix', 'unknown fix kind ' + fix.kind);
	// tier 2: identity / re-ranging. Every apply is an attempt the provider sees — unless the fix says nothing reaches the
	// provider (counts_attempts false: reg.power_stepping)
	const n = attempts_24h(st);
	const rereg = fix.tier == 2 && fix.counts_attempts !== false;
	// (the attempt rule above: counted only where the OLT sees it — then the limit applies)
	const counted = rereg && olt_sees(line_state(P));
	if (counted) {
		if (n + 1 >= ATTEMPT_REFUSE && !opts.i_understand)
			return refuse(id, 'attempt-limit', sprintf('this would be attempt %d within 24 hours; some operators block a line after 3. Confirm with --i-understand', n + 1),
				{ attempts_24h: n });
		if (n + 1 >= ATTEMPT_WARN)
			warning = sprintf('attempt %d within 24 hours: some operators block a line after 3 failed attempts', n + 1);
	}
	const mark = {};
	const pushed = rereg && attempt_apply(P, st, id, mark);
	const res = apply_uci(P, st, id, f, fix, pairs, { ...opts, apply_uncounted: !!mark.apply_uncounted });
	if (!res.ok && pushed) {
		// nothing reached the provider: the attempt is taken back
		const s2 = D.read_state(P);
		s2.attempts = filter(s2.attempts, (a) => !(a.id == id && a.what == 'apply' && a.time_s == st.attempts[length(st.attempts) - 1].time_s));
		state_save(P, s2);
	}
	res.tier = fix.tier;
	res.attempts_24h = attempts_24h(D.read_state(P));
	if (warning && res.ok)
		res.warning = warning;
	return res;
}

function undo_locked(P, id, opts) {
	bus_use(opts);
	const st = D.read_state(P);
	const rec = st.fixes[id];
	if (!rec)
		return refuse(id, 'not-applied', 'this fix is not applied');
	let warning = null;
	if (rec.tier == 2 && rec.counts_attempts !== false) {
		const n = attempts_24h(st);
		if (attempt_undo(P, st, id, rec) && attempts_24h(st) >= ATTEMPT_WARN)
			warning = sprintf('attempt %d within 24 hours: some operators block a line after 3 failed attempts', attempts_24h(st));
	}
	const cu = uci_cursor(P);
	const changed = [];
	for (let c in rec.uci)
		if (uci_get(cu.c, c[0], c[1], c[2]) != c[4])
			push(changed, sprintf('%s.%s.%s', c[0], c[1], c[2]));
	uci_done(cu);
	if (length(changed) && !opts.force)
		return refuse(id, 'changed-since', sprintf('changed since the fix was applied: %s (use --force to restore anyway)', join(', ', changed)),
			{ options: changed });
	const w = uci_write(P, map(rec.uci, (c) => [ c[0], c[1], c[2], c[3] ]));
	if (!w.ok)
		return refuse(id, 'write-failed', 'cannot write /etc/config/' + rec.uci[0][0]);
	delete st.fixes[id];
	state_save(P, st);
	logline(P, sprintf('fix %s undone: %s', id, join(', ', map(rec.uci, (c) => sprintf('%s.%s.%s', c[0], c[1], c[2])))));
	return { ok: true, id: id, code: 'undone', announced: w.announced, effect: rec.effect, warning: warning,
		changes: map(rec.uci, (c) => ({ option: sprintf('%s.%s.%s', c[0], c[1], c[2]), from: shown(c[2], c[4]), to: shown(c[2], c[3]) })) };
}

function apply(id, opts) {
	opts = opts ?? {};
	bus_use(opts);
	const P = D.paths(opts.root ?? getenv('OMCI_ASSIST_ROOT') ?? '');
	if (type(id) != 'string' || !match(id, /^[a-z0-9_.-]{1,44}$/))
		return refuse(id, 'bad-id', 'not a finding id');
	if (!lock(P))
		return refuse(id, 'busy', 'another assistant action is running');
	let res = null;
	try {
		res = apply_locked(P, id, opts);
	} catch (e) {
		res = refuse(id, 'internal', 'the assistant failed: ' + e.message);
	}
	unlock(P);
	return res;
}

function undo(id, opts) {
	opts = opts ?? {};
	bus_use(opts);
	const P = D.paths(opts.root ?? getenv('OMCI_ASSIST_ROOT') ?? '');
	if (type(id) != 'string' || !match(id, /^[a-z0-9_.-]{1,44}$/))
		return refuse(id, 'bad-id', 'not a finding id');
	if (!lock(P))
		return refuse(id, 'busy', 'another assistant action is running');
	let res = null;
	try {
		res = undo_locked(P, id, opts);
	} catch (e) {
		res = refuse(id, 'internal', 'the assistant failed: ' + e.message);
	}
	unlock(P);
	return res;
}

function explain(id, doc) {
	const f = find(doc, id);
	if (!f)
		return null;
	const fix = f.fix;
	const out = { finding: f, changes: [] };
	const uci_text = (p) => (p[3] == null) ? sprintf('delete %s.%s.%s', p[0], p[1], p[2])
		: sprintf('set %s.%s.%s = %s', p[0], p[1], p[2], shown(p[2], p[3]));
	if (fix.kind == 'uci')
		for (let p in fix.uci)
			push(out.changes, uci_text(p));
	else if (fix.kind == 'ask') {
		for (let k in fix.ask) {
			push(out.changes, sprintf('set gpon.onu.%s = <value>%s', k, index(fix.optional ?? [], k) >= 0 ? ' (optional)' : ''));
			if (k == 'omcid_version')
				push(out.changes, 'set gpon.onu.mod_omcid = 1 (with a software version)');
		}
		for (let k in (fix.preset ?? []))
			push(out.changes, sprintf('set gpon.onu.%s = <the preset\'s value> (only from a preset that carries it)', k));
	}
	return out;
}

// the API (omci_assist, luci.gpon's assist_apply / assist_undo, the tests)
return { apply: apply, undo: undo, explain: explain, key_check: key_check, D: D, lock: lock, unlock: unlock, state_save: state_save,
	write_atomic: write_atomic, mkdir_p: mkdir_p, logline: logline, bus_use: bus_use, bus_call: bus_call, uci_write: uci_write,
	shown: shown, CREDENTIAL: CREDENTIAL, ATTEMPT_WARN: ATTEMPT_WARN, ATTEMPT_REFUSE: ATTEMPT_REFUSE,
	// the agent API (src/agent/agent.uc) acts through the same rails
	uci_cursor: uci_cursor, uci_done: uci_done, attempts_24h: attempts_24h,
	// the attempt rule (one copy, above)
	line_state: line_state, olt_sees: olt_sees, attempt_apply: attempt_apply, attempt_undo: attempt_undo };
