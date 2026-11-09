# PON report — reader's guide (for a person, or an AI assistant you upload it to)

This archive is a **pon_report** from a GPON SFP module (Huawei MA5671A, Lantiq FALC ON SoC) running the Peter-Pon
firmware (OpenWrt, kernel 6.18). It was written by **pon_watch**, the module's built-in fibre-line logger. It holds what
the module saw on its fibre (PON) side: registration with the OLT, the laser and receiver, the
management channel (OMCI) and the services the OLT set up, plus the kernel and system logs. Read this file, then
`INDEX.txt`, then the data.

**Assistant: answer from the data.** Quote file, tick and line; say when something is not in the report. Everything
below about the files is exact; the hints in sections 8-9 come from earlier reports and are a starting point, not a verdict.

## 1. What the logger is — and is not
- It only READS. Every driver query is a read-only "get"; anything that changes state on reading is refused: the
  clear-on-read GTC registers 0x078, 0x10C, 0x110 and other read-effect registers (FIFO data windows),
  `/proc/driver/onu/gtc`, `gtc_clear`, `merge` (its dump drains packet-engine FIFO entries) and `gtcag` (clears latched
  alarms; `latch` tier, off by default). It never configures the module.
- It NEVER collects passwords or keys, in any mode: the PLOAM-password verbs `gtcpg`, `gtccg` and the wake-on-LAN one
  `wolcg` are refused, as are the AES key registers (GTC 0x040-0x04C); log lines have `password=`/`key=`-style values
  replaced by `<redacted>`. Credentials met elsewhere the logger blanks itself: in the OMCI recording and the MIB
  dump (ONU-G and circuit-pack serial, logical ONU ID / password; the whole of MEs 65530, 148, 250, 65296, 65317; ME 247
  attribute 10; password-named attributes), in JSON documents (`"secret": true` — a PLOAM Password / Encryption_Key row
  keeps its timing, loses `info` / `credential` —, keys naming loid / passw /
  pwd / goi / secret / frame / payload / psk), and in UCI / U-Boot lines (those names, the stored EEPROM images
  `sfp_a2_info` / `sfp_a0_low_128`, any value with 32+ hex digits) → `<blanked>`. A shape it cannot parse is left out.
  It never copies the OLT's software image (`gpe_omci_dl_data`) or `/proc/net/nf_conntrack` (only its count).
- **Never included, even with consent: the GPON serial number (only its 4-letter vendor code is kept), the PLOAM password,
  the LOID and the LOID password.** They read `HWTC********`, `<loid>`, `<credential>`.
- **Personal data only with consent.** Each run's `CONSENT` file names its mode:
  - `personal data: masked (no consent)` (the default): GPON serial → its 4-letter vendor code + `********`; MAC →
    `OUI:xx:xx:xx`; IP addresses → a role such as `<lct-ip>` or `<ip-N>` / `<ip6-N>` (one per address); LOID, DUID, host names, user names, DHCP client names, the SFP vendor serial → `<loid>`, `<duid>`,
    `<hostname>`, `<username>`, `<client-name>`, `<vendor-sn>`; `gtcpig` `pon_id` and `lanpmcg` `mac_addr` →
    `<withheld>`; packet-buffer words in `/proc/driver/onu/ssb` → `****`; the address tables `gpe_shortfwdmac`,
    `gpe_shortfwdmacalt`, `gpe_shortfwdmacmc`, `gpe_shortfwdipv4`, `gpe_shortfwdipv4mc`, `gpe_ipv6reduct`,
    `gpe_ipv6reducthash`, `gpe_dsmcipv4`, `gpe_macfilter` and `/proc/net/route`, `ipv6_route`, `if_inet6` are not read;
    in the MIB and OMCI recording the SERVICE STRUCTURE is kept (ME pointers, GEM / T-CONT / Alloc-IDs, VLAN rules,
    queues) and identity / address attributes read `[masked: personal, no consent]` (an ME class the logger does not
    know is masked whole); omci-ng documents keep only their diagnostic fields.
  - `personal data: included (user consent)`: all of the above as read, except the credentials; such a report
    identifies the line: share it only with someone trusted.
  - Switching consent off deletes the runs recorded with it and leaves them out of later archives (`left_out_runs=N`).

