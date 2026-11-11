#!/bin/sh /etc/rc.common
# Copyright (C) 2007 OpenWrt.org
# Copyright (C) 2011 lantiq.com
START=34
#
# ocal, the optical CALIBRATION daemon (OUR code since #589; a module of omci_ngd since TASKS #657 C6 — see below), and stock's
# env arms at START=34 (stock2: 89; ours right after S20network with the rest of the GPON chain, #482). Ported from stock 2026-08-10 (#111 / #182; the record:
# port_scoping/r139_prediction_2026-08-10.txt).
#
# Stock's tail, when `asc0 == 1` and isTod_init is not "true":
#     echo 2  > /sys/class/gpio/export ; echo low > /sys/class/gpio/gpio2/direction
#     echo 32 > /sys/class/gpio/export ; echo low > /sys/class/gpio/gpio32/direction
# is how the stock and 19.07 firmware switch the serial console off while running: U-Boot's asc0 silences U-Boot only, the
# kernel appends console=ttyLTQ0,115200 itself, and the pads stay the UART until they are GPIO outputs driven low. It was
# omitted here from 2026-08-10 (the bench spare's recovery console) and is back since 2026-11-11, with the SoC pins
# translated to this kernel's GPIO numbers (`config_onu boot ocal`, below). Only "1": a Nokia's off is 3, as on 19.07.
#
# The bert / 1PPS / TOD arms (`config_onu boot ocal`, service_started below) are kept faithful. With the env measured above they are all
# inert, but they are cheap and they are what stock does, so a future unit with those variables
# set behaves like stock rather than like a subset of it.
#
# #CLONE-DELTA(the omci_ngd supervisor) (TASKS #657 C6, W933): the SERVER itself runs inside omci_ngd (/etc/init.d/omci_ngd,
# START=21; ocal's pipe server on threads of its own, no restart — as this script's procd instance had none since W534, and
# stock2's `ocal > /dev/console 2> /dev/console &` before it; its console lines go to the system log as "ocal[pid]: …"). What
# stays here is stock's tail: the env arms below, at this script's old place (S34). A procd service still, without an instance,
# so service_started runs after start as it did.
USE_PROCD=1


start_service() {
	:
}

# #CLONE-DELTA(native bring-up) (TASKS #657 step B, W888 §6 item 4 / W889 F-a; DEVIATIONS §G "native bring-up"): stock's
#   env arms (bertEnable=1: sleep 10, `optic bertms 23`, `optic berte`; is1PPS_mode=true: `onu gpetpcs 2 0 0 0 0`;
#   isTod_init=true: `onu gpetpcs 2|0 3 0 0 0`, sleep 2, `onu gpeti 4095 100 1` — each failure echoed as before; the asc0 GPIO arm, see
#   above; stock's stty stays omitted) are step B of `config_onu boot` (omci-utils-ng src/config_onu/boot/cb_steps.c
#   cb_step_ocal_env), run here, where they ran right after procd was handed the instance (until W933). `--at-boot`: the verb refuses a
#   hardware stage without it; `1000>&-`: procd's lock fd is not handed to it (W898 F7).
service_started() {
	config_onu boot ocal --at-boot 1000>&-
}
