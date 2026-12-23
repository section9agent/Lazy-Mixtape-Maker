"""A mix is saved as it's made, a few seconds at a time, so exporting a 7-hour one takes no more memory than a short
one; a WAV too big for the WAV format becomes RF64."""
import sys
import tracemalloc
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

from lazy_mixtape_maker import audio_io  # noqa: E402
from lazy_mixtape_maker.audio_io import SR
from lazy_mixtape_maker.engine import export_session, new_session
from lazy_mixtape_maker.plan import MixSettings, plan_mix
from lazy_mixtape_maker.render import Limiter, master_limit, render_mix, save_mix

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


def leftovers(folder):
    return [p.name for p in folder.iterdir() if ".part" in p.name or p.name.startswith(".")]


def test_a_mix_is_saved_as_its_made_and_sounds_the_same(session, tmp_path):
    plan, lib, paths = session.plan, session.library, session.paths
    ref = render_mix(plan, lib, paths)
    for ext in (".flac", ".wav", ".mp3"):
        steps = []
        out, seconds = save_mix(plan, lib, paths, tmp_path / f"mix{ext}", progress=lambda m, f: steps.append(f))
        assert out == tmp_path / f"mix{ext}" and abs(seconds - ref.shape[1] / SR) < 1e-6
        assert len(steps) > 5 and steps == sorted(steps) and steps[-1] <= 1.0
        if ext != ".mp3":
            got, sr = sf.read(str(out), dtype="float32")
            assert sr == SR and got.shape == ref.T.shape and np.abs(got.T - ref).max() < 2e-6
        else:
            assert abs(audio_io.decode(out).shape[1] / SR - seconds) < 0.2
    assert leftovers(tmp_path) == []


def test_saving_takes_little_memory(session, tmp_path):
    def most(plan):
        tracemalloc.start()
        try:
            _, seconds = save_mix(plan, session.library, session.paths, tmp_path / "mix.wav")
            return seconds, tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    ids, how = list(session.library), MixSettings(seed=1, overlap_bars=4)
    short, some = most(plan_mix(session.library, ids, how))
    long, more = most(plan_mix(session.library, ids * 4, how))
    assert long > 3.5 * short and long * SR * 8 > 1.5 * more      # (in one go it would be 8 bytes a sample, and twice)
    assert more < 1.25 * some + 4e6 and more < 80e6               # four times the length, the same memory


def test_stopping_a_save_leaves_the_old_file_alone(session, tmp_path):
    out = tmp_path / "mix.flac"
    out.write_bytes(b"the one from yesterday")

    def stop(msg, frac):
        if frac > 0.4:
            raise RuntimeError("Cancelled")
    for ext in (".flac", ".mp3"):
        with pytest.raises(RuntimeError, match="Cancelled"):
            save_mix(session.plan, session.library, session.paths, out.with_suffix(ext), progress=stop)
    assert out.read_bytes() == b"the one from yesterday"
    assert not out.with_suffix(".mp3").exists() and leftovers(tmp_path) == []


def test_if_the_old_file_is_in_use_the_new_one_goes_beside_it(session, tmp_path, monkeypatch):
    out, real = tmp_path / "mix.flac", Path.replace

    def busy(self, target):                                       # (what Windows says while a player has it open)
        if Path(target) == out:
            raise PermissionError(13, "in use")
        return real(self, target)
    monkeypatch.setattr(Path, "replace", busy)
    got, _ = save_mix(session.plan, session.library, session.paths, out)
    assert got.name == "mix (2).flac" and got.exists() and leftovers(tmp_path) == []


def test_export_of_a_mix(session, tmp_path):
    ref = tmp_path / "ref.flac"
    export_session(session, ref, write_cue=False)
    for ext in (".mp3", ".wav"):
        res = export_session(session, tmp_path / f"long{ext}")
        assert Path(res["audio"]).exists() and Path(res["cue"]).exists() and Path(res["tracklist"]).exists()
        assert abs(res["seconds"] - sf.info(str(ref)).duration) < 0.01
    a, _ = sf.read(str(ref))
    b, _ = sf.read(str(tmp_path / "long.wav"))
    assert np.allclose(a, b, atol=1e-4)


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
    # and handed over in pieces of any size
    lim, out, at = Limiter(SR), [], 0
    for size in (5, 100_000, 1, 2_000_000, 44_100, n):
        out.append(lim.push(x[:, at:at + size], last=at + size >= n))
        at += size
    assert np.allclose(np.concatenate(out, axis=1), plain, atol=1e-6)


def test_a_wav_too_big_for_wav_becomes_rf64(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_io, "WAV_LIMIT", 1000)
    x = np.zeros((2, SR), np.float32)
    x[0, ::100] = 0.5
    audio_io.write_audio(tmp_path / "big.wav", x)
    info = sf.info(str(tmp_path / "big.wav"))
    assert info.format == "RF64" and info.frames == SR
    y, _ = sf.read(str(tmp_path / "big.wav"))
    assert np.allclose(y.T, x, atol=1e-6)
