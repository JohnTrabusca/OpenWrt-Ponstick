# omcid_fuzz — fuzz, differential fuzz and soak of OUR omcid (TASKS #375)

Three instruments for the question *"what does OUR omcid do with input no tester session ever sent, and does it last?"*,
asked before the daemon's first trial on the LIVE unit. Results of record: `port_scoping/omcid_build/FUZZ_SOAK_RESULTS.md`.
Every claim below is DATA (a run, a line of code) or marked INFERENCE.

| file | what |
|---|---|
| `omcid_fuzz.c` | the HOST fuzzer of the PURE tier (codec, MIB + template loader, dispatcher, every handler group, the MCC packet path, driver events, timers) under ASan + UBSan |
| `fuzz_smoke.py` | `make test-omcid-fuzz-smoke`: the fuzzer's positive controls + a fixed-seed clean run |
| `omcid_corpus.py` | tester recordings -> episode files (`O 0 <hex>`): the fuzzers' seeds ("prefixes") |
| `omcid_difffuzz.py` | DIFFERENTIAL fuzz: the same generated sequence through stock2's omcid AND ours (qemu), classified, shrunk |
| `omcid_soak.py` | a whole recorded session N times through ours (qemu): guest RSS / fds per loop |
| `xsession.py` | one daemon session under qemu, built from the exec-diff harness's pieces (shared by the two above) |
| `fuzz.mk` | the make targets (included by the top Makefile) |

## Invocation (from `omci-utils-ng/`)

```
make omcid-fuzz-bin                     # build/host/omcid_fuzz (host gcc, HOST_TEST_FL = ASan + UBSan)
make test-omcid-fuzz-smoke              # controls + seed 375 x 12 episodes, ~3 s
make test-omcid-fuzz-long [OMCID_FUZZ_SECONDS=600 OMCID_FUZZ_SEED=1]
make test-omcid-difffuzz [OMCID_DIFFFUZZ_ARGS="--sequences 4 --frames 40"] [OFUZZ_STOCK2=<stock2 rootfs>]
make test-omcid-soak [OMCID_SOAK_ARGS="--loops 5"] [OFUZZ_STOCK2=<stock2 rootfs>]

build/host/omcid_fuzz [--seed N] [--iters N | --seconds T] [--episode-len N] [--template P[,P...]] [--prefix DIR|F,..]
                      [--out DIR] [--step-budget-ms MS] [--garble PCT] [--storm-every N] [--no-shrink] [--strict-soft]
build/host/omcid_fuzz --replay FILE [--out DIR]          # OMCID_FUZZ_TRACE=1: every request / reply / GEM-meter call
build/host/omcid_fuzz --selftest asan|hang|leak|soft     # positive controls
python3 tools/omcid_fuzz/omcid_corpus.py --tester-logs ../port_scoping/tester_logs --out DIR
python3 tools/omcid_fuzz/omcid_difffuzz.py --stock2 <rootfs> --cc <cross gcc> --ours build/mips/omcid_xdiff --work DIR \
        [--seed N] [--sequences N] [--frames N] [--prefix-dir DIR --prefix-every K] [--max-shrink N] [--shrink-trials N] \
        [--time-budget S] [--json OUT] [--replay SEQ.json]
python3 tools/omcid_fuzz/omcid_soak.py --stock2 <rootfs> --cc <cross gcc> --ours build/mips/omcid_xdiff --work DIR \
        [--loops N] [--recording R] [--also-stock2] [--every N] [--rss-slack-kb K] [--control-inflate-kb K] [--json OUT]
```
⚠ In a worktree `unpacked/` is absent (gitignored): pass `OFUZZ_STOCK2=/path/to/main/tree/unpacked/stock2/rootfs`.
The qemu tools need what the exec-diff harness needs (binfmt qemu-mips, `unshare`, `chroot`, `ip`) and
`make omcid-xdiff-bin` (build/mips/omcid_xdiff).

## The host fuzzer (`omcid_fuzz.c`)