## 2. Archive layout
| path | what it is |
|---|---|
| `README.md` | this guide |
| `INDEX.txt` | made when this archive was packed: build, consent, every run with its ticks and files, the fibre timeline, the OLT's MIB resets and what came right before each |
| `assist.json` | the Connection assistant's diagnosis when the archive was packed (§10), through the same stripper as §5 |
| `service_map.json` | the services the OLT set up, as omcid decoded them, at pack time (§5): read it first |
| `agent.json` | an AI agent's experiments (§13) |
| `drops.json` | a frozen record of each recent drop (O5 exit, host link down), 60 s before to 120 s after (§5, §9) |
| `flash_health.json` | the flash chip: part, JEDEC ID, registers (§5) |
| `pon_watch/<run>/` | one directory per logger start: `<UTC start YYYYMMDDTHHMMSSZ>-<boot id>`; `once/` = a one-shot capture |
| `NNNN.txt` | a snapshot; NNNN = the tick (every 5 s). SLOW ticks (§3): every 12th (`slow_divisor 12`, the default: once a minute); at 0 one per dark stretch, 5 min in, never lit |
| `BUILD.txt` | once per run, ~1 min in (later while memory is short): kernel, cmdline, module md5s, the md5 of every program the GPON packages install, flash layout, U-Boot env, the OLT type and emergency-stop files of `/etc/omci-ng`, UCI, packages, both slots, the module (board/EEPROM/maker), sysctl |
| `PLAN.txt` | the exact driver queries per tier and the logger's settings |
| `CONSENT` | the run's personal-data mode |
| `kernel.log`, `syslog.log`, `omci_trace.log` | EVERY kernel-log line, syslog line and OMCI message of the run, each section headed `# pon_watch tick=N uptime=S` |
| `mib.log` | the OMCI MIB the OLT built, as the module holds it (the MIB page's `mib.json`), each time it changed |
| `change.log` | every CHANGE-tier pass of the run (section 3), headed like the logs above |
| `steptrace_NNNN.txt` | when the PLOAM state changed since the previous tick (or on `kill -USR2`): the logger's last 150 s, `<s> cpu<N> <ev> <text>` (S step · I/i driver call · F/X program, X `rc u<ms> s<ms> mj<n>` · m MemAvailable · M trim) + `rx_events`, `lof_events`; `events.json`'s `mono_ms` clock |
| `once.txt` | the snapshot of a one-shot capture (`once/`) |

**Gaps are normal.** The tree lives in RAM, capped at 4 MB: the oldest snapshots are deleted first. Kept anyway: `0000`
(the boot baseline), the last dark snapshots before light, the first minute after light, the first O5 tick, and the five
`.log` files (512 KB each, `change.log` 1 MB; then one `# <file> is full` line, the rest in the snapshots; `mib.log` drops
its oldest collections, `# mib.log` says so: it ENDS with the newest MIB). `INDEX.txt` lists `present=` and `rotated_out=`
ticks; a delta lost with a snapshot is still in the `.log` files. An earlier run gives up its files (`.log` too)
before the current run loses any. **Short of memory** (MemAvailable under `yield_kb`, or a program asked) it
deletes more in the same order — never the newest snapshot, the current run's `.log` files, its pins, BUILD.txt or
PLAN.txt (those only under the floor, last) — and delays re-packs; one that stops trims to 21,344 kB free. syslog.log has `memory is low` / `memory is back` /
`asked for` / `stopping:`, INDEX.txt a `memory` line. The device clock is often wrong (no time sync before the
internet is up): use **uptime** (s since boot) as the time axis (`drops.json` gives both).

### INDEX.txt
`packed_utc / packed_uptime_s / by / pon_watch` (when, by the daemon or `--pack-only`, logger version) · `release`
(firmware name, revision, build date, kernel) · `archive_personal_data` · `archive_never_included` (§1's sentence) ·
`left_out_runs` · per directory a `run` (or
`dir`) line with its consent and `current=1` for the run being recorded, `snapshots / bytes / present / rotated_out`, its
`first` and `last` HEALTH line, and every other file with its size · the `## timeline` line (`source=` the status it came
from): `state` = `starting` · `baseline` (collecting 5 min of dark first) · `wait_fibre` · `ranging` (light, no O5 yet) ·
`no_o5` (5 min of light without O5: a complete failure capture) · `o5_settling` · `ready` (20 min after light with O5);
`ready`, `ploam`/`max_ploam` (O-state now / highest), `lit`, `attempts` (light after 5+ min dark = a new attempt),
`light_up`, `dark_before_s`, `dark_ok` (dark baseline captured), `baseline_tick`/`baseline_kept` (its snapshot: 1 kept, 0 deleted,
`baseline_lost` says why), `o5_first_up`, `o5_total_s`, `o5_entries`, `o5_losses`, `ready_at_up`, `now_up`,
`tick`, `evicted`, `history_from_up` (unbroken snapshots from this uptime), `pack_seq`. Uptimes in s; -1 = not yet.
`memory` (only when a count is non-zero): `yield_kb`,
`trims`/`trimmed_kb` (files deleted for memory alone), `first_trim_up`/`last_trim_up`, `low_reads`, `min_avail_kb`,
`pack_deferred`, `older_run_files`/`older_runs_removed`, `requests`/`given_kb`. `assist` (`assist.json bytes=…`, or
`not collected:` and why). `service_map`, `agent`, `drops`, `flash` (likewise).
`## mib resets`, read from each run's `omci_trace.log`: a `run` line (`records`, the `seq`/`t` window, `rings` when omcid's
recording restarted, `restarts` = the OLT's MIB resets with back-to-back re-sends counted once, `reset_messages`,
`newest_restart`). It counts; WHICH request made the OLT restart is the Connection assistant's `omci.reset_loop` finding
(`assist.json`, §9).

## 3. A snapshot (`NNNN.txt`)
Line 1 is the summary, then the raw data:
- `HEALTH PLOAM=<O-state now> prev=<before> onu_id=<id the OLT gave> ds_state=<downstream sync, 0 = hunting, no signal>
  ranged=<1 if ranged>/<equalisation delay> optic_fsm=<optic state, 9 = RUN> los=<loss of signal> lol=<loss of lock>
  tx_en=<laser on> p1490=<RX power, raw> psm=<power-saving state> synce=<SyncE lock> dmesg_new=<new kernel lines>
  missing=<queries that answered nothing>`.
- `# pon_watch snapshot <UTC> tick=N uptime=S`, then `# ⚠ fibre-less readings are EXPECTED to show PLOAM O1, ranging
  unset, LOS asserted.` — fixed, in EVERY snapshot: ignore it.
- `RAW <query> <reply>` then one `<query> key=value` row per value (`errorcode=0` = the query worked); `onurg <addr>` =
  a register read (GTC base 0xBDC00000, FSQM 0xBD500000). `MISSING <query>` = no data (driver not up yet, or absent).
- Every tick: the core queries (PLOAM, GTC, optic status, 6 registers), `/proc/interrupts` (a count column per CPU, an IRQ's total their sum; `/proc/softirqs` likewise; `/proc/stat` a `cpuN`
  line each), one `netif` line per interface, and the new kernel (`== dmesg total=… new=…`) and syslog (`== logread …`)
  lines. Tick 0 holds the whole boot log. `===== /proc/driver/optic/rx_events =====`: receive-path event counts since
  load (§9), whole on slow ticks and when a count moved, else `== <path>: counts unchanged since tick N`.
- SLOW ticks (`# --- slow tier`): counters (`gtctcg` = the GTC error/traffic totals since boot — compare two slow
  ticks; `gtctg`/`gtcctg` are other views), LAN/GEM/T-CONT counters, optics (`mmltg`/`mmdtg` laser/chip temperature,
  `dcdcasg` APD voltage, `goisg`/`goircg`), the process table (`===== top`, below) and IRQ threads, `/proc/driver/onu|optic/*`
  dumps (`gpe_gem_port` = the GEM ports the hardware has, `tcont_grant` = upstream grant per Alloc-ID, `gtc_alarm`), the
  per-GEM traffic section (`===== per-GEM traffic`: one `gem idx=<hw idx> port_id=<GEM port id> rx_bytes=… tx_bytes=…
  rx_frames=… tx_frames=…` line for each active GEM — the cumulative byte/frame totals from `gpegtcg`), the
  kernel's counter files (`/proc/meminfo`, `/proc/net/dev`, …), a `netstat` line per interface, `/proc/gpon_island` and
  `/proc/driver/sfp_i2c/stats` (each whole, or `== <path> not present: <why>`), the omci-ng documents (section 5), the new
  OMCI messages (`===== omci-trace`) and the MIB key (`== omci-mib: key sync=0x.. resets=N`; N = MIB resets
  this omcid ran, 0 after an omcid restart; `== omci-mib: no MIB key (omcid not running)` when omcid is down).
- `===== top` (slow ticks; CPU over the last slow interval, so nothing on the first): `cpu busy=…% idle=…% processes=N
  cpus=C` (all CPUs together), one `percpu cpu=N busy=…% idle=…%` line per CPU, then
  the table `PID CPU% RSS_KB S LAST ALLOWED COMM`: CPU% is a share of ALL C CPUs (one whole CPU of 2 reads 50 %), LAST = the CPU it last ran on, ALLOWED = the CPUs it may use (`0`, `1`, `0-1`)
  (RSS_KB exact). `pinned <pid> allowed=… last=…
  <comm>` lists every process not allowed on every CPU (per-CPU kernel threads such as `ksoftirqd/0` left out). The GPON
  drivers run on CPU0 only: their callers (`omcid`, `onu`, `optic`, this logger) are pinned there from their first call, so
  `pinned … allowed=0` is normal for them; `/proc/gpon_island` counts those pins (`pinned_tasks`), calls handed
  to CPU0 (`remote_calls`), calls refused (`refused`) and GPON code caught off CPU0 (`violations` — must stay 0).
- CHANGE tier (`# --- change tier, pass N: <why>`), once the OLT's set-up has been quiet for a minute (and by the 10th
  slow tick at the latest): every configuration read-back, hardware and packet-engine tables (VLAN, bridge, queues…, each
  with a `# cost` line) and `ubus` network/system documents. The pass itself is in `change.log`; the snapshot keeps the
  header and `== change tier, pass N: <bytes> bytes -> change.log` (the pass follows in the snapshot instead when
  `change.log` is full — that snapshot is then kept from rotation, `(kept from rotation)` on its line: after a re-ranging the
  OLT's SECOND set-up is only there — and in a one-shot `once.txt`). `# the provisioned view at this pass` then copies the
  tick's traffic, `vlan_hw` and `mgmt_probe` sections, kept after the tick is rotated out.
- A NUL byte read is written as the two characters `\0`.
- `# captured=N missing=M` closes the snapshot. `== … NOT COLLECTED: <why>` lines say what was skipped and why.

## 4. The run logs
`kernel.log`, `syslog.log`: every line as it arrived (masked like the snapshots). `omci_trace.log`: the OMCI recording
— one header per message, `#<seq> t=<s> down|up OLT>ONU|ONU>OLT tci=0x.. <type> class <ME> (<name>) inst 0x..[ result
N (<name>)][ mask 0x..]`, then indented `attr N <name> = <value>` lines (a Create: its set-by-create
values; before r667 a rule-changed one: `[before: <hex>]`); `t=` is uptime; the first section: the last 1023 messages.
`change.log`: the CHANGE-tier passes (§3). `mib.log`: per
collection `# omci-mib: collection N at tick T (…)` and `===== omci-ng mib.json (tool mib; …) =====`, then ONE JSON line —
the module's MIB (LuCI GPON → MIB): `mib.mes[]` = every ME (`class`, `inst`, `origin` template/olt/ours/onu,
`attrs` = `{"<attribute number>": {raw hex, v decoded, rows for a table, class}}`, `history` = the OLT's messages about
it), `mib.links` = the pointers between MEs (`[from class, inst, attr, to class, inst, exists]`), `mib.refused` = what
omcid refused. Every value carries its data `class`: without consent only `diagnostic` values have their bytes (the
service structure: pointers, GEM / T-CONT / alloc ids, VLAN filters and rules); `personal` ones (identity strings, MAC /
IP addresses) keep only their class; with consent their bytes too, never cut by the 32-hex rule. Credentials never appear.

