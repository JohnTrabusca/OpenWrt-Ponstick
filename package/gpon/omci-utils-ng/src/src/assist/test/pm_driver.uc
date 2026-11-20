// SPDX-License-Identifier: GPL-2.0-only
// pm_driver.uc — TASKS #592 (W768): diagnose.uc's refusal meanings for a list of answers, the way a caller with no recording
// asks (explain_refusals): stdin = { "list": [answers], "service_map": <a Service Map with a service on this stick's port> } -> the
// explained list (assist_test.py: the `pm` meaning against omcid's own table, src/mib/me751.json)
'use strict';
const D = loadfile(getenv('OMCI_ASSIST_LIB') + '/diagnose.uc')();
const inp = json(require('fs').stdin.read('all'));
print(sprintf('%J\n', D.explain_refusals(inp.list, { svcmap: inp.service_map, trace: { available: false, records: [] } })));
