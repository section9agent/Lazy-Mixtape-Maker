"""Render a MixPlan to audio: time-stretch + pitch-shift each song, blend the
transitions (EQ bass-swap, crossfade, or cut + effect), run effects, master.

The mix is made in order, a stretch at a time (MixRun): a song's file is opened as the song comes in, read, stretched,
blended and run through its effects as far as it's needed, and closed when it's over. So it takes the same modest
amount of memory whether the mix lasts ten minutes or ten hours, and playing it live, previewing a transition and
exporting all of it are the same thing."""
from __future__ import annotations

import math
from pathlib import Path
from typing import NamedTuple

import numpy as np

from . import audio_io, dsp, effects as fxmod, levels, tempo
from .analysis import SongAnalysis
from .audio_io import SR
from .plan import MixPlan, MixSettings, Slot, timeline

LR_CROSSOVER_HZ = 200.0


class MissingSongsError(RuntimeError):
    pass


# ------------------------------------------------------------------ reading a song
class _Reader:
    """A song's file as the stretcher reads it: at the mix's sample rate, moved `pitch` semitones by playing it faster
    or slower (the stretcher brings the tempo back), its samples counted from `start`, a sample of the file at the
    mix's rate (a stem can begin a little later than its song: then it's below 0). After `stop` it's silent."""

    WARM = 0.15                 # seconds decoded before what's needed: mp3 takes a frame or two to get going
    KEEP = 1 << 14              # samples kept from before the last ones asked for
    JUMP = 10.0                 # further ahead than this, it's quicker to start again there than to read up to it

    def __init__(self, path, start: int, stop: int, pitch: int, sr: int):
        self.path, self.start, self.stop, self.sr = path, start, stop, sr
        self.to = int(round(sr * 2.0 ** (pitch / 12.0)))
        self.ratio = self.to / sr                             # samples of the file to one of ours
        # (the first aresample: a file at another rate, 48 kHz say, has to be at ours before it's played faster)
        self.af = f"aformat=sample_fmts=fltp,aresample={sr},asetrate={self.to},aresample={sr}" if pitch else None
        self._stream: audio_io.Stream | None = None
        self._at = 0                                          # the sample the stream has got to
        self._a, self._x = 0, np.zeros((2, 0), np.float32)    # what's in hand: samples _a.. of the song

    def _open(self, lo: int):
        """Start decoding a bit before sample lo - where a sample of ours and one of the file's fall together, so
        that starting anywhere gives the very same samples."""
        grid = self.to // math.gcd(self.to, self.sr)
        m = int(max(0.0, lo - self.WARM * self.sr) * self.ratio) // grid * grid
        src = self.start + m
        if src >= 0:
            self._at = m * self.sr // self.to
        else:
            src, self._at = 0, int(round(-self.start / self.ratio))
        self._stream = audio_io.Stream(self.path, self.sr, 2, src / self.sr, max(0.0, (self.stop - src) / self.sr), self.af)

    def fetch(self, lo: int, hi: int) -> np.ndarray:
        """Samples lo..hi (2, n), to look at only: silence before the file's start and after its end. (Asked for in
        order: going back more than KEEP means starting again.)"""
        if self._x.shape[1] and lo < self._a:
            self.close()
        some = self._x.shape[1] > 0
        have = self._a + self._x.shape[1]
        if hi > have or not some:
            on = some and lo < have                           # (it follows on from what's in hand)
            a = max(self._a, lo - self.KEEP) if on else lo
            x = np.zeros((2, hi - a), np.float32)
            pos = have if on else a
            if on:
                x[:, :pos - a] = self._x[:, a - self._a:]
            if self._stream is not None and pos - self._at > self.JUMP * self.sr:
                self.close()
            if self._stream is None:
                self._open(pos)
            if self._at < pos:
                self._stream.skip(pos - self._at)
                self._at = pos
            if self._at < hi:
                self._stream.read_into(x[:, self._at - a:])
                self._at = hi
            self._a, self._x = a, x
        return self._x[:, lo - self._a:hi - self._a]

    def close(self):
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        self._a, self._x = 0, np.zeros((2, 0), np.float32)


