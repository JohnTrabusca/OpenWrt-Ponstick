#!/bin/sh

CONFIG_FILE='/etc/goiupgrade.conf'
ENV_VARIABLE='goi_config'
FILE_LIST=""

if [ -f ${CONFIG_FILE} ]
then
	for i in `cat ${CONFIG_FILE}`; do
		if [ -f /$i ]
		then
			FILE_LIST="$FILE_LIST $i"
		fi
	done
fi

# #CLONE-DELTA(goi_store: never a default, W1036): a calibration that is not this unit's is never stored (stock2_payload.py).
# A refusal: its reason in syslog and, LAST, on stderr (rpcd luci.gpon goi_store hands that line to the page), exit 1
refuse() {
	logger -t "[goi_store_uboot]" "$1"
	echo "$1" >&2
	exit 1
}
case " $FILE_LIST " in
	*" etc/config/goi_config "*) ;;
	*) refuse "Not stored: there is no /etc/config/goi_config to store." ;;
esac
if [ -f /rom/etc/config/goi_config ]; then
	if cmp -s /rom/etc/config/goi_config /etc/config/goi_config; then
		refuse "Not stored: /etc/config/goi_config is the firmware's default, not this module's calibration."
	fi
elif [ ! -e /etc/optic/.goi_recovered ]; then
	refuse "Not stored: /etc/config/goi_config was never recovered from this module's U-Boot environment, so it may be the firmware's default."
fi

if [ -f /etc/fw_env.config ]
then
	fw_setenv ${ENV_VARIABLE} `tar cz -C / ${FILE_LIST} | uuencode -m ${ENV_VARIABLE} | tr '\n' '@'`
fi

logger -t "[goi_store_uboot]" "Files packed into uboot variables: $FILE_LIST."
