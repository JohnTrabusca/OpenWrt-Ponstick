#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""gen_me_table.py — the managed-entity table the MIB viewer ships on the unit (TASKS #520): src/mib/me751.json.

    gen_me_table.py [--check | --selftest]   (--check: rc 1 when the committed me751.json is not what the sources give)

SOURCES (no hand-typed G.988 reading):
  · src/omcid/me_desc/omcid751_me.json — the 7.5.1 omcid's OWN compiled tables, extracted from stock2's binary by medesc.py (per
    class its name and flags, per attribute name, byte size, property string, format, OMCC-version mask);
  · src/trace/trace_dec.c's class_names[] — the G.988 names the OMCI recording's reader prints (one table for both tools);
  · src/omcid/me_desc/omcid819_later.json — TASKS #629: the later-G.988 attributes OUR omcid adds (MaxLinear omcid 8.19.3's
    records): `append` rows join the class's list (our omcid's meg prints them); an `a4` layout is published as the class's
    "a4" list (ME 336 at OMCC 0xA4 / 0xB4, where our omcid registers it — mib.uc reads it at those versions);
  · src/mib/attr_names.json — W860: the attribute names omcid CUT at its 25-character name field (DESC_MAX_NAME_LEN), each with
    its full name and the source it is cited from. Published per class as "g988_attrs" {"<n>": full name}; the "attrs" rows keep
    omcid's own text (its meg prints it, mib.uc's layout.table check compares it, other tools key on it).
    REFUSES (rc 1, so `--check` and mib_test's `sources` fail): an omcid name longer than the width (the width is wrong); an
    attribute name of exactly the width — the only length a cut leaves — in no list of attr_names.json (cut / whole /
    unsourced); a row whose "omcid" text is not omcid's name at that place any more; a "full" name that fits the width (it was
    not cut by it); a class name of exactly the width without a G.988 name (the page would show only the cut one).
OUTPUT (compact JSON, one line): {"source", "md5" (of the omcid binary medesc read), "classes": {"<class>": {"name": omcid's
name, "g988": the G.988 name or null, "flags": omcid's class flags (bit 0 = not uploaded, bit 1 = has an alarm bitmap),
"attrs": [[name, size, props, format, omcc_mask], …] (attribute k = entry k-1), "a4": the same for the OMCC 0xA4 / 0xB4
layout, when the class has one, "g988_attrs": {"<n>": full name} for the attributes omcid cut (W860; only on those classes)}},
"g988_only": {"<class>": name} (classes the recording names that omcid does not define: a ghost node of the page is named by
them)}.
  --selftest: each refusal above on a mutated copy of the inputs must fire (rc 1 when one does not).
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DESC = os.path.join(HERE, '..', 'omcid', 'me_desc', 'omcid751_me.json')
TRACE = os.path.join(HERE, '..', 'trace', 'trace_dec.c')
LATER = os.path.join(HERE, '..', 'omcid', 'me_desc', 'omcid819_later.json')
NAMES = os.path.join(HERE, 'attr_names.json')
OUT = os.path.join(HERE, 'me751.json')


def g988_names():
    src = open(TRACE, encoding='utf-8').read()
    i = src.index('class_names[]')
    j = src.index('};', i)
    return {int(m.group(1)): m.group(2) for m in re.finditer(r'\{\s*(\d+)u?,\s*"((?:[^"\\]|\\.)*)"\s*\}', src[i:j])}


def cut_names(classes, names):
    """W860 -> {class: {n: full name}}; raises SystemExit on every case the docstring's REFUSES lists"""
    w = names['width']
    lists = {k: names.get(k, {}) for k in ('cut', 'whole', 'unsourced')}
    out = {}
    every = [(k, tag, str(j + 1), row[0]) for k, v in classes.items()
             for tag, rows in [('', v['attrs'])] + ([(' a4', v['a4'])] if 'a4' in v else []) for j, row in enumerate(rows)]
    for k, tag, n, nm in every:                       # first: a name past the width means the width itself is wrong
        if len(nm) > w:
            raise SystemExit('gen_me_table: class %s%s attribute %s "%s" is longer than the name width %d '
                             '(attr_names.json width is wrong)' % (k, tag, n, nm, w))
    for k, tag, n, nm in every:
        if len(nm) == w and not any(n in lists[x].get(k, {}) for x in lists):
            raise SystemExit('gen_me_table: class %s%s attribute %s "%s" is %d characters, omcid\'s name width: cut or '
                             'not? Add it to attr_names.json (cut with a cited full name, whole or unsourced)' % (k, tag, n, nm, w))
    for k, v in classes.items():
        if len(v['name']) == w and not v.get('g988'):
            raise SystemExit('gen_me_table: class %s "%s" is %d characters (omcid\'s width) and has no G.988 name in trace_dec.c '
                             'class_names[]: the page would show only omcid\'s' % (k, v['name'], w))
    for x, per in lists.items():
        for k, rows in per.items():
            for n, e in rows.items():
                cur = classes.get(k, {}).get('attrs', [])
                if not (0 < int(n) <= len(cur)) or cur[int(n) - 1][0] != e['omcid']:
                    raise SystemExit('gen_me_table: attr_names.json %s %s/%s "%s" is not omcid\'s name there any more (%s)' % (
                        x, k, n, e['omcid'], cur[int(n) - 1][0] if 0 < int(n) <= len(cur) else 'no such attribute'))
                if x == 'cut':
                    if len(e['full']) <= w or not e.get('src'):
                        raise SystemExit('gen_me_table: attr_names.json cut %s/%s: the full name "%s" fits the width %d, or no '
                                         'source is cited' % (k, n, e['full'], w))
                    out.setdefault(k, {})[n] = e['full']
    return out


