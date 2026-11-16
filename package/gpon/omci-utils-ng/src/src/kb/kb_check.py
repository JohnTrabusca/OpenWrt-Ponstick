#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""kb_check.py — the gate of omci-utils-ng's ONE knowledge base, src/kb/kb.json (E4, W676; port_scoping/isp_compat/
E4_knowledge_base.md). TEST ONLY.

    kb_check.py [--ucode "<qemu> … ucode …"] [--luci DIR] [--root DIR] [--sites] [--selftest]

CLAUSES (each prints one line; rc 1 if any fails):
  shape     kb.json: kb == 1; every vendor id 4 printable characters with a name and a source (DATA… / INFERENCE…); every
            owners row a [from, to] class range naming a known vendor or an owner text; vendor_specific [from, to] pairs.
            (TASKS #672, W975: the virtual-ME `layouts` — and this clause's checks of them, and the `layouts` / `profiles`
            clauses — went with the shipped virtual MEs, the rule files and the provider profiles.)
            TASKS #642 (W873): `olt_keyed_classes` — [from, to] ranges below olt_keyed_from, each with a source — is held to
            the owners rows: a class below olt_keyed_from whose rows give it TWO meanings (two makers, or a maker and an owner
            text) must be listed (it is keyed to the OLT's maker), and a listed class must have two (never keyed by guess).
  owners    (--ucode, W873) kb.uc ITSELF, run by the target's ucode: class_owner / olt_keyed over the case table OWNER_CASES
            (each keyed class below olt_keyed_from with every maker its rows name, the OLT unknown and another maker's OLT;
            controls on either side) — and every keyed class below olt_keyed_from must HAVE its cases there (a new keyed class
            needs its cases written, not generated)
  names     (W695) g988_names: class keys of G.988 STANDARD classes (never in vendor_specific), non-empty names, a source
            text; every name src/trace/trace_dec.c's class_names[] gives a standard class (what omci_trace and the MIB page
            print) is kb.json's name of it — one vocabulary (gen_g988_names.py writes the table; its --check re-derives the
            other half from Lantiq's header when that local clone is present).
  tables    no second vendor table: every ucode / JavaScript / C / header source of omci-utils-ng (src/, the KB itself, the
            tests and the generated recipe header excluded) and, with --luci, luci-app-gpon's htdocs/ and root/ hold no place
            where two or more KB vendor ids (as 'HWTC' / "HWTC" / HWTC: keys, or their 8-hex form) sit within three lines —
            the shape of a vendor table (an id in a help text or a rule condition is not: unquoted, no key). Unit tests
            (*_test.c / *test.c) are fixtures, not tables. The persona library (src/presets/*.json: the identity texts
            of provider boxes, W1189) is not a vendor table (D17) and is not scanned (JSON is no scanned source).
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NG = os.path.dirname(os.path.dirname(HERE))
KB = os.path.join(HERE, 'kb.json')
SRC_EXT = ('.uc', '.js', '.c', '.h')
SKIP_DIRS = {'test', 'tests', 'sbx', 'sandbox', '__pycache__', 'kb'}
# TASKS #642 (W851; DATA: CIG libmib 3FE49717AOCK38 MIB_AluIsTableOnCurVersion @0x16670): the Nokia classes that are other MEs
# on other ALU OLT releases — 65281 / 65291 / 65293 on release 4.6, 65308 from 4.8 on
RELEASE_CLASSES = (65281, 65291, 65293, 65308)
ALU_RELEASES = {'4.6': '-r46', '4.8+': '-r48', 'not 4.6': None}
# TASKS #642 (W873): what kb.uc must answer — written by hand from the owners rows' SOURCES (never computed from kb.json, so a
# wrong row or a wrong reader both fail): (class, the OLT's vendor id or None) -> class_owner, olt_keyed
OWNER_CASES = [
    # 250: ZTE's extended IP host config (ISPC12), Ericsson's optical module monitor (CIG libmib ErcOptMonitor), HPNA's network
    # device info (CIG, CUSTOMER UOC only: an owner text, never applied)
    (250, 'ZTEG', 'ZTE', True), (250, 'ENTR', 'Ericsson', True), (250, None, 'vendor-specific', True),
    (250, 'HWTC', 'vendor-specific', True), (250, 'ALCL', 'vendor-specific', True),
    # 251: ZTE's HG config (ISPC12 §7) / HPNA's network diagnostic result
    (251, 'ZTEG', 'ZTE', True), (251, None, 'vendor-specific', True), (251, 'ENTR', 'vendor-specific', True),
    # 253 / 254: ZTE's extended PPTP Ethernet UNI / extended VLAN tagging data 2 (ISPC12) / HPNA's COAX / network PM
    (253, 'ZTEG', 'ZTE', True), (253, None, 'vendor-specific', True), (253, 'ALCL', 'vendor-specific', True),
    (254, 'ZTEG', 'ZTE', True), (254, None, 'vendor-specific', True), (254, 'HWTC', 'vendor-specific', True),
    # controls: one meaning below olt_keyed_from — its first row for every OLT; olt_keyed_from up — the OLT's maker only
    (242, None, 'ZTE', False), (242, 'HWTC', 'ZTE', False), (252, None, 'vendor-specific', False),
    (350, 'ZTEG', 'Huawei', False), (60007, None, 'Alphion', False), (81, None, None, False),
    (65296, 'ALCL', 'Nokia (Alcatel-Lucent)', True), (65296, 'ZTEG', 'ZTE', True), (65296, None, 'vendor-specific', True),
    (65530, 'HWTC', 'vendor-specific', True),
]
GENERATED = ('GENERATED by src/vlan_me/gen_vi_isp.py',   # vlan_injector's compiled-in recipes
             'GENERATED by src/kb/gen_kb_ids.py',       # our omcid's OLT vendor ids (#375)
             'GENERATED by src/stick_id/gen_sticks.py')  # omng stick_id's tables: kb.json's vendor names (#640, W847)


def load_kb():
    try:
        d = json.load(open(KB, encoding='utf-8'))
    except (OSError, ValueError) as e:
        print('kb_check: BROKEN PROBE: cannot read %s (%s)' % (KB, e))
        sys.exit(2)
    return d


def check_shape(d):
    bad = []
    if d.get('kb') != 1:
        bad.append('kb is not 1')
    v = d.get('vendors') or {}
    for k, r in v.items():
        if not re.match(r'^[\x21-\x7e]{4}$', k):
            bad.append('vendor id %r is not 4 printable characters' % k)
        if not isinstance(r, dict) or not r.get('name'):
            bad.append('vendor %s has no name' % k)
        elif not re.match(r'^(DATA|INFERENCE)\b', r.get('src', '')):
            bad.append('vendor %s does not say where it comes from (src: DATA… / INFERENCE…)' % k)
    for o in d.get('owners') or []:
        if not (isinstance(o.get('from'), int) and isinstance(o.get('to'), int) and 0 <= o['from'] <= o['to'] <= 65535):
            bad.append('owners row %r is not a class range' % o)
        if (o.get('vendor') not in v) == (not o.get('owner')):
            bad.append('owners row %r names neither a known vendor nor an owner text' % o)
        if not re.match(r'^(DATA|INFERENCE)\b', o.get('src', '')):
            bad.append('owners row %r has no source' % o)
    if not isinstance(d.get('olt_keyed_from'), int):
        bad.append('olt_keyed_from (the first class whose owner depends on the OLT) is missing')
    vs = d.get('vendor_specific') or []
    if not vs or not all(isinstance(x, list) and len(x) == 2 and 0 <= x[0] <= x[1] <= 65535 for x in vs):
        bad.append('vendor_specific is not a list of [from, to] class ranges')
    bad += check_keyed(d)
    return bad


def keyed(d, cls):
    """kb.uc olt_keyed: olt_keyed_from up, and the classes olt_keyed_classes lists below it"""
    return cls >= d.get('olt_keyed_from', 65280) or any(r['from'] <= cls <= r['to'] for r in d.get('olt_keyed_classes') or []
                                                         if isinstance(r, dict) and isinstance(r.get('from'), int))


def meanings(d, cls):
    """the meanings the owners rows give a class: a maker (by name: two ids of one brand are one maker) or an owner text"""
    v = d.get('vendors') or {}
    out = []
    for o in d.get('owners') or []:
        if o['from'] <= cls <= o['to']:
            m = ('maker', v[o['vendor']]['name']) if o.get('vendor') in v else ('text', o.get('owner'))
            if m not in out:
                out.append(m)
    return out


def check_keyed(d):
    """TASKS #642 (W873): olt_keyed_classes is the list of the classes below olt_keyed_from that collide — no more, no less"""
    bad = []
    lo = d.get('olt_keyed_from', 65280)
    ks = d.get('olt_keyed_classes')
    if not isinstance(ks, list):
        return ['olt_keyed_classes (the colliding classes below olt_keyed_from) is missing']
    if not re.match(r'^(DATA|INFERENCE)\b', d.get('olt_keyed_classes_src', '')):
        bad.append('olt_keyed_classes_src does not say where the list comes from')
    for r in ks:
        if not (isinstance(r, dict) and isinstance(r.get('from'), int) and isinstance(r.get('to'), int) and
                0 <= r['from'] <= r['to'] < lo):
            bad.append('olt_keyed_classes row %r is not a class range below olt_keyed_from' % (r,))
            continue
        if not re.match(r'^(DATA|INFERENCE)\b', r.get('src', '')):
            bad.append('olt_keyed_classes row %d-%d has no source' % (r['from'], r['to']))
        for c in range(r['from'], r['to'] + 1):
            if len(meanings(d, c)) < 2:
                bad.append('ME %d is keyed to the OLT (olt_keyed_classes) but the owners rows give it %d meaning(s): %r' %
                           (c, len(meanings(d, c)), meanings(d, c)))
    cls = sorted({c for o in d.get('owners') or [] if isinstance(o.get('from'), int) and isinstance(o.get('to'), int)
                  for c in range(o['from'], min(o['to'], lo - 1) + 1)})
    for c in cls:
        if len(meanings(d, c)) >= 2 and not keyed(d, c):
            bad.append('ME %d has %d meanings in the owners rows (%s) but is not in olt_keyed_classes: below olt_keyed_from the '
                       'first row would name it for every OLT' % (c, len(meanings(d, c)), ', '.join(m[1] for m in meanings(d, c))))
    return bad


def check_owners(d, ucode, dist=None):
    """W873: kb.uc's answers under the target's ucode, case by case; every keyed class below olt_keyed_from has its cases.
    dist (#658 F7, W910): the knowledge base AS SHIPPED (kb_dist.py's file) — kb.uc then reads that one, beside a copy of it"""
    bad = []
    lo = d.get('olt_keyed_from', 65280)
    v = d.get('vendors') or {}
    have = {}
    for c, olt, _o, _k in OWNER_CASES:
        have.setdefault(c, set()).add(olt)
    for r in d.get('olt_keyed_classes') or []:
        for c in range(r['from'], r['to'] + 1):
            want = {None} | {o['vendor'] for o in d.get('owners') or [] if o['from'] <= c <= o['to'] and o.get('vendor') in v}
            miss = want - have.get(c, set())
            if miss:
                bad.append('ME %d is keyed below olt_keyed_from but OWNER_CASES has no case for the OLT %s' % (
                    c, ', '.join(sorted('unknown' if x is None else x for x in miss))))
    with tempfile.TemporaryDirectory(prefix='kb_check.') as t:
        kbuc = os.path.join(HERE, 'kb.uc')
        if dist:
            kbuc = os.path.join(t, 'kb.uc')
            shutil.copy(os.path.join(HERE, 'kb.uc'), kbuc)
            shutil.copy(dist, os.path.join(t, 'kb.json'))
        s = os.path.join(t, 'owners.uc')
        open(s, 'w').write("const K = loadfile(%s)();\nconst C = %s;\nlet out = [];\nfor (let c in C)\n"
                           "\tpush(out, [ c[0], c[1], K.class_owner(c[0], c[1]), K.olt_keyed(c[0]) ]);\n"
                           "print(sprintf('%%J', { ok: K.ok, out: out }), '\\n');\n" % (
                               json.dumps(kbuc), json.dumps([[c, o] for c, o, _a, _b in OWNER_CASES])))
        p = subprocess.run(ucode.split() + [s], capture_output=True, text=True, timeout=120)
    try:
        r = json.loads(p.stdout)
    except ValueError:
        print('kb_check: BROKEN PROBE: ucode did not answer the owners cases (rc %d): %s' % (p.returncode, p.stderr[-300:]))
        sys.exit(2)
    if not r.get('ok') or len(r.get('out') or []) != len(OWNER_CASES):
        print('kb_check: BROKEN PROBE: kb.uc read no kb.json, or answered %d of %d cases' % (len(r.get('out') or []), len(OWNER_CASES)))
        sys.exit(2)
    for (c, olt, want, wk), got in zip(OWNER_CASES, r['out']):
        if got[2] != want or got[3] != wk:
            bad.append('ME %d with the OLT %s: kb.uc says owner %r keyed %r, the case says %r %r' % (
                c, olt or 'unknown', got[2], got[3], want, wk))
    return bad


def check_names(d):
    """W695: kb.json g988_names — standard classes only, named; trace_dec.c's names of standard classes are kb.json's"""
    bad = []
    names = d.get('g988_names')
    vs = d.get('vendor_specific') or []
    if not isinstance(names, dict) or len(names) < 100:
        return ['g988_names is missing or holds fewer than 100 names (%r)' % (type(names).__name__)], 0
    if not re.match(r'^(DATA|INFERENCE)\b', d.get('g988_names_src', '')):
        bad.append('g988_names_src does not say where the names come from')
    for k, n in names.items():
        if not re.match(r'^[1-9][0-9]*$', k) or int(k) > 65535 or any(a <= int(k) <= b for a, b in vs):
            bad.append('g988_names %r is not a G.988 standard class' % k)
        if not isinstance(n, str) or not n.strip() or n != ' '.join(n.split()):
            bad.append('g988_names %s: %r is not a name' % (k, n))
    tr = os.path.join(NG, 'src', 'trace', 'trace_dec.c')
    src = open(tr, encoding='utf-8').read()
    i = src.index('class_names[]')
    t = {int(m.group(1)): m.group(2) for m in re.finditer(r'\{\s*(\d+)u?,\s*"((?:[^"\\]|\\.)*)"\s*\}', src[i:src.index('};', i)])}
    if len(t) < 50:
        print('kb_check: BROKEN PROBE: %d names read from %s' % (len(t), tr))
        sys.exit(2)
    nt = 0
    for c, n in sorted(t.items()):
        if any(a <= c <= b for a, b in vs):
            continue
        nt += 1
        if names.get(str(c)) != n:
            bad.append('ME %d: trace_dec.c prints %r, kb.json g988_names says %r' % (c, n, names.get(str(c))))
    return bad, nt


def id_patterns(d):
    ids = sorted(d.get('vendors') or {})
    hexes = [i.encode().hex() for i in ids]
    alt = '|'.join(re.escape(x) for x in ids + hexes)
    # a quoted id ('HWTC', "48575443") or an id used as an object key (HWTC:)
    return re.compile(r'''(?:['"](%s)['"])|(?:\b(%s)\s*:)''' % (alt, '|'.join(re.escape(x) for x in ids)), re.I)


def scan_text(text, rx):
    """-> [(line, ids)] the places with >= 2 distinct ids within 3 lines (one per window start, overlapping windows merged)"""
    lines = text.split('\n')
    hits = [set(m.group(1) or m.group(2) for m in rx.finditer(l)) for l in lines]
    hits = [set(x.upper() if len(x) == 4 else bytes.fromhex(x).decode('latin-1').upper() for x in h) for h in hits]
    out, i = [], 0
    while i < len(lines):
        w = set().union(*hits[i:i + 3])
        if hits[i] and len(w) >= 2:
            out.append((i + 1, sorted(w)))
            i += 3
            while i < len(lines) and hits[i]:
                i += 1
            continue
        i += 1
    return out


def files_of(top):
    for dp, dn, fn in os.walk(top):
        dn[:] = [x for x in dn if x not in SKIP_DIRS]
        for f in fn:
            if re.search(r'(^|_)test\.c$', f):              # a unit test (vi_test.c, rules_test.c, …): its fixtures
                continue
            if f.endswith(SRC_EXT) or (f.startswith('luci.') and '/rpcd/' in dp):
                yield os.path.join(dp, f)


def scan(d, roots):
    rx = id_patterns(d)
    found, n = [], 0
    for r in roots:
        for p in sorted(files_of(r)):
            t = open(p, encoding='utf-8', errors='replace').read()
            n += 1
            if any(g in t[:400] for g in GENERATED):
                continue
            for line, ids in scan_text(t, rx):
                found.append((p, line, ids))
    return found, n


def selftest(d):
    rx = id_patterns(d)
    cases = [
        ("const V = { HWTC: 'Huawei', ZTEG: 'ZTE' };", 1),
        ('\t{ "48575443", "HWTC", "huawei", HUAWEI },\n\t{ "5a544547", "ZTEG", "zte", ZTE },', 1),
        ("const O = { '48575443': 'HWTC', '414c434c': 'ALCL' };", 1),
        ("const M = { huawei: 'HWTC',\n zte: 'ZTEG' };", 1),
        ("T(o, _('The code: HWTC Huawei, ZTEG ZTE, ALCL Nokia'));", 0),
        ("    when   olt.vendor = HWTC\n    when   olt.vendor = ZTEG", 0),
        ("if (v == 'HWTC') x();", 0),
    ]
    ok = True
    for text, want in cases:
        got = len(scan_text(text, rx))
        if got != want:
            print('kb_check: BROKEN PROBE: selftest %r found %d table(s), expected %d' % (text[:50], got, want))
            ok = False
    return ok


PROFILE_WHEN = re.compile(r'^\s*#?\s*when\s+olt\.vendor\s*(?:=|!=)\s*([^\s#]+)', re.M)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ucode', default='')
    ap.add_argument('--dist', default='', help='the shipped kb.json (kb_dist.py): the owners clause reads it through kb.uc')
    ap.add_argument('--luci', default='')
    ap.add_argument('--root', default=NG)
    ap.add_argument('--sites', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    d = load_kb()
    if not selftest(d):
        return 2
    # W873: the keyed-list rule's own planted cases — an unlisted collision and a listed class with one meaning are found,
    # a listed collision (a maker and an owner text) and a one-meaning class that is not listed are not
    base = {'olt_keyed_from': 65280, 'olt_keyed_classes_src': 'DATA: planted', 'vendors': d.get('vendors') or {}}
    kc = [([{'from': 9, 'to': 9, 'vendor': 'ZTEG'}, {'from': 9, 'to': 9, 'vendor': 'ENTR'}], [], 1),
          ([{'from': 9, 'to': 9, 'vendor': 'ZTEG'}], [{'from': 9, 'to': 9, 'src': 'DATA: x'}], 1),
          ([{'from': 9, 'to': 9, 'vendor': 'ZTEG'}, {'from': 9, 'to': 9, 'owner': 'X'}], [{'from': 9, 'to': 9, 'src': 'DATA: x'}], 0),
          ([{'from': 9, 'to': 9, 'vendor': 'ZTEG'}, {'from': 9, 'to': 9, 'vendor': 'ZTEG'}], [], 0),
          ([{'from': 65300, 'to': 65300, 'vendor': 'ZTEG'}, {'from': 65300, 'to': 65300, 'vendor': 'ALCL'}], [], 0)]
    for rows, ks, want in kc:
        got = len(check_keyed(dict(base, owners=rows, olt_keyed_classes=ks)))
        if got != want:
            print('kb_check: BROKEN PROBE: keyed selftest %r / %r found %d, expected %d' % (rows, ks, got, want))
            return 2
    if a.selftest:
        print('kb_check: selftest OK (7 planted table cases, 5 keyed-list cases)')
        return 0
    roots = [os.path.join(a.root, 'src')]
    luci = a.luci if a.luci and os.path.isdir(a.luci) else None
    if luci:
        roots += [os.path.join(luci, 'htdocs'), os.path.join(luci, 'root')]
    found, n = scan(d, roots)
    if n == 0:
        print('kb_check: BROKEN PROBE: the table scan read no file under %s' % roots)
        return 2
    if a.sites:
        for p, line, ids in found:
            print('%s:%d %s' % (os.path.relpath(p, os.path.dirname(a.root)), line, ' '.join(ids)))
        print('kb_check: %d vendor table site(s) in %d files%s' % (len(found), n, '' if luci else ' (luci-app-gpon NOT scanned)'))
        return 0
    fail = False
    bad = check_shape(d)
    print('kb_check shape: %s (%d vendors, %d owner rows)' % ('OK' if not bad else 'FAIL: ' + '; '.join(bad),
          len(d.get('vendors') or {}), len(d.get('owners') or [])))
    fail |= bool(bad)
    bad, nt = check_names(d)
    print('kb_check names: %s (%d G.988 names, %d of them as trace_dec.c prints them)' % ('OK' if not bad else 'FAIL: ' + '; '.join(bad),
          len(d.get('g988_names') or {}), nt))
    fail |= bool(bad)
    if a.ucode:
        bad = check_owners(d, a.ucode, a.dist or None)
        print('kb_check owners: %s (%d cases, kb.uc under the target\'s ucode on %s; keyed below %d: %s)' % (
            'OK' if not bad else 'FAIL: ' + '; '.join(bad), len(OWNER_CASES),
            'the shipped kb.json' if a.dist else 'the source kb.json', d.get('olt_keyed_from', 65280),
            ', '.join('%d-%d' % (r['from'], r['to']) if r['from'] != r['to'] else '%d' % r['from']
                      for r in d.get('olt_keyed_classes') or [])))
        fail |= bool(bad)
    else:
        print('kb_check owners: NOT checked (no --ucode: kb.uc needs the target\'s ucode) — NOT a pass of that clause')
    print('kb_check tables: %s (%d files scanned%s)' % (
        'OK, no second vendor table' if not found else 'FAIL: a vendor table outside kb.json: ' +
        '; '.join('%s:%d %s' % (os.path.relpath(p, os.path.dirname(a.root)), l, '/'.join(i)) for p, l, i in found),
        n, '' if luci else '; luci-app-gpon NOT scanned — NOT a pass of that part'))
    fail |= bool(found)
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
