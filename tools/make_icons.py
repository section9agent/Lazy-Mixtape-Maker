"""Draw the icons of the app's own file types and of project folders:  python tools/make_icons.py [preview.png]

Needs cairocffi and Pillow. Writes lazy_mixtape_maker/assets/filetypes/<name>.ico, .icns and <name>-<size>.png. Every
size is drawn for itself: small ones leave out the fine parts, so they stay readable in a list."""
import io
import math
import struct
import sys
from pathlib import Path

import cairocffi as cairo
from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "lazy_mixtape_maker" / "assets" / "filetypes"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256, 512)
CYAN, PINK, YELLOW, WHITE, INK = (.10, .93, .97), (1., .22, .66), (1., .80, .22), (.98, .97, 1.), (.10, .06, .20)


def rounded(c, x, y, w, h, r):
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0); c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi); c.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    c.close_path()


def shade(x0, y0, x1, y1, *stops):
    g = cairo.LinearGradient(x0, y0, x1, y1)
    for i, s in enumerate(stops):
        g.add_color_stop_rgba(i / (len(stops) - 1), *s, *(() if len(s) == 4 else (1,)))
    return g


# ---------------------------------------------------------------- the pictures: drawn around (0, 0), about 100 wide
def cassette(c, small, body=WHITE, dark=INK):
    rounded(c, -50, -32, 100, 64, 9); c.set_source_rgb(*body); c.fill()
    c.set_source_rgb(*dark)
    if small:
        for x in (-22, 22):
            c.arc(x, 0, 15, 0, 7); c.fill()
        return
    rounded(c, -41, -23, 82, 21, 4); c.fill()
    c.set_source(shade(-36, 0, 36, 0, CYAN, PINK)); c.rectangle(-35, -15, 70, 5); c.fill()
    for x in (-20, 20):
        c.set_source_rgb(*dark); c.arc(x, 14, 11, 0, 7); c.fill()
        c.set_source_rgb(*body); c.arc(x, 14, 4.6, 0, 7); c.fill()
    c.set_source_rgb(*dark); c.move_to(-11, 32); c.line_to(-7, 27); c.line_to(7, 27); c.line_to(11, 32); c.close_path(); c.fill()


def screen(c, small):
    """A film frame with a play button (a video for a finished mixtape)."""
    rounded(c, -50, -36, 100, 72, 9); c.set_source_rgb(*WHITE); c.fill()
    if not small:
        c.set_source_rgb(*INK)
        for k in range(6):
            for y in (-31, 24):
                rounded(c, -43 + k * 15.4, y, 9, 7, 2); c.fill()
        c.rectangle(-50, -19, 100, 38); c.fill()
        c.set_source(shade(0, -18, 0, 18, YELLOW, PINK))
        c.move_to(-11, -14); c.line_to(16, 0); c.line_to(-11, 14); c.close_path(); c.fill()
    else:
        c.set_source_rgb(*INK); c.move_to(-15, -22); c.line_to(25, 0); c.line_to(-15, 22); c.close_path(); c.fill()


def two_waves(c, small):
    """Two songs' waves running into each other (a mashup)."""
    n, w = (5, 13) if small else (11, 5.4)
    for color, phase, up in ((CYAN, 0.0, True), (WHITE, 1.7, False)):
        for i in range(n):
            x = (i - (n - 1) / 2) * 100 / n
            h = 8 + 30 * abs(math.sin(i * (1.9 if small else .83) + phase))
            rounded(c, x - w / 2, -2 - h if up else 2, w, h, min(w, h) / 2.2); c.set_source_rgb(*color); c.fill()


def spiral(c, small):
    """A kaleidoscope flower (a backup of visuals)."""
    n = 6 if small else 12
    for ring, (r, size) in enumerate(((31, 14),) if small else ((36, 9), (21, 7.5))):
        for i in range(n if ring == 0 else 8):
            a = 2 * math.pi * i / (n if ring == 0 else 8) + ring * .35
            c.save(); c.rotate(a); c.translate(r, 0); c.scale(1.35, 1)
            c.arc(0, 0, size, 0, 7); c.restore()
            c.set_source_rgb(*((WHITE, YELLOW)[i % 2] if ring == 0 else CYAN)); c.fill()
    c.arc(0, 0, 11 if small else 7.5, 0, 7); c.set_source_rgb(*WHITE); c.fill()


