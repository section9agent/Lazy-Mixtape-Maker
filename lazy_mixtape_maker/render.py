"""Render a MixPlan to audio: time-stretch + pitch-shift each song, blend the
transitions (EQ bass-swap, crossfade, or cut + effect), run effects, master."""
from __future__ import annotations

import math

import numpy as np
from scipy import signal
from scipy.ndimage import maximum_filter1d, uniform_filter1d

from . import audio_io, effects as fxmod, tempo
from .analysis import SongAnalysis
from .audio_io import SR
from .plan import MixPlan, Slot, timeline

LR_CROSSOVER_HZ = 200.0


class MissingSongsError(RuntimeError):
    pass


def _pitch_filter(pitch: int, sr: int) -> str | None:
    """Varispeed by `pitch` semitones (the stretcher later brings the tempo back)."""
    if pitch == 0:
        return None
    return f"asetrate={sr * 2.0 ** (pitch / 12.0):.3f},aresample={sr}"


def _decode_stem(path, dec_start: float, dec_dur: float, lag: float, af, sr: int, r: float, length: int) -> np.ndarray:
    """A stem decoded exactly like its song (same window, same pitch filter), shifted by the stems' offset."""
    start = dec_start + lag
    y = audio_io.decode(path, sr=sr, channels=2, start=max(0.0, start), duration=dec_dur + min(0.0, start), af=af)
    if start < 0:                                # the stems begin a moment later than the song does
        y = np.pad(y, ((0, 0), (int(round(-start * sr / r)), 0)))
    if y.shape[1] < length:
        y = np.pad(y, ((0, 0), (0, length - y.shape[1])))
    return y[:, :length]


def render_track_audio(path, t, curve, an=None, sr: int = SR, stems: dict | None = None, lag: float = 0.0,
                       part: tuple[int, int] | None = None):
    """One song, cut to its bounds, moved to the speed profile `curve` and shifted
    `t.pitch` semitones. Returns exactly curve.total seconds of audio, shape (2, n).

    stems: {name: file} to render alongside, stretched in perfect step with the song (so a stem can be
    subtracted from it); the result is then (audio, {name: audio}).

    part: (first, end) output samples - only those are rendered (the rest is silence), for short previews.
    The speed profile is the song's whole one, so that stretch sounds and lines up exactly as in the full mix."""
    n = max(1, int(round(curve.total * sr)))
    if part is not None:
        u0, u1 = max(0, int(part[0])), min(n, int(part[1]))
        if u1 - u0 < 16:
            z = np.zeros((2, n), np.float32)
            return z if stems is None else (z, {k: z.copy() for k in stems})
        full = n
        got = render_track_audio(path, _Window(t, float(curve.src_time(u0 / sr)), float(curve.src_time(u1 / sr))),
                                 _Shifted(curve, u0 / sr, (u1 - u0) / sr), an, sr, stems, lag)

        def place(y):
            out = np.zeros((y.shape[0], full), np.float32)
            m = min(u1 - u0, y.shape[1])
            out[:, u0:u0 + m] = y[:, :m]
            return out
        if stems is None:
            return place(got)
        return place(got[0]), {k: place(v) for k, v in got[1].items()}
    r = 2.0 ** (t.pitch / 12.0)
    margin = (tempo.WIN + tempo.SEEK + 64) / sr * r + 0.05
    dec_start = max(0.0, t.src_start - margin)
    dec_dur = (t.src_end - dec_start) + margin
    af = _pitch_filter(t.pitch, sr)
    x = audio_io.decode(path, sr=sr, channels=2, start=dec_start, duration=dec_dur, af=af)
    names = sorted(stems) if stems else []
    if names:
        x = np.concatenate([x] + [_decode_stem(stems[k], dec_start, dec_dur, lag, af, sr, r, x.shape[1]) for k in names])

    def result(y):
        if stems is None:
            return y
        return np.ascontiguousarray(y[:2]), {k: np.ascontiguousarray(y[2 + 2 * i: 4 + 2 * i]) for i, k in enumerate(names)}

    flat = t.pitch == 0 and np.allclose(getattr(curve, "r", 1.0), 1.0, atol=1e-6)
    if flat:                                   # natural speed: no stretching at all
        off = int(round((t.src_start - dec_start) * sr / r))
        y = x[:, off:off + n]
        if y.shape[1] < n:
            y = np.pad(y, ((0, 0), (0, n - y.shape[1])))
        return result(np.ascontiguousarray(y))
    anchors = None
    if an is not None:   # make every beat land exactly where the speed curve says
        k0 = int(math.ceil((t.src_start - an.grid_origin) / an.beat_period))
        k1 = int(math.floor((t.src_end - an.grid_origin) / an.beat_period))
        beats = an.grid_origin + an.beat_period * np.arange(k0, k1 + 1)
        anchors = curve.mix_time(beats) * sr

    def tau(u):   # which sample of the decoded audio should be playing at output sample u
        return (curve.src_time(np.asarray(u) / sr) - dec_start) * sr / r

    return result(tempo.time_warp(x, tau, n, anchors, guide=2))


