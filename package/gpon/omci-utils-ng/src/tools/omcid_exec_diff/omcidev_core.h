/* SPDX-License-Identifier: GPL-2.0-only */
/* omcidev_core.h - TEST ONLY: the fake GPON driver SHARED by both fronts of the omcid fidelity harness (TASKS #375):
 *
 *   omcidev.c       stock2's omcid (uClibc, dynamic): injected through DT_NEEDED, overrides open/close/ioctl/select.
 *   omcidev_wrap.c  OUR omcid (musl, calling musl's open/close/ioctl/poll directly since TASKS #608 (2) W833): linked into
 *                   a second build with -Wl,--wrap=open,close,ioctl,io_poll_one,poll.
 *
 * Both include this file, so the two daemons meet ONE device model and write ONE record grammar (/out/ioctl.log,
 * /out/omci_tx.log), and the runner (omcid_exec_diff.py) compares both streams with one code path.
 *
 * The includer defines, BEFORE the #include:
 *   UCOPY_IN(kdst, usrc, n)   copy n bytes FROM the caller's memory; 0, or -14 (EFAULT) when it cannot be read
 *   UCOPY_OUT(udst, ksrc, n)  copy n bytes TO the caller's memory;   0, or -14 when it cannot be written
 * (the 7.5.1 driver's copy_from_user/copy_to_user: their result is NEVER checked by the ioctl entry - a fault just
 * leaves the destination as it was. omcidev.c uses plain copies - stock2 always hands valid pointers -; omcidev_wrap.c
 * checks every address through a pipe, because OUR daemon may hand the driver a payload where the driver reads a header.)
 *
 * THE DRIVER MODEL - every arm cites the oracle (port_scoping/oracle_751/ko/mod_onu.ko, llvm-objdump-18 -d -r
 * --section=.text; the ioctl entry is the anonymous function at 0x4c1b0):
 *   - EVERY ioctl's arg is the 12-byte Lantiq exchange header {s32 error; u32 length; void *p_data}: copied in at
 *     0x4c268 (12 B from arg) and back out at 0x4c6d8 (12 B to arg) on every path that reaches 0x4c6c8.
 *   - FIO_ONU_EVENT_FIFO 0x400802c8 (type 2, nr 0xc8; 0x4c550..0x4c5d8): the FIFO is PER OPEN FILE (ctx+0x2d80, created
 *     by onu_event_enable_set 0x21054 only for a nonzero mask, 0x210bc). No FIFO, or an empty one: hdr.error = -1,
 *     hdr.length = 0, rc 0 (0x4c554/0x4c568 -> 0x4c5dc). Else the element {BE u32 id; BE u32 len; data[len]} is copied
 *     WHOLE to hdr.p_data - hdr.length is NOT checked, the copy result is NOT checked - and then consumed (onu_fifo_read
 *     0x4c5cc); hdr.length = element size, hdr.error = the FIFO overflow flag (0 here), rc 0. An OMCI frame is event 4:
 *     data = [BE u32 len][frame] with len = 4 + frame bytes (W622 sec 3.3).
 *     INFERENCE: OMCI events reach only an open file whose enable mask has bit 4 (event_add 0x21240 tests the per-file
 *     mask for event 12, 0x212b4; id 4 goes through the central queue 0x21338 first). Modelled per fd below.
 *   - FIO_ONU_EVENT_ENABLE_SET 0x800402c9 (nr 0xc9; 0x4c5ec..0x4c640): hdr.length must be 4, else rc -EINVAL (-22) at
 *     0x4c72c WITHOUT the header copy-back and WITHOUT IFXOS_MutexRelease - the per-file mutex (ctx+0x2970, taken by
 *     IFXOS_MutexGet = down(), drv_ifxos.ko 0x1968) stays held, so the next ioctl on that file blocks for ever
 *     (modelled: "WEDGED", then the call never returns). Length 4: 4 bytes from p_data -> onu_event_enable_set (its
 *     return value is discarded), the header goes back UNCHANGED (hdr.error is not written), rc 0.
 *   - the OMCI send FIO_GPE_OMCI_SEND 0x87c00424 and every other typed request (the table dispatcher 0x4bee0): the
 *     input is min(hdr.length, size_in) bytes from hdr.p_data into a PER-FILE kernel buffer that keeps the previous
 *     call's bytes (ctx+8) - a failed copy sends what the buffer held. The send record parses that buffer.
 *   - the CLI 0x200001ff / 0x2000c864: as tools/vendor_exec_diff/fakedev.c (answers from /fix/cli/<dev>.<verb>.txt).
 *   - typed requests otherwise as fakedev.c: the reply (fixture or zeros, IOC_SIZE bytes) is written to hdr.p_data only
 *     for a READ direction; hdr.error = 0 or /fix/force/<req>; hdr.length is left as the caller passed it.
 *     (the driver sets hdr.length = size_out or 0, 0x4c168/0x4c174 - NOT modelled: phase 1's verdicts were taken
 *     without it, and neither daemon is known to read it back on a typed call. LIMITATION.)
 */
#pragma GCC diagnostic ignored "-Wunused-function"   /* each front uses a subset of the helpers */
typedef unsigned int u32;
typedef long sl;
#define UPTR(v) ((void *)(unsigned long)(v))

static sl sc3(sl n, sl a, sl b, sl c)
{
	register sl v0 __asm__("$2") = n;
	register sl a0 __asm__("$4") = a;
	register sl a1 __asm__("$5") = b;
	register sl a2 __asm__("$6") = c;
	register sl a3 __asm__("$7");
	__asm__ volatile("syscall" : "+r"(v0), "=r"(a3) : "r"(a0), "r"(a1), "r"(a2)
			 : "$1", "$3", "$8", "$9", "$10", "$11", "$12", "$13", "$14", "$15", "$24", "$25", "hi", "lo", "memory");
	return a3 ? -v0 : v0;
}

/* o32: the 5th argument is read by the kernel from the caller's stack at 16($sp) (musl's __syscall5 pattern) */
static sl sc5(sl n, sl a, sl b, sl c, sl d, sl e)
{
	register sl v0 __asm__("$2") = n;
	register sl a0 __asm__("$4") = a;
	register sl a1 __asm__("$5") = b;
	register sl a2 __asm__("$6") = c;
	register sl a3 __asm__("$7") = d;
	register sl t0 __asm__("$8") = e;
	__asm__ volatile("subu $sp,$sp,32\n\tsw $8,16($sp)\n\tsyscall\n\taddu $sp,$sp,32"
			 : "+r"(v0), "+r"(a3), "+r"(t0) : "r"(a0), "r"(a1), "r"(a2)
			 : "$1", "$3", "$9", "$10", "$11", "$12", "$13", "$14", "$15", "$24", "$25", "hi", "lo", "memory");
	return a3 ? -v0 : v0;
}
#define NR_read 4003
#define NR_write 4004
#define NR_getpid 4020
#define NR_open 4005
#define NR_close 4006
#define NR_ioctl 4054
#define NR_newselect 4142
#define NR_nanosleep 4166
#define NR_clock_gettime 4263
#define O_WRONLY_ 1
#define O_RDONLY_ 0
#define O_APPEND_ 0x8
#define O_CREAT_ 0x100
#define O_TRUNC_ 0x200
#define EFAULT_ 14
#define EINVAL_ 22

#define CLI_ONU 0x200001ffUL
#define CLI_OPTIC 0x2000c864UL
#define FIO_ONU_EVENT_FIFO 0x400802c8UL
#define FIO_ONU_EVENT_ENABLE_SET 0x800402c9UL
#define FIO_GPE_OMCI_SEND 0x87c00424UL
#define EV_OMCI 4u
#define KBUF 8192u

/* MIPS _IOC: dir bits 31:29 (NONE=1 READ=2 WRITE=4), size bits 28:16 */
#define IOC_DIR(r) (((r) >> 29) & 7)
#define IOC_SIZE(r) (((r) >> 16) & 0x1fff)

#define DEV_ONU 1
#define DEV_OPTIC 2
#define DEV_SFP 3
static const char *const dev_names[] = { "?", "onu", "optic", "sfp" };

static int gfd[64];         /* fd -> DEV_ONU / DEV_OPTIC / DEV_SFP, 0 = not a GPON fd */
static u32 g_evmask[64];    /* the fd's event enable mask (0 = no FIFO: the driver's ctx+0x2d80 is NULL) */
static int g_wedged[64];    /* the fd's per-file mutex was left held (the EVENT_ENABLE length != 4 arm) */
static u32 g_seq;
static u32 g_next;          /* the next feed frame to pop */
static u32 g_tx;            /* sends recorded */
static int g_waited;        /* SELECT-WAIT logged */
static unsigned char g_kbuf[0x7c0]; /* the driver's per-file input buffer (ctx+8) as the SEND arm saw it last - it keeps the
                                     * previous call's bytes, as the driver's does */

static u32 next_seq(void) { return __atomic_fetch_add(&g_seq, 1u, __ATOMIC_RELAXED); }
static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static void app(char *d, int *n, int cap, const char *s) { while (*s && *n < cap - 1) d[(*n)++] = *s++; d[*n] = 0; }
static void apph(char *d, int *n, int cap, u32 v)
{
	char t[9]; int k = 0;
	do { int q = v & 0xf; t[k++] = (char)(q < 10 ? '0' + q : 'a' + q - 10); } while (v >>= 4);
	while (k && *n < cap - 1) d[(*n)++] = t[--k];
	d[*n] = 0;
}
static void appb(char *d, int *n, int cap, unsigned char b)   /* one byte, ALWAYS two digits */
{
	static const char hx[] = "0123456789abcdef";
	if (*n < cap - 2) { d[(*n)++] = hx[b >> 4]; d[(*n)++] = hx[b & 15]; d[*n] = 0; }
}
static void appu(char *d, int *n, int cap, u32 v)
{
	char t[12]; int k = 0;
	do t[k++] = (char)('0' + v % 10); while (v /= 10);
	while (k && *n < cap - 1) d[(*n)++] = t[--k];
	d[*n] = 0;
}
/* decimal zero-padded to at least 4 digits — the runner's "%04d" (omcid_exec_diff.py feed()): W1062, until then 4 digits
 * exactly, so frame 10000 read 0000.bin and a feed past 10,000 frames silently restarted from its first frame */
static void app4(char *d, int *n, int cap, u32 v)
{
	char t[11];
	int i = 10;
	t[i] = 0;
	do {
		t[--i] = (char)('0' + v % 10u);
		v /= 10u;
	} while (v || i > 6);
	app(d, n, cap, t + i);
}

