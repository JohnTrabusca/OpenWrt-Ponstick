/* SPDX-License-Identifier: GPL-2.0-only */
/* p2_ubus.c — see p2_ubus.h */
#include "p2_ubus.h"
#include "str/str.h"
#include "io/io.h"
#include "mono/mono.h"
#include "evloop/evloop.h"
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <poll.h>
#include <sys/socket.h>

#define PAD4(x) (((x) + 3u) & ~3u)

static long read_n(int fd, u8 *p, u32 n, u64 deadline)
{
	u32 got = 0;
	while (got < n) {
		long r = read(fd, p + got, n - got);
		if (r < 0) r = -errno;
		if (r == -EINTR) continue;
		if (r == -EAGAIN) {
			int q = io_poll_one(fd, POLLIN, deadline);
			if (q == 0) return -ETIMEDOUT;
			if (q < 0) return q;
			continue;
		}
		if (r < 0) return r;
		if (r == 0) return -EPIPE;
		got += (u32)r;
	}
	return 0;
}

int p2_recv(struct p2_conn *c, struct p2_msg *m, u64 deadline)
{
	if (c->rxcap < 12) return -EINVAL;
	long r = read_n(c->fd, c->rx, 12, deadline);
	if (r) return (int)r;
	const u8 *h = c->rx;
	u32 v = (u32)h[8] << 24 | (u32)h[9] << 16 | (u32)h[10] << 8 | h[11], raw = v & 0xffffffu;
	if (h[0] != 0 || raw < 4) return -EPROTO;
	if (PAD4(raw) > P2_MSG_MAX || raw > c->rxcap - 8) return -EMSGSIZE;
	if (raw > 4 && (r = read_n(c->fd, c->rx + 12, raw - 4, deadline))) return (int)r;
	m->type = h[1];
	m->seq = (u16)(h[2] << 8 | h[3]);
	m->peer = (u32)h[4] << 24 | (u32)h[5] << 16 | (u32)h[6] << 8 | h[7];
	memset(m->a, 0, sizeof m->a);
	struct ba a;
	u32 off = 0;
	while (ba_next(c->rx + 12, raw - 4, &off, &a)) {
		if (a.id >= UA_MAX) continue;
		switch (a.id) {         /* the type check libubus' ubus_parse_msg policy does: a mismatch reads as absent */
		case UA_STATUS: case UA_OBJID: case UA_OBJTYPE: case UA_TARGET: if (a.len != 4) continue; break;
		case UA_ACTIVE: case UA_NO_REPLY: if (a.len < 1) continue; break;
		case UA_OBJPATH: case UA_METHOD: case UA_USER: case UA_GROUP:
			if (!a.len || ba_data(&a)[a.len - 1] != 0) continue;
			break;
		default: break;
		}
		m->a[a.id] = a;
	}
	return 0;
}

struct bw *p2_begin(struct p2_conn *c)
{
	bw_init(&c->w, c->tx + 8, c->txcap - 8);
	return &c->w;
}

int p2_send(struct p2_conn *c, u8 type, u16 seq, u32 peer)
{
	u32 n = bw_finish(&c->w);
	if (!n || PAD4(n) > P2_MSG_MAX) return -EMSGSIZE;   /* ubusd would drop it AND disconnect us */
	u8 *h = c->tx;
	h[0] = 0; h[1] = type; h[2] = (u8)(seq >> 8); h[3] = (u8)seq;
	h[4] = (u8)(peer >> 24); h[5] = (u8)(peer >> 16); h[6] = (u8)(peer >> 8); h[7] = (u8)peer;
	long r = io_write_all(c->fd, c->tx, 8 + n);
	return r < 0 ? (int)r : 0;
}

void p2_close(struct p2_conn *c)
{
	if (c->fd >= 0) close(c->fd);
	c->fd = -1;
}

int p2_connect(struct p2_conn *c, const char *path, u32 timeout_ms)
{
	struct p2_msg m;
	c->fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	if (c->fd < 0) return -errno;
	int r = io_unix_connect(c->fd, path ? path : "/var/run/ubus/ubus.sock");
	if (!r) r = p2_recv(c, &m, mono_ms() + timeout_ms);
	if (!r && (m.type != UM_HELLO || m.peer <= 1)) r = -EPROTO;
	if (r) { p2_close(c); return r; }
	c->local_id = m.peer;
	c->seq = 0;
	return 0;
}

