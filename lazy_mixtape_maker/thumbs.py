"""Small pictures of the visuals, kept on the disk so that each one is only ever drawn once.

A picture's file is named after everything that decides how the visual looks (its code, its settings, which of its
files are missing), so changing a visual simply makes a new one."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from . import prefs
from .visuals import Shader, data_dir

SIZE = (256, 144)
AT = 4.0                       # seconds into the visual
VERSION = 1                    # goes up when visuals start being drawn differently
KEEP = 2000                    # pictures (about 10 KB each)


def folder() -> Path:
    return data_dir() / "thumbnails"


def file_for(sh: Shader) -> Path:
    look = [VERSION, SIZE, AT, sh.kind, sh.source, sh.passes, sorted({m[3] for m in sh.missing_media()}),
            bool(prefs.get("auto_input"))]
    return folder() / (hashlib.sha1(json.dumps(look, default=str).encode()).hexdigest()[:24] + ".jpg")


def load(sh: Shader) -> np.ndarray | None:
    """The picture (h, w, 3), if it has been drawn before."""
    f = file_for(sh)
    if not f.is_file():
        return None
    from PIL import Image
    try:
        with Image.open(f) as im:
            a = np.array(im.convert("RGB"))
    except (OSError, ValueError):
        return None
    return a if a.shape == (SIZE[1], SIZE[0], 3) else None


def save(sh: Shader, frame: np.ndarray) -> None:
    from PIL import Image
    f = file_for(sh)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        part = f.with_suffix(".part")
        Image.fromarray(frame).save(part, "JPEG", quality=88)
        part.replace(f)
    except (OSError, ValueError):
        pass


def tidy() -> None:
    """Only so many are kept: the oldest go (they're drawn again if they're wanted)."""
    try:
        files = sorted(folder().glob("*.jpg"), key=lambda p: p.stat().st_mtime)
        for f in files[:-KEEP] if len(files) > KEEP else []:
            f.unlink(missing_ok=True)
    except OSError:
        pass
