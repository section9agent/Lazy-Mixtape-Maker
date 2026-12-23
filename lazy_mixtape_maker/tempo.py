"""Tempo maths: playback-speed curves and a time-varying time-stretcher.

A DJ doesn't force every record to one tempo for the whole night; the tempo
glides from one song to the next. To do that each song gets a *rate curve*
(playback speed as a function of source time): it enters at the tempo of the
song before it, eases back to its own natural speed, and eases towards the
tempo of the next song before the next blend starts.

`time_warp` is a WSOLA time-stretcher (pitch stays put) that follows such a curve.
"""
from __future__ import annotations


import numpy as np

WIN = 2048                 # analysis window (samples at 44.1 kHz, ~46 ms)
HOP = WIN // 2             # synthesis hop (50 % overlap, Hann windows sum to 1)
SEEK = 700                 # +-samples the next window may slide to find a good join (~16 ms)
DECIM = 4                  # the coarse search runs on a 4x decimated mono copy


# ------------------------------------------------------------------ the rate curve
class RateCurve:
    """Piecewise-linear playback speed over source time. speed 1.1 = 10 % faster. (Never changed once it's made:
    the same one is shared by everything that asks for the same song at the same speeds.)"""

    def __init__(self, src_points, rates):
        s = np.asarray(src_points, dtype=np.float64)
        r = np.asarray(rates, dtype=np.float64)
        if len(s) < 2 or len(s) != len(r):
            raise ValueError("need at least two knots")
        keep = np.concatenate([[True], np.diff(s) > 1e-9])   # drop zero-length segments
        self.s, self.r = s[keep], np.clip(r[keep], 0.25, 4.0)
        if len(self.s) < 2:
            self.s = np.array([s[0], s[0] + 1e-6])
            self.r = np.array([r[0], r[0]])
        ds = np.diff(self.s)
        r0, r1 = self.r[:-1], self.r[1:]
        with np.errstate(divide="ignore", invalid="ignore"):
            seg = np.where(np.abs(r1 - r0) < 1e-9, ds / r0, ds * np.log(r1 / r0) / (r1 - r0))
        self.cum = np.concatenate([[0.0], np.cumsum(seg)])    # mix seconds at each knot
        self.slope = (r1 - r0) / ds                           # how fast the speed changes in each stretch

    @property
    def total(self) -> float:
        """Mix seconds taken by the whole curve."""
        return float(self.cum[-1])

    def rate_at(self, s):
        return np.interp(s, self.s, self.r)

    def mix_time(self, s):
        """Mix time (seconds from the curve's start) at which source time `s` plays."""
        s = np.asarray(s, dtype=np.float64)
        sc = np.clip(s, self.s[0], self.s[-1])
        i = np.clip(np.searchsorted(self.s, sc, side="right") - 1, 0, len(self.s) - 2)
        s0, r0, r1 = self.s[i], self.r[i], self.r[i + 1]
        ds = self.s[i + 1] - s0
        b = (r1 - r0) / ds
        x = sc - s0
        with np.errstate(divide="ignore", invalid="ignore"):
            part = np.where(np.abs(b) < 1e-12, x / r0, np.log1p(b * x / r0) / b)
        u = self.cum[i] + part
        # beyond the ends the speed is constant
        u = np.where(s < self.s[0], (s - self.s[0]) / self.r[0], u)
        u = np.where(s > self.s[-1], self.cum[-1] + (s - self.s[-1]) / self.r[-1], u)
        return u

    def src_time(self, u):
        """The source time playing at mix time `u` (the exact inverse of mix_time)."""
        u = np.asarray(u, dtype=np.float64)
        i = np.clip(np.searchsorted(self.cum, u, side="right") - 1, 0, len(self.s) - 2)
        b, r0, du = self.slope[i], self.r[i], u - self.cum[i]
        steady = np.abs(b) < 1e-12
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            out = self.s[i] + np.where(steady, r0 * du, r0 * np.expm1(b * du) / np.where(steady, 1.0, b))
        # beyond the ends the speed is constant
        out = np.where(u < 0, self.s[0] + u * self.r[0], out)
        return np.where(u > self.cum[-1], self.s[-1] + (u - self.cum[-1]) * self.r[-1], out)


def build_curve(src_start: float, src_end: float, r_in: float, r_body: float, r_out: float,
                hold_in: float, hold_out: float, ramp: float) -> RateCurve:
    """The speed profile of one song.

    r_in / r_out : speed while it overlaps the previous / next song
    r_body       : speed in between
    hold_in/out  : source seconds spent at r_in / r_out (the length of the overlap; 0 = none)
    ramp         : source seconds the speed takes to glide between r_in/r_out and r_body
    """
    L = max(1e-3, src_end - src_start)
    hold_in = max(0.0, min(hold_in, 0.8 * L)) if abs(r_in - r_body) > 1e-6 or hold_in > 0 else 0.0
    hold_out = max(0.0, min(hold_out, 0.8 * L - hold_in))
    head = r_in if hold_in > 0 else r_body
    tail = r_out if hold_out > 0 else r_body
    s1 = src_start + hold_in
    s4 = src_end - hold_out
    avail = max(0.0, s4 - s1)
    need_in = ramp if abs(head - r_body) > 1e-6 else 0.0
    need_out = ramp if abs(tail - r_body) > 1e-6 else 0.0
    tot = need_in + need_out
    if tot > 0.9 * avail:                      # not enough room: shrink both glides
        k = 0.9 * avail / tot if tot > 0 else 0.0
        need_in, need_out = need_in * k, need_out * k
    s2, s3 = s1 + need_in, s4 - need_out
    pts = [(src_start, head), (s1, head), (s2, r_body), (s3, r_body), (s4, tail), (src_end, tail)]
    return RateCurve([p[0] for p in pts], [p[1] for p in pts])


