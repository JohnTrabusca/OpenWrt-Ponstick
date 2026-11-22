/* SPDX-License-Identifier: GPL-2.0-only */
/* sfp_i2c.c — libc-free drop-in for stock2's /opt/lantiq/bin/sfp_i2c (Lantiq "sfp_i2c, version 2.3.0" + vendor
 * additions). Contract: port_scoping/omci_utils/SPEC_SFP_I2C.md §6; decisions D4, D6, D7, D8, D31; implementation notes
 * and every deliberate difference: port_scoping/omci_utils/IMPL_SFP_I2C.md.
 *
 * main() keeps stock's shape exactly (fn_401770): getopt_long over "hvae:d:i:l:s:p:0124rw:t:m:gcb:B:P:", the
 * "Only single …" and "-e" range errors return -1 (exit 255) AT PARSE TIME, then the fixed action order
 *   -h/no-args/getopt-error usage · -v · -e · -d yes · (ours) -R · -s (or ours -X) · -r · -g · (-d) A2 CC_DMI · -t · -a
 * and every stdout/stderr byte stock prints. Differences are only where SPEC §7 found stock wrong (S1 S2 S4 S7 S8 S9
 * S16 S17 S18) or D6/D7/D8/D31/IO4 decided otherwise — each marked "S<n>"/"D<n>"/"IO4" below (D31: `-d yes` puts the MA5671A
 * factory thresholds over all-zero STORED ones, once — thr_restore; IO4 (W680): `-d yes` puts the sfp_eeprom a0_* vendor fields
 * over the loaded A0 — a0v_boot — and -g's A0 serial fallback ignores them; X1: `-i<idx> -X <hex>`, a field's bytes as hex, so
 * the PLOAM password may hold a 0x00 — short-only, so stock's long options are unchanged; R1 (W876): `-R ident|image`, the stored A2
 * image (or its identity fields) into the LIVE EEPROM after a configuration restore rewrote it, nothing stored — reload_a2;
 * SFP-BR-LANE (TASKS #623): `-d yes` puts A0h byte 12 = the host lane's rate into the EEPROM ONLY — br_boot — and every A0 save
 * stores the stored byte 12, sfp_store_image; SFP-A0-CHIP (TASKS #640, W842): when `-d yes` finds a physical EEPROM at i2c-0
 * 0x50 it switches the emulated A0h OFF (address 0xFF), so the host reads A0h from the chip alone — a0_chip) —
 * and one the review added (W488 F1):
 * when the U-Boot env cannot be READ (see sfp_env.h: lock wait exhausted, I/O error, both CRCs bad), `-d yes`, `-g`
 * and `-s` load/print/store nothing, say so on stderr + syslog, and the process exits 1 (stock blocked on the lock,
 * and on a bad env read "absent" and loaded / stored the built-in default image). */
#ifdef SFP_DAEMON_SBX
#include "ngd_mod.h"
#endif
#include "sfp_i2c.h"
#include "sfp_dev.h"
#include "sfp_env.h"
#include "sfp_getopt.h"
#include "sfp_io.h"
#include "sfp_defaults.h"
#include "gpon/prx300.h"
#include "gpon_keys.h"
#include "co_pure.h"
#include "sid_read.h"
#include "ucf/ucf.h"
#include "str/str.h"
#include "parse/parse.h"
#include "io/io.h"
#include "mono/mono.h"
#include "slog/slog.h"
#include "ucf/ucf.h"
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <errno.h>
#include <unistd.h>
#include <syslog.h>
#include <sys/stat.h>
#include <sys/mman.h>

/* ------------------------------------------------------------------------------------ option tables */
static const struct sfp_option long_options[] = {
	{ "help", 0, 'h' }, { "version", 0, 'v' }, { "activate-monitor", 0, 'a' }, { "default", 1, 'd' },
	{ "index", 1, 'i' }, { "length", 1, 'l' }, { "set-string", 1, 's' }, { "save-a0-low-128", 0, '0' },
	{ "byte-access (default)", 0, '1' }, { "word-access", 0, '2' }, { "dword-access", 0, '4' },
	{ "read-location", 0, 'r' }, { "write-location", 1, 'w' }, { "show-thresholds", 1, 't' }, { "mask", 1, 'm' },
	{ "get-gpon-sn", 0, 'g' }, { "check-gpon-macaddr", 0, 'c' }, { "base-addr-eeprom-0", 1, 'b' },
	{ "base-addr-eeprom-1", 1, 'B' }, { "processing", 1, 'P' }, { 0, 0, 0 },
};
/* -h's text (W855): ONE row per option, its letter, its long name (NULL: short-only) and its own text. Stock's help array
 * @0x417420 had 17 entries for 20 options (the -0 entry missing, so every line from -0 on showed the NEXT option's text —
 * `-r, --read-location` read "write location" — and the last three were NULL, printed "(null)"), and -e, -p and -X were
 * not listed at all. A vendor bug not copied (IMPL_SFP_I2C.md, DEVIATIONS §G "sfp_i2c help"); the parsing (long_options)
 * is unchanged. Each text says what THIS program does with the option, parse-only ones included. */
static const struct { char c; const char *name, *text; } help_rows[] = {
	{ 'h', "help", "show this text" },
	{ 'v', "version", "print the version" },
	{ 'a', "activate-monitor", "the monitoring daemon (keeps the live diagnostics in the EEPROM current) runs inside omci_ngd; "
	  "this option only says so" },
	{ 'd', "default", "load the EEPROM from the stored image, or the built-in defaults when none is\n"
	  "\t\tstored (CAUTION: overwrites what the EEPROM holds)\n"
	  "\t\tRequires the argument \"yes\" for safety" },
	{ 'e', NULL, "select the driver's current EEPROM instance: 0 (A0h) or 1 (A2h)" },
	{ 'i', "index", "the field for -s and -X, the byte offset for -r and -p" },
	{ 'l', "length", "length in bytes for -r (default: everything) and -p (default 1)" },
	{ 's', "set-string", "set a string field; -i selects:\n"
	  "\t\t0: vendor name\n\t\t1: vendor part number\n\t\t2: vendor revision\n"
	  "\t\t3: serial number\n\t\t4: date code\n\t\t5: vendor data\n\t\t6: equipment id of ONU2-G OMCI ME\n"
	  "\t\t7: vendor id of ONU-G OMCI ME\n\t\t8: GPON Serial Number\n\t\t9: LOID\n\t\t10: Logic password\n"
	  "\t\t11: PLOAM password" },
	{ 'X', NULL, "set the field -i selects (not 8) from hex digits, two per byte (a field that holds a 0x00)" },
	{ 'R', NULL, "load the STORED A2h image into the EEPROM after something else changed it (a configuration\n"
	  "\t\trestore): ident = the identity fields (6-11 and the authentication mode),\n"
	  "\t\timage = every byte the module does not rewrite itself; nothing is stored" },
	{ '0', "save-a0-low-128", "accepted for compatibility; does nothing" },
	{ '1', "byte-access (default)", "-r reads bytes" },
	{ '2', "word-access", "-r reads 16-bit words" },
	{ '4', "dword-access", "-r reads 32-bit words" },
	{ 'r', "read-location", "print the EEPROM from offset -i (A0h 0-639, A2h from 640), -l bytes" },
	{ 'w', "write-location", "accepted for compatibility; writes nothing" },
	{ 't', "show-thresholds", "show threshold values (may be given several times):\n"
	  "\t\t0: high alarms\n\t\t1: low alarms\n\t\t2: high warnings\n"
	  "\t\t3: low warnings\n\t\t4: show raw (hex) values of the above selected" },
	{ 'm', "mask", "the write-protect mask for -p 2 (0-255)" },
	{ 'p', NULL, "write protection of -l bytes from offset -i (A0h 0-255, A2h 256-511):\n"
	  "\t\t1 or en: protect\n\t\t0 or dis: unprotect\n\t\t2 or mask: protect the bits -m names" },
	{ 'g', "get-gpon-sn", "print the GPON serial number held in the stored image (writes nothing)" },
	{ 'c', "check-gpon-macaddr", "accepted for compatibility; does nothing" },
	{ 'b', "base-addr-eeprom-0", "not supported: always refused" },
	{ 'B', "base-addr-eeprom-1", "not supported: always refused" },
	{ 'P', "processing", "enable or disable processing on the I2C bus: 0/1/dis[able]/en[able]\n"
	  "\t\t(enable is refused while the EEPROM holds nothing)" },
};
#define VERSION "sfp_i2c, version 2.3.0 (c) Copyright 2013 - 2015, Lantiq Beteiligungs-GmbH & Co. KG"

static void getopt_err(void *ctx, const char *m, u32 n) { (void)ctx; io_write_all(2, m, n); }

/* W488 F1: the env could not be read — never "absent". One stderr line + syslog per verb; main exits 1. */
static bool g_env_failed;
static void env_unreadable(const char *what)
{
	g_env_failed = true;
	ERR("sfp_i2c: U-Boot environment unreadable (error %d): %s\n", env_read_error(), what);
	slog(LOG_ERR, "U-Boot environment unreadable (error %d): %s", env_read_error(), what);
}

/* ------------------------------------------------------------------------------------ D8: was the region loaded? */
/* W488 F3. "Unloaded" (the driver zeroed it at insmod and no `-d yes` ran) must be told apart from "loaded, but the
 * stored image's thresholds are zero" (the S2 victims): the second saves normally (thresholds_zero is published).
 * Evidence, strongest first: the bytes (A0[0..19] / A2[0..94] — nothing but `-d yes` writes there); for A2 the A0
 * header (the same `-d yes` loads both, A0 first — skipped only when a physical A0 EEPROM answers); this process ran
 * `-d yes`; the per-boot marker `-d yes` leaves (boot_id + which instances it loaded; /var/run is tmpfs). Residual
 * (INFERENCE, documented in IMPL): between an rmmod/insmod of mod_sfp_i2c (reload_i2c.sh) and the `-d yes` that
 * script runs next, a `-s` on a unit with zero stored A0 header AND zero stored A2[0..94] would see the old marker. */
#define LOADED_MARKER "/var/run/omci-ng/sfp_i2c.loaded"
static u32 g_loaded_here;                               /* bit m: this process loaded instance m (-d yes) */
static void boot_id(char *out, u32 cap)
{
	long n = io_read_file("/proc/sys/kernel/random/boot_id", out, cap);
	if (n <= 0) { strlcpy(out, "-", cap); return; }
	for (long i = 0; i < n; i++) if (out[i] == '\n' || out[i] == ' ') { out[i] = 0; break; }
}
static void marker_write(u32 mask)
{
	char id[64], buf[96];
	boot_id(id, sizeof id);
	int n = snprintf(buf, sizeof buf, "%s %u\n", id, mask);
	mkdir("/var/run", 0755);
	mkdir("/var/run/omci-ng", 0755);
	io_replace_file(LOADED_MARKER, buf, (size_t)n, 0644);
}
static u32 marker_read(void)
{
	char id[64], buf[96];
	long n = io_read_file(LOADED_MARKER, buf, sizeof buf);
	if (n <= 0) return 0;
	boot_id(id, sizeof id);
	u32 l = (u32)strlen(id), mask = 0;
	if (strncmp(buf, id, l) || buf[l] != ' ') return 0;
	char *e = buf + l + 1;
	for (char *q = e; *q; q++) if (*q == '\n') { *q = 0; break; }
	if (parse_u32_full(e, 10, &mask)) return 0;
	return mask & 3;
}
bool sfp_region_loaded(int minor, const u8 *img)
{
	if (minor ? sfp_a2_has_content(img) : sfp_a0_loaded(img)) return true;
	if ((g_loaded_here | marker_read()) >> minor & 1) return true;
	if (minor == 1) {
		u8 a0[20];
		memset(a0, 0, sizeof a0);
		if (dev_get(0, a0, sizeof a0, 0) >= 0 && sfp_a0_loaded(a0)) return true;
	}
	return false;
}

/* D22 (TASKS #470, user 2026-09-26): `-P enable` switches the EEPROM emulation's processing on (the
 * driver's nr 12, the flag the EEPROM engine tests before it serves a host transaction: oracle mod_sfp_i2c
 * init_module memsets it to 0, sfp_i2c_processing_enable is its only writer; the vendor engine sfp_i2c_vpe.bin @0x914 — not
 * shipped since W915 — and ours, gpon-sfp-i2c-drv's src/engine/, read it the same way) — so
 * the boot's early stage (/etc/init.d/gpon_early, `config_onu boot early`; sfp_eeprom_early until TASKS #657 B) can make the module readable right after the driver loads instead of when the monitor
 * daemon starts (S62, ~66 s on a flash boot; a host gave up after ~50 s). Stock's `-P` only parses (SPEC §1.2).
 * NEVER on an empty EEPROM: both instances must hold loaded CONTENT — the bytes (or this very run's load), not this
 * boot's marker (a `rmmod`/`insmod` zeroes the driver and leaves the marker) — else it refuses on stderr and exits 1.
 * SFP-A0-CHIP: an A0h switched OFF (a physical EEPROM serves it, a0_chip) is not required — it serves nothing. */
