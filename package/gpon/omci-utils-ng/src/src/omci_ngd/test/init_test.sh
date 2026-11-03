#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# init_test.sh — omci_ngd.init against stubbed procd helpers (host sh; no procd, nothing installed).
#   init_test.sh <work dir (absolute)> <omci_ngd.init> [--stop-before <init>]... <omcid.sh>[=<init START on that image>]...
#                rc 0 pass, 1 fail, 2 broken probe
# Asserts: `sh -n` clean; START < every given omcid.sh START; start_service runs `--prepare` BEFORE the procd instance
# is opened and returns only after it; the instance command is the daemon with respawn; reload sends HUP; the
# reload trigger is "gpon" (TASKS #464; "omci_rules" went with the rules language, TASKS #672); W933 (TASKS #657 C6): an sfp_eeprom commit runs
# `/etc/init.d/omci_ngd sfp_reload`, and sfp_reload / sfp_debug / sfp_peek call the daemon's ubus methods of those names (the
# EEPROM monitor's old SIGHUP / SIGUSR1 / SIGUSR2). (W908, W911 item 5: the init's `[ -x $PROG ]` presence guard went —
# the daemon ships in the same package as its init script, D1 — and with it the missing-binary case.)
# W1038 (R4 #1): THE STOP IS SYNCHRONOUS — STOP set (a K link) and lower than every --stop-before init's STOP (K15config_onu:
# its `config_onu init` must come after the EEPROM monitor's flush), a term_timeout on the instance, and service_stopped
# returns only once the daemon's lock is free: run against a REAL flock holder (a held lock: it waits for the release; a lock
# held past STOP_WAIT_S: it gives up, rc 1, logged; no lock file: at once).
W="${1:?work dir}"; INIT="${2:?init script}"; shift 2
case "$W" in /*/*/*) ;; *) echo "init_test: BROKEN: work dir must be absolute with >= 3 components"; exit 2 ;; esac
STUB_DIR="${W:?}/init_test"
rm -rf -- "${STUB_DIR:?}"
mkdir -p -- "$STUB_DIR" || exit 2
[ -f "$INIT" ] || { echo "init_test: BROKEN PROBE: $INIT missing"; exit 2; }
fail=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1${2:+ -- $2}"; fail=1; }

sh -n "$INIT" && ok "init.syntax" || bad "init.syntax"
src_start=$(sed -n 's/^START=//p' "$INIT")
src_stop=$(sed -n 's/^STOP=//p' "$INIT")
case "$src_stop" in ''|*[!0-9]*) bad "init.stop_link" "no numeric STOP= (no K link: the shutdown never runs its stop)" ;;
	*) ok "init.stop_link (STOP=$src_stop)" ;; esac
while [ "${1:-}" = --stop-before ]; do
	o=${2:?--stop-before needs an init script}; shift 2
	theirs=$(sed -n 's/^STOP=//p' "$o")
	case "$theirs" in ''|*[!0-9]*) echo "init_test: BROKEN PROBE: no STOP in $o"; exit 2 ;; esac
	case "$src_stop" in ''|*[!0-9]*) ;; *)
		[ "$src_stop" -lt "$theirs" ] && ok "init.stop_before ($src_stop < $theirs, $o)" || bad "init.stop_before" "$src_stop vs $theirs ($o)" ;;
	esac
