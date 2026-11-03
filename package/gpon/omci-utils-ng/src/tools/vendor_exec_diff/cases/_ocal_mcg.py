# SPDX-License-Identifier: GPL-2.0-only
"""cases/_ocal_mcg.py - a FAKE LASER for ocal's MPD characterisation (ocalmcg / ocalltg), W845. Helper module (no
register()): cases/ocal.py imports it to build the fixtures of MCG_CASES.

The vendor engine (@0x408118, + its fit @0x4028c0) sets bias / modulation currents and reads back the currents and the
MPD levels; under the fakedev a read answers from a fixture file, never from what was set. So the fixtures must already
hold the answers a laser WOULD give to the currents the engine is going to set — which depends on the engine's own
arithmetic (the sweep length follows the first fit). This module therefore carries a single-precision MODEL of the
engine (W845 decode, step by step in the vendor's operand order) driving a fake laser, and records every read in order:
those reads ARE the .seq fixtures. The model is not trusted: cases/ocal.py checks that the VENDOR reaches the outcome the
model predicted (the errorcode and, on success, the reply; on a refusal its text in the stdout) — a fixture that missed
its path is a BROKEN PROBE, never a pass — and then compares OUR daemon with the vendor on every axis.

Fake laser: a level is z + resp(I) (P0: I = the bias read back; P1: I = bias + modulation read back), resp(I) =
k*(I - ith) - q*(I - ith)^2 above ith, else 0 (or a case's own function); the zero measurement answers z + noise[k]."""
import math, struct


def f32(x):
    try:
        return struct.unpack(">f", struct.pack(">f", x))[0]
    except OverflowError:
        return math.copysign(float("inf"), x)


def _add(a, b): return f32(a + b)
def _sub(a, b): return f32(a - b)
def _mul(a, b): return f32(a * b)


def _div(a, b):
    if b == 0.0:
        if a == 0.0 or a != a:
            return float("nan")
        return math.copysign(float("inf"), a) * math.copysign(1.0, b)
    return f32(a / b)


def _floor(d):               # libm floor on a double: inf / nan pass through
    return d if (d != d or d in (float("inf"), float("-inf"))) else float(math.floor(d))


def _fixs(d):                 # __fixsfsi / __fixdfsi: truncation, saturating
    if d != d or d >= 2147483647.0:
        return 2147483647
    if d <= -2147483648.0:
        return -2147483648
    return int(d)


def _fixu16(f):               # (u16)__fixunssfsi (libgcc soft-fp): below 1 (negative too) 0, >= 2^32 all ones
    if f != f or f >= 4294967296.0:
        return 0xffff
    return 0 if f < 1.0 else int(f) & 0xffff


class Laser:
    def __init__(self, ith=10.0, k=80.0, q=0.0, z0=50, z1=60, noise=(-2, 1, 3, -1, 0, 2, -3, 1, 0, -1),
                 bias0=0x0A00, mod0=0x0500, p0=None, p1=None, zero=None, rb=None):
        self.ith, self.k, self.q, self.z0, self.z1, self.noise = ith, k, q, z0, z1, list(noise)
        self.p0f, self.p1f, self.zero = p0, p1, zero    # optional overrides: level(I) / zero sample(k) -> (p0, p1)
        self.rb = rb                                    # optional: the bias codeword read back for the one set
        self.bias, self.mod, self.mode, self.zi = bias0, mod0, 31, 0
        self.bias0, self.mod0 = bias0, mod0
        self.reads = {"4002d014": [], "4002d015": [], "c00cd029": []}
        self.stage = "sweep"          # the stage the model reached (fit1 / fit2 / line / parabola): names a refusal

    def resp(self, i):
        d = i - self.ith
        return 0.0 if d <= 0 else self.k * d - self.q * d * d

    def rd_bias(self):
        v = self.rb(self.bias) & 0xffff if self.rb else self.bias
        self.reads["4002d014"].append(v)
        return v

    def rd_mod(self):
        self.reads["4002d015"].append(self.mod)
        return self.mod

    def rd_level(self):
        if self.mode == 31:
            if self.zero:
                p0, p1 = self.zero(self.zi)
            else:
                n = self.noise[self.zi % len(self.noise)]
                p0, p1 = self.z0 + n, self.z1 - n
            self.zi += 1
        elif self.mode == 0:
            i = self.bias / 256.0
            p0 = self.p0f(i) if self.p0f else int(round(self.z0 + self.resp(i)))
            p1 = 0
        else:
            i = (self.bias + self.mod) / 256.0
            p0 = 0
            p1 = self.p1f(i) if self.p1f else int(round(self.z1 + self.resp(i)))
        p0 = max(-32768, min(32767, p0)); p1 = max(-32768, min(32767, p1))
        self.reads["c00cd029"].append((p0, p1))
        return p0, p1

    def seq_files(self):
        return {"ior/4002d014.seq": b"".join(struct.pack(">H", v) for v in self.reads["4002d014"]),
                "ior/4002d015.seq": b"".join(struct.pack(">H", v) for v in self.reads["4002d015"]),
                "ior/c00cd029.seq": b"".join(struct.pack(">hh", a, b) + bytes(8) for a, b in self.reads["c00cd029"])}