- **Setup = the daemon's order** (`src/omcid/omcid_main.c`, read-only): run defaults, `-o 160 -i 0 -g1`, every group hook
  (equipment EEPROM / env / clock / Test defer / reboot / UNI lock, misc env read, table clock, notify, PM notify, software
  image `/proc/mtd`, UNI host, MCC io), `omcid_swimage_boot_read`, `omci_api_init_seq`, `mib_init_ex` with the template
  through `omcid_mibfile_load`, `omci_api_start`, `omci_mcc_init`.
- **The fake driver** (`ctx->dev_issue*`): the harness's stock fixtures (capability, port map, LAN port 0), a stateful GEM-port /
  GPE-table-row / meter store; in every third episode 5 % of the calls GARBLED (-1, -5, a random error, random or half-filled
  reply bytes) — only after the init (a failing init ends the daemon: not a finding).
- **One fork()ed child per episode** (process statics as at start), a WRITE-AHEAD episode log (each record written before it
  runs), a per-step itimer. Records: `O` OMCI frame -> `msg_handle` (an exact-length heap copy: ASan sees any read past it),
  `M` exception frame -> `omci_mcc_rx`, `E` driver event -> `omcid_alarm_onu_event` / `omcid_pm_interval_end_event`, `P` optic
  event, `T` clock step (alarm tick, PM tick, Test results, snapshot expiry, MCC tick), `C` storm checkpoint, `G` garbling on/off.
