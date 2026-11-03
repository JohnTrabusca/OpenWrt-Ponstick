/* SPDX-License-Identifier: GPL-2.0-only */
/* p1_server.c — OPTION 1: the API as a ubus object through libubus/libubox (DYNAMIC, the OpenWrt way).
 *   p1_server [SOCKET]       registers object "omcid" (me.get, me.set, event.emit) and serves until SIGTERM/SIGINT.
 * Reconnects by itself after a ubusd restart (libubus' ubus_auto_connect re-adds the object).
 * Standalone prototype for API_TRANSPORT_MEASUREMENT.md — not omcid code. */
#include <libubus.h>
#include <libubox/blobmsg.h>
#include <libubox/uloop.h>
#include "api_model.h"
#include "p1_api.h"
#include "base/base.h"

static struct blob_buf b, eb;

enum { G_N, G_MAX };
static const struct blobmsg_policy get_pol[G_MAX] = { [G_N] = { "n", BLOBMSG_TYPE_INT32 } };
enum { S_CLASS, S_INST, S_ATTR, S_VALUE, S_MAX };
static const struct blobmsg_policy set_pol[S_MAX] = {
	[S_CLASS] = { "class", BLOBMSG_TYPE_INT32 },
	[S_INST] = { "instance", BLOBMSG_TYPE_INT32 },
	[S_ATTR] = { "attribute", BLOBMSG_TYPE_STRING },
	[S_VALUE] = { "value", BLOBMSG_TYPE_INT32 },
};

static int me_get(struct ubus_context *ctx, struct ubus_object *obj, struct ubus_request_data *req,
		  const char *method, struct blob_attr *msg)
{
	struct blob_attr *tb[G_MAX];
	u32 n = 16;
	blobmsg_parse(get_pol, G_MAX, tb, blob_data(msg), blob_len(msg));
	if (tb[G_N]) n = blobmsg_get_u32(tb[G_N]);
	if (n > model_count()) n = model_count();
	blob_buf_init(&b, 0);
	void *arr = blobmsg_open_array(&b, "mes");
	for (u32 i = 0; i < n; i++) {
		const struct pme *m = model_at(i);
		void *t = blobmsg_open_table(&b, NULL);
		blobmsg_add_u32(&b, "class", m->cls);
		blobmsg_add_u32(&b, "instance", m->inst);
		blobmsg_add_string(&b, "name", pme_name(m));
		void *a = blobmsg_open_table(&b, "attributes");
		for (u32 j = 0; j < PME_NATTR; j++)
			blobmsg_add_u32(&b, pme_attr_name[j], m->attr[j]);
		blobmsg_close_table(&b, a);
		blobmsg_close_table(&b, t);
	}
	blobmsg_close_array(&b, arr);
	return ubus_send_reply(ctx, req, b.head) ? UBUS_STATUS_UNKNOWN_ERROR : 0;
}

static int me_set(struct ubus_context *ctx, struct ubus_object *obj, struct ubus_request_data *req,
		  const char *method, struct blob_attr *msg)
{
	struct blob_attr *tb[S_MAX];
	u32 old;
	blobmsg_parse(set_pol, S_MAX, tb, blob_data(msg), blob_len(msg));
	if (!tb[S_CLASS] || !tb[S_INST] || !tb[S_ATTR] || !tb[S_VALUE])
		return UBUS_STATUS_INVALID_ARGUMENT;
	const char *attr = blobmsg_get_string(tb[S_ATTR]);
	u32 v = blobmsg_get_u32(tb[S_VALUE]);
	int r = model_set(blobmsg_get_u32(tb[S_CLASS]), blobmsg_get_u32(tb[S_INST]), attr, v, &old);
	if (r) return r == -1 ? UBUS_STATUS_NOT_FOUND : UBUS_STATUS_INVALID_ARGUMENT;
	blob_buf_init(&b, 0);
	blobmsg_add_u32(&b, "class", blobmsg_get_u32(tb[S_CLASS]));
	blobmsg_add_u32(&b, "instance", blobmsg_get_u32(tb[S_INST]));
	blobmsg_add_string(&b, "attribute", attr);
	blobmsg_add_u32(&b, "old", old);
	blobmsg_add_u32(&b, "value", v);
	return ubus_send_reply(ctx, req, b.head) ? UBUS_STATUS_UNKNOWN_ERROR : 0;
}

static int ev_emit(struct ubus_context *ctx, struct ubus_object *obj, struct ubus_request_data *req,
		   const char *method, struct blob_attr *msg);

static const struct ubus_method methods[] = {
	UBUS_METHOD("me.get", me_get, get_pol),
	UBUS_METHOD("me.set", me_set, set_pol),
	UBUS_METHOD("event.emit", ev_emit, get_pol),
};
static struct ubus_object_type otype = UBUS_OBJECT_TYPE("omcid", methods);
static struct ubus_object obj = {
	.name = "omcid", .type = &otype, .methods = methods, .n_methods = ARRAY_SIZE(methods),
};

/* the event: published to the object's subscribers (`ubus subscribe omcid`), fire-and-forget (timeout -1 = NO_REPLY) */
static int publish(struct ubus_context *ctx)
{
	struct pev e;
	model_next_event(&e);
	if (!obj.has_subscribers) return 0;
	blob_buf_init(&eb, 0);
	blobmsg_add_u32(&eb, "seq", e.seq);
	blobmsg_add_u32(&eb, "class", e.cls);
	blobmsg_add_u32(&eb, "instance", e.inst);
	blobmsg_add_string(&eb, "attribute", pme_attr_name[e.attr]);
	blobmsg_add_u32(&eb, "value", e.value);
	return ubus_notify(ctx, &obj, "mib_change", eb.head, -1) ? 0 : 1;
}

static int ev_emit(struct ubus_context *ctx, struct ubus_object *o, struct ubus_request_data *req,
		   const char *method, struct blob_attr *msg)
{
	struct blob_attr *tb[G_MAX];
	u32 n = 1, sent = 0;
	blobmsg_parse(get_pol, G_MAX, tb, blob_data(msg), blob_len(msg));
	if (tb[G_N]) n = blobmsg_get_u32(tb[G_N]);
	for (u32 i = 0; i < n; i++) sent += (u32)publish(ctx);
	blob_buf_init(&b, 0);
	blobmsg_add_u32(&b, "sent", sent);
	blobmsg_add_u8(&b, "subscribers", obj.has_subscribers);
	return ubus_send_reply(ctx, req, b.head) ? UBUS_STATUS_UNKNOWN_ERROR : 0;
}

static struct ubus_auto_conn conn;
static void on_connect(struct ubus_context *ctx)
{
	ubus_add_object(ctx, &obj);
}

/* the size probe links THIS (not main) into a copy of omcid: everything option 1 adds to a daemon */
int p1_api_start(const char *sock)
{
	conn.path = sock;
	conn.cb = on_connect;
	ubus_auto_connect(&conn);
	return 0;
}

#ifndef P1_NO_MAIN
int main(int argc, char **argv)
{
	model_init();
	uloop_init();
	p1_api_start(argc > 1 ? argv[1] : NULL);
	uloop_run();                       /* SIGTERM/SIGINT end it (uloop's own handler) */
	ubus_auto_shutdown(&conn);
	uloop_done();
	return 0;
}
#endif
