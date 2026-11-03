/* SPDX-License-Identifier: GPL-2.0-only */
/* uci_glue.c — libuci in-process for OUR omcid (TASKS #375, 2026-10-14; omcid_glue.h). A plain musl translation unit:
 * it includes <uci.h> and never rt.h.
 *
 * READS ONLY (TASKS #675): each call is one fresh context, as stock2's reads (DATA: @0x428a20 uci_alloc_context + uci_load). A
 * fresh context re-reads /etc/config/<pkg> and the saved delta under /tmp/.uci (libuci's default flags carry
 * UCI_FLAG_SAVED_DELTA), so a read sees the `uci` CLI's and LuCI's staged edits. stock2 also WROTE network.host / host6 here
 * (uci_set + uci_save, an uncommitted delta netifd loads on `network reload`) and reverted the package at an ME's shutdown;
 * ours hands the OLT's addressing to netifd as a dynamic interface instead (ubus_glue.c, OMCID-FIX(ip host via netifd)). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <uci.h>
#include "omcid_glue.h"

/* `uci get` output for a found element (the CLI's uci_show_value with quoting off and the option's list joined by " ";
 * a section answers its type) */
static long put(char *out, uint32_t cap, uint32_t at, const char *s)
{
	size_t n = strlen(s);
	if (at >= cap)
		return at;
	if (n > cap - 1u - at)
		n = cap - 1u - at;
	memcpy(out + at, s, n);
	out[at + n] = 0;
	return (long)(at + n);
}

long omcid_glue_uci_get(const char *path, char *out, uint32_t cap)
{
	struct uci_context *c;
	struct uci_ptr p;
	char buf[256];
	long n = -1;
	if (!cap)
		return -1;
	out[0] = 0;
	if (strlen(path) >= sizeof buf)
		return -1;
	strcpy(buf, path);   /* uci_lookup_ptr writes into its string */
	c = uci_alloc_context();
	if (!c)
		return -1;
	if (uci_lookup_ptr(c, &p, buf, true) == UCI_OK && (p.flags & UCI_LOOKUP_COMPLETE)) {
		if (p.o && p.o->type == UCI_TYPE_STRING) {
			n = put(out, cap, 0, p.o->v.string);
		} else if (p.o && p.o->type == UCI_TYPE_LIST) {
			struct uci_element *e;
			uint32_t at = 0;
			n = 0;
			uci_foreach_element(&p.o->v.list, e) {
				if (at)
					at = (uint32_t)put(out, cap, at, " ");
				at = (uint32_t)put(out, cap, at, e->name);
			}
			n = (long)at;
		} else if (!p.option && p.s) {
			n = put(out, cap, 0, p.s->type);
		}
	}
	uci_free_context(c);
	return n;
}

/* TASKS #620: does /etc/config/<pkg> load (parses, readable)? 0 yes, -1 no. A reload resolves only from a readable file: an
 * unreadable one reads as every option absent, which would rebuild the MIB from the defaults (config_onu's #574 rule). */
int omcid_glue_uci_pkg_ok(const char *pkg)
{
	struct uci_context *c = uci_alloc_context();
	struct uci_package *p = NULL;
	int ok;
	if (!c)
		return -1;
	ok = uci_load(c, pkg, &p) == UCI_OK && p;
	uci_free_context(c);
	return ok ? 0 : -1;
}
