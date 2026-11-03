#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""omcid_corpus.py - TASKS #375: the tester recordings as fuzz SEEDS. Each usable recording's first OLT session (from its
first MIB reset to the next MIB reset that follows a Create) is encoded into OMCI request frames by the exec-diff harness's
encoder (tools/omcid_exec_diff/omci_encode.py, imported read-only: the text, the tester's MIB snapshot, the standard - its
proof is the harness's) and written as an omcid_fuzz episode file (`O 0 <hex>` per frame), with the MIB template the
tester's unit used (its syslog's "Use OMCI mib file:", else by the session's name: VEIP -> data_1v_8q.ini, else
data_1g_8q_us1280_ds512.ini).

    omcid_corpus.py --tester-logs port_scoping/tester_logs --out DIR [--max-frames 800] [--templates DIR] [--host-cc gcc]

omcid_fuzz --prefix DIR/<name>.txt[,...] then starts 2 episodes in 3 from a provisioned MIB; omcid_difffuzz.py uses the
same files as its sequences' openings. The files are derived from the scrubbed recordings (no identity a recording does not
hold) and are generated into the build tree, never committed.
EXIT: 0 at least one prefix written; 2 BROKEN PROBE (no recording, the encoder's helper does not build, nothing usable).
"""
import argparse, glob, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
XD = os.path.join(HERE, "..", "omcid_exec_diff")


def template_of(rec_dir):
    files = sorted(glob.glob(os.path.join(rec_dir, "*.txt")))
    files.sort(key=lambda p: (os.path.basename(p) != "run-syslog.scrubbed.txt",
                              os.path.basename(p) != "system-logread.scrubbed.txt", p))
    for p in files:
        try:
            m = re.findall(r"Use OMCI mib file: /etc/mibs/(\S+)", open(p, errors="replace").read())
        except OSError:
            continue
        if m:
            return m[-1], "its syslog (the last omcid start)"
    name = os.path.basename(rec_dir)
    if re.search(r"veip|tr069|anime4000", name):
        return "data_1v_8q.ini", "the session name (no syslog line)"
    return "data_1g_8q_us1280_ds512.ini", "the session name (no syslog line)"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tester-logs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-frames", type=int, default=800)
    ap.add_argument("--templates", default=os.path.join(HERE, "..", "..", "src", "omcid", "test", "fixtures", "mibs"),
                    help="where the MIB templates are (written into each file's header, relative to omci-utils-ng/)")
    ap.add_argument("--host-cc", default="gcc")
    ap.add_argument("--only", default="", help="comma-separated recording directory names")
    a = ap.parse_args(argv)
    sys.path.insert(0, XD)
    import omci_encode as oe
    recs = sorted(glob.glob(os.path.join(a.tester_logs, "*", "run-omci_trace.scrubbed.txt")))
    if a.only:
        recs = [r for r in recs if os.path.basename(os.path.dirname(r)) in a.only.split(",")]
    if not recs:
        print("omcid_corpus: BROKEN PROBE: no run-omci_trace.scrubbed.txt under %s" % a.tester_logs)
        return 2
    os.makedirs(a.out, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="omcorp.", dir=a.out)
    try:
        helper = oe.Helper(None, tmp, cc=a.host_cc)
    except (RuntimeError, TypeError) as e:
        print("omcid_corpus: BROKEN PROBE: the encoder's helper did not build: %s" % e)
        return 2
    model = oe.Model()
    written = 0
    for r in recs:
        name = os.path.basename(os.path.dirname(r))
        tmpl, why = template_of(os.path.dirname(r))
        tpath = os.path.relpath(os.path.join(a.templates, tmpl), os.path.join(HERE, "..", ".."))
        if not os.path.isfile(os.path.join(a.templates, tmpl)):
            print("   %-40s skipped: template %s not in %s" % (name, tmpl, a.templates))
            continue
        try:
            enc = oe.Encoder(model, helper, r, oe.find_mib(r), rendered_dir=tmp)
            ef = [f for f in enc.encode_all()]
        except Exception as e:          # an unusable recording is reported, never fatal for the others
            print("   %-40s skipped: the encoder failed (%s)" % (name, e))
            continue
        resets = [i for i, f in enumerate(ef) if f.get("act") == 15]
        if not resets:
            print("   %-40s skipped: no MIB reset (mid-session ring)" % name)
            continue
        i0 = resets[0]
        end = len(ef)
        created = False
        for i in range(i0 + 1, len(ef)):
            if ef[i].get("act") == 4:
                created = True
            if ef[i].get("act") == 15 and created:
                end = i
                break
        sel = [f for f in ef[i0:end] if f["frame"] is not None][:a.max_frames]
        if not any(f.get("act") == 4 for f in sel):
            print("   %-40s skipped: its first session holds no Create" % name)
            continue
        out = os.path.join(a.out, name + ".txt")
        with open(out, "w") as fp:
            fp.write("# omcid_fuzz v1 seed=0 episode=0 template=%s garble=0 corpus=%s (template from %s)\n" % (tpath, name, why))
            for f in sel:
                fp.write("O 0 %s\n" % f["frame"].hex())
        verd = {}
        for f in sel:
            verd[f.get("verdict", "?")] = verd.get(f.get("verdict", "?"), 0) + 1
        print("   %-40s %4d frames (%d Create, %d Set) template %s; verdicts %s" % (
            name, len(sel), sum(1 for f in sel if f.get("act") == 4), sum(1 for f in sel if f.get("act") == 8), tmpl,
            " ".join("%s:%d" % kv for kv in sorted(verd.items()))))
        written += 1
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    if not written:
        print("omcid_corpus: BROKEN PROBE: no usable recording")
        return 2
    print("omcid_corpus: %d prefix file(s) in %s" % (written, a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
