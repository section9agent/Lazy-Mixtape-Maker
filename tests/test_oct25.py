"""Shader inputs (music on any channel, textures, video clips), editing, backup, sidecar analysis, totals."""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

from lazy_mixtape_maker import audio_io  # noqa: E402
from lazy_mixtape_maker.visuals import ShaderLibrary, make_context, parse_shadertoy_json  # noqa: E402


def _need_gl():
    try:
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL available: {e}")


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    return ShaderLibrary()


def _shadertoy_json(code, inputs, extra_passes=()):
    return json.dumps({"Shader": {"info": {"name": "T", "username": "u"}, "renderpass": [
        {"type": "image", "name": "Image", "code": code, "inputs": inputs, "outputs": []}, *extra_passes]}})


MUSIC1 = "void mainImage(out vec4 c,in vec2 p){ vec2 uv=p/iResolution.xy; float s=texture(iChannel1, vec2(uv.x*0.3,0.25)).x; c=vec4(vec3(s),1.0);}"


def _brightness(shader, audio, t):
    from lazy_mixtape_maker.video import AudioTexture, GLRenderer
    r = GLRenderer(96, 54, audio=AudioTexture(audio))
    try:
        r.update_audio(t)
        r.draw_shader(shader, t, 0, 0)
        return float(np.frombuffer(r.composite(0.0), np.uint8).mean())
    finally:
        r.release()


def test_music_on_any_channel_reacts(lib):
    _need_gl()
    sh = lib.add_from_text(_shadertoy_json(MUSIC1, [{"channel": 1, "ctype": "music", "id": "x"}]))
    assert sh.passes and sh.passes[-1]["inputs"] == {"1": "audio"}      # the channel isn't lost any more
    sr = 44100
    loud = np.random.default_rng(0).uniform(-.6, .6, (2, sr * 2)).astype(np.float32)
    quiet = np.zeros_like(loud)
    assert _brightness(sh, loud, 1.5) > _brightness(sh, quiet, 1.5) + 20


def test_shader_sound_is_muted_and_noted(lib):
    snd = {"type": "sound", "name": "Sound", "code": "vec2 mainSound(int s,float t){return vec2(sin(t*440.));}",
           "inputs": [], "outputs": []}
    name, _a, _c, warns, _p = parse_shadertoy_json(_shadertoy_json(MUSIC1, [], [snd]))
    assert any("own sound" in w and "muted" in w for w in warns)


def test_texture_and_video_inputs(lib, tmp_path):
    _need_gl()
    from PIL import Image
    from lazy_mixtape_maker.video import GLRenderer
    from lazy_mixtape_maker.visuals import add_media
    red = tmp_path / "red.png"
    Image.new("RGB", (16, 16), (255, 0, 0)).save(red)
    name = add_media(red)
    code = "void mainImage(out vec4 c,in vec2 p){ c = texture(iChannel2, p/iResolution.xy); }"
    sh = lib.add_from_text(_shadertoy_json(code, [{"channel": 2, "ctype": "texture", "filepath": f"/media/a/{name}"}]))
    assert sh.passes[-1]["inputs"] == {"2": f"texture:{name}"} and not sh.missing_media()
    r = GLRenderer(64, 36)
    try:
        r.draw_shader(sh, 0.0, 0, 0)
        px = np.frombuffer(r.composite(0.0), np.uint8).reshape(36, 64, 3)
    finally:
        r.release()
    assert px[..., 0].mean() > 200 and px[..., 1].mean() < 40
    # a clip that is missing is reported, not fatal
    sh2 = lib.add_from_text(_shadertoy_json(code, [{"channel": 0, "ctype": "video", "filepath": "/media/a/gone.webm"}]))
    assert sh2.missing_media() and sh2.missing_media()[0][2] == "video"
    # a real clip plays
    clip = tmp_path / "blue.mp4"
    subprocess.run([audio_io.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x36:d=2:r=12", "-pix_fmt",
                    "yuv420p", str(clip)], check=True)
    vname = add_media(clip)
    code0 = code.replace("iChannel2", "iChannel0")
    sh3 = lib.add_from_text(_shadertoy_json(code0, [{"channel": 0, "ctype": "video", "filepath": f"/media/a/{vname}"}]))
    r = GLRenderer(64, 36)
    try:
        r.draw_shader(sh3, 0.5, 0, 0)
        px = np.frombuffer(r.composite(0.0), np.uint8).reshape(36, 64, 3)
    finally:
        r.release()
    assert px[..., 2].mean() > 150 and px[..., 0].mean() < 80


