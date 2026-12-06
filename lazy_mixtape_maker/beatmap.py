"""Beat mapping by hand (like ACID's Beatmapper).

The user places four lines on the first four beats of a bar - the first one is the downbeat - and, if they like,
a "check" line on the downbeat of a later bar. From those the song's tempo and beat grid are worked out exactly:

  * four beats: the tempo is the best straight-line fit through them (so one slightly-off line doesn't skew it),
  * a later bar: the tempo is pinned over that whole stretch (bars × 4 beats), which is far more precise.

The result replaces the song's grid (bpm, beat_period, grid_origin = the downbeat) and is kept with the song's
analysis, so every mix - and the app's own choices - use it. The automatic grid is remembered for "Back to
automatic"."""
from __future__ import annotations

import numpy as np

LABELS = ("Downbeat", "2", "3", "4")
MIN_BPM, MAX_BPM = 40.0, 250.0


class BeatMapError(ValueError):
    pass


def fit(marks) -> tuple[float, float]:
    """(seconds per beat, downbeat time) from consecutive beat marks (the first is the downbeat)."""
    m = np.asarray(marks, dtype=float)
    if len(m) < 2 or np.any(np.diff(m) <= 0):
        raise BeatMapError("The beat lines must be in order, left to right.")
    if len(m) == 2:
        period, origin = float(m[1] - m[0]), float(m[0])
    else:
        period, origin = np.polyfit(np.arange(len(m)), m, 1)
    period, origin = float(period), float(origin)
    if not (60.0 / MAX_BPM <= period <= 60.0 / MIN_BPM):
        raise BeatMapError(f"That works out at {60 / period:.1f} BPM - put the lines on four beats in a row.")
    return period, origin


def stretch(downbeat: float, check: float, bars: int) -> float:
    """Seconds per beat when the downbeat `bars` bars after `downbeat` is at `check`."""
    if bars < 1 or check <= downbeat:
        raise BeatMapError("The check line must be on a later bar's downbeat.")
    period = (check - downbeat) / (4.0 * bars)
    if not (60.0 / MAX_BPM <= period <= 60.0 / MIN_BPM):
        raise BeatMapError(f"That works out at {60 / period:.1f} BPM.")
    return period


def marks_from(period: float, origin: float) -> list[float]:
    return [origin + k * period for k in range(4)]


def is_mapped(an) -> bool:
    return bool(getattr(an, "beatmap", None))


def apply(an, period: float, origin: float, check: tuple[int, float] | None = None) -> None:
    """Give the song this beat grid (remembering the automatic one the first time)."""
    bm = dict(getattr(an, "beatmap", None) or {})
    if "auto" not in bm:
        bm["auto"] = {"bpm": an.bpm, "beat_period": an.beat_period, "grid_origin": an.grid_origin}
    an.beat_period = float(period)
    an.bpm = 60.0 / float(period)
    an.grid_origin = float(origin)
    bm["marks"] = marks_from(period, origin)
    if check:
        bm["check"] = [int(check[0]), float(check[1])]
    else:
        bm.pop("check", None)
    an.beatmap = bm


def reset(an) -> bool:
    """Back to the automatic grid. Returns whether anything changed."""
    bm = getattr(an, "beatmap", None) or {}
    if not bm:
        return False
    auto = bm.get("auto")
    if auto:
        an.bpm, an.beat_period, an.grid_origin = auto["bpm"], auto["beat_period"], auto["grid_origin"]
    an.beatmap = {}
    return True


def carry_over(old, new) -> None:
    """A song analysed again keeps the beat map the user made (its automatic grid is the new one)."""
    bm = getattr(old, "beatmap", None) or {}
    if not bm:
        return
    auto = {"bpm": new.bpm, "beat_period": new.beat_period, "grid_origin": new.grid_origin}
    new.bpm, new.beat_period, new.grid_origin = old.bpm, old.beat_period, old.grid_origin
    new.beatmap = {**bm, "auto": auto}


def onsets(y: np.ndarray, sr: int) -> np.ndarray:
    """Times of note attacks in a mono signal (for snapping the lines onto beats)."""
    import librosa
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=256)
    frames = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=256, backtrack=False, units="frames")
    return librosa.frames_to_time(frames, sr=sr, hop_length=256)


def snap(t: float, attacks: np.ndarray, within: float = 0.06) -> float:
    """The attack nearest `t` if one is within `within` seconds; otherwise `t`."""
    if attacks is None or not len(attacks):
        return t
    i = int(np.argmin(np.abs(attacks - t)))
    return float(attacks[i]) if abs(attacks[i] - t) <= within else t


def with_clicks(y: np.ndarray, sr: int, period: float, origin: float, t0: float, t1: float) -> np.ndarray:
    """The stretch t0..t1 of a (channels, n) signal with a click on every beat (a higher one on each downbeat),
    to hear whether the grid sits on the music."""
    a, b = max(0, int(t0 * sr)), min(y.shape[1], int(t1 * sr))
    out = y[:, a:b].astype(np.float32).copy() * 0.8
    n = int(0.03 * sr)
    tt = np.arange(n) / sr
    env = np.exp(-tt * 140.0)
    hi = (0.5 * np.sin(2 * np.pi * 1760 * tt) * env).astype(np.float32)
    lo = (0.4 * np.sin(2 * np.pi * 1100 * tt) * env).astype(np.float32)
    k0 = int(np.ceil((t0 - origin) / period))
    k = k0
    while True:
        t = origin + k * period
        if t >= t1:
            break
        i = int((t - t0) * sr)
        if 0 <= i < out.shape[1]:
            c = hi if k % 4 == 0 else lo
            m = min(n, out.shape[1] - i)
            out[:, i:i + m] += c[:m]
        k += 1
    return np.clip(out, -1.0, 1.0)
