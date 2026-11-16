#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""report_d12_test.py — a NO-CONSENT logger report built from the producers' fixtures carries omcid's Service Map whole (TASKS
#672: every field diagnostic) and mib.json's STRUCTURE with no identity value (TASKS #523, W746, 2026-10-09) — and config_onu's
cred_change.json whole (TASKS #572, W747). End to end: the REAL logger (pon_watch.c, built for this host
by port_scoping/scripts/pw_hostbuild.py — THE host build, W911: the C stripper linked in as the library, the fake libubus),
the REAL schema (status_schema_v1.json), on the REAL documents the producers' tests write (tests/fixtures/service_map/*.json —
omcid's Service Map; src/mib/test/fixtures/*.json — mib.json, envelope order restored), in both consent modes. (model.json,
TASKS #523's other half, went with the service model: TASKS #672.)

    report_d12_test.py --pon-watch <pon_watch.c> --work DIR [--cc gcc] [--mutants]

For each case: an omci-ng directory holding service_map.json + mib.json, `pon_watch --once` with --omci-ng-dir on it, --schema the
real schema (the stripper is built in since W911), no build (--omci-mib ''), no trace / dmesg / logread / proc (the MIB key is
omcid.json's own: the fixture's omcid.json has none — "no MIB key"); the snapshot is read back and its
`===== omci-ng service_map.json` and `===== omci-ng mib.json` sections parsed.
CHECKS (both modes):
  services the Service Map section is there; its services, router point and conflicts equal the fixture's
CHECKS (no consent):
  mib      the section is there; every ME of the fixture, by class + instance; every value classed diagnostic keeps raw / v /
           rows as the fixture has them — an ME 171 rule's 32 hex digits included (pon_watch's hex rule exempts them, hexok);
           every value classed personal or marked secret keeps NO bytes (raw, v, rows, error, a history line's text); the
           secrets scenario's canaries (LOID, passwords, serial, OLT-G equipment id, user, host) nowhere in the snapshot, in
           text or as hex
CHECKS (consent): the PERSONAL canaries (the OLT-G equipment id; D38, W815: the IP host's host name and the large string,
           no longer credentials) ARE kept; every CREDENTIAL canary is still absent; the ONU identity kept;
           every value classed PERSONAL (not secret) keeps raw / v / rows as the fixture has them — the 20-byte equipment ids
           (40 hex digits) included: pon_watch's hex exemption follows the stripper's verdict, diagnostic + personal with
           consent (W753; until then it was diagnostic-only and blanked 9-13 consented values per MIB).
D38 (W815), both modes: omcid.json's LOID pair (identity.presented.logical, class secret: the unit shows it in clear) is in
           NO report; a document the schema does not know, collected raw with consent, keeps a MAC and loses a serial's 8
           hex digits (vendor code kept) and a `loid` value — pon_watch's own credential net, never consent-gated.
--mutants: the same checks against a pon_watch whose stripper call loses its class rule (it runs `--keep-personal` without
consent), one whose hex exemption is off, and one whose exemption is diagnostic-only again (W753) — each must fail a named check
(the test can fail).
rc 0 PASS · 1 a check failed · 2 BROKEN PROBE (no compiler, a fixture missing, pon_watch wrote no snapshot).
LIMITS: one snapshot (--once) — the daemon's mib.log path (a collection per CHANGE of mib.json) is pon_watch's own --selftest's;
the canaries are the secrets scenario's and the identity strings the fixtures' own: a personal value of a shape no fixture
carries is covered by the per-value class rule (checked here), not by a value search.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'port_scoping', 'scripts'))
import pw_hostbuild  # noqa: E402  (THE host build of the logger, W911)