static sl rd(const char *p, char *b, int cap)
{
	sl fd = sc3(NR_open, (sl)p, O_RDONLY_, 0), n, got = 0;
	if (fd < 0) return -1;
	while (got < cap && (n = sc3(NR_read, fd, (sl)(b + got), cap - got)) > 0) got += n;
	sc3(NR_close, fd, 0, 0);
	return got;
}

/* A record written by a FORKED CHILD of the daemon carries " CHILD" before its newline (phase 3, 2026-10-14: stock2's
 * full-session run logged two calls TWICE with the same seq numbers at the OLT-G Set, beside its `fw_printenv olt_type`
 * popen - a child continuing with the parent's copy of g_seq; DATA, the r604 PPTP run). The first process that writes is
 * the daemon (g_pid0); threads share its pid. */
static sl g_pid0;
static void writeall(const char *path, const char *b, int n)
{
	static char cb[4400];      /* >= the biggest record (4300) + the marker; a child is single-threaded */
	sl pid = sc3(NR_getpid, 0, 0, 0);
	if (!g_pid0) g_pid0 = pid;
	if (pid != g_pid0 && n > 0 && b[n - 1] == '\n' && n + 6 < (int)sizeof cb) {
		for (int i = 0; i < n - 1; i++) cb[i] = b[i];
		const char *m = " CHILD\n";
		for (int i = 0; i < 7; i++) cb[n - 1 + i] = m[i];
		b = cb;
		n += 6;
	}
	sl fd = sc3(NR_open, (sl)path, O_WRONLY_ | O_CREAT_ | O_APPEND_, 0644);
	if (fd >= 0) { sc3(NR_write, fd, (sl)b, n); sc3(NR_close, fd, 0, 0); }
}

static u32 be32(const unsigned char *p) { return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3]; }
static void put_be32(unsigned char *p, u32 v) { p[0] = (unsigned char)(v >> 24); p[1] = (unsigned char)(v >> 16); p[2] = (unsigned char)(v >> 8); p[3] = (unsigned char)v; }

static void sleep_ms(u32 ms)
{
	long ts[2] = { (long)(ms / 1000u), (long)(ms % 1000u) * 1000000L };
	sc3(NR_nanosleep, (sl)ts, 0, 0);
}

static void now_us(unsigned long long *us)
{
	long ts[2];
	sc3(NR_clock_gettime, 1 /* CLOCK_MONOTONIC */, (sl)ts, 0);
	*us = (unsigned long long)ts[0] * 1000000ull + (unsigned long long)ts[1] / 1000ull;
}

/* a small deterministic PRNG: splitmix-ish over a 32-bit key */
static u32 prng(u32 key, u32 i)
{
	u32 z = key + i * 0x9e3779b9u;
	z = (z ^ (z >> 16)) * 0x85ebca6bu;
	z = (z ^ (z >> 13)) * 0xc2b2ae35u;
	return z ^ (z >> 16);
}

/* mode: "fixed" (default) or "fuzz <seed>" */
static int g_mode_read, g_fuzz; static u32 g_seed;
/* how many in-bytes of a typed request the record keeps (and the comparison sees): 512 by default (every baseline); the
 * runner's --in-cap writes /fix/in_cap (decimal, at most IN_CAP_MAX) — e.g. 1044 for a whole gpe_ext_vlan SET, whose
 * treatments start at byte 528 (#375 2026-10-15: the ZTE ME 65282 leg 0x4438f0) */
#define IN_CAP_MAX 1100u
static u32 g_incap = 512u;
static void load_mode(void)
{
	char b[64]; int i = 0;
	g_mode_read = 1;
	{
		sl c = rd("/fix/in_cap", b, sizeof b - 1);
		if (c > 0) {
			u32 v = 0;
			b[c] = 0;
			for (int k = 0; b[k] >= '0' && b[k] <= '9'; k++)
				v = v * 10u + (u32)(b[k] - '0');
			if (v >= 4u && v <= IN_CAP_MAX)
				g_incap = v;
		}
	}
	sl n = rd("/fix/mode", b, sizeof b - 1);
	if (n <= 0) return;
	b[n] = 0;
	if (b[0] == 'f' && b[1] == 'u') {   /* fuzz <seed> */
		g_fuzz = 1;
		while (b[i] && b[i] != ' ') i++;
		while (b[i] == ' ') i++;
		u32 s = 0;
		while (b[i] >= '0' && b[i] <= '9') s = s * 10 + (u32)(b[i++] - '0');
		g_seed = s;
	}
}

/* ------------------------------------------------------------------ fds ---------------------------------------- */
static int core_dev_of_path(const char *path)
{
	if (!(path[0] == '/' && path[1] == 'd' && path[2] == 'e' && path[3] == 'v' && path[4] == '/'))
		return 0;
	const char *p = path + 5;
	if (p[0] == 'o' && p[1] == 'n' && p[2] == 'u' && p[3] == '0' && !p[4]) return DEV_ONU;
	if (p[0] == 'o' && p[1] == 'p' && p[2] == 't' && p[3] == 'i' && p[4] == 'c' && p[5] == '0' && !p[6]) return DEV_OPTIC;
	if (p[0] == 's' && p[1] == 'f' && p[2] == 'p' && p[3] == '_' && p[4] == 'e' && p[5] == 'e') return DEV_SFP;
	return 0;
}

/* every GPON open is recorded ("<seq> OPEN fd=<n> dev=<d>[ nonblock]"): the runner lists both daemons' fds; fd NUMBERS
 * are not compared (they depend on everything else the program opened) */
static void core_fd_opened(int fd, const char *path, int nonblock)
{
	if (fd < 0 || fd >= 64) return;
	gfd[fd] = core_dev_of_path(path); g_evmask[fd] = 0; g_wedged[fd] = 0;
	if (gfd[fd]) {
		char rec[96]; int rn = 0;
		appu(rec, &rn, sizeof rec, next_seq()); app(rec, &rn, sizeof rec, " OPEN fd=");
		appu(rec, &rn, sizeof rec, (u32)fd); app(rec, &rn, sizeof rec, " dev="); app(rec, &rn, sizeof rec, dev_names[gfd[fd]]);
		app(rec, &rn, sizeof rec, nonblock ? " nonblock\n" : "\n");
		writeall("/out/ioctl.log", rec, rn);
	}
}

static void st_dump(const char *path, const char *why, u32 k);   /* the STATE section, below */
static void st_persist_write(void);                                /* THE DRIVER STATE ACROSS A PROCESS, below */

static void core_fd_closed(int fd)
{
	if (fd >= 0 && fd < 64) {
		if (gfd[fd] == DEV_ONU)
		{
			st_dump("/out/state_close.txt", "close of onu fd", (u32)fd);   /* the driver after the daemon's teardown */
			st_persist_write();                                          /* opt-in: what a NEXT process meets */
		}
		gfd[fd] = 0; g_evmask[fd] = 0; g_wedged[fd] = 0;
	}
}

static int core_dev(int fd) { return (fd >= 0 && fd < 64) ? gfd[fd] : 0; }

/* ------------------------------------------------------------------ the feed ------------------------------------ */
static void feed_path(char *path, int cap, u32 k)
{
	int pn = 0;
	app(path, &pn, cap, "/fix/feed/"); app4(path, &pn, cap, k); app(path, &pn, cap, ".bin");
}

/* frames released so far: /fix/feed/release (decimal); absent = unlimited */
static u32 feed_released(void)
{
	char b[24]; sl n = rd("/fix/feed/release", b, sizeof b - 1);
	u32 v = 0; int i = 0;
	if (n <= 0) return 0xffffffffu;
	b[n] = 0;
	while (b[i] >= '0' && b[i] <= '9') v = v * 10 + (u32)(b[i++] - '0');
	return v;
}

/* the next frame's length if it is released and present, else -1 (frame copied to buf when buf != 0) */
static sl feed_peek(unsigned char *buf, int cap)
{
	u32 k = __atomic_load_n(&g_next, __ATOMIC_RELAXED);
	char path[64]; unsigned char tmp[2048];
	if (k >= feed_released()) return -1;
	feed_path(path, sizeof path, k);
	sl n = rd(path, (char *)(buf ? buf : tmp), buf ? cap : (int)sizeof tmp);
	return n > 0 ? n : -1;
}

/* does this fd's FIFO hold an OMCI frame (the driver's poll: the per-file FIFO is not empty)? */
static int core_fd_readable(int fd)
{
	return core_dev(fd) == DEV_ONU && (g_evmask[fd] & (1u << EV_OMCI)) && feed_peek(0, 0) >= 0;
}

/* the first time a daemon waits on a GPON fd: "<seq> SELECT-WAIT fds=<desc> tmo=<tmo>" (evidence the loop was reached) */
static void core_log_wait(const char *desc, const char *tmo)
{
	if (__atomic_exchange_n(&g_waited, 1, __ATOMIC_RELAXED))
		return;
	char rec[256]; int rn = 0;
	appu(rec, &rn, sizeof rec, next_seq()); app(rec, &rn, sizeof rec, " SELECT-WAIT fds=");
	app(rec, &rn, sizeof rec, desc); app(rec, &rn, sizeof rec, " tmo="); app(rec, &rn, sizeof rec, tmo);
	app(rec, &rn, sizeof rec, "\n");
	writeall("/out/ioctl.log", rec, rn);
}

/* ------------------------------------------------------------------ ioctl arms -------------------------------- */
static void core_wedge_block(int fd, u32 req)
{
	char rec[160]; int rn = 0;
	appu(rec, &rn, sizeof rec, next_seq()); app(rec, &rn, sizeof rec, " "); app(rec, &rn, sizeof rec, dev_names[gfd[fd]]);
	app(rec, &rn, sizeof rec, " WEDGED req=0x"); apph(rec, &rn, sizeof rec, req);
	app(rec, &rn, sizeof rec, " (the file's mutex was left held by a failed EVENT_ENABLE: down() never returns)\n");
	writeall("/out/ioctl.log", rec, rn);
	for (;;)
		sleep_ms(1000);
}

static void core_app_fault(char *rec, int *rn, int cap, u32 uaddr)
{
	app(rec, rn, cap, " FAULT p_data=0x"); apph(rec, rn, cap, uaddr);
}

