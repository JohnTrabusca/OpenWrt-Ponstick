/* SPDX-License-Identifier: GPL-2.0-only */
/* ocal_server.c — OUR lib_cli-free pipe SERVER (SPEC_PIPES §1.1-§1.2, the libcli tPipe_N loop re-derived).
 *
 * lib_cli's cli_pipe_init(core, n=3, "ocal") creates /tmp/pipe (mkdir 0777) and, per pipe i, the four FIFOs
 * ocal_i_{cmd,ack,event,dump} (mkfifo 0777, EEXIST accepted, no unlink/type-check), and starts a thread tPipe_i.
 * We reproduce exactly that with one pthread per pipe (musl); the event/dump FIFOs are created (a nobody-reads PUSH
 * channel in stock) but never written here. Each tPipe loop (SPEC_PIPES §1.2):
 *     open(cmd, O_RDONLY)  [blocking: waits for a writer]
 *     memset(buf,0,64000); read to EOF (all writers closed) or 64000 B
 *     close(cmd)
 *     open(ack, O_WRONLY)  [blocking: waits for a reader]
 *     for each '\n' line: dispatch the command; write its reply to ack
 *     close(ack)  -> the reader sees EOF = end of reply
 * SIGTERM/SIGINT terminate the process (default disposition), rc 143/130 — exactly as the vendor ocal exits (its
 * cli_dummy_if_start blocks forever and is killed; measured rc 143). No graceful thread shutdown is needed or faithful.
 */
#include "ocal.h"
#include "str/str.h"
#include "io/io.h"
#include "mono/mono.h"
#include "slog/slog.h"
#include "gpon/gpon.h"
#include <string.h>
#include <stdio.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#ifndef OCAL_NO_PTHREAD
#include <pthread.h>
#endif

#define OC_PIPE_DIR "/tmp/pipe"
#define OC_REQ_MAX 64000u          /* lib_cli's memset(buf,0,64000) request buffer */

struct oc_pipe { int fd; int num; const char *name; };

static void mkfifos(const char *name, int num)
{
	char path[128];
	static const char *const sfx[] = { "cmd", "ack", "event", "dump" };
	for (int i = 0; i < 4; i++) {
		snprintf(path, sizeof path, OC_PIPE_DIR "/%s_%d_%s", name, num, sfx[i]);
		int r = mkfifo(path, 0777);
		if (r < 0) r = -errno;
		(void)r;                   /* EEXIST and every other error are accepted silently, as IFXOS_PipeCreate */
	}
}

/* one tPipe_N loop. No heap (the tools' no-heap convention): each pipe owns its 64 KiB request + 16 KiB reply buffer in .bss. */
static char g_req[3][OC_REQ_MAX];
static char g_reply[3][GPON_CLI_BUF];

/* W1038 (R4 #8): pipes 1..n-1 run on threads of their own; inside the supervisor (a to_log module thread starts them) each logs
 * like pipe 0 — under the module's tag, its console as log lines (slog_thread) — where until W1038 their console went to C stdio
 * (omci_ngd's stdout) and the same command logged differently by pipe. Outside it (the vendor-shaped sandbox) stdio as before. */
static struct slog_thread pipe_log[3];

static void *pipe_thread(void *arg)
{
	struct oc_pipe *pp = arg;
	if (pp->num > 0 && pipe_log[pp->num].tag) slog_thread(&pipe_log[pp->num]);
	char cmdpath[128], ackpath[128];
	snprintf(cmdpath, sizeof cmdpath, OC_PIPE_DIR "/%s_%d_cmd", pp->name, pp->num);
	snprintf(ackpath, sizeof ackpath, OC_PIPE_DIR "/%s_%d_ack", pp->name, pp->num);

	char *buf = g_req[pp->num];
	char *reply = g_reply[pp->num];

	for (;;) {
		int c = open(cmdpath, O_RDONLY | O_CLOEXEC);          /* blocking: waits for a writer */
		if (c < 0) { mono_sleep_ms(50); continue; }
		memset(buf, 0, OC_REQ_MAX);
		u32 off = 0;
		for (;;) {
			long n = read(c, buf + off, OC_REQ_MAX - 1 - off);
			if (n < 0) n = -errno;
			if (n <= 0) break;                          /* EOF (all writers closed) or error */
			off += (u32)n;
			if (off >= OC_REQ_MAX - 1) break;
		}
		close(c);
		if (off == 0) { mono_sleep_ms(50); continue; }        /* no data: reopen (matches n<1 -> sleep 50) */

		strbuf out;
		sb_init(&out, reply, GPON_CLI_BUF);
		oc_dispatch(pp->fd, buf, &out);

		int a = open(ackpath, O_WRONLY | O_CLOEXEC);          /* blocking: waits for a reader */
		if (a < 0) continue;
		io_write_all(a, out.buf, out.len);
		close(a);
	}
	return 0;
}

int oc_server_run(int optic_fd, const char *name, int npipes)
{
	mkdir(OC_PIPE_DIR, 0777);                             /* IFXOS_PipeCreate: mkdir 040777, EEXIST ok */
	if (npipes < 1) npipes = 1;
	if (npipes > 3) npipes = 3;
	static struct oc_pipe pipes[3];
	for (int i = 0; i < npipes; i++) {
		mkfifos(name, i);
		pipes[i].fd = optic_fd;
		pipes[i].num = i;
		pipes[i].name = name;
	}
#ifndef OCAL_NO_PTHREAD
	/* pipe 0 runs on THIS thread (so the process has a running thread even if pthread_create were to fail);
	 * pipes 1..n-1 each get their own thread. */
	pthread_t th[3];
	bool logs = slog_console_logs();                       /* this (pipe 0's) thread: the module's, inside the supervisor */
	for (int i = 1; i < npipes; i++) {
		if (logs) {
			pipe_log[i].tag = name;                     /* "ocal": the server's name is the module's (omci_ngd.c mods[]) */
			pipe_log[i].to_log = true;
		}
		pthread_create(&th[i], 0, pipe_thread, &pipes[i]);
	}
	pipe_thread(&pipes[0]);
#else
	pipe_thread(&pipes[0]);     /* single-pipe diagnostic build (no pthread): serve ocal_0 only */
#endif
	return 0;                                                /* not reached (pipe_thread loops forever) */
}