# --------------------------------------------------------------- the time-stretcher
def _hann(n: int) -> np.ndarray:
    return (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)


_RISE, _FALL = _hann(WIN)[:HOP], _hann(WIN)[HOP:]


class Rolling:
    """Audio that's made in order, a chunk at a time, of which only the last bit is kept. get(a, b) gives samples
    a..b: any that have been made and not dropped yet, or that come next."""

    channels = 2

    def __init__(self, first: int = 0):
        self.done = first                                  # made up to here
        self._parts: list[tuple[int, np.ndarray]] = []

    def _more(self) -> np.ndarray:
        """The next chunk (channels, n), from self.done on."""
        raise NotImplementedError

    def get(self, a: int, b: int) -> np.ndarray:
        while self.done < b:
            y = self._more()
            self._parts.append((self.done, y))
            self.done += y.shape[1]
        out = np.empty((self.channels, b - a), np.float32)
        for at, y in self._parts:
            lo, hi = max(a, at), min(b, at + y.shape[1])
            if hi > lo:
                out[:, lo - a:hi - a] = y[:, lo - at:hi - at]
        return out

    def drop(self, before: int) -> None:
        """Nothing before this sample will be asked for any more."""
        self._parts = [p for p in self._parts if p[0] + p[1].shape[1] > before]