class _Straight(tempo.Rolling):
    """A song at its own speed and pitch: just its samples, from `off` on (less those of `minus`)."""

    def __init__(self, reader: _Reader, off: int, first: int = 0, minus: _Reader | None = None):
        super().__init__(first)
        self.source, self.off, self.minus = reader, off, minus

    def _more(self):
        a = self.off + self.done
        x = self.source.fetch(a, a + (1 << 17))
        return x if self.minus is None else x - self.minus.fetch(a, a + (1 << 17))

    def follow(self, source: _Reader, a: int, b: int):
        return source.fetch(self.off + a, self.off + b)


class _Take:
    """How a song is played in the mix: its file, from where, at what pitch and speeds. open() -> its audio, made as
    it's asked for; follow() -> one of its stems in perfect step with it."""

    def __init__(self, path, t, curve, an=None, sr: int = SR, lag: float = 0.0):
        self.path, self.t, self.curve, self.an, self.sr, self.lag = path, t, curve, an, sr, lag
        self.n = max(1, int(round(curve.total * sr)))
        ratio = round(sr * 2.0 ** (t.pitch / 12.0)) / sr
        self.margin = (tempo.WIN + tempo.SEEK + 64) / sr * ratio + 0.05
        self.start = int(round(max(0.0, t.src_start - self.margin) * sr))
        self.flat = t.pitch == 0 and np.allclose(getattr(curve, "r", 1.0), 1.0, atol=1e-6)
        self.readers: list[_Reader] = []
        self.stems: dict = {}                      # the stems being read just now

    def reader(self, path=None, lag: float = 0.0) -> _Reader:
        return _Reader(path or self.path, int(round(self.start + lag * self.sr)),
                       int((self.t.src_end + lag + self.margin) * self.sr) + 1, self.t.pitch, self.sr)

    def open(self, first: int = 0, without=None):
        """first: the first sample that will be asked for. without: a stem to take out of it all the way through."""
        t, sr, an, curve = self.t, self.sr, self.an, self.curve
        song = self.reader()
        minus = self.reader(without, self.lag) if without else None
        self.readers = [x for x in (song, minus) if x is not None]
        if self.flat:                              # natural speed: no stretching at all
            self.audio = _Straight(song, int(round(t.src_start * sr)) - self.start, first, minus)
            return self.audio
        anchors = None
        if an is not None:                         # make every beat land exactly where the speed curve says
            k0 = int(math.ceil((t.src_start - an.grid_origin) / an.beat_period))
            k1 = int(math.floor((t.src_end - an.grid_origin) / an.beat_period))
            anchors = curve.mix_time(an.grid_origin + an.beat_period * np.arange(k0, k1 + 1)) * sr
            # (starting in the middle: a beat early, from where on it's the same as if it had started at the start)
            first -= int(1.1 * an.beat_period / float(np.min(curve.r)) * sr) + 2 * tempo.HOP
        elif first > 0:
            first -= sr
        start_s = self.start / sr

        def tau(u):   # which sample of the file (as the reader counts them) should be playing at output sample u
            return (curve.src_time(np.asarray(u) / sr) - start_s) * sr / song.ratio

        self.audio = tempo.Stretcher(song, tau, self.n, anchors, max(0, first) // tempo.HOP * tempo.HOP, minus=minus)
        return self.audio

    def follow(self, stem, a: int, b: int) -> np.ndarray:
        """Samples a..b of a stem of the song (its file stays open for more: see done_with_stems)."""
        if stem not in self.stems:
            self.stems[stem] = self.reader(stem, self.lag)
        return self.audio.follow(self.stems[stem], a, b)

    def done_with_stems(self, but=()):
        for f in [f for f in self.stems if f not in but]:
            self.stems.pop(f).close()

    def close(self):
        self.done_with_stems()
        for r in self.readers:
            r.close()
        self.readers = []


def render_track_audio(path, t, curve, an=None, sr: int = SR, stems: dict | None = None, lag: float = 0.0):
    """One song, cut to its bounds, moved to the speed profile `curve` and shifted
    `t.pitch` semitones. Returns exactly curve.total seconds of audio, shape (2, n).

    stems: {name: file} to render alongside, stretched in perfect step with the song (so a stem can be
    subtracted from it); the result is then (audio, {name: audio}). lag: how much later the stems' files start."""
    take = _Take(path, t, curve, an, sr, lag)
    try:
        y = take.open().get(0, take.n)
        if stems is None:
            return y
        out = {}
        for k, f in sorted(stems.items()):
            out[k] = take.follow(f, 0, take.n)
            take.done_with_stems()
        return y, out
    finally:
        take.close()


def render_stems(path, t, curve, stems: dict, an=None, sr: int = SR, lag: float = 0.0) -> dict:
    """Only the stems of render_track_audio: {name: audio}. (The song itself is gone through for the timing, but not
    kept.)"""
    take = _Take(path, t, curve, an, sr, lag)
    try:
        song = take.open()
        if not take.flat:
            for a in range(0, take.n, 30 * sr):
                song.get(a, min(take.n, a + 30 * sr))
                song.drop(a + 30 * sr)
        out = {}
        for k, f in sorted(stems.items()):
            out[k] = take.follow(f, 0, take.n)
            take.done_with_stems()
        return out
    finally:
        take.close()


# ------------------------------------------------------------------ transitions
def transition_curves(kind: str, L: int):
    """Gain curves over the overlap: (out_low, out_high, in_low, in_high)."""
    return _gains_at(kind, np.linspace(0.0, 1.0, L, dtype=np.float64))


def _gains_at(kind: str, u: np.ndarray):
    """transition_curves at these moments of the blend (0..1)."""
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
    return _stem_gains_at(kind, np.linspace(0.0, 1.0, L, dtype=np.float64))


def _stem_gains_at(kind: str, u: np.ndarray):
    """stem_curves at these moments of the blend (0..1)."""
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
    lp = dsp.butter(2, LR_CROSSOVER_HZ, "low", fs=sr, output="sos")
    hp = dsp.butter(2, LR_CROSSOVER_HZ, "high", fs=sr, output="sos")
    lp, hp = np.vstack([lp, lp]), np.vstack([hp, hp])
    return dsp.sosfilt(lp, x, axis=-1), dsp.sosfilt(hp, x, axis=-1)


def _both_bands(x: np.ndarray, sr: int):
    """The two bands of _linkwitz_riley added up, which is what plays between two blends: every frequency at full
    strength, its phase turned a little. (One simple filter does the same as the four.)"""
    _, _, _, _, a1, a2 = dsp.butter(2, LR_CROSSOVER_HZ, "low", fs=sr, output="sos")[0]
    return dsp.sosfilt([[a2, a1, 1.0, 1.0, a1, a2]], x, axis=-1)


def _moments(L: int, a: int, b: int) -> np.ndarray:
    """np.linspace(0, 1, L)[a:b], without making the rest of it."""
    u = np.arange(a, b, dtype=np.float64)
    if L > 1:
        u *= 1.0 / (L - 1)
        if b == L and b > a:
            u[-1] = 1.0
    return u


# --------------------------------------------------------------------- one song in the mix
class _Fx(NamedTuple):
    """One effect of a song: over samples a..b, reading from sample `reads` on, changing what's before `upto`."""
    type: str
    params: dict
    a: int
    b: int
    reads: int
    upto: int


def _spans(effects, n: int, N: int, bpm: float, sr: int, mute_start: bool = False, mute_end: bool = False) -> list[_Fx]:
    """A song's effects in the order they're applied (n: its length, N: with room for its echoes)."""
    # the ones that stop the song last, because they silence everything after them
    effs = [e for e in effects if not (mute_start if e.anchor == "start" else mute_end)]
    effs.sort(key=lambda e: (e.type in fxmod.STOPPERS, e.offset))
    out = []
    for e in effs:
        a = int(round(e.offset * sr)) if e.anchor == "start" else n + int(round(e.offset * sr))
        a = min(max(0, a), N)
        b = max(a, min(a + int(round(e.duration * sr)), N))
        reads, upto = fxmod.reach(e.type, a, b, e.params, sr, bpm, N)
        if b - a >= 32:
            out.append(_Fx(e.type, e.params, a, b, reads, upto))
    return out


def _apply_effects(buf: np.ndarray, track, n: int, bpm: float, sr: int, mute_start: bool = False,
                   mute_end: bool = False) -> np.ndarray:
    """A song's effects on the whole of it (buf: with room for the echoes at the end)."""
    for f in _spans(track.effects, n, buf.shape[1], bpm, sr, mute_start, mute_end):
        buf = fxmod.apply_effect(buf, f.a, f.b - f.a, {"type": f.type, "params": f.params}, sr, bpm)
    return buf


class _Song:
    """A song on its way into the mix: stretched, blended with its neighbours and run through its effects, a stretch at
    a time. Its samples are counted from where it comes in; there are N of them, its echoes after its end included."""

    SETTLE = 0.1                       # seconds the band filters are run before what's needed (they forget quickly)
    BLOCK = 1 << 17                    # samples worked on at a time (3 seconds)

    def __init__(self, t, slot: Slot, an, path, kinds: dict, bpm: float, sr: int, first: int = 0,
                 notes: list | None = None, settings=None):
        self.t, self.slot, self.sr, self.bpm = t, slot, sr, t.bpm or bpm
        self.n, self.N = slot.length, slot.length + int(fxmod.TAIL_SECONDS * sr)
        self.L_in, self.L_out = slot.overlap_in, slot.overlap_out
        # the blends' types, after any fall-back (none where the songs just follow on)
        self.t_in = kinds.get(id(slot.trans_in)) if slot.trans_in and self.L_in > 0 else None
        self.t_out = kinds.get(id(slot.trans_out)) if slot.trans_out and self.L_out > 0 else None
        self.split = "eq_swap" in (self.t_in, self.t_out)       # it goes through the bass / treble split
        self.crowded = self.L_in + self.L_out > self.n          # so short that its two blends overlap: done in one go
        self.fx = _spans(t.effects, self.n, self.N, self.bpm, sr, bool(slot.trans_in and not slot.trans_in.fx),
                         bool(slot.trans_out and not slot.trans_out.fx))
        self.stems, lag, vocals = {}, 0.0, None
        want = {s for k in (self.t_in, self.t_out) if k in STEM_KINDS for s in stems_needed(k)}
        if want or getattr(t, "no_vocals", False):
            from . import stems as stemmod
            files = stemmod.cached(t.song_id) or {}
            if getattr(t, "no_vocals", False):                  # (the singer is out all the way, blends included)
                vocals = files.get("vocals")
                want.discard("vocals" if vocals else "")
                if vocals is None and notes is not None:
                    notes.append(f"\"{an.title or t.song_id}\" still has its vocals: it hasn't been split into stems yet.")
            self.stems = {s: files[s] for s in STEM_NAMES if s in want and s in files}
            if self.stems or vocals:
                lag = stemmod.lag(t.song_id, path)
        self.volume = levels.gain_for(t, an, settings or MixSettings(), path, slot.curve, self.n, sr, vocals, lag)
        self.take = _Take(path, t, slot.curve, an, sr, lag)
        self.audio = self.take.open(self._from(self._needs(first, self.N)[2]), without=vocals)

    def close(self):
        self.take.close()

    def _gain(self, a: int, b: int) -> np.ndarray:
        """The song's volume at its samples a..b."""
        return np.interp(np.arange(a, b), *self.volume).astype(np.float32)

    # ---- what has to be known for what
    def _from(self, lo: int) -> int:
        """The first sample of the song itself it takes to get sample lo right."""
        return max(0, min(lo, self.n) - (int(self.SETTLE * self.sr) if self.split else 0))

    def _needs(self, lo: int, hi: int):
        """What it takes to get samples lo..hi right: (the effects heard there, whether the echo-out's echoes are,
        and the samples from..to that have to be right before them). An effect needs all of the stretch it works on:
        a stutter repeats its first beat, a reverse starts from its end."""
        use = []
        for f in reversed(self.fx):
            if f.a < hi and f.upto > lo:
                use.append(f)
                lo, hi = min(lo, f.reads), max(hi, f.b)
        n, L_in, L_out = self.n, self.L_in, self.L_out
        ring = False
        if self.t_out == "echo_out":
            D, _fb, K = fxmod._repeats(self.sr, self.bpm, _ECHO_OUT)
            if hi > n - L_out and lo < n + K * D:
                ring, lo, hi = True, min(lo, n - L_out), max(hi, n)
        if self.t_out == "power_down" and hi > n - L_out + int(0.3 * L_out):
            lo = min(lo, n - L_out + int(0.3 * L_out))
            hi = max(hi, n - L_out + int(0.3 * L_out) + int(0.45 * L_out))
        if self.t_out == "filter_fade" and hi > n - L_out:
            lo = min(lo, n - L_out)
        if self.t_in == "filter_fade" and lo < L_in or self.t_in == "drop_swap" and lo < int(L_in * 0.5):
            lo = 0
        if self.crowded and lo < n:
            lo, hi = 0, max(hi, n)
        return use[::-1], ring, lo, hi

    # ---- the audio
    def part(self, q0: int, q1: int) -> np.ndarray:
        """Samples q0..q1 (2, n) as they go into the mix. (Asked for in order.)"""
        use, ring, lo, hi = self._needs(q0, q1)
        self.heard = set()
        buf = np.zeros((2, hi - lo), np.float32)
        m = min(hi, self.n)
        if m > lo:
            x0 = self._from(lo)
            raw = self.audio.get(x0, m)
            raw *= self._gain(x0, x0 + raw.shape[1])
            self._shape(raw, x0, lo, m, buf)
            if ring:
                self._ring(raw, x0, lo, buf)
            del raw
        for f in use:
            buf = fxmod.apply_effect(buf, f.a - lo, f.b - f.a, {"type": f.type, "params": f.params}, self.sr, self.bpm)
        self.take.done_with_stems(but=self.heard)
        if q1 < self.N:
            self.audio.drop(self._from(self._needs(q1, self.N)[2]))
        return buf[:, q0 - lo:q1 - lo]

    def _ring(self, raw, x0: int, lo: int, buf):
        """Echo out: the part of the song that's fading away is fed to an echo, whose repeats carry on after it."""
        a, L = self.n - self.L_out, self.L_out
        u = np.linspace(0.0, 1.0, L)
        send = raw[:, a - x0:a - x0 + L] * (_up(u, 0.3, 0.38) * _down(u, 0.42, 0.5))[None, :].astype(np.float32)
        wet = fxmod.fx_echo(send, self.sr, self.bpm, _ECHO_OUT)
        end = min(buf.shape[1], a - lo + wet.shape[1])
        buf[:, a - lo:end] += wet[:, :end - (a - lo)]

    def _shape(self, raw, x0: int, a: int, b: int, out):
        """Samples a..b with the song's fades, its side of the blends and what its stems do in them, into out.
        raw: the song itself from sample x0 on."""
        n, sr = self.n, self.sr
        cuts = [a, b] if self.crowded else sorted({a, b, *(c for c in (self.L_in, n - self.L_out) if a < c < b)})
        for lo, hi in zip(cuts, cuts[1:]):
            coming, going = lo < self.L_in, hi > n - self.L_out
            blend = coming or going
            # (blends that run the song through a filter of their own, or slow it down, need all of it at once)
            whole = self.crowded or coming and self.t_in in ("filter_fade", "drop_swap") \
                or going and self.t_out in ("filter_fade", "power_down")
            step = hi - lo if whole else self.BLOCK
            for p in range(lo, hi, step):
                q = min(hi, p + step)
                if blend:
                    y = self._blend(raw, x0, p, q)
                elif self.split:
                    s = max(x0, p - int(self.SETTLE * sr))
                    y = _both_bands(raw[:, s - x0:q - x0], sr)[:, p - s:]
                else:
                    y = raw[:, p - x0:q - x0]
                out[:, p - a:q - a] = y
        # tiny edge fades against clicks (longer at the very start/end of the mix)
        f_in = int(0.004 * sr) if self.slot.start > 0 else int(0.02 * sr)
        f_out = int(0.004 * sr)
        if a < f_in:
            k = min(b, f_in) - a
            out[:, :k] *= np.linspace(0, 1, f_in)[a:a + k]
        if b > n - f_out:
            k = max(a, n - f_out)
            out[:, k - a:b - a] *= np.linspace(1, 0, f_out)[k - (n - f_out):b - (n - f_out)]

    def _bands(self, x, x0: int, p: int):
        """The bass and treble of samples p.. of x (which starts at sample x0)."""
        s = max(x0, p - int(self.SETTLE * self.sr))
        low, high = _linkwitz_riley(x[:, s - x0:], self.sr)
        return low[:, p - s:], high[:, p - s:]

    def _blend(self, raw, x0: int, p: int, q: int) -> np.ndarray:
        """Samples p..q, in a blend on one side (or both, for a very short song)."""
        n, sr, L_in, L_out = self.n, self.sr, self.L_in, self.L_out
        lo, hi = np.ones(q - p), np.ones(q - p)
        g = {s: np.ones(q - p) for s in STEM_NAMES} if self.t_in in STEM_KINDS or self.t_out in STEM_KINDS else None
        for kind, L, start, side in ((self.t_in, L_in, 0, 1), (self.t_out, L_out, n - L_out, 0)):
            a, b = max(p, start), min(q, start + L)
            if not kind or b <= a:
                continue
            u, here = _moments(L, a - start, b - start), slice(a - p, b - p)
            if kind in STEM_KINDS:
                for s, c in _stem_gains_at(kind, u)[side].items():
                    g[s][here] *= c
            else:
                c = _gains_at(kind, u)
                lo[here] *= c[2 * side]
                hi[here] *= c[2 * side + 1]
        if self.split:
            low, high = self._bands(raw[:, :q - x0], x0, p)
            y = low * lo + high * hi
        else:
            y = raw[:, p - x0:q - x0] * lo
        if g is not None:
            # The stems of a song never add up to it exactly, so the song itself stays the base: everything follows
            # the "other" gain, and each stem that should be louder or quieter than that is added or taken away.
            # A stem goes through the same fades as the song (on the side of a normal blend those still apply), and
            # through the same band split when there is one (it shifts phase; the stem must follow suit).
            rest = g["other"]
            y *= rest
            for s, file in self.stems.items():
                d = g[s] - rest
                if s == "other" or not np.any(d):
                    continue
                s0 = self._from(p)
                self.heard.add(file)
                audio = self.take.follow(file, s0, q)
                audio *= self._gain(s0, s0 + audio.shape[1])
                if self.split:
                    low, high = self._bands(audio, s0, p)
                    y += (low * lo + high * hi) * d
                else:
                    y += audio[:, p - s0:] * lo * d
        # blends that change the sound itself, over their stretch of the song
        if self.t_out == "filter_fade" and q > n - L_out:          # the old song closes down to its bass...
            a = n - L_out - p
            y[:, a:] = fxmod.fx_filter(y[:, a:], sr, 120.0, {"mode": "lowpass", "start_hz": 18000.0, "end_hz": 220.0,
                                                             "q": 0.9}, total=L_out)
        if self.t_in == "filter_fade" and p == 0:                  # ...as the new one opens up from its treble
            y[:, :L_in] = fxmod.fx_filter(y[:, :L_in], sr, 120.0, {"mode": "highpass", "start_hz": 2000.0,
                                                                   "end_hz": 25.0, "q": 0.9}, total=L_in)
        if self.t_in == "drop_swap" and p == 0:                    # (the build: just its top end, until the drop)
            m = int(L_in * 0.5)
            y[:, :m] = fxmod.fx_filter(y[:, :m], sr, 120.0, {"mode": "highpass", "start_hz": 900.0, "end_hz": 500.0,
                                                              "q": 0.8}, total=m)
        if self.t_out == "power_down" and q > n - L_out + int(0.3 * L_out):    # slows to a stop over its middle
            y = fxmod.fx_tape_stop(y, n - L_out + int(0.3 * L_out) - p, int(0.45 * L_out), sr, 1.4)
        return y


_ECHO_OUT = {"beats": 0.75, "feedback": 0.7, "level": 0.6, "damp_hz": 4500.0}


# ----------------------------------------------------------------------- master
class Limiter:
    """The master limiter (see master_limit) for a mix that comes a stretch at a time: push() gives back what's
    finished, which is a few hundredths of a second behind, as it looks at what's coming."""

    def __init__(self, sr: int = SR, ceiling_db: float = -1.0):
        self.thr = 10 ** (ceiling_db / 20)
        self.win = (int(0.004 * sr) | 1) * 4
        self.around = self.win * 2                  # (max filter + smoothing reach that far each side)
        self._hold = np.zeros((2, 0), np.float32)
        self._given = 0                             # how much of _hold has been given back already

    def push(self, x: np.ndarray, last: bool = False) -> np.ndarray:
        ext = np.concatenate([self._hold, x], axis=1) if self._hold.shape[1] else x
        upto = ext.shape[1] if last else max(self._given, ext.shape[1] - self.around)
        out = ext[:, self._given:upto]
        peak = np.abs(ext).max(axis=0) if ext.shape[1] else np.zeros(0)
        if peak.size and peak.max() > self.thr:
            gain = np.minimum(1.0, self.thr / (dsp.maximum_filter1d(peak, size=self.win) + 1e-9))
            # same window as the max filter, so the smoothed gain never lets a peak through
            gain = dsp.uniform_filter1d(gain, size=self.win)
            out = (out * gain[None, self._given:upto]).astype(np.float32)
        keep = max(0, upto - self.around)
        self._hold, self._given = ext[:, keep:].copy(), upto - keep
        return out


def master_limit(mix: np.ndarray, ceiling_db: float = -1.0, sr: int = SR) -> np.ndarray:
    """The mix with its peaks held under `ceiling_db` (a long one a minute at a time, in place)."""
    lim = Limiter(sr, ceiling_db)
    n, step = mix.shape[1], 60 * sr
    if n <= 2 * step:
        return lim.push(mix, last=True)
    done = 0
    for a in range(0, n, step):
        y = lim.push(np.array(mix[:, a:a + step], dtype=np.float32), last=a + step >= n)
        mix[:, done:done + y.shape[1]] = y
        done += y.shape[1]
    return mix


def effective_types(plan: MixPlan, notes: list | None = None) -> dict:
    """The transition type actually used for each transition (keyed by id(transition)): a stem transition
    needs both songs to have been split into stems, otherwise it is played as a normal bass-swap blend."""
    out = {}
    have = {}
    song_of = {t.uid: t.song_id for t in plan.tracks}
    for i, tr in enumerate(plan.transitions):
        kind = tr.type
        if kind in STEM_KINDS:
            from . import stems as stemmod
            pair = (song_of[tr.from_uid], song_of[tr.to_uid])
            for sid in pair:
                if sid not in have:
                    have[sid] = set(stemmod.cached(sid) or {})
            ok = lambda k: all(set(stems_needed(k)) <= have[sid] for sid in pair)  # noqa: E731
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


class MixRun:
    """The mix made in order, from sample `start` on: take(b) gives the next stretch of it, up to sample b (before the
    master limiter). Only the songs playing just then are open, each with a few seconds of it in memory."""

    def __init__(self, plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str], sr: int = SR,
                 start: int = 0, notes: list | None = None, slots: list[Slot] | None = None, kinds: dict | None = None):
        missing = sorted({lib[t.song_id].title or t.song_id for t in plan.tracks if t.song_id not in paths})
        if missing:
            raise MissingSongsError("Cannot find these songs: " + ", ".join(missing))
        if not plan.tracks:
            raise ValueError("The mix has no tracks")
        self.plan, self.lib, self.paths, self.sr, self.notes = plan, lib, paths, sr, notes
        self.slots = slots if slots is not None else timeline(plan, sr)
        self.kinds = kinds if kinds is not None else effective_types(plan, notes)
        self.tail = int(fxmod.TAIL_SECONDS * sr)
        self.total = self.slots[-1].end + self.tail
        self.at = start
        self.song = 0                              # the last song that has come in (0 = the first)
        self._open: dict[int, _Song] = {}

    def take(self, b: int) -> np.ndarray:
        a, b = self.at, min(b, self.total)
        out = np.zeros((2, max(0, b - a)), np.float32)
        for i, sl in enumerate(self.slots):
            if sl.start >= b or sl.end + self.tail <= a:
                continue
            q0, q1 = max(0, a - sl.start), min(sl.length + self.tail, b - sl.start)
            song = self._open.get(i)
            if song is None:
                t = self.plan.tracks[i]
                song = self._open[i] = _Song(t, sl, self.lib[t.song_id], self.paths[t.song_id], self.kinds,
                                             self.plan.master_bpm, self.sr, q0, self.notes, self.plan.settings)
            out[:, sl.start + q0 - a:sl.start + q1 - a] += song.part(q0, q1)
            self.song = max(self.song, i)
            if q1 >= song.N:
                self._open.pop(i).close()
        self.at = max(a, b)
        return out

    def close(self):
        for song in self._open.values():
            song.close()
        self._open.clear()


