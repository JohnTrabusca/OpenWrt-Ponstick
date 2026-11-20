#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""lib_dist.py — THE PERSONA LIBRARY from its fragments (W1189 §1.2, package D): the files people and tools edit, merged into
the ONE file the unit reads (library format 3), without the provenance nothing on the unit reads (as src/kb/kb_dist.py does for
kb.json).

THE FRAGMENTS (src/presets/; any object may carry the texts `about`, `note`, `src` and `<field>_src` — read by people, never
by omcid; the loader's own rule, omcid_library.c is_text_key):
  stacks.json          {"about": …, "stacks": [STACK…]} — the OMCI software families (huawei, zte, cig, fiberhome, broadcom,
                       realtek, econet, lantiq), in the order the library lists them
  devices.d/NAME.json  one DEVICE each — a stock ONT model with evidence, hand-made or written by the intake tool; its `name` is
                       the file's name
  labels.json          {"about": …, "devices": [DEVICE…]} — the label-only devices (the identity texts of the operators' boxes:
                       evidence provisional, no match, chosen only by name), written ONLY by gen_labels.py
  persona/*.ini        the MIB template of each template device (`mib`); every file named by one device, every name a file
THE OUTPUT: {"format": 3, "devices": [devices.d by file name, then labels.json's], "stacks": [stacks.json's]}.

THE JOINS the merge checks (Refused, rc 1): one name per entry across the three files, no name starting x_ (the owner's local
profiles' prefix, W1189 §1.2); a device's `stack` is a stack of stacks.json; a label device is never the box a devices.d device
already is (its label_values vendor_id + equipment_id); every template named is a file and every file is named.

    lib_dist.py --out FILE                 write the library, provenance dropped, compact (`make library` -> build/personas.json)
    lib_dist.py --check FILE               FILE == what the fragments give, byte for byte
    lib_dist.py --selftest                 the merge's refusals and the stripping on planted copies
rc 0 ok · 1 a check found a difference / a refusal · 2 usage or unreadable input

merge() is importable: the host tools that read the provenance (tools/corpus/oem_answer_diff.py, persona_evidence.py) call it
instead of reading one file.

LIMITS. The merge checks what joins the fragments; every field's type and bound is the loader's (src/omcid/omcid_library.c:
make test-omcid-persona loads build/personas.json before any test). labels.json's own checks
(shape, OMCI widths, no serial / MAC / key shape, name stability) are test_library.py's.
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FORMAT = 3


class Refused(Exception):
    pass


def is_text(k):
    """a provenance text: the loader's own rule (omcid_library.c is_text_key)"""
    return k in ("about", "note", "src") or (len(k) > 4 and k.endswith("_src"))


def _load(path, pr):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise Refused("%s: %s" % (os.path.relpath(path, pr), e))


def parts(pr=HERE):
    """(devices of devices.d, label devices, stacks) as the fragments hold them — Refused on a fragment that does not join"""
    st = _load(os.path.join(pr, "stacks.json"), pr)
    if not isinstance(st, dict) or set(st) - {"about", "stacks"} or not isinstance(st.get("stacks"), list):
        raise Refused("stacks.json: expected {\"about\", \"stacks\": [...]}")
    lb = _load(os.path.join(pr, "labels.json"), pr)
    if not isinstance(lb, dict) or set(lb) - {"about", "devices"} or not isinstance(lb.get("devices"), list):
        raise Refused("labels.json: expected {\"about\", \"devices\": [...]} (gen_labels.py writes it)")
    devs = []
    dd = os.path.join(pr, "devices.d")
    for fn in sorted(os.listdir(dd)) if os.path.isdir(dd) else []:
        if not fn.endswith(".json"):
            raise Refused("devices.d/%s: not a .json file" % fn)
        d = _load(os.path.join(dd, fn), pr)
        if not isinstance(d, dict) or d.get("name") != fn[:-5]:
            raise Refused("devices.d/%s: one device object whose name is the file's (%s)" % (fn, fn[:-5]))
        devs.append(d)
    names = {}
    for kind, lst in (("device", devs), ("label device", lb["devices"]), ("stack", st["stacks"])):
        for e in lst:
            n = e.get("name") if isinstance(e, dict) else None
            if not isinstance(n, str) or not n:
                raise Refused("a %s without a name" % kind)
            if n.startswith("x_"):
                raise Refused("%s %s: the prefix x_ is the owner's local profiles' (W1189 §1.2)" % (kind, n))
            if n in names:
                raise Refused("%s %s: the name is also a %s's" % (kind, n, names[n]))
            names[n] = kind
    stacks = {s["name"] for s in st["stacks"]}
    for d in devs + lb["devices"]:
        if "stack" in d and d["stack"] not in stacks:
            raise Refused("device %s: stack %r is not a stack of stacks.json" % (d["name"], d["stack"]))
    boxes = {}
    for d in devs:
        lv = d.get("label_values") or {}
        if lv.get("vendor_id") and lv.get("equipment_id"):
            boxes[(lv["vendor_id"], lv["equipment_id"])] = d["name"]
    for d in lb["devices"]:
        lv = d.get("label_values") or {}
        k = (lv.get("vendor_id"), lv.get("equipment_id"))
        if k in boxes:
            raise Refused("label device %s is the box device %s already is (%s / %s): one entry per box" % (
                d["name"], boxes[k], k[0], k[1]))
    tdir = os.path.join(pr, "persona")
    have = sorted(f for f in os.listdir(tdir) if f.endswith(".ini")) if os.path.isdir(tdir) else []
    named = sorted({d["mib"] for d in devs + lb["devices"] if d.get("mib")})
    bad = ["device template %s is not a file of persona/" % m for m in named if m not in have]
    bad += ["persona/%s is named by no device" % m for m in have if m not in named]
    if bad:
        raise Refused("; ".join(bad))
    return devs, lb["devices"], st["stacks"]


def merge(pr=HERE):
    """the library with its provenance: {"format": 3, "devices", "stacks"}"""
    devs, labels, stacks = parts(pr)
    return {"format": FORMAT, "devices": devs + labels, "stacks": stacks}


def dist(x):
    """x without a provenance text at any depth"""
    if isinstance(x, dict):
        return {k: dist(v) for k, v in x.items() if not is_text(k)}
    if isinstance(x, list):
        return [dist(v) for v in x]
    return x


def text(doc):
    return json.dumps(dist(doc), ensure_ascii=False, separators=(",", ":")) + "\n"


def texts_in(x, path="$"):
    """every provenance key left at any depth: [path]"""
    out = []
    if isinstance(x, dict):
        for k, v in x.items():
            if is_text(k):
                out.append("%s.%s" % (path, k))
            out += texts_in(v, "%s.%s" % (path, k))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            out += texts_in(v, "%s[%d]" % (path, i))
    return out


# -------------------------------------------------------------------------------------------------------------- the selftest
def selftest():
    """each planted fault must be refused; the controls must pass"""
    bad = 0
    with tempfile.TemporaryDirectory(prefix="lib_dist.") as t:
        def fresh():
            p = os.path.join(t, "pr")
            if os.path.isdir(p):
                shutil.rmtree(p)
            os.mkdir(p)
            for f in ("stacks.json", "labels.json"):
                shutil.copy(os.path.join(HERE, f), p)
            shutil.copytree(os.path.join(HERE, "devices.d"), os.path.join(p, "devices.d"))
            shutil.copytree(os.path.join(HERE, "persona"), os.path.join(p, "persona"))
            return p

        def edit(p, rel, fn):
            path = os.path.join(p, rel)
            d = json.load(open(path, encoding="utf-8"))
            fn(d)
            json.dump(d, open(path, "w", encoding="utf-8"))

        def dev_file(p, want):
            for f in sorted(os.listdir(os.path.join(p, "devices.d"))):
                if want(json.load(open(os.path.join(p, "devices.d", f)))):
                    return "devices.d/" + f
            raise Refused("no device to plant the fault in")

        def first_dev(p):
            return sorted(os.listdir(os.path.join(p, "devices.d")))[0]

        def rename_first(p, to, name):
            os.rename(os.path.join(p, "devices.d", first_dev(p)), os.path.join(p, "devices.d", to))
            if name:
                edit(p, "devices.d/" + to, lambda d: d.__setitem__("name", name))

        def label_twin(p):
            src = json.load(open(os.path.join(p, dev_file(p, lambda d: (d.get("label_values") or {}).get("equipment_id")))))
            edit(p, "labels.json", lambda d: d["devices"][0].__setitem__("label_values", dict(src["label_values"])))

        cases = [
            ("control: the fragments as committed", None, lambda p: None, False),
            ("a device named x_… (the owner's local prefix)", "merge", lambda p: rename_first(p, "x_planted.json", "x_planted"),
             True),
            ("a label device named x_…", "merge", lambda p: edit(p, "labels.json",
                                                                  lambda d: d["devices"][0].__setitem__("name", "x_label")),
             True),
            ("a device file whose name is not its device's", "merge", lambda p: rename_first(p, "renamed.json", None), True),
            ("a stack named like a device", "merge", lambda p: edit(p, "stacks.json", lambda d: d["stacks"][0].__setitem__(
                "name", first_dev(p)[:-5])), True),
            ("a device naming a stack the library lacks", "merge", lambda p: edit(
                p, dev_file(p, lambda d: "stack" in d), lambda d: d.__setitem__("stack", "nosuch")), True),
            ("a label device that is a box devices.d already holds", "merge", label_twin, True),
            ("a template no device names", "merge", lambda p: open(os.path.join(p, "persona", "orphan.ini"), "w").close(),
             True),
            ("a template a device names, not shipped", "merge", lambda p: edit(
                p, dev_file(p, lambda d: d.get("mib")), lambda d: d.__setitem__("mib", "absent.ini")), True),
        ]
        for why, what, plant, must_refuse in cases:
            p = fresh()
            try:
                plant(p)
                doc = merge(p)
                refused, txt = False, "%d devices, %d stacks" % (len(doc["devices"]), len(doc["stacks"]))
            except Refused as e:
                refused, txt = True, str(e)
            ok = refused == must_refuse
            bad += not ok
            print("  %-6s %s: %s" % ("PASS" if ok else "FAIL", why, txt[:170]))
        doc = merge()
        left = texts_in(json.loads(text(doc)))
        ok = not left and bool(texts_in(doc))
        bad += not ok
        print("  %-6s the written library carries no provenance text (%d in the fragments, %d written)" % (
            "PASS" if ok else "FAIL", len(texts_in(doc)), len(left)))
        ok = bool(texts_in(json.loads(json.dumps(doc, ensure_ascii=False))))   # the stripping skipped: the check must see it
        bad += not ok
        print("  %-6s mutant 'the stripping skipped' seen by the provenance check" % ("PASS" if ok else "FAIL"))
    print("lib_dist selftest: %s" % ("PASSED" if not bad else "FAILED (%d)" % bad))
    return 1 if bad else 0


def main(argv):
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    try:
        if argv == ["--selftest"]:
            return selftest()
        if argv[:1] in (["--out"], ["--check"]) and len(argv) == 2:
            want = text(merge())
            if argv[0] == "--out":
                with open(argv[1], "w", encoding="utf-8") as f:
                    f.write(want)
                return 0
            try:
                got = open(argv[1], encoding="utf-8").read()
            except OSError as e:
                print("lib_dist --check: FAIL %s: %s (make library)" % (argv[1], e))
                return 1
            if got != want:
                print("lib_dist --check: FAIL %s is not what the fragments give (stale: make library)" % argv[1])
                return 1
            print("lib_dist --check: %s = the fragments" % argv[1])
            return 0
    except Refused as e:
        print("lib_dist: REFUSED — %s" % e)
        return 1
    print("lib_dist: usage error (see --help)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
