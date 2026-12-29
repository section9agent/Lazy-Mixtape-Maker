"""Visuals: a local library of Shadertoy-style fragment shaders.

Shaders are plain Shadertoy "Image" pass code (``void mainImage(out vec4, in vec2)``).
Anything the user imports is stored on disk (one JSON file per shader) so it is
available offline from then on. A handful of original shaders ship with the app.

Importing from shadertoy.com never needs the network: copy the code from the
shader's editor (or use its "download JSON" export) and paste / load it. An
optional online import using a user-supplied Shadertoy API key is also provided."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import shutil

import numpy as np

from . import jaguar, milkdrop

# ------------------------------------------------------------------ data location
def data_dir() -> Path:
    env = os.environ.get("LMM_DATA_DIR")
    if env:
        base = Path(env)
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "LazyMixtapeMaker"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "LazyMixtapeMaker"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "LazyMixtapeMaker"
    return base


def media_dir() -> Path:
    """Where textures and video clips used by shaders are kept (inside the app data folder)."""
    return data_dir() / "media"


_LIB_FOLDERS: set = set()          # shader library folders in use (their sub-folders hold each shader's own files)


def media_path(name: str) -> Path | None:
    """The file behind a "texture:<name>" / "video:<name>" input, or None if it isn't there.
    A shader's own folder (shaders/<its name>/) is searched, then the shared media folder."""
    if not name:
        return None
    p = Path(name)
    if p.is_absolute():
        return p if p.is_file() else None
    base = Path(name).name
    folders = {Path(f) for f in _LIB_FOLDERS} | {data_dir() / "shaders"}
    for f in sorted(folders):
        try:
            for d in f.iterdir():
                c = d / base
                if d.is_dir() and c.is_file():
                    return c
        except OSError:
            continue
    p = media_dir() / base
    return p if p.is_file() else None


def folder_of(sid: str) -> Path | None:
    """The folder holding a saved visual's own files (a MilkDrop preset's pictures, a shader's textures)."""
    for f in sorted({Path(x) for x in _LIB_FOLDERS} | {data_dir() / "shaders"}):
        try:
            for j in f.glob(f"*/{sid}.json"):
                return j.parent
        except OSError:
            continue
    return None


def valid_kind(k) -> bool:
    return isinstance(k, str) and (k in CHANNEL_KINDS or k.startswith(("texture:", "video:")))


def add_media(path) -> str:
    """Copy a texture / video clip the user picked into the media folder; returns the name to use in
    a "texture:<name>" / "video:<name>" input."""
    import hashlib
    import shutil

    src = Path(path)
    h = hashlib.sha1(src.read_bytes()[:1 << 20] + str(src.stat().st_size).encode()).hexdigest()[:8]
    name = f"{h}_{re.sub(r'[^A-Za-z0-9._-]', '_', src.name)}"
    media_dir().mkdir(parents=True, exist_ok=True)
    dst = media_dir() / name
    if not dst.exists():
        shutil.copyfile(src, dst)
    return name


def media_urls(name: str) -> list[str]:
    """Where Shadertoy keeps a texture / clip with this file name."""
    n = Path(name).name
    return [f"https://www.shadertoy.com/media/a/{n}", f"https://www.shadertoy.com/presets/{n}"]


def kind_media(kind):
    """("texture"|"video", name) for a media input kind, else None."""
    if isinstance(kind, str) and kind.startswith(("texture:", "video:")):
        t, _, n = kind.partition(":")
        return t, n
    return None


# --------------------------------------------------------------------- shader model
@dataclass
class Shader:
    id: str
    name: str
    source: str
    author: str = ""
    origin: str = "pasted"          # builtin | pasted | file | shadertoy-json | shadertoy-api
    url: str = ""
    energy: str = "mid"             # calm | mid | high  (used by the "app chooses" mode)
    warnings: list[str] = field(default_factory=list)
    added: str = ""
    # Multi-pass shaders: [{"name": "Buffer A"|...|"Image", "code": str, "inputs": {channel: kind}}]
    # kind is "buffer:A".."buffer:D", "audio", "keyboard", "noise", "texture:<file>" or "video:<file>".
    # Empty = just `source`.
    passes: list[dict] = field(default_factory=list)
    # Set on remixes (see remix.py): {"base": {"name", "source", "passes"}, "spec": {...}} so the remix can be re-tuned.
    remix: dict = field(default_factory=dict)
    kind: str = "shadertoy"         # shadertoy | milkdrop (source: the .milk preset text) | jaguar ("<bank>:<effect>")
    category: str = ""              # MilkDrop: the pack category it came from

    @property
    def is_milk(self) -> bool:
        return self.kind == "milkdrop"

    @property
    def is_jaguar(self) -> bool:
        """A Jaguar CD Virtual Light Machine effect (run in an emulated Jaguar - see jaguar.py)."""
        return self.kind == "jaguar"

    @property
    def is_engine(self) -> bool:
        """Drawn by a visualiser of its own (MilkDrop, the VLM) rather than shader code: it reacts to the
        music by itself and has no GLSL to remix or edit."""
        return self.kind in ("milkdrop", "jaguar")

    @property
    def builtin(self) -> bool:
        return self.origin == "builtin"

    def media_inputs(self) -> list[tuple[str, str, str, str]]:
        """Every texture / video input: (pass name, channel, "texture"|"video", file name)."""
        out = []
        for p in self.passes:
            for ch, kind in sorted((p.get("inputs") or {}).items()):
                m = kind_media(kind)
                if m:
                    out.append((p.get("name", "Image"), ch, m[0], m[1]))
        return out

    def missing_media(self) -> list[tuple[str, str, str, str]]:
        return [m for m in self.media_inputs() if media_path(m[3]) is None]

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}

    @classmethod
    def from_dict(cls, d: dict) -> "Shader":
        sh = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        normalize_inputs(sh.passes)
        return sh


# ------------------------------------------------------------- GLSL wrapping (shared)
VERTEX = """#version 330 core
in vec2 p;
void main(){ gl_Position = vec4(p, 0.0, 1.0); }
"""

_UNIFORMS = """uniform vec3  iResolution;
uniform float iTime;
uniform float iTimeDelta;
uniform float iFrameRate;
uniform int   iFrame;
uniform vec4  iMouse;
uniform vec4  iDate;
uniform float iSampleRate;
uniform float iChannelTime[4];
uniform vec3  iChannelResolution[4];
"""

_HEADER_TAIL = """out vec4 _lmm_fragColor;
#define texture2D texture
#define textureCube texture
#define HW_PERFORMANCE 1
#line 1
"""

_FOOTER = """
void main(){
    vec4 c = vec4(0.0, 0.0, 0.0, 1.0);
    mainImage(c, gl_FragCoord.xy);
    _lmm_fragColor = vec4(c.rgb, 1.0);
}
"""

_FOOTER_BUFFER = """
void main(){
    vec4 c = vec4(0.0, 0.0, 0.0, 1.0);
    mainImage(c, gl_FragCoord.xy);
    _lmm_fragColor = c;
}
"""

# A Volume pass fills a 3D texture: it's drawn one slice (z) at a time, the slices stacked up in a tall 2D target.
_FOOTER_VOLUME = """
uniform float _lmm_vz;
uniform float _lmm_vy;
void main(){
    vec4 c = vec4(0.0);
    mainVolume(c, vec3(gl_FragCoord.x, gl_FragCoord.y - _lmm_vy, _lmm_vz + 0.5));
    _lmm_fragColor = c;
}
"""

# A Cube pass fills a cubemap: each face is drawn in turn (OpenGL's face order and orientation).
_FOOTER_CUBE = """
uniform int _lmm_face;
uniform float _lmm_fy;
void main(){
    vec2 f = vec2(gl_FragCoord.x, gl_FragCoord.y - _lmm_fy);
    vec2 st = f / iResolution.xy * 2.0 - 1.0;
    float sc = st.x, tc = st.y;
    vec3 d;
    if (_lmm_face == 0) d = vec3(1.0, -tc, -sc);
    else if (_lmm_face == 1) d = vec3(-1.0, -tc, sc);
    else if (_lmm_face == 2) d = vec3(sc, 1.0, tc);
    else if (_lmm_face == 3) d = vec3(sc, -1.0, -tc);
    else if (_lmm_face == 4) d = vec3(sc, -tc, 1.0);
    else d = vec3(-sc, -tc, -1.0);
    vec4 c = vec4(0.0);
    mainCubemap(c, f, vec3(0.0), normalize(d));
    _lmm_fragColor = c;
}
"""

