// SPDX-License-Identifier: GPL-2.0-only
// agent.uc — the agent API's WRITE verbs (TASKS #669; design port_scoping/a4_specs/W947_agent_api_design.md §3-§4, §8 its
// decisions). Run by the C applet only: `omng agent try|confirm|revert|extend|do|run …` execs `ucode agent.uc <verb> …`
// (src/agent/agent.c checks the switch first); `boot` and `doc` are the system's (config_onu boot's step A, the renderer).
// Installed as /usr/share/omci-ng/agent/agent.uc (package omci-utils-ng-assist: it acts through the Connection assistant's
// fixes.uc — ONE copy of each rail: the lock, the uci transaction and its config.change event, the attempt ledger).
// TASKS #672: the `rules:` target is gone with the rules language (the ISP rule files, omcid's rules check and load); a
// journal written by an older image that holds one is restored as `revert-failed`, never touched.
//
// THE JOURNAL (/etc/omci-ng/agent, 0700; files 0600; flash, kept across sysupgrade with /etc/omci-ng):
//   open.json        the open experiment: every change with its OLD and NEW value in clear (a credential too: it must be
//                    restorable), its state (applying -> trial -> reverting), the module's fingerprint, the deadline
//   old/E<n>.json    a confirmed (or --permanent) experiment's record, or a `run`'s saved state: `revert E<n>` still restores
//                    it; pruned oldest first beyond 32 KiB (never the one just written, never one holding goi_config's old value)
//   history.jsonl    one line per closed experiment / action / command; NO credential value, ever; rotated at 16 KiB
//   seq              the last experiment number
// CRASH ORDER (W947 §4.2): checks and old values first; open.json `applying` (atomic rename) BEFORE the first change; the
// changes; `trial` + the timer. A revert writes `reverting` first, restores ABSOLUTE old values (idempotent), then the history
// line, then removes open.json. A power cut anywhere leaves a state config_onu boot's step A resolves (agent.c cmd_boot).
// A value is restored only while it still holds what the experiment wrote (or, after a crash during the apply, the old value):
// a value the user changed since is KEPT and reported `changed-since` (--force overrides on a manual revert). A value that cannot
// be READ (the U-Boot env unreadable) is never written over: UNKNOWN is never "absent" (W1032 F4). Every write verb holds the
// shared lock for its whole run (`run` its command too) and no signal ends one half-done (main).
//
// Exit codes (ag.h): 0 done · 2 usage · 3 needs an acknowledgement · 4 busy · 6 refused / failed · 7 nothing to act on.
// Every --json reply: { ok, code, error? (one plain sentence when ok is false), … }.
'use strict';

const fs = require('fs');
const ROOT = getenv('OMNG_AGENT_ROOT') ?? '';
const ALIB = getenv('OMCI_ASSIST_LIB') ?? '/usr/share/omci-ng/assist';
const SELF = getenv('OMNG_AGENT_SELF') ?? '/usr/sbin/omng';
const VERSION = 'omci-utils-ng agent 1';

const DEFAULT_REVERT_S = 300, MAX_REVERT_S = 3600;
// DOC_MAX: agent.json's bound — the logger packs a status document only up to 64 KiB (pon_watch.c OMNG_MAX_BYTES), and the
// document carries EVERY experiment the journal holds (W1032 F11: the user's decision, every try / confirm / revert in the report;
// it carried the last 20). Only past this bound do the oldest entries stay out (the journal's two generations stay far below it).
const HISTORY_MAX = 16384, OLD_MAX = 32768, DOC_MAX = 60 * 1024;
// <door table: gen_ref.py renders it into the reference's safety topic — edit HERE, then run the generator>
// THE ONE-WAY DOORS, BY EFFECT (W1037). The user's principle (2026-10-28): every ONE-WAY action passes only with
// --accept-one-way=DOOR, never refused once acknowledged. A door is WHAT AN ACTION DOES to the module — the calibration, the boot
// loader itself, what boots (the slot, or whether U-Boot starts a firmware at all), the overlay — and every route this API offers
// to that effect is a row of that door, whichever verb, variable, option or command takes it (W1032 F1-F3: a negative bootdelay,
// the reset's marker pp_reset, `unit_env reset --go` and the calibration import through gpon.goi.* / `config_onu update` each
// reached an effect past rows that named it by one name). ONE table: try's plan and its dry run (env_route, uci_routes) and run's
// scan (door_scan) read it; nothing else decides a door. Each door:
//   what   the effect, in plain words (the reference's door line)
//   trial  true = a trial can hold it (the old value stored and read back first: --accept-one-way=DOOR on try). false = never a
//          trial: a power cut before the revert boots the other choice, or the module never starts a firmware to run a revert, or
//          the overlay goes with the journal and its saved values — try refuses it and names the run command (the agent API has
//          no slot features, user 2026-10-28)
//   env    U-Boot variables (anchored POSIX patterns), any change of one. Beside these, every SCRIPT the boot command runs (`run
//          NAME`, followed from bootcmd / preboot / altbootcmd in the module's own settings) is a slot variable (boot_scripts)
//   value  [ VARIABLE, [ FINDING... ], WHAT ]: a change of VARIABLE that the boot loader checker (config_onu uboot_check: the
//          finding codes of co_uboot.h cu_validate) judges with one of FINDINGS; a checker that cannot judge it counts as the
//          door (unknown is never "safe")
//   uci    [ GATE, OPTION, VARIABLE, WHAT ]: with GATE '1' the options' owner writes OPTION's value into VARIABLE when their
//          package is committed (gpon_keys.h: effect uboot, owner config_onu). A change of either option is the door when the
//          variable would get ANOTHER value — from the import it arms, or from the import its revert re-arms (an import of the
//          value in place writes nothing: no door); so is, while such an import is PENDING, any try that commits their package
//          and any run (it may commit it). The trial keeps VARIABLE's old value too, and its revert restores it
//   run    [ PATTERN, WHAT ]: a command line (BEST EFFORT: a script, an alias or an indirection hides it — W947 §4.4); a
//          `fw_setenv NAME VALUE` in it is judged by env / value above, as try judges env:NAME=VALUE
const DOORS = {
	goi_config: {
		what: 'the laser calibration (U-Boot variable goi_config, in the boot loader settings partition mtd1): unique per module, without it the laser never fires',
		trial: true,
		env: [ 'goi_config' ],
		value: [],
		uci: [ [ 'gpon.goi.overwrite', 'gpon.goi.goivalue', 'goi_config', 'the calibration import: config_onu writes gpon.goi.goivalue into goi_config when gpon is committed with gpon.goi.overwrite 1' ] ],
		run: [
			[ '[ /]mtd .*(write|erase|jffs2write).*(uboot_env|mtd1[^0-9])', 'mtd write / erase of the boot loader settings (mtd1)' ],
			[ 'of=/dev/mtd(block)?1[^0-9]', 'dd onto mtd1' ],
			[ 'flash_erase.*/dev/mtd1[^0-9]', 'flash_erase of mtd1' ],
			[ 'unit_env (envtest|rebuild) .*--go', 'omng unit_env envtest / rebuild --go (rewrites mtd1 block by block)' ],
			[ 'unit_env_envtest([^_a-z]|$)', 'luci.gpon unit_env_envtest (the same test)' ],
			[ '(^|[ /])fw_setenv -s', 'fw_setenv -s FILE (any variable)' ],
			[ 'config_onu update', 'config_onu update (the calibration import)' ],
			[ 'gpon\\.goi\\.', 'a command naming gpon.goi.* (the calibration import\'s options)' ],
			[ 'goi_store', 'goi_store_uboot.sh / luci.gpon goi_store (the calibration written into the boot loader settings)' ]
		]
	},
	uboot: {
		what: 'the boot loader itself (mtd0): a module whose boot loader does not start needs a serial cable',
		trial: false,
		env: [],
		value: [],
		uci: [],
		run: [
			[ '[ /]mtd .*(write|erase|jffs2write).* uboot ', 'mtd write / erase of the boot loader (mtd0)' ],
			[ 'of=/dev/mtd(block)?0[^0-9]', 'dd onto mtd0' ],
			[ 'flash_erase.*/dev/mtd0[^0-9]', 'flash_erase of mtd0' ]
		]
	},
	slot: {
		what: 'what boots: a firmware image (sysupgrade, a write to a firmware partition), a boot loader setting that picks the slot or the boot command, or one that stops U-Boot from starting a firmware by itself',
		trial: false,
		env: [ 'bootcmd', 'altbootcmd', 'preboot', 'bootargs', 'committed_image', 'image[0-9]+_is_valid', 'select_image', 'flash_flash',
			'boot_image[0-9]*', 'kernel[0-9]*_from_sf(_std)?', 'kernel[0-9]*_offs', 'image[0-9]+_addr', 'max_kernel_size', 'ram_addr',
			'loadaddr', 'flashargs', 'addmisc', 'addmtdparts[0-9]*', 'mtdparts', 'magic_addr', 'magic_val', 'act_img_addr',
			'activate_image', 'c_img', 'bootcount', 'bootlimit', 'upgrade_available' ],
		value: [ [ 'bootdelay', [ 'bootdelay_negative', 'bootdelay_format' ], 'a negative or malformed bootdelay: U-Boot never starts the firmware by itself, only a serial console can' ] ],
		uci: [],
		run: [
			[ 'sysupgrade', 'sysupgrade' ],
			[ '[ /]mtd .*(write|erase|jffs2write).*(linux|image0|image1|rootfs([^_]|$)|firmware)', 'mtd write / erase of a firmware partition' ],
			[ 'of=/dev/mtd(block)?[2-9]', 'dd onto a firmware partition' ],
			[ 'flash_erase.*/dev/mtd[2-9]', 'flash_erase of a firmware partition' ],
			[ 'flash_test run', 'omng flash_test run' ],
			[ 'flash_map ((copy|layout) run|preinit)', 'omng flash_map copy run / layout run / preinit (the other slot or the slot layout written)' ],
			[ 'config_onu (switch|uboot_set|uboot_undo|uboot_sf)', 'config_onu switch / uboot_set / uboot_undo / uboot_sf (boot loader scripts)' ],
			[ 'unit_env restore ', 'omng unit_env restore (rewrites the boot scripts flashargs / addmisc)' ],
			[ 'unit_env reset .*--other-slot', 'omng unit_env reset --other-slot (erases the other firmware slot)' ],
			[ '(^|[ /])fw_setenv -s', 'fw_setenv -s FILE (any variable)' ],
			[ 'luci\\.gpon .*(slot_switch|uboot_apply|uboot_undo|flash_copy_start|flash_layout_start|flash_test_start)', 'luci.gpon slot_switch / uboot_apply / uboot_undo / flash_copy_start / flash_layout_start / flash_test_start' ],
			[ 'rpc-sys .*upgrade_start', 'rpc-sys upgrade_start (a sysupgrade)' ]
		]
	},
	wipe: {
		what: 'the overlay (every setting, the configuration, the journal of this API and its saved old values): nothing is left to restore from, so no revert can undo it',
		trial: false,
		env: [ 'pp_reset' ],
		value: [],
		uci: [],
		run: [
			[ '(^|[ /])(firstboot|jffs2reset|jffs2mark)( |$)', 'firstboot / jffs2reset / jffs2mark (the overlay erased, now or at the next start)' ],
			[ 'unit_env reset .*--(go|preinit)', 'omng unit_env reset --go / --preinit (the reset to defaults: the overlay erased at the next start, the GPON identity back to the factory serial)' ],
			[ 'unit_env_reset([^_a-z]|$)', 'luci.gpon unit_env_reset (the same reset)' ],
			[ '[ /]mtd .*(write|erase|jffs2write).*rootfs_data', 'mtd write / erase of the overlay partition (rootfs_data)' ],
			[ '(^|[ /])fw_setenv -s', 'fw_setenv -s FILE (any variable: the reset marker pp_reset among them)' ],
			[ 'rpc-sys .*factory', 'rpc-sys factory (the overlay erased)' ]
		]
	}
};
// what is NEVER an agent's to change, whatever the route: the owner's switch for this API (the user, 2026-11-01 via W1037: the agent
// cannot change its own access — enabled, the idle switch-off, the trial times; the owner changes them on the PON Logger page)
const OWNER_ONLY = 'omci_agent';
// THE RAIL for `run` (the user's decision 2026-10-28: "the API saves the previous value of everything it changes, so any change
// can be undone" — doors are the one-way actions, everything else is undoable): a command that erases or rewrites user state
// gets that state saved before it runs, and `revert E<n>` restores what the command changed (W1024; until then `run -- config_onu
// factoryreset` erased the GPON identity and the LCT address from the boot loader settings with nothing kept). Classes:
//   env     every U-Boot variable is read before and after; the ones the command changed are kept (old and new values)
//   config  every file of /etc/config likewise (its text and mode); a file the command created is removed by the revert
//   cancel  the command's own undo: the same program with `reset --cancel` (unit_env reset --go acts at the NEXT start: until
//           then revert cancels it; it is also the wipe door, since a restart before the revert commits it)
const RUN_SAVE = [
	[ 'env', 'config_onu factoryreset', 'config_onu factoryreset (the LCT address, the GPON identity, the version anchors and the EEPROM image in the boot loader settings)' ],
	[ 'config', 'config_onu factoryreset', 'config_onu factoryreset (the GPON identity in /etc/config/gpon, the LCT address in /etc/config/network: W1036, every store that holds them)' ],
	[ 'env', 'config_onu load', 'config_onu load' ],
	[ 'config', 'config_onu load', 'config_onu load (the credentials copied into /etc/config/gpon)' ],
	[ 'env', '(^|[ /])fw_setenv ', 'fw_setenv (a boot loader variable)' ],
	[ 'env', '(^|[ /])sfp_i2c .*-[sX] ', 'sfp_i2c -s / -X (an EEPROM field, stored in the boot loader settings)' ],
	[ 'env', 'unit_env restore ', 'omng unit_env restore (the boot loader settings of a backup)' ],
	[ 'config', 'unit_env restore ', 'omng unit_env restore (the configuration of a backup)' ],
	[ 'config', '(^|[ /])uci .*(commit|import|batch)', 'uci commit / import / batch (a configuration file)' ],
	[ 'cancel', 'unit_env reset .*--go', 'omng unit_env reset --go (the reset waits for the next start: until then revert cancels it)' ]
];
// WHAT THE OWNER IS TOLD (TASKS #678, user 2026-11-02): every refusal that needs the owner's consent answers, in this order, "ask the
// owner" (ask_owner below), then ONE plain sentence for the owner from this table — what will happen, and why it cannot be undone or
// why the operator may lock the line — and only then the flag that passes it. A row per door (goi_config, uboot, slot, wipe: the
// --accept-one-way doors of try, its dry run and run) and per limit of the attempt rule (fixes.uc attempt_gate: accepted,
// refused, cooldown — the --i-understand of try, do and revert). The copy-paste prompt carries no rule: the API says it when it
// matters. Plain words for a person who knows nothing of GPON (the agent repeats them)
const ASK = {
	goi_config: 'this rewrites the laser calibration, which exists only on this module: a wrong value stops the laser, and only the old value kept by this trial can bring it back',
	uboot: 'this rewrites the boot loader itself: if the write fails or the new one does not start, the module never starts again until someone connects a serial cable to it',
	slot: 'this changes which firmware the module starts, or whether it starts one at all: if that firmware does not start, nothing can undo it without a serial cable',
	wipe: 'this erases every setting of the module, with the saved old values that undo every other change: nothing can be restored afterwards',
	accepted: 'the module has already re-registered with the operator several times today: each time cuts the connection for a moment, and a line that keeps doing it can look faulty to the operator',
	refused: 'the operator has already refused this module more than once today, and some operators block a line after three refused attempts until a technician unblocks it',
	cooldown: 'the operator has not finished with the last re-registration yet, and coming back before it has can make it hold the line for several more minutes'
};
// </door table>
// the credentials (D38's cloning values) and the calibration: their VALUES never reach history.jsonl or agent.json
// what the router's own frames meet (TASKS #692, W1090): a trial changing one of these is judged by the service too (ag_timer.c)
const ROUTER_SIDE = { 'uci:gpon.onu.uvlan': true, 'uci:gpon.onu.tvlan': true, 'uci:gpon.onu.mgmt_vlan': true };
const CRED = { 'uci:gpon.onu.nSerial': true, 'uci:gpon.onu.ploam_password': true, 'uci:gpon.onu.omci_loid': true,
	'uci:gpon.onu.omci_lpwd': true, 'uci:gpon.ploam.nPassword': true, 'env:nSerial': true, 'env:nPassword': true,
	'env:omci_loid': true, 'env:omci_lpwd': true, 'env:goi_config': true, 'env:sfp_a2_info': true };
