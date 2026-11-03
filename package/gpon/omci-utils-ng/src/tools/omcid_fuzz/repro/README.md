# omcid_fuzz reproducers (TASKS #375)

Saved minimal inputs of findings. Synthetic frames only (generated, or derived from scrubbed recordings): no identity.
The verdicts and the proposed fixes: `port_scoping/omcid_build/FUZZ_SOAK_RESULTS.md`.

## Host fuzzer (`*.txt`, omcid_fuzz episode files)

`make -C omci-utils-ng test-omcid-fuzz-repro` replays every one and FAILS while its defect is open (the fix's acceptance
test); by hand: `build/host/omcid_fuzz --replay tools/omcid_fuzz/repro/<file>.txt` (`OMCID_FUZZ_TRACE=1` for a trace).

| file | finding | status |
|---|---|---|
| `mcc_mld_exthdr_len_hang.txt` | ONE exception frame (an MLD packet whose IPv6 Hop-by-Hop header has Hdr Ext Len 0x5f) makes `omci_mcc_rx` loop forever: `pkt_parse` (src/omcid/omcid_mcc.c, the IPv6 branch) computes `xl = (u8)((len + 1) << 3)`, which is 0 for a length of 31, 63, 95, 127, 159, 191, 223 or 255, so `off` never advances | FIXED on master (fadca6db, then 8b14a34b: the extension headers walked with the RFC 8200 length) |

## Differential fuzzer (`difffuzz/*.json`, omcid_difffuzz sequences)

`python3 tools/omcid_fuzz/omcid_difffuzz.py --stock2 … --cc … --ours build/mips/omcid_xdiff --work DIR --replay
tools/omcid_fuzz/repro/difffuzz/<file>.json` — rc 1 while ours and stock2 differ on it. Each file holds the sequence (most
are 2 frames: the opening MIB reset + the request) and `target` (the differing frame's class / action / both results).
`datasync_*`, `me45_create_delete_cycle` are hand-built (the last one CONFIRMS stock2 behaves like ours on an ME 45
Delete — only its Get 46 frame differs, a different finding).

Status 2026-10-15 (the #375 parity branch, DATA — every file replayed by `omcid_difffuzz.py --replay`, inside
`port_scoping/scripts/host_guard.sh`, guard log empty): all 38 replay with rc 0 — 0 UNEXPLAINED differences; four show
a difference classified `fix:` (`Create_267_*` x2 → `gem pmhd reset index`, `Test_263_0x8001_ext` → `test ext len`,
`Create_65528_0x2_stock2_dies` → `loopdet create inst`).
Added the same day as acceptance tests of the parity fixes (hand-built with the fuzzer's own frame builders):
`Create_65528_0x1_mgmt0` (the create worker validates before the instance check: stock2 3 + 0x4000),
`Create_65528_0x2_stock2_dies` (stock2 SEGFAULTS in its 65528 shutdown after the init's -12; ours answers 3 —
`fix:loopdet create inst`), `Get_ext_short` (an extended Get / Set under 2 content bytes: 1, length 1),
`Gal_set_payload` (a Set of ME 272: GPE_CFG_GET only, the OLT's payload size never applied — stock2 0x43b076),
`Create_280_bad_enum` (the generated default validate: 3 + the ENUM attributes).