class Stretcher(Rolling):
    """Stretches / compresses a recording without changing its pitch, a few seconds of it at a time.

    source.fetch(lo, hi) -> (channels, hi - lo) float32: its samples lo..hi, silence where there are none (lo only
    ever goes up). tau(u) -> the position in the source (in samples, may be fractional) that should be playing at
    output sample `u` (vectorised). The output runs from sample `first` (a multiple of HOP) to `last`.

    anchors: output sample positions (the beats) where timing must be exact. The two windows covering such a
    position are placed exactly where the speed curve says instead of being nudged, so every kick lands on the grid
    to the sample; the small join glitch that causes is hidden under the kick itself. (It also means that where the
    windows go only depends on the beat before: starting anywhere gives the very same sound a beat later.)

    guide: when given, only the first `guide` channels decide where the windows go; the others simply follow.
    minus: another source, read in step with the first and taken away from it (a song without its singer).

    WSOLA: windows of the input are overlap-added at a fixed hop; each window is allowed to slide a little so its
    start continues the waveform of the one before (that keeps bass notes and drum hits in phase, so there is no
    'phasiness')."""

    CHUNK = 256                                            # windows at a time (6 seconds)

    def __init__(self, source, tau, last: int, anchors=None, first: int = 0, guide: int | None = None, minus=None,
                 channels: int = 2):
        super().__init__(first)
        self.source, self.tau, self.guide, self.minus, self.channels = source, tau, guide, minus, channels
        self.k0 = self.k = first // HOP                    # the next window
        self.end = max(self.k0 + 2, -(-last // HOP) + 1)   # one past the last window
        self.at: list[int] = []                            # where each window (from k0 on) was taken from
        self._half = None                                  # the falling half of the last window
        k = np.floor(np.asarray([] if anchors is None else anchors, dtype=np.float64) / HOP).astype(np.int64)
        self._fixed = np.unique(np.concatenate([k, k + 1]))

    def _wanted(self, k0: int, k1: int) -> np.ndarray:
        """Where the speed curve says windows k0..k1 start in the source."""
        centres = np.arange(k0, k1, dtype=np.float64) * HOP
        return np.round(np.asarray(self.tau(centres), dtype=np.float64)).astype(np.int64) - WIN // 2

    def _more(self) -> np.ndarray:
        k0, k1 = self.k, max(self.k + 2, min(self.k + self.CHUNK, self.end))
        first = k0 == self.k0
        a = self._wanted(k0 if first else k0 - 1, k1)
        D = DECIM
        lo = (int(a.min()) - SEEK - 2 * D - 8) // D * D    # everything a window placed near there can look at
        hi = int(a.max()) + 2 * WIN + SEEK + 2 * D + 8
        if not first:
            a = a[1:]
        x = self.source.fetch(lo, hi)
        mono = (x[:self.guide] if self.guide else x).mean(axis=0)
        nd = len(mono) // D
        mono_d = mono[: nd * D].reshape(nd, D).mean(axis=1)
        if self.minus is not None:
            x = x - self.minus.fetch(lo, hi)
        fixed = np.zeros(k1 - k0, dtype=bool)
        i, j = np.searchsorted(self._fixed, (k0, k1))
        fixed[self._fixed[i:j] - k0] = True
        prev = None if first else self.at[-1] - lo
        at = _place(a - lo, fixed, prev, mono, mono_d)
        self.at += [p + lo for p in at]
        out = self._add(x, at, None if first else self._half)
        self.k, self._half = k1, out[:, -HOP:].copy()
        return out[:, HOP if first else 0:-HOP]

    @staticmethod
    def _add(x: np.ndarray, at, half) -> np.ndarray:
        """Overlap-add the windows of x at these places: (channels, (len(at) + 1) * HOP) samples, the first HOP of
        which need the falling half of the window before (`half`), and the last HOP the rising half of the next."""
        out = np.empty((x.shape[0], (len(at) + 1) * HOP), np.float32)
        out[:, :HOP] = 0.0 if half is None else half
        o = 0
        for p in at:
            out[:, o:o + HOP] += x[:, p:p + HOP] * _RISE
            o += HOP
            np.multiply(x[:, p + HOP:p + WIN], _FALL, out=out[:, o:o + HOP])
        return out

    def follow(self, source, a: int, b: int) -> np.ndarray:
        """Samples a..b of another recording of the same thing (one of the song's stems), stretched in perfect step
        with this one: its windows are taken from the very same places. (This one must have got that far.)"""
        k0, k1 = max(self.k0, a // HOP), -(-b // HOP) + 1  # the windows that reach into a..b
        out = None
        half = None
        for c0 in range(k0, k1, self.CHUNK):
            at = self.at[c0 - self.k0:min(k1, c0 + self.CHUNK) - self.k0]
            lo = min(at) // DECIM * DECIM
            y = self._add(source.fetch(lo, max(at) + WIN), [p - lo for p in at], half)
            half = y[:, -HOP:].copy()
            if out is None:
                out = np.empty((y.shape[0], b - a), np.float32)
            at0 = (c0 - 1) * HOP                           # (the output sample y starts at)
            u0, u1 = max(a, at0), min(b, at0 + len(at) * HOP)
            if u1 > u0:
                out[:, u0 - a:u1 - a] = y[:, u0 - at0:u1 - at0]
        return out


def _place(a, fixed, prev, mono, mono_d) -> list[int]:
    """Where each window really goes: a[k] when that's fixed, else within SEEK of it, wherever it best continues the
    waveform of the window before (`prev`: where that one was)."""
    D, seek_d, hd = DECIM, SEEK // DECIM, HOP // DECIM
    out = []
    p = prev
    for ak, fix in zip(a.tolist(), fixed.tolist()):
        if p is None or fix:
            p = ak
        else:
            nat = p + HOP
            if abs(nat - ak) <= 1:                         # speed is 1.0 here: just keep playing
                p = nat
            else:
                tmpl = mono_d[(nat // D): (nat // D) + hd]
                c0 = ak // D - seek_d
                cand = mono_d[c0: c0 + 2 * seek_d + hd]
                num = np.correlate(cand, tmpl, mode="valid")
                en = np.concatenate([[0.0], np.cumsum(cand * cand)])
                den = np.sqrt(np.maximum(en[hd:hd + len(num)] - en[:len(num)], 1e-9))
                sc = num / den
                best = float(sc.max())
                ok = np.nonzero(sc >= best - 0.06 * abs(best) - 1e-9)[0]
                j = int(ok[np.argmin(np.abs(ok - seek_d))])          # nearest to where the curve says
                lo = (c0 + j) * D - D                                # refine at full resolution
                seg = mono[lo: lo + HOP + 2 * D]
                num2 = np.correlate(seg, mono[nat: nat + HOP], mode="valid")
                en2 = np.concatenate([[0.0], np.cumsum(seg * seg)])
                den2 = np.sqrt(np.maximum(en2[HOP:HOP + len(num2)] - en2[:len(num2)], 1e-9))
                p = lo + int(np.argmax(num2 / den2))
        out.append(p)
    return out


class Samples:
    """An array as a source for the Stretcher."""

    def __init__(self, x: np.ndarray):
        self.x = x

    def fetch(self, lo: int, hi: int) -> np.ndarray:
        n = self.x.shape[1]
        a, b = max(0, min(lo, n)), max(0, min(hi, n))
        if a == lo and b == hi:
            return self.x[:, a:b]
        out = np.zeros((self.x.shape[0], hi - lo), np.float32)
        out[:, a - lo:b - lo] = self.x[:, a:b]
        return out


def time_warp(x: np.ndarray, tau, n_out: int, anchors=None, guide: int | None = None) -> np.ndarray:
    """Stretch/compress the whole of `x` (channels, samples) in one go: see Stretcher. Returns (channels, n_out)."""
    x = np.asarray(x, dtype=np.float32)
    return Stretcher(Samples(x), tau, n_out, anchors, guide=guide, channels=x.shape[0]).get(0, n_out)