// what the OLT SEES: a credential's change re-registers (counted as an attempt); goi_config / sfp_a2_info are hidden values but
// no registration reads them at once (the calibration at the next start, the EEPROM image by the host) — W1037: they spent
// re-registration attempts, and a calibration trial asked for --i-understand at the 3rd
const HIDDEN_ONLY = { 'env:goi_config': true, 'env:sfp_a2_info': true };
function rereg(c) {
	return c.effect == 'reregister' || (!!CRED[c.target] && !HIDDEN_ONLY[c.target]);
}
// services a trial may not stop: the timer's own (a trial would take its revert with it)
const NO_STOP = { omci_agent: true };

// <generated verbs: src/agent/ref/gen_ref.py writes this block from src/agent/ref/agent_ref.in — edit the source, run it>
// each write verb's options for opts_parse: flags (no value), values (one value), accept (the doors --accept-one-way=DOOR names)
const OPTS = {
	try: { accept: [ 'goi_config' ], flags: [ 'dry-run', 'permanent', 'keep-if-held', 'across-reboot', 'i-understand' ], values: [ 'revert-after', 'heartbeat', 'join', 'note' ] },
	confirm: { accept: [  ], flags: [  ], values: [  ] },
	revert: { accept: [  ], flags: [ 'force', 'i-understand' ], values: [ 'why' ] },
	extend: { accept: [  ], flags: [  ], values: [ 'by' ] },
	do: { accept: [  ], flags: [ 'i-understand' ], values: [ 'why' ] },
	run: { accept: [ 'goi_config', 'uboot', 'slot', 'wipe' ], flags: [  ], values: [ 'why', 'timeout' ] },
	close: { accept: [  ], flags: [  ], values: [ 'why', 'trigger' ] },
	doc: { accept: [  ], flags: [  ], values: [  ] },
};
// each write verb's reply members (its `out` line + the envelope ok code error rc; a nested object's / list item's members):
// reply() refuses to answer with a member this table lacks (rc 6 internal) — the reference documents every member
const OUT = {
	try: { ask: true, attempts_24h: true, changes: [ 'also', 'door', 'effect', 'from', 'note', 'olt_visible', 'owner', 'target', 'to' ], costs: [ 'counted', 'host_link', 'reregistrations', 'verdict', 'why' ], errors: true, id: true, limit: true, needs: true, needs_reboot: true, retry_in_s: true, revert_costs: true, trial: [ 'across_reboot', 'heartbeat_s', 'keep_if_held', 'revert_in_s' ], warning: true },
	confirm: { id: true },
	revert: { attempts_24h: true, failed: [ 'target', 'why' ], id: true, kept: [ 'target', 'why' ], limit: true, restarted: true, restored: [ 'from', 'target', 'to' ], retry_in_s: true },
	extend: { id: true, revert_in_s: true, warning: true },
	do: { action: true, attempts_24h: true, id: true, limit: true, retry_in_s: true, warning: true },
	run: { doors: true, duration_ms: true, exit: true, id: true, needs: true, revertible: true, saved: true, stderr_tail: true, stdout_tail: true, warning: true },
	close: { attempts_24h: true, failed: [ 'target', 'why' ], id: true, kept: [ 'target', 'why' ], limit: true, restarted: true, restored: [ 'from', 'target', 'to' ], retry_in_s: true },
	doc: {  },
};
// </generated verbs>

const A = {
	dir: ROOT + '/etc/omci-ng/agent',
	open: ROOT + '/etc/omci-ng/agent/open.json',
	hist: ROOT + '/etc/omci-ng/agent/history.jsonl',
	hist1: ROOT + '/etc/omci-ng/agent/history.1.jsonl',
	old: ROOT + '/etc/omci-ng/agent/old',
	seq: ROOT + '/etc/omci-ng/agent/seq',
	run: ROOT + '/var/run/omci-ng',
	doc: ROOT + '/var/run/omci-ng/agent.json',
	verdict: ROOT + '/var/run/omci-ng/agent.verdict',
	init: ROOT + '/etc/init.d/omci_agent',
	uptime: ROOT + '/proc/uptime',
	boot_id: ROOT + '/proc/sys/kernel/random/boot_id',
	monitor: ROOT + '/var/run/omci-ng/monitor.json',
	omcid_doc: ROOT + '/var/run/omci-ng/omcid.json',
	proc: ROOT + '/proc',
	config_onu: ROOT + '/usr/sbin/config_onu',
	fw_setenv: ROOT + '/usr/sbin/fw_setenv',
	// W1091 (TASKS #695): the persona overlay omcid reads at every configuration load (omcid_library.h), and THE loader that
	// checks one before it is written (`omcid --check-persona FILE`); OMNG_AGENT_OMCID: a test's stand-in
	overlay: ROOT + '/etc/omci-ng/persona_overlay.json',
	omcid: getenv('OMNG_AGENT_OMCID') ?? (ROOT + '/usr/sbin/omcid'),
	// the reboot (omng reboot_unit, the ONE reboot mechanism); OMNG_AGENT_REBOOT: a test's stand-in (a sandbox must never reach
	// a real reboot — qemu-user falls back to the HOST for a program missing from the box, 2026-10-14)
	reboot_unit: getenv('OMNG_AGENT_REBOOT') ?? SELF
};

// TEST SEAM: OMNG_AGENT_TEST_STOP=<point> ends the process at that journal step (exit 99), as a power cut or kill -9 would —
// agent_test.py group `crash` then runs the boot step on what is left. Points: after-applying, after-change-<n>, after-trial,
// after-reverting. Unset on the unit: never stops.
const TEST_STOP = getenv('OMNG_AGENT_TEST_STOP');
function test_stop(point) {
	if (TEST_STOP != null && TEST_STOP == point)
		exit(99);
}

// ---------------------------------------------------------------------------------------------- the assistant's rails
let F = null, D = null, P = null;
function rails() {
	if (!F) {
		F = loadfile(ALIB + '/fixes.uc')();
		D = F.D;
		P = D.paths(ROOT);
	}
	return F;
}

// ---------------------------------------------------------------------------------------------- small helpers
function q(s) {
	return "'" + replace('' + s, "'", "'\\''") + "'";
}

function sh(cmd, secs) {
	const p = fs.popen(sprintf('timeout %d sh -c %s', secs ?? 30, q(cmd)), 'r');
	if (!p)
		return { rc: -1, out: '' };
	const out = p.read('all') ?? '';
	return { rc: p.close(), out: out };
}

function argv_cmd(words) {
	return join(' ', map(words, q));
}

function readjson(path) {
	const t = fs.readfile(path);
	if (t == null)
		return null;
	try { return json(t); } catch (e) { return null; }
}

function mkdir_p(path, mode) {
	let cur = '';
	for (let part in split(path, '/')) {
		if (part == '') continue;
		cur += '/' + part;
		if (!fs.stat(cur))
			fs.mkdir(cur, mode ?? 0755);
	}
	return fs.stat(path) != null;
}

function write_atomic(path, text, mode) {
	const tmp = sprintf('%s.tmp.%d', path, time());
	const f = fs.open(tmp, 'w');
	if (!f)
		return false;
	fs.chmod(tmp, mode ?? 0600);
	const n = f.write(text);
	f.close();
	if (n != length(text) || !fs.rename(tmp, path)) {
		fs.unlink(tmp);
		return false;
	}
	return true;
}

function jwrite(path, obj) {
	return mkdir_p(A.dir, 0700) && write_atomic(path, sprintf('%J\n', obj), 0600);
}

function uptime_ms() {
	const m = match(fs.readfile(A.uptime) ?? '', /^([0-9]+)(\.([0-9]+))?/);
	if (!m)
		return null;
	const frac = substr((m[3] ?? '') + '000', 0, 3);
	return int(m[1]) * 1000 + int(frac);
}

function boot_id() {
	return trim(fs.readfile(A.boot_id) ?? '');
}

function logline(msg) {
	if (fs.stat(ROOT + '/usr/bin/logger'))
		sh(sprintf('%s -t omng_agent %s', q(ROOT + '/usr/bin/logger'), q(msg)), 5);
}

function conf(opt, def) {
	const uci = require('uci');
	const c = uci.cursor(ROOT + '/etc/config', ROOT + '/tmp/.uci');
	const v = c.get('omci_agent', 'main', opt);
	return (v == null) ? def : v;
}

// a value shown in history / agent.json: a credential never; a list as its JSON text
function shown(target, v) {
	if (v == null)
		return null;
	if (CRED[target])
		return '(hidden)';
	const t = (type(v) == 'array') ? sprintf('%J', v) : '' + v;
	// a file's text (it may hold a credential: /etc/config/gpon) and any long value: its size only
	if (substr('' + target, 0, 5) == 'file:' || substr('' + target, 0, 8) == 'persona:' || length(t) > 120)
		return sprintf('(%d bytes)', length(t));
	return t;
}

function omcid_pid() {
	for (let e in (fs.lsdir(A.proc) ?? [])) {
		if (!match(e, /^[0-9]+$/)) continue;
		if (trim(fs.readfile(A.proc + '/' + e + '/comm') ?? '') == 'omcid')
			return int(e);
	}
	return null;
}

// the line and omcid at the apply (the timer's "before")
function snapshot() {
	rails();
	const line = F.line_state(P);                       // (the attempt rule's own reading of the line: fixes.uc)
	const om = readjson(A.omcid_doc);
	const opid = omcid_pid();
	const ploam = line.ploam, los = line.los;
	const res = (type(om) == 'object' && om.pid == opid && type(om.omcid) == 'object' && type(om.omcid.mib_state) == 'object' &&
		type(om.omcid.mib_state.resets) == 'object') ? om.omcid.mib_state.resets.olt : null;
	return { ploam: ploam, los: los, omcid_running: opid != null, omcid_pid: opid, resets_olt: res };
}

// what a trial of these changes will cost, said BEFORE it is made (dry run and apply): the re-registrations the OLT will see
// (the apply, and the automatic revert unless confirmed), whether they count against the daily limit now, and whether the line
// can give the trial a verdict at all (held needs O5; better needs the line to reach O5 — not possible without light)
function costs_of(changes, line, permanent) {
	const rr = length(filter(changes, rereg)) > 0;
	const sees = F.olt_sees(line);                      // THE attempt rule (fixes.uc), shared with the assistant
	const why = [];
	let verdict = 'possible';
	if (line.ploam == null) {
		verdict = 'unknown';
		push(why, 'the line state cannot be read (the monitor is not running)');
	}
	else if (line.ploam != 5 && line.los === true) {
		verdict = 'not-possible';
		push(why, 'no light reaches the module: the line cannot reach O5 during the trial, so the trial ends undecided');
	}
	if (rr)
		push(why, sees ? sprintf('the OLT sees the re-registration: it counts under the attempt limits, help safety (%s)', permanent ?
			'the apply' : 'the apply, and the automatic revert unless you confirm') :
			'the line is in O1: the OLT cannot see a re-registration now, so none counts under the attempt limits');
	return { reregistrations: rr ? (permanent ? 1 : 2) : 0, counted: rr && sees, verdict: verdict, host_link: null, why: why };
}

