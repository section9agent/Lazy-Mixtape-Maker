"""The app's own file types: their icons, opening them with the app when they're double-clicked, and project folders'
icon. The app is a folder you unzip, with no installer, so it tells the system itself: when the packaged app starts from a
place it hasn't been registered from yet. Only for the current user, only for the app's own types, and it can be switched
off (and taken back) in the Settings menu. On macOS the types are part of the .app (packaging/lmm.spec)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import prefs

APP = "Lazy Mixtape Maker"
REVISION = 2                      # (one more when the icons or what's registered change)


@dataclass(frozen=True)
class Kind:
    ext: str
    name: str                     # of its icon, too: assets/icons/<name>.ico
    about: str

    @property
    def progid(self) -> str:
        return "LazyMixtapeMaker" + self.ext

    @property
    def mime(self) -> str:
        return "application/x-lazy-mixtape-" + self.name

    @property
    def uti(self) -> str:
        return "app.lazymixtapemaker." + self.name


KINDS = (Kind(".lmm", "mix", "Lazy Mixtape Maker mix"),
         Kind(".lmv", "visualization", "Lazy Mixtape Maker visualization"),
         Kind(".lmmash", "mashup", "Lazy Mixtape Maker mashup"),
         Kind(".lmmshaders", "visuals", "Lazy Mixtape Maker visuals backup"),
         Kind(".lmmanalysis", "analysis", "Lazy Mixtape Maker song analysis"))
EXTS = tuple(k.ext for k in KINDS)


def assets() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "_MEIPASS", None) else Path(__file__).resolve().parent
    return base / "assets"


def icons() -> Path:
    """(Windows remembers a picture by where it is: when they are drawn anew, they need a new place to be seen.)"""
    return assets() / "icons"


def _quiet(cmd) -> bool:
    from .audio_io import _no_window
    from .youtube import outside_env
    try:
        return subprocess.run([str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=60, env=outside_env(), **_no_window()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ------------------------------------------------------------------ Windows
CLASSES = r"Software\Classes"
FILE_EXTS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"


def _shell_changed(path=None) -> None:
    """Have Explorer look again (at one folder, or at all the icons)."""
    import ctypes
    if path is None:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)              # SHCNE_ASSOCCHANGED
    else:
        for event in (0x00000800, 0x00002000):                                       # ..._ATTRIBUTES, ..._UPDATEITEM
            ctypes.windll.shell32.SHChangeNotify(event, 0x0005, ctypes.c_wchar_p(str(path)), None)   # SHCNF_PATHW


def _set(key: str, name: str | None, value: str) -> None:
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_WRITE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def _get(key: str, name: str | None = None) -> str:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return str(winreg.QueryValueEx(k, name)[0])
    except OSError:
        return ""


def _drop(key: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    _drop(key + "\\" + winreg.EnumKey(k, 0))
                except OSError:
                    break
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except OSError:
        pass


def _register_windows(exe: Path) -> None:
    import winreg
    run = f'"{exe}" "%1"'
    app = rf"{CLASSES}\Applications\{exe.name}"
    _set(app, "FriendlyAppName", APP)
    _set(app + r"\shell\open\command", None, run)
    for k in KINDS:
        icon = icons() / f"{k.name}.ico"
        cls = rf"{CLASSES}\{k.progid}"
        _set(cls, None, k.about)
        _set(cls, "FriendlyTypeName", k.about)
        _set(cls + r"\DefaultIcon", None, f'"{icon}",0')
        _set(cls + r"\shell\open", "FriendlyAppName", APP)
        _set(cls + r"\shell\open\command", None, run)
        _set(rf"{CLASSES}\{k.ext}", None, k.progid)
        _set(rf"{CLASSES}\{k.ext}\OpenWithProgids", k.progid, "")
        _set(app + r"\SupportedTypes", k.ext, "")
        # "Open with > Lazy Mixtape Maker", chosen by hand before, points at the bare program and hides the file icon.
        # (A choice of any other program is left alone.)
        choice = rf"{FILE_EXTS}\{k.ext}\UserChoice"
        if _get(choice, "ProgId").lower() == f"applications\\{exe.name}".lower():
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, choice)
            except OSError:
                pass
    _shell_changed()


def _unregister_windows() -> None:
    import winreg
    for k in KINDS:
        if _get(rf"{CLASSES}\{k.ext}") == k.progid:
            _drop(rf"{CLASSES}\{k.ext}")
        else:                                              # (another program's by now: only take the app off its list)
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{CLASSES}\{k.ext}\OpenWithProgids", 0, winreg.KEY_SET_VALUE) as h:
                    winreg.DeleteValue(h, k.progid)
            except OSError:
                pass
        _drop(rf"{CLASSES}\{k.progid}")
    _drop(rf"{CLASSES}\Applications\LazyMixtapeMaker.exe")
    _shell_changed()


# ------------------------------------------------------------------ Linux
def _share() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


DESKTOP = "lazy-mixtape-maker.desktop"


def _linux_files() -> dict[Path, Path]:
    """{where it goes: which picture}"""
    hi = _share() / "icons" / "hicolor"
    out = {hi / "256x256" / "apps" / "lazy-mixtape-maker.png": assets() / "icon_256.png"}
    for k in KINDS:
        for s in (48, 256):
            out[hi / f"{s}x{s}" / "mimetypes" / f"{k.mime.replace('/', '-')}.png"] = icons() / f"{k.name}-{s}.png"
    return out


def desktop_entry(exe) -> str:
    quoted = '"' + "".join("\\" + c if c in '"`$\\' else c for c in str(exe)).replace("\\", "\\\\").replace("%", "%%") + '"'
    return ("[Desktop Entry]\nType=Application\nName=Lazy Mixtape Maker\nComment=Makes DJ mixtapes from your songs\n"
            f"Exec={quoted} %f\nIcon=lazy-mixtape-maker\nTerminal=false\nCategories=AudioVideo;Audio;\n"
            "MimeType=" + "".join(k.mime + ";" for k in KINDS) + "\n")


def mime_package() -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">\n'
            + "".join(f'  <mime-type type="{k.mime}">\n    <comment>{k.about}</comment>\n    <icon name="{k.mime.replace("/", "-")}"/>\n'
                      f'    <glob pattern="*{k.ext}" weight="90"/>\n  </mime-type>\n' for k in KINDS) + "</mime-info>\n")


def _refresh_linux() -> None:
    s = _share()
    for cmd in (["update-mime-database", s / "mime"], ["update-desktop-database", s / "applications"],
                ["gtk-update-icon-cache", "-f", "-t", s / "icons" / "hicolor"]):
        if shutil.which(cmd[0]):
            _quiet(cmd)
    for name in ("kbuildsycoca6", "kbuildsycoca5"):
        if shutil.which(name):
            _quiet([name])
            break


def _register_linux(exe: Path) -> None:
    for to, pic in _linux_files().items():
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pic, to)
    for to, text in ((_share() / "applications" / DESKTOP, desktop_entry(exe)),
                     (_share() / "mime" / "packages" / "lazy-mixtape-maker.xml", mime_package())):
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(text, encoding="utf-8")
    _refresh_linux()
    if shutil.which("xdg-mime"):
        _quiet(["xdg-mime", "default", DESKTOP, *[k.mime for k in KINDS]])


def _unregister_linux() -> None:
    for f in (*_linux_files(), _share() / "applications" / DESKTOP, _share() / "mime" / "packages" / "lazy-mixtape-maker.xml"):
        f.unlink(missing_ok=True)
    _refresh_linux()


# ------------------------------------------------------------------ on and off
def enabled() -> bool:
    return bool(prefs.get("file_icons"))


def available() -> bool:
    """Only the packaged app: run from source there's no program to open the files with."""
    return bool(getattr(sys, "frozen", False)) and not os.environ.get("LMM_NO_REGISTER")