/* wait for the STATUS of request `seq`, handing every DATA of it to on_data; other messages are dropped (a client that
 * also subscribes would queue them — not needed by the prototype's clients, which use one connection per role) */
static int wait_status(struct p2_conn *c, u16 seq, void (*on_data)(void *, struct p2_msg *), void *ctx, u32 timeout_ms)
{
	u64 dl = mono_ms() + timeout_ms;
	struct p2_msg m;
	for (;;) {
		int r = p2_recv(c, &m, dl);
		if (r) return r;
		if (m.seq != seq) continue;
		if (m.type == UM_DATA && on_data) on_data(ctx, &m);
		else if (m.type == UM_STATUS) return m.a[UA_STATUS].p ? (int)p2_u32(&m.a[UA_STATUS]) : US_INVALID_ARGUMENT;
	}
}

/* ------------------------------------------------------------------------------------------------ SERVER */
static void got_objid(void *ctx, struct p2_msg *m)
{
	if (m->a[UA_OBJID].p) *(u32 *)ctx = p2_u32(&m->a[UA_OBJID]);
}

static void srv_lost(struct p2_server *s);

static void srv_invoke(struct p2_server *s, struct p2_msg *m)
{
	int st = US_METHOD_NOT_FOUND;
	const struct p2_method *meth = NULL;
	const char *name = m->a[UA_METHOD].p ? (const char *)ba_data(&m->a[UA_METHOD]) : NULL;
	bool no_reply = m->a[UA_NO_REPLY].p && ba_data(&m->a[UA_NO_REPLY])[0];
	if (!m->a[UA_OBJID].p || p2_u32(&m->a[UA_OBJID]) != s->obj_id) st = US_NOT_FOUND;
	else if (!name) st = US_INVALID_ARGUMENT;
	else
		for (u32 i = 0; i < s->nm; i++)
			if (str_eq(s->m[i].name, name)) { meth = &s->m[i]; break; }
	if (meth && !m->a[UA_DATA].p) st = US_INVALID_ARGUMENT;
	else if (meth) {
		/* the DATA payload lives in rx; the reply is built in tx — two buffers, so no copy */
		struct bw *w = p2_begin(&s->c);
		bw_u32(w, UA_OBJID, s->obj_id);
		bw_nest(w, UA_DATA);
		st = meth->fn(s->ctx, ba_data(&m->a[UA_DATA]), m->a[UA_DATA].len, w);
		bw_end(w);
		if (st == US_OK && !no_reply) {
			int r = p2_send(&s->c, UM_DATA, m->seq, m->peer);
			if (r == -EMSGSIZE) st = US_UNKNOWN_ERROR;      /* too big for ubus: the caller gets an error, we stay up */
			else if (r) { srv_lost(s); return; }
		}
	}
	if (no_reply) return;
	struct bw *w = p2_begin(&s->c);
	bw_u32(w, UA_STATUS, (u32)st);
	bw_u32(w, UA_OBJID, s->obj_id);
	if (p2_send(&s->c, UM_STATUS, m->seq, m->peer)) srv_lost(s);
}

static void srv_readable(void *ctx, int fd, short rev)
{
	struct p2_server *s = ctx;
	struct p2_msg m;
	int r = p2_recv(&s->c, &m, mono_ms() + 1000);
	if (r) { srv_lost(s); return; }
	if (m.type == UM_INVOKE) srv_invoke(s, &m);
	else if (m.type == UM_NOTIFY && m.a[UA_ACTIVE].p) s->has_subs = ba_data(&m.a[UA_ACTIVE])[0] != 0;
}

static bool srv_register(struct p2_server *s)
{
	if (p2_connect(&s->c, s->sock, 1000)) return false;
	struct bw *w = p2_begin(&s->c);
	bw_str(w, UA_OBJPATH, s->name);
	bw_nest(w, UA_SIGNATURE);
	for (u32 i = 0; i < s->nm; i++) {
		bm_table(w, s->m[i].name);
		for (u32 j = 0; j < s->m[i].nargs; j++) bm_u32(w, s->m[i].args[j].name, s->m[i].args[j].type);
		bw_end(w);
	}
	bw_end(w);
	u16 seq = ++s->c.seq;
	s->obj_id = 0;
	if (p2_send(&s->c, UM_ADD_OBJECT, seq, 0) ||
	    wait_status(&s->c, seq, got_objid, &s->obj_id, 2000) != US_OK || !s->obj_id ||
	    evloop_add_fd(s->loop, s->c.fd, POLLIN, srv_readable, s) < 0) {
		p2_close(&s->c);
		return false;
	}
	s->up = true;
	s->has_subs = false;
	return true;
}

