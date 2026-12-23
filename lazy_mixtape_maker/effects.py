"""DJ effects: echo, delay, reverb, filter, flange, backspin, cut (crossfader chop), stutter (beat repeat).

Every effect is described by a small dict-like spec (see plan.Effect) so the AI
mixer and the editor use exactly the same thing. Times are relative to the
track being processed, so effects follow a song when the order changes."""
from __future__ import annotations

import math

import numpy as np

from . import dsp

TAIL_SECONDS = 6.0  # room reserved after each track for echo / reverb tails

EFFECT_TYPES = {
    "echo": {"label": "Echo", "send": True,
             "defaults": {"beats": 0.5, "feedback": 0.45, "level": 0.6, "damp_hz": 5000.0}},
    "delay": {"label": "Delay (ping-pong)", "send": True,
              "defaults": {"beats": 0.75, "feedback": 0.5, "level": 0.5, "damp_hz": 7000.0}},
    "reverb": {"label": "Reverb", "send": True,
               "defaults": {"decay": 2.4, "level": 0.35, "damp_hz": 6500.0}},
    "filter": {"label": "Filter sweep", "send": False,
               "defaults": {"mode": "lowpass", "start_hz": 18000.0, "end_hz": 350.0, "q": 1.2}},
    "flange": {"label": "Flanger", "send": False,
               "defaults": {"rate_hz": 0.35, "depth_ms": 3.5, "base_ms": 0.6}},
    "backspin": {"label": "Backspin", "send": False, "defaults": {"speed": 2.2}},
    "cut": {"label": "Cut (crossfader chop)", "send": False,
            "defaults": {"mode": "gate", "division": 0.5, "duty": 0.5, "floor": 0.0}},
    "stutter": {"label": "Stutter (beat repeat)", "send": False,
                "defaults": {"beats": 0.5, "roll": "yes", "level": 1.0}},
    "tape_stop": {"label": "Tape stop (power down)", "send": False, "defaults": {"curve": 1.6}},
    "bitcrush": {"label": "Bitcrusher (lo-fi)", "send": False,
                 "defaults": {"bits": 6.0, "rate_hz": 6000.0, "mix": 1.0}},
    "phaser": {"label": "Phaser", "send": False,
               "defaults": {"rate_hz": 0.4, "depth": 0.85, "feedback": 0.55, "stages": 6.0}},
    "reverse": {"label": "Reverse", "send": False, "defaults": {"level": 1.0}},
    "telephone": {"label": "Telephone / radio", "send": False,
                  "defaults": {"low_hz": 450.0, "high_hz": 3000.0, "drive": 2.5}},
    "autopan": {"label": "Auto-pan", "send": False, "defaults": {"beats": 1.0, "depth": 0.9}},
    "noise_riser": {"label": "Noise riser (whoosh)", "send": True,
                    "defaults": {"level": 0.25, "start_hz": 300.0, "end_hz": 9000.0}},
}
# the fixed choices of text parameters (the editor shows them as drop-downs)
CHOICES = {
    "filter": {"mode": ["lowpass", "highpass"]},
    "cut": {"mode": ["gate", "bass_kill", "highs_kill"]},
    "stutter": {"roll": ["yes", "no"]},
}
# effects that stop the song: everything after them is silent
STOPPERS = ("backspin", "tape_stop")


def default_params(kind: str) -> dict:
    return dict(EFFECT_TYPES[kind]["defaults"])


def _lowpass(x: np.ndarray, hz: float, sr: int) -> np.ndarray:
    hz = min(hz, sr * 0.45)
    sos = dsp.butter(2, hz, "low", fs=sr, output="sos")
    return dsp.sosfilt(sos, x, axis=-1)


# ---------------------------------------------------------------- send effects
def _repeats(sr, bpm, p):
    """(samples between the repeats of an echo, how much quieter each is, how many there are)"""
    fb = float(np.clip(p["feedback"], 0.05, 0.92))
    return max(1, int(round(p["beats"] * 60.0 / bpm * sr))), fb, \
        int(min(16, max(2, math.ceil(math.log(0.03) / math.log(fb)))))


