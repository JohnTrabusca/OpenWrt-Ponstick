#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""profile_test.py — `omng profile` (W1189 §1.7, §1.8) run as the unit runs it: our omng in an image box (tools/image_box.py: the
image's busybox, ucode, uci, sysupgrade under qemu), OMNG_PROFILE_ROOT=/w holding the unit's files.

    profile_test.py --omng build/mips/omng --rootfs <root-lantiq> --library build/personas.json --persona-dir src/presets/persona
                    [--work DIR] [--groups a,b] [--agent-uc FILE --assist-dir DIR] [-v]

THE UNIT of the box (synthetic canaries, never a unit's value): /w/etc/config/gpon (serial, PLOAM password, LOID pair), the boot
loader's settings through a fake /w/usr/sbin/fw_printenv (the same values + a MAC, an address, the factory serial), the EEPROM's
identity (/w/var/run/omci-ng/sfp_i2c.json: the A0h serial), an interface's MAC (/w/sys/class/net/lct0/address); omcid's answer
to `ubus call omcid profile_export` from /w/answer.json through a fake /bin/ubus (omcid's own method is package C2's); THE
LOADER `omcid --check-profile` is a stand-in at /w/usr/sbin/omcid until package C2 builds it (it takes a file unless it holds
LOADER_REFUSES, and wants the template a device file names beside it).

GROUPS
  roundtrip  every device of the shipped library: omcid's answer = the entry (every member, provenance and selection included)
             -> export (rc 0; the allow-list; evidence provisional; x_ name; the line and verdict) -> import --install-only -> the
             installed pair == the entry folded (name x_, evidence provisional, oem / match / lines / operators / evidence_from /
             provenance out, the template beside it byte for byte) -> list -> remove
  privacy    W1189 §5 T5: a credential planted in the equipment ID, in a template row (the PLOAM password as hex of its ASCII), in
             the label (the LOID, the A0h serial), a MAC in a class default, the serial as base64 in a get value, ANOTHER unit's
             serial in an imported template — each refused (rc 4) naming the field, no form of any value in the output; controls:
             a clean export passes, a short value is reported as not searched, an unreadable source refuses (fail closed)
  refusals   an unknown field, a bad row, a fifth profile, a file over the cap, the loader's refusal, a different profile under a
             name installed, the base in force removed (rc 3); a shipped name lands as x_<name>; removing an absent one is no
             error; --plan's diff on the module's own export is the base alone (the identity diff)
  omcid      no omcid object (rc 6), an omcid without profile_export (rc 6)
  trial      the trial through a stand-in journal (OMNG_PROFILE_AGENT): the argv (try profile:<full path> … --keep-if-held
             --note), --labels' extra words, the reply, a refusal (rc 5), no journal installed (rc 5); then the journal's revert
             (omng profile remove) leaves no file
  journal    the REAL journal (agent.uc, when it takes profile: — package A): import -> a trial (the file installed, the base set)
             -> agent.uc revert -> every option back, the file removed. NOT RUN (said, never a pass) with an agent.uc without it
  keep       /etc/omci-ng/profiles in `sysupgrade -l` and `sysupgrade -b`, and through `sysupgrade --restore-backup` (omng
             unit_env restore) onto ANOTHER module (port_scoping/scripts/restore_calibration_check.py's boxes): the files arrive
             byte for byte, and hold none of the archive's module's values
  builder    W1230, the profile builder's two actions: `keep --label` (the profile in force installed under the owner's label:
             x_<name>, the label in the file, the template beside it, NO uci write, omcid asked for a dry-run reload, `changes` = choosing it
             with no label option copied (W1242); the record beside it (x_<name>.use, W1245: the OMCC version and the family's
             rows it ran); the same again = unchanged; another profile under that name refused, --replace takes its place; a
             label holding a credential refused by the scan, rc 4; a label with no letter, rc 2), `use NAME` (W1245: keep's
             `changes` again from the installed pair and its record; a shipped device's plan; a pair with no record — an older
             firmware's — is planned with none and said; not installed rc 3; a bad name rc 2; remove takes the record too) and
             `try FILE` (a draft through a stand-in journal: the
             journal's words — a scalar, an unset option, a list item by item — + --keep-if-held + the note; --dry-run and
             --i-understand passed on; the journal's reply as it is; an option outside the identity refused, rc 3, the journal
             never asked; an empty draft refused)
  choose     W1245, ONE plan of choosing a kept profile: the REAL journal (agent.uc `try profile:x_NAME`, as an agent calls it) on a
             unit whose owner set the OMCC version and a family row leaves the settings exactly as keep's `changes` (what the page's
             "Use it now" stages) would — the OMCC version and persona_fact kept, no label option changed; the revert restores
             every option. NOT RUN (said) with an agent.uc without profile:
Exit 0 every run group passed · 1 a check failed · 2 BROKEN PROBE (no box, no library, a group that could not run its fixture).
"""
import argparse, base64, copy, json, os, re, shlex, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ONG = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
TOP = os.path.dirname(ONG)
sys.path.insert(0, os.path.join(ONG, "tools"))
from image_box import ImageBox, BoxBroken  # noqa: E402

sys.dont_write_bytecode = True
GROUPS = ("roundtrip", "privacy", "refusals", "omcid", "trial", "journal", "keep", "builder", "choose")

# ------------------------------------------------------------------------------------------------------------ the unit
SERIAL = "ZQTC6A97629B"
PW = "ZQPWDCANAR"
PW_ENV = " ".join("0x%02x" % b for b in PW.encode())
LOID = "ZQLOIDCANARY77"
LPWD = "ZQLPWD8811"
MAC = "<UNIT-MAC>"
MAC2 = "02:11:22:33:44:55"
ADDR = "192.0.2.77"
ADDR2 = "198.51.100.9"            # an interface's address (/proc/net/fib_trie)
A0SN = "ZQA0SN445566"
FACTORY = "HWTC0000AA11"
CANARIES = [SERIAL, SERIAL[4:], PW, PW.encode().hex(), LOID, LPWD, MAC, MAC.replace(":", ""), MAC2, A0SN, FACTORY, ADDR, ADDR2]
FIB_TRIE = """Main:
  +-- 0.0.0.0/0 3 0 5
     +-- 127.0.0.0/8 2 0 2
        |-- 127.0.0.1
           /32 host LOCAL
     |-- %s
        /32 host LOCAL
Local:
""" % ADDR2
IF_INET6 = "fe80000000000000ea6819fffe675f0b 03 40 20 80     lct0\n00000000000000000000000000000001 01 80 10 80       lo\n"

GPON_CONFIG = """
config onu 'onu'
	option nSerial '%s'
	option ploam_password '%s'
	option ploam_password_fmt 'text'
	option omci_loid '%s'
	option omci_lpwd '%s'
	option uvlan '10'
	option omcc_version '160'
	list persona_quirk '+unknown_class_4'

config ploam 'ploam'
""" % (SERIAL, PW, LOID, LPWD)
ENV_TXT = "bootdelay=3\nnSerial=%s\nnPassword=%s\nomci_loid=%s\nomci_lpwd=%s\nethaddr=%s\nipaddr=%s\ngSerial=%s\n" % (
    SERIAL, PW_ENV, LOID, LPWD, MAC, ADDR, FACTORY)

FAKE_FW_PRINTENV = r'''#!/bin/sh
echo "fw_printenv $*" >> /w/calls.log
[ -f /w/env.broken ] && exit 1
E=/w/env.txt
if [ $# -eq 0 ]; then cat $E; exit 0; fi
for n in "$@"; do l=$(grep "^$n=" $E) || exit 1; echo "$l"; done
'''
FAKE_UBUS = r'''#!/bin/sh
# ubus -t S call OBJ METHOD JSON: omcid's profile_export from /w/answer.json (no object: /w/ubus.down; no method: no answer)
[ "$1" = -t ] && shift 2
echo "ubus $*" >> /w/calls.log
[ "$1" = call ] || exit 2
[ -f /w/ubus.down ] && exit 4
[ "$2" = omcid ] && [ "$3" = profile_export ] && [ -f /w/answer.json ] && { cat /w/answer.json; exit 0; }
[ "$2" = omcid ] && [ "$3" = reload ] && { echo '{"result":"ok","dry_run":true,"reregistered":false}'; exit 0; }
exit 253
'''
# THE LOADER's stand-in (package C2 builds `omcid --check-profile`): takes a device file unless it holds LOADER_REFUSES; the
# template a device file names must sit beside it; --library-names for config_onu's validator (the journal group)
FAKE_OMCID = r'''#!/bin/sh
echo "omcid $*" >> /w/calls.log
case "$1" in
--check-profile)
	f=$2
	grep -q LOADER_REFUSES "$f" && { echo '{"ok":false,"error":"devices[0].quirks: not a quirk word of this omcid","name":null,"devices":0,"stacks":0,"local":[]}'; exit 1; }
	m=$(sed -n 's/.*"mib":"\([^"]*\)".*/\1/p' "$f")
	if [ -n "$m" ] && [ ! -f "$(dirname "$f")/$m" ]; then echo '{"ok":false,"error":"the template '"$m"' is not beside the file"}'; exit 1; fi
	echo '{"ok":true,"error":null,"name":"x","devices":1,"stacks":0,"local":[]}'; exit 0;;
--library-names)
	for d in fgw6 g010g_r zte_f601 ma5671a_own; do echo "d $d"; done
	for f in /w/etc/omci-ng/profiles/x_*.json; do [ -f "$f" ] && { n=${f##*/}; echo "d ${n%.json}"; }; done
	printf 's broadcom\ns huawei\ns cig\ns zte\ns lantiq\ns fiberhome\n'; exit 0;;
esac
exit 2
'''
# a stand-in journal (OMNG_PROFILE_AGENT): what agent.uc's profile:FILE does with the applet — install through --install-only —
# and the answer it gives; /w/agent.refuse makes it refuse as an open experiment would
FAKE_AGENT = r'''#!/bin/sh
echo "agent $*" >> /w/calls.log
[ -f /w/agent.refuse ] && { echo '{"ok":false,"code":"experiment-open","error":"experiment E3 is open: confirm or revert it first"}'; exit 6; }
f=${2#profile:}
/usr/sbin/omng profile import "$f" --install-only --json > /w/agent.install 2>&1 || { echo '{"ok":false,"code":"failed","error":"omng profile import: refused"}'; exit 6; }
echo '{"ok":true,"code":"applied","id":"E7","trial":{"revert_in_s":300,"keep_if_held":true}}'
'''
# a stand-in journal for `omng profile try` (W1230): records its words, answers as agent.uc try --json does
FAKE_TRY_AGENT = r'''#!/bin/sh
echo "agent $*" >> /w/calls.log
case " $* " in *" --dry-run "*) echo '{"ok":true,"code":"dry-run","changes":[],"costs":{"reregistrations":1}}'; exit 0;; esac
echo '{"ok":true,"code":"applied","id":"E9","trial":{"revert_in_s":300,"keep_if_held":true}}'
'''
FAKE_CONFIG_ONU = r'''#!/bin/sh
echo "config_onu $*" >> /w/calls.log
case "$1" in key_check) exec /usr/sbin/omng config_onu key_check;; esac
exit 0
'''
FAKE_INIT = "#!/bin/sh\necho \"init $*\" >> /w/calls.log\n"


class Checks:
    def __init__(self, verbose):
        self.n = self.bad = 0
        self.group = None
        self.v = verbose
        self.not_run = []

    def __call__(self, ok, name, detail=""):
        self.n += 1
        if not ok:
            self.bad += 1
            print("  FAIL %s: %s %s" % (self.group, name, str(detail)[:700]))
        elif self.v:
            print("  ok   %s: %s" % (self.group, name))
        return ok


class Broken(Exception):
    pass


class Sbx:
    """one image box with our omng at /usr/sbin/omng, the fake ubus at /bin/ubus and the unit under /w"""

    def __init__(self, a, binds=()):
        self.a = a
        fu = os.path.join(a.work, "fake_ubus.sh")
        with open(fu, "w") as f:
            f.write(FAKE_UBUS)
        os.chmod(fu, 0o755)
        try:
            self.box = ImageBox(a.rootfs, extra_binds=[(a.omng, "/usr/sbin/omng"), (fu, "/bin/ubus")] + list(binds), work=a.work,
                                netns=True)
        except BoxBroken as e:
            raise Broken(str(e))
        self.w = self.box.p("w")
        for d in ("etc/config", "etc/omci-ng", "tmp", "usr/sbin", "var/run/omci-ng", "sys/class/net/lct0", "proc", "out"):
            os.makedirs(os.path.join(self.w, d), exist_ok=True)
        self.put("etc/config/gpon", GPON_CONFIG)
        self.put("env.txt", ENV_TXT)
        self.put("calls.log", "")
        self.put("proc/uptime", "87.50 10.00\n")
        self.put("sys/class/net/lct0/address", MAC2 + "\n")
        self.put("proc/net/fib_trie", FIB_TRIE)
        self.put("proc/net/if_inet6", IF_INET6)
        self.put("var/run/omci-ng/sfp_i2c.json", json.dumps({"tool": "sfp_i2c", "sfp_i2c": {"identity": {"vendor_sn": A0SN,
                                                                                                         "gpon_sn": SERIAL}}}))
        self.put("etc/openwrt_release", "DISTRIB_ID='OpenWrt'\nDISTRIB_REVISION='r681-test'\n")
        for n, t in (("usr/sbin/fw_printenv", FAKE_FW_PRINTENV), ("usr/sbin/omcid", FAKE_OMCID),
                     ("usr/sbin/agent_standin", FAKE_AGENT), ("usr/sbin/config_onu", FAKE_CONFIG_ONU),
                     ("usr/sbin/try_standin", FAKE_TRY_AGENT)):
            self.put(n, t, 0o755)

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

    def exists(self, rel):
        return os.path.exists(os.path.join(self.w, rel))

    def rm(self, rel):
        p = os.path.join(self.w, rel)
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.unlink(p)

    def env(self, extra=None):
        e = {"OMNG_PROFILE_ROOT": "/w"}
        e.update(extra or {})
        return e

    def pf(self, *args, env=None, timeout=180):
        """omng profile ARGS -> (rc, stdout, stderr, the JSON reply or None)"""
        r = self.box.run("/usr/sbin/omng profile " + " ".join(shlex.quote(x) for x in args), timeout=timeout, env=self.env(env))
        if r.returncode is None:
            raise Broken("omng profile %s timed out" % " ".join(args))
        j = None
        if "--json" in args and r.stdout.strip():
            try:
                j = json.loads(r.stdout)
            except ValueError:
                j = None
        return r.returncode, r.stdout, r.stderr, j

    def sh(self, cmd, env=None, timeout=180):
        return self.box.run(cmd, timeout=timeout, env=self.env(env))

    def uci(self, key):
        r = self.sh("uci -c /w/etc/config -t /w/tmp/.uci -q get %s" % shlex.quote(key))
        return r.stdout.strip() if r.returncode == 0 else None

    def calls(self):
        return self.get("calls.log") or ""

    def close(self):
        self.box.close()


# ------------------------------------------------------------------------------------------------------------ fixtures
def library(a):
    try:
        lib = json.load(open(a.library))
    except (OSError, ValueError) as e:
        raise Broken("the library %s: %s" % (a.library, e))
    if not lib.get("devices"):
        raise Broken("the library holds no device")
    return lib


def template(a, name):
    try:
        return open(os.path.join(a.persona_dir, name), encoding="utf-8").read()
    except OSError as e:
        raise Broken("template %s: %s" % (name, e))


def answer_of(a, dev):
    """omcid's profile_export answer for a unit whose base is dev and no change: the entry as it is (every member — the writer
    must drop what is no field), its template inline"""
    d = copy.deepcopy(dev)
    if d.get("mib"):
        d["mib_text"] = template(a, d["mib"])
    return {"device": d, "based_on": {"name": dev["name"], "key": None, "label": dev.get("label")}, "changes": [], "stack_rows": []}


def is_text(k):
    return k in ("about", "note", "src") or (len(k) > 4 and k.endswith("_src"))


def strip_text(x):
    if isinstance(x, dict):
        return {k: strip_text(v) for k, v in x.items() if not is_text(k)}
    if isinstance(x, list):
        return [strip_text(v) for v in x]
    return x


def folded(dev):
    """the installed local profile a device's export must become (W1189 §1.2 LOCAL PROFILES)"""
    n = dev["name"] if dev["name"].startswith("x_") else "x_" + dev["name"]
    d = {k: strip_text(v) for k, v in dev.items() if not is_text(k) and k not in ("oem", "match", "lines", "operators", "mib",
                                                                                     "evidence", "evidence_from", "name",
                                                                                     "mib_text")}
    d["name"] = n
    if dev.get("mib"):
        d["mib"] = n + ".ini"
    d["evidence"] = "provisional"
    return n, d


