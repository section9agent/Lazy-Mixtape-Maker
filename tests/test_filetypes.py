"""The app's own file types: icons, registering them, opening them, and project folders' icon."""
import configparser
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")

from lazy_mixtape_maker import __main__, filetypes as ft, prefs  # noqa: E402


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


def test_every_type_has_its_icons_and_opens_the_app():
    from PIL import Image
    assert set(__main__.OWN) == set(ft.EXTS)
    for name in [k.name for k in ft.KINDS] + ["folder"]:
        assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= Image.open(ft.icons() / f"{name}.ico").info["sizes"]
        assert Image.open(ft.icons() / f"{name}.icns").size == (1024, 1024)
        assert Image.open(ft.icons() / f"{name}-256.png").size == (256, 256)


def test_nothing_is_registered_from_source(data):
    assert not ft.available() and not ft.register()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
def test_registering_on_linux(data, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(data / "share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(data / "config"))
    monkeypatch.setattr(ft, "available", lambda: True)
    assert ft.register() and not ft.register()                    # (once for each place it's started from)
    entry = configparser.RawConfigParser(strict=False)
    entry.optionxform = str
    entry.read_string((data / "share/applications" / ft.DESKTOP).read_text())
    assert entry["Desktop Entry"]["Exec"] == f'"{Path(sys.executable).resolve()}" %f'
    assert "application/x-lazy-mixtape-mix;" in entry["Desktop Entry"]["MimeType"]
    ns = "{http://www.freedesktop.org/standards/shared-mime-info}"
    globs = [g.get("pattern") for g in ET.parse(data / "share/mime/packages/lazy-mixtape-maker.xml").iter(ns + "glob")]
    assert globs == ["*" + e for e in ft.EXTS]
    assert (data / "share/icons/hicolor/48x48/mimetypes/application-x-lazy-mixtape-mashup.png").is_file()
    ft.set_enabled(False)
    left = [p for p in (data / "share").rglob("*") if p.is_file() and "lazy" in p.name]
    assert left == [] and not ft.register()


def test_desktop_entry_quotes_odd_folders():
    line = next(s for s in ft.desktop_entry('/home/me/50% "off" $x/App').splitlines() if s.startswith("Exec="))
    assert line == 'Exec="/home/me/50%% \\\\"off\\\\" \\\\$x/App" %f'


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_registering_on_windows(data, monkeypatch):
    import winreg
    monkeypatch.setattr(ft, "available", lambda: True)
    exe = data / "LazyMixtapeMaker.exe"
    monkeypatch.setattr(sys, "executable", str(exe))
    assert ft.register() and not ft.register()
    for k in ft.KINDS:
        assert winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, k.ext) == k.progid
        assert winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, k.progid + r"\shell\open\command") == f'"{exe.resolve()}" "%1"'
        assert Path(winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, k.progid + r"\DefaultIcon").split('"')[1]).is_file()
    ft.set_enabled(False)
    for k in ft.KINDS:
        for key in (k.ext, k.progid):
            with pytest.raises(OSError):
                winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, key)