_FOOTERS = {"image": _FOOTER, "buffer": _FOOTER_BUFFER, "volume": _FOOTER_VOLUME, "cubemap": _FOOTER_CUBE}


def sampler_type(kind) -> str:
    """The GLSL sampler an input needs: cubemaps samplerCube, 3D textures sampler3D, the rest sampler2D."""
    k = str(kind or "")
    if k.startswith(("cube:", "cubetex:")):
        return "samplerCube"
    if k.startswith(("volume:", "volnoise:")):
        return "sampler3D"
    return "sampler2D"


def wrap_fragment(source: str, buffer: bool = False, common: str = "", inputs: dict | None = None,
                  kind: str | None = None, version: str = "330 core", shim: bool = False) -> str:
    """Turn Shadertoy pass code into a desktop GLSL 3.30 program. inputs: {channel: kind} (sets each iChannel's
    sampler type); kind: image | buffer | volume | cubemap."""
    from . import glsl_compat, songclock
    kind = kind or ("buffer" if buffer else "image")
    src = re.sub(r"^\s*#version[^\n]*\n?", "", source, flags=re.M)
    if common:
        src = re.sub(r"^\s*#version[^\n]*\n?", "", common, flags=re.M) + "\n" + src
    src = glsl_compat.prepare(src, shim)
    chans = "".join(f"uniform {sampler_type((inputs or {}).get(str(i)))} iChannel{i};\n" for i in range(4))
    song = songclock.declarations(src)            # (iBpm, iBeat, iSection... for the visuals that use them)
    return f"#version {version}\n" + _UNIFORMS + song + chans + _HEADER_TAIL + src + "\n" + _FOOTERS.get(kind, _FOOTER)


class ShaderError(RuntimeError):
    pass


# Ways of getting a headless OpenGL context, tried in this order. On Linux the plain route needs GLX, which some
# desktops (SteamOS' Xwayland, remote sessions) don't offer, so EGL is tried with several platforms, and finally
# Mesa's software renderer, which works anywhere (slowly). Each entry: (name, moderngl backend, environment).
def _routes():
    import sys
    r = [("default", None, {}), ("egl", "egl", {})]
    if sys.platform.startswith("linux"):
        r += [("egl-surfaceless", "egl", {"EGL_PLATFORM": "surfaceless"}),
              ("egl-gbm", "egl", {"EGL_PLATFORM": "gbm"}),
              ("x11", "x11", {}),
              ("software", "egl", {"EGL_PLATFORM": "surfaceless", "LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe"})]
    return r


def make_context():
    """A headless OpenGL context (works without a window; several fallbacks on Linux).
    Set LMM_GL_BACKEND to one of the route names in the error message to try that one first."""
    import os

    import moderngl

    routes = _routes()
    forced = os.environ.get("LMM_GL_BACKEND", "").strip().lower()
    if forced and forced not in ("auto", "default"):
        routes = [r for r in routes if r[0] == forced] + [r for r in routes if r[0] != forced]
    errors = []
    for name, backend, env in routes:
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            return moderngl.create_standalone_context(require=330, **({"backend": backend} if backend else {}))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {str(e).strip()[:160]}")
            for k, v in saved.items():                      # a route that failed leaves nothing behind
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    raise ShaderError("Could not create an OpenGL 3.3 context for rendering visuals: " + "; ".join(errors))


def compile_program(ctx, source: str, buffer: bool = False, common: str = "", inputs: dict | None = None,
                    kind: str | None = None):
    """Compile a pass. Drivers differ: if the plain way fails for a reason another way avoids (a driver that
    won't take the "core" profile word; Mesa and a shader that defines its own version of a built-in), that's
    tried too. The first error is the one reported."""
    from . import glsl_compat, gpu
    errors = []
    full = (common + "\n" if common else "") + source
    shims = (False, True) if glsl_compat.overloads_builtins(full) else (False,)
    for shim in shims:
        for version in ("330 core", "330", "410 core"):
            try:
                frag = wrap_fragment(source, buffer, common, inputs, kind, version, shim)
                vert = VERTEX.replace("330 core", version, 1)
                return gpu.of(ctx).program(vert, frag)
            except Exception as e:  # noqa: BLE001
                msg = str(e).strip()
                errors.append(msg)
                if not re.search(r"forced to be|profile token|version|not supported", msg, re.I):
                    break                       # (not a version problem: another version won't help)
        if not re.search(r"no matching (overloaded )?function|candidates are", errors[-1], re.I):
            break
    raise ShaderError(errors[0][:1500]) from None


def validate(source: str, passes: list[dict] | None = None, kind: str = "shadertoy") -> str | None:
    """None if the shader compiles (or the MilkDrop preset reads), otherwise what's wrong."""
    if kind == "milkdrop":
        return None if milkdrop.looks_like_preset(source) else "That doesn't look like a MilkDrop preset (.milk)."
    if kind == "jaguar":
        try:
            jaguar.parse(source)
            return None
        except jaguar.JaguarError as e:
            return str(e)
    if "mainImage" not in source:
        return "No mainImage function found - paste the Shadertoy 'Image' code."
    ctx = None
    try:
        ctx = make_context()
        if passes:
            common = next((p["code"] for p in passes if p.get("type") == "common"), "")
            for p in passes:
                if p.get("type") == "common":
                    continue
                prog = compile_program(ctx, p["code"], buffer=p["type"] == "buffer", common=common,
                                       inputs=p.get("inputs"), kind=p.get("type"))
                prog.release()
            return None
        prog = compile_program(ctx, source)
        prog.release()
        return None
    except ShaderError as e:
        return str(e)
    finally:
        if ctx is not None:
            ctx.release()


# ------------------------------------------------------------------------ importing
def shader_id_from_url(text: str) -> str | None:
    m = re.search(r"shadertoy\.com/(?:view|embed)/([A-Za-z0-9]{6})", text or "")
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9]{6}", (text or "").strip()):
        return text.strip()
    return None


_BUFFER_FILES = {"buffer00": "A", "buffer01": "B", "buffer02": "C", "buffer03": "D"}
_PASS_KIND = {"buffer": "buffer", "cubemap": "cube", "volume": "volume"}


def _previz_kind(fname: str) -> str | None:
    """What one of Shadertoy's stand-in pictures (/media/previz/...) means: another pass, or the keyboard."""
    n = fname.lower().rsplit(".", 1)[0]
    if n in _BUFFER_FILES:
        return f"buffer:{_BUFFER_FILES[n]}"
    m = re.fullmatch(r"(cubemap|volume)0([0-3])", n)
    if m:
        return f"{'cube' if m.group(1) == 'cubemap' else 'volume'}:{'ABCD'[int(m.group(2))]}"
    if n == "keyboard":
        return "keyboard"
    if n == "webcam":
        return "noise"
    return None


def normalize_inputs(passes: list[dict]) -> list[dict]:
    """Fix inputs saved by earlier versions, which took the editor's stand-in pictures (buffer00.png...) for
    real textures and asked for them as missing files."""
    for p in passes or []:
        ins = p.get("inputs")
        if not ins:
            continue
        for ch, k in list(ins.items()):
            if isinstance(k, str) and k.startswith("texture:"):
                fixed = _previz_kind(k[8:])
                if fixed:
                    ins[ch] = fixed
    return passes





