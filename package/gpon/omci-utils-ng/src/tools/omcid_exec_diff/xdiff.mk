# SPDX-License-Identifier: GPL-2.0-only
# tools/omcid_exec_diff/xdiff.mk - TASKS #375 phase 2: the INSTRUMENTED build of OUR omcid for omcid_exec_diff.py --ours.
#
#   build/mips/omcid_xdiff   = build/mips/omcid's link line (src/omcid/tool.mk: the same sources, STATICFL/LDDYN, libng.a, the
#                              REAL libuci / libubus glue — a dynamic program since 2026-10-14, its loader + libraries put in
#                              the chroot by tools/omcid_runtime.py) + tools/omcid_exec_diff/omcidev_wrap.c + --wrap of the
#                              five device syscalls (rt_open, rt_close, rt_ioctl, rt_poll_one, rt_poll) -> the fake GPON
#                              driver of omcidev_core.h (libuci / libubus call libc directly: never wrapped). TEST ONLY.
#
# Read AFTER the top Makefile (it needs src/omcid/tool.mk's OMCID_* and the top's CC/STATICFL/LDSTATIC/BM); the top Makefile
# includes it (`-include tools/omcid_exec_diff/xdiff.mk`), so:
#   make -C omci-utils-ng omcid-xdiff-bin              (the instrumented daemon)
#   make -C omci-utils-ng test-omcid-xdiff-encode      (phase 3's encoder proof, host only)
XDIFF_DIR  := tools/omcid_exec_diff
XDIFF_WRAP := -Wl,--wrap=open -Wl,--wrap=close -Wl,--wrap=ioctl -Wl,--wrap=io_poll_one -Wl,--wrap=poll \
              -Wl,--wrap=omcid_cli_request
# (TASKS #632 N2.0: omcid_cli_request's wrap logs every command-line request and reply to /out/cli.log; TASKS #672, W975: the
#  recipe executor's write log (omcid_recipe_wnote, tagged POL) went with the executor)

$(BM)/omcid_xdiff: $(OMCID_MAIN_SRC) $(OMCID_SYS_SRC) $(OMCID_PURE_SRC) $(OMCID_GLUE_SRC) $(OMCID_HDRS) $(BM)/libng.a \
                   $(XDIFF_DIR)/omcidev_wrap.c $(XDIFF_DIR)/omcidev_core.h $(XDIFF_DIR)/xdiff.mk
	$(OMCID_GLUE_CHK)
	$(CC) $(STATICFL) $(OMCID_INC) $(OMCID_GLUE_FL) -I$(XDIFF_DIR) $(LDDYN) $(XDIFF_WRAP) -o $@ $(OMCID_MAIN_SRC) \
	    $(OMCID_SYS_SRC) $(OMCID_PURE_SRC) $(OMCID_GLUE_SRC) $(XDIFF_DIR)/omcidev_wrap.c $(BM)/libng.a $(OMCID_GLUE_LIBS)

.PHONY: omcid-xdiff-bin
omcid-xdiff-bin: $(BM)/omcid_xdiff

# phase 3: the recording -> frame ENCODER's proof (host only, no qemu): selftest, the synthetic round trip through the real
# decoder (trace_bytes.c = rp_parse + trc_text), its mutation controls, and every tester recording's round trip.
# rc 0 / 1 / 2 (BROKEN PROBE). Not in TOOL_TESTS (gating it is the orchestrator's call).
XDIFF_CORPUS ?= $(TOP)/port_scoping/tester_logs
.PHONY: test-omcid-xdiff-encode
test-omcid-xdiff-encode:
	python3 $(XDIFF_DIR)/test_omci_encode.py --corpus $(XDIFF_CORPUS)
