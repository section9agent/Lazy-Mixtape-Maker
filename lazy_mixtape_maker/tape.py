"""A mix on real cassettes: how its songs go on the sides, the audio of each side, and the card and labels to print.

A side ends with a whole song. The blend that would have been there is left out: the song before it plays to its own end, and
the one after it starts the next side from its own beginning. When a tape is full, the mix goes on on another one."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .audio_io import SR
from .plan import MixPlan, timeline

LENGTHS = (60, 90)                          # minutes, both sides together
CYAN, PINK, CORAL, WHITE, NIGHT, ICE, GREY = "#19C8D8", "#FF2E88", "#FF8A5C", "#FFFFFF", "#141029", "#CFEAF7", "#A9A3C6"


def letter(k: int) -> str:
    """A, B, C … Z, AA, AB …"""
    s = ""
    k += 1
    while k:
        k, r = divmod(k - 1, 26)
        s = chr(65 + r) + s
    return s


@dataclass
class Side:
    letter: str
    plan: MixPlan | None                    # None: nothing on it (the mix ended on the tape's first side)
    first: int = 0                          # its first song's place in the mix
    songs: list = field(default_factory=list)          # [(title, artist)]
    seconds: float = 0.0
    too_long: bool = False                  # one song that's longer than the side: it's faded out at the end

    @property
    def time(self) -> str:
        s = int(round(self.seconds))
        return f"{s // 60}:{s % 60:02d}" if self.plan else "blank"


@dataclass
class Tapes:
    name: str
    minutes: int
    sides: list

    @property
    def count(self) -> int:
        return (len(self.sides) + 1) // 2

    def tape(self, k: int) -> list:
        return self.sides[2 * k:2 * k + 2]


def cut_out(plan: MixPlan, lib: dict, i: int, j: int) -> MixPlan:
    """Songs i..j of the mix (j included) as a mix of their own, with no trace of the blends to the ones around them."""
    p = MixPlan(plan.settings, plan.master_bpm, plan.tracks[i:j + 1], plan.transitions)
    p = MixPlan.from_dict(p.to_dict())
    inside = {t.uid for t in p.tracks}
    p.transitions = [t for t in p.transitions if t.from_uid in inside and t.to_uid in inside]
    whole = plan.settings.mode != "clips"                         # (a mix of short clips keeps its clips)
    if i > 0:
        a, an = p.tracks[0], lib[p.tracks[0].song_id]
        a.rate_in = 0.0
        a.effects = [e for e in a.effects if e.anchor != "start"]
        if whole:
            a.src_start = max(0.0, an.audio_start - 0.05)
    if j < len(plan.tracks) - 1:
        b, an = p.tracks[-1], lib[p.tracks[-1].song_id]
        b.rate_out = 0.0
        b.effects = [e for e in b.effects if e.anchor != "end"]
        if whole:
            b.src_end = max(b.src_start + 1.0, min(an.duration or an.audio_end, an.audio_end + 3.0))
    return p


def split(plan: MixPlan, lib: dict, minutes: int = 90, name: str = "Untitled mixtape") -> Tapes:
    """Fill side after side with as many whole songs as fit."""
    if not plan.tracks:
        raise ValueError("The mix has no songs")
    room, n = minutes * 30.0, len(plan.tracks)
    sides, i = [], 0
    while i < n:
        def long(j, i=i):
            p = cut_out(plan, lib, i, j)
            return p, timeline(p)[-1].end / SR
        best = long(i)
        j = i
        while j + 1 < n:
            more = long(j + 1)
            if more[1] > room:
                break
            best, j = more, j + 1
        p, sec = best
        songs = [(lib[t.song_id].title or "Untitled", lib[t.song_id].artist or "") for t in p.tracks]
        sides.append(Side(letter(len(sides)), p, i, songs, min(sec, room), sec > room))
        i = j + 1
    if len(sides) % 2:
        sides.append(Side(letter(len(sides)), None, n))
    return Tapes(name, minutes, sides)


# ------------------------------------------------------------------------ what's printed (300 dots to the inch)
CARD_H, FLAP, SPINE, COVER, INSIDE, BLEED = 1198, 299, 150, 769, 766, 19
X_SPINE, X_COVER, X_INSIDE, CARD_W = FLAP, FLAP + SPINE, FLAP + SPINE + COVER, FLAP + SPINE + COVER + INSIDE
MARGIN = 75                                                       # white paper around the card, with the marks to cut and fold at
LABEL = (1110, 530)
HOLE = (210, 224, 886, 378)                                       # the window (its ends are round)
_FONTS = {"black": "render/Archivo-Black.ttf", "bold": "tape/Archivo-SemiBold.ttf", "medium": "tape/Archivo-Medium.ttf", "wide": "tape/Archivo-Wide.ttf"}


def _assets() -> Path:
    from .milkdrop import assets_dir
    return assets_dir().parent


@lru_cache(maxsize=512)
def _type(font: str, size: int):
    from .lettering import Lettering
    return Lettering(size, font != "medium", _assets() / _FONTS[font])


def _wide(text: str, font: str, size: float = 100.0) -> float:
    return _type(font, 100).width(text) * size / 100.0


def _fit(text: str, font: str, width: float, most: float, least: float = 1.0) -> float:
    return max(least, min(most, 100.0 * width / max(1.0, _wide(text, font))))


class _Page:
    def __init__(self, im):
        from PIL import ImageDraw
        self.im, self.d = im, ImageDraw.Draw(im)

    def text(self, t, x, y, size, font="bold", color=WHITE, end="left", width=None):
        """y: the line the letters stand on."""
        f = _type(font, max(1, round(size)))
        if width:
            t = f.fit(t, width)
        x -= {"left": 0, "right": f.width(t), "middle": f.width(t) / 2}[end]
        f.draw(self.d, (x, y - f.ascent), t, color)

    def pill(self, x, y, w, h, r, color):
        from PIL import Image, ImageDraw
        m = Image.new("L", (int(w * 4), int(h * 4)), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), r * 4, 255)
        self.im.paste(color, (int(x), int(y)), m.resize((int(w), int(h)), Image.Resampling.LANCZOS))


def _lines(name: str, w: float, h: float, most: int = 4, lead: float = 1.02, big: float = 170) -> tuple[float, list]:
    """The name over as many lines as makes it biggest."""
    words = name.split() or [name or " "]
    if len(words) > 12:
        words = words[:12]
        words[-1] += "…"

    def ways(ws, n):
        if n == 1:
            return [[" ".join(ws)]]
        return [[" ".join(ws[:i]), *r] for i in range(1, len(ws) - n + 2) for r in ways(ws[i:], n - 1)]
    best = None
    for n in range(1, min(most, len(words)) + 1):
        for ls in ways(words, n):
            s = min(min(_fit(x, "black", w, big) for x in ls), h / n / lead)
            if best is None or s > best[0]:
                best = (s, ls)
    return best


def _of(t: Tapes, k: int) -> str:
    return f"Tape {k + 1} of {t.count}" if t.count > 1 else ""


def _songs(p: _Page, sides: list, x: float, y: float, w: float, h: float):
    """The songs of both sides, one above the other, as big as there's room for."""
    cols = 1
    while True:                                                   # (a lot of songs: side by side)
        rows = sum(max(1, -(-len(s.songs) // cols)) for s in sides)
        high = min(58.0, (h - len(sides) * 74 - 36) / rows)
        if high >= 27 or cols == 3:
            break
        cols += 1
    size, cw = high * .62, (w - 28 * (cols - 1)) / cols
    for s in sides:
        p.text(f"Side {s.letter}", x, y + 40, 44, "black")
        p.text(s.time, x + w, y + 40, 28, "bold", WHITE, "right")
        for i, c in enumerate((PINK, CORAL, CYAN)):
            p.d.rectangle((round(x + i * w / 3), y + 54, round(x + (i + 1) * w / 3) - 1, y + 59), fill=c)
        y += 74
        each = max(1, -(-len(s.songs) // cols))
        for i, (title, artist) in enumerate(s.songs):
            cx, base = x + (i // each) * (cw + 28), y + (i % each) * high + high * .7
            num = 34 if cols == 1 else size * 1.35
            p.text(str(i + 1), cx + num, base, size, "bold", PINK, "right")
            left = cx + num + size * .5
            aw = 0
            if artist and cols < 3:                               # (all of it, unless the title needs the room)
                spare = cx + cw - left - 20 - _type("bold", max(1, round(size))).width(title)
                aw = min(_type("medium", max(1, round(size * .8))).width(artist), max(cw * .36, spare))
            p.text(title, left, base, size, "bold", WHITE, width=cx + cw - left - (aw + 20 if aw else 0))
            if aw:
                p.text(artist, cx + cw, base, size * .8, "medium", GREY, "right", width=aw + 1)
        y += each * high + 36


def jcard(t: Tapes, k: int, marks: bool = True):
    """The card of tape k (from 0) as a picture: back flap, spine, cover, inside. marks: with paper around it and marks where to
    cut and fold; otherwise just the card."""
    from PIL import Image
    big = Image.open(_assets() / "tape" / "jcard.png").convert("RGB")
    im = big.crop((BLEED, BLEED, BLEED + CARD_W, BLEED + CARD_H))
    p, sides, of = _Page(im), t.tape(k), _of(t, k)
    # the cover
    size, lines = _lines(t.name, COVER - 110, 470)
    for i, ln in enumerate(lines):
        p.text(ln, X_COVER + 52, 70 + size * .78 + i * size * 1.02, size, "black")
    if of:
        y = 70 + len(lines) * size * 1.02 + 26
        p.pill(X_COVER + 55, y, _wide(of, "bold", 40) + 44, 66, 8, PINK)
        p.text(of, X_COVER + 77, y + 47, 40, "bold", NIGHT)
    # the spine: read from top to bottom, as on a shelf
    strip = Image.new("RGB", (CARD_H, SPINE), "#0D0A1C")
    s = _Page(strip)
    size = _fit(t.name, "black", CARD_H - 90 - 230 - (250 if of else 60), 78, 26)
    s.text(t.name, 45 + 236, SPINE / 2 + size * .35, size, "black", width=CARD_H - 90 - 230 - (250 if of else 60))
    if of:
        s.text(of, CARD_H - 45, SPINE / 2 + 14, 42, "bold", PINK, "right")
    im.paste(strip.crop((250, 0, CARD_H, SPINE)).transpose(Image.Transpose.ROTATE_270), (X_SPINE, 250))
    # the back flap
    p.text(str(t.minutes), 38, 330, 150, "wide")
    p.text("minutes", 44, 376, 34, "bold", CYAN)
    for i, sd in enumerate(sides):
        p.text(f"Side {sd.letter}", 44, 460 + i * 50, 32)
        p.text(sd.time, 256, 460 + i * 50, 32, "medium", WHITE, "right")
    _songs(p, sides, X_INSIDE + 44, 46, INSIDE - 88, CARD_H - 80)
    if not marks:
        return im
    big.paste(im, (BLEED, BLEED))
    page = Image.new("RGB", (CARD_W + 2 * MARGIN, CARD_H + 2 * MARGIN), "white")
    page.paste(big, (MARGIN - BLEED, MARGIN - BLEED))
    d = _Page(page).d
    a, b, x1, y1 = 8, MARGIN - BLEED - 12, MARGIN + CARD_W, MARGIN + CARD_H
    for x in (MARGIN, x1):                                        # solid: cut
        d.line((x, a, x, b), "black", 3); d.line((x, page.height - b, x, page.height - a), "black", 3)
    for y in (MARGIN, y1):
        d.line((a, y, b, y), "black", 3); d.line((page.width - b, y, page.width - a, y), "black", 3)
    for x in (X_SPINE, X_COVER, X_INSIDE):                        # dashed: fold
        for o in range(a, b - 5, 14):
            d.line((MARGIN + x, o, MARGIN + x, o + 7), "#808080", 3)
            d.line((MARGIN + x, page.height - o, MARGIN + x, page.height - o - 7), "#808080", 3)
    return page


def label(t: Tapes, i: int):
    """The label of side i, with the hole for the window left clear."""
    from PIL import Image, ImageDraw
    im = Image.open(_assets() / "tape" / "label.png").convert("RGB")
    p, sd, of = _Page(im), t.sides[i], _of(t, i // 2)
    p.text(sd.letter, 102, 128, _fit(sd.letter, "black", 96, 104), "black", NIGHT, "middle")
    size = _fit(t.name, "black", 860, 74, 32)
    p.text(t.name, 190, 92 + size * .1, size, "black", width=870)
    p.text(sd.time + ("\u2003" + of if of else ""), 190, 148, 36, "bold", ICE)
    p.text(str(t.minutes), 1062, 500, 92, "wide", WHITE, "right")
    m = Image.new("L", (LABEL[0] * 4, LABEL[1] * 4), 255)
    x0, y0, x1, y1 = (v * 4 for v in HOLE)
    ImageDraw.Draw(m).rounded_rectangle((x0, y0, x1, y1), (y1 - y0) // 2, 0)
    im.putalpha(m.resize(LABEL, Image.Resampling.LANCZOS))
    return im


# ------------------------------------------------------------------------ making the files
def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", name).strip(" .")[:80] or "Mixtape"


def save(t: Tapes, lib: dict, paths: dict, folder, ext: str | None = ".wav", quality: str | None = None, progress=None) -> dict:
    """Make a folder in `folder` with an audio file for each side, a card for each tape and a label for each side. ext None: only what's
    printed. -> {folder, audio: [...], cards: [...], labels: [...], notes}"""
    from .render import save_mix
    say = progress or (lambda *_: None)
    base = _safe(t.name)
    out = Path(folder) / f"{base} ({t.minutes}-minute tape{'s' if t.count > 1 else ''})"
    n = 2
    while out.exists():
        out = out.with_name(f"{out.name.removesuffix(f' {n - 1}')} {n}")
        n += 1
    out.mkdir(parents=True)
    res: dict = {"folder": str(out), "audio": [], "cards": [], "labels": [], "notes": []}
    try:
        text = []
        for i, s in enumerate(t.sides):
            if i % 2 == 0 and t.count > 1:
                text += [_of(t, i // 2), ""]
            text += [f"Side {s.letter}   {s.time}", *(f"{j + 1:3d}. {a + ' - ' if a else ''}{b}" for j, (b, a) in enumerate(s.songs)), ""]
        (out / "Track list.txt").write_text(f"{t.name}\n\n" + "\n".join(text), encoding="utf-8")
        for k in range(t.count):
            f = out / (f"J-card tape {k + 1}.png" if t.count > 1 else "J-card.png")
            jcard(t, k).save(f, dpi=(300, 300))
            res["cards"].append(str(f))
        for i, s in enumerate(t.sides):
            f = out / f"Label side {s.letter}.png"
            label(t, i).save(f, dpi=(300, 300))
            res["labels"].append(str(f))
        if ext:
            whole, done = sum(s.seconds for s in t.sides) or 1.0, 0.0
            for s in t.sides:
                if s.plan is None:
                    continue
                f, _ = save_mix(s.plan, lib, paths, out / f"{base} - Side {s.letter}{ext}", quality=quality, notes=res["notes"],
                                progress=lambda m, x, s=s, d=done: say(f"side {s.letter}: {m}", (d + x * s.seconds) / whole),
                                metadata={"title": f"{t.name} - Side {s.letter}", "artist": "Lazy Mixtape Maker"},
                                most=t.minutes * 30.0 if s.too_long else None)
                res["audio"].append(str(f))
                done += s.seconds
    except BaseException:
        import shutil
        shutil.rmtree(out, ignore_errors=True)                    # (it's the folder made just above: nothing else is in it)
        raise
    return res