def omcid_doc(persona=None):
    om = {"session": {"ploam_state": 5, "ploam_prev": 4, "since_mono_ms": 1500},
          "olt": {"known": True, "vendor_id": "48575443", "equipment_id": None, "version": "4d41353630300000000000000000"}}
    if persona is not None:
        om["persona"] = persona
    return {"schema": "omci-ng/1", "tool": "omcid", "pid": 555, "omcid": om, "uptime_s": 80, "updated_s": 80}


def status_docs(s, persona=None):
    s.put("var/run/omci-ng/omcid.json", json.dumps(omcid_doc(persona)))
    s.put("var/run/omci-ng/omci_stats.json", json.dumps({"tool": "omci_stats", "omci_stats": {
        "page": {"created_s": 20}, "mib": {"resets": 1, "last_reset_s": 30, "uploads": 2}}}))
    s.put("var/run/omci-ng/service_map.json", json.dumps({"tool": "service_map", "v": 1, "services": [
        {"id": "bp:0x1103", "purpose": "internet", "delivered": "yes"}, {"id": "mc:0x0001", "purpose": "tv", "delivered": "no"}]}))


ALLOW = {"name", "label", "evidence", "mib_text", "label_values", "sw_images", "omcc", "tm_option", "ident_pad", "cp_hw_ver_sync",
         "iop_mask", "module_mib", "uni_type", "veip_layout", "pon_slot", "ip_hosts", "sink_classes", "router_point", "me_types",
         "test_readings", "ext_lengths", "refusals", "accept", "quirks", "known_classes", "success_classes", "absent_classes",
         "classes", "fixed_answers", "dying_gasp", "stack", "router_advice"}