def shadertoy_entries(text: str) -> list[dict]:
    """The shaders in a piece of Shadertoy JSON: one shader (the site's API answer, or the editor / browser
    extension's export), or a list of them (a whole profile exported as one file)."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    items = data if isinstance(data, list) else data.get("Shaders", [data]) if isinstance(data, dict) else []
    out = []
    for d in items:
        if isinstance(d, dict) and "Shader" in d:
            d = d["Shader"]
        if isinstance(d, dict) and isinstance(d.get("renderpass"), list):
            out.append(d)
    return out


def parse_shadertoy_json(text: str):
    """Return (name, author, code, warnings, passes) from Shadertoy JSON (API or editor export).
    `passes` is [] for plain single-pass shaders."""
    data = json.loads(text)
    if isinstance(data, list):
        data = data[0]
    if "Shader" in data:
        data = data["Shader"]
    if "error" in data:
        raise ValueError(f"Shadertoy said: {data['error']}")
    info = data.get("info", {})
    rps = data.get("renderpass", [])
    image = next((p for p in rps if p.get("type") == "image"), None)
    if image is None:
        raise ValueError("That JSON has no Image pass (sound / cubemap-only shaders can't be used).")
    warnings_pre: list[str] = []
    if any(p.get("type") == "sound" for p in rps):
        warnings_pre.append("This shader makes its own sound. That sound is muted and not used; "
                            "the video uses your mix's audio.")
    common = "\n".join(p.get("code", "") for p in rps if p.get("type") == "common")
    warnings: list[str] = list(warnings_pre)
    out_ids = {}                                   # output id -> what reads it ("buffer:A", "cube:A", "volume:A")
    for p in rps:
        t = p.get("type")
        if t in ("buffer", "cubemap", "volume"):
            letter = (p.get("name", "")[-1:] or "A").upper()
            for o in p.get("outputs", []):
                out_ids[str(o.get("id"))] = f"{_PASS_KIND[t]}:{letter}"
    unsupported: set[str] = set()

    def kind_of(inp):
        ct = inp.get("ctype") or inp.get("type")
        fp = str(inp.get("filepath") or inp.get("src") or "").replace("\\", "/")
        fname = fp.rsplit("/", 1)[-1]
        if str(inp.get("id")) in out_ids:          # another pass (in the editor's own export they say "texture")
            return out_ids[str(inp.get("id"))]
        k = _previz_kind(fname) if "/previz/" in fp or ct in ("buffer", "keyboard") else None
        if k:
            return k
        if ct == "buffer":
            return "buffer:A"
        if ct in ("music", "musicstream", "mic"):
            return "audio"
        if ct == "keyboard":
            return "keyboard"
        if ct == "volume":                          # Shadertoy's two 3D noise textures
            return "volnoise:grey" if "27012b4e" in fname else "volnoise:rgba"
        if ct == "cubemap":
            return f"cubetex:{fname}" if fname else "cubetex:"
        if ct in ("texture", "video"):
            if fname and fname.lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp",
                                                 ".mp4", ".webm", ".ogv", ".mov", ".mkv", ".avi")):
                return f"{'video' if ct == 'video' else 'texture'}:{fname}"
            if ct == "video":
                unsupported.add(ct)
            return "noise"
        if ct == "webcam":
            unsupported.add(ct)
        return "noise"

    def samplers_of(p):
        out = {}
        for i in p.get("inputs", []):
            smp = i.get("sampler") or {}
            out[str(i.get("channel", 0))] = {"filter": str(smp.get("filter", "")), "wrap": str(smp.get("wrap", "")),
                                             "vflip": str(smp.get("vflip", "true")).lower() != "false"}
        return out

    passes = []
    if any(p.get("type") in ("buffer", "cubemap", "volume") for p in rps):
        order = {"Volume A": -2, "Cube A": -1, "Buffer A": 0, "Buffer B": 1, "Buffer C": 2, "Buffer D": 3}
        for p in sorted([p for p in rps if p.get("type") in ("buffer", "cubemap", "volume", "image")],
                        key=lambda p: order.get(p.get("name"), 9)):
            passes.append({"name": p.get("name", "Image"), "type": p["type"], "code": p.get("code", ""),
                           "inputs": {str(i.get("channel", 0)): kind_of(i) for i in p.get("inputs", [])},
                           "samplers": samplers_of(p)})
        if common.strip():
            passes.insert(0, {"name": "Common", "type": "common", "code": common, "inputs": {}})
    else:
        ins = {str(i.get("channel", 0)): kind_of(i) for i in image.get("inputs", [])}
        if ins:       # keep which channel feeds what (e.g. the music on iChannel1) instead of guessing
            if common.strip():
                passes.append({"name": "Common", "type": "common", "code": common, "inputs": {}})
            passes.append({"name": "Image", "type": "image", "code": image.get("code", ""), "inputs": ins,
                           "samplers": samplers_of(image)})
    if unsupported:
        warnings.append("Uses inputs (" + ", ".join(sorted(unsupported))
                        + ") that aren't available offline; they're replaced with noise.")
    code = (common + "\n" if common else "") + image.get("code", "")
    return info.get("name", "Imported shader"), info.get("username", ""), code, warnings, passes


def shader_to_json(sh: "Shader") -> str:
    """Shadertoy-style JSON of a shader, so it can be backed up or shared and imported again."""
    info = {"name": sh.name, "username": sh.author, "description": "exported from Lazy Mixtape Maker"}
    if not sh.passes:
        rps = [{"type": "image", "name": "Image", "code": sh.source, "inputs": [], "outputs": []}]
    else:
        rps = []
        for p in sh.passes:
            ins = []
            for ch, kind in p.get("inputs", {}).items():
                ent = {"channel": int(ch)}
                if kind.startswith("buffer:"):
                    ent.update(ctype="buffer", id="buf" + kind.split(":")[1])
                elif kind == "audio":
                    ent.update(ctype="music", id="audio")
                elif kind == "keyboard":
                    ent.update(ctype="keyboard", id="kb")
                elif kind_media(kind):
                    t, n = kind_media(kind)
                    ent.update(ctype=t, id=n, filepath="/media/a/" + n)
                else:
                    ent.update(ctype="texture", id="noise")
                ins.append(ent)
            outs = []
            if p.get("type") == "buffer":
                outs = [{"id": "buf" + p["name"][-1].upper(), "channel": 0}]
            rps.append({"type": p["type"], "name": p["name"], "code": p["code"], "inputs": ins, "outputs": outs})
    return json.dumps({"Shader": {"info": info, "renderpass": rps}}, indent=1)


def _http(req, timeout):
    import urllib.request
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch_from_shadertoy(url_or_id: str, api_key: str = "", timeout: float = 20.0):
    """Download a shader by its link, with or without an API key.

    Without a key it asks shadertoy.com the same way the site's own page does (a form POST that returns the
    shader's JSON, including every pass). With a key it uses the official API. Returns
    (name, author, code, warnings, url, passes)."""
    import urllib.parse
    import urllib.request

    sid = shader_id_from_url(url_or_id)
    if not sid:
        raise ValueError("That doesn't look like a Shadertoy link (https://www.shadertoy.com/view/XXXXXX).")
    view = f"https://www.shadertoy.com/view/{sid}"
    ua = "Mozilla/5.0 (compatible; LazyMixtapeMaker)"
    text, errors = "", []
    if api_key:
        try:
            text = _http(urllib.request.Request(f"https://www.shadertoy.com/api/v1/shaders/{sid}?key={api_key}",
                                                headers={"User-Agent": ua}), timeout)
        except Exception as e:  # noqa: BLE001
            errors.append(f"API: {e}")
    if not text:
        body = urllib.parse.urlencode({"s": json.dumps({"shaders": [sid]}), "nt": "1", "nl": "1", "np": "1"}).encode()
        try:
            text = _http(urllib.request.Request("https://www.shadertoy.com/shadertoy", data=body, method="POST",
                                                headers={"User-Agent": ua, "Referer": view,
                                                         "Origin": "https://www.shadertoy.com",
                                                         "Content-Type": "application/x-www-form-urlencoded"}), timeout)
        except Exception as e:  # noqa: BLE001
            errors.append(f"website: {e}")
    if not text:
        raise ValueError("Couldn't download that shader (" + "; ".join(errors) + "). Check your internet connection, "
                         "or paste the code with the Paste / Multi-pass tabs instead.")
    try:
        name, author, code, warnings, passes = parse_shadertoy_json(text)
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise ValueError(f"Shadertoy didn't send a usable shader for that link ({e}). The shader may be private "
                         "or not shared with the API. Paste its code instead.") from None
    return name, author, code, warnings, view, passes


CHANNEL_KINDS = ("noise", "audio", "keyboard", "buffer:A", "buffer:B", "buffer:C", "buffer:D")


def build_passes(common: str = "", buffers: dict | None = None, image: tuple[str, dict] | None = None):
    """Assemble a multi-pass shader from what the user pasted for each Shadertoy tab.

    buffers: {"A": (code, {channel: kind}), ...}; image: (code, {channel: kind}).
    Returns (source, passes) as stored in a Shader."""
    if image is None or not image[0].strip():
        raise ValueError("The Image tab is empty - every shader needs an Image pass.")
    passes = []
    if common.strip():
        passes.append({"name": "Common", "type": "common", "code": common, "inputs": {}})
    for letter in "ABCD":
        code, ins = (buffers or {}).get(letter, ("", {}))
        if code.strip():
            passes.append({"name": f"Buffer {letter}", "type": "buffer", "code": code,
                           "inputs": {str(c): k for c, k in ins.items() if valid_kind(k)}})
    img_ins = {str(c): k for c, k in image[1].items() if valid_kind(k)}
    passes.append({"name": "Image", "type": "image", "code": image[0], "inputs": img_ins})
    if len(passes) == 1 and not img_ins:
        passes = []           # a bare Image pass with no inputs chosen: store it as a plain shader
    source = (common + "\n" if common.strip() else "") + image[0]
    return source, passes


# ----------------------------------------------------------------------- the library
class ShaderLibrary:
    """Built-in shaders plus the user's saved ones (stored in the app data folder)."""

    def __init__(self, folder: str | Path | None = None):
        if folder:
            self.folder = Path(folder)
        else:
            self.folder = data_dir() / "shaders"
            old = data_dir() / "visuals"          # earlier versions kept them here: move them over once
            if old.is_dir() and not self.folder.exists():
                try:
                    old.rename(self.folder)
                except OSError:
                    import shutil
                    try:
                        shutil.copytree(old, self.folder)
                    except OSError:
                        pass
        self._user: dict[str, Shader] = {}
        self._where: dict[str, Path] = {}
        self._changes = 0
        self._all: tuple | None = None
        _LIB_FOLDERS.add(self.folder)
        self.reload()

    @property
    def rev(self) -> tuple:
        """Different whenever the library is (a visual added, changed, removed or brought back)."""
        return (self._changes, frozenset(self.removed_builtins()), milkdrop.available(), jaguar.available())

    # -- reading
    def reload(self) -> None:
        self._changes += 1
        self._user, self._where = {}, {}
        if self.folder.is_dir():
            # shaders/<id>.json, and shaders/<Shader name>/<id>.json for shaders that come with their own files
            for f in sorted([*self.folder.glob("*.json"), *self.folder.glob("*/*.json")]):
                try:
                    sh = Shader.from_dict(json.loads(f.read_text(encoding="utf-8")))
                    self._user[sh.id] = sh
                    self._where[sh.id] = f
                except Exception:  # noqa: BLE001 - one bad file must not hide the rest
                    continue

    def all(self, include_removed: bool = False) -> list[Shader]:
        """Every visual: the built-in ones (less those you've removed) and yours."""
        rev = self.rev
        if self._all is None or self._all[0] != rev:
            _n, gone, has_milk, has_vlm = rev
            built = list(BUILTIN.values()) + (list(milk_builtins().values()) if has_milk else []) \
                + (list(vlm_builtins().values()) if has_vlm else [])
            mine = sorted(self._user.values(), key=lambda s: s.added)
            self._all = (rev, [s for s in built if s.id not in gone] + mine, built + mine)
        return list(self._all[2 if include_removed else 1])

    # -- built-in visuals you don't want: hidden from the library and never picked (mixes that use one keep it)
    @staticmethod
    def removed_builtins() -> set:
        from . import prefs
        return set(prefs.get("removed_builtins") or [])

    def remove_builtins(self, ids) -> int:
        from . import prefs
        gone = self.removed_builtins()
        new = {i for i in ids if self.get(i) is not None and self.get(i).builtin} - gone
        prefs.set("removed_builtins", sorted(gone | new))
        return len(new)

    def restore_builtins(self, ids=None) -> int:
        """Bring removed built-in visuals back (all of them when ids is None)."""
        from . import prefs
        gone = self.removed_builtins()
        back = gone if ids is None else gone & set(ids)
        prefs.set("removed_builtins", sorted(gone - back))
        return len(back)

    def get(self, sid: str) -> Shader | None:
        if sid and sid.startswith("milk:"):
            return milk_builtins().get(sid) or milk_earlier().get(sid)
        if sid and sid.startswith("vlm:"):
            return vlm_builtins().get(sid)
        return BUILTIN.get(sid) or self._user.get(sid)

    # -- writing
    def add(self, name: str, source: str, *, author: str = "", origin: str = "pasted", url: str = "",
            warnings: list[str] | None = None, energy: str = "mid", check: bool = True,
            passes: list[dict] | None = None, remix: dict | None = None, kind: str = "shadertoy",
            category: str = "") -> Shader:
        if check:
            err = validate(source, passes, kind)
            if err:
                raise ShaderError(err)
        for ex in self._user.values():  # same code twice -> reuse (the newest explicit name wins)
            if ex.kind == kind and ex.source.strip() == source.strip() and ex.passes == (passes or []):
                nm = (name or "").strip()[:80]
                if nm and nm != "Imported shader" and nm != ex.name:
                    ex.name = nm
                    self._save(ex)
                return ex
        sh = Shader(id=uuid.uuid4().hex[:10], name=(name or "Imported shader").strip()[:80], source=source,
                    author=author, origin=origin, url=url, energy=energy, warnings=warnings or [],
                    added=time.strftime("%Y-%m-%dT%H:%M:%S"), passes=passes or [], remix=remix or {}, kind=kind,
                    category=category)
        self._save(sh)
        return sh

    def _save(self, sh: Shader) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        cur = self._where.get(sh.id)
        needs = [m for m in sh.media_inputs() if not Path(m[3]).is_absolute()]
        if needs or (cur is not None and cur.parent != self.folder):
            folder = cur.parent if cur is not None and cur.parent != self.folder else self._new_folder(sh)
            folder.mkdir(parents=True, exist_ok=True)
            for _p, _c, _t, name in needs:          # keep a copy of every file the shader uses next to it
                src = media_path(name)
                dst = folder / Path(name).name
                if src is not None and not dst.exists():
                    shutil.copyfile(src, dst)
        else:
            folder = self.folder
        target = folder / f"{sh.id}.json"
        target.write_text(json.dumps(sh.to_dict(), indent=1), encoding="utf-8")
        if cur is not None and cur != target and cur.exists():
            cur.unlink()
        self._where[sh.id] = target
        self._user[sh.id] = sh
        self._changes += 1

    def _new_folder(self, sh: Shader) -> Path:
        name = (re.sub(r"[^A-Za-z0-9._ -]+", "", sh.name).strip(" .") or "Shader")[:60]
        taken = {f.parent.name.lower() for k, f in self._where.items() if k != sh.id and f.parent != self.folder}
        other = self.folder / name
        clash = other.is_dir() and not (other / f"{sh.id}.json").exists() and any(other.glob("*.json"))
        if name.lower() in taken or clash:
            name = f"{name[:50]} ({sh.id[:4]})"
        return self.folder / name

    def shader_folder(self, sid: str) -> Path | None:
        """The folder holding a shader's own files (None for shaders that don't need any)."""
        f = self._where.get(sid)
        return f.parent if f is not None and f.parent != self.folder else None

    def add_from_text(self, text: str, name: str = "") -> Shader:
        """Accepts raw Shadertoy code, Shadertoy JSON or MilkDrop preset text."""
        t = text.strip()
        if not t:
            raise ValueError("Nothing to import.")
        if milkdrop.looks_like_preset(t):
            return self.add_milk(t + "\n", name=name)
        if t[0] in "{[":
            n, author, code, warns, passes = parse_shadertoy_json(t)
            sh = self.add(name or n, code, author=author, origin="shadertoy-json", warnings=warns, passes=passes)
            if sh.missing_media():
                try:
                    self.fetch_missing_media(sh.id)
                except Exception:  # noqa: BLE001
                    pass
            return sh
        return self.add(name or "Imported shader", t, origin="pasted")

    def add_from_file(self, path) -> Shader:
        p = Path(path)
        if p.suffix.lower() == ".zip" or (p.suffix.lower() == ".json" and len(shadertoy_entries(
                p.read_text(encoding="utf-8", errors="replace"))) > 1):
            added, problems = self.import_files([p])
            if not added:
                raise ShaderError("\n".join(problems) or "There was no visual in that file.")
            return added[0]
        text = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix.lower() == ".milk" or milkdrop.looks_like_preset(text):
            return self.add_milk(p)
        sh = self.add_from_text(text, name=p.stem)
        return sh

    def import_files(self, paths) -> tuple[list[Shader], list[str]]:
        """Add every visual in these files: ZIPs downloaded from Shadertoy (the Shadertoy browser extension's
        "Export ZIP": the shader's JSON and a readme), Shadertoy JSON (one shader, or a whole profile exported as
        one file), .milk presets, and shader code (.glsl / .frag / .txt). A ZIP can hold any number of these, with
        the textures and clips they use: those are kept with the shader. Returns (added, problems)."""
        added: list[Shader] = []
        problems: list[str] = []
        for path in paths:
            p = Path(path)
            try:
                if p.suffix.lower() == ".zip":
                    got, probs = self._import_zip(p)
                    added += got
                    problems += probs
                    if not got and not probs:
                        problems.append(f"{p.name}: there's no shader in it (no Shadertoy .json, .milk or .glsl file).")
                else:
                    got, probs = self._import_one(p.name, p.read_bytes(), {})
                    added += got
                    problems += probs
            except (OSError, ValueError, ShaderError) as e:
                problems.append(f"{p.name}: {e}")
        seen, out = set(), []
        for sh in added:                       # (the same shader twice is kept once)
            if sh.id not in seen:
                seen.add(sh.id)
                out.append(sh)
        return out, problems

    _ZIP_LIMIT = 512 << 20                     # don't unpack more than this from one ZIP

    def _import_zip(self, p: Path):
        import zipfile
        try:
            z = zipfile.ZipFile(p)
        except zipfile.BadZipFile:
            raise ValueError("that isn't a ZIP file the app can open") from None
        media_ext = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tga", ".dds",
                     ".mp4", ".webm", ".ogv", ".mov", ".mkv", ".avi")
        code_ext = (".json", ".milk", ".glsl", ".frag", ".fs", ".txt")
        with z:
            infos = [i for i in z.infolist() if not i.is_dir() and "__MACOSX" not in i.filename
                     and not Path(i.filename).name.startswith(".")]
            if sum(i.file_size for i in infos) > self._ZIP_LIMIT:
                raise ValueError("it's too big to be a shader download (over 512 MB unpacked)")
            media = {Path(i.filename).name: z.read(i) for i in infos if i.filename.lower().endswith(media_ext)}
            shaders = [i for i in infos if i.filename.lower().endswith(code_ext)
                       and Path(i.filename).name.lower() not in ("readme.txt", "license.txt", "licence.txt")]
            added, problems = [], []
            for i in shaders:
                name = Path(i.filename).name
                try:
                    got, probs = self._import_one(name, z.read(i), media, zip_name=p.stem)
                except (ValueError, ShaderError) as e:
                    if name.lower().endswith(".txt"):
                        continue                    # (a .txt that isn't shader code is just a note)
                    got, probs = [], [f"{p.name} › {name}: {e}"]
                added += got
                problems += [f"{p.name} › {x}" for x in probs]
            return added, problems

    def _import_one(self, name: str, data: bytes, media: dict[str, bytes], zip_name: str = ""):
        """The visuals in one file's contents. media: files that came with it, by name."""
        low = name.lower()
        text = data.decode("utf-8", errors="replace")
        stem = Path(name).stem
        if low.endswith(".milk") or milkdrop.looks_like_preset(text):
            sh = self.add_milk(text if text.endswith("\n") else text + "\n", name=stem)
            want = milkdrop.referenced_textures(text)
            self._attach_files(sh, {n: b for n, b in media.items()
                                    if n.lower().endswith(milkdrop.TEX_EXT) and Path(n).stem.lower() in want})
            return [sh], []
        t = text.strip().lstrip("\ufeff")
        if not t or t[0] not in "{[":
            if not low.endswith((".glsl", ".frag", ".fs", ".txt")):
                raise ValueError("not a shader")
            if "mainImage" not in t:
                raise ValueError("there's no mainImage() in it, so it isn't Shadertoy code")
            return [self.add(zip_name if zip_name and stem.lower() in ("image", "shader", "main") else stem, t,
                             origin="file")], []
        entries = shadertoy_entries(t)
        if not entries:
            raise ValueError("that JSON isn't a Shadertoy shader")
        added, problems = [], []
        for e in entries:
            sid = str((e.get("info") or {}).get("id", ""))
            title = (e.get("info") or {}).get("name") or ""
            try:
                n, author, code, warns, passes = parse_shadertoy_json(json.dumps(e))
                url = f"https://www.shadertoy.com/view/{sid}" if re.fullmatch(r"[A-Za-z0-9]{6}", sid) else ""
                sh = self.add(n if n != "Imported shader" else (zip_name or stem), code, author=author,
                              origin="shadertoy-zip" if zip_name else "shadertoy-json", url=url, warnings=warns,
                              passes=passes)
                if url and not sh.url:
                    sh.url = url
                    self._save(sh)
            except (ValueError, ShaderError) as ex:
                problems.append(f"\"{title}\" ({name}): {ex}" if title else f"{name}: {ex}")
                continue
            need = {Path(m[3]).name for m in sh.media_inputs()}
            self._attach_files(sh, {k: v for k, v in media.items() if k in need})
            if sh.missing_media():
                try:
                    self.fetch_missing_media(sh.id)
                except Exception:  # noqa: BLE001
                    pass
            added.append(sh)
        return added, problems

    def add_milk(self, path_or_text, name: str = "", energy: str | None = None) -> Shader:
        """A MilkDrop preset, from a .milk file (the pictures it uses that sit beside it come too) or its text."""
        p = None
        if isinstance(path_or_text, milkdrop.InPack):
            p = path_or_text
            text = p.read_text(encoding="utf-8", errors="replace")
        elif isinstance(path_or_text, Path) or (isinstance(path_or_text, str) and "\n" not in path_or_text
                                              and path_or_text.lower().endswith(".milk")):
            p = Path(path_or_text)
            text = p.read_text(encoding="utf-8", errors="replace")
        else:
            text = str(path_or_text)
        if not milkdrop.looks_like_preset(text):
            raise ShaderError("That doesn't look like a MilkDrop preset (.milk).")
        cat = milkdrop.category_of(p) if p else ""
        sh = self.add(name or (milkdrop.preset_name(p) if p else "MilkDrop preset"), text,
                      origin="file" if p else "pasted", energy=energy or milkdrop.energy_for(cat), check=False,
                      kind="milkdrop", category=cat)
        if isinstance(p, Path):               # its own textures, when they're beside it
            want = milkdrop.referenced_textures(text)
            files = [f for f in p.parent.iterdir() if f.is_file() and f.suffix.lower() in milkdrop.TEX_EXT
                     and f.stem.lower() in want] if want else []
            self._attach_files(sh, {f.name: f.read_bytes() for f in files})
        elif p is not None:
            self._attach_files(sh, {n: f.read_bytes() for n, f in p.pictures(text).items()})
        return sh

    def milk_files(self, sh: Shader) -> dict[str, Path]:
        """The picture files a user's MilkDrop preset keeps in its own folder (they travel with sessions and backups)."""
        f = self._where.get(sh.id)
        if not sh.is_milk or f is None or f.parent == self.folder:
            return {}
        return {x.name: x for x in f.parent.iterdir() if x.is_file() and x.suffix.lower() in milkdrop.TEX_EXT}

    def _attach_files(self, sh: Shader, files: dict[str, bytes]) -> None:
        """Keep these files beside the visual (giving it a folder of its own when it hasn't one)."""
        if not files or sh.id not in self._where:
            return
        cur = self._where[sh.id]
        folder = cur.parent if cur.parent != self.folder else self._new_folder(sh)
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            dst = folder / Path(name).name
            if not dst.exists():
                dst.write_bytes(data)
        target = folder / f"{sh.id}.json"
        target.write_text(json.dumps(sh.to_dict(), indent=1), encoding="utf-8")
        if cur.exists() and cur != target:
            cur.unlink()
        self._where[sh.id] = target

    def add_from_shadertoy(self, url_or_id: str, api_key: str = "") -> Shader:
        name, author, code, warns, url, passes = fetch_from_shadertoy(url_or_id, api_key)
        sh = self.add(name, code, author=author, origin="shadertoy-api", url=url, warnings=warns, passes=passes)
        try:
            self.fetch_missing_media(sh.id)
        except Exception:  # noqa: BLE001
            pass
        return sh

    def add_from_passes(self, name: str, common: str = "", buffers: dict | None = None,
                        image: tuple[str, dict] | None = None) -> Shader:
        """A multi-pass shader from the code of each Shadertoy tab (Common, Buffer A-D, Image)."""
        source, passes = build_passes(common, buffers, image)
        return self.add(name or "Imported shader", source, origin="pasted", passes=passes)

    # -- remixes (see remix.py)
    def remix_base(self, sh: Shader) -> dict:
        """The un-remixed code a remix of `sh` starts from (for a remix: the code it was made from)."""
        if sh.remix.get("base"):
            return sh.remix["base"]
        return {"name": sh.name, "source": sh.source, "passes": [dict(p) for p in sh.passes], "energy": sh.energy}

    def add_remix(self, base: Shader, spec: dict, name: str = "") -> Shader:
        """Save a new visual: `base` made to react to the music according to `spec`."""
        from . import remix as rmx

        b = self.remix_base(base)
        spec = rmx.normalize_spec(spec)
        source, passes = rmx.apply(b["source"], b["passes"], spec)
        nm = (name or f"{b['name']} (remix)").strip()
        return self.add(nm, source, author=base.author, origin="remix", url=base.url if not base.builtin else "",
                        energy="high" if len([1 for m in spec["mods"].values() if m["on"]]) > 3 else "mid",
                        passes=passes, remix={"base": b, "spec": spec})

    def update_remix(self, sid: str, spec: dict, name: str | None = None) -> Shader:
        from . import remix as rmx

        sh = self._user.get(sid)
        if sh is None or not sh.remix.get("base"):
            raise ValueError("That visual isn't a remix.")
        b = sh.remix["base"]
        spec = rmx.normalize_spec(spec)
        source, passes = rmx.apply(b["source"], b["passes"], spec)
        err = validate(source, passes)
        if err:
            raise ShaderError(err)
        sh.source, sh.passes, sh.remix = source, passes, {"base": b, "spec": spec}
        if name and name.strip():
            sh.name = name.strip()[:80]
        self._save(sh)
        return sh

    def rename(self, sid: str, name: str) -> None:
        sh = self._user[sid]
        sh.name = name.strip() or sh.name
        self._save(sh)

    def set_energy(self, sid: str, energy: str) -> None:
        sh = self._user[sid]
        sh.energy = energy
        self._save(sh)

    def update_code(self, sid: str, source: str, passes: list[dict] | None = None) -> Shader:
        """Replace the code (and, for multi-pass shaders, every pass and its inputs) of a saved shader.
        The new code must compile; the old version is kept if it doesn't."""
        sh = self._user.get(sid)
        if sh is None:
            raise ValueError("Built-in visuals can't be edited.")
        if sh.is_milk:
            err = validate(source, None, "milkdrop")
            if err:
                raise ShaderError(err)
            sh.source = source
            self._save(sh)
            return sh
        passes = [dict(p) for p in (passes or [])]
        if passes:
            img = next((p for p in reversed(passes) if p.get("type") == "image"), None)
            if img is None or not img.get("code", "").strip():
                raise ValueError("The Image pass is empty - every shader needs one.")
            common = next((p["code"] for p in passes if p.get("type") == "common"), "")
            source = (common + "\n" if common.strip() else "") + img["code"]
        err = validate(source, passes)
        if err:
            raise ShaderError(err)
        sh.source, sh.passes = source, passes
        sh.remix = {}                       # hand-edited code: it no longer matches the remix settings
        self._save(sh)
        return sh

    def fetch_missing_media(self, sid: str, timeout: float = 12.0) -> list[str]:
        """Try to download the textures / clips a Shadertoy shader needs into the shader's own folder
        (shaders/<name>/). Returns the names still missing; if any are, the folder gets a how-to note."""
        import urllib.error
        import urllib.request

        sh = self.get(sid)
        if sh is None or sh.builtin:
            return []
        left = []
        offline = False
        for _p, _c, _t, name in sh.missing_media():
            if name in left:
                continue
            ok = False
            if not offline:
                for url in media_urls(name):
                    try:
                        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; LazyMixtapeMaker)"})
                        with urllib.request.urlopen(req, timeout=timeout) as r:
                            data = r.read(60 << 20)
                        if len(data) < 100 or data[:1] == b"<":          # an error page, not a picture / clip
                            raise OSError("not a media file")
                        folder = self._folder_for_files(sh)
                        (folder / Path(name).name).write_bytes(data)
                        ok = True
                        break
                    except urllib.error.HTTPError:
                        continue                                         # this address doesn't have it; try the next
                    except urllib.error.URLError:
                        offline = True                                   # no connection: don't wait for every file
                        break
                    except Exception:  # noqa: BLE001
                        continue
            if not ok:
                left.append(name)
        self.write_media_note(sid)
        return left

    def _folder_for_files(self, sh: Shader) -> Path:
        if sh.id in self._user and self.shader_folder(sh.id) is None:
            self._save(sh)                                               # moves it into its own folder
        f = self.shader_folder(sh.id)
        if f is None:
            f = self._new_folder(sh)
        f.mkdir(parents=True, exist_ok=True)
        return f

    def media_instructions(self, sid: str) -> str:
        """Plain-language steps for getting the files a shader still needs ("" when it has everything)."""
        sh = self.get(sid)
        miss = sh.missing_media() if sh else []
        if not miss:
            return ""
        seen, lines = set(), []
        for _p, _c, t, name in miss:
            if name in seen:
                continue
            seen.add(name)
            lines.append(f"  - {t} \"{name}\"  ->  {media_urls(name)[0]}")
        folder = self.shader_folder(sid) or self._new_folder(sh)
        return (f"\u201c{sh.name}\u201d needs {len(seen)} file{'s' if len(seen) != 1 else ''} that couldn't be downloaded "
                f"automatically (no internet, or Shadertoy didn't allow it):\n" + "\n".join(lines) + "\n\n"
                "How to add them:\n"
                "  1. On a computer with internet, open each link above in your web browser and save the file. "
                "Keep the file name exactly as shown.\n"
                f"  2. Put the file(s) in this folder:\n     {folder}\n"
                "  3. Reopen the shader (or click \u201cCheck again\u201d) and it will use them.\n"
                "If a link doesn't work, open the shader on shadertoy.com and save the picture / clip from its input "
                "box, or pick any picture or video of your own with View/Edit Code and the \u2026 button next to the channel.")

    NOTE_NAME = "HOW-TO-ADD-MISSING-FILES.txt"

    def write_media_note(self, sid: str) -> None:
        """Leave the instructions in the shader's folder while files are missing; remove them once it is complete."""
        sh = self.get(sid)
        if sh is None or sh.builtin:
            return
        txt = self.media_instructions(sid)
        f = self.shader_folder(sid)
        if txt:
            f = self._folder_for_files(sh)
            (f / self.NOTE_NAME).write_text(txt + "\n", encoding="utf-8")
        elif f is not None and (f / self.NOTE_NAME).exists():
            (f / self.NOTE_NAME).unlink()

    # -- backup of everything the user added
    def backup(self, path) -> int:
        import base64

        shaders, media = [], {}
        for sh in self._user.values():
            shaders.append(sh.to_dict())
            for _p, _c, _t, name in sh.media_inputs():
                f = media_path(name)
                if f and name not in media:
                    media[name] = base64.b64encode(f.read_bytes()).decode()
            mf = self.milk_files(sh)
            if mf:
                shaders[-1]["_milk_files"] = {n: base64.b64encode(f.read_bytes()).decode() for n, f in mf.items()}
        Path(path).write_text(json.dumps({"lmm_shader_backup": 1, "shaders": shaders, "media": media}), encoding="utf-8")
        return len(shaders)

    def restore(self, path) -> tuple[int, int]:
        """Add the shaders from a backup file. Returns (added, already_there)."""
        import base64

        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(d, dict) or "shaders" not in d:
            raise ValueError("That isn't a Lazy Mixtape Maker shader backup.")
        for name, b in (d.get("media") or {}).items():
            f = media_dir() / Path(name).name
            if not f.exists():
                media_dir().mkdir(parents=True, exist_ok=True)
                f.write_bytes(base64.b64decode(b))
        added = have = 0
        for sd in d["shaders"]:
            try:
                sh = Shader.from_dict(sd)
            except Exception:  # noqa: BLE001
                continue
            if sh.id in BUILTIN or sh.id.startswith("milk:") or sh.id in self._user or any(
                    e.kind == sh.kind and e.source.strip() == sh.source.strip()
                    and e.passes == sh.passes
                    for e in self._user.values()):
                have += 1
                continue
            self._save(sh)
            self._attach_files(sh, {n: base64.b64decode(b) for n, b in (sd.get("_milk_files") or {}).items()})
            added += 1
        return added, have

    def remove(self, sid: str) -> None:
        if sid in BUILTIN or sid.startswith(("milk:", "vlm:")):
            self.remove_builtins([sid])                  # (a built-in one is only hidden: it can come back)
            return
        self._user.pop(sid, None)
        self._changes += 1
        f = self._where.pop(sid, None)
        if f is not None and f.exists():
            f.unlink()
            if f.parent != self.folder and not any(f.parent.glob("*.json")):
                shutil.rmtree(f.parent, ignore_errors=True)       # the shader's own folder goes with it

    # -- sharing: sessions carry the code of the shaders they use
    def export_used(self, ids) -> dict[str, dict]:
        out = {}
        for sid in ids:
            sh = self._user.get(sid)
            if sh:
                out[sid] = sh.to_dict()
                med = {}
                import base64
                for _p, _c, _t, name in sh.media_inputs():
                    f = media_path(name)
                    if f and f.stat().st_size < (20 << 20):
                        med[name] = base64.b64encode(f.read_bytes()).decode()
                if med:
                    out[sid]["_media"] = med
                mf = self.milk_files(sh)
                if mf:
                    out[sid]["_milk_files"] = {n: base64.b64encode(f.read_bytes()).decode() for n, f in mf.items()
                                               if f.stat().st_size < (20 << 20)}
        return out

    def import_embedded(self, embedded: dict[str, dict]) -> None:
        """Add shaders that came inside a session file (keeping their ids so the
        session's assignments still line up). Existing ids are left alone."""
        for sid, d in (embedded or {}).items():
            if sid in BUILTIN or sid.startswith("milk:") or sid in self._user:
                continue
            try:
                import base64
                for name, b in (d.get("_media") or {}).items():
                    f = media_dir() / Path(name).name
                    if not f.exists():
                        media_dir().mkdir(parents=True, exist_ok=True)
                        f.write_bytes(base64.b64decode(b))
                sh = Shader.from_dict({**d, "id": sid})
                self._save(sh)
                self._attach_files(sh, {n: base64.b64decode(b) for n, b in (d.get("_milk_files") or {}).items()})
            except Exception:  # noqa: BLE001
                continue