/* THE OMCI DOWNLOAD TEST MODE (TASKS #622, 2026-10-15): mod_onu 7.5.1's accumulator, as the oracle runs it — FIO_ONU_TEST_MODE_SET
 * "omci_download_enable=<c>" (onu_test_mode_set @0x1ec24: strstr of the key, enabled = the character after "<key>=" is not '0')
 * arms it; then onu_gpe_omci_handle @0x2a0b8 (W425 §1.1, the port 999zzzzgg / 999zzzzy9) sees every OMCI frame before the
 * event FIFO: 0x53 (Start) resets total / size / section and is delivered; a Download Section (MT & 0xbf == 0x14) needs
 * len = 4 + frame >= 0x34 (else the window latches failed), its section number (ds_buffer[12] = frame[8]) must be the running
 * one (else: an MT 0x54 on a fresh counter is dropped silently, anything else latches), and the window stays below 0x2010;
 * len - 0x15 bytes from ds_buffer[13] (= frame[9]) are appended. An AR = 0 section is CONSUMED (never delivered); the AR = 1
 * section (0x54) closes the window — size = the total (0 when latched), counters reset — and is delivered. The window is
 * what /proc/driver/onu/gpe_omci_dl_data serves (the reader anon@0x4b834): modelled as that REGULAR file in the chroot,
 * rewritten before the AR = 1 frame is handed over (and emptied by a Start), so both daemons read it as on the unit. */
static int g_dl_tm;
static u32 g_dl_total, g_dl_size, g_dl_section;
static unsigned char g_dl_buf[0x2010];
static void dl_publish(void)
{
	sl fd = sc3(NR_open, (sl)"/proc/driver/onu/gpe_omci_dl_data", O_WRONLY_ | O_CREAT_ | O_TRUNC_, 0444);
	if (fd >= 0) {
		if (g_dl_size) sc3(NR_write, fd, (sl)g_dl_buf, (sl)g_dl_size);
		sc3(NR_close, fd, 0, 0);
	}
}
/* 1 = deliver the frame, 0 = the driver consumed it */
static int dl_handle(const unsigned char *frame, sl n)
{
	unsigned char mt = n > 2 ? frame[2] : 0;
	u32 len = 4u + (u32)n, chunk;
	if (mt == 0x53) {
		g_dl_total = g_dl_size = g_dl_section = 0;
		dl_publish();
		return 1;
	}
	if ((mt & 0xbf) != 0x14)
		return 1;
	if (g_dl_total == 0xffffffffu)
		goto tail;
	if (len < 0x34u) {
		g_dl_total = 0xffffffffu;
		goto tail;
	}
	chunk = len - 0x15u;
	if (g_dl_section != frame[8]) {
		if (mt == 0x54 && g_dl_section == 0)
			return 0;
		g_dl_total = 0xffffffffu;
		goto tail;
	}
	if (g_dl_total + chunk >= 0x2010u) {
		g_dl_total = 0xffffffffu;
		goto tail;
	}
	for (u32 i = 0; i < chunk; i++)
		g_dl_buf[g_dl_total + i] = 9u + i < (u32)n ? frame[9 + i] : 0;
	g_dl_total += chunk;
	g_dl_section++;
tail:
	if (mt != 0x54)
		return 0;
	g_dl_size = g_dl_total == 0xffffffffu ? 0 : g_dl_total;
	g_dl_total = 0;
	g_dl_section = 0;
	dl_publish();
	return 1;
}

/* FIO_ONU_TEST_MODE_SET's payload (the typed arm): the keyword and the character after "<key>=" (onu_test_mode_set @0x1ec24) */
static void dl_test_mode(const unsigned char *in, u32 n)
{
	static const char key[] = "omci_download_enable";
	for (u32 i = 0; i + sizeof key - 1u < n; i++) {
		u32 k = 0;
		while (k < sizeof key - 1u && in[i + k] == (unsigned char)key[k]) k++;
		if (k == sizeof key - 1u) {
			g_dl_tm = i + k + 1u < n && in[i + k + 1u] != '0';
			return;
		}
	}
}

static int ev_fifo(int fd, u32 *x)
{
	char rec[600]; int rn = 0;
	u32 seq = next_seq();
	unsigned char frame[2048];
	sl n = (g_evmask[fd] & (1u << EV_OMCI)) ? feed_peek(frame, sizeof frame) : -1;
	/* TASKS #622: in download test mode the driver keeps the AR = 0 sections: each is "popped" (the runner's pacing sees it
	 * read) without reaching the daemon, and the next released frame is looked at */
	while (n >= 0 && g_dl_tm && !dl_handle(frame, n)) {
		char cr[600]; int cn = 0;
		u32 kc = __atomic_fetch_add(&g_next, 1u, __ATOMIC_RELAXED);
		appu(cr, &cn, sizeof cr, seq); app(cr, &cn, sizeof cr, " onu EVENT pop="); appu(cr, &cn, sizeof cr, kc);
		app(cr, &cn, sizeof cr, " consumed=download-test-mode frame=");
		for (sl i = 0; i < n && i < 256; i++) appb(cr, &cn, sizeof cr, frame[i]);
		app(cr, &cn, sizeof cr, "\n");
		writeall("/out/ioctl.log", cr, cn);
		seq = next_seq();
		n = feed_peek(frame, sizeof frame);
	}
	appu(rec, &rn, sizeof rec, seq);
	if (n < 0) {
		app(rec, &rn, sizeof rec, " onu EVENT empty");
		if (!g_evmask[fd]) app(rec, &rn, sizeof rec, " (no FIFO: events never enabled on this fd)");
		app(rec, &rn, sizeof rec, "\n");
		writeall("/out/ioctl.log", rec, rn);
		x[0] = 0xffffffffu;     /* oracle 0x4c5dc: hdr[0] = -1, hdr[1] = 0, return 0 */
		x[1] = 0;
		return 0;
	}
	u32 k = __atomic_fetch_add(&g_next, 1u, __ATOMIC_RELAXED);
	u32 len = 4u + (u32)n;                       /* event_add(ctrl, 4, buf, len): buf = [BE len][frame] */
	static unsigned char o[12 + 2048];
	put_be32(o, EV_OMCI);
	put_be32(o + 4, len);
	put_be32(o + 8, len);
	for (sl i = 0; i < n; i++) o[12 + i] = frame[i];
	int f = UCOPY_OUT(UPTR(x[2]), o, len + 8u);   /* copied WHOLE: hdr.length is not checked (0x4c570..0x4c59c) */
	x[0] = 0;                                    /* the session FIFO's overflow flag (fifo+0x44): 0 */
	x[1] = len + 8u;                             /* IFX_Var_Fifo element size = len + 8 */
	st_dump("/out/state_pop.txt", "pop", k);      /* the driver's state when frame k is read: after frame k-1's work */
	app(rec, &rn, sizeof rec, " onu EVENT pop="); appu(rec, &rn, sizeof rec, k);
	app(rec, &rn, sizeof rec, " elem="); appu(rec, &rn, sizeof rec, len + 8u);
	app(rec, &rn, sizeof rec, " frame=");
	for (sl i = 0; i < n && i < 256; i++) appb(rec, &rn, sizeof rec, frame[i]);
	if (f) core_app_fault(rec, &rn, sizeof rec, x[2]);
	app(rec, &rn, sizeof rec, "\n");
	writeall("/out/ioctl.log", rec, rn);
	return 0;
}

static int omci_send(u32 *x)
{
	char rec[4300]; int rn = 0;
	u32 seq = next_seq(), k = __atomic_fetch_add(&g_tx, 1u, __ATOMIC_RELAXED);
	u32 in = x[1] < 0x7c0u ? x[1] : 0x7c0u;     /* min(hdr.length, size_in 1984) into the per-file buffer */
	unsigned char kb[0x7c0];
	int f = in ? UCOPY_IN(kb, UPTR(x[2]), in) : 0;
	/* the driver's buffer keeps the previous call's bytes: a failed (or short) copy sends them (racy across the vendor's
	 * threads only in that fault case) */
	for (u32 i = f ? 0 : in; i < sizeof kb; i++) kb[i] = g_kbuf[i];
	for (u32 i = 0; i < sizeof kb; i++) g_kbuf[i] = kb[i];
	u32 mlen = be32(kb);
	if (mlen > 1980) mlen = 1980;               /* the ioctl's size 0x7c0 = 1984 = 4 + 1980 */
	appu(rec, &rn, sizeof rec, seq); app(rec, &rn, sizeof rec, " onu SEND len="); appu(rec, &rn, sizeof rec, mlen);
	app(rec, &rn, sizeof rec, " xlen="); appu(rec, &rn, sizeof rec, x[1]);
	app(rec, &rn, sizeof rec, " msg=");
	int hstart = rn;
	for (u32 i = 0; i < mlen; i++) appb(rec, &rn, sizeof rec, kb[4 + i]);
	int hend = rn;
	if (f) core_app_fault(rec, &rn, sizeof rec, x[2]);
	app(rec, &rn, sizeof rec, "\n");
	writeall("/out/ioctl.log", rec, rn);
	{
		char tx[4200]; int tn = 0;
		appu(tx, &tn, sizeof tx, k); app(tx, &tn, sizeof tx, " ");
		for (int i = hstart; i < hend && tn < (int)sizeof tx - 2; i++) tx[tn++] = rec[i];
		tx[tn++] = '\n';
		writeall("/out/omci_tx.log", tx, tn);
	}
	x[0] = 0;
	return 0;
}

static int ev_enable(int fd, u32 *x, u32 seq)
{
	char rec[200]; int rn = 0;
	unsigned char m[4] = { 0, 0, 0, 0 };
	appu(rec, &rn, sizeof rec, seq); app(rec, &rn, sizeof rec, " onu req=0x"); apph(rec, &rn, sizeof rec, (u32)FIO_ONU_EVENT_ENABLE_SET);
	app(rec, &rn, sizeof rec, " size=4 len="); appu(rec, &rn, sizeof rec, x[1]);
	if (x[1] != 4u) {
		app(rec, &rn, sizeof rec, " EINVAL hdr=0x"); apph(rec, &rn, sizeof rec, x[0]); app(rec, &rn, sizeof rec, ",0x");
		apph(rec, &rn, sizeof rec, x[1]); app(rec, &rn, sizeof rec, ",0x"); apph(rec, &rn, sizeof rec, x[2]);
		app(rec, &rn, sizeof rec, " (hdr.length != 4: rc -22, the file's mutex stays held)\n");
		writeall("/out/ioctl.log", rec, rn);
		g_wedged[fd] = 1;
		return -EINVAL_;
	}
	int f = UCOPY_IN(m, UPTR(x[2]), 4);
	app(rec, &rn, sizeof rec, " in=");
	for (int i = 0; i < 4; i++) appb(rec, &rn, sizeof rec, m[i]);
	if (f) core_app_fault(rec, &rn, sizeof rec, x[2]);
	app(rec, &rn, sizeof rec, "\n");
	writeall("/out/ioctl.log", rec, rn);
	g_evmask[fd] = be32(m);                      /* onu_event_enable_set: mask 0 deletes the FIFO (0x210bc) */
	return 1;                                    /* 1 = success, header goes back UNCHANGED */
}

