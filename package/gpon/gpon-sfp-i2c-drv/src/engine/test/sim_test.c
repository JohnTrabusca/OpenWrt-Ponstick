/*
 * sim_test — the engine (../sfp_i2c_tc.c, compiled with -DSFP_TC_HOST) against a simulated I2C bus:
 *   cc -O2 -Wall -DSFP_TC_HOST -o sim_test sim_test.c && ./sim_test        (exit 0 = every clause held, 1 = a failure)
 *
 * The bus: SCL is the master's; SDA is the wired-AND of the master and the engine (DIRSET after OUTCLR = drive low). Time
 * advances 30 ns per engine GPIO read (measured: TC2 polls every ~29 ns), 10 ns per write; Count = time / 5 ns. GPIO1's edge
 * latch (IRNCR) captures SDA falls while armed; park() returns `wake_ns` after the next latched edge (the measured TC2 wake is
 * 0.3-0.7 us). The master follows the I2C timing of its speed (100 kHz standard, 400 kHz fast) and NACKs its last read byte.
 *
 * Every master operation is also applied to REF, an independent model of the EEPROM semantics written from the decode tables
 * (W13 §3.5 / §3.6 permission tables, W647's read helper) — not from the engine's code. Clauses:
 *   B  bus: every address byte for 0x50/0x51 ACKed, foreign ones NAKed, every byte read equal to REF's
 *   S  state: after each scenario the region (data, wr_flags, rd_flags, cursor, level, write_pending) equals REF's
 *   L  late wake: wakes up to bit 7 still served; later ones NAKed (never a wrong ACK)
 *   P  processing_enable = 0: every address NAKed
 *   M  positive control: a mutated reference (A0 level 0x10 allowed below 0x80) must make S fail
 *   W  write protect (SFP-TC-WP, TASKS #624): with wp[] set — the Lantiq SDK's set (A0h/A2h 0-127 whole bytes, A2h 110 mask 0x87),
 *      partial masks, Zyxel's 0xC7 on 110, a protected address on a 0x70-0x72 page, random masks under random traffic — the
 *      engine keeps every protected bit, stores every open one, flags only real changes, counts the refusals (hdr.wp_refused =
 *      the reference's count) and leaves the password bytes open; the SDK scenario also checks named bytes against the SDK map
 *      itself (not only against REF); a reference that ignores wp[] (the positive control) must make S fail
 *   C  a physical EEPROM (SFP-A0-CHIP, TASKS #640 / W842): a chip model answers 0x50 on the same wires (open drain, a 256-byte
 *      memory with its own cursor, ACKs its address, NACK ends a read). The engine fresh from data_init — A0h OFF — with
 *      processing enabled and no address set by the host, then an engine whose A0h the host switched off (0xFF) after it served
 *      0x50: every 0x50 transaction is ACKed and read back exactly as the chip's reference says, the engine never drives SDA
 *      while the chip is addressed, bank 0 stays untouched, A2h (0x51) is still the engine's; positive control: the same
 *      traffic with the engine's A0h at 0x50 (the oracle-era default) must fail. The gate (2jn) also rebuilds this test with
 *      data_init's A0h default mutated back to 0x50, and that build must fail
 *   H  SMP host (W707 §3): a Linux CPU on the engine's VPE takes the same interrupt (pin captured AND armed) after a random
 *      latency, masks the pin, and unmasks it when it reads hdr.state == IDLE; every clause above must still hold, the host
 *      must take far fewer interrupts than the bus has SDA falls; and a host that masks WITHOUT the IDLE check (the
 *      negative control) must make B fail — the check is load-bearing
 *   K  stray wakes (SFP-TC-OWN, TASKS #761 / W1239): every clause above again with WAIT also returning for the shared VPE's
 *      OTHER interrupts (CPU1's timer and IPIs on the SMP image, W707 §3: 250/s here, each pending ~2.4 us, not phase-locked to
 *      the master) — except L, whose premise (the first look comes 26 us late) a stray wake breaks by looking earlier
 *   F  a clock without our START (a host whose cages share SCL, one SDA each: another cage's transfer clocks our SCL while our
 *      SDA rests), stray wakes on, the SMP host on: sessions of [foreign clocks, a gap, the host reads us] at 100 kHz, 31 kHz
 *      bit-banged and 400 kHz — every read served, nothing refused, no timeout, the longest serve the read's own length, and
 *      `clock_only` counts the foreign clock (the engine before W1239 served 0 of 20: W1237 E2, the report's own counters)
 *   B7 a first look in bit 7's HIGH phase (a fall pending, both lines high) — 100 kHz at 10 us, 400 kHz minimum timing at 2.0 us,
 *      400 kHz 50 % duty at 2.7 / 3.2 us: every read served, each counted in `bit7_joins`; later still (400 kHz minimum at 3.0 /
 *      4.0 us) every address NAKed, never a wrong ACK (the engine before W1239 took "both high" for an idle bus: W1237 E1)
 *   D  SDA leading the falling SCL by up to one read (a master with no hold time, SDA faster than SCL at our pins): writes ACKed
 *      at 100 / 400 kHz and the cursor set, also when joined in bit 7's high phase (SFP-TC-CONFIRM: the firmware's second read,
 *      in rx_bits and in join_address; one read decided before W1239: W1237 E3)
 *   R  a START landing while the engine finishes the previous transaction — TC2 held 2.5-3 us right after the STOP (CPU1's
 *      exception entry, measured: W1239 step 0), Linux having masked the pin meanwhile, the next read after the minimum t_BUF
 *      at 400 kHz: every read served (the capture latches nothing while the pin is masked, so the engine arms it again as
 *      soon as a transaction ends — SFP-TC-OWN)
 *   E  a START whose SDA fall lands between the idle step's capture read and its next step, and TC2 then held 1.0-2.0 us (CPU1's
 *      exception entry: the START's own fall raises CPU1's interrupt, W1239 §4.3), so the engine's look comes after the START's
 *      hold time: every read served — the idle step acks only a capture it READ, so a fall that latched after the read keeps
 *      the line asserted and WAIT returns at once (W1243; the engine of W1239 acked unconditionally and slept through it)
 * The gate (2jn) also rebuilds this test with each change mutated away (gate_sfp_tc.py MUTANTS), and each build must fail
 * its clause.
 * The WAIT model: park() returns `wake_ns` after the pin is captured AND armed (a TC is unblocked within cycles of its VPE's
 * interrupt; the host's handler cannot run within HOST_MIN_NS of it, so it can mask only after the unblock) — or at once while
 * a stray interrupt is pending (K, F). The capture latches only while the pin is armed: measured on the spare (W1239 step 0,
 * 20 of 20 real falling edges with IRNEN clear left IRNCR clear; 20 of 20 latched with it set).
 */
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

unsigned char sim_region[0x7AC] __attribute__((aligned(8)));
static unsigned long long T;			/* ns */
static int m_scl = 1, m_sda = 1;		/* master drives (1 = released) */
static int s_low;				/* engine drives SDA low */
static int line_prev = 1, latch, armed;
static unsigned long long stall_from, stall_to;	/* R: TC2 held (its VPE's other TC in an exception: EXL) */
static unsigned long long r_hold;		/* R: hold TC2 this long from its first bus read after a BUSY ack */
static int r_armed;
static int e_fire;				/* E: land the next START right after the idle step's capture read */
static unsigned long long e_hold;		/* E: then hold TC2 this long */
static unsigned long e_fired;
static int gpio34 = 1;
static unsigned long long wake_ns = 400;

/* the SMP host (clause H) */
#define HOST_MIN_NS	200ULL			/* the earliest a Linux handler's first store can follow the interrupt */
static int host_on, host_check = 1;		/* host_check 0 = the negative control (mask without reading the state) */
static unsigned long long host_lat_max = 3000, host_due = ~0ULL;
static unsigned long host_irqs, host_rearms, sda_falls;
static void host_poll(unsigned long long t);

#ifndef GIN_NS
#define GIN_NS 30				/* ns per engine GPIO read (TC2 alone: ~29 ns, W706); -DGIN_NS= for a shared pipeline */
#endif
unsigned int gin(void);
unsigned int gcap(void);
void gw(unsigned int off, unsigned int v);
unsigned int now(void);
void park(void);

#include "../sfp_i2c_tc.c"

/* ------------------------------------------------------------------------------------------------ the master's schedule */
enum { OP_SCL, OP_SDA, OP_WAIT, OP_SAMPLE, OP_CHKACK, OP_END_STOP, OP_MARK };
struct op { int k, v; unsigned long long ns; };
static struct op Q[200000];
static int qn, qi;
static unsigned long long q_due;		/* time the current op becomes due */
static int samples[4096], sn;			/* SAMPLE results, in order */
static int nak_seen;				/* CHKACK found a NAK: the master jumped to its STOP */

