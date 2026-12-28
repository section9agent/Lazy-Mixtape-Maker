"""Shader-or-video choice (mix + studio), and the project settings windows."""
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402
from test_videofiles import TINY, make_video  # noqa: E402

from lazy_mixtape_maker import audio_io, studio as st  # noqa: E402
from lazy_mixtape_maker.engine import new_session  # noqa: E402
from lazy_mixtape_maker.plan import MixSettings  # noqa: E402
from lazy_mixtape_maker.session import save_session  # noqa: E402
from lazy_mixtape_maker.video import build_mix_segments  # noqa: E402


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _mix_window(tmp_path):
    from lazy_mixtape_maker.gui.main_window import MainWindow
    d = tmp_path / "s"
    d.mkdir()
    synth.make_song(d / "A - one.wav", 120, 9, True, structure=TINY, tags={"title": "one", "artist": "A"})
    synth.make_song(d / "wavB.wav", 124, 0, True, structure=TINY, tags={"title": "two", "artist": "B"})
    make_video(d / "C - clip.mp4", d / "wavB.wav", "red")
    (d / "wavB.wav").unlink()
    synth.make_song(d / "D - plain.wav", 122, 4, True, structure=TINY, tags={"title": "plain", "artist": "D"})
    s, _ = new_session(audio_io.list_audio_files([d]), MixSettings(seed=1, overlap_bars=2, order="given"))
    save_session(s, tmp_path / "m.lmm")
    w = MainWindow()
    w.show()
    w.load_session(tmp_path / "m.lmm")
    return w, d


def _seg_videos(w):
    st_ = w.state
    segs, _ = build_mix_segments(st_.plan, st_.lib, st_.paths, st_.video, st_.shaders, w.tmp, 60.0)
    return [sg.video for sg in segs]


def test_mix_can_switch_between_a_shader_and_the_songs_video(app, tmp_path):
    w, d = _mix_window(tmp_path)
    s = w.state
    vi = next(i for i, t in enumerate(s.plan.tracks) if s.paths[t.song_id].endswith(".mp4"))
    uid = s.plan.tracks[vi].uid
    s.select(vi)
    tab = w.inspector.vis_tab
    tab._refresh()
    datas = [tab.combo.itemData(i) for i in range(tab.combo.count())]
    assert datas[:2] == ["@video", "@auto"] and tab.combo.currentData() == "@video"           # the video is what plays, and is listed
    assert _seg_videos(w)[vi] and _seg_videos(w)[vi].endswith(".mp4")
    shader = s.shaders.all()[1].id
    tab._assign(shader)                                                          # a shader instead of the video
    assert _seg_videos(w)[vi] is None and s.video.assignments[uid] == shader
    tab._refresh()
    assert tab.combo.currentData() == shader and tab.combo.itemData(0) == "@video"
    tab._assign("@video")                                                        # and back
    assert uid not in s.video.assignments and _seg_videos(w)[vi].endswith(".mp4")
    s.undo()
    assert _seg_videos(w)[vi] is None                                            # undo / redo follow it
    s.redo()
    assert _seg_videos(w)[vi].endswith(".mp4")
    # a clip that was chosen can be switched back to after trying a shader
    clip = str(d / "C - clip.mp4")
    tab._assign("@clip:" + clip)
    assert _seg_videos(w)[vi] == clip
    tab._assign(shader)
    assert _seg_videos(w)[vi] is None and s.video.clips[uid] == clip
    tab._refresh()
    assert tab.combo.findData("@clip:" + clip) >= 0
    tab._assign("@clip:" + clip)
    assert _seg_videos(w)[vi] == clip
    s.dirty = False
    w.close()


