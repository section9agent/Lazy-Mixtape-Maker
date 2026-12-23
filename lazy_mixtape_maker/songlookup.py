"""Song info looked up online: a song's proper title, artist, album and cover picture ("Find info online" in the
song info window). The same lookup as the Playlist Helper's (its shared/songinfo.js): two free music catalogues
that need no account are asked, Apple's iTunes search and Deezer's, and the matches are ranked against the song
for you to pick from. Only the words searched for are sent, and only when you press the button."""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlparse

AGENT = "Mozilla/5.0 (compatible; LazyMixtapeMaker)"
IMAGE_HOSTS = ("mzstatic.com", "dzcdn.net")          # pictures only come from the catalogues' own servers
MAX_JSON, MAX_IMAGE = 4 << 20, 8 << 20


class LookupFailed(RuntimeError):
    pass


@dataclass
class Match:
    source: str
    title: str
    artist: str
    album: str = ""
    year: str = ""
    duration: int = 0
    cover: str = ""              # a picture's address, big...
    thumb: str = ""              # ... and small
    score: float = 0.0


def image_allowed(url: str) -> bool:
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in IMAGE_HOSTS)


# ------------------------------------------------------------------ what to search for
_CLUTTER = re.compile(r"\s*[(\[](official|lyric|lyrics|audio|video|music video|hd|hq|4k|visuali[sz]er|explicit|clean)[^)\]]*[)\]]", re.I)


def query(title: str, artist: str) -> tuple[str, str]:
    """(title, artist) without what YouTube uploads add ("(Official Video)", "- Topic", "VEVO")."""
    title = re.sub(r"\s+", " ", _CLUTTER.sub("", title or "")).strip()
    artist = re.sub(r"VEVO$", "", re.sub(r"\s*-\s*Topic$", "", artist or "", flags=re.I), flags=re.I).strip()
    if not artist and " - " in title:                 # "Artist - Title" written into the title
        artist, title = title.split(" - ", 1)
    if artist and title.lower().startswith(artist.lower() + " - "):
        title = title[len(artist) + 3:]
    return title.strip(), artist.strip()


def itunes_url(text: str) -> str:
    return "https://itunes.apple.com/search?media=music&entity=song&limit=10&term=" + quote(text, safe="")


def deezer_url(text: str) -> str:
    return "https://api.deezer.com/search?limit=10&q=" + quote(text, safe="")


# ------------------------------------------------------------------ the catalogues' answers
def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _rows(data, key: str) -> list[dict]:
    rows = data.get(key) if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def parse_itunes(data) -> list[Match]:
    out = []
    for r in _rows(data, "results"):
        if not r.get("trackName") or not (r.get("kind") == "song" or r.get("wrapperType") == "track"):
            continue
        art = _s(r.get("artworkUrl100") or r.get("artworkUrl60"))
        out.append(Match("Apple Music", _s(r["trackName"]), _s(r.get("artistName")), _s(r.get("collectionName")),
                         _s(r.get("releaseDate"))[:4], round(_n(r.get("trackTimeMillis")) / 1000),
                         re.sub(r"/\d+x\d+(bb)?(-\d+)?\.(jpg|png|webp)$", "/600x600bb.jpg", art, flags=re.I), art))
    return out


def parse_deezer(data) -> list[Match]:
    out = []
    for r in _rows(data, "data"):
        if not r.get("title"):
            continue
        al = r["album"] if isinstance(r.get("album"), dict) else {}
        ar = r["artist"] if isinstance(r.get("artist"), dict) else {}
        out.append(Match("Deezer", _s(r["title"]), _s(ar.get("name")), _s(al.get("title")), "", round(_n(r.get("duration"))),
                         _s(al.get("cover_xl") or al.get("cover_big") or al.get("cover_medium")),
                         _s(al.get("cover_medium") or al.get("cover_small") or al.get("cover_big"))))
    return out


