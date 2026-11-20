// SPDX-License-Identifier: GPL-2.0
/*
 * sfp_i2c_tc — OUR SFP EEPROM engine (A0h 0x50 + A2h 0x51 on the host's I2C, GPIO 39/40), replacing the vendor's closed
 * sfp_i2c_vpe.bin. Runs on TC2, parked in WAIT, woken by GPIO1's interrupt at a START — the vendor's model on a spare thread
 * context, so SMP Linux can have VPE1 (W705; ../sfp_i2c_tc.h).
 *
 * Behaviour is the vendor firmware's, decoded from its bytes:
 *   idle loop / transaction engine — GROK_PE_ANALYSIS_2026-10-02/CLAUDE_PACKET_ENGINE.md §12 (0x8EC loop, 0x390, 0x148, 0x274)
 *   read  — W647 "Read helper" (0xBD0): page window 0x70-0x72 on the 0x51 bank, 0xAA when locked
 *   write — W13 §3 (the host copy; the firmware's own A0 branch @0x954 re-read in W705 §3 and identical): unlock levels,
 *           passwords, A2 0x6E bit 6, page select 0x7F, wr_flags; write_pending at the STOP of a write
 *   init  — §12 "Shared struct" (sfp_i2c_data_init @0x77C)
 * Ours, each a DEVIATIONS row: rd_flags per byte read (what W647's measurement image records; W652 drains it); counters in the
 * header instead of W647's patched block; time-based edge limits (Count) instead of 0xFFFF poll iterations; a late START
 * joined at bit 7 (join.h) — the firmware is never late, a cold TC2 might be; no CP0 write (the VPE may be shared with Linux);
 * SFP-TC-WP (TASKS #624): the host's writes honour wp[] (mod_sfp_i2c's write-protect array, +0x281) — see wp_keep below;
 * SFP-A0-CHIP (TASKS #640, W842): A0h starts OFF (0xFF) and is switched on at 0x50 by the boot's `sfp_i2c -d yes` only when no
 * physical EEPROM answers there — see data_init;
 * SFP-TC-OWN (TASKS #761, W1239): a wake engages the engine only for its OWN bus — an SDA fall of its line (the pin's capture,
 * IRNCR) or a START phase on it — as the firmware's idle loop (0x8ec-0x950) engages only on SDA low with SCL high: sharing
 * VPE1 with CPU1, every interrupt of that CPU wakes this thread, and a clock moving without our SDA is someone else's traffic
 * (cages sharing SCL) — see engine_serve; with a fall pending, "both lines high" is joined as bit 7's high phase (join.h);
 * SFP-TC-CONFIRM (W1239): an SDA change seen while SCL reads high is a START / STOP only if a second read still shows SCL high
 * — the firmware's own confirm (0x1fc-0x214); a master whose SDA reaches the pin a little before its falling SCL is not a
 * condition — see rx_bits and join_address.
 */
#include "io.h"
#include "../sfp_i2c_tc.h"
#include "join.h"

/* mod_sfp_i2c's region (drv_sfp_i2c.h, offsets proven in W13 §0.4) — mirrored: the engine cannot include kernel headers */
struct inst {
	u8 cursor;		/* +0x000 */
	u8 data[640];		/* +0x001 */
	u8 wp[256];		/* +0x281 */
	u8 wr_flags[32];	/* +0x381 */
	u8 rd_flags[32];	/* +0x3A1 */
	u8 state;		/* +0x3C1 */
	u8 i2c_addr;		/* +0x3C2 */
	u8 write_pending;	/* +0x3C3 */
	u8 password[4];		/* +0x3C4 (big-endian word: A2h 0x7B is the most significant byte) */
	u8 unknown_3c8[4];	/* +0x3C8 */
	u32 unlock_level;	/* +0x3CC */
};
struct region {
	struct inst inst[2];
	u32 gpio_sda;		/* +0x7A0 */
	u32 gpio_scl;		/* +0x7A4 */
	u32 processing_enable;	/* +0x7A8 the host's doorbell */
};
_Static_assert(__builtin_offsetof(struct inst, i2c_addr) == 0x3C2, "i2c_addr");
_Static_assert(__builtin_offsetof(struct inst, password) == 0x3C4, "password");
_Static_assert(__builtin_offsetof(struct inst, unlock_level) == 0x3CC, "unlock_level");
_Static_assert(sizeof(struct inst) == 0x3D0, "stride");
_Static_assert(__builtin_offsetof(struct region, processing_enable) == 0x7A8, "doorbell");
_Static_assert(sizeof(struct sfp_tc_hdr) == 96, "engine.ld SIZEOF_HDR");

