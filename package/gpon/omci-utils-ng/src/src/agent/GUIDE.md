omng agent: API for an AI agent on this GPON ONT SFP module (a Lantiq FALC ON stick, Peter-Pon OpenWrt firmware; which board: help about). Text = records; each topic opens with L: (its legend; "-" = none/absent).
RULE: change the module ONLY via `omng agent try` (a trial: reverts by itself unless `omng agent confirm`). A refusal that needs the owner's consent (rc 3: a one-way door, a re-registration limit) says what to ask the owner, the sentence to tell them, then the flag: pass it only after the owner agrees.
Read topics: omng agent help TOPIC[,TOPIC...] (--all = all; --json). HTTP: omci.agent help {"args":["TOPIC"]}. Index (L: topic bytes scope):
start 2360 the first calls and the last ones (workflow)
about 5707 what the module is: two sides, five stages, who does what
inspect 2436 read-only programs (beyond get): what each shows, its arguments; run with omng agent inspect
verbs 21934 every verb: arguments, options, exit codes, reply codes, side effects
exit 1655 exit codes and the reply envelope
profile 6212 the module's identity to the OLT (the profile): base, stack, changes, row grammar, fields
targets 3296 what get reads and try writes (TARGET grammar)
safety 17048 the trial: what reverts it, verdicts, doors, attempt limit, privacy
keys 9157 every option of the module's registry: effect of a change, owner, format
keys.meaning 16835 what each option of the registry means (and its default)
docs 9008 every status document: what it holds, source, writer, cadence (fields: doc.NAME)
events 3058 omng agent events: every kind and its fields
assist 16718 the Connection assistant's codes: stages, findings, evidence, fixes, results
diagnose 8639 symptom -> what to read -> what it means (analysis order: light, registration, OMCI, services, traffic)
issue 1554 drafting a GitHub issue for the firmware's maintainers (omng agent issue)
http 3200 the same API over HTTP (no ssh): login, call, methods, the error codes you meet
monitor 5448 the read-only monitoring key (Home Assistant, Prometheus): switch, login, the one call, examples
files 1999 where things are on the module
terms 2295 GPON / G.988 terms: O-states, PLOAM messages, OMCI actions and results, optic states
me 3724 OMCI managed-entity class names (G.988) the recording decoder knows
doc.NAME (bytes): doc.cred_change(695) doc.monitor(1256) doc.sfp_i2c(3463) doc.omci_ngd(936) doc.ngd_events(3242) doc.live(3589) doc.live_slow(3483) doc.live_inv(663) doc.qos_hw(1499) doc.vlan_hw(3593) doc.slot_inspect(782) doc.uboot_inspect(867) doc.mib(3143) doc.qos_prov(2196) doc.us_grant(1445) doc.mgmt_probe(1156) doc.flash_health(2423) doc.flash_test(1090) doc.flash_map(1745) doc.service_map(12370) doc.tv(5953) doc.slot_verify(1105) doc.omcid(11265) doc.omci_stats(1837) doc.olt_requests(3451) doc.olt_asked(2326) doc.library(1276) doc.unit_env(761) doc.unit_env_vars(422) doc.unit_env_reset(774) doc.unit_env_envtest(823) doc.unit_env_calgate(395) doc.stick_id(1778) doc.boot(702) doc.assist(2663) doc.agent(2910) doc.drops(3111) doc.defs(9555)

[start] the first calls and the last ones (workflow)
L: n step cmd why
1 omng agent status | API on? open experiment? attempts today; login = the HTTP login, its idle switch-off; reach = which interfaces reach the module. Answers while OFF (rc 0, says OFF); every other verb then rc 5: ask the user to switch it on (LuCI PON Logger page, or uci set omci_agent.main.enabled=1; uci commit omci_agent; /etc/init.d/omci_agent reload). Never switch it on yourself.
2 omng agent state | one snapshot: PLOAM state, omcid + MIB, OLT maker, services, logger, memory
3 omng agent events --since 0 | this boot's timeline, oldest first; keep `cursor`, pass it back; --wait 20 = long-poll; lost[] = what its sources no longer hold
3b omng agent live | the minute history (24 h): traffic, light, PON state, errors, alarms; --from-ms T for a moment (help verbs)
4 omng agent history | earlier experiments + outcome (open one last, OPEN). Never repeat a failed attempt.
5 omng agent inspect -- omci_assist --json | the Connection assistant's diagnosis (codes: help assist); `omng agent run -- omci_assist apply ID` applies a finding's fix (prefer it to a hand-made change)
6 [diagnose] | symptom -> reads -> meaning
7 omng agent try CHANGE --dry-run | old values, effect, side effects (also), door / refusal, costs (re-registrations, can it get a verdict); nothing written
8 omng agent try CHANGE | the trial (help safety); watch: wait --until O5,provisioned --timeout 25, events --since CURSOR --wait 20, status (verdict)
9 omng agent confirm | keep what worked; omng agent revert = undo now
end omng agent report | the logger packs /tmp/pon_report.tgz now; tell the user the file (LuCI PON Logger: download; or ssh root@MODULE cat /tmp/pon_report.tgz > pon_report.tgz; scp needs -O: no SFTP server) and to send it to the firmware's maintainers
bug omng agent issue --symptom "the user's words" | drafts a GitHub issue (help issue); search the existing issues first; the USER submits it
end switch off | remind the user to switch agent access off (LuCI PON Logger, or uci set omci_agent.main.enabled=0; uci commit omci_agent; /etc/init.d/omci_agent reload); switching off reverts an open trial
never leave a trial open | confirm what works, revert the rest
never send the user elsewhere for an answer | this module replaces the operator's ONT: every answer is in the module

