#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""test_library.py — the checks of the persona library's DATA (W1189 §4 D; TASKS #486 P6): the fragments
merged as lib_dist.py merges them (format 3, provenance included — the source is published, so it is scanned too).

    test_library.py [--gpon-config FILE]     rc 0 all pass · 1 a failure · 2 BROKEN PROBE (a mutant passed, an input missing)

1. LABEL DEVICES (labels.json, gen_labels.py's): only the keys a label device has (name, label, evidence, stack, label_values,
   operators, omcc, uni_type, src, note); evidence provisional; no match list (only the owner's pick chooses one); a src; no
   equipment id only with a note saying why. Every device's label is unique in the whole library (the picker must tell them
   apart) and is 1-80 bytes (the loader's bound). UNVERIFIED (#595 W770): a source starting "UNVERIFIED" is said in the label
   too, and only then.
2. WIDTHS AND GRAMMAR of every device's label_values, as the unit takes them (config_onu / LuCI's validators, tools/gpon.js vIdent
   + vSafe): vendor_id 4 bytes, equipment_id <= 20 (ONU2-G), ont_version <= 14 (ONU-G), sw_version / sw_version2 <= 14 and only
   the characters vSafe allows; printable ASCII, no blank at either end, no quote or backslash. omcc an integer omcid knows (any
   other is reported to the OLT as 0x82); uni_type pptp | veip; operators 1-16 names of <= 40 bytes. lines: operator <= 40,
   country two capital letters, olt_vendor 4 bytes, image, src. router_advice: a kind of W1189 §1.2's CLOSED list with that
   kind's own keys only, required a boolean, evidence a grade, lines a count. A device whose dying_gasp is false names its
   evidence (dying_gasp_src: W1092's rule — checked HERE, where the provenance lives; the unit's file carries none, so the
   loader cannot, W1189 §1.2). A `model` device states evidence_from (W1208: 1-2 distinct of firmware, recording), and any
   device that states it names its source (evidence_from_src).
3. ⛔ NO PERSONAL VALUE: every string of the merged library (keys included) is scanned for a GPON serial (4 letters + 8 hex
   digits, as one word), 16 or more hex digits in a row, a MAC with separators and a 12-hex-digit word; a key named like serial /
   password / mac / oui / loid / key is refused. A byte field (sw_images' version, a `hex` value) is decoded and its text scanned
   instead. ONE narrow exemption: an ONT version that is a Nokia part number (3FE + 5 digits + 4 letters A-F).
4. NAME STABILITY: gen_labels.name_of() over labels.json's own devices gives their names (a rule change that would move a name
   fails here, without the sources); every name a-z0-9_ <= 24, the vendor's code first.
5. QUIRKS (quirks.json, the KPI of W1189 §5 T2): every quirk word the library uses is a row, every row's `added_for` entry uses
   its word; the count of words per entry is printed.
