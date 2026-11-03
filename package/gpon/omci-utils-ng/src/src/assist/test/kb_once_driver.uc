// SPDX-License-Identifier: GPL-2.0-only
// kb_once_driver.uc — #658 F2 (W910): ONE knowledge base per process. OMCI_ASSIST_LIB is a copy of the assistant's files whose
// kb.uc is a counting wrapper (global.KB_LOADS + 1, then the real kb.uc); ARGV[0] = a scenario root whose OLT names itself,
// ARGV[1] = handed | lazy. Prints { after_load, after_run, after_run2, olt_vendor_name } — KB_LOADS at each point:
//   handed  the caller loads kb.uc once and hands it to diagnose.uc (use_kb), as rpcd's luci.gpon does: 1, 1, 1
//   lazy    nothing is handed in: 0 after loading the modules (no load at module load), 1 after the first diagnosis, still 1
'use strict';
const LIB = getenv('OMCI_ASSIST_LIB');
global.KB_LOADS = 0;
const F = loadfile(LIB + '/fixes.uc')();
const D = F.D;
if (ARGV[1] == 'handed')
	D.use_kb(loadfile(LIB + '/kb.uc')());
const out = { after_load: global.KB_LOADS };
const d = D.run({ root: ARGV[0] });
out.after_run = global.KB_LOADS;
D.run({ root: ARGV[0] });
out.after_run2 = global.KB_LOADS;
out.olt_vendor_name = d.olt ? d.olt.vendor_name : null;
out.error = d.error ?? null;
print(sprintf('%J\n', out));
