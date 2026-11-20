#
# MA5671A port — ship ucode programs as precompiled BYTECODE (user decision 2026-10-02, TASKS #534, W657;
# DEVIATIONS §G "ucode programs ship as bytecode"; spec port_scoping/a4_specs/W657_ucode_bytecode.md).
#
# Included by include/package.mk; BuildPackage calls UcodeBytecode/BuildPackage for every binary package. For a package named in
# UCODE_BYTECODE_PACKAGES it:
#   - appends one step to the package's install recipe: scripts/ucode-bytecode.py compiles every ucode program in the package's
#     install root (IDIR) with the HOST ucode, choosing per file the options of the program that loads it on the unit (template,
#     strict, module, interpreter line) and leaving as source what cannot be bytecode (the script says which and why);
#   - adds ucode/host to the build dependencies (the compiler);
#   - adds a dependency on the virtual package $(UCODE_BYTECODE_GUARD), which ONLY our libucode provides
#     (package/utils/ucode/Makefile). THE GUARD: ucode refuses bytecode of another UCODE_BYTECODE_VERSION (program.c
#     uc_program_load: "Bytecode version mismatch"), so a libucode that is not ours, or ours with a new bytecode version, cannot
#     be installed under these packages — apk refuses the upgrade instead of LuCI, the firewall and netifd failing to load.
#     The guard ALSO names the LOADER revision (UCODE_BYTECODE_LOADER below): a fix to how libucode RUNS bytecode that the
#     helper's output depends on, with the format unchanged. r1 (W682, patch 120 in package/utils/ucode/patches): a precompiled
#     library with another module compiled into it binds its own exports — the helper ships such libraries as one bytecode file
#     loaded by name (-cdynlink), which an r0 libucode (ucode-bytecode-2 only, r609/r610) would misbind. Upstream ucode has
#     carried that fix since 2026-10-28, so its patch 120 is gone and r1 is what the source implements.
# A package that ships ucode and is not listed here keeps its sources; the image gate (port_scoping/scripts/ucode_inventory.py
# --gate, build_verify 2je) fails until it is listed or its files are ledgered with a reason.
#
# (omci-utils-ng-assist, W892 / TASKS #657 A5: the ucode half of omci-utils-ng, split out with every file it had there — its
#  model.uc -> model_load.uc embedding and DROP_AFTER row stay within ONE package, scripts/ucode-bytecode.py's unit.)
# UCODE_BYTECODE_VERSION and _MIN must equal ucode's own (program.h): ucode's Build/Prepare checks them, and the script checks
# the version byte of every file it writes. ucode writes _MIN unless a program uses a newer instruction (I_STCALL: 3), so one
# package can hold both; the guard names the newest, which a libucode must load to run them all.
#

UCODE_BYTECODE_VERSION_MIN:=2
UCODE_BYTECODE_VERSION:=3
# our libucode's loader revision (bump it with a libucode patch the helper's output RELIES on; the format stays VERSION) and the
# virtual package every bytecode package depends on. libucode also provides every older revision's name it still satisfies.
UCODE_BYTECODE_LOADER:=1
UCODE_BYTECODE_GUARD:=ucode-bytecode-$(UCODE_BYTECODE_VERSION)r$(UCODE_BYTECODE_LOADER)

UCODE_BYTECODE_PACKAGES:= \
	base-files uboot-envtools netifd firewall4 \
	luci-base luci-mod-status luci-theme-bootstrap \
	luci-theme-footstrap luci-app-gpon omci-utils-ng omci-utils-ng-assist

UCODE_BYTECODE_RUN = $(PYTHON) $(SCRIPT_DIR)/ucode-bytecode.py --ucode $(STAGING_DIR_HOSTPKG)/bin/ucode \
	--expect-version $(UCODE_BYTECODE_VERSION) --min-version $(UCODE_BYTECODE_VERSION_MIN) --native-root $(STAGING_DIR_ROOT)

define __ucode_bytecode_nl


endef

# $(1): binary package name. Called from BuildPackage right after the package's own definition is evaluated.
define UcodeBytecode/BuildPackage
ifneq ($(filter $(1),$(UCODE_BYTECODE_PACKAGES)),)
  PKG_BUILD_DEPENDS += ucode/host
  DEPENDS += +$(UCODE_BYTECODE_GUARD)
  Package/$(1)/install += $$(__ucode_bytecode_nl)	$$(UCODE_BYTECODE_RUN) --package $(1) --root $$(1)
  # a change of the rules or of the version re-packs these packages (their archives would otherwise keep the old compile)
  $(STAMP_BUILT): $(INCLUDE_DIR)/ucode-bytecode.mk $(SCRIPT_DIR)/ucode-bytecode.py
endif
endef