def test_edit_saved_shader_and_reject_bad_code(lib):
    _need_gl()
    from lazy_mixtape_maker.visuals import ShaderError
    sh = lib.add_from_text("void mainImage(out vec4 c,in vec2 p){ c=vec4(1.0,0.0,0.0,1.0);}", "Red")
    lib.update_code(sh.id, "void mainImage(out vec4 c,in vec2 p){ c=vec4(0.0,1.0,0.0,1.0);}")
    assert "0.0,1.0,0.0" in ShaderLibrary(lib.folder).get(sh.id).source             # persisted
    with pytest.raises(ShaderError):
        lib.update_code(sh.id, "void mainImage(out vec4 c,in vec2 p){ c = nope; }")
    assert "0.0,1.0,0.0" in lib.get(sh.id).source                                   # old version kept
    with pytest.raises(ValueError):
        lib.update_code("builtin:plasma", "x")


def test_backup_and_restore_everything(lib, tmp_path, monkeypatch):
    _need_gl()
    from PIL import Image
    from lazy_mixtape_maker.visuals import add_media
    png = tmp_path / "t.png"
    Image.new("RGB", (8, 8), (0, 255, 0)).save(png)
    n = add_media(png)
    code = "void mainImage(out vec4 c,in vec2 p){ c = texture(iChannel0, p/iResolution.xy); }"
    a = lib.add_from_text(_shadertoy_json(code, [{"channel": 0, "ctype": "texture", "filepath": f"/media/a/{n}"}]), "Tex")
    b = lib.add_from_text("void mainImage(out vec4 c,in vec2 p){ c=vec4(0.2);}", "Grey")
    f = tmp_path / "all.lmmshaders"
    assert lib.backup(f) == 2
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "fresh"))        # a brand new computer
    fresh = ShaderLibrary()
    assert fresh.restore(f) == (2, 0)
    assert {s.name for s in fresh.all() if not s.builtin} == {"Tex", "Grey"}
    assert not fresh.get(a.id).missing_media()                           # the texture came with the backup
    assert fresh.restore(f) == (0, 2)                                     # importing twice adds nothing
    with pytest.raises(ValueError):
        (tmp_path / "x.json").write_text("{}")
        fresh.restore(tmp_path / "x.json")


def test_analysis_sidecar_file(tmp_path):
    from lazy_mixtape_maker import analysis
    p = tmp_path / "Band - a.wav"
    synth.make_song(p, 120, 9, True, structure=[("intro", 4), ("verse", 4), ("chorus", 4)], tags={"title": "a", "artist": "Band"})
    an = analysis.analyze_file(p, cache_dir=tmp_path / "c1")
    side = analysis.sidecar_path(p)
    assert side.exists() and side.name == "Band - a.wav.lmmanalysis"
    # a different (empty) cache and a decode that must not happen: the sidecar alone is enough
    orig = audio_io.decode
    audio_io.decode = lambda *a, **k: (_ for _ in ()).throw(AssertionError("re-analysed"))
    try:
        again = analysis.analyze_file(p, cache_dir=tmp_path / "c2")
    finally:
        audio_io.decode = orig
    assert again.id == an.id and abs(again.bpm - an.bpm) < 0.01 and again.wave == an.wave
    # a changed file isn't trusted
    with open(p, "ab") as f:
        f.write(b"\0" * 5000)
    assert analysis._sidecar_load(p, audio_io.file_id(p)) is None


def test_total_length_format():
    from lazy_mixtape_maker.gui.panels import fmt_hms
    assert fmt_hms(0) == "00:00:00" and fmt_hms(3725) == "01:02:05" and fmt_hms(59.6) == "00:01:00"


