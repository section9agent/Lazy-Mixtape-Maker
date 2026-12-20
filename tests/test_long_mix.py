"""Long mixes (hours) are built on the disk instead of in memory, and saved a piece at a time, so exporting a
7-hour mix doesn't run out of memory; a WAV too big for the WAV format becomes RF64."""
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

from lazy_mixtape_maker import audio_io, render  # noqa: E402
from lazy_mixtape_maker.audio_io import SR
from lazy_mixtape_maker.engine import export_session, new_session
from lazy_mixtape_maker.plan import MixSettings
from lazy_mixtape_maker.render import ScratchMix, master_limit, render_mix

SHORT = [("intro", 4), ("verse", 8), ("chorus", 8), ("outro", 4)]


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    d = tmp_path_factory.mktemp("songs")
    for name, bpm, root, minor in (("one", 120, 9, True), ("two", 124, 0, True), ("three", 122, 7, False)):
        synth.make_song(d / f"Artist - {name}.wav", bpm, root, minor, structure=SHORT, fmt="wav",
                        tags={"title": name, "artist": "Artist"})
    s, errors = new_session(audio_io.list_audio_files([d]), MixSettings(seed=1, overlap_bars=4), name="Long")
    assert not errors
    return s


def test_a_long_mix_is_built_on_the_disk_and_sounds_the_same(session, tmp_path, monkeypatch):
    plan, lib, paths = session.plan, session.library, session.paths
    ref = render_mix(plan, lib, paths)
    monkeypatch.setattr(render, "BIG_MIX_BYTES", 1000)          # anything counts as long
    with ScratchMix(tmp_path) as scratch:
        got = render_mix(plan, lib, paths, scratch=scratch)
        assert isinstance(got.base, np.memmap) or isinstance(got, np.memmap)
        assert list(tmp_path.glob(".lmm-render-*.tmp"))          # in the folder it's saved to
        assert got.shape == ref.shape and np.allclose(got, ref, atol=1e-6)
        del got
    assert not list(tmp_path.glob(".lmm-render-*.tmp"))          # and gone afterwards


def test_export_of_a_long_mix(session, tmp_path, monkeypatch):
    ref = tmp_path / "ref.flac"
    export_session(session, ref, write_cue=False)
    monkeypatch.setattr(render, "BIG_MIX_BYTES", 1000)
    for ext in (".flac", ".mp3", ".wav"):
        out = tmp_path / f"long{ext}"
        res = export_session(session, out)
        assert out.exists() and abs(res["seconds"] - sf.info(str(ref)).duration) < 0.01
    a, _ = sf.read(str(ref))
    b, _ = sf.read(str(tmp_path / "long.flac"))
    assert np.allclose(a, b, atol=1e-4)
    assert not list(tmp_path.glob(".lmm-render-*.tmp"))


def test_the_limiter_a_minute_at_a_time_is_the_same():
    rng = np.random.default_rng(3)
    n = 150 * SR                                                  # over two minutes: done in pieces
    x = (rng.standard_normal((2, n)) * 0.3).astype(np.float32)
    x[:, ::SR // 3] *= 9.0                                        # loud peaks, some right at the minute marks
    x[:, 60 * SR - 3: 60 * SR + 3] = 1.8
    big = master_limit(x.copy())
    # the plain way, the whole array at once, for comparison
    thr = 10 ** (-1 / 20)
    win = int(0.004 * SR) | 1
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    peak = np.abs(x).max(axis=0)
    gain = uniform_filter1d(np.minimum(1.0, thr / (maximum_filter1d(peak, size=win * 4) + 1e-9)), size=win * 4)
    plain = (x * gain[None, :]).astype(np.float32)
    assert np.allclose(big, plain, atol=1e-6)


def test_a_wav_too_big_for_wav_becomes_rf64(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_io, "WAV_LIMIT", 1000)
    x = np.zeros((2, SR), np.float32)
    x[0, ::100] = 0.5
    audio_io.write_audio(tmp_path / "big.wav", x)
    info = sf.info(str(tmp_path / "big.wav"))
    assert info.format == "RF64" and info.frames == SR
    y, _ = sf.read(str(tmp_path / "big.wav"))
    assert np.allclose(y.T, x, atol=1e-6)