- **Generation**: OUR registry (classes, attribute sizes, writable bits, set-by-create masks) and the live MIB (instances,
  pointers): all message types 4..29 and the invalid ones, baseline + extended, masks inside / beyond the attribute count,
  value lengths around each size, AR/AK/DB flips, lying extended lengths, bad / missing MICs, mutations of the previous frame,
  random frames; IGMP v2/v3 / MLD v1/v2 frames (checksummed, then mutated); driver events; clock jumps up to an hour.
  `--prefix` runs a recorded OLT provisioning before 2 episodes in 3 (deep state: bridges, GEM ports, VLAN rules).
  `--iphost PCT` makes that share of the steps a Set of ME 134 / 347 (an instance the MIB holds, gen_content's values): at
  random such a Set reaches netifd about once in 40 episodes; 0, the default, draws no extra random number. The smoke's IP-host
  run (seed 675, 10 %, data_1v_8q.ini) must reach netifd on both interfaces.
- **Storms** (every `--storm-every` episodes, on a clean driver): every class with Create + Delete gets a set-by-create image it
  accepts (24 tries), two Create/Delete cycles of 40 instances, then one class fills the 512-node pool; after each cycle the
  MIB node count, the driver's GEM ports / meters and its non-zero table rows must be back.
- **Findings**: FATAL (stop, reproducer saved and ddmin-SHRUNK, `--replay`-able): a sanitizer report, a signal, a step over
  budget. SOFT (reported, first of each saved, every occurrence to `<out>/soft.log`): rsp-* (reply well-formed: parses,
  echoes TCI/class/instance, MT = action | AK=AR(req), 48 B / 10+len+4 B), lock-depth, mib-walk, create-fail-leaves-me,
  create-ok-no-me, delete-ok-me-remains, notify-* (MIC, length), net-shape (a netifd request for the OLT's IP host —
  OMCID-FIX(ip host via netifd), TASKS #675 — to another interface than omci_host / omci_host6, without "device" "@host" first,
  with an option or proto that interface does not take, an option twice, a wrong value count or a missing / over-long value; the
  UCI write it checked before #675 is gone, W1029), estop-state (the O7 latch written with a
  state other than 0 / 1; until TASKS #632 (b) env-protected — omcid has no env writer since, W960), reset-size-drift (clean episodes only), storm-me-leak / storm-drv-leak / storm-rows-leak.
- **EXIT**: 0 no finding (soft ones are printed); 1 a FATAL finding (or a soft one with `--strict-soft`); 2 BROKEN PROBE
  (bad argument, unreadable template / episode file, the daemon's init failing, nothing answered). All three are exercised by
  `make test-omcid-fuzz-smoke`.

## The differential fuzzer (`omcid_difffuzz.py`)

stock2's shipped omcid and `build/mips/omcid_xdiff` on the harness's driver model (`tools/omcid_exec_diff/omcidev_core.h`),
lock-step, sequentially (stock2 = ubusd + omcid = 2 qemu; ours = 1: `xsession.py` serves the usock protocol from a host
thread). Compared by the harness's own `xdiff` with its EXPECTED ledger: the startup stream, each reply byte for byte
(volatile attributes skipped), each frame's ioctls. Each differing frame -> `ledger:<entry>` · `fix:<OMCID-FIX name>` (the
conditions in `FIX_RULES`, one per OMCID_FIXES.md row they cover) · `cascade` (same ME already differed; MIB-wide replies after
any difference) · `stock2-died` · `UNEXPLAINED` — the last shrunk (target alone, then with the frames on its ME, then ddmin
within `--shrink-trials`; each trial = 2 sessions). EXIT 0 / 1 (UNEXPLAINED or OUR daemon died) / 2 (BROKEN PROBE: no
binfmt / chroot, a daemon never reaching its loop, nothing compared, `--ours` not the instrumented ELF).

## The soak (`omcid_soak.py`)

A recording's requests from its first MIB reset, N times into ONE process (fresh TCIs per loop), sampled at each loop end:
VmRSS / VmHWM / fds of the qemu process and the GUEST RSS (the mappings inside qemu's 4-GiB guest window — qemu's own TB
cache excluded). Verdict over loops 2..N (loop 1 = warm-up). EXIT 0 STABLE / 1 GROWTH or the daemon died / 2 BROKEN PROBE;
`--control-inflate-kb` is the verdict's positive control.

## LIMITATIONS

- **Host fuzzer**: the PURE tier only — the SYS tier (`omcid_api.c` dev_ctl / RX / TX, `omcid_main.c`'s loop, the OMCI
  hook `omcid_hook.c` / `omcid_sys_hook.c` and the other `omcid_sys_*.c`) is not fuzzed here (the differential fuzz runs it, on far fewer inputs). The host is x86-64
  little-endian: an endianness defect in a native struct the MIPS build would show is invisible. The fake driver is plausible,
  not the driver (fixtures + a simple store; a GEM_PORT_GET of an unknown id answers -1). The MCC's packet copy (`pk.d`) is a
  static buffer zeroed per frame, so a read past the received length reads zeros, invisible to ASan. Generated Creates of
  classes needing a coherent ME graph (47, 84, 130, 171, 266 ...) mostly fail validation — the recorded prefixes are what
  reaches them. The storm's driver-object checks are only as good as the store (a row written back to zeros counts as
  released). A SOFT invariant is a candidate until compared with stock2 (`storm-rows-leak` of ME 45 is stock2's own
  behaviour).
- **Differential**: the harness's limitations (stateless driver model for GEM ports / table entries, qemu-user, stock2's own
  nondeterminism in one PE-67 worker); the sequence is fixed before it runs (no reply feedback); ~15 s per session + ~0.4 s per
  frame, so a 10-minute run covers ~10 sequences of 40 frames; `FIX_RULES` / `cascade` are heuristics — a real defect on an
  ME that already differed is filed as cascade (read the first difference per ME).
- **Soak**: qemu-user, the harness's fake driver (stateless: a driver-side leak is invisible); the guest window is located from
  the daemon ELF's mapping (falls back to process VmRSS); what it measures is touched memory and fds ("a static daemon
  cannot leak heap" held for the static omcid; the dynamic one, since 2026-10-14, allocates in `omcid_me_misc.c` and
  `sysglue/ubus_glue.c`).

## Reach for it when

you changed a handler, the codec, the MIB, the MCC packet path or the template loader (`test-omcid-fuzz-smoke`, then a
`--seconds` run with `--prefix`), before a live trial of our omcid (all three), or when a tester's log shows a reply or a driver
call our daemon makes that stock2's would not (`omcid_difffuzz.py --replay` on a sequence built from it).