# ------------------------------------------------------------------ which one is it
def _words(s: str) -> set[str]:
    s = "".join(c for c in unicodedata.normalize("NFKD", (s or "").lower()) if not unicodedata.combining(c))
    return {w for w in re.split(r"[\W_]+", s.replace("&", " and ")) if w}


_OTHER = {"remix", "live", "cover", "karaoke", "instrumental", "sped", "slowed", "nightcore", "acoustic", "reverb"}


def score(title: str, artist: str, duration: float, m: Match) -> float:
    """0..1: how well a match fits the song."""
    base = re.sub(r"\((feat|ft|with)\.?[^)]*\)", "", re.sub(r"\s+-\s+.*$", "", title or ""), flags=re.I)
    want, have = _words(base), _words(m.title)
    if not want or not have:
        return 0.0
    names, theirs = _words((artist or "").split(",")[0]), _words(m.artist) | have
    s = .6 * len(want & have) / len(want) + .4 * (len(names & theirs) / len(names) if names else .5)
    if (have - want - _words(title)) & _OTHER:         # another version of the song, which isn't asked for
        s *= .6
    if duration and m.duration:
        d = abs(duration - m.duration)
        s = s + .05 if d <= 3 else s * (.5 if d > 60 else .8) if d > 15 else s
    return min(1.0, round(s, 3))


def rank(title: str, artist: str, duration: float, found: list[Match], most: int = 8) -> list[Match]:
    """The best first; a song that both catalogues have is there once (the one with a picture)."""
    title, artist = query(title, artist)
    seen: dict[tuple, Match] = {}
    for m in found:
        m.cover = m.cover if image_allowed(m.cover) else ""
        m.thumb = m.thumb if image_allowed(m.thumb) else ""
        m.score = score(title, artist, duration, m)
        k = (m.artist.lower(), m.title.lower(), m.album.lower())
        if k not in seen or (m.cover and not seen[k].cover):
            seen[k] = m
    return sorted(seen.values(), key=lambda m: -m.score)[:most]


# ------------------------------------------------------------------ the network
def _read(url: str, most: int, timeout: float = 20.0) -> tuple[bytes, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(most + 1)
        if len(raw) > most:
            raise LookupFailed("The answer was too big.")
        return raw, r.headers.get_content_type(), r.geturl()


def get_json(url: str):
    return json.loads(_read(url, MAX_JSON)[0].decode("utf-8", "replace"))


def get_image(url: str) -> bytes:
    if not image_allowed(url):
        raise LookupFailed("Cover pictures are only downloaded from the music catalogues.")
    raw, kind, at = _read(url, MAX_IMAGE)
    if not image_allowed(at) or not kind.startswith("image/"):
        raise LookupFailed("That wasn't a cover picture.")
    return raw


def save_cover(m: Match, folder) -> str:
    """Download a match's cover. -> the picture's file"""
    import hashlib
    p = Path(folder) / f"online_{hashlib.sha1(m.cover.encode()).hexdigest()[:16]}.jpg"
    if not p.exists():
        p.write_bytes(get_image(m.cover))
    return str(p)


def search(title: str, artist: str, duration: float = 0.0, fetch=None) -> list[Match]:
    """The closest matches. One catalogue that can't be reached doesn't matter; both does (LookupFailed)."""
    fetch = fetch or get_json
    text = " ".join(x for x in reversed(query(title, artist)) if x)
    if not text:
        raise LookupFailed("Type a title (or an artist) first, so there's something to look up.")

    def ask(url, parse):
        try:
            return parse(fetch(url))
        except Exception:  # noqa: BLE001 - offline, blocked, busy, or an answer that makes no sense
            return None
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(ask, (itunes_url(text), deezer_url(text)), (parse_itunes, parse_deezer)))
    if got == [None, None]:
        raise LookupFailed("The music catalogues couldn't be reached. Check the internet connection and try again.")
    return rank(title, artist, duration, [m for g in got if g for m in g])
