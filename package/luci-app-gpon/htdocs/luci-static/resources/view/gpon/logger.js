'use strict';
'require view';
'require dom';
'require poll';
'require ui';
'require fs';
'require form';
'require tools.gpon as gpon';

'require rpc';

/*
 * PON Logger — the page for pon_watch, the fibre-day PON diagnostics logger (package gpon-pon-watch; W427, 2026-09-24).
 *
 * Every value comes from ONE backend call, luci.gpon logger_status, which returns the daemon's own state file
 * (/var/run/pon_watch.json, rewritten atomically every tick) plus what the daemon cannot know about itself: is it alive,
 * does it start at boot, the archive on disk, free RAM. The READINESS verdict is the daemon's (pon_watch.c readiness(),
 * from port_scoping/FIBRE_DAY_RUNBOOK.md: 5 min of fibre-dark baseline; ready 20 min after first light once O5 is seen,
 * or 5 min after first light if it never is). This page only turns it into words and a countdown.
 * All times are UPTIMES: on a fibre day the unit's wall clock is often still 1970.
 *
 * LAYOUT (2026-10-28, the logger + AI agent redesign, user: "too much text and people will not read"): a hero with the readiness
 * verdict and the downloads, the capture's four moments as a stepper (dark baseline, first light, O5, ready), then two cards — the
 * Logger (run / stop, start at boot, the personal-data consent) and AI agent access (TASKS #669: the switch, the prompt to paste into
 * a CLI agent, an open trial with Keep / Undo now, the last actions) — and two disclosures (every reading; how it works). The
 * explanations live in tooltips.
 *
 * Controls: start / stop now · start at boot (the rc.d link; the backend also clears the pon_watch.main.enabled=0 master
 * switch when you start or enable, because that switch refuses even a manual start) · download the report — by default
 * re-packed first (SIGUSR1, then wait for the daemon's pack counter to move) so what you download is current. The
 * download is cgi-io's, and the ACL grants exactly one file: /tmp/pon_report.tgz.
 * Personal data (D12, TASKS #453): the "Include personal data" checkbox is the user's explicit consent — off by default.
 * D39 (user, 2026-10-18; W816): it is a SETTING (pon_watch.main.collect_personal), so it is a LuCI form field saved by LuCI's
 * own footer — Save stages it, Save & Apply commits it with the rollback timer, and the logger's procd trigger
 * (pon_watch.init reload_service) restarts a RUNNING logger with it; a stopped one stays stopped and, when consent is
 * withdrawn, has its report re-packed without the runs recorded with it.
 * Off, the logger masks MACs, IPs and host names before anything is written (pon_watch.c pd_mask()); on or off it strips the
 * credentials — the serial past its vendor code, the PLOAM password, the LOID and its password (cred_mask(), DECISIONS D38).
 * Start / Stop, start at boot (the rc.d link, which LuCI's own System → Startup also switches at once) and the downloads stay
 * buttons: actions, not settings.
 */

/* the agent card's backend (TASKS #669): `page` answers even while the API is off; confirm / revert are actions */
/* TASKS #710: the OMCI recording's downloads (moved from the Connection page: everything that leaves the module is downloaded here) */
const callTrace = rpc.declare({ object: 'luci.gpon', method: 'trace_get', params: [ 'format', 'last', 'mask' ] });
const callPcap = rpc.declare({ object: 'luci.gpon', method: 'trace_pcap' });
const callAgentPage = rpc.declare({ object: 'omci.agent', method: 'page', params: [ 'address', 'last' ] });
const callAgentConfirm = rpc.declare({ object: 'omci.agent', method: 'confirm', params: [ 'args' ] });
const callAgentRevert = rpc.declare({ object: 'omci.agent', method: 'revert', params: [ 'args' ] });

/* a rendered LuCI form's checkboxes drawn as the page's switches (gpon.switchCtl's look); the input stays LuCI's, so the footer
 * saves it as before (D39) */
function asSwitches(node) {
	node.querySelectorAll('.cbi-value-field').forEach(function(f) {
		if (f.querySelector('input[type="checkbox"]'))
			f.classList.add('gpa-switch');
	});
	return node;
}

function selectText(node) {
	const rg = document.createRange();
	rg.selectNodeContents(node);
	const sel = window.getSelection();
	sel.removeAllRanges();
	sel.addRange(rg);
}

/* the page's own layout: the two cards side by side on a wide screen, stacked on a phone; theme colours from the gpa- tokens */
let loggerStyled = false;
function injectLoggerStyle() {
	if (loggerStyled)
		return;
	loggerStyled = true;
	document.head.appendChild(E('style', {}, [ [
		'.gpl .gpl-steps { margin:1em 0 }',
		'.gpl .gpl-cards { display:grid; grid-template-columns:repeat(auto-fit, minmax(19em, 1fr)); gap:1em; margin:1em 0 }',
		'.gpl .gpl-card .cbi-section, .gpl .gpl-card .cbi-map { margin:0; padding:0; border:0; box-shadow:none; background:none }',
		'.gpl .gpl-dl { display:flex; flex-wrap:wrap; gap:.5em; margin-top:.6em }',
		/* a LuCI form field (the consent, the agent switch) laid out like the page's own switches: the control, then its label */
		'.gpl .gpl-card .cbi-value { display:flex; align-items:center; justify-content:flex-start; gap:.6em; padding:.45em 0; margin:0; border:0 }',
		'.gpl .gpl-card .cbi-value > * { flex:0 0 auto }',
		'.gpl .gpl-card .gpa-switch label { display:none !important }',
		/* footstrap (and themes like it) hide the checkbox and draw a box on its label: the switch IS the input here */
		'.gpl .gpl-card .gpa-switch input[type="checkbox"] { position:relative !important; opacity:1 !important; visibility:visible !important; display:inline-block !important; width:44px !important; height:24px !important; flex:0 0 auto }',
		'.gpl .gpl-card .cbi-value-title { width:auto !important; float:none !important; padding:0 !important; margin:0; text-align:left !important; font-weight:600; order:2 }',
		'.gpl .gpl-card .cbi-value-field { width:auto !important; float:none !important; padding:0 !important; margin:0 !important; order:1 }',
		'.gpl .gpl-card .cbi-value-description { display:none }',
		'.gpl .gpl-row { display:flex; flex-wrap:wrap; gap:.6em; align-items:center; margin:.55em 0 }',
		'.gpl .gpl-row-top { justify-content:space-between }',
		'.gpl .gpl-muted { opacity:.75; margin:.4em 0 }',
		'.gpl .gpl-prompt { white-space:pre-wrap; word-break:break-word; font-size:.86em; line-height:1.45; padding:.7em .85em; margin:.4em 0 .8em; border-radius:calc(var(--fs-radius-base, 12px) * 8 / 12); border:1px solid var(--border-color-medium, rgba(127,127,127,.35)); background:var(--background-color-low, rgba(127,127,127,.08)); max-height:24em; overflow:auto }',
		'.gpl .gpl-list { margin:.3em 0 .3em 1.2em; padding:0 } .gpl .gpl-list li { margin:.2em 0 }',
		'.gpl .gpl-privacy { display:flex; align-items:center; gap:.35em; flex-wrap:wrap; margin:.3em 0 .9em }',
		'.gpl .gpa-details { margin:.8em 0 }'
	].join('\n') ]));
}

