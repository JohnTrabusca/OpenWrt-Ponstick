#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""gpio_test.py — the two SoC-pin -> sysfs-number translators of TASKS #550 agree with each other and with the model of what
the kernel shows (make test-common-gpio).

WHY: kernel patch 916 registers the falcon GPIO banks at DYNAMIC bases, so /sys/class/gpio names a line by the bank chip's
base + offset (512 + …; kernel 6.18's debugfs prints the offset within the chip instead, W812), while every stored pin
(sfp_pins, the ToD pin 2, the drivers' pin verbs)
stays the SoC number bank * 32 + offset. Two translators exist: gpio_num in gpio_setup.sh (the vendor scripts, busybox ash)
and omng_gpio.h (config_onu, the sfp_i2c daemon). A disagreement between them, or with the kernel's layout, drives a
different physical pin from a script than from a tool.

WHAT: per FIXTURE (a /sys/class/gpio tree: the fixed bases of r636, the dynamic bases of r637, the banks registered in
another order, no gpiochip at all, no directory, only a foreign chip, a foreign chip beside the banks, two banks missing, a
three-digit "gpio" label) and per PIN (0-255 and the edges of every bank), three answers must be equal:
  REF   the model (below): the chip labelled gpio<bank> (1-2 digits) holds the pin when offset < ngpio -> base + offset;
        a falcon bank listed but none holds it -> no number; no falcon bank listed -> the pin itself
  SH    gpio_num from <--sh> (the gpio_setup.sh the image ships), run by the image's busybox under qemu
  C     omng_gpio_num_at (omng_gpio.h), the MIPS build (<--mips>) under qemu
and the pure half (omng_gpio_chip) is checked on its own label/base/ngpio grid on the host build (<--host>).
--mutants: each SHELL mutant (text edits of gpio_num) and each C mutant of the pure half (the header rebuilt for the host
with one edit) must make a check fail.
EXIT 0 all equal (and every mutant caught) · 1 a difference / a survivor · 2 BROKEN PROBE (no busybox / qemu / binary, a
fixture that produced no answers) · 3 usage
LIMITATIONS: omng_gpio_num_at's directory scan is checked on the fixtures, not mutated (a mutant would need the MIPS build);
the model is of the sysfs LAYOUT, not of gpiolib — that the kernel lays the banks out this way is the spare boot's to show.
"""
import argparse, os, re, shutil, subprocess, sys, tempfile


def _qemu_target_dir():
    """omci-utils-ng/tools (qemu_target.py), walking up from this file: a COPY of it under build/scratch finds it too (W1257)"""
    d = os.path.dirname(os.path.realpath(__file__))
    while True:
        for t in ("tools", "omci-utils-ng/tools"):
            if os.path.isfile(os.path.join(d, t, "qemu_target.py")):
                return os.path.join(d, t)
        if d == os.path.dirname(d):
            sys.exit("BROKEN PROBE: no tools/qemu_target.py above " + os.path.realpath(__file__))
        d = os.path.dirname(d)


sys.path.insert(0, _qemu_target_dir())
import qemu_target  # noqa: E402  (the image's library path under a qemu prefix — Arch's /lib is x86, W1246)

DYN = [(512, 15), (552, 14), (527, 25), (566, 26), (592, 25)]   # measured on the spare's r637, 2026-10-09: the banks probe in DT order gpio0, gpio2, gpio1, gpio3, gpio4
FIXED = [(0, 15), (32, 14), (64, 25), (96, 26), (128, 25)]


def banks(layout, order=None):
    """chips (dir, label, base, ngpio) of the falcon banks in `layout`"""
    idx = order or range(len(layout))
    return [("gpiochip%d" % layout[b][0], "gpio%d" % b, layout[b][0], layout[b][1]) for b in idx]


def shuffled():
    # gpiolib assigns bases in REGISTRATION order: banks 2, 0, 4, 1, 3 probing in that order
    order, base, out = [2, 0, 4, 1, 3], 512, {}
    for b in order:
        out[b] = (base, FIXED[b][1])
        base += FIXED[b][1]
    return [("gpiochip%d" % out[b][0], "gpio%d" % b, out[b][0], out[b][1]) for b in range(5)]


FIXTURES = {
    "fixed": banks(FIXED),
    "dynamic": banks(DYN),
    "shuffled": shuffled(),
    "empty": [],
    "nodir": None,
    "foreign_only": [("gpiochip0", "1e100b00.stp", 0, 24)],
    "foreign_beside": banks(DYN) + [("gpiochip608", "gpio-stp", 608, 24)],
    "two_missing": banks(DYN)[:3],
    "label3digits": banks(DYN) + [("gpiochip700", "gpio100", 700, 8)],
}
PINS = sorted(set(list(range(0, 162)) + [200, 255, 3199, 3200, 3207]))


def ref(chips, pin):
    if chips is None:
        return pin
    falcon = [c for c in chips if re.fullmatch(r"gpio\d{1,2}", c[1])]
    if not falcon:
        return pin
    for _d, label, base, ng in falcon:
        if int(label[4:]) == pin // 32:
            return base + pin % 32 if pin % 32 < ng else -1
    return -1


def make_fixture(root, chips):
    d = os.path.join(root, "sys/class/gpio")
    if chips is None:
        os.makedirs(os.path.join(root, "sys/class"), exist_ok=True)
        return
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "export"), "w"):
        pass
    for name, label, base, ng in chips:
        os.makedirs(os.path.join(d, name))
        for k, v in (("label", label), ("base", base), ("ngpio", ng)):
            with open(os.path.join(d, name, k), "w") as f:
                f.write("%s\n" % v)


GPIO_NUM_RX = re.compile(r"^gpio_num\(\) \{\n.*?^\}\n", re.S | re.M)


def sh_answers(qemu, broot, fn, root, pins):
    script = fn.replace("/sys/class/gpio", root + "/sys/class/gpio")
    script += "for p in %s; do if gpio_num $p; then echo \"$p $gpio_n\"; else echo \"$p -1\"; fi; done\n" % " ".join(map(str, pins))
    p = subprocess.run([qemu, "-L", broot] + qemu_target.args(broot) + [os.path.join(broot, "bin/busybox"), "sh", "-c", script],
                       capture_output=True,
                       text=True, timeout=300, env=dict(os.environ, QEMU_CPU="34Kf"))
    return parse(p.stdout)


def c_answers(qemu, mips, root, pins):
    p = subprocess.run([qemu, "-cpu", "34Kf", mips, root] + [str(x) for x in pins], capture_output=True, text=True, timeout=300)
    return parse(p.stdout)


def parse(text):
    out = {}
    for l in text.splitlines():
        m = re.fullmatch(r"(\d+) (-?\d+)", l.strip())
        if m:
            out[int(m.group(1))] = int(m.group(2))
    return out


CHIP_GRID = [(lb, b, n, pin) for lb in ("gpio0", "gpio1\n", "gpio4", "gpio10", "gpio100", "gpio", "gpiox", "gpio0x", "stp", "gpio2 ")
             for b in ("0", "512", "527\n", "x", "") for n in ("15", "0", "32\n", "") for pin in (0, 5, 14, 15, 31, 32, 45, 64, 330)]


def chip_ref(label, base, ng, pin):
    m = re.fullmatch(r"gpio(\d{1,2})\n?", label)
    if not m:
        return -3
    if int(m.group(1)) != pin // 32:
        return -2
    mb, mn = re.match(r"\d+", base), re.match(r"\d+", ng)
    if not mb or not mn or pin % 32 >= int(mn.group(0)):
        return -1
    return int(mb.group(0)) + pin % 32


def host_chip_answers(host):
    out = []
    for lb, b, n, pin in CHIP_GRID:
        p = subprocess.run([host, "--chip", lb, b, n, str(pin)], capture_output=True, text=True, timeout=30)
        out.append(int(p.stdout.strip()) if re.fullmatch(r"-?\d+", p.stdout.strip()) else None)
    return out


def run_all(a, fn, host, mips, quiet=False):
    """-> (fails, checks)"""
    fails, checks = [], 0
    work = tempfile.mkdtemp(prefix="gpio_t.", dir=a.work)
    try:
        for name, chips in FIXTURES.items():
            root = os.path.join(work, name)
            make_fixture(root, chips)
            want = {p: ref(chips, p) for p in PINS}
            got_sh = sh_answers(a.qemu, a.root, fn, root, PINS) if fn is not None else None
            got_c = c_answers(a.qemu, mips, root, PINS) if mips else None
            for who, got in (("SH", got_sh), ("C", got_c)):
                if got is None:
                    continue
                if len(got) != len(PINS):
                    print("BROKEN PROBE: %s gave %d answers of %d on fixture %s" % (who, len(got), len(PINS), name))
                    sys.exit(2)
                for p in PINS:
                    checks += 1
                    if got[p] != want[p]:
                        fails.append("%s %s pin %d: %s, the model %s" % (who, name, p, got[p], want[p]))
        if host:
            for (lb, b, n, pin), g in zip(CHIP_GRID, host_chip_answers(host)):
                checks += 1
                w = chip_ref(lb, b, n, pin)
                if g != w:
                    fails.append("C chip %r %r %r pin %d: %s, the model %s" % (lb, b, n, pin, g, w))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not quiet:
        for f in fails[:40]:
            print("FAIL " + f)
    return fails, checks


SH_MUTANTS = [
    ("sh_identity", "\tgpio_n=\n", "\tgpio_n=$1; return 0\n"),
    ("sh_no_ngpio_bound", '\t\t[ $(($1 % 32)) -lt "$n" ] || return 1\n', ""),
    ("sh_no_falcon_refusal", '\t[ -n "$falcon" ] && return 1\n', ""),
    ("sh_any_gpio_label", "gpio[0-9]|gpio[0-9][0-9]) falcon=1", "gpio*) falcon=1"),
]
C_MUTANTS = [
    ("c_no_ngpio_bound", "if (b < 0 || n < 0 || (long)off >= n)", "if (b < 0 || n < 0)"),
    ("c_any_bank", "\tif ((u32)bank != pin / 32u)\n\t\treturn -2;\n", ""),
    ("c_three_digit_label", "if (bank < 0 || e - (label + 4) > 2 || (*e && *e != '\\n'))", "if (bank < 0 || (*e && *e != '\\n'))"),
    ("c_offset_not_mod", "return omng_gpio_line(base, ngpio, pin % 32u);", "return omng_gpio_line(base, ngpio, pin);"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sh", required=True, help="gpio_setup.sh (the image's)")
    ap.add_argument("--root", required=True, help="the image rootfs: its bin/busybox runs the shell side")
    ap.add_argument("--qemu", default="qemu-mips-static")
    ap.add_argument("--mips", required=True, help="the MIPS gpio_test")
    ap.add_argument("--host", required=True, help="the host gpio_test (pure half)")
    ap.add_argument("--work", required=True)
    ap.add_argument("--mutants", action="store_true")
    ap.add_argument("--header", help="omng_gpio.h (for --mutants)")
    ap.add_argument("--host-build", help="for --mutants: the host compile command; {src} (gpio_test.c beside the mutated header) "
                                         "and {out} are filled in")
    a = ap.parse_args()
    for p in (a.sh, a.mips, a.host, os.path.join(a.root, "bin/busybox")):
        if not os.path.exists(p):
            print("BROKEN PROBE: missing %s" % p)
            sys.exit(2)
    os.makedirs(a.work, exist_ok=True)
    m = GPIO_NUM_RX.search(open(a.sh).read())
    if not m:
        print("BROKEN PROBE: no gpio_num() in %s" % a.sh)
        sys.exit(2)
    fn = m.group(0)
    fails, checks = run_all(a, fn, a.host, a.mips)
    print("gpio_test: %d checks (%d fixtures x %d pins x SH/C + %d pure-half cases), %d failed" % (
        checks, len(FIXTURES), len(PINS), len(CHIP_GRID), len(fails)))
    if fails:
        sys.exit(1)
    if not a.mutants:
        sys.exit(0)
    if not a.header or not a.host_build:
        print("--mutants needs --header and --host-build")
        sys.exit(3)
    survived = 0
    for name, old, new in SH_MUTANTS:
        if fn.count(old) != 1:
            print("BROKEN PROBE: shell mutant %s: its text is not in gpio_num exactly once" % name)
            sys.exit(2)
        mf, _ = run_all(a, fn.replace(old, new), None, None, quiet=True)
        print("  %-8s %-24s %s" % ("caught" if mf else "SURVIVED", name, mf[0] if mf else ""))
        survived += not mf
    hdr = open(a.header).read()
    for name, old, new in C_MUTANTS:
        if hdr.count(old) != 1:
            print("BROKEN PROBE: C mutant %s: its text is not in %s exactly once" % (name, a.header))
            sys.exit(2)
        d = tempfile.mkdtemp(prefix="gpio_mut.", dir=a.work)
        try:
            with open(os.path.join(d, "omng_gpio.h"), "w") as f:
                f.write(hdr.replace(old, new))
            # the test's own copy beside the mutated header: a quoted #include searches the including file's directory first
            src = os.path.join(d, "gpio_test.c")
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(a.header)), "gpio_test.c"), src)
            out = os.path.join(d, "gpio_test")
            b = subprocess.run(a.host_build.format(src=src, out=out), shell=True, capture_output=True, text=True)
            if b.returncode != 0:
                print("BROKEN PROBE: C mutant %s did not build: %s" % (name, b.stderr[-400:]))
                sys.exit(2)
            mf, _ = run_all(a, None, out, None, quiet=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        print("  %-8s %-24s %s" % ("caught" if mf else "SURVIVED", name, mf[0] if mf else ""))
        survived += not mf
    print("gpio_test mutants: %d, survived %d" % (len(SH_MUTANTS) + len(C_MUTANTS), survived))
    sys.exit(1 if survived else 0)


if __name__ == "__main__":
    main()
