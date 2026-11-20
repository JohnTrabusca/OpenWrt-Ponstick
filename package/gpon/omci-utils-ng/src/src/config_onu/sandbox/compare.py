#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compare one scenario's artefacts, stock ELF vs our config_onu (collected by diffrun.sh), by CATEGORY:

  rc        exit code                     out       stdout+stderr (both must stay empty)
  spawns    external programs (stub log minus the uci/fw_printenv/fw_setenv wrappers, timestamps dropped)
  env_vars  the ACTIVE env copy as name->value     env_order  variable order (only when env_vars match)
  env_writes number of env writes (incremental flag of the active copy - 1; stock2's 2018.03 fw_setenv rewrites
            an UNCHANGED value, ours never writes one and batches a verb's variables into one write)
  uci_gpon / uci_network / uci_sfp_pins   /etc/config files by MEANING (sections in order, option values)
  uci_<pkg>_order  same meaning, different bytes: stock2's older libuci moves an option whose value CHANGES to
            the end of its section (DATA, init_prov run 2026-09-25); libuci 2025 (our image) and ucf keep it
  uci_delta pending /tmp/.uci changes     tmp       top-level /tmp files (name + content)
  syslog    lines without the timestamp (priority, ident and text kept)
  files     /etc/optic (names + md5), omcid md5, and marker files a scenario's command may create in /cfg
  uci_parse stock2's /realbin/uci must `show` our gpon and network files without error (never expected)

usage: compare.py <stock dir> <ours dir>   -> prints "category<TAB>detail" lines, one per differing category.
"""
import os, re, struct, sys, zlib

WRAP = {"uci", "fw_printenv", "fw_setenv"}


def read(p, mode="r"):
    try:
        with open(p, mode) as f:
            return f.read()
    except FileNotFoundError:
        return None


def env_active(path):
    d = read(path, "rb")
    if not d:
        return None, None, None
    cps = []
    for base in (0, 0x40000):
        body = d[base + 5:base + 0x10000]
        ok = zlib.crc32(body) & 0xffffffff == struct.unpack(">I", d[base:base + 4])[0]
        cps.append((ok, d[base + 4], body))
    (ok0, f0, b0), (ok1, f1, b1) = cps
    if ok0 and not ok1:
        cur = 0
    elif ok1 and not ok0:
        cur = 1
    elif not ok0 and not ok1:
        return None, None, None
    elif f0 == 255 and f1 == 0:
        cur = 1
    elif f1 == 255 and f0 == 0:
        cur = 0
    else:
        cur = 1 if f1 > f0 else 0
    body = cps[cur][2]
    names, vals = [], {}
    for ent in body.split(b"\0\0")[0].split(b"\0"):
        if not ent:
            continue
        k, _, v = ent.decode("latin1").partition("=")
        names.append(k)
        vals[k] = v
    return names, vals, cps[cur][1]


def uci_model(text):
    """sections in file order; each (type, name, {option: value | [list values]}) — the canonical export form"""
    secs, cur = [], None
    for ln in (text or "").splitlines():
        t = ln.strip()
        if not t or t.startswith("#"):
            continue
        kw, _, rest = t.partition(" ")
        toks, i = [], 0
        while i < len(rest):
            if rest[i] == " ":
                i += 1
                continue
            if rest[i] == "'":
                v, i = "", i + 1
                while i < len(rest):
                    if rest[i] == "'":
                        if rest[i:i + 4] == "'\\''":
                            v += "'"
                            i += 4
                            continue
                        i += 1
                        break
                    v += rest[i]
                    i += 1
                toks.append(v)
            else:
                j = rest.find(" ", i)
                j = len(rest) if j < 0 else j
                toks.append(rest[i:j])
                i = j
        if kw == "config":
            cur = (toks[0], toks[1] if len(toks) > 1 else None, {})
            secs.append(cur)
        elif kw == "option" and cur:
            cur[2][toks[0]] = toks[1] if len(toks) > 1 else ""
        elif kw == "list" and cur:
            cur[2].setdefault(toks[0], []).append(toks[1] if len(toks) > 1 else "")
    return secs


def spawns(p):
    out = []
    for ln in (read(p) or "").splitlines():
        parts = ln.split(" ", 2)
        if len(parts) >= 2 and parts[1] not in WRAP:
            out.append(" ".join(parts[1:]))
    return out


STAMP = re.compile(r"^(<\d+>)[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d ")


def syslog(p):
    out = []
    for ln in (read(p) or "").splitlines():
        ln = ln.split(" ", 1)[1] if " " in ln else ln      # syslogd.py's own receive time
        ln = ln.rstrip("\x00")                             # uClibc's syslog() sends the C string's NUL too
        out.append(STAMP.sub(r"\1", ln))
    return out


def tree(d, skip_empty=False):
    r = {}
    if os.path.isdir(d):
        for n in sorted(os.listdir(d)):
            v = read(os.path.join(d, n), "rb")
            if skip_empty and not v:
                continue                                    # libuci leaves an empty delta file after a commit
            r[n] = v
    return r


def short(v, n=90):
    s = repr(v)
    return s if len(s) <= n else s[:n] + "...(%d)" % len(s)


def main():
    s, o = sys.argv[1], sys.argv[2]
    diffs = []

    def cmp(cat, a, b, detail=None):
        if a != b:
            diffs.append((cat, detail if detail else "stock=%s ours=%s" % (short(a), short(b))))

    cmp("rc", read(s + "/rc.txt"), read(o + "/rc.txt"))
    cmp("out", (read(s + "/stdout.txt") or "") + (read(s + "/stderr.txt") or ""),
        (read(o + "/stdout.txt") or "") + (read(o + "/stderr.txt") or ""))
    sa, oa = spawns(s + "/stub.log"), spawns(o + "/stub.log")
    if sa != oa:
        cmp("spawns", sa, oa, "stock=%s ours=%s" % (sa, oa))
    sn, sv, sf = env_active(s + "/mtd1.bin")
    on, ov, of = env_active(o + "/mtd1.bin")
    if sv != ov:
        keys = sorted(set(sv or {}) | set(ov or {}))
        det = ["%s: stock=%s ours=%s" % (k, short((sv or {}).get(k), 40), short((ov or {}).get(k), 40))
               for k in keys if (sv or {}).get(k) != (ov or {}).get(k)]
        diffs.append(("env_vars", "; ".join(det)))
    elif sn != on:
        diffs.append(("env_order", "stock=...%s ours=...%s" % (sn[-5:], on[-5:])))
    for f in ("gpon", "network", "sfp_pins"):
        a, b = read("%s/%s" % (s, f)), read("%s/%s" % (o, f))
        if a != b and uci_model(a) == uci_model(b):
            diffs.append(("uci_%s_order" % f, "same sections and values, different option order"))
        elif a != b:
            ma, mb = uci_model(a), uci_model(b)
            da = {(t, n, k): v for t, n, o in ma for k, v in o.items()}
            db = {(t, n, k): v for t, n, o in mb for k, v in o.items()}
            d = ["%s.%s: stock=%s ours=%s" % (n, k, short(da.get((t, n, k)), 50), short(db.get((t, n, k)), 50))
                 for (t, n, k) in sorted(set(da) | set(db), key=str) if da.get((t, n, k)) != db.get((t, n, k))]
            if [(t, n) for t, n, _ in ma] != [(t, n) for t, n, _ in mb]:
                d.append("sections differ")
            diffs.append(("uci_" + f, "; ".join(d)))
    cmp("uci_delta", tree(s + "/uci_delta", True), tree(o + "/uci_delta", True))
    cmp("tmp", tree(s + "/tmp"), tree(o + "/tmp"))
    sl, ol = syslog(s + "/syslog.log"), syslog(o + "/syslog.log")
    if sl != ol:
        diffs.append(("syslog", "stock=%s ours=%s" % (sl, ol)))
    cmp("files", read(s + "/files.txt"), read(o + "/files.txt"))
    for f in ("gpon", "network"):                          # stock2's uci must parse OUR files (RC=0)
        if (read("%s/show_%s.rc" % (o, f)) or "").strip() != "RC=0":
            diffs.append(("uci_parse", "stock2 uci show %s on our file: %s" % (f, (read("%s/show_%s.txt" % (o, f)) or "")[-200:])))
    sw, ow = (sf - 1) if sf is not None else None, (of - 1) if of is not None else None
    if sw != ow:
        diffs.append(("env_writes", "stock %s write(s), ours %s" % (sw, ow)))
    for c, d in diffs:
        print("%s\t%s" % (c, d))
    print("info\tenv writes: stock %s, ours %s (incremental flag of the active copy - 1)" %
          ((sf - 1) if sf is not None else "?", (of - 1) if of is not None else "?"))


if __name__ == "__main__":
    main()
