#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""gen_g988_names.py — the G.988 NAMES of the standard ME classes in the knowledge base, src/kb/kb.json `g988_names` (W695).

    gen_g988_names.py [--header PATH] [--check]

WHY: an OLT asks for a class omcid does not have (r605: ME 292); the assistant names WHAT it asked (`me.unknown_class` facts
`g988_name`). omcid's own table names only the ~100 classes it has; the trace reader's class_names[] names 119.

SOURCES, in priority (no hand-typed G.988 reading — G.988 itself is not in the tree):
  1. src/trace/trace_dec.c class_names[] — the names omci_trace prints and the MIB page shows (me751.json `g988`,
     `g988_only`, gen_me_table.py): one vocabulary for one class wherever the unit names it;
  2. Lantiq's omcid 4.5.0 `include/omci_types.h`, the doc comment of each `OMCI_ME_<X> = <class>` enum entry (md5
     c66e501c0d6a54f04144d361dd21c2d2: external_repos/binlex-ar_openwrt-falcon-gpon/…/gpon_omci_onu-4.5.0/include/ and
     external_repos/MrLenin_8311-lantiq-firmware/omcid/gpon_omci_onu-4.5.0/include/ are byte-identical) — every class (1)
     does not name.
KEPT: G.988 STANDARD classes only — never 0 (the header's "invalid"), never kb.json's vendor_specific ranges (a vendor class
is named by its maker: kb.json owners), never a class the header gives twice (33: "ABR traffic descriptor" and "GFR traffic
descriptor" — which one is 33 is not decidable from it). A name is the source's text with its whitespace folded.
OUTPUT: kb.json's `g988_names` {"<class>": name} (class order) and `g988_names_src`; every other byte of kb.json as it was.
--check: rc 0 kb.json holds exactly what the sources give · 1 it does not (re-run without --check) · 2 BROKEN PROBE (a
source unreadable or yielding nothing; the header is a LOCAL clone, gitignored: without it nothing is re-derived, which is
not a pass — kb_check.py's `names` clause checks the trace half on every run).
"""
import argparse, hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
NG = os.path.dirname(os.path.dirname(HERE))
KB = os.path.join(HERE, 'kb.json')
TRACE = os.path.join(NG, 'src', 'trace', 'trace_dec.c')
HEADER = os.path.join(os.path.dirname(NG), 'external_repos', 'binlex-ar_openwrt-falcon-gpon', 'package', 'network', 'services',
                      'omcid', 'src', 'gpon_omci_onu-4.5.0', 'include', 'omci_types.h')
HEADER_MD5 = 'c66e501c0d6a54f04144d361dd21c2d2'
SRC_TEXT = ('DATA (W695, gen_g988_names.py): src/trace/trace_dec.c class_names[] (the names omci_trace and the MIB page print) '
            'first, then the doc comment of each OMCI_ME_<X> = <class> entry of Lantiq omcid 4.5.0 include/omci_types.h (md5 '
            + HEADER_MD5 + ', external_repos/binlex-ar_openwrt-falcon-gpon and MrLenin_8311-lantiq-firmware: identical); '
            'standard classes only (no vendor_specific range, not 0, not 33 — the header gives it twice). G.988 itself is not '
            'in the tree: a name is the source\'s text, not the Recommendation\'s')


def trace_names():
    src = open(TRACE, encoding='utf-8').read()
    i = src.index('class_names[]')
    j = src.index('};', i)
    return {int(m.group(1)): m.group(2) for m in re.finditer(r'\{\s*(\d+)u?,\s*"((?:[^"\\]|\\.)*)"\s*\}', src[i:j])}


def header_names(path):
    raw = open(path, 'rb').read()
    md5 = hashlib.md5(raw).hexdigest()
    src = raw.decode('utf-8', 'replace')
    i = src.index('OMCI_ME_ONU_DATA = 2')
    body = src[src.rfind('enum', 0, i):src.index('};', i)]
    named = re.findall(r'/\*\*(.*?)\*/\s*(OMCI_ME_\w+)\s*=\s*(\d+)\s*,?', body, re.S)
    every = [int(v) for v in re.findall(r'OMCI_ME_\w+\s*=\s*(\d+)', body)]
    twice = {c for c in every if every.count(c) > 1}
    return {int(c): ' '.join(t.split()) for t, _, c in named if int(c) not in twice}, twice, md5


def vendor(c, ranges):
    return any(a <= c <= b for a, b in ranges)


def build(kb, header):
    ranges = kb.get('vendor_specific') or []
    if not ranges:
        print('gen_g988_names: BROKEN PROBE: kb.json has no vendor_specific ranges')
        sys.exit(2)
    t = trace_names()
    h, twice, md5 = header_names(header)
    if len(t) < 50 or len(h) < 200:
        print('gen_g988_names: BROKEN PROBE: %d trace names, %d header names' % (len(t), len(h)))
        sys.exit(2)
    if md5 != HEADER_MD5:
        print('gen_g988_names: BROKEN PROBE: %s has md5 %s, not %s (another header: read it before trusting it)' % (header, md5, HEADER_MD5))
        sys.exit(2)
    out = {}
    for c in sorted(set(t) | set(h)):
        if c == 0 or c in twice or vendor(c, ranges):
            continue
        out[str(c)] = t.get(c) or h[c]
    return out, len([c for c in out if int(c) in t])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--header', default=HEADER)
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if not os.path.isfile(a.header):
        print('gen_g988_names: BROKEN PROBE: %s is not here (a local clone: nothing re-derived — NOT a pass)' % a.header)
        return 2
    text = open(KB, encoding='utf-8').read()
    kb = json.loads(text)
    names, nt = build(kb, a.header)
    if a.check:
        ok = kb.get('g988_names') == names and kb.get('g988_names_src') == SRC_TEXT
        print('gen_g988_names: %s (%d names: %d from trace_dec.c, %d from the header)' % (
            'kb.json matches its sources' if ok else 'kb.json g988_names is NOT what the sources give (re-run gen_g988_names.py)',
            len(names), nt, len(names) - nt))
        return 0 if ok else 1
    # rewrite only the two keys, at the end of the file, one name per line (kb.json is read by people too)
    kb.pop('g988_names', None)
    kb.pop('g988_names_src', None)
    k = text.find(',\n  "g988_names_src"')               # this tool's two keys are the file's last ones
    head = text[:k] if k >= 0 else text.rstrip()
    if k < 0:
        if not head.endswith('}'):
            print('gen_g988_names: BROKEN PROBE: kb.json does not end with its object')
            return 2
        head = head[:-1].rstrip()
    rows = ',\n'.join('    %s: %s' % (json.dumps(k), json.dumps(v, ensure_ascii=False)) for k, v in names.items())
    new = head + ',\n  "g988_names_src": %s,\n  "g988_names": {\n%s\n  }\n}\n' % (json.dumps(SRC_TEXT, ensure_ascii=False), rows)
    chk = json.loads(new)
    if chk.get('g988_names') != names or {k: v for k, v in chk.items() if not k.startswith('g988_names')} != kb:
        print('gen_g988_names: BROKEN PROBE: the rewrite would change another key')
        return 2
    open(KB, 'w', encoding='utf-8').write(new)
    print('gen_g988_names: wrote %d names to %s (%d from trace_dec.c, %d from the header)' % (len(names), KB, nt, len(names) - nt))
    return 0


if __name__ == '__main__':
    sys.exit(main())