def fx_echo(x, sr, bpm, p):
    D, fb, K = _repeats(sr, bpm, p)
    xl = _lowpass(x, p["damp_hz"], sr)
    n = x.shape[1]
    wet = np.zeros((2, n + K * D), dtype=np.float32)
    for k in range(1, K + 1):
        wet[:, k * D:k * D + n] += xl * (fb ** (k - 1))
    return wet * p["level"]


def fx_delay(x, sr, bpm, p):
    D, fb, K = _repeats(sr, bpm, p)
    m = _lowpass(x.mean(axis=0, keepdims=True), p["damp_hz"], sr)[0]
    n = x.shape[1]
    wet = np.zeros((2, n + K * D), dtype=np.float32)
    for k in range(1, K + 1):
        wet[(k - 1) % 2, k * D:k * D + n] += m * (fb ** (k - 1))
    return wet * p["level"]


_IR_CACHE: dict = {}


def _impulse(decay: float, damp_hz: float, sr: int) -> np.ndarray:
    key = (round(decay, 2), round(damp_hz), sr)
    if key not in _IR_CACHE:
        while len(_IR_CACHE) > 7:                    # (about a megabyte each)
            _IR_CACHE.pop(next(iter(_IR_CACHE)))
        rng = np.random.default_rng(1234)
        m = int(decay * 1.3 * sr)
        t = np.arange(m) / sr
        env = np.exp(-6.9078 * t / decay)
        ir = rng.standard_normal((2, m)).astype(np.float32)
        ir = _lowpass(ir, damp_hz, sr) * env
        pre = int(0.015 * sr)
        ir = np.concatenate([np.zeros((2, pre), np.float32), ir], axis=1)
        ir /= np.sqrt((ir ** 2).sum(axis=1, keepdims=True)) + 1e-9
        _IR_CACHE[key] = ir.astype(np.float32)
    return _IR_CACHE[key]


def fx_reverb(x, sr, bpm, p):
    ir = _impulse(min(float(p["decay"]), 4.5), p["damp_hz"], sr)
    wet = dsp.fftconvolve(x, ir, mode="full", axes=1).astype(np.float32)
    return wet * p["level"]


# ------------------------------------------------------------- insert effects
def _biquad(kind: str, fc: float, q: float, sr: int) -> np.ndarray:
    w0 = 2 * math.pi * fc / sr
    alpha = math.sin(w0) / (2 * q)
    c = math.cos(w0)
    if kind == "highpass":
        b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
    else:
        b = [(1 - c) / 2, 1 - c, (1 - c) / 2]
    a0 = 1 + alpha
    return np.array([b[0] / a0, b[1] / a0, b[2] / a0, 1.0, -2 * c / a0, (1 - alpha) / a0])


def fx_filter(x, sr, bpm, p, total=None):
    """total: how long the whole sweep is, when x is only the first part of it."""
    n = x.shape[1]
    kind = "highpass" if p.get("mode") == "highpass" else "lowpass"
    f0, f1 = float(p["start_hz"]), float(p["end_hz"])
    q = float(p["q"])
    block = 512
    nblocks = max(1, math.ceil((total or n) / block))
    out = np.empty_like(x)
    zi = np.zeros((2, x.shape[0], 2))
    for bi in range(max(1, math.ceil(n / block))):
        a, b = bi * block, min(n, (bi + 1) * block)
        frac = bi / max(1, nblocks - 1)
        fc = float(np.clip(f0 * (f1 / f0) ** frac, 20.0, sr * 0.45))
        row = _biquad(kind, fc, q, sr)
        sos = np.vstack([row, row])
        out[:, a:b], zi = dsp.sosfilt(sos, x[:, a:b], axis=-1, zi=zi)
    return out


def fx_flange(x, sr, bpm, p):
    n = x.shape[1]
    t = np.arange(n) / sr
    idx = np.arange(n, dtype=np.float64)
    out = np.empty_like(x)
    for c in range(x.shape[0]):
        lfo = 0.5 * (1 + np.sin(2 * math.pi * p["rate_hz"] * t + c * math.pi / 2))
        d = (p["base_ms"] + p["depth_ms"] * lfo) * 1e-3 * sr
        x1 = np.interp(idx - d, idx, x[c], left=0.0)
        x2 = np.interp(idx - 2 * d, idx, x[c], left=0.0)
        out[c] = 0.55 * x[c] + 0.55 * x1 + 0.25 * x2
    return out