done
[ $# -ge 1 ] || { echo "init_test: BROKEN PROBE: no omcid.sh given"; exit 2; }
# each argument is <omcid.sh> or <omcid.sh>=<START this init gets on THAT image> (the source value unless a package rewrites it)
for arg in "$@"; do
	o=${arg%%=*}; mine=$src_start
	[ "$o" != "$arg" ] && mine=${arg#*=}
	theirs=$(sed -n 's/^START=//p' "$o")
	case "$mine" in ''|*[!0-9]*) echo "init_test: BROKEN PROBE: no START for $INIT on $o ('$mine')"; exit 2 ;; esac
	[ -n "$theirs" ] || { echo "init_test: BROKEN PROBE: no START in $o"; exit 2; }
	[ "$mine" -lt "$theirs" ] && ok "init.start_before_omcid ($mine < $theirs, $o)" || bad "init.start_before_omcid" "$mine vs $theirs"
done

out=$(
	LOG=""
	rec() { LOG="$LOG|$*"; echo "$*" >> "$STUB_DIR/calls"; }
	procd_open_instance() { rec open; }
	procd_set_param() { rec "param $*"; }
	procd_close_instance() { rec close; }
	procd_send_signal() { rec "signal $*"; }
	procd_add_reload_trigger() { rec "trigger $*"; }
	procd_add_config_trigger() { rec "ctrigger $*"; }
	ubus() { rec "ubus $*"; }
	. "$INIT"
	printf '#!/bin/sh\necho "prepare:$*" >> %s/calls\n' "$STUB_DIR" > "$STUB_DIR/omci_ngd"
	chmod 755 "$STUB_DIR/omci_ngd"
	PROG="$STUB_DIR/omci_ngd"
	start_service
	echo "start_rc=$? log=$LOG calls=$(tr '\n' ';' < "$STUB_DIR/calls")"
	LOG=""; reload_service; echo "reload log=$LOG"
	LOG=""; service_triggers; echo "triggers log=$LOG"
	LOG=""; sfp_reload; sfp_debug; sfp_peek; echo "sfp log=$LOG"
	echo "extra=$EXTRA_COMMANDS"
)
echo "$out" | grep -q "^start_rc=0 log=|open|param command .*/omci_ngd|param respawn|param term_timeout [0-9]*|param stdout 1|param stderr 1|close calls=prepare:--prepare;open;param command [^;]*;param respawn;param term_timeout [0-9]*;param stdout 1;param stderr 1;close;$" \
	&& ok "init.prepare_then_instance" || bad "init.prepare_then_instance" "$out"
echo "$out" | grep -q "^reload log=|signal omci_ngd \* HUP$" && ok "init.reload_hup" || bad "init.reload_hup" "$out"
echo "$out" | grep -q "^triggers log=|trigger gpon|ctrigger config.change sfp_eeprom /etc/init.d/omci_ngd sfp_reload$" \
	&& ok "init.trigger_gpon_sfp_eeprom" || bad "init.trigger_gpon_sfp_eeprom" "$out"
echo "$out" | grep -q "^sfp log=|ubus call omci_ngd sfp_reload|ubus call omci_ngd sfp_debug|ubus call omci_ngd sfp_peek$" \
	&& ok "init.sfp_methods" || bad "init.sfp_methods" "$out"
echo "$out" | grep -q "^extra=sfp_reload sfp_debug sfp_peek$" && ok "init.sfp_extra_commands" || bad "init.sfp_extra_commands" "$out"

# W1038: service_stopped against a real flock holder on a lock in the work dir (the host's flock / timeout: the same calls as
# busybox's applets). The bounds are the script's own: term_timeout must be below STOP_WAIT_S (procd SIGKILLs the daemon before
# the wait gives up) and STOP_WAIT_S below procd's 15-s run_timeout of a K script (procd rcS.c).
tt=$(sed -n 's/.*procd_set_param term_timeout \([0-9]*\).*/\1/p' "$INIT")
sw=$(sed -n 's/^STOP_WAIT_S=\([0-9]*\).*/\1/p' "$INIT")
if [ -n "$tt" ] && [ -n "$sw" ] && [ "$tt" -lt "$sw" ] && [ "$sw" -lt 15 ]; then ok "init.stop_bounds (term_timeout $tt < wait $sw < 15)"
else bad "init.stop_bounds" "term_timeout '$tt', STOP_WAIT_S '$sw'"; fi
command -v flock >/dev/null && command -v timeout >/dev/null || { echo "init_test: BROKEN PROBE: host lacks flock/timeout"; exit 2; }
L="$STUB_DIR/omci_ngd.lock"
st=$(
	logger() { echo "logger $*" >> "$STUB_DIR/logger"; }
	. "$INIT"
	LOCK="$L"; STOP_WAIT_S=3
	t0=$(date +%s%N); service_stopped; r0=$?; t1=$(date +%s%N)                       # no lock file: no daemon
	: > "$L"; service_stopped; r1=$?; t2=$(date +%s%N)                              # a lock nobody holds
	flock "$L" sleep 1 & h=$!; sleep 0.3
	service_stopped; r2=$?; t3=$(date +%s%N); wait $h                                # held 1 s: waits for the release
	flock "$L" sleep 6 & h=$!; sleep 0.3
	service_stopped; r3=$?; t4=$(date +%s%N); kill $h 2>/dev/null; wait $h 2>/dev/null   # held past the bound
	echo "r=$r0,$r1,$r2,$r3 ms=$(( (t1-t0)/1000000 )),$(( (t2-t1)/1000000 )),$(( (t3-t2)/1000000 )),$(( (t4-t3)/1000000 ))"
)
case "$st" in r=*) ;; *) bad "init.stop_waits" "no result ($st)" ;; esac
set -- $(echo "$st" | sed 's/r=\([^ ]*\) ms=\(.*\)/\1 \2/; s/,/ /g')
[ "$1" = 0 ] && [ "$5" -lt 500 ] && ok "init.stop_no_lock (rc 0, $5 ms)" || bad "init.stop_no_lock" "$st"
[ "$2" = 0 ] && [ "$6" -lt 500 ] && ok "init.stop_lock_free (rc 0, $6 ms)" || bad "init.stop_lock_free" "$st"
[ "$3" = 0 ] && [ "$7" -ge 400 ] && [ "$7" -lt 2500 ] && ok "init.stop_waits_for_exit (rc 0 after $7 ms)" || bad "init.stop_waits_for_exit" "$st"
[ "$4" != 0 ] && [ "$8" -ge 2500 ] && [ "$8" -lt 5000 ] && grep -q "did not exit within 3 s" "$STUB_DIR/logger" 2>/dev/null \
	&& ok "init.stop_bounded (rc $4 after $8 ms, logged)" || bad "init.stop_bounded" "$st"
exit $fail