HERE = os.path.dirname(os.path.abspath(__file__))
NG = os.path.abspath(os.path.join(HERE, '..', '..'))
SCHEMA = os.path.join(HERE, 'status_schema_v1.json')
SVCMAP_FX = os.path.join(NG, 'tests/fixtures/service_map')
MIB_FX = os.path.join(NG, 'src/mib/test/fixtures')
MIB_SCN = os.path.join(NG, 'src/mib/test/scenarios')
SECRET_KEYS = ('cpsn', 'loid', 'lpwd', 'pass', 'serial', 'user')   # the secrets scenario's CREDENTIAL values (mib_test.py;
#                                                                 cpsn: the circuit pack's serial, ME 6 attribute 3, W813)
PERSONAL_KEYS = ('olt', 'host', 'lstr')     # its PERSONAL values: kept with consent (D38, W815: 134/15 and 157/2 are not credentials)
# D38 (W815): synthetic credentials — the LOID pair omcid presents (omcid.json identity.presented.logical, hex) and a
# serial / LOID / MAC in a document the schema does not know (collected raw, with consent only)
D38_LOID, D38_LPWD = 'ZQ815LOIDCANARY', 'ZQ815LPWD'
D38_DOC = {"note": "serial ZQTC5A6B7C8D, mac 02:1a:2b:3c:4d:99", "loid_value": "ZQ815RAWLOID"}
CASES = [('meo', 'secrets'), ('meo', 'r599_daniil_veip'), ('meo', 'r599_wacke_veip')]
# TASKS #572 (W747): config_onu's cred_change.json — booleans about the credentials, every field diagnostic, so BOTH modes keep
# the whole section; a document as co_cred.c renders it (one credential of each transition)
CRED_CHANGE = {"schema": "omci-ng/1", "tool": "cred_change", "version": "omci-utils-ng config_onu cred_change 1", "pid": 1234,
               "cred_change": {"state": "compared", "saved": True,
                               "serial": {"set": True, "was_set": True, "changed": False},
                               "ploam": {"set": True, "was_set": True, "changed": True, "source": "env", "vendor_default": False},
                               "logical_id": {"set": False, "was_set": True, "changed": True},
                               "logical_id_auth": {"set": True, "was_set": False, "changed": True}},
               "uptime_s": 0, "updated_s": 42}
# TASKS #619: omcid's omcid.json (STATUS_SCHEMA §24) — the MIB's structure diagnostic (kept in both modes), the identity texts and
# bytes personal (only with consent); a document as omcid_cfg_render renders it (the test-omcid-json fixture's shape, shortened)
OMCID_DOC = {"schema": "omci-ng/1", "tool": "omcid", "version": "omci-utils-ng omcid 1", "pid": 1712,
             "omcid": {"version": 1, "config": "uci",
                       "mib": {"template": "data_1v_8q.ini", "path": "/etc/mibs/data_1v_8q.ini", "source": "auto",
                               "transforms": ["identity", "veip_prx126", "pon_slot"],
                               "loaded": True, "mes": 112, "error": None, "builds": 1,
                               "edits": {"moved": [{"class": 11, "from": 257, "to": 3585}],
                                         "values": [{"class": 329, "instance": 3585, "attr": 4, "hex": "ffff"}],
                                         "identity": [{"class": 256, "instance": 0, "attr": 1, "hex": "51575859"}],
                                         "truncated": False}},
                       "omcc_version": {"value": 160, "source": "default"},
                       "iop_mask": {"value": 32, "source": "uci", "uci": "0x20"},
                       "lct": {"port": 1, "device": "lct0", "source": "uci"},
                       "log": {"level": 3, "level_source": "default", "target": "/tmp/log/omcid_debug", "target_source": "default"},
                       "identity": {"vendor_id": "QWXY", "ont_version": "ZQ619VERSION", "equipment_id": "ZQ619EQUIPMENT",
                                    "presented": {"logical": [D38_LOID.encode().hex() + "00" * (24 - len(D38_LOID)),
                                                              D38_LPWD.encode().hex() + "00" * (12 - len(D38_LPWD))]}},
                       # W1189 (the profile in force, version 2): a label row and a label change carry their class themselves
                       # (`own`: personal — only with consent), a model row is kept in both modes
                       "persona": {"v": 2, "model_key": "00112233445566ff",
                                   "presented": [{"id": "vendor_id", "class": "personal", "pclass": "label", "me": "256.1",
                                                  "value": "QWXY", "hex": "51575859", "from": "owner", "base": None,
                                                  "uci": "gpon.onu.vendor_id", "runs": None},
                                                 {"id": "omcc", "class": "diagnostic", "pclass": "model", "me": "257.2",
                                                  "value": "160", "hex": "a0", "from": "module", "base": None,
                                                  "uci": "gpon.onu.omcc_version", "runs": None}],
                                   "changes": [{"uci": "gpon.onu.equipment_id", "class": "personal", "value": "ZQ619EQUIPMENT",
                                                "field": "equipment_id", "state": "applied", "why": None}],
                                   "changes_n": 1, "changes_more": 0}},
             "uptime_s": 3, "updated_s": 42}


