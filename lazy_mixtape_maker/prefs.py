"""App-wide preferences kept in a small JSON file next to the saved visuals."""
from __future__ import annotations

import builtins
import json

from .visuals import data_dir

_DEFAULTS = {"show_overlay": True, "auto_update": True,
             "copy_songs": True,
             "auto_input": True}      # visuals that want a mouse or keyboard get them played in time with the music     # saving a mix copies its songs into the project folder (songs/)     # cover art + artist + title on every video, until switched off


def _file():
    return data_dir() / "preferences.json"


def load() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key: str):
    return load().get(key, _DEFAULTS.get(key))


def set(key: str, value) -> None:  # noqa: A001
    d = load()
    d[key] = value
    f = _file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, indent=1), encoding="utf-8")
    except OSError:
        pass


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
