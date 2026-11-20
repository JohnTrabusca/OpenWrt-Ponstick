# vendor_exec_diff cases/ — the contract for adding a vendor tool

Each vendor CLI's exec-diff cases and controls live in ONE self-registering module here, so parallel #589 port agents
each drop a file instead of all editing `../vendor_exec_diff.py`. The core (`../vendor_exec_diff.py`) auto-discovers
every `cases/*.py` and never needs editing to add a tool.

## How discovery works
On startup the core calls `load_cases()`, which: (1) puts this directory on `sys.path`; (2) imports every `cases/*.py`
(except `__`-prefixed); (3) **injects the `CORE_API` helpers into each module's globals** — so your control bodies call
`check(...)`, `Tree(...)`, `compare_axes(...)`, `run_chroot(...)`, `report_cmp(...)`, `float_aware_stdout_eq(...)`, etc.
by **bare name** (do NOT `import vendor_exec_diff` — it would be circular, and injection makes it unnecessary); (4) calls
`register(harness)` on every module that defines it. A module that defines `register` is a TOOL; one that does not (e.g.
`_top_common.py`, the shared otop/gtop machinery) is a helper that only receives the injection. The `--only` list and the
`--our-*` argparse flags are built from the registered tools, in `order`.

**Scoped import (parallel agents in ONE tree).** By default the loader imports EVERY `cases/*.py`, so when several
agents each drop a new `cases/<tool>.py` concurrently, one agent's run would import another's half-written module →
`ImportError` → a spurious failure (the broken-instrument trap). When the run is scoped to a SUBSET of tools — `--only
<tools>` and/or the `VEXD_ONLY_LOAD=<tools>` env (UNIONed; peeked from argv/env because the loader runs before argparse)
— the loader imports ONLY those tool modules; a shared helper (`_top_common.py`) is pulled in TRANSITIVELY by the
importing tool's `from _top_common import ...`, so a sibling's broken/incomplete `cases/*.py` that no loaded tool imports
is never imported. A run with no `--only` (or one listing every discovered tool) imports everything exactly as before.
A non-loaded sibling's `--our-*` flags on the command line are absorbed and ignored (so the Makefile can pass the full
`$(VEXD_ARGS)` to a scoped run); any OTHER unknown flag — a typo, or a wrong mutant suffix for a LOADED tool — is still a
usage error (rc 2), never silently swallowed.

`CORE_API` (bare names available in your module): `check, broken, Tree, compare_axes, all_equal, report_cmp, _short,
AXES, ioctl_evidence, run_chroot, byte_patch, read_bytes, float_aware_stdout_eq, float_aware_line_eq, CHROOT, QCPU`.
Import `os`/`shutil`/`socket`/etc. yourself (stdlib is not injected).

## The contract — a tool module MUST provide
1. `OUR_BINS` — a list of `(flag, help)` pairs, e.g. `[("--our-foo", "..."), ("--our-foo-mut1", "...")]`. The core adds
   each as an argparse flag; argparse derives the dest (`--our-foo-mut1` → `a.our_foo_mut1`). Use `""` default (the core
   does). Your `run()` reads these off `a`.
2. `def run(a, build, workroot):` — this tool's WHOLE control block. It runs the vendor-vs-vendor controls
   unconditionally, and the ours-vs-vendor / mutant controls guarded by `if a.our_foo:` (validate the path with
   `if not os.path.isfile(...): broken(...)`, then `os.path.realpath(...)`). Every assertion goes through `check(name,
   cond, detail)`; `name` is unique and prefixed with the tool name (e.g. `foo.determinism.<case>`). A verb that MUST
   issue a GPON ioctl but recorded none calls `broken(...)` (BROKEN PROBE, never a pass) — guard with `ioctl_evidence`.
3. `def register(h):` — `h.add_tool(name, order, vendor_elf, OUR_BINS, run)`. `name` is the `--only` token and the
   assertion-name prefix; `order` sets dispatch order (lower first); `vendor_elf` is the shipped ELF under
   `opt/lantiq/bin` (documentation).

## Per-case mechanics (from the core)
- `Tree(a, build, <workroot>/<tag>)` builds a per-case chroot (stock2 uClibc libs, `/dev/{onu0,optic0}`, `/fix`, `/out`).
  `t.put_vendor(name, dst, inject=True)` drops the shipped ELF and injects the fakedev shim (records GPON ioctls);
  `inject=False` leaves it plain. Place OUR static applet with `shutil.copyfile` + `chmod 0o755`.
