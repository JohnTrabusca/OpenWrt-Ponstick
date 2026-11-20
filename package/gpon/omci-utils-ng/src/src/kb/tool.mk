# SPDX-License-Identifier: GPL-2.0-only
# src/kb/tool.mk — omci-utils-ng's ONE knowledge base (E4, W676; port_scoping/isp_compat/E4_knowledge_base.md). Included by
# ../../Makefile; it appends to TOOL_TESTS and to `release` (the image package package/gpon/omci-utils-ng builds `release`):
#   build/kb.json   -> /usr/share/omci-ng/assist/kb.json   the makers (vendor ids -> names), the vendor ME classes they own
#                                                         (owners, vendor_specific) and the G.988 names (TASKS #672, W975: the
#                                                         virtual-ME layouts went with the shipped virtual MEs):
#                                                         src/kb/kb.json WITHOUT its provenance (every `src`, the *_src texts —
#                                                         nothing on the unit reads them), compact (#658 F7, W910: kb_dist.py)
#   src/kb/kb.uc    -> /usr/share/omci-ng/assist/kb.uc     its reader (diagnose.uc, model.uc, rpcd luci.gpon)
# W695: kb.json's g988_names (the G.988 names of the standard classes) are WRITTEN by src/kb/gen_g988_names.py (trace_dec.c's
#   names, then Lantiq omcid 4.5.0's header in the local external_repos clone; `--check` re-derives both halves, rc 2 without
#   the clone); test-kb's names clause checks the trace_dec.c half on every run.
#
#   make test-kb      kb_dist.py --check: build/kb.json is src/kb/kb.json minus the stripped keys, byte for byte as generated;
#                     kb_check.py: the file's shape; no second vendor table in omci-utils-ng's sources or luci-app-gpon
#                     (KB_LUCI); W695: the G.988 names (standard classes only; trace_dec.c's names agree); W873 (TASKS #642):
#                     kb.uc's class owners case by case under the TARGET's ucode (KB_ROOTFS, qemu) and the keyed classes below
#                     65280 held to the owners rows; the scanner's own planted cases first
.DEFAULT_GOAL := all

KB_DIR  := src/kb
KB_LUCI ?= $(BIG)/openwrt-build/openwrt/package/luci-app-gpon
KB_ROOTFS ?= $(BIG)/openwrt-build/openwrt/build_dir/target-mips_24kc_musl/root-lantiq

KB_DIST := $(B)/kb.json

TOOL_TESTS += test-kb

release: $(KB_DIST)
$(KB_DIST): $(KB_DIR)/kb.json $(KB_DIR)/kb_dist.py
	@mkdir -p $(dir $@)
	python3 $(KB_DIR)/kb_dist.py $< $@

.PHONY: test-kb
test-kb: $(KB_DIST)
	python3 $(KB_DIR)/gen_kb_ids.py --check
	python3 $(KB_DIR)/kb_dist.py --check $(KB_DIR)/kb.json $(KB_DIST)
	python3 $(KB_DIR)/kb_check.py --luci $(KB_LUCI) --dist $(abspath $(KB_DIST)) \
	        --ucode "$(QEMU) -cpu 34Kf -L $(KB_ROOTFS) $$(python3 tools/qemu_target.py --args $(KB_ROOTFS)) \
	                 $(KB_ROOTFS)/usr/bin/ucode -L $(KB_ROOTFS)/usr/lib/ucode"