static bool content_loaded(int minor)
{
	static u8 img[SFP_IMG];
	memset(img, 0, sizeof img);
	if (dev_get(minor, img, SFP_IMG, 0) < 0) return false;
	if (minor ? sfp_a2_has_content(img) : sfp_a0_loaded(img)) return true;
	if (minor == 1) {                                   /* the same `-d yes` loads both, A0 first (D8's rule) */
		memset(img, 0, 20);
		if (dev_get(0, img, 20, 0) >= 0 && sfp_a0_loaded(img)) return true;
	}
	return (g_loaded_here >> minor & 1) != 0;           /* SFP-A0-CHIP: this very run has just loaded it (asked last: an
							       MA5671A's ioctls stay as they were) */
}

/* SFP-A0-CHIP (TASKS #640, W842): the emulated A0h is OFF — an address the host's 7-bit addresses never match (the driver's
 * "0x80 or higher values disable this EEPROM instance") — because a physical EEPROM serves A0h (a0_chip) */
#define SFP_A0_OFF 0xFFu
static bool a0_off(void)
{
	u8 a = 0;
	return dev_addr_get(0, &a) == 0 && a >= 0x80;
}

static int processing_enable(void)
{
	for (int m = 0; m < 2; m++)
		if (!content_loaded(m)) {
			if (m == 0 && a0_off()) continue;       /* SFP-A0-CHIP: A0h is the chip's; the emulation serves A2h only */
			ERR("sfp_i2c: processing NOT enabled: EEPROM %d holds no loaded content (run sfp_i2c -d yes first)\n", m);
			return 1;
		}
	int r = dev_processing(1);
	if (r) { ERR("sfp_i2c: processing enable failed, ret=%d\n", r); return 1; }
	OUT("sfp_i2c: EEPROM processing enabled (the host can read the module)\n");
	return 0;
}

/* ------------------------------------------------------------------------------------ -d yes */
struct i2c_smbus_ioctl_data { u8 read_write; u8 command; u32 size; void *data; };
_Static_assert(sizeof(struct i2c_smbus_ioctl_data) == 12, "i2c_smbus_ioctl_data is 12 bytes on o32");
#define I2C_SLAVE 0x0703u
#define I2C_SMBUS 0x0720u

/* fn_4030c4: I2C-block read of `len` bytes at `reg`; returns the count the adapter reported, -1 on failure (stock's value).
 * W1135 (TASKS #726 C): *err = the failure's errno (0 when the ioctl did not fail) — stock dropped it, and it is what tells
 * "nothing answers / NAK" (ENXIO, EREMOTEIO) from "the bus is stuck" (ETIMEDOUT, EAGAIN) */
static int i2c_block_read(int fd, u8 reg, u32 len, u8 *out, int *err)
{
	u8 block[34];
	if (len >= 33) len = 32;
	block[0] = (u8)len;
	struct i2c_smbus_ioctl_data a = { 1, reg, (u8)len == 32 ? 6u : 8u, block };
	int r = sio_ioctl(fd, I2C_SMBUS, &a);
	*err = r < 0 ? -r : 0;
	if (r) return -1;
	for (int i = 1; i <= block[0] && i < 34; i++) out[i - 1] = block[i];
	return block[0];
}
/* W1169 (TASKS #749): an SFF-8472 A0h answers — byte 0 the identifier 03h (SFP/SFP+), byte 1 04h (the module's ID is the
 * two-wire serial ID: SFF-8472 table 5-2). stock2 compared six bytes with `03 04 01 00 00 00` (@0x406950), which also
 * requires an SC connector (byte 2) and all-zero 10G/Infiniband/ESCON compliance codes (bytes 3-5): a module whose own chip
 * declares an LC connector, or any compliance bit, was "no chip" to it, and our emulated A0h then answered beside that chip.
 * The six-byte form is a special case of this one, so every board stock2 saw a chip on still is one (sbx_diff d_i2c_chip). */
static bool sff_a0(const u8 *b) { return b[0] == 0x03 && b[1] == 0x04; }

/* fn_403560 check_hw_eeprom: 0 = a physical SFF EEPROM answers at 0x50 (sff_a0), -1 = absent */
#define SFP_PROBE_GAP_MS 10u                     /* W1244: the wait after a failed try (longer than an EEPROM's write cycle) */
static bool g_probe_nobus;                       /* SFP-A0-CHIP record: the last probe could not open / address i2c-0 */
static bool g_probe_ack50;                       /* W1169: a read at 0x50 was answered (an SFF A0h or not) */
static int g_probe_err[8];                       /* W1169: the last failure's errno per address 0x50 + n (0 = answered or
						    not asked); W1200: 0x50's from check_hw_eeprom, 0x51..0x57's from probe_scan_rest */
static int check_hw_eeprom(void)
{
	g_probe_nobus = false;
	g_probe_ack50 = false;
	g_probe_err[0] = 0;
	int fd = sio_open("/dev/i2c-0");
	if (fd < 0) {
		ERR("[%s:%u] fail to open hw eeeprom dev i2c-0\n", "check_hw_eeprom", 1483);
		g_probe_nobus = true;
		return -1;
	}
	if (sio_ioctl(fd, I2C_SLAVE, (void *)0x50) < 0) {
		ERR("[%s:%u] fail to set i2c slave access addr 0x50\n", "check_hw_eeprom", 1487);
		g_probe_nobus = true;
		return -1;                              /* stock leaks the fd here — kept (the fake-device log shows it) */
	}
	/* W684 P4 (2026-10-04): stock prints one line per failed try ("[check_hw_eeprom:1499]i=N ret=R <6 bytes>", five
	   on a board without the chip — this one); ours prints ONE line after the five tries, with each try's return code,
	   only when no try found the chip and at least one read failed. Same tries, same delay-free loop, same result.
	   W1135 (TASKS #726 C, sudo's G-010S-P: five "ret -1" and nothing else): the line also carries each try's errno and
	   the text of each distinct one — the evidence of whether a chip NAKs, nothing answers, or the bus is stuck.
	   W1244 (SFP-A0-SRC; Wacke's G-010S-P / G-010S-A patch, 2026-11-12): stock's five tries ran back to back, so one hiccup of the
	   bus — a chip still in its power-up or write cycle (an EEPROM's tWR is up to 5-10 ms), the bit-banged i2c-gpio at boot — failed
	   all five within microseconds. A try that FAILED is now followed by SFP_PROBE_GAP_MS before the next one: a board without
	   the chip pays at most four gaps (~40 ms) once per boot (the later `-d yes` of the boot takes the record and probes nothing);
	   a chip found on the first try costs nothing. The tries and the verdict are stock's. */
	int res = -1, rets[5], errs[5], fails = 0;
	for (u32 i = 0; i < 5; i++) {
		u8 b[6] = { 0, 0, 0, 0, 0, 0 };
		if (i && rets[i - 1] != 6) sio_sleep_ms(SFP_PROBE_GAP_MS);
		int r = i2c_block_read(fd, 0, 6, b, &errs[i]);
		rets[i] = r;
		if (r != 6) {
			fails++;
			continue;
		}
		g_probe_ack50 = true;
		if (sff_a0(b)) { res = 0; break; }
	}
	sio_close(fd);
	/* W1200 (the r680 review's Minor 1): 0x50's errno for the check's line (probe_report), as the scan keeps 0x51..0x57's — the
	   last try's when no try was answered (all five ran), else 0; until W1200 nothing wrote it and the line said 0 */
	g_probe_err[0] = g_probe_ack50 ? 0 : errs[4];
	if (res && fails) {
		char why[160] = "";                     /* the distinct errnos' texts, in order of first appearance */
		for (u32 i = 0; i < 5; i++) {
			bool seen = !errs[i];
			for (u32 k = 0; k < i && !seen; k++)
				seen = errs[k] == errs[i];
			if (!seen) {
				strlcat(why, why[0] ? ", " : ": ", sizeof why);
				strlcat(why, strerror(errs[i]), sizeof why);
			}
		}
		ERR("[%s:%u] no hardware EEPROM at i2c-0 0x50: %d of 5 reads failed (ret %d %d %d %d %d; errno %d %d %d %d %d%s); "
		    "the emulated EEPROM serves the host\n", "check_hw_eeprom", 1499, fails, rets[0], rets[1], rets[2], rets[3],
		    rets[4], errs[0], errs[1], errs[2], errs[3], errs[4], why);
	}
	return res;
}

/* SFP-A0-CHIP (TASKS #640, W842; DEVIATIONS §G "EEPROM A0h off when a physical EEPROM answers"). check_hw_eeprom found an
 * SFF EEPROM at i2c-0 0x50: switch the emulated A0h OFF, so the host reads A0h from that chip alone. stock2 leaves A0h where
 * it is — 0x50 with its oracle-era firmware, so on a board WITH the chip (the G-010S-P) it answered the host beside it; the
 * vendor's own builds for such boards (Huawei's official image, Nokia's G-010S-P images) start A0h at 0xFF and never turn it
 * on there. A2h (0x51) stays emulated, as theirs: the chip is A0h, the SoC's live values are A2h. If our A0h was at 0x50 when
 * the probe ran (or its address cannot be read), the answer may have been our own A0h — on a board whose i2c-0 reached the
 * host's wires; on the MA5671A it does not: its probe gets no answer while the emulation serves 0x50 — so the probe runs
 * again with ours off, and if nothing answers then, A0h goes back to 0x50 and counts as absent. Returns check_hw_eeprom's
 * convention: 0 = a physical EEPROM (A0h off), -1 = none (A0h at 0x50). */
static int g_a0_left = -1;                        /* the A0h address this run's `-d yes` left (-1 unknown): the record's a0= */
static int a0_chip(void)
{
	u8 was = 0;
	bool known = dev_addr_get(0, &was) == 0;
	int r = dev_addr_set(0, SFP_A0_OFF);
	if (r) {
		g_a0_left = known ? was : -1;
		ERR("EEPROM %d address 0x%02X set failed, ret=%d\n", 0, SFP_A0_OFF, r);
		slog(LOG_ERR, "a physical EEPROM answers at i2c-0 0x50, and switching the emulated A0h off failed (error %d): "
			      "the host may read both at 0x50", r);
		return 0;
	}
	if ((!known || was == 0x50) && check_hw_eeprom() != 0) {
		r = dev_addr_set(0, 0x50);
		g_a0_left = r ? SFP_A0_OFF : 0x50;
		if (r) ERR("EEPROM %d address 0x%02X set failed, ret=%d\n", 0, 0x50u, r);
		slog(LOG_WARNING, "the EEPROM that answered at i2c-0 0x50 was this module's own emulated A0h (nothing answers with it "
				  "off): A0h stays emulated at 0x50");
		return -1;
	}
	g_a0_left = SFP_A0_OFF;
	slog(LOG_NOTICE, "a physical EEPROM answers at i2c-0 0x50: the emulated A0h is switched off, so the host reads A0h from "
			 "the chip; A2h (0x51) stays emulated");
	return 0;
}

/* SFP-A0-BOARD: nothing answered, but this board carries its own A0h chip — keep ours OFF. The 19.07
 * Alcatel/Nokia engines start A0h at 0xFF; the probe alone must not put our default A0h at 0x50 over the chip.
 *   sfp_eeprom.default.a0_source  'chip' = off · 'emulated' = 0x50 · 'auto', empty or absent = the env below
 *   U-Boot env board_vendor       alcatel / nokia = off · huawei = 0x50
 *   U-Boot env ver                2015.04 = the CIG board, Nokia G-010S-A = off
 *   no stored A0h image           sfp_a0_low_128 absent AND gSerial without HWTC = a G-010S-P's env = off
 * An env that cannot be read decides nothing (0x50, stock's rule). */
static const char *a0_board_chip(void)
{
	static char v[ENV_V];
	char c[16];
	if (ucf_get_str("sfp_eeprom.default.a0_source", c, sizeof c) == 0 && c[0]) {
		if (str_eq(c, "chip")) return "a0_source=chip";
		if (str_eq(c, "emulated")) return NULL;
		if (!str_eq(c, "auto"))
			slog(LOG_WARNING, "sfp_eeprom.default.a0_source is neither 'auto', 'chip' nor 'emulated': read as 'auto'");
	}
	int g = env_get("board_vendor", v, sizeof v);
	if (g == ENV_UNREADABLE) return NULL;
	if (g == 0) {
		if (str_eq(v, "alcatel")) return "board_vendor=alcatel";
		if (str_eq(v, "nokia")) return "board_vendor=nokia";
		if (str_eq(v, "huawei")) return NULL;
	}
	if (env_get("ver", v, sizeof v) == 0 && strstr(v, "2015.04")) return "Nokia G-010S-A";
	g = env_get("sfp_a0_low_128", v, sizeof v);
	if (g != ENV_ABSENT) return NULL;
	g = env_get("gSerial", v, sizeof v);
	if (g == ENV_UNREADABLE || (g == 0 && strstr(v, "HWTC"))) return NULL;
	return "G-010S-P";
}

/* W1169 (TASKS #749, sudo's G-010S-P request; port_scoping/a4_specs/W1169_sfp_eeprom_per_board.md §3): the rest of the address
 * block a 2 KiB serial EEPROM (24LC16 class) answers on — 0x51..0x57, after check_hw_eeprom's 0x50. READ-ONLY by construction:
 * one SMBus "receive byte" per try (I2C_SMBUS_BYTE read: START, the address with R/W = 1, one byte, NACK, STOP — no write
 * phase, so not even a chip's address pointer is set; i2c-algo-bit's emulated transfer is that single read message), up to
 * three tries per address, the first answer ends them. Our emulation never serves 0x52..0x57 (its two instances are A0h 0x50
 * and A2h 0x51), so an answer there is a device of this board, whatever is wired to i2c-0; 0x51 is recorded but decides nothing
 * (on a board whose i2c-0 reached the host's wires it could be our own A2h). g_probe_acks bit n = 0x50 + n answered. */