def _stamp() -> str:
    return f"{REVISION}|{Path(sys.executable).resolve()}"


def register(force: bool = False) -> bool:
    """Tell the system about the app's file types, if this copy of the app hasn't yet. True when it did."""
    if not available() or not enabled() or (not force and prefs.get("files_registered") == _stamp()):
        return False
    try:
        exe = Path(sys.executable).resolve()
        if sys.platform == "win32":
            _register_windows(exe)
        elif sys.platform != "darwin":
            _register_linux(exe)
    except OSError:
        return False
    prefs.set("files_registered", _stamp())
    return True


def set_enabled(on: bool) -> None:
    prefs.set("file_icons", bool(on))
    if not available():
        return
    if on:
        register(force=True)
        return
    prefs.set("files_registered", "")
    try:
        if sys.platform == "win32":
            _unregister_windows()
        elif sys.platform != "darwin":
            _unregister_linux()
    except OSError:
        pass


def forget() -> None:
    """The app is being uninstalled (Windows): take back what it told the system, unless another copy of it has since put
    itself in its place. The setting stays as it is, for when the app is installed again."""
    if not available() or sys.platform != "win32":
        return
    mine = str(Path(sys.executable).resolve()).lower()
    if mine not in _get(rf"{CLASSES}\{KINDS[0].progid}\shell\open\command").lower():
        return
    try:
        _unregister_windows()
    except OSError:
        pass
    prefs.set("files_registered", "")