/* C: the physical EEPROM at 0x50 (SFP-A0-CHIP). It changes SDA only on a falling SCL, samples on a rising one, and reads a START
 * or a STOP from the master's SDA change while SCL is high — what a 24C02-style part does. */
#define CHIP_ADDR 0x50
enum { C_IDLE, C_ADDR, C_OFF, C_WDATA, C_RDATA };
static int chip_on, c_low, c_st, c_bits, c_sh, c_ack, c_rw, c_nbyte, c_mack, c_sel;
static unsigned char chip_mem[256], c_cur, c_out;
static unsigned long eng_in_chip;		/* engine SDA drives while the chip is addressed (must stay 0) */

static int sda_line(void) { return m_sda && !s_low && !c_low; }

static void chip_drive(void) { c_low = !((c_out >> (7 - c_bits)) & 1); }
static void chip_rise(void)
{
	if (!chip_on)
		return;
	switch (c_st) {
	case C_ADDR:
	case C_WDATA:
		if (!c_ack) {
			c_sh = (c_sh << 1 | sda_line()) & 0xFF;
			c_bits++;
		}
		break;
	case C_RDATA:
		if (c_bits < 8)
			c_bits++;
		else {
			c_mack = sda_line();		/* the master's ACK (0) or NACK (1) */
			c_bits = 9;
		}
		break;
	}
}
static void chip_fall(void)
{
	if (!chip_on)
		return;
	switch (c_st) {
	case C_ADDR:
		if (c_ack) {				/* the end of our ACK clock */
			c_ack = 0;
			c_low = 0;
			c_bits = 0;
			c_sh = 0;
			if (c_rw) {
				c_st = C_RDATA;
				c_out = chip_mem[c_cur++];
				chip_drive();
			} else {
				c_st = C_WDATA;
				c_nbyte = 0;
			}
		} else if (c_bits == 8) {
			if ((c_sh >> 1) == CHIP_ADDR) {
				c_rw = c_sh & 1;
				c_ack = 1;
				c_low = 1;
				c_sel = 1;
			} else {
				c_st = C_OFF;
			}
		}
		break;
	case C_WDATA:
		if (c_ack) {
			c_ack = 0;
			c_low = 0;
			c_bits = 0;
			c_sh = 0;
		} else if (c_bits == 8) {
			if (c_nbyte++ == 0)
				c_cur = (unsigned char)c_sh;
			else
				chip_mem[c_cur++] = (unsigned char)c_sh;
			c_ack = 1;
			c_low = 1;
		}
		break;
	case C_RDATA:
		if (c_bits < 8)
			chip_drive();
		else if (c_bits == 8)
			c_low = 0;			/* released for the master's ACK */
		else if (c_mack) {
			c_st = C_OFF;			/* NACK: wait for the STOP */
			c_low = 0;
		} else {
			c_out = chip_mem[c_cur++];
			c_bits = 0;
			chip_drive();
		}
		break;
	}
}
/* the master moved SDA while SCL is high: a START (fell) or a STOP (rose) */
static void chip_cond(int fell)
{
	c_low = 0;
	c_ack = 0;
	c_sel = 0;
	c_st = fell ? C_ADDR : C_IDLE;
	c_bits = 0;
	c_sh = 0;
}

static void line_update(void)
{
	int l = sda_line();

	if (line_prev && !l) {
		sda_falls++;
		if (armed)
			latch = 1;
	}
	line_prev = l;
}

/* the interrupt line to the VPE: the pin's capture AND its enable */
static int irq_line(void) { return latch && armed; }

/* the Linux CPU's handler, due host_due: mask, sync, read the engine's state, unmask on IDLE; re-entered while the line stays
 * up (the cascade's level line), each time after another random latency */
static void host_poll(unsigned long long t)
{
	if (!host_on)
		return;
	if (host_due == ~0ULL) {
		if (irq_line())
			host_due = t + HOST_MIN_NS + (unsigned long long)rand() % (host_lat_max - HOST_MIN_NS + 1);
		return;
	}
	if (t < host_due)
		return;
	host_irqs++;
	armed = 0;					/* IRNENCLR */
	if (host_check && hdr.state == SFP_TC_ST_IDLE) {
		armed = 1;				/* IRNENSET */
		host_rearms++;
	}
	host_due = ~0ULL;
	if (irq_line())
		host_due = t + HOST_MIN_NS + (unsigned long long)rand() % (host_lat_max - HOST_MIN_NS + 1);
}

static void q(int k, int v, unsigned long long ns) { Q[qn].k = k; Q[qn].v = v; Q[qn].ns = ns; qn++; }

/* run every master op due by time t */
static void master_to(unsigned long long t)
{
	while (qi < qn && q_due <= t) {
		struct op *o = &Q[qi++];

		switch (o->k) {
		case OP_SCL:
			m_scl = o->v;
			if (o->v)
				chip_rise();
			else
				chip_fall();
			line_update();
			break;
		case OP_SDA: {
			int before = sda_line();

			m_sda = o->v;
			if (chip_on && m_scl && before != sda_line())
				chip_cond(before);
			line_update();
			break;
		}
		case OP_WAIT: q_due += o->ns; break;
		case OP_SAMPLE: samples[sn++] = sda_line(); break;
		case OP_CHKACK:
			if (samples[sn - 1]) {		/* NAK: skip to the next END_STOP */
				nak_seen = 1;
				while (qi < qn && Q[qi].k != OP_END_STOP)
					qi++;
			}
			break;
		case OP_END_STOP: break;
		case OP_MARK: break;
		}
	}
	host_poll(t);
}

/* R: an engine access inside a stall window waits for its end */
static void stall(void)
{
	if (T >= stall_from && T < stall_to)
		T = stall_to;
}

unsigned int gin(void)
{
	if (r_armed) {				/* R: CPU1's interrupt entry lands right here */
		r_armed = 0;
		stall_from = T;
		stall_to = T + r_hold;
	}
	stall();
	T += GIN_NS;
	master_to(T);
	return (m_scl ? (1u << 8) : 0) | (sda_line() ? (1u << 7) : 0) | 0x1E6D;	/* other bank-1 pins: any steady value */
}

/* GPIO1 IRNCR read: the pin's capture (SFP-TC-OWN) */
unsigned int gcap(void)
{
	unsigned int v;

	stall();
	T += GIN_NS;
	master_to(T);
	v = latch ? (1u << 7) : 0;
	/* E: this is the idle step's read (state IDLE), it found nothing, and the master's next op is a START's SDA fall: make the
	 * fall due 1 ns from now — inside the engine's very next access — and hold TC2 from then on */
	if (e_fire && hdr.state == SFP_TC_ST_IDLE && !v && qi < qn && Q[qi].k == OP_SDA && !Q[qi].v) {
		e_fire = 0;
		e_fired++;
		q_due = T + 1;
		stall_from = T + 1;
		stall_to = T + 1 + e_hold;
	}
	return v;
}

void gw(unsigned int off, unsigned int v)
{
	stall();
	T += 10;
	master_to(T);
	if (v & (1u << 7)) {
		if (off == G_DIRSET) {
			s_low = 1;
			if (c_sel)
				eng_in_chip++;		/* C: the engine drives SDA inside a transaction addressed to the chip */
		}
		if (off == G_DIRCLR)
			s_low = 0;
		if (off == G_IRNCR) {
			latch = 0;
			if (r_hold && hdr.state == SFP_TC_ST_BUSY)
				r_armed = 1;		/* R: the end of a transaction */
		}
		if (off == G_IRNENSET)
			armed = 1;
		line_update();
	}
	if (v & (1u << 2)) {
		if (off == G_OUTSET)
			gpio34 = 1;
		if (off == G_OUTCLR)
			gpio34 = 0;
	}
}

unsigned int now(void) { return (unsigned int)(T / 5); }

/* K / F: the shared VPE's other interrupts — every stray_period (+ jitter: a timer is not phase-locked to the host's clock) one
 * is pending for STRAY_LEN ns, and WAIT returns at once while it is (W707 §3) */
#define STRAY_PERIOD	4000000ULL		/* 250/s */
#define STRAY_LEN	2400ULL
static unsigned long long stray_period, stray_next = ~0ULL;
static unsigned long stray_wakes;

static jmp_buf done_jb;
void park(void)
{
	for (;;) {
		unsigned long long next;

		if (irq_line()) {
			T += wake_ns;
			master_to(T);
			return;
		}
		if (stray_period) {
			if (stray_next == ~0ULL)
				stray_next = T + (unsigned long long)rand() % stray_period;
			while (T >= stray_next + STRAY_LEN)
				stray_next += stray_period + (unsigned long long)rand() % 9973;
			if (T >= stray_next) {
				stray_wakes++;
				T += 100;
				master_to(T);
				return;
			}
		}
		if (qi >= qn)
			longjmp(done_jb, 1);
		next = q_due;
		if (host_on && host_due != ~0ULL && host_due < next)
			next = host_due;		/* the host's handler runs while the engine sleeps */
		if (stray_period && stray_next < next)
			next = stray_next;
		T = next > T ? next : T;
		master_to(T);
	}
}