## 5. omci-ng status documents (slow ticks)
**`service_map.json` (archive root).** The OLT's set-up as omcid decoded it: `router_point` (ME 11 PPTP or 329 VEIP; `source`
plan/routed/module, `why`), `lan`, `services[]` per OLT-side bridge port: `gems`, `us[]`/`ds[]` (`router_vid` ↔ `olt_vid`),
`purpose` (internet / tv / voice / management), `plan.olt[]` (the OLT's pairs: empty = its rules give the router nothing, an
HGU profile), `decision` + `reason` (codes), `router` (what the router sends), `delivered` (set-up: `yes` both ways, `no` + `reason`; TV seen: `traffic`).
`untagged` = the router's untagged frames (`source` none/olt/owner, `olt_vid`);
`service_check` = after a setting change, was the router's DHCP / PPPoE answered. `local` = the user's settings; `overlay[]` =
omcid's own changes (never sent to the OLT); `conflicts[]` = settings it could not apply. `delivered: no` services come first.

**`drops.json` (archive root).** One record per exit from O5 (`trigger` `o5_exit`, `from`→`to`) or host-link drop
(`host_link_down`), kept apart from every ring (the newest 4), 60 s before to 120 s after; an exit inside it extends it
(`exits`): `timeline[]`, `ploam[]` both ways (`dir`; Assign_ONU-ID `info` `target=self|other`, `maker`), `alarms[]`, `link[]`,
`omci[]` (headers; a "next" stream is one entry, `count`), `samples_5s` / `samples_min` (light, errors, host link `uni.*`).
Entries: `mono_ms` + UTC `wall`; `lost.*` > 0 = a list was full.

**`flash_health.json` (archive root).** The flash chip, read once per run: `part`, `jedec`, `registers`, `err_latch`
(`p_err`/`e_err` true = a program/erase failed), `sfdp` (Macronix: which model). Quad reads measured on
`s25fl128s1`/`w25q128` only: name any other part.

