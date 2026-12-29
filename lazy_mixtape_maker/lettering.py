"""Text in any language, drawn on a picture: every letter with a font that has it (Pillow itself uses only one font).

The fonts are the computer's own: Windows and macOS always have Korean, Japanese and Chinese ones, and so do nearly all
Linux desktops."""
from __future__ import annotations

import unicodedata
from functools import lru_cache

BOLD = ["segoeuib.ttf", "arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf", "Helvetica.ttc"]
REGULAR = ["segoeui.ttf", "arial.ttf", "Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf", "Helvetica.ttc"]

# (file, which font in it); the bold one first, then the regular one: Windows, macOS, Linux
_NOTO = ("NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc")
_KOREAN = [("malgunbd.ttf", "malgun.ttf", 0), ("AppleSDGothicNeo.ttc", "AppleSDGothicNeo.ttc", 0), ("AppleGothic.ttf", "AppleGothic.ttf", 0),
           (*_NOTO, 1), ("NotoSansKR-Bold.otf", "NotoSansKR-Regular.otf", 0), ("NanumGothicBold.ttf", "NanumGothic.ttf", 0)]
_JAPANESE = [("YuGothB.ttc", "YuGothM.ttc", 0), ("meiryob.ttc", "meiryo.ttc", 0), ("msgothic.ttc", "msgothic.ttc", 0),
             ("ヒラギノ角ゴシック W6.ttc", "ヒラギノ角ゴシック W3.ttc", 0), (*_NOTO, 0), ("NotoSansJP-Bold.otf", "NotoSansJP-Regular.otf", 0)]
_CHINESE = [("msyhbd.ttc", "msyh.ttc", 0), ("msjhbd.ttc", "msjh.ttc", 0), ("simsun.ttc", "simsun.ttc", 0), ("PingFang.ttc", "PingFang.ttc", 0),
            ("Hiragino Sans GB.ttc", "Hiragino Sans GB.ttc", 0), ("STHeiti Medium.ttc", "STHeiti Light.ttc", 0), (*_NOTO, 2),
            ("NotoSansSC-Bold.otf", "NotoSansSC-Regular.otf", 0), ("wqy-microhei.ttc", "wqy-microhei.ttc", 0), ("wqy-zenhei.ttc", "wqy-zenhei.ttc", 0),
            ("DroidSansFallbackFull.ttf", "DroidSansFallbackFull.ttf", 0)]
_OTHERS = [("seguisym.ttf", "seguisym.ttf", 0), ("seguiemj.ttf", "seguiemj.ttf", 0), ("LeelaUIb.ttf", "LeelawUI.ttf", 0), ("NirmalaB.ttf", "Nirmala.ttf", 0),
           ("Nirmala.ttc", "Nirmala.ttc", 0), ("Arial Unicode.ttf", "Arial Unicode.ttf", 0), ("Apple Symbols.ttf", "Apple Symbols.ttf", 0),
           ("NotoSansSymbols2-Regular.ttf", "NotoSansSymbols2-Regular.ttf", 0), ("NotoSansSymbols-Bold.ttf", "NotoSansSymbols-Regular.ttf", 0),
           ("Symbola.ttf", "Symbola.ttf", 0), ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf", 0)]
_UNSEEN = {"\u200b", "\u200c", "\u200d", "\u2060", "\ufe0e", "\ufe0f", "\ufeff"}       # (joiners and such: nothing to draw)


@lru_cache(maxsize=256)
def _open(name: str, size: int, index: int = 0):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(name, size, index=index)
    except Exception:  # noqa: BLE001 - not on this computer
        return None


def _main(bold: bool, size: int):
    from PIL import ImageFont
    for n in BOLD if bold else REGULAR:
        f = _open(n, size)
        if f:
            return f
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def _picture(font, ch: str):
    m = font.getmask(ch, mode="L")
    return m.size, bytes(m)


@lru_cache(maxsize=8192)
def _has(font, ch: str) -> bool:
    """Is `ch` in the font? (One that isn't is drawn as the font's empty box.)"""
    try:
        got = _picture(font, ch)
        return got not in (_picture(font, "\U0010fffe"), _picture(font, "\uffff"))
    except Exception:  # noqa: BLE001
        return False


def _kana(c: str) -> bool:
    return "\u3040" <= c <= "\u30ff" or "\u31f0" <= c <= "\u31ff" or "\uff66" <= c <= "\uff9d"


def _hangul(c: str) -> bool:
    return "\uac00" <= c <= "\ud7ff" or "\u1100" <= c <= "\u11ff" or "\u3130" <= c <= "\u318f"


class Lettering:
    """A size and weight of text. Like a Pillow font, but for every language."""

    def __init__(self, size: int, bold: bool = False, font=None):
        """font: a font file to use for the letters it has."""
        self.size, self.bold = max(1, int(size)), bold
        self.main = (_open(str(font), self.size) if font else None) or _main(bold, self.size)
        try:
            self.ascent = self.main.getmetrics()[0]
        except AttributeError:
            self.ascent = self.size

    def _runs(self, text: str) -> list:
        """[(font, the letters drawn with it)]. The characters that Japanese and Chinese share look a bit different in
        each: the title's other letters say which it is."""
        text = "".join(c for c in unicodedata.normalize("NFC", text) if c not in _UNSEEN)   # (macOS takes letters like 한 apart)
        if any(map(_kana, text)):
            order = _JAPANESE + _CHINESE + _KOREAN
        elif any(map(_hangul, text)):
            order = _KOREAN + _JAPANESE + _CHINESE
        else:
            order = _CHINESE + _JAPANESE + _KOREAN
        out: list = []
        for c in text:
            font = out[-1][0] if out and (c.isspace() or unicodedata.combining(c)) else self._for(c, order)
            if font is None:
                continue
            if out and out[-1][0] is font:
                out[-1][1] += c
            else:
                out.append([font, c])
        return out

    def _for(self, c: str, order: list):
        if c.isascii() or c.isspace() or _has(self.main, c):
            return self.main
        for bold, regular, index in order + _OTHERS:
            f = _open(bold if self.bold else regular, self.size, index)
            if f and _has(f, c):
                return f
        return None if unicodedata.category(c) == "So" else self.main       # (no emoji beats an empty box)

    def width(self, text: str) -> float:
        return sum(f.getlength(t) for f, t in self._runs(text))

    def fit(self, text: str, width: float) -> str:
        """The text, cut short with … if it's wider than that."""
        if self.width(text) <= width:
            return text
        while len(text) > 1 and self.width(text + "…") > width:
            text = text[:-1]
        return text.rstrip() + "…"

    def draw(self, d, xy, text: str, fill) -> None:
        """Draw on an ImageDraw, from its upper left corner."""
        x, y = xy
        for font, t in self._runs(text):
            try:
                d.text((x, y + self.ascent), t, font=font, fill=fill, anchor="ls")     # (all on one line, whatever the font)
            except ValueError:                                                       # (Pillow's own tiny font)
                d.text((x, y), t, font=font, fill=fill)
            x += font.getlength(t)