class R:
    def __init__(self, quiet=False):
        self.fails, self.n, self.q = [], 0, quiet

    def ok(self, cond, what, detail=''):
        self.n += 1
        if not cond:
            self.fails.append(what)
            if not self.q: print('FAIL ' + what + ('\n  ' + str(detail)[:1200] if detail else ''))
        elif not self.q:
            print('ok   ' + what)
        return cond


def env_order(d):
    return {k: d[k] for k in ('schema', 'tool', 'version', 'pid', 'mib', 'uptime_s', 'updated_s') if k in d}


IP4 = re.compile(r'^(\d{1,3}\.){3}\d{1,3}$|^<ip-\d+>$')


def nonull(v):
    """v without null members (a stripper drops a null LIST) and with every IPv4 value read as `<ip>`: without consent the
    logger's pd_mask() replaces every dotted quad by `<ip-N>` — the multicast group ranges of an IGMP ACL included (W746 §6)"""
    if isinstance(v, dict): return {k: nonull(x) for k, x in v.items() if x is not None}
    if isinstance(v, list): return [nonull(x) for x in v]
    if isinstance(v, str) and IP4.match(v): return '<ip>'
    return v


def section(text, name):
    """the JSON line after `===== omci-ng <name> (` or None"""
    lines = text.split('\n')
    for i, l in enumerate(lines):
        if l.startswith('===== omci-ng %s (' % name) and i + 1 < len(lines):
            try:
                return json.loads(lines[i + 1])
            except ValueError:
                return None
    return None


def run_case(a, exe, map_name, mib_name, consent, tag):
    d = os.path.join(a.work, tag)
    shutil.rmtree(d, ignore_errors=True)
    ng = os.path.join(d, 'omci-ng')
    os.makedirs(ng)
    svcmap = json.load(open(os.path.join(SVCMAP_FX, map_name + '.json')))
    mib = env_order(json.load(open(os.path.join(MIB_FX, mib_name + '.json'))))
    open(os.path.join(ng, 'service_map.json'), 'w').write(json.dumps(svcmap, separators=(',', ':')) + '\n')
    open(os.path.join(ng, 'mib.json'), 'w').write(json.dumps(mib, separators=(',', ':')) + '\n')
    open(os.path.join(ng, 'cred_change.json'), 'w').write(json.dumps(CRED_CHANGE, separators=(',', ':')) + '\n')
    open(os.path.join(ng, 'omcid.json'), 'w').write(json.dumps(OMCID_DOC, separators=(',', ':')) + '\n')
    open(os.path.join(ng, 'zz_d38.json'), 'w').write(json.dumps(D38_DOC, separators=(',', ':')) + '\n')
    out = os.path.join(d, 'once.out')
    argv = [exe, '--once', out, '--dir', os.path.join(d, 'pw'), '--omci-ng-dir', ng, '--omci-trace', '',
            '--omci-mib', '', '--schema', SCHEMA, '--no-dmesg', '--no-logread', '--no-proc',
            '--status', '', '--pack', '', '--onu-dev', '/dev/null', '--optic-dev', '/dev/null'] + (['--collect-personal'] if consent else [])
    p = subprocess.run(argv, capture_output=True, text=True, timeout=300)
    txt = open(out, encoding='utf-8', errors='replace').read() if os.path.exists(out) else None
    if txt is not None:            # the work directory's own path (a repo named after the stick) is no value of the unit
        for w in sorted({a.work, os.path.realpath(a.work)}, key=len, reverse=True):
            txt = txt.replace(w, '<work>')
    return svcmap, mib, txt, p


def personal_bytes(mib_doc):
    """[(me, n, field)] of every personal / secret value object that still carries bytes"""
    bad = []
    for me in (mib_doc.get('mib') or {}).get('mes', []):
        for n, v in (me.get('attrs') or {}).items():
            if (v.get('class') != 'diagnostic' or v.get('secret')) and any(k in v for k in ('raw', 'v', 'rows', 'error')):
                bad.append(('%s/%s' % (me['class'], me['inst']), n, sorted(k for k in v if k in ('raw', 'v', 'rows', 'error'))))
        for x in ((me.get('template') or {}).get('diff') or {}).values():
            if (x.get('class') != 'diagnostic' or x.get('secret')) and 'raw' in x:
                bad.append(('%s/%s' % (me['class'], me['inst']), 'template', ['raw']))
        for h in me.get('history', []):
            for l in h.get('attrs', []) + h.get('reply', []):
                if (l.get('class') != 'diagnostic' or l.get('secret')) and 'text' in l:
                    bad.append(('%s/%s' % (me['class'], me['inst']), 'history', ['text']))
    return bad