def ident_render(b):
    """omng_ident.h omng_ident_render: what omcid's presented[].value holds for a byte field (trailing 0x00 dropped; a byte outside
    0x20..0x7e and the backslash as \\xNN)"""
    b = b.rstrip(b"\0")
    return "".join(chr(c) if 0x20 <= c <= 0x7e and c != 0x5c else "\\x%02x" % c for c in b)


def leaked(*texts):
    """the canaries (in the forms the scan searches) any of texts holds"""
    t = "\n".join(texts).lower()
    return [c for c in CANARIES if c.lower() in t]


# ------------------------------------------------------------------------------------------------------------ groups
def g_roundtrip(a, C, lib):
    s = Sbx(a)
    try:
        status_docs(s)
        n = 0
        for dev in lib["devices"]:
            name = dev["name"]
            s.put("answer.json", json.dumps(answer_of(a, dev)))
            want_name, want = folded(dev)
            f = "/w/tmp/%s.ontprofile.json" % name
            cmd = ("cd /w/out && /usr/sbin/omng profile export --json --operator MEO --country PT --out {f} > e.json 2> e.err; "
                   "echo $? > e.rc; /usr/sbin/omng profile import {f} --install-only --json > i.json 2> i.err; echo $? > i.rc; "
                   "rm -f inst.json inst.ini; cp /w/etc/omci-ng/profiles/{n}.json inst.json; "
                   "cp /w/etc/omci-ng/profiles/{n}.ini inst.ini 2>/dev/null; "
                   "/usr/sbin/omng profile list --json > l.json; /usr/sbin/omng profile remove {n} --json > r.json; echo $? > r.rc"
                   ).format(f=f, n=want_name)
            r = s.sh(cmd)
            if r.returncode is None:
                raise Broken("the round trip of %s timed out" % name)
            ers, irc, rrc = s.get("out/e.rc").strip(), s.get("out/i.rc").strip(), s.get("out/r.rc").strip()
            try:
                ej, ij, lj = json.loads(s.get("out/e.json")), json.loads(s.get("out/i.json")), json.loads(s.get("out/l.json"))
            except (TypeError, ValueError):
                C(False, "%s: replies" % name, (s.get("out/e.json") or "")[:300] + (s.get("out/e.err") or "")[:300] +
                  (s.get("out/i.err") or "")[:300])
                continue
            exp = json.loads(ej.get("text") or "{}")
            d = exp.get("device", {})
            ok_export = (ers == "0" and ej.get("ok") and ej.get("refused") is None and set(d) <= ALLOW and
                         d.get("evidence") == "provisional" and d.get("name") == want_name and
                         s.get("tmp/%s.ontprofile.json" % name) == ej.get("text") and exp.get("format") == 3 and
                         exp.get("kind") == "export" and exp.get("made_with") == "r681-test" and
                         exp.get("based_on", {}).get("name") == name and exp["line"]["operator"] == "MEO" and
                         exp["line"]["olt"]["vendor"] == "HWTC" and exp["verdict"]["o5"] is True and
                         exp["verdict"]["held_s"] == 86 and exp["verdict"]["mib_uploads"] == 2 and
                         exp["verdict"]["services"] == [{"kind": "internet", "delivered": True}, {"kind": "tv", "delivered": False}])
            if not C(ok_export, "%s: export (allow-list, x_ name, provisional, the line, the verdict)" % name,
                     (s.get("out/e.json") or "")[:400] + (s.get("out/e.err") or "")[-400:]):
                continue
            inst = s.get("out/inst.json")
            try:
                got = json.loads(inst) if inst else None
            except ValueError:
                got = None
            ok_inst = (irc == "0" and ij.get("code") == "installed" and got and got.get("format") == 3 and
                       got.get("device") == want)
            C(ok_inst, "%s: import --install-only = the entry folded" % name,
              json.dumps(got.get("device") if got else None)[:300] + " / " + (s.get("out/i.err") or "")[:300])
            if dev.get("mib"):
                C(s.get("out/inst.ini") == template(a, dev["mib"]),
                  "%s: its template beside it, byte for byte" % name)
            C([p["name"] for p in lj.get("profiles", [])] == [want_name], "%s: list names it" % name, json.dumps(lj)[:300])
            C(rrc == "0" and not s.exists("etc/omci-ng/profiles/%s.json" % want_name) and
              not s.exists("etc/omci-ng/profiles/%s.ini" % want_name), "%s: remove leaves no file" % name)
            n += 1
        C(n == len(lib["devices"]), "every shipped device made the round trip (%d of %d)" % (n, len(lib["devices"])))
        print("  roundtrip: %d devices exported, imported, listed and removed" % n)
    finally:
        s.close()


def b64_at(text, k):
    return base64.b64encode(b"Q" * k + text.encode() + b"zz").decode()


