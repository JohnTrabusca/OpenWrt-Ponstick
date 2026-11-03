#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""medesc.py — the 7.5.1 omcid's COMPILED managed-entity tables: per class its name, flags and, per attribute, name, size,
property string, format and OMCC-version mask (W-P2, TASKS #486, 2026-09-28).

    medesc.py <omcid ELF> [--out FILE] [class ...]      (no class: every class record the binary holds)

WHY: fake_mib.py renders `meg`/`md` replies in the REAL omcid text format, and the attribute list of each class (which
attributes exist, their byte widths, whether omcid prints them as an integer, a byte list + an ASCII line, or table rows)
comes from THIS table — the binary's own, never a hand-typed G.988 reading. model_test.py proved the renderer by
re-rendering every captured stock2 ME (src/mib/test/fixtures/real_stock2/) byte for byte (deleted with the service model,
TASKS #672: nothing re-runs that proof now).

LAYOUT (DATA, measured on stock2's omcid, md5 in the output; calibrated on ME 11 / ME 256 against real `meg` captures):
  a class record starts with its u16 class id (the u32 at record+0x14 is 0x3ff for every class seen);
  attribute k (1-based) has its name (char[28]) at record + 0x3c + (k-1)*0x58, and its fields BEFORE the name:
    name-0x34 u32 byte offset in the ME data · name-0x30 u8 size (for a table: one row) · name-0x2c u32 properties
    (bit i = 'RWSAOUTPNEY'[i], the CLI legend order) · name-0x28 u32 OMCC-version mask · name-0x20 u32 format
    (1 PTR · 2 BF · 3 SINT · 4 UINT · 5 STR · 6 ENUM · 7 TBL);
  the class name (char[]) at record + 0x62c; the class flags word at record + 0x62c - 4 … read at +0x628:
    bit0 = not uploaded (md prints "(hidden)", meg "Upload = no"), bit1 = has an alarm bitmap.
  An attribute is PRINTED by meg only when its OMCC mask has bit 2 set (0x3ff/0x3fc printed, 0x300/0x200 not, at the
  bench unit's OMCC 0xA0) — INFERENCE from ME 256 (attrs 10-13 absent from the capture), confirmed on every captured ME
  by model_test.py's fidelity check (deleted with TASKS #672).
FINDING THE RECORDS: a 4-aligned u16 class id, 6 zero bytes, the u32 0x3ff at +0x14 and a printable first attribute name
at +0x3c. With no class argument every such record is taken (stock2's omcid: 99 classes, each exactly once, their names
= the md listing's, e.g. 46 "Bridge config data", 48/49/50/79 which omcid creates with a ME 47 — #487; until #487 this
tool read a fixed list of 34 classes, so the vlan_me fake could not name the MEs omcid adds on its own). A class id found
twice is an error (rc 1).
LIMITS: the pattern is the evidence (no symbol table); a class the binary does not define is reported missing when asked
for by number. The OMCC-mask rule is one bit, measured at one OMCC version.
"""
import hashlib, json, struct, sys

PROP = 'RWSAOUTPNEY'
FMT = {1: 'PTR', 2: 'BF', 3: 'SINT', 4: 'UINT', 5: 'STR', 6: 'ENUM', 7: 'TBL'}


def main():
    a = sys.argv[1:]
    out = None
    if '--out' in a:
        i = a.index('--out'); out = a[i + 1]; del a[i:i + 2]
    if not a:
        print(__doc__); return 2
    path, classes = a[0], [int(x) for x in a[1:]]
    d = open(path, 'rb').read()

    def cstr(o, n=0x1c):
        s = d[o:o + n].split(b'\0')[0]
        return s.decode('latin1') if s and all(32 <= c < 127 for c in s) else None

    def is_record(j):
        return (j % 4 == 0 and d[j + 2:j + 8] == b'\0' * 6 and struct.unpack('>H', d[j:j + 2])[0] != 0 and
                struct.unpack('>I', d[j + 0x14:j + 0x18])[0] == 0x3ff and cstr(j + 0x3c) is not None)

    if not classes:
        seen = {}
        for j in range(0, len(d) - 0x700, 4):
            if is_record(j): seen.setdefault(struct.unpack('>H', d[j:j + 2])[0], []).append(j)
        classes = sorted(seen)

    res = {'source': 'stock2 /opt/lantiq/bin/omcid', 'md5': hashlib.md5(d).hexdigest(), 'classes': {}}
    missing = []
    for c in classes:
        pat = struct.pack('>HHI', c, 0, 0)
        j, hits = 0, []
        while True:
            j = d.find(pat, j)
            if j < 0: break
            if is_record(j): hits.append(j)
            j += 2
        if len(hits) != 1:
            missing.append((c, len(hits))); continue
        j = hits[0]
        attrs = []
        for k in range(16):
            n = j + 0x3c + k * 0x58
            nm = cstr(n)
            if not nm: break
            prop, = struct.unpack('>I', d[n - 0x2c:n - 0x28])
            mask, = struct.unpack('>I', d[n - 0x28:n - 0x24])
            fmt, = struct.unpack('>I', d[n - 0x20:n - 0x1c])
            attrs.append({'n': k + 1, 'name': nm, 'size': d[n - 0x30],
                          'prop': ''.join(ch if prop & (1 << b) else '-' for b, ch in enumerate(PROP)),
                          'fmt': FMT.get(fmt, ''), 'omcc_mask': mask})
        flags, = struct.unpack('>I', d[j + 0x628:j + 0x62c])
        res['classes'][str(c)] = {'name': cstr(j + 0x62c, 40), 'record': hex(0x400000 + j), 'flags': flags & 0xffff,
                                  'attrs': attrs}
    if missing:
        res['missing'] = missing
    txt = json.dumps(res, indent=1, sort_keys=True) + '\n'
    if out:
        open(out, 'w').write(txt)
    else:
        sys.stdout.write(txt)
    return 1 if missing else 0


if __name__ == '__main__':
    sys.exit(main())