# -------------------------------------------------------------------- built-in shaders
def _b(sid, name, energy, source):
    return Shader(id=sid, name=name, source=source.strip() + "\n", author="Lazy Mixtape Maker",
                  origin="builtin", energy=energy)


_PLASMA = """
void mainImage(out vec4 O, in vec2 F){
    vec2 uv = (F - 0.5*iResolution.xy) / iResolution.y;
    float t = iTime * 0.4;
    float v = sin(uv.x*6.0 + t) + sin((uv.y*5.0 + t)*1.3) + sin((uv.x+uv.y)*5.0 + t*1.7);
    float r = length(uv*3.0 + vec2(sin(t), cos(t*0.7)));
    v += sin(r*4.0 - t*2.0);
    vec3 col = 0.5 + 0.5*cos(6.2831*(v*0.18 + vec3(0.0, 0.33, 0.67)) + t*0.5);
    col *= 0.7 + 0.3*smoothstep(1.3, 0.2, length(uv));
    O = vec4(col, 1.0);
}
"""

_TUNNEL = """
void mainImage(out vec4 O, in vec2 F){
    vec2 p = (F - 0.5*iResolution.xy) / iResolution.y;
    float bass = texture(iChannel0, vec2(0.03, 0.25)).x;
    float r = max(length(p), 1e-3);
    float a = atan(p.y, p.x) / 6.2831853;
    float z = 0.35 / r;
    float t = iTime * (0.7 + 1.5*bass);
    float rings = smoothstep(0.30, 0.5, abs(fract(z - t) - 0.5));
    float spokes = smoothstep(0.30, 0.5, abs(fract(a*12.0 + z*0.15 + iTime*0.05) - 0.5));
    vec3 c1 = 0.5 + 0.5*cos(6.2831*(z*0.08 + vec3(0.0, 0.3, 0.6)) + iTime*0.3);
    vec3 col = c1 * (0.25 + 0.9*rings) + vec3(1.0, 0.3, 0.8) * spokes * 0.35;
    col *= smoothstep(0.0, 0.25, r) * (0.8 + 0.6*bass);
    O = vec4(col, 1.0);
}
"""

