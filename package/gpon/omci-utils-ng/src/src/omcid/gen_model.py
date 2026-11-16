#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""gen_model.py — generate src/omcid/omcid_model.c: OUR omcid's compiled-in ME model (TASKS #375, framework layer).

    python3 src/omcid/gen_model.py            (re)write omcid_model.c next to this script
    python3 src/omcid/gen_model.py --check    rc 0 iff the checked-in omcid_model.c equals what would be written (rc 1)
    python3 src/omcid/gen_model.py --binary <stock2 omcid ELF>
                                              also re-extract STOCK2_ORDER / STOCK2_ACTIONS / STOCK2_DS / STOCK2_NO_SHUTDOWN from the
                                              binary and fail (rc 1) on any difference (the embedded tables are DATA)
    python3 src/omcid/gen_model.py --later-binary <MaxLinear omcid 8.19.3 ELF>
                                              also re-read every omcid819_later.json row from 8.19.3's attribute descriptors
                                              and fail (rc 1) on any difference (md5 31a873ba… refused otherwise)

INPUTS
  · src/omcid/me_desc/omcid751_me.json — THE class/attribute authority (medesc.py's read of stock2's omcid, md5 5a40144b):
    per class its name, flags word (record+0x628) and per attribute {n, size, prop letters 'RWSAOUTPNEY', fmt, OMCC mask}.
  · the three tables below, read out of the same binary (DATA, scratch extract of 2026-10-13, re-checkable with --binary):
      STOCK2_ORDER   the me_def class-pointer table at 0x44f670 (100 pointers; class 157 is listed TWICE, same record
                     0x461d20) — the order stock2's mib_destroy (0x40c2f0) deletes classes in;
      STOCK2_ACTIONS the action slots each class record carries at +0x588 (30 words) — which OMCI actions stock2 answers;
      STOCK2_DS      each record's data size (u16 at +0x624/1572) — must equal the sum of the model's attribute sizes;
      STOCK2_NO_SHUTDOWN  the classes whose record has NO shutdown handler (+0x604 == 0): stock2's mib_me_delete
                     (0x40c1fe) then skips both the handler and the omci_hook "shutdown" of an inactive ME.