def test_studio_can_switch_between_a_shader_and_the_video(app, tmp_path):
    from lazy_mixtape_maker.gui.studio_window import StudioWindow
    d = tmp_path / "s"
    d.mkdir()
    synth.make_song(d / "song.wav", 120, 0, True, structure=TINY, tags={"title": "t", "artist": "a"})
    clip = d / "c.mp4"
    make_video(clip, d / "song.wav", "blue")
    p = st.new_project(d / "song.wav")
    p.add_marker(6.0, "B", "second")
    uid = p.markers[1].uid
    p.set_clip(uid, clip)
    win = StudioWindow()
    win.hist = st.StudioHistory(p)
    win.refresh(rebuild_lists=True)
    win.select(uid)

    def video_of(u):
        segs, _ = st.build_segments(win.project, win.shaders, 20.0)
        return next(sg.video for sg in segs if sg.uid == u)

    def choose(data):
        win.f_visual.setCurrentIndex(win.f_visual.findData(data))
        win._pick_visual(0)
    assert video_of(uid) == str(clip) and win.f_visual.currentData() == "@clip"
    choose(win.shaders.all()[2].id)                                              # a shader instead of the video
    m = win.project.find(uid)
    assert video_of(uid) is None and m.clip["off"] is True and m.clip["path"] == str(clip)    # the video is kept
    assert win.f_visual.currentData() == win.shaders.all()[2].id and win.f_visual.findData("@clip") >= 0
    assert win.timeline.clips == []                                              # and it isn't drawn as a placed video
    assert "Not shown" in win.c_note.text()
    choose("@clip")                                                              # back to the video
    assert video_of(uid) == str(clip) and "off" not in win.project.find(uid).clip and len(win.timeline.clips) == 1
    win.hist.undo()                                                              # undo goes back to the shader...
    win.refresh()
    assert video_of(uid) is None
    win.hist.redo()                                                              # ...and redo to the video
    win.refresh()
    assert video_of(uid) == str(clip)
    win.dirty = False
    win.close()
    # a video file as the source: pick a shader for a song, then go back to the file's own video
    mv = d / "src.mp4"
    make_video(mv, d / "song.wav", "green")
    p2 = st.new_project(mv)
    p2.add_marker(6.0, "", "b")
    win2 = StudioWindow()
    win2.hist = st.StudioHistory(p2)
    win2.refresh(rebuild_lists=True)
    u2 = p2.markers[1].uid
    win2.select(u2)
    assert win2.f_visual.itemData(0) == "@video" and win2.f_visual.currentData() == "@video"

    def v2(u):
        segs, _ = st.build_segments(win2.project, win2.shaders, 20.0)
        return next(sg.video for sg in segs if sg.uid == u)
    assert v2(u2) == str(mv)
    win2.f_visual.setCurrentIndex(win2.f_visual.findData(win2.shaders.all()[1].id))
    win2._pick_visual(0)
    assert v2(u2) is None
    win2.f_visual.setCurrentIndex(win2.f_visual.findData("@video"))
    win2._pick_visual(0)
    assert v2(u2) == str(mv) and win2.project.find(u2).shader == ""
    win2.dirty = False
    win2.close()


def test_mix_project_settings_without_starting_over(app, tmp_path):
    w, _d = _mix_window(tmp_path)
    s = w.state
    from lazy_mixtape_maker.gui import main_window as mw
    order = [t.uid for t in s.plan.tracks]
    s.edit(lambda p, lib: setattr(p.tracks[1], "src_start", p.tracks[1].src_start + 1.0))
    s.plan.tracks[1].auto_bounds = False
    trim = s.plan.tracks[1].src_start
    seen = {}

    class Fake(mw.GenerateDialog):
        rebuild_on = False

        def exec(self):
            seen["title"], seen["has_box"] = self.windowTitle(), self.rebuild is not None
            seen["order"] = self.order.isChecked()
            self.bars.setValue(5)
            self.style.setCurrentIndex(self.style.findData("crossfade"))
            self.rebuild.setChecked(Fake.rebuild_on)
            return True
    monkeypatch_dialog = mw.GenerateDialog
    mw.GenerateDialog = Fake
    try:
        w.project_settings()
        assert seen["title"] == "Project settings" and seen["has_box"] and seen["order"] is False      # given order shown as such
        assert s.plan.settings.overlap_bars == 5 and s.plan.settings.transition_style == "crossfade"
        assert [t.uid for t in s.plan.tracks] == order and s.plan.tracks[1].src_start == trim          # nothing was thrown away
        s.undo()
        assert s.plan.settings.overlap_bars == 2                                                       # undoable
        s.redo()
        Fake.rebuild_on = True
        w.project_settings()                                                                           # now the mix is made again
        assert s.plan.tracks[1].auto_bounds is True
    finally:
        mw.GenerateDialog = monkeypatch_dialog
    s.dirty = False
    w.close()


