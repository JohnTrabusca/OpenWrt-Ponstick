/* SPDX-License-Identifier: GPL-2.0-only */
/* ag_events.c — `omng agent events` and `omng agent trace` (ag.h; W947 §3.3).
 *
 * events: ONE timeline, derived at the call from what the unit already keeps (no new recorder):
 *   ploam / alarm / link / optic   omci_ngd's rings (events.json, ≤ 32 entries each, this boot)
 *   mib_reset / mib_upload         the OLT's MIB reset / MIB upload requests, from omcid's OMCI recording (omci.log)
 *   refused                        omcid's answers with a result other than 0 (class, action, result), a burst of the same
 *                                  (class, action, result) within 2 s coalesced into one event with its count
 *   omcid_start                    omcid's start (its document's envelope: the start of the process that wrote it)
 *   agent                          this API's experiments, actions and commands (history.jsonl + the open one): `record`
 *                                  experiment / action / run, `phase` started / joined / closed (an experiment) or done (an
 *                                  action, a command) — one event per phase, each at the monotonic time the journal stamped
 *   boot                           this boot (t_ms 0)
 * EVENTS ARE STABLE RECORDS (W1001 F6): one `kind` member (a source's own `kind` — the alarm and link rings' — is renamed `type`),
 * a time read from what the source stored (never re-computed at the read: an agent record's t_ms was the wall clock's age
 * subtracted from the uptime, so it moved on every read and a cursor re-delivered it), and a phase once written never changes
 * (an experiment's start stays an event after it closes; its close is a second event).
 * Time: t_ms = CLOCK_MONOTONIC ms of this boot (the clock events.json and the recording use). The CURSOR is
 * "<boot8>.<t_ms>.<k>": the boot id's first 8 characters, the time, the event's rank among events of the same time. A cursor of
 * another boot answers from this boot's first event with boot_changed true. `lost` names the rings that dropped entries newer
 * than the cursor before this read (their newest 32 are kept): read `state` then.
 * --wait S (≤ 25: inside rpcd's 30-s bound) returns as soon as an event newer than the cursor exists, else an empty list at S;
 * the sources' files are stat()ed every 500 ms and re-read only when one changed.
 * trace: omcid's OMCI recording itself through the recorder's own decoder (src/trace/trace_dec.h), with a wait. */
#define _GNU_SOURCE
#include "ag.h"
#include "trace_dec.h"
#include "io/io.h"
#include "mono/mono.h"
#include "parse/parse.h"
#include "../common/omng_status.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>

#define EV_MAX 2048
struct ev {
	u64 t;
	u8 kind;                /* an index of KIND */
	u32 k;                  /* the rank among same-time events (set after sorting) */
	u32 off, len;           /* the event's extra JSON members (",\"x\":…") in g_extra */
	u32 count;              /* refused: the burst's answers (0: no count member) */
};
enum { K_BOOT, K_PLOAM, K_ALARM, K_LINK, K_OPTIC, K_MIB_RESET, K_MIB_UPLOAD, K_REFUSED, K_OMCID, K_AGENT, K_N };
static const char *const KIND[K_N] = { "boot", "ploam", "alarm", "link", "optic", "mib_reset", "mib_upload", "refused",
				       "omcid_start", "agent" };
static struct ev g_ev[EV_MAX];
static u32 g_nev;
static char g_extra[256 * 1024];
static strbuf g_x;
static char g_lost[128];

static struct ev *add(u64 t, u8 kind)
{
	if (g_nev >= EV_MAX) return NULL;
	struct ev *e = &g_ev[g_nev++];
	e->t = t;
	e->kind = kind;
	e->off = g_x.len;
	e->len = 0;
	e->count = 0;
	return e;
}

static void done(struct ev *e)
{
	if (e) e->len = g_x.len - e->off;
}

static void lost_add(const char *ring)
{
	if (g_lost[0]) strlcat(g_lost, ",", sizeof g_lost);
	strlcat(g_lost, "\"", sizeof g_lost);
	strlcat(g_lost, ring, sizeof g_lost);
	strlcat(g_lost, "\"", sizeof g_lost);
}

