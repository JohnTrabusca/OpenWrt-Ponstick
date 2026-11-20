#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""cli_mutants.py — the command-line (`cli`), ubus-listener and ME 134 UCI / ifup tests can FAIL (TASKS #375, the external interfaces): each MUTANT below
(one needle of src/omcid replaced) must make a NAMED group of checks of the host unit test FAIL; the unmutated build must pass.

    make -C omci-utils-ng test-omcid-mutants          (in MUTANT_TESTS)
    cli_mutants.py --top <omci-utils-ng> --work <dir> --host-cc "<HOSTCC HOST_TEST_FL + omcid includes>" --pure "<lib/ PURE sources + OMCID_PURE_SRC outside src/omcid>"
                   [--only id,id] [--list]

How: every PURE source of the unit test (src/omcid/omcid_*.c minus the device tier, test/*.c, the lib/ PURE sources) is
compiled ONCE to an object; per mutant only the mutated file is recompiled (from a copy under --work) and linked with the
other objects, then build/host-style omcid_test runs with cwd = --top (its fixtures are top-relative). A mutant is CAUGHT
when the test exits non-zero AND a "FAIL <check>" line contains the mutant's group (`cli golden` = a reply or an upstream frame
differs from stock2's captured one; `cli:` / `ubus:` / `ifevent:` / `134 ` / `134 static with no address` / `134 DHCP` / `134 link up` / `134 Get: DNS` / `134 instance 1` / `347 DNS` / `347 DHCPv6 without the enable bit` / `347 static + on-link` / `347 destroy` / `cli s1` / `ploam` / `power:` = the named unit checks;
`ZTE DS` / `65282:` / `pots:` = the last DEFERRED groups' checks, ME 65282 and ME 53, 2026-10-15; `swdl memrule` = ME 7's
capture memory rule, TASKS #622; `fwver:` / `swdl reader` = the End's version readers (OMCID-FIX(swdl cramfs version),
2026-10-17: omcid_test_fwver.c / omcid_test_swdl.c t_swdl_reader); `swdl stream` = the version read on the stream, the same answers
for a kept, a refused and a dropped capture (OMCID-FIX(swdl stream version), W850: omcid_test_swdl.c t_swdl_stream); `swdl loop` = the OLT's
Activate of a REAL slot read back and presented after the re-registration (W868: omcid_test_swdl.c t_swdl_real_slot); `rl:` / `rereg:` / `cred:` = the in-process reload's plan, re-registration sequence and
credentials, TASKS #620, omcid_test_reload.c; `rereg state:` / `UNI map survives` = TASKS #634's state a fresh start has (omcid_test_reload.c t_rereg_state,
omcid_test_alarm.c t_events_link); `omcc a3 and later` = OMCID-FIX(omcc a3 and later), the tester report of
2026-10-17; `Encryption key errors` / `268 key ring` / `310: ` / `336 ` = TASKS #629's later-G.988 attributes; `TASKS #630` = the Set
core's answer to a refused me_update, 3 + the whole Set mask, on the table classes 49 / 301 and the UNI group; `logcap:` = the -l
file's size bound, OMCID-FIX(log size bound), TASKS #636, omcid_test_logcap.c; `ip_hosts` / `134/0 NO_IF` = gpon.onu.ip_hosts' added
ME 134 instances and their missing interface, OMCID-FIX(ip hosts option), W866: omcid_test_config.c t_cfg_ip_hosts, t_rl_plan,
omcid_test_uni.c t_uni_iphost_noif; `309 rows` = the ME 309 / 65531 ACL tables without a row bound, grown under the memory floor, W871:
omcid_test_mcast.c t_mc_309_rows / t_mc_65531_rows; `w874 mib` / `w874 mc` / `w874 171` / `w874 pm` / `w874 misc` / `w874 map` /
`w874 pool` = W874's pools and tables past their static parts, grown under the memory floor: t_w874_* in omcid_test_alarm.c,
_mcast.c, _vlan.c, _pm.c, _misc.c, _bounds.c; `w878 copies` = the ONE table-copy store all table classes share, the misc
group's since W878 — eviction, keying, the 60-s timeout, a failed copy, a Delete: omcid_test_misc.c t_w878_copies; `onu3g:` =
the OEM ONT's refusal of ONU3-G, ME 441 (result 4, every other content byte 0), W936: omcid_test_onu3g.c t_onu3g_oem; `w1035 …` =
the overlay's mechanisms after the r671 review (W1030 F1-F6: R6 per port, a refused write or undo, the LOCAL family's yield, the
LOCAL ids, the HWTC rows, the OLT's Set on its own image, R4's candidate, the compile's upper bound): omcid_test_place.c; `plan:` /
`owner:` / `route:` / `then-own:` / `held:` / `two points` = the router point from the OLT's own plan (the services decide it, one LAN owner, R5's
routing of a point the module lacks, our LOCAL VLAN operation yielding to the OLT's, the hysteresis), TASKS #696: omcid_test_place.c; `omcc 80 and 81`
= OMCC 0x80 / 0x81 at 0x86's bit, TASKS #666: t_eq_omcc, t_fw_omcc, t_fw_omcc_80; `mib build fallback` = the fallback configuration
and the document's mib_fallback, TASKS #666: omcid_test_config.c t_cfg_fallback; `loid verdict` = the OLT's LOID verdict, ME 65530
attribute 4 — its origin, attribute 4 moved, one line per change, the meanings and levels, TASKS #656: omcid_test_misc.c t_misc_65530; `persona` = the
persona mechanism and the FGW6 persona, each OEM answer rule off in turn, TASKS #687: omcid_test_persona.c; `hgu cu` / `hgu veip` /
`hgu ctc` / `untag:` / `check:` / `g1 (TASKS #693)` / `rf:` = W1090's R8 (the OLT's service VLANs passed to the router as they are), the
router-frame observer, the service-level check, the one multicast rule with the core and the RF video service, TASKS #692 / #693 /
#700: omcid_test_place.c; `r9 delivery` = W1131's R9 (the router's untagged frames as the OLT or the owner's PVID has them, never a
VLAN the module chooses; thaad's line tagged as his OLT set it): t_place_r9_delivery; `deliver …` = the owner's delivery choice
judged by what the router receives (W1187, OMCID-FIX(owner delivery first)): t_place_owner_delivery; `deliver prio` = that walk
with the priority the service's frames carry (W1200, the r680 review's M1): t_place_delivery_priority;
`me78 undefined:` / `me78 valid:` = an ME 78 with modes G.988 does not define is stored, never realised, and leaves the owner's
settings placed; a valid one keeps the slot (TASKS #730, W1147): t_place_me78_undefined_modes; the local settings' reason codes
(TASKS #732) are `local:` / `local` checks of t_place_local_state;
`unavailable:` / `observer ok:` / `pre-bridge:` = W1112's observer precondition (no exception
bit unless the redirection rows copy to the exc queues; the bound LAN profile) and W1108 F2's untagged.why before a bridge:
omcid_test_place.c t_untag_unavailable / t_svc_untagged_pre_bridge;
`ety slot` = OMCID-FIX(ety slot), TASKS #703: an ext-VLAN Ethertype code n in custom slot n, code 5 = EAPOL 0x888E, the other words
as read back: omcid_test_vlan.c t_vlan171_ety_slot / t_vlan_find_rule; `tbs driver kept` = OMCID-FIX(driver shapers kept), W1151:
the upstream shapers never take mod_onu's own 64-66: omcid_test_qos.c t_qos_tbs_driver_kept; `g10:` = the Service Map's `ethertype` names,
omcid_test_place.c t_svc_ethertype; `310: read-out` / `api: me.get 310 attr 6` / `onu-g logical: read-out` = the ONE
attribute-validity rule the OLT path and the owner's read-out share (omcid_attr_valid, W1135): omcid_test_mcast.c t_mc_310,
omcid_test_api.c t_api_me_get, omcid_test_equip.c t_eq_onu_g_logical; `tv ` = the TV document and the multicast core's output-only
state behind it, W1150: omcid_test_place.c t_tv_*; `un traffic` = the frames on the GEM ports of a service placed nowhere, the Service Map's `traffic` of it, W1180 (TASKS #754): omcid_test_place.c t_svc_un_traffic; `persona profile` = the version-2 `persona` document — a presented
row, a `from`, the keys, a change's state, a fact's applied flag, the file's brief form (TASKS #734, W1189 packages C0 / C2):
omcid_test_profile.c; `persona resolve <rule>` = the resolver rule by rule (R1-R6), the fixed answers at the dispatcher's first
step, the export, the library document (W1189 package C2): omcid_test_resolve.c; `rl: profile` / `rl: persona` = the reload
plan by the resolved profile's keys: omcid_test_reload.c t_rl_plan_profile / t_rl_plan_persona / t_rl_plan_persona_owner; `ani-g test select` / `336 under the FGW6` = a stack's quirks (the Huawei
ANI-G Test of any select) and the FGW6's ME 336, TASKS #735 / #736: omcid_test_equip.c; `mode ext len` / `persona library` = the
stack's extended answer lengths and their loader, TASKS #745: omcid_test_mode.c t_mode_ext_len, omcid_test_persona.c
t_persona_library; `persona library refuses: <why>` / `persona library format 3` / `persona local` / `persona cache` /
`persona check` / `persona rows` / `persona owner provisional` = library format 3 (TASKS #734, W1189 package C1): each refusal
of the loader by its own sentence, the format-3 fields, the local profiles, the cache's sweep, one profile document checked,
the row grammar, a provisional device never automatic: omcid_test_persona.c t_persona_library / t_persona_local /
t_persona_rows / t_persona_owner; `347 Set attr 15` = ME 347's G.988 attribute 15, TASKS #736: omcid_test_uni.c t_uni_ip6host) —
or the test died (a sanitizer
abort, reported as such). The needle must occur exactly once in its file (else BROKEN PROBE).
rc 0 every mutant caught · 1 a mutant survived or the control failed · 2 BROKEN PROBE (build failed, needle not unique) ·
3 usage (an unknown --only id). All four measured 2026-10-14 (rc 1 with a known-equivalent mutant added to a copy).

Limitations: the SYS tier (omcid_sys_ubus.c / sysglue/: libubus, libuci) is MIPS-only and not in the unit
test; it is exercised by test/cli_xdiff.py against stock2 in the omcid_exec_diff chroot, not mutated here. A mutant that
changes only stock2-invisible state (e.g. a timing constant) cannot be caught by the golden replies and is not listed;
neither are the EQUIVALENT mutants found while writing the list (proved, not just survived):
  · c_strto's `0x` needs a hex digit after it: without the rule "0x" parses as 0 consuming nothing instead of 0 consuming
    "0" — the value is 0 either way and every caller re-parses the rest as nothing (cli_scan) or ignores it (hex words);
  · mec_create's "a failed create leaves no ME" delete: every Create action the vlan_injector classes reach removes its
    own ME on a failure (measured: `mec 47 3 77`, `mec 47 9 …`, `mec 84 2`, `mec 84 9`, `mec 310 9 …`, `mec 311 9 0` all
    leave md equal to stock2's with and without it) — the delete is stock2's contract (@0x40c0a6) kept for a class whose
    action does not; INFERENCE: unreachable today, so no golden step can catch its removal;
  · the ubus listener's AVC-mask test: ME 134's attributes 9..15 all carry 'A' (src/omcid/me_desc/omcid751_me.json), so
    sending without the test is the same frames for the only class the listener writes;
  · ME 49's `need` (bpft_need, W878): an instance holds at most 256 rows (the row index is 8 bits and a Set of a present
    index replaces it, bpft_tbl_set), 256 x 8 = 2,048 B, inside the copy store's 4,096-B static part — without the hook the
    same buffer is used. Kept so the size is the one stock2's tbl_copy mallocs, whatever the counts say.
Retired 2026-10-31 with the code it mutated (TASKS #675): `if_lan_is_host` ("lan" = ME 134 instance 1 — instance 1 has no
interface since OMCID-FIX(ip host via netifd)). Retired 2026-10-15 with the code they mutated (the #375 parity work): `create_code_related` (PROC_ERR of 84 / 310 / 311 -> -11:
those creates answer 3 with no execution bit now, the PARAM_ERR arm — `create_code_param_noexec` mutates it), `med_bare_delete`
and `med_moves_sync` (med runs mib_me_delete directly, as stock2's 0x40741c does — no Delete action, no data sync to put back).
"""
import argparse, os, shlex, shutil, subprocess, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
import test_slots  # noqa: E402

G, C, U, I = "cli golden", "cli:", "ubus:", "ifevent"   # "ifevent" = the ifevent: and the ifevent flow: checks
S1, P, W = "cli s1", "ploam", "power:"   # the coverage wave's unit checks (omcid_test_cli.c t_cli_s1 / t_cli_power_shedding,
                                        # omcid_test_ploam.c + omcid_test_mcast.c t_mcc_ploam_leave_o5)
H = "134 "                     # ME 134's unit checks (test/omcid_test_uni.c t_uni_iphost: the netifd requests, the Set result)
ZD, ZM, PO = "ZTE DS", "65282:", "pots:"   # the last DEFERRED groups (2026-10-15): omcid_test_mcast.c t_zte_api / t_zte_me,
                                           # omcid_test_pots.c t_pots
MR = "swdl memrule"            # TASKS #622 follow-up (2026-10-15): ME 7's capture memory rule (omcid_test_swdl.c t_swdl_memory)
FV, SR = "fwver:", "swdl reader"   # 2026-10-17: the cramfs version reader (omcid_test_fwver.c) and the End's reader chain (swdl.c)
SS = "swdl stream"             # W850: OMCID-FIX(swdl stream version) — the same answers kept / refused / dropped (t_swdl_stream)
SL = "swdl loop"               # W868: the OLT's Activate of a REAL slot survives the re-registration (t_swdl_real_slot; the recorded
                               # sessions' t_swdl_loop_recorded runs only with OMCID_SWDL_LOOP_RECORDINGS: make test-omcid-swdl-loop)
RL, RR, CR = "rl:", "rereg:", "cred:"   # TASKS #620: omcid_test_reload.c t_rl_plan / t_rereg_seq + t_rereg_rebuild / t_rereg_cred
LO = "lan order:"              # TASKS #620 (bench r654, W795): t_rereg_lan_order — the REAL teardown + build vs the line-off window
RS = "rereg state:"            # TASKS #634 (W802): t_rereg_state — the state a fresh start has (the meter record, SCE, queue, notify)
OA = "omcc a3 and later"      # tester report 2026-10-17: OMCID-FIX(omcc a3 and later) — t_eq_omcc / t_fw_omcc / t_fw_omcc_later
ID = "ident"                   # TASKS #621 (W797): the identity omcid sets — "ident:" / "ident sw:" checks (t_cfg_identity, t_eq_ident, t_swdl_ident_presented)
LD, LD6 = "loid:", "65530: "   # D37 (W804): the LOID pair UCI first — t_cfg_loid's "loid:" checks, t_misc_65530's "65530: " ones
LV = "loid verdict"           # TASKS #656 (W992): t_misc_65530's OLT LOID verdict checks (origin, attribute 4 moved, line, meanings)
# TASKS #629 (8.19.3's later-G.988 attributes): ME 341 attr 7 (omcid_test_pm.c), ME 268 attr 10 (omcid_test_qos.c
# t_qos_gemctp_keyring), ME 310 attr 7 (omcid_test_mcast.c t_mc_310), ME 336's capability bound + OMCC 0xA4 layout
# (omcid_test_equip.c t_eq_dyn_pwr_later)
KE, KR, PV, DP = "Encryption key errors", "268 key ring", "310: ", "336 "
# TASKS #630: stock2's one Set core answers a failed me_update with 3 + the WHOLE Set mask (@0x42a032-0x42a03e) — the table
# classes' Set (49 / 301, omcid_test_misc.c t_misc_49) and the UNI group's (omcid_test_uni.c t_uni_pptp_set)
T6 = "TASKS #630"
# TASKS #632 N1.0: the ubus API's rt side (omcid_ubusapi.c, omcid_test_api.c) — the renderer, the cursor, the generation pair
API = "api:"
FA = "facts:"                  # TASKS #632 N1.1 (W806): t_api_facts — omcid.json's session / mib_state / olt
# W866 (TASKS #633 MT1): gpon.onu.ip_hosts — "ip_hosts" = t_cfg_ip_hosts (reader, loader, document) + t_rl_plan's ip_hosts
# checks; "134/0 NO_IF" = t_uni_iphost_noif (an added instance has no interface: init, Set, Get, ifup event, shutdown)
IH, NI = "ip_hosts", "134/0 NO_IF"
# W871 (TASKS #648 (2)): the ME 309 / 65531 ACL tables' growth under the memory floor (omcid_test_mcast.c t_mc_309_rows /
# t_mc_65531_rows; the recorded session's t_mc_309_recorded runs only with OMCID_MOP_RECORDINGS: make test-omcid-mop-rows)
MO = "309 rows"                  # (t_mc_309_rows: every check named "309 rows: …")
# W874 (TASKS #648 (4) + the omcid-wide census): every pool / table past its static part grows under the memory floor —
# omcid_test_alarm.c t_w874_mib, omcid_test_mcast.c t_w874_mc_inst / _rows / t_w874_mcc_groups, omcid_test_vlan.c t_w874_vlan,
# omcid_test_pm.c t_w874_pm, omcid_test_misc.c t_w874_misc, omcid_test_bounds.c t_w874_pool / t_w874_map
W8B, W8C, W8V, W8P, W8X, W8M, W8L = "w874 mib", "w874 mc", "w874 171", "w874 pm", "w874 misc", "w874 map", "w874 pool"
# W878 (TASKS #652): the ONE table-copy store every table class shares, the misc group's included — stock2's 5 slots (the keyed
# slot, else the first invalid, else the FIRST valid evicted), the 60-s timeout re-armed per use, a failed copy's slot valid with
# no timeout, a Delete leaving the copies (omcid_test_misc.c t_w878_copies)
W878 = "w878 copies"
# W923: stock2 me_alarm_set's ARC reads through me_attr_get (the getters) and its me_attr_write = me_data_write (whole-ME read,
# validate, the class's update with the mask, the store, the AVC) — omcid_test_alarm.c t_w923_arc_reads ("w923 arc"), and the
# link / init scenarios the internal write serves (t_events_link "link: unknown speed", t_events_link_init "init: uninitialised")
W923, W923L, W923I = "w923 arc", "link: unknown speed", "init: uninitialised -> op state 1"
# W936 (TASKS #664): the OEM ONT's refusal of ONU3-G (ME 441) — result 4, mask 0, every content byte 0 (CIG MecMgr's receive
# path) — omcid_test_onu3g.c t_onu3g_oem; the recorded session's t_onu3g_recorded runs only with OMCID_ONU3G_RECORDINGS:
# make test-omcid-onu3g
O3 = "onu3g:"
# TASKS #666 (W945): OMCID-FIX(omcc 80 and 81) — 0x80 / 0x81 at 0x86's bit (omcid_test_equip.c t_eq_omcc, omcid_test_mib.c t_fw_omcc /
# t_fw_omcc_80: every known version x every fixture template builds and reports itself); OMCID-FIX(mib build fallback)'s pure half —
# the fallback configuration and the document's mib_fallback (omcid_test_config.c t_cfg_fallback; the daemon's half is
# tools/omcid_exec_diff/fallback_mutants.py, make test-omcid-fallback-mutants)
O8, FB = "omcc 80 and 81", "mib build fallback"
PE = "persona"                 # TASKS #687 (W1064): omcid_test_persona.c's checks (each one is named "persona ...")
AC = "accept"                  # TASKS #689 (W1066): omcid_test_accept.c's checks (each one is named "accept ...")
MD = "mode"                    # W1079: omcid_test_mode.c's checks (each one is named "mode ...")
AT = "ani-g test select"        # TASKS #735 (W1159): omcid_test_equip.c t_mode_anig_select
D6 = "336 under the FGW6"      # TASKS #736 (W1159): omcid_test_equip.c t_persona_dyn_pwr
XL = "mode ext len"            # TASKS #745 (W1163): omcid_test_mode.c t_mode_ext_len (the stack's extended answer lengths)
PL = "persona library"         # TASKS #745 (W1163): omcid_test_persona.c t_persona_library (the ext_lengths fact's loader)
PP = "persona profile"         # TASKS #734 (W1189 package C0): omcid_test_profile.c — the version-2 `persona` document
R15 = "347 Set attr 15"        # TASKS #736 (W1163): omcid_test_uni.c t_uni_ip6host (G.988's attribute 15 of ME 347)
ES, G10 = "ety slot", "g10:"   # TASKS #703 (W1104): OMCID-FIX(ety slot) — omcid_test_vlan.c; the Service Map name — t_svc_ethertype
TV = "tv "                     # W1150: the TV document — omcid_test_place.c t_tv_* (each check is named "tv ...")
TK = "tbs driver kept"         # W1151: OMCID-FIX(driver shapers kept) — omcid_test_qos.c t_qos_tbs_driver_kept
AS = "asked "                  # W1158 (TASKS #738): what the OLT asked — omcid_test_asked.c (each check is named "asked ...")

# the re-registration's step 2 (the teardown, line on) + step 3 (the switch-off), and step 6 (the switch-on) + step 7 (the
# build): the two ORDER mutants move a MIB step into the line-off window
# step 3 (TASKS #672 (3): omng_line_leave, the one leave of the line)
_RR_OFF = ("\t/* 3: the line off (and read back off) — omng_line_leave, the one leave (TASKS #672 (3)) */\n\tif (r->line == 1) {\n"
           "\t\tconst struct omng_line_ops lo = { rr_line_ioctl, NULL, ctx };\n"
           "\t\tstruct omng_line_res lr;\n"
           "\t\t(void)omng_line_leave(&lo, OMNG_LINE_REREGISTER, false, &lr);\n"
           "\t\ttoff = rr_now(ops);           /* the line went off: step 6's gap counts from here */\n"
           "\t\tr->dg = lr.dg;\n"
           "\t\tr->down = lr.line_asked && lr.line_off;\n\t\tif (!r->down)\n"
           "\t\t\tr->up = line_get(ctx) == 1;   /* never switched off: whatever it reads is what it is */\n\t}\n")
_RR_TD = ("\tomcid_notify_enable(false);\n\tif (ops && ops->teardown)\n\t\tops->teardown(ops->user);\n"
          + _RR_OFF)
_RR_TD_LATE = ("\tomcid_notify_enable(false);\n"
               + _RR_OFF + "\tif (ops && ops->teardown)\n\t\tops->teardown(ops->user);\n")
_RR_ON = ("\t/* 6: the line back on, OMCID_REREG_GAP_MS after it went off at the earliest; one retry */\n\tif (r->down) {\n"
          "\t\tu64 now = rr_now(ops);\n\t\tif (now - toff < OMCID_REREG_GAP_MS)\n"
          "\t\t\trr_sleep(ops, (u32)(OMCID_REREG_GAP_MS - (now - toff)));\n"
          "\t\tr->up = line_set(ctx, 1) && line_get(ctx) == 1;\n\t\tif (!r->up) {\n\t\t\tr->retried = true;\n"
          "\t\t\trr_sleep(ops, OMCID_REREG_GAP_MS);\n\t\t\tr->up = line_set(ctx, 1) && line_get(ctx) == 1;\n\t\t}\n\t}\n")
_RR_C7 = "\t/* 7: the new MIB built, the line on again: ME 11's create enables its LAN port (omcid_reload.h THE RULE; W795) */\n"
_RR_BUILD = "\tr->build_rc = ops && ops->build ? ops->build(ops->user) : 0;\n"
# (id, file, needle, replacement, the FAIL group that must appear)
MUTANTS = [
    # ---- lib_cli's request handling (omcid_cli_request / exec_cmd)
    ("nul_not_end", "omcid_cli.c", "\twhile (p < end && *p) {\n\t\tchar *line = p", "\twhile (p < end) {\n\t\tchar *line = p", C),
    ("blank_line_stops", "omcid_cli.c", "\t\tif (!*line)\n\t\t\tcontinue;", "\t\tif (!*line)\n\t\t\tbreak;", G),
    ("cmd_word_tab_not_end", "omcid_cli.c", "\t\t\twhile (*q && *q != ' ' && *q != '\\t')", "\t\t\twhile (*q && *q != ' ')", G),
    ("no_long_names", "omcid_cli.c", " || str_eq(name, g_cmds[i].lg))", ")", G),
    ("case_blind_names", "omcid_cli.c", "\tname = ws_squeeze(name);",
     "\tname = ws_squeeze(name);\n\tfor (char *z = name; *z; z++)\n\t\tif (*z >= 'A' && *z <= 'Z')\n\t\t\t*z = (char)(*z + 32);", G),
    ("unknown_text", "omcid_cli.c", 'pr(c, "errorcode=-1 (unknown command)\\n");', 'pr(c, "errorcode=-1\\n");', G),
    ("ws_no_lead_strip", "omcid_cli.c", "\twhile (*buf && c_space(*buf))\n\t\tbuf++;", "\twhile (0)\n\t\tbuf++;", G),
    ("ws_keep_runs", "omcid_cli.c", "if (i == 0 && rd[1] != '\\0') {", "if (rd[1] != '\\0') {", G),
    # ---- the help rule (libcli 2.7.2 cmd_check_help)
    ("help_start_only", "omcid_cli.c", "if (p > args && !c_space(p[-1]))", "if (p > args)", G),
    ("help_no_left_edge", "omcid_cli.c", "\t\tif (p > args && !c_space(p[-1]))\n\t\t\tcontinue;\n", "", G),
    ("help_no_right_edge", "omcid_cli.c", "if (p[n] == '\\0' || c_space(p[n]))", "if (1)", G),
    ("help_no_slash_h", "omcid_cli.c", '{ "-h", "--help", "/h", "-?" }', '{ "-h", "--help", "-?" }', G),
    # ---- cli_sscanf / strtol on a 32-bit long
    ("strto_no_octal", "omcid_cli.c", "base = p[0] == '0' ? 8 : 10;", "base = 10;", G),
    ("strtol_no_clamp", "omcid_cli.c", "return ovf || v > 0x7fffffffull ? 0x7fffffffu : (u32)v;", "return (u32)v;", G),
    ("strtoul_no_neg", "omcid_cli.c", "return neg ? 0u - (u32)v : (u32)v;", "return (u32)v;", G),
    ("scan_no_end_stop", "omcid_cli.c", "\t\tif (!*s)\n\t\t\tbreak;\n\t\tp++;", "\t\tp++;", G),
    ("scan_empty_not_counted", "omcid_cli.c", "\t\ts = e;\n\t\tif (bits == 16)", "\t\tif (e == s)\n\t\t\tbreak;\n\t\ts = e;\n\t\tif (bits == 16)", G),
    # ---- the hex words of rmr / meads
    ("hex_tab_separates", "omcid_cli.c", "\t\twhile (*p && *p != ' ')\n\t\t\tp++;", "\t\twhile (*p && *p != ' ' && *p != '\\t')\n\t\t\tp++;", G),
    ("hex_base10", "omcid_cli.c", "buf[n++] = (u8)c_strtol(t, NULL, 16);", "buf[n++] = (u8)c_strtol(t, NULL, 10);", G),
    ("hex_skip_one_less", "omcid_cli.c", "\t\tif (skip) {\n\t\t\tskip--;", "\t\tif (skip > 1) {\n\t\t\tskip--;", G),
    ("rmr_limit_plus1", "omcid_cli.c", "\t\tif (n >= max)\n\t\t\treturn -1;", "\t\tif (n > max)\n\t\t\treturn -1;", C),
    # ---- md / mda / meg (the dumps vlan_me, model.uc, mib.uc, pon_watch read)
    ("md_count", "omcid_cli.c", '"Found %d Managed Entities in the MIB:\\n", (int)n);', '"Found %d Managed Entities in the MIB:\\n", (int)n + 1);', G),
    ("md_hidden", "omcid_cli.c", 'pr(c, " (hidden)");', 'pr(c, " (hid)");', G),
    ("meg_no_legend", "omcid_cli.c", 'pr(c, "%serrorcode=%d\\n", omcid_cli_legend, CE_OK);', 'pr(c, "errorcode=%d\\n", CE_OK);', G),
    ("meg_one_arg", "omcid_cli.c", "\tif (k < 2) {\n\t\tpr(c, \"%s\", omcid_cli_usage_meg);", "\tif (k < 1) {\n\t\tpr(c, \"%s\", omcid_cli_usage_meg);", G),
    ("dump_alarms_27", "omcid_cli.c", "for (u32 i = 0; i < 28; i++) {", "for (u32 i = 0; i < 27; i++) {", G),
    ("dump_upload_no_hidden", "omcid_cli.c", 'return ((cprop & OMCID_MP_NO_UPLOAD) || (me->flags & OMCI_ME_F_NO_UPLOAD)) ? "no"',
     'return (cprop & OMCID_MP_NO_UPLOAD) ? "no"', G),
    ("mda_legend", "omcid_cli.c", "\t\t(void)dump_me(c, me->class_id, me->instance, 0, false);\n\tpr(c, \"errorcode=%d\\n\", CE_OK);",
     "\t\t(void)dump_me(c, me->class_id, me->instance, 0, false);\n\tpr(c, \"%serrorcode=%d\\n\", omcid_cli_legend, CE_OK);", C),
    # ---- meadg / meads
    ("meadg_no_size_check", "omcid_cli.c", "\trc = attr_size_get(&c, cls, attr, size);\n\tif (rc == CE_OK)\n\t\trc = me_for_attr",
     "\t(void)attr_size_get(&c, cls, attr, size);\n\trc = CE_OK;\n\tif (rc == CE_OK)\n\t\trc = me_for_attr", G),
    ("meads_more_bytes_ok", "omcid_cli.c", "\t\tif (av[k].nval != (int)size)\n\t\t\treturn CE_PARAM;", "\t\tif (av[k].nval < (int)size)\n\t\t\treturn CE_PARAM;", G),
    ("meads_ignores_writable", "omcid_cli.c", "(!ma || !ma->writable || ma->size != size)", "(!ma || ma->size != size)", G),
    ("meads_no_avc", "omcid_cli.c", "\t\t\t\t(void)omcid_avc_send(ctx, me, (u8)av[k].attr);\n\t\t\t\tif (avc_sent)",
     "\t\t\t\t(void)0;\n\t\t\t\tif (avc_sent)", G),
    # (W906: the three meads needles re-aimed at W896's per-attribute core, omcid_core_attrs_set — since then they matched
    #  nothing and test-omcid-mutants ended BROKEN PROBE at meads_no_avc, so no later mutant ran)
    ("meads_no_sync_write", "omcid_cli.c", "\t\t\t\tmib_data_sync_set(mib, av[k].val[0]);", "\t\t\t\t(void)av;", G),
    ("meads_no_validate", "omcid_cli.c", "\t\tif (exec & mask)\n\t\t\treturn CE_ATTR;", "\t\tif (0)\n\t\t\treturn CE_ATTR;", G),
    ("meads_no_class_validate", "omcid_me_uni.c", "\t*exec_mask |= bad;\n\treturn bad ?", "\t(void)bad;\n\treturn bad ?", G),
    ("update_no_rollback", "omcid_mib.c", "\t\tif (r != OMCI_MR_OK)\n\t\t\tmemcpy(me->data, old, ds);", "\t\t(void)old;", G),
    # ---- mec / med (vlan_injector's recipes)
    ("ord_init_keeps_blanks", "omcid_me_misc.c", "\tmemset(img + 1, 0, 25);\n", "", G),
    ("mec_84_keeps_image", "omcid_cli.c", "\t\tmemset(me->data, 0, OMCID_ME_DATA_MAX);\n\treturn create_code", "\t\t(void)me;\n\treturn create_code", G),
    ("mec_moves_sync", "omcid_cli.c", "\tmib_unlock(mib);\n\tmib_data_sync_set(mib, sync);", "\tmib_unlock(mib);\n\t(void)sync;", G),
    ("mec_exists_code", "omcid_cli.c", "return why == OMCI_MR_INSTANCE_EXISTS ? CE_EXISTS : -4;", "return -4;", G),
    ("create_code_param", "omcid_cli.c", "\tcase OMCI_MR_PARAM_ERR:       return exec ? CE_ATTR : CE_ME;",
     "\tcase OMCI_MR_PARAM_ERR:       return exec ? CE_ERROR : CE_ME;", G),
    ("create_code_param_noexec", "omcid_cli.c", "\tcase OMCI_MR_PARAM_ERR:       return exec ? CE_ATTR : CE_ME;",
     "\tcase OMCI_MR_PARAM_ERR:       return CE_ATTR;", G),
    ("med_missing_ok", "omcid_cli.c", "\tif (!mib_me_find(mib, cls, inst))\n\t\treturn CE_ME;",
     "\tif (!mib_me_find(mib, cls, inst))\n\t\treturn CE_OK;", G),
    ("med_no_space", "omcid_cli.c", "\tpr(c, \"errorcode=%d \\n\", omcid_core_delete(", "\tpr(c, \"errorcode=%d\\n\", omcid_core_delete(", G),
    # ---- rmr / meas / atg / ats / mng
    ("rmr_not_received", "omcid_cli.c", "g_rx ? g_rx(c->ctx, c->mib, frame, (u32)n) : CE_OK", "CE_OK", G),
    ("rmr_error_newline", "omcid_cli.c", 'n = hex_bytes(args, frame, sizeof frame, 0);\n\tif (n < 0) {\n\t\tpr(c, "Parse error: too long command!");\n\t\treturn;\n\t}\n\tpr(c, "errorcode=%d\\n", g_rx',
     'n = hex_bytes(args, frame, sizeof frame, 0);\n\tif (n < 0) {\n\t\tpr(c, "Parse error: too long command!\\n");\n\t\treturn;\n\t}\n\tpr(c, "errorcode=%d\\n", g_rx', C),
    ("rmr_empty_runs", "omcid_cli.c", "\tif (!*args) {\n\t\tpr(c, \"%s\", omcid_cli_usage_rmr);", "\tif (0) {\n\t\tpr(c, \"%s\", omcid_cli_usage_rmr);", G),
    ("meas_no_me_code", "omcid_cli.c", "\tif (rc == -ENOENT)\n\t\trc = CE_ME;", "\tif (rc == -ENOENT)\n\t\trc = CE_ERROR;", G),
    ("meas_bounds_code", "omcid_cli.c", "\telse if (rc == -ERANGE)\n\t\trc = CE_BOUNDS;", "\telse if (rc == -ERANGE)\n\t\trc = CE_ERROR;", G),
    ("meas_alarm_not_byte", "omcid_cli.c", "(u8)alarm, active != 0);", "(u8)(alarm > 255u ? 255u : alarm), active != 0);", G),
    ("atg_default", "omcid_cli.c", "#define CLI_ACTION_TIMEOUT_DEFAULT 900u", "#define CLI_ACTION_TIMEOUT_DEFAULT 90u", G),
    ("ats_no_usage", "omcid_cli.c", 'if (cli_scan(args, "%u", &v) != 1) {\n\t\tpr(c, "%s", omcid_cli_usage_ats);',
     'if (cli_scan(args, "%u", &v) < 0) {\n\t\tpr(c, "%s", omcid_cli_usage_ats);', G),
    ("mng_count", "omcid_cli.c", 'pr(c, "errorcode=%d num=%u \\n", CE_OK, omcid_core_queued());', 'pr(c, "errorcode=%d num=%u \\n", CE_OK, omcid_core_queued() + 1u);', G),
    # ---- the whole-binary coverage wave, slice S1 (2026-10-15): the commands it registered, the PLOAM state arms, ME 133
    ("rec_offset_sum", "omcid_cli.c", "\t\t\tfor (u8 n = 1; n < attr; n++) {", "\t\t\tfor (u8 n = 1; n <= attr; n++) {", G),
    ("rec_version_any_k", "omcid_cli.c", "\t\t*val = ma ? ma->omcc_mask : (attr_info(c->ctx, class_id, cls, (u8)attr, &a) ? 0x3ffu : 0u);\n\t\treturn CE_OK;",
     "\t\tif (!ma)\n\t\t\treturn CE_ATTR;\n\t\t*val = ma->omcc_mask;\n\t\treturn CE_OK;", G),
    ("class_dump_review", "omcid_cli.c", "(cprop & 0x8000u) ? \" review=\\\"x\\\"\" : \"\");", "\"\");", S1),
    ("class_slots_once", "omcid_cli.c", "\tfor (u32 i = 0; i < omcid_stock2_class_order_n && n < cap; i++) {",
     "\tfor (u32 i = 1; i < omcid_stock2_class_order_n && n < cap; i++) {", G),
    ("cg_usage", "omcid_cli.c", "\tif (cli_scan(args, \"%hi\", &cls) != 1) {\n\t\tpr(c, \"errorcode=%d\\n\", CE_ERROR);",
     "\tif (cli_scan(args, \"%hi\", &cls) != 1) {\n\t\tpr(c, \"%s\", omcid_cli_usage_cg);", G),
    ("dbg_ifxos_zero", "omcid_cli.c", "\t\tif (level == 0u)\n\t\t\tlevel = 1u;", "\t\tif (level == 9u)\n\t\t\tlevel = 1u;", G),
    ("dbg_api_row", "omcid_cli.c", "\t*level = module == 2u ? g_api_lvl : module == 9u ? 4u : g_lvl[module];",
     "\t*level = module == 9u ? 4u : g_lvl[module];", S1),
    ("dbg_reset_dance", "omcid_cli.c", "\tif (g_lvl[7] != 4u)\n\t\treturn;", "\tif (g_lvl[7] == 4u)\n\t\treturn;", S1),
    ("vig_api_na", "omcid_cli.c", "\t\tstrlcpy(onu, \"n/a\", sizeof onu);\n\t\tapi = \"n/a\";", "\t\tstrlcpy(onu, \"n/a\", sizeof onu);", S1),
    ("rms_len40", "omcid_cli.c", "\tif (frame[3] == OMCI_DEV_BASELINE && n == 40) {", "\tif (frame[3] == OMCI_DEV_BASELINE && n >= 40) {", G),
    ("rms_unset_byte3", "omcid_cli.c", "\tmemset(frame, 0, sizeof frame);\n\tn = hex_bytes(args, frame, sizeof frame, 0);",
     "\tn = hex_bytes(args, frame, sizeof frame, 0);", S1),
    ("quit_runs_on", "omcid_cli.c", "\t\tif (g_quit)\n\t\t\tbreak;", "\t\tif (0)\n\t\t\tbreak;", S1),
    ("mdx_close_twice", "omcid_cli.c", "\t\tpr(c, \"\\\"/>\\n\");\n\t}\n\tpr(c, \"</me>\\n\");",
     "\t\tpr(c, (a->prop & OMCID_AP_TABLE) ? \"\\\"/>\\n\\\"/>\\n\" : \"\\\"/>\\n\");\n\t}\n\tpr(c, \"</me>\\n\");", S1),
    ("ie_byte", "omcid_me_pm.c", "\tpm.iet = interval_end_time;", "\tpm.iet = (u8)(interval_end_time + 1u);", S1),
    ("o7_timer_2s", "omcid_alarm.c", "g_o7_deadline = g_now + 2000u;", "g_o7_deadline = g_now + 1000u;", P),
    ("o7_from_o0", "omcid_alarm.c", "\tif (cur == 7u) {\n\t\tif (prev == 0u)", "\tif (cur == 7u) {\n\t\tif (prev == 9u)", P),
    ("o7_leave_keeps_timer", "omcid_alarm.c", "\t\tg_o7_deadline = 0;                                  /* OMCID-FIX(o7 timer on leave) */\n", "", P),
    ("estop_no_latch_check", "omcid_alarm.c", "\tif (ctx->run.emerg_stop == state)\n\t\treturn 0;", "\tif (0)\n\t\treturn 0;", P),
    ("o5_leave_any", "omcid_alarm.c", "\tif (prev == 5u && cur != 5u && ctx->mib) {", "\tif (prev == 5u && ctx->mib) {", P),
    ("shed_override_bit", "omcid_powershed.c", "\tif (bits & (1u << ((0u - (u32)pptp->instance) & 31u)))",
     "\tif (bits & (1u << ((u32)pptp->instance & 31u)))", W),
    ("shed_status_bit", "omcid_powershed.c", "\t\tst = shed ? (u16)(st | 0x8000u) : 0u;", "\t\tst = shed ? (u16)(st | 0x4000u) : 0u;", W),
    ("shed_interval_one", "omcid_powershed.c", "rc = timer_add(v == 1 ? 0u : (u32)v * 1000u, PS_SHED);", "rc = timer_add((u32)v * 1000u, PS_SHED);", W),
    # ---- the ubus event decode + ME 134 effect (omcid_ifevent.c)
    # (2026-10-14: blobmsg_parse's type check left this file with the hand-written wire codec — libubox does it now, in
    # sysglue/ubus_glue.c with stock2's policy; what stays here is stock2's handling of the two strings)
    ("ubus_any_action_up", "omcid_ifevent.c", '*up = str_eq(action, "ifup");', '*up = !str_eq(action, "ifdown");', U),
    ("ubus_no_name_cut", "omcid_ifevent.c", "while (n < 16u && n + 1u < ifcap && iface[n])", "while (n + 1u < ifcap && iface[n])", U),
    ("ubus_other_event", "omcid_ifevent.c", 'if (!type || !str_eq(type, "network.interface"))', "if (!type)", U),
    ("ubus_no_action_ok", "omcid_ifevent.c", "if (!iface || !action || !ifcap)", "if (!iface || !ifcap)", U),
    # ---- ME 134 / 347's addressing to netifd (OMCID-FIX(ip host via netifd), TASKS #675: dynamic interfaces, no UCI write)
    ("iph_init_hands_over", "omcid_me_uni.c", "\tif (initializing)\n\t\treturn 0;\n\tiph_apply(nd);", "\tiph_apply(nd);", "134 "),
    ("iph_shutdown_keeps", "omcid_me_uni.c",
     "\t\treturn;   /* OMCID-FIX(ip hosts option): an instance with no interface handed nothing to netifd */\n\tnet_remove(OMCID_NET_IPHOST);",
     "\t\treturn;", "134 "),
    ("iph_static_zero_sent", "omcid_me_uni.c", "\tif (all_zero(nd + 32, 4))\n\t\treturn false;", "", "134 static with no address"),
    ("iph_dhcp_no_clientid", "omcid_me_uni.c", "\t\tif (c->cid[0])\n\t\t\tc->o[c->n++] = (struct omcid_net_opt){ \"clientid\"",
     "\t\tif (0)\n\t\t\tc->o[c->n++] = (struct omcid_net_opt){ \"clientid\"", "134 DHCP"),
    ("iph_link_up_no_readd", "omcid_ifevent.c", "\t\tomcid_iphost_link_up(mib);\n\t\tinst = 0;", "\t\tinst = 0;", "134 link up"),
    ("iph_refresh_not_on_dyn", "omcid_ifevent.c", "\t} else if (str_eq(ifname, OMCID_NET_IPHOST)) {",
     "\t} else if (str_eq(ifname, \"hostx\")) {", "ifevent:"),
    ("iph_resolv_on_host", "omcid_me_uni.c", "resolv_dns(OMCID_NET_IPHOST, 0, d + 64);", "resolv_dns(\"host\", 0, d + 64);",
     "134 Get: DNS"),
    ("iph_lan_bound", "omcid_me_uni.c", "\treturn me->instance == 0 ? \"host\" : NULL;", "\treturn me->instance <= 1 ? \"host\" : NULL;",
     "134 instance 1"),
    ("ip6h_no_enable_gate", "omcid_me_uni.c", "\tif (!(nd[0] & 1u) || (st && all_zero(nd + 48, 16)))", "\tif (st && all_zero(nd + 48, 16))",
     "347 DHCPv6 without the enable bit"),
    ("ip6h_prefix_len_dropped", "omcid_me_uni.c", "snprintf(c->pfx, sizeof c->pfx, \"%s/%u\", p, nd[193]);",
     "snprintf(c->pfx, sizeof c->pfx, \"%s\", p);", "347 static + on-link"),
    ("ip6h_shutdown_keeps", "omcid_me_uni.c", "\t(void)ctx; (void)mib; (void)me;\n\tnet_remove(OMCID_NET_IPHOST6);", "\t(void)ctx; (void)mib; (void)me;",
     "347 destroy"),
    ("uci_dns_no_dedupe", "omcid_me_uni.c", "(all_zero(nd + 80, 16) || memcmp(nd + 80, nd + 96, 16) != 0)", "1", "347 DNS"),
    # the short-content answer lives in the shared Set front since the parity work (omcid_me_base.c omcid_set_front)
    ("set_short_param_err", "omcid_me_base.c", "if (cur + at->size > req->content_len) {\n\t\t\tomcid_set_rsp(rsp, OMCI_MR_PROC_ERR, 0, 0);\n\t\t\t*res = OMCI_MR_PROC_ERR;",
     "if (cur + at->size > req->content_len) {\n\t\t\tomcid_set_rsp(rsp, OMCI_MR_PARAM_ERR, 0, 0);\n\t\t\t*res = OMCI_MR_PARAM_ERR;", H),
    ("if_down_acts", "omcid_ifevent.c", "\tif (!up)\n\t\treturn 0;", "\t(void)up;", I),
    ("if_host_no_refresh", "omcid_ifevent.c", "\t\tomcid_iphost_link_up(mib);\n\t\tinst = 0;",
     "\t\tomcid_iphost_link_up(mib);\n\t\treturn 0;", I),
    ("if_other_ok", "omcid_ifevent.c", "\t\treturn -16;", "\t\treturn 0;", I),
    ("if_dhcp_ignored", "omcid_ifevent.c", "\tif (!(opt & 1u))\n\t\treturn 0;", "\t(void)opt;", I),
    ("if_unchanged_avc", "omcid_ifevent.c", "\tif (memcmp(live, s, a->size) == 0)\n\t\treturn 0;", "", I),
    ("if_no_store", "omcid_ifevent.c", "\tmemcpy(s, live, a->size);\n\tif (omcid_class_avc_mask", "\tif (omcid_class_avc_mask", I),
    ("if_no_reset", "omcid_ifevent.c", "\tmemset(g_shadow, 0, sizeof g_shadow);", "\t(void)g_shadow;", I),
    ("if_baseline_is_read", "omcid_cli.c", "\t\tomcid_ifevent_stored(me, image);", "\t\t(void)0;", I),
    # ---- slice S2 (2026-10-15): the API commands (stock2_cli_api.txt + t_cli_api_*)
    ("pe_no_queue", "omcid_core.c", "\tif (!omcid_notify_enabled() || q.n)\n\t\treturn omcid_core_queue(frame, len);",
     "\tif (q.n)\n\t\treturn omcid_core_queue(frame, len);", G),
    ("failsafe_ignored", "omcid_core.c", "\tif (g_failsafe && omcid_msg_handle_failed()) {", "\tif (0) {", G),
    ("pool_no_cache", "omcid_core.c", "return q.n + (u32)g_retx_held[0] + (u32)g_retx_held[1];", "return q.n;", G),
    ("ims_no_clear", "omcid_cli.c", "c->ctx->iop_mask = (c->ctx->iop_mask | set) & ~clr;", "c->ctx->iop_mask |= set;", G),
    ("ac_code_positive", "omcid_cli.c", "1, cls, inst, attr);\n\t\trc = -1;\n\t} else if (!has_get_handler", "1, cls, inst, attr);\n\t\trc = 1;\n\t} else if (!has_get_handler", G),
    ("aas_attr_unbounded", "omcid_cli.c", "\telse if (attr - 1u >= 16u)\n\t\trc = CE_ATTR;\n", "", G),
    ("meag_no_byte_cut", "omcid_cli.c", "rc = omcid_alarm_get(c->ctx, me, (u8)alarm, &active);", "rc = omcid_alarm_get(c->ctx, me, alarm > 255u ? 255u : (u8)alarm, &active);", G),
    ("swiu_empty_sections", "omcid_cli.c", "rc = swiu_step(c, image, OMCI_ACT_SW_DL_SECTION, sect, 1u + (u32)n, 0);",
     "rc = swiu_step(c, image, OMCI_ACT_SW_DL_SECTION, sect, 1u, 0);", "swiu:"),
    ("swiu_file_code", "omcid_cli.c", "\t\tout(\"ERROR(%d) %s file statistics get failed\\n\", 0, path);\n\t\treturn -1;",
     "\t\tout(\"ERROR(%d) %s file statistics get failed\\n\", 0, path);\n\t\treturn 1;", "swiu:"),
    # ---- ZTE ME 65282's DS translation 0x4438f0 (omcid_api_mcast.c) and the class (omcid_me_mcast.c), 2026-10-15
    ("zte_tpl_swap", "omcid_api_mcast.c", "if (ctrl == 1)\n\t\ttpl = zte_tpl_c1;", "if (ctrl == 1)\n\t\ttpl = zte_tpl_c2;", ZD),
    ("zte_ctrl0_takes_idx", "omcid_api_mcast.c", "\telse\n\t\treturn omci_api_lan_port_ext_vlan_mc_egress_set(ctx, lan, 0, 0);\n\tif",
     "\telse\n\t\ttpl = zte_tpl_c1;\n\tif", ZD),
    ("zte_n_bound_7", "omcid_api_mcast.c", "if (n >= 7u || b.max_vlans < 2u * n)", "if (n > 7u || b.max_vlans < 2u * n)", ZD),
    ("zte_room_n", "omcid_api_mcast.c", "if (n >= 7u || b.max_vlans < 2u * n)", "if (n >= 7u || b.max_vlans < n)", ZD),
    ("zte_rows_switch", "omcid_api_mcast.c", "if (tpl[3] != 0 || tvid == 0xffffu) {", "if (tpl[3] != 0) {", ZD),
    ("zte_row_vid_13bit", "omcid_api_mcast.c", "(u16)(y & 0xfffu)", "(u16)(y & 0x1fffu)", ZD),
    ("zte_filt_bit12", "omcid_api_mcast.c", "evb_set(r, 0, (u8)((filt >> 11) & 1u));", "evb_set(r, 0, (u8)((filt >> 12) & 1u));", ZD),
    ("zte_entry_bit3", "omcid_api_mcast.c", "| ((t[3] & 1u) << 4)));", "| ((t[3] & 1u) << 3)));", ZD),
    ("zte_flags_swap", "omcid_api_mcast.c", "(u8)(((t[9] & 1u) << 1) | ((t[10] & 1u) << 2))", "(u8)(((t[10] & 1u) << 1) | ((t[9] & 1u) << 2))", ZD),
    ("zte_prio_3bit", "omcid_api_mcast.c", "| (t[4] & 15u)));", "| (t[4] & 7u)));", ZD),
    ("zte_tpid", "omcid_api_mcast.c", "\tb.evt[0] = 0x81008100u;   /* output_tpid @8, input_tpid @10 */", "\tb.evt[0] = 0x88a88100u;", ZD),
    ("zte_egress_off", "omcid_api_mcast.c", "return omci_api_lan_port_ext_vlan_mc_egress_set(ctx, lan, 1, (u8)idx);",
     "return omci_api_lan_port_ext_vlan_mc_egress_set(ctx, lan, 0, (u8)idx);", ZD),
    ("zte_leg_missing", "omcid_me_mcast.c", "\tif (zte) {\n\t\tu8 zd[OMCID_ME_DATA_MAX];", "\tif (0) {\n\t\tu8 zd[OMCID_ME_DATA_MAX];", ZM),
    ("zte_ds_kept", "omcid_me_mcast.c", "\tif (zte) {\n\t\tds_ctrl = 0;", "\tif (0) {\n\t\tds_ctrl = 0;", ZM),
    ("zte_timer_2s", "omcid_me_mcast.c", "#define ZTE_TIMER_MS 1000u", "#define ZTE_TIMER_MS 2000u", ZM),
    ("zte_no_rearm", "omcid_me_mcast.c", "\tt->armed = true;\n\tt->due = omci_mcc_now_ms() + ZTE_TIMER_MS;",
     "\tif (!t->armed)\n\t\tt->due = omci_mcc_now_ms() + ZTE_TIMER_MS;\n\tt->armed = true;", ZM),
    ("zte_walk_no_stop", "omcid_me_mcast.c", "if (omcid_me_update(ctx, mib, m, NULL, 0) != OMCI_MR_OK)\n\t\t\tbreak;",
     "if (omcid_me_update(ctx, mib, m, NULL, 0) != OMCI_MR_OK)\n\t\t\tcontinue;", ZM),
    ("zte_inactive_updated", "omcid_me_mcast.c", "\t\tif (m->flags & OMCI_ME_F_INACTIVE) {\n\t\t\tif (ctx && ctx->run.hook)",
     "\t\tif (0) {\n\t\t\tif (ctx && ctx->run.hook)", ZM),
    ("zte_shutdown_keeps", "omcid_me_mcast.c", "\tif (t)\n\t\tmemset(t, 0, sizeof *t);\n}", "\t(void)t;\n}", ZM),
    ("zte_unregistered", "omcid_me_mcast.c", "&me_emop, &me_zte };", "&me_emop };", ZM),
    # ---- ME 53 PPTP POTS UNI (omcid_me_pots.c) and the UNI-G update's POTS leg (omcid_me_uni.c), 2026-10-15
    ("pots_admin2_any_omcc", "omcid_me_pots.c", "(data[0] != 2u || !omcid_omcc_supports(0x300u))", "(data[0] != 2u)", PO),
    ("pots_arc_not_stored", "omcid_me_pots.c", "\t\tme->data[3] = nd[3];\n", "", PO),
    ("pots_arc_mask_arc_only", "omcid_me_pots.c", "#define POTS_ARC_MASK  0x3000u", "#define POTS_ARC_MASK  0x2000u", PO),
    ("pots_no_lock_flag", "omcid_me_pots.c", "\t\tme->flags |= OMCID_ME_F_ADMIN_LOCKED;\n\t\treturn OMCI_MR_OK;", "\t\treturn OMCI_MR_OK;", PO),
    ("pots_sd_not_started", "omcid_me_pots.c", "\t\treturn sd_start(me->instance);", "\t\treturn OMCI_MR_OK;", PO),
    ("pots_sd_writes_0", "omcid_me_pots.c", "\timage[0] = 1;", "\timage[0] = 0;", PO),
    ("pots_sd_no_stop", "omcid_me_pots.c", "\tsd_stop(me->instance);\n\tif (nd[0] == 2)", "\tif (nd[0] == 2)", PO),
    ("pots_shutdown_keeps", "omcid_me_pots.c", "(void)ctx; (void)mib;\n\tsd_stop(me->instance);", "(void)ctx; (void)mib;", PO),
    ("pots_no_test", "omcid_me_pots.c", "\t\t[OMCI_ACT_TEST] = pots_test,\n", "", PO),
    ("pots_unregistered", "omcid_me_pots.c", "\"pots\", pots_classes, (u32)ARRAY_LEN(pots_classes)", "\"pots\", pots_classes, 0", PO),
    ("pots_step_no_update", "omcid_me_pots.c", "\telse if (omcid_me_update(ctx, mib, me, image, POTS_ADMIN_BIT) != OMCI_MR_OK)\n\t\treturn -13;",
     "\telse\n\t\tmemcpy(me->data, image, OMCID_ME_DATA_MAX);", PO),
    ("pots_tick_missing", "omcid_alarm.c", "\tomcid_pots_tick(ctx, now_ms);", "\t(void)0;", PO),
    ("unig_pots_leg_missing", "omcid_me_uni.c", "\tif (p && nd[2] != 1 && omcid_me_refresh(ctx, mib, p) != OMCI_MR_OK)",
     "\tif (0 && p && nd[2] != 1 && omcid_me_refresh(ctx, mib, p) != OMCI_MR_OK)", PO),
    ("unig_pots_lock_refreshes", "omcid_me_uni.c", "\tif (p && nd[2] != 1 && omcid_me_refresh(ctx, mib, p) != OMCI_MR_OK)",
     "\tif (p && omcid_me_refresh(ctx, mib, p) != OMCI_MR_OK)", PO),
    # ---- TASKS #622: the capture memory rule (omcid_swimage.h) — admission, pressure release, the rate, the record (TASKS
    # #636 / W832: the levels are the unit's, src/common/omng_mem.h — the reserve to admit, the floor to drop, a 1-s poll)
    ("memrule_admit_exact_refused", "omcid_me_swimage.c", "if ((u64)*kb * 1024u < need) {", "if ((u64)*kb * 1024u <= need) {", MR),
    ("memrule_admit_16mib", "omcid_me_swimage.c", "u64 need = (u64)size + (u64)OMCID_SWDL_MEM_ADMIT_KB * 1024u;",
     "u64 need = (u64)size + (u64)16384u * 1024u;", MR),
    ("memrule_drop_edge_at_floor", "omcid_me_swimage.c", "if (kb < 0 || (u64)kb >= OMCID_SWDL_MEM_DROP_KB)",
     "if (kb < 0 || (u64)kb > OMCID_SWDL_MEM_DROP_KB)", MR),
    ("memrule_no_rate_limit", "omcid_me_swimage.c", "\tif (now_ms < g_mem_next_ms)\n\t\treturn;", "\tif (0)\n\t\treturn;", MR),
    ("memrule_never_drops", "omcid_me_swimage.c", "\tcap_drop_pressure(kb);", "\t(void)kb;", MR),
    ("memrule_complete_not_removed", "omcid_me_swimage.c",
     "int r = g_hooks.cap_drop ? g_hooks.cap_drop(g_hooks.user) : -ENOSYS;", "int r = 0;", MR),
    # TASKS #643 (W857): the logger gives back first — asked for the shortfall only, the admission on the reading AFTER
    ("memrule_yield_never_asked", "omcid_me_swimage.c", "if ((u64)*kb * 1024u < need && g_hooks.mem_yield) {", "if (0) {", MR),
    ("memrule_yield_not_reread", "omcid_me_swimage.c", "long again = g_hooks.mem_kb(g_hooks.user);", "long again = -1;", MR),
    ("memrule_yield_asks_whole", "omcid_me_swimage.c", "g_hooks.mem_yield(g_hooks.user, need_kb - (u32)*kb);",
     "g_hooks.mem_yield(g_hooks.user, need_kb);", MR),
    ("memrule_yield_reason_lost", "omcid_me_swimage.c", "\t\tif (*gave >= 0)                               /* (the record",
     "\t\tif (0)                               /* (the record", MR),
    ("memrule_readmit_at_window", "omcid_me_swimage.c",
     "/* (the memory rule's pressure release is omcid_swimage_tick's, on omcid's loop — not a per-window read) */",
     "if (!dl->capturing && g_hooks.cap_begin && g_hooks.cap_begin(g_hooks.user, dl->size) == 0) {\n"
     "\t\t\tdl->capturing = true;\n\t\t\tg_cap_owner = (s32)img;\n\t\t\tg_cap_file = CAPF_PART;\n\t\t}", MR),
    # ---- W868 (sudo's CIG / Nokia-family OLT, 2026-10-22): the OLT activates a REAL slot (no download; the slot already presents
    # its planned version) — the pretence must read back at the re-registration and present that slot running + committed
    # the record of a real-slot Activate refused again (the defect: every saved record "not a valid pretence record", the loop)
    ("swdl_real_slot_record_refused", "omcid_oltreq.c", "{ ok = get_dec(eq + 1, vl, 3, &x); p->over = (u8)x; seen |= 4; }",
     "{ ok = get_dec(eq + 1, vl, 3, &x) && x != 0; p->over = (u8)x; seen |= 4; }", SL),
    # the slots moved only when the OLT pushed an image of its own (a real slot's Activate read back but not presented)
    ("swdl_real_slot_flags_need_image", "omcid_me_swimage.c", "\t\tg_boot.active[img] = p.active == img;",
     "\t\tif (p.over)\n\t\t\tg_boot.active[img] = p.active == img;", SL),
    # the Activate keeps the commit where it was (CIG's own activate, MecMgr 0x43cd44 — not stock2's 0x4417a6 our omcid follows)
    ("swdl_activate_keeps_commit", "omcid_me_swimage.c", "\tpretend_make(mib, img, img);",
     "\tpretend_make(mib, img, g_boot.rcommitted[1] ? 1u : 0u);", SL),
    # the Activate's line names the RAM version again (the default "6BA1896SPE2C05" the OLT never saw)
    ("swdl_activate_logs_ram_version", "omcid_me_swimage.c", "\tswimage_present(me, shown);", "\t(void)0;", SL),
    # ---- TASKS #620: the in-process reload (omcid_reload.c, omcid_mcc.c)
    # the plan: a changed omcc_version not seen (no re-registration for it)
    ("rl_omcc_unseen", "omcid_reload.c", "\tif (ao->omcc != bo->omcc)\n\t\tomcid_rl_add(p, \"omcc_version\");",
     "\tif (0)\n\t\tomcid_rl_add(p, \"omcc_version\");", RL),
    # W1189 (package C2): THE PROFILE IN FORCE — the plan compares the RESOLVED profile's keys (omcid_test_reload.c
    # t_rl_plan_profile / t_rl_plan_persona / t_rl_plan_persona_owner): a moved profile not seen; an option named twice (the
    # fall-back name `persona` beside it); a value the stack's layer moved named by the value's own option; the live keys (the
    # owner's answer rows, the Dying Gasp rule) not seen; a refused stack / answer rule / Dying Gasp rule / row not answered
    # as refused
    ("rl_profile_unseen", "omcid_reload.c",
     "\t\tif (sdiff(pa->rereg_key, pb->rereg_key)) {   /* reload-mutant:profile_rereg */",
     "\t\tif (0) {", RL),
    ("rl_profile_named_twice", "omcid_reload.c",
     "\t\t\t\t\tomcid_rl_add(p, K[i].name);\n\t\t\t\t\tnamed = true;",
     "\t\t\t\t\tomcid_rl_add(p, K[i].name);", RL),
    # W1230: OMCID-FIX(own template by its text) — a kept copy of a template device compared by its path again re-registers
    ("rl_own_template_by_name", "omcid_reload.c",
     "\treturn !(a->prof.shape_device && b->prof.shape_device && x && y && x->mib && y->mib &&   /* reload-mutant:own_template */",
     "\treturn !(0 && a->prof.shape_device && b->prof.shape_device && x && y && x->mib && y->mib &&",
     "persona resolve keep"),
    ("rl_profile_value_stack_unnamed", "omcid_reload.c", "\t\treturn \"persona_stack\";   /* reload-mutant:value_stack */", "\t\treturn NULL;", RL),
    ("rl_profile_live_unseen", "omcid_reload.c",
     "\t\tif (sdiff(pa->answer_key, pb->answer_key))   /* reload-mutant:profile_live */",
     "\t\tif (0)", RL),
    ("rl_profile_dying_gasp_unseen", "omcid_reload.c", "\t\tif (pa->dying_gasp != pb->dying_gasp)\n", "\t\tif (0)\n", RL),
    ("rl_profile_stack_bad_unrefused", "omcid_reload.c",
     "\t\tif (pb->stack_bad && (!pa->stack_bad || sdiff(a->persona_stack, b->persona_stack))) {",
     "\t\tif (0) {", RL),
    ("rl_profile_accept_bad_unrefused", "omcid_reload.c",
     "\t\tif (b->persona_accept[0] && pb->accept_from != OMCID_BY_OWNER && sdiff(a->persona_accept, b->persona_accept)) {",
     "\t\tif (0) {", RL),
    ("rl_profile_dying_gasp_bad_unrefused", "omcid_reload.c",
     "\t\tif (b->persona_dying_gasp[0] && pb->dying_gasp_from != OMCID_BY_OWNER &&\n",
     "\t\tif (0 &&\n", RL),
    ("rl_profile_rows_bad_unrefused", "omcid_reload.c", "\t\t\tif (bad || l->over) {", "\t\t\tif (0) {", RL),
    # W1153: the owner's device (gpon.onu.persona) — its change seen by its TEXT (not by the profile in force), a name the
    # library lacks not refused
    ("rl_persona_owner_by_text", "omcid_reload.c",
     "\t\tif (sdiff(pa->rereg_key, pb->rereg_key)) {   /* reload-mutant:profile_rereg */",
     "\t\tif (sdiff(pa->rereg_key, pb->rereg_key) || sdiff(a->persona_opt, b->persona_opt)) {", RL),
    ("rl_persona_owner_bad_unrefused", "omcid_reload.c",
     "\t\tif (pb->base_bad && (!pa->base_bad || sdiff(a->persona_opt, b->persona_opt))) {",
     "\t\tif (0) {", RL),
    # the plan: iopmask's direction lost (ON re-registers too)
    # the plan: a log level >= 5 applied instead of refused (re-aimed by W871: since W855 the range lives in the reader,
    # omcid_log_level_parse — the old needle in omcid_reload.c was gone, a BROKEN PROBE that stopped every later mutant)
    ("rl_level_unbounded", "omcid_config.c", "*s >= '0' && *s <= '0' + OMCID_LOG_LEVEL_MAX)", "*s >= '0' && *s <= '9')", RL),
    # the sequence: the line switched on again without the 200 ms gap
    ("rereg_no_gap", "omcid_reload.c", "\t\tif (now - toff < OMCID_REREG_GAP_MS)\n", "\t\tif (0)\n", RR),
    # the sequence: a line that was never switched off is switched on (whatever it was)
    ("rereg_on_without_off", "omcid_reload.c", "\t/* 6: the line back on, OMCID_REREG_GAP_MS after it went off at the earliest; one retry */\n\tif (r->down) {",
     "\t/* 6: the line back on, OMCID_REREG_GAP_MS after it went off at the earliest; one retry */\n\tif (r->line >= 0) {", RR),
    # THE ORDER (bench r654 2026-10-17, W795): r654's — the MIB build inside the line-off window, before the switch-on (the
    # step-7 comment travels with it: the needle is steps 6 + 7 as one text)
    ("rereg_build_before_line_on", "omcid_reload.c", _RR_ON + _RR_C7 + _RR_BUILD, _RR_C7 + _RR_BUILD + _RR_ON, LO),
    # THE ORDER: the teardown inside the line-off window (after the switch-off): its port clear meets the line off
    ("rereg_teardown_in_window", "omcid_reload.c", _RR_TD, _RR_TD_LATE, LO),
    # TASKS #688 (W1107): step 3 never sends a Dying_Gasp (no persona, the FGW6, ma5671a_own: t_rereg_seq) — re-enabled from
    # the caller (the leave passed off as a reboot with the decision on) or in the one leave (src/common/omng_line.c's guard
    # inverted: a re-registration always announces). A caller passing true is no mutant: the guard ignores it (test-line).
    # (rereg_dying_gasp_never / _always / _not_recorded RETIRED, W1107: step 3 passes no decision — "never" is the code itself,
    #  "always" is ignored by the guard, and the recorded word is "off" whether recorded or not)
    ("rereg_dying_gasp_as_reboot", "omcid_reload.c", "OMNG_LINE_REREGISTER, false, &lr);", "OMNG_LINE_REBOOT, true, &lr);", RR),
    ("rereg_dying_gasp_guard_inverted", "../common/omng_line.c", "if (why == OMNG_LINE_REREGISTER) announce = false;",
     "if (why == OMNG_LINE_REREGISTER) announce = true;", RR),
    # the multicast core's re-init after the rebuild reads the state the MIB build cleared (the defect omcid_exec_diff found)
    ("rereg_mcc_io_forgotten", "omcid_mcc.c", "\tif (!kept_io_ok)\n\t\treturn -1;\n\tio = kept_io;",
     "\tif (!mcc.inited)\n\t\treturn -1;\n\tio = mcc.io;", RR),
    # ---- TASKS #634 (W802): the state a fresh start has (omcid_test_reload.c t_rereg_state + omcid_test_mib.c)
    # D1 itself: stock2's arm — the line up, omci_api_start returns at once (the meter's record stays empty: 309 answers 1)
    ("rs_line_up_returns", "omcid_startup.c", "\t\treturn omci_api_start_resume(ctx);", "\t\treturn 0;", RS),
    # the adoption ignores the driver's meter: a second meter beside the boot's (a leak per re-registration / restart)
    ("rs_adopt_always_creates", "omcid_api_mcast.c", "\tif (sce[16] != 0) {\n\t\tmemset(&m, 0, sizeof m);",
     "\tif (0) {\n\t\tmemset(&m, 0, sizeof m);", RS),
    # the adopted meter kept as the dead process left it (not configured as the create does)
    ("rs_adopt_no_reconfigure", "omcid_api_mcast.c",
     "\t\t\trc = omci_api_issue(ctx, OMCID_IOC_GPE_METER_CFG_SET, &m, (u32)sizeof m);\n\t\t\tif (rc != 0)\n\t\t\t\treturn rc;\n"
     "\t\t\texc_meter.avail = true;",
     "\t\t\trc = 0;\n\t\t\tif (rc != 0)\n\t\t\t\treturn rc;\n\t\t\texc_meter.avail = true;", RS),
    # the SCE common-IP pair left as the old session / OMCC version left it
    ("rs_no_ip_handling", "omcid_startup.c",
     "\t\treturn rc == -3 ? 3 : rc;\n\treturn omci_api_sce_common_ip_handling(ctx, (u8)((omcid_omcc_mask(ctx) & 0x300u) == 0));\n}\n\n/* omci_api_start 0x432bd0",
     "\t\treturn rc == -3 ? 3 : rc;\n\treturn 0;\n}\n\n/* omci_api_start 0x432bd0", RS),
    # the ended session's `pe 0` frames kept for the new MIB
    ("rs_queue_kept", "omcid_reload.c", "\tr->dropped = omcid_core_session_drop();\n", "\tr->dropped = 0;\n", RS),
    # the MIB build switches notifications on in the middle of the re-registration (the old alarm_reset)
    ("rs_build_notify_on", "omcid_alarm.c", "\t\tg_now = 0;\n\t\tg_o7_deadline = 0;", "\t\tg_now = 0;\n\t\tg_enabled = true;\n\t\tg_o7_deadline = 0;", RS),
    # a MIB teardown's group reset throws omci_api_init's UNI -> LAN-port map away — omcid_test_alarm.c (W906: the map is the
    # driver's, ctx->portmap; until then the mutant reset the alarm group's own copy, which W901 F6 removed)
    ("rs_uni_map_reset", "omcid_alarm.c", "\tg_ext = false;                      /* stock2 mib_reset @0x40c6f8: ctx+4420 = 10 (baseline) */\n",
     "\tg_ext = false;                      /* stock2 mib_reset @0x40c6f8: ctx+4420 = 10 (baseline) */\n"
     "\tif (ctx)\n\t\tmemset(&ctx->portmap, 0, sizeof ctx->portmap);\n", "UNI map survives"),
    # the credentials: set inside a registration (the line not switched off)
    ("cred_inside_registration", "omcid_reload.c", "\t\tif (r->line == 1 && !r->down)\n\t\t\tcred->outcome = OMCID_CRED_NOT_OFF;",
     "\t\tif (0)\n\t\t\tcred->outcome = OMCID_CRED_NOT_OFF;", CR),
    # ---- TASKS #621 (W797): ONE identity mechanism — omcid sets the identity from UCI (omcid_config.c ident_resolve, the inits,
    # the ONU-G attr-4 / ME 7 presentation, the by-effect plan). The wire against r657 is `make test-ident-matrix`'s (its own
    # mutants); these are the unit checks' (omcid_test_config.c t_cfg_identity, omcid_test_equip.c t_eq_ident,
    # omcid_test_swdl.c t_swdl_ident_presented, omcid_test_reload.c t_rl_plan)
    # a refused vendor id (5 bytes for a 4-byte field) written anyway (config_onu never wrote it: the EEPROM's)
    ("ident_refused_written", "omcid_config.c", "		return OMCID_ID_REFUSED;\n	if (b[0]) {", "		(void)0;\n	if (b[0]) {", ID),
    # the ONU-G init reads the EEPROM whatever the configuration says
    ("ident_vendor_eeprom_always", "omcid_me_equip.c", "	if (id && id->vendor_src == OMCID_ID_CONFIG)\n		memcpy(dst, id->vendor, 4);",
     "	if (0)\n		memcpy(dst, id->vendor, 4);", ID),
    # W1164 (OMCID-FIX(tm mode own)): tm_option is written into ONU-G attr 4 at the init and the module RUNS the template's option
    # (omcid's QoS reads the latch): the option never presented, or latched after the presentation (a datapath change the answer
    # rules never made)
    ("ident_tm_not_presented", "omcid_me_equip.c",
     "	if (id && id->tm >= 0)\n		me->data[26] = (u8)id->tm;\n	if (id && id->version_set)",
     "	if (0)\n		me->data[26] = (u8)id->tm;\n	if (id && id->version_set)", ID),
    ("ident_tm_drives_qos", "omcid_me_equip.c",
     "	g_traff_mgmt_opt = me->data[26];\n	if (id && id->tm >= 0)\n		me->data[26] = (u8)id->tm;\n",
     "	if (id && id->tm >= 0)\n		me->data[26] = (u8)id->tm;\n	g_traff_mgmt_opt = me->data[26];\n", ID),
    # the configured software version presented over an OLT-pushed one (the rules' olt_image hold lost)
    ("ident_sw_no_hold", "omcid_me_swimage.c", "	if (!id || (me->instance >> 8) || !id->sw_set[img] || (g_olt & (1u << img)))",
     "	if (!id || (me->instance >> 8) || !id->sw_set[img])", ID),
    # ---- D37 (W804): the LOID pair UCI first (cred_field -> src/common/omng_loid.h's omng_loid_config since W876, the ONE copy
    # config_onu's credential check reads it through too; omcid_ident_cred_read, the two consumers). The wire
    # against r657 is the identity matrix's LOID cases (their own mutants); these are t_cfg_loid / t_eq_ident / t_misc_65530's
    # the ONU-G init / Get-time read ignores the configured LOID (stock2's env only)
    ("loid_equip_env_only", "omcid_me_equip.c", "	if (omcid_ident_cred_read(name, buf, sizeof buf)) {\n		r = 0;",
     "	if (0) {\n		r = 0;", ID),
    # ME 65530's init ignores it
    ("loid_misc_env_only", "omcid_me_misc.c", "	if (omcid_ident_cred_read(name, buf, cap))\n		return 0;\n", "", LD6),
    # (loid_untrimmed is config_onu's ident_mutate.py, cred row w1036_loid_blanks_trimmed: the trim is the READERS' — omcid's
    #  uget, whose mutant is uget_untrimmed below, and config_onu's co_uci_get; omng_loid_config takes the trimmed text, W1165)
    # W1036 (gpon_keys.h BLANKS): omcid's option reader no longer drops the blanks at either end
    ("uget_untrimmed", "omcid_config.c",
     "	co_trim(out);   /* W1036 (gpon_keys.h BLANKS): a blank at either end is never part of a value (omcid.sh's unquoted $v) */\n",
     "", "registry:"),
    # a byte >= 0x80 sent (sfp_i2c treats that write as a clear and `-g` mirrors nothing: r657 sent the env's)
    ("loid_nonascii_sent", "../common/omng_loid.h", "		if ((unsigned char)raw[n] & 0x80u)\n			return OMNG_LOID_REFUSED;\n", "", LD),
    # the EEPROM field's cut (24 / 12 bytes) lost
    ("loid_uncut", "../common/omng_loid.h", "	while (n < len && raw[n]) {", "	while (raw[n]) {", LD),
    # the env read's newline stop lost
    ("loid_newline_kept", "../common/omng_loid.h", "	for (i = 0; i < n && raw[i] != '\\n'; i++)", "	for (i = 0; i < n; i++)", LD),
    # a configured read never told to the observer (the daemon's LOID re-registration plan would miss a UCI change)
    ("loid_unobserved", "omcid_config.c", "	if (g_cred_seen)\n		g_cred_seen(name, out);\n", "", ID),
    # ---- TASKS #656 (W992): the OLT's LOID verdict, ME 65530 attribute 4 (t_misc_65530's "loid verdict" checks)
    # any origin's write is the OLT's (the init's copy / the CLI's would be logged as a verdict)
    ("loid_verdict_any_origin", "omcid_me_misc.c", "	if (mib && mib->origin == OMCID_ORIGIN_OLT && me->data[40] != was)",
     "	if (mib && me->data[40] != was)", LV),
    # every OLT Set / Create of the ME is a verdict, attribute 4 moved or not
    ("loid_verdict_any_attr", "omcid_me_misc.c", "	if (mib && mib->origin == OMCID_ORIGIN_OLT && me->data[40] != was)",
     "	if (mib && mib->origin == OMCID_ORIGIN_OLT)", LV),
    # a repeated verdict said again (the logger's one line per change)
    ("loid_verdict_every_line", "omcid_oltreq.c", "	if (changed)\n		omcid_oltreq_log(status == 2",
     "	if (1)\n		omcid_oltreq_log(status == 2", LV),
    # the password verdict read as an unknown LOID (Zyxel's table order lost)
    ("loid_verdict_meaning_order", "omcid_oltreq.c", "\"the OLT does not know this LOID\",\n\t\t\t\t\t \"the LOID password is wrong\"",
     "\"the LOID password is wrong\",\n\t\t\t\t\t \"the OLT does not know this LOID\"", LV),
    # a clash (4) said as a notice
    ("loid_verdict_clash_notice", "omcid_oltreq.c", "status == 2 || status == 3 || status == 4 ? OMCID_LOG_WARNING",
     "status == 2 || status == 3 ? OMCID_LOG_WARNING", LV),
    # the clash asks for a LOID to be entered (another device holds it: entering ours again changes nothing)
    ("loid_verdict_clash_asks", "omcid_oltreq.c", "status == 2 || status == 3 ? \" - enter the LOID",
     "status >= 2 ? \" - enter the LOID", LV),
    # the plan by TEXT again: an ident_pad change with no identity text re-registers
    ("rl_ident_pad_by_text", "omcid_reload.c", "	const struct omcid_ident *x = &a->id, *y = &b->id;\n	bool ven, eq;\n",
     "	const struct omcid_ident *x = &a->id, *y = &b->id;\n	bool ven, eq;\n	if (sdiff(a->ident_pad, b->ident_pad))\n"
     "		omcid_rl_add(p, \"ident_pad\");\n", RL),
    # the plan: the presented traffic management option not compared
    ("rl_tm_unseen", "omcid_reload.c", "	if (x->tm != y->tm)\n		why(p, a, b, K_TM, ARRAY_LEN(K_TM));", "	(void)K_TM;", RL),
    # ---- 2026-10-17: the End's version readers — OMCID-FIX(swdl cramfs version) (omcid_fwver.c, omcid_me_swimage.c)
    ("fwver_endian_swapped", "omcid_fwver.c", "\tif (big) {\n\t\ti->mode = w1 >> 16;", "\tif (!big) {\n\t\ti->mode = w1 >> 16;", FV),
    ("fwver_no_signature", "omcid_fwver.c", "if (memcmp(sb + 16, \"Compressed ROMFS\", 16) == 0)", "if (1)", FV),
    ("fwver_offset0_only", "omcid_fwver.c", "for (o = 0; o + 4u <= n0 && !found; o += 4u) {", "for (o = 0; o + 4u <= 4u && !found; o += 4u) {", FV),
    ("fwver_no_pad_base", "omcid_fwver.c", "r.base = (root.off == CRAMFS_PAD + CRAMFS_SB_LEN && o >= CRAMFS_PAD) ? o - CRAMFS_PAD : o;",
     "r.base = o;", FV),
    ("fwver_comment_is_line", "omcid_fwver.c", "\twhile (i < n && (b[i] == ' ' || b[i] == '\\t'))\n\t\ti++;\n\tif (n - i < 6u",
     "\twhile (i < n && (b[i] == ' ' || b[i] == '\\t' || b[i] == '#'))\n\t\ti++;\n\tif (n - i < 6u", FV),
    ("fwver_long_accepted", "omcid_fwver.c", "if (vl && (vl > OMCID_FWVER_LEN || (s->over && i == n)))", "if (vl && (s->over && i == n))", FV),
    ("fwver_no_name_bound", "omcid_fwver.c", "if (!c.nlen || c.nlen > end - pos) {", "if (!c.nlen) {", FV),
    ("fwver_no_entry_cap", "omcid_fwver.c", "if (k >= OMCID_FWVER_DIR_MAX) {", "if (k >= 0xffffffffu) {", FV),
    ("fwver_no_adler", "omcid_fwver.c", "if (get32(true, in + 2 + used) != adler32(out, (u32)got))", "if (0)", FV),
    ("fwver_no_block_len", "omcid_fwver.c", "if (got != (long)want) {", "if (got < 0) {", FV),
    ("fwver_no_flag_refusal", "omcid_fwver.c", "if ((flags & ~CRAMFS_FL_OK) || r.fs_size", "if (r.fs_size", FV),
    ("fwver_no_cfg_cap", "omcid_fwver.c", "if (f->size > OMCID_FWVER_CFG_MAX) {", "if (0) {", FV),
    ("fwver_no_fs_bound", "omcid_fwver.c", "\tif ((u64)off + n > r->fs_size)\n\t\treturn fail(r, OMCID_FWVER_WHY_CRAMFS_BAD);\n", "", FV),
    ("fwver_no_symlink_refusal", "omcid_fwver.c", "if ((f->mode & S_IFMT_) != S_IFREG_) {", "if (0) {", FV),
    # W850: the kept copy is reader 2's FALLBACK (the stream could not hold a byte): never tried / tried on a copy not there
    ("reader_copy_never_tried", "omcid_me_swimage.c", "pass = omcid_fwver_cramfs(", "pass = false && omcid_fwver_cramfs(", SS),
    ("reader_reads_unkept", "omcid_me_swimage.c", "bool readable = mine && g_cap_file == CAPF_FILE && g_hooks.cap_read;",
     "bool readable = g_hooks.cap_read != NULL;", SS),
    ("reader_capture_not_closed", "omcid_me_swimage.c",
     "\tcap_stop(img, true, NULL, OMCID_SWDL_WHY_NONE);\n\tmemset(fw, 0, sizeof *fw);", "\tmemset(fw, 0, sizeof *fw);", SR),
    ("reader_uimage_reads_too", "omcid_me_swimage.c", "\t\tfw->format = OMCID_FWVER_FMT_UIMAGE;\n",
     "\t\t(void)omcid_fwver_cramfs(g_hooks.cap_read ? cap_rd : NULL, NULL, dl->size, fw);\n\t\tfw->format = OMCID_FWVER_FMT_UIMAGE;\n", SR),
    ("reader_unkept_no_head", "omcid_me_swimage.c", "\t\tif (!streamed && !readable && head_cramfs(dl))", "\t\tif (0)", SR),
    # ---- W850: OMCID-FIX(swdl stream version) — reader 2 on the stream (omcid_fwver.c) and its use at the End (omcid_me_swimage.c)
    # the version from the window wrong: the held ranges never filled / the feed not cut at the byte a run waits for / the hints
    # ignored / the head not held
    ("stream_ranges_not_filled", "omcid_fwver.c", "\t\t\tif ((u64)a < e)\n\t\t\t\tmemcpy(s->arena", "\t\t\tif (0)\n\t\t\t\tmemcpy(s->arena", FV),
    ("stream_no_cut", "omcid_fwver.c", "\t\tif (s->run_at > s->pos && s->run_at - s->pos < k)\n\t\t\tk = s->run_at - s->pos;", "", FV),
    ("stream_hint_ignored", "omcid_fwver.c", "\t(void)st_hold(user, off, n, false);", "\t(void)user; (void)off; (void)n;", FV),
    ("stream_head_not_held", "omcid_fwver.c", "\t\tif (s->pos < OMCID_FWVER_HEAD)\n\t\t\tmemcpy(s->head", "\t\tif (0)\n\t\t\tmemcpy(s->head", FV),
    ("stream_arena_unbounded", "omcid_fwver.c", "if (s->nr >= OMCID_FWVER_RANGES || n > OMCID_FWVER_ARENA - s->used) {",
     "if (s->nr >= OMCID_FWVER_RANGES) {", FV),
    # the CRC from the copy only: a refused / dropped capture's End then fails its CRC
    ("crc_from_copy_only", "omcid_me_swimage.c", "\tdl->crc = omcid_swimage_crc_update(dl->crc, p, n);",
     "\tif (!pretend() || dl->capturing)\n\t\tdl->crc = omcid_swimage_crc_update(dl->crc, p, n);", SS),
    # the stream read only when the copy is kept (until W850's behaviour) / fed only while capturing
    ("stream_only_when_kept", "omcid_me_swimage.c", "bool streamed = (s32)img == g_fs_owner;",
     "bool streamed = (s32)img == g_fs_owner && mine;", SS),
    ("stream_fed_only_capturing", "omcid_me_swimage.c", "\t\tif ((s32)img == g_fs_owner)", "\t\tif ((s32)img == g_fs_owner && dl->capturing)", SS),
    # the refusal changing the protocol answer: an End that answers by whether the copy was kept
    ("end_answer_by_kept", "omcid_me_swimage.c", "\tput_rsp(rsp, OMCI_MR_DEVICE_BUSY, 0, 2);\n\treturn OMCI_MR_DEVICE_BUSY;\n}\n\nstatic enum omci_result swim_end(",
     "\tput_rsp(rsp, g_st.kept ? OMCI_MR_DEVICE_BUSY : OMCI_MR_OK, 0, 2);\n\treturn OMCI_MR_DEVICE_BUSY;\n}\n\nstatic enum omci_result swim_end(", SS),
    # the copy fallback only without a stream (a byte gone by is not retried from the copy) / always (the copy read back when
    # the stream already decided)
    ("stream_no_copy_fallback", "omcid_me_swimage.c",
     "if (!pass && readable && (!streamed || fw->why == OMCID_FWVER_WHY_PASSED || fw->why == OMCID_FWVER_WHY_LIMIT)) {",
     "if (!pass && readable && !streamed) {", SS),
    ("stream_copy_always", "omcid_me_swimage.c",
     "if (!pass && readable && (!streamed || fw->why == OMCID_FWVER_WHY_PASSED || fw->why == OMCID_FWVER_WHY_LIMIT)) {",
     "if (!pass && readable) {", SR),
    ("reader_doc_no_format", "omcid_oltreq.c", "jtxt(sb, \"image_format\", omcid_fwver_format_name(d->fw.format), &f);",
     "jtxt(sb, \"image_format\", NULL, &f);", SR),
    ("reader_doc_version_always", "omcid_oltreq.c", "\tif (d->have_version)\n\t\tjbytes(sb, \"version\"", "\tif (1)\n\t\tjbytes(sb, \"version\"", SR),
    ("memrule_drop_forgets_record", "omcid_me_swimage.c", "\t\tif (mine) {\n\t\t\tg_st.kept = false;",
     "\t\tif (mine) {\n\t\t\tg_st.have_sha = false;\n\t\t\tg_st.kept = false;", MR),
    # tester report 2026-10-17: 0xA3/0xA4/0xB3/0xB4 back on stock2's bits 10/11 (no attribute mask has them: an empty MIB)
    ("omcc_a3_stock_bit", "omcid_me_equip.c",
     "\tif (bit > 0x200u)     /* 0xA3/0xA4/0xB3/0xB4: OMCID-FIX(omcc a3 and later) above */\n\t\tbit = 0x200u;\n", "", OA),
    # TASKS #666: 0x80 / 0x81 back on stock2's bits 1 / 2 (no shipped template's ONU-G line loads: -7) — and lifted to 0xA0's bit
    # instead of 0x86's (ME 84's G.988 forward-operation table under an OLT that reads a G.984.4 version)
    ("omcc_80_stock_bit", "omcid_me_equip.c",
     "\tif (bit == 0x1u || bit == 0x2u)   /* 0x80/0x81: OMCID-FIX(omcc 80 and 81) above */\n\t\tbit = 0x40u;\n", "", O8),
    ("omcc_80_a0_bit", "omcid_me_equip.c", "/* 0x80/0x81: OMCID-FIX(omcc 80 and 81) above */\n\t\tbit = 0x40u;",
     "/* 0x80/0x81: OMCID-FIX(omcc 80 and 81) above */\n\t\tbit = 0x80u;", O8),
    # TASKS #666: the fallback configuration reads every gpon option / every U-Boot override, or forgets the LCT port; the
    # document never says a fallback is in force
    ("fallback_reads_every_option", "omcid_config.c", "\t\tif (str_eq(path, keep[i]))\n\t\t\treturn f->io",
     "\t\tif (1)\n\t\t\treturn f->io", FB),
    # (W1246: anchored on fb_env_get's head — dr_env_get has the same body)
    ("fallback_reads_env", "omcid_config.c",
     "static int fb_env_get(void *user, const char *name, char *out, u32 cap)\n{\n\t(void)user; (void)name;\n\tif (cap)\n\t\tout[0] = 0;\n\treturn -1;",
     "static int fb_env_get(void *user, const char *name, char *out, u32 cap)\n{\n"
     "\tconst struct fb_io *f = (const struct fb_io *)user;\n\treturn f->io->env_get(f->io->user, name, out, cap);", FB),
    ("fallback_drops_lct", "omcid_config.c", "\tstatic const char *const keep[] = OMCID_CFG_FALLBACK_KEEP;",
     "\tstatic const char *const keep[] = { \"gpon.onu.omci_log_level\", \"gpon.onu.omci_log_to_console\" };", FB),
    ("fallback_doc_never", "omcid_config.c", "\tif (!st->fb_have) {\n\t\trb->null(rb->u, \"mib_fallback\");",
     "\tif (1) {\n\t\trb->null(rb->u, \"mib_fallback\");", FB),
    # TASKS #629: 341 attr 7 — the getter's store dropped (a planted byte survives) / the attribute dropped from the class
    ("ctp_pmhd_key_errors_unstored", "omcid_me_pm.c", "\t\tset_be32(data + 27, 0);\n", "", KE),
    ("ctp_pmhd_no_attr7", "omcid_me_pm.c", ', A(7, 4, 27, 0, "Encryption key errors"),', ",", KE),
    # 268 attr 10 — not set-by-create (a Create's 14th byte ignored, stock2's parse) / no row (an unknown attribute)
    ("gemctp_keyring_not_sbc", "omcid_me_datapath.c", ".sbc_mask = 0xFAC0,", ".sbc_mask = 0xFA80,", KR),
    ("gemctp_keyring_no_attr", "omcid_me_datapath.c",
     '\t{ .number = 10, .size = 1, .offset = 15, .readable = 1, .writable = 1, .name = "Encryption key ring" },\n', "", KR),
    # 310 attr 7 — 8.19.3's tbl_copy (the Get fails) / not a table attribute
    ("msc_preview_get_fails", "omcid_me_mcast.c", "\tif (in && attr == 7)\n\t\treturn OMCI_MR_OK;\n", "", PV),
    ("msc_preview_not_table", "omcid_me_mcast.c", ".tbl_mask = MSC_TBL_PKG | MSC_TBL_PREVIEW,", ".tbl_mask = MSC_TBL_PKG,", PV),
    # 336 — the capability bound (stock2: the ME refused / 7 at 0xA4 masked too), the 0xA4 class, model and limits, B4, the
    # max receiver-off interval's word
    ("dyn_pwr_cap_not_masked", "omcid_me_equip.c", "\t\tme->data[0] &= allowed;\n", "", DP),
    ("dyn_pwr_cap_3_at_a4", "omcid_me_equip.c", "u8 allowed = omcid_dyn_pwr_later() ? 0x7u : 0x3u;", "u8 allowed = 0x3u;", DP),
    ("dyn_pwr_no_a4_class", "omcid_me_equip.c", "return (cls == &me_dyn_pwr && omcid_dyn_pwr_later()) ? &me_dyn_pwr_a4 : cls;",
     "return cls;", DP),
    ("dyn_pwr_a4_rx_off_dropped", "omcid_me_equip.c",
     "mode, get_be32(d + 6), get_be32(d + 10),\n", "mode, get_be32(d + 6), 0,\n", DP),
    ("omcc_a4_not_b4", "omcid_me_equip.c", "return g_omcc_version == 0xA4u || g_omcc_version == 0xB4u;",
     "return g_omcc_version == 0xA4u;", DP),
    ("model_no_a4_layout", "omcid_fallback.c", "\tif (omcid_omcc_a4() || (class_id == 336 && omcid_dyn_pwr_later()))   /* TASKS #736: a template device's layout too */\n\t\tfor (u32 i = 0; i < omcid_model_a4_n; i++)",
     "\tif (0)\n\t\tfor (u32 i = 0; i < omcid_model_a4_n; i++)", DP),
    ("validate_no_a4_limits", "omcid_validate.c", "\tif (omcid_omcc_a4() || (class_id == 336 && omcid_dyn_pwr_later()))\n\t\tfor (u32 i = 0; i < omcid_vd_a4_n; i++)",
     "\tif (0)\n\t\tfor (u32 i = 0; i < omcid_vd_a4_n; i++)", DP),
    # ---- TASKS #630: a refused table row / a failed UNI update -> 3 + the whole Set mask (stock2 @0x42a032-0x42a03e)
    ("set_tbl_update_err_1", "omcid_me_misc.c",
     "omcid_set_rsp(rsp, OMCI_MR_PARAM_ERR, 0, mask);   /* @0x42a032-0x42a03e: 3 + the whole mask */\n\t\t\treturn OMCI_MR_PARAM_ERR;",
     "omcid_set_rsp(rsp, OMCI_MR_PROC_ERR, 0, 0);\n\t\t\treturn OMCI_MR_PROC_ERR;", T6),
    ("set_tbl_update_no_exec", "omcid_me_misc.c",
     "omcid_set_rsp(rsp, OMCI_MR_PARAM_ERR, 0, mask);   /* @0x42a032-0x42a03e: 3 + the whole mask */",
     "omcid_set_rsp(rsp, OMCI_MR_PARAM_ERR, 0, 0);", T6),
    ("mf_notfound_mask_bf", "omcid_me_misc.c", "\t} else if ((fb & 0xc0u) == 0) {", "\t} else if ((fb & 0xbfu) == 0) {", T6),
    ("uni_update_err_1", "omcid_me_uni.c", "\t\tset_rsp(rsp, OMCI_MR_PARAM_ERR, mask);\n\t\treturn OMCI_MR_PARAM_ERR;\n\t}\n\tset_rsp(rsp, OMCI_MR_OK, 0);",
     "\t\tset_rsp(rsp, OMCI_MR_PROC_ERR, 0);\n\t\treturn OMCI_MR_PROC_ERR;\n\t}\n\tset_rsp(rsp, OMCI_MR_OK, 0);", T6),
    # ---- TASKS #632 N1.0: the ubus API (the harness's own mutants are tools/omcid_exec_diff/api_xdiff.py --mutants)
    ("api_cursor_no_guard", "omcid_ubusapi.c", "\t\tif (g != mib->gen || q != mib->seq) {", "\t\tif (0) {", API),
    ("api_page_no_rewind", "omcid_ubusapi.c", "\t\t\trb->rewind(rb->u, &mk);           /* this ME starts the next page */",
     "\t\t\t(void)mk;", API),
    ("api_page_skips_one", "omcid_ubusapi.c", "\t\t\tnext = idx;\n", "\t\t\tnext = idx + 1u;\n", API),
    # D38 (W815): nothing on the unit masks — a value the credential rule names re-masked inside the API (the pre-W815
    # `mask_secret` behaviour, on by default), or merely re-marked, must fail t_api_serial_canary / the me.get checks
    ("api_remasked_inside", "omcid_ubusapi.c", "\t\trb->hex(rb->u, \"raw\", r->data + a->off, a->size);",
     "\t\tif (omio_secret_attr(r->class_id, a->n)) rb->boolean(rb->u, \"masked\", true);\n"
     "\t\telse rb->hex(rb->u, \"raw\", r->data + a->off, a->size);", API),
    ("api_remarked_inside", "omcid_ubusapi.c", "\tsnprintf(key, sizeof key, \"%u\", (unsigned)a->n);\n\trb->table_open(rb->u, key);\n",
     "\tsnprintf(key, sizeof key, \"%u\", (unsigned)a->n);\n\trb->table_open(rb->u, key);\n"
     "\tif (omio_secret_attr(r->class_id, a->n)) rb->boolean(rb->u, \"secret\", true);\n", API),
    ("api_refused_code", "omcid_ubusapi.c", "\t\t\t\trb->s32(rb->u, \"errorcode\", e ? e : -7);",
     "\t\t\t\trb->s32(rb->u, \"errorcode\", -7);", API),
    # (api_json_no_escape / api_json_no_neg RETIRED, TASKS #658 W906 / W907: they mutated omcid_api_json_to_rb, which went with
    #  policy.test's `check` table — omcid parses no JSON text into a reply any more)
    ("api_no_gen", "omcid_ubusapi.c", "\tm->gen++;\n\tm->seq = 0;", "\tm->seq = 0;", API),
    ("api_delete_no_bump", "omcid_cli.c", "\t\tomcid_mib_touch(mib, OMCID_CHG_DELETE, cls, inst, 0);", "\t\t(void)0;", API),
    ("api_origin_unstamped", "omcid_mib.c", "\tme->origin = m->origin;", "\tme->origin = 0;", API),
    # W1257: the pipe's writes stamped with another origin. It named OMCID_ORIGIN_API until W1224 removed that origin (and
    # _SIMULATE): the mutant stopped compiling (BROKEN PROBE in the r682 bless); POLICY is an origin the pipe never makes
    ("api_cli_origin", "omcid_cli.c", "omcid_mib_origin(mib, OMCID_ORIGIN_CLI)", "omcid_mib_origin(mib, OMCID_ORIGIN_POLICY)", API),
    ("api_no_event", "omcid_ubusapi.c", "\tif (op == OMCID_CHG_NONE || !(rb = ev_begin(OMCID_EV_OBJ_MAIN)))\n\t\treturn;\n\trb->u32(rb->u, \"gen\", m->gen);\n\trb->u32(rb->u, \"seq\", m->seq);\n\trb->str(rb->u, \"op\"",
     "\tif (1 || !(rb = ev_begin(OMCID_EV_OBJ_MAIN)))\n\t\treturn;\n\trb->u32(rb->u, \"gen\", m->gen);\n\trb->u32(rb->u, \"seq\", m->seq);\n\trb->str(rb->u, \"op\"", API),
    # TASKS #632 N1.1 (W806): the facts omcid.json / status carry (omcid_test_api.c t_api_facts)
    ("facts_olt_any_origin", "omcid_ubusapi.c", "\t\tif (mib->origin == OMCID_ORIGIN_OLT)\n\t\t\tfacts_olt(", "\t\tif (1)\n\t\t\tfacts_olt(",
     FA),
    ("facts_olt_mask_ignored", "omcid_ubusapi.c", "\t\tif (!(mask & (0x8000u >> (n - 1u))))\n\t\t\tcontinue;", "\t\tif (0)\n\t\t\tcontinue;", FA),
    ("facts_session_lost", "omcid_ubusapi.c", "\tg_facts.ploam = cur;", "\t(void)cur;", FA),
    ("facts_reset_uncounted", "omcid_ubusapi.c", "\t\tg_facts.resets[m->last_reset_by]++;", "\t\t(void)0;", FA),
    # W906 (W901 F10): the JSON reply builder every document and reply of omcid renders through (omcid_rbjson.c) — it replaced
    # the facts' text surgery (omcid_api_doc_append, whose mutant facts_append_outside went with it): a member without its
    # comma, a table that does not end its level, a rewind that forgets the level had members
    ("rbjson_no_comma", "omcid_rbjson.c", "\tif (!j->first[j->depth])\n\t\tsb_putc(j->sb, ',');", "\tif (0)\n\t\tsb_putc(j->sb, ',');",
     API),
    ("rbjson_close_no_pop", "omcid_rbjson.c", "\tif (j->depth)\n\t\tj->depth--;", "\t(void)0;", FA),
    ("rbjson_rewind_first", "omcid_rbjson.c", "\tj->first[j->depth] = m->first != 0;", "\tj->first[j->depth] = true;", API),
    # (W914: ack_lock_ignored / ack_no_grace / label_no_cut RETIRED with the FIFO server's ack wait and request label, which
    #  went with omcid_sys_cli.c — omcid has ONE transport)
    # W914 (TASKS #658 D3): the `cli` method (omcid_ubusapi.c m_cli; omcid_test_api.c t_api_cli) — the page cut, the kept
    # reply's freeing, its hold time, its ticket, its expiry at the method and at the loop's tick
    ("cli_page_short", "omcid_ubusapi.c", "\tif (n > OMCI_CLI_PAGE)\n\t\tn = OMCI_CLI_PAGE;",
     "\tif (n > OMCI_CLI_PAGE)\n\t\tn = OMCI_CLI_PAGE - 1u;", "cli method:"),
    ("cli_last_page_kept", "omcid_ubusapi.c", "\tif (g_held.off >= g_held.len)\n\t\tcli_held_drop();",
     "\tif (0)\n\t\tcli_held_drop();", "cli method:"),
    ("cli_hold_not_set", "omcid_ubusapi.c", "\telse\n\t\tg_held.due = now_ms() + OMCI_CLI_HOLD_MS;", "\telse\n\t\t(void)0;",
     "cli method:"),
    ("cli_ticket_ignored", "omcid_ubusapi.c", "\tif (!g_held.buf || r->more != g_held.ticket) {", "\tif (!g_held.buf) {",
     "cli method:"),
    ("cli_expiry_ignored", "omcid_ubusapi.c", "\t\tif (g_held.buf && now_ms() >= g_held.due)\n\t\t\tcli_held_drop();",
     "\t\tif (0)\n\t\t\tcli_held_drop();", "cli method:"),
    ("cli_tick_ignored", "omcid_ubusapi.c", "\tif (g_held.buf && now >= g_held.due)\n\t\tcli_held_drop();",
     "\tif (0)\n\t\tcli_held_drop();", "cli method:"),
    ("cli_short_kept", "omcid_ubusapi.c", "\tif (len <= OMCI_CLI_PAGE) {", "\tif (len < 4096u) {", "cli method:"),
    # TASKS #636 (W824): the -l file's size bound (OMCID-FIX(log size bound), omcid_test_logcap.c)
    ("logcap_never_rotates", "omcid_logcap.c", "\tif (l->bytes && l->bytes + n > l->cap)\n\t\trotate(l);",
     "\tif (0)\n\t\trotate(l);", "logcap:"),
    ("logcap_no_fallback", "omcid_logcap.c", "\t(void)o->truncate(o->user, l->fd);\n\tl->bytes = 0;", "\tl->bytes = 0;", "logcap:"),
    ("logcap_no_rename_back", "omcid_logcap.c", "\t\t(void)o->rename(o->user, l->old, l->path);", "\t\t(void)0;", "logcap:"),
    ("logcap_old_fd_kept", "omcid_logcap.c", "\t\t\to->close(o->user, l->fd);\n\t\t\tl->fd = fd;", "\t\t\t(void)fd;", "logcap:"),
    # TASKS #632 N2.4 (W823): the rmr injection answers held by omcid (omcid_test_cli.c replay_golden)
    # (TASKS #672, W975: the undo ledger's, the recipe hand-over's, the association pair's, the iopmask plan's and the recipe
    #  injection's mutants went with the recipe executor and their tests, omcid_test_ledger.c / t_api_core_simulate)
    ("rmr_answer_not_held", "omcid_core.c",
     "\tif (mib && mib->origin == OMCID_ORIGIN_CLI && omcid_core_injection_tci((u16)((u32)req[0] << 8 | req[1]))) {",
     "\tif (0) {", "cli golden: the rmr injection ids"),
    # W866 (TASKS #633 MT1): the added IP host instances and their missing interface
    ("iph_noif_ignored", "omcid_me_uni.c", "\tif (me->flags & OMCI_ME_F_NO_IF)\n\t\treturn NULL;\n", "", NI),
    ("iph_noif_flag_not_set", "omcid_mib.c", "\t\tme->flags |= OMCI_ME_F_NO_IF;   /* W866", "\t\t(void)0;   /* W866", NI),
    ("iph_noif_shutdown_removes", "omcid_me_uni.c", "\tif (!iph_ifname(me))\n\t\treturn;   /* OMCID-FIX(ip hosts option)",
     "\tif (0)\n\t\treturn;   /* OMCID-FIX(ip hosts option)", NI),
    ("iph_noif_ifevent_reaches", "omcid_ifevent.c", "if (!me || (me->flags & OMCI_ME_F_NO_IF))", "if (!me)", NI),
    ("ip_hosts_none_added", "omcid_mibfile.c", "\tif (!xf->ip_hosts)\n\t\treturn 0;\n\tif (!mib_me_find(m, 134, 0)) {",
     "\tif (1)\n\t\treturn 0;\n\tif (!mib_me_find(m, 134, 0)) {", IH),
    ("ip_hosts_one_too_many", "omcid_mibfile.c", "for (u16 k = 1; k < xf->ip_hosts && k < OMCID_IP_HOSTS_MAX; k++)",
     "for (u16 k = 1; k <= xf->ip_hosts && k <= OMCID_IP_HOSTS_MAX; k++)", IH),
    ("ip_hosts_template_instance_recreated", "omcid_mibfile.c", "\t\tif (mib_me_find(m, 134, k))\n\t\t\tcontinue;", "", IH),
    ("ip_hosts_no_base_added_anyway", "omcid_mibfile.c", "\tif (!mib_me_find(m, 134, 0)) {", "\tif (0) {", IH),
    ("ip_hosts_no_upper_bound", "omcid_config.c", "v >= 1u && v <= OMCID_IP_HOSTS_MAX)", "v >= 1u)", IH),
    ("ip_hosts_not_in_plan", "omcid_reload.c", "\t\t\tomcid_rl_add(p, \"ip_hosts\");", "\t\t\t(void)0;", IH),
    ("ip_hosts_added_not_logged", "omcid_mibfile.c", "\t\txf_log(xf, OMCID_XF_EDIT_ADD, 134, k, k, 0, NULL, 0);", "", IH),
    # ---- W871 (TASKS #648 (2)): the ME 309 / 65531 ACL tables have no row bound (stock2 mallocs a node per row key); they grow
    # in omcid_rows.h's mappings under the memory floor
    # the old 64-node pool back (sudo's OLT: 382 of 446 DACL rows refused with 3)
    # W1060 (W955 F6, sudo r674): OMCID-FIX(me310 a6 at any omcc) — ME 310 attribute 6 valid at every OMCC version (Get AND Set)
    ("me310_a6_gated_again", "omcid_mib.c", "\tif (class_id == 310 && n == 6)\n\t\treturn true;\n", "",
     "310: attr 6 at OMCC 0xA0 -> 0, the row kept"),
    # W1135 (TASKS #726 A1): the read-out back on the model's OMCC mask alone — two validity rules again; sudo's r677
    # `get me:310.257.6` -14 on rows his OLT had set
    ("readout_own_rule", "omcid_cli.c", "\t\ta->valid = omcid_attr_valid(ctx, class_id, n);",
     "\t\ta->valid = (ma->omcc_mask & omcid_omcc_mask(ctx)) != 0;", "310: read-out"),
    # the same, seen through the ubus API's me.get
    ("readout_own_rule_api", "omcid_cli.c", "\t\ta->valid = omcid_attr_valid(ctx, class_id, n);",
     "\t\ta->valid = (ma->omcc_mask & omcid_omcc_mask(ctx)) != 0;", "api: me.get 310 attr 6"),
    # the read-out opens ONU-G 10 / 11 but shows the ME's zeros, not what the OLT's Get reads
    ("readout_onug_not_read", "omcid_cli.c", "\tomcid_onu_g_logical_readout(me, data);\n", "",
     "onu-g logical: read-out of attr 10"),
    # the read-out's ONU-G read put into meads' read-modify-write: the LOID pair stored in the ME
    ("readout_onug_into_write", "omcid_cli.c", "\tmemcpy(image + ma->offset, av[k].val, ma->size);",
     "\tomcid_onu_g_logical_readout(me, image);\n\t\tmemcpy(image + ma->offset, av[k].val, ma->size);", "onu-g logical: read-out"),
    # the W975 half-fix back: the Get passes, the Set front still refuses the row (what sudo's ALCL OLT met on r674)
    ("me310_a6_get_only", "omcid_me_base.c", "\tif ((mask & (u16)~valid) || (mask & nsup) || (mask & (u16)~wr)) {",
     "\tif ((mask & (u16)~(valid & (me->class_id == 310 ? 0xfbffu : 0xffffu))) || (mask & nsup) || (mask & (u16)~wr)) {",
     "310: attr 6 at OMCC 0xA0 -> 0, the row kept"),
    ("mop_pool_64", "omcid_me_mcast.c", "\treturn omcid_rows_fit(mem, (n + 1u) * esize, what) != 0 ? OMCID_MCAST_ERR_MEM : 0;",
     "\treturn n >= 64u || omcid_rows_fit(mem, (n + 1u) * esize, what) != 0 ? OMCID_MCAST_ERR_MEM : 0;", MO),
    # the memory floor ignored (a growth admitted whatever MemAvailable reads)
    ("rows_no_floor", "omcid_rows.c", "\tif (kb >= 0 && (u64)kb * 1024u < (u64)OMNG_MEM_FLOOR_KB * 1024u + growth)",
     "\tif (0)", MO),
    # the floor compared without the growth (a growth that crosses the floor admitted)
    ("rows_floor_without_growth", "omcid_rows.c", "(u64)OMNG_MEM_FLOOR_KB * 1024u + growth)", "(u64)OMNG_MEM_FLOOR_KB * 1024u)", MO),
    # a growth loses the rows held (the new mapping not filled from the old one)
    ("rows_growth_drops_rows", "omcid_rows.c", "\t\tmemcpy(p, r->p, r->bytes);\n", "", MO),
    # the list pointer not re-read after a growth (writes into the unmapped old mapping: the sanitizer or a wrong read-back)
    ("mop_stale_list", "omcid_me_mcast.c", "\t\t\tmop_lists(in);\n\t\t\tnodes = sacl ? in->s : in->d;", "", MO),
    # Clear keeps the mapping (the memory is not given back)
    ("mop_clear_keeps_mapping", "omcid_me_mcast.c",
     "\t\t*rows = 0;\n\t\tomcid_rows_free(mem);   /* a list emptied: its mapping given back (stock2 frees every node) */",
     "\t\t*rows = 0;", MO),
    # a Get's copy limited to the static 4,096 B again (446 rows answer 9)
    ("copy_static_only", "omcid_table.c", "copy_buf(c, cls->tbl->need ? cls->tbl->need(ctx, me, tattr) : 0u, &cap)", "copy_buf(c, 0u, &cap)", MO),
    # the dump's table attribute cut at 4,096 B again (OMCID-FIX(dump table bytes))
    ("dump_table_4096", "omcid_cli.c", "r->tbl + r->tlen, (u32)sizeof r->tbl - r->tlen, &len)", "r->tbl + r->tlen, OMCID_TBL_COPY_MAX, &len)", MO),
    # W935: the record's table bytes not reset per ME (every collect of the daemon's life appended: the 7th read of a 446-row
    # DACL answered "table get error" — sudo's MIB page)
    ("dump_table_bytes_carry", "omcid_cli.c", "\tr->tlen = 0;\n\tr->class_id = class_id;", "\tr->class_id = class_id;", MO),
    # ---- W874 (TASKS #648 (4) + the census, a4_specs/W874_omcid_bounds.md): every pool / table past its static part grows
    # under the memory floor (stock2 mallocs each object with no count limit); each mutant puts one old bound back
    # the MIB's 512 static nodes are the bound again (no growth: the 513th ME refused)
    ("mib_nodes_512", "omcid_mib.c", "\tx = mibx(m, true);\n\tif (!x || !(e = omcid_pool_take(&x->nodes, &i))) {",
     "\tx = NULL;\n\tif (!x || !(e = omcid_pool_take(&x->nodes, &i))) {", W8B),
    # the 1,024 static upload entries are the bound again (a larger MIB's upload aborts with -4)
    ("mib_copy_1024", "omcid_mib.c", "\t\tif (!x || omcid_rows_fit(&x->copies, need, \"MIB upload: an entry\") != 0) {", "\t\tif (1) {", W8B),
    # a grown node not found by pointer (its alarm record unreachable)
    ("mib_node_index_static_only", "omcid_mib.c", "\ti = omcid_pool_index(&x->nodes, p - offsetof(struct mib_node, me));", "\ti = -1;", W8B),
    # the Get-all-alarms snapshot back to its 512 static entries
    ("gaa_snapshot_512", "omcid_alarm.c", "\t\t\tif (n >= omcid_pool_cap(&g_copy) && omcid_pool_grow(&g_copy) != 0)",
     "\t\t\tif (n >= OMCID_MIB_POOL)", W8B),
    # an armed ARC's deadline not noted (next_deadline blind to it)
    ("arc_not_noted", "omcid_alarm.c", "\t\tr->arc_deadline = g_now + (u64)interval * 60000u;\n\t}\n\tarc_note(r);",
     "\t\tr->arc_deadline = g_now + (u64)interval * 60000u;\n\t}", W8B),
    # the MIB destroy keeps the grown chunks (not given back)
    ("mib_destroy_keeps_chunks", "omcid_mib.c", "\tpool_trim(m);   /* W874: every ME gone — the grown node chunks given back */\n", "", W8B),
    # the multicast instances back to 8 + one chunk (a later instance refused)
    ("mc_inst_bound", "omcid_me_mcast.c", "\t\ttype *e_ = omcid_pool_take(&(tab), NULL); \\",
     "\t\ttype *e_ = omcid_pool_cap(&(tab)) > OMCID_MC_INST_BASE ? NULL : omcid_pool_take(&(tab), NULL); \\", W8C),
    # ME 281's 64 IPv4 / 32 IPv6 rows and ME 310's 16 packages back
    ("mgi_v4_64", "omcid_me_mcast.c", "\t\tif (rows_room(&in->v4mem, in->n4, 12u, 281, in->me_id, \"IPv4 address table\") != 0)",
     "\t\tif (in->n4 >= 64u || rows_room(&in->v4mem, in->n4, 12u, 281, in->me_id, \"IPv4 address table\") != 0)", W8C),
    ("mgi_v6_32", "omcid_me_mcast.c", "\t\tif (rows_room(&in->v6mem, in->n6, 24u, 281, in->me_id, \"IPv6 address table\") != 0)",
     "\t\tif (in->n6 >= 32u || rows_room(&in->v6mem, in->n6, 24u, 281, in->me_id, \"IPv6 address table\") != 0)", W8C),
    ("msc_pkg_16", "omcid_me_mcast.c", "\tif (rows_room(&in->pkgmem, in->n, MSC_ROW, 310, in->me_id, \"service package table\") != 0)",
     "\tif (in->n >= 16u || rows_room(&in->pkgmem, in->n, MSC_ROW, 310, in->me_id, \"service package table\") != 0)", W8C),
    # a 281 / 310 Get limited to the static 4,096-B copy (no `need`)
    ("mgi_no_need", "omcid_me_mcast.c", ".copy = mgi_copy, .update = mgi_update, .ops = NULL, .need = mgi_need,",
     ".copy = mgi_copy, .update = mgi_update, .ops = NULL,", W8C),
    ("msc_no_need", "omcid_me_mcast.c", ".ops = NULL, .need = msc_need };", ".ops = NULL };", W8C),
    ("mgi_table_get_reads_op_state", "omcid_me_mcast.c", "\tif (omci_tbl_get_attr(mib, me, mask))\n\t\tn = 0;\n", "", W8C),
    ("mgi_no_data_read", "omcid_me_mcast.c", "\t.data_read = mgi_data_read,   /* attr 6 get handler @0x41bed0 (W874) */\n", "", W8C),
    ("msm_no_need", "omcid_me_mcast.c", "\t\t\t\t\t      .need = msm_need };", "\t\t\t\t\t      };", W8C),
    # an emptied IPv6 list keeps its mapping
    ("mgi_v6_keeps_mapping", "omcid_me_mcast.c", "\t\t\tif (!w)\n\t\t\t\tmgi_v6_free(in);\n", "", W8C),
    # the MCC's 256 static groups back (one chunk past the base at most)
    ("mcc_groups_bound", "omcid_mcc.c", "\tstruct grp *e = omcid_pool_take(&grp_pool, NULL);",
     "\tstruct grp *e = omcid_pool_cap(&grp_pool) > POOL_GRP ? NULL : omcid_pool_take(&grp_pool, NULL);", W8C),
    # the mapper caps back: 128 pairs per map, 32 in map 22
    ("map_cap_128", "omcid_api_bridge.c", "\tif (m->n >= OMCID_MAP_CAP)\n\t\treturn OMCI_API_ERROR;\n\tm->id[m->n] = id;",
     "\tif (m->n >= 128u)\n\t\treturn OMCI_API_ERROR;\n\tm->id[m->n] = id;", W8M),   # a .c site: a header mutant recompiles nothing
    ("qos_map_cap_128", "omcid_api_qos.c", "idx > max || qm_find_id(m, id) >= 0 || qm_find_idx(m, idx) >= 0 || m->n >= OMCID_MAP_CAP)",
     "idx > max || qm_find_id(m, id) >= 0 || qm_find_idx(m, idx) >= 0 || m->n >= 128u)", W8M),
    ("map22_cap_32", "omcid_api_mcast.c", "#define MAP22_CAP 256u", "#define MAP22_CAP 32u", W8M),
    # W1151: the pq_tbs allocator back to stock2's (the driver's shapers 64-66 handed out), and one past its first / short of
    # its last reserved index
    ("tbs_driver_handed_out", "omcid_api_qos.c", "\t\tif (!qmap_reserved(t, v) && qm_find_idx(m, v) < 0) {",
     "\t\tif (qm_find_idx(m, v) < 0) {", TK),
    ("tbs_driver_first_65", "omcid_api_qos.c", "v >= OMCID_TBS_DRIVER_FIRST && v <= OMCID_TBS_DRIVER_LAST",
     "v > OMCID_TBS_DRIVER_FIRST && v <= OMCID_TBS_DRIVER_LAST", TK),
    ("tbs_driver_last_65", "omcid_api_qos.c", "v >= OMCID_TBS_DRIVER_FIRST && v <= OMCID_TBS_DRIVER_LAST",
     "v >= OMCID_TBS_DRIVER_FIRST && v < OMCID_TBS_DRIVER_LAST", TK),
    # ME 171: 128 rows back; its Get limited to 4,096 B; CUSTOM_SET's 84-B exchange back (the ledger snapshot's bound went with
    # omcid_ev_state_*, TASKS #672 Part 1)
    ("ev_rows_128", "omcid_me_vlan.c", "\tif (omcid_rows_fit(&in->rmem, need * (u32)sizeof(struct ev_row), what) != 0)",
     "\tif (need > 128u || omcid_rows_fit(&in->rmem, need * (u32)sizeof(struct ev_row), what) != 0)", W8V),
    ("ev_no_need", "omcid_me_vlan.c", "\t.need = evcd_need,\n", "", W8V),
    ("custom_set_84", "omcid_api_vlan.c", "OMCID_IOC_GPE_EXT_VLAN_CUSTOM_SET, w, 32u)", "OMCID_IOC_GPE_EXT_VLAN_CUSTOM_SET, w, 84u)", W8V),
    # TASKS #703 (W1104), OMCID-FIX(ety slot): stock2's first-empty slot back; code 5 unmatched / realised as stock2's literal 1;
    # the slot's upper half or the other words not kept; a slot holding another value overwritten; the no-op check gone
    ("ety_first_empty", "omcid_api_vlan.c",
     "\tif ((w[n] & 0xffffu) == v)   /* w[n] = word 0x300 + n (DWARF gpe_ext_vlan_custom: ety1..5 = words 1..5) */\n"
     "\t\treturn OMCI_API_SUCCESS;\n\tif ((w[n] & 0xffffu) != 0)\n\t\treturn OMCI_API_ERROR;   /* slot n holds another Ethertype */\n",
     "\tfor (u32 i = 1; i <= EV_ETY_CODES; i++)\n\t\tif ((w[i] & 0xffffu) == v)\n\t\t\treturn OMCI_API_SUCCESS;\n"
     "\tfor (n = 1; n <= EV_ETY_CODES && (w[n] & 0xffffu); n++)\n\t\t;\n\tif (n > EV_ETY_CODES)\n\t\treturn OMCI_API_ERROR;\n", ES),
    ("ety_code5_unmatched", "omcid_api_vlan.c", "\t\t\tif (v - 1u >= EV_ETY_CODES)", "\t\t\tif (v - 1u >= 4u)", ES),
    ("ety_code5_literal", "omcid_api_vlan.c", "0x86dd, 0x888e };", "0x86dd, 1 };", ES),
    ("ety_mask_dropped", "omcid_api_vlan.c", "\tw[n] = (w[n] & 0xffff0000u) | v;", "\tw[n] = v;", ES),
    ("ety_words_zeroed", "omcid_api_vlan.c", "\tw[n] = (w[n] & 0xffff0000u) | v;",
     "\tw[0] = w[6] = w[7] = 0;\n\tw[n] = (w[n] & 0xffff0000u) | v;", ES),
    ("ety_conflict_overwritten", "omcid_api_vlan.c",
     "\tif ((w[n] & 0xffffu) != 0)\n\t\treturn OMCI_API_ERROR;   /* slot n holds another Ethertype */\n", "", ES),
    ("ety_always_set", "omcid_api_vlan.c",
     "\tif ((w[n] & 0xffffu) == v)   /* w[n] = word 0x300 + n (DWARF gpe_ext_vlan_custom: ety1..5 = words 1..5) */\n"
     "\t\treturn OMCI_API_SUCCESS;\n", "", ES),
    ("svc_eapol_unnamed", "omcid_svc.c", "\tif (ety >= 1 && ety < 6) {", "\tif (ety >= 1 && ety < 5) {", G10),
    # the 128 PM contexts back
    ("pm_slots_128", "omcid_me_pm.c", "\tif (pm.nslot >= omcid_pool_cap(&pm_slots) && omcid_pool_grow(&pm_slots) != 0)",
     "\tif (pm.nslot >= PM_SLOTS)", W8P),
    # ME 49's 256 / ME 301's 512 shared rows back; ME 301's own 256-row bound (stock2's) removed
    ("mf_rows_shared", "omcid_me_misc.c", "\tnr = omcid_pool_take(&mf_rows, NULL);",
     "\tnr = omcid_pool_cap(&mf_rows) > MF_ROWS ? NULL : omcid_pool_take(&mf_rows, NULL);", W8X),
    ("md_rows_shared", "omcid_me_misc.c", "\t\tif (!fr && !(fr = omcid_pool_take(&md_rows, NULL)))", "\t\tif (!fr)", W8X),
    ("md_per_me_unbounded", "omcid_me_misc.c", "\t\tif (count >= MD_ROWS_PER_ME)          /* full (-1, stock2's bound) */", "\t\tif (0)", W8X),
    # the pool: trim keeps unused chunks; take() never reuses a freed element
    ("pool_trim_keeps", "omcid_pool.c", "\t\tomcid_rows_free(c);\n\t\tp->nchunk--;\n", "\t\tbreak;\n", W8L),
    ("pool_take_no_reuse", "omcid_pool.c", "\t\tif (!omcid_pool_used(p, e)) {", "\t\tif (0) {", W8L),
    # W878: the store's eviction, keying and timeout; the misc classes on it
    ("tbl_evict_last", "omcid_table.c", "\tfor (u32 i = 0; i < OMCID_TBL_COPY_NUM && !c; i++)\n\t\tif (copies[i].valid) {",
     "\tfor (u32 i = OMCID_TBL_COPY_NUM; i-- > 0 && !c;)\n\t\tif (copies[i].valid) {", W878),
    ("tbl_keyed_valid_only", "omcid_table.c",
     "\t\tif (copies[i].class_id == class_id && copies[i].instance == instance && copies[i].attr == attr)\n\t\t\tc = &copies[i];",
     "\t\tif (copies[i].valid && copies[i].class_id == class_id && copies[i].instance == instance && copies[i].attr == attr)\n"
     "\t\t\tc = &copies[i];", W878),
    ("tbl_expire_unarmed", "omcid_table.c", "copies[i].valid && copies[i].armed && now >= copies[i].expires",
     "copies[i].valid && now >= copies[i].expires", W878),
    ("tbl_evict_keeps_timer", "omcid_table.c", "\t\t\tc->armed = false;   /* evicted: its timeout removed */\n", "", W878),
    ("tbl_get_no_arm", "omcid_table.c", "\t\t\ttbl_arm(c);\n\t\t\tmask_rsp", "\t\t\tmask_rsp", W878),
    ("tbl_next_no_rearm", "omcid_table.c", "\t\t\ttbl_arm(c);   /* the timeout re-armed", "\t\t\t(void)0;   /* the timeout re-armed", W878),
    ("tbl_no_timeout", "omcid_table.c", "\tc->armed = tbl_now != NULL;", "\tc->armed = false;", W878),
    ("misc_get_no_table_arm", "omcid_me_misc.c",
     "\tif (req->content_len >= 2 && omci_tbl_get_attr(mib, me, get_be16(req->content)))\n\t\treturn omci_tbl_get(ctx, mib, me, req, rsp);\n",
     "", W878),
    ("misc_tbl_unreadable", "omcid_me_misc.c", ".readable = 1, .writable = 1, .name = \"MAC filter table\"",
     ".readable = 0, .writable = 1, .name = \"MAC filter table\"", W878),
    ("bptd_no_need", "omcid_me_misc.c", ".ops = NULL, .need = bptd_need,", ".ops = NULL,", W878),
    ("ddml_no_need", "omcid_me_misc.c", ".ops = NULL, .need = ddml_need,", ".ops = NULL,", W8X),
    ("bptd_read_len_84", "omcid_api_misc.c", "OMCID_IOC_GPE_TABLE_ENTRY_READ, &e, 32u);",
     "OMCID_IOC_GPE_TABLE_ENTRY_READ, &e, (u32)sizeof e);", W878),
    ("misc_delete_drops_copies", "omcid_me_misc.c", "\t(void)ctx; (void)req;\n\treturn dp_delete_common(mib, me, rsp);",
     "\t(void)ctx; (void)req;\n\tomci_tbl_copy_reset();\n\treturn dp_delete_common(mib, me, rsp);", W878),
    # ---- W923: the ARC read through the stored bytes again (no getter: stock2's four FIO_LAN_PORT_CFG_GET missing)
    ("arc_reads_stored", "omcid_alarm.c", "\t\t\tif (ctx->mib) {\n\t\t\t\t/* stock2 @0x40b32c", "\t\t\tif (0) {\n\t\t\t\t/* stock2 @0x40b32c", W923),
    # the ARC interval not read (one whole-ME read instead of two)
    ("arc_interval_not_read", "omcid_alarm.c", "\t\t\t\tif (rc == 0)\n\t\t\t\t\trc = omcid_me_attr_get(ctx, ctx->mib, me, c->arci, &arci, 1);",
     "\t\t\t\tif (rc == 0)\n\t\t\t\t\t(void)attr_u8(me, c->arci, &arci);", W923),
    # the internal write without the class's update (the old store-and-announce)
    ("attr_write_no_update", "omcid_alarm.c", "\t\t} else if (omcid_me_update(ctx, mib, me, local, bit) != OMCI_MR_OK) {",
     "\t\t} else if (memcpy(me->data, local, OMCID_ME_DATA_MAX) == NULL) {", W923),
    # ... without the validate (Configuration ind 0x10 stored)
    ("attr_write_no_validate", "omcid_alarm.c", "\t\tif (exec & bit)\n\t\t\treturn -EACCES;", "\t\tif (0)\n\t\t\treturn -EACCES;", W923L),
    # ... comparing with the getter-refreshed ME (our refresh stores into the ME; stock2's getters fill the image)
    ("attr_write_no_restore", "omcid_alarm.c", "\t\tmemcpy(me->data, stored, sizeof stored);\n", "", W923I),
    # ---- W936: an unknown class answered "unknown instance" (5) instead of the OEM's "unknown ME" (4)
    ("onu3g_unknown_inst", "omcid_dispatch.c", "return result_only(&r, OMCI_MR_UNKNOWN_ME, rsp, rsp_cap, &out_len);",
     "return result_only(&r, OMCI_MR_UNKNOWN_ME_INST, rsp, rsp_cap, &out_len);", O3),
    # ... a refusal that echoes an attribute mask (the OEM zeroes all 31 bytes after the result)
    ("onu3g_refusal_mask", "omcid_dispatch.c", "\tomci_rsp_put_u8(rsp, result);\n",
     "\tomci_rsp_put_u8(rsp, result);\n\tomci_rsp_put_be16(rsp, 0x4000);\n", O3),
    # ---- W1010: the local settings' state (omcid_test_place.c t_place_local_state, t_place_r7_local) — vi_core.c's DISCARD back
    # over the LOCAL ME 171's untagged default, `placed` read from the decision instead of the handler, `carried` not testing the
    # ANI port's filter, and the 17th translation pair dropped silently
    ("local_untag_discard", "omcid_place.c", "\t\tfor (u32 d = 0; d < 3; d++)\n\t\t\trow_model(pl_defaults[d], 0);\n",
     "\t\tomcid_place_row_discard_untagged(row);\n\t\twant_row(7, id, row, \"untagged frames discarded\");\n\t\trow_model(row, 7);\n",
     "untagged row passes"),
    ("local_placed_decided", "omcid_place.c", "omcid_place_row_tvlan(&in->tr[i], row) && row_in_force(M.p171, row)) ||",
     "omcid_place_row_tvlan(&in->tr[i], row)) ||", "local:"),
    ("local_carried_any_port", "omcid_place.c", " || !s->ngem ||\n\t\t    !port_takes_v(s->me47, ov))", " || !s->ngem)", "local mutant:"),
    ("local_own_slot_is_olts", "omcid_place.c", " &&\n\t\t\t    !omcid_overlay_is_local((u16)(key / 65536u), (u16)(key % 65536u))) {", ") {",
     "local:"),
    # ---- TASKS #730 / #732 (W1147; omcid_test_place.c t_place_me78_undefined_modes, t_place_local_state): an ME 78 whose modes
    # G.988 does not define REALISED (the class's mode bounds gone: it then holds the router port's slot and the owner's choice is
    # refused — the Huawei OLTs' 15 / 15), the slot-held refusal coded as the ME 78 one, a judged state coded wrong, and the codes
    # missing from the Service Map document
    # (the mode bounds sit in TWO layers — stock2's value table, omcid_validate_tbl.c vd_at_78, and vtocd_validate's range_check
    # — so one layer alone is not load-bearing: dropping vtocd_validate's two range_checks SURVIVED, measured W1147, the table
    # still refuses 15 / 15; the mutant is the Create that skips validation)
    ("me78_create_unvalidated", "omcid_me_vlan.c",
     "\tr = create_validate(mib, me, rsp);\n\tif (r != OMCI_MR_OK)\n\t\treturn r;\n\tif (vtocd_update(",
     "\tr = OMCI_MR_OK;\n\tif (r != OMCI_MR_OK)\n\t\treturn r;\n\tif (vtocd_update(", "me78 undefined:"),
    ("reason_slot_as_me78", "omcid_place.c", "intent_why(in, OMCID_PL_R_LAN_SLOT_HELD,", "intent_why(in, OMCID_PL_R_OLT_ME78,",
     "me78 valid:"),
    ("reason_carried_code", "omcid_place.c", "st_why(st, OMCID_PL_R_IN_FORCE,", "st_why(st, OMCID_PL_R_NOT_CARRIED,", "local:"),
    ("reason_not_in_doc", "omcid_svc.c", "\tif (st->why[0] && st->reason)\n", "\tif (0)\n", "local:"),
    ("mgmt_reason_not_in_doc", "omcid_svc.c", "\t\tif (m->mgmt_st.why[0] && m->mgmt_st.reason)\n", "\t\tif (0)\n", "local"),
    # TASKS #740 (W1160) OMCID-FIX(tv choice): the owner's TV delivery — each half of the mechanism off in turn
    ("tv_hook_ignored", "omcid_me_mcast.c", "in->owner = !zte && omcid_place_mc_tags(", "in->owner = false && omcid_place_mc_tags(",
     "tv household:"),
    ("tv_strip_as_us_add", "omcid_api_mcast.c", "ctrl == OMCID_MC_US_STRIP ? mc_ds_tpl[0] :", "ctrl == OMCID_MC_US_STRIP ? mc_us_tpl[0] :",
     "MC ext-VLAN: US control 4"),
    ("tv_ds_replace_tci", "omcid_place.c", "\t\tds = 4;\n\t\tdtci = ", "\t\tds = 3;\n\t\tdtci = ", "tv household: VLAN 100"),
    ("tv_join_from_stream", "omcid_place.c", "\t\telse\n\t\t\te->J = plain_us(R);", "\t\telse\n\t\t\te->J = e->S;", "tv household:"),
    ("tv_pcp_kept_as_tci", "omcid_place.c", "\t} else if (J.pcp >= 0) {\n\t\tus = 2;", "\t} else if (J.pcp >= -1) {\n\t\tus = 2;", "tv 724:"),
    ("tv_undo_skipped", "omcid_place.c", "\t\tif (mi && mi->owner)\n\t\t\t(void)omci_mcast_msc_retag(ctx, mib, old_sub);",
     "\t\tif (0)\n\t\t\t(void)omci_mcast_msc_retag(ctx, mib, old_sub);", "tv household mutant"),
    ("tv_two_tags_taken", "omcid_place.c", "R.kind == TV_ONE ? (struct tv_tag){ TV_TWO, 0, -1 }",
     "R.kind == TV_ONE ? (struct tv_tag){ TV_ONE, g->us_tci & 0x0fffu, -1 }", "tv refused: joins with two tags"),
    ("tv_zte_unchecked", "omcid_place.c", "\tif (e->g.zte)\n\t\treturn tv_cannot(", "\tif (0)\n\t\treturn tv_cannot(", "tv refused: a ZTE"),
    ("tv_not_in_doc", "omcid_svc.c", "\tif (m->compiled && m->intent.has_mc) {", "\tif (0) {", "tv household: local.tv"),
    ("tv_plain_rows_ignored", "omcid_place.c", "\tif (k == TV_PLAIN_ROWS) {\n\t\ts32 v = t.kind", "\tif (0) {\n\t\ts32 v = t.kind",
     "tv plain:"),
    ("tv_plain_no_inverse", "omcid_place.c", "if (row_out((int)r, v) == (s32)S.vid)", "if (0)",
     "tv plain:"),
    # the DRY evaluation (tv.json choosable, TASKS #740 follow-up): the checks run only with a choice -> no choice, no verdict;
    # the document's ok inverted
    ("tv_dry_only_with_choice", "omcid_place.c", "\tbool ok = tv_check(&e);\n\tg_map.tv_join = OMCID_PL_VID_NULL;\n\tif (!in->has_mc)\n\t\treturn;",
     "\tbool ok;\n\tg_map.tv_join = OMCID_PL_VID_NULL;\n\tif (!in->has_mc)\n\t\treturn;\n\tok = tv_check(&e);", "tv dry:"),
    ("tv_dry_doc_inverted", "omcid_tv.c", "rb->boolean(rb->u, \"ok\", m->tv_can_ok);", "rb->boolean(rb->u, \"ok\", !m->tv_can_ok);",
     "tv dry: tv.json"),
    ("tv_cvid_unmapped", "omcid_mcc.c", "return tv_cvid.on && v == tv_cvid.from", "return 0 && v == tv_cvid.from", "tv cvid:"),
    # TASKS #730 (2) (W1160) OMCID-FIX(me78 merge): one table for a router port the OLT runs with a real ME 78
    ("me78_merge_not_asked", "omcid_me_vlan.c", "bool want = omcid_place_me78_rows(", "bool want = false && omcid_place_me78_rows(",
     "me78 merge:"),
    ("me78_rows_not_taken_off", "omcid_me_vlan.c", "\tm78_unmerge(ctx, me->instance);\n\trc = omci_api_vlan_tagging",
     "\trc = omci_api_vlan_tagging", "me78 merge: after the OLT's Set"),
    ("me78_rows_over_its_own", "omcid_api_vlan.c", "\tfor (u32 i = b.num_valid_rules; i-- > 0;) {",
     "\tfor (u32 i = 0; i > 0; i--) {", "me78 merge: the US set ends"),
    ("me78_lan_enable_mode_only", "omcid_me_vlan.c", "ds_mode != 0 || nds, (u8)id, us_mode != 0 || nus,",
     "ds_mode != 0, (u8)id, us_mode != 0,", "local: the ME 78's modes"),
    ("me78_slot_holder_refused", "omcid_place.c", "key / 65536u == 78u &&\n\t\t\t    (t78 = olt_find",
     "key / 65536u == 77u &&\n\t\t\t    (t78 = olt_find", "me78 merge:"),
    # W1023 OMCID-FIX(host link kept): ME 11's teardown clears the host link's port again (stock2's) — every re-registration
    # and every stop takes the router's link down (W1022 20 / 53, W1020 O4)
    # W1035 (W1042 F1): the host link's GPE LAN-port row made invalid at the teardown again (W1023 kept that half): lct0's rx
    # froze at a stop and for a moment at every re-registration
    ("host_link_row_invalid_at_teardown", "omcid_api_uni.c",
     "\t\treturn omci_map_id_remove(ctx, OMCI_MAP_PPTPETHUNI, me_id);   /* OMCID-FIX(host link kept) */\n"
     "\t(void)omci_api_lan_port_valid_set(ctx, (u16)idx, 0);\n",
     "\t\treturn (void)omci_api_lan_port_valid_set(ctx, (u16)idx, 0), omci_map_id_remove(ctx, OMCI_MAP_PPTPETHUNI, me_id);\n"
     "\t(void)omci_api_lan_port_valid_set(ctx, (u16)idx, 0);\n", "host link kept:"),
    ("host_link_cleared_at_teardown", "omcid_api_uni.c",
     "\tif (port == host_port(ctx))\n\t\treturn omci_map_id_remove(ctx, OMCI_MAP_PPTPETHUNI, me_id);   /* OMCID-FIX(host link kept) */\n",
     "", "host link kept:"),
    # ---- W1035 (the r671 review W1030 F1-F6; omcid_test_place.c t_place_r6_one_port, t_place_r6_ids_follow_mapper,
    # t_place_overlay_refused, t_place_yield_family, t_place_local_id_unique, t_place_hwtc_rows, t_place_set_olt_view,
    # t_place_r4_absent_uni, t_svc_tick_max): R6's ME 84 list built from the OLT's alone, a LOCAL ME 171 per row, a key wanted
    # twice in one compile; a refused write / undo dropping what is in force; the yield taking one class of a LOCAL port's
    # family (or none for a Create of an id ours holds no instance of, or one for a class the OLT cannot create); a LOCAL id
    # handed to two roles or to another identity; the overlay's row through HWTC's REPLACE; an OLT Set on the effective image;
    # R4's candidate on a UNI point the module lacks; the compile with no upper bound
    ("w1035_r6_list_olt_only", "omcid_place.c", "\t\t\tif (g_want.e[i].attr == 1)\n\t\t\t\tmemcpy(list, g_want.e[i].val, 24);\n",
     "\t\t\tif (0)\n\t\t\t\tmemcpy(list, g_want.e[i].val, 24);\n", "w1035 r6:"),
    ("w1035_r6_local_per_row", "omcid_place.c", "\t\t\tfor (b = 0; b < M.nr6b && M.r6b[b] != ap->me; b++) {}\n",
     "\t\t\tb = M.nr6b;\n", "w1035 r6:"),
    ("w1035_want_twice", "omcid_place.c", "\tstruct omcid_ov *e = want_same(OMCID_OV_ATTR, cls, inst, attr, NULL);\n",
     "\tstruct omcid_ov *e = NULL;\n", "w1035 r6:"),
    ("w1035_refused_drops", "omcid_overlay.c", "\t\t\t\t\tif (mm && !in_settle(mib, mm, gwas[g]))\n", "\t\t\t\t\tif (mm)\n",
     "w1035 refused"),
    ("w1035_undo_refused_drops", "omcid_overlay.c",
     "\t\t\t\tif (in_settle(mib, &g_in[i], g_in[i].applied))\n\t\t\t\t\tcontinue;   /* still ours: in force until a later undo is not refused */\n",
     "", "w1035 refused undo"),
    ("w1035_yield_one_class", "omcid_overlay.c",
     "\t\tif (g_in[i].w.op == OMCID_OV_LOCAL && g_in[i].w.inst == inst && ov_family(g_in[i].w.cls) == fam &&\n",
     "\t\tif (g_in[i].w.op == OMCID_OV_LOCAL && g_in[i].w.inst == inst && g_in[i].w.cls == cls &&\n", "w1035 yield"),
    ("w1035_family_no_84", "omcid_overlay.c", "\treturn cls == 48 || cls == 49 || cls == 50 || cls == 79 || cls == 84 ? 47 : cls;",
     "\treturn cls == 48 || cls == 49 || cls == 50 || cls == 79 ? 47 : cls;", "w1035 yield"),
    ("w1035_yield_needs_me", "omcid_dispatch.c", "\t\tif (me != &transient && omcid_overlay_is_local(m.class_id, m.instance)) {",
     "\t\tif (me && me != &transient && omcid_overlay_is_local(m.class_id, m.instance)) {", "w1035 yield"),
    ("w1035_yield_uncreatable", "omcid_dispatch.c", "\t\t\tif (m.action == OMCI_ACT_CREATE && cls->actions[OMCI_ACT_CREATE]) {",
     "\t\t\tif (m.action == OMCI_ACT_CREATE) {", "w1035 yield"),
    ("w1035_local_id_claimed", "omcid_place.c", " && !id_claimed(cls, (u16)id))\n\t\t\treturn (u16)id;", ")\n\t\t\treturn (u16)id;",
     "w1035 ids"),
    ("w1035_local_id_any_identity", "omcid_place.c", "e->cls == cls && e->ident == ident && !id_claimed(cls, e->inst))",
     "e->cls == cls && !id_claimed(cls, e->inst))", "w1035 ids"),
    ("w1035_hwtc_ours_replace", "omcid_me_vlan.c", "\tif (vendor == EV_HWTC && omcid_overlay_rows_mode() == OMCID_OV_ROWS_OLT) {",
     "\tif (vendor == EV_HWTC) {", "w1035 hwtc"),
    ("w1035_set_effective", "omcid_dispatch.c", "\t\t\t    omcid_overlay_set_begin(me, get_be16(m.content));", "\t\t\t    false;",
     "w1035 set"),
    ("w1035_r4_any_uni", "omcid_place.c", "\t\treturn p && r2_candidate(p);\n\t}\n\treturn false;\n}",
     "\t\treturn p && uni_side(p->tp);\n\t}\n\treturn false;\n}", "w1035 r4"),
    ("w1035_tick_no_max", "omcid_svc.c", " && (u32)(now_ms - g_write_since) < SVC_READS_MS))", "))", "w1035 tick"),
    # ---- TASKS #696 (W1089): the router point from the OLT's plan (omcid_test_place.c t_place_plan_point, t_place_plan_owner,
    # t_place_route, t_place_route_then_own, t_place_plan_held): the template's order instead of the services; R5 never routing a
    # point the module lacks; every port at P owning the LAN after a compile; the chosen port's update not re-run; its hook gone;
    # our LOCAL ME 171 not yielding the slot to the OLT's own; the hysteresis off; the copy without the OLT's rows; a write kept
    # by the default policy not asking for a compile
    ("plan_template_order", "omcid_place.c", "\tif (a->svc != b->svc)\n\t\treturn a->svc > b->svc;\n", "", "plan:"),
    ("plan_presence_first", "omcid_place.c", "\tif (a->svc != b->svc)\n\t\treturn a->svc > b->svc;\n\tif (a->kind != b->kind)",
     "\tif ((a->kind != PK_ROUTE) != (b->kind != PK_ROUTE))\n\t\treturn a->kind != PK_ROUTE;\n\tif (a->svc != b->svc)\n"
     "\t\treturn a->svc > b->svc;\n\tif (a->kind != b->kind)", "two points:"),
    ("plan_route_over_olt_slot", "omcid_place.c", "best->kind == PK_ROUTE && !route_slot_free(&key)) {",
     "best->kind == PK_ROUTE && 0) {", "two points mutant"),
    ("plan_never_route", "omcid_place.c", "\tif (best && !best->svc && best->kind == PK_ROUTE)\n",
     "\tif (best && best->kind == PK_ROUTE)\n", "route:"),
    ("plan_owner_any_at_p", "omcid_place.c", "\tif (g_dec.valid && g_dec.gen == mib->gen && g_dec.has_owner)\n\t\treturn bp_inst",
     "\tif (0)\n\t\treturn bp_inst", "owner:"),
    ("plan_no_refresh", "omcid_place.c", "\tif (M.has_lan && M.lan_rule == 1 && (!g_bound.any", "\tif (0 && M.has_lan && M.lan_rule == 1 && (!g_bound.any",
     "owner:"),
    ("plan_bound_hook_gone", "omcid_api_bridge.c", "\t\tomcid_place_lan_bound(ctx, bp_me_id);", "\t\t;", "owner:"),
    ("plan_no_slot_yield", "omcid_place.c", "\t\tomcid_overlay_yield(ctx, mib, 171, (u16)key);\n}", "\t\t;\n}", "then-own:"),
    ("plan_no_hysteresis", "omcid_place.c", " && (g_dec.traffic || bridge_traffic(prev->bridge))) {", " && 0) {", "held:"),
    ("plan_route_no_rows", "omcid_place.c", "\t\t\twant_row(5, id, rows[i], note);", "\t\t\t;", "route:"),
    # W1090 (TASKS #692 / #693 / #700): R8 (the OLT's service VLANs pass to the router as they are), the service-level check,
    # the multicast rule shared with the core, the per-service decision codes
    ("hgu_no_pass", "omcid_place.c", "\tif (!M.has_lan || !M.has_p171)\n\t\treturn;   /* no VLAN operation at P: frames cross",
     "\tif (1)\n\t\treturn;   /* no VLAN operation at P: frames cross", "hgu cu"),
    ("hgu_pass_dup", "omcid_place.c", "if (o == (s32)v[k] || r6_takers(v[k]) > 1 || o >= 0)", "if (o == (s32)v[k] || o >= 0)",
     "g7 mutant"),
    ("hgu_any_no_pass", "omcid_place.c", "r < 0 || row_out(r, 4095) != PL_OUT_DISCARD)", "r < 0 || 1)", "hgu ctc"),
    ("hgu_decision_flat", "omcid_place.c", "\t\t\ts->decision = tr ? \"translated\" : \"passed\";", "\t\t\ts->decision = \"passed\";",
     "hgu ctc"),
    # W1131 (R9 reports the OLT's handling, never chooses a VLAN): the owner's PVID ignored -> the map calls the OLT's rule in
    # force; a LOCAL ME 171 made with no setting of the owner's (the r677 regression's shape: a VLAN operation the OLT never asked)
    ("r9_owner_ignored", "omcid_place.c", "\tif (in->has_untag) {\n\t\tu->source = OMCID_PL_UT_OWNER;",
     "\tif (0) {\n\t\tu->source = OMCID_PL_UT_OWNER;", "r9 delivery uvlan"),
    ("r9_local_ev_always", "omcid_place.c", "\tif (!in->has_untag && !in->n_tr)\n\t\treturn;\n\tif (!M.has_p171) {",
     "\tif (!M.has_p171) {", "r9 delivery olt"),
    ("untag_answer_any_mac", "omcid_untag.c", "\tif (!mac_known(f->client) && !mac_known(f->dst))\n\t\treturn;\n", "", "check:"),
    ("untag_exc_never", "omcid_untag.c", "\tif (ctx && want != U.exc && ", "\tif (0 && ctx && want != U.exc && ", "check:"),
    ("untag_stop_noop", "omcid_untag.c", "\trc = exc_set(ctx, false);\n\tif (rc == 0)\n\t\tU.exc = false;",
     "\trc = 0;\n\tif (rc == 0)\n\t\tU.exc = false;", "check:"),
    ("untag_parse_unbounded", "omcid_untag.c", "if (b + 240 > end || b[236] != 99", "if (b[236] != 99", "untag:"),
    # W1112 (TASKS #692 safety): the observer's precondition — rows COPY to 176..183, the bound LAN profile, the GEM profile,
    # read again right before the write; the check's `unavailable` (never no_request); untagged.why before a bridge (W1108 F2)
    ("untag_snoop_ignored", "omcid_untag.c", "!= 0 || q[2] != 1u ||", "!= 0 ||", "unavailable:"),
    ("untag_queue_ignored", "omcid_untag.c", "q[1] < OMCID_UT_EXC_QUEUE_LO || q[1] > OMCID_UT_EXC_QUEUE_HI)",
     "q[1] > 0xffu)", "unavailable:"),
    ("untag_gem_unchecked", "omcid_untag.c", "a.ds_exception_profile != OMCID_UT_GEM_PROFILE)", "0)", "unavailable:"),
    ("untag_lan_profile_fixed", "omcid_untag.c", "OMCID_LAN_EXC_NO_PORT, U.lan_prof, set,", "OMCID_LAN_EXC_NO_PORT, 0, set,",
     "observer ok:"),
    ("untag_no_reread", "omcid_untag.c", "\t\tif (want && !obs_ready(ctx))\n", "\t\tif (0)\n", "unavailable:"),
    ("untag_unavail_no_request", "omcid_untag.c", "\t\ts->check = OMCID_UT_C_UNAVAILABLE;", "\t\ts->check = OMCID_UT_C_NO_REQUEST;",
     "unavailable:"),
    ("svc_untag_why_null", "omcid_place.c", "\t\tsnprintf(g_map.ut.why, sizeof g_map.ut.why, \"%s\", M.has_p ?",
     "\t\tif (0) snprintf(g_map.ut.why, sizeof g_map.ut.why, \"%s\", M.has_p ?", "pre-bridge:"),
    ("check_never_armed", "omcid_svc.c", "\tif (g_started && router_side_differs(&prev, &g_intent))", "\tif (0)", "check:"),
    ("check_armed_at_start", "omcid_svc.c", "\tif (g_started && router_side_differs(&prev, &g_intent))",
     "\tif (router_side_differs(&prev, &g_intent))", "check:"),
    ("rf_never", "omcid_place.c", "\tsvc_stored();\n\tsvc_video();\n", "\tsvc_stored();\n", "rf:"),
    ("rf_locked_counts", "omcid_place.c", "\t\tif (admin != 1)   /* (1 = locked", "\t\tif (admin != 99)   /* (1 = locked", "rf:"),
    ("rf_first_write_stands", "omcid_accept.c", "\t\t\t\t\t\t*admin = e->raw[k].v[0];",
     "\t\t\t\t\t\t{ *admin = e->raw[k].v[0]; break; }", "rf:"),
    # TASKS #717 (W1123): R8's IP-host arm (a VLAN the OLT ends at the ONT's own IP host also admitted at the router's port, never
    # offered to the router's untagged frames; kept for the owner's mgmt_vlan, the OLT's own addressing of the IP host, two takers, a TCI list),
    # defect A (an IP host sharing the router's bridge recognised), defect B (a pair only where the router's port admits the
    # VID), the purpose never guessed, the delivery member: omcid_test_place.c t_place_host*
    ("host_never", "omcid_place.c", "\t\thost_read(in);                    /* R8's IP-host arm", "\t\t;   /* R8's IP-host arm",
     "host:"),
    ("host_never_placed", "omcid_place.c", "\twant_attr(8, 84, M.lan_me, 1, list, 24, note);\n", "", "host:"),
    ("host_no_mgmt_exception", "omcid_place.c", "e->kept = v[j] == in->mgmt_vid ? HK_MGMT :", "e->kept = 0 ? HK_MGMT :",
     "host mgmt"),
    ("host_no_addr_exception", "omcid_place.c", "hm && (hm->flags & OMCI_ME_F_OLT_ADDR) ? HK_ADDR :", "0 ? HK_ADDR :", "host addr"),
    ("host_addr_never_flagged", "omcid_me_uni.c", "\t\t\tme->flags |= OMCI_ME_F_OLT_ADDR;", "\t\t\t;", "host addr"),
    ("host_addr_sticky", "omcid_me_uni.c", "\t\t\tme->flags &= ~OMCI_ME_F_OLT_ADDR;", "\t\t\t;", "host addr"),
    ("host_two_takers", "omcid_place.c", "r6_takers(v[j]) > 1 ? HK_DUP :", "0 ? HK_DUP :", "host dup"),
    ("host_tci_list", "omcid_place.c", "&& !(fl & 0xc0u) && mask == 0x0fffu;", "&& !(fl & 0xc0u);", "host filter"),
    ("host_shared_unseen", "omcid_place.c", "\t\t\tif (M.host[i].ani == p->me || port_takes(p->me, M.host[i].vid)) {",
     "\t\t\tif (0) {", "host:"),
    ("host_dup_one_said", "omcid_place.c", "\t\t\tif (M.host[i].ani == p->me || port_takes(p->me, M.host[i].vid)) {",
     "\t\t\tif (M.host[i].ani == p->me) {", "host dup"),
    ("host_other_bridge_unseen", "omcid_place.c", "\t\t\tif (q->tp == 4 && !h)\n\t\t\t\th = q;", "\t\t\t;", "host bridge"),
    ("host_purpose_guessed", "omcid_place.c", "\t\t} else if (host && s->host.sip) {", "\t\t} else if (host) {", "host:"),
    ("host_named_internet", "omcid_place.c", "!strcmp(s->purpose, \"unknown\") && !host && yes", "!strcmp(s->purpose, \"unknown\") && yes",
     "host owner"),
    ("host_sip_store_unread", "omcid_place.c", "|| omcid_accept_class_held(150) ||", "||", "host sip"),
    ("host_defect_b", "omcid_place.c", " || !port_takes(p->me, (u16)ov) || !port_takes(M.lan_me, (u16)ov)) {",
     " || !port_takes(p->me, (u16)ov)) {", "defect b"),
    # (W1187: `by` is the walked delivery's — an owner's setting for the service's VLAN in force and giving that form)
    ("host_delivery_by", "omcid_place.c", "\t\t\ts->d_by = mine && form_is(rx, own, 1) ? \"owner\" : \"engine\";",
     "\t\t\ts->d_by = \"engine\";", "host owner"),
    ("host_delivery_vlan", "omcid_place.c",
     "\t\t\ts->d_choice = rx == PL_OUT_UNTAGGED ? \"untagged\" : rx == s->d_olt_vid ? \"tagged\" : \"vlan\";",
     "\t\t\ts->d_choice = rx == PL_OUT_UNTAGGED ? \"untagged\" : \"tagged\";", "host owner"),
    # (W1187: the pairs' reading stays for a service with no single operator VLAN — the household TV's multicast flow)
    ("pairs_delivery_vlan", "omcid_place.c", "\t\t\t\ts->d_choice = a[k].olt_vid == s->r_vid ? \"tagged\" : \"vlan\";",
     "\t\t\t\ts->d_choice = \"tagged\";", "tv household"),
    ("mc_rule_split", "omcid_place.c", "\t\ts->delivered = \"yes\";\n\t\tsnprintf(s->why, sizeof s->why, \"the OLT set up no multicast subscriber",
     "\t\ts->delivered = \"no\";\n\t\tsnprintf(s->why, sizeof s->why, \"the OLT set up no multicast subscriber", "g1 (TASKS #693)"),
    ("plan_local_read_by_olt", "omcid_dispatch.c", "\t\t\t} else {\n\t\t\t\tme = NULL;\n\t\t\t}", "\t\t\t} else {\n\t\t\t\t;\n\t\t\t}",
     "route: the OLT's Get of our port"),
    ("plan_stored_write_silent", "omcid_dispatch.c",
     "\t\tomcid_svc_olt_frame(m.class_id, m.action);   /* TASKS #696: a write kept there", "\t\t;   /* TASKS #696: a write kept there",
     "route:"),
    # W1035 OMCID-FIX(lct punt kept): ME 83's teardown clears lct0's management punt again (stock2's locked update) — every
    # stop, crash-loop exit and in-process MIB rebuild cut local management (W1028 F1)
    ("lct_punt_cleared_at_teardown", "omcid_me_lct.c",
     "\treturn omcid_uni_map_id_remove(OMCID_UNI_MAP_LCT, me_id);   /* OMCID-FIX(lct punt kept): no update(me_id, 1) */\n",
     "\trc = omci_api_pptp_lct_uni_update(ctx, me_id, 1);\n\tif (rc != 0)\n\t\treturn rc;\n"
     "\treturn omcid_uni_map_id_remove(OMCID_UNI_MAP_LCT, me_id);\n", "lct punt kept"),
    # W1035: THE LCT device rule (gpon_keys.c gk_lct_device — omcid's -g and config_onu's LAN_PORT filter): the legacy ifname
    # not read (W906's .device only), an ifname list taken whole, netifd's own answer not asked
    ("lct_rule_no_ifname", "../common/gpon_keys.c", ": device ? device : ifname ? ifname : \"\";", ": device ? device : \"\";",
     "cfg lct:"),
    ("lct_rule_empty_device_falls_through", "../common/gpon_keys.c", ": device ? device : ifname ? ifname : \"\";",
     ": device && device[0] ? device : ifname ? ifname : \"\";", "cfg lct:"),
    ("lct_rule_ifname_whole", "../common/gpon_keys.c", "\tsize_t n = src == ifname ? strcspn(src, \" \\t\") : strlen(src);",
     "\tsize_t n = strlen(src);", "cfg lct:"),
    ("lct_rule_no_netifd", "omcid_config.c", "\t\t    io->lct_netifd(io->user, nd, sizeof nd) != 0)\n", "\t\t    1)\n", "cfg lct:"),
    ("local_17th_silent", "../common/omng_intent.c", "\t\t\t\trefused(out, \"tvlan\", grp, \"more than 16 pairs: this pair and every later one are not used\");\n",
     "", "local:"),
    # TASKS #687 (W1064): the persona mechanism and the FGW6 persona (omcid_persona.h; omcid_test_persona.c) — each rule of
    # the OEM's answers off, one at a time (make test-omcid-persona-mutants)
    ("persona_equip_not_matched", "omcid_persona.c",
     "str_eq(v, id->vendor) && !strncmp(e, id->equip, strlen(id->equip))", "str_eq(v, id->vendor)", PE),
    # W1153: THE OWNER'S CHOICE (gpon.onu.persona; omcid_test_persona.c t_persona_owner) — the option ignored, a refused name
    # taken (no validator), generic keeping the identity's device, the overlay no longer named, identity_match not computed or
    # matching on anything, the document's device list empty, a refused name not logged, the reserved names let into a library
    ("persona_owner_ignored", "omcid_profile.c", "\tif (c->persona_opt[0] && !str_eq(c->persona_opt, \"auto\")) {", "\tif (0) {", PE),
    ("persona_owner_unvalidated", "omcid_profile.c",
     "\t\tif (gk_check(\"gpon.onu.persona\", c->persona_opt, NULL, NULL, NULL, 0) != GK_OK) {",
     "\t\tif (0) {", PE),
    ("persona_owner_generic_keeps_device", "omcid_profile.c", "\t\t\td = NULL;\n\t\t\tp->generic = true;", "\t\t\tp->generic = true;", PE),
    ("persona_identity_match_always", "omcid_profile.c",
     "p->idmatch = (s8)omcid_persona_ids_match(d, c->vendor_id, c->equipment_id);",
     "p->idmatch = d ? 1 : -1;", PE),
    ("persona_ids_match_any", "omcid_persona.c", "return ident_pair(vendor, equip, v, e) && ids_hit(p, v, e) ? 1 : 0;", "return 1;", PE),
    # (W1189: the devices and the stacks are the library document's — library.json: its device list empty; a local
    # profile's entry listing more than its name and label)
    ("persona_library_doc_no_devices", "omcid_profile.c",
     "\tfor (u32 i = 0; lib && i < lib->ndev; i++) {\n\t\tconst struct omcid_persona *d = &lib->p[i];\n\t\tbool any = false;",
     "\tfor (u32 i = 0; 0 && lib && i < lib->ndev; i++) {\n\t\tconst struct omcid_persona *d = &lib->p[i];\n\t\tbool any = false;", "persona resolve library"),
    ("persona_library_doc_local_whole", "omcid_profile.c",
     "\t\tomcid_rb_kstr(rb, \"stack\", d->local ? NULL : d->stack_name);",
     "\t\tomcid_rb_kstr(rb, \"stack\", d->stack_name);", "persona resolve library"),
    ("persona_owner_bad_unlogged", "omcid_config.c",
     "\t\tif (pr->base_bad) {\n\t\t\tsnprintf(l, sizeof l,",
     "\t\tif (0) {\n\t\t\tsnprintf(l, sizeof l,", PE),
    ("persona_library_reserved_names", "omcid_library.c",
     "\t\tif (i < ndev && (str_eq(p[i].name, \"auto\") || str_eq(p[i].name, \"generic\")))\n",
     "\t\tif (0)\n", PE),
    ("persona_me_types_ours", "omcid_me_equip.c", "u32 n = omcid_persona_me_types(buf, cap);", "u32 n = 0;", PE),
    ("persona_omcc_not_presented", "omcid_me_equip.c", "if (id && id->omcc >= 0)", "if (0)", PE),
    # W1091 (TASKS #694 / #695), W1189 (library format 3, package C1): THE loader (omcid_library.c) — the schema fence, each
    # refusal of the format-3 fields (the check a mutant must fail is the refusal's own: "persona library refuses: <why>"),
    # the evidence rule (a device chosen only by name applies every fact; a stack's and an automatic device's provisional
    # facts are held), the local profiles (a bad file disables only itself), the cache (the same library for unchanged files;
    # the sweep frees what no live configuration holds), the row grammar's parser, the template loader's `present` fact
    ("persona_lib_unknown_field", "omcid_library.c",
     "\t\tif (!is_text_key(kt) && !in_list(kt, allowed) && !str_eq(kt, extra))\n\t\t\treturn fail(c, \"%s: unknown field \\\"%s\\\"\", what, kt);",
     "\t\tif (0)\n\t\t\treturn false;", PE),
    ("persona_lib_format_any", "omcid_library.c",
     "\tif (!member(sd, \"format\", &v) || !jv_s64(v, &fmt) || fmt != 3)\n\t\treturn fail(c, \"the library is not format 3\");",
     "\tif (0)\n\t\treturn false;", "persona library refuses: not format 3"),
    ("persona_lib_devices_unbounded", "omcid_library.c",
     "\tif (wd > OMCID_LIB_DEV_MAX - OMCID_LIB_LOCAL_MAX)",
     "\tif (0)", "persona library refuses: more than 512 devices"),
    ("persona_lib_stacks_unbounded", "omcid_library.c",
     "\tif (ws > OMCID_LIB_STK_MAX)",
     "\tif (0)", "persona library refuses: more than 64 stacks"),
    ("persona_lib_x_name_shipped", "omcid_library.c",
     "\t\tif (!strncmp(p[i].name, \"x_\", 2))",
     "\t\tif (0)", "persona library refuses: a name starting x_"),
    ("persona_lib_device_named_as_stack", "omcid_library.c",
     "\t\t\tif (str_eq(p[i].name, p[j].name))\n\t\t\t\treturn fail(c, \"%s names a device and a stack\", p[i].name);",
     "\t\t\tif (0)\n\t\t\t\treturn false;", "persona library refuses: names a device and a stack"),
    ("persona_lib_stack_unchecked", "omcid_library.c",
     "\t\t\tif (!has)\n\t\t\t\treturn fail(c, \"device %s: stack \\\"%s\\\" is not a stack of the library\", p[i].name, p[i].stack_name);",
     "\t\t\tif (0)\n\t\t\t\treturn false;", "persona library refuses: stack \"nobody\""),
    ("persona_lib_overlap_any_device", "omcid_library.c",
     "\t\tfor (u32 j = i + 1; omcid_persona_automatic(&p[i]) && j < ndev; j++)\n\t\t\tfor (u32 a = 0; omcid_persona_automatic(&p[j]) && a < p[i].nids; a++)",
     "\t\tfor (u32 j = i + 1; j < ndev; j++)\n\t\t\tfor (u32 a = 0; a < p[i].nids; a++)", "persona library: an AUTOMATIC device"),
    ("persona_lib_provisional_automatic", "omcid_persona.c",
     "\treturn p && p->kind == OMCID_PK_DEVICE && p->nids && p->evidence != OMCID_PEV_PROVISIONAL;",
     "\treturn p && p->kind == OMCID_PK_DEVICE && p->nids;", "persona owner provisional"),
    ("persona_lib_quirk_any_word", "omcid_library.c",
     "\t\tif (!w)\n\t\t\treturn fail(c, \"quirk \\\"%s\\\" is not one of its words\", t);",
     "\t\tif (!w)\n\t\t\tcontinue;", "persona library refuses: quirk"),
    ("persona_lib_action_any_word", "omcid_library.c",
     "\t\t\t*id = FACT_ACTS[i];\n\t\t\treturn true;\n\t\t}\n\treturn fail(c, \"%s \\\"%s\\\" is not one of its words\", what, t);",
     "\t\t\t*id = FACT_ACTS[i];\n\t\t\treturn true;\n\t\t}\n\t*id = OMCI_ACT_GET;\n\treturn true;", "persona library refuses: refusal action"),
    ("persona_lib_match_empty", "omcid_library.c",
     "\t\tif (!jv_is(v, '[') || !(n = jv_count(v)) || n > 32u)\n\t\t\treturn fail(c, \"match must be a list of 1-32 identities\");",
     "\t\tif (!jv_is(v, '[') || (n = jv_count(v)) > 32u)\n\t\t\treturn fail(c, \"match must be a list of 1-32 identities\");", "persona library refuses: match must be a list"),
    ("persona_lib_gate_every_device", "omcid_library.c",
     "\tc->gate = omcid_persona_automatic(p);",
     "\tc->gate = true;", "persona library: a device chosen only by name"),
    ("persona_lib_provisional_applied", "omcid_library.c",
     "\tif (ev != OMCID_PEV_PROVISIONAL || !c->gate)\n\t\treturn p;",
     "\tif (1)\n\t\treturn p;", PL),
    ("persona_lib_two_templates", "omcid_library.c",
     "\tif (p->mib && p->module_mib)",
     "\tif (0)", "persona library refuses: mib and module_mib"),
    ("persona_lib_shape_beside_mib", "omcid_library.c",
     "\tif (p->mib && (p->uni_type || p->veip_layout || p->pon_slot || p->ip_hosts))",
     "\tif (0)", "persona library refuses: shape the module's template"),
    ("persona_lib_template_fields_anywhere", "omcid_library.c",
     "\tif (!p->mib && (p->router_cls || member(o, \"sink_classes\", &v)))",
     "\tif (0 && (p->router_cls || member(o, \"sink_classes\", &v)))", "persona library refuses: shape a template device"),
    ("persona_lib_option_unvalidated", "omcid_library.c",
     "\tif (!t[0] || gk_check(opt, t, NULL, NULL, NULL, 0) != GK_OK) {",
     "\tif (!t[0]) {", "persona library refuses: ident_pad"),
    ("persona_lib_iop_mask_unbounded", "omcid_library.c",
     "\t\tif (!vint(c, v, 0, 4294967295ll, \"iop_mask\", &i64))",
     "\t\tif (!vint(c, v, 0, 99999999999ll, \"iop_mask\", &i64))", "persona library refuses: iop_mask"),
    ("persona_lib_cp_sync_one_mode", "omcid_library.c",
     "\t\tp->cp_sync = (u8)(1u + (str_eq(sync, \"all\") ? OMCID_ME6_ALL : str_eq(sync, \"1\") ? OMCID_ME6_VERSION : OMCID_ME6_OFF));",
     "\t\tp->cp_sync = 1u;", "persona library format 3: the model fields"),
    # (W1189 R3: the base's cp_hw_ver_sync is a VALUE the resolver turns into the identity the circuit pack's init reads —
    # the quirk it was bridged to until C2 is gone)
    ("persona_card_sync_base_ignored", "omcid_config.c",
     "\t} else if (d && d->cp_sync) {   /* profile-mutant:card_base */",
     "\t} else if (0) {", "persona g010g_r: a circuit pack"),
    # (W1189 R3: the base's label samples are presented where the owner's option is empty)
    ("persona_label_base_ignored", "omcid_config.c",
     "\t} else if (which < OMCID_PL__N && d && d->sample[which]) {   /* profile-mutant:label_base */",
     "\t} else if (0) {", PE),
    ("persona_lib_mib_text_anywhere", "omcid_library.c",
     "\tif (!keys_ok(c, o, DEV_KEYS, \"the entry\", export_doc ? \"mib_text\" : NULL))",
     "\tif (!keys_ok(c, o, DEV_KEYS, \"the entry\", \"mib_text\"))", "persona library refuses: unknown field \"mib_text\""),
    ("persona_lib_export_two_templates", "omcid_library.c",
     "\t\tif (mib)\n\t\t\treturn fail(c, \"mib beside mib_text: an export carries its template inline\");",
     "\t\tif (0)\n\t\t\treturn false;", "persona check: an export's fence"),
    ("persona_lib_export_any_row", "omcid_library.c",
     "\t\t\tif (!jv_str(x, t, sizeof t) || !omng_prow_parse(OMNG_PROW_FACT, t, &r, NULL, 0) || r.scope != OMNG_PS_STACK)",
     "\t\t\tif (!jv_str(x, t, sizeof t) || !omng_prow_parse(OMNG_PROW_FACT, t, &r, NULL, 0))", "persona check: an export's fence"),
    ("persona_lib_label_unvalidated", "omcid_library.c",
     "\t\tif (!jv_is(v, '\"') || !jv_str(v, t, sizeof t) || !t[0] || gk_check(OPT[i], t, NULL, NULL, NULL, 0) != GK_OK)",
     "\t\tif (!jv_is(v, '\"') || !jv_str(v, t, sizeof t) || !t[0])", "persona library refuses: label_values.vendor_id"),
    ("persona_lib_label_beside_images", "omcid_library.c",
     "\tif ((p->sample[OMCID_PL_SW0] || p->sample[OMCID_PL_SW1]) && member(o, \"sw_images\", &v))",
     "\tif (0)", "persona library refuses: beside sw_images"),
    ("persona_lib_label_any_key", "omcid_library.c",
     "\tif (!keys_ok(c, lv, K, \"label_values\", NULL))\n\t\treturn false;",
     "\tif (0)\n\t\treturn false;", "persona library refuses: label_values: unknown field"),
    ("persona_lib_lines_unbounded", "omcid_library.c",
     "\t\tif (!jv_is(v, '[') || (n = jv_count(v)) > 16u)\n\t\t\treturn fail(c, \"lines must be a list of at most 16 lines\");",
     "\t\tif (!jv_is(v, '[') || (n = jv_count(v)) > 9999u)\n\t\t\treturn fail(c, \"lines must be a list of at most 16 lines\");", "persona library refuses: at most 16 lines"),
    ("persona_lib_lines_any_key", "omcid_library.c",
     "\t\t\tif (!jv_is(x, '{') || !keys_ok(c, x, ok, \"lines\", NULL))",
     "\t\t\tif (!jv_is(x, '{'))", "persona library refuses: lines: unknown field"),
    ("persona_lib_operators_unbounded", "omcid_library.c",
     "\t\tif (!jv_is(v, '[') || (n = jv_count(v)) > 16u)\n\t\t\treturn fail(c, \"operators must be a list of at most 16 names\");",
     "\t\tif (!jv_is(v, '[') || (n = jv_count(v)) > 9999u)\n\t\t\treturn fail(c, \"operators must be a list of at most 16 names\");", "persona library refuses: at most 16 names"),
    ("persona_lib_advice_any_key", "omcid_library.c",
     "\t\tif (!keys_ok(c, x, KEYS[w], what, NULL))\n\t\t\treturn false;\n\t\tr->kind = (u8)w;",
     "\t\tr->kind = (u8)w;", "persona library refuses: router_advice wan_mac_gateway"),
    ("persona_lib_advice_unbounded", "omcid_library.c",
     "\tif (!jv_is(v, '[') || (n = jv_count(v)) > 8u)",
     "\tif (!jv_is(v, '[') || (n = jv_count(v)) > 99u)", "persona library refuses: at most 8 rows"),
    ("persona_lib_advice_required_optional", "omcid_library.c",
     "\t\tif (!member(x, \"required\", &y) || !vbool(c, y, \"required\", &r->required))",
     "\t\tif (member(x, \"required\", &y) && !vbool(c, y, \"required\", &r->required))", "persona library refuses: router_advice mtu: required"),
    ("persona_lib_advice_vid_any", "omcid_library.c",
     "\t\t\tif (!member(x, \"vid\", &y) || !vint(c, y, 1, 4094, \"vid\", &i64) || !member(x, \"tagged\", &y) ||",
     "\t\t\tif (!member(x, \"vid\", &y) || !vint(c, y, 1, 65535, \"vid\", &i64) || !member(x, \"tagged\", &y) ||", "persona library refuses: vid"),
    ("persona_lib_advice_text_any", "omcid_library.c",
     "\t\t\t\tif (*q < 0x20 || *q > 0x7e)",
     "\t\t\t\tif (0)", "persona library refuses: text of plain characters"),
    ("persona_lib_advice_mtu_any", "omcid_library.c",
     "!vint(c, y, 576, 9216, \"bytes\", &i64)",
     "!vint(c, y, 0, 65535, \"bytes\", &i64)", "persona library refuses: bytes must be a whole number"),
    ("persona_lib_fixed_unbounded", "omcid_library.c",
     "\tif (!jv_is(v, '[') || n > OMNG_PROW_MAX)",
     "\tif (!jv_is(v, '['))", "persona library refuses: fixed_answers must be a list of at most 32 rows"),
    ("persona_lib_fixed_result_8", "omcid_library.c",
     "\t\tif (!member(x, \"result\", &y) || !vint(c, y, 0, 9, \"fixed answer result\", &res) || res == 8)",
     "\t\tif (!member(x, \"result\", &y) || !vint(c, y, 0, 9, \"fixed answer result\", &res))", "persona library refuses: result 0-7 or 9"),
    ("persona_lib_fixed_twice", "omcid_library.c",
     "\t\t\tif (q->cls == row.cls && q->action == row.action && q->any_inst == row.any_inst && q->inst == row.inst &&\n"
     "\t\t\t    q->mask == row.mask)",
     "\t\t\tif (0)", "persona library refuses: is answered twice"),
    ("persona_lib_fixed_action_index", "omcid_library.c",
     "\t\trow.action = PACT_IDS[w];",
     "\t\trow.action = (u8)w;", "persona rows: the action words"),
    ("persona_lib_absent_beside_known", "omcid_library.c",
     "\tif (member(o, \"absent_classes\", &v) && member(o, \"known_classes\", &v))",
     "\tif (0)", "persona library refuses: absent_classes beside known_classes"),
    ("persona_lib_absent_dropped", "omcid_library.c",
     "\t\tdst->absent = a;\n\t\tdst->nabsent = k;",
     "\t\tdst->absent = a;\n\t\tdst->nabsent = 0;", "persona library format 3: fixed_answers"),
    ("persona_lib_prefixes_unbounded", "omcid_library.c",
     "\t\tif (!jv_is(v, '[') || (n = jv_count(v)) > 8u || (n && !(pre = aalloc(c->A, n * (u32)sizeof *pre))))",
     "\t\tif (!jv_is(v, '[') || (n = jv_count(v)) > 99u || (n && !(pre = aalloc(c->A, n * (u32)sizeof *pre))))", "persona library refuses: prefixes: at most 8"),
    ("persona_local_evidence_kept", "omcid_library.c",
     "\t\tp->evidence = OMCID_PEV_PROVISIONAL;\n\t\tp->evidence_from = 0;",
     "\t\tp->evidence_from = 0;", "persona local: a local device's evidence is forced provisional"),
    ("persona_local_stack_unchecked", "omcid_library.c",
     "\tif (p->stack_name && (!name_ok(p->stack_name) || (c->ship && !src_stack(c->ship, p->stack_name))))",
     "\tif (p->stack_name && !name_ok(p->stack_name))", "persona local refuses: stack"),
    ("persona_local_any_name", "omcid_library.c",
     "\tif (!member(dev, \"name\", &nm) || !jv_str(nm, n, sizeof n) || !name_ok(n) || strncmp(n, \"x_\", 2) || !n[2]) {",
     "\tif (!member(dev, \"name\", &nm) || !jv_str(nm, n, sizeof n) || !name_ok(n)) {", "persona local refuses: the device's name must start x_"),
    ("persona_local_file_any_device", "omcid_library.c",
     "\tif (file && !str_eq(file, want)) {",
     "\tif (0) {", "persona local refuses: its file must be"),
    ("persona_local_template_any_name", "omcid_library.c",
     "\t\tif (!str_eq(file, path))\n\t\t\treturn fail(c, \"mib \\\"%s\\\": a local profile's template is named %s\", file, path);",
     "\t\tif (0)\n\t\t\treturn false;", "persona local refuses: a local profile's template is named"),
    ("persona_local_more_than_four", "omcid_library.c",
     "\tfor (u32 i = 0; i < nlist && tried < OMCID_LIB_LOCAL_MAX; i++) {",
     "\tfor (u32 i = 0; i < nlist; i++) {", "persona local: 12 profiles"),
    ("persona_local_bad_costs_others", "omcid_library.c",
     "\t\t\t\tsnprintf(r->error, sizeof r->error, \"%s\", S->error);\n\t\t\t\tsrc_free(S);\n\t\t\t\tcontinue;",
     "\t\t\t\tsnprintf(r->error, sizeof r->error, \"%s\", S->error);\n\t\t\t\tsrc_free(S);\n\t\t\t\tbreak;", "persona local refuses"),
    ("persona_local_not_a_device", "omcid_library.c",
     "\t\tV->pub.ndev = ship->ndev + L->nloc;",
     "\t\tV->pub.ndev = ship->ndev;", "persona local"),
    ("persona_cache_never_same", "omcid_library.c",
     "\t\tif (!memcmp(V->pub.key, key, sizeof key)) {",
     "\t\tif (0) {", "persona cache"),
    ("persona_cache_never_frees", "omcid_library.c",
     "\t\t*pv = V->next;\n\t\tview_free(V);",
     "\t\tpv = &V->next;", "persona cache"),
    ("persona_cache_frees_live", "omcid_library.c",
     "\t\t\tV->mark = live[i] == &V->pub;",
     "\t\t\tV->mark = false;", "persona cache"),
    ("persona_doc_no_router_advice", "omcid_profile.c",
     "\tfor (u32 i = 0; d && i < d->nadvice; i++)\n\t\tadvice_render(rb, &d->advice[i], true);",
     "\tfor (u32 i = 0; 0 && d && i < d->nadvice; i++)\n\t\tadvice_render(rb, &d->advice[i], true);", "persona profile fgw6: what the router must do"),
    ("persona_doc_no_local", "omcid_profile.c",
     "\tfor (u32 i = 0; lib && i < lib->nlocal; i++) {",
     "\tfor (u32 i = 0; 0 && lib && i < lib->nlocal; i++) {", "persona local: the document's library.local"),
    ("persona_mibfile_present_ignored", "omcid_mibfile.c",
     " && !(oem && attr <= 16 && (oem->present & omci_attr_bit((u8)attr)))",
     "", "persona g010g_r: a template line carries"),
    ("persona_rows_result_8", "../common/omng_prof_rows.c",
     "\tif (*q != '=' || !((q[1] >= '0' && q[1] <= '7') || q[1] == '9') || q[2])",
     "\tif (*q != '=' || !(q[1] >= '0' && q[1] <= '9') || q[2])", "persona rows: what is no row is refused"),
    ("persona_rows_attr_17", "../common/omng_prof_rows.c",
     "\tif (!number(&q, 2, 16, &n) || !n)",
     "\tif (!number(&q, 2, 99, &n) || !n)", "persona rows: what is no row is refused"),
    ("persona_rows_class_takes_access", "../common/omng_prof_rows.c",
     "(a = word_at(ACCESS_WORDS, q, strlen(q))) < OMNG_PA_ABSENT)",
     "(a = word_at(ACCESS_WORDS, q, strlen(q))) < 0)", "persona rows: what is no row is refused"),
    ("persona_rows_six_digits", "../common/omng_prof_rows.c",
     "\twhile (*q >= '0' && *q <= '9' && n < maxdig) {",
     "\twhile (*q >= '0' && *q <= '9' && n < maxdig + 1u) {", "persona rows: what is no row is refused"),
    ("persona_rows_not_canonical", "../common/omng_prof_rows.c",
     "\t\tsnprintf(out, cap, \"%u.%s%s%s=%u\", (unsigned)r->cls, ACTION_WORDS[r->action], inst, mask, (unsigned)r->result);",
     "\t\tsnprintf(out, cap, \"%05u.%s%s%s=%u\", (unsigned)r->cls, ACTION_WORDS[r->action], inst, mask, (unsigned)r->result);",
     "persona rows: the canonical text"),
    # W1208: the mask's canonical text (0x and four lower-case hex digits) — a format that writes it otherwise is not canonical
    ("persona_rows_mask_not_canonical", "../common/omng_prof_rows.c",
     "\t\t\tsnprintf(mask, sizeof mask, \"/0x%04x\", (unsigned)r->mask);",
     "\t\t\tsnprintf(mask, sizeof mask, \"/0x%x\", (unsigned)r->mask);", "persona rows: the canonical text"),
    ("persona_rows_mask_any_action", "../common/omng_prof_rows.c",
     "\t\tif (!omng_prow_action_masked((unsigned)a))", "\t\tif (0)",
     "persona rows: what is no row is refused"),
    ("persona_lib_mask_any_action", "omcid_library.c",
     "\t\t\tif (!omng_prow_action_masked(w))", "\t\t\tif (0)", "persona library refuses: a mask is only for a request"),
    ("persona_lib_mask_dropped", "omcid_library.c", "\t\trow.mask = (u16)mask;", "\t\trow.mask = 0;",
     "persona library format 3: fixed_answers mask"),
    ("persona_lib_evidence_from_dropped", "omcid_library.c", "\t\t\tp->evidence_from |= (u8)EVFROM_BITS[w];", "\t\t\t;",
     "persona library format 3: evidence_from"),
    ("persona_local_evidence_from_kept", "omcid_library.c", "\t\tp->evidence_from = 0;\n\t\tp->local = true;",
     "\t\tp->local = true;", "persona local: a local device's evidence is forced provisional"),
    # W1092's dying_gasp rule, now the loader's: absent = on (that a false has its evidence is the build's rule since the
    # installed library carries no provenance text: src/presets/test_library.py)
    ("persona_lib_dying_gasp_default_off", "omcid_library.c", "\tbool b = true;\n\tp->dying_gasp = true;",
     "\tbool b = true;\n\tp->dying_gasp = false;", PE),
    # TASKS #688 (W1092): the persona's Dying_Gasp property ignored / not published in omcid.json
    ("persona_dying_gasp_ignored", "omcid_persona.c",
     "\treturn g_have ? g_run.dying_gasp : OMNG_LINE_DYING_GASP_NO_PERSONA;   /* persona-mutant:dying_gasp */",
     "\treturn OMNG_LINE_DYING_GASP_NO_PERSONA;", PE),
    ("persona_doc_dying_gasp_constant", "omcid_profile.c",
     "\trb->boolean(rb->u, \"dying_gasp\", p->dying_gasp);\n\trb->str(rb->u, \"dying_gasp_from\"",
     "\trb->boolean(rb->u, \"dying_gasp\", OMNG_LINE_DYING_GASP_NO_PERSONA);\n\trb->str(rb->u, \"dying_gasp_from\"", PE),
    # TASKS #734 (W1189 package C0): THE VERSION-2 DOCUMENT (omcid_profile.c; omcid_test_profile.c) — a presented row dropped, a
    # `from` swapped, a key that does not cover a value / that lets a label value into model_key, a change equal to the base
    # counted, the base's sample lost, an unused option judged in force, a stack fact shown in force under a device that
    # answers by its own rule, the version-2 members not rendered, the file's fallback rendering them anyway
    ("persona_profile_row_dropped", "omcid_profile.c",
     "\t\tif (str_eq(PROFILE_FIELDS[i].kind, \"value\")) {   /* profile-mutant:row */",
     "\t\tif (str_eq(PROFILE_FIELDS[i].kind, \"value\") && !str_eq(PROFILE_FIELDS[i].id, \"tm_option\")) {", PP),
    ("persona_profile_from_swapped", "omcid_config.c", "\t\tt = own;\n\t\tf = OMCID_BY_OWNER;", "\t\tt = own;\n\t\tf = OMCID_BY_DEVICE;", PP),
    ("persona_profile_key_skips_value", "omcid_profile.c",
     "k2_item(&k, label, 'B', r->val.bytes, r->val.nbytes);   /* profile-mutant:key_value */", "k2_item(&k, label, 'B', NULL, 0);", PP),
    ("persona_profile_key_skips_facts", "omcid_profile.c", "\tk2_item(&k, false, 'E', facts, sizeof facts);\n", "", PP),
    ("persona_profile_model_key_label", "omcid_profile.c",
     "\tif (!label)\n\t\tk_item(&k->model, tag, p, n);   /* profile-mutant:model_key */", "\tk_item(&k->model, tag, p, n);", PP),
    ("persona_profile_same_counted", "omcid_profile.c",
     "u8 kept = r && r->from == OMCID_BY_OWNER && val_same(r) ? OMCID_CS_SAME : OMCID_CS_APPLIED;   /* profile-mutant:same */",
     "u8 kept = r && r->from == OMCID_BY_OWNER && val_same(r) && 0 ? OMCID_CS_SAME : OMCID_CS_APPLIED;", PP),
    ("persona_profile_base_sample_off", "omcid_profile.c", "\tif (d->sample[which]) {", "\tif (0) {", PP),
    ("persona_profile_unused_applied", "omcid_profile.c",
     "\tif (un) {\n\t\t*why = un;\n\t\treturn OMCID_CS_UNUSED;\n\t}",
     "\tif (0) {\n\t\t*why = un;\n\t\treturn OMCID_CS_UNUSED;\n\t}", PP),
    ("persona_profile_stack_fact_always", "omcid_profile.c", "\t\t\tif (stk) {   /* profile-mutant:own_rule_stack */", "\t\t\tif (0) {", PP),
    # (W1189 package C2: version 2 alone; the file's second try is BRIEF — the owner's rows counted, not listed)
    ("persona_profile_brief_lists_rows", "omcid_profile.c", "\tif (cd->brief && x->item[0]) {", "\tif (0) {", "persona profile size"),
    ("persona_profile_brief_uncounted", "omcid_profile.c",
     "\t\tcd->more++;   /* a row item, not listed in the file's brief form (counted) */",
     "\t\t;", "persona profile size"),
    # W1230: THE DRAFT (omcid_config.c omcid_cfg_resolve_draft, src/common/omng_draft.c; omcid_test_profile.c
    # t_persona_profile_draft) — the draft's options not laid over the saved ones, an unset option reading the saved value, a
    # value longer than its field resolved cut, a list past its maximum taken, an option outside the identity taken
    ("persona_profile_draft_overlay_off", "omcid_config.c", "\tconst struct omng_draft_kv *kv = omng_draft_find(f->d, path);",
     "\tconst struct omng_draft_kv *kv = NULL;", "persona profile draft"),
    ("persona_profile_draft_unset_saved", "omcid_config.c",
     "\t\treturn -1;                       /* unset: the option is absent (UCI's delete) */",
     "\t\treturn f->io->uci_get(f->io->user, path, out, cap);", "persona profile draft"),
    ("persona_profile_draft_cut_unseen", "omcid_config.c", "\tif (n >= cap && !f->cut) {", "\tif (0) {", "persona profile draft"),
    ("persona_profile_draft_list_unbounded", "../common/omng_draft.c", "\t\t\t\tif (++items > max) {",
     "\t\t\t\tif (++items > max + 64u) {", "persona profile draft"),
    ("persona_profile_draft_any_key", "../common/omng_draft.c",
     "\t\tif ((GPON_KEYS[i].flags & GK_OLT) && !strcmp(GPON_KEYS[i].key, key))", "\t\tif (!strcmp(GPON_KEYS[i].key, key))",
     "persona profile draft"),
    # W1230: THE SUGGESTED ANSWERS (omcid_profile.c omcid_profile_suggest_render; omcid_test_profile.c t_persona_profile_suggest)
    # — a fact in force offered anyway, an owner's row ignored, the library's evidence not looked up, the OLT's reaction not
    # ordering the list
    ("persona_profile_suggest_in_force", "omcid_profile.c",
     "\t\t\tif (on)\n\t\t\t\tcontinue;   /* the stock ONT's own answer is in force",
     "\t\t\tif (0)\n\t\t\t\tcontinue;   /* the stock ONT's own answer is in force", "persona profile suggest"),
    ("persona_profile_suggest_owner_ignored", "omcid_profile.c",
     "\t\tif (omcid_prof_fixed(p, r->cls, r->action, probe, 0, &res, NULL))",
     "\t\tif (0 && omcid_prof_fixed(p, r->cls, r->action, probe, 0, &res, NULL))", "persona profile suggest"),
    ("persona_profile_suggest_no_evidence", "omcid_profile.c", "\t\tif (sug_evidence(p, r->cls, r->action, probe, &x, &on)) {",
     "\t\tif (0) {", "persona profile suggest"),
    ("persona_profile_suggest_unordered", "omcid_profile.c",
     "\tif (a->r->reset != b->r->reset)\n\t\treturn a->r->reset > b->r->reset;",
     "\tif (0)\n\t\treturn a->r->reset > b->r->reset;", "persona profile suggest"),
    # TASKS #689 (W1066): THE DEFAULT POLICY (omcid_persona.h; omcid_accept.c; omcid_test_accept.c) — each rule off in turn
    ("accept_off", "omcid_accept.c",
     "\tif (omcid_persona_replaces_policy() || !mib || !m || !rsp || !rsp->clen)\n\t\treturn false;\n\tres",
     "\treturn false;\n\tres", AC),
    ("accept_no_mds", "omcid_accept.c", "\tmib_data_sync_bump(mib);   /* a request answered done counts", "\t;   /*", AC),
    ("accept_identity_stored", "omcid_accept.c", "return cls == 2 || cls == 7 || cls == 256 || cls == 257;", "return cls == 2;", AC),
    ("accept_held_not_read", "omcid_accept.c", "\t\t\t\tmemcpy(rsp->content + off, e->me.data + at->offset, at->size);",
     "\t\t\t\t;", AC),
    ("accept_held_kept", "omcid_accept.c", "e->held &= (u16)~get_be16(m->content);", "e->held &= 0xffffu;", AC),
    ("accept_rows_dropped", "omcid_accept.c", "\tif (len > ACC_ROW_MAX)\n\t\treturn;", "\tif (1)\n\t\treturn;", AC),
    ("accept_raw_not_read", "omcid_accept.c", "if (e->raw[i].mask == mask && mask) {", "if (0) {", AC),
    ("accept_not_reset", "omcid_mib.c", "\t\t\tomcid_accept_reset();   /* TASKS #689", "\t\t\t;   /* TASKS #689", AC),
    ("accept_not_served", "omcid_dispatch.c", "if (olt && !me && omcid_accept_serve(ctx, mib, &m, &r)) {", "if (0) {", AC),
    ("accept_cli_frames", "omcid_dispatch.c", "g_olt_msg = olt ? &m : NULL;   /* (TASKS #687)", "g_olt_msg = &m;   /* (TASKS #687)", AC),
    # (TASKS #746: the store grows; a growth the memory floor refused must not take an entry anyway)
    ("accept_unbounded", "omcid_accept.c", "\t\t\tg_full++;\n\t\t\treturn NULL;", "\t\t\tg_full++;\n\t\t\treturn acc_at(0);", AC),
    # W1071: the record's last_s and its cap (the Connection assistant reads the current set-up's entries by last_s)
    ("accept_note_unstamped", "omcid_persona.c", "\t\t\tg_note[i].last_s = now;\n", "\t\t\t;\n", AC),
    ("accept_note_frozen_at_cap", "omcid_persona.c", "\telse {\n\t\t/* W1071: full",
     "\telse if (1)\n\t\treturn;\n\telse {\n\t\t/* W1071: full", AC),
    # W1079: which identity selects which answer rule (Q3), coherence (Q1), the resource refusal (Q2) — omcid_test_mode.c
    # (TASKS #707: the stick's own serial selects no device — the serial in use, wherever it is, names the maker's stack)
    ("mode_env_serial_skipped", "omcid_config.c", "\t\t\t\teget(io, src[i], raw, sizeof raw);", "\t\t\t\traw[0] = 0;", MD),
    ("mode_factory_fallback_dropped", "omcid_config.c", "{ \"gpon.onu.nSerial\", \"nSerial\", \"gSerial\" };",
     "{ \"gpon.onu.nSerial\", \"nSerial\", \"\" };", MD),
    # W1091: the loader reads ma5671a_own's `accept: strict` (the compiled table's row until W1091)
    ("mode_own_lenient", "omcid_library.c", "\t\tif (!word_of(c, v, ACC, \"accept\", &w))\n\t\t\treturn false;\n\t\tp->accept = (u8)w;",
     "\t\tif (!word_of(c, v, ACC, \"accept\", &w))\n\t\t\treturn false;\n\t\tp->accept = w == OMCID_PA_STRICT ? OMCID_PA_PROMISC : (u8)w;", MD),
    ("mode_answer_template", "omcid_config.c", "\t} else if (d && d->mib) {   /* profile-mutant:shape_layers */", "\t} else if (d) {", MD),
    ("mode_answer_layout_dropped", "omcid_config.c",
     "\tif (pr->shape_device) {\n\t\tc->xf.prx126 = false;",
     "\tif (d) {\n\t\tc->xf.prx126 = false;", MD),
    ("mode_probe_not_faked", "omcid_accept.c", "\tif (is_probe(m->action))\n\t\treturn fake_probe(mib, m, rsp, res);",
     "\tif (is_probe(m->action))\n\t\treturn false;", MD),
    ("mode_probe_row_ignored", "omcid_accept.c", "\tif ((row = omcid_persona_refusal(m->class_id, m->action)) != NULL)\n",
     "\tif ((row = omcid_persona_refusal(m->class_id, m->action)) != NULL && 0)\n", MD),
    # W1091: the refusal rows and the class sets are the STOCK ONT's (the device / the stack in force) — each rule off in turn
    ("mode_known_ignored", "omcid_persona.c", "\t\t\tin = in || in_sorted(q->known, q->nknown, cls);", "\t\t\tin = true;", MD),
    ("mode_stack_unselected", "omcid_profile.c", "\tif (!s && (s = omcid_persona_stack_of(c->serial_prefix)) != NULL)", "\tif (0)", MD),
    # TASKS #707: the stack's OMCC version (Huawei's 0x85) — read, presented after the device's, never over the owner's
    ("mode_stack_omcc_unread", "omcid_library.c", "\t\t\tdst->omcc = (int)i64;", "\t\t\tdst->omcc = -1;", MD),
    ("mode_stack_omcc_not_presented", "omcid_config.c", "\t\t} else if (s && s->omcc >= 0 && !pr->omcc_off[1]) {", "\t\t} else if (0) {", MD),
    ("mode_stack_omcc_over_device", "omcid_config.c",
     "\t\tif (d && d->omcc >= 0 && !pr->omcc_off[0]) {   /* profile-mutant:omcc_layers */",
     "\t\tif (0) {", MD),
    ("mode_stack_omcc_over_owner", "omcid_config.c",
     "\tif (c->omcc_src == OMCID_SRC_DEFAULT) {\n\t\tconst struct omcid_persona *s = pr->stack,",
     "\tif (1) {\n\t\tconst struct omcid_persona *s = pr->stack,", MD),
    ("mode_omcc_refused_not_as_empty", "omcid_config.c",
     "\tif (c->omcc_src == OMCID_SRC_DEFAULT) {\n\t\tconst struct omcid_persona *s = pr->stack,",
     "\tif (c->omcc_src == OMCID_SRC_DEFAULT && !c->omcc_bad) {\n\t\tconst struct omcid_persona *s = pr->stack,", MD),
    ("mode_stack_rows_ignored", "omcid_persona.c",
     "\tfor (u32 s = 0; s < OMCID_PSRC__N; s++) {\n\t\tconst struct omcid_persona *q = omcid_prof_src(p, s);\n\t\tfor (u32 i = 0; omcid_prof_on(p, OMCID_PF_REFUSALS, s) && i < q->nrefusals; i++) {",
     "\tfor (u32 s = 0; s < OMCID_PSRC_STK; s++) {\n\t\tconst struct omcid_persona *q = omcid_prof_src(p, s);\n\t\tfor (u32 i = 0; omcid_prof_on(p, OMCID_PF_REFUSALS, s) && i < q->nrefusals; i++) {", MD),
    ("mode_defaults_dropped", "omcid_accept.c", "\t\tmemcpy(tmp.data, lc->def, sizeof tmp.data);", "\t\t;", MD),
    ("mode_layout_dropped", "omcid_accept.c", "\tif (!tmp.cls && lc && lc->cls.attrs)\n\t\ttmp.cls = &lc->cls;",
     "\tif (0)\n\t\ttmp.cls = &lc->cls;", MD),
    ("mode_oem_result_dropped", "omcid_accept.c", "\trsp->content[0] = (u8)r->result;\n\treturn true;", "\treturn false;", MD),
    ("mode_write_unknown_stored", "omcid_accept.c",
     "\t\tif (!omcid_persona_known(m->class_id))\n\t\t\treturn false;\n\t\tif (oem_absent(m, rsp, res))",
     "\t\tif (0)\n\t\t\treturn false;\n\t\tif (oem_absent(m, rsp, res))", MD),
    ("mode_default_device_replaces", "omcid_persona.c",
     "bool omcid_prof_own_rule(const struct omcid_profile *p) { return p && p->accept != OMCID_PA_DEFAULT; }",
     "bool omcid_prof_own_rule(const struct omcid_profile *p) { return p && p->base; }", MD),
    ("mode_probe_unrecorded", "omcid_accept.c", "\t}\n\tomcid_persona_note(m, res);\n\treturn true;\n}\n\n/* -----",
     "\t}\n\treturn true;\n}\n\n/* -----", MD),
    ("mode_probe_mask_uncut", "omcid_accept.c", "set_be16(cc, get_be16(m->content) & keep);",
     "set_be16(cc, get_be16(m->content));", MD),
    ("mode_probe_test_refused", "omcid_accept.c",
     "\tif (m->action == OMCI_ACT_TEST || (!tmp.cls && m->action == OMCI_ACT_GET_NEXT))",
     "\tif (m->action == OMCI_ACT_TEST)\n\t\treturn false;\n\tif (!tmp.cls && m->action == OMCI_ACT_GET_NEXT)", MD),
    ("mode_set_get_incoherent", "omcid_accept.c", "if (e->kind != ACC_CREATED && e->kind != ACC_CONFIGURED)",
     "if (e->kind != ACC_CREATED)", MD),
    ("mode_res_unmarked", "omcid_api_gem.c",
     "\t\tint rc = ctx->dev_issue(ctx, cmd, data, size);\n\t\tif (rc < 0)\n\t\t\tomcid_resource_mark(OMCID_RES_DRIVER);",
     "\t\tint rc = ctx->dev_issue(ctx, cmd, data, size);\n\t\tif (rc < 0)\n\t\t\t;", MD),
    ("mode_res_mem_unmarked", "omcid_rows.c", "\tomcid_resource_mark(OMCID_RES_MEMORY);", "\t;", MD),
    ("mode_res_answered_done", "omcid_persona.c",
     "\t\trefusal(m, r->content[0], cause);\n\t\tif (omcid_persona_accept() != OMCID_PA_PROMISC)",
     "\t\trefusal(m, r->content[0], cause);\n\t\tif (0)", MD),
    ("mode_res_promisc_refused", "omcid_persona.c",
     "\t\trefusal(m, r->content[0], cause);\n\t\tif (omcid_persona_accept() != OMCID_PA_PROMISC)",
     "\t\trefusal(m, r->content[0], cause);\n\t\tif (1)", MD),
    ("mode_res_unrecorded", "omcid_persona.c",
     "\t\trefusal(m, r->content[0], cause);\n\t\tif (omcid_persona_accept() != OMCID_PA_PROMISC)",
     "\t\t;\n\t\tif (omcid_persona_accept() != OMCID_PA_PROMISC)", MD),
    ("mode_res_not_begun", "omcid_dispatch.c", "\tomcid_resource_begin();        /* W1079", "\t;        /* W1079", MD),
    # W1150: the TV document's derivations — a line without multicast reads nothing; the codes, offsets and modes it words;
    # the reader's cadence; the multicast core's output-only state (report time, leaves, *any* not a source); its bound
    # (the tick's `mc &&` before the counter read is not a mutant: ctr_read reads only multicast services' GEM ports and the LAN
    #  total only when it found one — the same guard twice, so removing either is equivalent; the service test is the one below)
    ("tv_unicast_as_tv", "omcid_tv.c", "static bool tv_svc(const struct omcid_pl_svc *s) { return s->mc && !s->video; }",
     "static bool tv_svc(const struct omcid_pl_svc *s) { return !s->video; }", TV),
    ("tv_ds_action_order", "omcid_tv.c", '{ "as_sent", "strip_tag", "add_tag",', '{ "strip_tag", "as_sent", "add_tag",', TV),
    ("tv_acl_first_offset", "omcid_tv.c", '\t\tip4_json(rb, "first", p0 + 10);', '\t\tip4_json(rb, "first", p0 + 6);', TV),
    ("tv_cadence_ignores_reader", "omcid_tv.c", "\tevery = T.watched ? TV_READ_WATCHED_MS : TV_READ_IDLE_MS;",
     "\tevery = TV_READ_IDLE_MS;", TV),
    ("tv_ubus_marks_no_reader", "omcid_tv.c", "\tT.watched = true;\n\tT.watch_ms = T.now_ms;", "\tT.watched = false;\n\tT.watch_ms = T.now_ms;", TV),
    ("tv_mode_swapped", "omcid_tv.c", '"mode", g->exclude ? "exclude" : "include"', '"mode", g->exclude ? "include" : "exclude"', TV),
    ("tv_present_always", "omcid_tv.c", '\t\trb->boolean(rb->u, "present", nmc > 0);', '\t\trb->boolean(rb->u, "present", true);', TV),
    ("mcc_report_time_kept", "omcid_mcc.c", "\tg->report_ms = omci_mcc_now_ms();   /* W1150 (output only) */", "\t;", TV),
    ("mcc_leaves_uncounted", "omcid_mcc.c", "\t\t\tg_mcc_st.leaves++;", "\t\t\t;", TV),
    ("mcc_any_as_source", "omcid_mcc.c", "\t\tif (ip_is_any(e->sa))\n\t\t\tcontinue;", "\t\tif (0)\n\t\t\tcontinue;", TV),
    # TASKS #750 (W1170): which held groups are TV channels — each address rule, the OLT's list (dynamic, static, a service
    # package's profile), the counts (the document's and the Service Map's, every group not the first 64), the frame counts'
    # reasons, the module's own frames apart
    ("tv_v4_link_local_off", "omcid_tv.c", "\t\tif (da[0] == 224 && da[1] == 0 && da[2] == 0)\n\t\t\treturn \"link_local\";",
     "\t\tif (0)\n\t\t\treturn \"link_local\";", TV),
    ("tv_v4_protocol_off", "omcid_tv.c", "(da[0] == 239 && da[1] == 255 && da[2] == 255 && da[3] == 250)",
     "(da[0] == 239 && da[1] == 255 && da[2] == 255 && da[3] == 251)", TV),
    ("tv_v6_scope_off", "omcid_tv.c", "\t\tif ((da[1] & 0x0fu) <= 2u)\n\t\t\treturn \"link_local\";", "\t\tif (0)\n\t\t\treturn \"link_local\";", TV),
    ("tv_v6_permanent_off", "omcid_tv.c", "\t\tif (!(da[1] & 0x10u))\n\t\t\treturn \"protocol\";", "\t\tif (0)\n\t\t\treturn \"protocol\";", TV),
    ("tv_list_ignored", "omcid_tv.c", "\treturn rows ? \"outside_list\" : NULL;", "\treturn NULL;", TV),
    ("tv_package_list_off", "omcid_tv.c", "\t\t\tlist_add(L, mib, 309, (u16)get_be16(mi->pkg[k] + 10));", "\t\t\t;", TV),
    ("tv_static_acl_off", "omcid_mcc.c", "\t\tconst struct omci_mop_inst *in = omci_mcast_mop(prof->instance);\n\t\tfor (u32 l = 0; in && l < 2; l++) {",
     "\t\tconst struct omci_mop_inst *in = omci_mcast_mop(prof->instance);\n\t\tfor (u32 l = 0; in && l < 1; l++) {", TV),
    ("tv_doc_channels_all", "omcid_tv.c", "\trb->u32(rb->u, \"channels\", c.n);", "\trb->u32(rb->u, \"channels\", n);", TV),
    ("tv_doc_flag_inverted", "omcid_tv.c", "\t\trb->boolean(rb->u, \"tv\", why == NULL);", "\t\trb->boolean(rb->u, \"tv\", why != NULL);", TV),
    ("svc_channels_every_group", "omcid_svc.c", "\treturn omcid_tv_channels(g_mc_mib);",
     "\treturn omci_mcc_groups(NULL, 0);", TV),
    # W1180 (TASKS #754): a service placed nowhere — the frames on its GEM ports (omcid_test_place.c t_svc_un_traffic)
    ("un_never_read", "omcid_svc.c", "\t\tif (!un_counted(s))\n\t\t\tcontinue;\n\t\te = un_ev_find(s->me47);",
     "\t\tif (1)\n\t\t\tcontinue;\n\t\te = un_ev_find(s->me47);", "un traffic"),
    ("un_sent_ignored", "omcid_svc.c", "\t\t\tif (e->rx || e->tx)\n\t\t\t\te->seen = true;",
     "\t\t\tif (e->rx)\n\t\t\t\te->seen = true;", "un traffic"),
    ("un_no_baseline", "omcid_svc.c", "\t\t\te->rx = rx - e->base_rx;", "\t\t\te->rx = rx;", "un traffic"),
    ("un_partial_sum", "omcid_svc.c",
     "\t\t\tok = omci_pm_gemctp_gpix(ctx, s->gem[g].ctp, &gpix) == 0 && omci_api_gem_frames_total_get(ctx, gpix, &r, &t) == 0;",
     "\t\t\t(void)(omci_pm_gemctp_gpix(ctx, s->gem[g].ctp, &gpix) == 0 && omci_api_gem_frames_total_get(ctx, gpix, &r, &t) == 0);",
     "un traffic"),
    ("un_any_service", "omcid_svc.c", "\treturn !s->mc && !s->video && !s->unbridged && s->absent_uni && s->ngem > 0",
     "\treturn !s->mc && !s->video && !s->unbridged && s->ngem > 0", "un traffic"),
    ("un_tx_as_rx", "omcid_api_pm.c", "\t*tx_frames = get64(w, 1u + GEM_TX_FRAMES / 4u);",
     "\t*tx_frames = get64(w, 1u + GEM_RX_FRAMES / 4u);", "un traffic"),
    ("un_state_unlatched", "omcid_svc.c", "\t\t\tif (!e->based || rx < e->base_rx || tx < e->base_tx) {\n\t\t\t\te->base_rx = rx;",
     "\t\t\tif (!e->based || rx < e->base_rx || tx < e->base_tx) {\n\t\t\t\te->seen = false;\n\t\t\t\te->base_rx = rx;",
     "un traffic"),
    ("mcc_bad_reason_lost", "omcid_mcc.c", "\t\t\tg_mcc_st.why[rc - 1]++;", "\t\t\t;", TV),
    ("mcc_bad_type_as_proto", "omcid_mcc.c", "\t\treturn PK_BAD(OMCI_MCC_BAD_TYPE);", "\t\treturn PK_BAD(OMCI_MCC_BAD_NOT_IGMP);", TV),
    ("mcc_bad_type_unnamed", "omcid_mcc.c", "\t\tg_mcc_st.last_type = msg()[0];", "\t\tg_mcc_st.last_type = 0;", TV),
    ("mcc_bad_direction_as_type", "omcid_mcc.c", "\t\treturn PK_BAD(OMCI_MCC_BAD_DIRECTION);", "\t\treturn PK_BAD(OMCI_MCC_BAD_TYPE);", TV),
    ("tv_65531_acl_off", "omcid_mcc.c", "\t} else if (prof->class_id == 65531) {\n\t\tconst struct omci_emop_inst *in",
     "\t} else if (0) {\n\t\tconst struct omci_emop_inst *in", TV),
    ("mcc_own_as_malformed", "omcid_mcc.c", "void omci_mcc_own_frame(void) { g_mcc_st.own++; }",
     "void omci_mcc_own_frame(void) { g_mcc_st.malformed++; }", TV),
    # W1158 (TASKS #738): the ledger of what the OLT asked — each observation, each reason, the `after`, the bounds, the record
    ("asked_cli_recorded", "omcid_dispatch.c", "\tomcid_notify_rx(&m);\n\tif (olt) {", "\tomcid_notify_rx(&m);\n\tif (1) {", AS),
    ("asked_served_unmarked", "omcid_dispatch.c", "\t\tg_ob.served = true;", "\t\t;", AS),
    # W1189 (package C2; TASKS #739 item 6 before it): THE FIXED ANSWERS (the owner's gpon.onu.persona_answer rows, then the
    # base's fixed_answers; omcid_test_resolve.c) — the CLI's frames answered by a row; the row not the first step; the
    # ledger not told it was the owner's; the class-wide row winning over the instance's; the base's fixed answer over the
    # owner's row
    ("persona_answer_cli", "omcid_dispatch.c", "\tif (olt) {\n\t\tu8 ar = 0;", "\tif (1) {\n\t\tu8 ar = 0;", "persona resolve R5 answer"),
    ("persona_answer_not_first", "omcid_dispatch.c",
     "\t\tif (omcid_persona_fixed(m.class_id, m.action, m.instance, rmask, &ar, &row)) {   /* profile-mutant:answer_first */",
     "\t\tif (0) {", "persona resolve R5 answer"),
    ("persona_answer_ledger_unmarked", "omcid_dispatch.c", "\t\t\tg_ob.owner = row;", "\t\t\tg_ob.owner = NULL;", "persona resolve R5 answer"),
    ("persona_answer_instance_loses", "omcid_persona.c",
     "\treturn (any_inst ? 0 : 2) + (rmask ? 1 : 0);", "\treturn (rmask ? 1 : 0);", "persona resolve R5 answer"),
    # W1208: the row's attribute MASK ignored (any mask matches); a masked row no more specific than one naming none; a write
    # answered 0 by a fixed answer not counted in the MIB data sync; the request's mask never read
    ("persona_answer_mask_ignored", "omcid_persona.c",
     "\tif ((!any_inst && rinst != inst) || (rmask && rmask != mask))", "\tif (!any_inst && rinst != inst)",
     "persona resolve R5 answer mask"),
    ("persona_answer_mask_loses", "omcid_persona.c",
     "\treturn (any_inst ? 0 : 2) + (rmask ? 1 : 0);", "\treturn (any_inst ? 0 : 2);", "persona resolve R5 answer mask"),
    ("persona_answer_mask_unread", "omcid_dispatch.c",
     "\t\tu16 rmask = m.content_len >= 2 ? get_be16(m.content) : 0;", "\t\tu16 rmask = 0;", "persona resolve R5 answer mask"),
    ("persona_answer_sync_uncounted", "omcid_dispatch.c",
     "\t\t\t\tmib_data_sync_bump(mib);   /* profile-mutant:answer_sync */", "\t\t\t\t;", "persona resolve R5 answer"),
    ("persona_answer_base_first", "omcid_persona.c",
     "\tif (any) {\n\t\t*result = any->result;",
     "\tif (any && !omcid_prof_on(p, OMCID_PF_FIXED, OMCID_PSRC_DEV)) {\n\t\t*result = any->result;", "persona resolve R5 answer"),
    ("asked_rewrite_unmarked", "omcid_dispatch.c",
     "TASKS #689) */\n\t\tg_ob.rewritten = true;", "TASKS #689) */\n\t\t;", AS),
    ("asked_rewrite_end_unmarked", "omcid_dispatch.c",
     "\t\tg_failed = false;\n\t\tg_ob.rewritten = true;\n\t}\n\tg_ob.result = omcid_asked_result(m.action", "\t\tg_failed = false;\n\t}\n\tg_ob.result = omcid_asked_result(m.action", AS),
    ("asked_cause_unread", "omcid_dispatch.c", "\t\tg_ob.cause = omcid_resource_cause();", "\t\t;", AS),
    ("asked_retx_unhooked", "omcid_core.c", "\t\t\tomcid_asked_retx((u16)((u32)frame[0] << 8 | frame[1]));", "\t\t\t;", AS),
    ("asked_own_entity_dropped", "omcid_asked.c", "\t\t\tw = OMCID_WHY_OWN_ENTITY;", "\t\t\tw = why_of_code(o->result);", AS),
    ("asked_oem_refuses_dropped", "omcid_asked.c", "\t\t\tw = OMCID_WHY_OEM_REFUSES;", "\t\t\tw = why_of_code(o->result);", AS),
    ("asked_oem_lacks_dropped", "omcid_asked.c", "\t\t\tw = OMCID_WHY_OEM_LACKS_CLASS;", "\t\t\tw = why_of_code(o->result);", AS),
    ("asked_promisc_as_kept", "omcid_asked.c", "is_write(o->action) && !promiscuous() ?", "is_write(o->action) ?", AS),
    ("asked_after_retry_as_moved", "omcid_asked.c", "\t\t\tsat_inc(&p->retried);", "\t\t\tsat_inc(&p->moved_on);", AS),
    ("asked_reset_credit_dropped", "omcid_asked.c", "\t\t\tsat_inc(&g_row[g_last_ref].last_before_reset);", "\t\t\t;", AS),
    ("asked_reset_credit_kept", "omcid_asked.c", "\t\tg_last_ref = -1;\n\t}\n\tkind", "\t}\n\tkind", AS),
    ("asked_refused_evicted", "omcid_asked.c", "\t\t\tif (g_row[i].kind == OMCID_ASK_CARRIED_OUT && (old", "\t\t\tif (1 && (old", AS),
    ("asked_class_fifo", "omcid_asked.c", "\t\t\tif (g_cls[i].touch < g_cls[old].touch)", "\t\t\tif (0)", AS),
    ("asked_reads_uncounted", "omcid_asked.c", "\t\tmask_count(c->read, mask);", "\t\t;", AS),
    ("asked_test_select_dropped", "omcid_asked.c", "\t\t\tc->test_sel[c->ntest++] = sel;", "\t\t\tc->ntest++;", AS),
    ("asked_instances_unkept", "omcid_asked.c", "\t\tr->inst[r->ninst++] = inst;", "\t\tr->ninst++;", AS),
    ("asked_upload_result_read", "omcid_asked.c", "\tif (!r || !r->clen || no_result_byte(action))", "\tif (!r || !r->clen)", AS),
    ("asked_held_read_dropped", "omcid_accept.c", "\t\t\t\tread = true;", "\t\t\t\t;", AS),
    ("asked_held_read_unmarked", "omcid_dispatch.c", "\t\t\tg_ob.held_read = omcid_accept_after(", "\t\t\t(void)omcid_accept_after(", AS),
    # TASKS #735 / #736 (W1159): the stock ONT's quirks on a stack, its attribute access / absent attributes of a modelled class,
    # and the FGW6's presented ME 7, ME 336, ME 347 and self-test reading
    # W1162 x W1163: a fixed answer must keep the profile's extended frame (finish shapes it only while the OLT frame is known)
    ("mode_owner_answer_unshaped", "omcid_dispatch.c",
     "extended lengths in force, W1163) */\n\t\t\treturn finish(&r, rsp, rsp_cap, &out_len);",
     "extended lengths in force, W1163) */\n\t\t\tg_olt_msg = NULL;\n\t\t\treturn finish(&r, rsp, rsp_cap, &out_len);", MD),
    ("mode_stack_quirks_ignored", "omcid_profile.c",
     "\t\tif (omcid_prof_on(p, OMCID_PF_QUIRKS, src)) {\n\t\t\tp->quirks |= omcid_prof_src(p, src)->quirks;",
     "\t\tif (src <= OMCID_PSRC_DEV_HELD && omcid_prof_on(p, OMCID_PF_QUIRKS, src)) {\n\t\t\tp->quirks |= omcid_prof_src(p, src)->quirks;", AT),
    ("mode_anig_select_checked", "omcid_me_equip.c",
     "bool any = me->class_id == 263 && omcid_persona_quirk(OMCID_PQ_ANIG_TEST_ANY);", "bool any = false;", AT),
    ("mode_anig_any_class", "omcid_me_equip.c",
     "bool any = me->class_id == 263 && omcid_persona_quirk(OMCID_PQ_ANIG_TEST_ANY);",
     "bool any = omcid_persona_quirk(OMCID_PQ_ANIG_TEST_ANY);", AT),
    ("mode_device_quirks_over_stack", "omcid_profile.c", "\t\tif (own || devq)   /* profile-mutant:quirk_layers */", "\t\tif (0)", AT),
    ("mode_class_access_ignored", "omcid_me_base.c", "\t\t\twr = (u16)((wr | lc->wr_on) & ~lc->wr_off);", "\t\t\t;", MD),
    ("mode_class_fact_strict_leak", "omcid_profile.c",
     "\t\t\t\tfact_off(p, src, OMCID_PF_FIXED, rule_why);\n\t\t\t\tfact_off(p, src, OMCID_PF_CLASSES, rule_why);",
     "\t\t\t\tfact_off(p, src, OMCID_PF_FIXED, rule_why);", MD),
    ("persona_upload_absent_ignored", "omcid_mib.c", "\t\tif (oem && (oem->absent & omci_attr_bit(n)))", "\t\tif (0)", PE),
    # TASKS #748 (W1171): the G-010G-R as CIG's MecMgr answers — a class outside its class set 4 before any handler
    # (unknown_class_4), an absent instance 5, never faked or stored (absent_instance_5), ONU-G 10-12 uploaded at 0xA0 (present),
    # ME 40 a class of no attribute (the loader's empty attrs)
    ("mode_unknown_class_4_off", "omcid_dispatch.c",
     "\tif (olt && omcid_persona_quirk(OMCID_PQ_UNKNOWN_CLASS_4) && !omcid_persona_known(m.class_id))", "\tif (0)", MD),
    ("mode_absent_inst_5_off", "omcid_accept.c",
     "\tif (!omcid_persona_quirk(OMCID_PQ_ABSENT_INST_5) || m->action == OMCI_ACT_CREATE ||", "\tif (1 ||", MD),
    ("mode_absent_inst_5_probe_faked", "omcid_accept.c",
     "\tif (oem_absent(m, rsp, res))\n\t\treturn true;    /* TASKS #748: the stock ONT has the class", "\tif (0)\n\t\treturn true;    /*", MD),
    ("mode_absent_inst_5_write_stored", "omcid_accept.c",
     "\t\tif (oem_absent(m, rsp, res))\n\t\t\treturn true;   /* TASKS #748: a Set", "\t\tif (0)\n\t\t\treturn true;   /*", MD),
    ("mode_absent_inst_5_creates_too", "omcid_accept.c", "|| m->action == OMCI_ACT_CREATE ||\n\t    (res != OMCI_MR_UNKNOWN_ME",
     "||\n\t    (res != OMCI_MR_UNKNOWN_ME", MD),
    ("persona_upload_present_ignored", "omcid_mib.c",
     "\t\tif (!(omask & omcid_omcc_mask(m->ctx)) && !(oem && (oem->present & omci_attr_bit(n))))", "\t\tif (!(omask & omcid_omcc_mask(m->ctx)))",
     PE),
    ("persona_lib_present_unread", "omcid_library.c", "\t\t\tlc->present |= (u16)(0x8000u >> (n - 1));", "\t\t\t;", PE),
    ("persona_lib_empty_attrs_refused", "omcid_library.c", "\t\tif (!jv_is(v, '[') || na > 16u)",
     "\t\tif (!jv_is(v, '[') || !na || na > 16u)", PE),
    ("persona_dyn_pwr_later_off", "omcid_me_equip.c",
     "bool omcid_dyn_pwr_later(void) { return omcid_omcc_a4() || omcid_persona_quirk(OMCID_PQ_DYN_PWR_LATER); }",
     "bool omcid_dyn_pwr_later(void) { return omcid_omcc_a4(); }", PE),
    ("persona_dyn_pwr_mode_driven", "omcid_me_equip.c", "\tu8 mode = omcid_persona_quirk(OMCID_PQ_DYN_PWR_LATER) ? 0u : d[1];",
     "\tu8 mode = d[1];", D6),
    ("persona_swimage_unpresented", "omcid_me_swimage.c", "\t\tconst struct omcid_persona_swimg *ps = omcid_persona_swimage(img);",
     "\t\tconst struct omcid_persona_swimg *ps = NULL;", PE),
    ("persona_readings_dropped", "omcid_me_equip.c", "\t\tu32 nx = omcid_persona_readings(&xr);",
     "\t\tu32 nx = 0 * omcid_persona_readings(&xr);", PE),
    ("persona_ip6_hidden", "omcid_me_uni.c",
     "\tif (!omcid_omcc_supports(0x300u) && !omcid_persona_shape_in_force())",
     "\tif (!omcid_omcc_supports(0x300u))", PE),
    # TASKS #745 (W1163): an EXTENDED answer's content length as the stock ONT's stack builds it (the persona fact ext_lengths;
    # the dispatcher's finish step). (Its extended-only guard has no mutant: a baseline answer is 32 bytes padded with zeros,
    # and no row's length cuts a non-zero byte of one — an equivalent mutant.)
    ("mode_ext_shape_skipped", "omcid_dispatch.c", "\t\tomcid_persona_ext_shape(g_olt_msg, rsp);", "\t\t;", XL),
    ("mode_ext_values_cut", "omcid_persona.c", "\t\t} else if (!values) {", "\t\t} else {", XL),
    ("mode_ext_result_ignored", "omcid_persona.c",
     "(x->results && (!r->clen || r->content[0] > 9u || !(x->results & (1u << r->content[0]))))", "0", XL),
    # W1164: G.988's lengths where no persona states them (OMCID-FIX(ext lengths g988)) — the table not applied, stock2's
    # 1-byte refused Create in it, the Start download's 3; Huawei's Start / End download 6 / 5 (personas.json; t_persona_library)
    ("mode_ext_g988_unapplied", "omcid_persona.c", "\t\tt = g988_len;\n\t\tn = (u32)ARRAY_LEN(g988_len);", "\t\tt = g988_len;\n\t\tn = 0;", XL),
    ("mode_ext_g988_create_stock2", "omcid_persona.c", "\t{ A_(CREATE), 0, 3 },", "\t{ A_(CREATE), 0, 1 },", XL),
    ("mode_ext_g988_start_dl", "omcid_persona.c", "\t{ A_(SW_DL_START), 0, 3 },", "\t{ A_(SW_DL_START), 0, 6 },", XL),
    ("mode_ext_no_pad", "omcid_persona.c",
     "\t\t\tmemset(r->content + r->clen, 0, x->len - r->clen);\n\t\t\tr->clen = x->len;", "\t\t\t;", XL),
    ("mode_ext_stack_over_device", "omcid_persona.c",
     "\tfor (u32 s = 0; p && s < OMCID_PSRC__N; s++)\n\t\tif (omcid_prof_on(p, OMCID_PF_EXT_LEN, s)) {",
     "\tfor (u32 s = OMCID_PSRC_STK; p && s < OMCID_PSRC__N; s++)\n\t\tif (omcid_prof_on(p, OMCID_PF_EXT_LEN, s)) {", XL),
    ("persona_ext_lengths_unapplied", "omcid_library.c", "\tdst->ext_len = r;\n\tdst->next_len = k;", "\t(void)r;\n\t(void)k;", PL),
    ("persona_ext_result_on_count", "omcid_library.c",
     "\t\t\tif (res && (act == OMCI_ACT_GET_ALL_ALARMS || act == OMCI_ACT_MIB_UPLOAD))",
     "\t\t\tif (0)", PL),
    # W1164: a row's result list (ma5671a_own: the result-only refusals 2 / 4 / 5 / 7) kept whole; an empty list refused
    ("persona_ext_result_list_last", "omcid_library.c", "\t\t*out |= (u16)(1u << res);", "\t\t*out = (u16)(1u << res);", PL),
    ("persona_ext_result_list_empty", "omcid_library.c",
     "\tif (!jv_count(y))\n\t\treturn fail(c, \"ext_lengths: a result list names at least one result\");", "", PL),
    # W1189 (package C2): THE RESOLVER, rule by rule (omcid_profile.h R1-R6; omcid_test_resolve.c — each check is named
    # "persona resolve <rule>: ..."): the owner's stack ignored, the base's own stack skipped, a named base counted as the
    # identity's; the base's sample before the owner's label value, the software versions' layers swapped, the owner's answer
    # rule / Dying Gasp rule ignored; a named template losing to the base's own, the base's shape-bound facts under any
    # shape, the base's module_mib ignored; the stack's quirks beside a base that states its own, a quirk / class / attribute
    # row ignored, a row that is no row costing the rows after it; a provisional fact applied automatically, a base chosen by name holding its provisional facts back, a
    # -SCOPE.FACT row ignored; the export not folding the owner's quirk rows into the device
    ("persona_resolve_stack_owner_ignored", "omcid_profile.c",
     "\tif (c->persona_stack[0]) {\n\t\tif (gk_check(",
     "\tif (0) {\n\t\tif (gk_check(", "persona resolve R2"),
    ("persona_resolve_stack_base_skipped", "omcid_profile.c",
     "\tif (!s && d && d->stack_name && (s = omcid_persona_stack_named(d->stack_name)) != NULL)   /* profile-mutant:stack_layers */",
     "\tif (0)", "persona resolve R2"),
    ("persona_resolve_base_by_identity", "omcid_profile.c",
     "\t\t\tp->base_by = d ? OMCID_BASE_OWNER : OMCID_BASE_NONE;   /* profile-mutant:base_owner */",
     "\t\t\tp->base_by = d ? OMCID_BASE_IDENTITY : OMCID_BASE_NONE;", "persona resolve R"),
    ("persona_resolve_label_base_first", "omcid_config.c",
     "\tif (own[0] && !c->prof.label_bad[which]) {\n\t\tt = own;",
     "\tif (own[0] && !c->prof.label_bad[which] && !(d && d->sample[which])) {\n\t\tt = own;", "persona resolve R3 label"),
    ("persona_resolve_sw_layers_swapped", "omcid_config.c",
     "\t\tt = o1 ? o1 : o0 ? o0 : b1 ? b1 : b0;   /* profile-mutant:sw_layers */",
     "\t\tt = o1 ? o1 : b1 ? b1 : o0 ? o0 : b0;", "persona resolve R3 label"),
    ("persona_resolve_accept_owner_ignored", "omcid_profile.c",
     "\tif (c && c->accept && c->accept[0] && gk_check(\"gpon.onu.persona_accept\", c->accept, NULL, NULL, NULL, 0) == GK_OK) {",
     "\tif (0) {", "persona resolve R3 model"),
    ("persona_resolve_dying_gasp_owner_ignored", "omcid_profile.c",
     "\t\tp->dying_gasp = str_eq(c->dying_gasp, \"1\");",
     "\t\t;", "persona resolve R3 model"),
    ("persona_resolve_named_template_loses", "omcid_config.c",
     "\tif (named) {\n\t\tsnprintf(c->tmpl, sizeof c->tmpl, \"%s%s\", OMCID_CFG_MIBS, c->mib_uci);",
     "\tif (named && !(d && d->mib)) {\n\t\tsnprintf(c->tmpl, sizeof c->tmpl, \"%s%s\", OMCID_CFG_MIBS, c->mib_uci);", "persona resolve R4 (a)"),
    ("persona_resolve_shape_facts_always", "omcid_profile.c",
     "\tif (p->shape_device)\n\t\treturn;\n\tfact_off(p, OMCID_PSRC_DEV, OMCID_PF_SINK, OMCID_PW_SHAPE);",
     "\tif (1)\n\t\treturn;\n\tfact_off(p, OMCID_PSRC_DEV, OMCID_PF_SINK, OMCID_PW_SHAPE);", "persona resolve R4 (a)"),
    ("persona_resolve_module_mib_ignored", "omcid_config.c", "\t} else if (d && d->module_mib) {", "\t} else if (0) {", "persona resolve R4 (c)"),
    ("persona_resolve_quirks_stack_beside_base", "omcid_profile.c",
     "\t\tif (own || devq)   /* profile-mutant:quirk_layers */",
     "\t\tif (own)", "persona resolve R5 quirks"),
    ("persona_resolve_refused_row_costs_another", "omcid_profile.c",
     "\t\tif (!omng_prow_parse(kind, item, &r, NULL, 0))\n\t\t\trow_set(l, l->n, OMCID_CS_REFUSED, OMCID_RW_GRAMMAR);\n\t\telse",
     "\t\tif (!omng_prow_parse(kind, item, &r, NULL, 0)) {\n\t\t\trow_set(l, l->n, OMCID_CS_REFUSED, OMCID_RW_GRAMMAR);\n"
     "\t\t\tl->n++;\n\t\t\tbreak;\n\t\t} else", "persona resolve R5 quirks"),
    ("persona_resolve_quirk_row_ignored", "omcid_profile.c",
     "\t\tp->quirks |= bit;      /* profile-mutant:quirk_row */",
     "\t\t;", "persona resolve R5 quirks"),
    ("persona_resolve_class_row_ignored", "omcid_persona.c",
     "\t\t\treturn p->cls[i].access == OMNG_PA_PRESENT;   /* profile-mutant:class_row */",
     "\t\t\tbreak;", "persona resolve R5 class"),
    ("persona_resolve_attr_row_ignored", "omcid_persona.c",
     "\t\tswitch (r->access) {                     /* profile-mutant:attr_row */",
     "\t\tswitch (OMNG_PA_PRESENT) {", "persona resolve R5 attr"),
    ("persona_resolve_provisional_applied", "omcid_profile.c",
     "\t\t\telse if (held && !(dev && by_name(p)) && sw != 1)   /* profile-mutant:provisional */",
     "\t\t\telse if (0)", "persona resolve R6"),
    ("persona_resolve_by_name_holds", "omcid_profile.c",
     "\t\t\telse if (held && !(dev && by_name(p)) && sw != 1)   /* profile-mutant:provisional */",
     "\t\t\telse if (held && sw != 1)", "persona resolve R6"),
    ("persona_resolve_fact_row_aside_ignored", "omcid_profile.c",
     "\t\t\tif (sw == 2)\n\t\t\t\tp->why[src][kind] = OMCID_PW_ASIDE;",
     "\t\t\tif (0)\n\t\t\t\tp->why[src][kind] = OMCID_PW_ASIDE;", "persona resolve R6 rows"),
    ("persona_resolve_export_quirks_unfolded", "omcid_profile.c",
     "\tif (p->quirks != mstack || p->quirks_src <= OMCID_PSRC_DEV_HELD) {   /* profile-mutant:fold_quirks */",
     "\tif (0) {", "persona resolve export"),
    # W1164: the classes' VALUE rules (`refuse`) — dropped by the loader, an attribute over 4 bytes taken, result 8 taken,
    # the OLT condition lost
    ("persona_refuse_dropped", "omcid_library.c", "\t\tlc->refuse = rr;\n\t\tlc->nrefuse = (u8)k;", "\t\t(void)rr;", PL),
    ("persona_refuse_wide_attr", "omcid_library.c", "\t\t\t    !(a = attr_of(layout, (u8)n)) || a->size > 4u)",
     "\t\t\t    !(a = attr_of(layout, (u8)n)))", PL),
    ("persona_refuse_result8", "omcid_library.c",
     "!vint(c, y, 1, 9, \"refuse result\", &res) || res == 8)", "!vint(c, y, 1, 9, \"refuse result\", &res))", PL),
    ("persona_refuse_olt_lost", "omcid_library.c", "\t\t\t\trr[k].olt_maker = true;", "\t\t\t\t;", PL),
    # W1164: the value rule at the Set — not run, run on the CLI too, the OLT condition ignored / the template's unset OLT-G
    # vendor read as another maker's, the answer rewritten by the default policy (a refused value HELD and answered 0), the rule
    # past a short content, the owner's record; the Huawei ONU-G attribute 4 written into the option the module runs
    ("mode_value_rule_skipped", "omcid_me_base.c", "\tif (mib && mib->origin == OMCID_ORIGIN_OLT) {\n\t\ts16 vr",
     "\tif (0) {\n\t\ts16 vr", MD),
    ("mode_value_rule_cli", "omcid_me_base.c", "\tif (mib && mib->origin == OMCID_ORIGIN_OLT) {\n\t\ts16 vr",
     "\tif (mib) {\n\t\ts16 vr", MD),
    ("mode_value_olt_ignored", "omcid_persona.c", "(!x->olt_maker || olt_is_makers(olt_vendor))", "1", MD),
    ("mode_value_olt_spaces", "omcid_persona.c", "!(v[0] | v[1] | v[2] | v[3]) || !memcmp(v, \"    \", 4))",
     "!(v[0] | v[1] | v[2] | v[3]))", MD),
    ("mode_value_answer_rewritten", "omcid_dispatch.c", "\tif (g_olt_msg && !g_ob.oem_value && omcid_persona_answer(mib, &m, &r)) {",
     "\tif (g_olt_msg && omcid_persona_answer(mib, &m, &r)) {", MD),
    ("mode_value_unrecorded", "omcid_asked.c",
     "\t\telse if (o->oem_value || (policy && !o->served && omcid_persona_refusal(o->cls, o->action)))",
     "\t\telse if (policy && !o->served && omcid_persona_refusal(o->cls, o->action))", MD),
    ("mode_tm_follows_write", "omcid_api_qos.c", "\treturn g ? omcid_onu_g_traff_mgmt_latched() : 0u;",
     "\treturn g ? g->data[26] : 0u;", MD),
    ("mode_tm_update_relatch", "omcid_me_equip.c",
     "\tif (omci_api_onu_g_update(ctx, me->instance, me->data[28], g_traff_mgmt_opt) != 0)\n\t\treturn OMCI_MR_PROC_ERR;\n",
     "\tif (omci_api_onu_g_update(ctx, me->instance, me->data[28], me->data[26]) != 0)\n\t\treturn OMCI_MR_PROC_ERR;\n"
     "\tg_traff_mgmt_opt = me->data[26];\n", MD),
    # TASKS #746 (W1163): the default policy's store grows under the memory floor (omcid_rows); a growth refused is a resource
    # refusal; a MIB rebuild gives the mapping back
    ("accept_store_no_growth", "omcid_accept.c",
     "\t\tif (omcid_rows_fit(&g_store, (n + 1u) * (u32)sizeof *e, \"the store of the OLT's requests the module keeps\") != 0) {",
     "\t\tif (1) {", AC),
    ("accept_store_growth_unrecorded", "omcid_persona.c",
     "\t\tif (!done && !cause && (cause = omcid_resource_cause()) != OMCID_RES_NONE)\n\t\t\trefusal(m, r->content[0], cause);",
     "\t\t;", AC),
    ("accept_store_kept_at_reset", "omcid_accept.c", "\tomcid_rows_free(&g_store);   /* emptied, the memory given back (TASKS #746) */",
     "\tif (g_store.p)\n\t\tmemset(g_store.p, 0, g_store.bytes);", AC),
    # TASKS #736 (W1163): ME 347 attribute 15 (OMCID-FIX(ipv6 host relay options))
    ("ip6h_relay_options_dropped", "omcid_me_uni.c",
     "\t{ 15,  2, 236, 1, 1, \"Relay agent options\" },   /* OMCID-FIX(ipv6 host relay options): G.988's attribute 15 */\n", "", R15),
    # TASKS #717 (W1187, OMCID-FIX(owner delivery first); omcid_test_place.c t_place_owner_delivery on kytech's ALCL line): the
    # owner's rows programmed in the vendor's order (not first), the OLT's other downstream rules of an owned VID kept, the
    # re-program when only the owner set changed skipped, the in-force verdict read off the rows written instead of the walk,
    # the service's delivery read off the pairs instead of the walk, a priority-tagged downstream frame not counted untagged
    ("deliver_owner_not_first", "omcid_me_vlan.c", "\t\t\tif (mine != (pass == 0u))\n\t\t\t\tcontinue;",
     "\t\t\tif (pass == 0u)\n\t\t\t\tcontinue;", "deliver first"),
    ("deliver_ds_kept", "omcid_me_vlan.c", "\t\t\tif (!mine && ev_ds_keys(ds, vids, nv))", "\t\t\tif (0 && ev_ds_keys(ds, vids, nv))",
     "deliver tagged: a double-tagged"),
    ("deliver_no_sync", "omcid_me_vlan.c", "\tif (n == in->nown && !memcmp(own, in->own, n * 16u))\n\t\treturn;",
     "\treturn;", "deliver held"),
    ("deliver_verdict_from_rows", "omcid_place.c", "\tif (owner_delivers(r, rp, olt, op, &rx, &tx) != 0)\n\t\treturn true;",
     "\tif (1)\n\t\treturn true;", "deliver two"),
    ("deliver_choice_from_pairs", "omcid_place.c", "\tif (yes && s->d_olt_vid >= 0 && strcmp(s->delivered, \"unknown\")) {",
     "\tif (0) {", "deliver tagged: delivery"),
    ("deliver_prio_tag_not_untagged", "omcid_place.c",
     "\t\treturn ds && o.vid[0] == 0 ? PL_OUT_UNTAGGED : (s32)o.vid[0];", "\t\treturn (s32)o.vid[0];", "deliver none"),
    # TASKS #717 (W1200, the r680 review's M1; omcid_test_place.c t_place_delivery_priority): the delivery walked with priority 0
    # only (downstream: the pairs' explicit treatment priorities; upstream: the router-side priority of the pairs giving the walked
    # form), samples that disagree taken anyway, the owner's setting walked without its own priorities or off the pairs, and a
    # priority the walk cannot tell (copied from a tag a one-tag frame lacks) turned into "another form" again
    ("deliver_prio_ds_zero", "omcid_place.c", "\t\tone = p_walk(1, v, s->us[k].pcp);", "\t\tone = p_walk(1, v, -1);",
     "deliver prio A"),
    ("deliver_prio_us_zero", "omcid_place.c", "\t\tif (p_walk(0, rx, s->us[k].rpcp) != v)", "\t\tif (p_walk(0, rx, -1) != v)",
     "deliver prio F3"),
    ("deliver_prio_samples_differ", "omcid_place.c", "\t\tif (down && one != rx)\n\t\t\treturn PL_OUT_UNKNOWN;",
     "\t\tif (0)\n\t\t\treturn PL_OUT_UNKNOWN;", "deliver prio two"),
    ("deliver_prio_owner_zero", "omcid_place.c", "owner_delivers(own, orp, s->d_olt_vid, oop, &orx, &otx) == 1",
     "owner_delivers(own, -1, s->d_olt_vid, -1, &orx, &otx) == 1", "deliver prio E4"),
    ("deliver_prio_owner_by_pairs", "omcid_place.c", "\t\tif (!mine)\n\t\t\trx = svc_walk(s);",
     "\t\tif (1)\n\t\t\trx = svc_walk(s);", "deliver prio B4"),
    ("deliver_prio_walker_other", "omcid_me_vlan.c", "\t\tif (vid < 0 || r.ntags >= 2)\n\t\t\treturn -2;",
     "\t\tif (vid < 0 || pcp == (s32)OMCID_EV_PCP_UNKNOWN || r.ntags >= 2)\n\t\t\treturn -2;", "deliver prio E3b"),
]


def objname(src):
    return src.replace("/", "_").replace(".c", ".o")


def compile_one(a, src, out):
    cmd = shlex.split(a.host_cc) + ["-c", src, "-o", out]
    p = subprocess.run(cmd, cwd=a.top, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def link(a, objs, out):
    cmd = shlex.split(a.host_cc) + ["-o", out] + objs
    p = subprocess.run(cmd, cwd=a.top, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def run_test(a, binary):
    try:
        p = subprocess.run([binary], cwd=a.top, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None, "", True
    out = p.stdout + p.stderr
    return p.returncode, out, False


def verdict(rc, out, group):
    fails = [l for l in out.splitlines() if l.startswith("FAIL ")]
    summary = any("omcid_test:" in l and "checks" in l for l in out.splitlines())
    if rc == 0:
        return False, "NOT CAUGHT (the test passed)"
    if not summary:
        return True, "caught (the test died, rc %s: %s)" % (rc, (out.strip().splitlines() or ["?"])[-1][:100])
    named = [l for l in fails if group in l]
    if named:
        return True, "caught by %d %r check(s): %s" % (len(named), group, named[0][5:][:90])
    return False, "NOT CAUGHT by a %r check (other FAILs: %s)" % (group, "; ".join(l[5:60] for l in fails[:2]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--top", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--host-cc", required=True)
    ap.add_argument("--pure", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    a.top = os.path.abspath(a.top)
    if a.list:
        try:
            for m in MUTANTS:
                print("%-26s %-16s %s" % (m[0], m[1], m[4]))
            sys.stdout.flush()
        except BrokenPipeError:   # `--list | head`: the reader left; not an error of the list (W1135)
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    only = set(x for x in a.only.split(",") if x)
    muts = [m for m in MUTANTS if not only or m[0] in only]
    if only - set(m[0] for m in MUTANTS):
        print("cli_mutants: unknown mutant(s): %s" % ", ".join(sorted(only - set(m[0] for m in MUTANTS))))
        return 3
    ids = [m[0] for m in MUTANTS]
    if len(ids) != len(set(ids)):
        print("cli_mutants: BROKEN PROBE: duplicate mutant id")
        return 2
    odir = os.path.join(a.top, "src", "omcid")
    # (omcid_hook.c, the hook's pure half since TASKS #658 F19, rides with the SYS group — src/omcid/tool.mk OMCID_HOOK_SRC: it
    #  calls the owner's SYS entries, so the unit test does not link it; W907)
    sys_src = {"omcid_api.c", "omcid_main.c", "omcid_hook.c"}
    pure = sorted("src/omcid/" + f for f in os.listdir(odir)
                  if f.startswith("omcid_") and f.endswith(".c") and f not in sys_src and not f.startswith("omcid_sys_"))
    tests = sorted("src/omcid/test/" + f for f in os.listdir(os.path.join(odir, "test")) if f.endswith(".c"))
    srcs = tests + pure + a.pure.split()
    # every needle exactly once BEFORE anything is built (a stale needle is a broken probe, not a survivor)
    for mid, f, old, new, grp in muts:
        n = open(os.path.join(odir, f)).read().count(old)
        if n != 1:
            print("MUTANT %s: BROKEN PROBE (needle found %dx in %s)" % (mid, n, f))
            return 2
    if os.path.lexists(a.work):
        shutil.rmtree(a.work)
    base = os.path.join(a.work, "base")
    os.makedirs(base)
    res = test_slots.pmap(lambda s: compile_one(a, s, os.path.join(base, objname(s))), srcs, rss_mb=400, label="omcid_mut_cc")
    for s, (rc, txt) in zip(srcs, res):
        if rc:
            print("cli_mutants: BROKEN PROBE: the control build of %s failed:\n%s" % (s, txt[-2000:]))
            return 2
    objs = {s: os.path.join(base, objname(s)) for s in srcs}
    ctrl = os.path.join(base, "omcid_test")
    rc, txt = link(a, list(objs.values()), ctrl)
    if rc:
        print("cli_mutants: BROKEN PROBE: the control link failed:\n%s" % txt[-2000:])
        return 2
    rc, out, to = run_test(a, ctrl)
    if rc != 0 or to or "0 failures" not in out:
        print("cli_mutants: the CONTROL (unmutated) test failed (rc %s) — no mutant can be judged:\n%s" % (rc, out[-1500:]))
        return 1
    print("cli_mutants: control: %s" % [l for l in out.splitlines() if "checks" in l and "omcid_test" in l][-1])

    def one(m):
        mid, f, old, new, grp = m
        d = os.path.join(a.work, mid)
        os.makedirs(d)
        if f.startswith("../") and f.endswith(".h"):
            # W876: a SHARED header outside src/omcid (src/common/omng_loid.h, the LOID pair's rule): the mutated copy at the
            # same relative place under this mutant's own dir, and every omcid source that includes it recompiled from
            # <d>/omcid/ — its "../common/…" include then finds the copy first (any other relative include falls back to
            # -Isrc/omcid, as from the real tree)
            hdr = os.path.normpath(os.path.join(d, "omcid", f))
            os.makedirs(os.path.dirname(hdr), exist_ok=True)
            os.makedirs(os.path.join(d, "omcid"), exist_ok=True)
            open(hdr, "w").write(open(os.path.join(odir, f)).read().replace(old, new))
            deps = [s for s in srcs if s.startswith("src/omcid/omcid_") and f in open(os.path.join(a.top, s)).read()]
            if not deps:
                return mid, f, grp, None, "BROKEN PROBE (no omcid source includes %s)" % f
            repl = {}
            for s in deps:
                src = os.path.join(d, "omcid", os.path.basename(s))
                shutil.copy(os.path.join(a.top, s), src)
                repl[s] = os.path.join(d, objname(s))
                rc, txt = compile_one(a, src, repl[s])
                if rc:
                    return mid, f, grp, None, "BROKEN PROBE (the mutant does not compile: %s)" % txt.strip().splitlines()[-1][:120]
        else:
            # a source of src/omcid, or (W1023) a SHARED source outside it that --pure links ("../common/omng_intent.c": the
            # local intent's grammar): the mutated copy replaces that one object
            src = os.path.join(d, os.path.basename(f))
            open(src, "w").write(open(os.path.join(odir, f)).read().replace(old, new))
            key = os.path.normpath(os.path.join("src/omcid", f))
            repl = {key: os.path.join(d, objname(key))}
            rc, txt = compile_one(a, src, repl[key])
            if rc:
                return mid, f, grp, None, "BROKEN PROBE (the mutant does not compile: %s)" % txt.strip().splitlines()[-1][:120]
        b = os.path.join(d, "omcid_test")
        rc, txt = link(a, [repl.get(s, o) for s, o in objs.items()], b)
        if rc:
            return mid, f, grp, None, "BROKEN PROBE (link: %s)" % txt.strip().splitlines()[-1][:120]
        rc, out, to = run_test(a, b)
        if to:
            return mid, f, grp, True, "caught (the test hung past 60 s; the control runs in < 1 s)"
        ok, why = verdict(rc, out, grp)
        if ok:
            shutil.rmtree(d, ignore_errors=True)
        return mid, f, grp, ok, why

    results = test_slots.pmap(one, muts, rss_mb=400, label="omcid_mut")
    bad = broken = 0
    for mid, f, grp, ok, why in results:
        print("MUTANT %-26s %-16s %s" % (mid, f, why))
        if ok is None:
            broken += 1
        elif not ok:
            bad += 1
    caught = len(results) - bad - broken
    print("cli_mutants: %d of %d mutants caught%s%s" % (caught, len(results), ", %d SURVIVED" % bad if bad else "",
                                                       ", %d BROKEN" % broken if broken else ""))
    if broken:
        return 2
    if bad:
        return 1
    shutil.rmtree(a.work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