def test_export_both_renders_once(tmp_path, monkeypatch):
    _need_gl()
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from lazy_mixtape_maker.engine import export_both, new_session
    from lazy_mixtape_maker.plan import MixSettings
    from lazy_mixtape_maker.video import VideoSettings
    d = tmp_path / "s"
    d.mkdir()
    for n, bpm, root in (("a", 120, 9), ("b", 124, 0)):
        synth.make_song(d / f"B - {n}.wav", bpm, root, True, structure=[("intro", 2), ("verse", 4), ("chorus", 4)],
                        tags={"title": n, "artist": "B"})
    s, _ = new_session(audio_io.list_audio_files([d]), MixSettings(seed=1, overlap_bars=2))
    calls = []
    from lazy_mixtape_maker import render
    orig = render.MixRun.__init__                                  # (what goes through the songs, whoever asks)
    monkeypatch.setattr(render.MixRun, "__init__", lambda self, *a, **k: (calls.append(1), orig(self, *a, **k))[1])
    vs = VideoSettings(width=96, height=54, fps=6, preset="ultrafast")
    for ext in (".wav", ".mp3"):
        calls.clear()
        res = export_both(s, tmp_path / f"m{ext}", tmp_path / "m.mp4", vs, ShaderLibrary())
        assert (tmp_path / f"m{ext}").exists() and (tmp_path / "m.cue").exists()
        assert (tmp_path / "m.mp4").stat().st_size > 1000 and res["video"].endswith("m.mp4")
        assert len(calls) == 1
        # and the video has the whole of it, as saved
        mix, video = (audio_io.decode(tmp_path / f) for f in (f"m{ext}", "m.mp4"))
        n = min(mix.shape[1], video.shape[1])
        assert abs(mix.shape[1] - video.shape[1]) < 0.3 * audio_io.SR
        assert np.abs(np.sqrt((mix[:, :n] ** 2).mean()) / np.sqrt((video[:, :n] ** 2).mean()) - 1) < 0.02
    assert not [f for f in tmp_path.iterdir() if f.name.startswith(".") or ".part" in f.name]


# ------------------------------------------------------------------------------------------- GUI
def _gui_window(tmp_path, monkeypatch, n=3):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.engine import new_session
    from lazy_mixtape_maker.gui.main_window import MainWindow
    from lazy_mixtape_maker.plan import MixSettings
    from lazy_mixtape_maker.session import save_session
    d = tmp_path / "songs"
    d.mkdir()
    for k, (nm, bpm, root) in enumerate((("a", 120, 9), ("b", 122, 0), ("c", 121, 2))[:n]):
        synth.make_song(d / f"B - {nm}.wav", bpm, root, True, structure=[("intro", 8), ("verse", 8), ("chorus", 8)],
                        tags={"title": nm, "artist": "B"})
    s, _ = new_session(audio_io.list_audio_files([d]), MixSettings(seed=1, overlap_bars=8))
    save_session(s, tmp_path / "m.lmm")
    w = MainWindow()
    w.resize(1400, 700)
    w.show()
    w.load_session(tmp_path / "m.lmm")
    for _ in range(5):
        app.processEvents()
    return app, w, d