/* ------------------------------------------------------------------------------------------------ building transactions */
struct tm { unsigned long long low, high, hdsta, susta, susto, buf, hddat; };
static const struct tm SM = { 4700, 4000, 4000, 4700, 4000, 4700, 300 };	/* 100 kHz */
static const struct tm FM = { 1300, 600, 600, 600, 600, 1300, 100 };		/* 400 kHz */
static const struct tm *tm = &SM;

static void w(unsigned long long ns) { q(OP_WAIT, 0, ns); }
static unsigned long long gap_max;		/* clause H: a random idle bus before each START (the engine parks in between) */
static void start(void)
{
	if (gap_max)
		w((unsigned long long)rand() % gap_max);
	q(OP_SDA, 0, 0); w(tm->hdsta); q(OP_SCL, 0, 0);
}
static void rstart(void)
{
	q(OP_SDA, 1, 0); w(tm->low - tm->hddat); q(OP_SCL, 1, 0); w(tm->susta); q(OP_SDA, 0, 0); w(tm->hdsta); q(OP_SCL, 0, 0);
}
static void stop(void)
{
	q(OP_END_STOP, 0, 0); q(OP_SDA, 0, 0); w(tm->low); q(OP_SCL, 1, 0); w(tm->susto); q(OP_SDA, 1, 0); w(tm->buf);
}
/* a bit, with SCL low on entry and on exit; drive -1 = release and SAMPLE */
static void bit(int drive)
{
	w(tm->hddat);
	q(OP_SDA, drive < 0 ? 1 : drive, 0);
	w(tm->low - tm->hddat);
	q(OP_SCL, 1, 0);
	if (drive < 0)
		q(OP_SAMPLE, 0, 0);
	w(tm->high);
	q(OP_SCL, 0, 0);
}
static void tx_byte(int v)
{
	for (int i = 7; i >= 0; i--)
		bit((v >> i) & 1);
	bit(-1);			/* the slave's ACK */
	q(OP_CHKACK, 0, 0);
}
static void rx_byte(int last)
{
	for (int i = 0; i < 8; i++)
		bit(-1);
	bit(last ? 1 : 0);		/* the master ACKs, NACKs the last */
}

/* ------------------------------------------------------------------------------------------------ the reference model */
struct rinst { unsigned char cursor, data[640], wr[32], rd[32], addr, wp, pw[4], prot[256]; unsigned int level; };
static struct rinst REF[2];
static unsigned int ref_isa0;
static int mutate;				/* clause M: a wrong permission table */
static int nowp;				/* clause W positive control: a reference that ignores the write protection */
static unsigned int ref_refused;		/* data bytes whose change the protection blocked (hdr.wp_refused's model) */

/* W (#624): the protection as specified, written from the rule — a SET prot bit keeps the old data bit, per I2C address */
static unsigned char ref_protect(struct rinst *b, int cur, unsigned char old, unsigned char v)
{
	unsigned char k = nowp ? 0 : b->prot[cur];

	if ((old ^ v) & k)
		ref_refused++;
	return (unsigned char)((old & k) | (v & ~k));
}

