/* SPDX-License-Identifier: GPL-2.0-only */
/* ag_timer.c — `omng agent timer`: the revert timer (W947 §4.1-§4.2, §4.5).
 *
 * WHERE IT RUNS: procd's instance omci_agent/timer (/etc/init.d/omci_agent), started by the write path once the experiment's
 * journal is on flash and by the boot (S12) when an announced reboot kept one; it exists only while an experiment is open (no
 * resident cost otherwise). It depends on NOTHING the experiment may break: no ubus, no network, no omcid, no omci_ngd, no
 * monitor — it reads the journal (flash), /proc, the driver's PLOAM state (one ioctl on its own handle; the monitor's document
 * only when the driver cannot be opened) and omcid's own document, once a second.
 *
 * WHAT REVERTS (the FIRST of; thresholds here, one place):
 *   deadline        the experiment's revert time (unless confirmed; --keep-if-held: a `held` / `better` verdict keeps it)
 *   omcid           omcid not running for AG_OMCID_DOWN_S while it ran at the apply, or AG_OMCID_RESTARTS new omcid processes
 *   o5              the line was in O5 at the apply, left it, and was not back within AG_O5_GRACE_S
 *   reset-loop      AG_RESETS_LOOP or more OLT MIB resets within AG_RESETS_WINDOW_S, counted from the first O5 after the apply
 *                   (the change's own re-registration brings one reset: that is not a loop)
 *   heartbeat       --heartbeat S: no `omng agent` call for S seconds (the agent lost the module), on the monotonic clock
 * The revert itself is agent.uc's `close revert timer --why <reason>` (a child; argv, no shell — the closer is WHO runs it: no
 * `omng agent` verb and no rpcd method reaches `close`, W1024), retried 3 times (10, 30, 60 s) — then left `revert-failed` for the
 * boot step. A close that finds the lock held (busy: a `run` holds it for its whole command, a join or a person's revert for theirs)
 * is retried every 5 s and is no failure. The journal states watched: trial, and a write's applying / reverting (load). The
 * verdict (worse / held / better / pending) is written every 10 s to /var/run/omci-ng/agent.verdict (RAM: never a flash write per
 * tick). */
#define _GNU_SOURCE
#include "ag.h"
#include "io/io.h"
#include "mono/mono.h"
#include "proc/proc.h"
#include "slog/slog.h"
#include "gpon/gpon.h"
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>

#define AG_OMCID_DOWN_S     30u
#define AG_OMCID_RESTARTS   3u
#define AG_O5_GRACE_S       60u
#define AG_RESETS_LOOP      3u
#define AG_RESETS_WINDOW_S  600u
#define AG_SETTLE_S         60u        /* held: O5 throughout and no OLT MIB reset after the first O5 + this */
#define AG_BETTER_S         120u       /* better: not in O5 at the apply, in O5 now for this long */
#define AG_TICK_MS          1000u

struct tstate {
	char id[24], boot[48];
	s64 deadline, applied;
	bool keep_if_held, was_o5, omcid_was;
	u32 heartbeat_s;
	s64 omcid_pid;              /* the omcid process seen last (0 none) */
	u32 restarts;
	u64 omcid_gone_ms;          /* when omcid was first seen not running (0 = running) */
	u64 o5_lost_ms;             /* when the line left O5 (0 = in O5, or never was) */
	u64 window_ms;              /* the reset window's start: the first O5 after the apply (0 = not yet) */
	bool left_o5;
	u64 o5_since_ms;
	s64 resets_pid, resets_last;
	u64 reset_t[16];
	u32 nreset;
	struct timespec beat_seen;  /* the heartbeat file's mtime last seen (a CHANGE marks an agent call: compared for equality) */
	bool beat_have;
	u64 beat_ms;                /* when that change was seen, on the monotonic clock (W1032 F14) */
	const char *verdict;
};

static bool beat_mtime(struct timespec *ts)
{
	struct stat st;
	if (stat(ag_p(AG_BEAT), &st)) return false;
	*ts = st.st_mtim;
	return true;
}

static struct ag_fbuf g_j;

static int g_onu_fd = -2;

/* the PLOAM state: the driver (own handle), else the monitor's document; -1 unknown */
static int ploam_now(void)
{
	if (!ag_root()[0]) {
		if (g_onu_fd == -2) g_onu_fd = gpon_open(GPON_ONU);
		if (g_onu_fd >= 0) {
			struct gpon_ploam_state st;
			if (gpon_onu_ploam_state(g_onu_fd, &st) == 0 && st.curr_state <= 7) return (int)st.curr_state;
		}
	}
	static struct ag_fbuf b;
	struct jv d = jv_file_grow(ag_p(AG_D_MONITOR), &b);
	if (!d.n || !ag_pid_alive(jv_get_s64(d, "pid", 0))) return -1;
	s64 s = jv_get_s64(d, "monitor.ploam.state", -1);
	return s >= 0 && s <= 7 ? (int)s : -1;
}