class _Window:
    """A track seen through a window of its source (src_start..src_end narrowed), for render_track_audio(part=)."""

    def __init__(self, t, s0: float, s1: float):
        self._t, self.src_start, self.src_end = t, max(t.src_start, s0), min(t.src_end, s1)

    def __getattr__(self, k):
        return getattr(self._t, k)


class _Shifted:
    """The stretch of a speed curve that starts `u0` seconds into it and lasts `dur` seconds."""

    def __init__(self, curve, u0: float, dur: float):
        self.c, self.u0, self.total, self.r = curve, u0, dur, curve.r

    def src_time(self, u):
        return self.c.src_time(np.asarray(u, dtype=np.float64) + self.u0)

    def mix_time(self, s):
        return self.c.mix_time(s) - self.u0


# ------------------------------------------------------------------ transitions
def transition_curves(kind: str, L: int):
    """Gain curves over the overlap: (out_low, out_high, in_low, in_high)."""
    u = np.linspace(0.0, 1.0, L, dtype=np.float64)
    if kind == "eq_swap":
        swap, w = 0.5, 0.04
        ramp = np.clip((u - (swap - w)) / (2 * w), 0, 1)
        in_low = np.sin(ramp * math.pi / 2)
        out_low = np.cos(ramp * math.pi / 2)
        in_high = np.sin(np.clip(u / 0.5, 0, 1) * math.pi / 2)
        out_high = np.cos(np.clip((u - 0.5) / 0.5, 0, 1) * math.pi / 2)
        return out_low, out_high, in_low, in_high
    if kind == "echo_out":                # the old song's dry sound goes early; its echoes carry on (added later)
        out, inn = _down(u, 0.3, 0.5), _up(u, 0.25, 0.75)
        return out, out, inn, inn
    if kind == "drop_swap":               # the new song builds underneath, quiet, then takes over on the middle beat
        out = _down(u, 0.495, 0.505)
        inn = 0.3 * _up(u, 0.0, 0.48) + 0.7 * _up(u, 0.495, 0.505)
        return out, out, inn, inn
    if kind == "power_down":              # the old song powers down (tape stop, added later), the new one starts
        out = np.ones_like(u)
        inn = _up(u, 0.7, 0.78)
        return out, out, inn, inn
    out = np.cos(u * math.pi / 2)
    inn = np.sin(u * math.pi / 2)
    return out, out, inn, inn


# Transitions that work on a song's stems (drums, bass, vocals, other) instead of on bass / treble bands.
STEM_KINDS = ("stem_bass", "stem_blend", "stem_drums_first", "stem_drums_last", "stem_instrumental", "stem_breakdown",
              "stem_acapella_out", "stem_mashup", "stem_vocal_in", "stem_melody_swap", "stem_guitar_swap",
              "stem_layers", "stem_call_response", "stem_double_drop", "stem_strip_build", "stem_beat_swap")
STEM_NAMES = ("drums", "bass", "vocals", "other", "guitar", "piano")     # (guitar and piano: songs split into 6)


def _down(u, a, b):
    """1 until a, an equal-power fade to 0 by b."""
    return np.cos(np.clip((u - a) / max(b - a, 1e-9), 0, 1) * math.pi / 2)


def _up(u, a, b):
    return np.sin(np.clip((u - a) / max(b - a, 1e-9), 0, 1) * math.pi / 2)


def _steps(u, edges, w):
    """0, then 1, then 0 ... switching at each edge (a short equal-power fade of width w)."""
    out = np.zeros_like(u)
    for i, e in enumerate(edges):
        up = _up(u, e - w / 2, e + w / 2)
        out = out + (up if i % 2 == 0 else -up)
    return np.clip(out, 0.0, 1.0)


