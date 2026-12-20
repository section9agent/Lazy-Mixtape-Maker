"""Importing shaders from files: the ZIPs downloaded from Shadertoy (the Shadertoy browser extension's Export ZIP:
<id>.json + readme.txt), Shadertoy JSON (one shader or a whole profile), .milk and .glsl, alone or in a ZIP."""
import io
import json
import os
import zipfile
from pathlib import Path

import pytest

from lazy_mixtape_maker import visuals
from lazy_mixtape_maker.visuals import ShaderLibrary, media_path

IMG = ("void mainImage(out vec4 c, in vec2 p){ vec2 u = p / iResolution.xy;"
       " c = vec4(texture(iChannel0, u).rgb * 0.5 + vec3(u, 0.5) * 0.5, 1.0); }")
BUF = ("void mainImage(out vec4 c, in vec2 p){ vec2 u = p / iResolution.xy;"
       " c = mix(texture(iChannel0, u), vec4(u, sin(iTime) * 0.5 + 0.5, 1.0), 0.1); }")
SHOW = "void mainImage(out vec4 c, in vec2 p){ c = texture(iChannel0, p / iResolution.xy); }"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c63f8cfc0f01f0005000201ab5c3c7c0000000049454e44ae426082")


def saved(sid, name, user, passes):
    """What the site's editor (and the extension) saves: ShaderToy.Save()."""
    return {"ver": "0.1", "info": {"id": sid, "date": "1700000000", "viewed": 10, "name": name, "username": user,
                                   "description": "", "likes": 1, "published": 3, "flags": 0, "usePreview": 0,
                                   "tags": ["test"], "hasliked": 0}, "renderpass": passes}


def single(sid="Xs3Bzz", name="Tex Tint", tex="ab12cd34_wood.png"):
    return saved(sid, name, "maker", [{
        "inputs": [{"id": "4dXGRn", "src": f"/media/a/{tex}", "ctype": "texture", "channel": 0,
                    "sampler": {"filter": "mipmap", "wrap": "repeat", "vflip": "true", "srgb": "false",
                                "internal": "byte"}, "published": 1}],
        "outputs": [{"id": "4dfGRr", "channel": 0}], "code": IMG, "name": "Image", "description": "",
        "type": "image"}])


def multipass(sid="Ws2Bzz", name="Feedback Glow"):
    return saved(sid, name, "maker", [
        {"inputs": [{"id": "4dXGR8", "src": "/media/previz/buffer00.png", "ctype": "buffer", "channel": 0,
                     "sampler": {}, "published": 1}],
         "outputs": [{"id": "4dXGR8", "channel": 0}], "code": BUF, "name": "Buffer A", "description": "",
         "type": "buffer"},
        {"inputs": [{"id": "4dXGR8", "src": "/media/previz/buffer00.png", "ctype": "buffer", "channel": 0,
                     "sampler": {}, "published": 1}],
         "outputs": [{"id": "4dfGRr", "channel": 0}], "code": SHOW, "name": "Image", "description": "",
         "type": "image"}])


