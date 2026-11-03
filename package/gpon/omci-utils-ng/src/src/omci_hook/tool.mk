# SPDX-License-Identifier: GPL-2.0-only
# src/omci_hook/tool.mk — the omng applet omci_hook, installed as /usr/libexec/omci-ng/omci_hook: the callback omcid starts as
# stock2's omcid started /opt/lantiq/bin/omci_hook (`<command> <class> <instance>`, one line on stdout, exit 0 — W514:
# byte-identical to Wake's omci_hook.c). Included by the top Makefile; omng links the list (src/omng/tool.mk). Its test is
# src/omng/test/omng_test.py (the applet by its name and as `omng omci_hook …`).
# (TASKS #672, W975: it lived in src/vlan_me/, deleted with the recipe executor; the applet itself is unchanged.)
OMNG_SRC_omci_hook := src/omci_hook/note.c