def stem_curves(kind: str, L: int):
    """Gain of each stem over the overlap: ({stem: curve} for the song leaving, {stem: curve} for the one arriving)."""
    u = np.linspace(0.0, 1.0, L, dtype=np.float64)
    if kind == "stem_mashup":             # the old song's singer carries on over the new song's music
        out = {"drums": _down(u, 0.0, 0.3), "other": _down(u, 0.0, 0.3), "bass": _down(u, 0.11, 0.19), "vocals": _down(u, 0.85, 1.0)}
        inn = {"drums": _up(u, 0.0, 0.3), "other": _up(u, 0.0, 0.3), "bass": _up(u, 0.11, 0.19), "vocals": _up(u, 0.85, 1.0)}
    elif kind == "stem_vocal_in":         # the new song's singer arrives over the old song's music
        out = {"drums": _down(u, 0.7, 1.0), "other": _down(u, 0.7, 1.0), "bass": _down(u, 0.81, 0.89), "vocals": _down(u, 0.0, 0.15)}
        inn = {"drums": _up(u, 0.7, 1.0), "other": _up(u, 0.7, 1.0), "bass": _up(u, 0.81, 0.89), "vocals": _up(u, 0.05, 0.2)}
    elif kind == "stem_drums_first":      # the new beat slides in under the old song first, then the rest follows
        out = {"drums": _down(u, 0.2, 0.35), "bass": _down(u, 0.56, 0.64), "other": _down(u, 0.5, 1.0), "vocals": _down(u, 0.4, 0.6)}
        inn = {"drums": _up(u, 0.0, 0.25), "bass": _up(u, 0.56, 0.64), "other": _up(u, 0.5, 0.9), "vocals": _up(u, 0.6, 0.8)}
    elif kind == "stem_drums_last":       # the old beat keeps going while the new song's music and singer arrive
        out = {"drums": _down(u, 0.85, 1.0), "bass": _down(u, 0.81, 0.89), "other": _down(u, 0.2, 0.6), "vocals": _down(u, 0.0, 0.3)}
        inn = {"drums": _up(u, 0.85, 1.0), "bass": _up(u, 0.81, 0.89), "other": _up(u, 0.1, 0.5), "vocals": _up(u, 0.4, 0.6)}
    elif kind == "stem_instrumental":     # both singers step out: an instrumental bridge between the songs
        out = {"drums": _down(u, 0.3, 0.7), "other": _down(u, 0.3, 0.7), "bass": _down(u, 0.46, 0.54), "vocals": _down(u, 0.0, 0.2)}
        inn = {"drums": _up(u, 0.3, 0.7), "other": _up(u, 0.3, 0.7), "bass": _up(u, 0.46, 0.54), "vocals": _up(u, 0.8, 1.0)}
    elif kind == "stem_breakdown":        # the old song drops its beat and bass, builds, and the new one drops in
        out = {"drums": _down(u, 0.0, 0.1), "bass": _down(u, 0.0, 0.1), "other": _down(u, 0.73, 0.77), "vocals": _down(u, 0.73, 0.77)}
        inn = {"drums": _up(u, 0.74, 0.76), "bass": _up(u, 0.74, 0.76), "other": _up(u, 0.74, 0.76), "vocals": _up(u, 0.74, 0.76)}
    elif kind == "stem_melody_swap":      # the melodies swap first (synths, keys, guitars: the "other" stem) over the
        out = {"other": _down(u, 0.05, 0.45), "drums": _down(u, 0.55, 0.9), "bass": _down(u, 0.56, 0.64),  # old beat,
               "vocals": _down(u, 0.4, 0.6)}                                                  # then beat, bass, singer
        inn = {"other": _up(u, 0.0, 0.4), "drums": _up(u, 0.5, 0.75), "bass": _up(u, 0.56, 0.64),
               "vocals": _up(u, 0.6, 0.8)}
    elif kind == "stem_guitar_swap":      # the guitars swap first, the rest of the songs blend as a DJ would
        out = {"guitar": _down(u, 0.05, 0.45), "drums": _down(u, 0.5, 1.0), "other": _down(u, 0.5, 1.0),
               "bass": _down(u, 0.46, 0.54), "vocals": _down(u, 0.5, 1.0)}
        inn = {"guitar": _up(u, 0.0, 0.4), "drums": _up(u, 0.0, 0.5), "other": _up(u, 0.0, 0.5),
               "bass": _up(u, 0.46, 0.54), "vocals": _up(u, 0.0, 0.5)}
    elif kind == "stem_layers":           # one layer at a time: drums, then bass, then the music, then the singer
        out = {"drums": _down(u, 0.0, 0.2), "bass": _down(u, 0.25, 0.32), "other": _down(u, 0.5, 0.7),
               "vocals": _down(u, 0.75, 0.95)}
        inn = {"drums": _up(u, 0.0, 0.2), "bass": _up(u, 0.25, 0.32), "other": _up(u, 0.5, 0.7),
               "vocals": _up(u, 0.75, 0.95)}
    elif kind == "stem_call_response":    # the two singers trade lines, back and forth, over a gentle blend
        sw = _steps(u, (0.2, 0.4, 0.6, 0.8), 0.02)        # 0 = the old song's turn, 1 = the new one's
        out = {"drums": _down(u, 0.3, 0.9), "other": _down(u, 0.2, 1.0), "bass": _down(u, 0.46, 0.54),
               "vocals": np.minimum(1.0 - sw, _down(u, 0.78, 0.82))}
        inn = {"drums": _up(u, 0.1, 0.7), "other": _up(u, 0.0, 0.8), "bass": _up(u, 0.46, 0.54),
               "vocals": np.maximum(sw, _up(u, 0.78, 0.82))}
    elif kind == "stem_double_drop":      # both songs' beats at once in the middle (double drums), the basses swap
        out = {"drums": _down(u, 0.8, 1.0), "other": _down(u, 0.0, 0.5), "bass": _down(u, 0.46, 0.54),
               "vocals": _down(u, 0.0, 0.4)}
        inn = {"drums": _up(u, 0.0, 0.2), "other": _up(u, 0.5, 1.0), "bass": _up(u, 0.46, 0.54),
               "vocals": _up(u, 0.6, 0.9)}
    elif kind == "stem_strip_build":      # the old song strips down from the top, the new one builds up from the bottom
        out = {"vocals": _down(u, 0.0, 0.15), "other": _down(u, 0.15, 0.35), "drums": _down(u, 0.35, 0.55),
               "bass": _down(u, 0.55, 0.62)}
        inn = {"bass": _up(u, 0.55, 0.62), "drums": _up(u, 0.6, 0.75), "other": _up(u, 0.7, 0.85),
               "vocals": _up(u, 0.85, 1.0)}
    elif kind == "stem_beat_swap":        # the drums swap in an instant on the middle beat, everything else glides
        out = {"drums": _down(u, 0.49, 0.5), "other": _down(u, 0.0, 1.0), "bass": _down(u, 0.48, 0.52),
               "vocals": _down(u, 0.2, 0.8)}
        inn = {"drums": _up(u, 0.5, 0.51), "other": _up(u, 0.0, 1.0), "bass": _up(u, 0.48, 0.52),
               "vocals": _up(u, 0.2, 0.8)}
    elif kind == "stem_acapella_out":     # the old song's music falls away under its singer, then the new song comes in
        out = {"drums": _down(u, 0.0, 0.15), "bass": _down(u, 0.0, 0.1), "other": _down(u, 0.0, 0.2), "vocals": _down(u, 0.6, 0.8)}
        inn = {"drums": _up(u, 0.5, 0.55), "bass": _up(u, 0.5, 0.55), "other": _up(u, 0.4, 0.55), "vocals": _up(u, 0.75, 0.9)}
    else:                                 # a DJ blend: the bass (and, for stem_blend, the singers) swap in the middle
        out = {"drums": _down(u, 0.5, 1.0), "other": _down(u, 0.5, 1.0), "bass": _down(u, 0.46, 0.54)}
        inn = {"drums": _up(u, 0.0, 0.5), "other": _up(u, 0.0, 0.5), "bass": _up(u, 0.46, 0.54)}
        if kind == "stem_blend":          # only one singer at a time
            out["vocals"], inn["vocals"] = _down(u, 0.42, 0.58), _up(u, 0.42, 0.58)
        else:
            out["vocals"], inn["vocals"] = out["other"], inn["other"]
    for s in ("guitar", "piano"):         # (songs split into 6: these go with the rest of the music)
        out.setdefault(s, out["other"])
        inn.setdefault(s, inn["other"])
    return out, inn