_AURORA = """
float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float vn(vec2 p){
    vec2 i = floor(p), f = fract(p); f = f*f*(3.0 - 2.0*f);
    return mix(mix(h21(i), h21(i + vec2(1,0)), f.x), mix(h21(i + vec2(0,1)), h21(i + vec2(1,1)), f.x), f.y);
}
void mainImage(out vec4 O, in vec2 F){
    vec2 uv = F / iResolution.xy;
    float t = iTime * 0.12;
    vec3 col = mix(vec3(0.01, 0.02, 0.06), vec3(0.02, 0.07, 0.12), uv.y);
    for (int i = 0; i < 4; i++){
        float fi = float(i);
        float y = 0.45 + 0.1*fi + 0.12*sin(uv.x*(2.0 + fi) + t*(2.0 + fi) + fi*1.7) + 0.06*vn(vec2(uv.x*4.0 + t*3.0, fi*3.0));
        float band = exp(-pow((uv.y - y) * (6.0 + 2.0*fi), 2.0));
        vec3 tint = 0.55 + 0.45*cos(vec3(0.0, 2.0, 4.0) + fi*0.9 + 3.2);
        col += tint * band * (0.45 - 0.07*fi) * (0.7 + 0.3*vn(vec2(uv.x*8.0 - t*5.0, fi)));
    }
    vec2 sp = floor(F / 3.0);
    col += step(0.9975, h21(sp)) * (0.5 + 0.5*sin(iTime + h21(sp + 1.0)*30.0)) * smoothstep(0.55, 0.9, uv.y);
    O = vec4(col, 1.0);
}
"""