def fx_backspin(buf, a, n_region, sr, speed=2.2):
    """Rewind the audio just before `a` with a decelerating reverse playhead,
    then silence the rest of the track (the record has been stopped)."""
    n_region = int(min(n_region, buf.shape[1] - a))
    if n_region < 64 or a < 64:
        return buf
    v0 = min(speed, 2.0 * a / n_region)
    k = np.arange(n_region, dtype=np.float64)
    pos = a - v0 * (k - k * k / (2.0 * n_region))
    lo = max(0, int(pos[-1]) - 1)                             # (only the bit it goes back over is looked at)
    idx = np.arange(lo, min(a + 2, buf.shape[1]), dtype=np.float64)
    out = np.empty((buf.shape[0], n_region), dtype=np.float32)
    for c in range(buf.shape[0]):
        out[c] = np.interp(pos, idx, buf[c, lo:lo + len(idx)])
    env = (1.0 - (k / n_region) ** 2) ** 0.8
    fade_in = np.minimum(1.0, k / (0.01 * sr))
    out *= (env * fade_in).astype(np.float32)
    buf[:, a:a + n_region] = out
    buf[:, a + n_region:] = 0.0
    return buf


def _smooth_env(env: np.ndarray, sr: int) -> np.ndarray:
    k = max(2, int(0.002 * sr))                      # ~2 ms edges: a fast fader, no clicks
    ker = np.ones(k, dtype=np.float32) / k
    return np.convolve(env, ker, mode="same").astype(np.float32)


def fx_cut(x, sr, bpm, p):
    """The crossfader being chopped in time with the beat. 'gate' closes the fader completely;
    'bass_kill' / 'highs_kill' stay open but EQ the lows / highs away on every closed slice."""
    n = x.shape[1]
    slice_len = max(8.0, float(p["division"]) * 60.0 / bpm * sr)
    phase = (np.arange(n) % slice_len) / slice_len
    open_ = (phase < float(np.clip(p["duty"], 0.05, 0.95))).astype(np.float32)
    env = _smooth_env(open_, sr)
    floor = float(np.clip(p["floor"], 0.0, 1.0))
    mode = p.get("mode", "gate")
    if mode == "gate":
        return x * (floor + (1.0 - floor) * env)
    if mode == "bass_kill":
        other = x - _lowpass(x, 250.0, sr)           # closed: everything below ~250 Hz is gone
    else:
        other = _lowpass(x, 400.0, sr)               # closed: everything above ~400 Hz is gone
    return x * env + other * (1.0 - env)