def stems_needed(kind: str) -> tuple[str, ...]:
    """The stems a transition handles differently from the rest of the song (only these are loaded)."""
    return {"stem_bass": ("bass",), "stem_blend": ("bass", "vocals"),
            "stem_guitar_swap": ("guitar", "bass")}.get(kind, ("bass", "drums", "vocals"))


def _linkwitz_riley(x: np.ndarray, sr: int):
    lp = signal.butter(2, LR_CROSSOVER_HZ, "low", fs=sr, output="sos")
    hp = signal.butter(2, LR_CROSSOVER_HZ, "high", fs=sr, output="sos")
    lp, hp = np.vstack([lp, lp]), np.vstack([hp, hp])
    return signal.sosfilt(lp, x, axis=-1), signal.sosfilt(hp, x, axis=-1)


def _split(x: np.ndarray, sr: int, active: tuple[int, int] | None):
    """_linkwitz_riley, only over the samples that aren't silent padding (a short preview of a long song): the
    audio is exactly zero before active[0], so starting the filter there gives the very same result."""
    if active is None:
        return _linkwitz_riley(x, sr)
    a, b = active
    low, high = np.zeros_like(x), np.zeros_like(x)
    if b > a:
        low[:, a:b], high[:, a:b] = _linkwitz_riley(x[:, a:b], sr)
    return low, high


