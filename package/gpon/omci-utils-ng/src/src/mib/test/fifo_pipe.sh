#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# fifo_pipe.sh — TEST ONLY (model_test.py, mib_test.py; W914): ONE request on fake_mib.py's FIFOs /tmp/pipe/omci_0_{cmd,ack}
# (lib_cli's protocol, SPEC_PIPES §1.2: the request to cmd's end, the reply to ack's end), printed as `omci_pipe <request>`
# printed it until W914. The boxes install it at /usr/sbin/omci_pipe: the tests' text oracle (pipe_oracle.uc) reads
# fake_mib.py's text through it, and a program of the box that asked omcid's text pipe would leave its request in fake_mib.py's
# log. (The shipped omci_pipe is the front end of omcid's ubus method `cli`: omcid has no FIFO since W914.)
[ "$1" = 0 ] && shift
printf '%s\n' "$*" > /tmp/pipe/omci_0_cmd || exit 1
exec cat /tmp/pipe/omci_0_ack
