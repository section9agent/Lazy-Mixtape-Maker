"""Shadertoy shaders that ran on the website but not in the app: the editor's own export marks Buffer inputs as
textures (buffer00.png...), Volume and Cube passes, Mesa merging a macro's '-' with a negative argument into
'--', a shader with its own version of mix(), non-ASCII characters in comments, per-input filter / wrap."""
import json
import os
import zipfile

import numpy as np
import pytest

from lazy_mixtape_maker import glsl_compat
from lazy_mixtape_maker.visuals import Shader, ShaderLibrary, normalize_inputs, parse_shadertoy_json


@pytest.fixture(scope="module", autouse=True)
def need_gl():
    from lazy_mixtape_maker.visuals import make_context
    try:
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL available: {e}")


def smp(f="linear", w="clamp"):
    return {"filter": f, "wrap": w, "vflip": "true", "srgb": "false", "internal": "byte"}


def editor_export(passes, name="T"):
    """What the editor's Save() (and the browser extension) writes: 'type' and 'filepath', and a Buffer read by
    another pass listed as a texture /media/previz/buffer00.png."""
    return {"ver": "0.1", "info": {"id": "abcdef", "name": name, "username": "u"}, "renderpass": passes}


BUF_A = {"channel": 0, "type": "texture", "id": "4dXGR8", "filepath": "/media/previz/buffer00.png",
         "sampler": smp("nearest")}


def test_buffers_listed_as_textures_are_buffers():
    j = editor_export([
        {"inputs": [BUF_A], "outputs": [], "code": "void mainImage(out vec4 c, in vec2 p){ c = texture(iChannel0, p); }",
         "name": "Image", "type": "image"},
        {"inputs": [dict(BUF_A), {"channel": 1, "type": "keyboard", "id": "4dXGRr",
                                  "filepath": "/media/previz/keyboard.png", "sampler": smp("nearest")}],
         "outputs": [{"channel": 0, "id": "4dXGR8"}],
         "code": "void mainImage(out vec4 c, in vec2 p){ c = texture(iChannel0, p) + 0.01; }",
         "name": "Buffer A", "type": "buffer"}])
    name, author, code, warns, passes = parse_shadertoy_json(json.dumps(j))
    ins = {p["name"]: p["inputs"] for p in passes}
    assert ins["Buffer A"] == {"0": "buffer:A", "1": "keyboard"} and ins["Image"] == {"0": "buffer:A"}
    assert passes[0]["name"] == "Buffer A" and passes[-1]["samplers"]["0"]["filter"] == "nearest"
    sh = Shader("x", name, code, passes=passes)
    assert sh.missing_media() == []                       # nothing to ask for
    # ... and shaders imported by earlier versions are put right when they're loaded
    old = [{"name": "Image", "type": "image", "code": "", "inputs": {"0": "texture:buffer01.png",
                                                                      "1": "texture:keyboard.png",
                                                                      "2": "texture:abc123.png"}}]
    assert normalize_inputs(old)[0]["inputs"] == {"0": "buffer:B", "1": "keyboard", "2": "texture:abc123.png"}
    assert Shader.from_dict({"id": "y", "name": "n", "source": "", "passes": old}).missing_media()[0][3] == "abc123.png"


def test_macro_arguments_dont_fuse():
    src = "#define remap(x,a,b,c,d) (((x-a)/(b-a))*(d-c)+c)\n#define SQ(v) v*v\n"
    out = glsl_compat.space_macro_args(src)
    assert "( x - a )" in out.replace("  ", " ") or "(( x - a )" in out
    assert "#define SQ(v)  v * v " in out or "SQ(v) v * v" in out.replace("  ", " ")


def test_non_ascii_and_windows_line_ends():
    assert glsl_compat.clean("// Schindler's List\u2014\r\nfloat a;\ufeff") == "// Schindler's List \nfloat a;"


MIX_OVERLOAD = """
struct Material { vec3 col; float rough; };
Material mix(Material a, Material b, float t) { return Material(mix(a.col, b.col, t), mix(a.rough, b.rough, t)); }
void mainImage(out vec4 c, in vec2 p){
    Material m = mix(Material(vec3(1.0, 0.0, 0.0), 0.2), Material(vec3(0.0, 0.0, 1.0), 0.8), 0.25);
    c = vec4(mix(m.col, vec3(0.0, 1.0, 0.0), 0.0), 1.0);
}
"""

MACRO_MINUS = """
#define remap(x,a,b,c,d) (((x-a)/(b-a))*(d-c)+c)
void mainImage(out vec4 c, in vec2 p){ c = vec4(vec3(remap(0.0, -1.0, 1.0, 0.0, 1.0)), 1.0); }
"""


@pytest.mark.parametrize("code, rgb", [(MIX_OVERLOAD, (191, 0, 64)), (MACRO_MINUS, (128, 128, 128))])
def test_shaders_that_trip_some_drivers_compile_and_draw_right(code, rgb):
    from lazy_mixtape_maker.video import GLRenderer
    from lazy_mixtape_maker.visuals import validate
    assert validate(code) is None
    r = GLRenderer(32, 18)
    try:
        r.draw_shader(Shader("s", "s", code), 0.5, 0, 0)
        assert not r.warnings
        px = np.frombuffer(r.scene[0][0].read(), np.uint8).reshape(18, 32, 4)[9, 16, :3]
        assert np.abs(px.astype(int) - rgb).max() <= 2, px
    finally:
        r.release()