def lens(c, small):
    """A wave under a magnifying glass (a song's saved analysis)."""
    n, w = (4, 14) if small else (9, 6)
    for i in range(n):
        x = (i - (n - 1) / 2) * (92 / n)
        h = 16 + 46 * abs(math.sin(i * 1.25 + .6))
        rounded(c, x - w / 2, -h / 2, w, h, w / 2.2); c.set_source_rgb(*WHITE); c.fill()
    r = 24 if small else 21
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_source_rgb(*INK); c.set_line_width(17 if small else 13); c.move_to(24, 22); c.line_to(44, 42); c.stroke()
    c.arc(8, 6, r + 3, 0, 7); c.fill()
    c.set_source_rgb(*CYAN); c.set_line_width(9 if small else 6)
    c.move_to(8 + r * .75, 6 + r * .75); c.line_to(44, 42); c.stroke()
    c.arc(8, 6, r, 0, 7); c.stroke()
    if not small:
        for x, h in ((-1, 12), (8, 24), (17, 15)):
            rounded(c, x - 2.6, 6 - h / 2, 5.2, h, 2.4); c.set_source_rgb(*YELLOW); c.fill()


KINDS = {                      # name: (picture, background from top left to bottom right)
    "mix": (cassette, ((.16, .20, .95), (.55, .12, .90), (.98, .16, .62))),
    "visualization": (screen, ((.03, .45, .62), (.10, .22, .78), (.42, .10, .74))),
    "mashup": (two_waves, ((.98, .30, .36), (.90, .12, .55), (.42, .10, .74))),
    "visuals": (spiral, ((.36, .08, .66), (.72, .10, .72), (1., .45, .30))),
    "analysis": (lens, ((.10, .32, .42), (.10, .46, .56), (.16, .30, .70))),
}


def page(c, name, s):
    """A sheet with a turned corner, on a 256 grid."""
    picture, colors = KINDS[name]
    small = s <= 24
    x0, x1, y0, y1, r, fold = (22, 234, 4, 252, 22, 66) if small else (34, 222, 8, 248, 18, 54)

    def sheet():
        c.new_path(); c.move_to(x0 + r, y0); c.line_to(x1 - fold, y0); c.line_to(x1, y0 + fold); c.line_to(x1, y1 - r)
        c.arc(x1 - r, y1 - r, r, 0, math.pi / 2); c.arc(x0 + r, y1 - r, r, math.pi / 2, math.pi)
        c.arc(x0 + r, y0 + r, r, math.pi, 1.5 * math.pi); c.close_path()
    if s >= 48:
        for k in range(5):
            c.save(); c.translate(0, 1.2 + k * .8); sheet(); c.set_source_rgba(0, 0, .08, .10); c.set_line_width(k * 1.6); c.stroke(); c.restore()
    sheet(); c.set_source(shade(x0, y0, x1, y1, *colors)); c.fill()
    if s >= 48:                                              # a synthwave floor at the foot of the page
        c.save(); sheet(); c.clip()
        c.set_source_rgba(1, 1, 1, .20); c.set_line_width(1.6)
        top = 198
        for k in range(7):
            y = top + (y1 - top) * (k / 6) ** 1.8
            c.move_to(x0, y); c.line_to(x1, y); c.stroke()
        for k in range(-7, 8):
            c.move_to(128 + k * 11, top); c.line_to(128 + k * 34, y1); c.stroke()
        c.restore()
        sheet(); c.set_source_rgba(1, 1, 1, .35); c.set_line_width(2); c.stroke()
    c.new_path(); c.move_to(x1 - fold, y0); c.line_to(x1 - fold, y0 + fold - 10); c.arc_negative(x1 - fold + 10, y0 + fold - 10, 10, math.pi, math.pi / 2)
    c.line_to(x1, y0 + fold); c.close_path(); c.set_source(shade(x1 - fold, y0 + fold, x1 - fold / 2, y0 + fold / 2, (.86, .84, 1.), (1., 1., 1.))); c.fill()
    c.save()
    c.translate(128, 158 if small else 128)
    k = 1.82 if small else 1.5
    c.scale(k, k)
    if not small:
        c.push_group(); picture(c, small); g = c.pop_group()        # a soft shadow keeps it off the background
        for d in (1.5, 3):
            c.save(); c.translate(0, d); c.set_source_rgba(.05, 0, .15, .25); c.mask(g); c.restore()
        c.set_source(g); c.paint()
    else:
        picture(c, small)
    c.restore()


