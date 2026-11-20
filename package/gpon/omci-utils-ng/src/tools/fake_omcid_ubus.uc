// SPDX-License-Identifier: GPL-2.0-only
// fake_omcid_ubus.uc — a scripted `omcid` ubus object for the consumers' tests (TASKS #632 N1.1-N1.5; tools/ubus_box.py starts it
// beside the image's ubusd in a qemu box). It answers the methods of OUR omcid's API (STATUS_SCHEMA §26) from a STATE FILE the
// test writes, read again at every call (a test changes the MIB, the facts or a fault between two calls without a restart):
//
//   ucode fake_omcid_ubus.uc DIR        DIR/spec.json  {"methods": [names to publish], "object"?: name} — fixed at start ("an
//                                                      older omcid" = without status / mib.state / mib.dump / me.get; another
//                                                      object name = no `omcid` object while ubusd runs)
//                                       DIR/state.json {"status": {…}, "dump": {gen, seq, data_sync, omcc, me_count, mes, classes},
//                                                       "mib_state": {…} (else derived from dump; quiet_ms default 600000),
//                                                       "reregister": {…}, "busy": {method: n}, "fail": {method: ubus status},
//                                                       "services": the Service Map (TASKS #672; default {ok false}),
//                                                       "profile_resolve": the draft preview's answer (W1230; default: the
//                                                       empty draft's — same, nothing to plan),
//                                                       "sleep_ms": {method: ms}, "page_max": bytes (a page's size when the
//                                                       caller names none; default 262144), "seq_bump_after_pages": n (the MIB
//                                                       moves once, after the n-th page), "seq_bump_every_page": true (it moves
//                                                       after every page that has a next one: a paging never completes),
//                                                       "seq_bump_after_state": true (it moves right after the next mib.state, once)}
//                                       DIR/calls.jsonl one line per call {m, args}; DIR/ready once published
// mib.dump pages like omcid (DESIGN_N1 §2.7): MEs in the dump's order until the page would pass max_bytes (default 262144; measured
// on the JSON text, not blobmsg — a page boundary may differ from the real daemon's), a cursor "<gen>:<seq>:<index>", a stale
// cursor -> {ok: false, error: "changed"}; classes / values / meta as the daemon's (D38: no mask_secret). me.get = one ME of the dump (+
// name, gen, seq; refused for an asked attribute the dump does not hold). busy: the next n calls of that method answer
// {ok: false, error: "busy"}. fail: the method returns that ubus status. sleep_ms: the reply waits (a hung omcid).
'use strict';

import { readfile, writefile } from 'fs';
import * as ubus from 'ubus';
import * as uloop from 'uloop';

const DIR = ARGV[0] ?? '/tmp/fake_omcid';
const spec = json(readfile(DIR + '/spec.json') ?? '{"methods":[]}');
// the model itself: fake_omcid_api.uc (one model for this door and the in-process one, #658 W910)
const API = loadfile(sourcepath(0, true) + '/fake_omcid_api.uc')()(DIR);

// the argument policies (the daemon's are wider — any integer width; these are what the consumers send)
const ARGS = {
	'mib.dump': { cursor: '', max_bytes: 0, classes: [], values: true, meta: true },
	'me.get': { class: 0, inst: 0, attrs: [], interval: 0 },
	'reregister': { by: '', reason: '' },
	'reload': { by: '', dry_run: true, credentials: true },
	'profile_resolve': { set: {} },   // W1230
};

uloop.init();
let conn = ubus.connect();
if (!conn) { warn('fake_omcid_ubus: no ubusd\n'); exit(2); }
let methods = {};
for (let name in spec.methods) {
	let nm = name;
	methods[nm] = { call: (req) => API.answer(nm, req.args) };
	if (ARGS[nm]) methods[nm].args = ARGS[nm];
}
let obj = conn.publish(spec.object ?? 'omcid', methods);   // spec.object: another name = "no omcid object" with ubusd up
if (!obj) { warn('fake_omcid_ubus: publish failed: ' + ubus.error() + '\n'); exit(2); }
writefile(DIR + '/ready', '1\n');
uloop.run();
