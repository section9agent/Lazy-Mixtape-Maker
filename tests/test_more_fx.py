"""The new blends (filter fade, echo out, drop swap, power down) and effects (tape stop, bitcrusher, phaser,
reverse, telephone, auto-pan, noise riser)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_stem_transitions import QUIET_BASS, mixdown, tmp  # noqa: E402,F401

from lazy_mixtape_maker import effects as fx  # noqa: E402
from lazy_mixtape_maker import plan as planmod  # noqa: E402
from lazy_mixtape_maker.audio_io import SR  # noqa: E402


@pytest.mark.parametrize("kind, checks", [
    # the old song's treble goes long before its bass; the new song's treble is there before its bass
    ("filter_fade", [(0.8, 0.95, "a", "vocals", "off"), (0.1, 0.25, "b", "vocals", "on~"), (0.1, 0.25, "b", "bass", "off")]),
    # the old song is quiet by the middle - but its echoes ring on into the next song
    ("drop_swap", [(0.2, 0.45, "a", "bass", "on"), (0.2, 0.45, "b", "bass", "off"), (0.55, 0.9, "a", "bass", "off"),
                   (0.55, 0.9, "b", "bass", "on"), (0.55, 0.9, "a", "vocals", "off")]),
    ("power_down", [(0.1, 0.25, "a", "bass", "on"), (0.8, 0.99, "a", "vocals", "off"), (0.85, 0.99, "b", "bass", "on")]),
])
def test_new_blends(tmp, kind, checks):
    at, notes, _ = mixdown(tmp, kind)
    assert not notes
    for u0, u1, song, stem, want in checks:
        v = at(u0, u1, song, stem)
        if want == "on":
            assert v > 0.85, (kind, u0, u1, song, stem, v)
        elif want == "on~":
            assert v > 0.2, (kind, u0, u1, song, stem, v)
        else:
            assert v < (QUIET_BASS if stem == "bass" else 0.1), (kind, u0, u1, song, stem, v)


def test_echo_out_rings_on(tmp):
    at, notes, _ = mixdown(tmp, "echo_out")
    assert at(0.1, 0.25, "a", "vocals") < 1.2                    # (no louder than the song itself before)
    assert at(0.56, 0.66, "a", "vocals") > 0.03                  # its dry sound is gone: these are its echoes
    assert at(0.85, 0.99, "b", "bass") > 0.85


def tone(seconds=2.0, f=220.0):
    t = np.arange(int(seconds * SR)) / SR
    return np.stack([np.sin(2 * np.pi * f * t), np.sin(2 * np.pi * f * t)]).astype(np.float32) * 0.5


@pytest.mark.parametrize("kind", ["bitcrush", "phaser", "reverse", "telephone", "autopan", "noise_riser",
                                  "tape_stop"])
def test_new_effects(kind):
    x = np.concatenate([tone(4.0), np.zeros((2, SR), np.float32)], axis=1)
    y = fx.apply_effect(x.copy(), SR, 2 * SR, {"type": kind}, SR, 120.0)
    assert y.shape == x.shape and np.all(np.isfinite(y)) and np.abs(y).max() < 2.0
    seg, orig = y[:, SR:3 * SR], x[:, SR:3 * SR]
    assert np.abs(seg - orig).mean() > 0.01                       # it does something
    assert np.allclose(y[:, :SR - 1000], x[:, :SR - 1000])        # only where it's put
    if kind == "tape_stop":
        assert np.abs(y[:, 3 * SR + 10:]).max() == 0.0            # the song has stopped
    if kind == "autopan":
        assert np.abs(seg[0] - seg[1]).max() > 0.2               # left and right differ
    if kind == "reverse":
        m = seg.shape[1]
        assert np.allclose(seg[:, m // 2 - 100:m // 2 + 100], x[:, 3 * SR - m // 2 - 100:3 * SR - m // 2 + 100][:, ::-1], atol=1e-4)
    if kind == "noise_riser":
        first, last = np.abs(seg - orig)[:, :SR // 4].mean(), np.abs(seg - orig)[:, -SR // 4:].mean()
        assert last > first * 3                                  # rising


def test_ai_uses_the_new_ones_now_and_then():
    """Over many mixes the AI picks the new blends and effects too (not just bass swaps and echoes)."""
    import random
    seen_fx, seen_tr = set(), set()
    for seed in range(400):
        rng = random.Random(seed)
        p = planmod.MixPlan(settings=planmod.MixSettings(seed=seed))
        a = planmod.TrackPlan(song_id="a", src_start=0.0, src_end=200.0, bpm=120.0)
        b = planmod.TrackPlan(song_id="b", src_start=0.0, src_end=200.0, bpm=120.0)
        p.tracks = [a, b]
        for kind in ("cut_fx", "eq_swap"):
            tr = planmod.Transition(a.uid, b.uid, kind, 0 if kind == "cut_fx" else 32)
            planmod._pick_effects(a, b, tr, p, rng)
        seen_fx |= {e.type for e in a.effects + b.effects}
    assert {"tape_stop", "noise_riser", "phaser", "autopan", "telephone", "bitcrush"} <= seen_fx
    assert set(planmod.FX_BLEND_TYPES) <= set(planmod.TRANSITION_TYPES)