def _absent(v):
    return ((v + 32767) & 0xffff) >= 65534 or v == -32700


def fit(x, y):
    """@0x4028c0: ('ok', x0, slope, a) or ('err', text)"""
    n = len(x)
    if n < 2:
        return ("err", "too few points\n")
    s4 = sy = s3 = sx = s2 = sxy = sx2y = 0.0
    for xi, yi in zip(x, y):
        x2 = _mul(xi, xi)
        sx = _add(sx, xi); s2 = _add(s2, x2); s3 = _add(s3, _mul(x2, xi)); s4 = _add(s4, _mul(x2, x2))
        sy = _add(sy, yi); sxy = _add(sxy, _mul(yi, xi)); sx2y = _add(sx2y, _mul(yi, x2))
    fn = f32(n)
    mx, mx2, my = _div(sx, fn), _div(s2, fn), _div(sy, fn)
    var = _sub(mx2, _mul(mx, mx))
    c12 = _sub(_div(s3, fn), _mul(mx, mx2))
    cxy = _sub(_div(sxy, fn), _mul(my, mx))
    num = _sub(_mul(_sub(_div(sx2y, fn), _mul(my, mx2)), var), _mul(cxy, c12))
    c22 = _mul(_sub(_div(s4, fn), _mul(mx2, mx2)), var)
    a = _div(num, _sub(c22, _mul(c12, c12)))
    if a > 0:
        a = 0.0
    b = _div(_sub(cxy, _mul(a, c12)), var)
    if b <= 0:
        return ("err", "no or negative gradient\n")
    c = _sub(_sub(my, _mul(b, mx)), _mul(a, mx2))
    if c > 0:
        return ("err", "negative zero-point\n")
    b2, fac = _mul(b, b), _mul(_mul(a, 4.0), c)
    if b2 < fac:
        return ("err", "no zero crossing\n")
    if fac * 65536.0 < b2:
        return ("ok", _div(-c, b), b, a)
    sq = f32(math.pow(_sub(b2, fac), 0.5))
    return ("ok", _div(_mul(_sub(sq, b), 0.5), a), sq, a)


_RANGE_KEYS = (("Ibias_Max", 3603), ("Imod_Max", 3606), ("IbiasImod_Max", 3610))