def test_studio_project_settings(app, tmp_path):
    from lazy_mixtape_maker.gui import studio_window as sw
    from lazy_mixtape_maker.gui.studio_settings import StudioSettingsDialog
    d = tmp_path / "s"
    d.mkdir()
    synth.make_song(d / "song.wav", 120, 0, True, structure=TINY, tags={"title": "t", "artist": "a"})
    p = st.new_project(d / "song.wav")
    p.add_marker(5.0, "B", "second")
    win = sw.StudioWindow()
    win.hist = st.StudioHistory(p)
    win.refresh(rebuild_lists=True)
    dlg = StudioSettingsDialog(win.project.video, win.shaders, False)
    assert dlg.changes() == {} and not dlg.use_video.isEnabled()
    seen = {}

    class Fake(sw.StudioSettingsDialog):
        def exec(self):
            seen["mode"] = self.mode.currentData()
            self.mode.setCurrentIndex(self.mode.findData("per_song"))
            self.res.setCurrentIndex(self.res.findData("1920x1080"))
            self.fps.setCurrentIndex(self.fps.findData(60))
            self.overlay.setChecked(False)
            self.blend.setValue(3.0)
            self.trans.type.setCurrentIndex(self.trans.type.findData("wipe"))
            return True
    orig = sw.StudioSettingsDialog
    sw.StudioSettingsDialog = Fake
    try:
        win.project_settings()
    finally:
        sw.StudioSettingsDialog = orig
    v = win.project.video
    assert (v.mode, v.width, v.height, v.fps, v.show_overlay, v.blend) == ("per_song", 1920, 1080, 60, False, 3.0)
    assert v.transition["type"] == "wipe"
    assert all(m.shader for m in win.project.markers)                  # "I choose per song" starts from what was shown
    win.hist.undo()
    assert win.project.video.width == 1280 and win.project.video.mode != "per_song"
    win.dirty = False
    win.close()


def test_video_size_can_be_changed_in_the_mix_window(app, tmp_path):
    w, _ = _mix_window(tmp_path)
    s = w.state
    panel = w.visuals
    w.bottom.setCurrentWidget(panel)                                       # (a tab only follows changes while it's open)
    app.processEvents()
    labels = [panel.res.itemText(i) for i in range(panel.res.count())]
    assert panel.res.currentText().startswith("1280")
    panel.res.setCurrentIndex(labels.index("1920 × 1080 (Full HD)"))      # a pick sticks
    assert (s.video.width, s.video.height) == (1920, 1080)
    assert panel.res.currentText().startswith("1920")
    panel.res.setCurrentIndex(labels.index("1080 × 1080 (square)"))
    assert (s.video.width, s.video.height) == (1080, 1080) and panel.res.currentText().startswith("1080")
    s.undo()
    assert panel.res.currentText().startswith("1920")
    s.dirty = False
    w.close()


