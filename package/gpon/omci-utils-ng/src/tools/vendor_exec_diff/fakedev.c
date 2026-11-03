/* SPDX-License-Identifier: GPL-2.0-only */
/* fakedev.c - TEST ONLY: the GPON fake-device core, injected into a vendor CLI's DT_NEEDED slot (W761 sec 11.2).
 * Freestanding (raw o32 syscalls, as clishim.c). Exports open+close+ioctl; everything else goes to the real syscall.
 * It RECORDS every GPON ioctl and ANSWERS it from a fixture dir, so a vendor run is drive-record-compare-able.
 *
 * GPON = an ioctl on a fd that was open()ed for /dev/onu0 or /dev/optic0 (tracked here); every other ioctl
 * (TCGETS, TIOCGWINSZ, SIOCxxx, ...) is passed to the real syscall. The vendor tools wrap EVERY driver call in the
 * 12-byte exchange struct {int error; u32 length; char p_data-ptr} (W761 sec 5/6), so arg -> that struct.
 *   CLI arm (req == 0x200001ff onu, 0x2000c864 optic): p_data = the command text; record "cli"; reply text from
 *     FIX/cli/<dev>.<verb>.txt copied over p_data, length=n+1, error=0; missing file -> "errorcode=-1 ".
 *   typed arm (_IOR/_IOW/_IOWR): record req + _IOC_SIZE; for a WRITE direction also the in-bytes; for a READ direction reply = _IOC_SIZE
 *     bytes written to p_data, from FIX/ior/<reqhex>.bin in fixed mode, or a seeded PRNG keyed on (seed,req,seq)
 *     in fuzz mode (identical for both sides because the key is). error forced from FIX/force/<reqhex> if present:
 *     "<err>" fails every call, "<err>@<N>" only the N-th call of that request in this process (0-based, W843).
 *     FIX/epoch: a change of its content restarts both per-request counters (.seq and @N) from 0 (W843).
 *     FIX/ior/<reqhex>.seq (fixed mode, before .bin): N replies of _IOC_SIZE bytes back to back; the k-th answer to that
 *     request in this process is reply k mod N (a per-request counter; W835: ocal's 5-sample averaging needs samples
 *     that differ). OUR side's fake devices take both rules from tests/fakedev_reply.h (ocal_sim.c, optic_sim.c,
 *     top_sim.c — W843).
 * Record line: "<seq> <dev> req=0x<hex> size=<n> len=<x.length>[ in=<hex>]\n" -> OUT/ioctl.log (append).
 * Config files (all inside the chroot): FIX=/fix, OUT=/out, /fix/mode = "fixed" or "fuzz <seed>".
 */
typedef unsigned int u32;
typedef long sl;

/* the vendor tools are uClibc programs: a wrapper that fails must return -1 and set THEIR errno (2026-10-13: open/close
 * returned the raw -errno, so a caller testing `fd < 0` worked but perror/errno read stale values) */
extern int *__errno_location(void);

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
#define NR_read 4003
#define NR_write 4004
#define NR_open 4005
#define NR_close 4006
#define NR_ioctl 4054
#define O_WRONLY 1
#define O_RDONLY 0
#define O_APPEND 0x8
#define O_CREAT 0x100

#define CLI_ONU 0x200001ffUL
#define CLI_OPTIC 0x2000c864UL

/* MIPS _IOC: dir bits 31:29 (NONE=1 READ=2 WRITE=4), size bits 28:16 */
#define IOC_DIR(r) (((r) >> 29) & 7)
#define IOC_SIZE(r) (((r) >> 16) & 0x1fff)

static int gfd[64];     /* fd -> 1 onu, 2 optic, 0 not GPON */
static u32 g_seq;

static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static void app(char *d, int *n, int cap, const char *s) { while (*s && *n < cap - 1) d[(*n)++] = *s++; d[*n] = 0; }
static void apph(char *d, int *n, int cap, u32 v)
{
	char t[9]; int k = 0;
	do { int q = v & 0xf; t[k++] = q < 10 ? '0' + q : 'a' + q - 10; } while (v >>= 4);
	while (k && *n < cap - 1) d[(*n)++] = t[--k];
	d[*n] = 0;
}
static void appu(char *d, int *n, int cap, u32 v)
{
	char t[12]; int k = 0;
	do t[k++] = '0' + v % 10; while (v /= 10);
	while (k && *n < cap - 1) d[(*n)++] = t[--k];
	d[*n] = 0;
}