def run(L, zmeas, csc, csf, cmax, ranges=(40.0, 40.0, 70.0), goi=(512, 256)):
    """the engine @0x408118 past its prologue and open loop, on fake laser L. Returns ('ok', outputs),
    ('err', text) — a refusal the vendor reports as -1 — or ('fix', text): a level the vendor treats as absent, which it
    reports as SUCCESS with unwritten outputs (ours: -1, #FAITHFUL-FIX(ocal mcg level-not-found code))."""
    FN = "ocal_mpd_characteristic_get"
    L.rd_bias(); L.rd_mod()
    if zmeas < 2:
        zmeas = 2
    L.mode = 31
    s0 = s1 = sq = 0.0
    for _ in range(zmeas):
        p0, p1 = L.rd_level()
        if _absent(p0) or p0 == 32700:
            return ("fix", "%s: Zero level (P0) not found!" % FN)
        s0 = _add(s0, f32(p0)); sq = _add(sq, f32(p0 * p0))
        if _absent(p1) or p1 == 32700:
            return ("fix", "%s: Zero level (P1) not found!" % FN)
        s1 = _add(s1, f32(p1))
    N = f32(zmeas)
    sigma = f32(math.pow(_div(_sub(sq, _div(_mul(s0, s0), N)), f32(zmeas - 1)), 0.5))
    m0, m1 = _div(s0, N), _div(s1, N)
    for (key, line), v in zip(_RANGE_KEYS, ranges):       # a missing goi_defaults option: ":<line> Can't read ranges.<key>"
        if v is None:
            return ("err", "%s:%d Can't read ranges.%s\n" % (FN, line, key))
    ib_max, im_max, ibim_max = (f32(v) for v in ranges)
    ibmin, immin = _mul(f32(goi[0]), 0.00390625), _mul(f32(goi[1]), 0.00390625)
    top = cmax if cmax < ibim_max else ibim_max
    n = _fixs(_floor(_div(_sub(top, ibmin), csc)) + 1.0)
    if ((n << 2) & 0xffffffff) >= 0x10000000:
        return ("err", "No memory for points\n")
    limit = _sub(ib_max, immin)
    rising = False
    x1, y1 = [], []
    i = 0
    while i != n:
        I = _add(ibmin, _mul(f32(i), csc))
        if _sub(I, limit) > im_max:
            break
        if I < _add(limit, immin):
            L.bias = _fixu16(_mul(I, 256.0)); L.mode = 0
            cur = _mul(f32(L.rd_bias()), 0.00390625)
            p0, _ = L.rd_level()
            if _absent(p0):
                return ("fix", "%s: P0 level not found!\n" % FN)
            if p0 == 32700:
                break
            delta = _fixs(_sub(f32(p0), m0))
        else:
            ib = _mul(f32(L.rd_bias()), 0.00390625)
            L.mod = _fixu16(_mul(_sub(I, ib), 256.0)); L.mode = 1
            cur = _add(ib, _mul(f32(L.rd_mod()), 0.00390625))
            _, p1 = L.rd_level()
            if _absent(p1):
                return ("fix", "%s: P1 level not found!\n" % FN)
            if p1 == 32700:
                break
            delta = _fixs(_sub(f32(p1), m1))
        if not rising and f32(delta) > _mul(sigma, 6.0):
            limit = _add(I, csc); rising = True
        x1.append(cur); y1.append(f32(delta)); i += 1
    cnt = i
    if not rising:
        return ("err", "No significant increase of MPD current seen\n")
    L.stage = "fit1"
    r = fit([v for v in x1 if v > limit], [y1[j] for j, v in enumerate(x1) if v > limit])
    if r[0] != "ok":
        return r
    x0 = r[1]
    hi = _add(x0, 4.0); hi = hi if hi < ib_max else ib_max
    lo = _sub(x0, 1.0); lo = lo if lo > ibmin else ibmin
    n2 = _fixs(float(cnt) + _floor(_div(_sub(hi, lo), csf)))
    if ((n2 << 2) & 0xffffffff) >= 0x10000000:
        return ("err", "No memory for new points\n")
    L.mode = 0
    while i < n2:
        l2 = _sub(x0, 1.0); l2 = l2 if l2 > ibmin else ibmin
        I = _add(l2, _mul(f32(i - cnt), csf))
        L.bias = _fixu16(_mul(I, 256.0))
        cur = _mul(f32(L.rd_bias()), 0.00390625)
        p0, _ = L.rd_level()
        if _absent(p0) or p0 == 32700:
            return ("fix", "%s: Zero level (P0) not found!\n" % FN)
        x1.append(cur); y1.append(f32(_fixs(_sub(f32(p0), m0)))); i += 1
    L.stage = "fit2"
    r = fit([v for v in x1 if v > x0], [y1[j] for j, v in enumerate(x1) if v > x0])
    if r[0] != "ok":
        return r
    x0, slope = r[1], r[2]
    L.stage = "line"
    sel = [(v, y1[j]) for j, v in enumerate(x1) if v > _add(_div(_mul(sigma, 6.0), slope), x0) and v <= _add(x0, 4.0)]
    if len(sel) < 2:
        return ("err", "too few points\n")
    sx = sxx = sy = sxy = 0.0
    for xv, yv in sel:
        sx = _add(sx, xv); sxx = _add(sxx, _mul(xv, xv)); sy = _add(sy, yv); sxy = _add(sxy, _mul(yv, xv))
    fn = f32(len(sel))
    mx, my, mxy = _div(sx, fn), _div(sy, fn), _div(sxy, fn)
    slope = _div(_sub(mxy, _mul(my, mx)), _sub(_div(sxx, fn), _mul(mx, mx)))
    if slope <= 0:
        return ("err", "no or negative gradient\n")
    c = _sub(my, _mul(slope, mx))
    if c > 0:
        return ("err", "negative zero-point\n")
    x0 = _div(-c, slope)
    L.stage = "parabola"
    sel = [(v, y1[j]) for j, v in enumerate(x1) if v > _add(_div(_mul(sigma, 6.0), slope), x0)]
    if x0 < 0:
        return ("err", "negative zero-point\n")
    if len(sel) < 2:
        return ("err", "too few points\n")
    S = [0.0] * 7
    for xv, yv in sel:
        x2 = _mul(xv, xv)
        S[0] = _add(S[0], xv); S[1] = _add(S[1], x2); S[2] = _add(S[2], _mul(x2, xv)); S[3] = _add(S[3], _mul(x2, x2))
        S[4] = _add(S[4], yv); S[5] = _add(S[5], _mul(yv, xv)); S[6] = _add(S[6], _mul(yv, x2))
    fn = f32(len(sel))
    mx, mx2 = _div(S[0], fn), _div(S[1], fn)
    d1 = _sub(mx2, _mul(_sub(_add(mx, mx), x0), x0))
    d2 = _sub(_div(S[2], fn), _mul(_add(mx2, _mul(_sub(mx, x0), x0)), x0))
    myx0 = _mul(_div(S[4], fn), x0)
    e1 = _sub(_div(S[5], fn), myx0)
    e2 = _sub(_div(S[6], fn), _mul(myx0, x0))
    num = _sub(_mul(e2, d1), _mul(e1, d2))
    den = _sub(_mul(_sub(_div(S[3], fn), _mul(_mul(_sub(_add(mx2, mx2), _mul(x0, x0)), x0), x0)), d1), _mul(d2, d2))
    curv = _div(num, den)
    if curv > 0:
        curv = 0.0
    s2 = _div(_sub(e1, _mul(curv, d2)), d1)
    if s2 <= 0:
        return ("err", "no or negative gradient\n")
    if curv < 0:
        se = f32(math.pow(_add(_mul(s2, s2), _mul(_mul(_mul(curv, 4.0), x0), _add(_mul(curv, x0), s2))), 0.5))
    else:
        se = s2
    return ("ok", {"ith": x0, "se": se, "curvature": curv, "ibias_min": ibmin, "ibias_max": ib_max, "imod_min": immin,
                   "imod_max": im_max, "i_max": ibim_max, "zero_p0": _fixs(m0), "zero_p1": _fixs(m1)})


def reply(out):
    """the vendor's ocalmcg reply on success (wrapper @0x4032d8: '%f' x8 + '%hd' x2)."""
    return ("errorcode=0 ith=%f se=%f curvature=%f ibias_min=%f ibias_max=%f imod_min=%f imod_max=%f i_max=%f "
            "zero_p0=%d zero_p1=%d \n" % (out["ith"], out["se"], out["curvature"], out["ibias_min"], out["ibias_max"],
                                           out["imod_min"], out["imod_max"], out["i_max"],
                                           out["zero_p0"], out["zero_p1"])).encode()
