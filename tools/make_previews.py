"""Makes the pictures in the effect and video transition menus (lazy_mixtape_maker/assets/previews).

    python tools/make_previews.py song.mp3 [seconds into it] [its BPM]

Every effect is run on eight beats of the song (on beats 3 to 6), and every video transition is drawn between two
built-in visuals, so the pictures show what the app really does. Run it again when an effect or transition is added."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lazy_mixtape_maker import effects, transitions  # noqa: E402
from lazy_mixtape_maker.audio_io import SR, decode  # noqa: E402

OUT = ROOT / "lazy_mixtape_maker" / "assets" / "previews"
COLS, FRAMES, W, H = 240, 16, 200, 112
LEAVES = ("echo", "delay", "reverb", "tape_stop", "backspin")     # the song stops here, so what they leave behind shows


def columns(y: np.ndarray) -> list:
    """Per column: the left and right ear's peak, and how much of it is bass and treble (0..99)."""
    out, h = [], y.shape[1] // COLS
    for i in range(COLS):
        s = y[:, i * h:(i + 1) * h]
        f = np.abs(np.fft.rfft(s.mean(0) * np.hanning(h))) ** 2
        hz = np.fft.rfftfreq(h, 1 / SR)
        lo, hi = f[hz < 220].sum(), f[hz >= 2500].sum() * 25
        t = lo + hi + f[(hz >= 220) & (hz < 2500)].sum() * 3 + 1e-9
        out.append([int(round(99 * min(1.0, float(v)))) for v in (np.abs(s[0]).max(), np.abs(s[1]).max(), lo / t, hi / t)])
    return out


def main(song: str, at: float = 60.0, bpm: float = 124.0):
    beat = 60.0 / bpm
    x = np.asarray(decode(song), np.float32)
    x = x if x.shape[0] == 2 else x.T
    n, a, length = int(8 * beat * SR), int(2 * beat * SR), int(4 * beat * SR)
    x = x[:, int(at * SR):int(at * SR) + n]
    x = x / max(1e-6, float(np.abs(x).max())) * 0.9
    pics = {}
    for kind in effects.EFFECT_TYPES:
        b = np.concatenate([x.copy(), np.zeros((2, int(effects.TAIL_SECONDS * SR)), np.float32)], 1)
        if kind in LEAVES:
            b[:, a + length:] = 0
        effects.apply_effect(b, a, length, dict(type=kind, params={}), SR, bpm)
        pics[kind] = columns(b[:, :n])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "effects.json").write_text(json.dumps(pics, separators=(",", ":")), encoding="utf-8")

    from lazy_mixtape_maker.video import GLRenderer
    from lazy_mixtape_maker.visuals import ShaderLibrary
    r = GLRenderer(W * 2, H * 2)
    lib = {s.id: s for s in ShaderLibrary().all()}
    for i in range(1, 30):
        r.draw_shader(lib["builtin:kaleido"], 20 + i / 30, i, 0)
        r.draw_shader(lib["builtin:sunset"], 31 + i / 30, i, 1)
    sheet = Image.new("RGB", (W * FRAMES, H * len(transitions.TRANSITIONS)))
    for row, (_k, _label, _kind, gl) in enumerate(transitions.TRANSITIONS):
        for f in range(FRAMES):
            pulse = (1.0, 0.45, 0.15, 0.02)[f % 4]
            px = r.composite(0, trans=dict(type=gl, p=f / (FRAMES - 1), angle=0.0, soft=0.15, inten=1.2, sens=1.2,
                                           bass=0.8 * pulse + 0.2, pulse=pulse, time=1 + f / 12, bpm=120.0))
            im = Image.frombytes("RGB", (W * 2, H * 2), bytes(px)[:W * H * 12]).resize((W, H), Image.LANCZOS)
            sheet.paste(im, (f * W, row * H))
    sheet.save(OUT / "video.jpg", quality=74, optimize=True)
    print({p.name: p.stat().st_size for p in OUT.iterdir()})


if __name__ == "__main__":
    main(sys.argv[1], *map(float, sys.argv[2:]))
