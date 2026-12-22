"""What the music is doing at any moment, for the visuals.

Every Shadertoy visual can read the song it is playing over through extra uniforms (a visual only gets the ones
it uses, so ordinary Shadertoy code is unaffected):

    float iBpm             the tempo you hear now (the song's tempo times its mix speed)
    float iBeat            beats since the song's first downbeat (fract(iBeat) = where we are in the beat)
    float iBar             bars since the first downbeat (4 beats a bar)
    float iSongTime        seconds into the song (its own time, not the mix's)
    float iSongLength      the song's length in seconds
    float iSongProgress    0 at the song's start .. 1 at its end
    int   iSection         0 intro, 1 verse, 2 chorus, 3 bridge, 4 break, 5 outro
    float iSectionProgress 0 .. 1 through the current section
    float iEnergy          how loud / busy this bar is, 0 .. 1
    float iDrop            1 at a drop (a big chorus after something quieter), fading to 0 over four beats
    int   iSongIndex       which song of the mix this is (0 = the first)

and, for visuals that plan ahead (fixed for the whole song, in the song's own time, like iSongTime):

    float iSongBpm         the song's own tempo (it doesn't change with the mix speed)
    float iFirstBeat       when its first downbeat is, in iSongTime seconds
    float iDropTimes[8]    when its drops are, in order, in iSongTime seconds (-1 = unused)

LAZY_MIXTAPE_MAKER is defined, so one piece of code can run here and on shadertoy.com (#ifdef).

Visuals that need a mouse or keyboard (games, camera drags) get them played for them, in time with the music
(see auto_mouse and auto_keys)."""
from __future__ import annotations

import math
import re

import numpy as np

SECTION_CODES = {"intro": 0, "verse": 1, "chorus": 2, "bridge": 3, "break": 4, "outro": 5}

UNIFORMS = {"iBpm": "float", "iBeat": "float", "iBar": "float", "iSongTime": "float", "iSongLength": "float",
            "iSongProgress": "float", "iSection": "int", "iSectionProgress": "float", "iEnergy": "float",
            "iDrop": "float", "iSongIndex": "int", "iSongBpm": "float", "iFirstBeat": "float",
            "iDropTimes": "float"}
N_DROPS = 8
ARRAYS = {"iDropTimes": N_DROPS}


def declarations(code: str) -> str:
    """Uniform lines for the song uniforms that `code` uses and doesn't declare itself."""
    out = ["#define LAZY_MIXTAPE_MAKER 1\n"] if re.search(r"\bLAZY_MIXTAPE_MAKER\b", code) else []
    for name, typ in UNIFORMS.items():
        if re.search(rf"\b{name}\b", code) and not re.search(rf"\b(float|int|uint|bool|vec\d)\s+{name}\b", code):
            size = f"[{ARRAYS[name]}]" if name in ARRAYS else ""
            out.append(f"uniform {typ} {name}{size};\n")
    return "".join(out)


class SongClock:
    """The music at mix time t for one song of a mix (or, with no analysis, a steady beat at `bpm`)."""

    def __init__(self, an=None, start: float = 0.0, curve=None, index: int = 0, bpm: float = 120.0):
        self.an, self.start, self.curve, self.index = an, float(start), curve, int(index)
        self.bpm = float(bpm or 120.0)
        self._drops: list[float] = []
        jumps: list[tuple[float, float]] = []                    # (how big the drop is, when)
        self._energy = None
        if an is not None:
            secs = list(getattr(an, "sections", None) or [])
            for prev, s in zip(secs, secs[1:]):
                if s.label == "chorus" and (prev.label != "chorus" and s.energy >= prev.energy + 0.12):
                    self._drops.append(float(s.start))
                    jumps.append((float(s.energy - prev.energy), float(s.start)))
            be = list(getattr(an, "bar_energy", None) or [])
            if be:
                a = np.asarray(be, dtype=np.float64)
                lo, hi = float(np.percentile(a, 5)), float(a.max())
                self._energy = np.clip((a - lo) / max(1e-9, hi - lo), 0.0, 1.0)

        times = sorted(t for _, t in sorted(jumps, reverse=True)[:N_DROPS])     # (the biggest, if there are more)
        self._drop_times = tuple(times + [-1.0] * (N_DROPS - len(times)))

    @classmethod
    def plain(cls, bpm: float = 120.0, start: float = 0.0, index: int = 0) -> "SongClock":
        return cls(None, start, None, index, bpm)

    def song_time(self, t: float) -> float:
        """The song's own time at mix time t."""
        u = t - self.start
        if self.curve is not None:
            return float(self.curve.src_time(u))
        return u + (float(getattr(self.an, "audio_start", 0.0)) if self.an is not None else 0.0)

    def at(self, t: float) -> dict:
        an = self.an
        if an is None:
            u = max(0.0, t - self.start)
            beat = u * self.bpm / 60.0
            return {"iBpm": self.bpm, "iBeat": beat, "iBar": beat / 4.0, "iSongTime": u, "iSongLength": 0.0,
                    "iSongProgress": 0.0, "iSection": 1, "iSectionProgress": 0.0,
                    "iEnergy": 0.5 + 0.25 * math.sin(beat * math.pi / 16.0), "iDrop": 0.0,
                    "iSongIndex": self.index, "iSongBpm": self.bpm, "iFirstBeat": 0.0,
                    "iDropTimes": self._drop_times}
        s = self.song_time(t)
        rate = float(self.curve.rate_at(s)) if self.curve is not None else 1.0
        bp = float(an.beat_period or 0.5)
        origin = float(an.grid_origin)
        first = math.floor((float(an.audio_start) - origin) / bp / 4.0 + 0.75) * 4.0   # the first downbeat
        beat = (s - origin) / bp - first
        length = float(an.duration or 0.0)
        sec_code, sec_prog = 1, 0.0
        for sec in an.sections or []:
            if sec.start <= s < sec.end:
                sec_code = SECTION_CODES.get(sec.label, 1)
                sec_prog = (s - sec.start) / max(1e-6, sec.end - sec.start)
                break
        energy = 0.5
        if self._energy is not None and len(self._energy):
            i = int(math.floor((s - float(an.bar_energy_origin)) / (4.0 * bp)))
            energy = float(self._energy[min(max(i, 0), len(self._energy) - 1)])
        drop = 0.0
        for d in self._drops:
            since = (s - d) / bp
            if 0.0 <= since < 4.0:
                drop = 1.0 - since / 4.0
        return {"iBpm": float(an.bpm) * rate, "iBeat": beat, "iBar": beat / 4.0, "iSongTime": s,
                "iSongLength": length, "iSongProgress": min(1.0, max(0.0, s / length)) if length else 0.0,
                "iSection": sec_code, "iSectionProgress": sec_prog, "iEnergy": energy, "iDrop": drop,
                "iSongIndex": self.index, "iSongBpm": 60.0 / bp, "iFirstBeat": origin + first * bp,
                "iDropTimes": self._drop_times}


