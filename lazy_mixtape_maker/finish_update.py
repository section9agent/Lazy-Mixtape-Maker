"""The last step of an update on Windows, done by the *new* version from the folder it was unpacked in:

    LazyMixtapeMaker.exe --finish-update <installed folder> <pid of the running app>

It waits for the old app to close, copies itself next to the installed files, swaps the two in one go and starts the
result. Until the swap nothing of the installed app is touched, and a swap that can't be completed is undone."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

NEW, OLD = ".lmm-new", ".lmm-old"
EXE = "LazyMixtapeMaker.exe" if sys.platform == "win32" else "LazyMixtapeMaker"
DONE = "finished"                                 # left in the work folder, so the app may clear it away


class Cancelled(RuntimeError):
    pass


def _remove(p: Path) -> None:
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p, ignore_errors=True)
    else:
        try:
            p.unlink()
        except OSError:
            pass


def wait_gone(pid: int, seconds: float) -> bool:
    """Wait for a program to close; False if it's still there after `seconds`."""
    if sys.platform == "win32":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenProcess(0x00100000, False, pid)               # SYNCHRONIZE
        if not h:
            return True
        try:
            return k.WaitForSingleObject(h, int(seconds * 1000)) == 0
        finally:
            k.CloseHandle(h)
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        time.sleep(0.1)
    return False


def _rename(a: Path, b: Path, patience: float) -> None:
    """Rename, trying again for a while: virus scanners hold on to new files for a moment."""
    end = time.time() + patience
    while True:
        try:
            os.rename(a, b)
            return
        except OSError:
            if time.time() > end:
                raise
            time.sleep(0.25)


def swap(src: Path, target: Path, progress=None, cancel=None, patience: float = 20.0) -> None:
    """Put everything in `src` in place of the same names in `target`. All of it, or (with an error) nothing.
    Anything else in `target` (someone's own files) stays."""
    src, target = Path(src), Path(target)
    names = sorted(p.name for p in src.iterdir())
    for n in names:                                             # (left by an update that was cut off)
        if not (target / n).exists() and (target / (n + OLD)).exists():
            _rename(target / (n + OLD), target / n, patience)
        for end in (NEW, OLD):
            _remove(target / (n + end))
    files = [p for p in src.rglob("*") if p.is_symlink() or not p.is_dir()]
    try:
        for n in names:
            if (src / n).is_dir():
                (target / (n + NEW)).mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(files):
            if cancel and cancel():
                raise Cancelled()
            rel = f.relative_to(src)
            to = target / (rel.parts[0] + NEW) / Path(*rel.parts[1:]) if len(rel.parts) > 1 else target / (rel.name + NEW)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to, follow_symlinks=False)
            if progress:
                progress(i + 1, len(files))
        moved = []
        try:
            for n in names:
                if (target / n).exists():
                    _rename(target / n, target / (n + OLD), patience)
                    moved.append((n, True))
                else:
                    moved.append((n, False))
                _rename(target / (n + NEW), target / n, patience)
        except OSError:
            for n, had in reversed(moved):
                if (target / n).exists():
                    _rename(target / n, target / (n + NEW), patience)
                if had:
                    _rename(target / (n + OLD), target / n, patience)
            raise
    except BaseException:
        for n in names:
            _remove(target / (n + NEW))
        raise
    for n in names:
        _remove(target / (n + OLD))


def start_app(target: Path) -> None:
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([str(target / EXE)], cwd=str(target), env=env, close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def clean_up() -> None:
    """Clear away what earlier updates left in the temporary folder (they are over a gigabyte with stems)."""
    for d in Path(tempfile.gettempdir()).glob("lmm_update_*"):
        try:
            if d.is_dir() and ((d / DONE).exists() or time.time() - d.stat().st_mtime > 86400):
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def main(argv: list[str]) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

    from . import __version__, updater
    from .gui import theme
    target, pid = Path(argv[0]), int(argv[1])
    src = Path(sys.executable).resolve().parent
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    theme.apply_dark(app)
    title = f"Updating to {__version__}"
    while not wait_gone(pid, 30):
        if QMessageBox.question(None, title, "Lazy Mixtape Maker is still open. Close it, then press Retry.",
                                QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Retry:
            return 1
    dlg = QProgressDialog(f"Installing version {__version__}…", "Cancel", 0, 1000)
    dlg.setWindowTitle(title)
    dlg.setMinimumWidth(380)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.show()
    st = {"at": 0.0, "error": None, "stop": False}
    dlg.canceled.connect(lambda: st.update(stop=True))

    def work():
        try:
            swap(src, target, lambda i, n: st.update(at=i / n), lambda: st["stop"])
        except Exception as e:  # noqa: BLE001
            st["error"] = e
    while True:
        st.update(at=0.0, error=None, stop=False)
        t = threading.Thread(target=work, daemon=True)
        t.start()
        tick = QTimer()
        tick.timeout.connect(lambda: (dlg.setValue(int(st["at"] * 1000)), None if t.is_alive() else app.quit()))
        tick.start(60)
        app.exec()
        tick.stop()
        e = st["error"]
        if e is None or isinstance(e, Cancelled):
            break
        box = QMessageBox(QMessageBox.Icon.Warning, title,
                          f"The update couldn't be installed, so your version is unchanged.\n\n{e}\n\nIf another copy of the app is "
                          f"open, close it and press Retry. You can also download the new version from\n{updater.RELEASES_PAGE}",
                          QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Retry:
            break
    dlg.hide()
    try:
        (src.parent.parent / DONE).write_text("", encoding="utf-8")
    except OSError:
        pass
    start_app(target)                                           # the new version, or the old one if it was called off
    return 0 if st["error"] is None else 1
