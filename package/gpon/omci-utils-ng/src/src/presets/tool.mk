# SPDX-License-Identifier: GPL-2.0-only
# src/presets/tool.mk — THE PERSONA LIBRARY (W1189 §1.2; TASKS #694 / #695 / #734): the stock ONT models and OMCI software
# families OUR omcid answers the OLT as — data, nothing compiled into a program. Included by ../../Makefile; it appends to
# TOOL_TESTS and to `release` (the image package package/gpon/omci-utils-ng builds `release`). The schema and the rules:
# src/omcid/omcid_library.h (the ONE loader), port_scoping/a4_specs/W1189_identity_build_spec.md §1.2.
#
#   stacks.json · devices.d/<name>.json · labels.json      the FRAGMENTS (lib_dist.py's docstring: what each holds)
#   build/personas.json -> /usr/share/omci-ng/personas.json   ONE file, library format 3, the provenance texts dropped
#                                                          (lib_dist.py: `make library`, `release`)
#   persona/*.ini       -> /usr/share/omci-ng/persona/     the MIB template of each template device (fgw6.ini, g010g_r.ini)
#   gen_labels.py       writes labels.json (the label devices) from the public sources it names (boa disassembly: needs
#                       python3-capstone); the sources live in the checkout LIB_SOURCES (a worktree has none: the main one)
#   quirks.json         the quirk words, the device each was added for and its task (W1189 §5 T2's KPI); not installed
#   test_library.py     the data's checks: label devices' shape, OMCI widths, the unit's value grammar, NO serial / MAC / key
#                       shape anywhere, name stability, the quirk rows — each with a mutant that must be refused
#
#   make library        build/personas.json
#   make test-library   gen_labels.py --check (skipped, and SAID so, when the sources are absent) + lib_dist.py --check /
#                       --selftest + test_library.py; that THE loader takes the library is make test-omcid-persona's (the
#                       omcid unit tests load build/personas.json and persona/ before any test: src/omcid/tool.mk)
.DEFAULT_GOAL := all

LIB_DIR      := src/presets
LIB_DIST     := $(B)/personas.json
LIB_SOURCES  ?= $(BIG)
LIB_GPON_CFG ?= $(BIG)/openwrt-build/openwrt/package/gpon/gpon-stack-config/files/etc/config/gpon
LIB_FRAGS    := $(LIB_DIR)/stacks.json $(LIB_DIR)/labels.json $(sort $(wildcard $(LIB_DIR)/devices.d/*.json)) \
                $(sort $(wildcard $(LIB_DIR)/persona/*.ini)) $(LIB_DIR)/lib_dist.py

TOOL_TESTS += test-library

release: $(LIB_DIST)
.PHONY: library test-library
library: $(LIB_DIST)

$(LIB_DIST): $(LIB_FRAGS)
	@mkdir -p $(dir $@)
	python3 -B $(LIB_DIR)/lib_dist.py --out $@

test-library: $(LIB_DIST)
	@python3 -B $(LIB_DIR)/gen_labels.py --top $(LIB_SOURCES) --check; rc=$$?; \
	if [ $$rc -eq 3 ]; then echo "gen_labels: the sources are absent — labels.json is NOT re-derived (not a pass of that clause)"; \
	elif [ $$rc -ne 0 ]; then exit $$rc; fi
	python3 -B $(LIB_DIR)/lib_dist.py --check $(LIB_DIST)
	python3 -B $(LIB_DIR)/lib_dist.py --selftest
	python3 -B $(LIB_DIR)/test_library.py --gpon-config $(LIB_GPON_CFG)
