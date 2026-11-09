omng agent: API for an AI agent on this GPON ONT SFP module (a Lantiq FALC ON stick, Peter-Pon OpenWrt firmware; which board: help about). Text = records; each topic opens with L: (its legend; "-" = none/absent).
RULE: change the module ONLY via `omng agent try` (a trial: reverts by itself unless `omng agent confirm`). A refusal that needs the owner's consent (rc 3: a one-way door, a re-registration limit) says what to ask the owner, the sentence to tell them, then the flag: pass it only after the owner agrees.
Read topics: omng agent help TOPIC[,TOPIC...] (--all = all; --json). HTTP: omci.agent help {"args":["TOPIC"]}. Index (L: topic bytes scope):
start 2318 the first calls and the last ones (workflow)
about 6153 what the module is: two sides, five stages, who does what
inspect 2095 read-only programs (beyond get): what each shows, its arguments; run with omng agent inspect
verbs 17679 every verb: arguments, options, exit codes, reply codes, side effects
exit 1566 exit codes and the reply envelope
targets 4111 what get reads and try writes (TARGET grammar)
safety 16038 the trial: what reverts it, verdicts, doors, attempt limit, privacy
keys 8391 every option of the module's registry: effect of a change, owner, format
keys.meaning 14131 what each option of the registry means (and its default)
docs 5594 every status document: source, writer, cadence (fields: doc.NAME)
events 3069 omng agent events: every kind and its fields
assist 16139 the Connection assistant's codes: stages, findings, evidence, fixes, results
diagnose 6813 symptom -> what to read -> what it means (analysis order: light, registration, OMCI, services, traffic)
issue 1554 drafting a GitHub issue for the firmware's maintainers (omng agent issue)
http 3351 the same API over HTTP (no ssh): login, call, methods, the error codes you meet
files 1680 where things are on the module
terms 2295 GPON / G.988 terms: O-states, PLOAM messages, OMCI actions and results, optic states
me 3724 OMCI managed-entity class names (G.988) the recording decoder knows
doc.NAME (bytes): doc.cred_change(1130) doc.monitor(1865) doc.sfp_i2c(4843) doc.omci_ngd(4859) doc.ngd_events(4667) doc.live(7659) doc.live_slow(4889) doc.live_inv(1149) doc.qos_hw(2885) doc.vlan_hw(4386) doc.slot_inspect(1377) doc.uboot_inspect(1632) doc.mib(4024) doc.qos_prov(2916) doc.us_grant(2135) doc.mgmt_probe(1351) doc.flash_health(3244) doc.flash_test(1778) doc.flash_map(2448) doc.service_map(11344) doc.tv(4379) doc.slot_verify(1843) doc.omcid(10242) doc.omci_stats(2560) doc.olt_requests(3729) doc.unit_env(1353) doc.unit_env_vars(844) doc.unit_env_reset(1346) doc.unit_env_envtest(1370) doc.unit_env_calgate(790) doc.stick_id(1873) doc.boot(1199) doc.assist(4486) doc.agent(2061) doc.drops(4509) doc.defs(12583)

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
8 omng agent try CHANGE | the trial (help safety); watch: events --since CURSOR --wait 20, status (verdict)
9 omng agent confirm | keep what worked; omng agent revert = undo now
end omng agent report | the logger packs /tmp/pon_report.tgz now; tell the user the file (LuCI PON Logger: download; or ssh root@MODULE cat /tmp/pon_report.tgz > pon_report.tgz; scp needs -O: no SFTP server) and to send it to the firmware's maintainers
bug omng agent issue --symptom "the user's words" | drafts a GitHub issue (help issue); search the existing issues first; the USER submits it
end switch off | remind the user to switch agent access off (LuCI PON Logger, or uci set omci_agent.main.enabled=0; uci commit omci_agent; /etc/init.d/omci_agent reload); switching off reverts an open trial
never leave a trial open | confirm what works, revert the rest
never send the user elsewhere for an answer | this module replaces the operator's ONT: every answer is in the module

