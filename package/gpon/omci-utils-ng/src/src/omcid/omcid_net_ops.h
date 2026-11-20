/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_net_ops.h — the shape of ONE runtime interface request to netifd, shared by the PURE UNI group (omcid_me_uni.c builds
 * it from ME 134 / 347) and the daemon's libubus glue (sysglue/ubus_glue.c sends it). Plain C (stdint only): the glue is a libc
 * translation unit and never includes lib/ headers.
 *
 * TASKS #675 (W1019, port_scoping/a4_specs/W1019_iphost_netifd.md): the OLT's IP-host addressing reaches netifd as a DYNAMIC
 * interface — `ubus call network add_dynamic {"name": <name>, <option>: <value> | [<value>, …], …}` — and leaves it with
 * `ubus call network.interface.<name> remove`. Nothing is written to the UCI store. (Until #675 stock2's shape: a libuci write
 * of network.host / host6 saved as an uncommitted /tmp/.uci delta, which netifd loads, plus `ifup`.) */
#ifndef OMCID_NET_OPS_H
#define OMCID_NET_OPS_H
#include <stdint.h>

#define OMCID_NET_STR  0u     /* "name": "value" */
#define OMCID_NET_LIST 1u     /* "name": [ v[0], …, v[n-1] ] */

struct omcid_net_opt {
	const char *name;
	uint8_t kind;              /* OMCID_NET_STR / OMCID_NET_LIST */
	uint8_t n;                 /* values used: 1 for STR, 1..2 for LIST */
	const char *v[2];
};

/* the dynamic interfaces (each riding interface `host`'s device, as host6 and mgmt do: device "@host") */
#define OMCID_NET_IPHOST   "omci_host"       /* ME 134 instance 0, IPv4 */
#define OMCID_NET_IPHOST6  "omci_host6"      /* ME 347, IPv6 */
#define OMCID_NET_DEVICE   "@host"

#endif
