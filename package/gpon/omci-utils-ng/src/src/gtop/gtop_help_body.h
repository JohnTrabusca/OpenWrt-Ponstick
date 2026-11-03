/* SPDX-License-Identifier: GPL-2.0-only */
/* gtop_help_body.h - the EXACT bytes of `gtop -b -g Help` after the "Page: Help\n" line (DATA: captured from the
 * shipped uClibc gtop under qemu via tools/vendor_exec_diff, 3772 bytes). The Help group (key '?') emits a FIXED
 * block (the interactive-UI key legend + the 84-group 2-column table); the group table is compile-time constant so
 * this output is constant. Its table_get issues NO fetch ioctl (only the open CAPABILITY_GET + per-group SCE). */
#define GTOP_HELP_BODY \
	" \n" \
	" Up, Ctrl-y      Scroll up                     Pg up, Ctrl-u   Scroll page up\n" \
	" Down, Ctrl-e    Scroll down                   Pg down, Ctrl-d Scroll page down\n" \
	" Home            Jump to first line            End             Jump to last line\n" \
	" /               Define filter                 Enter           Drop group key\n" \
	" \n" \
	" Ctrl-w          Write selected (current page) counters to file /tmp/<Date>_<Time>_<Group>.txt\n" \
	" Ctrl-a          Dump all pages to file /tmp/<Date>_<Time>.txt\n" \
	"\n" \
	" Ctrl-x, Ctrl-c  Exit program\n" \
	"\n" \
	" ?               Help                          1               OCTRLG dump\n" \
	" 2               LAN port out                  3               ICTRLG dump\n" \
	" 4               LAN port in                   5               FSQM dump\n" \
	" 6               IQM dump                      7               EIM dump\n" \
	" 8               GTC dump                      9               SSB dump\n" \
	" 0               GPE arbiter dump              a               Status\n" \
	" b               Configuration                 d               GPE info\n" \
	" e               GEM port                      f               Alloc ID\n" \
	" g               TMU dump                      h               TMU EQT dump\n" \
	" i               TMU EPT dump                  j               TMU SBIT dump\n" \
	" k               TMU SBOT dump                 m               TMU TBST dump\n" \
	" o               MERGE dump                    s               Bridge port counter\n" \
	" u               Upstream flow                 v               Version\n" \
	" w               GPE capability                x               FW perfmeter\n" \
	" c-a             GPE status                    c-b             GPE exception\n" \
	" c-d             GPE ipv6 Reduction hash       c-e             GPE ipv6 Reduction\n" \
	" c-1             GPE ACL LANE0                 c-2             GPE ACL LANE1\n" \
	" c-3             GPE ACL LANE2                 c-4             GPE ACL LANE3\n" \
	" c-5             GPE VLAN Start ID             c-g             GPE DS GEM port\n" \
	" c-h             GPE US GEM port               c-i             GPE DS MC IPV4\n" \
	" c-j             GPE DS MC IPV6                c-k             GPE tagging filter\n" \
	" c-n             GPE FID assignment            c-o             GPE FID hash\n" \
	" c-l             GPE L4 filter                 c-p             GPE learning limitation\n" \
	" c-q             GPE short forward hash        c-r             GPE short forward ipv4\n" \
	" c-s             GPE short forward ipv4 mc     c-t             GPE short forward MAC\n" \
	" c-u             GPE short forward MAC mc      c-v             GPE VLAN\n" \
	" c-w             GPE extended VLAN             c-x             GPE VLAN rule\n" \
	" c-y             GPE VLAN treatment            c-z             GPE cop dump\n" \
	" l-1             GPE LAN port General          l-2             GPE LAN port VLAN\n" \
	" l-3             GPE LAN port Access Ctrl      l-4             GPE LAN port Traffic Mgmt\n" \
	" l-5             GPE LAN port OAM              p-a             GPE constants\n" \
	" p-b             GPE bridge port               p-c             GPE PMapper\n" \
	" p-d             GPE LAN port                  p-e             GPE policer\n" \
	" p-f             GPE PCP decoding              p-g             GPE DSCP decoding\n" \
	" p-h             GPE PCP encoding              p-i             GPE DSCP encoding\n" \
	" p-j             GPE redirection               p-k             GPE activity\n" \
	" p-m             GPE bridge                    p-o             GPE MAC filter\n" \
	" p-p             GPE Counter                   p-q             GPE ethertype exception\n" \
	" t-1             OCTRLG table dump             t-3             ICTRLG table dump\n" \
	" t-a             GTC alarms                    t-b             BWM trace\n" \
	" t-c             GTC counters                  t-d             FW detailed status\n" \
	" t-e             Meter                         t-s             FW status\n"
