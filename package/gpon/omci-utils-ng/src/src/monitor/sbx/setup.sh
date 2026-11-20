#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# setup.sh <workdir> — W476 monitor sandbox, built ON TOP of W467's (port_scoping/omci_utils/sandbox_w467/setup.sh):
# a scratch COPY of stock2's rootfs, run as the normal user with `unshare -r -n chroot`, /dev emptied, /dev/mtd1 a
# REGULAR FILE holding W467's SYNTHETIC env (fake values only), stock2's REAL uci + fw_printenv/fw_setenv behind
# logging wrappers, logging stubs for dmesg/omci_pipe/ping/reboot/passwd/debug/gpio_setup.sh, a stub /lib/falcon.sh.
# W476 adds:
#   · the REAL stock2 onu/optic tools (W467 stubs them), each a copy whose NEEDED "libgcc_s.so.1" is renamed to
#     "libw476f.so.1" = sbx/clishim.c (the fake CLI device; see its header) — so the stock monitor sees the tools'
#     real exit codes (`onu` exits 255 unless the reply starts "errorcode=0": W476, measured);
#   · /dev/onu0, /dev/optic0, /dev/kmsg as REGULAR FILES (no device node is ever created);
#   · /cfg/w476/{cli,bin}: the shared reply files and our binaries.
# ⛔ SAFETY (brief, after the 2026-09-25 W467 incident): every path below is anchored under $W and guarded with
#    ${VAR:?}; the rootfs has ABSOLUTE symlinks (var -> /tmp) — nothing here writes through $R/var.
#
# usage: setup.sh <workdir>            build the sandbox (refuses if <workdir>/sbx exists)
#        setup.sh --ensure <workdir>   the callers' form (suite.sh, mutate.py): rc 0 at once if <workdir>/sbx carries the READY
#                                      marker of THESE inputs; else remove <workdir>/sbx and build it again
#        setup.sh --key                print the inputs' digest (the marker's content)
# READY MARKER (W837, 2026-10-21): <workdir>/sbx/.w476_ready, written as the LAST step, holds the digest of the setup inputs
# (this script, clishim.c, W467's sandbox files, the toolchain and stock2 paths). Until W837 a caller took the sandbox for
# complete when <R>/cfg/w476 existed — a directory this script creates BEFORE the cross-compile — so a setup that died at the
# compiler (a git worktree without openwrt-build/: TOP-relative TC) left a sandbox with no libw476f.so.1, unpatched onu/optic and
# no /dev/onu0 that every later run reused: 66 scenarios, 142 failed assertions in every agent worktree (W821, W831, W832),
# 0 in the main checkout. The toolchain and stock2 now come from the checkout that HOLDS openwrt-build/ (BIG, as the Makefile
# finds it), or from MON_SBX_CC / MON_SBX_STOCK2 (tool.mk passes $(CC) / $(STOCK2_ROOT)).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(cd "$HERE/../../../.." && pwd)
if [ -d "$TOP/openwrt-build/openwrt" ]; then BIG=$TOP
else BIG=$(cd "$(git -C "$TOP" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)/.." 2>/dev/null && pwd) || BIG=$TOP; fi
SRC=${MON_SBX_STOCK2:-$BIG/unpacked/stock2/rootfs}
TC=${MON_SBX_CC:-$BIG/openwrt-build/openwrt/staging_dir/toolchain-mips_24kc_gcc-15.3.0_musl/bin/mips-openwrt-linux-gcc}
W467="$TOP/port_scoping/omci_utils/sandbox_w467"
key() {
  { printf '%s\n%s\n' "$TC" "$SRC"; cat "$HERE/setup.sh" "$HERE/clishim.c" "$W467"/*; } | sha256sum | cut -c1-16
}
MODE=build
case "${1:-}" in
  --key) key; exit 0 ;;
  --ensure) MODE=ensure; shift ;;
esac
W=$(realpath -m "${1:?workdir}")
[ -n "$W" ] && [ "$W" != "/" ] || { echo "refusing: bad workdir"; exit 2; }
K=$(key)
if [ "$MODE" = ensure ]; then
  [ "$(cat "$W/sbx/.w476_ready" 2>/dev/null)" = "$K" ] && exit 0
  if [ -e "${W:?}/sbx" ]; then
    echo "setup.sh: $W/sbx is not a complete sandbox of these inputs (no ready marker, or another key) — rebuilding it"
    rm -rf --one-file-system "${W:?}/sbx" "${W:?}/build"
  fi
fi
[ -e "${W:?}/sbx" ] && { echo "refusing: $W/sbx exists"; exit 2; }
# every input checked BEFORE anything is created: a missing toolchain or stock2 tree is BROKEN (rc 3), never half a sandbox
[ -x "$TC" ] || { echo "BROKEN SANDBOX SETUP: no MIPS gcc at $TC (set MON_SBX_CC)"; exit 3; }
[ -d "$SRC/opt/lantiq/bin" ] || { echo "BROKEN SANDBOX SETUP: no stock2 rootfs at $SRC (set MON_SBX_STOCK2)"; exit 3; }
mkdir -p "${W:?}"
W467_STOCK2=$SRC bash "$W467/setup.sh" "$W" >/dev/null
R="${W:?}/sbx/root"
[ -d "$R/cfg" ] && [ -d "$R/realbin" ] && [ -d "$R/tmp" ] && [ ! -L "$R/tmp" ] || { echo "BROKEN SANDBOX: $R"; exit 3; }
mkdir -p "${W:?}/build" "${R:?}/cfg/w476/cli" "${R:?}/cfg/w476/bin"
echo 'int w476_stub;' > "${W:?}/build/stub.c"
STAGING_DIR=/tmp "$TC" -fPIC -shared -nostdlib -Wl,-soname,libgcc_s.so.1 -o "${W:?}/build/libgcc_s.so.1" "$W/build/stub.c"
STAGING_DIR=/tmp "$TC" -O2 -fPIC -shared -nostdlib -fno-stack-protector -ffreestanding -mno-mips16 \
  -Wl,-soname,libw476f.so.1 -o "${R:?}/lib/libw476f.so.1" "$HERE/clishim.c" -Wl,--no-as-needed "$W/build/libgcc_s.so.1"
for t in onu optic; do
  rm -f "${R:?}/opt/lantiq/bin/${t:?}"
  cp "$SRC/opt/lantiq/bin/$t" "${R:?}/opt/lantiq/bin/$t"
  python3 - "${R:?}/opt/lantiq/bin/$t" <<'PY'
import sys
p = sys.argv[1]; d = bytearray(open(p, 'rb').read()); a = b"libgcc_s.so.1\0"; i = d.find(a)
assert i > 0 and d.find(a, i + 1) < 0, "BROKEN: NEEDED string not unique"
d[i:i + len(a)] = b"libw476f.so.1\0"; open(p, 'wb').write(d)
PY
  [ "$(cmp -l "$SRC/opt/lantiq/bin/$t" "${R:?}/opt/lantiq/bin/$t" | wc -l)" -le 13 ] || { echo "BROKEN: $t copy differs beyond NEEDED"; exit 3; }
done
for d in onu0 optic0 kmsg; do : > "${R:?}/dev/${d:?}"; done
[ -s "$R/lib/libw476f.so.1" ] && [ -f "$R/dev/onu0" ] || { echo "BROKEN SANDBOX SETUP: products missing under $R"; exit 3; }
echo "$K" > "${W:?}/sbx/.w476_ready"                # LAST: only a sandbox that got here is ever reused
echo "w476 monitor sandbox ready: $R"