/* ------------------------------------------------------------------ the driver's STATE (phase 3b) -------------- */
/* Phase 3b (2026-10-14): the driver tables both daemons PROVISION and READ BACK are STATEFUL - a T-CONT, a GEM port or a
 * table entry written is there when it is read. Until then every typed read answered zeros, which no real driver does:
 * FIO_GPE_TCONT_GET answered "Alloc-ID 0, not free" for all 32 slots (so stock2's walk found neither the Alloc-ID nor a
 * free slot and fell through to slot "0" of the zeroed reply, OURS refused - OMCID-FIX(tcont no free slot) - the first
 * provisioning divergence of 12 of 14 sessions), FIO_GPE_GEM_PORT_GET answered "defined at gpix 0" for every id (stock2
 * logged `gem_port_id N already defined (gpix 0)` and never ADDed a GEM port), and a table read lost the id/index the
 * caller had put in its buffer. Every arm below is the oracle's (port_scoping/oracle_751/ko/mod_onu.ko, llvm-objdump-18
 * -d -r --section=.text, DATA unless tagged):
 *   - THE DISPATCHER 0x4bee0..0x4c18c: min(hdr.length, size_in) bytes in (0x4bf34..0x4bfb0); the handler runs on the
 *     per-file buffer (in == out for an _IOWR handler, 0x4c0f4..0x4c0fc); hdr.error = its return (0x4c104); a READ id
 *     copies size_out bytes back UNCONDITIONALLY - on an error too (0x4c11c..0x4c160). The buffer's bytes beyond what was
 *     copied in are the previous call's (NOT modelled here: zeros - LIMITATION).
 *   - T-CONT (32 slots): FIO_GPE_TCONT_GET gpe_tcont_get 0x26170: out[0] = idx (0x261a0, before the bound); idx >= 32 ->
 *     -5; else {idx, valid ? alloc : 0xff (0x26224..0x26230), reg egress port, pre egress port} from gtc_tcont_get
 *     0x5599c (GTC reg 0x56+idx: alloc bits 11:0, valid bit 12) and octrlg_epn_get 0x5aa4c (bits 14:8 / 6:0, always 0
 *     below 32). FIO_GPE_TCONT_SET gpe_tcont_set 0x2ae14: alloc >= 0x1000, idx >= 32, reg / pre neither 0x7f nor < 0x40
 *     -> -5; else epn_set + gtc_tcont_set 0x5568c (alloc | valid) -> 0. FIO_GPE_TCONT_DELETE gpe_tcont_delete 0x2b074:
 *     idx >= 32 -> -5; 31 -> epn (0x7f, 0x3f); else gpe_tcont_shutdown 0x2afb8: an invalid slot -> 0, else valid cleared,
 *     epn (0x7f, 0x7f). Initial state: octrlg_init 0x5a984..0x5a9b0 sets every epn register to all-ones (0x7f / 0x7f)
 *     and slot 31 to (0x7f, 0x3f); the GTC alloc table holds what PLOAM Assign_Alloc-ID put there BEFORE OMCI runs - the
 *     handler at 0x68c40..0x68e10: the ONU-ID's own Alloc-ID into slot 31, any other into the first slot without the
 *     valid bit (gtc_tcont_alloc_id_find 0x5582c). The harness lists them in /fix/state/tcont_alloc (INFERENCE: every
 *     Alloc-ID the OLT provisions in a T-CONT Set was assigned by PLOAM first, in the order the Sets first name them; the
 *     live unit's table read 2026-10-14 - slot 0 the provisioned Alloc-ID, slot 31 the default one - agrees).
 *   - GEM ports (id < 0x1000 -> gpix < 256): FIO_GPE_GEM_PORT_GET 0x26164 -> 0x260ac: id >= 0x1000 -> -5 (out untouched);
 *     out[0] = id; ictrlg_gem_port_get 0x587d8 zeroes gpix / is_omci / is_mc / direction / enable first and fails for an
 *     unmapped id -> out[0x18] = 0, -0xbc3 (-3011); else {id, gpix, is_omci, is_mc, dir & 3, 1, encryption}.
 *     FIO_GPE_GEM_PORT_ADD gpe_gem_port_add 0x29118: id >= 0x1000 -> -5; out[0] = id; gpix = the first free gpix
 *     (ictrlg_gpix_free_get 0x58a58: shadow[gpix] == 0) taken BEFORE gem_port_remove 0x2908c drops an existing mapping of
 *     this id; gpix >= 256 -> -3011; map it, then read it back as GET does. FIO_GPE_GEM_PORT_SET 0x22224: id >= 0x1000 or
 *     gpix >= 256 -> -5; maps id -> the GIVEN gpix (the id's old gpix is NOT released), encryption from out[0x18], 0.
 *     FIO_GPE_GEM_PORT_DELETE 0x292ac: id >= 0x1000 -> -5; gem_port_remove (an unmapped id is success) -> 0. The OMCC
 *     port is mapped by the PLOAM path to gpix 0xff (0x69154), the debug channel to 0xfe (0x29574): OMCI's ports start at
 *     gpix 0. is_omci / is_mc read back only for a downstream port (ictrlg_gem_port_set 0x58954 writes the gpix config
 *     only when direction bit 1 is set; INFERENCE: else 0).
 *   - table entries {id@0, instance@4, index@8, nil@0xc, data[8]@0x10, hashdata[8]@0x30, result@0x50}: FIO_GPE_TABLE_
 *     ENTRY_SET / WRITE (gpe_table_entry_intcmd 0x33548 / 0x33578) store data[] at (id, index); GET / READ (0x351c4 /
 *     0x35180: memmove of the 48 input bytes, then gpe_table_entry_intresp) answer the stored data[] with the caller's
 *     id / instance / index. INFERENCE: keyed by (id, index) - a write's instance is a PE MASK (0x3f), a read's one PE
 *     (1); words beyond the copied-in length keep their stored value (what the per-file buffer's residue of a preceding
 *     read of the same entry would hold); hashdata / result answer 0; ADD / DELETE / SEARCH (hashed) are NOT modelled.
 */
#define ST_TCONT_SET    0x8010041cu
#define ST_TCONT_GET    0xc010041du
#define ST_TCONT_DELETE 0x8004041eu
#define ST_GEM_ADD      0xc01c0404u
#define ST_GEM_DELETE   0x80040405u
#define ST_GEM_GET      0xc01c0406u
#define ST_GEM_SET      0x801c045cu
#define ST_TBL_SET      0x80540500u
#define ST_TBL_GET      0xc0540501u
#define ST_TBL_READ     0xc0540504u
#define ST_TBL_WRITE    0x80540505u
#define ST_EPARAM       (-5)
#define ST_ENOTAV       (-3011)       /* -0xbc3 */
#define ST_TBL_SLOTS    16384u

static struct { u32 alloc, valid, reg, pre; } g_tc[32];
static struct { unsigned char used, gpix, omci, mc, dir, enc; } g_gem[4096];
static unsigned short g_shadow[256];  /* ictrlg's gpix shadow: (id & 0xfff) << 2 | dir & 3; 0 = free */
static struct { u32 used, id, index, data[8]; } g_tbl[ST_TBL_SLOTS];
static int g_st_ready;
static int g_st_lock;

/* the tables the driver reads BY INDEX (a PE table, id 0x40..0x4f; a COP table whose cop_tbl_cfg type is < 2 - .rodata
 * 0x1e77c + 24 * id, word 0: 0x0b 0x11 0x19 0x21 0x23 0x29 0x2b); the other COP tables are SEARCHED by the entry's data
 * (cop_searchr 0x30ad4) - not modelled, their reads keep the generic arm */
static int st_tbl_indexed(u32 id)
{
	return (id >= 0x40u && id < 0x50u) || id == 0x0bu || id == 0x11u || id == 0x19u || id == 0x21u || id == 0x23u ||
	       id == 0x29u || id == 0x2bu;
}

static int st_modelled(u32 req)
{
	switch (req) {
	case ST_TCONT_SET: case ST_TCONT_GET: case ST_TCONT_DELETE:
	case ST_GEM_ADD: case ST_GEM_DELETE: case ST_GEM_GET: case ST_GEM_SET:
	case ST_TBL_SET: case ST_TBL_GET: case ST_TBL_READ: case ST_TBL_WRITE:
		return 1;
	}
	return 0;
}

/* a line list of decimal or 0x-hex numbers -> up to cap values */
static int st_numbers(const char *path, u32 *v, int cap)
{
	char b[2048]; int n = 0;
	sl r = rd(path, b, sizeof b - 1);
	if (r <= 0) return 0;
	b[r] = 0;
	for (int i = 0; b[i] && n < cap;) {
		while (b[i] && !(b[i] >= '0' && b[i] <= '9')) i++;
		if (!b[i]) break;
		u32 x = 0;
		if (b[i] == '0' && (b[i + 1] == 'x' || b[i + 1] == 'X')) {
			i += 2;
			for (;; i++) {
				char c = b[i];
				if (c >= '0' && c <= '9') x = x * 16 + (u32)(c - '0');
				else if (c >= 'a' && c <= 'f') x = x * 16 + (u32)(c - 'a' + 10);
				else if (c >= 'A' && c <= 'F') x = x * 16 + (u32)(c - 'A' + 10);
				else break;
			}
		} else {
			while (b[i] >= '0' && b[i] <= '9') x = x * 10 + (u32)(b[i++] - '0');
		}
		v[n++] = x;
	}
	return n;
}

static int st_persist_load(void);   /* THE DRIVER STATE ACROSS A PROCESS, below */

static void st_init(void)
{
	u32 v[64]; int n;
	if (st_persist_load()) {          /* opt-in (TASKS #620): the driver a previous process left, not a fresh one */
		g_st_ready = 1;
		return;
	}
	for (int i = 0; i < 32; i++) { g_tc[i].alloc = 0; g_tc[i].valid = 0; g_tc[i].reg = 0x7f; g_tc[i].pre = 0x7f; }
	g_tc[31].pre = 0x3f;                                  /* octrlg_init 0x5a9a4..0x5a9b0 */
	n = st_numbers("/fix/state/tcont_alloc", v, 64);      /* PLOAM Assign_Alloc-ID, before OMCI (handler 0x68c40) */
	for (int k = 0; k < n; k++) {
		u32 a = v[k], dup = 0;
		if (a >= 0x1000u) continue;
		for (int i = 0; i < 32; i++) if (g_tc[i].valid && g_tc[i].alloc == a) dup = 1;
		if (dup) continue;
		for (int i = 0; i < 32; i++)
			if (!g_tc[i].valid) { g_tc[i].alloc = a; g_tc[i].valid = 1; break; }
	}
	n = st_numbers("/fix/state/omcc_gem", v, 1);          /* the OMCC port: gpix 0xff, OMCI, both directions (0x69154) */
	if (n == 1 && v[0] < 0x1000u) {
		g_gem[v[0]].used = 1; g_gem[v[0]].gpix = 0xff; g_gem[v[0]].omci = 1; g_gem[v[0]].mc = 0; g_gem[v[0]].dir = 3;
		g_shadow[0xff] = (unsigned short)((v[0] & 0xfffu) << 2 | 3u);
	}
	g_st_ready = 1;
}