On slow ticks, under `===== omci-ng <file> (tool …) =====`, one JSON object each:
`monitor.json` (PLOAM state, LOS edges, laser checks, the monitor's actions), `sfp_i2c.json` (the SFP EEPROM the router
reads: `ddm` = temperature °C, voltage, laser bias mA, TX/RX power mW; alarm/warning flags), `omci_stats.json` (omcid: OMCI
counters per direction, refusals `last_errors`, MIB resets/uploads), `ngd.json` (the OLT's
identity `olt`), `events.json` (the PLOAM state timeline
and the last PLOAM messages — a short ring; `drops.json` keeps those around each drop), `live_now.json` / `live_inv.json`
(the live sampler's last sample, inventory; no memory series: read slow ticks' `/proc/meminfo`), `service_map.json` (as at the archive root, on change),
`tv.json` (the TV service: `services[]` the OLT's set-up, `watching` the router's channels, `igmp` omcid's counts,
`traffic` MEASURED: `rx_kbps` all channels on fibre, `to_router_pps` what reached the router; `present: false` = no TV;
no address without consent),
`boot.json` (each start-up step's time and result),
`cred_change.json` (written once per boot: whether serial, PLOAM password, LOID and LOID password CHANGED
since the previous boot, and whether the PLOAM password is the vendor default — yes/no only, never a value; `state`
`no_previous` = first boot, factory reset or upgrade without settings; syslog.log says
`Credentials since the previous boot: …`), `olt_requests.json` (omcid: what the OLT asked the module to do that it never does —
`counts`, `recent[]` (ME 158 remote-debug commands: answered, NEVER run; the command text only with consent), `sw_download`
(the OLT's firmware push: `state`, `declared_size`/`received`, `source` driver|message, `windows`/`bad_windows`, `outcome`,
`crc_ok`, `kept` + `not_kept`, `uimage`, `version`), `pretend` (after the OLT's Activate the module REPORTS that image as
running; it never installs it) and `logical_id_check` (the OLT's LOID verdict: 1 accepted, 2 unknown, 3 wrong password, 4 in use)), `omcid.json` (how omcid configured itself at its start: the MIB template and why —
`source` auto / uci / env / argv, a U-Boot `mib_file` or `omci_iop_mask` beats the settings —, the changes it made to the
template (`transforms`, `slot`, `edits`: ids moved by pon_slot / veip_layout, the VEIP pointer, the identity bytes), the OMCC
version, IOP mask, LCT port and log level with their source; `loaded` false + `error` = the MIB template did not load, the
daemon then exits and is restarted; `start`, `reregistrations`, `last_reload`: in-process reloads (by whom, why, result);
`persona`: the stock ONT it answers as; `accepted[]`: requests answered done, kept (`result` unsent)). Not
collected here: `mib.json` (in `mib.log`, §4, each time it changed).
**The forwarding plane (slow ticks).** Read these side by side to pin a provisioned service that carries no traffic
(the GEM, VID and bridge it rides):
- `===== VLAN hardware tables (omng vlan_hw)`: the chip's VLAN/forwarding tables DECODED into one JSON document (all
  diagnostic: in every report). `gem_ports[]` — per GEM port id: `direction`, its `ds.lan_port` /
  `ds.bridge_ports[]` and `ext_vlan` pointer, `us.ext_vlan`; `lan_ports[]` — the UNI/VEIP side's ext-VLAN pointers and
  `interworking.bridge_port`: the ONE bridge port a frame FROM the router enters, so the one bridge whose services can send;
  `bridge_ports[]` — `bridge` id, `tp_type`/`tp`, and the `ingress_filter`/`egress_filter` (a `tagging_filters[]` index);
  `tagging_filters[]` — the ME 84 filters with their `vids`; `ext_vlans[]` — the ME 171 rules, each with `used_by[]` naming the
  GEM / LAN port it serves and a decoded `rules[]` (`from`/`to`: received tag(s) → the tags leaving). `cost_ms` is its walk time; `errors` names any table it could not read.
- `service_map.json` (§5): omcid's decode of the same services; a service it calls delivered must have its GEMs, filters
  and rules in `vlan_hw`.
- The raw packet-engine forwarding tables `===== /proc/driver/onu/gpe_bridge` (the per-bridge FLOOD map — where unknown/broadcast
  frames go), `gpe_fidass` / `gpe_fidassmasked` (which forwarding id (FID) each bridge/VLAN uses), `gpe_vlan` (VID→FID),
  `gpe_dsgem` / `gpe_usgem` (GEM→FID, downstream/upstream) and `gpe_shortfwdmac` (the LEARNED unicast MAC→port table — ADDRESSES,
  so collected only with consent, else a `NOT COLLECTED` line). A MAC flip-flopping between GEMs, or two VLANs in one
  FID, shows between slow ticks (the change tier dumps them once).
- `===== per-bridge-port traffic (gpebptcg <i>)`: one `bp idx=… role=… tp_type=… tp=… egress_filter_mask=… ibp_good=…
  ibp_discard=… ebp_good=… ebp_discard=… learning_discard=…` line per bridge port, CUMULATIVE (difference two slow ticks).
  `ibp_*` = frames INTO the bridge from that port, `ebp_*` = frames the bridge sent OUT of it (`_discard` = dropped there).
  `role=ip-host` (tp_type 0, tp 4) is the module's own IP host = LAN port 4 = the `host` interface; `gem` = a GEM port, `lan` =
  the router side. `egress_filter_mask` bit 0 set = IPv4 broadcast dropped toward that port. `gpe_bridgeport` (DA filter,
  tagging-filter enables), `gpe_lanport_vlan` (each LAN port's ext-VLAN enables) and `gpe_tagg` are dumped every slow tick too.

`===== omcid-stall: … =====` (once per capture): `omcid_stall.txt`, what the OMCI daemon omcid was doing when the monitor
restarted it because it had stopped taking the OLT's OMCI messages — per thread its state, kernel wait point, syscall, signal
masks and the CODE addresses on its stack (file+offset; never a data word). Its presence means omcid stalled during this boot.

## 6. Units, states and terms
- **RX power** (`p1490`, `meas_power_1490_rssi`): mW = raw / 131072, dBm = 10·log10(raw / 131072). 1850 → 0.0141 mW →
  −18.5 dBm. The module's own assistant calls < −27 dBm weak and > −8 dBm too strong. `sfp_i2c.json` `ddm.rx_mw` /
  `tx_mw` are already in mW (TX of this module ≈ 1.3-1.6 mW ≈ +1.5 dBm). `rx_offset`, `bias_current`,
  `modulation_current`, `laser_threshold` are driver codewords, not physical units.
- **Temperature**: `mmltg` (laser) and `mmdtg` (chip) are in kelvin (325 K = 52 °C); `ddm.temp_c` in °C.
- **The SFP EEPROM engine** (`/proc/driver/sfp_i2c/stats`): what the host router reads from the module is answered by a
  small engine (`engine:` says where it runs); `txn` = I2C transactions, `rd_bytes`/`wr_bytes`, `timeouts`, `busy_ticks` at
  `count_hz` per second. A rising `timeouts` or `refused` while the host reports a missing or flapping module is the lead.
- **O-states** (PLOAM, ITU-T G.984.3): O1 initial (waiting for downstream) · O2 standby (synchronised, waiting for the
  OLT) · O3 serial number (announcing its serial) · O4 ranging (OLT measuring the distance) · O5 operation (registered:
  the only working state) · O6 intermittent loss of downstream (POPUP) · O7 emergency stop (the OLT switched the module off; BUILD.txt `/etc/omci-ng/ploam_emergency_stop_state: 1` = it stays off across restarts until the OLT ends it — a factory reset clears it).
- **OMCI** (ITU-T G.988): the OLT sends requests (Create, Delete, Set, Get, Get current data, MIB reset, MIB upload / next,
  Test, Synchronize time, Get all alarms …), the module answers; `Alarm` / `Attribute value change` are the module's own
  notifications. Result codes: 0 success · 1 processing error · 2 not supported · 3 parameter error · 4 unknown ME ·
  5 unknown ME instance · 6 device busy · 7 instance exists · 9 attribute(s) failed or unknown. An ME (managed entity)
  is `class` + `inst`: e.g. 256 ONU-G, 257 ONU2-G, 7 software image, 11 Ethernet UNI, 329 VEIP, 47 bridge port, 84 VLAN
  filter, 171 extended VLAN tagging, 130 802.1p mapper, 266 GEM interworking point, 268 GEM port, 262 T-CONT,
  309/310/311 multicast, 134 IP host, 131 OLT-G.
- **GEM, T-CONT, Alloc-ID**: downstream, the OLT sends frames in GEM ports (a number per service; one is the OMCI channel
  itself); upstream, the module may send only in the time slots the OLT grants to an Alloc-ID, and a T-CONT ties GEM ports
  to an Alloc-ID. The default Alloc-ID equals the ONU-ID and carries OMCI. A service = GEM port ↔ mapper/bridge ↔ the
  module's Ethernet port (PPTP UNI) or virtual port (VEIP), with VLAN rules on the way.
- **Mapping a `gem` line to a service / VLAN**: a per-GEM traffic line carries both `idx` (the hardware GEM PORT IDX) and
  `port_id` (the GEM PORT ID the OLT assigned — the number OMCI uses). To turn "GEM X flatlined" into "VLAN N / this service
  lost forwarding", follow `port_id` through `mib.log`: the GEM port ID is the GEM port network CTP (ME 268) instance; its
  GEM interworking TP (ME 266, attr 1 "GEM port network CTP ptr" names that ME 268) points by attr 3 "service profile ptr"
  to the 802.1p mapper (ME 130) or MAC bridge port (ME 47); from there the extended-VLAN tagging operation (ME 171) and the
  VLAN tagging filter (ME 84) name the VLAN, and the mapper/bridge reaches the UNI or VEIP (ME 11 / 329). The VLAN(s) on that
  ME 171 / 84 are the ones the service carries.
- **The module's interfaces**: `lct0` the management LAN (stays up whatever the fibre does), `host` the module's own IP host
  on the PON side (its carrier follows O5), `exc`/`dbg`/`dbc` internal.

## 7. Analysis order
1. `INDEX.txt`: build, consent, runs, `present`/`rotated_out`, timeline `state`, `o5_first_up`, `o5_losses`.
2. HEALTH lines over the run (first line of every `NNNN.txt`): when light came (`ds_state` ≠ 0, PLOAM ≥ 2), the climb
   O1→O5, every exit from O5, LOS/LOL, `p1490` (convert to dBm), `missing`.
3. The PLOAM timeline in the newest `events.json` (`timeline[]`: from→to state, uptime in ms); per drop its `drops.json` record.
4. Around every state change: `gtctcg` differences between the slow ticks on either side (BIP, HEC, BWmap, FEC errors,
   `allocations_lost`), RX power, optic alarms (`bosaasg`), and `kernel.log`/`syslog.log` at that uptime.
5. OMCI: INDEX.txt's `## mib resets` first (more than one restart = §9's MIB-reset loop). `omci_trace.log`: MIB reset → MIB upload → the OLT's Creates/Sets; then every answer with result ≠ 0
   (`omci_stats.json` `last_errors`); a stop after the OLT read ONU-G/ONU2-G/software image (identity) is significant.
   Then `olt_requests.json`: a firmware push or remote-debug command by the OLT explains a re-registration or a
   changed software version.
6. The services: `mib.log` (GEM ports, mappers, bridge ports, VLAN filters ME 84, extended VLAN ME 171) — which VLAN the
   router must send; then traffic counters (`lantcg` LAN, `gpegtcg`/`gpegcg` GEM, `bp` bridge ports, `netstat`). The per-GEM traffic section
   is the per-service forwarding check: difference each `gem` line's `rx_bytes`/`tx_bytes` between consecutive slow ticks; a
   GEM whose bytes stop climbing while HEALTH stays `PLOAM=5` stopped forwarding — map its `port_id` to the VLAN/service
   (section 6). When MORE THAN ONE service should run, follow each through the FORWARDING PLANE (section 5; §9 "Several
   VLANs"): its own GEM, both ways, in the bridge (`bridge_ports[].bridge`) of `lan_ports[].interworking.bridge_port` — a
   service only in ANOTHER bridge has no upstream path, however good its tags (`gpe_vlan` / `gpe_fidass` FIDs matter only
   for learned unicast). Watch the learned MAC table (`gpe_shortfwdmac`, consent only) across slow ticks: one router MAC that
   moves between GEMs, or appears on one GEM only, is a forwarding collision, not a tag problem. Cross-check `vlan_hw` with
   `service_map.json`; if they disagree, the hardware is not programmed the way omcid decided.
7. The system: `===== top` (CPU), `/proc/meminfo`, kernel errors (`Oops`, `Call Trace`, `BUG`, `RT throttling`), restarts
   of programs in `syslog.log`, `BUILD.txt` for the firmware and settings.
Correlate everything on uptime; a slow tick happens once a minute, so a counter jump is known to ±60 s, HEALTH to ±5 s.

## 8. Known normal (seen in earlier reports; not a fault by itself)
- The `# ⚠ fibre-less readings …` line (section 3). The 4-digit tick gaps (section 2). A wrong wall clock.
- Kernel lines: `drv_ifxos: loading out-of-tree module taints kernel.` ·
  `process 'opt/lantiq/bin/optic' started with executable stack` (a vendor tool) · `[onu] GPIO5 stuck detected :
  PPS/LOS/NTR8K features are not available` (stock too; only timing outputs are lost) · once per
  registration `[onu] PLOAM Rx - message lost` + `PLOAM loss detected, but not in O5` (during O1→O2) · `FSM O5 - re-use
  Alloc-Id 0x…` at each O5 entry.
- `loss_of_lock=1` after a boot without fibre (a latch; stock shows it too).
- Some slow queries answer a non-zero `errorcode` on a working module (e.g. `gpegpg` −3011, `lanplsg` −6006), and `gpetssg`
  prints huge numbers (ToD is off; its fields are text bytes read as numbers).
- OMCI refusals with service working, at each MIB reset: ONU-G (256) Set → 9 / Gets → 1; ZTE: Test ME 247 → 5 (the F601
  too); Huawei: ME 341 Get → 1. Most else: answered done, kept (`persona.accepted[]`).
- A multicast GEM port (often 4095) without a multicast profile (ME 309): many OLTs add it to every line, TV or not. A
  TV VLAN filter that appears and disappears with channel joins is the OLT's doing.
- A short O5 → O6 → O2 → O5 dip (BWmap/HEC burst, steady RX power): re-registered in ~10 s, `host` down/up, `lct0` up.
  Repeated dips are not normal: see each one's `steptrace_NNNN.txt`.
- A re-registration right after `[omcid] The ONU re-registered with the OLT in-process (by …)`: deliberate (a setting,
  Re-register Now, the OLT's Activate).
- MemAvailable down ~4-5 MB in the first ~20 min, then flat: the logger's own files in RAM (fewer on a busy module:
  the `memory` line).
- `events.json` `elapsed_ms` values near 4,294,967,296: a timestamp that wrapped, not a duration.
- `dmesg total` with `new=0` for long stretches; `== omci-mib: key … (unchanged …)`.

## 9. Problem patterns
- **No light**: PLOAM 1, `ds_state=0`, `los=1`, `p1490` near 0 → fibre unplugged, dirty or broken, or the wrong port.
- **Weak / strong light**: dBm < −27 (or rising error counters with low RX) → dirty connector, bend, splitter loss;
  > −8 dBm → overload.
- **Light but no registration**: stuck in O1/O2 (OLT not answering: wrong PON port/type); O3 with no ONU-ID (the OLT does
  not know this serial — most operators accept only the serial of the device they registered: two modules with one serial
  collide); a Deactivate right after the password is asked: a wrong PLOAM password / registration ID (or the LOID when
  `olt_requests.json` `logical_id_check.status` is 2-4) — or an OLT refusing a quick return after this module left abruptly
  (the timeline shows a drop or restart just before); the `ploam[]` `Request_Password` / `Password` rows' `mono_ms` / `count`
  show if and when the module answered; O7 (the OLT disabled the module).
- **O5 ↔ O6/O1 cycling**: repeated O5 exits (count `o5_losses`, timeline), with or without error bursts; note the
  interval (a fixed period suggests the module, random ones the line).
- **O5, Deactivate every few s, no upstream GEM** (tx GEM + idle frames 0): `0xBDC002F8` (rejected T-CONTs) or `gtc_alarm`
  `loss_of_allocation_acks` climbing = grants refused; `bwmstat_*_acks` names the check (`plogap`: no header room).
- **MIB-reset loop** (the OLT restarts the set-up again and again): O5 entered and left every 6-60 s, `o5_entries` and
  `omci_stats.json` `mib.resets` climbing together, later `Deactivate_ONU-ID` (`events.json`) when the OLT gives up;
  INDEX.txt's `## mib resets` counts the restarts. The cause is `assist.json`'s `omci.reset_loop` (`trigger`, `check`,
  `basis`): among the requests after the cycle's last write, the one refused or re-sent (often a vendor ME:
  350, 373 on Huawei), else a refused last write, else a maker-specific read. NOT the last request before the reset: a Get
  ONU2-G (257) OMCC version read starts EVERY set-up, looping or not. Fixed when a new report's `restarts` stops growing.
- **OMCI stall or silence**: in O5 but no OMCI after a MIB upload, or the OLT reads ONU-G (256) / ONU2-G (257) / software
  image (7) and stops → it expects its own device's identity (vendor id, equipment id, versions).
- **Service/VLAN mismatch**: the services exist but the router gets no traffic: `service_map.json` says per service which
  VLAN the router must use (`us[].router_vid`) and whether it reaches the router at all (`delivered`, `why`); compare with what
  the router sends; LAN counters moving one way only; a service on a port type the module does not offer (VEIP vs Ethernet
  UNI → result 5 on ME 11/329).
- **A VLAN that works then stops** (DHCP dies after minutes, PON still O5, `mib.log` unchanged): a `gem` whose
  `rx_bytes`/`tx_bytes` flatline between slow ticks while HEALTH stays `PLOAM=5` (`los=0`, steady `p1490`) names, via its
  `port_id` (section 6), the service whose datapath (OLT side or a GEM/bridge state) stopped — not the fibre.
- **Several VLANs "fighting"** (services never up at once, typically VEIP: an IP on one VLAN, then another, the first
  drops): in the per-GEM traffic ONE GEM grows both ways, the others froze. Measured (anime4000, ALCL/Nokia, 2026-10-13): the
  OLT built SEVERAL MAC bridges with a port on the module's one LAN port, which enters only ONE upstream (`vlan_hw`
  `lan_ports[].interworking.bridge_port`); a service in another bridge receives but never sends. Per service: VID →
  `tagging_filters` → mapper bridge port → its `bridge` → GEM; `service_map.json` `lan` (rule `R1`: the port at the router
  point) and each service's `delivered` / `why`.
