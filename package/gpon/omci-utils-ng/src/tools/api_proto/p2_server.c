/* SPDX-License-Identifier: GPL-2.0-only */
/* p2_server.c — OPTION 2: the API as a ubus object, the ubus wire protocol spoken natively on rt (static, no libubus).
 *   p2_server [SOCKET]      registers "omcid" (me.get, me.set, event.emit) and serves until SIGTERM/SIGINT;
 *                           re-registers by itself after a ubusd restart (p2_ubus.c, retry every second).
 * Standalone prototype for API_TRANSPORT_MEASUREMENT.md — not omcid code. */
#include "p2_ubus.h"
#include "api_model.h"
#include "evloop/evloop.h"
#include <signal.h>

/* 1 MiB + headroom each: a reply up to ubus' own limit; static (the rt convention: no heap) */
static u8 rxbuf[64 * 1024], txbuf[P2_MSG_MAX + 64];

static const struct p2_arg get_args[] = { { "n", BM_INT32 } };
static const struct p2_arg set_args[] = { { "class", BM_INT32 }, { "instance", BM_INT32 }, { "attribute", BM_STRING },
					  { "value", BM_INT32 } };
static struct p2_server S;

static u32 arg_n(const u8 *a, u32 alen, u32 dflt)
{
	struct ba x;
	const u8 *v;
	u32 vl, n;
	return bm_find(a, alen, "n", &x, &v, &vl) && bm_int(&x, v, vl, &n) ? n : dflt;
}

static int me_get(void *ctx, const u8 *a, u32 alen, struct bw *w)
{
	u32 n = arg_n(a, alen, 16);
	if (n > model_count()) n = model_count();
	bm_array(w, "mes");
	for (u32 i = 0; i < n; i++) {
		const struct pme *m = model_at(i);
		bm_table(w, NULL);
		bm_u32(w, "class", m->cls);
		bm_u32(w, "instance", m->inst);
		bm_str(w, "name", pme_name(m));
		bm_table(w, "attributes");
		for (u32 j = 0; j < PME_NATTR; j++) bm_u32(w, pme_attr_name[j], m->attr[j]);
		bw_end(w);
		bw_end(w);
	}
	bw_end(w);
	return w->over ? US_UNKNOWN_ERROR : US_OK;     /* larger than our buffer (= than ubus allows): an error, not a crash */
}

static int me_set(void *ctx, const u8 *a, u32 alen, struct bw *w)
{
	struct ba x;
	const u8 *v;
	u32 vl, cls, inst, val, old;
	const char *attr;
	if (!bm_find(a, alen, "class", &x, &v, &vl) || !bm_int(&x, v, vl, &cls) ||
	    !bm_find(a, alen, "instance", &x, &v, &vl) || !bm_int(&x, v, vl, &inst) ||
	    !bm_find(a, alen, "value", &x, &v, &vl) || !bm_int(&x, v, vl, &val) ||
	    !bm_find(a, alen, "attribute", &x, &v, &vl) || !bm_string(&x, v, vl, &attr))
		return US_INVALID_ARGUMENT;
	int r = model_set(cls, inst, attr, val, &old);
	if (r) return r == -1 ? US_NOT_FOUND : US_INVALID_ARGUMENT;
	bm_u32(w, "class", cls);
	bm_u32(w, "instance", inst);
	bm_str(w, "attribute", attr);
	bm_u32(w, "old", old);
	bm_u32(w, "value", val);
	return US_OK;
}

static int publish(void)
{
	struct pev e;
	model_next_event(&e);
	struct bw *w = p2_event_begin(&S, "mib_change");
	if (!w) return 0;
	bm_u32(w, "seq", e.seq);
	bm_u32(w, "class", e.cls);
	bm_u32(w, "instance", e.inst);
	bm_str(w, "attribute", pme_attr_name[e.attr]);
	bm_u32(w, "value", e.value);
	return p2_event_send(&S) ? 0 : 1;
}

static int ev_emit(void *ctx, const u8 *a, u32 alen, struct bw *w)
{
	u32 n = arg_n(a, alen, 1), sent = 0;
	/* the events reuse the tx buffer: remember nothing of `w` across them, rebuild the reply after */
	for (u32 i = 0; i < n; i++) sent += (u32)publish();
	w = p2_begin(&S.c);
	bw_u32(w, UA_OBJID, S.obj_id);
	bw_nest(w, UA_DATA);
	bm_u32(w, "sent", sent);
	bm_u8(w, "subscribers", S.has_subs);
	return US_OK;
}

static const struct p2_method methods[] = {
	{ "me.get", get_args, 1, me_get },
	{ "me.set", set_args, 4, me_set },
	{ "event.emit", get_args, 1, ev_emit },
};

/* the size probe links THIS (not main) into a copy of omcid: everything option 2 adds to a daemon */
int p2_api_start(struct evloop *l, const char *sock);
int p2_api_start(struct evloop *l, const char *sock)
{
	S.c.rx = rxbuf; S.c.rxcap = sizeof rxbuf;
	S.c.tx = txbuf; S.c.txcap = sizeof txbuf;
	S.sock = sock;
	S.name = "omcid";
	S.m = methods;
	S.nm = ARRAY_LEN(methods);
	p2_server_start(&S, l);
	return 0;
}

#ifndef P2_NO_MAIN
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
	p2_api_start(&L, argc > 1 ? argv[1] : NULL);
	evloop_run(&L);
	return 0;
}
#endif