#define R		((struct region *)REGION_ADDR)
#define A0_PASSWORD	0x7E755D4Fu	/* the firmware's hard-coded master password (W13 §3.6) */
#define UNLOCK_BIT	(1u << (34 - 32))	/* GPIO 34: low = unlocked (W13 §3.6) */
#define JOIN_US		30
#define EDGE_US		2000

#ifndef SFP_TC_HOST
extern struct sfp_tc_hdr hdr;		/* engine.ld places it at SFP_TC_LINK + SFP_TC_HDR_OFF */
#else
struct sfp_tc_hdr hdr;
#endif

static u32 sda, scl;

enum { R_TMO = -1, R_START = -2, R_STOP = -3 };

/* SDA low with SCL high: a START under way · both high: idle (always inlined: -Os would call them on the wake path) */
static inline __attribute__((always_inline)) int start_phase(u32 x) { return !(x & sda) && (x & scl); }
static inline __attribute__((always_inline)) int bus_idle(u32 x) { return (x & sda) && (x & scl); }

static void bump(void) { hdr.seq++; }

static inline void sda_low(void) { gw(G_OUTCLR, sda); gw(G_DIRSET, sda); }
static inline void sda_rel(void) { gw(G_DIRCLR, sda); }

static int wait_scl(int level)
{
	u32 t0 = now();

	while (!!(gin() & scl) != level)
		if (now() - t0 > EDGE_US * COUNT_PER_US) {
			hdr.timeouts++;
			return R_TMO;
		}
	return 0;
}

/* n bits from the master, MSB first, appended to v; SDA changing while SCL is high is a START (falls) or a STOP (rises) —
 * SFP-TC-CONFIRM: only if a second read still shows SCL high (the firmware's 0x20c / 0x214); SCL low on that read = SDA
 * changed at the falling edge: the next bit's data, this bit is `b` */
static int rx_bits(int n, int v)
{
	int i;

	for (i = 0; i < n; i++) {
		u32 b, x, t0;

		if (wait_scl(1))
			return R_TMO;
		b = gin() & sda;
		t0 = now();
		while ((x = gin()) & scl) {
			if ((x & sda) != b) {
				x = gin();
				if (!(x & scl))
					break;
				if ((x & sda) != b)
					return (x & sda) ? R_STOP : R_START;
			}
			if (now() - t0 > EDGE_US * COUNT_PER_US) {
				hdr.timeouts++;
				return R_TMO;
			}
		}
		v = (v << 1) | !!b;
	}
	return v;
}

/* the firmware's 0x274: hold SDA low across the 9th clock (called with SCL low) */
static int ack(void)
{
	int r;

	sda_low();
	r = wait_scl(1);
	if (!r)
		r = wait_scl(0);
	sda_rel();
	return r;
}

/* the end of a transaction: SDA rising while SCL is high. Gives up only after EDGE_US without any SCL edge — a long foreign
 * transfer is followed to its end, not cut at a fixed total time (the firmware spins until SCL then SDA are high) */
static void wait_stop(void)
{
	u32 t0 = now(), x, prev = gin();

	for (;;) {
		x = gin();
		if ((x & scl) && (prev & scl) && !(prev & sda) && (x & sda))
			return;
		if ((x ^ prev) & scl)
			t0 = now();
		prev = x;
		if (now() - t0 > EDGE_US * COUNT_PER_US) {
			hdr.timeouts++;
			return;
		}
	}
}

static u32 be32(const u8 *p) { return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3]; }