/* --------------------------------------------------------------------------------------------- events.json (omci_ngd) */
static struct ag_fbuf g_evdoc;

static void ring(struct jv d, const char *path, const char *name, u8 kind, u64 since_t, u32 cap)
{
	struct jv arr, e, v;
	struct jit it;
	u64 oldest = (u64)-1;
	u32 n = 0;
	if (!jv_get(d, path, &arr) || !jit_start(arr, &it)) return;
	while (jit_next(&it, NULL, &e)) {
		s64 t = jv_get_s64(e, "mono_ms", -1);
		if (t < 0) continue;
		n++;
		if ((u64)t < oldest) oldest = (u64)t;
		struct ev *x = add((u64)t, kind);
		if (!x) return;
		struct jit it2;
		struct jv k;
		if (jit_start(e, &it2))
			while (jit_next(&it2, &k, &v)) {
				if (k.n == 9 && !memcmp(k.p, "\"mono_ms\"", 9)) continue;
				if (k.n == 12 && !memcmp(k.p, "\"elapsed_ms\"", 12)) continue;   /* = driver_ms (a v1 key) */
				/* the driver's RAW 32-bit ms clock (jiffies x 4): Linux starts jiffies 300 s before the boot (INITIAL_JIFFIES),
				 * so in the first 300 s it reads 2^32 - 300000 + uptime ms — W1022 11: 4294687992 = 20696 ms of uptime. Its
				 * meaning is driver_mono_ms (omci_ngd puts it on this boot's monotonic clock, the axis of t_ms), kept */
				if (k.n == 11 && !memcmp(k.p, "\"driver_ms\"", 11)) continue;
				sb_putc(&g_x, ',');
				if (k.n == 6 && !memcmp(k.p, "\"kind\"", 6)) sb_puts(&g_x, "\"type\"");   /* (the event's kind is ours) */
				else sb_putn(&g_x, k.p, k.n);
				sb_putc(&g_x, ':');
				jv_put(&g_x, v);
			}
		done(x);
	}
	/* a full ring whose oldest entry is newer than the cursor: entries between were dropped */
	if (n >= cap && since_t && oldest > since_t) lost_add(name);
}

static void read_ngd(u64 since_t)
{
	struct jv d = jv_file_grow(ag_p(AG_D_EVENTS), &g_evdoc), lost;
	if (!d.n) return;
	ring(d, "ngd_events.timeline", "ploam", K_PLOAM, since_t, 32);
	ring(d, "ngd_events.alarms", "alarm", K_ALARM, since_t, 32);
	ring(d, "ngd_events.link", "link", K_LINK, since_t, 32);
	ring(d, "ngd_events.optic_states", "optic", K_OPTIC, since_t, 8);
	(void)lost;
}

/* --------------------------------------------------------------------------------------------------- the recording */
static struct trc_rec g_rec;

static bool results_first(u32 action)
{
	switch (action) {
	case 4: case 6: case 8: case 9: case 15: case 18: case 19: case 20: case 21: case 22: case 23: case 24: case 25: case 26:
	case 28: case 29:
		return true;
	default:
		return false;
	}
}

struct rec_map { void *map, *work; size_t size; u32 wb; };

static int rec_open(struct rec_map *m, struct trc_src *src, struct trc_info *inf)
{
	struct stat st;
	int fd = open(ag_p(AG_OMCI_LOG), O_RDONLY | O_CLOEXEC);
	if (fd < 0) return -errno;
	if (fstat(fd, &st) || st.st_size < 64 || st.st_size > (s64)(64u << 20)) {
		close(fd);
		return -EINVAL;
	}
	m->size = (size_t)st.st_size;
	m->map = mmap(NULL, m->size, PROT_READ, MAP_SHARED, fd, 0);
	close(fd);
	if (m->map == MAP_FAILED) return -ENOMEM;
	m->wb = trc_work_bytes(m->map, m->size);
	m->work = m->wb ? mmap(NULL, m->wb, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0) : NULL;
	if (m->wb && m->work == MAP_FAILED) {
		munmap(m->map, m->size);
		return -ENOMEM;
	}
	int r = trc_load(m->map, m->size, m->work, m->wb, src, inf);
	if (r) {
		if (m->work) munmap(m->work, m->wb);
		munmap(m->map, m->size);
		return -EINVAL;
	}
	return 0;
}

