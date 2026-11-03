#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""agent_test.py — the agent API (`omng agent`, TASKS #669; design port_scoping/a4_specs/W947_agent_api_design.md) under qemu, in
the IMAGE's root (tools/image_box.py): our omng bound over the image's /usr/sbin/omng, the image's ucode / busybox / uci, the
write verbs' agent.uc and the assistant's fixes.uc from THIS tree.

    agent_test.py --omng build/mips/omng --rootfs <image root> [--only GROUP,…] [--mutants] [-v]

Every case runs in a sandbox root /w inside the box (OMNG_AGENT_ROOT=/w): its /etc/config, /etc/omci-ng, /var/run/omci-ng, a
FAKE /proc (/w/proc/uptime the test's clock, /w/proc/<pid>/comm = "omcid" the test's omcid), the flash ID door, and fake
fw_printenv / fw_setenv / config_onu / init script that keep an env file and log every call. No ubusd runs: every write must
work with omcid, omci_ngd and ubus down — the timer's own independence is the point.

GROUPS
  read        help (text, topic, json, unknown topic rc 2; the guide's switch-off, ssh copy-off, status-while-off and HTTP
              password lines), status (off: rc 0, history listed; its text: HTTP off with the API), every other verb off ->
              rc 5, state on a fixture tree, get (uci with the key table's facts, key: — an option the registry lacks is
              effect none / unknown with its note, mgmt_vlan's declared side effect —, doc: with its monotonic age_s, file:,
              "(not set)" vs "" (set, empty), a clear-on-read file and a clear-on-read driver verb need --read-clears rc 3, a
              setter verb refused), history
  events      Micallan's r660 recording (2026-10-27, the MIB-reset loop): mib_reset + refused events, a refused burst coalesced;
              paging with --max / the cursor (no event twice, none skipped), a cursor of another boot -> boot_changed, a full
              ring newer than the cursor -> lost; --wait returns within 2 s of a new event and empty at its bound; trace
  readclears  the applet's read-effect lists (agent.c) == pon_watch.c's own refusals (PROC_NEVER, LATCH_ONLY, CLEAR_ON_READ,
              READ_EFFECT_RANGE): read from pon_watch.c, never a copy
  trial       try / dry-run / confirm / revert E<n> / extend / join / experiment-open / unchanged / changed-since / --force /
              a list change; the journal's states; agent.json validated against the schema (status_check.py) and stripped in
              both modes; an invented option = effect none, said, still applied, closed no-effect; mgmt_vlan's dry run shows
              network.mgmt; history while open (OPEN, its change) and after (old -> new, who closed it, verdict undecided)
  attempts    the attempt ledger shared with the assistant (assistant.state): its 2 attempts + an agent re-registration -> rc 3
              without --i-understand; with it applied and counted; a revert counts and is never refused
  doors       env changes: an ordinary variable = a trial (the checker's findings its note); every boot-selecting variable and
              value refused in try and its run behind the slot door; goi_config -> door goi_config, the old value stored; `run`
              door scan vectors by EFFECT (positive and negative); `do` has no slot action and takes no door
  crash       the writer stopped at each journal step (OMNG_AGENT_TEST_STOP) then `omng agent boot` -> the old values, byte for
              byte; revert-failed resolved by the boot
  timer       W945's omcc 128 crash loop: try omcc_version=128, omcid dies (no ubus, no network) -> the timer reverts within its
              bound and omcid is started again; deadline; --keep-if-held (held -> kept); heartbeat; a killed timer's successor
              resumes from the journal
  timerterm   procd's SIGTERM ends the timer with its pid file (one box command: the box has its own PID namespace)
  agentev     events: one `kind` per event (a ring's own is `type`); an agent event's t_ms the same on reads 2 s apart; the
              started event stays after the close, a cursor never re-delivers it, joined / closed / done each their own event;
              report: "the experiments are in it" only with pon_watch.json pack_agent 1 (0, absent, nothing recorded: said)
  boot        an unannounced reboot reverts; an announced one (--across-reboot + do reboot) is kept for ONE boot, the next reverts
  foreign     a journal (open and kept) of another module (its flash ID and its calibration) is moved aside, never applied, the
              env and config untouched; W1032 F7: no flash ID but the calibration (or the journal's own goi_config change) proves it
              this module's -> reverted; neither readable -> try warns, the boot moves it aside
  creds       no credential value (serial, PLOAM password, LOID pair, goi_config canaries) in history.jsonl or agent.json, with
              and without consent; the stripped report keeps none either
  rpcd        the rpcd object omci.agent run by the image's ucode: page (prompt with the address, ≤ 6 lines, the guide's path,
              history while off), `run` while off = code off, `run -- echo one two` gets exactly its argv (W1001 F1: --json
              was appended after the `--`), a caller word with shell syntax stays a word (no command runs), an argument list
              refused
  plan        config_onu boot's plan: step A first in `early`
  auth        W1007: the HTTP door's own login follows the switch (sandbox): off = none; on = a 32-hex token in a 0600 file, ONE
              rpcd login omci-agent (its SHA-512 crypt hash, checked with OpenSSL; ACL omci-agent-token), a stale empty-password
              login of the user removed, the user's old sessions ended (fake ubus); again = nothing changes; a lost token file = a
              new token; off = login, token and the user's sessions gone, root's kept
  login       W1007: the same against the IMAGE's real ubusd + rpcd (this tree's ACL + plugin bound over the image's): the token
              logs in; the session may call omci.agent's verbs and NOT page / luci.gpon / file exec / uci write; a wrong or empty
              password refused; switched off -> the session destroyed, the token refused
  idle        W1007: omci_agent.main.idle_off with no agent call switches the API off (an agent call restarts the count; status
              login.off_in_s counts down); the login removed, the service reloaded
  issue       W1007: `omng agent issue` — every part of the draft, no credential / identity value / note / run word / token in
              it, the report attached only from a no-consent logger, the issue page's new-issue URL, --kind feature, usage errors
  tokenleak   W1007: the token in no file of the sandbox, no verb's output, no stripped agent.json (positive control: the page's
              prompt carries it); pon_watch.c's `uci show` list names no rpcd / omci_agent
  reach       W1007 item 4 + W1037: status's "API reachable from" (text) / reach (json) off the LIVE firewall — rulesets of fw4's
              shape loaded into this host's nftables in a private network namespace and listed by nft (-j) itself: live, not
              loaded, a change not loaded (configuration_differs), a conditional accept (some sources), another table's input
              filter; the configuration's model only when no live ruleset is readable (said so)
  effects     W1032 F1-F3 (W1037): a door holds on every route to its EFFECT — bootdelay < 0 / malformed (the checker's
              finding codes, co_uboot.c's own), a checker that cannot judge, pp_reset, unit_env reset --go, the calibration import
              through gpon.goi.* (its derived goi_config change restored by the revert after config_onu's import), a pending
              import (any gpon commit, any run), config_onu update; omci_agent.* refused in try and run (the owner's switch)
  envfail     W1032 F4: a failed env read refuses run and try (nothing run, nothing written), get env: says unreadable, a revert
              over an unreadable env writes nothing (revert-failed; the kept record stays revertible)
  door        W1032 F5: the HTTP door — a write still running after its wait answers rc 8 running, goes on to its end (record,
              lock); a try signalled mid-write finishes (trial, timer, lock); the plugin's rc 143 = timeout
  join        W1032 F6 (probe 6): a failed --join leaves the trial with its timer running and started again
  privacy     W1032 F8: a person's revert --why / do --why only in the note: not in why, a log line, the reboot record, the
              stripped agent.json, the issue draft
  runlock     W1032 F9: run holds the lock (a try answers busy), keeps it fresh past the stale rule, releases it; two runs, two
              ids; the timer waits out four busy closes and reverts at the release
  bounds      W1032 F10-F12: a run's record over 32 KiB stays revertible; agent.json holds every journal entry within 60 KiB; a
              journal over 32 KiB is read by status, the timer and the boot step
  clock       W1032 F14: the heartbeat on the monotonic clock (a wall-clock jump reverts nothing; uptime with no call does)
  ref         W1004 — a fresh reader of the reference (`omng agent help`, generated by src/agent/ref/gen_ref.py) answers from the TEXT
              alone: every verb's exit codes (== the code's, agent_ref_check.py; + rc 5 off / rc 2 bad option shown by the program),
              5 random options' effect class (== gpon_keys.h == the running `get key:`), 5 random documents' field unit (== the
              schema + its units), every member status / state / events / history / get / help reply (== the verb's out line);
              AGENT_REF_SEED picks the sample (default 1004)
--mutants: each mutant of agent.uc / agent.c / ag_state.c / ag_events.c / ag_timer.c / ag_auth.c / ag_issue.c / ag_json.c /
ag_fwlive.c / cb_pure.c / rpcd/omci.agent / rpcd/omci-agent.json / GUIDE.md
must make a named check fail (C mutants: a copy of the tree built with the mutation; the others: a mutated copy in the sandbox).
rc 0 PASS · 1 a check failed · 2 BROKEN PROBE (no image root, no qemu box, the omng given is not built, a group ran no check, the
host cannot list a ruleset in a private network namespace — group reach: unshare -rn + nft)
"""
import argparse, json, os, re, shlex, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
NG = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
TOP = os.path.dirname(NG)
sys.path.insert(0, os.path.join(NG, "tools"))
from image_box import ImageBox, BoxBroken      # noqa: E402

AGENT = os.path.join(NG, "src/agent")
GUIDE = os.path.join(AGENT, "GUIDE.md")
SCHEMA = os.path.join(NG, "src/common/status_schema_v1.json")
STATUS_CHECK = os.path.join(NG, "src/common/status_check.py")
MICALLAN = os.path.join(TOP, "port_scoping/tester_logs/2026-10-27_r660_micallan/run-omci_trace.scrubbed.txt")
BOOT1 = "abcdef12-3456-7890-abcd-ef1234567890"
BOOT2 = "99887766-5544-3322-1100-ffeeddccbbaa"
UID = "0123456789abcdef"
CANARY = {"ploam": "CANPW12345", "serial": "CANA00C0FFEE", "loid": "CANARYLOID", "lpwd": "CANLPWD", "goi": "CANARYGOI"}


def big():
    try:
        cd = subprocess.run(["git", "-C", TOP, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True, timeout=10).stdout.strip()
        return os.path.dirname(cd) if cd else TOP
    except (OSError, subprocess.SubprocessError):
        return TOP


PON_WATCH_C = os.path.join(big(), "openwrt-build/openwrt/package/gpon/gpon-pon-watch/src/pon_watch.c")


class Checks:
    def __init__(self, verbose):
        self.n = self.bad = 0
        self.fails = []
        self.groups = {}
        self.group = None
        self.v = verbose

    def __call__(self, ok, name, detail=""):
        self.n += 1
        self.groups[self.group] = self.groups.get(self.group, 0) + 1
        if not ok:
            self.bad += 1
            self.fails.append("%s:%s" % (self.group, name))
            print("  FAIL %s: %s %s" % (self.group, name, detail[:600]))
        elif self.v:
            print("  ok   %s: %s" % (self.group, name))
        return ok


FAKE_FW_PRINTENV = r'''#!/bin/sh
E=/w/env.txt
echo "fw_printenv $*" >> /w/calls.log
[ -f $E ] || exit 1
if [ $# -eq 0 ]; then cat $E; exit 0; fi
for n in "$@"; do
	l=$(grep "^$n=" $E) || { echo "## Error: \"$n\" not defined" >&2; exit 1; }
	echo "$l"
done
'''
FAKE_FW_SETENV = r'''#!/bin/sh
E=/w/env.txt
echo "fw_setenv $*" >> /w/calls.log
n=$1; shift
touch $E
grep -v "^$n=" $E > $E.new
[ $# -gt 0 ] && echo "$n=$*" >> $E.new
mv $E.new $E
'''
# config_onu: uboot_check by /w/uboot_policy ("NAME ok|danger|refused|broken"), else co_uboot.c's bootdelay rule (cu_validate: an
# optional '-' and 1-6 digits, else error bootdelay_format; < 0 error bootdelay_negative; 0 danger bootdelay_zero; > 10 caution
# bootdelay_long — the codes and levels group effects checks against co_uboot.c), uboot_state, uboot_set (applies to env.txt),
# omcid_restart_process (omcid comes back: /w/proc/777)
FAKE_CONFIG_ONU = r'''#!/bin/sh
echo "config_onu $*" >> /w/calls.log
case "$1" in
uboot_check)
	l=$(head -n1 "$2"); n=${l%%=*}; val=; case "$l" in *=*) val=${l#*=};; esac
	v=$(grep "^$n " /w/uboot_policy 2>/dev/null | cut -d' ' -f2)
	case "$v" in danger) echo "finding danger boot_cmd"; echo danger; exit 4;; refused) echo "refused: $n is not a variable this page may write"; exit 2;;
	broken) exit 127;; esac
	if [ "$n" = bootdelay ] && [ -n "$val" ]; then
		d=${val#-}
		case "$d" in ''|*[!0-9]*) echo "finding error bootdelay_format"; echo "refused: the new values fail validation"; exit 2;; esac
		[ ${#d} -le 6 ] || { echo "finding error bootdelay_format"; echo "refused: the new values fail validation"; exit 2; }
		[ "$d" != "$val" ] && [ "$d" -ne 0 ] && { echo "finding error bootdelay_negative"; echo "refused: the new values fail validation"; exit 2; }
		[ "$d" -eq 0 ] && { echo "finding danger bootdelay_zero"; echo danger; exit 4; }
		[ "$d" -gt 10 ] && echo "finding caution bootdelay_long"
	fi
	echo ok; exit 0;;
uboot_state) echo '{"base":"0011aabb"}'; exit 0;;
uboot_set)
	[ "$3" = "0011aabb" ] || { echo "refused: base"; exit 2; }
	l=$(head -n1 "$2"); n=${l%%=*}
	E=/w/env.txt; touch $E; grep -v "^$n=" $E > $E.new
	case "$l" in *=*) echo "$l" >> $E.new;; esac
	mv $E.new $E; exit 0;;
omcid_restart_process)
	mkdir -p /w/proc/777; echo omcid > /w/proc/777/comm; exit 0;;
key_check)
	exec /usr/sbin/omng config_onu key_check;;
factoryreset)
	# what config_onu.c cmd_factory_reset writes (W1024): the LCT address, the factory serial, a zero PLOAM password, the LOID
	# pair deleted, the EEPROM fields (sfp_i2c -s rewrites sfp_a0_low_128)
	E=/w/env.txt; grep -v -e '^ipaddr=' -e '^netmask=' -e '^gatewayip=' -e '^nSerial=' -e '^nPassword=' -e '^omci_loid=' \
		-e '^omci_lpwd=' -e '^sfp_a0_low_128=' $E > $E.new
	printf 'ipaddr=192.168.1.1\nnetmask=255.255.255.0\nnSerial=<UNIT-GPON-SERIAL>\nnPassword=30303030303030303030\nsfp_a0_low_128=reset\n' >> $E.new
	mv $E.new $E
	# (W1036: the canonical store too — the identity options of /etc/config/gpon deleted)
	U="uci -c /w/etc/config -t /w/tmp/.uci"
	for o in nSerial ploam_password omci_loid omci_lpwd; do $U -q delete gpon.onu.$o; done; $U commit gpon; exit 0;;
esac
exit 0
'''
FAKE_INIT = r'''#!/bin/sh
echo "init $*" >> /w/calls.log
'''
GPON_CONFIG = """
config onu 'onu'
	option omcc_version '160'
	option nSerial 'HWTC12345678'
	option ploam_password '0000000000'
	option uvlan '10'
	list tvlan '2:41'

config ploam 'ploam'
"""


class Sbx:
    """one sandbox: an image box with our omng, and /w"""

    def __init__(self, a, enabled=True, assist_lib=None, agent_lib=None):
        self.a = a
        # (config_onu is an applet of THIS omng: the sandbox's fake config_onu hands key_check — the option validator — to it. Never
        # bind a second file over the image's /usr/sbin/config_onu: it is a symlink to omng, and the bind would land on omng)
        self.box = ImageBox(a.rootfs, extra_binds=[(a.omng, "/usr/sbin/omng")], work=a.work)
        self.w = self.box.p("w")
        for d in ("etc/config", "etc/omci-ng", "etc/init.d", "var/run/omci-ng", "tmp", "usr/sbin", "usr/bin",
                  "usr/share/omci-ng/agent", "proc/sys/kernel/random",
                  "sys/kernel/debug/spi-falcon/flash_health", "agentlib", "assist"):
            os.makedirs(os.path.join(self.w, d), exist_ok=True)
        shutil.copy(getattr(a, "guide", None) or GUIDE, os.path.join(self.w, "usr/share/omci-ng/agent/GUIDE.md"))
        shutil.copy(agent_lib or a.agent_uc, os.path.join(self.w, "agentlib/agent.uc"))
        for f in assist_lib or a.assist_files:
            shutil.copy(f, os.path.join(self.w, "assist", os.path.basename(f)))
        self.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '%s'\n" % ("1" if enabled else "0"))
        self.put("etc/config/gpon", GPON_CONFIG)
        self.put("etc/config/pon_watch", "config pon_watch 'main'\n\toption collect_personal '0'\n")
        self.put("proc/uptime", "3000.00 100.00\n")
        self.put("proc/sys/kernel/random/boot_id", BOOT1 + "\n")
        self.put("sys/kernel/debug/spi-falcon/flash_health/unique_id", UID + "\n")
        self.put("env.txt", "bootdelay=3\ngoi_config=%s-old\nnSerial=HWTC12345678\n" % CANARY["goi"])
        self.put("calls.log", "")
        for n, t in (("usr/sbin/fw_printenv", FAKE_FW_PRINTENV), ("usr/sbin/fw_setenv", FAKE_FW_SETENV),
                     ("usr/sbin/reboot_unit_fake", "#!/bin/sh\necho \"reboot_unit $*\" >> /w/calls.log\n"),
                     ("usr/sbin/config_onu", FAKE_CONFIG_ONU), ("etc/init.d/omci_agent", FAKE_INIT)):
            self.put(n, t, 0o755)
        self.omcid(True)

    def put(self, rel, text, mode=None):
        p = os.path.join(self.w, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(text, bytes) else "w") as f:
            f.write(text)
        if mode is not None:
            os.chmod(p, mode)
        return p

    def get(self, rel):
        try:
            return open(os.path.join(self.w, rel), errors="replace").read()
        except OSError:
            return None

    def jget(self, rel):
        t = self.get(rel)
        try:
            return json.loads(t) if t else None
        except ValueError:
            return None

    def exists(self, rel):
        return os.path.exists(os.path.join(self.w, rel))

    def uptime(self, s):
        self.put("proc/uptime", "%.2f 100.00\n" % s)

    def omcid(self, on, pid=555):
        d = os.path.join(self.w, "proc/%d" % pid)
        if on:
            os.makedirs(d, exist_ok=True)
            self.put("proc/%d/comm" % pid, "omcid\n")
        else:
            shutil.rmtree(d, ignore_errors=True)
            shutil.rmtree(os.path.join(self.w, "proc/777"), ignore_errors=True)

    def env(self, extra=None):
        # OMNG_AGENT_REBOOT: never a real reboot from a sandbox (the fake only logs it)
        # OMNG_AGENT_STRICT_REPLY: a write verb's reply with a member its reference lacks is rc 6 internal (W1024, W1022 12)
        e = {"OMNG_AGENT_ROOT": "/w", "OMNG_AGENT_LIB": "/w/agentlib", "OMCI_ASSIST_LIB": "/w/assist",
             "OMNG_AGENT_SELF": "/usr/sbin/omng", "OMNG_AGENT_REBOOT": "/w/usr/sbin/reboot_unit_fake", "OMNG_AGENT_STRICT_REPLY": "1"}
        e.update(extra or {})
        return e

    def ag(self, *args, env=None, input=None, timeout=180):
        cmd = "/usr/sbin/omng agent " + " ".join(shlex.quote(x) for x in args)
        r = self.box.run(cmd, timeout=timeout, input=input, env=self.env(env))
        j = None
        try:
            j = json.loads(r.stdout) if "--json" in args and r.stdout.strip() else None
        except ValueError:
            j = None
        return r.returncode, r.stdout, r.stderr, j

    def sh(self, cmd, env=None, timeout=120):
        return self.box.run(cmd, timeout=timeout, env=self.env(env))

    def uci(self, key):
        r = self.sh("uci -c /w/etc/config -t /w/tmp/.uci -q get %s" % shlex.quote(key))
        return r.stdout.strip() if r.returncode == 0 else None

    def calls(self):
        return self.get("calls.log") or ""

    def close(self):
        self.box.close()


# ===================================================================================================================== groups
def g_read(a, C):
    s = Sbx(a, enabled=False)
    try:
        # W1004: the reference is index-first — `help` prints the preamble + one "topic bytes scope" line per topic, nothing else
        rc, out, err, _ = s.ag("help")
        C(rc == 0 and "Index (L: topic bytes scope)" in out and re.search(r"^verbs \d+ ", out, re.M) and "\n[" not in out,
          "help default: rc 0, the index only (preamble + topic lines)", "rc=%s %r" % (rc, out[:300]))
        idx = {m.group(1): int(m.group(2)) for m in re.finditer(r"^([a-z]\w*) (\d+) ", out, re.M)}
        rc, out, err, _ = s.ag("help", "safety")
        C(rc == 0 and out.startswith("[safety] ") and "goi_config" in out and "Index (L:" not in out and
          len(out.encode()) == idx.get("safety"), "help safety: that topic only, its size the index's", "%d vs %s" % (
              len(out.encode()), idx.get("safety")))
        rc, out, err, _ = s.ag("help", "exit,start")
        C(rc == 0 and out.startswith("[exit] ") and "\n[start] " in out, "help exit,start: both topics, in the order asked")
        rc, out, err, j = s.ag("help", "--json")
        rc_t, out_t, _, _ = s.ag("help")
        names = set(re.findall(r"^([a-z][\w.]*) \d+ ", (j or {}).get("text", ""), re.M))
        C(rc == 0 and j and j["ok"] and {"start", "verbs", "safety", "keys", "docs", "events", "assist", "diagnose", "http",
                                          "inspect"} <= names and j["enabled"] is False and "verbs" not in j and
          j.get("text") == out_t, "help --json: the index is the text (every topic, with its size), enabled false", out[:300])
        # W1024 (W1022 10): the index ONCE — no reply carries a topics[] copy of it; a topic fetch carries only its topic
        rc2, out2, _, j2 = s.ag("help", "verbs", "--json")
        rc3, out3, _, _ = s.ag("help", "verbs")
        C(rc2 == 0 and j2 and j2.get("text") == out3, "help TOPIC --json: text == the plain form, byte for byte")
        C(j and "topics" not in j and j2 and "topics" not in j2 and "Index (L:" not in j2.get("text", "") and
          len(json.dumps(j2)) - len(json.dumps(j2.get("text", ""))) < 300, "help --json: no topics[] copy of the index, in the "
          "index call or a topic fetch (a topic fetch = its text + an envelope under 300 bytes)",
          "%d vs %d" % (len(json.dumps(j2 or {})), len(json.dumps((j2 or {}).get("text", "")))))
        # W1024 (W1022 14, 15, 27, 33, 89, 03): the keys topic names who applies an option and its format, no source path; the
        # http topic gives the error codes an agent meets and lists only the methods its login may call
        T = ref_parse(open(getattr(a, "guide", None) or GUIDE).read())
        krow = next((l for l in T.get("keys", []) if l.startswith("gpon.onu.uvlan ")), "")
        C(krow.split()[1:] == ["live", "omcid", "DL", "uvlan"] and not any(" ng/" in l or " pkg/" in l for l in T.get("keys", []))
          and any(l.startswith("gpon.onu.uvlan The VLAN") for l in T.get("keys.meaning", [])),
          "reference: keys = effect owner flags form (no source path), keys.meaning = what it means", krow)
        http = T.get("http", [])
        C(any(l.startswith("codes JSON-RPC error") and "-32700" in l and "-32002" in l for l in http) and
          any(l.startswith("codes result [N]") and "2 invalid argument" in l for l in http) and
          any(l.startswith("list |") for l in http) and
          not any(l.startswith("methods") and "page" in l.split(":", 1)[1].split() for l in http),
          "reference: the http topic's codes (JSON-RPC errors, ubus statuses), list, and no page among the methods", "\n".join(http)[-600:])
        rc, out, err, _ = s.ag("help", "nosuchtopic")
        C(rc == 2 and "no topic 'nosuchtopic'" in err and "doc.NAME" in err, "help: an unknown topic rc 2 naming the topics")
        rc, out, err, _ = s.ag("help", "--all", "verbs")
        C(rc == 2, "help: --all with a topic rc 2")
        rc, out, err, j = s.ag("status", "--json")
        C(rc == 0 and j and j["enabled"] is False and j["open"] is None and isinstance(j["history"], list), "status off: rc 0",
          out[:300])
        # W1002 (W1001 F10): the text while off — HTTP is not "yes" while the API is off, the way on names its package
        s.put("usr/share/rpcd/ucode/omci.agent", "// installed\n")
        rc, out, err, _ = s.ag("status")
        C(rc == 0 and "over HTTP: off with the API" in out and "over HTTP: yes" not in out and "uci commit omci_agent" in out,
          "status off (text): HTTP off with the API, the switch-on names uci commit omci_agent", out[:400])
        # W1002 (W1001 F8, F10): the guide says how to switch off, how to copy the report off over ssh, that status answers
        # while off (exit 0), and that the HTTP password is the root password
        rc, out, err, _ = s.ag("help", "--all")
        C(rc == 0 and "uci set omci_agent.main.enabled=0; uci commit omci_agent; /etc/init.d/omci_agent reload" in out and
          "ssh root@MODULE cat /tmp/pon_report.tgz > pon_report.tgz" in out, "guide: how to switch the API off; the report "
          "copied off over ssh", out[-600:])
        C("Switched off (exit 5)" not in out and "Answers while OFF (rc 0" in out and "root password" in out,
          "guide: status answers while off (exit 0); the HTTP password is the module's root password")
        for v in (["state"], ["events"], ["get", "uci:gpon"], ["history"], ["try", "uci:gpon.onu.uvlan=11"], ["revert"]):
            rc, out, err, _ = s.ag(*v)
            C(rc == 5 and "switched off" in err, "off: %s -> rc 5 with the way on" % v[0], "rc=%s %r" % (rc, err))
        rc, out, err, _ = s.ag("bogus")
        C(rc == 2 and "unknown verb" in err, "unknown verb rc 2")
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n")
        # a fixture tree: monitor (O5), omcid's document (pid alive), its Service Map
        s.put("proc/101/comm", "monitor\n")
        s.put("var/run/omci-ng/monitor.json", json.dumps({"schema": "omci-ng/1", "tool": "monitor", "pid": 101,
              "monitor": {"ploam": {"state": 5, "previous": 4}, "optic": {"los": False}}, "uptime_s": 1, "updated_s": 1}))
        s.put("var/run/omci-ng/omcid.json", json.dumps({"schema": "omci-ng/1", "tool": "omcid", "pid": 555, "omcid": {
            "start": {"kind": "boot"}, "omcc_version": {"value": 160}, "mib": {"template": "data_1g_8q.ini", "loaded": True,
                                                                                  "error": None},
            "mib_state": {"gen": 7, "me_count": 120, "resets": {"olt": 3}, "last_reset": {"mono_ms": 2000000, "by": "olt"}},
            "olt": {"vendor_id": "48575443", "known": True}, "reregistrations": {"count": 0}}, "uptime_s": 100, "updated_s": 2900}))
        rc, out, err, j = s.ag("state", "--json")
        ok = rc == 0 and j and j["pon"]["ploam"] == 5 and j["omcid"]["running"] and j["omcid"]["mib"]["resets_olt"] == 3 \
            and j["omcid"]["olt"]["vendor"] == "48575443" and j["unit"]["boot"] == BOOT1[:8] and j["agent"]["open"] is None
        C(ok, "state: ploam, omcid, its MIB and OLT from the documents", out[:600])
        rc, out, err, _ = s.ag("state")
        C(rc == 0 and "pon: ploam=5" in out, "state: the human form", out[:300])
        # W993 (W988 F3): the report's age is on the MONOTONIC clock (pon_watch.json pack_up vs /proc/uptime 3000), not the wall
        # clock — the file's mtime says 22,382 s ago (the unit's NTP step after the pack); the pack was 670 s ago
        s.put("proc/202/comm", "pon_watch\n")
        s.put("var/run/pon_watch.json", json.dumps({"pid": 202, "started_up": 30.0, "now_up": 2995.0, "pack_up": 2330.4,
                                                     "pack_seq": 3, "pack_kb": 40, "pack_fail": 0}))
        rp = s.put("tmp/pon_report.tgz", b"\x1f\x8b")
        os.utime(rp, (time.time() - 22382, time.time() - 22382))
        rc, out, err, j = s.ag("state", "--json")
        C(rc == 0 and j and j["logger"]["running"] is True and j["logger"]["pack_age_s"] == 670,
          "state: logger pack_age_s on the monotonic clock (670), not the wall clock's jump (22382)", out[:600])
        s.put("var/run/pon_watch.json", json.dumps({"pid": 202, "started_up": 2990.0, "now_up": 2995.0, "pack_up": -1.0,
                                                     "pack_seq": 0, "pack_kb": 0, "pack_fail": 0}))
        rc, out, err, j = s.ag("state", "--json")
        C(rc == 0 and j and j["logger"]["pack_age_s"] is None,
          "state: pack_age_s null while the running logger has not packed yet (an older file's age is unknown)", out[:600])
        os.unlink(rp)
        os.unlink(os.path.join(s.w, "var/run/pon_watch.json"))
        shutil.rmtree(os.path.join(s.w, "proc/202"))
        rc, out, err, j = s.ag("get", "uci:gpon.onu.omcc_version", "uci:gpon.onu.ploam_password", "key:gpon.onu.omcc_version",
                               "uci:gpon.onu.tvlan", "doc:omcid", "--json")
        vals = {v["target"]: v for v in (j or {}).get("values", [])}
        C(rc == 0 and vals.get("uci:gpon.onu.omcc_version", {}).get("value") == "160" and
          vals["uci:gpon.onu.omcc_version"]["key"]["effect"] == "reregister", "get uci: value + key facts", out[:500])
        C(vals.get("uci:gpon.onu.ploam_password", {}).get("value") == "0000000000" and
          vals["uci:gpon.onu.ploam_password"]["secret"] is True, "get uci: a credential in clear, marked secret (Q3)")
        C(vals.get("key:gpon.onu.omcc_version", {}).get("value", {}).get("owner") == "omcid", "get key: the owner")
        C(vals.get("uci:gpon.onu.tvlan", {}).get("value") == "2:41", "get uci: a list joined like uci get")
        C(vals.get("doc:omcid", {}).get("value", {}).get("tool") == "omcid", "get doc: the document")
        rc, out, err, j = s.ag("get", "file:/proc/driver/onu/gtc", "--json")
        C(rc == 3 and j and j["values"][0].get("needs") == "--read-clears", "get file: a clear-on-read file needs --read-clears",
          out[:300])
        rc, out, err, j = s.ag("get", "file:/proc/driver/onu/gtc", "--read-clears", "--json")
        C(rc == 0 and j["values"][0]["exists"] is False, "get file: with --read-clears it is read (absent here)", out[:300])
        rc, out, err, j = s.ag("get", "driver:onu", "gtcag", "--json")
        C(rc == 3 and j["values"][0].get("needs") == "--read-clears", "get driver: gtcag needs --read-clears", out[:300])
        rc, out, err, j = s.ag("get", "driver:onu", "onurg", "32", "0xBDC0010C", "--json")
        C(rc == 3, "get driver: a clear-on-read register read needs --read-clears", out[:300])
        rc, out, err, j = s.ag("get", "driver:onu", "gtccs", "--json")
        C(rc == 6 and "getter" in out, "get driver: a setter verb is refused", out[:300])
        rc, out, err, j = s.ag("get", "bogus:x", "--json")
        C(rc == 2, "get: an unknown target kind rc 2")
        rc, out, err, j = s.ag("history", "--json")
        C(rc == 0 and j["entries"] == [] and j.get("open") is None, "history: empty (and nothing open)")
        # W1002 (W1001 F3): an option the registry does not know is SAID — effect none (gpon: no program reads it) or unknown
        # (a package outside the registry) — never a guess; mgmt_vlan's declared side effect; get tells "not set" from ""
        rc, out, err, j = s.ag("get", "key:gpon.onu.untag_vlan", "key:network.wan.proto", "key:gpon.onu.mgmt_vlan", "--json")
        kv = {v["target"]: v for v in (j or {}).get("values", [])}
        u = kv.get("key:gpon.onu.untag_vlan", {})
        C(rc == 0 and u.get("known") is False and u.get("value", {}).get("effect") == "none" and
          "no program reads this option" in (u.get("note") or ""), "get key: an option of gpon the registry lacks -> effect "
          "none, said in its note", out[:500])
        n = kv.get("key:network.wan.proto", {})
        C(n.get("known") is False and n.get("value", {}).get("effect") == "unknown" and
          "not in the module's option registry" in (n.get("note") or ""), "get key: a package outside the registry -> unknown",
          json.dumps(n)[:300])
        m = kv.get("key:gpon.onu.mgmt_vlan", {})
        C(m.get("known") is True and any("network interface mgmt" in x for x in m.get("value", {}).get("also", [])),
          "get key: mgmt_vlan carries its declared side effect (config_onu creates network.mgmt)", json.dumps(m)[:400])
        rc, out, err, _ = s.ag("get", "key:gpon.onu.untag_vlan")
        C(rc == 0 and "no program reads this option" in out and "null" not in out, "get key (text): the note, not a bare null",
          out[:300])
        # (UCI has no empty value — an empty set deletes, in uci and in our reader alike — so the case is the env's)
        env0 = s.get("env.txt")
        s.put("env.txt", env0 + "emptyvar=\n")
        rc, out, err, _ = s.ag("get", "env:emptyvar", "env:nosuchvar", "uci:gpon.onu.nosuch")
        C(rc == 0 and 'env:emptyvar: "" (set, empty)' in out and "env:nosuchvar: (not set)" in out and
          "uci:gpon.onu.nosuch: (not set)" in out, "get (text): a value set empty and an absent one read differently", out[:400])
        s.put("env.txt", env0)
        # W1002 (W1001 F10): a document's age on the monotonic clock — omcid.json says updated_s 2900, the uptime is 3000
        rc, out, err, j = s.ag("get", "doc:omcid", "--json")
        dv = (j or {}).get("values", [{}])[0]
        C(rc == 0 and dv.get("age_s") == 100 and dv.get("writer_running") is True, "get doc: age_s 100 (updated_s vs the "
          "uptime) and its writer running", json.dumps({k: dv.get(k) for k in ("age_s", "writer_running")}))
        rc, out, err, _ = s.ag("get", "doc:omcid")
        C(rc == 0 and out.startswith("doc:omcid (written 100 s ago): "), "get doc (text): says how old the document is", out[:120])
    finally:
        s.close()


def g_events(a, C):
    s = Sbx(a)
    try:
        if not os.path.exists(MICALLAN):
            C(False, "the Micallan recording exists", MICALLAN)
            return
        os.makedirs(os.path.join(s.w, "rec"), exist_ok=True)
        shutil.copy(MICALLAN, os.path.join(s.w, "rec/trace.txt"))
        mk = os.path.join(os.path.dirname(a.omng), "trace_mkring")
        r = subprocess.run(["qemu-mips-static", mk, "--v3", os.path.join(s.w, "var/run/omci-ng/omci.log"), "text",
                            os.path.join(s.w, "rec/trace.txt"), "00"], env=dict(os.environ, QEMU_CPU="34Kf"),
                           capture_output=True, text=True, timeout=120)
        if not C(r.returncode == 0, "trace_mkring rebuilt the recording", r.stderr):
            return
        rc, out, err, j = s.ag("events", "--since", "0", "--kinds", "mib_reset,refused", "--max", "1000", "--json")
        ev = (j or {}).get("events", [])
        resets = [e for e in ev if e["kind"] == "mib_reset"]
        refused = [e for e in ev if e["kind"] == "refused"]
        rr, tout, terr, tj = s.ag("trace", "--since", "0", "--json")      # what the rebuilt recording holds (its ring keeps the newest)
        n_text = len([r for r in (tj or {}).get("records", []) if r["dir"] == "down" and r["type"] == 15 and r["ar"]])
        C(rc == 0 and len(resets) == n_text and n_text >= 3, "events: every OLT MIB reset of the recording (%d)" % n_text,
          "got %d" % len(resets))
        C(any(e["class"] == 373 and e["result_name"] == "unknown ME" for e in refused) and any(e["class"] == 65456 for e in refused),
          "events: the refused answers before the resets (373, 65456)", json.dumps(refused[:3]))
        C(any(e.get("count", 0) >= 2 for e in refused), "events: a burst of the same refusal coalesced (count)")
        # W1024 (W1022 11): every member trace replies is in its out line (mono_ms and origin were missing)
        rv = ref_verb_rcs(ref_parse(open(getattr(a, "guide", None) or GUIDE).read()))
        tm = set()
        for r_ in (tj or {}).get("records", []):
            tm |= set(r_)
        tm |= set(tj or {}) | set((tj or {}).get("recording") or {})
        tm -= {"ok", "code", "error", "rc"}
        C(tm and not (tm - rv["trace"].get("out", set())), "trace: every member it replies is in the reference's out line",
          "missing %s" % sorted(tm - rv["trace"].get("out", set())))
        # W1024 (W1022 11): a PLOAM event carries no raw driver clock (it wraps: 2^32 - 300000 + uptime in the first 300 s); its
        # moment is driver_mono_ms, on t_ms's own axis
        s.put("var/run/omci-ng/events.json", json.dumps({"schema": "omci-ng/1", "tool": "ngd_events", "pid": 1, "ngd_events": {
            "timeline": [{"mono_ms": 20698, "state": 1, "previous": 0, "elapsed_ms": 4294687992, "source": "event",
                          "driver_ms": 4294687992, "driver_mono_ms": 20696}], "alarms": [], "link": [], "optic_states": []},
            "uptime_s": 1, "updated_s": 1}))
        rc, out, err, jj = s.ag("events", "--since", "0", "--kinds", "ploam", "--json")
        pe = [e for e in (jj or {}).get("events", []) if e["kind"] == "ploam"]
        C(rc == 0 and pe and all("driver_ms" not in e and "elapsed_ms" not in e for e in pe) and pe[0].get("driver_mono_ms") == 20696,
          "events: a ploam event has driver_mono_ms, never the raw wrapping driver_ms", json.dumps(pe[:1]))
        # paging: every event exactly once
        rc, out, err, j = s.ag("events", "--since", "0", "--max", "1000", "--json")
        allev = j["events"]
        got, cur = [], "0"
        for _ in range(200):
            rc, out, err, jj = s.ag("events", "--since", cur, "--max", "7", "--json")
            got += jj["events"]
            cur = jj["cursor"]
            if not jj["more"]:
                break
        C([json.dumps(e, sort_keys=True) for e in got] == [json.dumps(e, sort_keys=True) for e in allev],
          "events: paging with --max 7 and the cursor = one read (none twice, none skipped)", "%d vs %d" % (len(got), len(allev)))
        rc, out, err, jj = s.ag("events", "--since", cur, "--json")
        C(rc == 0 and jj["events"] == [] and jj["cursor"] == cur, "events: the last cursor gives nothing new, the same cursor")
        rc, out, err, jj = s.ag("events", "--since", "deadbeef.5.0", "--max", "1", "--json")
        C(jj["boot_changed"] is True and jj["events"][0]["kind"] == "boot", "events: another boot's cursor -> boot_changed")
        rc, out, err, jj = s.ag("events", "--since", "garbage", "--json")
        C(rc == 2, "events: a malformed cursor rc 2")
        # a full ploam ring (32) whose oldest entry is newer than the cursor -> lost
        tl = [{"mono_ms": 2900000 + i * 10, "state": 5 if i % 2 else 4, "previous": 4 if i % 2 else 5, "source": "event"}
              for i in range(32)]
        s.put("var/run/omci-ng/events.json", json.dumps({"schema": "omci-ng/1", "tool": "ngd_events", "pid": 1,
              "ngd_events": {"timeline": tl[::-1], "alarms": [], "link": [], "optic_states": []}, "uptime_s": 1, "updated_s": 1}))
        rc, out, err, jj = s.ag("events", "--since", "%s.2500000.0" % BOOT1[:8], "--kinds", "ploam", "--max", "1000", "--json")
        C("ploam" in jj["lost"] and len(jj["events"]) == 32, "events: a full ring newer than the cursor -> lost [ploam]",
          json.dumps(jj["lost"]))
        rc, out, err, jj = s.ag("events", "--since", "%s.2900100.0" % BOOT1[:8], "--kinds", "ploam", "--json")
        C(jj["lost"] == [] and all(e["t_ms"] > 2900100 for e in jj["events"]), "events: an old-enough cursor loses nothing")
        # --wait: empty at the bound; a new event within ~2 s
        last = jj["cursor"]
        t0 = time.time()
        rc, out, err, jj = s.ag("events", "--since", last, "--wait", "2", "--json")
        C(rc == 0 and jj["events"] == [] and 1.5 <= time.time() - t0 < 15, "events --wait 2: empty after ~2 s",
          "%.1f s" % (time.time() - t0))
        p = s.box.popen("/usr/sbin/omng agent events --since %s --wait 20 --json" % last, env=s.env(), stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True)
        time.sleep(3)
        tl2 = [{"mono_ms": 2999000, "state": 5, "previous": 4, "source": "event"}] + tl[::-1]
        t1 = time.time()
        s.put("var/run/omci-ng/events.json", json.dumps({"schema": "omci-ng/1", "tool": "ngd_events", "pid": 1,
              "ngd_events": {"timeline": tl2, "alarms": [], "link": [], "optic_states": []}, "uptime_s": 2, "updated_s": 2}))
        so, se = p.communicate(timeout=60)
        dt = time.time() - t1
        jj = json.loads(so) if so.strip() else {}
        C(jj.get("events") and jj["events"][0]["t_ms"] == 2999000 and dt < 4, "events --wait: the new event within ~2 s",
          "%.1f s %r" % (dt, so[:200]))
        rc, out, err, jj = s.ag("trace", "--last", "3", "--json")
        C(rc == 0 and len(jj["records"]) == 3 and jj["next_seq"] == jj["records"][-1]["seq"], "trace: the last 3 + next_seq")
        rc, out, err, jj2 = s.ag("trace", "--since", str(jj["next_seq"]), "--json")
        C(rc == 0 and jj2["records"] == [], "trace: nothing after next_seq")
    finally:
        s.close()


def g_readclears(a, C):
    if not os.path.exists(PON_WATCH_C):
        C(False, "pon_watch.c exists", PON_WATCH_C)
        return
    pw = open(PON_WATCH_C).read()
    ag = open(os.path.join(AGENT, "agent.c")).read()
    def span(text, a_, b_):              # from the first a_ to the first b_ AFTER it (both names also occur in comments)
        i = text.index(a_)
        return text[i:text.index(b_, i)]
    pn = set(re.findall(r'\{ "([a-z_]+)", "[^"]*" \}', span(pw, "PROC_NEVER[][2]", "PROC_CONSENT")))
    pn.discard("gpe_omci_dl_data")            # (a size refusal, not a read effect: the OLT-pushed image)
    agp = set(re.findall(r'\{ "([a-z_]+)", "', span(ag, "READ_CLEARS_PROC[][2]", "READ_CLEARS_VERB")))
    C(pn == agp and pn, "read-clears /proc files == pon_watch.c PROC_NEVER (but the image file)", "%s vs %s" % (pn, agp))
    lo = set(re.findall(r'"([a-z]+)"', span(pw, "LATCH_ONLY[]", "NEVER_VERBS").split("\n")[0]))
    agv = set(re.findall(r'\{ "([a-z]+)", "', span(ag, "READ_CLEARS_VERB[][2]", "READ_CLEARS_REG")))
    C(lo == agv and lo, "read-clears verbs == pon_watch.c LATCH_ONLY", "%s vs %s" % (lo, agv))
    cor = set(int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{8})", pw[pw.index("CLEAR_ON_READ[]"):].split("\n")[0]))
    rng = set((int(a_, 16), int(b, 16)) for a_, b in
              re.findall(r"\{ 0x([0-9A-Fa-f]+), 0x([0-9A-Fa-f]+), \"", span(pw, "READ_EFFECT_RANGE[]", "NEVER_REGS")))
    agr = set((int(a_, 16), int(b, 16)) for a_, b in
              re.findall(r"\{ 0x([0-9A-Fa-f]+), 0x([0-9A-Fa-f]+), \"", span(ag, "READ_CLEARS_REG[]", "bool ag_read_clears_proc")))
    want = rng | set((x, x + 4) for x in cor)
    C(want == agr and want, "read-clears registers == CLEAR_ON_READ + READ_EFFECT_RANGE", "%s" % sorted(want ^ agr))


def journal_ok(s):
    return s.jget("etc/omci-ng/agent/open.json")


def g_trial(a, C):
    s = Sbx(a)
    try:
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=11", "--dry-run", "--json")
        C(rc == 0 and j["code"] == "dry-run" and j["changes"][0]["from"] == "10" and j["changes"][0]["to"] == "11"
          and j["changes"][0]["effect"] == "live", "try --dry-run: the plan", out[:400])
        C(s.uci("gpon.onu.uvlan") == "10" and not s.exists("etc/omci-ng/agent/open.json"), "dry-run: nothing written")
        # W1024 (W1022 50, 51): the dry run asks THE option validator (W1023's gk_check, config_onu key_check) — a value omcid
        # would refuse is refused before anything is written
        for bad_v in ("99999", "banana", "-1"):
            rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=" + bad_v, "--dry-run", "--json")
            c0 = (j or {}).get("changes", [{}])[0]
            C(rc == 6 and j["code"] == "refused" and "not accepted" in j["error"] and "not accepted" in (c0.get("note") or ""),
              "try --dry-run uvlan=%s: refused by the option validator" % bad_v, out[:300])
            rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=" + bad_v, "--json")
            C(rc == 6 and s.uci("gpon.onu.uvlan") == "10" and not s.exists("etc/omci-ng/agent/open.json"),
              "try uvlan=%s: refused, nothing written" % bad_v, out[:300])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.tvlan=2:41,3:u", "uci:gpon.onu.uvlan=u", "--dry-run", "--json")
        C(rc == 0, "try --dry-run tvlan=2:41,3:u uvlan=u: accepted", out[:300])
        rc, out, err, j = s.ag("get", "key:gpon.onu.uvlan", "--json")
        kv = ((j or {}).get("values") or [{}])[0].get("value") or {}
        C(rc == 0 and "4094" in (kv.get("format") or "") and "untagged" in (kv.get("meaning") or ""),
          "get key:gpon.onu.uvlan: its format and meaning from the registry", out[:400])
        # W1002 (W1001 F3, F9): an invented option is effect none, said plainly; mgmt_vlan's dry run shows the interface it creates
        rc, out, err, j = s.ag("try", "uci:gpon.onu.untag_vlan=10", "--dry-run", "--json")
        c0 = (j or {}).get("changes", [{}])[0]
        C(rc == 0 and c0.get("effect") == "none" and "no program reads this option" in (c0.get("note") or ""),
          "dry-run: an option nothing reads -> effect none with the note (a rail: still rc 0)", out[:400])
        rc, out, err, _ = s.ag("try", "uci:gpon.onu.untag_vlan=10", "--dry-run")
        C(rc == 0 and "[none]" in out and "[live]" not in out and "no program reads this option" in out,
          "dry-run (text): [none] and the sentence, never [live]", out[:400])
        rc, out, err, _ = s.ag("try", "uci:gpon.onu.mgmt_vlan=100", "--dry-run")
        C(rc == 0 and "also: config_onu creates the network interface mgmt" in out, "dry-run (text): mgmt_vlan's side effect "
          "(network.mgmt)", out[:500])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=11", "--revert-after", "120", "--note", "test one", "--json")
        e = journal_ok(s)
        C(rc == 0 and j["code"] == "applied" and j["id"] == "E1" and j["trial"]["revert_in_s"] == 120, "try: applied, E1, 120 s",
          out[:400])
        C(s.uci("gpon.onu.uvlan") == "11" and e and e["state"] == "trial" and e["changes"][0]["old"] == "10" and
          e["unit"]["uid"], "try: the value written, the journal on trial with the old value and the fingerprint")
        C("init start" in s.calls(), "try: the timer's service started")
        # W1002 (W1001 F7): the open experiment is in its history
        rc, out, err, _ = s.ag("history", "--id", "E1")
        C(rc == 0 and "E1 experiment OPEN (trial: reverts by itself in 120 s unless confirmed) started by person" in out and
          "uci:gpon.onu.uvlan: 10 -> 11" in out and "no experiments recorded" not in out, "history --id E1 while it is open: "
          "OPEN, its time, its change", out[:400])
        rc, out, err, j = s.ag("history", "--id", "E1", "--json")
        C(rc == 0 and j["entries"] == [] and j["open"] and j["open"]["id"] == "E1" and j["open"]["changes"][0]["old"] == "10",
          "history --id E1 --json while open: entries [] + open", out[:400])
        rc, out, err, j = s.ag("status", "--json")
        C(j["open"] and j["open"]["id"] == "E1" and j["open"]["revert_in_s"] == 120 and "engine" not in j,
          "status: the open experiment, its time (no engine object: TASKS #672)", out[:400])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=12", "--json")
        C(rc == 6 and j["code"] == "experiment-open" and "--join E1" in j["error"], "try: one experiment at a time")
        rc, out, err, j = s.ag("try", "uci:gpon.onu.tvlan+=3:42", "--join", "E1", "--json")
        e = journal_ok(s)
        C(rc == 0 and len(e["changes"]) == 2 and s.uci("gpon.onu.tvlan") == "2:41 3:42", "try --join: a list item added",
          out[:300])
        rc, out, err, j = s.ag("extend", "--by", "60", "--json")
        C(rc == 0 and j["revert_in_s"] == 180, "extend: +60 s", out[:200])
        doc = s.jget("var/run/omci-ng/agent.json")
        C(doc and doc["tool"] == "agent" and doc["agent"]["open"]["id"] == "E1", "agent.json: the open experiment")
        r = subprocess.run([sys.executable, STATUS_CHECK, "--tool", "agent", "--canary", CANARY["ploam"],
                            os.path.join(s.w, "var/run/omci-ng/agent.json")], capture_output=True, text=True)
        C(r.returncode == 0, "agent.json validates against the schema (status_check.py)", r.stdout[-400:] + r.stderr[-400:])
        rc, out, err, j = s.ag("revert", "--json")
        C(rc == 0 and j["code"] == "reverted" and s.uci("gpon.onu.uvlan") == "10" and s.uci("gpon.onu.tvlan") == "2:41"
          and not s.exists("etc/omci-ng/agent/open.json"), "revert: both changes back, reverse order, journal closed", out[:400])
        C("init stop" in s.calls(), "revert: the timer's service stopped")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(len(h) == 1 and h[0]["id"] == "E1" and h[0]["outcome"] == "reverted" and h[0]["note"] == "test one", "history: E1 reverted")
        # W1024 (W1022 59, 60): an id that was never made and one closed already are two answers
        rc, out, err, j = s.ag("revert", "E999", "--json")
        rc2, out2, err2, j2 = s.ag("revert", "E1", "--json")
        C(rc == 7 and j["code"] == "no-such-experiment" and "no experiment E999" in j["error"] and "newest is E1" in j["error"],
          "revert E999: no such experiment (the newest named)", out[:300])
        C(rc2 == 7 and j2["code"] == "not-revertible" and "closed already: reverted by person" in j2["error"],
          "revert E1 (reverted already): closed already, how and by whom", out2[:300])
        # W1002 (W1001 F5, F10): the text shows old -> new (the data's names), who closed it; a closed trial's verdict is final
        rc, out, err, _ = s.ag("history", "--id", "E1")
        C(rc == 0 and "E1 experiment reverted by person" in out and "uci:gpon.onu.uvlan: 10 -> 11  (restored)" in out and
          "- -> -" not in out and "verdict undecided" in out, "history (text): old -> new, closed by, the final verdict", out[:500])
        C(h[0].get("verdict") == "undecided", "history: a reverted trial that showed no result is undecided, never pending",
          json.dumps(h[0].get("verdict")))
        # confirm, then revert the kept experiment later
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=20", "--json")
        rc2, out2, err2, j2 = s.ag("confirm", "--json")
        C(rc2 == 0 and j2["code"] == "kept" and s.exists("etc/omci-ng/agent/old/E2.json") and s.uci("gpon.onu.uvlan") == "20",
          "confirm: kept, its record in old/", out2[:300])
        rc, out, err, j = s.ag("confirm", "--json")
        C(rc == 7, "confirm with nothing open: rc 7")
        s.sh("uci -c /w/etc/config -t /w/tmp/.uci set gpon.onu.uvlan=21 && uci -c /w/etc/config -t /w/tmp/.uci commit gpon")
        rc, out, err, j = s.ag("revert", "E2", "--json")
        C(rc == 0 and j["code"] == "partly" and s.uci("gpon.onu.uvlan") == "21" and "changed-since" in out,
          "revert E2: a value the user changed since is kept (changed-since)", out[:400])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=30", "--permanent", "--json")
        s.sh("uci -c /w/etc/config -t /w/tmp/.uci set gpon.onu.uvlan=31 && uci -c /w/etc/config -t /w/tmp/.uci commit gpon")
        rc, out, err, j = s.ag("revert", "E3", "--force", "--json")
        C(rc == 0 and s.uci("gpon.onu.uvlan") == "21", "revert --force: restored although changed since", out[:300])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=21", "--json")
        C(rc == 0 and j["code"] == "unchanged" and not s.exists("etc/omci-ng/agent/open.json"), "try: the same value = unchanged")
        rc, out, err, j = s.ag("try", "uci:gpon.nosuch.x=1", "--json")
        C(rc == 6 and "no section" in j["error"], "try: an absent section refused, nothing written")
        rc, out, err, j = s.ag("try", "uci:gpon.onu.tvlan-=9:99", "--json")
        C(rc == 6, "try: removing a list item that is not there refused")
        rc, out, err, j = s.ag("try", "rules:50-x.rules=@/w/rules_x.txt", "--json")
        C(rc == 2 and "uci:, env: or service:" in j["error"], "try rules: no such target any more (TASKS #672) -> usage",
          out[:300])
        rc, out, err, j = s.ag("try", "service:omci_agent=stopped", "--json")
        C(rc == 6, "try: stopping the timer's own service refused")
        rc, out, err, j = s.ag("history", "--json")
        C(rc == 0 and [x["id"] for x in j["entries"]] == ["E1", "E2", "E2", "E3", "E3"], "history: every closed entry",
          json.dumps([x["id"] for x in j["entries"]]))
        # W1002 (W1001 F3): a trial of an option nothing reads is made (a rail, not a refusal) and closes no-effect
        rc, out, err, j = s.ag("try", "uci:gpon.onu.untag_vlan=10", "--json")
        C(rc == 0 and j["code"] == "applied" and j["changes"][0]["effect"] == "none" and s.uci("gpon.onu.untag_vlan") == "10",
          "try: an option nothing reads is still written, effect none", out[:300])
        s.ag("revert")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(h and h[-1]["id"] == j.get("id") and h[-1]["verdict"] == "no-effect" and s.uci("gpon.onu.untag_vlan") is None,
          "history: that trial's verdict is no-effect; the revert removed the option", json.dumps(h[-1] if h else None)[:300])
        rc, out, err, j = s.ag("extend", "--by", "60", "--json")
        C(rc == 7, "extend with nothing open: rc 7")
    finally:
        s.close()


def g_attempts(a, C):
    s = Sbx(a)
    try:
        now = int(time.time())
        s.put("etc/omci-ng/assistant.state", json.dumps({"version": 1, "fixes": {}, "attempts": [
            {"time_s": now - 100, "id": "reg.x", "what": "apply"}, {"time_s": now - 50, "id": "reg.x", "what": "undo"}]}))
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omcc_version=161", "--json")
        C(rc == 3 and j["code"] == "attempt-limit" and "--i-understand" in j["error"] and s.uci("gpon.onu.omcc_version") == "160",
          "attempts: the assistant's 2 + this one -> rc 3, nothing written", out[:300])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omcc_version=161", "--i-understand", "--json")
        st = s.jget("etc/omci-ng/assistant.state")
        C(rc == 0 and len(st["attempts"]) == 3 and st["attempts"][-1]["id"] == "agent:E1", "attempts: with --i-understand, counted "
          "in the assistant's ledger", out[:300])
        rc, out, err, j = s.ag("revert", "--json")
        st = s.jget("etc/omci-ng/assistant.state")
        C(rc == 0 and len(st["attempts"]) == 4 and s.uci("gpon.onu.omcc_version") == "160", "attempts: the revert counts, never refused")
        rc, out, err, j = s.ag("status", "--json")
        C(j["attempts_24h"] == 4, "status: attempts_24h from the shared ledger")
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=11", "--json")
        C(rc == 0, "attempts: a live change is no attempt")
    finally:
        s.close()


def g_runsave(a, C):
    """W1024: the rail for `run` — a command that rewrites the boot loader settings or the configuration gets what it changed
    saved first, and revert E<n> gives it back (config_onu factoryreset, uci commit, unit_env reset --go's own cancel)"""
    s = Sbx(a)
    try:
        env0 = ("bootdelay=3\ngoi_config=%s-old\nipaddr=192.168.1.10\nnetmask=255.255.255.0\ngatewayip=192.168.1.254\n"
                "nSerial=%s\nnPassword=%s\nomci_loid=%s\nomci_lpwd=%s\nsfp_a0_low_128=orig\n" %
                (CANARY["goi"], CANARY["serial"], CANARY["ploam"], CANARY["loid"], CANARY["lpwd"]))
        s.put("env.txt", env0)
        gpon_fr = s.get("etc/config/gpon")
        rc, out, err, j = s.ag("run", "--json", "--", "/w/usr/sbin/config_onu", "factoryreset")
        C(rc == 0 and j["revertible"] is True and {"env:ipaddr", "env:nPassword", "env:omci_loid", "env:omci_lpwd", "env:nSerial",
          "env:gatewayip", "env:sfp_a0_low_128", "file:/etc/config/gpon"} <= set(j["saved"]) and "env:goi_config" not in j["saved"]
          and "192.168.1.1\n" in s.get("env.txt") and s.uci("gpon.onu.nSerial") is None, "run factoryreset: run, every boot loader "
          "variable it changed and /etc/config/gpon saved (W1036: it resets the canonical store too)", out[:500])
        eid = j["id"]
        texts = (s.get("etc/omci-ng/agent/history.jsonl") or "") + (s.get("var/run/omci-ng/agent.json") or "") + out
        C(not [k for k, v in CANARY.items() if v in texts], "run factoryreset: no credential value in history / agent.json / reply")
        rc, out, err, j = s.ag("revert", eid, "--json")
        C(rc == 0 and j["code"] == "reverted" and sorted(s.get("env.txt").splitlines()) == sorted(env0.splitlines()) and
          s.get("etc/config/gpon") == gpon_fr, "revert of the factoryreset: the boot loader settings back, every variable, and "
          "/etc/config/gpon byte for byte", out[:400] + s.get("env.txt"))
        rc, out, err, j = s.ag("revert", eid, "--json")
        C(rc == 7 and "closed already: reverted" in j["error"], "revert it again: closed already", out[:300])
        # a value changed again since is kept (the trial's rule)
        s.ag("run", "--", "/w/usr/sbin/config_onu", "factoryreset")
        s.sh("/w/usr/sbin/fw_setenv ipaddr 10.0.0.5")
        rc, out, err, j = s.ag("revert", "--json", "E2")
        env = dict(l.split("=", 1) for l in s.get("env.txt").splitlines() if "=" in l)
        C(rc == 0 and j["code"] == "partly" and env["ipaddr"] == "10.0.0.5" and env["nPassword"] == CANARY["ploam"],
          "revert after a later change: that value kept (partly), the rest restored", out[:400])
        # the configuration: a uci commit, a file it creates
        gpon0 = s.get("etc/config/gpon")
        U = "uci -c /w/etc/config -t /w/tmp/.uci"
        rc, out, err, j = s.ag("run", "--json", "--", "sh", "-c", "%s set gpon.onu.uvlan=77 && touch /w/etc/config/newpkg && "
                               "%s set newpkg.x=thing && %s commit" % (U, U, U))
        C(rc == 0 and j["revertible"] and {"file:/etc/config/gpon", "file:/etc/config/newpkg"} <= set(j["saved"]) and
          s.uci("gpon.onu.uvlan") == "77", "run uci commit: the configuration files it changed saved", out[:400])
        h = (s.get("etc/omci-ng/agent/history.jsonl") or "") + (s.get("var/run/omci-ng/agent.json") or "")
        C("option uvlan" not in h and "(%d bytes)" % len(gpon0) in h, "run uci commit: history shows a file's size, never its "
          "text (/etc/config/gpon holds credentials)")
        rc, out, err, j = s.ag("revert", j["id"], "--json")
        C(rc == 0 and s.get("etc/config/gpon") == gpon0 and not s.exists("etc/config/newpkg"),
          "revert of the uci commit: /etc/config/gpon byte for byte, the new file removed", out[:300])
        # unit_env reset --go waits for the next start: the wipe door (a restart before the revert commits it — W1032 F2), and with
        # the acknowledgement its revert is the same program's reset --cancel
        s.put("usr/bin/ue_stub", "#!/bin/sh\necho \"ue_stub $*\" >> /w/calls.log\n", 0o755)
        rc, out, err, j = s.ag("run", "--json", "--", "/w/usr/bin/ue_stub", "unit_env", "reset", "--go")
        C(rc == 3 and j["needs"] == ["--accept-one-way=wipe"] and "ue_stub" not in s.calls(), "run unit_env reset --go: the wipe door, "
          "nothing run", out[:300])
        rc, out, err, j = s.ag("run", "--accept-one-way=wipe", "--json", "--", "/w/usr/bin/ue_stub", "unit_env", "reset", "--go")
        C(rc == 0 and j["revertible"] and j["saved"] == ["cmd:/w/usr/bin/ue_stub unit_env reset --cancel"] and j["doors"] == ["wipe"],
          "run unit_env reset --go (acknowledged): its cancel kept", out[:300])
        s.ag("revert", j["id"])
        C("ue_stub unit_env reset --cancel" in s.calls(), "revert of unit_env reset --go: reset --cancel run")
        # a command that rewrites nothing the API keeps: nothing saved, nothing to revert (said so)
        rc, out, err, j = s.ag("run", "--json", "--", "echo", "x")
        C(rc == 0 and j["revertible"] is False and j["saved"] == [], "run echo: nothing saved", out[:300])
        rc, out, err, j = s.ag("revert", j["id"], "--json")
        C(rc == 7 and "changed nothing the API keeps" in j["error"], "revert of it: nothing to undo, said", out[:300])
    finally:
        s.close()


# W1024 (W1022 81-86): the boot loader settings a stock FALC ON env boots through (device_backup/mtd1_uboot_env.bin, DATA) + a
# custom script the boot command runs (mypre) — the door table must find the scripts in the module's OWN settings
BOOT_ENV = """bootcmd=run flash_flash
preboot=run mypre
mypre=gpio set 3
flash_flash=run select_image boot_image
select_image=setenv activate_image -1;if itest *${magic_addr} == ${magic_val} ; then setenv c_img 0;fi
boot_image=run boot_image${c_img};
boot_image0=run kernel0_from_sf flashargs addip addmtdparts0 addmisc && bootm ${ram_addr}
boot_image1=run kernel1_from_sf flashargs addip addmtdparts1 addmisc && bootm ${ram_addr}
kernel0_from_sf=sf probe 0;sf read ${ram_addr} ${kernel0_offs} ${max_kernel_size}
kernel1_from_sf=sf probe 0;sf read ${ram_addr} ${kernel1_offs} ${max_kernel_size}
addip=setenv bootargs ${bootargs} ip=${ipaddr}:${serverip}:${gatewayip}:${netmask}:${hostname}:${netdev}:off
addmisc=setenv bootargs ${bootargs} ethaddr=${ethaddr} ${mtdparts}
addmtdparts0=setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(linux),8192k(image1)
addmtdparts1=setenv mtdparts mtdparts=sflash:256k(uboot)ro,512k(uboot_env),7424k(image0),8192k(linux)
flashargs=setenv bootargs rootfstype=squashfs,jffs2
committed_image=0
image0_is_valid=1
image1_is_valid=1
max_kernel_size=180000
ram_addr=80F00000
kernel0_offs=0xC0000
kernel1_offs=0x800000
magic_addr=0xBF200038
magic_val=0xDEADBEEF
act_img_addr=0xBF20003C
ipaddr=192.168.1.10
netmask=255.255.255.0
bootdelay=3
"""
# every boot-selecting change, with the values that must ALL be refused as trials (W1022 81: committed_image=1 escaped)
BOOT_CHANGES = ["committed_image=0", "committed_image=1", "committed_image=5", "committed_image=", "image0_is_valid=0",
                "image0_is_valid=1", "image1_is_valid=0", "image1_is_valid=", "bootcmd=run flash_flash", "bootcmd=", "bootcmd=reset",
                "preboot=", "altbootcmd=run x", "bootargs=init=/bin/sh", "select_image=", "flash_flash=run boot_image1",
                "boot_image=run boot_image1", "boot_image0=", "boot_image1=run kernel0_from_sf", "kernel0_from_sf=",
                "kernel1_from_sf=sf probe 0", "kernel0_from_sf_std=x", "kernel0_offs=0x800000", "kernel1_offs=0", "max_kernel_size=1",
                "ram_addr=0", "flashargs=", "addmisc=", "addmtdparts0=", "addmtdparts1=x", "mtdparts=", "magic_addr=0",
                "magic_val=0", "act_img_addr=0", "addip=", "mypre=reset", "image0_addr=0", "bootcount=9", "bootlimit=1",
                "upgrade_available=1"]
PLAIN_ENV = ["ipaddr=192.168.1.20", "netmask=255.255.0.0", "bootdelay=5", "bootdelay=0", "agent_test_var=1", "ethaddr=02:00:00:00:00:01"]


def g_doors(a, C):
    s = Sbx(a)
    try:
        s.put("env.txt", BOOT_ENV + "goi_config=%s-old\nnSerial=HWTC12345678\n" % CANARY["goi"])
        # every other U-Boot variable is an ORDINARY trial (the user's three doors; W1022 74, 76, 83): old value saved, reverted
        for ch in PLAIN_ENV:
            name, val = ch.split("=", 1)
            before = s.get("env.txt")
            rc, out, err, j = s.ag("try", "env:" + ch, "--dry-run", "--json")
            c0 = (j or {}).get("changes", [{}])[0]
            C(rc == 0 and j["code"] == "dry-run" and c0.get("door") is None and c0.get("effect") == "uboot",
              "env %s: dry run = an ordinary trial (no door)" % ch, out[:300])
            rc, out, err, j = s.ag("try", "env:" + ch, "--json")
            C(rc == 0 and j["code"] == "applied" and ("%s=%s" % (name, val)) in s.get("env.txt") and
              ("fw_setenv %s %s" % (name, val)) in s.calls(), "env %s: applied as a trial, through fw_setenv" % ch, out[:300])
            s.ag("revert")
            C(sorted(s.get("env.txt").splitlines()) == sorted(before.splitlines()), "env %s: the revert puts every setting back "
              "(the fake writer appends: compared as a set of lines)" % ch)
        # the boot loader page's checker on a variable it knows: a NOTE, never a door or a refusal
        s.put("uboot_policy", "bootdelay danger\n")
        rc, out, err, j = s.ag("try", "env:bootdelay=0", "--dry-run", "--json")
        c0 = (j or {}).get("changes", [{}])[0]
        C(rc == 0 and c0.get("door") is None and "checker" in (c0.get("note") or ""), "env bootdelay=0: the checker's finding "
          "is the change's note (a rail)", out[:300])
        s.put("uboot_policy", "")
        # WHAT BOOTS IS NEVER A TRIAL — every boot-selecting variable and value, in try, its dry run and run (one table)
        env0 = s.get("env.txt")
        for ch in BOOT_CHANGES:
            name, val = ch.split("=", 1)
            rc, out, err, j = s.ag("try", "env:" + ch, "--dry-run", "--json")
            c0 = (j or {}).get("changes", [{}])[0]
            C(rc == 6 and j and j["code"] == "refused" and c0.get("door") == "slot" and "run --accept-one-way=slot" in j["error"]
              and set(c0) >= {"target", "from", "to", "effect", "door", "note"},
              "boot %s: dry run refused (door slot, the run command named, the change's from / to / effect shown)" % ch, out[:300])
            rc, out, err, j = s.ag("try", "env:" + ch, "--json")
            C(rc == 6 and j["code"] == "refused" and s.get("env.txt") == env0 and not s.exists("etc/omci-ng/agent/open.json"),
              "boot %s: try refused, nothing written, no journal" % ch, out[:300])
            argv = ["fw_setenv", name] + ([val] if val else [])
            rc, out, err, j = s.ag("run", "--json", "--", *argv)
            C(rc == 3 and j and j.get("needs") == ["--accept-one-way=slot"], "boot %s: run -- fw_setenv needs the slot door "
              "(the same table)" % ch, out[:300])
        rc, out, err, j = s.ag("try", "env:committed_image=1", "--accept-one-way=slot", "--json")
        C(rc == 2 and j["code"] == "usage" and s.get("env.txt") == env0, "try has no slot door to pass (rc 2)", out[:300])
        rc, out, err, j = s.ag("try", "env:foo=1", "--accept-one-way=uboot", "--json")
        C(rc == 2 and j["code"] == "usage", "try has no uboot door to pass (rc 2)", out[:300])
        for ch in PLAIN_ENV:
            rc, out, err, j = s.ag("run", "--json", "--", "/w/usr/sbin/fw_setenv", *ch.split("=", 1))
            C(rc == 0, "run -- fw_setenv %s: no door (an ordinary variable)" % ch, out[:300])
        s.put("env.txt", env0)
        old = s.get("env.txt")
        rc, out, err, j = s.ag("try", "env:goi_config=%s-new" % CANARY["goi"], "--json")
        C(rc == 3 and "goi_config" in j["error"] and s.get("env.txt") == old and j["changes"][0]["door"] == "goi_config",
          "goi_config: door goi_config, nothing written, the change shown", out[:300])
        rc, out, err, j = s.ag("try", "env:goi_config=%s-new" % CANARY["goi"], "--accept-one-way=goi_config", "--json")
        e = journal_ok(s)
        C(rc == 0 and e["changes"][0]["old"] == CANARY["goi"] + "-old" and ("goi_config=%s-new" % CANARY["goi"]) in s.get("env.txt"),
          "goi_config: the old value in the journal, then written", out[:300])
        s.ag("revert")
        C(("goi_config=%s-old" % CANARY["goi"]) in s.get("env.txt"), "goi_config: reverted to the stored copy")
        vec = [(["mtd", "write", "/tmp/x", "uboot_env"], {"goi_config"}), (["dd", "if=/tmp/x", "of=/dev/mtd1"], {"goi_config"}),
               (["mtd", "erase", "uboot"], {"uboot"}), (["dd", "if=/tmp/x", "of=/dev/mtd0"], {"uboot"}),
               (["fw_setenv", "bootcmd", "x"], {"slot"}), (["fw_setenv", "goi_config", "x"], {"goi_config"}),
               (["fw_setenv", "-s", "/tmp/f"], {"slot", "goi_config", "wipe"}),
               (["sysupgrade", "/tmp/x.bin"], {"slot"}), (["dd", "if=/tmp/x", "of=/dev/mtd3"], {"slot"}),
               (["omng", "flash_test", "run"], {"slot"}), (["config_onu", "switch"], {"slot"}),
               (["config_onu", "uboot_set", "/tmp/b", "0011aabb"], {"slot"}), (["omng", "unit_env", "rebuild", "--go"], {"goi_config"}),
               (["omng", "unit_env", "reset", "--go", "--other-slot"], {"slot", "wipe"}),
               # (the negatives RUN: echo stands in front of a command the box must never execute)
               (["echo", "omng", "unit_env", "rebuild", "--plan"], set()), (["echo", "omng", "unit_env", "reset", "--plan"], set()),
               (["echo", "config_onu", "factoryreset"], set()), (["echo", "fw_setenv", "ipaddr", "192.168.1.30"], set()),
               (["cat", "/proc/mtd"], set()), (["ls", "/tmp"], set()), (["dd", "if=/dev/mtd1", "of=/tmp/x"], set()),
               # (the follow-up: the overlay wiped = this journal gone, nothing to revert from: door wipe)
               (["firstboot", "-y"], {"wipe"}), (["/sbin/jffs2reset", "-y", "-r"], {"wipe"}), (["jffs2mark", "-y"], {"wipe"}),
               (["echo", "firstboots"], set()),
               # W1037 (W1032 F1-F3): BY EFFECT — every route to a door's effect, whatever its name
               (["echo", "omng", "unit_env", "reset", "--go"], {"wipe"}), (["echo", "omng", "unit_env", "reset", "--go", "--reboot"], {"wipe"}),
               (["fw_setenv", "pp_reset", "1"], {"wipe"}), (["echo", "fw_setenv", "pp_reset", "1"], {"wipe"}),
               (["fw_setenv", "bootdelay", "-1"], {"slot"}), (["sh", "-c", "fw_setenv bootdelay -1"], {"slot"}),
               (["fw_setenv", "bootdelay", "x9"], {"slot"}), (["echo", "fw_setenv", "bootdelay", "5"], set()),
               (["echo", "config_onu", "update"], {"goi_config"}), (["echo", "uci", "set", "gpon.goi.overwrite=1"], {"goi_config"}),
               (["echo", "ubus", "call", "rpc-sys", "factory"], {"wipe"}), (["echo", "ubus", "call", "luci.gpon", "unit_env_reset"], {"wipe"}),
               (["echo", "ubus", "call", "luci.gpon", "unit_env_reset_plan"], set()),
               (["echo", "ubus", "call", "luci.gpon", "slot_switch"], {"slot"}), (["echo", "omng", "flash_map", "copy", "run"], {"slot"}),
               (["echo", "omng", "flash_map", "copy", "plan"], set()), (["echo", "mtd", "erase", "rootfs_data"], {"wipe"}),
               (["echo", "ubus", "call", "luci.gpon", "goi_store"], {"goi_config"}), (["echo", "ubus", "call", "rpc-sys", "upgrade_start"], {"slot"})]
        for argv, want in vec:
            rc, out, err, j = s.ag("run", "--json", "--", *argv)
            if want:
                C(rc == 3 and set(j.get("needs") or []) == {"--accept-one-way=" + d for d in want}, "run door scan: %s -> %s" %
                  (" ".join(argv), sorted(want)), out[:300])
            else:
                C(rc == 0, "run door scan: %s -> none (runs)" % " ".join(argv), out[:300])
        rc, out, err, j = s.ag("run", "--accept-one-way=wipe", "--json", "--", "echo", "firstboot")
        C(rc == 0 and j["doors"] == ["wipe"], "run: the wipe door passed with its acknowledgement", out[:300])
        T = ref_parse(open(getattr(a, "guide", None) or GUIDE).read())
        C(any(l.startswith("door wipe ") and "no revert can undo it" in l for l in T.get("safety", [])) and
          any(l.startswith("door.wipe.run ") and "firstboot" in l for l in T.get("safety", [])),
          "safety topic: the wipe door, why it is one-way, what run looks for")
        rc, out, err, j = s.ag("run", "--accept-one-way=slot", "--json", "--", "echo", "hello")
        C(rc == 0 and j["stdout_tail"] == "hello\n", "run: output captured, recorded")
        # TASKS #670: no slot action in `do` (a slot write is `run` behind the slot door, above)
        rc, out, err, j = s.ag("do", "boot-slot:1", "--json")
        C(rc == 2 and j and j["code"] == "usage" and "unknown action" in j["error"], "do boot-slot: no such action", out[:300])
        rc, out, err, j = s.ag("do", "--json", "reregister", "--accept-one-way=slot")
        C(rc == 2 and j and j["code"] == "usage", "do: takes no door", out[:300])
    finally:
        s.close()


def g_crash(a, C):
    stop_hooks_check(C)
    for stop in ("after-applying", "after-change-1", "after-change-2", "after-trial", "after-reverting"):
        s = Sbx(a)
        try:
            before = (s.uci("gpon.onu.uvlan"), s.uci("gpon.onu.omcc_version"))
            if stop == "after-reverting":
                s.ag("try", "uci:gpon.onu.uvlan=11", "uci:gpon.onu.omcc_version=161", "--i-understand")
                rc, out, err, _ = s.ag("revert", env={"OMNG_AGENT_TEST_STOP": stop})
            else:
                rc, out, err, _ = s.ag("try", "uci:gpon.onu.uvlan=11", "uci:gpon.onu.omcc_version=161", "--i-understand",
                                       env={"OMNG_AGENT_TEST_STOP": stop})
            e = journal_ok(s)
            C(rc == 99 and e is not None, "crash %s: the writer stopped there, a journal left" % stop, "rc=%s %s" % (rc, err[-200:]))
            rc, out, err, _ = s.ag("boot")
            after = (s.uci("gpon.onu.uvlan"), s.uci("gpon.onu.omcc_version"))
            C(rc == 0 and after == before and not s.exists("etc/omci-ng/agent/open.json"),
              "crash %s: boot step A -> the old values, journal closed" % stop, "%s vs %s %s" % (after, before, err[-300:]))
        finally:
            s.close()
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=11")
        e = journal_ok(s)
        e["state"] = "revert-failed"
        s.put("etc/omci-ng/agent/open.json", json.dumps(e))
        s.ag("boot")
        C(s.uci("gpon.onu.uvlan") == "10" and not s.exists("etc/omci-ng/agent/open.json"), "crash: revert-failed resolved by the boot")
    finally:
        s.close()


def timer_until(s, cond, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.5)
    return False


def g_timer(a, C):
    # W945: omcc_version 128 makes omcid exit at its start; procd gives up after 6 starts — the module is off the LAN
    s = Sbx(a)
    try:
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omcc_version=128", "--i-understand", "--json")
        C(rc == 0, "W945: try omcc_version=128", out[:300])
        tp = s.box.spawn("/usr/sbin/omng agent timer", env=s.env(), log=os.path.join(s.w, "timer.log"))
        C(s.box.wait_for("w/var/run/omci-ng/agent.timer.pid", timeout=30), "timer: started (its pid file)")
        s.omcid(False)                      # omcid crash-loops and procd gives up: no omcid; no ubusd in this box either
        time.sleep(2)
        s.uptime(3020)
        time.sleep(2)
        C(s.uci("gpon.onu.omcc_version") == "128", "timer: no revert while omcid has been gone < 30 s")
        s.uptime(3040)
        ok = timer_until(s, lambda: s.uci("gpon.onu.omcc_version") == "160" and not s.exists("etc/omci-ng/agent/open.json"))
        C(ok, "W945: the timer reverted omcc_version with omcid dead and no ubus", s.get("timer.log") or "")
        C("config_onu omcid_restart_process agent" in s.calls() and s.exists("proc/777/comm"), "W945: omcid started again")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(h and h[-1]["by_close"] == "timer" and "omcid" in (h[-1]["why"] or ""), "W945: history says the timer reverted, why")
        C(timer_until(s, lambda: tp.poll() is not None, 20), "timer: it ends when the experiment closes")
    finally:
        s.close()
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=11", "--revert-after", "60")
        tp = s.box.spawn("/usr/sbin/omng agent timer", env=s.env())
        time.sleep(2)
        C(s.uci("gpon.onu.uvlan") == "11", "deadline: kept before it")
        s.box.stop(tp)                      # killed: procd starts it again; the successor reads the journal
        tp = s.box.spawn("/usr/sbin/omng agent timer", env=s.env())
        s.uptime(3061)
        C(timer_until(s, lambda: s.uci("gpon.onu.uvlan") == "10"), "deadline: reverted at it, by a successor of a killed timer")
        # W1002 (W1001 F5): the text says the TIMER closed it (by_close), and who started it
        C(timer_until(s, lambda: not s.exists("etc/omci-ng/agent/open.json")), "deadline: the journal closed")
        rc, out, err, _ = s.ag("history")
        C("E1 experiment reverted by timer: the trial's time ran out without a confirm (started by person; verdict" in out,
          "history (text): reverted by timer, started by person", out[:400])
    finally:
        s.close()
    s = Sbx(a)
    try:
        s.put("proc/101/comm", "monitor\n")
        s.put("var/run/omci-ng/monitor.json", json.dumps({"schema": "omci-ng/1", "tool": "monitor", "pid": 101,
              "monitor": {"ploam": {"state": 5, "previous": 4}}, "uptime_s": 1, "updated_s": 1}))
        s.ag("try", "uci:gpon.onu.uvlan=11", "--revert-after", "120", "--keep-if-held")
        tp = s.box.spawn("/usr/sbin/omng agent timer", env=s.env())
        time.sleep(2)
        s.uptime(3070)                      # O5 throughout, past the settle window
        time.sleep(12)                      # (the verdict is judged every 10 ticks)
        s.uptime(3121)
        ok = timer_until(s, lambda: not s.exists("etc/omci-ng/agent/open.json"))
        C(ok and s.uci("gpon.onu.uvlan") == "11" and s.exists("etc/omci-ng/agent/old/E1.json"), "--keep-if-held: held -> kept "
          "at the deadline")
    finally:
        s.close()
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=11", "--heartbeat", "3")
        tp = s.box.spawn("/usr/sbin/omng agent timer", env=s.env())
        C(s.box.wait_for("w/var/run/omci-ng/agent.timer.pid", timeout=30), "--heartbeat: the timer started")
        time.sleep(2)
        s.uptime(3005)                      # (the heartbeat is on the monotonic clock: the test's uptime — W1037, W1032 F14)
        ok = timer_until(s, lambda: s.uci("gpon.onu.uvlan") == "10", 30)
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(ok and h and "heartbeat" in (h[-1]["why"] or ""), "--heartbeat: reverted when the agent stopped calling")
    finally:
        s.close()


def g_timer_term(a, C):
    """W1002 (W1001 F10): procd's SIGTERM (a person's revert / confirm stops the instance) takes the pid file with the timer.
    One box command: the timer in the background, its pid read from the file, TERM sent, then what is left listed."""
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=11", "--revert-after", "600")
        pf = "/w/var/run/omci-ng/agent.timer.pid"
        r = s.sh("/usr/sbin/omng agent timer & p=$!; i=0; while [ ! -s %s ] && [ $i -lt 60 ]; do sleep 1; i=$((i+1)); done; "
                 "[ -s %s ] && echo have-pid; kill -TERM $(cat %s); wait $p; echo rc=$?; sleep 1; "
                 "[ -e %s ] && echo pid-file-left || echo pid-file-gone" % (pf, pf, pf, pf), timeout=180)
        C("have-pid" in r.stdout and "rc=0" in r.stdout and "pid-file-gone" in r.stdout,
          "timer: SIGTERM ends it with exit 0 and removes its pid file", r.stdout[-300:] + r.stderr[-300:])
        rc, out, err, j = s.ag("status", "--json")
        C(rc == 0 and j["timer"] == "stopped", "timer: status says stopped after it")
    finally:
        s.close()


def g_agentev(a, C):
    """W1002 (W1001 F6, F2): events are stable records — one kind, a fixed time, a started event that stays after the close;
    the report says the experiments are in it only when the logger's last pack holds agent.json"""
    s = Sbx(a)
    try:
        s.put("var/run/omci-ng/events.json", json.dumps({"schema": "omci-ng/1", "tool": "ngd_events", "pid": 1, "ngd_events": {
            "timeline": [], "alarms": [{"mono_ms": 2000000, "source": "optic", "kind": "alarm", "code": 3, "name": "LOS", "set": True}],
            "link": [{"mono_ms": 2100000, "kind": "lan_tca", "port": 0}], "optic_states": []}, "uptime_s": 1, "updated_s": 1}))
        rc, out, err, j = s.ag("events", "--since", "0", "--json")
        lines = [l for l in out.split("\n") if l.startswith("{\"t_ms\"")]
        C(rc == 0 and lines and all(l.count('"kind":') == 1 for l in lines), "events: every event has ONE kind member",
          "\n".join(l for l in lines if l.count('"kind":') != 1)[:300])
        ev = (j or {}).get("events", [])
        C(any(e["kind"] == "alarm" and e.get("type") == "alarm" for e in ev) and
          any(e["kind"] == "link" and e.get("type") == "lan_tca" for e in ev), "events: a ring's own kind is `type`",
          json.dumps(ev)[:300])
        s.ag("try", "uci:gpon.onu.uvlan=11", "--note", "ev test")                  # uptime 3000: started at 3000000
        rc, out, err, j1 = s.ag("events", "--since", "0", "--kinds", "agent", "--json")
        time.sleep(2.2)
        rc2, out2, err2, j2 = s.ag("events", "--since", "0", "--kinds", "agent", "--json")
        e1 = (j1 or {}).get("events", [])
        C(rc == 0 and e1 and e1 == (j2 or {}).get("events"), "events: an agent event is the same on two reads 2 s apart (its "
          "t_ms never moves)", json.dumps(e1)[:200] + " / " + json.dumps((j2 or {}).get("events"))[:200])
        C(len(e1) == 1 and e1[0].get("phase") == "started" and e1[0].get("record") == "experiment" and e1[0]["t_ms"] == 3000000
          and e1[0].get("changes_n") == 1, "events: the open experiment is one `started` event at its start (3000000 ms)",
          json.dumps(e1)[:300])
        cur = j1["cursor"]
        s.uptime(3010)
        s.ag("try", "uci:gpon.onu.tvlan+=3:42", "--join", "E1")
        s.uptime(3020)
        s.ag("revert")
        rc, out, err, j3 = s.ag("events", "--since", cur, "--kinds", "agent", "--json")
        e3 = (j3 or {}).get("events", [])
        C([e.get("phase") for e in e3] == ["joined", "closed"] and e3[0]["t_ms"] == 3010000 and e3[1]["t_ms"] == 3020000 and
          e3[1].get("by_close") == "person" and e3[1].get("outcome") == "reverted" and e3[1].get("changes_n") == 2,
          "events --since the cursor: joined then closed, the started event NOT delivered again", json.dumps(e3)[:400])
        rc, out, err, j4 = s.ag("events", "--since", "0", "--kinds", "agent", "--json")
        e4 = (j4 or {}).get("events", [])
        C([e.get("phase") for e in e4] == ["started", "joined", "closed"] and e4[0] == e1[0], "events: after the close the "
          "started event is still there, unchanged", json.dumps(e4)[:400])
        s.uptime(3030)
        s.ag("run", "--why", "ev", "--", "echo", "hi")
        rc, out, err, j5 = s.ag("events", "--since", "0", "--kinds", "agent", "--json")
        e5 = (j5 or {}).get("events", [])
        C(e5 and e5[-1].get("record") == "run" and e5[-1].get("phase") == "done" and e5[-1]["t_ms"] == 3030000,
          "events: a command is one `done` event at its time", json.dumps(e5[-1:])[:300])
        # the report: "the experiments are in it" only when the logger's last pack holds agent.json (pon_watch.json pack_agent)
        s.put("proc/202/comm", "pon_watch\n")
        s.put("tmp/pon_report.tgz", b"\x1f\x8b")
        for pa, want, code in ((1, "the experiments are in it (agent.json", "in-report"),
                               (0, "the experiments are NOT in it (the logger packed no agent.json", "not-in-report"),
                               (None, "the experiments are NOT in it (this logger does not pack them)", "not-in-report")):
            doc = {"pid": 202, "pack_seq": 3, "pack_up": 2990.0}
            if pa is not None:
                doc["pack_agent"] = pa
            s.put("var/run/pon_watch.json", json.dumps(doc))
            rc, out, err, _ = s.ag("report", "--wait", "0")
            rcj, outj, errj, jr = s.ag("report", "--wait", "0", "--json")
            C(rc == 0 and want in out and "ssh root@MODULE cat /tmp/pon_report.tgz > pon_report.tgz" in out and jr and
              jr.get("experiments") == code and jr.get("experiments_in_report") is (pa == 1),
              "report: pack_agent %s -> %s" % (pa, code), out[:400] + outj[:200])
    finally:
        s.close()
    s = Sbx(a)
    try:
        s.put("proc/202/comm", "pon_watch\n")
        s.put("tmp/pon_report.tgz", b"\x1f\x8b")
        s.put("var/run/pon_watch.json", json.dumps({"pid": 202, "pack_seq": 1, "pack_agent": 0}))
        rc, out, err, _ = s.ag("report", "--wait", "0")
        C(rc == 0 and "no experiment is recorded on this module" in out and "experiments are" not in out,
          "report: nothing recorded -> says so, claims nothing", out[:300])
    finally:
        s.close()


def g_boot(a, C):
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=11")
        s.put("proc/sys/kernel/random/boot_id", BOOT2 + "\n")
        s.uptime(20)
        rc, out, err, _ = s.ag("boot")
        C(rc == 0 and s.uci("gpon.onu.uvlan") == "10" and not s.exists("etc/omci-ng/agent/open.json"),
          "boot: an unannounced reboot reverts before omcid starts")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(h[-1]["by_close"] == "boot" and h[-1]["outcome"] == "reverted", "boot: history says so")
        C("service" not in s.calls() and "omcid_restart" not in s.calls(), "boot: no omcid restart at boot")
    finally:
        s.close()
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=11", "--across-reboot")
        rc, out, err, j = s.ag("do", "reboot", "--i-understand", "--json")
        e = journal_ok(s)
        C(e and e["reboot_announced"] is True and "reboot_unit reboot_unit --why" in s.calls(),
          "do reboot: announced in the journal, the ONE reboot mechanism called", out[:300] + s.calls()[-300:])
        s.put("proc/sys/kernel/random/boot_id", BOOT2 + "\n")
        s.uptime(20)
        s.ag("boot")
        e = journal_ok(s)
        C(e and e["state"] == "trial" and e["boot"] == BOOT2 and s.uci("gpon.onu.uvlan") == "11",
          "boot: an announced reboot keeps the trial for that boot")
        s.put("proc/sys/kernel/random/boot_id", BOOT1 + "\n")
        s.ag("boot")
        C(s.uci("gpon.onu.uvlan") == "10" and not s.exists("etc/omci-ng/agent/open.json"), "boot: the next reboot reverts it")
    finally:
        s.close()


def g_foreign(a, C):
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=20")
        s.ag("confirm")
        s.ag("try", "uci:gpon.onu.uvlan=11")
        # another module: its flash part and its calibration (a configuration archive of it restored here)
        s.put("env.txt", (s.get("env.txt") or "").replace("goi_config=%s-old" % CANARY["goi"], "goi_config=OTHERMODULE"))
        env0, cfg0 = s.get("env.txt"), s.get("etc/config/gpon")
        s.put("sys/kernel/debug/spi-falcon/flash_health/unique_id", "fedcba9876543210\n")     # another module's flash
        rc, out, err, _ = s.ag("boot")
        C(not s.exists("etc/omci-ng/agent/open.json") and not s.exists("etc/omci-ng/agent/old/E1.json") and
          len(os.listdir(os.path.join(s.w, "etc/omci-ng/agent/foreign"))) == 2, "foreign: the open and the kept journal moved aside")
        C(s.get("env.txt") == env0 and s.get("etc/config/gpon") == cfg0, "foreign: never applied (config and env untouched)")
        rc, out, err, j = s.ag("revert", "E1", "--json")
        C(rc == 7, "foreign: its kept experiment cannot be reverted here")
        # W1032 F7 (probe 4): a part with no readable unique ID (kernel patch 918 serves two parts) — the calibration proves the
        # journal this module's, so an unannounced reboot REVERTS it (it was moved aside, the change kept)
        s.put("sys/kernel/debug/spi-falcon/flash_health/unique_id", "zz\n")
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omcc_version=128", "--i-understand", "--json")
        C(rc == 0 and journal_ok(s)["unit"]["uid"] is None and journal_ok(s)["unit"]["calibration"] and not j.get("warning"),
          "F7 no flash ID: the journal stamped with the calibration's fingerprint, no warning", out[:300])
        s.put("proc/sys/kernel/random/boot_id", BOOT2 + "\n")                                # (the boot step runs once per boot)
        s.ag("boot")
        C(s.uci("gpon.onu.omcc_version") == "160" and not s.exists("etc/omci-ng/agent/open.json") and
          len(os.listdir(os.path.join(s.w, "etc/omci-ng/agent/foreign"))) == 2, "F7 no flash ID: the unannounced reboot reverts it")
        # a goi_config trial: the calibration then reads as the journal's own new value — still this module
        rc, out, err, j = s.ag("try", "env:goi_config=%s-trial" % CANARY["goi"], "--accept-one-way=goi_config", "--json")
        s.put("proc/sys/kernel/random/boot_id", BOOT1 + "\n")
        s.ag("boot")
        C(rc == 0 and "goi_config=OTHERMODULE" in s.get("env.txt") and not s.exists("etc/omci-ng/agent/open.json") and
          len(os.listdir(os.path.join(s.w, "etc/omci-ng/agent/foreign"))) == 2, "F7 no flash ID, the calibration's own trial: reverted",
          out[:300])
        # neither a flash ID nor a calibration: fail closed (moved aside), and try SAYS so
        s.put("env.txt", "\n".join(l for l in (s.get("env.txt") or "").splitlines() if not l.startswith("goi_config=")) + "\n")
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=12", "--json")
        C(rc == 0 and "moves this trial aside" in (j.get("warning") or ""), "F7 neither readable: try warns", out[:300])
        s.put("proc/sys/kernel/random/boot_id", BOOT2 + "\n")
        s.ag("boot")
        C(s.uci("gpon.onu.uvlan") == "12" and not s.exists("etc/omci-ng/agent/open.json"), "foreign: neither readable -> moved aside")
    finally:
        s.close()


def g_creds(a, C):
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.ploam_password=%s" % CANARY["ploam"], "uci:gpon.onu.nSerial=%s" % CANARY["serial"],
             "--i-understand")
        e = journal_ok(s)
        C(e and any(c["new"] == CANARY["ploam"] for c in e["changes"]), "creds: the journal holds the value (it must be restorable)")
        s.ag("revert")
        s.ag("try", "env:goi_config=%s-x" % CANARY["goi"], "--accept-one-way=goi_config")
        s.ag("confirm")
        s.ag("try", "uci:gpon.onu.uvlan=11")
        rc, out, err, j = s.ag("status", "--json")
        texts = {"history.jsonl": s.get("etc/omci-ng/agent/history.jsonl") or "", "agent.json": s.get("var/run/omci-ng/agent.json") or "",
                 "status": out}
        rc, out, err, j = s.ag("history", "--json")
        texts["history verb"] = out
        rc, out, err, j = s.ag("events", "--since", "0", "--kinds", "agent", "--json")
        texts["events verb"] = out
        for name, t in texts.items():
            leaks = [k for k, v in CANARY.items() if v in t]
            C(not leaks and t, "creds: no credential value in %s" % name, "%s" % leaks)
        doc = os.path.join(s.w, "var/run/omci-ng/agent.json")
        for mode in ("--strip-personal", "--keep-personal"):
            r = subprocess.run([sys.executable, STATUS_CHECK, "--strip-personal"] + (["--keep-personal"] if mode == "--keep-personal"
                               else []) + ["--tool", "agent", doc], capture_output=True, text=True)
            leaks = [k for k, v in CANARY.items() if v in r.stdout]
            C(r.returncode == 0 and not leaks and '"agent"' in r.stdout, "creds: agent.json stripped %s keeps no credential" % mode,
              r.stdout[-300:] + r.stderr[-300:])
    finally:
        s.close()


def g_rpcd(a, C):
    s = Sbx(a, enabled=False)
    try:
        shutil.copy(getattr(a, "rpcd", None) or os.path.join(AGENT, "rpcd/omci.agent"), os.path.join(s.w, "omci.agent"))
        # (rpcd's request object: args, defer() and reply() — every method defers and replies from uloop when its program exits,
        # W1042 F3; a method that answers at once returns its object)
        prog = ("const uloop = require('uloop'); uloop.init(); const M = loadfile('/w/omci.agent')()['omci.agent']; let out = null; "
                "const DEF = { deferred: true }; const req = { args: json(ARGV[1]), defer: function() { return DEF; }, "
                "reply: function(d) { out = d; uloop.end(); } }; const r = M[ARGV[0]].call(req); "
                "if (r === DEF) uloop.run(); else out = r; print(sprintf('%J\\n', out));")
        def call(m, args):
            r = s.sh("ucode -e %s %s %s" % (shlex.quote(prog), shlex.quote(m), shlex.quote(json.dumps(args))))
            try:
                return json.loads(r.stdout)
            except ValueError:
                return {"_raw": r.stdout + r.stderr}
        p = call("page", {"address": "192.168.1.10"})
        lines = p.get("prompt", "").strip().split("\n")
        C(p.get("enabled") is False and len(lines) <= 6 and "ssh root@192.168.1.10" in p["prompt"] and
          "omng agent help" in p["prompt"] and p.get("guide_path") == "/usr/share/omci-ng/agent/GUIDE.md",
          "rpcd page: the prompt (<= 6 lines, the address), the guide, while off", json.dumps(p)[:500])
        # W1004: the prompt says the reference is an index read by topic, the HTTP door, the report, and switching access off;
        # W1007: never the root password — while off no login at all (the agent's own one appears once access is on)
        pr = p.get("prompt", "")
        C("omng agent help TOPIC" in pr and "http://192.168.1.10/ubus" in pr and "password" not in pr and
          "omng agent try" in pr and "omng agent report" in pr and "switch agent access off" in pr and
          "omng agent issue" in pr and p.get("guide_method") == 'omci.agent help {"args":["--all"]}',
          "rpcd page: the prompt's index-first reading, no root password, report, issue, switch-off", pr)
        r = call("state", {"args": []})
        C(r.get("rc") == 5 and r.get("code") == "off", "rpcd state while off: rc 5", json.dumps(r)[:300])
        # W1002 (W1001 F1): `run` while off is refused as off (its --json now precedes the caller's `--`)
        r = call("run", {"args": ["--", "echo", "x"]})
        C(r.get("rc") == 5 and r.get("code") == "off", "rpcd run while off: rc 5, code off (not 'gave no answer')",
          json.dumps(r)[:300])
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n")
        # W1007: on — the agent's own login made (auth), then the prompt carries user + token on its second line, <= 6 lines
        s.put("etc/config/rpcd", RPCD_CONFIG)
        s.ag("auth")
        tok = (s.get("etc/omci_agent.token") or "").split("\n")[0]
        p = call("page", {"address": "192.168.1.10"})
        pl = p.get("prompt", "").strip().split("\n")
        C(re.fullmatch(r"[0-9a-f]{32}", tok) and len(pl) <= 6 and len(pl) > 1 and 'login user "omci-agent" password "%s"' % tok
          in pl[1] and "root password" not in p["prompt"] and p.get("login", {}).get("ready") is True and
          p["login"].get("user") == "omci-agent" and tok not in json.dumps(p.get("login")),
          "rpcd page (on): the prompt's line 2 = the agent's own login (user + token), <= 6 lines; login{} carries no token",
          json.dumps(p)[:600])
        r = call("get", {"args": ["uci:gpon.onu.uvlan"]})
        C(r.get("ok") and r["values"][0]["value"] == "10", "rpcd get: the CLI's --json answer", json.dumps(r)[:300])
        r = call("get", {"args": ["uci:gpon.onu.uvlan; touch /w/pwned", "$(touch /w/pwned2)"]})
        C(not s.exists("pwned") and not s.exists("pwned2") and r.get("rc") in (2, 6), "rpcd: a caller's shell syntax stays a word",
          json.dumps(r)[:300])
        r = call("get", {"args": "uci:gpon"})
        C(r.get("ok") is False and r.get("code") == "usage", "rpcd: args that are no list refused")
        # W1002 (W1001 F1): a command through the rpcd method gets exactly its argv — no `--json` appended after the `--`
        r = call("run", {"args": ["--why", "rpcd argv", "--", "echo", "one", "two"]})
        C(r.get("ok") and r.get("exit") == 0 and r.get("stdout_tail") == "one two\n", "rpcd run: the command's own argv "
          "(echo one two -> 'one two')", json.dumps(r)[:300])
        r = call("help", {"args": ["safety"]})
        C(r.get("ok") and (r.get("text") or "").startswith("[safety] "), "rpcd help TOPIC: --json before the topic still "
          "answers that topic", json.dumps(r)[:200])
        r = call("try", {"args": ["uci:gpon.onu.uvlan=11"]})
        C(r.get("ok") and r.get("code") == "applied" and s.uci("gpon.onu.uvlan") == "11", "rpcd try: applied over the object")
        p = call("page", {})
        C(p.get("open") and p["open"]["id"] == "E2", "rpcd page: the open experiment", json.dumps(p)[:300])
        acls = json.load(open(os.path.join(AGENT, "rpcd/omci-agent.json")))
        acl, tk = acls["omci-agent"], acls["omci-agent-token"]
        every = set(["help", "status", "state", "events", "trace", "get", "history", "report", "issue", "inspect", "page", "try",
                     "confirm", "revert", "extend", "do", "run"])
        C(set(acl["read"]["ubus"]["omci.agent"]) | set(acl["write"]["ubus"]["omci.agent"]) == every and
          not set(acl["read"]["ubus"]["omci.agent"]) & set(acl["write"]["ubus"]["omci.agent"]),
          "acl: every method in exactly the read or the write group")
        # W1007: the agent's own login's group: the object's methods but page, nothing else (no uci, no file, no other object)
        C(set(tk) == {"description", "read", "write"} and set(tk["read"]) == {"ubus"} and set(tk["write"]) == {"ubus"} and
          set(tk["read"]["ubus"]) == {"omci.agent"} and set(tk["write"]["ubus"]) == {"omci.agent"} and
          set(tk["read"]["ubus"]["omci.agent"]) | set(tk["write"]["ubus"]["omci.agent"]) == every - {"page"},
          "acl omci-agent-token: the omci.agent object only (every method but page)", json.dumps(tk))
    finally:
        s.close()


def g_plan(a, C):
    s = Sbx(a)
    try:
        r = s.box.run("/usr/sbin/omng config_onu boot --plan", env={})
        first = [l for l in r.stdout.splitlines() if l.strip()][:2]
        C(r.returncode == 0 and first and first[0].split()[:3] == ["early", "A", "agent"], "plan: step A first in `early`",
          r.stdout[:300] + r.stderr[:200])
    finally:
        s.close()


# ============================================================================== ref: a fresh reader of the reference (W1004)
def ref_parse(text):
    """a reader that knows ONLY the reference's own conventions (each topic "[name] scope", its L: legend, one record per line):
    -> {topic: [lines]}"""
    topics, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"\[([^\]]+)\] ", line)
        if m:
            cur = topics.setdefault(m.group(1), [])
        elif cur is not None and line.strip() and not line.startswith("L:"):
            cur.append(line)
    return topics


def ref_verb_rcs(topics):
    out, v = {}, None
    for line in topics["verbs"]:
        m = re.match(r"v (\S+) ([rws]) ", line)
        if m:
            v = m.group(1)
            out[v] = {"kind": m.group(2)}
        elif v and line.startswith(" rc "):
            out[v]["rc"] = {int(x) for x in line.split()[1:]}
        elif v and line.startswith(" out "):
            out[v]["out"] = set(re.findall(r"(?:^| |,|\{)([a-z_0-9]+)", line[5:]))
    return out


def ref_key_effect(topics, key):
    for line in topics["keys"]:
        p = line.split()
        if p and p[0] == key:
            return p[1]
    return None


def ref_doc_unit(topic_lines, path, defs_lines=()):
    """a field's unit from a doc topic; a row "PREFIX ->NAME" sends the reader to doc.defs' "NAME.REST" rows"""
    for line in topic_lines:
        p = line.split()
        if p and p[0] == path:
            m = re.search(r" u=(\S+)", line)
            return m.group(1) if m else None
    for line in topic_lines:
        p = line.split()
        if len(p) >= 2 and p[1].startswith("->") and path.startswith(p[0] + "."):
            return ref_doc_unit(defs_lines, p[1][2:] + "." + path[len(p[0]) + 1:])
    return "ABSENT"


def g_ref(a, C):
    """W1004: given ONLY the reference text (as the applet prints it), answer mechanically — each verb's exit codes, 5 random
    options' effect class, 5 random documents' field unit, each reply's members — and compare with the CODE's truth: the exit
    codes agent_ref_check.py derives from the sources (+ two the program SHOWS here: rc 5 while off, rc 2 on a bad option),
    the effect the running program answers for `get key:` (its compiled gpon_keys.h), the schema + its units table read here,
    the members the running verbs reply"""
    import random
    sys.path.insert(0, os.path.join(TOP, "port_scoping/scripts"))
    import agent_ref_check as arc                                    # noqa: E402
    seed = int(os.environ.get("AGENT_REF_SEED", "1004"))
    rnd = random.Random(seed)
    s = Sbx(a, enabled=True)
    off = Sbx(a, enabled=False)
    try:
        rc, idx, err, _ = s.ag("help")
        C(rc == 0 and "Index" in idx, "ref: the index", err[:200])
        names = re.findall(r"^([a-z][\w.]*) \d+ ", idx, re.M)
        docs = [d for d in re.findall(r"(doc\.[a-z_]+)\(\d+\)", idx) if d != "doc.defs"]     # (doc.defs: the shared objects)
        rc, text, err, _ = s.ag("help", "verbs,exit,keys")
        T = ref_parse(text)
        C(rc == 0 and {"verbs", "exit", "keys"} <= set(T) and len(names) >= 10 and len(docs) >= 20,
          "ref: the reader finds topics, verbs, keys and the doc topics in the index", "names=%d docs=%d" % (len(names), len(docs)))
        # (1) every verb's exit codes: the reader's answer == the code's (agent_ref_check, from the sources)
        rv = ref_verb_rcs(T)
        exits = {int(l.split()[0]) for l in T["exit"] if re.match(r"\d+ ", l)}
        ng = os.path.join(TOP, "omci-utils-ng")
        ag = os.path.join(ng, "src/agent")
        cf = {f: arc.c_functions(open(os.path.join(ag, f)).read()) for f in ("agent.c", "ag_state.c", "ag_events.c",
                                                                                "ag_issue.c", "ag_auth.c", "ag_inspect.c")}
        ucf = arc.uc_functions(open(os.path.join(ag, "agent.uc")).read())
        rcs = arc.enum_rc(open(os.path.join(ag, "ag.h")).read())
        for v, x in sorted(rv.items()):
            if x["kind"] == "s":
                continue
            if v in arc.C_VERB_FN:
                f, fn = arc.C_VERB_FN[v]
                want = set().union(*[arc.c_codes(cf[f][n], rcs)[0] for n in arc.closure(cf[f], fn)]) | arc.COMMON["c"]["rc"]
            else:
                want = arc.uc_codes(ucf, arc.closure(ucf, "cmd_" + v))[0] | arc.COMMON["u"]["rc"]
            if v not in ("help", "status"):
                want.add(5)
            C(x.get("rc") == want and x["rc"] <= exits, "ref: verb %s's exit codes from the text == the code's" % v,
              "text %s code %s" % (sorted(x.get("rc", [])), sorted(want)))
            # the program itself: off -> 5, a bad option -> 2, both answered from the text
            if v not in ("help", "status"):
                r5 = off.ag(v, *(["--", "true"] if v == "run" else []))[0]
                C(r5 == 5 and 5 in x["rc"], "ref: verb %s while off exits 5, and the text says it can" % v, "rc=%s" % r5)
            r2 = s.ag(v, "--zzz-not-an-option")[0]
            C(r2 == 2 and 2 in x["rc"], "ref: verb %s with a bad option exits 2, and the text says it can" % v, "rc=%s" % r2)
        # (1b) an option's range read from the text, and the program refusing a value outside it
        m = re.search(r"^ o --wait u:(\d+)-(\d+) ", "\n".join(T["verbs"][T["verbs"].index(next(l for l in T["verbs"] if l.startswith("v events "))):]),
                      re.M)
        hi = int(m.group(2)) if m else None
        C(hi == 25 and s.ag("events", "--wait", str(hi + 1))[0] == 2 and s.ag("events", "--wait", "0")[0] == 0,
          "ref: events --wait's range from the text (0-%s); the program refuses %s, takes 0" % (hi, (hi or 0) + 1))
        # (2) 5 random options: their effect class from the text == gpon_keys.h (read here) == the running program's answer
        h = open(os.path.join(ng, "src/common/gpon_keys.h")).read()
        rows = re.findall(r'\{\s*"([^"]+)",\s*"[^"]+",\s*"([^"]+)",', h[h.index("GPON_KEYS[] = {"):h.index("#define GPON_KEYS_N")])
        for key, eff in rnd.sample(rows, 5):
            ans = ref_key_effect(T, key)
            rc, out, err, j = s.ag("get", "key:" + key, "--json")
            live = ((j or {}).get("values") or [{}])[0].get("value", {}).get("effect")
            C(ans == eff == live, "ref: option %s's effect from the text (%s) == gpon_keys.h (%s) == get key: (%s)" % (key, ans, eff, live))
        # (3) 5 random documents: a field with a unit, from the text == the schema leaf's suffix / its note (read here)
        S = json.load(open(os.path.join(ng, "src/common/status_schema_v1.json")))
        DOC = json.load(open(os.path.join(ng, "src/common/status_schema_v1_doc.json")))
        picked = 0
        for d in rnd.sample(docs, len(docs)):
            tool = d[4:]
            leaves = [p for p in arc.schema_paths(S["tools"][tool], S)]
            truth = {}
            notes = DOC["tools"][tool].get("fields", {})
            for p in leaves:
                spec = arc_leaf(S, S["tools"][tool], p)
                if not isinstance(spec, str) or spec.split("|")[0].rstrip("?") not in ("int", "num", "scalar"):
                    continue
                m_ = re.search(r'(?:\["([^"]+)"\]|([^.\[\]{}"]+))(?:\[\d*\]|\{\})*$', p)
                last = ((m_.group(1) or m_.group(2)) if m_ else p).rsplit(".", 1)[-1]
                u = (notes.get(p) or {}).get("u") or next((v for k, v in DOC["units"].items() if last.endswith("_" + k)), None)
                if u:
                    truth[p] = u
            if not truth:
                continue
            p = rnd.choice(sorted(truth))
            rc, tt, err, _ = s.ag("help", d + ",doc.defs")
            R = ref_parse(tt)
            ans = ref_doc_unit(R.get(d, []), p, R.get("doc.defs", []))
            C(rc == 0 and ans == truth[p], "ref: %s field %s's unit from the text (%s) == the schema's (%s)" % (d, p, ans, truth[p]))
            picked += 1
            if picked == 5:
                break
        C(picked == 5, "ref: 5 documents with a unit-bearing field were found", "picked %d" % picked)
        # (4) every member a verb replies is named by its `out` line (status, state --full, events, history, get, help)
        s.put("var/run/omci-ng/x.json", json.dumps({"schema": "omci-ng/1", "tool": "x", "pid": 1, "uptime_s": 1, "updated_s": 1}))
        for args in (["status"], ["state", "--full"], ["events", "--since", "0"], ["history"], ["get", "doc:x", "uci:gpon.onu.uvlan"],
                     ["help", "exit"]):
            rc, out, err, j = s.ag(*args, "--json")
            if not C(rc == 0 and isinstance(j, dict), "ref: %s --json answers" % args[0], err[:200]):
                continue
            members = set()

            def walk(o):
                if isinstance(o, dict):
                    for k, v in o.items():
                        members.add(k)
                        if k not in ("value", "events", "entries", "history", "open", "key"):   # (their own topics: docs, events, keys)
                            walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)
            walk(j)
            members -= {"ok", "code", "error", "rc"}
            missing = members - rv[args[0]].get("out", set())
            C(not missing, "ref: every member %s replies is in its out line" % args[0], "missing %s" % sorted(missing))
    finally:
        s.close()
        off.close()


def arc_leaf(S, spec, path):
    """the schema spec at a leaf path (the reference's notation)"""
    for part in re.findall(r'\["([^"]+)"\]|([^.\[\]{}"]+)|(\[\d*\]|\{\})', path):
        part = part[0] or part[1] or part[2]
        while isinstance(spec, str) and spec.startswith("$"):
            spec = S["defs"][spec[1:]]
        if part == "{}" or re.match(r"^\[\d*\]$", part):
            spec = spec[1]
        else:
            spec = spec[part]
    while isinstance(spec, str) and spec.startswith("$"):
        spec = S["defs"][spec[1:]]
    return spec



# W1007: rpcd's shipped config (package/system/rpcd/files/rpcd.config) and a fake ubus CLI for the sandbox: `-S call session list`
# prints /w/sessions.jsonl, `call session destroy {…}` logs the call and drops that session
RPCD_CONFIG = """config rpcd
	option socket /var/run/ubus/ubus.sock
	option timeout 30

config login
	option username 'root'
	option password '$p$root'
	list read '*'
	list write '*'
"""
FAKE_UBUS = r"""#!/bin/sh
echo "ubus $*" >> /w/calls.log
[ "$1" = "-S" ] && shift
case "$1 $2 $3" in
"call session list") cat /w/sessions.jsonl 2>/dev/null; exit 0;;
"call session destroy")
	sid=$(echo "$4" | sed 's/.*"ubus_rpc_session":"\([0-9a-fA-F]*\)".*/\1/')
	grep -v "\"$sid\"" /w/sessions.jsonl > /w/sessions.new; mv /w/sessions.new /w/sessions.jsonl; exit 0;;
esac
exit 4
"""
SID_ROOT = "a" * 32
SID_AGENT = "b" * 32


def sessions_line(sid, user):
    return json.dumps({"ubus_rpc_session": sid, "timeout": 300, "expires": 299, "acls": {"ubus": {"omci.agent": ["state"]}},
                       "data": {"username": user}}) + "\n"


def rpcd_logins(text):
    """[(name, {option: value or [list]})] of the login sections of an rpcd config text"""
    out, cur = [], None
    for line in text.splitlines():
        m = re.match(r"\s*config\s+(\S+)(?:\s+'?([^'\s]+)'?)?", line)
        if m:
            cur = {"_type": m.group(1)}
            out.append((m.group(2), cur))
            continue
        m = re.match(r"\s*(option|list)\s+(\S+)\s+'?(.*?)'?\s*$", line)
        if m and cur is not None:
            if m.group(1) == "list":
                cur.setdefault(m.group(2), []).append(m.group(3))
            else:
                cur[m.group(2)] = m.group(3)
    return [(n, d) for n, d in out if d["_type"] == "login"]


def openssl_crypt(token, setting):
    """an independent SHA-512 crypt (OpenSSL's) of the token with the stored hash's salt — what rpcd's crypt() compares"""
    salt = setting.split("$")[2]
    r = subprocess.run(["openssl", "passwd", "-6", "-salt", salt, token], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def g_auth(a, C):
    """W1007: the HTTP door's own login follows the switch (sandbox: the rpcd config file, a fake ubus for the sessions)"""
    s = Sbx(a, enabled=False)
    try:
        s.put("etc/config/rpcd", RPCD_CONFIG)
        s.put("bin/ubus", FAKE_UBUS, 0o755)
        s.put("sessions.jsonl", sessions_line(SID_ROOT, "root") + sessions_line(SID_AGENT, "omci-agent"))
        rc, out, err, j = s.ag("auth", "--json")
        C(rc == 0 and j and j["code"] == "off" and not s.exists("etc/omci_agent.token") and
          not [n for n, d in rpcd_logins(s.get("etc/config/rpcd")) if d.get("username") == "omci-agent"],
          "auth while off: no token, no login", out[:300])
        C("ubus" not in s.calls() and j["sessions_ended"] == 0, "auth while off with nothing to remove: no ubus call (every boot)",
          s.calls()[-200:])
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n")
        # a stale login of the user with an EMPTY password (rpcd accepts any password for it) must go
        s.put("etc/config/rpcd", RPCD_CONFIG + "\nconfig login\n\toption username 'omci-agent'\n\tlist read '*'\n")
        rc, out, err, j = s.ag("auth", "--json")
        tf = s.get("etc/omci_agent.token") or ""
        tok, hsh = (tf.split("\n") + ["", ""])[:2]
        mode = os.stat(os.path.join(s.w, "etc/omci_agent.token")).st_mode & 0o777 if tf else None
        logins = rpcd_logins(s.get("etc/config/rpcd"))
        mine = [d for n, d in logins if d.get("username") == "omci-agent"]
        C(rc == 0 and j and j["code"] == "on" and j["new_token"] is True and re.fullmatch(r"[0-9a-f]{32}", tok) and mode == 0o600,
          "auth on: a 32-hex token (128 bits) in a 0600 file", "%s %r mode=%s" % (out[:200], tok, oct(mode or 0)))
        C(len(mine) == 1 and [n for n, d in logins if d is mine[0]] == ["omci_agent"] and mine[0].get("password") == hsh and
          hsh.startswith("$6$") and mine[0].get("read") == ["omci-agent-token"] and mine[0].get("write") == ["omci-agent-token"] and
          [d.get("username") for n, d in logins] == ["root", "omci-agent"],
          "auth on: ONE login of omci-agent (section omci_agent: the hash, ACL omci-agent-token), the stale empty-password one "
          "gone, root's untouched", s.get("etc/config/rpcd"))
        C(openssl_crypt(tok, hsh) == hsh and tok not in s.get("etc/config/rpcd"),
          "auth on: the stored password is SHA-512 crypt of the token (OpenSSL agrees: rpcd's crypt() accepts it); no clear token "
          "in /etc/config/rpcd")
        C("session destroy" in s.calls() and SID_AGENT in s.calls() and SID_ROOT not in (s.calls().split("session destroy", 1)[1]
          if "session destroy" in s.calls() else SID_ROOT) and SID_ROOT in (s.get("sessions.jsonl") or ""),
          "auth on with a new token: the user's old sessions ended, root's kept", s.calls()[-400:])
        st0 = os.stat(os.path.join(s.w, "etc/config/rpcd"))
        rc, out, err, j = s.ag("auth", "--json")
        st1 = os.stat(os.path.join(s.w, "etc/config/rpcd"))
        C(rc == 0 and j["new_token"] is False and j["changed"] is False and (s.get("etc/omci_agent.token") or "").startswith(tok)
          and st0.st_ino == st1.st_ino and st0.st_mtime_ns == st1.st_mtime_ns,
          "auth on again: nothing changes (same token, rpcd config not rewritten)", out[:200])
        rc, out, err, j = s.ag("status", "--json")
        C(rc == 0 and j["login"] == {"user": "omci-agent", "ready": True, "idle_off_s": 86400, "off_in_s": None} and tok not in out,
          "status: login ready, idle_off 86400 (the default), no token in it", out[:400])
        # a sysupgrade / restored backup brings the rpcd config but not the token file: a new token, the old hash replaced
        os.unlink(os.path.join(s.w, "etc/omci_agent.token"))
        rc, out, err, j = s.ag("status", "--json")
        C(j["login"]["ready"] is False, "status: login not ready once the token file is gone")
        rc, out, err, j = s.ag("auth", "--json")
        tok2 = (s.get("etc/omci_agent.token") or "").split("\n")[0]
        C(rc == 0 and j["new_token"] and tok2 and tok2 != tok and hsh not in s.get("etc/config/rpcd"),
          "auth: a missing token file = a new token, the old hash replaced")
        s.put("sessions.jsonl", sessions_line(SID_ROOT, "root") + sessions_line(SID_AGENT, "omci-agent"))
        s.put("calls.log", "")
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '0'\n")
        rc, out, err, j = s.ag("auth", "--json")
        logins = rpcd_logins(s.get("etc/config/rpcd"))
        C(rc == 0 and j["code"] == "off" and j["sessions_ended"] == 1 and not s.exists("etc/omci_agent.token") and
          [d.get("username") for n, d in logins] == ["root"] and SID_AGENT not in (s.get("sessions.jsonl") or "") and
          SID_ROOT in (s.get("sessions.jsonl") or ""), "auth off: the login and the token removed, its session ended, root's kept",
          out[:300] + s.calls()[-300:])
    finally:
        s.close()


def g_login(a, C):
    """W1007: the login against the IMAGE's real rpcd + ubusd (this tree's ACL + plugin bound over the image's): the token logs in,
    the session reaches omci.agent only, a wrong / empty password is refused; off = the session destroyed and the login refused"""
    acl = getattr(a, "acl", None) or os.path.join(AGENT, "rpcd/omci-agent.json")
    box = ImageBox(a.rootfs, extra_binds=[(a.omng, "/usr/sbin/omng"), (acl, "/usr/share/rpcd/acl.d/omci-agent.json"),
                                          (os.path.join(AGENT, "rpcd/omci.agent"), "/usr/share/rpcd/ucode/omci.agent")],
                   work=a.work)
    try:
        for rel, text in (("etc/config/rpcd", RPCD_CONFIG), ("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n")):
            p = box.p(rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(text)
        os.makedirs(box.p("var/run/ubus"), exist_ok=True)
        acc = ("ubus call session access \"{\\\"ubus_rpc_session\\\":\\\"$SID\\\",\\\"scope\\\":\\\"%s\\\",\\\"object\\\":"
               "\\\"%s\\\",\\\"function\\\":\\\"%s\\\"}\" | jsonfilter -e @.access; ")
        script = (
            "/sbin/ubusd -s /var/run/ubus/ubus.sock & i=0; while [ ! -S /var/run/ubus/ubus.sock ] && [ $i -lt 60 ]; do sleep 1; "
            "i=$((i+1)); done; /sbin/rpcd -s /var/run/ubus/ubus.sock -t 30 & i=0; while ! ubus -t 1 list session >/dev/null 2>&1 "
            "&& [ $i -lt 60 ]; do sleep 1; i=$((i+1)); done; "
            "/usr/sbin/omng agent auth --json; echo \"AUTH1=$?\"; T=$(head -n1 /etc/omci_agent.token); "
            "ubus call session login \"{\\\"username\\\":\\\"omci-agent\\\",\\\"password\\\":\\\"$T\\\"}\" > /tmp/l1; "
            "echo \"LOGIN1=$?\"; SID=$(jsonfilter -i /tmp/l1 -e @.ubus_rpc_session); echo \"SID=$SID\"; "
            "echo \"A_STATE=$(" + (acc % ("ubus", "omci.agent", "state")).rstrip("; ") + ")\"; "
            "echo \"A_TRY=$(" + (acc % ("ubus", "omci.agent", "try")).rstrip("; ") + ")\"; "
            "echo \"A_ISSUE=$(" + (acc % ("ubus", "omci.agent", "issue")).rstrip("; ") + ")\"; "
            "echo \"A_PAGE=$(" + (acc % ("ubus", "omci.agent", "page")).rstrip("; ") + ")\"; "
            "echo \"A_LUCI=$(" + (acc % ("ubus", "luci.gpon", "status")).rstrip("; ") + ")\"; "
            "echo \"A_FILE=$(" + (acc % ("ubus", "file", "exec")).rstrip("; ") + ")\"; "
            "echo \"A_UCI=$(" + (acc % ("uci", "gpon", "write")).rstrip("; ") + ")\"; "
            "ubus call session login '{\"username\":\"omci-agent\",\"password\":\"0123456789abcdef0123456789abcdef\"}' >/dev/null 2>&1; "
            "echo \"BAD=$?\"; ubus call session login '{\"username\":\"omci-agent\",\"password\":\"\"}' >/dev/null 2>&1; "
            "echo \"EMPTY=$?\"; uci set omci_agent.main.enabled=0; uci commit omci_agent; "
            "/usr/sbin/omng agent auth --json; echo \"AUTH2=$?\"; "
            "echo \"LEFT=$(ubus call session list | grep -c omci-agent)\"; "
            "ubus call session login \"{\\\"username\\\":\\\"omci-agent\\\",\\\"password\\\":\\\"$T\\\"}\" >/dev/null 2>&1; "
            "echo \"LOGIN2=$?\"; [ -e /etc/omci_agent.token ] && echo TOKEN_LEFT || echo TOKEN_GONE")
        r = box.run(script, timeout=300)
        o = r.stdout
        kv = dict(l.split("=", 1) for l in o.splitlines() if re.match(r"^[A-Z_0-9]+=", l))
        C(kv.get("AUTH1") == "0" and kv.get("LOGIN1") == "0" and re.fullmatch(r"[0-9a-f]{32}", kv.get("SID", "")),
          "real rpcd: the token logs in as omci-agent", o[-1500:] + r.stderr[-600:])
        C(kv.get("A_STATE") == "true" and kv.get("A_TRY") == "true" and kv.get("A_ISSUE") == "true",
          "real rpcd: the session may call omci.agent's read and write methods", o[-800:])
        C(kv.get("A_PAGE") == "false" and kv.get("A_LUCI") == "false" and kv.get("A_FILE") == "false" and kv.get("A_UCI") == "false",
          "real rpcd: and nothing else (not page, not luci.gpon, not file exec, no uci write)", o[-800:])
        C(kv.get("BAD") not in (None, "0") and kv.get("EMPTY") not in (None, "0"), "real rpcd: a wrong or an empty password refused")
        C(kv.get("AUTH2") == "0" and kv.get("LEFT") == "0" and kv.get("LOGIN2") not in (None, "0") and "TOKEN_GONE" in o,
          "real rpcd: switched off -> the session destroyed, the token refused, the token file gone", o[-800:])
    finally:
        box.close()


def g_rpcdlive(a, C):
    """W1042 F3: RPCD IS NEVER BLOCKED — the image's real ubusd + rpcd with this tree's plugin, ACL, agent.uc and omng: while
    `omci.agent run -- sleep 8` runs (a deferred request), rpcd's own `uci configs` and a second omci.agent call answer at once;
    the run's own answer still comes when it ends (exit 0, not stopped)"""
    acl = getattr(a, "acl", None) or os.path.join(AGENT, "rpcd/omci-agent.json")
    plugin = getattr(a, "rpcd", None) or os.path.join(AGENT, "rpcd/omci.agent")
    binds = [(a.omng, "/usr/sbin/omng"), (acl, "/usr/share/rpcd/acl.d/omci-agent.json"), (plugin, "/usr/share/rpcd/ucode/omci.agent"),
             (a.agent_uc, "/usr/share/omci-ng/agent/agent.uc")]
    for f in a.assist_files:
        if os.path.exists(os.path.join(a.rootfs, "usr/share/omci-ng/assist", os.path.basename(f))):
            binds.append((f, "/usr/share/omci-ng/assist/" + os.path.basename(f)))
    box = ImageBox(a.rootfs, extra_binds=binds, work=a.work)
    try:
        for rel, text in (("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n"),):
            p = box.p(rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(text)
        os.makedirs(box.p("var/run/ubus"), exist_ok=True)
        up = "cut -d' ' -f1 /proc/uptime"
        script = (
            "/sbin/ubusd -s /var/run/ubus/ubus.sock & i=0; while [ ! -S /var/run/ubus/ubus.sock ] && [ $i -lt 60 ]; do sleep 1; "
            "i=$((i+1)); done; /sbin/rpcd -s /var/run/ubus/ubus.sock -t 30 & i=0; while ! ubus -t 1 list omci.agent >/dev/null 2>&1 "
            "&& [ $i -lt 60 ]; do sleep 1; i=$((i+1)); done; "
            "t0=$(%s); ubus -t 60 call omci.agent run '{\"args\":[\"--\",\"sleep\",\"8\"]}' > /tmp/run.out 2>&1 & rp=$!; sleep 2; "
            "t1=$(%s); ubus -t 30 call uci configs > /tmp/uci.out 2>&1; echo \"UCI_RC=$?\"; t2=$(%s); "
            "ubus -t 30 call omci.agent help '{\"args\":[\"exit\"]}' > /tmp/help.out 2>&1; echo \"HELP_RC=$?\"; t3=$(%s); "
            "wait $rp; echo \"RUN_RC=$?\"; t4=$(%s); "
            "echo \"UCI_S=$(awk -v a=$t1 -v b=$t2 'BEGIN{print b-a}')\"; echo \"HELP_S=$(awk -v a=$t2 -v b=$t3 'BEGIN{print b-a}')\"; "
            "echo \"RUN_S=$(awk -v a=$t0 -v b=$t4 'BEGIN{print b-a}')\"; echo RUN_OUT; cat /tmp/run.out"
            % (up, up, up, up, up))
        r = box.run(script, timeout=300)
        o = r.stdout
        kv = dict(l.split("=", 1) for l in o.splitlines() if re.match(r"^[A-Z_]+=", l))
        run_out = o.split("RUN_OUT", 1)[-1]
        try:
            ro = json.loads(run_out)
        except ValueError:
            ro = {}
        C(kv.get("UCI_RC") == "0" and float(kv.get("UCI_S", "99")) < 2.0, "F3 rpcd's own call answers at once while an agent "
          "write runs (it waited up to 25 s)", o[-900:] + r.stderr[-400:])
        C(kv.get("HELP_RC") == "0" and float(kv.get("HELP_S", "99")) < 3.0, "F3 a second omci.agent call answers too (the plugin "
          "defers, it does not wait)", o[-600:])
        C(kv.get("RUN_RC") == "0" and ro.get("code") == "done" and ro.get("exit") == 0 and 7.0 <= float(kv.get("RUN_S", "0")) < 20.0,
          "F3 the run's own answer arrives when it ends (deferred reply: exit 0, about 8 s)", o[-900:])
    finally:
        box.close()


def g_idle(a, C):
    """W1007: idle_off seconds with no agent call switch the API off (the uptime clock; an agent call restarts the count)"""
    s = Sbx(a)
    try:
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n\toption idle_off '60'\n")
        s.put("etc/config/rpcd", RPCD_CONFIG)
        s.ag("auth")
        C(s.exists("etc/omci_agent.token"), "idle: the login is set up first")
        tp = s.box.spawn("/usr/sbin/omng agent idle", env=s.env(), log=os.path.join(s.w, "idle.log"))
        C(s.box.wait_for("w/var/run/omci-ng/agent.idle", timeout=30), "idle: counting (its deadline file)")
        rc, out, err, j = s.ag("status", "--json")
        C(j and j["login"]["off_in_s"] is not None and 0 < j["login"]["off_in_s"] <= 60, "status: login.off_in_s counts down",
          out[:300])
        s.uptime(3040)
        time.sleep(3)
        s.ag("state")                       # an agent call at 3040: the count starts again
        time.sleep(3)
        s.uptime(3080)
        time.sleep(3)
        C(s.uci("omci_agent.main.enabled") == "1" and tp.poll() is None, "idle: an agent call 40 s in restarts the count (still on "
          "at 80 s)")
        s.uptime(3105)
        ok = timer_until(s, lambda: s.uci("omci_agent.main.enabled") == "0" and tp.poll() is not None, 30)
        C(ok and not s.exists("etc/omci_agent.token") and "omci-agent" not in (s.get("etc/config/rpcd") or "") and
          "init reload" in s.calls(), "idle: 60 s without a call -> switched off, the login removed, the service reloaded",
          (s.get("idle.log") or "") + s.calls()[-300:])
    finally:
        s.close()


ASSIST_FAKE = {"version": 1, "stages": [{"id": "light", "state": "ok", "code": "light.ok", "text": "ok"},
                                        {"id": "registration", "state": "ok", "code": "reg.o5", "text": "ok"},
                                        {"id": "services", "state": "warn", "code": "svc.not_delivered", "text": "HWTC12345678"}],
               "findings": [{"id": "F1", "code": "svc.not_delivered", "severity": "warn", "stage": "services",
                             "text": "the serial HWTC12345678", "detail": "CANPW12345", "applied": False}]}


def g_issue(a, C):
    """W1007: `omng agent issue` — the draft's parts, no identity / credential / token in it, the attachment only without consent"""
    s = Sbx(a)
    try:
        s.put("etc/config/rpcd", RPCD_CONFIG)
        s.ag("auth")
        tok = (s.get("etc/omci_agent.token") or "").split("\n")[0]
        s.put("etc/peterpon_release", "PETERPON_NAME=Peter-Pon\nPETERPON_REVISION=r700\nPETERPON_BUILD_DATE=2026-10-30T10:00Z\n")
        s.put("tmp/sysinfo/model", "Huawei MA5671A\n")
        s.put("tmp/sysinfo/board_name", "huawei,ma5671a\n")
        s.put("proc/101/comm", "monitor\n")
        s.put("var/run/omci-ng/monitor.json", json.dumps({"schema": "omci-ng/1", "tool": "monitor", "pid": 101,
              "monitor": {"ploam": {"state": 5, "previous": 4}}, "uptime_s": 1, "updated_s": 1}))
        s.put("var/run/omci-ng/omcid.json", json.dumps({"schema": "omci-ng/1", "tool": "omcid", "pid": 555, "omcid": {
            "olt": {"known": True, "vendor_id": "HWTC", "equipment_id": "MA5800-X7", "version": "V100R021"},
            "mib_state": {"resets": {"olt": 4}}, "reregistrations": {"count": 1},
            "identity": {"presented": {"serial": CANARY["serial"]}}}, "uptime_s": 1, "updated_s": 1}))
        s.put("var/run/omci-ng/service_map.json", json.dumps({"tool": "service_map", "v": 1, "services": [
            {"id": "bp:0x1103", "role": "unicast", "delivered": "yes", "why": "ok"},
            {"id": "bp:0x1104", "role": "multicast", "delivered": "no", "why": "the OLT set up no multicast subscriber"},
            {"id": "bp:0x1105", "role": "unicast", "delivered": "no", "why": "other UNI", "absent_uni": True}],
            "conflicts": [{"rule": "R4", "text": "uvlan 10 conflicts with the OLT's rule"}]}))
        s.put("usr/bin/omci_assist", "#!/bin/sh\ncat <<'EOF'\n%s\nEOF\n" % json.dumps(ASSIST_FAKE), 0o755)
        # experiments: a credential change (hidden), an identity option, a plain one, a run with a secret in its words, a note
        s.ag("try", "uci:gpon.onu.ploam_password=%s" % CANARY["ploam"], "--i-understand", "--note", "pw %s" % CANARY["lpwd"])
        s.ag("revert")
        s.ag("try", "uci:gpon.onu.vendor_id=ZZVN", "uci:gpon.onu.omcc_version=128", "--i-understand")
        s.ag("revert")
        s.ag("run", "--why", "check", "--", "echo", CANARY["loid"])
        s.put("proc/202/comm", "pon_watch\n")
        s.put("var/run/pon_watch.json", json.dumps({"pid": 202, "pack_seq": 3, "pack_up": 2990.0, "personal": 0, "pack_agent": 1}))
        s.put("tmp/pon_report.tgz", "x" * 1234)
        rc, out, err, j = s.ag("issue", "--symptom", "No IPTV since r699\nit worked before", "--wait", "0", "--json")
        body = (j or {}).get("body", "")
        C(rc == 0 and j and j["code"] == "issue" and j["labels"] == ["bug"] and j["title"] == "No IPTV since r699 (r700)",
          "issue --json: code issue, title from the symptom's first line + the revision, label bug", out[:400])
        for part, why in (("No IPTV since r699\nit worked before", "the owner's words"), ("Peter-Pon r700", "firmware"),
                          ("Huawei MA5671A (board huawei,ma5671a)", "module"), ("PLOAM state O5", "line"),
                          ("OLT MIB resets since omcid started: 4", "MIB resets"),
                          ("vendor HWTC, equipment MA5800-X7, version V100R021", "the OLT as omcid read it"),
                          ("services warn (svc.not_delivered)", "assistant stages"), ("svc.not_delivered (warn, services)", "findings"),
                          ("bp:0x1104 multicast: delivered no — the OLT set up no multicast subscriber", "a service not delivered"),
                          ("2 service(s): 1 delivered, 1 not delivered, 0 unknown (+1 for a UNI", "service counts"),
                          ("a local setting not placed: uvlan 10", "conflicts"),
                          ("uci:gpon.onu.ploam_password: (values left out)", "a credential's values left out"),
                          ("uci:gpon.onu.vendor_id: (values left out)", "an identity option's values left out"),
                          ("uci:gpon.onu.omcc_version: 160 -> 128", "a plain option old -> new"),
                          ("a command (its words are left out)", "a run's words left out"),
                          ("### Still wrong", "still wrong"), ("the OLT reset the MIB 4 times", "still wrong: resets"),
                          ("/tmp/pon_report.tgz (1234 bytes", "the attachment")):
            C(part in body, "issue body: %s" % why, part + " | " + body[:1500])
        leaks = [k for k, v in CANARY.items() if v in out] + (["token"] if tok and tok in out else []) + \
                [x for x in ("ZZVN",) if x in out]
        C(not leaks, "issue: no credential, identity value, note, run word or token in the draft", "%s" % leaks)
        C(j["attach"] and j["attach"]["path"] == "/tmp/pon_report.tgz" and j["attach"]["consent"] is False and
          j["submit"]["url"] is None and "whoever gave you this firmware" in j["submit"]["how"],
          "issue: the no-consent report attached; no issue page set -> send it to whoever gave the firmware", json.dumps(j)[-500:])
        # consent ON: never offered
        s.put("var/run/pon_watch.json", json.dumps({"pid": 202, "pack_seq": 3, "pack_up": 2990.0, "personal": 1}))
        rc, out, err, j = s.ag("issue", "--symptom", "x", "--wait", "0", "--json")
        C(rc == 0 and j["attach"] is None and "personal data" in (j["attach_note"] or "") and "### Attachment\n- none:" in j["body"],
          "issue: a logger with consent to personal data -> no attachment, said why", json.dumps(j)[-400:])
        # an issue page set: its new-issue URL with the template and the title; text mode names it
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n\toption issue_url 'https://github.com/o/r/'\n")
        rc, out, err, j = s.ag("issue", "--symptom", "Add IPv6 & more", "--kind", "feature", "--wait", "0", "--json")
        C(rc == 0 and j["labels"] == ["enhancement"] and j["submit"]["url"] ==
          "https://github.com/o/r/issues/new?template=feature_request.yml&title=Add%20IPv6%20%26%20more%20%28r700%29" and
          j["attach"] is None and "### Connection assistant" not in j["body"] and "### What is wanted" in j["body"],
          "issue --kind feature: the page's new-issue URL (template, title), no assistant part, no attachment", json.dumps(j)[:600])
        rc, out, err, _ = s.ag("issue", "--symptom", "x", "--wait", "0")
        C(rc == 0 and out.startswith("Title: x (r700)\nLabels: bug\n") and "\nNew issue: https://github.com/o/r/issues/new?template="
          "bug_report.yml" in out and "How to send it:" in out, "issue (text): title, labels, the body, the URL, how to send", out[:300])
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '1'\n\toption issue_url 'http://x y'\n")
        rc, out, err, j = s.ag("issue", "--symptom", "x", "--wait", "0", "--json")
        C(rc == 0 and j["submit"]["url"] is None and "not an https://" in j["submit"]["how"], "issue: a bad issue_url is said, no URL")
        rc, out, err, _ = s.ag("issue", "--json")
        C(rc == 2 and "--symptom" in err, "issue: --symptom required (rc 2)")
        rc, out, err, _ = s.ag("issue", "--symptom", "x", "--kind", "wish")
        C(rc == 2, "issue: --kind other than bug|feature rc 2")
    finally:
        s.close()


def g_tokenleak(a, C):
    """W1007: the token never reaches a report, a log line, a status document or a stripped archive — every file the sandbox holds
    after a session (but the token file itself) and every output searched; positive control: the page's prompt DOES carry it"""
    s = Sbx(a)
    try:
        s.put("etc/config/rpcd", RPCD_CONFIG)
        s.put("bin/ubus", FAKE_UBUS, 0o755)
        s.put("sessions.jsonl", "")
        outs = []
        for args in (("auth",), ("auth", "--json"), ("status",), ("status", "--json"), ("state", "--full", "--json"),
                     ("try", "uci:gpon.onu.uvlan=11", "--json"), ("history", "--json"), ("events", "--since", "0", "--json"),
                     ("get", "doc:agent", "--json"), ("revert",), ("issue", "--symptom", "x", "--wait", "0", "--json")):
            rc, out, err, _ = s.ag(*args)
            outs.append(out + err)
        tok = (s.get("etc/omci_agent.token") or "").split("\n")[0]
        shutil.copy(os.path.join(AGENT, "rpcd/omci.agent"), os.path.join(s.w, "omci.agent"))
        prog = ("const uloop = require('uloop'); uloop.init(); const M = loadfile('/w/omci.agent')()['omci.agent']; let out = null; "
                "const DEF = { deferred: true }; const req = { args: {}, defer: function() { return DEF; }, "
                "reply: function(d) { out = d; uloop.end(); } }; const r = M.page.call(req); "
                "if (r === DEF) uloop.run(); else out = r; print(sprintf('%J\\n', out));")
        r = s.sh("ucode -e %s" % shlex.quote(prog))
        C(re.fullmatch(r"[0-9a-f]{32}", tok) and tok in r.stdout, "token leak: positive control — the page's prompt carries it (the "
          "search can find it)", r.stdout[:300] + r.stderr[:300])
        hits = []
        for dp, dn, fn in os.walk(s.w):
            for f in fn:
                p = os.path.join(dp, f)
                if os.path.relpath(p, s.w) == "etc/omci_agent.token" or os.path.islink(p):
                    continue
                try:
                    if tok.encode() in open(p, "rb").read():
                        hits.append(os.path.relpath(p, s.w))
                except OSError:
                    pass
        hits += ["output of %d" % i for i, o in enumerate(outs) if tok in o]
        doc = os.path.join(s.w, "var/run/omci-ng/agent.json")
        for mode in ([], ["--keep-personal"]):
            r = subprocess.run([sys.executable, STATUS_CHECK, "--strip-personal"] + mode + ["--tool", "agent", doc],
                               capture_output=True, text=True)
            if tok in r.stdout:
                hits.append("stripped agent.json %s" % mode)
        C(tok and not hits, "token leak: in no file of the sandbox (status documents, journal, history, configs), no output, no "
          "stripped agent.json", "%s" % hits)
        # the logger's reach (pon_watch.c, read — never a copy): it collects /var/run/omci-ng/*.json, two named /etc/omci-ng files
        # and `uci show` of a fixed package list; the token is outside all three and rpcd / omci_agent are not in the list
        src = open(PON_WATCH_C, errors="replace").read() if os.path.exists(PON_WATCH_C) else ""
        m = re.search(r'"uci show \(([^)]*)\)', src)
        C(src and m and "rpcd" not in m.group(1).split() and "omci_agent" not in m.group(1).split() and "omci_agent.token" not in src
          and "/etc/omci_agent" not in src, "token leak: pon_watch.c's uci show list has no rpcd / omci_agent, and it names no "
          "token file", m.group(1) if m else "no uci show list found")
    finally:
        s.close()



NET_CFG = """config interface 'loopback'
	option device 'lo'
	option proto 'static'
	option ipaddr '127.0.0.1'

config interface 'lct'
	option device 'lct0'
	option proto 'static'
	option ipaddr '192.168.1.10'

config interface 'host'
	option device 'host'
	option proto 'dhcp'
"""
FW_CFG = """config defaults
	option input 'REJECT'
	option output 'ACCEPT'
	option forward 'REJECT'

config zone
	option name 'lan'
	list network 'lct'
	option input 'ACCEPT'
	option output 'ACCEPT'
	option forward 'ACCEPT'

config zone
	option name 'wan'
	list network 'host'
	option input 'REJECT'
	option output 'ACCEPT'
	option forward 'REJECT'
"""


# W1037 (W1032 F13): fw4's ruleset for FW_CFG — the shape its templates render (ruleset.uc: input with the loopback accept, the ct
# state vmap, the syn-flood jump, the zone jumps by device, handle_reject; input_<zone> -> <verdict>_from_<zone>)
FW4_RULESET = """table inet fw4 {
	chain input {
		type filter hook input priority filter; policy drop;
		iif "lo" accept comment "!fw4: Accept traffic from loopback"
		ct state vmap { established : accept, related : accept } comment "!fw4: Handle inbound flows"
		tcp flags & (fin | syn | rst | ack) == syn jump syn_flood comment "!fw4: Rate limit TCP syn packets"
		iifname "lct0" jump input_lan comment "!fw4: Handle lan IPv4/IPv6 input traffic"
		iifname "host" jump input_wan comment "!fw4: Handle wan IPv4/IPv6 input traffic"
		jump handle_reject
	}
	chain handle_reject {
		meta l4proto tcp reject with tcp reset comment "!fw4: Reject TCP traffic"
		reject comment "!fw4: Reject any other traffic"
	}
	chain syn_flood {
		limit rate 25/second burst 50 packets return comment "!fw4: Accept SYN packets below rate-limit"
		drop comment "!fw4: Drop excess packets"
	}
	chain input_lan {
		jump accept_from_lan
	}
	chain input_wan {
		meta nfproto ipv4 udp dport 68 counter accept comment "!fw4: Allow-DHCP-Renew"
		icmp type echo-request counter accept comment "!fw4: Allow-Ping"
		@WAN@
		jump reject_from_wan
	}
	chain accept_from_lan {
		iifname "lct0" counter accept comment "!fw4: accept lan IPv4/IPv6 traffic"
	}
	chain reject_from_wan {
		iifname "host" counter jump handle_reject comment "!fw4: reject wan IPv4/IPv6 traffic"
	}
}
"""
FAKE_NFT = """#!/bin/sh
[ "$*" = "-j list ruleset" ] || { echo "nft: unexpected arguments $*" >&2; exit 2; }
[ -f /w/nft.json ] || { echo "Error: cannot open netlink socket" >&2; exit 1; }
cat /w/nft.json
"""


def nft_json(script):
    """the KERNEL's own listing of a ruleset: loaded into this host's nftables in a private network namespace (unshare -rn) and
    listed by nft as JSON — what the module's `nft -j list ruleset` prints (libnftables' JSON). BoxBroken when the host cannot"""
    fd, path = tempfile.mkstemp(suffix=".nft")
    with os.fdopen(fd, "w") as f:
        f.write(script)
    try:
        r = subprocess.run(["unshare", "-rn", "sh", "-c", 'nft -f "$1" && nft -j list ruleset', "sh", path], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise BoxBroken("reach: this host cannot list a ruleset in a private network namespace (%s)" % e)
    finally:
        os.unlink(path)
    if r.returncode != 0 or not r.stdout.startswith('{"nftables"'):
        raise BoxBroken("reach: nft in unshare -rn failed: %s" % (r.stderr or r.stdout)[-300:])
    return r.stdout


# W1042 F4: the IMAGE's real fw4 ruleset, as gate 2ku renders it (gate_fw_zones.run_box: the image's board_detect, config_generate,
# uci-defaults and fw4 under qemu with a netifd stand-in and the image's kernel version in /proc/version — without one fw4 drops
# zone wan), for its `fresh` configuration; then the same configuration with a firewall rule committed and NOT loaded (live = the
# first ruleset)
FW4_REAL_EXTRA = r"""load fresh; fresh_state; snap agent_live
uci -q batch <<-EOC
	add firewall rule
	set firewall.@rule[-1].name='agent-test-ssh-wan'
	set firewall.@rule[-1].src='wan'
	set firewall.@rule[-1].proto='tcp'
	set firewall.@rule[-1].dest_port='22'
	set firewall.@rule[-1].target='ACCEPT'
	commit firewall
EOC
cp /etc/config/firewall $O/agent_live/firewall.committed
"""


def fw4_real(a):
    """-> the agent_live case of gate_fw_zones.run_box: {rules.nft, network, firewall, firewall.committed, ...}"""
    sys.path.insert(0, os.path.join(big(), "port_scoping/scripts"))
    import gate_fw_zones as G
    try:
        obs = G.run_box(a.rootfs, a.omng, G.OWRT, extra=FW4_REAL_EXTRA)
    except G.Broken as e:
        raise BoxBroken("reach: gate_fw_zones could not render the image's fw4 ruleset: %s" % e)
    d = obs.get("agent_live") or {}
    if d.get("fw4.rc", "1").strip() != "0" or "jump input_wan" not in d.get("rules.nft", ""):
        raise BoxBroken("reach: the image's fw4 rendered no zone wan: %s" % d.get("fw4.err", "")[-300:])
    return d


def g_reach(a, C):
    """W1007 item 4 + W1037 (W1032 F13): `omng agent status` says where the API is reachable from — off the LIVE firewall (the
    kernel's ruleset, nft -j list ruleset: the user's decision), on the configuration model's interfaces; the configuration
    model only when the live ruleset cannot be read (said so); a configuration that differs from the live ruleset is said"""
    s = Sbx(a)
    try:
        rc, out, err, j = s.ag("status", "--json")
        rc2, txt, _, _ = s.ag("status")
        C(rc == 0 and j and j.get("reach", "x") is None and "API reachable from: unknown (the network configuration cannot be "
          "read)" in txt, "reach: no network configuration -> null / unknown", out[:300] + txt[:300])
        s.put("etc/config/network", NET_CFG)
        s.put("etc/config/firewall", FW_CFG)
        s.put("etc/rc.d/S19firewall", "")
        # no live ruleset readable: the configuration's model, SAID to be the configuration's
        rc, out, err, j = s.ag("status", "--json")
        rc2, txt, _, _ = s.ag("status")
        r = (j or {}).get("reach") or {}
        ifs = {i["interface"]: i for i in r.get("interfaces", [])}
        C(rc == 0 and r.get("source") == "configuration" and r.get("firewall") == "on" and
          r.get("reachable_from") == "reachable from: lct (lan zone) only" and ifs.get("lct", {}).get("ssh") == "open" and
          ifs.get("host", {}).get("http") == "closed" and "\nAPI reachable from: lct (lan zone) only — from the firewall "
          "configuration: the live firewall cannot be read\n" in txt, "reach: the live firewall unreadable -> the configuration's "
          "model, said so", out[:600] + txt[:400])
        s.put("usr/sbin/nft", FAKE_NFT, 0o755)
        cases = [
            ("live", FW4_RULESET.replace("@WAN@", ""), "on", "reachable from: lct (lan zone) only",
             {"lct": ("lan", "open", "open"), "host": ("wan", "closed", "closed")}, False),
            ("not loaded (an empty ruleset)", "", "not-loaded", "reachable from: every interface (no firewall is loaded: the kernel "
             "filters no input)", {"lct": ("", "open", "open"), "host": ("", "open", "open")}, True),
            ("a change not loaded (live accepts ssh on wan)", FW4_RULESET.replace("@WAN@", "tcp dport 22 counter accept"), "on",
             None, {"lct": ("lan", "open", "open"), "host": ("wan", "open", "closed")}, True),
            ("a conditional accept", FW4_RULESET.replace("@WAN@", "ip saddr 10.0.0.0/8 tcp dport { 22, 443 } accept"), "on", None,
             {"host": ("wan", "some sources", "closed")}, True),
            ("another table's input filter (policy drop)", FW4_RULESET.replace("@WAN@", "") + "table ip filter {\n\tchain INPUT {\n"
             "\t\ttype filter hook input priority 0; policy drop;\n\t}\n}\n", "on", "reachable from: no interface (ssh and the web "
             "interface are closed on every one)", {"lct": ("", "closed", "closed")}, True),
        ]
        for name, script, fw, text, want, differs in cases:
            s.put("nft.json", nft_json(script))
            rc, out, err, j = s.ag("status", "--json")
            r = (j or {}).get("reach") or {}
            ifs = {i["interface"]: i for i in r.get("interfaces", [])}
            ok = (rc == 0 and r.get("source") == "live" and r.get("firewall") == fw and r.get("configuration_differs") is differs
                  and (text is None or r.get("reachable_from") == text))
            for ifc, (zone, ssh, http) in want.items():
                e = ifs.get(ifc, {})
                ok = ok and e.get("ssh") == ssh and e.get("http") == http and (zone == "" or e.get("zone") == zone)
            C(ok, "reach (live): %s" % name, json.dumps(r)[:700])
            if name.startswith("a change not loaded"):
                rc2, txt, _, _ = s.ag("status")
                C("the firewall configuration differs: it applies at the firewall's next reload" in txt, "reach (live, text): a "
                  "configuration that differs is said", txt[:400])
        # W1042 F4: the IMAGE's real ruleset (fw4's own rules for zone wan: MLD and ICMPv6 behind `icmpv6 type . icmpv6 code`
        # concatenations and `ip6 saddr fe80::/10` — the spare's status claimed host / host6 accepted ssh from some sources)
        real = fw4_real(a)
        s.put("etc/config/network", real["network"])
        s.put("etc/config/firewall", real["firewall"])
        s.put("nft.json", nft_json(real["rules.nft"]))
        rc, out, err, j = s.ag("status", "--json")
        r = (j or {}).get("reach") or {}
        ifs = {i["interface"]: i for i in r.get("interfaces", [])}
        C(rc == 0 and r.get("source") == "live" and r.get("firewall") == "on" and r.get("configuration_differs") is False and
          r.get("reachable_from") == "reachable from: lct (lan zone) only" and {"lct", "host", "host6"} <= set(ifs) and
          all(ifs["lct"][k] == "open" for k in ("ssh", "http", "https")) and
          all(ifs[i][k] == "closed" for i in ("host", "host6") for k in ("ssh", "http", "https")) and ifs["host"]["zone"] == "wan",
          "F4 the image's real fw4 ruleset: lct only, host / host6 closed (zone wan), the configuration agrees", json.dumps(r)[:900])
        s.put("etc/config/firewall", real["firewall.committed"])
        rc, out, err, j = s.ag("status", "--json")
        rc2, txt, _, _ = s.ag("status")
        r = (j or {}).get("reach") or {}
        ifs = {i["interface"]: i for i in r.get("interfaces", [])}
        C(rc == 0 and r.get("configuration_differs") is True and ifs.get("host", {}).get("ssh") == "closed" and
          "the firewall configuration differs" in txt, "F4 a rule committed and not loaded (ssh on wan): live closed, the "
          "configuration differs, said", json.dumps(r)[:600] + txt[:300])
        os.unlink(os.path.join(s.w, "nft.json"))
        os.unlink(os.path.join(s.w, "etc/rc.d/S19firewall"))
        rc, out, err, j = s.ag("status", "--json")
        C(rc == 0 and j["reach"]["firewall"] == "disabled" and "every interface" in j["reach"]["reachable_from"],
          "reach: the firewall service disabled (no live ruleset) -> every interface, said", out[:400])
    finally:
        s.close()


def g_closer(a, C):
    """W1024 (W1022 95-100): WHO CLOSED an experiment comes from who runs the close, never from a caller's word"""
    s = Sbx(a)
    try:
        for args in (["try", "uci:gpon.onu.uvlan=11", "--by", "timer"], ["confirm", "--by", "timer"], ["revert", "--by", "switch"],
                     ["do", "reregister", "--by", "boot"], ["run", "--by", "timer", "--", "echo", "x"]):
            rc, out, err, j = s.ag(*args, "--json")
            C(rc == 2 and j and j["code"] == "usage" and "--by" in j["error"], "%s --by: refused (no closer is a caller's word)"
              % args[0], out[:300])
        C(not s.exists("etc/omci-ng/agent/open.json") and not s.exists("etc/omci-ng/agent/history.jsonl"),
          "--by refused: nothing opened, nothing recorded")
        rc, out, err, _ = s.ag("boot")                   # this boot's step A (config_onu boot early), before any trial
        C(rc == 0, "boot: the first run in this boot", err[-300:])
        s.ag("try", "uci:gpon.onu.uvlan=11")
        for args in (["close", "revert", "switch"], ["close", "keep", "timer"]):
            rc, out, err, j = s.ag(*args, "--json")
            C(rc == 2 and journal_ok(s), "omng agent %s: no such verb (only the system executes agent.uc's close)" % " ".join(args),
              out[:300])
        rc, out, err, j = s.ag("off", "--json")
        C(rc == 6 and j["code"] == "refused" and journal_ok(s), "off while the API is on: refused, the trial still open", out[:300])
        rc, out, err, _ = s.ag("boot")
        C(rc == 7 and journal_ok(s), "boot a second time in this boot: rc 7, the open trial untouched", err[-300:])
        s.ag("revert")
        rc, out, err, j = s.ag("history", "--json")
        e = j["entries"][-1]
        C(e["by"] == "person" and e["by_close"] == "person", "history: started and closed by person", json.dumps(e)[:300])
        # the switch going off: `omng agent off` (the init's reload) closes it, and the history says the switch did
        s.ag("try", "uci:gpon.onu.uvlan=12")
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '0'\n")
        rc, out, err, j = s.ag("off", "--json")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(rc == 0 and h[-1]["by_close"] == "switch" and s.uci("gpon.onu.uvlan") == "10" and not s.exists("etc/omci-ng/agent/open.json"),
          "off with the switch off: reverted, closed by switch", out[:300] + err[-300:])
        rc, out, err, j = s.ag("revert", "--json")
        C(rc == 5, "revert while off: rc 5 (no bypass word any more)", out[:200])
        init = open(os.path.join(AGENT, "files/omci_agent.init")).read()
        C('"$PROG" agent off' in init and "--by" not in init, "the init's reload runs `omng agent off`, no --by word")
    finally:
        s.close()


SERVICES = {"omcid.sh": {"instances": {"instance1": {"running": True, "pid": 930, "command": ["/usr/sbin/omcid", "-d"]}}},
            "gpon": {}, "omci_ngd": {"instances": {"instance1": {"running": True, "pid": 866, "command": ["/usr/sbin/omci_ngd"]}}},
            "pon_watch": {"instances": {"instance1": {"running": False, "command": ["/usr/sbin/pon_watch"]}}}}
FAKE_UBUS_SVC = r"""#!/bin/sh
echo "ubus $*" >> /w/calls.log
[ "$1" = "-t" ] && shift 2
case "$1 $2 $3" in
"call service list") cat /w/services.json; exit 0;;
esac
exit 4
"""


def g_service(a, C):
    """W1024 (W1022 21-24): service:NAME reads procd's view — a program resolves to its service, an unknown name is an error"""
    s = Sbx(a)
    try:
        s.put("bin/ubus", FAKE_UBUS_SVC, 0o755)
        s.put("services.json", json.dumps(SERVICES))
        for n in ("omcid.sh", "gpon", "omci_ngd", "pon_watch"):
            s.put("etc/init.d/" + n, "#!/bin/sh\n", 0o755)
        rc, out, err, j = s.ag("get", "service:omcid", "service:omcid.sh", "service:gpon", "service:pon_watch", "--json")
        v = {x["target"]: x for x in (j or {}).get("values", [])}
        C(rc == 0 and v["service:omcid"]["ok"] and v["service:omcid"]["value"]["service"] == "omcid.sh" and
          v["service:omcid"]["value"]["state"] == "running" and v["service:omcid"]["value"]["init_script"] is True,
          "get service:omcid: omcid.sh's procd view, running", out[:500])
        C(v["service:omcid.sh"]["value"]["state"] == "running" and v["service:gpon"]["value"]["state"] == "stopped" and
          v["service:pon_watch"]["value"]["state"] == "crash-loop or stopped", "get service: the service names, procd's states",
          json.dumps(v)[:800])
        rc, out, err, j = s.ag("get", "service:nosuchthing", "--json")
        x = (j or {}).get("values", [{}])[0]
        C(rc == 6 and x.get("ok") is False and "no service nosuchthing" in (x.get("error") or "") and "omcid.sh" in x["error"],
          "get service:nosuchthing: an error naming procd's services", out[:400])
        rc, out, err, j = s.ag("try", "service:omcid=stopped", "--dry-run", "--json")
        c0 = (j or {}).get("changes", [{}])[0]
        C(rc == 0 and c0.get("from") == "running" and c0.get("to") == "stopped", "try service:omcid --dry-run: from procd's "
          "running (the same reader)", out[:300])
        rc, out, err, j = s.ag("try", "service:nosuchthing=running", "--json")
        C(rc == 6 and j["code"] == "refused" and "no service nosuchthing" in j["error"], "try service:nosuchthing: refused",
          out[:300])
    finally:
        s.close()


def g_inspect(a, C):
    """W1024 (W1022 13): the guide's reads are READS over the API — inspect runs a read-only program of the table, nothing else"""
    s = Sbx(a)
    try:
        rc, out, err, j = s.ag("inspect", "--json", "--", "omci_assist", "--json")
        C(rc == 0 and j and j["code"] == "inspect" and j["program"] == "omci_assist" and j["argv"][:2] == ["/usr/bin/omci_assist",
          "--json"] and isinstance(j["exit"], int) and "stdout" in j, "inspect -- omci_assist --json: run, its output", out[:400])
        rc, out, err, j = s.ag("inspect", "--json", "--", "vlan_hw", "--gem-max", "8")
        C(rc == 0 and j and j["argv"][:3] == ["/usr/sbin/omng", "vlan_hw", "--gem-max"], "inspect -- vlan_hw: an omng applet",
          out[:300])
        C(not s.exists("etc/omci-ng/agent/history.jsonl") and not s.exists("etc/omci-ng/agent/seq") and
          not s.exists("etc/omci-ng/agent/open.json"), "inspect: no experiment, nothing recorded")
        for argv, what in ((["omci_assist", "apply", "x"], "apply"), (["omci_trace", "--pcap", "/tmp/x"], "--pcap"),
                           (["omci_mib", "--build"], "--build"), (["flash_map", "copy", "run", "--go"], "copy"),
                           (["slot_inspect", "/etc/passwd"], "/etc/passwd"), (["slot_inspect"], "slot_inspect"),
                           (["logread", "-e", "a b"], "a b"), (["us_grant", "--window", "x"], "x"), (["sh", "-c", "id"], "sh")):
            rc, out, err, j = s.ag("inspect", "--json", "--", *argv)
            C(rc == 2 and j and j["code"] == "usage" and what in j["error"], "inspect -- %s: refused, naming %s" % (" ".join(argv), what),
              out[:300])
        rc, out, err, j = s.ag("inspect", "--json", "--", "slot_inspect", "--slot", "1", "/dev/mtd3")
        C(rc == 0 and j["argv"][2:] == ["--slot", "1", "/dev/mtd3"], "inspect -- slot_inspect --slot 1 /dev/mtd3: accepted", out[:300])
        rc, out, err, j = s.ag("inspect", "--json")
        C(rc == 2, "inspect without -- PROGRAM: usage")
        T = ref_parse(open(getattr(a, "guide", None) or GUIDE).read())
        http = "\n".join(T.get("http", []))
        C("inspect" in http and "never run for a read" in http and any(l.startswith("5 omng agent inspect -- omci_assist")
          for l in T.get("start", [])), "reference: the http and start topics read through inspect")
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '0'\n")
        rc, out, err, j = s.ag("inspect", "--json", "--", "omci_assist", "--json")
        C(rc == 5, "inspect while off: rc 5")
    finally:
        s.close()


def mon_put(s, ploam, los):
    s.put("proc/101/comm", "monitor\n")
    s.put("var/run/omci-ng/monitor.json", json.dumps({"schema": "omci-ng/1", "tool": "monitor", "pid": 101, "monitor": {
        "ploam": {"state": ploam, "previous": 0}, "optic": {"los": los}}, "uptime_s": 1, "updated_s": 1}))


# ===================================================================================================================== W1037
# W1032's critical review (r671, R3): each finding turned into permanent checks — one group per finding class
CO_UBOOT_C = os.path.join(NG, "src/config_onu/co_uboot.c")


def door_rows(path=None):
    """agent.uc's door table, as gen_ref reads it (ONE reader of the table outside agent.uc)"""
    sys.path.insert(0, os.path.join(AGENT, "ref"))
    import gen_ref
    return gen_ref.door_table(open(path or os.path.join(AGENT, "agent.uc")).read())


def g_effects(a, C):
    """W1032 F1-F3 (W1037): a door is an EFFECT and holds on every route to it — a negative bootdelay (U-Boot never starts a
    firmware), the reset's marker pp_reset and `unit_env reset --go` (the overlay wiped), the calibration import through
    gpon.goi.* (goi_config written by config_onu) — and the import's trial keeps goi_config's old value, its revert restores it.
    The agent cannot change its own access settings (omci_agent.*)."""
    # the checker's codes the door table names are co_uboot.c's own ERROR findings (a renamed code would make the door vacuous)
    dt = door_rows(getattr(a, "agent_uc", None))
    src = open(CO_UBOOT_C).read()
    codes = [(d["name"], c) for d in dt["doors"] for _v, cs, _w in d["value"] for c in cs]
    C(codes and all(re.search(r'fnd\(out, CU_ERROR, "%s"' % c, src) for _d, c in codes), "effects: every checker finding the door "
      "table names is an ERROR finding co_uboot.c cu_validate emits", "%s" % codes)
    s = Sbx(a)
    try:
        s.put("env.txt", BOOT_ENV + "goi_config=%s-old\nnSerial=HWTC12345678\n" % CANARY["goi"])
        env0 = s.get("env.txt")
        # F1: a negative / malformed bootdelay = what boots (U-Boot never starts the firmware by itself): never a trial
        for v in ("-1", "-5", "x9", "-"):
            for dry in (True, False):
                rc, out, err, j = s.ag("try", "env:bootdelay=" + v, *(["--dry-run"] if dry else []), "--json")
                c0 = (j or {}).get("changes", [{}])[0]
                C(rc == 6 and j["code"] == "refused" and c0.get("door") == "slot" and "run --accept-one-way=slot" in j["error"] and
                  s.get("env.txt") == env0 and not s.exists("etc/omci-ng/agent/open.json"),
                  "F1 try env:bootdelay=%s%s: door slot, refused, nothing written" % (v, " --dry-run" if dry else ""), out[:300])
            rc, out, err, j = s.ag("run", "--json", "--", "fw_setenv", "bootdelay", v)
            C(rc == 3 and j["needs"] == ["--accept-one-way=slot"], "F1 run -- fw_setenv bootdelay %s: needs the slot door" % v, out[:300])
        # a checker that cannot judge the value: the door (unknown is never safe); deleting bootdelay (U-Boot's default) is a trial
        s.put("uboot_policy", "bootdelay broken\n")
        rc, out, err, j = s.ag("try", "env:bootdelay=5", "--dry-run", "--json")
        C(rc == 6 and (j or {}).get("changes", [{}])[0].get("door") == "slot" and "could not judge" in j["error"],
          "F1 a checker that cannot judge bootdelay=5: door slot", out[:300])
        s.put("uboot_policy", "")
        rc, out, err, j = s.ag("try", "env:bootdelay=", "--dry-run", "--json")
        C(rc == 0 and j["changes"][0]["door"] is None, "F1 try env:bootdelay= (unset: U-Boot's default delay): a trial", out[:300])
        # F2: the reset's marker and the reset itself = the wipe door, whatever the route
        rc, out, err, j = s.ag("try", "env:pp_reset=0", "--json")
        C(rc == 6 and j["changes"][0]["door"] == "wipe" and "run --accept-one-way=wipe" in j["error"] and s.get("env.txt") == env0,
          "F2 try env:pp_reset=0: door wipe, refused, nothing written", out[:300])
        s.put("usr/bin/ue_stub", "#!/bin/sh\necho \"ue_stub $*\" >> /w/calls.log\n", 0o755)
        for extra in ([], ["--reboot"]):
            rc, out, err, j = s.ag("run", "--json", "--", "/w/usr/bin/ue_stub", "unit_env", "reset", "--go", *extra)
            C(rc == 3 and j["needs"] == ["--accept-one-way=wipe"], "F2 run -- unit_env reset --go %s: needs the wipe door" %
              " ".join(extra), out[:300])
        C("ue_stub" not in s.calls(), "F2 nothing of the reset ran without the acknowledgement")
        # F3: the calibration import through uci — the door, the old goi_config kept as a derived change, its revert restores it
        s.put("etc/config/gpon", GPON_CONFIG + "\nconfig gpon 'goi'\n")
        newgoi = "%s-imported" % CANARY["goi"]
        rc, out, err, j = s.ag("try", "uci:gpon.goi.overwrite=1", "uci:gpon.goi.goivalue=" + newgoi, "--dry-run", "--json")
        tg = {c["target"]: c for c in (j or {}).get("changes", [])}
        C(rc == 0 and j["code"] == "dry-run" and j["needs"] == ["--accept-one-way=goi_config"] and
          tg.get("uci:gpon.goi.overwrite", {}).get("door") == "goi_config" and tg.get("env:goi_config", {}).get("door") == "goi_config"
          and tg["env:goi_config"]["to"] == "(hidden)", "F3 + W1042 8h: the dry run of uci:gpon.goi.* REPORTS the goi_config door "
          "(needs[], rc 0 — it refused, rc 3), goi_config shown as the change its owner makes", out[:500])
        rc, out, err, j = s.ag("try", "uci:gpon.goi.overwrite=1", "uci:gpon.goi.goivalue=" + newgoi, "--json")
        C(rc == 3 and j["code"] == "needs-ack" and j["needs"] == ["--accept-one-way=goi_config"] and
          ("goi_config=%s-old" % CANARY["goi"]) in s.get("env.txt") and s.uci("gpon.goi.overwrite") is None,
          "F3 the real call without the acknowledgement: rc 3, nothing written", out[:300])
        # a calibration change is no re-registration (the OLT reads no goi_config): no attempt spent, not OLT-visible
        rc, out, err, j = s.ag("try", "env:goi_config=%s-new" % CANARY["goi"], "--dry-run", "--json")
        C(rc == 0 and j["needs"] == ["--accept-one-way=goi_config"] and j["costs"]["reregistrations"] == 0 and
          j["changes"][0]["olt_visible"] is False, "a goi_config change costs no re-registration attempt (it counted one)", out[:400])
        # W1042 8h: an import of the value ALREADY in place writes nothing (config_onu's unchanged path) — no door, no derived change
        rc, out, err, j = s.ag("try", "uci:gpon.goi.overwrite=1", "uci:gpon.goi.goivalue=%s-old" % CANARY["goi"], "--dry-run", "--json")
        C(rc == 0 and j["needs"] == [] and all(c["door"] is None for c in j["changes"]) and
          not any(c["target"] == "env:goi_config" for c in j["changes"]), "8h an import of the value in place: no door (nothing "
          "one-way), no derived change", out[:400])
        rc, out, err, j = s.ag("try", "uci:gpon.goi.overwrite=1", "uci:gpon.goi.goivalue=" + newgoi, "--accept-one-way=goi_config",
                               "--json")
        e = journal_ok(s)
        dch = [c for c in (e or {}).get("changes", []) if c["target"] == "env:goi_config"]
        C(rc == 0 and dch and dch[0]["old"] == CANARY["goi"] + "-old" and dch[0]["new"] == newgoi and dch[0].get("derived") is True
          and ("goi_config=%s-old" % CANARY["goi"]) in s.get("env.txt") and "fw_setenv goi_config" not in s.calls(),
          "F3 applied: the journal keeps goi_config's old value, the trial itself writes no goi_config", out[:400])
        # config_onu's import at the Save & Apply (cmd_update_goi): goivalue into the env, both options deleted
        s.sh("/w/usr/sbin/fw_setenv goi_config %s && uci -c /w/etc/config -t /w/tmp/.uci delete gpon.goi.overwrite && "
             "uci -c /w/etc/config -t /w/tmp/.uci delete gpon.goi.goivalue && uci -c /w/etc/config -t /w/tmp/.uci commit gpon" %
             shlex.quote(newgoi))
        rc, out, err, j = s.ag("revert", "--json")
        C(rc == 0 and j["code"] == "reverted" and ("goi_config=%s-old" % CANARY["goi"]) in s.get("env.txt") and
          ("goi_config=%s\n" % newgoi) not in s.get("env.txt"), "F3 the revert restores goi_config (it said restored while the "
          "import had overwritten it)", out[:400] + s.get("env.txt")[-200:])
        # an import left PENDING (a refused one keeps its options): any gpon commit and any run reach it
        s.sh("uci -c /w/etc/config -t /w/tmp/.uci set gpon.goi.overwrite=1 && uci -c /w/etc/config -t /w/tmp/.uci set "
             "gpon.goi.goivalue=%s && uci -c /w/etc/config -t /w/tmp/.uci commit gpon" % shlex.quote(newgoi))
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=11", "--dry-run", "--json")
        C(rc == 0 and j["needs"] == ["--accept-one-way=goi_config"] and any(c["target"] == "env:goi_config" for c in j["changes"]),
          "F3 a pending import: a dry run of another gpon option reports the goi_config door", out[:400])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=11", "--json")
        C(rc == 3 and j["needs"] == ["--accept-one-way=goi_config"] and s.uci("gpon.onu.uvlan") == "10",
          "F3 a pending import: the real call needs the goi_config door", out[:300])
        rc, out, err, j = s.ag("try", "uci:pon_watch.main.collect_personal=0", "--dry-run", "--json")
        C(rc == 0 and j["code"] == "dry-run" and all(c["door"] is None for c in j["changes"]), "F3 a pending import: a change "
          "outside gpon is no door", out[:300])
        rc, out, err, j = s.ag("run", "--json", "--", "echo", "x")
        C(rc == 3 and j["needs"] == ["--accept-one-way=goi_config"], "F3 a pending import: run needs the goi_config door", out[:300])
        s.put("etc/config/gpon", GPON_CONFIG)
        rc, out, err, j = s.ag("run", "--json", "--", "echo", "/w/usr/sbin/config_onu", "update")
        C(rc == 3 and j["needs"] == ["--accept-one-way=goi_config"], "F3 run -- config_onu update: the goi_config door", out[:300])
        # F15 (the user's decision via W1037): the agent cannot change its own access settings
        rc, out, err, j = s.ag("try", "uci:omci_agent.main.idle_off=0", "--json")
        C(rc == 6 and j["code"] == "refused" and "owner" in j["error"] and "idle_off '0'" not in (s.get("etc/config/omci_agent") or ""),
          "F15 try uci:omci_agent.main.idle_off=0: refused, the owner's switch", out[:300])
        for argv in (["uci", "set", "omci_agent.main.idle_off=0"], ["sh", "-c", "echo x >> /etc/config/omci_agent"],
                     ["/etc/init.d/omci_agent", "stop"]):
            rc, out, err, j = s.ag("run", "--json", "--", *argv)
            C(rc == 6 and j["code"] == "refused" and "owner" in j["error"], "F15 run -- %s: refused" % " ".join(argv), out[:300])
    finally:
        s.close()


PE_FAILING = r'''#!/bin/sh
# fw_printenv whose whole-env reads fail at the read numbers listed in /w/pe_fail (one per line), as a read cut by sh()'s
# timeout or a failed fork would: exit 1, no output
E=/w/env.txt
echo "fw_printenv $*" >> /w/calls.log
[ -f $E ] || exit 1
if [ $# -eq 0 ]; then
	n=$(cat /w/pe_n 2>/dev/null || echo 0); n=$((n+1)); echo $n > /w/pe_n
	grep -qx "$n" /w/pe_fail 2>/dev/null && exit 1
	grep -qx "all" /w/pe_fail 2>/dev/null && exit 1
	cat $E; exit 0
fi
for n in "$@"; do
	l=$(grep "^$n=" $E) || { echo "## Error: \"$n\" not defined" >&2; exit 1; }
	echo "$l"
done
'''


def g_envfail(a, C):
    """W1032 F4: a failed env read is UNKNOWN, never "absent" — the run and the try refuse (nothing run, nothing written), the
    revert writes nothing over a value it cannot read; `get env:` says the env cannot be read (not exists false)"""
    s = Sbx(a)
    try:
        env0 = "bootdelay=3\nbootcmd=run flash_flash\ncommitted_image=1\ngoi_config=%s-old\nnSerial=HWTC12345678\n" % CANARY["goi"]
        s.put("env.txt", env0)
        s.put("usr/sbin/fw_printenv", PE_FAILING, 0o755)
        # (probe 5's shape) the 2nd whole-env read of the call fails: before, every variable was saved as created and revert emptied
        # the env; now the run refuses before running
        s.put("pe_n", "0\n")
        s.put("pe_fail", "2\n")
        rc, out, err, j = s.ag("run", "--json", "--", "/w/usr/sbin/fw_setenv", "agent_x", "1")
        C(rc == 6 and j["code"] == "failed" and "cannot be read" in j["error"] and s.get("env.txt") == env0 and
          not s.exists("etc/omci-ng/agent/old/E1.json"), "F4 run: the env unreadable before -> nothing run, nothing saved", out[:400])
        s.put("pe_fail", "all\n")
        rc, out, err, j = s.ag("try", "env:ipaddr=10.9.9.9", "--json")
        C(rc == 6 and "cannot be read" in j["error"] and s.get("env.txt") == env0 and not s.exists("etc/omci-ng/agent/open.json"),
          "F4 try env: the env unreadable -> refused, nothing written", out[:300])
        rc, out, err, j = s.ag("try", "env:goi_config=x", "--accept-one-way=goi_config", "--json")
        C(rc == 6 and s.get("env.txt") == env0, "F4 try env:goi_config (acknowledged): the env unreadable -> refused", out[:300])
        rc, out, err, j = s.ag("get", "env:nSerial", "--json")
        v0 = (j or {}).get("values", [{}])[0]
        C(v0.get("ok") is False and "cannot be read" in (v0.get("error") or ""), "F4 get env:NAME: unreadable is an error, never "
          "exists false", out[:300])
        # the revert of a kept run while the env cannot be read: revert-failed, nothing written (the env is NOT emptied)
        s.put("pe_fail", "")
        rc, out, err, j = s.ag("run", "--json", "--", "/w/usr/sbin/fw_setenv", "agent_x", "1")
        eid = (j or {}).get("id")
        C(rc == 0 and j["saved"] == ["env:agent_x"], "F4 run (env readable): only what it changed is saved", out[:300])
        env1 = s.get("env.txt")
        s.put("pe_fail", "all\n")
        rc, out, err, j = s.ag("revert", eid or "E1", "--json")
        C(rc == 6 and j["code"] == "revert-failed" and s.get("env.txt") == env1, "F4 revert with the env unreadable: revert-failed, "
          "nothing written", out[:300])
        s.put("pe_fail", "")
        rc, out, err, j = s.ag("revert", eid or "E1", "--json")
        C(rc == 0 and j["code"] == "reverted" and sorted(s.get("env.txt").splitlines()) == sorted(env0.splitlines()),
          "F4 revert once readable: agent_x removed, every other variable kept", out[:300] + s.get("env.txt"))
    finally:
        s.close()


def g_door(a, C):
    """W1032 F5: the HTTP door's time — a write verb through --argv-file still running after the door's wait answers rc 8 code
    running and goes on to its end (record, saved values, lock released); a signal never ends a write verb half-done (probe 3:
    a `try` killed while fw_setenv runs left `applying`, no timer, the lock held)"""
    s = Sbx(a)
    try:
        # (one box command: the door's child must outlive the answer — the box's PID namespace ends with the command)
        s.put("argv", "run\0--json\0--timeout\0" + "30\0--\0sh\0-c\0sleep 6; echo written > /w/marker\0")
        cmd = ("t0=$(date +%s); /usr/sbin/omng agent --argv-file /w/argv </dev/null >/w/out 2>/dev/null; echo rc=$? > /w/rc; "
               "echo took=$(( $(date +%s) - t0 )) >> /w/rc; i=0; while [ ! -s /w/etc/omci-ng/agent/history.jsonl ] && [ $i -lt 40 ]; "
               "do sleep 1; i=$((i+1)); done; sleep 1; ls -d /w/var/run/omci-ng/assist.lock 2>/dev/null && echo LOCK-LEFT")
        r = s.sh(cmd, env={"OMNG_AGENT_DOOR_MS": "2000"}, timeout=180)
        rcl = s.get("rc") or ""
        jo = json.loads(s.get("out") or "{}") if (s.get("out") or "").strip().startswith("{") else {}
        took = int(re.search(r"took=(\d+)", rcl).group(1)) if re.search(r"took=(\d+)", rcl) else 99
        C("rc=8" in rcl and jo.get("code") == "running" and jo.get("rc") == 8 and took <= 4, "F5 the door: a write still running "
          "after its wait answers rc 8 running at once", rcl + (s.get("out") or "")[:300])
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(s.get("marker") == "written\n" and h and h[-1]["kind"] == "run" and h[-1]["rc"] == 0 and "LOCK-LEFT" not in r.stdout,
          "F5 the door: the command went on to its end, its record written, the lock released", r.stdout[-300:])
        # a `try` signalled (TERM) while its fw_setenv runs: it finishes — trial, timer started, lock released
        s.put("usr/sbin/fw_setenv", FAKE_FW_SETENV.replace("E=/w/env.txt\n", "E=/w/env.txt\nsleep 4\n", 1), 0o755)
        s.put("calls.log", "")
        r = s.sh("/usr/sbin/omng agent try env:ipaddr=10.9.9.9 --json >/w/try.out 2>&1 & p=$!; sleep 2; kill -TERM $p; "
                 "kill -HUP $p; wait $p; echo rc=$?; ls -d /w/var/run/omci-ng/assist.lock 2>/dev/null && echo LOCK-LEFT", timeout=180)
        e = journal_ok(s)
        C(e and e["state"] == "trial" and "init start" in s.calls() and "ipaddr=10.9.9.9" in s.get("env.txt") and
          "LOCK-LEFT" not in r.stdout and "rc=0" in r.stdout, "F5 try signalled mid-write: it finished (trial, the timer started, "
          "the lock released)", r.stdout[-300:] + json.dumps(e or {})[:200])
        s.ag("revert")
        # the plugin reads busybox timeout's kill as a timeout (rc 143; coreutils' 124 never came)
        src = open(getattr(a, "rpcd", None) or os.path.join(AGENT, "rpcd/omci.agent")).read()
        C(re.search(r"stopped = rc == 143", src) is not None, "F5 the plugin: rc 143 (busybox timeout's SIGTERM) = code timeout")
    finally:
        s.close()


def g_join(a, C):
    """W1032 F6 (probe 6): a --join whose change fails leaves the trial WITH its timer — the timer does not stop at the join's
    `applying`, and the failure path starts it again"""
    s = Sbx(a)
    try:
        s.put("usr/sbin/fw_setenv", FAKE_FW_SETENV.replace("E=/w/env.txt\n", 'E=/w/env.txt\nsleep 4\n[ "$1" = agent_bad ] && exit 1\n', 1),
              0o755)
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omcc_version=128", "--json")
        C(rc == 0 and j["id"] == "E1", "F6 E1 on trial", out[:200])
        s.put("calls.log", "")
        cmd = ("cd /; /usr/sbin/omng agent timer & tp=$!; sleep 3; echo timer-alive-before: $(kill -0 $tp && echo yes); "
               "/usr/sbin/omng agent try --join E1 env:agent_bad=1 --json > /w/join.out 2>&1; echo join-rc: $?; sleep 3; "
               "echo timer-alive-after: $(kill -0 $tp 2>/dev/null && echo yes || echo no)")
        r = s.sh(cmd, timeout=180)
        e = journal_ok(s)
        calls = s.calls().splitlines()
        starts_after = [i for i, l in enumerate(calls) if l == "init start"]
        stops = [i for i, l in enumerate(calls) if l == "init stop timer"]
        C("join-rc: 6" in r.stdout and e and e["state"] == "trial" and "timer-alive-after: yes" in r.stdout and
          (not stops or (starts_after and starts_after[-1] > stops[-1])), "F6 the failed join: E1 still on trial, its timer running",
          r.stdout[-300:] + " | " + " / ".join(calls[-8:]))
        C(bool(starts_after), "F6 the failed join's path starts the timer (every write of `trial` is followed by its start)",
          " / ".join(calls[-8:]))
    finally:
        s.close()


def g_privacy(a, C):
    """W1032 F8: a person's free text (revert --why, do --why) never reaches a field kept without consent, the issue draft or a
    log line: it joins the record's note (personal)"""
    s = Sbx(a)
    try:
        s.put("usr/bin/logger", "#!/bin/sh\necho \"logger $*\" >> /w/calls.log\n", 0o755)
        secret = "PLOAMSECRET77 rejected"
        s.ag("try", "uci:gpon.onu.uvlan=11", "--note", "start note")
        rc, out, err, j = s.ag("revert", "--why", secret, "--json")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(rc == 0 and h and h[-1]["why"] is None and secret in (h[-1]["note"] or "") and "start note" in h[-1]["note"],
          "F8 revert --why: the text joins the note, why stays the system's", json.dumps(h[-1:])[:300])
        s.ag("run", "--why", secret, "--", "echo", "x")
        s.ag("do", "reboot", "--why", secret, "--i-understand")
        C(secret not in s.calls(), "F8 no log line and no reboot record carries the text", s.calls()[-400:])
        doc = os.path.join(s.w, "var/run/omci-ng/agent.json")
        r = subprocess.run([sys.executable, STATUS_CHECK, "--strip-personal", "--tool", "agent", doc], capture_output=True, text=True)
        C(r.returncode == 0 and secret not in r.stdout and '"agent"' in r.stdout, "F8 agent.json stripped without consent: no text",
          r.stdout[-300:] + r.stderr[-200:])
        s.put("proc/202/comm", "pon_watch\n")
        s.put("var/run/pon_watch.json", json.dumps({"pid": 202, "pack_seq": 1, "pack_agent": 1, "personal": 0}))
        s.put("tmp/pon_report.tgz", b"\x1f\x8b")
        s.put("usr/bin/omci_assist", "#!/bin/sh\ncat <<'EOF'\n%s\nEOF\n" % json.dumps(ASSIST_FAKE), 0o755)
        rc, out, err, j = s.ag("issue", "--symptom", "no service", "--wait", "0", "--json")
        C(rc == 0 and secret not in out and "reverted" in out, "F8 the issue draft: no text", out[:300])
    finally:
        s.close()


def g_runlock(a, C):
    """W1032 F9: run takes the shared lock — a concurrent write answers busy, the lock is kept fresh while a long command runs (the
    60-s stale rule would otherwise hand it to the next caller) and released at its end, two runs at once never share an id, and
    the revert timer waits for a run (a busy close is no failed revert: it never gives up on one)"""
    s = Sbx(a)
    try:
        lock = os.path.join(s.w, "var/run/omci-ng/assist.lock")
        tp = s.box.spawn("/usr/sbin/omng agent run --json --timeout 120 -- sh -c 'while [ ! -e /w/go ]; do sleep 1; done; echo one' "
                         "> /w/r1.out 2>&1", env=s.env())
        C(timer_until(s, lambda: os.path.isdir(lock), 30), "F9 run holds the shared lock while its command runs")
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=11", "--json")
        C(rc == 4 and j["code"] == "busy" and s.uci("gpon.onu.uvlan") == "10", "F9 a try while a run holds the lock: busy (rc 4)",
          out[:300])
        if os.path.isdir(lock):
            os.utime(lock, (946684800, 946684800))                   # as if held 26 years: the stale rule would take it over
        C(timer_until(s, lambda: os.path.isdir(lock) and os.stat(lock).st_mtime > 1600000000, 25), "F9 the lock kept fresh "
          "while the command runs")
        s.put("go", "")
        C(timer_until(s, lambda: tp.poll() is not None, 60) and not os.path.isdir(lock) and
          (s.jget("r1.out") or {}).get("stdout_tail") == "one\n", "F9 at the command's end: its answer, the lock released",
          (s.get("r1.out") or "")[:300])
        os.unlink(os.path.join(s.w, "go"))
        r = s.sh("/usr/sbin/omng agent run --json -- sh -c 'sleep 2; echo two' > /w/r2.out 2>&1 & p=$!; "
                 "/usr/sbin/omng agent run --json -- echo three > /w/r3.out 2>&1; echo r3=$?; wait $p; echo r2=$?", timeout=180)
        ids = [(s.jget(f) or {}).get("id") for f in ("r1.out", "r2.out", "r3.out")]
        h = [json.loads(x)["id"] for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(None not in ids and len(set(ids)) == 3 and sorted(h) == sorted(ids), "F9 two runs at once: their own ids, one history line "
          "each", "%s %s %s" % (ids, h, r.stdout))
        # the timer and a run: the trial's deadline passes while a run holds the lock — the timer waits, never gives up
        s.ag("try", "uci:gpon.onu.uvlan=11", "--revert-after", "10", "--json")
        rp = s.box.spawn("/usr/sbin/omng agent run --json --timeout 120 -- sh -c 'while [ ! -e /w/go ]; do sleep 1; done' "
                         "> /w/r4.out 2>&1", env=s.env())
        C(timer_until(s, lambda: os.path.isdir(lock), 30), "F9 a second long run holds the lock")
        tt = s.box.spawn("/usr/sbin/omng agent timer", env=s.env())
        up = 3011
        for _ in range(4):                                         # four busy closes: the old timer gave up after three
            s.uptime(up)
            time.sleep(7)
            up += 6
        alive = tt.poll() is None
        s.put("go", "")
        timer_until(s, lambda: rp.poll() is not None, 60)
        s.uptime(up + 6)
        ok = timer_until(s, lambda: s.uci("gpon.onu.uvlan") == "10" and not s.exists("etc/omci-ng/agent/open.json"), 40)
        hh = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(alive and ok and hh[-1]["by_close"] == "timer", "F9 the timer waited out four busy closes, then reverted at the lock's "
          "release", "alive=%s ok=%s %s" % (alive, ok, json.dumps(hh[-1:])[:200]))
    finally:
        s.close()


def g_bounds(a, C):
    """W1032 F10-F12: a saved record over old/'s bound stays revertible; agent.json carries every journal entry (not the last
    20) within the logger's 64 KiB; the C readers read a journal of any size (the timer, status, the boot step)"""
    s = Sbx(a)
    try:
        big = "x" * 40000
        U = "uci -c /w/etc/config -t /w/tmp/.uci"
        rc, out, err, j = s.ag("run", "--json", "--", "sh", "-c", "printf 'config t s\\n\\toption o %s\\n' > /w/etc/config/bigpkg && %s "
                               "commit" % (big, U))
        eid = (j or {}).get("id")
        C(rc == 0 and j["revertible"] and s.exists("etc/omci-ng/agent/old/%s.json" % eid), "F10 a run's record over 32 KiB: kept, "
          "revertible (it was pruned the moment it was written)", out[:300])
        rc, out, err, j = s.ag("revert", eid or "E1", "--json")
        C(rc == 0 and not s.exists("etc/config/bigpkg"), "F10 its revert removes the file it created", out[:300])
        # F11: every entry of the journal in agent.json
        lines = "".join(json.dumps({"id": "E%d" % (100 + i), "kind": "run", "by": "person", "outcome": "done", "revertible": False,
                                    "rc": 0, "changes": []}) + "\n" for i in range(30))
        s.put("etc/omci-ng/agent/history.jsonl", lines)
        s.ag("run", "--", "echo", "x")
        d = s.jget("var/run/omci-ng/agent.json")
        C(d and len(d["agent"]["history"]) == 31, "F11 agent.json: all 31 journal entries (it carried 20)",
          "%s" % (len((d or {}).get("agent", {}).get("history", [])),))
        fat = "".join(json.dumps({"id": "E%d" % (200 + i), "kind": "experiment", "by": "person", "outcome": "reverted", "why": "y" * 900,
                                  "revertible": False, "changes": []}) + "\n" for i in range(90))
        s.put("etc/omci-ng/agent/history.1.jsonl", fat)
        s.ag("run", "--", "echo", "y")
        raw = s.get("var/run/omci-ng/agent.json") or ""
        d = json.loads(raw) if raw else {}
        hh = d.get("agent", {}).get("history", [])
        C(len(raw) <= 60 * 1024 and hh and hh[-1]["argv"] == "echo y", "F11 agent.json stays within the logger's bound, the newest "
          "entries kept", "%d bytes, last %s" % (len(raw), hh[-1:] and hh[-1].get("argv")))
        s.put("etc/omci-ng/agent/history.1.jsonl", "")
        # W1042 F5: get doc: reads a document of any size (mib.json is 150 KB on a unit); only a missing one is absent
        big_doc = {"schema": "omci-ng/1", "tool": "mib", "pid": 1, "uptime_s": 1, "updated_s": 1,
                   "mib": {"mes": [{"class": 256 + i, "inst": i, "attrs": "a" * 120} for i in range(1100)]}}
        s.put("var/run/omci-ng/mib.json", json.dumps(big_doc))
        rc, out, err, j = s.ag("get", "doc:mib", "--json")
        v0 = (j or {}).get("values", [{}])[0]
        C(os.path.getsize(os.path.join(s.w, "var/run/omci-ng/mib.json")) > 140000 and v0.get("ok") is True and v0.get("exists") is True
          and len(((v0.get("value") or {}).get("mib") or {}).get("mes", [])) == 1100, "F5 get doc:mib (150 KB): exists, read whole "
          "(it answered exists false)", out[:300])
        os.makedirs(os.path.join(s.w, "var/run/omci-ng/broken.json"), exist_ok=True)
        rc, out, err, j = s.ag("get", "doc:broken", "--json")
        v0 = (j or {}).get("values", [{}])[0]
        C(v0.get("ok") is False and v0.get("exists") is True and "cannot be read" in (v0.get("error") or ""), "F5 an unreadable "
          "document says so, never absent", out[:300])
        s.put("var/run/omci-ng/huge.json", "{\"x\":\"%s\"}" % ("z" * (1100 * 1024)))
        rc, out, err, j = s.ag("get", "doc:huge", "--json")
        v0 = (j or {}).get("values", [{}])[0]
        C(v0.get("ok") is False and "larger than 1 MiB" in (v0.get("error") or ""), "F5 a document over 1 MiB: said, never absent",
          out[:300])
        rc, out, err, j = s.ag("get", "doc:nosuch", "--json")
        v0 = (j or {}).get("values", [{}])[0]
        C(v0.get("ok") is True and v0.get("exists") is False, "F5 a missing document: exists false", out[:200])
        # F12: an open journal over 32 KiB — status, the timer and the boot step all read it
        s.put("etc/config/bigopt", "config t 's'\n\toption o '%s'\n" % ("a" * 30000))
        rc, out, err, j = s.ag("try", "uci:bigopt.s.o=" + "b" * 30000, "--json")
        C(rc == 0 and os.path.getsize(os.path.join(s.w, "etc/omci-ng/agent/open.json")) > 32 * 1024, "F12 a trial whose journal is "
          "over 32 KiB", out[:200])
        rc, out, err, j = s.ag("status", "--json")
        C(rc == 0 and (j.get("open") or {}).get("id") == (journal_ok(s) or {}).get("id"), "F12 status reads the big journal",
          out[:300])
        r = s.sh("cd /; /usr/sbin/omng agent timer & tp=$!; sleep 4; echo alive: $(kill -0 $tp 2>/dev/null && echo yes || echo no); "
                 "kill $tp", timeout=120)
        C("alive: yes" in r.stdout, "F12 the timer keeps watching the big journal (it read it as closed and stopped)", r.stdout)
        s.put("proc/sys/kernel/random/boot_id", BOOT2 + "\n")
        s.ag("boot")
        C(not s.exists("etc/omci-ng/agent/open.json") and s.uci("bigopt.s.o") == "a" * 30000 and
          not s.exists("etc/omci-ng/agent/foreign"), "F12 the boot step reverts the big journal (it moved it aside as not JSON)")
    finally:
        s.close()


def g_times(a, C):
    """W1044 O2: a command's / an action's history line carries its REAL start and close, on both clocks (wall s; uptime ms of
    that boot) — they were both stamped at the write, so a run answered `running` over HTTP showed no duration"""
    s = Sbx(a)
    try:
        # (the command moves the test's uptime clock by 10 s while it runs, and takes ~3 s of wall time)
        rc, out, err, j = s.ag("run", "--json", "--", "sh", "-c", "sleep 2; echo '3010.00 100.00' > /w/proc/uptime; sleep 1")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        e = h[-1] if h else {}
        C(rc == 0 and e.get("kind") == "run" and 3 <= e["closed_s"] - e["started_s"] <= 8 and e["started_up_ms"] == 3000000 and
          e["closed_up_ms"] == 3010000 and e["started_boot"] == e["closed_boot"], "run: closed - started = the command's own time "
          "(wall ~3 s, uptime 10 s)", json.dumps(e)[:400])
        s.put("etc/init.d/slowsvc", "#!/bin/sh\nsleep 2; echo '3025.00 100.00' > /w/proc/uptime\n", 0o755)
        rc, out, err, j = s.ag("do", "restart:slowsvc", "--json")
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        e = h[-1] if h else {}
        C(rc == 0 and e.get("action") == "restart:slowsvc" and 2 <= e["closed_s"] - e["started_s"] <= 7 and
          e["started_up_ms"] == 3010000 and e["closed_up_ms"] == 3025000, "do restart: the action's own start and close",
          json.dumps(e)[:400])
    finally:
        s.close()


def g_clock(a, C):
    """W1032 F14: the heartbeat on the monotonic clock — a wall-clock jump (the first NTP sync) does not revert a --heartbeat
    trial; no agent call for S seconds of uptime does"""
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.uvlan=11", "--heartbeat", "30")
        os.utime(os.path.join(s.w, "var/run/omci-ng/agent.beat"), (946684800, 946684800))     # the wall clock jumped ~26 years
        tp = s.box.spawn("/usr/sbin/omng agent timer", env=s.env())
        time.sleep(6)
        C(s.uci("gpon.onu.uvlan") == "11" and s.exists("etc/omci-ng/agent/open.json"), "F14 a wall-clock jump: no heartbeat revert")
        s.uptime(3040)
        ok = timer_until(s, lambda: s.uci("gpon.onu.uvlan") == "10", 30)
        h = [json.loads(x) for x in (s.get("etc/omci-ng/agent/history.jsonl") or "").splitlines() if x]
        C(ok and h and "heartbeat" in (h[-1]["why"] or ""), "F14 40 s of uptime with no agent call: the heartbeat revert")
    finally:
        s.close()


def g_costs(a, C):
    """W1024 (W1022 41): dry-run says what a change costs and whether it can get a verdict; a re-registration the OLT cannot
    see (O1, no light) is not counted"""
    s = Sbx(a)
    try:
        mon_put(s, 1, True)
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omci_loid=X1", "--dry-run", "--json")
        k = (j or {}).get("costs") or {}
        C(rc == 0 and k.get("reregistrations") == 2 and k.get("counted") is False and k.get("verdict") == "not-possible" and
          any("no light" in w for w in k.get("why", [])), "dry-run in O1 without light: 2 re-registrations, not counted, no "
          "verdict possible", out[:500])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omci_loid=X1", "--json")
        s.ag("revert")
        st = s.jget("etc/omci-ng/assistant.state") or {}
        C(rc == 0 and not st.get("attempts"), "a credential trial applied and reverted in O1: no attempt counted",
          json.dumps(st)[:300])
        mon_put(s, 5, False)
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omci_loid=X2", "--dry-run", "--json")
        k = (j or {}).get("costs") or {}
        C(rc == 0 and k.get("counted") is True and k.get("verdict") == "possible", "dry-run in O5: counted, a verdict possible",
          out[:400])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.omci_loid=X2", "--json")
        s.ag("revert")
        st = s.jget("etc/omci-ng/assistant.state") or {}
        C(len(st.get("attempts", [])) == 2, "in O5: the apply and the revert both counted", json.dumps(st)[:300])
        # applied in O1, the line back by the revert: the apply is counted at the close, with the undo
        mon_put(s, 1, True)
        s.ag("try", "uci:gpon.onu.omci_loid=X3", "--i-understand")
        mon_put(s, 5, False)
        s.ag("revert")
        st = s.jget("etc/omci-ng/assistant.state") or {}
        C(len(st.get("attempts", [])) == 4, "applied in O1, reverted in O5: the deferred apply and the undo counted",
          json.dumps(st)[:300])
        rc, out, err, j = s.ag("try", "uci:gpon.onu.uvlan=11", "--dry-run", "--json")
        k = (j or {}).get("costs") or {}
        C(rc == 0 and k.get("reregistrations") == 0 and k.get("counted") is False, "a live change: no re-registration", out[:300])
    finally:
        s.close()


GROUPS = [("read", g_read), ("events", g_events), ("readclears", g_readclears), ("trial", g_trial), ("attempts", g_attempts),
          ("doors", g_doors), ("crash", g_crash), ("timer", g_timer), ("timerterm", g_timer_term), ("agentev", g_agentev),
          ("boot", g_boot), ("foreign", g_foreign),
          ("creds", g_creds), ("rpcd", g_rpcd), ("plan", g_plan), ("ref", g_ref), ("auth", g_auth), ("login", g_login),
          ("idle", g_idle), ("issue", g_issue), ("tokenleak", g_tokenleak), ("reach", g_reach), ("closer", g_closer),
          ("service", g_service), ("inspect", g_inspect), ("costs", g_costs), ("runsave", g_runsave),
          # W1037 (W1032 R3 #1-#13)
          ("effects", g_effects), ("envfail", g_envfail), ("door", g_door), ("join", g_join), ("privacy", g_privacy),
          ("runlock", g_runlock), ("bounds", g_bounds), ("clock", g_clock),
          # W1042 (the r672 spare test): F3 rpcd never blocked
          ("rpcdlive", g_rpcdlive),
          # W1044 O2: a command's real start and close
          ("times", g_times)]

# ===================================================================================================================== mutants
# (file, needle, replacement, the group that must fail)
MUTANTS = [
    # ---- W1024 (W1022's nosy pass): one per finding fixed
    # 1: a boot-selecting variable back as an ordinary trial (the row gone; the boot scripts not followed; the refusal skipped)
    ("agent.uc", "'bootargs', 'committed_image', ", "'bootargs', ", None, "doors"),
    ("agent.uc", "\tif (bs[name])\n\t\treturn { door: 'slot', why: 'a script the boot command runs' };\n", "", None, "doors"),
    ("agent.uc", "\t\t\tif (c.door && !DOORS[c.door].trial)\n\t\t\t\tpush(errors, not_trial(c, r.why));",
     "\t\t\tif (false)\n\t\t\t\tpush(errors, not_trial(c, r.why));", None, "doors"),
    # 11: an ordinary variable (ipaddr) behind a door again
    ("agent.uc", "\t\tenv: [ 'goi_config' ],", "\t\tenv: [ 'goi_config', 'ipaddr' ],", None, "doors"),
    # the overlay wipe back without its door
    ("agent.uc", "\t\t\t[ '(^|[ /])(firstboot|jffs2reset|jffs2mark)( |$)',", "\t\t\t[ 'NEVERMATCHES',", None, "doors"),
    # 2: the closer a caller's word again (--by accepted; agent.uc's close reachable through omng agent; off while on; boot twice)
    ("agent.uc", "values: [ 'revert-after', 'heartbeat', 'join', 'note' ] }", "values: [ 'revert-after', 'heartbeat', 'join', 'note', 'by' ] }",
     None, "closer"),
    ("agent.c", "if (!vb || (vb->sys && vb->ucode)) {", "if (!vb || (str_eq(v, \"doc\") && vb->sys)) {", "c", "closer"),
    ("agent.c", "\tif (ag_enabled())\n\t\treturn ag_fail(AG_REFUSED, a.json, \"refused\"", "\tif (0)\n\t\treturn ag_fail(AG_REFUSED, a.json, \"refused\"",
     "c", "closer"),
    ("agent.c", "\tif (!boot_once()) {", "\tif (!boot_once() && 0) {", "c", "closer"),
    # 3: service: a program not resolved to its service; an unknown name read as stopped; a dotted name read as a path
    ("ag_state.c", "\t\t\t\t\t\tif (cmd_is(in, name)) {", "\t\t\t\t\t\tif (cmd_is(in, name) && 0) {", "c", "service"),
    ("ag_state.c", "\tif (!found && !has_init) {\n\t\tstatic char list", "\tif (0) {\n\t\tstatic char list", "c", "service"),
    ("ag_state.c", "bool found = member(r, name, &svc);", "bool found = jv_get(r, name, &svc) || (0 && member(r, name, &svc));", "c",
     "service"),
    # 4: a never-made id and a closed one answered alike
    ("agent.uc", "code: 'no-such-experiment'", "code: 'not-revertible'", None, "trial"),
    # 5: the raw wrapping driver clock back in the events
    ("ag_events.c", '\t\t\t\tif (k.n == 11 && !memcmp(k.p, "\\"driver_ms\\"", 11)) continue;\n', "", "c", "events"),
    # 6: the index copied into a topic fetch again
    ("agent.c", '\tsb_puts(&sb, ",\\"text\\":");\n\tomng_json_strn(&sb, tx.buf, tx.len);',
     '\tsb_puts(&sb, ",\\"topics\\":[],\\"text\\":");\n\tomng_json_strn(&sb, tx.buf, tx.len);', "c", "read"),
    # 7: inspect accepting any word (a write form of a read program)
    ("ag_inspect.c", "static const char *words_ok(const struct ag_read *r, int n, char **w, const char **bad)\n{",
     "static const char *words_ok(const struct ag_read *r, int n, char **w, const char **bad)\n{\n\tif (n >= 0) return NULL;", "c", "inspect"),
    # 8: try not asking the option validator
    ("agent.uc", "\tconst kr = key_refusals(changes);", "\tconst kr = {};", None, "trial"),
    # 9: get key: without the registry's format; the keys topic with a source path again
    ("ag_state.c", 'if (f) { gk_format_text(f, fmt, sizeof fmt); omng_json_str(sb, fmt); } else sb_puts(sb, "null");',
     'if (0 && f) { gk_format_text(f, fmt, sizeof fmt); omng_json_str(sb, fmt); } else sb_puts(sb, "null");', "c", "trial"),
    ("GUIDE.md", "\ngpon.onu.uvlan live omcid DL uvlan", "\ngpon.onu.uvlan live omcid DL uvlan ng/omcid/omcid_config.c", "guide", "read"),
    # 10: a re-registration the OLT cannot see counted; the deferred apply never counted
    # (the rule is fixes.uc's — its own mutants are mutate_assist.py's attempt-*; these are the agent's CALLS of it)
    ("agent.uc", "\tif (F.attempt_apply(P, st, 'agent:' + id, rec))", "\tif (push(st.attempts, { time_s: time(), id: 'agent:' + id, what: 'apply' }) || true)",
     None, "costs"),
    ("agent.uc", "\tif (F.attempt_undo(P, st, 'agent:' + e.id, e))", "\tif (push(st.attempts, { time_s: time(), id: 'agent:' + e.id, what: 'undo' }) || true)",
     None, "costs"),
    ("agent.uc", "\tconst sees = F.olt_sees(line);", "\tconst sees = true;", None, "costs"),
    # (a): run's rail — factoryreset no longer saved; a file not restored; the cancel not kept; a file's text in history
    ("agent.uc", "\t[ 'env', 'config_onu factoryreset',", "\t[ 'none', 'config_onu factoryreset',", None, "runsave"),
    ("agent.uc", "\t\t\tok = write_atomic(ROOT + c.path, v, c.mode ?? 0644);", "\t\t\tok = true;", None, "runsave"),
    ("agent.uc", "\t\tif (sv.cancel && x.rc == 0)", "\t\tif (false)", None, "runsave"),
    ("agent.uc", "\tif (substr('' + target, 0, 5) == 'file:' || length(t) > 120)", "\tif (false)", None, "runsave"),
    # 12: a reply member its reference lacks (the strict reply check) 
    ("agent.uc", "\t\trestarted: r.restarted ?? [], error:", "\t\trestarted: r.restarted ?? [], spare: 1, error:", None, "trial"),
    # 13: the http topic without its codes
    ("GUIDE.md", "\ncodes JSON-RPC error", "\ncodez JSON-RPC error", "guide", "read"),
    # the journal written AFTER the apply (never before it): a crash mid-apply leaves nothing to revert
    ("agent.uc", "if (!jwrite(A.open, e))\n\t\t\treturn { ok: false, code: 'failed', error: 'cannot write the journal '",
     "if (false)\n\t\t\treturn { ok: false, code: 'failed', error: 'cannot write the journal '", None, "crash"),
    ("agent.uc", "\tfor (let i = length(chs) - 1; i >= 0; i--) {", "\tfor (let i = length(chs) - 1; i >= 1; i--) {", None, "trial"),
    ("agent.uc", "\t\tif (c.door && DOORS[c.door].trial && !accept[c.door])\n\t\t\tneeds[c.door] = true;", "\t\t(c.door);", None,
     "doors"),
    ("agent.uc", "\tif (CRED[target])\n\t\treturn '(hidden)';", "\tif (false)\n\t\treturn '(hidden)';", None, "creds"),
    ("agent.uc", "\t\tif (e.state == 'trial' && e.across_reboot && e.reboot_announced", "\t\tif (e.state == 'trial'", None, "boot"),
    ("agent.c", "if (m != 1) {\n\t\t\tif (m == -1)", "if (m == 0) {\n\t\t\tif (m == -1)", "c", "foreign"),
    ("ag_timer.c", "if (!why && t.deadline >= 0 && now >= (u64)t.deadline) {", "if (0) {", "c", "timer"),
    ("../config_onu/boot/cb_pure.c", '\t{ "A", CB_EARLY, "agent", "agent journal", 0, 0, NULL, 120 },\n', "", "c", "plan"),
    # W993: the report's age back on the wall clock (the file's mtime) — an NTP step after the pack moves it
    ("ag_state.c", 'sb_printf(&sb, "%lld", (long long)(up / 1000u - (u64)pack_up));',
     'sb_printf(&sb, "%lld", (long long)(time(NULL) - st.st_mtime));', "c", "read"),
    # ---- W1002 (W1001 F1-F10): one per defect fixed
    # F1: rpcd's --json back AFTER the caller's words: a `run` command gets it as its last argument
    ("rpcd/omci.agent", "let argv = verb + '\\0--json\\0';\n\tfor (let w in words)\n\t\targv += w + '\\0';\n",
     "let argv = verb + '\\0';\n\tfor (let w in words)\n\t\targv += w + '\\0';\n\targv += '--json\\0';\n", "rpcd", "rpcd"),
    # F2: "the experiments are in it" whatever the logger packed
    ("agent.c", "bool any = entries || open_now, inside = pa == 1;", "bool any = entries || open_now, inside = true;", "c", "agentev"),
    # F3: an option the registry does not know read as `live` again
    ("ag_state.c", 'if (k) omng_json_str(sb, k->effect); else omng_json_str(sb, registry_covers(key) ? "none" : "unknown");',
     'if (k) omng_json_str(sb, k->effect); else omng_json_str(sb, "live");', "c", "read"),
    ("agent.uc", "\t\t\t\tif (c.note)\n\t\t\t\t\tprint('    ' + c.note + '\\n');\n", "", None, "trial"),
    # F5: who STARTED it printed as who closed it
    ("agent.c", "const char *closer = byc[0] ? byc : by;", "const char *closer = by;", "c", "timer"),
    # F6: the agent event's time from the wall clock again (it moves between reads); the ring's kind not renamed; the started
    # event only while the experiment is open
    ("ag_events.c", "s64 t = jv_get_s64(e, ms_key, -1);",
     's64 t = (s64)up - ((s64)time(NULL) - jv_get_s64(e, "started_s", 0)) * 1000;', "c", "agentev"),
    ("ag_events.c", 'if (k.n == 6 && !memcmp(k.p, "\\"kind\\"", 6)) sb_puts(&g_x, "\\"type\\"");',
     'if (0) sb_puts(&g_x, "\\"type\\"");', "c", "agentev"),
    ("ag_events.c", 'if ((x = agent_at(e, "started_up_ms", "started_boot", up, boot8))) {',
     'if (open && (x = agent_at(e, "started_up_ms", "started_boot", up, boot8))) {', "c", "agentev"),
    # F7: the open experiment left out of history
    ("agent.c", 'bool open_shown = od.n && jv_get_str(od, "id", oid, sizeof oid) && (!id || str_eq(oid, id));',
     'bool open_shown = false;', "c", "trial"),
    # F8: the guide's switch-off line gone
    ("GUIDE.md", "uci set omci_agent.main.enabled=0; uci commit omci_agent; /etc/init.d/omci_agent reload",
     "uci set omci_agent.main.enabled=1", "guide", "read"),
    # W1004: a topic's size in the index not the size the applet cuts (the fresh reader budgets on it)
    ("GUIDE.md", "\nsafety ", "\nsafety 1", "guide", "read"),
    # W1004: the parser's range check gone (events --wait 99 accepted)
    ("agent.c", "if (parse_u32_full(v, 10, &x) || x < o->lo || (o->hi && x > o->hi)) {", "if (parse_u32_full(v, 10, &x)) {", "c", "ref"),
    # W1004: the reference's exit topic loses a code (the fresh reader then answers it wrong)
    ("GUIDE.md", "\n4 another action holds the lock\n", "\n", "guide", "ref"),
    # F9: the dry run's side effects not printed
    ("agent.uc", "for (let a in (c.also ?? []))", "for (let a in [])", None, "trial"),
    # F10: a closed trial's verdict left `pending`; the timer's pid file left by a SIGTERM; a document's age gone; HTTP "yes"
    # while off
    ("agent.uc", "return (v == '' || v == 'pending') ? 'undecided' : v;", "return v || 'pending';", None, "trial"),
    ("ag_timer.c", "\t(void)sigaction(SIGTERM, &sa, NULL);\n", "", "c", "timerterm"),
    ("ag_state.c", 'if (upd >= 0 && (u64)upd <= up_s) sb_printf(sb, "%llu", (unsigned long long)(up_s - (u64)upd)); else sb_puts(sb, "null");',
     'if (0 && upd >= 0 && (u64)upd <= up_s) sb_printf(sb, "%llu", (unsigned long long)(up_s - (u64)upd)); else sb_puts(sb, "null");',
     "c", "read"),
    ("agent.c", ': en ? "yes (rpcd object omci.agent)"', ': true ? "yes (rpcd object omci.agent)"', "c", "read"),
    # W1007: the HTTP login — a stale empty-password login of the user kept (rpcd would accept ANY password for it)
    ("ag_auth.c", "if (others && rpcd_drop_others(idx, others, &ch)) {", "if (0) {", "c", "auth"),
    # switching off leaves the user's sessions alive
    ("ag_auth.c", "\tif (r->changed) r->sessions = sessions_kill();\n\treturn AG_OK;\n}", "\treturn AG_OK;\n}", "c", "auth"),
    # the ACL group grants page too (the real rpcd must refuse it)
    ("rpcd/omci-agent.json", '"issue", "inspect" ]', '"issue", "inspect", "page" ]', "acl", "login"),
    # an agent call does not restart the idle count
    ("ag_auth.c", "\t\t\thave = true;\n\t\t\tlast = now;", "\t\t\thave = true;", "c", "idle"),
    # the page's prompt without the login line / with it while the token is not readable
    ("rpcd/omci.agent", "\treturn match(t, /^[0-9a-f]{32}$/) ? t : null;", "\treturn null;", "rpcd", "rpcd"),
    # issue: every option's values shown (an identity option's value reaches the draft)
    ("ag_issue.c", "static bool name_ok(const char *target)\n{", "static bool name_ok(const char *target)\n{\n\tif (target) return true;", "c", "issue"),
    # status: the reachability read from the sandbox's ROOT ignored (the unit's own /etc read instead: absent in the box)
    ("agent.c", 'snprintf(cd, sizeof cd, "%s/etc/config", ag_root());\n\tsnprintf(rd, sizeof rd, "%s/etc/rc.d", ag_root());',
     'snprintf(cd, sizeof cd, "/etc/config");\n\tsnprintf(rd, sizeof rd, "%s/etc/rc.d", ag_root());', "c", "reach"),
    # issue: the consent pack offered for a public page
    ("ag_issue.c", "else if (personal != 0)", "else if (personal < -1)", "c", "issue"),
    # the token reaches status (a status answer is what LuCI, the logs and the agents read)
    ("agent.c", 'sb_printf(&sb, ",\\"ready\\":%s,\\"idle_off_s\\":%u,\\"off_in_s\\":", lv.ready ? "true" : "false", lv.idle_off);',
     'sb_printf(&sb, ",\\"ready\\":%s,\\"idle_off_s\\":%u,\\"off_in_s\\":", lv.ready ? "true" : "false", lv.idle_off); '
     '{ char t_[48], h_[160]; if (ag_token_read(t_, sizeof t_, h_, sizeof h_)) sb_printf(&sb, "\\"%s\\",\\"t\\":", t_); }',
     "c", "tokenleak"),
    # ---- W1037 (W1032 R3 #1-#13): one per fix
    # F1: the checker's verdict on a value no door again; a checker that cannot judge = no door
    ("agent.uc", "\t\t\tif (length(filter(ck.findings, (f) => index(v[1], f.finding) >= 0)))", "\t\t\tif (false)", None, "effects"),
    ("agent.uc", "\t\t\tif (!ck.judged)\n\t\t\t\treturn { door: d, why: 'the boot loader checker could not judge this value' };\n", "",
     None, "effects"),
    # F2: the reset's marker an ordinary variable; unit_env reset --go back to the cancel rail alone
    ("agent.uc", "\t\tenv: [ 'pp_reset' ],", "\t\tenv: [],", None, "effects"),
    ("agent.uc", "\t\t\t[ 'unit_env reset .*--(go|preinit)',", "\t\t\t[ 'NEVERMATCHES',", None, "effects"),
    # F3: the uci routes ignored; the derived goi_config written by the trial itself; a pending import no door for run
    ("agent.uc", "\tfor (let u in uci_routes(changes)) {", "\tfor (let u in []) {", None, "effects"),
    ("agent.uc", "if (same(c.old, c.new) || c.derived) continue;", "if (same(c.old, c.new)) continue;", None, "effects"),
    ("agent.uc", "\tfor (let u in uci_routes(null))\n\t\tif (u.pending) {", "\tfor (let u in [])\n\t\tif (u.pending) {", None, "effects"),
    # F15: the agent's own access settings writable again (try; run)
    ("agent.uc", "\t\t\tif (c.cfg == OWNER_ONLY) {", "\t\t\tif (false) {", None, "effects"),
    ("agent.uc", "\tif (owner_only(words))\n\t\trefuse(6, 'refused', OWNER_SENTENCE);\n", "", None, "effects"),
    # F4: a failed env read taken as an empty env; the revert writing over a value it cannot read; get env: unreadable = absent
    ("agent.uc", "\treturn { ok: r.rc == 0 && n > 0, vars: vars };", "\treturn { ok: true, vars: vars };", None, "envfail"),
    ("agent.uc", "\t\tif (!nv.ok) {", "\t\tif (false) {", None, "envfail"),
    ("ag_state.c", "\tlong n = ag_env_read(g_val, sizeof g_val);\n\tif (n < 0) {", "\tlong n = ag_env_read(g_val, sizeof g_val);\n\tif (n < -1000) {",
     "c", "envfail"),
    # (W1037: a kept record's failed revert deleted the record)
    ("agent.uc", "\tif (outcome == 'revert-failed') {", "\tif (outcome == 'revert-failed' && !from_old) {", None, "envfail"),
    # F5: the door's child gone (the write verb in the door's own process again); the signal handlers gone; rc 143 not a timeout
    ("agent.c", "\tif (g_door) return door_ucode(av, envp, json);", "\tif (0) return door_ucode(av, envp, json);", "c", "door"),
    ("agent.uc", "for (let sg in [ 'TERM', 'HUP', 'INT', 'PIPE' ])", "for (let sg in [])", None, "door"),
    ("rpcd/omci.agent", "const stopped = rc == 143 || rc == 124;", "const stopped = rc == 124;", "rpcd", "door"),
    # F6: the timer stops at a join's `applying` again; the failed join's path without its timer start
    ("ag_timer.c", '!(str_eq(state, "trial") || str_eq(state, "applying") || str_eq(state, "reverting"))', '!str_eq(state, "trial")', "c",
     "join"),
    ("agent.uc", "\t\t\t\t\tjwrite(A.open, e);\n\t\t\t\t\ttimer('start');\n", "\t\t\t\t\tjwrite(A.open, e);\n", None, "join"),
    # F7: the calibration vote ignored; the journal's own goi_config change not recognised; no warning for an unproven journal
    ("agent.c", "\tint cal = vote_calibration(d), chip = vote_chip(d);", "\tint cal = vote_calibration(d) * 0 - 1, chip = vote_chip(d);",
     "c", "foreign"),
    ("agent.c", "\t\t\t\tif (same) return 1;", "\t\t\t\tif (same && 0) return 1;", "c", "foreign"),
    ("agent.uc", "\t\tconst warning = join_warn(at.warning, unproven);", "\t\tconst warning = at.warning;", None, "foreign"),
    # F8: a person's --why back in `why`; the do reboot text carried into the reboot record
    ("agent.uc", "\tconst sys_why = (by == 'person') ? null : why;", "\tconst sys_why = why;", None, "privacy"),
    ("agent.uc", "'the agent API (omng agent do reboot, ' + id + ')'", "'the agent API: ' + (o.why ?? '')", None, "privacy"),
    # F9: run without the lock; the lock not kept fresh; the timer counting a busy close as a failed revert
    ("agent.uc", "\tconst r = locked(() => {\n\t\tconst scan = door_scan(words);", "\tconst r = ((fn) => fn())(() => {\n\t\tconst scan = door_scan(words);",
     None, "runlock"),
    ("agent.uc", "\t\tlock_keeper();\n", "", None, "runlock"),
    ("ag_timer.c", "\t\t\tif (rc == AG_BUSY) {\n\t\t\t\t/* another write holds the lock", "\t\t\tif (0) {\n\t\t\t\t/* another write holds the lock",
     "c", "runlock"),
    # F10: the record just written pruned; F11: the last 20 entries only, no size bound; F12: a 32-KiB journal reader again
    ("agent.uc", "\t\tif (f == keep + '.json')\n\t\t\tcontinue;\n", "", None, "bounds"),
    ("agent.uc", "\tfor (let h in history_lines()) {", "\tfor (let h in slice(history_lines(), -20)) {", None, "bounds"),
    ("agent.uc", "\twhile (length(text) > DOC_MAX && length(hist)) {", "\twhile (false) {", None, "bounds"),
    ("ag_json.c", "(u64)st.st_size >= AG_JV_FILE_MAX", "(u64)st.st_size >= 32768u", "c", "bounds"),
    # F13: the reach off the configuration again (the live ruleset ignored); a conditional accept read as open
    ("agent.c", "\tR.is_live = ag_fw_live(&R.live, &R.loaded) == 0;", "\tR.is_live = false;", "c", "reach"),
    ("ag_fwlive.c", "\t\tif (cond) { p->some = true; return V_CONT; }", "\t\tif (0) { p->some = true; return V_CONT; }", "c", "reach"),
    # ---- W1042 (the r672 spare test)
    # F3: the plugin blocking rpcd again (a wait inside the call); F4: fw4's icmpv6 concatenation read as unknown again; F5: get
    # doc: a read error as absent, a fixed 64 KiB document buffer; 8h: a dry run refusing at the door; an in-place import a door
    ("rpcd/omci.agent", "\tif (started !== true)\n\t\treturn shape ? shape(started) : started;\n\treturn req.defer();",
     "\tif (started !== true)\n\t\treturn shape ? shape(started) : started;\n\tsystem('sleep 6');\n\treturn req.defer();", "rpcd", "rpcdlive"),
    ("ag_fwlive.c", "&& other_l4(proto)) return M_FALSE;\n\t\t\t}", "&& other_l4(proto) && 0) return M_FALSE;\n\t\t\t}", "c", "reach"),
    ("ag_state.c", "\tif (n == -ENOENT) {\n\t\tsb_puts(sb, \",\\\"ok\\\":true,\\\"exists\\\":false",
     "\tif (n < 0) {\n\t\tsb_puts(sb, \",\\\"ok\\\":true,\\\"exists\\\":false", "c", "bounds"),
    ("ag_json.c", "\tif ((u64)st.st_size >= AG_JV_FILE_MAX) return -EFBIG;", "\tif ((u64)st.st_size >= 65536u) return -EFBIG;", "c", "bounds"),
    ("agent.uc", "\t\tif (o.dry_run) {\n\t\t\tconst at = attempts_check(counted, true);", "\t\tif (o.dry_run && !length(p.needs)) {\n\t\t\tconst at = attempts_check(counted, true);",
     None, "effects"),
    ("agent.uc", "\t\t\tif (!pending && writes == null)\n\t\t\t\tcontinue;", "\t\t\tif (false)\n\t\t\t\tcontinue;", None, "effects"),
    # (W1037: the calibration counted as a re-registration again)
    ("agent.uc", "\treturn c.effect == 'reregister' || (!!CRED[c.target] && !HIDDEN_ONLY[c.target]);",
     "\treturn c.effect == 'reregister' || !!CRED[c.target];", None, "effects"),
    # W1044 O2: a command's start stamped at its write again
    ("agent.uc", "started_s: start.s, closed_s: time(), started_up_ms: start.up_ms,", "started_s: time(), closed_s: time(), started_up_ms: uptime_ms(),",
     None, "times"),
    # F14: the heartbeat on the wall clock again
    ("ag_timer.c", "\tif (t->heartbeat_s && now - t->beat_ms >= (u64)t->heartbeat_s * 1000u) return",
     "\tstruct timespec rt_;\n\tclock_gettime(CLOCK_REALTIME, &rt_);\n\tif (t->heartbeat_s && rt_.tv_sec - t->beat_seen.tv_sec >= (time_t)t->heartbeat_s) return",
     "c", "clock"),
]


def stop_hooks_check(C):
    """the crash group's stop points exist in agent.uc (a renamed point would make the crash group vacuous)"""
    src = open(os.path.join(AGENT, "agent.uc")).read()
    for p in ("after-applying", "after-change-1", "after-change-2", "after-trial", "after-reverting"):
        C(("test_stop('%s')" % p) in src or "test_stop('after-change-' + " in src, "stop point %s exists" % p)


def run_groups(a, only):
    C = Checks(a.verbose)
    for name, fn in GROUPS:
        if only and name not in only:
            continue
        C.group = name
        t0 = time.time()
        try:
            fn(a, C)
        except BoxBroken as e:
            print("BROKEN PROBE: %s" % e)
            sys.exit(2)
        except (IndexError, KeyError, TypeError, ValueError, AttributeError, FileNotFoundError) as e:
            # a reply / a file missing what the check reads: that check FAILED (a mutant's broken journal does this)
            if a.verbose:
                import traceback
                traceback.print_exc()
            C(False, "the group's checks ran to the end", "%s: %s" % (type(e).__name__, e))
        if a.verbose:
            print("# %s: %.1f s" % (name, time.time() - t0))
        if not C.groups.get(name):
            print("BROKEN PROBE: group %s ran no check" % name)
            sys.exit(2)
    return C


def build_mutant_omng(a, rel, needle, repl, work):
    tree = os.path.join(work, "ng")
    shutil.copytree(NG, tree, ignore=shutil.ignore_patterns("build", "__pycache__", ".git"), symlinks=True)
    p = os.path.join(tree, "src/agent", rel)
    s = open(p).read()
    if needle not in s:
        return None
    open(p, "w").write(s.replace(needle, repl, 1))
    v = subprocess.run(["make", "-s", "-C", NG, "print-vars", "VARS=TOOLCHAIN TARGET_STAGING BIG"], capture_output=True, text=True)
    mv = dict(l.split("=", 1) for l in v.stdout.splitlines() if "=" in l)
    r = subprocess.run(["make", "-s", "-j8", "-C", tree, "build/mips/omng", "build/mips/trace_mkring"] +
                       ["%s=%s" % (k, mv[k]) for k in ("TOOLCHAIN", "TARGET_STAGING", "BIG")], capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-2000:])
        return None
    return os.path.join(tree, "build/mips/omng")


def mutants(a):
    bad = 0
    for rel, needle, repl, kind, group in MUTANTS:
        work = tempfile.mkdtemp(prefix="agent_mut.", dir=a.work)
        try:
            b = argparse.Namespace(**vars(a))
            b.verbose = False
            if kind == "c":
                om = build_mutant_omng(a, rel, needle, repl, work)
                if not om:
                    print("BROKEN PROBE: mutant %s: the needle is gone or the build failed" % rel)
                    return 2
                b.omng = om
            else:
                # None: agent.uc · "rpcd": the rpcd object · "guide": GUIDE.md — a mutated copy handed to the sandboxes
                src = open(os.path.join(AGENT, rel)).read()
                if needle not in src:
                    print("BROKEN PROBE: mutant %s: the needle %r is gone" % (rel, needle[:60]))
                    return 2
                mp = os.path.join(work, os.path.basename(rel))
                open(mp, "w").write(src.replace(needle, repl, 1))
                if kind == "rpcd":
                    b.rpcd = mp
                elif kind == "acl":
                    b.acl = mp
                elif kind == "guide":
                    b.guide = mp
                else:
                    b.agent_uc = mp
            sys.stdout = open(os.devnull, "w")
            try:
                C = run_groups(b, [group])
            finally:
                sys.stdout.close()
                sys.stdout = sys.__stdout__
            caught = C.bad > 0
            print("  mutant %-14s %-60s %s" % (rel, " ".join(repl.split())[:60] or "(deleted)", "caught by " + ",".join(C.fails[:2])
                                               if caught else "NOT CAUGHT"))
            bad += 0 if caught else 1
        finally:
            shutil.rmtree(work, ignore_errors=True)
    print("agent_test --mutants: %s" % ("PASS — every mutant caught" if not bad else "FAIL — %d mutant(s) not caught" % bad))
    return 1 if bad else 0


def status_json(a):
    """test-status-json's producer: a real agent.json (an open experiment, a kept one holding goi_config, a reverted credential
    change, a `run`) + the canaries planted in the credential values it must never carry"""
    s = Sbx(a)
    try:
        s.ag("try", "uci:gpon.onu.ploam_password=%s" % CANARY["ploam"], "uci:gpon.onu.nSerial=%s" % CANARY["serial"],
             "--i-understand", "--note", "a credential trial")
        s.ag("revert")
        s.ag("try", "env:goi_config=%s-x" % CANARY["goi"], "--accept-one-way=goi_config")
        s.ag("confirm")
        s.ag("run", "--", "echo", "x")
        rc, out, err, _ = s.ag("try", "uci:gpon.onu.uvlan=11", "--json")
        doc = os.path.join(s.w, "var/run/omci-ng/agent.json")
        if rc != 0 or not os.path.exists(doc):
            print("BROKEN PROBE: the scenario made no agent.json (%s)" % err[-300:])
            return 2
        d = os.path.join(a.status_json, "agent")
        os.makedirs(d, exist_ok=True)
        shutil.copy(doc, os.path.join(d, "agent.json"))
        with open(os.path.join(d, "agent.canaries"), "w") as f:
            f.write("".join(v + "\n" for v in CANARY.values()))
        print("agent_test --status-json: %s" % os.path.join(d, "agent.json"))
        return 0
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--omng", required=True)
    ap.add_argument("--rootfs", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--mutants", action="store_true")
    ap.add_argument("--status-json", metavar="DIR", help="write DIR/agent/agent.json + agent.canaries (test-status-json)")
    ap.add_argument("--work", default=None, help="where the boxes live (default: TMPDIR)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    a.omng = os.path.abspath(a.omng)
    a.agent_uc = os.path.join(AGENT, "agent.uc")
    if not os.path.exists(a.omng) or not os.path.exists(os.path.join(a.rootfs, "usr/bin/ucode")):
        print("BROKEN PROBE: no omng at %s or no image root with ucode at %s" % (a.omng, a.rootfs))
        return 2
    lib = tempfile.mkdtemp(prefix="agent_lib.", dir=a.work)
    for f in ("assist/diagnose.uc", "assist/fixes.uc", "assist/mem_admit.uc", "kb/kb.uc", "kb/kb.json"):
        shutil.copy(os.path.join(NG, "src", f), lib)
    a.assist_files = [os.path.join(lib, f) for f in os.listdir(lib)]
    try:
        if a.status_json:
            return status_json(a)
        if a.mutants:
            return mutants(a)
        only = [x for x in a.only.split(",") if x]
        C = run_groups(a, only)
        if a.verbose or C.bad:
            print("groups: %s" % ", ".join("%s %d" % kv for kv in C.groups.items()))
        print("agent_test: %s — %d checks%s" % ("PASS" if not C.bad else "FAIL", C.n, "" if not C.bad else ", %d failed: %s" %
                                                (C.bad, ", ".join(C.fails[:12]))))
        return 1 if C.bad else 0
    finally:
        shutil.rmtree(lib, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