def check(r, a, exe, label=''):
    scn = json.load(open(os.path.join(MIB_SCN, 'secrets.json')))
    can = scn['canaries']
    for map_name, mib_name in CASES:
        for consent in (False, True):
            tag = '%s%s_%s' % (label, mib_name, 'consent' if consent else 'noconsent')
            svcmap, mib, txt, p = run_case(a, exe, map_name, mib_name, consent, tag)
            if not r.ok(txt is not None and '# pon_watch snapshot' in txt, '%s: pon_watch wrote a snapshot' % tag, p.stderr[-600:]):
                continue
            m = section(txt, 'service_map.json')
            b = section(txt, 'mib.json')
            mode = 'consent' if consent else 'no consent'
            cc = section(txt, 'cred_change.json')
            r.ok(cc is not None and cc.get('cred_change') == CRED_CHANGE['cred_change'],
                 '%s: cred_change.json (%s) keeps every boolean (TASKS #572)' % (tag, mode), txt[txt.find('cred_change'):][:300])
            od = section(txt, 'omcid.json')
            om = (od or {}).get('omcid') or {}
            ids = ('QWXY', 'ZQ619VERSION', 'ZQ619EQUIPMENT', '51575859')
            r.ok(om.get('mib', {}).get('template') == 'data_1v_8q.ini' and om.get('mib', {}).get('edits', {}).get('moved') ==
                 OMCID_DOC['omcid']['mib']['edits']['moved'] and om.get('iop_mask') == OMCID_DOC['omcid']['iop_mask'],
                 '%s: omcid.json (%s) keeps the template, the moved ids and the IOP mask (TASKS #619)' % (tag, mode),
                 txt[txt.find('omcid.json'):][:300])
            pp = (om.get('persona') or {}).get('presented') or [{}, {}]
            pc = ((om.get('persona') or {}).get('changes') or [{}])[0]
            r.ok(len(pp) == 2 and pp[1].get('value') == '160' and pp[1].get('hex') == 'a0' and pp[0].get('id') == 'vendor_id' and
                 pp[0].get('from') == 'owner' and (pp[0].get('value') == 'QWXY') == consent and
                 (pp[0].get('hex') == '51575859') == consent and pc.get('state') == 'applied' and
                 (pc.get('value') == 'ZQ619EQUIPMENT') == consent and om.get('persona', {}).get('model_key') == '00112233445566ff',
                 '%s: omcid.json (%s): the profile keeps a model row whole and a label row\'s structure; its label values %s '
                 '(W1189)' % (tag, mode, 'kept' if consent else 'dropped'), str(om.get('persona'))[:400])
            r.ok((consent and all(v in txt for v in ids)) or (not consent and not [v for v in ids if v in txt]),
                 '%s: omcid.json identity texts / bytes %s (TASKS #619)' % (tag, 'kept' if consent else 'dropped'),
                 [v for v in ids if (v in txt) != consent])
            d38f = [f for c in (D38_LOID, D38_LPWD) for f in (c, c.encode().hex(), c.encode().hex().upper()) if f in txt]
            r.ok(od is not None and not d38f, '%s: omcid.json\'s LOID pair (secret) in no report, %s (D38)' % (tag, mode), d38f)
            raw = txt[txt.find('omci-ng zz_d38.json'):][:600]
            if consent:
                r.ok('ZQTC********' in raw and '5A6B7C8D' not in txt and 'ZQ815RAWLOID' not in txt and '02:1a:2b:3c:4d:99' in raw,
                     '%s: a raw document with consent: the serial keeps only its vendor code, the loid value gone, the MAC kept '
                     '(D38: credentials never included)' % tag, raw)
            else:
                r.ok('5A6B7C8D' not in txt and 'ZQ815RAWLOID' not in txt and '02:1a:2b:3c:4d:99' not in txt,
                     '%s: a document the schema does not know is left out without consent' % tag, raw)
            r.ok(m is not None and nonull(m.get('services')) == nonull(svcmap['services']) and
                 m.get('router_point') == svcmap.get('router_point') and nonull(m.get('conflicts')) == nonull(svcmap.get('conflicts'))
                 and len(svcmap['services']) > 0,
                 '%s: service_map.json (%s) keeps the services, the router point and the conflicts (%d services)' %
                 (tag, mode, len(svcmap['services'])), txt[txt.find('omci-ng service_map.json'):][:400])
            if not r.ok(b is not None and b.get('tool') == 'mib', '%s: the mib.json section is there (tool mib)' % tag,
                        txt[txt.find('mib.json'):][:300]):
                continue
            want = {(me['class'], me['inst']) for me in mib['mib']['mes']}
            got = {(me['class'], me['inst']) for me in b['mib'].get('mes', [])}
            r.ok(want == got, '%s: every ME (%d) by class + instance' % (tag, len(want)), sorted(want ^ got)[:6])
            fx = {(me['class'], me['inst']): me for me in mib['mib']['mes']}
            lost, kept171 = [], 0
            for me in b['mib'].get('mes', []):
                for n, v in fx[(me['class'], me['inst'])]['attrs'].items():
                    if v.get('class') == 'diagnostic' and not v.get('secret'):
                        g = (me.get('attrs') or {}).get(n, {})
                        for k in ('raw', 'v', 'rows'):
                            if k in v and g.get(k) != v[k]:
                                lost.append('%d/%d:%s.%s' % (me['class'], me['inst'], n, k))
                        if me['class'] == 171 and v.get('rows') and g.get('rows') == v['rows']:
                            kept171 += len(v['rows'])
            r.ok(not lost, '%s: every DIAGNOSTIC value keeps its bytes (raw / v / rows)' % tag, lost[:8])
            if consent:                                 # W753: with consent the user shares personal values whole (D12)
                plost, pn = [], 0
                for me in b['mib'].get('mes', []):
                    for n, v in fx[(me['class'], me['inst'])]['attrs'].items():
                        if v.get('class') == 'personal' and not v.get('secret'):
                            g = (me.get('attrs') or {}).get(n, {})
                            for k in ('raw', 'v', 'rows'):
                                if k in v:
                                    pn += 1
                                    if g.get(k) != v[k]:
                                        plost.append('%d/%d:%s.%s=%r' % (me['class'], me['inst'], n, k, g.get(k)))
                r.ok(pn > 0 and not plost, '%s: with consent every PERSONAL value keeps its bytes (raw / v / rows; %d checked)'
                     % (tag, pn), plost[:8])
            if any(me['class'] == 171 and me['attrs'].get('6', {}).get('rows') for me in mib['mib']['mes']):
                r.ok(kept171 > 0, '%s: the ME 171 rules (32 hex digits each) are kept (%d rows)' % (tag, kept171))
            if not consent:
                pb = personal_bytes(b)
                r.ok(not pb, '%s: no personal / secret value keeps a byte' % tag, pb[:6])
            sec = [can[k] for k in SECRET_KEYS]
            forms = lambda c: (c, c.encode().hex(), c.encode().hex().upper())
            if mib_name == 'secrets':
                if not consent:
                    leak = [c for c in can.values() for f in forms(c) if f in txt]
                    r.ok(not leak, '%s: no canary of the secrets scenario (all %d), text or hex' % (tag, len(can)), leak)
                else:
                    leak = [c for c in sec for f in forms(c) if f in txt]
                    gone = [can[k] for k in PERSONAL_KEYS if not any(f in txt for f in forms(can[k]))]
                    r.ok(not leak and not gone, '%s: every PERSONAL canary kept (OLT-G identity, IP host name, large string), no '
                         'CREDENTIAL canary (%d) (D38)' % (tag, len(sec)), (leak, gone))