def g_privacy(a, C, lib):
    s = Sbx(a)
    try:
        status_docs(s)
        fgw6 = [d for d in lib["devices"] if d["name"] == "fgw6"]
        base = fgw6[0] if fgw6 else lib["devices"][0]

        def planted(mutate):
            ans = answer_of(a, base)
            mutate(ans["device"])
            return ans

        def ml(d, line):
            d["mib_text"] = (d.get("mib_text") or "256 0 PTIN 1\n") + line + "\n"
            return d["mib_text"].count("\n")

        cases = []
        cases.append(("a credential in the equipment ID (the serial)", lambda d: d.setdefault("label_values", {}).__setitem__(
            "equipment_id", SERIAL), "device.label_values.equipment_id"))
        holder = {}

        def tmpl(d):
            holder["line"] = ml(d, "65530 0 " + PW.encode().hex())
        cases.append(("a credential in a template row (the PLOAM password as hex of its ASCII)", tmpl, None))
        cases.append(("a credential in the label (the LOID)", lambda d: d.__setitem__("label", "copy " + LOID), "device.label"))
        cases.append(("the A0h serial in the label", lambda d: d.__setitem__("label", "sn " + A0SN), "device.label"))
        cases.append(("a MAC of this unit in a class default", lambda d: d.setdefault("classes", []).append(
            {"class": 134, "default": "E8-68-19-67-5F-0B"}), "device.classes"))
        cases.append(("the serial as base64 in a get value", lambda d: d.setdefault("classes", []).append(
            {"class": 256, "get": b64_at(SERIAL, 1)}), "device.classes"))
        cases.append(("the LOID password in the stack field", lambda d: d.__setitem__("stack", LPWD), "device.stack"))
        cases.append(("an interface's address in the label", lambda d: d.__setitem__("label", "at " + ADDR2), "device.label"))
        for what, mut, field in cases:
            s.put("answer.json", json.dumps(planted(mut)))
            rc, out, err, j = s.pf("export", "--json")
            want = field or ("device.mib_text line %d" % holder["line"])
            got = ((j or {}).get("refused") or {}).get("field") or ""
            C(rc == 4 and j and j.get("ok") is False and j.get("text") is None and got.startswith(want),
              "refused, field named: " + what, "rc=%s field=%r want %r %s" % (rc, got, want, err[-300:]))
            C(not leaked(out, err), "no value in the refusal: " + what, leaked(out, err))
        # ANOTHER unit's serial in an imported template: the import's scan
        ans = answer_of(a, base)
        s.put("answer.json", json.dumps(ans))
        rc, out, err, j = s.pf("export", "--json", "--out", "/w/tmp/clean.json")
        C(rc == 0 and j and j["ok"] and j["refused"] is None, "a clean export passes", out[:300] + err[-300:])
        C({"value": "the PLOAM password", "why": "one character repeated (the vendor default): nothing secret to search for"}
          not in (j or {}).get("not_scannable", []), "a real PLOAM password is searched, not skipped")
        doc = json.loads(s.get("tmp/clean.json"))
        doc["device"]["mib_text"] = (doc["device"].get("mib_text") or "") + "6 0x0101 ALCLF8E5D6C2\n"
        s.put("tmp/other.json", json.dumps(doc))
        rc, out, err, j = s.pf("import", "/w/tmp/other.json", "--plan", "--json")
        C(rc == 4 and ((j or {}).get("refused") or {}).get("field", "").startswith("device.mib_text line") and
          "serial" in ((j or {}).get("refused") or {}).get("why", ""), "another unit's serial in an imported template: refused",
          out[:300] + err[-200:])
        C(not os.listdir(os.path.join(s.w, "etc/omci-ng")) or not s.exists("etc/omci-ng/profiles"), "a refused import installs nothing")
        # a short value is said, never silently skipped
        s.put("etc/config/gpon", GPON_CONFIG.replace(LPWD, "ab12"))
        s.put("env.txt", ENV_TXT.replace(LPWD, "ab12"))
        rc, out, err, j = s.pf("export", "--json")
        C(rc == 0 and {"value": "the LOID password", "why": "shorter than 6 characters: too short to search for"} in
          (j or {}).get("not_scannable", []) and "not searched" in err, "a short value is reported as not searched",
          json.dumps((j or {}).get("not_scannable"))[:300])
        s.put("etc/config/gpon", GPON_CONFIG)
        s.put("env.txt", ENV_TXT)
        # fail closed: the boot loader's settings unreadable -> no export
        s.put("env.broken", "")
        rc, out, err, j = s.pf("export", "--json")
        C(rc == 1 and j and "boot loader" in j.get("error", ""), "an unreadable source refuses the scan (fail closed)", out[:300])
        s.rm("env.broken")
        # scan FILE: the same check over any file
        s.put("tmp/t.ini", "256 0 PTIN 1\n6 0 x " + MAC.upper() + "\n")
        rc, out, err, j = s.pf("scan", "/w/tmp/t.ini", "--json")
        C(rc == 4 and j and j["refused"]["field"] == "the file line 2", "scan FILE: a template line holding this unit's MAC",
          out[:300])
        rc, out, err, j = s.pf("scan", "/w/tmp/clean.json", "--json")
        C(rc == 0 and j and j["ok"], "scan FILE: the clean export passes", out[:300])
    finally:
        s.close()


def export_file(s, a, dev, name="t.json"):
    s.put("answer.json", json.dumps(answer_of(a, dev)))
    rc, out, err, j = s.pf("export", "--json", "--out", "/w/tmp/" + name)
    if rc != 0:
        raise Broken("export of %s failed: %s %s" % (dev["name"], out[:200], err[-300:]))
    return json.loads(s.get("tmp/" + name))


