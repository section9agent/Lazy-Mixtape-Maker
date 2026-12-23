"""Draws the small pictures of the disc menu styles that the menu picker shows (assets/menus/thumbs).
Run it after changing a style:  python tools/make_menu_thumbs.py"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QPen  # noqa: E402

from lazy_mixtape_maker.disc import author, menus  # noqa: E402
from lazy_mixtape_maker.video import GLRenderer  # noqa: E402
from lazy_mixtape_maker.visuals import BUILTIN  # noqa: E402

W, H = 1536, 864


def main():
    out = menus.assets() / "thumbs"
    out.mkdir(exist_ok=True)
    menus.load_fonts()
    r = GLRenderer(W, H)
    t = np.arange(44100 * 20) / 44100
    music = np.stack([.3 * np.sin(2 * np.pi * 55 * t) + .1 * np.random.default_rng(1).standard_normal(len(t))] * 2).astype(np.float32)
    songs = [("A song", "Somebody")] * 12
    for key, st in menus.STYLES.items():
        c = menus.Choice(style=key, title="My Mixtape")
        m = menus.Menu(c, songs)
        b = author.Backdrop(c, (W, H), 30, 600, music, len(songs), BUILTIN["builtin:tunnel"], None, [], r)
        a = b.at(5.0, 150).astype(np.float32)

        def draw(p, m=m, key=key):
            m.static(p)
            for k in range(2):
                m.item(p, 0, k, "chosen" if k == 0 else "normal")
            if key == "own":                                      # a picture frame with a plus in it
                p.setPen(QPen(QColor(255, 255, 255, 190), 12, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
                p.drawRoundedRect(QRectF(1300, 330, 480, 380), 40, 40)
                p.setPen(QPen(QColor(255, 255, 255, 230), 22, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(1540, 440), QPointF(1540, 600))
                p.drawLine(QPointF(1460, 520), QPointF(1620, 520))
        o = menus.picture(draw, W, H).astype(np.float32)
        al = o[..., 3:] / 255
        im = Image.fromarray((a * (1 - al) + o[..., :3] * al + .5).astype(np.uint8)).resize((384, 216), Image.Resampling.LANCZOS)
        im.save(out / f"{key}.jpg", quality=86)
        print(key, (out / f"{key}.jpg").stat().st_size)
    r.release()


if __name__ == "__main__":
    main()
