"""Make the Jaguar CD VLM thumbnails (lazy_mixtape_maker/assets/jaguar/thumbs/<bank>-<effect>.png).

Each effect runs in the emulated Jaguar to a made-up dance track for a few seconds; the liveliest of a few
moments is kept, as the whole 4:3 Jaguar picture (the app crops it to the screen's shape).

    LMM_JAGUAR_LIB=/path/to/virtualjaguar_libretro.so python tools/make_vlm_thumbs.py [bank-effect ...]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lazy_mixtape_maker import jaguar  # noqa: E402

SR = 44100
BPM = 126.0


def track(seconds: float = 12.0) -> np.ndarray:
    """Kick, snare, hats, a bass line and swelling chords (mono, -1..1)."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    beat = 60.0 / BPM
    out = np.zeros(n, np.float32)
    rng = np.random.default_rng(7)
    for k in range(int(seconds / beat) + 1):
        i = int(k * beat * SR)
        m = min(n - i, int(0.35 * SR))
        if m <= 0:
            break
        tt = np.arange(m) / SR
        out[i:i + m] += 0.9 * np.sin(2 * np.pi * (45 + 90 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 9)   # kick
        if k % 2 == 1:                                                                               # snare
            out[i:i + m] += 0.35 * rng.standard_normal(m) * np.exp(-tt * 18)
        j = i + int(beat / 2 * SR)                                                                   # hats
        h = min(n - j, int(0.05 * SR))
        if h > 0:
            out[j:j + h] += 0.18 * rng.standard_normal(h) * np.exp(-np.arange(h) / SR * 80)
    notes = [55.0, 55.0, 65.4, 49.0]
    bar = 4 * beat
    f = np.array([notes[int(x / bar) % 4] for x in t])
    out += 0.35 * np.sign(np.sin(2 * np.pi * f * t)) * (0.5 + 0.5 * np.sin(2 * np.pi * t / beat) ** 2)   # bass
    for mult in (2, 2.5, 3):                                                                          # chords
        out += 0.08 * np.sin(2 * np.pi * f * 2 * mult * t) * (0.5 + 0.5 * np.sin(2 * np.pi * t / (2 * bar)))
    return (out / np.max(np.abs(out)) * 0.9).astype(np.float32)


def liveliness(rgb: np.ndarray) -> float:
    lum = rgb.astype(np.float32).mean(axis=2)
    sat = rgb.max(axis=2).astype(np.float32) - rgb.min(axis=2)
    return float((lum > 24).mean() + 0.6 * sat.mean() / 255 + 0.4 * lum.mean() / 255)


def main(only: list[str]):
    music = track()
    out = jaguar.assets_dir() / "thumbs"
    out.mkdir(parents=True, exist_ok=True)
    p = jaguar.VLMPlayer()
    try:
        for b in range(1, jaguar.BANKS + 1):
            for e in range(1, jaguar.EFFECTS + 1):
                if only and f"{b}-{e}" not in only:
                    continue
                best, best_s = None, -1.0
                p.key = None
                for at in (3.0, 4.5, 6.0, 7.5, 9.0):
                    pic = p.show(b, e, at, lambda a, c: music[max(0, int(a * SR)):max(0, int(c * SR))]).copy()
                    s = liveliness(pic)
                    if s > best_s:
                        best, best_s = pic, s
                img = Image.fromarray(best).resize((320, 240), Image.Resampling.LANCZOS)
                img.save(out / f"{b}-{e}.png", optimize=False)
                print(f"{b}-{e}  liveliness {best_s:.2f}", flush=True)
    finally:
        p.close()


if __name__ == "__main__":
    main(sys.argv[1:])