function self_json(args, secs) {
	const r = sh(argv_cmd([ SELF, 'agent', ...args, '--json' ]), secs ?? 30);
	let d = null;
	try { d = json(trim(r.out)); } catch (e) { d = null; }
	return d;
}

function fingerprint() {
	const r = sh(argv_cmd([ SELF, 'agent', 'fingerprint' ]), 20);
	let d = null;
	try { d = json(trim(r.out)); } catch (e) { d = null; }
	return (type(d) == 'object') ? d : { salt: null, uid: null };
}

// ---------------------------------------------------------------------------------------------- replies
let JSON_OUT = false;
let HELD = false;                 // the shared lock is ours (locked()): every exit below gives it back first
let VERB = null;                  // the verb this process runs (main): the reply's members are checked against OUT[VERB]

// THE REPLY'S MEMBERS against the reference (OUT, generated from agent_ref.in's `out` lines; W1022 12: revert's `restarted` and
// the refused changes[] shape were in no reference row). A member it lacks is a defect of OURS: agent_test.py runs every write
// verb with OMNG_AGENT_STRICT_REPLY=1, where such a reply becomes rc 6 internal naming the member; on the unit the reply is
// left as it is (an action already made is never reported failed for a documentation gap). The static half is gate 2kt.
const ENVELOPE = { ok: true, code: true, error: true, rc: true };
function undocumented(res) {
	const spec = OUT[VERB];
	const bad = [];
	if (spec == null)
		return bad;
	for (let k in keys(res)) {
		if (ENVELOPE[k])
			continue;
		if (!exists(spec, k)) {
			push(bad, k);
			continue;
		}
		const sub = spec[k];
		if (type(sub) != 'array')
			continue;
		const items = (type(res[k]) == 'array') ? res[k] : (type(res[k]) == 'object') ? [ res[k] ] : [];
		for (let it in items)
			if (type(it) == 'object')
				for (let m in keys(it))
					if (index(sub, m) < 0 && index(bad, k + '.' + m) < 0)
						push(bad, k + '.' + m);
	}
	return bad;
}

function reply(rc, res) {
	if (HELD) {
		F.unlock(P);
		HELD = false;
	}
	if (getenv('OMNG_AGENT_STRICT_REPLY') == '1') {
		const bad = undocumented(res);
		if (length(bad)) {
			res = { ok: false, code: 'internal', error: sprintf('the %s reply has members its reference does not document: %s', VERB,
				join(', ', bad)) };
			rc = 6;
		}
	}
	res.rc = rc;
	if (JSON_OUT)
		print(sprintf('%J\n', res));
	else {
		if (!res.ok)
			warn('omng agent: ' + res.error + '\n');
		else {
			let s = sprintf('%s%s', res.code, res.id ? ' ' + res.id : '');
			if (res.trial && res.trial.revert_in_s != null)
				s += sprintf(' (reverts by itself in %d s unless you confirm it)', res.trial.revert_in_s);
			print(s + '\n');
			for (let c in (res.changes ?? [])) {
				print(sprintf('  %s: %s -> %s%s%s\n', c.target, c.from ?? '(absent)', c.to ?? '(absent)',
					c.effect ? '  [' + c.effect + ']' : '', c.why ? '  (' + c.why + ')' : ''));
				if (c.note)
					print('    ' + c.note + '\n');
				for (let a in (c.also ?? []))
					print('    also: ' + a + '\n');
			}
			for (let c in (res.kept ?? []))
				print(sprintf('  kept %s: %s\n', c.target, c.why));
			if (res.warning)
				print('warning: ' + res.warning + '\n');
			if (res.stdout_tail != null)
				print(res.stdout_tail);
		}
	}
	if (!res.ok && JSON_OUT)
		warn('omng agent: ' + res.error + '\n');
	exit(rc);
}

// two warnings in one sentence (either may be null)
function join_warn(a, b) {
	return (a && b) ? a + '; ' + b : (a ?? b);
}

function refuse(rc, code, error, extra) {
	const r = { ok: false, code: code, error: error };
	for (let k in (extra ?? {})) r[k] = extra[k];
	reply(rc, r);
}

// ---------------------------------------------------------------------------------------------- the options
function opts_parse(args, spec) {
	const o = { words: [], accept: {} };
	for (let i = 0; i < length(args); i++) {
		const a = args[i];
		if (a == '--json') { JSON_OUT = true; continue; }
		if (a == '--') { o.rest = slice(args, i + 1); break; }
		const m = match(a, /^--accept-one-way=([a-z_]+(,[a-z_]+)*)$/);
		if (m && length(spec.accept)) {
			for (let d in split(m[1], ',')) {
				if (index(spec.accept, d) < 0)
					refuse(2, 'usage', sprintf('unknown door "%s" here (%s)', d, join(', ', spec.accept)));
				o.accept[d] = true;
			}
			continue;
		}
		if (substr(a, 0, 2) == '--') {
			const name = substr(a, 2);
			if (spec.flags && index(spec.flags, name) >= 0) { o[replace(name, /-/g, '_')] = true; continue; }
			if (spec.values && index(spec.values, name) >= 0) {
				if (i + 1 >= length(args))
					refuse(2, 'usage', sprintf('%s needs a value', a));
				o[replace(name, /-/g, '_')] = args[++i];
				continue;
			}
			refuse(2, 'usage', sprintf('unknown option %s', a));
		}
		push(o.words, a);
	}
	return o;
}

function secs(v, name, max) {
	if (v == null)
		return null;
	if (!match(v, /^[0-9]{1,6}$/) || +v < 1 || +v > max)
		refuse(2, 'usage', sprintf('%s takes 1-%d seconds, not %s', name, max, v));
	return +v;
}

// ---------------------------------------------------------------------------------------------- the journal
function next_id() {
	const n = int(trim(fs.readfile(A.seq) ?? '0')) + 1;
	mkdir_p(A.dir, 0700);
	write_atomic(A.seq, sprintf('%d\n', n), 0600);
	return 'E' + n;
}

function history_lines() {
	const out = [];
	for (let p in [ A.hist1, A.hist ])
		for (let l in split(fs.readfile(p) ?? '', '\n')) {
			if (l == '') continue;
			try { push(out, json(l)); } catch (e) { }
		}
	return out;
}

function history_append(entry) {
	mkdir_p(A.dir, 0700);
	let cur = fs.readfile(A.hist) ?? '';
	const line = sprintf('%J\n', entry);
	if (length(cur) + length(line) > HISTORY_MAX) {
		write_atomic(A.hist1, cur, 0600);
		cur = '';
	}
	return write_atomic(A.hist, cur + line, 0600);
}

// what a change looks like in history / agent.json (no credential value)
function change_view(c, outcome) {
	const v = { target: c.target, kind: c.kind, effect: c.effect, credential: !!CRED[c.target], old: shown(c.target, c.old),
		new: shown(c.target, c.new) };
	if (c.door)
		v.door = c.door;
	if (outcome)
		v.outcome = outcome;
	return v;
}

// a change as every try reply shows it (dry run, applied, unchanged, refused, needs-ack: ONE shape — W1022 12): no credential
// value (shown); door null = an ordinary trial; note = a sentence about this change (the registry's, the door's, the checker's)
function view_of(c) {
	return { target: c.target, from: shown(c.target, c.old), to: shown(c.target, c.new), effect: c.effect ?? null,
		owner: c.owner ?? null, olt_visible: !!c.olt_visible, door: c.door ?? null, note: c.note ?? null, also: c.also ?? null };
}

// the verdict a CLOSED experiment keeps: the timer's last one; `pending` (or none: the timer never judged) becomes `undecided` —
// the trial ended before the line showed a result —, `settling` becomes `too-short` (TASKS #712: it ended while the change's
// re-registration was still settling: too short to judge, never worse), and a trial whose every change has effect `none` (an
// option no program reads) is `no-effect`. `pending` and `settling` are words for an open trial only.
function final_verdict(e) {
	if (e.kind == 'run')
		return null;                                    // (a command is no trial: the timer never judged it)
	const chs = e.changes ?? [];
	if (length(chs) && !length(filter(chs, (c) => c.effect != 'none')))
		return 'no-effect';
	const v = trim(fs.readfile(A.verdict) ?? '');
	return (v == '' || v == 'pending') ? 'undecided' : (v == 'settling') ? 'too-short' : v;
}

// this boot's id, as history and the events name it (8 characters)
function boot8() {
	return substr(boot_id(), 0, 8);
}

// a history line. Its times are stamped twice, once per clock: started_s / closed_s (wall, for a person) and started_up_ms /
// closed_up_ms with started_boot / closed_boot (/proc/uptime ms of that boot — the clock `omng agent events` places events on:
// an event's t_ms is read from here, never re-computed from the wall clock, so it never moves between reads)
function entry_of(e, outcome, why, extra) {
	const h = { id: e.id, kind: e.kind ?? 'experiment', by: e.by, note: e.note, started_s: e.started_s, closed_s: time(),
		started_up_ms: e.started_up_ms, started_boot: e.started_boot, closed_up_ms: uptime_ms(), closed_boot: boot8(),
		boot: substr(e.boot ?? '', 0, 8), outcome: outcome, verdict: final_verdict(e), why: why,
		revertible: outcome == 'kept', changes: map(e.changes ?? [], (c) => change_view(c, c.outcome)), joins: e.joins };
	for (let k in (extra ?? {})) h[k] = extra[k];
	return h;
}

// keep old/ within its bound: the oldest kept records go first — never the one just written (keep: its reply says it is
// revertible; W1032 F10: a record over the bound was pruned the moment it was written) and never one holding goi_config's old
// value. The newest record alone may exceed the bound.
function prune_old(keep) {
	const files = filter(fs.lsdir(A.old) ?? [], (f) => match(f, /^E[0-9]+\.json$/));
	sort(files, (a, b) => int(substr(a, 1)) - int(substr(b, 1)));
	let used = 0;
	for (let f in (fs.lsdir(A.old) ?? []))
		used += (fs.stat(A.old + '/' + f) ?? { size: 0 }).size;
	for (let f in files) {
		if (used <= OLD_MAX) break;
		if (f == keep + '.json')
			continue;
		const e = readjson(A.old + '/' + f);
		if (type(e) == 'object' && length(filter(e.changes ?? [], (c) => c.target == 'env:goi_config')))
			continue;
		used -= (fs.stat(A.old + '/' + f) ?? { size: 0 }).size;
		fs.unlink(A.old + '/' + f);
	}
}

// ---------------------------------------------------------------------------------------------- the timer
// start: the service (its instances: the timer while a trial is open, the idle switch-off); stop: the TIMER instance only —
// a bare `stop` would end the idle switch-off too (W1007)
function timer(action) {
	if (fs.stat(A.init))
		sh(argv_cmd((action == 'stop') ? [ A.init, 'stop', 'timer' ] : [ A.init, action ]), 30);
}

// ---------------------------------------------------------------------------------------------- agent.json (the logger's input)
// tool `agent` of the status schema (src/common/status_schema_v1.json; STATUS_SCHEMA §37): EXACTLY its keys, every one present
// (null when unknown). No credential value: the journal's views already say "(hidden)" for one (shown()).
function doc_change(c) {
	return { target: '' + (c.target ?? ''), kind: '' + (c.kind ?? ''), effect: c.effect ?? null, credential: !!c.credential,
		old: (c.old == null) ? null : '' + c.old, new: (c.new == null) ? null : '' + c.new, text: (c.text == null) ? null : '' + c.text,
		door: c.door ?? null, outcome: c.outcome ?? null };
}

function str_or_null(v) {
	return (v == null) ? null : '' + v;
}

function int_or_null(v) {
	return (type(v) == 'int') ? v : null;
}

function render_doc() {
	const o = readjson(A.open);
	const now = uptime_ms();
	let open = null;
	if (type(o) == 'object') {
		const same_boot = o.boot == boot_id();
		open = { id: '' + o.id, state: '' + o.state, by: str_or_null(o.by), note: str_or_null(o.note), started_s: int_or_null(o.started_s),
			revert_in_s: (same_boot && type(o.deadline_up_ms) == 'int' && now != null) ? max(0, int((o.deadline_up_ms - now + 999) / 1000)) : null,
			verdict: trim(fs.readfile(A.verdict) ?? '') || 'pending',
			changes: map(o.changes ?? [], (c) => doc_change(change_view(c))) };
	}
	let hist = [];
	for (let h in history_lines()) {
		if (type(h) != 'object') continue;
		const changes = map(h.changes ?? [], (c) => doc_change({ ...c }));
		push(hist, { id: str_or_null(h.id), kind: str_or_null(h.kind), by: str_or_null(h.by), by_close: str_or_null(h.by_close),
			note: str_or_null(h.note), started_s: int_or_null(h.started_s), closed_s: int_or_null(h.closed_s),
			outcome: str_or_null(h.outcome), verdict: str_or_null(h.verdict), why: str_or_null(h.why), revertible: !!h.revertible,
			action: str_or_null(h.action), rc: int_or_null(h.rc), argv: str_or_null(h.argv), changes: changes });
	}
	const kept = length(filter(fs.lsdir(A.old) ?? [], (f) => match(f, /^E[0-9]+\.json$/)));
	const up = (now != null) ? int(now / 1000) : 0;
	const pid = int(split(trim(fs.readfile('/proc/self/stat') ?? '1'), ' ')[0] ?? '1');
	const doc = { schema: 'omci-ng/1', tool: 'agent', version: VERSION, pid: (pid > 0) ? pid : 1,
		agent: { enabled: conf('enabled', '0') == '1', open: open, history: hist, kept: kept }, uptime_s: up, updated_s: up };
	let text = sprintf('%J\n', doc);
	while (length(text) > DOC_MAX && length(hist)) {
		hist = slice(hist, max(1, int(length(hist) / 10)));
		doc.agent.history = hist;
		text = sprintf('%J\n', doc);
	}
	mkdir_p(A.run, 0755);
	write_atomic(A.doc, text, 0644);
}

