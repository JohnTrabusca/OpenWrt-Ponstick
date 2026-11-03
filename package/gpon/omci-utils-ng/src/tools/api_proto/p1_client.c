/* SPDX-License-Identifier: GPL-2.0-only */
/* p1_client.c — a RESIDENT libubus consumer (what rpcd / a dynamic tool does), for the per-call cost of option 1's client
 * side and as the reference client against option 2's server.
 *   p1_client SOCK get CALLS N     CALLS × omcid me.get {"n":N}   (prints the last reply's byte count)
 *   p1_client SOCK set CALLS       CALLS × omcid me.set
 *   p1_client SOCK emit N          one event.emit {"n":N}
 *   p1_client SOCK sub EVENTS [IDLE_MS]   subscribe to omcid, exit after EVENTS notifications or IDLE_MS of silence
 *                                  (prints "ready" once subscribed, "events N" at the end)
 * rc 0 ok, 1 a call failed (the ubus status is printed), 2 usage. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <libubus.h>
#include <libubox/blobmsg.h>
#include <libubox/uloop.h>

static struct blob_buf b;
static unsigned last_len, got_events, want_events;

static void data_cb(struct ubus_request *req, int type, struct blob_attr *msg)
{
	last_len = blob_raw_len(msg);
}

static struct uloop_timeout idle;
static unsigned idle_ms;
static void idle_cb(struct uloop_timeout *t) { uloop_end(); }
static int sub_cb(struct ubus_context *ctx, struct ubus_object *obj, struct ubus_request_data *req,
		  const char *method, struct blob_attr *msg)
{
	if (++got_events >= want_events) uloop_end();
	if (idle_ms) uloop_timeout_set(&idle, idle_ms);
	return 0;
}

int main(int argc, char **argv)
{
	if (argc < 4) return 2;
	const char *sock = argv[1], *op = argv[2];
	unsigned calls = (unsigned)atoi(argv[3]);
	struct ubus_context *ctx = ubus_connect(sock);
	uint32_t id;
	if (!ctx) { fprintf(stderr, "connect failed\n"); return 1; }
	for (int t = 0; ubus_lookup_id(ctx, "omcid", &id); t++) {     /* the server may still be registering */
		if (t > 200) { fprintf(stderr, "no omcid object\n"); return 1; }
		usleep(20000);
	}
	if (!strcmp(op, "sub")) {
		static struct ubus_subscriber s;
		want_events = calls;
		idle_ms = argc > 4 ? (unsigned)atoi(argv[4]) : 0;
		idle.cb = idle_cb;
		s.cb = sub_cb;
		uloop_init();
		ubus_add_uloop(ctx);
		if (ubus_register_subscriber(ctx, &s) || ubus_subscribe(ctx, &s, id)) return 1;
		printf("ready\n");
		fflush(stdout);
		if (idle_ms) uloop_timeout_set(&idle, idle_ms * 4);    /* the first event may take a while: emit starts after "ready" */
		if (want_events) uloop_run();
		printf("events %u\n", got_events);
		return got_events >= want_events ? 0 : 1;
	}
	for (unsigned i = 0; i < calls || (!strcmp(op, "emit") && i == 0); i++) {
		int r;
		blob_buf_init(&b, 0);
		if (!strcmp(op, "get")) {
			blobmsg_add_u32(&b, "n", argc > 4 ? (uint32_t)atoi(argv[4]) : 16);
			r = ubus_invoke(ctx, id, "me.get", b.head, data_cb, NULL, 10000);
		} else if (!strcmp(op, "set")) {
			blobmsg_add_u32(&b, "class", 171);
			blobmsg_add_u32(&b, "instance", 0x100);
			blobmsg_add_string(&b, "attribute", "output_tpid");
			blobmsg_add_u32(&b, "value", 0x8100 + (i & 1));
			r = ubus_invoke(ctx, id, "me.set", b.head, data_cb, NULL, 10000);
		} else if (!strcmp(op, "emit")) {
			blobmsg_add_u32(&b, "n", calls);
			r = ubus_invoke(ctx, id, "event.emit", b.head, data_cb, NULL, 10000);
			i = calls;
		} else
			return 2;
		if (r) { printf("status %d (%s)\n", r, ubus_strerror(r)); return 1; }
	}
	printf("reply_bytes %u\n", last_len);
	ubus_free(ctx);
	return 0;
}