[about] what the module is: two sides, five stages, who does what
L: k v
what GPON ONT on an SFP stick (Lantiq FALC-ON SoC, MIPS 34Kc, 64 MB RAM, 16 MB SPI flash, 2 firmware slots image0/image1); replaces the operator's ONT; Linux (OpenWrt)
board one image runs on several FALC ON sticks (Huawei MA5671A, Nokia G-010S-P, FS GPON-ONU-34-20BI, ...); which one: inspect -- stick_id --json (board.model, else board.name; help doc.stick_id)
side.pon fibre to the operator's OLT (1490 nm down, 1310 nm up laser)
side.host the router's SFP cage = the LAN you reach the module on (address: LuCI / network.lct.ipaddr); break it and you lose the module: use --heartbeat
stage.1 light: the fibre carries signal (pon.los false, pon.rx_dbm about -8..-27)
stage.2 registration: PLOAM states O1..O7 (help terms); O5 = registered and working; the OLT checks serial (gpon.onu.nSerial), PLOAM password, LOID pair
stage.3 OMCI: the OLT reads the module's identity (ONU-G, ONU2-G, software image) and writes its MIB (managed entities)
stage.4 services: omcid compiles the OLT's MIB into the Service Map (GEM ports, T-CONTs, VLAN rules, the router point) and programs the packet engine
stage.5 traffic: frames pass between fibre and router
d.omcid OMCI daemon: answers the OLT, owns the MIB (template /etc/mibs, OLT edits), writes omcid.json, omci_stats.json, service_map.json, tv.json, olt_requests.json, olt_asked.json, the OMCI recording omci.log; ubus object omcid
d.omci_ngd status daemon: ngd.json (doc:omci_ngd), events.json (doc:ngd_events: PLOAM state / message, alarm, link, optic rings), drops.json (doc:drops: a record frozen at every exit from O5 and every host-link drop), live_now.json (doc:live, the newest 1-s sample while a LuCI page watches) and the minute history (omng agent live), sfp_i2c.json (its EEPROM module); ubus object omci_ngd
d.monitor line watchdog: LOS, laser TX check, reboot policy; monitor.json
d.config_onu applies settings (LuCI Save & Apply, uci commit triggers) and runs the bring-up (config_onu boot); boot.json
d.omci_assist the Connection assistant: diagnosis + one-call fixes (help assist)
d.pon_watch the PON logger: packs reports /tmp/pon_report.tgz; guide for a report reader /usr/share/pon_watch/README.md
d.sfp_i2c the SFP EEPROM (SFF-8472 A0h/A2h) the router reads, emulated by the SoC; identity fields from /etc/config/sfp_eeprom
store.uci /etc/config/{gpon,sfp_eeprom,network,omci_agent,pon_watch,...}: settings (help keys)
store.env U-Boot environment (fw_printenv): boot settings, the laser calibration goi_config (unique per module), credential anchors nSerial/nPassword
store.run /var/run/omci-ng/*.json: status documents, RAM, die at reboot (help docs)
reach status.reach = where ssh (22) and the web / HTTP door (80, 443) are accepted, per interface, off the LIVE firewall (source live: nft -j list ruleset, every input chain evaluated for a new TCP connection; firewall on|not-loaded) — source configuration (what fw4 loads: firewall on|disabled|unreadable) only when it cannot be read; each port open|some sources (an accept behind a condition: a source address, a family)|closed; configuration_differs = the configuration would make another port open or closed (it applies at the firewall's next reload); null: no network configuration; the PON side (host, mgmt) is never meant to reach it
services state services.list = one row per service of omcid's Service Map: purpose internet|tv|voice|management|unknown; delivered yes|no|unknown + why (the set-up's, not the frames': a TV row's traffic seen|not_seen|unknown = TV frames counted towards the router); reason = why not delivered, as a code (null: delivered); delivery = how the router receives it: choice tagged|untagged|vlan|any|none, by engine|owner, olt_vid = the operator VLAN an owner's choice keys on (null: not choosable) — values and the rest (decision, router.vid, ip_host{}, the filters): help doc.service_map. Every service the OLT sets up goes to the router (as the OLT set up the router's port, else as the operator sends it; the owner may change it); what stays on the module says why (reason needs_uni|needs_phone|needs_rf|module_ip_host, ip_host.kept); vlans = the router VID <-> OLT VID pairs it carries (a number, any, untagged; router null = not towards the router), dir both|up|down; gems = its GEM ports, each with its T-CONT's Alloc-ID (null: none). Tie a VLAN to a GEM port only through its row (a multicast row may name the same T-CONT); router_point = the module's port the router's LAN is on, source plan (the OLT's own port there) | routed (the OLT's services on a port the module lacks: carried through this one) | module (none yet), held true = kept because traffic passed, plan[] = the OLT's UNI-side ports and services; cut true = rows / pairs left out (get doc:service_map has all)
rules none: no rules engine, no rule file read (an older firmware's /etc/omci-ng/rules.d and /etc/config/omci_rules are removed at the first start after the upgrade, each in the system log); omcid answers the OLT as the profile in force (help profile), by its default policy and the MIB template
lang LuCI ships in English; another language is one package, luci-i18n-peterpon-LANG, the user installs in LuCI System > Software > Upload Package (an upgrade drops it). get uci:luci.main.lang = LuCI's language; try uci:luci.main.lang=LANG switches among installed ones; inspect -- apk info lists what is installed; run -- apk add FILE | apk del luci-i18n-peterpon-LANG (recorded, not a trial; FILE must be on the module)
cli omng = one program, every tool an applet (`omng` alone lists them); each takes --help; the read-only ones: help inspect (run them with omng agent inspect -- PROGRAM ARGS)

[inspect] read-only programs (beyond get): what each shows, its arguments; run with omng agent inspect
L: PROGRAM ARGS | shows. Run: omng agent inspect -- PROGRAM ARGS (HTTP: omci.agent inspect {"args":["--","PROGRAM","ARG",...]}): a READ (no experiment, no door). ARGS: [x] optional, <x> required, --opt=u a number, =w a word, =e:a|b one of; only these arguments are accepted
omci_assist [--json] | the Connection assistant's diagnosis: stages, findings, fixes (help assist); its fixes are applied through run (omci_assist apply ID)
omci_mib [--json] [--text] [--list] [--share] | the whole MIB decoded: each ME, its origin (template / OLT / omcid); --share masks credentials
omci_trace [--json] [--assist] [--raw] [--mask] [--no-mask] [--since=u] [--last=u] | the OMCI recording decoded (both directions)
vlan_hw [--gem-ids=w] [--gem-max=u] | what the packet engine does to VLAN tags: ext-VLAN rules, filters, bridge / LAN ports (JSON)
qos_hw [--gem-ids=w] [--gem-max=u] | queues, T-CONTs, GEM ports in the chip (JSON)
us_grant [--window=u] [--no-split] | the upstream the OLT really grants (measure during an upload; JSON)
mgmt_probe [--window=u] [--vlan=u] [--json] | does the management-VLAN IP host work; if not, the OLT or the DHCP server
goi_decode - | the laser calibration explained (JSON)
flash_health [--json] [--scan=e:none|linux|all] | flash part, bit-rot, program / erase failure flags, unique id (personal); on a Macronix part its security register and SFDP tables (doc.flash_health)
slot_inspect [--slot=e:0|1] <mtd> | what a firmware slot holds (kernel, rootfs, release)
uboot_inspect - | boot loader build, built-in vs in-use settings (JSON)
stick_id [--json] | which stick: board, flash, images
flash_map <e:show|status> [--json] | flash layout, slots
logread [-e=w] [-l=u] | the system log (syslog ring); -e PATTERN filters, -l N the last N lines
profile <e:export|list> [--json] | export = the identity in force as a profile file's text (what try profile:FILE takes; refused, naming the field, when it holds a credential or a value of this module's own identity); list = the installed profiles
apk <e:info> | the installed packages, one name a line (a language: luci-i18n-peterpon-LANG)
also omng agent get me:CLASS[.INST[.ATTR]] (one ME), get driver:onu VERB (a driver getter), trace --last 50 (the OMCI messages); a driver setter changes state: run
also omng gtop / omng otop are live screens (a tty): ssh only

[verbs] every verb: arguments, options, exit codes, reply codes, side effects
L: "v NAME KIND IMPL ARGS": KIND r=read w=write(API on; recorded) s=system-only (never call) o=the owner's (ssh only, never over HTTP); IMPL c=C program u=ucode. Indented: do=what; o=OPTION TYPE DEFAULT MEANING (TYPE f=flag, u:LO-HI=integer in that range (cfg:OPT = /etc/config/omci_agent main.OPT), s=text, s:N=text <= N chars, e:A|B=one of); rc=exit codes (help exit); c=reply `code` values; out=JSON reply members beside ok,code,error,rc ({} nested, [] list); fx=side effects. Every verb also takes --json (one JSON object on stdout) and --help.
v help r c [TOPIC[,TOPIC...]]
 do no topic: the index (preamble + one line per topic); TOPIC: that topic; unknown topic: rc 2 naming the topics
 o --all f - every topic
 rc 0 2 6
 c help usage not-installed internal
 out version enabled http path text
 fx none; answers while the API is off. The index is the text of the call without a topic (one record per topic: name bytes scope); a topic fetch carries only its topics
v status r c -
 do is the API on, the open experiment, the revert timer, the attempts
 rc 0 2 6
 c status usage internal
 out version enabled http guide_path login{user,ready,idle_off_s,off_in_s} monitor{enabled,user,ready,object} reach{source,firewall,reachable_from,interfaces[]{interface,device,zone,ssh,http,https},configuration_differs} open{id,state,revert_in_s,verdict,changes_n,across_reboot,keep_if_held} timer attempts_24h journal{bytes,entries} history[]
 fx none; answers while the API is off; history[] = the last 10 history entries (help docs: doc.agent history[]); login.off_in_s = seconds until the idle switch-off (null: not counting); the token is never in it; reach: help about (reach)
v state r c -
 do one snapshot from the status documents (no driver call); an absent / other-boot document reads null
 o --full f - also documents[]: the names under /var/run/omci-ng
 rc 0 2 5 6
 c state usage off internal
 out unit{revision,slot,uptime_s,boot} pon{ploam,previous,since_s,los,o5_losses,rx_dbm,rx_source} omcid{running,pid,document,start,omcc_version,mib{template,loaded,error,gen,mes,resets_olt,last_reset},olt{vendor,known},reregistrations} services{document,router_point,conflicts,list[]{id,role,purpose,delivered,traffic,why,reason,delivery{choice,by,olt_vid},vlans[]{router,olt,dir},gems[]{gem,alloc_id,dir}},cut,map} assistant{report} logger{running,consent,pack_age_s} memory{avail_kb} agent{enabled,open} documents[]
 fx none. pon.ploam 0-7 (O-state); pon.rx_dbm dBm 1 decimal, rx_source sfp_i2c (the EEPROM's DDM reading) | monitor (the driver's raw RSSI) — the Connection assistant's own source and rule; omcid.document / services.document current|stale|null; omcid.omcc_version = the OMCI version omcid runs, not always what the OLT reads (get profile: presented[] omcc); uptime_s/since_s/pack_age_s seconds; services.list: help about (services)
v events r c -
 do one timeline of this boot (help events), oldest first, after the cursor
 o --since s 0 a cursor this verb returned ("BOOT8.T_MS.K"), or 0 = this boot's start; another boot's cursor = from the start, boot_changed true
 o --wait u:0-25 0 seconds to wait for an event newer than the cursor (long-poll); empty list at the bound
 o --kinds e:boot|ploam|ploam_msg|alarm|link|optic|drop|mib_reset|mib_upload|refused|omcid_start|agent all comma list of kinds
 o --max u:1-1000 200 events per call; more=true (or a full reply): call again with the returned cursor
 rc 0 2 5 6
 c events usage off internal
 out boot boot_changed lost[]{kind,source,dropped,from_t_ms} events[] cursor more count
 fx none. lost[]: per asked kind, what its source no longer holds in your window (help events)
v trace r c -
 do omcid's OMCI recording (both directions): decoded, raw bytes (--raw) or counted (--summary); never masked (secret / secret_mask only mark a credential's bytes)
 o --since u:0- - records with seq above this (a next_seq this verb returned)
 o --last u:1- 50 the newest N matching records (default start unless --seq / --to-ms / --summary)
 o --from-ms s - from this moment of this boot, ms (events' t_ms axis); instead of --since / --last
 o --to-ms s - before this moment, ms
 o --seq s - record N or records A-B
 o --class s - ME classes (the header's), comma list
 o --action s - actions, comma list of numbers or names (get set create delete mib_reset mib_upload_next get_next set_table test ...): a request and its answer
 o --dir e:up|down - up = module to OLT
 o --raw f - records as header + bytes only: seq mono_ms wall dir origin len sent secret tci action class inst hex before
 o --summary f - counts instead of records (summary; rows[]{dir,class,class_name,action,action_name,result,n} most frequent first)
 o --wait u:0-25 0 seconds to wait for a matching record newer than --since
 rc 0 2 5 6 7
 c trace usage off no-recording internal
 out recording{enabled,written,held} records[]{seq,clock_s,mono_ms,wall,origin,dir,len,truncated,secret,masked,extended,changed,sent,injected_answer,tci,type,type_name,action,ar,ak,dev,class,class_name,inst,uploaded,result,result_name,mask,upload_commands,attrs,hex,before,secret_mask} summary{records,first_ms,last_ms,olt_mib_resets,olt_mib_uploads,olt_writes,answers,refused,cut,rows} next_seq more count
 fx none. no-recording (rc 7): omcid not running or gpon.onu.omci_record off. A reply stops at ~380 KB: more true = call again with --since next_seq (the newest record looked at). clock_s = monotonic s, mono_ms = ms (events' t_ms axis); origin olt | onu (omcid's own) | injected (a test's); dir down=OLT->ONU; type/result: help terms; olt_writes = Create Delete Set Set-table; refused = answers with result != 0
v live r c -
 do the minute history, 24 h: traffic (uni.*, gem.*), light (optic.rx_nw, pon.los), PON state, GTC errors, alarms (alarm.*), CPU, memory (every metric: help doc.live_slow)
 o --since u:0- - samples with seq above this (a next_seq this verb returned)
 o --last u:1-1440 60 the newest N samples
 o --from-ms s - from this moment of this boot, ms; instead of --since / --last
 o --metrics s - comma list of names or prefixes ending in . (uni.,alarm.); default all
 rc 0 2 5 6 7
 c live usage off no-sampler internal
 out source newest_seq samples seq[] t_ms[] wall[] m next_seq more
 fx none (it never starts the 1-s sampling a page starts). Sample i = seq[i] t_ms[i] wall[i] m[NAME][i], oldest first (null: not measured). more: --since next_seq. no-sampler: omci_ngd not running
v get r c TARGET...
 do one row per target (help targets); credentials read in clear
 o --read-clears f - allow a read that changes the driver's state (a clear-on-read latch, a queue pop); without it such a read is rc 3 and the row says why
 rc 0 2 3 5 6
 c get usage needs-ack refused off internal
 out values[]{target,ok,exists,value,error,needs,known,secret,key,note,age_s,writer_running,sample_age_s,rc,reader}
 fx none unless --read-clears; worst row wins: usage > needs-ack > refused
v history r c -
 do the experiment log, oldest first; the open experiment last, marked OPEN
 o --last u:1-1000 20 the newest N entries
 o --id s - only experiment / action EID (E<number>)
 rc 0 2 5 6
 c history usage off internal
 out entries[] open
 fx none. entries[] fields: help docs (doc.agent history[])
v report r c -
 do asks the logger to pack a report now and waits for it
 o --wait u:0-120 60 seconds to wait for the new pack
 rc 0 2 5 6 7
 c packed stale usage off logger-off failed internal
 out path bytes age_s fresh consent agent_entries experiments experiments_in_report
 fx the logger (pon_watch) packs /tmp/pon_report.tgz. experiments: in-report|not-in-report|none-recorded. stale = the previous pack (it did not repack within --wait). logger-off rc 7: start it (/etc/init.d/pon_watch start)
v issue r c -
 do drafts a bug report / feature request for the firmware's maintainers from what the module knows (help issue); writes nothing but the logger's pack
 o --symptom s:2000 - required: the user's own words (what goes wrong, or the feature wanted)
 o --kind e:bug|feature bug bug: + the assistant, the services, what is still wrong and the stripped report; feature: the request, the module, the experiments
 o --last u:0-50 10 earlier experiments shown beside this boot's
 o --wait u:0-120 12 seconds to wait for the logger's new pack (over HTTP keep it <= 12)
 rc 0 2 5 6
 c issue usage off internal
 out kind title labels[] body attach{path,bytes,sha256,fresh,age_s,consent} attach_note submit{url,how}
 fx the logger (pon_watch) packs /tmp/pon_report.tgz, only when it runs without personal data; runs omci_assist --json (bug)
v inspect r c -- PROGRAM ARGS...
 do runs one read-only program of help inspect with the arguments it accepts (no experiment, no door, nothing recorded); anything else is rc 2
 o --timeout u:1-25 20 seconds before the program is stopped
 rc 0 2 5 6
 c inspect usage off failed internal
 out program argv[] exit timed_out duration_ms truncated stdout stdout_json stderr_tail
 fx whatever the program reads (each is read-only: help inspect); rc 0 even when the program failed: read exit (-1 when it was stopped at --timeout: timed_out true); stdout = its whole output up to 192 KiB (truncated true beyond); stdout_json = stdout parsed (use it, not stdout) when whole and one JSON object / array, else null; stderr_tail = its last 2 KiB
v wait r c -
 do returns once every condition holds (woken by omci_ngd's / omcid's ubus events, else polling), or at --timeout
 o --until s - required, comma list (all must hold): O5 (pon.ploam 5) | provisioned (the running omcid's Service Map has an internet service: not multicast, broadcast or on a UNI the module lacks) | delivered (one reaches the router) | delivered:S (service S does: an id of doc:service_map or a purpose internet tv voice management)
 o --timeout u:0-3600 60 seconds to wait; 0 = read once; over HTTP at most 25 (wait again after a timeout)
 rc 0 2 5 6 9
 c met timeout usage off internal
 out until[]{cond,holds} timeout_s waited_ms source wakeups{events,polls} line{ploam,omcid_running,service_map,provisioned,internet_services,delivered,services,cut}
 fx none. source events = a ubus subscription woke it, poll = none (documents polled every 1-2 s). line.services[] = {id,purpose,role,delivered,internet}; delivered = the set-up's verdict, not the frames' (TV frames: get doc:tv). rc 9 timeout: ok false, the reading in line
v telemetry r c -
 do one snapshot for a monitoring tool (Home Assistant, Prometheus): PON state, optical levels and temperatures, router link, the error counters since boot, the newest minute counters, services, OLT, persona (help monitor); answers while the API is off
 rc 0 2 6
 c telemetry usage internal
 out telemetry_version unit{revision,uptime_s,boot,build_date,die_temp_c,serial_vendor} pon{state,state_name,o5,previous,since_s,los} optic{rx_dbm,rx_source,tx_dbm,temp_c,vcc_v,bias_ma,laser_on,laser_temp_c} link{up,speed_mbps} minute{t_ms,wall,age_s,m} errors{boot,t_ms,wall,age_s,bip,hec_corrected,hec_uncorrected,fec_corrected_bytes,fec_corrected_codewords,fec_uncorrectable_codewords} services{service_map,provisioned,internet,delivered,list,cut} omcid{running,mib_resets_olt,reregistrations,olt_vendor,olt_version,olt_equipment_id} persona{device,label,chosen_by,stack}
 fx none: no driver call, no heartbeat (polling it never keeps the agent API on). services.list[] = {id,purpose,delivered,internet}; minute.m = omci_ngd's newest minute sample (help doc.live_slow); every field: help monitor
v monitor_key o c [status|on|off|rotate|token]
 do the read-only monitoring key (help monitor): status (default) | on (login omci-monitor made, key printed) | off (login, key, sessions removed) | rotate (a new key) | token
 rc 0 2 6 7
 c on off usage owner-only failed internal
 out enabled user ready object methods changed new_token sessions_ended token
 fx /etc/config/omci_agent main.monitor, /etc/config/rpcd, /etc/omci_monitor.token; refused through the HTTP door (owner-only)
v try w u CHANGE...
 do a trial: old values saved, changes applied in order (undone in reverse); reverts by itself (help safety) unless confirm. CHANGE: uci:CFG.SEC.OPT=V, uci:CFG.SEC.OPT= (delete), uci:CFG.SEC.LIST+=V / -=V, env:NAME=V, env:NAME= (unset), service:NAME=running|stopped, profile:NAME | profile:FILE (help profile, help targets)
 o --dry-run f - show the diff (old -> new [class]), each change's effect class, side effects (also), doors, refusals; write nothing; never rc 3: needs[] lists the flags the real call would need (--accept-one-way=DOOR, --i-understand); preview = what the OLT would see with the call's identity changes (help profile: preview)
 o --revert-after u:1-cfg:max_revert_after cfg:revert_after seconds until it reverts (default 300, at most 3600)
 o --permanent f - no trial: kept at once (still revertible later: revert EID); not with --revert-after/--keep-if-held/--heartbeat
 o --keep-if-held f - at the deadline a verdict held or better keeps it instead of reverting
 o --across-reboot f - the trial survives ONE announced reboot (omng agent do reboot); set by itself for next_boot / uboot effects
 o --heartbeat u:1-cfg:max_revert_after - revert if no omng agent call for this many seconds (use when a change can cut you off)
 o --join s - add these changes to the open experiment EID
 o --note s:200 - why (kept in history as the note: personal, in a report only with the user's consent, never in an issue)
 o --i-understand f - pass a re-registration limit, once the owner agreed
 o --accept-one-way=DOOR e:goi_config|identity - pass a door a trial can hold: goi_config (the calibration: env:goi_config, or the import's options uci:gpon.goi.*), identity (an answer row of ME 2 / 7 / 256 / 257 added to or removed from uci:gpon.onu.persona_answer); what boots and the overlay are never a trial (help safety)
 rc 0 2 3 4 5 6 7 8
 c applied dry-run unchanged usage needs-ack attempt-limit busy off refused failed experiment-open nothing-open internal not-installed running
 out id changes[]{target,from,to,effect,class,owner,olt_visible,door,note,also} diff[] effects{} olt_before trial{revert_in_s,keep_if_held,across_reboot,heartbeat_s} attempts_24h limit retry_in_s needs_reboot warning revert_costs costs{reregistrations,counted,verdict,host_link,why[]} needs[] ask errors[] preview{same,plan,checks[],changes[],presented[],suggest[],error,detail}
 fx writes uci (with a config change event: the owner applies it, help keys) / fw_setenv / starts-stops a service; journal on flash; starts the revert timer; a reregister effect or a credential change is a re-registration. changes[] has ONE shape in every reply, values in clear (a file's text, or a value over 1 KiB, by its size); class = what applying it costs: live (applied at once) | re-registration (the line re-registers with the OLT) | reboot (read at the next boot) | action | none (nothing reads it) | unknown (outside the registry); diff[] / effects{CLASS:[targets]} (dry-run); olt_before (applied) = what the OLT did in the trial's length before the apply (help safety: trial.olt); ask (dry-run): the real call's question for the owner; costs: reregistrations = how many the OLT will see (the apply, and the revert unless confirmed), counted = they count now (help safety: attempts), verdict possible|not-possible|unknown (not-possible: no light, the trial ends undecided), host_link null = not known, why[] = the reasons in words
v confirm w u [EID]
 do keep the open trial (its old values stay kept: revert EID undoes it later)
 rc 0 2 4 5 6 7 8
 c kept usage busy off not-trial nothing-open internal failed not-installed running
 out id olt{before,after,says}
 fx stops the revert timer; history entry outcome kept
v revert w u [EID]
 do undo the open experiment now, or a confirmed one / a revertible run by EID (while its old values are kept)
 o --force f - restore also values changed by someone else since the experiment wrote them (person only)
 o --why s - your reason: added to the record's note (personal: in a report only with the user's consent, never in an issue)
 o --i-understand f - pass the cool-down, once the owner agreed
 rc 0 2 3 4 5 6 7 8
 c reverted partly revert-failed usage attempt-limit pending busy off nothing-open not-revertible no-such-experiment internal failed not-installed running
 out id restored[]{target,from,to} kept[]{target,why} failed[]{target,why} restarted[] attempts_24h limit retry_in_s olt{before,after,says}
 fx restores old values; partly = a value changed since was kept (changed-since); restarted = programs started again after the restore (omcid, when it ran at the apply and does not now); a value that cannot be read (the boot loader settings unreadable) is never written over: revert-failed, the boot step retries; undoing an OLT-visible change is an attempt (help safety: attempts.cooldown). EID not open and not kept: no-such-experiment = never made; not-revertible = closed already, a command / action, or its old values pruned
v extend w u [EID]
 do more time for the open trial
 o --by u:1-cfg:max_revert_after - required: seconds to add (the trial ends at most max_revert_after from now)
 rc 0 2 4 5 6 7 8
 c extended usage busy off nothing-open internal failed not-installed running
 out id revert_in_s warning
 fx journal rewritten
v do w u reregister|restart:SERVICE|reboot
 do one recorded action, not undoable; reregister = omcid re-registers with the OLT; restart:omcid; reboot = announced reboot (an --across-reboot trial survives it once)
 o --why s - your reason (the record's note: personal; never sent to the reboot record or the log)
 o --i-understand f - pass a re-registration limit, once the owner agreed
 rc 0 2 3 4 5 6 8
 c done failed usage attempt-limit refused busy off internal not-installed running
 out id action attempts_24h limit retry_in_s warning
 fx restart:omci_agent refused (it runs the revert timer); reboot tells the OLT with a PLOAM Dying_Gasp first when the presented device does (doc:omcid persona.dying_gasp); reregister and restart:omcid never send one (the OLT re-admits a quick return sooner without it)
v run w u -- COMMAND ARGS...
 do runs any command (no shell), recorded with its exit and output; a command that rewrites the boot loader settings or the configuration gets what it changed saved first (help safety: run.save), so revert EID undoes it; use try when it can express the change, and inspect for a read (help inspect)
 o --why s - your reason (the record's note: personal)
 o --timeout u:1-600 60 seconds before the command is killed (over HTTP the call answers rc 8 running after 25 s and the command goes on)
 o --accept-one-way=DOOR e:goi_config|uboot|slot|wipe|identity - the command reaches a one-way door's effect (best-effort scan of its words, the door lines of help safety)
 rc 0 2 3 4 5 6 8
 c done usage needs-ack busy off refused failed internal not-installed running
 out id exit duration_ms stdout_tail stderr_tail doors[] revertible saved[] warning needs[]
 fx whatever the command does, under the shared lock (other write verbs answer busy meanwhile; a trial's automatic revert waits for it); a command naming omci_agent is refused (help safety: owner_only); the boot loader settings unreadable before a command that rewrites them = nothing run (rc 6 failed); rc 0 even when the command failed: read exit. revertible true = what it changed is kept (saved[] = those targets: env:NAME, file:/etc/config/X, cmd:… its own cancel) and omng agent revert EID restores it (a value changed again since is kept, as for a trial)
v timer s c -
 do the revert timer (procd instance omci_agent/timer while a trial is open)
 rc 0
 c -
 out -
 fx reverts or keeps the trial (help safety)
v boot s c -
 do the boot step (before omcid starts), once per boot: an open trial not kept for an announced reboot is reverted (closed by boot); another module's journal moved aside
 rc 0 7
 c -
 out -
 fx journal
v off s c -
 do the switch went off (run by /etc/init.d/omci_agent's reload): the open experiment is reverted, closed by switch; refused while the API is on
 rc 0 2 6
 c nothing-open usage refused
 out -
 fx journal; the history names the switch as the closer
v close s u revert timer|switch, or keep timer
 do the system's close of the open experiment: run by the revert timer and by off, which execute agent.uc themselves (no omng agent verb and no HTTP method reaches it: who closed an experiment is never a caller's word)
 o --why s - reason (kept in history)
 o --trigger e:deadline|refused|disabled - the timer's reason
 rc 0 2 3 4 6 7
 c reverted partly revert-failed kept usage attempt-limit pending busy nothing-open not-trial internal failed
 out id restored[]{target,from,to} kept[]{target,why} failed[]{target,why} restarted[] attempts_24h limit retry_in_s olt{before,after,says}
 fx as revert / confirm, closed by timer or switch
v fingerprint s c -
 do this module's salted fingerprint (for the journal): the flash part's unique ID and the calibration (goi_config), each hashed with a random salt; the boot step reverts a journal one of them proves this module's
 rc 0 6
 c failed
 out salt uid bits calibration
 fx none
v auth s c -
 do makes the HTTP login follow the switch: on = rpcd login omci-agent with a new random token (ACL: the omci.agent object only); off = removed, its sessions ended (run by /etc/init.d/omci_agent)
 rc 0 2 6
 c on off usage failed
 out user changed new_token sessions_ended monitor{on,user,changed,new_token,sessions_ended}
 fx /etc/config/rpcd, /etc/omci_agent.token; never prints the token
v idle s c -
 do switches the API off after omci_agent.main.idle_off seconds with no agent call (procd instance omci_agent/idle)
 rc 0 2
 c usage
 out -
 fx omci_agent.main.enabled 0, then the login removed and an open trial reverted
v doc s u -
 do re-renders /var/run/omci-ng/agent.json from the journal
 rc 0
 c -
 out -
 fx writes agent.json

[exit] exit codes and the reply envelope
L: rc meaning (every non-zero exit says why on stderr, one line "omng agent: ...")
0 done (also unchanged, dry run)
2 unknown verb / option, a malformed target
3 needs --i-understand or --accept-one-way=DOOR; nothing was written
4 another action holds the lock
5 the agent API is switched off
6 refused by a checker, or failed; nothing left half-done
7 nothing to act on
8 still running (the HTTP door only): it goes on to its end, its outcome in status / history; never repeat it
9 wait: the condition did not hold within --timeout (the reply carries the last reading)
json every --json reply is ONE object: ok (bool), code (str: help verbs c=), rc (int, = the exit code; HTTP adds it too); ok false => error (one plain sentence) and often needs[] (the flags that would pass)
clock state, events, trace, live, get, history and status carry clock: mono_ms (now, ms of this boot: the axis of t_ms, mono_ms, uptime_s x 1000), wall (now, UTC), synced (the kernel's NTP status: false = the clock may be off; it starts at a file's time at boot), tz (the module's time zone, as syslog prints it); a moment T of this boot is wall - (mono_ms - T); events, trace and live give each moment's wall too
json.http rc -1 = the program gave no answer; code timeout = a read stopped after 28 s; code too-large (rc 6) = the answer was over 512 KiB, more than one HTTP reply carries: its error says what to ask instead (events, trace and live page themselves below it); a write verb is never stopped: rc 8 code running = still running after 25 s, it goes on to its end (never repeat it: status / history --last 1 give its outcome)

[profile] the module's identity to the OLT (the profile): base, stack, changes, row grammar, fields
L: k v; f ID CLASS HOME | ME (read by the OLT at) | MODULE (the value if none other); HOME gpon.onu.HOME; never.CLASS = never in a profile
model what the OLT sees = the BASE (a stock ONT model: gpon.onu.persona; empty/auto = the one the identity names, generic = none) + its STACK (OMCI software family) + the owner's CHANGES (gpon.onu options); get profile: = omcid's result
router the router gets the services as the OLT set them up (never.delivery) + router_advice[]: advice, never applied or checked
order per value: the owner's option (when valid) > the base > the stack > the module; a refused one is named (changes[] state refused)
evidence model / maker facts (the OEM ONT's own answers) apply alone; provisional ones by persona_fact +SCOPE.FACT or a named base; lines = lines it worked on
change one option or list item per change: OPT=V, OPT= (the base's again), OPT+=ITEM, OPT-=ITEM; a revert restores the exact old list
names get doc:library = every device (devices[].name: what persona and profile:NAME take; auto true = the identity can choose it by itself; local true = an installed export) and stack, and the row words; shipped in /usr/share/omci-ng/personas.json, installed ones in /etc/omci-ng/profiles/x_NAME.json
read get profile: (what is in force: base, stack, presented[], shape, facts[], changes[]: help doc.omcid persona.*); inspect -- profile export = the same as a file's text; get doc:olt_asked = what the OLT asked and how each rule answered
profile.NAME try profile:NAME = omng profile use NAME, the plan the profile page's Use it now stages: persona NAME; every `reset` option unset, except omcc_version when an installed profile recorded the owner's (then set to it); persona_fact = its recorded family rows (a shipped device: none); labels kept (empty = the base's)
profile.FILE try profile:FILE = omng profile import FILE --plan (loader, credential scan; a refusal is the error) + the file installed (profile:x_NAME) + the plan's changes; the revert removes it
preview try … --dry-run: preview = omcid's own resolver on the call's identity options (gpon.onu label / model / change options at the values the call gives, "" = unset) over the saved settings, nothing written: same (the OLT sees no difference), plan{reregister[],live[],refused[]} (what applying does, by effect), checks[]{uci,ok,why} (the option validator), changes[] (each change's state applied|same|refused|unused and why, as get profile:), presented[]{id,value,from}, suggest[] (answer rows offered from what the OLT asked and was refused: row, evidence, source; help profile row.*); null = the call changes no identity option; error not_running | not_installed (a profile:FILE: its trial installs it) | refused, detail = why
keep omng profile keep --label TEXT (the profile builder's Keep; a person's, not an agent verb) = the identity in force installed as x_NAME (no setting changes); try profile:x_NAME then uses it, as the page's Use it now does
ex omng agent try profile:fgw6 | base fgw6, no change
ex omng agent try uci:gpon.onu.persona_quirk+=+unknown_class_4 | a quirk on
ex omng agent try uci:gpon.onu.persona_answer+=350.create=0 | ME 350 creates answered done, not carried out
ex omng agent try uci:gpon.onu.persona_answer+=256.get=6 --accept-one-way=identity | door identity: after the owner agreed
ex omng agent try uci:gpon.onu.persona_fact+=-stack.refusals | the stack's refusals set aside
ex omng agent try profile:/tmp/x.ontprofile.json | an export as a trial
row.persona_quirk +WORD|-WORD
row.persona_answer CLASS.ACTION[.INSTANCE][/MASK]=RESULT
row.persona_attr CLASS.N=r|rw|absent|present
row.persona_class CLASS=absent|present
row.persona_fact +SCOPE.FACT|-SCOPE.FACT
row.words ACTION create delete set get get_next get_current_data set_table test; FACT known_classes success_classes absent_classes refusals fixed_answers classes quirks ext_lengths omcc; SCOPE device|stack; WORD a quirk word (library.json quirks[]); RESULT 0-7|9; CLASS, INSTANCE 0-65535; MASK 0x0001-0xffff (set get get_next get_current_data set_table); N 1-16; no blank
f vendor_id label vendor_id | 256.1, 6.5 | the EEPROM's, else SPGA
f equipment_id label equipment_id | 257.1 | the EEPROM's, else SPGMAC
f ont_version label ont_version | 256.2 | the EEPROM's
f sw_version_0 label omcid_version | 7[0].1 | the boot loader's image0_version
f sw_version_1 label omcid_version2 | 7[1].1 | the boot loader's image1_version
f omcc model omcc_version | 257.2 | 160
f tm_option model tm_option | 256.4 | the template's
f ident_pad model ident_pad | the padding of the label values | nul
f card_identity model cp_hw_ver_sync | 6.4, 6.5, 6.9 | 0
f iop_mask model omci_iop_mask | - | 0
f shape.template model mib_file | the MIB upload | automatic
f shape.uni_type model uni_type | the MIB upload | pptp
f shape.veip_layout model veip_layout | the MIB upload | stock
f shape.pon_slot model pon_slot | the MIB upload | the template's
f shape.ip_hosts model ip_hosts | the MIB upload | 1
f accept model persona_accept | the answers | default
f quirks model persona_quirk | the answers | none
f class_set model persona_class | the answers | every class assumed present
f class_facts model persona_attr | the answers, the MIB upload | omcid's model
f fixed_answers model persona_answer | the answers | none
f dying_gasp model persona_dying_gasp | PLOAM | true
f stack family persona_stack | - | by the serial's maker code
f base change persona | - | automatic
f fact_switches change persona_fact | - | by each fact's evidence
import.only (no option: an export brings it; get profile: facts[]) sw_image_state sink_classes router_point me_types test_readings ext_lengths refusals router_advice
never.delivery uvlan tvlan mc_vlan mgmt_vlan
never.credential nSerial ploam_password ploam_password_fmt omci_loid omci_lpwd
never.hardware mib_data tconts queues schedulers firmware_slots measurements macs eeprom_a0
reset omcc_version tm_option ident_pad cp_hw_ver_sync omci_iop_mask mib_file uni_type veip_layout pon_slot ip_hosts persona_accept persona_quirk persona_class persona_attr persona_answer persona_dying_gasp persona_stack

[targets] what get reads and try writes (TARGET grammar)
L: target verbs reads/writes
uci:CFG[.SEC[.OPT]] get,try a UCI package / section / option (/etc/config); reply exists, value, secret, key (the option's facts)
key:CFG.SEC.OPT get the option's registry facts: effect owner trigger secret note format meaning default also[] reader known (help keys)
env:NAME get,try one U-Boot variable (fw_printenv); env:* = all
me:CLASS[.INST[.ATTR]] get omcid's MIB: one ME (me.get) or every instance of a class with values (mib.dump); numbers; ATTR 1-16
service:NAME get,try a procd service: init_script, state (running|stopped|crash-loop or stopped), instances, running, procd
driver:onu|optic VERB [ARGS] get a driver CLI GETTER (its name ends in g); the words after it up to the next option or target
file:PATH get an absolute path, up to 64 KiB; /proc/driver/onu/{gtc,gtc_clear,merge} need --read-clears
proc:[NAME] get the processes, from /proc (none started): value {processes, kernel_threads (counted, not listed), cut, list[]{pid, ppid, name, state (the kernel's letter: R running, S sleeping, D waiting on I/O, Z ended and not reaped, T stopped), threads, rss_kb, vsz_kb (memory held / mapped), cpu_ms (CPU time since it started), age_s (since it started; small beside the uptime = restarted), cmd}}, largest rss_kb first; proc:NAME = only those named NAME (exists false: none)
profile: get,try the module's identity to the OLT: get = doc:omcid persona + writer_running; try: help profile
doc:NAME get a status document by its name in help docs (the first word: doc:ngd_events is events.json) + age_s (seconds since written, monotonic; null for a bare document: help docs age=no) + writer_running; a name that is not a file says where it comes from; doc:live adds sample_age_s (its newest sample's age: help docs)
change.op TARGET=VALUE set · TARGET= delete (uci) / unset (env) · uci:...LIST+=V add a list item · uci:...LIST-=V remove one
change.uci named sections only (CFG.SEC.OPT); a section that does not exist is refused; effect from help keys
change.env effect uboot (read at the next boot); an ordinary trial unless a door says otherwise (help safety): env:goi_config = door goi_config (old value stored and read back before the write); a variable that picks what boots or a value that keeps U-Boot from starting a firmware (bootdelay < 0) = door slot, the reset's marker pp_reset = door wipe: both refused (never a trial: run with the door when the user asks); the boot loader settings unreadable = refused, nothing written; the boot loader page's checker findings on an ordinary change come as its note
change.derived a change of a UCI option whose owner writes a U-Boot variable (help safety: door.*.uci) brings that variable as a change of its own: derived, not written by the trial, its old value kept and restored by the revert
change.profile profile:NAME (auto, generic, a device) | profile:FILE (an export, absolute path): a trial of gpon.onu changes (help profile)
change.service effect live; NAME = a procd service or the program one runs (service:omcid = omcid.sh); service:omci_agent=stopped refused (it runs the revert timer)
key.covered gpon.* and sfp_eeprom.default.* : the registry lists every reader; an option of theirs without a row = effect none (nothing reads it)

[safety] the trial: what reverts it, verdicts, doors, attempt limit, privacy
L: k v (times in seconds unless named)
door goi_config the laser calibration (U-Boot variable goi_config, in the boot loader settings partition mtd1): unique per module, without it the laser never fires
ask.goi_config this rewrites the laser calibration, which exists only on this module: a wrong value stops the laser, and only the old value kept by this trial can bring it back
door.goi_config.trial yes: try passes it with --accept-one-way=goi_config (the old value stored and read back before the write)
door.goi_config.env try env:NAME for NAME matching (anchored): goi_config
door.goi_config.uci try uci:gpon.goi.overwrite / uci:gpon.goi.goivalue (the calibration import: config_onu writes gpon.goi.goivalue into goi_config when gpon is committed with gpon.goi.overwrite 1) — when goi_config would get ANOTHER value, from the import the change arms or the one its revert re-arms (an import of the value in place writes nothing: no door); while such an import is pending also any try that commits gpon, and any run; the trial keeps goi_config's old value as a change of its own, its revert restores it
door.goi_config.run mtd write / erase of the boot loader settings (mtd1) · dd onto mtd1 · flash_erase of mtd1 · omng unit_env envtest / rebuild --go (rewrites mtd1 block by block) · luci.gpon unit_env_envtest (the same test) · fw_setenv -s FILE (any variable) · config_onu update (the calibration import) · a command naming gpon.goi.* (the calibration import's options) · goi_store_uboot.sh / luci.gpon goi_store (the calibration written into the boot loader settings)
door uboot the boot loader itself (mtd0): a module whose boot loader does not start needs a serial cable
ask.uboot this rewrites the boot loader itself: if the write fails or the new one does not start, the module never starts again until someone connects a serial cable to it
door.uboot.trial no: try refuses it (rc 6 refused, the error gives the run command); run passes it with --accept-one-way=uboot
door.uboot.run mtd write / erase of the boot loader (mtd0) · dd onto mtd0 · flash_erase of mtd0
door slot what boots: a firmware image (sysupgrade, a write to a firmware partition), a boot loader setting that picks the slot or the boot command, or one that stops U-Boot from starting a firmware by itself
ask.slot this changes which firmware the module starts, or whether it starts one at all: if that firmware does not start, nothing can undo it without a serial cable
door.slot.trial no: try refuses it (rc 6 refused, the error gives the run command); run passes it with --accept-one-way=slot
door.slot.env try env:NAME for NAME matching (anchored): bootcmd altbootcmd preboot bootargs committed_image image[0-9]+_is_valid select_image flash_flash boot_image[0-9]* kernel[0-9]*_from_sf(_std)? kernel[0-9]*_offs image[0-9]+_addr max_kernel_size ram_addr loadaddr flashargs addmisc addmtdparts[0-9]* mtdparts magic_addr magic_val act_img_addr activate_image c_img bootcount bootlimit upgrade_available — and every script the boot command runs (run NAME, followed from bootcmd / preboot / altbootcmd in the module's own settings)
door.slot.value try env:bootdelay=V when the boot loader checker (config_onu uboot_check) finds bootdelay_negative / bootdelay_format: a negative or malformed bootdelay: U-Boot never starts the firmware by itself, only a serial console can; a checker that cannot judge the value counts as the door
door.slot.run sysupgrade · mtd write / erase of a firmware partition · dd onto a firmware partition · flash_erase of a firmware partition · omng flash_test run · omng flash_map copy run / layout run / preinit (the other slot or the slot layout written) · config_onu switch / uboot_set / uboot_undo / uboot_sf (boot loader scripts) · omng unit_env restore (rewrites the boot scripts flashargs / addmisc) · omng unit_env reset --other-slot (erases the other firmware slot) · fw_setenv -s FILE (any variable) · luci.gpon slot_switch / uboot_apply / uboot_undo / flash_copy_start / flash_layout_start / flash_test_start · rpc-sys upgrade_start (a sysupgrade)
door identity what the module answers the operator about its own identity (ONU data, software image, ONU-G, ONU2-G): the operator judges the module by these answers
ask.identity this makes the module answer the operator differently about what device it is: the operator may then treat it as another device, refuse it or restart its set-up until the trial reverts
door.identity.trial yes: try passes it with --accept-one-way=identity (the old value stored and read back before the write)
door.identity.item try uci:gpon.onu.persona_answer when an item added or removed matches (2|7|256|257)\..*: an answer row of ME 2, 7, 256 or 257
door.identity.run a command naming gpon.onu.persona_answer
door wipe the overlay (every setting, the configuration, the journal of this API and its saved old values): nothing is left to restore from, so no revert can undo it
ask.wipe this erases every setting of the module, with the saved old values that undo every other change: nothing can be restored afterwards
door.wipe.trial no: try refuses it (rc 6 refused, the error gives the run command); run passes it with --accept-one-way=wipe
door.wipe.env try env:NAME for NAME matching (anchored): pp_reset
door.wipe.run firstboot / jffs2reset / jffs2mark (the overlay erased, now or at the next start) · omng unit_env reset --go / --preinit (the reset to defaults: the overlay erased at the next start, the GPON identity back to the factory serial) · luci.gpon unit_env_reset (the same reset) · mtd write / erase of the overlay partition (rootfs_data) · fw_setenv -s FILE (any variable: the reset marker pp_reset among them) · rpc-sys factory (the overlay erased)
door.run run -- COMMAND reaches door.DOOR.run (a best-effort scan of its words); run -- fw_setenv NAME [VALUE]: NAME's door from the env and value lines above, as try would judge env:NAME=VALUE
owner_only omci_agent.* (try uci:omci_agent.SEC.OPT, a run command naming omci_agent): refused rc 6 — the agent API's own settings (omci_agent: the switch, the idle switch-off, the trial times) are the owner's to change, on the PON Logger page — an agent cannot change its own access; read them with omng agent status or get uci:omci_agent.main.OPTION
run.save.env the boot loader variables are read before it runs; revert EID restores every one it changed: config_onu factoryreset (the LCT address, the GPON identity, the version anchors and the EEPROM image in the boot loader settings) · config_onu load · fw_setenv (a boot loader variable) · omng unit_env restore (the boot loader settings of a backup) · sfp_i2c -s / -X (an EEPROM field, stored in the boot loader settings)
run.save.config the /etc/config files are read before it runs; revert EID restores every one it changed, created or removed: config_onu factoryreset (the GPON identity in /etc/config/gpon, the LCT address in /etc/config/network) · config_onu load (the credentials copied into /etc/config/gpon) · omng unit_env restore (the configuration of a backup) · uci commit / import / batch (a configuration file)
run.save.cancel revert EID runs the same program's reset --cancel: omng unit_env reset --go (the reset waits for the next start: until then revert cancels it)
trial.default 300 s (omci_agent.main.revert_after); longest 3600 s (main.max_revert_after); --revert-after / extend --by inside it
revert.deadline the trial's time ran out without confirm (--keep-if-held: verdict held/better keeps it)
revert.omcid omcid not running for 30 s while it ran at the apply, or 3 new omcid processes
revert.o5 the line was in O5 at the apply, left it, not back within 60 s
revert.o1 the line sits in O1 (no downstream sync: no light reaches the module, or its optics) for 30 s without a break, once it was synced (O2-O7) at the apply or since: reverted at once, whatever the trial changed (the OLT cannot put a module in O1, and a revert in O1 costs no attempt); O2-O4 never trigger it (that is the OLT's pace: some take minutes)
revert.reset_loop 3 or more OLT MIB resets within 600 s after the change settled, on a line that had no reset loop before it (fewer than 3 OLT MIB resets in omcid's recording in the 600 s before the apply). A line already looping is never reverted early for looping on: its verdict says better or same
revert.heartbeat --heartbeat S: no omng agent call for S s
revert.retry a failed revert is retried 3 times (10, 30, 60 s), then left revert-failed for the next boot
verdict.settle the change settles 60 s after the first O5 that follows the apply (and the omcid restart it causes): the OLT MIB resets before that are the re-registration's own and the loop the line may already have been in, never counted. held = in O5 at the apply and now, no reset since it settled; better = a reset loop before (its rate from omcid's recording) stopped or slowed to at most half, judged once the old rate would have brought 2 resets (at least 60 s after settling), in O5 now — or not in O5 at the apply, in O5 for 120 s, no reset since it settled; same = the loop goes on; a trial closed before a verdict while settling is too-short. Written every 10 s (status: open.verdict)
attempts.verdict each attempt's outcome, judged from the line's record after it (the module's own leave, down to O0/O1, starts it; omci_assist --json attempts[] lists them)
attempts.window each outcome is decided over the whole 600 s after the attempt, by persistence and the final result — never by the first event: an OLT may reject a correct credential for a few discovery windows, then admit it (seen: a Nokia, 3)
attempts.state.accepted at any point in the window an O5 held 60 s with the OLT's OMCI in it, also after rejections
attempts.state.refused the window ended with no acceptance and at least one real rejection: a Deactivate_ONU-ID / Disable_Serial_Number for the module within 30 s after its upstream Password (events: ploam), the OLT's LOID verdict 2/3/4 (doc:olt_requests logical_id_check), or O7
attempts.state.unknown the window ended with neither (or no record to judge it): counted with the accepted ones
attempts.state.pending the window has not ended, no acceptance yet (rejections so far decide nothing)
attempts.accepted 4 accepted (or pending, unknown) in 24 h are free; the 5th needs --i-understand (rc 3 attempt-limit, limit accepted)
attempts.refused after 1 refused in 24 h a warning; after 2 the next needs --i-understand (rc 3 attempt-limit, limit refused): some operators block a line after 3 refused attempts
attempts.cooldown every re-registration of yours (try, revert, do, the timer's revert at the deadline) waits for the previous one's outcome: until it is accepted or 600 s have passed, rc 3 attempt-limit, limit cooldown, retry_in_s = seconds left (wait, or --i-understand after the owner agreed); taking back a change the OLT refused goes at once; the owner's own changes in LuCI are never held
revert.refused_credentials a trial that changes a credential (the serial, the PLOAM password, the LOID pair) reverts after 4 CONSECUTIVE real rejections with no acceptance between them (one more than the 3 windows a Nokia rejected a correct password for; a CTC OLT rejecting a wrong one every ~10 s reaches it in ~40 s), or at O7; never for not being admitted yet: its O5 grace is 600 s, not 60
ask.accepted the module has already re-registered with the operator several times today: each time cuts the connection for a moment, and a line that keeps doing it can look faulty to the operator
ask.refused the operator has already refused this module more than once today, and some operators block a line after three refused attempts until a technician unblocks it
ask.cooldown the operator has not finished with the last re-registration yet, and coming back before it has can make it hold the line for several more minutes
credentials (value never in history / agent.json; shown (hidden); a change counts as an attempt, but env:goi_config / env:sfp_a2_info's — no registration reads them at once): env:goi_config env:nPassword env:nSerial env:omci_loid env:omci_lpwd env:sfp_a2_info uci:gpon.onu.nSerial uci:gpon.onu.omci_loid uci:gpon.onu.omci_lpwd uci:gpon.onu.ploam_password uci:gpon.ploam.nPassword
trial.one one experiment at a time: another try while one is open = rc 6 experiment-open (use --join EID)
trial.order changes applied in order; a failure undoes this call's changes (reverse) and says which one
trial.changed_since a value someone changed after the trial wrote it is kept at the revert (outcome partly, kept[]), unless revert --force
trial.boot a reboot not announced (omng agent do reboot with --across-reboot) reverts the trial before omcid starts, once the journal is proven this module's (its flash unique ID or its calibration matches the fingerprint taken at the apply; neither readable: moved aside, not applied — try's warning says so); an announced one keeps it for that one boot (deadline restarts)
trial.signals a write verb is never ended half-done by a signal (TERM, HUP, INT, PIPE: it finishes its journal, its timer and the lock, then exits); only a power cut or SIGKILL stops one mid-way, and the boot step resolves that
trial.off switching the API off (omci_agent.main.enabled=0 + /etc/init.d/omci_agent reload) reverts the open trial
trial.olt what the OLT did, before vs after: try's olt_before, then the close's olt{before,after,says} (confirm, revert, the timer's close: history --last 1); each side {from_ms,to_ms,window_s,mib_resets,mib_uploads,writes,answers,refused,top_refused[],ploam,provisioned,internet_services,delivered,services[]} = the OMCI recording counted (trace --summary) and the line (wait's reading); before = the trial's length ending at the apply (<= 1800 s), after = the apply to the close; after null when a reboot or the switch closed it
trial.independent the timer needs no network, ubus, omcid or agent: it reads the journal on flash, /proc and the driver
verdict pending the trial runs, no result yet (the line has not reached O5 since the apply)
verdict settling the change's re-registration is still settling: too soon to judge (resets in it are the re-registration's own, never counted)
verdict held O5 throughout, no OLT MIB reset after the line settled
verdict better the line settled and is better than before the change: a reset loop it had stopped or slowed to at most half its rate, or it reached O5 and held it, or a router-side change's requests are answered
verdict same the line was in a reset loop before the change and still is, at more than half the old rate: the change did not help (its deadline reverts it; never reverted early for it)
verdict worse a revert reason fired (reverted at once)
verdict no-signal the PLOAM state cannot be read
verdict undecided closed before a result
verdict too-short closed while the change's re-registration was still settling: too short to judge (never worse)
verdict no-effect closed; no program reads any option it changed (effect none)
outcome kept | reverted | partly (some values kept: changed-since) | revert-failed (the boot retries) | apply-failed | done (action/run)
by_close person | timer | boot | switch (who closed it)
door.how a door is an EFFECT on the module (the door lines above), held on EVERY route to it — a U-Boot variable, a value the boot loader checker finds one-way, an option whose owner writes it, a list item, a command: needs --accept-one-way=DOOR (rc 3 needs-ack, needs[] names it); the error says, in this order: ask the owner, the sentence to tell them (ask.DOOR), the flag — pass it only after the owner agreed, every time. A trial door (door.*.trial yes) is never refused once acknowledged; a door that is not a trial is refused by try and passed by run only (the agent API has no slot features: only when the user asks, and is near the module). Every other change is a trial whose old value is saved
attempts re-registrations (effect reregister, a credential change, do reregister/reboot/restart:omcid, and the undo of such a change) are judged by the OLT's verdict on each and counted together with the Connection assistant's fixes (the attempts.* lines; the list: omci_assist --json attempts[])
attempts.dark a re-registration the OLT cannot see is not counted: in O1 (no downstream sync, no light) the module sends nothing upstream. A trial applied in O1 counts its apply at the close if the line came back meanwhile; dry-run's costs say what a change will cost and whether it can get a verdict at all
privacy everything you read goes to the company that runs you, credentials included: read a credential only when needed. Before anything leaves the module (forum, chat) use omci_mib --share, omng omci_trace --mask; the logger report strips credentials (help docs: class s)
never copy goi_config, a serial number or a MAC address from one module to another
never read clear-on-read registers / files without a reason (get --read-clears names why each one is)

[keys] every option of the module's registry: effect of a change, owner, format
L: target effect owner flags form [also=TEXT]. target = the option as try takes it: omng agent try TARGET=VALUE (e.g. try uci:gpon.onu.uvlan=11). effect: reregister = omcid re-registers with the OLT in process when what it presents changes: the OLT sees it; counts as an attempt; live = its owner applies it at once; next_boot = read at boot only: try --across-reboot, then omng agent do reboot; uboot = read by the boot loader: next boot; action = the option is an action (a reboot setting); ui = LuCI's own state; no backend reader; none = no row in a covered package (gpon.*, sfp_eeprom.default.*): nothing reads it, the change changes nothing; unknown = outside the registry (network, firewall, ...): its effect is not known here. owner = the program that applies a change. flags: D declared to LuCI (its page says the effect), S secret (a credential: counts as an attempt; never in history or a report), L written by a LuCI page, O the owner's only (try refuses it: the agent's own access, set on the LuCI PON Logger page), - none. form = the values the option takes (every writer's validator refuses others; try's dry run asks it): u:LO-HI a number, e:A|B one of, text<=N / safe<=N / file<=N / ident<=N at most N characters, row:K<=N a list of at most N rows of grammar K (help profile), any other word = a grammar of its own (get key:KEY says it in words). What each option means: help keys.meaning. get key:NAME = these facts, NAME = the target without uci:.
uci:gpon.onu.uni_type reregister omcid DL e:pptp|veip
uci:gpon.onu.mib_file reregister omcid DL file<=64
uci:gpon.onu.omcc_version reregister omcid DL omcc
uci:gpon.onu.omci_iop_mask reregister omcid DL num
uci:gpon.onu.pon_slot reregister omcid DL num
uci:gpon.onu.cp_hw_ver_sync reregister omcid DL e:0|1|all
uci:gpon.onu.veip_layout reregister omcid DL e:stock|prx126
uci:gpon.onu.ip_hosts reregister omcid DL u:1-10
uci:gpon.onu.olt_fw_download reregister omcid DL e:pretend|refuse
uci:gpon.onu.vendor_id reregister omcid DL ident<=4
uci:gpon.onu.equipment_id reregister omcid DL ident<=20
uci:gpon.onu.ont_version reregister omcid DL ident<=14
uci:gpon.onu.omcid_version reregister omcid DL ident<=14
uci:gpon.onu.omcid_version2 reregister omcid DL ident<=14
uci:gpon.onu.tm_option reregister omcid DL e:0|1|2
uci:gpon.onu.ident_pad reregister omcid DL e:nul|space
uci:gpon.onu.persona reregister omcid DL persona
uci:gpon.onu.persona_stack reregister omcid DL pstack
uci:gpon.onu.persona_accept reregister omcid DL e:default|strict|promiscuous
uci:gpon.onu.persona_dying_gasp live omcid DL e:0|1
uci:gpon.onu.persona_quirk reregister omcid DL row:quirk<=16
uci:gpon.onu.persona_answer live omcid DL row:answer<=32
uci:gpon.onu.persona_attr reregister omcid DL row:attr<=32
uci:gpon.onu.persona_class reregister omcid DL row:class<=32
uci:gpon.onu.persona_fact reregister omcid DL row:fact<=16
uci:gpon.onu.omci_loid reregister omcid DSL safe<=24
uci:gpon.onu.omci_lpwd reregister omcid DSL safe<=12
uci:gpon.onu.omci_log_level live omcid DL u:0-4
uci:gpon.onu.omci_log_to_console live omcid DL e:0|1
uci:gpon.onu.failsafe_delay next_boot boot DL u:0-3600
uci:gpon.onu.omci_record live omcid DL e:0|1|no|yes|off|on|false|true|disabled|enabled
uci:gpon.onu.mgmt_vlan live config_onu DL mgmt also=config_onu creates the network interface mgmt (device @host, a DHCP client, firewall zone wan); clearing the option removes it
uci:gpon.onu.mgmt_mac live omcid DL mac
uci:sfp_eeprom.default.allow_host_boot_env live sfp_i2c DL e:0|1
uci:sfp_eeprom.default.a0_vendor_name live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_oui live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_pn live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_rev live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_sn live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_date_code live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_br_nominal live sfp_i2c DL br
uci:sfp_eeprom.default.write_protect live sfp_i2c DL e:0|1
uci:sfp_eeprom.default.a0_source live sfp_i2c DL e:auto|chip|emulated
uci:network.lct.device reregister omcid D e:lct0|lct1|lct2|lct3|lct8
uci:gpon.onu.nSerial reregister config_onu DL serial
uci:gpon.onu.ploam_password reregister config_onu DSL ploam
uci:gpon.onu.ploam_password_fmt reregister config_onu DL e:text|hex
uci:network.lct.ifname live config_onu - text<=64
uci:gpon.onu.uvlan live omcid DL uvlan
uci:gpon.onu.tvlan live omcid DL tvlan
uci:gpon.onu.mc_vlan live omcid DL mcvlan
uci:gpon.onu.mcast_vlan live omcid DL mcast
uci:gpon.onu.igmp_version live omcid DL e:1|2|3
uci:gpon.onu.vlandebug live config_onu L e:0|1
uci:gpon.onu.disable_rx_los_status live config_onu L e:1
uci:gpon.onu.ignore_rx_loss live config_onu L e:0|1
uci:gpon.onu.o1_watchdog live config_onu L e:0|1
uci:gpon.onu.lan_watchdog live config_onu L e:0|1
uci:gpon.onu.lan_policer live config_onu L e:0|1
uci:gpon.onu.lan_policer_cir live config_onu L u:3-312500000
uci:gpon.onu.lan_policer_cbs live config_onu L u:1-1048575
uci:gpon.onu.sn_power_cycling live config_onu L e:0|1
uci:gpon.onu.host_shaper live config_onu L e:0|1
uci:gpon.onu.host_shaper_rate live config_onu L u:20-2500000
uci:gpon.onu.host_shaper_burst live config_onu L u:1-16777215
uci:sfp_pins.los.pin live config_onu - u:0-999999999
uci:sfp_pins.tx_disable.pin live config_onu - u:0-999999999
uci:gpon.ploam.ploam_timeout_1 next_boot boot - u:0-4294967295
uci:gpon.ploam.ploam_timeout_2 next_boot boot - u:0-4294967295
uci:gpon.ploam.rogue_msg_id_upstream_reset next_boot boot - u:0-255
uci:gpon.ploam.rogue_msg_repeat_upstream_reset next_boot boot - u:1-3
uci:gpon.ploam.rogue_msg_id_device_reset next_boot boot - u:0-255
uci:gpon.ploam.rogue_msg_repeat_device_reset next_boot boot - u:1-3
uci:gpon.ploam.rogue_msg_enable next_boot boot - e:0|1
uci:gpon.gtc.dlos_enable next_boot boot - e:0|1
uci:gpon.gtc.dlos_inversion next_boot boot - e:0|1
uci:gpon.gtc.dlos_window_size next_boot boot - u:0-4294967295
uci:gpon.gtc.dlos_trigger_threshold next_boot boot - u:0-4294967295
uci:gpon.gtc.psm_mode next_boot boot - u:0-4294967295
uci:gpon.gtc.laser_gap next_boot boot - u:0-4294967295
uci:gpon.gtc.laser_offset next_boot boot - u:0-4294967295
uci:gpon.gtc.laser_en_end_ext next_boot boot - u:0-4294967295
uci:gpon.gtc.laser_en_start_ext next_boot boot - u:0-4294967295
uci:gpon.ethernet.uni_port_enable0 next_boot boot - e:0|1
uci:gpon.ethernet.uni_port_enable1 next_boot boot - e:0|1
uci:gpon.ethernet.uni_port_enable2 next_boot boot - e:0|1
uci:gpon.ethernet.uni_port_enable3 next_boot boot - e:0|1
uci:gpon.gpe.num_pe next_boot boot - u:1-6
uci:nmea.message.format next_boot boot - e:0|1
uci:nmea.message.time_offset next_boot boot - word
uci:synce.ethernet.synce_mode next_boot boot - word
uci:synce.ethernet.sgmii_squelch_enable next_boot boot - word
uci:synce_pins.nGPIO_ExtPLL_LD.pin next_boot boot - word
uci:synce_pins.nGPIO_ExtPLL_CF.pin next_boot boot - word
uci:gpon.default.olt_type next_boot boot - word
uci:sfp_eeprom.default.eeprom next_boot boot - word
uci:network.lct.ipaddr live config_onu - ipv4 also=config_onu copies it into the boot loader's environment (ipaddr)
uci:network.lct.netmask live config_onu - ipv4 also=config_onu copies it into the boot loader's environment (netmask)
uci:network.lct.gateway live config_onu - ipv4 also=config_onu copies it into the boot loader's environment (gatewayip)
uci:network.host.macaddr live config_onu - mac
uci:network.lct.macaddr live config_onu - mac
uci:network.lct.vlan live config_onu - e:0|1
uci:network.lct.vlan_id live config_onu - u:1-4094
uci:network.lct.proto live netifd - word
uci:gpon.onu.asc uboot config_onu L e:0|1
uci:gpon.onu.rebootdirect action config_onu L e:0|1
uci:gpon.onu.rebootwait action config_onu L u:1-86400
uci:gpon.goi.overwrite uboot config_onu L e:0|1
uci:gpon.goi.goivalue uboot config_onu L text<=65535
uci:gpon.onu.tryreboot live monitor L e:0|1
uci:gpon.onu.totalrebootwait live monitor L u:1-1000
uci:gpon.onu.totalreboottry live monitor L u:1-1000
uci:gpon.onu.lct_restart_try live monitor L e:0|1
uci:gpon.onu.total_lct_try live monitor L u:1-1000
uci:gpon.onu.total_lct_wait live monitor L u:1-1000
uci:gpon.onu.trackip1 live monitor L ipv4
uci:gpon.onu.trackip2 live monitor L ipv4
uci:gpon.onu.disable_sigstatus live monitor L e:0|1
uci:gpon.onu.los_restore live monitor L e:0|1
uci:gpon.onu.los_restore_window live monitor L u:10-86400
uci:gpon.onu.cop_reboot live monitor L e:0|1
uci:gpon.onu.fifo_overflow_action live monitor L e:restart|reboot|log
uci:gpon.onu.enable_txstatus live monitor L e:0|1
uci:gpon.onu.rebootlog live monitor L e:0|1
uci:gpon.onu.olt_fw_guard live fwguard L e:0|1
uci:gpon.ui.expert ui luci L e:0|1
uci:pon_watch.main.enabled live pon_watch L e:0|1
uci:pon_watch.main.collect_personal live pon_watch L e:0|1
uci:omci_agent.main.enabled live agent LO e:0|1
uci:omci_agent.main.revert_after live agent O u:1-4294967295
uci:omci_agent.main.max_revert_after live agent O u:1-4294967295
uci:omci_agent.main.idle_off live agent O u:0-4294967295
uci:omci_agent.main.issue_url live agent O text<=512
uci:omci_agent.main.monitor live agent LO e:0|1

[keys.meaning] what each option of the registry means (and its default)
L: target meaning [default=V: the value the bring-up uses when the option is empty or refused]. target = the option as try takes it
uci:gpon.onu.uni_type How the Ethernet port is presented to the OLT: pptp (a PPTP Ethernet UNI) or veip (a virtual Ethernet interface); empty = the presented ONT model's, else pptp
uci:gpon.onu.mib_file The OMCI MIB template omcid loads from /etc/mibs (a file name); empty or auto.ini = the presented ONT model's template, else the module's for the UNI type
uci:gpon.onu.omcc_version The OMCI channel version omcid reports to the OLT (ONU2-G attribute 2); empty = what the presented ONT model or the serial's maker sends (a Huawei serial: 133, 0x85), else 160 (0xA0)
uci:gpon.onu.omci_iop_mask omcid's interoperability switches for particular OLTs, one bit each (0x01 multicast joins, 0x04, 0x08 â¦), decimal or hex after 0x; 0 = all off; empty = the presented ONT model's, else 0
uci:gpon.onu.pon_slot The slot number of the Ethernet port in the MIB the OLT reads; empty = the template's (slot 1)
uci:gpon.onu.cp_hw_ver_sync What every card in the MIB reports (OMCI ME 6, circuit pack: the PON card, the Ethernet card and any other): 0 = as in the MIB file, 1 = their version is the ONT version, all = version, vendor and equipment id are the ONT's; empty = the presented ONT model's, else 0
uci:gpon.onu.veip_layout With uni_type veip and no mib_file: stock (VEIP 0x0101) or prx126 (the 8311 / PRX126 shape, slot 14)
uci:gpon.onu.ip_hosts How many IP host instances (ME 134) the module offers the OLT; empty = 1
uci:gpon.onu.olt_fw_download What omcid does with a firmware image the OLT pushes: pretend (keep it in RAM, never install it, report it running) or refuse
uci:gpon.onu.vendor_id The vendor id the OLT reads (ONU-G, 4 bytes); \0 = a zero byte, \xHH = any byte; empty = the module's own
uci:gpon.onu.equipment_id The equipment id the OLT reads (ONU2-G, 20 bytes), in the identity grammar (\0, \xHH)
uci:gpon.onu.ont_version The hardware version the OLT reads (ONU-G version, 14 bytes), in the identity grammar (\0, \xHH)
uci:gpon.onu.omcid_version The software version the OLT reads for image 0 (ME 7, 14 bytes), and for image 1 when omcid_version2 is empty; empty = the presented ONT model's, else omcid's own
uci:gpon.onu.omcid_version2 The software version the OLT reads for image 1 (ME 7, 14 bytes); empty = omcid_version, else the presented ONT model's
uci:gpon.onu.tm_option The traffic management option the OLT reads (ONU-G): 0 by priority, 1 by rate, 2 by priority and rate; empty = the MIB file's
uci:gpon.onu.ident_pad What fills an identity text shorter than its field: nul (zero bytes, the default) or space
uci:gpon.onu.persona The stock ONT the module answers the OLT as: empty or auto = the device the vendor id and equipment id name (none named: the answers of the serial's maker), generic = no device (the serial maker's answers only), or a device of the persona library (a shipped one, or an imported profile named x_â¦)
uci:gpon.onu.persona_stack The OMCI software family the module answers as (a stack of the persona library: huawei, zte, broadcom, cig, â¦ as shipped); empty = the device's own, else the one the serial's maker code names
uci:gpon.onu.persona_accept How the module answers a request it cannot carry out: default (the answer facts of the device and the family), strict (refused, nothing stored) or promiscuous (answered done, nothing stored); empty = the device's
uci:gpon.onu.persona_dying_gasp 1 = a reboot of the module is announced to the OLT with a Dying Gasp first, 0 = never; empty = the device's (1 when it states nothing)
uci:gpon.onu.persona_quirk Answer rules added to the device's (+WORD) or set aside (-WORD), one per item
uci:gpon.onu.persona_answer Fixed answers, one per item: CLASS.ACTION[.INSTANCE][/MASK]=RESULT answers the OLT's matching request (/MASK: that attribute mask only) with RESULT before anything else, nothing carried out (0 = done)
uci:gpon.onu.persona_attr The access of one attribute as the device has it, one per item: CLASS.N=r, rw, absent or present
uci:gpon.onu.persona_class Whether the device has a class, one per item: CLASS=absent or CLASS=present
uci:gpon.onu.persona_fact Answer facts switched, one per item: +SCOPE.FACT applies a provisional fact of the device or the family, -SCOPE.FACT sets one aside
uci:gpon.onu.omci_loid The LOID (logical ONU id) for an OLT that authenticates by LOID: up to 24 letters, digits or . _ @ : + = % , / ^ -
uci:gpon.onu.omci_lpwd The LOID password: up to 12 letters, digits or . _ @ : + = % , / ^ -
uci:gpon.onu.omci_log_level omcid's log level: 0 everything, 1 details, 2 warnings and errors, 3 errors only (the default), 4 off
uci:gpon.onu.omci_log_to_console 1 = omcid's log also goes to the serial console
uci:gpon.onu.failsafe_delay Seconds the boot waits before it starts omcid the first time (a recovery window)
uci:gpon.onu.omci_record Keep the recent OMCI messages in memory (on by default); 0, no, off, false or disabled = off
uci:gpon.onu.mgmt_vlan The management VLAN the module terminates itself (1-4094, an interface with a DHCP client); empty = none
uci:gpon.onu.mgmt_mac MAC address for the module's management interface (pon_mgmt / TR-069, six hex pairs); empty = follows a cloned LCT MAC or derived from the module's base MAC
uci:sfp_eeprom.default.allow_host_boot_env 1 = the router may change the module's boot settings through the EEPROM
uci:sfp_eeprom.default.a0_vendor_name The SFP vendor name the router reads (EEPROM A0h, up to 16 printable characters, not starting with a space); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_oui The vendor's IEEE company id the router reads (three hex bytes, e.g. 00:E0:4C); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_pn The part number the router reads (up to 16 printable characters); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_rev The part revision the router reads (up to 4 printable characters); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_sn The module serial number the router reads (up to 16 printable characters); empty = keep the module's
uci:sfp_eeprom.default.a0_date_code The manufacturing date code the router reads: YYMMDD and an optional 1-2 character lot code; empty = keep the module's
uci:sfp_eeprom.default.a0_br_nominal The bit rate the module tells the router (A0h byte 12, units of 100 Mbit/s): 1-255, factory (the stored value) or empty (follow the host lane)
uci:sfp_eeprom.default.write_protect 1 = the router cannot change what the module tells it (EEPROM write protection)
uci:sfp_eeprom.default.a0_source Who answers the router at EEPROM page A0h (the module's identity): auto (or empty) = the module's own check at start decides, chip = the module's own EEPROM chip (the emulated A0h off; ignored on a module known to have no chip), emulated = the emulated A0h (ignored on a module known to have its own chip); applied at once
uci:network.lct.device The LAN port of the local management interface (LCT); omcid puts the LCT ME on it
uci:gpon.onu.nSerial The GPON serial number the module registers with: 4 letters and 8 hex digits (HWTC1234ABCD) or 16 hex digits
uci:gpon.onu.ploam_password The PLOAM password the module registers with (10 bytes): as text (up to 10 printable characters) or as hex (20 hex digits), per ploam_password_fmt
uci:gpon.onu.ploam_password_fmt How ploam_password is written: text (or empty) or hex
uci:network.lct.ifname The older name of network.lct.device (a configuration from another firmware): read only when device is absent, its first word
uci:gpon.onu.uvlan The VLAN the router's untagged frames are sent on to the operator (0-4094), or u (they pass untagged): the service on that VLAN reaches the router untagged, the owner's choice; empty = as the OLT set up the router's port (the module never picks one)
uci:gpon.onu.tvlan VLAN translation pairs router:operator, comma separated, e.g. 2:41,3:43,4:u,5:44@5 (VLAN 0-4094, operator side also u, @0-8 a priority; at most 16 pairs); a pair R:V is the owner's choice for the service on operator VLAN V: the router gets it on VLAN R (V:V = tagged as the operator sends it)
uci:gpon.onu.mc_vlan How the router gets the TV (multicast): u = untagged, 0-4094 = on that VLAN (its channel requests go back to the OLT as it expects them); empty = as the OLT set it up
uci:gpon.onu.mcast_vlan The VLAN the router gets the operator's multicast (TV) on: A[@P] = every multicast VLAN as VLAN A (optional 802.1p priority P 0-7), A[@P]:M = the same, and the operator's multicast VLAN M admitted (router side first, as tvlan; VLAN 1-4094, e.g. 43@5:40); empty = as the OLT set it up
uci:gpon.onu.igmp_version IGMP version for multicast (1, 2 or 3); empty = follow the OLT
uci:gpon.onu.vlandebug 1 = config_onu and the monitor log the commands they run
uci:gpon.onu.disable_rx_los_status 1 = the LAN link stays up whatever the fibre does (the shipped default); remove the option to report loss of signal to the router (never 0)
uci:gpon.onu.ignore_rx_loss 1 = the driver ignores short PLOAM receive losses
uci:gpon.onu.o1_watchdog 1 = reboot when light is present but the ONU stays in O1 for about 2 minutes
uci:gpon.onu.lan_watchdog 1 = reboot when the driver finds the LAN upstream path stuck; 0 = only log it
uci:gpon.onu.lan_policer 1 = police what the LAN sends to the module itself at lan_policer_cir / lan_policer_cbs
uci:gpon.onu.lan_policer_cir The LAN policer's committed rate in the meter's units; empty = 8000000
uci:gpon.onu.lan_policer_cbs The LAN policer's burst size in the meter's units; empty = 240000
uci:gpon.onu.sn_power_cycling 1 = until the OLT assigns an ONU-ID, step the launch power full, -3 dB, -6 dB (discovery power stepping)
uci:gpon.onu.host_shaper 1 = limit what the OLT sends the module's own IP host (its management VLAN, DHCP, TR-069) to host_shaper_rate / host_shaper_burst; empty or 0 = no limit
uci:gpon.onu.host_shaper_rate The host path limit's rate in kbit/s; empty = 512
uci:gpon.onu.host_shaper_burst The host path limit's burst size in bytes; empty = 2048
uci:sfp_pins.los.pin The SoC GPIO that carries RX_LOS to the router (bank x 32 + offset); 255 = none
uci:sfp_pins.tx_disable.pin The SoC GPIO the router's TX_DISABLE arrives on (bank x 32 + offset); 255 = none
uci:gpon.ploam.ploam_timeout_1 The PLOAM ranging timer TO1 in milliseconds (gtc_cfg_set ploam_timeout_1) default=11000
uci:gpon.ploam.ploam_timeout_2 The PLOAM POPUP timer TO2 in milliseconds (gtc_cfg_set ploam_timeout_2) default=100
uci:gpon.ploam.rogue_msg_id_upstream_reset The PLOAM message id that resets the upstream of a rogue ONU (an 8-bit register field) default=255
uci:gpon.ploam.rogue_msg_repeat_upstream_reset How often that message must repeat: 1, 2 or 3 (gtc_cfg_set refuses any other value, and then sets nothing, the PLOAM password included) default=3
uci:gpon.ploam.rogue_msg_id_device_reset The PLOAM message id that resets a rogue ONU (an 8-bit register field) default=255
uci:gpon.ploam.rogue_msg_repeat_device_reset How often that message must repeat: 1, 2 or 3 (gtc_cfg_set refuses any other value, and then sets nothing, the PLOAM password included) default=3
uci:gpon.ploam.rogue_msg_enable 1 = the rogue-ONU reset messages are acted on default=0
uci:gpon.gtc.dlos_enable 1 = the downstream loss-of-signal detector is on (gtc_init dlos_enable) default=0
uci:gpon.gtc.dlos_inversion 1 = the downstream loss-of-signal input is inverted (gtc_init dlos_inversion) default=0
uci:gpon.gtc.dlos_window_size The downstream loss-of-signal window (gtc_init dlos_window_size) default=0
uci:gpon.gtc.dlos_trigger_threshold The downstream loss-of-signal trigger threshold (gtc_init dlos_trigger_threshold) default=0
uci:gpon.gtc.psm_mode The power saving mode handed to psm_cfg_set (0 = off) default=0
uci:gpon.gtc.laser_gap The laser gap (gtc_init laser_gap) default=0
uci:gpon.gtc.laser_offset The laser offset (gtc_init laser_offset) default=0
uci:gpon.gtc.laser_en_end_ext The laser enable end extension (gtc_init laser_en_end_ext) default=0
uci:gpon.gtc.laser_en_start_ext The laser enable start extension (gtc_init laser_en_start_ext) default=0
uci:gpon.ethernet.uni_port_enable0 1 = LAN port 0 is enabled at boot (gpe_init) default=1
uci:gpon.ethernet.uni_port_enable1 1 = LAN port 1 is enabled at boot (gpe_init) default=1
uci:gpon.ethernet.uni_port_enable2 1 = LAN port 2 is enabled at boot (gpe_init) default=1
uci:gpon.ethernet.uni_port_enable3 1 = LAN port 3 is enabled at boot (gpe_init) default=1
uci:gpon.gpe.num_pe How many of the GPE's packet engines run (gpe_init num_pe, 1-6; 6 shipped) default=6
uci:nmea.message.format The NMEA time message (gpe_tod_nmea_cfg_set format): 0 GPZDA, 1 GPZDG default=1
uci:nmea.message.time_offset The NMEA time offset (gpe_tod_nmea_cfg_set time_offset) default=19
uci:synce.ethernet.synce_mode The SyncE mode (lan_synce_cfg_set synce_mode; 255 = the default)
uci:synce.ethernet.sgmii_squelch_enable The SyncE SGMII squelch switch (lan_synce_cfg_set sgmii_squelch_enable)
uci:synce_pins.nGPIO_ExtPLL_LD.pin The SoC GPIO of the external PLL's lock-detect line (lan_synce_pin_cfg_set); -1 = none
uci:synce_pins.nGPIO_ExtPLL_CF.pin The SoC GPIO of the external PLL's control line (lan_synce_pin_cfg_set); -1 = none
uci:gpon.default.olt_type The OLT type the boot uses when the U-Boot environment names none
uci:sfp_eeprom.default.eeprom The EEPROM emulation's start mode at boot (1 = the shipped default)
uci:network.lct.ipaddr The LCT (local management) address, an IPv4 address, optionally with /prefix
uci:network.lct.netmask The LCT's netmask (IPv4)
uci:network.lct.gateway The LCT's gateway (IPv4)
uci:network.host.macaddr The MAC address of the interface toward the router (six hex pairs)
uci:network.lct.macaddr The LCT's MAC address (six hex pairs); the LAN port's MAC filter follows it
uci:network.lct.vlan 1 = the LCT is reached on VLAN vlan_id
uci:network.lct.vlan_id The LCT's VLAN id (1-4094), used when vlan is 1
uci:network.lct.proto netifd's protocol of the LCT (static by default)
uci:gpon.onu.asc 1 = the serial console (ASC0) is on at the next boot (U-Boot)
uci:gpon.onu.rebootdirect 1 = Save & Apply reboots the module once, after rebootwait seconds
uci:gpon.onu.rebootwait Seconds before the one-time reboot of rebootdirect
uci:gpon.goi.overwrite 1 = the next boot writes goivalue over the module's optic calibration (U-Boot goi_config)
uci:gpon.goi.goivalue The optic calibration text written when overwrite is 1
uci:gpon.onu.tryreboot 1 = reboot when the ONU stays out of O5 after the fibre is connected
uci:gpon.onu.totalrebootwait Checks before such a reboot
uci:gpon.onu.totalreboottry Reboot attempts before the monitor gives up
uci:gpon.onu.lct_restart_try 1 = restart the LCT port when both track IPs stop answering
uci:gpon.onu.total_lct_try LCT restart attempts
uci:gpon.onu.total_lct_wait Checks before an LCT restart
uci:gpon.onu.trackip1 An always-reachable LAN address the monitor pings (the router)
uci:gpon.onu.trackip2 A second always-reachable LAN address
uci:gpon.onu.disable_sigstatus 1 = the loss-of-signal check and the reset it can trigger are off
uci:gpon.onu.los_restore 1 = restore the default settings and reboot after 5 fibre losses within los_restore_window
uci:gpon.onu.los_restore_window Seconds of the loss-of-signal window (default 600)
uci:gpon.onu.cop_reboot 1 = reboot when the packet engine's COP check reports an error
uci:gpon.onu.fifo_overflow_action What the monitor does when omcid stops reading the ONU driver's event queue: restart omcid (the default), reboot, or only log it
uci:gpon.onu.enable_txstatus 1 = the monitor switches the laser back on when it finds it off
uci:gpon.onu.rebootlog 1 = keep a debug log in /root across automatic reboots
uci:gpon.onu.olt_fw_guard 1 (the default) = omcid's firmware guard is on: no flash write or env write from an OLT download; 0 = off
uci:gpon.ui.expert 1 = LuCI shows the Expert pages and fields
uci:pon_watch.main.enabled 1 = the logger runs
uci:pon_watch.main.collect_personal 1 = the logger's reports keep personal data (never the cloning credentials)
uci:omci_agent.main.enabled 1 = the agent API is on
uci:omci_agent.main.revert_after Seconds after which an agent's change is reverted unless confirmed (the default trial time)
uci:omci_agent.main.max_revert_after The longest trial time an agent may ask for, in seconds
uci:omci_agent.main.idle_off Seconds with no agent call after which the agent API switches itself off; 0 = never
uci:omci_agent.main.issue_url The https:// address of the issue page omng agent issue points the owner to; empty = none
uci:omci_agent.main.monitor 1 = the read-only monitoring key is on: an HTTP login that can read the telemetry snapshot and nothing else

[docs] every status document: what it holds, source, writer, cadence (fields: doc.NAME)
L: doc fields age=yes|no src | writer | cadence | what it holds. NAME (the first word) is the one name of a document: omng agent get doc:NAME reads it when src is a file under /var/run/omci-ng, and help doc.NAME lists its fields (legend below); another src = where it comes from (a command: omng agent inspect -- PROGRAM; the minute history: omng agent live). age=yes: the document carries updated_s (monotonic s when written) and pid (its envelope's, or a bare document's own), so get doc: answers age_s (seconds since written) and writer_running; age=no: both null.
cred_change 16 age=yes /var/run/omci-ng/cred_change.json | config_onu | once per boot (omcid's first start) | did a GPON credential change since the previous boot (booleans only, no value)
monitor 34 age=yes /var/run/omci-ng/monitor.json | monitor | 1 s tick, written on change; raw analog words at most every 5 s | the line watchdog: PLOAM state, LOS, laser TX check, reboot policy counters
sfp_i2c 143 age=yes /var/run/omci-ng/sfp_i2c.json | omci_ngd (its EEPROM module) | on host writes, saves, alarm changes; DDM at most every 5 s | the SFP EEPROM the router reads (SFF-8472 A0h/A2h): identity, DDM, thresholds, host reads/writes
omci_ngd 24 age=yes /var/run/omci-ng/ngd.json | omci_ngd | at most every 5 s, on change; also ubus call omci_ngd status | the status daemon's own view: the omcid it follows, the OLT's identity, the OMCI recording, its link to omcid's events
ngd_events 127 age=yes /var/run/omci-ng/events.json | omci_ngd | on a new ring entry at most every 5 s; counters within 60 s; also ubus call omci_ngd events | PLOAM / alarm / link / optic event rings of this boot (omng agent events reads them)
live 180 age=yes /var/run/omci-ng/live_now.json | omci_ngd (live sampler) | every second while a LuCI page polls; with none, the last such sample stays (its age: get doc:live sample_age_s) and the minute history is omng agent live | live samples: m["GROUP.METRIC"][] = a series, newest last
live_slow 150 age=yes omng agent live (ubus call omci_ngd live, watch false) | omci_ngd | one sample a minute, always; the newest 1440 (24 h) kept | the minute history of the live sampler (not a file): traffic, light, PON state, errors, alarms; omng agent live reads it
live_inv 22 age=yes /var/run/omci-ng/live_inv.json | omci_ngd | at start, then when it changed | what the live sampler can read (inventory)
qos_hw 91 age=yes omng qos_hw --json | omng qos_hw | on demand | queues, T-CONTs, GEM ports as programmed in the chip
vlan_hw 113 age=yes omng vlan_hw --json | omng vlan_hw | on demand | what the packet engine does to VLAN tags
slot_inspect 32 age=yes omng slot_inspect /dev/mtdN --json | omng slot_inspect | on demand | what a firmware slot holds
uboot_inspect 41 age=yes omng uboot_inspect --json | omng uboot_inspect | on demand | the boot loader: version, built-in vs in-use settings
mib 146 age=yes /var/run/omci-ng/mib.json | omci_mib --build | on demand (LuCI MIB page, the logger) | the whole MIB decoded with each ME's origin (omci_mib --json prints it)
qos_prov 86 age=yes omci_qos_prov --json | omci_qos_prov | on demand | QoS the OLT provisioned in OMCI
us_grant 58 age=yes omng us_grant --json | omng us_grant | on demand (measure during an upload) | upstream bandwidth the OLT really grants
mgmt_probe 35 age=yes omng mgmt_probe --json | omng mgmt_probe | on demand | does the management-VLAN IP host work
flash_health 78 age=yes omng flash_health --json | omng flash_health | on demand | the flash part, bit-rot, program/erase failures
flash_test 54 age=yes /var/run/omci-ng/flash_test.json | omng flash_test | while a test runs | a flash test of a free slot
flash_map 72 age=yes /var/run/omci-ng/flash_map.json | omng flash_map | while a job runs; omng flash_map show --json for the map | the flash layout and a running copy/backup job
service_map 173 age=yes /var/run/omci-ng/service_map.json | omcid | every compile: 1 s after an OLT write burst, on a uvlan/tvlan/mgmt_vlan/mc_vlan change; a service's traffic (multicast, or placed nowhere): its state at once, its counts at most once a minute (read every 10 s); also ubus call omcid services | the OLT's services decoded: GEM ports, T-CONTs, VLAN steps, whether each reaches the router
tv 143 age=yes /var/run/omci-ng/tv.json | omcid | on a compile or a join / leave (at most 1/s); counters every 60 s, every 10 s while read over ubus; none without multicast | the TV service: the OLT's set-up (source olt), the router's channels (router), the multicast core's counts (module), traffic (measured)
slot_verify 57 age=yes /var/run/omci-ng/slot_verify.SLOT.json | omng slot_verify | on demand (read with file:, the name has a dot) | a slot's image verified against its checksums
omcid 230 age=yes /var/run/omci-ng/omcid.json | omcid | at each start and after every MIB template load (start, OLT MIB reset) | omcid's configuration, MIB template and edits, identity presented, OLT identity, MIB state, re-registrations
omci_stats 97 age=yes /var/run/omci-ng/omci_stats.json | omcid | at most every 5 s while a counter moved | OMCI message counters, newest refusals, the set-up's refusal tally
olt_requests 106 age=yes /var/run/omci-ng/olt_requests.json | omcid | at start, at every ME 158 Set and software-download step | what the OLT asked for beyond the MIB: software download (blocked by the firmware guard), LOID check, remote control
olt_asked 44 age=yes /var/run/omci-ng/olt_asked.json | omcid | when an OLT request arrived, at most every 5 s; ubus call omcid olt_asked answers from memory | every OLT request since omcid's start, one row per class + action + answer (+ why refused); per class what the OLT reads, writes, tests
library 28 age=no /var/run/omci-ng/library.json | omcid | at each load of the persona library | the devices and stacks gpon.onu.persona / persona_stack may name, and the words a row option takes
unit_env 33 age=yes omng unit_env plan --json | omng unit_env | on demand; /etc/omci-ng/restore_report.json after a restore | the U-Boot env restore plan
unit_env_vars 6 age=yes omng unit_env plan --json | omng unit_env | on demand | per-variable rows of a unit_env plan
unit_env_reset 32 age=yes /var/run/omci-ng/unit_env_reset.json | omng unit_env reset | while a reset is planned or runs | a U-Boot env reset (one-way door uboot)
unit_env_envtest 32 age=yes /var/run/omci-ng/unit_env_envtest.json | omng unit_env envtest | while a test runs | a U-Boot env write test
unit_env_calgate 6 age=yes omng unit_env calgate --json | omng unit_env | on demand | the calibration gate
stick_id 57 age=yes omng stick_id --json | omng stick_id | on demand | which stick: board, flash, firmware images, boot loader
boot 15 age=yes /var/run/omci-ng/boot.json | config_onu boot | after every step of a start-up stage | the start-up's steps and results
assist 80 age=no omci_assist --json | omci_assist | computed on demand | the Connection assistant's diagnosis (codes: help assist)
agent 66 age=yes /var/run/omci-ng/agent.json | omng agent (write verbs) | after every journal change and at a boot with a journal | the agent API's experiment log
drops 94 age=yes /var/run/omci-ng/drops.json | omci_ngd | when a drop record changes, at most every 5 s (not while memory is low); a record closes 120 s after its last trigger | one frozen record per exit from O5 / host-link drop, 60 s before to 120 s after: PLOAM both ways, alarms, link, OMCI headers, 5-s and minute samples; the newest 4, kept apart from every ring
retired (no producer on this image; older reports only): engine model ngd_rules recipe
units by name suffix (int/number fields): _kbps=kbit/s _pps=packets/s _ps=0.001/s _hz=Hz _ms=ms _us=us _s=s _kb=KiB _bytes=B _pm=permille _permille=permille _c100=0.01C _x100=0.01 _nw=nW _mw=mW _uw=uW _dbm=dBm _ma=mA _v=V _c=C
fields legend: path type [class] [u=unit] [v=values] [m=meaning]. path: a.b = nested member, [] = list item, [N] = list of N, {} = any key of a map, ["k.x"] = a key that holds a dot (live's m["cpu.util_pm"]), a.<x|y>.b = one row for a.x.b and a.y.b (members alike in everything else). type: i int, n number, s string, b bool, x int|str, ? = may be null, o?/l? = the object/list may be null, o = a member as a whole (its note covers the fields below it), ->NAME = the object's fields are in help doc.defs under NAME. class (privacy): none = diagnostic, p personal (a report carries it only with the user's consent), s secret (credential: never leaves the module), own = the class its own row names (its `class` member, or `secret` true). unit: the name's suffix says it (the units line above); u= = another unit; neither = none (a count, an id, a code). A time point's clock (monotonic or epoch) is in its m= where known. A doc topic's second line: src = where to read it; key K = the fields are under member K of the envelope {schema, tool, version, pid, uptime_s, updated_s, K:{...}}; bare = they are the whole document.

[events] omng agent events: every kind and its fields
L: kind fields: meaning. Every event: t_ms (ms of this boot's monotonic clock, stored by its source: an event never changes), kind and wall (t_ms on the wall clock, UTC, through the clock of the reply: help exit clock); a source's own `kind` member is renamed type. cursor = "BOOT8.T_MS.K" (K = rank among same-time events; BOOT8.T_MS.0 = from moment T_MS). The rings keep their newest 32 entries (PLOAM messages 48 + 32 kept near state changes, optic 8), the OMCI recording its newest records: lost[] says, per kind, what its source no longer holds (dropped, from_t_ms).
boot: this boot (t_ms 0)
ploam state:i(0-7) previous:i(0-7) source:s(initial|event) driver_mono_ms:i?(ms): the PLOAM O-state timeline (help terms: ostate); entry of ngd_events timeline[] (help doc.ngd_events)
ploam_msg last_ms:i(ms) count:i dir:s id:i name:s onu_id:i? secret:b info:s ident:s? credential:o: a PLOAM message (help terms: ploam.down / ploam.up), from the 48-entry ring and the ones it pushed out near a state change; count / last_ms = a run of the same message; entry of ngd_events ploam[] (help doc.ngd_events)
alarm source:s(onu|optic) type:s(alarm|tx_fault|tx_disable_pin) code:i name:s set:b: entry of ngd_events alarms[] (help doc.ngd_events)
link type:s(link|lan_port_init|loop_detect|lan_tca|gpe_tca|bridge_tca|bridge_port_tca|gtc_tca|interval_end|gtc_status) port:i? index:i? old:i? new:i? speed:i? duplex:i?: entry of ngd_events link[] (help doc.ngd_events)
optic state:i name:s(boot|init|config|table_init|table_calc|nomode|reset|modechange|calibrate|run|measure|pll_error): entry of ngd_events optic_states[] (help doc.ngd_events)
drop id:i state:s(open|closed) trigger:s(o5_exit|host_link_down) from:i to:i port:i? exits:i link_drops:i last_trigger_ms:i(ms) start_ms:i(ms) end_ms:i(ms) closed_ms:i?(ms) restarted:b wall_off_ms:i(ms) clock_moved_ms:i(ms): a frozen drop record (one per exit from O5 or host-link drop, kept apart from every ring): its summary; the PLOAM messages, alarms, OMCI and samples of its window: get doc:drops; entry of drops records[] (help doc.drops)
mib_reset seq by: the OLT reset the MIB; seq = its record number in trace; by olt
mib_upload seq phase: the OLT started a MIB upload; phase begin
refused seq class inst action result class_name action_name result_name count: omcid answered with a result other than 0 (help terms: omci.action / omci.result); the same (class,action,result) within 2 s is one event with count
omcid_start pid start mib_loaded mib_error running: the running omcid's start (omcid.json start.mono_ms, stored once); running = still alive; an earlier omcid of this boot (start restart / respawn) is in lost[]
agent id record phase by note changes_n outcome verdict by_close why action rc doors_n: the agent API's own record: record experiment|action|run, phase started|joined|closed (experiment) or done (action, run); started: by note changes_n · joined: changes_n · closed: outcome verdict by_close why changes_n · done: action rc by note doors_n

[assist] the Connection assistant's codes: stages, findings, evidence, fixes, results
L: kind code level [stage] | text [| fix: KIND · TIER · RISK · LABEL · EFFECT (finding)]. Run omci_assist --json: stages[] {id,state,code,facts}, findings[] {id,code,severity,stage,facts,evidence[],fix,quiet}. stage levels: ok warn err wait unknown; finding severity err warn info; quiet true = the finding only explains how the module answers the OLT as the operator's own device would (omcid.persona, omcid.accepted, omci.other_refused when every refusal is harmless): no fault, nothing to do. A refusal line below with harmless=yes has no effect on the services. omci_assist apply ID = apply a finding's fix (a trial of its own: omci_assist undo ID); prefer it.
stage light.ok ok | Light from the OLT reaches the module.
stage light.none err | No light reaches the module.
stage light.low warn | The light from the fibre is weak.
stage light.high warn | The light from the fibre is stronger than the module is made for.
stage light.unknown unknown | The module cannot tell whether light arrives, because one of its status programs is not running.
stage reg.ok ok | The OLT accepted this module.
stage reg.wait_light wait | Registration can only start once light reaches the module.
stage reg.in_progress wait | The module is registering with the OLT.
stage reg.o1o2 err | The module receives light, but the OLT does not respond.
stage reg.no_id err | The OLT does not recognise this module's serial number.
stage reg.loid err | 2: The OLT refused this module's LOID.
stage reg.password err | The OLT refused this module's registration password.
stage reg.disabled err | The OLT has switched this module off.
stage reg.ranging err | The OLT started to register this module but did not finish.
stage reg.flap warn(atO5)/err | The connection to the OLT keeps dropping and coming back.
stage reg.reset_loop warn(atO5)/err | The OLT accepts this module, then keeps restarting its set-up.
stage reg.lost warn | The module briefly lost the OLT's signal and is reconnecting.
stage reg.unknown unknown | The module cannot tell whether the OLT accepted it, because one of its status programs is not running.
stage omci.ok ok | The OLT is communicating with this module.
stage omci.wait_reg wait | The OLT sends the configuration once the module is registered.
stage omci.in_progress wait | The operator is setting up this module.
stage omci.silent err | The module is registered, but the OLT sends it no configuration.
stage omci.stalled err | The OLT read this module's identity and then stopped.
stage omci.errors warn | The OLT requested some things this module could not do.
stage omci.unknown unknown | The module cannot tell what the OLT sends, because one of its status programs is not running.
stage svc.ok ok | The OLT provisioned an internet service on this module.
stage svc.wait_omci wait | The internet service is set up after the OLT has sent its configuration.
stage svc.none err | The operator has not set up an internet service on this module yet.
stage svc.not_delivered err | The OLT set up its services, but none of them reaches the router.
stage svc.partial warn | Some of the services the OLT set up do not reach the router.
stage svc.settings warn | The service is set up, but the module's own settings need attention.
stage svc.unclear warn | The OLT set up a service, but the module cannot tell yet whether it reaches the router.
stage svc.unknown unknown | The module cannot tell which services the OLT provisioned, because the service overview is not available.
stage traffic.ok ok | Traffic passes in both directions.
stage traffic.wait_service wait | Traffic can flow once the service is set up.
stage traffic.none err | No traffic passes yet.
stage traffic.down_only warn | Traffic arrives from the OLT, but nothing from the router is sent.
stage traffic.up_only warn | The router sends traffic, but nothing comes back from the OLT.
stage traffic.unknown unknown | no-sampler: The module cannot count the traffic, because its traffic counter is not running.
finding id.serial err registered | The OLT does not recognise this module's serial number. | ask nSerial · 2 · needs_info · fix.enter_serial · effect reboot
finding reg.power_stepping warn registered | The OLT may not receive this module at the power it requested. | uci sn_power_cycling=1 · 2 · launch_power · fix.sn_power_cycling · live · counts_attempts false; none when on
finding id.loid err registered | 2: The OLT does not recognise this module's LOID. | 2: ask omci_loid · 2 · needs_info · fix.enter_loid · reregister — 3: ask omci_lpwd · fix.enter_loid_password · reregister — 4: none
finding id.password err registered | The OLT rejected the registration password. | ask ploam_password · 2 · needs_info · fix.enter_password · reboot
finding id.olt_checks_identity err omci | The OLT probably accepts only the make and model of the operator's own device. | ask vendor_id,equipment_id,ont_version,omcid_version · device_fields: persona,omcid_version2 — taken with the asked values, never asked: persona = a device of the library. W1232: a device named there FILLS NOTHING — a label field left EMPTY is not written and not required, because an empty label option presents that device's own value; a typed value is written as the owner's own. persona empty or auto names no device: vendor_id, equipment_id and ont_version stay required. Each value is judged by THE option validator; a required value not typed is needs-values · 2 · needs_info · fix.enter_identity · omcid_restart
finding id.not_applied warn omci | The OLT received a different identity than the configured one. | none
finding me.unknown_class warn omci | (other:) The module answered "unknown item" to a request of the OLT. | none
finding me.unknown_instance warn omci | The OLT expects the Ethernet port in a different place on this module. | uci pon_slot=N · 2 · reconnects · fix.set_slot · omcid_restart
finding me.ip_hosts info omci | The OLT provisions more internet connections on this module than it offers. | uci ip_hosts=N · 2 · reconnects · fix.set_ip_hosts · reregister
finding me.uni_type warn service | The OLT expects a different kind of port on this module. | uci uni_type · 2 · reconnects · fix.set_uni_type · reregister
finding omci.reset_loop warn omci | The OLT keeps restarting this module's set-up because it rejects one of its answers. | none
finding omci.remedy warn omci | The module knows a change that may stop this. | trial · 2 · reconnects · fix.try_remedy · effect reregister
finding omci.other_refused info omci | (harmless:) The module refused %d request(s) the services do not use. | none
finding id.host_serial info registered | The router wrote a serial number into the module that the module cannot use. | none
finding us.header_clip info registered | The OLT requested a longer upstream burst preamble than this module sends. | none
finding ploam.alloc_reorder info registered | The OLT re-registered this module and set up its upstream channels in a different order. | none
finding reg.ranging_loop info registered | The OLT keeps starting this module's registration without completing it. | none
finding mgmt.vlan_local info service | The management VLAN stays on the module. | none
finding svc.not_delivered_one warn service | A service the OLT set up does not reach the router. | none
finding svc.conflict warn service | One of the local VLAN settings cannot be applied to the OLT's services. | none
finding svc.vlans_passed info service | The operator's VLAN(s) %s reach(es) the router tagged, as they are. | none
finding svc.absent_uni_duplicate info service | The OLT also set up a service / %d services for an Ethernet port this module does not have. | none
finding mc.tv info, service | a multicast service the map calls delivered yes — STRUCTURAL: its set-up can reach the router — whose frames have NOT been seen reaching it. | none
finding mgmt.not_delivered warn service | The management VLAN you set does not reach the module. | none
finding omcid.not_answering warn omci | omcid does not answer. | none
finding omcid.persona info omci | The module presents itself to the OLT as %s. | none
finding omcid.accepted info omci | The module keeps %d setting(s) of the OLT as sent. | none
finding omcid.refused warn omci | The module could not carry out %d request(s) from the OLT. | none
finding router.advice info service | The router needs settings of its own on this line. | none
finding fw.push_blocked info omci | The operator tried to install its own software on this module. | none
finding fw.guard_off warn omci | Protection against operator software updates is switched off. | uci olt_fw_guard=1 · 0 · safe · fix.guard_on · live
finding olt.remote_control warn omci | The OLT tried to take remote control of this module. | none
evidence ev.sn_no_id - | The module announced its serial number, but the OLT never assigned it a connection number.
evidence ev.loid_verdict - | The OLT checked the LOID and reported that it does not know it.
evidence ev.password_then_stop - | The OLT requested the password, then deregistered the module immediately after the response.
evidence ev.stall - | The OLT stopped sending configuration and has been silent for over a minute.
evidence ev.identity_reads - | Just before it stopped, it read this module's make, model and software version.
evidence ev.no_recording - | No recording of the messages is available, so this is a likely cause, not a certain one.
evidence ev.identity_sent - | <what>: the OLT read "%s", and the configured value is "%s".
evidence ev.unknown_me - | The module answered "unknown item" %d time(s).
evidence ev.reset_loop - | The OLT restarted the set-up %d times in the last %d minutes.
evidence ev.reset_trigger - | It came right before %d of the recorded restarts.
evidence ev.remedy - | A recorded line shows it working.
evidence ev.reset_resent - | The OLT sent that request %d times before giving up.
evidence ev.unknown_instance - | The module answered "unknown port" to requests for slot %d.
evidence ev.ip_hosts - | The module answered "unknown" to %d requests for another internet connection.
evidence ev.veip_pointer - | The module refused VLAN settings for a virtual port in slot %d (no such port here).
evidence ev.veip_pointer_stored - | The module kept, without applying, VLAN settings for a virtual port in slot %d (no such port here).
evidence ev.unknown_instance_stored - | The module kept, without applying, settings for a port in slot %d (no such port here).
evidence ev.services_lost - | %d service(s) the OLT set up there do(es) not reach the router.
evidence ev.other_refused - | one refused class by its item NUMBER (not its G.988 name — jargon) and a plain kind, counted reads vs set-ups: A performance-monitoring counter (item %d) / Item %d / An item this module uses for something else (item %d): the module refused %d read(s) [and %d set-up request(s)].
evidence ev.host_serial - | The serial number the router wrote is not 4 characters followed by 8 hex digits.
evidence ev.ranging_loop - | Registration started and stopped %d times in the last %d seconds.
evidence ev.header_clip - | The OLT requested a %d-bit upstream burst preamble; the limit is 1024.
evidence ev.alloc_reorder - | The OLT re-sent %d upstream channels in a new order after a reconnection.
evidence ev.uni_pointer - | The OLT set up its service on a virtual port (as a router-type device has).
evidence ev.service_traffic - | Traffic passes both ways on this service (%d kbit/s down, %d up).
evidence ev.service_map - | Its data travels on %d channel(s) from the OLT.
evidence ev.guard_blocked - | <kind text> — [N times, last ]<age>.
evidence ev.omcid_no_answer - | omcid gave no answer within 1.5 seconds.
evidence ev.guard_setting - | The protection setting is off.
evidence ev.mgmt_local - | A management VLAN is set, so the module keeps it and does not pass it to the LAN.
evidence ev.remote_control - | "The OLT tried to <X>[ (N times)]." X: run commands on this module (ONU remote debug, ME 158) · reset this module to factory defaults (ME 245, on HSGQ equipment) · open a command line on this module (Huawei's transparent channel, ME 65437) · reach a remote-control entry (ME <class>).
label fix.enter_serial - | Enter the serial number of the operator's device
label fix.sn_power_cycling - | Try full and lower power in turn
label fix.enter_loid - | Enter the LOID
label fix.enter_loid_password - | Enter the LOID password
label fix.enter_password - | Enter the registration password
label fix.enter_identity - | Enter the details of the operator's device
label fix.set_slot - | Number the port as slot %d
label fix.set_ip_hosts - | Offer %d connections
label fix.set_uni_type - | Switch to the virtual port type (VEIP) / Switch to the Ethernet port type (PPTP)
label fix.guard_on - | Switch the protection back on
label fix.try_remedy - | Try the change
label fix.none - | (no button)
risk safe 0 | Safe (only this module)
risk needs_info 2,kindask | Needs information from you
risk reconnects 2,kinduci | Visible to the OLT — the module re-registers
risk launch_power 2,namedbythefix(reg.power_stepping) | Visible to the OLT — the module's launch power changes
result applied ok=yes | the fix is in place (committed and announced)
result undone ok=yes | restored exactly
result unchanged ok=yes | an ask fix whose EVERY value equals the one the unit holds (a serial number entered again; the PLOAM password compared in the unit's notation): nothing is written, recorded or counted as an attempt (nothing reaches the OLT) — changes [], effect null. Also when that ask is applied already (it stays applied; its undo is unchanged); a value that differs while it is applied is still already-applied (W_sn_same)
result bad-id ok=no | not a finding id (a–z 0–9 _ . -, at most 44)
result busy ok=no | another assistant action holds the lock
result unknown-id ok=no | no current finding has this id
result no-fix ok=no | the finding has nothing to apply
result needs-values ok=no | an ask fix without a value for each field (ask lists them)
result bad-value ok=no | a value the module's option validator refuses — the ONE registry (config_onu key_check, gpon_keys.c gk_check), which LuCI's fields read too (option names it, error is its reason); also a bad device_fields value of fix.enter_identity (persona: not a device of the installed library)
result already-applied ok=no | undo first
result attempt-limit ok=no | a tier-2 fix needs the owner's confirmation (i_understand) under the attempt rule, limit says which part: refused — 2 re-registrations within 24 h whose 10-min window ended with no acceptance and at least one real rejection (a Deactivate_ONU-ID / Disable_Serial_Number after our Password, the LOID verdict 2-4, or O7 — not being admitted yet is no rejection); accepted — 4 re-registrations within 24 h that were not refused (an O5 held 60 s with the OLT's OMCI at any point of the window, also after rejections; not judged yet; or neither); cooldown — the previous re-registration's outcome is not known yet and it is less than 10 min old (retry_in_s: the seconds left). attempts_24h = all of them
result trial ok=yes | a remedy trial started (experiment, revert_in_s)
result trial-open ok=no | another trial is open
result trial-failed ok=no | the trial was refused or failed (error)
result no-trials ok=no | no trial mechanism installed
result write-failed ok=no | a file could not be written; nothing is left half-done
result not-applied ok=no | undo of a fix that is not applied
result changed-since ok=no | undo refused: the user changed an option since (options); force restores anyway
result bad-fix ok=no | a defect in the assistant itself
result internal ok=no | a defect in the assistant itself (also: the option validator could not run)
refusal identity harmless=yes | The OLT requested this module's identity, and the module refused.
refusal no_port harmless=yes | The module refused a filter for a port its services do not use.
refusal vendor_probe harmless=yes | The module refused a query for an item of the OLT maker's own devices.
refusal uni_probe harmless=yes | The module refused a query for a port its services do not use in its current port mode.
refusal pm harmless=yes | The module refused a performance counter the services do not use.
refusal maker_refuses harmless=yes | The device this module answers as does not have this item either, so this has no effect.
refusal outside harmless=yes | The OLT requested something that is not part of its services on this module.
refusal other harmless=no | The module refused this request.

[diagnose] symptom -> what to read -> what it means (analysis order: light, registration, OMCI, services, traffic)
L: sym symptom | read (commands) | meaning / next
sym no light, weak light | state (pon.los, pon.rx_dbm); get doc:monitor; get doc:sfp_i2c (ddm) | los true / rx_dbm < -27: fibre, connector, splitter; > -8: too strong (attenuator). Assistant: light.*
sym internet dropped (now or hours ago) | get doc:drops first (records[]: every O5 exit / host-link drop of this boot, the newest 4, 60 s before to 120 s after; mono_ms + UTC wall); then state (pon.o5_losses, since_s), events --kinds ploam,ploam_msg,alarm,link --since BOOT8.T_MS.0 (T a minute before; each event has its wall time) and live --from-ms T (traffic, light, alarms by the minute) | a Deactivate_ONU-ID to our onu_id right before the exit and no alarm = the OLT deactivated the module; Assign_ONU-ID target=other in the same seconds = it re-ranged other ONUs too (OLT / PON side); LOS / rx_power_low first = light lost (the line); no record and O5 steady while traffic falls = beyond the PON (the router or the operator's network)
sym stuck O1-O2 | events --kinds ploam | light but no OLT answer: wrong port / no OLT laser; reg.o1o2
sym stuck O3, no ONU-ID | get uci:gpon.onu, get env:nSerial; events --kinds ploam,ploam_msg | the OLT does not know the serial: gpon.onu.nSerial = the operator's device's; reg.no_id / id.serial
sym Deactivate after password | events --kinds ploam_msg (Request_Password then Deactivate_ONU-ID / Disable_Serial_Number) | wrong PLOAM password (gpon.onu.ploam_password, ploam_password_fmt); id.password
sym LOID refused | get doc:olt_requests (logical_id_check); inspect -- omci_assist --json | gpon.onu.omci_loid / omci_lpwd; id.loid
sym O5 <-> O6/O2 cycling | events --kinds ploam,ploam_msg,alarm; state pon.o5_losses; live (light, errors by the minute) | light level and alarms first, then identity; reg.flap
sym O7 | events --kinds ploam,ploam_msg | the OLT disabled the serial: reg.disabled
sym MIB-reset loop (>= 3 OLT MIB resets in 10 min) | events --kinds mib_reset,refused; get doc:olt_asked (after.reset); trace | omci.reset_loop names what the OLT checks after its last write (trigger, check[]); the identity reads before every reset open any set-up
rule remedies: omci_assist --json remedies, from the closed table /usr/share/omci-ng/assist/remedies.json (none active as shipped): omci.remedy_<row> only on a failing line; its remedy.changes are try uci: changes
sym OMCI stops after identity reads (ONU-G 256, ONU2-G 257, software image 7) | trace --last 50 | the OLT rejects the identity: gpon.onu.vendor_id / equipment_id / ont_version / omcid_version of the operator's device; id.olt_checks_identity
sym what the OLT sees of the module, which ONT it answers as | get profile:; get doc:library; inspect -- profile export | name null = no stock ONT in force (the serial maker's stack answers alone); base.by owner|identity = who chose it; base.identity_match false = the base is not the device the configured vendor / equipment ID name: the OLT may refuse the module; evidence.match provisional = unproven on a line; presented[] from module = the module's own value reaches the OLT; changes[] state refused|unused = an owner's option not in force (why). Another base, or one value: help profile
sym refused answers | get doc:olt_asked; events --kinds refused; get doc:omci_stats | result 4 unknown ME / 5 unknown instance the OLT received: the profile in force answers so (doc:omcid persona.facts[] refusals / known_classes, accept strict), or a full store; other requests are answered done or as present and listed in doc:omcid persona.accepted[] (result = what omcid would have answered, never sent). Layout (pon_slot, uni_type, ip_hosts) matters only where a stored request costs a service: assistant me.unknown_instance, me.uni_type
sym what did the OLT ask, how was it answered | get doc:olt_asked | asked[]: answer + why per class/action; after.retried / after.reset = what the OLT insists on; expects[]: attributes it reads / writes
sym services set up, no traffic | state services.list (per service: delivered, why, its VLAN pairs and GEM ports); get doc:service_map (purpose, decision, reason, router, delivery, the filters); get me:171 (ext VLAN); inspect -- vlan_hw; inspect -- qos_hw | a service not delivered: its reason / why; the router expects another VLAN: the delivery choice below; local.untag / local.tvlan placed false or local.refused[]: an owner setting that cannot be applied (its reason code / why); svc.*
sym a service reaches the router the wrong way (tagged / untagged / another VLAN) | get doc:service_map (services[].delivery: choice tagged|untagged|vlan|any|none, by engine|owner, olt_vid; router.vid) | the owner's choice per service (LuCI GPON > Connection, the service's Change...) is two existing options keyed on delivery.olt_vid = V: untagged = try uci:gpon.onu.uvlan=V · tagged as the operator sends it = a pair V:V in uci:gpon.onu.tvlan · router VLAN R = a pair R:V · automatic (as the OLT set up the router's port) = neither names V (remove V's pair; clear uvlan if it is V). Keep the other tvlan pairs; uvlan names ONE service; R must not carry another service (router.vid, a pair's router side). olt_vid null = not choosable. Effect live (omcid recompiles, no re-registration); the trial's verdict watches the router's DHCP / PPPoE requests (service_check)
sym a VLAN ends at the module, not the router (voice, management) | get doc:service_map (services[].ip_host, reason module_ip_host) | a VLAN the OLT ends at the module's own IP host also goes to the router, unless ip_host.kept: mgmt_vlan (the owner's gpon.onu.mgmt_vlan keeps it: clear that to give it to the router), olt_address (the OLT configured the address itself: the operator reaches the module there), two_services, router_filter, other_bridge. needs_phone = the operator's SIP voice: no phone port on the module
sym TV does not play | get doc:tv (services[] the OLT's TV set-up, watching.groups[] the router's joins — tv false + not_tv link_local|protocol|outside_list = the router's own IPv6 / discovery groups or outside the OLT's list, not TV; watching.channels = the TV ones —, traffic measured, igmp counts; rates there are B/s, x 8 / 10^6 = Mbit/s) | present false = no TV set up; a channel but traffic.forwarded flat = stopped at the module; no channel = the router asked for none, or igmp.refused / rate_dropped; igmp.malformed_why says what the module could not take, igmp.failed_why the step a join stopped at, igmp.outside_table = joins outside the OLT's channel table (sent on, never opened to the router), igmp.own = its own frames (not a fault)
sym the router's untagged frames go nowhere / to the wrong service | get doc:service_map (untagged{source,olt_vid,why}) | never picked by the module: source olt = the OLT's own handling of the router's port (ME 171 rows, ME 78, or its VLAN filter: one admitting only VLAN V tagged drops untagged frames, as the operator's device does); none = nothing set there (frames cross unchanged); owner = uvlan. Fix: the router sends what the OLT expects (VLAN V tagged), or uvlan=V
sym several VLANs fighting / no IP on the management VLAN | inspect -- omci_assist --json; get me:134 (IP host); inspect -- mgmt_probe --json | gpon.onu.mgmt_vlan, ip_hosts; mgmt.*
sym slow upload | inspect -- us_grant during an upload | load capped = the OLT's grant, not the module
sym operator pushed firmware | get doc:olt_requests (sw_download) | blocked by the firmware guard (gpon.onu.olt_fw_guard); fw.*
sym module rebooted | get doc:boot; inspect -- logread; get env:rebootcause | monitor policy (gpon.onu.tryreboot ...) or watchdog
sym memory short, a program missing or restarting | state memory.avail_kb; get proc: (every process: rss_kb, age_s, cmd); live --metrics mem. (the day by the minute); get service:NAME | a small age_s beside the uptime = it restarted (why: inspect -- logread -e NAME); the largest rss_kb holds the memory; avail_kb under 16416 = the logger deletes its history to give memory back; under 9104 = where a burst of work (LuCI pages, big reads at once) has ended in a watchdog reset: read less at a time
sym omcid down / crash loop | get service:omcid (procd's view); get proc:omcid (age_s); state omcid; inspect -- logread -e omcid | revert the last change; omcid.not_answering
rule reads that change the driver (alarm latches, queues) need --read-clears: they steal an alarm from omcid. Avoid.
rule a report reader's guide (patterns seen on real lines): /usr/share/pon_watch/README.md sections 7 (order), 9 (patterns), 10 (assistant)

[issue] drafting a GitHub issue for the firmware's maintainers (omng agent issue)
L: k v
when a bug the module cannot fix (after the diagnosis and your trials), or a feature the user wants
first search the existing issues (the page in submit.url, or the project's repository) for the same symptom; add to one rather than filing a twin
symptom --symptom = the user's own words; do not put a serial, password, LOID, MAC or address in it
body the user's words, firmware, module, line state, the OLT's vendor / equipment / version, the assistant's stages + finding codes, the Service Map (counts, services not delivered + why), every experiment of this boot + the last N (old -> new only for options that hold no identity), what is still wrong
attach a bug attaches /tmp/pon_report.tgz only when the logger packed it WITHOUT personal data (attach null + attach_note otherwise: never offer a report with personal data for a public page); the draft names its size and SHA-256 (attach.sha256): the logger re-packs every few minutes, so have the user attach the file right after the draft — the maintainer matches the two by the digest
submit omci_agent.main.issue_url set: submit.url = its new-issue form; the USER opens it, pastes the body, drags the report file in (GitHub takes files only through its web form). Empty (the default): send the text and the file to whoever gave the user this firmware
who the USER submits. You only through the user's own gh, with the user's explicit OK for that issue; the module never posts and holds no GitHub credential

[http] the same API over HTTP (no ssh): login, call, methods, the error codes you meet
L: step | request
login | POST http://MODULE/ubus {"jsonrpc":"2.0","id":1,"method":"call","params":["00000000000000000000000000000000","session","login",{"username":"omci-agent","password":"PASSWORD"}]} ; PASSWORD = the 32-hex token in the user's copy-paste text (never ask for the root password); result[1].ubus_rpc_session = TOKEN
login.scope the omci-agent login reaches only the omci.agent methods below, no other object; it exists while agent access is on: switching off (or omci_agent.main.idle_off s with no call; default 86400) removes it and ends its sessions. A session ends after 300 s without a call (pass "timeout":S in the login for longer): log in again
login.fail a wrong password = result [6] (permission denied), no delay or lockout; ask the user for the current text (switching off and on makes a new token)
call | {"jsonrpc":"2.0","id":2,"method":"call","params":["TOKEN","omci.agent","METHOD",{"args":["WORD",...],"stdin":"TEXT"}]} ; args = the command line's words after the verb; reply result[1] = the verb's --json object + rc
read | every read is a method: state events trace get history status help, and the read-only programs of help inspect through inspect {"args":["--","PROGRAM","ARG",...]} (e.g. ["--","omci_assist","--json"], ["--","logread","-e","omcid"]); never run for a read (run is a write: recorded, door-scanned)
example | curl -s http://MODULE/ubus -d '{"jsonrpc":"2.0","id":2,"method":"call","params":["TOKEN","omci.agent","state",{}]}'
bound | a reply is at most 512 KiB and a call 30 s: what a larger answer, a longer read or a longer write gets is help exit (json.http); keep events / trace --wait and inspect --timeout <= 25; a call never holds rpcd (it is deferred: other calls, LuCI's too, are served meanwhile); args: <= 64 strings, <= 4096 bytes each
off | API off: every method but help and status answers rc 5 code off
list | the JSON-RPC "list" method answers {} for this login (it is not granted object listing): the methods are the ones below
codes JSON-RPC error (no result): -32700 parse error (malformed JSON, or params not [TOKEN,OBJECT,METHOD,{ARGS}] — a missing TOKEN is this) · -32600 invalid request · -32601 method not found (the jsonrpc method: call / list only) · -32602 invalid parameters (the 4th param not an object) · -32000 object not found · -32002 access denied (a wrong or expired TOKEN, a method this login may not call, or a method that does not exist) · -32003 timed out
codes result [N] with no object (ubus status, before the API saw the call): 2 invalid argument (args not a list of strings, stdin not a string, or a parameter other than args / stdin) · 3 method not found · 4 not found · 6 permission denied (login) · 7 timeout. result [0, {...}] = the API answered: read its ok / code / rc (help exit)
methods read (this login): help status state events trace live get history report issue inspect wait telemetry
methods write (this login; recorded): try confirm revert extend do run
method VERB params {args:[WORD...] (<= 64 strings), stdin?:TEXT}: runs omng agent VERB --json WORD... ; reply = its --json object + rc

[monitor] the read-only monitoring key (Home Assistant, Prometheus): switch, login, the one call, examples
L: k v
what a second HTTP login, user omci-monitor, for a monitoring tool: it may call ONE method, omci.monitor telemetry (read only, help verbs: telemetry); no write, no other object, no uci, no file; reachable from the router side only, like the rest of the API (help about: reach). There is no login-free endpoint
switch the owner's: LuCI PON Logger page, or ssh: omng agent monitor_key on (prints the key); off = the login, the key and its sessions removed; rotate = a new key (the old one stops at once); the same: uci set omci_agent.main.monitor=1 (0 = off); uci commit omci_agent; /etc/init.d/omci_agent reload. Independent of agent access (it works while that is off); never switched through the HTTP door: do not switch it on for the user, tell them how
key the login's password: 32 hex digits (omng agent monitor_key token over ssh; the LuCI page shows it)
login POST http://MODULE/ubus {"jsonrpc":"2.0","id":1,"method":"call","params":["00000000000000000000000000000000","session","login",{"username":"omci-monitor","password":"KEY","timeout":3600}]} -> result[1].ubus_rpc_session = SID; a session ends after "timeout" s with no call (default 300) and at a reboot: log in again when a call answers access denied (-32002)
call POST http://MODULE/ubus {"jsonrpc":"2.0","id":2,"method":"call","params":["SID","omci.monitor","telemetry",{}]} -> result[1] = the snapshot
curl S=$(curl -s http://MODULE/ubus -d '{"jsonrpc":"2.0","id":1,"method":"call","params":["00000000000000000000000000000000","session","login",{"username":"omci-monitor","password":"KEY"}]}' | sed -n 's/.*"ubus_rpc_session": *"\([0-9a-f]*\)".*/\1/p'); curl -s http://MODULE/ubus -d '{"jsonrpc":"2.0","id":2,"method":"call","params":["'"$S"'","omci.monitor","telemetry",{}]}'
homeassistant a REST sensor sends one fixed request and cannot log in first: use a command_line sensor whose command is the curl line (scan_interval 60), value_template "{{ value_json.result[1].optic.rx_dbm }}", json_attributes_path "$.result[1]", json_attributes [unit, pon, optic, link, errors, services, omcid, persona]; each counter of errors then a template sensor with state_class total_increasing (state "{{ (state_attr('sensor.gpon_receive_power', 'errors') or {}).get('bip') }}"); a REST sensor works with a SID logged in with "timeout":86400 and polled more often than that, until the module reboots
prometheus the module has no scrape endpoint: run the curl line on the Prometheus side (json_exporter, or a textfile-collector script); gauges: pon.state, optic.rx_dbm, optic.tx_dbm, optic.laser_temp_c, unit.die_temp_c, unit.uptime_s, services.delivered, minute.m.*; counters: errors.* (rate() / increase() handle the reset at a reboot)
version telemetry_version (2): members are only ever added, never renamed or removed; it moves with each addition. A member the module cannot read now is null, never absent
fields.unit revision (the firmware revision) · build_date (when it was built) · uptime_s (s since the MODULE booted: the kernel's clock, not a daemon's) · boot (8 hex digits: changes at every reboot) · die_temp_c (the SoC's own temperature, C, newest minute sample) · serial_vendor (the 4-letter vendor code of the GPON serial in use, e.g. HWTC; the rest of the serial is never given)
fields.pon state (0-7; 5 = registered: O5) state_name o5 previous since_s (s in this state) los (true = no light)
fields.optic rx_dbm tx_dbm (dBm) · temp_c (C) vcc_v (V) bias_ma (mA): the SFP EEPROM's readings, what the router reads too · laser_on · laser_temp_c (the laser's temperature as the optics driver reads it, C, newest minute sample; temp_c is the same sensor through the EEPROM's calibration)
fields.errors the downstream error counters as TOTALS since the module booted (the driver's own counters: the hardware's, extended past their wrap): bip (BIP-8 errors: bit errors in the downstream frames) · hec_corrected (GEM headers with a corrected error) · hec_uncorrected (GEM frames dropped for an uncorrectable header) · fec_corrected_bytes (bytes the FEC corrected) · fec_corrected_codewords (FEC codewords that had errors, all corrected) · fec_uncorrectable_codewords (FEC codewords with errors it could not correct: lost data); FEC counts only while the OLT sends FEC. boot = unit.boot; t_ms / wall / age_s = when the driver was last read (every 5 s)
errors.reset the totals never go down while boot stays the same; when boot changes (a reboot) they start again from 0. Never sum minute.m's gtc.*_ps rates into a counter: those are rates in thousandths per second, and a missed poll loses their errors
fields.link up speed_mbps (the router link) · minute = omci_ngd's newest minute sample: traffic (uni.rx_kbps, uni.tx_kbps, gem.N.*), error rates (gtc.bip_ps, gtc.fec_*: thousandths of an event per second), alarms, CPU, memory (help doc.live_slow)
fields.rest services provisioned internet delivered list[]; omcid mib_resets_olt reregistrations olt_vendor (the OLT's 4-letter vendor code) olt_version olt_equipment_id (as the OLT sent them; null until it does); persona device label chosen_by stack
never on this login: the GPON serial, the PLOAM password, the LOID pair, a MAC address, the calibration
poll once a minute is enough (minute is a one-minute sample; the error totals keep counting between polls); a call runs one short program on the module

[files] where things are on the module
L: path what
/etc/omci-ng/agent/open.json the open experiment: every change's OLD and NEW value in clear, state, deadline (flash)
/etc/omci-ng/agent/history.jsonl one line per closed experiment / action / command (no credential value; rotated at 16 KiB)
/etc/omci-ng/agent/old a confirmed experiment's record (revert EID restores it); oldest pruned past 32 KiB
/var/run/omci-ng/agent.json the experiment log as a status document (help doc.agent)
/usr/share/omci-ng/agent/GUIDE.md this reference
/etc/omci-ng/assistant.state the re-registration attempts of the last 24 h, shared with the Connection assistant
/usr/share/pon_watch/README.md how to read a logger report
/etc/config/omci_agent the API switch (main.enabled, OFF by default), main.idle_off (s with no call before it switches itself off; 0 never), main.revert_after, main.max_revert_after, main.issue_url (where a drafted issue goes: help issue), main.monitor (the read-only monitoring key: 0 off, the default; help monitor)
/etc/omci_agent.token the HTTP login's token (0600; line 1): only while the API is on; never in a report, a log or a backup
/etc/omci_monitor.token the monitoring key (0600; line 1): only while main.monitor is 1 (help monitor)
/etc/config/rpcd section omci_agent: the HTTP login (user omci-agent, the token's crypt hash, ACL group omci-agent-token); section omci_monitor: the monitoring login (user omci-monitor, ACL group omci-monitor-token: read omci.monitor telemetry, nothing else)
/etc/config/gpon the GPON settings (help keys)
/etc/config/sfp_eeprom the EEPROM identity the router reads
/var/run/omci-ng/ status documents (help docs) + omci.log (the OMCI recording: omng omci_trace)
/var/run/pon_watch.json the logger's state (pid, pack_seq, pack_up, pack_agent)
/tmp/pon_report.tgz the logger's report (omng agent report)
/usr/share/omci-ng/status_schema_v1.json the documents' schema (types, privacy classes)
/etc/mibs/ MIB templates omcid loads (gpon.onu.mib_file)

[terms] GPON / G.988 terms: O-states, PLOAM messages, OMCI actions and results, optic states
L: kind id name [meaning]
ostate 1 O1 initial: waiting for downstream sync
ostate 2 O2 standby: synced, waiting for Upstream_Overhead
ostate 3 O3 serial number: answering the OLT's serial-number requests, waiting for Assign_ONU-ID
ostate 4 O4 ranging: ONU-ID assigned, being ranged
ostate 5 O5 operation: registered and working
ostate 6 O6 intermittent loss (POPUP): downstream lost, waiting to resume
ostate 7 O7 emergency stop: the OLT disabled this ONU (Disable_Serial_Number)
ostate 0 O0 driver initial / unknown
ploam.down 1=Upstream_Overhead 2=Serial_Number_Mask 3=Assign_ONU-ID 4=Ranging_Time 5=Deactivate_ONU-ID 6=Disable_Serial_Number 7=Configure_VP/VC 8=Encrypted_Port-ID 9=Request_Password 10=Assign_Alloc-ID 11=No_Message 12=POPUP 13=Request_Key 14=Configure_Port-ID 15=Physical_Equipment_Error 16=Change_Power_Level 17=PST 18=BER_Interval 19=Key_Switching_Time 20=Extended_Burst_Length 21=PON-ID 22=Swift_POPUP 23=Ranging_Adjustment
ploam.up 1=Serial_Number_ONU 2=Password 3=Dying_Gasp 4=No_Message 5=Encryption_Key 6=Physical_Equipment_Error 7=PST 8=REI 9=Acknowledge
optic.state 0=boot 1=init 2=config 3=table_init 4=table_calc 5=nomode 6=reset 7=modechange 8=calibrate 9=run 10=measure 11=pll_error
omci.action 4=Create 6=Delete 8=Set 9=Get 11=Get_all_alarms 12=Get_all_alarms_next 13=MIB_upload 14=MIB_upload_next 15=MIB_reset 16=Alarm 17=Attribute_value_change 18=Test 19=Start_software_download 20=Download_section 21=End_software_download 22=Activate_software 23=Commit_software 24=Synchronize_time 25=Reboot 26=Get_next 27=Test_result 28=Get_current_data 29=Set_table
omci.result 0=success 1=processing_error 2=not_supported 3=parameter_error 4=unknown_ME 5=unknown_ME_instance 6=device_busy 7=instance_exists 9=attribute(s)_failed_or_unknown
term ONU/ONT the module; OLT the operator's head-end; ME managed entity (class.instance, attributes 1-16); MIB all MEs; GEM port = a traffic flow id; T-CONT = an upstream bandwidth container (Alloc-ID); OMCC version gpon.onu.omcc_version; VEIP virtual Ethernet port (router-type ONT, ME 329); PPTP physical Ethernet UNI (ME 11); LOID logical ONU id (+ password); PLOAM password (registration id / SLID)
see help me = every ME class name

[me] OMCI managed-entity class names (G.988) the recording decoder knows
L: class name
2 ONU data
5 Cardholder
6 Circuit pack
7 Software image
11 Physical path termination point Ethernet UNI
24 Ethernet performance monitoring history data
43 Operator specific
44 Vendor specific
45 MAC bridge service profile
46 MAC bridge configuration data
47 MAC bridge port configuration data
48 MAC bridge port designation data
49 MAC bridge port filter table data
50 MAC bridge port bridge table data
51 MAC bridge PM history data
52 MAC bridge port PM history data
53 Physical path termination point POTS UNI
78 VLAN tagging operation configuration data
79 MAC bridge port filter preassign table
82 Physical path termination point video UNI
83 Physical path termination point LCT UNI
84 VLAN tagging filter data
89 Ethernet performance monitoring history data 2
90 Physical path termination point video ANI
128 Video return path service profile
129 Video return path statistics
130 802.1p mapper service profile
131 OLT-G
133 ONU power shedding
134 IP host config data
135 IP host monitoring data
136 TCP/UDP config data
137 Network address
138 VoIP config data
140 Call control PM history data
141 VoIP line status
142 VoIP media profile
143 RTP profile data
144 RTP monitoring data
145 Network dial plan table
146 VoIP application service profile
148 Authentication security method
149 SIP config portal
150 SIP agent config data
151 SIP agent monitoring data
152 SIP call initiation performance monitoring history data
153 SIP user data
154 MGC config portal
155 MGC config data
156 MGC monitoring data
157 Large string
158 ONU remote debug
159 Equipment protection profile
160 Equipment extension package
161 Port mapping package
162 PPTP MoCA UNI
171 Extended VLAN tagging operation configuration data
256 ONU-G
257 ONU2-G
258 ONU-G (deprecated in G.988)
259 ONU2-G (deprecated in G.988)
261 PON TC adapter-G
262 T-CONT
263 ANI-G
264 UNI-G
266 GEM interworking termination point
267 GEM port protocol monitoring history data
268 GEM port network CTP
272 GAL Ethernet profile
273 Threshold data 1
274 Threshold data 2
276 GAL Ethernet protocol monitoring history data
277 Priority queue
278 Traffic scheduler
279 Protection data
281 Multicast GEM interworking termination point
286 Ethernet flow termination point
287 OMCI
288 Managed Entity
289 Attribute
290 Dot1X port extension package
291 Dot1X configuration profile
292 Dot1X performance monitoring history data
293 Radius performance monitoring history data
296 Ethernet performance monitoring history data 3
297 Port mapping package
298 Dot1 rate limiter
299 Dot1ag maintenance domain
300 Dot1ag maintenance association
301 Dot1ag default MD level
302 Dot1ag MEP
303 Dot1ag MEP status
304 Dot1ag MEP CCM database
305 Dot1ag CFM stack
306 Dot1ag chassis-management info
307 Octet string
308 General purpose buffer
309 Multicast operations profile
310 Multicast subscriber config info
311 Multicast subscriber monitor
312 FEC performance monitoring history data
318 File transfer controller
321 Ethernet frame PM history data downstream
322 Ethernet frame PM history data upstream
329 Virtual Ethernet interface point
332 Enhanced security control
334 Ethernet frame extended PM
336 ONU dynamic power management control
340 BBF TR-069 management server
341 GEM port network CTP PM history data
343 Energy consumption PM history data
347 IPv6 host config data
349 PoE control
425 Ethernet frame extended PM 64-bit
441 ONU3-G
65282 ZTE extended multicast operations profile (vendor-specific)
65528 ONU loop detection (vendor-specific)
65529 vendor-specific ME 65529
65530 CTC LOID authentication (vendor-specific)
65531 Extended multicast operations profile (vendor-specific)

[doc.cred_change] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/cred_change.json | key cred_change
state s v=compared|no_previous|previous_unreadable|env_unreadable|no_salt m=no_previous = first boot, factory reset or an upgrade without kept settings: nothing to compare
saved b
<serial|ploam>.<set|was_set|changed> b?
ploam.source s?
ploam.vendor_default b? m=the PLOAM password is the factory default
<logical_id|logical_id_auth>.<set|was_set|changed> b?

[doc.monitor] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/monitor.json | key monitor
tick i m=tick phase 0-59
ploam.state i? v=0-7 m=PLOAM O-state now (5 = O5 working)
ploam.previous i? v=0-7
optic.los b? m=loss of signal (no light)
optic.rx_power_raw i? m=raw 1490 nm receive-power word from the driver (dBm: state pon.rx_dbm, doc.live m["optic.rx_nw"])
optic.tx_enable b?
optic.<tx_bias_raw|tx_mod_raw> i?
checks.<sigstatus|txstatus|cop_reboot> b
los.<edges|edges_window> i
los.restore s v=off|idle|armed|confirm
los.window_s i
tx_reenables i
tx_guard s v=off|tx_on|tx_unknown|hold_start|hold_deliberate|hold_unknown|wait_o7|wait_psm|wait_state|reenabling m=the TX check's last decision
kmsg o?
kmsg.<fsm_o5|ploam_lost|fifo_overflow> i
cop_errorcode i?
olt_vendor s p m=OLT vendor id, 8 hex digits, empty until known
reboot.<trynum|waitnum> i
reboot.<env_reboottry|env_rebootcause> s?
lct_restarts i
lct_port_off b
<env_writes|env_failures> i
last_env_write s m=name[+]@second
spawns i
last_action s m=name@second

[doc.sfp_i2c] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/sfp_i2c.json | key sfp_i2c
a2_110 o?
a2_110.raw i
a2_110.<data_not_ready|rx_los|tx_fault|tx_disable_state> b
thresholds_zero b?
thresholds_restored o?
thresholds_restored.at_s i
thresholds_restored.stored b
thresholds o?
thresholds.flag_table_current b
thresholds.temperature.unit s
thresholds.temperature.high_alarm.raw i
thresholds.temperature.high_alarm.value n
thresholds.temperature.low_alarm.raw i
thresholds.temperature.low_alarm.value n
thresholds.temperature.high_warning.raw i
thresholds.temperature.high_warning.value n
thresholds.temperature.low_warning.raw i
thresholds.temperature.low_warning.value n
thresholds.vcc.unit s
thresholds.vcc.high_alarm.raw i
thresholds.vcc.high_alarm.value n
thresholds.vcc.low_alarm.raw i
thresholds.vcc.low_alarm.value n
thresholds.vcc.high_warning.raw i
thresholds.vcc.high_warning.value n
thresholds.vcc.low_warning.raw i
thresholds.vcc.low_warning.value n
thresholds.tx_bias.unit s
thresholds.tx_bias.high_alarm.raw i
thresholds.tx_bias.high_alarm.value n
thresholds.tx_bias.low_alarm.raw i
thresholds.tx_bias.low_alarm.value n
thresholds.tx_bias.high_warning.raw i
thresholds.tx_bias.high_warning.value n
thresholds.tx_bias.low_warning.raw i
thresholds.tx_bias.low_warning.value n
thresholds.<tx_power|rx_power> ->sfp_thr_qp
identity o?
identity.<vendor|vendor_oui|part_number|revision|vendor_sn|date_code> s p
identity.gpon_sn s? s
identity.auth_mode i
identity_original o?
identity_original.<vendor|vendor_oui|part_number|revision|vendor_sn|date_code> s p
br_nominal o?
br_nominal.<value|stored> i
br_nominal.source s
br_nominal.lane_mode i?
tod o?
tod.<enabled|pps> b
dying_gasp o?
dying_gasp.a2 i
host_writes.count i
host_writes.last s
host_writes.last_at i
host_commands[].<byte|value> i
host_commands[].action s
host_commands[].at i
env.<writes|refused|failures> i
env.last_key s
env.last_at i
env.pending_save b
policy.allow_host_boot_env b
policy.save_min_gap_s i
write_protect.enabled b
write_protect.sdk_set b?
write_protect.ranges.a0 l?
write_protect.ranges.a0[].<from|to|mask> i
write_protect.ranges.a2 l?
write_protect.ranges.a2[].<from|to|mask> i
write_protect.more b
write_protect.host_writes_refused i?
status_period_s i
eeprom_addr[2] i m=I2C addresses A0h, A2h (255 = emulation off)
processing b
ploam_state i v=0-7
ddm o?
ddm.raw[5] i m=raw DDM words: temperature vcc bias tx rx
ddm.<temp_c|vcc_v|bias_ma|tx_mw|rx_mw> n
<alarm_flags|warning_flags> i?
host_reads o?
host_reads.a0 o?
host_reads.a0.drains i
host_reads.a0.identity.<present|drains_seen> i
host_reads.a0.identity.last_seen_s i?
host_reads.a0.vendor.<present|drains_seen> i
host_reads.a0.vendor.last_seen_s i?
host_reads.a2 o?
host_reads.a2.drains i
host_reads.a2.thresholds.<present|drains_seen> i
host_reads.a2.thresholds.last_seen_s i?
host_reads.a2.ddm_status.<present|drains_seen> i
host_reads.a2.ddm_status.last_seen_s i?
host_reads.a2.upper.<present|drains_seen> i
host_reads.a2.upper.last_seen_s i?
vpe1 o?
vpe1.present b
vpe1.<busy_ticks|txn> i?
vpe1.consistent b?
vpe1.count_hz i?
vpe1.delta o?
vpe1.delta.<ms|busy_ticks|txn> i
vpe1.delta.busy_permille i? u=permille
engine o?
engine.kind s
engine.<tc|vpe> i
engine.shared b

[doc.omci_ngd] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/ngd.json | key omci_ngd
state.<last_pid|instances> i
state.resets i m=MIB resets seen (olts: OLT identity writes; instances: omcid starts; last_pid: the omcid followed)
state.<olts|last_reset_s> i
olt.known b
olt.<hex|ascii> s p
olt.<vendor_id|equipment_id|olt_version> s? p
trace.present b
trace.records i m=OMCI messages recorded since the recording began (enabled = gpon.onu.omci_record)
trace.enabled b
ubus.connected b m=the daemon's connection to omcid's events (connects, lost, timeouts, objects = omcid starts followed)
ubus.subscribed b
ubus.<connects|lost|timeouts|objects|removed|bad> i
ubus.events.<mib_reset|olt_identity> i

[doc.ngd_events] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/events.json | key ngd_events
onu.subscribed b
onu.<error|since_ms> i?
onu.<events|malformed|unknown> i
onu.by_id[22] i
onu.<mask|fifo_bytes> i?
onu.<overflows|overflow_reads> i
optic.subscribed b
optic.<error|since_ms> i?
optic.<events|malformed|unknown> i
optic.by_id[9] i
optic.fifo_bytes i?
optic.servo_ticks i
optic.servo_active b
optic.state i?
optic.state_name s?
optic.<state_ms|laser_age_s> i?
optic.tx_fault b?
optic.tx_disable_pin i?
optic.state_source s?
optic.<mode|loop_mode> i?
optic.<tx_disable_wired|tx_fault_wired> b?
optic.<seed_ms|seed_error> i?
guard.running b
guard.<starts|suspends|suspended_ms|overflow_trips> i
guard.blocked b
daemon.wakes i
daemon.<renders|writes>.<ngd|events> i
daemon.<wake_last_ms|wake_max_ms> i
daemon.wake_max_phase s?
daemon.wake_max_phase_ms i
daemon.wake_max_at_ms i?
daemon.wake_slow i
ploam_state.<current|previous> i? v=0-7
ploam_state.since_ms i?
gtc o? m=the last GTC status event (pee = physical equipment error from the OLT); null: none yet
gtc.mono_ms i
gtc.<ds_fec|us_fec> b
gtc.<ploam_waiting|ploam_overflow|ds_state|ds_sf_state> i
gtc.pee b
gtc.<onu_id|ds_delay|response_time> i
gtc.start_offset b
timeline[].mono_ms i
timeline[].state i v=0-7 m=PLOAM O-state
timeline[].previous i v=0-7
timeline[].elapsed_ms i
timeline[].source s v=initial|event
timeline[].driver_ms i m=the driver's raw 32-bit ms clock (jiffies x 4) when the state was set: Linux starts it 300 s before the boot, so in the first 300 s of uptime it reads 4294667296 + uptime ms, and it wraps; driver_mono_ms is the same moment on the monotonic clock
timeline[].driver_mono_ms i?
ploam[].<mono_ms|last_ms|count> i
ploam[].dir s
ploam[].id i
ploam[].name s
ploam[].onu_id i?
ploam[].secret b
ploam[].info s
ploam[].ident s? p
ploam[].credential o?
ploam[].credential.secret b
ploam[].credential.kind s
ploam[].credential.<hex|text> s s
ploam_kept[].<mono_ms|last_ms|count> i
ploam_kept[].dir s
ploam_kept[].id i
ploam_kept[].name s
ploam_kept[].onu_id i?
ploam_kept[].secret b
ploam_kept[].info s
ploam_kept[].ident s? p
ploam_kept[].credential o?
ploam_kept[].credential.secret b
ploam_kept[].credential.kind s
ploam_kept[].credential.<hex|text> s s
alarms[].mono_ms i
alarms[].source s v=onu|optic
alarms[].kind s v=alarm|tx_fault|tx_disable_pin
alarms[].code i
alarms[].name s m=onu: signal_degrade signal_fail; optic: tx_p0_intraburst rogue_ont_p0 temperature_yellow temperature_red bias_overload tx_current_high tx_current_low rx_power_high rx_power_low loss_of_signal
alarms[].set b m=true raised, false cleared
link[].mono_ms i
link[].kind s v=link|lan_port_init|loop_detect|lan_tca|gpe_tca|bridge_tca|bridge_port_tca|gtc_tca|interval_end|gtc_status
link[].<port|index|old|new|speed|duplex> i?
optic_states[].<mono_ms|state> i
optic_states[].name s v=boot|init|config|table_init|table_calc|nomode|reset|modechange|calibrate|run|measure|pll_error
lost.<timeline|ploam|alarms|link|optic_states|ploam_kept> i

[doc.live] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/live_now.json | key live
seq i
<ring|tier> s
<period_ms|inv_seq> i
cost.<max_us|mean_us|ticks> i
t[] i
m["cpu.<util_pm|util0_pm|util1_pm>"][] i? u=permille
m["cpu.load1_x100"][] i? u=0.01
m["cpu.<ctxt_hz|irq_hz>"][] i?
m["mem.<avail_kb|free_kb|cached_kb|shmem_kb>"][] i?
m["net.conntrack"][] i?
m["pon.<state|prev_state>"][] i?
m["live.sample_us"][] i?
m["pon.<los|lol>"][] i?
m["optic.rx_nw"][] i? m=receive power; dBm = 10*log10(nW/1e6)
m["optic.<tx_nw|tx_on|bias_ua|mod_ua>"][] i?
m["optic.laser_c100"][] i? u=0.01C
m["soc.<die_c100|die1_c100>"][] i? u=0.01C
m["optic.vcc_mv"][] i?
m["uni.<link|duplex|rx_kbps|tx_kbps|rx_pps|tx_pps>"][] i?
m["irq.<gtc_ds_hz|gtc_us_hz|fsqm_hz|tmu_hz|link_hz|config_hz|pma_rx_hz|pma_tx_hz|timer_hz>"][] i?
m["gtc.<hec_corr_ps|hec_uncorr_ps|bip_ps|fec_corr_ps|fec_uncorr_ps|drop_ps>"][] i? u=0.001/s
m["gtc.eqd"][] i?
m["psm.state"][] i?
m["pe.busy_pm"][] i? u=permille
m["pe.<0|1|2|3|4|5>.busy_pm"][] i? u=permille
m["pe.<pool_free|view_us>"][] i?
m["iqm.<q0_pps|q1_pps|q2_pps|q3_pps|q4_pps|q5_pps|q6_pps|q7_pps|q8_pps|occ>"][] i?
m["iqm.drop_ps"][] i? u=0.001/s
m["tmu.<occ|free_pdu>"][] i?
m["tmu.drop_ps"][] i? u=0.001/s
m["pe.health"][] i?
m["sce.<exc_lost_ps|discard_ps>"][] i? u=0.001/s
m["gem.<0|1|2|3|4|5|6|7|8|9|10|11|12|13|14|15>.<rx_kbps|tx_kbps>"][] i?
m["cpu.irq_pm"][] i? u=permille
m["uni.speed_mbps"][] i?
m["pon.us_grant_kbps"][] i?
m["pon.us_alloc_ps"][] i? u=0.001/s
m["irq.gtc_ds.max_us"][] i?
m["irq.gtc_ds.cpu_pm"][] i? u=permille
m["irq.gtc_us.max_us"][] i?
m["irq.gtc_us.cpu_pm"][] i? u=permille
m["irq.tmu.max_us"][] i?
m["irq.tmu.cpu_pm"][] i? u=permille
m["irq.link.max_us"][] i?
m["irq.link.cpu_pm"][] i? u=permille
m["irq.config.max_us"][] i?
m["irq.config.cpu_pm"][] i? u=permille
m["tse.<0|1|2|3|4|5>.busy_pm"][] i? u=permille
m["fsqm.<peak_used|min_free|pool|peak_state|t4u_irqs>"][] i?
m["alarm.any"][] i? m=1 = any field of the driver's GTC alarm view is 1 (latched fields included)
m["alarm.<sig_fail|sig_degrade|loss_of_signal>"][] i?
m["alarm.<gem_lof|gem_stv>"][] i? m=1 = the hardware latched this event since its last acknowledge (no current state exists for it; only `onu gtcag` acknowledges, so an event at boot stays 1); not a live alarm, not reported to the OLT
m["alarm.<gtc_lof|gtc_lsf|ploam_rx_error|ploam_rx_buffer_error>"][] i?
m["alarm.<ploam_tx_buffer_error|counter_overflow>"][] i? m=1 = the hardware latched this event since its last acknowledge (no current state exists for it; only `onu gtcag` acknowledges, so an event at boot stays 1); not a live alarm, not reported to the OLT
m["alarm.<plen_warning|plen_error>"][] i?
m["alarm.loss_of_allocation"][] i? m=1 = a BW-map check latched since its last acknowledge (the whole latch word read as one); not a live alarm
m["alarm.<ploam_dis|ploam_dact|ploam_mis|ploam_mem|ploam_suf>"][] i?
m["alarm.<sig_fail|sig_degrade|loss_of_signal>.sets"][] i?
m["alarm.gem_lof.sets"][] i? m=times loss of GEM delineation was latched since the GTC started (acknowledges + the open latch); a change between two samples = a new event
m["alarm.<gem_stv|gtc_lof|gtc_lsf|ploam_rx_error|ploam_rx_buffer_error|ploam_tx_buffer_error|counter_overflow|plen_warning|plen_error|loss_of_allocation>.sets"][] i?
m["alarm.<sets|latch_resets>"][] i?
peak.id[] s
peak.<v|t_ms|win_ms>[] i

[doc.live_slow] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng agent live (ubus call omci_ngd live, watch false) | key live_slow
seq i
<ring|tier> s
<period_ms|inv_seq> i
cost.<max_us|mean_us|ticks> i
t[] i
m["cpu.<util_pm|util0_pm|util1_pm>"][] i? u=permille
m["cpu.load1_x100"][] i? u=0.01
m["cpu.<ctxt_hz|irq_hz>"][] i?
m["mem.<avail_kb|free_kb|cached_kb|shmem_kb>"][] i?
m["net.conntrack"][] i?
m["pon.<state|prev_state>"][] i?
m["live.sample_us"][] i?
m["pon.los"][] i?
m["optic.<rx_nw|tx_nw|bias_ua>"][] i?
m["optic.laser_c100"][] i? u=0.01C
m["soc.<die_c100|die1_c100>"][] i? u=0.01C
m["optic.vcc_mv"][] i?
m["uni.<link|rx_kbps|tx_kbps|rx_pps|tx_pps>"][] i?
m["gtc.<hec_corr_ps|hec_uncorr_ps|bip_ps|fec_corr_ps|fec_uncorr_ps|drop_ps>"][] i? u=0.001/s
m["gtc.eqd"][] i?
m["pe.busy_pm"][] i? u=permille
m["pe.pool_free"][] i?
m["<iqm|tmu>.drop_ps"][] i? u=0.001/s
m["pe.health"][] i?
m["sce.<exc_lost_ps|discard_ps>"][] i? u=0.001/s
m["gem.<0|1|2|3|4|5|6|7>.<rx_kbps|tx_kbps>"][] i?
m["uni.speed_mbps"][] i?
m["pon.us_grant_kbps"][] i?
m["fsqm.peak_used"][] i?
m["alarm.<any|sets>"][] i?
peak.id[] s
peak.<v|t_ms|win_ms>[] i
shaper_state.<t_ms|scan_t_ms> i?
shaper_state.<ticks|scans|window> i
shaper_state.measurable b?
shaper_state.<enabled|skipped|calls|cost_us> i
shaper_state.errors[] s
shaper_state.shapers[].idx i
shaper_state.shapers[].<queue|tcont> i?
shaper_state.shapers[].<sbin|mode|cir|pir|cbs|pbs> i
shaper_state.shapers[].capped b
shaper_state.shapers[].<pass0|pass1|src0|src1|tbc0|tbc1|col|qosl|ts_tacc> i?
shaper_state.shapers[].<fill0_pm|fill1_pm> i? u=permille
shaper_state.shapers[].throttling b?
shaper_state.shapers[].<samples|throttled|samples_1h|throttled_1h> i
tcont_grant o?
tcont_grant.<t_ms|read_ms|samples|window_us|entries_nonzero|entries_torn|entries_invalid|entries_repeat|ids_dropped|tcont_used> i
tcont_grant.tcont_changed b
tcont_grant.sum_kbps i
tcont_grant.allocs[].alloc i
tcont_grant.allocs[].slot i?
tcont_grant.allocs[].omcc b
tcont_grant.allocs[].hits i
tcont_grant.allocs[].share_pm i u=permille
tcont_grant.allocs[].<kbps|bytes|idx_mask|flags_or> i
tcont_grant.allocs[].<sstart_min|sstart_max|sstop_min|sstop_max> i?
gtc_totals o? m=the downstream error counters as totals since the module booted, as of the newest read of the driver (every 5 s); null before the first read. They never go down within a boot (a counter wrap is counted on; a reset of the driver's counters by hand counts from 0 again and moves driver_resets)
gtc_totals.t_ms i m=uptime ms of the newest read counted
gtc_totals.since_ms i m=uptime ms of this boot's first read (the totals include what the hardware counted before it)
gtc_totals.reads i
gtc_totals.restored b m=true = carried over from an earlier run of omci_ngd in this boot
gtc_totals.driver_resets i
gtc_totals.bip i m=BIP-8 errors: bit errors in the downstream frames
gtc_totals.hec_corrected i m=GEM headers whose error was corrected
gtc_totals.hec_uncorrected i m=GEM frames dropped for an uncorrectable header
gtc_totals.fec_corrected_bytes i m=bytes the downstream FEC corrected
gtc_totals.fec_corrected_codewords i m=FEC codewords that had errors, all corrected
gtc_totals.fec_uncorrectable_codewords i m=FEC codewords with errors the FEC could not correct (lost data)

[doc.live_inv] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/live_inv.json | key live_inv
inv_seq i
kernel s?
cmdline s? p
cmdline_credentials o?
cmdline_credentials.secret b
cmdline_credentials.text s s
start_uptime_s i
mem_total_kb i?
cpu_model s?
bogomips_x100 i? u=0.01
<onu_version|pe_fw_version|cop_versions|optic_version> s?
onu_id i?
<ds_fec|us_fec> b?
<response_time|pe_count|pe_vms|pool_segments> i?
gem_in_use[] i

[doc.qos_hw] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng qos_hw --json | key qos_hw
tconts[].<idx|alloc_id> i
tconts[].<egress_port|preempt_port> i?
gem_ports[].<id|idx|is_omci|is_mc|direction|enable|encryption> i
gem_ports[].us_valid i?
gem_ports[].us o?
gem_ports[].us.queue i
gem_ports[].us.<egress_port|tcont|meter> i?
gem_ports[].us.<queue_marking|color_marking|exception_profile> i
gem_ports[].us.ext_vlan i?
gem_ports[].ds_valid i?
gem_ports[].ds o?
gem_ports[].ds.bridge_ports[] i
gem_ports[].ds.<loop|lan_port|queue_select|queue_offset|mc|interworking> i
gem_ports[].ds.meter i?
gem_ports[].ds.<color_marking|exception_profile> i
gem_ports[].ds.ext_vlan i?
queues[].idx i
queues[].egress_port i?
queues[].<sbin|scheduler|input> i
queues[].tcont i?
queues[].<weight|mode|sbin_enable|wred|avg_weight|size|reservation|thr_red|thr_green_max|thr_green_min|thr_yellow_max|thr_yellow_min|p_green|p_yellow> i
queues[].path[] i
queues[].shaper i?
schedulers[].<idx|weight|level|use_tcont|scheduler_id|port_idx|connected|use_regular|policy|priority_weight> i
shapers[].<idx|mode|cir|pir|cbs|pbs|sbin|scheduler|input> i
meters[].<idx|cir|pir|cbs|pbs|color_aware|mode> i
egress_ports[].<epn|enable|thr_unassigned|thr_green|thr_yellow|thr_red> i
calls i
errors[] s
cost_ms i

[doc.vlan_hw] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng vlan_hw --json | key vlan_hw
gem_ports[].<id|idx|is_omci|is_mc> i
gem_ports[].direction i m=1 up, 2 down, 3 both; us / ds = the port's upstream / downstream table row (null: void or not read)
gem_ports[].us o?
gem_ports[].us.incremental i
gem_ports[].us.ext_vlan o? m={index = an ext_vlans[].idx, mode}; null = no VLAN operation there
gem_ports[].us.ext_vlan.<index|mode> i
gem_ports[].ds o?
gem_ports[].ds.lan_port i
gem_ports[].ds.bridge_ports[] i
gem_ports[].ds.ext_vlan o?
gem_ports[].ds.ext_vlan.<index|mode> i
lan_ports[].<idx|incremental> i
lan_ports[].ingress o?
lan_ports[].ingress.<index|mode> i
lan_ports[].egress o?
lan_ports[].egress.<index|mode> i
lan_ports[].egress2 o?
lan_ports[].egress2.<index|mode> i
lan_ports[].mc_ingress o?
lan_ports[].mc_ingress.index i
lan_ports[].mc_egress o?
lan_ports[].mc_egress.index i
lan_ports[].interworking.option i
lan_ports[].interworking.bridge_port i m=the ONE bridge_ports[].idx a frame FROM the router enters: only that bridge's services can send upstream
lan_ports[].interworking.base_queue i
bridge_ports[].<idx|bridge|tp_type|tp|state> i
bridge_ports[].ingress_filter i? m=a tagging_filters[].idx (egress_filter too); null = no filter that way
bridge_ports[].egress_filter i?
bridge_ports[].<ingress_untagged_drop|egress_untagged_drop> i
tagging_filters[].<idx|tci_mask|pass_on_match|tagged_drop|tagged_pass> i
tagging_filters[].investigate s?
tagging_filters[].tagged s v=drop|pass|positive|negative m=positive = only the listed VLANs (vids[]) pass; negative = the listed are dropped (the OLT's ME 84 filter)
tagging_filters[].untagged_drop_bit i?
tagging_filters[].<tcis|vids>[] i
ext_vlans[].<idx|valid|input_tpid|output_tpid|rule_ptr|dscp_ptr> i
ext_vlans[].used_by[].by s v=gem_us|gem_ds|lan_ingress|lan_egress|lan_egress2|lan_mc_ingress|lan_mc_egress m=who points at this rule set (the OLT's ME 171 rules, plus the module's own)
ext_vlans[].used_by[].<gem|lan_port> i?
ext_vlans[].used_by[].mode i
ext_vlans[].rules[].<row|treatment_valid> i
ext_vlans[].rules[].raw s
ext_vlans[].rules[].filter.tags[] i
ext_vlans[].rules[].filter.default b
ext_vlans[].rules[].filter.ethertype[] i
ext_vlans[].rules[].filter.outer.<prio|vid> i?
ext_vlans[].rules[].filter.outer.input_tpid b
ext_vlans[].rules[].filter.outer.de i?
ext_vlans[].rules[].filter.inner.<prio|vid> i?
ext_vlans[].rules[].filter.inner.input_tpid b
ext_vlans[].rules[].filter.inner.de i?
ext_vlans[].rules[].treatment.<discard|keep_outer|keep_inner> b
ext_vlans[].rules[].treatment.<taga|tagb>.<treatment|vid|tpid> i
ext_vlans[].rules[].from o? m=from -> to = the rule decoded: the tag(s) a frame arrives with -> what it leaves with (filter / treatment: the raw fields); the chip takes the FIRST matching rule
ext_vlans[].rules[].from.tags i
ext_vlans[].rules[].from.<vid|prio|inner_vid|inner_prio> i?
ext_vlans[].rules[].from.ethertype s?
ext_vlans[].rules[].to o?
ext_vlans[].rules[].to.discard b
ext_vlans[].rules[].to.<tags|vid|prio> i?
ext_vlans[].rules[].to.<vid_copy|prio_copy> s?
ext_vlans[].rules[].to.<added|removed> i?
ext_vlans[].rules[].to.stack[].src s
ext_vlans[].rules[].to.stack[].<vid_code|prio_code|tpid_code> i?
ext_vlans[].rules[].unnamed_bits b
ext_vlans[].<rule_count|rows_read> i
ext_vlans[].end_seen b
calls i
errors[] s m=a table it could not read
cost_ms i

[doc.slot_inspect] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng slot_inspect /dev/mtdN --json | key slot_inspect
slot i?
dev s
dev_bytes i
uimage o?
uimage.name s
uimage.<created_s|size|load|entry|header_crc|data_crc> i
uimage.data_crc_ok b?
uimage.comp s
rootfs.<type|compression> s?
rootfs.<offset|bytes|block_size|created_s> i?
files./etc/<openwrt_release|openwrt_version> s?
files./opt/lantiq/image_version s?
files./etc/peterpon_release s?
package_db s?
packages l?
packages[].<name|version> s
<cost_ms|cpu_ms|read_bytes> i
rss_peak_kb i?
errors[] s

[doc.uboot_inspect] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng uboot_inspect --json | key uboot_inspect
dev s
<dev_bytes|used_bytes> i
digest o?
digest.<used|whole>.<md5|sha256> s
version s?
banners[].offset i
banners[].text s
banners[].<release|date|time|ident|built> s?
<compiler|linker|board|build|prompt> s?
default_env o?
default_env.<offset|bytes|count> i
default_env.trimmed b
default_env.entries[].<name|value> s
other_env_blocks[].<offset|bytes|count> i
other_env_blocks[].<trimmed|same_as_first> b
other_env_blocks[].entries l?
other_env_blocks[].entries[].<name|value> s
<cost_ms|cpu_ms|read_bytes> i
rss_peak_kb i?
errors[] s

[doc.mib] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/mib.json | key mib
version i
<complete|cached|stale|busy|settling> b
settle_ms i
<shared|list_only> b
<built_s|build_ms> i?
phase_ms.<pipe|template|recording|parse|template_diff|history|links> i
cache_key s?
key o?
key.<mib_sync|resets> i?
key.ours s?
key.<gen|seq> i?
<mib_sync|me_count|omcc|tm_option|pipe_calls|pipe_rounds> i?
source s
<api_calls|api_pages> i
template o?
template.path s?
template.readable b
template.<entries|hidden> i?
template.error s?
recording o?
recording.available b
recording.error s?
recording.<shown|written|held> i?
recording.on b?
recording.<first_seq|last_seq|reset_seq|reset_t> i?
recording.complete b
recording.events i?
ours o?
ours.bridge_port o?
ours.bridge_port.inst i
ours.bridge_port.<bridge|tp_type|tp_inst> i?
ours.ds_split[].me171 i
ours.ds_split[].<mapper|vid> i?
counts.<template|olt|ours|onu|unknown> i
secret_rule.all[] i
secret_rule.attrs{}[] i
classes{}.<name|g988> s?
classes{}.flags i?
classes{}.attrs[].n i
classes{}.attrs[].<name|g988> s
classes{}.attrs[].size i
classes{}.attrs[].<props|fmt> s
classes{}.attrs[].printed b
mes[].<class|inst> i
mes[].origin s v=template|olt|ours|onu|unknown m=who made the ME: the MIB template, the OLT's Create, the module's own placement (never uploaded), omcid itself (onu)
mes[].origin_why s?
mes[].upload b
mes[].alarms s?
mes[].error x?
mes[].attrs{}.class s
mes[].attrs{}.secret b
mes[].attrs{}.raw s? own
mes[].attrs{}.rows l?
mes[].attrs{}.rows[] s own
mes[].attrs{}.v x? own m=attrs{N} = attribute N: raw hex, v decoded, rows[] a table's; class = its privacy class; history[] = the OLT's messages about the ME
mes[].attrs{}.error s own
mes[].attrs{}.hdr.name s
mes[].attrs{}.hdr.size i?
mes[].attrs{}.hdr.<props|fmt> s
mes[].attrs{}.masked b
mes[].template o?
mes[].template.hidden b
mes[].template.diff{}.raw s? own
mes[].template.diff{}.class s
mes[].template.diff{}.<secret|unconverted|masked> b
mes[].history[].seq i
mes[].history[].t i?
mes[].history[].type s?
mes[].history[].from s
mes[].history[].result i?
mes[].history[].result_name s?
mes[].history[].mask i?
mes[].history[].attrs[].n i?
mes[].history[].attrs[].text s own
mes[].history[].attrs[].class s
mes[].history[].attrs[].secret b?
mes[].history[].attrs[].masked b
mes[].history[].reply[].n i?
mes[].history[].reply[].text s own
mes[].history[].reply[].class s
mes[].history[].reply[].secret b?
mes[].history[].reply[].masked b
mes[].history[].<changed|secret> b
mes[].history_total i
links[][6] i
refused[].type s?
refused[].action i?
refused[].<class|inst|result> i
refused[].result_name s?
refused[].count i m=refused[] = requests omcid refused; stored[] = requests answered done and only stored
refused[].<first_seq|last_seq|last_t|mask> i?
refused[].exists b
stored[].<class|inst> i
stored[].actions[] s
stored[].count i
errors[].code s
errors[].<class|inst> i?
errors[].text s?

[doc.qos_prov] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omci_qos_prov --json | key qos_prov
version i
complete b
source.mib s?
source.<mib_built_s|mib_sync> i?
source.<hardware|recording> b
source.recording_complete b?
<tm_option|iop_mask> i?
iop_known b
td_target s?
descriptors[].inst i
descriptors[].exists b
descriptors[].<cir|pir|cbs|pbs|color_mode|ingress_color_marking|egress_color_marking|meter_type> i?
descriptors[].rate_scale i
descriptors[].accepted b
descriptors[].reject s?
descriptors[].created o?
descriptors[].created.seq i
descriptors[].created.t i?
descriptors[].set o?
descriptors[].set.seq i
descriptors[].set.t i?
descriptors[].uses[].<class|inst|attr> i
descriptors[].uses[].dir s
descriptors[].uses[].td i
descriptors[].uses[].gem_port i?
descriptors[].uses[].applied s v=yes|no m=the OLT's traffic descriptor is in the hardware for this use (no: why_not)
descriptors[].uses[].why_not s? v=direction|tm_option|tm_option_unknown|no_queue|td_missing|td_rejected|td_after_user|driver_rejects
descriptors[].uses[].target s?
descriptors[].uses[].expect o?
descriptors[].uses[].expect.<cir|pir|cbs|pbs|mode> i
descriptors[].uses[].expect.color_aware i?
descriptors[].uses[].hw o?
descriptors[].uses[].hw.kind s
descriptors[].uses[].hw.idx i
descriptors[].uses[].hw.queue i?
descriptors[].uses[].match s? v=exact|differs|rate_only|ambiguous|missing m=the hardware object (hw) against what the descriptor asks (expect); null = not compared
descriptors[].uses[].candidates[] i
descriptors[].uses[].order_known b
objects[].kind s
objects[].<idx|cir|pir|cbs|pbs|mode> i
objects[].color_aware i?
objects[].at_max b
objects[].where o?
objects[].where.<queue|tcont|scheduler|input|gem_port> i?
objects[].where.dir s?
objects[].source s
objects[].td i?
objects[].td_alts[] i
objects[].via o?
objects[].via.<class|inst|attr> i
objects[].via.dir s
objects[].via.gem_port i?
objects[].confidence s?
counts.<descriptors|uses|applied|objects|from_omci> i
errors[] s

[doc.us_grant] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng us_grant --json | key us_grant
<version|window_ms|elapsed_ms|measured_ms> i
intervals.<valid|full|stalled|implausible> i
buckets.<count|loaded> i
ploam_state.<start|end> i?
o5 b
load s? v=capped|loaded|idle|none m=capped = the grant sat at a ceiling (cap_kbps = its rate: the OLT's grant, not a limit of the module); loaded = no stable run, measure longer; null = not O5 / no valid interval
<grant_kbps|cap_kbps> i?
plateau o?
plateau.<kbps|min_kbps|max_kbps> i
plateau.spread_pm i u=permille
plateau.<buckets|ms|start_ms|data_kbps> i
plateau.<data_pm|idle_pm> i u=permille
<data_kbps|idle_kbps> i?
<idle_pm|data_pm|line_pm> i? u=permille
<bytes_per_125us|allocs_per_s> i?
allocs_per_125us_pm i? u=permille
bytes_per_alloc i?
spread_kbps o?
spread_kbps.<min|max> i
split s?
alloc_ids[].alloc i
alloc_ids[].slot i?
alloc_ids[].omcc b
alloc_ids[].<hits|bytes_per_hit> i
alloc_ids[].share_pm i? u=permille
alloc_ids[].est_kbps i?
constants.<line_kbps|period_us|idle_unit_bytes|interval_ms> i
constants.full_idle_pm i u=permille
constants.bucket_ms i
constants.<loaded_data_pm|plateau_spread_pm> i u=permille
constants.plateau_min_buckets i
errors[] s
cost_ms i

[doc.mgmt_probe] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng mgmt_probe --json | key mgmt_probe
version s
configured b
mgmt_vlan i?
<iface|device> s
port.<lan_port|epn> i
port.netdev s
fibre.ploam_state i?
fibre.o5 b
fibre.<carrier|up> b?
counters.present b
counters.<rx_packets|rx_bytes|tx_packets|tx_bytes|rx_errors|rx_dropped|tx_errors|tx_dropped> i
window o?
window.ms i
window.delta_ok b
window.<rx_packets|rx_bytes|tx_packets|tx_bytes> i
lease.leased b
lease.ipv4 s? p
verdict s v=not_configured|no_netdev|not_o5|port_down|working|no_tx|vlan_not_served|vlan_not_reaching m=working = an address leased; no_tx = the module sends nothing; vlan_not_reaching = the VLAN is not carried to the module; vlan_not_served = carried, no DHCP answer
diagnosis s? v=a|b|working m=a = not carried to the module; b = carried, DHCP not served; null = no such answer (not configured, not O5, port down, no TX)
reason s
errors[] s
cost_ms i

[doc.flash_health] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng flash_health --json | key flash_health
version i
available b
reason s?
supported b m=internal ECC + error latch (S25FL128S): the bit-rot scan works; false on W25Q128 / Macronix (exit 1, no fault)
part s? v=s25fl128s0|s25fl128s1|w25q128|mx25l128xx|unknown m=mx25l128xx = Macronix c22018 (nine parts share the id)
<jedec|sysfs_part> s?
part_match b? m=part == the kernel's name for the chip (false: exit 2)
registers.<sr1|sr2|sr3|cr1> i?
registers.scur i? m=Macronix security register: bit 7 WPSEL, 6 E_FAIL, 5 P_FAIL, 3/2 erase/program suspended, 1/0 OTP locked
err_latch.supported b?
err_latch.p_err b? m=a program failure latched (S25FL128S SR1 bit 6; Macronix with SFDP SCUR bit 5: E parts keep it until a power-down, F/G parts show the last program only; a write to a protected area sets it too)
err_latch.e_err b? m=an erase failure latched (S25FL128S SR1 bit 5; Macronix SCUR bit 6, as p_err)
err_latch.reason s?
ecc.supported b?
ecc.reason s?
unique_id s? p m=identifies the unit; null on Macronix
unique_id_bits i?
sfdp o? m=the SFDP tables decoded, Macronix only (null elsewhere)
sfdp.present b m=false = an MX25L12805D (no SFDP, no error flags)
sfdp.revision s?
sfdp.headers i
sfdp.tables[].id i
sfdp.tables[].revision s
sfdp.tables[].<dwords|ptr> i
sfdp.bfpt_dwords i?
sfdp.<read_1_1_2|read_1_2_2|read_1_1_4|read_1_4_4|read_4_4_4> b?
sfdp.<op_1_1_4|dummy_1_1_4> i?
sfdp.qer i? m=quad-enable requirement (2 = SR1 bit 6); null on E parts
sfdp.four_byte_table b
sfdp.suspend b?
sfdp.published_match s? m=the part whose datasheet publishes these tables (MX25L12835E/-36E/-45E/-73F/-45G); null: none (-35F/-33F/-72F publish none)
sfdp.bytes s
scan o?
scan.mode s
scan.<start|end> i?
scan.units_planned i
scan.done b
scan.<units|unreadable|eccdi|eeccd|eecc> i
scan.ecc_events[].<addr|eccsr> i
scan.ecc_events_truncated b
scan.unreadable_units[] i
scan.unreadable_truncated b
scan.runs[].<addr|units|eccsr> i
scan.runs_truncated b
scan.partitions[].mtd i
scan.partitions[].name s
scan.partitions[].<offset|size|units_planned|units|unreadable|eccdi|eeccd|eecc> i
scan.<reads|busy_retries|ms> i
errors[] s
<busy_retries|cost_ms> i

[doc.flash_test] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/flash_test.json | key flash_test
version i
<mode|state|verdict> s
<slot|booted|committed|mtd> i?
<offset|size|blocks> i
refused[] s
part.name s?
part.<ecc|error_latch> b
part.<erase_max_ms|program_max_ms> i
<cannot_detect|patterns>[] s
<seed|estimate_s> i
progress o?
progress.<pass|passes> i
progress.phase s
progress.block i
result o?
result.<blocks_ok|blocks_failed> i
result.failed[].<block|addr> i
result.failed[].why[] s
result.failed[].<bits_stuck_1|bits_stuck_0|ecc_units> i
result.failed_truncated b
result.<bits_stuck_1|bits_stuck_0|ecc_corrected_units|ecc_off_units> i
result.ecc_status_unreadable b
result.<slow_blocks|erase_ms_max|erase_ms_avg|program_ms_max|program_ms_avg|operations> i
result.end_state s
env.<invalidated|retired> b
env.<flash_bad|error> s?
errors[] s
ms i

[doc.flash_map] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/flash_map.json | key flash_map
map o?
map.<flash_size|erase_size> i
map.running i?
map.ram_boot b
map.committed i?
map.layout.kind s
map.layout.boundary i?
map.layout.factory b
map.layout.why s?
map.layout.max_kernel_size i?
map.layout.table_matches b
map.layout.pending s?
map.partitions[].name s
map.partitions[].<offset|size> i
map.partitions[].mtd i?
map.partitions[].from_kernel b m=true when the boot settings' slot layout is not one this tool knows (layout.kind unsupported / unknown): the slot is the kernel's own partition at that offset, the part the backup reads; copy and layout changes are refused then
map.partitions[].running b
map.partitions[].valid i?
map.partitions[].<committed|retired> b
map.partitions[].image_span i?
map.partitions[].alias_of s
map.fit.image_span i?
map.fit.overlay_min_blocks i
map.fit.<boundary_min|boundary_max> i?
map.fit.<factory_boundary|settings_max> i
map.refused.<copy|single|factory|boundary>[].<code|text> s
job o?
job.<verb|mode|state> s
job.<op|phase> s?
job.refused[].<code|text> s
job.<target|boundary> i?
job.progress.<done|total> i
job.settings.included b
job.settings.<bytes|blocks> i
job.env.<invalidated|layout_written|marker|validated> b
job.verify.<source_sha256|target_sha256> s?
job.error s?
job.elapsed_ms i
backup.parts[].<name|file> s
backup.parts[].<offset|size> i
backup.parts[].live b
backup.tar_bytes i
backup.<layout|command> s
sums[].name s
sums[].size i
sums[].sha256 s p

[doc.service_map] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/service_map.json | bare
tool s
v i
pid i? m=the omcid process that compiled the map (null before the first compile)
mib_gen i
compiled_ms i m=monotonic time of the compile
router_point o? m=the module's point the router's LAN is realised on (class.inst: VEIP 329 or PPTP 11), chosen from the OLT's plan
router_point.<class|inst> i
router_point.source s? v=plan|routed|module m=plan = the OLT's own port there carries its services; routed = the OLT put them on a point the module lacks (or on another LAN of it) and they reach the router through this one; module = no service on a UNI-side point yet
router_point.held b m=kept against a later plan because traffic has passed on its services
router_point.why s
router_point.plan[].<port|bridge|class|inst> i
router_point.plan[].present b m=the module has this point (false: R5 routes its services when they are the plan's)
router_point.plan[].services i m=the OLT's unicast services on that point's bridge
lan o?
lan.<bridge|port> i?
lan.rule s?
untagged o? m=how the router's untagged frames are handled at the router point: the OLT's rule or the owner's PVID (the module never chooses a VLAN for them)
untagged.source s v=none|olt|owner m=olt = as the OLT set up the router's port (its VLAN rule, its filter, or no VLAN operation: unchanged), whether or not a service takes them; owner = the PVID setting (uvlan); none = no bridge at the router's port yet
untagged.olt_vid x? m=what the OLT receives for them: a VLAN id, untagged, null (dropped or not known)
untagged.pcp i?
untagged.why s
service_check o? m=the router's own DHCP / PPPoE requests watched after a router-side setting changed (the agent's trials read it)
service_check.state s v=off|watching|answered|unanswered|no_request|unavailable m=answered = the router's request got an answer; unanswered = it asked at least twice in 3 minutes, no answer; no_request = it asked nothing (nothing to judge); unavailable = the module cannot watch the router's requests on this image (nothing was watched: no verdict)
service_check.proto s?
service_check.vid x?
service_check.<requests|answers> i
service_check.since_s i? m=monotonic s the check was armed (the change it judges)
service_check.watch_on b m=the module is receiving copies of the router's DHCP / PPPoE discovery frames now (the packet engine forwards the frames themselves)
service_check.reason s? v=observer_unavailable m=why the check could not watch (null: it could): observer_unavailable = the packet engine on this image does not copy the router's DHCP / PPPoE frames to the module, so nothing is switched on
services[].id s
services[].bridge i?
services[].ani o?
services[].ani.<me47|port_num|class|inst> i?
services[].gems[] i
services[].gem_ports[].<id|ctp> i
services[].gem_ports[].direction s?
services[].gem_ports[].tcont o?
services[].gem_ports[].tcont.inst i
services[].gem_ports[].tcont.alloc_id i?
services[].gem_ports[].pbits[] i
services[].gem_ports[].queue o?
services[].gem_ports[].queue.<inst|priority|weight> i
services[].gem_ports[].queue.policy s?
services[].gem_ports[].rate_up o?
services[].gem_ports[].rate_up.<cir|pir> i
services[].gem_ports[].rate_down o?
services[].gem_ports[].rate_down.<cir|pir> i
services[].mc b
services[].us[].router_vid x? m=VLAN id the router sends; any / untagged where frames cross unchanged
services[].us[].olt_vid x?
services[].us[].pcp i?
services[].us[].ethertype s v=ipv4|pppoe|arp|ipv6|eapol|code N m=the Ethertype the VLAN rule filters on (eapol = 0x888E, IEEE 802.1X; code N = another G.988 filter code)
services[].us[].router_pcp i m=the router-side priority the VLAN rule filters on (present only when it keys on one)
services[].ds[].<olt_vid|router_vid> x?
services[].role s v=unicast|multicast|broadcast|rf m=broadcast = downstream only; rf = an RF video output the OLT set up (no GEM port: TV on the fibre's video wavelength)
services[].delivered s v=yes|no|unknown m=reaches the router point both ways (no: why says what); STRUCTURAL: the set-up can reach the router, not that frames do (a multicast service: traffic.state says that)
services[].why s
services[].rules[] s
services[].absent_uni b m=a service of a UNI this module does not have
services[].igmp o?
services[].igmp.subscriber i?
services[].igmp.profile o?
services[].igmp.profile.<class|inst> i
services[].igmp.<version|us_ctrl|ds_ctrl> i?
services[].igmp.groups i
services[].traffic o?
services[].traffic.state s v=seen|not_seen|unknown m=multicast: seen = 1000+ multicast frames passed the module toward the router since the first read of this MIB generation (latched); not_seen = counted, fewer; unknown = not counted (reason: no_bridge_port, not_read, read_failed). A unicast service placed nowhere (absent_uni, delivered no): seen = a frame on its GEM ports either way since the first read (latched), not_seen = counted, none; unknown = not counted (not_read, read_failed). Null for every other service
services[].traffic.reason s?
services[].traffic.forwarded i? m=multicast: frames the service's bridge port passed on toward the router since since_s (bridge-port totals: good - discarded); arrived = frames that came in on it from the OLT (the multicast GEM port is shared by every ONT on the fibre: arriving frames may be other subscribers' channels). Placed nowhere: forwarded null, arrived = frames its GEM ports received from the OLT since since_s
services[].traffic.arrived i?
services[].traffic.sent i? m=placed nowhere only (null for multicast): frames its GEM ports sent to the OLT since since_s
services[].traffic.<since_s|checked_s> i?
services[].traffic.channels i? m=channels (groups) the module's multicast core holds for the router now, after its joins
services[].stored b m=the OLT's Create of this bridge port was stored and answered done, not carried out
services[].plan.point o? m=the UNI-side point the OLT bound the service's bridge to (class.inst; present = the module has it)
services[].plan.point.<class|inst> i
services[].plan.point.present b
services[].plan.any b
services[].plan.vids o m=the operator VLAN ids the service's ANI port admits ([] with any: every VLAN)
services[].plan.vids[] i
services[].plan.olt o m=the router-side > operator-side VLAN pairs the OLT's own rules give the service ([] = none reaches it)
services[].plan.olt[].<router_vid|olt_vid> x?
services[].decision s? v=passed|translated|routed|stored_only|owner_override|not_delivered m=what the module did: passed = VLANs cross unchanged; translated = a rule changes the VLAN; routed = the OLT put it on a point the module lacks; stored_only = the OLT's request was kept, not carried out; owner_override = a setting of the owner's decides
services[].reason s? v=needs_uni|needs_phone|needs_rf|module_ip_host|no_bridge|no_router_point|no_gem_port|olt_incomplete|owner_setting|no_vlan_match|duplicate_upstream|not_realised|unknown m=why a service is not delivered (null when it is): needs_uni = a UNI the module lacks; needs_phone = the operator's VoIP kept at the module's IP host (no phone port); needs_rf = RF video (no RF output); module_ip_host = it ends at the module's own IP host and stays there (ip_host.kept says why)
services[].purpose s v=internet|tv|voice|management|unknown m=what the service is for, as far as the module can tell (purpose_src says how)
services[].purpose_src s? v=multicast|rf_video|sip|mgmt_vlan|olt_rule|owner|only_service m=how the purpose was decided
services[].router o? m=what the router sends and receives for the service: vid (a VLAN id, untagged, any) and pcp (the priority a rule keys on); null when not delivered
services[].router.vid x?
services[].router.pcp i?
services[].delivery.choice s? v=tagged|untagged|vlan|any|none m=how the service reaches the router now, as the router RECEIVES it (the router port's VLAN rules walked, first match; a priority tag counts as untagged): tagged = with the operator's VLAN; untagged; vlan = with another VLAN (router.vid); any = every VLAN crosses; none = not delivered; null = not known (delivered unknown)
services[].delivery.by s v=engine|owner m=whose choice that is: the module's own (engine), or a uvlan / tvlan setting of the owner's naming the service's VLAN that is in force and is what the router receives (owner)
services[].delivery.olt_vid i? m=the operator VLAN an owner's choice for this service keys on (uvlan N / tvlan R:N with N = it); null = the service has no VLAN of its own (none, several, every VLAN, or one another service also takes): not choosable
services[].ip_host o? m=the OLT ends one of the service's VLANs at the module's own IP host (null: it does not): port = that IP-host bridge port (ME 47), class.inst = the IP host (ME 134 / 347), vid = the VLAN; such a VLAN goes to the router too unless kept
services[].ip_host.<port|class|inst> i
services[].ip_host.vid i?
services[].ip_host.passed b
services[].ip_host.kept s? v=mgmt_vlan|olt_address|two_services|router_filter|other_bridge m=why it stays on the module only (null: passed to the router): mgmt_vlan = the owner's management VLAN; olt_address = the OLT set the IP host's address itself (it reaches the module there); two_services = two services take the VLAN; router_filter = the router port's VLAN filter cannot take it; other_bridge = no port of the router's is in its bridge
services[].ip_host.address s? v=dhcp|static m=the IP host's addressing as the OLT configured it (null: the OLT configured none) — what the router must do there
services[].ip_host.sip b m=the OLT set up SIP (a SIP agent / user): the VLAN is the operator's voice
services[].ip_host.mac s? p m=the IP host's MAC as the OLT last read it (an operator may admit only this MAC on the VLAN)
tconts[].<inst|alloc_id> i
tconts[].gems[] i
local o?
local.untag o?
local.untag.<router_vid|olt_vid> x
local.untag.placed b m=the PVID's rule is in force on the router port (false: why says what stops it)
local.untag.why s?
local.untag.reason s? v=olt_me78|lan_slot_held|no_local_id|no_bridge|no_router_point|write_failed|not_received|in_force|not_carried|filter_refuses|per_gem_rule|map_full m=why as a code (a page translates it)
local.untag.carried s? v=yes|no|unknown m=a service of the OLT passes the VLAN the PVID sends (null while not in force)
local.tvlan[].router_vid i
local.tvlan[].router_pcp i?
local.tvlan[].olt_vid x
local.tvlan[].olt_pcp i?
local.tvlan[].placed b m=this translation pair's rule is in force (false: why says what stops it)
local.tvlan[].why s?
local.tvlan[].reason s? v=local.untag.reason's, pair_replaced m=why as a code
local.tvlan[].carried s? v=yes|no|unknown m=a service of the OLT passes the operator-side VLAN of the pair (null while not in force)
local.mcast o?
local.mcast.router_vid i
local.mcast.<router_pcp|olt_vid> i?
local.mcast.placed b
local.<igmp_version|mgmt_vid> i?
local.mgmt_delivered b?
local.mgmt_placed b? m=the management VLAN's port on the module is in force (null: no management VLAN set)
local.mgmt_why s? m=where the management VLAN stands, in plain words
local.mgmt_reason s? v=olt_mgmt_port|no_bridge|no_router_point|no_ip_host|no_local_id|write_failed|in_force|not_carried m=mgmt_why as a code
local.tv o m=the owner's TV delivery (gpon.onu.mc_vlan) — present ONLY while the option is set; router_vid untagged or the VLAN the router gets the TV on
local.tv.router_vid x
local.tv.placed b
local.tv.join_vid x? m=in force: the tag the router's channel requests leave the module with (the OLT's design)
local.tv.why s?
local.tv.reason s? v=no_tv|no_mc_profile|zte_tags|join_vlan_unknown|two_tags|olt_control|no_bridge|no_router_point|write_failed|in_force m=why as a code (a page translates it)
local.tv.carried s?
local.refused o m=parts of the PVID / translation / management VLAN / TV texts not used (a bad value, a 17th pair)
local.refused[].option s
local.refused[].<text|why> s?
overlay[].op s
overlay[].<class|inst> i
overlay[].attr i?
overlay[].<rule|note> s
conflicts[].<rule|text> s
unknown[].<class|inst> i
unknown[].field s
unknown[].raw i
updated_s i? m=monotonic s of the compile that made the map (the age: /proc/uptime minus it; get doc: answers age_s)

[doc.tv] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/tv.json | bare
tool s
v i
<pid|mib_gen> i?
present b? m=the OLT set up multicast (null: not read yet)
why s
choice o? m=the owner's TV delivery (gpon.onu.mc_vlan; null = not set: the TV as the OLT set it up) — the Service Map's local.tv state, with the controls the module realises in place of the profile's
choice.source s
choice.router_vid x
choice.in_force b
choice.reason s? m=service_map local.tv.reason's codes
choice.why s?
choice.up o?
choice.up.ctrl i
choice.up.action s v=as_sent|add_tag|replace_tag|replace_vid|strip_tag m=the joins (strip_tag: ours, not G.988); up / down null while not in force
choice.up.tci i
choice.up.<vid|pcp> i?
choice.down o?
choice.down.ctrl i
choice.down.action s v=as_sent|strip_tag|replace_vid
choice.down.tci i
choice.down.<vid|pcp> i?
choosable o? m=always (null before the first compile): could the owner's TV choice be put in force at the router's port — the same checks a choice meets, evaluated with no choice set; ok false: reason / why say what refuses it
choosable.ok b
choosable.reason s? v=no_tv|no_mc_profile|zte_tags|join_vlan_unknown|two_tags|olt_control|no_bridge|no_router_point m=null when ok
choosable.why s?
choosable.now o? m=what the router gets now as the OLT set it (untagged, or vid); null when not known
choosable.now.untagged b
choosable.now.vid i?
services[].service s m=its id in doc:service_map, which keeps its delivery, VLAN pairs and traffic seen
services[].source s
services[].gems[] i
services[].profile o?
services[].profile.<class|inst|version> i
services[].profile.protocol s?
services[].profile.function s v=snooping|snooping_proxy|proxy|code N
services[].profile.immediate_leave b
services[].profile.robustness i
services[].profile.querier s?
services[].profile.query_interval_s i
services[].profile.<max_response_ds|last_member_ds> i u=0.1 s
services[].profile.unauth_join s v=drop|forward
services[].profile.up.ctrl i
services[].profile.up.action s v=as_sent|add_tag|replace_tag|replace_vid|code N
services[].profile.up.tci i
services[].profile.up.<vid|pcp|rate_pps> i?
services[].profile.down.ctrl i
services[].profile.down.action s v=as_sent|strip_tag|add_tag|replace_tag|replace_vid|add_tag_uni_vid|replace_tag_uni_vid|replace_vid_uni_vid|code N m=realised: what the module does when it differs
services[].profile.down.realised s?
services[].profile.down.tci i
services[].profile.down.<vid|pcp> i?
services[].acl[].list s
services[].acl[].gem i?
services[].acl[].vid i
services[].acl[].source s?
services[].acl[].<first|last> s
services[].acl[].imputed_bw i u=B/s
services[].acl_total i
services[].ranges[].gem i
services[].ranges[].<first|last> s
services[].ranges_total i
services[].subscriber o?
services[].subscriber.inst i
services[].subscriber.max_groups i?
services[].subscriber.max_bw i? u=B/s m=null = no limit
services[].subscriber.enforce b
services[].subscriber.lan i?
services[].subscriber.packages[].vid x
services[].subscriber.packages[].max_groups i?
services[].subscriber.packages[].max_bw i? u=B/s m=null = no limit
services[].subscriber.packages[].profile i
services[].subscriber.packages_total i
services[].monitor o?
services[].monitor.source s
services[].monitor.inst i
services[].monitor.cur_bw i u=B/s
services[].monitor.<joins|bw_exceeded> i
services[].traffic o m=measured: gem_rx_* every channel on the fibre; to_router_packets what the router's port sent; rates over window_s
services[].traffic.source s
services[].traffic.<gem_rx_packets|gem_rx_bytes|rx_kbps|rx_pps|lan|to_router_packets|to_router_pps|window_s|read_s> i?
services_total i
watching.source s
watching.groups[].port i
watching.groups[].vid i?
watching.groups[].group s p
watching.groups[].tv b m=a TV channel (false: link_local / protocol / outside_list, said in not_tv)
watching.groups[].not_tv s? v=link_local|protocol|outside_list m=null = a TV channel; link_local 224.0.0.0/24, IPv6 scope <= 2; protocol 224.0.1.0/24, 239.255.255.250 (SSDP), IPv6 ff0X:: (permanent); outside_list = the OLT gave a channel list without it
watching.groups[].mode s v=include|exclude m=an IGMPv2 join: exclude, no source
watching.groups[].sources[] s p
watching.groups[].sources_total i
watching.groups[].clients[] s p
watching.groups[].clients_total i
watching.groups[].imputed_bw i? u=B/s m=G.988's unit: x 8 / 1,000,000 = Mbit/s (6,630,000 = 53 Mbit/s)
watching.groups[].since_s i m=monotonic s of the join
watching.groups[].report_s i
watching.groups[].expires_s i? m=ages out then unless answered (null: no query pending)
watching.groups[].static b
watching.total i
watching.channels i m=the TV channels among every group held (watching.total)
igmp.source s
igmp.<reports|leaves|queries|rate_dropped|refused> i
igmp.malformed i m=frames from the router or the OLT the module could not take: the sum of malformed_why
igmp.malformed_why o m=exception: no IGMP / MLD exception header · tagging · checksum (IPv4) · not_igmp (another protocol) · short (cut) · type (a message type not taken, malformed_type) · direction (a query from the router, a report from the OLT, IGMPv1)
igmp.malformed_why.<exception|tagging|checksum|not_igmp|short|type|direction> i
igmp.malformed_type i?
igmp.own i m=the module's own frames on its exception interface (its kernel's IPv6): never parsed, not malformed
igmp.failed i
igmp.failed_why o m=where failed frames stopped: subscriber (ME 310 / 309) · list (access lists) · bridge · table (ME 281 chain) · memory · forward · query
igmp.failed_why.<subscriber|list|bridge|table|memory|forward|query> i
igmp.outside_table i m=joins outside ME 281's address table: sent to the OLT, never opened to the router
updated_s i? m=monotonic s of the last write

[doc.slot_verify] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/slot_verify.SLOT.json | key slot_verify
version i
verdict s
<slot|mtd> i?
dev s
running b
<committed|valid> b?
retired b
<offset|size> i
kernel o?
kernel.name s
kernel.size i
kernel.header_crc_ok b
kernel.data_crc_ok b?
rootfs.type s?
rootfs.<offset|bytes> i?
rootfs.superblock_crc_ok b?
rootfs.walked b
rootfs.<dirs|files|links|other|file_bytes|unreadable> i
rootfs.unreadable_paths[] s
rootfs.complete b
rootfs.<decoded_extents|extents_too_big> i
overlay o?
overlay.<offset|bytes> i
overlay.kind s?
ecc.part s?
ecc.<supported|scanned|complete> b
ecc.regions[3].region s
ecc.regions[3].<units|eccdi|eeccd|eecc|unreadable> i
ecc.first_event i?
compare o?
compare.<done|file_unusable> b
compare.bytes i
compare.equal b?
compare.first_difference i?
<proves|cannot_prove|errors>[] s
<read_bytes|cost_ms> i

[doc.omcid] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/omcid.json | key omcid
version i
config s
mib.<template|path> s?
mib.source s v=uci|persona|auto|argv|default m=who named the MIB template: uci = gpon.onu.mib_file; persona = the base's own (help profile); auto = by the port type in force
mib.transforms[] s
mib.loaded b?
mib.mes i?
mib.error s?
mib.builds i
mib.edits.moved[].<class|from|to> i
mib.edits.values[].<class|instance|attr> i
mib.edits.values[].hex s
mib.edits.identity[].<class|instance|attr> i
mib.edits.identity[].hex s p
mib.edits.added[].<class|instance> i
mib.edits.truncated b
omcc_version.value i m=the OMCI version omcid runs (gpon.onu.omcc_version, else 160); the OLT reads persona.presented[omcc]
omcc_version.source s v=uci|default|argv
omcc_version.rejected s? m=an omcc_version text omcid does not know: ignored as if empty
iop_mask.value i
iop_mask.source s
iop_mask.<uci|rejected> s?
lct.port i?
lct.device s?
lct.source s
log.level i?
log.level_source s
log.<level_rejected|target> s?
log.target_source s
identity.<vendor_id|ont_version|equipment_id> s? p
identity.applied b
identity.me6 s
identity.sources o?
identity.sources.<vendor_id|equipment_id|ont_version|tm_option> s
identity.sources.<sw_version|logical>[2] s
identity.presented o?
identity.presented.logical[2] s? s
persona.v i
persona.key s p m=what the OLT sees, resolved (values, shape, answer facts): equal keys = the same profile; model_key = the same without the label values; base.key = the device entry's own content
persona.model_key s
persona.name s? m=the BASE: the stock ONT model in force (the identity's device, or gpon.onu.persona's); null = none
persona.label s? p
persona.oem s?
persona.base.by s v=owner|identity|none m=who chose the base; base.option = gpon.onu.persona as read (rejected: it names no device, the identity chooses)
persona.base.local b
persona.base.key s?
persona.base.option.value s?
persona.base.option.rejected b
persona.base.matched o?
persona.base.matched.device s p
persona.base.matched.<label|vendor_id|equipment_id_prefix> s? p
persona.base.identity_match b? m=false = the base is not the device the configured vendor id / equipment id name: the OLT may refuse the module; null = no base, or one that names no identity
persona.stack.<name|label|maker|stack> s?
persona.stack.by s v=owner|device|serial|none m=who chose the OMCI software family: gpon.onu.persona_stack, the base's own, the serial's maker code
persona.stack.serial_maker_code s? p
persona.stack.answers s?
persona.evidence.match s? v=model|maker|provisional m=the base's evidence: model = the original device's own recorded answers; maker = its family's; provisional = unproven, used only when chosen by name; evidence.lines = lines it is proven on
persona.evidence.lines i
persona.evidence.from l?
persona.evidence.from[] s
persona.presented[] o m=one row per value the OLT reads (id; me = where): value / hex = what it gets (null: only the running module knows), from = who gives it, base = what applies without the owner's option, runs = what the module itself runs where that differs
persona.presented[].<id|class|pclass> s
persona.presented[].me s?
persona.presented[].<value|hex> s? own
persona.presented[].from s v=owner|device|stack|module
persona.presented[].base s? own
persona.presented[].uci s
persona.presented[].runs s?
persona.shape o m=the MIB the OLT uploads: from owner (gpon.onu.mib_file) | device (the base's template) | module; unused[] = shape options set that do not apply, and why
persona.shape.from s v=owner|device|module
persona.shape.<template|uni_type|veip_layout> s?
persona.shape.<pon_slot|ip_hosts> i?
persona.shape.unused[].<uci|why> s
persona.accept s v=default|strict|promiscuous m=default = a write it cannot carry out answered done and kept, a probe of an absent item answered as present; strict = omcid's own answers; promiscuous = success, nothing kept (accept_from: who chose)
persona.accept_from s
persona.dying_gasp b m=a reboot of the module is announced to the OLT with a PLOAM Dying_Gasp first (dying_gasp_from: who chose); a re-registration never sends one
persona.dying_gasp_from s
persona.facts[] o m=every answer fact the base (scope device) and the stack state: kind, n, items (words / class ids) or rows (a refusal / fixed-answer table), evidence, applied, why not
persona.facts[].scope s
persona.facts[].kind s v=quirks|known_classes|absent_classes|success_classes|refusals|fixed_answers|classes|ext_lengths|sink_classes|router_point|sw_images|test_readings|me_types|omcc
persona.facts[].n i
persona.facts[].items l?
persona.facts[].items[] x
persona.facts[].rows l?
persona.facts[].rows[].class i
persona.facts[].rows[].actions[] s
persona.facts[].rows[].action s
persona.facts[].rows[].<instance|result> i?
persona.facts[].evidence s v=model|maker|provisional
persona.facts[].applied b
persona.facts[].why s? v=provisional|set aside|shape not in force|the device answers by its own rule|the device states its own|no class set is stated with it|the answer rule is the owner's choice
persona.changes[] o m=every option of the owner's that changes what the OLT sees (a row option: one entry per item): uci, value, field, state, why; changes_n = the applied ones; changes_more = row items the file leaves out (status lists all)
persona.changes[].<uci|class> s
persona.changes[].value s own
persona.changes[].field s
persona.changes[].state s v=applied|same|refused|unused
persona.changes[].why s?
persona.<changes_n|changes_more> i
persona.router_advice[] o m=what the router must do outside OMCI for this base (shown; the module applies none)
persona.router_advice[].kind s v=wan_vlan|wan_proto|dhcp_vendor_class|dhcp_client_id|wan_mac_gateway|igmp_version|mtu m=a row carries its kind's own members; required = the line needs it
persona.router_advice[].vid i
persona.router_advice[].tagged b
persona.router_advice[].<proto|text|form> s
persona.router_advice[].<v|bytes> i
persona.router_advice[].required b
persona.router_advice[].evidence s
persona.router_advice[].lines i
persona.library.file s
persona.library.loaded b
persona.library.error s?
persona.library.<devices|stacks> i
persona.library.local[] o m=each file of the owner's local profiles (/etc/omci-ng/profiles/): loaded, or error = why it is not in the library (it costs no other profile)
persona.library.local[].file s
persona.library.local[].name s?
persona.library.local[].loaded b
persona.library.local[].error s?
persona.not_delivered[].class i m=items the OLT can set up and read back that the module only stores
persona.not_delivered[].name s?
persona.accepted_unapplied i m=requests answered done or as present without being carried out since the profile came into force; by design, not a fault: the OLT received success
persona.accepted[].<class|instance> i
persona.accepted[].action s
persona.accepted[].result i m=the answer omcid would have given; the OLT received success, never this
persona.accepted[].<count|last_s> i
persona.refused_total i
persona.refused[] o m=writes the module drives and could not fit (cause driver, memory, mib_full); the OLT received result unless the answer rule is promiscuous; the service that needs it is not delivered
persona.refused[].class i
persona.refused[].name s?
persona.refused[].instance i
persona.refused[].action s
persona.refused[].result i
persona.refused[].cause s v=driver|memory|mib_full
persona.refused[].<count|last_s> i
interface.reload i
interface.ubus b
start.kind s v=boot|restart|respawn m=boot = the boot's first omcid; restart = another omcid ran in this boot (restarted); respawn = started again after a crash
start.line_cycled b
start.dying_gasp_result s? v=off m=the Dying_Gasp of this start's line cycle: always off, a re-registration sends none (the OLT re-admits a quick return sooner without it); null = the line was not cycled
start.mono_ms i m=when this omcid started: CLOCK_MONOTONIC ms of this boot, stored once (the agent's omcid_start event)
reregistrations.count i m=in-process re-registrations since this omcid started (active: one runs now)
reregistrations.active b
reregistrations.last o?
reregistrations.last.mono_s i
reregistrations.last.by s? m=config_onu | luci | SIGHUP | olt-fw-activate | a caller's label
reregistrations.last.reasons[] s m=the options that made it (empty: an explicit re-register)
reregistrations.last.ms i?
reregistrations.last.result s? v=ok|partial|failed m=partial = the line not cycled, or an option refused
reregistrations.last.line s? v=cycled|not_enabled|not_off|failed|unknown
reregistrations.last.credentials s? m=null = not asked; same | set | set_line_off | failed | not_live:WHY (words, never a value)
reregistrations.last.dying_gasp_result s? v=off m=the Dying_Gasp before the line went off: always off, a re-registration sends none (the OLT re-admits a quick return sooner without it); null = the line was not enabled (or the re-registration is running)
last_reload o?
last_reload.mono_s i
last_reload.by s?
last_reload.live[] s m=the options applied at once (no re-registration); refused[] = a value the start would refuse: the running configuration kept
last_reload.refused[].<key|why> s?
last_reload.reregistered b
mib_fallback o? m=null = the MIB was built from the configuration; else that failed (error, line, template) and the MIB runs on `running`
mib_fallback.when s
mib_fallback.running s v=defaults|previous|none m=defaults = the shipped defaults, every gpon option ignored; previous = the configuration before the reload
mib_fallback.<mono_s|rc> i
mib_fallback.line i?
mib_fallback.<error|template> s?
mib_fallback.omcc i
session.<ploam_state|ploam_prev|since_mono_ms> i?
mib_state.gen i
mib_state.data_sync i m=the MIB data sync counter (ME 2 attribute 1)
mib_state.me_count i
mib_state.resets.olt i m=MIB resets by the OLT since omcid started
mib_state.resets.<cli|reregister> i
mib_state.last_reset.mono_ms i
mib_state.last_reset.by s v=start|olt|cli|reregister|onu
mib_state.upload.active b
mib_state.upload.last_mono_ms i
olt.known b
olt.vendor_id s? p m=the OLT's maker code as hex (4 ASCII letters, e.g. HWTC Huawei, ALCL Nokia, ZTEG ZTE)
olt.<equipment_id|version> s? p
olt.set_mono_ms i?
omci.down i
omci.requests i m=omci.down / requests / answers / send_failed since this omcid started: requests moving with no answers = omcid stuck (the monitor restarts it)
omci.<answers|send_failed> i
omci.sw_download.<start|end> i
detect.down_seen b
detect.cycles i m=the OLT's MIB resets (each starts a set-up cycle); signatures = distinct refusals (class, action, result) in this cycle
detect.cycle s v=none|reset|uploading|provisioned m=the OLT's set-up cycle: reset = a MIB reset came; uploading = a MIB upload followed; provisioned = the OLT went quiet after its writes
detect.<signatures|provisioned|refused|refused_fresh> i
detect.stalls i m=detect.provisioned / refused (refused_fresh: first of its kind) / stalls (the OLT went silent in a set-up; stalls_routine: after one) / o5_silences = events omcid sent since its start
detect.<stalls_routine|o5_silences> i

[doc.omci_stats] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/omci_stats.json | key omci_stats
page.created_s i
page.attaches i m=omcid processes that counted in this boot (2 = one restart); page.created_s = when counting began
down.messages i m=down = OLT to module, up = module to OLT: messages, last_s (monotonic s of the last; 0 none), ar requests, ak answers, neither notifications, extended, errors (answers with a result other than 0), actions[N] by message type and results[N] by result code (help terms)
down.<last_s|ar|ak|neither|extended|errors> i
down.actions[32] i
down.results[16] i
up.<messages|last_s|ar|ak|neither|extended|errors> i
up.actions[32] i
up.results[16] i
short i m=short / other_dev = frames too short / of another device id; send_fail = sends the driver refused
<other_dev|send_fail> i
mib.<resets|last_reset_s|uploads|last_upload_s> i
me.2.create i m=me.CLASS = the OLT's create / delete / set requests on that class, err = its refused answers (other: every class not named)
me.2.<delete|set|err> i
me.<7|47|84|130|131|171|256|257|262|266|268|other>.<create|delete|set|err> i
last_errors[].direction s m=the newest 16 answers with a result other than 0, newest first
last_errors[].<class|instance|action|result|clock_s> i
refused o? m=every refused answer of the CURRENT set-up (create / delete / set since the last MIB reset, other actions since omcid started), kept after last_errors moved on; partial = a lower bound, lost / dropped = not counted
refused.partial b
refused.<lost|dropped|cycle_s> i
refused.items[].<class|instance|action|result|n|first_s|last_s> i

[doc.olt_requests] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/olt_requests.json | key olt_requests
counts.<requests|remote_debug_sets|remote_debug_commands|sw_download_starts|sw_download_ends|sw_activates|sw_commits|sw_kept|sw_failed> i
remote_debug.executed b
remote_debug.last o?
remote_debug.last.seq i
remote_debug.last.kind s
remote_debug.last.<class|instance|action> i
remote_debug.last.what s
remote_debug.last.result i
remote_debug.last.format i?
remote_debug.last.<command|note> s? p
remote_debug.last.up_s i
remote_debug.last.wall_s i?
recent[].seq i
recent[].kind s v=remote_debug|sw_download m=remote_debug = an ME 158 command from the OLT: answered, NEVER run
recent[].<class|instance|action> i
recent[].what s v=set|start|end|rejected|crc_mismatch|size_mismatch|timeout|aborted|activate|commit
recent[].result i
recent[].format i?
recent[].<command|note> s? p
recent[].up_s i
recent[].wall_s i?
sw_download.mode s v=pretend|refuse m=pretend = the OLT's push runs into RAM and its Activate / Commit are answered done, nothing installed (gpon.onu.olt_fw_download)
sw_download.started b
sw_download.state s v=idle|downloading|stored
sw_download.<instance|window> i?
sw_download.extended b?
sw_download.source s?
sw_download.declared_size i?
sw_download.<received|windows|bad_windows> i
sw_download.outcome s v=none|stored|crc_mismatch|size_mismatch|timeout|aborted|rejected|refused m=stored = the image checked and a version read; rejected = right bytes, no version readable; crc_mismatch with bad_windows > 0 = sections lost
sw_download.<crc_olt|crc_ours> s?
sw_download.crc_ok b?
sw_download.kept b
sw_download.<not_kept|path> s?
sw_download.capture s v=none|writing|kept|not_kept|dropped|removed m=the copy kept in RAM; capture_reason: memory_admission | memory_pressure | memory_unknown | capture_error | download_ended | empty_image — whether a copy is kept changes nothing the OLT sees
sw_download.capture_reason s?
sw_download.capture_mem_kb i?
sw_download.sha256 s? p
sw_download.uimage o?
sw_download.uimage.magic_ok b
sw_download.uimage.<arch|os|type|comp|time|data_size|load|entry|header_crc|data_crc> i
sw_download.uimage.name s p
sw_download.<image_format|version_source|version_why> s?
sw_download.cramfs o?
sw_download.cramfs.offset i
sw_download.cramfs.endian s
sw_download.cramfs.<fs_size|files> i
sw_download.<version|tail24> s? p
sw_download.<start_up_s|end_up_s|start_wall_s|end_wall_s> i?
pretend.active b m=the module REPORTS the OLT's image as running / committed (ME 7); it never installs it
pretend.<running|committed> i?
pretend.images[].instance i
pretend.images[].<version|sha256> s p
pretend.images[].size i
pretend.since_wall_s i?
remote_control.watching b
remote_control.dropped i
remote_control.items[].class i m=writes the OLT sent on a remote-control class (ME 245, 65437): recorded, never carried out
remote_control.items[].<instance|action|n|first_s|last_s> i
remote_control.items[].olt s? p
logical_id_check.status i? v=0-4 m=the OLT's own verdict on the LOID: 0 not checked · 1 accepted · 2 unknown LOID · 3 wrong password · 4 another ONU uses it; null = it wrote none
logical_id_check.meaning s?
logical_id_check.n i
logical_id_check.<first_s|last_s> i?

[doc.olt_asked] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/olt_asked.json | key olt_asked
since_s i m=the record began (omcid's start)
rule s v=default|strict|promiscuous m=the answer rule in force (doc:omcid persona)
persona s?
requests i
retransmitted i m=the same TCI again (an answer lost or late)
mib_resets i
last_reset_s i?
totals.<carried_out|kept|as_oem|refused|owner> i
rows_dropped i
rows_evicted i m=carried_out rows replaced (192 rows full)
classes_dropped i
asked[].class i
asked[].name s?
asked[].action s m=the message type's name (create, set, get, test, mib_reset ...); mt its number
asked[].mt i
asked[].answer s v=carried_out|kept|as_oem|refused|owner m=kept = answered done, never driven; as_oem = answered as the operator's device would; owner = a row of gpon.onu.persona_answer answered it, nothing carried out
asked[].result i? m=the OMCI result the OLT got (null: none asked)
asked[].why s? v=processing|not_supported|parameter|unknown_class|unknown_instance|busy|exists|attribute|other|driver|memory|mib_full|oem_refuses|own_entity|oem_lacks_class m=refused only: driver/memory/mib_full = did not fit; oem_refuses = the stock ONT refuses it too; own_entity = ME 2/7/256/257; oem_lacks_class = the stock ONT lacks the class; else the result's meaning
asked[].<n|first_s|last_s> i
asked[].instances o m=the first 4
asked[].instances[] i
asked[].instances_more b
asked[].after o? m=refused only: the OLT's next request: the same (retried), a MIB reset (reset), other (moved_on); last_before_reset = the newest refusal before a reset
asked[].after.<retried|moved_on|reset|last_before_reset> i
asked[].row s? m=the gpon.onu.persona_answer row that answered these requests; null on every other entry
expects[].class i
expects[].name s?
expects[].read o m=attribute number -> times read
expects[].read{} i
expects[].written o m=attribute number -> times set
expects[].written{} i
expects[].<creates|deletes|tests> i
expects[].test_select o m=each distinct Test's first content byte
expects[].test_select[] i
expects[].test_select_more b
expects[].<first_s|last_s> i

[doc.library] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/library.json | bare
v i
devices[].name s m=what gpon.onu.persona and try profile:NAME take (besides auto and generic)
devices[].label s? p
devices[].oem s?
devices[].evidence s? v=model|maker|provisional
devices[].evidence_from l?
devices[].evidence_from[] s
devices[].lines i m=lines it is proven on
devices[].operators[] s
devices[].stack s?
devices[].template b m=it brings its own MIB template
devices[].auto b m=the configured vendor / equipment ID chooses it without being named
devices[].local b m=an installed export (/etc/omci-ng/profiles/x_NAME.json): name and label only
devices[].label_values o?
devices[].label_values.<vendor_id|equipment_id|ont_version|sw_version|sw_version2> s?
devices[].router_advice b
stacks[].name s
stacks[].<label|maker|stack> s?
stacks[].prefixes[] s m=the serial maker codes whose default stack it is
quirks[] s m=quirks[] / facts[] / actions[] = the words the persona_quirk, persona_fact and persona_answer rows take
<facts|actions>[] s

[doc.unit_env] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng unit_env plan --json | key unit_env
version i
verb s
archive.snapshot s
archive.<snapshot_why|image> s?
unit.same b
unit.<basis|calibration|chip|factory_serial> s
unit.<chip_read|conflict> b
identity.restored b
identity.refused s?
files.<kept_own|edited>[] s
files.<installed|skipped|failed> i
env[].<name|class|action|reason> s
conflicts[] s
uboot_refused s?
env_write.changes i
env_write.<attempted|written> b
env_write.error i?
env_write.why s?
<ui_menu|eeprom|result> s

[doc.unit_env_vars] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng unit_env plan --json | key unit_env_vars
version i
vars[].<name|class> s
vars[].in_snapshot b
vars[].<same_module|other_module> s

[doc.unit_env_reset] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/unit_env_reset.json | key unit_env_reset
version i
<verb|boot> s
slot.<running|committed> i?
marker.present b
marker.<slot|stage> i?
marker.this_slot b
<serial|eeprom> s
lct.<address|netmask> s
other_slot.<asked|present> b
other_slot.slot i?
other_slot.erased b
other_slot.blocks i
overlay.<present|erased> b
overlay.blocks i
env[].<name|class|action|reason> s
env_write.changes i
env_write.<attempted|written> b
env_write.error i?
env_write.why s?
refused s?
result s

[doc.unit_env_envtest] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/unit_env_envtest.json | key unit_env_envtest
version i
<verb|mode> s
patterns[] s
gate.state s
gate.ok b
gate.refused s?
device.<blocks|block_size> i
device.booted i?
device.copies[].<copy|block> i
device.copies[].valid b
device.copies[].flag i
rebuild.<vars|used|residue> i
rebuild.refused s?
blocks[].block i
blocks[].role s
blocks[].holds_data b
blocks[].result s
blocks[].<patterns|erase_ms|program_ms> i
blocks[].slow b
blocks[].why s?
env_write.writes i
env_write.error i?
env_write.why s?
refused s?
result s

[doc.unit_env_calgate] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng unit_env calgate --json | key unit_env_calgate
version i
<verb|state> s
valid b
refused s?
result s

[doc.stick_id] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omng stick_id --json | key stick_id
version i
board.verdict s
board.<id|name> s?
board.<models|fits>[] s
board.uboot.read b
board.uboot.dev s?
board.uboot.bytes i?
board.uboot.<sha256|release|match> s?
board.flash_map.source s
board.flash_map.mtdparts s?
board.flash_map.sizes_k[] i?
board.flash_map.match s?
board.converted b m=true = this board's U-Boot with the flash map and boot settings of its layout conversion (the G-010S-A after g010sa.sh): the map is that conversion's, never another board's
board.built_for s?
board.built_for_differs b
board.model s? m=the one name to call this unit by: the board's model whose maker the factory marks name, else the only model its EEPROM fits; null = not decided (board.name stands)
board.model_basis s? v=maker|eeprom
eeprom.<verdict|basis|record> s
eeprom.probe s?
eeprom.<record_a0|status_a0> i?
eeprom.bus_acks l?
eeprom.bus_acks[] s m=the addresses 0x50-0x57 that answered the boot's EEPROM check on the module's own I2C bus (i2c-0, GPIO 37/38); null = not recorded
safety s
maker.verdict s
maker.<vendor|name|aka> s?
maker.marks[].<id|vendor> s
maker.marks[].name s?
maker.marks[].text s
maker.gserial_vendor s?
maker.gserial_unexpected b
maker.swlog_entries i
maker.swlog_version s?
user_set.<nserial_vendor|nserial_vendor_name> s? p
user_set.<mac_oui|mac_oui_name> s?
user_set.<eeprom_vendor|eeprom_part_number|image_name|image0_version|image1_version> s? p
user_set.preboot s?
env.readable b
env.source s?
env.entries i
errors[] s
cost_ms i

[doc.boot] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/boot.json | key boot
complete b
incomplete s?
steps[].stage s v=early|chain|lan|ocal|stop
steps[].<id|name|replaces> s
steps[].start_ms i m=monotonic ms at the step's start
steps[].ms i
steps[].result s
steps[].rc i
refused[].stage s
refused[].key s m=a driver option of the start-up the option registry refused; refused[].used is the value the start-up gave the driver instead
refused[].<value|used|why> s

[doc.assist] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src omci_assist --json | bare
version i
time_s i?
error s
stages[].id s
stages[].state s v=ok|warn|err|wait|unknown m=five stages in order: light, registered, omci, service, traffic (codes: help assist)
stages[].code s
stages[].text s p
stages[].facts ->assist_facts
olt o?
olt.known b
olt.<vendor_id|vendor_name|equipment_id|version> s? p
olt.raw o?
olt.raw.<vendor_id|equipment_id|version> s? p
olt.alu o?
olt.alu.<platform|release|bytes> s? p
findings[].<id|code> s
findings[].severity s v=err|warn|info
findings[].stage s
findings[].<text|detail> s p
findings[].applied b m=its fix is applied now (applied_mode: how)
findings[].applied_mode s?
findings[].quiet b? m=present and true = it only explains how the module answers the OLT: not a fault
findings[].facts ->assist_facts
findings[].evidence[].code s
findings[].evidence[].text s p
findings[].evidence[].facts ->assist_facts
findings[].fix ->assist_fix
remedies.table.<rows|active> i
remedies.table.error s?
remedies.signals.reset_loop b
remedies.signals.<deactivations|refused_writes> i
remedies.matched[].<id|state> s
remedies.matched[].why s?
applied_fixes[].id s
applied_fixes[].code s?
applied_fixes[].kind s
applied_fixes[].<tier|time_s> i?
applied_fixes[].mode s?
attempts[] o m=omci_assist --json only (the report's assist.json): the re-registrations the assistant and the agent API made in the last 24 h, oldest first (help safety: attempts)
attempts[].time_s i m=wall clock (epoch s)
attempts[].age_s i
attempts[].by s v=assistant|agent
attempts[].id s
attempts[].what s v=apply|undo
attempts[].outcome s v=accepted|refused|pending|unknown
guard o?
guard.enabled b
guard.blocked[].what s
guard.blocked[].time_s i?
recording o?
recording.available b
recording.held i?
recording.records i? m=OMCI messages the diagnosis read (null: none read, reason says why)
recording.reason s?
inputs o?
inputs.missing[] s m=documents the diagnosis could not read (not_running: their writer is down): its verdicts are then weaker
inputs.not_running[] s
refusals[].direction s?
refusals[].class i
refusals[].<instance|action> i?
refusals[].result i
refusals[].clock_s i?
refusals[].<source|meaning> s
refusals[].harmless b m=refusals[] = the newest refused answers, each with its meaning; harmless = a refusal with a known harmless meaning; maker_too = the maker's own devices refuse it too
refusals[].maker_too b
refusals[].text s p

[doc.agent] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/agent.json | key agent
enabled b
open o?
open.id s
open.state s v=applying|trial|reverting|kept
open.by s?
open.note s? p
open.started_s i? m=wall clock (epoch s)
open.revert_in_s i?
open.verdict s v=pending|settling|held|better|same|worse|no-signal
open.changes[].target s
open.changes[].kind s v=uci|env|service|file|cancel|profile|door
open.changes[].effect s? v=reregister|live|next_boot|uboot|action|ui|none|unknown
open.changes[].credential b
open.changes[].<old|new> s? p
open.changes[].text s?
open.changes[].door s? v=goi_config|uboot|slot|identity|wipe
open.changes[].outcome s? v=restored|changed-since|revert-failed
history[].id s?
history[].kind s? v=experiment|action|run
history[].by s?
history[].by_close s? v=person|timer|boot|switch
history[].note s? p
history[].<started_s|closed_s> i? m=wall clock (epoch s)
history[].outcome s? v=kept|reverted|partly|revert-failed|apply-failed|done
history[].verdict s? v=held|better|same|worse|no-signal|undecided|too-short|no-effect
history[].why s?
history[].revertible b
history[].action s?
history[].rc i?
history[].argv s? p
history[].changes[].target s
history[].changes[].kind s v=uci|env|service|file|cancel|profile|door
history[].changes[].effect s? v=reregister|live|next_boot|uboot|action|ui|none|unknown
history[].changes[].credential b
history[].changes[].<old|new> s? p
history[].changes[].text s?
history[].changes[].door s? v=goi_config|uboot|slot|identity|wipe
history[].changes[].outcome s? v=restored|changed-since|revert-failed
history[].olt o?
history[].olt.says s? m=what the OLT did before vs after the trial, in one sentence (counts and the two windows' lengths)
history[].olt.before o?
history[].olt.before.window_s i? m=the window before the apply: as long as the trial's time (at most 1800 s)
history[].olt.before.mib_resets i? m=the OLT's MIB reset requests in the window (the OMCI recording)
history[].olt.before.mib_uploads i?
history[].olt.before.writes i? m=the OLT's Create / Delete / Set / Set-table requests in the window
history[].olt.before.answers i?
history[].olt.before.refused i? m=the module's answers with a result other than 0 in the window
history[].olt.before.ploam i? m=the PLOAM state at the window's end
history[].olt.before.internet_services i?
history[].olt.before.delivered i? m=the internet services that reach the router at the window's end
history[].olt.before.provisioned b?
history[].olt.after o?
history[].olt.after.window_s i? m=the apply to the close
history[].olt.after.<mib_resets|mib_uploads|writes|answers|refused|ploam|internet_services|delivered> i?
history[].olt.after.provisioned b?
kept i

[doc.drops] fields
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
src /var/run/omci-ng/drops.json | key drops
<kept|recorded|replaced|before_ms|after_ms|max_ms|now_ms> i
wall_now s?
<wall_off_ms|restarts|samples_5s_taken> i
memory_low b
records[].id i
records[].state s v=open|closed
records[].trigger s v=o5_exit|host_link_down m=what opened the record: the PLOAM state left O5, or the host link (UNI) went down
records[].mono_ms i
records[].wall s? m=UTC time of mono_ms by the clock as the document was written
records[].from i m=o5_exit: the state left (5); host_link_down: the link word before (non-zero = up)
records[].to i m=o5_exit: the state entered (0-7: 2 = the OLT deactivated, 6 = signal lost); host_link_down: 0
records[].port i?
records[].exits i m=O5 exits inside the window (a second exit extends it: 120 s after the last, 600 s after the first at most)
records[].<link_drops|last_trigger_ms|start_ms|end_ms> i
records[].closed_ms i?
records[].restarted b m=omci_ngd restarted while the record was open: entries of that gap are missing
records[].wall_off_ms i
records[].clock_moved_ms i m=the clock moved since the record's last update (NTP set or stepped it)
records[].timeline[].mono_ms i
records[].timeline[].wall s?
records[].timeline[].<state|previous> i
records[].ploam[].mono_ms i
records[].ploam[].wall s?
records[].ploam[].<last_ms|count> i
records[].ploam[].dir s v=ds|us
records[].ploam[].id i
records[].ploam[].name s
records[].ploam[].onu_id i?
records[].ploam[].secret b
records[].ploam[].info s m=the decode; an Assign_ONU-ID / Serial_Number_Mask / Disable_Serial_Number adds target=self|other|unknown: whether the serial was this module's
records[].ploam[].maker s? m=the 4-letter maker code of the serial the message carried (never the serial)
records[].alarms[].mono_ms i
records[].alarms[].wall s?
records[].alarms[].<source|kind> s
records[].alarms[].code i
records[].alarms[].name s
records[].alarms[].set b
records[].link[].mono_ms i
records[].link[].wall s?
records[].link[].kind s
records[].link[].<port|index|old|new|speed|duplex> i?
records[].optic_states[].mono_ms i
records[].optic_states[].wall s?
records[].optic_states[].state i
records[].optic_states[].name s
records[].omci[].mono_ms i
records[].omci[].wall s?
records[].omci[].last_ms i
records[].omci[].count i m=messages in this entry: a stream of MIB upload next / Get all alarms next / Get next / Download section is one entry
records[].omci[].seq i
records[].omci[].dir s v=ds|us
records[].omci[].<tid|action> i
records[].omci[].action_name s?
records[].omci[].<ar|ak> b
records[].omci[].<cls|inst> i
records[].omci[].result i?
records[].omci[].result_name s?
records[].omci[].mask i?
records[].omci[].origin s?
records[].omci[].<flags|len> i
records[].<samples_5s|samples_min> ->drop_samples
records[].lost.<timeline|ploam|alarms|link|optic_states|omci|omci_unreadable|samples_5s|samples_min> i

[doc.defs] shared objects the doc.* topics point at (->NAME)
L: path type [class] [u= v= m=]; i int n number s string b bool x int|str, ? or null; o o? l? a member; ->NAME in doc.defs; <x|y> each; class p personal s secret own (none: diagnostic). More, and what the document holds, who writes it and when: help docs
assist_facts.<delivered|not_delivered|unclear> i?
assist_facts.router_point o?
assist_facts.router_point.<class|inst> i
assist_facts.router_point.source s?
assist_facts.router_point.held b
assist_facts.router_point.why s
assist_facts.router_point.plan[].<port|bridge|class|inst> i
assist_facts.router_point.plan[].present b
assist_facts.router_point.plan[].services i
assist_facts.gems[] i
assist_facts.<id|role> s?
assist_facts.<forwarded|arrived|channels|accepted|stored|stored_writes|unlisted> i?
assist_facts.<lost|duplicates|carried_by>[] s
assist_facts.requests[].<class|instance> i
assist_facts.requests[].action s?
assist_facts.requests[].count i
assist_facts.names[].class i
assist_facts.names[].name s?
assist_facts.<name|label|accept> s?
assist_facts.action x?
assist_facts.actions[] s
assist_facts.<age_s|ago_s> i?
assist_facts.alu_profile b?
assist_facts.alu_release.<platform|release|tables> s
assist_facts.answer s?
assist_facts.answers i?
assist_facts.attributes[] i
assist_facts.basis s?
assist_facts.<before_resets|bits> i?
assist_facts.case s?
assist_facts.check[].class i
assist_facts.check[].instance i?
assist_facts.check[].action s
assist_facts.check[].mask i?
assist_facts.check[].attributes[] i
assist_facts.check[].answer s
assist_facts.check[].<result|sends> i?
assist_facts.check[].owner s?
assist_facts.chosen l?
assist_facts.chosen[].gem_ports[] i
assist_facts.chosen[].<mapper|path|vid> i
assist_facts.class i?
assist_facts.classes[].class i
assist_facts.classes[].kind s
assist_facts.classes[].reads i
assist_facts.classes[].stick_item b
assist_facts.classes[].writes i
assist_facts.collides b?
assist_facts.collisions[].in_effect[].gem_ports[] i
assist_facts.collisions[].in_effect[].<mapper|path|vid> i
assist_facts.collisions[].mappers[] i
assist_facts.collisions[].me171 i
assist_facts.collisions[].paths[].gem_ports[] i
assist_facts.collisions[].paths[].<mapper|path> i
assist_facts.collisions[].paths[].vid x?
assist_facts.collisions[].<prio|split> s
assist_facts.collisions[].tag_added b
assist_facts.collisions[].vids[] i
assist_facts.collisions[].vlan i
assist_facts.<conflicts|count|current|cycles|cycling_s> i?
assist_facts.decided_by s?
assist_facts.<delay_s|down_kbps|down_kbps_as_kbit|down_pps|dropped> i?
assist_facts.error_classes[] i
assist_facts.<errors|failed|failed_requests> i?
assist_facts.<fallback|field> s?
assist_facts.fields[].<field|option> s
assist_facts.fields[].sent s p
assist_facts.fields[].seq i
assist_facts.fields[].setting s p
assist_facts.fields[].from s?
assist_facts.<first_s|first_time_s> i?
assist_facts.<fix_applied_as|g988_name> s?
assist_facts.gem_index i?
assist_facts.gem_indices l?
assist_facts.gem_indices[] i
assist_facts.gem_port i?
assist_facts.gem_ports[] i
assist_facts.granted b?
assist_facts.group s?
assist_facts.groups[].classes i
assist_facts.groups[].gem_ports[] i
assist_facts.groups[].<id|kind|role> s
assist_facts.guard i?
assist_facts.harmless b?
assist_facts.harmless_refused[] i
assist_facts.has s?
assist_facts.high_dbm i?
assist_facts.how s?
assist_facts.id_assigned b?
assist_facts.identity_reads l?
assist_facts.<identity_reads|identity_refused>[] i
assist_facts.in_effect s?
assist_facts.<includes_page|incomplete> b?
assist_facts.<instance|iop_mask> i?
assist_facts.<iop_source|iopmask> s?
assist_facts.isp s? p
assist_facts.items[].class i
assist_facts.items[].name s?
assist_facts.items[].instance i
assist_facts.items[].action s?
assist_facts.items[].cause s? v=driver|memory|mib_full m=omcid.refused: why the module could not carry out the OLT's request (the hardware had no room, short of memory, no room for another item)
assist_facts.items[].count i
assist_facts.asked i? m=omcid.accepted: the OLT's questions about items the module does not have, answered as a device that has them would
assist_facts.kind s?
assist_facts.<last_s|last_time_s> i?
assist_facts.limits[].dir s
assist_facts.limits[].<kbps|kbps_as_kbit> i
assist_facts.limits[].service s
assist_facts.limits[].<td|via> i
assist_facts.listed_in_mock_mibs b?
assist_facts.loops i?
assist_facts.los b?
assist_facts.los_source s?
assist_facts.low_dbm i?
assist_facts.<maker_answers_done|maker_refuses> b?
assist_facts.<mask|max_instance> i?
assist_facts.meet.ethertype x?
assist_facts.meet.inner_prio i
assist_facts.meet.inner_tpid_de x?
assist_facts.meet.<inner_vid|tags> i
assist_facts.<messages_down|mgmt_vlan|mib_resets|mib_uploads> i?
assist_facts.missing[] s
assist_facts.mode s?
assist_facts.mode_mismatch b?
assist_facts.<multicast|multicast_services> i?
assist_facts.not_running[] s
assist_facts.o5_leaves_10min i?
assist_facts.observed.down_kbps i
assist_facts.observed.gem_ports[] i
assist_facts.observed.group s
assist_facts.observed.<samples|up_kbps|window_s> i
assist_facts.offer i?
assist_facts.olt s? p
assist_facts.olt_fw_guard s?
assist_facts.olt_known b?
assist_facts.olt_vendor s? p
assist_facts.on b?
assist_facts.<on_our_port|onu_id> i?
assist_facts.<outcome|outranked> s?
assist_facts.<over|overridden> b?
assist_facts.owner s?
assist_facts.revert_after_s i?
assist_facts.signature s?
assist_facts.remedy_evidence[] s
assist_facts.pairing[].gem_ports[] i
assist_facts.pairing[].<mapper|path|vid> i
assist_facts.pairs[].me171 i
assist_facts.pairs[].meet.ethertype x?
assist_facts.pairs[].meet.inner_prio i
assist_facts.pairs[].meet.inner_tpid_de x?
assist_facts.pairs[].meet.<inner_vid|tags> i
assist_facts.pairs[].rules[] i
assist_facts.pairs[].service s
assist_facts.<paths|ploam_timeout_1_ms|pointer|devices> i?
assist_facts.device s?
assist_facts.unknown i?
assist_facts.advice[].kind s
assist_facts.advice[].required b
assist_facts.advice[].evidence s?
assist_facts.advice[].<lines|vid> i?
assist_facts.advice[].tagged b?
assist_facts.advice[].<proto|text|form> s?
assist_facts.advice[].<v|bytes> i?
assist_facts.previous_alloc i?
assist_facts.prio s?
assist_facts.profile s? p
assist_facts.programs[] s
assist_facts.<quick|raise_ms> i?
assist_facts.reached.gem_port i
assist_facts.reached.source s
assist_facts.reached.up_kbps i
assist_facts.reads i?
assist_facts.reason s?
assist_facts.recording b?
assist_facts.<refused|refused_shown|resets|result> i?
assist_facts.rules[] i
assist_facts.rx_dbm n?
assist_facts.rx_source s?
assist_facts.<samples|secs|sends> i?
assist_facts.sent s? p
assist_facts.seq i?
assist_facts.serial_sent b?
assist_facts.service.roles[] s
assist_facts.service.router s
assist_facts.services[].delivered s
assist_facts.services[].ds[].<olt_vid|router_vid> x?
assist_facts.services[].down_kbps i
assist_facts.services[].gems[] i
assist_facts.services[].role s
assist_facts.services[].us[].olt_vid x?
assist_facts.services[].us[].pcp i?
assist_facts.services[].us[].router_vid x?
assist_facts.services[].why s
assist_facts.services[].gem_index i
assist_facts.services[].gem_indices[] i
assist_facts.services[].gem_port i
assist_facts.services[].gem_ports[] i
assist_facts.services[].id s
assist_facts.services[].<idle|multicast> b
assist_facts.services[].prio i?
assist_facts.services[].provisioned b?
assist_facts.services[].roles[] s
assist_facts.services[].router s?
assist_facts.services[].<source|text> s
assist_facts.services[].unfollowed[] i
assist_facts.services[].<up_kbps|vid> i
assist_facts.setting s? p
assist_facts.setting_used b?
assist_facts.settings[] s
assist_facts.<silence_s|since_o5_s|since_s|slot> i?
assist_facts.<source|split> s?
assist_facts.splittable b?
assist_facts.state x?
assist_facts.status i?
assist_facts.stick_item b?
assist_facts.stop s?
assist_facts.<t1|t2|t3> i?
assist_facts.tag_added b?
assist_facts.<tcont|time_s> i?
assist_facts.tvlan_set b?
assist_facts.<uni|uni_class|unicast|untagged_services|up_kbps|up_kbps_as_kbit|up_pps> i?
assist_facts.<upstream|upstream_reason> s?
assist_facts.uvlan x?
assist_facts.valid b?
assist_facts.<veip|verdicts> i?
assist_facts.<version_empty|version_set> b?
assist_facts.vid i?
assist_facts.vids[] i
assist_facts.virtual s?
assist_facts.virtuals[] s
assist_facts.vlan i?
assist_facts.wants s?
assist_facts.watching b?
assist_facts.<what|why> s?
assist_facts.<window_s|write_errors|writes|written> i?
assist_facts.your_vlan_settings b?
assist_fix o?
assist_fix.kind s
assist_fix.tier i?
assist_fix.<effect|risk|label_code|label|tier_label> s?
assist_fix.<observe_first|counts_attempts> b
assist_fix.remedy s
assist_fix.revert_after_s i
assist_fix.keep_if_held b
assist_fix.<ask|optional|device_fields|items>[] s
assist_fix.uci[][] s? p
drop_samples.period_ms i
drop_samples.mono_ms[] i
drop_samples.wall_first s?
drop_samples.m["pon.<state|los>"][] i?
drop_samples.m["optic.<rx_nw|tx_nw|bias_ua>"][] i?
drop_samples.m["gtc.<bip_ps|hec_uncorr_ps|fec_uncorr_ps|drop_ps>"][] i? u=0.001/s
drop_samples.m["pon.us_grant_kbps"][] i?
drop_samples.m["uni.<link|speed_mbps|rx_kbps|tx_kbps>"][] i?
drop_samples.m["cpu.util_pm"][] i? u=permille
drop_samples.m["mem.avail_kb"][] i?
sfp_thr_qp.unit s
sfp_thr_qp.high_alarm.raw i
sfp_thr_qp.high_alarm.value n
sfp_thr_qp.high_alarm.dbm n?
sfp_thr_qp.low_alarm.raw i
sfp_thr_qp.low_alarm.value n
sfp_thr_qp.low_alarm.dbm n?
sfp_thr_qp.high_warning.raw i
sfp_thr_qp.high_warning.value n
sfp_thr_qp.high_warning.dbm n?
sfp_thr_qp.low_warning.raw i
sfp_thr_qp.low_warning.value n
sfp_thr_qp.low_warning.dbm n?

