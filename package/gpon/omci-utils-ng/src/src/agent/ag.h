/* SPDX-License-Identifier: GPL-2.0-only */
/* ag.h — `omng agent`, the agent API (TASKS #669; design port_scoping/a4_specs/W947_agent_api_design.md, §8 its decisions).
 *
 * ONE implementation, two doors: this applet is what an agent runs over ssh, and rpcd's `omci.agent` object (src/agent/rpcd/
 * omci.agent) runs it with `--json` for an agent on HTTP. The read verbs, the guide, the revert timer and the boot step are C
 * (this applet: one static process per call, no ucode); the write verbs are ucode (/usr/share/omci-ng/agent/agent.uc, package
 * omci-utils-ng-assist) because they act through the Connection assistant's own rails (fixes.uc: the uci transaction and its
 * config.change event, the lock, the attempt ledger).
 *
 *   ag_json.c    a small JSON reader (a value by dotted path, array / object iteration, string unescape)
 *   agent.c      the parser over the verb table (ag_verbs.h, generated), help, status, history, report, the write verbs' exec,
 *                fingerprint, boot (step A), --argv-file
 *   ag_state.c   state (one snapshot from the status documents) and get (the targets)
 *   ag_events.c  events (one merged timeline, a cursor, the long-poll) and trace (the OMCI recording)
 *   ag_timer.c   the revert timer (procd instance omci_agent/timer, only while an experiment is open)
 *
 * ROOT: every path below is read under $OMNG_AGENT_ROOT when it is set (the tests' sandbox; empty on the unit). */
#ifndef AG_H
#define AG_H

#include "base/base.h"
#include "str/str.h"
#include "../common/omng_paths.h"

#define AG_VERSION "omci-utils-ng agent 1"

/* exit codes (W947 §3.0; cli_convention: every non-zero code says why on stderr) */
enum {
	AG_OK = 0,           /* done (also unchanged, dry run) */
	AG_USAGE = 2,        /* unknown verb / option, a malformed target */
	AG_NEED_ACK = 3,     /* needs --i-understand or --accept-one-way=DOOR; nothing was written */
	AG_BUSY = 4,         /* another action holds the lock */
	AG_OFF = 5,          /* the agent API is switched off */
	AG_REFUSED = 6,      /* refused by a checker, or failed; nothing left half-done */
	AG_NOTHING = 7,      /* nothing to act on */
	AG_RUNNING = 8       /* still running (the HTTP door only): it goes on to its end, its outcome in status / history; never repeat it */
};

/* the files (relative to the root) */
#define AG_CONF_PKG     "omci_agent"
#define AG_DIR          "/etc/omci-ng/agent"
#define AG_OPEN         AG_DIR "/open.json"
#define AG_HISTORY      AG_DIR "/history.jsonl"
#define AG_HISTORY1     AG_DIR "/history.1.jsonl"
#define AG_OLD_DIR      AG_DIR "/old"
#define AG_FOREIGN_DIR  AG_DIR "/foreign"
#define AG_RUN_DIR      "/var/run/omci-ng"
#define AG_DOC          AG_RUN_DIR "/agent.json"
#define AG_BEAT         AG_RUN_DIR "/agent.beat"
#define AG_BOOT_DONE    AG_RUN_DIR "/agent.booted"     /* the boot step ran for this boot (its boot id) */
#define AG_SHARE        "/usr/share/omci-ng/agent"
#define AG_GUIDE        AG_SHARE "/GUIDE.md"
#define AG_UCODE_PROG   AG_SHARE "/agent.uc"
#define AG_UCODE_BIN    "/usr/bin/ucode"
#define AG_RPCD_PLUGIN  "/usr/share/rpcd/ucode/omci.agent"
#define AG_ASSIST_STATE "/etc/omci-ng/assistant.state"
#define AG_INIT         "/etc/init.d/omci_agent"
#define AG_UID_DOOR     "/sys/kernel/debug/spi-falcon/flash_health/unique_id"
#define AG_LOGGER_GUIDE "/usr/share/pon_watch/README.md"
#define AG_REPORT       "/tmp/pon_report.tgz"
/* the HTTP door's own login (ag_auth.c, W1007): the token file (0600; never under /etc/omci-ng — backups carry that — nor
 * /var/run/omci-ng — the logger reads that), the rpcd login section, its user, its ACL group (rpcd/omci-agent.json) */