def test_waveform_shows_on_every_track_at_80_percent(tmp_path, monkeypatch):
    app, w, _d = _gui_window(tmp_path, monkeypatch)
    tl = w.timeline
    tl.set_zoom(8.0)
    img = tl.grab().toImage()
    _slots, rects = tl._rects()
    for i, r in enumerate(rects):
        vals = []
        for x in range(int(r.left()) + 10, int(r.right()) - 10, 2):
            for y in range(int(r.top()) + 4, int(r.bottom()) - 26, 2):
                c = img.pixelColor(x, y)
                vals.append((c.red() + c.green() + c.blue()) // 3)
        dark = [v for v in vals if v < 70]
        assert len(dark) > 0.05 * len(vals), f"track {i + 1} has no dark waveform"
        assert 12 < float(np.median(dark)) < 55, "waveform should be about 80% black, not solid black"
    w.state.dirty = False
    w.close()


def test_totals_label_and_folder_add_asks_for_options(tmp_path, monkeypatch):
    app, w, d = _gui_window(tmp_path, monkeypatch)
    assert "3 songs" in w.info.text() and "mix length 00:" in w.info.text()
    # a folder added to an empty mix shows the Generate dialog first, and its choices are used
    from lazy_mixtape_maker.gui import main_window as mw
    w.state.new()
    shown = []

    class FakeDlg:
        def __init__(self, settings, has_edits, parent=None, playlist=False):
            shown.append(settings)
        def exec(self):
            return True
        def result_settings(self):
            s = shown[0]
            s.overlap_bars = 4
            s.seed = 7
            return s
    monkeypatch.setattr(mw, "GenerateDialog", FakeDlg)
    w.run_task = lambda title, fn, done, *a, **k: done(fn(lambda *x: None, lambda: False))
    w.add_files([str(d)], ask_options=True)
    assert shown and w.state.plan.settings.overlap_bars == 4 and len(w.state.plan.tracks) == 3
    # cancelling the dialog adds nothing
    w.state.new()
    FakeDlg.exec = lambda self: False
    w.add_files([str(d)], ask_options=True)
    assert not w.state.plan.tracks
    w.state.dirty = False
    w.close()


def test_edit_dialog_saves_and_offers_the_texture(tmp_path, monkeypatch):
    _need_gl()
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.gui.dialogs import EditShaderDialog
    lib = ShaderLibrary()
    code = "void mainImage(out vec4 c,in vec2 p){ c = texture(iChannel1, p/iResolution.xy); }"
    sh = lib.add_from_text(_shadertoy_json(code, [{"channel": 1, "ctype": "texture", "filepath": "/media/a/abc.jpg"}]), "Tex")
    assert sh.missing_media()
    dlg = EditShaderDialog(lib, sh)
    combo = dlg.image.combos[1]
    assert "abc.jpg" in combo.combo.currentText() and "file needed" in combo.combo.currentText()  # only what the code uses
    dlg.image.set_text(code.replace("c = texture", "c = 0.5 * texture"))
    dlg._save()
    assert dlg.saved and "0.5 *" in lib.get(sh.id).source
    assert lib.get(sh.id).passes[-1]["inputs"]["1"] == "texture:abc.jpg"                   # the input survived the edit
    bad = EditShaderDialog(lib, lib.get(sh.id))
    bad.image.set_text("void mainImage(out vec4 c,in vec2 p){ c = oops; }")
    bad._save()
    assert not bad.saved and "Not saved" in bad.msg.text()


def test_live_video_preview_follows_the_timeline(tmp_path, monkeypatch):
    _need_gl()
    import time
    app, w, _d = _gui_window(tmp_path, monkeypatch, n=2)
    w.open_video_preview()
    pv = w._vpreview
    got, problems = [], []
    pv.worker.frame.connect(lambda img, tag: got.append(img))
    pv.worker.unavailable.connect(problems.append)
    pv.worker.failed.connect(lambda m, _t: problems.append(m))

    def spin(sec, until=None):
        end = time.time() + sec
        while time.time() < end and not (until and until()):
            app.processEvents()
            time.sleep(0.02)

    def stalled(n):                        # the macOS runner's software OpenGL sometimes stops delivering frames
        if len(got) <= n and sys.platform == "darwin":
            pytest.skip("the macOS runner's software OpenGL stopped delivering frames to the preview thread")
    try:
        # software OpenGL (CI runners) can take a while to compile the first shader
        spin(30.0, lambda: got or problems)
        if not got and problems and "OpenGL" in problems[0] or (problems and not got and "context" in problems[0].lower()):
            pytest.skip("OpenGL can't be used from a second thread here: " + problems[0][:120])
        if not got and not problems and sys.platform == "darwin":
            pytest.skip("the macOS runner's software OpenGL never delivered a frame to the preview thread")
        assert got, "the preview should draw a frame as soon as it opens. Problems: %s" % problems[:2]
        n = len(got)
        w._seek(20.0)                      # scrubbing the timeline updates the picture
        spin(20.0, lambda: len(got) > n)
        stalled(n)
        assert len(got) > n and pv.time.text().startswith("0:20")
        img = got[-1]
        assert img.width() == 480 and img.height() == 270
        # closing and opening it again draws afresh from the new moment (it used to stay on the old picture)
        pv.close()
        spin(0.5)
        w._seek(40.0)
        n = len(got)
        w.open_video_preview()
        assert w._vpreview is pv and pv.worker.isRunning() and pv.timer.isActive()
        pv.worker.frame.connect(lambda img, tag: got.append(img))     # (in case a new drawing thread was made)
        # a new thread may have drawn its first frame before we were listening (fast runners), so nudge it once more
        spin(1.0)
        n = len(got)
        w._seek(40.5)
        spin(20.0, lambda: len(got) > n)
        stalled(n)
        assert len(got) > n and pv.time.text().startswith("0:40")
    finally:
        pv.close()
        pv._shutdown()                      # always stop the drawing thread, or Qt aborts at exit
        w.state.dirty = False
        w.close()


# ------------------------------------------------------------- shaders that bring their own files (Oct 29)
def _tex_shader_json(files):
    import json
    inputs = [{"channel": i, "ctype": "texture", "id": f"t{i}", "filepath": f"/media/a/{f}"} for i, f in enumerate(files)]
    return json.dumps({"Shader": {"info": {"name": "Textured one", "username": "u"}, "renderpass": [{
        "type": "image", "name": "Image", "inputs": inputs,
        "code": "void mainImage(out vec4 c, in vec2 p){ c = texture(iChannel0, p/iResolution.xy); }"}]}})


def _png_bytes():
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (32, 32), (10, 200, 30)).save(b, "PNG")
    return b.getvalue()