static unsigned int rbe(const unsigned char *p) { return (unsigned)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

/* W13 §3.5 A0h table: level 0x20/0x15 any offset, 0x10 the upper half only */
static int a0_may(unsigned int lvl, int cur)
{
	if (lvl == 0x20 || lvl == 0x15)
		return 1;
	if (lvl == 0x10)
		return mutate ? 1 : cur >= 0x80;
	return 0;
}

/* W13 §3.5 A2h table: returns the data index written, or -1 */
static int a2_target(unsigned int lvl, int cur, int page)
{
	int upper = cur >= 0x80;

	switch (lvl) {
	case 0x20:
		if (!upper || page == 0)
			return cur;
		if (page >= 0x70 && page <= 0x72)
			return cur + 128 * ((page & 0xF) + 1);
		return -1;
	case 0x15:
		return (!upper || (page == 0 && cur != 0xE6)) ? cur : -1;
	case 0x10:
		return (upper && page == 0) ? cur : -1;
	}
	return -1;
}

static void ref_write(int n, unsigned char v)
{
	struct rinst *b = &REF[n];
	int cur = b->cursor, page = b->data[0x7F], idx = -1;

	if (b->addr == 0x50) {
		if (a0_may(ref_isa0, cur))
			idx = cur;
	} else if (cur >= 0x7B && cur <= 0x7E) {
		unsigned int pw, lvl = 0;

		b->pw[cur - 0x7B] = v;
		pw = rbe(b->pw);
		if (pw == 0x7E755D4Fu)
			lvl = 0x20;
		else if (pw == rbe(&b->data[0x178]))
			lvl = 0x10;
		else if (pw == rbe(&b->data[0x17C]))
			lvl = 0x15;
		b->level = lvl;
		b->data[0x7E] = (unsigned char)lvl;
		ref_isa0 = lvl;
	} else if (cur == 0x6E) {
		if (!nowp && (b->prot[0x6E] & 0x40)) {		/* W: the one bit the host may write there, protected */
			if ((b->data[0x6E] ^ v) & 0x40)
				ref_refused++;
		} else {
			b->data[0x6E] = (b->data[0x6E] & 0xBF) | (v & 0x40);
			b->wr[13] |= 0x40;
		}
	} else if (cur == 0x7F) {
		b->data[0x7F] = ref_protect(b, 0x7F, b->data[0x7F], v);
	} else {
		idx = a2_target(b->level, cur, page);
	}
	if (idx >= 0) {
		unsigned char nv = ref_protect(b, cur, b->data[idx], v);

		if (b->data[idx] != nv) {
			b->data[idx] = nv;
			b->wr[cur >> 3] |= 1 << (cur & 7);
		}
	}
	b->cursor = (unsigned char)(cur + 1);
}

/* W647 read helper */
static unsigned char ref_read(int n)
{
	struct rinst *b = &REF[n];
	int cur = b->cursor, page = b->data[0x7F], idx = cur;
	unsigned char v;

	b->rd[cur >> 3] |= 1 << (cur & 7);
	b->cursor = (unsigned char)(cur + 1);
	if (cur >= 0x80 && b->addr == 0x51 && page) {
		if (page < 0x70 || page > 0x72 || (b->level & ~0x10u) == 0 || b->level == 0x15)
			return 0xAA;
		idx = cur + 128 * ((page & 0xF) + 1);
	}
	v = b->data[idx];
	return v;
}

/* ------------------------------------------------------------------------------------------------ scenarios */
static int fails;
#define FAIL(...) do { printf("FAIL " __VA_ARGS__); printf("\n"); fails++; } while (0)

static struct inst *E(int n) { return &((struct region *)sim_region)->inst[n]; }

/* queue a transaction and remember what the bus must show */
struct expect { int kind, n, addr, bytes[300], nb, first_sample; };
static struct expect X[64];
static int xn;

static void t_write(int addr, const int *b, int nb)	/* START addr+W b... STOP */
{
	struct expect *e = &X[xn++];

	e->kind = 0; e->addr = addr; e->first_sample = sn; e->nb = nb;
	start();
	tx_byte(addr << 1);
	for (int i = 0; i < nb; i++) {
		tx_byte(b[i]);
		e->bytes[i] = b[i];
	}
	stop();
}

static void t_read(int addr, int off, int nb)		/* START addr+W off Sr addr+R n... STOP (off < 0: current address) */
{
	struct expect *e = &X[xn++];

	e->kind = 1; e->addr = addr; e->nb = nb; e->n = off;
	start();
	if (off >= 0) {
		tx_byte(addr << 1);
		tx_byte(off);
		rstart();
	}
	tx_byte(addr << 1 | 1);
	for (int i = 0; i < nb; i++)
		rx_byte(i == nb - 1);
	stop();
}

/* C: whether the engine's A0h is expected at 0x50 (the host's `-d yes` found no chip and set it), and the chip's reference — an
 * EEPROM written from the rule (offset byte, then data at the cursor, 8-bit wrap; reads continue at the cursor) */
static int a0_on = 1;
static unsigned char ref_chip[256], ref_ccur;

/* run the queued transactions through the engine, then check the bus results against REF (and the chip's reference) */
static void run(const char *name, int expect_ack)
{
	int si = 0;

	qi = 0; q_due = T + 1000; sn = 0; nak_seen = 0;	/* the master starts after the engine has parked */
	host_due = ~0ULL;
	if (!setjmp(done_jb)) {
		for (;;)
			engine_step();
	}
	for (int k = 0; k < xn; k++) {
		struct expect *e = &X[k];
		int ours = (e->addr == 0x51 || (e->addr == 0x50 && a0_on)) && expect_ack, n = e->addr - 0x50;
		int chip = chip_on && e->addr == CHIP_ADDR && !ours, acked = ours || chip;

		if (e->kind == 0) {
			int acks = 1 + e->nb, nak_at = -1;

			for (int i = 0; i < acks && si < sn; i++, si++)
				if (samples[si]) {
					nak_at = i;
					si++;
					break;
				}
			if (acked && nak_at >= 0)
				FAIL("%s: write to %#x NAKed at byte %d", name, e->addr, nak_at);
			if (!acked && nak_at != 0)
				FAIL("%s: write to %#x not NAKed at the address", name, e->addr);
			if (chip) {
				if (e->nb)
					ref_ccur = (unsigned char)e->bytes[0];
				for (int i = 1; i < e->nb; i++)
					ref_chip[ref_ccur++] = (unsigned char)e->bytes[i];
			}
			if (ours) {
				if (e->nb)
					REF[n].cursor = (unsigned char)e->bytes[0];
				for (int i = 1; i < e->nb; i++)
					ref_write(n, (unsigned char)e->bytes[i]);
				REF[n].wp = 1;
			}
		} else {
			int got[300], nak = 0;

			if (e->n >= 0) {			/* addr+W, offset: two ACK samples; a NAK ends the transaction */
				for (int i = 0; i < 2 && si < sn && !nak; i++)
					if (samples[si++])
						nak = 1;
			}
			if (!nak && si < sn && samples[si++])	/* addr+R ACK */
				nak = 1;
			if (acked && nak) {
				FAIL("%s: read of %#x NAKed", name, e->addr);
				continue;
			}
			if (!acked) {
				if (!nak)
					FAIL("%s: read of %#x not NAKed", name, e->addr);
				continue;
			}
			for (int i = 0; i < e->nb; i++) {
				int v = 0;

				for (int b = 0; b < 8; b++)
					v = v << 1 | samples[si++];
				got[i] = v;
			}
			if (chip) {
				if (e->n >= 0)
					ref_ccur = (unsigned char)e->n;
				for (int i = 0; i < e->nb; i++) {
					int want = ref_chip[ref_ccur++];

					if (got[i] != want) {
						FAIL("%s: read of the chip %#x+%d: bus %#04x, the chip's reference %#04x", name, e->addr, i,
						     got[i], want);
						break;
					}
				}
				continue;
			}
			if (e->n >= 0)
				REF[n].cursor = (unsigned char)e->n;
			for (int i = 0; i < e->nb; i++) {
				int want = ref_read(n);

				if (got[i] != want) {
					FAIL("%s: read %#x+%d: bus %#04x, reference %#04x", name, e->addr, i, got[i], want);
					break;
				}
			}
		}
	}
	xn = 0;
	qn = 0;
}

static void check_state(const char *name)
{
	for (int n = 0; n < 2; n++) {
		struct inst *b = E(n);
		struct rinst *r = &REF[n];

		if (memcmp(b->data, r->data, 640))
			FAIL("%s: bank %d data differs", name, n);
		if (memcmp(b->wr_flags, r->wr, 32))
			FAIL("%s: bank %d wr_flags differ", name, n);
		if (memcmp(b->rd_flags, r->rd, 32))
			FAIL("%s: bank %d rd_flags differ", name, n);
		if (b->cursor != r->cursor)
			FAIL("%s: bank %d cursor %#x, reference %#x", name, n, b->cursor, r->cursor);
		if (b->unlock_level != r->level)
			FAIL("%s: bank %d level %#x, reference %#x", name, n, b->unlock_level, r->level);
		if (r->wp && !b->write_pending)
			FAIL("%s: bank %d write_pending not set after a write", name, n);
	}
	if (hdr.wp_refused != ref_refused)
		FAIL("%s: wp_refused %u, reference %u", name, hdr.wp_refused, ref_refused);
	if (gpio34 != (ref_isa0 ? 0 : 1))
		FAIL("%s: GPIO34 %d with level %#x", name, gpio34, ref_isa0);
}

static unsigned char a0_default;		/* C: the A0h address data_init leaves (SFP-A0-CHIP: OFF) */

static void chip_reset(int on)
{
	chip_on = on;
	c_low = c_ack = c_sel = c_bits = c_sh = 0;
	c_st = C_IDLE;
	eng_in_chip = 0;
	for (int i = 0; i < 256; i++)
		chip_mem[i] = ref_chip[i] = (unsigned char)rand();
	c_cur = ref_ccur = 0;
}

static void load(unsigned seed)
{
	srand(seed);
	memset(sim_region, 0, sizeof sim_region);	/* mod_sfp_i2c's init memsets the region before it starts the engine */
	data_init();
	a0_default = E(0)->i2c_addr;
	if (a0_default < 0x80 || E(1)->i2c_addr != 0x51)
		FAIL("data_init: A0h at %#x, A2h at %#x — A0h must start OFF (an address >= 0x80) and A2h at 0x51 (SFP-A0-CHIP)",
		     a0_default, E(1)->i2c_addr);
	E(0)->i2c_addr = 0x50;				/* the boot's `sfp_i2c -d yes` found no physical EEPROM: addr_set(0, 0x50) */
	a0_on = 1;
	chip_reset(0);
	sda = 1u << 7;
	scl = 1u << 8;
	memset(REF, 0, sizeof REF);
	REF[0].addr = 0x50;
	REF[1].addr = 0x51;
	ref_isa0 = 0;
	hdr.isa0write = 0;
	ref_refused = 0;
	hdr.wp_refused = 0;
	gpio34 = 1;					/* mod_sfp_i2c's init drives GPIO34 high (locked) */
	for (int n = 0; n < 2; n++)
		for (int i = 0; i < 640; i++) {
			E(n)->data[i] = REF[n].data[i] = (unsigned char)rand();
		}
	E(1)->data[0x7F] = REF[1].data[0x7F] = 0;	/* page 0 */
	E(1)->data[0x7E] = REF[1].data[0x7E] = 0;
	((struct region *)sim_region)->processing_enable = 1;
}

static int pw_bytes[5] = { 0x7B, 0x7E, 0x75, 0x5D, 0x4F };

/* W: the same wp[] byte in the engine's region (what mod_sfp_i2c's wp ioctls write) and in the reference */
static void protect(int n, int addr, unsigned char mask)
{
	E(n)->wp[addr] = mask;
	REF[n].prot[addr] = mask;
}

/* the Lantiq SDK's sfp_eeprom.sh set: `-i 0 -l 128 -p 1` (A0h 0-127), `-i 256 -l 128 -p 1` (A2h 0-127), `-i 366 -p 2 -m 0x87`
 * (A2h 110: bits 7, 2, 1, 0 kept) */
static void protect_sdk(void)
{
	for (int i = 0; i < 128; i++) {
		protect(0, i, 0xFF);
		protect(1, i, 0xFF);
	}
	protect(1, 110, 0x87);
}

/* C (SFP-A0-CHIP, TASKS #640 / W842): a physical EEPROM answers 0x50 on the host's wires. The traffic is the host's: A0h reads and
 * writes go to the chip, A2h (and its password) to the engine. engine_a0 < 0: the engine as data_init left it (no `-d yes` has
 * set an address — the daemon's or any processing enable before it); otherwise that address (0xFF: the `-d yes` that found the
 * chip switched A0h off; 0x50: the positive control — the oracle-era default, or a `-d yes` that left it on). */
static void chip_traffic(const char *name, int engine_a0)
{
	int r1[] = { 0x10, 0x01, 0x02, 0x03 }, r2[] = { 0x7E, 0xAA, 0x55 }, a2w[] = { 0x80, 0x31, 0x32 }, a0w[] = { 0x60, 0x99 };

	chip_reset(1);
	a0_on = 0;
	if (engine_a0 >= 0)
		E(0)->i2c_addr = (unsigned char)engine_a0;
	else
		E(0)->i2c_addr = a0_default;
	t_read(0x50, 0x00, 96);			/* the host identifies the module: A0h from the chip */
	t_read(0x51, 0x60, 16);			/* the live values: A2h from the engine */
	t_write(0x50, r1, 4);
	t_read(0x50, 0x0E, 8);
	t_read(0x50, -1, 4);			/* current address: the chip's own cursor */
	t_write(0x51, pw_bytes, 5);
	t_write(0x51, a2w, 3);
	t_write(0x50, r2, 3);			/* wraps at 0x7F -> 0x80 in the chip */
	t_write(0x50, a0w, 2);			/* what an unlocked A0h write would be on the engine: here the chip's */
	t_read(0x51, 0x00, 32);
	t_read(0x50, 0xF8, 16);			/* the chip wraps at 256 */
	run(name, 1);
	for (int k = 0; k < 10; k++) {
		int addr = 0x50 + (rand() & 1), off = rand() & 0xFF;

		if (addr == 0x51 && off >= 0x74 && off <= 0x7E)
			off = 0x40;			/* keep the A2h level */
		if (rand() % 3) {
			t_read(addr, (rand() % 4) ? off : -1, 1 + rand() % 24);
		} else {
			int b[9], nb = 2 + rand() % 7;

			b[0] = off;
			for (int i = 1; i < nb; i++)
				b[i] = rand() & 0xFF;
			t_write(addr, b, nb);
		}
	}
	run(name, 1);
	check_state(name);				/* bank 0 untouched (REF[0] saw no transaction), bank 1 per the reference */
	if (memcmp(chip_mem, ref_chip, 256))
		FAIL("%s: the chip's memory differs from its reference", name);
	if (eng_in_chip)
		FAIL("%s: the engine drove SDA %lu time(s) inside a transaction addressed to the chip", name, eng_in_chip);
	if (E(0)->i2c_addr != (engine_a0 >= 0 ? (unsigned char)engine_a0 : a0_default))
		FAIL("%s: the engine changed its own A0h address (%#x)", name, E(0)->i2c_addr);
	chip_reset(0);
	a0_on = 1;
}

static unsigned chip_runs, chip_bad;

static void chip_scenarios(const char *tag)
{
	char name[96];
	int f0 = fails;

	/* the engine fresh from data_init, processing on, no address set by the host */
	snprintf(name, sizeof name, "%s physical EEPROM, A0h as data_init left it", tag);
	load(31);
	chip_traffic(name, -1);
	/* A0h served at 0x50 first (a unit without the chip, or before the probe), then switched off by the host: from the next
	 * transaction on, 0x50 is the chip's alone */
	snprintf(name, sizeof name, "%s A0h at 0x50, then switched off (0xFF) beside a physical EEPROM", tag);
	load(37);
	{
		int w[] = { 0x05, 0x11 };

		t_write(0x51, pw_bytes, 5);
		t_write(0x50, w, 2);
		t_read(0x50, 0x00, 16);
		run(name, 1);
		check_state(name);
	}
	chip_traffic(name, 0xFF);
	if (host_on && !host_check)
		return;				/* H's negative control: failures there are the point */
	chip_runs++;
	if (fails > f0)
		chip_bad++;
}

static int scenarios(const struct tm *speed, unsigned long long wake, const char *tag)
{
	char name[80];
	int f0 = fails;

	tm = speed;
	wake_ns = wake;
	load(7);
	snprintf(name, sizeof name, "%s reads", tag);
	t_read(0x50, 0x00, 96);
	t_read(0x51, 0x60, 16);
	t_read(0x50, -1, 8);			/* current address: continues after the previous A0 read */
	t_read(0x51, 0xF8, 16);			/* wraps at 256 */
	t_read(0x52, 0x00, 4);			/* foreign: NAK */
	run(name, 1);
	check_state(name);

	snprintf(name, sizeof name, "%s locked writes", tag);
	{
		int b1[] = { 0x10, 1, 2, 3 }, b2[] = { 0x90, 9, 8 }, b3[] = { 0x6E, 0xFF }, b4[] = { 0x7F, 0x71 };

		t_write(0x51, b1, 4);		/* level 0: refused, cursor advances */
		t_write(0x50, b2, 3);		/* A0 at isa0write 0: refused */
		t_write(0x51, b3, 2);		/* 0x6E bit 6 only, any level */
		t_write(0x51, b4, 2);		/* page select, any level */
		t_read(0x51, 0x80, 8);		/* page 0x71 while locked: 0xAA */
		run(name, 1);
		check_state(name);
	}

	snprintf(name, sizeof name, "%s master password", tag);
	{
		int b1[] = { 0x7F, 0x70 }, b2[] = { 0x80, 0x11, 0x22, 0x33 }, b3[] = { 0x10, 0x44 }, b4[] = { 0x20, 0x55, 0x66 },
		    b5[] = { 0x7F, 0x00 };

		t_write(0x51, pw_bytes, 5);	/* unlock 0x20 (3 stale compares first, as the firmware does) */
		t_write(0x51, b1, 2);
		t_write(0x51, b2, 4);		/* page 0x70 upper */
		t_read(0x51, 0x80, 8);		/* through the window */
		t_write(0x51, b3, 2);		/* lower half */
		t_write(0x50, b4, 3);		/* A0 at isa0write 0x20 */
		t_write(0x51, b5, 2);
		t_read(0x50, 0x1E, 6);
		run(name, 1);
		check_state(name);
	}

	snprintf(name, sizeof name, "%s soft passwords", tag);
	{
		int s10[] = { 0x7B, 0x01, 0x02, 0x03, 0x04 }, s15[] = { 0x7B, 0x0A, 0x0B, 0x0C, 0x0D }, w1[] = { 0x05, 0x99 },
		    w2[] = { 0xA0, 0x98 }, w3[] = { 0xE6, 0x97 }, w4[] = { 0x40, 0x96, 0x95 }, bad[] = { 0x7E, 0x00 };

		REF[1].data[0x178] = E(1)->data[0x178] = 0x01; REF[1].data[0x179] = E(1)->data[0x179] = 0x02;
		REF[1].data[0x17A] = E(1)->data[0x17A] = 0x03; REF[1].data[0x17B] = E(1)->data[0x17B] = 0x04;
		REF[1].data[0x17C] = E(1)->data[0x17C] = 0x0A; REF[1].data[0x17D] = E(1)->data[0x17D] = 0x0B;
		REF[1].data[0x17E] = E(1)->data[0x17E] = 0x0C; REF[1].data[0x17F] = E(1)->data[0x17F] = 0x0D;
		t_write(0x51, s10, 5);		/* level 0x10 */
		t_write(0x51, w1, 2);		/* lower: refused at 0x10 */
		t_write(0x51, w2, 2);		/* upper page 0: stored */
		t_write(0x50, w4, 3);		/* A0 lower at 0x10: refused */
		t_write(0x51, s15, 5);		/* level 0x15 */
		t_write(0x51, w1, 2);		/* lower: stored */
		t_write(0x51, w3, 2);		/* 0xE6: refused at 0x15 */
		t_write(0x50, w4, 3);		/* A0 at 0x15: stored */
		t_write(0x51, bad, 2);		/* a wrong byte: level 0, GPIO34 high */
		t_read(0x51, 0x00, 128);
		run(name, 1);
		check_state(name);
	}

	snprintf(name, sizeof name, "%s random traffic", tag);
	for (int round = 0; round < 6; round++) {
		for (int k = 0; k < 8; k++) {
			int addr = 0x50 + (rand() & 1), off = rand() & 0xFF;

			if (rand() % 3) {
				t_read(addr, (rand() % 4) ? off : -1, 1 + rand() % 24);
			} else {
				int b[9], nb = 1 + rand() % 8;

				b[0] = off;
				for (int i = 1; i < nb; i++)
					b[i] = rand() & 0xFF;
				t_write(addr, b, nb);
			}
		}
		run(name, 1);
		check_state(name);
	}

	/* W (#624): the SDK set, then the explicit map (named bytes against the set itself, not only against REF) */
	snprintf(name, sizeof name, "%s write protect (SDK set)", tag);
	{
		int a0lo[] = { 0x10, 0x01, 0x02, 0x03 }, a0hi[] = { 0x90, 0x04, 0x05 }, a2lo[] = { 0x10, 0x06, 0x07 },
		    a2_118[] = { 0x76, 0xA5 }, b110[] = { 0x6E, 0xFF }, page[] = { 0x7F, 0x70 }, user[] = { 0x80, 0x08, 0x09, 0x0A },
		    u247[] = { 0xF7, 0x11 }, u248[] = { 0xF8, 0x12 };
		unsigned char a0_10[3], a2_10[2], a2_76, b6e;

		load(17);
		protect_sdk();
		E(1)->data[0x6E] &= 0xBF;		/* bit 6 clear, so the open write below is a change */
		REF[1].data[0x6E] = E(1)->data[0x6E];
		memcpy(a0_10, &E(0)->data[0x10], 3);
		memcpy(a2_10, &E(1)->data[0x10], 2);
		a2_76 = E(1)->data[0x76];
		b6e = E(1)->data[0x6E];
		t_write(0x51, pw_bytes, 5);		/* the password bytes stay open: level 0x20 */
		t_write(0x50, a0lo, 4);			/* A0h 0-127: protected */
		t_write(0x50, a0hi, 3);			/* A0h 128-255: open */
		t_write(0x51, a2lo, 3);			/* A2h 0-127: protected */
		t_write(0x51, a2_118, 2);		/* A2h 118 (extended control): protected by the SDK set */
		t_write(0x51, b110, 2);			/* A2h 110 bit 6 (soft TX disable): open under 0x87 */
		t_write(0x51, page, 2);			/* A2h 127 page select: protected by the SDK set (stays page 0) */
		t_write(0x51, user, 4);			/* A2h 128-247 user EEPROM: open */
		t_write(0x51, u247, 2);
		t_write(0x51, u248, 2);			/* 248-255 (vendor specific): open too */
		t_read(0x51, 0x00, 128);
		t_read(0x51, 0x80, 128);
		t_read(0x50, 0x00, 160);
		run(name, 1);
		check_state(name);
		if (memcmp(a0_10, &E(0)->data[0x10], 3) || memcmp(a2_10, &E(1)->data[0x10], 2) || E(1)->data[0x76] != a2_76)
			FAIL("%s: a protected byte changed", name);
		if (E(0)->data[0x90] != 0x04 || E(0)->data[0x91] != 0x05)
			FAIL("%s: A0h 0x90/0x91 not written", name);
		if (E(1)->data[0x80] != 0x08 || E(1)->data[0x82] != 0x0A || E(1)->data[0xF7] != 0x11 || E(1)->data[0xF8] != 0x12)
			FAIL("%s: the A2h user EEPROM not written", name);
		if (E(1)->data[0x7F] != 0)
			FAIL("%s: the page select changed (%#x)", name, E(1)->data[0x7F]);
		if (E(1)->data[0x6E] != (unsigned char)(b6e | 0x40) || !(E(1)->wr_flags[13] & 0x40))
			FAIL("%s: A2h 110 bit 6 not written (%#x, was %#x)", name, E(1)->data[0x6E], b6e);
		if (E(1)->unlock_level != 0x20)
			FAIL("%s: the password did not unlock (level %#x)", name, E(1)->unlock_level);
		if (E(0)->wr_flags[2] || E(1)->wr_flags[2])
			FAIL("%s: a protected byte was flagged as written", name);
		if (!hdr.wp_refused)
			FAIL("%s: no refusal counted", name);
	}

	/* W: partial masks; Zyxel's 0xC7 on 110 (bit 6 protected too); a protected address through the 0x70 page window; then the
	 * protection lifted (all wp[] 0) and the same writes stored */
	snprintf(name, sizeof name, "%s write protect (masks, page, lifted)", tag);
	{
		int w20[] = { 0x20, 0x5A }, b110[] = { 0x6E, 0x40 }, b110b[] = { 0x6E, 0x00 }, p70[] = { 0x7F, 0x70 },
		    up[] = { 0x90, 0x33, 0x44 }, p0[] = { 0x7F, 0x00 }, a0w[] = { 0x05, 0x66 };

		load(19);
		protect(1, 0x20, 0xF0);			/* A2h 0x20: the high nibble kept */
		protect(1, 0x6E, 0xC7);
		protect(1, 0x90, 0xFF);			/* on every page */
		protect(0, 0x05, 0x0F);
		t_write(0x51, pw_bytes, 5);
		t_write(0x51, w20, 2);
		t_write(0x51, b110, 2);
		t_write(0x51, b110b, 2);
		t_write(0x51, p70, 2);
		t_write(0x51, up, 3);			/* page 0x70: 0x90 kept, 0x91 written */
		t_write(0x51, p0, 2);
		t_write(0x50, a0w, 2);
		t_read(0x51, 0x00, 128);
		run(name, 1);
		check_state(name);
		for (int n = 0; n < 2; n++)
			for (int i = 0; i < 256; i++)
				protect(n, i, 0);
		t_write(0x51, w20, 2);
		t_write(0x51, b110, 2);
		t_write(0x51, p70, 2);
		t_write(0x51, up, 3);
		t_write(0x51, p0, 2);
		t_write(0x50, a0w, 2);
		run(name, 1);
		check_state(name);
		if (E(1)->data[0x20] != 0x5A || E(0)->data[0x05] != 0x66 || E(1)->data[0x90 + 128] != 0x33)
			FAIL("%s: after the protection was lifted the writes did not land", name);
	}

	/* W: random masks on random addresses, then random traffic at the master level */
	snprintf(name, sizeof name, "%s write protect (random)", tag);
	load(23);
	for (int k = 0; k < 96; k++)
		protect(rand() & 1, rand() & 0xFF, (unsigned char)(rand() & 1 ? 0xFF : rand()));
	t_write(0x51, pw_bytes, 5);
	run(name, 1);
	for (int round = 0; round < 4; round++) {
		for (int k = 0; k < 8; k++) {
			int addr = 0x50 + (rand() & 1), off = rand() & 0xFF;
			int b[9], nb = 2 + rand() % 7;

			if (addr == 0x51 && off >= 0x74 && off <= 0x7E)
				off = 0x40;			/* keep the level: a run through a password byte would lock the bank */
			b[0] = off;
			for (int i = 1; i < nb; i++)
				b[i] = rand() & 0xFF;
			t_write(addr, b, nb);
			if (rand() & 1)
				t_read(addr, rand() & 0xFF, 1 + rand() % 24);
		}
		run(name, 1);
		check_state(name);
	}

	chip_scenarios(tag);
	return fails - f0;
}

/* the stock clauses, one pass; K runs them again with stray wakes (`pass` prefixes every name) */
static void stock_clauses(const char *pass)
{
	char tag0[96];
	int f;

	chip_runs = chip_bad = 0;
	snprintf(tag0, sizeof tag0, "%s100k wake 0.4us", pass);
	f = scenarios(&SM, 400, tag0);
	printf("%s100 kHz, TC2 wake 0.4 us: %s\n", pass, f ? "FAIL" : "ok");
	snprintf(tag0, sizeof tag0, "%s400k wake 0.4us", pass);
	f = scenarios(&FM, 400, tag0);
	printf("%s400 kHz, TC2 wake 0.4 us: %s\n", pass, f ? "FAIL" : "ok");
	snprintf(tag0, sizeof tag0, "%s100k wake 6us (bit-7 join)", pass);
	f = scenarios(&SM, 6000, tag0);
	printf("%s100 kHz, wake 6 us (late: joined at bit 7): %s · joined_late %u\n", pass, f ? "FAIL" : "ok", hdr.joined_late);

	/* L: far too late (bit 5): every transaction must be refused, never ACKed wrongly. Not under K: a stray wake looks
	 * earlier than 26 us, and the engine then serves the transaction (correctly — the other clauses check that) */
	if (stray_period)
		printf("%s100 kHz, wake 26 us: not run (a stray wake looks earlier)\n", pass);
	else {
		int f0 = fails, b[] = { 0x10, 0x5A };
		unsigned refused0 = hdr.refused;

		tm = &SM;
		wake_ns = 26000;
		load(9);
		t_read(0x50, 0x00, 4);
		t_write(0x51, b, 2);
		run("late 26us", 0);
		printf("100 kHz, wake 26 us (too late): %s · refused %u\n", fails == f0 ? "ok (all NAKed)" : "FAIL",
		       hdr.refused - refused0);
	}
	/* P: processing off */
	{
		int f0 = fails;

		tm = &SM;
		wake_ns = 400;
		load(11);
		((struct region *)sim_region)->processing_enable = 0;
		t_read(0x50, 0x00, 4);
		t_read(0x51, 0x00, 4);
		run("processing off", 0);
		printf("processing_enable 0: %s\n", fails == f0 ? "ok (all NAKed)" : "FAIL");
	}
	/* M: the positive control — a reference with the wrong A0 table must fail the state check */
	{
		int f0 = fails, real = fails;
		int s10[] = { 0x7B, 0x01, 0x02, 0x03, 0x04 }, w4[] = { 0x40, 0x96, 0x95 };

		tm = &SM;
		wake_ns = 400;
		load(13);
		REF[1].data[0x178] = E(1)->data[0x178] = 0x01; REF[1].data[0x179] = E(1)->data[0x179] = 0x02;
		REF[1].data[0x17A] = E(1)->data[0x17A] = 0x03; REF[1].data[0x17B] = E(1)->data[0x17B] = 0x04;
		mutate = 1;
		t_write(0x51, s10, 5);
		t_write(0x50, w4, 3);
		run("mutant", 1);
		check_state("mutant");
		mutate = 0;
		printf("positive control (wrong A0 table): %s\n", fails > f0 ? "caught" : "NOT CAUGHT — the test is blind");
		if (fails > f0)
			fails = real;
		else
			fails++;
	}
	/* W: the positive control — a reference that ignores the protection must fail the state check on the SDK set */
	{
		int f0 = fails, real = fails;
		int a2lo[] = { 0x10, 0x06, 0x07 }, a0lo[] = { 0x10, 0x01, 0x02 };

		tm = &SM;
		wake_ns = 400;
		load(29);
		protect_sdk();
		nowp = 1;
		t_write(0x51, pw_bytes, 5);
		t_write(0x51, a2lo, 3);
		t_write(0x50, a0lo, 3);
		run("mutant wp", 1);
		check_state("mutant wp");
		nowp = 0;
		printf("positive control (a reference without the write protection): %s\n",
		       fails > f0 ? "caught" : "NOT CAUGHT — the test is blind to wp[]");
		if (fails > f0)
			fails = real;
		else
			fails++;
	}
	/* C: the positive control — the engine's A0h at 0x50 beside the chip (the oracle-era data_init, or a `-d yes` that left A0h on)
	 * must fail: the engine ACKs and drives SDA in the chip's transactions, the bus reads the AND of both */
	{
		int f0 = fails, real = fails;
		unsigned long drove;

		tm = &SM;
		wake_ns = 400;
		load(41);
		chip_traffic("mutant A0h at 0x50 beside a physical EEPROM", 0x50);
		drove = eng_in_chip;
		printf("positive control (A0h at 0x50 beside a physical EEPROM): %s\n",
		       fails > f0 ? "caught" : "NOT CAUGHT — the test is blind to an emulation answering beside the chip");
		(void)drove;
		if (fails > f0)
			fails = real;
		else
			fails++;
	}
	/* H: the SMP host — a Linux CPU on the engine's VPE takes the same interrupt */
	{
		static const unsigned long long lat[] = { 3000, 400000 };	/* a fast handler; one later than whole transactions */

		host_on = 1;
		gap_max = 300000;
		for (unsigned i = 0; i < 2; i++) {
			char tag[64];

			for (int sp = 0; sp < 2; sp++) {
				host_lat_max = lat[i];
				host_irqs = host_rearms = sda_falls = 0;
				snprintf(tag, sizeof tag, "SMP host %s, handler <= %llu us", sp ? "400k" : "100k", lat[i] / 1000);
				f = scenarios(sp ? &FM : &SM, 400, tag);
				if (!f && host_irqs * 4 > sda_falls) {
					FAIL("%s: %lu host interrupts for %lu SDA falls — the pin is not masked while the engine serves",
					     tag, host_irqs, sda_falls);
					f = 1;
				}
				printf("%s: %s · host irqs %lu (re-armed %lu) for %lu SDA falls\n", tag, f ? "FAIL" : "ok", host_irqs,
				       host_rearms, sda_falls);
			}
		}
		/* the negative control: a host that masks without reading the state must lose transactions */
		{
			int f0 = fails, real = fails;

			host_check = 0;
			host_lat_max = 400000;
			f = scenarios(&SM, 400, "SMP host WITHOUT the IDLE check");
			host_check = 1;
			printf("negative control (host masks without the IDLE check): %s\n",
			       fails > f0 ? "caught" : "NOT CAUGHT — the IDLE check is not load-bearing here");
			if (fails > f0)
				fails = real;
			else
				fails++;
		}
		host_on = 0;
		gap_max = 0;
	}
	printf("%sphysical EEPROM at 0x50 (A0h off, A2h served): %u of %u runs %s\n", pass, chip_runs - chip_bad, chip_runs,
	       chip_bad ? "FAIL" : "ok — the engine never drove SDA in the chip's transactions");
}

/* ------------------------------------------------------------------------------------------------ K F B7 D (W1239) */
static const struct tm SYM100 = { 5000, 5000, 5000, 5000, 5000, 5000, 300 };		/* 100 kHz, 50 % duty */
static const struct tm SYM400 = { 1250, 1250, 1250, 1250, 1250, 1300, 100 };		/* 400 kHz, 50 % duty */
static const struct tm BB31 = { 16000, 16000, 16000, 16000, 16000, 16000, 2000 };	/* ~31 kHz, bit-banged */

/* run the queued ops without the expectation bookkeeping of run(): the engine starts parked, the first op `lead` ns away */
static void raw_run(unsigned long long lead)
{
	qi = 0; q_due = T + lead; sn = 0; nak_seen = 0;
	host_due = ~0ULL;
	if (!setjmp(done_jb)) {
		for (;;)
			engine_step();
	}
	qn = 0;
	xn = 0;
}

/* START addr+W off Sr addr+R nb… STOP, a compliant master (a NAK jumps to its STOP) */
static void own_read(int addr, int off, int nb)
{
	start();
	tx_byte(addr << 1);
	tx_byte(off);
	rstart();
	tx_byte(addr << 1 | 1);
	for (int i = 0; i < nb; i++)
		rx_byte(i == nb - 1);
	stop();
}

/* another cage's transfer on a SHARED SCL: the clock toggles, our SDA rests released (that cage's START and STOP are on its
 * own SDA) */
static void foreign_clocks(int n)
{
	w(tm->hdsta);
	for (int i = 0; i < n; i++) {
		q(OP_SCL, 0, 0); w(tm->low); q(OP_SCL, 1, 0); w(tm->high);
	}
	w(tm->susto + tm->buf);
}

struct ctr { unsigned starts, nomatch, rd, timeouts, late, refused, strays, clock_only, bit7; };
static struct ctr snap(void)
{
	struct ctr c = { hdr.starts, hdr.nomatch, hdr.rd_bytes, hdr.timeouts, hdr.joined_late, hdr.refused, hdr.strays,
			 hdr.clock_only, hdr.bit7_joins };
	return c;
}

/* F: sessions of [another cage's transfer on the shared SCL, a gap, the host reads us] */
static void clause_f(const char *name, const struct tm *speed, int clocks, unsigned long long gap_ns)
{
	struct ctr a, b;
	int served = 0, sessions = 20, f0 = fails;
	unsigned long sw0;
	double busy_ms;

	tm = speed;
	wake_ns = 400;
	stray_period = STRAY_PERIOD;
	stray_next = ~0ULL;
	host_on = 1; host_check = 1; host_lat_max = 3000;
	load(43);
	hdr.busy_max = 0;
	sw0 = stray_wakes;
	a = snap();
	for (int k = 0; k < sessions; k++) {
		unsigned rd0 = hdr.rd_bytes;

		foreign_clocks(clocks);
		w(gap_ns);
		own_read(0x51, 0x60, 4);
		raw_run(20000000ULL + (unsigned long long)rand() % 4000000ULL);	/* ~20 ms idle before each session */
		if (hdr.rd_bytes - rd0 == 4)
			served++;
	}
	b = snap();
	busy_ms = hdr.busy_max / 200000.0;
	if (served != sessions)
		FAIL("F %s: %d of %d reads served after another cage's transfer", name, served, sessions);
	if (b.refused != a.refused || b.timeouts != a.timeouts)
		FAIL("F %s: refused +%u timeouts +%u (the engine followed someone else's clock)", name, b.refused - a.refused,
		     b.timeouts - a.timeouts);
	if (busy_ms > 4.0)
		FAIL("F %s: the longest serve %.2f ms — longer than our own read (captured by the foreign clock)", name, busy_ms);
	if (b.clock_only == a.clock_only)
		FAIL("F %s: clock_only did not count the foreign clock (strays +%u)", name, b.strays - a.strays);
	if (b.strays - a.strays > stray_wakes - sw0)
		FAIL("F %s: %u strays counted for %lu stray wakes (the engine does not sleep through someone else's clock)", name,
		     b.strays - a.strays, stray_wakes - sw0);
	printf("F %-32s %s · served %d/%d starts +%u refused +%u timeouts +%u strays +%u clock_only +%u busy_max %.2f ms\n", name,
	       fails > f0 ? "FAIL" : "ok", served, sessions, b.starts - a.starts, b.refused - a.refused, b.timeouts - a.timeouts,
	       b.strays - a.strays, b.clock_only - a.clock_only, busy_ms);
	host_on = 0;
	stray_period = 0;
}

/* B7: 40 reads with the first look `wake` ns after the START; want = 1: every read served, each a bit-7 join; 0: every
 * address NAKed (never a wrong ACK) */
static void clause_b7(const char *name, const struct tm *speed, unsigned long long wake, int want)
{
	struct ctr a, b;
	int served = 0, n = 40, f0 = fails;

	tm = speed;
	wake_ns = wake;
	stray_period = 0;
	host_on = 0;
	load(47);
	a = snap();
	for (int k = 0; k < n; k++) {
		unsigned rd0 = hdr.rd_bytes;

		nak_seen = 0;
		own_read(0x51, 0x60, 4);
		raw_run(50000 + (unsigned long long)rand() % 100000);
		if (hdr.rd_bytes - rd0 == 4)
			served++;
		else if (hdr.rd_bytes != rd0 || !nak_seen)
			FAIL("B7 %s: read %d neither served nor NAKed (rd +%u, NAK %d)", name, k, hdr.rd_bytes - rd0, nak_seen);
	}
	b = snap();
	if (want && served != n)
		FAIL("B7 %s: %d of %d reads served with the first look in bit 7's high phase", name, served, n);
	if (want && b.bit7 - a.bit7 != (unsigned)served)
		FAIL("B7 %s: bit7_joins +%u for %d reads served", name, b.bit7 - a.bit7, served);
	if (!want && served)
		FAIL("B7 %s: %d reads served past the bit-7 window (a late alignment ACKed)", name, served);
	printf("B7 %-31s %s · served %d/%d joined_late +%u bit7_joins +%u refused +%u nomatch +%u\n", name,
	       fails > f0 ? "FAIL" : "ok", served, n, b.late - a.late, b.bit7 - a.bit7, b.refused - a.refused, b.nomatch - a.nomatch);
	wake_ns = 400;
}

/* D: a master whose SDA change LEADS the falling SCL by `lead` ns at our pins (every bit, and its release for the ACK) */
static void tx_byte_lead(int v, unsigned long long lead)
{
	w(tm->hddat);
	q(OP_SDA, (v >> 7) & 1, 0);
	w(tm->low - tm->hddat);
	for (int i = 7; i >= 0; i--) {
		int next = i ? (v >> (i - 1)) & 1 : 1;

		q(OP_SCL, 1, 0);
		w(tm->high - lead);
		q(OP_SDA, next, 0);
		w(lead);
		q(OP_SCL, 0, 0);
		w(tm->low);
	}
	q(OP_SCL, 1, 0);
	q(OP_SAMPLE, 0, 0);
	w(tm->high);
	q(OP_SCL, 0, 0);
	q(OP_CHKACK, 0, 0);
}
static void clause_d(const char *name, const struct tm *speed, unsigned long long lead, unsigned long long wake)
{
	int acked = 0, n = 40, f0 = fails;

	tm = speed;
	wake_ns = wake;
	stray_period = 0;
	host_on = 0;
	load(53);
	for (int k = 0; k < n; k++) {
		unsigned t0 = hdr.txn;
		int off = 0x20 + k;

		if (wake > 400)
			wake_ns = wake + (unsigned long long)rand() % 1500;	/* anywhere in the first 1.5 us of the window */
		start();
		tx_byte_lead(0x51 << 1, lead);
		tx_byte_lead(off, lead);
		stop();
		nak_seen = 0;
		raw_run(50000 + (unsigned long long)rand() % 100000);
		if (hdr.txn - t0 == 1 && !nak_seen && E(1)->cursor == off)
			acked++;
	}
	if (acked != n)
		FAIL("D %s: %d of %d offset writes ACKed and stored with SDA leading the falling SCL", name, acked, n);
	printf("D  %-31s %s · %d/%d ACKed with the cursor set\n", name, fails > f0 ? "FAIL" : "ok", acked, n);
	wake_ns = 400;
}

/* R: a START landing while the engine finishes the previous transaction. CPU1's interrupt entry holds TC2 (EXL: measured,
 * W1239 step 0 — the first store after a trigger came 0.8-3 us late) for `hold` ns from the engine's first bus read after it
 * acked the transaction's edges, Linux masked the pin while the engine was BUSY, and the host starts the next read after the
 * minimum t_BUF: the capture latches nothing while the pin is masked, so the engine must arm the pin again as soon as its
 * transaction ends (SFP-TC-OWN) */
static void clause_r(const char *name, const struct tm *speed, unsigned long long hold)
{
	int served = 0, n = 40, f0 = fails;

	tm = speed;
	wake_ns = 400;
	stray_period = 0;
	host_on = 1; host_check = 1; host_lat_max = 3000;
	load(59);
	r_hold = hold;
	for (int k = 0; k < n / 2; k++) {
		unsigned rd0 = hdr.rd_bytes;

		own_read(0x51, 0x60, 4);		/* stop() waits the minimum t_BUF */
		own_read(0x51, 0x70, 4);
		raw_run(50000 + (unsigned long long)rand() % 100000);
		served += (hdr.rd_bytes - rd0) / 4;
		r_armed = 0;
	}
	r_hold = 0;
	stall_from = stall_to = 0;
	host_on = 0;
	if (served != n)
		FAIL("R %s: %d of %d reads served (the second START of each pair landed while TC2 was held)", name, served, n);
	printf("R  %-31s %s · %d/%d served\n", name, fails > f0 ? "FAIL" : "ok", served, n);
}

/* E: n reads, each START landing between the idle step's capture read and its next access, TC2 held `hold` ns from that fall —
 * every read served; one that is not must at least be NAKed (never a wrong ACK) */
static void clause_e(const char *name, const struct tm *speed, unsigned long long hold)
{
	int served = 0, n = 40, f0 = fails;
	unsigned long fired0 = e_fired;

	tm = speed;
	wake_ns = 400;
	stray_period = 0;
	host_on = 0;
	load(61);
	e_hold = hold;
	for (int k = 0; k < n; k++) {
		unsigned rd0 = hdr.rd_bytes;

		e_fire = 1;
		own_read(0x51, 0x60, 4);
		raw_run(50000 + (unsigned long long)rand() % 100000);
		if (hdr.rd_bytes - rd0 == 4)
			served++;
		else if (hdr.rd_bytes != rd0 || !nak_seen)
			FAIL("E %s: read %d neither served nor NAKed (rd +%u, NAK %d)", name, k, hdr.rd_bytes - rd0, nak_seen);
		e_fire = 0;
	}
	stall_from = stall_to = 0;
	if (e_fired - fired0 != (unsigned long)n)
		FAIL("E %s: BROKEN PROBE — the START landed in the window %lu of %d times", name, e_fired - fired0, n);
	if (served != n)
		FAIL("E %s: %d of %d reads served (a START between the capture read and its ack)", name, served, n);
	printf("E  %-31s %s · %d/%d served (window hit %lu/%d)\n", name, fails > f0 ? "FAIL" : "ok", served, n,
	       e_fired - fired0, n);
}

int main(void)
{
	stock_clauses("");
	stray_period = STRAY_PERIOD;		/* K */
	stray_next = ~0ULL;
	stray_wakes = 0;
	stock_clauses("K ");
	printf("K stray wakes: %lu (strays counted %u, clock_only %u)\n", stray_wakes, hdr.strays, hdr.clock_only);
	stray_period = 0;

	clause_f("100k, 1000 clocks, gap 0.5 ms", &SYM100, 1000, 500000);
	clause_f("100k, 8000 clocks, gap 0.5 ms", &SYM100, 8000, 500000);
	clause_f("100k, 100 clocks, gap 20 us", &SYM100, 100, 20000);
	clause_f("100k, 8000 clocks, gap 10 ms", &SYM100, 8000, 10000000);
	clause_f("31k bit-banged, 2500 clocks", &BB31, 2500, 500000);
	clause_f("400k, 8000 clocks, gap 0.2 ms", &SYM400, 8000, 200000);

	clause_b7("100k minimum, look at 10 us", &SM, 10000, 1);
	clause_b7("400k minimum, look at 2.0 us", &FM, 2000, 1);
	clause_b7("400k 50%, look at 2.7 us", &SYM400, 2700, 1);
	clause_b7("400k 50%, look at 3.2 us", &SYM400, 3200, 1);
	clause_b7("400k minimum, look at 3.0 us", &FM, 3000, 0);
	clause_b7("400k minimum, look at 4.0 us", &FM, 4000, 0);

	clause_d("100k, SDA leads by 10 ns", &SYM100, 10, 400);
	clause_d("100k, SDA leads by 20 ns", &SYM100, 20, 400);
	clause_d("400k, SDA leads by 10 ns", &SYM400, 10, 400);
	clause_d("400k, SDA leads by 20 ns", &SYM400, 20, 400);
	clause_d("100k, leads 20 ns, look at 10-11.5 us", &SM, 20, 10000);	/* joined in bit 7's high phase: join_address confirms */

	clause_r("400k minimum, TC2 held 2.5 us", &FM, 2500);
	clause_r("400k 50%, TC2 held 3.0 us", &SYM400, 3000);

	clause_e("400k minimum, TC2 held 1.0 us", &FM, 1000);
	clause_e("400k minimum, TC2 held 1.5 us", &FM, 1500);
	clause_e("400k 50%, TC2 held 1.6 us", &SYM400, 1600);
	clause_e("400k 50%, TC2 held 2.0 us", &SYM400, 2000);

	printf("engine counters: wakes %u starts %u txn %u nomatch %u rd %u wr %u timeouts %u joined_late %u refused %u "
	       "wp_refused %u strays %u clock_only %u bit7_joins %u\n", hdr.wakes, hdr.starts, hdr.txn, hdr.nomatch, hdr.rd_bytes,
	       hdr.wr_bytes, hdr.timeouts, hdr.joined_late, hdr.refused, hdr.wp_refused, hdr.strays, hdr.clock_only,
	       hdr.bit7_joins);
	printf("%s\n", fails ? "SIM TEST FAILED" : "SIM TEST PASSED");
	return fails ? 1 : 0;
}