# ------------------------------------------------------------------ played-for-you mouse and keyboard
def auto_mouse(m: dict, w: float, h: float, first: bool) -> tuple[float, float, float, float]:
    """Shadertoy's iMouse for a visual that wants one: the button held down from the middle of the picture, and
    the pointer gliding round a figure-of-eight that takes four bars, wider when the music is louder, with a
    little kick on every beat and a bigger one at a drop. A new section turns the figure a little.
    (x, y, click x, click y); click y is positive only on the first frame, as on Shadertoy."""
    beat = m["iBeat"]
    ph = 2.0 * math.pi * beat / 16.0 + 0.9 * m["iSection"]
    amp = 0.16 + 0.16 * m["iEnergy"] + 0.08 * m["iDrop"]
    kick = math.exp(-6.0 * (beat % 1.0)) * (0.015 + 0.03 * m["iEnergy"])
    x = 0.5 + (amp + kick) * math.sin(ph)
    y = 0.5 + (0.35 * amp + kick) * math.sin(2.0 * ph + 0.6)     # (less up and down: cameras stay level)
    cx, cy = 0.5 * w, 0.5 * h
    return (x * w, y * h, cx, cy if first else -cy)


# key codes (JavaScript keyCode, as Shadertoy's keyboard texture uses)
KEY_LEFT, KEY_UP, KEY_RIGHT, KEY_DOWN, KEY_SPACE, KEY_SHIFT = 37, 38, 39, 40, 32, 16
KEY_A, KEY_D, KEY_S, KEY_W = 65, 68, 83, 87


def auto_keys_down(m: dict) -> set[int]:
    """The keys held at this moment by the played-for-you keyboard (arrows and WASD together, so either scheme
    works): forward all the time except in a break; steering left and right in turn on the beat - every other
    bar in quiet parts, every bar when the music is loud; space (jump / fire / boost) on each downbeat of a chorus
    and through a drop; shift (boost) in the loudest bars."""
    beat = m["iBeat"]
    bar = int(math.floor(beat / 4.0))
    in_bar = beat - 4.0 * bar
    keys: set[int] = set()
    if m["iSection"] != 4:
        keys |= {KEY_UP, KEY_W}
    busy = m["iEnergy"] > 0.6
    if busy or bar % 2 == 1:
        if 1.0 <= in_bar < 2.5:
            keys |= {KEY_LEFT, KEY_A} if (bar // (1 if busy else 2)) % 2 == 0 else {KEY_RIGHT, KEY_D}
    if (m["iSection"] == 2 and in_bar < 0.25) or m["iDrop"] > 0.0 and (beat % 1.0) < 0.25:
        keys.add(KEY_SPACE)
    if m["iEnergy"] > 0.85 or m["iDrop"] > 0.5:
        keys.add(KEY_SHIFT)
    if m["iSection"] == 5 and in_bar >= 3.0:
        keys |= {KEY_DOWN, KEY_S}
    return keys


def keyboard_texture(m_now: dict, m_before: dict | None) -> bytes:
    """Shadertoy's 256 x 3 keyboard texture: row 0 keys held, row 1 keys pressed this frame, row 2 toggles
    (each key's toggle flips every time it is pressed; here it follows the bar for the keys played)."""
    now = auto_keys_down(m_now)
    before = auto_keys_down(m_before) if m_before is not None else set()
    buf = bytearray(256 * 3)
    for k in now:
        buf[k] = 255
        if k not in before:
            buf[256 + k] = 255
    bar = int(math.floor(m_now["iBeat"] / 4.0))
    for k in (KEY_SPACE, KEY_SHIFT):
        if (bar // 4) % 2:
            buf[512 + k] = 255
    return bytes(buf)