def folder(c, s):
    small = s <= 24
    back = shade(0, 30, 0, 226, (.30, .20, .95), (.60, .10, .80))
    rounded(c, 14, 36, 104, 80, 16); c.set_source(back); c.fill()
    rounded(c, 14, 58, 228, 166, 16); c.set_source(back); c.fill()
    if not small:                                                   # an edge of paper between back and front
        rounded(c, 28, 74, 200, 90, 8); c.set_source_rgb(*WHITE); c.fill()
    y = 78 if small else 92
    rounded(c, 14, y, 228, 226 - y, 16); c.set_source(shade(14, y, 242, 226, (.13, .30, 1.), (.62, .16, .95), (1., .22, .62))); c.fill()
    if s >= 48:
        c.save(); rounded(c, 14, y, 228, 226 - y, 16); c.clip()
        c.set_source_rgba(1, 1, 1, .20); c.set_line_width(1.6)
        for k in range(6):
            yy = 190 + 36 * (k / 5) ** 1.7
            c.move_to(14, yy); c.line_to(242, yy); c.stroke()
        for k in range(-8, 9):
            c.move_to(128 + k * 13, 190); c.line_to(128 + k * 32, 226); c.stroke()
        c.restore()
        rounded(c, 15, y + 1, 226, 224 - y, 15); c.set_source_rgba(1, 1, 1, .4); c.set_line_width(2); c.stroke()
    c.save(); c.translate(128, 152 if small else 154); k = 1.62 if small else 1.22; c.scale(k, k); cassette(c, small); c.restore()


def draw(name, s) -> Image.Image:
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, s, s)
    c = cairo.Context(surf)
    c.scale(s / 256, s / 256)
    folder(c, s) if name == "folder" else page(c, name, s)
    b = io.BytesIO(); surf.write_to_png(b); b.seek(0)
    return Image.open(b).convert("RGBA")


def ico(path, pics):
    """Every size as its own drawing (small ones as plain bitmaps, which all of Windows reads)."""
    blobs = []
    for im in pics:
        b = io.BytesIO()
        if im.width >= 256:
            im.save(b, "PNG")
        else:
            w = im.width
            px = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
            row = (w + 31) // 32 * 4
            b.write(struct.pack("<IiiHHIIiiII", 40, w, w * 2, 1, 32, 0, len(px) + row * w, 0, 0, 0, 0) + px + bytes(row * w))
        blobs.append(b.getvalue())
    out, at = struct.pack("<HHH", 0, 1, len(pics)), 6 + 16 * len(pics)
    for im, b in zip(pics, blobs):
        out += struct.pack("<BBBBHHII", im.width % 256, im.width % 256, 0, 0, 1, 32, len(b), at)
        at += len(b)
    path.write_bytes(out + b"".join(blobs))


def icns(path, by_size):
    body = b""
    for kind, s in ((b"icp4", 16), (b"icp5", 32), (b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic11", 32), (b"ic12", 64), (b"ic13", 256)):
        b = io.BytesIO(); by_size[s].save(b, "PNG")
        body += kind + struct.pack(">I", len(b.getvalue()) + 8) + b.getvalue()
    path.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    names = [*KINDS, "folder"]
    all_ = {n: {s: draw(n, s) for s in SIZES} for n in names}
    for n, pics in all_.items():
        ico(OUT / f"{n}.ico", [pics[s] for s in SIZES if s <= 256])
        icns(OUT / f"{n}.icns", pics)
        for s in (48, 256):
            pics[s].save(OUT / f"{n}-{s}.png", optimize=True)
    if len(sys.argv) > 1:
        W = 6 * 290 + 30
        sheet = Image.new("RGB", (W, 900), (245, 246, 250))
        sheet.paste((32, 33, 38), (0, 450, W, 900))
        for half in (0, 450):
            for i, n in enumerate(names):
                x = 30 + i * 290
                sheet.paste(all_[n][256], (x, half + 20), all_[n][256])
                for s, dx in ((64, 0), (48, 74), (32, 132), (24, 174), (16, 208)):
                    sheet.paste(all_[n][s], (x + dx, half + 310), all_[n][s])
                big = all_[n][16].resize((48, 48), Image.Resampling.NEAREST)
                sheet.paste(big, (x + 60, half + 385), big)
        sheet.save(sys.argv[1])


if __name__ == "__main__":
    main()