static void st_gem_remove(u32 id)                         /* gem_port_remove 0x2908c (an unmapped id: nothing) */
{
	if (!g_gem[id].used) return;
	g_shadow[g_gem[id].gpix] = 0;                         /* ictrlg_gem_port_delete 0x58a34 */
	g_gem[id].used = 0;
	g_gem[id].enc = 0;                                    /* gtc_port_id_encryption_set(id, 0) 0x290c4 */
}

static void st_gem_readback(u32 id, unsigned char *ob)   /* ictrlg_gem_port_get + gtc_port_id_get, a mapped id */
{
	u32 d = g_gem[id].dir & 3u;
	put_be32(ob + 0x04, g_gem[id].gpix);
	put_be32(ob + 0x08, (d & 2u) ? (u32)(g_gem[id].omci != 0) : 0u);
	put_be32(ob + 0x0c, (d & 2u) ? (u32)(!g_gem[id].omci && g_gem[id].mc) : 0u);
	put_be32(ob + 0x10, d);
	put_be32(ob + 0x14, 1u);
	put_be32(ob + 0x18, g_gem[id].enc);
}

static u32 st_tbl_slot(u32 id, u32 index, int create)
{
	u32 h = (id * 0x9e3779b1u) ^ (index * 0x85ebca6bu);
	for (u32 k = 0; k < ST_TBL_SLOTS; k++) {
		u32 s = (h + k) & (ST_TBL_SLOTS - 1u);
		if (g_tbl[s].used && g_tbl[s].id == id && g_tbl[s].index == index) return s;
		if (!g_tbl[s].used) {
			if (!create) return 0xffffffffu;
			g_tbl[s].used = 1; g_tbl[s].id = id; g_tbl[s].index = index;
			for (int w = 0; w < 8; w++) g_tbl[s].data[w] = 0;
			return s;
		}
	}
	return 0xffffffffu;
}

/* one modelled request: ob = the per-file buffer (84 B, the caller's first `got` bytes copied in, the rest 0); returns
 * the handler's result (hdr.error) */
static int st_ioctl(u32 req, unsigned char *ob, u32 got)
{
	int rc = 0;
	while (__atomic_exchange_n(&g_st_lock, 1, __ATOMIC_ACQUIRE))
		sleep_ms(0);
	if (!g_st_ready) st_init();
	u32 w0 = be32(ob), w1 = be32(ob + 4), w2 = be32(ob + 8), w3 = be32(ob + 12);
	switch (req) {
	case ST_TCONT_GET:
		if (w0 >= 32u) { rc = ST_EPARAM; break; }
		put_be32(ob + 4, g_tc[w0].valid ? g_tc[w0].alloc : 0xffu);
		put_be32(ob + 8, g_tc[w0].reg);
		put_be32(ob + 12, g_tc[w0].pre);
		break;
	case ST_TCONT_SET:
		if (w1 >= 0x1000u || w0 >= 32u || (w2 != 0x7fu && w2 >= 0x40u) || (w3 != 0x7fu && w3 >= 0x40u)) {
			rc = ST_EPARAM; break;
		}
		g_tc[w0].alloc = w1; g_tc[w0].valid = 1; g_tc[w0].reg = w2; g_tc[w0].pre = w3;
		break;
	case ST_TCONT_DELETE:
		if (w0 >= 32u) { rc = ST_EPARAM; break; }
		if (w0 == 31u) { g_tc[31].reg = 0x7f; g_tc[31].pre = 0x3f; break; }
		if (g_tc[w0].valid) { g_tc[w0].valid = 0; g_tc[w0].reg = 0x7f; g_tc[w0].pre = 0x7f; }
		break;
	case ST_GEM_GET:
		if (w0 >= 0x1000u) { rc = ST_EPARAM; break; }
		for (int o = 4; o < 0x1c; o++) ob[o] = 0;
		if (!g_gem[w0].used) { rc = ST_ENOTAV; break; }
		st_gem_readback(w0, ob);
		break;
	case ST_GEM_ADD: {
		if (w0 >= 0x1000u) { rc = ST_EPARAM; break; }
		u32 dir = be32(ob + 0x10), g = 0;
		while (g < 256u && g_shadow[g]) g++;              /* ictrlg_gpix_free_get, BEFORE the remove */
		st_gem_remove(w0);
		if (g >= 256u) { rc = ST_ENOTAV; break; }
		g_gem[w0].used = 1; g_gem[w0].gpix = (unsigned char)g; g_gem[w0].omci = w2 != 0; g_gem[w0].mc = w3 != 0;
		g_gem[w0].dir = (unsigned char)(dir & 3u);
		g_shadow[g] = (unsigned short)((w0 & 0xfffu) << 2 | (dir & 3u));
		for (int o = 4; o < 0x1c; o++) ob[o] = 0;
		st_gem_readback(w0, ob);
		break;
	}
	case ST_GEM_SET: {
		if (w0 >= 0x1000u || w1 >= 256u) { rc = ST_EPARAM; break; }
		u32 dir = be32(ob + 0x10);
		g_gem[w0].used = 1; g_gem[w0].gpix = (unsigned char)w1; g_gem[w0].omci = w2 != 0; g_gem[w0].mc = w3 != 0;
		g_gem[w0].dir = (unsigned char)(dir & 3u); g_gem[w0].enc = (unsigned char)(be32(ob + 0x18) != 0);
		g_shadow[w1] = (unsigned short)((w0 & 0xfffu) << 2 | (dir & 3u));
		break;
	}
	case ST_GEM_DELETE:
		if (w0 >= 0x1000u) { rc = ST_EPARAM; break; }
		st_gem_remove(w0);
		break;
	case ST_TBL_SET: case ST_TBL_WRITE: {
		u32 s = st_tbl_slot(w0, w2, 1);
		if (s == 0xffffffffu) break;
		for (u32 w = 0; w < 8u; w++)
			if (0x10u + 4u * w + 4u <= got) g_tbl[s].data[w] = be32(ob + 0x10 + 4 * w);
		break;
	}
	case ST_TBL_GET: case ST_TBL_READ: {
		u32 s = st_tbl_slot(w0, w2, 0);
		for (u32 w = 0; w < 8u; w++) put_be32(ob + 0x10 + 4 * w, s == 0xffffffffu ? 0u : g_tbl[s].data[w]);
		for (int o = 0x30; o < 0x54; o++) ob[o] = 0;
		break;
	}
	}
	__atomic_store_n(&g_st_lock, 0, __ATOMIC_RELEASE);
	return rc;
}

/* THE EXT-VLAN STATE (#604, 2026-10-15; OPT-IN: only when /fix/state/ext_vlan exists, so every established result of this
 * harness, measured without it, is unchanged). Without it FIO_GPE_EXT_VLAN_GET answers zeros for every index - every entry
 * reads "free" (valid bit clear), so a daemon's free-index search (stock2 ext_vlan_free_idx_get @0x439e90) hands EVERY
 * ME 171 index 0 and the SECOND ME 171 of a session fails on its own id map ("Key 0 with type 1 is already mapped for id
 * type 39"), a failure the real driver never causes. The arms (oracle mod_onu.ko, llvm-objdump-18 -d -r --section=.text):
 *   - FIO_GPE_EXT_VLAN_SET 0x84120509 -> gpe_ext_vlan_set 0x33584 (948 B): writes the ext-VLAN table entry of the index and
 *     its rule / treatment rows. FIO_GPE_EXT_VLAN_GET 0xc4140508 -> gpe_ext_vlan_get 0x31e00 (544 B): index bound
 *     `sltiu $3,$2,0x80` @0x31e30 (>= 128: an error print, onu_debug_print @0x31e5c), then the same tables read back
 *     through the table-read helper 0x309d4 (@0x31e94, @0x31f20, @0x31f84) after two memsets (@0x31ed0, @0x31ee0).
 *   - MODEL (INFERENCE: GET reads back what SET wrote, the rows it reads being the rows SET writes - not decoded field
 *     by field): SET stores its min(hdr.length, 1042) input bytes under the index (word 0); GET answers the stored 1044 B
 *     (zeros for an index never SET) with the caller's index in word 0; an index >= 128 -> -5 with nothing stored. */
#define ST_EV_GET 0xc4140508u
#define ST_EV_SET 0x84120509u
#define ST_EV_SZ  1044u
static unsigned char g_ev[128][ST_EV_SZ];
static int g_ev_on = -1;
static int st_ev_on(void)
{
	if (g_ev_on < 0) {
		char t[4];
		g_ev_on = rd("/fix/state/ext_vlan", t, sizeof t) >= 0;
	}
	return g_ev_on;
}

/* THE DRIVER STATE ACROSS A PROCESS (TASKS #620, 2026-10-16; OPT-IN: only when the files below exist, so every established
 * result is unchanged). mod_onu keeps its tables when omcid exits: a RESTARTED omcid meets what the old one left (its teardown
 * clears some entries and not others — the LAN-port table 0x43 entry keeps two words, DATA: omcid_exec_diff --reload on the
 * r614 PPTP recording). The model lives in the daemon's process, so without this a second process met a FRESH driver. With
 * /fix/state/persist present, every close of an onu fd writes the modelled state (T-CONT slots, GEM ports, the gpix shadow,
 * table entries, ext-VLAN entries) RAW to /out/state_persist.bin; with /fix/state/persist_in.bin present, st_init loads it
 * instead of the PLOAM-only initial state. RAW = this file's own layout: both processes must be the same model build (the
 * harness copies one session's file into the next session's chroot; a size mismatch loads nothing). The line flag is not
 * part of it (THE LINE STATE's own file). */
#define ST_PERSIST_PARTS 5
static void st_persist_parts(void *ptr[ST_PERSIST_PARTS], u32 len[ST_PERSIST_PARTS]);
static void st_persist_write(void)
{
	char t[4];
	void *ptr[ST_PERSIST_PARTS]; u32 len[ST_PERSIST_PARTS];
	if (rd("/fix/state/persist", t, sizeof t) < 0 || !g_st_ready)
		return;
	st_persist_parts(ptr, len);
	sl fd = sc3(NR_open, (sl)"/out/state_persist.bin", O_WRONLY_ | O_CREAT_ | O_TRUNC_, 0644);
	if (fd < 0)
		return;
	for (int i = 0; i < ST_PERSIST_PARTS; i++)
		sc3(NR_write, fd, (sl)ptr[i], (sl)len[i]);
	sc3(NR_close, fd, 0, 0);
}

