// SPDX-License-Identifier: GPL-2.0-only
// fake_bus_srv.uc — fake_bus.uc's objects (service, omci_ngd) published on a real ubusd for the assistant's CLI sandboxes
// (#658 F10, W910; assist_test.py Sandbox): ucode fake_bus_srv.uc ROOT SOCKET — writes <ROOT>/fake_bus/ready once published.
'use strict';
import * as ubus from 'ubus';
import * as uloop from 'uloop';
import { writefile, mkdir } from 'fs';

const ROOT = ARGV[0], SOCK = ARGV[1];
const B = loadfile(sourcepath(0, true) + '/fake_bus.uc')();
const OBJ = {
	service: { event: { type: '', data: {} } },
	omci_ngd: { live: { since: 0, slow: false, slow_since: 0, watch: false } },
};
uloop.init();
const conn = ubus.connect(SOCK);
if (!conn) { warn('fake_bus_srv: no ubusd at ' + SOCK + '\n'); exit(2); }
const keep = [];
for (let o, ms in OBJ) {
	const methods = {};
	for (let m, args in ms) {
		const on = o, mn = m;
		methods[mn] = { args: args, call: (req) => { const a = B.answer(ROOT, on, mn, req.args); return a.st ? a.st : a.r; } };
	}
	const h = conn.publish(o, methods);
	if (!h) { warn(sprintf('fake_bus_srv: publish %s failed: %s\n', o, ubus.error())); exit(2); }
	push(keep, h);
}
mkdir(ROOT + '/fake_bus');
writefile(ROOT + '/fake_bus/ready', '1\n');
uloop.run();