def test_shader_files_are_downloaded_into_the_shaders_folder_or_explained(lib, monkeypatch):
    monkeypatch.setattr("lazy_mixtape_maker.visuals.validate", lambda *a, **k: None)      # no OpenGL needed here
    import io
    import urllib.error
    import urllib.request
    good = _png_bytes()

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake(req, timeout=0):
        url = req.full_url
        if url.endswith("/media/a/good.png"):
            return Resp(good)
        raise urllib.error.HTTPError(url, 404, "nope", {}, None)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    sh = lib.add_from_text(_tex_shader_json(["good.png", "gone.png"]))
    folder = lib.shader_folder(sh.id)
    assert folder is not None and folder.parent == lib.folder and folder.name == "Textured one"
    assert (folder / "good.png").is_file() and (folder / f"{sh.id}.json").is_file()      # saved with the shader
    assert not (lib.folder / f"{sh.id}.json").exists()
    assert [m[3] for m in sh.missing_media()] == ["gone.png"]
    txt = lib.media_instructions(sh.id)
    assert "gone.png" in txt and "https://www.shadertoy.com/media/a/gone.png" in txt and str(folder) in txt
    assert (folder / lib.NOTE_NAME).is_file()                                            # how-to left in the folder
    # the user puts the file in the folder as told: it is found, the instructions go away
    (folder / "gone.png").write_bytes(good)
    assert sh.missing_media() == [] and lib.fetch_missing_media(sh.id) == []
    assert not (folder / lib.NOTE_NAME).exists() and lib.media_instructions(sh.id) == ""
    # survives a restart, and removing the shader removes its folder
    lib2 = ShaderLibrary()
    assert lib2.get(sh.id) is not None and lib2.shader_folder(sh.id) == folder
    lib2.remove(sh.id)
    assert not folder.exists()
    # offline: nothing downloads, one clear note, and it doesn't wait for every file
    def offline(req, timeout=0):
        raise urllib.error.URLError("no network")
    monkeypatch.setattr(urllib.request, "urlopen", offline)
    sh2 = lib2.add_from_text(_tex_shader_json(["x1.png", "x2.png"]), "Other")
    assert [m[3] for m in sh2.missing_media()] == ["x1.png", "x2.png"]
    assert (lib2.shader_folder(sh2.id) / lib2.NOTE_NAME).read_text(encoding="utf-8").count("shadertoy.com/media/a/") == 2


def test_plain_shaders_stay_loose_and_picked_files_move_in(lib, tmp_path, monkeypatch):
    monkeypatch.setattr("lazy_mixtape_maker.visuals.validate", lambda *a, **k: None)      # no OpenGL needed here
    from lazy_mixtape_maker.visuals import add_media
    plain = lib.add_from_text("void mainImage(out vec4 c, in vec2 p){ c = vec4(1.0); }", "Plain")
    assert lib.shader_folder(plain.id) is None and (lib.folder / f"{plain.id}.json").is_file()
    img = tmp_path / "pic.png"
    img.write_bytes(_png_bytes())
    name = add_media(img)
    sh = lib.add_from_text(_tex_shader_json([f"{name}"]).replace("/media/a/", "/media/a/"))
    f = lib.shader_folder(sh.id)
    assert f is not None and (f / name).is_file()
