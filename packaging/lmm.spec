# PyInstaller spec - run from the project root:  pyinstaller packaging/lmm.spec --noconfirm
import os
import re
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent
datas, binaries, hidden = [], [], []
for pkg in ("librosa", "imageio_ffmpeg", "soundfile", "miniaudio", "moderngl", "glcontext", "lazy_loader", "numba", "llvmlite"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
datas += [(str(ROOT / "lazy_mixtape_maker" / "assets"), "assets")]
sys.path.insert(0, str(ROOT))
from lazy_mixtape_maker.filetypes import KINDS  # noqa: E402
if sys.platform == "darwin":            # the Finder looks for file icons in the bundle's Resources folder itself
    import shutil
    _icons = ROOT / "build" / "filetype-icons"
    _icons.mkdir(parents=True, exist_ok=True)
    for _k in KINDS:
        shutil.copy(ROOT / "lazy_mixtape_maker" / "assets" / "filetypes" / f"{_k.name}.icns", _icons / f"filetype-{_k.name}.icns")
        datas += [(str(_icons / f"filetype-{_k.name}.icns"), ".")]
# A separate Python with the stem engine (normal download) runs this file, so it must exist as a real file.
datas += [(str(ROOT / "lazy_mixtape_maker" / "stems_worker.py"), "lazy_mixtape_maker")]

# MilkDrop: libprojectM (built by build.yml into packaging/projectm) and the full preset and texture packs.
_pm = ROOT / "packaging" / "projectm"
_pm_files = sorted({p for pat in ("projectM-4*.dll", "libprojectM-4*.dylib", "libprojectM-4.so*")
                    for sub in ("", "lib", "lib64", "bin") if (_pm / sub).is_dir() for p in (_pm / sub).glob(pat)})
if os.environ.get("LMM_REQUIRE_MILKDROP") and not _pm_files:
    raise SystemExit("packaging/projectm has no libprojectM - build it first (see build.yml)")
binaries += [(str(p), "projectm") for p in _pm_files]
for _sub in ("presets", "textures"):
    _d = ROOT / "packaging" / "milkdrop" / _sub
    if _d.is_dir() and _sub == "presets":     # one file instead of ten thousand (see milkdrop.Packed)
        import zipfile
        _zip = ROOT / "build" / "presets.zip"
        _zip.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as _z:
            for _f in sorted(p for p in _d.rglob("*") if p.is_file()):
                _z.write(_f, _f.relative_to(_d).as_posix())
        datas += [(str(_zip), "milkdrop")]
    elif _d.is_dir():
        datas += [(str(_d), f"milkdrop/{_sub}")]
    elif os.environ.get("LMM_REQUIRE_MILKDROP"):
        raise SystemExit(f"packaging/milkdrop/{_sub} is missing - fetch it first (see build.yml)")

# The Jaguar CD's Virtual Light Machine: the Virtual Jaguar libretro core (built by build.yml into packaging/jaguar).
_vj = sorted((ROOT / "packaging" / "jaguar").glob("virtualjaguar_libretro.*"))
_vj = [p for p in _vj if p.suffix in (".dll", ".dylib", ".so")]
if os.environ.get("LMM_REQUIRE_MILKDROP") and not _vj:
    raise SystemExit("packaging/jaguar has no Jaguar emulator - build it first (see build.yml)")
binaries += [(str(p), "jaguar") for p in _vj]

# LMM_VARIANT=stems builds the "with stems" download: the stem engine (PyTorch + audio-separator) and its model
# are packed in, and the app runs the engine as itself (LazyMixtapeMaker --stems-worker ...).
STEMS = os.environ.get("LMM_VARIANT", "") == "stems"
if STEMS:
    for pkg in ("audio_separator", "beartype", "diffq", "julius", "einops", "ml_collections", "rotary_embedding_torch",
                "onnx2torch", "samplerate", "resampy", "pydub", "yaml", "onnxruntime", "onnx", "audioread",
                "allin1_infer", "madmom_infer", "demucs_infer", "hydra", "omegaconf", "antlr4", "huggingface_hub"):
        try:
            d, b, h = collect_all(pkg)
            datas += d; binaries += b; hidden += h
        except Exception as e:
            print("collect_all failed for", pkg, e)
    models = ROOT / "packaging" / "stems-models"
    if not (models / "htdemucs.yaml").exists():
        raise SystemExit("packaging/stems-models is missing - download the model first (see build.yml)")
    datas += [(str(models), "stems-models")]
    deep_models = ROOT / "packaging" / "deep-models"
    if not (deep_models / "models--taejunkim--allinone").exists():
        raise SystemExit("packaging/deep-models is missing - download the models first (see build.yml)")
    datas += [(str(deep_models), "deep-models")]

# Only the Qt parts the app uses keep the download small.
excludes = ([] if STEMS else ["torch", "audio_separator", "onnxruntime", "onnx", "allin1_infer", "matplotlib"]) + ["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
            "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtPdf"]

a = Analysis([str(ROOT / "packaging" / "entry.py")], pathex=[str(ROOT)], binaries=binaries, datas=datas,
             hiddenimports=hidden + ["scipy.special._cdflib", "lazy_mixtape_maker.gui.studio_window", "lazy_mixtape_maker.studio",
                                     "lazy_mixtape_maker.stems_worker", "lazy_mixtape_maker.finish_update", "lazy_mixtape_maker.filetypes", "lazy_mixtape_maker.youtube",
                                     "lazy_mixtape_maker.gui.open_files", "lazy_mixtape_maker.gui.youtube_dialog", "lazy_mixtape_maker.gui.mashup_studio",
                                     "lazy_mixtape_maker.gui.disc_window", "lazy_mixtape_maker.disc.author",
                                     "lazy_mixtape_maker.mashup"],
             excludes=excludes)
if sys.platform.startswith("linux"):
    # Use the computer's own graphics drivers and C++ runtime. Bundled (older) copies of these clash with the
    # newer Mesa on rolling distributions such as Arch / SteamOS, and then OpenGL is "not available".
    _SYSTEM = ("libstdc++.so", "libgcc_s.so", "libGL.so", "libGLX", "libEGL", "libGLdispatch", "libOpenGL.so",
               "libgbm.so", "libdrm", "libwayland-")
    a.binaries = [b for b in a.binaries if not os.path.basename(b[0]).startswith(_SYSTEM)]
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "lazy_mixtape_maker" / "__init__.py").read_text()).group(1)
pyz = PYZ(a.pure)
icon = str(ROOT / "packaging" / ("icon.ico" if sys.platform == "win32" else "icon.icns"))
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LazyMixtapeMaker", console=False,
          icon=icon if sys.platform in ("win32", "darwin") else None)