def build(names=None):
    d = json.load(open(DESC, encoding='utf-8'))
    later = json.load(open(LATER, encoding='utf-8'))
    names = names if names is not None else json.load(open(NAMES, encoding='utf-8'))
    app, a4 = later.get('append', {}), later.get('a4', {})
    g = g988_names()
    classes = {}
    row = lambda a: [a['name'], a['size'], a['prop'], a['fmt'], a['omcc_mask']]
    for k in sorted(d['classes'], key=int):
        v = d['classes'][k]
        attrs = sorted(v['attrs'], key=lambda a: a['n']) + list(app.get(k, []))
        classes[k] = {'name': v['name'], 'g988': g.get(int(k)), 'flags': v['flags'], 'attrs': [row(a) for a in attrs]}
        if [a['n'] for a in attrs] != list(range(1, len(attrs) + 1)):
            raise SystemExit('gen_me_table: class %s: attribute numbers (+ omcid819_later.json) are not 1..n' % k)
        if k in a4:
            if [a['n'] for a in a4[k]['attrs']] != list(range(1, len(a4[k]['attrs']) + 1)):
                raise SystemExit('gen_me_table: class %s a4 layout: attribute numbers are not 1..n' % k)
            classes[k]['a4'] = [row(a) for a in a4[k]['attrs']]
    if not set(app) <= set(classes) or not set(a4) <= set(classes):
        raise SystemExit('gen_me_table: omcid819_later.json names a class omcid751_me.json does not have')
    for k, full in cut_names(classes, names).items():
        classes[k]['g988_attrs'] = full
    only = {str(c): n for c, n in sorted(g.items()) if str(c) not in classes}
    doc = {'source': d['source'], 'md5': d['md5'], 'classes': classes, 'g988_only': only}
    return json.dumps(doc, separators=(',', ':'), sort_keys=False) + '\n'


def selftest():
    """every refusal of cut_names must fire on a mutated copy of attr_names.json, and the real one must pass"""
    base = json.load(open(NAMES, encoding='utf-8'))
    build(base)                                         # the control: the real inputs pass
    def m_drop_cut(x): del x['cut']['5']
    def m_drop_whole(x): del x['whole']['341']
    def m_drop_unsourced(x): del x['unsourced']['349']
    def m_width_short(x): x['width'] = 24
    def m_stale(x): x['cut']['5']['2']['omcid'] = 'Expected plug-in unit'
    def m_fits(x): x['cut']['133']['1']['full'] = 'Restore power timer'
    def m_nosrc(x): x['cut']['133']['1']['src'] = ''
    muts = [(m_drop_cut, 'Add it to attr_names.json'), (m_drop_whole, 'Add it to attr_names.json'),
            (m_drop_unsourced, 'Add it to attr_names.json'), (m_width_short, 'longer than the name width'),
            (m_stale, "not omcid's name there"), (m_fits, 'fits the width'), (m_nosrc, 'no source')]
    bad = []
    for f, why in muts:
        x = json.loads(json.dumps(base)); f(x)
        try:
            build(x); bad.append(f.__name__)
        except SystemExit as e:
            if why not in str(e): bad.append('%s (refused for another reason: %s)' % (f.__name__, e))
    # a class at the width without a G.988 name: blank one in the trace names this build reads
    global g988_names
    real = g988_names
    g988_names = lambda: {c: n for c, n in real().items() if c != 130}
    try:
        build(base); bad.append('m_class_no_g988')
    except SystemExit as e:
        if 'no G.988 name' not in str(e): bad.append('m_class_no_g988 (refused for another reason: %s)' % e)
    finally:
        g988_names = real
    print('gen_me_table: selftest %d mutants, %d survived%s' % (len(muts) + 1, len(bad), (': ' + ', '.join(bad)) if bad else ''))
    return 1 if bad else 0


def main():
    if '--selftest' in sys.argv[1:]:
        return selftest()
    txt = build()
    if '--check' in sys.argv[1:]:
        cur = open(OUT, encoding='utf-8').read() if os.path.exists(OUT) else ''
        if cur != txt:
            print('gen_me_table: %s is not what omcid751_me.json + trace_dec.c + omcid819_later.json + attr_names.json give (re-run src/mib/gen_me_table.py)' % OUT)
            return 1
        print('gen_me_table: me751.json matches its sources (%d classes)' % len(json.loads(txt)['classes']))
        return 0
    open(OUT, 'w', encoding='utf-8').write(txt)
    print('gen_me_table: wrote %s (%d bytes)' % (OUT, len(txt)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