static void rec_close(struct rec_map *m)
{
	if (m->work) munmap(m->work, m->wb);
	munmap(m->map, m->size);
}

static void read_recording(void)
{
	struct rec_map m;
	struct trc_src src;
	struct trc_info inf;
	if (rec_open(&m, &src, &inf)) return;
	trc_select(&src, false, 0, 0);
	struct ev *burst = NULL;
	u32 b_cls = 0, b_act = 0, b_res = 0;
	u64 b_t = 0;
	for (u32 i = src.lo; i < src.hi; i++) {
		trc_get(&src, i, &g_rec);
		if (g_rec.len < 8) continue;
		const u8 *b = g_rec.msg;
		u32 mt = b[2], action = mt & 0x1fu, cls = (u32)b[4] << 8 | b[5], inst = (u32)b[6] << 8 | b[7];
		bool ext = b[3] == 0x0b, down = g_rec.dir == 0;
		u64 t = (u64)g_rec.clock_s * 1000u + g_rec.ms;
		/* trace_dec's direction: OMIO_DIR_DOWN 0 (OLT -> ONU), OMIO_DIR_UP 1 */
		if (down && (mt & 0x40) && action == 15) {
			struct ev *e = add(t, K_MIB_RESET);
			if (e) { sb_printf(&g_x, ",\"seq\":%u,\"by\":\"olt\"", g_rec.seq); done(e); }
			continue;
		}
		if (down && (mt & 0x40) && action == 13) {
			struct ev *e = add(t, K_MIB_UPLOAD);
			if (e) { sb_printf(&g_x, ",\"seq\":%u,\"phase\":\"begin\"", g_rec.seq); done(e); }
			continue;
		}
		if (!down && (mt & 0x20) && results_first(action)) {
			u32 ro = ext ? 10u : 8u;
			if (g_rec.len <= ro) continue;
			u32 res = b[ro];
			if (!res) continue;
			if (burst && b_cls == cls && b_act == action && b_res == res && t - b_t <= 2000u) {
				burst->count++;
				b_t = t;
				continue;
			}
			burst = add(t, K_REFUSED);
			if (!burst) break;
			burst->count = 1;
			b_cls = cls; b_act = action; b_res = res; b_t = t;
			const char *cn = trc_class_name(cls), *an = trc_type_name(action), *rn = trc_result_name(res);
			sb_printf(&g_x, ",\"seq\":%u,\"class\":%u,\"inst\":%u,\"action\":%u,\"result\":%u", g_rec.seq, cls, inst, action, res);
			sb_puts(&g_x, ",\"class_name\":");
			if (cn) omng_json_str(&g_x, cn); else sb_puts(&g_x, "null");
			sb_puts(&g_x, ",\"action_name\":");
			if (an) omng_json_str(&g_x, an); else sb_puts(&g_x, "null");
			sb_puts(&g_x, ",\"result_name\":");
			if (rn) omng_json_str(&g_x, rn); else sb_puts(&g_x, "null");
			done(burst);              /* (count: the ev's own field, printed with it) */
			continue;
		}
	}
	rec_close(&m);
}

/* ------------------------------------------------------------------------------------- omcid, agent, boot */
static char g_tmp[64 * 1024];

static void read_omcid(u64 up)
{
	static struct ag_fbuf ob;
	struct jv d = jv_file_grow(ag_p(AG_D_OMCID), &ob);
	s64 upd = jv_get_s64(d, "updated_s", -1), own = jv_get_s64(d, "uptime_s", -1);
	if (upd < 0 || own < 0 || upd < own || (u64)(upd - own) * 1000u > up) return;
	struct ev *e = add((u64)(upd - own) * 1000u, K_OMCID);
	if (!e) return;
	struct jv v;
	sb_printf(&g_x, ",\"pid\":%lld,\"start\":", (long long)jv_get_s64(d, "pid", 0));
	if (jv_get(d, "omcid.start.kind", &v)) jv_put(&g_x, v); else sb_puts(&g_x, "null");
	sb_puts(&g_x, ",\"mib_loaded\":");
	if (jv_get(d, "omcid.mib.loaded", &v)) jv_put(&g_x, v); else sb_puts(&g_x, "null");
	sb_puts(&g_x, ",\"mib_error\":");
	if (jv_get(d, "omcid.mib.error", &v)) jv_put(&g_x, v); else sb_puts(&g_x, "null");
	sb_printf(&g_x, ",\"running\":%s", ag_pid_alive(jv_get_s64(d, "pid", 0)) ? "true" : "false");
	done(e);
}