/* omcid's OLT MIB resets, from ITS document (only when the document is the running omcid's) */
static s64 resets_now(s64 pid)
{
	static struct ag_fbuf b;
	struct jv d = jv_file_grow(ag_p(AG_D_OMCID), &b);
	if (!d.n || jv_get_s64(d, "pid", 0) != pid) return -1;
	return jv_get_s64(d, "omcid.mib_state.resets.olt", -1);
}

/* the open experiment, while it is one this timer watches: `trial`, and the two states a write passes through while it holds
 * the lock — `applying` (a --join adding changes) and `reverting` (a revert under way). W1032 F6: a join's `applying` read as
 * "closed" stopped the timer, and a join that then failed left the trial with no timer at all. A close the timer runs meanwhile
 * waits for the lock (busy); a revert is idempotent in either state. */
static bool load(struct tstate *t)
{
	struct jv d = jv_file_grow(ag_p(AG_OPEN), &g_j);
	char state[24];
	if (!d.n || !jv_get_str(d, "state", state, sizeof state) ||
	    !(str_eq(state, "trial") || str_eq(state, "applying") || str_eq(state, "reverting"))) return false;
	jv_get_str(d, "id", t->id, sizeof t->id);
	jv_get_str(d, "boot", t->boot, sizeof t->boot);
	t->deadline = jv_get_s64(d, "deadline_up_ms", -1);
	t->applied = jv_get_s64(d, "applied_up_ms", 0);
	t->heartbeat_s = (u32)jv_get_s64(d, "heartbeat_s", 0);
	struct jv v;
	bool b = false;
	t->keep_if_held = jv_get(d, "keep_if_held", &v) && jv_bool(v, &b) && b;
	t->was_o5 = jv_get_s64(d, "before.ploam", -1) == 5;
	b = false;
	t->omcid_was = jv_get(d, "before.omcid_running", &v) && jv_bool(v, &b) && b;
	return true;
}

static void write_verdict(const char *v)
{
	(void)io_replace_file(ag_p(AG_RUN_DIR "/agent.verdict"), v, strlen(v), 0644);
}

/* run agent.uc's `close <action> timer [--why …]` (action revert | keep): its exit code, or -1. The timer executes agent.uc
 * itself: the closer `timer` is this process's, never a word an API caller can pass */
static int run_close(const char *action, const char *why)
{
	char prog[320], bin[320];
	ag_ucode_paths(prog, sizeof prog, bin, sizeof bin);
	const char *av[10] = { bin, prog, "close", action, "timer", NULL, NULL, NULL, NULL, NULL };
	if (why) { av[5] = "--why"; av[6] = why; }
	/* the environment: PATH, and the sandbox's variables when a test set them */
	static char envs[6][400];
	const char *envp[7];
	u32 k = 0;
	static const char *const pass[] = { "OMNG_AGENT_ROOT", "OMNG_AGENT_LIB", "OMNG_AGENT_UCODE", "OMNG_AGENT_SELF",
					    "OMCI_ASSIST_LIB" };
	snprintf(envs[k], sizeof envs[k], "PATH=%s", PROC_PATH);
	envp[k] = envs[k];
	k++;
	for (u32 i = 0; i < ARRAY_LEN(pass) && k < 6; i++) {
		const char *v = getenv(pass[i]);
		if (!v) continue;
		snprintf(envs[k], sizeof envs[k], "%s=%s", pass[i], v);
		envp[k] = envs[k];
		k++;
	}
	envp[k] = NULL;
	struct proc_io io = { PROC_NULL, PROC_NULL, PROC_INHERIT };
	int pid = proc_spawn(av, envp, &io, NULL);
	if (pid < 0) return -1;
	int st = proc_wait(pid, 180000);
	if (st < 0) return -1;
	return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}

/* THE PID FILE GOES WITH THE PROCESS (W1001 F10: a person's revert or confirm stops the instance — procd's SIGTERM — and the file
 * kept the dead pid). The path is made once at the start, so the handler only unlinks and exits (both async-signal-safe). */
static char g_pidfile[320];
static void on_term(int sig)
{
	(void)sig;
	(void)unlink(g_pidfile);
	_exit(0);
}