def mix_blocks(plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str], sr: int = SR, progress=None,
               notes: list | None = None, step: float = 5.0):
    """The finished mix, in order, as (2, n) blocks of about `step` seconds: for saving it as it's made. It ends a
    quarter of a second after its last sound."""
    run = MixRun(plan, lib, paths, sr, notes=notes)
    master = Limiter(sr)
    quiet: list[np.ndarray] = []                   # silence: only part of the mix when there's more sound after it
    heard = False
    try:
        while run.at < run.total:
            if progress:
                progress(f"rendering {run.song + 1}/{len(run.slots)}", 0.97 * run.at / run.total)
            x = run.take(run.at + int(step * sr))
            loud = np.nonzero(np.abs(x).max(axis=0) > 1e-4)[0]
            if not len(loud):
                quiet.append(x)
                continue
            for q in quiet:
                yield master.push(q)
            heard, upto = True, int(loud[-1]) + 1
            yield master.push(x[:, :upto])
            quiet = [x[:, upto:].copy()]
        if progress:
            progress("mastering", 0.97)
        room = int(0.25 * sr) - 1 if heard else run.total
        for q in quiet:
            yield master.push(q[:, :room])
            room = max(0, room - q.shape[1])
        yield master.push(np.zeros((2, 0), np.float32), last=True)
    finally:
        run.close()


