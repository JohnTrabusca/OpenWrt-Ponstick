'use strict';
'require baseclass';
'require tools.gpon as gpon';
'require tools.pp_theme as ppt';

/*
 * pp_models — THE model chooser (W1225 §2, built by W1229): the operator's ONT model picked from the persona library, at the
 * two places that pick one — ONU Configuration's "What the OLT sees" (mode `choose`: it hands back the value of
 * gpon.onu.persona, which LuCI's footer saves: D39) and the Connection page's identity form (mode `fill`: it hands back a device,
 * whose name the form sends and whose label values it shows as placeholders — W1242; no Automatic / generic rows). The generic parts are gpon.js's (dialog, searchList,
 * pickButton, evidenceChips, foldText); this file holds only what is about models.
 *
 *   forget()           the next library() reads it again (a local profile was removed)
 *   library(persona)   -> Promise(library.json + makers | { error })   luci.gpon profile_library, fetched when a dialog first
 *                         opens (W1225 §2.9: not at every page load) and kept for the page's life, keyed by the library persona
 *                         names (its device / stack counts, the local profiles' names); an answer that failed is not kept
 *   models(lib, fill)  PURE -> rows   a row is a MODEL: the devices sharing vendor ID + equipment ID (its versions; a device with
 *                         no equipment ID, and every local profile, is its own row); title = the labels' common start cut at a
 *                         word, else the one label; fill: only devices with label values
 *   suggest(rows, ctx) PURE -> [{ row, why }]   at most 6: the equipment ID with the vendor ID, the equipment ID alone, the serial
 *                         number's family (persona.stack while chosen by the serial), the vendor ID alone; within a reason by
 *                         evidence, lines, title. ctx = { vid, eid, stack }
 *   search(rows, q)    PURE -> [{ row, score }]   every blank-separated token must match a field (folded text, or its letters
 *                         and digits only); a token scores 100 the equipment ID, 80 its start, 60 a word of the label or the vendor
 *                         ID, 50 a word of an operator, 20 any substring; + evidence (model 10, maker 6) + min(lines, 5); a
 *                         model's score is its best version's; ties by title
 *   open(o)            the dialog: o = { mode, value, ctx, persona, names, changes: { n, from }, typed: { k: v }, opener, stack, onUse(r) };
 *                         r = { value, device, clear, remove } (choose) | { device } (fill)
 * ⚠ LIMITATIONS: the library is the unit's library.json as rpcd hands it over (no page-side check of its fields); a model's title
 *   is the common start of its versions' labels (a library whose labels drift apart gets the first label); the ranking is one
 *   rule for every language (the texts searched are the library's, which are English); fill mode has no Automatic row, so a
 *   person who wants none of the models closes the dialog and types the values.
 */

let libCache = null;   /* { key, p } */

function libKey(persona) {
	const l = (persona && persona.library) || {};
	return [ l.devices, l.stacks ].concat((Array.isArray(l.local) ? l.local : []).map(function(x) { return x && x.name; })).join('|');
}

/* the next library() reads the library again (a local profile was removed) */
function forget() {
	libCache = null;
}

function library(persona) {
	const key = libKey(persona);
	if (libCache && libCache.key === key)
		return libCache.p;
	const p = L.resolveDefault(gpon.callProfileLibrary(), { error: 'unreadable' }).then(function(r) {
		const ok = r && Array.isArray(r.devices);
		if (!ok && libCache && libCache.p === p)
			libCache = null;
		return ok ? r : { error: (r && r.error) || 'unreadable' };
	});
	libCache = { key: key, p: p };
	return p;
}

/* MODELS-PURE BEGIN (luci_live_check.py's chooser half runs these on the SHIPPED library) */
const EV_RANK = { model: 0, maker: 1, provisional: 2 };

function devLabel(d) { return String((d && (d.label || d.name)) || ''); }

