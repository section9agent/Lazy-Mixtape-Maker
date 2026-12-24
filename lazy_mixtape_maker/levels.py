"""How loud every song is from moment to moment, and the volume it's played at so that the whole mix stays level.

Measured as LUFS Lab does: in full stereo, per ITU-R BS.1770 (see loudness.py), on just the part of the song that's
played. (Measured in mono, wide and reverby music seems up to 3 dB quieter than it is, and ended up louder than the
rest.) Then LUFS Lab's leveler rides the volume of the long quiet and loud stretches of a song. It looks at several
seconds at a time, so beats, drops and single notes keep their punch; only the slow ups and downs are evened out.

A song is measured once, in about a second, and remembered on this computer."""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

from . import audio_io, dsp, loudness
from .audio_io import SR

BLOCK = 0.4                          # seconds a measurement is over (a BS.1770 block)
TARGET = -14.0                       # LUFS (LUFS Lab's usual for music)
# name -> (how much of the way a stretch is moved to the song's level, most dB up, most dB down, dB below the song's
# level from where on it's left alone: fades and near silence follow what's next to them)
STRENGTHS = {"off": (0.0, 0.0, 0.0, 20.0), "gentle": (0.50, 8.0, 8.0, 16.0), "medium": (0.75, 12.0, 10.0, 20.0),
             "strong": (1.0, 15.0, 12.0, 25.0)}
LABELS = {"off": "Same volume for every song, nothing more", "gentle": "Gentle: also evens out long quiet and loud stretches a little",
          "medium": "Medium: evens them out well (recommended)", "strong": "Strong: as even as it gets"}
WINDOW, SMOOTH = 20, 8               # blocks: 8 seconds are looked at, and the volume moves over some 6
UP, DOWN = 24.0, 24.0                # the most a song's volume is changed in all

_memory: OrderedDict = OrderedDict()
_lock, _busy = threading.Lock(), {}


def _measure(path, minus=None, lag: float = 0.0) -> np.ndarray:
    """The power of each BLOCK of a song (less a stem, whose file starts `lag` seconds later), K-weighted, both channels."""
    n = int(BLOCK * SR)
    step, warm = 75 * n, SR // 2                         # half a minute at a time, the filter run in for half a second
    song = audio_io.Stream(path, SR, 2)
    stem = audio_io.Stream(minus, SR, 2, max(0.0, lag)) if minus else None
    sos = loudness.k_weighting_sos(SR)
    before, out = np.zeros((2, warm), np.float32), []
    try:
        while True:
            x = np.zeros((2, step), np.float32)
            got = song.read_into(x)
            if stem is not None:
                y = np.zeros_like(x)
                stem.read_into(y)
                x -= y
            m = got // n
            if m:
                y = dsp.sosfilt(sos, np.concatenate([before, x[:, :m * n]], axis=1).astype(np.float64), axis=1)[:, warm:]
                out.append((y ** 2).reshape(2, m, n).sum(axis=(0, 2)) / n)
            if got < step:
                break
            before = x[:, -warm:]
    finally:
        song.close()
        if stem is not None:
            stem.close()
    return np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)


def _file(name: str) -> Path:
    from .visuals import data_dir
    return data_dir() / "levels" / f"{name}.npy"


def of(song_id: str, path, minus=None, lag: float = 0.0) -> np.ndarray:
    """A song's power, block by block (measured the first time it's needed; empty if it can't be read)."""
    name = "".join(c for c in str(song_id) if c.isalnum() or c in "-_")[:80] + ("-novocals" if minus else "")
    file = _file(name)
    key = str(file)
    with _lock:
        if key in _memory:
            _memory.move_to_end(key)
            return _memory[key]
        mine = _busy.setdefault(key, threading.Lock())
    with mine:                                           # (one measures, the others wait for it)
        with _lock:
            if key in _memory:
                return _memory[key]
        try:
            p = np.load(file, allow_pickle=False)
            if p.ndim != 1:
                raise ValueError
        except (OSError, ValueError, EOFError):
            try:
                p = _measure(path, minus, lag)
            except (OSError, audio_io.AudioError):
                return np.zeros(0, np.float32)
            try:
                file.parent.mkdir(parents=True, exist_ok=True)
                part = file.with_name(f"{file.stem}.{threading.get_ident()}.part.npy")
                np.save(part, p)
                part.replace(file)
            except OSError:
                pass
        with _lock:
            _memory[key] = p
            _busy.pop(key, None)
            while len(_memory) > 2000:
                _memory.popitem(last=False)
        return p


def ride(p: np.ndarray, strength: str = "medium", target: float = TARGET) -> np.ndarray | None:
    """The volume (dB) for each block of what's played of a song, for it to be at `target` LUFS as a whole and level
    along the way. None if there's nothing to measure."""
    if len(p) < 3:
        return None
    ref = loudness.integrated_lufs(p)
    if not math.isfinite(ref):
        return None
    much, up, down, gate = STRENGTHS.get(strength, STRENGTHS["medium"])
    g = np.zeros(len(p))
    if much:
        near = -0.691 + 10 * np.log10(dsp.uniform_filter1d(p.astype(np.float64), size=WINDOW, mode="nearest") + 1e-12)
        ok = near > ref - gate
        g = np.interp(np.arange(len(p)), np.flatnonzero(ok), np.clip((ref - near)[ok] * much, -down, up))
        for _ in range(2):
            g = dsp.uniform_filter1d(g, size=SMOOTH, mode="nearest")
    now = loudness.integrated_lufs(p * 10.0 ** (g / 10))     # (measured again with the riding done, and put right)
    return np.clip(g + (target - now if math.isfinite(now) else target - ref), -DOWN, UP)


def gain_for(t, an, settings, path, curve, n: int, sr: int, minus=None, lag: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """-> (samples of the song as it plays, the factor its sound is multiplied by there), to be joined by lines."""
    from .plan import base_gain_db
    own = t.gain_db - base_gain_db(settings, an) if an is not None else 0.0     # a volume set for this song on top
    p = of(t.song_id, path, minus, lag)
    a = max(0, int(t.src_start / BLOCK))
    g = ride(p[a:max(a + 3, int(math.ceil(t.src_end / BLOCK)))], settings.leveling, settings.level_lufs)
    if g is None:                                        # (silent, or a file that can't be measured)
        return np.array([0.0]), np.array([10 ** (t.gain_db / 20)])
    at = np.linspace(0.0, n, max(2, int(n / sr / 0.1) + 1))
    src = np.asarray(curve.src_time(at / sr))
    return at, 10 ** ((np.interp(src, (a + np.arange(len(g)) + 0.5) * BLOCK, g) + own) / 20)


class Warmer:
    """Measures a project's songs one by one in the background, so that playing doesn't have to wait for it."""

    def __init__(self):
        self._todo: list[tuple[str, str]] = []
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def want(self, songs: list[tuple[str, str]]) -> None:
        with self._lock:
            self._todo = [x for x in songs if x[1]]
            if self._todo and self._thread is None:
                self._thread = threading.Thread(target=self._run, name="levels", daemon=True)
                self._thread.start()

    def _run(self):
        while True:
            with self._lock:
                if not self._todo:
                    self._thread = None
                    return
                sid, path = self._todo.pop(0)
            try:
                of(sid, path)
            except Exception:  # noqa: BLE001 - (it's measured again when it's played, and any trouble shown then)
                pass

    def stop(self):
        with self._lock:
            self._todo = []