def render_mix(plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str],
               sr: int = SR, progress=None, notes: list | None = None,
               window: tuple[float, float] | None = None) -> np.ndarray:
    """The whole mix as audio (2, n), in memory: an hour is over a gigabyte. (To save it, or to use it from a file, there's
    save_mix.) With window=(start, end) in seconds, only that stretch of the mix is rendered (and returned): just the
    songs playing then, and only the parts of them that are heard."""
    if window is not None:
        run = MixRun(plan, lib, paths, sr, max(0, int(window[0] * sr)), notes)
        try:
            if min(run.total, int(window[1] * sr)) <= run.at:
                raise ValueError("That part of the mix is empty")
            return master_limit(run.take(int(window[1] * sr)), -1.0, sr)
        finally:
            run.close()
    slots = timeline(plan, sr)
    mix = np.empty((2, (slots[-1].end if slots else 0) + int(fxmod.TAIL_SECONDS * sr)), np.float32)
    n = 0
    for x in mix_blocks(plan, lib, paths, sr, progress, notes):
        mix[:, n:n + x.shape[1]] = x
        n += x.shape[1]
    return mix[:, :n]


def save_mix(plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str], out_path, sr: int = SR, progress=None,
             notes: list | None = None, metadata: dict | None = None, quality: str | None = None, most: float | None = None) -> tuple[Path, float]:
    """Render the mix straight into an audio file, whatever its length. Returns (file, seconds). quality: see audio_io.Writer.
    The file appears when it's finished: if that's stopped or fails, one that was there before stays as it was.
    most: stop after this many seconds, fading out before that. (Should the old file be in use by then, the new one goes beside it as "name (2)" rather than being lost.)"""
    out_path = Path(out_path)
    if out_path.exists():
        with open(out_path, "r+b"):                # (in use by a player, say: better to know now than at the end)
            pass
    slots = timeline(plan, sr)
    frames = (slots[-1].end if slots else 0) + int(fxmod.TAIL_SECONDS * sr)
    part = out_path.with_name(f"{out_path.stem}.part{out_path.suffix}")
    w = audio_io.Writer(part, sr, 2, frames, metadata, quality)
    try:
        last, fade = int(most * sr) if most else None, 8 * sr
        for x in mix_blocks(plan, lib, paths, sr, progress, notes):
            if last is not None and w.frames + x.shape[1] > last - fade and frames > last + fxmod.TAIL_SECONDS * sr:
                x = x[:, :max(0, last - w.frames)]
                x = x * np.clip((last - w.frames - np.arange(x.shape[1], dtype=np.float32)) / fade, 0, 1)
            if x.shape[1]:
                w.write(x)
            if last is not None and w.frames >= last:
                break
        w.close()
    except BaseException:
        w.discard()
        raise
    return audio_io.put_in_place(part, out_path), w.frames / sr