def test_project_folders_get_an_icon(data):
    f = data / "My mix"
    f.mkdir()
    (f / "My mix.lmm").write_text("{}")
    if sys.platform == "darwin":
        ft.dress_folder(f)                                     # (the Finder has to be there: checked with the packaged app)
        return
    assert ft.dress_folder(f) and not ft.dress_folder(f)
    if sys.platform == "win32":
        import ctypes
        attr = lambda p: ctypes.windll.kernel32.GetFileAttributesW(str(p))  # noqa: E731
        assert attr(f) & 1 and attr(f / "desktop.ini") & 6 == 6 and attr(f / ft.FOLDER_ICO) & 2
        assert b"IconResource=.mixtape-folder.ico,0\r\n" in (f / "desktop.ini").read_bytes()
    else:
        assert "Icon=./.mixtape-folder.png" in (f / ".directory").read_text() and (f / ft.FOLDER_PNG).is_file()
    if sys.platform == "win32":                                # one that has the picture of 7.7 and older gets the new one
        for x in (f / "desktop.ini", f / ft.FOLDER_ICO):
            ft._attributes(x, 0x80, only=True)
            x.unlink()
        (f / "desktop.ini").write_text(f"[.ShellClassInfo]\nIconResource={ft.OLD_ICO},0\n")
        (f / ft.OLD_ICO).write_bytes(b"old")
        ft._attributes(f / ft.OLD_ICO, 0x2)
        ft._attributes(f / "desktop.ini", 0x6)
    else:
        (f / ".directory").write_text(f"[Desktop Entry]\nIcon=./{ft.OLD_PNG}\n")
        (f / ft.OLD_PNG).write_bytes(b"old")
    assert ft.dress_folder(f) and not ft.dress_folder(f)
    assert not (f / ft.OLD_ICO).exists() and not (f / ft.OLD_PNG).exists()
    assert (f / (ft.FOLDER_ICO if sys.platform == "win32" else ft.FOLDER_PNG)).is_file()
    own = data / "Own"
    own.mkdir()
    mine = own / ("desktop.ini" if sys.platform == "win32" else ".directory")
    mine.write_text("mine")
    assert not ft.dress_folder(own) and mine.read_text() == "mine"
    prefs.set("file_icons", False)
    other = data / "Other"
    other.mkdir()
    assert not ft.dress_folder(other) and os.listdir(other) == []


@pytest.fixture()
def window(data):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.gui.main_window import MainWindow
    w = MainWindow()
    yield app, w
    w.state.dirty = False
    w.close()


def test_files_go_where_they_belong(window, data, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    app, w = window
    got = []
    monkeypatch.setattr(w, "load_session", lambda p: got.append(("mix", Path(p).name)))
    monkeypatch.setattr(w, "add_files", lambda p, ask_options=False: got.append(("songs", [Path(x).name for x in p])))
    monkeypatch.setattr(w.library, "restore", lambda p=None: got.append(("visuals", Path(p).name)))

    class Studio:
        def _maybe_save(self):
            return True

        def open_project(self, p):
            got.append(("studio", Path(p).name))

        def open_mashup(self, p):
            got.append(("mashup", Path(p).name))
    monkeypatch.setattr(w, "open_studio", lambda: setattr(w, "_studio", Studio()))
    monkeypatch.setattr(w, "open_mashup_studio", lambda: setattr(w, "_mashup", Studio()))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: got.append(("told", "")))
    for n in ("a.LMM", "b.lmv", "c.lmmash", "d.lmmshaders", "e.mp3", "e.mp3.lmmanalysis", "gone.mp3.lmmanalysis"):
        (data / n).write_text("x")
        w.open_files([str(data / n)])
    assert got == [("mix", "a.LMM"), ("studio", "b.lmv"), ("mashup", "c.lmmash"), ("visuals", "d.lmmshaders"), ("songs", ["e.mp3"]),
                   ("songs", ["e.mp3"]), ("told", "")]
    w._studio = w._mashup = None


def test_a_second_start_hands_its_file_over(window, data, monkeypatch):
    from lazy_mixtape_maker.gui.open_files import FileInbox
    app, w = window
    got = []
    monkeypatch.setattr(w, "open_files", lambda p: got.append(p))
    w.inbox = FileInbox(w)
    f = data / "Ünï 夜.lmm"
    f.write_text("{}")
    code = ("import sys; from PySide6.QtCore import QCoreApplication; a = QCoreApplication([]);"
            "from lazy_mixtape_maker.gui.open_files import hand_over; sys.exit(0 if hand_over(sys.argv[1:]) else 7)")

    def start():
        p = subprocess.Popen([sys.executable, "-c", code, str(f)], cwd=str(Path(__file__).resolve().parent.parent))
        end = time.time() + 60
        while p.poll() is None and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        for _ in range(20):
            app.processEvents()
        return p.returncode
    assert start() == 0 and got == [[str(f.resolve())]]
    monkeypatch.setattr(w, "task", object())                    # it's rendering: the new start opens a window of its own
    assert start() == 7 and len(got) == 1
    monkeypatch.setattr(w, "task", None)
    w.inbox.server.close()
    assert start() == 7