[about] what the module is: two sides, five stages, who does what
L: k v
what GPON ONT on an SFP stick (Lantiq FALC-ON SoC, MIPS 34Kc, 64 MB RAM, 16 MB SPI flash, 2 firmware slots image0/image1); replaces the operator's ONT; Linux (OpenWrt)
board one image runs on several FALC ON sticks (Huawei MA5671A, Nokia G-010S-P, FS GPON-ONU-34-20BI, ...); which one: inspect -- stick_id --json (board.name; help doc.stick_id)
side.pon fibre to the operator's OLT (1490 nm down, 1310 nm up laser)
side.host the router's SFP cage = the LAN you reach the module on (address: LuCI / network.lct.ipaddr); break it and you lose the module: use --heartbeat
stage.1 light: the fibre carries signal (pon.los false, pon.rx_dbm about -8..-27)
stage.2 registration: PLOAM states O1..O7 (help terms); O5 = registered and working; the OLT checks serial (gpon.onu.nSerial), PLOAM password, LOID pair
stage.3 OMCI: the OLT reads the module's identity (ONU-G, ONU2-G, software image) and writes its MIB (managed entities)
stage.4 services: omcid compiles the OLT's MIB into the Service Map (GEM ports, T-CONTs, VLAN rules, the router point) and programs the packet engine
stage.5 traffic: frames pass between fibre and router
d.omcid OMCI daemon: answers the OLT, owns the MIB (template /etc/mibs, OLT edits), writes omcid.json, omci_stats.json, service_map.json, tv.json, olt_requests.json, the OMCI recording omci.log; ubus object omcid
d.omci_ngd status daemon: ngd.json (doc:omci_ngd), events.json (doc:ngd_events: PLOAM state / message, alarm, link, optic rings), drops.json (doc:drops: a record frozen at every exit from O5 and every host-link drop), live_now.json (doc:live, the newest 1-s sample while a LuCI page watches) and the minute history (omng agent live), sfp_i2c.json (its EEPROM module); ubus object omci_ngd
d.monitor line watchdog: LOS, laser TX check, reboot policy; monitor.json
d.config_onu applies settings (LuCI Save & Apply, uci commit triggers) and runs the bring-up (config_onu boot); boot.json
d.omci_assist the Connection assistant: diagnosis + one-call fixes (help assist)
d.pon_watch the PON logger: packs reports /tmp/pon_report.tgz; guide for a report reader /usr/share/pon_watch/README.md
d.sfp_i2c the SFP EEPROM (SFF-8472 A0h/A2h) the router reads, emulated by the SoC; identity fields from /etc/config/sfp_eeprom
store.uci /etc/config/{gpon,sfp_eeprom,network,omci_agent,pon_watch,...}: settings (help keys)
store.env U-Boot environment (fw_printenv): boot settings, the laser calibration goi_config (unique per module), credential anchors nSerial/nPassword
store.run /var/run/omci-ng/*.json: status documents, RAM, die at reboot (help docs)
reach status.reach = where ssh (22) and the web / HTTP door (80, 443) are accepted, per interface, off the LIVE firewall (source live: the kernel's ruleset, nft -j list ruleset, every input filter chain evaluated for a new TCP connection; firewall on|not-loaded) — source configuration only when the live ruleset cannot be read (the configuration fw4 loads: firewall on|disabled|unreadable); each port open|some sources (an accept behind a condition: a source address, a family)|closed; configuration_differs = the configuration would make another port open or closed (it applies at the firewall's next reload); null: no network configuration; the PON side (host, mgmt) is never meant to reach it
services state services.list = one row per service of omcid's Service Map: delivered yes|no|unknown + why (the set-up's, not the frames': a TV row says traffic seen|not_seen|unknown = TV frames counted passing the module to the router, null elsewhere; doc:service_map adds per service: purpose internet|tv|voice|management, decision, reason when not delivered, router.vid = what the router sends, delivery{choice,by,olt_vid} = how it reaches the router and whose choice that is, ip_host{} when the OLT ends it at the module's own IP host); every service the OLT sets up goes to the router (as the OLT set up the router's port, else as the operator sends it; the owner may change it); what stays on the module says why (reason needs_uni|needs_phone|needs_rf|module_ip_host, ip_host.kept); vlans = the router VID <-> OLT VID pairs it carries (a number, any, untagged; router null = not towards the router), dir both|up|down; gems = its GEM ports, each with its T-CONT's Alloc-ID (null: none). Tie a VLAN to a GEM port only through its row (a multicast row may name the same T-CONT); router_point = the module's port the router's LAN is on, source plan (the OLT's own port there) | routed (the OLT put its services on a port the module lacks: carried through this one) | module (no service on a UNI-side port yet), held true = kept because traffic passed, plan[] = the OLT's UNI-side ports with their services (uni_type / veip_layout only shape what the OLT sees); cut true = rows / pairs left out (get doc:service_map has all, with the pcp / ethertype filters)
rules none: there is no rules engine and no rule file is read. The rule files and settings an older firmware left (/etc/omci-ng/rules.d, /etc/config/omci_rules) are removed at the first start after the upgrade or a restore, each removal in the system log; what omcid answers the OLT comes from the persona library (/usr/share/omci-ng/personas.json + the overlay, try persona:), omcid's default policy, the MIB template and the gpon settings (help keys): by default the module answers as the device the identity names (gpon.onu.persona chooses another, or generic: none), else the stock ONT of the serial's maker, a request it cannot carry out answered done and kept (doc:omcid persona)
lang LuCI ships in English; another language is one package, luci-i18n-peterpon-LANG, the user installs in LuCI System > Software > Upload Package (an upgrade drops it). get uci:luci.main.lang = LuCI's language; try uci:luci.main.lang=LANG switches among installed ones; run -- apk add FILE | apk del luci-i18n-peterpon-LANG (recorded, not a trial; FILE must be on the module)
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
also omng agent get me:CLASS[.INST[.ATTR]] (one ME), get driver:onu VERB (a driver getter), trace --last 50 (the OMCI messages); a driver setter changes state: run
also omng gtop / omng otop are live screens (a tty): ssh only

[verbs] every verb: arguments, options, exit codes, reply codes, side effects
L: "v NAME KIND IMPL ARGS": KIND r=read w=write(API on; recorded) s=system-only (never call); IMPL c=C program u=ucode. Indented: do=what; o=OPTION TYPE DEFAULT MEANING (TYPE f=flag, u:LO-HI=integer in that range (cfg:OPT = /etc/config/omci_agent main.OPT), s=text, s:N=text <= N chars, e:A|B=one of); rc=exit codes (help exit); c=reply `code` values; out=JSON reply members beside ok,code,error,rc ({} nested, [] list); fx=side effects. Every verb also takes --json (one JSON object on stdout) and --help.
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
 out version enabled http guide_path login{user,ready,idle_off_s,off_in_s} reach{source,firewall,reachable_from,interfaces[]{interface,device,zone,ssh,http,https},configuration_differs} open{id,state,revert_in_s,verdict,changes_n,across_reboot,keep_if_held} timer attempts_24h journal{bytes,entries} history[]
 fx none; answers while the API is off; history[] = the last 10 history entries (help docs: doc.agent history[]); login.off_in_s = seconds until the idle switch-off (null: not counting); the token is never in it; reach: help about (reach)
v state r c -
 do one snapshot from the status documents (no driver call); an absent / other-boot document reads null
 o --full f - also documents[]: the names under /var/run/omci-ng
 rc 0 2 5 6
 c state usage off internal
 out unit{revision,slot,uptime_s,boot} pon{ploam,previous,since_s,los,o5_losses,rx_dbm,rx_source} omcid{running,pid,document,start,omcc_version,mib{template,loaded,error,gen,mes,resets_olt,last_reset},olt{vendor,known},reregistrations} services{document,router_point,conflicts,list[]{id,role,delivered,why,vlans[]{router,olt,dir},gems[]{gem,alloc_id,dir}},cut,map} assistant{report} logger{running,consent,pack_age_s} memory{avail_kb} agent{enabled,open} documents[]
 fx none. pon.ploam 0-7 (O-state); pon.rx_dbm dBm 1 decimal, rx_source sfp_i2c (the EEPROM's DDM reading) | monitor (the driver's raw RSSI) — the Connection assistant's own source and rule; omcid.document / services.document current|stale|null; omcid.omcc_version = the OMCI version omcid runs, which is not always what the OLT reads (get doc:omcid omcc_version.presented: a Huawei serial presents 133 with the option empty); uptime_s/since_s/pack_age_s seconds; services.list: help about (services)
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
 do omcid's OMCI recording (both directions), decoded
 o --since u:0- - records with seq above this (a next_seq this verb returned)
 o --last u:1- 50 the newest N records (the default start)
 o --from-ms s - from this moment of this boot, ms (events' t_ms axis); instead of --since / --last
 o --wait u:0-25 0 seconds to wait for a record newer than --since
 rc 0 2 5 6 7
 c trace usage off no-recording internal
 out recording{enabled,written,held} records[]{seq,clock_s,mono_ms,wall,origin,dir,len,truncated,secret,masked,extended,changed,sent,injected_answer,tci,type,type_name,ar,ak,dev,class,class_name,inst,uploaded,result,result_name,mask,upload_commands,attrs,hex,secret_mask} next_seq more count
 fx none. no-recording (rc 7): omcid not running or gpon.onu.omci_record off. A reply stops at ~380 KB: more true = call again with --since next_seq. held = what the recording still has. clock_s = monotonic s, mono_ms = the same moment in ms (events' t_ms axis); origin = who made the message: olt (it came down), onu (omcid's own: an answer, an alarm, an AVC), injected (a test's); dir down=OLT->ONU up=ONU->OLT; type/result: help terms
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
 o --reveal f - accepted, no effect (values are always in clear)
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
v try w u CHANGE...
 do a trial: old values saved, changes applied in order (undone in reverse); reverts by itself (help safety) unless confirm. CHANGE: uci:CFG.SEC.OPT=V, uci:CFG.SEC.OPT= (delete), uci:CFG.SEC.LIST+=V / -=V, env:NAME=V, env:NAME= (unset), service:NAME=running|stopped, persona:FILE (the persona overlay, checked by omcid first) / persona: (removed) (help targets)
 o --dry-run f - show old values, effect, side effects (also), doors, refusals; write nothing; never rc 3: needs[] lists the flags the real call would need (--accept-one-way=DOOR, --i-understand)
 o --revert-after u:1-cfg:max_revert_after cfg:revert_after seconds until it reverts (default 300, at most 3600)
 o --permanent f - no trial: kept at once (still revertible later: revert EID); not with --revert-after/--keep-if-held/--heartbeat
 o --keep-if-held f - at the deadline a verdict held or better keeps it instead of reverting
 o --across-reboot f - the trial survives ONE announced reboot (omng agent do reboot); set by itself for next_boot / uboot effects
 o --heartbeat u:1-cfg:max_revert_after - revert if no omng agent call for this many seconds (use when a change can cut you off)
 o --join s - add these changes to the open experiment EID
 o --note s:200 - why (kept in history as the note: personal, in a report only with the user's consent, never in an issue)
 o --i-understand f - pass a re-registration limit, once the owner agreed
 o --accept-one-way=DOOR e:goi_config - pass the one door a trial can hold (the calibration: env:goi_config, or the import's options uci:gpon.goi.*); what boots and the overlay are never a trial (help safety)
 rc 0 2 3 4 5 6 7 8
 c applied dry-run unchanged usage needs-ack attempt-limit busy off refused failed experiment-open nothing-open internal not-installed running
 out id changes[]{target,from,to,effect,owner,olt_visible,door,note,also} trial{revert_in_s,keep_if_held,across_reboot,heartbeat_s} attempts_24h limit retry_in_s needs_reboot warning revert_costs costs{reregistrations,counted,verdict,host_link,why[]} needs[] ask errors[]
 fx writes uci (with a config change event: the owner applies it, help keys) / fw_setenv / starts-stops a service; journal on flash; starts the revert timer; a reregister effect or a credential change is a re-registration. changes[] has ONE shape in every reply (dry-run, applied, unchanged, refused, needs-ack); ask (dry-run): the real call's question for the owner; costs (dry-run, applied, needs-ack): reregistrations = how many the OLT will see (the apply, and the automatic revert unless confirmed), counted = they count now (help safety: attempts), verdict possible|not-possible|unknown (not-possible: no light, the trial ends undecided), host_link null = not known, why[] = the reasons in words
v confirm w u [EID]
 do keep the open trial (its old values stay kept: revert EID undoes it later)
 rc 0 2 4 5 6 7 8
 c kept usage busy off not-trial nothing-open internal failed not-installed running
 out id
 fx stops the revert timer; history entry outcome kept
v revert w u [EID]
 do undo the open experiment now, or a confirmed one / a revertible run by EID (while its old values are kept)
 o --force f - restore also values changed by someone else since the experiment wrote them (person only)
 o --why s - your reason: added to the record's note (personal: in a report only with the user's consent, never in an issue)
 o --i-understand f - pass the cool-down, once the owner agreed
 rc 0 2 3 4 5 6 7 8
 c reverted partly revert-failed usage attempt-limit pending busy off nothing-open not-revertible no-such-experiment internal failed not-installed running
 out id restored[]{target,from,to} kept[]{target,why} failed[]{target,why} restarted[] attempts_24h limit retry_in_s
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
 o --accept-one-way=DOOR e:goi_config|uboot|slot|wipe - the command reaches a one-way door's effect (best-effort scan of its words, the door lines of help safety)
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
 out id restored[]{target,from,to} kept[]{target,why} failed[]{target,why} restarted[] attempts_24h limit retry_in_s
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
 out user changed new_token sessions_ended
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
json every --json reply is ONE object: ok (bool), code (str: help verbs c=), rc (int, = the exit code; HTTP adds it too); ok false => error (one plain sentence) and often needs[] (the flags that would pass)
clock state, events, trace, live, get, history and status carry clock: mono_ms (now, ms of this boot: the axis of t_ms, mono_ms, uptime_s x 1000), wall (now, UTC), synced (the kernel's NTP status: false = the clock may be off; it starts at a file's time at boot), tz (the module's time zone, as syslog prints it); a moment T of this boot is wall - (mono_ms - T); events, trace and live give each moment's wall too
json.http rc -1 = the program gave no answer; code timeout = a read stopped after 28 s; code too-large (rc 6) = the answer was over 512 KiB, more than one HTTP reply carries: its error says what to ask instead (events, trace and live page themselves below it); a write verb is never stopped: rc 8 code running = still running after 25 s, it goes on to its end (never repeat it: status / history --last 1 give its outcome)

[targets] what get reads and try writes (TARGET grammar)
L: target verbs reads/writes
uci:CFG[.SEC[.OPT]] get,try a UCI package / section / option (/etc/config); reply exists, value, secret, key (the option's facts)
key:CFG.SEC.OPT get the option's registry facts: effect owner trigger secret note format meaning default also[] reader known (help keys)
env:NAME get,try one U-Boot variable (fw_printenv); env:* = all
me:CLASS[.INST[.ATTR]] get omcid's MIB: one ME (me.get) or every instance of a class with values (mib.dump); numbers; ATTR 1-16
service:NAME get,try a procd service: init_script, state (running|stopped|crash-loop or stopped), instances, running, procd
driver:onu|optic VERB [ARGS] get a driver CLI GETTER (its name ends in g); the words after it up to the next option or target
file:PATH get an absolute path, up to 64 KiB; /proc/driver/onu/{gtc,gtc_clear,merge} need --read-clears
persona: get,try the persona overlay (/etc/omci-ng/persona_overlay.json): get = its text + omcid's verdict (omcid.json persona.library); try persona:FILE writes it after omcid's loader checked FILE, persona: removes it (change.persona)
doc:NAME get a status document by its name in help docs (the first word: doc:ngd_events is events.json) + age_s (seconds since written, monotonic; null for a bare document: help docs age=no) + writer_running; a name that is not a file says where it comes from; doc:live adds sample_age_s (its newest sample's age: help docs)
change.op TARGET=VALUE set · TARGET= delete (uci) / unset (env) · uci:...LIST+=V add a list item · uci:...LIST-=V remove one
change.uci named sections only (CFG.SEC.OPT); a section that does not exist is refused; effect from help keys
change.env effect uboot (read at the next boot); an ordinary trial (old value saved, restored by the revert or the boot step) unless a door's effect says otherwise (help safety: the door lines): env:goi_config = door goi_config (old value stored and read back before the write); a variable that picks what boots or a value that keeps U-Boot from starting a firmware (bootdelay < 0) = door slot, the reset's marker pp_reset = door wipe: both refused (never a trial: run with the door when the user asks); the boot loader settings unreadable = refused, nothing written; the boot loader page's checker findings on an ordinary change come as its note
change.derived a change of a UCI option whose owner writes a U-Boot variable (help safety: door.*.uci) brings that variable as a change of its own: derived, not written by the trial, its old value kept and restored by the revert
change.service effect live; NAME = a procd service or the program one runs (service:omcid = omcid.sh); service:omci_agent=stopped refused (it runs the revert timer)
change.persona persona:FILE (an absolute path; no =) tests a persona OVERLAY: omcid's own loader checks FILE first (omcid --check-persona: a refused file writes nothing, its reason is the error), it is written as /etc/omci-ng/persona_overlay.json and omcid's reload applies it; effect reregister (the OLT is answered by other rules); persona: alone removes the overlay
change.persona.format a DELTA over the shipped library /usr/share/omci-ng/personas.json (format 2: devices = stock ONT models, stacks = a maker's OMCI stack chosen by the serial's maker code; every fact with evidence model|maker|provisional): {"format":2,"overlay":true,"devices":[{"name":N,FIELD:VALUE...}],"stacks":[...],"use":{"device":N|null,"stack":N|null},"apply":[N...]} — a field replaces the shipped one (null removes it), a new name adds an entry, use forces the persona in force, apply turns a persona's provisional facts on; get persona: = the overlay and what omcid made of it (applied, error, sha256). use.device "ma5671a_own" = the module's own firmware's answers (strict: an item it lacks answered unknown); only gpon.onu.persona or an overlay chooses it (an overlay's use wins over the option) — an HWTC serial answers as a Huawei ONT
key.covered gpon.* and sfp_eeprom.default.* : the registry lists every reader; an option of theirs without a row = effect none (nothing reads it)

[safety] the trial: what reverts it, verdicts, doors, attempt limit, privacy
L: k v (times in seconds unless named)
door goi_config the laser calibration (U-Boot variable goi_config, in the boot loader settings partition mtd1): unique per module, without it the laser never fires
ask.goi_config this rewrites the laser calibration, which exists only on this module: a wrong value stops the laser, and only the old value kept by this trial can bring it back
door.goi_config.trial yes: try passes it with --accept-one-way=goi_config (the old value stored and read back before the write)
door.goi_config.env try env:NAME for NAME matching (anchored): goi_config
door.goi_config.uci try uci:gpon.goi.overwrite / uci:gpon.goi.goivalue (the calibration import: config_onu writes gpon.goi.goivalue into goi_config when gpon is committed with gpon.goi.overwrite 1) — when goi_config would get ANOTHER value, from the import the change arms or the one its revert re-arms (an import of the value in place writes nothing: no door); while such an import is pending also any try that commits gpon, and any run; the trial keeps goi_config's old value as a change of its own, its revert restores it
door.goi_config.run run -- COMMAND (best-effort scan of its words): mtd write / erase of the boot loader settings (mtd1) · dd onto mtd1 · flash_erase of mtd1 · omng unit_env envtest / rebuild --go (rewrites mtd1 block by block) · luci.gpon unit_env_envtest (the same test) · fw_setenv -s FILE (any variable) · config_onu update (the calibration import) · a command naming gpon.goi.* (the calibration import's options) · goi_store_uboot.sh / luci.gpon goi_store (the calibration written into the boot loader settings)
door uboot the boot loader itself (mtd0): a module whose boot loader does not start needs a serial cable
ask.uboot this rewrites the boot loader itself: if the write fails or the new one does not start, the module never starts again until someone connects a serial cable to it
door.uboot.trial no: try refuses it (rc 6 refused, the error gives the run command); run passes it with --accept-one-way=uboot
door.uboot.run run -- COMMAND (best-effort scan of its words): mtd write / erase of the boot loader (mtd0) · dd onto mtd0 · flash_erase of mtd0
door slot what boots: a firmware image (sysupgrade, a write to a firmware partition), a boot loader setting that picks the slot or the boot command, or one that stops U-Boot from starting a firmware by itself
ask.slot this changes which firmware the module starts, or whether it starts one at all: if that firmware does not start, nothing can undo it without a serial cable
door.slot.trial no: try refuses it (rc 6 refused, the error gives the run command); run passes it with --accept-one-way=slot
door.slot.env try env:NAME for NAME matching (anchored): bootcmd altbootcmd preboot bootargs committed_image image[0-9]+_is_valid select_image flash_flash boot_image[0-9]* kernel[0-9]*_from_sf(_std)? kernel[0-9]*_offs image[0-9]+_addr max_kernel_size ram_addr loadaddr flashargs addmisc addmtdparts[0-9]* mtdparts magic_addr magic_val act_img_addr activate_image c_img bootcount bootlimit upgrade_available — and every script the boot command runs (run NAME, followed from bootcmd / preboot / altbootcmd in the module's own settings)
door.slot.value try env:bootdelay=V when the boot loader checker (config_onu uboot_check) finds bootdelay_negative / bootdelay_format: a negative or malformed bootdelay: U-Boot never starts the firmware by itself, only a serial console can; a checker that cannot judge the value counts as the door
door.slot.run run -- COMMAND (best-effort scan of its words): sysupgrade · mtd write / erase of a firmware partition · dd onto a firmware partition · flash_erase of a firmware partition · omng flash_test run · omng flash_map copy run / layout run / preinit (the other slot or the slot layout written) · config_onu switch / uboot_set / uboot_undo / uboot_sf (boot loader scripts) · omng unit_env restore (rewrites the boot scripts flashargs / addmisc) · omng unit_env reset --other-slot (erases the other firmware slot) · fw_setenv -s FILE (any variable) · luci.gpon slot_switch / uboot_apply / uboot_undo / flash_copy_start / flash_layout_start / flash_test_start · rpc-sys upgrade_start (a sysupgrade)
door wipe the overlay (every setting, the configuration, the journal of this API and its saved old values): nothing is left to restore from, so no revert can undo it
ask.wipe this erases every setting of the module, with the saved old values that undo every other change: nothing can be restored afterwards
door.wipe.trial no: try refuses it (rc 6 refused, the error gives the run command); run passes it with --accept-one-way=wipe
door.wipe.env try env:NAME for NAME matching (anchored): pp_reset
door.wipe.run run -- COMMAND (best-effort scan of its words): firstboot / jffs2reset / jffs2mark (the overlay erased, now or at the next start) · omng unit_env reset --go / --preinit (the reset to defaults: the overlay erased at the next start, the GPON identity back to the factory serial) · luci.gpon unit_env_reset (the same reset) · mtd write / erase of the overlay partition (rootfs_data) · fw_setenv -s FILE (any variable: the reset marker pp_reset among them) · rpc-sys factory (the overlay erased)
door.run.fw_setenv run -- fw_setenv NAME [VALUE]: NAME's door from the env and value lines above, as try would judge env:NAME=VALUE
owner_only omci_agent.* (try uci:omci_agent.SEC.OPT, a run command naming omci_agent): refused rc 6 — the agent API's own settings (omci_agent: the switch, the idle switch-off, the trial times) are the owner's to change, on the PON Logger page — an agent cannot change its own access; read them with omng agent status or get uci:omci_agent.main.OPTION
run.save.env the boot loader variables are read before it runs; revert EID restores every one it changed: config_onu factoryreset (the LCT address, the GPON identity, the version anchors and the EEPROM image in the boot loader settings) · config_onu load · fw_setenv (a boot loader variable) · omng unit_env restore (the boot loader settings of a backup) · sfp_i2c -s / -X (an EEPROM field, stored in the boot loader settings)
run.save.config the /etc/config files are read before it runs; revert EID restores every one it changed, created or removed: config_onu factoryreset (the GPON identity in /etc/config/gpon, the LCT address in /etc/config/network: W1036, every store that holds them) · config_onu load (the credentials copied into /etc/config/gpon) · omng unit_env restore (the configuration of a backup) · uci commit / import / batch (a configuration file)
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
door.how a door is an EFFECT on the module (the door lines above: the calibration, the boot loader, what boots, the overlay), held on EVERY route to it — a U-Boot variable, a value the boot loader checker finds one-way, an option whose owner writes it, a command: needs --accept-one-way=DOOR (rc 3 needs-ack, needs[] names it); the error says, in this order: ask the owner, the sentence to tell them (ask.DOOR), the flag — pass it only after the owner agreed, every time. A trial door (door.*.trial yes) is never refused once acknowledged; a door that is not a trial is refused by try and passed by run only (the agent API has no slot features: only when the user asks, and is near the module). Every other change is a trial whose old value is saved
attempts re-registrations (effect reregister, a credential change, do reregister/reboot/restart:omcid, and the undo of such a change) are judged by the OLT's verdict on each and counted together with the Connection assistant's fixes (the attempts.* lines; the list: omci_assist --json attempts[])
attempts.dark a re-registration the OLT cannot see is not counted: in O1 (no downstream sync, no light) the module sends nothing upstream. A trial applied in O1 counts its apply at the close if the line came back meanwhile; dry-run's costs say what a change will cost and whether it can get a verdict at all
privacy everything you read goes to the company that runs you, credentials included: read a credential only when needed. Before anything leaves the module (forum, chat) use omci_mib --share, omng omci_trace --mask; the logger report strips credentials (help docs: class s)
never copy goi_config, a serial number or a MAC address from one module to another
never read clear-on-read registers / files without a reason (get --read-clears names why each one is)

[keys] every option of the module's registry: effect of a change, owner, format
L: target effect owner flags form [also=TEXT]. target = the option as try takes it: omng agent try TARGET=VALUE (e.g. try uci:gpon.onu.uvlan=11). effect: reregister = omcid re-registers with the OLT in process when what it presents changes: the OLT sees it; counts as an attempt; live = its owner applies it at once; next_boot = read at boot only: try --across-reboot, then omng agent do reboot; uboot = read by the boot loader: next boot; action = the option is an action (a reboot setting); ui = LuCI's own state; no backend reader; none = no row and its package is covered (gpon.*, sfp_eeprom.default.*): nothing reads it, the change changes nothing; unknown = outside the registry (network, firewall, ...): what it does is not known here. owner = the program that applies a change. flags: D declared to LuCI (its page says the effect), S secret (a credential: counts as an attempt; never in history or a report), L written by a LuCI page, O the owner's only (try refuses it: the agent cannot change its own access; LuCI PON Logger page), - none. form = the values the option takes (the validator every writer calls refuses others; try's dry run asks it): u:LO-HI a number, e:A|B one of, text<=N / safe<=N / file<=N / ident<=N at most N characters, any other word = a grammar of its own (get key:KEY says it in words). What each option means: help keys.meaning. get key:NAME = these facts, NAME = the target without uci:.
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
uci:gpon.onu.mod_omcid reregister omcid DL e:0|1
uci:gpon.onu.omcid_version reregister omcid DL ident<=14
uci:gpon.onu.omcid_version2 reregister omcid DL ident<=14
uci:gpon.onu.tm_option reregister omcid DL e:0|1|2
uci:gpon.onu.ident_pad reregister omcid DL e:nul|space
uci:gpon.onu.persona reregister omcid DL persona
uci:gpon.onu.omci_loid reregister omcid DSL safe<=24
uci:gpon.onu.omci_lpwd reregister omcid DSL safe<=12
uci:gpon.onu.omci_log_level live omcid DL u:0-4
uci:gpon.onu.omci_log_to_console live omcid DL e:0|1
uci:gpon.onu.failsafe_delay next_boot boot DL u:0-3600
uci:gpon.onu.omci_record live omcid DL e:0|1|no|yes|off|on|false|true|disabled|enabled
uci:gpon.onu.mgmt_vlan live config_onu DL mgmt also=config_onu creates the network interface mgmt (device @host, a DHCP client, firewall zone wan); clearing the option removes it
uci:sfp_eeprom.default.allow_host_boot_env live sfp_i2c DL e:0|1
uci:sfp_eeprom.default.a0_vendor_name live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_oui live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_pn live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_rev live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_vendor_sn live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_date_code live sfp_i2c DL a0
uci:sfp_eeprom.default.a0_br_nominal live sfp_i2c DL br
uci:sfp_eeprom.default.write_protect live sfp_i2c DL e:0|1
uci:network.lct.device reregister omcid D e:lct0|lct1|lct2|lct3|lct8
uci:gpon.onu.nSerial reregister config_onu DL serial
uci:gpon.onu.ploam_password reregister config_onu DSL ploam
uci:gpon.onu.ploam_password_fmt reregister config_onu DL e:text|hex
uci:network.lct.ifname live config_onu - text<=64
uci:gpon.onu.uvlan live omcid DL uvlan
uci:gpon.onu.tvlan live omcid DL tvlan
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
uci:omci_agent.main.enabled live agent O e:0|1
uci:omci_agent.main.revert_after live agent O u:1-4294967295
uci:omci_agent.main.max_revert_after live agent O u:1-4294967295
uci:omci_agent.main.idle_off live agent O u:0-4294967295
uci:omci_agent.main.issue_url live agent O text<=512

[keys.meaning] what each option of the registry means (and its default)
L: target meaning [default=V: the value the bring-up uses when the option is empty or refused]. target = the option as try takes it
uci:gpon.onu.uni_type How the Ethernet port is presented to the OLT: pptp (a PPTP Ethernet UNI, the default) or veip (a virtual Ethernet interface)
uci:gpon.onu.mib_file The OMCI MIB template omcid loads from /etc/mibs (a file name); empty or auto.ini = the template for the UNI type
uci:gpon.onu.omcc_version The OMCI channel version omcid reports to the OLT (ONU2-G attribute 2); empty = what the presented ONT model or the serial's maker sends (a Huawei serial: 133, 0x85), else 160 (0xA0)
uci:gpon.onu.omci_iop_mask omcid's interoperability switches for particular OLTs, one bit each (0x01 multicast joins, 0x04, 0x08 â¦), decimal or hex after 0x; 0 = all off; the U-Boot variable omci_iop_mask wins over it
uci:gpon.onu.pon_slot The slot number of the Ethernet port in the MIB the OLT reads; empty = the template's (slot 1)
uci:gpon.onu.cp_hw_ver_sync What every card in the MIB reports (OMCI ME 6, circuit pack: the PON card, the Ethernet card and any other): 0 = as in the MIB file, 1 = their version is the ONT version, all = version, vendor and equipment id are the ONT's
uci:gpon.onu.veip_layout With uni_type veip and no mib_file: stock (VEIP 0x0101) or prx126 (the 8311 / PRX126 shape, slot 14)
uci:gpon.onu.ip_hosts How many IP host instances (ME 134) the module offers the OLT; empty = 1
uci:gpon.onu.olt_fw_download What omcid does with a firmware image the OLT pushes: pretend (keep it in RAM, never install it, report it running) or refuse
uci:gpon.onu.vendor_id The vendor id the OLT reads (ONU-G, 4 bytes); \0 = a zero byte, \xHH = any byte; empty = the module's own
uci:gpon.onu.equipment_id The equipment id the OLT reads (ONU2-G, 20 bytes), in the identity grammar (\0, \xHH)
uci:gpon.onu.ont_version The hardware version the OLT reads (ONU-G version, 14 bytes), in the identity grammar (\0, \xHH)
uci:gpon.onu.mod_omcid 1 = the software image version (ME 7) is omcid_version / omcid_version2; 0 or empty = omcid's own
uci:gpon.onu.omcid_version The software version the OLT reads for image 0 (ME 7, 14 bytes), used when mod_omcid is 1
uci:gpon.onu.omcid_version2 The software version the OLT reads for image 1 (ME 7, 14 bytes), used when mod_omcid is 1
uci:gpon.onu.tm_option The traffic management option the OLT reads (ONU-G): 0 by priority, 1 by rate, 2 by priority and rate; empty = the MIB file's
uci:gpon.onu.ident_pad What fills an identity text shorter than its field: nul (zero bytes, the default) or space
uci:gpon.onu.persona The stock ONT the module answers the OLT as: empty or auto = the device the vendor id and equipment id name (none named: the answers of the serial's maker), generic = no device (the serial maker's answers only), or a device of the persona library (fgw6, g010g_r, ma5671a_own, zte_f601 as shipped)
uci:gpon.onu.omci_loid The LOID (logical ONU id) for an OLT that authenticates by LOID: up to 24 letters, digits or . _ @ : + = % , / ^ -
uci:gpon.onu.omci_lpwd The LOID password: up to 12 letters, digits or . _ @ : + = % , / ^ -
uci:gpon.onu.omci_log_level omcid's log level: 0 everything, 1 details, 2 warnings and errors, 3 errors only (the default), 4 off
uci:gpon.onu.omci_log_to_console 1 = omcid's log also goes to the serial console
uci:gpon.onu.failsafe_delay Seconds the boot waits before it starts omcid the first time (a recovery window)
uci:gpon.onu.omci_record Keep the recent OMCI messages in memory (on by default); 0, no, off, false or disabled = off
uci:gpon.onu.mgmt_vlan The management VLAN the module terminates itself (1-4094, an interface with a DHCP client); empty = none
uci:sfp_eeprom.default.allow_host_boot_env 1 = the router may change the module's boot settings through the EEPROM
uci:sfp_eeprom.default.a0_vendor_name The SFP vendor name the router reads (EEPROM A0h, up to 16 printable characters, not starting with a space); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_oui The vendor's IEEE company id the router reads (three hex bytes, e.g. 00:E0:4C); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_pn The part number the router reads (up to 16 printable characters); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_rev The part revision the router reads (up to 4 printable characters); empty = keep the module's
uci:sfp_eeprom.default.a0_vendor_sn The module serial number the router reads (up to 16 printable characters); empty = keep the module's
uci:sfp_eeprom.default.a0_date_code The manufacturing date code the router reads: YYMMDD and an optional 1-2 character lot code; empty = keep the module's
uci:sfp_eeprom.default.a0_br_nominal The bit rate the module tells the router (A0h byte 12, units of 100 Mbit/s): 1-255, factory (the stored value) or empty (follow the host lane)
uci:sfp_eeprom.default.write_protect 1 = the router cannot change what the module tells it (EEPROM write protection)
uci:network.lct.device The LAN port of the local management interface (LCT); omcid puts the LCT ME on it
uci:gpon.onu.nSerial The GPON serial number the module registers with: 4 letters and 8 hex digits (HWTC1234ABCD) or 16 hex digits
uci:gpon.onu.ploam_password The PLOAM password the module registers with (10 bytes): as text (up to 10 printable characters) or as hex (20 hex digits), per ploam_password_fmt
uci:gpon.onu.ploam_password_fmt How ploam_password is written: text (or empty) or hex
uci:network.lct.ifname The older name of network.lct.device (a configuration from another firmware): read only when device is absent, its first word
uci:gpon.onu.uvlan The VLAN the router's untagged frames are sent on to the operator (0-4094), or u (they pass untagged): the service on that VLAN reaches the router untagged, the owner's choice; empty = as the OLT set up the router's port (the module never picks one)
uci:gpon.onu.tvlan VLAN translation pairs router:operator, comma separated, e.g. 2:41,3:43,4:u,5:44@5 (VLAN 0-4094, operator side also u, @0-8 a priority; at most 16 pairs); a pair R:V is the owner's choice for the service on operator VLAN V: the router gets it on VLAN R (V:V = tagged as the operator sends it)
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

[docs] every status document: source, writer, cadence (fields: doc.NAME)
L: doc fields age=yes|no src | writer | cadence. NAME (the first word) is the one name of a document: omng agent get doc:NAME reads it when src is a file under /var/run/omci-ng, and help doc.NAME lists its fields (legend below); another src = where it comes from (a command: omng agent inspect -- PROGRAM; the minute history: omng agent live). age=yes: the document carries updated_s and pid (its envelope, or a bare document's own), so get doc: answers age_s (seconds since written) and writer_running; age=no: both null.
cred_change 16 age=yes /var/run/omci-ng/cred_change.json | config_onu | once per boot (omcid's first start)
monitor 34 age=yes /var/run/omci-ng/monitor.json | monitor | 1 s tick, written on change; raw analog words at most every 5 s
sfp_i2c 143 age=yes /var/run/omci-ng/sfp_i2c.json | omci_ngd (its EEPROM module) | on host writes, saves, alarm changes; DDM at most every 5 s
omci_ngd 180 age=yes /var/run/omci-ng/ngd.json | omci_ngd | at most every 5 s, on change; also ubus call omci_ngd status
ngd_events 137 age=yes /var/run/omci-ng/events.json | omci_ngd | on a new ring entry at most every 5 s; counters within 60 s; also ubus call omci_ngd events
live 179 age=yes /var/run/omci-ng/live_now.json | omci_ngd (live sampler) | every second while a LuCI page polls; with none, the last such sample stays (its age: get doc:live sample_age_s) and the minute history is omng agent live
live_slow 133 age=yes omng agent live (ubus call omci_ngd live, watch false) | omci_ngd | one sample a minute, always; the newest 1440 (24 h) kept
live_inv 22 age=yes /var/run/omci-ng/live_inv.json | omci_ngd | at start, then when it changed
qos_hw 91 age=yes omng qos_hw --json | omng qos_hw | on demand
vlan_hw 113 age=yes omng vlan_hw --json | omng vlan_hw | on demand
slot_inspect 32 age=yes omng slot_inspect /dev/mtdN --json | omng slot_inspect | on demand
uboot_inspect 41 age=yes omng uboot_inspect --json | omng uboot_inspect | on demand
mib 149 age=yes /var/run/omci-ng/mib.json | omci_mib --build | on demand (LuCI MIB page, the logger)
qos_prov 86 age=yes omci_qos_prov --json | omci_qos_prov | on demand
us_grant 58 age=yes omng us_grant --json | omng us_grant | on demand (measure during an upload)
mgmt_probe 35 age=yes omng mgmt_probe --json | omng mgmt_probe | on demand
flash_health 78 age=yes omng flash_health --json | omng flash_health | on demand
flash_test 54 age=yes /var/run/omci-ng/flash_test.json | omng flash_test | while a test runs
flash_map 71 age=yes /var/run/omci-ng/flash_map.json | omng flash_map | while a job runs; omng flash_map show --json for the map
service_map 160 age=yes /var/run/omci-ng/service_map.json | omcid | every compile: 1 s after an OLT write burst, on a uvlan/tvlan/mgmt_vlan change; a multicast service's traffic: its state at once, its counts at most once a minute (read every 10 s); also ubus call omcid services
tv 98 age=yes /var/run/omci-ng/tv.json | omcid | on a compile or a join / leave (at most 1/s); counters every 60 s, every 10 s while read over ubus; none without multicast
slot_verify 57 age=yes /var/run/omci-ng/slot_verify.SLOT.json | omng slot_verify | on demand (read with file:, the name has a dot)
omcid 220 age=yes /var/run/omci-ng/omcid.json | omcid | at each start and after every MIB template load (start, OLT MIB reset)
omci_stats 99 age=yes /var/run/omci-ng/omci_stats.json | omcid | at most every 5 s while a counter moved
olt_requests 106 age=yes /var/run/omci-ng/olt_requests.json | omcid | at start, at every ME 158 Set and software-download step
unit_env 33 age=yes omng unit_env plan --json | omng unit_env | on demand; /etc/omci-ng/restore_report.json after a restore
unit_env_vars 6 age=yes omng unit_env plan --json | omng unit_env | on demand
unit_env_reset 32 age=yes /var/run/omci-ng/unit_env_reset.json | omng unit_env reset | while a reset is planned or runs
unit_env_envtest 32 age=yes /var/run/omci-ng/unit_env_envtest.json | omng unit_env envtest | while a test runs
unit_env_calgate 6 age=yes omng unit_env calgate --json | omng unit_env | on demand
stick_id 52 age=yes omng stick_id --json | omng stick_id | on demand
boot 15 age=yes /var/run/omci-ng/boot.json | config_onu boot | after every step of a start-up stage
assist 154 age=no omci_assist --json | omci_assist | computed on demand
agent 42 age=yes /var/run/omci-ng/agent.json | omng agent (write verbs) | after every journal change and at a boot with a journal
drops 94 age=yes /var/run/omci-ng/drops.json | omci_ngd | when a drop record changes, at most every 5 s (not while memory is low); a record closes 120 s after its last trigger
retired (no producer on this image; older reports only): engine model ngd_rules recipe
units by name suffix (int/number fields): _kbps=kbit/s _pps=packets/s _ps=per_s _hz=Hz _ms=ms _us=us _s=s _kb=KiB _bytes=B _pm=permille _permille=permille _c100=0.01C _x100=0.01 _nw=nW _mw=mW _uw=uW _dbm=dBm _ma=mA _v=V _c=C
fields legend: path type class [u=unit] [v=values] [m=meaning]. path: a.b = nested member, [] = list item, [N] = list of N, {} = any key of a map, ["k.x"] = a key that holds a dot (live's m["cpu.util_pm"]). type: i int, n number, s string, b bool, x int|str, ? = may be null, o?/l? = the object/list may be null, ->NAME = the object of help doc.defs. class (privacy): d diagnostic, p personal (a report carries it only with the user's consent), s secret (credential: never leaves the module). A time point's clock (monotonic or epoch) is in its m= where known; no u= = no unit (a count, an id, a code).

[events] omng agent events: every kind and its fields
L: kind fields: meaning. Every event: t_ms (ms of this boot's monotonic clock, stored by its source: an event never changes), kind and wall (t_ms on the wall clock, UTC, through the clock of the reply: help exit clock); a source's own `kind` member is renamed type. cursor = "BOOT8.T_MS.K" (K = rank among same-time events; BOOT8.T_MS.0 = from moment T_MS). The rings keep their newest 32 entries (PLOAM messages 48 + 32 kept near state changes, optic 8), the OMCI recording its newest records: lost[] says, per kind, what its source no longer holds (dropped, from_t_ms).
boot: this boot (t_ms 0)
ploam state:i(0-7) previous:i(0-7) source:s(initial|event) driver_mono_ms:i?(ms): the PLOAM O-state timeline (help terms: ostate); entry of ngd_events timeline[] (help doc.ngd_events)
ploam_msg last_ms:i(ms) count:i dir:s id:i name:s onu_id:i? redacted:b secret:b info:s ident:s? credential:o: a PLOAM message (help terms: ploam.down / ploam.up), from the 48-entry ring and the ones it pushed out near a state change; count / last_ms = a run of the same message; entry of ngd_events ploam[] (help doc.ngd_events)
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
finding id.olt_checks_identity err omci | The OLT probably accepts only the make and model of the operator's own device. | ask vendor_id,equipment_id,ont_version,omcid_version · preset: omcc_version,uni_type,omcid_version2 — taken with the asked values, never asked, each optional and validated; omcid_version2 also sets mod_omcid 1 and is stored for ME 7 instance 1, which omcid presents as image 1's version · 2 · needs_info · fix.enter_identity · omcid_restart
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
finding mc.tv info, service | a multicast service the map calls delivered yes — STRUCTURAL: its set-up can reach the router — whose frames have NOT been seen reaching it. | none
finding mgmt.not_delivered warn service | The management VLAN you set does not reach the module. | none
finding omcid.not_answering warn omci | omcid does not answer. | none
finding omcid.persona info omci | The module presents itself to the OLT as %s. | none
finding omcid.accepted info omci | The module keeps %d setting(s) of the OLT as sent. | none
finding omcid.refused warn omci | The module could not carry out %d request(s) from the OLT. | none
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
result bad-value ok=no | a value the module's option validator refuses — the ONE registry (config_onu key_check, gpon_keys.c gk_check), which LuCI's fields read too (option names it, error is its reason); also a bad preset value of fix.enter_identity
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
sym MIB-reset loop (>= 3 OLT MIB resets in 10 min) | events --kinds mib_reset,refused; trace | omci.reset_loop names what the OLT checks after its last write (trigger, check[]); the identity reads before every reset open any set-up
rule remedies: omci_assist --json remedies, from the closed table /usr/share/omci-ng/assist/remedies.json (none active as shipped): omci.remedy_<row> only on a failing line; its remedy.overlay is a try persona:FILE
sym OMCI stops after identity reads (ONU-G 256, ONU2-G 257, software image 7) | trace --last 50 | the OLT rejects the identity: gpon.onu.vendor_id / equipment_id / ont_version / omcid_version of the operator's device; id.olt_checks_identity
sym refused answers | events --kinds refused; get doc:omci_stats | result 4 unknown ME / 5 unknown instance the OLT received: the stock ONT in force answers so (persona.refusals, a class outside known_classes), a strict persona, or a full store; other requests are answered done or as present and listed in doc:omcid persona.accepted[] (result = what omcid would have answered, never sent). Layout (pon_slot, uni_type, ip_hosts) matters only where a stored request costs a service: assistant me.unknown_instance, me.uni_type
sym services set up, no traffic | state services.list (per service: delivered, why, its VLAN pairs and GEM ports); get doc:service_map (purpose, decision, reason, router, delivery, the filters); get me:171 (ext VLAN); inspect -- vlan_hw; inspect -- qos_hw | a service not delivered: its reason / why; the router expects another VLAN: the delivery choice below; local.untag / local.tvlan placed false or local.refused[]: an owner setting that cannot be applied (its reason code / why); svc.*
sym a service reaches the router the wrong way (tagged / untagged / another VLAN) | get doc:service_map (services[].delivery: choice tagged|untagged|vlan|any|none, by engine|owner, olt_vid; router.vid) | the owner's choice per service (LuCI GPON > Connection, the service's Change...) is two existing options keyed on delivery.olt_vid = V: untagged = try uci:gpon.onu.uvlan=V · tagged as the operator sends it = a pair V:V in uci:gpon.onu.tvlan · router VLAN R = a pair R:V · automatic (as the OLT set up the router's port) = neither names V (remove V's pair; clear uvlan if it is V). Keep the other tvlan pairs; uvlan names ONE service; R must not carry another service (router.vid, a pair's router side). olt_vid null = not choosable. Effect live (omcid recompiles, no re-registration); the trial's verdict watches the router's DHCP / PPPoE requests (service_check)
sym a VLAN ends at the module, not the router (voice, management) | get doc:service_map (services[].ip_host, reason module_ip_host) | a VLAN the OLT ends at the module's own IP host also goes to the router, unless ip_host.kept: mgmt_vlan (the owner's gpon.onu.mgmt_vlan keeps it: clear that to give it to the router), olt_address (the OLT configured the address itself: the operator reaches the module there), two_services, router_filter, other_bridge. needs_phone = the operator's SIP voice: no phone port on the module
sym TV does not play | get doc:tv (services[] the OLT's TV set-up, watching.channels[] the router's joins, traffic measured, igmp counts) | present false = no TV set up; joined but traffic.forwarded flat = stopped at the module; no join = the router sent none, or igmp.refused / rate_dropped
sym the router's untagged frames go nowhere / to the wrong service | get doc:service_map (untagged{source,olt_vid,why}) | never picked by the module: source olt = the OLT's own handling of the router's port (ME 171 rows, ME 78, or its VLAN filter: one admitting only VLAN V tagged drops untagged frames, as the operator's device does); none = nothing set there (frames cross unchanged); owner = uvlan. Fix: the router sends what the OLT expects (VLAN V tagged), or uvlan=V
sym several VLANs fighting / no IP on the management VLAN | inspect -- omci_assist --json; get me:134 (IP host); inspect -- mgmt_probe --json | gpon.onu.mgmt_vlan, ip_hosts; mgmt.*
sym slow upload | inspect -- us_grant during an upload | load capped = the OLT's grant, not the module
sym operator pushed firmware | get doc:olt_requests (sw_download) | blocked by the firmware guard (gpon.onu.olt_fw_guard); fw.*
sym module rebooted | get doc:boot; inspect -- logread; get env:rebootcause | monitor policy (gpon.onu.tryreboot ...) or watchdog
sym omcid down / crash loop | get service:omcid (procd's view); state omcid; inspect -- logread -e omcid | revert the last change; omcid.not_answering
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
bound | a reply is at most 512 KiB (larger: code too-large, never an empty success); a call never holds rpcd (it is deferred: other calls, LuCI's too, are served meanwhile); rpcd ends a call after 30 s: a read is stopped at 28 s (events/trace --wait <= 25, inspect --timeout <= 25); a write verb is never stopped half-done — still running at 25 s it answers rc 8 code running and goes on to its end (do not repeat it: status / history --last 1); args: <= 64 strings, <= 4096 bytes each
off | API off: every method but help and status answers rc 5 code off
list | the JSON-RPC "list" method answers {} for this login (it is not granted object listing): the methods are the ones below
codes JSON-RPC error (no result): -32700 parse error (malformed JSON, or params not [TOKEN,OBJECT,METHOD,{ARGS}] — a missing TOKEN is this) · -32600 invalid request · -32601 method not found (the jsonrpc method: call / list only) · -32602 invalid parameters (the 4th param not an object) · -32000 object not found · -32002 access denied (a wrong or expired TOKEN, a method this login may not call, or a method that does not exist) · -32003 timed out
codes result [N] with no object (ubus status, before the API saw the call): 2 invalid argument (args not a list of strings, stdin not a string, or a parameter other than args / stdin) · 3 method not found · 4 not found · 6 permission denied (login) · 7 timeout. result [0, {...}] = the API answered: read its ok / code / rc (help exit)
methods read (this login): help status state events trace live get history report issue inspect
methods write (this login; recorded): try confirm revert extend do run
method VERB params {args:[WORD...] (<= 64 strings), stdin?:TEXT}: runs omng agent VERB --json WORD... ; reply = its --json object + rc

[files] where things are on the module
L: path what
/etc/omci-ng/agent/open.json the open experiment: every change's OLD and NEW value in clear, state, deadline (flash)
/etc/omci-ng/agent/history.jsonl one line per closed experiment / action / command (no credential value; rotated at 16 KiB)
/etc/omci-ng/agent/old a confirmed experiment's record (revert EID restores it); oldest pruned past 32 KiB
/var/run/omci-ng/agent.json the experiment log as a status document (help doc.agent)
/usr/share/omci-ng/agent/GUIDE.md this reference
/etc/omci-ng/assistant.state the re-registration attempts of the last 24 h, shared with the Connection assistant
/usr/share/pon_watch/README.md how to read a logger report
/etc/config/omci_agent the API switch (main.enabled, OFF by default), main.idle_off (s with no call before it switches itself off; 0 never), main.revert_after, main.max_revert_after, main.issue_url (where a drafted issue goes: help issue)
/etc/omci_agent.token the HTTP login's token (0600; line 1): only while the API is on; never in a report, a log or a backup
/etc/config/rpcd section omci_agent: the HTTP login (user omci-agent, the token's crypt hash, ACL group omci-agent-token)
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

[doc.cred_change] fields of /var/run/omci-ng/cred_change.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/cred_change.json | w config_onu | cad once per boot (omcid's first start)
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key cred_change
m did a GPON credential change since the previous boot (booleans only, no value)
state s d
saved b d
serial.set b? d
serial.was_set b? d
serial.changed b? d
ploam.set b? d
ploam.was_set b? d
ploam.changed b? d
ploam.source s? d
ploam.vendor_default b? d
logical_id.set b? d
logical_id.was_set b? d
logical_id.changed b? d
logical_id_auth.set b? d
logical_id_auth.was_set b? d
logical_id_auth.changed b? d

[doc.monitor] fields of /var/run/omci-ng/monitor.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/monitor.json | w monitor | cad 1 s tick, written on change; raw analog words at most every 5 s
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key monitor
m the line watchdog: PLOAM state, LOS, laser TX check, reboot policy counters
tick i d m=tick phase 0-59
ploam.state i? d v=0-7 m=PLOAM O-state now (5 = O5 working)
ploam.previous i? d v=0-7
optic.los b? d m=loss of signal (no light)
optic.rx_power_raw i? d m=raw 1490 nm receive-power word from the driver (dBm: state pon.rx_dbm, doc.live m["optic.rx_nw"])
optic.tx_enable b? d
optic.tx_bias_raw i? d
optic.tx_mod_raw i? d
checks.sigstatus b d
checks.txstatus b d
checks.cop_reboot b d
los.edges i d
los.edges_window i d
los.restore s d v=off|idle|armed|confirm
los.window_s i d u=s
tx_reenables i d
tx_guard s d v=off|tx_on|tx_unknown|hold_start|hold_deliberate|hold_unknown|wait_o7|wait_psm|wait_state|reenabling m=the TX check's last decision
kmsg o?
kmsg.fsm_o5 i d
kmsg.ploam_lost i d
kmsg.fifo_overflow i d
cop_errorcode i? d
olt_vendor s p m=OLT vendor id, 8 hex digits, empty until known
reboot.trynum i d
reboot.waitnum i d
reboot.env_reboottry s? d
reboot.env_rebootcause s? d
lct_restarts i d
lct_port_off b d
env_writes i d
env_failures i d
last_env_write s d m=name[+]@second
spawns i d
last_action s d m=name@second

[doc.sfp_i2c] fields of /var/run/omci-ng/sfp_i2c.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/sfp_i2c.json | w omci_ngd (its EEPROM module) | cad on host writes, saves, alarm changes; DDM at most every 5 s
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key sfp_i2c
m the SFP EEPROM the router reads (SFF-8472 A0h/A2h): identity, DDM, thresholds, host reads/writes
a2_110 o?
a2_110.raw i d
a2_110.data_not_ready b d
a2_110.rx_los b d
a2_110.tx_fault b d
a2_110.tx_disable_state b d
thresholds_zero b? d
thresholds_restored o?
thresholds_restored.at_s i d u=s
thresholds_restored.stored b d
thresholds o?
thresholds.flag_table_current b d
thresholds.temperature.unit s d
thresholds.temperature.high_alarm.raw i d
thresholds.temperature.high_alarm.value n d
thresholds.temperature.low_alarm.raw i d
thresholds.temperature.low_alarm.value n d
thresholds.temperature.high_warning.raw i d
thresholds.temperature.high_warning.value n d
thresholds.temperature.low_warning.raw i d
thresholds.temperature.low_warning.value n d
thresholds.vcc.unit s d
thresholds.vcc.high_alarm.raw i d
thresholds.vcc.high_alarm.value n d
thresholds.vcc.low_alarm.raw i d
thresholds.vcc.low_alarm.value n d
thresholds.vcc.high_warning.raw i d
thresholds.vcc.high_warning.value n d
thresholds.vcc.low_warning.raw i d
thresholds.vcc.low_warning.value n d
thresholds.tx_bias.unit s d
thresholds.tx_bias.high_alarm.raw i d
thresholds.tx_bias.high_alarm.value n d
thresholds.tx_bias.low_alarm.raw i d
thresholds.tx_bias.low_alarm.value n d
thresholds.tx_bias.high_warning.raw i d
thresholds.tx_bias.high_warning.value n d
thresholds.tx_bias.low_warning.raw i d
thresholds.tx_bias.low_warning.value n d
thresholds.tx_power ->sfp_thr_qp (help doc.defs)
thresholds.rx_power ->sfp_thr_qp (help doc.defs)
identity o?
identity.vendor s p
identity.vendor_oui s p
identity.part_number s p
identity.revision s p
identity.vendor_sn s p
identity.date_code s p
identity.gpon_sn s? s
identity.auth_mode i d
identity_original o?
identity_original.vendor s p
identity_original.vendor_oui s p
identity_original.part_number s p
identity_original.revision s p
identity_original.vendor_sn s p
identity_original.date_code s p
br_nominal o?
br_nominal.value i d
br_nominal.stored i d
br_nominal.source s d
br_nominal.lane_mode i? d
tod o?
tod.enabled b d
tod.pps b d
dying_gasp o?
dying_gasp.a2 i d
host_writes.count i d
host_writes.last s d
host_writes.last_at i d
host_commands[].byte i d
host_commands[].value i d
host_commands[].action s d
host_commands[].at i d
env.writes i d
env.refused i d
env.failures i d
env.last_key s d
env.last_at i d
env.pending_save b d
policy.allow_host_boot_env b d
policy.save_min_gap_s i d u=s
write_protect.enabled b d
write_protect.sdk_set b? d
write_protect.ranges.a0 l?
write_protect.ranges.a0[].from i d
write_protect.ranges.a0[].to i d
write_protect.ranges.a0[].mask i d
write_protect.ranges.a2 l?
write_protect.ranges.a2[].from i d
write_protect.ranges.a2[].to i d
write_protect.ranges.a2[].mask i d
write_protect.more b d
write_protect.host_writes_refused i? d
status_period_s i d u=s
eeprom_addr[2] i d m=I2C addresses A0h, A2h (255 = emulation off)
processing b d
ploam_state i d v=0-7
ddm o?
ddm.raw[5] i d m=raw DDM words: temperature vcc bias tx rx
ddm.temp_c n d u=C
ddm.vcc_v n d u=V
ddm.bias_ma n d u=mA
ddm.tx_mw n d u=mW
ddm.rx_mw n d u=mW
alarm_flags i? d
warning_flags i? d
host_reads o?
host_reads.a0 o?
host_reads.a0.drains i d
host_reads.a0.identity.present i d
host_reads.a0.identity.drains_seen i d
host_reads.a0.identity.last_seen_s i? d u=s
host_reads.a0.vendor.present i d
host_reads.a0.vendor.drains_seen i d
host_reads.a0.vendor.last_seen_s i? d u=s
host_reads.a2 o?
host_reads.a2.drains i d
host_reads.a2.thresholds.present i d
host_reads.a2.thresholds.drains_seen i d
host_reads.a2.thresholds.last_seen_s i? d u=s
host_reads.a2.ddm_status.present i d
host_reads.a2.ddm_status.drains_seen i d
host_reads.a2.ddm_status.last_seen_s i? d u=s
host_reads.a2.upper.present i d
host_reads.a2.upper.drains_seen i d
host_reads.a2.upper.last_seen_s i? d u=s
vpe1 o?
vpe1.present b d
vpe1.busy_ticks i? d
vpe1.txn i? d
vpe1.consistent b? d
vpe1.count_hz i? d u=Hz
vpe1.delta o?
vpe1.delta.ms i d
vpe1.delta.busy_ticks i d
vpe1.delta.txn i d
vpe1.delta.busy_permille i? d u=permille
engine o?
engine.kind s d
engine.tc i d
engine.vpe i d
engine.shared b d

[doc.omci_ngd] fields of /var/run/omci-ng/ngd.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/ngd.json | w omci_ngd | cad at most every 5 s, on change; also ubus call omci_ngd status
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key omci_ngd
m the status daemon: driver handles, OLT identity, configuration it read, daemon health
state.fired b d
state.last_seq i d
state.last_pid i d
state.instances i d
state.resets i d
state.olts i d
state.spawns i d
state.spawn_fail i d
state.bad i d
state.write_fail i d
state.last_reset_s i d u=s
state.fallback s d
state.fallback_needs[] s d
olt.known b d
olt.hex s p
olt.ascii s p
olt.vendor_id s? p
olt.equipment_id s? p
olt.olt_version s? p
olt.override_hex s? p
olt.override_ignored b d
cfg.seq i d
cfg.iopmask b d
cfg.mib_customized b d
cfg.mod_omcid b d
cfg.trace b d
cfg.mock_classes i d
trace.present b d
trace.records i d
trace.enabled b d
omci.page.present b d
omci.page.created_s i d u=s
omci.page.attaches i d
omci.down.messages i d
omci.down.last_s i d u=s
omci.down.ar i d
omci.down.ak i d
omci.down.neither i d
omci.down.extended i d
omci.down.errors i d
omci.down.actions[32] i d
omci.down.results[16] i d
omci.up.messages i d
omci.up.last_s i d u=s
omci.up.ar i d
omci.up.ak i d
omci.up.neither i d
omci.up.extended i d
omci.up.errors i d
omci.up.actions[32] i d
omci.up.results[16] i d
omci.short i d
omci.other_dev i d
omci.send_fail i d
omci.post_fail i d
omci.mib.resets i d
omci.mib.last_reset_s i d u=s
omci.mib.uploads i d
omci.mib.last_upload_s i d u=s
omci.me.2.create i d
omci.me.2.delete i d
omci.me.2.set i d
omci.me.2.err i d
omci.me.7.create i d
omci.me.7.delete i d
omci.me.7.set i d
omci.me.7.err i d
omci.me.47.create i d
omci.me.47.delete i d
omci.me.47.set i d
omci.me.47.err i d
omci.me.84.create i d
omci.me.84.delete i d
omci.me.84.set i d
omci.me.84.err i d
omci.me.130.create i d
omci.me.130.delete i d
omci.me.130.set i d
omci.me.130.err i d
omci.me.131.create i d
omci.me.131.delete i d
omci.me.131.set i d
omci.me.131.err i d
omci.me.171.create i d
omci.me.171.delete i d
omci.me.171.set i d
omci.me.171.err i d
omci.me.256.create i d
omci.me.256.delete i d
omci.me.256.set i d
omci.me.256.err i d
omci.me.257.create i d
omci.me.257.delete i d
omci.me.257.set i d
omci.me.257.err i d
omci.me.262.create i d
omci.me.262.delete i d
omci.me.262.set i d
omci.me.262.err i d
omci.me.266.create i d
omci.me.266.delete i d
omci.me.266.set i d
omci.me.266.err i d
omci.me.268.create i d
omci.me.268.delete i d
omci.me.268.set i d
omci.me.268.err i d
omci.me.other.create i d
omci.me.other.delete i d
omci.me.other.set i d
omci.me.other.err i d
omci.last_errors[].direction s d
omci.last_errors[].class i d
omci.last_errors[].instance i d
omci.last_errors[].action i d
omci.last_errors[].result i d
omci.last_errors[].clock_s i d u=s
omci.refused o?
omci.refused.partial b d
omci.refused.lost i d
omci.refused.dropped i d
omci.refused.cycle_s i d u=s
omci.refused.items[].class i d
omci.refused.items[].instance i d
omci.refused.items[].action i d
omci.refused.items[].result i d
omci.refused.items[].n i d
omci.refused.items[].first_s i d u=s
omci.refused.items[].last_s i d u=s
olt_remote o?
olt_remote.watching b d
olt_remote.dropped i d
olt_remote.items[].class i d
olt_remote.items[].instance i d
olt_remote.items[].action i d
olt_remote.items[].n i d
olt_remote.items[].first_s i d u=s
olt_remote.items[].last_s i d u=s
olt_remote.items[].olt s? p
ubus.connected b d
ubus.subscribed b d
ubus.connects i d
ubus.lost i d
ubus.timeouts i d
ubus.objects i d
ubus.removed i d
ubus.bad i d
ubus.events.mib_reset i d
ubus.events.olt_identity i d
ubus.events.provisioned i d
ubus.events.refused i d
ubus.events.stall i d
ubus.events.recipe_run i d
ubus.events.policy_loaded i d
engine.enabled b d
engine.running b d
engine.pending s d
engine.last_trigger s d
engine.starts i d
engine.spawn_fail i d
engine.killed i d
engine.capped i d
engine.last_status i? d
engine.due_s i? d u=s
engine.ask_s i? d u=s
engine.triggers.provisioned i d
engine.triggers.olt i d
engine.triggers.refusals i d
engine.triggers.stall i d
engine.triggers.recipe i d
engine.triggers.config i d
engine.triggers.o5 i d
engine.triggers.due i d
engine.suppressed.stall_routine i d
engine.suppressed.refusal_repeat i d
engine.suppressed.folded_bringup i d
engine.o5_silence i d
engine.folded s d
engine.watching b d
engine.state s d

[doc.ngd_events] fields of /var/run/omci-ng/events.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/events.json | w omci_ngd | cad on a new ring entry at most every 5 s; counters within 60 s; also ubus call omci_ngd events
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key ngd_events
m PLOAM / alarm / link / optic event rings of this boot (omng agent events reads them)
onu.subscribed b d
onu.error i? d
onu.since_ms i? d u=ms
onu.events i d
onu.malformed i d
onu.unknown i d
onu.by_id[22] i d
onu.mask i? d
onu.fifo_bytes i? d u=B
onu.overflows i d
onu.overflow_reads i d
optic.subscribed b d
optic.error i? d
optic.since_ms i? d u=ms
optic.events i d
optic.malformed i d
optic.unknown i d
optic.by_id[9] i d
optic.fifo_bytes i? d u=B
optic.servo_ticks i d
optic.servo_active b d
optic.state i? d
optic.state_name s? d
optic.state_ms i? d u=ms
optic.laser_age_s i? d u=s
optic.tx_fault b? d
optic.tx_disable_pin i? d
optic.state_source s? d
optic.mode i? d
optic.loop_mode i? d
optic.tx_disable_wired b? d
optic.tx_fault_wired b? d
optic.seed_ms i? d u=ms
optic.seed_error i? d
guard.running b d
guard.starts i d
guard.suspends i d
guard.suspended_ms i d u=ms
guard.overflow_trips i d
guard.blocked b d
daemon.wakes i d
daemon.renders.ngd i d
daemon.renders.events i d
daemon.renders.rules i d
daemon.writes.ngd i d
daemon.writes.events i d
daemon.writes.rules i d
daemon.wake_last_ms i d u=ms
daemon.wake_max_ms i d u=ms
daemon.wake_max_phase s? d
daemon.wake_max_phase_ms i d u=ms
daemon.wake_max_at_ms i? d u=ms
daemon.wake_slow i d
daemon.spawns i d
daemon.spawn_last_ms i d u=ms
daemon.spawn_max_ms i d u=ms
daemon.spawn_worker b d
daemon.child_nice i? d
daemon.spawn_dgrams i d
ploam_state.current i? d v=0-7
ploam_state.previous i? d v=0-7
ploam_state.since_ms i? d u=ms
gtc o?
gtc.mono_ms i d u=ms
gtc.ds_fec b d
gtc.us_fec b d
gtc.ploam_waiting i d
gtc.ploam_overflow i d
gtc.ds_state i d
gtc.ds_sf_state i d
gtc.pee b d
gtc.onu_id i d
gtc.ds_delay i d
gtc.response_time i d
gtc.start_offset b d
timeline[].mono_ms i d u=ms
timeline[].state i d v=0-7 m=PLOAM O-state
timeline[].previous i d v=0-7
timeline[].elapsed_ms i d u=ms
timeline[].source s d v=initial|event
timeline[].driver_ms i d u=ms m=the driver's raw 32-bit ms clock (jiffies x 4) when the state was set: Linux starts it 300 s before the boot, so in the first 300 s of uptime it reads 4294667296 + uptime ms, and it wraps; driver_mono_ms is the same moment on the monotonic clock
timeline[].driver_mono_ms i? d u=ms
ploam[].mono_ms i d u=ms
ploam[].last_ms i d u=ms
ploam[].count i d
ploam[].dir s d
ploam[].id i d
ploam[].name s d
ploam[].onu_id i? d
ploam[].redacted b d
ploam[].secret b d
ploam[].info s d
ploam[].ident s? p
ploam[].credential o?
ploam[].credential.secret b d
ploam[].credential.kind s d
ploam[].credential.hex s s
ploam[].credential.text s s
ploam_kept[].mono_ms i d u=ms
ploam_kept[].last_ms i d u=ms
ploam_kept[].count i d
ploam_kept[].dir s d
ploam_kept[].id i d
ploam_kept[].name s d
ploam_kept[].onu_id i? d
ploam_kept[].redacted b d
ploam_kept[].secret b d
ploam_kept[].info s d
ploam_kept[].ident s? p
ploam_kept[].credential o?
ploam_kept[].credential.secret b d
ploam_kept[].credential.kind s d
ploam_kept[].credential.hex s s
ploam_kept[].credential.text s s
alarms[].mono_ms i d u=ms
alarms[].source s d v=onu|optic
alarms[].kind s d v=alarm|tx_fault|tx_disable_pin
alarms[].code i d
alarms[].name s d m=onu: signal_degrade signal_fail; optic: tx_p0_intraburst rogue_ont_p0 temperature_yellow temperature_red bias_overload tx_current_high tx_current_low rx_power_high rx_power_low loss_of_signal
alarms[].set b d m=true raised, false cleared
link[].mono_ms i d u=ms
link[].kind s d v=link|lan_port_init|loop_detect|lan_tca|gpe_tca|bridge_tca|bridge_port_tca|gtc_tca|interval_end|gtc_status
link[].port i? d
link[].index i? d
link[].old i? d
link[].new i? d
link[].speed i? d
link[].duplex i? d
optic_states[].mono_ms i d u=ms
optic_states[].state i d
optic_states[].name s d v=boot|init|config|table_init|table_calc|nomode|reset|modechange|calibrate|run|measure|pll_error
lost.timeline i d
lost.ploam i d
lost.alarms i d
lost.link i d
lost.optic_states i d
lost.ploam_kept i d

[doc.live] fields of /var/run/omci-ng/live_now.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/live_now.json | w omci_ngd (live sampler) | cad every second while a LuCI page polls; with none, the last such sample stays (its age: get doc:live sample_age_s) and the minute history is omng agent live
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key live
m live samples: m["GROUP.METRIC"][] = a series, newest last
seq i d
ring s d
tier s d
period_ms i d u=ms
inv_seq i d
cost.max_us i d u=us
cost.mean_us i d u=us
cost.ticks i d
t[] i d
m["cpu.util_pm"][] i? d u=permille
m["cpu.util0_pm"][] i? d u=permille
m["cpu.util1_pm"][] i? d u=permille
m["cpu.load1_x100"][] i? d u=0.01
m["cpu.ctxt_hz"][] i? d u=Hz
m["cpu.irq_hz"][] i? d u=Hz
m["mem.avail_kb"][] i? d u=KiB
m["mem.free_kb"][] i? d u=KiB
m["mem.cached_kb"][] i? d u=KiB
m["mem.shmem_kb"][] i? d u=KiB
m["net.conntrack"][] i? d
m["pon.state"][] i? d
m["pon.prev_state"][] i? d
m["live.sample_us"][] i? d u=us
m["pon.los"][] i? d
m["pon.lol"][] i? d
m["optic.rx_nw"][] i? d u=nW m=receive power; dBm = 10*log10(nW/1e6)
m["optic.tx_nw"][] i? d u=nW
m["optic.tx_on"][] i? d
m["optic.bias_ua"][] i? d
m["optic.mod_ua"][] i? d
m["optic.laser_c100"][] i? d u=0.01C
m["soc.die_c100"][] i? d u=0.01C
m["optic.vcc_mv"][] i? d
m["uni.link"][] i? d
m["uni.duplex"][] i? d
m["uni.rx_kbps"][] i? d u=kbit/s
m["uni.tx_kbps"][] i? d u=kbit/s
m["uni.rx_pps"][] i? d u=packets/s
m["uni.tx_pps"][] i? d u=packets/s
m["irq.gtc_ds_hz"][] i? d u=Hz
m["irq.gtc_us_hz"][] i? d u=Hz
m["irq.fsqm_hz"][] i? d u=Hz
m["irq.tmu_hz"][] i? d u=Hz
m["irq.link_hz"][] i? d u=Hz
m["irq.config_hz"][] i? d u=Hz
m["irq.pma_rx_hz"][] i? d u=Hz
m["irq.pma_tx_hz"][] i? d u=Hz
m["irq.timer_hz"][] i? d u=Hz
m["gtc.hec_corr_ps"][] i? d u=per_s
m["gtc.hec_uncorr_ps"][] i? d u=per_s
m["gtc.bip_ps"][] i? d u=per_s
m["gtc.fec_corr_ps"][] i? d u=per_s
m["gtc.fec_uncorr_ps"][] i? d u=per_s
m["gtc.drop_ps"][] i? d u=per_s
m["gtc.eqd"][] i? d
m["psm.state"][] i? d
m["pe.busy_pm"][] i? d u=permille
m["pe.0.busy_pm"][] i? d u=permille
m["pe.1.busy_pm"][] i? d u=permille
m["pe.2.busy_pm"][] i? d u=permille
m["pe.3.busy_pm"][] i? d u=permille
m["pe.4.busy_pm"][] i? d u=permille
m["pe.5.busy_pm"][] i? d u=permille
m["pe.pool_free"][] i? d
m["pe.view_us"][] i? d u=us
m["iqm.q0_pps"][] i? d u=packets/s
m["iqm.q1_pps"][] i? d u=packets/s
m["iqm.q2_pps"][] i? d u=packets/s
m["iqm.q3_pps"][] i? d u=packets/s
m["iqm.q4_pps"][] i? d u=packets/s
m["iqm.q5_pps"][] i? d u=packets/s
m["iqm.q6_pps"][] i? d u=packets/s
m["iqm.q7_pps"][] i? d u=packets/s
m["iqm.q8_pps"][] i? d u=packets/s
m["iqm.occ"][] i? d
m["iqm.drop_ps"][] i? d u=per_s
m["tmu.occ"][] i? d
m["tmu.free_pdu"][] i? d
m["tmu.drop_ps"][] i? d u=per_s
m["pe.health"][] i? d
m["sce.exc_lost_ps"][] i? d u=per_s
m["sce.discard_ps"][] i? d u=per_s
m["gem.0.rx_kbps"][] i? d u=kbit/s
m["gem.0.tx_kbps"][] i? d u=kbit/s
m["gem.1.rx_kbps"][] i? d u=kbit/s
m["gem.1.tx_kbps"][] i? d u=kbit/s
m["gem.2.rx_kbps"][] i? d u=kbit/s
m["gem.2.tx_kbps"][] i? d u=kbit/s
m["gem.3.rx_kbps"][] i? d u=kbit/s
m["gem.3.tx_kbps"][] i? d u=kbit/s
m["gem.4.rx_kbps"][] i? d u=kbit/s
m["gem.4.tx_kbps"][] i? d u=kbit/s
m["gem.5.rx_kbps"][] i? d u=kbit/s
m["gem.5.tx_kbps"][] i? d u=kbit/s
m["gem.6.rx_kbps"][] i? d u=kbit/s
m["gem.6.tx_kbps"][] i? d u=kbit/s
m["gem.7.rx_kbps"][] i? d u=kbit/s
m["gem.7.tx_kbps"][] i? d u=kbit/s
m["gem.8.rx_kbps"][] i? d u=kbit/s
m["gem.8.tx_kbps"][] i? d u=kbit/s
m["gem.9.rx_kbps"][] i? d u=kbit/s
m["gem.9.tx_kbps"][] i? d u=kbit/s
m["gem.10.rx_kbps"][] i? d u=kbit/s
m["gem.10.tx_kbps"][] i? d u=kbit/s
m["gem.11.rx_kbps"][] i? d u=kbit/s
m["gem.11.tx_kbps"][] i? d u=kbit/s
m["gem.12.rx_kbps"][] i? d u=kbit/s
m["gem.12.tx_kbps"][] i? d u=kbit/s
m["gem.13.rx_kbps"][] i? d u=kbit/s
m["gem.13.tx_kbps"][] i? d u=kbit/s
m["gem.14.rx_kbps"][] i? d u=kbit/s
m["gem.14.tx_kbps"][] i? d u=kbit/s
m["gem.15.rx_kbps"][] i? d u=kbit/s
m["gem.15.tx_kbps"][] i? d u=kbit/s
m["cpu.irq_pm"][] i? d u=permille
m["uni.speed_mbps"][] i? d
m["pon.us_grant_kbps"][] i? d u=kbit/s
m["pon.us_alloc_ps"][] i? d u=per_s
m["irq.gtc_ds.max_us"][] i? d u=us
m["irq.gtc_ds.cpu_pm"][] i? d u=permille
m["irq.gtc_us.max_us"][] i? d u=us
m["irq.gtc_us.cpu_pm"][] i? d u=permille
m["irq.tmu.max_us"][] i? d u=us
m["irq.tmu.cpu_pm"][] i? d u=permille
m["irq.link.max_us"][] i? d u=us
m["irq.link.cpu_pm"][] i? d u=permille
m["irq.config.max_us"][] i? d u=us
m["irq.config.cpu_pm"][] i? d u=permille
m["tse.0.busy_pm"][] i? d u=permille
m["tse.1.busy_pm"][] i? d u=permille
m["tse.2.busy_pm"][] i? d u=permille
m["tse.3.busy_pm"][] i? d u=permille
m["tse.4.busy_pm"][] i? d u=permille
m["tse.5.busy_pm"][] i? d u=permille
m["fsqm.peak_used"][] i? d
m["fsqm.min_free"][] i? d
m["fsqm.pool"][] i? d
m["fsqm.peak_state"][] i? d
m["fsqm.t4u_irqs"][] i? d
m["alarm.any"][] i? d m=1 = any field of the driver's GTC alarm view is 1 (latched fields included)
m["alarm.sig_fail"][] i? d
m["alarm.sig_degrade"][] i? d
m["alarm.loss_of_signal"][] i? d
m["alarm.gem_lof"][] i? d m=1 = the hardware latched this event since its last acknowledge (no current state exists for it; only `onu gtcag` acknowledges, so an event at boot stays 1); not a live alarm, not reported to the OLT
m["alarm.gem_stv"][] i? d m=1 = the hardware latched this event since its last acknowledge (no current state exists for it; only `onu gtcag` acknowledges, so an event at boot stays 1); not a live alarm, not reported to the OLT
m["alarm.gtc_lof"][] i? d
m["alarm.gtc_lsf"][] i? d
m["alarm.ploam_rx_error"][] i? d
m["alarm.ploam_rx_buffer_error"][] i? d
m["alarm.ploam_tx_buffer_error"][] i? d m=1 = the hardware latched this event since its last acknowledge (no current state exists for it; only `onu gtcag` acknowledges, so an event at boot stays 1); not a live alarm, not reported to the OLT
m["alarm.counter_overflow"][] i? d m=1 = the hardware latched this event since its last acknowledge (no current state exists for it; only `onu gtcag` acknowledges, so an event at boot stays 1); not a live alarm, not reported to the OLT
m["alarm.plen_warning"][] i? d
m["alarm.plen_error"][] i? d
m["alarm.loss_of_allocation"][] i? d m=1 = a BW-map check latched since its last acknowledge (the whole latch word read as one); not a live alarm
m["alarm.ploam_dis"][] i? d
m["alarm.ploam_dact"][] i? d
m["alarm.ploam_mis"][] i? d
m["alarm.ploam_mem"][] i? d
m["alarm.ploam_suf"][] i? d
m["alarm.sig_fail.sets"][] i? d
m["alarm.sig_degrade.sets"][] i? d
m["alarm.loss_of_signal.sets"][] i? d
m["alarm.gem_lof.sets"][] i? d m=times loss of GEM delineation was latched since the GTC started (acknowledges + the open latch); a change between two samples = a new event
m["alarm.gem_stv.sets"][] i? d
m["alarm.gtc_lof.sets"][] i? d
m["alarm.gtc_lsf.sets"][] i? d
m["alarm.ploam_rx_error.sets"][] i? d
m["alarm.ploam_rx_buffer_error.sets"][] i? d
m["alarm.ploam_tx_buffer_error.sets"][] i? d
m["alarm.counter_overflow.sets"][] i? d
m["alarm.plen_warning.sets"][] i? d
m["alarm.plen_error.sets"][] i? d
m["alarm.loss_of_allocation.sets"][] i? d
m["alarm.sets"][] i? d
m["alarm.latch_resets"][] i? d
peak.id[] s d
peak.v[] i d
peak.t_ms[] i d u=ms
peak.win_ms[] i d u=ms

[doc.live_slow] fields of omng agent live (ubus call omci_ngd live, watch false)
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng agent live (ubus call omci_ngd live, watch false) | w omci_ngd | cad one sample a minute, always; the newest 1440 (24 h) kept
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key live_slow
m the minute history of the live sampler (not a file): traffic, light, PON state, errors, alarms; omng agent live reads it
seq i d
ring s d
tier s d
period_ms i d u=ms
inv_seq i d
cost.max_us i d u=us
cost.mean_us i d u=us
cost.ticks i d
t[] i d
m["cpu.util_pm"][] i? d u=permille
m["cpu.util0_pm"][] i? d u=permille
m["cpu.util1_pm"][] i? d u=permille
m["cpu.load1_x100"][] i? d u=0.01
m["cpu.ctxt_hz"][] i? d u=Hz
m["cpu.irq_hz"][] i? d u=Hz
m["mem.avail_kb"][] i? d u=KiB
m["mem.free_kb"][] i? d u=KiB
m["mem.cached_kb"][] i? d u=KiB
m["mem.shmem_kb"][] i? d u=KiB
m["net.conntrack"][] i? d
m["pon.state"][] i? d
m["pon.prev_state"][] i? d
m["live.sample_us"][] i? d u=us
m["pon.los"][] i? d
m["optic.rx_nw"][] i? d u=nW
m["optic.tx_nw"][] i? d u=nW
m["optic.bias_ua"][] i? d
m["optic.laser_c100"][] i? d u=0.01C
m["soc.die_c100"][] i? d u=0.01C
m["optic.vcc_mv"][] i? d
m["uni.link"][] i? d
m["uni.rx_kbps"][] i? d u=kbit/s
m["uni.tx_kbps"][] i? d u=kbit/s
m["uni.rx_pps"][] i? d u=packets/s
m["uni.tx_pps"][] i? d u=packets/s
m["gtc.hec_corr_ps"][] i? d u=per_s
m["gtc.hec_uncorr_ps"][] i? d u=per_s
m["gtc.bip_ps"][] i? d u=per_s
m["gtc.fec_corr_ps"][] i? d u=per_s
m["gtc.fec_uncorr_ps"][] i? d u=per_s
m["gtc.drop_ps"][] i? d u=per_s
m["gtc.eqd"][] i? d
m["pe.busy_pm"][] i? d u=permille
m["pe.pool_free"][] i? d
m["iqm.drop_ps"][] i? d u=per_s
m["tmu.drop_ps"][] i? d u=per_s
m["pe.health"][] i? d
m["sce.exc_lost_ps"][] i? d u=per_s
m["sce.discard_ps"][] i? d u=per_s
m["gem.0.rx_kbps"][] i? d u=kbit/s
m["gem.0.tx_kbps"][] i? d u=kbit/s
m["gem.1.rx_kbps"][] i? d u=kbit/s
m["gem.1.tx_kbps"][] i? d u=kbit/s
m["gem.2.rx_kbps"][] i? d u=kbit/s
m["gem.2.tx_kbps"][] i? d u=kbit/s
m["gem.3.rx_kbps"][] i? d u=kbit/s
m["gem.3.tx_kbps"][] i? d u=kbit/s
m["gem.4.rx_kbps"][] i? d u=kbit/s
m["gem.4.tx_kbps"][] i? d u=kbit/s
m["gem.5.rx_kbps"][] i? d u=kbit/s
m["gem.5.tx_kbps"][] i? d u=kbit/s
m["gem.6.rx_kbps"][] i? d u=kbit/s
m["gem.6.tx_kbps"][] i? d u=kbit/s
m["gem.7.rx_kbps"][] i? d u=kbit/s
m["gem.7.tx_kbps"][] i? d u=kbit/s
m["uni.speed_mbps"][] i? d
m["pon.us_grant_kbps"][] i? d u=kbit/s
m["fsqm.peak_used"][] i? d
m["alarm.any"][] i? d
m["alarm.sets"][] i? d
peak.id[] s d
peak.v[] i d
peak.t_ms[] i d u=ms
peak.win_ms[] i d u=ms
shaper_state.t_ms i? d u=ms
shaper_state.scan_t_ms i? d u=ms
shaper_state.ticks i d
shaper_state.scans i d
shaper_state.window i d
shaper_state.measurable b? d
shaper_state.enabled i d
shaper_state.skipped i d
shaper_state.calls i d
shaper_state.cost_us i d u=us
shaper_state.errors[] s d
shaper_state.shapers[].idx i d
shaper_state.shapers[].queue i? d
shaper_state.shapers[].tcont i? d
shaper_state.shapers[].sbin i d
shaper_state.shapers[].mode i d
shaper_state.shapers[].cir i d
shaper_state.shapers[].pir i d
shaper_state.shapers[].cbs i d
shaper_state.shapers[].pbs i d
shaper_state.shapers[].capped b d
shaper_state.shapers[].pass0 i? d
shaper_state.shapers[].pass1 i? d
shaper_state.shapers[].src0 i? d
shaper_state.shapers[].src1 i? d
shaper_state.shapers[].tbc0 i? d
shaper_state.shapers[].tbc1 i? d
shaper_state.shapers[].col i? d
shaper_state.shapers[].qosl i? d
shaper_state.shapers[].ts_tacc i? d
shaper_state.shapers[].fill0_pm i? d u=permille
shaper_state.shapers[].fill1_pm i? d u=permille
shaper_state.shapers[].throttling b? d
shaper_state.shapers[].samples i d
shaper_state.shapers[].throttled i d
shaper_state.shapers[].samples_1h i d
shaper_state.shapers[].throttled_1h i d
tcont_grant o?
tcont_grant.t_ms i d u=ms
tcont_grant.read_ms i d u=ms
tcont_grant.samples i d
tcont_grant.window_us i d u=us
tcont_grant.entries_nonzero i d
tcont_grant.entries_torn i d
tcont_grant.entries_invalid i d
tcont_grant.entries_repeat i d
tcont_grant.ids_dropped i d
tcont_grant.tcont_used i d
tcont_grant.tcont_changed b d
tcont_grant.sum_kbps i d u=kbit/s
tcont_grant.allocs[].alloc i d
tcont_grant.allocs[].slot i? d
tcont_grant.allocs[].omcc b d
tcont_grant.allocs[].hits i d
tcont_grant.allocs[].share_pm i d u=permille
tcont_grant.allocs[].kbps i d
tcont_grant.allocs[].bytes i d
tcont_grant.allocs[].idx_mask i d
tcont_grant.allocs[].flags_or i d

[doc.live_inv] fields of /var/run/omci-ng/live_inv.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/live_inv.json | w omci_ngd | cad at start, then when it changed
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key live_inv
m what the live sampler can read (inventory)
inv_seq i d
kernel s? d
cmdline s? p
cmdline_credentials o?
cmdline_credentials.secret b d
cmdline_credentials.text s s
start_uptime_s i d u=s
mem_total_kb i? d u=KiB
cpu_model s? d
bogomips_x100 i? d u=0.01
onu_version s? d
pe_fw_version s? d
cop_versions s? d
optic_version s? d
onu_id i? d
ds_fec b? d
us_fec b? d
response_time i? d
pe_count i? d
pe_vms i? d
pool_segments i? d
gem_in_use[] i d

[doc.qos_hw] fields of omng qos_hw --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng qos_hw --json | w omng qos_hw | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key qos_hw
m queues, T-CONTs, GEM ports as programmed in the chip
tconts[].idx i d
tconts[].alloc_id i d
tconts[].egress_port i? d
tconts[].preempt_port i? d
gem_ports[].id i d
gem_ports[].idx i d
gem_ports[].is_omci i d
gem_ports[].is_mc i d
gem_ports[].direction i d
gem_ports[].enable i d
gem_ports[].encryption i d
gem_ports[].us_valid i? d
gem_ports[].us o?
gem_ports[].us.queue i d
gem_ports[].us.egress_port i? d
gem_ports[].us.tcont i? d
gem_ports[].us.meter i? d
gem_ports[].us.queue_marking i d
gem_ports[].us.color_marking i d
gem_ports[].us.exception_profile i d
gem_ports[].us.ext_vlan i? d
gem_ports[].ds_valid i? d
gem_ports[].ds o?
gem_ports[].ds.bridge_ports[] i d
gem_ports[].ds.loop i d
gem_ports[].ds.lan_port i d
gem_ports[].ds.queue_select i d
gem_ports[].ds.queue_offset i d
gem_ports[].ds.mc i d
gem_ports[].ds.interworking i d
gem_ports[].ds.meter i? d
gem_ports[].ds.color_marking i d
gem_ports[].ds.exception_profile i d
gem_ports[].ds.ext_vlan i? d
queues[].idx i d
queues[].egress_port i? d
queues[].sbin i d
queues[].scheduler i d
queues[].input i d
queues[].tcont i? d
queues[].weight i d
queues[].mode i d
queues[].sbin_enable i d
queues[].wred i d
queues[].avg_weight i d
queues[].size i d
queues[].reservation i d
queues[].thr_red i d
queues[].thr_green_max i d
queues[].thr_green_min i d
queues[].thr_yellow_max i d
queues[].thr_yellow_min i d
queues[].p_green i d
queues[].p_yellow i d
queues[].path[] i d
queues[].shaper i? d
schedulers[].idx i d
schedulers[].weight i d
schedulers[].level i d
schedulers[].use_tcont i d
schedulers[].scheduler_id i d
schedulers[].port_idx i d
schedulers[].connected i d
schedulers[].use_regular i d
schedulers[].policy i d
schedulers[].priority_weight i d
shapers[].idx i d
shapers[].mode i d
shapers[].cir i d
shapers[].pir i d
shapers[].cbs i d
shapers[].pbs i d
shapers[].sbin i d
shapers[].scheduler i d
shapers[].input i d
meters[].idx i d
meters[].cir i d
meters[].pir i d
meters[].cbs i d
meters[].pbs i d
meters[].color_aware i d
meters[].mode i d
egress_ports[].epn i d
egress_ports[].enable i d
egress_ports[].thr_unassigned i d
egress_ports[].thr_green i d
egress_ports[].thr_yellow i d
egress_ports[].thr_red i d
calls i d
errors[] s d
cost_ms i d u=ms

[doc.vlan_hw] fields of omng vlan_hw --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng vlan_hw --json | w omng vlan_hw | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key vlan_hw
m what the packet engine does to VLAN tags
gem_ports[].id i d
gem_ports[].idx i d
gem_ports[].is_omci i d
gem_ports[].is_mc i d
gem_ports[].direction i d
gem_ports[].us o?
gem_ports[].us.incremental i d
gem_ports[].us.ext_vlan o?
gem_ports[].us.ext_vlan.index i d
gem_ports[].us.ext_vlan.mode i d
gem_ports[].ds o?
gem_ports[].ds.lan_port i d
gem_ports[].ds.bridge_ports[] i d
gem_ports[].ds.ext_vlan o?
gem_ports[].ds.ext_vlan.index i d
gem_ports[].ds.ext_vlan.mode i d
lan_ports[].idx i d
lan_ports[].incremental i d
lan_ports[].ingress o?
lan_ports[].ingress.index i d
lan_ports[].ingress.mode i d
lan_ports[].egress o?
lan_ports[].egress.index i d
lan_ports[].egress.mode i d
lan_ports[].egress2 o?
lan_ports[].egress2.index i d
lan_ports[].egress2.mode i d
lan_ports[].mc_ingress o?
lan_ports[].mc_ingress.index i d
lan_ports[].mc_egress o?
lan_ports[].mc_egress.index i d
lan_ports[].interworking.option i d
lan_ports[].interworking.bridge_port i d
lan_ports[].interworking.base_queue i d
bridge_ports[].idx i d
bridge_ports[].bridge i d
bridge_ports[].tp_type i d
bridge_ports[].tp i d
bridge_ports[].state i d
bridge_ports[].ingress_filter i? d
bridge_ports[].egress_filter i? d
bridge_ports[].ingress_untagged_drop i d
bridge_ports[].egress_untagged_drop i d
tagging_filters[].idx i d
tagging_filters[].tci_mask i d
tagging_filters[].pass_on_match i d
tagging_filters[].tagged_drop i d
tagging_filters[].tagged_pass i d
tagging_filters[].investigate s? d
tagging_filters[].tagged s d
tagging_filters[].untagged_drop_bit i? d
tagging_filters[].tcis[] i d
tagging_filters[].vids[] i d
ext_vlans[].idx i d
ext_vlans[].valid i d
ext_vlans[].input_tpid i d
ext_vlans[].output_tpid i d
ext_vlans[].rule_ptr i d
ext_vlans[].dscp_ptr i d
ext_vlans[].used_by[].by s d
ext_vlans[].used_by[].gem i? d
ext_vlans[].used_by[].lan_port i? d
ext_vlans[].used_by[].mode i d
ext_vlans[].rules[].row i d
ext_vlans[].rules[].treatment_valid i d
ext_vlans[].rules[].raw s d
ext_vlans[].rules[].filter.tags[] i d
ext_vlans[].rules[].filter.default b d
ext_vlans[].rules[].filter.ethertype[] i d
ext_vlans[].rules[].filter.outer.prio i? d
ext_vlans[].rules[].filter.outer.vid i? d
ext_vlans[].rules[].filter.outer.input_tpid b d
ext_vlans[].rules[].filter.outer.de i? d
ext_vlans[].rules[].filter.inner.prio i? d
ext_vlans[].rules[].filter.inner.vid i? d
ext_vlans[].rules[].filter.inner.input_tpid b d
ext_vlans[].rules[].filter.inner.de i? d
ext_vlans[].rules[].treatment.discard b d
ext_vlans[].rules[].treatment.keep_outer b d
ext_vlans[].rules[].treatment.keep_inner b d
ext_vlans[].rules[].treatment.taga.treatment i d
ext_vlans[].rules[].treatment.taga.vid i d
ext_vlans[].rules[].treatment.taga.tpid i d
ext_vlans[].rules[].treatment.tagb.treatment i d
ext_vlans[].rules[].treatment.tagb.vid i d
ext_vlans[].rules[].treatment.tagb.tpid i d
ext_vlans[].rules[].from o?
ext_vlans[].rules[].from.tags i d
ext_vlans[].rules[].from.vid i? d
ext_vlans[].rules[].from.prio i? d
ext_vlans[].rules[].from.inner_vid i? d
ext_vlans[].rules[].from.inner_prio i? d
ext_vlans[].rules[].from.ethertype s? d
ext_vlans[].rules[].to o?
ext_vlans[].rules[].to.discard b d
ext_vlans[].rules[].to.tags i? d
ext_vlans[].rules[].to.vid i? d
ext_vlans[].rules[].to.prio i? d
ext_vlans[].rules[].to.vid_copy s? d
ext_vlans[].rules[].to.prio_copy s? d
ext_vlans[].rules[].to.added i? d
ext_vlans[].rules[].to.removed i? d
ext_vlans[].rules[].to.stack[].src s d
ext_vlans[].rules[].to.stack[].vid_code i? d
ext_vlans[].rules[].to.stack[].prio_code i? d
ext_vlans[].rules[].to.stack[].tpid_code i? d
ext_vlans[].rules[].unnamed_bits b d
ext_vlans[].rule_count i d
ext_vlans[].rows_read i d
ext_vlans[].end_seen b d
calls i d
errors[] s d
cost_ms i d u=ms

[doc.slot_inspect] fields of omng slot_inspect /dev/mtdN --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng slot_inspect /dev/mtdN --json | w omng slot_inspect | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key slot_inspect
m what a firmware slot holds
slot i? d
dev s d
dev_bytes i d u=B
uimage o?
uimage.name s d
uimage.created_s i d u=s
uimage.size i d
uimage.load i d
uimage.entry i d
uimage.header_crc i d
uimage.data_crc i d
uimage.data_crc_ok b? d
uimage.comp s d
rootfs.type s? d
rootfs.compression s? d
rootfs.offset i? d
rootfs.bytes i? d
rootfs.block_size i? d
rootfs.created_s i? d u=s
files./etc/openwrt_release s? d
files./etc/openwrt_version s? d
files./opt/lantiq/image_version s? d
files./etc/peterpon_release s? d
package_db s? d
packages l?
packages[].name s d
packages[].version s d
cost_ms i d u=ms
cpu_ms i d u=ms
read_bytes i d u=B
rss_peak_kb i? d u=KiB
errors[] s d

[doc.uboot_inspect] fields of omng uboot_inspect --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng uboot_inspect --json | w omng uboot_inspect | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key uboot_inspect
m the boot loader: version, built-in vs in-use settings
dev s d
dev_bytes i d u=B
used_bytes i d u=B
digest o?
digest.used.md5 s d
digest.used.sha256 s d
digest.whole.md5 s d
digest.whole.sha256 s d
version s? d
banners[].offset i d
banners[].text s d
banners[].release s? d
banners[].date s? d
banners[].time s? d
banners[].ident s? d
banners[].built s? d
compiler s? d
linker s? d
board s? d
build s? d
prompt s? d
default_env o?
default_env.offset i d
default_env.bytes i d
default_env.count i d
default_env.trimmed b d
default_env.entries[].name s d
default_env.entries[].value s d
other_env_blocks[].offset i d
other_env_blocks[].bytes i d
other_env_blocks[].count i d
other_env_blocks[].trimmed b d
other_env_blocks[].same_as_first b d
other_env_blocks[].entries l?
other_env_blocks[].entries[].name s d
other_env_blocks[].entries[].value s d
cost_ms i d u=ms
cpu_ms i d u=ms
read_bytes i d u=B
rss_peak_kb i? d u=KiB
errors[] s d

[doc.mib] fields of /var/run/omci-ng/mib.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/mib.json | w omci_mib --build | cad on demand (LuCI MIB page, the logger)
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key mib
m the whole MIB decoded with each ME's origin (omci_mib --json prints it)
version i d
complete b d
cached b d
stale b d
busy b d
settling b d
settle_ms i d u=ms
shared b d
list_only b d
built_s i? d u=s
build_ms i? d u=ms
phase_ms.pipe i d
phase_ms.template i d
phase_ms.recording i d
phase_ms.parse i d
phase_ms.template_diff i d
phase_ms.history i d
phase_ms.links i d
cache_key s? d
key o?
key.mib_sync i? d
key.md s? d
key.resets i? d
key.spawns i? d
key.recipe_mtime i? d
key.ours s? d
key.gen i? d
key.seq i? d
mib_sync i? d
me_count i? d
omcc i? d
tm_option i? d
pipe_calls i? d
pipe_rounds i? d
source s d
api_calls i d
api_pages i d
template o?
template.path s? d
template.readable b d
template.entries i? d
template.hidden i? d
template.error s? d
recording o?
recording.available b d
recording.error s? d
recording.shown i? d
recording.written i? d
recording.held i? d
recording.on b? d
recording.first_seq i? d
recording.last_seq i? d
recording.reset_seq i? d
recording.reset_t i? d
recording.complete b d
recording.events i? d
ours o?
ours.bridge_port o?
ours.bridge_port.inst i d
ours.bridge_port.bridge i? d
ours.bridge_port.tp_type i? d
ours.bridge_port.tp_inst i? d
ours.ds_split[].me171 i d
ours.ds_split[].mapper i? d
ours.ds_split[].vid i? d
counts.template i d
counts.olt i d
counts.ours i d
counts.onu i d
counts.unknown i d
secret_rule.all[] i d
secret_rule.attrs{}[] i d
classes{}.name s? d
classes{}.g988 s? d
classes{}.flags i? d
classes{}.attrs[].n i d
classes{}.attrs[].name s d
classes{}.attrs[].g988 s d
classes{}.attrs[].size i d
classes{}.attrs[].props s d
classes{}.attrs[].fmt s d
classes{}.attrs[].printed b d
mes[].class i d
mes[].inst i d
mes[].origin s d
mes[].origin_why s? d
mes[].upload b d
mes[].alarms s? d
mes[].error x? d
mes[].attrs{}.class s d
mes[].attrs{}.secret b d
mes[].attrs{}.raw s? own
mes[].attrs{}.rows l?
mes[].attrs{}.rows[] s own
mes[].attrs{}.v x? own
mes[].attrs{}.error s own
mes[].attrs{}.hdr.name s d
mes[].attrs{}.hdr.size i? d
mes[].attrs{}.hdr.props s d
mes[].attrs{}.hdr.fmt s d
mes[].attrs{}.masked b d
mes[].template o?
mes[].template.hidden b d
mes[].template.diff{}.raw s? own
mes[].template.diff{}.class s d
mes[].template.diff{}.secret b d
mes[].template.diff{}.unconverted b d
mes[].template.diff{}.masked b d
mes[].history[].seq i d
mes[].history[].t i? d
mes[].history[].type s? d
mes[].history[].from s d
mes[].history[].result i? d
mes[].history[].result_name s? d
mes[].history[].mask i? d
mes[].history[].attrs[].n i? d
mes[].history[].attrs[].text s own
mes[].history[].attrs[].class s d
mes[].history[].attrs[].secret b? d
mes[].history[].attrs[].masked b d
mes[].history[].reply[].n i? d
mes[].history[].reply[].text s own
mes[].history[].reply[].class s d
mes[].history[].reply[].secret b? d
mes[].history[].reply[].masked b d
mes[].history[].changed b d
mes[].history[].secret b d
mes[].history_total i d
links[][6] i d
refused[].type s? d
refused[].action i? d
refused[].class i d
refused[].inst i d
refused[].result i d
refused[].result_name s? d
refused[].count i d
refused[].first_seq i? d
refused[].last_seq i? d
refused[].last_t i? d
refused[].mask i? d
refused[].exists b d
stored[].class i d
stored[].inst i d
stored[].actions[] s d
stored[].count i d
errors[].code s d
errors[].class i? d
errors[].inst i? d
errors[].text s? d

[doc.qos_prov] fields of omci_qos_prov --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omci_qos_prov --json | w omci_qos_prov | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key qos_prov
m QoS the OLT provisioned in OMCI
version i d
complete b d
source.mib s? d
source.mib_built_s i? d u=s
source.mib_sync i? d
source.hardware b d
source.recording b d
source.recording_complete b? d
tm_option i? d
iop_mask i? d
iop_known b d
td_target s? d
descriptors[].inst i d
descriptors[].exists b d
descriptors[].cir i? d
descriptors[].pir i? d
descriptors[].cbs i? d
descriptors[].pbs i? d
descriptors[].color_mode i? d
descriptors[].ingress_color_marking i? d
descriptors[].egress_color_marking i? d
descriptors[].meter_type i? d
descriptors[].rate_scale i d
descriptors[].accepted b d
descriptors[].reject s? d
descriptors[].created o?
descriptors[].created.seq i d
descriptors[].created.t i? d
descriptors[].set o?
descriptors[].set.seq i d
descriptors[].set.t i? d
descriptors[].uses[].class i d
descriptors[].uses[].inst i d
descriptors[].uses[].attr i d
descriptors[].uses[].dir s d
descriptors[].uses[].td i d
descriptors[].uses[].gem_port i? d
descriptors[].uses[].applied s d
descriptors[].uses[].why_not s? d
descriptors[].uses[].target s? d
descriptors[].uses[].expect o?
descriptors[].uses[].expect.cir i d
descriptors[].uses[].expect.pir i d
descriptors[].uses[].expect.cbs i d
descriptors[].uses[].expect.pbs i d
descriptors[].uses[].expect.mode i d
descriptors[].uses[].expect.color_aware i? d
descriptors[].uses[].hw o?
descriptors[].uses[].hw.kind s d
descriptors[].uses[].hw.idx i d
descriptors[].uses[].hw.queue i? d
descriptors[].uses[].match s? d
descriptors[].uses[].candidates[] i d
descriptors[].uses[].order_known b d
objects[].kind s d
objects[].idx i d
objects[].cir i d
objects[].pir i d
objects[].cbs i d
objects[].pbs i d
objects[].mode i d
objects[].color_aware i? d
objects[].at_max b d
objects[].where o?
objects[].where.queue i? d
objects[].where.tcont i? d
objects[].where.scheduler i? d
objects[].where.input i? d
objects[].where.gem_port i? d
objects[].where.dir s? d
objects[].source s d
objects[].td i? d
objects[].td_alts[] i d
objects[].via o?
objects[].via.class i d
objects[].via.inst i d
objects[].via.attr i d
objects[].via.dir s d
objects[].via.gem_port i? d
objects[].confidence s? d
counts.descriptors i d
counts.uses i d
counts.applied i d
counts.objects i d
counts.from_omci i d
errors[] s d

[doc.us_grant] fields of omng us_grant --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng us_grant --json | w omng us_grant | cad on demand (measure during an upload)
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key us_grant
m upstream bandwidth the OLT really grants
version i d
window_ms i d u=ms
elapsed_ms i d u=ms
measured_ms i d u=ms
intervals.valid i d
intervals.full i d
intervals.stalled i d
intervals.implausible i d
buckets.count i d
buckets.loaded i d
ploam_state.start i? d
ploam_state.end i? d
o5 b d
load s? d
grant_kbps i? d u=kbit/s
cap_kbps i? d u=kbit/s
plateau o?
plateau.kbps i d
plateau.min_kbps i d u=kbit/s
plateau.max_kbps i d u=kbit/s
plateau.spread_pm i d u=permille
plateau.buckets i d
plateau.ms i d
plateau.start_ms i d u=ms
plateau.data_kbps i d u=kbit/s
plateau.data_pm i d u=permille
plateau.idle_pm i d u=permille
data_kbps i? d u=kbit/s
idle_kbps i? d u=kbit/s
idle_pm i? d u=permille
data_pm i? d u=permille
line_pm i? d u=permille
bytes_per_125us i? d
allocs_per_s i? d u=s
allocs_per_125us_pm i? d u=permille
bytes_per_alloc i? d
spread_kbps o?
spread_kbps.min i d
spread_kbps.max i d
split s? d
alloc_ids[].alloc i d
alloc_ids[].slot i? d
alloc_ids[].omcc b d
alloc_ids[].hits i d
alloc_ids[].bytes_per_hit i d
alloc_ids[].share_pm i? d u=permille
alloc_ids[].est_kbps i? d u=kbit/s
constants.line_kbps i d u=kbit/s
constants.period_us i d u=us
constants.idle_unit_bytes i d u=B
constants.interval_ms i d u=ms
constants.full_idle_pm i d u=permille
constants.bucket_ms i d u=ms
constants.loaded_data_pm i d u=permille
constants.plateau_spread_pm i d u=permille
constants.plateau_min_buckets i d
errors[] s d
cost_ms i d u=ms

[doc.mgmt_probe] fields of omng mgmt_probe --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng mgmt_probe --json | w omng mgmt_probe | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key mgmt_probe
m does the management-VLAN IP host work
version s d
configured b d
mgmt_vlan i? d
iface s d
device s d
port.lan_port i d
port.epn i d
port.netdev s d
fibre.ploam_state i? d
fibre.o5 b d
fibre.carrier b? d
fibre.up b? d
counters.present b d
counters.rx_packets i d
counters.rx_bytes i d u=B
counters.tx_packets i d
counters.tx_bytes i d u=B
counters.rx_errors i d
counters.rx_dropped i d
counters.tx_errors i d
counters.tx_dropped i d
window o?
window.ms i d
window.delta_ok b d
window.rx_packets i d
window.rx_bytes i d u=B
window.tx_packets i d
window.tx_bytes i d u=B
lease.leased b d
lease.ipv4 s? p
verdict s d
diagnosis s? d
reason s d
errors[] s d
cost_ms i d u=ms

[doc.flash_health] fields of omng flash_health --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng flash_health --json | w omng flash_health | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key flash_health
m the flash part, bit-rot, program/erase failures
version i d
available b d
reason s? d
supported b d m=internal ECC + error latch (S25FL128S): the bit-rot scan works; false on W25Q128 / Macronix (exit 1, no fault)
part s? d v=s25fl128s0|s25fl128s1|w25q128|mx25l128xx|unknown m=mx25l128xx = Macronix c22018 (nine parts share the id)
jedec s? d
sysfs_part s? d
part_match b? d m=part == the kernel's name for the chip (false: exit 2)
registers.sr1 i? d
registers.sr2 i? d
registers.sr3 i? d
registers.cr1 i? d
registers.scur i? d m=Macronix security register: bit 7 WPSEL, 6 E_FAIL, 5 P_FAIL, 3/2 erase/program suspended, 1/0 OTP locked
err_latch.supported b? d
err_latch.p_err b? d m=a program failure latched (S25FL128S SR1 bit 6; Macronix with SFDP SCUR bit 5: E parts keep it until a power-down, F/G parts show the last program only; a write to a protected area sets it too)
err_latch.e_err b? d m=an erase failure latched (S25FL128S SR1 bit 5; Macronix SCUR bit 6, as p_err)
err_latch.reason s? d
ecc.supported b? d
ecc.reason s? d
unique_id s? p m=identifies the unit; null on Macronix
unique_id_bits i? d
sfdp o?
sfdp.present b d m=false = an MX25L12805D (no SFDP, no error flags)
sfdp.revision s? d
sfdp.headers i d
sfdp.tables[].id i d
sfdp.tables[].revision s d
sfdp.tables[].dwords i d
sfdp.tables[].ptr i d
sfdp.bfpt_dwords i? d
sfdp.read_1_1_2 b? d
sfdp.read_1_2_2 b? d
sfdp.read_1_1_4 b? d
sfdp.read_1_4_4 b? d
sfdp.read_4_4_4 b? d
sfdp.op_1_1_4 i? d
sfdp.dummy_1_1_4 i? d
sfdp.qer i? d m=quad-enable requirement (2 = SR1 bit 6); null on E parts
sfdp.four_byte_table b d
sfdp.suspend b? d
sfdp.published_match s? d m=the part whose datasheet publishes these tables (MX25L12835E/-36E/-45E/-73F/-45G); null: none (-35F/-33F/-72F publish none)
sfdp.bytes s d
scan o?
scan.mode s d
scan.start i? d
scan.end i? d
scan.units_planned i d
scan.done b d
scan.units i d
scan.unreadable i d
scan.eccdi i d
scan.eeccd i d
scan.eecc i d
scan.ecc_events[].addr i d
scan.ecc_events[].eccsr i d
scan.ecc_events_truncated b d
scan.unreadable_units[] i d
scan.unreadable_truncated b d
scan.runs[].addr i d
scan.runs[].units i d
scan.runs[].eccsr i d
scan.runs_truncated b d
scan.partitions[].mtd i d
scan.partitions[].name s d
scan.partitions[].offset i d
scan.partitions[].size i d
scan.partitions[].units_planned i d
scan.partitions[].units i d
scan.partitions[].unreadable i d
scan.partitions[].eccdi i d
scan.partitions[].eeccd i d
scan.partitions[].eecc i d
scan.reads i d
scan.busy_retries i d
scan.ms i d
errors[] s d
busy_retries i d
cost_ms i d u=ms

[doc.flash_test] fields of /var/run/omci-ng/flash_test.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/flash_test.json | w omng flash_test | cad while a test runs
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key flash_test
m a flash test of a free slot
version i d
mode s d
state s d
verdict s d
slot i? d
booted i? d
committed i? d
mtd i? d
offset i d
size i d
blocks i d
refused[] s d
part.name s? d
part.ecc b d
part.error_latch b d
part.erase_max_ms i d u=ms
part.program_max_ms i d u=ms
cannot_detect[] s d
patterns[] s d
seed i d
estimate_s i d u=s
progress o?
progress.pass i d
progress.passes i d
progress.phase s d
progress.block i d
result o?
result.blocks_ok i d
result.blocks_failed i d
result.failed[].block i d
result.failed[].addr i d
result.failed[].why[] s d
result.failed[].bits_stuck_1 i d
result.failed[].bits_stuck_0 i d
result.failed[].ecc_units i d
result.failed_truncated b d
result.bits_stuck_1 i d
result.bits_stuck_0 i d
result.ecc_corrected_units i d
result.ecc_off_units i d
result.ecc_status_unreadable b d
result.slow_blocks i d
result.erase_ms_max i d
result.erase_ms_avg i d
result.program_ms_max i d
result.program_ms_avg i d
result.operations i d
result.end_state s d
env.invalidated b d
env.retired b d
env.flash_bad s? d
env.error s? d
errors[] s d
ms i d

[doc.flash_map] fields of /var/run/omci-ng/flash_map.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/flash_map.json | w omng flash_map | cad while a job runs; omng flash_map show --json for the map
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key flash_map
m the flash layout and a running copy/backup job
map o?
map.flash_size i d
map.erase_size i d
map.running i? d
map.ram_boot b d
map.committed i? d
map.layout.kind s d
map.layout.boundary i? d
map.layout.factory b d
map.layout.why s? d
map.layout.max_kernel_size i? d
map.layout.table_matches b d
map.layout.pending s? d
map.partitions[].name s d
map.partitions[].offset i d
map.partitions[].size i d
map.partitions[].mtd i? d
map.partitions[].running b d
map.partitions[].valid i? d
map.partitions[].committed b d
map.partitions[].retired b d
map.partitions[].image_span i? d
map.partitions[].alias_of s d
map.fit.image_span i? d
map.fit.overlay_min_blocks i d
map.fit.boundary_min i? d
map.fit.boundary_max i? d
map.fit.factory_boundary i d
map.fit.settings_max i d
map.refused.copy[].code s d
map.refused.copy[].text s d
map.refused.single[].code s d
map.refused.single[].text s d
map.refused.factory[].code s d
map.refused.factory[].text s d
map.refused.boundary[].code s d
map.refused.boundary[].text s d
job o?
job.verb s d
job.mode s d
job.state s d
job.op s? d
job.phase s? d
job.refused[].code s d
job.refused[].text s d
job.target i? d
job.boundary i? d
job.progress.done i d
job.progress.total i d
job.settings.included b d
job.settings.bytes i d
job.settings.blocks i d
job.env.invalidated b d
job.env.layout_written b d
job.env.marker b d
job.env.validated b d
job.verify.source_sha256 s? d
job.verify.target_sha256 s? d
job.error s? d
job.elapsed_ms i d u=ms
backup.parts[].name s d
backup.parts[].file s d
backup.parts[].offset i d
backup.parts[].size i d
backup.parts[].live b d
backup.tar_bytes i d u=B
backup.layout s d
backup.command s d
sums[].name s d
sums[].size i d
sums[].sha256 s p

[doc.service_map] fields of /var/run/omci-ng/service_map.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/service_map.json | w omcid | cad every compile: 1 s after an OLT write burst, on a uvlan/tvlan/mgmt_vlan change; a multicast service's traffic: its state at once, its counts at most once a minute (read every 10 s); also ubus call omcid services
env none: a bare document whose own pid / updated_s (below) let get doc: answer age_s and writer_running
m the OLT's services decoded: GEM ports, T-CONTs, VLAN steps, whether each reaches the router
tool s d
v i d
pid i? d m=the omcid process that compiled the map (null before the first compile)
mib_gen i d
compiled_ms i d u=ms m=monotonic time of the compile
router_point o?
router_point.class i d
router_point.inst i d
router_point.source s? d v=plan|routed|module m=plan = the OLT's own port there carries its services; routed = the OLT put them on a point the module lacks (or on another LAN of it) and they reach the router through this one; module = no service on a UNI-side point yet
router_point.held b d m=kept against a later plan because traffic has passed on its services
router_point.why s d
router_point.plan[].port i d
router_point.plan[].bridge i d
router_point.plan[].class i d
router_point.plan[].inst i d
router_point.plan[].present b d m=the module has this point (false: R5 routes its services when they are the plan's)
router_point.plan[].services i d m=the OLT's unicast services on that point's bridge
lan o?
lan.bridge i? d
lan.port i? d
lan.rule s? d
untagged o?
untagged.source s d v=none|olt|owner m=olt = as the OLT set up the router's port (its VLAN rule, its filter, or no VLAN operation: unchanged), whether or not a service takes them; owner = the PVID setting (uvlan); none = no bridge at the router's port yet
untagged.olt_vid x? d m=what the OLT receives for them: a VLAN id, untagged, null (dropped or not known)
untagged.pcp i? d
untagged.why s d
service_check o?
service_check.state s d v=off|watching|answered|unanswered|no_request|unavailable m=answered = the router's request got an answer; unanswered = it asked at least twice in 3 minutes, no answer; no_request = it asked nothing (nothing to judge); unavailable = the module cannot watch the router's requests on this image (nothing was watched: no verdict)
service_check.proto s? d
service_check.vid x? d
service_check.requests i d
service_check.answers i d
service_check.since_s i? d u=s m=monotonic s the check was armed (the change it judges)
service_check.watch_on b d m=the module is receiving copies of the router's DHCP / PPPoE discovery frames now (the packet engine forwards the frames themselves)
service_check.reason s? d v=observer_unavailable m=why the check could not watch (null: it could): observer_unavailable = the packet engine on this image does not copy the router's DHCP / PPPoE frames to the module, so nothing is switched on
services[].id s d
services[].bridge i? d
services[].ani o?
services[].ani.me47 i? d
services[].ani.port_num i? d
services[].ani.class i? d
services[].ani.inst i? d
services[].gems[] i d
services[].gem_ports[].id i d
services[].gem_ports[].ctp i d
services[].gem_ports[].direction s? d
services[].gem_ports[].tcont o?
services[].gem_ports[].tcont.inst i d
services[].gem_ports[].tcont.alloc_id i? d
services[].gem_ports[].pbits[] i d
services[].gem_ports[].queue o?
services[].gem_ports[].queue.inst i d
services[].gem_ports[].queue.priority i d
services[].gem_ports[].queue.weight i d
services[].gem_ports[].queue.policy s? d
services[].gem_ports[].rate_up o?
services[].gem_ports[].rate_up.cir i d
services[].gem_ports[].rate_up.pir i d
services[].gem_ports[].rate_down o?
services[].gem_ports[].rate_down.cir i d
services[].gem_ports[].rate_down.pir i d
services[].mc b d
services[].us[].router_vid x? d m=VLAN id the router sends; any / untagged where frames cross unchanged
services[].us[].olt_vid x? d
services[].us[].pcp i? d
services[].us[].ethertype s d v=ipv4|pppoe|arp|ipv6|eapol|code N m=the Ethertype the VLAN rule filters on (eapol = 0x888E, IEEE 802.1X; code N = another G.988 filter code)
services[].us[].router_pcp i d m=the router-side priority the VLAN rule filters on (present only when it keys on one)
services[].ds[].olt_vid x? d
services[].ds[].router_vid x? d
services[].role s d v=unicast|multicast|broadcast|rf m=broadcast = downstream only; rf = an RF video output the OLT set up (no GEM port: TV on the fibre's video wavelength)
services[].delivered s d v=yes|no|unknown m=reaches the router point both ways (no: why says what); STRUCTURAL: the set-up can reach the router, not that frames do (a multicast service: traffic.state says that)
services[].why s d
services[].rules[] s d
services[].absent_uni b d m=a service of a UNI this module does not have
services[].igmp o?
services[].igmp.subscriber i? d
services[].igmp.profile o?
services[].igmp.profile.class i d
services[].igmp.profile.inst i d
services[].igmp.version i? d
services[].igmp.us_ctrl i? d
services[].igmp.ds_ctrl i? d
services[].igmp.groups i d
services[].traffic o?
services[].traffic.state s d v=seen|not_seen|unknown m=multicast only (null otherwise): seen = 1000+ multicast frames passed the module toward the router since the first read of this MIB generation (latched); not_seen = counted, fewer; unknown = not counted (reason: no_bridge_port, not_read, read_failed)
services[].traffic.reason s? d
services[].traffic.forwarded i? d m=frames the service's bridge port passed on toward the router since since_s (bridge-port totals: good - discarded); arrived = frames that came in on it from the OLT (the multicast GEM port is shared by every ONT on the fibre: arriving frames may be other subscribers' channels)
services[].traffic.arrived i? d
services[].traffic.since_s i? d u=s
services[].traffic.checked_s i? d u=s
services[].traffic.channels i? d m=channels (groups) the module's multicast core holds for the router now, after its joins
services[].stored b d m=the OLT's Create of this bridge port was stored and answered done, not carried out
services[].plan.point o?
services[].plan.point.class i d
services[].plan.point.inst i d
services[].plan.point.present b d
services[].plan.any b d
services[].plan.vids[] i d
services[].plan.olt[].router_vid x? d
services[].plan.olt[].olt_vid x? d
services[].decision s? d v=passed|translated|routed|stored_only|owner_override|not_delivered m=what the module did: passed = VLANs cross unchanged; translated = a rule changes the VLAN; routed = the OLT put it on a point the module lacks; stored_only = the OLT's request was kept, not carried out; owner_override = a setting of the owner's decides
services[].reason s? d v=needs_uni|needs_phone|needs_rf|module_ip_host|no_bridge|no_router_point|no_gem_port|olt_incomplete|owner_setting|no_vlan_match|duplicate_upstream|not_realised|unknown m=why a service is not delivered (null when it is): needs_uni = a UNI the module lacks; needs_phone = the operator's VoIP kept at the module's IP host (no phone port); needs_rf = RF video (no RF output); module_ip_host = it ends at the module's own IP host and stays there (ip_host.kept says why)
services[].purpose s d v=internet|tv|voice|management|unknown m=what the service is for, as far as the module can tell (purpose_src says how)
services[].purpose_src s? d v=multicast|rf_video|sip|mgmt_vlan|olt_rule|owner|only_service m=how the purpose was decided
services[].router o?
services[].router.vid x? d
services[].router.pcp i? d
services[].delivery.choice s? d v=tagged|untagged|vlan|any|none m=how the service reaches the router now: tagged = with the operator's VLAN; untagged; vlan = with another VLAN (router.vid); any = every VLAN crosses; none = not delivered; null = not known (delivered unknown)
services[].delivery.by s d v=engine|owner m=whose choice that is: the module's own (engine), or a uvlan / tvlan setting of the owner's naming the service's VLAN (owner)
services[].delivery.olt_vid i? d m=the operator VLAN an owner's choice for this service keys on (uvlan N / tvlan R:N with N = it); null = the service has no VLAN of its own (none, several, every VLAN, or one another service also takes): not choosable
services[].ip_host o?
services[].ip_host.port i d
services[].ip_host.class i d
services[].ip_host.inst i d
services[].ip_host.vid i? d
services[].ip_host.passed b d
services[].ip_host.kept s? d v=mgmt_vlan|olt_address|two_services|router_filter|other_bridge m=why it stays on the module only (null: passed to the router): mgmt_vlan = the owner's management VLAN; olt_address = the OLT set the IP host's address itself (it reaches the module there); two_services = two services take the VLAN; router_filter = the router port's VLAN filter cannot take it; other_bridge = no port of the router's is in its bridge
services[].ip_host.address s? d v=dhcp|static m=the IP host's addressing as the OLT configured it (null: the OLT configured none) — what the router must do there
services[].ip_host.sip b d m=the OLT set up SIP (a SIP agent / user): the VLAN is the operator's voice
services[].ip_host.mac s? p m=the IP host's MAC as the OLT last read it (an operator may admit only this MAC on the VLAN)
tconts[].inst i d
tconts[].alloc_id i d
tconts[].gems[] i d
local o?
local.untag o?
local.untag.router_vid x d
local.untag.olt_vid x d
local.untag.placed b d m=the PVID's rule is in force on the router port (false: why says what stops it)
local.untag.why s? d
local.untag.reason s? d v=olt_me78|lan_slot_held|no_local_id|no_bridge|no_router_point|write_failed|in_force|not_carried|filter_refuses|per_gem_rule|map_full m=why as a code (a page translates it)
local.untag.carried s? d v=yes|no|unknown m=a service of the OLT passes the VLAN the PVID sends (null while not in force)
local.tvlan[].router_vid i d
local.tvlan[].router_pcp i? d
local.tvlan[].olt_vid x d
local.tvlan[].olt_pcp i? d
local.tvlan[].placed b d m=this translation pair's rule is in force (false: why says what stops it)
local.tvlan[].why s? d
local.tvlan[].reason s? d v=local.untag.reason's, pair_replaced m=why as a code
local.tvlan[].carried s? d v=yes|no|unknown m=a service of the OLT passes the operator-side VLAN of the pair (null while not in force)
local.mgmt_vid i? d
local.mgmt_delivered b? d
local.mgmt_placed b? d m=the management VLAN's port on the module is in force (null: no management VLAN set)
local.mgmt_why s? d m=where the management VLAN stands, in plain words
local.mgmt_reason s? d v=olt_mgmt_port|no_bridge|no_router_point|no_ip_host|no_local_id|write_failed|in_force|not_carried m=mgmt_why as a code
local.refused[].option s d
local.refused[].text s? d
local.refused[].why s? d
overlay[].op s d
overlay[].class i d
overlay[].inst i d
overlay[].attr i? d
overlay[].rule s d
overlay[].note s d
conflicts[].rule s d
conflicts[].text s d
unknown[].class i d
unknown[].inst i d
unknown[].field s d
unknown[].raw i d
updated_s i? d u=s m=monotonic s of the compile that made the map (the age: /proc/uptime minus it; get doc: answers age_s)

[doc.tv] fields of /var/run/omci-ng/tv.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/tv.json | w omcid | cad on a compile or a join / leave (at most 1/s); counters every 60 s, every 10 s while read over ubus; none without multicast
env none: a bare document whose own pid / updated_s (below) let get doc: answer age_s and writer_running
m the TV service: the OLT's set-up (source olt), the router's channels (router), the multicast core's counts (module), traffic (measured)
tool s d
v i d
pid i? d
mib_gen i? d
present b? d m=the OLT set up multicast (null: not read yet)
why s d
services[].service s d m=its id in doc:service_map, which keeps its delivery, VLAN pairs and traffic seen
services[].source s d
services[].gems[] i d
services[].profile o?
services[].profile.class i d
services[].profile.inst i d
services[].profile.version i d
services[].profile.protocol s? d
services[].profile.function s d v=snooping|snooping_proxy|proxy|code N
services[].profile.immediate_leave b d
services[].profile.robustness i d
services[].profile.querier s? d
services[].profile.query_interval_s i d u=s
services[].profile.max_response_ds i d u=0.1 s
services[].profile.last_member_ds i d u=0.1 s
services[].profile.unauth_join s d v=drop|forward
services[].profile.up.ctrl i d
services[].profile.up.action s d v=as_sent|add_tag|replace_tag|replace_vid|code N
services[].profile.up.tci i d
services[].profile.up.vid i? d
services[].profile.up.pcp i? d
services[].profile.up.rate_pps i? d u=packets/s
services[].profile.down.ctrl i d
services[].profile.down.action s d v=as_sent|strip_tag|add_tag|replace_tag|replace_vid|add_tag_uni_vid|replace_tag_uni_vid|replace_vid_uni_vid|code N m=realised: what the module does when it differs
services[].profile.down.realised s? d
services[].profile.down.tci i d
services[].profile.down.vid i? d
services[].profile.down.pcp i? d
services[].acl[].list s d
services[].acl[].gem i? d
services[].acl[].vid i d
services[].acl[].source s? d
services[].acl[].first s d
services[].acl[].last s d
services[].acl[].imputed_bw i d u=B/s
services[].acl_total i d
services[].ranges[].gem i d
services[].ranges[].first s d
services[].ranges[].last s d
services[].ranges_total i d
services[].subscriber o?
services[].subscriber.inst i d
services[].subscriber.max_groups i? d
services[].subscriber.max_bw i? d u=B/s m=null = no limit
services[].subscriber.enforce b d
services[].subscriber.lan i? d
services[].subscriber.packages[].vid x d
services[].subscriber.packages[].max_groups i? d
services[].subscriber.packages[].max_bw i? d
services[].subscriber.packages[].profile i d
services[].subscriber.packages_total i d
services[].monitor o?
services[].monitor.source s d
services[].monitor.inst i d
services[].monitor.cur_bw i d u=B/s
services[].monitor.joins i d
services[].monitor.bw_exceeded i d
services[].traffic.source s d
services[].traffic.gem_rx_packets i? d
services[].traffic.gem_rx_bytes i? d u=B
services[].traffic.rx_kbps i? d u=kbit/s
services[].traffic.rx_pps i? d u=packets/s
services[].traffic.lan i? d
services[].traffic.to_router_packets i? d
services[].traffic.to_router_pps i? d u=packets/s
services[].traffic.window_s i? d u=s
services[].traffic.read_s i? d u=s
services_total i d
watching.source s d
watching.channels[].port i d
watching.channels[].vid i? d
watching.channels[].group s p
watching.channels[].mode s d v=include|exclude m=an IGMPv2 join: exclude, no source
watching.channels[].sources[] s p
watching.channels[].sources_total i d
watching.channels[].clients[] s p
watching.channels[].clients_total i d
watching.channels[].imputed_bw i? d
watching.channels[].since_s i d u=s m=monotonic s of the join
watching.channels[].report_s i d u=s
watching.channels[].expires_s i? d u=s m=ages out then unless answered (null: no query pending)
watching.channels[].static b d
watching.total i d
igmp.source s d
igmp.reports i d
igmp.leaves i d
igmp.queries i d
igmp.rate_dropped i d
igmp.refused i d
igmp.malformed i d
igmp.failed i d
updated_s i? d u=s m=monotonic s of the last write

[doc.slot_verify] fields of /var/run/omci-ng/slot_verify.SLOT.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/slot_verify.SLOT.json | w omng slot_verify | cad on demand (read with file:, the name has a dot)
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key slot_verify
m a slot's image verified against its checksums
version i d
verdict s d
slot i? d
mtd i? d
dev s d
running b d
committed b? d
valid b? d
retired b d
offset i d
size i d
kernel o?
kernel.name s d
kernel.size i d
kernel.header_crc_ok b d
kernel.data_crc_ok b? d
rootfs.type s? d
rootfs.offset i? d
rootfs.bytes i? d
rootfs.superblock_crc_ok b? d
rootfs.walked b d
rootfs.dirs i d
rootfs.files i d
rootfs.links i d
rootfs.other i d
rootfs.file_bytes i d u=B
rootfs.unreadable i d
rootfs.unreadable_paths[] s d
rootfs.complete b d
rootfs.decoded_extents i d
rootfs.extents_too_big i d
overlay o?
overlay.offset i d
overlay.bytes i d
overlay.kind s? d
ecc.part s? d
ecc.supported b d
ecc.scanned b d
ecc.complete b d
ecc.regions[3].region s d
ecc.regions[3].units i d
ecc.regions[3].eccdi i d
ecc.regions[3].eeccd i d
ecc.regions[3].eecc i d
ecc.regions[3].unreadable i d
ecc.first_event i? d
compare o?
compare.done b d
compare.file_unusable b d
compare.bytes i d
compare.equal b? d
compare.first_difference i? d
proves[] s d
cannot_prove[] s d
errors[] s d
read_bytes i d u=B
cost_ms i d u=ms

[doc.omcid] fields of /var/run/omci-ng/omcid.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/omcid.json | w omcid | cad at each start and after every MIB template load (start, OLT MIB reset)
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key omcid
m omcid's configuration, MIB template and edits, identity presented, OLT identity, MIB state, re-registrations
version i d
config s d
mib.template s? d
mib.path s? d
mib.source s d
mib.env s? d
mib.uci s? d
mib.uni_type s? d
mib.veip_layout s? d
mib.transforms[] s d
mib.slot i? d
mib.slot_ignored b d
mib.ip_hosts i? d
mib.ip_hosts_ignored b d
mib.loaded b? d
mib.mes i? d
mib.error s? d
mib.builds i d
mib.edits.moved[].class i d
mib.edits.moved[].from i d
mib.edits.moved[].to i d
mib.edits.values[].class i d
mib.edits.values[].instance i d
mib.edits.values[].attr i d
mib.edits.values[].hex s d
mib.edits.identity[].class i d
mib.edits.identity[].instance i d
mib.edits.identity[].attr i d
mib.edits.identity[].hex s p
mib.edits.added[].class i d
mib.edits.added[].instance i d
mib.edits.truncated b d
omcc_version.value i d m=the OMCI version omcid runs (gpon.onu.omcc_version, else 160); the OLT reads presented
omcc_version.source s d v=uci|default|argv
omcc_version.rejected s? d m=an omcc_version text omcid does not know: ignored as if empty
omcc_version.presented i p m=what ONU2-G tells the OLT: the owner's omcc_version; empty: the presented device's or the serial maker's stack's (Huawei, HWTC included: 133), else value
omcc_version.presented_by s? p v=device|stack m=null = value
iop_mask.value i d
iop_mask.source s d
iop_mask.env s? d
iop_mask.uci s? d
iop_mask.rejected s? d
lct.port i? d
lct.device s? d
lct.source s d
log.level i? d
log.level_source s d
log.level_rejected s? d
log.target s? d
log.target_source s d
identity.vendor_id s? p
identity.ont_version s? p
identity.equipment_id s? p
identity.cp_hw_ver_sync b d
identity.applied b d
identity.me6 s d
identity.old_format b d
identity.sources o?
identity.sources.vendor_id s d
identity.sources.equipment_id s d
identity.sources.ont_version s d
identity.sources.tm_option s d
identity.sources.sw_version[2] s d
identity.sources.logical[2] s d
identity.presented o?
identity.presented.vendor_id s? p
identity.presented.equipment_id s? p
identity.presented.ont_version s? p
identity.presented.tm_option i? d
identity.presented.sw_version[2] s? p
identity.presented.logical[2] s? s
persona.name s? d m=the stock ONT model presented (fgw6, g010g_r, zte_f601 by the identity; any device of devices[] by gpon.onu.persona; ma5671a_own = the module's own firmware, by the option or an overlay's use); null = no device: the default policy + the serial maker's stack
persona.label s? d
persona.oem s? d
persona.not_applied s? d
persona.accept s d v=default|strict|promiscuous m=default = a write it cannot carry out answered done and kept, a probe of an absent item answered as present (except outside known_classes or a refusals[] row); strict = omcid's own answers; promiscuous = success, nothing kept
persona.template b d m=true = the persona's MIB template and layout replace the module's (layout options ignored: persona.ignored[])
persona.dying_gasp b d m=a reboot of the module is announced to the OLT with a PLOAM Dying_Gasp first, as the presented device announces a clean stop; false = the module's own firmware (sends none). A re-registration never sends one
persona.rule s d v=identity|owner|overlay|default m=identity = the identity names a device; owner = gpon.onu.persona chose (a device, or generic: none); overlay = an overlay's use; default = no device (why names the stack)
persona.why s p
persona.chosen_by s d v=auto|owner|overlay m=auto = the identity chose (gpon.onu.persona empty or auto); owner = gpon.onu.persona named a device or generic; overlay = an overlay's use (an agent's trial, over the setting)
persona.option.value s? d m=gpon.onu.persona as read: auto (or null), generic (no device: the serial maker's stack only), or a name of devices[]
persona.option.rejected b d m=true = the option names no device of the library: the identity chooses instead (logged)
persona.matched o?
persona.matched.device s p
persona.matched.label s? p
persona.matched.vendor_id s? p
persona.matched.equipment_id_prefix s? p
persona.identity_match b? d m=false = the device in force is not the one the configured vendor id / equipment id name: the OLT may refuse the module; null = no device in force, or one that names no identity (ma5671a_own)
persona.devices[].name s d
persona.devices[].label s? d
persona.devices[].oem s? d
persona.devices[].select s d v=identity|use m=identity = chosen automatically when match[] names the identity; use = only by gpon.onu.persona or an overlay
persona.devices[].accept s d
persona.devices[].template b d
persona.devices[].match[].vendor_id s d
persona.devices[].match[].equipment_id_prefix s d
persona.serial.maker_code s? p
persona.serial.maker s? p
persona.serial.stack s? p
persona.serial.stack_answers s? p
persona.evidence s? d
persona.known_classes i? d m=the size of the stock ONT model's class set: a request on a class outside it gets omcid's own answer, never a fake; null = no class set stated
persona.refusals[].class i d
persona.refusals[].actions[] s d
persona.refusals[].result i? d
persona.refusals[].evidence s d
persona.layouts[] i d
persona.provisional[] s d
persona.stack.name s? p m=the maker's OMCI stack in force for a cloned serial (its facts refine the default answers: class set, refusals, layouts); null = none
persona.stack.maker s? p
persona.stack.known_classes i? p
persona.stack.refusals[].class i p
persona.stack.refusals[].actions[] s p
persona.stack.refusals[].result i? p
persona.stack.refusals[].evidence s p
persona.stack.layouts[] i p
persona.stack.provisional[] s p
persona.library.file s d
persona.library.loaded b d
persona.library.error s? d
persona.library.devices i d
persona.library.stacks i d
persona.library.overlay.file s d
persona.library.overlay.present b d
persona.library.overlay.applied b d m=the persona overlay (omng agent try persona:FILE) is in force; false with an error = refused, the shipped library alone answers
persona.library.overlay.error s? d
persona.library.overlay.sha256 s? d
persona.library.overlay.use_device s? d
persona.library.overlay.use_stack s? d
persona.library.overlay.text s? p
persona.ignored[] s d
persona.not_delivered[].class i d
persona.not_delivered[].name s? d
persona.accepted_unapplied i d m=requests the default policy answered done (a write: kept as sent, not driven as such — the Service Map may still carry out a kept VLAN operation at the router's port) or as present (a probe of an item nobody created) since it came into force; by design, not a fault: the OLT received success. A kept request that costs a service shows in doc:service_map (services[].stored, decision stored_only)
persona.accepted[].class i d
persona.accepted[].instance i d
persona.accepted[].action s d
persona.accepted[].result i d m=the answer omcid would have given without the default policy; the OLT received success, never this
persona.accepted[].count i d
persona.accepted[].last_s i d u=s
persona.refused_total i d
persona.refused[].class i d
persona.refused[].name s? d
persona.refused[].instance i d
persona.refused[].action s d
persona.refused[].result i d
persona.refused[].cause s d
persona.refused[].count i d
persona.refused[].last_s i d u=s
interface.reload i d
interface.ubus b d
start.kind s d
start.line_cycled b d
start.dying_gasp_result s? d v=off m=the Dying_Gasp of this start's line cycle: always off, a re-registration sends none (the OLT re-admits a quick return sooner without it); null = the line was not cycled
start.mono_ms i d u=ms m=when this omcid started: CLOCK_MONOTONIC ms of this boot, stored once (the agent's omcid_start event)
reregistrations.count i d
reregistrations.active b d
reregistrations.last o?
reregistrations.last.mono_s i d u=s
reregistrations.last.by s? d
reregistrations.last.reasons[] s d
reregistrations.last.ms i? d
reregistrations.last.result s? d
reregistrations.last.line s? d
reregistrations.last.credentials s? d
reregistrations.last.dying_gasp_result s? d v=off m=the Dying_Gasp before the line went off: always off, a re-registration sends none (the OLT re-admits a quick return sooner without it); null = the line was not enabled (or the re-registration is running)
last_reload o?
last_reload.mono_s i d u=s
last_reload.by s? d
last_reload.live[] s d
last_reload.refused[].key s? d
last_reload.refused[].why s? d
last_reload.reregistered b d
mib_fallback o?
mib_fallback.when s d
mib_fallback.running s d
mib_fallback.mono_s i d u=s
mib_fallback.rc i d
mib_fallback.line i? d
mib_fallback.error s? d
mib_fallback.template s? d
mib_fallback.omcc i d
session.ploam_state i? d
session.ploam_prev i? d
session.since_mono_ms i? d u=ms
mib_state.gen i d
mib_state.data_sync i d
mib_state.me_count i d
mib_state.resets.olt i d m=MIB resets by the OLT since omcid started
mib_state.resets.cli i d
mib_state.resets.api i d
mib_state.resets.simulate i d
mib_state.resets.policy i d
mib_state.resets.reregister i d
mib_state.last_reset.mono_ms i d u=ms
mib_state.last_reset.by s d
mib_state.upload.active b d
mib_state.upload.last_mono_ms i d u=ms
olt.known b d
olt.vendor_id s? p m=the OLT's maker code as hex (4 ASCII letters, e.g. HWTC Huawei, ALCL Nokia, ZTEG ZTE)
olt.equipment_id s? p
olt.version s? p
olt.set_mono_ms i? d u=ms
omci.down i d
omci.requests i d
omci.answers i d
omci.send_failed i d
omci.sw_download.start i d
omci.sw_download.end i d
detect.down_seen b d
detect.cycles i d
detect.cycle s d
detect.signatures i d
detect.provisioned i d
detect.refused i d
detect.refused_fresh i d
detect.stalls i d
detect.stalls_routine i d
detect.o5_silences i d

[doc.omci_stats] fields of /var/run/omci-ng/omci_stats.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/omci_stats.json | w omcid | cad at most every 5 s while a counter moved
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key omci_stats
m OMCI message counters, newest refusals, the set-up's refusal tally
page.present b d
page.created_s i d u=s
page.attaches i d
down.messages i d
down.last_s i d u=s
down.ar i d
down.ak i d
down.neither i d
down.extended i d
down.errors i d
down.actions[32] i d
down.results[16] i d
up.messages i d
up.last_s i d u=s
up.ar i d
up.ak i d
up.neither i d
up.extended i d
up.errors i d
up.actions[32] i d
up.results[16] i d
short i d
other_dev i d
send_fail i d
post_fail i d
mib.resets i d
mib.last_reset_s i d u=s
mib.uploads i d
mib.last_upload_s i d u=s
me.2.create i d
me.2.delete i d
me.2.set i d
me.2.err i d
me.7.create i d
me.7.delete i d
me.7.set i d
me.7.err i d
me.47.create i d
me.47.delete i d
me.47.set i d
me.47.err i d
me.84.create i d
me.84.delete i d
me.84.set i d
me.84.err i d
me.130.create i d
me.130.delete i d
me.130.set i d
me.130.err i d
me.131.create i d
me.131.delete i d
me.131.set i d
me.131.err i d
me.171.create i d
me.171.delete i d
me.171.set i d
me.171.err i d
me.256.create i d
me.256.delete i d
me.256.set i d
me.256.err i d
me.257.create i d
me.257.delete i d
me.257.set i d
me.257.err i d
me.262.create i d
me.262.delete i d
me.262.set i d
me.262.err i d
me.266.create i d
me.266.delete i d
me.266.set i d
me.266.err i d
me.268.create i d
me.268.delete i d
me.268.set i d
me.268.err i d
me.other.create i d
me.other.delete i d
me.other.set i d
me.other.err i d
last_errors[].direction s d
last_errors[].class i d
last_errors[].instance i d
last_errors[].action i d
last_errors[].result i d
last_errors[].clock_s i d u=s
refused o?
refused.partial b d
refused.lost i d
refused.dropped i d
refused.cycle_s i d u=s
refused.items[].class i d
refused.items[].instance i d
refused.items[].action i d
refused.items[].result i d
refused.items[].n i d
refused.items[].first_s i d u=s
refused.items[].last_s i d u=s

[doc.olt_requests] fields of /var/run/omci-ng/olt_requests.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/olt_requests.json | w omcid | cad at start, at every ME 158 Set and software-download step
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key olt_requests
m what the OLT asked for beyond the MIB: software download (blocked by the firmware guard), LOID check, remote control
counts.requests i d
counts.remote_debug_sets i d
counts.remote_debug_commands i d
counts.sw_download_starts i d
counts.sw_download_ends i d
counts.sw_activates i d
counts.sw_commits i d
counts.sw_kept i d
counts.sw_failed i d
remote_debug.executed b d
remote_debug.last o?
remote_debug.last.seq i d
remote_debug.last.kind s d
remote_debug.last.class i d
remote_debug.last.instance i d
remote_debug.last.action i d
remote_debug.last.what s d
remote_debug.last.result i d
remote_debug.last.format i? d
remote_debug.last.command s? p
remote_debug.last.note s? p
remote_debug.last.up_s i d u=s
remote_debug.last.wall_s i? d u=s
recent[].seq i d
recent[].kind s d
recent[].class i d
recent[].instance i d
recent[].action i d
recent[].what s d
recent[].result i d
recent[].format i? d
recent[].command s? p
recent[].note s? p
recent[].up_s i d u=s
recent[].wall_s i? d u=s
sw_download.mode s d
sw_download.started b d
sw_download.state s d
sw_download.instance i? d
sw_download.window i? d
sw_download.extended b? d
sw_download.source s? d
sw_download.declared_size i? d
sw_download.received i d
sw_download.windows i d
sw_download.bad_windows i d
sw_download.outcome s d
sw_download.crc_olt s? d
sw_download.crc_ours s? d
sw_download.crc_ok b? d
sw_download.kept b d
sw_download.not_kept s? d
sw_download.path s? d
sw_download.capture s d
sw_download.capture_reason s? d
sw_download.capture_mem_kb i? d u=KiB
sw_download.sha256 s? p
sw_download.uimage o?
sw_download.uimage.magic_ok b d
sw_download.uimage.arch i d
sw_download.uimage.os i d
sw_download.uimage.type i d
sw_download.uimage.comp i d
sw_download.uimage.time i d
sw_download.uimage.data_size i d
sw_download.uimage.load i d
sw_download.uimage.entry i d
sw_download.uimage.header_crc i d
sw_download.uimage.data_crc i d
sw_download.uimage.name s p
sw_download.image_format s? d
sw_download.version_source s? d
sw_download.version_why s? d
sw_download.cramfs o?
sw_download.cramfs.offset i d
sw_download.cramfs.endian s d
sw_download.cramfs.fs_size i d
sw_download.cramfs.files i d
sw_download.version s? p
sw_download.tail24 s? p
sw_download.start_up_s i? d u=s
sw_download.end_up_s i? d u=s
sw_download.start_wall_s i? d u=s
sw_download.end_wall_s i? d u=s
pretend.active b d
pretend.running i? d
pretend.committed i? d
pretend.images[].instance i d
pretend.images[].version s p
pretend.images[].sha256 s p
pretend.images[].size i d
pretend.since_wall_s i? d u=s
remote_control.watching b d
remote_control.dropped i d
remote_control.items[].class i d
remote_control.items[].instance i d
remote_control.items[].action i d
remote_control.items[].n i d
remote_control.items[].first_s i d u=s
remote_control.items[].last_s i d u=s
remote_control.items[].olt s? p
logical_id_check.status i? d
logical_id_check.meaning s? d
logical_id_check.n i d
logical_id_check.first_s i? d u=s
logical_id_check.last_s i? d u=s

[doc.unit_env] fields of omng unit_env plan --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng unit_env plan --json | w omng unit_env | cad on demand; /etc/omci-ng/restore_report.json after a restore
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key unit_env
m the U-Boot env restore plan
version i d
verb s d
archive.snapshot s d
archive.snapshot_why s? d
archive.image s? d
unit.same b d
unit.basis s d
unit.calibration s d
unit.chip s d
unit.factory_serial s d
unit.chip_read b d
unit.conflict b d
identity.restored b d
identity.refused s? d
files.kept_own[] s d
files.edited[] s d
files.installed i d
files.skipped i d
files.failed i d
env[].name s d
env[].class s d
env[].action s d
env[].reason s d
conflicts[] s d
uboot_refused s? d
env_write.changes i d
env_write.attempted b d
env_write.written b d
env_write.error i? d
env_write.why s? d
ui_menu s d
eeprom s d
result s d

[doc.unit_env_vars] fields of omng unit_env plan --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng unit_env plan --json | w omng unit_env | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key unit_env_vars
m per-variable rows of a unit_env plan
version i d
vars[].name s d
vars[].class s d
vars[].in_snapshot b d
vars[].same_module s d
vars[].other_module s d

[doc.unit_env_reset] fields of /var/run/omci-ng/unit_env_reset.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/unit_env_reset.json | w omng unit_env reset | cad while a reset is planned or runs
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key unit_env_reset
m a U-Boot env reset (one-way door uboot)
version i d
verb s d
boot s d
slot.running i? d
slot.committed i? d
marker.present b d
marker.slot i? d
marker.stage i? d
marker.this_slot b d
serial s d
eeprom s d
lct.address s d
lct.netmask s d
other_slot.asked b d
other_slot.present b d
other_slot.slot i? d
other_slot.erased b d
other_slot.blocks i d
overlay.present b d
overlay.erased b d
overlay.blocks i d
env[].name s d
env[].class s d
env[].action s d
env[].reason s d
env_write.changes i d
env_write.attempted b d
env_write.written b d
env_write.error i? d
env_write.why s? d
refused s? d
result s d

[doc.unit_env_envtest] fields of /var/run/omci-ng/unit_env_envtest.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/unit_env_envtest.json | w omng unit_env envtest | cad while a test runs
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key unit_env_envtest
m a U-Boot env write test
version i d
verb s d
mode s d
patterns[] s d
gate.state s d
gate.ok b d
gate.refused s? d
device.blocks i d
device.block_size i d
device.booted i? d
device.copies[].copy i d
device.copies[].block i d
device.copies[].valid b d
device.copies[].flag i d
rebuild.vars i d
rebuild.used i d
rebuild.residue i d
rebuild.refused s? d
blocks[].block i d
blocks[].role s d
blocks[].holds_data b d
blocks[].result s d
blocks[].patterns i d
blocks[].erase_ms i d u=ms
blocks[].program_ms i d u=ms
blocks[].slow b d
blocks[].why s? d
env_write.writes i d
env_write.error i? d
env_write.why s? d
refused s? d
result s d

[doc.unit_env_calgate] fields of omng unit_env calgate --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng unit_env calgate --json | w omng unit_env | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key unit_env_calgate
m the calibration gate
version i d
verb s d
state s d
valid b d
refused s? d
result s d

[doc.stick_id] fields of omng stick_id --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omng stick_id --json | w omng stick_id | cad on demand
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key stick_id
m which stick: board, flash, firmware images, boot loader
version i d
board.verdict s d
board.id s? d
board.name s? d
board.models[] s d
board.fits[] s d
board.uboot.read b d
board.uboot.dev s? d
board.uboot.bytes i? d
board.uboot.sha256 s? d
board.uboot.release s? d
board.uboot.match s? d
board.flash_map.source s d
board.flash_map.mtdparts s? d
board.flash_map.sizes_k[] i? d
board.flash_map.match s? d
board.built_for s? d
board.built_for_differs b d
eeprom.verdict s d
eeprom.basis s d
eeprom.record s d
eeprom.probe s? d
eeprom.record_a0 i? d
eeprom.status_a0 i? d
safety s d
maker.verdict s d
maker.vendor s? d
maker.name s? d
maker.aka s? d
maker.marks[].id s d
maker.marks[].vendor s d
maker.marks[].name s? d
maker.marks[].text s d
maker.gserial_vendor s? d
maker.gserial_unexpected b d
maker.swlog_entries i d
maker.swlog_version s? d
user_set.nserial_vendor s? p
user_set.nserial_vendor_name s? p
user_set.mac_oui s? d
user_set.mac_oui_name s? d
user_set.eeprom_vendor s? p
user_set.eeprom_part_number s? p
user_set.image_name s? p
user_set.image0_version s? p
user_set.image1_version s? p
user_set.preboot s? d
env.readable b d
env.source s? d
env.entries i d
errors[] s d
cost_ms i d u=ms

[doc.boot] fields of /var/run/omci-ng/boot.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/boot.json | w config_onu boot | cad after every step of a start-up stage
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key boot
m the start-up's steps and results
complete b d
incomplete s? d
steps[].stage s d v=early|chain|lan|ocal|stop
steps[].id s d
steps[].name s d
steps[].replaces s d
steps[].start_ms i d u=ms m=monotonic ms at the step's start
steps[].ms i d
steps[].result s d
steps[].rc i d
refused[].stage s d
refused[].key s d m=a driver option of the start-up the option registry refused; refused[].used is the value the start-up gave the driver instead
refused[].value s d
refused[].used s d
refused[].why s d

[doc.assist] fields of omci_assist --json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src omci_assist --json | w omci_assist | cad computed on demand
env none: a bare document (these fields are the whole document; no updated_s / pid, so get doc: answers age_s null and writer_running null)
m the Connection assistant's diagnosis (codes: help assist)
version i d
time_s i? d u=s
error s d
stages[].id s d
stages[].state s d
stages[].code s d
stages[].text s p
stages[].facts ->assist_facts (help doc.defs)
olt o?
olt.known b d
olt.vendor_id s? p
olt.vendor_name s? p
olt.equipment_id s? p
olt.version s? p
olt.raw o?
olt.raw.vendor_id s? p
olt.raw.equipment_id s? p
olt.raw.version s? p
olt.alu o?
olt.alu.platform s? p
olt.alu.release s? p
olt.alu.bytes s? p
findings[].id s d
findings[].code s d
findings[].severity s d
findings[].stage s d
findings[].text s p
findings[].detail s p
findings[].applied b d
findings[].applied_mode s? d
findings[].quiet b? d
findings[].applied_choice s? d
findings[].applied_changed b? d
findings[].observe_hits i? d
findings[].auto o?
findings[].auto.mode s d
findings[].auto.why s? d
findings[].auto.option s d
findings[].auto.verdict s? d
findings[].would_help o?
findings[].would_help.verdict s d
findings[].would_help.reason s? d
findings[].would_help.matched i? d
findings[].facts ->assist_facts (help doc.defs)
findings[].evidence[].code s d
findings[].evidence[].text s p
findings[].evidence[].facts ->assist_facts (help doc.defs)
findings[].fix ->assist_fix (help doc.defs)
findings[].fixes[] ->assist_fix (help doc.defs)
remedies.table.rows i d
remedies.table.active i d
remedies.table.error s? d
remedies.signals.reset_loop b d
remedies.signals.deactivations i d
remedies.signals.refused_writes i d
remedies.matched[].id s d
remedies.matched[].state s d
remedies.matched[].why s? d
applied_fixes[].id s d
applied_fixes[].code s? d
applied_fixes[].kind s d
applied_fixes[].tier i? d
applied_fixes[].time_s i? d u=s
applied_fixes[].mode s? d
applied_fixes[].rules_file s? d
applied_fixes[].observe_hits i? d
applied_fixes[].choice s? d
applied_fixes[].changed b? d
applied_fixes[].by s? d
attempts[].time_s i d u=s m=wall clock (epoch s)
attempts[].age_s i d u=s
attempts[].by s d v=assistant|agent
attempts[].id s d
attempts[].what s d v=apply|undo
attempts[].outcome s d v=accepted|refused|pending|unknown
guard o?
guard.enabled b d
guard.blocked[].what s d
guard.blocked[].time_s i? d u=s
recording o?
recording.available b d
recording.held i? d
recording.records i? d
recording.reason s? d
inputs o?
inputs.missing[] s d
inputs.not_running[] s d
refusals[].direction s? d
refusals[].class i d
refusals[].instance i? d
refusals[].action i? d
refusals[].result i d
refusals[].clock_s i? d u=s
refusals[].source s d
refusals[].meaning s d
refusals[].harmless b d
refusals[].maker_too b d
refusals[].text s p
engine o?
engine.enabled b d
engine.auto_tier1 b d
engine.verify o?
engine.verify.id s d
engine.verify.code s? d
engine.verify.tier i? d
engine.verify.action s? d
engine.verify.due_in_s i? d u=s
engine.history[].time_s i? d u=s
engine.history[].id s? d
engine.history[].code s? d
engine.history[].tier i? d
engine.history[].choice s? d
engine.history[].action s? d
engine.history[].verdict s? d
engine.history[].why s? d
engine.last_tick o?
engine.last_tick.up_s i? d u=s
engine.last_tick.trigger s? d
engine.last_tick.action s? d
profile o?
profile.name s p
profile.title s? p
profile.isp[] s p
profile.country s? p
profile.time_s i? p u=s
profile.tier i? p
profile.effect s? p
profile.by s? p
profile.options[] s p
profile.credentials_set[] s p
profile.rules[].list s p
profile.rules[].name s p
profile.watching[] s p
profile.for_real b p
profile.services[].vid i p
profile.services[].roles[] s p
profile.services[].router s? p
profile.services[].prio i? p
profile.services[].multicast b p
profile.services[].note s? p
profile.credentials l?
profile.credentials[] s p
profile.verdict s? p
profile.fp s? p
memory o?
memory.olts i d
memory.known b d
memory.last_is_this b d
memory.profile s? p
memory.items[] s d
memory.parked[] s d
memory.pending o?
memory.pending.profile s? p
memory.pending.items[] s d

[doc.agent] fields of /var/run/omci-ng/agent.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/agent.json | w omng agent (write verbs) | cad after every journal change and at a boot with a journal
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key agent
m the agent API's experiment log
enabled b d
open o?
open.id s d
open.state s d v=applying|trial|reverting|kept
open.by s? d
open.note s? p
open.started_s i? d u=s m=wall clock (epoch s)
open.revert_in_s i? d u=s
open.verdict s d v=pending|settling|held|better|same|worse|no-signal
open.changes[].target s d
open.changes[].kind s d
open.changes[].effect s? d
open.changes[].credential b d
open.changes[].old s? p
open.changes[].new s? p
open.changes[].text s? d
open.changes[].door s? d
open.changes[].outcome s? d
history[].id s? d
history[].kind s? d v=experiment|action|run
history[].by s? d
history[].by_close s? d v=person|timer|boot|switch
history[].note s? p
history[].started_s i? d u=s m=wall clock (epoch s)
history[].closed_s i? d u=s m=wall clock (epoch s)
history[].outcome s? d v=kept|reverted|partly|revert-failed|apply-failed|done
history[].verdict s? d v=held|better|same|worse|no-signal|undecided|too-short|no-effect
history[].why s? d
history[].revertible b d
history[].action s? d
history[].rc i? d
history[].argv s? p
history[].changes[].target s d
history[].changes[].kind s d
history[].changes[].effect s? d
history[].changes[].credential b d
history[].changes[].old s? p
history[].changes[].new s? p
history[].changes[].text s? d
history[].changes[].door s? d
history[].changes[].outcome s? d
kept i d

[doc.drops] fields of /var/run/omci-ng/drops.json
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
src /var/run/omci-ng/drops.json | w omci_ngd | cad when a drop record changes, at most every 5 s (not while memory is low); a record closes 120 s after its last trigger
env schema tool version pid uptime_s updated_s (envelope; updated_s = monotonic s when written, so get doc: answers age_s; pid alive = writer_running); fields below sit under the key drops
m one frozen record per exit from O5 / host-link drop, 60 s before to 120 s after: PLOAM both ways, alarms, link, OMCI headers, 5-s and minute samples; the newest 4, kept apart from every ring
kept i d
recorded i d
replaced i d
before_ms i d u=ms
after_ms i d u=ms
max_ms i d u=ms
now_ms i d u=ms
wall_now s? d
wall_off_ms i d u=ms
restarts i d
samples_5s_taken i d
memory_low b d
records[].id i d
records[].state s d v=open|closed
records[].trigger s d v=o5_exit|host_link_down m=what opened the record: the PLOAM state left O5, or the host link (UNI) went down
records[].mono_ms i d u=ms
records[].wall s? d m=UTC time of mono_ms by the clock as the document was written
records[].from i d m=o5_exit: the state left (5); host_link_down: the link word before (non-zero = up)
records[].to i d m=o5_exit: the state entered (0-7: 2 = the OLT deactivated, 6 = signal lost); host_link_down: 0
records[].port i? d
records[].exits i d m=O5 exits inside the window (a second exit extends it: 120 s after the last, 600 s after the first at most)
records[].link_drops i d
records[].last_trigger_ms i d u=ms
records[].start_ms i d u=ms
records[].end_ms i d u=ms
records[].closed_ms i? d u=ms
records[].restarted b d m=omci_ngd restarted while the record was open: entries of that gap are missing
records[].wall_off_ms i d u=ms
records[].clock_moved_ms i d u=ms m=the clock moved since the record's last update (NTP set or stepped it)
records[].timeline[].mono_ms i d u=ms
records[].timeline[].wall s? d
records[].timeline[].state i d
records[].timeline[].previous i d
records[].ploam[].mono_ms i d u=ms
records[].ploam[].wall s? d
records[].ploam[].last_ms i d u=ms
records[].ploam[].count i d
records[].ploam[].dir s d v=ds|us
records[].ploam[].id i d
records[].ploam[].name s d
records[].ploam[].onu_id i? d
records[].ploam[].secret b d
records[].ploam[].info s d m=the decode; an Assign_ONU-ID / Serial_Number_Mask / Disable_Serial_Number adds target=self|other|unknown: whether the serial was this module's
records[].ploam[].maker s? d m=the 4-letter maker code of the serial the message carried (never the serial)
records[].alarms[].mono_ms i d u=ms
records[].alarms[].wall s? d
records[].alarms[].source s d
records[].alarms[].kind s d
records[].alarms[].code i d
records[].alarms[].name s d
records[].alarms[].set b d
records[].link[].mono_ms i d u=ms
records[].link[].wall s? d
records[].link[].kind s d
records[].link[].port i? d
records[].link[].index i? d
records[].link[].old i? d
records[].link[].new i? d
records[].link[].speed i? d
records[].link[].duplex i? d
records[].optic_states[].mono_ms i d u=ms
records[].optic_states[].wall s? d
records[].optic_states[].state i d
records[].optic_states[].name s d
records[].omci[].mono_ms i d u=ms
records[].omci[].wall s? d
records[].omci[].last_ms i d u=ms
records[].omci[].count i d m=messages in this entry: a stream of MIB upload next / Get all alarms next / Get next / Download section is one entry
records[].omci[].seq i d
records[].omci[].dir s d v=ds|us
records[].omci[].tid i d
records[].omci[].action i d
records[].omci[].action_name s? d
records[].omci[].ar b d
records[].omci[].ak b d
records[].omci[].cls i d
records[].omci[].inst i d
records[].omci[].result i? d
records[].omci[].result_name s? d
records[].omci[].mask i? d
records[].omci[].origin s? d
records[].omci[].flags i d
records[].omci[].len i d
records[].samples_5s ->drop_samples (help doc.defs)
records[].samples_min ->drop_samples (help doc.defs)
records[].lost.timeline i d
records[].lost.ploam i d
records[].lost.alarms i d
records[].lost.link i d
records[].lost.optic_states i d
records[].lost.omci i d
records[].lost.omci_unreadable i d
records[].lost.samples_5s i d
records[].lost.samples_min i d

[doc.defs] shared objects the doc.* topics point at (->NAME)
L: path type class [u=unit] [v=values] [m=meaning]; path a.b nested, [] list item, [N] list of N, {} map value, ["k.x"] a key holding a dot; type i int, n number, s string, b bool, x int|str, ?=nullable, o?/l?=object/list may be null, ->NAME see doc.defs; class d diagnostic, p personal (leaves only with consent), s secret (never leaves); unit by name suffix (help docs)
assist_facts.delivered i? d
assist_facts.not_delivered i? d
assist_facts.unclear i? d
assist_facts.router_point o?
assist_facts.router_point.class i d
assist_facts.router_point.inst i d
assist_facts.router_point.source s? d
assist_facts.router_point.held b d
assist_facts.router_point.why s d
assist_facts.router_point.plan[].port i d
assist_facts.router_point.plan[].bridge i d
assist_facts.router_point.plan[].class i d
assist_facts.router_point.plan[].inst i d
assist_facts.router_point.plan[].present b d
assist_facts.router_point.plan[].services i d
assist_facts.gems[] i d
assist_facts.id s? d
assist_facts.role s? d
assist_facts.forwarded i? d
assist_facts.arrived i? d
assist_facts.channels i? d
assist_facts.accepted i? d
assist_facts.stored i? d
assist_facts.stored_writes i? d
assist_facts.unlisted i? d
assist_facts.lost[] s d
assist_facts.requests[].class i d
assist_facts.requests[].instance i d
assist_facts.requests[].action s? d
assist_facts.requests[].count i d
assist_facts.names[].class i d
assist_facts.names[].name s? d
assist_facts.name s? d
assist_facts.label s? d
assist_facts.accept s? d
assist_facts.action x? d
assist_facts.actions[] s d
assist_facts.age_s i? d u=s
assist_facts.ago_s i? d u=s
assist_facts.alu_profile b? d
assist_facts.alu_release.platform s d
assist_facts.alu_release.release s d
assist_facts.alu_release.tables s d
assist_facts.answer s? d
assist_facts.answers i? d
assist_facts.attributes[] i d
assist_facts.basis s? d
assist_facts.before_resets i? d
assist_facts.bits i? d
assist_facts.case s? d
assist_facts.check[].class i d
assist_facts.check[].instance i? d
assist_facts.check[].action s d
assist_facts.check[].mask i? d
assist_facts.check[].attributes[] i d
assist_facts.check[].answer s d
assist_facts.check[].result i? d
assist_facts.check[].sends i? d
assist_facts.check[].owner s? d
assist_facts.chosen l?
assist_facts.chosen[].gem_ports[] i d
assist_facts.chosen[].mapper i d
assist_facts.chosen[].path i d
assist_facts.chosen[].vid i d
assist_facts.class i? d
assist_facts.classes[].class i d
assist_facts.classes[].kind s d
assist_facts.classes[].reads i d
assist_facts.classes[].stick_item b d
assist_facts.classes[].writes i d
assist_facts.collides b? d
assist_facts.collisions[].in_effect[].gem_ports[] i d
assist_facts.collisions[].in_effect[].mapper i d
assist_facts.collisions[].in_effect[].path i d
assist_facts.collisions[].in_effect[].vid i d
assist_facts.collisions[].mappers[] i d
assist_facts.collisions[].me171 i d
assist_facts.collisions[].paths[].gem_ports[] i d
assist_facts.collisions[].paths[].mapper i d
assist_facts.collisions[].paths[].path i d
assist_facts.collisions[].paths[].vid x? d
assist_facts.collisions[].prio s d
assist_facts.collisions[].split s d
assist_facts.collisions[].tag_added b d
assist_facts.collisions[].vids[] i d
assist_facts.collisions[].vlan i d
assist_facts.conflicts i? d
assist_facts.count i? d
assist_facts.current i? d
assist_facts.cycles i? d
assist_facts.cycling_s i? d u=s
assist_facts.delay_s i? d u=s
assist_facts.down_kbps i? d u=kbit/s
assist_facts.down_kbps_as_kbit i? d
assist_facts.down_pps i? d u=packets/s
assist_facts.dropped i? d
assist_facts.error_classes[] i d
assist_facts.errors i? d
assist_facts.failed i? d
assist_facts.failed_requests i? d
assist_facts.fallback s? d
assist_facts.field s? d
assist_facts.fields[].field s d
assist_facts.fields[].option s d
assist_facts.fields[].sent s p
assist_facts.fields[].seq i d
assist_facts.fields[].setting s p
assist_facts.first_s i? d u=s
assist_facts.first_time_s i? d u=s
assist_facts.fix_applied_as s? d
assist_facts.g988_name s? d
assist_facts.gem_index i? d
assist_facts.gem_indices l?
assist_facts.gem_indices[] i d
assist_facts.gem_port i? d
assist_facts.gem_ports[] i d
assist_facts.granted b? d
assist_facts.group s? d
assist_facts.groups[].classes i d
assist_facts.groups[].gem_ports[] i d
assist_facts.groups[].id s d
assist_facts.groups[].kind s d
assist_facts.groups[].role s d
assist_facts.guard i? d
assist_facts.harmless b? d
assist_facts.harmless_refused[] i d
assist_facts.has s? d
assist_facts.high_dbm i? d u=dBm
assist_facts.how s? d
assist_facts.id_assigned b? d
assist_facts.identity_reads l?
assist_facts.identity_reads[] i d
assist_facts.identity_refused[] i d
assist_facts.in_effect s? d
assist_facts.includes_page b? d
assist_facts.incomplete b? d
assist_facts.instance i? d
assist_facts.iop_mask i? d
assist_facts.iop_source s? d
assist_facts.iopmask s? d
assist_facts.isp s? p
assist_facts.items[].class i d
assist_facts.items[].name s? d
assist_facts.items[].instance i d
assist_facts.items[].action s? d
assist_facts.items[].cause s? d
assist_facts.items[].count i d
assist_facts.asked i? d
assist_facts.kind s? d
assist_facts.last_s i? d u=s
assist_facts.last_time_s i? d u=s
assist_facts.limits[].dir s d
assist_facts.limits[].kbps i d
assist_facts.limits[].kbps_as_kbit i d
assist_facts.limits[].service s d
assist_facts.limits[].td i d
assist_facts.limits[].via i d
assist_facts.listed_in_mock_mibs b? d
assist_facts.loops i? d
assist_facts.los b? d
assist_facts.los_source s? d
assist_facts.low_dbm i? d u=dBm
assist_facts.maker_answers_done b? d
assist_facts.maker_refuses b? d
assist_facts.mask i? d
assist_facts.max_instance i? d
assist_facts.meet.ethertype x? d
assist_facts.meet.inner_prio i d
assist_facts.meet.inner_tpid_de x? d
assist_facts.meet.inner_vid i d
assist_facts.meet.tags i d
assist_facts.messages_down i? d
assist_facts.mgmt_vlan i? d
assist_facts.mib_resets i? d
assist_facts.mib_uploads i? d
assist_facts.missing[] s d
assist_facts.mode s? d
assist_facts.mode_mismatch b? d
assist_facts.multicast i? d
assist_facts.multicast_services i? d
assist_facts.no_counters b? d
assist_facts.not_running[] s d
assist_facts.o5_leaves_10min i? d
assist_facts.observed.down_kbps i d u=kbit/s
assist_facts.observed.gem_ports[] i d
assist_facts.observed.group s d
assist_facts.observed.samples i d
assist_facts.observed.up_kbps i d u=kbit/s
assist_facts.observed.window_s i d u=s
assist_facts.offer i? d
assist_facts.olt s? p
assist_facts.olt_fw_guard s? d
assist_facts.olt_known b? d
assist_facts.olt_vendor s? p
assist_facts.on b? d
assist_facts.on_our_port i? d
assist_facts.onu_id i? d
assist_facts.outcome s? d
assist_facts.outranked s? d
assist_facts.over b? d
assist_facts.overridden b? d
assist_facts.owner s? d
assist_facts.revert_after_s i? d u=s
assist_facts.signature s? d
assist_facts.remedy_evidence[] s d
assist_facts.pairing[].gem_ports[] i d
assist_facts.pairing[].mapper i d
assist_facts.pairing[].path i d
assist_facts.pairing[].vid i d
assist_facts.pairs[].me171 i d
assist_facts.pairs[].meet.ethertype x? d
assist_facts.pairs[].meet.inner_prio i d
assist_facts.pairs[].meet.inner_tpid_de x? d
assist_facts.pairs[].meet.inner_vid i d
assist_facts.pairs[].meet.tags i d
assist_facts.pairs[].rules[] i d
assist_facts.pairs[].service s d
assist_facts.paths i? d
assist_facts.ploam_timeout_1_ms i? d u=ms
assist_facts.pointer i? d
assist_facts.presets b? d
assist_facts.previous_alloc i? d
assist_facts.prio s? d
assist_facts.profile s? p
assist_facts.programs[] s d
assist_facts.quick i? d
assist_facts.raise_ms i? d u=ms
assist_facts.reached.gem_port i d
assist_facts.reached.source s d
assist_facts.reached.up_kbps i d u=kbit/s
assist_facts.reads i? d
assist_facts.reason s? d
assist_facts.recording b? d
assist_facts.refused i? d
assist_facts.refused_shown i? d
assist_facts.resets i? d
assist_facts.result i? d
assist_facts.rules[] i d
assist_facts.rx_dbm n? d u=dBm
assist_facts.rx_source s? d
assist_facts.samples i? d
assist_facts.secs i? d
assist_facts.sends i? d
assist_facts.sent s? p
assist_facts.seq i? d
assist_facts.serial_sent b? d
assist_facts.service.roles[] s d
assist_facts.service.router s d
assist_facts.services[].delivered s d
assist_facts.services[].ds[].olt_vid x? d
assist_facts.services[].ds[].router_vid x? d
assist_facts.services[].down_kbps i d u=kbit/s
assist_facts.services[].gems[] i d
assist_facts.services[].role s d
assist_facts.services[].us[].olt_vid x? d
assist_facts.services[].us[].pcp i? d
assist_facts.services[].us[].router_vid x? d
assist_facts.services[].why s d
assist_facts.services[].gem_index i d
assist_facts.services[].gem_indices[] i d
assist_facts.services[].gem_port i d
assist_facts.services[].gem_ports[] i d
assist_facts.services[].id s d
assist_facts.services[].idle b d
assist_facts.services[].multicast b d
assist_facts.services[].prio i? d
assist_facts.services[].provisioned b? d
assist_facts.services[].roles[] s d
assist_facts.services[].router s? d
assist_facts.services[].source s d
assist_facts.services[].text s d
assist_facts.services[].unfollowed[] i d
assist_facts.services[].up_kbps i d u=kbit/s
assist_facts.services[].vid i d
assist_facts.setting s? p
assist_facts.setting_used b? d
assist_facts.settings[] s d
assist_facts.silence_s i? d u=s
assist_facts.since_o5_s i? d u=s
assist_facts.since_s i? d u=s
assist_facts.slot i? d
assist_facts.source s? d
assist_facts.split s? d
assist_facts.splittable b? d
assist_facts.state x? d
assist_facts.status i? d
assist_facts.stick_item b? d
assist_facts.stop s? d
assist_facts.t1 i? d
assist_facts.t2 i? d
assist_facts.t3 i? d
assist_facts.tag_added b? d
assist_facts.tcont i? d
assist_facts.time_s i? d u=s
assist_facts.tvlan_set b? d
assist_facts.uni i? d
assist_facts.uni_class i? d
assist_facts.unicast i? d
assist_facts.untagged_services i? d
assist_facts.up_kbps i? d u=kbit/s
assist_facts.up_kbps_as_kbit i? d
assist_facts.up_pps i? d u=packets/s
assist_facts.upstream s? d
assist_facts.upstream_reason s? d
assist_facts.uvlan x? d
assist_facts.valid b? d
assist_facts.veip i? d
assist_facts.verdicts i? d
assist_facts.version_empty b? d
assist_facts.version_set b? d
assist_facts.vid i? d
assist_facts.vids[] i d
assist_facts.virtual s? d
assist_facts.virtuals[] s d
assist_facts.vlan i? d
assist_facts.wants s? d
assist_facts.watching b? d
assist_facts.what s? d
assist_facts.why s? d
assist_facts.window_s i? d u=s
assist_facts.write_errors i? d
assist_facts.writes i? d
assist_facts.written i? d
assist_facts.your_vlan_settings b? d
assist_fix o?
assist_fix.kind s d
assist_fix.tier i? d
assist_fix.effect s? d
assist_fix.risk s? d
assist_fix.label_code s? d
assist_fix.label s? d
assist_fix.tier_label s? d
assist_fix.observe_first b d
assist_fix.counts_attempts b d
assist_fix.run_recipe b d
assist_fix.choice s d
assist_fix.virtual s d
assist_fix.rule_name s d
assist_fix.rules_file s d
assist_fix.rules_text s p
assist_fix.remedy s d
assist_fix.revert_after_s i d u=s
assist_fix.keep_if_held b d
assist_fix.layout o?
assist_fix.layout.source s d
assist_fix.layout.firmware s? d
assist_fix.ask[] s d
assist_fix.optional[] s d
assist_fix.preset[] s d
assist_fix.items[] s d
assist_fix.uci[][] s? p
assist_fix.suggest.tvlan s d
assist_fix.pairing[].vid i? d
assist_fix.pairing[].mapper i d
assist_fix.pairing[].path i d
assist_fix.pairing[].gem_ports[] i d
assist_fix.profile s? p
assist_fix.fp s p
drop_samples.period_ms i d u=ms
drop_samples.mono_ms[] i d u=ms
drop_samples.wall_first s? d
drop_samples.m["pon.state"][] i? d
drop_samples.m["pon.los"][] i? d
drop_samples.m["optic.rx_nw"][] i? d u=nW
drop_samples.m["optic.tx_nw"][] i? d u=nW
drop_samples.m["optic.bias_ua"][] i? d
drop_samples.m["gtc.bip_ps"][] i? d u=per_s
drop_samples.m["gtc.hec_uncorr_ps"][] i? d u=per_s
drop_samples.m["gtc.fec_uncorr_ps"][] i? d u=per_s
drop_samples.m["gtc.drop_ps"][] i? d u=per_s
drop_samples.m["pon.us_grant_kbps"][] i? d u=kbit/s
drop_samples.m["uni.link"][] i? d
drop_samples.m["uni.speed_mbps"][] i? d
drop_samples.m["uni.rx_kbps"][] i? d u=kbit/s
drop_samples.m["uni.tx_kbps"][] i? d u=kbit/s
drop_samples.m["cpu.util_pm"][] i? d u=permille
drop_samples.m["mem.avail_kb"][] i? d u=KiB
sfp_thr_qp.unit s d
sfp_thr_qp.high_alarm.raw i d
sfp_thr_qp.high_alarm.value n d
sfp_thr_qp.high_alarm.dbm n? d
sfp_thr_qp.low_alarm.raw i d
sfp_thr_qp.low_alarm.value n d
sfp_thr_qp.low_alarm.dbm n? d
sfp_thr_qp.high_warning.raw i d
sfp_thr_qp.high_warning.value n d
sfp_thr_qp.high_warning.dbm n? d
sfp_thr_qp.low_warning.raw i d
sfp_thr_qp.low_warning.value n d
sfp_thr_qp.low_warning.dbm n? d