def _shape_track(x: np.ndarray, slot: Slot, sr: int, t_in: str | None = None, t_out: str | None = None,
                 stems: dict | None = None, no_vocals: bool = False,
                 active: tuple[int, int] | None = None) -> np.ndarray:
    """Apply the fades of the transitions on both sides of a song. t_in / t_out are the transition types to
    use (after any fall-back); `stems` holds the song's stems, already stretched in step with `x`.
    no_vocals: take the vocals stem out for the whole song (it must be in `stems`).
    active: the part of x that has sound (when only a part was rendered); the rest is skipped."""
    n = x.shape[1]
    L_in, L_out = slot.overlap_in, slot.overlap_out
    if L_in <= 0:
        t_in = None
    if L_out <= 0:
        t_out = None
    lo = np.ones(n)
    hi = np.ones(n)
    g = None                                         # per-stem gains, when a stem transition is involved
    no_vocals = no_vocals and "vocals" in (stems or {})
    if t_in in STEM_KINDS or t_out in STEM_KINDS or no_vocals:
        g = {s: np.ones(n) for s in STEM_NAMES}
    if t_in in STEM_KINDS:
        for s, c in stem_curves(t_in, L_in)[1].items():
            g[s][:L_in] *= c
    elif t_in:
        _, _, il, ih = transition_curves(t_in, L_in)
        lo[:L_in] *= il
        hi[:L_in] *= ih
    if t_out in STEM_KINDS:
        for s, c in stem_curves(t_out, L_out)[0].items():
            g[s][n - L_out:] *= c
    elif t_out:
        ol, oh, _, _ = transition_curves(t_out, L_out)
        lo[n - L_out:] *= ol
        hi[n - L_out:] *= oh
    # tiny edge fades against clicks (longer at the very start/end of the mix)
    f_in = int(0.004 * sr) if slot.start > 0 else int(0.02 * sr)
    f_out = int(0.004 * sr)
    edge = np.ones(n)
    edge[:f_in] *= np.linspace(0, 1, f_in)
    edge[n - f_out:] *= np.linspace(1, 0, f_out)
    swap = "eq_swap" in (t_in, t_out)
    if swap:
        low, high = _split(x, sr, active)
        y = low * lo + high * hi
    else:
        y = x * lo
    if no_vocals:
        g["vocals"][:] = 0.0                         # the singer is out all the way through, blends included
    if g is not None:
        # The stems of a song never add up to it exactly, so the song itself stays the base: everything follows
        # the "other" gain, and each stem that should be louder or quieter than that is added or taken away.
        # A stem goes through the same fades as the song (on the side of a normal blend those still apply), and
        # through the same band split when there is one (it shifts phase; the stem must follow suit).
        rest = g["other"]
        y = y * rest
        for s, audio in (stems or {}).items():
            d = g[s] - rest
            if s == "other" or not np.any(d):
                continue
            if swap:
                sl, sh = _split(audio, sr, active)
                audio = sl * lo + sh * hi
            else:
                audio = audio * lo
            y = y + audio * d
    # blends that change the sound itself, over their stretch of the song
    if t_out == "filter_fade":                        # the old song closes down to its bass...
        y[:, n - L_out:] = fxmod.fx_filter(y[:, n - L_out:], sr, 120.0,
                                           {"mode": "lowpass", "start_hz": 18000.0, "end_hz": 220.0, "q": 0.9})
    if t_in == "filter_fade":                         # ...as the new one opens up from its treble
        y[:, :L_in] = fxmod.fx_filter(y[:, :L_in], sr, 120.0,
                                      {"mode": "highpass", "start_hz": 2000.0, "end_hz": 25.0, "q": 0.9})
    if t_in == "drop_swap":                           # (the build: just its top end, until the drop)
        m = int(L_in * 0.5)
        y[:, :m] = fxmod.fx_filter(y[:, :m], sr, 120.0, {"mode": "highpass", "start_hz": 900.0, "end_hz": 500.0,
                                                          "q": 0.8})
    if t_out == "power_down" and L_out > 0:           # slows to a stop over the middle of the blend
        a = n - L_out + int(0.3 * L_out)
        y = np.concatenate([y, np.zeros((y.shape[0], 1), y.dtype)], axis=1)
        y = fxmod.fx_tape_stop(y, a, int(0.45 * L_out), sr, 1.4)[:, :n]
    return (y * edge).astype(np.float32)