/* firmware 0xBD0 (W647 "Read helper") */
static u8 read_next_byte(struct inst *b)
{
	u8 cur = b->cursor, page = b->data[127], v;
	unsigned int idx = cur;

	if ((cur & 0x80) && b->i2c_addr == 0x51 && page) {
		u32 lvl = b->unlock_level;

		if (page < 0x70 || page > 0x72 || (lvl & ~0x10u) == 0 || lvl == 0x15) {
			v = 0xAA;
			goto out;
		}
		idx = cur + (((page & 0xF) + 1) << 7);
	}
	v = b->data[idx];
out:
	b->rd_flags[cur >> 3] |= (u8)(1u << (cur & 7));
	b->cursor = cur + 1;
	return v;
}

static void level_set(struct inst *b, u32 lvl)
{
	b->unlock_level = lvl;
	b->data[0x7E] = (u8)lvl;
	hdr.isa0write = lvl;
	gw(lvl ? G_OUTCLR : G_OUTSET, UNLOCK_BIT);
}

/* SFP-TC-WP (TASKS #624, DEVIATIONS §G "sfp_i2c write protect"): the host's new byte `v` for the data byte `old` at I2C address
 * `cur`, with the bits wp[cur] protects kept. wp[] is mod_sfp_i2c's write-protect array (+0x281, 256 bytes, one per I2C byte
 * address, set and read by the oracle ioctls wp_range_set/_clear and wp_mask_set/_get); its polarity is the oracle's own
 * i2c_eeprom_write_byte's — a SET bit KEEPS the old data bit, 0xFF protects the whole byte (W37 §1.2). In 7.5.1 nothing on the
 * live path reads wp[]: the module's only reader (write_byte) is unreferenced, and the vendor firmware has no 0x281 access (W624
 * census) — the array was configuration nobody enforced. Here it is enforced on every host store into data[]: the stores the
 * unlock levels allow (A0h, A2h, the 0x70-0x72 page window — indexed by the I2C address, so a protected address is protected
 * on every page), A2h 0x6E bit 6 and the page select 0x7F. The password bytes 0x7B-0x7E are not data stores (the register
 * the levels compare), so they stay open: protecting them would lock the levels out and with them the user EEPROM. All-zero
 * wp[] (mod_sfp_i2c's init memset; no `write_protect`) = the merge is the identity: byte for byte the engine without it. */
static u8 wp_keep(struct inst *b, u8 cur, u8 old, u8 v)
{
	u8 keep = b->wp[cur];

	if ((old ^ v) & keep)
		hdr.wp_refused++;
	return (u8)((v & (u8)~keep) | (old & keep));
}

static void store(struct inst *b, unsigned int off, u8 cur, u8 v)
{
	v = wp_keep(b, cur, b->data[off], v);
	if (b->data[off] == v)
		return;			/* an unchanged byte sets no flag (W13 §3.7) — a fully protected one neither */
	b->data[off] = v;
	b->wr_flags[cur >> 3] |= (u8)(1u << (cur & 7));
}

/* firmware 0x954 / host i2c_eeprom_write_next_byte (W13 §3.4-3.6); the cursor advances on every path */
static void write_next_byte(struct inst *b, u8 v)
{
	u8 cur = b->cursor, page = b->data[127];
	u32 lvl;

	if (b->i2c_addr == 0x50) {
		lvl = hdr.isa0write;
		if (lvl == 0x20 || lvl == 0x15 || (lvl == 0x10 && (cur & 0x80)))
			store(b, cur, cur, v);
	} else if (cur >= 0x7B && cur <= 0x7E) {
		u32 pw;

		b->password[cur - 0x7B] = v;
		pw = be32(b->password);
		if (pw == A0_PASSWORD)
			level_set(b, 0x20);
		else if (pw == be32(&b->data[0x178]))
			level_set(b, 0x10);
		else if (pw == be32(&b->data[0x17C]))
			level_set(b, 0x15);
		else
			level_set(b, 0);
	} else if (cur == 0x6E) {
		if (b->wp[0x6E] & 0x40) {	/* SFP-TC-WP: the soft TX disable bit protected — no store, no flag */
			if ((b->data[0x6E] ^ v) & 0x40)
				hdr.wp_refused++;
		} else {
			b->data[0x6E] = (u8)((b->data[0x6E] & ~0x40) | (v & 0x40));
			b->wr_flags[13] |= 0x40;
		}
	} else if (cur == 0x7F) {
		b->data[0x7F] = wp_keep(b, 0x7F, b->data[0x7F], v);	/* SFP-TC-WP */
	} else {
		lvl = b->unlock_level;
		if (lvl == 0x20) {
			if (!(cur & 0x80) || !page)
				store(b, cur, cur, v);
			else if (page >= 0x70 && page <= 0x72)
				store(b, cur + (((page & 0xF) + 1) << 7), cur, v);
		} else if (lvl == 0x15) {
			if (!(cur & 0x80) || (!page && cur != 0xE6))
				store(b, cur, cur, v);
		} else if (lvl == 0x10) {
			if ((cur & 0x80) && !page)
				store(b, cur, cur, v);
		}
	}
	b->cursor = cur + 1;
}