_KALEIDO = """
void mainImage(out vec4 O, in vec2 F){
    vec2 p = (F - 0.5*iResolution.xy) / iResolution.y;
    float bass = texture(iChannel0, vec2(0.04, 0.25)).x;
    float mid  = texture(iChannel0, vec2(0.25, 0.25)).x;
    float a = atan(p.y, p.x), r = length(p);
    float seg = 6.2831853 / 8.0;
    a = abs(mod(a, seg) - 0.5*seg);
    vec2 q = r * vec2(cos(a), sin(a));
    q *= 3.0 + 1.5*bass;
    float t = iTime * 0.5;
    float v = 0.0;
    for (int i = 0; i < 4; i++){
        q = abs(q) / dot(q, q) - vec2(0.8 + 0.1*sin(t), 0.6 + 0.1*cos(t*1.3));
        v += length(q);
    }
    vec3 col = 0.5 + 0.5*cos(6.2831*(v*0.07 + mid + vec3(0.0, 0.33, 0.67)) + t);
    col *= clamp(v*0.12, 0.2, 1.2) * (0.8 + 0.5*bass);
    O = vec4(col, 1.0);
}
"""

_SUNSET = """
void mainImage(out vec4 O, in vec2 F){
    vec2 p = (F - 0.5*iResolution.xy) / iResolution.y;
    float horizon = -0.05;
    vec3 col = mix(vec3(0.99, 0.35, 0.45), vec3(0.12, 0.04, 0.30), smoothstep(horizon, 0.55, p.y));
    float sun = smoothstep(0.31, 0.30, length(p - vec2(0.0, 0.12)));
    float slats = step(0.0, sin(p.y*70.0 - iTime*1.5) + (0.10 - p.y)*6.0 - 0.6);
    sun *= mix(1.0, slats, step(p.y, 0.10));
    col = mix(col, mix(vec3(1.0, 0.45, 0.35), vec3(1.0, 0.85, 0.30), smoothstep(-0.2, 0.4, p.y)), sun);
    if (p.y < horizon){
        float z = 0.5 / (horizon - p.y);
        float gx = abs(fract(p.x*z*0.8) - 0.5);
        float gz = abs(fract(z*0.8 - iTime*0.7) - 0.5);
        float g = max(smoothstep(0.46, 0.5, gx), smoothstep(0.46, 0.5, gz)) / (1.0 + 0.12*z);
        col = mix(vec3(0.06, 0.0, 0.14), vec3(0.95, 0.25, 0.95), clamp(g, 0.0, 1.0));
        col += vec3(0.6, 0.15, 0.4) * exp(-(horizon - p.y) * 18.0) * 0.5;
    }
    O = vec4(col, 1.0);
}
"""