MUTANTS = [
    # the stripper always runs with --keep-personal (a consent flag that ignores the user): personal values reach the report
    ('stripper_ignores_consent', 'int rc, keep = O.personal ? 1 : 0;', 'int rc, keep = 1;',
     'no personal / secret value keeps a byte'),
    # the hex exemption off: the ME 171 rules (32 hex digits) are blanked again
    ('hexok_off', 'if (!rc && json_blank_x(out.s, out.n, &j, blanked, hexmode))', 'if (!rc && json_blank_x(out.s, out.n, &j, blanked, 0))',
     'the ME 171 rules'),
    # W753: the exemption diagnostic-only again: a consented personal value >= 16 bytes (an equipment id) is blanked
    ('hexok_diag_only', 'int hexmode = HEXOK_DIAG | (O.personal ? HEXOK_PERSONAL : 0);', 'int hexmode = HEXOK_DIAG;',
     'with consent every PERSONAL value keeps its bytes'),
    # TASKS #672: service_map.json without its tool: left out without consent
    ('service_map_no_tool', '{ "service_map.json", "service_map" },', '{ "service_map.json.x", "service_map" },',
     'service_map.json (no consent) keeps the services'),
    # TASKS #572: cred_change.json without its tool: left out without consent (the booleans never reach a masked report)
    ('cred_change_no_tool', '{ "cred_change.json", "cred_change" }', '{ "cred_change.json.x", "cred_change" }',
     'cred_change.json (no consent) keeps every boolean'),
    # TASKS #619: omcid.json without its tool: left out without consent
    ('omcid_no_tool', '{ "omcid.json", "omcid" }', '{ "omcid.json.x", "omcid" }',
     'omcid.json (no consent) keeps the template'),
    # D38 (W815): pon_watch's credential passes gated on consent again (the pre-W815 pd_mask): a raw document with consent
    # keeps the serial's digits and the loid value
    # (W819: re-aimed past the cred_refresh() call that now precedes cred_mask; W857: past the memory look mem_service(0) that
    # now sits between the mask and the consent check — as pon_watch_mutate.py's d38_cred_mask_consent_gated)
    ('cred_mask_consent_gated', '\tcred_mask(b);\n\tmem_service(0);',
     '\tif (O.personal) return;\n\tcred_mask(b);\n\tmem_service(0);', 'credentials never included'),
]