function makerOf(vid, makers) {
	const m = (vid && makers) ? makers[vid] : null;
	return (m && m.name) ? String(m.name) : vid ? String(vid) : null;
}

/* the labels' common start, cut at a word (a cut inside a word goes back to the last blank), its trailing dashes / brackets off */
function commonTitle(labels) {
	if (!labels.length)
		return '';
	let p = labels[0];
	labels.forEach(function(l) {
		let i = 0;
		while (i < p.length && i < l.length && p.charAt(i) === l.charAt(i))
			i++;
		p = p.slice(0, i);
	});
	const alnum = /[0-9A-Za-zÀ-￿]/;
	const midWord = p.length && alnum.test(p.charAt(p.length - 1)) &&
		labels.some(function(l) { return l.length > p.length && alnum.test(l.charAt(p.length)); });
	if (midWord)
		p = p.slice(0, Math.max(0, p.search(/\s\S*$/)));
	p = p.replace(/[\s—–\-(,:·]+$/, '');
	return (p.length >= 3) ? p : labels[0];
}

function evRank(d) { const r = EV_RANK[d && d.evidence]; return (r == null) ? 3 : r; }

/* the best version of a row: the strongest evidence, then the most lines */
function bestOf(devs) {
	return devs.slice().sort(function(a, b) { return evRank(a) - evRank(b) || (+b.lines || 0) - (+a.lines || 0); })[0];
}

/* what tells a row's versions apart: the label after the title, else the fields that differ (versions, operators) */
function versionText(row, d) {
	let t = devLabel(d);
	if (row.title && t.indexOf(row.title) === 0)
		t = t.slice(row.title.length);
	t = t.replace(/^[\s—–\-(,:·]+/, '');
	if (/^[^(]*\)$/.test(t))
		t = t.slice(0, -1);
	if (t)
		return t;
	const lv = function(x, k) { return String(((x.label_values || {})[k]) || ''); };
	const ops = function(x) { return (Array.isArray(x.operators) ? x.operators : []).join(', '); };
	const parts = [];
	[ 'ont_version', 'sw_version', 'sw_version2' ].forEach(function(k) {
		if (row.devices.some(function(o) { return lv(o, k) !== lv(d, k); }) && lv(d, k))
			parts.push(lv(d, k));
	});
	if (row.devices.some(function(o) { return ops(o) !== ops(d); }) && ops(d))
		parts.push(ops(d));
	return parts.join(' · ') || String(d.name);
}

function models(lib, fill) {
	const makers = (lib && lib.makers && typeof lib.makers === 'object') ? lib.makers : {};
	const rows = [], byKey = {};
	((lib && Array.isArray(lib.devices)) ? lib.devices : []).forEach(function(d) {
		if (!d || !d.name)
			return;
		const lv = (d.label_values && typeof d.label_values === 'object') ? d.label_values : null;
		if (fill && !lv)
			return;
		const eid = (!d.local && lv && lv.equipment_id) ? String(lv.equipment_id) : null;
		const vid = (lv && lv.vendor_id) ? String(lv.vendor_id) : null;
		const key = eid ? 'm:' + (vid || '') + '\u0001' + eid : 'd:' + d.name;
		let r = byKey[key];
		if (!r) {
			r = byKey[key] = { key: key, vid: vid, eid: eid, local: d.local === true, devices: [] };
			rows.push(r);
		}
		r.devices.push(d);
	});
	rows.forEach(function(r) {
		r.title = (r.devices.length > 1) ? commonTitle(r.devices.map(devLabel)) : devLabel(r.devices[0]);
		r.maker = r.local ? null : makerOf(r.vid, makers);
		r.best = bestOf(r.devices);
		r.lines = Math.max.apply(null, r.devices.map(function(d) { return +d.lines || 0; }));
		r.versions = (r.devices.length > 1) ? r.devices.map(function(d) { return { name: String(d.name), text: versionText(r, d) }; }) : null;
	});
	return rows;
}

function byStrength(a, b) {
	return evRank(a.best) - evRank(b.best) || b.lines - a.lines || a.title.localeCompare(b.title);
}

function eidHit(want, have) {
	return !!(want && have && (want === have || want.indexOf(have) === 0));
}

function suggest(rows, ctx) {
	const c = ctx || {}, vid = c.vid ? String(c.vid) : '', eid = c.eid ? String(c.eid) : '', stack = c.stack ? String(c.stack) : '';
	const out = [];
	rows.forEach(function(r) {
		if (r.local)
			return;
		let rank = 9;
		r.devices.forEach(function(d) {
			const lv = d.label_values || {};
			const dv = lv.vendor_id ? String(lv.vendor_id) : '', de = lv.equipment_id ? String(lv.equipment_id) : '';
			if (vid && dv === vid && eidHit(eid, de)) rank = Math.min(rank, 0);
			else if (eidHit(eid, de)) rank = Math.min(rank, 1);
			else if (stack && d.stack === stack) rank = Math.min(rank, 2);
			else if (vid && dv === vid) rank = Math.min(rank, 3);
		});
		if (rank < 9)
			out.push({ row: r, rank: rank });
	});
	out.sort(function(a, b) { return a.rank - b.rank || byStrength(a.row, b.row); });
	return out.slice(0, 6).map(function(x) { return { row: x.row, why: x.rank }; });
}

/* a row's searchable fields: [kind, text] — kind e (equipment ID), l (label words), v (vendor ID), o (operator), t (any text) */
function fieldsOf(r, makers) {
	const f = [];
	r.devices.forEach(function(d) {
		const lv = d.label_values || {};
		if (lv.equipment_id) f.push([ 'e', lv.equipment_id ]);
		if (lv.vendor_id) f.push([ 'v', lv.vendor_id ]);
		f.push([ 'l', devLabel(d) ]);
		(Array.isArray(d.operators) ? d.operators : []).forEach(function(op) { f.push([ 'o', op ]); });
		[ lv.ont_version, lv.sw_version, lv.sw_version2, d.oem, d.name ].forEach(function(x) { if (x) f.push([ 't', x ]); });
		const mk = makers && lv.vendor_id ? makers[lv.vendor_id] : null;
		if (mk && mk.name) f.push([ 'l', mk.name ]);
		if (mk && mk.aka) f.push([ 'l', mk.aka ]);
	});
	return f.map(function(x) {
		const k = gpon.foldText(x[1]);
		return { kind: x[0], text: k.text, tight: k.tight, words: k.text.split(/[^0-9a-zÀ-￿]+/).filter(function(w) { return w; }) };
	});
}

function tokenScore(tok, fields) {
	let best = 0;
	fields.forEach(function(f) {
		let s = 0;
		if (f.kind === 'e' && (f.text === tok.text || (tok.tight && f.tight === tok.tight))) s = 100;
		else if (f.kind === 'e' && (f.text.indexOf(tok.text) === 0 || (tok.tight && f.tight.indexOf(tok.tight) === 0))) s = 80;
		else if ((f.kind === 'l' || f.kind === 'v') && f.words.some(function(w) { return w === tok.text || (tok.tight && w === tok.tight); })) s = 60;
		else if (f.kind === 'o' && f.words.some(function(w) { return w === tok.text || (tok.tight && w === tok.tight); })) s = 50;
		else if (f.text.indexOf(tok.text) >= 0 || (tok.tight && f.tight.indexOf(tok.tight) >= 0)) s = 20;
		if (s > best)
			best = s;
	});
	return best;
}

function search(rows, q, makers) {
	const toks = String(q || '').split(/\s+/).filter(function(t) { return t; }).map(function(t) { return gpon.foldText(t); });
	if (!toks.length)
		return [];
	const out = [];
	rows.forEach(function(r) {
		let best = -1;
		r.devices.forEach(function(d) {
			const fields = fieldsOf({ devices: [ d ] }, makers);
			let sum = 0;
			for (let i = 0; i < toks.length; i++) {
				const s = tokenScore(toks[i], fields);
				if (!s)
					return;
				sum += s;
			}
			sum += (d.evidence === 'model') ? 10 : (d.evidence === 'maker') ? 6 : 0;
			sum += Math.min(+d.lines || 0, 5);
			if (sum > best)
				best = sum;
		});
		if (best >= 0)
			out.push({ row: r, score: best });
	});
	out.sort(function(a, b) { return b.score - a.score || a.row.title.localeCompare(b.row.title); });
	return out;
}
/* MODELS-PURE END */

function injectStyle() {
	ppt.css('pp-models', [
		'.ppm-row { display:flex; flex-direction:column; gap:.15em; min-width:0 }',
		'.ppm-l1 { display:flex; flex-wrap:wrap; gap:.3em .6em; align-items:center; justify-content:space-between }',
		'.ppm-title { font-weight:600; overflow-wrap:anywhere; min-width:0 }',
		'.ppm-l2 { font-size:88%; color:var(--pp-muted-fg, #666); overflow-wrap:anywhere }',
		'.ppm-why { font-style:italic }',
		/* (on a chosen / active row's tint the muted colour drops under 4.5:1 on a dark theme: the row's own text colour there) */
		'.gpa-sl-opt[aria-selected="true"] .ppm-l2, .gpa-sl-opt.gpa-sl-act .ppm-l2 { color:inherit }',
		'.ppm-detail { margin-top:.8em; padding:.75em .9em; border-radius:10px; border:1px solid var(--border-color-medium, rgba(127,127,127,.35)); ' +
			'background:transparent; background:color-mix(in srgb, var(--text-color-high, #000) 3%, transparent) }',
		'.ppm-detail h5 { margin:0 0 .35em; font-size:1.05em; overflow-wrap:anywhere }',
		'.ppm-detail p { margin:.35em 0; line-height:1.45 }',
		'.ppm-detail code { overflow-wrap:anywhere }',
		'.ppm-detail label.ppm-check { display:flex; gap:.5em; align-items:flex-start; margin:.4em 0; cursor:pointer }',
		'.ppm-detail label.ppm-check input { margin-top:.2em; flex:none }',
		'.ppm-ver { display:flex; flex-wrap:wrap; gap:.3em .6em; align-items:center; margin:.4em 0 }',
		'.ppm-ver select { max-width:100%; min-width:0 }',
		'.ppm-err { display:flex; flex-wrap:wrap; gap:.6em; align-items:center; margin:0 0 .6em }'
	], gpon.injectAssistStyle);
}

/* the label values in the field's notation: a value still holding a byte escape once its zero padding is cut is BYTES ("the
 * model's own"), the rule of the label fields' placeholders */
function valueText(v) {
	const s = String(v == null ? '' : v);
	return (/\\(x[0-9a-fA-F]{2}|0)/).test(s.replace(/(\\0)+$/, '')) ? _('the model\'s own') : s.replace(/(\\0)+$/, '');
}

const WHY = function(i) {
	return [ _('Matches the Vendor ID and Equipment ID'), _('Matches the Equipment ID'), _('Same maker as the serial number'),
		_('Same maker as the Vendor ID') ][i] || '';
};

function open(o) {
	injectStyle();
	o = o || {};
	const fill = o.mode === 'fill';
	const ctx = o.ctx || {};
	const pe = o.persona || null;
	const genText = (pe && pe.stack && pe.stack.maker) ? _('A generic %s ONT', 'the serial number\'s maker').format(String(pe.stack.maker))
		: _('A generic ONT of the serial number\'s maker');
	let lib = null, rows = [], makers = {}, failed = false;
	let sel = null;   /* { kind: auto | generic | row | name, row, value, version } */
	const detail = E('div', { 'class': 'ppm-detail', 'aria-live': 'polite' });
	const errBox = E('div');
	const useLabel = _('Use this model');
	let dlg = null, sl = null, clearBox = null, removeBox = null;
	const useBtn = function() { return dlg && dlg.node ? dlg.node.querySelector('.gpa-dlg-actions .ppm-use') : null; };
	const canUse = function() {
		if (!sel)
			return false;
		if (sel.kind === 'row' && sel.row.versions && !sel.version)
			return false;
		return true;
	};
	const sync = function() { const b = useBtn(); if (b) b.disabled = !canUse(); };
	const devOfSel = function() {
		if (!sel || sel.kind !== 'row')
			return null;
		return sel.row.versions ? (sel.row.devices.filter(function(d) { return d.name === sel.version; })[0] || null) : sel.row.devices[0];
	};
	const valueOfSel = function() {
		if (!sel) return null;
		if (sel.kind === 'auto') return '';
		if (sel.kind === 'generic') return 'generic';
		if (sel.kind === 'name') return sel.value;
		const d = devOfSel();
		return d ? String(d.name) : null;
	};
	const rowLine2 = function(r, why) {
		const ops = [];
		r.devices.forEach(function(d) { (Array.isArray(d.operators) ? d.operators : []).forEach(function(x) { if (ops.indexOf(x) < 0) ops.push(x); }); });
		const bits = [ r.vid, r.eid ].filter(function(x) { return x; }).concat(ops.slice(0, 3));
		if (r.versions)
			bits.push(N_(r.versions.length, '%d version', '%d versions').format(r.versions.length));
		return E('div', { 'class': 'ppm-l2' }, [ bits.join(' · ') ].concat((why != null) ? [ bits.length ? ' — ' : '', E('span', { 'class': 'ppm-why' }, [ WHY(why) ]) ] : []));
	};
	const badgesOf = function(r) {
		const d = r.best || {};
		return gpon.evidenceChips({ match: r.local ? null : d.evidence, lines: r.lines, local: r.local }, { quiet: true });
	};
	const textOf = function(nodes) { return nodes.map(function(n) { return n.textContent; }).join(', '); };
	const item = function(id, section, title, sub, badges, extra) {
		const node = E('div', { 'class': 'ppm-row' }, [ E('div', { 'class': 'ppm-l1' }, [ E('span', { 'class': 'ppm-title' }, [ title ]),
			badges && badges.length ? E('span', { 'class': 'gpa-chips' }, badges) : '' ]), sub || '' ]);
		return Object.assign({ id: id, section: section, node: node,
			name: [ section, title, badges ? textOf(badges) : '', sub ? sub.textContent : '' ].filter(function(x) { return x; }).join(', ') }, extra || {});
	};
	const rowItem = function(r, section, why) {
		return item('r:' + r.key, section, r.title, rowLine2(r, why), badgesOf(r), { kind: 'row', row: r });
	};
	const autoSub = function() {
		const d = (pe && pe.base && pe.base.by === 'identity' && pe.name) ? (pe.label || pe.name) : null;
		return d ? _('Picks %s from the Vendor ID and Equipment ID.').format(String(d)) : _('Picks the model from the Vendor ID and Equipment ID.');
	};
	const names = (Array.isArray(o.names) ? o.names : []).concat(o.value ? [ String(o.value) ] : []).filter(function(n, i, a) {
		return n && n !== 'auto' && n !== 'generic' && a.indexOf(n) === i; });
	const items = function(q, maker) {
		const out = [];
		const query = String(q || '').trim();
		if (failed || !lib) {
			/* no library: what needs none — Automatic, the generic ONT, the saved name, the names of the option's key form */
			const SN = _('Models (names only)');
			if (!fill) {
				out.push(item('auto', _('Suggested'), _('Automatic (recommended)'), E('div', { 'class': 'ppm-l2' }, [ autoSub() ]), null, { kind: 'auto' }));
				out.push(item('generic', _('Suggested'), genText, null, null, { kind: 'generic' }));
			}
			const qf = gpon.foldText(query);
			names.filter(function(n) { const f = gpon.foldText(n); return !query || f.text.indexOf(qf.text) >= 0 || (qf.tight && f.tight.indexOf(qf.tight) >= 0); })
				.forEach(function(n) { out.push(item('n:' + n, SN, n, null, null, { kind: 'name', value: n })); });
			return fill ? [] : out;
		}
		const SUG = _('Suggested'), LOC = _('Made on this module');
		if (query) {
			search(rows.filter(function(r) { return !maker || (maker === '\u0001local' ? r.local : r.maker === maker && !r.local); }), query, makers)
				.forEach(function(x) { out.push(rowItem(x.row, null, null)); });
			return out;
		}
		if (maker) {
			rows.filter(function(r) { return maker === '\u0001local' ? r.local : (r.maker === maker && !r.local); }).sort(byStrength)
				.forEach(function(r) { out.push(rowItem(r, null, null)); });
			return out;
		}
		if (!fill)
			out.push(item('auto', SUG, _('Automatic (recommended)'), E('div', { 'class': 'ppm-l2' }, [ autoSub() ]), null, { kind: 'auto' }));
		const sug = suggest(rows, ctx);
		const shown = {};
		sug.forEach(function(x) { shown[x.row.key] = true; out.push(rowItem(x.row, SUG, x.why)); });
		/* the saved choice, when no suggestion is it */
		const saved = String(o.value || '');
		if (saved && saved !== 'generic') {
			const r = rows.filter(function(x) { return x.devices.some(function(d) { return d.name === saved; }); })[0];
			if (r && !shown[r.key] && !r.local) {
				shown[r.key] = true;
				out.push(rowItem(r, SUG, null));
			}
		}
		if (!fill)
			out.push(item('generic', SUG, genText, E('div', { 'class': 'ppm-l2' }, [ _('Answers as the maker\'s ONTs do, with no model\'s own values.') ]), null, { kind: 'generic' }));
		rows.filter(function(r) { return r.local; }).forEach(function(r) { out.push(rowItem(r, LOC, null)); });
		return out;
	};
	const facts = function(d) {
		const kids = [];
		if (!d)
			return kids;
		const lv = d.label_values || null;
		if (lv) {
			const vals = [ lv.vendor_id, lv.equipment_id, lv.ont_version, lv.sw_version ].filter(function(x) { return x != null && x !== ''; }).map(valueText);
			if (vals.length)
				kids.push(E('p', {}, [ _('Sent to the OLT while the fields are empty:'), ' ', E('code', {}, [ vals.join(' · ') ]) ]));
		}
		const more = [];
		if (d.template === true)
			more.push(_('Has its own port layout.'));
		if (d.auto === true && lv && lv.vendor_id && lv.equipment_id)
			more.push(_('Automatic picks it for %s + %s.').format(String(lv.vendor_id), String(lv.equipment_id)));
		if (d.router_advice === true)
			more.push(_('Comes with settings for the router.'));
		if (more.length)
			kids.push(E('p', {}, [ more.join(' ') ]));
		if (d.local === true)
			kids.push(E('p', {}, [ _('Kept on this module. The OLT gets the values kept with it.') ]));
		if (d.evidence === 'provisional' && !(+d.lines > 0) && d.local !== true)
			kids.push(gpon.notice('warn', [ _('These values come from a public summary, not from a recording of this ONT on an OLT. Check them against the ONT before use.') ]));
		return kids;
	};
	const drawDetail = function() {
		const kids = [];
		clearBox = removeBox = null;
		if (!sel) {
			L.dom.content(detail, [ E('p', { 'class': 'gpa-muted' }, [ _('Choose a model to see what the OLT then receives.') ]) ]);
			return sync();
		}
		if (sel.kind === 'auto') {
			kids.push(E('h5', {}, [ _('Automatic (recommended)') ]), E('p', {}, [ autoSub() ]));
		}
		else if (sel.kind === 'generic') {
			kids.push(E('h5', {}, [ genText ]), E('p', {}, [ _('Answers as the maker\'s ONTs do, with no model\'s own values.') ]));
		}
		else if (sel.kind === 'name') {
			kids.push(E('h5', {}, [ sel.value ]));
		}
		else {
			const r = sel.row, d = devOfSel();
			kids.push(E('h5', {}, [ d ? devLabel(d) : r.title ]));
			const ch = gpon.evidenceChips({ match: r.local ? null : (d || r.best).evidence, lines: d ? +d.lines || 0 : r.lines, local: r.local });
			if (ch.length)
				kids.push(E('div', { 'class': 'gpa-chips' }, ch));
			if (r.versions) {
				const vs = E('select', { 'class': 'cbi-input-select', 'id': 'ppm-version' },
					[ E('option', { 'value': '' }, [ _('Choose a version') ]) ].concat(r.versions.map(function(v) {
						return E('option', { 'value': v.name }, [ v.text ]);
					})));
				vs.value = sel.version || '';
				vs.addEventListener('change', function() { sel.version = vs.value || null; drawDetail(); const f = document.getElementById('ppm-version'); if (f) f.focus(); });
				kids.push(E('div', { 'class': 'ppm-ver' }, [ E('label', { 'for': 'ppm-version' }, [ _('Version') ]), vs ]));
			}
			kids.push.apply(kids, facts(d));
		}
		/* choose mode: what a change of model takes along — each offered only when it applies */
		const val = valueOfSel();
		if (!fill && val != null && val !== String(o.value || '')) {
			const typed = o.typed || {};
			const d = devOfSel();
			const lv = (d && d.label_values) || {};
			const differs = Object.keys(typed).some(function(k) {
				return typed[k] !== '' && typed[k] != null && (sel.kind !== 'row' || lv[k] == null || String(lv[k]) !== String(typed[k]));
			});
			if (differs) {
				clearBox = E('input', { 'type': 'checkbox' });
				kids.push(E('label', { 'class': 'ppm-check' }, [ clearBox, E('span', {}, [ _('Clear the typed Vendor ID, Equipment ID and versions') ]) ]));
			}
			const ch = o.changes || {};
			if (ch.n > 0) {
				removeBox = E('input', { 'type': 'checkbox' });
				removeBox.checked = true;
				kids.push(E('label', { 'class': 'ppm-check' }, [ removeBox, E('span', {}, [
					N_(ch.n, 'Remove the %d change made for %s', 'Remove the %d changes made for %s').format(ch.n, String(ch.from || '')) ]) ]));
			}
		}
		L.dom.content(detail, kids);
		sync();
	};
	const use = function(d) {
		if (!canUse())
			return;
		const v = valueOfSel();
		const dev = devOfSel();
		d.close();
		if (o.onUse)
			o.onUse({ value: v, device: dev, clear: !!(clearBox && clearBox.checked), remove: !!(removeBox && removeBox.checked) });
	};
	const makerFilter = function() {
		const count = {}, nl = rows.filter(function(r) { return r.local; }).length;
		rows.forEach(function(r) { if (!r.local && r.maker) count[r.maker] = (count[r.maker] || 0) + 1; });
		const list = Object.keys(count).sort(function(a, b) { return count[b] - count[a] || a.localeCompare(b); });
		return { label: _('Maker'), value: '', options: [ [ '', _('All makers') ] ].concat(nl ? [ [ '\u0001local', _('Made on this module') + ' (' + nl + ')' ] ] : [],
			list.map(function(m) { return [ m, m + ' (' + count[m] + ')' ]; })) };
	};
	const build = function() {
		rows = models(lib, fill);
		makers = (lib && lib.makers) || {};
		const nmk = {};
		rows.forEach(function(r) { if (r.maker) nmk[r.maker] = true; });
		sl = gpon.searchList({
			label: _('The operator\'s ONT model'),
			placeholder: _('Maker, model, equipment ID or operator'),
			filter: failed ? null : makerFilter(),
			max: 50,
			items: items,
			empty: function(q) { return (fill && !String(q || '').trim()) ? _('No model is suggested for the values typed. Search, or choose a maker.')
				: fill ? _('No model matches. Type the values from the operator\'s ONT by hand.')
				: _('No model matches. Choose Automatic and type the Vendor ID and Equipment ID from the operator\'s ONT.'); },
			status: function(shown, total) {
				if (failed)
					return (total > shown) ? _('Showing %d of %d. Type more to narrow the list.').format(shown, total) : '';
				const q = sl && sl.input.value.trim(), mk = sl && sl.select && sl.select.value;
				if (!q && !mk)
					return _('%d models from %d makers. Search, or choose a maker.').format(rows.length, Object.keys(nmk).length);
				return (total > shown) ? _('Showing %d of %d. Type more to narrow the list.').format(shown, total)
					: N_(total, '%d model found.', '%d models found.').format(total);
			},
			onChoose: function(it, again) {
				const nv = { kind: it.kind, row: it.row || null, value: it.value || null, version: null };
				if (nv.kind === 'row' && nv.row.versions) {
					const saved = String(o.value || '');
					nv.version = nv.row.devices.some(function(d) { return d.name === saved; }) ? saved : null;
				}
				const same = again && sel && sel.kind === nv.kind && sel.row === nv.row && sel.value === nv.value;
				if (!same)
					sel = nv;
				drawDetail();
				if (again && canUse() && dlg)
					use(dlg);
			}
		});
		return sl;
	};
	const preselect = function() {
		const saved = String(o.value || '');
		if (fill && !saved)
			return;
		if (!saved) { sl.choose('auto'); return; }
		if (saved === 'generic') { sl.choose('generic'); return; }
		const r = rows.filter(function(x) { return x.devices.some(function(d) { return d.name === saved; }); })[0];
		if (r)
			sl.choose('r:' + r.key);
		else
			sl.choose('n:' + saved);
	};
	const body = E('div', { 'class': 'ppm' });
	const draw = function() {
		build();
		L.dom.content(errBox, failed ? E('div', { 'class': 'ppm-err' }, [ gpon.notice('warn', [ E('p', {}, [ _('The list of models cannot be read now.') ]) ]),
			E('button', { 'type': 'button', 'class': 'btn cbi-button cbi-button-neutral', 'click': function() {
				libCache = null;
				failed = false;
				sl.input.disabled = true;
				library(pe).then(function(r) { lib = (r && !r.error) ? r : null; failed = !lib; draw(); sl.input.focus(); });
			} }, [ _('Try again') ]) ]) : []);
		L.dom.content(body, [ errBox, sl.node, detail ]);
		sl.refresh();
		preselect();
		drawDetail();
	};
	dlg = gpon.dialog({ title: _('The operator\'s ONT model'), wide: true, stack: !!o.stack, opener: o.opener || null,
		body: [ body ],
		actions: [ { label: _('Cancel'), cancel: true },
			{ label: useLabel, cls: 'cbi-button-action important ppm-use', disabled: true, fn: function(d) { use(d); } } ] });
	L.dom.content(body, [ E('p', { 'class': 'spinning' }, [ _('Reading the list of models…') ]) ]);
	return library(pe).then(function(r) {
		lib = (r && !r.error) ? r : null;
		failed = !lib;
		if (!dlg.node || !dlg.node.isConnected || !body.isConnected)
			return dlg;
		draw();
		sl.input.focus();
		return dlg;
	});
}

return baseclass.extend({
	library: library,
	forget: forget,
	models: models,
	suggest: suggest,
	search: search,
	commonTitle: commonTitle,
	open: open
});
