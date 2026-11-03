# tests/Makefile — read ONLY by the inner make (the top Makefile's `-include tests/Makefile`). #499, 2026-09-30.
# bless.sh's clean+compile of its package list as TWO outer goals instead of 26: every outer goal pays include/toplevel.mk's `%::`
# prelude (prereq scan, defconfig check, a fresh inner make — ~5 s, measured on r596), and .NOTPARALLEL there serialises the goals.
#   make bless-clean bless-compile BLESS_PKGS="base-files boot/uboot-tools …"   (the list lives in bless.sh, nowhere else)
# The outer .NOTPARALLEL still finishes bless-clean before bless-compile starts, so no clean can race a compile; inside each goal the
# packages run in parallel under -j, ordered by OpenWrt's own package dependencies.
ifneq ($(strip $(BLESS_PKGS)),)
bless-clean: $(foreach p,$(BLESS_PKGS),package/$(p)/clean)
bless-compile: $(foreach p,$(BLESS_PKGS),package/$(p)/compile)
else
bless-clean bless-compile:
	@echo "tests/Makefile: BLESS_PKGS is empty — refusing (bless.sh passes the package list)" >&2; false
endif
.PHONY: bless-clean bless-compile