/* one agent event at the monotonic time the journal stored (<stamp>_up_ms) when its boot (<stamp>_boot) is this one; false: not
 * placeable on this boot's clock (another boot's, or a record without the stamp — written before the stamps existed, which a
 * new image's first boot never shows: a sysupgrade reboots, and only this boot's records are events) */
static struct ev *agent_at(struct jv e, const char *ms_key, const char *boot_key, u64 up, const char *boot8)
{
	char b[48];
	s64 t = jv_get_s64(e, ms_key, -1);
	if (!jv_get_str(e, boot_key, b, sizeof b) || strncmp(b, boot8, 8) || t < 0 || (u64)t > up) return NULL;
	return add((u64)t, K_AGENT);
}

static void put_member(struct jv e, const char *key, const char *as)
{
	struct jv v;
	if (!jv_get(e, key, &v)) return;
	sb_printf(&g_x, ",\"%s\":", as ? as : key);
	jv_put(&g_x, v);
}

/* a history line (closed) or the open journal: its phases. An experiment: `started` (by, note, the changes it began with),
 * one `joined` per --join (the changes it added), and — once closed — `closed` (outcome, verdict, by_close, why, changes_n).
 * An action or a command: one `done`. Each phase's fields are what was true AT that phase: none is rewritten later. */
static void agent_record(struct jv e, u64 up, const char *boot8, bool open)
{
	char rec[24] = "experiment";
	jv_get_str(e, "kind", rec, sizeof rec);
	struct jv v;
	u32 nch = jv_get(e, "changes", &v) ? jv_count(v) : 0;
	struct ev *x;
	if (!str_eq(rec, "experiment")) {
		if (open || !(x = agent_at(e, "closed_up_ms", "closed_boot", up, boot8))) return;
		put_member(e, "id", NULL);
		sb_printf(&g_x, ",\"record\":\"%s\",\"phase\":\"done\"", rec);
		put_member(e, "action", NULL);
		put_member(e, "rc", NULL);
		put_member(e, "by", NULL);
		put_member(e, "note", NULL);
		if (nch) sb_printf(&g_x, ",\"doors_n\":%u", nch);
		done(x);
		return;
	}
	/* the joins first: how many changes each added (the start's count is what remains) */
	struct jv joins, j;
	struct jit it;
	u32 joined = 0;
	if (jv_get(e, "joins", &joins) && jit_start(joins, &it))
		while (jit_next(&it, NULL, &j)) {
			s64 n = jv_get_s64(j, "n", 0);
			joined += n > 0 ? (u32)n : 0u;
			if (!(x = agent_at(j, "up_ms", "boot", up, boot8))) continue;
			put_member(e, "id", NULL);
			sb_printf(&g_x, ",\"record\":\"experiment\",\"phase\":\"joined\",\"changes_n\":%lld", (long long)n);
			done(x);
		}
	if ((x = agent_at(e, "started_up_ms", "started_boot", up, boot8))) {
		s64 n0 = jv_get_s64(e, "start_n", -1);
		put_member(e, "id", NULL);
		sb_puts(&g_x, ",\"record\":\"experiment\",\"phase\":\"started\"");
		put_member(e, "by", NULL);
		put_member(e, "note", NULL);
		sb_printf(&g_x, ",\"changes_n\":%u", n0 >= 0 ? (u32)n0 : nch > joined ? nch - joined : nch);
		done(x);
	}
	if (open || !(x = agent_at(e, "closed_up_ms", "closed_boot", up, boot8))) return;
	put_member(e, "id", NULL);
	sb_puts(&g_x, ",\"record\":\"experiment\",\"phase\":\"closed\"");
	put_member(e, "outcome", NULL);
	put_member(e, "verdict", NULL);
	put_member(e, "by_close", NULL);
	put_member(e, "why", NULL);
	sb_printf(&g_x, ",\"changes_n\":%u", nch);
	done(x);
}

