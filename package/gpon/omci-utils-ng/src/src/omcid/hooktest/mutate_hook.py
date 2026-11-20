#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""mutate_hook.py — OUR omcid's in-process lib_hook is load-bearing where it was wired (TASKS #608). TEST ONLY.

    mutate_hook.py --top <omci-utils-ng> --work <abs dir ending in /build/scratch/omcid_hook_mut> --make-vars "<VAR=val ...>"
                   [--only name,name]

Each mutant breaks ONE property of the wiring — the routing of exactly two ids, the init at the top of main, the start-time
PON-line cycle after the options (TASKS #620), the crash handler, the raw syscalls' 32-bit timespec, and (TASKS #632 step 3,
W830) the W756 fail-fast properties src/omci_io/test/mutate_omio.py held on the code that is now omcid's (the re-raise, the maps
evidence, the marker's consumption, a disabled line left alone) — in a COPY of the tree (src, rt, tools, tests, Makefile, build/mips and build/host
with their mtimes); the mutant is CAUGHT only if its kind's command fails AND the named assertion is among the failures. A
CONTROL (the unmutated copy, every kind used) must pass first. Every needle must occur exactly once (else BROKEN).
rc 0 every mutant caught · 1 a mutant survived · 2 broken probe. The only delete: <work>/<name>, after a realpath check.
The control and the mutants run in tools/test_slots.py's machine-wide pool (TASKS #512), output printed in serial order.
"""
import argparse, os, shutil, subprocess, sys

API = "src/omcid/omcid_api.c"
MAIN = "src/omcid/omcid_main.c"
HOOKH = "src/omcid/omcid_hook.h"      # (TASKS #632 step 3: src/omci_io/omio_hook.h)
CRASH = "src/omcid/omcid_sys_crash.c" # (TASKS #632 step 3: src/omci_io/omio_crash.c, OMIO-FAILFAST)
ROUTE = "\tif (omio_hook_id(cmd))\n\t\treturn omio_hook(fd, cmd, x, dev_next);"
INIT = "\tomio_init();\n\tslog_open(\"omcid\", SLOG_PID, LOG_DAEMON);"
# (name, [(file, needle, replacement)], kind, the assertion that must fail)
MUTANTS = [
    # the routing (omcid_api.c dev_ioctl): a third id through the hook — the optic event FIFO pop
    ("route_third_id", [(API, ROUTE, ROUTE.replace("omio_hook_id(cmd)", "omio_hook_id(cmd) || cmd == OMCID_IOC_OPTIC_EVENT_FIFO"))],
     "hook", "FAIL bypass.counters_unchanged"),
    # every id through the hook (the .so's ioctl() without its test)
    ("route_every_id", [(API, ROUTE, ROUTE.replace("omio_hook_id(cmd)", "omio_hook_id(cmd) || cmd"))],
     "hook", "FAIL bypass.counters_unchanged"),
    # TX skips the hook (only the event FIFO routed)
    ("route_skip_tx", [(API, ROUTE, ROUTE.replace("omio_hook_id(cmd)", "cmd == OMCID_IOC_EVENT_FIFO"))],
     "hook", "FAIL tx.counted_upstream"),
    # RX skips the hook (omci_rx_event straight to ioctl)
    ("route_skip_rx", [(API, "\trc = dev_ioctl(ctx->onu_fd_nfc, OMCID_IOC_EVENT_FIFO, &x);",
                        "\trc = ioctl(ctx->onu_fd_nfc, OMCID_IOC_EVENT_FIFO, &x);")],
     "hook", "FAIL rx.counted_downstream"),
    # the shared predicate (omio_hook.h) loses the send id: both builds; the omcid routing test sees it
    ("predicate_drops_send", [(HOOKH, "#define OMIO_HOOK_BYPASS(req) ((req) != OMIO_HOOK_SEND && (req) != OMIO_HOOK_EVENT)",
                               "#define OMIO_HOOK_BYPASS(req) ((req) != OMIO_HOOK_EVENT)")],
     "hook", "FAIL tx.counted_upstream"),
    # the init: not called by omcid's main — the real daemon has no fail-fast handler (dies by the signal, no line)
    ("no_init", [(MAIN, INIT, "\tslog_open(\"omcid\", SLOG_PID, LOG_DAEMON);")],
     "crash_real", "FAIL omcid_kill.one_line"),
    # (init_after_options retired with TASKS #620: it guarded "the respawn's line cycle runs before the options", which #620
    # REVERSED on purpose — the cycle is omio_start_cycle, after the options, so `omcid -h` touches neither the line nor the
    # marker. What stays is omio_init's crash handler before the options, which no suite can observe: nothing in the option
    # parser faults on demand.)
    # the start-time cycle BEFORE the options: `omcid -h` consumes the crash marker
    ("start_cycle_before_options", [(MAIN, "\tg_argc = argc;\n", "\t(void)omio_start_cycle(NULL);\n\tg_argc = argc;\n")],
     "crash_real", "FAIL omcid_respawn.help_leaves_the_marker"),
    # no start-time cycle at all: the real daemon's start after a crash takes no marker and cycles nothing
    ("no_start_cycle", [(MAIN, "\t\tint sc = omio_start_cycle(&crashed);", "\t\tint sc = OMIO_START_FIRST;")],
     "crash_real", "FAIL omcid_respawn.respawn_ran_after_the_options"),
    # the status document not read: a restart (no crash) is taken for the boot's first start — the line is not cycled
    ("start_cycle_ignores_doc", [(CRASH, "\tif (c == 0 && access(OMIO_START_DOC, F_OK) != 0) return OMIO_START_FIRST;",
                                  "\tif (c == 0) return OMIO_START_FIRST;")],
     "crash_restart", "FAIL restart.line_cycled"),
    # the crash handler not installed by omio_init in-process
    ("no_failfast_install", [(CRASH, "\t\tinstall_ours(k);\n}", "\t\t(void)install_ours;\n}")],
     "hook", "FAIL init.failfast_installed_for_the_five_crash_signals"),
    # no 200 ms gap between `onules 0` and `onules 1` (TASKS #608 (2) W833: the gap is musl's nanosleep now; until then the
    # mutant swapped the raw syscall's 32-bit timespec for musl's 64-bit one, which made the same gap 0)
    ("timespec_gap", [(CRASH, "\t\tif (down) nanosleep(&gap, NULL);", "\t\tif (down) (void)gap;")],
     "crash_fake", "FAIL respawn.line_off_200ms"),
    # ... and mono_s reads the nanoseconds (W833: musl's clock_gettime; until then the raw syscall's 32-bit timespec read as 64)
    ("timespec_mono", [(CRASH, "\treturn (u32)ts.tv_sec;", "\treturn (u32)ts.tv_nsec;")],
     "crash_fake", "FAIL segv.marker_mono_s_is_now"),
    # ---- TASKS #632 step 3 (W830): mutate_omio.py's W756 mutants on the code omcid kept (omcid_sys_crash.c), re-aimed at the
    # in-process crash scenarios (crash_inproc.py) — the .so-only ones are RETIRED_OMIO below
    # dying by exit_group instead of by the signal (no re-raise)
    ("w756_no_reraise", [(CRASH, "\tsyscall(SYS_tgkill, getpid(), gettid(), sig);\n", "")],
     "crash_fake", "FAIL segv.died_by_the_signal"),
    # the evidence: no /proc/self/maps lookup
    ("w756_no_maps", [(CRASH, "\tmaps_lookup(m, 2);\n", "\t(void)maps_lookup;\n")],
     "crash_fake", "FAIL segv.pc_in_fault_here"),
    # the respawn: the marker never consumed; a disabled line cycled
    ("w756_marker_not_consumed", [(CRASH, "\tif (rename(OMIO_CRASH_PATH, OMIO_CRASH_LAST) != 0) {",
                                   "\tif (0) {")],
     "crash_fake", "FAIL respawn.consumed_once"),
    ("w756_disabled_line_cycled", [(CRASH, "\tif (st != 1) {", "\tif (st == -1) {")],
     "crash_fake", "FAIL respawn.disabled_line_left_alone"),
    # TASKS #688 (W1107): the start cycle is a re-registration and never announces itself — re-enabled from the caller (the
    # leave passed off as a reboot with the decision on) or in the one leave (src/common/omng_line.c's guard inverted)
    ("start_cycle_as_reboot", [(CRASH, "OMNG_LINE_REREGISTER, false, &lr);", "OMNG_LINE_REBOOT, true, &lr);")],
     "crash_gasp", "FAIL gasp.restart_never_announces"),
    ("start_cycle_guard_inverted", [("src/common/omng_line.c", "if (why == OMNG_LINE_REREGISTER) announce = false;",
                                     "if (why == OMNG_LINE_REREGISTER) announce = true;")],
     "crash_gasp", "FAIL gasp.restart_never_announces"),
]

# src/omci_io/test/mutate_omio.py (test-omio-mutants) is deleted with src/omci_io (TASKS #632 step 3, W830). Its 32 mutants,
# each re-aimed above or RETIRED here with its verdict — never dropped silently:
_SO = "its arm is lib_hook.so's (src/omci_io), deleted"
_FLOOR = ("omio_apply.c — lib_hook's floor — is not shipped since TASKS #632 N2.1 (the policy stage's floor replaced it) and is "
          "deleted at step 3; the shipped floor is held EQUAL to the PINNED omio_apply.c on every case by pol_grid_test "
          "(build/scratch/lhref's grid_ref_floor.o, pol/pol.mk; grid_test until TASKS #658) and its own behaviours are "
          "pol_mutants.py's")
RETIRED_OMIO = {
    "d13_builtin_list": _FLOOR, "d13_builtin_list_on_wire": _FLOOR, "d14_mask_at_result_byte": _FLOOR,
    "d14_failed_get_rewritten": _FLOOR, "d14_upload_skipped": _FLOOR, "d14_upload_wrong_offset": _FLOOR,
    "d14_upload_any_header_class": _FLOOR, "w503_vendor_rewrite": _FLOOR, "w503_equip_rewrite": _FLOOR,
    "w503_version_over_vendor": _FLOOR, "f8_any_action": _FLOOR,
    "d14_upload_precheck_skips": "the pre-check (omio.h) was the .so's snapshot skip; " + _FLOOR,
    "f7_precheck_skips_onu_g": "the pre-check (omio.h) was the .so's snapshot skip; " + _FLOOR,
    "w503_precheck_wide": "the pre-check (omio.h) was the .so's snapshot skip; " + _FLOOR,
    "f4_one_retry_only": _SO + ": the cfg-page mapping retry (try_map); OUR omcid maps no cfg page since N2.3",
    "f4_one_retry_only_wire": _SO + ": the cfg-page mapping retry; no cfg page since N2.3",
    "f5_unchecked_fallback": _SO + ": the torn-table fallback of the cfg page; no cfg page since N2.3",
    "f6_enosys": _SO + ": a dlsym miss of the real ioctl(); in process omcid calls the driver directly (dev_next)",
    "f7_snapshot_default_cfg": _SO + ": the cfg snapshot's cost on the default path; the in-process cost ceilings are hub_equiv "
                               "`cost` (INPROC_COST_CEILING)",
    "w756_no_interposition": _SO + ": the signal() interposition existed for stock2's omcid, whose own SIGSEGV handler parked "
                             "for ever; OUR omcid installs no crash handler of its own (OMCID-FIX(no sleeping segv handler)), "
                             "so in process there is nothing to interpose",
    "w756_no_interposition_lock": "as w756_no_interposition",
    "w756_sigaction_passthrough": "as w756_no_interposition (the sigaction() half)",
    "w756_term_dropped": "as w756_no_interposition (the pass-through of a non-crash signal)",
    "w756_no_init_install": _SO + ": DT_INIT; in process omio_init installs the handler at the top of omcid's main — "
                            "no_failfast_install and no_init above",
    "w756_no_rereg": _SO + ": the DT_INIT respawn; in process the line cycle is omio_start_cycle — no_start_cycle above",
    "w756_restart_not_recognised": _SO + ": config_onu's restart exception; OUR omcid has none since #620 (crash_inproc.py "
                                   "respawn.config_onu_restart_marker_no_exception asserts it)",
    "w802_session_keeps_store": "the virtual-ME store it reset went with the policy stage (TASKS #672, W975): no session state "
                                "is left in the hook",
}
# TASKS #672 (W975): retired with the policy stage and test-omcid-hook-equiv (hub_equiv.py / hub_inproc.c, deleted) —
#   route_skip_tx_equiv  the hub equivalence saw a missing mock rewrite; there is no rewrite any more, and route_skip_tx above
#                        (FAIL tx.counted_upstream) is the routing's guard
# TASKS #688 (W1107): retired when a re-registration stopped sending a Dying_Gasp (src/common/omng_line.h) —
#   start_cycle_no_dying_gasp / start_cycle_ignores_persona  the cycle no longer reads the previous omcid's decision; what
#                        would bring the Dying_Gasp back is start_cycle_as_reboot / start_cycle_guard_inverted above
#   start_cycle_no_grace the cycle never waits (it sends nothing); the reboot's grace is test-line's `grace` mutant

KINDS = {
    "hook": ["make test-omcid-hook"],
    "crash_fake": ["make test-omcid-hook-crash OMCID_CRASH_ONLY=segv,respawn"],
    "crash_real": ["make test-omcid-hook-crash OMCID_CRASH_ONLY=omcid_kill,omcid_respawn"],
    "crash_restart": ["make test-omcid-hook-crash OMCID_CRASH_ONLY=restart"],
    "crash_gasp": ["make test-omcid-hook-crash OMCID_CRASH_ONLY=gasp"],
}


class Broken(Exception):
    pass


def sh(cmd, cwd, env, timeout=1800):
    p = subprocess.run(cmd, shell=True, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).decode(errors="replace")


def slots():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools")
    if not os.path.isfile(os.path.join(d, "test_slots.py")):
        return None
    sys.path.insert(0, os.path.realpath(d))
    import test_slots
    return test_slots


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--make-vars", default="")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    top, work = os.path.realpath(a.top), os.path.realpath(a.work)
    if not work.endswith("/build/scratch/omcid_hook_mut") or ".." in a.work:
        print("mutate_hook: BROKEN: --work must end in /build/scratch/omcid_hook_mut"); return 2
    os.makedirs(work, exist_ok=True)
    want = [n for n in a.only.split(",") if n]
    unknown = sorted(set(want) - {m[0] for m in MUTANTS})
    if unknown:                                   # W1092: an unknown name was dropped silently (the run "passed" without it)
        print("mutate_hook: BROKEN: --only names no such mutant: %s" % ", ".join(unknown)); return 2
    muts = [m for m in MUTANTS if not want or m[0] in want]
    if not muts:
        print("mutate_hook: BROKEN: no mutant selected"); return 2

    def copy(name, mut):
        d = os.path.join(work, name)
        if os.path.lexists(d):
            if os.path.islink(d) or not os.path.realpath(d).startswith(work + "/"):
                raise Broken("mutate_hook: BROKEN: refusing to remove %s" % d)
            shutil.rmtree(d)
        c = os.path.join(d, "omci-utils-ng")
        os.makedirs(c)
        for sub in ("src", "lib", "tools", "tests"):
            shutil.copytree(os.path.join(top, sub), os.path.join(c, sub), symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(os.path.join(top, "Makefile"), c)
        for sub in ("mips", "host"):
            if os.path.isdir(os.path.join(top, "build", sub)):
                shutil.copytree(os.path.join(top, "build", sub), os.path.join(c, "build", sub), symlinks=True)
        for f, needle, repl in (mut[1] if mut else []):
            p = os.path.join(c, f)
            t = open(p).read()
            if t.count(needle) != 1:
                raise Broken("mutate_hook: BROKEN: needle of %s found %d times in %s" % (name, t.count(needle), f))
            open(p, "w").write(t.replace(needle, repl))
            os.utime(p)
        return c

    def run(c, kind):
        env = dict(os.environ, MAKEFLAGS="")
        out = ""
        for cmd in KINDS[kind]:
            rc, o = sh(cmd + " " + a.make_vars, c, env)
            out += o
            if rc:
                return rc, out
        return 0, out

    kinds = sorted({m[2] for m in muts})

    def control(_):
        try:
            c = copy("control", None)
        except Broken as e:
            return "broken", str(e)
        for k in kinds:
            rc, out = run(c, k)
            if rc:
                return "fail", "mutate_hook: BROKEN: the CONTROL fails %s (rc %d)\n%s" % (k, rc, out[-2500:])
        shutil.rmtree(os.path.join(work, "control"))
        return "ok", None

    def mutant(m):
        try:
            c = copy(m[0], m)
        except Broken as e:
            return "broken", str(e), False
        rc, out = run(c, m[2])
        caught = rc != 0 and m[3] in out
        if rc != 0 and not caught and ("error:" in out or "BROKEN" in out):
            return "broken", "mutate_hook: BROKEN: %s failed to build or probe\n%s" % (m[0], out[-2000:]), False
        fails = [l for l in out.splitlines() if l.startswith("FAIL ")]
        if caught:
            shutil.rmtree(os.path.join(work, m[0]))
        return "ok", "mutate_hook: %-22s %-8s %s%s" % (m[0], "caught" if caught else "SURVIVED", m[3],
                                                       "" if caught else "  (failures: %s)" % fails[:6]), caught

    ts = slots()
    items = [None] + muts
    fn = lambda it: control(it) if it is None else mutant(it)
    res = ts.pmap(fn, items, rss_mb=600, label="omcid_hook_mut") if ts else [fn(x) for x in items]
    st, msg = res[0]
    if st != "ok":
        print(msg); return 2
    print("mutate_hook: control passes (%s)" % ", ".join(kinds))
    survived = 0
    for st, line, caught in res[1:]:
        print(line)
        if st != "ok":
            return 2
        survived += not caught
    print("mutate_hook: %d mutants, %d caught, %d survived" % (len(muts), len(muts) - survived, survived))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
