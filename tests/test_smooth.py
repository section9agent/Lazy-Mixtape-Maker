"""Less memory, less waiting: the analysis, the stretching, live playback, the pictures and the window do the same
work as before in smaller helpings. These tests are about the results staying exactly what they were."""
import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

from lazy_mixtape_maker import audio_io, engine, listening, live, plan as planmod, render  # noqa: E402
from lazy_mixtape_maker.audio_io import SR  # noqa: E402
from lazy_mixtape_maker.engine import analyze_library, new_session  # noqa: E402
from lazy_mixtape_maker.plan import Effect, MixSettings, TrackPlan  # noqa: E402
from lazy_mixtape_maker.tempo import HOP, RateCurve, Samples, Stretcher, build_curve, time_warp  # noqa: E402

BODY = [("intro", 4), ("verse", 8), ("chorus", 8), ("outro", 4)]


@pytest.fixture(scope="module")
def songs(tmp_path_factory):
    d = tmp_path_factory.mktemp("songs")
    for name, bpm, root, minor in (("one", 120, 9, True), ("two", 124, 0, True)):
        synth.make_song(d / f"Artist - {name}.wav", bpm, root, minor, structure=BODY, fmt="wav",
                        tags={"title": name, "artist": "Artist"})
    return audio_io.list_audio_files([d])


@pytest.fixture(scope="module")
def session(songs):
    s, errors = new_session(songs, MixSettings(seed=2, overlap_bars=4), name="Smooth")
    assert not errors
    return s


# ------------------------------------------------------------------ analysis
def test_the_analysis_hears_what_librosa_hears(songs):
    import librosa
    from scipy.ndimage import median_filter, uniform_filter1d
    sr, hop = 22050, 512
    y = audio_io.decode(songs[0], sr=sr, channels=1)[0]
    for x in (y, y[:hop * 700], y[:hop * 700 + 1]):                # (more than one stretch, whole and not)
        mel, rms, low = listening.first_look(x, sr, hop, (30, 150))
        want = librosa.power_to_db(librosa.feature.melspectrogram(y=x, sr=sr, n_fft=2048, hop_length=hop))
        assert mel.shape == want.shape and np.abs(mel - want).max() < 1e-3
        assert np.allclose(rms, librosa.feature.rms(y=x, frame_length=2048, hop_length=hop)[0], atol=1e-6)
        f = librosa.fft_frequencies(sr=sr, n_fft=2048)
        D = np.abs(librosa.stft(x, n_fft=2048, hop_length=hop))
        assert np.allclose(low, D[(f >= 30) & (f <= 150)].sum(axis=0), rtol=1e-4, atol=1e-4)
        assert np.abs(listening.harmonic(x, hop) - librosa.effects.harmonic(x, margin=3.0)).max() < 1e-5
        env = librosa.onset.onset_strength(y=x, sr=sr, hop_length=hop)
        assert listening.tempo(env, sr, hop) == pytest.approx(float(np.atleast_1d(librosa.feature.tempo(
            onset_envelope=env, sr=sr, hop_length=hop, start_bpm=120, aggregate=np.median))[0]))
    assert listening.tuning(y, sr, hop) == pytest.approx(float(librosa.estimate_tuning(y=y, sr=sr)), abs=0.011)
    # the exact moments of the hits
    w, lag = int(0.002 * sr), int(0.003 * sr)
    e = uniform_filter1d(np.abs(y), size=w)
    d = np.concatenate([np.maximum(0.0, e[lag:] - e[:-lag]), np.zeros(lag, np.float32)])
    assert np.allclose(listening.rises(y, sr), uniform_filter1d(d, size=lag), atol=1e-6)
    # the quick median is the median, ties and short rows included
    z = np.random.default_rng(0).integers(0, 9, (6, 200)).astype(np.float32)
    for x in (z, z[:, :20], z[:, :31], np.zeros((2, 40), np.float32)):
        assert np.array_equal(listening._running_medians()(x), median_filter(x, size=(1, 31)))


def test_a_very_long_file_is_heard_the_same_in_stretches(songs, monkeypatch):
    sr, hop = 22050, 512
    y = np.tile(audio_io.decode(songs[1], sr=sr, channels=1)[0], 2)
    whole, level = listening.chroma(y, sr, hop, 0.0), listening.loudness(y, sr)
    monkeypatch.setattr(listening, "LONG", 30)
    parts = listening.chroma(y, sr, hop, 0.0)
    assert parts.shape == whole.shape and np.abs(parts - whole).max() < 0.05 * whole.max()
    assert abs(listening.loudness(y, sr) - level) < 0.3


