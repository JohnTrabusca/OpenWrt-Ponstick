/* SPDX-License-Identifier: GPL-2.0-only */
/* p2_ubus.h — the ubus CLIENT wire protocol spoken natively on lib/ (static musl, no libubus/libubox): just enough for a
 * daemon to PUBLISH an object (HELLO, ADD_OBJECT with method signatures, INVOKE -> DATA + STATUS, NOTIFY to subscribers,
 * reconnect after a ubusd restart) and for a static consumer to CALL / SUBSCRIBE (LOOKUP, INVOKE, ADD_OBJECT + SUBSCRIBE).
 * Written from the protocol (ubus-2026.09.25 ubusmsg.h, libubus-io.c/-obj.c/-req.c, ubusd_proto.c); see p2_blob.h.
 *
 * Message = 8-byte header {u8 version 0, u8 type, be16 seq, be32 peer} + ONE blob attribute (id 0) holding UBUS_ATTR_*.
 * Limits: ubusd drops (and disconnects) any message whose padded blob exceeds UBUS_MAX_MSGLEN = 1 MiB (CMake default,
 * DATA: build_dir ubus CMakeLists.txt + build.ninja); P2_MSG_MAX is our buffer, never above that.
 */
#ifndef P2_UBUS_H
#define P2_UBUS_H

#include "base/base.h"
#include "evloop/evloop.h"
#include "p2_blob.h"

#define P2_MSG_MAX (1024u * 1024u)
enum { UM_HELLO, UM_STATUS, UM_DATA, UM_PING, UM_LOOKUP, UM_INVOKE, UM_ADD_OBJECT, UM_REMOVE_OBJECT, UM_SUBSCRIBE,
       UM_UNSUBSCRIBE, UM_NOTIFY, UM_MONITOR };
enum { UA_UNSPEC, UA_STATUS, UA_OBJPATH, UA_OBJID, UA_METHOD, UA_OBJTYPE, UA_SIGNATURE, UA_DATA, UA_TARGET, UA_ACTIVE,
       UA_NO_REPLY, UA_SUBSCRIBERS, UA_USER, UA_GROUP, UA_MAX };
enum { US_OK, US_INVALID_COMMAND, US_INVALID_ARGUMENT, US_METHOD_NOT_FOUND, US_NOT_FOUND, US_NO_DATA,
       US_PERMISSION_DENIED, US_TIMEOUT, US_NOT_SUPPORTED, US_UNKNOWN_ERROR, US_CONNECTION_FAILED };

struct p2_conn {
	int fd;
	u32 local_id;
	u16 seq;
	u8 *rx, *tx;                    /* caller storage, rxcap / txcap bytes each */
	u32 rxcap, txcap;
	struct bw w;                    /* the message under construction (p2_begin) */
};
struct p2_msg {
	u8 type;
	u16 seq;
	u32 peer;
	struct ba a[UA_MAX];            /* the message's attributes by id (a[i].p == NULL: absent) */
};

/* connect + read HELLO (local id); 0 or -errno */
int p2_connect(struct p2_conn *c, const char *path, u32 timeout_ms);
void p2_close(struct p2_conn *c);
/* read ONE whole message (header first; the body bounded by rxcap) and index its attributes; -ETIMEDOUT, -EPIPE (EOF),
 * -EPROTO (malformed), -EMSGSIZE (larger than rxcap: the stream cannot be resynchronised, close it) */
int p2_recv(struct p2_conn *c, struct p2_msg *m, u64 deadline_ms);
/* a message under construction: the blob writer starts 8 bytes into tx (the header goes in front at send) */
struct bw *p2_begin(struct p2_conn *c);
int p2_send(struct p2_conn *c, u8 type, u16 seq, u32 peer);
static inline u32 p2_u32(const struct ba *a) { const u8 *d = ba_data(a); return (u32)d[0] << 24 | (u32)d[1] << 16 | (u32)d[2] << 8 | d[3]; }

/* ------------------------------------------------------------------------------------------------ SERVER (publish) */
struct p2_arg { const char *name; u32 type; };           /* type: a BM_* */
struct p2_method {
	const char *name;
	const struct p2_arg *args;
	u32 nargs;
	/* args/alen = the call's DATA (blobmsg members); add the reply's members to `reply`; return a US_* status */
	int (*fn)(void *ctx, const u8 *args, u32 alen, struct bw *reply);
};
struct p2_server {
	struct p2_conn c;
	const char *sock, *name;
	const struct p2_method *m;
	u32 nm;
	void *ctx;
	u32 obj_id;
	bool has_subs, up;
	struct evloop *loop;
	int retry_timer;
	u32 reconnects, ev_sent, ev_failed;
};
/* connect + register now, or keep retrying every second from the loop (a ubusd restart is the same path) */
void p2_server_start(struct p2_server *s, struct evloop *l);
/* an event to the object's subscribers (`ubus subscribe <name>`): fire-and-forget (NO_REPLY). begin returns NULL when
 * there is nobody to tell (no subscriber, or not connected); add the members, then send. */
struct bw *p2_event_begin(struct p2_server *s, const char *type);
int p2_event_send(struct p2_server *s);

/* ------------------------------------------------------------------------------------------------ CLIENT (consume) */
int p2_lookup(struct p2_conn *c, const char *path, u32 *id, u32 timeout_ms);
/* invoke; `args` fills the DATA table (may be NULL); `on_data` sees each reply DATA payload in place (no copy; may be NULL).
 * Returns the US_* status, or -errno for a transport failure. */
int p2_invoke(struct p2_conn *c, u32 id, const char *method, void (*args)(struct bw *, void *), void *ctx,
	      void (*on_data)(void *, const u8 *, u32), u32 timeout_ms);
/* register an anonymous subscriber object and subscribe it to `target`; *sub_id = ours */
int p2_subscribe(struct p2_conn *c, u32 target, u32 *sub_id, u32 timeout_ms);

#endif