static struct inst *bank_of(int a7)
{
	if (R->inst[0].i2c_addr == a7)
		return &R->inst[0];
	if (R->inst[1].i2c_addr == a7)
		return &R->inst[1];
	return 0;
}

/* entered inside a high phase or a low phase of the address byte; returns it with SCL low before its ACK clock, or < 0.
 * A high phase with SDA high is bit 7's (SFP-TC-OWN: entered so only with a fall of ours pending) — or an idle bus, which
 * JOIN_US ends */
static int join_address(void)
{
	u32 t0 = now(), x;
	struct join j;
	int r, sym, on_time = 0, bit7 = 0;

	x = gin();
	if (x & scl) {
		sym = !!(x & sda);
		on_time = !sym;
		while ((x = gin()) & scl) {
			if (!!(x & sda) != sym) {
				x = gin();		/* SFP-TC-CONFIRM */
				if (!(x & scl))
					break;		/* SCL fell with it: the high phase ended on `sym` */
				if (!!(x & sda) == sym)
					continue;
				if (x & sda)
					return R_STOP;	/* SDA rose with SCL high */
				sym = 0;		/* SDA fell with SCL high: a START, on time */
				on_time = 1;
				t0 = now();
			}
			if (now() - t0 > (sym ? JOIN_US : EDGE_US) * COUNT_PER_US)
				return R_TMO;		/* an idle bus: the edge was a stray one */
		}
		bit7 = sym;
		join_init(&j, 1, sym);
	} else {
		join_init(&j, 0, 0);
	}
	for (r = join_decide(&j); r == JOIN_MORE; r = join_feed(&j, sym)) {
		sym = rx_bits(1, 0);
		if (sym < 0)
			return sym;
	}
	if (r < 0) {
		if (on_time)
			hdr.nomatch++;	/* the whole address byte seen: someone else's */
		else
			hdr.refused++;	/* joined too late to tell: the host saw a NAK */
		return r;
	}
	if (j.n != 9) {
		hdr.joined_late++;
		if (bit7)
			hdr.bit7_joins++;	/* SFP-TC-OWN: entered in bit 7's high phase */
	}
	return r;
}