static void srv_retry(void *ctx, int id)
{
	struct p2_server *s = ctx;
	if (srv_register(s)) {
		evloop_timer_cancel(s->loop, s->retry_timer);
		s->retry_timer = -1;
		s->reconnects++;
	}
}

static void srv_lost(struct p2_server *s)
{
	if (s->up) evloop_del_fd(s->loop, s->c.fd);
	p2_close(&s->c);
	s->up = s->has_subs = false;
	if (s->retry_timer < 0) s->retry_timer = evloop_timer(s->loop, 1000, 1000, srv_retry, s);
}

void p2_server_start(struct p2_server *s, struct evloop *l)
{
	s->loop = l;
	s->retry_timer = -1;
	s->c.fd = -1;
	if (!srv_register(s)) srv_lost(s);
}

struct bw *p2_event_begin(struct p2_server *s, const char *type)
{
	if (!s->up || !s->has_subs) return NULL;
	struct bw *w = p2_begin(&s->c);
	bw_u32(w, UA_OBJID, s->obj_id);
	bw_str(w, UA_METHOD, type);
	bw_nest(w, UA_DATA);
	return w;
}

int p2_event_send(struct p2_server *s)
{
	bw_end(&s->c.w);
	bw_u8(&s->c.w, UA_NO_REPLY, 1);
	int r = p2_send(&s->c, UM_NOTIFY, ++s->c.seq, s->obj_id);
	if (r) { s->ev_failed++; if (r != -EMSGSIZE) srv_lost(s); return r; }
	s->ev_sent++;
	return 0;
}

/* ------------------------------------------------------------------------------------------------ CLIENT */
int p2_lookup(struct p2_conn *c, const char *path, u32 *id, u32 timeout_ms)
{
	struct bw *w = p2_begin(c);
	bw_str(w, UA_OBJPATH, path);
	u16 seq = ++c->seq;
	int r = p2_send(c, UM_LOOKUP, seq, 0);
	*id = 0;
	if (!r) r = wait_status(c, seq, got_objid, id, timeout_ms);
	return r ? r : *id ? 0 : US_NOT_FOUND;
}

struct inv_ctx { void (*on_data)(void *, const u8 *, u32); void *ctx; };
static void inv_data(void *ctx, struct p2_msg *m)
{
	struct inv_ctx *ic = ctx;
	if (ic->on_data && m->a[UA_DATA].p) ic->on_data(ic->ctx, ba_data(&m->a[UA_DATA]), m->a[UA_DATA].len);
}

int p2_invoke(struct p2_conn *c, u32 id, const char *method, void (*args)(struct bw *, void *), void *ctx,
	      void (*on_data)(void *, const u8 *, u32), u32 timeout_ms)
{
	struct bw *w = p2_begin(c);
	bw_u32(w, UA_OBJID, id);
	bw_str(w, UA_METHOD, method);
	bw_nest(w, UA_DATA);
	if (args) args(w, ctx);
	bw_end(w);
	u16 seq = ++c->seq;
	int r = p2_send(c, UM_INVOKE, seq, id);
	struct inv_ctx ic = { on_data, ctx };
	return r ? r : wait_status(c, seq, inv_data, &ic, timeout_ms);
}

int p2_subscribe(struct p2_conn *c, u32 target, u32 *sub_id, u32 timeout_ms)
{
	p2_begin(c);                                   /* an anonymous object: no path, no type */
	u16 seq = ++c->seq;
	*sub_id = 0;
	int r = p2_send(c, UM_ADD_OBJECT, seq, 0);
	if (!r) r = wait_status(c, seq, got_objid, sub_id, timeout_ms);
	if (r || !*sub_id) return r ? r : US_NO_DATA;
	struct bw *w = p2_begin(c);
	bw_u32(w, UA_OBJID, *sub_id);
	bw_u32(w, UA_TARGET, target);
	seq = ++c->seq;
	r = p2_send(c, UM_SUBSCRIBE, seq, 0);
	return r ? r : wait_status(c, seq, NULL, NULL, timeout_ms);
}
