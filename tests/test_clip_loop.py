"""Video clips marked as a loop: they repeat seamlessly for the whole song and play on through the cross-fades."""
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lazy_mixtape_maker import audio_io, studio  # noqa: E402
from lazy_mixtape_maker.video import VideoSource  # noqa: E402


@pytest.fixture()
def clip(tmp_path):
    """A 2 s clip whose red rises steadily over its length (so a frame tells you where in the clip it is)."""
    p = tmp_path / "loop.mp4"
    subprocess.run([audio_io.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x36:r=30:d=2",
                    "-vf", "geq=r='250*T/2':g=40:b=200", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
    return p


def _red(fr, w=64, h=36):
    return int(np.frombuffer(fr, np.uint8).reshape(h, w, 3)[h // 2, w // 2, 0])


def test_a_loop_plays_round_and_round_without_restarting(clip):
    vs = VideoSource(clip, 64, 36, loop=True)
    reds = [_red(vs.frame_at(k / 30)) for k in range(0, 3 * 60)]          # three times through, frame by frame
    assert vs.starts == 1                                                  # one ffmpeg, no hitch at the loop point
    a, b, c = reds[0:60], reds[60:120], reds[120:180]
    assert max(abs(x - y) for x, y in zip(a, b)) < 12 and max(abs(x - y) for x, y in zip(a, c)) < 12
    assert reds[59] > 200 and reds[60] < 40                                # the end of one pass, the start of the next
    vs.close()


def test_a_loop_before_its_start_shows_its_end(clip):
    """The song coming in during a cross-fade asks for times before the clip starts: a loop shows its last part."""
    vs = VideoSource(clip, 64, 36, loop=True)
    assert _red(vs.frame_at(-0.2)) > 200 and _red(vs.frame_at(-0.1)) > 200
    assert _red(vs.frame_at(0.05)) < 40
    vs.close()


def test_without_loop_the_last_frame_stays(clip):
    vs = VideoSource(clip, 64, 36, loop=False)
    reds = [_red(vs.frame_at(k / 30)) for k in range(0, 120)]
    assert reds[100] == reds[119] and reds[100] > 200
    vs.close()


def test_the_same_clip_on_two_songs_cross_fades_smoothly(clip, tmp_path, monkeypatch):
    """Both sides of a cross-fade get their own reader (one shared reader would restart on every frame)."""
    try:
        from lazy_mixtape_maker.visuals import make_context
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL: {e}")
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from lazy_mixtape_maker.video import FrameComposer, GLRenderer
    from lazy_mixtape_maker.visuals import ShaderLibrary
    subprocess.run([audio_io.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=30", "-ac", "2",
                    str(tmp_path / "mix.wav")], check=True)
    p = studio.new_project(tmp_path / "mix.wav")
    p.markers = [studio.Marker(time=0.0, title="A"), studio.Marker(time=10.0, title="B"),
                 studio.Marker(time=20.0, title="C")]
    p.duration = 30.0
    for m in p.markers[1:]:
        p.set_clip(m.uid, str(clip))
        p.set_clip(m.uid, loop=True)
    p.set_clip(p.markers[2].uid, start=20.7)                               # C's loop at a different phase
    p.video.blend = 2.0
    lib = ShaderLibrary()
    segs, wins = studio.build_segments(p, lib, 30.0)
    assert all(sg.vloop for sg in segs[1:])
    comp = FrameComposer(segs, wins, 30.0, p.video, lib)
    r = GLRenderer(64, 36)
    try:
        for k in range(int(18.5 * 30), int(21.5 * 30)):                   # through the B -> C cross-fade
            comp.draw(r, k / 30, k)
        assert len(r.videos) == 2 and all(v.starts <= 3 for v in r.videos.values())
    finally:
        r.release()


def test_the_timeline_shows_a_loop_through_the_cross_fades(clip, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.gui.studio_window import StudioWindow
    subprocess.run([audio_io.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=30", "-ac", "2",
                    str(tmp_path / "mix.wav")], check=True)
    w = StudioWindow()
    w.hist.project = p = studio.new_project(tmp_path / "mix.wav")
    p.markers = [studio.Marker(time=0.0, title="A"), studio.Marker(time=10.0, title="B"),
                 studio.Marker(time=20.0, title="C")]
    p.duration = 30.0
    b = p.markers[1]
    p.set_clip(b.uid, str(clip))
    got = []
    w.timeline.set_clips = got.append
    w._push_clips()
    assert got[-1][0]["end"] == pytest.approx(12.0, abs=0.1) and not got[-1][0]["label"].startswith("⟳")
    p.set_clip(b.uid, loop=True)
    w._push_clips()
    c = got[-1][0]
    assert c["label"].startswith("⟳") and c["start"] < 10.0 and c["end"] > 20.0
    w.dirty = False
    w.close()