def g_refusals(a, C, lib):
    s = Sbx(a)
    try:
        status_docs(s)
        devs = {d["name"]: d for d in lib["devices"]}
        base = devs.get("fgw6") or lib["devices"][0]
        doc = export_file(s, a, base)

        def try_import(mut, *flags):
            d = copy.deepcopy(doc)
            mut(d)
            s.put("tmp/x.json", json.dumps(d))
            return s.pf("import", "/w/tmp/x.json", *flags, "--json")

        rc, out, err, j = try_import(lambda d: d["device"].__setitem__("secret_field", 1), "--plan")
        C(rc == 3 and "secret_field" in (j or {}).get("error", ""), "an unknown field: refused, named", out[:300])
        rc, out, err, j = try_import(lambda d: d.__setitem__("stack_rows", ["+stack.bogus"]), "--plan")
        C(rc == 3 and "+stack.bogus" in (j or {}).get("error", ""), "a bad row: refused, named", out[:300])
        rc, out, err, j = try_import(lambda d: d["device"].__setitem__("quirks", ["LOADER_REFUSES"]), "--install-only")
        C(rc == 3 and "not a quirk word" in (j or {}).get("error", "") and not s.exists("etc/omci-ng/profiles/x_fgw6.json"),
          "the loader's refusal: rc 3, its words, nothing installed", out[:300])
        big = copy.deepcopy(doc)
        big["device"]["label"] = "x" * (170 * 1024)
        s.put("tmp/big.json", json.dumps(big))
        rc, out, err, j = s.pf("import", "/w/tmp/big.json", "--plan", "--json")
        C(rc == 3 and "larger" in (j or {}).get("error", ""), "a file over the cap: refused", out[:300])
        # a shipped name lands in the x_ space; the plan of the module's own export: the base alone (the identity diff)
        own = copy.deepcopy(doc)
        own["device"]["name"] = "fgw6"
        s.put("tmp/own.json", json.dumps(own))
        presented = []
        imgs = {i["image"]: ident_render(bytes.fromhex(i["version"])) for i in base.get("sw_images", [])}
        for fid in ("vendor_id", "equipment_id", "ont_version", "sw_version_0", "sw_version_1"):
            k = {"vendor_id": "vendor_id", "equipment_id": "equipment_id", "ont_version": "ont_version",
                 "sw_version_0": "sw_version", "sw_version_1": "sw_version2"}[fid]
            v = imgs.get(int(fid[-1])) if fid.startswith("sw_") and imgs else (base.get("label_values") or {}).get(k)
            presented.append({"id": fid, "value": v})
        presented += [{"id": "omcc", "value": str(base["omcc"]) if "omcc" in base else None},
                      {"id": "tm_option", "value": str(base["tm_option"]) if "tm_option" in base else None},
                      {"id": "ident_pad", "value": "nul"}, {"id": "card_identity", "value": "0"}, {"id": "iop_mask", "value": "0"}]
        persona = {"v": 2, "name": base["name"], "stack": {"name": base.get("stack")}, "presented": presented,
                   "accept": base.get("accept", "default"), "dying_gasp": base.get("dying_gasp", True),
                   "shape": {"template": "x_fgw6.ini" if base.get("mib") else "automatic"}}
        status_docs(s, persona)
        rc, out, err, j = s.pf("import", "/w/tmp/own.json", "--plan", "--json")
        diff = (j or {}).get("diff")
        C(rc == 0 and j["name"] == "x_fgw6" and [r["field"] for r in diff or []] == ["base"],
          "the plan of the module's own export: only the base moves (the identity diff)", json.dumps(diff)[:600] + out[:300] + err[-300:])
        C(rc == 0 and "uci:gpon.onu.persona=x_fgw6" in j["changes"] and "uci:gpon.onu.omcc_version=" in j["changes"] and
          "uci:gpon.onu.persona_quirk=" in j["changes"] and not [c for c in j["changes"] if "uvlan" in c or "nSerial" in c or
                                                                  "ploam" in c or "loid" in c or "lpwd" in c],
          "the plan: the base, the owner's model options unset, never delivery or a credential", json.dumps((j or {}).get("changes")))
        # plain --plan: the change lines
        rc, out, err, _ = s.pf("import", "/w/tmp/own.json", "--plan")
        C(rc == 0 and "uci:gpon.onu.persona=x_fgw6" in out, "--plan (plain): the changes one per line", out[:300])
        # W1235: a ME 7 picture whose image 1 is bytes no option holds (the GR141DG's: 14 zero bytes) and whose image 0 is
        # text — a typed omcid_version would replace BOTH images (R3), so --labels leaves image 0 to the picture too
        for img1, typed in (("00" * 14, False), ("3348444d53573030303030303031", True)):
            pic = copy.deepcopy(own)
            pic["device"]["name"] = "x_pic"
            pic["device"]["sw_images"] = [
                {"image": 0, "version": "3348444d53573030303030303030", "committed": 1, "active": 1, "valid": 1},
                {"image": 1, "version": img1, "committed": 0, "active": 0, "valid": 1}]
            s.put("tmp/pic.json", json.dumps(pic))
            rc, out, err, j = s.pf("import", "/w/tmp/pic.json", "--plan", "--labels", "--json")
            ch = (j or {}).get("changes") or []
            v0 = [c for c in ch if c.startswith("uci:gpon.onu.omcid_version=")]
            v1 = [c for c in ch if c.startswith("uci:gpon.onu.omcid_version2=")]
            if typed:
                C(rc == 0 and v0 == ["uci:gpon.onu.omcid_version=3HDMSW00000000"] and
                  v1 == ["uci:gpon.onu.omcid_version2=3HDMSW00000001"],
                  "a picture of two text images: --labels types both", json.dumps(ch)[:600] + err[-300:])
            else:
                C(rc == 0 and not [c for c in v0 if c != "uci:gpon.onu.omcid_version="] and not v1 and
                  any("would replace both" in x for x in (j or {}).get("warnings", [])),
                  "a picture whose image 1 no option holds: --labels types neither image, and says why (W1235)",
                  json.dumps(ch)[:600] + json.dumps((j or {}).get("warnings"))[:400] + err[-300:])
        # four profiles, then a fifth
        names = []
        for i in range(4):
            d = copy.deepcopy(doc)
            d["device"]["name"] = "x_p%d" % i
            s.put("tmp/p%d.json" % i, json.dumps(d))
            rc, out, err, j = s.pf("import", "/w/tmp/p%d.json" % i, "--install-only", "--json")
            names.append(rc)
        d = copy.deepcopy(doc)
        d["device"]["name"] = "x_p4"
        s.put("tmp/p4.json", json.dumps(d))
        rc, out, err, j = s.pf("import", "/w/tmp/p4.json", "--install-only", "--json")
        C(names == [0, 0, 0, 0] and rc == 3 and "4 profiles" in (j or {}).get("error", "") and
          not s.exists("etc/omci-ng/profiles/x_p4.json"), "a fifth profile: refused, nothing written", out[:300])
        # the same file again: unchanged; another under that name: refused
        rc, out, err, j = s.pf("import", "/w/tmp/p0.json", "--install-only", "--json")
        C(rc == 0 and (j or {}).get("code") == "unchanged", "the same profile again: unchanged", out[:200])
        d = copy.deepcopy(doc)
        d["device"]["name"] = "x_p0"
        d["device"]["label"] = "another"
        s.put("tmp/p0b.json", json.dumps(d))
        rc, out, err, j = s.pf("import", "/w/tmp/p0b.json", "--install-only", "--json")
        C(rc == 3 and "remove it first" in (j or {}).get("error", ""), "a different profile under an installed name: refused",
          out[:300])
        # remove: the base in force refused, an absent one no error
        s.sh("uci -c /w/etc/config -t /w/tmp/.uci set gpon.onu.persona=x_p1 && uci -c /w/etc/config -t /w/tmp/.uci commit gpon")
        rc, out, err, j = s.pf("remove", "x_p1", "--json")
        C(rc == 3 and s.exists("etc/omci-ng/profiles/x_p1.json"), "remove of the base in force: refused", out[:200])
        rc, out, err, j = s.pf("list", "--json")
        C(rc == 0 and [p["in_force"] for p in j["profiles"] if p["name"] == "x_p1"] == [True] and j["max"] == 4,
          "list: the base in force marked", out[:400])
        rc, out, err, j = s.pf("remove", "x_none", "--json")
        C(rc == 0 and (j or {}).get("code") == "absent", "remove of an absent profile: no error (a revert repeats it)", out[:200])
        rc, out, err, _ = s.pf("remove", "Bad")
        C(rc == 2, "remove: a name that is no local profile's is a usage error", err[-200:])
    finally:
        s.close()


def g_omcid(a, C, lib):
    s = Sbx(a)
    try:
        status_docs(s)
        s.put("ubus.down", "")
        rc, out, err, j = s.pf("export", "--json")
        C(rc == 6 and (j or {}).get("code") == "omcid-down" and j.get("refused") is None, "no omcid: rc 6", out[:200])
        s.rm("ubus.down")
        rc, out, err, j = s.pf("export", "--json")
        C(rc == 6 and (j or {}).get("code") == "omcid-old", "an omcid without profile_export: rc 6", out[:200])
    finally:
        s.close()


def g_trial(a, C, lib):
    s = Sbx(a)
    try:
        status_docs(s)
        base = [d for d in lib["devices"] if d["name"] == "fgw6"] or lib["devices"][:1]
        export_file(s, a, base[0], "t.json")
        env = {"OMNG_PROFILE_AGENT": "/w/usr/sbin/agent_standin"}
        s.put("calls.log", "")
        rc, out, err, j = s.pf("import", "/w/tmp/t.json", "--json", env=env)
        argv = [l for l in s.calls().splitlines() if l.startswith("agent ")]
        C(rc == 0 and j and j["ok"] and j["experiment"] == "E7" and j["revert_in_s"] == 300 and j["name"] == "x_fgw6",
          "the trial's reply: the experiment and its revert time", out[:300] + err[-300:])
        C(argv == ["agent try profile:/w/tmp/t.json --keep-if-held --note import x_fgw6 --json"],
          "the journal is asked once: try profile:<full path> --keep-if-held --note import <name>", argv)
        C(s.exists("etc/omci-ng/profiles/x_fgw6.json"), "the journal installed it through --install-only")
        # the journal's revert: omng profile remove (after the base went back)
        rc, out, err, j = s.pf("remove", "x_fgw6", "--json")
        C(rc == 0 and not s.exists("etc/omci-ng/profiles/x_fgw6.json") and not s.exists("etc/omci-ng/profiles/x_fgw6.ini"),
          "the revert's remove leaves no file")
        # --labels: the label changes the journal's own plan lacks, as extra words (the unit's equipment ID is set, so the
        # default plan keeps it)
        s.sh("uci -c /w/etc/config -t /w/tmp/.uci set gpon.onu.equipment_id=MINE && uci -c /w/etc/config -t /w/tmp/.uci commit gpon")
        s.put("calls.log", "")
        rc, out, err, j = s.pf("import", "/w/tmp/t.json", "--labels", "--json", env=env)
        argv = [l for l in s.calls().splitlines() if l.startswith("agent ")]
        eq = (base[0].get("label_values") or {}).get("equipment_id")
        C(rc == 0 and len(argv) == 1 and ("uci:gpon.onu.equipment_id=%s" % eq) in argv[0] and
          "uci:gpon.onu.persona=" not in argv[0], "--labels: the profile's label values as extra words", argv)
        s.pf("remove", "x_fgw6")
        # a refusal of the journal: rc 5 with its words
        s.put("agent.refuse", "")
        rc, out, err, j = s.pf("import", "/w/tmp/t.json", "--json", env=env)
        C(rc == 5 and "E3 is open" in (j or {}).get("error", ""), "the journal refuses: rc 5, its reason", out[:300])
        s.rm("agent.refuse")
        # no journal installed at all
        rc, out, err, j = s.pf("import", "/w/tmp/t.json", "--json")
        C(rc == 5 and (j or {}).get("code") == "no-trials" and "--install-only" in j.get("error", ""),
          "no journal: rc 5, says how to install without a trial", out[:300])
    finally:
        s.close()