def _echo_out(buf, dry, n, L, bpm, sr):
    """Echo out: the part of the song that's fading away is fed to an echo, whose repeats carry on after it."""
    u = np.linspace(0.0, 1.0, L)
    send = dry[:, n - L:n] * (_up(u, 0.3, 0.38) * _down(u, 0.42, 0.5))[None, :].astype(np.float32)
    wet = fxmod.fx_echo(send, sr, bpm, {"beats": 0.75, "feedback": 0.7, "level": 0.6, "damp_hz": 4500.0})
    end = min(buf.shape[1], n - L + wet.shape[1])
    buf[:, n - L:end] += wet[:, :end - (n - L)]
    return buf


def _apply_effects(buf: np.ndarray, track, n: int, bpm: float, sr: int, mute_start: bool = False,
                   mute_end: bool = False) -> np.ndarray:
    # backspin last because it silences everything after it
    effs = [e for e in track.effects if not (mute_start if e.anchor == "start" else mute_end)]
    effs.sort(key=lambda e: (e.type in fxmod.STOPPERS, e.offset))
    for e in effs:
        a = int(round(e.offset * sr)) if e.anchor == "start" else n + int(round(e.offset * sr))
        a = max(0, a)
        length = int(round(e.duration * sr))
        buf = fxmod.apply_effect(buf, a, length, {"type": e.type, "params": e.params}, sr, bpm)
    return buf


# ----------------------------------------------------------------------- master
BIG_MIX_BYTES = 1 << 30        # a mix bigger than this in memory (~50 minutes) is rendered into a file instead


class ScratchMix:
    """Room for a long mix on disk instead of in memory: a 7-hour mix is ~9 GB of samples, more than most
    computers can hold at once. It's a numpy array backed by a file (np.memmap), in `folder` (the folder the mix
    is being saved to, else the temp folder); close() deletes the file."""

    def __init__(self, folder=None):
        self.folder = folder
        self.path = None
        self.arrays: list = []

    def alloc(self, shape) -> np.ndarray:
        import os
        import tempfile
        from pathlib import Path
        for d in [self.folder, tempfile.gettempdir()]:
            if not d:
                continue
            p = Path(d) / f".lmm-render-{os.getpid()}-{len(self.arrays)}.tmp"
            try:
                a = np.memmap(p, dtype=np.float32, mode="w+", shape=shape)
            except OSError:
                p.unlink(missing_ok=True)
                continue
            self.path = p
            self.arrays.append((a, p))
            return a
        raise MemoryError("There isn't room on the disk for the mix while it's being made.")

    def close(self):
        import gc
        gc.collect()                             # (views of the file that are no longer used)
        for a, p in self.arrays:
            try:
                a._mmap.close()                  # (Windows won't delete a file that's still mapped)
            except Exception:  # noqa: BLE001
                pass
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        self.arrays = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def master_limit(mix: np.ndarray, ceiling_db: float = -1.0, sr: int = SR) -> np.ndarray:
    if mix.shape[1] > 120 * sr:
        return _master_limit_chunked(mix, ceiling_db, sr)
    thr = 10 ** (ceiling_db / 20)
    peak = np.abs(mix).max(axis=0)
    if peak.max() <= thr:
        return mix
    win = int(0.004 * sr) | 1
    env = maximum_filter1d(peak, size=win * 4)
    gain = np.minimum(1.0, thr / (env + 1e-9))
    # same window as the max filter, so the smoothed gain never lets a peak through
    gain = uniform_filter1d(gain, size=win * 4)
    return (mix * gain[None, :]).astype(np.float32)


