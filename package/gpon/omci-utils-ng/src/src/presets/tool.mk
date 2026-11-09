# SPDX-License-Identifier: GPL-2.0-only
# src/presets/tool.mk — THE IDENTITY LIBRARY (TASKS #694, W1091): the identity presets of provider ONT models (TASKS #486 P6,
# DESIGN_COMPAT_ASSISTANT.md §7) and the persona library OUR omcid answers the OLT by (TASKS #687 / #694 / #695) — data files,
# nothing to build, nothing compiled into a program. Included by ../../Makefile; it only appends to TOOL_TESTS. Notes:
# port_scoping/isp_compat/IMPL_P6.md, src/omcid/omcid_library.h (the persona format and its ONE loader).
#
#   presets.json      -> /usr/share/omci-ng/presets.json   (read by luci.gpon assist_presets: the Connection page's
#                                                          identity form offers them; only the named fields pass)
#   personas.json     -> /usr/share/omci-ng/personas.json  (format 2: devices = stock ONT models, stacks = a maker's OMCI
#                                                          stack; read by omcid at every configuration load, validated by the
#                                                          same loader in make test-omcid-persona and by `omcid --check-persona`)
#   persona/*.ini     -> /usr/share/omci-ng/persona/       (a template device's MIB template: fgw6.ini)
#   gen_presets.py    writes presets.json from the public sources it names (boa disassembly: needs python3-capstone)
#   test_presets.py   the checks: shape, OMCI widths, the unit's value grammar, NO serial / MAC / key shape anywhere,
#                     25 mutants that must each be refused, and the page/rpcd field agreement (PRESETS_LUCI)
#
#   make test-presets   gen_presets.py --check (skipped, and SAID so, when the local sources are absent) + test_presets.py
#   (personas.json: make test-omcid-persona / test-omcid-mode — src/omcid/tool.mk)
.DEFAULT_GOAL := all

PRESETS_DIR  := src/presets
PRESETS_LUCI ?= $(BIG)/openwrt-build/openwrt/package/luci-app-gpon

TOOL_TESTS += test-presets

.PHONY: test-presets
test-presets:
	@python3 -B $(PRESETS_DIR)/gen_presets.py --check; rc=$$?; \
	if [ $$rc -eq 3 ]; then echo "gen_presets: the sources are absent — presets.json is NOT re-derived (not a pass of that clause)"; \
	elif [ $$rc -ne 0 ]; then exit $$rc; fi
	python3 -B $(PRESETS_DIR)/test_presets.py --file $(PRESETS_DIR)/presets.json --luci $(PRESETS_LUCI)