coll = COLLECT(exe, a.binaries, a.datas, name="LazyMixtapeMaker")
if sys.platform == "darwin":
    # (the other systems are told when the app first starts: lazy_mixtape_maker/filetypes.py)
    app = BUNDLE(coll, name="Lazy Mixtape Maker.app", icon=icon, bundle_identifier="app.lazymixtapemaker", version=VERSION,
                 info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
                             "CFBundleDocumentTypes": [
                                 {"CFBundleTypeName": k.about, "CFBundleTypeExtensions": [k.ext[1:]], "CFBundleTypeRole": "Editor",
                                  "CFBundleTypeIconFile": f"filetype-{k.name}.icns", "LSItemContentTypes": [k.uti], "LSHandlerRank": "Owner"}
                                 for k in KINDS] + [
                                 # macOS says that .lmm is Lex source code (public.lex-source) and opens it as text. Claiming the
                                 # ending itself gets the mixes, and leaves real Lex files (.l, .lm) to whatever opens them.
                                 {"CFBundleTypeName": KINDS[0].about, "CFBundleTypeExtensions": ["lmm"], "CFBundleTypeRole": "Editor",
                                  "CFBundleTypeIconFile": "filetype-mix.icns", "LSHandlerRank": "Owner"}],
                             "UTExportedTypeDeclarations": [
                                 {"UTTypeIdentifier": k.uti, "UTTypeDescription": k.about, "UTTypeConformsTo": ["public.data"],
                                  "UTTypeIconFile": f"filetype-{k.name}.icns", "UTTypeTagSpecification": {"public.filename-extension": [k.ext[1:]]}}
                                 for k in KINDS]})