static sl rd(const char *p, char *b, int cap)
{
	sl fd = sc3(NR_open, (sl)p, O_RDONLY, 0), n;
	if (fd < 0) return -1;
	n = sc3(NR_read, fd, (sl)b, cap);
	sc3(NR_close, fd, 0, 0);
	return n;
}

/* the per-request answer counter behind FIX/ior/<reqhex>.seq (32 distinct requests; later ones always read reply 0) */
static u32 g_sq_req[32], g_sq_cnt[32];
static u32 seq_next(u32 req)
{
	for (int i = 0; i < 32; i++) {
		if (g_sq_req[i] == req) return g_sq_cnt[i]++;
		if (!g_sq_req[i]) { g_sq_req[i] = req; g_sq_cnt[i] = 1; return 0; }
	}
	return 0;
}

/* the per-request CALL counter behind FIX/force "<err>@<N>" (every typed call counts; 32 distinct requests, as above) */
static u32 g_fc_req[32], g_fc_cnt[32];

/* FIX/epoch: when its content differs from the last typed call's, both per-request counters start again from 0 (W843:
 * one long-lived daemon runs case after case, each "from the start"). */
static char g_epoch[32];
static void epoch_check(void)
{
	char e[32];
	sl n = rd("/fix/epoch", e, sizeof e - 1);
	if (n < 0) n = 0;
	e[n] = 0;
	int same = 1;
	for (int i = 0; i <= (int)n; i++) if (e[i] != g_epoch[i]) { same = 0; break; }
	if (same) return;
	for (int i = 0; i <= (int)n; i++) g_epoch[i] = e[i];
	for (int i = 0; i < 32; i++) { g_sq_req[i] = g_sq_cnt[i] = 0; g_fc_req[i] = g_fc_cnt[i] = 0; }
}
static u32 call_next(u32 req)
{
	for (int i = 0; i < 32; i++) {
		if (g_fc_req[i] == req) return g_fc_cnt[i]++;
		if (!g_fc_req[i]) { g_fc_req[i] = req; g_fc_cnt[i] = 1; return 0; }
	}
	return 0;
}

static void writeall(const char *path, const char *b, int n)
{
	sl fd = sc3(NR_open, (sl)path, O_WRONLY | O_CREAT | O_APPEND, 0644);
	if (fd >= 0) { sc3(NR_write, fd, (sl)b, n); sc3(NR_close, fd, 0, 0); }
}

/* goi_table_set (0x800ac905) carries {u32 type; u16 count; u32 ptr} — the rows are OUT OF BAND, at ptr in the caller's
 * heap. When /fix/tblset exists (W845: cases/ocal.py's ocal_optic_drv_init, the one fakedev user sending tables) the
 * rows are dumped as optic_shim.c / optic_sim.c dump them: /out/tableset.log "S <type> <count> <hex, 2 chars a byte>\n",
 * 16-byte rows for type 3, else 6. OUR side (ocal_sim.c) writes the same line. Dereferencing ptr is valid: this shim
 * runs in the caller's own process. */