def _master_limit_chunked(mix: np.ndarray, ceiling_db: float, sr: int) -> np.ndarray:
    """master_limit a minute at a time, in place: the same result, without a second copy of a long mix in memory.
    Each minute is read with enough of its neighbours for the limiter's look-around, and written back only once
    the next minute has been read (so it reads the samples as they were)."""
    thr = 10 ** (ceiling_db / 20)
    win = int(0.004 * sr) | 1
    m = win * 8                                     # (max filter + smoothing reach 2 x 2 windows each side)
    n = mix.shape[1]
    step = 60 * sr
    pending = None
    for a in range(0, n, step):
        b = min(n, a + step)
        lo, hi = max(0, a - m), min(n, b + m)
        ext = np.array(mix[:, lo:hi], dtype=np.float32)
        if pending is not None:
            mix[:, pending[0]:pending[1]] = pending[2]
            pending = None
        peak = np.abs(ext).max(axis=0)
        if peak.max() <= thr:
            continue
        env = maximum_filter1d(peak, size=win * 4)
        gain = uniform_filter1d(np.minimum(1.0, thr / (env + 1e-9)), size=win * 4)
        pending = (a, b, (ext * gain[None, :])[:, a - lo:b - lo].astype(np.float32))
    if pending is not None:
        mix[:, pending[0]:pending[1]] = pending[2]
    return mix


def _last_sound(mix: np.ndarray, sr: int) -> int | None:
    """Index of the last sample above silence (searching back a minute at a time)."""
    n = mix.shape[1]
    step = 60 * sr
    for b in range(n, 0, -step):
        a = max(0, b - step)
        nz = np.where(np.abs(mix[:, a:b]).max(axis=0) > 1e-4)[0]
        if len(nz):
            return a + int(nz[-1])
    return None


def effective_types(plan: MixPlan, notes: list | None = None) -> dict:
    """The transition type actually used for each transition (keyed by id(transition)): a stem transition
    needs both songs to have been split into stems, otherwise it is played as a normal bass-swap blend."""
    out = {}
    have = {}
    for i, tr in enumerate(plan.transitions):
        kind = tr.type
        if kind in STEM_KINDS:
            from . import stems as stemmod
            for uid in (tr.from_uid, tr.to_uid):
                sid = plan.track(uid).song_id
                if sid not in have:
                    have[sid] = set(stemmod.cached(sid) or {})
            ok = lambda k: all(set(stems_needed(k)) <= have[plan.track(uid).song_id]  # noqa: E731
                               for uid in (tr.from_uid, tr.to_uid))
            if not ok(kind) and kind == "stem_guitar_swap" and ok("stem_melody_swap"):
                kind = "stem_melody_swap"        # (split into 4 stems: the guitars are in with the melodies)
                if notes is not None:
                    notes.append(f"Transition {i + 1}: a guitar swap needs both songs split into 6 stems (Settings > "
                                 "Split into 6 stems), so the melodies swap instead.")
            elif not ok(kind):
                kind = "eq_swap"
                if notes is not None:
                    notes.append(f"Transition {i + 1}: the songs haven't been split into stems, so a normal bass-swap blend was used.")
        out[id(tr)] = kind
    return out