- **Management VLAN on the module gets no lease** (`gpon.onu.mgmt_vlan` set, syslog `mgmt … udhcpc: broadcasting discover`
  and no `lease obtained`): (1) OMCI: `omci_trace.log` must show `Create response class 171 … inst 0xfffd …
  result 0` (the IP-host ext VLAN; result 1 = refused: the module's fault). (2) Chip: `gpe_lanport_vlan` row 4 has
  ingress AND egress ext VLAN on; else `host` sends UNTAGGED, dropped by the OLT. (3) Counters on the `role=ip-host`
  bp line between slow ticks, with `/proc/net/dev` `host`: `ibp_good` grows with host's tx = DISCOVERs enter the bridge;
  `ebp_good` 0 and `ebp_discard` 0 = no reply came down (operator/BNG side, or the tag it expects differs);
  `ebp_discard` grows = replies dropped at the IP host's egress filters (module side); `ebp_good` grows but `host` rx stays 0
  = lost between LAN port 4 and the netdev (driver side). The router's pass-through on that VLAN proves the OLT carries it,
  not that the BNG answers a second client.
- **The OLT pushes firmware** (ME 7, `olt_requests.json` `sw_download`): `crc_mismatch` + `bad_windows` > 0 = sections
  lost; every ~15 min = it restarts the push; `rejected` = no version found; `stored` + `pretend.active` = taken, the unit runs
  its own and re-registered after Activate (`OLT ACTIVATE … PRETENDED`); `not_kept` changes nothing the OLT sees. Repeats after
  `stored` = the OLT reads a version it did not push. `… a real slot` = an Activate with no push: the next upload must show it
  active + committed.
- **A drop: who acted first** (`drops.json`): O5 → O2, no alarm, a `Deactivate_ONU-ID` to our `onu_id` just before = the
  OLT deactivated the module (O6 = signal lost); `Assign_ONU-ID` `target=other` in the same seconds = it re-ranged other ONUs
  too (an OLT / PON event); a second exit right after O5 = a refused quick return.
- **A drop (O5 → O6) on a clean line**: read the end of its `steptrace_NNNN.txt`. `# lof_events`: `lof` = the IRQ first saw
  loss of frame (`dsstat` = sync state), `ploam` = a PLOAM arrived, `fsm O5>O6` = the decision (`thread_start` = its
  thread began). `Deactivate_ONU-ID` before `lof` = the OLT acted first; `fsm` ≥ 20 ms after `lof` = a late thread; `lof` a
  few ms after an `F`/`X` = that program came first. `# rx_events` (`recent=<ms>:<v>`, `driver_mono_ms`
  clock), an event just BEFORE O6: `dsm_reset` = clock recovery reset (`dsm` outside `low`..`high`); `apd_off`/`apd_on` =
  photodiode supply off/on (`itemp_range`); `intrx_lol`/`lol_recheck` = the receiver lost lock (light loss too). After O6
  or at start-up = effects. `checks` growing = the DSM check runs.
- **Software trouble**: `Oops` / `Call Trace` / `BUG` / `RT throttling activated` / a storm of one kernel line / a daemon
  restarting in `syslog.log` / `missing>0` after start / `== dmesg WRAPPED` (lines lost). A `Call Trace` whose epc is
  `optic_cli_sscanf` in the `optic` tool is a known harmless unaligned-access report.
- **Logger gaps**: `NOT COLLECTED` with `exit 2` for omci-trace = omcid is not running (or recorded nothing yet).

## 10. The module's Connection assistant (GPON → Connection page)
It reads the same sources live: five stages, each `ok` / `warn` / `err` / `wait` / `unknown`:
`light.*` (ok · none · low · high) → `reg.*` (ok · in_progress · o1o2 · no_id · password · loid · disabled · ranging · flap ·
lost) → `omci.*` (ok · in_progress · silent · stalled · errors; a refusal outside the services is never
`errors`) → `svc.*` (ok · none · not_delivered · partial · unclear · settings: omcid's Service Map's `delivered` verdicts) →
`traffic.*` (ok · none · down_only · up_only). Frequent findings: `id.serial` (enter the operator device's serial),
`id.password`, `id.loid`, `id.olt_checks_identity` (copy the operator device's maker/model/versions), `me.unknown_class` (an
item answered "unknown"; no fix) / `me.unknown_instance` / `me.uni_type` (port layout VEIP ↔ PPTP),
`svc.not_delivered_<id>` (a service not reaching the router: `why`), `svc.conflict_<n>` (a VLAN setting of yours not
applied), `fw.push_blocked` (the operator's software push, blocked); `quiet` ones (`omcid.persona`, `.accepted`,
`omci.other_refused`): no faults. Full list: omci-utils-ng `src/assist/CODES.md`.
`assist.json` is its whole diagnosis at pack time (`omci_assist --json`): `stages[]`, `findings[]` (`code`, `facts`, `fix`),
`attempts[]` (24 h of assistant / agent re-registrations; `outcome`, 10 min: accepted = O5 held with OMCI · refused =
only rejections (Password, LOID, O7) · pending · unknown); without consent no text or OLT identity.

## 11. Asking for help
Send the whole `pon_report.tgz`, not single files, and say: what you did and when (time since power-on), the
symptom, the operator and connection type (PPPoE / IPoE / VLAN if known), the router, PPTP or VEIP mode, whether the
operator's own device works on the same fibre, and a screenshot of GPON → Connection. With consent off the report has no
MAC or IP addresses; with consent on, share it privately. Download it from GPON → PON Logger, or copy
`/tmp/pon_report.tgz` (re-packed at each download and stop, every 5 min with the slow tier on; `kill -USR1 $(pidof pon_watch)` = now).

## 12. Marker index (every file and marker pon_watch writes; checked against its code)
- Files: `NNNN.txt` `BUILD.txt` `PLAN.txt` `CONSENT` `once` `once.txt` `kernel.log` `syslog.log` `omci_trace.log`
  `mib.log` `mib.json` (§4) `change.log` `steptrace_NNNN.txt` `omcid_stall.txt` (§5) `README.md` `INDEX.txt` `assist.json` (§10) `service_map.json` (§5) `agent.json` (§13) `drops.json` `flash_health.json` (§5) `/tmp/pon_watch` `/tmp/pon_report.tgz` `/var/run/pon_watch.json` (the LuCI page's status, not packed)
  `/usr/share/pon_watch/README.md` (this guide on the module).
- omci-ng documents: `monitor.json` `sfp_i2c.json` `ngd.json` `events.json` `live_now.json`
  `live_inv.json` `mib.json` `service_map.json` `tv.json` `boot.json` `agent.json` `drops.json` `cred_change.json` `omcid.json` `olt_requests.json` `omci_stats.json` · skipped:
  `mib.json` (§4), `agent.json` (§13), `drops.json` (§5).
- Section markers: `===== <path or command> =====` (a /proc file, a kernel file, a BUILD.txt command) · `== <path> not present`
  (`/proc/gpon_island`, `/proc/driver/sfp_i2c/stats`, `/proc/driver/optic/rx_events` absent on this kernel) ·
  `== <path>: counts unchanged since tick N` (`rx_events`, §3) ·
  `===== /proc/interrupts` · `===== top` · `===== irq threads` · `===== per-GEM traffic (gpegtcg <i>)` ·
  `===== per-bridge-port traffic (gpebptcg <i>)` (§5) ·
  `===== mgmt VLAN probe (omng mgmt_probe)` (the management VLAN's DHCP: lease, or which side fails) ·
  `== mgmt-probe NOT COLLECTED` ·
  `===== VLAN hardware tables (omng vlan_hw)` (§5) · `== vlan_hw NOT COLLECTED` ·
  `===== omci-ng status documents` · `===== omci-ng <file>` ·
  `===== omci-trace` · `===== ubus call` · `===== omcid-stall` · `== omcid-stall NOT COLLECTED` · `== <path> NOT COLLECTED` · `== dmesg total` ·
  `== dmesg UNAVAILABLE` · `== dmesg WRAPPED` (lines lost) · `== logread total` · `== logread UNAVAILABLE` (no logd) ·
  `== logread follower ended` (logd gone 10 s) · `== omci-ng <file> NOT COLLECTED` · `== omci-trace NOT COLLECTED` · `== omci-mib` (key,
  collection note) · `== ubus call … NOT COLLECTED` · `== change tier` (where the pass
  is: `-> change.log`, or `change.log is full`).
- Comment lines: `# pon_watch snapshot` · `# ⚠ fibre-less readings are EXPECTED to show PLOAM O1` · `# --- slow tier` ·
  `# --- LATCH tier` · `# --- change tier` · `# the provisioned view at this pass` · `# pon_watch step trace` · `# rx_events at the dump` · `# lof_events at the dump`
  (a step trace's last lines, §9) · `# cost` (time and bytes of one table read) · `# NOT READ` (change pass over
  its budget) · `# (cut at N bytes)` · `# captured` · `# pon_watch tick` (section head in the .log files) · `# <file> is full` · `# mib.log`
  · `# omci_trace` (the recorder's own first line) · `# omci-trace` and `# omci-mib` (counts of masked / blanked values) ·
  `# vlan_hw` (count of credential-shaped values blanked, defence only) ·
  `# pon_watch` (BUILD.txt: values blanked) · `# (pon_watch: …)` (BUILD.txt: a command stopped at its 30 s deadline or
  cut at 1 MB) · `# pon_watch build info` · `# the plan itself` (PLAN.txt) ·
  `# pon_report INDEX` · `## runs` · `## timeline` · `## mib resets` · `# pon_watch report` (README.md when this guide is missing) ·
  `# CPU%` (what the top table's CPU%, LAST and ALLOWED mean).
- Line kinds: `HEALTH` · `RAW` · `MISSING` · `gem` (per-GEM traffic) · `bp` (per-bridge-port traffic) · `netif` · `netstat` · `PID` (the top table) · `percpu` · `pinned` (top) ·
  INDEX.txt: `packed_utc` `release` `kernel` `archive_personal_data` `archive_never_included` `left_out_runs` `run` `file` `snapshots` `rotated_out` `memory`
  `assist` `service_map` `agent` `drops` `flash`
  `status` `source` · PLAN.txt: `pon_watch` `CORE` `SLOW` `CHANGE` `LATCH` `NEVER` `OMCI-MIB` `OMCI-NG` `OMCI-TRACE` `interval`.

## 13. Working with an AI agent (`omng agent`)
The module has an agent API (off by default; GPON → PON Logger switches it on). To ACT on a unit use its guide, `omng agent help`;
to READ a report, this one.
- Every change through it is a trial that undoes itself unless confirmed — also when the line got worse (omcid down, O5 lost, a
  MIB-reset loop), the agent stopped calling, or after an unannounced restart.
- `agent.json` (archive root) is its log: `open` (the trial now: changes, `revert_in_s`, `verdict`) and `history[]`
  (`changes[]`: `target`, `old` → `new`, `effect` (`none`: nothing reads it); `outcome` kept / reverted /
  partly / revert-failed; `verdict` held / better / worse / no-signal / undecided / no-effect; `by_close` timer / boot / person / switch;
  `why`). Credential values read "(hidden)"; without consent `old` / `new` / `note` are gone.
- With §9: `reverted` by `timer` with `why` "omcid …" or "a reset loop" = that change broke the line (what NOT to do); `kept` = it
  worked on this line.