VOLUME = """void mainVolume(out vec4 c, in vec3 p){ c = vec4(p / iResolution.xyz, 1.0); }"""
READ_VOLUME = """void mainImage(out vec4 c, in vec2 p){
    vec3 v = texture(iChannel0, vec3(0.25, 0.5, 0.75)).rgb;   // a 3D texture
    c = vec4(v, 1.0); }"""
CUBE = """void mainCubemap(out vec4 c, in vec2 p, in vec3 ro, in vec3 rd){ c = vec4(abs(rd), 1.0); }"""
READ_CUBE = """void mainImage(out vec4 c, in vec2 p){ c = vec4(texture(iChannel1, vec3(0.0, 0.0, -1.0)).rgb, 1.0); }"""


def test_volume_and_cube_passes(tmp_path, monkeypatch):
    j = editor_export([
        {"inputs": [], "outputs": [{"channel": 0, "id": "XsX3Rr"}], "code": VOLUME, "name": "Volume A", "type": "volume"},
        {"inputs": [], "outputs": [{"channel": 0, "id": "4dX3Rr"}], "code": CUBE, "name": "Cube A", "type": "cubemap"},
        {"inputs": [{"channel": 0, "type": "volume", "id": "XsX3Rr", "filepath": "/media/previz/volume00.png",
                     "sampler": smp("linear", "repeat")},
                    {"channel": 1, "type": "cubemap", "id": "4dX3Rr", "filepath": "/media/previz/cubemap00.png",
                     "sampler": smp()}],
         "outputs": [{"channel": 0, "id": "4dfGRr"}], "code": READ_VOLUME.replace("vec4(v, 1.0)", "vec4(v, 1.0) * 0.5 + 0.5 * vec4(texture(iChannel1, vec3(0.0, 0.0, -1.0)).rgb, 1.0)"),
         "name": "Image", "type": "image"}])
    name, author, code, warns, passes = parse_shadertoy_json(json.dumps(j))
    ins = {p["name"]: p["inputs"] for p in passes}
    assert ins["Image"] == {"0": "volume:A", "1": "cube:A"} and [p["type"] for p in passes] == ["volume", "cubemap", "image"]
    from lazy_mixtape_maker.video import GLRenderer
    from lazy_mixtape_maker.visuals import validate
    assert validate(code, passes) is None
    r = GLRenderer(32, 18)
    try:
        r.draw_shader(Shader("v", name, code, passes=passes), 0.5, 0, 0)
        assert not r.warnings
        px = np.frombuffer(r.scene[0][0].read(), np.uint8).reshape(18, 32, 4)[9, 16, :3] / 255.0
        want = 0.5 * np.array([0.25, 0.5, 0.75]) + 0.5 * np.array([0.0, 0.0, 1.0])   # the volume's xyz, the -Z face
        assert np.abs(px - want).max() < 0.03, px
    finally:
        r.release()


def test_the_editors_zip_with_a_volume_imports(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    j = editor_export([
        {"inputs": [], "outputs": [{"channel": 0, "id": "XsX3Rr"}], "code": VOLUME, "name": "Volume A", "type": "volume"},
        {"inputs": [{"channel": 0, "type": "volume", "id": "XsX3Rr", "filepath": "/media/previz/volume00.png",
                     "sampler": smp()}],
         "outputs": [{"channel": 0, "id": "4dfGRr"}], "code": READ_VOLUME, "name": "Image", "type": "image"},
        {"inputs": [], "outputs": [], "code": "#define ZERO (min(iFrame, 0))\n// a comment \u2014 with a dash",
         "name": "Common", "type": "common"}], name="Snow")
    with zipfile.ZipFile(tmp_path / "s.zip", "w") as z:
        z.writestr("abcdef.json", json.dumps(j))
        z.writestr("readme.txt", "x")
    added, problems = ShaderLibrary().import_files([tmp_path / "s.zip"])
    assert problems == [] and added[0].name == "Snow" and added[0].missing_media() == []


def test_sampler_settings_are_used():
    """Shadertoy's per-input filter: a nearest-filtered buffer read between two texels gives one of them."""
    from lazy_mixtape_maker.video import GLRenderer
    buf = "void mainImage(out vec4 c, in vec2 p){ c = vec4(step(16.0, p.x)); }"
    img = "void mainImage(out vec4 c, in vec2 p){ c = vec4(texture(iChannel0, vec2(16.0 / 32.0, 0.5)).rrr, 1.0); }"
    out = {}
    for f in ("nearest", "linear"):
        passes = [{"name": "Buffer A", "type": "buffer", "code": buf, "inputs": {}},
                  {"name": "Image", "type": "image", "code": img, "inputs": {"0": "buffer:A"},
                   "samplers": {"0": {"filter": f, "wrap": "clamp", "vflip": True}}}]
        r = GLRenderer(32, 18)
        try:
            r.draw_shader(Shader(f, f, img, passes=passes), 0.5, 0, 0)
            out[f] = np.frombuffer(r.scene[0][0].read(), np.uint8).reshape(18, 32, 4)[9, 16, 0]
        finally:
            r.release()
    assert out["nearest"] in (0, 255) and 100 < out["linear"] < 155
