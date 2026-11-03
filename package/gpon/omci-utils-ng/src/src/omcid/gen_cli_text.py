#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""gen_cli_text.py - generate src/omcid/omcid_cli_text.c: the texts OUR omcid's command pipe prints, byte for byte
stock2's (TASKS #375, the external interfaces).

    python3 src/omcid/gen_cli_text.py --binary <stock2 omcid ELF>          (re)write omcid_cli_text.c from the binary
    python3 src/omcid/gen_cli_text.py --check [--binary <stock2 omcid>]    rc 0 iff the checked-in file equals what would be
                                                                            written (without --binary: the TEXTS below)

Every string is DATA: read at its virtual address from stock2's omcid (md5 5a40144bb68f036c68cf30a45bef1d79; the text
segment maps file offset = VA - 0x400000). The addresses are the literal-pool operands of each handler's
cli_check_help__file call (the -h usage) and of the dump code (legend, rules) - decoded 2026-10-14 with
port_scoping/scripts/mips16_dis.py; the command table (short name, long name, handler) is the two registration functions
0x405650 (17 commands) and 0x40611c (29 commands), cli_core_key_add__file(core, 0, short, long, handler).
The lib_cli built-ins (help / quit / what) live in libcli.so.1 2.7.2, not in omcid: their usage texts are the CAPTURED
replies of stock2's daemon (`help -h`, `what -h`, `what`, `quit -h`; src/omcid/test/fixtures/cli/).
Without --binary the script regenerates from the TEXTS table below (the last extraction), so --check works in a tree that
has no unpacked/.
"""
import argparse, hashlib, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'omcid_cli_text.c')
MD5 = '5a40144bb68f036c68cf30a45bef1d79'

# (C name, VA) - the usage texts of the IMPLEMENTED commands + the dump strings
ADDRS = [
    ('omcid_cli_usage_md', 0x44abd0), ('omcid_cli_usage_mda', 0x44ac24), ('omcid_cli_usage_meg', 0x44ad8c),
    ('omcid_cli_usage_meadg', 0x44ae54), ('omcid_cli_usage_meads', 0x44af34), ('omcid_cli_usage_mec', 0x44b144),
    ('omcid_cli_usage_med', 0x44c158), ('omcid_cli_usage_rmr', 0x44aa24), ('omcid_cli_usage_meas', 0x44bf0c),
    ('omcid_cli_usage_atg', 0x44cdac), ('omcid_cli_usage_ats', 0x44cd24), ('omcid_cli_usage_mng', 0x44ce20),
    ('omcid_cli_legend', 0x44a2e4), ('omcid_cli_md_rule', 0x44a6b4), ('omcid_cli_dash', 0x44a204),
    # (coverage wave S1, 2026-10-15) the usage texts of the class / MIB dumps, the debug levels, the version and the
    # class / attribute property getters, rms, acoff / acon — each the operand of its handler's cli_check_help__file
    # call (handlers 0x404420 0x4043c4 0x404d00 0x405180 0x404e68 0x405fd0 0x406020 0x406074 0x4060fc 0x405870
    # 0x405df0 0x405a94 0x405bf4 0x405c24 0x405c80 0x405cdc 0x405d38 0x405d94 0x405544 0x405120 0x405150)
    ('omcid_cli_usage_cda', 0x44ac7c), ('omcid_cli_usage_cdx', 0x44ad30), ('omcid_cli_usage_mdx', 0x44acd8),
    ('omcid_cli_usage_cg', 0x44b014), ('omcid_cli_usage_dlg', 0x44a9c8), ('omcid_cli_usage_dls', 0x44be2c),
    ('omcid_cli_usage_dmlg', 0x44bbf0), ('omcid_cli_usage_dmls', 0x44b9b4), ('omcid_cli_usage_vig', 0x44b850),
    ('omcid_cli_usage_omcivg', 0x44b930), ('omcid_cli_usage_cpg', 0x44c1f4), ('omcid_cli_usage_meis', 0x44cc08),
    ('omcid_cli_usage_mecg', 0x44c9cc), ('omcid_cli_usage_meaog', 0x44c914), ('omcid_cli_usage_meatg', 0x44c780),
    ('omcid_cli_usage_meavg', 0x44c6cc), ('omcid_cli_usage_meapg', 0x44c474), ('omcid_cli_usage_measg', 0x44c3c0),
    ('omcid_cli_usage_rms', 0x44ab14), ('omcid_cli_usage_acoff', 0x44b0e8), ('omcid_cli_usage_acon', 0x44b090),
    ('omcid_cli_usage_ie', 0x44cadc),   # interval_end 0x405b40
    # slice S2 (2026-10-15): the twelve commands the API layer 0x407000-0x40afff serves (operands of each handler's
    # cli_check_help__file call: img 0x405846, ims 0x4058ac, mps 0x405902, aas 0x405934, fe 0x405a48, asnr 0x405aee,
    # mr 0x405b1a, ac 0x405b9c, pe 0x405eac, meag 0x405f00, swiu 0x405044, almd 0x4055b6)
    ('omcid_cli_usage_img', 0x44d024), ('omcid_cli_usage_ims', 0x44cf94), ('omcid_cli_usage_mps', 0x44cf30),
    ('omcid_cli_usage_aas', 0x44ce88), ('omcid_cli_usage_fe', 0x44cc94), ('omcid_cli_usage_asnr', 0x44cbac),
    ('omcid_cli_usage_mr', 0x44cb5c), ('omcid_cli_usage_ac', 0x44ca3c), ('omcid_cli_usage_pe', 0x44c0c4),
    ('omcid_cli_usage_meag', 0x44bfe8), ('omcid_cli_usage_swiu', 0x44b1c8), ('omcid_cli_usage_almd', 0x44aab8),
    # almd's table (0x435694: puts of the rule / heading, then per entry printf "| 0x%02x ", "%-45s ", "| 0x%08x | 0x%08x\n")
    ('omcid_cli_almd_rule', 0x482eb4), ('omcid_cli_almd_head', 0x482f04),
]
# the mapper's type-name table (DATA: 36 entries of 32 B at 0x4a2b20 = {u32 type, u32 count, u32 min id, u32 max id,
# u32 min idx, u32 max idx, char *name, cb}; almd 0x4356d2-0x4356fc names an entry by type in [type, type + count - 1])
MAPPER_TABLE, MAPPER_N = 0x4a2b20, 36
# every model class's record (src/omcid/me_desc/omcid751_me.json `record`): the attribute k get handler at
# record + 0x18 + (k - 1) * 0x58 (the coverage tool's layout) -> the classes / attributes with one (attr_change 0x407efc)
MODEL = os.path.join(HERE, 'me_desc', 'omcid751_me.json')
# the built-ins' usage texts (libcli.so.1 2.7.2): DATA = the captured replies to `help -h` / `quit -h`
BUILTIN = [
    ('omcid_cli_usage_help', b'Long Form: Help\nShort Form: help\n\nInput Parameter\n\nOutput Parameter\n- int errorcode\n\n'),
    ('omcid_cli_usage_what', b'Long Form: what_string\nShort Form: what\n\nInput Parameter\n\nOutput Parameter\n- int errorcode\n\n'),
    ('omcid_cli_usage_quit', b'Long Form: Quit\nShort Form: quit\n\nInput Parameter\n\nOutput Parameter\n- int errorcode\n\n'),
    ('omcid_cli_what', b'CLI Library, Version 2.7.2.\n'),
]

TEXTS = None   # filled from the binary, or from the checked-in file (the last extraction) when there is no binary


def cstr(d, va):
    o = va - 0x400000
    e = d.index(b'\0', o)
    return d[o:e]


def c_lit(b):
    out, line = [], ''
    for ch in b:
        if ch == 0x0a:
            line += '\\n'
            out.append(line)
            line = ''
            continue
        if ch == 0x22:
            line += '\\"'
        elif ch == 0x5c:
            line += '\\\\'
        elif 0x20 <= ch < 0x7f:
            line += chr(ch)
        else:
            line += '\\x%02x""' % ch
    if line:
        out.append(line)
    return '\n\t'.join('"%s"' % l for l in out) if out else '""'


def render(texts):
    h = ['/* SPDX-License-Identifier: GPL-2.0-only */',
         '/* omcid_cli_text.c - GENERATED by src/omcid/gen_cli_text.py from stock2\'s omcid (md5 %s). DO NOT EDIT:' % MD5,
         ' * `python3 src/omcid/gen_cli_text.py --check` verifies; `--binary <stock2 omcid>` re-extracts. Every string is DATA',
         ' * read at the VA named beside it (the usage text of a command = the operand of its handler\'s cli_check_help__file',
         ' * call); the built-ins\' (libcli.so.1 2.7.2) are its captured replies. */',
         '#include "omcid_cli.h"', '']
    for name, va, b in texts:
        where = ('VA 0x%06x' % va) if va else 'libcli 2.7.2 (captured)'
        h.append('/* %s, %d bytes */' % (where, len(b)))
        h.append('const char %s[] =\n\t%s;' % (name, c_lit(b)))
    return '\n'.join(h) + '\n'


def u32(d, va):
    o = va - 0x400000
    return int.from_bytes(d[o:o + 4], 'big')


def data_va(d, va):
    """a .data VA -> file offset (the data segment's own mapping: VA - p_vaddr + p_offset, from the program headers)"""
    import struct
    phoff, = struct.unpack_from('>I', d, 28)
    phentsize, phnum = struct.unpack_from('>HH', d, 42)
    for i in range(phnum):
        t, off, pva, pa, fsz, msz, fl, al = struct.unpack_from('>8I', d, phoff + i * phentsize)
        if t == 1 and pva <= va < pva + fsz:
            return va - pva + off
    raise ValueError('VA 0x%x outside every LOAD segment' % va)


def du32(d, va):
    o = data_va(d, va)
    return int.from_bytes(d[o:o + 4], 'big')


def tables_from_binary(d):
    import json
    maps = []
    for i in range(MAPPER_N):
        e = MAPPER_TABLE + 32 * i
        name_va = du32(d, e + 24)
        maps.append((du32(d, e), du32(d, e + 4), cstr(d, name_va).decode('latin-1')))
    getm = []
    model = json.load(open(MODEL))
    for cid in sorted(model['classes'], key=int):
        rva = int(model['classes'][cid]['record'], 16)
        mask = 0
        for k in range(1, 17):
            if du32(d, rva + 0x18 + (k - 1) * 0x58):
                mask |= 0x8000 >> (k - 1)
        if mask:
            getm.append((int(cid), mask))
    return maps, getm


def from_binary(path):
    d = open(path, 'rb').read()
    if hashlib.md5(d).hexdigest() != MD5:
        print('gen_cli_text: %s is not stock2\'s omcid (md5 %s)' % (path, hashlib.md5(d).hexdigest()))
        sys.exit(2)
    global TABLES
    TABLES = tables_from_binary(d)
    return [(n, va, cstr(d, va)) for n, va in ADDRS] + [(n, 0, b) for n, b in BUILTIN]


TABLES = None   # (mapper names [(type, count, name)], get-handler masks [(class, mask)])


def render_tables(tables):
    import json
    maps, getm = tables
    h = ['/* DATA-JSON %s */' % json.dumps({'maps': maps, 'get': getm}, separators=(',', ':')),
         '/* the mapper type-name table, VA 0x%06x (%d entries: type, count, name) */' % (MAPPER_TABLE, len(maps)),
         'const struct omcid_cli_map_name omcid_cli_map_names[] = {']
    for t, c, n in maps:
        h.append('\t{ %u, %u, %s },' % (t, c, c_lit(n.encode('latin-1'))))
    h += ['};', 'const u32 omcid_cli_map_names_n = %u;' % len(maps),
          '/* the attributes with a get handler in stock2\'s class records (record + 0x18 + (k-1) * 0x58 != 0): class, mask */',
          'const struct omcid_cli_get_mask omcid_cli_get_masks[] = {']
    for c, m in getm:
        h.append('\t{ %u, 0x%04x },' % (c, m))
    h += ['};', 'const u32 omcid_cli_get_masks_n = %u;' % len(getm)]
    return '\n'.join(h) + '\n'


def from_file(path):
    """the last extraction: parse the checked-in C back into bytes (the inverse of c_lit)"""
    import ast, re
    txt = open(path).read()
    out = []
    for m in re.finditer(r'/\* (VA 0x([0-9a-f]+)|libcli 2\.7\.2 \(captured\)), \d+ bytes \*/\nconst char (\w+)\[\] =\n((?:\t".*"(?:;)?\n)+)', txt):
        va = int(m.group(2), 16) if m.group(2) else 0
        body = ''.join(ast.literal_eval('"' + l.strip().rstrip(';')[1:-1] + '"') for l in m.group(4).splitlines())
        out.append((m.group(3), va, body.encode('latin-1')))
    global TABLES
    m = re.search(r'/\* DATA-JSON (.*) \*/', txt)
    if m:
        import json
        j = json.loads(m.group(1))
        TABLES = ([tuple(x) for x in j['maps']], [tuple(x) for x in j['get']])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--binary', default='')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if a.binary:
        texts = from_binary(a.binary)
    elif os.path.exists(OUT):
        texts = from_file(OUT)
        names = [n for n, _ in ADDRS] + [n for n, _ in BUILTIN]
        if [t[0] for t in texts] != names:
            print('gen_cli_text: %s does not hold the expected strings %s (got %s): regenerate with --binary'
                  % (OUT, names, [t[0] for t in texts]))
            return 1
    else:
        print('gen_cli_text: no %s and no --binary' % OUT)
        return 2
    if TABLES is None:
        print('gen_cli_text: no mapper / get-handler tables (regenerate with --binary)')
        return 1
    text = render(texts) + render_tables(TABLES)
    if a.check:
        cur = open(OUT).read() if os.path.exists(OUT) else ''
        if cur != text:
            print('gen_cli_text: %s differs from the generator\'s output' % OUT)
            return 1
        print('gen_cli_text: %s is current (%d strings%s)' % (OUT, len(texts), ', re-read from the binary' if a.binary else ''))
        return 0
    open(OUT, 'w').write(text)
    print('gen_cli_text: wrote %s (%d strings)' % (OUT, len(texts)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