def g_journal(a, C, lib):
    au = a.agent_uc or os.path.join(ONG, "src/agent/agent.uc")
    text = open(au).read() if os.path.exists(au) else ""
    if "profile_expand" not in text:
        C.not_run.append("journal: %s has no profile: target (package A, W1195) — the real journal's trial is NOT RUN" % au)
        return
    assist = a.assist_dir or os.path.join(ONG, "src/assist")
    s = Sbx(a)
    try:
        status_docs(s)
        os.makedirs(os.path.join(s.w, "usr/share/omci-ng/agent"), exist_ok=True)
        shutil.copy(au, os.path.join(s.w, "usr/share/omci-ng/agent/agent.uc"))
        os.makedirs(os.path.join(s.w, "assist"), exist_ok=True)
        for f in os.listdir(assist):
            if f.endswith((".uc", ".json")):
                shutil.copy(os.path.join(assist, f), os.path.join(s.w, "assist", f))
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '0'\n")
        s.put("etc/init.d/omci_agent", FAKE_INIT, 0o755)
        s.put("proc/sys/kernel/random/boot_id", "abcdef12-3456-7890-abcd-ef1234567890\n")
        base = [d for d in lib["devices"] if d["name"] == "fgw6"] or lib["devices"][:1]
        doc = export_file(s, a, base[0], "t.json")
        doc["stack_rows"] = ["-stack.refusals"]
        s.put("tmp/t.json", json.dumps(doc))
        env = {"OMNG_AGENT_ROOT": "/w", "OMCI_ASSIST_LIB": "/w/assist", "OMNG_AGENT_SELF": "/usr/sbin/omng"}
        U = "uci -c /w/etc/config -t /w/tmp/.uci"
        before = sorted(s.sh(U + " show gpon").stdout.splitlines())
        rc, out, err, j = s.pf("import", "/w/tmp/t.json", "--json", env=env)
        C(rc == 0 and j and j["ok"] and j["experiment"], "the real journal starts the trial", out[:400] + err[-600:])
        C(s.exists("etc/omci-ng/profiles/x_fgw6.json") and s.uci("gpon.onu.persona") == "x_fgw6" and
          s.uci("gpon.onu.omcc_version") is None and s.uci("gpon.onu.persona_fact") == "-stack.refusals" and
          s.uci("gpon.onu.uvlan") == "10" and s.uci("gpon.onu.nSerial") == SERIAL,
          "the trial: the file installed, the base set, the model options unset, the stack row set; delivery and the "
          "credentials untouched", s.get("etc/config/gpon"))
        exp = (j or {}).get("experiment") or "E1"
        r = s.sh("/usr/bin/ucode /w/usr/share/omci-ng/agent/agent.uc revert %s --i-understand --json" % exp, env=env)
        after = sorted(s.sh(U + " show gpon").stdout.splitlines())
        C(r.returncode == 0 and after == before and not s.exists("etc/omci-ng/profiles/x_fgw6.json") and
          not s.exists("etc/omci-ng/profiles/x_fgw6.ini"), "the journal's revert: every option back, the file removed",
          r.stdout[:400] + r.stderr[-400:] + "\n" + "\n".join(sorted(set(before) ^ set(after))))
    finally:
        s.close()


def g_keep(a, C, lib):
    """/etc/omci-ng/profiles across sysupgrade -b and the restore onto another module"""
    sys.path.insert(0, os.path.join(TOP, "port_scoping", "scripts"))
    try:
        import restore_calibration_check as rcc
    except Exception as e:  # noqa: BLE001 — any import failure is a broken probe of this group
        raise Broken("restore_calibration_check.py cannot be imported: %s" % e)
    rcc.RFS = a.rootfs
    work = tempfile.mkdtemp(prefix="pf_keep_", dir=a.work)
    files = rcc.tree_files()
    bins = {"config_onu": a.omng, "optic": a.omng, "omng": a.omng}
    vb, va = rcc.make_goi(202), rcc.make_goi(101)
    B = rcc.Box(work, "B", files, rcc.ENV_BASE + [("ethaddr", "e8:68:19:00:00:0b"), ("goi_config", vb), ("nSerial", SERIAL),
                                                  ("nPassword", PW_ENV)], bins)
    A = rcc.Box(work, "A", files, rcc.ENV_BASE + [("ethaddr", "e8:68:19:00:00:0a"), ("goi_config", va),
                                                  ("nSerial", "ZQAA00112233")], bins)
    base = [d for d in lib["devices"] if d["name"] == "fgw6"] or lib["devices"][:1]
    ans = answer_of(a, base[0])
    exp = {"format": 3, "kind": "export", "made_with": "r681-test", "device": dict(folded(base[0])[1]), "based_on": ans["based_on"],
           "changes": [], "stack_rows": [], "line": {"operator": None, "country": None, "olt": None}, "verdict": {}}
    exp["device"].pop("mib", None)
    if base[0].get("mib"):
        exp["device"]["mib_text"] = template(a, base[0]["mib"])
    for box in (A, B):
        box.put("usr/sbin/omcid", FAKE_OMCID.replace("/w/", "/").encode(), 0o755)
        box.put("calls.log", b"")
    B.put("tmp/t.json", json.dumps(exp).encode())
    rc, out = B.run("omng profile import /tmp/t.json --install-only --json", "install on B")
    C(rc == 0 and '"installed"' in out, "B: the profile installed", out[-400:])
    rc, out = B.run("sysupgrade -l", "sysupgrade -l")
    C(rc == 0 and "/etc/omci-ng/profiles/x_fgw6.json" in out, "sysupgrade -l (the files a keep-settings upgrade and a backup "
      "carry) lists the profile", out[-400:])
    rc, out = B.run("sysupgrade -b /tmp/backup.tar.gz && tar -tzf /tmp/backup.tar.gz", "sysupgrade -b")
    C(rc == 0 and "etc/omci-ng/profiles/x_fgw6.json" in out and (not base[0].get("mib") or "etc/omci-ng/profiles/x_fgw6.ini" in out),
      "sysupgrade -b: the archive carries the profile and its template", out[-600:])
    shutil.copyfile(B.p("tmp/backup.tar.gz"), A.p("tmp/backup.tar.gz"))
    rc, out = A.run("sysupgrade --restore-backup /tmp/backup.tar.gz", "sysupgrade -r on A")
    got, want = A.read("etc/omci-ng/profiles/x_fgw6.json"), B.read("etc/omci-ng/profiles/x_fgw6.json")
    C(rc == 0 and got is not None and got == want, "the restore onto ANOTHER module: the profile arrives byte for byte",
      out[-600:])
    try:
        rep = json.loads(A.read("etc/omci-ng/restore_report.json") or b"null")
    except ValueError:
        rep = None
    ue = (rep or {}).get("unit_env") or rep or {}
    C(isinstance(rep, dict) and (ue.get("unit") or {}).get("same") is False and
      not [p for p in (ue.get("files") or {}).get("kept_own", []) if "profiles" in p],
      "the restore ran through omng unit_env restore, judged ANOTHER module, and kept no profile back as this module's own",
      json.dumps(rep)[:400])
    if base[0].get("mib"):
        C(A.read("etc/omci-ng/profiles/x_fgw6.ini") == B.read("etc/omci-ng/profiles/x_fgw6.ini"), "… and its template")
    t = (got or b"").decode(errors="replace") + (A.read("etc/omci-ng/profiles/x_fgw6.ini") or b"").decode(errors="replace")
    C(got and not leaked(t) and "e8:68:19:00:00:0b" not in t, "no credential of the archive's module with it")
    rc, out = A.run("omng profile list --json", "list on A")
    C(rc == 0 and '"x_fgw6"' in out, "A lists the restored profile", out[-300:])
    shutil.rmtree(work, ignore_errors=True)