OUTPUT (omcid_model.c, PURE tier)
  · omcid_model_classes[]: every model class, sorted by class id, with its attribute metadata (prop bits, format, OMCC
    mask) — what the MIB-upload snapshot, the template loader and the consistency test read for ANY class;
  · one FALLBACK me_class per model class (attribute table at cumulative offsets, set-by-create mask from 'S', actions
    = stock2's slots ∩ {Create 4, Delete 6, Set 8, Get 9} wired to the generic handlers): the store-only stand-in the MIB
    registers for every class no handler group registers (omcid_mib.c);
  · omcid_stock2_class_order[]: STOCK2_ORDER.
  · src/omcid/me_desc/omcid819_later.json — TASKS #629: the later-G.988 attributes OUR omcid adds (DATA from MaxLinear omcid
    8.19.3's class records, the same Lantiq base): `append` rows go after stock2's last attribute of the class (its data
    size grows by their sizes: the STOCK2_DS check becomes stock2's size + the appended sizes); `a4` = a whole alternative
    layout of a class (ME 336's 12 attributes) emitted as omcid_model_a4[], which omcid_model_find returns instead of the
    stock2 class at OMCC 0xA4 / 0xB4 (omcid_omcc_a4). `--later-binary <8.19.3 omcid>` re-reads every row's descriptor. A row
    with `g988` instead of `desc` (TASKS #736, W1163: ME 347 attribute 15) is laid out from G.988 where 8.19.3's record lacks
    the attribute; --later-binary checks only the `desc` rows.
A class listed in STANDIN_UPDATE gets `.update = omcid_fb_update_<id>` (hand-written in omcid_fallback.c) — a stand-in
hardware hook for a class whose group has not landed. Empty since the equipment group registered 263 ANI-G (its
omci_api_ani_g_update, omcid_api_equip.c, replaced the framework's stand-in at the 2026-10-13 merge).
"""
import hashlib, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, 'me_desc', 'omcid751_me.json')
LATER = os.path.join(HERE, 'me_desc', 'omcid819_later.json')
LATER_MD5 = '31a873ba30f0fa85f2f37bc877ff91c5'
OUT = os.path.join(HERE, 'omcid_model.c')

PROP = 'RWSAOUTPNEY'
FMT = {'PTR': 1, 'BF': 2, 'SINT': 3, 'UINT': 4, 'STR': 5, 'ENUM': 6, 'TBL': 7}
FALLBACK_ACTIONS = {4: 'dp_create', 6: 'omcid_fb_delete', 8: 'dp_set', 9: 'omci_generic_get'}
STANDIN_UPDATE = set()

STOCK2_ORDER = [138, 263, 5, 6, 298, 160, 171, 272, 266, 268, 134, 347, 157, 84, 78, 65531, 309, 310, 311, 46, 50, 47,
                48, 79, 49, 45, 130, 281, 131, 2, 256, 133, 240, 241, 242, 243, 244, 245, 246, 247, 248, 249, 250, 251,
                252, 253, 254, 255, 329, 148, 157, 137, 136, 257, 297, 83, 11, 277, 7, 262, 280, 278, 264, 53, 349, 158,
                321, 24, 334, 425, 89, 296, 322, 312, 276, 267, 343, 51, 52, 273, 274, 341, 135, 289, 288, 287, 336,
                65530, 65529, 290, 65528, 65282, 299, 300, 301, 302, 303, 304, 305, 306]
STOCK2_ACTIONS = {
    2: [8, 9, 11, 12, 13, 14, 15], 5: [8, 9], 6: [8, 9, 25], 7: [9, 19, 20, 21, 22, 23], 11: [8, 9],
    24: [4, 6, 8, 9, 28], 45: [4, 6, 8, 9], 46: [8, 9], 47: [4, 6, 8, 9], 48: [9], 49: [8, 9, 26, 29],
    50: [8, 9, 26], 51: [4, 6, 8, 9, 28], 52: [4, 6, 8, 9, 28], 53: [8, 9, 18], 78: [4, 6, 8, 9], 79: [8, 9],
    83: [8, 9], 84: [4, 6, 8, 9], 89: [4, 6, 8, 9, 28], 130: [4, 6, 8, 9], 131: [8, 9], 133: [8, 9],
    134: [8, 9, 18], 135: [4, 6, 8, 9, 28], 136: [4, 6, 8, 9], 137: [4, 6, 8, 9], 138: [4, 6, 8, 9],
    148: [4, 6, 8, 9], 157: [4, 6, 8, 9], 158: [8, 9, 26], 160: [8, 9], 171: [4, 6, 8, 9, 26, 29],
    240: [4, 6, 8, 9], 241: [4, 6, 8, 9], 242: [4, 6, 8, 9], 243: [4, 6, 8, 9], 244: [4, 6, 8, 9],
    245: [4, 6, 8, 9], 246: [4, 6, 8, 9], 247: [4, 6, 8, 9], 248: [4, 6, 8, 9], 249: [4, 6, 8, 9],
    250: [4, 6, 8, 9], 251: [4, 6, 8, 9], 252: [4, 6, 8, 9], 253: [4, 6, 8, 9], 254: [4, 6, 8, 9],
    255: [4, 6, 8, 9], 256: [8, 9, 18, 24, 25], 257: [8, 9], 262: [8, 9], 263: [8, 9, 18], 264: [8, 9],
    266: [4, 6, 8, 9], 267: [4, 6, 8, 9, 28], 268: [4, 6, 8, 9], 272: [4, 6, 8, 9], 273: [4, 6, 8, 9],
    274: [4, 6, 8, 9], 276: [4, 6, 8, 9, 28], 277: [8, 9], 278: [8, 9], 280: [4, 6, 8, 9],
    281: [4, 6, 8, 9, 26, 29], 287: [9, 26], 288: [9, 26], 289: [9, 26], 290: [4, 6, 8, 9],
    296: [4, 6, 8, 9, 28], 297: [9], 298: [4, 6, 8, 9], 299: [4, 6, 8, 9], 300: [4, 6, 8, 9],
    301: [4, 6, 8, 9, 26, 29], 302: [4, 6, 8, 9], 303: [4, 6, 8, 9], 304: [4, 6, 8, 9], 305: [4, 6, 8, 9, 26],
    306: [4, 6, 8, 9], 309: [4, 6, 8, 9, 26, 29], 310: [4, 6, 8, 9, 29], 311: [4, 6, 8, 9, 26],
    312: [4, 6, 8, 9, 28], 321: [4, 6, 8, 9, 28], 322: [4, 6, 8, 9, 28], 329: [8, 9], 334: [4, 6, 8, 9, 28],
    336: [8, 9], 341: [4, 6, 8, 9, 28], 343: [4, 6, 8, 9, 28], 347: [8, 9, 18], 349: [4, 6, 8, 9],
    425: [4, 6, 8, 9, 28], 65282: [4, 6, 8, 9], 65528: [4, 6, 8, 9], 65529: [4, 6, 8, 9], 65530: [4, 6, 8, 9],
    65531: [4, 6, 8, 9, 26, 29],
}
STOCK2_DS = {
    2: 1, 5: 47, 6: 59, 7: 17, 11: 17, 24: 59, 45: 17, 46: 27, 47: 24, 48: 25, 49: 8, 50: 8, 51: 7, 52: 23, 53: 14,
    78: 7, 79: 10, 83: 1, 84: 26, 89: 7, 130: 45, 131: 52, 133: 22, 134: 122, 135: 19, 136: 6, 137: 4, 138: 36,
    148: 101, 157: 376, 158: 27, 160: 4, 171: 50, 240: 1, 241: 9, 242: 30, 243: 30, 244: 30, 245: 30, 246: 30,
    247: 30, 248: 30, 249: 30, 250: 30, 251: 30, 252: 30, 253: 30, 254: 30, 255: 30, 256: 71, 257: 42, 262: 4,
    263: 21, 264: 6, 266: 12, 267: 30, 268: 15, 272: 2, 273: 28, 274: 28, 276: 7, 277: 38, 278: 6, 280: 20, 281: 48,
    287: 3, 288: 37, 289: 44, 290: 15, 296: 59, 297: 129, 298: 9, 299: 54, 300: 80, 301: 33, 302: 50, 303: 35,
    304: 204, 305: 24, 306: 154, 309: 89, 310: 30, 311: 95, 312: 21, 321: 59, 322: 59, 329: 31, 334: 73, 336: 24,
    341: 27, 343: 15, 347: 236, 349: 18, 425: 129, 65282: 26, 65528: 19, 65529: 7, 65530: 41, 65531: 119,
}
STOCK2_NO_SHUTDOWN = [2, 46, 48, 131, 135, 240, 273, 274, 287, 288, 289, 297, 349]


def cstr(s):
    out = '"'
    for ch in s:
        o = ord(ch)
        if ch in '"\\':
            out += '\\' + ch
        elif 32 <= o < 127:
            out += ch
        else:
            out += '\\%03o' % o
    return out + '"'


def propbits(p):
    v = 0
    for i, ch in enumerate(p):
        if ch != '-':
            if PROP[i] != ch:
                raise SystemExit('gen_model: unexpected prop string %r' % p)
            v |= 1 << i
    return v


def verify_binary(path):
    """re-extract the three DATA tables from the stock2 ELF (LOAD0 vaddr 0x400000 at file offset 0)"""
    d = open(path, 'rb').read()
    bad = []

    def off(va):
        return va - 0x400000 if va < 0x4a263c else 0x9263c + va - 0x4a263c
    order, acts, ds, noshut = [], {}, {}, set()
    for i in range(100):
        p = struct.unpack_from('>I', d, off(0x44f670) + 4 * i)[0]
        po = off(p)
        cid = struct.unpack_from('>H', d, po)[0]
        order.append(cid)
        a = struct.unpack_from('>30I', d, po + 0x588)
        acts[cid] = [k for k, v in enumerate(a) if v]
        ds[cid] = struct.unpack_from('>H', d, po + 1572)[0]
        if struct.unpack_from('>I', d, po + 0x604)[0] == 0:
            noshut.add(cid)
    if order != STOCK2_ORDER:
        bad.append('STOCK2_ORDER')
    if acts != STOCK2_ACTIONS:
        bad.append('STOCK2_ACTIONS')
    if ds != STOCK2_DS:
        bad.append('STOCK2_DS')
    if sorted(noshut) != STOCK2_NO_SHUTDOWN:
        bad.append('STOCK2_NO_SHUTDOWN')
    return bad


def load_later():
    """the overlay (omcid819_later.json): {'append': {cid: [rows]}, 'a4': {cid: {'attrs': [rows], ...}}, raw bytes}"""
    raw = open(LATER, 'rb').read()
    j = json.loads(raw)
    app = {int(k): v for k, v in j.get('append', {}).items()}
    a4 = {int(k): v for k, v in j.get('a4', {}).items()}
    return app, a4, raw


def merged_attrs(c, cid, app):
    """stock2's attributes of class cid followed by the overlay's appended rows (numbers must continue 1..n)"""
    attrs = list(c['attrs']) + list(app.get(cid, []))
    if [a['n'] for a in attrs] != list(range(1, len(attrs) + 1)):
        raise SystemExit('gen_model: class %d: attribute numbers (stock2 + omcid819_later.json) are not 1..n' % cid)
    return attrs


def verify_later(path):
    """re-read every overlay row from 8.19.3's descriptors (PIE: text at its file offset, data at VA - 0x10000)"""
    d = open(path, 'rb').read()
    if hashlib.md5(d).hexdigest() != LATER_MD5:
        raise SystemExit('gen_model: %s is not MaxLinear omcid 8.19.3 (md5 %s expected)' % (path, LATER_MD5))

    def off(va):
        return va - 0x10000 if va >= 0xde5f0 else va

    def w(va):
        return struct.unpack_from('>I', d, off(va))[0]

    def cs(va):
        o = off(va)
        return d[o:d.index(b'\0', o)].decode('latin-1')
    inv = {v: k for k, v in FMT.items()}
    app, a4, _ = load_later()
    stock = json.loads(open(MODEL, 'rb').read())['classes']

    def rows_of(cid, r):   # the layout the row belongs to: stock2's + appended, or the a4 layout
        if cid in a4 and r in a4[cid]['attrs']:
            return a4[cid]['attrs']
        return merged_attrs(stock[str(cid)], cid, app)
    rows = [(cid, r) for cid, rr in app.items() for r in rr] + [(cid, r) for cid, v in a4.items() for r in v['attrs']]
    bad = ['class %d attr %d: neither an 8.19.3 descriptor (desc) nor a G.988 reference (g988)' % (cid, r['n'])
           for cid, r in rows if 'desc' not in r and not r.get('g988')]
    rows = [(cid, r) for cid, r in rows if 'desc' in r]   # a G.988 row has no 8.19.3 descriptor to re-read
    for cid, r in rows:
        b = int(r['desc'], 16)
        ws = [w(b + 4 * i) for i in range(16)]
        mask = {0xfff: 0x3ff, 0xf00: 0x300}.get(ws[3], -1)
        got = {'size': (ws[1] >> 8) & 0xff, 'prop': ws[2], 'omcc_mask': {0xfff: 0x3ff, 0xf00: 0x300}.get(ws[3], -1),
               'fmt': inv.get(ws[5]), 'min': (ws[7] << 32) | ws[8], 'max': (ws[9] << 32) | ws[10], 'bf': ws[11],
               'name': cs(ws[15]), 'offset': ws[1] >> 16}
        want = dict((k, r[k]) for k in ('size', 'omcc_mask', 'fmt', 'min', 'max', 'bf', 'name'))
        want['prop'] = propbits(r['prop'])
        want['offset'] = sum(a['size'] for a in rows_of(cid, r)[:r['n'] - 1])
        for k in got:
            if got[k] != want[k]:
                bad.append('class %d attr %d %s: 8.19.3 %r, json %r' % (cid, r['n'], k, got[k], want[k]))
        if struct.unpack_from('>H', d, off(b - 4 - (r['n'] - 1) * 0x40))[0] != cid:
            bad.append('class %d attr %d: the descriptor is not in a class-%d record' % (cid, r['n'], cid))
    return bad


def class_block(w, tag, cid, c, attrs, ds):
    """one class's model attribute table, fallback attribute table and fallback me_class (suffix tag: '' or '_a4')"""
    tot = sum(a['size'] for a in attrs)
    if tot != ds:
        raise SystemExit('gen_model: class %d%s attribute sizes sum %d != the data size %d' % (cid, tag, tot, ds))
    if tot > 376:
        raise SystemExit('gen_model: class %d data size %d > OMCID_ME_DATA_MAX' % (cid, tot))
    w('static const struct omcid_model_attr ma_%d%s[] = {' % (cid, tag))
    for a in attrs:
        w('\t{ %2d, %3d, %d, 0x%03x, 0x%03x, %s },%s' % (a['n'], a['size'], FMT[a['fmt']], propbits(a['prop']),
                                                     a['omcc_mask'], cstr(a['name']),
                                                     '   /* 8.19.3 %s */' % a['desc'] if 'desc' in a else
                                                     '   /* G.988 */' if a.get('g988') else ''))
    w('};')
    w('static const struct me_attr fa_%d%s[] = {' % (cid, tag))
    offs = 0
    sbc = 0
    for a in attrs:
        p = a['prop']
        w('\t{ %2d, %3d, %3d, %d, %d, %s },' % (a['n'], a['size'], offs, 1 if p[0] == 'R' else 0,
                                             1 if p[1] == 'W' else 0, cstr(a['name'])))
        if p[2] == 'S':
            sbc |= 0x8000 >> (a['n'] - 1)
        offs += a['size']
    w('};')
    acts = [k for k in STOCK2_ACTIONS[cid] if k in FALLBACK_ACTIONS]
    w('static const struct me_class fb_%d%s = {' % (cid, tag))
    w('\t.class_id = %d, .name = %s, .attrs = fa_%d%s, .nattr = %d, .data_size = %d, .sbc_mask = 0x%04x,'
      % (cid, cstr(c['name']), cid, tag, len(attrs), tot, sbc))
    if cid in STANDIN_UPDATE and not tag:
        w('\t.update = omcid_fb_update_%d,' % cid)
    w('\t.actions = { %s },' % ', '.join('[%d] = %s' % (k, FALLBACK_ACTIONS[k]) for k in acts))
    w('};')


def class_row(cid, c, attrs, tag):
    am = 0
    for k in STOCK2_ACTIONS[cid]:
        am |= 1 << k
    return '\t{ %5d, 0x%04x, %3d, %2d, 0x%08x, ma_%d%s, &fb_%d%s, %s, %d },' % (
        cid, c['flags'], sum(a['size'] for a in attrs), len(attrs), am, cid, tag, cid, tag, cstr(c['name']),
        0 if cid in STOCK2_NO_SHUTDOWN else 1)


def generate():
    raw = open(MODEL, 'rb').read()
    j = json.loads(raw)
    classes = j['classes']
    app, a4, lraw = load_later()
    ids = sorted(int(k) for k in classes)
    if set(ids) != set(STOCK2_ORDER) or set(ids) != set(STOCK2_ACTIONS):
        raise SystemExit('gen_model: model classes != the stock2 class table')
    if not set(app) <= set(ids) or not set(a4) <= set(ids):
        raise SystemExit('gen_model: omcid819_later.json names a class stock2 does not have')
    L = []
    w = L.append
    w('/* SPDX-License-Identifier: GPL-2.0-only */')
    w('/* omcid_model.c — GENERATED by src/omcid/gen_model.py from src/omcid/me_desc/omcid751_me.json (md5 %s of the'
      % hashlib.md5(raw).hexdigest())
    w(' * json; model source: %s md5 %s) + src/omcid/me_desc/omcid819_later.json (md5 %s: the later-G.988 rows, TASKS #629,'
      % (j.get('source', '?'), j.get('md5', '?'), hashlib.md5(lraw).hexdigest()))
    w(' * DATA from MaxLinear omcid 8.19.3\'s class records — the rows marked "8.19.3"). DO NOT EDIT: `python3')
    w(' * src/omcid/gen_model.py` regenerates, `--check` verifies, `--binary <stock2 omcid>` re-proves the embedded stock2 tables')
    w(' * (class order @0x44f670, action slots @record+0x588, data sizes @record+0x624, shutdown @record+0x604), `--later-binary')
    w(' * <8.19.3 omcid>` the 8.19.3 rows. Every other value below is DATA read from the stock2 omcid (md5 5a40144b). */')
    w('#include "omcid.h"')
    w('')
    for cid in ids:
        c = classes[str(cid)]
        attrs = merged_attrs(c, cid, app)
        class_block(w, '', cid, c, attrs, STOCK2_DS[cid] + sum(a['size'] for a in app.get(cid, [])))
    for cid in sorted(a4):
        attrs = a4[cid]['attrs']
        if [a['n'] for a in attrs] != list(range(1, len(attrs) + 1)):
            raise SystemExit('gen_model: class %d a4 layout: attribute numbers are not 1..n' % cid)
        w('/* class %d at OMCC 0xA4 / 0xB4: 8.19.3 record %s (its selector %s returns it when omci_supports(ctx, 0x800)) */'
          % (cid, a4[cid]['record'], a4[cid]['selector']))
        class_block(w, '_a4', cid, classes[str(cid)], attrs, sum(a['size'] for a in attrs))
    w('')
    w('const struct omcid_model_class omcid_model_classes[] = {')
    for cid in ids:
        w(class_row(cid, classes[str(cid)], merged_attrs(classes[str(cid)], cid, app), ''))
    w('};')
    w('const u32 omcid_model_nclasses = %d;' % len(ids))
    w('')
    w('/* the OMCC 0xA4 / 0xB4 layouts (omcid_model_find returns these instead when omcid_omcc_a4()), sorted by class id */')
    w('const struct omcid_model_class omcid_model_a4[] = {')
    for cid in sorted(a4):
        w(class_row(cid, classes[str(cid)], a4[cid]['attrs'], '_a4'))
    w('};')
    w('const u32 omcid_model_a4_n = %d;' % len(a4))
    w('')
    w('/* stock2 me_def_class_array order (0x44f670): mib_destroy deletes in this order; 157 appears twice (DATA). */')
    w('const u16 omcid_stock2_class_order[] = {')
    for i in range(0, len(STOCK2_ORDER), 12):
        w('\t' + ', '.join('%d' % x for x in STOCK2_ORDER[i:i + 12]) + ',')
    w('};')
    w('const u32 omcid_stock2_class_order_n = %d;' % len(STOCK2_ORDER))
    return '\n'.join(L) + '\n'


def main():
    a = sys.argv[1:]
    # W1163: `--help` used to regenerate omcid_model.c (an unknown argument ran the default action); now it prints the usage
    # and an unknown argument is refused (rc 2)
    if '-h' in a or '--help' in a:
        print(__doc__.strip())
        return 0
    for i, x in enumerate(a):
        if x not in ('--check', '--binary', '--later-binary') and not (i and a[i - 1] in ('--binary', '--later-binary')):
            print('gen_model: unknown argument %r (--help)' % x, file=sys.stderr)
            return 2
    if '--binary' in a:
        i = a.index('--binary')
        bad = verify_binary(a[i + 1])
        if bad:
            print('gen_model: the embedded tables differ from the binary: ' + ', '.join(bad))
            return 1
        print('gen_model: embedded stock2 tables match the binary')
        del a[i:i + 2]
    if '--later-binary' in a:
        i = a.index('--later-binary')
        bad = verify_later(a[i + 1])
        if bad:
            print('gen_model: omcid819_later.json differs from 8.19.3\'s descriptors:\n  ' + '\n  '.join(bad))
            return 1
        print('gen_model: omcid819_later.json matches 8.19.3\'s descriptors')
        del a[i:i + 2]
    text = generate()
    if '--check' in a:
        cur = open(OUT).read() if os.path.exists(OUT) else ''
        if cur != text:
            print('gen_model: %s is STALE — run python3 src/omcid/gen_model.py' % OUT)
            return 1
        print('gen_model: omcid_model.c is current')
        return 0
    open(OUT, 'w').write(text)
    print('gen_model: wrote %s' % OUT)
    return 0


if __name__ == '__main__':
    sys.exit(main())