static void tblset_dump(const char *p)
{
	const unsigned char *b = (const unsigned char *)p;
	u32 type = (u32)b[0] << 24 | (u32)b[1] << 16 | (u32)b[2] << 8 | b[3];
	u32 count = (u32)b[4] << 8 | b[5];
	const unsigned char *rows = (const unsigned char *)((u32)b[6] << 24 | (u32)b[7] << 16 | (u32)b[8] << 8 | b[9]);
	u32 n = count * (type == 3 ? 16u : 6u);
	if (count > 4096) n = 0;
	char line[600]; int ln = 0;
	app(line, &ln, sizeof line, "S "); appu(line, &ln, sizeof line, type);
	app(line, &ln, sizeof line, " "); appu(line, &ln, sizeof line, count); app(line, &ln, sizeof line, " ");
	for (u32 i = 0; i < n && rows; i++) {
		static const char hx[] = "0123456789abcdef";
		line[ln++] = hx[rows[i] >> 4];
		line[ln++] = hx[rows[i] & 15];
		if (ln > 500) { writeall("/out/tableset.log", line, ln); ln = 0; }
	}
	line[ln++] = '\n';
	writeall("/out/tableset.log", line, ln);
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
static void load_mode(void)
{
	char b[64]; int i = 0;
	g_mode_read = 1;
	sl n = rd("/fix/mode", b, sizeof b - 1);
	if (n <= 0) return;
	b[n] = 0;
	if (b[0] == 'f' && b[1] == 'u') {   /* fuzz <seed> */
		g_fuzz = 1;
		while (b[i] && b[i] != ' ') i++;
		while (b[i] == ' ') i++;
		u32 s = 0;
		while (b[i] >= '0' && b[i] <= '9') s = s * 10 + (b[i++] - '0');
		g_seed = s;
	}
}

__attribute__((visibility("default"))) int open(const char *path, int flags, int mode);
int open(const char *path, int flags, int mode)
{
	int fd = (int)sc3(NR_open, (sl)path, flags, mode);
	if (fd < 0) { *__errno_location() = -fd; return -1; }
	if (fd < 64) {
		int d = 0;
		if (path[0] == '/' && path[1] == 'd' && path[2] == 'e' && path[3] == 'v' && path[4] == '/') {
			const char *p = path + 5;
			if (p[0] == 'o' && p[1] == 'n' && p[2] == 'u' && p[3] == '0' && !p[4]) d = 1;
			else if (p[0] == 'o' && p[1] == 'p' && p[2] == 't' && p[3] == 'i' && p[4] == 'c' && p[5] == '0' && !p[6]) d = 2;
		}
		gfd[fd] = d;
	}
	return fd;
}

__attribute__((visibility("default"))) int close(int fd);
int close(int fd)
{
	if (fd >= 0 && fd < 64) gfd[fd] = 0;
	int r = (int)sc3(NR_close, fd, 0, 0);
	if (r < 0) { *__errno_location() = -r; return -1; }
	return r;
}

__attribute__((visibility("default"))) int ioctl(int fd, unsigned long req, void *arg);
int ioctl(int fd, unsigned long req, void *arg)
{
	int dev = (fd >= 0 && fd < 64) ? gfd[fd] : 0;
	if (!dev) {                                                 /* not a GPON fd: terminal/socket ioctls */
		int r = (int)sc3(NR_ioctl, fd, (sl)req, (sl)arg);
		if (r < 0) { *__errno_location() = -r; return -1; }
		return r;
	}
	if (!g_mode_read) load_mode();

	u32 *x = arg;
	char *p = (char *)(x ? x[2] : 0);
	u32 xlen = x ? x[1] : 0;
	const char *dname = dev == 1 ? "onu" : "optic";
	u32 seq = g_seq++;
	char rec[1200]; int rn = 0;

	if (req == CLI_ONU || req == CLI_OPTIC) {
		/* --- CLI arm --- */
		char verb[64]; int v = 0;
		while (p && p[v] && p[v] != ' ' && v < (int)sizeof verb - 1) { verb[v] = p[v]; v++; }
		verb[v] = 0;
		appu(rec, &rn, sizeof rec, seq); app(rec, &rn, sizeof rec, " "); app(rec, &rn, sizeof rec, dname);
		app(rec, &rn, sizeof rec, " cli verb="); app(rec, &rn, sizeof rec, verb);
		app(rec, &rn, sizeof rec, " text=["); if (p) app(rec, &rn, sizeof rec, p); app(rec, &rn, sizeof rec, "]\n");
		writeall("/out/ioctl.log", rec, rn);
		char path[160], out[4096]; int pn = 0;
		app(path, &pn, sizeof path, "/fix/cli/"); app(path, &pn, sizeof path, dname);
		app(path, &pn, sizeof path, "."); app(path, &pn, sizeof path, verb); app(path, &pn, sizeof path, ".txt");
		sl r = rd(path, out, sizeof out - 1);
		if (r < 0) { const char *e = "errorcode=-1 "; r = slen(e); for (int i = 0; i <= (int)r; i++) out[i] = e[i]; }
		else out[r] = 0;
		if (p) for (int i = 0; i <= (int)r; i++) p[i] = out[i];
		x[1] = (u32)r + 1;
		x[0] = 0;
		return 0;
	}

	/* --- typed arm --- */
	epoch_check();
	u32 size = IOC_SIZE(req);
	int is_write = (IOC_DIR(req) & 4) != 0;     /* _IOW / _IOWR: userspace provides data */
	int is_read = (IOC_DIR(req) & 2) != 0;      /* _IOR / _IOWR: the driver copies data back (an _IOW never does) */
	appu(rec, &rn, sizeof rec, seq); app(rec, &rn, sizeof rec, " "); app(rec, &rn, sizeof rec, dname);
	app(rec, &rn, sizeof rec, " req=0x"); apph(rec, &rn, sizeof rec, (u32)req);
	app(rec, &rn, sizeof rec, " size="); appu(rec, &rn, sizeof rec, size);
	app(rec, &rn, sizeof rec, " len="); appu(rec, &rn, sizeof rec, xlen);
	if (is_write && p) {
		app(rec, &rn, sizeof rec, " in=");
		u32 lim = size; if (xlen && xlen < lim) lim = xlen; if (lim > 512) lim = 512;
		for (u32 i = 0; i < lim; i++) apph(rec, &rn, sizeof rec, (unsigned char)p[i]);
	}
	app(rec, &rn, sizeof rec, "\n");
	writeall("/out/ioctl.log", rec, rn);
	if (req == 0x800ac905u && p && size == 10 && rd("/fix/tblset", rec, 1) >= 0) tblset_dump(p);

	/* reply: size bytes into p_data — only for a READ direction (2026-10-13: an _IOW used to get its caller's own
	 * buffer overwritten with the fixture/zeros, which the real driver never does) */
	if (p && size && is_read) {
		if (g_fuzz) {
			for (u32 i = 0; i < size; i++) p[i] = (char)(prng(g_seed ^ (u32)req ^ (seq << 20), i) & 0xff);
		} else {
			char path[160]; int pn = 0;
			char buf[4096];
			u32 off = 0;
			app(path, &pn, sizeof path, "/fix/ior/"); apph(path, &pn, sizeof path, (u32)req);
			app(path, &pn, sizeof path, ".seq");
			sl r = rd(path, buf, sizeof buf);
			if (r >= (sl)size) {
				off = (seq_next((u32)req) % ((u32)r / size)) * size;
			} else {
				pn = 0;
				app(path, &pn, sizeof path, "/fix/ior/"); apph(path, &pn, sizeof path, (u32)req);
				app(path, &pn, sizeof path, ".bin");
				r = rd(path, buf, sizeof buf);
			}
			for (u32 i = 0; i < size; i++) p[i] = (off + i < (u32)(r > 0 ? r : 0)) ? buf[off + i] : 0;
		}
	}
	/* forced error? /fix/force/<reqhex> holds "<err>" (x.error on every call) or "<err>@<N>" (only the N-th call of this
	 * request in this process, 0-based — W843). Every call is counted, forced or not. */
	{
		u32 call = call_next((u32)req);
		char path[160]; int pn = 0; char fb[32];
		app(path, &pn, sizeof path, "/fix/force/"); apph(path, &pn, sizeof path, (u32)req);
		sl r = rd(path, fb, sizeof fb - 1);
		if (r > 0) {
			fb[r] = 0; int i = 0, neg = 0; long e = 0; int hit = 1;
			if (fb[0] == '-') { neg = 1; i = 1; }
			while (fb[i] >= '0' && fb[i] <= '9') e = e * 10 + (fb[i++] - '0');
			if (fb[i] == '@') {
				u32 at = 0;
				i++;
				while (fb[i] >= '0' && fb[i] <= '9') at = at * 10 + (u32)(fb[i++] - '0');
				hit = (at == call);
			}
			if (hit) {
				x[0] = (u32)(neg ? -e : e);
				return 0;
			}
		}
	}
	x[0] = 0;
	return 0;
}