function fmtDur(s) {
	if (s == null || isNaN(s) || s < 0)
		return _('unknown');
	s = Math.round(s);
	if (s < 60)
		return _('%d s').format(s);
	if (s < 3600)
		return _('%d min %02d s').format(Math.floor(s / 60), s % 60);
	return _('%d h %02d min').format(Math.floor(s / 3600), Math.floor(s / 60) % 60);
}

function fmtKB(kb) {
	if (kb == null || isNaN(kb))
		return _('unknown');
	return (kb >= 1024) ? '%.1f MB'.format(kb / 1024) : '%d KB'.format(kb);
}

function badge(cls, text) {
	return E('span', { 'class': 'gpon-badge ' + cls }, [ text ]);
}

/* the readiness verdict -> [badge class, badge text, sentence] */
function verdictText(st, now) {
	const left = (st.ready_at_up >= 0) ? st.ready_at_up - now : null;
	switch (st.state) {
	case 'starting':
		return [ '', _('Starting'), _('The first snapshot is being taken.') ];
	case 'baseline':
		if (st.dark_since_up < 0)
			return [ 'warn', _('Waiting for a PON reading'),
				_('The ONU is neither dark (O1) nor lit yet, or the driver did not answer. The baseline clock starts at the first O1 reading.') ];
		return [ 'warn', _('Recording the dark baseline'),
			_('%s of the 5-minute fibre-dark baseline recorded. Keep the fibre unplugged until it is complete.').format(fmtDur(now - st.dark_since_up)) ];
	case 'wait_fibre':
		if (st.baseline_kept === 0)
			return [ 'err', _('Baseline lost, waiting for fibre'),
				_('The dark baseline was recorded, then deleted. Stop and start the logger with the fibre unplugged to record it again.') ];
		return [ 'warn', _('Baseline complete, waiting for fibre'),
			_('The dark baseline is recorded. Plug in the fibre now: the capture is ready 20 minutes after the ONU first receives light (5 minutes if it never reaches O5).') ];
	case 'ranging':
		return [ 'warn', _('Fibre lit, not yet in O5'),
			_('Light seen %s ago. If the ONU does not reach O5, the capture is complete in %s; if it does, 20 minutes after first light.').format(fmtDur(now - st.light_up), fmtDur(left)) ];
	case 'no_o5':
		return [ 'ok', _('Ready (O5 not reached)'),
			_('The ONU saw light but did not reach O5 within 5 minutes. Waiting longer adds nothing: download the report.') ];
	case 'o5_settling':
		return [ 'warn', _('In service, collecting'),
			_('O5 reached. The capture is ready in %s (20 minutes after first light).').format(fmtDur(left)) ];
	case 'ready':
		return [ 'ok', _('Ready'),
			_('O5 reached and 20 minutes have passed since first light. Download the report.') ];
	}
	return [ '', _('N/A'), '' ];
}

