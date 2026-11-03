/* SPDX-License-Identifier: GPL-2.0-only */
/* omcid_test.h — what every omcid unit-test file shares (TASKS #375, 2026-10-13 refactor).
 *
 * omcid_test.c holds main() and defines these helpers; a handler group's tests live in their OWN
 * test/omcid_test_<group>.c and register with OMCID_UTEST(fn), so a group never edits omcid_test.c. main runs the
 * skeleton/group-1/group-2 tests in their fixed order, then every registered test in link order. Each test must build
 * its own ctx + MIB (cap_ctx) — no test may depend on another having run.
 */
#ifndef OMCID_TEST_H
#define OMCID_TEST_H
#include "omcid.h"
#include "base/base.h"
#include <sys/socket.h>

#if defined(__mips__)
#define SAY(fmt, ...) dprintf(2, fmt, ##__VA_ARGS__)
#else
#include <stdio.h>
#define SAY(fmt, ...) fprintf(stderr, fmt, ##__VA_ARGS__)
#endif

extern int fails, checks;
void expect(int cond, const char *name);


/* ---- the dev_issue capture shim (no device) --------------------------------------------------------------------
 * The handlers drive omci_api_* -> omci_api_issue -> ctx->dev_issue; here that hook records each {cmd,size,struct
 * bytes} so a test asserts the EXACT driver ioctl a handler would issue. With `fake` set the shim also acts as the
 * driver's GPE table store: TABLE_ENTRY_SET keeps a row's 32 data bytes under (id, index), TABLE_ENTRY_GET hands them
 * back (zeros for a row never written), GEM_PORT_GET answers gem_port_index from `bind`. Captured events are the
 * REQUEST bytes (copied before the fake answers). Reading a captured struct back with a native cast is endian-faithful
 * on host AND mips (the omci_api layer builds structs with native writes). */
struct cap_ev { u32 cmd; u32 size; u8 buf[96]; u8 dev; };   /* 96: the 84-B gpe_table_entry (buf stays 4-aligned); dev: CAP_ONU / CAP_OPTIC */
enum { CAP_ONU = 0, CAP_OPTIC = 1 };
struct fake_row { u32 id, idx; u32 data[8]; bool used; };
struct gpix_bind { u32 gem_port_id, gpix; };
struct cap {
	u32 n;                       /* events stored (first ARRAY_LEN(ev)) */
	u32 total;                   /* events issued */
	struct cap_ev ev[96];
	bool fake;
	struct fake_row rows[512];
	struct gpix_bind bind[8];
	u32 nbind;
};

struct fake_row *fake_row(struct cap *c, u32 id, u32 idx, bool create);
int cap_issue(struct omci_ctx *ctx, u32 cmd, void *data, u32 size);
int cap_issue_optic(struct omci_ctx *ctx, u32 cmd, void *data, u32 size);   /* records dev = CAP_OPTIC; no fake */
void cap_ctx(struct omci_ctx *ctx, struct mib *mib, struct cap *c);
/* the driver's port map (FIO_ONU_PORTMAP_GET, ctx->portmap) a test runs with: n UNI indices, map[u] = the LAN port of UNI u;
 * map NULL = the identity (the live unit's {4, 0 1 2 3}) */
void portmap_set(struct omci_ctx *ctx, u8 n, const u8 *map);
int mk_req(u8 *buf, u16 tci, u8 action, u16 cls, u16 inst, const u8 *content, u32 clen);
int xfer(struct omci_ctx *ctx, struct mib *mib, u16 tci, u8 action, u16 cls, u16 inst,
	 const u8 *content, u32 clen, u8 *rsp, struct omci_msg *r);
const struct gpe_table_entry *ev_tbl(const struct cap *c, u32 i);
u32 rowget(struct cap *c, u32 id, u32 idx, u32 w, u32 shift, u32 mask);
u32 row_egress(struct cap *c, u32 bridge_idx, u32 slot);
void mk_gem_pair(struct omci_ctx *ctx, struct mib *mib, struct cap *cap, u16 inst, u16 port_id, u32 gpix);
void msbp_content(u8 *c, u8 learning, u8 port_bridging, u16 prio, u8 depth, u32 aging);
void mbpcd_content(u8 *c, u16 bridge, u8 tp_type, u16 tp_ptr, u8 depth);
void d1pm_content(u8 *c, u16 tp_ptr, const u16 itp[8], u8 unmarked, u8 dflt, u8 tp_type);

/* ---- omcid_test_cli.c's daemon environment, for the ubus API's test (omcid_test_api.c, TASKS #632 N1.0): the template's
 * MIB built as the harness's daemon builds it; req = one command-pipe request, the reply returned */
bool omcid_test_cli_env(const char *tmpl);
void omcid_test_cli_env_end(void);
void omcid_test_cli_serial(const u8 *sn);   /* W813: the driver's GTC serial number (8 bytes; NULL = zeros) */
struct mib *omcid_test_cli_mib(void);
struct omci_ctx *omcid_test_cli_ctx(void);
const char *omcid_test_cli_req(const char *req);

/* ---- self-registering tests: OMCID_UTEST(t_foo); in a group's test file (same mechanism as OMCID_GROUP) ---- */
struct omcid_utest { const char *name; void (*fn)(void); };
#define OMCID_UTEST(f) \
	static const struct omcid_utest omcid_utest_rec_##f = { #f, f }; \
	static const struct omcid_utest *const omcid_utest_ref_##f \
	__attribute__((used, section("omcid_utests"), aligned(sizeof(void *)))) = &omcid_utest_rec_##f

#endif
