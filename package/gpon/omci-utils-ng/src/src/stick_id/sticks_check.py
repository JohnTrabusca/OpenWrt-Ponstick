#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""sticks_check.py — the gate of `omng stick_id`'s reference table, src/stick_id/sticks.json (TASKS #640, W847). TEST ONLY.

    sticks_check.py [--real DIR] [--selftest]

CLAUSES (each prints one line; rc 1 if any fails):
  shape     sticks == 1; every board: a unique id, a name, 1..4 models each {name, eeprom chip|emulated|unknown}, 0..4 lowercase
            64-hex sha256, a release string or null, 1..2 flash maps of 1..16 positive KiB sizes, and at least one sha256 or
            one map (a row nothing can match is dead); every mark: a unique id, a kind key_vendor (key) | key_prefix_version
            (key, marker) | any_key (1..4 keys), a text; preboot ids unique; every OUI "XX:XX:XX" upper-case with a vendor or a
            name; every `src` text (rows and the *_src notes) starts with DATA or INFERENCE
  vendors   every vendor a mark or an OUI names is a key of src/kb/kb.json `vendors` (the names come from there — never a
            second maker table)
  user      no mark keys on a USER-class env key (nSerial, ethaddr, image_name, imageN_version, preboot, the EEPROM images, our
            stack's own keys…): a user value must never decide a maker (STICK_IDENTIFICATION.md §5 rule 4); a mark on the LOID keys
            (which `sfp_i2c -g` writes for a user's LOID) must carry a `without` key
  maps      no two boards share a flash map or a sha256 (a match must name one row)
  real      (--real DIR = the git-ignored device_backup/, read in place): the sha256 of DIR/mtd0_uboot.bin and every
            DIR/spare/spare_mtd0*.bin is the `sps` row's; the G-010S-P dump's mtd0 (external_repos/*_alcatel_lucent-lantiq_falcon,
            next to DIR) too; fw_zyxel.bin's first 384 KiB (next to DIR) is the `tw` row's. A file that is absent is SKIPPED
            (printed), never a pass: with none present the clause prints SKIPPED
  --selftest each clause on planted bad tables (a mark on nSerial, a vendor not in the KB, a row with no sha and no map, a src
            without a tag, two rows with one map) must fail (BROKEN PROBE if one passes)
rc 0 every clause passes · 1 a clause failed · 2 BROKEN PROBE (a file unreadable, a selftest case passed)
"""
import argparse, copy, glob, hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
STICKS = os.path.join(HERE, 'sticks.json')
KB = os.path.join(HERE, '..', 'kb', 'kb.json')
# USER-class env keys (STICK_IDENTIFICATION.md §1.5 / §5 rule 4) + what our own stack writes into the env
USER_KEYS = {'nSerial', 'ethaddr', 'image_name', 'image0_version', 'image1_version', 'preboot', 'sfp_a0_low_128', 'sfp_a2_info',
             'nPassword', 'ipaddr', 'gatewayip', 'netmask', 'serverip', 'olt_type', 'bootdelay', 'asc', 'asc0', 'baudrate',
             'reboottry', 'rebootcause', 'committed_image', 'image0_is_valid', 'image1_is_valid', 'sgmii_mode',
             'nDyingGaspEnable', 'goi_config', 'goi_calibrated', 'bertEnable', 'tx_fault_pin', 'max_kernel_size'}
# env keys OUR stack (or stock's) writes on a user's action, so a mark on them needs a `without` key whose presence proves the
# user path cannot be the source: omci_loid / omci_lpwd — `sfp_i2c -g` writes them on any unit whose user set a LOID
GUARDED_KEYS = {'omci_loid', 'omci_lpwd'}
EEPROM = ('chip', 'emulated', 'unknown')
KINDS = ('key_vendor', 'key_prefix_version', 'any_key')
HEX64 = re.compile(r'^[0-9a-f]{64}$')
OUI = re.compile(r'^[0-9A-F]{2}:[0-9A-F]{2}:[0-9A-F]{2}$')


def tagged(s):
    return isinstance(s, str) and (s.startswith('DATA') or s.startswith('INFERENCE'))


def check_shape(d):
    bad = []
    if d.get('sticks') != 1:
        bad.append('sticks is not 1')
    for k in [k for k in d if k.endswith('_src')]:
        if not tagged(d[k]):
            bad.append('%s: not DATA/INFERENCE' % k)
    ids = set()
    for b in d.get('boards', []):
        i = b.get('id')
        if not isinstance(i, str) or not i or i in ids:
            bad.append('board id %r empty or repeated' % i)
        ids.add(i)
        if not isinstance(b.get('name'), str) or not b['name']:
            bad.append('%s: no name' % i)
        ms = b.get('models', [])
        if not 1 <= len(ms) <= 4 or any(not isinstance(m, dict) or not m.get('name') or m.get('eeprom') not in EEPROM for m in ms):
            bad.append('%s: models must be 1..4 {name, eeprom chip|emulated|unknown}' % i)
        sh = b.get('uboot_sha256', [])
        if len(sh) > 4 or any(not isinstance(h, str) or not HEX64.match(h) for h in sh):
            bad.append('%s: uboot_sha256 must be 0..4 lowercase 64-hex' % i)
        if b.get('uboot_release') is not None and not isinstance(b['uboot_release'], str):
            bad.append('%s: uboot_release not a string or null' % i)
        maps = b.get('mtdparts_k', [])
        if len(maps) > 2 or any(not isinstance(m, list) or not 1 <= len(m) <= 16 or
                                any(not isinstance(k, int) or isinstance(k, bool) or not 0 < k < 65536 for k in m)
                                for m in maps):
            bad.append('%s: mtdparts_k must be 0..2 maps of 1..16 sizes 1..65535 KiB' % i)
        if not sh and not maps:
            bad.append('%s: neither a sha256 nor a flash map: nothing can match it' % i)
        if not tagged(b.get('src')):
            bad.append('%s: src not DATA/INFERENCE' % i)
    mids = set()
    for m in d.get('marks', []):
        i = m.get('id')
        if not i or i in mids:
            bad.append('mark id %r empty or repeated' % i)
        mids.add(i)
        k = m.get('kind')
        if k not in KINDS:
            bad.append('%s: kind %r' % (i, k))
        if k in ('key_vendor', 'key_prefix_version') and not m.get('key'):
            bad.append('%s: no key' % i)
        if k == 'key_prefix_version' and not m.get('marker'):
            bad.append('%s: no marker' % i)
        if k == 'any_key' and not 1 <= len(m.get('keys', [])) <= 4:
            bad.append('%s: any_key needs 1..4 keys' % i)
        if not m.get('text') or not tagged(m.get('src')):
            bad.append('%s: text missing or src not DATA/INFERENCE' % i)
    if len(d.get('marks', [])) > 8:
        bad.append('more than 8 marks (sid_out.mark_hit)')
    pids = [p.get('id') for p in d.get('preboot', [])]
    if len(set(pids)) != len(pids) or any(not p.get('value') or not tagged(p.get('src')) for p in d.get('preboot', [])):
        bad.append('preboot ids repeated, a value empty or a src untagged')
    for o in d.get('ouis', []):
        if not OUI.match(o.get('oui', '')) or not (o.get('vendor') or o.get('name')) or not tagged(o.get('src')):
            bad.append('oui %r: XX:XX:XX upper case, a vendor or a name, a tagged src' % o.get('oui'))
    return bad


def check_vendors(d, kb):
    bad = []
    for m in d.get('marks', []):
        if m.get('vendor') not in kb:
            bad.append('mark %s names vendor %r, not a kb.json vendor' % (m.get('id'), m.get('vendor')))
    for o in d.get('ouis', []):
        if o.get('vendor') is not None and o['vendor'] not in kb:
            bad.append('oui %s names vendor %r, not a kb.json vendor' % (o.get('oui'), o['vendor']))
    return bad


def check_user(d):
    bad = []
    for m in d.get('marks', []):
        keys = [m.get('key')] + list(m.get('keys', []))
        for k in keys:
            if not k:
                continue
            if k in USER_KEYS or (m.get('kind') == 'key_prefix_version' and any(u.startswith(k) for u in USER_KEYS)):
                bad.append('mark %s keys on %r, a USER-class value (it must never decide a maker)' % (m.get('id'), k))
            if k in GUARDED_KEYS and not m.get('without'):
                bad.append('mark %s keys on %r, which `sfp_i2c -g` writes for a user\'s LOID, without a `without` guard' %
                           (m.get('id'), k))
    return bad


def check_maps(d):
    bad, seen_m, seen_h = [], {}, {}
    for b in d.get('boards', []):
        for m in b.get('mtdparts_k', []):
            t = tuple(m)
            if t in seen_m:
                bad.append('boards %s and %s share the flash map %s' % (seen_m[t], b.get('id'), list(t)))
            seen_m[t] = b.get('id')
        for h in b.get('uboot_sha256', []):
            if h in seen_h:
                bad.append('boards %s and %s share a U-Boot sha256' % (seen_h[h], b.get('id')))
            seen_h[h] = b.get('id')
    return bad


def check_real(d, real):
    rows = {b['id']: set(b.get('uboot_sha256', [])) for b in d.get('boards', [])}
    top = os.path.dirname(os.path.abspath(real)) if real else None
    want = []
    if real:
        want += [('sps', p, None) for p in [os.path.join(real, 'mtd0_uboot.bin')] + sorted(glob.glob(os.path.join(real, 'spare', 'spare_mtd0*.bin')))]
        want += [('sps', p, None) for p in sorted(glob.glob(os.path.join(top, 'external_repos', '*_alcatel_lucent-lantiq_falcon', 'mtd', 'mtd0')))]
        want += [('tw', os.path.join(top, 'fw_zyxel.bin'), 384 * 1024)]
    bad, done, skipped = [], 0, []
    for row, p, n in want:
        if not os.path.isfile(p):
            skipped.append(p)
            continue
        b = open(p, 'rb').read()
        if n:
            b = b[:n]
        h = hashlib.sha256(b).hexdigest()
        done += 1
        if h not in rows.get(row, ()):
            bad.append('%s: sha256 %s… is not row %s\'s' % (p, h[:12], row))
    return bad, done, skipped


def run(d, kb, real, verbose=True):
    res = {}
    res['shape'] = check_shape(d)
    res['vendors'] = check_vendors(d, kb)
    res['user'] = check_user(d)
    res['maps'] = check_maps(d)
    if real is not None:
        b, done, skipped = check_real(d, real)
        res['real'] = b
        if verbose:
            for s in skipped:
                print('     real: SKIPPED (absent) %s' % s)
            if not done:
                print('SKIP real: no dump present (nothing measured)')
                res.pop('real')
            else:
                print('     real: %d file(s) hashed' % done)
    if verbose:
        for k, v in res.items():
            print('%s %s%s' % ('ok  ' if not v else 'FAIL', k, '' if not v else ': ' + '; '.join(v[:6])))
    return res


def selftest(d, kb):
    cases = []
    x = copy.deepcopy(d); x['marks'].append({'id': 'bad', 'vendor': 'HWTC', 'kind': 'key_vendor', 'key': 'nSerial', 'text': 't',
                                            'src': 'DATA: t'}); cases.append(('user', x))
    x = copy.deepcopy(d); x['marks'][0]['vendor'] = 'ZZZZ'; cases.append(('vendors', x))
    x = copy.deepcopy(d); [m.pop('without', None) for m in x['marks']]; cases.append(('user', x))
    x = copy.deepcopy(d); x['boards'][0]['uboot_sha256'] = []; x['boards'][0]['mtdparts_k'] = []; cases.append(('shape', x))
    x = copy.deepcopy(d); x['boards'][0]['src'] = 'measured once'; cases.append(('shape', x))
    x = copy.deepcopy(d); x['boards'][1]['mtdparts_k'] = copy.deepcopy(x['boards'][0]['mtdparts_k']); cases.append(('maps', x))
    x = copy.deepcopy(d); x['ouis'][0]['oui'] = 'e8:68:19'; cases.append(('shape', x))
    bad = 0
    for clause, x in cases:
        r = run(x, kb, None, verbose=False)
        if not r.get(clause):
            print('BROKEN PROBE: selftest — a planted bad table passed clause %s' % clause)
            bad += 1
    if run(d, kb, None, verbose=False) != {'shape': [], 'vendors': [], 'user': [], 'maps': []}:
        print('BROKEN PROBE: selftest — the shipped table fails')
        bad += 1
    print('selftest: %d planted cases, %d wrong' % (len(cases), bad))
    return bad == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--real')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    try:
        d = json.load(open(STICKS, encoding='utf-8'))
        kb = json.load(open(KB, encoding='utf-8'))['vendors']
    except (OSError, ValueError, KeyError) as e:
        print('sticks_check: BROKEN PROBE: %s' % e)
        return 2
    if not selftest(d, kb):
        return 2
    if a.selftest:
        return 0
    res = run(d, kb, a.real)
    return 1 if any(res.values()) else 0


if __name__ == '__main__':
    sys.exit(main())
