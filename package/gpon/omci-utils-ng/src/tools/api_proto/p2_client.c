/* SPDX-License-Identifier: GPL-2.0-only */
/* p2_client.c — a STATIC ubus consumer on rt (what omci_ngd / monitor / an omng applet would carry under option 2):
 *   p2_client SOCK get CALLS N | set CALLS | emit N | sub EVENTS [IDLE_MS]   (same operations and output as p1_client)
 *   p2_client SOCK getwalk CALLS N       get + visit every member of the reply (the parse a consumer pays; cf. p3_cli get)
 * rc 0 ok, 1 a call failed, 2 usage. */
#include "p2_ubus.h"
#include "str/str.h"
#include "parse/parse.h"
#include "mono/mono.h"
#include <stdio.h>
#include <signal.h>

static u8 rxbuf[P2_MSG_MAX + 64], txbuf[16 * 1024];
static u32 last_len;

static bool walk_mode;
static u32 leaves;
/* what a consumer does to USE the reply: visit every blobmsg member (names checked), nested tables/arrays included */
static bool walk(const u8 *d, u32 n, u32 depth)
{
	struct ba a;
	const char *name;
	const u8 *v;
	u32 off = 0, vl;
	if (depth > 16) return false;
	while (ba_next(d, n, &off, &a)) {
		if (!bm_parse(&a, &name, &v, &vl)) return false;
		if (a.id == BM_TABLE || a.id == BM_ARRAY) { if (!walk(v, vl, depth + 1)) return false; }
		else leaves++;
	}
	return true;
}
static void on_data(void *ctx, const u8 *d, u32 n)
{
	last_len = n + 4;                     /* + the DATA attribute's header, as p1_client */
	if (walk_mode) walk(d, n, 0);
}
static void args_n(struct bw *w, void *ctx) { bm_u32(w, "n", *(u32 *)ctx); }
static void args_set(struct bw *w, void *ctx)
{
	bm_u32(w, "class", 171);
	bm_u32(w, "instance", 0x100);
	bm_str(w, "attribute", "output_tpid");
	bm_u32(w, "value", 0x8100 + (*(u32 *)ctx & 1));
}

/* one call, the form a consumer uses it (kept by the size probe with -u) */
int p2_client_entry(const char *sock, const char *method, u32 n);
int p2_client_entry(const char *sock, const char *method, u32 n)
{
	static struct p2_conn c;
	u32 id;
	c.rx = rxbuf; c.rxcap = sizeof rxbuf; c.tx = txbuf; c.txcap = sizeof txbuf;
	int r = p2_connect(&c, sock, 2000);
	if (!r) r = p2_lookup(&c, "omcid", &id, 2000);
	if (!r) r = p2_invoke(&c, id, method, args_n, &n, on_data, 10000);
	p2_close(&c);
	return r;
}

#ifndef P2_NO_MAIN
int main(int argc, char **argv)
{
	static struct p2_conn c;
	u32 id, calls, n = 16;
	if (argc < 4 || parse_u32_full(argv[3], 10, &calls)) return 2;
	if (argc > 4 && parse_u32_full(argv[4], 10, &n)) return 2;
	const char *op = argv[2];
	signal(SIGPIPE, SIG_IGN);
	c.rx = rxbuf; c.rxcap = sizeof rxbuf; c.tx = txbuf; c.txcap = sizeof txbuf;
	int r = p2_connect(&c, argv[1], 2000);
	if (r) { dprintf(2, "connect %d\n", r); return 1; }
	for (int t = 0; (r = p2_lookup(&c, "omcid", &id, 2000)) != 0; t++) {
		if (t > 200) { dprintf(2, "no omcid object (%d)\n", r); return 1; }
		mono_sleep_ms(20);
	}
	if (str_eq(op, "sub")) {
		u32 me, got = 0, idle = argc > 4 ? n : 0;          /* argv[4] = IDLE_MS here */
		if (p2_subscribe(&c, id, &me, 2000)) return 1;
		dprintf(1, "ready\n");
		u64 dl = idle ? mono_ms() + 4ull * idle : ~(u64)0 >> 2;
		while (got < calls) {
			struct p2_msg m;
			if (p2_recv(&c, &m, dl)) break;
			if (idle) dl = mono_ms() + idle;
			if (m.type != UM_INVOKE || !m.a[UA_OBJID].p || p2_u32(&m.a[UA_OBJID]) != me) continue;
			got++;
			if (!m.a[UA_NO_REPLY].p) {           /* a notify that wants an answer gets STATUS 0 */
				struct bw *w = p2_begin(&c);
				bw_u32(w, UA_STATUS, 0);
				bw_u32(w, UA_OBJID, me);
				p2_send(&c, UM_STATUS, m.seq, m.peer);
			}
		}
		dprintf(1, "events %u\n", got);
		return got >= calls ? 0 : 1;
	}
	if (str_eq(op, "emit")) { n = calls; calls = 1; }
	if (str_eq(op, "getwalk")) { op = "get"; walk_mode = true; }
	for (u32 i = 0; i < calls; i++) {
		if (str_eq(op, "get")) r = p2_invoke(&c, id, "me.get", args_n, &n, on_data, 10000);
		else if (str_eq(op, "set")) r = p2_invoke(&c, id, "me.set", args_set, &i, on_data, 10000);
		else if (str_eq(op, "emit")) r = p2_invoke(&c, id, "event.emit", args_n, &n, on_data, 10000);
		else return 2;
		if (r) { dprintf(1, "status %d\n", r); return 1; }
	}
	dprintf(1, "reply_bytes %u\n", last_len);
	if (walk_mode) dprintf(1, "leaves %u\n", leaves);
	return 0;
}
#endif