/* called with SCL low right after the address byte `a` (its ACK clock is next) */
static void transaction(int a)
{
	for (;;) {			/* one pass per (repeated) START */
		struct inst *b;
		int r, cnt = 0;

		if (a < 0)
			a = rx_bits(8, 0);	/* a repeated START: in step, plain receive */
		if (a < 0)
			return;
		b = bank_of(a >> 1);
		if (!b) {
			hdr.nomatch++;
			wait_stop();
			return;
		}
		hdr.txn++;
		if (ack())
			return;
		if (a & 1) {			/* the host reads */
			for (;;) {
				u8 v = read_next_byte(b);
				int i;

				for (i = 7; i >= 0; i--) {
					if (v & (1u << i))
						sda_rel();
					else
						sda_low();
					if (wait_scl(1) || wait_scl(0)) {
						sda_rel();
						return;
					}
				}
				sda_rel();
				hdr.rd_bytes++;
				if (wait_scl(1))
					return;
				if (gin() & sda) {	/* NACK: the host is done */
					wait_stop();
					return;
				}
				if (wait_scl(0))
					return;
			}
		}
		for (;;) {			/* the host writes: the offset, then data */
			r = rx_bits(8, 0);
			if (r == R_START) {
				if (wait_scl(0))
					return;
				a = -1;
				break;		/* re-address */
			}
			if (r == R_STOP) {
				b->write_pending = 1;
				return;
			}
			if (r < 0 || ack())
				return;
			if (!cnt++) {
				b->cursor = (u8)r;	/* i2c_eeprom_set_offs */
			} else {
				write_next_byte(b, (u8)r);
				hdr.wr_bytes++;
			}
		}
	}
}

/* SFP-A0-CHIP (TASKS #640, W842; DEVIATIONS §G "EEPROM A0h off when a physical EEPROM answers"): the address A0h starts at.
 * An address byte carries a 7-bit address (bank_of compares a >> 1, 0..0x7F), so 0xFF never matches: the bank is OFF and every
 * transaction at 0x50 is someone else's. The oracle-era firmware (e2bc335d: the 7.5.1 stack, stock2, FS) starts it at 0x50; the
 * vendor's own later builds (Huawei's official MA5671A image and Nokia's G-010S-P images, 1e0f2346 / 578feaec; the community
 * G-010S-P build, fe48a527) start it at 0xFF, the same `li $3,X; sb $3,0x3c2($4)` with X = 0xFFFF — and their sfp_i2c switches
 * it to 0x50 only when its probe finds no physical EEPROM at i2c-0 0x50, as ours does. On a board WITH a chip (the G-010S-P) A0h
 * then comes from the chip alone; at 0x50 from the start, ours answered beside it. On the MA5671A nothing the host can see
 * changes: the engine serves nothing until processing is enabled, and the `-d yes` that enables it sets 0x50 first. */
#define SFP_TC_A0_OFF	0xFF

/* sfp_i2c_data_init @0x77C (§12 "Shared struct") */
static void data_init(void)
{
	struct inst *b0 = &R->inst[0], *b1 = &R->inst[1];
	unsigned int i;

	b0->state = 0;
	b0->i2c_addr = SFP_TC_A0_OFF;	/* SFP-A0-CHIP: the oracle-era firmware's 0x50 */
	b0->write_pending = 0;
	b0->password[0] = b0->password[1] = b0->password[2] = b0->password[3] = 0;
	b0->unknown_3c8[0] = 0;
	b0->unlock_level = 0;
	b1->state = 1;
	b1->i2c_addr = 0x51;
	b1->write_pending = 0;
	b1->password[0] = b1->password[1] = b1->password[2] = b1->password[3] = 0;
	b1->unknown_3c8[0] = 0;
	b1->unlock_level = 0;
	for (i = 0; i < 640; i++) {
		b0->data[i] = 0;
		b1->data[i] = 0;
	}
}

/* one wake: follow every transaction of OUR bus that is under way, then go back to sleep. `pend`: an SDA fall of our line
 * latched (the pin's capture) and not answered yet; `woke`: WAIT returned, and the capture is read here, AFTER the first
 * look — nothing comes between a wake and that look but the BUSY store (W1239 step 0: the first look already lands ~2 us
 * after a START, behind the shared CPU's exception entry).
 * SFP-TC-OWN (TASKS #761, W1239; DEVIATIONS §G): the firmware's gate (0x8ec-0x950) — SDA low with SCL high is a START, nothing
 * else engages it. Sharing VPE1 with CPU1 this thread wakes for every interrupt of that CPU (~2,000/s), and a wake that took
 * any busy bus for a late START followed a clock that moved without our SDA (another cage's transfer on a shared SCL) for
 * up to its whole length — deaf to our host's real START meanwhile (a host that read nothing, TASKS #761). So a wake with no
 * fall of ours and no START phase is counted and ignored. With a fall pending, the address byte may be under way: entered
 * in a low phase, or — both lines high — in bit 7's high phase; join_address decides (an idle bus ends it in JOIN_US). */