def g_builder(a, C, lib):
    s = Sbx(a)
    try:
        status_docs(s)
        base = [d for d in lib["devices"] if d["name"] == "fgw6"] or lib["devices"][:1]
        s.put("answer.json", json.dumps(answer_of(a, base[0])))
        gpon0 = s.get("etc/config/gpon")
        s.put("calls.log", "")
        rc, out, err, j = s.pf("keep", "--label", "My FGW6 (home)", "--json")
        dev = json.loads(s.get("etc/omci-ng/profiles/x_my_fgw6_home.json") or "{}").get("device", {})
        C(rc == 0 and j and j.get("ok") is True and j.get("code") == "kept" and j.get("name") == "x_my_fgw6_home" and
          j.get("label") == "My FGW6 (home)" and j.get("read") is True,
          "keep: the profile in force installed under the owner's label, omcid read it", out[:300] + err[-300:])
        C(dev.get("name") == "x_my_fgw6_home" and dev.get("label") == "My FGW6 (home)" and dev.get("evidence") == "provisional" and
          (not base[0].get("mib") or (dev.get("mib") == "x_my_fgw6_home.ini" and s.exists("etc/omci-ng/profiles/x_my_fgw6_home.ini"))),
          "keep: the file names and labels the profile as the owner did, its template beside it", dev)
        # W1242: `changes` = what choosing it means (the import plan with every label option left as it is): the page stages it
        ch = (j or {}).get("changes")
        C(isinstance(ch, list) and ch[:1] == ["uci:gpon.onu.persona=x_my_fgw6_home"] and "uci:gpon.onu.persona_quirk=" in ch and
          "uci:gpon.onu.omcc_version=" in ch and not [c for c in ch if re.match(r"uci:gpon\.onu\.(vendor_id|equipment_id|ont_version|"
                                                                           r"omcid_version2?)[+-]?=", c)] and
          not [c for c in ch if not c.startswith("uci:gpon.onu.")],
          "keep: changes = choosing it (the base, the owner's model options unset), no label option copied", json.dumps(ch))
        C(s.get("etc/config/gpon") == gpon0 and not s.exists("tmp/.uci/gpon"), "keep: no setting written (no uci change)")
        C('ubus call omcid reload {"by":"profile","dry_run":true}' in s.calls(), "keep: omcid asked to read it (a dry-run reload)",
          s.calls())
        # W1245: the record beside the pair, and `use` plans choosing it from the installed files as keep did
        try:
            rec = json.loads(s.get("etc/omci-ng/profiles/x_my_fgw6_home.use") or "null")
        except ValueError:
            rec = None
        C(rec == {"format": 1, "omcc_runs": None, "stack_rows": []}, "keep: the record beside it (no OMCC change, no family row)",
          rec)
        rc, out, err, ju = s.pf("use", "x_my_fgw6_home", "--json")
        C(rc == 0 and ju and ju.get("ok") is True and ju.get("code") == "plan" and ju.get("local") is True and
          ju.get("recorded") is True and ju.get("changes") == ch, "use: keep's changes again, from the installed pair and its record",
          out[:400] + err[-300:])
        rc, out, err, _ = s.pf("use", "x_my_fgw6_home")
        C(rc == 0 and out.startswith("choosing x_my_fgw6_home as the model changes:\n") and
          "  uci:gpon.onu.persona=x_my_fgw6_home\n" in out, "use (text): the changes one per line", out[:300])
        rc, out, err, ju = s.pf("use", "zte_f601", "--json")
        C(rc == 0 and ju and ju.get("local") is False and ju.get("recorded") is True and
          ju.get("changes") == ["uci:gpon.onu.persona=zte_f601", "uci:gpon.onu.omcc_version=", "uci:gpon.onu.persona_quirk="],
          "use: a shipped device = the base, every owner model option unset (nothing recorded to keep)", out[:300])
        rc, out, err, ju = s.pf("use", "x_nothing", "--json")
        C(rc == 3 and ju and ju.get("code") == "not-installed", "use: a profile not installed, rc 3", out[:300])
        rc, out, err, _ = s.pf("use", "Bad-Name", "--json")
        C(rc == 2, "use: a malformed name, rc 2", err[-200:])
        s.rm("etc/omci-ng/profiles/x_my_fgw6_home.use")
        rc, out, err, ju = s.pf("use", "x_my_fgw6_home", "--json")
        C(rc == 0 and ju and ju.get("recorded") is False and "older firmware" in err,
          "use: a pair with no record (an older firmware's) is planned with none, and said", out[:300] + err[-300:])
        rc, out, err, j = s.pf("keep", "--label", "My FGW6 (home)", "--json")
        C(rc == 0 and j and j.get("code") == "unchanged" and s.exists("etc/omci-ng/profiles/x_my_fgw6_home.use"),
          "keep again: unchanged, and the record it lacked written", out[:200])
        # another profile in force under the same name: refused, then --replace
        other = [d for d in lib["devices"] if d["name"] != base[0]["name"] and d.get("evidence") in ("model", "maker")]
        s.put("answer.json", json.dumps(answer_of(a, other[0] if other else lib["devices"][-1])))
        rc, out, err, j = s.pf("keep", "--label", "My FGW6 (home)", "--json")
        C(rc == 3 and j and "remove it first" in j.get("error", ""), "keep: another profile under that name is refused", out[:300])
        rc, out, err, j = s.pf("keep", "--label", "My FGW6 (home)", "--replace", "--json")
        dev2 = json.loads(s.get("etc/omci-ng/profiles/x_my_fgw6_home.json") or "{}").get("device", {})
        C(rc == 0 and j and j.get("code") == "replaced" and dev2 != dev and dev2.get("label") == "My FGW6 (home)",
          "keep --replace: takes its place", out[:300])
        C((not dev2.get("mib")) == (not s.exists("etc/omci-ng/profiles/x_my_fgw6_home.ini")),
          "keep --replace: the template beside it is the new profile's (none when it names none)")
        # W1245: the same device, another family row: another profile (the record is the profile's too)
        ans = json.loads(s.get("answer.json"))
        ans["stack_rows"] = ["-stack.refusals"]
        s.put("answer.json", json.dumps(ans))
        rc, out, err, j = s.pf("keep", "--label", "My FGW6 (home)", "--json")
        C(rc == 3 and j and "remove it first" in j.get("error", ""), "keep: the same device with another family row is refused",
          out[:300])
        rc, out, err, j = s.pf("keep", "--label", "My FGW6 (home)", "--replace", "--json")
        rec = json.loads(s.get("etc/omci-ng/profiles/x_my_fgw6_home.use") or "null")
        C(rc == 0 and j and j.get("code") == "replaced" and rec == {"format": 1, "omcc_runs": None, "stack_rows": ["-stack.refusals"]},
          "keep --replace: the new record", out[:300])
        rc, out, err, j = s.pf("remove", "x_my_fgw6_home", "--json")
        C(rc == 0 and not [f for f in os.listdir(os.path.join(s.w, "etc/omci-ng/profiles")) if f.startswith("x_my_fgw6_home.")],
          "remove: the pair and its record", out[:200])
        # refusals: a label carrying this unit's serial (the scan), a label with no letter or digit, no label
        rc, out, err, j = s.pf("keep", "--label", "Mine " + SERIAL, "--json")
        C(rc == 4 and j and j.get("refused") and SERIAL not in out and SERIAL not in err,
          "keep: a label holding this unit's serial is refused by the scan, the value never printed", out[:300])
        rc, out, err, j = s.pf("keep", "--label", "***", "--json")
        C(rc == 2, "keep: a label with no letter or digit is a usage error", err[-200:])
        rc, out, err, j = s.pf("keep", "--json")
        C(rc == 2, "keep: no label is a usage error", err[-200:])
        # try: a draft through the stand-in journal
        env = {"OMNG_PROFILE_AGENT": "/w/usr/sbin/try_standin"}
        s.put("tmp/d.json", json.dumps({"gpon.onu.tm_option": "2", "gpon.onu.persona_stack": "",
                                        "gpon.onu.persona_answer": ["84.set.65535=0", "65530.get=0"]}))
        s.put("calls.log", "")
        rc, out, err, j = s.pf("try", "/w/tmp/d.json", "--json", env=env)
        argv = [l for l in s.calls().splitlines() if l.startswith("agent ")]
        C(rc == 0 and j and j.get("ok") is True and j.get("id") == "E9" and j.get("trial", {}).get("revert_in_s") == 300,
          "try: the journal's reply as it is", out[:300] + err[-300:])
        C(argv == ["agent try uci:gpon.onu.tm_option=2 uci:gpon.onu.persona_stack= uci:gpon.onu.persona_answer= "
                   "uci:gpon.onu.persona_answer+=84.set.65535=0 uci:gpon.onu.persona_answer+=65530.get=0 --keep-if-held "
                   "--note the ONT profile page --json"],
          "try: the journal's words — a scalar, an unset option, a list emptied then item by item — kept if the line holds",
          argv)
        s.put("calls.log", "")
        rc, out, err, j = s.pf("try", "/w/tmp/d.json", "--dry-run", "--i-understand", "--json", env=env)
        argv = [l for l in s.calls().splitlines() if l.startswith("agent ")]
        C(rc == 0 and j and j.get("code") == "dry-run" and len(argv) == 1 and argv[0].endswith(" --dry-run --i-understand --json"),
          "try --dry-run --i-understand: passed on, the dry run's reply", argv)
        s.put("tmp/bad.json", json.dumps({"gpon.onu.nSerial": SERIAL}))
        s.put("calls.log", "")
        rc, out, err, j = s.pf("try", "/w/tmp/bad.json", "--json", env=env)
        C(rc == 3 and j and "not an option of the identity" in j.get("error", "") and "agent " not in s.calls(),
          "try: an option outside the identity is refused and the journal is never asked", out[:300])
        s.put("tmp/empty.json", "{}")
        rc, out, err, j = s.pf("try", "/w/tmp/empty.json", "--json", env=env)
        C(rc == 3 and j and "nothing to try" in j.get("error", ""), "try: an empty draft is refused", out[:300])
    finally:
        s.close()


