# SPDX-License-Identifier: GPL-2.0-only
# src/qos_prov/tool.mk — which provider limit (OMCI traffic descriptor, ME 280) programmed which shaper / meter (TASKS #531, W764;
# rule port_scoping/a4_specs/W764_531_shaper_provenance.md §2, document port_scoping/omci_utils/STATUS_SCHEMA.md §20): ucode, no
# build step. Included by ../../Makefile; it only appends to TOOL_TESTS.
#
#   qos_prov.uc       -> /usr/share/omci-ng/assist/qos_prov.uc  (a script: loadfile(path)() = { join, document, text, mib_from_doc,
#                                                               mib_from_text, trace_from_text, meter_readback, shaper_readback })
#   omci_qos_prov.uc  -> /usr/bin/omci_qos_prov                 (--json | --text, --mib / --mib-text / --trace-text / --qos-hw /
#                                                               --no-hw / --iop-mask)
#
#   make test-qos_prov          qos_prov_test.py on the IMAGE's ucode under qemu-mips (QOS_PROV_ROOT, as test-model): the oracle's
#                               meter / shaper conversions vs an independent model, omcid's acceptance check, every tester
#                               recording (port_scoping/tester_logs) and the live unit's capture vs their golden documents,
#                               every branch of the rule, the schema, the CLI (~10 s)
#   make test-qos_prov-mutants  every mutant of qos_prov_test.py MUTANTS must make a named check fail (~45 s, in parallel)
#   make test-qos_prov-update   rewrite test/golden/*.json from the current qos_prov.uc — READ THE DIFF
#   make test-qos_prov-pin QOS_PROV_REC=<tester_logs dir>   rewrite ONLY that recording's golden (every other one compared):
#                               filing one new report (TASKS #715; port_scoping/scripts/tester_report.py --file runs it)
#   make test-qos_prov-status   the live document (identity canaries planted in its MIB input) -> $(STATUS_JSON_DIR)/qos_prov/
#                               (a test-status-json producer)
.DEFAULT_GOAL := all

QOS_PROV_DIR  := src/qos_prov
QOS_PROV_ROOT ?= $(BIG)/openwrt-build/openwrt/build_dir/target-mips_24kc_musl/root-lantiq
QOS_PROV_ARGS  = --root $(QOS_PROV_ROOT)

TOOL_TESTS += test-qos_prov test-qos_prov-mutants

.PHONY: test-qos_prov test-qos_prov-mutants test-qos_prov-update test-qos_prov-pin test-qos_prov-status
test-qos_prov: | $(SCRATCH)
	$(SCRATCH_LOCK) --ex $(abspath $(SCRATCH))/qos_prov -- python3 $(QOS_PROV_DIR)/test/qos_prov_test.py $(QOS_PROV_ARGS) \
	    --scratch $(abspath $(SCRATCH))/qos_prov

test-qos_prov-mutants: | $(SCRATCH)
	$(SCRATCH_LOCK) --ex $(abspath $(SCRATCH))/qos_prov_mut -- python3 $(QOS_PROV_DIR)/test/qos_prov_test.py $(QOS_PROV_ARGS) \
	    --scratch $(abspath $(SCRATCH))/qos_prov_mut --mutants-only

test-qos_prov-update: | $(SCRATCH)
	$(SCRATCH_LOCK) --ex $(abspath $(SCRATCH))/qos_prov -- python3 $(QOS_PROV_DIR)/test/qos_prov_test.py $(QOS_PROV_ARGS) \
	    --scratch $(abspath $(SCRATCH))/qos_prov --update

test-qos_prov-pin: | $(SCRATCH)
	@[ -n "$(QOS_PROV_REC)" ] || { echo "test-qos_prov-pin: QOS_PROV_REC=<tester_logs directory> is required" >&2; exit 2; }
	$(SCRATCH_LOCK) --ex $(abspath $(SCRATCH))/qos_prov -- python3 $(QOS_PROV_DIR)/test/qos_prov_test.py $(QOS_PROV_ARGS) \
	    --scratch $(abspath $(SCRATCH))/qos_prov $(foreach r,$(QOS_PROV_REC),--update-rec $(r))

test-status-json: test-qos_prov-status
test-qos_prov-status: | status-json-stamp
test-qos_prov-status: | $(SCRATCH)
	$(SCRATCH_LOCK) --ex $(abspath $(SCRATCH))/qos_prov_status -- python3 $(QOS_PROV_DIR)/test/qos_prov_test.py $(QOS_PROV_ARGS) \
	    --scratch $(abspath $(SCRATCH))/qos_prov_status --status-json $(STATUS_JSON_DIR)