static int st_persist_load(void)
{
	void *ptr[ST_PERSIST_PARTS]; u32 len[ST_PERSIST_PARTS], total = 0, got = 0;
	sl fd = sc3(NR_open, (sl)"/fix/state/persist_in.bin", O_RDONLY_, 0), n;
	if (fd < 0)
		return 0;
	st_persist_parts(ptr, len);
	for (int i = 0; i < ST_PERSIST_PARTS; i++) {
		u32 at = 0;
		total += len[i];
		while (at < len[i] && (n = sc3(NR_read, fd, (sl)((char *)ptr[i] + at), (sl)(len[i] - at))) > 0)
			at += (u32)n;
		got += at;
	}
	n = sc3(NR_read, fd, (sl)&len[0], 1);     /* the file must END here: a longer one is another build's layout */
	sc3(NR_close, fd, 0, 0);
	return got == total && n == 0;
}

/* THE LINE STATE (TASKS #620, 2026-10-15; OPT-IN: only when /fix/state/line exists, so every established result of this
 * harness, measured without it, is unchanged — without it FIO_ONU_LINE_ENABLE_GET answers zeros, "not enabled", and an
 * in-process re-registration leaves the line alone). The file's first byte is the line at start: '1' = a restart in a
 * running system (r653's config_onu switched the line back on BEFORE it started the new omcid), '0' = the boot. The arms
 * (oracle mod_onu.ko, llvm-objdump-18 -d -r --section=.text): FIO_ONU_LINE_ENABLE_SET 0x80040107 -> onu_line_enable_set
 * 0x1f088 stores (word != 0) as the byte ctrl+0x1FD79 (`sltu $2,$zero,$2` @0x1f0c4, `sb $2,-0x287($18)` @0x1f0d8, $18 =
 * ctrl + 0x10000); FIO_ONU_LINE_ENABLE_GET 0x40040108 -> onu_line_enable_get 0x1ea48 answers that byte as the u32 (`lbu`
 * @0x1ea58, `sw` @0x1ea60), result 0. MODEL: exactly that flag — the SET's PLOAM side effects (the FSM frozen in O0 /
 * re-activated, W520 §3.1) are not modelled. */
#define ST_LINE_SET 0x80040107u
#define ST_LINE_GET 0x40040108u
static int g_line_on = -1;          /* -1 = not read yet, 0 = not modelled, 1 = modelled */
static unsigned char g_line;
static int st_line_on(void)
{
	if (g_line_on < 0) {
		char t[4];
		sl r = rd("/fix/state/line", t, sizeof t);
		g_line_on = r >= 0;
		g_line = (r > 0 && t[0] == '1') ? 1 : 0;
	}
	return g_line_on;
}

static void st_persist_parts(void *ptr[ST_PERSIST_PARTS], u32 len[ST_PERSIST_PARTS])
{
	ptr[0] = g_tc;     len[0] = (u32)sizeof g_tc;
	ptr[1] = g_gem;    len[1] = (u32)sizeof g_gem;
	ptr[2] = g_shadow; len[2] = (u32)sizeof g_shadow;
	ptr[3] = g_tbl;    len[3] = (u32)sizeof g_tbl;
	ptr[4] = g_ev;     len[4] = (u32)sizeof g_ev;
}

/* THE STATE DUMP (--then-reset and the teardown comparison; written only when /fix/state/dump exists): every modelled
 * table as text, sorted - the T-CONT slots that differ from octrlg_init's reset value, the mapped GEM ports, every table
 * entry a SET / WRITE stored (by id, index). Rewritten (O_TRUNC) at every EVENT pop (/out/state_pop.txt: the state frame
 * k meets, i.e. after frame k-1's work) and at every close of an onu fd (/out/state_close.txt: after the daemon's
 * shutdown). Comparing two daemons' dumps is the harness's job; only what this model holds is compared. */
#define O_TRUNC_ 0x200                                    /* MIPS asm/fcntl.h */
static int g_st_dump = -1;
static void st_dump(const char *path, const char *why, u32 k)
{
	static char b[1u << 21];                          /* 16384 entries x ~100 B: never truncated */
	static unsigned short ord[ST_TBL_SLOTS];
	int n = 0, cap = (int)sizeof b;
	u32 m = 0;
	if (g_st_dump < 0) {
		char t[4];
		g_st_dump = rd("/fix/state/dump", t, sizeof t) >= 0;
	}
	if (!g_st_dump)
		return;
	while (__atomic_exchange_n(&g_st_lock, 1, __ATOMIC_ACQUIRE))
		sleep_ms(0);
	if (!g_st_ready) st_init();
	app(b, &n, cap, "# "); app(b, &n, cap, why); app(b, &n, cap, " "); appu(b, &n, cap, k); app(b, &n, cap, "\n");
	for (u32 i = 0; i < 32u; i++) {
		u32 pre0 = i == 31u ? 0x3fu : 0x7fu;
		if (!g_tc[i].valid && g_tc[i].reg == 0x7fu && g_tc[i].pre == pre0)
			continue;
		app(b, &n, cap, "tcont "); appu(b, &n, cap, i); app(b, &n, cap, " alloc="); appu(b, &n, cap, g_tc[i].alloc);
		app(b, &n, cap, " valid="); appu(b, &n, cap, g_tc[i].valid); app(b, &n, cap, " epn=0x"); apph(b, &n, cap, g_tc[i].reg);
		app(b, &n, cap, "/0x"); apph(b, &n, cap, g_tc[i].pre); app(b, &n, cap, "\n");
	}
	for (u32 i = 0; i < 4096u; i++) {
		if (!g_gem[i].used)
			continue;
		app(b, &n, cap, "gem "); appu(b, &n, cap, i); app(b, &n, cap, " gpix="); appu(b, &n, cap, g_gem[i].gpix);
		app(b, &n, cap, " omci="); appu(b, &n, cap, g_gem[i].omci); app(b, &n, cap, " mc="); appu(b, &n, cap, g_gem[i].mc);
		app(b, &n, cap, " dir="); appu(b, &n, cap, g_gem[i].dir); app(b, &n, cap, " enc="); appu(b, &n, cap, g_gem[i].enc);
		app(b, &n, cap, "\n");
	}
	for (u32 s = 0; s < ST_TBL_SLOTS; s++)            /* insertion sort of the used slots by (id, index) */
		if (g_tbl[s].used) {
			u32 j = m++;
			while (j > 0 && (g_tbl[ord[j - 1]].id > g_tbl[s].id ||
					 (g_tbl[ord[j - 1]].id == g_tbl[s].id && g_tbl[ord[j - 1]].index > g_tbl[s].index))) {
				ord[j] = ord[j - 1];
				j--;
			}
			ord[j] = (unsigned short)s;
		}
	for (u32 j = 0; j < m; j++) {
		u32 s = ord[j];
		app(b, &n, cap, "tbl 0x"); apph(b, &n, cap, g_tbl[s].id); app(b, &n, cap, " "); appu(b, &n, cap, g_tbl[s].index);
		for (u32 w = 0; w < 8u; w++) { app(b, &n, cap, " "); apph(b, &n, cap, g_tbl[s].data[w]); }
		app(b, &n, cap, "\n");
	}
	__atomic_store_n(&g_st_lock, 0, __ATOMIC_RELEASE);
	sl fd = sc3(NR_open, (sl)path, O_WRONLY_ | O_CREAT_ | O_TRUNC_, 0644);
	if (fd >= 0) { sc3(NR_write, fd, (sl)b, n); sc3(NR_close, fd, 0, 0); }
}

/* THE CHIP STATE (W961, TASKS #672 step 0 — the corpus runner; OPT-IN: only when /fix/state/chip exists, so every established
 * result of this harness, measured without it, is unchanged). The two VLAN objects the driver builds in the GPE's COP tables
 * from an API request — rows a later `gpetr` / `gpevtfg` reads back (omng vlan_hw's walk) — are written into the table store
 * (g_tbl, keyed (id, index), DATA order: data[k] = the entry's data word k, what `gpetr` prints word-reversed for a COP table):
 *   - FIO_GPE_EXT_VLAN_SET 0x84120509 -> gpe_ext_vlan_set 0x33584 (OUR drv_onu_gpe_tables.c gpe_ext_vlan_set, r660; its
 *     #FAITHFUL comments cite the oracle): index >= 128, max_vlans > 64, num_valid_rules > max_vlans -> -5; the rule pointer
 *     (word 1 bits 29..16) must start a 2-row block (vlan_rule entry_width 64: `divu 4, ew` @0x336c8) else -0x10a0, and
 *     ptr + max_vlans <= 1024 (DEVIATIONS §A `ext vlan rule ptr bound`) else -5. Then row 0x29[index] = extended_vlan_tbl
 *     (2 words); for v < max_vlans row 0x2a[ptr+v] = the rule (valid bit w1[31] set, end bit w1[30] = v >= num_valid_rules-1)
 *     or zeros past num_valid_rules (end still set), row 0x2b[ptr+v] = the treatment (valid w1[31] set) or zeros
 *     (ONU_COP_BUGFIX: each row written at ptr + v); when ptr + max_vlans is odd one more 0x2a row at ptr + max_vlans holds the
 *     last treatment's words with w1[31:30] cleared (the union reuse after the loop). The API copy (EXT-VLAN STATE) is kept as
 *     well: GET still answers it.
 *   - FIO_GPE_VLAN_TAGGING_FILTER_CREATE 0xc118055b -> gpe_vlan_tagging_filter_create (ORACLE .text 0x39bb0..0x39dc8, read for
 *     W961: count >= 0x40 -> -5 @0x39be4; the first header row 0x11[0..0x7f] whose w1[31] is clear @0x39c20-0x39c64, none ->
 *     -0xbc3 @0x39c70; gpe_vlan_segment_create(count) @0x39d94; gpe_vlan_entry_add(seg, in[2+k]) for each key @0x39c8c-0x39cfc,
 *     a failure returns it with no header written; the header RMW @0x39d04-0x39d50: w0 [15:0] = in[0x108/4], b19/b18/b17 =
 *     bit 0 of in[0x10c/4] / in[0x110/4] / in[0x114/4]; w1 b31 = 1, [29:16] = seg; written with cmd 0; out[0] = the header
 *     index only when that write returned 0 @0x39d78). Its helpers as OUR driver has them (drv_onu_gpe.c, each citing the
 *     oracle): gpe_vlan_segment_create @0x3957c (1 <= size <= 64, rounded up to 4 rows because the VLAN table 0x12 is 32 bits
 *     wide; first fit over vlan_seg_array[row >> 2] — a marked block is hopped by its size — with every row's w0[31] clear,
 *     else -0xfa3; the rows written zero), vlan_lookup @0x38dbc (a valid row whose w0[15:0] == the FULL key: duplicate ->
 *     -0xfa4), vlan_entry_write @0x39768 (the first row without w0[31]: w0 = b31 | (old & 0x7fff0000) | key & 0xffff),
 *     vlan_recompute_last @0x39888 (w0[30] on the last valid row of the segment only).
 *   - FIO_GPE_VLAN_TAGGING_FILTER_DELETE 0x8004055c -> gpe_vlan_tagging_filter_delete @0x34bb8: index >= 0x80 -> -5; w1[31]
 *     clear -> -0xbc3; gpe_vlan_segment_delete @0x33cc4 (each row of the segment written zero, the block freed); the header
 *     written zero.
 * MODEL LIMITS (INFERENCE): every COP write succeeds (result 8); the tables start all-zero (cop_table_init) — rows the driver's
 * own init or the bring-up writes before omcid are NOT here; the PE tables (bridge port 0x41, LAN port 0x43) are what omcid's
 * TABLE_ENTRY_SET wrote, the firmware's own changes to them are not modelled. */