#define AG_TOKEN        "/etc/omci_agent.token"
#define AG_LOGIN_SEC    "omci_agent"
#define AG_LOGIN_USER   "omci-agent"
#define AG_LOGIN_ACL    "omci-agent-token"
#define AG_UBUS         "/bin/ubus"
/* the idle switch-off (omci_agent.main.idle_off seconds, 0 = never): its deadline on the uptime clock, ms (RAM) */
#define AG_IDLE         AG_RUN_DIR "/agent.idle"
#define AG_IDLE_OFF_DEF 86400u
#define AG_IDLE_TICK_MS 2000u

/* the documents state / events read */
#define AG_D_MONITOR    AG_RUN_DIR "/monitor.json"
#define AG_D_EVENTS     AG_RUN_DIR "/events.json"
#define AG_D_OMCID      AG_RUN_DIR "/omcid.json"
#define AG_D_STATS      AG_RUN_DIR "/omci_stats.json"
#define AG_D_SVCMAP     AG_RUN_DIR "/service_map.json"  /* TASKS #672: omcid's Service Map (STATUS_SCHEMA §39) */
#define AG_D_NGD        AG_RUN_DIR "/ngd.json"
#define AG_D_LIVE       AG_RUN_DIR "/live_now.json"
#define AG_D_BOOT       AG_RUN_DIR "/boot.json"
#define AG_D_PONWATCH   "/var/run/pon_watch.json"
#define AG_OMCI_LOG     AG_RUN_DIR "/omci.log"

/* ---- ag_json.c: a JSON value is a span of the document's text ---- */
struct jv { const char *p; u32 n; };
/* the span of the value starting at p (whitespace skipped first); n 0 = not a value */
struct jv jv_at(const char *p, const char *end);
/* the value at a dotted path ("omcid.mib_state.gen", an array index as a number: "timeline.0.state"); false when absent */
bool jv_get(struct jv doc, const char *path, struct jv *out);
bool jv_is_null(struct jv v);
bool jv_is(struct jv v, char c);                 /* the value's first byte: '{' '[' '"' 't' 'f' 'n' or a digit / '-' */
/* a string value unescaped into out (\uXXXX below 0x100 = that byte; above, UTF-8); false when not a string or too long */
bool jv_str(struct jv v, char *out, u32 cap);
bool jv_s64(struct jv v, s64 *x);                /* an integer (a fraction is cut) */
bool jv_bool(struct jv v, bool *b);
/* iteration over an array's elements or an object's members (key: the key's string span, quotes included) */
struct jit { const char *p, *end; bool obj, first; };
bool jit_start(struct jv v, struct jit *it);
bool jit_next(struct jit *it, struct jv *key, struct jv *val);
u32 jv_count(struct jv arr);
/* convenience: a value at path of doc as s64 / string / bool, with a default */
s64 jv_get_s64(struct jv doc, const char *path, s64 def);
bool jv_get_str(struct jv doc, const char *path, char *out, u32 cap);
/* append a value's raw text (it is JSON already) */
void jv_put(strbuf *sb, struct jv v);
/* a whole file of ANY size up to AG_JV_FILE_MAX as a document, into a heap buffer that grows (b: the caller's, one per reader —
 * a later read through the same b moves the earlier document); n 0 when unreadable / empty / larger. THE document reader of the
 * applet (the journal and every status document): a fixed buffer read a larger file as none at all (W1032 F12 — the timer
 * stopped, the boot step moved a journal aside as not JSON; W1042 F5 — get doc:mib answered exists false) */
#define AG_JV_FILE_MAX (1024u * 1024u)
struct ag_fbuf { char *p; u32 cap; };
struct jv jv_file_grow(const char *path, struct ag_fbuf *b);
/* the same read, its text in b->p (NUL-terminated): the length, or -errno — -ENOENT absent, -EFBIG over AG_JV_FILE_MAX, any other
 * an error. A reader that answers "absent" does so on -ENOENT only (W1042 F5: get doc:mib read a 150 KB document as absent) */
long ag_read_grow(const char *path, struct ag_fbuf *b);

/* ---- ag_fwlive.c: "reachable from" off the LIVE firewall (W1037): r = the configuration model (omng_fw_reach_read) whose
 * port verdicts and zones are replaced by the kernel ruleset's (nft -j list ruleset); 0, or -errno when the ruleset cannot be
 * read (r untouched); *loaded = an input filter exists in the kernel */
struct omng_fw_reach;
int ag_fw_live(struct omng_fw_reach *r, bool *loaded);