#define SFP_SCAN_HI 0x57u
static u8 g_probe_acks;
static void probe_scan_rest(void)
{
	int fd = sio_open("/dev/i2c-0");
	if (fd < 0) return;
	for (u32 a = 0x51; a <= SFP_SCAN_HI; a++) {
		u32 k = a - 0x50;
		g_probe_err[k] = 0;
		if (sio_ioctl(fd, I2C_SLAVE, (void *)(uintptr_t)a) < 0) {
			g_probe_err[k] = ENXIO;
			continue;
		}
		for (u32 t = 0; t < 3; t++) {
			u8 byte = 0;
			struct i2c_smbus_ioctl_data q = { 1, 0, 1u /* I2C_SMBUS_BYTE */, &byte };
			int r = sio_ioctl(fd, I2C_SMBUS, &q);
			if (r == 0) {
				g_probe_acks |= (u8)(1u << k);
				g_probe_err[k] = 0;
				break;
			}
			g_probe_err[k] = -r;
		}
	}
	sio_close(fd);
}

/* W1244 (SFP-A0-SRC; DEVIATIONS §G "EEPROM A0h source switch"): sfp_eeprom.default.a0_source — who answers the host at A0h (0x50):
 *   auto (the default; empty or absent) = the EEPROM check decides (check_hw_eeprom + a0_chip: today's rule) · chip = the emulated
 *   A0h OFF whatever the check saw (a G-010S-P / G-010S-A whose chip the check misses: sudo's G-010S-P read ENXIO at 0x50 five
 *   times) · emulated = the emulated A0h at 0x50 whatever the check saw. A2h stays emulated in all three. Read by every `-d yes`
 *   (the boot's two) AND at once on a Save & Apply: the EEPROM monitor's reload (omci_ngd sfp_reload -> SIGHUP) runs
 *   sfp_a0_source_live below on this boot's record. The check still runs at boot and its record stays the MEASUREMENT (stick_id
 *   reads it), only the address left follows the switch. A value THE validator refuses (gk_check) is said and read as auto.
 *   Refused — one line, read as auto — where stick_id's evaluation KNOWS the board, from the board's own evidence (a0_board_facts):
 *   'chip' on a module that has no chip (sid_chipless_model: the board certain, the maker's factory marks naming one model of it,
 *   an emulated one — the MA5671A), so an owner cannot switch off the only A0h a chip-less module has and lose the router's link
 *   to it (an FS unit carries no factory marks: not known, not refused); 'emulated' on a board whose every model has a chip
 *   (sid_chip_model: the CIG board, the G-010S-A), where our A0h at 0x50 would answer the router on top of the chip. */
enum { A0S_AUTO, A0S_CHIP, A0S_EMULATED };
#define A0S_KEY "sfp_eeprom.default.a0_source"

/* stick_id's board and maker verdicts on this unit (S1 U-Boot, S2 the flash map, S4 the env; no EEPROM input): the model when the
 * board is KNOWN to have no chip (sid_chipless_model) into *chipless, the model when it is KNOWN to carry one (sid_chip_model) into
 * *chip, else NULL. Read only for a 'chip' or 'emulated' setting: a 256 KiB read and a sha256. */