return view.extend({
	load: function() {
		return Promise.all([
			L.resolveDefault(gpon.callLoggerStatus(), {}),
			L.resolveDefault(callAgentPage(window.location.hostname, 5), null)
		]);
	},

	/* ---------------------------------------------------------------- status rows */
	statusRows: function(r) {
		const st = r.status || null, now = +r.now_up || 0, rows = [];

		rows.push([ _('Logger'),
			E('span', {}, [
				(r.running && this.stopping) ? badge('warn', _('Stopping: packing the report…'))
					: r.running ? badge('ok', _('Running')) : badge('err', _('Stopped')), ' ',
				r.boot_enabled ? _('starts at boot') : _('does not start at boot'),
				(!r.uci_enabled) ? E('em', {}, [ ' — ', _('switched off in its configuration (pon_watch.main.enabled = 0)') ]) : ''
			]),
			_('Running = the logger process is alive now. "Starts at boot" = it is enabled in the init system (System → Startup shows the same switch).') ]);

		if (!r.installed) {
			rows.push([ _('Capture'), badge('err', _('Not installed')), null ]);
			return rows;
		}
		if (!st) {
			rows.push([ _('Capture'), _('No state yet: the logger has not run since boot.'), null ]);
			return rows;
		}

		const v = verdictText(st, now);
		rows.push([ _('Capture'),
			E('span', {}, [ badge(v[0], v[1]), ' ', v[2], st.stale ? E('em', {}, [ ' ', _('(last state before the logger stopped)') ]) : '' ]),
			_('Whether the log holds enough to diagnose a fibre attempt. Ready = 5 minutes of fibre-dark baseline, then 20 minutes after the ONU first receives light if it reaches O5 (5 minutes if it does not). These are the decision points of the project\'s fibre-day procedure.') ]);

		const left = (st.ready_at_up >= 0) ? Math.max(0, st.ready_at_up - now) : null;
		rows.push([ _('Time until ready'),
			st.ready ? _('none, it is ready') :
			st.stale ? _('the logger is stopped: start it to continue the capture') :
			(left != null) ? fmtDur(left) :
			(st.baseline_at_up >= 0 && now < st.baseline_at_up) ? _('baseline complete in %s, then it waits for the fibre').format(fmtDur(st.baseline_at_up - now)) :
			_('starts when the fibre is plugged in'),
			_('Counts down from the event that decides it (first light). Before the fibre is plugged in there is no countdown: the dark baseline is complete after 5 minutes and then the log waits for light.') ]);

		const dk = [];
		/* W854: "recorded" and "still in the log" are two facts — baseline_kept 0 = recorded, then deleted (baseline_lost says why) */
		const lost = st.dark_ok && st.baseline_kept === 0;
		const okBadge = function() { return lost ? badge('err', _('lost')) : badge('ok', _('complete')); };
		if (st.light_up >= 0)
			dk.push(st.dark_ok ? okBadge() : badge('warn', _('missing')), ' ',
				_('%s of dark recorded before first light (5 min needed).').format(fmtDur(st.dark_before_s)));
		else if (st.dark_since_up >= 0)
			dk.push(st.dark_ok ? okBadge() : badge('warn', _('recording')), ' ',
				_('%s of dark so far.').format(fmtDur(now - st.dark_since_up)));
		else
			dk.push(_('not started'));
		if (lost)
			dk.push(E('br'), E('em', {}, [ st.baseline_lost === 'memory' ? _('It was recorded, then deleted because the module ran out of memory. Download the report now if you need it, then stop and start the logger with the fibre unplugged to record it again.')
				: st.baseline_lost === 'cap' ? _('It was recorded, then deleted to keep the log within its size limit.')
				: _('It was recorded, then deleted from the log by hand.') ]));
		if (st.light_up >= 0 && !st.dark_ok)
			dk.push(E('br'), E('em', {}, [ _('The fibre was already lit when logging started, or was plugged in too soon. For a baseline: unplug the fibre, stop and start the logger, wait 5 minutes, plug it in.') ]));
		rows.push([ _('Dark baseline'), E('span', {}, dk),
			_('Readings with the fibre unplugged (ONU in O1). Without them, every reading taken on fibre has two possible causes and cannot be attributed.') ]);

		rows.push([ _('PON state now'),
			E('span', {}, [ (st.ploam >= 0) ? gpon.ponBadge(st.ploam) : badge('', _('N/A')), ' ', st.lit ? _('light') : ((st.ploam == 1) ? _('dark') : '') ]),
			_('The ONU activation state in the latest snapshot. Light is judged from the PLOAM state and downstream sync, not from the LOS flag.') ]);

		if (st.light_up >= 0) {
			const tl = [ _('first light %s ago').format(fmtDur(now - st.light_up)) ];
			if (st.o5_first_up >= 0)
				tl.push(_('O5 reached %s after light').format(fmtDur(st.o5_first_up - st.light_up)),
					_('%s in O5').format(fmtDur(st.o5_total_s)),
					_('O5 lost: %d').format(st.o5_losses || 0));
			else
				tl.push(_('O5 not reached; highest state O%d').format(st.max_ploam >= 0 ? st.max_ploam : 1));
			if (st.attempts > 1)
				tl.push(_('attempt %d (the fibre was unplugged for 5 minutes or more before this one)').format(st.attempts));
			rows.push([ _('Fibre attempt'), tl.join(' · '),
				_('Counted from the first light after the logger started (or after 5 minutes of darkness). A short drop out of O5 stays in the same attempt and is counted as "O5 lost".') ]);
		}

		/* the full set (the slow tier): every Nth snapshot when slow_every > 0; with it off (slow_every 0), once per dark stretch, 5 minutes
		 * into it (the dark baseline; never while the fibre is lit) */
		const slow = +st.slow_every || 0;
		const ranFor = fmtDur((st.stale ? st.now_up : now) - st.started_up), snaps = (st.tick || 0) + 1;
		rows.push([ st.stale ? _('Ran for') : _('Running for'),
			slow ? _('%s, %d snapshots, one every %d s (full set every %d s)').format(ranFor, snaps, st.interval, st.interval * slow)
				: _('%s, %d snapshots, one every %d s (full set only while the fibre is dark)').format(ranFor, snaps, st.interval),
			slow ? _('Every snapshot records the PLOAM/GTC state, optics, alarms, IRQs and the new kernel and system log lines; once every %d snapshots the full set adds counters, configuration and /proc dumps.').format(slow)
				: _('Every snapshot records the PLOAM/GTC state, optics, alarms, IRQs and the new kernel and system log lines. The full set (counters, configuration, /proc dumps) is taken once per dark stretch, 5 minutes in, and never while the fibre is lit.') ]);

		const cap = +st.cap_kb || 0, used = +st.tree_kb || 0;
		const run_s = now - st.started_up, grown = used - (+st.tree_kb0 || 0);
		let sz = _('%s of %s').format(fmtKB(used), fmtKB(cap));
		if (!st.evicted && cap > 0 && grown > 0 && run_s > 60)
			sz += ' · ' + _('full in about %s').format(fmtDur((cap - used) / (grown / run_s)));
		rows.push([ _('Log size'), sz,
			_('The snapshots live in RAM (/tmp). At the size cap the oldest are deleted first, so a long run keeps its most recent part.') ]);

		let hist;
		if (!st.evicted)
			hist = _('everything since the logger started');
		else
			hist = _('the last %s continuously').format(fmtDur(st.history_from_up >= 0 ? now - st.history_from_up : null));
		const hn = [ hist ];
		if (st.pins > 0)
			hn.push(' · ', (st.pins_present < st.pins) ? badge('warn', _('pinned: %d of %d kept').format(st.pins_present, st.pins))
			                                           : _('pinned: %d of %d kept').format(st.pins_present, st.pins));
		rows.push([ _('History kept'), E('span', {}, hn),
			_('Snapshots that fibre analysis needs are PINNED and survive the size limit: the first snapshot, the last dark ones before the fibre was lit, the first minute after light and the first O5 snapshot.') ]);

		const pk = r.pack || {};
		let arch;
		if (!pk.exists)
			arch = _('not written yet');
		else if (pk.age_s == null)
			arch = _('%s, packed at an unknown time (the clock changed since)').format(fmtKB(Math.ceil((pk.size || 0) / 1024)));
		else
			arch = _('%s, packed %s ago').format(fmtKB(Math.ceil((pk.size || 0) / 1024)), fmtDur(pk.age_s));
		arch += ' · ' + ((+st.slow_every || 0) ? _('refreshed every %s while running').format(fmtDur(st.interval * st.slow_every * (st.pack_every || 1)))
			: _('refreshed at each download and when the logger stops'));
		rows.push([ _('Report archive'), E('span', {}, [ arch,
				(st.pack_fail && !st.stale) ? E('span', {}, [ ' ', badge('err', _('the last write failed: is /tmp full?')) ]) : '' ]),
			_('The whole log packed into one file (%s). "Download report" re-packs it first, so the download is current.').format(pk.path || '?') ]);

		/* #570 (W712/W724): how the last pack was made — segment reuse, the whole-archive check, the pack off the GPON island */
		if (st.pack_incremental != null && !st.stale) {
			const pn = [];
			if (+st.pack_incremental === 0)
				pn.push(badge('warn', _('segment reuse is off for this run after two failed checks')));
			else
				pn.push((+st.pack_copied_kb > 0) ? _('%s reused unchanged from the previous archive').format(fmtKB(+st.pack_copied_kb)) : _('written in full'));
			pn.push(' · ', (+st.pack_verify_fail > 0) ? badge('warn', _('archive checks failed: %d').format(+st.pack_verify_fail)) : badge('ok', _('every archive verified')));
			if (st.pack_island_released != null && +st.pack_seq > 0)
				pn.push(' · ', _('%d of %d packs ran off the GPON CPU').format(+st.pack_island_released, +st.pack_seq));
			rows.push([ _('How it packs'), E('span', {}, pn),
				_('Each pack reuses the compressed parts of the previous archive that did not change and checks the whole new archive before it replaces the old one. It runs on either CPU, so it does not hold up the GPON driver.') ]);
		}

		rows.push([ _('Free memory'),
			_('/tmp: %s free · RAM available: %s').format(fmtKB(r.tmp_free_kb), fmtKB(r.mem_available_kb)),
			_('/tmp is RAM on this 64 MB module: every byte the log uses is a byte the driver cannot allocate.') ]);

		const warn = [];
		if (+st.latch)
			warn.push(badge('err', _('alarm latch polling is ON')), ' ',
				_('gtcag clears latched alarms before omcid can report them; set pon_watch.main.alarm_latch back to 0.'));
		else
			warn.push(badge('ok', _('read-only')), ' ', _('clear-on-read registers, passwords and keys are never read'));
		rows.push([ _('Safety'), E('span', {}, warn),
			_('The logger only reads. It refuses the clear-on-read GTC registers and /proc files, the PLOAM password and the AES keys in every plan, and masks passwords in log lines.') ]);

		rows.push([ _('Personal data'),
			(st.personal == 1) ? badge('warn', _('included (consent given)')) : badge('ok', _('masked (no consent)')),
			_('Whether this capture keeps MAC and IP addresses and host names as they are, or masked. Set it under Control.') ]);

		if (!st.stale && st.missing > 0)
			rows.push([ _('Missing readings'), badge('warn', _('%d of the last snapshot\'s readings returned no data').format(st.missing)),
				_('A reading that returns nothing is recorded as MISSING. A few are normal before the drivers are fully up; many mean a driver is not answering.') ]);

		if (r.running && !st.stale && now - st.now_up > 3 * st.interval + 15)
			rows.push([ _('Warning'), badge('err', _('no update for %s: the logger may be stuck').format(fmtDur(now - st.now_up))), null ]);

		return rows;
	},

	/* ---------------------------------------------------------------- actions */
	refresh: function() {
		return Promise.all([
			L.resolveDefault(gpon.callLoggerStatus(), {}),
			L.resolveDefault(callAgentPage(window.location.hostname, 5), null)
		]).then(L.bind(function(res) {
			const r = res[0], a = res[1];
			this.data = r;
			dom.content(this.statusNode, gpon.kvTable(this.statusRows(r)));
			/* never swap the buttons under an action in flight: its spinner would vanish and it could be clicked twice */
			if (!this.busy) {
				dom.content(this.heroBox, this.heroNode(r));
				dom.content(this.controlNode, this.controls(r));
			}
			/* the stepper keeps the station the user opened unless the progress moved */
			const sig = r.status ? [ r.status.state, r.status.dark_ok, r.status.light_up, r.status.o5_first_up, r.status.ready ].join() : '';
			if (sig !== this.stepSig) {
				this.stepSig = sig;
				dom.content(this.stepBox, this.stepNode(r));
			}
			if (a && !this.busy)
				dom.content(this.agentNode, this.agentBody(a));
		}, this));
	},

	/* after Stop: refresh every 1.5 s until the process is gone (procd allows it 20 s to pack), then once more */
	waitStopped: function() {
		const self = this;
		const tick = function() {
			return self.refresh().then(function() {
				if (self.data && self.data.running && Date.now() - self.stopping < 35000)
					return new Promise(function(res) { window.setTimeout(res, 1500); }).then(tick);
				self.stopping = 0;
				return self.refresh();
			});
		};
		return tick();
	},

	control: function(action) {
		this.busy = true;
		return gpon.callLoggerControl(action).then(L.bind(function(res) {
			this.busy = false;
			if (!res || !res.ok)
				gpon.notify(false, _('The logger action failed: %s').format((res && res.error) || _('unknown error')));
			else if (res.uci_reenabled)
				gpon.notify(true, _('The logger was switched off in its configuration (pon_watch.main.enabled = 0); that switch has been set back to 1.'));
			if (action === 'stop' && res && res.ok) {
				this.stopping = Date.now();
				return this.waitStopped();
			}
			/* start takes effect asynchronously (procd): refresh now and again shortly */
			window.setTimeout(L.bind(this.refresh, this), 2500);
			return this.refresh();
		}, this), L.bind(function(err) {
			this.busy = false;
			gpon.notify(false, _('The logger action failed: %s').format(err.message || err));
			return this.refresh();
		}, this));
	},

	waitPacked: function(before, started) {
		return L.resolveDefault(gpon.callLoggerStatus(), {}).then(L.bind(function(r) {
			const st = r.status || {}, pk = r.pack || {};
			const elapsed = (Date.now() - started) / 1000;
			const done = (before != null) ? (+st.pack_seq > before && !st.stale)
			                              : (pk.age_s != null && pk.age_s < elapsed);
			if (done)
				return r;
			if (elapsed > 90)
				throw new Error(_('the logger did not write a new archive within 90 s'));
			return new Promise(function(resolve) { window.setTimeout(resolve, 1000); })
				.then(L.bind(this.waitPacked, this, before, started));
		}, this));
	},

	download: function(fresh) {
		const r0 = this.data || {};
		const pk0 = r0.pack || {};
		if (pk0.path && pk0.path != '/tmp/pon_report.tgz') {
			gpon.notify(false, _('The report is written to %s, which this page is not allowed to download. Copy it with scp, or set pon_watch.main.pack_file back to /tmp/pon_report.tgz.').format(pk0.path));
			return Promise.resolve();
		}
		this.busy = true;
		ui.showModal(_('Preparing the report'), [ E('p', { 'class': 'spinning' }, [ fresh ? _('Packing the current log…') : _('Reading the archive…') ]) ]);

		const started = Date.now();
		let p = Promise.resolve(r0);
		if (fresh)
			p = gpon.callLoggerPack().then(L.bind(function(res) {
				if (!res || !res.ok)
					throw new Error((res && res.error) || _('unknown error'));
				return (res.mode == 'signal') ? this.waitPacked(res.pack_seq, started) : gpon.callLoggerStatus();
			}, this));

		return p.then(function(r) {
			const pk = (r && r.pack) || {};
			if (!pk.exists)
				throw new Error(_('there is no report archive yet'));
			const st = (r && r.status) || {};
			const tag = st.run_dir ? String(st.run_dir).replace(/^.*\//, '') : '';
			return fs.read_direct('/tmp/pon_report.tgz', 'blob').then(function(blob) {
				const url = URL.createObjectURL(blob);
				const a = E('a', { 'href': url, 'download': tag ? 'pon_report_' + tag + '.tgz' : 'pon_report.tgz', 'style': 'display:none' });
				document.body.appendChild(a);
				a.click();
				a.remove();
				window.setTimeout(function() { URL.revokeObjectURL(url); }, 10000);
			});
		}).then(function() {
			ui.hideModal();
		}).catch(function(err) {
			ui.hideModal();
			gpon.notify(false, _('The report could not be downloaded: %s').format(err.message || err));
		}).then(L.bind(function() {
			this.busy = false;
			return this.refresh();
		}, this));
	},

	/* ---------------------------------------------------------------- the capture's progress (hero + stepper) */
	heroNode: function(r) {
		const self = this, st = r.status || null, now = +r.now_up || 0, running = !!r.running;
		const dl = E('button', { 'class': 'btn gpa-btn cbi-button-action important', 'click': ui.createHandlerFn(this, 'download', true) },
			[ gpon.icon('download', 18), _('Download report') ]);
		const dlOld = E('button', { 'class': 'btn gpa-btn cbi-button-neutral', 'click': ui.createHandlerFn(this, 'download', false) },
			[ _('Download without re-packing') ]);
		if (!(r.pack && r.pack.exists))
			dlOld.disabled = true;
		if (!running && !(st && st.run_dir))
			dl.disabled = true;
		if (!r.installed)
			return gpon.hero({ state: 'err', title: _('Not installed'), text: _('The logger package (gpon-pon-watch) is not installed on this module.') });
		if (!st)
			return gpon.hero({ state: 'info', icon: 'clock', title: _('No state yet: the logger has not run since boot.'),
				actions: running ? [] : [ this.runButton(r) ] });
		const v = verdictText(st, now);
		const map = { ok: 'ok', warn: 'warn', err: 'err', '': 'info' };
		if (!running)
			return gpon.hero({ state: 'info', icon: 'stop', title: _('The logger is stopped.'),
				text: v[1] + ' — ' + v[2], actions: [ this.runButton(r), dl, dlOld ] });
		return gpon.hero({ state: map[v[0]] || 'info', icon: st.ready ? 'check' : 'clock', title: v[1], text: v[2], actions: [ dl, dlOld ] });
	},

	/* TASKS #710 (moved from the Connection page): the recording in full for the owner, or with the serial, the LOID and the
	 * passwords left out (omci_trace --mask) to hand to someone else; the pcap is always the shareable one */
	dlTrace: function(share) {
		return callTrace('text', undefined, share === true).then(function(r) {
			if (!r || r.error)
				return gpon.notify(false, _('The recording could not be read: %s').format((r && (r.detail || r.error)) || '?'));
			gpon.saveFile(share === true ? 'omci_recording_for_sharing.txt' : 'omci_recording.txt', r.text || '', 'text/plain');
		}, function(e) {
			gpon.notify(false, _('The recording could not be read: %s').format((e && e.message) || String(e)));
		});
	},

	dlPcap: function() {
		return callPcap().then(function(r) {
			if (!r || r.error)
				return gpon.notify(false, _('The recording could not be read: %s').format((r && (r.detail || r.error)) || '?'));
			const bin = atob(r.pcap || ''), out = new Uint8Array(bin.length);
			for (let i = 0; i < bin.length; i++)
				out[i] = bin.charCodeAt(i);
			gpon.saveFile('omci_recording.pcap', out, 'application/vnd.tcpdump.pcap');
		}, function(e) {
			gpon.notify(false, _('The recording could not be read: %s').format((e && e.message) || String(e)));
		});
	},

	recordingCard: function() {
		const b = function(label, fn) {
			return E('button', { 'class': 'btn gpa-btn cbi-button-action', 'click': fn }, [ gpon.icon('download', 18), label ]);
		};
		return E('section', { 'class': 'gpa-card gpa-s-info gpl-card' }, [
			E('div', { 'class': 'gpa-card-head' }, [ gpon.icon('download', 22), E('h3', { 'class': 'gpa-card-title' }, [ _('OMCI recording') ]) ]),
			E('p', {}, [ _('The OMCI messages between the operator and the module, as the module recorded them. The files "for sharing" leave out the serial number, the LOID and the passwords.') ]),
			E('div', { 'class': 'gpl-dl' }, [
				b(_('Recording (text, in full)'), ui.createHandlerFn(this, 'dlTrace', false)),
				b(_('Recording for sharing (text)'), ui.createHandlerFn(this, 'dlTrace', true)),
				b(_('Recording for Wireshark, for sharing (pcap)'), ui.createHandlerFn(this, 'dlPcap'))
			])
		]);
	},

	/* the four moments the readiness verdict is made of (pon_watch.c readiness()): dark baseline, first light, O5, ready */
	stepNode: function(r) {
		const st = r.status || null, now = +r.now_up || 0;
		if (!r.installed || !st)
			return E('div');
		const lost = st.dark_ok && st.baseline_kept === 0;
		const left = (st.ready_at_up >= 0) ? Math.max(0, st.ready_at_up - now) : null;
		const lit = st.light_up >= 0, o5 = st.o5_first_up >= 0;
		const base = {
			id: 'base', icon: 'shield', label: _('Dark baseline'),
			state: lost ? 'err' : st.dark_ok ? 'ok' : (lit ? 'err' : (st.dark_since_up >= 0 ? 'wait' : 'unknown')),
			caption: lost ? _('lost') : st.dark_ok ? _('complete')
				: (st.dark_since_up >= 0 && !lit) ? _('%s of 5 min').format(fmtDur(now - st.dark_since_up)) : lit ? _('missing') : _('not started'),
			panel: E('p', {}, [ _('5 minutes with the fibre unplugged: what the module reports without any light. Every reading on fibre is compared with it.') ])
		};
		const fibre = {
			id: 'fibre', icon: 'light', label: _('Fibre lit'),
			state: lit ? 'ok' : (st.dark_ok ? 'wait' : 'unknown'),
			caption: lit ? _('%s ago').format(fmtDur(now - st.light_up)) : (st.dark_ok ? _('plug it in now') : _('waiting')),
			panel: E('p', {}, [ _('The capture counts from the first light the ONU receives.') ])
		};
		const svc = {
			id: 'o5', icon: 'globe', label: _('In service (O5)'),
			state: o5 ? 'ok' : (st.state === 'no_o5' ? 'err' : (lit ? 'wait' : 'unknown')),
			caption: o5 ? _('after %s').format(fmtDur(st.o5_first_up - st.light_up)) : (st.state === 'no_o5' ? _('not reached') : _('waiting')),
			panel: E('p', {}, [ o5 ? _('O5 lost: %d').format(st.o5_losses || 0) : _('The OLT has not registered the module yet.') ])
		};
		const ready = {
			id: 'ready', icon: 'download', label: _('Ready'),
			state: st.ready ? 'ok' : (left != null ? 'wait' : 'unknown'),
			caption: st.ready ? _('download it') : (left != null ? _('in %s').format(fmtDur(left)) : _('waiting')),
			panel: E('p', {}, [ verdictText(st, now)[2] ])
		};
		const steps = [ base, fibre, svc, ready ];
		const cur = steps.filter(function(s) { return s.state !== 'ok'; })[0] || ready;
		return gpon.stepper(steps, { label: _('Capture progress'), selected: cur.id }).node;
	},

	/* ---------------------------------------------------------------- the Logger card (actions; the consent is a LuCI form field) */
	runButton: function(r) {
		const running = !!r.running;
		if (running && this.stopping)
			return E('button', { 'class': 'btn gpa-btn cbi-button-negative', 'disabled': 'disabled' }, [ gpon.icon('stop', 18), _('Stopping…') ]);
		if (!running)
			return E('button', { 'class': 'btn gpa-btn cbi-button-positive', 'click': ui.createHandlerFn(this, 'control', 'start') },
				[ gpon.icon('play', 18), _('Start now') ]);
		const self = this;
		/* #533(3), Daniil: "Stop needs two presses" — procd answers at once and the daemon packs the report on SIGTERM for up to
		   20 s, so the page saw it still running and offered Stop again. While it stops, the button says so and waits */
		return E('button', { 'class': 'btn gpa-btn cbi-button-negative', 'click': ui.createHandlerFn(this, function() {
			return new Promise(function(resolve) {
				ui.showModal(_('Stop the logger?'), [
					E('p', {}, [ _('It packs the report one last time; no more snapshots are taken until it is started again.') ]),
					E('div', { 'class': 'right' }, [
						E('button', { 'class': 'btn', 'click': function() { ui.hideModal(); resolve(); } }, [ _('Cancel') ]), ' ',
						E('button', { 'class': 'btn cbi-button-negative important', 'click': function() {
							ui.hideModal();
							resolve(self.control('stop'));
						} }, [ _('Stop now') ])
					])
				]);
			});
		}) }, [ gpon.icon('stop', 18), _('Stop now') ]);
	},

	controls: function(r) {
		const st = r.status || null, running = !!r.running;
		const boot = gpon.switchCtl(!!r.boot_enabled, _('Start at boot'), L.bind(function(on) {
			return this.control(on ? 'enable' : 'disable');
		}, this));
		const state = (running && this.stopping) ? badge('warn', _('Stopping: packing the report…'))
			: running ? badge('ok', _('Running')) : badge('err', _('Stopped'));
		const meta = [];
		if (st) {
			meta.push(_('%s of %s').format(fmtKB(+st.tree_kb || 0), fmtKB(+st.cap_kb || 0)));
			const pk = r.pack || {};
			if (pk.exists && pk.age_s != null)
				meta.push(_('%s, packed %s ago').format(fmtKB(Math.ceil((pk.size || 0) / 1024)), fmtDur(pk.age_s)));
		}
		return E('div', {}, [
			E('div', { 'class': 'gpl-row' }, [ state, ' ', this.runButton(r) ]),
			E('div', { 'class': 'gpl-row' }, [ boot, gpon.tipBadge(_('Whether the logger starts by itself when the module boots. The default is yes, so that a fibre attempt is always recorded without anyone having to type a command.')) ]),
			(!r.uci_enabled) ? E('p', { 'class': 'gpl-muted' }, [ _('switched off in its configuration (pon_watch.main.enabled = 0)') ]) : '',
			meta.length ? E('p', { 'class': 'gpl-muted' }, [ meta.join(' · ') ]) : ''
		]);
	},

	/* ---------------------------------------------------------------- the settings (D39): LuCI's own form, saved by the footer */
	settings: function() {
		const m = new form.Map('pon_watch', null, null);
		const s = m.section(form.NamedSection, 'main', 'pon_watch');
		s.anonymous = true;
		s.addremove = false;
		const o = s.option(form.Flag, 'collect_personal', _('Include personal data'));
		o.default = '0';
		o.rmempty = false;
		gpon.tip(o, _('adds MAC and IP addresses and host names to the log. The GPON serial number, the passwords and the LOID stay out even then: they would allow the subscription to be cloned.'));
		this.map = m;
		return m.render().then(asSwitches);
	},

	/* ---------------------------------------------------------------- the AI agent card (TASKS #669, W947; user 2026-10-28)
	 * The switch is a SETTING (omci_agent.main.enabled, D39: a LuCI form field saved by the footer; the agent API's own init
	 * reverts an open trial when it goes off). The rest comes from rpcd omci.agent `page` (answers even while off): the prompt to
	 * paste into a CLI agent (the module's address filled in), the open experiment and the last actions. Keep / Undo now are
	 * actions (buttons): omci.agent confirm / revert. */
	agentSettings: function() {
		const m = new form.Map('omci_agent', null, null);
		const s = m.section(form.NamedSection, 'main', 'omci_agent');
		s.anonymous = true;
		s.addremove = false;
		const o = s.option(form.Flag, 'enabled', _('Allow an AI agent to use this module'));
		o.default = '0';
		o.rmempty = false;
		gpon.tip(o, _('An AI agent on a computer in this network (Claude Code, Gemini CLI, Codex …) can then read the module\'s state and try changes. Every change undoes itself unless the agent confirms it. What the agent reads, the GPON serial and the passwords included, goes to its AI provider.'));
		this.agentMap = m;
		return m.render().then(asSwitches);
	},

	agentBody: function(a) {
		const kids = [];
		if (!a || a.enabled == null)
			return E('p', { 'class': 'gpl-muted' }, [ _('The agent API is not installed on this module.') ]);
		if (!a.enabled) {
			kids.push(E('p', { 'class': 'gpl-muted' }, [ _('Off. Switch it on and press Save & Apply: the text for the agent then appears here.') ]));
			return E('div', {}, kids);
		}
		const pre = E('pre', { 'class': 'gpl-prompt' }, [ a.prompt || '' ]);
		const copy = E('button', { 'class': 'btn gpa-btn cbi-button-action', 'click': function() {
			const done = function() { gpon.notify(true, _('Copied')); };
			if (navigator.clipboard && window.isSecureContext)
				return navigator.clipboard.writeText(a.prompt || '').then(done, function() { selectText(pre); });
			selectText(pre);
			try { if (document.execCommand('copy')) done(); } catch (e) {}
		} }, [ gpon.icon('copy', 18), _('Copy') ]);
		kids.push(E('div', { 'class': 'gpl-row gpl-row-top' }, [ E('span', {}, [ _('Paste this into the AI agent:') ]), copy ]), pre);
		/* W1007: the prompt carries the agent's own login (it reaches only this API); access switches itself off after idle_off_s
		 * without an agent call — off_in_s is what is left of it now */
		const lg = a.login || {};
		if (lg.ready === true && lg.off_in_s != null)
			kids.push(E('p', { 'class': 'gpl-muted', 'title': _('The password in the text above works only for this module\'s agent access, and stops working when access is switched off.') },
				[ _('Switches itself off in %s if the agent stops using it.').format(fmtDur(+lg.off_in_s)) ]));
		const op = a.open;
		if (op && op.id) {
			const ch = (op.changes || []).map(function(c) {
				return E('li', {}, [ E('code', {}, [ String(c.target || '?') ]),
					(c.old != null || c.new != null) ? ' ' + String(c.old == null ? '—' : c.old) + ' → ' + String(c['new'] == null ? '—' : c['new']) : '',
					/* an option no program reads (the module's option registry): the trial changes nothing */
					(c.effect === 'none') ? ' — ' + _('no program reads this option') : '' ]);
			});
			const left = (op.revert_in_s != null) ? _('Undoes itself in %s unless kept.').format(fmtDur(+op.revert_in_s)) : '';
			kids.push(gpon.notice('warn', [
				E('p', {}, [ E('strong', {}, [ _('Change on trial') + ' ' + op.id ]), ' ', left ]),
				ch.length ? E('ul', { 'class': 'gpl-list' }, ch) : '',
				E('div', { 'class': 'gpl-row' }, [
					E('button', { 'class': 'btn gpa-btn cbi-button-positive', 'click': ui.createHandlerFn(this, 'agentAct', 'confirm', op.id) },
						[ gpon.icon('check', 18), _('Keep') ]),
					E('button', { 'class': 'btn gpa-btn cbi-button-negative', 'click': ui.createHandlerFn(this, 'agentAct', 'revert', op.id) },
						[ gpon.icon('undo', 18), _('Undo now') ])
				])
			], { icon: 'flask' }));
		}
		const hist = (a.history || []).slice(-5).reverse();
		if (hist.length)
			kids.push(gpon.details(_('Recent agent actions'), E('ul', { 'class': 'gpl-list' }, hist.map(function(h) {
				const n = (h.changes || []).length;
				const what = (h.kind === 'run') ? _('command') : (h.kind === 'action') ? String(h.action || _('action'))
					: N_(n, '%d change', '%d changes').format(n);
				/* how it ended, who closed it (by_close: timer / boot / switch; a person's own Keep / Undo needs no words) and what the
				 * timer saw meanwhile */
				const end = { kept: _('kept'), reverted: _('undone'), done: _('done'), failed: _('failed') }[h.outcome] || String(h.outcome || '');
				const by = { timer: _('by its timer'), boot: _('at boot'), 'switch': _('when agent access was switched off') }[h.by_close] || '';
				/* better (W1090): the line held, and for a router-side change the router's own DHCP / PPPoE request was answered */
				const seen = { held: _('the connection held'), better: _('the connection held and the router got its address answer'), worse: _('the connection got worse'),
					'no-effect': _('no program reads this option') }[h.verdict] || '';
				return E('li', {}, [ [ String(h.id || ''), what, [ end, by ].filter(Boolean).join(' '), seen ].filter(Boolean).join(' · ')
					+ (h.why ? ' — ' + h.why : '') ]);
			}))));
		return E('div', {}, kids);
	},

	agentAct: function(verb, id) {
		return L.resolveDefault((verb === 'confirm' ? callAgentConfirm : callAgentRevert)([ id ]), null).then(L.bind(function(r) {
			if (!r || r.rc !== 0)
				gpon.notify(false, _('The agent action failed: %s').format((r && (r.error || r.code)) || _('unknown error')));
			return this.refresh();
		}, this));
	},

	/* ---------------------------------------------------------------- page */
	render: function(data) {
		gpon.injectStyle();
		gpon.injectAssistStyle();
		injectLoggerStyle();
		const r = data[0] || {}, a = data[1] || {};
		this.data = r;
		this.heroBox = E('div', {}, [ this.heroNode(r) ]);
		this.stepBox = E('div', { 'class': 'gpl-steps' }, [ this.stepNode(r) ]);
		this.controlNode = E('div', {}, this.controls(r));
		this.agentNode = E('div', {}, [ this.agentBody(a) ]);
		this.statusNode = E('div', {}, gpon.kvTable(this.statusRows(r)));
		poll.add(L.bind(this.refresh, this), 5);

		const P = function(text) { return E('p', {}, [ text ]); };

		/* the installed logger's config: not installed, no form and no footer */
		if (!(r && r.installed))
			this.handleSave = this.handleSaveApply = this.handleReset = null;
		return Promise.all([
			(r && r.installed) ? this.settings() : Promise.resolve(''),
			(a && a.enabled != null) ? this.agentSettings() : Promise.resolve('')
		]).then(L.bind(function(maps) {
			return E('div', { 'class': 'cbi-map gpl' }, [
				E('h2', {}, [ _('PON Logger') ]),
				E('div', { 'class': 'cbi-map-descr' }, [ _('Records what the GPON side does, so that a connection problem can be diagnosed afterwards.') ]),
				E('p', { 'class': 'gpl-privacy' }, [
					/* D12 (user, 2026-09-25): the default stated at the top — the details in the tooltip */
					gpon.icon('shield', 18), ' ', E('strong', {}, [ _('All personal information is removed or anonymized by default.') ]), ' ',
					gpon.tipBadge(_('MAC addresses keep only their manufacturer part and IP addresses are replaced by placeholders, unless you enable "Include personal data" below. The GPON serial number (only its vendor code is kept), the passwords, the LOID and the keys are never recorded, even then.'))
				]),
				this.heroBox,
				this.stepBox,
				E('div', { 'class': 'gpl-cards' }, [
					E('section', { 'class': 'gpa-card gpa-s-info gpl-card' }, [
						E('div', { 'class': 'gpa-card-head' }, [ gpon.icon('code', 22), E('h3', { 'class': 'gpa-card-title' }, [ _('Logger') ]) ]),
						this.controlNode,
						maps[0]
					]),
					E('section', { 'class': 'gpa-card gpa-s-info gpl-card' }, [
						E('div', { 'class': 'gpa-card-head' }, [ gpon.icon('agent', 22), E('h3', { 'class': 'gpa-card-title' }, [ _('AI agent access') ]) ]),
						maps[1],
						this.agentNode
					]),
					this.recordingCard()
				]),
				gpon.details(_('All readings'), this.statusNode),
				/* W693 (user, 2026-10-04): the report explains itself (README.md + INDEX.txt at the archive root) */
				gpon.details(_('How the logger works'), [
					P(_('Every 5 seconds the logger writes a snapshot of the GPON side: the ONU activation (PLOAM) state and ranging, the GTC registers, the optical receiver and laser (power, bias, alarms, loss of signal), interrupts, interface counters, and the kernel and system log lines that are new since the previous snapshot. Once a minute the snapshot also includes counters, configuration read-backs, the driver /proc tables, a process list and the OMCI messages recorded since the previous minute: without "Include personal data", only the kind of each message.')),
					P(_('Every report starts with README.md, a guide to its contents written for a person and for an AI assistant, and INDEX.txt, a summary of the runs and of the fibre timeline. To get help, give the whole downloaded file to an AI assistant, or attach it to a forum post, and ask what is wrong. Say what you did and when, the operator and connection type, and the router.')),
					P(_('It only reads. It never changes a driver setting, never reads the registers or files whose reading clears an alarm, and never collects the PLOAM password or the encryption keys. Everything is lost when the module loses power: download the report before unplugging it.'))
				])
			]);
		}, this));
	}
});