static void read_agent(u64 up, const char *boot8)
{
	/* (history.1.jsonl too: a rotation must not take this boot's events away) */
	static const char *const files[] = { AG_HISTORY1, AG_HISTORY };
	for (u32 f = 0; f < ARRAY_LEN(files); f++) {
		long n = io_read_file(ag_p(files[f]), g_tmp, sizeof g_tmp);
		for (char *p = g_tmp; n > 0 && p < g_tmp + n;) {
			char *nl = memchr(p, '\n', (size_t)(g_tmp + n - p));
			if (!nl) break;
			agent_record(jv_at(p, nl), up, boot8, false);
			p = nl + 1;
		}
	}
	static struct ag_fbuf ob;
	struct jv o = jv_file_grow(ag_p(AG_OPEN), &ob);
	if (o.n) agent_record(o, up, boot8, true);
}

static int cmp_ev(const void *a, const void *b)
{
	const struct ev *x = a, *y = b;
	/* time, then the order the sources were read in (a source's own order: the recording's seq, a ring's) */
	if (x->t != y->t) return x->t < y->t ? -1 : 1;
	return x->off < y->off ? -1 : x->off > y->off;
}

static void collect(u64 since_t, u64 up, const char *boot8, u32 kinds)
{
	g_nev = 0;
	g_lost[0] = 0;
	sb_init(&g_x, g_extra, sizeof g_extra);
	struct ev *b = add(0, K_BOOT);
	done(b);
	if (kinds & (1u << K_PLOAM | 1u << K_ALARM | 1u << K_LINK | 1u << K_OPTIC)) read_ngd(since_t);
	if (kinds & (1u << K_MIB_RESET | 1u << K_MIB_UPLOAD | 1u << K_REFUSED)) read_recording();
	if (kinds & (1u << K_OMCID)) read_omcid(up);
	if (kinds & (1u << K_AGENT)) read_agent(up, boot8);
	qsort(g_ev, g_nev, sizeof g_ev[0], cmp_ev);
	for (u32 i = 0; i < g_nev; i++) g_ev[i].k = (i && g_ev[i - 1].t == g_ev[i].t) ? g_ev[i - 1].k + 1 : 0;
}

/* the sources' identity: a change of any re-reads them (the long-poll) */
static u64 sources_sig(void)
{
	static const char *const f[] = { AG_D_EVENTS, AG_OMCI_LOG, AG_D_OMCID, AG_HISTORY, AG_HISTORY1, AG_OPEN };
	u64 h = 1469598103934665603ULL;
	for (u32 i = 0; i < ARRAY_LEN(f); i++) {
		struct stat st;
		u64 v = stat(ag_p(f[i]), &st) ? 0 : ((u64)st.st_mtim.tv_sec * 1000000000ULL + (u64)st.st_mtim.tv_nsec) ^ (u64)st.st_size ^
			((u64)st.st_ino << 20);
		h = (h ^ v) * 1099511628211ULL;
	}
	return h;
}

static bool parse_cursor(const char *c, char *boot8, u64 *t, u32 *k)
{
	/* "0" = from the start of this boot */
	if (str_eq(c, "0")) { boot8[0] = 0; *t = 0; *k = 0; return true; }
	const char *d1 = strchr(c, '.'), *d2 = d1 ? strchr(d1 + 1, '.') : NULL;
	char tb[24], kb[12];
	if (!d1 || !d2 || d1 - c != 8 || (size_t)(d2 - d1 - 1) >= sizeof tb || strlen(d2 + 1) >= sizeof kb) return false;
	memcpy(boot8, c, 8);
	boot8[8] = 0;
	memcpy(tb, d1 + 1, (size_t)(d2 - d1 - 1));
	tb[d2 - d1 - 1] = 0;
	strlcpy(kb, d2 + 1, sizeof kb);
	u64 tv;
	u32 kv;
	if (parse_u64_full(tb, 10, &tv) || parse_u32_full(kb, 10, &kv)) return false;
	*t = tv;
	*k = kv;
	return true;
}