#define ST_TF_CREATE 0xc118055bu
#define ST_TF_DELETE 0x8004055cu
static int g_chip_on = -1;
static unsigned char g_vseg[256];         /* vlan_seg_array (oracle ctrl+0x13408): a block's size at row >> 2, 0 = free */
static int st_chip_on(void)
{
	if (g_chip_on < 0) {
		char t[4];
		g_chip_on = rd("/fix/state/chip", t, sizeof t) >= 0;
	}
	return g_chip_on;
}

static u32 ch_rd(u32 id, u32 idx, u32 w)
{
	u32 s = st_tbl_slot(id, idx, 0);
	return s == 0xffffffffu ? 0u : g_tbl[s].data[w];
}

static void ch_wr(u32 id, u32 idx, const u32 *d, u32 n)  /* one COP entry write: the words given, the rest of the entry 0 */
{
	u32 s = st_tbl_slot(id, idx, 1);
	if (s == 0xffffffffu) return;
	for (u32 w = 0; w < 8u; w++) g_tbl[s].data[w] = w < n ? d[w] : 0u;
}

static int ch_seg_create(u32 size, u32 *out)
{
	if (size - 1u >= 64u) return ST_EPARAM;
	if (size & 3u) size = (size & ~3u) + 4u;
	for (u32 pos = 0; pos < 0x400u; ) {
		if (g_vseg[pos >> 2]) { pos += g_vseg[pos >> 2]; continue; }
		int ok = 1;
		for (u32 k = 0; k < size; k++) {
			if (pos + k >= 0x400u) return -0xfa3;
			if (ch_rd(0x12, pos + k, 0) & 0x80000000u) { ok = 0; break; }
		}
		if (!ok) { pos += 4; continue; }
		g_vseg[pos >> 2] = (unsigned char)size;
		for (u32 k = 0; k < size; k++) { u32 z = 0; ch_wr(0x12, pos + k, &z, 1); }
		*out = pos;
		return 0;
	}
	return -0xfa3;
}

static int ch_entry_add(u32 seg, u32 key)
{
	u32 count = g_vseg[(seg >> 2) & 0xffu], last = 0xffffffffu;
	if (seg >= 0x400u) return ST_EPARAM;
	if (!count) return ST_ENOTAV;
	for (u32 i = seg; i < seg + count; i++) {               /* vlan_lookup */
		u32 d = ch_rd(0x12, i, 0);
		if ((d & 0x80000000u) && (d & 0xffffu) == key) return -0xfa4;
	}
	u32 i = seg;
	for (; i < seg + count; i++) {                          /* vlan_entry_write */
		u32 d = ch_rd(0x12, i, 0);
		if (!(d & 0x80000000u)) {
			u32 v = 0x80000000u | (d & 0x7fff0000u) | (key & 0xffffu);
			ch_wr(0x12, i, &v, 1);
			break;
		}
	}
	if (i >= seg + count) return -0xfa3;
	for (i = seg; i < seg + count; i++)                     /* vlan_recompute_last */
		if (ch_rd(0x12, i, 0) & 0x80000000u) last = i;
	for (i = seg; i < seg + count; i++) {
		u32 d = ch_rd(0x12, i, 0);
		d = i == last ? (d | 0x40000000u) : (d & ~0x40000000u);
		ch_wr(0x12, i, &d, 1);
	}
	return 0;
}

static int ch_tf_create(const unsigned char *in, u32 got, u32 *out_idx)
{
	u32 iw[70], idx, seg = 0;
	int rc;
	for (u32 k = 0; k < 70u; k++) iw[k] = 4u * k + 4u <= got ? be32(in + 4 * k) : 0u;
	if (iw[1] >= 0x40u) return ST_EPARAM;
	for (idx = 0; idx < 0x80u; idx++)
		if (!(ch_rd(0x11, idx, 1) & 0x80000000u)) break;
	if (idx >= 0x80u) return ST_ENOTAV;
	rc = ch_seg_create(iw[1], &seg);
	if (rc) return rc;
	for (u32 k = 0; k < iw[1]; k++) {
		rc = ch_entry_add(seg, iw[2 + k]);
		if (rc) return rc;
	}
	u32 d[2] = { ch_rd(0x11, idx, 0), ch_rd(0x11, idx, 1) };
	d[0] = (d[0] & ~((1u << 19) | (1u << 18) | (1u << 17) | 0xffffu)) | (iw[66] & 0xffffu) | ((iw[67] & 1u) << 19) |
	       ((iw[68] & 1u) << 18) | ((iw[69] & 1u) << 17);
	d[1] = (d[1] & ~(0x80000000u | (0x3fffu << 16))) | 0x80000000u | ((seg & 0x3fffu) << 16);
	ch_wr(0x11, idx, d, 2);
	*out_idx = idx;
	return 0;
}

static int ch_tf_delete(u32 idx)
{
	if (idx >= 0x80u) return ST_EPARAM;
	u32 d1 = ch_rd(0x11, idx, 1);
	if (!(d1 & 0x80000000u)) return ST_ENOTAV;
	u32 seg = (d1 >> 16) & 0x3fffu;
	if (seg >= 0x400u) return ST_EPARAM;
	if (seg & 3u) return -0x10a0;
	u32 count = g_vseg[seg >> 2];
	if (!count) return ST_ENOTAV;
	for (u32 k = 0; k < count; k++) { u32 z = 0; ch_wr(0x12, seg + k, &z, 1); }
	g_vseg[seg >> 2] = 0;
	u32 z2[2] = { 0, 0 };
	ch_wr(0x11, idx, z2, 2);
	return 0;
}

/* the ext-VLAN SET's rows (eb = the request's 1042 bytes, zero beyond what was copied in); returns the handler's result */
static int ch_ext_vlan_rows(const unsigned char *eb)
{
	u32 idx = be32(eb), maxv = be32(eb + 4), num = (u32)eb[0x410] << 8 | eb[0x411];
	u32 e0 = be32(eb + 8), e1 = be32(eb + 12), ptr = (e1 >> 16) & 0x3fffu, v, t[2] = { 0, 0 };
	if (idx >= 128u || maxv > 64u || num > maxv) return ST_EPARAM;
	if (ptr % 2u) return -0x10a0;
	if (ptr >= 1024u || ptr + maxv > 1024u) return ST_EPARAM;
	u32 row[2] = { e0, e1 };
	ch_wr(0x29, idx, row, 2);
	for (v = 0; v < maxv; v++) {
		u32 r[2] = { 0, 0 };
		if (v < num) { r[0] = be32(eb + 16 + 8 * v); r[1] = (be32(eb + 20 + 8 * v) | 0x80000000u) & ~0x40000000u; }
		if ((int)v >= (int)num - 1) r[1] |= 0x40000000u;
		ch_wr(0x2a, ptr + v, r, 2);
		t[0] = t[1] = 0;
		if (v < num) { t[0] = be32(eb + 0x210 + 8 * v); t[1] = be32(eb + 0x214 + 8 * v) | 0x80000000u; }
		ch_wr(0x2b, ptr + v, t, 2);
	}
	if (maxv && ((ptr + maxv) & 1u)) {                      /* the padding row: the union after the loop holds the treatment */
		u32 p[2] = { t[0], t[1] & ~0xc0000000u };
		ch_wr(0x2a, ptr + maxv, p, 2);
	}
	return 0;
}