/* the experiment is closed: this instance is not needed any more (procd would otherwise respawn it). `stop timer`: THIS
 * instance only (rc.common's procd stop takes an instance name) — a bare `stop` would end the idle switch-off's instance too */
static void stop_instance(void)
{
	struct stat st;
	(void)unlink(ag_p(AG_RUN_DIR "/agent.timer.pid"));
	if (stat(ag_p(AG_INIT), &st)) return;
	const char *av[] = { ag_p(AG_INIT), "stop", "timer", NULL };
	struct proc_io io = { PROC_NULL, PROC_NULL, PROC_NULL };
	int pid = proc_spawn(av, NULL, &io, NULL);
	if (pid > 0) (void)proc_wait(pid, 15000);
}

/* one observation: the reason to revert now, or NULL */
static const char *observe(struct tstate *t, u64 now)
{
	s64 pid = ag_pid_of("omcid");
	if (pid <= 0) {
		if (!t->omcid_gone_ms) t->omcid_gone_ms = now ? now : 1;
	} else {
		t->omcid_gone_ms = 0;
		if (t->omcid_pid > 0 && pid != t->omcid_pid) t->restarts++;
		if (pid != t->omcid_pid) { t->resets_pid = pid; t->resets_last = resets_now(pid); }
		t->omcid_pid = pid;
	}
	int ploam = ploam_now();
	if (ploam == 5) {
		t->o5_lost_ms = 0;
		if (!t->o5_since_ms) t->o5_since_ms = now;
		/* the reset window opens at the first O5 after the apply (the line may re-register because of the change) */
		if (!t->window_ms) t->window_ms = now;
	} else if (ploam >= 0) {
		t->o5_since_ms = 0;
		if (t->was_o5 && !t->o5_lost_ms) { t->o5_lost_ms = now ? now : 1; t->left_o5 = true; }
	}
	/* OLT MIB resets: the increments of the running omcid's counter */
	if (pid > 0) {
		s64 r = resets_now(pid);
		if (r >= 0 && t->resets_last >= 0 && r > t->resets_last && t->window_ms) {
			for (s64 i = t->resets_last; i < r; i++) {
				if (t->nreset == ARRAY_LEN(t->reset_t)) {
					memmove(t->reset_t, t->reset_t + 1, sizeof t->reset_t - sizeof t->reset_t[0]);
					t->nreset--;
				}
				t->reset_t[t->nreset++] = now;
			}
		}
		if (r >= 0) t->resets_last = r;
	}
	if (t->omcid_was && t->omcid_gone_ms && now - t->omcid_gone_ms >= AG_OMCID_DOWN_S * 1000u)
		return "omcid has not been running for 30 seconds";
	if (t->restarts >= AG_OMCID_RESTARTS) return "omcid restarted 3 times since the change";
	if (t->was_o5 && t->o5_lost_ms && now - t->o5_lost_ms >= AG_O5_GRACE_S * 1000u)
		return "the line left O5 and was not back within 60 seconds";
	u32 inwin = 0;
	for (u32 i = 0; i < t->nreset; i++)
		if (now - t->reset_t[i] <= AG_RESETS_WINDOW_S * 1000u) inwin++;
	if (inwin >= AG_RESETS_LOOP) return "the operator reset the MIB 3 times within 10 minutes (a reset loop)";
	/* the heartbeat on the MONOTONIC clock (W1032 F14: the wall clock against the file's mtime — the first NTP step reverted a
	 * --heartbeat trial early): an agent call changes the file's mtime (compared for equality, as the idle switch-off does), the
	 * time of the change is taken from ag_uptime_ms */
	struct timespec bt;
	if (beat_mtime(&bt) && (!t->beat_have || bt.tv_sec != t->beat_seen.tv_sec || bt.tv_nsec != t->beat_seen.tv_nsec)) {
		t->beat_seen = bt;
		t->beat_have = true;
		t->beat_ms = now;
	}
	if (!t->beat_ms) t->beat_ms = now ? now : 1;
	if (t->heartbeat_s && now - t->beat_ms >= (u64)t->heartbeat_s * 1000u) return "the agent stopped calling (heartbeat)";
	/* the verdict while nothing is worse */
	if (t->was_o5) {
		bool settled = t->window_ms && now - t->window_ms >= AG_SETTLE_S * 1000u;
		u32 late = 0;
		for (u32 i = 0; i < t->nreset; i++)
			if (t->reset_t[i] > t->window_ms + AG_SETTLE_S * 1000u) late++;
		t->verdict = (ploam == 5 && settled && !late) ? "held" : "pending";
	} else {
		t->verdict = (ploam == 5 && t->o5_since_ms && now - t->o5_since_ms >= AG_BETTER_S * 1000u) ? "better" :
			     ploam < 0 ? "no-signal" : "pending";
	}
	return NULL;
}

