"""Check that the packaged app registers its file types, and that double-clicking a mix opens it (Windows, macOS, Linux).

    python packaging/smoke_files.py <path to the packaged LazyMixtapeMaker program>"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
from lazy_mixtape_maker import filetypes as ft  # noqa: E402
from lazy_mixtape_maker.session import Session, save_session  # noqa: E402

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"


def wait(what, seconds=90) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if what():
            return True
        time.sleep(0.5)
    return False


def folder_icon(path: Path) -> str:
    """Where Windows takes a folder's icon from."""
    import ctypes
    import ctypes.wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("hIcon", w.HICON), ("iIcon", ctypes.c_int), ("attr", w.DWORD), ("name", w.WCHAR * 260), ("type", w.WCHAR * 80)]
    i = Info()
    ctypes.windll.shell32.SHGetFileInfoW(ctypes.c_wchar_p(str(path)), 0, ctypes.byref(i), ctypes.sizeof(i), 0x1000)     # SHGFI_ICONLOCATION
    return i.name


def shown_as(path: Path) -> dict:
    """How far the icon that Windows shows for a file is from each of the app's icons (0: the same picture)."""
    import numpy as np
    from PIL import Image
    from PySide6.QtCore import QFileInfo
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileIconProvider
    shown_as.app = QApplication.instance() or QApplication([])
    q = QFileIconProvider().icon(QFileInfo(str(path))).pixmap(32, 32).toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    got = np.frombuffer(q.constBits(), np.uint8).reshape(q.height(), q.bytesPerLine())[:, :q.width() * 4].reshape(q.height(), q.width(), 4)
    out = {}
    for k in ft.KINDS:
        im = Image.open(ft.icons() / f"{k.name}.ico")
        im.size = (q.width(), q.width()) if (q.width(), q.width()) in im.info["sizes"] else (32, 32)
        want = np.asarray(im.convert("RGBA").resize((q.width(), q.height())), float)
        out[k.name] = round(float(np.abs(want * (want[..., 3:] / 255) - got * (got[..., 3:] / 255.)).mean()), 1)
    return out


def main(app: str) -> int:
    app = Path(app).resolve()
    work = Path(tempfile.mkdtemp(prefix="lmm_smoke_files_")).resolve()
    folder = work / "Night drive"
    (folder / "stems").mkdir(parents=True)
    mix, mix2 = folder / "Night drive.lmm", work / "Second mix.lmm"
    for f in (mix, mix2):
        save_session(Session(name=f.stem), f)
    mark, ok = work / "title.txt", True
    env = {"LMM_SAY_STARTED": str(mark), "LMM_DATA_DIR": str(work / "data"), "LMM_NO_UPDATE_CHECK": "1", "LMM_AUDIO_BACKEND": "null"}
    os.environ.update(env)

    def check(what, good, more=""):
        nonlocal ok
        ok = ok and bool(good)
        print("OK  " if good else "BAD ", what, more)

    def opened(name):
        return wait(lambda: mark.exists() and name in mark.read_text(encoding="utf-8")) or print("title:", mark.exists() and mark.read_text(encoding="utf-8"))

    if MAC:
        bundle = app.parents[2]
        subprocess.run(["/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister", "-f", str(bundle)], check=True)
        time.sleep(3)
        subprocess.run(["open", *[x for k, v in env.items() for x in ("--env", f"{k}={v}")], str(mix)], check=True)
        check("a double-clicked mix opens", opened("Night drive"))
        check("the project folder has its icon", wait(lambda: (folder / "Icon\r").exists(), 20))
        check("the mix has its icon", wait(lambda: "ResourceFork" in subprocess.run(["xattr", str(mix)], capture_output=True, text=True).stdout, 20))
        check("and is unharmed", json.loads(mix.read_text(encoding="utf-8"))["name"] == "Night drive")
        for k in ft.KINDS:
            check(f"icon of {k.ext}", (bundle / "Contents" / "Resources" / f"filetype-{k.name}.icns").is_file())
        subprocess.run(["pkill", "-9", "-f", str(app)])
    else:
        if not WIN:
            os.environ.update(QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=str(work / "share"), XDG_CONFIG_HOME=str(work / "config"))
            (work / "config").mkdir()
        p = subprocess.Popen([str(app)])
        check("the app opens", opened("Untitled"))
        if WIN:
            check("registered", wait(lambda: ft._get(rf"{ft.CLASSES}\.lmm") == "LazyMixtapeMaker.lmm", 30))
            time.sleep(2)
            for k in ft.KINDS:
                f = work / ("x" + k.ext)
                f.write_text("x", encoding="utf-8")
                got = shown_as(f)
                check(f"icon of {k.ext}", min(got, key=got.get) == k.name and got[k.name] < 6, got)
        else:
            check("registered", wait(lambda: (work / "share" / "applications" / ft.DESKTOP).exists(), 30))
            time.sleep(5)
            for k in ft.KINDS:
                f = work / ("x" + k.ext)
                f.write_text("x", encoding="utf-8")
                got = subprocess.run(["gio", "info", "-a", "standard::content-type,standard::icon", str(f)], capture_output=True, text=True).stdout
                app_for = subprocess.run(["xdg-mime", "query", "default", k.mime], capture_output=True, text=True).stdout.strip()
                check(f"type of {k.ext}", f"content-type: {k.mime}\n" in got and k.mime.replace("/", "-") in got.split("standard::icon:")[-1]
                      and app_for == ft.DESKTOP, " ".join(got.split()[-6:]) + f" -> {app_for}")
        # a double-click while the app is open: that window takes it, and the project folder gets its icon
        ini = folder / ("desktop.ini" if WIN else ".directory")
        if WIN:
            os.startfile(str(mix))
        else:
            r = subprocess.run([str(app), str(mix)], timeout=60)
            check("the second start handed it over", r.returncode == 0)
        check("the open window took the mix", wait(ini.exists, 60))
        if WIN:
            time.sleep(2)
            check("the project folder has its icon", "project-folder.ico" in folder_icon(folder), folder_icon(folder))
        p.kill()
        p.wait()
        time.sleep(2)
        mark.unlink()
        if WIN:                                       # and one with the app closed
            os.startfile(str(mix2))
            check("a double-clicked mix opens the app", opened("Second mix"))
            subprocess.run(["taskkill", "/IM", app.name, "/F"], capture_output=True)
    print("FILE TYPES TEST", "PASSED" if ok else "FAILED", json.dumps(sorted(os.listdir(folder))))
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
