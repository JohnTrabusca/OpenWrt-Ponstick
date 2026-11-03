/* SPDX-License-Identifier: GPL-2.0-only */
/* p3_server.c — OPTION 3: the API on our own unix-socket line-JSON protocol (p3_jsock.h), static on rt.
 *   p3_server [SOCKET]      serves me.get, me.set, event.emit (+ the built-ins list, subscribe) until SIGTERM/SIGINT.
 * Standalone prototype for API_TRANSPORT_MEASUREMENT.md — not omcid code. */
#include "p3_jsock.h"
#include "p3_json.h"
#include "api_model.h"
#include "str/str.h"
#include "evloop/evloop.h"
#include <stdio.h>
#include <unistd.h>
#include <signal.h>

static char outbuf[1024 * 1024];        /* the largest reply: ubus' own 1 MiB, so the two options compare like for like */
static struct js_server S;

static u32 arg_n(const char *p, u32 pl, u32 dflt)
{
	const char *v;
	u32 vl, n;
	return jv_member(p, pl, "n", &v, &vl) && jv_u32(v, vl, &n) ? n : dflt;
}

static int me_get(void *ctx, const char *p, u32 pl, strbuf *o)
{
	u32 n = arg_n(p, pl, 16);
	if (n > model_count()) n = model_count();
	sb_puts(o, "{\"mes\":[");
	for (u32 i = 0; i < n; i++) {
		const struct pme *m = model_at(i);
		sb_printf(o, "%s{\"class\":%u,\"instance\":%u,\"name\":", i ? "," : "", m->cls, m->inst);
		js_str(o, pme_name(m));
		sb_puts(o, ",\"attributes\":{");
		for (u32 j = 0; j < PME_NATTR; j++) {
			sb_puts(o, j ? ",\"" : "\"");
			sb_puts(o, pme_attr_name[j]);
			sb_puts(o, "\":");
			sb_putu(o, m->attr[j]);
		}
		sb_puts(o, "}}");
	}
	sb_puts(o, "]}");
	return 0;
}

static int me_set(void *ctx, const char *p, u32 pl, strbuf *o)
{
	const char *v;
	u32 vl, cls, inst, val, old;
	char attr[64];
	if (!jv_member(p, pl, "class", &v, &vl) || !jv_u32(v, vl, &cls) ||
	    !jv_member(p, pl, "instance", &v, &vl) || !jv_u32(v, vl, &inst) ||
	    !jv_member(p, pl, "value", &v, &vl) || !jv_u32(v, vl, &val) ||
	    !jv_member(p, pl, "attribute", &v, &vl) || !jv_string(v, vl, attr, sizeof attr))
		return -32602;
	int r = model_set(cls, inst, attr, val, &old);
	if (r) return r == -1 ? -32004 : -32602;
	sb_printf(o, "{\"class\":%u,\"instance\":%u,\"attribute\":", cls, inst);
	js_str(o, attr);
	sb_printf(o, ",\"old\":%u,\"value\":%u}", old, val);
	return 0;
}

static int ev_emit(void *ctx, const char *p, u32 pl, strbuf *o)
{
	u32 n = arg_n(p, pl, 1), subs = js_subscribers(&S), sent0 = S.ev_sent;
	for (u32 i = 0; i < n; i++) {
		struct pev e;
		char b[256];
		model_next_event(&e);
		if (!subs) continue;
		strbuf d;
		sb_init(&d, b, sizeof b);
		sb_printf(&d, "{\"seq\":%u,\"class\":%u,\"instance\":%u,\"attribute\":\"%s\",\"value\":%u}", e.seq, e.cls,
			     e.inst, pme_attr_name[e.attr], e.value);
		js_event(&S, "mib_change", d.buf, d.len);
	}
	sb_printf(o, "{\"sent\":%u,\"subscribers\":%u,\"dropped\":%u}", S.ev_sent - sent0, subs, S.ev_dropped);
	return 0;
}

static const struct js_method methods[] = {
	{ "me.get", "{\"n\":\"int\"}", me_get },
	{ "me.set", "{\"class\":\"int\",\"instance\":\"int\",\"attribute\":\"string\",\"value\":\"int\"}", me_set },
	{ "event.emit", "{\"n\":\"int\"}", ev_emit },
};

/* the size probe links THIS (not main) into a copy of omcid: everything option 3 adds to a daemon */
int p3_api_start(struct evloop *l, const char *sock);
int p3_api_start(struct evloop *l, const char *sock)
{
	S.path = sock;
	S.m = methods;
	S.nm = ARRAY_LEN(methods);
	S.out = outbuf;
	S.outcap = sizeof outbuf;
	return js_server_start(&S, l);
}

#ifndef P3_NO_MAIN
static void on_sig(void *ctx, int sig) { evloop_stop(ctx); }
int main(int argc, char **argv)
{
	static struct evloop L;
	static const int sigs[] = { SIGTERM, SIGINT };
	signal(SIGPIPE, SIG_IGN);
	model_init();
	evloop_init(&L);
	selfpipe_install(sigs, 2);
	evloop_on_signal(&L, on_sig, &L);
	int r = p3_api_start(&L, argc > 1 ? argv[1] : NULL);
	if (r) { dprintf(2, "p3_server: listen: %d\n", r); return 1; }
	evloop_run(&L);
	unlink(S.path);
	return 0;
}
#endif