void engine_serve(int woke, u32 pend)
{
	u32 t0 = now(), x, dt;

	hdr.wakes++;
	x = gin();
	if (woke && !start_phase(x))
		pend = gcap() & sda;
	if (!pend && !start_phase(x)) {
		hdr.strays++;
		if (!bus_idle(x))
			hdr.clock_only++;
		goto out;
	}
	if (!R->processing_enable)
		goto out;
	for (;;) {
		int a = join_address();

		if (a >= 0) {
			hdr.starts++;
			transaction(a);
		} else if (a == JOIN_NOMATCH || a == JOIN_AMBIG) {
			wait_stop();	/* let someone else's transaction (or our refused one) run to its STOP */
		} else {
			break;
		}
		/* drop the edges latched meanwhile and arm the pin NOW, so the next START latches while this thread finishes: the
		 * capture latches nothing while the pin is masked (W1239 step 0), and Linux masks it while this thread is BUSY */
		gw(G_IRNCR, sda);
		gw(G_IRNENSET, sda);
		x = gin();
		if (!start_phase(x))
			break;		/* loop only for a START already under way */
	}
out:
	dt = now() - t0;
	hdr.busy_ticks += dt;
	if (dt > hdr.busy_max)
		hdr.busy_max = dt;
	bump();
}

/* one idle step: ack the fall it read, re-arm, then sleep — unless a fall of ours is pending or a START is already under way
 * (SFP-TC-OWN: the capture is read before the ack, and after WAIT returns right behind engine_serve's first look; a busy bus
 * without either is not ours). The
 * firmware acks and parks (its 0x950 delay slot, then WAIT), so a START landing between its last transaction and that ack is
 * slept through until a later edge; reading the capture and looking at the bus once after the ack closes that window (an
 * edge after the look is latched).
 * SFP-TC-OWN: the ack clears only a fall this step READ (W1243). With none read, an unconditional ack could only drop a fall
 * that latched after the read — a START whose hold time then ends before the look (TC2 held behind CPU1's exception entry,
 * which that START's own fall raises: W1239 §4.3) was slept through, one NAK. Left unacked, the capture keeps the line
 * asserted: WAIT returns at once and engine_serve reads it.
 * THE SMP HANDSHAKE (W707 §3) — when this thread shares its VPE with a Linux CPU, that CPU takes the same interrupt; its
 * handler masks the pin (IRNENCLR), syncs, reads hdr.state and unmasks it again (IRNENSET) when it reads IDLE. Ordering
 * makes the pin armed whenever this thread is in WAIT: IDLE is published (sync) BEFORE the re-arm, so a handler whose mask
 * lands after the re-arm reads IDLE and unmasks; one whose mask lands before is overridden by the re-arm. BUSY is published
 * right after WAIT returns, before any other work: from then on a masking handler only saves Linux the per-edge interrupts
 * of the transaction — the pin stays masked until this thread re-arms it. The edge capture (IRNCR) is acked only by this
 * thread (the host's cascade leaves this pin's to its owner): here only a fall it read, in engine_serve the edges of a
 * transaction it followed — so the line stays asserted until this thread has seen it. */
void engine_step(void)
{
	u32 x, pend;
	int woke;

	hdr.state = SFP_TC_ST_IDLE;
	sync_mem();
	pend = gcap() & sda;
	if (pend)
		gw(G_IRNCR, sda);	/* SFP-TC-OWN: only the fall read here */
	gw(G_IRNENSET, sda);
	sync_mem();
	x = gin();
	woke = !pend && !start_phase(x);
	if (woke)
		park();
	hdr.state = SFP_TC_ST_BUSY;
	sync_mem();
	engine_serve(woke, pend);
}

void engine_main(void)
{
	data_init();
	sda = 1u << (R->gpio_sda & 31);
	scl = 1u << (R->gpio_scl & 31);
	gw(G_DIRCLR, sda | scl);
	bump();
	for (;;)
		engine_step();
}
