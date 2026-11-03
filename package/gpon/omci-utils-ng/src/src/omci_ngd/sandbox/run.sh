#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# run.sh — omci_ngd qemu sandbox: a fresh tree under <work>/sbx, then integ.py's scenarios against the NGD_SANDBOX build.
#
#   run.sh <work-dir (absolute)> <omci_ngd.sbx (absolute)> <src/omci_ngd (absolute)> <scenarios: all | a,b,c> [keep-status dir]
#
# ⛔ The ONLY delete here is `rm -rf "$R"`, where R = <work>/sbx and <work> must be an absolute path of >= 3
#    components; every variable is guarded with ${VAR:?}. integ.py deletes only regular files/sockets that resolve
#    under R (it refuses anything else).
set -euo pipefail
W="${1:?work dir}"
BIN="${2:?sandbox binary}"
SRC="${3:?source dir}"
SCEN="${4:-all}"
KEEP="${5:-}"                  # optional: --keep-status <dir> (ngd.json + canaries for test-status-json)
case "$W" in /*/*/*) ;; *) echo "run.sh: work dir must be absolute with >= 3 components: $W" >&2; exit 2 ;; esac
case "$W" in *..*) echo "run.sh: work dir must not contain ..: $W" >&2; exit 2 ;; esac
[ -x "$BIN" ] || { echo "run.sh: BROKEN PROBE: $BIN is not executable" >&2; exit 2; }
R="${W:?}/sbx"
: "${R:?}"
rm -rf -- "${R:?}"
mkdir -p -- "$R"
exec python3 "${SRC:?}/sandbox/integ.py" --root "$R" --bin "$BIN" --scen "$SCEN" ${KEEP:+--keep-status "$KEEP"}
