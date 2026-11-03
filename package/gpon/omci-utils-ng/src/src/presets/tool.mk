# SPDX-License-Identifier: GPL-2.0-only
# src/presets/tool.mk — the identity presets of provider ONT models (TASKS #486 P6, DESIGN_COMPAT_ASSISTANT.md §7): a data
# file, nothing to build. Included by ../../Makefile; it only appends to TOOL_TESTS. Notes: port_scoping/isp_compat/IMPL_P6.md.
#
#   presets.json      -> /usr/share/omci-ng/presets.json   (read by luci.gpon assist_presets: the Connection page's
#                                                          identity form offers them; only the named fields pass)
#   gen_presets.py    writes presets.json from the public sources it names (boa disassembly: needs python3-capstone)
#   test_presets.py   the checks: shape, OMCI widths, the unit's value grammar, NO serial / MAC / key shape anywhere,
#                     25 mutants that must each be refused, and the page/rpcd field agreement (PRESETS_LUCI)
#
#   make test-presets   gen_presets.py --check (skipped, and SAID so, when the local sources are absent) + test_presets.py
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