def build(a, src, exe):
    """the logger for this host through THE host build (pw_hostbuild.build, W911): omci-utils-ng's libraries it links (the stripper + lib/proc's proc_spawn, W1021) compiled once"""
    try:
        if build.objs is None:
            os.makedirs(os.path.join(a.work, 'pwlib'), exist_ok=True)
            build.objs = pw_hostbuild.omng_libs(os.path.join(a.work, 'pwlib'), a.cc)
        rc, err = pw_hostbuild.build(src, exe, objs=build.objs, selftest=False, cc=a.cc)
    except pw_hostbuild.Broken as e:
        return False, str(e)
    return rc == 0, (err or '')[-500:]


build.objs = None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pon-watch', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--cc', default='gcc')
    ap.add_argument('--mutants', action='store_true')
    a = ap.parse_args()
    a.work = os.path.abspath(a.work)
    os.makedirs(a.work, exist_ok=True)
    for f, what in ((a.pon_watch, 'pon_watch.c'), (SCHEMA, 'the schema')):
        if not os.path.exists(f):
            print('report_d12_test: BROKEN PROBE: %s missing (%s)' % (what, f)); return 2
    for mn, bn in CASES:
        for f in (os.path.join(SVCMAP_FX, mn + '.json'), os.path.join(MIB_FX, bn + '.json')):
            if not os.path.exists(f):
                print('report_d12_test: BROKEN PROBE: fixture %s missing' % f); return 2
    exe = os.path.join(a.work, 'pon_watch')
    ok, err = build(a, a.pon_watch, exe)
    if not ok:
        print('report_d12_test: BROKEN PROBE: pon_watch does not build on this host: ' + err); return 2
    r = R()
    check(r, a, exe)
    if r.n < 20:
        print('report_d12_test: BROKEN PROBE: only %d checks ran' % r.n); return 2
    if a.mutants and not r.fails:
        src = open(a.pon_watch).read()
        for name, old, new, clause in MUTANTS:
            if src.count(old) != 1:
                r.ok(False, 'mutant %s: STALE (anchor found %d times)' % (name, src.count(old))); continue
            ms = os.path.join(a.work, 'mut_%s.c' % name)
            open(ms, 'w').write(src.replace(old, new))
            me = os.path.join(a.work, 'mut_%s' % name)
            ok, err = build(a, ms, me)
            if not r.ok(ok, 'mutant %s builds' % name, err):
                continue
            rr = R(quiet=True)
            check(rr, a, me, label='mut_%s_' % name)
            r.ok(any(clause in f for f in rr.fails), 'mutant caught: %s (by "%s")' % (name, clause), rr.fails[:3] or 'SURVIVED')
    print('RESULT %d checks, %d failed' % (r.n, len(r.fails)))
    return 1 if r.fails else 0


if __name__ == '__main__':
    sys.exit(main())
