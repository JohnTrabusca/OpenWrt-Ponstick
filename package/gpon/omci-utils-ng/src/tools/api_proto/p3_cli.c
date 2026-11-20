/* SPDX-License-Identifier: GPL-2.0-only */
/* p3_cli.c — option 3's client: the omng-style applet a tinkerer would use, and the bench client.
 *   p3_cli SOCK call METHOD [PARAMS_JSON]   one request; prints the reply line; rc 0 result, 1 error / failure
 *   p3_cli SOCK list                        the methods and their params (introspection)
 *   p3_cli SOCK listen [COUNT]              subscribe and print every event line (COUNT: exit after that many)
 *   p3_cli SOCK get CALLS N | set CALLS | emit N | sub EVENTS [IDLE_MS]   the bench operations (output as p1/p2_client);
 *                                       get validates the whole reply (one JSON scan), getraw only frames it (transport cost)
 * rc 2 usage. */
#include "p3_jsock.h"
#include "p3_json.h"
#include "str/str.h"
#include "parse/parse.h"
#include "io/io.h"
#include "mono/mono.h"
#include <string.h>
#include <stdio.h>
#include <signal.h>

static char buf[1024 * 1024 + 64];

/* one call, the form a consumer uses it (kept by the size probe with -u) */
int p3_client_entry(const char *sock, const char *method, u32 n);
int p3_client_entry(const char *sock, const char *method, u32 n)
{
	static struct js_conn c;
	char p[32];
	const char *rep;
	snprintf(p, sizeof p, "{\"n\":%u}", n);
	int r = js_connect(&c, sock, buf, sizeof buf, 2000);
	if (!r) { long k = js_call(&c, method, p, &rep, 10000); r = k < 0 ? (int)k : 0; }
	js_close(&c);
	return r;
}

#ifndef P3_NO_MAIN
static bool raw_mode;
static bool is_err(const char *line, long n)
{
	const char *v;
	u32 vl;
	if (raw_mode)            /* transport only: the reply line arrived and says "result" (no scan of its value) */
		return n < 12 || !str_startswith(line, "{\"id\":") || !strstr(line, "\"result\":");
	return n < 0 || !jv_member(line, (u32)n, "result", &v, &vl);     /* one validating scan of the reply */
}

int main(int argc, char **argv)
{
	static struct js_conn c;
	const char *rep;
	long n = 0;
	u32 calls = 0, k = 16;
	if (argc < 3) return 2;
	const char *op = argv[2];
	signal(SIGPIPE, SIG_IGN);
	int r;
	for (int t = 0; (r = js_connect(&c, argv[1], buf, sizeof buf, 2000)) != 0; t++) {   /* the server may be starting */
		if (t > 200) { dprintf(2, "p3_cli: connect %s: %d\n", argv[1], r); return 1; }
		mono_sleep_ms(20);
	}
	if (str_eq(op, "call") || str_eq(op, "list")) {
		bool call = str_eq(op, "call");
		if (call && argc < 4) return 2;
		n = js_call(&c, call ? argv[3] : "list", call && argc > 4 ? argv[4] : "{}", &rep, 10000);
		if (n < 0) { dprintf(2, "p3_cli: %ld\n", n); return 1; }
		io_write_all(1, rep, (u32)n);
		io_write_all(1, "\n", 1);
		return is_err(rep, n) ? 1 : 0;
	}
	if (str_eq(op, "listen") || str_eq(op, "sub")) {
		bool bench = str_eq(op, "sub");
		u32 idle = 0;
		if (argc > 3 && parse_u32_full(argv[3], 10, &calls)) return 2;
		if (argc > 4 && parse_u32_full(argv[4], 10, &idle)) return 2;
		n = js_call(&c, "subscribe", "{}", &rep, 10000);
		if (is_err(rep, n)) return 1;
		if (bench) dprintf(1, "ready\n");
		u32 got = 0;
		u64 dl = idle ? mono_ms() + 4ull * idle : ~(u64)0 >> 2;
		while (!calls || got < calls) {
			n = js_readline(&c, &rep, dl);
			if (n < 0) break;
			if (idle) dl = mono_ms() + idle;
			got++;
			if (!bench) { io_write_all(1, rep, (u32)n); io_write_all(1, "\n", 1); }
		}
		if (bench) dprintf(1, "events %u\n", got);
		return calls && got < calls ? 1 : 0;
	}
	if (argc < 4 || parse_u32_full(argv[3], 10, &calls)) return 2;
	if (argc > 4 && parse_u32_full(argv[4], 10, &k)) return 2;
	char p[160];
	if (str_eq(op, "emit")) { k = calls; calls = 1; }
	if (str_eq(op, "getraw")) { op = "get"; raw_mode = true; }
	for (u32 i = 0; i < calls; i++) {
		const char *m = "me.get";
		if (str_eq(op, "set")) {
			m = "me.set";
			snprintf(p, sizeof p, "{\"class\":171,\"instance\":256,\"attribute\":\"output_tpid\",\"value\":%u}", 0x8100 + (i & 1));
		} else if (str_eq(op, "get") || str_eq(op, "emit")) {
			if (str_eq(op, "emit")) m = "event.emit";
			snprintf(p, sizeof p, "{\"n\":%u}", k);
		} else
			return 2;
		n = js_call(&c, m, p, &rep, 10000);
		if (is_err(rep, n)) { dprintf(1, "status %ld %s\n", n, n > 0 ? rep : ""); return 1; }
	}
	dprintf(1, "reply_bytes %ld\n", n + 1);      /* + the newline: the bytes on the wire */
	return 0;
}
#endif
