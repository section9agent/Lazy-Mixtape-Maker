"""Draw the pictures of the Windows installer:  python tools/make_installer_art.py

Needs cairocffi and Pillow. Writes packaging/installer/side.png (the first and last page) and top.png (the others)."""
import io
import math
import random
import sys
from pathlib import Path

import cairocffi as cairo
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_icons import CYAN, PINK, YELLOW, cassette, rounded, shade  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packaging" / "installer"
FONTS = ROOT / "lazy_mixtape_maker" / "assets" / "menus" / "fonts"


def picture(surf) -> Image.Image:
    b = io.BytesIO(); surf.write_to_png(b); b.seek(0)
    return Image.open(b).convert("RGBA")


def side(k=4) -> Image.Image:
    W, H, floor = 164, 314, 204                       # (Inno Setup's page is 164 x 314, drawn four times as big)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * k, H * k)
    c = cairo.Context(surf); c.scale(k, k)
    c.set_source(shade(0, 0, 0, floor, (.05, .03, .16), (.20, .06, .38), (.62, .12, .56))); c.rectangle(0, 0, W, H); c.fill()
    rnd = random.Random(7)
    for _ in range(70):
        c.arc(rnd.uniform(0, W), rnd.uniform(0, 120), rnd.uniform(.2, .75), 0, 7); c.set_source_rgba(1, 1, 1, rnd.uniform(.25, .9)); c.fill()
    r, cy = 54, 158                                    # the sun, cut into stripes
    c.save(); c.rectangle(0, 0, W, floor); c.clip()
    y, bars = cy - r, []
    for i in range(7):
        bars.append((cy + 2 + i * 9.2, 1.2 + i * .75))
    c.arc(W / 2, cy, r, 0, 7); c.clip()
    c.set_source(shade(0, cy - r, 0, cy + r, YELLOW, (1., .45, .35), PINK)); c.paint()
    c.set_source(shade(0, 0, 0, floor, (.05, .03, .16), (.20, .06, .38), (.62, .12, .56)))
    for by, bh in bars:
        c.rectangle(0, by, W, bh); c.fill()
    c.restore()
    c.set_source(shade(0, floor, 0, H, (.16, .03, .30), (.03, .02, .10))); c.rectangle(0, floor, W, H - floor); c.fill()
    c.set_line_width(.8)
    for i in range(12):
        yy = floor + (H - floor) * (i / 11) ** 2.1
        c.set_source_rgba(*CYAN, .25 + .5 * i / 11); c.move_to(0, yy); c.line_to(W, yy); c.stroke()
    for i in range(-14, 15):
        c.set_source(shade(0, floor, 0, H, (*CYAN, .15), (*CYAN, .75))); c.move_to(W / 2 + i * 9, floor); c.line_to(W / 2 + i * 52, H); c.stroke()
    c.set_source_rgba(*PINK, .9); c.set_line_width(1.3); c.move_to(0, floor); c.line_to(W, floor); c.stroke()
    c.save(); c.translate(W / 2, 160); c.scale(.92, .92)
    c.push_group(); cassette(c, False); g = c.pop_group()
    for d in (2, 4):
        c.save(); c.translate(0, d); c.set_source_rgba(.05, 0, .15, .35); c.mask(g); c.restore()
    c.set_source(g); c.paint(); c.restore()
    im = picture(surf)
    f = ImageFont.truetype(str(FONTS / "MrDafoe-Regular.ttf"), 32 * k)
    lines = [(t, ((W * k - f.getlength(t)) / 2, y * k)) for t, y in (("Lazy", 14), ("Mixtape", 40), ("Maker", 66))]
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    for t, at in lines:
        ImageDraw.Draw(glow).text(at, t, font=f, fill=(255, 60, 180, 255))
    glow = glow.filter(ImageFilter.GaussianBlur(3 * k))
    im = Image.alpha_composite(Image.alpha_composite(im, glow), glow)
    for t, at in lines:
        ImageDraw.Draw(im).text(at, t, font=f, fill=(255, 235, 250))
    return im.convert("RGB")


def top() -> Image.Image:
    return Image.open(ROOT / "lazy_mixtape_maker" / "assets" / "icon_256.png").convert("RGBA")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    side().save(OUT / "side.png", optimize=True)
    top().save(OUT / "top.png", optimize=True)


if __name__ == "__main__":
    main()