def same(a, b):
    """Equal, give or take the last few digits (a library may share a sum out differently when it's busy)."""
    assert type(a) is type(b)
    if isinstance(a, dict):
        assert list(a) == list(b)
        a, b = list(a.values()), list(b.values())
    if isinstance(a, list):
        assert len(a) == len(b)
        for x, y in zip(a, b):
            same(x, y)
    elif isinstance(a, float):
        assert abs(a - b) < 2e-3 + 1e-6 * abs(a)
    elif isinstance(a, int) and not isinstance(a, bool):
        assert abs(a - b) <= 1
    else:
        assert a == b


def test_several_songs_at_once_are_the_same_songs_in_the_same_order(songs, tmp_path):
    bad = tmp_path / "broken.mp3"
    bad.write_bytes(b"not a song")
    files, said = [songs[1], bad, songs[0]], []
    one = analyze_library(files, cache_dir=tmp_path / "a", force=True, at_once=1)
    two = analyze_library(files, cache_dir=tmp_path / "b", force=True, at_once=3, progress=lambda m, f: said.append(f))
    assert list(one[0]) == list(two[0])
    for a, b in zip(one[0].values(), two[0].values()):
        same(a.to_dict(), b.to_dict())
    assert list(one[1].values()) == list(two[1].values()) == [str(songs[1].resolve()), str(songs[0].resolve())]
    assert list(one[2]) == list(two[2]) == [str(bad)]
    assert said and max(said) <= 1.0


# ------------------------------------------------------------------ sound
def test_a_48_khz_song_keeps_its_pitch_and_length(tmp_path):
    """A 48 kHz file (most video sound, and many downloads) moved up two semitones for its key."""
    rate, secs = 48000, 20
    t = np.arange(rate * secs) / rate
    sf.write(str(tmp_path / "tone.wav"), 0.4 * np.stack([np.sin(2 * np.pi * 440 * t)] * 2, axis=1), rate)
    song = TrackPlan("tone", 0.0, float(secs), pitch=2)
    y = render.render_track_audio(tmp_path / "tone.wav", song, RateCurve([0, secs], [1.0, 1.0]))
    y = y[0] if isinstance(y, tuple) else y
    mid = y[0, 5 * SR:15 * SR] * np.hanning(10 * SR)
    peak = np.fft.rfftfreq(len(mid), 1 / SR)[np.argmax(np.abs(np.fft.rfft(mid)))]
    assert abs(peak - 440 * 2 ** (2 / 12)) < 0.5
    assert abs(y.shape[1] / SR - secs) < 0.02 and np.abs(y[0, -SR:]).max() > 0.3      # (and it plays to its end)


def test_speeds_there_and_back():
    c = build_curve(10.0, 400.0, 1.1, 1.0, 0.92, hold_in=8, hold_out=8, ramp=20)
    s = np.linspace(10, 400, 5000)
    assert np.abs(c.src_time(c.mix_time(s)) - s).max() < 1e-7
    flat = RateCurve([0, 10], [1.25, 1.25])
    assert np.allclose(flat.src_time(np.array([0, 4.0, 8.0])), [0, 5, 10])