6. (FD14, #526 W681) the image's DEFAULT gpon config (--gpon-config) sets no LOID and no logical / LOID password.
7. MUTANTS: each rule above must refuse a copy with one planted violation — a check that cannot fail is BROKEN PROBE.
The re-derivation from the sources is gen_labels.py --check; the joins (names, stacks, templates, one entry per box) and the
format-2 view are lib_dist.py's (--selftest); that the loader takes the result is make test-omcid-persona's.
"""
import argparse
import copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_labels  # noqa: E402
import lib_dist  # noqa: E402

# the OMCC versions omcid knows (src/omcid omcid_omcc_known: 0x80-0x86, 0x96, 0xA0-0xA4, 0xB0-0xB4); any other is reported
# to the OLT as 0x82 (stock2's default arm), so an entry carrying one would not send what it names
OMCC_KNOWN = set(range(0x80, 0x87)) | {0x96} | set(range(0xA0, 0xA5)) | set(range(0xB0, 0xB5))
LABEL_KEYS = {'name', 'label', 'evidence', 'stack', 'label_values', 'operators', 'omcc', 'uni_type', 'src', 'note'}
LV_KEYS = {'vendor_id', 'equipment_id', 'ont_version', 'sw_version', 'sw_version2'}
WIDTH = {'vendor_id': (4, 4), 'equipment_id': (1, 20), 'ont_version': (1, 14), 'sw_version': (1, 14), 'sw_version2': (1, 14)}
SAFE = re.compile(r'^[A-Za-z0-9._@:+=%,/^-]*$')          # tools/gpon.js SAFE (vSafe: the omcid_version field)
MODEL_NOTE = re.compile(r'equipment id', re.I)
# W1189 §1.2: router_advice kinds — the CLOSED list, each with its own keys
ADVICE = {'wan_vlan': {'vid', 'tagged'}, 'wan_proto': {'proto'}, 'dhcp_vendor_class': {'text'}, 'dhcp_client_id': {'form'},
          'wan_mac_gateway': set(), 'igmp_version': {'v'}, 'mtu': {'bytes'}}
ADVICE_COMMON = {'kind', 'required', 'evidence', 'lines'}
GRADES = ('model', 'maker', 'provisional')
EVIDENCE_FROM = ('firmware', 'recording')                # src/omcid/omcid_library.c EVFROM_WORDS (W1208)
LINE_KEYS = {'operator', 'country', 'olt_vendor', 'image'}

SERIAL = re.compile(r'(?<![A-Za-z0-9])[A-Za-z]{4}[0-9A-Fa-f]{8}(?![A-Za-z0-9])')
HEX16 = re.compile(r'[0-9A-Fa-f]{16,}')
MAC_SEP = re.compile(r'(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(\1[0-9A-Fa-f]{2}){4}(?![0-9A-Fa-f])')
HEX12 = re.compile(r'(?<![0-9A-Za-z])[0-9A-Fa-f]{12}(?![0-9A-Za-z])')
NOKIA_PART = re.compile(r'^3FE[0-9]{5}[A-F]{4}$')
BAD_KEY = re.compile(r'serial|passw|pwd|mac|oui|loid|key|secret|token', re.I)
BYTE_FIELD = re.compile(r'\.(hex|sw_images\[\d+\]\.version)$')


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
            continue
        if BYTE_FIELD.search(p) and re.fullmatch(r'(?:[0-9A-Fa-f]{2})*', s):
            s = bytes.fromhex(s).decode('latin-1')                     # a byte field: its text is what could leak
            p = p + '<bytes>'
        if SERIAL.search(s):
            out.append(('gpon-serial', p, s))
        if MAC_SEP.search(s):
            out.append(('mac', p, s))
        if p.endswith('<bytes>'):
            continue
        if HEX16.search(s):
            out.append(('hex-16', p, s))
        for m in HEX12.finditer(s):
            if p.endswith('.ont_version') and NOKIA_PART.match(s):
                continue
            out.append(('hex-12 (a MAC without separators)', p, m.group(0)))
    return out


def ident_ok(v):
    """vIdent's grammar for a label value (no escapes at all: a library value is plain text)"""
    if not all(0x20 <= ord(c) < 0x7f for c in v):
        return 'not printable ASCII'
    if v != v.strip():
        return 'a blank at an end'
    if "'" in v or '\\' in v or '"' in v:
        return 'a quote or backslash'
    return None


def text_ok(v, most):
    return isinstance(v, str) and v.strip() and len(v.encode('utf-8')) <= most


def device_problems(e, w, label_device):
    bad = []
    lv = e.get('label_values')
    if not isinstance(lv, dict) or not lv.get('vendor_id'):
        bad.append('%s: label_values with a vendor_id missing' % w)
        lv = {}
    for k in sorted(set(lv) - LV_KEYS):
        if not lib_dist.is_text(k):
            bad.append('%s: label_values.%s is not a label value' % (w, k))
    for k, (lo, hi) in WIDTH.items():
        if k not in lv:
            continue
        v = lv[k]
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
    if 'sw_images' in e and any(k in lv for k in ('sw_version', 'sw_version2')):
        bad.append('%s: sw_version beside sw_images (W1189 §1.2: the images\' versions are the sample)' % w)
    if 'omcc' in e and (type(e['omcc']) is not int or not 0 <= e['omcc'] <= 255):
        bad.append('%s: omcc must be an integer 0-255' % w)
    elif 'omcc' in e and e['omcc'] not in OMCC_KNOWN:
        bad.append('%s: omcc %d is not a version omcid knows (it would tell the OLT 0x82)' % (w, e['omcc']))
    if 'uni_type' in e and e['uni_type'] not in ('pptp', 'veip'):
        bad.append('%s: uni_type must be pptp or veip' % w)
    if 'operators' in e and (not isinstance(e['operators'], list) or not 1 <= len(e['operators']) <= 16
                             or not all(text_ok(x, 40) for x in e['operators'])):
        bad.append('%s: operators must be 1-16 names of at most 40 bytes' % w)
    for i, ln in enumerate(e.get('lines') or []):
        lw = '%s: lines[%d]' % (w, i)
        if not isinstance(ln, dict):
            bad.append('%s: not an object' % lw)
            continue
        for k in sorted(set(ln) - LINE_KEYS):
            if not lib_dist.is_text(k):
                bad.append('%s: key %s is not a line field' % (lw, k))
        if 'operator' in ln and not text_ok(ln['operator'], 40):
            bad.append('%s: operator must be text of at most 40 bytes' % lw)
        if 'country' in ln and not (isinstance(ln['country'], str) and re.fullmatch(r'[A-Z]{2}', ln['country'])):
            bad.append('%s: country must be two capital letters' % lw)
        if not (isinstance(ln.get('olt_vendor'), str) and len(ln['olt_vendor']) == 4):
            bad.append('%s: olt_vendor must be 4 characters' % lw)
        if not text_ok(ln.get('image'), 16) or not ln.get('src'):
            bad.append('%s: an image and a src are required (each line is cited)' % lw)
    if 'lines' in e and (not isinstance(e['lines'], list) or len(e['lines']) > 16):
        bad.append('%s: lines must be a list of at most 16' % w)
    for i, ra in enumerate(e.get('router_advice') or []):
        rw = '%s: router_advice[%d]' % (w, i)
        if not isinstance(ra, dict) or ra.get('kind') not in ADVICE:
            bad.append('%s: kind %r is not one of %s' % (rw, (ra or {}).get('kind'), sorted(ADVICE)))
            continue
        extra = {k for k in ra if not lib_dist.is_text(k)} - ADVICE_COMMON - ADVICE[ra['kind']]
        if extra:
            bad.append('%s: %s carries %s (closed list: its own keys only)' % (rw, ra['kind'], sorted(extra)))
        if ADVICE[ra['kind']] - set(ra):
            bad.append('%s: %s needs %s' % (rw, ra['kind'], sorted(ADVICE[ra['kind']] - set(ra))))
        if type(ra.get('required')) is not bool or ra.get('evidence') not in GRADES or type(ra.get('lines')) is not int \
                or not ra.get('src'):
            bad.append('%s: required (a boolean), evidence (%s), lines (a count) and src are required' % (rw, '|'.join(GRADES)))
    if 'router_advice' in e and len(e['router_advice']) > 8:
        bad.append('%s: at most 8 router_advice rows' % w)
    if e.get('dying_gasp') is False and not e.get('dying_gasp_src'):
        bad.append('%s: dying_gasp false needs its evidence (dying_gasp_src, W1092)' % w)
    # W1208: what the evidence was confirmed from — every `model` device says it (the page's "Confirmed from its firmware" /
    # "from a recording" badge reads it), with its source; any device that states it, in the loader's words
    ef = e.get('evidence_from')
    if ef is None and e.get('evidence') == 'model':
        bad.append('%s: a model device states evidence_from (firmware and / or recording, W1208)' % w)
    if ef is not None and (not isinstance(ef, list) or not ef or len(set(ef)) != len(ef)
                           or any(x not in EVIDENCE_FROM for x in ef)):
        bad.append('%s: evidence_from is a list of 1-2 distinct words of %s' % (w, '|'.join(EVIDENCE_FROM)))
    if ef is not None and not e.get('evidence_from_src'):
        bad.append('%s: evidence_from needs its source (evidence_from_src)' % w)
    if label_device:
        for k in sorted(set(e) - LABEL_KEYS):
            bad.append('%s: key "%s" is not a label device field' % (w, k))
        if e.get('evidence') != 'provisional':
            bad.append('%s: a label device is provisional' % w)
        if not isinstance(e.get('src'), str) or not e['src'].strip():
            bad.append('%s: src missing' % w)
        if 'equipment_id' not in lv and not MODEL_NOTE.search(e.get('note') or ''):
            bad.append('%s: no equipment_id and no note says why (the equipment id)' % w)
        lab, src = e.get('label'), e.get('src')
        if isinstance(lab, str) and isinstance(src, str) and (src.startswith('UNVERIFIED') != ('UNVERIFIED' in lab)):
            bad.append('%s: an UNVERIFIED source must be said in the label (the text the picker shows), and only then' % w)
    return bad


def name_problems(labels):
    bad = []
    try:
        want = gen_labels.name_of([gen_labels.view(d) for d in labels])
    except (ValueError, KeyError, TypeError) as e:
        return ['names: the naming rule fails on the committed file: %s' % e]
    for d, n in zip(labels, want):
        if d.get('name') != n:
            bad.append('name %s: the naming rule gives %s (a rule change would move it)' % (d.get('name'), n))
        nm = d.get('name') or ''
        if not re.fullmatch(r'[a-z0-9_]{1,24}', nm) or not nm.startswith(
                ((d.get('label_values') or {}).get('vendor_id') or '?').lower() + '_'):
            bad.append('name %r: a-z0-9_, at most 24, its vendor code first' % nm)
    return bad


def quirk_problems(doc, quirks):
    """[text], {entry: [words]} — quirks.json against the words the library uses"""
    bad, used = [], {}
    for kind in ('devices', 'stacks'):
        for e in doc[kind]:
            q = e.get('quirks')
            words = q.get('v') if isinstance(q, dict) else q
            for w in words or []:
                used.setdefault(w, set()).add('%s %s' % (kind[:-1], e['name']))
    rows = quirks.get('quirks') if isinstance(quirks, dict) else None
    if not isinstance(rows, list) or not rows:
        return ['quirks.json: expected {"quirks": [{word, site, added_for, task_src}…]}'], {}
    per = {}
    seen = set()
    for r in rows:
        w = r.get('word')
        if not all(r.get(k) for k in ('word', 'site', 'added_for', 'task_src')):
            bad.append('quirks.json row %r: word, site, added_for and task_src are required' % w)
            continue
        if w in seen:
            bad.append('quirks.json: %s listed twice' % w)
        seen.add(w)
        if r['added_for'] not in used.get(w, set()):
            bad.append('quirks.json: %s was added for %s, which does not use it' % (w, r['added_for']))
        per.setdefault(r['added_for'], []).append(w)
    for w in sorted(set(used) - seen):
        bad.append('quirks.json: the library uses %s (%s) and no row names it' % (w, ', '.join(sorted(used[w]))))
    return bad, per


def problems(doc, labels, quirks):
    bad = []
    seen = {}
    ln = {d['name'] for d in labels}
    for i, e in enumerate(doc['devices']):
        w = 'device %s' % e.get('name')
        bad += device_problems(e, w, e.get('name') in ln)
        lab = e.get('label')
        if not text_ok(lab, 80):
            bad.append('%s: label must be text of 1-80 bytes (the loader\'s bound)' % w)
        if lab in seen:
            bad.append('%s: label also used by device %s' % (w, seen[lab]))
        seen[lab] = e.get('name')
    for rule, p, s in personal(doc):
        bad.append('PERSONAL VALUE (%s) at %s: %r' % (rule, p, s))
    bad += name_problems(labels)
    bad += quirk_problems(doc, quirks)[0]
    return bad


def mutants(doc, labels, quirks):
    """(name, document, labels, quirks) — each must be refused"""
    def m(fn, target='doc'):
        d, lb, q = copy.deepcopy(doc), None, copy.deepcopy(quirks)
        names = {x['name'] for x in labels}
        lb = [x for x in d['devices'] if x['name'] in names]
        # `dev`: a device with router advice AND a line (the line mutants plant in its lines[0]; a device with advice and no line
        # — the firmware-only TM entries, W1226 — would leave them nothing to break)
        fn({'doc': d, 'labels': lb, 'quirks': q, 'l0': lb[0],
            'dev': next(x for x in d['devices'] if x.get('router_advice') and x.get('lines'))})
        return d, lb, q
    lv = lambda x: x['l0']['label_values']                       # noqa: E731
    return [
        ('serial in a label', m(lambda x: x['l0'].__setitem__('label', 'box HWTC1234ABCD'))),
        ('an equipment id missing with no note why (W681)', m(lambda x: (lv(x).pop('equipment_id', None),
                                                                         x['l0'].pop('note', None)))),
        ('serial as a source word', m(lambda x: x['l0'].__setitem__('src', 'Docs/x.md ZTEGC0000001'))),
        ('serial with lower-case hex', m(lambda x: lv(x).__setitem__('equipment_id', 'ALCLfbe950f3'))),
        ('16 hex digits (hex serial / key)', m(lambda x: x['l0'].__setitem__('note', '485754430000ABCD'))),
        ('32 hex digits in a stack text (AES key)', m(lambda x: x['doc']['stacks'][0].__setitem__(
            'src', x['doc']['stacks'][0].get('src', '') + ' 00112233445566778899aabbccddeeff'))),
        ('MAC with colons', m(lambda x: x['l0'].__setitem__('note', 'e8:68:19:00:00:01'))),
        ('MAC with dashes', m(lambda x: x['l0'].__setitem__('src', 'x E8-68-19-00-00-01'))),
        ('MAC without separators in an ONT version', m(lambda x: lv(x).__setitem__('ont_version', 'a825eb123456'))),
        ('MAC without separators in a label', m(lambda x: x['l0'].__setitem__('label', 'x 3FE49090DBAA'))),
        ('a serial planted in an ME 7 version\'s bytes', m(lambda x: next(d for d in x['doc']['devices'] if d.get('sw_images'))[
            'sw_images'][0].__setitem__('version', b'HWTC1234ABCD\0\0'.hex()))),
        ('a MAC planted in a router-advice row', m(lambda x: x['dev']['router_advice'][0].__setitem__('src', 'mac e8:68:19:00:00:01'))),
        ('a "serial" key', m(lambda x: x['l0'].__setitem__('serial', 'x'))),
        ('a "mac" key in a router-advice row', m(lambda x: x['dev']['router_advice'][0].__setitem__('mac', 'x'))),
        ('a router-advice kind outside the closed list', m(lambda x: x['dev']['router_advice'][0].__setitem__('kind', 'ppp_user'))),
        ('a line without its src', m(lambda x: x['dev']['lines'][0].pop('src'))),
        ('dying_gasp false without its evidence (W1092)', m(lambda x: next(
            d for d in x['doc']['devices'] if d.get('dying_gasp') is False).pop('dying_gasp_src'))),
        ('a model device without evidence_from (W1208)', m(lambda x: next(
            d for d in x['doc']['devices'] if d.get('evidence') == 'model').pop('evidence_from'))),
        ('evidence_from naming a word the loader does not take (W1208)', m(lambda x: next(
            d for d in x['doc']['devices'] if d.get('evidence_from')).__setitem__('evidence_from', ['vendor']))),
        ('evidence_from without its source (W1208)', m(lambda x: next(
            d for d in x['doc']['devices'] if d.get('evidence_from')).pop('evidence_from_src'))),
        ('a line with a 3-letter country', m(lambda x: x['dev']['lines'][0].__setitem__('country', 'PRT'))),
        ('ont_version of 15 bytes', m(lambda x: lv(x).__setitem__('ont_version', 'WKE2.094.325A01'))),
        ('equipment id of 21 bytes', m(lambda x: lv(x).__setitem__('equipment_id', 'M' * 21))),
        ('vendor_id of 3 bytes', m(lambda x: lv(x).__setitem__('vendor_id', 'HWT'))),
        ('a quote in the equipment id', m(lambda x: lv(x).__setitem__('equipment_id', "HG8'245"))),
        ('a space in a software version', m(lambda x: lv(x).__setitem__('sw_version', 'V5 R019'))),
        ('omcc as text', m(lambda x: x['l0'].__setitem__('omcc', '160'))),
        ('omcc out of range', m(lambda x: x['l0'].__setitem__('omcc', 300))),
        ('omcc not a version omcid knows', m(lambda x: x['l0'].__setitem__('omcc', 165))),
        ('unknown uni_type', m(lambda x: x['l0'].__setitem__('uni_type', 'hgu'))),
        ('a duplicate label', m(lambda x: x['labels'][1].__setitem__('label', x['l0']['label']))),
        ('a label of 81 bytes', m(lambda x: x['l0'].__setitem__('label', 'L' * 81))),
        ('a label device with no src', m(lambda x: x['l0'].pop('src'))),
        ('a label device with a match list', m(lambda x: x['l0'].__setitem__('match', [{'vendor_id': 'HWTC',
                                                                                         'equipment_id_prefix': 'X'}]))),
        ('a label device graded model', m(lambda x: x['l0'].__setitem__('evidence', 'model'))),
        ('empty operators', m(lambda x: x['l0'].__setitem__('operators', []))),
        ('an UNVERIFIED source, the label silent (W770)', m(lambda x: x['l0'].__setitem__('src', 'UNVERIFIED (a brief): x'))),
        ('a label saying UNVERIFIED, the source not (W770)', m(lambda x: x['l0'].__setitem__('label',
                                                                                               x['l0']['label'] + ' — UNVERIFIED'))),
        ('a name the naming rule would move', m(lambda x: x['l0'].__setitem__('name', x['l0']['name'] + '_x'))),
        ('a quirk the library uses with no quirks.json row', m(lambda x: x['quirks']['quirks'].pop(0))),
        ('a quirks.json row for an entry that does not use it', m(lambda x: x['quirks']['quirks'][0].__setitem__(
            'added_for', 'device ' + x['l0']['name']))),
    ]


def fd14(path):
    """[found] — the default gpon config's credential options with a value"""
    cred = re.compile(r"^\s*option\s+(\S*(loid|lpwd|logical|passw)\S*)\s+'([^']*)'", re.I)
    sec, found = None, []
    for line in open(path, encoding='utf-8'):
        m = re.match(r"\s*config\s+\S+\s+'?([^'\s]+)", line)
        if m:
            sec = m.group(1)
            continue
        m = cred.match(line)
        if m and sec == 'onu' and m.group(3) != '':
            found.append(m.group(1))
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--gpon-config', default=None, help="the image's default /etc/config/gpon (gpon-stack-config)")
    a = ap.parse_args()
    try:
        doc = lib_dist.merge()
    except lib_dist.Refused as e:
        print('FAIL the fragments do not merge: %s' % e)
        return 1
    labels = json.load(open(os.path.join(HERE, 'labels.json'), encoding='utf-8'))['devices']
    quirks = json.load(open(os.path.join(HERE, 'quirks.json'), encoding='utf-8'))
    rc, broken = 0, 0
    bad = problems(doc, labels, quirks)
    for b in bad:
        print('FAIL', b)
    print('library: %d devices (%d label devices), %d stacks; %d problem(s)' % (len(doc['devices']), len(labels),
                                                                              len(doc['stacks']), len(bad)))
    rc |= 1 if bad else 0
    ms = mutants(doc, labels, quirks)
    for name, (d, lb, q) in ms:
        if not problems(d, lb, q):
            print('BROKEN PROBE: mutant "%s" was NOT refused' % name)
            broken += 1
    print('mutants: %d/%d refused' % (len(ms) - broken, len(ms)))
    nokia = [e['label_values']['ont_version'] for e in doc['devices']
             if NOKIA_PART.match((e.get('label_values') or {}).get('ont_version', ''))]
    print('exemption (Nokia part number as ONT version) used by: %s' % (', '.join(nokia) or 'nothing'))
    unv = [e['name'] for e in labels if str(e.get('src', '')).startswith('UNVERIFIED')]
    print('UNVERIFIED label devices (W770): %d' % len(unv))
    per = quirk_problems(doc, quirks)[1]
    print('quirk words per entry (W1189 §5 T2, the KPI): %s' % '; '.join('%s %d (%s)' % (k, len(v), ', '.join(v))
                                                                          for k, v in sorted(per.items())))
    if a.gpon_config:
        if os.path.isfile(a.gpon_config):
            if fd14_selfcheck():
                found = fd14(a.gpon_config)
                print('%s fd14: the default gpon config sets no LOID / password%s' % (
                    'FAIL' if found else 'ok  ', (': ' + ', '.join(found)) if found else ''))
                rc |= 1 if found else 0
            else:
                print('BROKEN PROBE: the fd14 pattern does not match a LOID option line')
                broken += 1
        else:
            print('fd14: %s absent — the default-config clause did NOT run (not a pass of that clause)' % a.gpon_config)
    if broken:
        return 2
    return rc


def fd14_selfcheck():
    import tempfile
    with tempfile.NamedTemporaryFile('w', suffix='.gpon', delete=False) as f:
        f.write("config gpon 'onu'\n\toption omci_loid 'x'\n")
    try:
        return fd14(f.name) == ['omci_loid']
    finally:
        os.unlink(f.name)


if __name__ == '__main__':
    sys.exit(main())
