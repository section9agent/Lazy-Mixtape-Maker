"""Make every icon, logo and picture of the app from the drawings in artwork/:  python tools/make_art.py [preview.png]

Needs cairosvg and Pillow. Writes the app's icon (packaging/icon.ico, icon.icns, assets/icon.png, icon_256.png), its logo, the
icons of its file types and of project folders (assets/icons), the parts of the render window (assets/render), the card and label
for real tapes (assets/tape), and the pictures of the Windows installer. Small sizes have drawings of their own (*-small.svg), so they stay readable in a list."""
import io
import struct
import sys
from pathlib import Path

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ART, ASSETS, PACK = ROOT / "artwork", ROOT / "lazy_mixtape_maker" / "assets", ROOT / "packaging"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256, 512)
KINDS = ("mix", "visualization", "mashup", "visuals", "analysis", "folder")


def draw(name: str, width: int) -> Image.Image:
    """Drawn four times as big (small ones) and scaled down: smoother edges than drawing it small."""
    k = 4 if width <= 256 else 1
    im = Image.open(io.BytesIO(cairosvg.svg2png(url=str(ART / f"{name}.svg"), output_width=width * k))).convert("RGBA")
    return im if k == 1 else im.convert("RGBa").resize((width, round(im.height / k)), Image.Resampling.LANCZOS).convert("RGBA")


def icon(name: str, size: int) -> Image.Image:
    return draw(f"{name}-small" if size <= 48 else name, size)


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


def icns(path, get):
    body = b""
    for kind, s in ((b"icp4", 16), (b"icp5", 32), (b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024), (b"ic11", 32), (b"ic12", 64),
                    (b"ic13", 256), (b"ic14", 512)):
        b = io.BytesIO(); get(s).save(b, "PNG")
        body += kind + struct.pack(">I", len(b.getvalue()) + 8) + b.getvalue()
    path.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)


def mac_app_icon(s: int) -> Image.Image:
    """macOS leaves a margin around the square of an app's icon."""
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    im = icon("app-icon", max(1, round(s * .82))); at = (s - im.width) // 2
    out.paste(im, (at, at))
    return out


def main():
    app = {s: icon("app-icon", s) for s in SIZES}
    ico(PACK / "icon.ico", [app[s] for s in SIZES if s <= 256])
    icns(PACK / "icon.icns", mac_app_icon)
    draw("app-icon", 1024).save(ASSETS / "icon.png", optimize=True)
    app[256].save(ASSETS / "icon_256.png", optimize=True)
    draw("logo-on-dark", 900).save(ASSETS / "logo.png", optimize=True)
    (ASSETS / "icons").mkdir(exist_ok=True)
    for n in KINDS:
        pics = {s: icon(f"file-{n}", s) for s in (*SIZES, 1024)}
        ico(ASSETS / "icons" / f"{n}.ico", [pics[s] for s in SIZES if s <= 256])
        icns(ASSETS / "icons" / f"{n}.icns", pics.get)
        for s in (48, 256):
            pics[s].save(ASSETS / "icons" / f"{n}-{s}.png", optimize=True)
    (ASSETS / "render").mkdir(exist_ok=True)
    for f in sorted((ART / "render").glob("*.svg")):
        unit = draw(f"render/{f.stem}", 1000)
        w = float(f.read_text(encoding="utf-8").split('width="')[1].split('"')[0])
        unit.resize((round(w * 2.4), round(w * 2.4 * unit.height / unit.width)), Image.Resampling.LANCZOS).save(ASSETS / "render" / f"{f.stem}.png", optimize=True)
    (ASSETS / "tape").mkdir(exist_ok=True)
    for n in ("jcard", "label"):                                  # (at the size they're printed: 300 dots to the inch)
        draw(f"tape-{n}", {"jcard": 2022, "label": 1110}[n]).convert("RGB").save(ASSETS / "tape" / f"{n}.png", optimize=True)
    draw("installer-side", 164 * 4).convert("RGB").save(PACK / "installer" / "side.png", optimize=True)
    app[256].save(PACK / "installer" / "top.png", optimize=True)
    if len(sys.argv) > 1:
        names = ["app-icon", *(f"file-{n}" for n in KINDS)]
        W = len(names) * 290 + 30
        sheet = Image.new("RGB", (W, 760), (245, 246, 250))
        sheet.paste((32, 33, 38), (0, 380, W, 760))
        for half in (0, 380):
            for i, n in enumerate(names):
                x = 30 + i * 290
                sheet.paste(icon(n, 256), (x, half + 20), icon(n, 256))
                for s, dx in ((64, 0), (48, 74), (32, 132), (24, 174), (16, 208)):
                    sheet.paste(icon(n, s), (x + dx, half + 300), icon(n, s))
        sheet.save(sys.argv[1])


if __name__ == "__main__":
    main()