def apply_words(state, words):
    """the uci options of state (OPTION -> list of items, [] = unset) after the agent-syntax changes words, in order"""
    st = {k: list(v) for k, v in state.items()}
    for w in words:
        m = re.match(r"^uci:gpon\.onu\.([a-z0-9_]+)(\+=|-=|=)(.*)$", w)
        if not m:
            raise Broken("a change outside gpon.onu in the plan: %r" % w)
        o, op, v = m.groups()
        cur = st.get(o, [])
        st[o] = ([v] if v else []) if op == "=" else cur + [v] if op == "+=" else [x for x in cur if x != v]
    return st


def g_choose(a, C, lib):
    """W1245: the agent choosing a kept profile stages what the page's "Use it now" stages (keep's changes)"""
    au = a.agent_uc or os.path.join(ONG, "src/agent/agent.uc")
    text = open(au).read() if os.path.exists(au) else ""
    if "profile_expand" not in text:
        C.not_run.append("choose: %s has no profile: target — the real journal's choice is NOT RUN" % au)
        return
    assist = a.assist_dir or os.path.join(ONG, "src/assist")
    # the option validator (config_onu key_check) asks the image's /usr/sbin/omcid for the library's names: the stand-in there
    # too, so the kept profile (/w/etc/omci-ng/profiles) is a device of the library as on the unit
    fake = os.path.join(a.work, "omcid_names_%d.sh" % os.getpid())
    with open(fake, "w") as f:
        f.write(FAKE_OMCID)
    os.chmod(fake, 0o755)
    s = Sbx(a, binds=[(fake, "/usr/sbin/omcid")])
    try:
        status_docs(s)
        os.makedirs(os.path.join(s.w, "usr/share/omci-ng/agent"), exist_ok=True)
        shutil.copy(au, os.path.join(s.w, "usr/share/omci-ng/agent/agent.uc"))
        os.makedirs(os.path.join(s.w, "assist"), exist_ok=True)
        for f in os.listdir(assist):
            if f.endswith((".uc", ".json")):
                shutil.copy(os.path.join(assist, f), os.path.join(s.w, "assist", f))
        s.put("etc/config/omci_agent", "config agent 'main'\n\toption enabled '0'\n")
        s.put("etc/init.d/omci_agent", FAKE_INIT, 0o755)
        s.put("proc/sys/kernel/random/boot_id", "abcdef12-3456-7890-abcd-ef1234567890\n")
        U = "uci -c /w/etc/config -t /w/tmp/.uci"
        # the owner's settings in force: the OMCC version (160, the module runs it), a family row, a model row, a label
        s.sh(U + " add_list gpon.onu.persona_fact=-stack.refusals && " + U + " set gpon.onu.vendor_id=MINE && " + U +
             " commit gpon")
        base = [d for d in lib["devices"] if d["name"] == "fgw6"] or lib["devices"][:1]
        ans = answer_of(a, base[0])
        ans["device"]["omcc"] = 160
        ans["changes"] = [{"field": "omcc", "from": str(base[0].get("omcc", 160)), "to": "160"},
                          {"field": "quirks", "row": "+unknown_class_4"}]
        ans["stack_rows"] = ["-stack.refusals"]
        s.put("answer.json", json.dumps(ans))
        rc, out, err, j = s.pf("keep", "--label", "Kept", "--json")
        ch = (j or {}).get("changes")
        if rc != 0 or not isinstance(ch, list):
            raise Broken("choose: keep failed (rc %s): %s" % (rc, (out + err)[-400:]))
        OPTS = ("persona", "omcc_version", "persona_fact", "persona_quirk", "vendor_id", "equipment_id", "ont_version",
                "omcid_version", "omcid_version2", "tm_option", "persona_stack")
        opts = sorted(set(OPTS) | {re.match(r"uci:gpon\.onu\.([a-z0-9_]+)", w).group(1) for w in ch})

        def state():
            st = {}
            for o in opts:
                r = s.sh(U + " -q get gpon.onu.%s" % o)
                st[o] = shlex.split(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else []
            return st
        before = state()
        want = apply_words(before, ch)
        C(want["omcc_version"] == ["160"] and want["persona_fact"] == ["-stack.refusals"] and want["vendor_id"] == ["MINE"] and
          want["persona"] == ["x_kept"], "the page's plan (keep's changes): the base, the OMCC version and the family row kept, "
          "no label changed", json.dumps(ch))
        env = {"OMNG_AGENT_ROOT": "/w", "OMCI_ASSIST_LIB": "/w/assist", "OMNG_AGENT_SELF": "/usr/sbin/omng"}
        full = sorted(s.sh(U + " show gpon").stdout.splitlines())
        r = s.sh("/usr/bin/ucode /w/usr/share/omci-ng/agent/agent.uc try profile:x_kept --json", env=env)
        try:
            jt = json.loads(r.stdout)
        except ValueError:
            jt = None
        after = state()
        C(r.returncode == 0 and jt and jt.get("ok") is True, "the agent's try profile:x_kept starts a trial",
          r.stdout[:400] + r.stderr[-400:])
        C(after == want, "the agent's choice leaves the settings as the page's plan does (the OMCC version and persona_fact kept, "
          "no label changed)", "agent: %s\npage: %s" % (json.dumps(after), json.dumps(want)))
        exp = (jt or {}).get("id") or "E1"
        r = s.sh("/usr/bin/ucode /w/usr/share/omci-ng/agent/agent.uc revert %s --i-understand --json" % exp, env=env)
        C(r.returncode == 0 and sorted(s.sh(U + " show gpon").stdout.splitlines()) == full,
          "the revert restores every option", r.stdout[:300] + r.stderr[-300:])
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--omng", required=True)
    ap.add_argument("--rootfs", required=True)
    ap.add_argument("--library", required=True)
    ap.add_argument("--persona-dir", required=True)
    ap.add_argument("--work")
    ap.add_argument("--groups")
    ap.add_argument("--agent-uc")
    ap.add_argument("--assist-dir")
    ap.add_argument("-v", action="store_true")
    try:
        a = ap.parse_args()
    except SystemExit as e:
        sys.exit(0 if e.code == 0 else 3)
    a.omng = os.path.abspath(a.omng)
    groups = a.groups.split(",") if a.groups else list(GROUPS)
    if set(groups) - set(GROUPS):
        print("usage: unknown group(s) %s; known: %s" % (sorted(set(groups) - set(GROUPS)), ", ".join(GROUPS)))
        sys.exit(3)
    if not a.work:
        a.work = tempfile.mkdtemp(prefix="pf_test_")
    os.makedirs(a.work, exist_ok=True)
    a.work = os.path.abspath(a.work)
    C = Checks(a.v)
    try:
        lib = library(a)
        for g in groups:
            C.group = g
            n0, b0 = C.n, C.bad
            globals()["g_" + g](a, C, lib)
            print("%-10s %d checks, %d failed" % (g, C.n - n0, C.bad - b0))
    except Broken as e:
        print("BROKEN PROBE: %s" % e)
        sys.exit(2)
    for l in C.not_run:
        print("NOT RUN — " + l)
    print("profile_test: %d checks, %d failed%s" % (C.n, C.bad, (", %d group(s) not run" % len(C.not_run)) if C.not_run else ""))
    sys.exit(1 if C.bad else 0)


if __name__ == "__main__":
    main()
