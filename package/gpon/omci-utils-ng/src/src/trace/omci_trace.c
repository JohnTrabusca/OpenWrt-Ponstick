/* SPDX-License-Identifier: GPL-2.0-only */
/* omci_trace.c — the OMCI recording's reader (TASKS #486 P1, DESIGN_COMPAT_ASSISTANT.md §2.3; TASKS #632 N2.6).
 *
 *   omci_trace [--json | --assist | --pcap FILE | --raw] [--mask | --no-mask] [--since SEQ] [--last N] [--file PATH]
 *
 * Reads /var/run/omci-ng/omci.log (OUR omcid's own log, src/common/omci_log.h: format 3) READ-ONLY and prints the records it
 * holds, oldest first: text (default), one JSON document (--json), a libpcap file (--pcap FILE, "-" = stdout) or one hex line
 * per record (--raw). --assist (W714 P1, r626): the Connection Assistant's reading of the records — diagnose.uc trace_norm's
 * result, selected and normalised here (trace_dec.h "--assist"), so the engine parses ~10 % of the --json text and runs no
 * per-record ucode. --since SEQ keeps records whose seq is greater than SEQ (pass the last seq you saw); --last N the newest N.
 * --file reads another file: omcid's log, or lib_hook's version-2 ring (/var/run/omci-ng/trace on an image before N2.6, a
 * stall capture's copy of one) — both render the same way (trace_dec.h "TWO FORMATS, ONE OUTPUT" lists what format 3 adds).
 * Credentials (TASKS #521; DECISIONS D38): the recording keeps them; text / JSON / raw / pcap print them (text / JSON / raw
 * MARKED, trace_dec.h "THE MARKERS"), so the user sees everything on the unit. --mask blanks every byte of the CREDENTIAL tier
 * (the export: the logger's report, a download "for sharing"), in the message and in the before-image of a changed one.
 * Until W815 --pcap masked by default (--no-mask kept them): a mask inside the unit, gone with D38 — --no-mask is still
 * accepted and changes nothing.
 * Exit: 0 printed (also when the recording holds nothing, or recording is off: the header says so) · 2 a usage error (W855: it
 * was 1; --help is rc 0 on stdout) or no recording / not one this reader knows (never an empty success; callers read 2 as "no
 * recording": they never pass a bad argument) · 3 the output could not be written (said on stderr, W855).
 * Never writes the recording; never maps it writable. Memory: one copy of the recording's data (a consistent snapshot) and one
 * record. Notes: port_scoping/isp_compat/IMPL_P1_RECORDER.md. */
#include "trace_dec.h"
#include "str/str.h"
#include "parse/parse.h"
#include "io/io.h"
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/mman.h>

static struct trc_rec rec;
static char obuf[65536];      /* (a format-3 record of a 2 KB message renders to ~20 KB of JSON) */

#define USAGE_TEXT \
	"usage: omci_trace [--json | --assist | --pcap FILE | --raw] [--mask | --no-mask] [--since SEQ] [--last N]\n" \
	"                  [--file PATH]\n" \
	"  the OMCI messages omcid exchanged with the OLT (both directions, as sent), oldest first. Credentials are KEPT and\n" \
	"  MARKED: a text/raw line holding one ends with \"[secret]\", a JSON record or attribute holding one has\n" \
	"  \"secret\": true (the record's \"secret_mask\" marks its hex)\n" \
	"  --mask        blank every marked byte (for a report that leaves the unit); --no-mask: the default\n" \
	"  --json        one JSON document (records with decoded type, class, result, attributes)\n" \
	"  --assist      the records the Connection Assistant reads, as one JSON document\n" \
	"  --pcap FILE   a libpcap file (\"-\" = stdout) for Wireshark: one Ethernet frame per message, ethertype 0x88B5,\n" \
	"                the recorded bytes (with --mask the masked ones); the direction is in the MAC addresses\n" \
	"                (OLT 02:00:00:4f:4c:54, ONU 02:00:00:4f:4e:55). Wireshark needs an OMCI plugin for 0x88B5.\n" \
	"  --raw         seq clock_s dir len flags hex, one line per record\n" \
	"  --since SEQ   only records with seq > SEQ;  --last N  only the newest N\n" \
	"  --file PATH   read PATH instead of " OLOG_PATH " (an older image's recording is read too)\n" \
	"  exit 0 ok, 2 a usage error or no recording to read, 3 the output could not be written\n"

/* W855: --help on stdout (rc 0); a usage error names what was wrong and exits 2 (it reprinted the usage, rc 1) */
static int usage(void)
{
	io_write_str(2, USAGE_TEXT);
	return 2;
}