def extension_zip(path: Path, shader: dict, extra: dict | None = None) -> Path:
    """Like the Shadertoy extension's Export ZIP."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("readme.txt", f'"{shader["info"]["name"]}" provided by maker\nhttps://www.shadertoy.com/view/'
                                 f'{shader["info"]["id"]}\n----\nYou can upload the JSON file of the shader using\n'
                                 "https://github.com/patuwwy/ShaderToy-Chrome-Plugin\n")
        z.writestr(f'{shader["info"]["id"]}.json', json.dumps(shader))
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return path


@pytest.fixture(scope="module", autouse=True)
def need_gl():
    """Adding a shader compiles it, which needs OpenGL (the Windows build machines have none)."""
    from lazy_mixtape_maker.visuals import make_context
    try:
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL available: {e}")


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    fetched = []
    monkeypatch.setattr(ShaderLibrary, "fetch_missing_media", lambda self, sid, timeout=12.0: fetched.append(sid) or [])
    lib = ShaderLibrary()
    lib.fetched = fetched
    return lib


def test_a_shadertoy_zip_with_its_texture(lib, tmp_path):
    z = extension_zip(tmp_path / "maker - Tex Tint.zip", single(), {"textures/ab12cd34_wood.png": PNG})
    added, problems = lib.import_files([z])
    assert problems == [] and len(added) == 1
    sh = added[0]
    assert (sh.name, sh.author, sh.origin) == ("Tex Tint", "maker", "shadertoy-zip")
    assert sh.url == "https://www.shadertoy.com/view/Xs3Bzz"
    assert sh.missing_media() == [] and lib.fetched == []           # the texture came in the ZIP: kept beside it
    assert media_path("ab12cd34_wood.png").read_bytes() == PNG
    again = ShaderLibrary()                                           # it's saved
    assert again.get(sh.id).name == "Tex Tint" and again.get(sh.id).missing_media() == []
    added2, _ = lib.import_files([z])                                 # importing it twice doesn't make two
    assert [s.id for s in added2] == [sh.id] and sum(1 for s in lib.all() if s.name == "Tex Tint") == 1


def test_a_texture_not_in_the_zip_is_downloaded(lib, tmp_path):
    z = extension_zip(tmp_path / "t.zip", single(tex="ffff0000_rock.jpg"))
    added, problems = lib.import_files([z])
    assert len(added) == 1 and lib.fetched == [added[0].id]


def test_multipass_and_many_at_once(lib, tmp_path):
    milk = (Path(visuals.__file__).parent / "assets" / "milkdrop")
    preset = next(milk.rglob("*.milk"))
    with zipfile.ZipFile(tmp_path / "pack.zip", "w") as z:
        z.writestr("pack/Ws2Bzz.json", json.dumps(multipass()))
        z.writestr("pack/Xs3Bzz.json", json.dumps(single()))
        z.writestr("pack/ab12cd34_wood.png", PNG)
        z.writestr("pack/glow.glsl", IMG.replace("iChannel0, u).rgb", "iChannel0, u * 2.0).rgb"))
        z.writestr("pack/" + preset.name, preset.read_bytes())
        z.writestr("pack/readme.txt", "just a note")
        z.writestr("pack/notes.txt", "more notes, not code")
        z.writestr("__MACOSX/pack/._Ws2Bzz.json", b"\x00\x05\x16\x07junk")
        z.writestr("pack/broken.json", "{\"renderpass\": [{\"type\": \"image\", \"code\": \"oops\", \"inputs\": []}]}")
    added, problems = lib.import_files([tmp_path / "pack.zip"])
    names = {s.name for s in added}
    assert {"Feedback Glow", "Tex Tint", "glow"} <= names and len(added) == 4
    fb = next(s for s in added if s.name == "Feedback Glow")
    assert [p["name"] for p in fb.passes] == ["Buffer A", "Image"] and fb.passes[0]["inputs"]["0"] == "buffer:A"
    assert any(s.is_milk for s in added)
    assert len(problems) == 1 and "broken.json" in problems[0]       # the rest still came in; notes are ignored


def test_profile_json_and_plain_files(lib, tmp_path):
    prof = tmp_path / "maker.json"                                   # the extension's "download all my shaders"
    prof.write_text(json.dumps([single(), multipass()]))
    code = tmp_path / "Swirl.glsl"
    code.write_text("void mainImage(out vec4 c, in vec2 p){ c = vec4(fract(p.x * 0.01 + iTime), 0.2, 0.6, 1.0); }")
    added, problems = lib.import_files([prof, code])
    assert problems == [] and [s.name for s in added] == ["Tex Tint", "Feedback Glow", "Swirl"]
    assert lib.add_from_file(prof).name == "Tex Tint"                # (the command line's --add-shader too)


def test_what_isnt_a_shader_says_so(lib, tmp_path):
    (tmp_path / "fake.zip").write_bytes(b"not a zip")
    with zipfile.ZipFile(tmp_path / "empty.zip", "w") as z:
        z.writestr("readme.txt", "hello")
        z.writestr("photo.png", PNG)
    (tmp_path / "other.json").write_text('{"hello": 1}')
    added, problems = lib.import_files([tmp_path / "fake.zip", tmp_path / "empty.zip", tmp_path / "other.json"])
    assert added == [] and len(problems) == 3
    assert "isn't a ZIP" in problems[0] and "no shader" in problems[1] and "isn't a Shadertoy shader" in problems[2]


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])          # (kept for the whole module: Qt is torn down last)


def test_library_window_imports_and_takes_drops(app, lib, tmp_path, monkeypatch):
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QMessageBox
    from lazy_mixtape_maker.gui.shader_manager import ShaderManager
    from lazy_mixtape_maker.gui.panels import ThumbCache
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: said.append(("info", a[2])))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(("warn", a[2])))
    thumbs = ThumbCache()
    m = ShaderManager(lib, thumbs)
    m.kind.setCurrentIndex(m.kind.findData("milkdrop"))
    z = extension_zip(tmp_path / "maker - Tex Tint.zip", single(), {"ab12cd34_wood.png": PNG})
    m.import_files([str(z)])
    assert said[-1][0] == "info" and 'Added 1 visual: "Tex Tint"' in said[-1][1]
    assert m.current().name == "Tex Tint" and m.kind.currentData() == "all"
    urls = [QUrl.fromLocalFile(str(extension_zip(tmp_path / "two.zip", multipass()))),
            QUrl.fromLocalFile(str(tmp_path / "song.mp3"))]                    # (not a shader: ignored)

    class Drop:                                                                # what a drop on the window hands over
        accepted = False

        def mimeData(self):
            return self

        def hasUrls(self):
            return True

        def urls(self):
            return urls

        def acceptProposedAction(self):
            Drop.accepted = True
    m.dragEnterEvent(Drop())
    assert Drop.accepted
    m.dropEvent(Drop())
    for _ in range(20):
        app.processEvents()
    assert m.current().name == "Feedback Glow"
    m.shutdown(); thumbs.shutdown()
    m.close()
    m.deleteLater()
    app.processEvents()


def test_built_in_visuals_can_be_removed_and_brought_back(lib, app, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from lazy_mixtape_maker.gui.panels import ThumbCache
    from lazy_mixtape_maker.gui.shader_manager import ShaderManager
    from lazy_mixtape_maker.video import VideoSettings, pick_visuals
    from lazy_mixtape_maker.visuals import BUILTIN, source_of
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    thumbs = ThumbCache()
    m = ShaderManager(lib, thumbs)
    plasma = next(iter(BUILTIN))
    lib.remove(plasma)                                            # one of them
    assert plasma not in [s.id for s in lib.all()] and lib.get(plasma) is not None   # (mixes using it keep it)
    m.remove_builtins("shadertoy")                                # a whole family
    assert not [s for s in lib.all() if s.builtin and source_of(s) == "shadertoy"]
    vs = VideoSettings()
    vs.mode = "random"
    assert not set(pick_visuals(["a", "b", "c"], [None] * 3, vs, lib)) & set(BUILTIN)
    m.restore_builtins()
    assert plasma in [s.id for s in lib.all()]
    m.shutdown(); thumbs.shutdown()
    m.close()
    m.deleteLater()
    app.processEvents()
