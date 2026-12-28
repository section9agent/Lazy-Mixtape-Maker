"""App-wide preferences kept in a small JSON file next to the saved visuals."""
from __future__ import annotations

import builtins
import copy
import json

from .visuals import data_dir

_DEFAULTS = {"show_overlay": True, "auto_update": True,
             "copy_songs": True,
             "file_icons": True,          # the app's own files and project folders have its icons, and open with it
             "auto_input": True}      # visuals that want a mouse or keyboard get them played in time with the music     # saving a mix copies its songs into the project folder (songs/)     # cover art + artist + title on every video, until switched off


def _file():
    return data_dir() / "preferences.json"


_read: dict = {}                 # the file as last read, and its time stamp then


def _now() -> dict:
    """What's in the file (read again only when it has changed: some settings are looked at many times a second)."""
    f = _file()
    try:
        s = f.stat()
        stamp = (str(f), s.st_mtime_ns, s.st_size)
        if _read.get("stamp") != stamp:
            d = json.loads(f.read_text(encoding="utf-8"))
            _read.update(stamp=stamp, value=d if isinstance(d, dict) else {})
        return _read["value"]
    except (OSError, ValueError):
        _read.clear()
        return {}


def load() -> dict:
    return copy.deepcopy(_now())


def get(key: str):
    return copy.deepcopy(_now().get(key, _DEFAULTS.get(key)))


def set(key: str, value) -> None:  # noqa: A001
    d = load()
    d[key] = value
    f = _file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, indent=1), encoding="utf-8")
    except OSError:
        pass
    _read.clear()


_avoid_cache: dict = {}


def avoid() -> builtins.set:
    """Transitions and effects never to use when the app chooses: "tr:<audio transition>", "fx:<effect>",
    "vtr:<video transition>"."""
    f = _file()
    try:
        stamp = f.stat().st_mtime_ns
    except OSError:
        stamp = None
    if _avoid_cache.get("stamp", "x") != stamp:
        _avoid_cache.update(stamp=stamp, value=builtins.set(get("avoid") or []))
    return builtins.set(_avoid_cache["value"])


def set_avoid(keys) -> None:
    set("avoid", sorted(keys))
    _avoid_cache.clear()


def overlay_enabled() -> bool:
    """The master switch: when off, no video shows the cover / artist / title card."""
    return bool(get("show_overlay"))


def copy_songs() -> bool:
    """Saving a mix copies its songs into its project folder, so the project has everything it needs."""
    return bool(get("copy_songs"))