_BARS = """
void mainImage(out vec4 O, in vec2 F){
    vec2 uv = F / iResolution.xy;
    float n = 48.0;
    float i = floor(uv.x * n);
    float fx = fract(uv.x * n);
    float f = texture(iChannel0, vec2(pow((i + 0.5) / n, 1.6) * 0.8, 0.25)).x;
    float h = f * 0.8 + 0.02;
    float bar = step(uv.y, h) * step(0.12, fx) * step(fx, 0.88);
    vec3 base = 0.5 + 0.5*cos(6.2831*(uv.x*0.6 + vec3(0.0, 0.33, 0.67)) + iTime*0.4);
    vec3 bg = mix(vec3(0.02, 0.02, 0.06), vec3(0.08, 0.04, 0.14), uv.y);
    vec3 col = mix(bg, base * (0.5 + 0.7*uv.y/max(h, 0.01)), bar);
    col += base * 0.12 * smoothstep(h + 0.12, h, uv.y) * step(h, uv.y) * step(0.12, fx) * step(fx, 0.88);
    O = vec4(col, 1.0);
}
"""

_WARP = """
float h12(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
void mainImage(out vec4 O, in vec2 F){
    vec2 p = (F - 0.5*iResolution.xy) / iResolution.y;
    float bass = texture(iChannel0, vec2(0.03, 0.25)).x;
    vec3 col = vec3(0.0, 0.0, 0.02);
    for (int l = 0; l < 5; l++){
        float fl = float(l);
        float sc = 6.0 + fl*5.0;
        float t = iTime * (0.25 + 0.15*fl) * (1.0 + bass);
        float r = length(p);
        float a = atan(p.y, p.x);
        vec2 g = vec2(a*sc*0.5, log(r + 1e-3)*sc*0.6 - t*sc*0.9);
        vec2 id = floor(g), f = fract(g) - 0.5;
        float rnd = h12(id + fl*17.0);
        float star = smoothstep(0.12*rnd + 0.02, 0.0, length(f)) * step(0.55, rnd);
        col += star * (0.6 + 0.4*cos(vec3(0.0, 2.0, 4.0) + rnd*6.0)) * smoothstep(0.0, 0.3, r) * 1.6;
    }
    col += vec3(0.3, 0.2, 0.9) * bass * 0.25 * smoothstep(0.7, 0.0, length(p));
    O = vec4(col, 1.0);
}
"""

