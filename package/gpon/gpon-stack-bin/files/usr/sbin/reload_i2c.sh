#!/bin/sh
# #CLONE-DELTA(native bring-up) (TASKS #657 steps B and C6): the EEPROM monitor runs inside omci_ngd (W933), so that service
#   is stopped and started around the reload; its stop returns once omci_ngd has exited (W1038), so the rmmod finds no
#   open EEPROM device; sfp_eeprom.sh's boot one-shots run here as it ran them. Another program with the device open (omcid)
#   is never stopped here: the script refuses, naming it, and every failed step exits 1 (W1038, W1042 F2). Applied by
#   stock2_payload.py.

DEBUG_LEVEL=${1:-"3"}

# every process with an EEPROM device open but omci_ngd (stopped below): "name[pid]" words
holders() {
	local d n out=""
	for d in /proc/[0-9]*; do
		ls -l "$d/fd" 2>/dev/null | grep -q ' -> /dev/sfp_eeprom[0-9]' || continue
		n=$(cat "$d/comm" 2>/dev/null)
		[ "$n" = omci_ngd ] && continue
		out="$out ${n:-?}[${d#/proc/}]"
	done
	echo $out
}

busy=$(holders)
if [ -n "$busy" ]; then
	echo "reload_i2c: the EEPROM device is open in: $busy. Nothing was changed. Stop that program first (omcid:" \
	     "/etc/init.d/omcid.sh stop takes the PON line down until it starts again), then run this again." >&2
	exit 1
fi
if [ -e /etc/init.d/omci_ngd ] && ! /etc/init.d/omci_ngd stop; then
	echo "reload_i2c: omci_ngd did not stop; the EEPROM module was not reloaded" >&2
	exit 1
fi
if ! rmmod mod_sfp_i2c; then
	echo "reload_i2c: the EEPROM module could not be unloaded (still in use); nothing was reloaded" >&2
	[ -e /etc/init.d/omci_ngd ] && /etc/init.d/omci_ngd start
	exit 1
fi
if ! insmod mod_sfp_i2c debug=${DEBUG_LEVEL}; then
	echo "reload_i2c: the EEPROM module did not load again; the router cannot read the module's EEPROM until it" \
	     "loads (insmod mod_sfp_i2c, or reboot the module)" >&2
	exit 1
fi
[ -e /etc/init.d/omci_ngd ] && {
	eeprom=$(uci -q get sfp_eeprom.default.eeprom)
	sfp_i2c -d yes
	sfp_i2c -e ${eeprom:-1}
	sfp_i2c -P enable
	/etc/init.d/omci_ngd start
}