def render_mix(plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str],
               sr: int = SR, progress=None, notes: list | None = None,
               window: tuple[float, float] | None = None, scratch: ScratchMix | None = None) -> np.ndarray:
    """The whole mix as audio (2, n). With window=(start, end) in seconds, only that stretch of the mix is
    rendered (and returned): just the songs playing then, and only the parts of them that are heard.

    scratch: where a long mix (over BIG_MIX_BYTES) is built, on disk rather than in memory. The result is then a
    view of that file: use it before scratch.close()."""
    missing = sorted({lib[t.song_id].title or t.song_id for t in plan.tracks if t.song_id not in paths})
    if missing:
        raise MissingSongsError("Cannot find these songs: " + ", ".join(missing))
    if not plan.tracks:
        raise ValueError("The mix has no tracks")
    slots = timeline(plan, sr)
    tail = int(fxmod.TAIL_SECONDS * sr)
    total = slots[-1].end + tail
    if window is None and scratch is not None and total * 8 > BIG_MIX_BYTES:
        mix = scratch.alloc((2, total))                     # (a new file is all zeros)
    else:
        mix = np.zeros((2, total), dtype=np.float32)
    kinds = effective_types(plan, notes)
    w0 = w1 = None
    if window is not None:
        w0 = max(0, int(window[0] * sr))
        w1 = min(total, int(window[1] * sr))
        if w1 <= w0:
            raise ValueError("That part of the mix is empty")
    todo = [i for i, sl in enumerate(slots) if w0 is None or (sl.start < w1 + sr and sl.end + tail > w0 - sr)]
    for k, i in enumerate(todo):
        t, slot = plan.tracks[i], slots[i]
        if progress:
            progress(f"rendering {k + 1}/{len(todo)}", k / len(todo))
        part = None
        if w0 is not None:                       # (a second of margin each side for the stretcher)
            part = (max(0, w0 - slot.start - sr), min(slot.length, w1 - slot.start + sr))
        t_in = kinds.get(id(slot.trans_in)) if slot.trans_in else None
        t_out = kinds.get(id(slot.trans_out)) if slot.trans_out else None
        want = {s for k in (t_in, t_out) if k in STEM_KINDS for s in stems_needed(k)}
        no_vocals = False
        if getattr(t, "no_vocals", False):
            from . import stems as stemmod
            if "vocals" in (stemmod.cached(t.song_id) or {}):
                want.add("vocals")
                no_vocals = True
            elif notes is not None:
                notes.append(f"\"{lib[t.song_id].title or t.song_id}\" still has its vocals: it hasn't been split into "
                             "stems yet.")
        want = sorted(want)
        st = {}
        if want:
            from . import stems as stemmod
            files = stemmod.cached(t.song_id) or {}
            x, st = render_track_audio(paths[t.song_id], t, slot.curve, lib[t.song_id], sr,
                                       stems={s: files[s] for s in want if s in files},
                                       lag=stemmod.lag(t.song_id, paths[t.song_id]), part=part)
        else:
            x = render_track_audio(paths[t.song_id], t, slot.curve, lib[t.song_id], sr, part=part)
        n = x.shape[1]
        if n != slot.length:  # keep slot and audio in lockstep
            x = np.pad(x, ((0, 0), (0, max(0, slot.length - n))))[:, : slot.length]
            st = {k: np.pad(v, ((0, 0), (0, max(0, slot.length - v.shape[1]))))[:, : slot.length] for k, v in st.items()}
            n = slot.length
        gain = np.float32(10 ** (t.gain_db / 20))
        x = x * gain
        st = {k: v * gain for k, v in st.items()}
        dry = x
        x = _shape_track(x, slot, sr, t_in, t_out, st, no_vocals=no_vocals,
                         active=None if part is None else (max(0, part[0]), min(n, part[1])))
        buf = np.concatenate([x, np.zeros((2, tail), dtype=np.float32)], axis=1)
        if t_out == "echo_out" and slot.overlap_out > 0:
            buf = _echo_out(buf, dry, n, slot.overlap_out, t.bpm or plan.master_bpm, sr)
        del dry
        buf = _apply_effects(buf, t, n, t.bpm or plan.master_bpm, sr,
                             mute_start=bool(slot.trans_in and not slot.trans_in.fx),
                             mute_end=bool(slot.trans_out and not slot.trans_out.fx))
        end = min(total, slot.start + buf.shape[1])
        mix[:, slot.start:end] += buf[:, : end - slot.start]
    if progress:
        progress("mastering", 0.97)
    if w0 is not None:
        return master_limit(mix[:, w0:w1], -1.0, sr)
    # trim silent tail
    last = _last_sound(mix, sr)
    if last is not None:
        mix = mix[:, : min(total, last + int(0.25 * sr))]
    return master_limit(mix, -1.0, sr)
