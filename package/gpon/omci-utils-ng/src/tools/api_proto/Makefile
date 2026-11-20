# SPDX-License-Identifier: GPL-2.0-only
# tools/api_proto — D32 §3b: the SAME tiny API (me.get / me.set / event.emit) in three transports, built to be MEASURED
# (port_scoping/omcid_build/API_TRANSPORT_MEASUREMENT.md). Standalone: not part of `make test`, never shipped.
#
#   make TOP=<repo with openwrt-build/>     build everything into ../../build/api_proto/
#   python3 measure.py --top <repo>         the measurements (size, instructions per call, syscalls, robustness)
#
#   option 1  p1_server / p1_client         libubus + libubox, DYNAMIC (the image's own .so); p1s_server = the same linked
#                                           STATIC against libubox.a + libubus compiled here from build_dir's source
#                                           (staging_dir has no libubus.a)
#   option 2  p2_server / p2_client         the ubus WIRE PROTOCOL spoken natively on lib/ (static musl, no libubus/libubox)
#   option 3  p3_server / p3_cli            our own unix-socket line-JSON protocol on lib/ (static musl)
#   (size     the omcid_base / omcid_p{1d,1s,2,3}[_cl] variants — a hand copy of our omcid's link line + each option's half —
#             are RETIRED, W836 2026-10-21: their subject is gone. They priced adding a transport to an omcid that had none;
#             the user chose option 1 on 2026-10-14 (API_TRANSPORT_MEASUREMENT.md) and omcid IS that option now — a dynamic
#             musl program on the image's libubus (src/omcid/tool.mk, TASKS #632 N1), so "omcid without an API" no longer
#             exists to be the baseline. The copy had rotted with the tree (src/common, src/rules, src/omci_ngd include dirs,
#             lib/: the size targets did not compile on master d1400d6b, measured). The size of the REAL omcid is
#             flash_headroom.py's / image_diff.py's question; measure.py's size part keeps the standalone transports.)
TOP       ?= $(abspath ../../..)
OWRT      := $(TOP)/openwrt-build/openwrt
TOOLCHAIN ?= $(OWRT)/staging_dir/toolchain-mips_24kc_gcc-15.3.0_musl
CROSS     ?= $(TOOLCHAIN)/bin/mips-openwrt-linux-
CC        := $(CROSS)gcc
STRIP     := $(CROSS)strip
STAGE     := $(OWRT)/staging_dir/target-mips_24kc_musl
UBUS_SRC  ?= $(firstword $(wildcard $(OWRT)/build_dir/target-mips_24kc_musl/ubus-2026.09.25*))
export STAGING_DIR := $(OWRT)/staging_dir

NG        := ../..
B         := $(NG)/build/api_proto
RTLIB     := $(NG)/build/mips/libng.a
# the image's userland flags (omci-utils-ng/Makefile STATICFL / LDSTATIC, D23)
ARCH      := -mips32r2 -mtune=34kc -mno-branch-likely -mno-mips16 -msoft-float -mdsp -EB -mabi=32
WARN      := -Wall -Wextra -Wshadow -Wstrict-prototypes -Wmissing-prototypes -Wno-unused-parameter -Wno-format-truncation -Werror
CFL       := -std=gnu11 -Os -fno-caller-saves -fno-plt -fno-common -fvisibility=hidden -fno-asynchronous-unwind-tables \
             -fno-unwind-tables -ffunction-sections -fdata-sections $(ARCH) -I$(NG)/lib -I.
LDSTATIC  := -static -static-libgcc -Wl,--gc-sections -Wl,-z,noexecstack -Wl,--build-id=none
# option 1 (dynamic): what an OpenWrt package build passes (no -static; the .so from staging_dir; libubox's headers are not
# -Wshadow/-Wstrict-prototypes clean, so option 1's two files get the plain warning set)
CFL1      := $(CFL) -Wall -Wextra -Wno-unused-parameter -I$(STAGE)/usr/include
LD1       := -Wl,--gc-sections -Wl,-z,noexecstack -Wl,--build-id=none -L$(STAGE)/usr/lib -lubus -lubox

P2_LIB    := p2_blob.c p2_ubus.c
P3_LIB    := p3_json.c p3_jsock.c
LIBUBUS_C := $(addprefix $(UBUS_SRC)/,libubus.c libubus-io.c libubus-obj.c libubus-sub.c libubus-req.c libubus-acl.c)

BINS := $(B)/p1_server $(B)/p1_client $(B)/p1s_server $(B)/p2_server $(B)/p2_client $(B)/p3_server $(B)/p3_cli
all: $(BINS)
$(B):
	mkdir -p $@
$(RTLIB):
	$(MAKE) -C $(NG) TOP=$(TOP) build/mips/libng.a

# ---- option 1: libubus (dynamic), and the same statically (libubus compiled from build_dir's source, libubox.a) ----
$(B)/p1_server: p1_server.c api_model.c api_model.h p1_api.h | $(B)
	$(CC) $(CFL1) -o $@ p1_server.c api_model.c $(LD1)
$(B)/p1_client: p1_client.c | $(B)
	$(CC) $(CFL1) -o $@ p1_client.c $(LD1)
$(B)/libubus_static.a: $(LIBUBUS_C) | $(B)
	rm -rf $(B)/libubus_o && mkdir -p $(B)/libubus_o
	cd $(B)/libubus_o && for f in $(abspath $(LIBUBUS_C)); do \
	  $(CC) -std=gnu99 -Os -fno-caller-saves -fno-plt -ffunction-sections -fdata-sections $(ARCH) -I$(UBUS_SRC) \
	    -I$(STAGE)/usr/include -DUBUS_MAX_MSGLEN=1048576 -DUBUS_UNIX_SOCKET=\"/var/run/ubus/ubus.sock\" -c $$f || exit 1; done
	$(CROSS)ar rcs $@ $(B)/libubus_o/*.o
$(B)/p1s_server: p1_server.c api_model.c $(B)/libubus_static.a | $(B)
	$(CC) $(CFL1) -static -static-libgcc -Wl,--gc-sections -o $@ p1_server.c api_model.c $(B)/libubus_static.a \
	  $(STAGE)/usr/lib/libubox.a

# ---- option 2: the ubus wire protocol on lib/ (static) ----
$(B)/p2_server: p2_server.c $(P2_LIB) api_model.c *.h $(RTLIB) | $(B)
	$(CC) $(CFL) $(WARN) $(LDSTATIC) -o $@ p2_server.c $(P2_LIB) api_model.c $(RTLIB)
$(B)/p2_client: p2_client.c $(P2_LIB) *.h $(RTLIB) | $(B)
	$(CC) $(CFL) $(WARN) $(LDSTATIC) -o $@ p2_client.c $(P2_LIB) $(RTLIB)

# ---- option 3: own unix-socket line-JSON protocol on lib/ (static) ----
$(B)/p3_server: p3_server.c $(P3_LIB) api_model.c *.h $(RTLIB) | $(B)
	$(CC) $(CFL) $(WARN) $(LDSTATIC) -o $@ p3_server.c $(P3_LIB) api_model.c $(RTLIB)
$(B)/p3_cli: p3_cli.c $(P3_LIB) *.h $(RTLIB) | $(B)
	$(CC) $(CFL) $(WARN) $(LDSTATIC) -o $@ p3_cli.c $(P3_LIB) $(RTLIB)

clean:
	rm -rf $(B)
.PHONY: all clean