/* ---- agent.c: shared helpers ---- */
const char *ag_root(void);
/* the U-Boot env read WHOLE into buf: its length, < 0 when the read failed (UNKNOWN, never "absent": W1032 F4) */
long ag_env_read(char *buf, u32 cap);
/* NAME's value in that text (its line cut in place); NULL = absent */
char *ag_env_value(char *env, const char *name);
/* root + rel into out (a static ring of buffers: valid until 8 more calls) */
const char *ag_p(const char *rel);
bool ag_enabled(void);                           /* omci_agent.main.enabled == '1' */
u32 ag_conf_u32(const char *opt, u32 def);       /* omci_agent.main.<opt> as a number */
bool ag_conf_str(const char *opt, char *out, u32 cap);   /* omci_agent.main.<opt> as text; false when unset */
void ag_conf_reload(void);                       /* forget the loaded omci_agent (a long-running verb re-reads it) */
u64 ag_uptime_ms(void);                          /* the root's /proc/uptime (tests pin it) or CLOCK_MONOTONIC */
void ag_boot_id(char *out, u32 cap);             /* /proc/sys/kernel/random/boot_id, "" when unreadable */
bool ag_pid_alive(s64 pid);
s64 ag_pid_of(const char *comm);                 /* the first process whose /proc/<pid>/comm is comm, 0 = none */
void ag_beat(void);                              /* touch agent.beat (every call: the heartbeat) */
int ag_out(strbuf *sb);                          /* write sb to stdout; 0, or 3 (and says why) */
int ag_fail(int rc, bool json, const char *code, const char *fmt, ...) ATTR_PRINTF(4, 5);
void ag_json_head(strbuf *sb, bool ok, const char *code);   /* {"ok":…,"code":… (the caller closes the object) */
/* the read-effect list (a getter that changes state when read): true with *why for a /proc/driver/onu name or a driver verb */
bool ag_read_clears_proc(const char *name, const char **why);
bool ag_read_clears_verb(const char *verb, const char *const *args, u32 nargs, const char **why);

/* ---- agent.c: the words of a call, parsed over the verb's option table (ag_verbs.h, generated from ref/agent_ref.in) ---- */
struct ag_verb;
struct ag_args {
	const struct ag_verb *v;
	bool json;                       /* --json anywhere in the words */
	bool set[16];                    /* per option of the verb's table, in its order */
	const char *val[16];
	u32 num[16];
	u32 npos;
	const char *pos[64];             /* the words that are no option, in order */
};
/* argv[0] = the verb: 0, or the exit code (the refusal already printed: unknown option, missing or out-of-range value) */
int ag_parse(int argc, char **argv, struct ag_args *a);
bool ag_flag(const struct ag_args *a, const char *name);
u32 ag_u32(const struct ag_args *a, const char *name, u32 def);
const char *ag_str(const struct ag_args *a, const char *name);   /* NULL = not given */

/* ---- the verbs ---- */
int ag_state(int argc, char **argv);
int ag_get(int argc, char **argv);
int ag_events(int argc, char **argv);
int ag_trace(int argc, char **argv);
int ag_timer(int argc, char **argv);
int ag_auth(int argc, char **argv);              /* ag_auth.c: the HTTP login follows the switch (system) */
int ag_idle(int argc, char **argv);              /* ag_auth.c: the idle switch-off (system) */
int ag_inspect(int argc, char **argv);           /* ag_inspect.c: one read-only program of the inspect topic */
int ag_issue(int argc, char **argv);             /* ag_issue.c: a bug report / feature request drafted from the module */
/* agent.c: agent.uc and the ucode interpreter that runs it (OMNG_AGENT_LIB / OMNG_AGENT_UCODE: the tests' copies) */
void ag_ucode_paths(char *prog, u32 pcap, char *bin, u32 bcap);
bool ag_login_ready(void);                       /* the token file and rpcd's login section agree */
bool ag_token_read(char *tok, u32 tcap, char *hash, u32 hcap);
s64 ag_idle_deadline_ms(void);                   /* the idle switch-off's moment (uptime ms), -1 = not counting */
/* agent.c, shared with ag_issue.c: ask the logger to pack now and wait up to wait_s for it. 0 (and *fresh), or the rc already
 * printed through ag_fail (logger off: AG_NOTHING, a signal refused / no report: AG_REFUSED); *pw = pon_watch.json's text */
int ag_pack_now(u32 wait_s, bool json, bool *fresh, struct jv *pw);
/* ag_state.c: /etc/peterpon_release's KEY value ("" when absent) · a UCI value under the root: 0, or -errno */
void ag_release_value(const char *key, char *out, u32 cap);
int ag_uci_value(const char *pkg, const char *sec, const char *opt, char *out, u32 cap);

#endif