// ---------------------------------------------------------------------------------------------- changes: parse
function parse_change(s, k) {
	// W1091 (TASKS #695): `persona:FILE` (no `=`: a path may hold one) = the persona overlay FILE, checked by omcid's own loader
	// and written as /etc/omci-ng/persona_overlay.json; `persona:` alone = the overlay removed
	const pers = substr(s, 0, 8) == 'persona:';
	const i = pers ? 7 : index(s, '=');
	if (i < 1)
		refuse(2, 'usage', sprintf('"%s" is not a change (TARGET=VALUE, e.g. uci:gpon.onu.omcc_version=160)', s));
	let lhs = pers ? 'persona:overlay' : substr(s, 0, i), val = substr(s, i + 1), op = 'set';
	const last = substr(lhs, -1);
	if (!pers && (last == '+' || last == '-')) {
		op = (last == '+') ? 'list-add' : 'list-del';
		lhs = substr(lhs, 0, -1);
	}
	const m = match(lhs, /^(uci|env|service|persona):(.+)$/);
	if (!m)
		refuse(2, 'usage', sprintf('"%s": a change targets uci:, env:, service: or persona:', s));
	const c = { k: k, target: lhs, kind: m[1], op: (op == 'set' && val == '') ? 'delete' : op };
	if (c.kind == 'persona') {
		if (val != '' && substr(val, 0, 1) != '/')
			refuse(2, 'usage', sprintf('"%s": persona:FILE takes an absolute path (persona: alone removes the overlay)', s));
		c.src = (val == '') ? null : val;
		c.op = 'set';
		return c;
	}
	if (c.kind == 'uci') {
		const u = match(m[2], /^([A-Za-z0-9_-]+)\.([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)$/);
		if (!u)
			refuse(2, 'usage', sprintf('"%s": uci:CONFIG.SECTION.OPTION (named sections)', lhs));
		c.cfg = u[1]; c.sec = u[2]; c.opt = u[3];
		if (op != 'set' && val == '')
			refuse(2, 'usage', sprintf('"%s": a list change needs a value', s));
		c.arg = val;
	}
	else if (c.kind == 'env') {
		if (!match(m[2], /^[A-Za-z0-9_]{1,64}$/))
			refuse(2, 'usage', sprintf('"%s": not a U-Boot variable name', lhs));
		if (op != 'set')
			refuse(2, 'usage', 'a U-Boot variable is not a list');
		c.name = m[2];
		c.new = (val == '') ? null : val;
	}
	else {
		if (!match(m[2], /^[a-z0-9_.-]{1,40}$/) || (val != 'stopped' && val != 'running'))
			refuse(2, 'usage', sprintf('"%s": service:NAME=stopped or service:NAME=running', s));
		if (NO_STOP[m[2]] && val == 'stopped')
			refuse(6, 'refused', sprintf('%s runs the revert timer itself: a trial may not stop it', m[2]));
		c.name = m[2];
		c.new = val;
		c.op = 'set';
	}
	return c;
}

// ---------------------------------------------------------------------------------------------- changes: read, check
function uci_get(cu, c) {
	return cu.c.get(c.cfg, c.sec, c.opt);
}

// one service as `omng agent get service:NAME` reads it (procd's view; ag_state.c get_service): { ok, service, running, error }
function service_of(name) {
	const d = self_json([ 'get', 'service:' + name ], 30);
	const v = (type(d) == 'object' && type(d.values) == 'array') ? d.values[0] : null;
	if (type(v) != 'object')
		return { ok: false, error: 'the service could not be read' };
	if (!v.ok)
		return { ok: false, error: v.error ?? 'the service could not be read' };
	if (type(v.value) != 'object' || v.value.state == null)
		return { ok: false, error: (type(v.value) == 'object' && v.value.note) ? v.value.note : 'procd did not answer' };
	return { ok: true, service: v.value.service ?? name, running: v.value.state == 'running' };
}

function svc_state(name) {
	const sv = service_of(name);
	return (sv.ok && sv.running) ? 'running' : 'stopped';
}

// THE U-BOOT ENVIRONMENT, read WHOLE (fw_printenv): { ok, vars } — ok false when the read failed (fw_printenv's exit status, or no
// NAME=VALUE line: a module's env always holds its boot command). A failed read is UNKNOWN, never "absent" (W1032 F4: a read cut by
// a timeout saved every variable as created by the command, and the revert then deleted each one, goi_config included): every
// reader below goes through this one and refuses — nothing written, nothing restored — on !ok. ONE read answers every variable of
// a call (a missing NAME is absent only in a whole read that succeeded).
function env_read() {
	const vars = {};
	let n = 0;
	const r = sh(argv_cmd([ ROOT + '/usr/sbin/fw_printenv' ]), 20);
	for (let l in split(r.out, '\n')) {
		const i = index(l, '=');
		if (i > 0) {
			vars[substr(l, 0, i)] = substr(l, i + 1);
			n++;
		}
	}
	return { ok: r.rc == 0 && n > 0, vars: vars };
}
const ENV_UNREADABLE = 'the boot loader settings cannot be read (fw_printenv failed)';

// one variable now: { ok, value } (value null = absent, only when ok)
function env_get(name) {
	const e = env_read();
	return { ok: e.ok, value: e.ok ? (e.vars[name] ?? null) : null };
}

// THE BOOT LOADER CHECKER on one env change (config_onu uboot_check: uboot_set's rules, nothing written — co_uboot_cmd.c):
// { judged, findings: [ { level, finding } ], lines }. judged = the checker gave its verdict on this value: rc 0 clean, 1 nothing to
// do, 4 a danger finding, or rc 2 BECAUSE of an error finding. Anything else (a variable outside the U-Boot page's list, an env it
// cannot read, a checker that did not run) is not judged.
function env_check(name, value) {
	const dir = fs.mkdtemp(ROOT + '/tmp/agent_env.XXXXXX');
	if (!dir)
		return { judged: false, findings: [], lines: [] };
	fs.writefile(dir + '/batch', (value == null) ? name + '\n' : name + '=' + value + '\n');
	const r = sh(argv_cmd([ A.config_onu, 'uboot_check', dir + '/batch' ]), 30);
	fs.unlink(dir + '/batch');
	fs.rmdir(dir);
	const lines = filter(split(trim(r.out), '\n'), (l) => l != '');
	const findings = [];
	for (let l in lines) {
		const m = match(l, /^finding ([a-z]+) ([a-z0-9_]+)/);
		if (m)
			push(findings, { level: m[1], finding: m[2] });
	}
	const judged = r.rc == 0 || r.rc == 1 || r.rc == 4 ||
		(r.rc == 2 && length(filter(findings, (f) => f.level == 'error')) > 0);
	return { judged: judged, findings: findings, lines: lines };
}

function key_facts(targets) {
	const want = map(filter(targets, (c) => c.kind == 'uci'), (c) => 'key:' + c.cfg + '.' + c.sec + '.' + c.opt);
	const out = {};
	if (!length(want))
		return out;
	const d = self_json([ 'get', ...want ], 30);
	for (let v in ((type(d) == 'object') ? d.values ?? [] : []))
		if (type(v.value) == 'object')
			out[substr(v.target, 4)] = v.value;
	return out;
}

// ---------------------------------------------------------------------------------------------- the door table's readers
// ONE classifier (the door table at the top): try's plan, its dry run and run's scan call these, nothing else decides a door.
let ENV_ALL = null;
// the env, read once per call (the boot scripts are followed in the module's own settings): env_read's { ok, vars }
function env_all() {
	if (ENV_ALL == null)
		ENV_ALL = env_read();
	return ENV_ALL;
}

// every file of /etc/config now: { PATH: { text, mode } }
function config_read() {
	const out = {};
	for (let f in (fs.lsdir(ROOT + '/etc/config') ?? [])) {
		const p = '/etc/config/' + f, st = fs.stat(ROOT + p);
		if (st && st.type == 'file')
			out[p] = { text: fs.readfile(ROOT + p), mode: st.mode };
	}
	return out;
}

// RUN_SAVE: what a command line rewrites — { env, config, cancel (the undo's argv), why[] }
function run_saves(words) {
	const s = ' ' + join(' ', words) + ' ';
	const out = { env: false, config: false, cancel: null, why: [] };
	for (let r in RUN_SAVE) {
		if (!match(s, regexp(r[1])))
			continue;
		if (r[0] == 'cancel') {
			const k = index(words, 'unit_env');
			if (k < 0)
				continue;
			out.cancel = [ ...slice(words, 0, k + 1), 'reset', '--cancel' ];
		}
		else
			out[r[0]] = true;
		if (index(out.why, r[2]) < 0)
			push(out.why, r[2]);
	}
	return out;
}

// the scripts the boot command runs: every `run A B ...` followed from bootcmd / preboot / altbootcmd; a name built with ${...}
// stands for every variable of that shape (boot_image${c_img} -> boot_image0, boot_image1). -> { NAME: true }, or null when the
// env cannot be read (then no variable is known NOT to be one)
let BOOT_SCRIPTS = null;
function boot_scripts() {
	if (BOOT_SCRIPTS != null)
		return BOOT_SCRIPTS;
	const all = env_all();
	if (!all.ok)
		return null;
	const env = all.vars, seen = {}, todo = [ 'bootcmd', 'preboot', 'altbootcmd' ];
	while (length(todo)) {
		const n = shift(todo);
		if (seen[n])
			continue;
		seen[n] = true;
		for (let m in (match(env[n] ?? '', /(^|[^A-Za-z0-9_])run[ \t]+([^;&|]+)/g) ?? [])) {
			for (let w in split(trim(m[2]), /[ \t]+/)) {
				if (!match(w, /^[A-Za-z0-9_${}]+$/))
					continue;
				if (index(w, '$') < 0) {
					push(todo, w);
					continue;
				}
				const re = regexp('^' + replace(w, /\$\{[^}]*\}|\$[A-Za-z0-9_]+/g, '[A-Za-z0-9_]*') + '$');
				for (let k in keys(env))
					if (match(k, re))
						push(todo, k);
			}
		}
	}
	BOOT_SCRIPTS = seen;
	return seen;
}

// THE DOOR OF ONE U-BOOT VARIABLE CHANGE (name, its new value — null = unset; ck = env_check of it, made by the caller once):
// { door, why } — door null = an ordinary trial. By effect: a door's env names, a script the boot command runs, then a value the
// checker finds one-way (a checker that cannot judge a value-judged variable = the door)
function env_route(name, value, ck) {
	for (let d in keys(DOORS))
		for (let p in DOORS[d].env)
			if (match(name, regexp('^(' + p + ')$')))
				return { door: d, why: null };
	const bs = boot_scripts();
	if (bs == null)
		return { door: 'slot', why: ENV_UNREADABLE + ', so whether ' + name + ' is a script the boot command runs is not known' };
	if (bs[name])
		return { door: 'slot', why: 'a script the boot command runs' };
	for (let d in keys(DOORS))
		for (let v in DOORS[d].value) {
			if (v[0] != name)
				continue;
			if (!ck.judged)
				return { door: d, why: 'the boot loader checker could not judge this value' };
			if (length(filter(ck.findings, (f) => index(v[1], f.finding) >= 0)))
				return { door: d, why: v[2] };
		}
	return { door: null, why: null };
}

// a uci option now (null = absent or no such section)
function uci_now(key) {
	const k = split(key, '.');
	const cu = F.uci_cursor(P);
	const v = cu.c.get(k[0], k[1], k[2]);
	F.uci_done(cu);
	return v;
}

// THE UCI ROUTES of the door table — by EFFECT: a route is a door only when its variable would be written with ANOTHER value,
// by the change itself (the import it arms) or by its revert (an import that was pending before, re-armed). An import of the
// value already in place changes nothing — config_onu takes its "unchanged" path, no env write (W1042 8h: the user's principle,
// a door for a ONE-WAY action). -> one entry per route the change list reaches: { door, gate, option, variable, what, writes (the
// value the owner will write: null = none, or the value already in place), pending (an import that would write was pending
// before), unknown (the variable cannot be read: treated as the door) }. changes: the planned uci changes (c.cfg/.sec/.opt/.new);
// null = none (run's view: only a pending import counts)
function uci_routes(changes) {
	rails();
	const out = [];
	for (let d in keys(DOORS))
		for (let u in DOORS[d].uci) {
			const pkg = split(u[0], '.')[0];
			let touched = false, commits = false, gate = uci_now(u[0]), val = uci_now(u[1]);
			const armed0 = gate == '1' && val != null && val != '' ? '' + val : null;
			for (let c in (changes ?? [])) {
				if (c.kind != 'uci') continue;
				const k = c.cfg + '.' + c.sec + '.' + c.opt;
				if (c.cfg == pkg) commits = true;
				if (k == u[0]) { gate = c.new; touched = true; }
				if (k == u[1]) { val = c.new; touched = true; }
			}
			const armed1 = (gate == '1' && val != null && val != '') ? '' + val : null;
			if (!touched && !((commits || changes == null) && armed0 != null))
				continue;
			if (armed0 == null && armed1 == null)
				continue;                                   // (no import before or after: nothing reaches the variable)
			const e = env_all();
			const cur = e.ok ? (e.vars[u[2]] ?? null) : null;
			const pending = armed0 != null && (!e.ok || armed0 != cur), writes = (armed1 != null && (!e.ok || armed1 != cur)) ? armed1 : null;
			if (!pending && writes == null)
				continue;                                   // (an import of the value in place: no effect)
			push(out, { door: d, gate: u[0], option: u[1], variable: u[2], what: u[3], writes: writes, pending: pending, unknown: !e.ok });
		}
	return out;
}