int ag_timer(int argc, char **argv)
{
	(void)argc;
	(void)argv;
	slog_open("omng agent", 0, LOG_DAEMON);
	char pid[24], cur[48];
	snprintf(pid, sizeof pid, "%d\n", (int)getpid());
	(void)mkdir(ag_p(AG_RUN_DIR), 0755);
	strlcpy(g_pidfile, ag_p(AG_RUN_DIR "/agent.timer.pid"), sizeof g_pidfile);
	struct sigaction sa;
	memset(&sa, 0, sizeof sa);
	sa.sa_handler = on_term;
	sigemptyset(&sa.sa_mask);
	(void)sigaction(SIGTERM, &sa, NULL);
	(void)sigaction(SIGINT, &sa, NULL);
	(void)io_replace_file(g_pidfile, pid, strlen(pid), 0644);
	struct tstate t;
	memset(&t, 0, sizeof t);
	t.resets_last = -1;
	t.verdict = "pending";
	if (!load(&t)) {
		stop_instance();
		return 0;
	}
	ag_boot_id(cur, sizeof cur);
	if (!str_eq(cur, t.boot)) {
		/* the boot step owns an experiment of another boot (it rewrites the journal for this one when it keeps it) */
		slog(LOG_NOTICE, "agent: experiment %s belongs to an earlier boot; the boot step decides it", t.id);
		stop_instance();
		return 0;
	}
	u32 tick = 0, failures = 0;
	u64 retry_at = 0;
	const char *why = NULL;
	char last_v[24] = "";
	for (;;) {
		struct tstate fresh = t;
		if (!load(&fresh)) break;                               /* closed: confirmed, reverted, or another experiment */
		if (!str_eq(fresh.id, t.id)) {                          /* --join keeps the id; a new id = a new experiment */
			memset(&t, 0, sizeof t);
			t.resets_last = -1;
			t.verdict = "pending";
		}
		/* the journal's own fields may move (extend, join): keep the observations, take its settings */
		strlcpy(t.id, fresh.id, sizeof t.id);
		t.deadline = fresh.deadline;
		t.keep_if_held = fresh.keep_if_held;
		t.heartbeat_s = fresh.heartbeat_s;
		t.was_o5 = fresh.was_o5;
		t.omcid_was = fresh.omcid_was;
		u64 now = ag_uptime_ms();
		const char *w = observe(&t, now);
		if (w) why = w;
		if (tick++ % 10 == 0 || w) {
			const char *v = w ? "worse" : t.verdict;
			if (!str_eq(v, last_v)) { write_verdict(v); strlcpy(last_v, v, sizeof last_v); }
		}
		if (!why && t.deadline >= 0 && now >= (u64)t.deadline) {
			if (t.keep_if_held && (str_eq(t.verdict, "held") || str_eq(t.verdict, "better"))) {
				int rc = run_close("keep", NULL);
				if (rc == 0 || rc == AG_NOTHING) {
					slog(LOG_NOTICE, "agent: experiment %s kept at its deadline (verdict %s)", t.id, t.verdict);
					break;
				}
				if (rc == AG_BUSY) {                   /* (the lock is another write's: keep it at the next tick, as decided) */
					mono_sleep_ms(AG_TICK_MS);
					continue;
				}
			}
			why = "the trial's time ran out without a confirm";
		}
		if (why && now >= retry_at) {
			slog(LOG_NOTICE, "agent: reverting experiment %s: %s", t.id, why);
			int rc = run_close("revert", why);
			if (rc == 0 || rc == AG_NOTHING) break;
			if (rc == AG_BUSY) {
				/* another write holds the lock (a `run` holds it for its whole command): it releases it when it ends — waiting
				 * is no failed revert (W1032 F9) */
				retry_at = now + 5000u;
				mono_sleep_ms(AG_TICK_MS);
				continue;
			}
			failures++;
			slog(LOG_ERR, "agent: the revert of experiment %s failed (exit %d), attempt %u of 3", t.id, rc, failures);
			if (failures >= 3) {
				slog(LOG_ERR, "agent: experiment %s could not be reverted; the next boot reverts it before omcid starts", t.id);
				break;
			}
			static const u32 back[] = { 10, 30, 60 };
			retry_at = now + (u64)back[failures - 1] * 1000u;
		}
		mono_sleep_ms(AG_TICK_MS);
	}
	stop_instance();
	return 0;
}
