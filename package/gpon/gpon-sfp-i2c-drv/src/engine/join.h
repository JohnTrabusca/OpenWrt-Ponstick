/* SPDX-License-Identifier: GPL-2.0 */
/*
 * The LATE-JOIN decision of sfp_i2c_sw, as a pure function (no I/O) so the kernel module and the host test (join_test.c)
 * run the same code.
 *
 * Linux reaches the SDA interrupt microseconds after the START, the firmware within nanoseconds. Measured 2026-10-07 on
 * the live unit: a cold entry lands in the START's low phase or in bit 7 — never later in the quiet case. The address
 * byte is therefore matched by ALIGNMENT against the only bytes we answer, 0xA0-0xA3 = 1 0 1 0 0 0 a b, preceded by the
 * START phase (SDA low, SCL high). JP[] is that pattern; alignment s says "the first symbol seen is JP[s]".
 *
 * POLICY (join_test.c enumerates every address byte x every entry point x every policy): own alignments
 *   s = 0  entry in a high phase with SDA low  — taken as the START phase
 *   s = 1  entry in a high phase with SDA high (bit 7 of 1 0 1 0 ...), or in a low phase (before bit 7's rising edge).
 *          The high-phase form is reached only with an SDA fall of our line pending (sfp_i2c_tc.c SFP-TC-OWN, W1239): without
 *          one, both lines high is an idle bus; before W1239 a wake always read it so and slept, so the late join ended half a
 *          bit earlier than this policy allows (W1237 §2.3 B)
 * An alignment is accepted only when it is the one own candidate left AND no LATER alignment t = 2..8 still fits — a late
 * entry into an address byte nobody acknowledges reads 1 in its ACK slot and is followed by a STOP, so a late alignment that
 * predicts more symbols than were seen is out. Wider policies (s up to 3) recover later entries but answer probes of more
 * foreign addresses; this one answers probes of 0x28/0x68 only, and only when the probe itself was entered late.
 * ⚠ THE SAFETY MODEL IS A DEDICATED BUS: our own missed transactions end in a NAK + STOP, so no data phase exists to be
 * misread. A host that shares the SFP bus with OTHER devices (non-standard — every SFP is 0x50/0x51, so cages cannot share)
 * exposes any late entry, even s = 0, to misreading their data phases. The firmware, never late, has no such exposure.
 */
#ifndef SFP_I2C_SW_JOIN_H
#define SFP_I2C_SW_JOIN_H

#define JOIN_WILD	2
#define JOIN_MORE	(-1)	/* feed another symbol */
#define JOIN_NOMATCH	(-4)
#define JOIN_AMBIG	(-5)

#ifndef JOIN_CONST
#define JOIN_CONST const
#endif
static JOIN_CONST unsigned char JP[9] = { 0, 1, 0, 1, 0, 0, 0, JOIN_WILD, JOIN_WILD };

struct join {
	unsigned char obs[10];
	unsigned int n, own, late;	/* own / late: bitmasks of alignments still consistent */
};

/* entry_high: entry inside a high phase (sym = its SDA level); otherwise a low phase (sym ignored) */
static inline void join_init(struct join *j, int entry_high, int sym)
{
	j->n = 0;
	if (entry_high) {
		j->obs[j->n++] = sym;
		j->own = sym ? 1u << 1 : 1u << 0;
	} else {
		j->own = 1u << 1;
	}
	j->late = 0x1FCu;			/* t = 2..8 */
}

static inline int join_fits(unsigned int s, const unsigned char *obs, unsigned int n, int late)
{
	unsigned int i, len = 9 - s + (late ? 1 : 0);

	if (n > len)
		return 0;
	for (i = 0; i < n; i++) {
		unsigned char e = (s + i < 9) ? JP[s + i] : 1;	/* late: the unanswered ACK slot reads 1 */

		if (e != JOIN_WILD && e != obs[i])
			return 0;
	}
	return 1;
}

/* after join_init and after each fed symbol: the address byte, JOIN_MORE, or a refusal */
static inline int join_decide(struct join *j)
{
	unsigned int s, done = 0, i;
	int a = 0;

	for (s = 0; s <= 8; s++) {
		if ((j->own & (1u << s)) && !join_fits(s, j->obs, j->n, 0))
			j->own &= ~(1u << s);
		if ((j->late & (1u << s)) && !join_fits(s, j->obs, j->n, 1))
			j->late &= ~(1u << s);
		if ((j->own & (1u << s)) && s + j->n == 9)
			done |= 1u << s;
	}
	if (!j->own)
		return JOIN_NOMATCH;
	if (!done)
		return j->n >= 9 ? JOIN_AMBIG : JOIN_MORE;
	if (j->own != done || j->late)
		return JOIN_AMBIG;
	s = __builtin_ctz(done);
	for (i = 1; i <= 8; i++)
		a = (a << 1) | (i < s ? JP[i] : j->obs[i - s]);
	return a;
}

static inline int join_feed(struct join *j, int sym)
{
	j->obs[j->n++] = sym;
	return join_decide(j);
}

#endif