// the one-way doors a raw command line touches (BEST EFFORT: a script, an alias or an indirection hides it — W947 §4.4): every
// door's run patterns; for `fw_setenv NAME [VALUE]` the variable's own route (env_route, the checker on that value), as `try
// env:NAME=VALUE` would judge it; and a pending calibration import (any command may commit it). -> { doors: [], why: [] }
function door_scan(words) {
	const s = ' ' + join(' ', words) + ' ';
	const d = {}, why = [];
	for (let k in keys(DOORS))
		for (let r in DOORS[k].run)
			if (match(s, regexp(r[0]))) {
				d[k] = true;
				push(why, r[1]);
			}
	for (let m in (match(s, /(^|[ \/])fw_setenv[ ]+([A-Za-z0-9_]+)([ ]+([^;&|<>'"]*))?/g) ?? [])) {
		const v = trim(m[4] ?? '');
		const val = (v == '') ? null : v;
		const x = env_route(m[2], val, env_check(m[2], val));
		if (x.door) {
			d[x.door] = true;
			push(why, sprintf('fw_setenv %s%s', m[2], x.why ? ' (' + x.why + ')' : ''));
		}
	}
	for (let u in uci_routes(null))
		if (u.pending) {
			d[u.door] = true;
			push(why, sprintf('%s is pending (%s 1) with another value than %s holds: a command that commits %s writes it', u.option,
				u.gate, u.variable, split(u.gate, '.')[0]));
		}
	return { doors: sort(keys(d)), why: why };
}

// a command line naming the agent's own switch (OWNER_ONLY: its configuration, its service): refused
function owner_only(words) {
	return match(' ' + join(' ', words) + ' ', regexp('(^|[^A-Za-z0-9_])' + OWNER_ONLY + '([^A-Za-z0-9_]|$)')) != null;
}
const OWNER_SENTENCE = 'the agent API\'s own settings (omci_agent: the switch, the idle switch-off, the trial times) are the owner\'s to change, ' +
	'on the PON Logger page — an agent cannot change its own access; read them with omng agent status or get uci:omci_agent.main.OPTION';

// THE OPTION VALIDATOR (W1023: gpon_keys.c gk_check over the registry's format table, through `config_onu key_check`): fixes.uc
// key_check, the ONE caller of it in ucode (W1026: the assistant's asks use it too). Every uci change of this call goes in ONE
// batch, so a related option (ploam_password's format) is judged with the batch's own value. -> { KEY: why } for every refused
// value (W1022 50, 51: uvlan=99999 / banana passed the dry run and were refused only after the apply, inside omcid); '' = the
// validator could not run. An option without a row is not judged here (its effect says so).
function key_refusals(changes) {
	const pairs = [];
	for (let c in changes)
		if (c.kind == 'uci' && c.planned)
			push(pairs, [ c.cfg, c.sec, c.opt, c.new ]);
	const r = F.key_check(P, pairs);
	if (r.error)
		return { '': r.error };
	return r.refused;
}

// THE OWNER'S CONSENT, in the order TASKS #678 fixed: ask the owner; the owner's sentence (the door table's ASK, a row per door or
// limit; detail = what this call found, in a parenthesis); only then the flag (how: the words after "Only if they agree, "). keys:
// one or more ASK rows. Every refusal needing consent (try / dry run / run doors, the attempt rule's limits) is worded here
function ask_owner(keys, detail, how) {
	const why = join('; and ', map(keys, (k) => ASK[k]));
	return sprintf('Ask the owner first. Tell them: %s%s. Only if they agree, %s.', why, detail ? ' (' + detail + ')' : '', how);
}

// the attempt rule's refusal (fixes.uc attempt_gate's limit) for an AI reader: the owner's question, then --i-understand; the
// cool-down also says how long waiting takes
function attempt_ask(g) {
	if (g.limit == 'cooldown')
		return ask_owner([ 'cooldown' ], sprintf('its outcome is not known yet; waiting %d s needs no one', g.retry_in_s),
			sprintf('pass --i-understand; otherwise call again in %d s', g.retry_in_s));
	if (g.limit == 'refused')
		return ask_owner([ 'refused' ], sprintf('%d re-registrations refused by the operator in the last 24 hours', g.refused),
			'pass --i-understand');
	return ask_owner([ 'accepted' ], sprintf('%d re-registrations in the last 24 hours', g.accepted + g.pending + g.unknown), 'pass --i-understand');
}

// a door that a trial cannot hold, on try: the refusal (rc 6) naming the run command — the only route, when the owner agrees
function not_trial(c, why) {
	const how = (c.kind == 'env') ? sprintf('omng agent run --accept-one-way=%s -- fw_setenv %s%s', c.door, c.name,
		(c.new == null) ? '' : ' ' + q(c.new)) : sprintf('omng agent run --accept-one-way=%s -- COMMAND', c.door);
	c.note = sprintf('not a trial: %s (one-way door %s, through run only)', why ?? DOORS[c.door].what, c.door);
	return ask_owner([ c.door ], sprintf('%s: %s', c.target, why ?? DOORS[c.door].what), sprintf('and with the owner near the module: ' +
		'%s — a trial cannot hold it: no revert would run after it%s', how, (c.door == 'slot') ? ', and the agent API has no slot features' : ''));
}

// every change's old value, effect and checks (nothing written): the plan; doors and checker refusals collected. A uci route of
// the door table (uci_routes) adds the VARIABLE its owner will write as a change of its own (derived: never written by the trial,
// restored by its revert — "an old value saved for everything changed")
function plan(changes, accept) {
	rails();
	const facts = key_facts(changes);
	const cu = F.uci_cursor(P);
	const needs = {}, errors = [];
	let warning = null;
	const env = (length(filter(changes, (c) => c.kind == 'env'))) ? env_all() : null;
	if (env && !env.ok)
		push(errors, ENV_UNREADABLE + ': no old value can be saved, so nothing is written');
	for (let c in changes) {
		if (c.kind == 'uci') {
			if (c.cfg == OWNER_ONLY) {
				push(errors, sprintf('%s: %s', c.target, OWNER_SENTENCE));
				continue;
			}
			if (cu.c.get(c.cfg, c.sec) == null) {
				push(errors, sprintf('%s: there is no section "%s" in /etc/config/%s', c.target, c.sec, c.cfg));
				continue;
			}
			c.old = uci_get(cu, c);
			c.planned = true;
			if (c.op == 'set') c.new = c.arg;
			else if (c.op == 'delete') c.new = null;
			else {
				const cur = (c.old == null) ? [] : (type(c.old) == 'array') ? [ ...c.old ] : [ c.old ];
				if (c.op == 'list-add') push(cur, c.arg);
				else {
					const n0 = length(cur);
					c.new = filter(cur, (x) => x != c.arg);
					if (length(c.new) == n0)
						push(errors, sprintf('%s: the list has no item "%s"', c.target, c.arg));
				}
				if (c.op == 'list-add') c.new = cur;
				if (type(c.new) == 'array' && !length(c.new)) c.new = null;
			}
			// the option registry's facts (gpon_keys.h through `get key:`): an option it does not know is SAID, never guessed —
			// effect `none` (a package the registry covers: no program reads the option) or `unknown` (a package outside it).
			// A rail, not a refusal: the change is still made when asked for.
			const f = facts[c.cfg + '.' + c.sec + '.' + c.opt];
			c.effect = f ? f.effect : 'unknown';
			c.owner = f ? f.owner : null;
			c.note = f ? f.note : sprintf('%s: the option registry could not be read, so what a change costs is unknown', c.target);
			c.also = f ? f.also : null;
			if (f && f.secret) CRED[c.target] = true;
		}
		else if (c.kind == 'env') {
			// the door table, by effect (env_route): a door's variable, a boot script, a value the checker finds one-way
			if (!env.ok)
				continue;
			c.old = env.vars[c.name] ?? null;
			c.effect = 'uboot';
			const ck = env_check(c.name, c.new);
			const r = env_route(c.name, c.new, ck);
			c.door = r.door;
			if (c.door && !DOORS[c.door].trial)
				push(errors, not_trial(c, r.why));
			else if (c.door == null) {
				// the checker's findings as a note (a rail, never a refusal: the module still boots, so the revert or the boot
				// step restores it — the findings that say it would not are a door above)
				const f = filter(ck.lines, (l) => substr(l, 0, 8) == 'finding ');
				if (length(f))
					c.note = 'the boot loader page\'s checker: ' + join('; ', map(f, (l) => substr(l, 8)));
			}
		}
		else if (c.kind == 'service') {
			// procd's view through `omng agent get service:NAME` (ONE reader: get and try agree; a program name such as
			// omcid resolves to the service that runs it, omcid.sh)
			const sv = service_of(c.name);
			if (!sv.ok) {
				push(errors, sprintf('%s: %s', c.target, sv.error));
				continue;
			}
			c.name = sv.service;
			c.old = sv.running ? 'running' : 'stopped';
			c.effect = 'live';
			if (NO_STOP[c.name] && c.new == 'stopped') {
				push(errors, sprintf('%s runs the revert timer itself: a trial may not stop it', c.name));
				continue;
			}
		}
		else if (c.kind == 'persona') {
			// W1091 (TASKS #695): THE loader checks the file first (`omcid --check-persona`: the schema fence, the overlay over
			// the shipped library) — a file it refuses writes nothing, and its sentence is the error. Applied by omcid's reload:
			// the OLT is answered by other rules, so the line re-registers (effect reregister)
			c.old = fs.readfile(A.overlay);
			c.effect = 'reregister';
			c.owner = 'omcid';
			if (c.src == null) {
				c.new = null;
				c.note = 'the persona overlay removed: omcid answers by its shipped device profiles again';
			}
			else {
				const txt = fs.readfile(c.src);
				if (txt == null || length(txt) > 32768) {
					push(errors, sprintf('%s: %s %s', c.target, c.src, (txt == null) ? 'cannot be read' : 'is larger than 32 KiB'));
					continue;
				}
				const r = sh(argv_cmd([ A.omcid, '--check-persona', c.src ]), 30);
				let v = null;
				try { v = json(trim(r.out)); } catch (e) { v = null; }
				if (type(v) != 'object') {
					push(errors, sprintf('%s: omcid could not check %s (exit %d)', c.target, c.src, r.rc));
					continue;
				}
				if (!v.ok) {
					push(errors, sprintf('%s: the overlay is refused: %s', c.target, (type(v.overlay) == 'object' &&
						v.overlay.error) ? v.overlay.error : (v.error ?? 'omcid\'s loader refused it')));
					continue;
				}
				c.new = txt;
				c.note = sprintf('the persona overlay %s (sha256 %s), checked by omcid\'s own loader', c.src,
					(type(v.overlay) == 'object') ? v.overlay.sha256 : '?');
			}
		}
		c.olt_visible = rereg(c);
	}
	F.uci_done(cu);
	// the uci routes: the option's door, and the variable its owner writes kept as a derived change
	const derived = [];
	for (let u in uci_routes(changes)) {
		for (let c in changes)
			if (c.kind == 'uci' && (c.target == 'uci:' + u.gate || c.target == 'uci:' + u.option ||
			    (u.pending && c.cfg == split(u.gate, '.')[0]))) {
				c.door = u.door;
				c.note = (c.note ? c.note + '; ' : '') + u.what;
			}
		if (u.unknown) {
			push(errors, ENV_UNREADABLE + sprintf(': the old value of %s cannot be saved, so nothing is written', u.variable));
			continue;
		}
		if (u.writes == null || index(map(derived, (x) => x.name), u.variable) >= 0)
			continue;
		const e = env_all();
		const d = { k: length(changes) + length(derived), target: 'env:' + u.variable, kind: 'env', name: u.variable, op: 'set',
			old: e.vars[u.variable] ?? null, new: u.writes, effect: 'uboot', owner: null, door: u.door, derived: true,
			note: 'not written by the trial itself (' + u.what + '): its old value is kept with the trial, and its revert restores it' };
		d.olt_visible = rereg(d);
		push(derived, d);
	}
	for (let d in derived)
		push(changes, d);
	for (let c in changes)
		if (c.door && DOORS[c.door].trial && !accept[c.door])
			needs[c.door] = true;
	const kr = key_refusals(changes);
	if (kr[''])
		push(errors, kr['']);
	for (let c in changes) {
		const why = (c.kind == 'uci') ? kr[c.cfg + '.' + c.sec + '.' + c.opt] : null;
		if (why) {
			push(errors, sprintf('%s: the value is not accepted: %s', c.target, why));
			c.note = 'not accepted: ' + why;
		}
	}
	return { needs: keys(needs), errors: errors, warning: warning };
}

// ---------------------------------------------------------------------------------------------- changes: write one value
// the value now (for the changed-since rule): { ok, v } — ok false = it cannot be read (UNKNOWN: the revert writes nothing then)
function now_value(c) {
	if (c.kind == 'uci') {
		const cu = F.uci_cursor(P);
		const v = uci_get(cu, c);
		F.uci_done(cu);
		return { ok: true, v: v };
	}
	if (c.kind == 'env') {
		const e = env_get(c.name);
		return { ok: e.ok, v: e.value };
	}
	if (c.kind == 'file') return { ok: true, v: fs.readfile(ROOT + c.path) };
	if (c.kind == 'persona') return { ok: true, v: fs.readfile(A.overlay) };   // W1091: absent = null
	if (c.kind == 'cancel') return { ok: true, v: c.new };      // (the pending action: nothing reads it back; the revert cancels it)
	return { ok: true, v: svc_state(c.name) };
}

function same(a, b) {
	return sprintf('%J', a) == sprintf('%J', b);
}

// write value v for change c. announce: the config.change event (not at boot). -> null, or the error
function put(c, v, announce) {
	if (c.kind == 'persona') {
		// W1091 (TASKS #695): the overlay's text back (absent = removed), then omcid reads it: its reload (`ubus call omcid
		// reload`; omcid re-registers for the new answers). Not running (or at boot): it reads the file when it starts
		let ok = true;
		if (v == null)
			ok = fs.unlink(A.overlay) || !fs.stat(A.overlay);
		else
			ok = write_atomic(A.overlay, v, 0644);
		if (!ok)
			return 'cannot write ' + A.overlay;
		if (announce)
			F.bus_call(P, 'omcid', 'reload', {});
		return null;
	}
	if (c.kind == 'file') {
		// a configuration file a `run` changed: its saved text back (absent = removed), then the change announced to its owner
		let ok = true;
		if (v == null)
			ok = fs.unlink(ROOT + c.path) || !fs.stat(ROOT + c.path);
		else
			ok = write_atomic(ROOT + c.path, v, c.mode ?? 0644);
		if (!ok)
			return sprintf('cannot write %s', c.path);
		if (announce && substr(c.path, 0, 12) == '/etc/config/')
			F.bus_call(P, 'service', 'event', { type: 'config.change', data: { package: substr(c.path, 12) } });
		return null;
	}
	if (c.kind == 'cancel') {
		const r = sh(argv_cmd(c.argv), 60);
		return (r.rc == 0) ? null : sprintf('%s failed (exit %d)', join(' ', c.argv), r.rc);
	}
	if (c.kind == 'uci') {
		const cu = F.uci_cursor(P);
		// (one statement per call: `x ? (cu.c.delete(…) ?? true) : …` crashes this ucode's compiler — SIGSEGV, 2026-10-28)
		let ok = true;
		if (v == null)
			cu.c.delete(c.cfg, c.sec, c.opt);
		else
			ok = cu.c.set(c.cfg, c.sec, c.opt, v);
		if (ok !== false)
			ok = cu.c.commit(c.cfg);
		F.uci_done(cu);
		if (!ok)
			return sprintf('cannot write /etc/config/%s', c.cfg);
		if (announce)
			F.bus_call(P, 'service', 'event', { type: 'config.change', data: { package: c.cfg } });
		return null;
	}
	if (c.kind == 'env') {
		// ONE writer for every U-Boot variable a trial may change (fw_setenv: the redundant copies, its lock); the boot
		// variables never get here (the door table refuses them in try)
		const r = sh(argv_cmd((v == null) ? [ A.fw_setenv, c.name ] : [ A.fw_setenv, c.name, v ]), 120);
		return (r.rc == 0) ? null : 'the boot loader settings could not be written (fw_setenv failed)';
	}
	const r = sh(argv_cmd([ ROOT + '/etc/init.d/' + c.name, (v == 'running') ? 'start' : 'stop' ]), 60);
	return (r.rc == 0) ? null : sprintf('/etc/init.d/%s %s failed', c.name, (v == 'running') ? 'start' : 'stop');
}

// ---------------------------------------------------------------------------------------------- revert one experiment
// e: the experiment record; by: person / timer / boot / switch. -> { restored, kept, failed }
function restore_all(e, by, force) {
	const res = { restored: [], kept: [], failed: [] };
	const announce = by != 'boot';
	const chs = e.changes ?? [];
	for (let i = length(chs) - 1; i >= 0; i--) {
		const c = chs[i];
		// TASKS #672: a rules file an older image's journal holds — the rules language is gone, nothing here can restore it
		if (c.kind == 'rules') {
			c.outcome = 'revert-failed';
			push(res.failed, { target: c.target, why: 'the rule files were removed with the rules language: nothing to restore' });
			continue;
		}
		const old = c.old;
		const nv = now_value(c);
		if (!nv.ok) {
			// W1032 F4: unknown is never "absent" — nothing is written over a value that could not be read
			c.outcome = 'revert-failed';
			push(res.failed, { target: c.target, why: ENV_UNREADABLE + ': nothing restored' });
			continue;
		}
		const cur = nv.v;
		if (same(cur, old)) {
			c.outcome = 'restored';
			push(res.restored, { target: c.target, from: shown(c.target, cur), to: shown(c.target, old) });
			continue;
		}
		// restored only while it holds what the experiment wrote — or, for an experiment that never left `applying`, either
		if (!same(cur, c.new) && !force) {
			c.outcome = 'changed-since';
			push(res.kept, { target: c.target, why: 'changed-since: it was changed after the experiment wrote it' });
			continue;
		}
		const err = put(c, old, announce);
		if (err) {
			c.outcome = 'revert-failed';
			push(res.failed, { target: c.target, why: err });
		}
		else {
			c.outcome = 'restored';
			push(res.restored, { target: c.target, from: shown(c.target, cur), to: shown(c.target, old) });
		}
	}
	// omcid not running after the restore (procd gave up on a crash loop): started again — never at boot (it has not started yet)
	if (announce && e.before && e.before.omcid_running && omcid_pid() == null && fs.stat(A.config_onu)) {
		sh(argv_cmd([ A.config_onu, 'omcid_restart_process', 'agent' ]), 60);
		res.restarted = [ 'omcid' ];
	}
	return res;
}

function close_open(e, outcome, why, by) {
	history_append(entry_of(e, outcome, why, { by_close: by }));
	fs.unlink(A.open);
	fs.unlink(A.verdict);
}

function do_revert(e, by, why, force, from_old) {
	if (!from_old) {
		e.state = 'reverting';
		jwrite(A.open, e);
		test_stop('after-reverting');
	}
	const r = restore_all(e, by, force);
	const outcome = length(r.failed) ? 'revert-failed' : length(r.kept) ? 'partly' : 'reverted';
	if (outcome == 'revert-failed') {
		// a revert that could not restore everything closes NOTHING: the open journal stays (revert-failed: the boot step retries)
		// and a kept record stays where it is, revertible again (W1037: a kept record's failed revert deleted it, so nothing was
		// left to restore from — what was restored reads `restored` at the next try)
		if (!from_old) {
			e.state = 'revert-failed';
			jwrite(A.open, e);
		}
		logline(sprintf('experiment %s could not be reverted: %s', e.id, r.failed[0].why));
		return { ok: false, code: 'revert-failed', id: e.id, error: sprintf('%s could not be restored: %s', r.failed[0].target,
			r.failed[0].why), restored: r.restored, kept: r.kept, failed: r.failed, rc: 6 };
	}
	if (from_old) {
		history_append(entry_of(e, outcome, why, { by_close: by }));
		fs.unlink(A.old + '/' + e.id + '.json');
	}
	else
		close_open(e, outcome, why, by);
	logline(sprintf('experiment %s %s by %s%s', e.id, outcome, by, why ? ': ' + why : ''));
	return { ok: length(r.failed) == 0, code: outcome, id: e.id, restored: r.restored, kept: r.kept, failed: r.failed,
		restarted: r.restarted ?? [], error: length(r.failed) ? r.failed[0].why : null, rc: length(r.failed) ? 6 : 0 };
}

// ---------------------------------------------------------------------------------------------- the attempt budget
// THE ATTEMPT RULE is fixes.uc's (attempt_gate: the OLT's verdicts, the limits, the cool-down — one copy, the assistant's too).
// Every agent re-registration is AUTOMATED (the cool-down holds it). counted false (no re-registration, or one the OLT cannot see):
// no gate. what: apply | undo; undo_of: the id an undo takes back (its refused apply passes at once). dry: report, never refuse
// -> { n, limit (dry only), warning, …the gate's counts }; a limit not acknowledged = the refusal (rc 3 attempt-limit)
function attempts_check(counted, ack, what, undo_of, dry) {
	const st = D.read_state(P);
	if (!counted)
		return { n: F.attempts_24h(st), limit: null, warning: null };
	const g = F.attempt_gate(P, st, { what: what, automated: true, undo_of: undo_of, ack: !!ack });
	if (g.limit && !dry)
		refuse(3, 'attempt-limit', attempt_ask(g), { attempts_24h: g.n, limit: g.limit, retry_in_s: g.retry_in_s });
	return g;
}

// THE ATTEMPT RULE is fixes.uc's (line_state / olt_sees / attempt_apply / attempt_undo — one copy, the assistant's too): a
// re-registration counts only where the OLT sees it; an unseen apply is marked on the record and counted at its undo
function attempt_apply(id, rec) {
	const st = D.read_state(P);
	if (F.attempt_apply(P, st, 'agent:' + id, rec))
		F.state_save(P, st);
}

function locked(fn) {
	rails();
	if (!F.lock(P))
		refuse(4, 'busy', 'another assistant or agent action is running; try again in a few seconds');
	HELD = true;
	let r = null;
	try { r = fn(); } catch (e) { r = { ok: false, code: 'internal', error: 'the agent API failed: ' + e.message, rc: 6 }; }
	if (HELD) {
		F.unlock(P);
		HELD = false;
	}
	return r;
}

// ---------------------------------------------------------------------------------------------- try
function cmd_try(args) {
	const o = opts_parse(args, OPTS.try);
	if (!length(o.words))
		refuse(2, 'usage', 'try needs at least one CHANGE (TARGET=VALUE)');
	const max_s = int(conf('max_revert_after', '' + MAX_REVERT_S)) || MAX_REVERT_S;
	const rev = secs(o.revert_after, '--revert-after', max_s) ?? (int(conf('revert_after', '' + DEFAULT_REVERT_S)) || DEFAULT_REVERT_S);
	const hb = secs(o.heartbeat, '--heartbeat', max_s);
	if (o.permanent && (o.revert_after || o.keep_if_held || o.heartbeat))
		refuse(2, 'usage', '--permanent has no revert time: leave out --revert-after, --keep-if-held and --heartbeat');
	if (o.note != null && length(o.note) > 200)
		refuse(2, 'usage', '--note takes at most 200 characters');
	const changes = map(o.words, (w, k) => parse_change(w, k));
	const r = locked(() => {
		const open = readjson(A.open);
		if (type(open) == 'object' && o.join != open.id)
			return { ok: false, code: 'experiment-open', error: sprintf('experiment %s is open: confirm or revert it first, or add to it ' +
				'with --join %s', open.id, open.id), id: open.id, rc: 6 };
		if (o.join && type(open) != 'object')
			return { ok: false, code: 'nothing-open', error: sprintf('no open experiment %s to join', o.join), rc: 7 };
		const p = plan(changes, o.accept);
		const line = snapshot();
		const costs = costs_of(changes, line, !!o.permanent);
		if (length(p.errors))
			return { ok: false, code: 'refused', error: p.errors[0], errors: p.errors, rc: 6, changes: map(changes, view_of) };
		const counted = costs.counted;
		const view = map(changes, view_of);
		const needs_reboot = length(filter(changes, (c) => c.effect == 'next_boot' || c.effect == 'uboot')) > 0;
		// A DRY RUN NEVER REFUSES what an acknowledgement would pass (W1042 8h: a dry run of the calibration import answered rc 3):
		// it writes nothing, so it REPORTS the flags the real call would need — needs[]: each door's --accept-one-way, and
		// --i-understand when the attempt limit would ask for it
		if (o.dry_run) {
			const at = attempts_check(counted, o.i_understand, 'apply', null, true);
			const need = map(p.needs, (d) => '--accept-one-way=' + d);
			const asks = [];
			if (length(p.needs))
				push(asks, ask_owner(p.needs, null, 'pass ' + join(' ', need)));
			if (at.limit) {
				push(need, '--i-understand');
				push(asks, attempt_ask(at));
			}
			return { ok: true, code: 'dry-run', changes: view, attempts_24h: at.n, needs_reboot: needs_reboot, warning: at.warning,
				costs: costs, needs: need, ask: length(asks) ? join(' ', asks) : null, rc: 0 };
		}
		if (length(p.needs))
			return { ok: false, code: 'needs-ack', needs: map(p.needs, (d) => '--accept-one-way=' + d), rc: 3,
				changes: view, costs: costs,
				error: ask_owner(p.needs, null, 'pass ' + join(' ', map(p.needs, (d) => '--accept-one-way=' + d))) };
		const at = attempts_check(counted, o.i_understand, 'apply', null);
		// nothing to change
		if (!length(filter(changes, (c) => !same(c.old, c.new))))
			return { ok: true, code: 'unchanged', changes: view, attempts_24h: at.n, rc: 0 };
		const now = uptime_ms() ?? 0;
		let e = open;
		if (!e) {
			e = { version: 1, kind: 'experiment', id: next_id(), state: 'applying', unit: fingerprint(), boot: boot_id(),
				started_s: time(), started_up_ms: now, started_boot: boot8(), start_n: length(changes),
				applied_up_ms: now, revert_after_s: rev, permanent: !!o.permanent,
				keep_if_held: !!o.keep_if_held, across_reboot: !!o.across_reboot || needs_reboot, boots_kept: 0,
				reboot_announced: false, heartbeat_s: hb ?? 0, note: o.note, by: 'person', before: line, changes: [] };
		}
		else {
			e.state = 'applying';
			// (the events' `joined` record: when, on which boot, how many changes this call added)
			e.joins = [ ...(e.joins ?? []), { up_ms: now, boot: boot8(), n: length(changes) } ];
			if (o.revert_after) e.revert_after_s = rev;
			if (needs_reboot || o.across_reboot) e.across_reboot = true;
		}
		// W1032 F7: a module whose journal cannot be proven its own (no flash unique ID and no calibration to fingerprint) gets no
		// revert from a reboot nobody announced — said here, not only in a syslog line at that boot
		const unproven = (type(e.unit) == 'object' && e.unit.uid == null && e.unit.calibration == null) ?
			'this module has neither a readable flash unique ID nor a calibration to fingerprint its journal with: a reboot nobody ' +
			'announced moves this trial aside instead of reverting it (the timer, revert and the switch still revert it)' : null;
		const warning = join_warn(at.warning, unproven);
		for (let c in changes) {
			push(e.changes, { target: c.target, kind: c.kind, cfg: c.cfg, sec: c.sec, opt: c.opt, name: c.name,
				op: c.op, old: c.old, new: c.new, effect: c.effect, owner: c.owner, door: c.door, derived: c.derived });
		}
		// TASKS #679 (c): a credential trial (the GPON serial, the PLOAM password, the LOID pair — a CRED target the OLT reads at
		// registration) reverts at the OLT's FIRST refusal, not on the timer's later triggers: the revert timer reads this flag
		// (ag_timer.c) — every discovery window repeats a refused credential, and only taking it back stops it (W1050 §4.3)
		if (length(filter(e.changes, (c) => !!CRED[c.target] && !HIDDEN_ONLY[c.target] && !same(c.old, c.new))))
			e.credential = true;
		// TASKS #692 (W1090): a ROUTER-SIDE trial (what the router's frames meet: uvlan, tvlan, mgmt_vlan) is judged by the
		// service as well — the timer reads omcid's service-level check (service_map.json service_check): the router's own DHCP /
		// PPPoE requests answered = better, asked and never answered = revert; the PLOAM state alone always read "held"
		if (length(filter(e.changes, (c) => !!ROUTER_SIDE[c.target] && !same(c.old, c.new))))
			e.router_side = true;
		if (!jwrite(A.open, e))
			return { ok: false, code: 'failed', error: 'cannot write the journal ' + A.open + ' (flash full?)', rc: 6 };
		test_stop('after-applying');
		for (let c in changes)
			if (c.target == 'env:goi_config') {
				const back = readjson(A.open);
				const mine = filter(back.changes, (x) => x.target == 'env:goi_config');
				if (!length(mine) || mine[length(mine) - 1].old !== c.old) {
					fs.unlink(A.open);
					return { ok: false, code: 'failed', error: 'the stored copy of goi_config does not read back the same: nothing written', rc: 6 };
				}
			}
		// apply, in order; a failure undoes this call's changes (reverse) and closes it
		const base = length(e.changes) - length(changes);
		for (let i = 0; i < length(changes); i++) {
			const c = e.changes[base + i];
			if (same(c.old, c.new) || c.derived) continue;        // (a derived change is its owner's write: kept, never made here)
			const err = put(c, c.new, true);
			if (!err)
				test_stop('after-change-' + (i + 1));
			if (err) {
				const sub = { id: e.id, changes: slice(e.changes, base, base + i + 1), before: e.before };
				restore_all(sub, 'person', true);
				if (base == 0) {
					e.changes = slice(e.changes, 0, base + i + 1);
					history_append(entry_of(e, 'apply-failed', err));
					fs.unlink(A.open);
				}
				else {
					// back to the trial it was, WITH its timer (W1032 F6: the timer stopped at the join's `applying` and this path
					// never started it again) — every write of `trial` is followed by timer('start')
					e.changes = slice(e.changes, 0, base);
					e.state = 'trial';
					jwrite(A.open, e);
					timer('start');
				}
				render_doc();
				return { ok: false, code: 'failed', error: sprintf('%s: %s; the changes of this call were undone', c.target, err), rc: 6 };
			}
		}
		// (an apply the OLT cannot see — O1 — is marked on the journal and counted at the close if the line came back)
		if (costs.reregistrations)
			attempt_apply(e.id, e);
		const view2 = map(changes, view_of);
		if (e.permanent) {
			e.state = 'kept';
			mkdir_p(A.old, 0700);
			jwrite(A.old + '/' + e.id + '.json', e);
			close_open(e, 'kept', 'permanent', e.by);
			prune_old(e.id);
			render_doc();
			return { ok: true, code: 'applied', id: e.id, changes: view2, trial: null, attempts_24h: at.n + (counted ? 1 : 0),
				needs_reboot: needs_reboot, warning: warning, costs: costs, rc: 0 };
		}
		const now2 = uptime_ms() ?? now;
		e.state = 'trial';
		if (!open || o.revert_after)
			e.deadline_up_ms = now2 + e.revert_after_s * 1000;
		if (hb != null) e.heartbeat_s = hb;
		if (o.keep_if_held) e.keep_if_held = true;
		jwrite(A.open, e);
		test_stop('after-trial');
		timer('start');
		render_doc();
		logline(sprintf('experiment %s %s: %s', e.id, open ? 'joined' : 'started', join(', ', map(changes, (c) => c.target))));
		return { ok: true, code: 'applied', id: e.id, changes: view2, attempts_24h: at.n + (counted ? 1 : 0), needs_reboot: needs_reboot,
			trial: { revert_in_s: int((e.deadline_up_ms - now2 + 999) / 1000), keep_if_held: e.keep_if_held,
				across_reboot: e.across_reboot, heartbeat_s: e.heartbeat_s },
			warning: needs_reboot ? ((warning ? warning + '; ' : '') + 'a change takes effect at the next boot: this trial survives one ' +
				'announced reboot (omng agent do reboot)') : warning,
			revert_costs: counted ? 'a revert of this trial is another re-registration attempt' : null, costs: costs, rc: 0 };
	});
	reply(r.rc, r);
}

// ---------------------------------------------------------------------------------------------- confirm / revert / extend
function pick_id(want) {
	const open = readjson(A.open);
	if (want != null && !match(want, /^E[0-9]{1,6}$/))
		refuse(2, 'usage', sprintf('"%s" is not an experiment id (E<number>)', want));
	return { open: (type(open) == 'object') ? open : null, want: want };
}

// WHO CLOSED IT is never a caller's word (W1022 98-100: `--by timer` / `--by switch` were accepted from the agent's HTTP login
// and the history then named a forged closer). A person's confirm / revert (`omng agent confirm|revert`, the rpcd methods) is
// always `person`; the system's closes come from WHO runs them: the revert timer (ag_timer.c) and the switch going off
// (`omng agent off`, agent.c) execute this program's `close` verb directly — no `omng agent` verb and no rpcd method reaches
// it — and the boot step is `boot` (agent.c cmd_boot, once per boot).

// keep the open trial; by: person | timer (the timer's --keep-if-held verdict)
function keep_open(want, by) {
	const p = pick_id(want);
	if (!p.open || (p.want && p.want != p.open.id))
		return { ok: false, code: 'nothing-open', error: p.want ? sprintf('%s is not the open experiment', p.want)
			: 'no experiment is open', rc: 7 };
	const e = p.open;
	if (e.state != 'trial')
		return { ok: false, code: 'not-trial', error: sprintf('experiment %s is %s, not on trial', e.id, e.state), rc: 6 };
	e.state = 'kept';
	mkdir_p(A.old, 0700);
	jwrite(A.old + '/' + e.id + '.json', e);
	close_open(e, 'kept', (by == 'timer') ? 'kept-by-verifier' : null, by);
	prune_old(e.id);
	if (by != 'timer') timer('stop');
	render_doc();
	return { ok: true, code: 'kept', id: e.id, rc: 0 };
}

// the attempts a revert spends — THE attempt rule's undo (fixes.uc attempt_undo): only where the OLT sees it, after an apply it
// did not see. Never refused by a count; the cool-down is undo_gate's
function count_undo(e) {
	if (!length(filter(e.changes ?? [], rereg)))
		return;
	const st = D.read_state(P);
	if (F.attempt_undo(P, st, 'agent:' + e.id, e))
		F.state_save(P, st);
}

// MAY THIS REVERT RE-REGISTER NOW (TASKS #679 b): a revert that the OLT will see is an automated attempt — the agent's own revert,
// and the timer's at the trial's DEADLINE — so it waits for the apply's outcome (the cool-down: accepted, or 10 min), unless the
// OLT REFUSED the change it takes back (then at once). Never held back: the timer's other triggers (the line or omcid broken, the
// heartbeat, the OLT refusing new credentials — trigger refused, which first stores that verdict on the apply's attempt: the
// timer saw it from the driver), the switch going off (the owner), the boot. -> null = go, else the refusal object (rc 3)
function undo_gate(e, by, trigger, ack) {
	if (!length(filter(e.changes ?? [], rereg)) || !F.olt_sees(F.line_state(P)))
		return null;
	const st = D.read_state(P);
	// the timer's refusal candidate: THE attempt rule counts the CONSECUTIVE real rejections (after our Password, the LOID verdict)
	// since the apply and its last accepted O5; the credential trial reverts at REJECT_K (an OLT may reject a correct one for a few
	// windows, then admit it). O7 (disabled) reverts by itself: the OLT switched the module off, no window will come.
	// Fewer = the trial goes on (rc 3 pending; the timer asks again at the next fall)
	if (by == 'timer' && (trigger == 'refused' || trigger == 'disabled')) {
		const n = (trigger == 'refused') ? F.attempt_rejections(P, st, 'agent:' + e.id) : F.REJECT_K;
		if (n < F.REJECT_K)
			return { ok: false, code: 'pending', rc: 3, id: e.id,
				error: sprintf('the OLT rejected the change %d time(s) in a row; it reverts at %d: the trial goes on', n, F.REJECT_K) };
		if (F.attempt_mark(st, 'agent:' + e.id, 'refused'))
			F.state_save(P, st);
	}
	if (!(by == 'person' || (by == 'timer' && trigger == 'deadline')))
		return null;
	const g = F.attempt_gate(P, st, { what: 'undo', automated: true, undo_of: 'agent:' + e.id, ack: !!ack });
	if (!g.limit)
		return null;
	return { ok: false, code: 'attempt-limit', rc: 3, id: e.id, attempts_24h: g.n, limit: g.limit, retry_in_s: g.retry_in_s,
		error: (by == 'person') ? attempt_ask(g) : sprintf('the revert waits for the outcome of the change it takes back (%d s at most)',
			g.retry_in_s) };
}

// what an experiment id names when it is neither open nor kept: closed (and how), or never made
function closed_why(id) {
	let last = null;
	for (let h in history_lines())
		if (type(h) == 'object' && h.id == id)
			last = h;
	if (last == null) {
		const n = int(trim(fs.readfile(A.seq) ?? '0'));
		return { ok: false, code: 'no-such-experiment', rc: 7, error: sprintf('there is no experiment %s (%s)', id,
			n ? sprintf('the newest is E%d', n) : 'none was made yet') };
	}
	if (last.kind != 'experiment' && last.outcome == 'done')
		return { ok: false, code: 'not-revertible', rc: 7, error: sprintf('%s is a %s that changed nothing the API keeps, so there ' +
			'is nothing to undo', id, (last.kind == 'run') ? 'command run' : 'recorded action') };
	if (last.outcome == 'kept' || (last.kind == 'run' && last.revertible))
		return { ok: false, code: 'not-revertible', rc: 7, error: sprintf('%s was kept, but its old values are no longer kept ' +
			'(the oldest go first beyond 32 KiB)', id) };
	return { ok: false, code: 'not-revertible', rc: 7, error: sprintf('%s is closed already: %s%s (omng agent history --id %s)', id,
		last.outcome ?? 'closed', last.by_close ? ' by ' + last.by_close : '', id) };
}

// a PERSON's --why is free text: it joins the record's note (class personal — in a report only with the user's consent, never in
// an issue, never in a log line; W1032 F8: as `why`, class diagnostic, it reached the no-consent report and the public issue body).
// `why` holds the system's own reasons only (the timer's, the boot's, the switch's: fixed texts of this tree)
function person_note(e, text) {
	if (text != null && text != '')
		e.note = (e.note != null && e.note != '') ? e.note + ' | revert: ' + text : 'revert: ' + text;
}

// undo the open experiment (or a kept one by id); by: person | timer | switch; trigger (the timer's): deadline | refused | null;
// ack: the person's --i-understand (the cool-down)
function revert_open(want, by, why, force, trigger, ack) {
	const p = pick_id(want);
	const sys_why = (by == 'person') ? null : why;
	if (p.open && (!p.want || p.want == p.open.id)) {
		const held = undo_gate(p.open, by, trigger, ack);
		if (held)
			return held;
		if (by == 'person') person_note(p.open, why);
		count_undo(p.open);
		const res = do_revert(p.open, by, sys_why, !!force, false);
		if (by != 'timer' && res.code != 'revert-failed') timer('stop');
		render_doc();
		return res;
	}
	if (p.want) {
		const rec = readjson(A.old + '/' + p.want + '.json');
		if (type(rec) != 'object')
			return closed_why(p.want);
		const held = undo_gate(rec, by, trigger, ack);
		if (held)
			return held;
		if (by == 'person') person_note(rec, why);
		count_undo(rec);
		const res = do_revert(rec, by, sys_why, !!force, true);
		render_doc();
		return res;
	}
	return { ok: false, code: 'nothing-open', error: 'no experiment is open (name a confirmed one: revert E<n>)', rc: 7 };
}

function cmd_confirm(args) {
	const o = opts_parse(args, OPTS.confirm);
	if (length(o.words) > 1)
		refuse(2, 'usage', 'confirm takes at most one experiment id');
	const r = locked(() => keep_open(o.words[0], 'person'));
	reply(r.rc, r);
}

function cmd_revert(args) {
	const o = opts_parse(args, OPTS.revert);
	if (length(o.words) > 1)
		refuse(2, 'usage', 'revert takes at most one experiment id');
	const r = locked(() => revert_open(o.words[0], 'person', o.why, o.force, null, o.i_understand));
	reply(r.rc, r);
}

// `close revert timer|switch [--why TEXT] [--trigger deadline|refused]` · `close keep timer`: the system's closes (above); never an
// API verb. --trigger (the timer's): deadline = the trial's time ran out (the cool-down may hold it: rc 3, the timer calls again);
// refused = the OLT refused the trial's new credentials (ag_timer.c: seen from the driver — stored on the apply's attempt)
function cmd_close(args) {
	const o = opts_parse(args, OPTS.close);
	const act = o.words[0], by = o.words[1];
	if (length(o.words) != 2 || !((act == 'revert' && (by == 'timer' || by == 'switch')) || (act == 'keep' && by == 'timer')))
		refuse(2, 'usage', 'close revert timer|switch [--why TEXT] [--trigger deadline|refused|disabled], or close keep timer');
	if (o.trigger != null && !(by == 'timer' && act == 'revert' && index([ 'deadline', 'refused', 'disabled' ], o.trigger) >= 0))
		refuse(2, 'usage', '--trigger is the timer\'s revert only: deadline, refused or disabled');
	const r = locked(() => (act == 'keep') ? keep_open(null, by) : revert_open(null, by, o.why, false, o.trigger, false));
	reply(r.rc, r);
}

function cmd_extend(args) {
	const o = opts_parse(args, OPTS.extend);
	const max_s = int(conf('max_revert_after', '' + MAX_REVERT_S)) || MAX_REVERT_S;
	const add = secs(o.by, '--by', max_s);
	if (add == null)
		refuse(2, 'usage', 'extend needs --by SECONDS');
	const r = locked(() => {
		const p = pick_id(o.words[0]);
		if (!p.open || (p.want && p.want != p.open.id) || p.open.state != 'trial')
			return { ok: false, code: 'nothing-open', error: 'no experiment on trial to extend', rc: 7 };
		const now = uptime_ms() ?? 0;
		let dl = max(p.open.deadline_up_ms ?? now, now) + add * 1000;
		let warning = null;
		if (dl - now > max_s * 1000) {
			dl = now + max_s * 1000;
			warning = sprintf('a trial runs at most %d s from now', max_s);
		}
		p.open.deadline_up_ms = dl;
		jwrite(A.open, p.open);
		render_doc();
		return { ok: true, code: 'extended', id: p.open.id, revert_in_s: int((dl - now + 999) / 1000), warning: warning, rc: 0 };
	});
	reply(r.rc, r);
}

// ---------------------------------------------------------------------------------------------- do / run
// the moment an action or a command STARTS, on both clocks of a history line (entry_of's rule: wall s + uptime ms of that boot)
function started_now() {
	return { s: time(), up_ms: uptime_ms(), boot: boot8() };
}

// a history line of an action / a command: `start` = started_now() taken BEFORE it ran — its close is now (W1044 O2: both were
// stamped at the write, so a run answered `running` over HTTP showed no duration in history)
function action_entry(kind, id, by, why, extra, start) {
	const up = uptime_ms();
	const h = { id: id, kind: kind, by: by, note: why, started_s: start.s, closed_s: time(), started_up_ms: start.up_ms,
		started_boot: start.boot, closed_up_ms: up, closed_boot: boot8(), boot: start.boot, outcome: 'done', revertible: false,
		changes: [] };
	for (let k in (extra ?? {})) h[k] = extra[k];
	return h;
}

function cmd_do(args) {
	// no door here: booting or flashing another slot is not an action (TASKS #670 removed the boot-once trial and these stubs);
	// a slot write goes through `run`, behind the slot door
	const o = opts_parse(args, OPTS.do);
	const act = o.words[0];
	if (length(o.words) != 1 || !act)
		refuse(2, 'usage', 'do takes one ACTION: reregister, restart:SERVICE, reboot');
	const r = locked(() => {
		let counted = false;
		if (act == 'reregister' || act == 'reboot' || act == 'restart:omcid') counted = true;
		else if (!match(act, /^restart:[a-z0-9_.-]{1,40}$/))
			return { ok: false, code: 'usage', error: sprintf('unknown action "%s" (reregister, restart:SERVICE, reboot)', act), rc: 2 };
		if (act == 'restart:omci_agent')
			return { ok: false, code: 'refused', error: 'omci_agent runs the revert timer: restarting it is never needed', rc: 6 };
		const at = attempts_check(counted && F.olt_sees(F.line_state(P)), o.i_understand, 'apply', null);
		const id = next_id();
		const start = started_now();
		let rc = 0, detail = null;
		if (act == 'reregister') {
			const b = F.bus_call(P, 'omcid', 'reregister', { by: 'agent' });
			rc = (b.status == 0) ? 0 : 1;
			detail = (b.status == 0) ? null : 'omcid did not answer';
		}
		else if (act == 'restart:omcid') {
			rc = sh(argv_cmd([ A.config_onu, 'omcid_restart_process', 'agent' ]), 60).rc;
		}
		else if (substr(act, 0, 8) == 'restart:') {
			const s = substr(act, 8);
			if (!fs.stat(ROOT + '/etc/init.d/' + s))
				return { ok: false, code: 'refused', error: sprintf('there is no service %s', s), rc: 6 };
			rc = sh(argv_cmd([ ROOT + '/etc/init.d/' + s, 'restart' ]), 120).rc;
		}
		if (counted) attempt_apply(id, null);
		if (act == 'reboot') {
			const open = readjson(A.open);
			if (type(open) == 'object' && open.state == 'trial' && open.across_reboot) {
				open.reboot_announced = true;
				jwrite(A.open, open);
			}
			history_append(action_entry('action', id, 'person', o.why, { action: act, rc: 0 }, start));
			render_doc();
			// (the caller's --why stays in the history's note: reboot_unit's reason reaches syslog and the reboot record, both in a
			// report without consent — W1032 F8)
			const rr = sh(argv_cmd([ A.reboot_unit, 'reboot_unit', '--why', 'the agent API (omng agent do reboot, ' + id + ')' ]), 30);
			return { ok: rr.rc == 0, code: rr.rc == 0 ? 'done' : 'failed', id: id, action: act, rc: rr.rc == 0 ? 0 : 6,
				error: rr.rc == 0 ? null : 'the reboot could not be started', attempts_24h: at.n + 1,
				warning: (type(open) == 'object' && !open.across_reboot) ? sprintf('experiment %s is open without --across-reboot: the ' +
					'boot reverts it', open.id) : at.warning };
		}
		history_append(action_entry('action', id, 'person', o.why, { action: act, rc: rc }, start));
		render_doc();
		return { ok: rc == 0, code: rc == 0 ? 'done' : 'failed', id: id, action: act, rc: rc == 0 ? 0 : 6,
			error: rc == 0 ? null : (detail ?? sprintf('%s failed (exit %d)', act, rc)), attempts_24h: at.n + (counted ? 1 : 0),
			warning: at.warning };
	});
	reply(r.rc, r);
}

// the shared lock kept FRESH while a long command runs (fixes.uc's lock() takes over a lock older than 60 s, so a `run` holding it
// longer would lose it to the next caller): a background shell touches the lock directory every 20 s while this process lives
// and the directory exists, then ends by itself
function lock_keeper() {
	const pid = int(split(trim(fs.readfile('/proc/self/stat') ?? '0'), ' ')[0] ?? '0');
	if (pid > 0)
		sh(sprintf('(while [ -d %s ] && kill -0 %d 2>/dev/null; do touch -c %s 2>/dev/null; sleep 20; done) >/dev/null 2>&1 ' +
			'</dev/null &', q(P.lock), pid, q(P.lock)), 5);
}

function cmd_run(args) {
	const o = opts_parse(args, OPTS.run);
	const words = o.rest ?? [];
	if (length(o.words) || !length(words))
		refuse(2, 'usage', 'run takes the command after --: omng agent run -- COMMAND ARGS');
	const tmo = secs(o.timeout, '--timeout', 600) ?? 60;
	if (owner_only(words))
		refuse(6, 'refused', OWNER_SENTENCE);
	rails();
	// THE LOCK (W1032 F9: run took none — two at once could take one id, overwrite each other's record and lose a history line):
	// held from the doors to the record, the command included, so a concurrent try / confirm / revert answers busy and the
	// revert timer waits for it (ag_timer.c: busy is no failure)
	const r = locked(() => {
		const scan = door_scan(words);
		const doors = scan.doors;
		const missing = filter(doors, (d) => !o.accept[d]);
		if (length(missing))
			return { ok: false, code: 'needs-ack', rc: 3, needs: map(missing, (d) => '--accept-one-way=' + d),
				error: ask_owner(missing, 'the command: ' + join('; ', scan.why), 'pass ' + join(' ', map(missing,
					(d) => '--accept-one-way=' + d))) };
		// THE RAIL (RUN_SAVE): the state the command rewrites, read before it runs — a read that fails runs nothing (W1032 F4:
		// unknown is never "absent")
		const sv = run_saves(words);
		let env0 = null;
		if (sv.env) {
			const x = env_read();
			if (!x.ok)
				return { ok: false, code: 'failed', rc: 6, error: ENV_UNREADABLE + ': what the command would change there could not ' +
					'be saved, so it was not run' };
			env0 = x.vars;
		}
		const cfg0 = sv.config ? config_read() : null;
		const id = next_id();                       // (reserved before the command: under the lock, never taken twice)
		lock_keeper();
		const dir = fs.mkdtemp(ROOT + '/tmp/agent_run.XXXXXX');
		const start = started_now();
		const t0 = start.up_ms ?? 0;
		const started_s = start.s;
		const x = sh(sprintf('%s >%s 2>%s </dev/null', argv_cmd(words), q(dir + '/out'), q(dir + '/err')), tmo);
		const out = fs.readfile(dir + '/out') ?? '', err = fs.readfile(dir + '/err') ?? '';
		fs.unlink(dir + '/out');
		fs.unlink(dir + '/err');
		fs.rmdir(dir);
		const cmdline = join(' ', words);
		// what it changed: each a change with its old and new value, as a trial's (the revert's changed-since rule then applies)
		const changes = [];
		let warning = null;
		if (env0) {
			let env1 = env_read();
			for (let i = 0; i < 2 && !env1.ok; i++) {
				sleep(2000);
				env1 = env_read();
			}
			if (!env1.ok)
				warning = ENV_UNREADABLE + ' after the command: what it changed there is not known, so it cannot be reverted';
			else
				for (let k in sort(uniq([ ...keys(env0), ...keys(env1.vars) ])))
					if (env0[k] != env1.vars[k])
						push(changes, { target: 'env:' + k, kind: 'env', name: k, op: 'set', old: env0[k], new: env1.vars[k],
							effect: 'uboot' });
		}
		if (cfg0) {
			const cfg1 = config_read();
			for (let k in sort(uniq([ ...keys(cfg0), ...keys(cfg1) ])))
				if (cfg0[k]?.text != cfg1[k]?.text)
					push(changes, { target: 'file:' + k, kind: 'file', path: k, mode: cfg0[k]?.mode ?? 0644, old: cfg0[k]?.text,
						new: cfg1[k]?.text, effect: 'live' });
		}
		if (sv.cancel && x.rc == 0)
			push(changes, { target: 'cmd:' + join(' ', sv.cancel), kind: 'cancel', argv: sv.cancel, old: 'cancelled', new: 'pending',
				effect: 'next_boot' });
		let kept = length(changes) > 0;
		if (kept) {
			const e = { version: 1, kind: 'run', id: id, state: 'kept', unit: fingerprint(), boot: boot_id(), started_s: started_s,
				started_up_ms: t0, started_boot: start.boot, by: 'person', note: o.why, argv: substr(cmdline, 0, 400), changes: changes };
			mkdir_p(A.old, 0700);
			if (!jwrite(A.old + '/' + id + '.json', e))
				kept = false;
			else
				prune_old(id);
		}
		history_append(action_entry('run', id, 'person', o.why, { rc: x.rc, argv: substr(cmdline, 0, 400), revertible: kept,
			changes: [ ...map(doors, (d) => ({ target: 'door:' + d, kind: 'door', door: d })), ...map(changes, (c) => change_view(c)) ] },
			start));
		render_doc();
		return { ok: true, code: 'done', id: id, exit: x.rc, duration_ms: (uptime_ms() ?? t0) - t0,
			stdout_tail: substr(out, -4096), stderr_tail: substr(err, -4096), doors: doors, revertible: kept,
			saved: map(changes, (c) => c.target), warning: join_warn(kept ? sprintf('what it changed is kept: omng agent revert %s undoes it',
				id) : null, warning), rc: 0 };
	});
	reply(r.rc, r);
}

// ---------------------------------------------------------------------------------------------- boot (step A)
function cmd_boot(args) {
	opts_parse(args, {});
	const e = readjson(A.open);
	if (type(e) == 'object') {
		rails();
		// one announced reboot: the trial goes on from this boot (the window restarts — the engine's rule)
		if (e.state == 'trial' && e.across_reboot && e.reboot_announced && (e.boots_kept ?? 0) < 1) {
			e.boots_kept = (e.boots_kept ?? 0) + 1;
			e.reboot_announced = false;
			e.boot = boot_id();
			const now = uptime_ms() ?? 0;
			e.applied_up_ms = now;
			e.deadline_up_ms = now + (e.revert_after_s ?? DEFAULT_REVERT_S) * 1000;
			e.before = snapshot();
			jwrite(A.open, e);
			logline(sprintf('experiment %s kept for the boot it announced; it reverts in %d s unless confirmed', e.id, e.revert_after_s));
		}
		else {
			const why = (e.state == 'trial') ? 'the module restarted without an announced reboot' :
				sprintf('the module restarted while the experiment was %s', e.state);
			do_revert(e, 'boot', why, false, false);
		}
	}
	render_doc();
	exit(0);
}

// ---------------------------------------------------------------------------------------------- main
// NO WRITE IS LEFT HALF-DONE BY A SIGNAL (W1032 F5: the HTTP door's 28-s kill left a change written with no record, no timer and
// the lock held): TERM, HUP, INT and PIPE are noted and the verb runs to its end — its journal, its timer, the lock given back —
// then exits as it would have. A handler (never "ignore") so the commands this program starts get the default actions back at
// exec, and run's command still stops at its --timeout / a Ctrl-C. Only SIGKILL or a power cut can stop it mid-way: the boot step
// resolves the journal then (agent.c cmd_boot).
let SIGNALED = null;
function on_signal(n) {
	SIGNALED = n;
}
for (let sg in [ 'TERM', 'HUP', 'INT', 'PIPE' ])
	signal(sg, on_signal);

const verb = ARGV[0];
const rest = slice(ARGV, 1);
VERB = verb;
if (index(rest, '--json') >= 0) JSON_OUT = true;
if (verb == 'try') cmd_try(rest);
else if (verb == 'confirm') cmd_confirm(rest);
else if (verb == 'revert') cmd_revert(rest);
else if (verb == 'extend') cmd_extend(rest);
else if (verb == 'do') cmd_do(rest);
else if (verb == 'run') cmd_run(rest);
else if (verb == 'boot') cmd_boot(rest);
else if (verb == 'close') cmd_close(rest);
else if (verb == 'doc') { render_doc(); exit(0); }
else refuse(2, 'usage', sprintf('unknown verb "%s"', verb ?? ''));