_MARBLE = """
float h21(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float vn(vec2 p){
    vec2 i = floor(p), f = fract(p); f = f*f*(3.0 - 2.0*f);
    return mix(mix(h21(i), h21(i + vec2(1,0)), f.x), mix(h21(i + vec2(0,1)), h21(i + vec2(1,1)), f.x), f.y);
}
float fbm(vec2 p){ float s = 0.0, a = 0.5; for (int i = 0; i < 5; i++){ s += a*vn(p); p = p*2.03 + 7.1; a *= 0.5; } return s; }
void mainImage(out vec4 O, in vec2 F){
    vec2 p = (F - 0.5*iResolution.xy) / iResolution.y * 2.2;
    float t = iTime * 0.08;
    vec2 q = vec2(fbm(p + t), fbm(p + vec2(5.2, 1.3) - t));
    vec2 r = vec2(fbm(p + 4.0*q + vec2(1.7, 9.2) + 2.0*t), fbm(p + 4.0*q + vec2(8.3, 2.8) - 2.0*t));
    float f = fbm(p + 4.0*r);
    vec3 col = mix(vec3(0.05, 0.08, 0.20), vec3(0.85, 0.35, 0.55), clamp(f*f*2.4, 0.0, 1.0));
    col = mix(col, vec3(0.95, 0.85, 0.6), clamp(length(r)*0.6 - 0.2, 0.0, 1.0)*f);
    O = vec4(col * (0.6 + 0.8*f), 1.0);
}
"""

BUILTIN: dict[str, Shader] = {s.id: s for s in [
    _b("builtin:plasma", "Plasma Waves", "calm", _PLASMA),
    _b("builtin:aurora", "Aurora", "calm", _AURORA),
    _b("builtin:marble", "Liquid Marble", "calm", _MARBLE),
    _b("builtin:sunset", "Synth Sunset", "mid", _SUNSET),
    _b("builtin:bars", "Spectrum Bars", "mid", _BARS),
    _b("builtin:tunnel", "Neon Tunnel", "high", _TUNNEL),
    _b("builtin:kaleido", "Kaleido Pulse", "high", _KALEIDO),
    _b("builtin:warp", "Starfield Warp", "high", _WARP),
]}


# -------------------------------------------------------------------- MilkDrop: the featured set, labels
_MILK_CACHE: dict = {}


def milk_builtins() -> dict[str, Shader]:
    """The featured MilkDrop presets that come with the app, as visuals ("milk:<name>" ids)."""
    items = milkdrop.featured()
    key = tuple(it["id"] for it in items)
    if _MILK_CACHE.get("key") != key:
        out = {}
        for it in items:
            try:
                src = Path(it["path"]).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            out[it["id"]] = Shader(id=it["id"], name=it["name"], source=src, author=it.get("author", ""),
                                   origin="builtin", energy=it.get("energy", "mid"), kind="milkdrop",
                                   category=it.get("category", ""), added="0")
        _MILK_CACHE.update(key=key, shaders=out)
    return _MILK_CACHE["shaders"]


@lru_cache(maxsize=1)
def milk_earlier() -> dict[str, Shader]:
    """The ones that used to come with it, for mixes that use them."""
    return {i: Shader(id=i, name=it["name"], source=it["source"], author=it.get("author", ""), origin="builtin", energy=it.get("energy", "mid"),
                      kind="milkdrop", category=it.get("category", ""), added="0") for i, it in milkdrop.earlier().items()}


# -------------------------------------------------------------------- the Jaguar CD's Virtual Light Machine
_VLM_CACHE: dict = {}

# How lively each bank is, for the "app chooses" mode (a gentle lean, see video.pick_visuals).
_VLM_ENERGY = {1: "mid", 2: "high", 3: "mid", 4: "high", 5: "mid", 6: "high", 7: "calm", 8: "mid", 9: "high", 10: "calm"}


def vlm_builtins() -> dict[str, Shader]:
    """Every VLM effect: banks 1-9 and the hidden bank 10, 9 effects each ("vlm:<bank>-<effect>" ids)."""
    if not _VLM_CACHE:
        for b in range(1, jaguar.BANKS + 1):
            for e in range(1, jaguar.EFFECTS + 1):
                sid = f"vlm:{b}-{e}"
                _VLM_CACHE[sid] = Shader(id=sid, name=jaguar.effect_name(b, e), source=f"{b}:{e}",
                                         author="Jeff Minter", origin="builtin", energy=_VLM_ENERGY[b],
                                         kind="jaguar", category=f"Bank {b}", added="0")
    return _VLM_CACHE


VISUAL_SOURCES = [("all", "Shadertoy, MilkDrop and the Jaguar VLM"), ("shadertoy", "Shadertoy only"),
                  ("milkdrop", "MilkDrop only"), ("jaguar", "Jaguar CD VLM only")]


def source_of(sh: Shader) -> str:
    """Which family a visual is from: shadertoy | milkdrop | jaguar."""
    return sh.kind if sh.kind in ("milkdrop", "jaguar") else "shadertoy"


def visual_label(sh: Shader) -> str:
    """A visual's name as the lists show it (MilkDrop presets and VLM effects are marked)."""
    if sh.is_milk:
        return f"{sh.name}  ◈ MilkDrop"
    if sh.is_jaguar:
        return f"{sh.name}  ◆ Jaguar CD"
    return sh.name