/* the driver's ioctl entry for a GPON fd: rc 0 or -errno (the caller maps it to its ABI) */
static int core_ioctl(int fd, u32 req, void *uarg)
{
	int dev = core_dev(fd);
	const char *dname = dev_names[dev];
	u32 x[3] = { 0, 0, 0 };
	int hfault;

	if (g_wedged[fd])
		core_wedge_block(fd, req);
	if (!g_mode_read) load_mode();
	hfault = uarg ? UCOPY_IN(x, uarg, 12) : -EFAULT_;   /* 0x4c268: the header; a fault leaves it as it was (zeros) */
	if (hfault) { x[0] = x[1] = x[2] = 0; }
	char *p = (char *)UPTR(x[2]);
	u32 xlen = x[1];

	if (dev == DEV_ONU && req == FIO_ONU_EVENT_FIFO) {
		ev_fifo(fd, x);
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}
	if (dev == DEV_ONU && req == FIO_GPE_OMCI_SEND) {
		omci_send(x);
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}

	u32 seq = next_seq();
	char rec[2 * IN_CAP_MAX + 200]; int rn = 0;

	if (dev == DEV_ONU && req == FIO_ONU_EVENT_ENABLE_SET) {
		int r = ev_enable(fd, x, seq);
		if (r < 0) return r;                     /* 0x4c72c: no copy-back */
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}

	if (req == CLI_ONU || req == CLI_OPTIC) {
		/* --- CLI arm (as fakedev): hdr.length + 1 bytes in from p_data (0x4c46c..0x4c49c) --- */
		char cmd[4100];
		u32 in = xlen + 1u < sizeof cmd ? xlen + 1u : (u32)sizeof cmd;
		int f = p ? UCOPY_IN(cmd, p, in) : -EFAULT_;
		if (f) in = 0;
		cmd[in < sizeof cmd ? in : sizeof cmd - 1] = 0;
		char verb[64]; int v = 0;
		while (cmd[v] && cmd[v] != ' ' && v < (int)sizeof verb - 1) { verb[v] = cmd[v]; v++; }
		verb[v] = 0;
		appu(rec, &rn, sizeof rec, seq); app(rec, &rn, sizeof rec, " "); app(rec, &rn, sizeof rec, dname);
		app(rec, &rn, sizeof rec, " cli verb="); app(rec, &rn, sizeof rec, verb);
		app(rec, &rn, sizeof rec, " text=["); app(rec, &rn, sizeof rec, cmd); app(rec, &rn, sizeof rec, "]");
		if (f) core_app_fault(rec, &rn, sizeof rec, x[2]);
		app(rec, &rn, sizeof rec, "\n");
		writeall("/out/ioctl.log", rec, rn);
		char path[160], out[4096]; int pn = 0;
		app(path, &pn, sizeof path, "/fix/cli/"); app(path, &pn, sizeof path, dname);
		app(path, &pn, sizeof path, "."); app(path, &pn, sizeof path, verb); app(path, &pn, sizeof path, ".txt");
		sl r = rd(path, out, sizeof out - 1);
		if (r < 0) { const char *e = "errorcode=-1 "; r = slen(e); for (int i = 0; i <= (int)r; i++) out[i] = e[i]; }
		else out[r] = 0;
		if (p) UCOPY_OUT(p, out, (u32)r + 1u);
		x[1] = (u32)r + 1; x[0] = 0;
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}

	/* --- typed arm --- */
	u32 size = IOC_SIZE(req);
	int is_write = (IOC_DIR(req) & 4) != 0;     /* _IOW / _IOWR: userspace provides data */
	int is_read = (IOC_DIR(req) & 2) != 0;      /* _IOR / _IOWR: the driver copies data back */
	unsigned char inb[IN_CAP_MAX];   /* recorded up to g_incap (512 B; --in-cap N), up to IN_CAP_MAX with the opt-in ext-VLAN state */
	u32 lim = 0;
	int f = 0;
	appu(rec, &rn, sizeof rec, seq); app(rec, &rn, sizeof rec, " "); app(rec, &rn, sizeof rec, dname);
	app(rec, &rn, sizeof rec, " req=0x"); apph(rec, &rn, sizeof rec, (u32)req);
	app(rec, &rn, sizeof rec, " size="); appu(rec, &rn, sizeof rec, size);
	app(rec, &rn, sizeof rec, " len="); appu(rec, &rn, sizeof rec, xlen);
	if (is_write && p) {
		u32 cap = st_ev_on() ? (u32)sizeof inb : g_incap;
		lim = size; if (xlen && xlen < lim) lim = xlen; if (lim > cap) lim = cap;
		f = UCOPY_IN(inb, p, lim);
		app(rec, &rn, sizeof rec, " in=");
		if (!f) for (u32 i = 0; i < lim; i++) appb(rec, &rn, sizeof rec, inb[i]);
	}
	if (hfault) app(rec, &rn, sizeof rec, " FAULT header");
	else if (f) core_app_fault(rec, &rn, sizeof rec, x[2]);
	app(rec, &rn, sizeof rec, "\n");
	writeall("/out/ioctl.log", rec, rn);
	if (dev == DEV_ONU && (u32)req == 0x8020010bu && is_write && p && !f)
		dl_test_mode(inb, lim);                  /* TASKS #622: the download test mode (above) */

	/* the EXT-VLAN arms (opt-in, above) */
	if (dev == DEV_ONU && ((u32)req == ST_EV_GET || (u32)req == ST_EV_SET) && !g_fuzz && st_ev_on()) {
		static unsigned char eb[ST_EV_SZ];
		u32 got = (u32)req == ST_EV_GET ? 4u : 1042u;
		int rc = 0;
		if (xlen < got) got = xlen;
		while (__atomic_exchange_n(&g_st_lock, 1, __ATOMIC_ACQUIRE))
			sleep_ms(0);
		for (u32 i = 0; i < ST_EV_SZ; i++) eb[i] = 0;
		if (!(got && p && !UCOPY_IN(eb, p, got))) got = 0;
		u32 idx = got >= 4 ? be32(eb) : 0;
		if (idx >= 128u) {
			rc = ST_EPARAM;
		} else if ((u32)req == ST_EV_SET) {
			if (st_chip_on())             /* THE CHIP STATE (W961): the driver's checks and its rows; stored only on success */
				rc = ch_ext_vlan_rows(eb);
			if (rc == 0)
				for (u32 i = 0; i < ST_EV_SZ; i++) g_ev[idx][i] = i < got ? eb[i] : g_ev[idx][i];
		} else {
			for (u32 i = 4; i < ST_EV_SZ; i++) eb[i] = g_ev[idx][i];
		}
		__atomic_store_n(&g_st_lock, 0, __ATOMIC_RELEASE);
		if (p && is_read) UCOPY_OUT(p, eb, ST_EV_SZ);
		x[0] = (u32)rc;
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}

	/* the tagging-filter arms of THE CHIP STATE (W961, opt-in, above): min(hdr.length, 280) in; CREATE answers the header index
	 * (size_out 4) whatever the result, as the dispatcher copies size_out back for a READ id (0x4c11c) */
	if (dev == DEV_ONU && ((u32)req == ST_TF_CREATE || (u32)req == ST_TF_DELETE) && !g_fuzz && st_chip_on()) {
		static unsigned char tb[280];
		u32 got = (u32)req == ST_TF_CREATE ? 280u : 4u, oi = 0;
		int rc;
		if (xlen < got) got = xlen;
		for (u32 i = 0; i < sizeof tb; i++) tb[i] = 0;
		if (!(got && p && !UCOPY_IN(tb, p, got))) got = 0;
		while (__atomic_exchange_n(&g_st_lock, 1, __ATOMIC_ACQUIRE))
			sleep_ms(0);
		if (!g_st_ready) st_init();
		rc = (u32)req == ST_TF_CREATE ? ch_tf_create(tb, got, &oi) : ch_tf_delete(got >= 4 ? be32(tb) : 0u);
		__atomic_store_n(&g_st_lock, 0, __ATOMIC_RELEASE);
		if ((u32)req == ST_TF_CREATE && p) {
			unsigned char ob[4];
			put_be32(ob, rc == 0 ? oi : be32(tb));      /* out[0] untouched unless the header write succeeded (@0x39d78) */
			UCOPY_OUT(p, ob, 4);
		}
		x[0] = (u32)rc;
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}

	/* the LINE arms (opt-in, above) */
	if (dev == DEV_ONU && ((u32)req == ST_LINE_GET || (u32)req == ST_LINE_SET) && !g_fuzz && st_line_on()) {
		unsigned char lb[4] = { 0, 0, 0, 0 };
		if ((u32)req == ST_LINE_SET) {
			if (xlen >= 4u && p && !UCOPY_IN(lb, p, 4))
				g_line = be32(lb) != 0;
		} else {
			put_be32(lb, g_line);
			if (p && is_read) UCOPY_OUT(p, lb, 4);
		}
		x[0] = 0;
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}

	/* the STATEFUL arms (phase 3b, above): min(hdr.length, size_in) bytes in, the handler's result as hdr.error, size_out
	 * (= IOC_SIZE for every modelled request) back for a READ id whatever the result (0x4c11c) */
	if (dev == DEV_ONU && st_modelled((u32)req) && !g_fuzz &&
	    !(((u32)req == ST_TBL_GET || (u32)req == ST_TBL_READ) && !(lim >= 4 && !f && st_tbl_indexed(be32(inb))))) {
		unsigned char ob[0x54];
		u32 size_in = ((u32)req == ST_TCONT_GET || (u32)req == ST_GEM_GET) ? 4u :
			      ((u32)req == ST_TBL_GET || (u32)req == ST_TBL_READ) ? 0x30u : size;
		u32 got = xlen < size_in ? xlen : size_in;
		for (u32 i = 0; i < sizeof ob; i++) ob[i] = 0;
		if (got && p && !UCOPY_IN(ob, p, got < sizeof ob ? got : (u32)sizeof ob)) { /* copied */ }
		else got = 0;
		int rc = st_ioctl((u32)req, ob, got);
		if (p && is_read) UCOPY_OUT(p, ob, size < sizeof ob ? size : (u32)sizeof ob);
		x[0] = (u32)rc;
		{
			char path[160]; int pn = 0; char fb[32];
			app(path, &pn, sizeof path, "/fix/force/"); apph(path, &pn, sizeof path, (u32)req);
			sl r = rd(path, fb, sizeof fb - 1);
			if (r > 0) {
				fb[r] = 0; int i = 0, neg = 0; long e = 0;
				if (fb[0] == '-') { neg = 1; i = 1; }
				while (fb[i] >= '0' && fb[i] <= '9') e = e * 10 + (fb[i++] - '0');
				x[0] = (u32)(neg ? -e : e);
			}
		}
		if (uarg) UCOPY_OUT(uarg, x, 12);
		return 0;
	}

	/* reply: size bytes into p_data, READ directions only */
	if (p && size && is_read) {
		char rep[KBUF];
		u32 sz = size < KBUF ? size : KBUF;
		if (g_fuzz) {
			for (u32 i = 0; i < sz; i++) rep[i] = (char)(prng(g_seed ^ (u32)req ^ (seq << 20), i) & 0xff);
		} else {
			/* an _IOWR whose first in-word is an index (LAN port, queue, ...) may have a per-index fixture
			 * /fix/ior/<req>.<index hex>.bin; else (and for _IOR) /fix/ior/<req>.bin; else zeros */
			char path[160]; int pn = 0;
			char buf[KBUF];
			sl r = -1;
			if (is_write && size >= 4 && lim >= 4 && !f) {
				app(path, &pn, sizeof path, "/fix/ior/"); apph(path, &pn, sizeof path, (u32)req);
				app(path, &pn, sizeof path, "."); apph(path, &pn, sizeof path, be32(inb));
				app(path, &pn, sizeof path, ".bin");
				r = rd(path, buf, sizeof buf);
			}
			if (r < 0) {
				pn = 0;
				app(path, &pn, sizeof path, "/fix/ior/"); apph(path, &pn, sizeof path, (u32)req);
				app(path, &pn, sizeof path, ".bin");
				r = rd(path, buf, sizeof buf);
			}
			for (u32 i = 0; i < sz; i++) rep[i] = (i < (u32)(r > 0 ? r : 0)) ? buf[i] : 0;
		}
		UCOPY_OUT(p, rep, sz);
	}
	/* forced error? /fix/force/<reqhex> holds a decimal int for x.error */
	x[0] = 0;
	{
		char path[160]; int pn = 0; char fb[32];
		app(path, &pn, sizeof path, "/fix/force/"); apph(path, &pn, sizeof path, (u32)req);
		sl r = rd(path, fb, sizeof fb - 1);
		if (r > 0) {
			fb[r] = 0; int i = 0, neg = 0; long e = 0;
			if (fb[0] == '-') { neg = 1; i = 1; }
			while (fb[i] >= '0' && fb[i] <= '9') e = e * 10 + (fb[i++] - '0');
			x[0] = (u32)(neg ? -e : e);
		}
	}
	if (uarg) UCOPY_OUT(uarg, x, 12);
	return 0;
}
