#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""test_presets.py — the checks of presets.json (TASKS #486 P6; make test-presets).

    test_presets.py [--file presets.json] [--luci DIR]     rc 0 all pass · 1 a failure · 2 BROKEN PROBE (a mutant passed)

1. SHAPE: {"version": 1, "presets": [...]}; each entry has label, model, vendor_id and source, and only the keys of
   DESIGN_COMPAT_ASSISTANT.md §7 (+ label, sw_version2, notes); labels are unique (the page's list must tell them apart).
2. WIDTHS AND GRAMMAR, as the unit takes them (config_onu / LuCI's validators, tools/gpon.js vIdent + vSafe): vendor_id 4
   bytes, model <= 20 (ONU2-G equipment id), ont_version <= 14 (ONU-G version), sw_version / sw_version2 <= 14 (software
   image version) and only the characters vSafe allows (the omcid_version field); printable ASCII, no blank at either end,
   no quote or backslash; omcc an integer 0-255; uni_type pptp | veip; isps a list of names.
3. ⛔ NO PERSONAL VALUE: every string of the file (keys included) is scanned for a GPON serial (4 letters + 8 hex digits,
   as one word), 16 or more hex digits in a row (the hex serial form, a PLOAM password in hex, a key), a MAC with
   separators, and a 12-hex-digit word (a MAC without them); a key named like serial / password / mac / oui / loid / key
   is refused. ONE narrow exemption: an ont_version that is a Nokia part number (3FE + 5 digits + 4 letters A-F, e.g. the
   G-140W-G's), which is 12 hex digits by accident.
4. MUTANTS: each rule above must refuse a copy of the file with one planted violation (a serial in a label, a MAC in an
   ont_version, a 16-hex value, a "serial" key, a 15-byte version, …) — a check that cannot fail is reported BROKEN PROBE.
3b. UNVERIFIED (#595 W770): an entry whose source starts with "UNVERIFIED" (values from a compiled brief, never a capture) says
   UNVERIFIED in its LABEL too — the label is the only text the Connection page's preset list shows (rpcd passes `source`, the
   page does not render it) — and a label saying UNVERIFIED has such a source. Two mutants (one side dropped) must be refused.
5. The LuCI side (when --luci points at luci-app-gpon): every field the Connection page's PRESET_MAP / PRESET_EXTRA reads
   is kept by the rpcd filter (luci.gpon assist_preset), and every field the file carries is either kept or deliberately
   dropped; every field a preset carries is APPLIED (E1, harvest AF4): the form fills it (PRESET_MAP) or the identity fix
   takes it without asking (PRESET_EXTRA, each of its options in diagnose.uc's `preset: [...]` list of fix.enter_identity)
   — only label / source / isps / notes are informational. Three mutants (the page or the fix dropping one) must fail.
The re-derivation from the sources is gen_presets.py --check (tool.mk runs it first).
"""
import argparse, copy, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
# the OMCC versions omcid knows (src/omcid omcid_omcc_known: 0x80-0x86, 0x96, 0xA0-0xA4, 0xB0-0xB4); any other is reported
# to the OLT as 0x82 (stock2's default arm), so a preset carrying one would not send what it names
OMCC_KNOWN = set(range(0x80, 0x87)) | {0x96} | set(range(0xA0, 0xA5)) | set(range(0xB0, 0xB5))
ALLOWED = {'label', 'model', 'vendor_id', 'ont_version', 'sw_version', 'sw_version2', 'omcc', 'uni_type', 'isps', 'source',
           'notes'}
REQUIRED = {'label', 'vendor_id', 'source'}
# W681 (#526 PS3): a preset may leave the model (the equipment id) to the user when its source does not give it — then a
# note must say so (the page leaves an absent field as the user has it)
MODEL_NOTE = re.compile(r'equipment id', re.I)
DROPPED_BY_RPCD = {'notes'}                     # data for people reading the file; the page does not show it
WIDTH = {'vendor_id': (4, 4), 'model': (1, 20), 'ont_version': (1, 14), 'sw_version': (1, 14), 'sw_version2': (1, 14)}
SAFE = re.compile(r'^[A-Za-z0-9._@:+=%,/^-]*$')          # tools/gpon.js SAFE (vSafe: the omcid_version field)

SERIAL = re.compile(r'(?<![A-Za-z0-9])[A-Za-z]{4}[0-9A-Fa-f]{8}(?![A-Za-z0-9])')
HEX16 = re.compile(r'[0-9A-Fa-f]{16,}')
MAC_SEP = re.compile(r'(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(\1[0-9A-Fa-f]{2}){4}(?![0-9A-Fa-f])')
HEX12 = re.compile(r'(?<![0-9A-Za-z])[0-9A-Fa-f]{12}(?![0-9A-Za-z])')
NOKIA_PART = re.compile(r'^3FE[0-9]{5}[A-F]{4}$')
BAD_KEY = re.compile(r'serial|passw|pwd|mac|oui|loid|key|secret|token', re.I)


def strings(x, path='$'):
    """every (path, string) in x, dict keys included"""
    if isinstance(x, str):
        yield path, x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield path + '.<key>', k
            yield from strings(v, '%s.%s' % (path, k))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from strings(v, '%s[%d]' % (path, i))


def personal(doc):
    """the personal-value findings: [(rule, path, value)]"""
    out = []
    for p, s in strings(doc):
        if p.endswith('.<key>') and BAD_KEY.search(s):
            out.append(('key-name', p, s))
        if SERIAL.search(s):
            out.append(('gpon-serial', p, s))
        if HEX16.search(s):
            out.append(('hex-16', p, s))
        if MAC_SEP.search(s):
            out.append(('mac', p, s))
        for m in HEX12.finditer(s):
            if p.endswith('.ont_version') and NOKIA_PART.match(s):
                continue
            out.append(('hex-12 (a MAC without separators)', p, m.group(0)))
    return out


def ident_ok(v):
    """vIdent's grammar for a preset value (no escapes at all: a preset is plain text)"""
    if not all(0x20 <= ord(c) < 0x7f for c in v):
        return 'not printable ASCII'
    if v != v.strip():
        return 'a blank at an end'
    if "'" in v or '\\' in v or '"' in v:
        return 'a quote or backslash'
    return None


def problems(doc):
    """every rule violation of the document: [text]"""
    bad = []
    if not isinstance(doc, dict) or doc.get('version') != 1 or not isinstance(doc.get('presets'), list):
        return ['shape: expected {"version": 1, "presets": [...]}']
    if not doc['presets']:
        bad.append('shape: no presets')
    labels = {}
    for i, e in enumerate(doc['presets']):
        w = 'presets[%d]' % i
        if not isinstance(e, dict):
            bad.append('%s: not an object' % w)
            continue
        w = 'presets[%d] (%s)' % (i, e.get('label'))
        for k in sorted(set(e) - ALLOWED):
            bad.append('%s: key "%s" is not a preset field' % (w, k))
        for k in sorted(REQUIRED - set(e)):
            bad.append('%s: "%s" missing' % (w, k))
        if 'model' not in e and not any(isinstance(n, str) and MODEL_NOTE.search(n) for n in (e.get('notes') or [])):
            bad.append('%s: "model" missing and no note says why (the equipment id)' % w)
        for k, (lo, hi) in WIDTH.items():
            if k not in e:
                continue
            v = e[k]
            if not isinstance(v, str):
                bad.append('%s: %s is not text' % (w, k))
                continue
            n = len(v.encode('utf-8'))
            if not lo <= n <= hi:
                bad.append('%s: %s "%s" is %d bytes (the OMCI field takes %d-%d)' % (w, k, v, n, lo, hi))
            why = ident_ok(v)
            if why:
                bad.append('%s: %s "%s": %s' % (w, k, v, why))
            if k.startswith('sw_version') and not SAFE.match(v):
                bad.append('%s: %s "%s" has a character the software-version field refuses' % (w, k, v))
        if 'omcc' in e and (type(e['omcc']) is not int or not 0 <= e['omcc'] <= 255):
            bad.append('%s: omcc must be an integer 0-255' % w)
        elif 'omcc' in e and e['omcc'] not in OMCC_KNOWN:
            bad.append('%s: omcc %d is not a version omcid knows (it would tell the OLT 0x82)' % (w, e['omcc']))
        if 'uni_type' in e and e['uni_type'] not in ('pptp', 'veip'):
            bad.append('%s: uni_type must be pptp or veip' % w)
        if 'isps' in e and (not isinstance(e['isps'], list) or not e['isps']
                            or not all(isinstance(x, str) and x.strip() for x in e['isps'])):
            bad.append('%s: isps must be a non-empty list of names' % w)
        if 'notes' in e and (not isinstance(e['notes'], list) or not all(isinstance(x, str) for x in e['notes'])):
            bad.append('%s: notes must be a list of text' % w)
        for k in ('label', 'source'):
            if k in e and (not isinstance(e[k], str) or not e[k].strip()):
                bad.append('%s: %s must be text' % (w, k))
        lab = e.get('label')
        src = e.get('source')
        if isinstance(lab, str) and isinstance(src, str) and (src.startswith('UNVERIFIED') != ('UNVERIFIED' in lab)):
            bad.append('%s: an UNVERIFIED source must be said in the label (the only text the page shows), and only then' % w)
        if isinstance(lab, str):
            if lab in labels:
                bad.append('%s: label also used by presets[%d]' % (w, labels[lab]))
            labels[lab] = i
    for rule, p, s in personal(doc):
        bad.append('PERSONAL VALUE (%s) at %s: %r' % (rule, p, s))
    return bad


def mutants(doc):
    """(name, mutated document) — each must be refused"""
    def m(fn):
        d = copy.deepcopy(doc)
        fn(d)
        return d
    p0 = lambda d: d['presets'][0]
    return [
        ('serial in a label', m(lambda d: p0(d).__setitem__('label', 'box HWTC1234ABCD'))),
        ('a model missing with no note why (W681)', m(lambda d: p0(d).pop('model'))),
        ('serial as a source word', m(lambda d: p0(d).__setitem__('source', 'Docs/x.md ZTEGC0000001'))),
        ('serial with lower-case hex', m(lambda d: p0(d).__setitem__('model', 'ALCLfbe950f3'))),
        ('16 hex digits (hex serial / key)', m(lambda d: p0(d).__setitem__('notes', ['485754430000ABCD'])) ),
        ('32 hex digits (AES key)', m(lambda d: d.__setitem__('about', d['about'] + ' 00112233445566778899aabbccddeeff'))),
        ('MAC with colons', m(lambda d: p0(d).__setitem__('notes', ['e8:68:19:00:00:01']))),
        ('MAC with dashes', m(lambda d: p0(d).__setitem__('source', 'x E8-68-19-00-00-01'))),
        ('MAC without separators in ont_version', m(lambda d: p0(d).__setitem__('ont_version', 'a825eb123456'))),
        ('MAC without separators in a label', m(lambda d: p0(d).__setitem__('label', 'x 3FE49090DBAA'))),
        ('a "serial" key', m(lambda d: p0(d).__setitem__('serial', 'x'))),
        ('a "mac" key', m(lambda d: p0(d).__setitem__('mac_addr', 'x'))),
        ('a "password" key at the top', m(lambda d: d.__setitem__('ploam_password', 'x'))),
        ('ont_version of 15 bytes', m(lambda d: p0(d).__setitem__('ont_version', 'WKE2.094.325A01'))),
        ('model of 21 bytes', m(lambda d: p0(d).__setitem__('model', 'M' * 21))),
        ('vendor_id of 3 bytes', m(lambda d: p0(d).__setitem__('vendor_id', 'HWT'))),
        ('a quote in the model', m(lambda d: p0(d).__setitem__('model', "HG8'245"))),
        ('a space in a software version', m(lambda d: p0(d).__setitem__('sw_version', 'V5 R019'))),
        ('omcc as text', m(lambda d: p0(d).__setitem__('omcc', '160'))),
        ('omcc out of range', m(lambda d: p0(d).__setitem__('omcc', 300))),
        ('omcc not a version omcid knows', m(lambda d: p0(d).__setitem__('omcc', 165))),
        ('unknown uni_type', m(lambda d: p0(d).__setitem__('uni_type', 'hgu'))),
        ('a duplicate label', m(lambda d: d['presets'][1].__setitem__('label', p0(d)['label']))),
        ('no source', m(lambda d: p0(d).pop('source'))),
        ('an unknown field', m(lambda d: p0(d).__setitem__('loid_hint', 'x'))),
        ('empty isps', m(lambda d: p0(d).__setitem__('isps', []))),
        ('wrong version', m(lambda d: d.__setitem__('version', 2))),
        ('an UNVERIFIED source, the label silent (W770)',
         m(lambda d: p0(d).__setitem__('source', 'UNVERIFIED (a brief): ' + p0(d)['source']))),
        ('a label saying UNVERIFIED, the source not (W770)',
         m(lambda d: p0(d).__setitem__('label', p0(d)['label'] + ' — UNVERIFIED'))),
    ]


INFORMATIONAL = {'label', 'source', 'isps', 'notes'}   # shown or kept for people; never sent to the OLT
ASSIST = os.path.join(os.path.dirname(HERE), 'assist')


def luci_side(luci, doc, js=None, diag=None):
    """js / diag: the page's and the assistant's text (None = read the files; the self-test passes mutated copies)"""
    bad = []
    if js is None:
        js = open(os.path.join(luci, 'htdocs/luci-static/resources/view/gpon/connection.js'), encoding='utf-8').read()
    if diag is None:
        diag = open(os.path.join(ASSIST, 'diagnose.uc'), encoding='utf-8').read()
    uc = open(os.path.join(luci, 'root/usr/share/rpcd/ucode/luci.gpon'), encoding='utf-8').read()
    m = re.search(r'const PRESET_MAP = \{([^}]*)\}', js)
    mx = re.search(r'const PRESET_EXTRA = \{([^}]*)\}', js)
    f = re.search(r'function assist_preset\(p\)\s*\{(.*?)\n\}', uc, re.S)
    if not m or not mx or not f:
        return ['BROKEN PROBE: PRESET_MAP, PRESET_EXTRA or assist_preset not found']
    reads = set(re.findall(r":\s*'([a-z_0-9]+)'", m.group(1) + ',' + mx.group(1))) | {'label', 'model', 'isps'}
    k = re.search(r'for \(let k in \[([^\]]*)\]', f.group(1))
    kept = set(re.findall(r"'([a-z_0-9]+)'", k.group(1))) if k else set()
    if not kept:
        return ['BROKEN PROBE: the rpcd filter\'s field list not found']
    for x in sorted(reads - kept):
        bad.append('the page reads preset field "%s" but luci.gpon assist_preset drops it' % x)
    carried = set()
    for e in doc['presets']:
        carried |= set(e)
    for x in sorted(carried - kept - DROPPED_BY_RPCD):
        bad.append('presets.json carries "%s", which luci.gpon drops and which is not declared DROPPED_BY_RPCD' % x)
    # E1 (harvest AF4, W668): every field a preset carries reaches the unit — the form fills it (PRESET_MAP) or the identity
    # fix takes it without asking (PRESET_EXTRA, and the option is in diagnose.uc's `preset: [...]` list of that fix)
    applied = set(re.findall(r":\s*'([a-z_0-9]+)'", m.group(1) + ',' + mx.group(1)))
    for x in sorted(carried - applied - INFORMATIONAL):
        bad.append('presets.json carries "%s", which the Connection page never applies (not in PRESET_MAP / PRESET_EXTRA)' % x)
    dp = re.search(r"label_code: 'fix\.enter_identity'.*?preset: \[([^\]]*)\]", diag, re.S)
    taken = set(re.findall(r"'([a-z_0-9]+)'", dp.group(1))) if dp else set()
    if not dp:
        bad.append('the identity fix (fix.enter_identity) in diagnose.uc has no preset: [...] list')
    for opt in sorted(set(re.findall(r"([a-z_0-9]+):\s*'", mx.group(1))) - taken):
        bad.append('the page sends preset option "%s", which the identity fix does not take (diagnose.uc preset: [...])' % opt)
    return bad


def luci_mutants(luci, doc):
    """the AF4 clauses must bite: [(name, problems of the mutated copy)]"""
    js = open(os.path.join(luci, 'htdocs/luci-static/resources/view/gpon/connection.js'), encoding='utf-8').read()
    diag = open(os.path.join(ASSIST, 'diagnose.uc'), encoding='utf-8').read()
    out = []
    out.append(('the page no longer applies uni_type', luci_side(luci, doc, js=js.replace("uni_type: 'uni_type', ", ''), diag=diag)))
    out.append(('the page no longer applies sw_version2',
                luci_side(luci, doc, js=js.replace(", omcid_version2: 'sw_version2'", ''), diag=diag)))
    out.append(('the identity fix does not take omcc_version',
                luci_side(luci, doc, js=js, diag=diag.replace("preset: [ 'omcc_version', ", 'preset: [ '))))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', default=os.path.join(HERE, 'presets.json'))
    ap.add_argument('--luci', default=None, help='luci-app-gpon directory (the page and rpcd side)')
    a = ap.parse_args()
    doc = json.load(open(a.file, encoding='utf-8'))
    rc = 0
    bad = problems(doc)
    for b in bad:
        print('FAIL', b)
    print('presets: %d entries, %d problem(s)' % (len(doc.get('presets', [])), len(bad)))
    rc |= 1 if bad else 0
    broken = 0
    ms = mutants(doc)
    for name, d in ms:
        if not problems(d):
            print('BROKEN PROBE: mutant "%s" was NOT refused' % name)
            broken += 1
    print('mutants: %d/%d refused' % (len(ms) - broken, len(ms)))
    # the exemption is narrow: the file's own Nokia part numbers pass, and nothing else 12-hex does
    nokia = [e['ont_version'] for e in doc.get('presets', []) if NOKIA_PART.match(e.get('ont_version', ''))]
    print('exemption used by: %s' % (', '.join(nokia) or 'nothing'))
    unv = [e.get('label') for e in doc.get('presets', []) if str(e.get('source', '')).startswith('UNVERIFIED')]
    print('UNVERIFIED entries (W770): %s' % (', '.join(unv) or 'none'))
    if a.luci:
        if os.path.isdir(a.luci):
            lb = luci_side(a.luci, doc)
            for b in lb:
                print('FAIL' if not b.startswith('BROKEN') else '', b)
            print('luci side: %d problem(s)' % len(lb))
            if any(b.startswith('BROKEN') for b in lb):
                broken += 1
            elif lb:
                rc |= 1
            lm = luci_mutants(a.luci, doc)
            for name, pb in lm:
                if not pb or any(x.startswith('BROKEN') for x in pb):
                    print('BROKEN PROBE: luci-side mutant "%s" was NOT refused' % name)
                    broken += 1
            print('luci-side mutants: %d/%d refused' % (sum(1 for _, pb in lm if pb and not any(x.startswith('BROKEN') for x in pb)), len(lm)))
        else:
            print('luci side: %s absent — the page/rpcd clause did NOT run (not a pass of that clause)' % a.luci)
    # 6. #526 FD14 (W681): the image's DEFAULT /etc/config/gpon (gpon-stack-config) sets no LOID and no logical / LOID
    # password, so nothing the user never set is sent (a preset cannot carry one either: rule 3 refuses a loid / passw key).
    # The PLOAM password's vendor default (the hex of ASCII "0000000000" — config_onu's constant since W922 retired ploam nPassword)
    # is the conventional "none" and is not one.
    gp = os.path.join(a.luci, '..', 'gpon', 'gpon-stack-config', 'files', 'etc', 'config', 'gpon') if a.luci else None
    if gp and os.path.isfile(gp):
        cred = re.compile(r"^\s*option\s+(\S*(loid|lpwd|logical|passw)\S*)\s+'([^']*)'", re.I)
        sec, found = None, []
        for line in open(gp, encoding='utf-8'):
            m = re.match(r"\s*config\s+\S+\s+'?([^'\s]+)", line)
            if m:
                sec = m.group(1)
                continue
            m = cred.match(line)
            if m and sec == 'onu' and m.group(3) != '':
                found.append(m.group(1))
        if cred.match("\toption omci_loid 'x'") is None:          # the pattern must see a LOID option line at all
            print('BROKEN PROBE: the fd14 pattern does not match a LOID option line')
            broken += 1
        print('%s fd14: the default gpon config sets no LOID / password%s' % ('FAIL' if found else 'ok  ',
              (': ' + ', '.join(found)) if found else ''))
        rc |= 1 if found else 0
    elif a.luci:
        print('fd14: %s absent — the default-config clause did NOT run (not a pass of that clause)' % gp)
    if broken:
        return 2
    return rc


if __name__ == '__main__':
    sys.exit(main())