static int usage_bad(const char *what, const char *arg)
{
	dprintf(2, "omci_trace: %s%s%s\n", what, arg ? " " : "", arg ? arg : "");
	return usage();
}

/* W855: every failed write says so (r659: `--pcap /proc/version` exited 3 with no message) — once */
static const char *g_out_name = "the output";
static int out_failed(void)
{
	static bool said;
	int e = errno;
	if (!said)
		dprintf(2, "omci_trace: cannot write %s: %s\n", g_out_name, e ? strerror(e) : "the record does not fit");
	said = true;
	return 3;
}

/* write the buffer out when it is past half full (or at the end) */
static int flush(int fd, strbuf *sb, bool force)
{
	if (!sb_ok(sb)) { errno = 0; out_failed(); return -1; }
	if (!force && sb->len < sizeof obuf / 2u) return 0;
	errno = 0;
	if (sb->len && io_write_all(fd, sb->buf, sb->len) != (long)sb->len) { out_failed(); return -1; }
	sb_reset(sb);
	return 0;
}

static void get(const struct trc_src *src, u32 i, bool mask)
{
	trc_get(src, i, &rec);
	if (mask) trc_mask(&rec);
}

int main(int argc, char **argv, char **envp)
{
	const char *path = OLOG_PATH, *pcap = NULL;
	bool json = false, raw = false, assist = false, since_set = false, mask = false, no_mask = false;
	u32 since = 0, last = 0, i, wb;
	int fd, out = 1, r;
	struct stat st;
	struct trc_info inf;
	struct trc_src src;
	void *map, *work;
	strbuf sb;
	(void)envp;

	for (int k = 1; k < argc; k++) {
		const char *a = argv[k], *v = k + 1 < argc ? argv[k + 1] : NULL;
		if (str_eq(a, "--json")) json = true;
		else if (str_eq(a, "--assist")) assist = true;
		else if (str_eq(a, "--raw")) raw = true;
		else if (str_eq(a, "--mask")) mask = true;
		else if (str_eq(a, "--no-mask")) no_mask = true;
		else if (str_eq(a, "--pcap") && v) { pcap = v; k++; }
		else if (str_eq(a, "--file") && v) { path = v; k++; }
		else if (str_eq(a, "--since") && v) {
			if (parse_u32_full(v, 10, &since) != 0) return usage_bad("--since takes a record number 0 or more, not", v);
			since_set = true;
			k++;
		} else if (str_eq(a, "--last") && v) {
			if (parse_u32_full(v, 10, &last) != 0 || !last) return usage_bad("--last takes a count 1 or more, not", v);
			k++;
		} else if (str_eq(a, "--help") || str_eq(a, "-h")) {
			io_write_str(1, USAGE_TEXT);
			return 0;
		} else if (!v && (str_eq(a, "--pcap") || str_eq(a, "--file") || str_eq(a, "--since") || str_eq(a, "--last"))) {
			return usage_bad(a, "needs a value");
		} else {
			return usage_bad(a[0] == '-' ? "unknown option" : "unexpected argument", a);
		}
	}
	if ((json ? 1 : 0) + (raw ? 1 : 0) + (assist ? 1 : 0) + (pcap ? 1 : 0) > 1)
		return usage_bad("give only one of --json, --assist, --pcap, --raw", NULL);
	if (mask && no_mask) return usage_bad("give --mask or --no-mask, not both", NULL);
	(void)no_mask;                                       /* D38 (W815): a pcap is no longer masked by default */

	fd = open(path, O_RDONLY | O_CLOEXEC, 0);
	if (fd < 0) fd = -errno;
	if (fd < 0) {
		dprintf(2, "omci_trace: cannot open %s: %s; no OMCI recording (is omcid running?)\n", path, strerror(-fd));
		return 2;
	}
	if (fstat(fd, &st) || st.st_size < 64 || st.st_size > (s64)(64u << 20)) {
		close(fd);
		dprintf(2, "omci_trace: %s is not an OMCI recording (its size)\n", path);
		return 2;
	}
	map = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_SHARED, fd, 0);
	int me = map == MAP_FAILED ? errno : 0;
	close(fd);
	if (map == MAP_FAILED) {
		dprintf(2, "omci_trace: cannot read %s: %s\n", path, strerror(me));
		return 2;
	}
	wb = trc_work_bytes(map, (u64)st.st_size);
	work = wb ? mmap(NULL, wb, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0) : NULL;
	if (wb && work == MAP_FAILED) {
		dprintf(2, "omci_trace: cannot get %u bytes of memory for the copy\n", wb);
		return 2;
	}
	r = trc_load(map, (u64)st.st_size, work, wb, &src, &inf);
	if (r) {
		static const char *const why[] = { "", "too small", "bad magic", "another version", "another layout", "memory" };
		dprintf(2, "omci_trace: %s is not an OMCI recording this reader knows (%s)\n", path, why[-r]);
		return 2;
	}
	trc_select(&src, since_set, since, last);

	if (pcap) {
		static u8 b[TRC_PCAP_REC_MAX > TRC_PCAP_HDR ? TRC_PCAP_REC_MAX : TRC_PCAP_HDR];
		if (!str_eq(pcap, "-")) {
			out = open(pcap, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
			if (out < 0) out = -errno;
			if (out < 0) {
				dprintf(2, "omci_trace: cannot create %s: %s\n", pcap, strerror(-out));
				return 3;
			}
			g_out_name = pcap;
		}
		sb_init(&sb, obuf, sizeof obuf);
		trc_pcap_header(b);
		sb_putn(&sb, b, TRC_PCAP_HDR);
		for (i = src.lo; i < src.hi; i++) {
			u32 n;
			get(&src, i, mask);
			n = trc_pcap_rec(b, &rec);
			if (sb.len + n > sizeof obuf && flush(out, &sb, true)) return 3;
			sb_putn(&sb, b, n);
			if (flush(out, &sb, false)) return 3;
		}
		if (flush(out, &sb, true)) return 3;
		if (out != 1 && close(out)) return out_failed();
		dprintf(2, "omci_trace: %u frames written (%u skipped: being written or overwritten)\n", src.hi - src.lo,
			   src.skipped);
		return 0;
	}

	sb_init(&sb, obuf, sizeof obuf);
	if (assist) {
		/* trace_norm's document (diagnose.uc): "assist" marks it (read_trace drops it); held = what the recording holds now */
		u32 held = inf.held, used = 0;
		bool any = false;
		if (!inf.enabled) {
			sb_printf(&sb, "{\"assist\":1,\"available\":false,\"reason\":\"off\",\"records\":[],\"held\":%u}\n", held);
			return flush(1, &sb, true) ? 3 : 0;
		}
		sb_puts(&sb, "{\"assist\":1,\"available\":true,\"reason\":null,\"records\":[");
		for (i = src.lo; i < src.hi; i++) {
			get(&src, i, mask);
			used += rec.len >= 8u;
			any |= trc_assist_rec(&sb, &rec, any);
			if (flush(1, &sb, false)) return 3;
		}
		sb_printf(&sb, "\n],\"count\":%u,\"total\":%u,\"held\":%u,\"identity\":[", used, src.hi - src.lo, held);
		any = false;
		for (i = src.lo; i < src.hi; i++) {
			get(&src, i, mask);
			any |= trc_assist_ident(&sb, &rec, any);
			if (flush(1, &sb, false)) return 3;
		}
		sb_puts(&sb, "\n]}\n");
	} else if (json) {
		sb_printf(&sb, "{\"version\":2,\"tool\":\"%s\",\"ring\":{\"written\":%u,\"slots\":%u,\"created_s\":%u,"
			     "\"enabled\":%s", TRC_VERSION, inf.head, inf.slots, inf.created_s, inf.enabled ? "true" : "false");
		if (inf.fmt == 3)                              /* TASKS #632 N2.6: omcid's log (slots = the records it holds) */
			sb_printf(&sb, ",\"format\":3,\"bytes\":%u", inf.bytes);
		sb_printf(&sb, "},\"masked\":%s,\"skipped\":%u,\"records\":[", mask ? "true" : "false", src.skipped);
		for (i = src.lo; i < src.hi; i++) {
			get(&src, i, mask);
			if (i > src.lo) sb_putc(&sb, ',');
			sb_putc(&sb, '\n');
			trc_json(&sb, &rec);
			if (flush(1, &sb, false)) return 3;
		}
		sb_puts(&sb, "\n]}\n");
	} else {
		if (!raw)
			sb_printf(&sb, "# omci_trace: %u record(s) shown, %u written since the ring was created (it holds the "
				     "last %u), %u skipped (being written or overwritten); recording %s; credentials %s\n", src.hi - src.lo,
				     inf.head, inf.slots, src.skipped, inf.enabled ? "ON" : "OFF (gpon.onu.omci_record = 0)",
				     mask ? "MASKED" : "SHOWN (a line holding one is tagged [secret] at its end)");
		for (i = src.lo; i < src.hi; i++) {
			get(&src, i, mask);
			if (raw) trc_raw(&sb, &rec);
			else trc_text(&sb, &rec);
			if (flush(1, &sb, false)) return 3;
		}
	}
	return flush(1, &sb, true) ? 3 : 0;
}