int ag_events(int argc, char **argv)
{
	struct ag_args pa;
	int pr = ag_parse(argc, argv, &pa);
	if (pr) return pr;
	bool json = pa.json;
	u32 wait = ag_u32(&pa, "--wait", 0), max = ag_u32(&pa, "--max", 200), kinds = 0;
	const char *since = ag_str(&pa, "--since") ? ag_str(&pa, "--since") : "0", *kl = ag_str(&pa, "--kinds");
	if (pa.npos) return ag_fail(AG_USAGE, json, "usage", "events: unknown argument %s", pa.pos[0]);
	if (kl) {
		char b[256];
		strlcpy(b, kl, sizeof b);
		for (char *save = NULL, *t = strtok_r(b, ",", &save); t; t = strtok_r(NULL, ",", &save)) {
			u32 k;
			for (k = 0; k < K_N && !str_eq(t, KIND[k]); k++) {}
			if (k == K_N) return ag_fail(AG_USAGE, json, "usage", "unknown event kind '%s' (boot ploam alarm link optic "
						     "mib_reset mib_upload refused omcid_start agent)", t);
			kinds |= 1u << k;
		}
	}
	if (!kinds) kinds = (1u << K_N) - 1u;
	char cboot[16], boot[48];
	u64 ct = 0;
	u32 ck = 0;
	if (!parse_cursor(since, cboot, &ct, &ck))
		return ag_fail(AG_USAGE, json, "usage", "--since takes 0 or a cursor this verb returned, not %s", since);
	ag_boot_id(boot, sizeof boot);
	boot[8] = 0;
	bool boot_changed = cboot[0] && strncmp(cboot, boot, 8);
	if (boot_changed || !cboot[0]) { ct = 0; ck = 0; }
	bool from_start = !cboot[0] || boot_changed;
	u64 deadline = mono_ms() + (u64)wait * 1000u, sig = 0;
	u32 first = 0;
	for (;;) {
		u64 s2 = sources_sig();
		if (s2 != sig) {
			sig = s2;
			collect(from_start ? 0 : ct, ag_uptime_ms(), boot, (1u << K_N) - 1u);   /* every source: a rank (the cursor's k) counts the same set whatever --kinds says */
			for (first = 0; first < g_nev; first++) {
				struct ev *e = &g_ev[first];
				if (!(kinds & (1u << e->kind))) continue;
				if (from_start || e->t > ct || (e->t == ct && e->k > ck)) break;
			}
			/* (kinds filter applied below too: `first` is the first candidate) */
			bool any = false;
			for (u32 i = first; i < g_nev && !any; i++) any = (kinds & (1u << g_ev[i].kind)) != 0;
			if (any || mono_ms() >= deadline) break;
		} else if (mono_ms() >= deadline) break;
		mono_sleep_ms(500);
	}
	static char ob[400 * 1024];
	strbuf sb;
	sb_init(&sb, ob, sizeof ob);
	u32 n = 0, i;
	u64 lt = from_start ? 0 : ct;
	u32 lk = from_start ? 0 : ck;
	bool more = false, have_last = !from_start;
	ag_json_head(&sb, true, "events");
	sb_puts(&sb, ",\"boot\":");
	omng_json_str(&sb, boot);
	sb_printf(&sb, ",\"boot_changed\":%s,\"lost\":[%s],\"events\":[", boot_changed ? "true" : "false", g_lost);
	for (i = first; i < g_nev; i++) {
		struct ev *e = &g_ev[i];
		if (!(kinds & (1u << e->kind))) continue;
		if (n == max) { more = true; break; }
		if (n) sb_putc(&sb, ',');
		sb_printf(&sb, "\n{\"t_ms\":%llu,\"kind\":\"%s\"", (unsigned long long)e->t, KIND[e->kind]);
		sb_putn(&sb, g_extra + e->off, e->len);
		if (e->count) sb_printf(&sb, ",\"count\":%u", e->count);
		sb_putc(&sb, '}');
		lt = e->t;
		lk = e->k;
		have_last = true;
		n++;
	}
	sb_puts(&sb, "],\"cursor\":");
	char cur[64];
	if (have_last) snprintf(cur, sizeof cur, "%.8s.%llu.%u", boot, (unsigned long long)lt, lk);
	else strlcpy(cur, "0", sizeof cur);
	omng_json_str(&sb, cur);
	sb_printf(&sb, ",\"more\":%s,\"count\":%u}\n", more ? "true" : "false", n);
	if (!sb_ok(&sb)) return ag_fail(AG_REFUSED, json, "internal", "the events do not fit the answer buffer (use --max)");
	if (json) return ag_out(&sb);
	static char hb[400 * 1024];
	strbuf h;
	sb_init(&h, hb, sizeof hb);
	struct jv d = jv_at(sb.buf, sb.buf + sb.len), arr, e;
	struct jit it;
	if (boot_changed) sb_puts(&h, "# the cursor is from another boot: this boot's events from its start\n");
	if (g_lost[0]) sb_printf(&h, "# lost (a ring dropped entries newer than the cursor): %s\n", g_lost);
	if (jv_get(d, "events", &arr) && jit_start(arr, &it))
		while (jit_next(&it, NULL, &e)) {
			sb_putn(&h, e.p, e.n);
			sb_putc(&h, '\n');
		}
	sb_printf(&h, "# cursor %s%s\n", cur, more ? " (more: call again with --since it)" : "");
	return ag_out(&h);
}