def fx_stutter(x, sr, bpm, p):
    """Beat repeat: grabs the first slice of the region and loops it; with 'roll' the slice
    halves every two repeats so the loop speeds up into a roll."""
    n = x.shape[1]
    D = max(64, int(round(float(p["beats"]) * 60.0 / bpm * sr)))
    D = min(D, n)
    fade = max(2, int(0.003 * sr))
    out = np.zeros_like(x)
    pos, size, rep = 0, D, 0
    roll = p.get("roll", "yes") == "yes"
    while pos < n:
        chunk = x[:, :size].copy()
        m = min(fade, size // 2)
        if m > 0:
            chunk[:, :m] *= np.linspace(0, 1, m, dtype=np.float32)
            chunk[:, -m:] *= np.linspace(1, 0, m, dtype=np.float32)
        end = min(n, pos + size)
        out[:, pos:end] = chunk[:, : end - pos]
        pos += size
        rep += 1
        if roll and rep % 2 == 0 and size > D // 8 and size // 2 >= 64:
            size //= 2
    lvl = float(np.clip(p["level"], 0.0, 2.0))
    return out * lvl


def fx_tape_stop(buf, a, n_region, sr, curve=1.6):
    """The record or tape slowing to a stop: the playhead's speed falls from 1 to 0 over the region (the pitch
    drops with it), then silence for the rest of the track."""
    n_region = int(min(n_region, buf.shape[1] - a))
    if n_region < 64:
        return buf
    k = np.arange(n_region, dtype=np.float64) / n_region
    c = max(0.5, float(curve))
    speed = (1.0 - k) ** c                                    # 1 -> 0
    pos = a + np.cumsum(speed)
    idx = np.arange(a, min(int(pos[-1]) + 3, buf.shape[1]), dtype=np.float64)
    out = np.empty((buf.shape[0], n_region), dtype=np.float32)
    for ch in range(buf.shape[0]):
        out[ch] = np.interp(pos, idx, buf[ch, a:a + len(idx)])
    out *= np.minimum(1.0, (1.0 - k) * 8.0).astype(np.float32)   # (no click at the very end)
    buf[:, a:a + n_region] = out
    buf[:, a + n_region:] = 0.0
    return buf


def fx_bitcrush(x, sr, bpm, p):
    """Lo-fi: fewer bits (coarser steps) and a lower sample rate (held samples), like an old sampler."""
    bits = float(np.clip(p["bits"], 2.0, 16.0))
    step = 2.0 / (2 ** bits)
    hold = max(1, int(round(sr / max(500.0, float(p["rate_hz"])))))
    n = x.shape[1]
    idx = (np.arange(n) // hold) * hold
    y = np.round(x[:, idx] / step) * step
    m = float(np.clip(p["mix"], 0.0, 1.0))
    return (x * (1 - m) + y * m).astype(np.float32)


def fx_phaser(x, sr, bpm, p):
    """Swirling notches: a chain of all-pass filters whose frequency sweeps up and down, mixed with the dry."""
    n = x.shape[1]
    stages = int(np.clip(p["stages"], 2, 12))
    depth = float(np.clip(p["depth"], 0.0, 1.0))
    fb = float(np.clip(p["feedback"], 0.0, 0.9))
    block = 256
    out = np.empty_like(x)
    zi = np.zeros((stages, x.shape[0], 2))
    last = np.zeros(x.shape[0], np.float32)
    for bi in range(0, n, block):
        b = min(n, bi + block)
        t = bi / sr
        lfo = 0.5 * (1 + math.sin(2 * math.pi * float(p["rate_hz"]) * t))
        fc = 200.0 * (4000.0 / 200.0) ** lfo
        w = math.tan(math.pi * min(fc, sr * 0.45) / sr)
        c = (w - 1) / (w + 1)
        sos = np.tile([c, 1.0, 0.0, 1.0, c, 0.0], (stages, 1))
        seg = x[:, bi:b] + fb * last[:, None]
        y, zi = dsp.sosfilt(sos, seg, axis=-1, zi=zi)
        last = y[:, -1].astype(np.float32)
        out[:, bi:b] = 0.5 * x[:, bi:b] + 0.5 * (x[:, bi:b] * (1 - depth) + y * depth)
    return out.astype(np.float32)


def fx_reverse(x, sr, bpm, p):
    return (x[:, ::-1] * float(np.clip(p["level"], 0.0, 2.0))).astype(np.float32)


def fx_telephone(x, sr, bpm, p):
    """A small speaker: only the middle frequencies, a little overdriven."""
    lo, hi = float(p["low_hz"]), min(float(p["high_hz"]), sr * 0.45)
    sos = dsp.butter(4, [max(30.0, lo), max(lo + 50.0, hi)], "bandpass", fs=sr, output="sos")
    y = dsp.sosfilt(sos, x, axis=-1)
    d = max(1.0, float(p["drive"]))
    y = np.tanh(y * d) / np.tanh(d) * 0.9
    return y.astype(np.float32)


def fx_autopan(x, sr, bpm, p):
    """The sound swings left and right in time with the beat."""
    n = x.shape[1]
    period = max(0.05, float(p["beats"]) * 60.0 / bpm)
    pan = float(np.clip(p["depth"], 0.0, 1.0)) * np.sin(2 * math.pi * np.arange(n) / (period * sr))
    mono = x.mean(axis=0)
    left = mono * np.sqrt((1 - pan) / 2) * math.sqrt(2)
    right = mono * np.sqrt((1 + pan) / 2) * math.sqrt(2)
    return np.stack([left, right]).astype(np.float32)


def fx_noise_riser(x, sr, bpm, p):
    """A white-noise whoosh rising in pitch and volume over the region (added on top)."""
    n = x.shape[1]
    rng = np.random.default_rng(7)
    noise = rng.standard_normal((2, n)).astype(np.float32)
    f0, f1 = float(p["start_hz"]), float(p["end_hz"])
    y = fx_filter(noise, sr, bpm, {"mode": "lowpass", "start_hz": f0 * 3, "end_hz": f1, "q": 2.0})
    y = fx_filter(y, sr, bpm, {"mode": "highpass", "start_hz": f0, "end_hz": f1 * 0.4, "q": 1.0})
    env = np.linspace(0.0, 1.0, n, dtype=np.float32) ** 2
    y = y / (np.abs(y).max() + 1e-9) * env * float(np.clip(p["level"], 0.0, 1.0))
    return y.astype(np.float32)


# ---------------------------------------------------------------------- driver
def reach(kind: str, a: int, b: int, params: dict | None, sr: int, bpm: float, N: int) -> tuple[int, int]:
    """What an effect over samples a..b of a buffer of N samples has to do with outside of them: (the first sample
    it reads, one past the last sample it changes)."""
    if kind not in EFFECT_TYPES:
        raise ValueError(f"Unknown effect '{kind}'")
    p = {**default_params(kind), **(params or {})}
    if kind == "backspin":
        back = min(float(p["speed"]), 2.0 * a / max(1, b - a)) * (b - a) / 2
        return max(0, a - max(64, int(back) + 4)), N
    if kind == "tape_stop":
        return a, N
    if kind in ("echo", "delay"):
        D, _fb, K = _repeats(sr, bpm, p)
        return a, min(N, b + K * D)
    if kind == "reverb":
        return a, min(N, b + int(min(float(p["decay"]), 4.5) * 1.3 * sr) + int(0.015 * sr))
    return a, b


def apply_effect(buf: np.ndarray, a: int, length: int, spec: dict, sr: int, bpm: float) -> np.ndarray:
    """Apply one effect to `buf` (2, N) in place over [a, a+length). `buf`
    already includes TAIL_SECONDS of spare room at the end."""
    kind = spec["type"]
    if kind not in EFFECT_TYPES:
        raise ValueError(f"Unknown effect '{kind}'")
    params = default_params(kind)
    params.update(spec.get("params") or {})
    N = buf.shape[1]
    a = int(max(0, min(a, N)))
    b = int(max(a, min(a + length, N)))
    if b - a < 32:
        return buf
    if kind == "backspin":
        return fx_backspin(buf, a, b - a, sr, params["speed"])
    if kind == "tape_stop":
        return fx_tape_stop(buf, a, b - a, sr, params["curve"])
    seg = buf[:, a:b].copy()
    if kind in ("echo", "delay", "reverb", "noise_riser"):
        wet = {"echo": fx_echo, "delay": fx_delay, "reverb": fx_reverb,
               "noise_riser": fx_noise_riser}[kind](seg, sr, bpm, params)
        end = min(N, a + wet.shape[1])
        buf[:, a:end] += wet[:, : end - a]
        return buf
    proc = {"filter": fx_filter, "flange": fx_flange, "cut": fx_cut, "stutter": fx_stutter, "bitcrush": fx_bitcrush,
            "phaser": fx_phaser, "reverse": fx_reverse, "telephone": fx_telephone,
            "autopan": fx_autopan}[kind](seg, sr, bpm, params)
    ramp = min(int(0.02 * sr), (b - a) // 2)
    w = np.ones(b - a, dtype=np.float32)
    if ramp > 0:
        w[:ramp] = np.linspace(0, 1, ramp)
        w[-ramp:] = np.linspace(1, 0, ramp)
    buf[:, a:b] = seg * (1 - w) + proc * w
    return buf
