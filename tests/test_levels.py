"""Every song at the same loudness, and level along the way (levels.py)."""
import time

import numpy as np
import pytest
import soundfile as sf

from lazy_mixtape_maker import levels, loudness
from lazy_mixtape_maker.analysis import SongAnalysis
from lazy_mixtape_maker.plan import MixPlan, MixSettings, TrackPlan, timeline
from lazy_mixtape_maker.render import render_mix

SR = 44100


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))


def noise(seconds, db, seed, wide=False):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((2 if wide else 1, int(seconds * SR))).astype(np.float32) * 10 ** (db / 20)
    return x if wide else np.repeat(x, 2, axis=0)


def song(folder, sid, x):
    f = folder / f"{sid}.wav"
    sf.write(f, x.T, SR, subtype="PCM_24")
    d = x.shape[1] / SR
    return str(f), SongAnalysis(id=sid, path=str(f), title=sid, duration=d, bpm=120.0, beat_period=.5, audio_end=d, loudness_lufs=-30.0)


def mixed(tmp_path, sounds, **k):
    lib, paths, tracks = {}, {}, []
    for i, x in enumerate(sounds):
        paths[f"s{i}"], lib[f"s{i}"] = song(tmp_path, f"s{i}", x)
        tracks.append(TrackPlan(f"s{i}", 0.0, x.shape[1] / SR, gain_db=14.0))
    plan = MixPlan(settings=MixSettings(**k), tracks=tracks)
    y = render_mix(plan, lib, paths)
    return plan, lib, paths, y, [y[:, s.start:s.end] for s in timeline(plan)]


def test_wide_and_narrow_songs_end_up_equally_loud(tmp_path):
    _p, _l, _pa, _y, parts = mixed(tmp_path, [noise(20, -30, 1), noise(20, -30, 2, wide=True), noise(20, -14, 3), noise(20, -36, 4)])
    got = [loudness.lufs(x[:, SR // 2:-SR // 2], SR) for x in parts]
    assert np.allclose(got, -14, atol=.4), got


def test_long_quiet_stretches_come_up_and_short_hits_keep_their_punch(tmp_path):
    quiet_loud = np.concatenate([noise(40, -34, 1), noise(40, -20, 2)], axis=1)
    swing = {}
    for how in ("off", "gentle", "medium", "strong"):
        y = mixed(tmp_path, [quiet_loud], leveling=how)[3]
        lv = [loudness.lufs(y[:, a * SR:b * SR], SR) for a, b in ((10, 30), (50, 70))]
        swing[how] = lv[1] - lv[0]
    assert swing["off"] == pytest.approx(14, abs=.5) and swing["off"] > swing["gentle"] + 3 > swing["medium"] + 5 and swing["strong"] < 2
    beat = noise(40, -20, 3)
    beat *= np.where((np.arange(beat.shape[1]) / SR * 2) % 1 < .5, 1, .1)       # (loud and quiet every quarter of a second)
    y = mixed(tmp_path, [beat], leveling="strong", level_lufs=-23.0)[3]          # (low enough for the limiter to stay out of it)
    k = int(20 * SR)
    a, b = np.sqrt((y[:, k:k + SR // 4] ** 2).mean()), np.sqrt((y[:, k + SR // 4:k + SR // 2] ** 2).mean())
    assert 20 * np.log10(a / b) == pytest.approx(20, abs=.5)


def test_level_and_own_volume_and_starting_anywhere(tmp_path):
    x = np.concatenate([noise(30, -34, 1), noise(30, -22, 2)], axis=1)
    plan, lib, paths, y, _ = mixed(tmp_path, [x, noise(20, -25, 5)], level_lufs=-20.0)
    assert loudness.lufs(y, SR) == pytest.approx(-20, abs=.5)
    from lazy_mixtape_maker.render import MixRun
    run = MixRun(plan, lib, paths, SR, 25 * SR)
    assert np.allclose(run.take(35 * SR), y[:, 25 * SR:35 * SR], atol=2e-5)      # playing from the middle sounds just the same
    run.close()
    plan.tracks[0].gain_db += 3.0                                                 # a volume of its own is kept on top
    louder = render_mix(plan, lib, paths)
    assert 20 * np.log10(np.abs(louder[:, 40 * SR:45 * SR]).mean() / np.abs(y[:, 40 * SR:45 * SR]).mean()) == pytest.approx(3, abs=.05)


def test_silence_trouble_and_the_memory(tmp_path):
    f, _ = song(tmp_path, "quiet", np.zeros((2, 5 * SR), np.float32))
    assert levels.ride(levels.of("quiet", f)) is None and levels.ride(np.zeros(0)) is None
    assert len(levels.of("gone", str(tmp_path / "nothing.wav"))) == 0
    f, _ = song(tmp_path, "abc", noise(33, -20, 1))
    p = levels.of("abc", f)
    assert len(p) == 82 and loudness.integrated_lufs(p) == pytest.approx(loudness.lufs(sf.read(f)[0].T, SR), abs=.1)
    levels._memory.clear()
    (tmp_path / "abc.wav").unlink()
    assert np.array_equal(levels.of("abc", f), p)                                 # (remembered on disk)
    half, _ = song(tmp_path, "minus", noise(33, -20, 1) / 2)
    f, _ = song(tmp_path, "abc", noise(33, -20, 1))
    assert loudness.integrated_lufs(levels.of("abc", f, half)) == pytest.approx(loudness.integrated_lufs(p) - 6, abs=.1)
    w = levels.Warmer()
    levels._memory.clear()
    w.want([("minus", half), ("none", "")])
    t = time.time()
    while not any("minus" in k for k in levels._memory) and time.time() - t < 10:
        time.sleep(.02)
    assert any("minus" in k for k in levels._memory)


def test_old_projects_get_it_and_the_settings_window_sets_it():
    s = MixPlan.from_dict({"settings": {"track_lufs": -16}, "tracks": [], "transitions": []}).settings
    assert (s.leveling, s.level_lufs) == ("medium", -14.0)
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.gui.dialogs import GenerateDialog
    d = GenerateDialog(s, False, project=True)
    assert d.level.currentData() == "medium"
    d.level.setCurrentIndex(d.level.findData("strong")); d.lufs.setValue(-12)
    r = d.result_settings()
    assert (r.leveling, r.level_lufs) == ("strong", -12.0) and app
    assert d.sizeHint().height() < 780                                            # (fits a Steam Deck's screen)