/* ---------------------------------------------------------------------------------------------------------------- trace */
int ag_trace(int argc, char **argv)
{
	struct ag_args pa;
	int pr = ag_parse(argc, argv, &pa);
	if (pr) return pr;
	bool json = pa.json, since_set = ag_flag(&pa, "--since");
	u32 since = ag_u32(&pa, "--since", 0), last = ag_u32(&pa, "--last", 0), wait = ag_u32(&pa, "--wait", 0);
	if (pa.npos) return ag_fail(AG_USAGE, json, "usage", "trace: unknown argument %s", pa.pos[0]);
	if (!since_set && !last) last = 50;
	u64 deadline = mono_ms() + (u64)wait * 1000u;
	struct rec_map m;
	struct trc_src src;
	struct trc_info inf;
	int r;
	for (;;) {
		r = rec_open(&m, &src, &inf);
		if (r) {
			if (mono_ms() >= deadline)
				return ag_fail(AG_NOTHING, json, "no-recording", "no OMCI recording to read (%s): is omcid running, and is "
					       "gpon.onu.omci_record on?", AG_OMCI_LOG);
		} else {
			trc_select(&src, since_set, since, last);
			if (src.hi > src.lo || mono_ms() >= deadline) break;
			rec_close(&m);
		}
		mono_sleep_ms(500);
	}
	static char ob[1024 * 1024];
	strbuf sb;
	sb_init(&sb, ob, sizeof ob);
	u32 next = since;
	if (json) {
		ag_json_head(&sb, true, "trace");
		sb_printf(&sb, ",\"recording\":{\"enabled\":%s,\"written\":%u,\"held\":%u},\"records\":[", inf.enabled ? "true" : "false",
			  inf.head, inf.held);
	}
	for (u32 i = src.lo; i < src.hi; i++) {
		trc_get(&src, i, &g_rec);
		if (json) {
			if (i > src.lo) sb_putc(&sb, ',');
			sb_putc(&sb, '\n');
			trc_json(&sb, &g_rec);
		} else trc_text(&sb, &g_rec);
		if (g_rec.seq > next) next = g_rec.seq;
		if (sb.len > sizeof ob - 64 * 1024) {
			/* the answer is bounded: the caller continues with --since next_seq */
			break;
		}
	}
	rec_close(&m);
	if (json) sb_printf(&sb, "],\"next_seq\":%u}\n", next);
	else sb_printf(&sb, "# next: omng agent trace --since %u%s\n", next, inf.enabled ? "" : " (the recording is off)");
	return ag_out(&sb);
}