def test_window_relayouts_after_maximize_and_gl_routes_are_listed(app, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication
    w, _ = _mix_window(tmp_path)
    w.setWindowState(Qt.WindowState.WindowMaximized)
    w.resize(900, 700)
    import time
    end = time.time() + 8                              # a desktop may keep animating the maximize for a while
    while time.time() < end and (getattr(w, "_relayout_timer", None) is None or w._relayout_timer.isActive()
                                 or time.time() < end - 7.5):
        QApplication.processEvents()
        time.sleep(0.02)
    assert w._relayout_timer is not None and not w._relayout_timer.isActive()
    w.s = None
    w.state.dirty = False
    w.close()
    # every route is tried and reported when none works
    from lazy_mixtape_maker import visuals
    import moderngl
    monkeypatch.setattr(moderngl, "create_standalone_context", lambda **k: (_ for _ in ()).throw(RuntimeError("nope " + str(k.get("backend")))))
    monkeypatch.setenv("LMM_GL_BACKEND", "egl")
    with pytest.raises(visuals.ShaderError) as e:
        visuals.make_context()
    msg = str(e.value)
    assert "egl: nope egl" in msg and "default: nope None" in msg
    assert msg.index("egl: nope") < msg.index("default: nope")             # the forced route goes first
    import sys
    if sys.platform.startswith("linux"):
        assert "egl-surfaceless" in msg and "software" in msg


def test_shader_name_can_be_edited_with_its_code(app, tmp_path):
    from lazy_mixtape_maker.gui.dialogs import EditShaderDialog
    from lazy_mixtape_maker.visuals import ShaderLibrary
    lib = ShaderLibrary()
    code = "void mainImage(out vec4 c,in vec2 p){ c = vec4(0.2); }"
    sh = lib.add("Old name", code, check=False)         # no OpenGL needed on the test machine
    dlg = EditShaderDialog(lib, sh)
    assert dlg.name.text() == "Old name" and not dlg.name.isReadOnly()
    dlg.name.setText("  Better name ")
    dlg._save()                                                    # only the name changed: no OpenGL needed
    assert dlg.saved and lib.get(sh.id).name == "Better name"
    blank = EditShaderDialog(lib, lib.get(sh.id))
    blank.name.setText("   ")
    blank._save()
    assert lib.get(sh.id).name == "Better name"                    # an empty name is ignored
    built_in = EditShaderDialog(lib, lib.all()[0])
    assert built_in.name.isReadOnly()


def test_new_mix_from_all_songs(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from lazy_mixtape_maker.plan import order_songs, MixSettings
    w, _ = _mix_window(tmp_path)
    st = w.state
    tb = [a for a in w.findChildren(type(w.a_gen)) if a in (w.a_newmix, w.a_mashup)]
    assert w.a_newmix.shortcut().toString() == "Ctrl+Shift+N" and len(tb) == 2
    bars = [t for t in w.findChildren(__import__("PySide6.QtWidgets", fromlist=["QToolBar"]).QToolBar)]
    acts = [a for b in bars for a in b.actions()]
    assert w.a_mashup in acts and w.a_newmix in acts                # both are toolbar buttons
    ids = [t.song_id for t in st.plan.tracks]
    st.edit(lambda p, lib: p.tracks.pop(1))                         # take a song out of the mix
    assert len(st.plan.tracks) == len(ids) - 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w.new_mix()
    assert sorted(t.song_id for t in st.plan.tracks) == sorted(ids)  # it's back
    assert st.plan.settings.seed != 0 and st.plan.settings.shuffle == st.plan.settings.seed
    st.undo()
    assert len(st.plan.tracks) == len(ids) - 1
    # different seeds give different orders (still each a smooth path)
    songs = [st.lib[i] for i in ids]
    orders = {tuple(a.id for a in order_songs(songs, MixSettings(shuffle=k))) for k in range(1, 30)}
    assert len(orders) >= 2
    assert tuple(a.id for a in order_songs(songs, MixSettings(shuffle=5))) == tuple(a.id for a in order_songs(songs, MixSettings(shuffle=5)))
    st.dirty = False
    w.close()


def test_visual_tab_previews_clips_and_plays_live(app, tmp_path):
    """The Visual tab shows a video clip's (or the song's own video's) picture, and a live preview of the visual
    on its own, a bit bigger than before."""
    import time
    from PySide6.QtWidgets import QApplication
    w, d = _mix_window(tmp_path)
    s = w.state
    tab = w.inspector.vis_tab
    w.inspector.setCurrentWidget(tab)

    def wait(cond, secs=60):
        end = time.monotonic() + secs
        while time.monotonic() < end and not cond():
            QApplication.processEvents()
            time.sleep(0.02)
        return cond()
    vi = next(i for i, t in enumerate(s.plan.tracks) if s.paths[t.song_id].endswith(".mp4"))
    s.select(vi)
    tab._refresh()
    assert tab._target()[0] == "video"
    assert wait(lambda: tab.pic.pixmap() is not None), tab.pic.text()       # a frame of the song's own video
    assert tab.pic.minimumSize().width() >= 320
    other = next(i for i in range(len(s.plan.tracks)) if i != vi)
    s.select(other)
    tab._refresh()
    assert tab._target()[0] == "shader"
    seen = []
    tab._ensure_worker().frame.connect(lambda img, tag: seen.append(tag))
    tab.b_live.setChecked(True)
    ok = wait(lambda: seen.count("live") >= 3 or "OpenGL" in tab.pic.text())
    if "OpenGL" in tab.pic.text():                                      # (some CI machines have no OpenGL 3.3)
        tab.b_live.setChecked(False)
        tab.shutdown()
        s.dirty = False
        pytest.skip("no OpenGL")
    assert ok
    tab.b_live.setChecked(False)
    tab.shutdown()
    s.dirty = False
    w.close()


def test_zoom_keeps_the_playhead_in_place(app, tmp_path):
    from PySide6.QtWidgets import QApplication
    w, d = _mix_window(tmp_path)
    tl, sb = w.timeline, w.scroll.horizontalScrollBar()
    QApplication.processEvents()                                  # (opening fits the mix to the window first)
    tl.set_zoom(80.0)                                             # zoomed right in: the view can scroll
    QApplication.processEvents()
    assert sb.maximum() > 0
    t = tl.total_seconds() * 0.5
    w._seek(t)
    sb.setValue(int(t * tl.pps + 20) - w.scroll.viewport().width() // 3)
    QApplication.processEvents()
    before = t * tl.pps + 20 - sb.value()                         # where the playhead is in the view
    for z in (1 / 1.3, 1 / 1.3, 1.3, 1 / 1.3):
        tl.set_zoom(tl.pps * z)
        QApplication.processEvents()
        on_screen = t * tl.pps + 20 - sb.value()
        assert abs(on_screen - before) < 3 or sb.value() in (0, sb.maximum()), (tl.pps, on_screen, before)
    w.state.dirty = False
    w.close()


def test_a_new_mix_keeps_the_visuals_you_chose_and_clips_follow_the_song(app, tmp_path):
    """Visuals, clips and video shapes you picked stay on their songs through a new mix; only the ones left to
    the app are picked again. A clip on a song plays at the song's speed, from the song's place."""
    w, d = _mix_window(tmp_path)
    s = w.state
    tab = w.inspector.vis_tab
    plain = next(i for i, t in enumerate(s.plan.tracks) if s.lib[t.song_id].title == "plain")
    one = next(i for i, t in enumerate(s.plan.tracks) if s.lib[t.song_id].title == "one")
    shader = s.shaders.all()[2].id
    s.select(plain)
    tab._assign(shader)                                       # chosen by hand
    clip = str(d / "C - clip.mp4")
    s.select(one)
    tab._assign("@clip:" + clip)                             # a clip by hand
    s.video.fits[s.plan.tracks[one].uid] = "fill"
    old_auto = dict(s.video.auto_picks)
    assert old_auto and len(s.video.assignments) == 2         # only the two chosen by hand
    s.select(next(i for i in range(len(s.plan.tracks)) if i not in (plain, one)))
    tab._refresh()
    assert tab.combo.currentData() in ("@auto", "@video")
    ids = [t.song_id for t in s.plan.tracks]
    s.generate(MixSettings(seed=7, overlap_bars=2), ids)
    by_title = {s.lib[t.song_id].title: t.uid for t in s.plan.tracks}
    assert s.video.assignments[by_title["plain"]] == shader
    assert s.video.assignments[by_title["one"]] == "@clip:" + clip and s.video.fits[by_title["one"]] == "fill"
    assert not s.video.auto_picks                              # the app picks those again
    segs, _ = build_mix_segments(s.plan, s.lib, s.paths, s.video, s.shaders, w.tmp, 60.0)
    sg = next(x for x in segs if x.uid == by_title["one"])
    assert sg.video == clip and sg.vcurve is not None and sg.vloop and sg.vfit == "fill"
    u = 3.0
    assert sg.video_time(sg.start + u) == pytest.approx(float(sg.vcurve.src_time(u)))   # the song's own time
    s.dirty = False
    w.close()


def test_split_uses_the_stems_already_there(app, tmp_path, monkeypatch):
    """Songs with stems in the stems folder are not split again. With "6 stems" on, songs split into 4 are offered
    a redo, not redone by themselves."""
    from PySide6.QtWidgets import QMessageBox

    from lazy_mixtape_maker import stems
    w, d = _mix_window(tmp_path)
    s = w.state
    ids = [t.song_id for t in s.plan.tracks]
    four = {k: tmp_path / f"{k}.flac" for k in ("bass", "drums", "other", "vocals")}
    monkeypatch.setattr(stems, "cached", lambda sid: four if sid != ids[0] else None)   # all but one split, in 4
    monkeypatch.setattr(stems, "six_stems", lambda: True)
    monkeypatch.setattr(stems, "available", lambda: True)
    ran, shown = [], []
    monkeypatch.setattr(w, "run_task", lambda title, job, done, **k: ran.append(job))
    done_split = []
    monkeypatch.setattr(stems, "split", lambda path, sid, **kw: done_split.append(sid) or {})
    monkeypatch.setattr(stems, "lag", lambda *a: None)

    def click(which):
        def exec_(box):
            shown.append(box.text())
            btns = [b for b in box.buttons() if box.buttonRole(b) != QMessageBox.ButtonRole.RejectRole]
            box_btn = btns[which] if which < len(btns) else box.button(QMessageBox.StandardButton.Cancel)
            box_btn.click()
            return 0
        return exec_
    monkeypatch.setattr(QMessageBox, "exec", click(0))
    w.split_stems()
    assert "already split" in shown[-1] and "4 stems" in shown[-1]
    ran[-1](lambda *a: None, lambda: False)
    assert done_split == [ids[0]]                               # only the new one
    done_split.clear()
    monkeypatch.setattr(QMessageBox, "exec", click(1))
    w.split_stems()
    ran[-1](lambda *a: None, lambda: False)
    assert done_split == ids                                     # asked for: the new one, then the 4-stem ones again
    monkeypatch.setattr(stems, "six_stems", lambda: False)
    monkeypatch.setattr(stems, "cached", lambda sid: four)
    n = len(ran)
    w.split_stems()
    assert len(ran) == n                                         # nothing to do
    s.dirty = False
    w.close()