INSTALLED = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E1B0E57-7C0B-4C55-9C0E-5A9A1D6F2B71}_is1"      # (packaging/installer/setup.iss)


def note_version() -> bool:
    """An installed copy that updated itself: have Windows' list of installed apps show the version it is now."""
    if sys.platform != "win32" or not available():
        return False
    from . import __version__
    where = _get(INSTALLED, "InstallLocation")
    try:
        if not where or not Path(where).samefile(Path(sys.executable).parent) or _get(INSTALLED, "DisplayVersion") == __version__:
            return False
        _set(INSTALLED, "DisplayVersion", __version__)
    except OSError:
        return False
    return True


# ------------------------------------------------------------------ project folders
FOLDER_ICO, FOLDER_PNG = ".mixtape-folder.ico", ".mixtape-folder.png"
OLD_ICO, OLD_PNG = ".project-folder.ico", ".project-folder.png"      # the picture up to version 7.7: replaced when it's met


def dress_folder(folder) -> bool:
    """Give a project folder its icon. The picture is kept (hidden) in the folder, so it stays when the app or the project
    is moved. A folder that has an icon of its own already is left alone. True when it was given one."""
    folder = Path(folder)
    if not enabled() or not folder.is_dir():
        return False
    try:
        if sys.platform == "win32":
            return _dress_windows(folder)
        if sys.platform == "darwin":
            return _dress_mac(folder)
        return _dress_linux(folder)
    except OSError:                                          # (a read-only disc, say)
        return False


def _attributes(path: Path, add: int, only: bool = False) -> None:
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.GetFileAttributesW.restype = ctypes.c_uint32
    now = k.GetFileAttributesW(ctypes.c_wchar_p(str(path)))
    if now != 0xFFFFFFFF:
        k.SetFileAttributesW(ctypes.c_wchar_p(str(path)), ctypes.c_uint32(add if only else now | add))


def _dress_windows(folder: Path) -> bool:
    ini, ico = folder / "desktop.ini", folder / FOLDER_ICO
    if ini.exists():
        if f"IconResource={OLD_ICO}," not in ini.read_text(encoding="ascii", errors="replace"):
            return False
        for old in (ini, folder / OLD_ICO):                  # (hidden files can't be written over)
            _attributes(old, 0x80, only=True)
            old.unlink(missing_ok=True)
    if not ico.exists():
        shutil.copyfile(icons() / "folder.ico", ico)
    ini.write_text(f"[.ShellClassInfo]\r\nIconResource={FOLDER_ICO},0\r\nIconFile={FOLDER_ICO}\r\nIconIndex=0\r\n"
                   f"InfoTip={APP} project\r\nConfirmFileOp=0\r\n", encoding="ascii", newline="")
    _attributes(ico, 0x2)                                    # hidden
    _attributes(ini, 0x2 | 0x4)                              # hidden, system
    _attributes(folder, 0x1)                                 # "read-only" on a folder only says: look at its desktop.ini
    _shell_changed(folder)
    return True


def dress_mix(file) -> bool:
    """macOS takes .lmm for the source code of a programming tool (Lex) and shows it so, whatever the app says about it: there
    each mix is given its icon itself (kept beside the file's contents, which stay the same)."""
    return sys.platform == "darwin" and enabled() and Path(file).is_file() and _mac_icon(icons() / "mix.icns", Path(file))


def _dress_mac(folder: Path) -> bool:
    return not (folder / "Icon\r").exists() and _mac_icon(icons() / "folder.icns", folder)


def _mac_icon(icon: Path, on: Path) -> bool:
    script = ("ObjC.import('AppKit'); function run(a) { const i = $.NSImage.alloc.initWithContentsOfFile(a[0]); "
              "return $.NSWorkspace.sharedWorkspace.setIconForFileOptions(i, a[1], 0); }")
    return _quiet(["osascript", "-l", "JavaScript", "-e", script, icon, on])


def _dress_linux(folder: Path) -> bool:
    d, png = folder / ".directory", folder / FOLDER_PNG
    if d.exists():
        if d.read_text(encoding="utf-8", errors="replace") != f"[Desktop Entry]\nIcon=./{OLD_PNG}\n":
            return False
        (folder / OLD_PNG).unlink(missing_ok=True)
    shutil.copyfile(icons() / "folder-256.png", png)
    d.write_text(f"[Desktop Entry]\nIcon=./{FOLDER_PNG}\n", encoding="utf-8")        # KDE (Steam Deck)
    if shutil.which("gio"):                                                         # GNOME and its relatives
        _quiet(["gio", "set", folder, "metadata::custom-icon", png.resolve().as_uri()])
    return True
