#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""status_inputs_check.py — D1 (r626, W715 P1): monitor.json is written only when `st_inputs()` (monitor.c) sees a change,
so EVERY value `status_render()` prints must also be captured by `st_inputs()` — a value printed but not captured would be
published late (at the next unrelated change) or never. This is the structural half of the D1 test; the behavioural half
is monitor_sim's per-tick comparison with the text-based decision (mon_sim.c, check.py d1_verify), which can only see a
value that some sandbox scenario changes on its own.

Rule: every `M.<field>[.<sub>]` read in status_render(), and every helper it calls (tx_guard, los_restore_name, ...), must
also appear in st_inputs() — except the names in ALLOWED (with the reason). rc 0 ok, 1 a value is missing, 2 BROKEN PROBE
(a function not found, or no reference found in it — an extraction that finds nothing proves nothing).
usage: status_inputs_check.py [monitor.c]
LIMITS: textual. It sees `M.x` and plain calls inside the two function bodies; a value reached through a pointer or a
global other than M is invisible to it (none today: the render reads M, st_doc and the helpers only)."""
import os, re, sys

ALLOWED = {
    "M.tick": "the tick phase counter is left out of the comparison on purpose (F2, W490: it advances every tick)",
}
HELPERS_IGNORED = {"sb_init", "sb_puts", "sb_printf", "sb_putc", "omng_env_open", "omng_json_str", "getpid",
                   "jstr_or_null", "memset", "strlcpy", "sizeof", "if", "return", "for", "while", "switch"}


def body(src, name):
    m = re.search(r"^static [^\n;]*\b%s\([^)]*\)\n\{\n(.*?)^\}\n" % re.escape(name), src, re.S | re.M)
    return m.group(1) if m else None


def refs(b):
    return set(re.findall(r"\bM\.[a-z_0-9]+(?:\.[a-z_0-9]+)?", b))


def calls(b):
    return set(re.findall(r"\b([a-z_][a-z_0-9]*)\s*\(", b)) - HELPERS_IGNORED


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "monitor.c")
    src = open(path).read()
    rb, ib = body(src, "status_render"), body(src, "st_inputs")
    if rb is None or ib is None:
        print("status_inputs_check: BROKEN PROBE: status_render or st_inputs not found in %s" % path)
        return 2
    rr, ir = refs(rb), refs(ib)
    if len(rr) < 10 or len(ir) < 10:
        print("status_inputs_check: BROKEN PROBE: only %d / %d M.* references extracted" % (len(rr), len(ir)))
        return 2
    missing = sorted(x for x in rr - ir if x not in ALLOWED)
    helpers = sorted(calls(rb) - calls(ib))
    for x in missing:
        print("status_inputs_check: FAIL %s is printed by status_render() but not captured by st_inputs()" % x)
    for x in helpers:
        print("status_inputs_check: FAIL status_render() calls %s() but st_inputs() does not" % x)
    if missing or helpers:
        return 1
    print("status_inputs_check: OK — %d printed values, %d captured, allowed out: %s" % (len(rr), len(ir), ", ".join(sorted(ALLOWED))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