def test_a_stretch_started_anywhere_is_the_same_from_the_next_beat():
    rng = np.random.default_rng(1)
    x = (rng.standard_normal((2, 12 * SR)) * 0.05).astype(np.float32)
    x[:, ::SR // 2] += 0.8                                         # a hit every half second
    n, beats = 10 * SR, np.arange(0, 10 * SR, int(SR / 2 / 1.1))
    whole = time_warp(x, lambda u: u * 1.1, n, anchors=beats)
    start = 4 * SR // HOP * HOP
    got = Stretcher(Samples(x), lambda u: u * 1.1, n, anchors=beats, first=start).get(start, 9 * SR)
    settled = int(beats[beats > start + 2 * HOP][0]) + 2 * HOP
    assert np.array_equal(got[:, settled - start:], whole[:, settled:9 * SR])
    assert not np.array_equal(whole[:, :SR], x[:, :SR])           # (it really was stretched)


@pytest.mark.parametrize("kind", ["backspin", "stutter", "reverse", "tape_stop", "echo"])
def test_live_playback_is_the_export_even_with_an_effect_over_a_join(session, kind):
    """Playback is made in pieces of ten seconds. An effect that began in one and went on in the next used to go
    silent, or lose its echoes, there."""
    p = planmod.MixPlan.from_dict(session.plan.to_dict())
    for t in p.tracks:
        t.effects = []
    first = planmod.timeline(p, SR)[0]
    p.tracks[0].effects = [Effect(type=kind, offset=16.0 - first.start / SR, duration=7.0, anchor="start")]
    full = render.render_mix(p, session.library, session.paths)
    snap, size = live.Snapshot(p, session.library, session.paths), int(live.CHUNK * SR)
    run = live.Pieces(snap)
    for k in range(4):
        for piece in (run.piece(k), snap.render(k)):              # one after another, and on its own
            y = piece.T[:, :size] / 32767.0
            assert np.abs(y - full[:, k * size:(k + 1) * size]).max() < 2e-4, (kind, k)
    run.close()


def test_reading_and_writing_a_bit_at_a_time(tmp_path):
    x = (np.random.default_rng(5).standard_normal((2, 3 * SR)) * 0.1).astype(np.float32)
    w = audio_io.Writer(tmp_path / "a.wav", SR, 2, x.shape[1])
    for a in range(0, x.shape[1], 10_007):
        w.write(x[:, a:a + 10_007])
    w.close()
    snd = audio_io.Sound(tmp_path / "a.wav")
    assert snd.shape == x.shape and snd.sr == SR
    assert np.allclose(snd[:, 50_000:90_000], x[:, 50_000:90_000], atol=1e-6)
    assert np.allclose(snd[:, 10:20], x[:, 10:20], atol=1e-6)      # (back again)
    assert snd[:, 3 * SR - 5:].shape == (2, 5) and snd[:, 4 * SR:].shape == (2, 0)
    snd.close()
    s = audio_io.Stream(tmp_path / "a.wav", SR, 2)
    s.skip(70_000)
    got = np.zeros((2, 40_000), np.float32)
    assert s.read_into(got) == 40_000 and np.allclose(got, x[:, 70_000:110_000], atol=1e-6)
    s.close()                                                      # (with most of it still to come)
    with pytest.raises(audio_io.AudioError):
        audio_io.decode(__file__)
    w = audio_io.Writer(tmp_path / "b.mp3", SR, 2)
    w.write(x)
    w.discard()
    assert not (tmp_path / "b.mp3").exists()


# ------------------------------------------------------------------ pictures
@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from lazy_mixtape_maker.visuals import ShaderLibrary, make_context
    try:
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL available: {e}")
    return ShaderLibrary()


def test_pictures_are_the_same_with_and_without_the_direct_calls(lib, monkeypatch):
    from lazy_mixtape_maker import gpu
    from lazy_mixtape_maker.video import GLRenderer, preview_frame
    sh = next(s for s in lib.all() if s.kind == "shadertoy") if any(s.kind == "shadertoy" for s in lib.all()) else lib.all()[0]
    got = []
    for plain in ("", "1"):
        monkeypatch.setattr(gpu, "_lib", None)
        monkeypatch.setenv("LMM_GL_PLAIN", plain) if plain else monkeypatch.delenv("LMM_GL_PLAIN", raising=False)
        r = GLRenderer(160, 90)
        assert not (plain and r.gpu.shares)
        got.append(preview_frame(sh, 3.0, renderer=r))
        r.release() if hasattr(r, "release") else None
    monkeypatch.setattr(gpu, "_lib", None)
    assert np.array_equal(got[0], got[1]) and got[0].std() > 1


def test_thumbnails_are_drawn_once_and_kept(lib, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from lazy_mixtape_maker import thumbs, video
    from lazy_mixtape_maker.gui.workers import ThumbWorker
    app = QApplication.instance() or QApplication([])
    sh, other = lib.all()[:2]
    drawn, real = [], video.preview_frame
    monkeypatch.setattr(video, "preview_frame", lambda s, *a, **k: drawn.append(s.id) or real(s, *a, **k))
    for turn in range(2):                                          # (as if the app was closed and opened again)
        w, got = ThumbWorker(), {}
        w.ready.connect(lambda i, img, got=got: got.update({i: img}))
        w.start()
        w.request(sh)
        t = time.monotonic()
        while sh.id not in got and time.monotonic() - t < 60:
            app.processEvents()
            time.sleep(0.02)
        w.stop()
        w.wait(5000)
        assert sh.id in got and not got[sh.id].isNull()
        assert drawn == [sh.id]                                    # the second time it came from the disk
    assert thumbs.file_for(sh) != thumbs.file_for(other)
    before = thumbs.file_for(sh)
    sh.source += "\n// changed"
    assert thumbs.file_for(sh) != before                           # a changed visual gets a new picture
    monkeypatch.setattr(thumbs, "KEEP", 1)
    thumbs.save(other, np.zeros((thumbs.SIZE[1], thumbs.SIZE[0], 3), np.uint8))
    os.utime(before, (1, 1))
    thumbs.tidy()
    assert not before.exists() and thumbs.load(other) is not None


def test_a_video_that_cant_be_read_is_mentioned_once(lib, tmp_path):
    from lazy_mixtape_maker.video import GLRenderer
    r = GLRenderer(96, 54)
    for k in range(5):
        assert r.draw_video(str(tmp_path / "gone.mp4"), k * 0.1, 0) is False
    assert len([w for w in r.warnings if "gone.mp4" in w]) == 1


# ------------------------------------------------------------------ the window
@pytest.fixture()
def win(session, tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from PySide6.QtWidgets import QApplication

    from lazy_mixtape_maker.gui.main_window import MainWindow
    from lazy_mixtape_maker.session import save_session
    app = QApplication.instance() or QApplication([])
    f = tmp_path / "mix.lmm"
    save_session(session, f)
    w = MainWindow()
    w.resize(1280, 800)
    w.show()
    w.load_session(f)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    yield app, w
    w.state.dirty = False
    w.close()


def test_hidden_tabs_catch_up_when_theyre_opened(win):
    app, w = win
    from PySide6.QtWidgets import QTabWidget, QWidget

    from lazy_mixtape_maker.gui.lazy import WhenSeen
    found = [(tabs, i, p) for tabs in w.findChildren(QTabWidget) for i in range(tabs.count())
             for p in [tabs.widget(i), *tabs.widget(i).findChildren(QWidget)]
             if isinstance(p, WhenSeen) and not p.isVisible()]
    assert len(found) >= 3
    done = []
    for _, _, p in found:
        real = p.refresh
        p.refresh = lambda *a, p=p, real=real, **k: (done.append(p), real(*a, **k))[1]
    w.state.edit(lambda plan, lib: setattr(plan.tracks[0], "gain_db", -1.0))
    app.processEvents()
    late = [(tabs, i, p) for tabs, i, p in found if p._stale]
    assert len(late) >= 2 and not any(p in done for _, _, p in late)   # nothing's done for tabs nobody's looking at...
    for tabs, i, p in late:
        tabs.setCurrentIndex(i)
        app.processEvents()
        if p.isVisible():                                          # (else its own tabs are inside another's)
            assert p in done and not p._stale                      # ...until they're opened


def test_undo_and_redo_go_all_the_way(win):
    app, w = win
    st = w.state
    start = st.plan.to_dict()
    seen = [start]
    for k in range(5):
        st.edit(lambda plan, lib, k=k: setattr(plan.tracks[0], "gain_db", -float(k + 1)))
        seen.append(st.plan.to_dict())
    st.begin_gesture()                                             # a drag is one step
    for k in range(20):
        st.edit(lambda plan, lib, k=k: setattr(plan.tracks[1], "gain_db", -0.1 * k))
    st.end_gesture()
    seen.append(st.plan.to_dict())
    for want in reversed(seen[:-1]):
        st.undo()
        assert st.plan.to_dict() == want
    for want in seen[1:]:
        st.redo()
        assert st.plan.to_dict() == want
    assert all(isinstance(x, bytes) and len(x) < 50_000 for x in st._undo)


def test_nothing_is_drawn_for_a_minimised_window(lib):
    from PySide6.QtWidgets import QApplication, QWidget

    from lazy_mixtape_maker.gui.lazy import on_screen
    from lazy_mixtape_maker.gui.panels import ThumbCache
    from lazy_mixtape_maker.gui.shader_manager import ShaderManager
    app = QApplication.instance() or QApplication([])
    w = QWidget()
    assert not on_screen(w)
    w.show()
    app.processEvents()
    assert on_screen(w)
    m = ShaderManager(lib, ThumbCache(), "Use")
    asked = []
    m.show()
    m.current = lambda: lib.all()[0]
    m.worker = type("W", (), {"submit": lambda self, fn, tag=None: asked.append(tag), "stop": lambda s: None, "wait": lambda s, n=0: None})()
    for show, some in ((m.show, True), (m.showMinimized, False), (m.showNormal, True)):
        show()
        app.processEvents()
        m.timer.stop()                                 # (its own timer mustn't join in)
        asked.clear()
        m._tick()
        assert bool(asked) == some
    m.worker = None
    m.close()
    w.close()


def test_the_direct_calls_are_tried_out_first(lib, monkeypatch):
    from lazy_mixtape_maker import gpu
    from lazy_mixtape_maker.visuals import make_context
    ctx = make_context()
    good = gpu.Gpu(ctx)
    if not good.shares:
        pytest.skip("this system's OpenGL can't be called directly")
    assert ctx.error == "GL_NO_ERROR"
    lib_ = gpu._library()

    class Wrong:                                       # a library that draws nothing (another OpenGL, say)
        def __getattr__(self, name):
            return (lambda *a: None) if name == "glDrawArrays" else getattr(lib_, name)
    monkeypatch.setattr(gpu, "_lib", Wrong())
    g = gpu.Gpu(ctx)
    assert not g.shares and g._fn is None
    prog = g.program("#version 330\nin vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }",
                     "#version 330\nout vec4 c; void main() { c = vec4(1.0); }")
    assert prog is not None                            # (moderngl made it)
    ctx.release()
