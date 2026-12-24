"""A video clip put on a song: its offset, by hand and by sound."""
import subprocess
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

from lazy_mixtape_maker import audio_io, videosync
from lazy_mixtape_maker.gui.panels import TrackVisualTab
from lazy_mixtape_maker.video import VideoSettings, build_mix_segments
from tests.test_oct30 import _mix_window, app  # noqa: F401


def _ffmpeg(*a):
    subprocess.run([audio_io.ffmpeg(), "-v", "error", "-y", *map(str, a)], check=True)


def _wait(ok, s=60):
    end = time.monotonic() + s
    while time.monotonic() < end and not ok():
        QApplication.processEvents()
        time.sleep(0.01)
    return ok()


@pytest.fixture
def mix(app, tmp_path):  # noqa: F811
    """A mix, its Visual tab, and a plain song in it with a music video that has a 7.3 s intro."""
    w, _ = _mix_window(tmp_path)
    s, tab = w.state, w.inspector.vis_tab
    i = next(i for i, t in enumerate(s.plan.tracks) if s.lib[t.song_id].title == "plain")
    song = s.paths[s.plan.tracks[i].song_id]
    clip = tmp_path / "music video.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x90:rate=10", "-i", song, "-af", "adelay=7300:all=1,volume=0.6", "-shortest",
            "-t", 60, "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", clip)
    s.select(i)
    yield w, s, tab, i, str(clip)
    tab.shutdown()
    s.dirty = False
    w.close()


def _segment(w, s, i):
    segs, _ = build_mix_segments(s.plan, s.lib, s.paths, s.video, s.shaders, w.tmp, 60.0)
    return segs[i]


def test_the_offset_moves_the_clip(mix):
    w, s, tab, i, clip = mix
    uid = s.plan.tracks[i].uid
    tab._refresh()
    assert tab.timing.isHidden()                              # a visual has no offset
    tab._assign("@clip:" + clip)
    tab._refresh()
    assert not tab.timing.isHidden()
    before = _segment(w, s, i)
    u = before.start + 3
    was = before.video_time(u)
    tab.offset.setValue(-2.5)                                 # 2.5 s earlier: the video is 2.5 s further on
    assert s.video.offsets[uid] == -2.5 and _segment(w, s, i).video_time(u) == pytest.approx(was + 2.5)
    tab._refresh()
    assert "2.50 s before" in tab.where.text()
    tab.nudges[-1].click()
    assert s.video.offsets[uid] == -1.5
    s.undo()
    assert s.video.offsets[uid] == -2.5
    back = VideoSettings.from_dict(s.video.to_dict())         # (as it's saved)
    assert back.offsets == {uid: -2.5}
    s.generate(s.plan.settings, [t.song_id for t in s.plan.tracks])                  # a new mix keeps it on the song
    j = next(k for k, t in enumerate(s.plan.tracks) if s.lib[t.song_id].title == "plain")
    assert s.video.offsets == {s.plan.tracks[j].uid: -2.5}
    s.select(j)
    tab._refresh()
    tab._assign("@clip:" + clip + ".other.mp4")               # another clip has its own timing
    assert not s.video.offsets


def test_a_songs_own_video_has_no_offset(mix):
    w, s, tab, i, clip = mix
    j = next((k for k, t in enumerate(s.plan.tracks) if audio_io.is_video_file(s.paths[t.song_id])), None)
    assert j is not None
    s.select(j)
    tab._refresh()
    assert tab.combo.currentData() == "@video" and tab.timing.isHidden()
    s.video.offsets[s.plan.tracks[j].uid] = 5.0
    assert _segment(w, s, j).voffset == 0.0


def test_picking_a_clip_lines_it_up_by_sound(mix, monkeypatch):
    w, s, tab, i, clip = mix
    uid = s.plan.tracks[i].uid
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (clip, ""))
    tab._choose_clip()
    assert _wait(lambda: w.task is None and uid in s.video.offsets)
    assert s.video.offsets[uid] == pytest.approx(-7.3, abs=0.06)
    s.edit_video(lambda v: v.offsets.clear())
    tab.b_all.click()
    assert _wait(lambda: w.task is None and uid in s.video.offsets)
    assert s.video.offsets[uid] == pytest.approx(-7.3, abs=0.06)
    s.edit_video(lambda v: v.offsets.update({uid: 1.0}))
    tab.b_all.click()                                         # (one set by hand is left alone)
    assert w.task is None and s.video.offsets[uid] == 1.0


def test_a_clip_without_sound_keeps_its_offset(mix, tmp_path):
    w, s, tab, i, _ = mix
    mute = tmp_path / "loop.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x90:rate=10", "-t", 4, "-c:v", "libx264", "-preset", "ultrafast", mute)
    tab._assign("@clip:" + str(mute))
    tab._refresh()
    tab.b_sound.click()
    assert _wait(lambda: w.task is None)
    tab._refresh()
    assert not s.video.offsets and "doesn't match" in tab.where.text()


def test_a_long_intro_is_found_too(tmp_path):
    """A music video with minutes of story before the song."""
    rng, sr = np.random.default_rng(4), 22050
    n = 60 * sr
    song = np.zeros(n, np.float32)
    at = 0
    while at < n - sr:                                        # notes at uneven moments
        k = int(rng.integers(2000, 9000))
        song[at:at + k] += np.sin(2 * np.pi * rng.uniform(150, 2500) * np.arange(k) / sr) * np.exp(-np.arange(k) / 2500)
        at += int(rng.integers(2500, 9000))
    import soundfile as sf
    sf.write(tmp_path / "song.wav", song * 0.5, sr)
    talk = rng.normal(0, 0.05, int(200.4 * sr)).astype(np.float32)
    sf.write(tmp_path / "video.wav", np.concatenate([talk, song * 0.4]), sr)
    r = videosync.song_offset(tmp_path / "song.wav", 5.0, 55.0, tmp_path / "video.wav")
    assert r.confidence > 0.5 and r.offset == pytest.approx(-200.4, abs=0.03)