- `run_chroot(tree, ["/"+prog]+argv)` runs it under `unshare -r -m chroot` via binfmt qemu-mips; `tree.axes(out, err,
  rc, primary_file)` returns the six-axis dict (`primary, stdout, stderr, rc, files, stub`). `compare_axes(ax1, ax2)` →
  `{axis:(eq,detail)}`; `all_equal(cmp)`; `report_cmp(tag, cmp)` prints the diff.
- Soft-float output (dBm/mW) differs ~1 ULP musl-vs-uClibc: compare it with `float_aware_stdout_eq` (tolerant on the §G
  float fields, exact elsewhere), NOT `==`.
- Shared "top"-tool machinery (proc-group dumps for otop/gtop) is in `_top_common.py`: `from _top_common import
  place_top, run_top_case, run_toptool_controls` and pass your own spec.

## The Makefile half
Add your `--our-*` test binaries to `src/<tool>/tool.mk` and append them to **`VEXD_BINS`** (prerequisites) and the
flag+path pairs to **`VEXD_ARGS`** (passed to the harness). The top Makefile assembles both from every `tool.mk`,
so no central edit is needed. Example:

    VEXD_BINS += $(BM)/foo_cli_test $(BM)/foo_cli_test_mut1
    VEXD_ARGS += --our-foo $(abspath $(BM)/foo_cli_test) --our-foo-mut1 $(abspath $(BM)/foo_cli_test_mut1)

Name your test binaries `$(BM)/<tool>...` (prefixed with the `--only` token, as every existing tool does:
`onu_cli_test`, `otop_cli_test`, `gtop_cli_test`). The isolated per-tool run below selects them with
`$(filter $(BM)/<tool>%,$(VEXD_BINS))`, so the prefix is what keeps a sibling's binaries out of your build.

## One goal per tool (W1168)
The suite runs the harness as ONE GOAL PER TOOL, `test-vendor-exec-diff-<tool>` for every `cases/*.py` not starting
with `_` (the Makefile's `VEXD_TOOLS`, the loader's own discovery rule — a new `cases/<tool>.py` gets its goal with no
edit), each the scoped run below; make runs them side by side (one process ran the tools one after another, ~11 min).
`make test-vendor-exec-diff` is their aggregate (no recipe of its own). The single-process run of every tool is the
direct call `python3 tools/vendor_exec_diff/vendor_exec_diff.py --stock2 … --cc … $(VEXD_ARGS)`.

## Parallel/isolated runs
When you are porting ONE tool in a tree a sibling agent is also editing, do NOT run the aggregate
`make test-vendor-exec-diff`: its prerequisites are every tool's goal and so every tool's binary (`$(VEXD_BINS)`), so a
sibling whose binary does not compile yet blocks your build (and `-k` still runs the others). Run the isolated per-tool
target instead (TOOL is the `--only` token / your `cases/<tool>.py` stem; `test-vendor-exec-diff-<tool>` is the same run):

    make -C omci-utils-ng test-vexd-only TOOL=onu        # or otop / gtop / <your tool>

It (1) builds ONLY your tool's binaries (`$(filter $(BM)/$(TOOL)%,$(VEXD_BINS))` — a sibling that does not compile is
never a prerequisite); (2) runs the harness with `VEXD_ONLY_LOAD=$(TOOL) --only $(TOOL)`, which imports ONLY your
`cases/<tool>.py` (plus `_top_common` if your tool uses it) and runs ONLY your tool's cases. The full `$(VEXD_ARGS)` is
still passed; the harness absorbs the other tools' `--our-*` flags and never touches their (possibly unbuilt) binaries.
The same scoping is available to a direct harness call via either `--only <tools>` or `VEXD_ONLY_LOAD=<tools>` (comma or
space separated; UNIONed).

## Behaviour-preserving rule
Moving or adding cases must not rename or drop an assertion: the full `make -C omci-utils-ng test-vendor-exec-diff`
output (every `ok/FAIL <name>` + each tool goal's final `N passed, M failed`, summed over the goals) is the contract. Read the **rc**, not stdout.