static void a0_board_facts(const char **chipless, const char **chip)
{
	static struct sid_in in;
	static struct sid_out o;
	static struct sid_kv kv[SID_MAX_ENV];
	static char cmd[4096], dev[160], rel[64];
	*chipless = *chip = NULL;
	u8 *m = mmap(NULL, SID_UBOOT_CAP, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (m == MAP_FAILED) return;
	memset(&in, 0, sizeof in);
	struct omng_uenv x = { .mem = NULL };
	sid_uboot_dev("", dev, sizeof dev);
	sid_read_uboot(&in, m, dev, rel, sizeof rel);
	sid_read_cmdline(&in, "", cmd, sizeof cmd);
	sid_read_env(&in, &x, NULL, NULL, kv);
	sid_eval(&in, &o);
	*chipless = sid_chipless_model(&o);
	*chip = sid_chip_model(&o);
	omng_uenv_release(&x);
	munmap(m, SID_UBOOT_CAP);
}

static int a0_source(void)
{
	char v[32], why[192];
	int g = ucf_get_str(A0S_KEY, v, sizeof v);
	if (g == -ENOBUFS) strlcpy(v, "?", sizeof v);           /* longer than any value: refused below, never cut into one */
	else if (g != 0) return A0S_AUTO;
	co_trim(v);                                            /* gpon_keys.h BLANKS: never part of a value */
	if (!v[0]) return A0S_AUTO;
	if (gk_check(A0S_KEY, v, NULL, NULL, why, sizeof why) != GK_OK) {
		slog(LOG_WARNING, "%s; the module's own EEPROM check decides who answers the router at A0h (auto)", why);
		return A0S_AUTO;
	}
	int s = str_eq(v, "chip") ? A0S_CHIP : str_eq(v, "emulated") ? A0S_EMULATED : A0S_AUTO;
	if (s != A0S_AUTO) {
		const char *chipless, *chip;
		a0_board_facts(&chipless, &chip);
		if (s == A0S_CHIP && chipless) {
			slog(LOG_WARNING, A0S_KEY " 'chip' is ignored: this module is a %s, which has no EEPROM chip, so its emulated A0h stays "
					  "on (without it the router could not read the module)", chipless);
			return A0S_AUTO;
		}
		if (s == A0S_EMULATED && chip) {
			slog(LOG_WARNING, A0S_KEY " 'emulated' is ignored: this module is a %s, which has its own EEPROM chip, so the emulated "
					  "A0h stays off (both would answer the router at the same address)", chip);
			return A0S_AUTO;
		}
	}
	return s;
}

/* the A0h address this run leaves under the switch: OFF for chip, 0x50 for emulated, the check's answer for auto */
static int a0_want(int src, int present)
{
	if (src == A0S_CHIP) return (int)SFP_A0_OFF;
	if (src == A0S_EMULATED) return 0x50;
	return present == -1 ? 0x50 : (int)SFP_A0_OFF;
}

/* the verdict of this boot's check: chip (an SFF A0h at 0x50: our A0h off) · other (no SFF A0h at 0x50, but a device answered at
 * 0x50 or at 0x52..0x57: kept emulated — the safe side, see probe_report) · none (nothing answered) · nobus (i2c-0 could not be
 * opened or addressed: no measurement) */
static const char *probe_result(bool chip)
{
	if (chip) return "chip";
	if (g_probe_nobus) return "nobus";
	return (g_probe_acks & 0xFDu) ? "other" : "none";
}

/* one line in the log with what each address did — the evidence an owner's report carries (W1135 gave 0x50 its errno; this is
 * the whole block). Plain words: what answered, and what the module does about it. */
static void probe_report(bool chip, bool reused, int src, const char *board_reason)
{
	char what[200] = "";
	if (board_reason) {
		slog(LOG_NOTICE, "physical EEPROM (%s): emulated A0h disabled", board_reason);
		ERR("sfp_i2c: physical EEPROM (%s): emulated A0h disabled\n", board_reason);
		return;
	}
	/* W1244: the outcome clause follows the A0h source switch when it decided (the measurement before it stays the check's) */
	const char *forced = src == A0S_CHIP ? "; " A0S_KEY " is 'chip': the emulated A0h is off, the router reads A0h from the module's "
					       "own chip, A2h stays emulated"
			   : src == A0S_EMULATED ? "; " A0S_KEY " is 'emulated': the emulated A0h answers the router at 0x50, A2h stays emulated" : NULL;
	if (g_probe_nobus) {
		if (forced) slog(LOG_NOTICE, "EEPROM check: the module's own I2C bus (i2c-0, GPIO 37/38) could not be used%s", forced);
		else slog(LOG_NOTICE, "EEPROM check: the module's own I2C bus (i2c-0, GPIO 37/38) could not be used; the emulated EEPROM "
				      "serves the host");
		return;
	}
	for (u32 k = 0; k < 8; k++) {
		char one[24];
		if (g_probe_acks >> k & 1) snprintf(one, sizeof one, "%s0x%02X", what[0] ? " " : "", 0x50u + k);
		else continue;
		strlcat(what, one, sizeof what);
	}
	const char *how = reused ? " (this boot's check, made before the emulation started)" : " (before the emulation started)";
	if (forced) {
		const char *saw = chip ? "an SFP EEPROM chip answers" : (g_probe_acks & 0xFDu) ? "a device answers that holds no SFP EEPROM "
				"data at 0x50" : "nothing answers at 0x50-0x57";
		slog(LOG_NOTICE, "EEPROM check on the module's own I2C bus (i2c-0, GPIO 37/38)%s: %s%s%s%s%s", how, saw, what[0] ? " (" : "",
		     what, what[0] ? ")" : "", forced);
	} else if (chip)
		slog(LOG_NOTICE, "EEPROM check on the module's own I2C bus (i2c-0, GPIO 37/38)%s: an SFP EEPROM chip answers (%s); the "
				 "emulated A0h is off, the router reads A0h from the chip, A2h stays emulated", how, what);
	else if (g_probe_acks & 0xFDu)
		slog(LOG_WARNING, "EEPROM check on the module's own I2C bus (i2c-0, GPIO 37/38)%s: a device answers at %s but holds no SFP "
				  "EEPROM data at 0x50; the emulated EEPROM serves the host", how, what);
	else if (reused)   /* (W1200: the record keeps the verdict, not the errnos — they are in the first check's line) */
		slog(LOG_NOTICE, "EEPROM check on the module's own I2C bus (i2c-0, GPIO 37/38)%s: nothing answers at 0x50-0x57; the "
				 "emulated EEPROM serves the host", how);
	else
		slog(LOG_NOTICE, "EEPROM check on the module's own I2C bus (i2c-0, GPIO 37/38)%s: nothing answers at 0x50-0x57 (errno at "
				 "0x50: %d, 0x51-0x57: %d %d %d %d %d %d %d); the emulated EEPROM serves the host", how, g_probe_err[0],
		     g_probe_err[1], g_probe_err[2], g_probe_err[3], g_probe_err[4], g_probe_err[5], g_probe_err[6], g_probe_err[7]);
}

/* SFP-A0-CHIP (TASKS #640, W847; W1169): THE ONE export of this boot's EEPROM check, for `omng stick_id` (which never probes the
 * bus itself) and for this boot's later `-d yes` runs (hw_record_reuse): the per-boot record SFP_HW_REC (tmpfs) =
 * "<boot_id> chip|none|nobus|other a0=<the A0h address -d yes left, or ?> acks=<2 hex digits>\n" — acks = g_probe_acks (W1169;
 * a record without it is the r678 form, read the same). chip = a physical EEPROM answered (A0h switched off) · none = nothing
 * answered (A0h emulated at 0x50) · other = a device answered that is not an SFF A0h (A0h emulated) · nobus = i2c-0 could not
 * be opened or addressed (no measurement; A0h emulated, stock's rule). Written after every `-d yes` probe; no ioctl of its own
 * (the address is the one this run set). A write failure is silent: the detector then says "not measured". */
static void hw_record(bool chip)
{
	char id[64], buf[160], a0[8];
	boot_id(id, sizeof id);
	if (g_a0_left >= 0) snprintf(a0, sizeof a0, "%d", g_a0_left);
	else strlcpy(a0, "?", sizeof a0);
	int n = snprintf(buf, sizeof buf, "%s %s a0=%s acks=%02x\n", id, probe_result(chip), a0, g_probe_acks);
	if (n <= 0 || (size_t)n >= sizeof buf) return;
	mkdir("/var/run", 0755);
	mkdir("/var/run/omci-ng", 0755);
	io_replace_file(SFP_HW_REC, buf, (size_t)n, 0644);
}

/* W1169 (TASKS #749): the check runs ONCE per boot, before the emulation answers anybody. The boot's first `-d yes` is the early
 * stage's (E0, `sfp_i2c -d yes -e 1 -P enable`: the probe, then the load, then processing on — mod_sfp_i2c starts with processing
 * 0, so the engine NAKs every address while that probe runs); the chain's second `-d yes` (E1) ran it again with the emulation
 * already serving the host — a second master on i2c-0 while the host may be reading, and on a board whose i2c-0 reached the host's
 * wires an answer that could be our own. A later `-d yes` of the same boot takes the first one's measurement from its record:
 * chip / none / other (a real measurement) — never nobus (no measurement: the bus is tried again, as before) and never without a
 * known boot id (the sandbox and a host test read none). Returns true and the check_hw_eeprom convention in *present (0 chip,
 * -1 not) when reused; the record's acks restore g_probe_acks. */
static bool hw_record_reuse(int *present)
{
	char id[64], buf[160];
	boot_id(id, sizeof id);
	if (!id[0] || str_eq(id, "-")) return false;
	long n = io_read_file(SFP_HW_REC, buf, sizeof buf - 1);
	if (n <= 0) return false;
	buf[n] = 0;
	size_t il = strlen(id);
	if (strncmp(buf, id, il) || buf[il] != ' ') return false;
	const char *r = buf + il + 1;
	bool chip = !strncmp(r, "chip ", 5), none = !strncmp(r, "none ", 5), other = !strncmp(r, "other ", 6);
	if (!chip && !none && !other) return false;
	const char *ak = strstr(r, " acks=");
	g_probe_acks = 0;
	if (ak) {
		u32 v = 0;
		for (int i = 0; i < 2; i++) {
			char c = ak[6 + i];
			int d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
			if (d < 0) { v = 0; break; }
			v = v << 4 | (u32)d;
		}
		g_probe_acks = (u8)v;
	}
	g_probe_nobus = false;
	*present = chip ? 0 : -1;
	return true;
}

static const char *img_key(int minor) { return minor ? "sfp_a2_info" : "sfp_a0_low_128"; }

int sfp_env_image(int minor, u8 *buf, bool print_errors, u32 *decoded)
{
	static char val[ENV_V];
	if (decoded) *decoded = 0;
	int g = env_get(img_key(minor), val, sizeof val);
	if (g == ENV_UNREADABLE) return -1;                /* W488 F1: never "absent" */
	if (g == 0) {
		u32 dec = 0;
		if (sfp_decode(val, buf, &dec) == 0) {
			if (decoded) *decoded = dec;
			if (dec < SFP_IMG)                     /* a full image decodes to 641: the trailer quad adds 1 */
				slog(LOG_WARNING, "%s decodes to %u bytes, not 640: the rest of the EEPROM keeps its "
					  "previous bytes", img_key(minor), dec);
			return 1;
		}
		if (print_errors) OUT(minor ? "sfp_a2_info decode error %d\n" : "sfp_a0_info decode error %d\n", -1);
	}
	return 0;                                          /* buf untouched: stock loads the default straight from .rodata */
}

/* fn_404634: load both EEPROMs from the env (or the built-in defaults); A0 is skipped when a physical one exists.
 * D31: after the A2 load, thr_restore() may put the MA5671A factory thresholds over all-zero stored ones. */
static void thr_restore(const u8 *a0id, const u8 *a2, u32 dec);
/* SFP-BR-LANE (#623): A0[0..63] as this run left them in the driver (the load, then a0v_boot's fields) — br_boot's base,
 * kept here so the boot derivation costs no extra EEPROM read (the sandbox differential's ioctl stream stays stock's) */
static u8 g_a0_now[64];
static u32 g_env_whole;
/* The live A0-source switch also serves a corrected copy; its env is updated only by a legitimate later save. */
static void cc_repair(int minor, u8 *img)
{
	u8 old[2];
	u32 bad = sfp_cc_fix(img, minor, old);
	if (!bad || minor) return;
	char t[96];
	int n = 0;
	if (bad & SFP_CC_BASE) n += snprintf(t + n, sizeof t - (size_t)n, "base 0x%02x -> 0x%02x", old[0], img[63]);
	if (bad & SFP_CC_EXT) snprintf(t + n, sizeof t - (size_t)n, "%sextended 0x%02x -> 0x%02x", n ? ", " : "", old[1], img[95]);
	slog(LOG_NOTICE, "EEPROM A0h: the stored %s has a wrong checksum (%s): the router reads the corrected value; the stored "
		  "copy is corrected at its next save", img_key(0), t);
}
static int load_defaults(bool hw_present)
{
	static u8 buf[SFP_IMG];
	u8 a0id[64];                                            /* D31: A0[0..63] as this run loaded it (buf is shared) */
	memset(buf, 0, sizeof buf);
	memset(a0id, 0, sizeof a0id);
	buf[0] = 0xff;
	for (int m = 0; m < 2; m++) {
		if (m == 0 && hw_present) { OUT("skip A0 init value\n"); continue; }
		u32 dec = 0;
		int from_env = sfp_env_image(m, buf, true, &dec);
		if (from_env < 0) {                             /* W488 F1: load NOTHING (never the defaults) */
			env_unreadable("-d yes loaded nothing: the built-in defaults are never loaded in place of an env that "
				       "could not be read");
			return -1;
		}
		int r = from_env ? dev_set(m, buf, SFP_IMG, 0)
				 : dev_set(m, m ? sfp_default_a2 : sfp_default_a0, m ? 384 : 256, 0);
		if (r) return r;
		g_loaded_here |= 1u << m;
		if (from_env && dec >= SFP_IMG) g_env_whole |= 1u << m;
		if (m == 0) {
			memcpy(a0id, from_env ? buf : sfp_default_a0, sizeof a0id);
			memcpy(g_a0_now, a0id, sizeof g_a0_now);
		}
		/* D31: only a STORED A2 image (an absent one loads the built-in default: nothing stored to repair), decoded
		 * whole (a short one keeps A0's tail in the shared buffer, S16 — never stored back as A2), and only when this
		 * run loaded an emulated A0 (a physical A0 EEPROM is another module: a0id stays zero, never an MA5671A) */
		else if (from_env) thr_restore(a0id, buf, dec);
	}
	marker_write(g_loaded_here);                            /* F3: "-d yes loaded these instances this boot" */
	return 0;
}

/* A whole stored image with a bad checksum is corrected in both the EEPROM and its U-Boot env copy at boot. Physical A0h,
 * built-in defaults, short images and an unreadable env are excluded; a healthy image causes no env write. */
static void cc_boot(bool hw_present)
{
	static u8 img[SFP_IMG];
	static const char *const cc_name[3] = { "CC_BASE (A0h byte 63)", "CC_EXT (A0h byte 95)", "CC_DMI (A2h byte 95)" };
	static const u8 cc_off[3] = { 63, 95, 95 };
	char what[160], msg[288];
	if (g_env_failed) return;
	for (int m = 0; m < 2; m++) {
		if ((m == 0 && hw_present) || !(g_env_whole >> m & 1)) continue;
		if (dev_get(m, img, SFP_IMG, 0) < 0) continue;
		u8 old[2];
		u32 bad = sfp_cc_fix(img, m, old);
		if (!bad) continue;
		u32 n = 0;
		what[0] = 0;
		for (u32 i = 0; i < 3; i++)
			if (bad >> i & 1)
				n += (u32)snprintf(what + n, sizeof what - n, "%s%s 0x%02x -> 0x%02x", n ? ", " : "", cc_name[i],
						   old[i == 2 ? 1 : (int)i], img[cc_off[i]]);
		int r = dev_set(m, img, 96, 0);
		if (r) {
			snprintf(msg, sizeof msg, "%s: %s: the stored checksum does not match its bytes; writing the EEPROM failed "
				    "(ret=%d): nothing corrected", img_key(m), what, r);
		} else {
			if (m == 0) memcpy(g_a0_now, img, sizeof g_a0_now);
			bool written = false;
			r = sfp_store_image(m, img, "checksums", &written);
			if (r == ENV_EUNREADABLE) env_unreadable("EEPROM checksums corrected in the EEPROM but NOT stored");
			snprintf(msg, sizeof msg, "%s: %s: the stored checksum did not match its bytes; corrected %s", img_key(m),
				    what, r ? "in the EEPROM for this boot; storing it in the U-Boot environment FAILED, the next "
				    "boot tries again" : "in the EEPROM and stored");
		}
		ERR("sfp_i2c: %s\n", msg);
		slog(r ? LOG_ERR : LOG_NOTICE, "%s", msg);
	}
}

/* W1244 (SFP-A0-SRC): the A0h source switch applied AT ONCE — the EEPROM monitor's reload (sfp_daemon.c on_signal SIGHUP: omci_ngd
 * sfp_reload, an sfp_eeprom commit, LuCI's Save & Apply) runs it before the A0 vendor fields and the bit rate are re-applied. The
 * decision is the boot's (a0_source + a0_want) on THIS boot's record (hw_record_reuse: the measurement, never a new probe of the
 * bus while the emulation serves the router); 'auto' without such a record (no boot id, or the bus was not usable at boot) leaves
 * the address as it is. A move to 0x50 of an A0h never loaded (the boot found a chip) loads it first, as the boot load would:
 * the stored image (its served sums corrected, SFP-CC) or the built-in default; an env that cannot be read loads nothing and the
 * A0h stays off. The record's a0= follows. Returns the A0h address left (0..255), or -1 when it could not be read. */
int sfp_a0_source_live(void)
{
	if (prx300_is_active())
		return -1;
	int present = -1;
	bool rec = hw_record_reuse(&present);
	int s = a0_source();
	u8 cur = 0;
	if (dev_addr_get(0, &cur)) {
		slog(LOG_ERR, "reload: the A0h address could not be read: " A0S_KEY " not applied");
		return -1;
	}
	int want = (s == A0S_AUTO && !rec) ? (int)cur : a0_want(s, present);
	if (want == (int)cur || (want >= 0x80 && cur >= 0x80)) return cur;
	if (want == 0x50) {
		static u8 img[SFP_IMG];
		memset(img, 0, sizeof img);
		if (dev_get(0, img, SFP_IMG, 0) < 0) {
			slog(LOG_ERR, "reload: EEPROM 0 could not be read: the emulated A0h stays off");
			return cur;
		}
		if (!sfp_region_loaded(0, img)) {
			memset(img, 0, sizeof img);
			img[0] = 0xff;
			env_invalidate();
			int from_env = sfp_env_image(0, img, false, NULL);
			env_invalidate();
			if (from_env < 0) {
				slog(LOG_ERR, "reload: the U-Boot environment could not be read, so the emulated A0h was not loaded and stays off");
				return cur;
			}
			if (from_env) cc_repair(0, img);
			int r = from_env ? dev_set(0, img, SFP_IMG, 0) : dev_set(0, sfp_default_a0, 256, 0);
			if (r) {
				slog(LOG_ERR, "reload: loading the emulated A0h failed (error %d): it stays off", r);
				return cur;
			}
			g_loaded_here |= 1u;
			marker_write(g_loaded_here | marker_read());   /* F3 / D8: loaded this boot, so the monitor saves its host writes */
		}
	}
	int r = dev_addr_set(0, (u8)want);
	if (r) {
		slog(LOG_ERR, "reload: the A0h address could not be set to 0x%02X (error %d)", (u32)want, r);
		return cur;
	}
	g_a0_left = want;
	if (rec) hw_record(present >= 0);                 /* the record keeps the boot's measurement, only a0= moves */
	slog(LOG_NOTICE, want == 0x50 ? "reload: the emulated A0h answers the router at 0x50 now (" A0S_KEY "); A2h stays emulated"
				      : "reload: the emulated A0h is off now (" A0S_KEY "): the router reads A0h from the module's own chip; "
					"A2h stays emulated");
	return want;
}

/* fn_403a74: recompute the checksums of instance `minor` in the driver */
static int fix_checksums(int minor)
{
	u8 b[96];
	int r = dev_get(minor, b, 96, 0);
	if (r < 0) return r;
	sfp_checksums(b, minor);
	return dev_set(minor, b, 96, 0);
}

/* ------------------------------------------------------------------------------------ SFP-BR-LANE (TASKS #623) */
/* A0h byte 12 follows the host lane (sfp_img.h SFP-BR-LANE; IMPL_SFP_I2C.md §BR; DEVIATIONS §G). The per-boot run record
 * (tmpfs) says whether the LIVE byte differs from the stored one because of this rule, and what the stored A0[0..63] were:
 * every save of the A0 image (sfp_store_image here, the daemon's D7 flush) stores sfp_br_store_view of the live image, so
 * the derived byte never reaches sfp_a0_low_128 — no env write per boot, and a user's own a0_* change keeps the factory
 * byte 12 in the stored copy. No record (another boot's, none written, `factory`) = stock's save, byte for byte. */
bool sfp_br_run(struct sfp_br *b)
{
	char t[SFP_BR_REC_MAX], id[64];
	long n = io_read_file(SFP_BR_RUN, t, sizeof t);
	if (n <= 0) return false;
	boot_id(id, sizeof id);
	return sfp_br_rec_parse(t, (u32)n, id, b);
}

void sfp_br_run_write(const struct sfp_br *b)
{
	char t[SFP_BR_REC_MAX], id[64];
	boot_id(id, sizeof id);
	u32 n = sfp_br_rec_format(t, sizeof t, id, b);
	mkdir("/var/run", 0755);
	mkdir("/var/run/omci-ng", 0755);
	int r = io_replace_file(SFP_BR_RUN, t, n, 0644);
	if (r) slog(LOG_WARNING, "%s not written (error %d): a save of the EEPROM this boot may store the bit rate %u MBd "
			 "in the U-Boot environment", SFP_BR_RUN, r, (u32)b->value * 100u);
}

bool sfp_br_unapply(u8 *img)
{
	struct sfp_br b;
	return sfp_br_run(&b) && b.applied && sfp_br_store_view(img, b.base);
}

int sfp_br_config(u8 *ovr, bool to_stderr)
{
	char v[16];
	int g = ucf_get_str("sfp_eeprom.default.a0_br_nominal", v, sizeof v);
	int src = g == 0 ? sfp_br_parse(v, ovr) : g == -ENOBUFS ? SFP_BR_SRC_INVALID : SFP_BR_SRC_LANE;
	if (src == SFP_BR_SRC_INVALID) {
		const char *m = "sfp_eeprom.default.a0_br_nominal not applied: not 'factory' and not a number 1..255 (units of 100 "
				"MBd); the EEPROM bit rate follows the host lane";
		slog(LOG_WARNING, "%s", m);
		if (to_stderr) ERR("sfp_i2c: %s\n", m);
		src = SFP_BR_SRC_LANE;
	}
	return src;
}

int sfp_br_lane_env(void)
{
	static char v[ENV_V];
	int g = env_get("sgmii_mode", v, sizeof v);
	return g == ENV_UNREADABLE ? -1 : sfp_sgmii_mode(g == 0 ? v : 0);
}

/* ------------------------------------------------------------------------------------ saving images */
/* env_update callback: the stored value decodes to an image equal to ctx's outside the A2 live bytes (S1/D7). When it
 * does not (key i is written), W862: an A2 image is written with the stored image's volatile bytes — taken here, under the
 * write's own lock and read — so only bytes someone owns (the user, the OLT through config_onu, the host) ever change the
 * env; a stored image that is absent, undecodable or short gives the live bytes (stock's save). */
bool sfp_same_image(u32 i, const char *stored, void *ctx, const char **value)
{
	static u8 st[SFP_IMG], kv[SFP_IMG];
	static char enc[4][SFP_ENC_MAX];
	struct sfp_same *c = ctx;
	if (i >= 4 || c->minor[i] < 0) return false;
	c->ident[i] = 0;
	memset(st, 0, sizeof st);
	u32 dec = 0;
	if (sfp_decode(stored, st, &dec) != 0) return false;
	if (sfp_img_unchanged(c->minor[i], c->img[i], st)) return true;
	if (c->minor[i] == 1 && dec >= SFP_IMG) c->ident[i] = sfp_ident_changed(st, c->img[i]);   /* W922 */
	memcpy(kv, c->img[i], SFP_IMG);
	if (dec >= SFP_IMG && sfp_img_keep_stored_volatile(c->minor[i], kv, st) &&
	    sfp_encode(enc[i], sizeof enc[i], img_key(c->minor[i]), kv, SFP_IMG))
		*value = enc[i];
	return false;
}

/* one env_update for one image, masked compare under the write's own lock and read (S1) */
int sfp_store_image(int minor, const u8 *img, const char *why, bool *written)
{
	static char enc[SFP_ENC_MAX];
	static u8 view[SFP_IMG];
	if (minor == 0) {                                   /* SFP-BR-LANE: the stored A0 keeps its own byte 12 */
		memcpy(view, img, SFP_IMG);
		if (sfp_br_unapply(view)) img = view;
	}
	if (!sfp_encode(enc, sizeof enc, img_key(minor), img, SFP_IMG)) { OUT("Base64 encoding error\n"); return -1; }
	const char *n[1] = { img_key(minor) }, *v[1] = { enc };
	struct sfp_same c = { { (s8)minor, -1, -1, -1 }, { img, 0, 0, 0 }, { 0, 0, 0, 0 } };
	return env_update(n, v, 1, why, written, sfp_same_image, &c);   /* written only if it differs (S1) */
}

/* fn_4046f8 + D8: read the whole image from the driver (stock's get of 640 bytes) and store it (S1: only when an owned byte
 * differs; W862: with the stored image's run-time bytes, sfp_same_image) — unless the region
 * was never loaded (sfp_region_loaded): then nothing is stored and 1 is returned, so a `-s` caller can patch the
 * stored image instead. Returns 0 stored-or-unchanged, 1 unloaded, < 0 error (ENV_EUNREADABLE: env not readable). */
static int save_image(int minor, const char *why, u8 *img)
{
	memset(img, 0, SFP_IMG);
	if (dev_get(minor, img, SFP_IMG, 0)) { OUT("Reading EEPROM %d info Error\n", minor); return -1; }
	if (!sfp_region_loaded(minor, img)) return 1;
	return sfp_store_image(minor, img, why, 0);
}

/* TASKS #586 (W751; sfp_img.h sfp_loid_write_mode): the auth mode an EMPTY write of LOID field idx (9/10) leaves — a2 = the A2
 * after the field write, prev / pw_before = A2[232] / A2[191..200] before it. env nPassword is read only here (a clear is rare)
 * and only in -g's own form; the reason goes to syslog, never a value. Returns the mode, *pw as sfp_loid_write_mode. */
static u8 loid_clear_mode(u32 idx, const u8 *a2, u8 prev, const u8 *pw_before, const u8 **pw, u8 envb[10])
{
	static char v[ENV_V];
	int g = env_get("nPassword", v, sizeof v);
	bool known = g != ENV_UNREADABLE, have = g == 0 && sfp_npw_canon(v, envb);
	explicit_bzero(v, sizeof v);
	u8 m = sfp_loid_write_mode(idx, a2, prev, pw_before, known, have ? envb : 0, pw);
	const struct sfp_field *o = &sfp_fields[idx == 9 ? 10 : 9];
	const char *why = prev == 2 ? "PLOAM-password mode kept" : prev != 1 ? "no auth mode before: an empty write creates none"
		: sfp_loid_has_value(a2 + o->off, o->len) ? "the other LOID field still holds a value"
		: !known ? "the U-Boot environment could not be read" : m == 2 ? "PLOAM password from env nPassword"
		: g == 0 ? "env nPassword is not in sfp_i2c -g's form" : "no nPassword in the U-Boot environment";
	slog(LOG_NOTICE, "%s cleared: auth mode A2[232] %u -> %u (%s)", idx == 9 ? "LOID" : "LOID password",
		  prev, m, why);
	return m;
}

/* S2/D8: `-s` before `-d yes` (stock2's S60 config_onu init runs before S62 sfp_eeprom.sh): patch the STORED
 * image — the one `-d yes` is about to load — exactly as a correctly ordered boot would have: A2 gets -d's CC_DMI,
 * then the field; an A0 field gets -s's CC_BASE/CC_EXT. The driver received the same field as stock (above). */
static int patch_stored_image(int minor, u32 idx, const u8 *field, u32 off, u32 len)
{
	u8 img[SFP_IMG];
	memset(img, 0, sizeof img);
	img[0] = 0xff;
	int e = sfp_env_image(minor, img, false, 0);
	if (e < 0) {                                        /* W488 F1: no image is built from the built-in default */
		env_unreadable("-s before -d yes: the field is in the EEPROM but NOT stored (the stored image could not be "
			       "read)");
		return -1;
	}
	if (!e) memcpy(img, minor ? sfp_default_a2 : sfp_default_a0, minor ? 384 : 256);
	u8 prev = img[232], pwb[10], envb[10];
	memcpy(pwb, img + 191, sizeof pwb);
	if (minor == 1) {
		sfp_checksums(img, 1);                          /* what `-d yes` does after loading */
		if (idx == 9 || idx == 10) img[232] = 1;
		else if (idx == 11) {                           /* W1036: the byte follows the field (sfp_pw_write_mode) */
			bool wr;
			img[232] = sfp_pw_write_mode(field, prev, &wr);
			if (!wr) return 0;
		}
	}
	memcpy(img + off, field, len);
	if (minor == 1 && (idx == 9 || idx == 10) && !sfp_loid_has_value(field, len)) {     /* #586: the stored image's own mode */
		const u8 *pw;
		img[232] = loid_clear_mode(idx, img, prev, pwb, &pw, envb);
		if (pw) memcpy(img + 191, pw, 10);
	}
	explicit_bzero(pwb, sizeof pwb);
	explicit_bzero(envb, sizeof envb);
	if (minor == 0) sfp_checksums(img, 0);
	slog(LOG_NOTICE, "EEPROM %d not loaded yet: field %u written into the stored %s instead", minor,
		  idx, img_key(minor));
	int r = sfp_store_image(minor, img, "set-string before load", 0);
	if (r == ENV_EUNREADABLE) env_unreadable("-s before -d yes: the field is in the EEPROM but NOT stored");
	return r;
}

static void save_or_patch(int minor, u32 idx, const u8 *field, u32 off, u32 len)
{
	u8 img[SFP_IMG];
	char why[24];
	snprintf(why, sizeof why, "set-string %u", idx);
	int r = save_image(minor, why, img);
	if (r == 1) patch_stored_image(minor, idx, field, off, len);
	else if (r == ENV_EUNREADABLE) env_unreadable("-s: the field is in the EEPROM but NOT stored in the env");
}

/* ------------------------------------------------------------------------------------ IO4: A0h vendor fields */
/* IO4 (W680; harvest decision APPLY, HARVEST_DECISIONS_2026-10-04.md §7; IMPL_EEPROM_VENDOR_FIELDS.md): some host routers and
 * switches whitelist SFP modules by the vendor name / OUI / part number / revision / serial / date code they read from
 * A0h. An Expert user sets them in /etc/config/sfp_eeprom `default`: a0_vendor_name, a0_vendor_oui, a0_vendor_pn,
 * a0_vendor_rev, a0_vendor_sn, a0_date_code (NEW options, absent by default — the vendor's vendor_name / vendor_partno /
 * vendor_rev / vendor_oui / serial_no / datecode stay what they were in stock2: never read, its vendor_config() is
 * commented out, so their 'Lantiq' defaults never reach the EEPROM). EMPTY = the field stays as it is (a unit's stored A0
 * carries its maker's strings, DATA §1); a set value goes into the EEPROM and the STORED image (sfp_a0_low_128), written
 * only when a byte changes, CC_BASE / CC_EXT recomputed. Who applies: `-d yes` at every boot load (a0v_boot below) and the
 * monitor daemon on its reload (an sfp_eeprom commit: omci_ngd's sfp_reload — W933; sfp_daemon.c a0v_live). */
u32 sfp_a0v_config(u8 want[SFP_A0V_N][SFP_A0V_MAXLEN], u32 *refused, bool to_stderr)
{
	u32 set = 0;
	*refused = 0;
	for (u32 f = 0; f < SFP_A0V_N; f++) {
		char path[64], v[80];
		snprintf(path, sizeof path, "sfp_eeprom.default.%s", sfp_a0v_fields[f].opt);
		int g = ucf_get_str(path, v, sizeof v);
		int r = g == 0 ? sfp_a0v_parse(f, v, want[f]) : g == -ENOBUFS ? SFP_A0V_E_LONG : SFP_A0V_EMPTY;
		if (r == SFP_A0V_SET) set |= 1u << f;
		else if (r < 0) {
			*refused |= 1u << f;
			slog(LOG_WARNING, "sfp_eeprom.default.%s not applied: %s", sfp_a0v_fields[f].opt, sfp_a0v_error(r));
			if (to_stderr) ERR("sfp_i2c: sfp_eeprom.default.%s not applied: %s\n", sfp_a0v_fields[f].opt, sfp_a0v_error(r));
		}
		explicit_bzero(v, sizeof v);                     /* the serial is personal (D12): no copy left behind */
	}
	return set;
}

void sfp_a0v_names(char *out, u32 cap, u32 mask)
{
	strbuf sb;
	sb_init(&sb, out, cap);
	for (u32 f = 0; f < SFP_A0V_N; f++)
		if (mask >> f & 1) sb_printf(&sb, "%s%s", sb.len ? ", " : "", sfp_a0v_fields[f].opt);
	if (!sb.len) sb_puts(&sb, "-");
}

bool sfp_a0v_original(u8 *a0)
{
	char t[SFP_A0V_REC_LEN + 8];
	long n = io_read_file(SFP_A0V_RECORD, t, sizeof t);
	return n > 0 && sfp_a0v_rec_parse(t, (u32)n, a0);
}

void sfp_a0v_record(const u8 *a0_before)
{
	char t[SFP_A0V_REC_LEN + 1];
	struct stat st;
	if (stat(SFP_A0V_RECORD, &st) == 0) return;                      /* written once, never replaced */
	u32 n = sfp_a0v_rec_format(t, a0_before);
	mkdir("/etc/omci-ng", 0755);
	int r = io_replace_file(SFP_A0V_RECORD, t, n, 0600);
	if (r) slog(LOG_WARNING, "the record of the original A0 vendor fields (%s) could not be written (error %d): "
			 "the change is applied all the same", SFP_A0V_RECORD, r);
	else slog(LOG_NOTICE, "the A0 vendor fields as they were before this first change are kept in %s",
		       SFP_A0V_RECORD);
}

/* `-d yes` (the boot load, S11 and S26): after both instances were loaded, put the configured fields over the A0 this run
 * loaded — in the driver and in the stored image (ONE env_update, only when a field's bytes differ from what was loaded;
 * so a value is written ONCE: the next boot loads it from the stored image and finds nothing to do). Nothing happens for a
 * physical A0 EEPROM (another module answers 0x50; `-d yes` skipped A0), an A0 this run did not load, or an env that
 * could not be read. One stderr + syslog line naming the fields (never a value). The exit code is unchanged (S8). */
static void a0v_boot(bool hw_present)
{
	static u8 img[SFP_IMG];
	u8 want[SFP_A0V_N][SFP_A0V_MAXLEN], before[96];
	char names[128], msg[256];
	u32 refused = 0, set = sfp_a0v_config(want, &refused, true);
	if (!set) return;
	if (hw_present) {
		slog(LOG_WARNING, "a physical A0 EEPROM answers at 0x50: the sfp_eeprom a0_* vendor fields are not applied");
		return;
	}
	if (!(g_loaded_here & 1) || g_env_failed) return;
	memset(img, 0, sizeof img);
	if (dev_get(0, img, SFP_IMG, 0) < 0) return;
	memcpy(before, img, sizeof before);
	u32 ch = sfp_a0v_apply(img, want, set);
	explicit_bzero(want, sizeof want);
	if (!ch) return;                                                    /* the loaded A0 already holds them */
	sfp_a0v_record(before);
	sfp_a0v_names(names, sizeof names, ch);
	int r = dev_set(0, img, 96, 0);
	if (r) {
		snprintf(msg, sizeof msg, "A0 vendor fields (%s) NOT set: writing the EEPROM failed (ret=%d)", names, r);
	} else {
		memcpy(g_a0_now, img, sizeof g_a0_now);     /* SFP-BR-LANE: br_boot's base is what the driver holds now */
		bool written = false;
		r = sfp_store_image(0, img, "A0 vendor fields", &written);
		if (r == ENV_EUNREADABLE) env_unreadable("A0 vendor fields set in the EEPROM but NOT stored");
		snprintf(msg, sizeof msg, "A0 vendor fields set from sfp_eeprom: %s (%s)", names,
			    r ? "in the EEPROM for this boot; storing them in the U-Boot environment FAILED, the next boot tries "
				"again" : "stored");
	}
	ERR("sfp_i2c: %s\n", msg);
	slog(r ? LOG_ERR : LOG_NOTICE, "%s", msg);
}

/* SFP-BR-LANE (TASKS #623): `-d yes`, after a0v_boot (which stores what it changes — byte 12 is not derived yet, so its save
 * is the plain one): A0h byte 12 := the host lane's value (or the override) in the EEPROM ONLY, CC_BASE recomputed; the run
 * record says so for every later save this boot. base = the A0[0..63] this run loaded (= the stored image, a0v_boot's fields
 * included). Nothing for a physical A0 EEPROM, an A0 this run did not load, or an env that could not be read (no record: a
 * save stores the live bytes, which are the stored ones). One syslog line when the byte differs from the stored one. */
static void br_boot(bool hw_present)
{
	u8 img[64];
	struct sfp_br b;
	memset(&b, 0, sizeof b);
	if (hw_present || !(g_loaded_here & 1) || g_env_failed) { unlink(SFP_BR_RUN); return; }
	memcpy(img, g_a0_now, sizeof g_a0_now);
	memcpy(b.base, img, 64);
	u8 ovr = 0;
	b.src = sfp_br_config(&ovr, true);
	b.lane = b.src == SFP_BR_SRC_LANE ? sfp_br_lane_env() : -1;
	if (b.lane < 0 && b.src == SFP_BR_SRC_LANE) {     /* cannot happen after a load from the env; never guess */
		unlink(SFP_BR_RUN);
		return;
	}
	b.value = sfp_br_want(b.src, ovr, b.lane, b.base);
	if (sfp_br_put(img, b.value, b.base)) {
		int r = dev_set(0, img, 64, 0);
		b.applied = r == 0;
		if (r) {
			slog(LOG_ERR, "EEPROM bit rate NOT set to %u MBd: writing the EEPROM failed (error %d)",
				  (u32)b.value * 100u, r);
			b.value = b.base[SFP_BR_OFF];
		} else {
			slog(LOG_NOTICE, "EEPROM bit rate %u -> %u MBd %s (the router reads it at its next EEPROM read)",
				  (u32)b.base[SFP_BR_OFF] * 100u, (u32)b.value * 100u, sfp_br_why(b.src, b.lane));
		}
	}
	sfp_br_run_write(&b);
}

/* ------------------------------------------------------------------------------------ TASKS #624: write protection */
/* SFP-WP (TASKS #624, user 2026-10-15; DEVIATIONS §G "sfp_i2c -p acts"): sfp_eeprom.default.write_protect. '1' = the Lantiq SDK's
 * set (sfp_img.h sfp_wp_sdk); '0', empty or absent = none — Huawei stock (stock2's sfp_eeprom.sh has the three SDK lines
 * commented out, and its -p only parses). Anything else is logged (and on stderr when to_stderr) and read as '0'. */
int sfp_wp_config(bool to_stderr)
{
	char v[16];
	int g = ucf_get_str("sfp_eeprom.default.write_protect", v, sizeof v);
	int r = sfp_wp_parse(g == 0 ? v : 0);
	if (r < 0) {
		slog(LOG_WARNING, "sfp_eeprom.default.write_protect is neither '1' nor '0': write protection left off");
		if (to_stderr) ERR("sfp_i2c: sfp_eeprom.default.write_protect is neither '1' nor '0': write protection left off\n");
		r = 0;
	}
	return r;
}

/* the SDK set into the driver for one minor: ONE wp_mask_set of all 256 bytes from the table (sfp_wp_sdk — the single source of
 * the set, so the bytes in the driver are the table's, A2h 110's 0x87 included), with whatever the driver held above the set's
 * 0..127 kept (OR-ed in: a `sfp_i2c -p` there stays; read back first with wp_mask_get — if that fails, the table alone).
 * The same result as the SDK script's three lines. 0 or the write's rc. */
int sfp_wp_apply_sdk(int minor)
{
	u8 t[256], cur[256];
	sfp_wp_sdk(minor, t);
	if (dev_wp_get(minor, cur) == 0)
		for (u32 i = SFP_WP_SDK_END; i < 256; i++) t[i] |= cur[i];
	return dev_wp_mask_set(minor, t, 256, 0);
}

/* `-d yes` (S11 sfp_eeprom_early, before its `-P enable`; again at S26): with write_protect '1' the SDK set goes into the
 * driver before the host can reach the EEPROM. With '0' NOTHING is issued (the module's init zeroed wp[]; the daemon lifts a
 * set it finds on a later SIGHUP). Never a flash write: wp[] lives in the driver's region only. */
static void wp_boot(void)
{
	if (sfp_wp_config(true) != 1) return;
	for (int m = 0; m < 2; m++) {
		int r = sfp_wp_apply_sdk(m);
		if (r) {
			ERR("sfp_i2c: write protection of EEPROM %d NOT set, ret=%d\n", m, r);
			slog(LOG_ERR, "write protection of EEPROM %d NOT set (ret=%d)", m, r);
		}
	}
	slog(LOG_NOTICE, "write protection on (sfp_eeprom.default.write_protect): the host cannot change A0h 0-127, "
		  "A2h 0-127 or A2h 110 bits 7/2/1/0");
}

/* `-p` (stock's grammar; stock2 only parses it, SPEC §1.2 — ours acts, as the Lantiq tool that ships with an active SDK
 * script does, Nokia G-010S-A @0x40154c): -p 1|en sets, -p 0|dis clears, -p 2|mask -m M writes M into wp[] — on minor
 * index >> 8 from index & 0xFF, count = -l (1 when absent or < 1). Nothing without -i (the acting tool's own rule). The driver
 * bounds start + count to 256 and answers -3 past it. Returns 0, or 1 after one stderr line (the exit code: ours, like -X). */
static int wp_cli(int mode, int index, int length, s64 mask)
{
	int minor;
	u32 start, count = length < 1 ? 1u : (u32)length;
	if (!sfp_wp_index((u32)index, &minor, &start)) {
		ERR("Error: -p index %d is past A2h (0..511: A0h 0..255, A2h 256..511)\n", index);
		return 1;
	}
	int r;
	if (mode == 2) {
		if (mask < 0 || mask > 0xFF) {
			ERR("Error: -p 2 needs -m <mask> (one byte, 0..0xff)\n");
			return 1;
		}
		u8 b[256];
		memset(b, (int)mask, sizeof b);
		r = count > 256 ? -3 : dev_wp_mask_set(minor, b, count, start);
	} else {
		r = dev_wp_range(minor, mode == 1, start, count);
	}
	if (r) {
		ERR("Error: write protection of EEPROM %d bytes %u..%u failed, ret=%d\n", minor, start, start + count - 1, r);
		return 1;
	}
	if (mode == 2)
		slog(LOG_NOTICE, "write protection: A%ch %u..%u mask 0x%02x (sfp_i2c -p 2)", minor ? '2' : '0', start,
			  start + count - 1, (u32)mask);
	else
		slog(LOG_NOTICE, "write protection: A%ch %u..%u %s (sfp_i2c -p %d)", minor ? '2' : '0', start,
			  start + count - 1, mode ? "protected" : "released", mode);
	return 0;
}

/* ------------------------------------------------------------------------------------ D31: factory thresholds */
/* D31 (user, 2026-10-01; DECISIONS.md): a unit whose STORED A2 alarm/warning thresholds are all zero — an S2 victim
 * (stock2's `-s` before `-d yes` stored zeros+field, SPEC §5.1) — makes the host read every high alarm and warning as
 * asserted. At the boot load (`-d yes`: the boot's early stage at S11, again in its chain at S21 — sfp_eeprom_early / sfp_eeprom.sh boot until TASKS #657 B), when
 *   (a) the A2 region is LOADED (D8's F3 predicate, sfp_region_loaded: this run has just loaded it),
 *   (b) the stored image's A2[0..39] are all zero, and
 *   (c) the A0 this run loaded is the MA5671A's (sfp_a0_is_ma5671a),
 * the factory table (sfp_ma5671a_thresholds) goes into the driver and into the stored image — A2[0..39] ONLY, every
 * other byte of the stored image as it was read (A2[95], the CC_DMI, too: `-d yes` recomputes it in the driver at
 * every load) — through env_update: ONE env write, under the env lock, re-checked on that locked read (the stored
 * value must still be byte-identical to the image this run loaded, else nothing is written). One syslog + stderr line.
 * The next boot's stored thresholds are no longer zero, so the whole cost there is the 40-byte test in (b), on bytes
 * already decoded. An env write that fails leaves the table in the driver for this boot and is retried at the NEXT
 * boot: one attempt per boot — the per-boot marker below (boot_id-stamped, tmpfs) also stops S26's second `-d yes`
 * from writing again; the daemon publishes it as `thresholds_restored`. The `-d yes` exit code is unchanged (0 when
 * the load worked; S8: env write failures go to syslog, not to the exit code). */
#define THR_MARKER "/var/run/omci-ng/sfp_i2c.thr_restored"
static bool thr_marker(u32 *at_s, bool *stored)
{
	char id[64], buf[128];
	long n = io_read_file(THR_MARKER, buf, sizeof buf - 1);
	if (n <= 0) return false;
	buf[n] = 0;
	boot_id(id, sizeof id);
	u32 l = (u32)strlen(id), a = 0, st = 0;
	if (strncmp(buf, id, l) || buf[l] != ' ') return false;              /* another boot's (or no) marker */
	char *p = buf + l + 1, *q = p;
	while (*q && *q != ' ') q++;
	if (*q != ' ') return false;
	*q++ = 0;
	for (char *e = q; *e; e++) if (*e == '\n') { *e = 0; break; }
	if (parse_u32_full(p, 10, &a) || parse_u32_full(q, 10, &st) || st > 1) return false;
	if (at_s) *at_s = a;
	if (stored) *stored = st == 1;
	return true;
}
bool sfp_thr_restored(u32 *at_s, bool *stored) { return thr_marker(at_s, stored); }

struct thr_same { const u8 *orig; bool raced; };
/* env_update's check under the write's own lock and read: write only if the stored image is STILL the one this run
 * loaded (byte for byte). Anything else — another writer in between — drops the key: nothing is written. */
static bool thr_same(u32 i, const char *stored, void *ctx, const char **value)
{
	static u8 st[SFP_IMG];
	struct thr_same *c = ctx;
	u32 dec = 0;
	(void)i;
	(void)value;                                    /* the stored image itself, A2[0..39] replaced: nothing to keep */
	memset(st, 0, sizeof st);
	/* SFP-CC: orig is the image as the load SERVED it (cc_repair corrected its CC_DMI), so compare the stored one the same way —
	 * else a stored stale CC_DMI reads as another writer and the restore is never stored (W1243) */
	if (sfp_decode(stored, st, &dec) == 0 && dec >= SFP_IMG && (sfp_cc_fix(st, 1, 0), !memcmp(st, c->orig, SFP_IMG)))
		return false;
	c->raced = true;
	return true;
}

static void thr_say(int prio, const char *msg)
{
	ERR("sfp_i2c: %s\n", msg);
	slog(prio, "%s", msg);
}

static void thr_restore(const u8 *a0id, const u8 *a2, u32 dec)
{
	static u8 orig[SFP_IMG], img[SFP_IMG];
	static char enc[SFP_ENC_MAX], msg[320];
	/* cheapest first: on every healthy boot the first test ends it */
	if (!sfp_thresholds_zero(a2) || dec < SFP_IMG || !sfp_a0_is_ma5671a(a0id) || !sfp_region_loaded(1, a2)) return;
	int r = dev_set(1, sfp_ma5671a_thresholds, sizeof sfp_ma5671a_thresholds, 0);
	if (r) {
		snprintf(msg, sizeof msg, "the stored A2 alarm thresholds are all zero, but writing the MA5671A factory ones "
			    "to the EEPROM failed (ret=%d): nothing restored", r);
		thr_say(LOG_ERR, msg);
		return;
	}
	bool stored_before = false;
	if (thr_marker(0, &stored_before)) {               /* this boot already tried (and the stored ones are still 0) */
		snprintf(msg, sizeof msg, "restored the MA5671A factory A2 alarm thresholds in the EEPROM for this boot (the "
			    "stored ones are still all zero); storing them was already tried this boot: the next boot tries again");
		thr_say(LOG_WARNING, msg);
		return;
	}
	memcpy(orig, a2, SFP_IMG);
	memcpy(img, a2, SFP_IMG);
	memcpy(img, sfp_ma5671a_thresholds, sizeof sfp_ma5671a_thresholds);     /* A2[0..39], and so CC_DMI: */
	sfp_checksums(img, 1);              /* SFP-CC (W1243): the stored image's CC_DMI over the thresholds it stores, as -d's */
	bool written = false;
	struct thr_same c = { orig, false };
	if (!sfp_encode(enc, sizeof enc, img_key(1), img, SFP_IMG)) r = -1;
	else {
		const char *n[1] = { img_key(1) }, *v[1] = { enc };
		r = env_update(n, v, 1, "factory alarm thresholds", &written, thr_same, &c);
	}
	bool ok = !r && written && !c.raced;
	char mk[112], id[64];
	boot_id(id, sizeof id);
	int ml = snprintf(mk, sizeof mk, "%s %u %u\n", id, (u32)(mono_ms() / 1000u), ok ? 1u : 0u);
	mkdir("/var/run", 0755);
	mkdir("/var/run/omci-ng", 0755);
	io_replace_file(THR_MARKER, mk, (size_t)ml, 0644);
	if (ok)
		snprintf(msg, sizeof msg, "restored the MA5671A factory A2 alarm thresholds: the stored ones were all zero");
	else if (c.raced)
		snprintf(msg, sizeof msg, "restored the MA5671A factory A2 alarm thresholds in the EEPROM for this boot (the "
			    "stored ones were all zero), NOT stored: sfp_a2_info changed since it was read; the next boot tries again");
	else
		snprintf(msg, sizeof msg, "restored the MA5671A factory A2 alarm thresholds in the EEPROM for this boot (the "
			    "stored ones were all zero), but storing them in the U-Boot environment failed (error %d): the next "
			    "boot tries again", r);
	thr_say(ok ? LOG_NOTICE : LOG_ERR, msg);
}

/* ------------------------------------------------------------------------------------ -s */
/* the field idx (not 8) := buf[0..len): the auth-mode byte, the device, the checksums, the stored image — shared by -s and -X */
static int set_field(u32 idx, const u8 *buf)
{
	/* #586 (W751): an EMPTY LOID / LOID password (nothing -g would mirror) no longer forces LOID mode — the field first, then
	 * the mode loid_clear_mode decides from the EEPROM's own bytes (read before and after); a device read that fails keeps
	 * stock's order and its mode 1 */
	u8 a2[227], prev = 1;
	bool clr = idx - 9 < 2 && !sfp_loid_has_value(buf, sfp_fields[idx].len) && !dev_get8(1, 232, &prev) &&
		   !dev_get(1, a2, sizeof a2, 0);
	if (idx - 9 < 2 && !clr) dev_set8(1, 232, 1);
	else if (idx == 11) {
		/* W1036 (W1044 O1): the byte follows the field (sfp_img.h sfp_pw_write_mode) — a cleared password is the factory
		 * mode, never 2; a clear in LOID mode writes nothing. A value is stock's 2 with stock's ioctls (the mode before is
		 * read only for a clear); the mode before unreadable: 0 */
		u8 pp = 0;
		bool wr = true, val = sfp_pw_has_value(buf);
		u8 m = val ? 2 : !dev_get8(1, 232, &pp) ? sfp_pw_write_mode(buf, pp, &wr) : 0;
		if (!wr) return 0;
		dev_set8(1, 232, m);
	}
	if (idx >= 12) return -1;
	const struct sfp_field *f = &sfp_fields[idx];
	int r = dev_set(f->minor, buf, f->len, f->off);
	if (r) return r;
	if (clr) {
		u8 pwb[10], envb[10];
		const u8 *pw;
		memcpy(pwb, a2 + 191, sizeof pwb);
		memcpy(a2 + f->off, buf, f->len);            /* the A2 as it is now */
		u8 m = loid_clear_mode(idx, a2, prev, pwb, &pw, envb);
		if (pw) dev_set(1, pw, 10, 191);
		dev_set8(1, 232, m);
		explicit_bzero(pwb, sizeof pwb);
		explicit_bzero(envb, sizeof envb);
		explicit_bzero(a2, sizeof a2);
	}
	if (f->minor == 0) {
		r = fix_checksums(0);
		if (r) return r;
	}
	save_or_patch(f->minor, idx, buf, f->off, f->len);
	return 0;
}

static int set_string(u32 idx, const char *str)
{
	if (idx == 8) {                                  /* fn_4047f8: the GPON SN parser */
		u8 sn[8];
		sfp_sn_bytes(sn, str);                      /* S7 */
		int r = dev_set(1, sn, 8, 233);
		if (r) return r;
		save_or_patch(1, 8, sn, 233, 8);
		return 0;
	}
	if (idx >= 12) return -1;                        /* stock: no write (its mode-byte tests are false here) */
	u8 buf[256];
	sfp_field_fill(buf, &sfp_fields[idx], str);
	return set_field(idx, buf);
}

/* X1 (ours): `-i<idx> -X <hex>` — the field's bytes as 2..2*len hex digits, the rest of the field padded like -s pads it
 * (sfp_fields[idx].pad). An argv string ends at its first 0x00, so this is the only way a field can hold a 0x00 before
 * other bytes (config_onu: a PLOAM password in hex notation). Index 8 has its own parser (-s) and is refused, as is an
 * index >= 12 and any malformed hex: SET_HEX_BAD, the EEPROM untouched (the auth-mode byte included), nothing printed of
 * the value. Otherwise set_field's result (a device error as -s reports it). */
#define SET_HEX_BAD (-1000)
static int set_hex(u32 idx, const char *hex)
{
	if (idx >= 12 || idx == 8) return SET_HEX_BAD;
	const struct sfp_field *f = &sfp_fields[idx];
	u8 buf[256];
	int n = sfp_hex_bytes(hex, buf, f->len);
	if (n < 0) return SET_HEX_BAD;
	for (u32 i = (u32)n; i < f->len; i++) buf[i] = (u8)f->pad;
	int r = set_field(idx, buf);
	explicit_bzero(buf, sizeof buf);
	return r;
}

/* ------------------------------------------------------------------------------------ -r */
static int read_location(int width, int len, u32 pos)
{
	while (len >= 1) {
		OUT("%08x: ", pos);
		u32 cur = pos;                                 /* F19: u32 — `-i 2147483647` wrapped a signed int (UB) */
		int rem = len - width, err = 0;
		for (;;) {
			int minor = (int)(cur / 640), off = (int)(cur % 640);
			if (width == 1) {
				u8 b;
				err = dev_get8(minor, (u32)off, &b);
				if (!err) OUT(" %02x", b);
			} else if (width == 2) {
				u16 w;
				err = dev_get16(minor, (u32)off, &w);
				if (!err) OUT(" %04x", w);
			} else if (width == 4) {
				u32 d;
				err = dev_get32(minor, (u32)off, &d);
				if (!err) OUT(" %08lx", (unsigned long)d);
			}
			cur += (u32)width;
			len = rem;
			if (cur - pos >= 16u || rem < 1) {
				OUT("\n");
				if (err) return err;
				pos = cur;
				break;
			}
			rem -= width;
		}
	}
	return 0;
}

/* -t / Realtime Values: sfp_print_values, sfp_read_thresholds are in sfp_dev.c (W933: the verbs and the EEPROM monitor, now a
 * module of omci_ngd, both use them) */

/* ------------------------------------------------------------------------------------ -g */
static bool ascii_run(const u8 *img, u32 from, u32 to)
{
	for (u32 i = from; i < to; i++) {
		if (img[i] & 0x80) { ERR("[%d] 0x%x is not an ascii character.\n", (int)i, img[i]); return false; }
		if (!img[i]) break;
	}
	return true;
}

/* -g PRINTS the GPON serial of the stored image (stock's fn_403f98 text "nSerial=<serial>"): the A2 serial A2[233..240] when it
 * is not the default image's and its first four bytes are characters (S18: a control byte is no serial), else the A0 vendor
 * serial up to its first space (IO4: the one A0 held before the first a0_vendor_sn change). The env, the LOID / password
 * fields and the auth mode are read for nothing else.
 * #CLONE-DELTA(one identity store) W922 (TASKS #657 D2 step 2, DEVIATIONS §G "one store per identity value"): stock's -g
 * also MIRRORED the stored image into the U-Boot env — nSerial, and by the auth mode A2[232] nPassword (mode 2) or the LOID
 * pair (mode 1), deleting the others (S4, S19 kept nPassword). Ours writes nothing: the four env anchors have ONE writer,
 * config_onu's persist step, from /etc/config/gpon (src/config_onu/config_onu.c "the env ANCHORS"). A credential the
 * configuration names is no longer replaced in the env by whatever the stored image holds (a failed EEPROM write, a host
 * write, a LOID beside a PLOAM password: the mode-2 delete of the LOID pair at every boot). */
static void get_gpon_sn(void)
{
	static char val[ENV_V], sn[24];
	static u8 img[SFP_IMG];
	int bad;
	bool ctrl;
	memset(sn, 0, sizeof sn);
	memset(img, 0, sizeof img);
	int g = env_get("sfp_a2_info", val, sizeof val);
	if (g == ENV_UNREADABLE) { env_unreadable("-g printed nothing"); return; }      /* W488 F1 */
	if (g == 0) {
		if (sfp_decode(val, img, 0)) { ERR("sfp_a2_info decode error %d\n", -1); return; }
		/* stock's ASCII checks of the LOID pair in LOID mode (A2[232] == 1): their stderr lines are kept, nothing is mirrored */
		if (img[232] == 1) {
			(void)ascii_run(img, 191, 215);
			(void)ascii_run(img, 215, 227);
		}
		int r = sfp_a2_serial(img, sn, &bad, &ctrl);        /* W922: the ONE rule (sfp_img.h), config_onu's too */
		if (r < 0) { ERR("[%d] 0x%x is not an ascii character.\n", bad, img[233 + bad]); return; }
		if (r > 0) { OUT("nSerial=%s\n", sn); return; }
		if (ctrl) slog(LOG_WARNING, "A2 serial number holds a control character: using the A0 vendor serial");
	}
	/* the A0 fallback: the vendor serial number A0[68..83] up to the first space */
	g = env_get("sfp_a0_low_128", val, sizeof val);
	if (g == ENV_UNREADABLE) { env_unreadable("-g printed nothing"); return; }
	if (g != 0) return;
	if (sfp_decode(val, img, 0)) { ERR("sfp_a0_info decode error %d\n", -1); return; }
	/* IO4 (W680): the A0 vendor serial is ALSO a host-facing field an Expert user may set (sfp_eeprom a0_vendor_sn). That
	 * must never move the GPON serial: this fallback reads the serial the A0 held BEFORE the first such change (the record
	 * sfp_a0v_record keeps), and, without a record while a0_vendor_sn is configured, none at all */
	u8 orig[96];
	char cfg[80];
	int cg;
	cfg[0] = 0;
	bool rec = sfp_a0v_original(orig);
	bool set = !rec && (((cg = ucf_get_str("sfp_eeprom.default.a0_vendor_sn", cfg, sizeof cfg)) == 0 && cfg[0]) || cg == -ENOBUFS);
	explicit_bzero(cfg, sizeof cfg);
	if (!sfp_a0_serial(img, rec ? orig : NULL, set, sn))
		slog(LOG_WARNING, "the A0 vendor serial is set from sfp_eeprom (a0_vendor_sn) and %s is missing: the GPON serial "
			  "is not taken from it", SFP_A0V_RECORD);
	if (!sn[0]) slog(LOG_WARNING, "no serial number in A0 either: no GPON serial printed");
	OUT("nSerial=%s\n", sn);
}

/* ------------------------------------------------------------------------------------ R1: -R ident|image (ours, W876) */
/* A configuration restore (omng unit_env, TASKS #639) rewrites the STORED A2 image (env sfp_a2_info) while the engine still
 * holds what the boot loaded — and every later save of the engine's A2 (config_onu init at the shutdown's K15 and at the next
 * start, through -s; the monitor daemon's host-write flush) stores the LIVE image: the identity the restore replaced came back
 * (the r660 spare, 2026-10-22, W876 §8). `-R ident` puts the stored image's identity bytes (sfp_img.c sfp_a2_identity_copy —
 * the same list the restore writes) into the live A2h; `-R image` every byte but the ones the unit itself rewrites
 * (sfp_a2_volatile), for a restore that installed a whole image. Only the bytes that differ go to the driver; NOTHING to the env
 * (the stored image already holds them — W862's rule, an unchanged owned byte never writes, holds), and the run-time bytes stay
 * the engine's. An A2h never loaded (the driver zeroed it at insmod, no -d yes yet) is left alone: the boot's -d yes loads the
 * stored image. rc 0 done or nothing to do · 1 the env unreadable, no whole stored image, a driver read / write failure.
 * ONE syslog line with the byte count when bytes were written, never a value. */
static int reload_a2(bool whole)
{
	static u8 st[SFP_IMG], live[SFP_IMG], want[SFP_IMG];
	u32 dec = 0, n = 0;
	int rc = 1;
	memset(st, 0, sizeof st);
	st[0] = 0xff;
	int e = sfp_env_image(1, st, false, &dec);
	if (e < 0) {
		env_unreadable("-R loaded nothing into the EEPROM");
		goto out;
	}
	if (!e || dec < SFP_IMG) {
		ERR("sfp_i2c: -R: no whole stored A2h image (sfp_a2_info) to load from\n");
		goto out;
	}
	memset(live, 0, sizeof live);
	if (dev_get(1, live, SFP_IMG, 0)) {
		OUT("Reading EEPROM %d info Error\n", 1);
		goto out;
	}
	if (!sfp_region_loaded(1, live)) {
		slog(LOG_NOTICE, "EEPROM 1 not loaded yet: nothing loaded now, the boot load takes the stored image");
		rc = 0;
		goto out;
	}
	memcpy(want, live, sizeof want);
	if (whole) {
		for (u32 i = 0; i < SFP_IMG; i++)
			if (!sfp_a2_volatile(i)) want[i] = st[i];
	} else {
		sfp_a2_identity_copy(want, st);
	}
	for (u32 i = 0; i < SFP_IMG;) {
		if (want[i] == live[i]) {
			i++;
			continue;
		}
		u32 j = i;
		while (j < SFP_IMG && want[j] != live[j]) j++;
		if (dev_set(1, want + i, j - i, i)) {
			ERR("sfp_i2c: -R: EEPROM 1 write at byte %u failed\n", i);
			goto out;
		}
		n += j - i;
		i = j;
	}
	if (whole && n) fix_checksums(1);
	if (n) slog(LOG_NOTICE, "EEPROM 1: %u byte(s) of the %s loaded from the stored image", n,
		    whole ? "image" : "identity fields");
	rc = 0;
out:
	explicit_bzero(st, sizeof st);
	explicit_bzero(live, sizeof live);
	explicit_bzero(want, sizeof want);
	return rc;
}

/* ------------------------------------------------------------------------------------ main */
int main(int argc, char **argv, char **envp)
{
	(void)envp;
	int help = -1, version = -1, eeprom = -1, dflt = -1, index = -1, length = -1, readloc = -1, getsn = -1;
	int daemon = -1, maskset = -1, width = 1, addr0 = 0, addr1 = 0, proc_enable = 0, pmode = -1;
	int reload = 0;                                  /* R1 (ours, W876): -R ident = 1, image = 2 */
	s64 maskval = -1;                                /* SFP-WP (#624): -m's value, for -p 2 */
	u32 tmask = 0;
	char *str = 0, *xhex = 0;
	struct sfp_getopt g;
	slog_open("sfp_i2c", SLOG_PID, LOG_DAEMON);
	env_lock_wait_ms(ENV_LOCK_WAIT_CLI_MS);
	sfp_getopt_init(&g, getenv("POSIXLY_CORRECT") != 0);
	g.err = getopt_err;
	g.ctx = 0;
	for (;;) {
		/* X1 / R1: -X and -R are ours and short-only (not in long_options), so -h and every long-option match stay stock's */
		int c = sfp_getopt_long(&g, argc, argv, "hvae:d:i:l:s:p:0124rw:t:m:gcb:B:P:X:R:", long_options);
		if (c == -1) {
			/* no option at all: the usage (stock's help). W855: a stray word (`sfp_i2c foo`) is a usage error that
			 * names it — stock printed the help and exited 0 */
			if (g.optind == 1 && argc > 1 && help != 2) {
				ERR("sfp_i2c: unexpected argument '%s' (every option starts with -)\n", argv[1]);
				help = 2;
			} else if (g.optind == 1 && help != 2) {
				help = 1;
			}
			break;
		}
		const char *oa = g.optarg;
		int e;
		switch (c) {
		case 'h': if (help != 2) help = 1; break;
		case '?': help = 2; break;                  /* W855: a usage error, not a help request */
		case 'v': version = 1; break;
		case 'a': daemon = 1; break;
		case 'g': getsn = 1; break;
		case 'c': case '0': break;                  /* parse-only: their globals are never read */
		case 'r': readloc = 1; break;
		case '1': case '2': case '4': width = c - '0'; break;
		case 'e':
			eeprom = (int)sfp_strtoul(oa, 0, 0);
			if ((u32)eeprom >= 2) { ERR("Error: allowed EEPROM range from 0 to %u!\n", 1u); return -1; }
			break;
		case 'd':
			if (str_eq(oa, "yes")) dflt = 1;
			else ERR("Warning: defaults will not be applied!\n");
			break;
		case 'i':
			if (index != -1) { ERR("Error: Only single index allowed!\n"); return -1; }
			index = (int)sfp_strtoul(oa, 0, 0);
			break;
		case 'l':
			if (length != -1) { ERR("Error: Only single length allowed!\n"); return -1; }
			length = (int)sfp_strtoul(oa, 0, 0);
			break;
		case 'm':
			if (maskset != -1) { ERR("Error: Only single mask allowed!\n"); return -1; }
			maskval = (s64)sfp_strtoul(oa, 0, 0);
			maskset = 1;
			break;
		case 'b':                                   /* S10 (kept): the slot is 0, never -1 — always refused */
			if (addr0 + 1) { ERR("Error: Only single EEPROM 0 address allowed!\n"); return -1; }
			break;
		case 'B':
			if (addr1 + 1) { ERR("Error: Only single EEPROM 1 address allowed!\n"); return -1; }
			break;
		case 's':
			if (str || xhex) { ERR("Error: Only single string allowed!\n"); return -1; }
			str = (char *)oa;
			break;
		case 'X':                                   /* X1 (ours): the field's bytes as hex */
			if (str || xhex) { ERR("Error: Only single string allowed!\n"); return -1; }
			xhex = (char *)oa;
			break;
		case 'R':                                   /* R1 (ours): the stored A2h image into the live EEPROM */
			if (str_eq(oa, "ident")) reload = 1;
			else if (str_eq(oa, "image")) reload = 2;
			else {
				ERR("sfp_i2c: -R needs 'ident' or 'image', not '%s'\n", oa);
				help = 2;
			}
			break;
		case 'w': sfp_strtoul(oa, 0, 0); break;
		case 't': {
			s32 v = sfp_strtol(oa, &e, 0);
			if (!oa[e] && (u32)v < 5) tmask |= 1u << v;
			break;
		}
		case 'p': case 'P': {
			/* parse-only: stock validates and complains, then never acts (SPEC §1.2) */
			u32 v = sfp_strtoul(oa, &e, 0);
			s32 val = (s32)v;
			if (oa[e]) {
				if (!strncmp(oa, "en", 2)) val = 1;
				else if (!strncmp(oa, "dis", 3)) val = 0;
				else if (c == 'p' && !strncmp(oa, "mask", 4)) val = 2;
				else val = -1;
			}
			if ((u32)val >= (c == 'p' ? 3u : 2u)) val = -1;
			if (val == -1) ERR("Error: invalid argument!\n");
			if (c == 'P' && val == 1) proc_enable = 1;  /* D22: acted on after the load (below) */
			if (c == 'p') pmode = val;                  /* SFP-WP (#624): acted on after -s/-X (below); the last -p wins */
			break;
		}
		default:
			goto parsed;                            /* stock: an unhandled getopt value ends the loop */
		}
	}
parsed:
	if (help == 1 || help == 2) {
		/* W855: an unknown or malformed option (getopt said so on stderr, naming it) is a usage error: the usage on
		 * stderr, exit 2. Stock printed the usage on stdout and exited 0, so a script's typo read as success. */
		int ufd = help == 2 ? 2 : 1;
		dprintf(ufd, "usage: sfp_i2c [options]\n");
		for (u32 i = 0; i < ARRAY_LEN(help_rows); i++) {
			if (help_rows[i].name)
				dprintf(ufd, " -%c, --%s\n\t\t%s\n", help_rows[i].c, help_rows[i].name, help_rows[i].text);
			else
				dprintf(ufd, " -%c\n\t\t%s\n", help_rows[i].c, help_rows[i].text);
		}
		return help == 2 ? 2 : 0;
	}
	if (version == 1) { OUT("%s\n", VERSION); return 0; }
	if (eeprom != -1 && dev_current_set(eeprom)) ERR("Error setting current EEPROM\n");
	bool did_defaults = false;
	if (dflt == 1) {
		int present = -1;
		int src = a0_source();                      /* W1244 (SFP-A0-SRC): auto / chip / emulated */
		bool reused = hw_record_reuse(&present);    /* W1169: this boot's check, made before the emulation started */
		const char *why = NULL;
		if (reused) {
			int want = a0_want(src, present);
			int r = dev_addr_set(0, (u8)want);
			g_a0_left = r ? -1 : want;
			if (r) ERR("EEPROM %d address 0x%08X set failed, ret=%d\n", 0, (u32)r, want);
		} else {
			present = check_hw_eeprom();
			bool nobus = g_probe_nobus;
			why = src == A0S_AUTO && present == -1 ? a0_board_chip() : NULL;
			if (why) {
				int r = dev_addr_set(0, SFP_A0_OFF);
				g_a0_left = r ? -1 : (int)SFP_A0_OFF;
				if (r) ERR("EEPROM %d address 0x%02X set failed, ret=%d\n", 0, SFP_A0_OFF, r);
				present = 0;
				nobus = false;
			} else if (present == -1) {
				int r = dev_addr_set(0, 0x50);
				g_a0_left = r ? -1 : 0x50;
				if (r) ERR("EEPROM %d address 0x%08X set failed, ret=%d\n", 0, (u32)r, 80);
			} else {
				present = a0_chip();            /* SFP-A0-CHIP: stock2 left A0h at 0x50 beside the chip */
			}
			g_probe_nobus = present == -1 && nobus; /* a0_chip's re-probe answered for itself */
			g_probe_acks = g_probe_ack50 ? 1u : 0u; /* W1169: 0x50 as the LAST check saw it (a0_chip's re-probe), */
			if (!g_probe_nobus) probe_scan_rest();  /* then 0x51..0x57 */
			int want = a0_want(src, present);       /* W1244: the switch moves the address the check left, never the */
			if (src != A0S_AUTO && want != g_a0_left) {   /* measurement (the record keeps what the check saw) */
				int r = dev_addr_set(0, (u8)want);
				g_a0_left = r ? -1 : want;
				if (r) ERR("EEPROM %d address 0x%02X set failed, ret=%d\n", 0, (u32)want, r);
			}
			hw_record(present != -1);               /* SFP-A0-CHIP (W847): stick_id's input; W1169: the reuse's */
		}
		probe_report(present != -1, reused, src, why);
		bool a0_chip_serves = src == A0S_AUTO ? present != -1 : src == A0S_CHIP;   /* W1244: no A0h load when OFF */
		load_defaults(a0_chip_serves);
		did_defaults = !g_env_failed;               /* F1: nothing was loaded -> no CC_DMI over the zero region */
		cc_boot(a0_chip_serves);                    /* a stored image's wrong checksums are corrected in the EEPROM and env */
		a0v_boot(a0_chip_serves);                   /* IO4: the configured A0 vendor fields over the loaded A0 */
		br_boot(a0_chip_serves);                    /* SFP-BR-LANE (#623): A0h byte 12, the EEPROM only */
		wp_boot();                                  /* SFP-WP (#624): write_protect '1' -> the SDK set, before -P enable */
	}
	int rr = reload ? reload_a2(reload == 2) : 0;   /* R1: after a load (if both are asked), before any -s save */
	if (str && index != -1 && set_string((u32)index, str)) ERR("Error setting string, invalid index?\n");
	bool xfail = false;                             /* X1: a refused -X is exit 1 (stock's -s failure stays exit 0) */
	int xr = (xhex && index != -1) ? set_hex((u32)index, xhex) : 0;
	if (xr == SET_HEX_BAD)
		ERR("Error: -X needs an index 0..11 other than 8 and an even number of hex digits, at most two per byte of the field\n");
	else if (xr)
		ERR("Error setting string, invalid index?\n");    /* the device refused the write: -s's own message */
	xfail = xr != 0;
	if (xhex && index == -1) {
		ERR("Error: -X needs an index (-i)\n");
		xfail = true;
	}
	bool wpfail = pmode >= 0 && index != -1 && wp_cli(pmode, index, length, maskval) != 0;   /* SFP-WP (#624) */
	if (readloc != -1 && read_location(width, length < 1 ? 1280 : length, index < 0 ? 0u : (u32)index))
		ERR("Error reading location\n");
	if (getsn != -1) get_gpon_sn();
	if (did_defaults) fix_checksums(1);
	int proc_rc = proc_enable ? processing_enable() : 0;   /* D22: after the load and its checksum, never before */
	if (tmask & 15) {
		u16 thr[4][5];
		bool raw = tmask >> 4 & 1;
		sfp_read_thresholds(thr);
		if (tmask & 1) sfp_print_values("High Alarm", raw, thr[0]);
		if (tmask & 2) sfp_print_values("Low Alarm", raw, thr[1]);
		if (tmask & 4) sfp_print_values("High Warning", raw, thr[2]);
		if (tmask & 8) sfp_print_values("Low Warning", raw, thr[3]);
	}
	if (daemon == 1) {
#ifdef SFP_DAEMON_SBX
		/* TEST BUILD ONLY (sfp_i2c.sbx): the EEPROM monitor on the supervisor's module host (ngd_mod.c — its thread, its control
		 * pipe, its stop), the process holding just this module: the sandbox differential against stock2's daemon runs it so */
		static struct ngd_mod m = { .name = "sfp_i2c", .run = sfp_daemon, .stoppable = true };
		return ngd_mod_host_main(&m);
#else
		/* W933 (TASKS #657 C6): the monitor is a module of omci_ngd — one way to run it, never a second copy */
		ERR("sfp_i2c: -a is not a separate program any more: the EEPROM monitor runs inside omci_ngd "
		    "(/etc/init.d/omci_ngd; its debug output: /etc/init.d/omci_ngd sfp_debug | sfp_peek)\n");
		return 1;
#endif
	}
	dev_close_all();
	if (proc_rc || xfail || wpfail || rr) return 1;
	return g_env_failed ? 1 : 0;                                /* W488 F1 */
}
